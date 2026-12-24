"""Kr00k(CVE-2019-15126) 형태의 상태전이 레이스 재현 시뮬레이터 — 무선 FW QA #2.

Disassociation 이벤트 하나를 펌웨어 타임라인으로 펼쳐서,
"TX 버퍼를 비우는 시점"과 "TK 를 0으로 만드는 시점"의 순서가 뒤집혔을 때
0으로 만든 키로 암호화되어 나가는 프레임이 몇 개인지 센다.

전제(측정값이 아니라 내가 정한 파라미터):
  EVT_MS     0.02  deauth 이벤트가 펌웨어 핸들러에 전달되기까지
  KEYZERO_MS 0.03  TK 제로화 레지스터 쓰기 + read-back 확인
  CMD_MS     0.45  호스트 -> MAC 게이트/flush 명령 왕복 (SDIO)
  FLUSH_MS   0.12  MAC 큐 teardown
  DRAIN_MS   0.21  in-flight A-MPDU 완료까지
  SERVICE_MS 0.07  큐에 남은 프레임 1개 배출 시간(집계 상태)
  PIPE       2     flush 시점에 엔진이 이미 물고 있어 되돌릴 수 없는 프레임 수

실행:
    python3 experiments/wireless/wireless-layer-qa/day2_disassoc_order.py
    python3 experiments/wireless/wireless-layer-qa/day2_disassoc_order.py --json reports/wireless-layer-qa/day2.json
"""

from __future__ import annotations

import argparse
import json
from dataclasses import dataclass
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[3]
OUT = ROOT / "reports" / "wireless-layer-qa"

N_EVENTS = 4000
SEEDS = [201, 202, 203, 204, 205]

EVT_MS = 0.02
KEYZERO_MS = 0.03
CMD_MS = 0.45
FLUSH_MS = 0.12
DRAIN_MS = 0.21
SERVICE_MS = 0.07
PIPE = 2
GATE_FLUSH_MS = EVT_MS + CMD_MS + FLUSH_MS  # 게이트+flush 가 한 명령으로 내려갈 때 0.59
DEFER_MS = 3.00  # 워크큐로 밀린 flush 가 실제로 도는 시각

# 잔여 큐 깊이 분포 (0~12 프레임, 평균 약 3.5)
DEPTH_P = np.array([18, 20, 16, 12, 9, 7, 5, 4, 3, 2, 1.5, 1.0, 0.7], dtype=float)
DEPTH_P = DEPTH_P / DEPTH_P.sum()
DEPTHS = np.arange(len(DEPTH_P))


@dataclass
class Variant:
    key: str
    label: str
    note: str
    zero: float  # TK 제로화 시각 (ms, 이벤트 기준)
    block: float  # 신규 TX 가 실제로 멈추는 시각
    dma: float  # 마지막 in-flight 프레임 전송 완료
    flush_ack: float  # flush 완료 응답이 온 시각


def build_variants() -> list[Variant]:
    a_flush = EVT_MS + KEYZERO_MS + CMD_MS + FLUSH_MS  # 제로화 뒤 flush 명령 -> 0.62
    b_dma = EVT_MS + CMD_MS + DRAIN_MS  # 0.68
    b_flush = b_dma + FLUSH_MS  # 0.80
    return [
        Variant(
            "A",
            "A. 제로화 → flush",
            "핸들러에서 키부터 지우고 flush 명령을 보낸다",
            zero=EVT_MS + KEYZERO_MS,
            block=a_flush,
            dma=a_flush + PIPE * SERVICE_MS,
            flush_ack=a_flush,
        ),
        Variant(
            "B",
            "B. 게이트 → DMA → flush → 제로화",
            "TX 를 먼저 막고 in-flight·flush 를 기다린 뒤 키를 지운다",
            zero=b_flush + KEYZERO_MS,
            block=GATE_FLUSH_MS,
            dma=b_dma,
            flush_ack=b_flush,
        ),
        Variant(
            "C",
            "C. flush ACK 즉시 제로화",
            "flush 응답을 DMA 완료로 착각하고 바로 키를 지운다",
            zero=GATE_FLUSH_MS + KEYZERO_MS,
            block=GATE_FLUSH_MS,
            dma=b_dma,
            flush_ack=GATE_FLUSH_MS,
        ),
        Variant(
            "D",
            "D. flush 를 워크큐로 미룸",
            "핸들러는 키만 지우고 큐 정리는 3 ms 뒤 워커가 한다",
            zero=EVT_MS + KEYZERO_MS,
            block=EVT_MS + GATE_FLUSH_MS + DEFER_MS,
            dma=EVT_MS + GATE_FLUSH_MS + DEFER_MS + PIPE * SERVICE_MS,
            flush_ack=EVT_MS + GATE_FLUSH_MS + DEFER_MS,
        ),
        Variant(
            "E",
            "E. 잔여 큐 0 (참조)",
            "같은 순서(A)지만 이벤트 시점 큐가 비어 있는 경우",
            zero=EVT_MS + KEYZERO_MS,
            block=a_flush,
            dma=a_flush + PIPE * SERVICE_MS,
            flush_ack=a_flush,
        ),
    ]


