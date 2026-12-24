"""72-hour burn-in + watchdog soak model (wireless FW QA day 10).

A 72 h soak at 10 s sampling, five firmware builds, and the three questions a burn-in
actually has to answer:

1. **trend** — do heap free / largest free block / TX queue p99 move while the device runs,
   and does the movement survive the sampling and window choices we make?
2. **reset** — every watchdog reset has a cause; which cause classifier gets it right when
   the log ring is truncated at the reset?
3. **gate** — six release criteria, and the honest lower bound on MTBF when the run ends with
   zero resets.

    python3 experiments/wireless/day10/soak.py --json reports/wireless-day10/soak.json
"""

from __future__ import annotations

import argparse
import json
import math
import random
from pathlib import Path

HOURS = 72.0
SAMPLE_S = 10
SEEDS = (11, 22, 33)
SEEDS_LONG = (11, 22, 33, 44, 55)  # 360 h when the 0-reset bound needs more time
RING_SLOTS = 4096  # device-side metric ring, one row per sample

# ── device builds ────────────────────────────────────────────────────────────
BUILDS = {
    "A": dict(
        label="기준 빌드",
        leak_kb_h=0.250,
        frag_kb_h=0.570,
        queue_growth_h=0.060,
        resets=dict(stall=5, rf_hang=3, alloc=2, brownout=1, assertion=1),
    ),
    "B": dict(
        label="retry 경로 free 수정",
        leak_kb_h=0.010,
        frag_kb_h=0.570,
        queue_growth_h=0.060,
        resets=dict(stall=5, rf_hang=3, alloc=2, brownout=1, assertion=1),
    ),
    "C": dict(
        label="+ 슬랩 고정 버퍼",
        leak_kb_h=0.010,
        frag_kb_h=0.010,
        queue_growth_h=0.006,
        resets=dict(stall=5, rf_hang=3, alloc=0, brownout=1, assertion=1),
    ),
    "D": dict(
        label="+ 락 분리(정지 제거)",
        leak_kb_h=0.010,
        frag_kb_h=0.010,
        queue_growth_h=0.006,
        resets=dict(stall=0, rf_hang=3, alloc=0, brownout=1, assertion=1),
    ),
    "E": dict(
        label="+ RF 행 회수·BOR·assert",
        leak_kb_h=0.010,
        frag_kb_h=0.010,
        queue_growth_h=0.006,
        resets=dict(stall=0, rf_hang=0, alloc=0, brownout=0, assertion=0),
    ),
}
BUILD_ORDER = list(BUILDS)

CAUSES = ("stall", "rf_hang", "alloc", "brownout", "assertion")
CAUSE_KO = {
    "stall": "태스크 정지(WDT)",
    "rf_hang": "RF 행(비콘 상실)",
    "alloc": "할당 실패",
    "brownout": "브라운아웃",
    "assertion": "드라이버 assert",
}

HEAP0_KB = 46.0
LARGEST0_KB = 34.0
QUEUE0 = 8.0
QUEUE_SPIKE = 9.0  # rekey collides with the TX burst: 8 s at +9
SPIKE_S = 8.0
REKEY_S = 60.0
RSSI0 = -62.0
ENV_STEP_H = 30.0  # the AP's attenuation changes mid-soak; not the device's fault
ENV_STEP_DB = -6.5
AES_BUF_B = 1610
MIN_LARGEST_KB = 0.9  # 단편화가 끝까지 가도 남는 최소 블록
ALLOC_FAIL_FROM_H = 57.0  # 최대 블록이 1,610 B 아래로 내려가는 시점


def spike_cover(seed: int, hours: float) -> bytearray:
    """One byte per second, 1 where the rekey/TX collision spike is live."""
    rng = random.Random(seed * 15485863)
    n = int(hours * 3600) + 2
    cover = bytearray(n)
    t = 0.0
    while t < n:
        start = int(t)
        for s in range(start, min(start + int(SPIKE_S), n)):
            cover[s] = 1
        t += REKEY_S + rng.uniform(-2.0, 2.0)
    return cover


