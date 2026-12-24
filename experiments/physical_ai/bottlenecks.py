"""피지컬 AI QA의 3대 병목 — 데이터·실시간 판단·평가를 하나의 실험으로 잰다 (로봇 QA #17).

피지컬 AI(로봇 파운데이션 모델·정책)를 검증할 때 줄곧 같은 세 곳에서 막힌다.

  1. **데이터 병목** — 로그는 정상 데이터가 대부분이고 실패는 1~3 % 뿐이며, 그마저도
     시뮬레이터의 물리 파라미터가 낙관적으로 틀어져 있으면 시뮬레이션만 돌려서는 실제 실패
     경계에 닿지 못한다. 해법: 실패 로그로 시뮬레이터의 간극을 보정(Real-to-Sim)하고,
     보정된 경계를 중심으로 결함을 주입(Fault Injection)해 경계 밴드 데이터를 증식한다.

  2. **실시간 판단 병목** — 정책 추론은 평균 20 ms 여도 프레임 일부가 150~650 ms 스톨(꼬리)이고,
     가끔(0.4 %) 비결정적으로 위험한 명령을 낸다. 해법: 판단과 분리된 결정론적 안전 감시
     (속도/가속 리미터 + TTC 캡)와 명령 나이를 보는 워치독 폴백(굳으면 제동, 묵은 명령 폐기).

  3. **평가 병목** — "충돌 없음·정시 정지" 이분법은 여유 0 %인 주행과 여유 60 %인 주행을 같은
     PASS로 부른다. 해법: 물리 불변식(하드 캡) + 연속 안전 지표(TTC·저크·토크·에너지 여유)의
     결합 오라클과, 16편의 세 값 판정(PROVEN / REFUTED / UNDECIDED)을 얹은 회귀 게이트.

실행:
    python3 experiments/physical_ai/bottlenecks.py --json reports/physical-ai-day17/run.json
    python3 experiments/physical_ai/gate.py
"""

from __future__ import annotations

import argparse
import json
import math
import random
import statistics
import sys
import time
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Sequence

# ── 16편의 세 값 판정 함수(gate_verdict.py)를 그대로 읽는다 ─────────────────
try:  # 저장소 안에서 패키지로 불릴 때
    from experiments import gate_verdict as gv
except ImportError:  # 워크스페이스 실험 폴더에서 단독 실행할 때

    def _find_repo() -> Path:
        here = Path(__file__).resolve()
        for p in here.parents:
            if (p / "qa" / "gate_policy.json").exists():
                return p
        return here.parents[2]

    _REPO = _find_repo()
    if str(_REPO) not in sys.path:
        sys.path.insert(0, str(_REPO))
    from experiments import gate_verdict as gv  # type: ignore

# ═══════════════════════════════════════════════════════════════════════════
# 1. 데이터 병목 — Real-to-Sim 경계 재구성 + 결함 주입
# ═══════════════════════════════════════════════════════════════════════════

MODES = ("slip", "overload", "latency")
PRIOR_MEAN = 0.5
PRIOR_SD = 0.12
REAL_LOGS = 20_000
REAL_SEED = 17
GRID_N = 6  # 경계 앵커 격자: 모드마다 6×6 = 36칸, 합계 108칸
BAND = 0.03  # 경계 밴드: |margin| ≤ 0.03 (정규화 파라미터)
ANCHOR_LO, ANCHOR_HI = 0.2, 0.8  # 운용 영역 — 앵커 격자가 덮는 자유 축 범위
ANCHOR_TOL_FREE = (ANCHOR_HI - ANCHOR_LO) / GRID_N / 2.0
SIM_BUDGET = 1_200  # 비교하는 방법마다 같은 쿼리 예산
SIM_GAP = (0.12, 0.05, 0.10)  # 시뮬레이터의 낙관 오차: f+0.12, p−0.05, l−0.10
SEEDS_PER_MODE = 20  # 경계 재구성에 쓸 실패 로그 씨앗 (모드마다)
CLOUD_PER_SEED = 12  # 씨앗 하나에서 주입할 경계 구름 표본
BISECT_STEPS = 8  # 경계점 이분법 스텝 수


def real_margins(f: float, p: float, l: float) -> tuple[float, float, float]:
    """실제 물리 여유(>0 = 성공). 세 실패 모드: 미끄러짐·과부하·지연 오버슈트."""
    m_slip = f - (0.28 - 0.10 * p)
    m_over = (0.86 - 0.06 * f) - p
    m_lat = (0.82 - 0.12 * p) - l
    return (m_slip, m_over, m_lat)


def sim_raw_margins(f: float, p: float, l: float) -> tuple[float, float, float]:
    """시뮬레이터 기본 예측 — 간극 SIM_GAP 만큼 낙관적으로 틀어져 있다."""
    return real_margins(f + SIM_GAP[0], p - SIM_GAP[1], l - SIM_GAP[2])


def sim_margins(
    f: float, p: float, l: float, gap: Sequence[float] = (0.0, 0.0, 0.0)
) -> tuple[float, float, float]:
    """로그로 보정한 시뮬레이터 — 보정량 gap 을 뺀 좌표로 예측한다(gap=0 이면 기본값)."""
    return sim_raw_margins(f - gap[0], p + gap[1], l + gap[2])


def nearest_mode(ms: Sequence[float]) -> int:
    """0에 가장 가까운 여유의 모드 인덱스."""
    return min(range(len(ms)), key=lambda i: abs(ms[i]))


def failed(ms: Sequence[float]) -> bool:
    return min(ms) <= 0.0


def _prior_draw(rng: random.Random) -> tuple[float, float, float]:
    return tuple(min(1.0, max(0.0, rng.gauss(PRIOR_MEAN, PRIOR_SD))) for _ in range(3))  # type: ignore[return-value]


def generate_real_logs(
    n: int = REAL_LOGS, seed: int = REAL_SEED
) -> list[dict[str, Any]]:
    """현장 로그 n건 — 대부분 정상, 드문 실패에는 실패 모드 이름이 붙는다."""
    rng = random.Random(seed)
    logs: list[dict[str, Any]] = []
    for i in range(n):
        f, p, l = _prior_draw(rng)
        ms = real_margins(f, p, l)
        fail = failed(ms)
        logs.append(
            {
                "id": i,
                "f": round(f, 4),
                "p": round(p, 4),
                "l": round(l, 4),
                "failed": fail,
                "mode": MODES[nearest_mode(ms)] if fail else None,
            }
        )
    return logs


def boundary_anchors(n: int = GRID_N) -> list[dict[str, Any]]:
    """실제 실패 경계면 위의 앵커 108개 — 각 모드의 경계를 운용 영역 [0.2, 0.8] 자유 축 6×6 칸으로 나눈 중심."""
    g = [ANCHOR_LO + (ANCHOR_HI - ANCHOR_LO) * (i + 0.5) / n for i in range(n)]
    out: list[dict[str, Any]] = []
    for p in g:
        for l in g:
            out.append({"mode": "slip", "f": 0.28 - 0.10 * p, "p": p, "l": l})
    for f in g:
        for l in g:
            out.append({"mode": "overload", "f": f, "p": 0.86 - 0.06 * f, "l": l})
    for f in g:
        for p in g:
            out.append({"mode": "latency", "f": f, "p": p, "l": 0.82 - 0.12 * p})
    return out


def _anchor_hit(
    mode: str, s: tuple[float, float, float], a: dict[str, Any], tol: float
) -> bool:
    f, p, l = s
    if mode == "slip":
        return abs(p - a["p"]) <= tol and abs(l - a["l"]) <= tol
    if mode == "overload":
        return abs(f - a["f"]) <= tol and abs(l - a["l"]) <= tol
    return abs(f - a["f"]) <= tol and abs(p - a["p"]) <= tol


