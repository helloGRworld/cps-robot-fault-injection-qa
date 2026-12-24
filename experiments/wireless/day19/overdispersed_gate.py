"""무선 FW QA #19 — 과대산포를 경계에 넣는다: 베타-이항 경계 · 안정성 사전 점검 · 2단 확인.

무선 FW QA #18은 #17의 보정 다중지표 순차 게이트(Bonferroni×O'Brien-Fleming 등)를
비정상 스트림(드리프트·버스트·점진 회귀)에 그대로 적용해, i.i.d. 기준은 지키지만
비정상 스트림에서는 오탐(FWER)과 오귀인이 폭발한다는 것을 보였다.

  · 경계 빌드(전 지표 2.0 %)의 FWER 은 i.i.d. 2.4 % → 드리프트 σ=0.6 에서 31.7 %,
  · 정상 빌드(0.5 %) + 버스트 λ=0.30 에서 65.4 %,
  · B3(회귀 5 % + 버스트)의 오귀인 19.3 %, 점진 회귀(0.5→8 %) 미탐 18.7 %,
  · 게이트 5규칙 × 8기준 17/40칸 · 0/5 GREEN.

원인은 하나다. #17/#18의 경계는 **각 런이 같은 실패율 p 로 독립(i.i.d.)** 이라는
이항 분산 n·p(1−p) 위에서 계산됐는데, 비정상 스트림의 누적 실패 수는 이항분산보다
커진다(과대산포). 이 모듈은 세 가지를 얹어 #18의 기준 여덟 개를 다시 채점한다.

  ① 베타-이항(Beta-Binomial) 경계
     잠재 실패율 p ~ Beta(a, b) (평균 θ, 상관 ρ → Var(p)=θ(1−θ)ρ) 를 두면
     Var(K_n) = n·p(1−p)·(1+(n−1)ρ). 이 혼합 분포 위에서 #17의 O'Brien-Fleming
     소비 함수를 그대로 두고 정확 DP(구적 노드별 이항 DP의 가중 합)로 정수 경계를
     다시 만든다. ρ 는 (a) 고정 ρ0(정적) 또는 (b) 간격별 피어슨 분산비에서 매 열람
     플러그인(ρ̂ = max(0, (φ̂−1)/(n−1)))으로 추정한다.
  ② 스트림 안정성 사전 점검(pre-check)
     파일럿 120런(구간 10·10·20·40·40)에서 (a) 분산비 φ̂, (b) 이진 결과열의
     Wald–Wolfowitz 런 테스트 z, (c) 간격 잔차의 1차 자기상관 r1 을 계산해,
     하나라도 임계를 넘으면 그 스트림을 "비정상 구간"으로 분리한다. 안정 구간은
     #18의 고정 이항 경계를 그대로 쓰고, 비정상 구간만 베타-이항 경계로 전환한다.
  ③ 2단 확인(two-stage confirmation)
     1차로 누적 경계를 넘은 지표를 곧바로 차단 사유로 인정하지 않는다. 그 열람에서
     **새로 쌓인 구간**(직전 열람 이후 d_i 런)만 따로 떼어 θ 위로 유의한지
     (한쪽 α₂=0.01, 후보 수로 Bonferroni) 다시 확인한다. 확인되지 않으면 그 알람은
     철회되고 다음 열람으로 계속한다. 버스트에 얹혀 먼저 넘은 정상 지표가
     오귀인으로 굳는 것을 막는다.

모든 수치는 고정 시드 결정론적 합성 스트림에서 나온 모의 결과다(실장비 측정값 아님).

    python3 experiments/wireless/day19/overdispersed_gate.py \\
        --json reports/wireless-day19/run.json
"""

from __future__ import annotations

import argparse
import json
import math
import os
import platform
import sys
from pathlib import Path

import numpy as np

if str(Path(__file__).resolve().parents[3]) not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from experiments.wireless.day17 import multi_sequential_gate as SG

# ── #17/#18 에서 그대로 이어받는 기준 ────────────────────────────────────────
RUN_S = SG.RUN_S  # 1런 6.4447초 (#13 HIL 벤치)
THETA_OK = SG.THETA_OK  # 합격 기준 θ = 2.0 %
ALPHA_SIDE = SG.ALPHA_SIDE  # 한쪽 꼬리 α = 2.5 %
LOOKS = SG.LOOKS  # 10·20·40·80·120·189·380·765
N_MAX = SG.N_MAX  # 765런 = 82.2분
M_FULL = SG.M_FULL  # 지표 12개
NORMAL_P = SG.NORMAL_P  # 정상 지표 0.5 %
INTERVALS = tuple(
    b - a for a, b in zip((0,) + LOOKS[:-1], LOOKS)
)  # (10,10,20,40,40,69,191,385)
REPS_DEFAULT = 30000
SEED_BASE = 20261223

# ── #19 가 얹는 세 가지의 설정 ───────────────────────────────────────────────
PILOT_IDX = 4  # 파일럿 마지막 열람 n=120
PILOT = LOOKS[PILOT_IDX]  # 120런 = 12.9분
PILOT_INTERVALS = INTERVALS[: PILOT_IDX + 1]  # (10,10,20,40,40)

RHO_GRID = (
    0.0,
    0.0005,
    0.001,
    0.002,
    0.004,
    0.008,
    0.016,
)  # 플러그인 ρ̂ 를 올림으로 스냅
RHO_STATIC = 0.002  # 고정 ρ0 — 정적 베타-이항 경계
RHO_CAP = RHO_GRID[-1]
ALPHA2 = 0.01  # 2단 확인 한쪽 유의수준 (후보 수로 Bonferroni)
MIN_RUNS_FAILS = 8  # 런 테스트는 파일럿 실패가 이만큼은 있어야 본다
VR_THRESH = 1.5  # 분산비 임계
RUNS_Z_THRESH = -2.0  # 런 테스트 z 임계 (몰림 = 음수)
ACF_THRESH = 0.20  # 간격 잔차 1차 자기상관 임계

METHODS = (
    "FIXED",
    "BB_STATIC",
    "BB_PLUGIN",
    "STAB",
    "FIXED_2S",
    "BB_PLUGIN_2S",
    "STAB_2S",
)
ALL_METHODS = METHODS
METHOD_LABELS = {
    "FIXED": "고정 이항 경계 (BONF×OBF, #18 기준선)",
    "BB_STATIC": "베타-이항 경계 (고정 ρ0=0.002)",
    "BB_PLUGIN": "베타-이항 경계 (플러그인 ρ̂)",
    "STAB": "사전 점검 → 비정상 구간만 BB 플러그인",
    "FIXED_2S": "고정 이항 경계 + 2단 확인",
    "BB_PLUGIN_2S": "BB 플러그인 + 2단 확인",
    "STAB_2S": "사전 점검 + BB 플러그인 + 2단 확인 (전체)",
}
METHOD_TWO_STAGE = {m: m.endswith("_2S") for m in METHODS}
METHOD_BB = {
    "FIXED": "none",
    "BB_STATIC": "static",
    "BB_PLUGIN": "plugin",
    "STAB": "stab",
    "FIXED_2S": "none",
    "BB_PLUGIN_2S": "plugin",
    "STAB_2S": "stab",
}
METHOD_ERROR = {m: "FWER" for m in METHODS}

