"""무선 FW QA #21 — 경계 소비 함수(alpha spending) 재설계: OBF vs Pocock vs
Kim–DeMets · Hwang–Shih–DeCani + 적응 소비(adaptive spending).

무선 FW QA #20 의 최선 규칙 EB_2S 는 8칸 중 5칸을 통과했고, 빨간 칸은 셋이었다.

  · miss 급성(B1) 30.3 %  — 5 % 회귀를 일찍 잡지 못한다.
  · miss 점진(B4) 98.2 %  — LOO 2단 확인이 램프의 뜨거운 구간을 빼 버린다.
  · savings 1.7 %         — 765런까지 거의 다 간다(기준 ≥ 20 %).

#16~#20 은 여덟 열람(10·20·40·80·120·189·380·765)의 **소비 곡선을 OBF 하나로 고정**한 채
경계의 높이(다중 보정·과대산포 수축)만 바꿔 왔다. 이 모듈은 마지막으로 남은 축 —
**α 를 열람 어디에서 얼마나 쓰는가** — 를 다시 설계한다. 지표당 레벨은 #17 부터 이어 온
Bonferroni 예산 L = α/M = 0.025/12 = 0.0020833 를 그대로 쓰고, 누적 소비 목표만
L·F(t) (t = n/765) 로 바꾼다.

  ① 소비 곡선 가족 (한 매개변수로 OBF ↔ Pocock 사이를 보간)
       · OBF   : F(t) = [1 − Φ(z_{1−L}/√t)] / L          (Lan–DeMets O'Brien–Fleming 유사)
       · POC   : F(t) = log(1 + (e−1)·t)                   (Lan–DeMets Pocock 유사)
       · KD ρ  : F(t) = t^ρ                               (Kim–DeMets 검정력 가족, ρ=0.5~4)
       · HSD γ : F(t) = (1 − e^{−γt}) / (1 − e^{−γ})       (Hwang–Shih–DeCani γ=−4~+4)
     곡선을 정하면 경계는 정확 이항 DP(#17 방식)로 정수 경계 hi_i 를 만든다. 과대산포 보정이
     필요할 때는 #19 의 베타-이항 구적 DP 위에서 같은 누적 소비 목표를 쓴다.

  ② 앞당김 지수(front-loading index) = F(0.2471), 즉 189런(열람 5)까지 쓴 예산의 몫.
     OBF 0.000 / KD4 0.004 / KD2.5 0.030 / KD1.5 0.123 / KD0.5 0.497 / POC 0.354.
     이 지수가 "세 칸"을 움직이는 한 축이다 — 곡선을 앞당기면 급성 검출은 빨라지고
     (기대 런 ↓ → savings ↑) 최종 열람의 남은 예산이 줄어 최종 경계가 1 높아진다
     (램프 검출 약화). 단일 지표 정확 DP 로 이 맞바꿈을 정확히 계산한다.

  ③ 적응 소비(adaptive spending) — 데이터를 보고 곡선을 고른다.
       · 유망 구간 전환(promising zone): 조건부검정력 CP_i ≥ CP_LO 인 지표는 이른 곡선
         (KD1.5)의 경계로, 아니면 OBF 경계로. 다만 경계를 넘을 만큼 큰 z 는 항상 CP≈1 이라
         순수 전환은 곡선 전환과 같아진다(이 사실도 정확 DP 로 검산한다).
       · EB 게이트 적응 소비(EB_ADAPT): #20 의 계층 EB 과대산포 사후확률 P1 < 0.5 인
         "안정" 스트림에 한해, 열람 6(n=380)부터 유망 지표를 이른 곡선 경계로 앞당긴다.
         비정상(드리프트·버스트) 증거가 보이면 EB 수축 경계를 유지한다.
       · 무용(無用) 정지(EB_ADAPT_F): 열람 6 부터 모든 지표가 θ 아래(z<0)이고 조건부검정력이
         0.05 미만이면 "조기 통과(PROVEN)"로 끝낸다(알파 소비 없음, 런 절감). 늦게 뜨는
         램프를 재촉하면 미탐이 되는 양날 — savings 와 miss 점진의 맞바꿈을 잰다.

모든 수치는 고정 시드 결정론적 합성 스트림(9개 릴리스 회귀 시나리오 × 30,000회, #18~#20 과
같은 시드)과 정확 이항 DP 에서 나온 모의 결과다(실장비 측정 아님).

    python3 experiments/wireless/day21/spending_gate.py \\
        --json reports/wireless-day21/run.json
"""

from __future__ import annotations

import argparse
import json
import math
import os
import platform
import sys
from pathlib import Path
from statistics import NormalDist

import numpy as np

if str(Path(__file__).resolve().parents[3]) not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from experiments.wireless.day17 import multi_sequential_gate as SG
from experiments.wireless.day19 import overdispersed_gate as OG
from experiments.wireless.day20 import shrunk_rho_gate as SG20

