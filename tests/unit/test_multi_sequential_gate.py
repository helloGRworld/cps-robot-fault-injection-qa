"""다중 메트릭 × 순차 검정 보정 게이트의 핵심 계산을 고정한다(무선 FW QA #17).

여기서 지키는 것은 여섯 가지다.

  · **상수와 경계 k** — #16 과 같은 8개 배치(10~765런), 한쪽 α=2.5 %, 무보정 k 경계
    (765런 k≥24)와 이항 꼬리표 P(K ≥ k) 가 정확하다.
  · **alpha spending 과 정확 이항 정수 경계** — OBF·Pocock 소비 곡선 위에서 레벨 L 의
    상단 경계 hi(L) 를 DP 로 만들고, 누적 기각 확률(exact_cross)이 명목 레벨을 넘지 않는다.
    M=12 Bonferroni α/12 의 OBF 경계 [10,12,16,20,21,20,22,28] · Pocock [4,5,7,8,10,13,18,29].
  · **공통 충격 상관 모형** — Q = ρp/(1−p+ρp) 로 지표 쌍의 피어슨 상관이 정확히 ρ,
    고유 실패율 e=(p−Q)/(1−Q). 몬테카를로 표본상 상관도 ρ≈0.5 로 나온다.
  · **규칙별 기각 마스크** — SINGLE 은 마지막 열람에서만, NAIVE 는 지표마다 k 경계,
    BONF ⊂ HOLM ⊂ BH(같은 열람에서 보정이 약할수록 더 많이 기각) 순서가 지켜진다.
  · **정확 이항 DP 검산** — M=1, ρ=0 에서 SINGLE q=2.259 % → FWER(M=12)=23.98 %,
    NAIVE q=7.654 % → 61.54 %, BONF_OBF q=0.203 % → 2.41 % — 시뮬레이션 23.8/61.5/2.4 % 와 맞는다.
  · **게이트** — 5규칙 × 8기준 40칸, 보정 세 규칙(BONF_OBF·HOLM_OBF·BH_POCOCK) 8/8 GREEN.
    SINGLE 은 5/8(α edge·budget·savings 빨강), 판정은 표시값(소수 첫째 자리)으로 한다.
"""

from __future__ import annotations

import numpy as np
import pytest

from experiments.wireless.day17 import gate as mgate
from experiments.wireless.day17 import multi_sequential_gate as SG


# ────────────────────────────── 상수와 무보정 경계 ──────────────────────────────
def test_constants_are_the_ones_the_article_names() -> None:
    assert SG.RUN_S == 6.4447
    assert SG.THETA_OK == 2.0
    assert SG.ALPHA_SIDE == 0.025
    assert SG.LOOKS == (10, 20, 40, 80, 120, 189, 380, 765)
    assert SG.N_MAX == 765 and SG.NORMAL_P == 0.005
    assert SG.M_SWEEP == (1, 4, 6, 8, 12) and SG.M_FULL == 12
    assert SG.RHOS == (0.0, 0.5)
    assert SG.SEED_BASE == 20261221 and SG.REPS_DEFAULT == 60000
    assert len(SG.METRIC_NAMES) == 12
    assert SG.METHODS == ("SINGLE", "NAIVE", "BONF_OBF", "HOLM_OBF", "BH_POCOCK")
    assert SG.EXTRA_METHODS == ("BONF_POCOCK", "HOLM_POCOCK", "BH_OBF")
    assert SG.BAD_INDEX == {0: (), 1: (3,), 3: (1, 2, 3)}
    assert SG.N_MAX * SG.RUN_S / 60.0 == pytest.approx(82.17, abs=0.02)
    assert SG.METHOD_ERROR["BH_POCOCK"] == "FDR"
    assert (
        SG.METHOD_ERROR["BONF_OBF"] == "FWER" and SG.METHOD_ERROR["HOLM_OBF"] == "FWER"
    )


