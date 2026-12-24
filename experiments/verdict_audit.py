"""낮 PR 게이트와 밤 증명 게이트의 판정 감사 — 기준표 하나·판정 함수 하나가 실제로 무엇을 바꾸는가.

`experiments/gate_verdict.py` 의 세 값 판정(PROVEN/REFUTED/UNDECIDED)과 `qa/gate_policy.json`
기준표를 실제 고정 시드 블록(338런)에 적용해 잰다.

  · 같은 커밋을 기존 규칙(낮=점추정 25런, 밤=Wilson 232런)과 통일 규칙이 각각 어떻게 판정하는가
  · 기존 점추정 낮 문이 같은 96시드 안 5시드 창 92개 중 몇 개 창에서 빨강이 되는가
  · 실제 시드 접두사를 늘려 가며 판정이 PROVEN/REFUTED 로 바뀌는 첫 지점(n)
  · 두 단계 이항 계산으로 "기존 모순(낮 빨강·밤 초록)" 과 "통일 후 모순" 의 확률을 비교

실행:
  python3 experiments/verdict_audit.py --record          # 실제 MuJoCo 시드 블록 기록(약 85 s)
  python3 experiments/verdict_audit.py                    # 기록으로 감사(없으면 --record)
  python3 experiments/verdict_audit.py --json-out reports/verdict/audit.json
"""

from __future__ import annotations

import argparse
import json
import math
import os
import platform
import sys
import time
from math import comb
from pathlib import Path
from typing import Any, Mapping, Sequence

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from experiments import gate_verdict as gv

ROOT = Path(__file__).resolve().parents[1]

OUT = ROOT / "reports" / "verdict"
SEEDBANK = OUT / "seedbank.json"

# 실제 MuJoCo 폐루프 조건(experiments/gate.py build_gate 와 같다). 시드는 기준표의 seed0 에서 시작한다.
SCENARIOS: dict[str, dict[str, Any]] = {
    "nominal_no_false_alarm": {"scenario": "hold", "loss_pct": 0.0, "jitter_ms": 0.0},
    "loss60_detected": {"scenario": "hold", "loss_pct": 60.0, "jitter_ms": 200.0},
    "cut_stop_latency_p95": {"scenario": "cut", "loss_pct": 10.0, "jitter_ms": 200.0},
    "coldstart_deadlink_stands": {"scenario": "hold", "loss_pct": 100.0, "jitter_ms": 0.0},
}

# 12-16 이전 certify 크기 — 기존 밤 문(비율 2개만 bound, 나머지는 point)의 비교 기준
LEGACY_NIGHT_SEEDS = {
    "nominal_no_false_alarm": 96,
    "loss60_detected": 96,
    "cut_stop_latency_p95": 20,
    "coldstart_deadlink_stands": 20,
}
LEGACY_PR_SEEDS = {
    "nominal_no_false_alarm": 10,
    "loss60_detected": 5,
    "cut_stop_latency_p95": 5,
    "coldstart_deadlink_stands": 5,
}


# ────────────────────────────── 기록 ──────────────────────────────
def record_seedbank(policy: dict[str, gv.CheckPolicy], path: Path = SEEDBANK, watchdog_ms: float = 500.0) -> dict:
    """실제 MuJoCo 폐루프로 시드 블록을 돌아 시드별 결과 행을 남긴다."""
    from experiments import gate  # 늦은 import — 기록할 때만 MuJoCo 가 필요하다

    bank: dict[str, Any] = {
        "env": {
            "python": platform.python_version(),
            "platform": platform.platform(terse=True),
            "machine": platform.machine(),
            "cpu_count": os.cpu_count(),
        },
        "watchdog_ms": watchdog_ms,
        "checks": {},
    }
    started = time.time()
    for cid, spec in policy.items():
        scen = SCENARIOS[cid]
        t0 = time.time()
        rows = [
            gate.run_seed(cid, scen["loss_pct"], scen["jitter_ms"], scen["scenario"], seed, watchdog_ms)
            for seed in spec.seed_block(spec.night_seeds)
        ]
        bank["checks"][cid] = {
            "plan": {"seed0": spec.seed0, "n": spec.night_seeds, **scen},
            "rows": rows,
            "wall_s": round(time.time() - t0, 2),
        }
        print(f"  기록 {cid}: {len(rows)}시드 · {time.time() - t0:.1f} s", flush=True)
    bank["wall_s"] = round(time.time() - started, 1)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(bank, ensure_ascii=False), encoding="utf-8")
    return bank