# ── #17~#20 에서 그대로 이어받는 기준 ────────────────────────────────────────
RUN_S = SG.RUN_S  # 1런 6.4447초 (#13 HIL 벤치)
THETA_OK = SG.THETA_OK  # 합격 기준 θ = 2.0 %
THETA = SG.THETA_OK / 100.0  # 합격 기준 θ = 2.0 % (확률)
ALPHA_SIDE = SG.ALPHA_SIDE  # 한쪽 꼬리 α = 2.5 %
LOOKS = SG.LOOKS  # 10·20·40·80·120·189·380·765
N_MAX = SG.N_MAX  # 765런 = 82.2분
M_FULL = SG.M_FULL  # 지표 12개
NORMAL_P = SG.NORMAL_P  # 정상 지표 0.5 %
INTERVALS = OG.INTERVALS  # (10,10,20,40,40,69,191,385)
LEVEL = ALPHA_SIDE / M_FULL  # 지표당 Bonferroni 레벨 L = 0.0020833
REPS_DEFAULT = 30000
SEED_BASE = 20261223  # #18~#20 과 같은 9개 시나리오 스트림

RHO_FINE = SG20.RHO_FINE  # 45칸(0 + 기하 44, 1e-5~0.016)
RHO_CAP = SG20.RHO_CAP
ALPHA2 = SG20.ALPHA2

SCENARIOS = OG.SCENARIOS
SCENARIO_ORDER = OG.SCENARIO_ORDER
GOOD_SCENARIOS = OG.GOOD_SCENARIOS
BAD_SCENARIOS = OG.BAD_SCENARIOS
DRIFT_SIGMAS = OG.DRIFT_SIGMAS
DRIFT_PHI = OG.DRIFT_PHI
BURST_RATES = OG.BURST_RATES
BURST_LEN = OG.BURST_LEN
BURST_P = OG.BURST_P
BURST_BASE = OG.BURST_BASE
RAMP_ENDS = OG.RAMP_ENDS

# ── 적응 소비 설정 ───────────────────────────────────────────────────────────
ADAPT_START = 6  # 열람 6(n=380)부터 전환 — 조기 열람은 버스트가 먼저 친다
ADAPT_EARLY_CURVE = "kd1.5"  # 이른 곡선(전환 시 쓰는 고정 이항 경계)
ADAPT_CP_LO = 0.5  # 유망 판정: 조건부검정력 ≥ 0.5
ADAPT_P1_LO = 0.5  # 안정 판정: EB 과대산포 사후확률 P1 < 0.5
FUT_CP = 0.05  # 무용 정지: 조건부검정력 < 0.05
FUT_ZMAX = 0.0  #           모든 지표 z < 0 (θ 아래)

# ── 소비 곡선 가족 ───────────────────────────────────────────────────────────
# (key, family, param, label)
CURVE_SPECS = (
    ("obf", "lan-demets", None, "Lan–DeMets O'Brien–Fleming (기준 곡선)"),
    ("poc", "lan-demets", None, "Lan–DeMets Pocock"),
    ("kd0.5", "kim-demets", 0.5, "Kim–DeMets ρ=0.5"),
    ("kd1", "kim-demets", 1.0, "Kim–DeMets ρ=1.0"),
    ("kd1.5", "kim-demets", 1.5, "Kim–DeMets ρ=1.5"),
    ("kd2", "kim-demets", 2.0, "Kim–DeMets ρ=2.0"),
    ("kd2.5", "kim-demets", 2.5, "Kim–DeMets ρ=2.5"),
    ("kd3", "kim-demets", 3.0, "Kim–DeMets ρ=3.0"),
    ("kd4", "kim-demets", 4.0, "Kim–DeMets ρ=4.0"),
    ("hsdm4", "hwang-shih-decani", -4.0, "Hwang–Shih–DeCani γ=−4"),
    ("hsdm2", "hwang-shih-decani", -2.0, "Hwang–Shih–DeCani γ=−2"),
    ("hsdm1", "hwang-shih-decani", -1.0, "Hwang–Shih–DeCani γ=−1"),
    ("hsdp1", "hwang-shih-decani", 1.0, "Hwang–Shih–DeCani γ=+1"),
    ("hsdp2", "hwang-shih-decani", 2.0, "Hwang–Shih–DeCani γ=+2"),
    ("hsdp4", "hwang-shih-decani", 4.0, "Hwang–Shih–DeCani γ=+4"),
)
CURVE_KEYS = tuple(c[0] for c in CURVE_SPECS)
CURVE_FAMILY = {c[0]: c[1] for c in CURVE_SPECS}
CURVE_PARAM = {c[0]: c[2] for c in CURVE_SPECS}
CURVE_LABEL = {c[0]: c[3] for c in CURVE_SPECS}

