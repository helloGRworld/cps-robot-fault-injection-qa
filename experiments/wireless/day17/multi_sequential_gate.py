"""무선 FW QA #17 — 다중 메트릭 × 순차 검정: Bonferroni·Holm·Benjamini-Hochberg(FDR)와
알파 스펜딩(OBF·Pocock)의 결합.

무선 FW QA #16은 단일 지표(런당 실패율)를 배치 8개(10·20·40·80·120·189·380·765)로 나눠
보며 Lan-DeMets alpha spending으로 제1종 오류를 묶었다. 실제 무선 FW 릴리스 게이트는 지표
하나가 아니라 M=6~12개(CRC 오류·지터·드롭·재전송·전원 복귀·로그 손실·HIL 유출·힙 누수…)를
동시에 판정한다. 이 모듈은 지표 수 M=1,4,6,8,12 × 상관 ρ=0 / 0.5(공통 충격 공분산) ×
6개 빌드 시나리오에서 다음 여덟 규칙을 고정 시드 몬테카를로로 비교한다.

  ① SINGLE      단일 α(=2.5 %) 그대로, 단일 열람(n=765) — 다중 보정 없음
  ② NAIVE       무보정(지표마다 α) × 배치 8회 열람 — 보정도 스펜딩도 없음
  ③ BONF_OBF    Bonferroni(α/M) × O'Brien-Fleming alpha spending
  ④ HOLM_OBF    Holm step-down × O'Brien-Fleming alpha spending
  ⑤ BH_POCOCK   Benjamini-Hochberg(FDR) × Pocock alpha spending
  (보조) BONF_POCOCK · HOLM_POCOCK · BH_OBF — 보정 규칙과 소비 함수를 갈라 본 3×2 격자

각 지표의 검정은 한쪽 꼬리 이항이다. H0: p ≤ θ=2.0 %. 열람 i(누적 n_i런, 실패 k_i건)의
경계는 #16과 같은 정확 이항 DP로 만든 정수 경계 hi_i(L) — H0 에서 지금까지의 누적 기각
확률이 레벨 L 의 소비 예산 L·f(t_i)를 넘지 않는 가장 공격적인 k — 이다. Bonferroni는
L=α/M, Holm의 j번째 순위는 L=α/(M−j+1), BH의 j번째 순위는 L=jα/M 경계를 쓴다.

상관 모형(공통 충격): 같은 실패율 p를 가진 지표 묶음에서 런마다 확률 Q의 공통 충격이
나면 묶음 지표가 모두 실패하고, 아니면 지표마다 고유 확률 e=(p−Q)/(1−Q)로 독립 실패한다.
Q = ρp/(1−p+ρp)로 두면 묶음 안 지표 쌍의 피어슨 상관이 정확히 ρ다(ρ=0.5, p=2 % → Q≈1.0 %).

    python3 experiments/wireless/day17/multi_sequential_gate.py \
        --json reports/wireless-day17/run.json
"""

from __future__ import annotations

import argparse
import json
import math
import os
import platform
from pathlib import Path
from statistics import NormalDist

import numpy as np

# ── #13 벤치 런과 #16 에서 이어지는 기준 ─────────────────────────────────────
RUN_S = 6.4447  # 1.5 relay + 0.8947 boot + 0.05 precheck + 4.0 test
THETA_OK = 2.0  # 합격 기준: 지표당 실패율 ≤ 2.0 %
ALPHA_SIDE = 0.025  # 한쪽 꼬리 α (95 % 구간)
LOOKS = (10, 20, 40, 80, 120, 189, 380, 765)  # #16과 같은 8개 배치
N_MAX = LOOKS[-1]  # 765런 = 82.2분
M_SWEEP = (1, 4, 6, 8, 12)
M_FULL = 12
RHOS = (0.0, 0.5)
NORMAL_P = 0.005  # 정상 지표의 실제 실패율 (0.5 %)
REPS_DEFAULT = 60000
SEED_BASE = 20261221

# 12개 릴리스 게이트 지표 (일반 명칭 — 사내 정보 아님)
METRIC_NAMES = (
    "CRC 오류율",
    "지터",
    "드롭률",
    "재전송률",
    "전원 복귀 실패",
    "로그 손실",
    "HIL 유출",
    "힙 누수",
    "OTA 롤백 실패",
    "키 교환 실패",
    "상태 전이 이탈",
    "응답 타임아웃",
)
BAD_INDEX = {
    0: (),
    1: (3,),
    3: (1, 2, 3),
}  # 불량으로 심는 지표: 재전송률 / 재전송·지터·드롭

