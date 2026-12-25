"""차량 SW QA #9 — 가상 기능안전 FTTI 안전예산·진단 커버리지 단위 테스트.

FTTI 예산 분해(FDTI + FRTI + 설계 여유), 최악 검출/반응 시간, 합성 FMEDA
(SPFM·LFM·PMHF), `FttiBudgetMonitor` 규칙 경계(워치독 창·태스크 지터·우선순위 역전·
진단 주기·E2E·리던던트·안전 상태 전이·예산 에피소드·LFT·커버리지·복구 홀드오프),
정상 감독 3갈래와 시나리오 12종 + 의도된 한계 1종의 탐지·복구,
게이트(625검사)를 확인한다.
"""

from __future__ import annotations

from dataclasses import replace
from typing import Any

import pytest

from experiments.vehicle_sw.ftti_safety_budget import ftti_model as F
from experiments.vehicle_sw.ftti_safety_budget import ftti_sim as M
from experiments.vehicle_sw.ftti_safety_budget import gate_ftti09 as G
from experiments.vehicle_sw.ftti_safety_budget.ftti_model import (
    BUDGET_REASONS,
    E2E_MAX_DELAY_MS,
    E2E_TIMEOUT_MS,
    FDTI_BUDGET_MS,
    FMEDA_MODES,
    FRTI_BUDGET_MS,
    FTTI_MS,
    LFM_TARGET_PCT,
    MARGIN_LIMIT_MS,
    MIN_MARGIN_MS,
    PMHF_TARGET_PER_H,
    REASON_ORDER,
    REDUNDANT_DEBOUNCE_TICKS,
    SAFE_STATE_TIMEOUT_MS,
    SPFM_TARGET_PCT,
    STALL_LIMIT_MS,
    TASK_JITTER_LIMIT_MS,
    WDT_WINDOW_MS,
    FttiBudgetMonitor,
    FttiSample,
    SafetyState,
    SplitMix64,
    compute_fmeda,
    median,
    wilson_upper_pct,
    worst_case_fdti_ms,
    worst_case_frti_ms,
    worst_case_total_ms,
)

NOMINAL = (95.758, 95.2703, 3.365e-08)


@pytest.fixture(scope="module")
def run() -> dict[str, Any]:
    """전체 실험 1회 실행 결과(약 27초)."""
    return M.run_experiment()


@pytest.fixture(scope="module")
def gate_checks(run: dict[str, Any]) -> list[dict[str, Any]]:
    return G.evaluate(run)


# ── 스트림 헬퍼 ─────────────────────────────────────────────────────────────
def _nominal(n: int, *, p: int = 0) -> list[FttiSample]:
    out: list[FttiSample] = []
    for t in range(n):
        task = t >= p and (t - p) % 5 == 0
        sample = t % 2 == 0
        arrivals: tuple[tuple[bool, float], ...] = (
            ((True, 3.0),) if sample and t >= 2 else ()
        )
        lft = ""
        if t >= 2 and (t - 2) % 50 == 0:
            lft = "pass"
        fmeda = NOMINAL if (t >= 1 and (t - 1) % 20 == 0) else None
        out.append(
            FttiSample(
                t_ms=t,
                task_tick=task,
                wdt_service=task,
                diag_run=task,
                sample_tick=sample,
                plausible=True,
                sample_t_ms=t,
                redundant_ok=True,
                e2e_arrivals=arrivals,
                lft_result=lft,
                fmeda=fmeda,
            )
        )
    return out


def _apply(
    seq: list[FttiSample],
    t0: int,
    t1: int,
    **changes: Any,
) -> list[FttiSample]:
    return [
        replace(s, **changes) if t0 <= s.t_ms < t1 else s for s in seq
    ]


def _run(seq: list[FttiSample]) -> FttiBudgetMonitor:
    mon = FttiBudgetMonitor()
    for s in seq:
        mon.step(s)
    return mon


def _first(mon: FttiBudgetMonitor) -> tuple[int | None, str | None]:
    if not mon.detections:
        return None, None
    d = mon.detections[0]
    return d.t_ms, d.reason


# ── 모델: 예산·최악 시간 ────────────────────────────────────────────────────
def test_budget_split_sums_to_ftti() -> None:
    assert FDTI_BUDGET_MS + FRTI_BUDGET_MS == FTTI_MS
    assert FTTI_MS == 100.0


def test_margin_limit_is_ftti_minus_min_margin() -> None:
    assert MIN_MARGIN_MS == 20.0
    assert MARGIN_LIMIT_MS == 80.0 == FTTI_MS - MIN_MARGIN_MS


def test_worst_case_fdti_nominal() -> None:
    assert worst_case_fdti_ms() == 14.0


def test_worst_case_frti_nominal() -> None:
    assert worst_case_frti_ms() == 16.0


def test_worst_case_total_and_margin() -> None:
    assert worst_case_total_ms() == 30.0
    assert FTTI_MS - worst_case_total_ms() == 70.0


def test_worst_case_slow_debounce() -> None:
    assert worst_case_fdti_ms(14) == 69.0
    assert worst_case_fdti_ms(11) == 54.0