# ── #18 의 9개 릴리스 회귀 시나리오 (참 = good / 불량 = bad) ──────────────────
SCENARIOS = {
    "G0": dict(
        label="정상 빌드 0.5 % (i.i.d.)",
        short="정상 0.5 %",
        good=True,
        kind="iid",
        p_good=0.005,
        p_bad=None,
        n_bad=0,
    ),
    "G1": dict(
        label="경계 빌드 θ=2.0 % (i.i.d.)",
        short="경계 2.0 %",
        good=True,
        kind="iid",
        p_good=0.020,
        p_bad=None,
        n_bad=0,
    ),
    "G2": dict(
        label="경계 아래 1.5 % 빌드 + 환경 드리프트 σ=0.6",
        short="경계아래+드리프트",
        good=True,
        kind="drift",
        p_good=0.015,
        p_bad=None,
        n_bad=0,
        sigma=0.6,
        phi=0.7,
    ),
    "G3": dict(
        label="정상 빌드 + 간헐 버스트",
        short="정상+버스트",
        good=True,
        kind="burst",
        p_good=0.005,
        p_bad=None,
        n_bad=0,
        burst_rate=0.30,
        burst_len=12,
        p_burst=0.35,
    ),
    "B1": dict(
        label="1개 지표 회귀 5 % (급성)",
        short="회귀 1개 5 %",
        good=False,
        kind="iid",
        p_good=0.005,
        p_bad=0.05,
        n_bad=1,
    ),
    "B2": dict(
        label="1개 지표 회귀 5 % + 환경 드리프트 σ=0.6",
        short="회귀+드리프트",
        good=False,
        kind="drift",
        p_good=0.005,
        p_bad=0.05,
        n_bad=1,
        sigma=0.6,
        phi=0.7,
    ),
    "B3": dict(
        label="1개 지표 회귀 5 % + 버스트",
        short="회귀+버스트",
        good=False,
        kind="burst",
        p_good=0.005,
        p_bad=0.05,
        n_bad=1,
        burst_rate=0.30,
        burst_len=12,
        p_burst=0.35,
    ),
    "B4": dict(
        label="점진 회귀 (0.5 → 8 % 램프)",
        short="점진 회귀",
        good=False,
        kind="ramp",
        p_good=0.005,
        p_start=0.005,
        p_end=0.08,
        n_bad=1,
    ),
    "B5": dict(
        label="3개 지표 회귀 5 % (급성)",
        short="회귀 3개 5 %",
        good=False,
        kind="iid",
        p_good=0.005,
        p_bad=0.05,
        n_bad=3,
    ),
}
SCENARIO_ORDER = list(SCENARIOS)
GOOD_SCENARIOS = [k for k in SCENARIO_ORDER if SCENARIOS[k]["good"]]
BAD_SCENARIOS = [k for k in SCENARIO_ORDER if not SCENARIOS[k]["good"]]

# 스윕 설정 (#18 과 같은 값)
DRIFT_SIGMAS = (0.0, 0.10, 0.15, 0.20, 0.30, 0.45, 0.60)
DRIFT_PHI = 0.7
BURST_RATES = (0.0, 0.05, 0.10, 0.15, 0.20, 0.30, 0.45)
BURST_LEN = 12
BURST_P = 0.35
BURST_BASE = 0.015
RAMP_ENDS = (0.02, 0.03, 0.04, 0.06, 0.08, 0.12)
RHO_STATIC_SWEEP = (0.0, 0.0005, 0.001, 0.002, 0.004, 0.008, 0.016)


# ── 베타-이항 경계: 잠재 p ~ Beta(평균 θ, 상관 ρ) 혼합 위의 정확 DP ──────────
def _beta_quadrature(rho: float, theta: float = THETA_OK / 100.0, npts: int = 240):
    """p ~ Beta(a, b) (평균 θ, Var(p)=θ(1−θ)ρ) 의 구적 노드·가중치.

    로그 격자 p = exp(s) 위 사다리꼴 적분으로, ρ 가 커져 a 가 작아져도(0 근처
    밀도 뾰족) 격자가 촘촘히 따라간다. 가중치 합은 1 로 정규화한다.
    """
    a = theta * (1.0 / rho - 1.0)
    b = (1.0 - theta) * (1.0 / rho - 1.0)
    s = np.linspace(math.log(1e-10), math.log(0.75), npts)
    p = np.exp(s)
    ds = s[1] - s[0]
    logpdf = (a - 1.0) * np.log(p) + (b - 1.0) * np.log1p(-p)
    logpdf -= math.lgamma(a) + math.lgamma(b) - math.lgamma(a + b)
    w = np.exp(logpdf) * p * ds  # dp = p ds
    w[0] *= 0.5
    w[-1] *= 0.5
    w /= w.sum()
    return p, w


_BB_HI_CACHE: dict = {}
_BB_CROSS_CACHE: dict = {}


def bb_boundary_table(
    rho: float, level: float = ALPHA_SIDE / M_FULL, kind: str = "obf"
):
    """베타-이항 혼합 위 O'Brien-Fleming 소비 곡선의 상단 정수 경계 hi_i(ρ).

    ρ=0 이면 #17 의 고정 이항 경계표를 그대로 돌려준다. ρ>0 이면 구적 노드
    p_q 마다 조건부 이항 DP(누적 K, 경계를 넘은 질량은 흡수)를 돌려 가중 합
    crossing(hi) = Σ_q w_q [cum_q + tail_q(hi)] 이 소비 목표 이하인 가장
    공격적인 정수 hi 를 고른다. 반환: hi 리스트.
    """
    rho = float(rho)
    if rho <= 1e-12:
        return tuple(SG.boundary_table(kind, level)["hi"])
    key = (kind, round(level, 12), round(rho, 10))
    if key in _BB_HI_CACHE:
        return _BB_HI_CACHE[key]
    p, w = _beta_quadrature(rho)
    Q = len(p)
    dist = [np.array([1.0]) for _ in range(Q)]
    cum = np.zeros(Q)
    n_prev = 0
    his = []
    for n in LOOKS:
        t = n / LOOKS[-1]
        tgt = SG.spending_cum(kind, t, level)
        d = n - n_prev
        tails = []
        WT = np.zeros(n + 1)
        for q in range(Q):
            dist[q] = np.convolve(dist[q], SG.binom_pmf(d, float(p[q])))
            tl = np.cumsum(dist[q][::-1])[::-1]
            tails.append(tl)
            WT += w[q] * tl
        base = float(w @ cum)
        cand = np.where(base + WT <= tgt + 1e-15)[0]
        hi = int(cand[0]) if len(cand) else n + 1
        if hi <= n:
            for q in range(Q):
                cum[q] += float(tails[q][hi])
                dist[q][hi:] = 0.0
        his.append(hi)
        n_prev = n
    out = tuple(his)
    _BB_HI_CACHE[key] = out
    _BB_CROSS_CACHE[key] = float(w @ cum)
    return out