SCENARIOS = {
    "S0": dict(
        label="전부 정상 (Global Null)",
        short="전부 정상 0.5 %",
        p_good=0.005,
        p_bad=None,
        n_bad=0,
        expected="null",
    ),
    "S1": dict(
        label="경계 θ=2.0 % (Global Null)",
        short="경계 2.0 %",
        p_good=0.020,
        p_bad=None,
        n_bad=0,
        expected="null",
    ),
    "S2": dict(
        label="1개 지표 불량 5 %",
        short="1개 불량 5 %",
        p_good=0.005,
        p_bad=0.05,
        n_bad=1,
        expected="bad",
    ),
    "S3": dict(
        label="1개 지표 불량 10 %",
        short="1개 불량 10 %",
        p_good=0.005,
        p_bad=0.10,
        n_bad=1,
        expected="bad",
    ),
    "S4": dict(
        label="3개 지표 복합 불량 5 % (상관)",
        short="3개 불량 5 %",
        p_good=0.005,
        p_bad=0.05,
        n_bad=3,
        expected="bad",
    ),
    "S5": dict(
        label="3개 지표 복합 불량 10 % (상관)",
        short="3개 불량 10 %",
        p_good=0.005,
        p_bad=0.10,
        n_bad=3,
        expected="bad",
    ),
}
SCENARIO_ORDER = list(SCENARIOS)

METHODS = ("SINGLE", "NAIVE", "BONF_OBF", "HOLM_OBF", "BH_POCOCK")
EXTRA_METHODS = ("BONF_POCOCK", "HOLM_POCOCK", "BH_OBF")
ALL_METHODS = METHODS + EXTRA_METHODS
METHOD_LABELS = {
    "SINGLE": "단일 α 그대로 (무보정 · 단일 열람 765)",
    "NAIVE": "무보정 × 배치 8회 열람",
    "BONF_OBF": "Bonferroni × O'Brien-Fleming",
    "HOLM_OBF": "Holm step-down × O'Brien-Fleming",
    "BH_POCOCK": "Benjamini-Hochberg (FDR) × Pocock",
    "BONF_POCOCK": "Bonferroni × Pocock",
    "HOLM_POCOCK": "Holm step-down × Pocock",
    "BH_OBF": "Benjamini-Hochberg (FDR) × O'Brien-Fleming",
}
# gate 에서 방법의 오류율 계약: FWER(family-wise) 또는 FDR
METHOD_ERROR = {
    "SINGLE": "FWER",
    "NAIVE": "FWER",
    "BONF_OBF": "FWER",
    "HOLM_OBF": "FWER",
    "BH_POCOCK": "FDR",
    "BONF_POCOCK": "FWER",
    "HOLM_POCOCK": "FWER",
    "BH_OBF": "FDR",
}

# ── 이항 pmf 꼬리표 ──────────────────────────────────────────────────────────
_MAXN = max(max(LOOKS), 2000)
_LOGFACT = np.array([math.lgamma(i + 1.0) for i in range(_MAXN + 1)], dtype=float)


def binom_pmf(n: int, p: float) -> np.ndarray:
    """이항 pmf, 길이 n+1.  p=0/1 도 정확히 처리."""
    if p <= 0.0:
        out = np.zeros(n + 1)
        out[0] = 1.0
        return out
    if p >= 1.0:
        out = np.zeros(n + 1)
        out[n] = 1.0
        return out
    k = np.arange(n + 1, dtype=float)
    lf = _LOGFACT
    logpmf = lf[n] - lf[: n + 1] - lf[n - np.arange(n + 1)]
    logpmf = logpmf + k * math.log(p) + (n - k) * math.log1p(-p)
    pmf = np.exp(logpmf)
    return pmf / pmf.sum()


def binom_tail(n: int, p: float) -> np.ndarray:
    """P(K_n ≥ k), k=0..n (H0 p=THETA_OK/100)."""
    pmf = binom_pmf(n, p)
    return np.cumsum(pmf[::-1])[::-1]


