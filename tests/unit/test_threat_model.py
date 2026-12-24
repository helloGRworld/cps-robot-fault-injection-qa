"""위협모델(TARA) 판정 산술과 게이트 기준을 고정한다(무선 FW QA #8 편입).

시뮬레이션은 돌리지 않는다 — 여기서 지키는 것은 **점수와 판정 도구 자체**다.
공격 가능성 인자가 한 칸만 밀려도 위험 등급이 바뀌고, 커버리지 집계가 틀리면
"이 게이트가 릴리스를 열어도 되는가"의 답이 틀린다. 모두 순수 함수 수준에서 잡힌다.
"""

from __future__ import annotations

import pytest

from experiments.wireless.day8 import gate as wgate
from experiments.wireless.day8 import threat_model as tm


# ────────────────────────────── 점수 ──────────────────────────────
def _threat(**kw) -> tm.Threat:
    base = dict(
        tid="X01",
        stride="T",
        axis="무선 암호화",
        element="P1",
        flow="F1",
        title="단위 테스트용",
        c=1,
        i=1,
        a=1,
        elapsed=0,
        expertise=0,
        knowledge=0,
        window=0,
        equipment=0,
        manifest_p=0.5,
    )
    base.update(kw)
    return tm.Threat(**base)


def test_attack_potential_is_the_sum_of_five_factors() -> None:
    t = _threat(elapsed=1, expertise=2, knowledge=0, window=2, equipment=1)
    assert tm.attack_potential(t) == 6


def test_feasibility_bands_are_five_and_monotone() -> None:
    assert [tm.feasibility(ap) for ap in (0, 1, 2, 3, 4, 5, 6, 7, 8, 10)] == [
        5,
        5,
        4,
        4,
        3,
        3,
        2,
        2,
        1,
        1,
    ]


def test_impact_weights_confidentiality_hardest() -> None:
    assert tm.impact_points(_threat(c=3, i=0, a=0)) == 9
    assert tm.impact_points(_threat(c=0, i=3, a=0)) == 6  # 무결성 2 가중
    assert tm.impact_points(_threat(c=0, i=0, a=3)) == 6


def test_impact_level_thresholds() -> None:
    assert tm.impact_level(_threat(c=0, i=0, a=0)) == 1
    assert tm.impact_level(_threat(c=1, i=0, a=0)) == 2  # 3점
    assert tm.impact_level(_threat(c=1, i=1, a=0)) == 2  # 5점은 아직 2
    assert tm.impact_level(_threat(c=1, i=1, a=1)) == 3  # 7점
    assert tm.impact_level(_threat(c=2, i=2, a=1)) == 4  # 12점
    assert tm.impact_level(_threat(c=3, i=3, a=0)) == 5  # 15점


def test_risk_is_impact_times_feasibility() -> None:
    t = _threat(
        c=3, i=3, a=1, elapsed=0, expertise=0, knowledge=0, window=0, equipment=0
    )
    assert tm.impact_level(t) == 5
    assert tm.feasibility(tm.attack_potential(t)) == 5
    assert tm.risk_score(t) == 25


def test_risk_bands_split_at_16_10_5() -> None:
    assert [tm.risk_band(s) for s in (25, 16, 15, 10, 9, 5, 4, 1)] == [
        "critical",
        "critical",
        "high",
        "high",
        "medium",
        "medium",
        "low",
        "low",
    ]


def test_every_threat_has_a_valid_shape() -> None:
    assert len(tm.THREATS) == len({t.tid for t in tm.THREATS}) == 28
    for t in tm.THREATS:
        assert t.stride in tm.STRIDE_NAMES
        assert 0 <= t.c <= 3 and 0 <= t.i <= 3 and 0 <= t.a <= 3
        assert 0 <= t.elapsed <= 2 and 0 <= t.equipment <= 2
        assert 0.0 < t.manifest_p <= 1.0
        assert tm.risk_band(tm.risk_score(t)) in tm.BANDS