def test_binomial_pmf_and_uncorrected_k_boundaries() -> None:
    pmf = SG.binom_pmf(189, 0.02)
    assert len(pmf) == 190
    assert pmf.sum() == pytest.approx(1.0, abs=1e-12)
    assert pmf[0] == pytest.approx(0.98**189, rel=1e-9)
    zero = SG.binom_pmf(5, 0.0)
    assert zero[0] == 1.0 and zero.sum() == 1.0
    one = SG.binom_pmf(5, 1.0)
    assert one[5] == 1.0 and one.sum() == 1.0
    # 무보정 k 경계: 한쪽 α=2.5 % 를 넘는 가장 작은 k (765런은 k≥24)
    assert SG.KCRIT == {10: 2, 20: 3, 40: 4, 80: 5, 120: 7, 189: 9, 380: 14, 765: 24}
    assert SG.KCRIT_SINGLE == 24
    tail = SG.TAILS[765]
    assert tail[23] > SG.ALPHA_SIDE >= tail[24]
    assert 100.0 * tail[24] == pytest.approx(2.2587, abs=0.001)


# ────────────────────────────── alpha spending 과 정확 이항 경계 ──────────────
def test_spending_cum_hits_level_and_is_monotone() -> None:
    from statistics import NormalDist

    z = NormalDist().inv_cdf(1.0 - SG.ALPHA_SIDE)
    assert SG.spending_cum("obf", 1.0) == pytest.approx(0.025, abs=1e-12)
    assert SG.spending_cum("pocock", 1.0) == pytest.approx(0.025, abs=1e-12)
    assert SG.spending_cum("obf", 0.0) == 0.0 and SG.spending_cum("obf", -0.5) == 0.0
    assert SG.spending_cum("obf", 0.25) == pytest.approx(
        1.0 - NormalDist().cdf(z / 0.5), abs=1e-12
    )
    assert SG.spending_cum("pocock", 0.5) == pytest.approx(
        0.025 * np.log(1.0 + (np.e - 1.0) * 0.5)
    )
    for spend in ("obf", "pocock"):
        vals = [SG.spending_cum(spend, t) for t in (0.1, 0.25, 0.5, 0.75, 1.0)]
        assert all(b >= a for a, b in zip(vals, vals[1:]))
        assert all(v <= 0.025 + 1e-12 for v in vals)
    with pytest.raises(ValueError):
        SG.spending_cum("bogus", 0.5)


def test_boundary_table_is_exact_and_within_level() -> None:
    bonf_obf = SG.boundary_table("obf", SG.ALPHA_SIDE / 12)
    bonf_poc = SG.boundary_table("pocock", SG.ALPHA_SIDE / 12)
    assert bonf_obf["hi"] == [10, 12, 16, 20, 21, 20, 22, 28]
    assert bonf_poc["hi"] == [4, 5, 7, 8, 10, 13, 18, 29]
    assert bonf_obf["exact_cross"] == pytest.approx(0.2029, abs=0.002)
    assert bonf_poc["exact_cross"] == pytest.approx(0.2023, abs=0.002)
    # L=α (M=1) 은 #16 의 OBF·Pocock 경계와 같은 값이어야 한다
    assert SG.boundary_table("obf", SG.ALPHA_SIDE)["hi"] == [
        10,
        12,
        16,
        15,
        14,
        14,
        17,
        24,
    ]
    assert SG.boundary_table("pocock", SG.ALPHA_SIDE)["hi"] == [
        4,
        4,
        5,
        7,
        8,
        10,
        16,
        25,
    ]
    assert SG.boundary_table("obf", SG.ALPHA_SIDE)["exact_cross"] == pytest.approx(
        2.3145, abs=0.002
    )
    assert SG.boundary_table("pocock", SG.ALPHA_SIDE)["exact_cross"] == pytest.approx(
        2.1468, abs=0.002
    )
    # 어떤 레벨이든 실제 누적 기각 확률과 단계별 소비가 명목 예산 안에 있어야 한다
    for kind in ("obf", "pocock"):
        for level in (SG.ALPHA_SIDE / 12, SG.ALPHA_SIDE / 4, SG.ALPHA_SIDE):
            b = SG.boundary_table(kind, level)
            assert b["exact_cross"] <= 100.0 * level + 1e-9
            assert all(s <= t + 1e-9 for s, t in zip(b["spent"], b["target"]))
            assert all(b2 >= b1 - 1e-12 for b1, b2 in zip(b["spent"], b["spent"][1:]))
            assert b["spent"][-1] == pytest.approx(b["exact_cross"], abs=1e-9)
            assert all(hi <= n + 1 for hi, n in zip(b["hi"], SG.LOOKS))
    # 캐시는 같은 레벨이면 같은 표를 돌려준다
    assert SG.boundary_table("obf", SG.ALPHA_SIDE / 12) == bonf_obf


