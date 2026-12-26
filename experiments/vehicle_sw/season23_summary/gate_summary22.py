"""차량 SW QA #22 게이트 — 시즌 2~3(#13~#22) 통합 회귀 매트릭스·총결산의 수치 계약.

`season_matrix.run_experiment()` 결과(run.json)를 입력으로 편 번호·시드 연속성,
README ↔ 시뮬레이션 정의 ↔ 게이트 계약 ↔ 단위 테스트 ↔ 커밋의 추적성, 시나리오·
한계·격리·복구 커버리지, 모듈별 실행 시간과 파싱 성능, 두 번 빌드 결정론
다이제스트, 모듈 게이트 10,187개·단위 테스트 1,455개의 총계약, 시즌 2·3 소계를
채점한다. 하나라도 깨지면 종료 코드 1.

    python3 experiments/vehicle_sw/season23_summary/gate_summary22.py \\
        --json reports/vehicle-sw-summary22/run.json \\
        --gate-json reports/vehicle-sw-summary22/gate.json \\
        --txt reports/vehicle-sw-summary22/gate-run.txt
    python3 experiments/vehicle_sw/season23_summary/gate_summary22.py \\
        --from-json reports/vehicle-sw-summary22/run.json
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

from experiments.vehicle_sw.season23_summary import season_matrix as M

ROOT = M.ROOT
SCHEMA_VERSION = 1
DEFAULT_JSON = ROOT / "reports" / "vehicle-sw-summary22" / "run.json"
DEFAULT_GATE_JSON = ROOT / "reports" / "vehicle-sw-summary22" / "gate.json"
DEFAULT_TXT = ROOT / "reports" / "vehicle-sw-summary22" / "gate-run.txt"

#: 편별 수치 계약 — 각 README·게이트·단위 테스트에서 파싱한 실측 스냅샷.
MODULE_CONTRACT: dict[int, dict[str, Any]] = {
    13: {
        "key": "someip_e2e_fanout", "season": "season2", "seed": 20261236,
        "gate_total": 676, "unit_tests": 277,
        "test_file": "test_someip_e2e_fanout.py",
        "gate_groups": {
            "model": 100, "normal": 85, "scenario": 352, "contract": 122,
            "replay": 17,
        },
        "scenarios": 13, "detect_scenarios": 12, "limitations": 1,
        "limitation_keys": ["provider_scale_bias_valid_e2e"],
        "limitation_detected": 0, "fault_trials": 2400, "detected": 2400,
        "detection_rate_pct": 100.0, "isolation_trials": 2400, "isolated": 2400,
        "isolation_scope": "target", "recovery_trials": 2400, "recovered": 2400,
        "recovery_rate_pct": 100.0, "normal_trials": 600, "control_trials": 2600,
        "runtime_sec": 36.2,
        "commit": "241eaa62a760972170208b6cebf7fa0cbba151a0", "followups": [],
    },
    14: {
        "key": "gw_routing_fault", "season": "season2", "seed": 20261237,
        "gate_total": 703, "unit_tests": 265, "test_file": "test_gw_routing_fault.py",
        "gate_groups": {
            "model": 109, "normal": 85, "scenario": 365, "contract": 127,
            "replay": 17,
        },
        "scenarios": 13, "detect_scenarios": 12, "limitations": 1,
        "limitation_keys": ["priority_inversion_staggered_no_burst"],
        "limitation_detected": 0, "fault_trials": 2400, "detected": 2400,
        "detection_rate_pct": 100.0, "isolation_trials": 2400, "isolated": 2400,
        "isolation_scope": "target", "recovery_trials": 2400, "recovered": 2400,
        "recovery_rate_pct": 100.0, "normal_trials": 600, "control_trials": 2600,
        "runtime_sec": 57.4,
        "commit": "b0630eccdf6495b27d58bafbd3135ee68b2bb1eb",
        "followups": ["893f8e97119a1aee456c52a457891e54a51591fe"],
    },
    15: {
        "key": "uds_security_access", "season": "season2", "seed": 20261238,
        "gate_total": 753, "unit_tests": 193,
        "test_file": "test_uds_security_access.py",
        "gate_groups": {
            "model": 114, "normal": 74, "scenario": 406, "contract": 137,
            "replay": 22,
        },
        "scenarios": 14, "detect_scenarios": 13, "limitations": 1,
        "limitation_keys": ["seed_low_entropy_weak_prng"],
        "limitation_detected": 0, "fault_trials": 2600, "detected": 2600,
        "detection_rate_pct": 100.0, "isolation_trials": 2600, "isolated": 2600,
        "isolation_scope": "target", "recovery_trials": 2600, "recovered": 2600,
        "recovery_rate_pct": 100.0, "normal_trials": 600, "control_trials": 2800,
        "runtime_sec": 4.7,
        "commit": "0edf3ea041ab730c7d8c18a74a2b6f1d81ef14f2", "followups": [],
    },
    16: {
        "key": "uds_dtc_aging", "season": "season2", "seed": 20261239,
        "gate_total": 796, "unit_tests": 90, "test_file": "test_uds_dtc_aging.py",
        "gate_groups": {
            "model": 131, "normal": 77, "scenario": 420, "contract": 142,
            "replay": 26,
        },
        "scenarios": 14, "detect_scenarios": 13, "limitations": 1,
        "limitation_keys": ["nvm_erase_wear_unobservable"],
        "limitation_detected": 0, "fault_trials": 2600, "detected": 2600,
        "detection_rate_pct": 100.0, "isolation_trials": 2600, "isolated": 2600,
        "isolation_scope": "target", "recovery_trials": 2600, "recovered": 2600,
        "recovery_rate_pct": 100.0, "normal_trials": 600, "control_trials": 2800,
        "runtime_sec": 11.0,
        "commit": "0ebc54f82a8991a072cd38159c3b83c77a526469", "followups": [],
    },
    17: {
        "key": "order_isolation_shuffle", "season": "season2", "seed": 20261240,
        "gate_total": 1208, "unit_tests": 117,
        "test_file": "test_order_isolation_shuffle.py",
        "gate_groups": {
            "model": 173, "normal": 92, "scenario": 706, "contract": 182,
            "replay": 55,
        },
        "scenarios": 15, "detect_scenarios": 14, "limitations": 1,
        "limitation_keys": ["latency_pollution_no_outcome_change"],
        "limitation_detected": 0, "fault_trials": 2800, "detected": 2800,
        "detection_rate_pct": 100.0, "isolation_trials": 3000, "isolated": 3000,
        "isolation_scope": "target+limitation", "recovery_trials": 3000,
        "recovered": 3000, "recovery_rate_pct": 100.0, "normal_trials": 600,
        "control_trials": 3000, "runtime_sec": 6.7,
        "commit": "90d4f7982f9b10f4fb4fc53c3f983ad21dff9d3e", "followups": [],
    },
    18: {
        "key": "uds_reprogramming", "season": "season3", "seed": 20261241,
        "gate_total": 1332, "unit_tests": 114,
        "test_file": "test_uds_reprogramming.py",
        "gate_groups": {
            "model": 230, "normal": 90, "scenario": 736, "contract": 206,
            "replay": 70,
        },
        "scenarios": 15, "detect_scenarios": 14, "limitations": 1,
        "limitation_keys": ["erase_wear_unobservable"],
        "limitation_detected": 0, "fault_trials": 2800, "detected": 2800,
        "detection_rate_pct": 100.0, "isolation_trials": 3000, "isolated": 3000,
        "isolation_scope": "target+limitation", "recovery_trials": 3000,
        "recovered": 3000, "recovery_rate_pct": 100.0, "normal_trials": 600,
        "control_trials": 3000, "runtime_sec": 22.9,
        "commit": "17bed9ee3335aa75311e567b0fa19ca5ade91b49", "followups": [],
    },
    19: {
        "key": "diag_firewall", "season": "season3", "seed": 20261242,
        "gate_total": 1543, "unit_tests": 135, "test_file": "test_diag_firewall.py",
        "gate_groups": {
            "model": 283, "normal": 98, "scenario": 866, "contract": 222,
            "replay": 74,
        },
        "scenarios": 16, "detect_scenarios": 15, "limitations": 1,
        "limitation_keys": ["audit_log_drop_unobservable"],
        "limitation_detected": 0, "fault_trials": 3000, "detected": 3000,
        "detection_rate_pct": 100.0, "isolation_trials": 3200, "isolated": 3200,
        "isolation_scope": "target+limitation", "recovery_trials": 3200,
        "recovered": 3200, "recovery_rate_pct": 100.0, "normal_trials": 600,
        "control_trials": 3200, "runtime_sec": 31.4,
        "commit": "cf58536b6eb32aa859cbf9820346e0a919805f32", "followups": [],
    },
    20: {
        "key": "uds_io_routine", "season": "season3", "seed": 20261243,
        "gate_total": 1674, "unit_tests": 126, "test_file": "test_uds_io_routine.py",
        "gate_groups": {
            "model": 457, "normal": 86, "scenario": 835, "contract": 222,
            "replay": 74,
        },
        "scenarios": 16, "detect_scenarios": 15, "limitations": 1,
        "limitation_keys": ["audit_log_drop_unobservable"],
        "limitation_detected": 0, "fault_trials": 3000, "detected": 3000,
        "detection_rate_pct": 100.0, "isolation_trials": 3200, "isolated": 3200,
        "isolation_scope": "target+limitation", "recovery_trials": 3200,
        "recovered": 3200, "recovery_rate_pct": 100.0, "normal_trials": 600,
        "control_trials": 3200, "runtime_sec": 12.0,
        "commit": "a1734716506471485a773f2e6c7c5ba85814cf9d", "followups": [],
    },
    21: {
        "key": "dem_permanent_dtc", "season": "season3", "seed": 20261244,
        "gate_total": 1502, "unit_tests": 138,
        "test_file": "test_dem_permanent_dtc.py",
        "gate_groups": {
            "model": 312, "normal": 79, "scenario": 190, "contract": 900,
            "replay": 21,
        },
        "scenarios": 14, "detect_scenarios": 13, "limitations": 1,
        "limitation_keys": ["nvm_write_wear_unobservable"],
        "limitation_detected": 0, "fault_trials": 2600, "detected": 2600,
        "detection_rate_pct": 100.0, "isolation_trials": 2800, "isolated": 2800,
        "isolation_scope": "target+limitation", "recovery_trials": 2800,
        "recovered": 2800, "recovery_rate_pct": 100.0, "normal_trials": 600,
        "control_trials": 2800, "runtime_sec": 43.0,
        "commit": "9ff4843f658252a898d9c26549c6626327565d2a", "followups": [],
    },
}

#: #13~#21 시즌 2~3 총결산 계약.
TOTALS_CONTRACT: dict[str, Any] = {
    "modules": 9,
    "series_episodes": 10,
    "series_first_episode": 13,
    "series_last_episode": 22,
    "summary_number": 22,
    "summary_seed": 20261245,
    "scenarios_total": 130,
    "scenarios_detect_expected": 121,
    "limitation_scenarios": 9,
    "limitation_trials": 1800,
    "limitation_detected": 0,
    "limitation_undetected_trials": 1800,
    "fault_trials_all": 24200,
    "detected_all": 24200,
    "deterministic_trials": 24200,
    "deterministic_detected": 24200,
    "deterministic_rate_pct": 100.0,
    "detect_modules_100pct": 9,
    "total_trials_all": 26000,
    "isolation_trials": 25200,
    "isolated": 25200,
    "isolation_rate_pct": 100.0,
    "isolation_includes_limitation_modules": [17, 18, 19, 20, 21],
    "recovery_trials": 25200,
    "recovered": 25200,
    "recovery_rate_pct": 100.0,
    "normal_trials": 5400,
    "normal_false_alarms": 0,
    "control_trials": 26000,
    "control_false_alarms": 0,
    "gate_total": 10187,
    "gate_passed": 10187,
    "gate_failed": 0,
    "unit_tests": 1455,
    "sim_runtime_sum_sec": 225.3,
    "sim_runtime_max_sec": 57.4,
    "sim_runtime_max_module": 14,
    "crosscheck_ok_modules": 9,
}

#: 모듈 게이트 그룹별 합계 계약(5그룹 합 = 10,187).
GROUP_CONTRACT: dict[str, int] = {
    "contract": 2260, "model": 1909, "normal": 766, "replay": 376,
    "scenario": 4876,
}

#: 시즌 2(#13~#17)·시즌 3(#18~#22) 소계 계약.
SEASON_CONTRACT: dict[str, dict[str, Any]] = {
    "season2": {
        "first_episode": 13, "last_episode": 17,
        "episodes": [13, 14, 15, 16, 17], "episode_count": 5,
        "matrix_modules": [13, 14, 15, 16, 17], "module_count": 5,
        "summary_episode": None,
        "scenarios_total": 69, "scenarios_detect_expected": 64,
        "limitation_scenarios": 5, "limitation_trials": 1000,
        "limitation_detected": 0, "fault_trials": 12800, "detected": 12800,
        "detection_rate_pct": 100.0, "isolation_trials": 13000, "isolated": 13000,
        "recovery_trials": 13000, "recovered": 13000, "normal_trials": 3000,
        "control_trials": 13800, "gate_total": 4136, "gate_passed": 4136,
        "unit_tests": 942, "sim_runtime_sum_sec": 116.0,
    },
    "season3": {
        "first_episode": 18, "last_episode": 22,
        "episodes": [18, 19, 20, 21, 22], "episode_count": 5,
        "matrix_modules": [18, 19, 20, 21], "module_count": 4,
        "summary_episode": 22,
        "scenarios_total": 61, "scenarios_detect_expected": 57,
        "limitation_scenarios": 4, "limitation_trials": 800,
        "limitation_detected": 0, "fault_trials": 11400, "detected": 11400,
        "detection_rate_pct": 100.0, "isolation_trials": 12200, "isolated": 12200,
        "recovery_trials": 12200, "recovered": 12200, "normal_trials": 2400,
        "control_trials": 12200, "gate_total": 6051, "gate_passed": 6051,
        "unit_tests": 513, "sim_runtime_sum_sec": 109.3,
    },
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


def _module_numbers() -> list[int]:
    return list(range(M.FIRST_MODULE, M.LAST_MODULE + 1))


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
    _add(checks, "contract", "cfg.first_module", "첫 모듈",
         M.FIRST_MODULE, cfg.get("first_module"))
    _add(checks, "contract", "cfg.last_module", "마지막 모듈",
         M.LAST_MODULE, cfg.get("last_module"))
    _add(checks, "contract", "cfg.series_first_episode", "시리즈 첫 편",
         M.SERIES_FIRST_EPISODE, cfg.get("series_first_episode"))
    _add(checks, "contract", "cfg.series_last_episode", "시리즈 마지막 편",
         M.SERIES_LAST_EPISODE, cfg.get("series_last_episode"))
    _add(checks, "contract", "cfg.base_seed", "첫 시드",
         M.BASE_SEED, cfg.get("base_seed"))
    _add(checks, "contract", "cfg.summary_seed", "총결산 시드",
         M.SUMMARY_SEED, cfg.get("summary_seed"))
    _add(checks, "contract", "cfg.trials_per_scenario", "시나리오당 시행",
         M.TRIALS_PER_SCENARIO, cfg.get("trials_per_scenario"))
    _add(checks, "contract", "cfg.seasons", "시즌 목록",
         ["season2", "season3"], cfg.get("seasons"))
    modules = run.get("modules", [])
    _add(checks, "contract", "cfg.modules_len", "모듈 행 수",
         M.MODULE_COUNT, len(modules))
    numbers = [int(row["number"]) for row in modules]
    _add(checks, "contract", "cfg.module_numbers", "편 번호 13..21",
         _module_numbers(), numbers)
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
    expected_numbers = _module_numbers()
    _add(checks, "traceability", "tr.discovered_numbers", "발견한 편 번호 13..22",
         list(range(M.SERIES_FIRST_EPISODE, M.SERIES_LAST_EPISODE + 1)),
         tr.get("discovered_numbers"))
    _add(checks, "traceability", "tr.discovered_modules", "발견한 모듈 번호",
         expected_numbers, tr.get("discovered_modules"))
    _add(checks, "traceability", "tr.discovered_self", "자기 README(#22) 발견",
         True, tr.get("discovered_self"))
    _add(checks, "traceability", "tr.numbers_contiguous", "편 번호 연속",
         True, tr.get("numbers_contiguous"))
    _add(checks, "traceability", "tr.seeds_contiguous",
         "시드 연속(20261236+)", True, tr.get("seeds_contiguous"))
    _add(checks, "traceability", "tr.summary_seed_contiguous",
         "총결산 시드 20261245 이어짐", True, tr.get("summary_seed_contiguous"))
    _add(checks, "traceability", "tr.chain_complete", "추적 사슬 완성",
         M.MODULE_COUNT, tr.get("chain_complete"))
    _add(checks, "traceability", "tr.files_tracked", "추적 파일 수(9×4)",
         M.MODULE_COUNT * 4, tr.get("files_tracked"))
    _add(checks, "traceability", "tr.unique_primary_commits", "기능 커밋 고유",
         True, tr.get("unique_primary_commits"))
    mode = tr.get("git_history_mode")
    verified = tr.get("git_history_verified")
    _add(checks, "traceability", "tr.git_history_mode", "git 이력 모드", True,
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
        _add(checks, "traceability", f"{prefix}.season", f"#{number} 시즌",
             c["season"], row.get("season"))
        _add(checks, "traceability", f"{prefix}.seed", f"#{number} 시드",
             c["seed"], row.get("seed"))
        _add(checks, "traceability", f"{prefix}.title", f"#{number} 제목 있음",
             True, bool(row.get("title")))
        _add(checks, "traceability", f"{prefix}.readme", f"#{number} README 경로",
             f"experiments/vehicle_sw/{c['key']}/README.md", files.get("readme"))
        gate_ok = str(files.get("gate", "")).startswith(
            f"experiments/vehicle_sw/{c['key']}/gate_"
        ) and str(files.get("gate", "")).endswith(".py")
        _add(checks, "traceability", f"{prefix}.gate_path",
             f"#{number} 게이트 파일명", True, gate_ok)
        _add(checks, "traceability", f"{prefix}.test", f"#{number} 단위 테스트 경로",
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
        _add(checks, "traceability", f"{prefix}.crosscheck_ok",
             f"#{number} README↔게이트 계약 교차 검증",
             True, row.get("crosscheck", {}).get("ok"))
        contract = row.get("gate_contract", {})
        contract_ok = contract.get("available") is True and all(
            key in contract for key in M._CONTRACT_KEYS
        )
        _add(checks, "traceability", f"{prefix}.gate_contract",
             f"#{number} 게이트 골든 계약 읽기", True, contract_ok)


def _coverage_checks(checks: list[dict[str, Any]], run: dict[str, Any]) -> None:
    rows = _rows_by_number(run)
    for number in _module_numbers():
        c = MODULE_CONTRACT[number]
        row = rows.get(number, {})
        scenarios = row.get("scenarios", {})
        trials = row.get("trials", {})
        gate = row.get("gate", {})
        prefix = f"cv{number}"
        _add(checks, "coverage", f"{prefix}.scenarios",
             f"#{number} 시나리오 수", c["scenarios"], scenarios.get("total"))
        _add(checks, "coverage", f"{prefix}.limitation_keys",
             f"#{number} 의도된 한계 키",
             (c["limitations"], sorted(c["limitation_keys"])),
             (scenarios.get("limitation_count"),
              sorted(scenarios.get("limitation_keys", []))))
        _add(checks, "coverage", f"{prefix}.detect_expected",
             f"#{number} 탐지 대상 시나리오",
             c["detect_scenarios"], scenarios.get("detect_expected"))
        _add(checks, "coverage", f"{prefix}.limitation_detected",
             f"#{number} 한계 탐지 시행",
             c["limitation_detected"], scenarios.get("limitation_detected"))
        _add(checks, "coverage", f"{prefix}.detected",
             f"#{number} 탐지 수", c["detected"], trials.get("detected"))
        _add(checks, "coverage", f"{prefix}.rate",
             f"#{number} 탐지율",
             c["detection_rate_pct"], trials.get("detection_rate_pct"))
        _add(checks, "coverage", f"{prefix}.fault_trials",
             f"#{number} 결함 시행", c["fault_trials"], trials.get("fault_trials"))
        _add(checks, "coverage", f"{prefix}.isolation",
             f"#{number} 격리(시행·격리·율·범위)",
             (c["isolation_trials"], c["isolated"], 100.0, c["isolation_scope"]),
             (trials.get("isolation_trials"), trials.get("isolated"),
              trials.get("isolation_rate_pct"), trials.get("isolation_scope")))
        _add(checks, "coverage", f"{prefix}.recovery",
             f"#{number} 복구(시행·복구·율)",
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
        _add(checks, "coverage", f"{prefix}.gate",
             f"#{number} 게이트 통과",
             (c["gate_total"], c["gate_total"]),
             (gate.get("passed"), gate.get("total")))
        _add(checks, "coverage", f"{prefix}.gate_groups",
             f"#{number} 게이트 그룹", c["gate_groups"], gate.get("groups"))
        _add(checks, "coverage", f"{prefix}.crosscheck_ok",
             f"#{number} 교차 검증", True, row.get("crosscheck", {}).get("ok"))
    cov = run.get("coverage", {})
    _add(checks, "coverage", "cv.coverage_pct", "커버리지 100 %",
         100.0, cov.get("coverage_pct"))
    _add(checks, "coverage", "cv.fields_total", "전체 필드 수(12×9)",
         M.MODULE_COUNT * 12, cov.get("fields_total"))
    _add(checks, "coverage", "cv.fields_filled", "채운 필드 수",
         M.MODULE_COUNT * 12, cov.get("fields_filled"))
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
    _add(checks, "performance", "pf.files_parsed", "파싱 파일 수 36",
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
    for number in _module_numbers():
        _add(checks, "performance", f"pf{number}.runtime",
             f"#{number} 실행 시간(초)",
             MODULE_CONTRACT[number]["runtime_sec"],
             rows.get(number, {}).get("runtime", {}).get("sec"))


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
         "modules+seasons+totals+traceability+coverage", det.get("fields"))
    rows = run.get("modules", [])
    numbers = [int(row["number"]) for row in rows]
    _add(checks, "determinism", "dt.modules_sorted", "모듈 순서 13..21",
         _module_numbers(), numbers)
    seasons = run.get("seasons", {})
    _add(checks, "determinism", "dt.seasons_sorted", "시즌 순서·편 목록",
         (["season2", "season3"], [13, 14, 15, 16, 17, 18, 19, 20, 21, 22]),
         (sorted(seasons), [ep for s in ("season2", "season3")
                            for ep in seasons.get(s, {}).get("episodes", [])]))
    keys = [key for row in rows for key in row.get("scenarios", {}).get("keys", [])]
    _add(checks, "determinism", "dt.scenarios_complete", "시나리오 키 총수",
         run.get("totals", {}).get("scenarios_total"), len(keys))
    limitation_keys = [
        key for row in rows
        for key in row.get("scenarios", {}).get("limitation_keys", [])
    ]
    _add(checks, "determinism", "dt.limitation_keys_complete",
         "한계 키 총수", run.get("totals", {}).get("limitation_scenarios"),
         len(limitation_keys))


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
    seasons = run.get("seasons", {})
    _add(checks, "aggregate", "ag.season_keys", "시즌 키 목록",
         ["season2", "season3"], sorted(seasons))
    for season_key, contract in SEASON_CONTRACT.items():
        season = seasons.get(season_key, {})
        for field, expected in contract.items():
            _add(checks, "aggregate", f"ag.{season_key}.{field}",
                 f"{season_key} {field}", expected, season.get(field))
    both = list(seasons.values())
    _add(checks, "aggregate", "ag.seasons_scenarios_sum",
         "시즌 합 = 전체 시나리오",
         totals.get("scenarios_total"),
         sum(int(s.get("scenarios_total", 0)) for s in both))
    _add(checks, "aggregate", "ag.seasons_gate_sum", "시즌 합 = 전체 게이트",
         totals.get("gate_total"),
         sum(int(s.get("gate_total", 0)) for s in both))
    _add(checks, "aggregate", "ag.seasons_tests_sum",
         "시즌 합 = 전체 단위 테스트",
         totals.get("unit_tests"),
         sum(int(s.get("unit_tests", 0)) for s in both))
    _add(checks, "aggregate", "ag.seasons_fault_sum", "시즌 합 = 전체 결함 시행",
         totals.get("fault_trials_all"),
         sum(int(s.get("fault_trials", 0)) for s in both))


def _replay_checks(checks: list[dict[str, Any]], run: dict[str, Any]) -> None:
    det = run.get("determinism", {})
    _add(checks, "replay", "rp.digest_recomputed",
         "run.json 에서 다이제스트 재계산",
         det.get("digest_a"), M.digest_of(run))
    totals_recomputed = M.summarize_modules(run.get("modules", []))
    _add(checks, "replay", "rp.totals_recomputed",
         "모듈 행에서 합계 재계산", run.get("totals"), totals_recomputed)
    seasons_recomputed = M.summarize_seasons(run.get("modules", []))
    _add(checks, "replay", "rp.seasons_recomputed",
         "모듈 행에서 시즌 소계 재계산", run.get("seasons"), seasons_recomputed)
    coverage_recomputed = M.evaluate_coverage(run.get("modules", []))
    _add(checks, "replay", "rp.coverage_recomputed",
         "모듈 행에서 커버리지 재계산", run.get("coverage"), coverage_recomputed)
    groups: dict[str, int] = {}
    for row in run.get("modules", []):
        for name, value in row.get("gate", {}).get("groups", {}).items():
            groups[name] = groups.get(name, 0) + int(value)
    _add(checks, "replay", "rp.gate_groups_recomputed",
         "게이트 그룹 합계 재계산",
         run.get("totals", {}).get("gate_groups"), dict(sorted(groups.items())))
    _add(checks, "replay", "rp.module_count_replay",
         "모듈 수 재계산", M.MODULE_COUNT, len(run.get("modules", [])))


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
        "### 차량 SW QA #22 — 시즌 2~3(#13~#22) 통합 회귀 매트릭스·총결산",
        f"통합 회귀 매트릭스 게이트 — {summary['verdict']} "
        f"({summary['passed']}/{summary['total']})",
        "",
        "| # | 모듈 | 시나리오 | 한계 | 탐지 | 격리 | 복구 | 게이트 | 테스트 |",
        "|---|---|---|---|---|---|---|---|---|",
    ]
    for row in gate["module_rows"]:
        trials = row["trials"]
        lines.append(
            f"| {row['number']} | {row['key']} | {row['scenarios']['total']} | "
            f"{row['scenarios']['limitation_count']} | "
            f"{trials['detected']}/{trials['fault_trials']} "
            f"({trials['detection_rate_pct']} %) | "
            f"{trials['isolated']}/{trials['isolation_trials']} | "
            f"{trials['recovered']}/{trials['recovery_trials']} | "
            f"{row['gate']['passed']}/{row['gate']['total']} | "
            f"{row['unit_tests']['collected']} |"
        )
    tot = gate["totals"]
    lines.append("")
    lines.append(
        f"- 총결산: 모듈 {tot['modules']}개 · 시리즈 {tot['series_episodes']}편"
        f" (#{tot['series_first_episode']}~#{tot['series_last_episode']}) ·"
        f" 시나리오 {tot['scenarios_total']}종 · 한계 {tot['limitation_scenarios']}종"
        f" · 게이트 {tot['gate_passed']:,}/{tot['gate_total']:,} · 단위 테스트"
        f" {tot['unit_tests']:,}개"
    )
    lines.append(
        f"- 정상 {tot['normal_trials']:,}회 오탐"
        f" {tot['normal_false_alarms']}/{tot['normal_trials']:,} · 대조"
        f" {tot['control_trials']:,}회 오탐"
        f" {tot['control_false_alarms']}/{tot['control_trials']:,} · 탐지"
        f" {tot['deterministic_detected']:,}/{tot['deterministic_trials']:,}"
        f" ({tot['deterministic_rate_pct']} %) · 격리 {tot['isolated']:,}"
        f"/{tot['isolation_trials']:,} · 복구 {tot['recovered']:,}"
        f"/{tot['recovery_trials']:,} ({tot['recovery_rate_pct']} %)"
    )
    for key, season in gate.get("seasons", {}).items():
        lines.append(
            f"- {key}: 편 #{season['first_episode']}~#{season['last_episode']}"
            f" · 모듈 {season['module_count']}개 · 시나리오"
            f" {season['scenarios_total']}종 · 게이트 {season['gate_passed']:,}"
            f"/{season['gate_total']:,} · 테스트 {season['unit_tests']:,}개"
        )
    lines.append(
        f"- 결정론 다이제스트 {gate['determinism']['digest_a'][:16]}…"
        f" (일치 {gate['determinism']['equal']})"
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
        description="차량 SW QA #22 시즌 2~3 통합 회귀 매트릭스 게이트"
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
        "seasons": run.get("seasons", {}),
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
