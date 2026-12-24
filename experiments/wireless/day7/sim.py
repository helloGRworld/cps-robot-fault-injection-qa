"""OTA 실패·롤백 — A/B 파티션 스위치, trial boot, 전원 차단 창 측정.

무선 FW QA #7.

모델 (전부 이 스크립트 안에서 도는 시뮬레이션)
  이미지 512 KiB, 4 KiB 청크 128개, 청크당 3 ms  → write 384 ms
  write 후 슬롯 검증(해시 + 서명) 38 ms
  메타 기록: 비원자 1섹터(소거 25 ms + 기록 30 ms) 55 ms / 원자 2뱅크 + CRC + seq 115 ms
  재부팅 180 ms, trial 부팅 900 ms(건강검진 실패 시 워치독이 1,100 ms에 리셋)
  건강검진: 좋은 이미지도 부팅마다 15 % 실패(혼잡한 RF에서 900 ms 안에 못 붙는 경우),
            나쁜 이미지는 98 % 실패

변형
  A  단일 슬롯 제자리 덮어쓰기 · trial 없음
  B  A/B 스위치를 검증 전에 · 재시도 한도 없음
  C  A/B + trial 3회 + 비원자 메타(1섹터)
  D  A/B + trial 3회 + 원자 메타(2뱅크) + 부팅 시작에 카운터 기록
  E  D 와 같지만 카운터를 건강검진 통과 후에만 기록

측정
  1) 컷 스윕: 업데이트 창을 400등분해 각 지점에서 전원이 끊겼을 때의 결과
  2) 확률 실험: 업데이트당 3 % 컷 확률로 2,000회
  3) 나쁜 이미지: 컷 없이 trial·롤백 동작
  4) 재시도 한도 스윕 1~6: 롤백 지연 vs 거짓 롤백 vs 나쁜 이미지 탈출
  5) 브라운아웃 20초: 카운터 기록 시점(D vs E)에 따른 롤백 여부

실행:
    python3 experiments/wireless/day7/sim.py
    python3 experiments/wireless/day7/sim.py --json sim.json
"""

from __future__ import annotations

import argparse
import json
import os
import statistics
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np


def _default_out() -> Path:
    """리포 안에서 돌면 <repo>/reports/wireless-day7, 작업 폴더에서 돌면 이 스크립트 옆 reports."""
    here = Path(__file__).resolve()
    for p in here.parents:
        if (p / "experiments" / "wireless").is_dir():
            return p / "reports" / "wireless-day7"
    return here.parent / "reports"


OUT = Path(os.environ.get("WIRELESS_DAY7_OUT", _default_out()))
REP = OUT

# ── 타이밍 (ms) ──────────────────────────────────────────────────────────────
CHUNKS = 128
WRITE_MS = CHUNKS * 3.0  # 384
VERIFY_MS = 38.0
META_NONATOMIC_MS = 55.0  # 1섹터 소거 + 기록
META_ATOMIC_MS = 115.0  # 2뱅크 순차 기록 + CRC + seq
REBOOT_MS = 180.0
TRIAL_MS = 900.0
TRIAL_FAIL_MS = 1100.0
COUNTER_MS = 2.0  # 부트 시작에 카운터 기록

P_HEALTH_FAIL_GOOD = 0.15
P_HEALTH_FAIL_BAD = 0.98
P_TORN = 0.5  # 비원자 메타 기록 중 컷 → 레코드 반쯤 기록될 확률

SEEDS = [701, 702, 703, 704, 705]
CUT_PROB = 0.03
UPDATES = 2000
SWEEP_N = 400

# 결과 코드
OK_NEW = "ok_new"
OK_OLD = "ok_old"  # 업데이트 전 펌웨어로 안전하게 복귀(다시 받으면 됨)
OK_ROLLBACK = "ok_rollback"  # trial 실패 후 롤백
UNVERIFIED = "unverified"  # 검증 없이 새 이미지 부팅
TORN = "torn_meta"
BOOTLOOP = "bootloop"
BRICK = "brick"

BAD = (BRICK, BOOTLOOP, TORN)


@dataclass
class Plan:
    key: str
    label: str
    note: str
    slots: int  # 1 = 제자리, 2 = A/B
    verify_before_switch: bool
    trial: int  # 0 = trial 없음
    meta: str  # "none" | "non_atomic" | "atomic"
    persist: str  # "none" | "start" | "end"
    ops: list[tuple[str, float]] = field(default_factory=list)


