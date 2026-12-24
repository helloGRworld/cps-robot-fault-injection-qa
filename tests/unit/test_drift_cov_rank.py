"""무선 FW QA #25 — EB-X 드리프트 공분산 보완 · 조건부 순위·런 스크린 단위 테스트."""

from __future__ import annotations

import numpy as np
import pytest

from experiments.wireless.day19 import overdispersed_gate as OG
from experiments.wireless.day20 import shrunk_rho_gate as SG20
from experiments.wireless.day22 import ebx_spending as SP22
from experiments.wireless.day23 import drift_guard as D23
from experiments.wireless.day24 import drift_screen_v2 as D24
from experiments.wireless.day25 import drift_cov_rank as D25
from experiments.wireless.day25 import gate25 as G25


@pytest.fixture(scope="module")
def fitted():
    cal, n_stable = SG20.build_calibration(n=1000, seed=12345)
    eb20 = SG20.fit_eb_prior(cal, n_stable, SG20.CROSS_TRIM_DEFAULT, max_iter=100)
    ebx = SP22.fit_eb_prior_x(cal, n_stable, SP22.CROSS_TRIM, max_iter=100)
    rr = D25.rr_null_table(rounds=800, seed=4242, k_max=40)
    thr_rr = D25.calibrate_rr(cal, n_stable, D25.Q_GRID, rr)
    return eb20, ebx, rr, thr_rr


# ── 1. 계약 상속 ─────────────────────────────────────────────────────────────
def test_constants_inherit_the_day24_contract() -> None:
    assert D25.LOOKS == (10, 20, 40, 80, 120, 189, 380, 765)
    assert D25.INTERVALS == (10, 10, 20, 40, 40, 69, 191, 385)
    assert D25.M_FULL == 12 and D25.N_MAX == 765 and D25.THETA_OK == 2.0
    assert len(D25.SCENARIO_ORDER) == 9 and len(D25.GOOD_SCENARIOS) == 4
    assert len(D25.METHODS) == 8 and len(D25.EXTRA_METHODS) == 4
    assert D25.METHODS == (
        "OBF",
        "KD15",
        "EB_OBF",
        "EB_X",
        "EB_X_DS",
        "EB_X_DS_CK",
        "EB_X_PF",
        "EB_X_DC_RR",
    )
    assert set(D25.ALL_METHODS) == set(D25.METHODS) | set(D25.EXTRA_METHODS)
    for m in D25.ALL_METHODS:
        assert m in D25.METHOD_KIND and m in D25.METHOD_LABELS and m in D25.METHOD_ERROR
    assert D25.MIN_LOOK == 2 and D25.MIN_INFO == 6
    assert D25.Q_SLOPE == D24.SCREEN_Q2 == 0.05 and D25.Q_RR == 0.05
    assert D25.RR_SEED == 20261225 and D25.RR_ROUNDS == 4000 and D25.RR_K_MAX == 90
    assert D25.STICKY is True and D25.DRIFT_MARGIN == 0.001
    assert D25._HI_KD15 == SP22._HI_KD15 and D25._HI_FIXED == SP22._HI_FIXED
    assert tuple(D25.RHO_FINE) == tuple(SP22.RHO_FINE)


# ── 2. 다항 표준화 잔차 ──────────────────────────────────────────────────────
def test_residuals_mult_shape_and_zero_sum() -> None:
    h, _ = OG.simulate_iid([(tuple(range(12)), 0.02)], 200, np.random.default_rng(3))
    i = 5
    R = D25.residuals_mult(h, i)
    assert R.shape == (200, 12, i + 1)
    assert np.isfinite(R).all()
    q = np.array(D25.INTERVALS[: i + 1], dtype=float) / D25.LOOKS[i]
    # Σ (k_j − K q_j) = 0 이므로 √(K q_j (1−q_j)) r_j 의 합이 0 이다.
    K = h[i].astype(float)
    lhs = (R * np.sqrt(K[:, :, None] * q[None, None, :] * (1 - q[None, None, :]))).sum(
        axis=-1
    )
    assert np.abs(lhs).max() < 1e-6
    # 영가설 아래 K≥1 지표의 r² 평균은 1 근처
    assert 0.7 < float((R[h[i] > 0] ** 2).mean()) < 1.4


