"""지터·버스트 유실과 SDK 타임아웃 — 도착 간격 분포, 콜백 지연, 데드라인 초과 상관 재현.

무선 FW QA #6.

모델
  - 120초 세션 동안 앱이 10 ms(100 pps)마다 프레임 하나를 생성한다.
  - 무선 링크는 프레임 단위 재전송(ARQ)을 한다. RTO 안에 도착 확인이 없으면 같은
    프레임을 다시 보낸다(최대 attempts 회). 확인이 오면 더 보내지 않는다.
    확인이 늦게 오면 이미 보낸 재전송이 나중에 도착해 중복이 된다.
  - 손실 모델 두 가지. 첫 시도 손실률은 둘 다 같게 맞춘다(약 1.7 %).
      iid : 매 시도 1.7 % 독립 손실
      GE  : Gilbert-Elliott. 나쁜 구간(평균 120 ms 지수분포) 80 % 손실,
            좋은 구간 0.1 % 손실. 나쁜 구간 사이 간격은 비율에서 역산.
  - 지연: 기본 2.2 ms × 로그노말(σ 0.18). 간섭 스파이크 구간에서는 그 구간에
    걸린 프레임이 같은 큐 지연을 겪는다(구간마다 지수분포 평균 22 ms 추가).
    스파이크는 평균 0.9초 간격, 지속 평균 40 ms.
  - SDK 는 수신 프레임을 바로 올리지 않고 이벤트 루프 틱(batch ms)마다 모아 콜백한다.
    같은 틱에 들어온 프레임은 0.30 ms 씩 순서대로 처리된다(큐 적체).
  - 애플리케이션 데드라인은 생성 후 30 ms. 콜백이 늦으면 초과로 센다.

변형
  A  iid · 지터 없음 · RTO 10 · 배치 0        — 실험실 기준
  B  iid · 지터·스파이크 · RTO 10 · 배치 0
  C  GE  · 지터 없음 · RTO 10 · 배치 0
  D  GE  · 지터·스파이크 · RTO 10 · 배치 8      — 흔한 기본값
  E  GE  · 지터·스파이크 · RTO 60 · 배치 8
  F  GE  · 지터·스파이크 · RTO 60 · 배치 2 · 재시도 4

실행:
    python3 experiments/wireless/day6/sim.py
    python3 experiments/wireless/day6/sim.py --json sim.json
"""

from __future__ import annotations

import argparse
import json
import math
from dataclasses import dataclass
import os
from pathlib import Path

import numpy as np

# 실행 산출물 위치. 기본값은 이 리포의 reports/wireless-day6.
OUT = Path(
    os.environ.get(
        "WIRELESS_DAY6_OUT",
        Path(__file__).resolve().parents[2] / "reports" / "wireless-day6",
    )
)

SESSION_S = 120.0
GEN_MS = 10.0  # 100 pps
DEADLINE_MS = 30.0
BASE_MS = 2.2
BASE_JITTER = 0.03
JITTER_SIGMA = 0.18

BAD_MEAN_MS = 120.0
BAD_MIN_MS = 30.0
BAD_MAX_MS = 400.0
BAD_FRACTION = 0.020
P_BAD = 0.80
P_GOOD = 0.001
P_IID = BAD_FRACTION * P_BAD + (1.0 - BAD_FRACTION) * P_GOOD  # 같은 첫 시도 손실률

SPIKE_MEAN_GAP_MS = 900.0
SPIKE_MEAN_DUR_MS = 40.0
SPIKE_EXTRA_MEAN_MS = 22.0
SPIKE_EXTRA_MIN_MS = 4.0
SPIKE_EXTRA_MAX_MS = 90.0

QUEUE_MAX = 128
SERVICE_MS = 0.30
SEEDS = [601, 602, 603, 604, 605]