def test_worst_case_actuator_lag() -> None:
    assert worst_case_frti_ms(45.0) == 49.0
    assert worst_case_frti_ms(28.0) == 32.0


def test_worst_case_margin_scenario_total() -> None:
    assert worst_case_total_ms(11, 28.0) == 86.0
    assert worst_case_total_ms(11, 28.0) > MARGIN_LIMIT_MS


def test_worst_case_monotonic_in_debounce() -> None:
    vals = [worst_case_fdti_ms(d) for d in range(1, 20)]
    assert vals == sorted(vals)
    assert vals[0] == 4.0


# ── 모델: FMEDA ─────────────────────────────────────────────────────────────
def test_fmeda_total_and_categories() -> None:
    nom = compute_fmeda()
    assert nom["total_fit"] == 752.0
    assert nom["spf_fit"] == 405.0
    assert nom["rf_fit"] == 10.0
    assert nom["mpf_latent_fit"] == 25.0
    assert nom["mpf_perceived_fit"] == 12.0
    assert nom["safe_fit"] == 300.0
    assert sum(nom[k] for k in ("spf_fit", "rf_fit", "mpf_latent_fit",
                                "mpf_perceived_fit", "safe_fit")) == 752.0


def test_fmeda_nominal_metrics() -> None:
    nom = compute_fmeda()
    assert round(nom["spf_residual_fit"], 3) == 21.9
    assert round(nom["latent_residual_fit"], 3) == 1.75
    assert round(nom["spfm_pct"], 3) == 95.758
    assert round(nom["lfm_pct"], 4) == 95.2703
    assert round(nom["pmhf_per_h"], 12) == 3.365e-08


def test_fmeda_degraded_metrics() -> None:
    deg = compute_fmeda(dc_overrides={M.DEGRADED_MODE_KEY: M.DEGRADED_DC})
    assert round(deg["spf_residual_fit"], 3) == 78.3
    assert round(deg["spfm_pct"], 3) == 88.258
    assert round(deg["lfm_pct"], 4) == 95.2703
    assert round(deg["pmhf_per_h"], 12) == 9.005e-08


def test_fmeda_nominal_meets_asil_b_targets() -> None:
    nom = compute_fmeda()
    assert nom["spfm_pct"] >= SPFM_TARGET_PCT == 90.0
    assert nom["lfm_pct"] >= LFM_TARGET_PCT == 60.0
    assert nom["pmhf_per_h"] < PMHF_TARGET_PER_H == 1e-7


def test_fmeda_degraded_fails_spfm_only() -> None:
    deg = compute_fmeda(dc_overrides={M.DEGRADED_MODE_KEY: M.DEGRADED_DC})
    assert deg["spfm_pct"] < SPFM_TARGET_PCT
    assert deg["lfm_pct"] >= LFM_TARGET_PCT
    assert deg["pmhf_per_h"] < PMHF_TARGET_PER_H


def test_fmeda_override_other_mode() -> None:
    other = compute_fmeda(dc_overrides={"torque_adc_stuck": 0.45})
    assert round(other["spf_residual_fit"], 3) == 59.5
    assert round(other["spfm_pct"], 3) == 90.758


def test_fmeda_jitter_positive_moves_metrics() -> None:
    jit = compute_fmeda(dc_jitter=[0.005] * len(FMEDA_MODES))
    assert round(jit["spf_residual_fit"], 3) == 19.875
    assert round(jit["latent_residual_fit"], 3) == 1.625
    assert round(jit["spfm_pct"], 4) == 96.0273
    assert round(jit["lfm_pct"], 4) == 95.6081
    assert round(jit["pmhf_per_h"], 12) == 3.15e-08


def test_fmeda_jitter_clamps_low() -> None:
    clamp = compute_fmeda(dc_jitter=[-2.0] * len(FMEDA_MODES))
    assert round(clamp["spf_residual_fit"], 3) == 405.0
    assert round(clamp["spfm_pct"], 4) == 44.8138


def test_fmeda_full_coverage_leaves_rf_only() -> None:
    full = compute_fmeda(
        dc_overrides={m.key: 1.0 for m in FMEDA_MODES}
    )
    assert round(full["spf_residual_fit"], 3) == 0.0
    assert round(full["latent_residual_fit"], 3) == 0.0
    assert round(full["pmhf_per_h"], 12) == 1e-08
    assert round(full["spfm_pct"], 4) == round(100.0 * (1.0 - 10.0 / 752.0), 4)


def test_fmeda_lfm_formula_independent_of_spf() -> None:
    deg = compute_fmeda(dc_overrides={M.DEGRADED_MODE_KEY: 0.0})
    nom = compute_fmeda()
    assert deg["lfm_pct"] == nom["lfm_pct"]
    assert deg["spfm_pct"] < nom["spfm_pct"]


def test_fmeda_modes_are_well_formed() -> None:
    keys = [m.key for m in FMEDA_MODES]
    assert len(keys) == 12 == len(set(keys))
    cats = [m.category for m in FMEDA_MODES]
    assert cats.count("SPF") == 7
    assert cats.count("RF") == 1
    assert cats.count("MPF_latent") == 2
    assert cats.count("MPF_perceived") == 1
    assert cats.count("safe") == 1
    assert FMEDA_MODES[0].key == "torque_sensor_drift"
    assert FMEDA_MODES[0].fit == 120.0
    assert FMEDA_MODES[0].dc == 0.92


