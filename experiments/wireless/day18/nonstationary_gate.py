"""무선 FW QA #18 — 비정상·비독립 HIL 스트림에서의 보정 다중지표 순차 게이트.

무선 FW QA #17은 지표 M=12개를 배치 8개(10·20·40·80·120·189·380·765런)로 나눠 보며
Bonferroni·Holm step-down·Benjamini-Hochberg(FDR) 보정을 O'Brien-Fleming·Pocock alpha
spending 위에 얹었다. 다만 그 모형은 **각 런이 같은 실패율 p 로 독립(i.i.d.)** 이라는
가정 위에 있었다. 실제 HIL 회귀 스트림은 그 가정을 자주 깬다.

  ① 드리프트   열람 구간마다 실패율이 천천히 표류한다(챔버 온도, 간섭, 전원/PHY 노화).
               평균은 기준 아래여도 구간 사이 상관이 누적 분산을 부풀린다(과대산포).
  ② 버스트     실패가 몰려 나온다(재시도 폭주, AP 간섭 버스트). 짧은 구간의 실패율이
               p_base 에서 p_burst 로 튀었다가 돌아온다.
  ③ 펌웨어 릴리즈 회귀  한 지표가 5 %로 뛰는 급성 회귀, 0.5→8 %로 오르는 점진 회귀,
               드리프트·버스트가 섞인 정상/불량 빌드가 한 릴리스 후보에 함께 온다.

이 모듈은 #17의 게이트 규칙 다섯(SINGLE · NAIVE · BONF_OBF · HOLM_OBF · BH_POCOCK)을 위 세
가족의 비정상·비독립 스트림에 그대로 적용해 오탐(FWER) · 미탐(1−검출력) · 평균 테스트 시간
절감 · 회귀 판정 신뢰도(정확도 · PPV · 오귀인)를 비교한다. 모형은 모두 고정 시드의
결정론적 합성이며 실장비 측정값이 아니다. 경계·기각 마스크·이항 꼬리는 #17
`multi_sequential_gate` 의 정확 이항 DP 를 그대로 재사용한다.

    python3 experiments/wireless/day18/nonstationary_gate.py \\
        --json reports/wireless-day18/run.json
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

# ── #17 에서 그대로 이어받는 기준 ────────────────────────────────────────────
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
REPS_DEFAULT = 50000
SEED_BASE = 20261222

METHODS = ("SINGLE", "NAIVE", "BONF_OBF", "HOLM_OBF", "BH_POCOCK")
ALL_METHODS = METHODS
METHOD_LABELS = {
    "SINGLE": "단일 α 그대로 (무보정 · 단일 열람 765)",
    "NAIVE": "무보정 × 배치 8회 열람",
    "BONF_OBF": "Bonferroni × O'Brien-Fleming",
    "HOLM_OBF": "Holm step-down × O'Brien-Fleming",
    "BH_POCOCK": "Benjamini-Hochberg (FDR) × Pocock",
}
METHOD_ERROR = {
    "SINGLE": "FWER",
    "NAIVE": "FWER",
    "BONF_OBF": "FWER",
    "HOLM_OBF": "FWER",
    "BH_POCOCK": "FDR",
}

# ── #18 릴리스 회귀 시나리오 (참 = good / 불량 = bad) ────────────────────────
# kind: iid | drift | burst | ramp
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

# 스윕 설정
DRIFT_SIGMAS = (0.0, 0.10, 0.15, 0.20, 0.30, 0.45, 0.60)  # 잠재 상태 로그 표준편차 σ
DRIFT_PHI = 0.7  # 열람 구간 사이 AR(1) 계수
BURST_RATES = (0.0, 0.05, 0.10, 0.15, 0.20, 0.30, 0.45)  # 100런당 버스트 시작 횟수 λ
BURST_LEN = 12  # 평균 버스트 길이(런, 기하분포)
BURST_P = 0.35  # 버스트 중 실패율
BURST_BASE = 0.015  # 버스트 스윕 기준 빌드 실패율 (경계 근처)
RAMP_ENDS = (0.02, 0.03, 0.04, 0.06, 0.08, 0.12)  # 점진 회귀 끝 실패율 (시작 0.5 %)


# ── 스트림 생성기 ─────────────────────────────────────────────────────────────
def _p_vector(groups) -> np.ndarray:
    """M=12 지표별 실제 실패율 벡터."""
    p = np.zeros(M_FULL, dtype=float)
    for idxs, val in groups:
        for m in idxs:
            p[m] = val
    return p


def scenario_groups(scn: str) -> list[tuple[tuple[int, ...], float]]:
    """시나리오의 (지표 묶음, 기준 실패율) — #17 과 같은 불량 지표 배치."""
    s = SCENARIOS[scn]
    bad = SG.BAD_INDEX[s["n_bad"]]
    good = tuple(i for i in range(M_FULL) if i not in bad)
    groups: list[tuple[tuple[int, ...], float]] = [(good, float(s["p_good"]))]
    if bad:
        p_bad = s.get("p_bad")
        if p_bad is None:  # 점진 회귀(ramp)는 평균으로만 적어 둔다
            p_bad = 0.5 * (s["p_start"] + s["p_end"])
        groups.append((bad, float(p_bad)))
    return groups