# 게이트 표 — 곡선 사다리 6 + EB 기준선 + 적응 소비 후보
METHODS = ("OBF", "HSDM4", "KD25", "KD15", "KD05", "POC", "EB_OBF", "EB_ADAPT")
# 참고 행(점수 합산 제외): 직전 편 최선 규칙, 무용 정지 변형
EXTRA_METHODS = ("EB_ADAPT_F", "EB_2S")
ALL_METHODS = METHODS + EXTRA_METHODS
METHOD_CURVE = {
    "OBF": "obf",
    "HSDM4": "hsdm4",
    "KD25": "kd2.5",
    "KD15": "kd1.5",
    "KD05": "kd0.5",
    "POC": "poc",
    "EB_OBF": "obf",
    "EB_ADAPT": "obf",
    "EB_ADAPT_F": "obf",
    "EB_2S": "obf",
}
METHOD_KIND = {
    "OBF": "fixed",
    "HSDM4": "fixed",
    "KD25": "fixed",
    "KD15": "fixed",
    "KD05": "fixed",
    "POC": "fixed",
    "EB_OBF": "eb_obf",
    "EB_ADAPT": "eb_adapt",
    "EB_ADAPT_F": "eb_adapt_f",
    "EB_2S": "day20_2s",
}
METHOD_LABELS = {
    "OBF": "Lan–DeMets O'Brien–Fleming (α/M 고정 이항 경계 — #20 FIXED 기준선)",
    "HSDM4": "Hwang–Shih–DeCani γ=−4 (OBF 쪽 중간 곡선)",
    "KD25": "Kim–DeMets ρ=2.5 (누적 소비 L·t^2.5)",
    "KD15": "Kim–DeMets ρ=1.5 (누적 소비 L·t^1.5)",
    "KD05": "Kim–DeMets ρ=0.5 (Pocock 쪽 중간 곡선)",
    "POC": "Lan–DeMets Pocock (L·log(1+(e−1)t))",
    "EB_OBF": "EB 수축 ρ̂ + OBF (#20 EB 재현, 기준선)",
    "EB_ADAPT": "EB 수축 + 적응 소비 (안정·유망 → KD1.5 이른 소비, 열람 6부터)",
    "EB_ADAPT_F": "EB 적응 소비 + 무용 정지 (참고 — savings 형)",
    "EB_2S": "#20 최선 EB_2S 재계산 (참고)",
}
METHOD_ERROR = {m: "FWER" for m in ALL_METHODS}
# 게이트 합산은 METHODS 8개만
EXTRA_NOTE = {"EB_ADAPT_F": "참고(합산 제외)", "EB_2S": "참고(합산 제외)"}

_ZD = NormalDist()
_Z_L = _ZD.inv_cdf(1.0 - LEVEL)


# ── 소비 곡선 ────────────────────────────────────────────────────────────────
def spend_frac(curve: str, t: float) -> float:
    """누적 소비 목표 F(t) ∈ [0, 1] — 레벨 L 대비 몫."""
    if t <= 0.0:
        return 0.0
    t = min(float(t), 1.0)
    if curve == "obf":
        return (1.0 - _ZD.cdf(_Z_L / math.sqrt(t))) / LEVEL
    if curve == "poc":
        return math.log(1.0 + (math.e - 1.0) * t)
    fam = CURVE_FAMILY.get(curve)
    if fam == "kim-demets":
        return t ** float(CURVE_PARAM[curve])
    if fam == "hwang-shih-decani":
        g = float(CURVE_PARAM[curve])
        if abs(g) < 1e-12:
            return t
        return (1.0 - math.exp(-g * t)) / (1.0 - math.exp(-g))
    raise ValueError(f"unknown curve: {curve}")


def spend_target(curve: str, t: float, level: float = LEVEL) -> float:
    return level * spend_frac(curve, t)


def front_index(curve: str, look_index: int = 5) -> float:
    """앞당김 지수 — 열람 look_index(기본 5=189런)까지 소비한 예산 몫 F(t)."""
    return spend_frac(curve, LOOKS[look_index] / N_MAX)


# ── 경계표: 고정 이항 DP(정확) 와 베타-이항 구적 DP ─────────────────────────
_FIXED_CACHE: dict = {}
_BB_CACHE: dict = {}
_TABLE_CACHE: dict = {}


def fixed_hi(curve: str, level: float = LEVEL) -> tuple[int, ...]:
    """고정 이항 정확 DP 경계 hi_i — H0: p=θ 에서 누적 기각 확률 ≤ level·F(t_i)."""
    key = (curve, round(float(level), 12))
    if key in _FIXED_CACHE:
        return _FIXED_CACHE[key]
    dist = np.array([1.0])
    n_prev = 0
    cum = 0.0
    his: list[int] = []
    for n in LOOKS:
        tgt = spend_target(curve, n / N_MAX, level)
        dist = np.convolve(dist, SG.binom_pmf(n - n_prev, THETA))
        tail = np.cumsum(dist[::-1])[::-1]
        cand = np.where(cum + tail <= tgt + 1e-15)[0]
        hi = int(cand[0]) if len(cand) else n + 1
        if hi <= n:
            cum += float(tail[hi])
            dist = dist.copy()
            dist[hi:] = 0.0
        his.append(hi)
        n_prev = n
    _FIXED_CACHE[key] = tuple(his)
    return _FIXED_CACHE[key]