def build_ops(p: Plan) -> list[tuple[str, float]]:
    ops: list[tuple[str, float]] = [("write", WRITE_MS)]
    if p.verify_before_switch:
        ops.append(("verify", VERIFY_MS))
    if p.slots == 2:
        ops.append(
            ("switch", META_ATOMIC_MS if p.meta == "atomic" else META_NONATOMIC_MS)
        )
    if not p.verify_before_switch:
        ops.append(("verify", VERIFY_MS))
    if p.trial:
        ops += [
            ("reboot", REBOOT_MS),
            ("trial", TRIAL_MS),
            ("confirm", META_ATOMIC_MS if p.meta == "atomic" else META_NONATOMIC_MS),
        ]
    else:
        ops += [("reboot", REBOOT_MS), ("boot", 300.0)]
    return ops


PLANS = [
    Plan(
        "A",
        "A. 단일 슬롯 제자리 덮어쓰기",
        "A/B 없음 · trial 없음",
        1,
        False,
        0,
        "none",
        "none",
    ),
    Plan(
        "B",
        "B. 검증 전에 스위치 · 한도 없음",
        "A/B · 스위치→검증 · trial 없음",
        2,
        False,
        0,
        "non_atomic",
        "none",
    ),
    Plan(
        "C",
        "C. trial 3회 + 비원자 메타",
        "A/B · 검증→스위치 · trial 3 · 1섹터",
        2,
        True,
        3,
        "non_atomic",
        "start",
    ),
    Plan(
        "D",
        "D. 원자 메타 + 시작 시 카운터",
        "A/B · trial 3 · 2뱅크 CRC · 부팅 시작 기록",
        2,
        True,
        3,
        "atomic",
        "start",
    ),
    Plan(
        "E",
        "E. 성공 후에만 카운터",
        "D 와 같으나 건강검진 통과 후 기록",
        2,
        True,
        3,
        "atomic",
        "end",
    ),
    Plan(
        "F",
        "F. 리셋 원인 구분",
        "D + 브라운아웃 재시작은 시도로 세지 않음",
        2,
        True,
        3,
        "atomic",
        "start_por",
    ),
]
for _p in PLANS:
    _p.ops = build_ops(_p)


def cut_outcome(p: Plan, t: float, rng: np.random.Generator) -> str:
    """업데이트 시작 후 t ms 에 전원이 끊겼을 때의 결과 (좋은 이미지 기준)."""
    cur = 0.0
    for name, dur in p.ops:
        if t < cur + dur:
            if name == "write":
                # 제자리 덮어쓰기만 활성 슬롯이 깨진다
                return BRICK if p.slots == 1 else OK_OLD
            if name == "switch":
                if p.meta == "atomic":
                    return OK_OLD  # 이전 뱅크 레코드가 살아 있다
                return TORN if rng.random() < P_TORN else OK_OLD
            if name == "verify":
                return (
                    UNVERIFIED if p.slots == 1 or not p.verify_before_switch else OK_OLD
                )
            if name in ("reboot",):
                return UNVERIFIED if not p.trial else OK_NEW
            if name == "boot":
                return UNVERIFIED  # trial 없이 그냥 부팅
            if name in ("trial", "confirm"):
                return OK_NEW
        cur += dur
    return OK_NEW


def total_ms(p: Plan) -> float:
    return sum(d for _, d in p.ops)


def stage_spans(p: Plan) -> list[dict]:
    out, cur = [], 0.0
    for name, dur in p.ops:
        out.append(
            {
                "name": name,
                "start_ms": cur,
                "end_ms": cur + dur,
                "start_frac": cur / total_ms(p),
                "end_frac": (cur + dur) / total_ms(p),
            }
        )
        cur += dur
    return out


def cut_sweep(p: Plan) -> dict:
    """전원 차단 지점 400개를 훑어 결과 분포와 위험 창 비율을 낸다."""
    rng = np.random.default_rng(7)
    T = total_ms(p)
    counts = {k: 0 for k in (OK_NEW, OK_OLD, UNVERIFIED, TORN, BOOTLOOP, BRICK)}
    points, codes = [], []
    for i in range(SWEEP_N):
        t = (i + 0.5) / SWEEP_N * T
        r = cut_outcome(p, t, rng)
        counts[r] += 1
        points.append(t)
        codes.append(r)
    danger = sum(counts[k] for k in BAD) / SWEEP_N * 100
    return {
        "total_ms": T,
        "counts": counts,
        "danger_pct": danger,
        "points_ms": points,
        "codes": codes,
        "stages": stage_spans(p),
    }