def bb_tables() -> dict:
    """플러그인 격자 RHO_GRID 의 경계표 — 캐시를 채우고 dict 로 돌려준다."""
    return {r: bb_boundary_table(r) for r in RHO_GRID}


def rho_to_grid_index(rho: np.ndarray) -> np.ndarray:
    """ρ̂ 를 RHO_GRID 위로 올림 스냅(보수적) → 인덱스."""
    g = np.asarray(RHO_GRID, dtype=float)
    idx = np.searchsorted(g, rho, side="left")
    return np.clip(idx, 0, len(g) - 1)


# ── 스트림 생성기 (파일럿 120런은 이진 결과열로 먼저 뽑는다) ─────────────────
def _p_vector(groups) -> np.ndarray:
    p = np.zeros(M_FULL, dtype=float)
    for idxs, val in groups:
        for m in idxs:
            p[m] = val
    return p


def scenario_groups(scn: str) -> list[tuple[tuple[int, ...], float]]:
    s = SCENARIOS[scn]
    bad = SG.BAD_INDEX[s["n_bad"]]
    good = tuple(i for i in range(M_FULL) if i not in bad)
    groups: list[tuple[tuple[int, ...], float]] = [(good, float(s["p_good"]))]
    if bad:
        p_bad = s.get("p_bad")
        if p_bad is None:
            p_bad = 0.5 * (s["p_start"] + s["p_end"])
        groups.append((bad, float(p_bad)))
    return groups


def _hist_from_pilot(bits: list, K0: int = 0) -> tuple[list[np.ndarray], np.ndarray]:
    """파일럿 구간 이진 배열 목록 → 누적 hist[0..4] 와 파일럿 이진 행렬."""
    pilot = np.concatenate(bits, axis=-1)
    cum = np.cumsum(pilot, axis=-1, dtype=np.int32)
    hist = [cum[..., n - 1].copy() for n in LOOKS[: PILOT_IDX + 1]]
    return hist, pilot


def simulate_iid(groups, reps: int, rng):
    """정상(i.i.d.) 스트림 — 파일럿은 이진, 나머지는 구간 이항 누적."""
    pvec = _p_vector(groups)
    bits = [
        rng.random((reps, M_FULL, d), dtype=np.float32) < pvec[None, :, None]
        for d in PILOT_INTERVALS
    ]
    hist, pilot = _hist_from_pilot(bits)
    K = hist[-1].copy()
    for d in INTERVALS[PILOT_IDX + 1 :]:
        K = K + rng.binomial(d, pvec[None, :], size=(reps, M_FULL)).astype(np.int32)
        hist.append(K.copy())
    return hist, pilot


def simulate_drift(groups, sigma: float, phi: float, reps: int, rng):
    """드리프트 스트림 — 열람 구간 8개의 잠재 상태 z_i (AR(1), φ) 위에서

        p_i = clip(p · exp(σ z_i − σ²/2), 0, 1),   E[p_i] = p.   (#18 과 같은 모형)
    """
    if sigma <= 0.0:
        return simulate_iid(groups, reps, rng)
    pvec = _p_vector(groups)
    z = rng.standard_normal((reps, M_FULL))
    scale = math.sqrt(max(0.0, 1.0 - phi * phi))
    K = np.zeros((reps, M_FULL), dtype=np.int32)
    hist: list = []
    bits: list = []
    for i, d in enumerate(INTERVALS):
        if i > 0:
            z = phi * z + scale * rng.standard_normal((reps, M_FULL))
        f = np.exp(sigma * z - 0.5 * sigma * sigma)
        p_i = np.clip(pvec[None, :] * f, 0.0, 1.0)
        if i <= PILOT_IDX:
            b = rng.random((reps, M_FULL, d), dtype=np.float32) < p_i[..., None]
            bits.append(b)
            K = K + b.sum(axis=-1).astype(np.int32)
        else:
            K = K + rng.binomial(d, p_i).astype(np.int32)
        hist.append(K.copy())
    pilot = np.concatenate(bits, axis=-1)
    return hist, pilot


def _burst_bits(
    d: int,
    pvec: np.ndarray,
    burst_rate: float,
    burst_len: float,
    p_burst: float,
    reps: int,
    rng,
):
    """버스트 구간의 이진 결과열 — 버스트 덮인 B 런을 연속 블록(임의 시작점)으로 놓는다."""
    if burst_rate <= 0.0:
        return rng.random((reps, M_FULL, d), dtype=np.float32) < pvec[None, :, None]
    lam = burst_rate * d / 100.0
    E = rng.poisson(lam, size=(reps, M_FULL))
    emax = int(E.max())
    if emax > 0:
        G = rng.geometric(1.0 / burst_len, size=(reps, M_FULL, emax)).astype(np.int32)
        idx = np.arange(emax)[None, None, :]
        B = np.where(idx < E[:, :, None], G, 0).sum(axis=2).astype(np.int32)
        B = np.minimum(B, d)
    else:
        B = np.zeros((reps, M_FULL), dtype=np.int32)
    start = rng.integers(0, d, size=(reps, M_FULL))
    pos = np.arange(d)[None, None, :]
    inb = ((pos - start[..., None]) % d) < B[..., None]
    u = rng.random((reps, M_FULL, d), dtype=np.float32)
    return np.where(inb, u < p_burst, u < pvec[None, :, None])


