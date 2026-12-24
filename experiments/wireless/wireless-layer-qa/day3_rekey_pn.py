"""키 재설치(rekey·4-way msg3 재전송) 경계에서 PN 리셋과 Replay Counter 불일치를 재는 시뮬레이터.

무선 FW QA #3 — KRACK류 rekeying 검증.

모델
  - 세션 300초, 텔레메트리 200 fps (5 ms 간격) = 60,000 프레임
  - 12.5초마다 키 업데이트 이벤트 24회
      * 같은 키 재설치(msg3 재전송) 60 %  → PN 리셋이 위험한 경우
      * 새 키 설치(정상 4-way)      40 %  → PN 0 부터 시작해도 무해
  - 수신 측 replay counter 는 키별로 PN 최댓값을 따라간다(윈도 0).
  - MAC ACK 은 복호화·replay 검사보다 먼저 나가므로, replay 로 버려진 프레임도
    송신 측 카운터에는 '성공'으로 남는다 → 조용한 드롭.

변형
  A_no_guard   재설치 시 송수신 모두 PN/카운터 0  → 같은 키로 nonce 재사용
  B_rx_reset   송신은 PN 유지, 수신 카운터만 0    → 재생 공격 수용
  C_tx_reset   송신 PN 0, 수신 카운터 유지        → 조용한 블랙아웃
  D_guard      중복 msg3 무시(키 동일성 검사)     → 정상

실행:
    python3 experiments/wireless/wireless-layer-qa/day3_rekey_pn.py
    python3 experiments/wireless/wireless-layer-qa/day3_rekey_pn.py --json reports/wireless-layer-qa/day3.json
"""

from __future__ import annotations

import argparse
import json
from dataclasses import dataclass
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[3]
OUT = ROOT / "reports" / "wireless-layer-qa"

FPS = 200.0
FRAME_MS = 1000.0 / FPS
DURATION_S = 300.0
N_FRAMES = int(FPS * DURATION_S)
EVENT_PERIOD_S = 30.0
SAME_KEY_P = 0.60
SEEDS = [301, 302, 303, 304, 305]
REPLAY_FRAMES = 300  # 재생 공격자가 되돌려 보내는 프레임 수
REPLAY_AT_S = 150.0
WATCHDOG_S = 15.0  # 이만큼 연속으로 버려지면 앱/링크 워치독이 재연결한다


@dataclass
class Variant:
    key: str
    label: str
    note: str
    tx_reset: bool  # 같은 키 재설치 때 송신 PN 을 0 으로
    rx_reset: bool  # 같은 키 재설치 때 수신 카운터를 0 으로
    guard: bool  # 중복 msg3 를 무시하는지


VARIANTS = [
    Variant(
        "A",
        "A. 가드 없음 (송수신 PN 리셋)",
        "msg3 재전송을 새 키 설치로 착각하고 양쪽 PN 을 0 으로",
        tx_reset=True,
        rx_reset=True,
        guard=False,
    ),
    Variant(
        "B",
        "B. 수신 카운터만 리셋",
        "송신 PN 은 유지하지만 수신 측이 재설치 때 카운터를 0 으로",
        tx_reset=False,
        rx_reset=True,
        guard=False,
    ),
    Variant(
        "C",
        "C. 송신 PN 만 리셋",
        "송신은 0 부터, 수신 카운터는 유지 → 조용한 드롭",
        tx_reset=True,
        rx_reset=False,
        guard=False,
    ),
    Variant(
        "D",
        "D. 중복 msg3 무시 (정상)",
        "키 동일성 검사로 재설치를 막고 PN·카운터를 유지",
        tx_reset=False,
        rx_reset=False,
        guard=True,
    ),
]


@dataclass
class Event:
    t_s: float
    idx: int  # 이벤트 직전까지의 프레임 수
    same_key: bool


def build_events(rng: np.random.Generator) -> list[Event]:
    evs = []
    t = EVENT_PERIOD_S
    while t < DURATION_S:
        evs.append(
            Event(
                t_s=t, idx=int(round(t * FPS)), same_key=bool(rng.random() < SAME_KEY_P)
            )
        )
        t += EVENT_PERIOD_S
    return evs