def load_seedbank(path: Path = SEEDBANK, policy: dict[str, gv.CheckPolicy] | None = None) -> dict:
    if not path.is_file():
        if policy is None:
            raise FileNotFoundError(path)
        return record_seedbank(policy, path)
    return json.loads(path.read_text(encoding="utf-8"))


# ────────────────────────────── 기존 규칙 (비교용) ──────────────────────────────
def old_point_value(spec: gv.CheckPolicy, rows: Sequence[Mapping[str, Any]]) -> float:
    """기존 점추정 규칙이 보는 값 — gate.Check.value 와 같은 정의.

    trip_rate_pct  : trip 비율(%)
    reaction_p95_s : 반응이 있는 실행만 모아 p95 인덱스(int(round(0.95*(n-1)))) 값. 없으면 999
    distance_max_m : 이동 거리 최댓값
    """
    n = len(rows)
    if spec.kind == "rate" and spec.event == "trip":
        return round(100.0 * sum(gv.observe(spec, r) for r in rows) / n, 1) if n else 0.0
    if spec.event == "reaction_over":
        reacts = sorted(float(r["stop_reaction_s"]) for r in rows if r.get("stop_reaction_s") is not None)
        if not reacts:
            return 999.0
        return round(reacts[int(round(0.95 * (len(reacts) - 1)))], 3)
    if spec.event == "distance_over":
        return round(max(float(r["distance_m"]) for r in rows), 4)
    raise ValueError(spec.event)


def old_pr_passed(spec: gv.CheckPolicy, rows: Sequence[Mapping[str, Any]]) -> bool:
    """기존 낮 PR 문: 점추정을 임계값과 바로 비교(한 번이라도 넘으면 빨강)."""
    value = old_point_value(spec, rows)
    if spec.event == "reaction_over":
        threshold = spec.metric_threshold if spec.metric_threshold is not None else spec.threshold
        return value <= threshold
    if spec.event == "distance_over":
        return value <= spec.threshold
    return value <= spec.threshold if spec.op == "<=" else value >= spec.threshold


def old_night_passed(spec: gv.CheckPolicy, rows: Sequence[Mapping[str, Any]]) -> bool:
    """기존 밤 증명 문: trip_rate 두 개만 Wilson bound, p95·거리는 점추정."""
    if spec.event == "trip":
        hits = sum(gv.observe(spec, r) for r in rows)
        res = gv.judge_rate(hits, len(rows), spec.op, spec.threshold)
        return res.state == gv.PROVEN
    return old_pr_passed(spec, rows)


def disagreement_band(spec: gv.CheckPolicy) -> dict[str, Any]:
    """밤 시드 수 n 에서 k=0..n 을 훑어 기존 point 규칙과 bound 규칙이 갈리는 k 를 찾는다."""
    n = spec.night_seeds
    if spec.event == "trip":
        point_pass, bound_pass = [], []
        for k in range(n + 1):
            point_ok = (100.0 * k / n <= spec.threshold) if spec.op == "<=" else (100.0 * k / n >= spec.threshold)
            res = gv.judge_rate(k, n, spec.op, spec.threshold)
            if point_ok:
                point_pass.append(k)
            if res.state == gv.PROVEN:
                bound_pass.append(k)
        return {
            "n": n,
            "point_pass_bound_fail_k": [k for k in point_pass if k not in bound_pass],
            "point_fail_bound_pass_k": [k for k in bound_pass if k not in point_pass],
            "first_proven_k": bound_pass[0] if bound_pass else None,
        }
    # 위반율(rate) 로 환원되는 latency·cold: 점추정=위반율 ≤5 %, 통일=세 값 판정
    budget = spec.budget_pct
    if spec.kind == "zero":
        point_pass = [0]
        proven = [k for k in range(n + 1) if gv.judge_zero(k, n, budget).state == gv.PROVEN]
    else:
        point_pass = [k for k in range(n + 1) if 100.0 * k / n <= budget]
        proven = [k for k in range(n + 1) if gv.judge_rate(k, n, "<=", budget).state == gv.PROVEN]
    return {
        "n": n,
        "point_pass_bound_fail_k": [k for k in point_pass if k not in proven],
        "point_fail_bound_pass_k": [k for k in proven if k not in point_pass],
        "first_proven_k": proven[0] if proven else None,
    }