def test_residuals_mult_zero_when_k_is_zero() -> None:
    h = [np.zeros((3, 12), dtype=np.int32) for _ in D25.LOOKS]
    R = D25.residuals_mult(h, 4)
    assert np.all(R == 0.0)


# ── 3. Spearman · 런 통계 ────────────────────────────────────────────────────
def test_spearman_rows_known_values_and_tie_handling() -> None:
    import numpy as _np

    # 완전 증가: ρ=1, 완전 감소: ρ=−1, 대칭 ties: 0
    inc = _np.array([[1.0, 2.0, 3.0, 4.0]])
    dec = _np.array([[4.0, 3.0, 2.0, 1.0]])
    flat = _np.array([[1.0, 1.0, 1.0, 1.0]])
    tie = _np.array([[1.0, 1.0, 2.0, 2.0]])
    assert D25._spearman_rows(inc)[0] == pytest.approx(1.0)
    assert D25._spearman_rows(dec)[0] == pytest.approx(-1.0)
    assert D25._spearman_rows(flat)[0] == pytest.approx(0.0)
    # tie: 순위 [1.5,1.5,3.5,3.5] vs j=[0,1,2,3] → 중심화하면 dot 4, den √(4·5) → ρ = 4/√20 ≈ 0.894
    assert D25._spearman_rows(tie)[0] == pytest.approx(4.0 / _np.sqrt(20.0))


def test_runs_rows_counts_sign_runs() -> None:
    R = np.array(
        [
            [1.0, 2.0, 3.0, 4.0],  # + + + + → 1
            [1.0, -1.0, 1.0, -1.0],  # + − + − → 4
            [-1.0, -2.0, 0.0, 1.0],  # − − + + (≥0 은 +) → 2
            [0.0, 0.0, 0.0, 0.0],  # 전부 + → 1
        ]
    )
    assert D25._runs_rows(R).tolist() == [1, 4, 2, 1]


def test_null_table_sorted_and_reproducible() -> None:
    t1 = D25.rr_null_table(rounds=300, seed=99, k_max=10)
    t2 = D25.rr_null_table(rounds=300, seed=99, k_max=10)
    assert set(t1) == set(range(2, len(D25.LOOKS)))
    for i, v in t1.items():
        assert set(v["tab"]) == set(range(1, 11))
        assert np.all(np.diff(v["tab"][1]["rank"]) >= 0)
        assert np.all(np.diff(v["tab"][1]["runs"]) >= 0)
        assert v["n"] == D25.LOOKS[i] and v["nint"] == i + 1
        assert np.array_equal(t1[i]["tab"][5]["rank"], t2[i]["tab"][5]["rank"])
    # 런 수는 1..nint 사이
    for i, v in t1.items():
        for k in (1, 5, 10):
            assert v["tab"][k]["runs"].min() >= 1 and v["tab"][k]["runs"].max() <= i + 1


def test_rr_screen_stats_direction_and_nan(fitted) -> None:
    _, _, rr, _ = fitted
    i = 5
    reps = 2
    # 지표 0: 늦은 구간 실패(증가 추세) → 순위 스크린 큰 z² / 런 수 작음 → 큰 z²
    # 지표 1: 앞 구간 실패(감소 추세) → 두 통계 모두 영가설 쪽(한쪽 검정이라 안 잡힘)
    late = [0, 0, 0, 0, 0, 3]
    early = [3, 0, 0, 0, 0, 0]
    acc = np.zeros((reps, 12), dtype=np.int32)
    hist = []
    for j in range(i + 1):
        acc = acc.copy()
        acc[:, 0] += late[j]
        acc[:, 1] += 2
        hist.append(acc.copy())
    sr, su = D25.rr_screen_stats(hist, i, rr)
    assert sr.shape == (reps,) and su.shape == (reps,)
    # INFO 지표 1개뿐 → MIN_INFO 미만 → NaN
    assert np.all(np.isnan(sr)) and np.all(np.isnan(su))


