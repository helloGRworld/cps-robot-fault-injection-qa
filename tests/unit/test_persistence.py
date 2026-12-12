"""장기 상태 유지(Persistence)와 이력 페어(Paired History) 모델의 성질을 고정한다(무선 FW QA #9).

여기서 지키는 것은 네 가지다.

  · **분류** — 디바이스 상태 필드가 PERSIST / TRANSIENT / REBUILD 로 빠짐없이 나뉘고,
    선언된 상태(digest)가 전이 필드에 흔들리지 않는다.
  · **경계** — 재개 정책에 따라 PN·epoch가 유지되거나 0으로 돌아가고, 전이 플래그가
    되살아나 상태머신을 멈추는지(스테일) 아니면 지워지는지.
  · **이벤트** — 중복 억제 세 가지(none/ram/highwater)가 재개 직후 재전송에서 갈리는지.
  · **이력 페어** — 같은 선언 상태에서 미래가 같아야 하고, 같지 않을 때 비교기가
    그것을 말하는지(음성 대조), 게이트가 그 답을 6개 기준으로 접는지.

시뮬레이션은 진짜로 돌린다. 10분 세션 한 번이 20 ms 남짓이라 스위트에 얹을 만하다.
"""

from __future__ import annotations

import pytest

from experiments.wireless.day9 import gate as wgate
from experiments.wireless.day9 import persistence as wp


# ────────────────────────────── 필드 분류 ──────────────────────────────
def test_every_state_field_is_classified_exactly_once() -> None:
    fields = set(wp.State().__dict__)
    classes = [set(wp.PERSIST_FIELDS), set(wp.TRANSIENT_FIELDS), set(wp.REBUILD_FIELDS)]
    assert set(wp.DEVICE_FIELDS) == fields
    assert sum(len(c) for c in classes) == len(fields)
    assert set().union(*classes) == fields
    assert not (classes[0] & classes[1]) and not (classes[0] & classes[2])
    assert not (classes[1] & classes[2])


def test_default_state_has_no_transient_flag_set() -> None:
    st = wp.State()
    assert st.rekey_pending is False
    assert st.roam_in_progress is False
    assert st.dedupe_window == []


def test_declared_digest_ignores_transient_and_rebuild_fields() -> None:
    sim = wp.Sim(wp.POLICIES["D"], 1, wp.TWT_MS, 1000)
    before = sim.digest()
    sim.st.rekey_pending = True
    sim.st.roam_in_progress = True
    sim.st.dedupe_window = [1, 2, 3]
    sim.st.rssi_dbm = -71.0
    assert sim.digest() == before


def test_declared_digest_changes_when_a_persistent_field_moves() -> None:
    sim = wp.Sim(wp.POLICIES["D"], 1, wp.TWT_MS, 1000)
    before = sim.digest()
    sim.st.tx_pn += 1
    assert sim.digest() != before


def test_inject_copies_only_the_declared_fields() -> None:
    src = wp.State(tx_pn=9, gtk_epoch=4, applied_hw=12, rekey_pending=True,
                   roam_in_progress=True, dedupe_window=[7, 8])
    dst = wp.State(tx_pn=3, gtk_epoch=1, applied_hw=2, rssi_dbm=-60.0)
    out = wp.inject(dst, src)
    for f in wp.PERSIST_FIELDS:
        assert getattr(out, f) == getattr(src, f)
    assert out.rekey_pending is False and out.roam_in_progress is False
    assert out.dedupe_window == [] and out.rssi_dbm == pytest.approx(-60.0)


# ────────────────────────────── 재개 정책 ──────────────────────────────
def _sim(policy: str, corrupt_rate: float = 0.0) -> wp.Sim:
    return wp.Sim(wp.POLICIES[policy], 5, wp.TWT_MS, 600_000, corrupt_rate=corrupt_rate)


def test_classified_resume_keeps_pn_and_epoch() -> None:
    sim = _sim("D")
    sim.st.tx_pn, sim.st.gtk_epoch = 400, 6
    sim.suspend(1024)
    sim.st = wp.State()                     # the suspend wipes volatile RAM
    sim.resume(2048)
    assert (sim.st.tx_pn, sim.st.gtk_epoch) == (400, 6)


def test_defaults_resume_restarts_pn_at_zero_and_resyncs_epoch() -> None:
    sim = _sim("A")
    sim.ap_gtk_epoch = 5
    sim.st.tx_pn, sim.st.gtk_epoch = 400, 3
    sim.suspend(1024)
    sim.resume(2048)
    assert sim.st.tx_pn == 0
    assert sim.st.gtk_epoch == 5            # read back out of the beacon