def bb_hi(curve: str, rho: float, level: float = LEVEL) -> tuple[int, ...]:
    """베타-이항 구적 DP 경계 hi_i(curve, ρ) — #19 방식 + 임의 소비 곡선."""
    rho = float(rho)
    if rho <= 1e-12:
        return fixed_hi(curve, level)
    key = (curve, round(float(level), 12), round(rho, 10))
    if key in _BB_CACHE:
        return _BB_CACHE[key]
    p, w = OG._beta_quadrature(rho)
    Q = len(p)
    dist = [np.array([1.0]) for _ in range(Q)]
    cum = np.zeros(Q)
    n_prev = 0
    his: list[int] = []
    for n in LOOKS:
        tgt = spend_target(curve, n / N_MAX, level)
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
    _BB_CACHE[key] = tuple(his)
    return _BB_CACHE[key]


def snap_rho(rho: np.ndarray) -> np.ndarray:
    """ρ̃ 를 촘촘한 격자(45칸) 위로 올림 스냅(보수적) — #20 과 같은 격자."""
    return SG20.snap_rho(rho)


def curve_table(curve: str) -> np.ndarray:
    """곡선의 ρ 격자 경계표 (45 × 8) int32."""
    if curve not in _TABLE_CACHE:
        _TABLE_CACHE[curve] = np.array(
            [bb_hi(curve, float(r)) for r in RHO_FINE], dtype=np.int32
        )
    return _TABLE_CACHE[curve]


# ── 정확 DP (단일 지표): 기대 런 · 검출률 ────────────────────────────────────
def exact_dp(his, p_by_interval) -> dict:
    """경계 his[i] 를 구간별 실패율 p_by_interval 로 지나는 정확 DP.

    반환: cross_pct(최종까지 1회 이상 경계를 넘을 확률 %), e_runs(평균 판정 런).
    """
    dist = np.array([1.0])
    n_prev = 0
    crossed = 0.0
    runs = 0.0
    for i, n in enumerate(LOOKS):
        dist = np.convolve(dist, SG.binom_pmf(n - n_prev, float(p_by_interval[i])))
        hi = int(his[i])
        c = float(dist[hi:].sum()) if hi <= n else 0.0
        crossed += c
        runs += n * c
        if hi <= n:
            dist[hi:] = 0.0
        n_prev = n
    runs += N_MAX * float(dist.sum())
    return dict(cross_pct=100.0 * crossed, e_runs=runs)


def ramp_probs(p_start: float = 0.005, p_end: float = 0.08) -> list[float]:
    """#19 의 점진 회귀 모형과 같은 구간별 실패율 (구간 중점 기준 선형)."""
    out = []
    n0 = 0
    for n1 in LOOKS:
        mid = (n0 + n1) / 2.0
        out.append(p_start + (p_end - p_start) * mid / N_MAX)
        n0 = n1
    return out


ACUTE_P_BAD = (0.03, 0.04, 0.05, 0.06, 0.08, 0.10)


def frontier_row(curve: str) -> dict:
    """곡선 하나의 정확 DP 지표 — 단일 지표(12지표 FWER 는 독립 가정 해석값)."""
    hi = fixed_hi(curve)
    q = exact_dp(hi, [THETA] * len(LOOKS))
    fwer12 = 100.0 * (1.0 - (1.0 - q["cross_pct"] / 100.0) ** M_FULL)
    acute = {f"{100 * p:.0f}": exact_dp(hi, [p] * len(LOOKS)) for p in ACUTE_P_BAD}
    ramp = {f"{100 * p:.0f}": exact_dp(hi, ramp_probs(0.005, p)) for p in RAMP_ENDS}
    b1 = acute["5"]
    b4 = ramp["8"]
    return dict(
        curve=curve,
        label=CURVE_LABEL[curve],
        family=CURVE_FAMILY[curve],
        param=CURVE_PARAM[curve],
        hi=list(hi),
        front_189=front_index(curve, 5),
        front_380=front_index(curve, 6),
        front_120=front_index(curve, 4),
        front_765=spend_frac(curve, 1.0),
        q_pct=round(q["cross_pct"], 5),
        fwer12_pct=round(fwer12, 4),
        b1_det_pct=round(b1["cross_pct"], 2),
        b1_runs=round(b1["e_runs"], 1),
        b4_det_pct=round(b4["cross_pct"], 2),
        b4_runs=round(b4["e_runs"], 1),
        acute={
            k: dict(det_pct=round(v["cross_pct"], 2), runs=round(v["e_runs"], 1))
            for k, v in acute.items()
        },
        ramp={
            k: dict(det_pct=round(v["cross_pct"], 2), runs=round(v["e_runs"], 1))
            for k, v in ramp.items()
        },
    )


def exact_frontier() -> dict:
    """곡선 15개의 정확 DP 전선(前線) — 세 칸의 맞바꿈을 정확 산술로."""
    return {c: frontier_row(c) for c in CURVE_KEYS}


# ── 조건부검정력 · 적응 소비 ─────────────────────────────────────────────────
Z_FINAL = (fixed_hi("obf")[7] - N_MAX * THETA) / math.sqrt(
    N_MAX * THETA * (1.0 - THETA)
)
_CP_TABLE: dict = {}