_THETA = THETA_OK / 100.0
TAILS = {n: binom_tail(n, _THETA) for n in LOOKS}
# 무보정 규칙: 단측 이항 p-값 ≤ α 가 되는 가장 작은 k
KCRIT = {}
for _n in LOOKS:
    _hit = np.where(TAILS[_n] <= ALPHA_SIDE + 1e-15)[0]
    KCRIT[_n] = int(_hit[0]) if len(_hit) else _n + 1
KCRIT_SINGLE = KCRIT[N_MAX]


# ── 알파 스펜딩 + 정확 이항 정수 경계 (#16 의 group_sequential_boundaries 확장) ──
def spending_cum(kind: str, t: float, level: float = ALPHA_SIDE) -> float:
    """한쪽 꼬리 누적 α 소비 목표 (t = 정보 비율 n/N)."""
    if t <= 0.0:
        return 0.0
    t = min(t, 1.0)
    if kind == "obf":  # Lan-DeMets O'Brien-Fleming-like
        z = NormalDist().inv_cdf(1.0 - level)
        return 1.0 - NormalDist().cdf(z / math.sqrt(t))
    if kind == "pocock":  # Lan-DeMets Pocock-like
        return level * math.log(1.0 + (math.e - 1.0) * t)
    raise ValueError(kind)


_BOUND_CACHE: dict = {}


def boundary_table(kind: str, level: float, looks=LOOKS) -> dict:
    """레벨 L 의 소비 곡선 위에서 H0: p=θ 인 상단 정수 경계 hi_i(L).

    반환 dict: hi(길이 len(looks), hi>n 이면 그 열람에서는 기각 불가),
    spent(누적 소비 %, 한쪽 꼬리), target(목표 %), exact_cross(최종 누적 기각 확률 %).
    """
    key = (kind, round(float(level), 12), tuple(looks))
    if key in _BOUND_CACHE:
        return _BOUND_CACHE[key]
    dist = np.array([1.0])
    n_prev = 0
    cum = 0.0
    his, spent, target = [], [], []
    for n in looks:
        t = n / looks[-1]
        tgt = spending_cum(kind, t, level)
        dist = np.convolve(dist, binom_pmf(n - n_prev, _THETA))
        tail = np.cumsum(dist[::-1])[::-1]
        cand = np.where(cum + tail <= tgt + 1e-15)[0]
        hi = int(cand[0]) if len(cand) else n + 1
        if hi <= n:
            cum += float(tail[hi])
            dist = dist.copy()
            dist[hi:] = 0.0
        his.append(hi)
        spent.append(100.0 * cum)
        target.append(100.0 * tgt)
        n_prev = n
    out = dict(
        kind=kind,
        level=float(level),
        hi=his,
        spent=spent,
        target=target,
        exact_cross=100.0 * cum,
    )
    _BOUND_CACHE[key] = out
    return out


# ── 공통 충격 상관 모형 ─────────────────────────────────────────────────────
def shock_params(rho: float, p: float) -> tuple[float, float]:
    """공통 충격 Q 와 고유 실패율 e — 쌍 상관이 정확히 rho 가 되게."""
    if rho <= 0.0:
        return 0.0, p
    Q = rho * p / (1.0 - p + rho * p)
    e = (p - Q) / (1.0 - Q)
    return Q, e


def scenario_groups(scn: str) -> list[tuple[tuple[int, ...], float]]:
    """M=12 전체 기준 (지표 인덱스 묶음, 실제 실패율) 목록."""
    s = SCENARIOS[scn]
    bad = BAD_INDEX[s["n_bad"]]
    good = tuple(i for i in range(M_FULL) if i not in bad)
    groups = [(good, s["p_good"])]
    if bad:
        groups.append((bad, s["p_bad"]))
    return groups


def subset_indices(M: int, scn: str) -> tuple[int, ...] | None:
    """M개 지표 부분집합 — 불량 지표를 먼저 넣고 정상 지표를 채운다."""
    s = SCENARIOS[scn]
    bad = BAD_INDEX[s["n_bad"]]
    good = [i for i in range(M_FULL) if i not in bad]
    if len(bad) > M:
        return None
    return tuple(bad) + tuple(good[: M - len(bad)])