def randomized(
    p: Plan, updates: int = UPDATES, cut_prob: float = CUT_PROB, seed: int = 7101
) -> dict:
    """업데이트당 cut_prob 로 전원이 끊기는 현장을 updates 번 돌린다."""
    rng = np.random.default_rng(seed)
    T = total_ms(p)
    counts = {k: 0 for k in (OK_NEW, OK_OLD, UNVERIFIED, TORN, BOOTLOOP, BRICK)}
    for _ in range(updates):
        if rng.random() < cut_prob:
            counts[cut_outcome(p, rng.random() * T, rng)] += 1
        else:
            counts[OK_NEW] += 1
    bad = sum(counts[k] for k in BAD)
    return {
        "updates": updates,
        "cut_prob": cut_prob,
        "counts": counts,
        "bad": bad,
        "bad_pct": bad / updates * 100,
        "brick_pct": counts[BRICK] / updates * 100,
        "bootloop_pct": counts[BOOTLOOP] / updates * 100,
        "torn_pct": counts[TORN] / updates * 100,
    }


def bad_image(plan: Plan, trials: int, runs: int = 2000, seed: int = 7201) -> dict:
    """건강검진이 계속 실패하는 이미지를 올렸을 때 (전원 차단 없음)."""
    rng = np.random.default_rng(seed)
    rolled = stuck = escaped = 0
    lat = []
    for _ in range(runs):
        if plan.trial == 0:
            stuck += 1  # 롤백 수단 없음
            continue
        t = 0.0
        done = False
        for _ in range(trials):
            t += TRIAL_FAIL_MS
            if rng.random() > P_HEALTH_FAIL_BAD:  # 2 % 확률로 통과해 버림
                escaped += 1
                done = True
                lat.append(t)
                break
        if not done:
            rolled += 1
            lat.append(t)
    return {
        "runs": runs,
        "rolled_back": rolled,
        "stuck": stuck,
        "escaped": escaped,
        "rollback_pct": rolled / runs * 100,
        "stuck_pct": stuck / runs * 100,
        "escape_pct": escaped / runs * 100,
        "median_rollback_ms": statistics.median(lat) if lat else None,
    }


def deterministic_health(trials: int = 3, runs: int = 2000, seed: int = 7601) -> dict:
    """건강검진을 결정적으로 바꾼 경우: 부팅 실패 = 이미지 실패 (나쁜 이미지는 절대 통과 못 함)."""
    rng = np.random.default_rng(seed)
    false_rb = sum(
        1
        for _ in range(runs)
        if all(rng.random() < P_HEALTH_FAIL_GOOD for _ in range(trials))
    )
    return {
        "trials": trials,
        "runs": runs,
        "bad_escape_pct": 0.0,
        "rollback_latency_ms": trials * TRIAL_FAIL_MS,
        "false_rollback_pct": false_rb / runs * 100,
    }


def try_limit_sweep(runs: int = 20000, seed: int = 7301) -> list[dict]:
    rng = np.random.default_rng(seed)
    rows = []
    for lim in range(1, 8):
        false_rb = 0
        for _ in range(runs):
            if all(rng.random() < P_HEALTH_FAIL_GOOD for _ in range(lim)):
                false_rb += 1
        rows.append(
            {
                "limit": lim,
                "rollback_latency_ms": lim * TRIAL_FAIL_MS,
                "false_rollback_pct": false_rb / runs * 100,
                "bad_escape_pct": (1 - P_HEALTH_FAIL_BAD) ** lim * 100,
            }
        )
    return rows


