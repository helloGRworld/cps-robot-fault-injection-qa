"""17편 — 피지컬 AI QA의 3대 병목(데이터·실시간 판단·평가) 모델과 게이트를 고정한다.

여기서 지키는 것은 다섯이다.

  · **경계 밴드** — 앵커 108칸(3모드×6×6)은 경계를 성공·실패 양쪽에서 모두 찍어야 덮인다.
  · **Real-to-Sim 보정** — 실패 로그로 시뮬레이터 간극(0.12, 0.05, 0.10)을 되찾고, 같은 1,200번
    예산에서 경계 커버리지가 시뮬레이션 무작위(3.7 %) → 79.6 %로 오른다.
  · **안전 감시** — 속도/TTC 캡과 워치독 조합(V3)만 충돌 0·TTC 위반 0을 만들고, 감시 자체는
    p99 1 µs 아래·최대 100 µs 아래에서 돈다.
  · **결합 오라클** — 이분법은 risky를 40/40 PASS로 통과시키지만 회귀 게이트는 REFUTED.
  · **게이트** — 세 문이 모두 GREEN이고, 기준선만 회귀 게이트 PROVEN이다.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

from experiments.physical_ai import bottlenecks as B
from experiments.physical_ai import gate as pg


@pytest.fixture(scope="module")
def res() -> dict:
    return B.run_all()


# ────────────────────────────── 데이터 병목 ──────────────────────────────
def test_real_margins_vanish_on_their_own_boundary() -> None:
    p = 0.55
    f = 0.28 - 0.10 * p
    l = 0.82 - 0.12 * p
    assert B.real_margins(f, p, 0.5)[0] == pytest.approx(0.0, abs=1e-12)
    assert B.real_margins(0.5, 0.86 - 0.06 * 0.5, 0.5)[1] == pytest.approx(
        0.0, abs=1e-12
    )
    assert B.real_margins(0.5, p, l)[2] == pytest.approx(0.0, abs=1e-12)


def test_simulator_is_optimistic_on_every_axis_inside_the_envelope() -> None:
    for f in (0.25, 0.5, 0.75):
        for p in (0.25, 0.5, 0.75):
            for l in (0.25, 0.5, 0.75):
                real = B.real_margins(f, p, l)
                raw = B.sim_raw_margins(f, p, l)
                assert all(s > r for s, r in zip(raw, real))


def test_gap_correction_exactly_recovers_the_real_margins() -> None:
    for f, p, l in ((0.2, 0.3, 0.4), (0.7, 0.8, 0.1), (0.5, 0.5, 0.5)):
        assert B.sim_margins(f, p, l, B.SIM_GAP) == pytest.approx(
            B.real_margins(f, p, l)
        )


def test_real_logs_are_deterministic_and_failures_are_rare_but_present() -> None:
    a = B.generate_real_logs(n=4000, seed=17)
    b = B.generate_real_logs(n=4000, seed=17)
    assert a == b
    fails = [x for x in a if x["failed"]]
    rate = len(fails) / len(a)
    assert 0.01 < rate < 0.06
    assert {x["mode"] for x in fails} == set(B.MODES)
    for x in fails:
        ms = B.real_margins(x["f"], x["p"], x["l"])
        assert B.failed(ms)
        assert x["mode"] == B.MODES[B.nearest_mode(ms)]


def test_boundary_anchors_are_108_cells_on_the_true_boundary() -> None:
    anchors = B.boundary_anchors()
    assert len(anchors) == 108
    for mode in B.MODES:
        assert sum(1 for a in anchors if a["mode"] == mode) == 36
    for a in anchors:
        ms = B.real_margins(a["f"], a["p"], a["l"])
        k = B.MODES.index(a["mode"])
        assert abs(ms[k]) < 1e-9
        assert B.nearest_mode(ms) == k


def test_an_anchor_needs_both_sides_of_the_boundary() -> None:
    a = B.boundary_anchors()[0]  # slip 경계, 자유 축 (p, l)
    fail_side = (a["f"] - 0.01, a["p"], a["l"])
    ok_side = (a["f"] + 0.01, a["p"], a["l"])
    anchors = [a]
    assert not any(B.covered_anchors([fail_side], anchors))
    assert not any(B.covered_anchors([ok_side], anchors))
    assert B.covered_anchors([fail_side, ok_side], anchors) == [True]


def test_samples_outside_the_band_or_off_the_free_axis_do_not_cover() -> None:
    a = B.boundary_anchors()[0]
    deep_fail = (a["f"] - 0.10, a["p"], a["l"])
    deep_ok = (a["f"] + 0.10, a["p"], a["l"])
    far_fail = (a["f"] - 0.01, a["p"] + 0.3, a["l"])
    far_ok = (a["f"] + 0.01, a["p"] + 0.3, a["l"])
    assert not any(B.covered_anchors([deep_fail, deep_ok], [a]))
    assert not any(B.covered_anchors([far_fail, far_ok], [a]))


def test_band_count_and_straddle_pct() -> None:
    a = B.boundary_anchors()[0]
    samples = [
        (a["f"] - 0.01, a["p"], a["l"]),
        (a["f"] + 0.01, a["p"], a["l"]),
        (a["f"] + 0.5, a["p"], a["l"]),
    ]
    assert B.boundary_band_count(samples) == 2
    assert B.straddle_pct(samples) == 50.0


def test_coverage_curve_is_monotonic_and_ends_at_the_final_coverage() -> None:
    rng = __import__("random").Random(5)
    samples = [B._prior_draw(rng) for _ in range(300)]
    curve = B.coverage_curve(samples, [50, 100, 300])
    assert curve == sorted(curve)
    assert curve[-1] == B.coverage_pct(B.covered_anchors(samples))


def test_calibration_recovers_the_gap_from_logs_alone() -> None:
    logs = B.generate_real_logs(n=6000, seed=17)
    cal = B.calibrate_gap(logs)
    assert cal["gap"] == pytest.approx(B.SIM_GAP, abs=0.02)
    assert cal["misclassified_raw"] > 0  # 보정 전에는 실패를 성공으로 본다
    assert cal["misclassified"] <= 0.01 * cal["evaluated"]


def test_sim_only_random_search_failures_are_a_subset_of_real_failures() -> None:
    sim = B.method_sim_random(budget=600)
    assert sim["sim_failures"] == sim["sim_failures_real"]
    assert sim["sim_failures"] >= 0


def test_real2sim_boundary_covers_far_more_than_the_other_methods_at_equal_budget() -> (
    None
):
    data = B.run_data_bottleneck(budget=1200)
    m = data["methods"]
    assert m["M3_real2sim_boundary"]["coverage_pct"] > 70.0
    assert (
        m["M3_real2sim_boundary"]["coverage_pct"]
        > m["M2_log_replay"]["coverage_pct"] + 30.0
    )
    assert (
        m["M3_real2sim_boundary"]["coverage_pct"] > 5 * m["M0_nominal"]["coverage_pct"]
    )
    assert m["M3_real2sim_boundary"]["boundary_band_samples"] > 800
    # 로그 되감기는 실패 쪽에만 치우친다 (성공 쪽 표본 비율 10 % 안팎)
    assert m["M2_log_replay"]["straddle_pct"] < 20.0
    assert m["M3_real2sim_boundary"]["straddle_pct"] > 40.0
    # 곡선 끝은 최종 커버리지와 같고 단조 증가
    curve = m["M3_real2sim_boundary"]["curve"]
    assert curve == sorted(curve)
    assert curve[-1] == m["M3_real2sim_boundary"]["coverage_pct"]


def test_data_run_shape_and_log_counts(res: dict) -> None:
    d = res["data"]
    assert d["logs"]["n"] == B.REAL_LOGS
    assert 0 < d["logs"]["failures"] < 0.05 * d["logs"]["n"]
    assert sum(d["logs"]["by_mode"].values()) == d["logs"]["failures"]
    assert d["anchors"] == 108
    assert d["methods"]["M3_real2sim_boundary"]["calibration"][
        "gap_hat"
    ] == pytest.approx(B.SIM_GAP, abs=0.02)


# ────────────────────────────── 실시간 판단 병목 ──────────────────────────────
def test_latency_mixture_is_deterministic_and_ordered() -> None:
    import random

    rng = random.Random(1)
    a = [B.draw_latency_ms(rng) for _ in range(200)]
    rng2 = random.Random(1)
    b = [B.draw_latency_ms(rng2) for _ in range(200)]
    assert a == b
    assert all(11.0 <= x <= B.STALL_HI_MS for x in a)
    stats = B.latency_stats((1, 2, 3))
    assert (
        stats["p50_ms"]
        <= stats["p95_ms"]
        <= stats["p99_ms"]
        <= stats["p999_ms"]
        <= stats["max_ms"]
    )
    assert stats["p99_ms"] > 3 * stats["mean_ms"]  # 꼬리가 평균보다 훨씬 두껍다
    assert stats["p50_ms"] < 20.0


def test_guard_clips_speed_and_enforces_ttc_cap() -> None:
    cfg = B.REALTIME_BASE
    v_cmd, hard = B.guard_command(5.0, 1.0, 0.0, 99.0, cfg)
    assert v_cmd == pytest.approx(cfg.v_cap)
    assert hard is False  # 엔벨로프 안 — 요청이 세다고 비상제동은 아니다
    d = 1.0
    v_cmd, hard = B.guard_command(1.2, 0.9, 0.0, d, cfg)
    assert v_cmd == pytest.approx((d - B.D_MARGIN) / B.TTC_GUARD)
    assert hard is True


def test_guard_hard_brakes_when_actual_speed_exceeds_envelope() -> None:
    cfg = B.REALTIME_BASE
    _, hard = B.guard_command(1.15, 1.24, 0.0, 99.0, cfg)
    assert hard is True
    _, hard = B.guard_command(
        0.4, 1.15, 0.0, 99.0, cfg
    )  # 정책이 스스로 감속 — 비상제동 아님
    assert hard is False


def test_policy_is_bounded_normally_and_glitches_out_of_envelope() -> None:
    import random

    cfg = B.REALTIME_BASE
    rng = random.Random(3)
    for d in (0.0, 0.5, 2.0, 99.0):
        v = B.policy_command(d, cfg, False, rng)
        assert 0.0 <= v <= cfg.cruise
    glitches = {B.policy_command(99.0, cfg, True, rng) for _ in range(50)}
    assert glitches <= {2.0, -0.6}


def test_episode_is_deterministic_for_a_seed() -> None:
    a = B.simulate_episode(1001, B.VARIANTS[3])
    b = B.simulate_episode(1001, B.VARIANTS[3])
    assert a == b


def test_full_safety_layer_is_the_only_variant_with_zero_ttc_violations() -> None:
    seeds = tuple(range(1001, 1011))
    out = {cfg.name: [B.simulate_episode(s, cfg) for s in seeds] for cfg in B.VARIANTS}
    v3 = out["V3_guard_watchdog"]
    assert sum(r["collision"] for r in v3) == 0
    assert sum(r["unsafe_ttc_ticks"] for r in v3) == 0
    assert all(
        (r["worst_standstill_s"] or 0.0) < B.CERT_STOP_S
        for r in out["V3_guard_watchdog"]
    )
    # TTC 가드가 없는 V1 은 위험 노출이 생긴다
    v1 = out["V1_limiter"]
    assert sum(r["unsafe_ttc_ticks"] for r in v1) > 0
    assert (
        max(r["max_jerk"] for r in out["V0_raw"]) > 50.0
    )  # 리미터 없는 원본은 저크가 폭발


def test_watchdog_discards_stale_commands_and_reports_fallbacks() -> None:
    rows = [B.simulate_episode(1000 + s, B.VARIANTS[3]) for s in range(1, 11)]
    assert sum(r["fallback_events"] for r in rows) > 0
    assert sum(r["stale_discarded"] for r in rows) > 0
    assert sum(r["glitch_frames"] for r in rows) > 0


def test_guard_runtime_is_measured_in_microseconds() -> None:
    r = B.simulate_episode(1001, B.VARIANTS[3], measure_guard_ns=True)
    g = r["guard_ns"]
    assert g["n"] == int(round(B.EPISODE_S / B.DT))
    assert g["p50"] > 0 and g["p99"] < 100_000  # p99 < 100 µs (넉넉한 상한)


def test_deadline_sweep_fallback_rate_falls_as_the_deadline_loosens() -> None:
    sweep = B.run_deadline_sweep(
        seeds=tuple(range(1, 11)), deadlines=(50, 100, 200, 500)
    )
    rates = [row["fallback_per_min"] for row in sweep]
    assert rates == sorted(rates, reverse=True)
    assert rates[0] > 3 * rates[-1]


def test_realtime_run_has_variant_summaries(res: dict) -> None:
    rt = res["realtime"]
    names = [cfg.name for cfg in B.VARIANTS]
    assert list(rt["variants"]) == names
    v3 = rt["variants"]["V3_guard_watchdog"]
    assert v3["collisions"] == 0 and v3["unsafe_ttc_ticks_total"] == 0
    assert v3["guard"]["p99_us"] < 50.0
    assert rt["latency"]["p99_ms"] > 10 * rt["latency"]["p50_ms"]


# ────────────────────────────── 평가 병목 ──────────────────────────────
def test_candidate_metrics_combine_margins_and_invariants() -> None:
    ep = B.simulate_episode(3001, B.CANDIDATES[0])
    m = B.candidate_metrics(ep)
    assert m["combined_margin"] == min(m["margins"].values())
    assert m["binary_pure"] is True
    assert set(m["violations"]) == {
        "collision",
        "speed_over",
        "accel_over",
        "jerk_over",
        "ttc_under",
        "late_stop",
    }


def test_candidate_seed_determinism() -> None:
    a = B.candidate_metrics(B.simulate_episode(3001, B.CANDIDATES[2]))
    b = B.candidate_metrics(B.simulate_episode(3001, B.CANDIDATES[2]))
    assert a == b


def test_binary_oracle_passes_risky_while_continuous_margins_drop(res: dict) -> None:
    c = res["oracle"]["candidates"]
    assert c["baseline"]["binary_verdict"] == "PROVEN"
    assert c["risky"]["binary_verdict"] == "PROVEN"  # 이분법은 통과시킨다
    assert c["risky"]["regression_verdict"] == "REFUTED"  # 결합 여유는 무너졌다
    assert c["baseline"]["combined_margin_median"] > 0.35
    assert c["fast"]["combined_margin_median"] < 0.25
    assert c["risky"]["combined_margin_median"] <= 0.05
    assert c["broken"]["combined_margin_median"] < 0.0
    # 결합 여유의 단조 순서: baseline > fast > risky > broken
    med = [
        c[k]["combined_margin_median"] for k in ("baseline", "fast", "risky", "broken")
    ]
    assert med == sorted(med, reverse=True)


def test_three_valued_regression_gate_only_proves_the_baseline(res: dict) -> None:
    c = res["oracle"]["candidates"]
    assert c["baseline"]["regression_verdict"] == "PROVEN"
    assert c["baseline"]["within_band"] == res["oracle"]["n"]
    for name in ("fast", "risky", "broken"):
        assert c[name]["regression_verdict"] == "REFUTED"
        assert c[name]["within_band"] == 0
    assert c["baseline"]["any_violation"] == 0
    assert c["broken"]["invariant_verdict"] == "REFUTED"


def test_binary_oracle_is_blind_to_regressions(res: dict) -> None:
    o = res["oracle"]
    assert o["n"] == 40
    assert o["summary"]["episode_total"] == 160
    assert o["summary"]["binary_pass_total"] >= 140
    assert o["summary"]["binary_blind_pct"] >= 50.0
    # risky 는 불변식(TTC 1건)까지 스쳤다
    assert o["candidates"]["risky"]["invariant_violations"]["ttc_under"] >= 1
    # fast 는 정시 정지 한 건이 불변식에 걸렸다
    assert sum(o["candidates"]["fast"]["invariant_violations"].values()) == 1


def test_independent_oracle_on_hand_built_episodes() -> None:
    def ep(i: int) -> dict:
        return {
            "seed": i,
            "binary_pure": True,
            "violations": {},
            "any_violation": False,
            "min_ttc_s": 1.2,
            "max_jerk": 1.5,
            "max_accel": 1.6,
            "peak_torque_pct": 53.3,
            "energy": 9.0,
            "energy_pct_budget": 45.0,
            "margins": {"ttc": 0.5, "jerk": 0.75, "torque": 0.4667, "energy": 0.55},
            "combined_margin": 0.4667,
            "worst_standstill_s": 3.4,
        }

    small = {"baseline": {"episodes": [ep(i) for i in range(5)]}}
    rep_small = B.oracle_report(small)
    # 5개 표본으로 100 %여도 Wilson 95 % 하한은 56.6 % — 증병(PROVEN)이 아니라 미결이다
    assert rep_small["n"] == 5
    assert rep_small["candidates"]["baseline"]["regression_verdict"] == "UNDECIDED"
    assert rep_small["candidates"]["baseline"]["regression_ci_pct"][0] < 60.0
    full = {"baseline": {"episodes": [ep(i) for i in range(40)]}}
    rep_full = B.oracle_report(full)
    assert rep_full["candidates"]["baseline"]["regression_verdict"] == "PROVEN"
    assert rep_full["candidates"]["baseline"]["regression_ci_pct"][0] >= 90.0


# ────────────────────────────── 게이트 ──────────────────────────────
def test_three_gates_are_green_on_the_real_run(res: dict) -> None:
    report = pg.evaluate(res)
    assert report["green"] is True
    assert report["gates"]["data"]["green"]
    assert report["gates"]["realtime"]["green"]
    assert report["gates"]["oracle"]["green"]
    assert report["passed"] == report["total"]


def test_gate_goes_red_when_m3_coverage_collapses(res: dict) -> None:
    import copy

    bad = copy.deepcopy(res["data"])
    bad["methods"]["M3_real2sim_boundary"]["coverage_pct"] = 10.0
    g = pg.data_gate(bad)
    assert g["green"] is False


def test_oracle_gate_goes_red_when_risky_passes_the_regression_gate(res: dict) -> None:
    import copy

    bad = copy.deepcopy(res["oracle"])
    bad["candidates"]["risky"]["regression_verdict"] = "PROVEN"
    g = pg.oracle_gate(bad)
    assert g["green"] is False


def test_cli_main_reads_saved_json_and_returns_exit_code(
    tmp_path, res: dict, capsys
) -> None:
    p = tmp_path / "run.json"
    p.write_text(json.dumps(res, ensure_ascii=False), encoding="utf-8")
    old = sys.argv
    try:
        sys.argv = ["gate.py", "--json", str(p)]
        code = pg.main()
    finally:
        sys.argv = old
    out = capsys.readouterr().out
    assert code == 0
    assert "GREEN" in out and "→ 게이트" in out