def simulate_counts(groups, rho: float, reps: int, rng) -> list[np.ndarray]:
    """누적 실패 수 K_i (reps × M_FULL) 를 배치 8개마다 반환."""
    K = np.zeros((reps, M_FULL), dtype=np.int32)
    hist = []
    prev = 0
    for n in LOOKS:
        d = n - prev
        for idxs, p in groups:
            if rho > 0.0 and len(idxs) > 1:
                Q, e = shock_params(rho, p)
                S = rng.binomial(d, Q, size=reps).astype(np.int32)
                for m in idxs:
                    own = rng.binomial(d - S, e).astype(np.int32)
                    K[:, m] += S + own
            else:
                for m in idxs:
                    K[:, m] += rng.binomial(d, p, size=reps).astype(np.int32)
        hist.append(K.copy())
        prev = n
    return hist


def empirical_corr(K: np.ndarray, idxs) -> float:
    idxs = list(idxs)
    if len(idxs) < 2:
        return 0.0
    C = np.corrcoef(K[:, idxs].astype(float).T)
    v = C[np.triu_indices(len(idxs), 1)]
    return float(np.mean(v))


# ── 규칙별 기각 마스크 ───────────────────────────────────────────────────────
def reject_mask(method: str, M: int, i: int, n: int, K: np.ndarray) -> np.ndarray:
    """열람 i(누적 n) 에서 지표별 H0 기각 여부 (reps × M)."""
    Ra = K.shape[0]
    if method == "SINGLE":
        if i != len(LOOKS) - 1:
            return np.zeros(K.shape, dtype=bool)
        return K >= KCRIT_SINGLE
    if method == "NAIVE":
        return K >= KCRIT[n]
    rule, spend = method.split("_")
    kind = spend.lower()
    if rule == "BONF":
        hi = boundary_table(kind, ALPHA_SIDE / M)["hi"][i]
        return K >= hi
    if rule == "HOLM":
        Ks = np.sort(K, axis=1)[:, ::-1]
        pref = np.ones(Ra, dtype=bool)
        plen = np.zeros(Ra, dtype=np.int32)
        for j in range(M):
            hi = boundary_table(kind, ALPHA_SIDE / (M - j))["hi"][i]
            ok = pref & (Ks[:, j] >= hi)
            plen += ok
            pref = ok
        thr = np.where(plen > 0, Ks[np.arange(Ra), np.maximum(plen - 1, 0)], n + 1)
        return K >= thr[:, None]
    if rule == "BH":
        Ks = np.sort(K, axis=1)[:, ::-1]
        jstar = np.zeros(Ra, dtype=np.int32)
        for j in range(1, M + 1):
            hi = boundary_table(kind, ALPHA_SIDE * j / M)["hi"][i]
            ok = Ks[:, j - 1] >= hi
            jstar = np.where(ok, j, jstar)
        thr = np.where(jstar > 0, Ks[np.arange(Ra), np.maximum(jstar - 1, 0)], n + 1)
        return K >= thr[:, None]
    raise ValueError(method)


def evaluate_method(
    hist, M: int, method: str, null_mask: np.ndarray, bad_mask: np.ndarray
) -> dict:
    """한 규칙의 판정 지표 — 첫 기각에서 정지(REFUTED), 끝까지 없으면 765런 PROVEN."""
    reps = hist[0].shape[0]
    stopped = np.zeros(reps, dtype=bool)
    runs = np.full(reps, float(N_MAX))
    Rc = np.zeros(reps, dtype=np.int32)  # 그 시점 총 기각 수
    Vc = np.zeros(reps, dtype=np.int32)  # 정상(null) 지표 기각 수 = 가짜 발견
    Bc = np.zeros(reps, dtype=np.int32)  # 불량 지표 기각 수 = 진짜 발견
    for i, n in enumerate(LOOKS):
        alive = ~stopped
        if not alive.any():
            break
        Ka = hist[i][alive]
        rej = reject_mask(method, M, i, n, Ka)
        anyr = rej.any(axis=1)
        if anyr.any():
            idx = np.flatnonzero(alive)[anyr]
            rj = rej[anyr]
            stopped[idx] = True
            runs[idx] = n
            Rc[idx] = rj.sum(axis=1)
            Vc[idx] = (rj & null_mask[None, :]).sum(axis=1)
            Bc[idx] = (rj & bad_mask[None, :]).sum(axis=1)
    fdp = np.where(Rc > 0, Vc / np.maximum(Rc, 1), 0.0)
    n_bad = int(bad_mask.sum())
    out = dict(
        p_any=100.0 * float(stopped.mean()),
        fwer=100.0 * float((Vc > 0).mean()),
        fdr=100.0 * float(fdp.mean()),
        mean_fdp_when_reject=100.0 * float(fdp[stopped].mean())
        if stopped.any()
        else 0.0,
        mean_rejected=float(Rc[stopped].mean()) if stopped.any() else 0.0,
        mean_runs=float(runs.mean()),
        mean_min=float(runs.mean()) * RUN_S / 60.0,
        mc_se=100.0
        * math.sqrt(float(stopped.mean()) * (1.0 - float(stopped.mean())) / reps),
    )
    if n_bad:
        out["power_any"] = 100.0 * float((Bc > 0).mean())
        out["power_frac"] = 100.0 * float(Bc.mean()) / n_bad
        out["false_disc_rate"] = 100.0 * float((Vc > 0).mean())
    else:
        out["power_any"] = None
        out["power_frac"] = None
        out["false_disc_rate"] = None
    return out