def test_reason_order_and_budget_reasons() -> None:
    assert len(REASON_ORDER) == 17
    assert REASON_ORDER[0] == "watchdog_window_miss"
    assert len(set(REASON_ORDER)) == 17
    assert BUDGET_REASONS == {
        "fdti_budget_exceeded",
        "frti_budget_exceeded",
        "ftti_margin_violation",
    }
    for r in BUDGET_REASONS:
        assert r in REASON_ORDER


def test_splitmix_deterministic() -> None:
    a = SplitMix64(20261233)
    b = SplitMix64(20261233)
    assert [a.next_u64() for _ in range(5)] == [b.next_u64() for _ in range(5)]
    assert SplitMix64(0).next_u64() == 0xE220A8397B1DCDAF


def test_splitmix_randrange_bounds() -> None:
    rng = SplitMix64(7)
    vals = [rng.randrange(3, 18) for _ in range(500)]
    assert min(vals) == 3
    assert max(vals) == 17
    with pytest.raises(ValueError):
        rng.randrange(5, 5)


def test_median_and_wilson() -> None:
    assert median([3.0, 1.0, 2.0]) == 2.0
    assert median([1.0, 2.0, 3.0, 4.0]) == 2.5
    assert round(wilson_upper_pct(0, 600), 4) == 0.6362
    assert round(wilson_upper_pct(0, 200), 4) == 1.8846
    assert wilson_upper_pct(1, 0) == 100.0


def test_safety_state_values() -> None:
    assert [s.value for s in SafetyState] == ["nominal", "active"]


def test_constants_bundle() -> None:
    assert (E2E_MAX_DELAY_MS, E2E_TIMEOUT_MS, WDT_WINDOW_MS) == (10.0, 20.0, 20.0)
    assert TASK_JITTER_LIMIT_MS == 7.0
    assert STALL_LIMIT_MS == 15.0
    assert SAFE_STATE_TIMEOUT_MS == 30.0
    assert REDUNDANT_DEBOUNCE_TICKS == 2


# ── 모니터: 기준선 ──────────────────────────────────────────────────────────
def test_monitor_baseline_clean() -> None:
    mon = _run(_nominal(300))
    assert mon.detections == []
    assert mon.state is SafetyState.NOMINAL
    assert mon.peak_task_interval_ms == 5
    assert mon.peak_wdt_gap_ms == 5
    assert mon.peak_diag_gap_ms == 5
    assert mon.peak_e2e_delay_ms == 3.0


def test_monitor_unknown_reason_is_false() -> None:
    mon = FttiBudgetMonitor()
    assert mon._active_condition("no_such_reason", 0) is False


# ── 모니터: 워치독 ──────────────────────────────────────────────────────────
def test_monitor_watchdog_boundary_ok() -> None:
    seq = _apply(_nominal(120), 50, 65, wdt_service=False)
    mon = _run(seq)
    assert mon.detections == []
    assert mon.peak_wdt_gap_ms == 20


def test_monitor_watchdog_detect() -> None:
    seq = _apply(_nominal(250), 50, 70, wdt_service=False)
    mon = _run(seq)
    assert _first(mon) == (66, "watchdog_window_miss")
    assert mon.peak_wdt_gap_ms > WDT_WINDOW_MS


def test_monitor_watchdog_recovery() -> None:
    seq = _apply(_nominal(250), 50, 70, wdt_service=False)
    mon = _run(seq)
    assert mon.cleared_at_ms == 169
    assert mon.clear_count == 1


# ── 모니터: 태스크 지터·우선순위 역전 ───────────────────────────────────────
def test_monitor_jitter_boundary_ok() -> None:
    seq = _nominal(250)
    seq[50] = replace(seq[50], task_tick=False)
    seq[52] = replace(seq[52], task_tick=True, wdt_service=True, diag_run=True)
    mon = _run(seq)
    assert mon.detections == []
    assert mon.peak_task_interval_ms == 7
    assert mon.peak_task_interval_ms <= TASK_JITTER_LIMIT_MS


def test_monitor_jitter_detect() -> None:
    seq = _nominal(250)
    seq[50] = replace(seq[50], task_tick=False)
    seq[53] = replace(
        seq[53], task_tick=True, wdt_service=True, diag_run=True
    )
    mon = _run(seq)
    assert _first(mon) == (53, "cpu_load_jitter_spike")


def test_monitor_jitter_recovery_hold() -> None:
    seq = _nominal(250)
    seq[50] = replace(seq[50], task_tick=False)
    seq[53] = replace(
        seq[53], task_tick=True, wdt_service=True, diag_run=True
    )
    mon = _run(seq)
    assert mon.cleared_at_ms == 154
    assert mon.clear_count == 1


def test_monitor_stall_detect() -> None:
    seq = _nominal(250)
    for t in (50, 55, 60, 65):
        seq[t] = replace(
            seq[t], task_tick=False, wdt_service=False, diag_run=False
        )
    seq[70] = replace(
        seq[70], task_tick=True, wdt_service=True, diag_run=True
    )
    mon = _run(seq)
    assert _first(mon) == (61, "priority_inversion_stall")
    assert mon.peak_task_interval_ms == 25