@dataclass
class Variant:
    key: str
    label: str
    note: str
    loss_mode: str  # "iid" | "ge"
    jitter: bool
    rto_ms: float
    batch_ms: float
    attempts: int = 3


VARIANTS = [
    Variant(
        "A",
        "A. 실험실 기준",
        "iid 1.7 % · 지터 없음 · RTO 10 · 배치 0",
        "iid",
        False,
        10.0,
        0.0,
    ),
    Variant(
        "B",
        "B. 독립 손실 + 지터",
        "iid 1.7 % · 스파이크 · RTO 10 · 배치 0",
        "iid",
        True,
        10.0,
        0.0,
    ),
    Variant(
        "C",
        "C. 버스트 유실",
        "GE 1.7 % · 지터 없음 · RTO 10 · 배치 0",
        "ge",
        False,
        10.0,
        0.0,
    ),
    Variant(
        "D",
        "D. 버스트 + 지터 (기본값)",
        "GE · 스파이크 · RTO 10 · 배치 8",
        "ge",
        True,
        10.0,
        8.0,
    ),
    Variant(
        "E",
        "E. 버스트 + 지터 · RTO 60",
        "GE · 스파이크 · RTO 60 · 배치 8",
        "ge",
        True,
        60.0,
        8.0,
    ),
    Variant(
        "F",
        "F. 튜닝 (RTO 60 · 배치 2)",
        "GE · 스파이크 · RTO 60 · 배치 2 · 재시도 4",
        "ge",
        True,
        60.0,
        2.0,
        4,
    ),
]


# ───────────────────────────── 구간 생성 ─────────────────────────────
def make_bad_episodes(rng: np.random.Generator, horizon_ms: float) -> np.ndarray:
    """나쁜 구간 (시작, 끝). 좋은 구간 평균 길이는 목표 비율에서 역산한다."""
    good_mean = BAD_MEAN_MS * (1.0 - BAD_FRACTION) / BAD_FRACTION
    t = -rng.exponential(good_mean)
    out: list[tuple[float, float]] = []
    while t < horizon_ms:
        dur = float(np.clip(rng.exponential(BAD_MEAN_MS), BAD_MIN_MS, BAD_MAX_MS))
        out.append((t, t + dur))
        t += dur + rng.exponential(good_mean)
    return np.array(out) if out else np.zeros((0, 2))


def make_spikes(
    rng: np.random.Generator, horizon_ms: float, extra_mean: float = SPIKE_EXTRA_MEAN_MS
) -> np.ndarray:
    """간섭 스파이크 (시작, 끝, 그 구간의 큐 지연)."""
    t = -rng.exponential(SPIKE_MEAN_GAP_MS)
    out: list[tuple[float, float, float]] = []
    while t < horizon_ms:
        dur = float(rng.exponential(SPIKE_MEAN_DUR_MS)) + 2.0
        extra = float(
            np.clip(rng.exponential(extra_mean), SPIKE_EXTRA_MIN_MS, SPIKE_EXTRA_MAX_MS)
        )
        out.append((t, t + dur, extra))
        t += dur + rng.exponential(SPIKE_MEAN_GAP_MS)
    return np.array(out) if out else np.zeros((0, 3))


def in_intervals(intervals: np.ndarray, t: float) -> bool:
    if len(intervals) == 0:
        return False
    i = int(np.searchsorted(intervals[:, 0], t, side="right")) - 1
    return i >= 0 and intervals[i, 0] <= t < intervals[i, 1]


def spike_extra(intervals: np.ndarray, t: float) -> float:
    if len(intervals) == 0:
        return 0.0
    i = int(np.searchsorted(intervals[:, 0], t, side="right")) - 1
    if i >= 0 and intervals[i, 0] <= t < intervals[i, 1]:
        return float(intervals[i, 2])
    return 0.0


