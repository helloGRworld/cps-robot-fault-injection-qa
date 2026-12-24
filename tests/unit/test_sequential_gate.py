"""순차 검정·다중 열람 보정 게이트의 핵심 계산을 고정한다(무선 FW QA #16).

여기서 지키는 것은 여섯 가지다.

  · **이항 pmf** — 합이 1, p=0/1 끝점도 정확하다.
  · **윌슨 구간** — #14 그대로 0/189 상한 2.0 %, 0/765 상한 0.5 %.
  · **alpha spending** — Lan-DeMets OBF·Pocock 곡선이 t=1 에서 한쪽 α=2.5 % 에 닿고
    단조 증가한다. 정확 이항 경계의 실제 누적 소비가 명목 곡선을 넘지 않는다.
  · **SPRT** — 로그 경계 ±log((1−β)/α) = ±4.595, LLR 기울기 log(p1/p0).
  · **정확 이항 DP** — 확률 합 100 %, 한 번만 보면 NAIVE=FIXED, 열람을 늘리면
    무보정 오탐이 3.75 % → 15.6 % 로 오른다. OBF·Pocock 은 경계 p=2 % 에서 α를 지킨다.
  · **always-valid e-value** — Ville 상한 E ≥ 40. 매 런(189회) 열람에도 경계 오탐이
    2.5 % 아래(2.50 %), 대신 증명·검출이 느리다.
  · **게이트** — 6방법 × 8기준 48칸 중 38칸, OBF·Pocock 8/8 GREEN.
"""

from __future__ import annotations

import math
from statistics import NormalDist

import numpy as np
import pytest

from experiments.wireless.day16 import gate as wgate
from experiments.wireless.day16 import sequential_gate as SG


@pytest.fixture(scope="module")
def report() -> dict:
    return SG.run()


# ────────────────────────────── 상수와 설정 ──────────────────────────────
def test_constants_are_the_ones_the_article_names() -> None:
    assert SG.RUN_S == 6.4447
    assert SG.THETA_OK == 2.0
    assert SG.Z95 == 1.96
    assert SG.ALPHA_SIDE == 0.025
    assert SG.Z_ALPHA == pytest.approx(NormalDist().inv_cdf(0.975), abs=1e-12)
    assert SG.LOOKS == (10, 20, 40, 80, 120, 189, 380, 765)
    assert SG.BATCH6 == (10, 20, 40, 80, 120, 189)
    assert SG.FIXED_N == 189 and SG.N_MAX == 765
    assert SG.AV_THRESHOLD == pytest.approx(40.0)
    assert SG.N_MAX * SG.RUN_S / 60.0 == pytest.approx(82.17, abs=0.02)


def test_binomial_pmf_sums_to_one_and_handles_edges() -> None:
    pmf = SG.binom_pmf(189, 0.02)
    assert len(pmf) == 190
    assert pmf.sum() == pytest.approx(1.0, abs=1e-12)
    assert pmf[0] == pytest.approx(0.98**189, rel=1e-9)
    zero = SG.binom_pmf(5, 0.0)
    assert zero[0] == 1.0 and zero.sum() == 1.0
    one = SG.binom_pmf(5, 1.0)
    assert one[5] == 1.0 and one.sum() == 1.0


def test_wilson_zero_failure_upper_bounds_and_vector_match() -> None:
    assert SG.wilson(0, 189)[1] == pytest.approx(1.992, abs=0.01)
    assert SG.wilson(0, 765)[1] == pytest.approx(0.4997, abs=0.002)
    assert SG.wilson(0, 0) == (0.0, 100.0)
    ks = np.array([0, 1, 4, 5])
    lo, hi = SG.wilson_vec(ks, 5)
    for k, a, b in zip(ks, lo, hi):
        s_lo, s_hi = SG.wilson(int(k), 5)
        assert a == pytest.approx(s_lo, abs=1e-9)
        assert b == pytest.approx(s_hi, abs=1e-9)