def test_monitor_stall_recovery() -> None:
    seq = _nominal(250)
    for t in (50, 55, 60, 65):
        seq[t] = replace(
            seq[t], task_tick=False, wdt_service=False, diag_run=False
        )
    seq[70] = replace(
        seq[70], task_tick=True, wdt_service=True, diag_run=True
    )
    mon = _run(seq)
    assert mon.cleared_at_ms == 174


# ── 모니터: 진단 주기 ───────────────────────────────────────────────────────
def test_monitor_diag_boundary_ok() -> None:
    seq = _nominal(120)
    for t in (50, 55):
        seq[t] = replace(seq[t], diag_run=False)
    mon = _run(seq)
    assert mon.detections == []
    assert mon.peak_diag_gap_ms == 15


def test_monitor_diag_detect() -> None:
    seq = _nominal(250)
    for t in (50, 55, 60):
        seq[t] = replace(seq[t], diag_run=False)
    seq[61] = replace(seq[61], diag_run=True)
    mon = _run(seq)
    assert _first(mon) == (61, "diagnostic_period_too_long")


def test_monitor_diag_recovery() -> None:
    seq = _nominal(250)
    for t in (50, 55, 60):
        seq[t] = replace(seq[t], diag_run=False)
    seq[61] = replace(seq[61], diag_run=True)
    mon = _run(seq)
    assert mon.cleared_at_ms == 164


# ── 모니터: E2E ─────────────────────────────────────────────────────────────
def test_monitor_e2e_crc_only() -> None:
    seq = list(_nominal(120))
    seq[50] = replace(seq[50], e2e_arrivals=((False, 3.0),))
    mon = _run(seq)
    assert _first(mon) == (50, "e2e_crc_error")


def test_monitor_e2e_delay_boundary_ok() -> None:
    seq = [
        replace(s, e2e_arrivals=((True, 10.0),)) if s.e2e_arrivals else s
        for s in _nominal(120)
    ]
    mon = _run(seq)
    assert mon.detections == []
    assert mon.peak_e2e_delay_ms == 10.0


def test_monitor_e2e_delay_detect() -> None:
    seq = [
        replace(s, e2e_arrivals=((True, 10.5),)) if s.e2e_arrivals else s
        for s in _nominal(120)
    ]
    mon = _run(seq)
    assert _first(mon) == (2, "e2e_delay_exceeded")


def test_monitor_e2e_compound() -> None:
    seq = list(_nominal(120))
    seq[50] = replace(seq[50], e2e_arrivals=((False, 12.0),))
    mon = _run(seq)
    assert _first(mon) == (50, "e2e_crc_delay_violation")


def test_monitor_e2e_timeout() -> None:
    seq = list(_nominal(150))
    for t in range(50, 100, 2):
        seq[t] = replace(seq[t], e2e_arrivals=())
    mon = _run(seq)
    assert _first(mon) == (69, "e2e_message_timeout")


# ── 모니터: 리던던트 경로 ───────────────────────────────────────────────────
def test_monitor_redundant_single_tick_ok() -> None:
    seq = _apply(_nominal(200), 50, 52, redundant_ok=False)
    mon = _run(seq)
    assert mon.detections == []


def test_monitor_redundant_two_ticks_detect() -> None:
    seq = _apply(_nominal(200), 50, 62, redundant_ok=False)
    mon = _run(seq)
    assert _first(mon) == (55, "redundant_path_cut")
    assert mon.peak_redundant_fail_ticks == 3


def test_monitor_redundant_recovery() -> None:
    seq = _apply(_nominal(200), 50, 62, redundant_ok=False)
    mon = _run(seq)
    assert mon.cleared_at_ms == 164


# ── 모니터: 잠재 고장 시험(LFT) ─────────────────────────────────────────────
def test_monitor_latent_detect() -> None:
    seq = list(_nominal(320))
    seq[52] = replace(seq[52], lft_result="fail")
    mon = _run(seq)
    assert _first(mon) == (52, "latent_mpf_detected")


def test_monitor_latent_recovery() -> None:
    seq = list(_nominal(320))
    seq[52] = replace(seq[52], lft_result="fail")
    mon = _run(seq)
    assert mon.cleared_at_ms == 201


# ── 모니터: FMEDA 커버리지 ──────────────────────────────────────────────────
def test_monitor_spfm_detect() -> None:
    seq = list(_nominal(120))
    seq[21] = replace(seq[21], fmeda=(88.0, 95.0, 9e-8))
    mon = _run(seq)
    assert _first(mon) == (21, "spfm_dc_below_target")


def test_monitor_fmeda_boundary_ok() -> None:
    seq = list(_nominal(120))
    seq[21] = replace(seq[21], fmeda=(90.0, 60.0, 1e-7))
    mon = _run(seq)
    assert mon.detections == []


def test_monitor_lfm_detect() -> None:
    seq = list(_nominal(120))
    seq[21] = replace(seq[21], fmeda=(95.0, 59.9, 3e-8))
    assert _first(_run(seq)) == (21, "lfm_below_target")