# ────────────────────────────── 상관 모형과 몬테카를로 ──────────────────────────────
def test_shock_params_make_pairwise_correlation_exact() -> None:
    assert SG.shock_params(0.0, 0.02) == (0.0, 0.02)
    Q, e = SG.shock_params(0.5, 0.02)
    assert Q == pytest.approx(0.01 / 0.99, abs=1e-12)
    assert e == pytest.approx(0.01, abs=1e-12)
    # Q + (1−Q)·e = p, 그리고 쌍 상관 Q(1−Q)(1−e)²/(p(1−p)) = ρ
    assert Q + (1.0 - Q) * e == pytest.approx(0.02, abs=1e-12)
    assert Q * (1.0 - Q) * (1.0 - e) ** 2 / (0.02 * 0.98) == pytest.approx(
        0.5, abs=1e-12
    )
    for rho in (0.25, 0.5, 0.75):
        Q, e = SG.shock_params(rho, 0.02)
        assert Q * (1.0 - Q) * (1.0 - e) ** 2 / (0.02 * 0.98) == pytest.approx(
            rho, abs=1e-12
        )


def test_simulate_counts_correlation_and_cumulative_counts() -> None:
    reps = 6000
    for rho, lo, hi in ((0.5, 0.46, 0.54), (0.0, -0.05, 0.05)):
        hist = SG.simulate_counts(SG.scenario_groups("S4"), rho, reps, SG._rng(321))
        assert len(hist) == len(SG.LOOKS)
        assert all(h.shape == (reps, SG.M_FULL) for h in hist)
        # 누적 실패 수는 열람마다 늘어난다
        for prev, cur in zip(hist, hist[1:]):
            assert bool((cur >= prev).all())
        corr = SG.empirical_corr(hist[-1], (1, 2, 3))  # S4 불량 3개(지터·드롭·재전송)
        assert lo <= corr <= hi
        # 마지막 열람의 평균 실패율은 심은 값(정상 0.5 %, 불량 5 %) 근처다
        K = hist[-1].astype(float) / SG.N_MAX
        assert K[:, 0].mean() == pytest.approx(0.005, abs=0.002)
        assert K[:, 1].mean() == pytest.approx(0.05, abs=0.004)