def simulate_burst(
    groups, burst_rate: float, burst_len: float, p_burst: float, reps: int, rng
):
    """버스트 스트림 — 구간 d 마다 시작 E ~ Poisson(λ·d/100), 길이 L ~ Geom(평균 burst_len).

    버스트가 덮은 B 런은 실패율 p_burst, 나머지 d−B 런은 p_base. (#18 과 같은 모형;
    파일럿 구간만 런 테스트용으로 이진 결과열을 만든다.)
    """
    pvec = _p_vector(groups)
    K = np.zeros((reps, M_FULL), dtype=np.int32)
    hist: list = []
    bits: list = []
    for i, d in enumerate(INTERVALS):
        lam = burst_rate * d / 100.0
        if i <= PILOT_IDX:
            b = _burst_bits(d, pvec, burst_rate, burst_len, p_burst, reps, rng)
            bits.append(b)
            K = K + b.sum(axis=-1).astype(np.int32)
            hist.append(K.copy())
            continue
        if lam <= 0.0:
            K = K + rng.binomial(d, pvec[None, :], size=(reps, M_FULL)).astype(np.int32)
            hist.append(K.copy())
            continue
        E = rng.poisson(lam, size=(reps, M_FULL))
        emax = int(E.max())
        if emax > 0:
            G = rng.geometric(1.0 / burst_len, size=(reps, M_FULL, emax)).astype(
                np.int32
            )
            idx = np.arange(emax)[None, None, :]
            B = np.where(idx < E[:, :, None], G, 0).sum(axis=2).astype(np.int32)
            B = np.minimum(B, d)
        else:
            B = np.zeros((reps, M_FULL), dtype=np.int32)
        fail = rng.binomial(B, p_burst) + rng.binomial(d - B, pvec[None, :])
        K = K + fail.astype(np.int32)
        hist.append(K.copy())
    pilot = np.concatenate(bits, axis=-1)
    return hist, pilot


def simulate_ramp(
    p_good: float,
    p_start: float,
    p_end: float,
    bad_idx: tuple[int, ...],
    reps: int,
    rng,
):
    """점진 회귀 스트림 — 불량 지표 p(t) = p_start + (p_end − p_start)·t, t = n/765."""
    pvec = np.full(M_FULL, p_good, dtype=float)
    K = np.zeros((reps, M_FULL), dtype=np.int32)
    hist: list = []
    bits: list = []
    n0 = 0
    for i, n1 in enumerate(LOOKS):
        d = n1 - n0
        mid = (n0 + n1) / 2.0
        p_i = pvec.copy()
        for m in bad_idx:
            p_i[m] = min(1.0, p_start + (p_end - p_start) * mid / N_MAX)
        if i <= PILOT_IDX:
            b = rng.random((reps, M_FULL, d), dtype=np.float32) < p_i[None, :, None]
            bits.append(b)
            K = K + b.sum(axis=-1).astype(np.int32)
        else:
            K = K + rng.binomial(d, p_i[None, :], size=(reps, M_FULL)).astype(np.int32)
        hist.append(K.copy())
        n0 = n1
    pilot = np.concatenate(bits, axis=-1)
    return hist, pilot


def simulate_scenario(scn: str, reps: int, rng):
    s = SCENARIOS[scn]
    groups = scenario_groups(scn)
    kind = s["kind"]
    if kind == "iid":
        return simulate_iid(groups, reps, rng)
    if kind == "drift":
        return simulate_drift(groups, s["sigma"], s["phi"], reps, rng)
    if kind == "burst":
        return simulate_burst(
            groups, s["burst_rate"], s["burst_len"], s["p_burst"], reps, rng
        )
    if kind == "ramp":
        return simulate_ramp(
            s["p_good"], s["p_start"], s["p_end"], SG.BAD_INDEX[s["n_bad"]], reps, rng
        )
    raise ValueError(kind)


# ── 과대산포 진단 · 사전 점검 ────────────────────────────────────────────────
def interval_counts(hist, i: int) -> list[np.ndarray]:
    """열람 i 까지의 구간별 실패 수 k_j (j=0..i)."""
    out = []
    prev = np.zeros_like(hist[0])
    for j in range(i + 1):
        out.append(hist[j] - prev)
        prev = hist[j]
    return out


def dispersion_phi(hist, i: int) -> np.ndarray:
    """열람 i 의 풀링 피어슨 분산비 φ̂_i = Σ_m X²_m / (M·i).

    지표 m 의 구간 j 기대값 d_j·p̂_m (p̂_m = (K_m+0.5)/(n+1)) 으로 표준화한
    피어슨 X² 을 12지표 합산, 자유도 M·i. i.i.d. 이면 1 근처(χ²_{12i}/(12i)).
    """
    reps = hist[0].shape[0]
    if i == 0:
        return np.zeros(reps)
    K = hist[i].astype(float)
    n = LOOKS[i]
    p_hat = (K + 0.5) / (n + 1.0)
    incs = interval_counts(hist, i)
    X2 = np.zeros_like(K)
    for j in range(i + 1):
        d = INTERVALS[j]
        k = incs[j].astype(float)
        den = d * p_hat * (1.0 - p_hat)
        X2 += (k - d * p_hat) ** 2 / den
    return X2.sum(axis=1) / (M_FULL * i)


_NULL_MED_Z2_CACHE: dict = {}


def _null_median_z2(n: int, p: float) -> float:
    """K~Bin(n,p) 일 때 z²=(K−np)²/(np(1−p)) 의 중앙값 (정확 pmf 로 계산, 캐시)."""
    key = (n, round(float(p), 6))
    if key in _NULL_MED_Z2_CACHE:
        return _NULL_MED_Z2_CACHE[key]
    pmf = SG.binom_pmf(n, p)
    k = np.arange(n + 1)
    z2 = (k - n * p) ** 2 / (n * p * (1.0 - p))
    order = np.argsort(z2)
    cw = np.cumsum(pmf[order])
    idx = int(np.searchsorted(cw, 0.5))
    out = float(z2[order[idx]])
    _NULL_MED_Z2_CACHE[key] = out
    return out


def cross_dispersion(hist, i: int) -> np.ndarray:
    """지표 12개의 가로 분산비 φ̂_cross — 지표 사이 흩어짐으로 총 과대산포를 본다.

    같은 스트림을 타는 12지표를 반복 측정으로 보고, 중앙값 비율 p̂ = median(K)/n
    주변의 z_m² = (K_m − n p̂)²/(n p̂(1−p̂)) 의 중앙값을 이항 귀무 중앙값으로 나눈다.
    불량 지표가 1~3개 섞여도 중앙값이라 끌려가지 않는다.
    """
    reps = hist[0].shape[0]
    K = hist[i].astype(float)
    n = LOOKS[i]
    kmed = np.median(K, axis=1)
    p = kmed / n
    ok = (p > 0) & (p < 1)
    z2 = np.zeros_like(K)
    z2[ok] = (K[ok] - n * p[ok, None]) ** 2 / (n * p[ok, None] * (1.0 - p[ok, None]))
    med = np.median(z2, axis=1)
    out = np.zeros(reps)
    for kk in np.unique(kmed[ok]):
        m = ok & (kmed == kk)
        out[m] = med[m] / _null_median_z2(n, float(kk) / n)
    return np.where(ok, out, 0.0)