def test_monitor_pmhf_detect() -> None:
    seq = list(_nominal(120))
    seq[21] = replace(seq[21], fmeda=(95.0, 95.0, 1.01e-7))
    assert _first(_run(seq)) == (21, "pmhf_above_target")


def test_monitor_fmeda_priority() -> None:
    seq = list(_nominal(120))
    seq[21] = replace(seq[21], fmeda=(85.0, 55.0, 2e-7))
    assert _first(_run(seq)) == (21, "spfm_dc_below_target")


# ── 모니터: 예산 에피소드 ───────────────────────────────────────────────────
def _episode_stream(
    *,
    end_ms: int = 300,
    debounce_cycles: int = 3,
    off: tuple[int, int] = (50, 90),
    ack_at: int | None = 62,
    reach_at: int | None = 76,
) -> list[FttiSample]:
    seq = _apply(_nominal(end_ms), off[0], off[1], plausible=False)
    if ack_at is not None and ack_at < end_ms:
        seq[ack_at] = replace(seq[ack_at], safe_state_ack=True)
    if reach_at is not None and reach_at < end_ms:
        seq[reach_at] = replace(seq[reach_at], safe_state_reached=True)
    return seq


def test_monitor_episode_compliant() -> None:
    mon = FttiBudgetMonitor()
    for s in _episode_stream():
        mon.step(s)
    assert mon.detections == []
    assert len(mon.episodes) == 1
    ep = mon.episodes[0]
    assert (ep.fdti_ms, ep.frti_ms, ep.total_ms, ep.margin_ms) == (
        10, 16, 26, 74
    )
    assert ep.verdict == "compliant"


def test_monitor_episode_fdti_boundary_ok() -> None:
    mon = FttiBudgetMonitor(debounce_cycles=13)
    for s in _episode_stream(
        debounce_cycles=13, off=(50, 200), ack_at=112, reach_at=126
    ):
        mon.step(s)
    assert mon.detections == []
    assert mon.episodes[0].fdti_ms == 60
    assert mon.episodes[0].verdict == "compliant"


def test_monitor_episode_fdti_overrun() -> None:
    mon = FttiBudgetMonitor(debounce_cycles=14)
    for s in _episode_stream(
        debounce_cycles=14, off=(50, 250), ack_at=117, reach_at=131
    ):
        mon.step(s)
    assert _first(mon) == (131, "fdti_budget_exceeded")
    assert mon.episodes[0].fdti_ms == 65
    assert mon.episodes[0].verdict == "fdti_budget_exceeded"


def test_monitor_episode_frti_boundary_ok() -> None:
    mon = FttiBudgetMonitor()
    for s in _episode_stream(off=(50, 150), ack_at=62, reach_at=100):
        mon.step(s)
    assert mon.detections == []
    assert mon.episodes[0].frti_ms == 40


def test_monitor_episode_frti_overrun() -> None:
    mon = FttiBudgetMonitor()
    for s in _episode_stream(off=(50, 150), ack_at=62, reach_at=101):
        mon.step(s)
    assert _first(mon) == (101, "frti_budget_exceeded")
    assert mon.episodes[0].frti_ms == 41


def test_monitor_episode_margin_boundary_ok() -> None:
    mon = FttiBudgetMonitor(debounce_cycles=11)
    for s in _episode_stream(
        end_ms=400, debounce_cycles=11, off=(50, 300),
        ack_at=102, reach_at=130,
    ):
        mon.step(s)
    assert mon.detections == []
    assert mon.episodes[0].total_ms == 80
    assert mon.episodes[0].margin_ms == 20
    assert mon.episodes[0].verdict == "compliant"


def test_monitor_episode_margin_violation() -> None:
    mon = FttiBudgetMonitor(debounce_cycles=11)
    for s in _episode_stream(
        end_ms=400, debounce_cycles=11, off=(50, 300),
        ack_at=102, reach_at=131,
    ):
        mon.step(s)
    assert _first(mon) == (131, "ftti_margin_violation")
    assert mon.episodes[0].total_ms == 81
    assert mon.episodes[0].margin_ms == 19


def test_monitor_episode_priority_fdti_over_frti() -> None:
    mon = FttiBudgetMonitor(debounce_cycles=14)
    for s in _episode_stream(
        end_ms=400, debounce_cycles=14, off=(50, 300),
        ack_at=117, reach_at=160,
    ):
        mon.step(s)
    assert _first(mon) == (160, "fdti_budget_exceeded")


def test_monitor_episode_close_after_fault_clears() -> None:
    mon = FttiBudgetMonitor()
    for s in _episode_stream(off=(50, 90), ack_at=62, reach_at=76):
        mon.step(s)
    assert mon.in_episode is False
    assert mon.safe_request_t is None


def test_monitor_episode_short_glitch_aborts() -> None:
    # 디바운스 3주기를 못 채우고 정상으로 돌아오면 에피소드가 아니다
    seq = _apply(_nominal(200), 50, 56, plausible=False)
    mon = _run(seq)
    assert mon.episodes == []
    assert mon.detections == []


# ── 모니터: 안전 상태 전이 고착 ──────────────────────────────────────────────
def test_monitor_stuck_detect() -> None:
    seq = _apply(_nominal(420), 50, 300, plausible=False)
    mon = _run(seq)
    assert _first(mon) == (91, "safe_state_transition_stuck")