def cp_from_z(z: float, n_i: int, n_f: int = N_MAX, z_f: float = Z_FINAL) -> float:
    """현재 z 가 그대로 이어질 때 최종 열람(765런)에서 기각할 조건부검정력.

    Z_{n_f} | Z_{n_i}=z ~ N(z·√(n_f/n_i), 1 − n_i/n_f)  (브라운 운동 근사)
    """
    if n_i >= n_f:
        return 1.0 if z >= z_f else 0.0
    r = math.sqrt(n_f / n_i)
    return 1.0 - _ZD.cdf((z_f - z * r) / math.sqrt(1.0 - n_i / n_f))


def cp_table(n_i: int) -> np.ndarray:
    """열람 n_i 의 정수 K(0..n_i) 별 조건부검정력 표 — np.take 용."""
    if n_i not in _CP_TABLE:
        k = np.arange(n_i + 1, dtype=float)
        z = (k - n_i * THETA) / math.sqrt(n_i * THETA * (1.0 - THETA))
        _CP_TABLE[n_i] = np.array([cp_from_z(float(zz), n_i) for zz in z], dtype=float)
    return _CP_TABLE[n_i]


def zstat(K, n: int):
    return (K - n * THETA) / math.sqrt(n * THETA * (1.0 - THETA))


# ── 규칙 평가 ────────────────────────────────────────────────────────────────
def eb_arrays(hist, i: int, eb_pars: dict, cache: dict):
    """열람 i(≥1)의 EB 사후량 (ρ̃, P1) — 캐시 공유."""
    key = ("eb", i)
    if key not in cache:
        post = SG20.eb_posterior(hist, i, eb_pars)
        cache[key] = (post["rho"], post["P1"])
    return cache[key]


def evaluate_method(
    hist,
    method: str,
    null_mask: np.ndarray,
    bad_mask: np.ndarray,
    eb_pars: dict,
    eb_rob_pars: dict | None = None,
    cache: dict | None = None,
) -> dict:
    """게이트 규칙 하나를 스트림 묶음(hist)에 적용 — 결과 요약 dict."""
    if METHOD_KIND[method] == "day20_2s":
        return SG20.evaluate_method(
            hist, "EB_2S", null_mask, bad_mask, eb_pars, eb_rob_pars, {}
        )
    return _evaluate(
        hist,
        METHOD_KIND[method],
        METHOD_CURVE[method],
        null_mask,
        bad_mask,
        eb_pars,
        cache,
    )


def _evaluate(
    hist,
    kind: str,
    curve: str,
    null_mask: np.ndarray,
    bad_mask: np.ndarray,
    eb_pars: dict | None = None,
    cache: dict | None = None,
) -> dict:
    """규칙 적용 핵심 — kind ∈ fixed/eb_obf/eb_adapt/eb_adapt_f, curve = 곡선 키."""
    reps = hist[0].shape[0]
    if cache is None:
        cache = {}
    stopped = np.zeros(reps, bool)  # 기각(차단)
    accepted = np.zeros(reps, bool)  # 무용 조기 통과(PROVEN)
    resolved = np.zeros(reps, bool)  # 차단 또는 조기 통과
    runs = np.full(reps, float(N_MAX))
    Rc = np.zeros(reps, np.int32)
    Vc = np.zeros(reps, np.int32)
    Bc = np.zeros(reps, np.int32)
    switched = np.zeros(reps, bool)
    fut_accepted = 0
    tab = curve_table("obf")

    for i, n in enumerate(LOOKS):
        alive = ~resolved
        if not alive.any():
            break
        Ka = hist[i][alive]
        if kind == "fixed" or i == 0:
            hi = np.full(Ka.shape, fixed_hi(curve)[i], dtype=np.int32)
        else:
            rho, P1 = eb_arrays(hist, i, eb_pars, cache)
            rho_a = rho[alive]
            hi = tab[snap_rho(rho_a), i][:, None] + np.zeros_like(Ka, dtype=np.int32)
            if kind in ("eb_adapt", "eb_adapt_f") and i >= ADAPT_START:
                cp = np.take(cp_table(n), np.clip(Ka, 0, n))
                use_early = (P1[alive] < ADAPT_P1_LO)[:, None] & (cp >= ADAPT_CP_LO)
                if use_early.any():
                    hi = np.where(use_early, fixed_hi(ADAPT_EARLY_CURVE)[i], hi)
                    switched[np.flatnonzero(alive)[use_early.any(axis=1)]] = True
        rej = Ka >= hi
        anyr = rej.any(axis=1)
        if anyr.any():
            sel = np.flatnonzero(alive)[anyr]
            rj = rej[anyr]
            stopped[sel] = True
            resolved[sel] = True
            runs[sel] = n
            Rc[sel] = rj.sum(axis=1)
            Vc[sel] = (rj & null_mask[None, :]).sum(axis=1)
            Bc[sel] = (rj & bad_mask[None, :]).sum(axis=1)
        if kind == "eb_adapt_f" and i >= ADAPT_START:
            alive2 = ~resolved
            if alive2.any():
                K2 = hist[i][alive2]
                cp2 = np.take(cp_table(n), np.clip(K2, 0, n))
                zmax = zstat(K2.max(axis=1).astype(float), n)
                acc = (zmax < FUT_ZMAX) & (cp2.max(axis=1) < FUT_CP)
                if acc.any():
                    sel = np.flatnonzero(alive2)[acc]
                    accepted[sel] = True
                    resolved[sel] = True
                    runs[sel] = n
                    fut_accepted += int(acc.sum())

    fdp = np.where(Rc > 0, Vc / np.maximum(Rc, 1), 0.0)
    n_bad = int(bad_mask.sum())
    out = dict(
        p_block=100.0 * float(stopped.mean()),
        p_early_accept=100.0 * float(accepted.mean()),
        switch_stream_pct=100.0 * float(switched.mean()),
        fwer=100.0 * float((Vc > 0).mean()),
        fdr=100.0 * float(fdp.mean()),
        mean_runs=float(runs.mean()),
        mean_min=float(runs.mean()) * RUN_S / 60.0,
        mc_se=100.0
        * math.sqrt(float(stopped.mean()) * (1.0 - float(stopped.mean())) / reps),
    )
    if n_bad:
        out["power_any"] = 100.0 * float((Bc > 0).mean())
        out["miss_pct"] = 100.0 - out["power_any"]
        out["wrong_reason"] = 100.0 * float((stopped & (Bc == 0)).mean())
        out["false_disc_rate"] = 100.0 * float((Vc > 0).mean())
    else:
        out["power_any"] = None
        out["miss_pct"] = None
        out["wrong_reason"] = None
        out["false_disc_rate"] = None
    return out