# ────────────────────────────── 규칙별 기각 마스크 ──────────────────────────────
def test_reject_mask_rules_and_correction_ordering() -> None:
    M = 12
    n_last = SG.N_MAX
    # SINGLE 은 마지막 열람에서만 k≥24, 그 전 열람은 아무리 커도 기각하지 않는다
    big = np.full((3, M), 999, dtype=np.int32)
    for i in range(len(SG.LOOKS) - 1):
        assert not SG.reject_mask("SINGLE", M, i, SG.LOOKS[i], big).any()
    assert SG.reject_mask("SINGLE", M, len(SG.LOOKS) - 1, n_last, big).all()
    # NAIVE 는 지표마다 k 경계: 23은 통과, 24는 기각(765런)
    K = np.full((2, M), 23, dtype=np.int32)
    K[1, 3] = 24
    mask = SG.reject_mask("NAIVE", M, len(SG.LOOKS) - 1, n_last, K)
    assert bool(mask[1, 3]) and int(mask.sum()) == 1 and not mask[0].any()

    # 보정: 마지막 열람 BONF×OBF 경계 k≥28, BONF×Pocock k≥29
    K = np.zeros((3, M), dtype=np.int32)
    K[0] = 27  # BONF 아무것도 아님 (27 < 28)
    K[1] = 28  # BONF×OBF 는 기각, BONF×Pocock 은 못 넘음 (28 < 29)
    K[2] = 29  # 둘 다 기각
    i_last = len(SG.LOOKS) - 1
    assert not SG.reject_mask("BONF_OBF", M, i_last, n_last, K[:1]).any()
    assert SG.reject_mask("BONF_OBF", M, i_last, n_last, K[1:2]).all()
    assert not SG.reject_mask("BONF_POCOCK", M, i_last, n_last, K[1:2]).any()
    assert SG.reject_mask("BONF_POCOCK", M, i_last, n_last, K[2:3]).all()

    # Holm step-down: 1순위(α/12)를 넘은 지표만큼 다음 순위(α/11 …) 경계를 차례로 본다
    K = np.zeros((1, M), dtype=np.int32)
    K[0, :3] = 30  # 3개가 30
    holm = SG.reject_mask("HOLM_OBF", M, i_last, n_last, K)
    assert int(holm.sum()) == 3
    # BH: j번째 순위를 j·α/M 경계와 비교 — [28, 27, 0…] 이면 j=1(29)·j=2(28) 모두 못 넘어 0개.
    # 같은 표본에서 HOLM×OBF 는 1순위 α/12 경계 28 을 넘은 하나를 기각한다.
    K = np.zeros((1, M), dtype=np.int32)
    K[0, 0], K[0, 1] = 28, 27
    assert int(SG.reject_mask("BH_POCOCK", M, i_last, n_last, K).sum()) == 0
    assert int(SG.reject_mask("HOLM_OBF", M, i_last, n_last, K).sum()) == 1
    # 같은 표본에서 Bonferroni ⊂ Holm (같은 OBF 소비 곡선, 레벨만 α/(M−j+1) 로 넓어진다).
    # BH 가 k개를 기각하면 그것은 K 가 가장 큰 k개 지표다.
    rng = SG._rng(77)
    K = rng.binomial(SG.N_MAX, 0.02, size=(400, M)).astype(np.int32)
    for i in (5, i_last):
        n = SG.LOOKS[i]
        b = SG.reject_mask("BONF_OBF", M, i, n, K)
        h = SG.reject_mask("HOLM_OBF", M, i, n, K)
        assert bool((h >= b).all())
        assert int(h.sum()) >= int(b.sum())
        bh = SG.reject_mask("BH_POCOCK", M, i, n, K)
        k = int(bh.sum(axis=1).max())
        if k:
            order = np.argsort(-K, axis=1)
            top = np.zeros_like(bh)
            np.put_along_axis(top, order[:, :k], True, axis=1)
            assert bool((bh <= top).all())