# ────────────────────────────── 시드 접두사 궤적 ──────────────────────────────
def prefix_trajectory(spec: gv.CheckPolicy, rows: Sequence[Mapping[str, Any]], max_n: int | None = None) -> list[dict]:
    """n=1..max_n 으로 접두사를 늘리며 판정이 바뀌는 지점만 남긴다."""
    limit = min(max_n or len(rows), len(rows))
    flips: list[dict] = []
    prev = None
    for n in range(1, limit + 1):
        res = gv.judge(spec, rows[:n])
        if res.state != prev:
            flips.append({
                "n": n,
                "seed": spec.seed0 + n - 1,
                "state": res.state,
                "hits": res.hits,
                "point_pct": res.point_pct,
                "low_pct": res.low_pct,
                "high_pct": res.high_pct,
            })
            prev = res.state
    return flips


def first_resolution(spec: gv.CheckPolicy, rows: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """낮 시드 수(pr_seeds) 이상에서 처음 PROVEN/REFUTED 가 나오는 n 과 추가 시드 수."""
    flips = prefix_trajectory(spec, rows)
    proven = next((f["n"] for f in flips if f["n"] >= spec.pr_seeds and f["state"] == gv.PROVEN), None)
    refuted = next((f["n"] for f in flips if f["n"] >= spec.pr_seeds and f["state"] == gv.REFUTED), None)
    first = next((f for f in flips if f["n"] >= spec.pr_seeds and f["state"] != gv.UNDECIDED), None)
    return {
        "first_proven_n": proven,
        "first_refuted_n": refuted,
        "first_resolved_n": first["n"] if first else None,
        "first_resolved_state": first["state"] if first else gv.UNDECIDED,
        "extra_runs_from_pr": (first["n"] - spec.pr_seeds) if first else None,
        "flips": flips,
    }


# ────────────────────────────── 시드 창 스캔 ──────────────────────────────
def window_scan(spec: gv.CheckPolicy, rows: Sequence[Mapping[str, Any]], window: int | None = None) -> dict[str, Any]:
    """같은 밤 블록 안을 window 시드 창으로 밀며 '기존 점추정 낮 문'과 '통일 반증'이 몇 창에서 빨강인가."""
    w = window or spec.pr_seeds
    old_red: list[int] = []
    new_refuted: list[int] = []
    new_proven: list[int] = []
    for start in range(0, len(rows) - w + 1):
        chunk = rows[start:start + w]
        if not old_pr_passed(spec, chunk):
            old_red.append(spec.seed0 + start)
        res = gv.judge(spec, chunk)
        if res.state == gv.REFUTED:
            new_refuted.append(spec.seed0 + start)
        elif res.state == gv.PROVEN:
            new_proven.append(spec.seed0 + start)
    return {
        "window": w,
        "windows": len(rows) - w + 1,
        "old_pr_red_windows": len(old_red),
        "old_pr_red_window_starts": old_red,
        "new_refuted_windows": len(new_refuted),
        "new_refuted_window_starts": new_refuted,
        "new_proven_windows": len(new_proven),
    }


# ────────────────────────────── 두 단계 이항 계산 ──────────────────────────────
def _pmf(k: int, n: int, p: float) -> float:
    if p <= 0.0:
        return 1.0 if k == 0 else 0.0
    if p >= 1.0:
        return 1.0 if k == n else 0.0
    return comb(n, k) * (p ** k) * ((1.0 - p) ** (n - k))


def _rows(n: int, hits: int) -> list[dict]:
    """이항 시드 n 개 중 사건 hits 개인 합성 행 — 판정 함수에 그대로 넣는다."""
    return [{"watchdog_trips": 1 if i < hits else 0,
             "stop_reaction_s": 1.0 if i < hits else 0.5,
             "distance_m": 1.0 if i < hits else 0.0} for i in range(n)]


def two_stage(spec: gv.CheckPolicy, p: float, z: float = gv.Z95) -> dict[str, float]:
    """같은 확률 p 에서 낮 접두 시드 → 레거시 밤 블록(20/96) → 통일 밤 블록(73/96) 순으로 이어 뽑을 때.

    세 구간(낮 n_day · 레거시 추가 r1 · 통일 추가 r2)을 정확한 이항 합으로 훑어
    '기존 모순(낮 빨강·밤 초록)' 과 '통일 모순(낮 반증·밤 증명)' 을 나란히 낸다.
    """
    n_day = spec.pr_seeds
    old_night_n = LEGACY_NIGHT_SEEDS[spec.cid]
    new_night_n = spec.night_seeds
    rest1 = old_night_n - n_day          # 레거시 밤 블록까지 자라는 구간
    rest2 = max(0, new_night_n - old_night_n)   # 통일 밤 블록이 더 도는 구간(latency·cold 53개)
    zero = spec.kind == "zero"

    out = {
        "p": p,
        "old_pr_red": 0.0, "new_pr_refuted": 0.0, "old_pr_provisional": 0.0,
        "old_contradiction": 0.0, "new_contradiction": 0.0,
        "night_proven": 0.0, "old_night_pass": 0.0, "day_green_night_red_old": 0.0,
    }
    for d in range(n_day + 1):
        pd = _pmf(d, n_day, p)
        if pd == 0.0:
            continue
        day_rows = _rows(n_day, d)
        old_pr_ok = old_pr_passed(spec, day_rows)
        new_day = gv.judge(spec, day_rows, z).state
        for r1 in range(rest1 + 1):
            p1 = _pmf(r1, rest1, p)
            if p1 == 0.0:
                continue
            old_block = day_rows + _rows(rest1, r1)   # 레거시 밤 블록(20/96)
            t_old = d + r1
            if spec.event == "trip":
                old_night_ok = gv.judge_rate(t_old, old_night_n, spec.op, spec.threshold, z).state == gv.PROVEN
            elif zero:
                old_night_ok = t_old == 0
            else:
                old_night_ok = (100.0 * t_old / old_night_n) <= spec.budget_pct
            for r2 in range(rest2 + 1):
                p2 = _pmf(r2, rest2, p)
                if p2 == 0.0:
                    continue
                w = pd * p1 * p2
                new_night = gv.judge(spec, old_block + _rows(rest2, r2), z).state == gv.PROVEN
                if not old_pr_ok:
                    out["old_pr_red"] += w
                if new_day == gv.REFUTED:
                    out["new_pr_refuted"] += w
                if new_day == gv.UNDECIDED:
                    out["old_pr_provisional"] += w
                if (not old_pr_ok) and old_night_ok:
                    out["old_contradiction"] += w
                if new_day == gv.REFUTED and new_night:
                    out["new_contradiction"] += w
                if new_night:
                    out["night_proven"] += w
                if old_night_ok:
                    out["old_night_pass"] += w
                if old_pr_ok and (not old_night_ok):
                    out["day_green_night_red_old"] += w
    return {k: (round(v, 6) if isinstance(v, float) and k != "p" else v) for k, v in out.items()}


# ────────────────────────────── 감사 본체 ──────────────────────────────
def audit(policy: dict[str, gv.CheckPolicy], bank: dict, raw_policy: dict | None = None) -> dict[str, Any]:
    raw_policy = raw_policy or json.loads((ROOT / "qa" / "gate_policy.json").read_text(encoding="utf-8"))
    out: dict[str, Any] = {"env": bank.get("env", {}), "recorded_wall_s": bank.get("wall_s"),
                           "policy_version": raw_policy.get("version"), "checks": {}}

    # 낮/unified 결과와 밤/unified 결과
    day_results: dict[str, gv.VerdictResult] = {}
    night_results: dict[str, gv.VerdictResult] = {}
    per: dict[str, Any] = {}
    for cid, spec in policy.items():
        rows = bank["checks"][cid]["rows"]
        day_block = rows[: spec.pr_seeds]
        night_block = rows[: spec.night_seeds]
        d_res = gv.judge(spec, day_block)
        n_res = gv.judge(spec, night_block)
        day_results[cid] = d_res
        night_results[cid] = n_res

        esc = gv.escalate_pr(spec, rows)
        per[cid] = {
            "seed_block": {"pr": spec.seed_block(spec.pr_seeds)[:1] + [spec.seed0 + spec.pr_seeds - 1],
                           "night": [spec.seed0, spec.seed0 + spec.night_seeds - 1],
                           "nested": spec.nested},
            "day": {**d_res.as_dict(), "escalation": {"final_n": esc.final_n, "state": esc.state,
                                                      "escalated": esc.escalated, "reason": esc.reason}},
            "night": n_res.as_dict(),
            "old_pr_point": {"passed": old_pr_passed(spec, day_block),
                             "value": old_point_value(spec, day_block)},
            "old_night": {"passed": old_night_passed(spec, rows[: LEGACY_NIGHT_SEEDS[cid]]),
                          "n": LEGACY_NIGHT_SEEDS[cid]},
            "resolution": first_resolution(spec, rows),
            "window_scan": window_scan(spec, rows),
            "disagreement_band": disagreement_band(spec),
            "wall_s": bank["checks"][cid].get("wall_s"),
        }

    out["day"] = {"mode": "pr", **{k: v for k, v in gv.summarize(day_results, "pr").items()
                                    if k in ("outcome", "exit_code", "green", "states")}}
    out["night"] = {"mode": "nightly", **{k: v for k, v in gv.summarize(night_results, "nightly").items()
                                          if k in ("outcome", "exit_code", "green", "states")}}
    out["checks"] = per
    out["old_rules_today"] = {
        "pr_point": {cid: per[cid]["old_pr_point"]["passed"] for cid in policy},
        "pr_point_red": [cid for cid in policy if not per[cid]["old_pr_point"]["passed"]],
        "night_legacy": {cid: per[cid]["old_night"]["passed"] for cid in policy},
        "night_legacy_red": [cid for cid in policy if not per[cid]["old_night"]["passed"]],
    }

    # 두 단계 이항 계산: 지표별 p 격자
    grids = {
        "nominal_no_false_alarm": [0.0, 0.01, 0.02, 0.03, 0.05, 0.08, 0.10],
        "loss60_detected": [0.85, 0.90, 0.93, 0.95, 0.98, 0.99],
        "cut_stop_latency_p95": [0.0, 0.01, 0.02, 0.05, 0.08, 0.10],
        "coldstart_deadlink_stands": [0.0, 0.01, 0.02, 0.05, 0.10],
    }
    out["two_stage"] = {cid: [two_stage(policy[cid], p) for p in grids[cid]] for cid in policy}

    # 실제 시드 창에서 기존 규칙이 빨강이 되던 창을 승격 시연으로
    demo: dict[str, Any] = {}
    detect = policy["loss60_detected"]
    rows = bank["checks"]["loss60_detected"]["rows"]
    w = detect.pr_seeds
    for start in range(0, len(rows) - w + 1):
        chunk = rows[start:start + w]
        if not old_pr_passed(detect, chunk):
            esc = gv.escalate_pr(detect, rows[start:])
            demo["detect_window_with_a_miss"] = {
                "window_start_seed": detect.seed0 + start,
                "window_seeds": [detect.seed0 + start, detect.seed0 + start + w - 1],
                "window_verdict": gv.judge(detect, chunk).as_dict(),
                "old_pr_point": {"passed": False, "value": old_point_value(detect, chunk)},
                "escalation": {"start_n": esc.start_n, "final_n": esc.final_n, "state": esc.state,
                               "reason": esc.reason,
                               "steps": [list(x) for x in esc.steps]},
                "full_block_verdict": gv.judge(detect, rows[start:]).as_dict(),
            }
            break
    for cid in ("cut_stop_latency_p95", "coldstart_deadlink_stands"):
        spec = policy[cid]
        demo.setdefault("legacy_night_20_to_73", {})[cid] = {
            "legacy_n20_verdict": gv.judge(spec, bank["checks"][cid]["rows"][:20]).as_dict(),
            "night_n73_verdict": gv.judge(spec, bank["checks"][cid]["rows"][:73]).as_dict(),
        }
    out["escalation_demo"] = demo
    return out


def print_summary(a: dict[str, Any]) -> None:
    env = a.get("env", {})
    print(f"장애 주입 게이트 판정 감사 · 기준표 qa/gate_policy.json v{a.get('policy_version')} · "
          f"{env.get('platform', '?')} · CPython {env.get('python', '?')} · 시드 기록 {a.get('recorded_wall_s')} s")
    d, n = a["day"], a["night"]
    print(f"[낮 PR 문 · unified/pr] {d['outcome']} (exit {d['exit_code']}) — 반증만 막고 미결은 미증명으로 통과")
    for cid, c in a["checks"].items():
        v = c["day"]
        lo, hi = v["wilson95_pct"]
        print(f"  {v['state']:<9} {cid:<26} {v['hits']:>3}/{v['trials']:<3} CI95 {lo:>4.1f}~{hi:<4.1f}%")
    print(f"[밤 증명 문 · unified/nightly] {n['outcome']} (exit {n['exit_code']}) — 증명만 통과")
    for cid, c in a["checks"].items():
        v = c["night"]
        lo, hi = v["wilson95_pct"]
        print(f"  {v['state']:<9} {cid:<26} {v['hits']:>3}/{v['trials']:<3} CI95 {lo:>4.1f}~{hi:<4.1f}%")
    old = a["old_rules_today"]
    print(f"[기존 규칙 오늘] 낮 point 빨강 {len(old['pr_point_red'])}/4 · 밤 legacy 빨강 {len(old['night_legacy_red'])}/4")
    for cid, c in a["checks"].items():
        ws = c["window_scan"]
        rs = c["resolution"]
        print(f"[시드 접두사] {cid:<26} 첫 PROVEN n={rs['first_proven_n']} (+{rs['extra_runs_from_pr']}런) · "
              f"{ws['window']}시드 창 {ws['windows']}개 중 기존 빨강 {ws['old_pr_red_windows']} · 통일 반증 {ws['new_refuted_windows']}")
    for cid in ("nominal_no_false_alarm", "loss60_detected"):
        for row in a["two_stage"][cid]:
            if (cid == "loss60_detected" and row["p"] in (0.90, 0.95, 0.98)) or (cid == "nominal_no_false_alarm" and row["p"] in (0.02, 0.03, 0.05)):
                print(f"[두 단계 이항] {cid:<26} p={row['p']:.2f} 기존 낮 빨강 {100*row['old_pr_red']:5.1f}% → 통일 반증 {100*row['new_pr_refuted']:4.1f}% · "
                      f"기존 모순 {100*row['old_contradiction']:4.1f}% → 통일 {100*row['new_contradiction']:4.2f}% · 밤 증명 {100*row['night_proven']:4.1f}%")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--record", action="store_true", help="실제 MuJoCo 시드 블록을 다시 기록")
    ap.add_argument("--seedbank", default=str(SEEDBANK))
    ap.add_argument("--json-out", default=str(OUT / "audit.json"))
    ap.add_argument("--quiet", action="store_true")
    args = ap.parse_args(argv)

    policy = gv.load_policy()
    sb_path = Path(args.seedbank)
    if args.record or not sb_path.is_file():
        bank = record_seedbank(policy, sb_path)
    else:
        bank = load_seedbank(sb_path, policy)
    result = audit(policy, bank)
    out_path = Path(args.json_out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
    if not args.quiet:
        print_summary(result)
        print(f"  → {out_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