def _masks(M: int, scn: str) -> tuple[np.ndarray, np.ndarray]:
    idx = subset_indices(M, scn)
    bad = set(BAD_INDEX[SCENARIOS[scn]["n_bad"]])
    null_mask = np.array([i not in bad for i in idx], dtype=bool)
    bad_mask = ~null_mask
    return null_mask, bad_mask


# ── M=1 · ρ=0 정확 이항 DP 교차 검증 ────────────────────────────────────────
def exact_dp_single(method: str, p: float) -> dict:
    """M=1, ρ=0 에서 규칙 하나를 정확 이항 DP로 계산(몬테카를로 아님)."""
    dist = np.array([1.0])
    n_prev = 0
    stopped = 0.0
    runs = 0.0
    for i, n in enumerate(LOOKS):
        dist = np.convolve(dist, binom_pmf(n - n_prev, p))
        ks = np.arange(n + 1)
        if method == "SINGLE":
            rej = (ks >= KCRIT_SINGLE) if i == len(LOOKS) - 1 else np.zeros(n + 1, bool)
        elif method == "NAIVE":
            rej = ks >= KCRIT[n]
        else:
            rule, spend = method.split("_")
            kind = spend.lower()
            if rule == "BONF" or rule == "HOLM":
                hi = boundary_table(kind, ALPHA_SIDE)["hi"][i]
            elif rule == "BH":
                hi = boundary_table(kind, ALPHA_SIDE)["hi"][i]
            else:
                raise ValueError(method)
            rej = ks >= hi
        mr = float(dist[rej].sum())
        stopped += mr
        runs += n * mr
        dist = dist * (~rej)
        n_prev = n
    runs += N_MAX * float(dist.sum())
    return dict(
        p_any=100.0 * stopped,
        mean_runs=float(runs),
        mean_min=float(runs) * RUN_S / 60.0,
    )


# ── 실행 ────────────────────────────────────────────────────────────────────
def _rng(seed: int):
    return np.random.default_rng(seed)


def run_grid(reps: int) -> tuple[dict, dict]:
    """M 스윕 × ρ × 6 시나리오 × 8 규칙. 반환: (grid, diag)."""
    grid = {}
    diag = {}
    seed = SEED_BASE
    for rho_i, rho in enumerate(RHOS):
        for s_i, scn in enumerate(SCENARIO_ORDER):
            seed += 1
            groups = scenario_groups(scn)
            hist = simulate_counts(groups, rho, reps, _rng(seed))
            bad = BAD_INDEX[SCENARIOS[scn]["n_bad"]]
            corr = {}
            for idxs, p in groups:
                if len(idxs) > 1:
                    corr[f"{p:g}"] = round(empirical_corr(hist[-1], idxs), 3)
            diag[f"{scn}_rho{rho:g}"] = dict(
                seed=seed, emp_corr=corr, groups=[[list(g), p] for g, p in groups]
            )
            for M in M_SWEEP:
                idx = subset_indices(M, scn)
                if idx is None:
                    continue
                null_mask, bad_mask = _masks(M, scn)
                cols = list(idx)
                sub = [h[:, cols] for h in hist]
                key = f"M{M}_rho{rho:g}"
                grid.setdefault(key, {})
                grid[key][scn] = {
                    "M": M,
                    "rho": rho,
                    "scn": scn,
                    "n_bad": int(bad_mask.sum()),
                    "methods": {},
                }
                for m in ALL_METHODS:
                    grid[key][scn]["methods"][m] = evaluate_method(
                        sub, M, m, null_mask, bad_mask
                    )
    return grid, diag