def simulate_iid(groups, reps: int, rng) -> list[np.ndarray]:
    """정상(i.i.d.) 스트림 — 배열마다 Bin(d_i, p) 독립."""
    pvec = _p_vector(groups)
    K = np.zeros((reps, M_FULL), dtype=np.int32)
    hist = []
    for d in INTERVALS:
        K += rng.binomial(d, pvec[None, :], size=(reps, M_FULL)).astype(np.int32)
        hist.append(K.copy())
    return hist


def simulate_drift(
    groups, sigma: float, phi: float, reps: int, rng
) -> list[np.ndarray]:
    """드리프트 스트림 — 열람 구간 8개의 잠재 상태 z_i (AR(1), φ) 위에서

        p_i = clip(p · exp(σ z_i − σ²/2), 0, 1),   E[p_i] = p.

    σ=0 이면 i.i.d. 와 같다. σ 가 클수록 구간 사이 실패율이 표류해 누적 분산이 커진다.
    """
    pvec = _p_vector(groups)
    K = np.zeros((reps, M_FULL), dtype=np.int32)
    hist = []
    if sigma <= 0.0:
        return simulate_iid(groups, reps, rng)
    z = rng.standard_normal((reps, M_FULL))
    scale = math.sqrt(max(0.0, 1.0 - phi * phi))
    for i, d in enumerate(INTERVALS):
        if i > 0:
            z = phi * z + scale * rng.standard_normal((reps, M_FULL))
        f = np.exp(sigma * z - 0.5 * sigma * sigma)
        p_i = np.clip(pvec[None, :] * f, 0.0, 1.0)
        K += rng.binomial(d, p_i).astype(np.int32)
        hist.append(K.copy())
    return hist


def simulate_burst(
    groups, burst_rate: float, burst_len: float, p_burst: float, reps: int, rng
) -> list[np.ndarray]:
    """버스트 스트림 — 구간 d 안에 버스트 시작 E ~ Poisson(λ·d/100), 길이 L ~ Geom(평균 burst_len).

    버스트가 덮은 B 런은 실패율 p_burst, 나머지 d−B 런은 p_base 로 버니어 난다.
    버스트 시간 비율 f = 1 − exp(−λ·L/100), 평균 실패율은 p_base(1−f) + p_burst·f.
    """
    pvec = _p_vector(groups)
    K = np.zeros((reps, M_FULL), dtype=np.int32)
    hist = []
    for d in INTERVALS:
        lam = burst_rate * d / 100.0
        if lam <= 0.0:
            K += rng.binomial(d, pvec[None, :], size=(reps, M_FULL)).astype(np.int32)
            hist.append(K.copy())
            continue
        E = rng.poisson(lam, size=(reps, M_FULL))
        emax = int(E.max())
        B = np.zeros((reps, M_FULL), dtype=np.int32)
        if emax > 0:
            G = rng.geometric(1.0 / burst_len, size=(reps, M_FULL, emax)).astype(
                np.int32
            )
            idx = np.arange(emax)[None, None, :]
            B = np.where(idx < E[:, :, None], G, 0).sum(axis=2).astype(np.int32)
            B = np.minimum(B, d)
        fail = rng.binomial(B, p_burst) + rng.binomial(d - B, pvec[None, :])
        K += fail.astype(np.int32)
        hist.append(K.copy())
    return hist


def simulate_ramp(
    p_good: float,
    p_start: float,
    p_end: float,
    bad_idx: tuple[int, ...],
    reps: int,
    rng,
) -> list[np.ndarray]:
    """점진 회귀 스트림 — 불량 지표의 실패율이 런 비율 t=n/N_MAX 에 따라

        p(t) = p_start + (p_end − p_start)·t

    로 오른다(구간 평균으로 이항 추출). 나머지 지표는 p_good i.i.d.
    """
    pvec = np.full(M_FULL, p_good, dtype=float)
    K = np.zeros((reps, M_FULL), dtype=np.int32)
    hist = []
    n0 = 0
    for n1 in LOOKS:
        d = n1 - n0
        mid = (n0 + n1) / 2.0
        p_i = pvec.copy()
        for m in bad_idx:
            p_i[m] = min(1.0, p_start + (p_end - p_start) * mid / N_MAX)
        K += rng.binomial(d, p_i[None, :], size=(reps, M_FULL)).astype(np.int32)
        hist.append(K.copy())
        n0 = n1
    return hist