# ───────────────────────────── 시뮬레이션 ─────────────────────────────
def simulate(v: Variant, seed: int, keep_arrays: bool = False) -> dict:
    rng = np.random.default_rng(seed)
    n = int(SESSION_S * 1000 / GEN_MS)
    horizon = SESSION_S * 1000 + 2000.0

    bad = make_bad_episodes(rng, horizon) if v.loss_mode == "ge" else np.zeros((0, 2))
    spikes = (
        make_spikes(rng, horizon, SPIKE_EXTRA_MEAN_MS) if v.jitter else np.zeros((0, 3))
    )

    gen_t = np.arange(n) * GEN_MS
    attempts = np.zeros(n, dtype=np.int32)
    dup = np.zeros(n, dtype=np.int32)
    first = np.full(n, np.nan)
    dropped = np.zeros(n, dtype=bool)
    first_lost = np.zeros(n, dtype=bool)
    attempt_loss = 0
    attempt_total = 0
    arrivals: list[tuple[float, int]] = []

    for i in range(n):
        t0 = gen_t[i]
        got: list[float] = []
        for k in range(v.attempts):
            t_tx = t0 + k * v.rto_ms
            attempts[i] += 1
            attempt_total += 1
            if v.loss_mode == "iid":
                lost = bool(rng.random() < P_IID)
            else:
                p = P_BAD if in_intervals(bad, t_tx) else P_GOOD
                lost = bool(rng.random() < p)
            if lost:
                attempt_loss += 1
                if k == 0:
                    first_lost[i] = True
            else:
                d = BASE_MS * math.exp(
                    rng.normal(0.0, JITTER_SIGMA if v.jitter else BASE_JITTER)
                )
                if v.jitter:
                    # 같은 스파이크 구간의 프레임은 같은 큐 지연을 공유한다(±10 % 잔변동)
                    ex = spike_extra(spikes, t_tx)
                    if ex:
                        d += ex * (1.0 + 0.10 * float(rng.standard_normal()))
                got.append(t_tx + d)
                if min(got) <= t_tx + v.rto_ms:
                    break  # 다음 재전송을 예약하기 전에 확인이 왔다
        if not got:
            dropped[i] = True
            continue
        got.sort()
        first[i] = got[0]
        dup[i] = len(got) - 1
        arrivals.append((got[0], i))

    # ── SDK 콜백: 틱마다 모아서 배출 ──
    cb_full = np.full(n, np.nan)
    arrivals.sort()
    queue_peak = 0
    overflow = 0
    batch: list[int] = []
    batch_at = 0.0

    def flush(at: float) -> None:
        nonlocal queue_peak, overflow
        queue_peak = max(queue_peak, len(batch))
        if len(batch) > QUEUE_MAX:
            overflow += len(batch) - QUEUE_MAX
            del batch[QUEUE_MAX:]
        for k, idx in enumerate(batch):
            cb_full[idx] = at + k * SERVICE_MS - gen_t[idx]
        batch.clear()

    for arr_t, idx in arrivals:
        if v.batch_ms <= 0:
            cb_full[idx] = arr_t - gen_t[idx]
            continue
        if not batch:
            batch_at = math.ceil(arr_t / v.batch_ms) * v.batch_ms
        elif arr_t >= batch_at:
            flush(batch_at)
            batch_at = math.ceil(arr_t / v.batch_ms) * v.batch_ms
        batch.append(idx)
    if batch:
        flush(batch_at)

    ok = ~np.isnan(cb_full)
    miss = ok & (cb_full > DEADLINE_MS)

    fa = np.sort(first[~np.isnan(first)])
    gaps = np.diff(fa) if len(fa) > 1 else np.array([0.0])

    sec = (gen_t / 1000.0).astype(int)
    per_sec_miss = np.zeros(int(SESSION_S))
    per_sec_n = np.zeros(int(SESSION_S))
    for s in range(int(SESSION_S)):
        m = (sec == s) & ok
        per_sec_n[s] = m.sum()
        if m.any():
            per_sec_miss[s] = 100.0 * miss[m].sum() / m.sum()

    # 1초 구간의 '30 ms 넘는 도착 간격' 개수와 그 초의 초과율 상관
    per_sec_biggap = np.zeros(int(SESSION_S))
    if len(fa) > 1:
        big = gaps > 30.0
        end_t = fa[1:][big]
        for t_end in end_t:
            k = int(t_end // 1000.0)
            if 0 <= k < int(SESSION_S):
                per_sec_biggap[k] += 1
    valid = per_sec_n > 0
    if (
        valid.sum() > 5
        and np.std(per_sec_biggap[valid]) > 0
        and np.std(per_sec_miss[valid]) > 0
    ):
        corr = float(np.corrcoef(per_sec_biggap[valid], per_sec_miss[valid])[0, 1])
    else:
        corr = 0.0

    retried = attempts > 1
    lost0 = first_lost.sum()

    out = {
        "frames": n,
        "attempt_loss_pct": 100.0 * attempt_loss / attempt_total,
        "first_loss_pct": 100.0 * lost0 / n,
        "attempts_per_frame": attempt_total / n,
        "app_loss_pct": 100.0 * dropped.sum() / n,
        "rescue_pct": 100.0 * (1.0 - dropped.sum() / max(1, int(lost0))),
        "dup_pct": 100.0 * dup.sum() / n,
        "miss_pct": 100.0 * miss.sum() / n,
        "fail_pct": 100.0 * ((~ok) | miss).sum() / n,
        "cb_p50": float(np.percentile(cb_full[ok], 50)) if ok.any() else 0.0,
        "cb_p95": float(np.percentile(cb_full[ok], 95)) if ok.any() else 0.0,
        "cb_p99": float(np.percentile(cb_full[ok], 99)) if ok.any() else 0.0,
        "cb_max": float(np.max(cb_full[ok])) if ok.any() else 0.0,
        "gap_p50": float(np.percentile(gaps, 50)),
        "gap_p95": float(np.percentile(gaps, 95)),
        "gap_p99": float(np.percentile(gaps, 99)),
        "gap_max": float(np.max(gaps)),
        "gaps_over_30": int((gaps > 30.0).sum()),
        "gap_cv": float(np.std(gaps) / np.mean(gaps)) if len(gaps) > 1 else 0.0,
        "worst_1s_miss": float(per_sec_miss.max()),
        "corr_gap_miss": corr,
        "queue_peak": int(queue_peak),
        "overflow": int(overflow),
        "retried_pct": 100.0 * retried.sum() / n,
    }

    if keep_arrays:
        out["_cb"] = cb_full[ok]
        out["_cb_full"] = cb_full
        out["_gaps"] = gaps
        out["_per_sec_miss"] = per_sec_miss
        out["_first"] = first
        out["_dup"] = dup
        out["_dropped"] = dropped
        out["_gen_t"] = gen_t
        out["_attempts"] = attempts
        out["_bad"] = np.array(
            [1 if in_intervals(bad, t) else 0 for t in gen_t], dtype=np.int8
        )
        out["_spike"] = np.array([spike_extra(spikes, t) for t in gen_t])
        out["_sec_biggap"] = per_sec_biggap
        out["_sec_miss"] = per_sec_miss
    return out


KEYS = [
    "frames",
    "attempt_loss_pct",
    "first_loss_pct",
    "attempts_per_frame",
    "app_loss_pct",
    "rescue_pct",
    "dup_pct",
    "miss_pct",
    "fail_pct",
    "cb_p50",
    "cb_p95",
    "cb_p99",
    "cb_max",
    "gap_p50",
    "gap_p95",
    "gap_p99",
    "gap_max",
    "gaps_over_30",
    "gap_cv",
    "worst_1s_miss",
    "corr_gap_miss",
    "queue_peak",
    "overflow",
    "retried_pct",
]


def run_variant(v: Variant, seeds: list[int], arrays: bool = False) -> dict:
    runs = [simulate(v, s, keep_arrays=arrays) for s in seeds]
    agg = {
        "key": v.key,
        "label": v.label,
        "note": v.note,
        "params": {
            "loss_mode": v.loss_mode,
            "jitter": v.jitter,
            "rto_ms": v.rto_ms,
            "batch_ms": v.batch_ms,
            "attempts": v.attempts,
        },
        "metrics": {},
        "arrays": {},
    }
    for k in KEYS:
        vals = np.array([r[k] for r in runs], dtype=float)
        agg["metrics"][k] = {
            "mean": float(vals.mean()),
            "min": float(vals.min()),
            "max": float(vals.max()),
        }
    if arrays:
        for key, field in (
            ("cb_delay", "_cb"),
            ("cb_full", "_cb_full"),
            ("gaps", "_gaps"),
            ("per_sec_miss", "_per_sec_miss"),
            ("first_arrival", "_first"),
            ("dup", "_dup"),
            ("dropped", "_dropped"),
            ("attempts", "_attempts"),
            ("bad", "_bad"),
            ("spike", "_spike"),
            ("sec_biggap", "_sec_biggap"),
            ("sec_miss", "_sec_miss"),
        ):
            agg["arrays"][key] = runs[0][field]
    return agg


def sweep_rto(values: list[float]) -> list[dict]:
    rows = []
    for rto in values:
        v = Variant("R", "R", "", "ge", True, rto, 0.0)
        runs = [simulate(v, s) for s in SEEDS[:4]]
        rows.append(
            {
                "rto": rto,
                "miss": float(np.mean([r["miss_pct"] for r in runs])),
                "drop": float(np.mean([r["app_loss_pct"] for r in runs])),
                "dup": float(np.mean([r["dup_pct"] for r in runs])),
                "p99": float(np.mean([r["cb_p99"] for r in runs])),
                "attempts": float(np.mean([r["attempts_per_frame"] for r in runs])),
            }
        )
    return rows


def sweep_batch(values: list[float]) -> list[dict]:
    """RTO 10(짧은 쪽)에서 배치만 바꿔 링거의 몫을 떼어 본다."""
    rows = []
    for b in values:
        v = Variant("B", "B", "", "ge", True, 10.0, b)
        runs = [simulate(v, s) for s in SEEDS[:4]]
        rows.append(
            {
                "batch": b,
                "miss": float(np.mean([r["miss_pct"] for r in runs])),
                "p50": float(np.mean([r["cb_p50"] for r in runs])),
                "p99": float(np.mean([r["cb_p99"] for r in runs])),
                "wakeups": (1000.0 / b) if b > 0 else 0.0,
            }
        )
    return rows


def sweep_spike(values: list[float]) -> list[dict]:
    """스파이크 큐 지연 크기만 바꾼다(손실은 iid 고정)."""
    rows = []
    for m in values:
        v = Variant("S", "S", "", "iid", True, 10.0, 0.0)
        # make_spikes 기본값을 임시 교체
        global SPIKE_EXTRA_MEAN_MS
        keep = SPIKE_EXTRA_MEAN_MS
        SPIKE_EXTRA_MEAN_MS = m
        runs = [simulate(v, s) for s in SEEDS[:4]]
        SPIKE_EXTRA_MEAN_MS = keep
        rows.append(
            {
                "extra_ms": m,
                "miss": float(np.mean([r["miss_pct"] for r in runs])),
                "p99": float(np.mean([r["cb_p99"] for r in runs])),
                "gap_p99": float(np.mean([r["gap_p99"] for r in runs])),
            }
        )
    return rows


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--json", default="")
    args = ap.parse_args()

    report = {
        "params": {
            "session_s": SESSION_S,
            "gen_ms": GEN_MS,
            "deadline_ms": DEADLINE_MS,
            "base_ms": BASE_MS,
            "jitter_sigma": JITTER_SIGMA,
            "p_iid": P_IID,
            "bad_mean_ms": BAD_MEAN_MS,
            "bad_fraction": BAD_FRACTION,
            "p_bad": P_BAD,
            "p_good": P_GOOD,
            "spike_gap_ms": SPIKE_MEAN_GAP_MS,
            "spike_dur_ms": SPIKE_MEAN_DUR_MS,
            "spike_extra_mean_ms": SPIKE_EXTRA_MEAN_MS,
            "service_ms": SERVICE_MS,
            "queue_max": QUEUE_MAX,
            "seeds": SEEDS,
        },
        "variants": [],
        "sweep_rto": [],
        "sweep_batch": [],
        "sweep_spike": [],
    }

    arrays = {}
    for v in VARIANTS:
        agg = run_variant(v, SEEDS, arrays=True)
        report["variants"].append(agg)
        arrays[v.key] = {k: np.asarray(val) for k, val in agg["arrays"].items()}
        agg["arrays"] = {}
        m = agg["metrics"]
        print(f"[{v.key}] {v.label}  ({v.note})")
        print(
            f"    첫 시도 손실 {m['first_loss_pct']['mean']:.2f} % | 재전송 {m['attempts_per_frame']['mean']:.3f}회/프레임 "
            f"| 구제 {m['rescue_pct']['mean']:.0f} % | 앱 드롭 {m['app_loss_pct']['mean']:.2f} % | 중복 {m['dup_pct']['mean']:.2f} %"
        )
        print(
            f"    콜백 p50 {m['cb_p50']['mean']:.1f} · p95 {m['cb_p95']['mean']:.1f} · p99 {m['cb_p99']['mean']:.1f} ms "
            f"| 초과 {m['miss_pct']['mean']:.2f} % | 실패(드롭+초과) {m['fail_pct']['mean']:.2f} % "
            f"| 최악 1초 {m['worst_1s_miss']['mean']:.1f} % | 상관 r {m['corr_gap_miss']['mean']:.2f}"
        )
        print(
            f"    도착 간격 p50 {m['gap_p50']['mean']:.1f} · p99 {m['gap_p99']['mean']:.1f} ms "
            f"| 30ms 초과 간격 {m['gaps_over_30']['mean']:.0f}개 | 큐 최대 {m['queue_peak']['mean']:.0f}"
        )

    report["sweep_rto"] = sweep_rto([5, 10, 15, 20, 25, 30, 40, 50, 60, 80, 100, 150])
    report["sweep_batch"] = sweep_batch([0.5, 1, 2, 3, 4, 6, 8, 12, 16, 24])
    report["sweep_spike"] = sweep_spike([0.0, 6.0, 12.0, 18.0, 22.0, 30.0, 40.0])
    print(
        "    RTO 스윕 (ms: 초과%/드롭%):",
        "  ".join(
            f"{r['rto']:.0f}:{r['miss']:.1f}/{r['drop']:.1f}"
            for r in report["sweep_rto"]
        ),
    )
    print(
        "    배치 스윕 (ms: p99/초과%):",
        "  ".join(
            f"{r['batch']:g}:{r['p99']:.0f}/{r['miss']:.1f}"
            for r in report["sweep_batch"]
        ),
    )
    print(
        "    스파이크 스윕 (ms: 초과%):",
        "  ".join(
            f"{r['extra_ms']:.0f}:{r['miss']:.1f}" for r in report["sweep_spike"]
        ),
    )

    if args.json:
        p = OUT / args.json
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(report, ensure_ascii=False, indent=1))
        np.savez_compressed(
            OUT / "reports" / "arrays.npz",
            **{
                f"{k}__{name}": arr
                for k, d in arrays.items()
                for name, arr in d.items()
            },
        )
        print("saved", p)


if __name__ == "__main__":
    main()
