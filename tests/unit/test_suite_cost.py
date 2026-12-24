"""로봇 QA #12 도구의 순수 로직 — 비용 순위, 최소 킬 세트, 방어 목록.

`experiments/suite_cost.py` 와 `experiments/defense_gate.py` 는 실제 pytest 를 띄우는
부분과 계산만 하는 부분이 섞여 있다. 여기서는 계산 쪽만 가짜 매트릭스로 고정한다 —
비용 순위가 뒤집히거나 최소 킬 세트가 커지면 이 파일이 먼저 빨개진다.
"""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def _load(name: str):
    spec = importlib.util.spec_from_file_location(
        name, ROOT / "experiments" / f"{name}.py"
    )
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


suite_cost = _load("suite_cost")
defense_gate = _load("defense_gate")

# M1 은 A·B 가, M2 는 B 가, M3 는 C 가 죽인다 → 최소 세트는 {B, C}
MATRIX = {
    "M1": {
        "name": "공유 킬",
        "killed": True,
        "killers": ["tests/test_a.py::test_a", "tests/test_a.py::test_b"],
    },
    "M2": {"name": "유일 킬", "killed": True, "killers": ["tests/test_a.py::test_b"]},
    "M3": {"name": "유일 킬", "killed": True, "killers": ["tests/test_c.py::test_c"]},
}
TIMES = {
    "tests/test_a.py::test_a": 0.002,
    "tests/test_a.py::test_b": 0.001,
    "tests/test_c.py::test_c": 0.004,
}


def test_cost_per_kill_puts_the_cheapest_defense_first():
    stats = suite_cost.analyse(MATRIX, TIMES)
    order = [r["test"].split("::")[-1] for r in stats["rows"]]
    # µs/킬: B 500 < A 2000 < C 4000 — 싼 방어가 뒤로 가면 정렬이 뒤집힌 것
    assert order == ["test_c", "test_a", "test_b"]
    assert stats["rows"][-1]["us_per_kill"] == 500.0


def test_min_set_is_the_smallest_cover_not_every_killer():
    stats = suite_cost.analyse(MATRIX, TIMES)
    assert [t.split("::")[-1] for t in stats["min_set"]] == ["test_b", "test_c"]
    assert stats["killed"] == 3
    assert stats["cells"] == 4  # A·B·B·C = 4칸


def test_zero_yield_and_redundant_are_different_things():
    matrix = {**MATRIX, "M4": {"name": "생존", "killed": False, "killers": []}}
    times = {**TIMES, "tests/test_a.py::test_nothing": 0.003}
    stats = suite_cost.analyse(matrix, times)
    assert [t.split("::")[-1] for t in stats["zero_yield"]] == ["test_nothing"]
    assert [t.split("::")[-1] for t in stats["redundant"]] == ["test_a"]
    assert stats["killed"] == 3 and stats["mutants"] == 4


def test_drop_in_file_removes_only_the_named_test(tmp_path):
    path = tmp_path / "test_x.py"
    path.write_text(
        "import pytest\n\n\n"
        "def test_one():\n    assert True\n\n\n"
        "def helper():\n    return 1\n\n\n"
        "def test_two():\n    assert helper() == 1\n"
    )
    gone = suite_cost.drop_in_file(path, ["test_one", "helper"])
    assert gone == ["test_one", "helper"]
    src = path.read_text()
    assert "test_one" not in src and "test_two" in src


def test_emit_keeps_only_defenses_the_min_set_alone_holds(tmp_path):
    plan = {
        "min_set": ["tests/test_a.py::test_b", "tests/test_c.py::test_c"],
        "plan": {
            "matrix": MATRIX,
            "target": "safety/supervisor.py",
            "tests": "tests",
            "exclude": "",
        },
    }
    plan_path = tmp_path / "plan.json"
    plan_path.write_text(json.dumps(plan))
    out = tmp_path / "defense.json"
    defense = defense_gate.emit(
        plan_path, out, {"line_floor": 100.0, "time_budget_ms": 600.0}
    )
    assert defense["defense"] == {
        "tests/test_a.py::test_b": ["M1", "M2"],
        "tests/test_c.py::test_c": ["M3"],
    }
    # A 는 최소 세트 밖이므로 M1 의 방어로 세지 않는다 — 세면 B 를 지워도 초록이 된다
    assert "tests/test_a.py::test_a" not in defense["defense"]
    assert json.loads(out.read_text())["time_budget_ms"] == 600.0