def simulate_scenario(scn: str, reps: int, rng) -> list[np.ndarray]:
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


def overdispersion(hist_last: np.ndarray, good_mask: np.ndarray) -> dict:
    """마지막 열람 K 의 표본 분산 ÷ 이항 분산 — 과대산포 진단값(정상 지표만)."""
    K = hist_last[:, good_mask].astype(float)
    p_hat = K.mean() / N_MAX
    var_obs = float(K.var(ddof=1))
    var_bin = N_MAX * p_hat * (1.0 - p_hat)
    return dict(
        p_hat_pct=100.0 * float(p_hat),
        var_ratio=var_obs / var_bin if var_bin > 0 else 0.0,
    )


# ── 규칙별 판정 (확인 열람 가드 포함) ────────────────────────────────────────
def evaluate_method(
    hist, method: str, null_mask: np.ndarray, bad_mask: np.ndarray
) -> dict:
    """한 규칙을 스트림 묶음에 적용 — 첫 기각에서 정지(차단), 아니면 765런(통과)."""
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
        rej = SG.reject_mask(method, M_FULL, i, n, Ka)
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


# ── 시나리오 그리드 · 스윕 ────────────────────────────────────────────────────
def run_scenarios(reps: int) -> tuple[dict, dict]:
    """9개 릴리스 회귀 시나리오 × 8규칙."""
    grid = {}
    diag = {}
    seed = SEED_BASE
    for scn in SCENARIO_ORDER:
        seed += 1
        hist = simulate_scenario(scn, reps, np.random.default_rng(seed))
        null_mask, bad_mask = _masks(scn)
        methods = {
            m: evaluate_method(hist, m, null_mask, bad_mask) for m in ALL_METHODS
        }
        grid[scn] = dict(
            scn=scn,
            good=bool(SCENARIOS[scn]["good"]),
            n_bad=int(bad_mask.sum()),
            methods=methods,
        )
        good_idx = np.flatnonzero(null_mask)
        diag[scn] = dict(
            seed=seed,
            **overdispersion(hist[-1], null_mask),
            emp_corr_within_good=round(
                float(
                    np.mean(
                        np.corrcoef(hist[-1][:, good_idx].astype(float).T)[
                            np.triu_indices(len(good_idx), 1)
                        ]
                    )
                )
                if len(good_idx) > 1
                else 0.0,
                3,
            ),
        )
        print(f"  scenario {scn} done (seed {seed})", flush=True)
    return grid, diag


def run_drift_sweep(reps: int) -> list[dict]:
    """경계 빌드(전 지표 2.0 %)에 드리프트 σ 를 키운다 → FWER · 평균 런."""
    out = []
    seed = SEED_BASE + 1000
    groups = [(tuple(range(M_FULL)), THETA_OK / 100.0)]
    null_mask = np.ones(M_FULL, dtype=bool)
    bad_mask = np.zeros(M_FULL, dtype=bool)
    for sigma in DRIFT_SIGMAS:
        seed += 1
        hist = simulate_drift(
            groups, sigma, DRIFT_PHI, reps, np.random.default_rng(seed)
        )
        row = dict(
            sigma=sigma,
            phi=DRIFT_PHI,
            overdispersion=overdispersion(hist[-1], null_mask),
            methods={
                m: evaluate_method(hist, m, null_mask, bad_mask) for m in ALL_METHODS
            },
        )
        out.append(row)
        print(f"  drift sigma={sigma} done", flush=True)
    return out


def run_burst_sweep(reps: int) -> list[dict]:
    """경계 근처 빌드(전 지표 1.5 %)에 버스트 λ 를 키운다 → FWER · 평균 런.

    같은 평균 실패율의 i.i.d. 빌드 참조 곡선(iid_ref)을 나란히 계산한다.
    """
    out = []
    seed = SEED_BASE + 2000
    null_mask = np.ones(M_FULL, dtype=bool)
    bad_mask = np.zeros(M_FULL, dtype=bool)
    for lam in BURST_RATES:
        seed += 1
        groups = [(tuple(range(M_FULL)), BURST_BASE)]
        hist = simulate_burst(
            groups, lam, BURST_LEN, BURST_P, reps, np.random.default_rng(seed)
        )
        f = 1.0 - math.exp(-lam * BURST_LEN / 100.0)
        p_avg = BURST_BASE * (1.0 - f) + BURST_P * f
        seed += 1
        ref = simulate_iid(
            groups=[(tuple(range(M_FULL)), p_avg)],
            reps=reps,
            rng=np.random.default_rng(seed),
        )
        row = dict(
            rate=lam,
            burst_len=BURST_LEN,
            p_burst=BURST_P,
            base=BURST_BASE,
            burst_frac_pct=100.0 * f,
            p_avg_pct=100.0 * p_avg,
            overdispersion=overdispersion(hist[-1], null_mask),
            methods={
                m: evaluate_method(hist, m, null_mask, bad_mask) for m in ALL_METHODS
            },
            iid_ref={
                m: evaluate_method(ref, m, null_mask, bad_mask) for m in ALL_METHODS
            },
        )
        out.append(row)
        print(f"  burst rate={lam} (avg {100 * p_avg:.2f} %) done", flush=True)
    return out


