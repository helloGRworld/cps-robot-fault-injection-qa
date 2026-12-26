"""차량 SW QA #22 — 시즌 2~3(#13~#22) 통합 회귀 매트릭스·총결산 단위 테스트.

README 파싱(표 형식·요약 행 형식) · 시나리오 정의 읽기 · 게이트 골든 계약 읽기와
교차 검증 · 테스트 수집 수 계산 · git 로그 읽기 · 합계·시즌 소계·커버리지·추적성·
다이제스트 계산 · 게이트(407검사) · CLI 를 확인한다.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from experiments.vehicle_sw.season23_summary import gate_summary22 as G
from experiments.vehicle_sw.season23_summary import run_summary as R
from experiments.vehicle_sw.season23_summary import season_matrix as M

ROOT = M.ROOT

SAMPLE_TABLE = """# 가상 예시 실험 (차량 SW QA #13)

## 실측 (2026-12-26 · Linux x86_64 · 4 vCPU · CPython 3.12.16 · 고정 시드 20261236 · \
합성 시뮬레이션 · 실행 약 36.2초)

### 정상 흐름 2갈래 × 200회

| 갈래 | 시행 | 오탐 |
|---|---:|---:|
| normal_a | 200 | 0/200 |
| normal_b | 200 | 0/200 |
| 합계 | 400 | **0/400 (0.0 %, Wilson 95 % 상한 0.6362 %)** |

### 결함 시나리오 12종 × 200회 + 의도된 한계 1종 × 200회

- 탐지 12종 × 200회 = **2,400/2,400(100.0 %, Wilson 95 % 하한 99.8402 %)** · 격리
  2,400 · 복구 2,400 · 같은 시드 대조 오탐 **0/2,600** · 한계 1종 **0/200**(Wilson
  95 % 상한 1.8845 %).

```bash
    --txt reports/x/gate-run.txt   # 676/676 PASS (model 100 · normal 85 · \
scenario 352 · contract 122 · replay 17)
python3 -m pytest tests/unit/test_example.py -q                # 277 passed
```
"""

SAMPLE_COMPACT = """# 가상 예시 실험 2 (차량 SW QA #18)

## 실측 (2026-12-26 · Linux x86_64 · 4 vCPU · CPython 3.12.16 · 고정 시드 20261241 · \
약 10~14초)

| 갈래 | 무엇을 쟀나 | 실측 |
|---|---|---|
| 정상 3갈래 × 200회 | 오탐·여유 | 명목 141,000교환 → **0/600 (0.0 %, Wilson 상한 \
0.6362 %)** · 교환 141,000 · 이벤트 0 |
| ADDRESS 1종 | 주소 | addr_out_of_range 160 ms(복구 2836) — 200/200 |
| 의도된 한계 | 마모 | erase_wear_unobservable — 탐지 **0/200**(Wilson 상한 1.8845 %) |
| 합계 · 게이트 | 탐지·격리·복구·계약 | 탐지 14종 × 200회 = **2,800/2,800 \
(100.0 %, Wilson 하한 99.863 %)** · 격리 3,000 · 복구 3,000 · 한계 0/200 · \
대조 오탐 **0/3,000**(상한 0.1279 %) · **1,332/1,332 PASS**(model 230 · normal 90 · \
scenario 736 · contract 206 · replay 70) · 단위 테스트 114 |