def pooled_reliability(grid: dict, m: str) -> dict:
    """시나리오 9개(정상 4 · 불량 5, 동일 가중) 판정 신뢰도 — #20 과 같은 식."""
    fa = float(np.mean([grid[s]["methods"][m]["p_block"] for s in GOOD_SCENARIOS]))
    det = float(np.mean([grid[s]["methods"][m]["power_any"] for s in BAD_SCENARIOS]))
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
    return dict(
        false_alarm=fa,
        detection=det,
        miss=miss,
        accuracy=acc,
        ppv=ppv,
        f1=f1,
        wrong_reason=wrong,
        savings=100.0 * (1.0 - all_runs / N_MAX),
    )


# ── 시나리오 · 스윕 ──────────────────────────────────────────────────────────
def _masks(scn: str):
    return OG._masks(scn)


def simulate_scenarios(reps: int) -> dict:
    """#18~#20 과 같은 시드 배치 (SEED_BASE+1 …) — 9개 시나리오 스트림."""
    hists = {}
    seed = SEED_BASE
    for scn in SCENARIO_ORDER:
        seed += 1
        hists[scn], _ = OG.simulate_scenario(scn, reps, np.random.default_rng(seed))
    return hists


def run_scenarios(reps: int, hists: dict, eb_pars: dict, eb_rob_pars: dict):
    grid = {}
    for scn in SCENARIO_ORDER:
        hist = hists[scn]
        null_mask, bad_mask = _masks(scn)
        cache: dict = {}
        res = {
            m: evaluate_method(
                hist, m, null_mask, bad_mask, eb_pars, eb_rob_pars, cache
            )
            for m in ALL_METHODS
        }
        grid[scn] = dict(
            scn=scn,
            good=bool(SCENARIOS[scn]["good"]),
            n_bad=int(bad_mask.sum()),
            methods=res,
        )
        print(f"  scenario {scn} done", flush=True)
    reliability = {m: pooled_reliability(grid, m) for m in ALL_METHODS}
    return grid, reliability


CURVE_SWEEP_KEYS = (
    "obf",
    "hsdm4",
    "kd3",
    "kd2.5",
    "kd2",
    "kd1.5",
    "kd1",
    "kd0.5",
    "poc",
    "hsdp2",
)


def run_curve_sweep(hists: dict) -> list[dict]:
    """곡선 10개를 9개 시나리오에 직접 — 12지표·비정상 스트림에서의 세 칸 전선."""
    out = []
    for curve in CURVE_SWEEP_KEYS:
        rec: dict = {
            "curve": curve,
            "label": CURVE_LABEL[curve],
            "front_189": front_index(curve, 5),
            "methods": {},
        }
        for scn in SCENARIO_ORDER:
            null_mask, bad_mask = _masks(scn)
            res = _evaluate(hists[scn], "fixed", curve, null_mask, bad_mask)
            rec["methods"][scn] = {
                k: res[k]
                for k in (
                    "p_block",
                    "miss_pct",
                    "wrong_reason",
                    "mean_runs",
                    "power_any",
                )
            }
        all_runs = float(
            np.mean([rec["methods"][s]["mean_runs"] for s in SCENARIO_ORDER])
        )
        rec["savings"] = 100.0 * (1.0 - all_runs / N_MAX)
        rec["alpha_edge"] = rec["methods"]["G1"]["p_block"]
        rec["alpha_drift"] = rec["methods"]["G2"]["p_block"]
        rec["alpha_burst"] = rec["methods"]["G3"]["p_block"]
        rec["miss_acute"] = rec["methods"]["B1"]["miss_pct"]
        rec["miss_ramp"] = rec["methods"]["B4"]["miss_pct"]
        rec["misattrib"] = rec["methods"]["B3"]["wrong_reason"]
        out.append(rec)
        print(f"  curve sweep {curve} done", flush=True)
    return out