def run_ramp_sweep(reps: int) -> list[dict]:
    """점진 회귀 1개 지표(0.5 % → p_end) — 검출력 · 미탐 · 검출 시점."""
    out = []
    seed = SEED_BASE + 3000
    bad_idx = SG.BAD_INDEX[1]
    null_mask = np.array([i not in bad_idx for i in range(M_FULL)], dtype=bool)
    bad_mask = ~null_mask
    for p_end in RAMP_ENDS:
        seed += 1
        hist = simulate_ramp(
            0.005, 0.005, p_end, bad_idx, reps, np.random.default_rng(seed)
        )
        row = dict(
            p_end_pct=100.0 * p_end,
            p_start_pct=0.5,
            methods={
                m: evaluate_method(hist, m, null_mask, bad_mask) for m in ALL_METHODS
            },
        )
        out.append(row)
        print(f"  ramp p_end={100 * p_end:.1f} % done", flush=True)
    return out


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
    grid, diag = run_scenarios(reps)
    drift = run_drift_sweep(reps)
    burst = run_burst_sweep(reps)
    ramp = run_ramp_sweep(reps)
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
        drift_sweep_sigmas=list(DRIFT_SIGMAS),
        drift_phi=DRIFT_PHI,
        burst_len=BURST_LEN,
        burst_p_burst=BURST_P,
        burst_base=BURST_BASE,
        ramp_ends_pct=[100.0 * x for x in RAMP_ENDS],
        scenarios={k: {kk: vv for kk, vv in v.items()} for k, v in SCENARIOS.items()},
        scenario_order=SCENARIO_ORDER,
        good_scenarios=GOOD_SCENARIOS,
        bad_scenarios=BAD_SCENARIOS,
        methods=list(ALL_METHODS),
        primary_methods=list(METHODS),
        method_labels=METHOD_LABELS,
        method_error=METHOD_ERROR,
        grid=grid,
        diag=diag,
        reliability=reliability,
        drift_sweep=drift,
        burst_sweep=burst,
        ramp_sweep=ramp,
        env=env,
    )


def _summary(rep: dict) -> None:
    print("\n== 시나리오별 차단률 / FWER / 검출력 / 평균 런 ==")
    for s in SCENARIO_ORDER:
        cells = []
        for m in ALL_METHODS:
            r = rep["grid"][s]["methods"][m]
            if SCENARIOS[s]["good"]:
                cells.append(f"{m[:12]}:{r['p_block']:5.1f}")
            else:
                cells.append(f"{m[:12]}:p{r['p_block']:5.1f}")
        print(f"  {s} {SCENARIOS[s]['short']:<12} " + " ".join(cells))
    print("\n== 판정 신뢰도 (정상 4 · 불량 5 동일 가중) ==")
    for m in ALL_METHODS:
        r = rep["reliability"][m]
        print(
            f"  {m:<15} 오탐 {r['false_alarm']:5.2f}% · 검출 {r['detection']:5.1f}% · "
            f"정확도 {r['accuracy']:5.1f}% · PPV {r['ppv']:5.1f}% · 절감 {r['savings']:5.1f}%"
        )
    print("\n== 드리프트 스윕 (경계 2.0 %, FWER %) ==")
    for row in rep["drift_sweep"]:
        print(
            f"  σ={row['sigma']:.2f} var×{row['overdispersion']['var_ratio']:.2f}  "
            + "  ".join(f"{m}:{row['methods'][m]['fwer']:5.1f}" for m in ALL_METHODS)
        )
    print("\n== 버스트 스윕 (기준 1.5 %, FWER %) ==")
    for row in rep["burst_sweep"]:
        print(
            f"  λ={row['rate']:.2f} avg={row['p_avg_pct']:.2f}% var×{row['overdispersion']['var_ratio']:.2f}  "
            + "  ".join(f"{m}:{row['methods'][m]['fwer']:5.1f}" for m in ALL_METHODS)
        )
    print("\n== 점진 회귀 스윕 (검출력 % / 평균 런) ==")
    for row in rep["ramp_sweep"]:
        print(
            f"  p_end={row['p_end_pct']:.1f}%  "
            + "  ".join(
                f"{m}:{row['methods'][m]['power_any']:5.1f}/{row['methods'][m]['mean_runs']:.0f}"
                for m in METHODS
            )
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