def sample_events(seed: int, n: int = N_EVENTS) -> tuple[np.ndarray, np.ndarray]:
    rng = np.random.default_rng(seed)
    depth = rng.choice(DEPTHS, size=n, p=DEPTH_P)
    tx0 = rng.uniform(0.0, SERVICE_MS, size=n)  # 첫 잔여 프레임의 위상
    return depth.astype(int), tx0


def event_frames(var: Variant, d: int, t0: float):
    """(전송 시작 시각 배열, 살아남은 프레임, 0 키 프레임) 를 돌려준다.

    큐는 SERVICE 간격으로 엔진을 통과한다. flush ACK 시점에 남은 큐는 버려지지만,
    엔진이 이미 물고 있는 최대 PIPE 개는 예약된 시각에 그대로 나간다.
    프레임이 0 키로 암호화되는 조건 = 전송 시작 시각 >= 제로화 시각.
    """
    if d == 0:
        return np.empty(0), np.empty(0), np.empty(0)
    starts = t0 + np.arange(d) * SERVICE_MS
    # 게이트 도달과 flush 중 먼저 오는 시각 이후로는 엔진에 물린 PIPE 개만 나간다
    stop = min(var.block, var.flush_ack)
    alive = starts < stop + PIPE * SERVICE_MS
    sent = starts[alive]
    leak = sent[sent >= var.zero]
    return starts, sent, leak


def simulate(var: Variant, depth: np.ndarray, tx0: np.ndarray, seed: int) -> dict:
    rng = np.random.default_rng(seed + 700)
    leak_events = leak_frames = leak_max = 0
    dropped_total = 0
    tx_after_flush = 0
    remaining_at_flush = 0.0
    reconnect = []

    for d, t0 in zip(depth, tx0):
        starts, sent, leak = event_frames(var, int(d), float(t0))
        dropped_total += int(d) - len(sent)
        tx_after_flush += int(
            np.sum(starts >= min(var.block, var.flush_ack) + PIPE * SERVICE_MS + 1e-9)
        )
        remaining_at_flush += int(np.sum(starts >= var.flush_ack - 1e-9))
        if leak.size:
            leak_events += 1
            leak_frames += int(leak.size)
            leak_max = max(leak_max, int(leak.size))
        base = 24.0
        if var.key == "D" and d > 0:
            base += 18.0 + rng.normal(0, 4.5)
        elif var.key == "A" and d > 0:
            base += 2.0 + rng.normal(0, 1.5)
        reconnect.append(max(15.0, base + rng.normal(0, 3.2)))

    rec = np.array(reconnect)
    n = len(depth)
    return {
        "seed": seed,
        "events": int(n),
        "leak_events": leak_events,
        "leak_event_pct": 100.0 * leak_events / n,
        "leak_frames": leak_frames,
        "leak_frames_per_event": leak_frames / n,
        "leak_frames_per_leak_event": leak_frames / leak_events if leak_events else 0.0,
        "leak_max": leak_max,
        "dropped_per_event": dropped_total / n,
        "tx_after_block": tx_after_flush,
        "remaining_at_flush": remaining_at_flush / n,
        "reconnect_p50": float(np.percentile(rec, 50)),
        "reconnect_p95": float(np.percentile(rec, 95)),
    }


KEYS = [
    "leak_event_pct",
    "leak_frames",
    "leak_frames_per_event",
    "leak_frames_per_leak_event",
    "leak_max",
    "dropped_per_event",
    "tx_after_block",
    "remaining_at_flush",
    "reconnect_p50",
    "reconnect_p95",
]


def aggregate(var: Variant) -> dict:
    runs = []
    for s in SEEDS:
        depth, tx0 = sample_events(s)
        if var.key == "E":
            depth = np.zeros_like(depth)
        runs.append(simulate(var, depth, tx0, s))
    agg = {
        "key": var.key,
        "label": var.label,
        "note": var.note,
        "zero": var.zero,
        "block": var.block,
        "dma": var.dma,
        "flush_ack": var.flush_ack,
        "window_ms": max(
            0.0, min(var.flush_ack + PIPE * SERVICE_MS, var.dma) - var.zero
        ),
        "metrics": {},
    }
    for k in KEYS:
        vals = np.array([r[k] for r in runs], dtype=float)
        agg["metrics"][k] = {
            "mean": float(vals.mean()),
            "min": float(vals.min()),
            "max": float(vals.max()),
        }
    m = agg["metrics"]
    g = {
        "G1 제로키 프레임 0": m["leak_frames"]["mean"] < 1.0,
        "G2 제로화 > 마지막 DMA 완료": var.zero > var.dma,
        "G3 flush ACK 시점 엔진 idle": var.flush_ack >= var.dma,
        "G4 flush ACK ≤ 1 ms": var.flush_ack <= 1.0,
        "G5 제로화 ≥ 전송 상한": var.zero
        >= min(var.block, var.flush_ack) + PIPE * SERVICE_MS,
        "G6 재연결 p95 ≤ 45 ms": m["reconnect_p95"]["mean"] <= 45.0,
    }
    agg["gates"] = g
    agg["gate_pass"] = sum(1 for v in g.values() if v)
    agg["gate_total"] = len(g)
    return agg