def brownout(
    plan: Plan,
    image: str,
    horizon_ms: float = 30000.0,
    storm_ms: float = 20000.0,
    runs: int = 200,
    seed: int = 7401,
) -> dict:
    """부팅 도중 20초간 전원이 흔들리는 현장. 카운터 기록 시점의 차이를 본다.

    persist "start"     : 부팅 시작마다 카운터 +1
    persist "end"       : 건강검진 통과 후에만 카운터 +1
    persist "start_por" : 부팅 시작마다 +1 이되, 브라운아웃으로 끊긴 부팅의 재시작은 세지 않음
    """
    rng = np.random.default_rng(seed)
    p_fail = P_HEALTH_FAIL_BAD if image == "bad" else P_HEALTH_FAIL_GOOD
    roll_times, stuck, confirmed = [], 0, 0
    for _ in range(runs):
        gaps = rng.exponential(800.0, size=200) + 250.0
        bad_t = np.cumsum(gaps)
        bad_t = bad_t[bad_t < storm_ms]
        t, counter, state, bor = 0.0, 0, "", False
        guard = 0
        while t < horizon_ms and guard < 4000:
            guard += 1
            counts_boot = plan.persist == "start" or (
                plan.persist == "start_por" and not bor
            )
            if counts_boot:
                counter += 1
                if counter > plan.trial:
                    roll_times.append(t)
                    state = "rollback"
                    break
            fail_at = t + TRIAL_FAIL_MS
            idx = np.searchsorted(bad_t, t, side="right")
            nxt = float(bad_t[idx]) if idx < len(bad_t) else float("inf")
            if nxt < fail_at:  # 부팅 도중 전원이 나감
                t = nxt
                bor = True
                continue
            if rng.random() < p_fail:  # 건강검진 실패 → 워치독 리셋
                t = fail_at
                bor = False
                if plan.persist == "end":
                    counter = 0
                continue
            state = "confirmed"  # 건강검진 통과 → 확인
            break
        if state == "confirmed":
            confirmed += 1
        elif state != "rollback":
            stuck += 1
    return {
        "image": image,
        "persist": plan.persist,
        "runs": runs,
        "confirmed": confirmed,
        "rolled_back": len(roll_times),
        "stuck": stuck,
        "confirmed_pct": confirmed / runs * 100,
        "rolled_pct": len(roll_times) / runs * 100,
        "stuck_pct": stuck / runs * 100,
        "median_rollback_ms": statistics.median(roll_times) if roll_times else None,
    }