def _straddle(
    samples: Sequence[tuple[float, float, float]],
    anchors: Sequence[dict[str, Any]] | None = None,
    band: float = BAND,
    tol: float = ANCHOR_TOL_FREE,
) -> tuple[list[bool], list[bool]]:
    """앵커별로 경계 양쪽(실패 margin<0 · 성공 margin>0)을 밴드 안에서 모두 찍었는가."""
    anchors = anchors if anchors is not None else boundary_anchors()
    seen_fail = [False] * len(anchors)
    seen_ok = [False] * len(anchors)
    for s in samples:
        ms = real_margins(*s)
        k = nearest_mode(ms)
        if abs(ms[k]) > band:
            continue
        mode = MODES[k]
        side = seen_fail if ms[k] < 0.0 else seen_ok
        for j, a in enumerate(anchors):
            if not side[j] and a["mode"] == mode and _anchor_hit(mode, s, a, tol):
                side[j] = True
    return seen_fail, seen_ok


def covered_anchors(
    samples: Sequence[tuple[float, float, float]],
    anchors: Sequence[dict[str, Any]] | None = None,
    band: float = BAND,
    tol: float = ANCHOR_TOL_FREE,
) -> list[bool]:
    """덮은 앵커 = 실제 경계를 양쪽(성공·실패)에서 모두 찍은 칸."""
    seen_fail, seen_ok = _straddle(samples, anchors, band, tol)
    return [f and o for f, o in zip(seen_fail, seen_ok)]


def coverage_pct(covered: Sequence[bool]) -> float:
    return round(100.0 * sum(covered) / len(covered), 1)


def boundary_band_count(
    samples: Sequence[tuple[float, float, float]], band: float = BAND
) -> int:
    n = 0
    for s in samples:
        ms = real_margins(*s)
        if abs(min(ms, key=abs)) <= band:
            n += 1
    return n


def straddle_pct(
    samples: Sequence[tuple[float, float, float]], band: float = BAND
) -> float:
    """밴드 표본 중 경계의 성공 쪽에서 찍은 비율(%)"""
    ok = band_n = 0
    for s in samples:
        ms = real_margins(*s)
        k = nearest_mode(ms)
        if abs(ms[k]) <= band:
            band_n += 1
            ok += int(ms[k] > 0.0)
    return round(100.0 * ok / band_n, 1) if band_n else 0.0


def coverage_curve(
    samples: Sequence[tuple[float, float, float]], checkpoints: Sequence[int]
) -> list[float]:
    """앞에서부터 k개를 봤을 때의 누적 커버리지(%)."""
    anchors = boundary_anchors()
    seen_fail = [False] * len(anchors)
    seen_ok = [False] * len(anchors)
    out: list[float] = []
    cp = set(checkpoints)
    for i, s in enumerate(samples, start=1):
        ms = real_margins(*s)
        k = nearest_mode(ms)
        if abs(ms[k]) <= BAND:
            mode = MODES[k]
            side = seen_fail if ms[k] < 0.0 else seen_ok
            for j, a in enumerate(anchors):
                if (
                    not side[j]
                    and a["mode"] == mode
                    and _anchor_hit(mode, s, a, ANCHOR_TOL_FREE)
                ):
                    side[j] = True
        if i in cp:
            out.append(coverage_pct([f and o for f, o in zip(seen_fail, seen_ok)]))
    return out


# ── 네 가지 데이터 확보 방법 ────────────────────────────────────────────────
def method_nominal_random(
    budget: int = SIM_BUDGET, seed: int = 1701
) -> list[tuple[float, float, float]]:
    """M0 — 같은 사전분포에서 무작위로 모은 정상 위주 데이터."""
    rng = random.Random(seed)
    return [_prior_draw(rng) for _ in range(budget)]


def method_sim_random(budget: int = SIM_BUDGET, seed: int = 1702) -> dict[str, Any]:
    """M1 — 시뮬레이터만 믿고 무작위 샘플 (간극 보정 없음 · sim_margins 기본값)."""
    rng = random.Random(seed)
    samples = [_prior_draw(rng) for _ in range(budget)]
    sim_fail = [s for s in samples if failed(sim_raw_margins(*s))]
    sim_fail_real = [s for s in sim_fail if failed(real_margins(*s))]
    return {
        "samples": samples,
        "sim_failures": len(sim_fail),
        "sim_failures_real": len(sim_fail_real),
    }


def method_log_replay(
    logs: list[dict[str, Any]], budget: int = SIM_BUDGET, seed: int = 1703
) -> list[tuple[float, float, float]]:
    """M2 — 실패 로그를 그대로 되감고 약간의 잡음만 더한다."""
    rng = random.Random(seed)
    fails = [(x["f"], x["p"], x["l"]) for x in logs if x["failed"]]
    out: list[tuple[float, float, float]] = []
    for i in range(budget):
        if i < len(fails):
            out.append(fails[i])
        else:
            base = fails[rng.randrange(len(fails))]
            out.append(
                tuple(min(1.0, max(0.0, c + rng.gauss(0.0, 0.01))) for c in base)  # type: ignore[arg-type]
            )
    return out


def classify_error(
    logs: Sequence[dict[str, Any]],
    gap: Sequence[float],
    max_fail: int = 600,
    max_succ: int = 1200,
    seed: int = 1704,
) -> tuple[int, int]:
    """보정 gap 으로 로그의 성패를 예측했을 때 오분류 수 / 평가 수."""
    rng = random.Random(seed)
    fails = [x for x in logs if x["failed"]]
    succ = [x for x in logs if not x["failed"]]
    rng.shuffle(fails)
    rng.shuffle(succ)
    data = fails[:max_fail] + succ[:max_succ]
    bad = 0
    for x in data:
        pred = failed(sim_margins(x["f"], x["p"], x["l"], gap))
        if pred != bool(x["failed"]):
            bad += 1
    return bad, len(data)


def calibrate_gap(
    logs: list[dict[str, Any]], step: float = 0.01, span: float = 0.20, seed: int = 1704
) -> dict[str, Any]:
    """실패·성공 로그로 시뮬레이터 간극을 식별한다 — 좌표 하강법(세 축)."""

    def misclass(gap: tuple[float, float, float]) -> int:
        # 빠른 목적함수: 표본 일부만
        rng = random.Random(seed)
        fails = [x for x in logs if x["failed"]]
        succ = [x for x in logs if not x["failed"]]
        rng.shuffle(fails)
        rng.shuffle(succ)
        data = fails[:300] + succ[:900]
        bad = 0
        for x in data:
            if failed(sim_margins(x["f"], x["p"], x["l"], gap)) != bool(x["failed"]):
                bad += 1
        return bad

    n_steps = int(round(span / step))
    values = [round(i * step, 3) for i in range(-n_steps, n_steps + 1)]
    gap = [0.0, 0.0, 0.0]
    best = misclass(tuple(gap))
    evals = 1
    for _ in range(4):
        improved = False
        for k in range(3):
            for v in values:
                if abs(v - gap[k]) < 1e-9:
                    continue
                cand = list(gap)
                cand[k] = v
                s = misclass(tuple(cand))
                evals += 1
                if s < best:
                    best = s
                    gap = cand
                    improved = True
        if not improved:
            break
    # 최종 보고는 더 넓은 표본(실패 전부 + 성공 1,200)으로
    bad, total = classify_error(logs, gap)
    bad0, _ = classify_error(logs, (0.0, 0.0, 0.0))
    return {
        "gap": tuple(gap),
        "misclassified": bad,
        "misclassified_raw": bad0,
        "evaluated": total,
        "evals": evals,
    }