# ────────────────────────────── 커버리지 ──────────────────────────────
def test_coverage_counts_risk_not_threat_count() -> None:
    one = tm.coverage([tm.Test("U1", "한 건만", 60, {"T23": 1.0})])
    assert one["mapped_threats"] == 1
    assert one["risk_covered"] == pytest.approx(tm.risk_score(tm.THREAT_BY_ID["T23"]))
    assert one["risk_residual"] == pytest.approx(
        one["risk_total"] - one["risk_covered"]
    )


def test_partial_quality_is_kept_but_not_counted_as_covered() -> None:
    cov = tm.coverage([tm.Test("U1", "부분만", 60, {"T08": 0.7})])
    assert cov["partial"] == {"T08": 0.7}
    assert (
        "T08" in cov["by_band"]["high"]["ids"]
        or "T08" in cov["by_band"]["medium"]["ids"]
    )


def test_coverage_takes_the_best_quality_per_threat() -> None:
    cov = tm.coverage(
        [
            tm.Test("U1", "약함", 10, {"T08": 0.4}),
            tm.Test("U2", "강함", 10, {"T08": 1.0}),
        ]
    )
    assert cov["quality"]["T08"] == 1.0


def test_legacy_gate_leaves_stride_categories_unmapped() -> None:
    cov = tm.coverage(tm.LEGACY)
    assert cov["stride_unmapped"] == ["E", "R", "S"]
    cov2 = tm.coverage(tm.LEGACY + tm.TARA_ADD)
    assert cov2["stride_unmapped"] == []
    assert cov2["risk_covered_pct"] > cov["risk_covered_pct"]


def test_coverage_never_exceeds_total_risk() -> None:
    for gate_set in (tm.LEGACY, tm.TARA_ADD, tm.LEGACY + tm.TARA_ADD):
        cov = tm.coverage(gate_set)
        assert 0 <= cov["risk_covered"] <= cov["risk_total"]
        assert cov["mapped_pct"] <= 100.0


# ────────────────────────────── 순서 ──────────────────────────────
def test_greedy_order_prefers_risk_per_second() -> None:
    cheap = tm.Test("C", "싸고 큰", 30, {"T23": 1.0})  # 위험 25점 / 0.5분
    pricey = tm.Test("P", "비싸고 작은", 600, {"T12": 1.0})  # 위험 15점 / 10분
    order, curve = tm.greedy_order([pricey, cheap])
    assert [t.tid for t in order] == ["C", "P"]
    assert curve[0]["seconds"] == 30  # 싼 쪽을 먼저 돌린다
    assert curve[0]["pct"] > curve[1]["pct"] / 2


def test_cumulative_curve_is_monotone() -> None:
    curve = tm.cumulative_curve(tm.LEGACY + tm.TARA_ADD)
    pcts = [c["pct"] for c in curve]
    assert pcts == sorted(pcts)
    assert curve[-1]["seconds"] == sum(t.seconds for t in tm.LEGACY + tm.TARA_ADD)


# ────────────────────────────── 탐지 ──────────────────────────────
def test_wilson_interval_brackets_the_point_estimate() -> None:
    for hits, trials in ((0, 300), (3, 20), (51, 60), (300, 300)):
        low, high = tm.wilson_interval(hits, trials)
        assert low <= 100 * hits / trials <= high


def test_zero_of_three_hundred_still_has_an_upper_bound() -> None:
    low, high = tm.wilson_interval(0, 300)
    assert low == 0.0 and 0.5 < high < 2.5  # 0 % 라고 말하지 않는다


def test_wilson_without_trials_is_uninformative() -> None:
    assert tm.wilson_interval(0, 0) == (0.0, 100.0)


def test_detection_is_zero_without_a_mapped_test() -> None:
    rows = {r["tid"]: r for r in tm.run_detection(tm.LEGACY)}
    assert rows["T23"]["hits"] == 0 and rows["T23"]["rate"] == 0.0
    assert rows["T03"]["hits"] > 0