def test_monitor_stuck_ack_prevents_flag() -> None:
    seq = _apply(_nominal(300), 50, 200, plausible=False)
    seq[62] = replace(seq[62], safe_state_ack=True)
    mon = _run(seq)
    assert mon.detections == []


def test_monitor_stuck_retry_recovery_and_verdict() -> None:
    seq = _apply(_nominal(420), 50, 300, plausible=False)
    seq[310] = replace(seq[310], safe_state_ack=True)
    seq[310] = replace(seq[310], safe_state_reached=True)
    mon = _run(seq)
    assert mon.cleared_at_ms == 409
    assert mon.episodes[0].verdict == "stuck_attributed"
    assert len(mon.detections) == 1


def test_monitor_latch_ignores_other_conditions() -> None:
    # 고착 래치 중에는 워치독 누락이 겹쳐도 새 탐지로 세지 않는다
    seq = _apply(_nominal(420), 50, 300, plausible=False)
    seq[310] = replace(seq[310], safe_state_ack=True)
    seq[310] = replace(seq[310], safe_state_reached=True)
    mon = _run(seq)
    assert len(mon.detections) == 1
    assert mon.detections[0].reason == "safe_state_transition_stuck"
    assert mon.clear_count == 1
    assert mon.state is SafetyState.NOMINAL


# ── 시뮬레이션: 단일 시행 ───────────────────────────────────────────────────
def test_trial_seed_unique_and_stable() -> None:
    s = {M._trial_seed(M.BASE_SEED, 2, t) for t in range(50)}
    assert len(s) == 50
    assert M._trial_seed(M.BASE_SEED, 2, 0) == M._trial_seed(M.BASE_SEED, 2, 0)


def test_normal_suites_and_pulses_defined() -> None:
    assert M.NORMAL_SUITES == (
        "normal_quiet_supervision",
        "normal_compliant_budget_episodes",
        "normal_episodes_with_benign_jitter",
    )
    assert set(M.NORMAL_PULSES) == set(M.NORMAL_SUITES)
    assert set(M.NORMAL_LATE) == set(M.NORMAL_SUITES)
    for windows in M.NORMAL_PULSES.values():
        for a, b in windows:
            assert 0 < a < b < M.NORMAL_END_MS


def test_scenario_windows_inside_run() -> None:
    for spec in M.SCENARIOS:
        assert M.FAULT_START_MS < spec.window_end_ms <= M.SCENARIO_END_MS
    assert M.FAULT_START_MS == 400
    assert M.INJECT_END_MS == 700
    assert M.SCENARIO_END_MS == 1050


def test_scenario_key_set() -> None:
    keys = [s.key for s in M.SCENARIOS]
    assert len(keys) == 13 == len(set(keys))
    detected = [s for s in M.SCENARIOS if s.detection == "detected"]
    assert len(detected) == 12
    assert [s.key for s in M.SCENARIOS if s.detection == "limitation"] == [
        G.LIMITATION_KEY
    ]
    for spec in detected:
        assert spec.expected_reason in REASON_ORDER


@pytest.mark.parametrize("suite", list(M.NORMAL_SUITES))
def test_single_normal_trial_clean(suite: str) -> None:
    row = M._run_normal_once(suite, 12345)
    assert row["detections"] == 0
    assert row["violated_episodes"] == 0
    assert row["final_state_ok"] == 1.0
    assert row["min_spfm_pct"] >= SPFM_TARGET_PCT
    assert row["max_pmhf_per_h"] < PMHF_TARGET_PER_H


@pytest.mark.parametrize(
    "key", [s.key for s in M.SCENARIOS if s.detection == "detected"]
)
def test_single_scenario_trial_detects_and_recovers(key: str) -> None:
    out = M.run_trial(key, 777, inject=True)
    spec = M.SCENARIO_BY_KEY[key]
    assert out.detected is True
    assert out.reason == spec.expected_reason
    assert out.checks and all(out.checks.values())
    assert out.final_state == "nominal"
    assert out.cleared is True
    assert out.detections == 1


@pytest.mark.parametrize(
    "key", [s.key for s in M.SCENARIOS if s.detection == "detected"]
)
def test_single_scenario_control_clean(key: str) -> None:
    out = M.run_trial(key, 777, inject=False)
    assert out.detected is False
    assert out.final_state == "nominal"
    assert out.checks == {"control_clean": True}


def test_limitation_trial_unseen_with_bias() -> None:
    out = M.run_trial(G.LIMITATION_KEY, 777, inject=True)
    assert out.detected is False
    assert out.checks == {
        "no_detection": True,
        "final_nominal": True,
        "bias_recorded": True,
    }
    assert out.bias_pct == pytest.approx(5.6)


def test_single_trial_slow_debounce_episode() -> None:
    out = M.run_trial("fdti_overrun_slow_debounce", 777, inject=True)
    assert out.latency_ms == 84.0
    assert out.violating_episode == {
        "fdti_ms": 68.0,
        "frti_ms": 16.0,
        "total_ms": 84.0,
        "margin_ms": 16.0,
    }
    assert out.recovery_ms == 373