def events_in(cover: bytearray) -> list:
    """Distinct spike events as (start_s, end_s)."""
    ev, start = [], None
    for i, v in enumerate(cover):
        if v and start is None:
            start = i
        elif not v and start is not None:
            ev.append((start, i))
            start = None
    if start is not None:
        ev.append((start, len(cover)))
    return ev


def series(
    build: str, seed: int, sample_s: int = SAMPLE_S, hours: float = HOURS
) -> dict:
    """Sample the device the way the harness would: one row every `sample_s` seconds."""
    b = BUILDS[build]
    rng = random.Random((seed * 7919) + ord(build))
    cover = spike_cover(seed, hours)
    n = int(hours * 3600 / sample_s)
    t_h, heap, largest, queue, rssi = [], [], [], [], []
    for i in range(n):
        sec = i * sample_s
        t = sec / 3600.0
        t_h.append(round(t, 6))
        heap.append(
            HEAP0_KB
            - b["leak_kb_h"] * t
            + 0.20 * math.sin(2 * math.pi * sec / 90.0)
            + 0.35 * math.sin(2 * math.pi * t / 4.1)
            + rng.gauss(0.0, 0.12)
        )
        largest.append(
            max(
                MIN_LARGEST_KB,
                LARGEST0_KB
                - b["frag_kb_h"] * t
                + 0.30 * math.sin(2 * math.pi * t / 6.3)
                + rng.gauss(0.0, 0.10),
            )
        )
        queue.append(
            QUEUE0
            + b["queue_growth_h"] * t
            + (QUEUE_SPIKE if cover[min(sec, len(cover) - 1)] else 0.0)
            + max(0.0, 1.2 * math.sin(2 * math.pi * t / 1.7))
            + rng.gauss(0.0, 0.45)
        )
        rssi.append(
            RSSI0
            + 0.4 * math.sin(2 * math.pi * t / 7.0)
            + (ENV_STEP_DB if t >= ENV_STEP_H else 0.0)
            + rng.gauss(0.0, 1.8)
        )
    return dict(
        build=build,
        seed=seed,
        sample_s=sample_s,
        hours=hours,
        t=t_h,
        heap=heap,
        largest=largest,
        queue=queue,
        rssi=rssi,
        events=events_in(cover),
    )


def reset_log(build: str, seed: int, hours: float = HOURS) -> list:
    """Resets with their true cause. Watchdog resets cluster on RF dips — that is exactly why
    an RSSI-based triage calls a task stall an RF problem."""
    rng = random.Random((seed * 104729) + ord(build) * 31)
    b = BUILDS[build]
    scale = hours / HOURS
    out = []
    for cause in CAUSES:
        k = int(round(b["resets"][cause] * scale))
        if k == 0:
            continue
        for j in range(k):
            if cause in ("stall", "rf_hang"):
                slot = (j + 0.5) / max(k, 1) * hours
                t = slot + 3.5 * (1 + math.sin(2 * math.pi * slot / 14.0)) / 2
            elif cause == "alloc":
                # 할당 실패는 최대 블록이 버퍼 아래로 내려간 뒤에만 일어난다
                t = ALLOC_FAIL_FROM_H + (j + 0.5) / max(k, 1) * (
                    hours - ALLOC_FAIL_FROM_H
                )
            else:
                t = (j + 0.5) / max(k, 1) * hours
            t = min(max(t + rng.uniform(-0.4, 0.4), 0.05), hours)
            out.append(
                dict(
                    t=round(t, 3),
                    cause=cause,
                    rssi=round(
                        RSSI0
                        + (ENV_STEP_DB if t >= ENV_STEP_H else 0.0)
                        + rng.uniform(-4.0, 1.0),
                        1,
                    ),
                    wdt_bite_ms=2000 if cause in ("stall", "rf_hang") else None,
                )
            )
    out.sort(key=lambda r: r["t"])
    return out