# ────────────────────────────── 정확 이항 DP 검산 ──────────────────────────────
def test_exact_dp_and_analytic_fwer_match_the_simulation() -> None:
    an = SG.analytic_checks()
    assert an["SINGLE"]["q_pct"] == pytest.approx(2.2587, abs=0.001)
    assert an["SINGLE"]["fwer_by_M"]["1"] == pytest.approx(2.2587, abs=0.002)
    assert an["SINGLE"]["fwer_by_M"]["12"] == pytest.approx(23.98, abs=0.01)
    assert an["NAIVE"]["q_pct"] == pytest.approx(7.6536, abs=0.001)
    assert an["NAIVE"]["fwer_by_M"]["12"] == pytest.approx(61.54, abs=0.01)
    assert an["BONF_OBF"]["q_pct_by_M"]["12"] == pytest.approx(0.2029, abs=0.002)
    assert an["BONF_OBF"]["fwer_by_M"]["12"] == pytest.approx(2.41, abs=0.01)
    assert an["BONF_OBF"]["fwer_by_M"]["4"] == pytest.approx(1.56, abs=0.01)
    # M=1 정확 DP: 한 번만 보는 SINGLE 은 765런 고정, NAIVE 는 8배치 경계로 조금 일찍 멈춘다
    single = SG.exact_dp_single("SINGLE", 0.02)
    naive = SG.exact_dp_single("NAIVE", 0.02)
    bonf = SG.exact_dp_single("BONF_OBF", 0.02)
    assert single["p_any"] == pytest.approx(2.2587, abs=0.001)
    assert single["mean_runs"] == pytest.approx(765.0, abs=1e-9)
    assert naive["p_any"] == pytest.approx(7.6536, abs=0.001)
    assert naive["mean_runs"] == pytest.approx(724.73, abs=0.05)
    assert bonf["p_any"] == pytest.approx(
        SG.boundary_table("obf", SG.ALPHA_SIDE)["exact_cross"], abs=1e-9
    )
    assert bonf["mean_runs"] == pytest.approx(764.22, abs=0.05)
    # p=0 이면 아무도 기각하지 못하고 765런을 꽉 채운다
    zero = SG.exact_dp_single("NAIVE", 0.0)
    assert zero["p_any"] == 0.0 and zero["mean_runs"] == 765.0


def test_evaluate_method_stops_at_first_rejection() -> None:
    reps = 4000
    # S1: 경계(전 지표 2 %) M=12, ρ=0 — SINGLE 23.8 % · 무보정 61.5 % · BONF_OBF 2.4 %
    hist = SG.simulate_counts(SG.scenario_groups("S1"), 0.0, reps, SG._rng(55))
    null_mask = np.ones(SG.M_FULL, dtype=bool)
    bad_mask = np.zeros(SG.M_FULL, dtype=bool)
    single = SG.evaluate_method(hist, 12, "SINGLE", null_mask, bad_mask)
    naive = SG.evaluate_method(hist, 12, "NAIVE", null_mask, bad_mask)
    bonf = SG.evaluate_method(hist, 12, "BONF_OBF", null_mask, bad_mask)
    assert single["mean_runs"] == 765.0 and single["fwer"] == pytest.approx(
        single["p_any"], abs=1e-9
    )
    assert single["fwer"] == pytest.approx(23.8, abs=3.0)
    assert naive["fwer"] == pytest.approx(61.5, abs=3.5)
    assert naive["mean_runs"] < 450.0
    assert bonf["fwer"] <= 4.0
    assert single["power_any"] is None and single["fdr"] == pytest.approx(
        single["fwer"], abs=1e-6
    )
    # S2: 1개 지표(재전송률) 5 % 불량 — 검출력 96.9 %, FWER·FDR 0
    hist2 = SG.simulate_counts(SG.scenario_groups("S2"), 0.0, reps, SG._rng(56))
    bm = np.zeros(SG.M_FULL, dtype=bool)
    bm[3] = True
    p2 = SG.evaluate_method(hist2, 12, "BONF_OBF", ~bm, bm)
    assert p2["power_any"] == pytest.approx(96.9, abs=2.0)
    assert p2["fwer"] <= 2.5 and p2["fdr"] <= 1.0 and p2["mean_runs"] < 765.0


# ────────────────────────────── 게이트 ──────────────────────────────
def _fake_report() -> dict:
    """게이트 계산용 최소 리포트 — 모든 규칙이 8/8 이 되도록 값을 채운다."""
    grid = {}
    for M in SG.M_SWEEP:
        for rho in ("0", "0.5"):
            grid[f"M{M}_rho{rho}"] = {}
            for scn in ("S0", "S1", "S2", "S3", "S4", "S5"):
                methods = {}
                for m in SG.ALL_METHODS:
                    mean_runs = 765.0 * 0.70
                    methods[m] = dict(
                        fwer=2.0 if scn == "S1" else 0.0,
                        fdr=0.0,
                        power_any=None if scn in ("S0", "S1") else 99.0,
                        mean_runs=mean_runs,
                        mean_min=mean_runs * SG.RUN_S / 60.0,
                    )
                grid[f"M{M}_rho{rho}"][scn] = dict(
                    M=M, rho=float(rho), scn=scn, methods=methods
                )
    return dict(
        grid=grid,
        reps=1234,
        seed_base=1,
        env=dict(system="Linux", machine="x86_64", cpu=4, python="3.12", numpy="2.5.4"),
        scenarios={k: dict(v) for k, v in SG.SCENARIOS.items()},
        analytic=SG.analytic_checks(),
        rhos=list(SG.RHOS),
        methods=list(SG.ALL_METHODS),
    )