def test_single_trial_actuator_lag_episode() -> None:
    out = M.run_trial("frti_overrun_actuator_lag", 777, inject=True)
    assert out.violating_episode == {
        "fdti_ms": 13.0,
        "frti_ms": 49.0,
        "total_ms": 62.0,
        "margin_ms": 38.0,
    }
    assert out.latency_ms == 62.0


def test_single_trial_margin_episode() -> None:
    out = M.run_trial("total_ftti_margin_violation", 777, inject=True)
    assert out.violating_episode == {
        "fdti_ms": 53.0,
        "frti_ms": 31.0,
        "total_ms": 84.0,
        "margin_ms": 16.0,
    }
    assert out.violating_episode["fdti_ms"] <= FDTI_BUDGET_MS
    assert out.violating_episode["frti_ms"] <= FRTI_BUDGET_MS
    assert out.violating_episode["total_ms"] > MARGIN_LIMIT_MS


def test_single_trial_jitter_and_stall_latency() -> None:
    jit = M.run_trial("cpu_load_jitter_spike", 777, inject=True)
    assert jit.latency_ms == 6.0
    assert jit.recovery_ms == 104
    stall = M.run_trial("priority_inversion_stall", 777, inject=True)
    assert stall.latency_ms == 14.0
    assert stall.recovery_ms == 128


def test_single_trial_watchdog_stuck_spfm() -> None:
    wdt = M.run_trial("watchdog_window_miss", 777, inject=True)
    assert wdt.latency_ms == 19.0
    stuck = M.run_trial("safe_state_transition_stuck", 777, inject=True)
    assert stuck.latency_ms == 44.0
    spfm = M.run_trial("spfm_dc_below_target", 777, inject=True)
    assert spfm.latency_ms == 3.0
    assert spfm.min_spfm_pct is not None
    assert spfm.min_spfm_pct < SPFM_TARGET_PCT


def test_single_trial_reproducible() -> None:
    a = M.run_trial("fdti_overrun_slow_debounce", 31337, inject=True)
    b = M.run_trial("fdti_overrun_slow_debounce", 31337, inject=True)
    assert a == b
    assert a.latency_ms == 84.0


# ── 벡터·계약 ───────────────────────────────────────────────────────────────
def test_vectors_budget() -> None:
    vec = M._vectors()
    b = vec["budget"]
    assert b["ftti_ms"] == 100.0
    assert b["fdti_budget_ms"] + b["frti_budget_ms"] == b["ftti_ms"]
    assert b["margin_limit_ms"] == 80.0
    assert b["nominal_fdti_wc_ms"] == 14.0
    assert b["nominal_frti_wc_ms"] == 16.0
    assert b["nominal_total_wc_ms"] == 30.0
    assert b["nominal_margin_wc_ms"] == 70.0


def test_vectors_fmeda() -> None:
    fv = M._vectors()["fmeda"]
    assert fv["total_fit"] == 752.0
    assert fv["spfm_pct_nominal"] == 95.758
    assert fv["spfm_pct_degraded"] == 88.258
    assert fv["pmhf_per_h_nominal"] == 3.365e-08
    assert fv["pmhf_per_h_degraded"] == 9.005e-08
    assert fv["degraded_dc"] == 0.45
    assert fv["spfm_target_pct"] == 90.0
    assert len(fv) == 24


def test_vectors_injection_and_timing() -> None:
    vec = M._vectors()
    inj = vec["injection"]
    assert inj["slow_debounce_cycles"] == 14
    assert inj["lag_overrun_ms"] == 45.0
    assert inj["margin_debounce_cycles"] == 11
    assert inj["margin_lag_ms"] == 28.0
    assert inj["diag_slow_ms"] == 40
    assert inj["jitter_late_ms"] == 3
    assert inj["jitter_cycles"] == 4
    assert inj["stall_ms"] == 35
    assert inj["e2e_inj_delay_min_ms"] == 11
    assert inj["e2e_inj_delay_max_ms"] == 17
    assert inj["common_cause_bias_pct"] == 5.6
    assert inj["retest_start_ms"] == 730
    assert inj["retest_end_ms"] == 790
    assert len(inj) == 24
    assert len(vec["timing"]) == 18


def test_config_contract() -> None:
    cfg = M._config(200, 200, M.BASE_SEED)
    assert cfg["tick_ms"] == 1
    assert cfg["fault_start_ms"] == 400
    assert cfg["inject_end_ms"] == 700
    assert cfg["thresholds"]["ftti_ms"] == 100.0
    assert cfg["thresholds"]["min_margin_ms"] == 20.0
    assert cfg["thresholds"]["task_jitter_limit_ms"] == 7.0
    assert len(cfg["thresholds"]) == 26
    assert len(cfg["environment"]) == 8


def test_reason_catalog_matches_order() -> None:
    catalog = M._reason_catalog()
    assert [row["reason"] for row in catalog] == list(REASON_ORDER)