def run_power_sweep(reps: int, M: int = M_FULL) -> list:
    """M=12, 지표 1개(재전송률)를 p_bad 로 쓸어 가며 검출력·오탐·평균 런."""
    ps = (0.005, 0.01, 0.02, 0.03, 0.04, 0.05, 0.06, 0.08, 0.10, 0.15, 0.20, 0.30, 0.50)
    out = []
    seed = SEED_BASE + 5000
    for rho in RHOS:
        for p_bad in ps:
            seed += 1
            bad = (3,)
            good = tuple(i for i in range(M_FULL) if i not in bad)
            groups = [(good, NORMAL_P), (bad, p_bad)]
            hist = simulate_counts(groups, rho, reps, _rng(seed))
            null_mask = np.array([i not in bad for i in range(M_FULL)], dtype=bool)
            bad_mask = ~null_mask
            row = dict(rho=rho, p_bad=p_bad, p_bad_pct=100.0 * p_bad, methods={})
            for m in ALL_METHODS:
                row["methods"][m] = evaluate_method(hist, M, m, null_mask, bad_mask)
            out.append(row)
    return out


def run_corr_sweep(reps: int, M: int = M_FULL) -> list:
    """M=12, ρ 를 0 → 0.9 로 쓸어 가며 FWER·검출력·FDR."""
    rhos = (0.0, 0.25, 0.5, 0.75, 0.9)
    scns = ("S0", "S1", "S2", "S3", "S4", "S5")
    out = []
    seed = SEED_BASE + 9000
    for scn in scns:
        groups = scenario_groups(scn)
        for rho in rhos:
            seed += 1
            hist = simulate_counts(groups, rho, reps, _rng(seed))
            null_mask, bad_mask = _masks(M, scn)
            idx = list(subset_indices(M, scn))
            sub = [h[:, idx] for h in hist]
            row = dict(scn=scn, rho=rho, methods={})
            for m in ALL_METHODS:
                row["methods"][m] = evaluate_method(sub, M, m, null_mask, bad_mask)
            out.append(row)
    return out


def boundary_dump(M: int) -> dict:
    """차트·본문용 경계표 — M 기준 OBF/Pocock 레벨별 hi."""
    out = {}
    for kind in ("obf", "pocock"):
        d = {"levels_alpha_over_k": {}, "levels_j_alpha_over_M": {}}
        for k in range(1, M + 1):
            b = boundary_table(kind, ALPHA_SIDE / k)
            d["levels_alpha_over_k"][str(k)] = dict(
                level_pct=round(ALPHA_SIDE / k * 100.0, 4),
                hi=b["hi"],
                spent=[round(x, 3) for x in b["spent"]],
                target=[round(x, 3) for x in b["target"]],
                exact_cross=round(b["exact_cross"], 4),
            )
        for j in range(1, M + 1):
            b = boundary_table(kind, ALPHA_SIDE * j / M)
            d["levels_j_alpha_over_M"][str(j)] = dict(
                level_pct=round(ALPHA_SIDE * j / M * 100.0, 4),
                hi=b["hi"],
                exact_cross=round(b["exact_cross"], 4),
            )
        out[kind] = d
    return out


def analytic_checks() -> dict:
    """ρ=0 에서 정확히 계산되는 단일 지표 기각률 q 로 만든 해석적 FWER — 시뮬레이션 검산."""
    out = {}
    for name, method in (("SINGLE", "SINGLE"), ("NAIVE", "NAIVE")):
        q = exact_dp_single(method, _THETA)["p_any"] / 100.0
        out[name] = dict(
            q_pct=100.0 * q,
            fwer_by_M={str(M): 100.0 * (1.0 - (1.0 - q) ** M) for M in M_SWEEP},
        )
    # Bonferroni × OBF: 지표 하나가 레벨 α/M 경계를 넘을 확률 q(M) 은 경계표에서 정확히 나온다
    out["BONF_OBF"] = dict(q_pct_by_M={}, fwer_by_M={})
    for M in M_SWEEP:
        q = boundary_table("obf", ALPHA_SIDE / M)["exact_cross"] / 100.0
        out["BONF_OBF"]["q_pct_by_M"][str(M)] = 100.0 * q
        out["BONF_OBF"]["fwer_by_M"][str(M)] = 100.0 * (1.0 - (1.0 - q) ** M)
    return out