def one_device_timeline(persist: str, seed: int = 7501) -> list[dict]:
    """브라운아웃 폭풍 속 나쁜 이미지 한 대의 부팅 이벤트 (그래프용)."""
    rng = np.random.default_rng(seed)
    gaps = rng.exponential(800.0, size=100) + 250.0
    bad_t = np.cumsum(gaps)
    bad_t = bad_t[bad_t < 20000.0]
    t, counter, events, bor = 0.0, 0, [], False
    while t < 30000.0:
        counts_boot = persist == "start" or (persist == "start_por" and not bor)
        if counts_boot:
            counter += 1
            events.append({"t": t, "kind": "boot", "counter": counter})
            if counter > 3:
                events.append({"t": t, "kind": "rollback", "counter": counter})
                break
        idx = np.searchsorted(bad_t, t, side="right")
        nxt = float(bad_t[idx]) if idx < len(bad_t) else float("inf")
        if nxt < t + TRIAL_FAIL_MS:
            events.append({"t": nxt, "kind": "brownout", "counter": counter})
            t, bor = nxt, True
            continue
        events.append({"t": t + TRIAL_MS, "kind": "health_fail", "counter": counter})
        t, bor = t + TRIAL_FAIL_MS, False
    if not events or events[-1]["kind"] != "rollback":
        events.append({"t": t, "kind": "stuck", "counter": counter})
    return events


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--json", help="reports/sim.json 로 저장")
    args = ap.parse_args()

    report: dict = {
        "params": {
            "image_kib": 512,
            "chunks": CHUNKS,
            "write_ms": WRITE_MS,
            "verify_ms": VERIFY_MS,
            "meta_nonatomic_ms": META_NONATOMIC_MS,
            "meta_atomic_ms": META_ATOMIC_MS,
            "reboot_ms": REBOOT_MS,
            "trial_ms": TRIAL_MS,
            "trial_fail_ms": TRIAL_FAIL_MS,
            "p_health_fail_good": P_HEALTH_FAIL_GOOD,
            "p_health_fail_bad": P_HEALTH_FAIL_BAD,
            "p_torn": P_TORN,
            "cut_prob": CUT_PROB,
            "updates": UPDATES,
            "sweep_n": SWEEP_N,
        }
    }
    print("$ python3 experiments/wireless/day7/sim.py")
    print(
        f"이미지 {512} KiB · 청크 {CHUNKS}×3 ms · write {WRITE_MS:.0f} ms · "
        f"verify {VERIFY_MS:.0f} ms · 메타 비원자 {META_NONATOMIC_MS:.0f} / 원자 {META_ATOMIC_MS:.0f} ms"
    )
    print()

    report["variants"] = []
    print("[1] 컷 스윕 — 업데이트 창 400등분, 전원이 끊긴 지점별 결과")
    for p in PLANS:
        sw = cut_sweep(p)
        rnd = randomized(p)
        bad = bad_image(p, p.trial)
        report["variants"].append(
            {
                "key": p.key,
                "label": p.label,
                "note": p.note,
                "ops": p.ops,
                "sweep": sw,
                "randomized": rnd,
                "bad_image": bad,
            }
        )
        c = sw["counts"]
        print(f"  {p.key}. {p.label}")
        print(
            f"     창 {sw['total_ms']:6.0f} ms · 위험 {sw['danger_pct']:5.1f} %  "
            f"브릭 {c[BRICK] / SWEEP_N * 100:5.1f} · 부트루프 {c[BOOTLOOP] / SWEEP_N * 100:4.1f} · "
            f"메타깨짐 {c[TORN] / SWEEP_N * 100:4.1f} · 미검증부팅 {c[UNVERIFIED] / SWEEP_N * 100:5.1f} · "
            f"안전복귀 {c[OK_OLD] / SWEEP_N * 100:5.1f}"
        )
        r = rnd
        print(
            f"     컷 3 % × {UPDATES}회 — 브릭 {r['counts'][BRICK]}건({r['brick_pct']:.2f} %) "
            f"부트루프 {r['counts'][BOOTLOOP]}건 메타깨짐 {r['counts'][TORN]}건 "
            f"= 실패 {r['bad']}건({r['bad_pct']:.2f} %)"
        )
        b = bad
        print(
            f"     나쁜 이미지 — 롤백 {b['rollback_pct']:5.1f} % · 멈춤 {b['stuck_pct']:5.1f} % · "
            f"간헐고장 통과 {b['escape_pct']:.3f} % · 롤백까지 {b['median_rollback_ms'] or 0:.0f} ms"
        )
    print()

    sweep = try_limit_sweep()
    report["try_limit"] = sweep
    print("[2] 재시도 한도 1~7 — 좋은 이미지의 거짓 롤백 vs 나쁜 이미지 탈출")
    for row in sweep:
        print(
            f"     한도 {row['limit']}  롤백 지연 {row['rollback_latency_ms']:5.0f} ms · "
            f"거짓 롤백 {row['false_rollback_pct']:6.3f} % · 나쁜 이미지 탈출 {row['bad_escape_pct']:.6f} %"
        )
    print()

    print("[3] 브라운아웃 20초 — 카운터를 언제 기록하느냐")
    report["brownout"] = []
    for key, image in (
        ("D", "bad"),
        ("E", "bad"),
        ("F", "bad"),
        ("D", "good"),
        ("E", "good"),
        ("F", "good"),
    ):
        p = next(x for x in PLANS if x.key == key)
        b = brownout(p, image)
        b["key"] = key
        report["brownout"].append(b)
        print(
            f"     {key} · 나쁜={image:4s} — 확인 {b['confirmed_pct']:5.1f} % · "
            f"롤백 {b['rolled_pct']:5.1f} % · 멈춤 {b['stuck_pct']:5.1f} % · "
            f"롤백까지 {(b['median_rollback_ms'] or 0) / 1000:5.2f} s"
        )
    print()

    det = deterministic_health()
    report["deterministic"] = det
    print("[4] 건강검진을 결정적으로 (부팅 실패 = 이미지 실패)")
    print(
        f"     나쁜 이미지 통과 {det['bad_escape_pct']:.3f} % · 롤백 지연 "
        f"{det['rollback_latency_ms']:.0f} ms · 좋은 이미지 거짓 롤백 {det['false_rollback_pct']:.3f} %"
    )
    print()

    report["timeline"] = {
        k: one_device_timeline(k) for k in ("start", "end", "start_por")
    }
    print("saved" if args.json else "done", args.json or "")
    if args.json:
        (OUT / args.json).parent.mkdir(parents=True, exist_ok=True)
        (OUT / args.json).write_text(json.dumps(report, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