# ── 전체 실험·게이트 ────────────────────────────────────────────────────────
def test_run_normal_totals(run: dict[str, Any]) -> None:
    n = run["normal"]
    assert n["trials"] == 600
    assert n["false_alarms"] == 0
    assert n["false_positive_rate_pct"] == 0.0
    assert n["wilson95_upper_pct"] == 0.6362
    assert n["ticks"] == 900_000
    assert n["episodes"] == 1000
    assert n["violated_episodes"] == 0
    assert n["suites"]["normal_compliant_budget_episodes"]["episodes"] == 600
    assert n["suites"]["normal_episodes_with_benign_jitter"]["episodes"] == 400


def test_run_normal_margins(run: dict[str, Any]) -> None:
    mg = run["normal"]["margins"]
    assert mg["peak_task_interval_ms"] < TASK_JITTER_LIMIT_MS
    assert mg["peak_wdt_gap_ms"] < WDT_WINDOW_MS
    assert mg["peak_diag_gap_ms"] < F.DIAG_MAX_DTI_MS
    assert mg["peak_e2e_delay_ms"] <= E2E_MAX_DELAY_MS
    assert mg["min_spfm_pct"] >= SPFM_TARGET_PCT
    assert mg["min_lfm_pct"] >= LFM_TARGET_PCT
    assert mg["max_pmhf_per_h"] < PMHF_TARGET_PER_H
    assert mg["min_margin_ms"] >= MIN_MARGIN_MS
    assert mg["peak_fdti_ms"] == 15.0
    assert mg["peak_frti_ms"] == 16.0


def test_run_scenarios_all_detected_and_recovered(run: dict[str, Any]) -> None:
    t = run["totals"]
    assert t["fault_scenarios"] == 13
    assert t["detected_scenarios"] == 12
    assert t["target_trials"] == 2400
    assert t["detected"] == 2400
    assert t["detection_rate_pct"] == 100.0
    assert t["recovered"] == 2400
    assert t["recovery_rate_pct"] == 100.0
    assert t["limitation_detected"] == 0
    assert t["limitation_keys"] == [G.LIMITATION_KEY]
    assert t["control_trials"] == 2600
    assert t["control_false_alarms"] == 0
    assert t["normal_false_alarms"] == 0


def test_run_scenario_order_and_reasons(run: dict[str, Any]) -> None:
    assert run["scenario_order"] == list(G.SCENARIO_CONTRACT) + [
        G.LIMITATION_KEY
    ]
    for key, exp in G.SCENARIO_CONTRACT.items():
        scn = run["scenarios"][key]
        assert scn["reason_counts"] == {exp["reason"]: 200}
        assert scn["final_status_counts"] == {"nominal": 200}
        assert scn["control_false_alarms"] == 0
        assert scn["control_reason_counts"] == {}
        assert all(v == 200 for v in scn["check_counts"].values())


def test_run_episode_decomposition(run: dict[str, Any]) -> None:
    slow = run["scenarios"]["fdti_overrun_slow_debounce"]["violating_episode"]
    assert slow["fdti_ms"]["min"] > FDTI_BUDGET_MS
    assert slow["fdti_ms"]["min"] == 65.0
    assert slow["fdti_ms"]["max"] == 69.0
    lag = run["scenarios"]["frti_overrun_actuator_lag"]["violating_episode"]
    assert lag["frti_ms"]["min"] > FRTI_BUDGET_MS
    assert lag["frti_ms"]["min"] == 48.0
    assert lag["frti_ms"]["max"] == 49.0
    assert lag["fdti_ms"]["max"] <= FDTI_BUDGET_MS
    margin = run["scenarios"]["total_ftti_margin_violation"][
        "violating_episode"
    ]
    assert margin["fdti_ms"]["max"] <= FDTI_BUDGET_MS
    assert margin["frti_ms"]["max"] <= FRTI_BUDGET_MS
    assert margin["total_ms"]["min"] > MARGIN_LIMIT_MS
    assert margin["margin_ms"]["max"] < MIN_MARGIN_MS


def test_run_limitation_unseen(run: dict[str, Any]) -> None:
    lim = run["scenarios"][G.LIMITATION_KEY]
    assert lim["detected"] == 0
    assert lim["latency_ms"] is None
    assert lim["reason_counts"] == {}
    assert lim["check_counts"] == {
        "no_detection": 200,
        "final_nominal": 200,
        "bias_recorded": 200,
    }
    assert lim["bias_pct"]["median"] == 5.6
    assert lim["control_false_alarms"] == 0


def test_gate_all_checks_pass(gate_checks: list[dict[str, Any]]) -> None:
    failed = [c for c in gate_checks if not c["ok"]]
    assert failed == []
    assert len(gate_checks) == 625


def test_gate_group_counts(gate_checks: list[dict[str, Any]]) -> None:
    groups = G._group_summary(gate_checks)
    assert groups["model"] == {"passed": 86, "total": 86}
    assert groups["monitor"] == {"passed": 63, "total": 63}
    assert groups["normal"] == {"passed": 75, "total": 75}
    assert groups["scenario"] == {"passed": 260, "total": 260}
    assert groups["contract"] == {"passed": 137, "total": 137}
    assert groups["replay"] == {"passed": 4, "total": 4}


def test_gate_ids_unique(gate_checks: list[dict[str, Any]]) -> None:
    ids = [c["id"] for c in gate_checks]
    assert len(ids) == len(set(ids))