def simulate(v: Variant, events: list[Event]) -> dict:
    pn = 0
    key_id = 1
    rx_counter = 0
    used: set[tuple[int, int]] = set()
    acc: list[bool] = []
    pn_series: list[int] = []
    reuse = 0
    ev_iter = 0
    drop_run_start = None
    recoveries = 0

    for i in range(N_FRAMES):
        if ev_iter < len(events) and i == events[ev_iter].idx:
            ev = events[ev_iter]
            if ev.same_key and not v.guard:
                # 같은 키 재설치: 키 ID 는 그대로라 nonce 공간이 겹친다
                if v.tx_reset:
                    pn = 0
                if v.rx_reset:
                    rx_counter = 0
            elif not ev.same_key:
                key_id += 1
                rx_counter = 0  # replay counter 는 키별 → 새 키면 새로 시작
                if v.tx_reset:
                    pn = 0
            ev_iter += 1

        pn += 1
        if pn <= rx_counter:
            accepted = False  # MAC ACK 은 이미 나간 뒤라 조용히 버려진다
            if drop_run_start is None:
                drop_run_start = i
            elif (i - drop_run_start) / FPS >= WATCHDOG_S:
                # 워치독 재연결: 새 키로 다시 시작 (연결이 끊긴 건 아니다)
                key_id += 1
                pn = 0
                rx_counter = 0
                accepted = True
                drop_run_start = None
                recoveries += 1
        else:
            accepted = True
            rx_counter = pn
            drop_run_start = None
        if (key_id, pn) in used:
            reuse += 1
        used.add((key_id, pn))
        acc.append(accepted)
        pn_series.append(pn)

    acc_arr = np.array(acc)
    blackout_s = []
    run_start = None
    for i, ok in enumerate(acc):
        if not ok and run_start is None:
            run_start = i
        elif ok and run_start is not None:
            blackout_s.append((i - run_start) / FPS)
            run_start = None
    if run_start is not None:
        blackout_s.append((N_FRAMES - run_start) / FPS)

    # 재생 공격: 예전에 나갔던 프레임 300개를 그대로 되돌려 보낸다
    replay_at = int(REPLAY_AT_S * FPS)
    sent_idx = [i for i in range(replay_at) if acc[i]][-REPLAY_FRAMES:]
    replay_accepted = len(sent_idx) if v.rx_reset else 0

    return {
        "frames": N_FRAMES,
        "reuse": reuse,
        "drops": int((~acc_arr).sum()),
        "delivery_pct": 100.0 * float(acc_arr.mean()),
        "blackout_count": len(blackout_s),
        "blackout_total_s": float(np.sum(blackout_s)),
        "blackout_max_s": float(np.max(blackout_s)) if blackout_s else 0.0,
        "blackout_p95_s": float(np.percentile(blackout_s, 95)) if blackout_s else 0.0,
        "replay_sent": len(sent_idx),
        "replay_accepted": replay_accepted,
        "retries": 0,
        "recoveries": recoveries,
        "pn_max": int(max(pn_series)),
        "same_key_events": sum(1 for e in events if e.same_key),
    }


def slice_around(events: list[Event], variant: Variant, which: int) -> dict:
    """대표 이벤트 하나의 앞뒤 PN·수신 여부를 그림용으로 뽑는다."""
    ev = [e for e in events if e.same_key][which]
    pn = 0
    key_id = 1
    rx_counter = 0
    rows = []
    start = ev.idx - 60
    end = ev.idx + 260
    ev_iter = 0
    for i in range(start, end):
        t = i / FPS
        if ev_iter < len(events) and i == events[ev_iter].idx:
            e2 = events[ev_iter]
            if e2.same_key and not variant.guard:
                if variant.tx_reset:
                    pn = 0
                if variant.rx_reset:
                    rx_counter = 0
            elif not e2.same_key:
                key_id += 1
                if variant.tx_reset:
                    pn = 0
                if variant.rx_reset:
                    rx_counter = 0
            ev_iter += 1
        pn += 1
        ok = True
        if not variant.rx_reset and pn <= rx_counter:
            ok = False
        elif pn > rx_counter:
            rx_counter = pn
        rows.append({"t": round(t - ev.t_s, 3), "pn": pn, "ok": ok})
    return {"event_t": ev.t_s, "rows": rows}