# ────────────────────────────── alpha spending ──────────────────────────────
def test_lan_demets_spending_hits_alpha_and_is_monotone() -> None:
    z = SG.Z_ALPHA
    assert SG.spending_cum("obf", 1.0) == pytest.approx(0.025, abs=1e-12)
    assert SG.spending_cum("pocock", 1.0) == pytest.approx(0.025, abs=1e-12)
    assert SG.spending_cum("obf", 0.0) == 0.0
    assert SG.spending_cum("obf", -0.5) == 0.0
    assert SG.spending_cum("obf", 0.25) == pytest.approx(
        1.0 - NormalDist().cdf(z / 0.5), abs=1e-12
    )
    assert SG.spending_cum("pocock", 0.5) == pytest.approx(
        0.025 * math.log(1.0 + (math.e - 1.0) * 0.5)
    )
    for spend in ("obf", "pocock"):
        vals = [SG.spending_cum(spend, t) for t in (0.1, 0.25, 0.5, 0.75, 1.0)]
        assert all(b >= a for a, b in zip(vals, vals[1:]))
        assert all(v <= 0.025 + 1e-12 for v in vals)
    with pytest.raises(ValueError):
        SG.spending_cum("bogus", 0.5)


def test_group_sequential_boundaries_are_exact_and_within_alpha() -> None:
    los, his, spent = SG.group_sequential_boundaries(SG.LOOKS, "obf")
    assert los == [-1, -1, -1, -1, -1, -1, 0, 7]
    assert his == [10, 12, 16, 15, 14, 14, 17, 24]
    plos, phis, pspent = SG.group_sequential_boundaries(SG.LOOKS, "pocock")
    assert plos == [-1, -1, -1, -1, -1, -1, 1, 7]
    assert phis == [4, 4, 5, 7, 8, 10, 16, 25]
    for spend, sp in (("obf", spent), ("pocock", pspent)):
        for n, (lo_s, hi_s, target) in zip(SG.LOOKS, sp):
            t = n / SG.LOOKS[-1]
            assert target == pytest.approx(100.0 * SG.spending_cum(spend, t), abs=1e-9)
            assert lo_s <= target + 1e-9
            assert hi_s <= target + 1e-9
        assert sp[-1][0] <= 2.5 + 1e-9 and sp[-1][1] <= 2.5 + 1e-9
        assert sp[-1][1] == pytest.approx(2.31 if spend == "obf" else 2.15, abs=0.01)


# ────────────────────────────── SPRT ──────────────────────────────
def test_sprt_log_thresholds_and_decision_surface() -> None:
    log_a, log_b, ln_r, ln_1r = SG.sprt_logs()
    assert log_a == pytest.approx(math.log(99.0), abs=1e-12)
    assert log_b == pytest.approx(-math.log(99.0), abs=1e-12)
    assert ln_r == pytest.approx(math.log(4.0), abs=1e-12)
    assert ln_1r == pytest.approx(math.log(0.98 / 0.995), abs=1e-12)
    decide = SG.decide_sprt()
    n = 380
    ks = np.arange(n + 1)
    pv, rf = decide(6, n, ks)
    assert pv.sum() == 1 and bool(pv[0])  # 0/380 → PROVEN
    assert rf.sum() == n + 1 - 8 and bool(rf[8]) and not rf[7]  # k ≥ 8 → REFUTED
    assert not (pv & rf).any()
    # 경계 p=2.0 %(H1)의 빌드는 결국 대부분 REFUTED 로 불린다
    r = SG.run_dp(SG.LOOKS, decide, 0.02)
    assert r["refuted"] > 80.0
    assert r["proven"] + r["refuted"] + r["undecided"] == pytest.approx(100.0, abs=1e-9)