def run_drift_sweep(
    reps: int,
    methods=("OBF", "KD25", "KD15", "POC", "EB_OBF", "EB_ADAPT"),
    eb_pars: dict | None = None,
) -> list[dict]:
    """경계 빌드(전 지표 2.0 %)에 드리프트 σ — FWER %."""
    out = []
    seed = SEED_BASE + 1000
    groups = [(tuple(range(M_FULL)), THETA)]
    null_mask = np.ones(M_FULL, dtype=bool)
    bad_mask = np.zeros(M_FULL, dtype=bool)
    for sigma in DRIFT_SIGMAS:
        seed += 1
        hist, _ = OG.simulate_drift(
            groups, sigma, DRIFT_PHI, reps, np.random.default_rng(seed)
        )
        cache: dict = {}
        rec = {
            m: evaluate_method(hist, m, null_mask, bad_mask, eb_pars, None, cache)
            for m in methods
        }
        out.append(
            dict(
                sigma=sigma,
                phi=DRIFT_PHI,
                methods={
                    m: dict(fwer=rec[m]["p_block"], mean_runs=rec[m]["mean_runs"])
                    for m in methods
                },
            )
        )
        print(f"  drift sigma={sigma} done", flush=True)
    return out


def run_burst_sweep(
    reps: int,
    methods=("OBF", "KD25", "KD15", "POC", "EB_OBF", "EB_ADAPT"),
    eb_pars: dict | None = None,
) -> list[dict]:
    """기준 1.5 % 빌드에 버스트 λ — FWER %."""
    out = []
    seed = SEED_BASE + 2000
    null_mask = np.ones(M_FULL, dtype=bool)
    bad_mask = np.zeros(M_FULL, dtype=bool)
    for lam in BURST_RATES:
        seed += 1
        groups = [(tuple(range(M_FULL)), BURST_BASE)]
        hist, _ = OG.simulate_burst(
            groups, lam, BURST_LEN, BURST_P, reps, np.random.default_rng(seed)
        )
        f = 1.0 - math.exp(-lam * BURST_LEN / 100.0)
        p_avg = BURST_BASE * (1.0 - f) + BURST_P * f
        cache: dict = {}
        rec = {
            m: evaluate_method(hist, m, null_mask, bad_mask, eb_pars, None, cache)
            for m in methods
        }
        out.append(
            dict(
                rate=lam,
                burst_len=BURST_LEN,
                p_burst=BURST_P,
                base=BURST_BASE,
                burst_frac_pct=100.0 * f,
                p_avg_pct=100.0 * p_avg,
                methods={
                    m: dict(fwer=rec[m]["p_block"], mean_runs=rec[m]["mean_runs"])
                    for m in methods
                },
            )
        )
        print(f"  burst rate={lam} done", flush=True)
    return out


def run_ramp_sweep(
    reps: int,
    methods=("OBF", "KD15", "POC", "EB_OBF", "EB_ADAPT"),
    eb_pars: dict | None = None,
) -> list[dict]:
    """점진 회귀 1개 지표(0.5 % → p_end) — 검출력 %."""
    out = []
    seed = SEED_BASE + 3000
    bad_idx = SG.BAD_INDEX[1]
    null_mask = np.array([i not in bad_idx for i in range(M_FULL)], dtype=bool)
    bad_mask = ~null_mask
    for p_end in RAMP_ENDS:
        seed += 1
        hist, _ = OG.simulate_ramp(
            0.005, 0.005, p_end, bad_idx, reps, np.random.default_rng(seed)
        )
        cache: dict = {}
        rec = {
            m: evaluate_method(hist, m, null_mask, bad_mask, eb_pars, None, cache)
            for m in methods
        }
        out.append(
            dict(
                p_end_pct=100.0 * p_end,
                p_start_pct=0.5,
                methods={
                    m: dict(
                        power_any=rec[m]["power_any"], mean_runs=rec[m]["mean_runs"]
                    )
                    for m in methods
                },
            )
        )
        print(f"  ramp p_end={100.0 * p_end:.1f}% done", flush=True)
    return out


def adaptive_profile(hists: dict, eb_pars: dict) -> dict:
    """시나리오별 적응 전환 진단 — 열람 5·6·7의 EB 안정 비율·유망 비율·전환 비율."""
    out = {}
    for scn in SCENARIO_ORDER:
        if scn not in hists:
            continue
        hist = hists[scn]
        reps = hist[0].shape[0]
        rec = {}
        for i in (5, 6, 7):
            n = LOOKS[i]
            rho, P1 = eb_arrays(hist, i, eb_pars, {})
            K = hist[i]
            cp = np.take(cp_table(n), np.clip(K, 0, n))
            stable = P1 < ADAPT_P1_LO
            prom = (cp >= ADAPT_CP_LO).any(axis=1)
            rec[str(i)] = dict(
                n=int(n),
                p1_med=float(np.median(P1)),
                stable_pct=100.0 * float(stable.mean()),
                promising_pct=100.0 * float(prom.mean()),
                switch_pct=100.0 * float((stable & prom).mean())
                if i >= ADAPT_START
                else 0.0,
                rho_med=float(np.median(rho)),
            )
        out[scn] = rec
    return out