def interval_acf1(hist, i: int) -> np.ndarray:
    """구간 잔차의 1차 자기상관 r1 (12지표 풀링) — 드리프트면 양수."""
    reps = hist[0].shape[0]
    if i < 1:
        return np.zeros(reps)
    K = hist[i].astype(float)
    n = LOOKS[i]
    p_hat = (K + 0.5) / (n + 1.0)
    incs = interval_counts(hist, i)
    R = []
    for j in range(i + 1):
        d = INTERVALS[j]
        k = incs[j].astype(float)
        R.append((k - d * p_hat) / np.sqrt(d * p_hat * (1.0 - p_hat)))
    R = np.stack(R, axis=-1)  # (reps, M, i+1)
    num = (R[..., 1:] * R[..., :-1]).sum(axis=-1).sum(axis=-1)
    den = (R**2).sum(axis=-1).sum(axis=-1)
    return np.where(den > 0, num / np.maximum(den, 1e-12), 0.0)


def runs_test_z(pilot: np.ndarray) -> dict:
    """파일럿 이진 결과열의 Wald–Wolfowitz 런 테스트 (12지표 풀링).

    지표별로 관측 런 수 R_m, 기대 E_m, 분산 Var_m 을 구하고 풀링 z =
    Σ(R−E)/√ΣVar. 몰림(버스트)이면 음수. 실패가 0 또는 전부인 지표는 뺀다.
    """
    reps, M, n = pilot.shape
    n1 = pilot.sum(axis=-1).astype(float)
    n0 = n - n1
    runs = 1 + (pilot[..., 1:] != pilot[..., :-1]).sum(axis=-1)
    valid = (n1 > 0) & (n0 > 0)
    E = 1.0 + 2.0 * n1 * n0 / n
    Var = 2.0 * n1 * n0 * (2.0 * n1 * n0 - n) / (n * n * (n - 1))
    num = np.where(valid, runs - E, 0.0).sum(axis=-1)
    den = np.sqrt(np.where(valid, Var, 0.0).sum(axis=-1))
    z = np.where(den > 0, num / np.maximum(den, 1e-12), 0.0)
    return dict(z=z, n_fail=n1.sum(axis=-1), n_valid=valid.sum(axis=-1))


def pilot_diagnostics(hist, pilot: np.ndarray) -> dict:
    """파일럿 시점(i=PILOT_IDX)의 사전 점검 — 가로 분산비 · 런 테스트 · 간격 자기상관."""
    rt = runs_test_z(pilot)
    pc = precheck_at(hist, rt, PILOT_IDX)
    return pc


def precheck_at(hist, rt: dict, i: int) -> dict | None:
    """열람 i 의 사전 점검(i≥PILOT_IDX) — 분산비·자기상관은 그 열람까지 누적 데이터,

        · 분산비  VR = φ̂_cross > 1.5           (가로 과대산포)
        · 자기상관 ACF1 > 0.20                  (간격 잔차의 양의 자기상관)
        · 런 테스트 z < −2 (파일럿 실패 ≥ 8)     (이진 결과열의 몰림)

    하나라도 넘으면 그 표본을 "비정상 구간"으로 분리한다(unstable).
    """
    if i < PILOT_IDX:
        return None
    vr = cross_dispersion(hist, i)
    acf1 = interval_acf1(hist, i)
    runs_flag = (rt["n_fail"] >= MIN_RUNS_FAILS) & (rt["z"] < RUNS_Z_THRESH)
    vr_flag = vr > VR_THRESH
    acf_flag = acf1 > ACF_THRESH
    return dict(
        look=i,
        n=LOOKS[i],
        vr=vr,
        acf1=acf1,
        runs_z=rt["z"],
        n_fail=rt["n_fail"],
        vr_flag=vr_flag,
        acf_flag=acf_flag,
        runs_flag=runs_flag,
        unstable=vr_flag | acf_flag | runs_flag,
    )


def precheck_series(hist, pilot: np.ndarray) -> list:
    rt = runs_test_z(pilot)
    return [precheck_at(hist, rt, i) for i in range(len(LOOKS))]


def precheck_summary(series: list) -> dict:
    """열람별 분리율(%)과 진단별 기여 — 차트·본문용."""
    by_look = {}
    for pc in series:
        if pc is None:
            continue
        by_look[str(pc["look"])] = dict(
            n=pc["n"],
            vr=100.0 * float(pc["vr_flag"].mean()),
            acf=100.0 * float(pc["acf_flag"].mean()),
            runs=100.0 * float(pc["runs_flag"].mean()),
            any=100.0 * float(pc["unstable"].mean()),
            vr_median=float(np.median(pc["vr"])),
            acf_median=float(np.median(pc["acf1"])),
            runs_z_mean=float(pc["runs_z"].mean()),
            n_fail_mean=float(pc["n_fail"].mean()),
        )
    out = dict(by_look=by_look)
    out["pilot"] = by_look[str(PILOT_IDX)]
    out["last"] = by_look[str(len(LOOKS) - 1)]
    return out


def _rho_hat(phi: np.ndarray, n: int) -> np.ndarray:
    """분산비 φ̂ → 베타-이항 상관 추정 ρ̂ = max(0, (φ̂−1)/(n−1))."""
    return np.clip((phi - 1.0) / max(1, n - 1), 0.0, RHO_CAP)


def phi_combined(hist, i: int) -> np.ndarray:
    """플러그인 분산비 — 시간 방향 풀링 Pearson(φ̂_time) 과 가로 φ̂_cross 중 큰 쪽."""
    if i == 0:
        return np.zeros(hist[0].shape[0])
    return np.maximum(dispersion_phi(hist, i), cross_dispersion(hist, i))


def reject_at_look(
    method: str,
    i: int,
    n: int,
    K: np.ndarray,
    phi: np.ndarray | None,
    unstable_i: np.ndarray | None,
    tables: dict,
    fixed_hi: tuple,
    static_rho: float = RHO_STATIC,
) -> np.ndarray:
    """열람 i(누적 n)의 지표별 1차 기각 마스크 (reps × M)."""
    reps = K.shape[0]
    mode = METHOD_BB[method]
    if mode == "none" or i == 0:
        hi = np.full(reps, fixed_hi[i], dtype=np.int32)
    elif mode == "static":
        hi = np.full(reps, tables[static_rho][i], dtype=np.int32)
    else:
        rho = _rho_hat(phi, n)
        gi = rho_to_grid_index(rho)
        if mode == "stab":
            gi = np.where(unstable_i, gi, 0)  # 안정 구간은 고정 이항 경계(ρ=0)
        hi = HI_GRID[gi, i].astype(np.int32)
    return K >= hi[:, None]