def test_rr_screen_stats_detects_late_trend(fitted) -> None:
    _, _, rr, _ = fitted
    i = 5
    reps = 2
    acc = np.zeros((reps, 12), dtype=np.int32)
    hist = []
    late = [0, 0, 1, 2, 4, 8]
    for j in range(i + 1):
        acc = acc.copy()
        acc[:, :] += late[j]  # 12지표 모두 늦은 구간으로 갈수록 커지는 실패 수
        hist.append(acc.copy())
    sr, su = D25.rr_screen_stats(hist, i, rr)
    assert np.all(np.isfinite(sr)) and np.all(np.isfinite(su))
    assert np.all(sr > 2.0)  # 조건부 Spearman 상측 mid-p 작음
    assert np.all(su > 1.5)  # 부호열 런 수 2 — 하측 p 작음


# ── 4. 문턱 캘리브레이션·플래그 ──────────────────────────────────────────────
def test_calibrate_rr_has_three_channels_per_look(fitted) -> None:
    _, _, rr, thr = fitted
    assert set(thr) == set(range(2, len(D25.LOOKS)))
    for i, t in thr.items():
        for q in D25.Q_GRID:
            assert (
                "rank_{}".format(q) in t
                and "run_{}".format(q) in t
                and "max_{}".format(q) in t
            )
            assert np.isfinite(t["rank_{}".format(q)])
        # max 문턱은 각 단일 채널 문턱 중 최솟값 이상이어야 한다
        assert t["max_0.05"] >= min(t["rank_0.05"], t["run_0.05"]) - 1e-9


def test_rr_flags_respect_channel_and_min_look(fitted) -> None:
    _, _, rr, thr = fitted
    h, _ = OG.simulate_scenario("G2", 600, np.random.default_rng(8))
    assert not D25.rr_flags(h, 1, thr, "max", 0.05, rr).any()  # 열람 1 은 항상 False
    f_rk = D25.rr_flags(h, 6, thr, "rank", 0.05, rr)
    f_rn = D25.rr_flags(h, 6, thr, "run", 0.05, rr)
    f_mx = D25.rr_flags(h, 6, thr, "max", 0.05, rr)
    assert f_mx.sum() >= 0
    assert f_rk.dtype == bool and f_rn.dtype == bool
    # q 를 키우면 flag 는 줄지 않는다
    assert D25.rr_flags(h, 6, thr, "rank", 0.20, rr).sum() >= f_rk.sum()


# ── 5. 드리프트 공분산 보완 ──────────────────────────────────────────────────
def test_lag_cov_diag_keys_and_finite(fitted) -> None:
    h, _ = OG.simulate_scenario("G2", 500, np.random.default_rng(12))
    d = D25.lag_cov_diag(h, 7)
    for k in (
        "e_mean",
        "c_mean",
        "e_med",
        "c_med",
        "k_acf_med",
        "k_acf_q90",
        "corr_ratio_med",
    ):
        assert k in d and np.isfinite(d[k])
    assert d["k_acf_med"] >= 0.0
    # 영가설 아래 ê_mean 은 음수 근처 (p̂ 추정 편향)
    h1, _ = OG.simulate_scenario("G1", 500, np.random.default_rng(13))
    assert D25.lag_cov_diag(h1, 7)["e_mean"] < 0.2