def run(reps: int = REPS_DEFAULT) -> dict:
    print(f"reps={reps}  seed_base={SEED_BASE}  level={LEVEL:.7f}", flush=True)
    hists = simulate_scenarios(reps)
    print("  scenarios simulated", flush=True)
    # #20 EB 사전분포 (같은 캘리브레이션 — 재사용)
    cal, n_stable = SG20.build_calibration()
    eb_pars = SG20.fit_eb_prior(cal, n_stable, SG20.CROSS_TRIM_DEFAULT)
    eb_rob_pars = SG20.fit_eb_prior(cal, n_stable, SG20.CROSS_TRIM_ROBUST)
    print("  EB prior fitted", flush=True)

    grid, reliability = run_scenarios(reps, hists, eb_pars, eb_rob_pars)
    curvemap = run_curve_sweep(hists)
    drift = run_drift_sweep(reps, eb_pars=eb_pars)
    burst = run_burst_sweep(reps, eb_pars=eb_pars)
    ramp = run_ramp_sweep(reps, eb_pars=eb_pars)
    profile = adaptive_profile(hists, eb_pars)
    frontier = exact_frontier()
    boundaries = {
        c: dict(
            hi=list(fixed_hi(c)),
            hi_rho002=list(bb_hi(c, 0.002)),
            hi_rho008=list(bb_hi(c, 0.008)),
            front_189=front_index(c, 5),
            front_380=front_index(c, 6),
            spend_pct=[round(100.0 * spend_frac(c, n / N_MAX), 4) for n in LOOKS],
        )
        for c in CURVE_KEYS
    }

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
        theta_ok=SG.THETA_OK,
        alpha_side=ALPHA_SIDE,
        level=LEVEL,
        looks=list(LOOKS),
        n_max=N_MAX,
        reps=reps,
        seed_base=SEED_BASE,
        rho_fine=[float(x) for x in RHO_FINE],
        rho_cap=RHO_CAP,
        adapt_start=ADAPT_START,
        adapt_early_curve=ADAPT_EARLY_CURVE,
        adapt_cp_lo=ADAPT_CP_LO,
        adapt_p1_lo=ADAPT_P1_LO,
        fut_cp=FUT_CP,
        fut_zmax=FUT_ZMAX,
        z_final=Z_FINAL,
        curve_specs=[
            dict(
                key=k,
                family=CURVE_FAMILY[k],
                param=CURVE_PARAM[k],
                label=CURVE_LABEL[k],
            )
            for k in CURVE_KEYS
        ],
        scenarios={k: dict(v) for k, v in SCENARIOS.items()},
        scenario_order=SCENARIO_ORDER,
        good_scenarios=GOOD_SCENARIOS,
        bad_scenarios=BAD_SCENARIOS,
        methods=list(METHODS),
        extra_methods=list(EXTRA_METHODS),
        all_methods=list(ALL_METHODS),
        method_labels=METHOD_LABELS,
        method_curve=METHOD_CURVE,
        method_kind=METHOD_KIND,
        method_error=METHOD_ERROR,
        method_labels_extra=EXTRA_NOTE,
        grid=grid,
        reliability=reliability,
        curve_sweep=curvemap,
        drift_sweep=drift,
        burst_sweep=burst,
        ramp_sweep=ramp,
        adaptive_profile=profile,
        frontier=frontier,
        boundaries=boundaries,
        env=env,
    )


def _summary(rep: dict) -> None:
    print("\n== 9개 시나리오 — 정상 4(차단률) · 불량 5(검출력) % ==")
    for s in SCENARIO_ORDER:
        good = SCENARIOS[s]["good"]
        cells = []
        for m in ALL_METHODS:
            r = rep["grid"][s]["methods"][m]
            v = r["p_block"] if good else r["power_any"]
            cells.append(f"{m[:10]}:{v:5.1f}")
        print(f"  {s} {SCENARIOS[s]['short']:<12} " + " ".join(cells))
    print("\n== 판정 신뢰도 ==")
    for m in ALL_METHODS:
        r = rep["reliability"][m]
        print(
            f"  {m:<12} 오탐 {r['false_alarm']:5.2f}% · 검출 {r['detection']:5.1f}% · "
            f"정확도 {r['accuracy']:5.1f}% · PPV {r['ppv']:5.1f}% · 절감 {r['savings']:5.1f}%"
        )
    print("\n== 정확 DP 전선 (단일 지표) — F(189) · FWER12 · B1 검출/런 · B4 검출 ==")
    for c in CURVE_KEYS:
        f = rep["frontier"][c]
        print(
            f"  {c:<7} F189={f['front_189']:.4f}  FWER12={f['fwer12_pct']:5.3f}%  "
            f"B1 {f['b1_det_pct']:5.2f}%/{f['b1_runs']:5.1f}런  B4 {f['b4_det_pct']:5.2f}%"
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
        p.write_text(
            json.dumps(rep, ensure_ascii=False, indent=1, default=str), encoding="utf-8"
        )
        print("wrote", p)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