def sweep_flush_wait(
    depth_by_seed: list[np.ndarray], tx0_by_seed: list[np.ndarray]
) -> list[dict]:
    """C 변형에서 'flush ACK 를 얼마나 더 기다렸나'를 0.02~0.40 ms 로 훑는다."""
    base = Variant(
        "C", "C", "", zero=0.0, block=GATE_FLUSH_MS, dma=0.0, flush_ack=GATE_FLUSH_MS
    )
    out = []
    for wait in np.round(np.arange(0.02, 0.42, 0.02), 2):
        base.zero = GATE_FLUSH_MS + float(wait)
        ev = fr = 0
        for depth, tx0 in zip(depth_by_seed, tx0_by_seed):
            for d, t0 in zip(depth, tx0):
                _, _, leak = event_frames(base, int(d), float(t0))
                if leak.size:
                    ev += 1
                    fr += int(leak.size)
        out.append(
            {
                "wait_ms": float(wait),
                "leak_event_pct": 100.0 * ev / (N_EVENTS * len(SEEDS)),
                "leak_frames": fr,
            }
        )
    return out


def depth_curve() -> list[dict]:
    """잔여 큐 깊이 0~12 별 0 키 프레임 평균 (A/C/D, 위상 12분할 평균)."""
    rows = []
    tx0s = np.linspace(0.0, SERVICE_MS, 12, endpoint=False)
    for var in build_variants():
        if var.key == "E":
            continue
        per = []
        for d in DEPTHS:
            tot = 0
            for t0 in tx0s:
                _, _, leak = event_frames(var, int(d), float(t0))
                tot += int(leak.size)
            per.append(tot / len(tx0s))
        rows.append(
            {
                "key": var.key,
                "label": var.label,
                "depth": [int(x) for x in DEPTHS],
                "leak": per,
            }
        )
    return rows


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--json", default="")
    args = ap.parse_args()

    variants = build_variants()
    report = {
        "params": {
            "events_per_seed": N_EVENTS,
            "seeds": SEEDS,
            "evt_ms": EVT_MS,
            "keyzero_ms": KEYZERO_MS,
            "cmd_ms": CMD_MS,
            "flush_ms": FLUSH_MS,
            "drain_ms": DRAIN_MS,
            "service_ms": SERVICE_MS,
            "pipe": PIPE,
            "defer_ms": DEFER_MS,
        },
        "variants": [],
    }

    for var in variants:
        agg = aggregate(var)
        report["variants"].append(agg)
        m = agg["metrics"]
        print(f"[{var.key}] {var.label}")
        print(
            f"    제로화 {var.zero:5.2f} ms / flush ACK {var.flush_ack:5.2f} ms / "
            f"취약 창 {agg['window_ms']:5.2f} ms"
        )
        print(
            f"    0 키 프레임 {m['leak_frames']['mean']:6.0f}개 "
            f"({m['leak_event_pct']['mean']:5.1f}% 이벤트, 최대 {m['leak_max']['mean']:4.1f}/건) | "
            f"flush 드롭 {m['dropped_per_event']['mean']:4.2f}/건 | "
            f"flush ACK 시 잔여 {m['remaining_at_flush']['mean']:5.2f} | "
            f"재연결 p95 {m['reconnect_p95']['mean']:5.1f} ms | 게이트 {agg['gate_pass']}/{agg['gate_total']}"
        )
        for gname, ok in agg["gates"].items():
            print(f"        {'PASS' if ok else 'FAIL'}  {gname}")

    depth_by_seed, tx0_by_seed = [], []
    for s in SEEDS:
        d, t0 = sample_events(s)
        depth_by_seed.append(d)
        tx0_by_seed.append(t0)
    report["sweep"] = sweep_flush_wait(depth_by_seed, tx0_by_seed)
    report["depth_curve"] = depth_curve()

    ok_waits = [r["wait_ms"] for r in report["sweep"] if r["leak_event_pct"] == 0.0]
    if ok_waits:
        print(
            f"\nflush ACK 추가 대기 스윕: 누출 0 이 되는 최소 대기 = {min(ok_waits):.2f} ms "
            f"(DMA 완료까지 남은 시간 {DRAIN_MS - FLUSH_MS:.2f} ms)"
        )

    if args.json:
        p = Path(args.json)
        if not p.is_absolute():
            p = ROOT / p
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(report, ensure_ascii=False, indent=1))
        print("saved", p)


if __name__ == "__main__":
    main()