# ────────────────────────────── 정확 이항 DP ──────────────────────────────
def test_dp_sums_to_100_and_one_look_equals_fixed() -> None:
    fixed = SG.run_dp((SG.FIXED_N,), SG.decide_fixed_wilson(), 0.02)
    naive1 = SG.run_dp((SG.FIXED_N,), SG.decide_naive(), 0.02)
    for key in ("proven", "refuted", "undecided", "mean_runs"):
        assert naive1[key] == pytest.approx(fixed[key], abs=1e-12)
    assert fixed["proven"] + fixed["refuted"] + fixed["undecided"] == pytest.approx(
        100.0, abs=1e-9
    )
    assert fixed["mean_runs"] == pytest.approx(189.0)
    assert fixed["refuted"] == pytest.approx(3.749, abs=0.01)
    assert fixed["undecided"] == pytest.approx(94.055, abs=0.02)


def test_uncorrected_peeking_inflates_false_block() -> None:
    one = SG.run_dp((189,), SG.decide_naive(), 0.02)["refuted"]
    eight = SG.run_dp(SG.LOOKS, SG.decide_naive(), 0.02)["refuted"]
    assert one == pytest.approx(3.75, abs=0.01)
    assert eight == pytest.approx(15.60, abs=0.02)
    rows = SG.peeking_cumulative(ps=(0.02,))["2"]
    ref = [row["refuted"] for row in rows]
    assert all(b >= a - 1e-9 for a, b in zip(ref, ref[1:]))
    assert ref[0] == pytest.approx(3.75, abs=0.01)
    assert ref[-1] == pytest.approx(15.60, abs=0.02)
    # 정상 0.5 % 빌드도 매 런 열람이면 4.4 % 차단된다
    dense = SG.peeking_dense(ps=(0.02, 0.005, 0.001))
    assert dense["0.5"][-1]["refuted"] == pytest.approx(4.4, abs=0.1)
    assert dense["2"][-1]["refuted"] == pytest.approx(27.0, abs=0.2)


def test_obf_and_pocock_keep_alpha_and_reach_the_decisions(report: dict) -> None:
    sc = report["scenarios"]
    for m in ("OBF", "POCOCK"):
        s2 = sc["S2"]["methods"][m]
        assert s2["refuted"] <= 2.5 + 1e-9
        assert s2["proven"] <= 2.5 + 1e-9
        assert s2["proven"] + s2["refuted"] + s2["undecided"] == pytest.approx(
            100.0, abs=1e-9
        )
        assert sc["S1"]["methods"][m]["proven"] >= 95.0
        assert sc["S0"]["methods"][m]["proven"] >= 99.9
        assert sc["S3"]["methods"][m]["refuted"] >= 99.0
        assert sc["S4"]["methods"][m]["refuted"] == pytest.approx(100.0, abs=0.01)
        assert sc["S1"]["methods"][m]["refuted"] <= 0.01
    assert sc["S2"]["methods"]["OBF"]["mean_runs"] == pytest.approx(764.04, abs=0.05)
    assert sc["S2"]["methods"]["POCOCK"]["mean_runs"] == pytest.approx(757.10, abs=0.05)
    # 평균 런 수 절감: OBF 50.3 %, Pocock 59.1 %
    obf_mean = sum(
        sc[s]["methods"]["OBF"]["mean_runs"] for s in SG.SCENARIO_ORDER
    ) / len(SG.SCENARIO_ORDER)
    assert 100.0 * (1.0 - obf_mean / SG.N_MAX) == pytest.approx(50.3, abs=0.1)
    # 189런 창(6배치)에서 경계 오탐: OBF 1.5 %, Pocock 2.2 %, 무보정 11.8 %
    w = report["sweeps"]["window189"]
    assert w["OBF"]["S2"]["refuted"] == pytest.approx(1.53, abs=0.02)
    assert w["NAIVE"]["S2"]["refuted"] == pytest.approx(11.77, abs=0.02)


