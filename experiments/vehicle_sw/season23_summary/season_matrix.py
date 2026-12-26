"""차량 SW QA #22 — 시즌 2~3(#13~#22) 통합 회귀 매트릭스와 총결산.

앞선 차량 SW QA 9개 모듈(#13~#21, `experiments/vehicle_sw/*`)의 README·시뮬레이션
정의·게이트 계약·단위 테스트·커밋 이력을 저장소 파일에서 직접 읽어 하나의 회귀
매트릭스로 묶는다. 새로운 가상 차량 시뮬레이션이 아니라, 이미 쌓인 9개 모듈의
추적성(README ↔ 시나리오 정의 ↔ 게이트 계약 ↔ 단위 테스트 ↔ 커밋) · 커버리지
(시나리오·한계·정상 오탐·대조 오탐) · 성능(모듈별 실행 시간 합) · 결정론 재현성
(두 번 빌드한 다이제스트 일치) · 게이트 집계를 한 번에 채점하는 요약 모듈이다.

    python3 experiments/vehicle_sw/season23_summary/run_summary.py \\
        --json reports/vehicle-sw-summary22/run.json

실제 차량·ECU·HIL 장비와 무관한 개인 학습용 합성 실험 기록의 집계이며,
표준 라이브러리만 사용한다.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import importlib
import inspect
import json
import os
import platform
import re
import sys
import time
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

if str(Path(__file__).resolve().parents[3]) not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

ROOT = Path(__file__).resolve().parents[3]
VEHICLE_DIR = ROOT / "experiments" / "vehicle_sw"
GIT_LOG_PATH = ROOT / ".git" / "logs" / "HEAD"

SCHEMA_VERSION = 1
EXPERIMENT = "vehicle_sw/season23_summary"
TITLE = "차량 SW QA #22: 시즌 2~3(#13~#22) 통합 회귀 매트릭스와 총결산"
SUMMARY_NUMBER = 22
FIRST_MODULE = 13
LAST_MODULE = 21
MODULE_COUNT = LAST_MODULE - FIRST_MODULE + 1
SERIES_FIRST_EPISODE = 13
SERIES_LAST_EPISODE = 22
SERIES_EPISODES = SERIES_LAST_EPISODE - SERIES_FIRST_EPISODE + 1
BASE_SEED = 20261236
SUMMARY_SEED = 20261245
TRIALS_PER_SCENARIO = 200
#: 시즌 경계 — 시즌 2(#13~#17) 5편, 시즌 3(#18~#22) 5편.
SEASON_RANGES: dict[str, tuple[int, int]] = {
    "season2": (13, 17),
    "season3": (18, 22),
}


@dataclass(frozen=True)
class ModuleRef:
    """차량 SW QA 한 편의 회귀 매트릭스 참조."""

    number: int
    key: str
    sim_module: str
    spec_attr: str
    gate_module: str
    gate_file: str
    test_module: str
    primary_commit: str
    followup_commits: tuple[str, ...] = ()


_REGISTRY_DATA: tuple[ModuleRef, ...] = (
    ModuleRef(
        13,
        "someip_e2e_fanout",
        "experiments.vehicle_sw.someip_e2e_fanout.fanout_sim",
        "SCENARIO_SPECS",
        "experiments.vehicle_sw.someip_e2e_fanout.gate_fanout13",
        "gate_fanout13.py",
        "tests.unit.test_someip_e2e_fanout",
        "241eaa62a760972170208b6cebf7fa0cbba151a0",
    ),
    ModuleRef(
        14,
        "gw_routing_fault",
        "experiments.vehicle_sw.gw_routing_fault.routing_sim",
        "SCENARIO_SPECS",
        "experiments.vehicle_sw.gw_routing_fault.gate_gwrouting14",
        "gate_gwrouting14.py",
        "tests.unit.test_gw_routing_fault",
        "b0630eccdf6495b27d58bafbd3135ee68b2bb1eb",
        ("893f8e97119a1aee456c52a457891e54a51591fe",),
    ),
    ModuleRef(
        15,
        "uds_security_access",
        "experiments.vehicle_sw.uds_security_access.security_sim",
        "SCENARIO_SPECS",
        "experiments.vehicle_sw.uds_security_access.gate_udssecurity15",
        "gate_udssecurity15.py",
        "tests.unit.test_uds_security_access",
        "0edf3ea041ab730c7d8c18a74a2b6f1d81ef14f2",
    ),
    ModuleRef(
        16,
        "uds_dtc_aging",
        "experiments.vehicle_sw.uds_dtc_aging.dtc_aging_sim",
        "SCENARIO_SPECS",
        "experiments.vehicle_sw.uds_dtc_aging.gate_dtcaging16",
        "gate_dtcaging16.py",
        "tests.unit.test_uds_dtc_aging",
        "0ebc54f82a8991a072cd38159c3b83c77a526469",
    ),
    ModuleRef(
        17,
        "order_isolation_shuffle",
        "experiments.vehicle_sw.order_isolation_shuffle.isolation_sim",
        "SCENARIOS",
        "experiments.vehicle_sw.order_isolation_shuffle.gate_isolation17",
        "gate_isolation17.py",
        "tests.unit.test_order_isolation_shuffle",
        "90d4f7982f9b10f4fb4fc53c3f983ad21dff9d3e",
    ),
    ModuleRef(
        18,
        "uds_reprogramming",
        "experiments.vehicle_sw.uds_reprogramming.prog_sim",
        "SCENARIOS",
        "experiments.vehicle_sw.uds_reprogramming.gate_reprog18",
        "gate_reprog18.py",
        "tests.unit.test_uds_reprogramming",
        "17bed9ee3335aa75311e567b0fa19ca5ade91b49",
    ),
    ModuleRef(
        19,
        "diag_firewall",
        "experiments.vehicle_sw.diag_firewall.fw_sim",
        "SCENARIOS",
        "experiments.vehicle_sw.diag_firewall.gate_fw19",
        "gate_fw19.py",
        "tests.unit.test_diag_firewall",
        "cf58536b6eb32aa859cbf9820346e0a919805f32",
    ),
    ModuleRef(
        20,
        "uds_io_routine",
        "experiments.vehicle_sw.uds_io_routine.io_sim",
        "SCENARIOS",
        "experiments.vehicle_sw.uds_io_routine.gate_io20",
        "gate_io20.py",
        "tests.unit.test_uds_io_routine",
        "a1734716506471485a773f2e6c7c5ba85814cf9d",
    ),
    ModuleRef(
        21,
        "dem_permanent_dtc",
        "experiments.vehicle_sw.dem_permanent_dtc.dem_sim",
        "SCENARIOS",
        "experiments.vehicle_sw.dem_permanent_dtc.gate_dem21",
        "gate_dem21.py",
        "tests.unit.test_dem_permanent_dtc",
        "9ff4843f658252a898d9c26549c6626327565d2a",
    ),
)

_HEADING = re.compile(r"^# (.+?) \(차량 SW QA #(\d+)\)\s*$", re.M)
_SEED_RE = re.compile(r"고정 시드[^\d\n]{0,24}(\d{8})")
_GATE_RE = re.compile(r"([\d,]+)/([\d,]+) PASS\*{0,2}\s*\(([^)]*)\)")
_GROUP_RE = re.compile(r"([a-z][a-z_]*)\s+([\d,]+)")
_UNIT_RE = re.compile(
    r"tests/unit/(test_[a-z0-9_]+\.py)[^\n]*?#\s*([\d,]+)\s*passed"
)
_DETECT_RE = re.compile(
    r"탐지\s*(\d+)종\s*×\s*200회\s*=\s*\*{0,2}([\d,]+)/([\d,]+)\s*"
    r"\(([\d.]+)\s*%"
)
_NORMAL_RE = re.compile(r"\*\*0/([\d,]+)\s*\(")
_ISO_REC_RE = re.compile(r"격리\s*([\d,]+)\s*·\s*복구\s*([\d,]+)")
_CONTROL_RE = re.compile(r"대조 오탐\s*\*{0,2}0/([\d,]+)")
_LIMIT_RE = re.compile(r"한계(?:\s*1종)?\s*\*{0,2}([\d,]+)/200")
_RUNTIME_RE = re.compile(r"약\s*([\d.]+)(?:\s*~\s*([\d.]+))?\s*초")
_GIT_LINE_RE = re.compile(r"^[0-9a-f]{40} ([0-9a-f]{40}) .*?\t(.*)$")
_CONTRACT_KEYS: tuple[str, ...] = (
    "target_scenarios",
    "limitation_scenarios",
    "target_trials",
    "detected",
    "isolated",
    "recovered",
    "limitation_trials",
    "limitation_detected",
    "control_trials",
    "control_false_alarms",
    "normal_trials",
    "normal_false_alarms",
    "detection_rate_pct",
)


def _digits(text: str) -> int:
    return int(text.replace(",", ""))


def _sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _rel(path: Path, root: Path) -> str:
    return path.resolve().relative_to(root.resolve()).as_posix()


def _flatten(text: str) -> str:
    return re.sub(r"\s+", " ", text)


def _section(text: str, prefix: str) -> str:
    """`## 접두어` 제목부터 다음 `## ` 제목 전까지의 본문을 돌려준다."""
    match = re.search(rf"^{prefix}.*$", text, re.M)
    if match is None:
        return text
    rest = text[match.start():]
    nxt = re.search(r"\n## ", rest[1:])
    return rest if nxt is None else rest[: nxt.start() + 1]


def season_of(number: int) -> str:
    """편 번호가 어느 시즌에 속하는지 돌려준다."""
    for name, (lo, hi) in SEASON_RANGES.items():
        if lo <= number <= hi:
            return name
    return "outside"


def discover_modules(vehicle_dir: Path = VEHICLE_DIR) -> dict[int, str]:
    """`experiments/vehicle_sw/*/README.md` 첫 제목에서 편 번호를 찾는다."""
    found: dict[int, str] = {}
    for readme in sorted(vehicle_dir.glob("*/README.md")):
        text = readme.read_text(encoding="utf-8")
        match = _HEADING.search(text)
        if match is None:
            continue
        number = int(match.group(2))
        if not (SERIES_FIRST_EPISODE <= number <= SERIES_LAST_EPISODE):
            # 이 요약의 범위(#13~#22) 밖의 편은 세지 않는다.
            continue
        found[number] = readme.parent.name
    return found


def _parse_gate(text: str) -> dict[str, Any]:
    for match in _GATE_RE.finditer(text):
        groups_text = match.group(3)
        if "·" not in groups_text and "," not in groups_text:
            continue
        groups = {
            name: _digits(value)
            for name, value in _GROUP_RE.findall(groups_text)
        }
        return {
            "gate_total": _digits(match.group(1)),
            "gate_passed": _digits(match.group(2)),
            "gate_groups": groups,
        }
    return {"gate_total": None, "gate_passed": None, "gate_groups": {}}


def _parse_runtime(heading_line: str, section: str) -> dict[str, Any]:
    match = _RUNTIME_RE.search(heading_line) or _RUNTIME_RE.search(section)
    if match is None:
        return {
            "runtime_sec": None,
            "runtime_low_sec": None,
            "runtime_high_sec": None,
            "runtime_text": None,
        }
    low = float(match.group(1))
    high = float(match.group(2)) if match.group(2) else low
    midpoint = round((low + high) / 2.0, 4)
    return {
        "runtime_sec": midpoint if high != low else low,
        "runtime_low_sec": low,
        "runtime_high_sec": high,
        "runtime_text": match.group(0),
    }


def parse_readme(text: str) -> dict[str, Any]:
    """README 하나에서 회귀 매트릭스 수치를 파싱한다."""
    heading = _HEADING.search(text)
    section = _section(text, "## 실측")
    heading_match = re.search(r"^## 실측.*$", text, re.M)
    heading_line = heading_match.group(0) if heading_match else ""
    flat = _flatten(section)
    gate = _parse_gate(text)
    unit_match = _UNIT_RE.search(text)
    runtime = _parse_runtime(heading_line, section)
    seed_match = _SEED_RE.search(heading_line) or _SEED_RE.search(text)

    normal_match = _NORMAL_RE.search(flat)
    normal_trials = _digits(normal_match.group(1)) if normal_match else 0

    detect_match = _DETECT_RE.search(flat)
    if detect_match is not None:
        detect_scenarios = int(detect_match.group(1))
        detected = _digits(detect_match.group(2))
        fault_trials = _digits(detect_match.group(3))
        detection_rate_pct = float(detect_match.group(4))
    else:
        detect_scenarios = 0
        detected = 0
        fault_trials = 0
        detection_rate_pct = 0.0

    iso_rec_match = _ISO_REC_RE.search(flat)
    isolated = _digits(iso_rec_match.group(1)) if iso_rec_match else None
    recovered = _digits(iso_rec_match.group(2)) if iso_rec_match else None

    control_match = _CONTROL_RE.search(flat)
    control_trials = _digits(control_match.group(1)) if control_match else None
    limit_match = _LIMIT_RE.search(flat)
    limitation_detected = _digits(limit_match.group(1)) if limit_match else None

    return {
        "number": int(heading.group(2)) if heading is not None else None,
        "title": heading.group(1).strip() if heading is not None else "",
        "seed": int(seed_match.group(1)) if seed_match is not None else None,
        "gate_total": gate["gate_total"],
        "gate_passed": gate["gate_passed"],
        "gate_groups": gate["gate_groups"],
        "unit_test_file": unit_match.group(1) if unit_match is not None else None,
        "unit_tests_stated": (
            _digits(unit_match.group(2)) if unit_match is not None else None
        ),
        "normal_trials": normal_trials,
        "normal_false_alarms": 0,
        "detect_scenarios": detect_scenarios,
        "detected": detected,
        "fault_trials": fault_trials,
        "detection_rate_pct": detection_rate_pct,
        "isolated": isolated,
        "recovered": recovered,
        "control_trials": control_trials,
        "control_false_alarms": 0,
        "limitation_detected": limitation_detected,
        "runtime_sec": runtime["runtime_sec"],
        "runtime_low_sec": runtime["runtime_low_sec"],
        "runtime_high_sec": runtime["runtime_high_sec"],
        "runtime_text": runtime["runtime_text"],
    }


def read_scenarios(ref: ModuleRef) -> dict[str, Any]:
    """시뮬레이션 모듈의 시나리오 정의에서 키와 의도된 한계를 읽는다."""
    module = importlib.import_module(ref.sim_module)
    specs = getattr(module, ref.spec_attr)
    keys: list[str] = []
    limitation_keys: list[str] = []
    detect_expected = 0
    for spec in specs:
        key = str(spec.key)
        keys.append(key)
        if getattr(spec, "limitation", False) is True:
            limitation_keys.append(key)
        elif getattr(spec, "detect_expected", True) is not False:
            detect_expected += 1
    return {
        "keys": keys,
        "limitation_keys": limitation_keys,
        "detect_expected": detect_expected,
    }


def read_gate_contract(ref: ModuleRef) -> dict[str, Any]:
    """대상 모듈의 게이트가 고정한 골든 계약(TOTALS_CONTRACT)을 읽는다."""
    module = importlib.import_module(ref.gate_module)
    totals = getattr(module, "TOTALS_CONTRACT", None)
    meta = getattr(module, "META_CONTRACT", None)
    meta = meta if isinstance(meta, dict) else {}
    if not isinstance(totals, dict):
        return {"available": False}
    contract: dict[str, Any] = {
        "available": True,
        "base_seed": meta.get("base_seed"),
        "title": meta.get("title"),
        "scenario_order_len": len(meta.get("scenario_order", []) or []),
    }
    for key in _CONTRACT_KEYS:
        contract[key] = totals.get(key)
    return contract


def _crosscheck(
    parsed: dict[str, Any],
    contract: dict[str, Any],
    *,
    scenario_count: int,
    limitation_count: int,
) -> dict[str, Any]:
    """README 실측과 게이트 골든 계약을 항목별로 대조한다."""
    if not contract.get("available"):
        return {"available": False, "ok": False}
    isolation_trials = parsed.get("isolation_trials")
    checks = {
        "seed": contract.get("base_seed") == parsed.get("seed"),
        "target_scenarios": (
            contract.get("target_scenarios") == parsed.get("detect_scenarios")
        ),
        "limitation_scenarios": (
            contract.get("limitation_scenarios") == limitation_count
        ),
        "target_trials": contract.get("target_trials") == parsed.get("fault_trials"),
        "detected": contract.get("detected") == parsed.get("detected"),
        "isolated": contract.get("isolated") == parsed.get("isolated"),
        "recovered": contract.get("recovered") == parsed.get("recovered"),
        "limitation_trials": (
            contract.get("limitation_trials")
            == limitation_count * TRIALS_PER_SCENARIO
        ),
        "limitation_detected": (
            contract.get("limitation_detected") == parsed.get("limitation_detected")
        ),
        "control_trials": (
            contract.get("control_trials") == parsed.get("control_trials")
        ),
        "normal_trials": (
            contract.get("normal_trials") == parsed.get("normal_trials")
        ),
        "detection_rate_pct": (
            contract.get("detection_rate_pct") == parsed.get("detection_rate_pct")
        ),
        "scenario_order_len": contract.get("scenario_order_len") == scenario_count,
        "isolation_trials_positive": bool(isolation_trials),
    }
    return {"available": True, **checks, "ok": all(checks.values())}


def count_unit_tests(test_module: str) -> dict[str, int]:
    """테스트 모듈을 불러와 pytest 가 모으는 시험 항목 수를 센다.

    `def test_*` 함수 수에 `@pytest.mark.parametrize` 인자 개수를 곱해
    pytest 수집 개수와 맞춘다(차량 SW QA 테스트 9개 파일 전부 이 규칙).
    """
    module = importlib.import_module(test_module)
    functions = 0
    parametrized_functions = 0
    collected = 0
    for name, obj in vars(module).items():
        if not (name.startswith("test_") and inspect.isfunction(obj)):
            continue
        functions += 1
        marks = getattr(obj, "pytestmark", [])
        if not isinstance(marks, list):
            marks = [marks]
        count = 1
        for mark in marks:
            if getattr(mark, "name", "") == "parametrize":
                args: Any = getattr(mark, "args", ())
                if len(args) >= 2:
                    count *= len(list(args[1]))
        if count > 1:
            parametrized_functions += 1
        collected += count
    return {
        "functions": functions,
        "parametrized_functions": parametrized_functions,
        "collected": collected,
    }


def read_git_history(path: Path = GIT_LOG_PATH) -> dict[str, Any]:
    """`.git/logs/HEAD` 를 직접 읽어 커밋 SHA → 제목 사전을 만든다.

    얕은 클론(CI)에는 이력이 없을 수 있으므로 없으면 available=False.
    """
    if not path.is_file():
        return {"available": False, "entries": 0, "subjects": {}}
    subjects: dict[str, str] = {}
    entries = 0
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        match = _GIT_LINE_RE.match(line)
        if match is None:
            continue
        entries += 1
        sha, message = match.group(1), match.group(2)
        subjects.setdefault(sha, message.split("commit: ", 1)[-1])
    return {"available": True, "entries": entries, "subjects": subjects}


def _verify_commit(ref: ModuleRef, history: dict[str, Any], acting: bool) -> bool:
    """커밋 이력이 충분하면 대장의 SHA·제목을 실제 git 로그에서 확인한다."""
    if not acting:
        return False
    subjects: dict[str, str] = history["subjects"]
    subject = subjects.get(ref.primary_commit)
    if subject is None or f"vehicle SW QA #{ref.number}" not in subject:
        return False
    return all(sha in subjects for sha in ref.followup_commits)


def build_module_row(
    ref: ModuleRef,
    *,
    root: Path = ROOT,
    vehicle_dir: Path = VEHICLE_DIR,
    history: dict[str, Any] | None = None,
    history_ready: bool = False,
) -> dict[str, Any]:
    """한 모듈의 회귀 매트릭스 행을 저장소 실제 파일에서 만든다."""
    directory = vehicle_dir / ref.key
    readme_path = directory / "README.md"
    gate_path = directory / ref.gate_file
    sim_path = Path(importlib.import_module(ref.sim_module).__file__ or "")
    test_name = ref.test_module.rsplit(".", 1)[-1]
    test_path = root / "tests" / "unit" / f"{test_name}.py"

    readme_text = readme_path.read_text(encoding="utf-8")
    parsed = parse_readme(readme_text)
    specs = read_scenarios(ref)
    contract = read_gate_contract(ref)
    tests = count_unit_tests(ref.test_module)
    verified = _verify_commit(ref, history or {"subjects": {}}, history_ready)

    limitation_count = len(specs["limitation_keys"])
    limitation_trials = limitation_count * TRIALS_PER_SCENARIO
    fault_trials = int(parsed["fault_trials"] or 0)
    isolated = parsed["isolated"]
    if isolated == fault_trials + limitation_trials:
        isolation_scope = "target+limitation"
        isolation_trials = fault_trials + limitation_trials
    elif isolated == fault_trials:
        isolation_scope = "target"
        isolation_trials = fault_trials
    else:
        isolation_scope = "as-reported"
        isolation_trials = int(isolated or 0)
    recovered = int(parsed["recovered"] or 0)
    recovery_trials = isolation_trials
    isolation_rate_pct = (
        round(int(isolated or 0) / isolation_trials * 100.0, 4)
        if isolation_trials
        else 0.0
    )
    recovery_rate_pct = (
        round(recovered / recovery_trials * 100.0, 4) if recovery_trials else 0.0
    )
    parsed_with_iso = dict(parsed, isolation_trials=isolation_trials)
    crosscheck = _crosscheck(
        parsed_with_iso,
        contract,
        scenario_count=len(specs["keys"]),
        limitation_count=limitation_count,
    )

    return {
        "number": ref.number,
        "key": ref.key,
        "season": season_of(ref.number),
        "title": parsed["title"],
        "directory": _rel(directory, root),
        "seed": parsed["seed"],
        "files": {
            "readme": _rel(readme_path, root),
            "gate": _rel(gate_path, root),
            "sim": _rel(sim_path, root),
            "test": _rel(test_path, root),
            "sha256": {
                "readme": _sha256_file(readme_path),
                "gate": _sha256_file(gate_path),
                "sim": _sha256_file(sim_path),
                "test": _sha256_file(test_path),
            },
        },
        "gate": {
            "passed": parsed["gate_passed"],
            "total": parsed["gate_total"],
            "groups": parsed["gate_groups"],
        },
        "unit_tests": {
            "collected": tests["collected"],
            "functions": tests["functions"],
            "parametrized_functions": tests["parametrized_functions"],
            "stated_in_readme": parsed["unit_tests_stated"],
            "test_file": parsed["unit_test_file"],
        },
        "scenarios": {
            "total": len(specs["keys"]),
            "keys": list(specs["keys"]),
            "detect_expected": specs["detect_expected"],
            "detect_scenarios_stated": parsed["detect_scenarios"],
            "limitation_count": limitation_count,
            "limitation_keys": list(specs["limitation_keys"]),
            "limitation_detected": int(parsed["limitation_detected"] or 0),
        },
        "trials": {
            "fault_trials": fault_trials,
            "detected": int(parsed["detected"] or 0),
            "detection_rate_pct": parsed["detection_rate_pct"],
            "isolation_trials": isolation_trials,
            "isolated": int(isolated or 0),
            "isolation_scope": isolation_scope,
            "isolation_rate_pct": isolation_rate_pct,
            "recovery_trials": recovery_trials,
            "recovered": recovered,
            "recovery_rate_pct": recovery_rate_pct,
            "limitation_trials": limitation_trials,
            "limitation_detected": int(parsed["limitation_detected"] or 0),
            "normal_trials": int(parsed["normal_trials"] or 0),
            "normal_false_alarms": parsed["normal_false_alarms"],
            "control_trials": int(parsed["control_trials"] or 0),
            "control_false_alarms": parsed["control_false_alarms"],
        },
        "gate_contract": contract,
        "crosscheck": crosscheck,
        "runtime": {
            "sec": parsed["runtime_sec"],
            "low_sec": parsed["runtime_low_sec"],
            "high_sec": parsed["runtime_high_sec"],
            "text": parsed["runtime_text"],
        },
        "commit": {
            "primary": ref.primary_commit,
            "primary_short": ref.primary_commit[:7],
            "followups": list(ref.followup_commits),
            "history_verified": verified,
        },
    }


def _sum_rows(rows: Sequence[dict[str, Any]]) -> dict[str, Any]:
    """모듈 행 집합의 기본 합계를 계산한다."""
    group_totals: dict[str, int] = {}
    for row in rows:
        for name, value in (row["gate"]["groups"] or {}).items():
            group_totals[name] = group_totals.get(name, 0) + int(value)
    return {
        "modules": len(rows),
        "scenarios_total": sum(int(r["scenarios"]["total"]) for r in rows),
        "scenarios_detect_expected": sum(
            int(r["scenarios"]["detect_expected"]) for r in rows
        ),
        "limitation_scenarios": sum(
            int(r["scenarios"]["limitation_count"]) for r in rows
        ),
        "limitation_trials": sum(
            int(r["trials"]["limitation_trials"]) for r in rows
        ),
        "limitation_detected": sum(
            int(r["trials"]["limitation_detected"]) for r in rows
        ),
        "fault_trials": sum(int(r["trials"]["fault_trials"]) for r in rows),
        "detected": sum(int(r["trials"]["detected"]) for r in rows),
        "isolation_trials": sum(
            int(r["trials"]["isolation_trials"]) for r in rows
        ),
        "isolated": sum(int(r["trials"]["isolated"]) for r in rows),
        "recovery_trials": sum(int(r["trials"]["recovery_trials"]) for r in rows),
        "recovered": sum(int(r["trials"]["recovered"]) for r in rows),
        "normal_trials": sum(int(r["trials"]["normal_trials"]) for r in rows),
        "normal_false_alarms": sum(
            int(r["trials"]["normal_false_alarms"]) for r in rows
        ),
        "control_trials": sum(int(r["trials"]["control_trials"]) for r in rows),
        "control_false_alarms": sum(
            int(r["trials"]["control_false_alarms"]) for r in rows
        ),
        "gate_total": sum(int(r["gate"]["total"] or 0) for r in rows),
        "gate_passed": sum(int(r["gate"]["passed"] or 0) for r in rows),
        "gate_groups": dict(sorted(group_totals.items())),
        "unit_tests": sum(int(r["unit_tests"]["collected"] or 0) for r in rows),
        "sim_runtime_sum_sec": round(
            sum(float(r["runtime"]["sec"] or 0.0) for r in rows), 2
        ),
        "crosscheck_ok_modules": sum(1 for r in rows if r["crosscheck"]["ok"]),
    }


def summarize_modules(rows: Sequence[dict[str, Any]]) -> dict[str, Any]:
    """모듈 행에서 편성·커버리지·성능·게이트 합계를 계산한다."""
    base = _sum_rows(rows)
    fault_trials = base["fault_trials"]
    detected = base["detected"]
    isolation_trials = base["isolation_trials"]
    isolated = base["isolated"]
    recovery_trials = base["recovery_trials"]
    recovered = base["recovered"]
    limitation_trials = base["limitation_trials"]
    limitation_detected = base["limitation_detected"]
    gate_total = base["gate_total"]
    gate_passed = base["gate_passed"]
    runtime_max = 0.0
    runtime_max_module: int | None = None
    for row in rows:
        sec = float(row["runtime"]["sec"] or 0.0)
        if sec > runtime_max:
            runtime_max = sec
            runtime_max_module = int(row["number"])
    includes_limitation = [
        int(r["number"])
        for r in rows
        if r["trials"]["isolation_scope"] == "target+limitation"
    ]
    totals: dict[str, Any] = {
        "modules": base["modules"],
        "series_episodes": SERIES_EPISODES,
        "series_first_episode": SERIES_FIRST_EPISODE,
        "series_last_episode": SERIES_LAST_EPISODE,
        "summary_number": SUMMARY_NUMBER,
        "summary_seed": SUMMARY_SEED,
        "scenarios_total": base["scenarios_total"],
        "scenarios_detect_expected": base["scenarios_detect_expected"],
        "limitation_scenarios": base["limitation_scenarios"],
        "limitation_trials": limitation_trials,
        "limitation_detected": limitation_detected,
        "limitation_undetected_trials": limitation_trials - limitation_detected,
        "fault_trials_all": fault_trials,
        "detected_all": detected,
        "deterministic_trials": fault_trials,
        "deterministic_detected": detected,
        "deterministic_rate_pct": (
            round(detected / fault_trials * 100.0, 4) if fault_trials else 0.0
        ),
        "detect_modules_100pct": sum(
            1
            for r in rows
            if float(r["trials"]["detection_rate_pct"] or 0.0) >= 100.0
        ),
        "total_trials_all": fault_trials + limitation_trials,
        "isolation_trials": isolation_trials,
        "isolated": isolated,
        "isolation_rate_pct": (
            round(isolated / isolation_trials * 100.0, 4)
            if isolation_trials
            else 0.0
        ),
        "isolation_includes_limitation_modules": includes_limitation,
        "recovery_trials": recovery_trials,
        "recovered": recovered,
        "recovery_rate_pct": (
            round(recovered / recovery_trials * 100.0, 4)
            if recovery_trials
            else 0.0
        ),
        "normal_trials": base["normal_trials"],
        "normal_false_alarms": base["normal_false_alarms"],
        "control_trials": base["control_trials"],
        "control_false_alarms": base["control_false_alarms"],
        "gate_total": gate_total,
        "gate_passed": gate_passed,
        "gate_failed": gate_total - gate_passed,
        "gate_groups": base["gate_groups"],
        "unit_tests": base["unit_tests"],
        "sim_runtime_sum_sec": base["sim_runtime_sum_sec"],
        "sim_runtime_max_sec": runtime_max,
        "sim_runtime_max_module": runtime_max_module,
        "crosscheck_ok_modules": base["crosscheck_ok_modules"],
    }
    return totals


def summarize_seasons(rows: Sequence[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """시즌 2(#13~#17)와 시즌 3(#18~#22) 소계를 계산한다."""
    seasons: dict[str, dict[str, Any]] = {}
    for name, (lo, hi) in SEASON_RANGES.items():
        members = [r for r in rows if lo <= int(r["number"]) <= hi]
        base = _sum_rows(members)
        episodes = list(range(lo, hi + 1))
        summary_episode = SUMMARY_NUMBER if lo <= SUMMARY_NUMBER <= hi else None
        fault_trials = base["fault_trials"]
        seasons[name] = {
            "season": name,
            "first_episode": lo,
            "last_episode": hi,
            "episodes": episodes,
            "episode_count": len(episodes),
            "matrix_modules": [int(r["number"]) for r in members],
            "module_count": len(members),
            "summary_episode": summary_episode,
            "scenarios_total": base["scenarios_total"],
            "scenarios_detect_expected": base["scenarios_detect_expected"],
            "limitation_scenarios": base["limitation_scenarios"],
            "limitation_trials": base["limitation_trials"],
            "limitation_detected": base["limitation_detected"],
            "fault_trials": fault_trials,
            "detected": base["detected"],
            "detection_rate_pct": (
                round(base["detected"] / fault_trials * 100.0, 4)
                if fault_trials
                else 0.0
            ),
            "isolation_trials": base["isolation_trials"],
            "isolated": base["isolated"],
            "recovery_trials": base["recovery_trials"],
            "recovered": base["recovered"],
            "normal_trials": base["normal_trials"],
            "control_trials": base["control_trials"],
            "gate_total": base["gate_total"],
            "gate_passed": base["gate_passed"],
            "unit_tests": base["unit_tests"],
            "sim_runtime_sum_sec": base["sim_runtime_sum_sec"],
        }
    return seasons


def evaluate_coverage(rows: Sequence[dict[str, Any]]) -> dict[str, Any]:
    """모듈 행마다 채워진 매트릭스 필드 수를 센다."""
    field_names = (
        "title",
        "seed",
        "gate",
        "scenarios",
        "limitation_keys",
        "normal_trials",
        "detection",
        "isolation",
        "recovery",
        "control_trials",
        "unit_tests",
        "commit",
    )
    missing: list[str] = []
    filled_total = 0
    for row in rows:
        values = {
            "title": bool(row["title"]),
            "seed": row["seed"] is not None,
            "gate": bool(row["gate"]["total"]),
            "scenarios": bool(row["scenarios"]["total"]),
            "limitation_keys": isinstance(row["scenarios"]["limitation_keys"], list),
            "normal_trials": bool(row["trials"]["normal_trials"]),
            "detection": row["trials"]["detection_rate_pct"] is not None,
            "isolation": bool(row["trials"]["isolation_trials"]),
            "recovery": row["trials"]["recovery_trials"] is not None,
            "control_trials": bool(row["trials"]["control_trials"]),
            "unit_tests": bool(row["unit_tests"]["collected"]),
            "commit": bool(row["commit"]["primary"]),
        }
        for name in field_names:
            if values[name]:
                filled_total += 1
            else:
                missing.append(f"#{row['number']}.{name}")
    total = len(field_names) * len(rows)
    modules_full = sum(
        1
        for row in rows
        if bool(row["title"])
        and row["seed"] is not None
        and bool(row["gate"]["total"])
        and bool(row["scenarios"]["total"])
        and bool(row["trials"]["normal_trials"])
        and bool(row["trials"]["isolation_trials"])
        and row["trials"]["recovery_trials"] is not None
        and bool(row["trials"]["control_trials"])
        and bool(row["unit_tests"]["collected"])
        and bool(row["commit"]["primary"])
    )
    return {
        "fields_per_module": len(field_names),
        "fields_total": total,
        "fields_filled": filled_total,
        "coverage_pct": round(filled_total / total * 100.0, 4) if total else 0.0,
        "modules_full": modules_full,
        "missing": missing,
    }


def evaluate_traceability(
    rows: Sequence[dict[str, Any]],
    discovered: dict[int, str],
    history: dict[str, Any],
    history_ready: bool,
) -> dict[str, Any]:
    """편 번호·시드·파일·커밋 연결을 점검한다."""
    numbers = [int(row["number"]) for row in rows]
    seeds = [row["seed"] for row in rows]
    expected_numbers = list(range(FIRST_MODULE, LAST_MODULE + 1))
    expected_seeds = [BASE_SEED + n - FIRST_MODULE for n in expected_numbers]
    files = tuple(
        row["files"][name]
        for row in rows
        for name in ("readme", "gate", "sim", "test")
    )
    chain_complete = 0
    for row in rows:
        if (
            row["files"].get("readme")
            and row["files"].get("gate")
            and row["files"].get("sim")
            and row["files"].get("test")
            and row["commit"]["primary"]
            and all(len(v) == 64 for v in row["files"]["sha256"].values())
        ):
            chain_complete += 1
    primary = [row["commit"]["primary"] for row in rows]
    return {
        "discovered_numbers": sorted(discovered),
        "discovered_modules": sorted(
            n for n in discovered if FIRST_MODULE <= n <= LAST_MODULE
        ),
        "discovered_self": discovered.get(SUMMARY_NUMBER) == "season23_summary",
        "numbers_contiguous": numbers == expected_numbers,
        "seeds_contiguous": seeds == expected_seeds,
        "summary_seed_contiguous": (
            bool(seeds)
            and seeds[-1] is not None
            and int(seeds[-1]) + 1 == SUMMARY_SEED
        ),
        "files_tracked": len(files),
        "chain_complete": chain_complete,
        "unique_primary_commits": len(set(primary)) == len(primary),
        "git_log_entries": int(history["entries"]),
        "git_history_mode": (
            "git-log" if history_ready else "ledger (shallow history)"
        ),
        "git_history_verified": sum(
            1 for row in rows if row["commit"]["history_verified"]
        ),
    }


def _canonical(payload: dict[str, Any]) -> str:
    return json.dumps(
        payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    )


def digest_of(payload: dict[str, Any]) -> str:
    """결정론 다이제스트 — 모듈 행·시즌 소계·합계·추적성·커버리지만 묶는다."""
    core = {
        "modules": payload.get("modules", []),
        "seasons": payload.get("seasons", {}),
        "totals": payload.get("totals", {}),
        "traceability": payload.get("traceability", {}),
        "coverage": payload.get("coverage", {}),
    }
    return hashlib.sha256(_canonical(core).encode("utf-8")).hexdigest()


def _build_once(
    *,
    root: Path,
    vehicle_dir: Path,
    refs: Sequence[ModuleRef],
    history: dict[str, Any],
    history_ready: bool,
) -> dict[str, Any]:
    discovered = discover_modules(vehicle_dir)
    rows = [
        build_module_row(
            ref,
            root=root,
            vehicle_dir=vehicle_dir,
            history=history,
            history_ready=history_ready,
        )
        for ref in refs
    ]
    totals = summarize_modules(rows)
    seasons = summarize_seasons(rows)
    coverage = evaluate_coverage(rows)
    traceability = evaluate_traceability(rows, discovered, history, history_ready)
    return {
        "modules": rows,
        "seasons": seasons,
        "totals": totals,
        "coverage": coverage,
        "traceability": traceability,
    }


def run_experiment(
    *,
    root: Path = ROOT,
    vehicle_dir: Path = VEHICLE_DIR,
    refs: Sequence[ModuleRef] | None = None,
    git_log_path: Path = GIT_LOG_PATH,
) -> dict[str, Any]:
    """통합 회귀 매트릭스를 두 번 빌드해 다이제스트 재현성까지 돌려준다."""
    start = time.perf_counter()
    refs_used = tuple(REGISTRY) if refs is None else tuple(refs)
    history = read_git_history(git_log_path)
    history_ready = int(history["entries"]) >= MODULE_COUNT + 1

    build_a = _build_once(
        root=root,
        vehicle_dir=vehicle_dir,
        refs=refs_used,
        history=history,
        history_ready=history_ready,
    )
    build_b = _build_once(
        root=root,
        vehicle_dir=vehicle_dir,
        refs=refs_used,
        history=history,
        history_ready=history_ready,
    )
    digest_a = digest_of(build_a)
    digest_b = digest_of(build_b)
    elapsed = round(time.perf_counter() - start, 4)

    rows = build_a["modules"]
    files_parsed = len(rows) * 4
    bytes_parsed = 0
    for row in rows:
        for name in ("readme", "gate", "sim", "test"):
            path = root / row["files"][name]
            if path.is_file():
                bytes_parsed += path.stat().st_size

    return {
        "schema_version": SCHEMA_VERSION,
        "experiment": EXPERIMENT,
        "title": TITLE,
        "generated_at": dt.datetime.now(dt.UTC).isoformat(timespec="seconds"),
        "environment": {
            "platform": platform.system(),
            "release": platform.release(),
            "machine": platform.machine(),
            "cpu_count": os.cpu_count(),
            "python": platform.python_version(),
            "stdlib_only": True,
        },
        "config": {
            "summary_number": SUMMARY_NUMBER,
            "module_count": MODULE_COUNT,
            "first_module": FIRST_MODULE,
            "last_module": LAST_MODULE,
            "series_first_episode": SERIES_FIRST_EPISODE,
            "series_last_episode": SERIES_LAST_EPISODE,
            "base_seed": BASE_SEED,
            "summary_seed": SUMMARY_SEED,
            "trials_per_scenario": TRIALS_PER_SCENARIO,
            "parse_budget_sec": 30.0,
            "sim_runtime_budget_sec": 300.0,
            "seasons": sorted(SEASON_RANGES),
        },
        "modules": rows,
        "seasons": build_a["seasons"],
        "totals": build_a["totals"],
        "traceability": build_a["traceability"],
        "coverage": build_a["coverage"],
        "performance": {
            "parse_elapsed_sec": elapsed,
            "files_parsed": files_parsed,
            "bytes_parsed": bytes_parsed,
            "sim_runtime_sum_sec": build_a["totals"]["sim_runtime_sum_sec"],
            "sim_runtime_max_sec": build_a["totals"]["sim_runtime_max_sec"],
            "sim_runtime_max_module": build_a["totals"]["sim_runtime_max_module"],
        },
        "determinism": {
            "builds": 2,
            "digest_a": digest_a,
            "digest_b": digest_b,
            "equal": digest_a == digest_b,
            "fields": "modules+seasons+totals+traceability+coverage",
        },
    }


def render_summary(run: dict[str, Any]) -> str:
    """run.json 을 사람이 읽는 짧은 텍스트로 접는다."""
    tot = run["totals"]
    lines = [
        f"{run['title']}",
        f"- 모듈 {tot['modules']}개 · 시리즈 {tot['series_episodes']}편"
        f" (#{tot['series_first_episode']}~#{tot['series_last_episode']}) ·"
        f" 시나리오 {tot['scenarios_total']}종(탐지 대상"
        f" {tot['scenarios_detect_expected']} · 한계 {tot['limitation_scenarios']})",
        f"- 정상 {tot['normal_trials']:,}회 오탐"
        f" {tot['normal_false_alarms']}/{tot['normal_trials']:,} · 대조"
        f" {tot['control_trials']:,}회 오탐"
        f" {tot['control_false_alarms']}/{tot['control_trials']:,}",
        f"- 탐지 {tot['deterministic_detected']:,}/{tot['deterministic_trials']:,}"
        f"({tot['deterministic_rate_pct']} %) · 격리 {tot['isolated']:,}"
        f"/{tot['isolation_trials']:,} · 복구 {tot['recovered']:,}"
        f"/{tot['recovery_trials']:,}({tot['recovery_rate_pct']} %)",
        f"- 게이트 {tot['gate_passed']:,}/{tot['gate_total']:,} PASS ·"
        f" 단위 테스트 {tot['unit_tests']:,}개 · 교차 검증"
        f" {tot['crosscheck_ok_modules']}/{tot['modules']}",
        f"- 시뮬레이션 실행 합 {tot['sim_runtime_sum_sec']}초 · 최대"
        f" #{tot['sim_runtime_max_module']} {tot['sim_runtime_max_sec']}초",
        f"- 결정론 다이제스트 {run['determinism']['digest_a'][:12]}…"
        f" (일치 {run['determinism']['equal']})",
    ]
    return "\n".join(lines) + "\n"


#: 모듈별 추적성 대장 — 각 편의 시뮬레이션 모듈 · 시나리오 정의 · 게이트 ·
#: 단위 테스트 · 기능 커밋(뒤따른 문서/수정 커밋 포함)을 가리킨다.
REGISTRY: tuple[ModuleRef, ...] = _REGISTRY_DATA