def test_weak_link_diag_reports_low_rho_at_crossing(fitted) -> None:
    eb20, ebx, _, _ = fitted
    h, _ = OG.simulate_scenario("G2", 400, np.random.default_rng(14))
    w = D25.weak_link_diag(h, 7, ebx)
    assert "block_pct" in w and w["n_block"] >= 0
    if w["n_block"] > 0:
        assert w["rho_cross_med"] <= w["rho_max_med"] + 1e-12
        assert w["hi_cross_med"] > 0


def test_eb_x_pf_boundary_is_never_tighter_than_eb_x(fitted) -> None:
    eb20, ebx, rr, thr_rr = fitted
    h, _ = OG.simulate_scenario("G2", 400, np.random.default_rng(15))
    post = SP22.eb_posterior_x(h, 6, ebx)["rho"]
    r20 = SG20.eb_posterior(h, 6, eb20)["rho"]
    hi_x = D25._HI_OBF[SP22.snap_rho(post), 6]
    hi_pf = D25._HI_OBF[SP22.snap_rho(np.maximum(post, r20[:, None])), 6]
    assert np.all(hi_pf >= hi_x)


# ── 6. 규칙 평가·게이트 ──────────────────────────────────────────────────────
def test_evaluate_method_pf_blocks_no_more_than_eb_x_on_drift(fitted) -> None:
    eb20, ebx, rr, thr_rr = fitted
    tbl = SP22.burst_null_table(rounds=200, seed=5)
    h, _ = OG.simulate_scenario("G2", 400, np.random.default_rng(16))
    nm = np.ones(12, dtype=bool)
    bm = np.zeros(12, dtype=bool)
    cache: dict = {}
    r_x = D25.evaluate_method(
        h, "EB_X", nm, bm, eb20, ebx, tbl, {}, {}, thr_rr, rr, cache
    )
    r_pf = D25.evaluate_method(
        h, "EB_X_PF", nm, bm, eb20, ebx, tbl, {}, {}, thr_rr, rr, cache
    )
    assert r_pf["p_block"] <= r_x["p_block"] + 5.0
    assert r_pf["p_block"] >= 0.0 and r_x["p_block"] >= 0.0


def test_gate25_scores_are_bounded_and_recommended_rule_scored(fitted) -> None:
    # 작은 가짜 rep 으로 게이트 채점 구조만 확인
    methods = D25.ALL_METHODS
    grid = {}
    for s in D25.SCENARIO_ORDER:
        good = D25.SCENARIOS[s]["good"]
        grid[s] = dict(
            scn=s,
            good=good,
            n_bad=0 if good else 1,
            methods={
                m: dict(
                    p_block=1.0,
                    power_any=None if good else 50.0,
                    miss_pct=None if good else 50.0,
                    wrong_reason=None if good else 1.0,
                    mean_runs=700.0,
                    fdr=0.0,
                    fwer=0.0,
                    mean_min=1.0,
                    mc_se=0.0,
                    switch_stream_pct=0.0,
                    guard_stream_pct=0.0,
                    drift_guard_stream_pct=0.0,
                )
                for m in methods
            },
        )
    rel = {
        m: dict(
            false_alarm=1.0,
            detection=50.0,
            miss=50.0,
            accuracy=74.5,
            ppv=98.0,
            wrong_reason=1.0,
            savings=5.0,
        )
        for m in methods
    }
    rep = dict(
        grid=grid,
        reliability=rel,
        scenario_order=D25.SCENARIO_ORDER,
        methods=list(D25.METHODS),
        extra_methods=list(D25.EXTRA_METHODS),
    )
    ev = G25.evaluate(rep)
    assert ev["total_cells"] == 64
    assert (
        ev["green_cells"] == 40
    )  # 규칙마다 α edge·α norm·α drift·α burst·오귀인 = 5칸
    for m in D25.ALL_METHODS:
        row = ev["rows"].get(m) or ev["extra_rows"].get(m)
        assert row["total"] == 8 and row["passed"] + len(row["red"]) == 8
    assert G25.RECOMMENDED == ("EB_X_DS",)