# ── trend estimation ─────────────────────────────────────────────────────────
def ols(xs, ys) -> dict:
    n = len(xs)
    mx = sum(xs) / n
    my = sum(ys) / n
    sxx = sum((x - mx) ** 2 for x in xs)
    sxy = sum((x - mx) * (y - my) for x, y in zip(xs, ys))
    slope = sxy / sxx
    icept = my - slope * mx
    resid = [y - (icept + slope * x) for x, y in zip(xs, ys)]
    dof = max(n - 2, 1)
    sd = math.sqrt(sum(r * r for r in resid) / dof)
    se = sd / math.sqrt(sxx)
    return dict(
        slope=slope, intercept=icept, se=se, sd=sd, n=n, z=(slope / se) if se else 0.0
    )


def slope_over(s: dict, t0: float, t1: float, key: str) -> dict:
    xs, ys = [], []
    for t, v in zip(s["t"], s[key]):
        if t0 <= t <= t1:
            xs.append(t)
            ys.append(v)
    return (
        ols(xs, ys)
        if len(xs) > 2
        else dict(slope=0.0, se=float("inf"), z=0.0, n=len(xs))
    )


def first_alarm(
    s: dict, key: str, budget: float, window_h: float, z_max: float = -2.0
) -> float | None:
    """First time a moving window shows a slope beyond budget with z under the line."""
    t = s["t"]
    n = len(t)
    w = int(window_h * 3600 / s["sample_s"])
    step = max(1, w // 4)
    for i in range(w, n, step):
        r = ols(t[i - w : i], s[key][i - w : i])
        if r["z"] <= z_max and r["slope"] <= budget:
            return t[i]
    return None


def count_windows(
    s: dict, key: str, window_h: float, budget: float, z_max: float = -2.0
) -> int:
    t = s["t"]
    n = len(t)
    w = int(window_h * 3600 / s["sample_s"])
    hits = 0
    for i in range(w, n, max(1, w // 2)):
        r = ols(t[i - w : i], s[key][i - w : i])
        if r["z"] <= z_max and r["slope"] <= budget:
            hits += 1
    return hits


def captured_events(s: dict) -> int:
    """How many of the rekey spikes a sample actually landed on."""
    got = 0
    for a, b in s["events"]:
        lo = int(math.ceil((a - 0.5) / s["sample_s"]))
        hi = int(math.floor((b - 0.5) / s["sample_s"]))
        if hi >= lo:
            got += 1
    return got


# ── MTBF ─────────────────────────────────────────────────────────────────────
def chi2_quantile(k: int, conf: float = 0.90) -> float:
    """Wilson–Hilferty approximation of the chi-square quantile."""
    z = {
        0.10: -1.2815515655446004,
        0.90: 1.2815515655446004,
        0.05: -1.6448536269514722,
        0.95: 1.6448536269514722,
    }[round(conf, 2)]
    return k * (1 - 2.0 / (9 * k) + z * math.sqrt(2.0 / (9 * k))) ** 3


def mtbf_bounds(resets: int, device_hours: float, conf: float = 0.90) -> dict:
    """Time-terminated (Type I censored) MTBF: point = T/r, one-sided bound each way."""
    point = device_hours / resets if resets else float("inf")
    lower = 2 * device_hours / chi2_quantile(2 * resets + 2, conf)
    upper = (
        (2 * device_hours / chi2_quantile(2 * resets, 1 - conf))
        if resets
        else float("inf")
    )
    return dict(
        resets=resets, device_hours=device_hours, point=point, lower=lower, upper=upper
    )


def hours_needed_for_lower(
    bound_h: float, resets: int = 0, conf: float = 0.90
) -> float:
    return bound_h * chi2_quantile(2 * resets + 2, conf) / 2.0


# ── reset cause classifiers ─────────────────────────────────────────────────
CLASSIFIERS = {
    "log_tail": dict(
        label="로그 마지막 줄",
        rule=dict(
            stall=(0.00, 0.70, 0.30),
            rf_hang=(0.80, 0.00, 0.20),
            alloc=(0.50, 0.00, 0.50),
            brownout=(0.20, 0.00, 0.80),
            assertion=(0.70, 0.00, 0.30),
        ),
    ),
    "cause_reg": dict(
        label="원인 레지스터 4bit",
        rule=dict(
            stall=(1.00, 0.00, 0.00),
            rf_hang=(0.00, 1.00, 0.00),
            alloc=(1.00, 0.00, 0.00),
            brownout=(0.00, 0.00, 1.00),
            assertion=(1.00, 0.00, 0.00),
        ),
    ),
    "retain_replay": dict(
        label="RETAIN 시그니처+리플레이",
        rule=dict(
            stall=(1.00, 0.00, 0.00),
            rf_hang=(1.00, 0.00, 0.00),
            alloc=(1.00, 0.00, 0.00),
            brownout=(1.00, 0.00, 0.00),
            assertion=(1.00, 0.00, 0.00),
        ),
    ),
}


def classify(counts: dict, name: str) -> dict:
    rule = CLASSIFIERS[name]["rule"]
    correct = mis = unk = 0
    per_cause = {}
    for cause in CAUSES:
        n = counts.get(cause, 0)
        if not n:
            continue
        pc, pm, _ = rule[cause]
        c = int(round(n * pc))
        m = int(round(n * pm))
        u = n - c - m
        if u < 0:
            c += u
            u = 0
        per_cause[cause] = dict(total=n, correct=c, misattributed=m, unknown=u)
        correct += c
        mis += m
        unk += u
    total = correct + mis + unk
    return dict(
        classifier=name,
        label=CLASSIFIERS[name]["label"],
        total=total,
        correct=correct,
        misattributed=mis,
        unknown=unk,
        accuracy=(correct / total) if total else 0.0,
        per_cause=per_cause,
    )


# ── the run ─────────────────────────────────────────────────────────────────
def run(seeds=SEEDS, hours: float = HOURS, sample_s: int = SAMPLE_S) -> dict:
    builds = {}
    cause_totals = {c: 0 for c in CAUSES}
    all_resets = []
    for name in BUILD_ORDER:
        rows = []
        for seed in seeds:
            s = series(name, seed, sample_s, hours)
            res = reset_log(name, seed, hours)
            heap = slope_over(s, 0, hours, "heap")
            big = slope_over(s, 0, hours, "largest")
            que = slope_over(s, 0, hours, "queue")
            half = int(ENV_STEP_H * 3600 / sample_s)
            med_first = sorted(s["rssi"][:half])[half // 2]
            med_last = sorted(s["rssi"][-half:])[half // 2]
            rssi_last = slope_over(s, ENV_STEP_H, hours, "rssi")
            # a plain RSSI threshold (what the first triage did) fires on the environment step
            thr = -66.0
            first_thr = next((t for t, v in zip(s["t"], s["rssi"]) if v < thr), None)
            rows.append(
                dict(
                    seed=seed,
                    hours=hours,
                    heap_slope=heap["slope"],
                    heap_se=heap["se"],
                    heap_z=heap["z"],
                    heap_end=s["heap"][-1],
                    largest_slope=big["slope"],
                    largest_se=big["se"],
                    largest_end=s["largest"][-1],
                    frag_ratio_end=s["largest"][-1] / s["heap"][-1],
                    queue_p99=sorted(s["queue"])[int(len(s["queue"]) * 0.99)],
                    queue_max=max(s["queue"]),
                    queue_slope=que["slope"],
                    rssi_median_first=med_first,
                    rssi_median_last=med_last,
                    rssi_slope_last=rssi_last["slope"],
                    rssi_threshold_alarm_h=first_thr,
                    resets=len(res),
                    resets_by_cause={
                        c: sum(1 for r in res if r["cause"] == c) for c in CAUSES
                    },
                    reset_log=res,
                )
            )
            for c in CAUSES:
                cause_totals[c] += sum(1 for r in res if r["cause"] == c)
            all_resets += res
        n_res = sum(r["resets"] for r in rows)
        builds[name] = dict(
            build=name,
            label=BUILDS[name]["label"],
            runs=rows,
            resets=n_res,
            mtbf=mtbf_bounds(n_res, hours * len(seeds)),
            heap_slope=sum(r["heap_slope"] for r in rows) / len(rows),
            frag_ratio_end=sum(r["frag_ratio_end"] for r in rows) / len(rows),
            queue_p99=max(r["queue_p99"] for r in rows),
            queue_slope=sum(r["queue_slope"] for r in rows) / len(rows),
            rssi_step=sum(r["rssi_median_first"] - r["rssi_median_last"] for r in rows)
            / len(rows),
            rssi_alarm_h=min(
                (
                    r["rssi_threshold_alarm_h"]
                    for r in rows
                    if r["rssi_threshold_alarm_h"] is not None
                ),
                default=None,
            ),
        )

    return dict(
        hours=hours,
        sample_s=sample_s,
        seeds=list(seeds),
        builds=builds,
        cause_totals=cause_totals,
        classifiers=[classify(cause_totals, n) for n in CLASSIFIERS],
        resets_all=len(all_resets),
    )


def sweeps() -> dict:
    """Does the leak survive our sampling and window choices?"""
    out = {"sample": [], "window": [], "leak_truth": BUILDS["A"]["leak_kb_h"]}
    for iv in (10, 30, 60, 300):
        est, cap, ev, rows, p99 = [], [], [], [], []
        for seed in SEEDS:
            s = series("A", seed, iv, HOURS)
            est.append(slope_over(s, 0, HOURS, "heap"))
            cap.append(captured_events(s))
            ev.append(len(s["events"]))
            rows.append(len(s["t"]))
            p99.append(sorted(s["queue"])[int(len(s["queue"]) * 0.99)])
        mean = sum(e["slope"] for e in est) / len(est)
        se = sum(e["se"] for e in est) / len(est)
        out["sample"].append(
            dict(
                interval_s=iv,
                rows=int(sum(rows) / len(rows)),
                ring_hours=RING_SLOTS * iv / 3600.0,
                slope=mean,
                se=se,
                error=mean - (-BUILDS["A"]["leak_kb_h"]),
                capture_pct=100.0 * sum(cap) / sum(ev),
                queue_p99=sum(p99) / len(p99),
            )
        )
    for w in (1, 3, 6, 12, 24):
        lat = [
            first_alarm(series("A", seed, SAMPLE_S, HOURS), "heap", -0.05, w)
            for seed in SEEDS
        ]
        lat = [x for x in lat if x is not None]
        fa = [
            count_windows(series("B", seed, SAMPLE_S, HOURS), "heap", w, -0.05)
            for seed in SEEDS
        ]
        out["window"].append(
            dict(
                window_h=w,
                latency_h=(sum(lat) / len(lat)) if lat else None,
                detected=len(lat),
                false_alarms=sum(fa),
                windows=len(
                    range(
                        int(w * 3600 / SAMPLE_S),
                        25920,
                        max(1, int(w * 3600 / SAMPLE_S) // 2),
                    )
                ),
            )
        )
    return out


def gate(report: dict, build: str = "E") -> dict:
    """Six release criteria. A criterion that was not measured is red — a number nobody
    recorded is not a pass."""
    b = report["builds"][build]
    m = b["runs"][0] if b["runs"] else {}
    checks = []

    def add(key, ko, ok, value, note):
        checks.append(dict(key=key, label=ko, ok=bool(ok), value=value, note=note))

    add(
        "heap_budget",
        "힙 누수 예산(추세)",
        abs(b["heap_slope"]) <= 0.05,
        round(b["heap_slope"], 4),
        "72시간 OLS 기울기, 예산 ±0.05 KB/h",
    )
    add(
        "frag_ratio",
        "단편화 비율(최대 블록/여유)",
        b["frag_ratio_end"] >= 0.55,
        round(b["frag_ratio_end"], 3),
        "1,610 B AES 버퍼가 들어갈 최대 블록",
    )
    add(
        "queue",
        "송신 큐 p99·기울기",
        b["queue_p99"] <= 22.0 and abs(b["queue_slope"]) <= 0.02,
        round(b["queue_p99"], 2),
        "재키 스파이크 포함 p99 ≤ 22, 증가 기울기 ≤ 0.02/h",
    )
    add(
        "rssi",
        "RSSI 환경 단차 분리",
        abs(b["rssi_step"]) > 3.0 and abs(m.get("rssi_slope_last", 0.0)) < 0.2,
        round(b["rssi_step"], 2),
        "참조 스테이션과 같은 단차면 환경, 기기 추세는 따로",
    )
    add(
        "reset_cause",
        "리셋 원인 분류 완전성",
        report["classifiers"][-1]["unknown"] == 0
        and report["classifiers"][-1]["misattributed"] == 0,
        f"{report['classifiers'][-1]['unknown']} unknown",
        "UNKNOWN 0 · 오분류 0",
    )
    add(
        "mtbf",
        "MTBF 90 % 하한",
        b["mtbf"]["lower"] >= 120.0,
        round(b["mtbf"]["lower"], 1),
        f"목표 120 h · 리셋 {b['mtbf']['resets']}건",
    )
    return dict(
        build=build,
        checks=checks,
        passed=sum(1 for c in checks if c["ok"]),
        total=len(checks),
        red=[c["key"] for c in checks if not c["ok"]],
    )


def gate_matrix(report: dict) -> dict:
    return {name: gate(report, name) for name in BUILD_ORDER}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--json")
    ap.add_argument("--hours", type=float, default=HOURS)
    ap.add_argument("--sample", type=int, default=SAMPLE_S)
    ap.add_argument("--seeds", type=int, default=3)
    args = ap.parse_args()

    seeds = SEEDS if args.seeds == 3 else SEEDS_LONG[: args.seeds]
    rep = run(seeds=seeds, hours=args.hours, sample_s=args.sample)
    rep["sweeps"] = sweeps()
    rep["gate"] = gate_matrix(rep)
    long_rep = run(seeds=SEEDS_LONG, hours=HOURS, sample_s=SAMPLE_S)
    rep["gate_long"] = gate(long_rep, "E")
    rep["builds_long"] = {
        n: dict(
            resets=long_rep["builds"][n]["resets"], mtbf=long_rep["builds"][n]["mtbf"]
        )
        for n in BUILD_ORDER
    }
    rep["hours_needed_120h"] = hours_needed_for_lower(120.0, 0)

    if args.json:
        p = Path(args.json)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(rep, ensure_ascii=False, indent=1))

    print(f"hours={rep['hours']} sample={rep['sample_s']}s seeds={rep['seeds']}")
    for name in BUILD_ORDER:
        b = rep["builds"][name]
        print(
            f" {name} {b['label']:<24} heap {b['heap_slope']:+.4f} KB/h  "
            f"frag {b['frag_ratio_end']:.3f}  q99 {b['queue_p99']:5.2f}  "
            f"resets {b['resets']:>2}  MTBF {b['mtbf']['point']:7.1f} "
            f"(lower {b['mtbf']['lower']:6.1f})  gate {rep['gate'][name]['passed']}/6 "
            f"red={rep['gate'][name]['red']}"
        )
    for c in rep["classifiers"]:
        print(
            f" {c['label']:<18} correct {c['correct']:>3}/{c['total']} "
            f"({c['accuracy'] * 100:5.1f} %)  mis {c['misattributed']:>2}  "
            f"unknown {c['unknown']:>2}"
        )
    print(" sampling sweep")
    for e in rep["sweeps"]["sample"]:
        print(
            f"   {e['interval_s']:>3}s rows {e['rows']:>5} ring {e['ring_hours']:5.1f}h "
            f"slope {e['slope']:+.4f} se {e['se']:.5f} capture {e['capture_pct']:5.1f}% "
            f"q99 {e['queue_p99']:5.2f}"
        )
    print(" window sweep")
    for e in rep["sweeps"]["window"]:
        print(
            f"   {e['window_h']:>2}h latency {e['latency_h']} false_alarms {e['false_alarms']}"
            f"/{e['windows'] * 3} windows"
        )
    print(
        " gate_long(E, 5 seeds):",
        rep["gate_long"]["passed"],
        "/6",
        "lower",
        rep["gate_long"]["checks"][-1]["value"],
    )
    print(
        " hours needed for a 120 h lower bound at 0 resets:",
        round(rep["hours_needed_120h"], 1),
        "h",
    )


if __name__ == "__main__":
    main()