def trace(v: Variant, seed: int = 301) -> dict:
    """그래프용: 0~120초 PN 궤적(10프레임 간격)과 1초 단위 앱 도달률."""
    rng = np.random.default_rng(seed)
    events = build_events(rng)
    pn = 0
    key_id = 1
    rx_counter = 0
    ev_iter = 0
    drop_run_start = None
    pn_pts = []
    per_sec = []
    ok_cnt = 0
    sec_cnt = 0
    for i in range(N_FRAMES):
        if ev_iter < len(events) and i == events[ev_iter].idx:
            ev = events[ev_iter]
            if ev.same_key and not v.guard:
                if v.tx_reset:
                    pn = 0
                if v.rx_reset:
                    rx_counter = 0
            elif not ev.same_key:
                key_id += 1
                rx_counter = 0
                if v.tx_reset:
                    pn = 0
            ev_iter += 1
        pn += 1
        if pn <= rx_counter:
            accepted = False
            if drop_run_start is None:
                drop_run_start = i
            elif (i - drop_run_start) / FPS >= WATCHDOG_S:
                key_id += 1
                pn = 0
                rx_counter = 0
                accepted = True
                drop_run_start = None
        else:
            accepted = True
            rx_counter = pn
            drop_run_start = None
        if i % 10 == 0 and i / FPS <= 120.0:
            pn_pts.append([round(i / FPS, 3), int(pn)])
        ok_cnt += int(accepted)
        sec_cnt += 1
        if sec_cnt == int(FPS):
            per_sec.append(round(100.0 * ok_cnt / sec_cnt, 2))
            ok_cnt = 0
            sec_cnt = 0
    return {
        "pn": pn_pts,
        "per_sec": per_sec,
        "events": [e.t_s for e in events],
        "same_key": [e.same_key for e in events],
    }


def aggregate(v: Variant, seed: int) -> dict:
    rng = np.random.default_rng(seed)
    evs = build_events(rng)
    return simulate(v, evs)


KEYS = [
    "reuse",
    "drops",
    "delivery_pct",
    "blackout_count",
    "blackout_total_s",
    "blackout_max_s",
    "blackout_p95_s",
    "replay_accepted",
    "retries",
    "recoveries",
    "pn_max",
]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--json", default="")
    args = ap.parse_args()

    report = {
        "params": {
            "fps": FPS,
            "duration_s": DURATION_S,
            "frames": N_FRAMES,
            "event_period_s": EVENT_PERIOD_S,
            "same_key_p": SAME_KEY_P,
            "replay_frames": REPLAY_FRAMES,
            "replay_at_s": REPLAY_AT_S,
            "seeds": SEEDS,
        },
        "variants": [],
    }

    for v in VARIANTS:
        runs = [aggregate(v, s) for s in SEEDS]
        agg = {"key": v.key, "label": v.label, "note": v.note, "metrics": {}}
        for k in KEYS:
            vals = np.array([r[k] for r in runs], dtype=float)
            agg["metrics"][k] = {
                "mean": float(vals.mean()),
                "min": float(vals.min()),
                "max": float(vals.max()),
            }
        agg["same_key_events"] = runs[0]["same_key_events"]
        report["variants"].append(agg)
        m = agg["metrics"]
        print(f"[{v.key}] {v.label}")
        print(
            f"    nonce 재사용 {m['reuse']['mean']:7.0f}프레임 | 앱 도달 {m['delivery_pct']['mean']:6.2f}% | "
            f"블랙아웃 {m['blackout_count']['mean']:3.0f}회 / 총 {m['blackout_total_s']['mean']:7.1f}s "
            f"/ 최장 {m['blackout_max_s']['mean']:5.1f}s | 재생 수용 {m['replay_accepted']['mean']:5.0f}/{REPLAY_FRAMES} | "
            f"MAC 재전송 {m['retries']['mean']:.0f} | 워치독 복구 {m['recoveries']['mean']:.0f}회"
        )

    report["trace"] = {v.key: trace(v) for v in VARIANTS}

    # 대표 이벤트 슬라이스 (첫 번째 같은 키 이벤트)
    rng = np.random.default_rng(SEEDS[0])
    evs = build_events(rng)
    for v in VARIANTS:
        report.setdefault("slice", {})[v.key] = (
            slice_around(evs, v, 0) if any(e.same_key for e in evs) else None
        )

    print(
        f"\n같은 키 재설치 이벤트 {report['variants'][0]['same_key_events']}회 / 전체 {len(evs)}회 (시드 301 기준)"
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