_BINOM_TAIL_CACHE: dict = {}


def binom_tail_table(n: int) -> np.ndarray:
    """한쪽 이항 꼬리표 tail[k] = P(Bin(n, θ) ≥ k), 캐시."""
    if n not in _BINOM_TAIL_CACHE:
        pmf = SG.binom_pmf(n, THETA_OK / 100.0)
        _BINOM_TAIL_CACHE[n] = np.cumsum(pmf[::-1])[::-1]
    return _BINOM_TAIL_CACHE[n]


def confirm_loo(
    hi_inc: list, i: int, n: int, K: np.ndarray, cand: np.ndarray
) -> np.ndarray:
    """2단 확인 — 최대 기여 구간 하나를 뺀 잔여 데이터에서도 θ 위인가.

    구간 j=0..i 의 초과분 k_j − d_j·θ 가 가장 큰 구간 j* 를 뺀 나머지
    (n − d_{j*} 런, K − k_{j*} 건)에 대해 한쪽 이항 꼬리 P(Bin(n−d_{j*}, θ) ≥ K_loo)
    가 α₂/c (c = 후보 지표 수) 이하인 지표만 인정한다. 버스트 한 구간이 만든
    과장은 그 구간을 빼고 나면 사라지므로, 분산 팽창을 경계에 얹지 않고도
    오귀인을 거른다.
    """
    k_int = i + 1
    d = np.array(INTERVALS[:k_int], dtype=float)
    stack_k = np.stack([hi_inc[j] for j in range(k_int)], axis=-1).astype(
        float
    )  # (r, M, k)
    excess = stack_k - d[None, None, :] * (THETA_OK / 100.0)
    jstar = np.argmax(excess, axis=-1)  # (r, M)
    kstar = np.take_along_axis(stack_k, jstar[..., None], axis=-1)[..., 0]
    dstar = d[jstar]
    K_loo = K - kstar.astype(int)
    p2 = np.ones(K.shape, dtype=float)
    for j in range(k_int):
        m = jstar == j
        if not m.any():
            continue
        n_loo = n - INTERVALS[j]
        tail = binom_tail_table(n_loo)
        p2[m] = tail[np.clip(K_loo[m], 0, n_loo)]
    c = cand.sum(axis=1)
    return cand & (p2 <= (ALPHA2 / np.maximum(c, 1))[:, None])