def run(reps: int = REPS_DEFAULT) -> dict:
    grid, diag = run_grid(reps)
    exact = {}
    for scn in ("S0", "S1", "S2", "S3"):
        p = (
            SCENARIOS[scn]["p_good"]
            if SCENARIOS[scn]["n_bad"] == 0
            else SCENARIOS[scn]["p_bad"]
        )
        exact[scn] = {
            m: exact_dp_single(m, p)
            for m in ("SINGLE", "NAIVE", "BONF_OBF", "HOLM_OBF", "BH_POCOCK")
        }
    env = dict(
        system=platform.system(),
        machine=platform.machine(),
        release=platform.release(),
        cpu=os.cpu_count(),
        python=platform.python_version(),
        numpy=np.__version__,
    )
    rep = dict(
        run_s=RUN_S,
        theta_ok=THETA_OK,
        alpha_side=ALPHA_SIDE,
        looks=list(LOOKS),
        n_max=N_MAX,
        m_sweep=list(M_SWEEP),
        rhos=list(RHOS),
        reps=reps,
        seed_base=SEED_BASE,
        metrics=list(METRIC_NAMES),
        bad_index={str(k): list(v) for k, v in BAD_INDEX.items()},
        scenarios={k: dict(v) for k, v in SCENARIOS.items()},
        methods=list(ALL_METHODS),
        primary_methods=list(METHODS),
        method_labels=METHOD_LABELS,
        method_error=METHOD_ERROR,
        kcrit={str(n): KCRIT[n] for n in LOOKS},
        grid=grid,
        exact_m1=exact,
        analytic=analytic_checks(),
        diag=diag,
        power_sweep=run_power_sweep(reps),
        corr_sweep=run_corr_sweep(reps),
        boundaries=boundary_dump(M_FULL),
        env=env,
    )
    return rep


def _summary(rep: dict) -> None:
    print(
        f"reps={rep['reps']}  seed_base={rep['seed_base']}  "
        f"alpha={ALPHA_SIDE}  theta={THETA_OK}%"
    )
    print("KCRIT(무보정 k 경계):", rep["kcrit"])
    for kind in ("obf", "pocock"):
        print(f"--- M=12 {kind} 경계 hi (레벨: a/12, a/4, a/2, a/1) ---")
        for k in ("12", "6", "4", "2", "1"):
            b = rep["boundaries"][kind]["levels_alpha_over_k"][k]
            print(
                f"  a/{k:<2} level={b['level_pct']:.4f}%  hi={b['hi']}  "
                f"cross={b['exact_cross']:.4f}%"
            )
    print("\nFWER / power (%) — M=12, ρ 별")
    for key in ("M12_rho0", "M12_rho0.5"):
        print(f"== {key}")
        for s in SCENARIO_ORDER:
            row = rep["grid"][key][s]
            cells = []
            for m in METHODS:
                r = row["methods"][m]
                if r["power_any"] is None:
                    cells.append(f"{m[:5]} F{r['fwer']:5.1f} run{r['mean_runs']:5.0f}")
                else:
                    cells.append(
                        f"{m[:5]} F{r['fwer']:4.1f} P{r['power_any']:5.1f} "
                        f"R{r['fdr']:4.1f} {r['mean_runs']:4.0f}"
                    )
            print(f"  {s} {cells}")
    print("\nM 스윕 FWER (S1 경계 2%, ρ=0):")
    for M in M_SWEEP:
        key = f"M{M}_rho0"
        if "S1" not in rep["grid"][key]:
            continue
        row = rep["grid"][key]["S1"]["methods"]
        print(
            f"  M={M:2d}  " + "  ".join(f"{m}:{row[m]['fwer']:5.1f}" for m in METHODS)
        )
    print("M 스윕 FWER (S1 경계 2%, ρ=0.5):")
    for M in M_SWEEP:
        key = f"M{M}_rho0.5"
        row = rep["grid"][key]["S1"]["methods"]
        print(
            f"  M={M:2d}  " + "  ".join(f"{m}:{row[m]['fwer']:5.1f}" for m in METHODS)
        )


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--json")
    ap.add_argument("--reps", type=int, default=REPS_DEFAULT)
    args = ap.parse_args()
    rep = run(args.reps)
    _summary(rep)
    if args.json:
        p = Path(args.json)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(rep, ensure_ascii=False, indent=1, default=str))
        print("wrote", p)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
