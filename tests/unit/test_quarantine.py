"""15편 — 격리 목록 정책을 고정한다.

정책은 사람이 매일 손으로 판단하던 것을 여섯 줄로 줄인 것이다. 여기서 지키는 것은 그 여섯 줄의
경계다: 첫 실패는 빨간불, 두 번째 실패는 목록으로, 목록에 있어도 전부 실패하면 회귀, 갱신하지
않으면 만료, 연속 통과하면 재승격, 정원을 넘으면 빨간불. 이 경계가 무너지면 격리 목록은
"실패하는 검사를 두는 곳"이 되고, 그러면 게이트는 조용히 초록이 된다.

측정 자체(`one_repeat`)는 이 호스트에 의존하므로 값이 아니라 **모양**만 확인한다 —
문턱에 걸리는지는 여러 밤을 돌려 세는 문제이고 그건 `experiments/quarantine.py` 가 한다.
"""

from __future__ import annotations

import datetime as dt

import pytest

from experiments import quarantine as q

REPEATS = 5


def _night(
    no: int,
    failing: dict[str, int] | None = None,
    checks: tuple[str, ...] | None = None,
) -> dict:
    failing = failing or {}
    names = (
        set(checks or ())
        | set(failing)
        | {"nominal::command_applied", "timing::wake_p99_50hz"}
    )
    return {
        "night": no,
        "repeats": REPEATS,
        "checks": sorted(names),
        "failed": dict(failing),
        "p99": {},
        "wall_s": 1.0,
    }


def _board(policy: dict | None = None, entries=None) -> q.Board:
    return q.Board(policy=policy, entries=entries)


# ────────────────────────────── 자동 격리 ──────────────────────────────
def test_first_failure_is_red_and_second_is_absorbed() -> None:
    board = _board()
    first = board.run(1, _night(1, {"timing::wake_p99_50hz": 1}))
    assert first["verdict"] == "FLAKY" and first["exit"] == 2
    second = board.run(2, _night(2, {"timing::wake_p99_50hz": 2}))
    assert second["verdict"] == "PASS_ABSORBED" and second["exit"] == 0
    assert [d["kind"] for d in second["decisions"]] == ["quarantined_now"]
    assert board.counters["quarantined"] == 1


def test_failures_outside_the_window_do_not_quarantine() -> None:
    board = _board()
    board.run(1, _night(1, {"timing::wake_p99_50hz": 1}))
    for no in range(2, 8):  # 창(5밤)이 지나도록 통과
        board.run(no, _night(no))
    later = board.run(8, _night(8, {"timing::wake_p99_50hz": 1}))
    assert later["verdict"] == "FLAKY", (
        "6밤 전 실패는 창 밖이다 — 아직 격리할 근거가 없다"
    )


# ────────────────────────────── 회귀를 숨기지 않는다 ──────────────────────────────
def test_a_quarantined_check_that_fails_every_run_is_a_regression() -> None:
    board = _board()
    board.run(1, _night(1, {"timing::wake_p99_50hz": 1}))
    board.run(2, _night(2, {"timing::wake_p99_50hz": 1}))
    escalated = board.run(3, _night(3, {"timing::wake_p99_50hz": REPEATS}))
    assert escalated["verdict"] == "REGRESSION" and escalated["exit"] == 1
    assert [d["kind"] for d in escalated["decisions"]] == ["quarantined_deterministic"]


def test_an_unquarantined_deterministic_failure_is_a_regression() -> None:
    board = _board()
    row = board.run(1, _night(1, {"contract::watchdog_stops_within_budget": REPEATS}))
    assert row["verdict"] == "REGRESSION" and row["exit"] == 1


def test_a_quarantined_check_failing_most_of_the_time_escalates() -> None:
    """격리는 '가끔'을 위한 것이다 — 밤마다 4/5 실패하는 검사는 간헐이 아니라 깨진 검사다."""
    board = _board()
    board.run(1, _night(1, {"timing::wake_p99_50hz": 1}))
    board.run(2, _night(2, {"timing::wake_p99_50hz": 1}))
    row = board.run(3, _night(3, {"timing::wake_p99_50hz": 4}))
    assert row["verdict"] == "REGRESSION"
    assert [d["kind"] for d in row["decisions"]] == ["quarantined_rate"]


# ────────────────────────────── 만료 · 갱신 · 재승격 ──────────────────────────────
def test_an_overdue_entry_turns_the_night_red_until_it_is_renewed() -> None:
    start = dt.date(2026, 12, 16)
    entry = q.Entry(
        check="timing::wake_p99_50hz",
        created=(start - dt.timedelta(days=30)).isoformat(),
        review_by=(start - dt.timedelta(days=1)).isoformat(),
    )
    board = _board(entries=[entry])
    expired = board.run(1, _night(1))
    assert expired["verdict"] == "EXPIRED" and expired["exit"] == 4
    assert "만료" in " ".join(expired["notes"])
    board.renew("timing::wake_p99_50hz", 2)
    renewed = board.run(2, _night(2))
    assert renewed["verdict"] == "PASS" and renewed["exit"] == 0