def test_gate_criteria_directions_and_recommended_rules() -> None:
    ev = mgate.evaluate(_fake_report())
    assert len(mgate.CRITERIA) == 8 and len(mgate.CRIT_KEYS) == 8
    assert mgate.RECOMMENDED == ("BONF_OBF", "HOLM_OBF", "BH_POCOCK")
    assert ev["total_cells"] == 40 and ev["green_cells"] == 40
    assert ev["green"] == list(SG.METHODS) and ev["ref_green"] == list(SG.EXTRA_METHODS)
    rows = ev["rows"]
    assert all(rows[m]["passed"] == 8 for m in SG.ALL_METHODS)
    assert (
        rows["BONF_POCOCK"]["reference"] is True
        and rows["BONF_OBF"]["reference"] is False
    )
    # SINGLE: 경계 23.8 % · 82.2분 · 절감 0 % → 5/8, 빨간 칸 셋
    rep = _fake_report()
    for M in SG.M_SWEEP:
        for rho in ("0", "0.5"):
            for scn in ("S0", "S1", "S2", "S3", "S4", "S5"):
                g = rep["grid"][f"M{M}_rho{rho}"][scn]["methods"]["SINGLE"]
                g["mean_runs"] = 765.0
                g["mean_min"] = 82.2
                if scn == "S1":
                    g["fwer"] = 23.8
                    g["fdr"] = 23.8
    ev2 = mgate.evaluate(rep)
    single = ev2["rows"]["SINGLE"]
    assert single["passed"] == 5
    assert single["red"] == ["alpha_edge", "budget", "savings"]
    assert ev2["green"] == ["NAIVE", "BONF_OBF", "HOLM_OBF", "BH_POCOCK"]
    assert ev2["green_cells"] == 37
    met = single["metrics"]
    assert met["alpha_edge"] == pytest.approx(23.8) and met["savings"] == pytest.approx(
        0.0
    )
    # 판정은 표시값(소수 첫째 자리)으로: 94.96 % → 95.0 통과, 94.94 % → 94.9 빨강
    rep3 = _fake_report()
    rep3["grid"]["M12_rho0"]["S2"]["methods"]["BH_POCOCK"]["power_any"] = 94.96
    assert mgate.evaluate(rep3)["rows"]["BH_POCOCK"]["passed"] == 8
    rep3["grid"]["M12_rho0"]["S2"]["methods"]["BH_POCOCK"]["power_any"] = 94.94
    ev3 = mgate.evaluate(rep3)
    assert ev3["rows"]["BH_POCOCK"]["passed"] == 7
    assert ev3["rows"]["BH_POCOCK"]["red"] == ["power_5"]
    # 텍스트 리포트에 기준 8개·GREEN 규칙·통과 칸 수가 찍힌다
    text = mgate.render_text(ev, _fake_report())
    assert "무선 FW QA #17" in text and "실행 환경: Linux" in text
    assert "GREEN: SINGLE, NAIVE, BONF_OBF, HOLM_OBF, BH_POCOCK" in text
    assert (
        "5규칙 40/40칸 통과" in text
        and "참고 3규칙 GREEN: BONF_POCOCK, HOLM_POCOCK, BH_OBF" in text
    )
    text2 = mgate.render_text(ev2, rep)
    assert "GREEN: NAIVE, BONF_OBF, HOLM_OBF, BH_POCOCK" in text2
    assert "5규칙 37/40칸 통과" in text2 and "SINGLE: 5/8" in text2