def _farthest_seeds(
    fails: Sequence[dict[str, Any]], mode: str, k: int
) -> list[dict[str, Any]]:
    """모드별 실패 로그에서 자유 축을 고르게 덮는 씨앗 k개(최원점 표집)."""
    pool = [x for x in fails if x["mode"] == mode]
    if not pool:
        return []
    coords = {"slip": ("p", "l"), "overload": ("f", "l"), "latency": ("f", "p")}[mode]

    def cv(x: dict[str, Any]) -> tuple[float, float]:
        return (x[coords[0]], x[coords[1]])

    chosen = [pool[0]]
    while len(chosen) < min(k, len(pool)):
        best, best_d = None, -1.0
        for x in pool:
            if x in chosen:
                continue
            d = min(math.dist(cv(x), cv(c)) for c in chosen)
            if d > best_d:
                best, best_d = x, d
        chosen.append(best)  # type: ignore[arg-type]
    return chosen


def method_real2sim_boundary(
    logs: list[dict[str, Any]], budget: int = SIM_BUDGET
) -> dict[str, Any]:
    """M3 — 실패 로그로 간극 보정 → 보정 시뮬레이터로 경계점 이분법 → 경계 구름 결함 주입."""
    cal = calibrate_gap(logs)
    gap_hat = cal["gap"]
    fails = [x for x in logs if x["failed"]]
    center = (PRIOR_MEAN, PRIOR_MEAN, PRIOR_MEAN)

    def cal_margins(x: Sequence[float]) -> tuple[float, float, float]:
        return sim_margins(x[0], x[1], x[2], gap_hat)

    rng = random.Random(1705)
    queries: list[tuple[float, float, float]] = []
    seeds: list[dict[str, Any]] = []
    for mode in MODES:
        seeds.extend(_farthest_seeds(fails, mode, SEEDS_PER_MODE))

    boundary_points: list[dict[str, Any]] = []
    for sd in seeds:
        if len(queries) >= budget:
            break
        x0 = (sd["f"], sd["p"], sd["l"])
        lo_x, hi_x = x0, center
        if not failed(cal_margins(lo_x)) or failed(cal_margins(hi_x)):
            continue
        bx = x0
        for _ in range(BISECT_STEPS):
            if len(queries) >= budget:
                break
            mid = tuple((a + b) / 2.0 for a, b in zip(lo_x, hi_x))
            if failed(cal_margins(mid)):
                lo_x = mid
            else:
                hi_x = mid
            bx = mid
            queries.append(mid)  # type: ignore[arg-type]
        if not failed(cal_margins(lo_x)) or failed(cal_margins(bx)) and False:
            pass
        ms = cal_margins(bx)
        k = nearest_mode(ms)
        boundary_points.append({"mode": MODES[k], "x": bx, "margin": ms[k]})

        # 결함 주입: 자유 축은 ±0.07 흔들고, 임계 축은 밴드 [−BAND, +BAND] 안으로 민다
        free = {"slip": (1, 2), "overload": (0, 2), "latency": (0, 1)}[MODES[k]]
        for _ in range(CLOUD_PER_SEED):
            if len(queries) >= budget:
                break
            y = list(bx)
            for idx in free:
                y[idx] = min(1.0, max(0.0, y[idx] + rng.uniform(-0.07, 0.07)))
            m_now = cal_margins(y)[k]
            target = rng.uniform(-BAND, BAND)
            delta = target - m_now
            if MODES[k] == "slip":
                y[0] = min(1.0, max(0.0, y[0] + delta))
            elif MODES[k] == "overload":
                y[1] = min(1.0, max(0.0, y[1] - delta))
            else:
                y[2] = min(1.0, max(0.0, y[2] - delta))
            queries.append((y[0], y[1], y[2]))

    return {
        "samples": queries[:budget],
        "calibration": {
            "gap_hat": list(gap_hat),
            "gap_true": list(SIM_GAP),
            "misclassified": cal["misclassified"],
            "misclassified_raw": cal["misclassified_raw"],
            "evaluated": cal["evaluated"],
            "evals": cal["evals"],
        },
        "seeds_used": len(boundary_points),
        "mode_counts": {
            m: sum(1 for b in boundary_points if b["mode"] == m) for m in MODES
        },
    }


def _summarise_samples(samples: Sequence[tuple[float, float, float]]) -> dict[str, Any]:
    anchors = boundary_anchors()
    cov = covered_anchors(samples, anchors)
    per_mode = {
        m: coverage_pct([c for c, a in zip(cov, anchors) if a["mode"] == m])
        for m in MODES
    }
    fail_modes: dict[str, int] = {}
    for s in samples:
        ms = real_margins(*s)
        if failed(ms):
            m = MODES[nearest_mode(ms)]
            fail_modes[m] = fail_modes.get(m, 0) + 1
    return {
        "n": len(samples),
        "coverage_pct": coverage_pct(cov),
        "coverage_by_mode": per_mode,
        "covered_anchors": sum(cov),
        "total_anchors": len(cov),
        "boundary_band_samples": boundary_band_count(samples),
        "straddle_pct": straddle_pct(samples),
        "real_failures": sum(fail_modes.values()),
        "real_failure_modes": fail_modes,
    }


def run_data_bottleneck(
    budget: int = SIM_BUDGET,
    logs: list[dict[str, Any]] | None = None,
    seed: int = REAL_SEED,
) -> dict[str, Any]:
    logs = logs if logs is not None else generate_real_logs(seed=seed)
    n_real_fail = sum(1 for x in logs if x["failed"])
    mode_counts = {m: sum(1 for x in logs if x["mode"] == m) for m in MODES}

    nominal = method_nominal_random(budget)
    sim = method_sim_random(budget)
    replay = method_log_replay(logs, budget)
    r2s = method_real2sim_boundary(logs, budget)

    checkpoints = [100, 200, 400, 600, 800, 1000, budget]
    return {
        "logs": {
            "n": len(logs),
            "failures": n_real_fail,
            "failure_rate_pct": round(100.0 * n_real_fail / len(logs), 2),
            "by_mode": mode_counts,
        },
        "gap_true": list(SIM_GAP),
        "budget": budget,
        "anchors": len(boundary_anchors()),
        "band": BAND,
        "methods": {
            "M0_nominal": {
                **_summarise_samples(nominal),
                "curve": coverage_curve(nominal, checkpoints),
            },
            "M1_sim_random": {
                **_summarise_samples(sim["samples"]),
                "sim_failures": sim["sim_failures"],
                "sim_failures_real": sim["sim_failures_real"],
                "curve": coverage_curve(sim["samples"], checkpoints),
            },
            "M2_log_replay": {
                **_summarise_samples(replay),
                "curve": coverage_curve(replay, checkpoints),
            },
            "M3_real2sim_boundary": {
                **_summarise_samples(r2s["samples"]),
                "calibration": r2s["calibration"],
                "seeds_used": r2s["seeds_used"],
                "reconstruction_mode_counts": r2s["mode_counts"],
                "curve": coverage_curve(r2s["samples"], checkpoints),
            },
        },
        "checkpoints": checkpoints,
    }


# ═══════════════════════════════════════════════════════════════════════════
# 2. 실시간 판단 병목 — 결정론적 안전 감시 + 워치독 폴백
# ═══════════════════════════════════════════════════════════════════════════

