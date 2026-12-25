"""차량 SW QA #12 — #1~#11 통합 회귀 매트릭스·총결산 단위 테스트.

README 파싱 · 시나리오 정의 읽기 · 테스트 수집 수 계산 · git 로그 읽기 ·
합계·커버리지·추적성·다이제스트 계산 · 게이트(333검사) · CLI 를 확인한다.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from experiments.vehicle_sw.regression_matrix_summary import gate_summary12 as G
from experiments.vehicle_sw.regression_matrix_summary import matrix as M
from experiments.vehicle_sw.regression_matrix_summary import run_matrix as R

ROOT = M.ROOT

SAMPLE_README = """# 가상 예시 실험 (차량 SW QA #7)

## 실측 (2026-01-01 · Linux x86_64 · 고정 시드 20261231 · 실행 약 3.5초)

### 정상 흐름 2갈래 × 200회

| 갈래 | 시행 | 오탐 |
|---|---:|---:|
| normal_a | 200 | 0/200 |
| normal_b | 200 | 0/200 |
| 합계 | 400 | **0/400 (0.0 %)** |

### 결함 시나리오 12종 × 200회 + 의도된 한계 1종 × 200회

- 탐지 12종 × 200회 = **2,400/2,400 (100.0 %)** · 복구 **2,400/2,400 (100.0 %)** ·
  같은 시드 정상 대조 오탐 **0/2,600**.
- 의도된 한계 1종: `example_unseen` — 탐지 0/200.
- 게이트: **240/240 PASS** (codec 60 · protocol 20 · normal 20 · scenario 100 ·
  contract 36 · replay 4).
- 고정 벡터: `0123456789ABCDEF`.