def test_consecutive_passes_promote_the_check_back_into_the_gate() -> None:
    entry = q.Entry(
        check="timing::wake_p99_50hz", created="2026-12-01", review_by="2026-12-20"
    )
    board = _board(entries=[entry])
    for no in range(1, 6):
        board.run(no, _night(no))
    assert board.entries[0].status == "promoted"
    assert board.counters["promoted"] == 1
    # 승격된 검사가 실패하면 다시 빨간불이다
    row = board.run(6, _night(6, {"timing::wake_p99_50hz": 1}))
    assert row["verdict"] == "FLAKY"


def test_an_entry_whose_check_left_the_suite_is_retired_not_expired() -> None:
    entry = q.Entry(check="legacy::gone", created="2026-01-01", review_by="2026-06-01")
    board = _board(entries=[entry])
    row = board.run(1, _night(1))
    assert board.entries[0].status == "retired"
    assert board.counters["retired"] == 1
    assert row["verdict"] == "PASS", "없는 검사는 만료가 아니라 정리 대상이다"


# ────────────────────────────── 정원 ──────────────────────────────
def test_the_list_has_a_capacity_so_it_does_not_become_a_graveyard() -> None:
    board = _board(policy={"max_entries": 1})
    board.run(1, _night(1, {"timing::wake_p99_50hz": 1}))
    board.run(2, _night(2, {"timing::wake_p99_50hz": 1, "timing::other": 1}))
    row = board.run(3, _night(3, {"timing::other": 1}))
    assert board.counters["capacity_blocks"] == 1
    assert any(d["kind"] == "quarantine_full" for d in row["decisions"])
    assert row["exit"] != 0, "정원이 차면 격리 대신 빨간불"


# ────────────────────────────── 비교군 ──────────────────────────────
def test_without_the_policy_any_failure_is_red() -> None:
    board = q.Board(entries=[], apply_policy=False)
    row = board.run(1, _night(1, {"timing::wake_p99_50hz": 1}))
    assert row["verdict"] == "FLAKY" and row["exit"] == 2
    assert board.counters["red_no_policy"] == 1


# ────────────────────────────── 기록 · 파일 ──────────────────────────────
def test_committed_manifest_matches_the_policy_defaults() -> None:
    manifest = q.load_manifest()
    assert manifest["policy"] == q.DEFAULT_POLICY
    assert manifest["entries"] == []


def test_timing_budget_declares_the_checks_the_night_runs() -> None:
    budget = q.load_budget()
    assert set(budget["checks"]) == {"timing::wake_p99_50hz", "timing::wake_p99_100hz"}
    for cfg in budget["checks"].values():
        assert cfg["statistic"] == "p99" and cfg["deadline_ms"] > 0


def test_one_repeat_produces_every_check_name() -> None:
    checks, measured = q.one_repeat(q.load_budget())
    assert set(checks) == {
        "timing::wake_p99_50hz",
        "timing::wake_p99_100hz",
        "contract::watchdog_stops_within_budget",
        "contract::linear_cap_below_mechanical_limit",
        "nominal::command_applied",
    }
    assert checks["nominal::command_applied"] is True
    assert set(measured) == {"timing::wake_p99_50hz", "timing::wake_p99_100hz"}


def test_seed_manifest_describes_two_different_kinds_of_debt() -> None:
    seed = q.seed_manifest([])
    assert {e.check for e in seed} == {
        "timing::wake_p99_100hz",
        "legacy::scan_frame_timing",
    }
    legacy = next(e for e in seed if e.check.startswith("legacy::"))
    assert legacy.review_by < "2026-12-16", "스위트에 없는 검사는 만료된 채로 남아 있다"


def test_replay_runs_both_worlds_on_the_same_record() -> None:
    nights = [
        _night(1, {"timing::wake_p99_50hz": 1}),
        _night(2, {"timing::wake_p99_50hz": 1}),
    ]
    payload = q.replay(nights, seed=[], renewals={})
    assert payload["summary"]["baseline_red"] == 2
    assert payload["summary"]["policy_red"] == 1, (
        "첫 실패만 빨간불, 두 번째는 격리와 함께 흡수"
    )
    assert payload["summary"]["absorbed_failures"] == 1
    assert payload["nights"][1]["policy"]["verdict"] == "PASS_ABSORBED"
