"""차량 SW QA #12 게이트 — #1~#11 통합 회귀 매트릭스·총결산의 수치 계약.

`matrix.run_experiment()` 결과(run.json)를 입력으로 편 번호·시드 연속성,
README ↔ 시뮬레이션 정의 ↔ 게이트 ↔ 단위 테스트 ↔ 커밋의 추적성, 시나리오·
한계 커버리지, 모듈별 실행 시간과 파싱 성능, 두 번 빌드 결정론 다이제스트,
게이트 3,381개·단위 테스트 1,333개의 총계약을 채점한다. 하나라도 깨지면
종료 코드 1.

    python3 experiments/vehicle_sw/regression_matrix_summary/gate_summary12.py \\
        --json reports/vehicle-sw-summary12/run.json \\
        --gate-json reports/vehicle-sw-summary12/gate.json \\
        --txt reports/vehicle-sw-summary12/gate-run.txt
    python3 experiments/vehicle_sw/regression_matrix_summary/gate_summary12.py \\
        --from-json reports/vehicle-sw-summary12/run.json
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any

if str(Path(__file__).resolve().parents[3]) not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from experiments.vehicle_sw.regression_matrix_summary import matrix as M

ROOT = M.ROOT
SCHEMA_VERSION = 1
DEFAULT_JSON = ROOT / "reports" / "vehicle-sw-summary12" / "run.json"
DEFAULT_GATE_JSON = ROOT / "reports" / "vehicle-sw-summary12" / "gate.json"
DEFAULT_TXT = ROOT / "reports" / "vehicle-sw-summary12" / "gate-run.txt"

#: 편별 수치 계약 — 각 README·게이트·단위 테스트에서 파싱한 실측 스냅샷.
MODULE_CONTRACT: dict[int, dict[str, Any]] = {
    1: {
        "key": "can_fault_injection", "seed": 20261225, "gate_total": 38,
        "unit_tests": 29, "test_file": "test_can_fault_injection.py",
        "scenarios": 7, "detect_scenarios": 7, "limitations": 0,
        "limitation_keys": [], "limitation_detected": 0, "fault_trials": 1400,
        "detected": 1400, "detection_rate_pct": 100.0, "recovery_trials": None,
        "recovered": None, "recovery_rate_pct": None, "normal_trials": 200,
        "control_trials": None, "runtime_sec": 13.0, "vector_hex": "0x4B",
        "vector_note": None,
        "commit": "798279d5fe114495cf21fa89203ebc40b67e2c89", "followups": [],
    },
    2: {
        "key": "uds_diagnostics", "seed": 20261226, "gate_total": 90,
        "unit_tests": 75, "test_file": "test_uds_diagnostics.py",
        "scenarios": 17, "detect_scenarios": 17, "limitations": 0,
        "limitation_keys": [], "limitation_detected": 0, "fault_trials": 3400,
        "detected": 3400, "detection_rate_pct": 100.0, "recovery_trials": None,
        "recovered": None, "recovery_rate_pct": None, "normal_trials": 400,
        "control_trials": 3400, "runtime_sec": 0.26, "vector_hex": "0x12345678",
        "vector_note": None,
        "commit": "61c68c9c00b1fa6ed76e47134d685fbbcd5150f6", "followups": [],
    },
    3: {
        "key": "e2e_protection", "seed": 20261227, "gate_total": 115,
        "unit_tests": 69, "test_file": "test_e2e_protection.py",
        "scenarios": 14, "detect_scenarios": 12, "limitations": 2,
        "limitation_keys": [
            "dataid_low_nibble_collision", "crc_check_skipped",
        ],
        "limitation_detected": 0, "fault_trials": 2400, "detected": 2400,
        "detection_rate_pct": 100.0, "recovery_trials": None, "recovered": None,
        "recovery_rate_pct": None, "normal_trials": 600, "control_trials": 2800,
        "runtime_sec": 5.1, "vector_hex": "050001020304050607BB",
        "vector_note": None,
        "commit": "b802d7d4e6c947b4e38060b952132bd083f1675f", "followups": [],
    },
    4: {
        "key": "ota_rollback", "seed": 20261228, "gate_total": 106,
        "unit_tests": 93, "test_file": "test_ota_rollback.py",
        "scenarios": 12, "detect_scenarios": 12, "limitations": 1,
        "limitation_keys": ["double_fault_both_slots_unbootable"],
        "limitation_detected": 200, "fault_trials": 2400, "detected": 2400,
        "detection_rate_pct": 100.0, "recovery_trials": 2400, "recovered": 2200,
        "recovery_rate_pct": 91.6667, "normal_trials": 600, "control_trials": 2400,
        "runtime_sec": 13.4, "vector_hex": "4F544134485730310002000200004000",
        "vector_note": None,
        "commit": "d42f3bcb0899f01e8740f5792882b57034123015", "followups": [],
    },
    5: {
        "key": "someip_sd", "seed": 20261229, "gate_total": 176,
        "unit_tests": 147, "test_file": "test_someip_sd.py",
        "scenarios": 15, "detect_scenarios": 14, "limitations": 1,
        "limitation_keys": ["source_endpoint_spoof_unseen"],
        "limitation_detected": 0, "fault_trials": 2800, "detected": 2800,
        "detection_rate_pct": 100.0, "recovery_trials": 2800, "recovered": 2800,
        "recovery_rate_pct": 100.0, "normal_trials": 600, "control_trials": 3000,
        "runtime_sec": 1.6,
        "vector_hex": "123400010000000C0010000101010000DEADBEEF",
        "vector_note": None,
        "commit": "79e26dc670b63d279d636a546922873246c79af7", "followups": [],
    },
    6: {
        "key": "power_state_machine", "seed": 20261230, "gate_total": 220,
        "unit_tests": 116, "test_file": "test_power_state_machine.py",
        "scenarios": 13, "detect_scenarios": 12, "limitations": 1,
        "limitation_keys": ["sensor_bias_within_band_unseen"],
        "limitation_detected": 0, "fault_trials": 2400, "detected": 2400,
        "detection_rate_pct": 100.0, "recovery_trials": 2400, "recovered": 2400,
        "recovery_rate_pct": 100.0, "normal_trials": 600, "control_trials": 2600,
        "runtime_sec": 0.5, "vector_hex": None,
        "vector_note": "7상태 · 허용 전이 14개",
        "commit": "8ae9ad692f4c1d82bf21d7d0cb605aff0577f6d8", "followups": [],
    },
    7: {
        "key": "time_sync_gptp", "seed": 20261231, "gate_total": 242,
        "unit_tests": 124, "test_file": "test_time_sync_gptp.py",
        "scenarios": 13, "detect_scenarios": 12, "limitations": 1,
        "limitation_keys": ["standing_asymmetry_600ns_unseen"],
        "limitation_detected": 0, "fault_trials": 2400, "detected": 2400,
        "detection_rate_pct": 100.0, "recovery_trials": 2400, "recovered": 2400,
        "recovery_rate_pct": 100.0, "normal_trials": 600, "control_trials": 2600,
        "runtime_sec": 12.8,
        "vector_hex": (
            "1002002C00000200000000000708000000000000001B19FFFE0000010001"
            "004200FD00000000000000000000"
        ),
        "vector_note": None,
        "commit": "740b753666bc9c67f3b3cad5fd806c25607f05d1",
        "followups": ["34e682e6d9ebff98aa76818195a35c0d7cdca437"],
    },
    8: {
        "key": "hil_sensor_plausibility", "seed": 20261232, "gate_total": 502,
        "unit_tests": 140, "test_file": "test_hil_sensor_plausibility.py",
        "scenarios": 15, "detect_scenarios": 14, "limitations": 1,
        "limitation_keys": ["dual_channel_equal_drift_unseen"],
        "limitation_detected": 0, "fault_trials": 2800, "detected": 2800,
        "detection_rate_pct": 100.0, "recovery_trials": 2800, "recovered": 2800,
        "recovery_rate_pct": 100.0, "normal_trials": 600, "control_trials": 3000,
        "runtime_sec": 63.0, "vector_hex": "094704A404292A4F",
        "vector_note": None,
        "commit": "ba11bc59ac598b32cb9d2149912631e1802b6afa",
        "followups": ["2c1514afc1879c207948cefcc0f3706fbe043750"],
    },
    9: {
        "key": "ftti_safety_budget", "seed": 20261233, "gate_total": 625,
        "unit_tests": 120, "test_file": "test_ftti_safety_budget.py",
        "scenarios": 13, "detect_scenarios": 12, "limitations": 1,
        "limitation_keys": ["common_cause_dual_path_gain_unseen"],
        "limitation_detected": 0, "fault_trials": 2400, "detected": 2400,
        "detection_rate_pct": 100.0, "recovery_trials": 2400, "recovered": 2400,
        "recovery_rate_pct": 100.0, "normal_trials": 600, "control_trials": 2600,
        "runtime_sec": 27.5, "vector_hex": None,
        "vector_note": "FTTI 100 = FDTI 60 + FRTI 40",
        "commit": "c0498dfdf9be493146ec74df9f25e3e61f67876c",
        "followups": ["26ace0be07d4f6d93c1806573d248802dbb5a168"],
    },
    10: {
        "key": "flaky_delta_debug", "seed": 20261234, "gate_total": 731,
        "unit_tests": 193, "test_file": "test_flaky_delta_debug.py",
        "scenarios": 13, "detect_scenarios": 12, "limitations": 1,
        "limitation_keys": ["background_bitflip_rare_unseen"],
        "limitation_detected": 0, "fault_trials": 2400, "detected": 261,
        "detection_rate_pct": 10.875, "recovery_trials": None, "recovered": None,
        "recovery_rate_pct": None, "normal_trials": 600, "control_trials": 2600,
        "runtime_sec": 4.2, "vector_hex": None,
        "vector_note": "single 40→1 · pair 40→2 · triple 46→3",
        "commit": "5b52f4f142bb3bf58aeabd85b02857d22cdaaba7", "followups": [],
    },
    11: {
        "key": "cross_domain_e2e", "seed": 20261235, "gate_total": 536,
        "unit_tests": 227, "test_file": "test_cross_domain_e2e.py",
        "scenarios": 13, "detect_scenarios": 12, "limitations": 1,
        "limitation_keys": ["mapping_bias_within_tolerance_unseen"],
        "limitation_detected": 0, "fault_trials": 2400, "detected": 2400,
        "detection_rate_pct": 100.0, "recovery_trials": 2400, "recovered": 2400,
        "recovery_rate_pct": 100.0, "normal_trials": 600, "control_trials": 2600,
        "runtime_sec": 29.3, "vector_hex": "5902FFC100012F",
        "vector_note": None,
        "commit": "c79959182659cd0fb1e786ae330981e36bae380f", "followups": [],
    },
}

#: #1~#11 총결산 계약.
TOTALS_CONTRACT: dict[str, Any] = {
    "modules": 11,
    "series_episodes": 12,
    "scenarios_total": 145,
    "scenarios_detect_expected": 136,
    "limitation_scenarios": 10,
    "limitation_trials": 2000,
    "limitation_detected": 200,
    "limitation_undetected_trials": 1800,
    "fault_trials_all": 27200,
    "detected_all": 25061,
    "deterministic_trials": 24800,
    "deterministic_detected": 24800,
    "deterministic_rate_pct": 100.0,
    "flaky_trials": 2400,
    "flaky_reproduced": 261,
    "flaky_repro_rate_pct": 10.875,
    "normal_trials": 6000,
    "normal_false_alarms": 0,
    "control_trials": 27600,
    "control_false_alarms": 0,
    "recovery_trials": 17600,
    "recovered": 17400,
    "recovery_rate_pct": 98.8636,
    "auto_recovery_trials": 17400,
    "auto_recovered": 17400,
    "auto_recovery_rate_pct": 100.0,
    "gate_total": 3381,
    "gate_passed": 3381,
    "gate_failed": 0,
    "unit_tests": 1333,
    "sim_runtime_sum_sec": 170.66,
    "sim_runtime_max_sec": 63.0,
    "sim_runtime_max_module": 8,
    "vector_hex_modules": 8,
}

#: 게이트 그룹별 합계 계약(12그룹 합 = 3,381).
GROUP_CONTRACT: dict[str, int] = {
    "adapter": 2, "codec": 250, "contract": 462, "control": 17, "ddmin": 35,
    "isotp": 9, "model": 368, "monitor": 118, "normal": 294, "protocol": 162,
    "replay": 34, "scenario": 1630,
}

PERF_BUDGET: dict[str, float] = {
    "parse_sec": 30.0,
    "sim_runtime_sum_sec": 300.0,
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


def _rows_by_number(run: dict[str, Any]) -> dict[int, dict[str, Any]]:
    return {int(row["number"]): row for row in run.get("modules", [])}


def _is_hex_digest(value: Any) -> bool:
    return (
        isinstance(value, str)
        and len(value) == 64
        and all(ch in "0123456789abcdef" for ch in value)
    )


def _contract_checks(checks: list[dict[str, Any]], run: dict[str, Any]) -> None:
    _add(checks, "contract", "cfg.schema_version", "스키마 버전",
         SCHEMA_VERSION, run.get("schema_version"))
    _add(checks, "contract", "cfg.experiment", "실험 이름",
         M.EXPERIMENT, run.get("experiment"))
    _add(checks, "contract", "cfg.title", "제목", M.TITLE, run.get("title"))
    cfg = run.get("config", {})
    _add(checks, "contract", "cfg.summary_number", "총결산 편 번호",
         M.SUMMARY_NUMBER, cfg.get("summary_number"))
    _add(checks, "contract", "cfg.module_count", "대상 모듈 수",
         M.MODULE_COUNT, cfg.get("module_count"))
    _add(checks, "contract", "cfg.base_seed", "첫 시드",
         M.BASE_SEED, cfg.get("base_seed"))
    _add(checks, "contract", "cfg.trials_per_scenario", "시나리오당 시행",
         M.TRIALS_PER_SCENARIO, cfg.get("trials_per_scenario"))
    modules = run.get("modules", [])
    _add(checks, "contract", "cfg.modules_len", "모듈 행 수",
         M.MODULE_COUNT, len(modules))
    numbers = [int(row["number"]) for row in modules]
    _add(checks, "contract", "cfg.module_numbers", "편 번호 1..11",
         list(range(1, M.MODULE_COUNT + 1)), numbers)
    generated = str(run.get("generated_at", ""))
    try:
        dt.datetime.fromisoformat(generated)
        iso_ok = True
    except ValueError:
        iso_ok = False
    _add(checks, "contract", "cfg.generated_at", "ISO 시각 형식",
         True, iso_ok)


def _traceability_checks(checks: list[dict[str, Any]], run: dict[str, Any]) -> None:
    tr = run.get("traceability", {})
    expected_numbers = list(range(1, M.MODULE_COUNT + 1))
    _add(checks, "traceability", "tr.discovered_modules", "발견한 모듈 번호",
         expected_numbers, tr.get("discovered_modules"))
    _add(checks, "traceability", "tr.discovered_self", "자기 README(#12) 발견",
         True, tr.get("discovered_self"))
    _add(checks, "traceability", "tr.numbers_contiguous", "편 번호 연속",
         True, tr.get("numbers_contiguous"))
    _add(checks, "traceability", "tr.seeds_contiguous", "시드 연속(20261225+)",
         True, tr.get("seeds_contiguous"))
    _add(checks, "traceability", "tr.chain_complete", "추적 사슬 완성",
         M.MODULE_COUNT, tr.get("chain_complete"))
    _add(checks, "traceability", "tr.files_tracked", "추적 파일 수(11×4)",
         M.MODULE_COUNT * 4, tr.get("files_tracked"))
    _add(checks, "traceability", "tr.unique_primary_commits", "기능 커밋 고유",
         True, tr.get("unique_primary_commits"))
    mode = tr.get("git_history_mode")
    verified = tr.get("git_history_verified")
    _add(checks, "traceability", "tr.git_history_mode",
         "git 이력 모드", True,
         mode in {"git-log", "ledger (shallow history)"})
    _add(checks, "traceability", "tr.git_history_verified",
         "커밋 이력 검증 수",
         M.MODULE_COUNT if mode == "git-log" else 0, verified)

    rows = _rows_by_number(run)
    for number in expected_numbers:
        c = MODULE_CONTRACT[number]
        row = rows.get(number, {})
        files = row.get("files", {})
        prefix = f"tr{number}"
        _add(checks, "traceability", f"{prefix}.key", f"#{number} 디렉터리",
             c["key"], row.get("key"))
        _add(checks, "traceability", f"{prefix}.seed", f"#{number} 시드",
             c["seed"], row.get("seed"))
        _add(checks, "traceability", f"{prefix}.title", f"#{number} 제목 있음",
             True, bool(row.get("title")))
        _add(checks, "traceability", f"{prefix}.readme",
             f"#{number} README 경로",
             f"experiments/vehicle_sw/{c['key']}/README.md",
             files.get("readme"))
        gate_ok = str(files.get("gate", "")).startswith(
            f"experiments/vehicle_sw/{c['key']}/gate_"
        ) and str(files.get("gate", "")).endswith(".py")
        _add(checks, "traceability", f"{prefix}.gate_path",
             f"#{number} 게이트 파일명", True, gate_ok)
        _add(checks, "traceability", f"{prefix}.test",
             f"#{number} 단위 테스트 경로",
             f"tests/unit/{c['test_file']}", files.get("test"))
        exists = all(
            (ROOT / str(files.get(name, ""))).is_file()
            for name in ("readme", "gate", "sim", "test")
        )
        _add(checks, "traceability", f"{prefix}.files_exist",
             f"#{number} 추적 파일 4개 존재", True, exists)
        digests = files.get("sha256", {})
        _add(checks, "traceability", f"{prefix}.digests",
             f"#{number} 파일 SHA-256 4개", True,
             len(digests) == 4 and all(_is_hex_digest(v) for v in digests.values()))
        commit = row.get("commit", {})
        _add(checks, "traceability", f"{prefix}.commit",
             f"#{number} 커밋 대장",
             (c["commit"], c["followups"]),
             (commit.get("primary"), commit.get("followups")))


def _coverage_checks(checks: list[dict[str, Any]], run: dict[str, Any]) -> None:
    rows = _rows_by_number(run)
    for number in range(1, M.MODULE_COUNT + 1):
        c = MODULE_CONTRACT[number]
        row = rows.get(number, {})
        scenarios = row.get("scenarios", {})
        trials = row.get("trials", {})
        vector = row.get("vector", {})
        prefix = f"cv{number}"
        _add(checks, "coverage", f"{prefix}.scenarios",
             f"#{number} 시나리오 수", c["scenarios"], scenarios.get("total"))
        _add(checks, "coverage", f"{prefix}.limitation_keys",
             f"#{number} 의도된 한계 키",
             (c["limitations"], sorted(c["limitation_keys"])),
             (scenarios.get("limitation_count"),
              sorted(scenarios.get("limitation_keys", []))))
        _add(checks, "coverage", f"{prefix}.detect_scenarios",
             f"#{number} 탐지 대상 시나리오",
             c["detect_scenarios"], scenarios.get("detect_scenarios"))
        _add(checks, "coverage", f"{prefix}.limitation_detected",
             f"#{number} 한계 탐지 시행",
             c["limitation_detected"], scenarios.get("limitation_detected"))
        _add(checks, "coverage", f"{prefix}.vector",
             f"#{number} 대표 벡터",
             (c["vector_hex"], c["vector_note"]),
             (vector.get("hex"), vector.get("note")))
        _add(checks, "coverage", f"{prefix}.detected",
             f"#{number} 탐지·재현 수", c["detected"], trials.get("detected"))
        _add(checks, "coverage", f"{prefix}.rate",
             f"#{number} 탐지·재현율",
             c["detection_rate_pct"], trials.get("detection_rate_pct"))
        _add(checks, "coverage", f"{prefix}.fault_trials",
             f"#{number} 결함 시행", c["fault_trials"],
             trials.get("fault_trials"))
        _add(checks, "coverage", f"{prefix}.recovery",
             f"#{number} 복구",
             (c["recovery_trials"], c["recovered"], c["recovery_rate_pct"]),
             (trials.get("recovery_trials"), trials.get("recovered"),
              trials.get("recovery_rate_pct")))
        _add(checks, "coverage", f"{prefix}.normal",
             f"#{number} 정상 오탐 시행", c["normal_trials"],
             trials.get("normal_trials"))
        _add(checks, "coverage", f"{prefix}.control",
             f"#{number} 대조 오탐 시행", c["control_trials"],
             trials.get("control_trials"))
        _add(checks, "coverage", f"{prefix}.unit_tests",
             f"#{number} 단위 테스트 수집",
             (c["unit_tests"], c["unit_tests"]),
             (row.get("unit_tests", {}).get("collected"),
              row.get("unit_tests", {}).get("stated_in_readme")))
    cov = run.get("coverage", {})
    _add(checks, "coverage", "cv.coverage_pct", "커버리지 100 %",
         100.0, cov.get("coverage_pct"))
    _add(checks, "coverage", "cv.fields_filled", "채운 필드 수",
         110, cov.get("fields_filled"))
    _add(checks, "coverage", "cv.missing_empty", "빈 필드 없음",
         [], cov.get("missing"))
    _add(checks, "coverage", "cv.modules_full", "완전한 모듈 수",
         M.MODULE_COUNT, cov.get("modules_full"))


def _performance_checks(checks: list[dict[str, Any]], run: dict[str, Any]) -> None:
    perf = run.get("performance", {})
    elapsed = float(perf.get("parse_elapsed_sec", 0.0))
    _add(checks, "performance", "pf.parse_positive", "파싱 시간 양수",
         True, elapsed > 0.0)
    _add(checks, "performance", "pf.parse_budget", "파싱 예산 30초 이내",
         True, elapsed <= PERF_BUDGET["parse_sec"])
    _add(checks, "performance", "pf.files_parsed", "파싱 파일 수 44",
         M.MODULE_COUNT * 4, perf.get("files_parsed"))
    _add(checks, "performance", "pf.bytes_positive", "파싱 바이트 양수",
         True, int(perf.get("bytes_parsed", 0)) > 0)
    _add(checks, "performance", "pf.sim_runtime_sum",
         "시뮬레이션 실행 합(초)", TOTALS_CONTRACT["sim_runtime_sum_sec"],
         perf.get("sim_runtime_sum_sec"))
    _add(checks, "performance", "pf.sim_runtime_max",
         "최대 모듈 실행 시간(초)", TOTALS_CONTRACT["sim_runtime_max_sec"],
         perf.get("sim_runtime_max_sec"))
    _add(checks, "performance", "pf.sim_runtime_max_module",
         "최대 실행 모듈 번호", TOTALS_CONTRACT["sim_runtime_max_module"],
         perf.get("sim_runtime_max_module"))
    _add(checks, "performance", "pf.sim_runtime_budget",
         "시뮬레이션 합 예산 300초 이내", True,
         float(perf.get("sim_runtime_sum_sec", 0.0))
         <= PERF_BUDGET["sim_runtime_sum_sec"])
    rows = _rows_by_number(run)
    for number in range(1, M.MODULE_COUNT + 1):
        _add(checks, "performance", f"pf{number}.runtime",
             f"#{number} 실행 시간(초)",
             MODULE_CONTRACT[number]["runtime_sec"],
             rows.get(number, {}).get("runtime_sec"))


def _determinism_checks(checks: list[dict[str, Any]], run: dict[str, Any]) -> None:
    det = run.get("determinism", {})
    _add(checks, "determinism", "dt.equal", "두 빌드 다이제스트 일치",
         True, det.get("equal"))
    _add(checks, "determinism", "dt.builds", "빌드 횟수", 2, det.get("builds"))
    _add(checks, "determinism", "dt.digest_a_format", "다이제스트 A 형식",
         True, _is_hex_digest(det.get("digest_a")))
    _add(checks, "determinism", "dt.digest_b_format", "다이제스트 B 형식",
         True, _is_hex_digest(det.get("digest_b")))
    _add(checks, "determinism", "dt.digest_match", "다이제스트 A == B",
         True, det.get("digest_a") == det.get("digest_b"))
    _add(checks, "determinism", "dt.fields", "다이제스트 대상 필드",
         "modules+totals+traceability+coverage", det.get("fields"))
    rows = run.get("modules", [])
    numbers = [int(row["number"]) for row in rows]
    _add(checks, "determinism", "dt.modules_sorted", "모듈 순서 1..11",
         list(range(1, M.MODULE_COUNT + 1)), numbers)
    keys = [key for row in rows for key in row.get("scenarios", {}).get("keys", [])]
    _add(checks, "determinism", "dt.scenarios_complete",
         "시나리오 키 총수",
         run.get("totals", {}).get("scenarios_total"), len(keys))


def _aggregate_checks(checks: list[dict[str, Any]], run: dict[str, Any]) -> None:
    totals = run.get("totals", {})
    for key, expected in TOTALS_CONTRACT.items():
        _add(checks, "aggregate", f"ag.{key}", key, expected, totals.get(key))
    groups = totals.get("gate_groups", {})
    _add(checks, "aggregate", "ag.group_keys", "게이트 그룹 목록",
         sorted(GROUP_CONTRACT), sorted(groups))
    for name, expected in GROUP_CONTRACT.items():
        _add(checks, "aggregate", f"ag.group.{name}", f"그룹 {name} 합계",
             expected, groups.get(name))


def _replay_checks(checks: list[dict[str, Any]], run: dict[str, Any]) -> None:
    det = run.get("determinism", {})
    _add(checks, "replay", "rp.digest_recomputed",
         "run.json 에서 다이제스트 재계산",
         det.get("digest_a"), M.digest_of(run))
    totals_recomputed = M.summarize_modules(run.get("modules", []))
    _add(checks, "replay", "rp.totals_recomputed",
         "모듈 행에서 합계 재계산",
         run.get("totals"), totals_recomputed)
    coverage_recomputed = M.evaluate_coverage(run.get("modules", []))
    _add(checks, "replay", "rp.coverage_recomputed",
         "모듈 행에서 커버리지 재계산",
         run.get("coverage"), coverage_recomputed)
    groups: dict[str, int] = {}
    for row in run.get("modules", []):
        for name, value in row.get("gate", {}).get("groups", {}).items():
            groups[name] = groups.get(name, 0) + int(value)
    _add(checks, "replay", "rp.gate_groups_recomputed",
         "게이트 그룹 합계 재계산",
         run.get("totals", {}).get("gate_groups"), dict(sorted(groups.items())))
    _add(checks, "replay", "rp.module_count_replay",
         "모듈 수 재계산",
         M.MODULE_COUNT, len(run.get("modules", [])))


def evaluate(run: dict[str, Any]) -> list[dict[str, Any]]:
    checks: list[dict[str, Any]] = []
    _contract_checks(checks, run)
    _traceability_checks(checks, run)
    _coverage_checks(checks, run)
    _performance_checks(checks, run)
    _determinism_checks(checks, run)
    _aggregate_checks(checks, run)
    _replay_checks(checks, run)
    return checks


def _group_summary(checks: Sequence[dict[str, Any]]) -> dict[str, dict[str, int]]:
    groups: dict[str, dict[str, int]] = {}
    for check in checks:
        row = groups.setdefault(check["group"], {"total": 0, "passed": 0})
        row["total"] += 1
        if check["ok"]:
            row["passed"] += 1
    return groups


def render_text(gate: dict[str, Any]) -> str:
    summary = gate["summary"]
    lines = [
        "### 차량 SW QA #12 — 차량 SW #1~#11 통합 회귀 매트릭스·총결산",
        f"통합 회귀 매트릭스 게이트 — {summary['verdict']} "
        f"({summary['passed']}/{summary['total']})",
        "",
        "| # | 모듈 | 시나리오 | 한계 | 탐지·재현 | 복구 | 게이트 | 테스트 |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for row in gate["module_rows"]:
        trials = row["trials"]
        rec = (
            "—"
            if trials["recovery_trials"] is None
            else f"{trials['recovered']}/{trials['recovery_trials']}"
        )
        lines.append(
            f"| {row['number']} | {row['key']} | {row['scenarios']['total']} | "
            f"{row['scenarios']['limitation_count']} | "
            f"{trials['detected']}/{trials['fault_trials']} "
            f"({trials['detection_rate_pct']} %) | {rec} | "
            f"{row['gate']['passed']}/{row['gate']['total']} | "
            f"{row['unit_tests']['collected']} |"
        )
    tot = gate["totals"]
    lines.append("")
    lines.append(
        f"- 총결산: 모듈 {tot['modules']}개 · 시나리오 {tot['scenarios_total']}종 · "
        f"한계 {tot['limitation_scenarios']}종 · 게이트 "
        f"{tot['gate_passed']:,}/{tot['gate_total']:,} · 단위 테스트 "
        f"{tot['unit_tests']:,}개"
    )
    lines.append(
        f"- 정상 {tot['normal_trials']:,}회 오탐 "
        f"{tot['normal_false_alarms']}/{tot['normal_trials']:,} · 대조 "
        f"{tot['control_trials']:,}회 오탐 "
        f"{tot['control_false_alarms']}/{tot['control_trials']:,} · 탐지 "
        f"{tot['deterministic_detected']:,}/{tot['deterministic_trials']:,} "
        f"({tot['deterministic_rate_pct']} %) · 복구 "
        f"{tot['recovered']:,}/{tot['recovery_trials']:,} "
        f"({tot['recovery_rate_pct']} %)"
    )
    lines.append(
        f"- 결정론 다이제스트 {gate['determinism']['digest_a'][:16]}… "
        f"(일치 {gate['determinism']['equal']})"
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
        description="차량 SW QA #12 통합 회귀 매트릭스 게이트"
    )
    parser.add_argument("--json", type=Path, default=DEFAULT_JSON)
    parser.add_argument("--gate-json", type=Path, default=DEFAULT_GATE_JSON)
    parser.add_argument("--txt", type=Path, default=DEFAULT_TXT)
    parser.add_argument("--from-json", type=Path, help="저장된 run.json 으로 재채점")
    args = parser.parse_args(argv)

    if args.from_json is not None:
        run = json.loads(args.from_json.read_text(encoding="utf-8"))
        run_path = args.from_json
    else:
        run = M.run_experiment()
        run_path = args.json
        run_path.parent.mkdir(parents=True, exist_ok=True)
        run_path.write_text(
            json.dumps(run, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )

    checks = evaluate(run)
    passed = sum(1 for c in checks if c["ok"])
    total = len(checks)
    failed = total - passed
    verdict = "PASS" if failed == 0 else "FAIL"
    gate = {
        "schema_version": SCHEMA_VERSION,
        "experiment": M.EXPERIMENT,
        "title": M.TITLE,
        "generated_at": dt.datetime.now(dt.UTC).isoformat(timespec="seconds"),
        "source": str(run_path),
        "module_rows": run.get("modules", []),
        "totals": run.get("totals", {}),
        "determinism": run.get("determinism", {}),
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
        json.dumps(gate, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    text = render_text(gate)
    args.txt.parent.mkdir(parents=True, exist_ok=True)
    args.txt.write_text(text, encoding="utf-8")
    print(text)
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