```bash
python3 -m pytest tests/unit/test_example.py -q   # 42 passed
```
"""


@pytest.fixture(scope="module")
def run() -> dict[str, Any]:
    """전체 매트릭스 1회 빌드(두 번 빌드 포함)."""
    return M.run_experiment()


@pytest.fixture(scope="module")
def checks(run: dict[str, Any]) -> list[dict[str, Any]]:
    return G.evaluate(run)


def _rows(run: dict[str, Any]) -> dict[int, dict[str, Any]]:
    return {int(row["number"]): row for row in run["modules"]}


# ── 상수 · 대장 ─────────────────────────────────────────────────────────────
def test_constants() -> None:
    assert M.SCHEMA_VERSION == 1
    assert M.SUMMARY_NUMBER == 12
    assert (M.FIRST_MODULE, M.LAST_MODULE) == (1, 11)
    assert M.MODULE_COUNT == 11
    assert M.BASE_SEED == 20261225
    assert M.TRIALS_PER_SCENARIO == 200
    assert M.EXPERIMENT == "vehicle_sw/regression_matrix_summary"
    assert M.TITLE.startswith("차량 SW QA #12")


def test_registry_numbers_and_keys() -> None:
    assert [ref.number for ref in M.REGISTRY] == list(range(1, 12))
    keys = [ref.key for ref in M.REGISTRY]
    assert len(set(keys)) == 11
    assert keys[0] == "can_fault_injection"
    assert keys[-1] == "cross_domain_e2e"
    assert len({ref.primary_commit for ref in M.REGISTRY}) == 11
    assert all(len(ref.primary_commit) == 40 for ref in M.REGISTRY)


def test_registry_followups_and_limitation_attr() -> None:
    by_num = {ref.number: ref for ref in M.REGISTRY}
    assert by_num[7].followup_commits == ("34e682e6d9ebff98aa76818195a35c0d7cdca437",)
    assert by_num[8].followup_commits == ("2c1514afc1879c207948cefcc0f3706fbe043750",)
    assert by_num[9].followup_commits == ("26ace0be07d4f6d93c1806573d248802dbb5a168",)
    assert by_num[10].limitation_attr == "LIMITATION_KEY"
    assert by_num[10].spec_attr == "PATTERNS"
    assert by_num[11].spec_attr == "SCENARIO_SPECS"


# ── README 파싱 ─────────────────────────────────────────────────────────────
def test_parse_readme_identity() -> None:
    parsed = M.parse_readme(SAMPLE_README)
    assert parsed["number"] == 7
    assert parsed["title"] == "가상 예시 실험"
    assert parsed["seed"] == 20261231


def test_parse_readme_gate_groups() -> None:
    parsed = M.parse_readme(SAMPLE_README)
    assert parsed["gate_total"] == 240
    assert parsed["gate_passed"] == 240
    assert parsed["gate_groups"] == {
        "codec": 60, "protocol": 20, "normal": 20, "scenario": 100,
        "contract": 36, "replay": 4,
    }


def test_parse_readme_unit_tests_and_runtime() -> None:
    parsed = M.parse_readme(SAMPLE_README)
    assert parsed["unit_test_file"] == "test_example.py"
    assert parsed["unit_tests_stated"] == 42
    assert parsed["runtime_sec"] == 3.5


def test_parse_readme_normal_bold_wins() -> None:
    parsed = M.parse_readme(SAMPLE_README)
    assert parsed["normal_trials"] == 400


def test_parse_readme_normal_row_fallback() -> None:
    text = SAMPLE_README.replace("**0/400 (0.0 %)**", "0/400 (0.0 %)")
    parsed = M.parse_readme(text)
    assert parsed["normal_trials"] == 400


def test_parse_readme_detection_and_control() -> None:
    parsed = M.parse_readme(SAMPLE_README)
    assert parsed["detect_scenarios"] == 12
    assert parsed["detected"] == 2400
    assert parsed["fault_trials"] == 2400
    assert parsed["detection_rate_pct"] == 100.0
    assert parsed["control_trials"] == 2600


def test_parse_readme_recovery() -> None:
    parsed = M.parse_readme(SAMPLE_README)
    assert parsed["recovery_trials"] == 2400
    assert parsed["recovered"] == 2400
    assert parsed["recovery_rate_pct"] == 100.0


def test_parse_readme_recovery_total_form() -> None:
    text = SAMPLE_README.replace(
        "복구 **2,400/2,400 (100.0 %)**",
        "전체 복구율 2,200/2,400 = 91.6667 %",
    )
    parsed = M.parse_readme(text)
    assert parsed["recovered"] == 2200
    assert parsed["recovery_trials"] == 2400
    assert parsed["recovery_rate_pct"] == 91.6667


def test_parse_readme_recovery_only_form() -> None:
    text = SAMPLE_README.replace(
        "복구 **2,400/2,400 (100.0 %)**", "격리 2,400, 복구 2,300"
    )
    parsed = M.parse_readme(text)
    assert parsed["recovered"] == 2300
    assert parsed["recovery_trials"] == 2400
    assert parsed["recovery_rate_pct"] == 100.0


def test_parse_readme_no_recovery() -> None:
    text = SAMPLE_README.replace(" · 복구 **2,400/2,400 (100.0 %)**", "")
    parsed = M.parse_readme(text)
    assert parsed["recovery_trials"] is None
    assert parsed["recovered"] is None
    assert parsed["recovery_rate_pct"] is None


def test_parse_readme_flaky_no_bold_detect() -> None:
    text = SAMPLE_README.replace(
        "탐지 12종 × 200회 = **2,400/2,400 (100.0 %)**",
        "재현 12종 × 200회 = 261/2,400 (10.875 %)",
    )
    parsed = M.parse_readme(text)
    assert parsed["detected"] == 261
    assert parsed["fault_trials"] == 2400
    assert parsed["detection_rate_pct"] == 10.875


def test_parse_readme_vector_hex() -> None:
    parsed = M.parse_readme(SAMPLE_README)
    assert parsed["vector_hex"] == "0123456789ABCDEF"


def test_parse_readme_limitation_detected() -> None:
    parsed = M.parse_readme(SAMPLE_README)
    assert parsed["limitation_detected"] == 0
    text = SAMPLE_README.replace("탐지 0/200", "탐지는 200/200")
    assert M.parse_readme(text)["limitation_detected"] == 200


def test_parse_readme_table_only_detection_fallback() -> None:
    rows = "\n".join(f"| scenario_{i} | 200/200 | 0/200 |" for i in range(5))
    text = (
        "# 예시 (차량 SW QA #1)\n\n## 실측 (고정 시드 20261225)\n\n"
        "| 시나리오 | 탐지 | 대조 |\n|---|---|---|\n" + rows + "\n"
    )
    parsed = M.parse_readme(text)
    assert parsed["detect_scenarios"] == 5
    assert parsed["detected"] == 1000
    assert parsed["fault_trials"] == 1000


def test_parse_readme_runtime_variants() -> None:
    base = "## 실측\n"
    a = base + "실행 시간: 시뮬레이션 약 27.5초.\n"
    b = base + "로컬 실행 시간은 약 0.26초(시뮬레이션)이다.\n"
    c = base + "```bash\n# ~13 s\n```\n"
    assert M.parse_readme(a)["runtime_sec"] == 27.5
    assert M.parse_readme(b)["runtime_sec"] == 0.26
    assert M.parse_readme(c)["runtime_sec"] == 13.0


# ── 발견 · 시나리오 · 테스트 · git ──────────────────────────────────────────
def test_discover_modules_real_repo() -> None:
    found = M.discover_modules()
    assert sorted(found) == list(range(1, 13))
    assert found[12] == "regression_matrix_summary"
    assert found[1] == "can_fault_injection"


def test_discover_modules_temp(tmp_path: Path) -> None:
    (tmp_path / "a").mkdir()
    (tmp_path / "a" / "README.md").write_text(
        "# 제목 (차량 SW QA #1)\n", encoding="utf-8"
    )
    (tmp_path / "b").mkdir()
    (tmp_path / "b" / "README.md").write_text("# 번호 없음\n", encoding="utf-8")
    assert M.discover_modules(tmp_path) == {1: "a"}


@pytest.mark.parametrize(
    ("number", "total", "limitations"),
    [
        (1, 7, 0), (2, 17, 0), (3, 14, 2), (4, 12, 1), (5, 15, 1),
        (6, 13, 1), (7, 13, 1), (8, 15, 1), (9, 13, 1), (10, 13, 1),
        (11, 13, 1),
    ],
)
def test_read_scenarios_counts(number: int, total: int, limitations: int) -> None:
    ref = M.REGISTRY[number - 1]
    specs = M.read_scenarios(ref)
    assert len(specs["keys"]) == total
    assert len(specs["limitation_keys"]) == limitations


def test_read_scenarios_limitation_keys() -> None:
    ref3 = M.REGISTRY[2]
    assert M.read_scenarios(ref3)["limitation_keys"] == [
        "dataid_low_nibble_collision", "crc_check_skipped",
    ]
    ref4 = M.REGISTRY[3]
    assert M.read_scenarios(ref4)["limitation_keys"] == [
        "double_fault_both_slots_unbootable",
    ]
    ref10 = M.REGISTRY[9]
    assert M.read_scenarios(ref10)["limitation_keys"] == [
        "background_bitflip_rare_unseen",
    ]


@pytest.mark.parametrize(
    ("number", "expected"),
    [
        (1, 29), (2, 75), (3, 69), (4, 93), (5, 147), (6, 116),
        (7, 124), (8, 140), (9, 120), (10, 193), (11, 227),
    ],
)
def test_count_unit_tests_matches_pytest(number: int, expected: int) -> None:
    ref = M.REGISTRY[number - 1]
    counts = M.count_unit_tests(ref.test_module)
    assert counts["collected"] == expected
    assert 0 < counts["functions"] <= expected


def test_count_unit_tests_parametrized_expansion() -> None:
    ref = M.REGISTRY[10]
    counts = M.count_unit_tests(ref.test_module)
    assert counts["parametrized_functions"] > 0
    assert counts["collected"] > counts["functions"]


def test_read_git_history_missing(tmp_path: Path) -> None:
    history = M.read_git_history(tmp_path / "nope")
    assert history["available"] is False
    assert history["entries"] == 0
    assert history["subjects"] == {}


def test_read_git_history_temp(tmp_path: Path) -> None:
    line = (
        "0" * 40 + " " + "a" * 40 + " " + "n <n@e> 1 +0900\t"
        "commit: experiments: virtual thing for vehicle SW QA #3\n"
    )
    path = tmp_path / "HEAD"
    path.write_text(line + "garbage\n", encoding="utf-8")
    history = M.read_git_history(path)
    assert history["available"] is True
    assert history["entries"] == 1
    assert history["subjects"]["a" * 40].endswith("vehicle SW QA #3")


def test_extract_vector_note() -> None:
    text6 = (ROOT / "experiments/vehicle_sw/power_state_machine/README.md").read_text(
        encoding="utf-8"
    )
    assert M.extract_vector_note(6, text6) == "7상태 · 허용 전이 14개"
    text9 = (ROOT / "experiments/vehicle_sw/ftti_safety_budget/README.md").read_text(
        encoding="utf-8"
    )
    assert M.extract_vector_note(9, text9) == "FTTI 100 = FDTI 60 + FRTI 40"
    text10 = (ROOT / "experiments/vehicle_sw/flaky_delta_debug/README.md").read_text(
        encoding="utf-8"
    )
    assert M.extract_vector_note(10, text10) == "single 40→1 · pair 40→2 · triple 46→3"
    assert M.extract_vector_note(1, "no vector") is None


# ── 실행 결과 ───────────────────────────────────────────────────────────────
def test_run_header(run: dict[str, Any]) -> None:
    assert run["schema_version"] == 1
    assert run["experiment"] == M.EXPERIMENT
    assert run["title"] == M.TITLE
    assert run["generated_at"]
    assert run["environment"]["stdlib_only"] is True
    assert run["environment"]["python"].startswith("3.")


def test_run_config(run: dict[str, Any]) -> None:
    cfg = run["config"]
    assert cfg["summary_number"] == 12
    assert cfg["module_count"] == 11
    assert cfg["base_seed"] == 20261225
    assert cfg["trials_per_scenario"] == 200
    assert cfg["parse_budget_sec"] == 30.0
    assert cfg["sim_runtime_budget_sec"] == 300.0


def test_run_modules_count_and_order(run: dict[str, Any]) -> None:
    assert [row["number"] for row in run["modules"]] == list(range(1, 12))
    assert [row["key"] for row in run["modules"]] == [ref.key for ref in M.REGISTRY]


def test_run_discovery_fields(run: dict[str, Any]) -> None:
    tr = run["traceability"]
    assert tr["discovered_numbers"] == list(range(1, 13))
    assert tr["discovered_modules"] == list(range(1, 12))
    assert tr["discovered_self"] is True
    assert tr["numbers_contiguous"] is True
    assert tr["seeds_contiguous"] is True
    assert tr["chain_complete"] == 11
    assert tr["files_tracked"] == 44
    assert tr["unique_primary_commits"] is True
    assert tr["git_history_mode"] in {"git-log", "ledger (shallow history)"}


def test_run_coverage_full(run: dict[str, Any]) -> None:
    cov = run["coverage"]
    assert cov["fields_per_module"] == 10
    assert cov["fields_total"] == 110
    assert cov["fields_filled"] == 110
    assert cov["coverage_pct"] == 100.0
    assert cov["missing"] == []
    assert cov["modules_full"] == 11


def test_run_totals(run: dict[str, Any]) -> None:
    tot = run["totals"]
    assert tot["modules"] == 11
    assert tot["series_episodes"] == 12
    assert tot["scenarios_total"] == 145
    assert tot["scenarios_detect_expected"] == 136
    assert tot["limitation_scenarios"] == 10
    assert tot["limitation_trials"] == 2000
    assert tot["limitation_detected"] == 200
    assert tot["limitation_undetected_trials"] == 1800
    assert tot["fault_trials_all"] == 27200
    assert tot["detected_all"] == 25061
    assert tot["deterministic_trials"] == 24800
    assert tot["deterministic_detected"] == 24800
    assert tot["deterministic_rate_pct"] == 100.0
    assert tot["flaky_trials"] == 2400
    assert tot["flaky_reproduced"] == 261
    assert tot["flaky_repro_rate_pct"] == 10.875


def test_run_totals_safety_aggregates(run: dict[str, Any]) -> None:
    tot = run["totals"]
    assert tot["normal_trials"] == 6000
    assert tot["normal_false_alarms"] == 0
    assert tot["control_trials"] == 27600
    assert tot["control_false_alarms"] == 0
    assert tot["recovery_trials"] == 17600
    assert tot["recovered"] == 17400
    assert tot["recovery_rate_pct"] == 98.8636
    assert tot["auto_recovery_trials"] == 17400
    assert tot["auto_recovered"] == 17400
    assert tot["auto_recovery_rate_pct"] == 100.0


def test_run_totals_gates_and_runtime(run: dict[str, Any]) -> None:
    tot = run["totals"]
    assert tot["gate_total"] == 3381
    assert tot["gate_passed"] == 3381
    assert tot["gate_failed"] == 0
    assert tot["unit_tests"] == 1333
    assert tot["sim_runtime_sum_sec"] == 170.66
    assert tot["sim_runtime_max_sec"] == 63.0
    assert tot["sim_runtime_max_module"] == 8
    assert tot["vector_hex_modules"] == 8
    assert sum(tot["gate_groups"].values()) == 3381


def test_run_gate_groups(run: dict[str, Any]) -> None:
    assert run["totals"]["gate_groups"] == {
        "adapter": 2, "codec": 250, "contract": 462, "control": 17, "ddmin": 35,
        "isotp": 9, "model": 368, "monitor": 118, "normal": 294,
        "protocol": 162, "replay": 34, "scenario": 1630,
    }


def test_run_performance(run: dict[str, Any]) -> None:
    perf = run["performance"]
    assert perf["parse_elapsed_sec"] > 0
    assert perf["parse_elapsed_sec"] <= 30.0
    assert perf["files_parsed"] == 44
    assert perf["bytes_parsed"] > 1_000_000
    assert perf["sim_runtime_sum_sec"] == 170.66
    assert perf["sim_runtime_max_sec"] == 63.0
    assert perf["sim_runtime_max_module"] == 8


def test_run_determinism(run: dict[str, Any]) -> None:
    det = run["determinism"]
    assert det["builds"] == 2
    assert det["equal"] is True
    assert det["digest_a"] == det["digest_b"]
    assert len(det["digest_a"]) == 64
    assert det["fields"] == "modules+totals+traceability+coverage"


@pytest.mark.parametrize(
    ("number", "seed", "gate_total", "unit_tests", "scenarios"),
    [
        (1, 20261225, 38, 29, 7), (2, 20261226, 90, 75, 17),
        (3, 20261227, 115, 69, 14), (4, 20261228, 106, 93, 12),
        (5, 20261229, 176, 147, 15), (6, 20261230, 220, 116, 13),
        (7, 20261231, 242, 124, 13), (8, 20261232, 502, 140, 15),
        (9, 20261233, 625, 120, 13), (10, 20261234, 731, 193, 13),
        (11, 20261235, 536, 227, 13),
    ],
)
def test_run_module_rows(
    run: dict[str, Any], number: int, seed: int, gate_total: int,
    unit_tests: int, scenarios: int,
) -> None:
    row = _rows(run)[number]
    assert row["seed"] == seed
    assert row["gate"]["total"] == gate_total
    assert row["gate"]["passed"] == gate_total
    assert row["unit_tests"]["collected"] == unit_tests
    assert row["unit_tests"]["stated_in_readme"] == unit_tests
    assert row["scenarios"]["total"] == scenarios


@pytest.mark.parametrize(
    ("number", "detected", "recovery"),
    [
        (1, 1400, (None, None)),
        (2, 3400, (None, None)),
        (3, 2400, (None, None)),
        (4, 2400, (2400, 2200)),
        (5, 2800, (2800, 2800)),
        (6, 2400, (2400, 2400)),
        (7, 2400, (2400, 2400)),
        (8, 2800, (2800, 2800)),
        (9, 2400, (2400, 2400)),
        (10, 261, (None, None)),
        (11, 2400, (2400, 2400)),
    ],
)
def test_run_module_trials(
    run: dict[str, Any], number: int, detected: int,
    recovery: tuple[int | None, int | None],
) -> None:
    trials = _rows(run)[number]["trials"]
    assert trials["detected"] == detected
    assert (trials["recovery_trials"], trials["recovered"]) == recovery
    assert trials["normal_false_alarms"] == 0
    assert trials["control_false_alarms"] == 0


def test_run_module_files_exist(run: dict[str, Any]) -> None:
    for row in run["modules"]:
        for name in ("readme", "gate", "sim", "test"):
            assert (ROOT / row["files"][name]).is_file()
        assert row["files"]["readme"].endswith("/README.md")
        assert row["files"]["test"].startswith("tests/unit/test_")
        assert all(len(v) == 64 for v in row["files"]["sha256"].values())


def test_run_module_vectors(run: dict[str, Any]) -> None:
    rows = _rows(run)
    assert rows[1]["vector"] == {"hex": "0x4B", "note": None}
    assert rows[6]["vector"] == {"hex": None, "note": "7상태 · 허용 전이 14개"}
    assert rows[9]["vector"]["note"] == "FTTI 100 = FDTI 60 + FRTI 40"
    assert rows[10]["vector"]["note"].startswith("single 40→1")
    assert rows[11]["vector"]["hex"] == "5902FFC100012F"


def test_run_commits(run: dict[str, Any]) -> None:
    for row in run["modules"]:
        commit = row["commit"]
        assert len(commit["primary"]) == 40
        assert commit["primary_short"] == commit["primary"][:7]
        assert isinstance(commit["followups"], list)
    mode = run["traceability"]["git_history_mode"]
    verified = run["traceability"]["git_history_verified"]
    assert verified == (11 if mode == "git-log" else 0)


# ── 계산 헬퍼 ───────────────────────────────────────────────────────────────
def test_digest_of_stable_and_sensitive() -> None:
    payload = {
        "modules": [{"a": 1}], "totals": {"x": 2}, "traceability": {},
        "coverage": {},
    }
    digest_a = M.digest_of(payload)
    payload_b = dict(payload, performance={"parse_elapsed_sec": 9.9})
    assert M.digest_of(payload_b) == digest_a
    payload_c = dict(payload, totals={"x": 3})
    assert M.digest_of(payload_c) != digest_a


def test_digest_of_ignores_key_order() -> None:
    a = M.digest_of({"modules": [{"x": 1, "y": 2}], "totals": {}, "traceability": {},
                     "coverage": {}})
    b = M.digest_of({"modules": [{"y": 2, "x": 1}], "totals": {}, "traceability": {},
                     "coverage": {}})
    assert a == b


def test_summarize_modules_recomputes(run: dict[str, Any]) -> None:
    assert M.summarize_modules(run["modules"]) == run["totals"]


def test_evaluate_coverage_recomputes(run: dict[str, Any]) -> None:
    assert M.evaluate_coverage(run["modules"]) == run["coverage"]


def test_summarize_empty() -> None:
    totals = M.summarize_modules([])
    assert totals["modules"] == 0
    assert totals["scenarios_total"] == 0
    assert totals["deterministic_rate_pct"] == 0.0
    assert totals["sim_runtime_max_module"] is None


def test_render_summary(run: dict[str, Any]) -> None:
    text = M.render_summary(run)
    assert "모듈 11개" in text
    assert "게이트 3,381/3,381 PASS" in text
    assert "단위 테스트 1,333개" in text
    assert "일치 True" in text


# ── 게이트 ──────────────────────────────────────────────────────────────────
def test_gate_all_pass(checks: list[dict[str, Any]]) -> None:
    assert len(checks) == 333
    assert [c["id"] for c in checks if not c["ok"]] == []


def test_gate_ids_unique(checks: list[dict[str, Any]]) -> None:
    ids = [c["id"] for c in checks]
    assert len(ids) == len(set(ids))


def test_gate_groups(checks: list[dict[str, Any]]) -> None:
    groups = G._group_summary(checks)
    assert groups == {
        "contract": {"total": 10, "passed": 10},
        "traceability": {"total": 108, "passed": 108},
        "coverage": {"total": 136, "passed": 136},
        "performance": {"total": 19, "passed": 19},
        "determinism": {"total": 8, "passed": 8},
        "aggregate": {"total": 47, "passed": 47},
        "replay": {"total": 5, "passed": 5},
    }


def test_gate_contract_constants() -> None:
    assert sum(c["gate_total"] for c in G.MODULE_CONTRACT.values()) == 3381
    assert sum(c["unit_tests"] for c in G.MODULE_CONTRACT.values()) == 1333
    assert sum(c["scenarios"] for c in G.MODULE_CONTRACT.values()) == 145
    assert sum(c["limitations"] for c in G.MODULE_CONTRACT.values()) == 10
    assert sum(G.GROUP_CONTRACT.values()) == 3381
    assert G.TOTALS_CONTRACT["gate_total"] == 3381
    assert G.TOTALS_CONTRACT["unit_tests"] == 1333


def test_gate_expects_targets(run: dict[str, Any]) -> None:
    rows = _rows(run)
    assert [rows[n]["number"] for n in sorted(rows)] == list(range(1, 12))
    for number, contract in G.MODULE_CONTRACT.items():
        assert rows[number]["key"] == contract["key"]
        assert rows[number]["seed"] == contract["seed"]
        assert rows[number]["commit"]["primary"] == contract["commit"]
        assert rows[number]["runtime_sec"] == contract["runtime_sec"]


def test_gate_render_text(run: dict[str, Any]) -> None:
    checks = G.evaluate(run)
    gate = {
        "module_rows": run["modules"],
        "totals": run["totals"],
        "determinism": run["determinism"],
        "checks": checks,
        "summary": {
            "passed": 333, "total": 333, "failed": 0, "verdict": "PASS",
            "exit_code": 0, "groups": G._group_summary(checks),
        },
    }
    text = G.render_text(gate)
    assert "PASS (333/333)" in text
    assert "총결산: 모듈 11개" in text
    assert "게이트 3,381/3,381" in text
    assert "단위 테스트 1,333개" in text


def test_gate_fails_on_seed_change(run: dict[str, Any]) -> None:
    bad = json.loads(json.dumps(run))
    bad["modules"][0]["seed"] = 1
    failed = [c["id"] for c in G.evaluate(bad) if not c["ok"]]
    assert "tr1.seed" in failed
    assert "cv1.seed" not in failed


def test_gate_fails_on_gate_total_change(run: dict[str, Any]) -> None:
    bad = json.loads(json.dumps(run))
    bad["totals"]["gate_total"] = 1
    failed = [c["id"] for c in G.evaluate(bad) if not c["ok"]]
    assert "ag.gate_total" in failed
    assert "rp.totals_recomputed" in failed


def test_gate_fails_on_limitation_key_change(run: dict[str, Any]) -> None:
    bad = json.loads(json.dumps(run))
    bad["modules"][2]["scenarios"]["limitation_keys"] = ["wrong"]
    failed = [c["id"] for c in G.evaluate(bad) if not c["ok"]]
    assert "cv3.limitation_keys" in failed


def test_gate_fails_on_digest_mismatch(run: dict[str, Any]) -> None:
    bad = json.loads(json.dumps(run))
    bad["determinism"]["digest_a"] = "0" * 64
    failed = [c["id"] for c in G.evaluate(bad) if not c["ok"]]
    assert "dt.digest_match" in failed
    assert "rp.digest_recomputed" in failed


def test_gate_fails_on_missing_file_path(run: dict[str, Any]) -> None:
    bad = json.loads(json.dumps(run))
    bad["modules"][0]["files"]["readme"] = "experiments/vehicle_sw/nope/README.md"
    failed = [c["id"] for c in G.evaluate(bad) if not c["ok"]]
    assert "tr1.readme" in failed
    assert "tr1.files_exist" in failed


def test_gate_fails_on_runtime_change(run: dict[str, Any]) -> None:
    bad = json.loads(json.dumps(run))
    bad["modules"][7]["runtime_sec"] = 99.9
    failed = [c["id"] for c in G.evaluate(bad) if not c["ok"]]
    assert "pf8.runtime" in failed


def test_gate_fails_on_coverage_drop(run: dict[str, Any]) -> None:
    bad = json.loads(json.dumps(run))
    bad["coverage"]["coverage_pct"] = 99.0
    failed = [c["id"] for c in G.evaluate(bad) if not c["ok"]]
    assert "cv.coverage_pct" in failed
    assert "rp.coverage_recomputed" in failed


def test_gate_fails_on_extra_discovered_module(run: dict[str, Any]) -> None:
    bad = json.loads(json.dumps(run))
    bad["traceability"]["discovered_modules"] = [1, 2, 3]
    failed = [c["id"] for c in G.evaluate(bad) if not c["ok"]]
    assert "tr.discovered_modules" in failed


# ── CLI ─────────────────────────────────────────────────────────────────────
def test_run_matrix_main(tmp_path: Path) -> None:
    out = tmp_path / "run.json"
    code = R.main(["--json", str(out)])
    assert code == 0
    data = json.loads(out.read_text(encoding="utf-8"))
    assert data["title"] == M.TITLE
    assert data["totals"]["gate_total"] == 3381


def test_gate_main_from_json(tmp_path: Path, run: dict[str, Any]) -> None:
    run_path = tmp_path / "run.json"
    run_path.write_text(json.dumps(run, ensure_ascii=False), encoding="utf-8")
    gate_path = tmp_path / "gate.json"
    txt_path = tmp_path / "gate-run.txt"
    code = G.main([
        "--from-json", str(run_path),
        "--gate-json", str(gate_path),
        "--txt", str(txt_path),
    ])
    assert code == 0
    gate = json.loads(gate_path.read_text(encoding="utf-8"))
    assert gate["summary"]["verdict"] == "PASS"
    assert gate["summary"]["total"] == 333
    assert "PASS (333/333)" in txt_path.read_text(encoding="utf-8")


def test_gate_main_fails_on_bad_run(tmp_path: Path, run: dict[str, Any]) -> None:
    bad = json.loads(json.dumps(run))
    bad["totals"]["unit_tests"] = 1
    run_path = tmp_path / "run.json"
    run_path.write_text(json.dumps(bad, ensure_ascii=False), encoding="utf-8")
    code = G.main([
        "--from-json", str(run_path),
        "--gate-json", str(tmp_path / "g.json"),
        "--txt", str(tmp_path / "g.txt"),
    ])
    assert code == 1
    gate = json.loads((tmp_path / "g.json").read_text(encoding="utf-8"))
    assert gate["summary"]["verdict"] == "FAIL"
