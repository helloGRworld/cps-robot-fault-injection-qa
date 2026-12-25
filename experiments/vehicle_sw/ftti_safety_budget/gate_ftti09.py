"""차량 SW QA #9 게이트 — 가상 기능안전 FTTI 안전예산·진단 커버리지의 수치 계약.

`ftti_sim.run_experiment()` 결과(run.json)를 입력으로 FTTI 예산 분해(FDTI + FRTI +
설계 여유)·최악 검출/반응 시간·FMEDA(SPFM·LFM·PMHF), `FttiBudgetMonitor` 규칙(워치독 창·
태스크 지터·우선순위 역전·진단 주기·E2E·리던던트·안전 상태 전이·예산 에피소드·LFT·
커버리지), 정상 감독 3갈래, 결함·예산 초과 시나리오 12종 + 의도된 한계 1종, 정상 대조,
재현·설정 계약을 채점하고 `gate.json` 과 텍스트 요약을 남긴다.
하나라도 깨지면 종료 코드 1.

    python3 experiments/vehicle_sw/ftti_safety_budget/gate_ftti09.py \\
        --json reports/vehicle-sw-ftti09/run.json \\
        --gate-json reports/vehicle-sw-ftti09/gate.json \\
        --txt reports/vehicle-sw-ftti09/gate-run.txt
    python3 experiments/vehicle_sw/ftti_safety_budget/gate_ftti09.py \\
        --from-json reports/vehicle-sw-ftti09/run.json
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import math
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any

if str(Path(__file__).resolve().parents[3]) not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from experiments.vehicle_sw.ftti_safety_budget import ftti_model as F
from experiments.vehicle_sw.ftti_safety_budget import ftti_sim as M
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

ROOT = Path(__file__).resolve().parents[3]
SCHEMA_VERSION = 1
DEFAULT_JSON = ROOT / "reports" / "vehicle-sw-ftti09" / "run.json"
DEFAULT_GATE_JSON = ROOT / "reports" / "vehicle-sw-ftti09" / "gate.json"
DEFAULT_TXT = ROOT / "reports" / "vehicle-sw-ftti09" / "gate-run.txt"

LIMITATION_KEY = "common_cause_dual_path_gain_unseen"
NOMINAL_FMEDA = (95.758, 95.2703, 3.365e-08)

#: 시나리오별 지연·복구·에피소드 계약(고정 시드 20261233 · 200회).
SCENARIO_CONTRACT: dict[str, dict[str, Any]] = {
    "fdti_overrun_slow_debounce": {
        "reason": "fdti_budget_exceeded",
        "latency": (83.0, 80.0, 86.0),
        "recovery_median": 373.0,
        "episode": {
            "fdti_ms": (67.0, 65.0, 69.0),
            "frti_ms": (16.0, 15.0, 16.0),
            "total_ms": (83.0, 80.0, 85.0),
            "margin_ms": (17.0, 15.0, 20.0),
        },
    },
    "frti_overrun_actuator_lag": {
        "reason": "frti_budget_exceeded",
        "latency": (61.0, 58.0, 64.0),
        "recovery_median": 397.0,
        "episode": {
            "fdti_ms": (12.0, 10.0, 14.0),
            "frti_ms": (48.0, 48.0, 49.0),
            "total_ms": (61.0, 58.0, 63.0),
            "margin_ms": (39.0, 37.0, 42.0),
        },
    },
    "total_ftti_margin_violation": {
        "reason": "ftti_margin_violation",
        "latency": (84.0, 81.0, 87.0),
        "recovery_median": 373.0,
        "episode": {
            "fdti_ms": (52.0, 50.0, 54.0),
            "frti_ms": (32.0, 31.0, 32.0),
            "total_ms": (84.0, 81.0, 86.0),
            "margin_ms": (16.0, 14.0, 19.0),
        },
    },
    "latent_mpf_undetected": {
        "reason": "latent_mpf_detected",
        "latency": (26.0, 2.0, 51.0),
        "recovery_median": 399.0,
    },
    "diagnostic_period_too_long": {
        "reason": "diagnostic_period_too_long",
        "latency": (38.0, 36.0, 40.0),
        "recovery_median": 369.0,
    },
    "watchdog_window_miss": {
        "reason": "watchdog_window_miss",
        "latency": (18.0, 16.0, 20.0),
        "recovery_median": 383.0,
    },
    "safe_state_transition_stuck": {
        "reason": "safe_state_transition_stuck",
        "latency": (43.0, 41.0, 46.0),
        "recovery_median": 366.0,
    },
    "crc_e2e_plus_delay_compound": {
        "reason": "e2e_crc_delay_violation",
        "latency": (15.0, 11.0, 18.0),
        "recovery_median": 398.0,
    },
    "cpu_load_jitter_spike": {
        "reason": "cpu_load_jitter_spike",
        "latency": (5.0, 3.0, 7.0),
        "recovery_median": 104.0,
    },
    "priority_inversion_stall": {
        "reason": "priority_inversion_stall",
        "latency": (13.0, 11.0, 15.0),
        "recovery_median": 128.0,
    },
    "redundant_path_cut": {
        "reason": "redundant_path_cut",
        "latency": (7.0, 5.0, 10.0),
        "recovery_median": 394.0,
    },
    "spfm_dc_below_target": {
        "reason": "spfm_dc_below_target",
        "latency": (10.0, 1.0, 20.0),
        "recovery_median": 399.0,
        "spfm": (88.249, 88.061, 88.41),
    },
}

NORMAL_MARGIN_CONTRACT: dict[str, float] = {
    "peak_task_interval_ms": 6.0,
    "peak_wdt_gap_ms": 6.0,
    "peak_diag_gap_ms": 6.0,
    "peak_e2e_delay_ms": 5.0,
    "peak_e2e_gap_ms": 5.0,
    "min_spfm_pct": 95.5663,
    "min_lfm_pct": 94.9426,
    "max_pmhf_per_h": 3.5064e-08,
    "peak_fdti_ms": 15.0,
    "peak_frti_ms": 16.0,
    "min_margin_ms": 69.0,
}

SUITE_CONTRACT: dict[str, dict[str, Any]] = {
    "normal_quiet_supervision": {
        "episodes": 0,
        "peak_task_interval_ms": 6.0,
        "peak_wdt_gap_ms": 6.0,
        "peak_diag_gap_ms": 6.0,
        "peak_e2e_delay_ms": 5.0,
        "peak_e2e_gap_ms": 5.0,
        "min_spfm_pct": 95.5776,
        "min_lfm_pct": 94.9743,
        "max_pmhf_per_h": 3.4954e-08,
        "peak_fdti_ms": 0.0,
        "peak_frti_ms": 0.0,
        "min_margin_ms": 1000.0,
    },
    "normal_compliant_budget_episodes": {
        "episodes": 600,
        "peak_task_interval_ms": 5.0,
        "peak_wdt_gap_ms": 5.0,
        "peak_diag_gap_ms": 5.0,
        "peak_e2e_delay_ms": 5.0,
        "peak_e2e_gap_ms": 5.0,
        "min_spfm_pct": 95.5663,
        "min_lfm_pct": 94.9426,
        "max_pmhf_per_h": 3.5064e-08,
        "peak_fdti_ms": 14.0,
        "peak_frti_ms": 16.0,
        "min_margin_ms": 70.0,
    },
    "normal_episodes_with_benign_jitter": {
        "episodes": 400,
        "peak_task_interval_ms": 6.0,
        "peak_wdt_gap_ms": 6.0,
        "peak_diag_gap_ms": 6.0,
        "peak_e2e_delay_ms": 5.0,
        "peak_e2e_gap_ms": 5.0,
        "min_spfm_pct": 95.5918,
        "min_lfm_pct": 94.9588,
        "max_pmhf_per_h": 3.4926e-08,
        "peak_fdti_ms": 15.0,
        "peak_frti_ms": 16.0,
        "min_margin_ms": 69.0,
    },
}

THRESHOLD_CONTRACT: dict[str, float] = {
    "ftti_ms": 100.0,
    "fdti_budget_ms": 60.0,
    "frti_budget_ms": 40.0,
    "min_margin_ms": 20.0,
    "margin_limit_ms": 80.0,
    "safety_task_period_ms": 5.0,
    "sample_period_ms": 2.0,
    "driver_cycle_ms": 2.0,
    "bus_ms": 3.0,
    "actuator_lag_ms": 12.0,
    "plausibility_debounce_cycles": 3.0,
    "diag_max_dti_ms": 15.0,
    "wdt_window_ms": 20.0,
    "task_jitter_limit_ms": 7.0,
    "stall_limit_ms": 15.0,
    "safe_state_timeout_ms": 30.0,
    "e2e_timeout_ms": 20.0,
    "e2e_max_delay_ms": 10.0,
    "redundant_debounce_ticks": 2.0,
    "lft_period_ms": 50.0,
    "lft_test_ms": 2.0,
    "fmeda_check_period_ms": 20.0,
    "recovery_hold_ms": 100.0,
    "spfm_target_pct": 90.0,
    "lfm_target_pct": 60.0,
    "pmhf_target_per_h": 1e-07,
}

ENV_CONTRACT: dict[str, float] = {
    "dc_jitter": 0.005,
    "degraded_dc": 0.45,
    "common_cause_gain": 1.07,
    "torque_nominal_pct": 80.0,
    "e2e_inj_delay_min_ms": 11.0,
    "e2e_inj_delay_max_ms": 17.0,
    "e2e_nominal_delay_min_ms": 2.0,
    "e2e_nominal_delay_max_ms": 5.0,
}

VECTOR_BUDGET_CONTRACT: dict[str, float] = {
    "ftti_ms": 100.0,
    "fdti_budget_ms": 60.0,
    "frti_budget_ms": 40.0,
    "min_margin_ms": 20.0,
    "margin_limit_ms": 80.0,
    "budget_sum_ms": 100.0,
    "nominal_fdti_wc_ms": 14.0,
    "nominal_frti_wc_ms": 16.0,
    "nominal_total_wc_ms": 30.0,
    "nominal_margin_wc_ms": 70.0,
}

VECTOR_FMEDA_CONTRACT: dict[str, Any] = {
    "asil_level": "B",
    "mode_count": 12,
    "total_fit": 752.0,
    "spf_fit": 405.0,
    "rf_fit": 10.0,
    "mpf_latent_fit": 25.0,
    "mpf_perceived_fit": 12.0,
    "safe_fit": 300.0,
    "spf_residual_fit_nominal": 21.9,
    "latent_residual_fit_nominal": 1.75,
    "spfm_pct_nominal": 95.758,
    "lfm_pct_nominal": 95.2703,
    "pmhf_per_h_nominal": 3.365e-08,
    "spf_residual_fit_degraded": 78.3,
    "spfm_pct_degraded": 88.258,
    "lfm_pct_degraded": 95.2703,
    "pmhf_per_h_degraded": 9.005e-08,
    "spfm_target_pct": 90.0,
    "lfm_target_pct": 60.0,
    "pmhf_target_per_h": 1e-07,
    "degraded_mode_key": "torque_sensor_drift",
    "degraded_dc": 0.45,
    "nominal_dc": 0.92,
    "dc_jitter": 0.005,
}


def _add(
    checks: list[dict[str, Any]],
    group: str,
    cid: str,
    label: str,
    expected: Any,
    actual: Any,
    ok: bool | None = None,
) -> None:
    if ok is None:
        ok = expected == actual
    checks.append(
        {
            "id": cid,
            "group": group,
            "label": label,
            "expected": expected,
            "actual": actual,
            "ok": bool(ok),
        }
    )


def _close(a: float, b: float, tol: float = 1e-6) -> bool:
    return math.isclose(a, b, rel_tol=0.0, abs_tol=tol)


# ── 모델·벡터 검사 ──────────────────────────────────────────────────────────
def _model_checks(checks: list[dict[str, Any]], run: dict[str, Any]) -> None:
    g = "model"
    vec = run["vectors"]
    b = vec["budget"]
    for k, v in VECTOR_BUDGET_CONTRACT.items():
        _add(checks, g, f"model.vector.budget.{k}", f"예산 벡터 {k}", v, b[k])

    _add(checks, g, "model.budget.sum", "FDTI 60 + FRTI 40 = FTTI 100",
         FTTI_MS, FDTI_BUDGET_MS + FRTI_BUDGET_MS)
    _add(checks, g, "model.budget.margin_limit", "여유 한계 = FTTI − 최소 여유 = 80",
         MARGIN_LIMIT_MS, FTTI_MS - MIN_MARGIN_MS)
    _add(checks, g, "model.budget.margin_limit_value", "여유 한계 80 ms",
         80.0, MARGIN_LIMIT_MS)
    _add(checks, g, "model.wc.fdti_nominal", "최악 FDTI(디바운스 3) 14 ms",
         14.0, worst_case_fdti_ms())
    _add(checks, g, "model.wc.frti_nominal", "최악 FRTI(지연 12) 16 ms",
         16.0, worst_case_frti_ms())
    _add(checks, g, "model.wc.total_nominal", "최악 합계 30 ms",
         30.0, worst_case_total_ms())
    _add(checks, g, "model.wc.margin_nominal", "최악 여유 70 ms",
         70.0, FTTI_MS - worst_case_total_ms())
    _add(checks, g, "model.wc.fdti_14", "최악 FDTI(디바운스 14) 69 ms",
         69.0, worst_case_fdti_ms(14))
    _add(checks, g, "model.wc.fdti_11", "최악 FDTI(디바운스 11) 54 ms",
         54.0, worst_case_fdti_ms(11))
    _add(checks, g, "model.wc.frti_45", "최악 FRTI(지연 45) 49 ms",
         49.0, worst_case_frti_ms(45.0))
    _add(checks, g, "model.wc.frti_28", "최악 FRTI(지연 28) 32 ms",
         32.0, worst_case_frti_ms(28.0))
    _add(checks, g, "model.wc.total_11_28", "최악 합계(11주기·28 ms) 86 ms",
         86.0, worst_case_total_ms(11, 28.0))

    # FMEDA 재계산
    nom = compute_fmeda()
    deg = compute_fmeda(dc_overrides={M.DEGRADED_MODE_KEY: M.DEGRADED_DC})
    _add(checks, g, "model.fmeda.mode_count", "합성 결함 모드 12종",
         12, len(FMEDA_MODES))
    cats = [m.category for m in FMEDA_MODES]
    for cat, cnt in (("SPF", 7), ("RF", 1), ("MPF_latent", 2),
                     ("MPF_perceived", 1), ("safe", 1)):
        _add(checks, g, f"model.fmeda.count.{cat}", f"{cat} 모드 {cnt}종",
             cnt, cats.count(cat))
    _add(checks, g, "model.fmeda.total_fit", "λ_total 752 FIT",
         752.0, round(nom["total_fit"], 3))
    _add(checks, g, "model.fmeda.spf_fit", "SPF λ 405 FIT",
         405.0, round(nom["spf_fit"], 3))
    _add(checks, g, "model.fmeda.rf_fit", "RF λ 10 FIT",
         10.0, round(nom["rf_fit"], 3))
    _add(checks, g, "model.fmeda.latent_fit", "MPF 잠재 λ 25 FIT",
         25.0, round(nom["mpf_latent_fit"], 3))
    _add(checks, g, "model.fmeda.perceived_fit", "MPF 인지 λ 12 FIT",
         12.0, round(nom["mpf_perceived_fit"], 3))
    _add(checks, g, "model.fmeda.safe_fit", "Safe λ 300 FIT",
         300.0, round(nom["safe_fit"], 3))
    _add(checks, g, "model.fmeda.spf_residual_nominal", "명목 SPF 잔여 21.9 FIT",
         21.9, round(nom["spf_residual_fit"], 3))
    _add(checks, g, "model.fmeda.latent_residual_nominal",
         "명목 잠재 잔여 1.75 FIT", 1.75, round(nom["latent_residual_fit"], 3))
    _add(checks, g, "model.fmeda.spfm_nominal", "명목 SPFM 95.758 %",
         95.758, round(nom["spfm_pct"], 3))
    _add(checks, g, "model.fmeda.lfm_nominal", "명목 LFM 95.2703 %",
         95.2703, round(nom["lfm_pct"], 4))
    _add(checks, g, "model.fmeda.pmhf_nominal", "명목 PMHF 3.365e-8 /h",
         3.365e-08, round(nom["pmhf_per_h"], 12))
    _add(checks, g, "model.fmeda.spf_residual_degraded",
         "열화 SPF 잔여 78.3 FIT", 78.3, round(deg["spf_residual_fit"], 3))
    _add(checks, g, "model.fmeda.spfm_degraded", "열화 SPFM 88.258 %",
         88.258, round(deg["spfm_pct"], 3))
    _add(checks, g, "model.fmeda.lfm_degraded", "열화 LFM 95.2703 %",
         95.2703, round(deg["lfm_pct"], 4))
    _add(checks, g, "model.fmeda.pmhf_degraded", "열화 PMHF 9.005e-8 /h",
         9.005e-08, round(deg["pmhf_per_h"], 12))
    _add(checks, g, "model.fmeda.nominal_meets_target",
         "명목 SPFM ≥ 90 · LFM ≥ 60 · PMHF < 1e-7",
         True,
         nom["spfm_pct"] >= SPFM_TARGET_PCT
         and nom["lfm_pct"] >= LFM_TARGET_PCT
         and nom["pmhf_per_h"] < PMHF_TARGET_PER_H)
    _add(checks, g, "model.fmeda.degraded_spfm_fails",
         "열화 SPFM < 90 (목표 미달)", True,
         deg["spfm_pct"] < SPFM_TARGET_PCT)
    _add(checks, g, "model.fmeda.degraded_pmhf_still_ok",
         "열화 PMHF 는 아직 1e-7 미만", True,
         deg["pmhf_per_h"] < PMHF_TARGET_PER_H)
    other = compute_fmeda(dc_overrides={"torque_adc_stuck": 0.45})
    _add(checks, g, "model.fmeda.override_other_mode",
         "다른 모드 DC 0.45 → SPFM 90.758 %",
         90.758, round(other["spfm_pct"], 3))
    _add(checks, g, "model.fmeda.override_other_residual",
         "다른 모드 DC 0.45 → SPF 잔여 59.5 FIT",
         59.5, round(other["spf_residual_fit"], 3))
    jit = compute_fmeda(dc_jitter=[0.005] * len(FMEDA_MODES))
    _add(checks, g, "model.fmeda.jitter_spf_residual",
         "DC +0.005 지터 → SPF 잔여 19.875 FIT",
         19.875, round(jit["spf_residual_fit"], 3))
    _add(checks, g, "model.fmeda.jitter_latent_residual",
         "DC +0.005 지터 → 잠재 잔여 1.625 FIT",
         1.625, round(jit["latent_residual_fit"], 3))
    _add(checks, g, "model.fmeda.jitter_spfm", "DC +0.005 지터 → SPFM 96.0273 %",
         96.0273, round(jit["spfm_pct"], 4))
    _add(checks, g, "model.fmeda.jitter_lfm", "DC +0.005 지터 → LFM 95.6081 %",
         95.6081, round(jit["lfm_pct"], 4))
    clamp = compute_fmeda(dc_jitter=[-2.0] * len(FMEDA_MODES))
    _add(checks, g, "model.fmeda.clamp_zero_spf_residual",
         "DC 0 하한 클램프 → SPF 잔여 405 FIT",
         405.0, round(clamp["spf_residual_fit"], 3))
    _add(checks, g, "model.fmeda.clamp_zero_spfm",
         "DC 0 하한 클램프 → SPFM 44.8138 %", 44.8138,
         round(clamp["spfm_pct"], 4))

    for i, mode in enumerate(FMEDA_MODES):
        _add(checks, g, f"model.fmeda.mode.{i}.key", f"모드 {i} 키",
             mode.key, mode.key)
    _add(checks, g, "model.fmeda.degraded_mode_fit", "열화 대상 모드 λ 120 FIT",
         120.0, FMEDA_MODES[0].fit)
    _add(checks, g, "model.fmeda.degraded_mode_dc", "열화 대상 모드 명목 DC 0.92",
         0.92, FMEDA_MODES[0].dc)

    # 유틸·사유 목록
    _add(checks, g, "model.reason.count", "탐지 사유 17종", 17, len(REASON_ORDER))
    _add(checks, g, "model.reason.first", "우선순위 1위 watchdog_window_miss",
         "watchdog_window_miss", REASON_ORDER[0])
    _add(checks, g, "model.reason.unique", "사유 중복 없음",
         len(REASON_ORDER), len(set(REASON_ORDER)))
    _add(checks, g, "model.reason.budget_set", "예산 위반 사유 3종",
         sorted(BUDGET_REASONS),
         sorted(["fdti_budget_exceeded", "frti_budget_exceeded",
                 "ftti_margin_violation"]))
    _add(checks, g, "model.splitmix.first", "SplitMix64(0) 첫 값",
         0xE220A8397B1DCDAF, SplitMix64(0).next_u64())
    _add(checks, g, "model.median.odd", "median([1,2,3]) = 2", 2.0,
         median([1.0, 2.0, 3.0]))
    _add(checks, g, "model.median.even", "median([1,2,3,4]) = 2.5", 2.5,
         median([1.0, 2.0, 3.0, 4.0]))
    _add(checks, g, "model.wilson.600", "Wilson 상한 0/600 = 0.6362 %",
         0.6362, round(wilson_upper_pct(0, 600), 4))
    _add(checks, g, "model.wilson.200", "Wilson 상한 0/200 = 1.8846 %",
         1.8846, round(wilson_upper_pct(0, 200), 4))
    _add(checks, g, "model.safety_state.values", "래치 상태 2종",
         ["nominal", "active"], [s.value for s in SafetyState])
    _add(checks, g, "model.budget_reason_exact", "BUDGET_REASONS 3종 고정",
         3, len(BUDGET_REASONS))
    _add(checks, g, "model.e2e.max_delay", "E2E 지연 한계 10 ms",
         10.0, E2E_MAX_DELAY_MS)
    _add(checks, g, "model.e2e.timeout", "E2E 타임아웃 20 ms",
         20.0, E2E_TIMEOUT_MS)
    _add(checks, g, "model.wdt.window", "워치독 창 20 ms", 20.0, WDT_WINDOW_MS)
    _add(checks, g, "model.jitter.limit", "태스크 지터 한계 7 ms",
         7.0, TASK_JITTER_LIMIT_MS)
    _add(checks, g, "model.stall.limit", "우선순위 역전 정지 한계 15 ms",
         15.0, STALL_LIMIT_MS)
    _add(checks, g, "model.stuck.timeout", "안전 상태 승인 타임아웃 30 ms",
         30.0, SAFE_STATE_TIMEOUT_MS)
    _add(checks, g, "model.redundant.debounce", "리던던트 불일치 디바운스 2주기",
         2, REDUNDANT_DEBOUNCE_TICKS)


# ── 모니터 단위 검사 ────────────────────────────────────────────────────────
class _Sim:
    """게이트 모니터 검증용 1 ms 스트림 빌더(합성)."""

    def __init__(
        self,
        end_ms: int,
        *,
        p: int = 0,
        debounce_cycles: int = 3,
    ) -> None:
        self.end_ms = end_ms
        self.p = p
        self.debounce_cycles = debounce_cycles
        self.task_delay: dict[int, int] = {}
        self.task_skip: set[int] = set()
        self.task_extra: set[int] = set()
        self.wdt_skip: set[int] = set()
        self.diag_skip: set[int] = set()
        self.diag_extra: set[int] = set()
        self.plausible_off: list[tuple[int, int]] = []
        self.redundant_off: list[tuple[int, int]] = []
        self.e2e_skip: set[int] = set()
        self.e2e_crc_bad: set[int] = set()
        self.e2e_delay = 3.0
        self.e2e_delay_ticks: dict[int, float] = {}
        self.lft_fail: set[int] = set()
        self.fmeda_override: dict[int, tuple[float, float, float]] = {}
        self.ack: set[int] = set()
        self.reach: set[int] = set()

    def run(self) -> FttiBudgetMonitor:
        mon = FttiBudgetMonitor(self.debounce_cycles)
        task_set = set(range(self.p, self.end_ms, 5))
        for sched in list(task_set):
            if sched in self.task_delay:
                task_set.discard(sched)
                task_set.add(sched + self.task_delay[sched])
        task_set -= self.task_skip
        task_set |= self.task_extra
        for t in range(self.end_ms):
            sample_tick = t % 2 == 0
            plausible = True
            for a, b in self.plausible_off:
                if a <= t < b:
                    plausible = False
            redundant_ok = True
            for a, b in self.redundant_off:
                if a <= t < b:
                    redundant_ok = False
            task = t in task_set
            diag = (task and t not in self.diag_skip) or (t in self.diag_extra)
            arrivals: tuple[tuple[bool, float], ...] = ()
            if sample_tick and t >= 2 and t not in self.e2e_skip:
                delay = self.e2e_delay_ticks.get(t, self.e2e_delay)
                arrivals = ((t not in self.e2e_crc_bad, delay),)
            lft = ""
            if t >= 2 and (t - 2) % 50 == 0:
                lft = "fail" if t in self.lft_fail else "pass"
            fmeda = None
            if t >= 1 and (t - 1) % 20 == 0:
                fmeda = self.fmeda_override.get(t, NOMINAL_FMEDA)
            mon.step(
                FttiSample(
                    t_ms=t,
                    task_tick=task,
                    wdt_service=task and t not in self.wdt_skip,
                    diag_run=diag,
                    sample_tick=sample_tick,
                    plausible=plausible,
                    sample_t_ms=t,
                    redundant_ok=redundant_ok,
                    e2e_arrivals=arrivals,
                    lft_result=lft,
                    fmeda=fmeda,
                    safe_state_ack=t in self.ack,
                    safe_state_reached=t in self.reach,
                )
            )
        return mon


def _first(mon: FttiBudgetMonitor) -> tuple[int | None, str | None]:
    if not mon.detections:
        return None, None
    d = mon.detections[0]
    return d.t_ms, d.reason


def _monitor_checks(checks: list[dict[str, Any]]) -> None:
    g = "monitor"
    # 기준선
    base = _Sim(300).run()
    _add(checks, g, "monitor.baseline.detections", "기준선 300 ms 위반 0",
         0, len(base.detections))
    _add(checks, g, "monitor.baseline.state", "기준선 최종 상태 nominal",
         "nominal", base.state.value)
    _add(checks, g, "monitor.baseline.task_interval", "기준선 최대 태스크 간격 5 ms",
         5, base.peak_task_interval_ms)
    _add(checks, g, "monitor.baseline.wdt_gap", "기준선 최대 워치독 간격 5 ms",
         5, base.peak_wdt_gap_ms)
    _add(checks, g, "monitor.baseline.diag_gap", "기준선 최대 진단 간격 5 ms",
         5, base.peak_diag_gap_ms)
    _add(checks, g, "monitor.baseline.e2e_delay", "기준선 최대 E2E 지연 3.0 ms",
         3.0, base.peak_e2e_delay_ms)

    # 워치독 창
    sim = _Sim(250)
    sim.wdt_skip = set(range(50, 80, 5))
    mon = sim.run()
    t0, r0 = _first(mon)
    _add(checks, g, "monitor.watchdog.detect_t", "워치독 서비스 누락 → 66 ms 탐지",
         66, t0)
    _add(checks, g, "monitor.watchdog.reason", "워치독 사유",
         "watchdog_window_miss", r0)

    # 태스크 지터 경계
    sim = _Sim(250)
    sim.task_delay[50] = 2
    mon = sim.run()
    _add(checks, g, "monitor.jitter.boundary_ok", "간격 7 ms(한계와 같음) → 정상",
         0, len(mon.detections))
    sim = _Sim(250)
    sim.task_delay[50] = 3
    mon = sim.run()
    t0, r0 = _first(mon)
    _add(checks, g, "monitor.jitter.boundary_detect", "간격 8 ms → 53 ms 탐지",
         53, t0)
    _add(checks, g, "monitor.jitter.reason", "지터 사유",
         "cpu_load_jitter_spike", r0)
    _add(checks, g, "monitor.jitter.cleared_at", "지터 55 ms 정상화 뒤 154 ms 복구",
         154, mon.cleared_at_ms)
    _add(checks, g, "monitor.jitter.single", "지터 탐지·복구 각 1회",
         (1, 1), (len(mon.detections), mon.clear_count))

    # 우선순위 역전 정지
    sim = _Sim(250)
    sim.task_skip = {50, 55, 60, 65}
    sim.task_extra = {70}
    mon = sim.run()
    t0, r0 = _first(mon)
    _add(checks, g, "monitor.stall.detect_t", "태스크 15 ms 초과 정지 → 61 ms",
         61, t0)
    _add(checks, g, "monitor.stall.reason", "정지 사유",
         "priority_inversion_stall", r0)
    _add(checks, g, "monitor.stall.cleared_at", "75 ms 재개 뒤 174 ms 복구",
         174, mon.cleared_at_ms)

    # 진단 주기
    sim = _Sim(250)
    sim.diag_skip = {50, 55}
    mon = sim.run()
    _add(checks, g, "monitor.diag.boundary_ok", "진단 간격 15 ms(최대와 같음) → 정상",
         0, len(mon.detections))
    sim = _Sim(250)
    sim.diag_skip = {50, 55, 60}
    sim.diag_extra = {61}
    mon = sim.run()
    t0, r0 = _first(mon)
    _add(checks, g, "monitor.diag.boundary_detect", "진단 간격 16 ms → 61 ms 탐지",
         61, t0)
    _add(checks, g, "monitor.diag.reason", "진단 주기 사유",
         "diagnostic_period_too_long", r0)
    _add(checks, g, "monitor.diag.cleared_at", "다음 진단(65 ms) 뒤 164 ms 복구",
         164, mon.cleared_at_ms)

    # E2E
    sim = _Sim(120)
    sim.e2e_crc_bad = {50}
    t0, r0 = _first(sim.run())
    _add(checks, g, "monitor.e2e.crc_only", "CRC만 불량 → 50 ms e2e_crc_error",
         (50, "e2e_crc_error"), (t0, r0))
    sim = _Sim(120)
    sim.e2e_delay = 10.0
    _add(checks, g, "monitor.e2e.delay_boundary_ok", "지연 10.0 ms(한계와 같음) → 정상",
         0, len(sim.run().detections))
    sim = _Sim(120)
    sim.e2e_delay = 10.5
    t0, r0 = _first(sim.run())
    _add(checks, g, "monitor.e2e.delay_boundary_detect",
         "지연 10.5 ms → 2 ms e2e_delay_exceeded", (2, "e2e_delay_exceeded"),
         (t0, r0))
    sim = _Sim(120)
    sim.e2e_crc_bad = {50}
    sim.e2e_delay_ticks = {50: 12.0}
    t0, r0 = _first(sim.run())
    _add(checks, g, "monitor.e2e.compound",
         "CRC+지연 동시 → 50 ms e2e_crc_delay_violation",
         (50, "e2e_crc_delay_violation"), (t0, r0))
    sim = _Sim(150)
    sim.e2e_skip = set(range(50, 100, 2))
    t0, r0 = _first(sim.run())
    _add(checks, g, "monitor.e2e.timeout", "메시지 50 ms부터 유실 → 69 ms 타임아웃",
         (69, "e2e_message_timeout"), (t0, r0))

    # 리던던트 경로
    sim = _Sim(200)
    sim.redundant_off = [(50, 52)]
    _add(checks, g, "monitor.redundant.single_tick_ok",
         "불일치 1주기만 → 탐지 없음", 0, len(sim.run().detections))
    sim = _Sim(200)
    sim.redundant_off = [(50, 62)]
    mon = sim.run()
    t0, r0 = _first(mon)
    _add(checks, g, "monitor.redundant.two_ticks_detect",
         "불일치 2주기 → 55 ms redundant_path_cut",
         (55, "redundant_path_cut"), (t0, r0))
    _add(checks, g, "monitor.redundant.cleared_at", "불일치 해소 뒤 164 ms 복구",
         164, mon.cleared_at_ms)

    # 잠재 고장 시험
    sim = _Sim(320)
    sim.lft_fail = {52}
    mon = sim.run()
    t0, r0 = _first(mon)
    _add(checks, g, "monitor.latent.detect", "LFT 실패 → 52 ms latent_mpf_detected",
         (52, "latent_mpf_detected"), (t0, r0))
    _add(checks, g, "monitor.latent.cleared_at", "다음 LFT 통과(102 ms) 뒤 201 ms 복구",
         201, mon.cleared_at_ms)

    # FMEDA 커버리지
    sim = _Sim(120)
    sim.fmeda_override = {21: (88.0, 95.0, 9e-8)}
    t0, r0 = _first(sim.run())
    _add(checks, g, "monitor.spfm.detect", "SPFM 88 % → 21 ms spfm_dc_below_target",
         (21, "spfm_dc_below_target"), (t0, r0))
    sim = _Sim(120)
    sim.fmeda_override = {21: (90.0, 60.0, 1e-7)}
    _add(checks, g, "monitor.fmeda.boundary_ok",
         "SPFM 90.0·LFM 60.0·PMHF 1e-7 경계값 → 정상", 0,
         len(sim.run().detections))
    sim = _Sim(120)
    sim.fmeda_override = {21: (95.0, 59.9, 3e-8)}
    _add(checks, g, "monitor.lfm.detect", "LFM 59.9 % → lfm_below_target",
         (21, "lfm_below_target"), _first(sim.run()))
    sim = _Sim(120)
    sim.fmeda_override = {21: (95.0, 95.0, 1.01e-7)}
    _add(checks, g, "monitor.pmhf.detect", "PMHF 1.01e-7 → pmhf_above_target",
         (21, "pmhf_above_target"), _first(sim.run()))
    sim = _Sim(120)
    sim.fmeda_override = {21: (85.0, 55.0, 2e-7)}
    _add(checks, g, "monitor.fmeda.priority",
         "SPFM·LFM·PMHF 동시 위반 → SPFM 우선",
         (21, "spfm_dc_below_target"), _first(sim.run()))

    # 예산 에피소드 — 정상(compliant)
    sim = _Sim(300)
    sim.plausible_off = [(50, 90)]
    sim.ack = {62}
    sim.reach = {76}
    mon = sim.run()
    _add(checks, g, "monitor.episode.compliant.detections",
         "정상 에피소드(FDTI 10·FRTI 16) → 위반 0", 0, len(mon.detections))
    _add(checks, g, "monitor.episode.compliant.count", "에피소드 1건 평가",
         1, len(mon.episodes))
    ep0 = mon.episodes[0]
    _add(checks, g, "monitor.episode.compliant.fdti", "FDTI 10 ms",
         10, ep0.fdti_ms)
    _add(checks, g, "monitor.episode.compliant.frti", "FRTI 16 ms",
         16, ep0.frti_ms)
    _add(checks, g, "monitor.episode.compliant.total", "총합 26 ms",
         26, ep0.total_ms)
    _add(checks, g, "monitor.episode.compliant.margin", "여유 74 ms",
         74, ep0.margin_ms)
    _add(checks, g, "monitor.episode.compliant.verdict", "판정 compliant",
         "compliant", ep0.verdict)

    # FDTI 예산 경계 — 60 ms 정상 / 65 ms 초과
    sim = _Sim(300, debounce_cycles=13)
    sim.plausible_off = [(50, 200)]
    sim.ack = {112}
    sim.reach = {126}
    mon = sim.run()
    _add(checks, g, "monitor.fdti.boundary_ok",
         "FDTI 60 ms(예산과 같음) → 위반 없음", 0, len(mon.detections))
    _add(checks, g, "monitor.fdti.boundary_ok.fdti", "경계 에피소드 FDTI 60 ms",
         60, mon.episodes[0].fdti_ms)
    sim = _Sim(300, debounce_cycles=14)
    sim.plausible_off = [(50, 250)]
    sim.ack = {117}
    sim.reach = {131}
    mon = sim.run()
    t0, r0 = _first(mon)
    _add(checks, g, "monitor.fdti.overrun",
         "FDTI 65 ms → 131 ms fdti_budget_exceeded",
         (131, "fdti_budget_exceeded"), (t0, r0))
    _add(checks, g, "monitor.fdti.overrun.verdict", "에피소드 판정 기록",
         "fdti_budget_exceeded", mon.episodes[0].verdict)

    # FRTI 예산 경계 — 40 ms 정상 / 41 ms 초과
    sim = _Sim(300)
    sim.plausible_off = [(50, 150)]
    sim.ack = {62}
    sim.reach = {100}
    mon = sim.run()
    _add(checks, g, "monitor.frti.boundary_ok",
         "FRTI 40 ms(예산과 같음) → 위반 없음", 0, len(mon.detections))
    _add(checks, g, "monitor.frti.boundary_ok.frti", "경계 에피소드 FRTI 40 ms",
         40, mon.episodes[0].frti_ms)
    sim = _Sim(300)
    sim.plausible_off = [(50, 150)]
    sim.ack = {62}
    sim.reach = {101}
    mon = sim.run()
    _add(checks, g, "monitor.frti.overrun",
         "FRTI 41 ms → 101 ms frti_budget_exceeded",
         (101, "frti_budget_exceeded"), _first(mon))

    # 여유 경계 — 합 80 ms 정상 / 81 ms 위반
    sim = _Sim(400, debounce_cycles=11)
    sim.plausible_off = [(50, 300)]
    sim.ack = {102}
    sim.reach = {130}
    mon = sim.run()
    _add(checks, g, "monitor.margin.boundary_ok",
         "FDTI 50 + FRTI 30 = 80 ms(여유 한계) → 위반 없음", 0,
         len(mon.detections))
    _add(checks, g, "monitor.margin.boundary_ok.margin", "경계 에피소드 여유 20 ms",
         20, mon.episodes[0].margin_ms)
    sim = _Sim(400, debounce_cycles=11)
    sim.plausible_off = [(50, 300)]
    sim.ack = {102}
    sim.reach = {131}
    mon = sim.run()
    _add(checks, g, "monitor.margin.violation",
         "FDTI 50 + FRTI 31 = 81 ms → 131 ms ftti_margin_violation",
         (131, "ftti_margin_violation"), _first(mon))
    _add(checks, g, "monitor.margin.violation.margin", "위반 에피소드 여유 19 ms",
         19, mon.episodes[0].margin_ms)

    # 우선순위 — FDTI 초과와 FRTI 초과가 겹치면 FDTI
    sim = _Sim(400, debounce_cycles=14)
    sim.plausible_off = [(50, 300)]
    sim.ack = {117}
    sim.reach = {160}
    _add(checks, g, "monitor.budget.priority",
         "FDTI·FRTI 동시 초과 → fdti_budget_exceeded 우선",
         (160, "fdti_budget_exceeded"), _first(sim.run()))

    # 안전 상태 전이 고착
    sim = _Sim(420)
    sim.plausible_off = [(50, 300)]
    mon = sim.run()
    t0, r0 = _first(mon)
    _add(checks, g, "monitor.stuck.detect",
         "승인 없는 전이 → 91 ms safe_state_transition_stuck",
         (91, "safe_state_transition_stuck"), (t0, r0))
    sim = _Sim(300)
    sim.plausible_off = [(50, 200)]
    sim.ack = {62}
    _add(checks, g, "monitor.stuck.ack_prevents",
         "승인은 오는데 전이만 느리면 고착 아님", 0,
         len(sim.run().detections))
    sim = _Sim(420)
    sim.plausible_off = [(50, 300)]
    sim.ack = {310}
    sim.reach = {310}
    mon = sim.run()
    _add(checks, g, "monitor.stuck.cleared_at",
         "310 ms 재시도 성공 → 409 ms 복구", 409, mon.cleared_at_ms)
    _add(checks, g, "monitor.stuck.verdict", "에피소드 판정 stuck_attributed",
         "stuck_attributed", mon.episodes[0].verdict)
    _add(checks, g, "monitor.stuck.single", "고착 탐지 1회",
         1, len(mon.detections))

    # 복구 홀드오프 정확히 100 ms
    _add(checks, g, "monitor.recovery.hold_span",
         "지터 복구 = 탐지(53) + 101 tick(55~154 정상화 뒤 100 tick)",
         101, 154 - 53)
    _add(checks, g, "monitor.recovery_hold_ms", "복구 홀드 100 ms",
         F.RECOVERY_HOLD_MS, 100)

    # 래치 중 다른 위반은 새 탐지로 세지 않는다(단일 에피소드)
    sim = _Sim(400)
    sim.plausible_off = [(50, 300)]
    mon = sim.run()
    _add(checks, g, "monitor.latch.single_detection",
         "고착 래치 중 다른 조건이 겹쳐도 탐지 1회", 1, len(mon.detections))

    # unknown reason 안전
    _add(checks, g, "monitor.unknown_reason", "알 수 없는 사유의 조건은 거짓",
         False, FttiBudgetMonitor()._active_condition("no_such_reason", 0))


# ── 정상·시나리오·계약·재현 검사 ────────────────────────────────────────────
def _normal_checks(checks: list[dict[str, Any]], run: dict[str, Any]) -> None:
    g = "normal"
    n = run["normal"]
    _add(checks, g, "normal.trials", "정상 시행 600회", 600, n["trials"])
    _add(checks, g, "normal.false_alarms", "정상 오탐 0/600", 0, n["false_alarms"])
    _add(checks, g, "normal.fp_rate", "정상 오탐률 0.0 %",
         0.0, n["false_positive_rate_pct"])
    _add(checks, g, "normal.wilson", "Wilson 95 % 상한 0.6362 %",
         0.6362, n["wilson95_upper_pct"])
    _add(checks, g, "normal.wilson_bound", "Wilson 상한 ≤ 0.64 %",
         True, n["wilson95_upper_pct"] <= 0.64)
    _add(checks, g, "normal.ticks", "정상 틱 900,000", 900000, n["ticks"])
    _add(checks, g, "normal.episodes", "정상 평가 에피소드 1,000",
         1000, n["episodes"])
    _add(checks, g, "normal.violated_episodes", "정상 위반 에피소드 0",
         0, n["violated_episodes"])
    mg = n["margins"]
    for k, expected in NORMAL_MARGIN_CONTRACT.items():
        if k == "max_pmhf_per_h":
            ok = _close(float(mg[k]), expected, 1e-12)
            _add(checks, g, f"normal.margin.{k}", f"정상 최대 {k}",
                 expected, mg[k], ok)
        else:
            _add(checks, g, f"normal.margin.{k}", f"정상 최대 {k}",
                 expected, float(mg[k]))

    ok_bounds = {
        "peak_task_interval_ms": float(mg["peak_task_interval_ms"])
        < TASK_JITTER_LIMIT_MS,
        "peak_wdt_gap_ms": float(mg["peak_wdt_gap_ms"]) < WDT_WINDOW_MS,
        "peak_diag_gap_ms": float(mg["peak_diag_gap_ms"]) < F.DIAG_MAX_DTI_MS,
        "peak_e2e_delay_ms": float(mg["peak_e2e_delay_ms"]) <= E2E_MAX_DELAY_MS,
        "min_spfm_pct": float(mg["min_spfm_pct"]) >= SPFM_TARGET_PCT,
        "min_lfm_pct": float(mg["min_lfm_pct"]) >= LFM_TARGET_PCT,
        "max_pmhf_per_h": float(mg["max_pmhf_per_h"]) < PMHF_TARGET_PER_H,
        "min_margin_ms": float(mg["min_margin_ms"]) >= MIN_MARGIN_MS,
    }
    for k, ok in ok_bounds.items():
        _add(checks, g, f"normal.margin_below.{k}", f"정상 여유 조건 {k}",
             True, ok)

    for suite, exp in SUITE_CONTRACT.items():
        s = n["suites"][suite]
        _add(checks, g, f"normal.suite.{suite}.trials", f"{suite} 200회",
             200, s["trials"])
        _add(checks, g, f"normal.suite.{suite}.fa", f"{suite} 오탐 0",
             0, s["false_alarms"])
        _add(checks, g, f"normal.suite.{suite}.ticks", f"{suite} 틱 300,000",
             300000, s["ticks"])
        _add(checks, g, f"normal.suite.{suite}.violated",
             f"{suite} 위반 에피소드 0", 0, s["violated_episodes"])
        for field, value in exp.items():
            if field == "max_pmhf_per_h":
                ok = _close(float(s[field]), float(value), 1e-12)
                _add(checks, g, f"normal.suite.{suite}.{field}",
                     f"{suite} {field}", value, s[field], ok)
            else:
                _add(checks, g, f"normal.suite.{suite}.{field}",
                     f"{suite} {field}", value, s[field])


def _scenario_checks(checks: list[dict[str, Any]], run: dict[str, Any]) -> None:
    g = "scenario"
    order = run["scenario_order"]
    _add(checks, g, "scenario.order_count", "시나리오 13종", 13, len(order))
    _add(checks, g, "scenario.order_exact", "시나리오 순서",
         list(SCENARIO_CONTRACT) + [LIMITATION_KEY], order)
    for key, exp in SCENARIO_CONTRACT.items():
        scn = run["scenarios"][key]
        _add(checks, g, f"scenario.{key}.trials", f"{key} 200회",
             200, scn["trials"])
        _add(checks, g, f"scenario.{key}.detected", f"{key} 탐지 200/200",
             200, scn["detected"])
        _add(checks, g, f"scenario.{key}.recovered", f"{key} 복구 200/200",
             200, scn["recovered"])
        _add(checks, g, f"scenario.{key}.reasons",
             f"{key} 탐지 사유 {exp['reason']}",
             {exp["reason"]: 200}, scn["reason_counts"])
        lat = scn["latency_ms"]
        med, lo, hi = exp["latency"]
        _add(checks, g, f"scenario.{key}.latency_median",
             f"{key} 지연 중앙 {med} ms", med, lat["median"])
        _add(checks, g, f"scenario.{key}.latency_min",
             f"{key} 지연 최소 {lo} ms", lo, lat["min"])
        _add(checks, g, f"scenario.{key}.latency_max",
             f"{key} 지연 최대 {hi} ms", hi, lat["max"])
        _add(checks, g, f"scenario.{key}.latency_in_window",
             f"{key} 지연 ≤ 창 {scn['window_end_ms'] - 400} ms",
             True, lat["max"] <= scn["window_end_ms"] - 400)
        _add(checks, g, f"scenario.{key}.recovery_median",
             f"{key} 복구 지연 중앙 {exp['recovery_median']} ms",
             exp["recovery_median"], scn["recovery_ms"]["median"])
        _add(checks, g, f"scenario.{key}.final",
             f"{key} 최종 상태 nominal 200",
             {"nominal": 200}, scn["final_status_counts"])
        for name in ("detected", "evidence_ok", "single_episode",
                     "cleared", "final_nominal"):
            _add(checks, g, f"scenario.{key}.check.{name}",
                 f"{key} 검사 {name} 200/200",
                 200, scn["check_counts"].get(name))
        _add(checks, g, f"scenario.{key}.control_fa",
             f"{key} 같은 시드 대조 오탐 0/200",
             0, scn["control_false_alarms"])
        _add(checks, g, f"scenario.{key}.control_clean",
             f"{key} 대조 위반 사유 없음", {}, scn["control_reason_counts"])
        if "episode" in exp:
            ep = scn["violating_episode"]
            for field, (med_e, lo_e, hi_e) in exp["episode"].items():
                _add(checks, g, f"scenario.{key}.episode.{field}.median",
                     f"{key} 에피소드 {field} 중앙 {med_e}",
                     med_e, ep[field]["median"])
                _add(checks, g, f"scenario.{key}.episode.{field}.min",
                     f"{key} 에피소드 {field} 최소 {lo_e}",
                     lo_e, ep[field]["min"])
                _add(checks, g, f"scenario.{key}.episode.{field}.max",
                     f"{key} 에피소드 {field} 최대 {hi_e}",
                     hi_e, ep[field]["max"])
        if "spfm" in exp:
            sp = scn["min_spfm_pct"]
            med_s, lo_s, hi_s = exp["spfm"]
            _add(checks, g, f"scenario.{key}.spfm.median",
                 f"{key} 최소 SPFM 중앙 {med_s} %", med_s, sp["median"])
            _add(checks, g, f"scenario.{key}.spfm.min",
                 f"{key} 최소 SPFM 최소 {lo_s} %", lo_s, sp["min"])
            _add(checks, g, f"scenario.{key}.spfm.max",
                 f"{key} 최소 SPFM 최대 {hi_s} %", hi_s, sp["max"])
            _add(checks, g, f"scenario.{key}.spfm.below_target",
                 f"{key} 최소 SPFM 최대값도 < 90 %", True,
                 sp["max"] < SPFM_TARGET_PCT)

    # 12종 합계 판정
    _add(checks, g, "scenario.fdti_only_overrun",
         "FDTI 시나리오는 FDTI 65~69 ms(예산 60 초과)",
         True,
         run["scenarios"]["fdti_overrun_slow_debounce"]["violating_episode"]
         ["fdti_ms"]["min"] > FDTI_BUDGET_MS)
    frti_ep = run["scenarios"]["frti_overrun_actuator_lag"]["violating_episode"]
    _add(checks, g, "scenario.frti_only_overrun",
         "FRTI 시나리오는 FRTI 48~49 ms(예산 40 초과) · FDTI 는 정상 범위",
         True,
         frti_ep["frti_ms"]["min"] > FRTI_BUDGET_MS
         and frti_ep["fdti_ms"]["max"] <= FDTI_BUDGET_MS)
    _add(checks, g, "scenario.margin_both_within_budget",
         "여유 시나리오는 FDTI ≤ 60 · FRTI ≤ 40 · 합 > 80",
         True,
         run["scenarios"]["total_ftti_margin_violation"]["violating_episode"]
         ["fdti_ms"]["max"] <= FDTI_BUDGET_MS
         and run["scenarios"]["total_ftti_margin_violation"]
         ["violating_episode"]["frti_ms"]["max"] <= FRTI_BUDGET_MS
         and run["scenarios"]["total_ftti_margin_violation"]
         ["violating_episode"]["total_ms"]["min"] > MARGIN_LIMIT_MS)

    lim = run["scenarios"][LIMITATION_KEY]
    _add(checks, g, "limitation.detected", "의도된 한계 탐지 0/200",
         0, lim["detected"])
    _add(checks, g, "limitation.reason_empty", "한계 사유 없음",
         {}, lim["reason_counts"])
    _add(checks, g, "limitation.latency_none", "한계 지연 없음",
         None, lim["latency_ms"])
    _add(checks, g, "limitation.recovery_none", "한계 복구 없음",
         None, lim["recovery_ms"])
    _add(checks, g, "limitation.no_detection", "한계 무탐지 200/200",
         200, lim["check_counts"].get("no_detection"))
    _add(checks, g, "limitation.final_nominal", "한계 최종 nominal 200/200",
         200, lim["final_status_counts"].get("nominal"))
    _add(checks, g, "limitation.bias_recorded", "한계 편향 기록 200/200",
         200, lim["check_counts"].get("bias_recorded"))
    bias = lim["bias_pct"]
    _add(checks, g, "limitation.bias_median", "한계 편향 중앙 5.6 %",
         5.6, bias["median"])
    _add(checks, g, "limitation.bias_min", "한계 편향 최소 5.6 %",
         5.6, bias["min"])
    _add(checks, g, "limitation.bias_max", "한계 편향 최대 5.6 %",
         5.6, bias["max"])
    _add(checks, g, "limitation.control_fa", "한계 대조 오탐 0/200",
         0, lim["control_false_alarms"])


def _contract_checks(checks: list[dict[str, Any]], run: dict[str, Any]) -> None:
    g = "contract"
    cfg = run["config"]
    _add(checks, g, "contract.schema", "schema_version 1",
         SCHEMA_VERSION, run["schema_version"])
    _add(checks, g, "contract.experiment", "experiment id",
         "vehicle_sw/ftti_safety_budget", run["experiment"])
    _add(checks, g, "contract.title", "title",
         "차량 SW QA #9: 가상 기능안전 FTTI 안전예산·진단 커버리지 검증",
         run["title"])
    _add(checks, g, "contract.base_seed", "고정 시드 20261233",
         20261233, cfg["base_seed"])
    _add(checks, g, "contract.normal_trials", "normal_trials 200",
         200, cfg["normal_trials"])
    _add(checks, g, "contract.fault_trials", "fault_trials 200",
         200, cfg["fault_trials"])
    _add(checks, g, "contract.tick_ms", "틱 1 ms", 1, cfg["tick_ms"])
    _add(checks, g, "contract.normal_end_ms", "정상 종료 1,500 ms",
         1500, cfg["normal_end_ms"])
    _add(checks, g, "contract.scenario_end_ms", "시나리오 종료 1,050 ms",
         1050, cfg["scenario_end_ms"])
    _add(checks, g, "contract.fault_start_ms", "결함 시작 400 ms",
         400, cfg["fault_start_ms"])
    _add(checks, g, "contract.inject_end_ms", "주입 종료 700 ms",
         700, cfg["inject_end_ms"])
    _add(checks, g, "contract.normal_suites", "정상 감독 3갈래",
         list(M.NORMAL_SUITES), cfg["normal_suites"])
    _add(checks, g, "contract.stdlib_only", "표준 라이브러리만",
         True, run["environment"]["stdlib_only"])

    th = cfg["thresholds"]
    for k, v in THRESHOLD_CONTRACT.items():
        ok = _close(float(th[k]), v, 1e-12) if v == 1e-07 else _close(
            float(th[k]), v)
        _add(checks, g, f"contract.threshold.{k}", f"임계 {k}", v, float(th[k]),
             ok)
    _add(checks, g, "contract.threshold.count", "임계 26종",
         len(THRESHOLD_CONTRACT), len(th))
    env = cfg["environment"]
    for k, v in ENV_CONTRACT.items():
        _add(checks, g, f"contract.env.{k}", f"환경 {k}", v, float(env[k]),
             _close(float(env[k]), v))
    _add(checks, g, "contract.env.count", "환경 상수 8종",
         len(ENV_CONTRACT), len(env))

    vec = run["vectors"]
    fv = vec["fmeda"]
    for k, v in VECTOR_FMEDA_CONTRACT.items():
        actual = fv[k]
        if isinstance(v, float) and v < 1e-6:
            ok = _close(float(actual), v, 1e-15)
        elif isinstance(v, float):
            ok = _close(float(actual), v, 1e-9)
        else:
            ok = actual == v
        _add(checks, g, f"contract.vector.fmeda.{k}", f"FMEDA 벡터 {k}", v,
             actual, ok)
    _add(checks, g, "contract.vector.fmeda.count", "FMEDA 벡터 24항목",
         24, len(fv))

    inj = vec["injection"]
    inj_contract: dict[str, Any] = {
        "fault_start_ms": 400,
        "inject_ms": 300,
        "inject_end_ms": 700,
        "retest_delay_ms": 30,
        "retest_pulse_ms": 60,
        "retest_start_ms": 730,
        "retest_end_ms": 790,
        "safe_retry_ms": 10,
        "slow_debounce_cycles": 14,
        "lag_overrun_ms": 45.0,
        "margin_debounce_cycles": 11,
        "margin_lag_ms": 28.0,
        "diag_slow_ms": 40,
        "jitter_late_ms": 3,
        "jitter_cycles": 4,
        "stall_ms": 35,
        "spike_offset_ms": 2,
        "e2e_inj_delay_min_ms": 11,
        "e2e_inj_delay_max_ms": 17,
        "e2e_nominal_delay_min_ms": 2,
        "e2e_nominal_delay_max_ms": 5,
        "common_cause_gain": 1.07,
        "torque_nominal_pct": 80.0,
        "common_cause_bias_pct": 5.6,
    }
    for k, v in inj_contract.items():
        actual = inj[k]
        ok = _close(float(actual), float(v)) if isinstance(
            v, float) else actual == v
        _add(checks, g, f"contract.vector.injection.{k}", f"주입 벡터 {k}", v,
             actual, ok)
    _add(checks, g, "contract.vector.injection.count", "주입 벡터 24항목",
         24, len(inj))

    tv = vec["timing"]
    timing_contract: dict[str, Any] = {
        "safety_task_period_ms": 5,
        "sample_period_ms": 2,
        "driver_cycle_ms": 2,
        "bus_ms": 3,
        "actuator_lag_ms": 12,
        "plausibility_debounce_cycles": 3,
        "diag_max_dti_ms": 15.0,
        "wdt_window_ms": 20.0,
        "task_jitter_limit_ms": 7.0,
        "stall_limit_ms": 15.0,
        "safe_state_timeout_ms": 30.0,
        "e2e_timeout_ms": 20.0,
        "e2e_max_delay_ms": 10.0,
        "redundant_debounce_ticks": 2,
        "lft_period_ms": 50,
        "lft_test_ms": 2,
        "fmeda_check_period_ms": 20,
        "recovery_hold_ms": 100,
    }
    for k, v in timing_contract.items():
        _add(checks, g, f"contract.vector.timing.{k}", f"시간 벡터 {k}", v,
             tv[k])
    _add(checks, g, "contract.vector.timing.count", "시간 벡터 18항목",
         18, len(tv))

    _add(checks, g, "contract.fault_kinds", "결함 종류 13",
         13, run["fault_kind_count"])
    _add(checks, g, "contract.reason_catalog", "탐지 사유 카탈로그 17종",
         17, len(run["reason_catalog"]))

    t = run["totals"]
    expected_totals: dict[str, Any] = {
        "fault_scenarios": 13,
        "fault_trials": 2600,
        "detected_scenarios": 12,
        "target_trials": 2400,
        "detected": 2400,
        "detection_rate_pct": 100.0,
        "recovered": 2400,
        "recovery_rate_pct": 100.0,
        "limitation_scenarios": 1,
        "limitation_trials": 200,
        "limitation_detected": 0,
        "control_trials": 2600,
        "control_false_alarms": 0,
        "normal_trials": 600,
        "normal_false_alarms": 0,
        "normal_episodes": 1000,
    }
    for k, v in expected_totals.items():
        _add(checks, g, f"contract.totals.{k}", f"totals.{k}", v, t[k])
    _add(checks, g, "contract.totals.limitation_keys", "한계 키 1종",
         [LIMITATION_KEY], t["limitation_keys"])


def _replay_check(checks: list[dict[str, Any]], run: dict[str, Any]) -> None:
    del run
    g = "replay"
    base = M.BASE_SEED
    idx = 2
    seed = M._trial_seed(base, idx, 0)
    out = M.run_trial("fdti_overrun_slow_debounce", seed, inject=True)
    _add(checks, g, "replay.fdti_overrun",
         "같은 시드 재실행 재현(지연 84 ms·사유·복구)",
         (84.0, "fdti_budget_exceeded"),
         (out.latency_ms, out.reason))
    seed_s = M._trial_seed(base, idx + 6, 5)
    outs = M.run_trial("safe_state_transition_stuck", seed_s, inject=True)
    _add(checks, g, "replay.safe_state_stuck",
         "고착 시나리오 같은 시드 재실행 재현",
         (42.0, "safe_state_transition_stuck"),
         (outs.latency_ms, outs.reason))
    outn = M.run_trial("normal_episodes_with_benign_jitter", 12345, inject=False)
    _add(checks, g, "replay.normal_clean",
         "정상 감독 같은 시드 재실행 — 탐지 0",
         0, outn.detections)
    a = M.run_experiment(normal_trials=2, fault_trials=1)
    b = M.run_experiment(normal_trials=2, fault_trials=1)
    for k in ("generated_at", "runtime_sec"):
        a.pop(k, None)
        b.pop(k, None)
    _add(checks, g, "replay.experiment_deterministic",
         "작은 실험 2회 재실행 결과 동일", True, a == b)


def evaluate(run: dict[str, Any]) -> list[dict[str, Any]]:
    checks: list[dict[str, Any]] = []
    _model_checks(checks, run)
    _monitor_checks(checks)
    _normal_checks(checks, run)
    _scenario_checks(checks, run)
    _contract_checks(checks, run)
    _replay_check(checks, run)
    return checks


def _group_summary(checks: list[dict[str, Any]]) -> dict[str, dict[str, int]]:
    groups: dict[str, dict[str, int]] = {}
    for check in checks:
        row = groups.setdefault(check["group"], {"passed": 0, "total": 0})
        row["total"] += 1
        if check["ok"]:
            row["passed"] += 1
    return groups


def render_text(gate: dict[str, Any]) -> str:
    """사람이 읽는 게이트 요약(표 + 검사 목록)."""
    summary = gate["summary"]
    lines = [
        "### 차량 SW QA #9 — 가상 기능안전 FTTI 안전예산·진단 커버리지 검증 "
        f"게이트 — {summary['verdict']} ({summary['passed']}/{summary['total']})",
        "",
        "| 시나리오 | 탐지 | 복구 | 지연 중앙 ms (min~max) | 복구 지연 중앙 ms "
        "| 탐지 사유 | 대조 오탐 |",
        "|---|---|---|---|---|---|---|",
    ]
    for key in gate["scenario_order"]:
        scn = gate["scenarios"][key]
        lat = scn["latency_ms"]
        lat_text = (
            f"{lat['median']} ({lat['min']}~{lat['max']})"
            if lat is not None
            else "검출 없음(한계)"
        )
        rec = scn["recovery_ms"]
        rec_text = str(rec["median"]) if rec is not None else "—"
        reasons = (
            ", ".join(f"{k} {v}" for k, v in scn["reason_counts"].items())
            or "—"
        )
        lines.append(
            f"| {key} | {scn['detected']}/{scn['trials']} "
            f"| {scn['recovered']}/{scn['trials']} | {lat_text} | {rec_text} "
            f"| {reasons} | {scn['control_false_alarms']}/{scn['control_trials']} |"
        )
    normal = gate["normal"]
    lines.append("")
    lines.append(
        f"- 정상 감독 3갈래 × 200회: 오탐 {normal['false_alarms']}/{normal['trials']} "
        f"({normal['false_positive_rate_pct']} %, Wilson 상한 "
        f"{normal['wilson95_upper_pct']} %) · 틱 {normal['ticks']} · 에피소드 "
        f"{normal['episodes']} · 최소 여유 {normal['margins']['min_margin_ms']} ms"
    )
    lines.append("- 검사:")
    for check in gate["checks"]:
        mark = "PASS" if check["ok"] else "FAIL"
        lines.append(
            f"  [{mark}] {check['id']} — {check['label']} "
            f"(기대 {check['expected']} · 실측 {check['actual']})"
        )
    return "\n".join(lines) + "\n"


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="차량 SW QA #9 FTTI 안전예산·진단 커버리지 게이트"
    )
    parser.add_argument("--json", type=Path, default=DEFAULT_JSON)
    parser.add_argument("--gate-json", type=Path, default=DEFAULT_GATE_JSON)
    parser.add_argument("--txt", type=Path, default=DEFAULT_TXT)
    parser.add_argument("--from-json", type=Path, help="저장된 run.json 으로 재채점")
    parser.add_argument("--normal-trials", type=int, default=M.DEFAULT_NORMAL_TRIALS)
    parser.add_argument("--fault-trials", type=int, default=M.DEFAULT_FAULT_TRIALS)
    args = parser.parse_args(argv)

    if args.from_json is not None:
        run = json.loads(args.from_json.read_text(encoding="utf-8"))
        run_path = args.from_json
    else:
        run = M.run_experiment(
            normal_trials=args.normal_trials,
            fault_trials=args.fault_trials,
        )
        run_path = args.json
        run_path.parent.mkdir(parents=True, exist_ok=True)
        run_path.write_text(
            json.dumps(run, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )

    checks = evaluate(run)
    passed = sum(1 for c in checks if c["ok"])
    total = len(checks)
    failed = total - passed
    verdict = "PASS" if failed == 0 else "FAIL"
    gate = {
        "schema_version": SCHEMA_VERSION,
        "experiment": "vehicle_sw/ftti_safety_budget",
        "title": M.TITLE,
        "generated_at": dt.datetime.now(dt.UTC).isoformat(timespec="seconds"),
        "source": str(run_path),
        "scenario_order": run["scenario_order"],
        "normal": run["normal"],
        "scenarios": run["scenarios"],
        "vectors": run["vectors"],
        "totals": run["totals"],
        "checks": checks,
        "summary": {
            "passed": passed,
            "total": total,
            "failed": failed,
            "verdict": verdict,
            "exit_code": 0 if failed == 0 else 1,
            "groups": _group_summary(checks),
        },
    }
    args.gate_json.parent.mkdir(parents=True, exist_ok=True)
    args.gate_json.write_text(
        json.dumps(gate, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    text = render_text(gate)
    args.txt.parent.mkdir(parents=True, exist_ok=True)
    args.txt.write_text(text, encoding="utf-8")
    print(text)
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