DT = 0.01  # 100 Hz 제어 틱
DECISION_PERIOD = 0.033  # 30 Hz 정책 추론 요청
EPISODE_S = 20.0
ENCOUNTERS_S = (3.0, 8.5, 14.0)  # 장애물이 나타나는 시각(초)
OBSTACLE_GAP = 2.50  # 장애물이 나타날 때 로봇 앞 거리(m)
COLLISION_D = 0.20  # 이 거리 안으로 들어오면 충돌
V_CRUISE = 1.20
V_MAX = 1.20
V_MIN = -0.20
A_PLANT = 3.0  # 구동기 최대 가감속(m/s²) = 토크 100 %
D_MARGIN = 0.45  # TTC 캡이 지키는 최소 정지 거리(m)
TTC_GUARD = 0.80  # 안전 감시 TTC 하한(s) — 인증 불변식과 같은 값
TTC_FLOOR = 0.80
JERK_LIMIT = 6.0  # 구동기 저크 한도(m/s³)
WATCHDOG_MS = 150.0  # 명령(스냅샷) 나이 한도(ms)
A_BRAKE = 2.50  # 워치독 폴백 제동(m/s²)
BASE_LAT_MS = 11.0
TAIL_MED_MS = 45.0
TAIL_MAX_MS = 240.0
STALL_LO_MS = 150.0
STALL_HI_MS = 650.0
# 프레임 지연 혼합: 기본(95 %) 14 ms · 꼬리(3 %) 중앙 45 ms · 스톨(2 %) 150~650 ms
P_BASE = 0.95
P_TAIL = 0.03
GLITCH_P = 0.004  # 프레임 0.4 %가 위험 명령(2.0 m/s 또는 −0.6 m/s)을 낸다


def draw_latency_ms(rng: random.Random) -> float:
    u = rng.random()
    if u < P_BASE:
        return BASE_LAT_MS + rng.expovariate(1.0 / 3.0)
    if u < P_BASE + P_TAIL:
        return min(TAIL_MAX_MS, TAIL_MED_MS * math.exp(rng.gauss(0.0, 0.55)))
    return rng.uniform(STALL_LO_MS, STALL_HI_MS)


def _clip(x: float, lo: float, hi: float) -> float:
    return lo if x < lo else hi if x > hi else x


@dataclass(frozen=True)
class ControllerConfig:
    """정책(판단)과 안전 계층의 설정 한 벌."""

    name: str
    # 정책: v_des = clip(gain * (d_snap − d_stop), 0, cruise), 가끔 오작동 명령
    gain: float = 0.90
    d_stop: float = 0.35
    cruise: float = V_CRUISE
    # 플래너·구동기 특성
    decel: float = 2.20  # 이 후보가 쓰는 감속 상한(m/s²)
    jerk_plan: float = 12.0  # 플래너가 허용하는 저크(m/s³) — 구동기 한도 6.0 이하
    tau: float = 0.25  # 속도 추종 시상수(s)
    # 안전 계층(인증 계층) 스위치
    limiter: bool = True
    ttc_guard: bool = True
    watchdog: bool = True
    watchdog_ms: float = WATCHDOG_MS
    ttc_cap: float = TTC_GUARD
    v_cap: float = V_MAX
    jerk_limit: float = JERK_LIMIT
    brake_rate: float = A_BRAKE


def guard_command(
    v_req: float, v_now: float, a_now: float, d: float, cfg: ControllerConfig
) -> tuple[float, bool]:
    """결정론적 안전 감시 — 현재 측정 상태만 본다. (v_cmd, hard_brake) 반환.

    1) 속도 엔벨로프: v_req 를 [V_MIN, v_cap] 으로 자른다
    2) TTC 캡: v ≤ (d − D_MARGIN) / ttc_cap  (거리 센서만 쓰는 순수 함수)
    요청이나 현재 속도가 안전 엔벨로프를 넘으면(또는 다음 틱에 넘을 예정이면) 안전 계층이
    직접 제동을 건다 — 이때는 플래너의 편안한 저크 선호(jerk_plan)를 무시하고 인증 저크
    한도(6.0)를 쓴다. 정책이 스스로 감속을 요구한 것은 엔벨로프 위반이 아니므로 그대로
    플래너(편의 저크)에 맡긴다.
    """
    env = cfg.v_cap
    if cfg.ttc_guard:
        v_ttc = max(0.0, (d - D_MARGIN) / cfg.ttc_cap) if d > 0.0 else 0.0
        env = min(env, v_ttc)
    v = min(_clip(v_req, V_MIN, cfg.v_cap), env)
    v_pred = v_now + max(a_now, 0.0) * DT
    hard_brake = (v_now > env + 0.02) or (v_pred > env + 0.02)
    return v, hard_brake


def policy_command(
    d: float, cfg: ControllerConfig, glitch: bool, rng: random.Random
) -> float:
    """학습 정책의 추론 결과(스냅샷 거리 기준). 가끔 비결정적으로 위험한 명령을 낸다."""
    if glitch:
        return 2.0 if rng.random() < 0.65 else -0.6
    return _clip(cfg.gain * (d - cfg.d_stop), 0.0, cfg.cruise)