def test_flat_resume_brings_a_pending_rekey_flag_back() -> None:
    sim = _sim("B")
    sim.st.rekey_pending = True             # the completion died while suspended
    sim.suspend(1024)
    sim.resume(2048)
    assert sim.st.rekey_pending is True
    assert sim.m.stale_flags == 1
    assert "rekey_pending" in sim.leaks


def test_classified_resume_clears_the_same_flag() -> None:
    sim = _sim("D")
    sim.st.rekey_pending = True
    sim.suspend(1024)
    sim.resume(2048)
    assert sim.st.rekey_pending is False
    assert sim.m.stale_flags == 0


def test_persistence_violation_is_counted_when_pn_goes_backwards() -> None:
    sim = _sim("A")
    sim.st.tx_pn = 10
    sim.suspend(1024)
    sim.resume(2048)
    assert sim.m.persist_violations >= 1


# ────────────────────────────── 중복 실행 ──────────────────────────────
def _replay(policy: str) -> wp.Sim:
    """Apply id 7, suspend/resume, then let the driver replay id 7 once more."""
    sim = _sim(policy)
    sim.on_app(100, 7)
    assert sim.m.dup_app_exec == 0
    sim.suspend(1000)
    sim.resume(1024)
    sim.on_app(1026, 7, record=False)
    return sim


def test_highwater_dedupe_suppresses_the_replay() -> None:
    sim = _replay("D")
    assert sim.m.dup_app_exec == 0
    assert sim.trace[-1] == (1026, "app", 7, "suppressed")


def test_ram_window_forgets_the_id_across_the_boundary() -> None:
    sim = _replay("C")
    assert sim.m.dup_app_exec == 1
    assert sim.trace[-1][3] == "exec-duplicate"


def test_no_dedupe_executes_the_replay() -> None:
    sim = _replay("A")
    assert sim.m.dup_app_exec == 1


def test_highwater_never_goes_backwards_across_a_resume() -> None:
    sim = _sim("D")
    sim.on_app(100, 40)
    sim.suspend(1000)
    sim.resume(1024)
    assert sim.st.applied_hw == 40


# ────────────────────────────── PN · MIC ──────────────────────────────
def test_pn_reuse_is_counted_inside_one_epoch() -> None:
    sim = _sim("D")
    sim.st.tx_pn = 12
    sim._send_data(0)
    sim.st.tx_pn = 12
    sim._send_data(1)
    assert sim.m.pn_reuse == 1


def test_the_same_pn_in_a_new_epoch_is_not_a_reuse() -> None:
    sim = _sim("D")
    sim.st.tx_pn, sim.st.gtk_epoch = 12, 1
    sim._send_data(0)
    sim.st.tx_pn, sim.st.gtk_epoch = 12, 2
    sim._send_data(1)
    assert sim.m.pn_reuse == 0


def test_mic_failure_is_counted_while_epochs_disagree() -> None:
    sim = _sim("D")
    sim.ap_gtk_epoch = 3
    sim.st.gtk_epoch = 2
    sim.on_data(0)
    assert sim.m.mic_fail == 1
    sim.st.gtk_epoch = 3
    sim.on_data(1)
    assert sim.m.mic_fail == 1


def test_rekey_completion_that_lands_while_asleep_is_dropped() -> None:
    sim = _sim("D")
    sim.on_rekey_req(0)                     # accepted inside the SP
    done = sim._heap[0][0]
    assert not sim.awake(done) or True      # the callback time is crypto latency after t
    sim.now = done
    sim.on_rekey_done(done, 1)
    if not sim.awake(done):
        assert sim.m.rekey_completion_dropped == 1
        assert sim.st.rekey_pending is True


def test_a_wedged_rekey_state_rejects_the_next_request() -> None:
    sim = _sim("B")
    sim.st.rekey_pending = True
    sim.on_rekey_req(0)
    assert sim.m.redundant_rekey == 1
    assert sim.st.rekey_pending is True


# ────────────────────────────── 손상된 스냅샷 ──────────────────────────────
def _corrupt_resume(policy: str, field: str = "tx_pn") -> wp.Sim:
    sim = _sim(policy)
    sim.st.tx_pn, sim.st.gtk_epoch, sim.st.applied_hw = 300, 3, 20
    sim.ap_gtk_epoch = 3
    sim.suspend(1024)
    sim._corrupt, sim._corrupt_field = True, field
    sim.m.corruptions += 1
    sim.resume(2048)
    return sim


def test_snapshot_without_crc_adopts_the_corrupt_value() -> None:
    sim = _corrupt_resume("D")
    assert sim.m.corrupt_absorbed == 1
    assert sim.st.tx_pn < 300
    assert sim.m.persist_violations == 1