```bash
python3 -m pytest tests/unit/test_example2.py -q   # 114 passed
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
    assert M.SUMMARY_NUMBER == 22
    assert (M.FIRST_MODULE, M.LAST_MODULE) == (13, 21)
    assert M.MODULE_COUNT == 9
    assert (M.SERIES_FIRST_EPISODE, M.SERIES_LAST_EPISODE) == (13, 22)
    assert M.SERIES_EPISODES == 10
    assert M.BASE_SEED == 20261236
    assert M.SUMMARY_SEED == 20261245
    assert M.TRIALS_PER_SCENARIO == 200
    assert M.EXPERIMENT == "vehicle_sw/season23_summary"
    assert M.TITLE.startswith("차량 SW QA #22")


def test_season_ranges() -> None:
    assert M.SEASON_RANGES == {"season2": (13, 17), "season3": (18, 22)}
    assert M.season_of(13) == "season2"
    assert M.season_of(17) == "season2"
    assert M.season_of(18) == "season3"
    assert M.season_of(22) == "season3"
    assert M.season_of(12) == "outside"
    assert M.season_of(1) == "outside"


def test_registry_numbers_and_keys() -> None:
    assert [ref.number for ref in M.REGISTRY] == list(range(13, 22))
    keys = [ref.key for ref in M.REGISTRY]
    assert len(set(keys)) == 9
    assert keys[0] == "someip_e2e_fanout"
    assert keys[-1] == "dem_permanent_dtc"
    assert len({ref.primary_commit for ref in M.REGISTRY}) == 9
    assert all(len(ref.primary_commit) == 40 for ref in M.REGISTRY)


def test_registry_spec_attrs_and_followups() -> None:
    by_num = {ref.number: ref for ref in M.REGISTRY}
    assert [n for n in range(13, 22) if by_num[n].spec_attr == "SCENARIO_SPECS"] == [
        13, 14, 15, 16,
    ]
    assert [n for n in range(13, 22) if by_num[n].spec_attr == "SCENARIOS"] == [
        17, 18, 19, 20, 21,
    ]
    assert by_num[14].followup_commits == (
        "893f8e97119a1aee456c52a457891e54a51591fe",
    )
    assert by_num[13].followup_commits == ()


# ── README 파싱 — 표 형식(#13~#17) ──────────────────────────────────────────
def test_parse_readme_table_identity() -> None:
    parsed = M.parse_readme(SAMPLE_TABLE)
    assert parsed["number"] == 13
    assert parsed["title"] == "가상 예시 실험"
    assert parsed["seed"] == 20261236


def test_parse_readme_table_gate_groups() -> None:
    parsed = M.parse_readme(SAMPLE_TABLE)
    assert parsed["gate_total"] == 676
    assert parsed["gate_passed"] == 676
    assert parsed["gate_groups"] == {
        "model": 100, "normal": 85, "scenario": 352, "contract": 122, "replay": 17,
    }


def test_parse_readme_table_unit_tests_and_runtime() -> None:
    parsed = M.parse_readme(SAMPLE_TABLE)
    assert parsed["unit_test_file"] == "test_example.py"
    assert parsed["unit_tests_stated"] == 277
    assert parsed["runtime_sec"] == 36.2
    assert parsed["runtime_low_sec"] == 36.2
    assert parsed["runtime_high_sec"] == 36.2


def test_parse_readme_table_trials() -> None:
    parsed = M.parse_readme(SAMPLE_TABLE)
    assert parsed["normal_trials"] == 400
    assert parsed["normal_false_alarms"] == 0
    assert parsed["detect_scenarios"] == 12
    assert parsed["fault_trials"] == 2400
    assert parsed["detected"] == 2400
    assert parsed["detection_rate_pct"] == 100.0
    assert parsed["isolated"] == 2400
    assert parsed["recovered"] == 2400
    assert parsed["control_trials"] == 2600
    assert parsed["control_false_alarms"] == 0
    assert parsed["limitation_detected"] == 0


# ── README 파싱 — 요약 행 형식(#18~#21) ─────────────────────────────────────
def test_parse_readme_compact_identity() -> None:
    parsed = M.parse_readme(SAMPLE_COMPACT)
    assert parsed["number"] == 18
    assert parsed["title"] == "가상 예시 실험 2"
    assert parsed["seed"] == 20261241


def test_parse_readme_compact_gate_groups() -> None:
    parsed = M.parse_readme(SAMPLE_COMPACT)
    assert parsed["gate_total"] == 1332
    assert parsed["gate_passed"] == 1332
    assert parsed["gate_groups"] == {
        "model": 230, "normal": 90, "scenario": 736, "contract": 206, "replay": 70,
    }


def test_parse_readme_compact_trials() -> None:
    parsed = M.parse_readme(SAMPLE_COMPACT)
    assert parsed["normal_trials"] == 600
    assert parsed["detect_scenarios"] == 14
    assert parsed["fault_trials"] == 2800
    assert parsed["detected"] == 2800
    assert parsed["detection_rate_pct"] == 100.0
    assert parsed["isolated"] == 3000
    assert parsed["recovered"] == 3000
    assert parsed["control_trials"] == 3000
    assert parsed["limitation_detected"] == 0


def test_parse_readme_compact_runtime_range_midpoint() -> None:
    parsed = M.parse_readme(SAMPLE_COMPACT)
    assert parsed["runtime_low_sec"] == 10.0
    assert parsed["runtime_high_sec"] == 14.0
    assert parsed["runtime_sec"] == 12.0
    assert parsed["runtime_text"] == "약 10~14초"


def test_parse_readme_compact_unit_tests() -> None:
    parsed = M.parse_readme(SAMPLE_COMPACT)
    assert parsed["unit_test_file"] == "test_example2.py"
    assert parsed["unit_tests_stated"] == 114


def test_parse_readme_missing_fields_are_safe() -> None:
    parsed = M.parse_readme("# 제목 없음 (차량 SW QA #13)\n")
    assert parsed["seed"] is None
    assert parsed["gate_total"] is None
    assert parsed["gate_groups"] == {}
    assert parsed["unit_tests_stated"] is None
    assert parsed["normal_trials"] == 0
    assert parsed["detected"] == 0
    assert parsed["isolated"] is None
    assert parsed["runtime_sec"] is None


def test_parse_readme_no_title() -> None:
    parsed = M.parse_readme("본문만 있는 문서\n")
    assert parsed["number"] is None
    assert parsed["title"] == ""


# ── 시즌 · 발견 ─────────────────────────────────────────────────────────────
@pytest.mark.parametrize(
    ("number", "season"),
    [(13, "season2"), (14, "season2"), (15, "season2"), (16, "season2"),
     (17, "season2"), (18, "season3"), (19, "season3"), (20, "season3"),
     (21, "season3"), (22, "season3")],
)
def test_season_of(number: int, season: str) -> None:
    assert M.season_of(number) == season


def test_discover_modules_real_repo() -> None:
    found = M.discover_modules()
    assert sorted(found) == list(range(13, 23))
    assert found[22] == "season23_summary"
    assert found[13] == "someip_e2e_fanout"
    assert found[21] == "dem_permanent_dtc"


def test_discover_modules_temp(tmp_path: Path) -> None:
    (tmp_path / "a").mkdir()
    (tmp_path / "a" / "README.md").write_text(
        "# 제목 (차량 SW QA #13)\n", encoding="utf-8"
    )
    (tmp_path / "b").mkdir()
    (tmp_path / "b" / "README.md").write_text(
        "# 범위 밖 (차량 SW QA #12)\n", encoding="utf-8"
    )
    (tmp_path / "c").mkdir()
    (tmp_path / "c" / "README.md").write_text("번호 없음\n", encoding="utf-8")
    assert M.discover_modules(tmp_path) == {13: "a"}


# ── 시나리오 · 게이트 계약 · 테스트 · git ───────────────────────────────────
@pytest.mark.parametrize(
    ("number", "total", "detect", "limitations", "limitation_key"),
    [
        (13, 13, 12, 1, "provider_scale_bias_valid_e2e"),
        (14, 13, 12, 1, "priority_inversion_staggered_no_burst"),
        (15, 14, 13, 1, "seed_low_entropy_weak_prng"),
        (16, 14, 13, 1, "nvm_erase_wear_unobservable"),
        (17, 15, 14, 1, "latency_pollution_no_outcome_change"),
        (18, 15, 14, 1, "erase_wear_unobservable"),
        (19, 16, 15, 1, "audit_log_drop_unobservable"),
        (20, 16, 15, 1, "audit_log_drop_unobservable"),
        (21, 14, 13, 1, "nvm_write_wear_unobservable"),
    ],
)
def test_read_scenarios_counts(
    number: int, total: int, detect: int, limitations: int, limitation_key: str,
) -> None:
    ref = M.REGISTRY[number - 13]
    specs = M.read_scenarios(ref)
    assert len(specs["keys"]) == total
    assert specs["detect_expected"] == detect
    assert len(specs["limitation_keys"]) == limitations
    assert specs["limitation_keys"] == [limitation_key]


@pytest.mark.parametrize(
    ("number", "target_scenarios", "target_trials", "isolated", "normal_trials",
     "control_trials", "seed"),
    [
        (13, 12, 2400, 2400, 600, 2600, 20261236),
        (14, 12, 2400, 2400, 600, 2600, 20261237),
        (15, 13, 2600, 2600, 600, 2800, 20261238),
        (16, 13, 2600, 2600, 600, 2800, 20261239),
        (17, 14, 2800, 3000, 600, 3000, 20261240),
        (18, 14, 2800, 3000, 600, 3000, 20261241),
        (19, 15, 3000, 3200, 600, 3200, 20261242),
        (20, 15, 3000, 3200, 600, 3200, 20261243),
        (21, 13, 2600, 2800, 600, 2800, 20261244),
    ],
)
def test_read_gate_contract_totals(
    number: int, target_scenarios: int, target_trials: int, isolated: int,
    normal_trials: int, control_trials: int, seed: int,
) -> None:
    ref = M.REGISTRY[number - 13]
    contract = M.read_gate_contract(ref)
    assert contract["available"] is True
    assert contract["base_seed"] == seed
    assert contract["target_scenarios"] == target_scenarios
    assert contract["target_trials"] == target_trials
    assert contract["isolated"] == isolated
    assert contract["normal_trials"] == normal_trials
    assert contract["control_trials"] == control_trials
    assert contract["detected"] == target_trials
    assert contract["recovered"] == isolated
    assert contract["limitation_trials"] == 200
    assert contract["limitation_detected"] == 0


def test_crosscheck_ok_and_mismatch() -> None:
    ref = M.REGISTRY[0]
    specs = M.read_scenarios(ref)
    contract = M.read_gate_contract(ref)
    readme = (ROOT / "experiments/vehicle_sw/someip_e2e_fanout/README.md").read_text(
        encoding="utf-8"
    )
    parsed = M.parse_readme(readme)
    parsed["isolation_trials"] = parsed["isolated"]
    ok = M._crosscheck(
        parsed, contract, scenario_count=len(specs["keys"]),
        limitation_count=len(specs["limitation_keys"]),
    )
    assert ok["ok"] is True
    bad = dict(parsed, detected=1)
    failed = M._crosscheck(
        bad, contract, scenario_count=len(specs["keys"]),
        limitation_count=len(specs["limitation_keys"]),
    )
    assert failed["ok"] is False
    assert failed["detected"] is False
    missing = M._crosscheck(
        parsed, {"available": False}, scenario_count=len(specs["keys"]),
        limitation_count=len(specs["limitation_keys"]),
    )
    assert missing == {"available": False, "ok": False}


@pytest.mark.parametrize(
    ("number", "expected"),
    [
        (13, 277), (14, 265), (15, 193), (16, 90), (17, 117),
        (18, 114), (19, 135), (20, 126), (21, 138),
    ],
)
def test_count_unit_tests_matches_pytest(number: int, expected: int) -> None:
    ref = M.REGISTRY[number - 13]
    counts = M.count_unit_tests(ref.test_module)
    assert counts["collected"] == expected
    assert 0 < counts["functions"] <= expected


def test_count_unit_tests_parametrized_expansion() -> None:
    ref = M.REGISTRY[0]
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
        "commit: experiments: virtual thing for vehicle SW QA #13\n"
    )
    path = tmp_path / "HEAD"
    path.write_text(line + "garbage\n", encoding="utf-8")
    history = M.read_git_history(path)
    assert history["available"] is True
    assert history["entries"] == 1
    assert history["subjects"]["a" * 40].endswith("vehicle SW QA #13")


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
    assert cfg["summary_number"] == 22
    assert cfg["module_count"] == 9
    assert cfg["first_module"] == 13
    assert cfg["last_module"] == 21
    assert cfg["series_first_episode"] == 13
    assert cfg["series_last_episode"] == 22
    assert cfg["base_seed"] == 20261236
    assert cfg["summary_seed"] == 20261245
    assert cfg["trials_per_scenario"] == 200
    assert cfg["parse_budget_sec"] == 30.0
    assert cfg["sim_runtime_budget_sec"] == 300.0
    assert cfg["seasons"] == ["season2", "season3"]


def test_run_modules_count_and_order(run: dict[str, Any]) -> None:
    assert [row["number"] for row in run["modules"]] == list(range(13, 22))
    assert [row["key"] for row in run["modules"]] == [ref.key for ref in M.REGISTRY]
    assert [row["season"] for row in run["modules"]] == [
        "season2", "season2", "season2", "season2", "season2",
        "season3", "season3", "season3", "season3",
    ]


def test_run_discovery_fields(run: dict[str, Any]) -> None:
    tr = run["traceability"]
    assert tr["discovered_numbers"] == list(range(13, 23))
    assert tr["discovered_modules"] == list(range(13, 22))
    assert tr["discovered_self"] is True
    assert tr["numbers_contiguous"] is True
    assert tr["seeds_contiguous"] is True
    assert tr["summary_seed_contiguous"] is True
    assert tr["chain_complete"] == 9
    assert tr["files_tracked"] == 36
    assert tr["unique_primary_commits"] is True
    assert tr["git_history_mode"] in {"git-log", "ledger (shallow history)"}


def test_run_coverage_full(run: dict[str, Any]) -> None:
    cov = run["coverage"]
    assert cov["fields_per_module"] == 12
    assert cov["fields_total"] == 108
    assert cov["fields_filled"] == 108
    assert cov["coverage_pct"] == 100.0
    assert cov["missing"] == []
    assert cov["modules_full"] == 9


def test_run_totals(run: dict[str, Any]) -> None:
    tot = run["totals"]
    assert tot["modules"] == 9
    assert tot["series_episodes"] == 10
    assert tot["series_first_episode"] == 13
    assert tot["series_last_episode"] == 22
    assert tot["summary_number"] == 22
    assert tot["summary_seed"] == 20261245
    assert tot["scenarios_total"] == 130
    assert tot["scenarios_detect_expected"] == 121
    assert tot["limitation_scenarios"] == 9
    assert tot["limitation_trials"] == 1800
    assert tot["limitation_detected"] == 0
    assert tot["limitation_undetected_trials"] == 1800
    assert tot["fault_trials_all"] == 24200
    assert tot["detected_all"] == 24200
    assert tot["deterministic_trials"] == 24200
    assert tot["deterministic_detected"] == 24200
    assert tot["deterministic_rate_pct"] == 100.0
    assert tot["detect_modules_100pct"] == 9
    assert tot["total_trials_all"] == 26000


def test_run_totals_safety_aggregates(run: dict[str, Any]) -> None:
    tot = run["totals"]
    assert tot["normal_trials"] == 5400
    assert tot["normal_false_alarms"] == 0
    assert tot["control_trials"] == 26000
    assert tot["control_false_alarms"] == 0
    assert tot["isolation_trials"] == 25200
    assert tot["isolated"] == 25200
    assert tot["isolation_rate_pct"] == 100.0
    assert tot["isolation_includes_limitation_modules"] == [17, 18, 19, 20, 21]
    assert tot["recovery_trials"] == 25200
    assert tot["recovered"] == 25200
    assert tot["recovery_rate_pct"] == 100.0
    assert tot["crosscheck_ok_modules"] == 9


def test_run_totals_gates_and_runtime(run: dict[str, Any]) -> None:
    tot = run["totals"]
    assert tot["gate_total"] == 10187
    assert tot["gate_passed"] == 10187
    assert tot["gate_failed"] == 0
    assert tot["unit_tests"] == 1455
    assert tot["sim_runtime_sum_sec"] == 225.3
    assert tot["sim_runtime_max_sec"] == 57.4
    assert tot["sim_runtime_max_module"] == 14
    assert sum(tot["gate_groups"].values()) == 10187


def test_run_gate_groups(run: dict[str, Any]) -> None:
    assert run["totals"]["gate_groups"] == {
        "contract": 2260, "model": 1909, "normal": 766, "replay": 376,
        "scenario": 4876,
    }


def test_run_seasons(run: dict[str, Any]) -> None:
    seasons = run["seasons"]
    assert sorted(seasons) == ["season2", "season3"]
    s2 = seasons["season2"]
    assert s2["episodes"] == [13, 14, 15, 16, 17]
    assert s2["matrix_modules"] == [13, 14, 15, 16, 17]
    assert s2["module_count"] == 5
    assert s2["summary_episode"] is None
    assert s2["scenarios_total"] == 69
    assert s2["scenarios_detect_expected"] == 64
    assert s2["limitation_scenarios"] == 5
    assert s2["limitation_trials"] == 1000
    assert s2["fault_trials"] == 12800
    assert s2["detected"] == 12800
    assert s2["isolation_trials"] == 13000
    assert s2["recovered"] == 13000
    assert s2["normal_trials"] == 3000
    assert s2["control_trials"] == 13800
    assert s2["gate_total"] == 4136
    assert s2["unit_tests"] == 942
    assert s2["sim_runtime_sum_sec"] == 116.0
    s3 = seasons["season3"]
    assert s3["episodes"] == [18, 19, 20, 21, 22]
    assert s3["matrix_modules"] == [18, 19, 20, 21]
    assert s3["module_count"] == 4
    assert s3["summary_episode"] == 22
    assert s3["scenarios_total"] == 61
    assert s3["scenarios_detect_expected"] == 57
    assert s3["limitation_scenarios"] == 4
    assert s3["limitation_trials"] == 800
    assert s3["fault_trials"] == 11400
    assert s3["isolation_trials"] == 12200
    assert s3["normal_trials"] == 2400
    assert s3["control_trials"] == 12200
    assert s3["gate_total"] == 6051
    assert s3["unit_tests"] == 513
    assert s3["sim_runtime_sum_sec"] == 109.3


def test_run_seasons_sum_to_totals(run: dict[str, Any]) -> None:
    tot = run["totals"]
    seasons = list(run["seasons"].values())
    assert sum(s["scenarios_total"] for s in seasons) == tot["scenarios_total"]
    assert sum(s["gate_total"] for s in seasons) == tot["gate_total"]
    assert sum(s["unit_tests"] for s in seasons) == tot["unit_tests"]
    assert sum(s["fault_trials"] for s in seasons) == tot["fault_trials_all"]
    assert sum(s["isolated"] for s in seasons) == tot["isolated"]
    assert sum(s["normal_trials"] for s in seasons) == tot["normal_trials"]
    assert sum(s["control_trials"] for s in seasons) == tot["control_trials"]


def test_run_performance(run: dict[str, Any]) -> None:
    perf = run["performance"]
    assert perf["parse_elapsed_sec"] > 0
    assert perf["parse_elapsed_sec"] <= 30.0
    assert perf["files_parsed"] == 36
    assert perf["bytes_parsed"] > 1_000_000
    assert perf["sim_runtime_sum_sec"] == 225.3
    assert perf["sim_runtime_max_sec"] == 57.4
    assert perf["sim_runtime_max_module"] == 14


def test_run_determinism(run: dict[str, Any]) -> None:
    det = run["determinism"]
    assert det["builds"] == 2
    assert det["equal"] is True
    assert det["digest_a"] == det["digest_b"]
    assert len(det["digest_a"]) == 64
    assert det["fields"] == "modules+seasons+totals+traceability+coverage"


@pytest.mark.parametrize(
    ("number", "seed", "gate_total", "unit_tests", "scenarios"),
    [
        (13, 20261236, 676, 277, 13), (14, 20261237, 703, 265, 13),
        (15, 20261238, 753, 193, 14), (16, 20261239, 796, 90, 14),
        (17, 20261240, 1208, 117, 15), (18, 20261241, 1332, 114, 15),
        (19, 20261242, 1543, 135, 16), (20, 20261243, 1674, 126, 16),
        (21, 20261244, 1502, 138, 14),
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
    assert row["crosscheck"]["ok"] is True
    assert row["gate_contract"]["available"] is True


@pytest.mark.parametrize(
    ("number", "detected", "isolation_trials", "isolated", "scope", "control"),
    [
        (13, 2400, 2400, 2400, "target", 2600),
        (14, 2400, 2400, 2400, "target", 2600),
        (15, 2600, 2600, 2600, "target", 2800),
        (16, 2600, 2600, 2600, "target", 2800),
        (17, 2800, 3000, 3000, "target+limitation", 3000),
        (18, 2800, 3000, 3000, "target+limitation", 3000),
        (19, 3000, 3200, 3200, "target+limitation", 3200),
        (20, 3000, 3200, 3200, "target+limitation", 3200),
        (21, 2600, 2800, 2800, "target+limitation", 2800),
    ],
)
def test_run_module_trials(
    run: dict[str, Any], number: int, detected: int, isolation_trials: int,
    isolated: int, scope: str, control: int,
) -> None:
    trials = _rows(run)[number]["trials"]
    assert trials["detected"] == detected
    assert trials["fault_trials"] == detected
    assert trials["detection_rate_pct"] == 100.0
    assert trials["isolation_trials"] == isolation_trials
    assert trials["isolated"] == isolated
    assert trials["isolation_scope"] == scope
    assert trials["isolation_rate_pct"] == 100.0
    assert trials["recovery_trials"] == isolation_trials
    assert trials["recovered"] == isolated
    assert trials["recovery_rate_pct"] == 100.0
    assert trials["control_trials"] == control
    assert trials["normal_trials"] == 600
    assert trials["normal_false_alarms"] == 0
    assert trials["control_false_alarms"] == 0
    assert trials["limitation_trials"] == 200
    assert trials["limitation_detected"] == 0


def test_run_module_runtime_range(run: dict[str, Any]) -> None:
    rows = _rows(run)
    assert rows[20]["runtime"]["sec"] == 12.0
    assert rows[20]["runtime"]["low_sec"] == 10.0
    assert rows[20]["runtime"]["high_sec"] == 14.0
    assert rows[20]["runtime"]["text"] == "약 10~14초"
    assert rows[21]["runtime"]["sec"] == 43.0
    assert rows[13]["runtime"]["sec"] == 36.2


def test_run_module_files_exist(run: dict[str, Any]) -> None:
    for row in run["modules"]:
        for name in ("readme", "gate", "sim", "test"):
            assert (ROOT / row["files"][name]).is_file()
        assert row["files"]["readme"].endswith("/README.md")
        assert row["files"]["test"].startswith("tests/unit/test_")
        assert all(len(v) == 64 for v in row["files"]["sha256"].values())


def test_run_commits(run: dict[str, Any]) -> None:
    for row in run["modules"]:
        commit = row["commit"]
        assert len(commit["primary"]) == 40
        assert commit["primary_short"] == commit["primary"][:7]
        assert isinstance(commit["followups"], list)
    mode = run["traceability"]["git_history_mode"]
    verified = run["traceability"]["git_history_verified"]
    assert verified == (9 if mode == "git-log" else 0)


# ── 계산 헬퍼 ───────────────────────────────────────────────────────────────
def test_digest_of_stable_and_sensitive() -> None:
    payload = {
        "modules": [{"a": 1}], "seasons": {"season2": {"x": 1}},
        "totals": {"x": 2}, "traceability": {}, "coverage": {},
    }
    digest_a = M.digest_of(payload)
    payload_b = dict(payload, performance={"parse_elapsed_sec": 9.9})
    assert M.digest_of(payload_b) == digest_a
    payload_c = dict(payload, totals={"x": 3})
    assert M.digest_of(payload_c) != digest_a
    payload_d = dict(payload, seasons={"season2": {"x": 2}})
    assert M.digest_of(payload_d) != digest_a


def test_digest_of_ignores_key_order() -> None:
    a = M.digest_of({
        "modules": [{"x": 1, "y": 2}], "seasons": {}, "totals": {},
        "traceability": {}, "coverage": {},
    })
    b = M.digest_of({
        "modules": [{"y": 2, "x": 1}], "seasons": {}, "totals": {},
        "traceability": {}, "coverage": {},
    })
    assert a == b


def test_summarize_modules_recomputes(run: dict[str, Any]) -> None:
    assert M.summarize_modules(run["modules"]) == run["totals"]


def test_summarize_seasons_recomputes(run: dict[str, Any]) -> None:
    assert M.summarize_seasons(run["modules"]) == run["seasons"]


def test_evaluate_coverage_recomputes(run: dict[str, Any]) -> None:
    assert M.evaluate_coverage(run["modules"]) == run["coverage"]


def test_summarize_empty() -> None:
    totals = M.summarize_modules([])
    assert totals["modules"] == 0
    assert totals["scenarios_total"] == 0
    assert totals["deterministic_rate_pct"] == 0.0
    assert totals["sim_runtime_max_module"] is None
    assert totals["crosscheck_ok_modules"] == 0
    seasons = M.summarize_seasons([])
    assert seasons["season2"]["module_count"] == 0
    assert seasons["season2"]["summary_episode"] is None
    assert seasons["season3"]["summary_episode"] == 22


def test_render_summary(run: dict[str, Any]) -> None:
    text = M.render_summary(run)
    assert "모듈 9개" in text
    assert "시리즈 10편 (#13~#22)" in text
    assert "게이트 10,187/10,187 PASS" in text
    assert "단위 테스트 1,455개" in text
    assert "일치 True" in text


# ── 게이트 ──────────────────────────────────────────────────────────────────
def test_gate_all_pass(checks: list[dict[str, Any]]) -> None:
    assert len(checks) == 407
    assert [c["id"] for c in checks if not c["ok"]] == []


def test_gate_ids_unique(checks: list[dict[str, Any]]) -> None:
    ids = [c["id"] for c in checks]
    assert len(ids) == len(set(ids))


def test_gate_groups(checks: list[dict[str, Any]]) -> None:
    groups = G._group_summary(checks)
    assert groups == {
        "contract": {"total": 16, "passed": 16},
        "traceability": {"total": 119, "passed": 119},
        "coverage": {"total": 140, "passed": 140},
        "performance": {"total": 17, "passed": 17},
        "determinism": {"total": 10, "passed": 10},
        "aggregate": {"total": 99, "passed": 99},
        "replay": {"total": 6, "passed": 6},
    }


def test_gate_contract_constants() -> None:
    assert sum(c["gate_total"] for c in G.MODULE_CONTRACT.values()) == 10187
    assert sum(c["unit_tests"] for c in G.MODULE_CONTRACT.values()) == 1455
    assert sum(c["scenarios"] for c in G.MODULE_CONTRACT.values()) == 130
    assert sum(c["limitations"] for c in G.MODULE_CONTRACT.values()) == 9
    assert sum(c["isolated"] for c in G.MODULE_CONTRACT.values()) == 25200
    assert sum(c["normal_trials"] for c in G.MODULE_CONTRACT.values()) == 5400
    assert sum(c["control_trials"] for c in G.MODULE_CONTRACT.values()) == 26000
    assert sum(G.GROUP_CONTRACT.values()) == 10187
    assert G.TOTALS_CONTRACT["gate_total"] == 10187
    assert G.TOTALS_CONTRACT["unit_tests"] == 1455
    assert sum(s["gate_total"] for s in G.SEASON_CONTRACT.values()) == 10187
    assert sum(s["unit_tests"] for s in G.SEASON_CONTRACT.values()) == 1455


def test_gate_expects_targets(run: dict[str, Any]) -> None:
    rows = _rows(run)
    assert [rows[n]["number"] for n in sorted(rows)] == list(range(13, 22))
    for number, contract in G.MODULE_CONTRACT.items():
        assert rows[number]["key"] == contract["key"]
        assert rows[number]["seed"] == contract["seed"]
        assert rows[number]["season"] == contract["season"]
        assert rows[number]["commit"]["primary"] == contract["commit"]
        assert rows[number]["runtime"]["sec"] == contract["runtime_sec"]
        assert rows[number]["gate"]["groups"] == contract["gate_groups"]


def test_gate_render_text(run: dict[str, Any]) -> None:
    checks = G.evaluate(run)
    gate = {
        "module_rows": run["modules"],
        "seasons": run["seasons"],
        "totals": run["totals"],
        "determinism": run["determinism"],
        "checks": checks,
        "summary": {
            "passed": 407, "total": 407, "failed": 0, "verdict": "PASS",
            "exit_code": 0, "groups": G._group_summary(checks),
        },
    }
    text = G.render_text(gate)
    assert "PASS (407/407)" in text
    assert "총결산: 모듈 9개" in text
    assert "게이트 10,187/10,187" in text
    assert "단위 테스트 1,455개" in text
    assert "season2:" in text
    assert "season3:" in text


def test_gate_fails_on_seed_change(run: dict[str, Any]) -> None:
    bad = json.loads(json.dumps(run))
    bad["modules"][0]["seed"] = 1
    failed = [c["id"] for c in G.evaluate(bad) if not c["ok"]]
    assert "tr13.seed" in failed
    assert "cv13.seed" not in failed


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
    assert "cv15.limitation_keys" in failed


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
    assert "tr13.readme" in failed
    assert "tr13.files_exist" in failed


def test_gate_fails_on_runtime_change(run: dict[str, Any]) -> None:
    bad = json.loads(json.dumps(run))
    bad["modules"][6]["runtime"]["sec"] = 99.9
    failed = [c["id"] for c in G.evaluate(bad) if not c["ok"]]
    assert "pf19.runtime" in failed


def test_gate_fails_on_coverage_drop(run: dict[str, Any]) -> None:
    bad = json.loads(json.dumps(run))
    bad["coverage"]["coverage_pct"] = 99.0
    failed = [c["id"] for c in G.evaluate(bad) if not c["ok"]]
    assert "cv.coverage_pct" in failed
    assert "rp.coverage_recomputed" in failed


def test_gate_fails_on_extra_discovered_module(run: dict[str, Any]) -> None:
    bad = json.loads(json.dumps(run))
    bad["traceability"]["discovered_modules"] = [13, 14, 15]
    failed = [c["id"] for c in G.evaluate(bad) if not c["ok"]]
    assert "tr.discovered_modules" in failed


def test_gate_fails_on_season_change(run: dict[str, Any]) -> None:
    bad = json.loads(json.dumps(run))
    bad["seasons"]["season2"]["scenarios_total"] = 1
    failed = [c["id"] for c in G.evaluate(bad) if not c["ok"]]
    assert "ag.season2.scenarios_total" in failed
    assert "ag.seasons_scenarios_sum" in failed
    assert "rp.seasons_recomputed" in failed


def test_gate_fails_on_crosscheck_false(run: dict[str, Any]) -> None:
    bad = json.loads(json.dumps(run))
    bad["modules"][0]["crosscheck"]["ok"] = False
    failed = [c["id"] for c in G.evaluate(bad) if not c["ok"]]
    assert "tr13.crosscheck_ok" in failed
    assert "cv13.crosscheck_ok" in failed


def test_gate_fails_on_gate_group_change(run: dict[str, Any]) -> None:
    bad = json.loads(json.dumps(run))
    bad["modules"][0]["gate"]["groups"]["model"] = 1
    failed = [c["id"] for c in G.evaluate(bad) if not c["ok"]]
    assert "cv13.gate_groups" in failed
    assert "rp.gate_groups_recomputed" in failed


# ── CLI ─────────────────────────────────────────────────────────────────────
def test_run_summary_main(tmp_path: Path) -> None:
    out = tmp_path / "run.json"
    code = R.main(["--json", str(out)])
    assert code == 0
    data = json.loads(out.read_text(encoding="utf-8"))
    assert data["title"] == M.TITLE
    assert data["totals"]["gate_total"] == 10187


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
    assert gate["summary"]["total"] == 407
    assert "PASS (407/407)" in txt_path.read_text(encoding="utf-8")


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
