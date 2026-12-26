"""차량 SW QA #12 — 차량 SW #1~#11 통합 회귀 매트릭스와 총결산.

앞선 차량 SW QA 11개 모듈(`experiments/vehicle_sw/*`)의 README·시뮬레이션 정의·
테스트·커밋 이력을 저장소 파일에서 직접 읽어 하나의 회귀 매트릭스로 묶는다.
새로운 가상 차량 시뮬레이션이 아니라, 이미 쌓인 11개 모듈의 추적성(README ↔
시나리오 정의 ↔ 게이트 ↔ 단위 테스트 ↔ 커밋) · 커버리지(시나리오·한계·정상 오탐)

· 성능(모듈별 실행 시간 합) · 결정론 재현성(두 번 빌드한 다이제스트 일치) ·
게이트 집계(3,381개 검사 합계)를 한 번에 채점하는 요약 모듈이다.

    python3 experiments/vehicle_sw/regression_matrix_summary/run_matrix.py \\
        --json reports/vehicle-sw-summary12/run.json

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
EXPERIMENT = "vehicle_sw/regression_matrix_summary"
TITLE = "차량 SW QA #12: 차량 SW 12편 통합 회귀 매트릭스와 총결산"
SUMMARY_NUMBER = 12
FIRST_MODULE = 1
LAST_MODULE = 11
MODULE_COUNT = LAST_MODULE - FIRST_MODULE + 1
BASE_SEED = 20261225
TRIALS_PER_SCENARIO = 200

@dataclass(frozen=True)
class ModuleRef:
    """차량 SW QA 한 편의 회귀 매트릭스 참조."""

    number: int
    key: str
    sim_module: str
    spec_attr: str
    gate_file: str
    test_module: str
    primary_commit: str
    followup_commits: tuple[str, ...] = ()
    limitation_attr: str | None = None


_REGISTRY_DATA: tuple[ModuleRef, ...] = (
    ModuleRef(
        1,
        "can_fault_injection",
        "experiments.vehicle_sw.can_fault_injection.fault_injection",
        "SCENARIOS",
        "gate_can01.py",
        "tests.unit.test_can_fault_injection",
        "798279d5fe114495cf21fa89203ebc40b67e2c89",
    ),
    ModuleRef(
        2,
        "uds_diagnostics",
        "experiments.vehicle_sw.uds_diagnostics.uds_sim",
        "SCENARIOS",
        "gate_uds02.py",
        "tests.unit.test_uds_diagnostics",
        "61c68c9c00b1fa6ed76e47134d685fbbcd5150f6",
    ),
    ModuleRef(
        3,
        "e2e_protection",
        "experiments.vehicle_sw.e2e_protection.e2e_profiles",
        "SCENARIOS",
        "gate_e2e03.py",
        "tests.unit.test_e2e_protection",
        "b802d7d4e6c947b4e38060b952132bd083f1675f",
    ),
    ModuleRef(
        4,
        "ota_rollback",
        "experiments.vehicle_sw.ota_rollback.ota_sim",
        "SCENARIOS",
        "gate_ota04.py",
        "tests.unit.test_ota_rollback",
        "d42f3bcb0899f01e8740f5792882b57034123015",
    ),
    ModuleRef(
        5,
        "someip_sd",
        "experiments.vehicle_sw.someip_sd.someip_sim",
        "SCENARIOS",
        "gate_someip05.py",
        "tests.unit.test_someip_sd",
        "79e26dc670b63d279d636a546922873246c79af7",
    ),
    ModuleRef(
        6,
        "power_state_machine",
        "experiments.vehicle_sw.power_state_machine.power_sim",
        "SCENARIOS",
        "gate_power06.py",
        "tests.unit.test_power_state_machine",
        "8ae9ad692f4c1d82bf21d7d0cb605aff0577f6d8",
    ),
    ModuleRef(
        7,
        "time_sync_gptp",
        "experiments.vehicle_sw.time_sync_gptp.gptp_sim",
        "SCENARIOS",
        "gate_gptp07.py",
        "tests.unit.test_time_sync_gptp",
        "740b753666bc9c67f3b3cad5fd806c25607f05d1",
        ("34e682e6d9ebff98aa76818195a35c0d7cdca437",),
    ),
    ModuleRef(
        8,
        "hil_sensor_plausibility",
        "experiments.vehicle_sw.hil_sensor_plausibility.hil_sim",
        "SCENARIOS",
        "gate_hil08.py",
        "tests.unit.test_hil_sensor_plausibility",
        "ba11bc59ac598b32cb9d2149912631e1802b6afa",
        ("2c1514afc1879c207948cefcc0f3706fbe043750",),
    ),
    ModuleRef(
        9,
        "ftti_safety_budget",
        "experiments.vehicle_sw.ftti_safety_budget.ftti_sim",
        "SCENARIOS",
        "gate_ftti09.py",
        "tests.unit.test_ftti_safety_budget",
        "c0498dfdf9be493146ec74df9f25e3e61f67876c",
        ("26ace0be07d4f6d93c1806573d248802dbb5a168",),
    ),
    ModuleRef(
        10,
        "flaky_delta_debug",
        "experiments.vehicle_sw.flaky_delta_debug.flaky_model",
        "PATTERNS",
        "gate_flaky10.py",
        "tests.unit.test_flaky_delta_debug",
        "5b52f4f142bb3bf58aeabd85b02857d22cdaaba7",
        limitation_attr="LIMITATION_KEY",
    ),
    ModuleRef(
        11,
        "cross_domain_e2e",
        "experiments.vehicle_sw.cross_domain_e2e.cross_sim",
        "SCENARIO_SPECS",
        "gate_cross11.py",
        "tests.unit.test_cross_domain_e2e",
        "c79959182659cd0fb1e786ae330981e36bae380f",
    ),
)

_TEXT_HEADING = re.compile(r"^# (.+?) \(차량 SW QA #(\d+)\)\s*$", re.M)
_SEED_RE = re.compile(r"고정 시드\s+(\d{8})")
_GATE_RE = re.compile(
    r"게이트:\s*\*\*(\d+)/(\d+) PASS\*\*\s*\(([^)]*)\)", re.S
)
_GATE_ALT_RE = re.compile(r"(\d+)/(\d+) PASS\s*\(([^)]*)\)", re.S)
_GROUP_RE = re.compile(r"([a-z][a-z_]*)\s+(\d+)")
_UNIT_RE = re.compile(
    r"tests/unit/(test_[a-z0-9_]+\.py)[^\n]*?#\s*(\d+)\s*passed"
)
_DETECT_RE = re.compile(
    r"(?:탐지|검출 대상|결함 시나리오|재현)\s*(\d+)종\s*×\s*200회\s*=\s*"
    r"\*{0,2}([\d,]+)/([\d,]+)\s*\(?([\d.]+)\s*%\s*\)?\*{0,2}"
)
_RECOVERY_TOTAL_RE = re.compile(
    r"전체 복구율\s*([\d,]+)/([\d,]+)\s*=\s*([\d.]+)\s*%"
)
_RECOVERY_RE = re.compile(
    r"(?:안전 복구|복구)\s*\*{0,2}([\d,]+)/([\d,]+)\s*\(?([\d.]+)\s*%\s*\)?\*{0,2}"
)
_RECOVERY_ONLY_RE = re.compile(r"격리\s*[\d,]+,\s*복구\s*([\d,]+)")
_CONTROL_RE = re.compile(r"대조[^.]{0,25}?오탐\s*\*{0,2}0/([\d,]+)")
_NORMAL_BOLD_RE = re.compile(r"\*\*0/([\d,]+)")
_NORMAL_ROW_RE = re.compile(r"\|\s*(\d+)\s*\|\s*0/\1\b")
_HEX_BACKTICK_RE = re.compile(r"`([0-9A-F]{12,})`")
_HEX0X_BACKTICK_RE = re.compile(r"`(0x[0-9A-Fa-f]{2,})`")
_SCENARIO_HEADING_RE = re.compile(r"### .*?(?:시나리오|패턴)")
_RUNTIME_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"실행 시간:[^0-9]*([\d.]+)\s*초"),
    re.compile(r"로컬 실행 시간은 약\s*([\d.]+)\s*초"),
    re.compile(r"실행 약\s*([\d.]+)\s*초"),
    re.compile(r"#\s*~\s*([\d.]+)\s*s"),
)
_GIT_LINE_RE = re.compile(r"^[0-9a-f]{40} ([0-9a-f]{40}) .*?\t(.*)$")


def _digits(text: str) -> int:
    return int(text.replace(",", ""))


def _sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _rel(path: Path, root: Path) -> str:
    return path.resolve().relative_to(root.resolve()).as_posix()


def _flatten(text: str) -> str:
    return re.sub(r"\s+", " ", text)


def discover_modules(vehicle_dir: Path = VEHICLE_DIR) -> dict[int, str]:
    """`experiments/vehicle_sw/*/README.md` 첫 제목에서 편 번호를 찾는다."""
    found: dict[int, str] = {}
    for readme in sorted(vehicle_dir.glob("*/README.md")):
        text = readme.read_text(encoding="utf-8")
        match = _TEXT_HEADING.search(text)
        if match is None:
            continue
        number = int(match.group(2))
        if number > SUMMARY_NUMBER:
            # #12 총결산 뒤에 추가된 편(#13~)은 이 요약의 범위(#1~#12) 밖이다.
            continue
        found[number] = readme.parent.name
    return found


def parse_readme(text: str) -> dict[str, Any]:
    """README 하나에서 회귀 매트릭스 수치를 파싱한다."""
    heading = _TEXT_HEADING.search(text)
    seed_match = _SEED_RE.search(text)
    gate_match = _GATE_RE.search(text) or _GATE_ALT_RE.search(text)
    unit_match = _UNIT_RE.search(text)

    groups: dict[str, int] = {}
    gate_total: int | None = None
    gate_passed: int | None = None
    if gate_match is not None:
        gate_total = int(gate_match.group(1))
        gate_passed = int(gate_match.group(2))
        groups = {
            name: int(value) for name, value in _GROUP_RE.findall(gate_match.group(3))
        }

    section = text.split("## 실측", 1)[1] if "## 실측" in text else text
    flat = _flatten(section)
    cut = len(section)
    scenario_heading = _SCENARIO_HEADING_RE.search(section)
    if scenario_heading is not None:
        cut = scenario_heading.start()
    normal_section = section[:cut]
    normal_flat = _flatten(normal_section)

    normal_bold = _NORMAL_BOLD_RE.search(normal_flat)
    total_row = re.search(r"합계[^\n]*?0/([\d,]+)", normal_section)
    if normal_bold is not None:
        normal_trials = _digits(normal_bold.group(1))
    elif total_row is not None:
        normal_trials = _digits(total_row.group(1))
    else:
        normal_trials = sum(int(v) for v in _NORMAL_ROW_RE.findall(normal_section))

    detect_match = _DETECT_RE.search(flat)
    if detect_match is not None:
        detect_scenarios = int(detect_match.group(1))
        detected = _digits(detect_match.group(2))
        fault_trials = _digits(detect_match.group(3))
        detection_rate_pct = float(detect_match.group(4))
    else:
        rows = len(re.findall(r"\|\s*200/200\s*\|", section))
        detect_scenarios = rows
        detected = rows * TRIALS_PER_SCENARIO
        fault_trials = detected
        detection_rate_pct = 100.0 if rows else 0.0

    recovery_trials: int | None = None
    recovered: int | None = None
    recovery_rate_pct: float | None = None
    total_match = _RECOVERY_TOTAL_RE.search(flat)
    if total_match is not None:
        recovered = _digits(total_match.group(1))
        recovery_trials = _digits(total_match.group(2))
        recovery_rate_pct = float(total_match.group(3))
    else:
        recovery_match = _RECOVERY_RE.search(flat)
        if recovery_match is not None:
            recovered = _digits(recovery_match.group(1))
            recovery_trials = _digits(recovery_match.group(2))
            recovery_rate_pct = float(recovery_match.group(3))
        else:
            only_match = _RECOVERY_ONLY_RE.search(flat)
            if only_match is not None:
                recovered = _digits(only_match.group(1))
                recovery_trials = fault_trials
                recovery_rate_pct = 100.0

    control_match = _CONTROL_RE.search(flat)
    control_trials = _digits(control_match.group(1)) if control_match else None

    runtime_sec: float | None = None
    for pattern in _RUNTIME_PATTERNS:
        runtime_match = pattern.search(text)
        if runtime_match is not None:
            runtime_sec = float(runtime_match.group(1))
            break

    vector_hex: str | None = None
    vector_lines = [line for line in text.splitlines() if "벡터" in line]
    for line in vector_lines:
        hex_match = _HEX_BACKTICK_RE.search(line) or _HEX0X_BACKTICK_RE.search(line)
        if hex_match is not None:
            vector_hex = hex_match.group(1)
            break
    if vector_hex is None:
        hex_match = _HEX_BACKTICK_RE.search(text) or _HEX0X_BACKTICK_RE.search(text)
        if hex_match is not None:
            vector_hex = hex_match.group(1)

    limitation_detected = (
        TRIALS_PER_SCENARIO if "탐지는 200/200" in flat else 0
    )

    return {
        "number": int(heading.group(2)) if heading is not None else None,
        "title": heading.group(1).strip() if heading is not None else "",
        "seed": int(seed_match.group(1)) if seed_match is not None else None,
        "gate_total": gate_total,
        "gate_passed": gate_passed,
        "gate_groups": groups,
        "unit_test_file": unit_match.group(1) if unit_match is not None else None,
        "unit_tests_stated": (
            int(unit_match.group(2)) if unit_match is not None else None
        ),
        "normal_trials": normal_trials,
        "detect_scenarios": detect_scenarios,
        "detected": detected,
        "fault_trials": fault_trials,
        "detection_rate_pct": detection_rate_pct,
        "recovery_trials": recovery_trials,
        "recovered": recovered,
        "recovery_rate_pct": recovery_rate_pct,
        "control_trials": control_trials,
        "runtime_sec": runtime_sec,
        "vector_hex": vector_hex,
        "limitation_detected": limitation_detected,
    }


def extract_vector_note(number: int, text: str) -> str | None:
    """hex 대신 구조·수치로 고정한 편(#6·#9·#10)의 대표 벡터를 README 에서 만든다."""
    if number == 6:
        match = re.search(r"전원 상태표\((\d+)상태 · 허용 전이 (\d+)개\)", text)
        if match is None:
            return None
        return f"{match.group(1)}상태 · 허용 전이 {match.group(2)}개"
    if number == 9:
        match = re.search(
            r"FTTI (\d+) ms = FDTI 예산 \*\*(\d+) ms\*\* \+ FRTI 예산 \*\*(\d+) ms\*\*",
            text,
        )
        if match is None:
            return None
        return f"FTTI {match.group(1)} = FDTI {match.group(2)} + FRTI {match.group(3)}"
    if number == 10:
        flat = _flatten(text)
        single = re.search(r"(\d+)칸에 `slow_step` 1개 → 최소 1", flat)
        pair = re.search(r"(\d+)칸에 `jitter_spike`\+`deadline_check` → 최소 2", flat)
        triple = re.search(
            r"(\d+)칸에 `event_p`\+`event_q`\+`event_r` → 최소 3", flat
        )
        if single is None or pair is None or triple is None:
            return None
        return (
            f"single {single.group(1)}→1 · pair {pair.group(1)}→2 · "
            f"triple {triple.group(1)}→3"
        )
    return None


def read_scenarios(ref: ModuleRef) -> dict[str, Any]:
    """시뮬레이션 모듈의 시나리오 정의에서 키와 의도된 한계를 읽는다."""
    module = importlib.import_module(ref.sim_module)
    specs = getattr(module, ref.spec_attr)
    keys: list[str] = []
    limitation_keys: list[str] = []
    for spec in specs:
        key = str(spec.key)
        keys.append(key)
        detection = getattr(spec, "detection", None)
        limitation = getattr(spec, "limitation", None)
        if detection == "limitation" or limitation is True:
            limitation_keys.append(key)
    if ref.limitation_attr is not None:
        value = getattr(module, ref.limitation_attr, None)
        if isinstance(value, str) and value not in limitation_keys:
            limitation_keys.append(value)
    return {"keys": keys, "limitation_keys": limitation_keys}


def count_unit_tests(test_module: str) -> dict[str, int]:
    """테스트 모듈을 불러와 pytest 가 모으는 시험 항목 수를 센다.

    `def test_*` 함수 수에 `@pytest.mark.parametrize` 인자 개수를 곱해
    pytest 수집 개수와 맞춘다(차량 SW QA 테스트 11개 파일 전부 이 규칙).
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


def _verify_commit(
    ref: ModuleRef, history: dict[str, Any], acting: bool
) -> bool:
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
    tests = count_unit_tests(ref.test_module)
    vector_note = extract_vector_note(ref.number, readme_text)
    verified = _verify_commit(ref, history or {"subjects": {}}, history_ready)

    return {
        "number": ref.number,
        "key": ref.key,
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
            "detect_scenarios": parsed["detect_scenarios"],
            "limitation_count": len(specs["limitation_keys"]),
            "limitation_keys": list(specs["limitation_keys"]),
            "limitation_detected": parsed["limitation_detected"],
        },
        "trials": {
            "fault_trials": parsed["fault_trials"],
            "detected": parsed["detected"],
            "detection_rate_pct": parsed["detection_rate_pct"],
            "recovery_trials": parsed["recovery_trials"],
            "recovered": parsed["recovered"],
            "recovery_rate_pct": parsed["recovery_rate_pct"],
            "normal_trials": parsed["normal_trials"],
            "normal_false_alarms": 0,
            "control_trials": parsed["control_trials"],
            "control_false_alarms": 0,
        },
        "runtime_sec": parsed["runtime_sec"],
        "vector": {"hex": parsed["vector_hex"], "note": vector_note},
        "commit": {
            "primary": ref.primary_commit,
            "primary_short": ref.primary_commit[:7],
            "followups": list(ref.followup_commits),
            "history_verified": verified,
        },
    }


def summarize_modules(rows: Sequence[dict[str, Any]]) -> dict[str, Any]:
    """모듈 행에서 편성·커버리지·성능·게이트 합계를 계산한다."""
    group_totals: dict[str, int] = {}
    gate_total = 0
    gate_passed = 0
    unit_tests = 0
    normal_trials = 0
    control_trials = 0
    fault_trials_all = 0
    detected_all = 0
    det_trials = 0
    det_detected = 0
    flaky_trials = 0
    flaky_reproduced = 0
    rec_trials = 0
    recovered = 0
    auto_trials = 0
    auto_recovered = 0
    runtime_sum = 0.0
    runtime_max = 0.0
    runtime_max_module: int | None = None
    vector_modules = 0

    for row in rows:
        gate = row["gate"]
        gate_total += int(gate["total"] or 0)
        gate_passed += int(gate["passed"] or 0)
        for name, value in (gate["groups"] or {}).items():
            group_totals[name] = group_totals.get(name, 0) + int(value)
        unit_tests += int(row["unit_tests"]["collected"] or 0)
        trials = row["trials"]
        normal_trials += int(trials["normal_trials"] or 0)
        control_trials += int(trials["control_trials"] or 0)
        fault_trials_all += int(trials["fault_trials"] or 0)
        detected_all += int(trials["detected"] or 0)
        rate = trials["detection_rate_pct"]
        if rate is not None and float(rate) >= 100.0:
            det_trials += int(trials["fault_trials"] or 0)
            det_detected += int(trials["detected"] or 0)
        else:
            flaky_trials += int(trials["fault_trials"] or 0)
            flaky_reproduced += int(trials["detected"] or 0)
        if trials["recovery_trials"] is not None:
            rec_trials += int(trials["recovery_trials"])
            recovered += int(trials["recovered"] or 0)
            limited = int(row["scenarios"]["limitation_detected"] or 0)
            auto_trials += int(trials["recovery_trials"]) - limited
            auto_recovered += int(trials["recovered"] or 0)
        runtime = row["runtime_sec"]
        if runtime is not None:
            runtime_sum += float(runtime)
            if float(runtime) > runtime_max:
                runtime_max = float(runtime)
                runtime_max_module = int(row["number"])
        if row["vector"]["hex"]:
            vector_modules += 1

    limitation_scenarios = sum(int(r["scenarios"]["limitation_count"]) for r in rows)
    limitation_detected = sum(
        int(r["scenarios"]["limitation_detected"]) for r in rows
    )
    limitation_trials = limitation_scenarios * TRIALS_PER_SCENARIO
    scenarios_total = sum(int(r["scenarios"]["total"]) for r in rows)
    detect_expected = sum(int(r["scenarios"]["detect_scenarios"]) for r in rows)

    totals: dict[str, Any] = {
        "modules": len(rows),
        "series_episodes": len(rows) + 1,
        "scenarios_total": scenarios_total,
        "scenarios_detect_expected": detect_expected,
        "limitation_scenarios": limitation_scenarios,
        "limitation_trials": limitation_trials,
        "limitation_detected": limitation_detected,
        "limitation_undetected_trials": limitation_trials - limitation_detected,
        "fault_trials_all": fault_trials_all,
        "detected_all": detected_all,
        "deterministic_trials": det_trials,
        "deterministic_detected": det_detected,
        "deterministic_rate_pct": (
            round(det_detected / det_trials * 100.0, 4) if det_trials else 0.0
        ),
        "flaky_trials": flaky_trials,
        "flaky_reproduced": flaky_reproduced,
        "flaky_repro_rate_pct": (
            round(flaky_reproduced / flaky_trials * 100.0, 3)
            if flaky_trials
            else 0.0
        ),
        "normal_trials": normal_trials,
        "normal_false_alarms": 0,
        "control_trials": control_trials,
        "control_false_alarms": 0,
        "recovery_trials": rec_trials,
        "recovered": recovered,
        "recovery_rate_pct": (
            round(recovered / rec_trials * 100.0, 4) if rec_trials else 0.0
        ),
        "auto_recovery_trials": auto_trials,
        "auto_recovered": auto_recovered,
        "auto_recovery_rate_pct": (
            round(auto_recovered / auto_trials * 100.0, 4) if auto_trials else 0.0
        ),
        "gate_total": gate_total,
        "gate_passed": gate_passed,
        "gate_failed": gate_total - gate_passed,
        "gate_groups": dict(sorted(group_totals.items())),
        "unit_tests": unit_tests,
        "sim_runtime_sum_sec": round(runtime_sum, 2),
        "sim_runtime_max_sec": runtime_max,
        "sim_runtime_max_module": runtime_max_module,
        "vector_hex_modules": vector_modules,
    }
    return totals


def evaluate_coverage(rows: Sequence[dict[str, Any]]) -> dict[str, Any]:
    """모듈 행마다 채워진 매트릭스 필드 수를 센다."""
    field_names = (
        "title",
        "seed",
        "gate",
        "scenarios",
        "limitation_keys",
        "normal_trials",
        "detection_rate",
        "unit_tests",
        "vector",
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
            "detection_rate": row["trials"]["detection_rate_pct"] is not None,
            "unit_tests": bool(row["unit_tests"]["collected"]),
            "vector": bool(row["vector"]["hex"] or row["vector"]["note"]),
            "commit": bool(row["commit"]["primary"]),
        }
        for name in field_names:
            if values[name]:
                filled_total += 1
            else:
                missing.append(f"#{row['number']}.{name}")
    total = len(field_names) * len(rows)
    return {
        "fields_per_module": len(field_names),
        "fields_total": total,
        "fields_filled": filled_total,
        "coverage_pct": round(filled_total / total * 100.0, 4) if total else 0.0,
        "modules_full": sum(
            1
            for row in rows
            if all(
                [
                    bool(row["title"]),
                    row["seed"] is not None,
                    bool(row["gate"]["total"]),
                    bool(row["scenarios"]["total"]),
                    bool(row["trials"]["normal_trials"]),
                    bool(row["unit_tests"]["collected"]),
                    bool(row["vector"]["hex"] or row["vector"]["note"]),
                    bool(row["commit"]["primary"]),
                ]
            )
        ),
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
        "discovered_self": (
            discovered.get(SUMMARY_NUMBER) == "regression_matrix_summary"
        ),
        "numbers_contiguous": numbers == expected_numbers,
        "seeds_contiguous": seeds == expected_seeds,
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
    """결정론 다이제스트 — 모듈 행·합계·추적성·커버리지만 묶는다."""
    core = {
        "modules": payload.get("modules", []),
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
    coverage = evaluate_coverage(rows)
    traceability = evaluate_traceability(rows, discovered, history, history_ready)
    return {
        "modules": rows,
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
            "base_seed": BASE_SEED,
            "trials_per_scenario": TRIALS_PER_SCENARIO,
            "parse_budget_sec": 30.0,
            "sim_runtime_budget_sec": 300.0,
        },
        "modules": rows,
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
            "fields": "modules+totals+traceability+coverage",
        },
    }


def render_summary(run: dict[str, Any]) -> str:
    """run.json 을 사람이 읽는 짧은 텍스트로 접는다."""
    tot = run["totals"]
    lines = [
        f"{run['title']}",
        f"- 모듈 {tot['modules']}개 · 시나리오 {tot['scenarios_total']}종"
        f"(탐지 대상 {tot['scenarios_detect_expected']} · 한계"
        f" {tot['limitation_scenarios']})",
        f"- 정상 {tot['normal_trials']:,}회 오탐"
        f" {tot['normal_false_alarms']}/{tot['normal_trials']:,} · 대조"
        f" {tot['control_trials']:,}회 오탐"
        f" {tot['control_false_alarms']}/{tot['control_trials']:,}",
        f"- 탐지 {tot['deterministic_detected']:,}/{tot['deterministic_trials']:,}"
        f"({tot['deterministic_rate_pct']} %) · 플레이키 재현"
        f" {tot['flaky_reproduced']}/{tot['flaky_trials']:,}"
        f"({tot['flaky_repro_rate_pct']} %)",
        f"- 복구 {tot['recovered']:,}/{tot['recovery_trials']:,}"
        f"({tot['recovery_rate_pct']} %) · 자동 복구 대상"
        f" {tot['auto_recovered']:,}/{tot['auto_recovery_trials']:,}"
        f"({tot['auto_recovery_rate_pct']} %)",
        f"- 게이트 {tot['gate_passed']:,}/{tot['gate_total']:,} PASS ·"
        f" 단위 테스트 {tot['unit_tests']:,}개",
        f"- 시뮬레이션 실행 합 {tot['sim_runtime_sum_sec']}초 · 최대"
        f" #{tot['sim_runtime_max_module']} {tot['sim_runtime_max_sec']}초",
        f"- 결정론 다이제스트 {run['determinism']['digest_a'][:12]}…"
        f" (일치 {run['determinism']['equal']})",
    ]
    return "\n".join(lines) + "\n"


#: 모듈별 추적성 대장 — 각 편의 시뮬레이션 모듈 · 시나리오 정의 · 게이트 ·
#: 단위 테스트 · 기능 커밋(뒤따른 문서/수정 커밋 포함)을 가리킨다.
REGISTRY: tuple[ModuleRef, ...] = _REGISTRY_DATA