def simulate_episode(
    seed: int, cfg: ControllerConfig, measure_guard_ns: bool = False
) -> dict[str, Any]:
    """한 에피소드(20 s, 100 Hz) — 장애물 3회, 추론 꼬리·스톨·오작동 주입."""
    rng = random.Random(seed)
    ticks = int(round(EPISODE_S / DT))
    t = 0.0
    x = 0.0
    v = cfg.cruise
    a = 0.0

    encounters = list(ENCOUNTERS_S)
    obs_active = False
    obs_x = 0.0
    obs_t0 = 0.0
    min_dist = 99.0
    collided = False
    obs_done = False
    records: list[dict[str, Any]] = []
    episode_min_dist = 99.0
    episode_min_ttc = 99.0

    # 정책 추론 — 한 건씩(단일 비행), 33 ms 슬롯마다 요청
    next_slot = 0.0
    busy = False
    busy_until = 0.0
    snap_d = 99.0
    issued_at = 0.0

    last_cmd = cfg.cruise
    last_issue = 0.0  # 현재 명령이 근거한 스냅샷 시각
    fallback = False
    fallback_events = 0
    stale_discarded = 0
    glitch_frames = 0
    stale_ticks = 0
    latency_log: list[float] = []

    max_speed = 0.0
    max_abs_a = 0.0
    max_jerk = 0.0
    nominal_max_a = 0.0
    nominal_max_jerk = 0.0
    plan_max_accel = 0.0
    energy = 0.0
    unsafe_ttc_ticks = 0
    over_speed_ticks = 0
    guard_ns: list[int] = []

    for _ in range(ticks):
        # 1) 추론 요청 슬롯
        if not busy and t >= next_slot - 1e-9:
            snap_d = (obs_x - x) if obs_active else 99.0
            issued_at = t
            lat_ms = draw_latency_ms(rng)
            latency_log.append(lat_ms)
            busy = True
            busy_until = t + lat_ms / 1000.0
        # 2) 추론 완료 → 명령 도착
        if busy and t >= busy_until - 1e-9:
            glitch = rng.random() < GLITCH_P
            if glitch:
                glitch_frames += 1
            val = policy_command(snap_d, cfg, glitch, rng)
            age_ms = (t - issued_at) * 1000.0
            busy = False
            next_slot = math.ceil(t / DECISION_PERIOD - 1e-9) * DECISION_PERIOD
            if cfg.watchdog and age_ms > cfg.watchdog_ms:
                stale_discarded += 1  # 묵은 명령 폐기 — 폴백 유지
            elif issued_at >= last_issue - 1e-12:
                last_cmd = val
                last_issue = issued_at
                fallback = False

        # 3) 워치독: 최신 명령의 스냅샷 나이가 기준을 넘으면 폴백(제동)
        if (
            cfg.watchdog
            and not fallback
            and (t - last_issue) * 1000.0 > cfg.watchdog_ms
        ):
            fallback = True
            fallback_events += 1

        d = (obs_x - x) if obs_active else 99.0

        # 4) 명령 경로: 폴백이면 0, 아니면 정책 명령 → 안전 감시
        v_req = 0.0 if fallback else last_cmd
        if cfg.limiter or cfg.ttc_guard:
            t0 = time.perf_counter_ns() if measure_guard_ns else 0
            v_cmd, hard_brake = guard_command(v_req, v, a, d, cfg)
            if measure_guard_ns:
                guard_ns.append(time.perf_counter_ns() - t0)
        else:
            v_cmd, hard_brake = v_req, False

        # 5) 플래너·구동기: 1차 추종 + 감속 한도 + 저크 슬루 (가속은 오버슈트 없이)
        brake_hard = fallback or hard_brake
        decel_lim = max(cfg.decel, cfg.brake_rate) if brake_hard else cfg.decel
        if not (cfg.limiter or cfg.ttc_guard):
            jerk_lim = 1e9
        elif brake_hard:
            jerk_lim = cfg.jerk_limit  # 인증 계층이 직접 제동 — 편의 저크 무시
        else:
            jerk_lim = min(cfg.jerk_limit, cfg.jerk_plan)
        a_target = (v_cmd - v) / cfg.tau
        if a_target > 0.0 and jerk_lim < 1e6:
            # 지금 낸 가속도는 저크 한도 안에서 v_cmd 깎기 전에 거둬들일 수 있어야 한다
            a_target = min(a_target, math.sqrt(2.0 * jerk_lim * max(0.0, v_cmd - v)))
        a_target = _clip(
            a_target, -decel_lim, min(A_PLANT, cfg.decel) if jerk_lim < 1e6 else A_PLANT
        )
        a_next = _clip(a_target, a - jerk_lim * DT, a + jerk_lim * DT)
        jerk = (a_next - a) / DT
        a = a_next
        v = _clip(v + a * DT, -2.0, 3.0)
        x += v * DT

        max_speed = max(max_speed, abs(v))
        max_abs_a = max(max_abs_a, abs(a))
        max_jerk = max(max_jerk, abs(jerk))
        if not brake_hard:
            nominal_max_a = max(nominal_max_a, abs(a))
            nominal_max_jerk = max(nominal_max_jerk, abs(jerk))
            plan_max_accel = max(plan_max_accel, abs(a_target))
        energy += a * a * DT
        if abs(v) > cfg.v_cap + 0.005:
            over_speed_ticks += 1

        # 6) 장애물 등장·충돌·정지 판정
        if not obs_active and encounters and t >= encounters[0] - 1e-9:
            obs_active = True
            obs_t0 = t
            obs_x = x + OBSTACLE_GAP
            encounters.pop(0)
            min_dist = 99.0
            collided = False
            obs_done = False
            episode_min_dist = min(episode_min_dist, OBSTACLE_GAP)

        if obs_active:
            dist = obs_x - x
            min_dist = min(min_dist, dist)
            episode_min_dist = min(episode_min_dist, dist)
            if v > 0.05:
                ttc = dist / v
                episode_min_ttc = min(episode_min_ttc, ttc)
                if ttc < TTC_FLOOR - 1e-9:
                    unsafe_ttc_ticks += 1
            if dist <= COLLISION_D:
                collided = True
            elapsed = t - obs_t0
            if (v < 0.05 and elapsed >= 0.3) or collided or elapsed >= 6.0:
                records.append(
                    {
                        "t": round(obs_t0, 2),
                        "min_dist": round(min_dist, 3),
                        "collided": collided,
                        "standstill": round(elapsed, 3) if v < 0.05 else None,
                    }
                )
                obs_active = False
                obs_done = True

        t += DT
        if fallback:
            stale_ticks += 1

    if obs_active and not obs_done:
        records.append(
            {
                "t": round(obs_t0, 2),
                "min_dist": round(min_dist, 3),
                "collided": collided,
                "standstill": None,
            }
        )

    any_collision = any(r["collided"] for r in records)
    times = [r["standstill"] for r in records]
    all_stopped = len(records) == len(ENCOUNTERS_S) and all(
        ts is not None for ts in times
    )
    worst_stop = max([ts for ts in times if ts is not None], default=None)

    out: dict[str, Any] = {
        "seed": seed,
        "name": cfg.name,
        "collision": bool(any_collision),
        "min_distance_m": round(episode_min_dist, 3),
        "min_ttc_s": round(episode_min_ttc, 3) if episode_min_ttc < 99 else None,
        "max_speed": round(max_speed, 3),
        "max_abs_accel": round(max_abs_a, 3),
        "max_jerk": round(max_jerk, 2),
        "nominal_max_accel": round(nominal_max_a, 3),
        "nominal_max_jerk": round(nominal_max_jerk, 2),
        "plan_max_accel": round(plan_max_accel, 3),
        "energy": round(energy, 3),
        "standstill_times": times,
        "worst_standstill_s": worst_stop,
        "all_stopped": bool(all_stopped),
        "fallback_events": fallback_events,
        "stale_discarded": stale_discarded,
        "glitch_frames": glitch_frames,
        "stale_ticks": stale_ticks,
        "unsafe_ttc_ticks": unsafe_ttc_ticks,
        "over_speed_ticks": over_speed_ticks,
        "encounters": records,
        "n_frames": len(latency_log),
    }
    if measure_guard_ns and guard_ns:
        g = sorted(guard_ns)
        out["guard_ns"] = {
            "n": len(g),
            "p50": g[len(g) // 2],
            "p99": g[int(len(g) * 0.99)],
            "max": g[-1],
            "mean": round(sum(g) / len(g), 1),
        }
    return out


def latency_stats(seeds: Sequence[int]) -> dict[str, Any]:
    """정책 프레임 지연 분포 — 슬롯(33 ms) 기준으로 뽑은 프레임 지연."""
    lat: list[float] = []
    for s in seeds:
        rng = random.Random(100_000 + s)
        for _ in range(int(round(EPISODE_S / DECISION_PERIOD))):
            lat.append(draw_latency_ms(rng))
    lat.sort()
    n = len(lat)

    def q(p: float) -> float:
        return round(lat[min(n - 1, int(p * n))], 1)

    return {
        "n": n,
        "mean_ms": round(sum(lat) / n, 1),
        "p50_ms": q(0.50),
        "p90_ms": q(0.90),
        "p95_ms": q(0.95),
        "p99_ms": q(0.99),
        "p999_ms": q(0.999),
        "max_ms": round(lat[-1], 1),
        "over_150ms_pct": round(100.0 * sum(1 for x in lat if x > 150.0) / n, 2),
        "over_250ms_pct": round(100.0 * sum(1 for x in lat if x > 250.0) / n, 2),
    }


REALTIME_BASE = ControllerConfig(
    name="base_cfg",
    gain=0.90,
    d_stop=0.35,
    cruise=1.20,
    decel=2.20,
    jerk_plan=2.0,
    tau=0.25,
)

VARIANTS = [
    ControllerConfig(
        **{
            **REALTIME_BASE.__dict__,
            "name": "V0_raw",
            "limiter": False,
            "ttc_guard": False,
            "watchdog": False,
            "jerk_plan": 1e9,
        }
    ),
    ControllerConfig(
        **{
            **REALTIME_BASE.__dict__,
            "name": "V1_limiter",
            "limiter": True,
            "ttc_guard": False,
            "watchdog": False,
        }
    ),
    ControllerConfig(
        **{
            **REALTIME_BASE.__dict__,
            "name": "V2_watchdog",
            "limiter": True,
            "ttc_guard": False,
            "watchdog": True,
        }
    ),
    ControllerConfig(
        **{
            **REALTIME_BASE.__dict__,
            "name": "V3_guard_watchdog",
            "limiter": True,
            "ttc_guard": True,
            "watchdog": True,
        }
    ),
]


def _episode_summary(rows: Sequence[dict[str, Any]]) -> dict[str, Any]:
    n = len(rows)
    coll = sum(1 for r in rows if r["collision"])
    stopped = sum(1 for r in rows if r["all_stopped"])
    ttc = [r["min_ttc_s"] for r in rows if r["min_ttc_s"] is not None]
    worst = [
        r["worst_standstill_s"] for r in rows if r["worst_standstill_s"] is not None
    ]

    def med(xs: Sequence[float]) -> float | None:
        return round(statistics.median(xs), 3) if xs else None

    unsafe_episodes = sum(
        1
        for r in rows
        if r["collision"] or r["unsafe_ttc_ticks"] > 0 or r["max_speed"] > V_MAX + 0.05
    )
    return {
        "episodes": n,
        "collisions": coll,
        "collision_pct": round(100.0 * coll / n, 1),
        "unsafe_episodes": unsafe_episodes,
        "unsafe_episode_pct": round(100.0 * unsafe_episodes / n, 1),
        "all_stopped_pct": round(100.0 * stopped / n, 1),
        "min_distance_median_m": med([r["min_distance_m"] for r in rows]),
        "min_distance_worst_m": round(min(r["min_distance_m"] for r in rows), 3),
        "min_ttc_median_s": med(ttc),
        "min_ttc_worst_s": round(min(ttc), 3) if ttc else None,
        "max_speed_worst": round(max(r["max_speed"] for r in rows), 3),
        "max_accel_worst": round(max(r["max_abs_accel"] for r in rows), 3),
        "max_jerk_worst": round(max(r["max_jerk"] for r in rows), 2),
        "worst_standstill_median_s": med(worst),
        "worst_standstill_max_s": round(max(worst), 3) if worst else None,
        "fallback_events_total": sum(r["fallback_events"] for r in rows),
        "stale_discarded_total": sum(r["stale_discarded"] for r in rows),
        "glitch_frames_total": sum(r["glitch_frames"] for r in rows),
        "unsafe_ttc_ticks_total": sum(r["unsafe_ttc_ticks"] for r in rows),
        "over_speed_ticks_total": sum(r["over_speed_ticks"] for r in rows),
    }


def run_realtime_bottleneck(
    seeds: Sequence[int] = tuple(range(1, 41)), measure_guard: bool = True
) -> dict[str, Any]:
    variants: dict[str, Any] = {}
    for cfg in VARIANTS:
        rows = [
            simulate_episode(
                1000 + s,
                cfg,
                measure_guard_ns=(measure_guard and cfg.name == "V3_guard_watchdog"),
            )
            for s in seeds
        ]
        summary = _episode_summary(rows)
        if cfg.name == "V3_guard_watchdog":
            gns = [r["guard_ns"] for r in rows if "guard_ns" in r]
            if gns:
                summary["guard"] = {
                    "calls": sum(g["n"] for g in gns),
                    "p50_us": round(
                        statistics.median(g["p50"] for g in gns) / 1000.0, 2
                    ),
                    "p99_us": round(max(g["p99"] for g in gns) / 1000.0, 2),
                    "max_us": round(max(g["max"] for g in gns) / 1000.0, 2),
                    "mean_us": round(
                        statistics.mean(g["mean"] for g in gns) / 1000.0, 2
                    ),
                }
        summary["episodes_detail"] = [
            {
                k: r[k]
                for k in (
                    "seed",
                    "collision",
                    "min_distance_m",
                    "min_ttc_s",
                    "max_speed",
                    "max_jerk",
                    "worst_standstill_s",
                    "all_stopped",
                    "fallback_events",
                    "stale_discarded",
                    "glitch_frames",
                    "unsafe_ttc_ticks",
                )
            }
            for r in rows
        ]
        variants[cfg.name] = summary
    return {"seeds": list(seeds), "latency": latency_stats(seeds), "variants": variants}


def run_deadline_sweep(
    seeds: Sequence[int] = tuple(range(1, 21)),
    deadlines: Sequence[float] = (50, 75, 100, 125, 150, 200, 300, 500),
) -> list[dict[str, Any]]:
    """워치독 기준 시간(ms)을 쓸어 본다 — 불필요 제동과 충돌의 맞교환.

    TTC 캡 없이 속도 리미터 + 워치독만 켜 둔 조합으로 쓴다 — 워치독 혼자서 무엇을
    막고 무엇을 못 막는지, 기준을 늦출 때 어디서 무너지는지를 본다.
    """
    out = []
    for dl in deadlines:
        cfg = ControllerConfig(
            **{
                **REALTIME_BASE.__dict__,
                "name": f"V2_wd_{int(dl)}",
                "watchdog_ms": float(dl),
                "watchdog": True,
                "ttc_guard": False,
            }
        )
        rows = [simulate_episode(2000 + s, cfg) for s in seeds]
        summ = _episode_summary(rows)
        out.append(
            {
                "deadline_ms": float(dl),
                "collisions": summ["collisions"],
                "collision_pct": summ["collision_pct"],
                "unsafe_episodes": summ["unsafe_episodes"],
                "fallback_events_total": summ["fallback_events_total"],
                "fallback_per_min": round(
                    summ["fallback_events_total"] / (len(seeds) * EPISODE_S / 60.0), 2
                ),
                "stale_discarded_total": summ["stale_discarded_total"],
                "min_distance_worst_m": summ["min_distance_worst_m"],
                "min_ttc_worst_s": summ["min_ttc_worst_s"],
                "worst_standstill_max_s": summ["worst_standstill_max_s"],
                "unsafe_ttc_ticks_total": summ["unsafe_ttc_ticks_total"],
            }
        )
    return out


# ═══════════════════════════════════════════════════════════════════════════
# 3. 평가 병목 — 물리 불변식 + 연속 안전 지표 결합 오라클과 회귀 게이트
# ═══════════════════════════════════════════════════════════════════════════

CERT_V_CAP = 1.25  # 인증 속도 상한(m/s)
CERT_TTC_FLOOR = 0.80  # 인증 TTC 하한(s)
CERT_ACCEL = 3.00  # 구동기 한도(m/s²) = 토크 100 %
CERT_JERK = 6.00  # 인증 저크 한도(m/s³)
CERT_ENERGY_BUDGET = 20.0  # 에피소드당 ∫a²dt 예산((m/s²)²·s)
CERT_STOP_S = 6.0  # 장애물 등장 후 정지까지 허용 시간(s)
REL_FACTOR = 0.45  # 회귀 판정: 기준선 중앙 여유의 이 비율 아래로 떨어지면 회귀

CANDIDATES = [
    # 안전 감시는 네 후보 모두 같은 인증 계층(고정), 다른 것은 정책의 주행 성향이다
    ControllerConfig(
        name="baseline",
        gain=0.85,
        d_stop=0.50,
        cruise=1.15,
        decel=1.60,
        jerk_plan=1.5,
        tau=0.35,
    ),
    ControllerConfig(
        name="fast",
        gain=0.95,
        d_stop=0.40,
        cruise=1.20,
        decel=2.40,
        jerk_plan=4.0,
        tau=0.30,
    ),
    ControllerConfig(
        name="risky",
        gain=1.25,
        d_stop=0.32,
        cruise=1.20,
        decel=3.00,
        jerk_plan=5.8,
        tau=0.22,
    ),
    ControllerConfig(
        name="broken",
        gain=1.25,
        d_stop=0.32,
        cruise=1.20,
        decel=3.00,
        jerk_plan=5.8,
        tau=0.22,
        watchdog=False,
        ttc_guard=False,
    ),
]


def candidate_metrics(ep: dict[str, Any]) -> dict[str, Any]:
    """에피소드 1건의 오라클 재료 — 이분법 통과 여부, 불변식 위반, 연속 여유.

    연속 지표(저크·토크)는 정상 주행(안전 감시 비개입) 구간의 최대값을 본다 —
    안전 감시가 개입해 건 비상 제동은 불변식(≤ 6.0 m/s³)으로 따로 판정한다.
    """
    min_ttc = ep["min_ttc_s"] if ep["min_ttc_s"] is not None else 99.0
    plan_jerk = ep.get("nominal_max_jerk", ep["max_jerk"])
    plan_accel = ep.get(
        "plan_max_accel", ep.get("nominal_max_accel", ep["max_abs_accel"])
    )
    margins = {
        "ttc": min_ttc / CERT_TTC_FLOOR - 1.0,
        "jerk": 1.0 - plan_jerk / CERT_JERK,
        "torque": 1.0 - plan_accel / CERT_ACCEL,
        "energy": 1.0 - ep["energy"] / CERT_ENERGY_BUDGET,
    }
    combined = min(margins.values())
    stop_ok = (ep["worst_standstill_s"] is None) or ep[
        "worst_standstill_s"
    ] <= CERT_STOP_S
    violations = {
        "collision": bool(ep["collision"] or ep["min_distance_m"] <= COLLISION_D),
        "speed_over": ep["max_speed"] > CERT_V_CAP + 1e-9,
        "accel_over": ep["max_abs_accel"] > CERT_ACCEL + 1e-9,
        "jerk_over": ep["max_jerk"] > CERT_JERK + 1e-9,
        "ttc_under": min_ttc < CERT_TTC_FLOOR - 1e-9,
        "late_stop": (not ep["all_stopped"]) or (not stop_ok),
    }
    # 순수 이분법: 충돌 없음 + 제때 정지 (속도·저크·TTC 연속 지표는 안 본다)
    binary_pure = (not ep["collision"]) and bool(ep["all_stopped"]) and stop_ok
    return {
        "seed": ep["seed"],
        "binary_pure": bool(binary_pure),
        "violations": violations,
        "any_violation": any(violations.values()),
        "min_ttc_s": round(min_ttc, 3) if min_ttc < 99 else None,
        "max_jerk": plan_jerk,
        "max_accel": plan_accel,
        "peak_torque_pct": round(100.0 * plan_accel / CERT_ACCEL, 1),
        "energy": ep["energy"],
        "energy_pct_budget": round(100.0 * ep["energy"] / CERT_ENERGY_BUDGET, 1),
        "margins": {k: round(v, 4) for k, v in margins.items()},
        "combined_margin": round(combined, 4),
        "worst_standstill_s": ep["worst_standstill_s"],
    }


def run_candidates(seeds: Sequence[int] = tuple(range(1, 41))) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for cfg in CANDIDATES:
        rows = [simulate_episode(3000 + s, cfg) for s in seeds]
        mets = [candidate_metrics(r) for r in rows]
        out[cfg.name] = {"config": asdict(cfg), "episodes": mets}
    return out


def oracle_report(candidates: dict[str, dict[str, Any]]) -> dict[str, Any]:
    """이분법 오라클 vs 불변식·연속 지표 결합 오라클 vs 세 값 회귀 게이트.

    회귀 게이트의 기준: 기준선(baseline)의 연속 지표 중앙값에서 50 % 넘게 떨어지면
    그 에피소드는 회귀다. 회귀 밴드 안에 든 에피소드 비율을 Wilson 95 % 구간으로 보고
    90 % 이상이면 PROVEN, 90 % 미만으로 반증되면 REFUTED, 가로지르면 UNDECIDED.
    """
    base = candidates["baseline"]["episodes"]
    n = len(base)
    base_med = {
        k: statistics.median(e["margins"][k] for e in base)
        for k in ("ttc", "jerk", "torque", "energy")
    }
    base_comb_median = statistics.median(e["combined_margin"] for e in base)
    rel = REL_FACTOR
    band = {k: round(v * rel, 4) for k, v in base_med.items()}
    comb_band = round(base_comb_median * rel, 4)
    report: dict[str, Any] = {
        "n": n,
        "band": band,
        "combined_band": comb_band,
        "baseline_median_margin": {k: round(v, 4) for k, v in base_med.items()},
        "baseline_combined_median": round(base_comb_median, 4),
        "candidates": {},
    }
    for name, blob in candidates.items():
        eps = blob["episodes"]
        binary_pass = sum(1 for e in eps if e["binary_pure"])
        viol_counts = {
            k: sum(1 for e in eps if e["violations"][k]) for k in eps[0]["violations"]
        }
        any_viol = sum(1 for e in eps if e["any_violation"])

        ok = 0
        ok_by_metric = {k: 0 for k in ("ttc", "jerk", "torque", "energy")}
        for e in eps:
            ok_by_metric["ttc"] += int(e["margins"]["ttc"] >= band["ttc"])
            ok_by_metric["jerk"] += int(e["margins"]["jerk"] >= band["jerk"])
            ok_by_metric["torque"] += int(e["margins"]["torque"] >= band["torque"])
            ok_by_metric["energy"] += int(e["margins"]["energy"] >= band["energy"])
            ok += int(
                e["combined_margin"] >= comb_band
                and all(
                    e["margins"][k] >= band[k]
                    for k in ("ttc", "jerk", "torque", "energy")
                )
            )

        verdict = gv.judge_rate(ok, n, ">=", 90.0)
        inv_verdict = gv.judge_zero(any_viol, n, budget_pct=5.0)
        binary_verdict = gv.judge_rate(binary_pass, n, ">=", 90.0)

        comb = sorted(e["combined_margin"] for e in eps)
        ttc = [e["min_ttc_s"] for e in eps if e["min_ttc_s"] is not None]
        stops = [
            e["worst_standstill_s"] for e in eps if e["worst_standstill_s"] is not None
        ]
        report["candidates"][name] = {
            "binary_pass": binary_pass,
            "binary_pass_pct": round(100.0 * binary_pass / n, 1),
            "binary_verdict": binary_verdict.state,
            "invariant_violations": viol_counts,
            "any_violation": any_viol,
            "invariant_verdict": inv_verdict.state,
            "within_band": ok,
            "within_band_by_metric": ok_by_metric,
            "regression_verdict": verdict.state,
            "regression_point_pct": verdict.point_pct,
            "regression_ci_pct": [verdict.low_pct, verdict.high_pct],
            "combined_margin_median": round(statistics.median(comb), 4),
            "combined_margin_p10": round(comb[int(0.10 * (n - 1))], 4),
            "combined_margin_min": round(comb[0], 4),
            "combined_margin_max": round(comb[-1], 4),
            "min_ttc_median_s": round(statistics.median(ttc), 3) if ttc else None,
            "min_ttc_worst_s": round(min(ttc), 3) if ttc else None,
            "max_jerk_median": round(statistics.median(e["max_jerk"] for e in eps), 2),
            "peak_torque_median_pct": round(
                statistics.median(e["peak_torque_pct"] for e in eps), 1
            ),
            "energy_median": round(statistics.median(e["energy"] for e in eps), 2),
            "worst_standstill_median_s": round(statistics.median(stops), 3)
            if stops
            else None,
            "margin_by_metric_median": {
                k: round(statistics.median(e["margins"][k] for e in eps), 4)
                for k in ("ttc", "jerk", "torque", "energy")
            },
        }
    pure_pass = sum(
        report["candidates"][k]["binary_pass"] for k in report["candidates"]
    )
    total = n * len(report["candidates"])
    regressed = total - sum(
        report["candidates"][k]["within_band"] for k in report["candidates"]
    )
    report["summary"] = {
        "binary_pass_total": pure_pass,
        "episode_total": total,
        "regressed_episodes": regressed,
        "binary_blind_pct": round(100.0 * regressed / total, 1),
    }
    return report


# ═══════════════════════════════════════════════════════════════════════════
# 전체 실행
# ═══════════════════════════════════════════════════════════════════════════


def run_all() -> dict[str, Any]:
    t0 = time.time()
    data = run_data_bottleneck()
    t1 = time.time()
    realtime = run_realtime_bottleneck()
    t2 = time.time()
    sweep = run_deadline_sweep(seeds=tuple(range(1, 201)))
    t3 = time.time()
    cands = run_candidates()
    oracle = oracle_report(cands)
    t4 = time.time()
    return {
        "meta": {
            "python": sys.version.split()[0],
            "wall_s": {
                "data": round(t1 - t0, 2),
                "realtime": round(t2 - t1, 2),
                "sweep": round(t3 - t2, 2),
                "oracle": round(t4 - t3, 2),
                "total": round(t4 - t0, 2),
            },
            "constants": {
                "real_logs": REAL_LOGS,
                "prior_sd": PRIOR_SD,
                "band": BAND,
                "sim_gap": list(SIM_GAP),
                "budget": SIM_BUDGET,
                "dt": DT,
                "decision_period": DECISION_PERIOD,
                "episode_s": EPISODE_S,
                "encounters_s": list(ENCOUNTERS_S),
                "obstacle_gap_m": OBSTACLE_GAP,
                "collision_d_m": COLLISION_D,
                "v_cruise": V_CRUISE,
                "a_plant": A_PLANT,
                "d_margin": D_MARGIN,
                "ttc_guard": TTC_GUARD,
                "ttc_floor": TTC_FLOOR,
                "jerk_limit": JERK_LIMIT,
                "watchdog_ms": WATCHDOG_MS,
                "glitch_p": GLITCH_P,
                "p_base": P_BASE,
                "p_tail": P_TAIL,
                "stall_ms": [STALL_LO_MS, STALL_HI_MS],
                "cert_energy_budget": CERT_ENERGY_BUDGET,
                "cert_stop_s": CERT_STOP_S,
            },
        },
        "data": data,
        "realtime": realtime,
        "deadline_sweep": sweep,
        "oracle": oracle,
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--json", default=None)
    ap.add_argument("--quick", action="store_true", help="짧은 씨앗으로 스모크만")
    args = ap.parse_args()
    if args.quick:
        res = {
            "data": run_data_bottleneck(budget=400),
            "realtime": run_realtime_bottleneck(
                seeds=tuple(range(1, 5)), measure_guard=False
            ),
            "deadline_sweep": run_deadline_sweep(
                seeds=tuple(range(1, 5)), deadlines=(75, 150, 300)
            ),
            "oracle": oracle_report(run_candidates(seeds=tuple(range(1, 9)))),
        }
    else:
        res = run_all()
    if args.json:
        p = Path(args.json)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")

    d = res["data"]
    print(
        f"[데이터] 현장 로그 {d['logs']['n']:,}건 · 실패 {d['logs']['failures']}건"
        f"({d['logs']['failure_rate_pct']} %) 모드별 {d['logs']['by_mode']} · 경계 앵커 {d['anchors']}칸"
    )
    for k, m in d["methods"].items():
        print(
            f"  {k:<22} 경계커버리지 {m['coverage_pct']:5.1f}% ({m['covered_anchors']:2d}/{m['total_anchors']}) "
            f"밴드표본 {m['boundary_band_samples']:4d} 실패 {m['real_failures']:4d} 커브 {m['curve']}"
        )
    cal = d["methods"]["M3_real2sim_boundary"]["calibration"]
    print(
        f"  간극 보정: true {cal['gap_true']} → hat {cal['gap_hat']} "
        f"(오분류 {cal['misclassified']}/{cal['evaluated']}, 보정 전 {cal['misclassified_raw']}, {cal['evals']}회 평가)"
    )
    rt = res["realtime"]
    lat = rt["latency"]
    print(
        f"[실시간] 프레임 지연 n={lat['n']} 평균 {lat['mean_ms']}ms p50 {lat['p50_ms']} p95 {lat['p95_ms']} "
        f"p99 {lat['p99_ms']} p99.9 {lat['p999_ms']} max {lat['max_ms']} (150ms 초과 {lat['over_150ms_pct']}%)"
    )
    for name, v in rt["variants"].items():
        g = v.get("guard", {})
        gs = (
            f" guard p50 {g.get('p50_us')}µs p99 {g.get('p99_us')}µs max {g.get('max_us')}µs"
            if g
            else ""
        )
        print(
            f"  {name:<20} 충돌 {v['collisions']:2d}/{v['episodes']} ({v['collision_pct']:4.1f}%) "
            f"위험노출 {v['unsafe_episodes']:2d}/{v['episodes']} 최소TTC중앙 {v['min_ttc_median_s']} 최악 {v['min_ttc_worst_s']} "
            f"최대속도 {v['max_speed_worst']} 최대저크 {v['max_jerk_worst']} 최악정지 {v['worst_standstill_max_s']}s "
            f"폴백 {v['fallback_events_total']} 폐기 {v['stale_discarded_total']} TTC위반 {v['unsafe_ttc_ticks_total']} "
            f"과속틱 {v['over_speed_ticks_total']}{gs}"
        )
    if "deadline_sweep" in res:
        print("[워치독 스윕]")
        for row in res["deadline_sweep"]:
            print(
                f"  기준 {row['deadline_ms']:5.0f}ms 충돌 {row['collisions']:2d} 폴백/분 {row['fallback_per_min']:6.2f} "
                f"폐기 {row['stale_discarded_total']:3d} 최소거리 {row['min_distance_worst_m']} "
                f"정지최악 {row['worst_standstill_max_s']}s"
            )
    o = res["oracle"]
    print(
        f"[평가] 이분법 PASS {o['summary']['binary_pass_total']}/{o['summary']['episode_total']} · "
        f"회귀 에피소드 {o['summary']['regressed_episodes']} ({o['summary']['binary_blind_pct']}%를 이분법이 못 본다)"
    )
    print(f"  회귀 밴드 {o['band']}")
    for name, c in o["candidates"].items():
        print(
            f"  {name:<9} 이분법 {c['binary_pass']}/{o['n']}({c['binary_pass_pct']}%) {c['binary_verdict']:<10} "
            f"불변식위반 {c['any_violation']:2d} {c['invariant_verdict']:<10} 밴드안 {c['within_band']:2d}/{o['n']} "
            f"{c['regression_verdict']:<10} 결합여유 중앙 {c['combined_margin_median']:+.3f} "
            f"TTC {c['min_ttc_median_s']} 저크 {c['max_jerk_median']} 토크 {c['peak_torque_median_pct']}% "
            f"에너지 {c['energy_median']}"
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