def test_detection_is_reproducible_with_the_same_seed() -> None:
    a = tm.run_detection(tm.LEGACY, seeds=2, attempts=10, seed=7)
    b = tm.run_detection(tm.LEGACY, seeds=2, attempts=10, seed=7)
    assert [r["hits"] for r in a] == [r["hits"] for r in b]


def test_detection_seed_split_sums_to_total() -> None:
    for r in tm.run_detection(tm.LEGACY, seeds=3, attempts=20, seed=11):
        assert sum(r["per_seed"]) == r["hits"]
        assert r["trials"] == 60


def test_more_attempts_never_lowers_the_estimate_far() -> None:
    sweep = tm.detection_sweep("T04", tm.LEGACY)
    rates = [s["rate"] for s in sweep]
    assert max(rates) - min(rates) < 8  # 참 확률 근처에서 흔들릴 뿐


# ────────────────────────────── 게이트 ──────────────────────────────
def _fake_gate(**kw) -> dict:
    base = {
        "tests": 3,
        "seconds": 600,
        "mapped_threats": 4,
        "mapped_pct": 14.3,
        "risk_covered_pct": 65.0,
        "risk_total": 354,
        "risk_covered": 230.1,
        "risk_residual": 123.9,
        "partial": {},
        "stride_unmapped": [],
        "quality": {"T23": 1.0, "T05": 1.0, "T11": 1.0, "T17": 1.0},
        "by_band": {
            "critical": {"total": 4, "covered": 4, "ids": []},
            "high": {"total": 17, "covered": 0, "ids": []},
            "medium": {"total": 7, "covered": 0, "ids": []},
            "low": {"total": 0, "covered": 0, "ids": []},
        },
    }
    base.update(kw)
    return base


def _det(band: str = "critical", hits: int = 60, low: float = 44.7) -> list[dict]:
    return [
        {
            "tid": tid,
            "risk": 25,
            "band": band,
            "quality": 1.0,
            "hits": hits,
            "trials": 300,
            "rate": 20.0,
            "low": low,
            "high": 60.0,
            "per_seed": [12] * 5,
        }
        for tid in ("T23", "T05", "T11", "T17")
    ]


def test_gate_passes_when_every_criterion_holds(capsys) -> None:
    checks = wgate.evaluate(_fake_gate(), _det(), "가짜")
    assert all(c.ok for c in checks)


def test_gate_blocks_when_a_critical_threat_is_unmapped() -> None:
    g = _fake_gate()
    g["quality"].pop("T17")
    g["by_band"]["critical"]["ids"] = ["T17"]
    checks = {c.cid: c for c in wgate.evaluate(g, _det(), "가짜")}
    assert not checks["C1"].ok


def test_gate_blocks_when_a_critical_path_never_fires() -> None:
    det = _det()
    det[0]["hits"] = 0
    det[0]["low"] = 0.0
    checks = {c.cid: c for c in wgate.evaluate(_fake_gate(), det, "가짜")}
    assert not checks["C4"].ok and "0/300" in checks["C4"].why


def test_gate_blocks_when_the_gate_is_too_slow() -> None:
    checks = {
        c.cid: c for c in wgate.evaluate(_fake_gate(seconds=3000), _det(), "가짜")
    }
    assert not checks["C5"].ok


def test_gate_blocks_when_risk_per_minute_is_low() -> None:
    checks = {
        c.cid: c
        for c in wgate.evaluate(
            _fake_gate(seconds=6000, risk_covered=100.0, risk_covered_pct=28.0),
            _det(),
            "가짜",
        )
    }
    assert not checks["C6"].ok


def test_gate_blocks_when_stride_categories_are_unmapped() -> None:
    checks = {
        c.cid: c
        for c in wgate.evaluate(
            _fake_gate(stride_unmapped=["E", "R", "S"]), _det(), "가짜"
        )
    }
    assert not checks["C3"].ok