def test_always_valid_e_value_holds_the_ville_bound(report: dict) -> None:
    sc = report["scenarios"]
    a2 = sc["S2"]["methods"]["ALWAYS"]
    assert a2["refuted"] == pytest.approx(0.183, abs=0.005)
    assert a2["proven"] == pytest.approx(0.445, abs=0.005)
    assert a2["refuted"] <= 2.5 and a2["proven"] <= 2.5
    # 매 런(189회) 열람에서도 경계 REFUTED 가 Ville 상한 2.5 % 에 딱 걸린다
    dense = report["sweeps"]["dense189"]["ALWAYS"]["S2"]["refuted"]
    assert dense <= 2.5 + 0.01
    assert dense == pytest.approx(2.50, abs=0.02)
    # 증명·검출이 느리다: 정상 0.5 % 70.7 %, 불량 5 % 84.2 %
    assert sc["S1"]["methods"]["ALWAYS"]["proven"] == pytest.approx(70.66, abs=0.05)
    assert sc["S3"]["methods"]["ALWAYS"]["refuted"] == pytest.approx(84.21, abs=0.05)
    # E-value: 좋은 쪽 0/765 는 문턱(40)을 넘고, 나쁜 쪽 765/765 는 압도적으로 넘는다
    thr = math.log(SG.AV_THRESHOLD)
    good = SG.beta_mixture_log_e(SG.LOOKS, SG.THETA_OK, "good")[-1]
    bad = SG.beta_mixture_log_e(SG.LOOKS, SG.THETA_OK, "bad")[-1]
    assert good[0] > good[1] > thr > good[5]  # n=765: k ≤ 4 만 문턱을 넘는다
    assert good[4] >= thr and good[5] < thr
    assert bad[0] < thr < bad[765]
    assert int(np.sum(good >= thr)) == 5  # n=765: k ≤ 4 → PROVEN
    assert int(np.sum(bad >= thr)) == 765 - 33 + 1  # n=765: k ≥ 33 → REFUTED
    assert thr == pytest.approx(math.log(1.0 / SG.ALPHA_SIDE))


# ────────────────────────────── 게이트 ──────────────────────────────
def test_gate_scores_38_of_48_with_obf_and_pocock_green(report: dict) -> None:
    ev = wgate.evaluate(report)
    assert ev["total_cells"] == 48
    assert ev["green_cells"] == 38
    assert ev["green"] == ["OBF", "POCOCK"]
    rows = ev["rows"]
    assert len(wgate.CRITERIA) == 8
    assert len(SG.METHODS) == 6
    passed = {m: rows[m]["passed"] for m in SG.METHODS}
    assert passed == {
        "FIXED": 5,
        "NAIVE": 6,
        "OBF": 8,
        "POCOCK": 8,
        "SPRT": 5,
        "ALWAYS": 6,
    }
    assert rows["FIXED"]["red"] == ["alpha_block", "decision", "undecided"]
    assert rows["NAIVE"]["red"] == ["alpha_block", "alpha_prove"]
    assert rows["SPRT"]["red"] == ["alpha_block", "decision", "undecided"]
    assert rows["ALWAYS"]["red"] == ["decision", "undecided"]
    # 참고 행: 고정 765 단일 열람 6/8 — 경계 오탐 3.8 %, 절감 0 %
    ref = rows["FIXED765"]
    assert ref.get("reference") is True and ref["passed"] == 6
    assert ref["red"] == ["alpha_block", "savings"]
    assert ref["metrics"]["alpha_block"] == pytest.approx(3.77, abs=0.01)
    assert ref["metrics"]["savings"] == pytest.approx(0.0, abs=1e-9)
    assert rows["OBF"]["metrics"]["alpha_block"] == pytest.approx(2.31, abs=0.01)
    assert rows["POCOCK"]["metrics"]["alpha_block"] == pytest.approx(2.15, abs=0.01)
    assert rows["NAIVE"]["metrics"]["alpha_block"] == pytest.approx(15.60, abs=0.01)
    # 텍스트 리포트에 GREEN 방법과 38/48 이 그대로 찍힌다
    text = wgate.render_text(ev, report)
    assert "GREEN: OBF, POCOCK · 6방법 38/48칸 통과" in text
    assert "실행 환경: Linux x86_64 · 4 vCPU" in text or "vCPU" in text