def evaluate_method(
    hist,
    method: str,
    null_mask: np.ndarray,
    bad_mask: np.ndarray,
    phi_by_look: dict | None = None,
    unstable_by_look: list | None = None,
    tables: dict | None = None,
    fixed_hi: tuple | None = None,
    static_rho: float = RHO_STATIC,
) -> dict:
    """한 규칙을 스트림 묶음에 적용 — 차단(REFUTED)이면 그 자리에서 정지, 아니면 765런.

    2단 확인(_2S) 규칙은 1차 기각이 나온 열람에서 최대 기여 구간 하나를 뺀 잔여
    데이터로 한 번 더 확인한다(confirm_loo). STAB_2S 는 비정상으로 분리된 열람에서만
    2단 확인을 걸고, 안정 구간(파일럿에서 안정 && 분산비 미달)은 #17 그대로 바로 판정한다.
    """
    reps = hist[0].shape[0]
    if tables is None:
        tables = BB_TABLES
    if fixed_hi is None:
        fixed_hi = FIXED_HI
    two_stage = METHOD_TWO_STAGE[method]
    conditional = method == "STAB_2S"
    stopped = np.zeros(reps, dtype=bool)
    runs = np.full(reps, float(N_MAX))
    Rc = np.zeros(reps, dtype=np.int32)
    Vc = np.zeros(reps, dtype=np.int32)
    Bc = np.zeros(reps, dtype=np.int32)
    incs_all = interval_counts(hist, len(LOOKS) - 1)
    for i, n in enumerate(LOOKS):
        alive = ~stopped
        if not alive.any():
            break
        Ka = hist[i][alive]
        phi = None if phi_by_look is None else phi_by_look[i][alive]
        pc_i = None if unstable_by_look is None else unstable_by_look[i]
        uns = None if pc_i is None else pc_i[alive]
        rej = reject_at_look(method, i, n, Ka, phi, uns, tables, fixed_hi, static_rho)
        anyr = rej.any(axis=1)
        if not anyr.any():
            continue
        if two_stage:
            cand = rej[anyr]
            inc_alive = [incs_all[j][alive][anyr] for j in range(i + 1)]
            conf = confirm_loo(inc_alive, i, n, Ka[anyr], cand)
            if conditional:
                uns_a = (
                    uns[anyr] if uns is not None else np.zeros(int(anyr.sum()), bool)
                )
                conf = np.where(uns_a[:, None], conf, cand)
            stop_local = conf.any(axis=1)
            rj = conf[stop_local]
            sel = np.flatnonzero(alive)[anyr][stop_local]
        else:
            rj = rej[anyr]
            sel = np.flatnonzero(alive)[anyr]
        if len(sel):
            stopped[sel] = True
            runs[sel] = n
            Rc[sel] = rj.sum(axis=1)
            Vc[sel] = (rj & null_mask[None, :]).sum(axis=1)
            Bc[sel] = (rj & bad_mask[None, :]).sum(axis=1)
    fdp = np.where(Rc > 0, Vc / np.maximum(Rc, 1), 0.0)
    n_bad = int(bad_mask.sum())
    out = dict(
        p_block=100.0 * float(stopped.mean()),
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
        out["miss_pct"] = 100.0 - out["power_any"]
        out["wrong_reason"] = 100.0 * float((stopped & (Bc == 0)).mean())
        out["false_disc_rate"] = 100.0 * float((Vc > 0).mean())
    else:
        out["power_any"] = None
        out["power_frac"] = None
        out["miss_pct"] = None
        out["wrong_reason"] = None
        out["false_disc_rate"] = None
    return out


def _masks(scn: str) -> tuple[np.ndarray, np.ndarray]:
    bad = set(SG.BAD_INDEX[SCENARIOS[scn]["n_bad"]])
    null_mask = np.array([i not in bad for i in range(M_FULL)], dtype=bool)
    return null_mask, ~null_mask


# ── 공통 준비물(경계표) ─────────────────────────────────────────────────────
BB_TABLES = bb_tables()
FIXED_HI = tuple(SG.boundary_table("obf", ALPHA_SIDE / M_FULL)["hi"])
HI_GRID = np.array([BB_TABLES[r] for r in RHO_GRID], dtype=np.int32)  # (7, 8)
if HI_GRID.shape != (len(RHO_GRID), len(LOOKS)):
    raise RuntimeError(f"HI_GRID shape {HI_GRID.shape}")


def phi_by_look_for(hist) -> dict:
    """열람별 플러그인 분산비 φ̂_i (i=0 은 추정 불가 → 0)."""
    return {i: phi_combined(hist, i) for i in range(len(LOOKS))}


def evaluate_all(hist, pilot, null_mask, bad_mask) -> tuple[dict, dict]:
    phi_by_look = phi_by_look_for(hist)
    series = precheck_series(hist, pilot)
    unstable = [None if pc is None else pc["unstable"] for pc in series]
    res = {
        m: evaluate_method(
            hist, m, null_mask, bad_mask, phi_by_look, unstable, BB_TABLES, FIXED_HI
        )
        for m in ALL_METHODS
    }
    info = dict(precheck=precheck_summary(series), phi=phi_by_look_summary(phi_by_look))
    return res, info


def phi_by_look_summary(phi_by_look: dict) -> dict:
    return {
        str(i): dict(
            mean=float(phi_by_look[i].mean()),
            median=float(np.median(phi_by_look[i])),
            p90=float(np.percentile(phi_by_look[i], 90)),
        )
        for i in range(1, len(LOOKS))
    }


# ── 시나리오 그리드 · 스윕 ───────────────────────────────────────────────────
def run_scenarios(reps: int) -> tuple[dict, dict, dict]:
    grid = {}
    diag = {}
    phi_sum = {}
    seed = SEED_BASE
    for scn in SCENARIO_ORDER:
        seed += 1
        hist, pilot = simulate_scenario(scn, reps, np.random.default_rng(seed))
        null_mask, bad_mask = _masks(scn)
        methods, info = evaluate_all(hist, pilot, null_mask, bad_mask)
        grid[scn] = dict(
            scn=scn,
            good=bool(SCENARIOS[scn]["good"]),
            n_bad=int(bad_mask.sum()),
            methods=methods,
        )
        diag[scn] = dict(seed=seed, **info["precheck"])
        phi_sum[scn] = info["phi"]
        print(
            f"  scenario {scn} done (seed {seed}) unstable@765={info['precheck']['last']['any']:.1f}%",
            flush=True,
        )
    return grid, diag, phi_sum


def run_drift_sweep(reps: int) -> list[dict]:
    """경계 빌드(전 지표 2.0 %)에 드리프트 σ — FWER · 과대산포 · 사전 점검 분리율."""
    out = []
    seed = SEED_BASE + 1000
    groups = [(tuple(range(M_FULL)), THETA_OK / 100.0)]
    null_mask = np.ones(M_FULL, dtype=bool)
    bad_mask = np.zeros(M_FULL, dtype=bool)
    for sigma in DRIFT_SIGMAS:
        seed += 1
        hist, pilot = simulate_drift(
            groups, sigma, DRIFT_PHI, reps, np.random.default_rng(seed)
        )
        methods, info = evaluate_all(hist, pilot, null_mask, bad_mask)
        out.append(
            dict(
                sigma=sigma,
                phi=DRIFT_PHI,
                overdispersion=describe_overdispersion(hist),
                precheck=info["precheck"],
                methods=methods,
            )
        )
        print(f"  drift sigma={sigma} done", flush=True)
    return out


def run_burst_sweep(reps: int) -> list[dict]:
    """경계 근처 빌드(전 지표 1.5 %)에 버스트 λ — FWER · 같은 평균 i.i.d. 참조."""
    out = []
    seed = SEED_BASE + 2000
    null_mask = np.ones(M_FULL, dtype=bool)
    bad_mask = np.zeros(M_FULL, dtype=bool)
    for lam in BURST_RATES:
        seed += 1
        groups = [(tuple(range(M_FULL)), BURST_BASE)]
        hist, pilot = simulate_burst(
            groups, lam, BURST_LEN, BURST_P, reps, np.random.default_rng(seed)
        )
        f = 1.0 - math.exp(-lam * BURST_LEN / 100.0)
        p_avg = BURST_BASE * (1.0 - f) + BURST_P * f
        seed += 1
        ref_hist, ref_pilot = simulate_iid(
            groups=[(tuple(range(M_FULL)), p_avg)],
            reps=reps,
            rng=np.random.default_rng(seed),
        )
        methods, info = evaluate_all(hist, pilot, null_mask, bad_mask)
        ref_methods, ref_info = evaluate_all(ref_hist, ref_pilot, null_mask, bad_mask)
        out.append(
            dict(
                rate=lam,
                burst_len=BURST_LEN,
                p_burst=BURST_P,
                base=BURST_BASE,
                burst_frac_pct=100.0 * f,
                p_avg_pct=100.0 * p_avg,
                overdispersion=describe_overdispersion(hist),
                precheck=info["precheck"],
                methods=methods,
                iid_ref=ref_methods,
                iid_ref_precheck=ref_info["precheck"],
            )
        )
        print(f"  burst rate={lam} (avg {100 * p_avg:.2f} %) done", flush=True)
    return out


def run_ramp_sweep(reps: int) -> list[dict]:
    """점진 회귀 1개 지표(0.5 % → p_end) — 검출력 · 미탐."""
    out = []
    seed = SEED_BASE + 3000
    bad_idx = SG.BAD_INDEX[1]
    null_mask = np.array([i not in bad_idx for i in range(M_FULL)], dtype=bool)
    bad_mask = ~null_mask
    for p_end in RAMP_ENDS:
        seed += 1
        hist, pilot = simulate_ramp(
            0.005, 0.005, p_end, bad_idx, reps, np.random.default_rng(seed)
        )
        methods, info = evaluate_all(hist, pilot, null_mask, bad_mask)
        out.append(
            dict(
                p_end_pct=100.0 * p_end,
                p_start_pct=0.5,
                precheck=info["precheck"],
                methods=methods,
            )
        )
        print(f"  ramp p_end={100 * p_end:.1f} % done", flush=True)
    return out


def run_rho_static_sweep(reps: int) -> list[dict]:
    """고정 ρ0 를 키워 가며 — 회귀 검출력(B1) vs 버스트 오탐(G3) 트레이드오프."""
    out = []
    seed = SEED_BASE + 4000
    cases = ("G1", "G2", "G3", "B1", "B2", "B3")
    streams = {}
    for scn in cases:
        seed += 1
        hist, pilot = simulate_scenario(scn, reps, np.random.default_rng(seed))
        streams[scn] = (hist, pilot, *_masks(scn))
    for rho in RHO_STATIC_SWEEP:
        tables = dict(BB_TABLES)
        tables[rho] = bb_boundary_table(rho)
        row = dict(rho=rho, hi=list(tables[rho]), results={})
        for scn in cases:
            hist, pilot, null_mask, bad_mask = streams[scn]
            null_mask = null_mask.copy()
            phi_by_look = {i: np.zeros(hist[0].shape[0]) for i in range(len(LOOKS))}
            r = evaluate_method(
                hist,
                "BB_STATIC",
                null_mask,
                bad_mask,
                phi_by_look,
                None,
                tables,
                FIXED_HI,
                static_rho=rho,
            )
            row["results"][scn] = r
        out.append(row)
        print(f"  rho_static={rho} done", flush=True)
    return out


def describe_overdispersion(hist) -> dict:
    K = hist[-1].astype(float)
    p_hat = K.mean() / N_MAX
    var_obs = float(K.var(ddof=1))
    var_bin = N_MAX * p_hat * (1.0 - p_hat)
    return dict(
        p_hat_pct=100.0 * float(p_hat),
        var_ratio=var_obs / var_bin if var_bin > 0 else 0.0,
    )


def pooled_reliability(grid: dict, m: str) -> dict:
    """시나리오 9개(정상 4 · 불량 5, 동일 가중)의 회귀 판정 신뢰도."""
    fa = float(np.mean([grid[s]["methods"][m]["p_block"] for s in GOOD_SCENARIOS]))
    det = float(np.mean([grid[s]["methods"][m]["p_block"] for s in BAD_SCENARIOS]))
    miss = 100.0 - det
    acc = 0.5 * ((100.0 - fa) + det)
    ppv = 100.0 * det / (det + fa) if (det + fa) > 0 else 0.0
    f1 = 2.0 * det / (2.0 * det + fa + miss) if (2.0 * det + fa + miss) > 0 else 0.0
    wrong = float(
        np.mean([grid[s]["methods"][m]["wrong_reason"] for s in BAD_SCENARIOS])
    )
    all_runs = float(
        np.mean([grid[s]["methods"][m]["mean_runs"] for s in SCENARIO_ORDER])
    )
    bad_min = max(grid[s]["methods"][m]["mean_min"] for s in BAD_SCENARIOS)
    good_max = max(grid[s]["methods"][m]["p_block"] for s in GOOD_SCENARIOS)
    return dict(
        false_alarm=fa,
        detection=det,
        miss=miss,
        accuracy=acc,
        ppv=ppv,
        f1=f1,
        wrong_reason=wrong,
        savings=100.0 * (1.0 - all_runs / N_MAX),
        bad_max_min=bad_min,
        good_max_fwer=good_max,
    )


def run(reps: int = REPS_DEFAULT) -> dict:
    print(f"reps={reps}  seed_base={SEED_BASE}", flush=True)
    grid, diag, phi_sum = run_scenarios(reps)
    drift = run_drift_sweep(reps)
    burst = run_burst_sweep(reps)
    ramp = run_ramp_sweep(reps)
    rho_sweep = run_rho_static_sweep(reps)
    reliability = {m: pooled_reliability(grid, m) for m in ALL_METHODS}
    env = dict(
        system=platform.system(),
        machine=platform.machine(),
        release=platform.release(),
        cpu=os.cpu_count(),
        python=platform.python_version(),
        numpy=np.__version__,
    )
    return dict(
        run_s=RUN_S,
        theta_ok=THETA_OK,
        alpha_side=ALPHA_SIDE,
        looks=list(LOOKS),
        n_max=N_MAX,
        reps=reps,
        seed_base=SEED_BASE,
        metrics=list(SG.METRIC_NAMES),
        pilot=PILOT,
        pilot_idx=PILOT_IDX,
        rho_grid=list(RHO_GRID),
        rho_static=RHO_STATIC,
        alpha2=ALPHA2,
        vr_thresh=VR_THRESH,
        runs_z_thresh=RUNS_Z_THRESH,
        acf_thresh=ACF_THRESH,
        min_runs_fails=MIN_RUNS_FAILS,
        drift_sweep_sigmas=list(DRIFT_SIGMAS),
        drift_phi=DRIFT_PHI,
        burst_len=BURST_LEN,
        burst_p_burst=BURST_P,
        burst_base=BURST_BASE,
        ramp_ends_pct=[100.0 * x for x in RAMP_ENDS],
        rho_static_grid=list(RHO_STATIC_SWEEP),
        scenarios={k: dict(v) for k, v in SCENARIOS.items()},
        scenario_order=SCENARIO_ORDER,
        good_scenarios=GOOD_SCENARIOS,
        bad_scenarios=BAD_SCENARIOS,
        methods=list(ALL_METHODS),
        method_labels=METHOD_LABELS,
        method_two_stage=METHOD_TWO_STAGE,
        method_bb=METHOD_BB,
        method_error=METHOD_ERROR,
        bb_hi={str(r): list(BB_TABLES[r]) for r in RHO_GRID},
        fixed_hi=list(FIXED_HI),
        grid=grid,
        diag=diag,
        phi_summary=phi_sum,
        reliability=reliability,
        drift_sweep=drift,
        burst_sweep=burst,
        ramp_sweep=ramp,
        rho_static_sweep=rho_sweep,
        env=env,
    )


def _summary(rep: dict) -> None:
    print("\n== 경계표 (OBF, α/12) ==")
    print("  FIXED  :", rep["fixed_hi"])
    for r in rep["rho_grid"][1:]:
        print(f"  ρ={r:<6}:", rep["bb_hi"][str(r)])
    print("\n== 시나리오별 차단률/검출력 (%) ==")
    for s in SCENARIO_ORDER:
        cells = []
        for m in ALL_METHODS:
            r = rep["grid"][s]["methods"][m]
            v = r["p_block"] if SCENARIOS[s]["good"] else r["power_any"]
            cells.append(f"{m[:11]}:{v:5.1f}")
        print(f"  {s} {SCENARIOS[s]['short']:<12} " + " ".join(cells))
    print("\n== 판정 신뢰도 (정상 4 · 불량 5 동일 가중) ==")
    for m in ALL_METHODS:
        r = rep["reliability"][m]
        print(
            f"  {m:<13} 오탐 {r['false_alarm']:5.2f}% · 검출 {r['detection']:5.1f}% · "
            f"정확도 {r['accuracy']:5.1f}% · PPV {r['ppv']:5.1f}% · 절감 {r['savings']:5.1f}%"
        )
    print("\n== 사전 점검 분리율 (열람별: VR / ACF / RUNS / any %) ==")
    for s in SCENARIO_ORDER:
        d = rep["diag"][s]["by_look"]
        cells = "  ".join(f"i{k}:{v['any']:4.1f}" for k, v in d.items())
        print(f"  {s} {SCENARIOS[s]['short']:<12} {cells}")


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