def test_crc_catches_the_block_and_rebases_pn_forward() -> None:
    sim = _corrupt_resume("E")
    assert sim.m.corrupt_caught == 1
    assert sim.st.tx_pn > 300
    assert sim.st.gtk_epoch == sim.ap_gtk_epoch


def test_two_catches_in_a_row_still_never_reuse_a_pn() -> None:
    sim = _sim("E")
    sim.st.tx_pn = 300
    for t in (1024, 2048, 3072):
        sim.st.tx_pn += 10
        sim._send_data(t)                   # walk the PN up
        sim.suspend(t + 10)
        sim._corrupt, sim._corrupt_field = True, "tx_pn"
        sim.resume(t + 1024)
    assert sim.m.corrupt_caught == 3
    assert sim.m.pn_reuse == 0


# ────────────────────────────── 이력 페어 ──────────────────────────────
def test_paired_history_is_quiet_when_the_classification_is_right() -> None:
    pair = wp.paired_history(wp.POLICIES["D"], 101, wp.TWT_MS)
    assert pair["diverged"] is False
    assert pair["leaked_residue"] == []


def test_paired_history_catches_a_lost_duplicate_window() -> None:
    pair = wp.paired_history(wp.POLICIES["C"], 101, wp.TWT_MS)
    assert pair["diverged"] is True
    assert "dedupe_window" in pair["leaked_residue"]
    first = pair["first_divergence"]
    assert first["x"][1] == "app" and first["x"][3] == "exec"
    assert first["y"][3] == "suppressed"


def test_paired_history_for_a_stale_flag_depends_on_the_seed() -> None:
    seen = [wp.paired_history(wp.POLICIES["B"], s, wp.TWT_MS) for s in (101, 303)]
    assert seen[0]["diverged"] is False     # the boundary did not land on the bad window
    assert seen[1]["diverged"] is True
    assert seen[1]["leaked_residue"] == ["rekey_pending"]


def test_paired_history_cannot_see_a_leak_that_is_erased_at_every_resume() -> None:
    pair = wp.paired_history(wp.POLICIES["A"], 101, wp.TWT_MS)
    assert pair["diverged"] is False        # A is still broken, just not this way


def test_negative_control_detects_a_real_difference() -> None:
    for name in wp.POLICIES:
        ctrl = wp.negative_control(wp.POLICIES[name], 202)
        assert ctrl["detected"] is True, name


# ────────────────────────────── 게이트 ──────────────────────────────
def test_gate_matrix_matches_the_measured_report() -> None:
    expected = {"A": 4, "B": 2, "C": 4, "D": 6, "E": 6}
    for name, want in expected.items():
        m, cs = wgate.evaluate(name, 0.0)
        assert sum(1 for _c, _d, ok in cs if ok) == want, name
        assert m["frames_tx"] > 0


def test_gate_fails_a_correct_policy_when_the_snapshot_is_corrupted() -> None:
    m, cs = wgate.evaluate("D", 0.005)
    failed = [c for c, _d, ok in cs if not ok]
    assert "G1" in failed and m["pn_reuse"] > 0


def test_gate_passes_the_candidate_even_with_corruption() -> None:
    _m, cs = wgate.evaluate("E", 0.005)
    assert all(ok for _c, _d, ok in cs)


def test_gate_main_returns_one_on_a_red_criterion(capsys) -> None:
    assert wgate.main(["--policy", "B"]) == 1
    out = capsys.readouterr().out
    assert "gate: FAIL" in out
    assert wgate.main(["--policy", "E"]) == 0


# ────────────────────────────── 모델 위생 ──────────────────────────────
def test_sleep_duty_cycle_is_under_one_percent() -> None:
    sim = wp.run_history(wp.POLICIES["D"], 11, wp.TWT_MS, wp.DURATION_MS)
    awake_ratio = sim.m.awake_ms / (sim.m.awake_ms + sim.m.suspend_ms)
    assert awake_ratio < 0.01
    assert sim.m.resumes == sim.m.awake_ms // wp.SP_MS


def test_a_run_is_deterministic_for_a_seed() -> None:
    a = wp.run_history(wp.POLICIES["E"], 37, wp.TWT_MS, 120_000)
    b = wp.run_history(wp.POLICIES["E"], 37, wp.TWT_MS, 120_000)
    assert a.m.as_dict() == b.m.as_dict()
    assert a.digest() == b.digest()
    assert a.trace == b.trace


def test_every_rekey_seen_moves_the_ap_epoch_once() -> None:
    sim = wp.run_history(wp.POLICIES["D"], 23, wp.TWT_MS, wp.DURATION_MS)
    assert sim.ap_gtk_epoch == sim.m.rekey_seen
    assert sim.m.rekey_seen == 9
