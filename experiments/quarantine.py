"""간헐 실패(플레이키) 격리 목록과 야간 게이트 연계 — 지우지도, 무시하지도 않는다.

14편의 야간 게이트는 실패를 `회귀`(모두 실패)와 `오탐`(일부만 실패)으로 갈랐다. 그런데 오탐으로
갈린 다음에 할 일이 없었다. 선택지는 셋뿐이었다.

  · 지운다        그 검사가 지키던 경계가 조용히 사라진다. 다음 회귀는 아무도 안 본다.
  · 무시한다      빨간불이 배경이 된다. 진짜 회귀가 그 속에 묻힌다.
  · 고친다        원인을 모르는 채로 문턱을 느슨하게 만들면, 그게 다음 회귀를 통과시킨다.

여기서 만드는 것은 네 번째다: **격리 목록(quarantine manifest)**. 검사는 계속 돌고, 결과는 계속
기록하되, 그 실패 하나로 게이트를 세우지는 않는다. 대신 다섯 가지 규칙이 그 목록이 무덤이 되지
않게 막는다.

  ① 자동 격리   같은 검사가 `window_nights` 안에 `auto_after` 번 실패하면 목록에 올린다
  ② 결정적 실패 격리 중이어도 **한 밤에 전부 실패**하면 회귀로 승격한다(회귀를 숨기지 않는다)
  ③ 만료        `review_by` 가 지나면 그날 게이트는 빨간불 — 갱신은 사람이 한다
  ④ 재승격      `promote_after_passes` 연속 통과하면 목록에서 내린다
  ⑤ 정원        목록이 `max_entries` 를 넘으면 자동 격리 대신 빨간불

실행

    python3 experiments/quarantine.py --record --nights 12 --repeats 5   # 실제 측정으로 밤을 기록
    python3 experiments/quarantine.py --replay                            # 같은 기록에 정책을 두 번 적용
    python3 experiments/quarantine.py --emit --repeats 5                  # 한 밤만 측정해 JSON 으로
"""

from __future__ import annotations

import argparse
import copy
import datetime as dt
import json
import os
import shutil
import subprocess
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Sequence

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from experiments.default_contract import apply_mutant, copy_repo, load_contract, run_checks  # noqa: E402
from experiments.default_contract import DEFAULT_MUTANTS  # noqa: E402
from experiments.jitter_probe import _start_load, _stop_load, measure_periodic, percentile  # noqa: E402
from sim.ros2_bridge import BridgeConfig, ROS2BridgeCore, Twist  # noqa: E402

MANIFEST_PATH = ROOT / "qa" / "quarantine.json"
BUDGET_PATH = ROOT / "qa" / "timing_budget.json"
REPORTS = ROOT / "reports" / "quarantine"

CONTRACT_CHECKS = ("watchdog_stops_within_budget", "linear_cap_below_mechanical_limit")
NOMINAL = "nominal::command_applied"


# ────────────────────────────── 한 밤의 측정 ──────────────────────────────
def load_budget(path: Path = BUDGET_PATH) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def one_repeat(budget: dict[str, Any]) -> tuple[dict[str, bool], dict[str, float]]:
    """밤 1회 실행 = 검사 묶음. timing 검사는 이 호스트의 실제 기상 지연을 잰다."""
    checks: dict[str, bool] = {}
    measured: dict[str, float] = {}
    for name, cfg in budget["checks"].items():
        m = measure_periodic(1.0 / cfg["rate_hz"], cfg["duration_s"])
        value = m.get(cfg["statistic"], float("nan"))
        measured[name] = value
        checks[name] = bool(value == value and value <= cfg["deadline_ms"])  # NaN 은 실패

    contract = load_contract()
    by_name = {r.name: r.ok for r in run_checks(contract)}
    for name in CONTRACT_CHECKS:
        checks[f"contract::{name}"] = by_name.get(name, False)

    core = ROS2BridgeCore(BridgeConfig())
    core.on_cmd_vel(Twist(0.3, 0.1), 0.0)
    checks[NOMINAL] = core.tick(0.02) == Twist(0.3, 0.1)
    return checks, measured


def run_night(repeats: int, budget: dict[str, Any]) -> dict[str, Any]:
    failed: dict[str, int] = {}
    values: dict[str, list[float]] = {}
    t0 = time.perf_counter()
    for _ in range(repeats):
        checks, measured = one_repeat(budget)
        for name, ok in checks.items():
            failed[name] = failed.get(name, 0) + (0 if ok else 1)
        for name, v in measured.items():
            values.setdefault(name, []).append(v)
    return {
        "repeats": repeats,
        "failed": failed,
        "checks": sorted(failed),
        "p99": {k: [round(x, 3) for x in v] for k, v in values.items()},
        "wall_s": round(time.perf_counter() - t0, 2),
    }


# ────────────────────────────── 격리 목록 ──────────────────────────────
@dataclass
class Entry:
    check: str
    reason: str = "TIMING"
    owner: str = "qa"
    created: str = ""
    review_by: str = ""
    status: str = "quarantined"          # quarantined | expired | promoted | retired
    streak: int = 0
    history: list[dict[str, Any]] = field(default_factory=list)
    note: str = ""

    def as_dict(self) -> dict[str, Any]:
        return {
            "check": self.check,
            "reason": self.reason,
            "owner": self.owner,
            "created": self.created,
            "review_by": self.review_by,
            "status": self.status,
            "streak": self.streak,
            "history": self.history,
            "note": self.note,
        }


DEFAULT_POLICY = {
    "auto_after": 2,
    "window_nights": 5,
    "max_entries": 4,
    "promote_after_passes": 5,
    "review_days": 14,
    "max_fail_rate": 0.5,
}


def load_manifest(path: Path = MANIFEST_PATH) -> dict[str, Any]:
    if not path.is_file():
        return {"version": 1, "policy": dict(DEFAULT_POLICY), "entries": []}
    return json.loads(path.read_text(encoding="utf-8"))


def entries_from(manifest: dict[str, Any]) -> list[Entry]:
    return [Entry(**e) for e in manifest.get("entries", [])]


class Board:
    """한 밤씩 정책을 적용하며 상태를 굴린다 — 같은 기록을 '정책 없이' 한 번 더 굴려 비교한다."""

    def __init__(
        self,
        policy: dict[str, Any] | None = None,
        entries: Sequence[Entry] | None = None,
        start_date: dt.date = dt.date(2026, 12, 16),
        apply_policy: bool = True,
    ) -> None:
        self.policy = dict(DEFAULT_POLICY)
        self.policy.update(policy or {})
        self.entries: list[Entry] = [copy.deepcopy(e) for e in (entries or [])]
        self.start_date = start_date
        self.apply_policy = apply_policy
        self.history: dict[str, list[tuple[int, int]]] = {}
        self.nights: list[dict[str, Any]] = []
        self.counters = {
            "nights": 0,
            "red": 0,
            "red_no_policy": 0,
            "absorbed_failures": 0,
            "absorbed_nights": 0,
            "escalations": 0,
            "expired_nights": 0,
            "quarantined": 0,
            "promoted": 0,
            "retired": 0,
            "capacity_blocks": 0,
            "final_entries": 0,
            "max_entries_seen": len(self.entries),
        }

    # ── 편의 ──
    def date_for(self, night: int) -> dt.date:
        return self.start_date + dt.timedelta(days=night - 1)

    def active(self) -> list[Entry]:
        return [e for e in self.entries if e.status in ("quarantined", "expired")]

    def find(self, check: str) -> Entry | None:
        for e in self.entries:
            if e.check == check and e.status in ("quarantined", "expired"):
                return e
        return None

    def renew(self, check: str, night: int, days: int | None = None) -> None:
        entry = self.find(check)
        if entry is None:
            return
        days = days or self.policy["review_days"]
        entry.review_by = (self.date_for(night) + dt.timedelta(days=days)).isoformat()
        entry.status = "quarantined"
        entry.streak = 0
        entry.note = f"{self.date_for(night).isoformat()} 갱신 — {entry.reason} 원인 조사 중"

    # ── 한 밤 ──
    def run(self, night: int, result: dict[str, Any]) -> dict[str, Any]:
        today = self.date_for(night)
        today_s = today.isoformat()
        repeats = int(result["repeats"])
        failing = {c: n for c, n in result["failed"].items() if n > 0}
        decisions: list[dict[str, Any]] = []
        notes: list[str] = []

        # ① 정원·만료 점검 (실패와 무관하게 매일)
        expired = [e for e in self.active() if e.status == "quarantined" and e.review_by and e.review_by < today_s]
        for e in expired:
            e.status = "expired"
            notes.append(f"격리 만료: {e.check} (review_by {e.review_by})")

        # ② 검사가 스위트에 없으면 만료가 아니라 정리 대상
        for e in self.active():
            if e.check not in result["checks"]:
                e.status = "retired"
                e.note = "검사가 스위트에서 사라졌다 — 만료가 아니라 정리"
                self.counters["retired"] += 1
                notes.append(f"정리: {e.check}")

        if not self.apply_policy:
            # 정책 없이(기록만) 굴린 비교군: 실패하면 그냥 빨간불
            red = bool(failing)
            for c, n in failing.items():
                decisions.append({"check": c, "failed": n, "kind": "regression" if n == repeats else "flaky"})
            verdict = "REGRESSION" if any(n == repeats for n in failing.values()) else ("FLAKY" if failing else "PASS")
            code = {"REGRESSION": 1, "FLAKY": 2, "PASS": 0}[verdict]
            record = self._record(night, result, verdict, decisions, notes, code)
            self.counters["red_no_policy"] += int(red)
            return record

        absorbed = 0
        escalated: list[dict[str, Any]] = []

        # ③ 실패한 검사 판정
        for check, n in sorted(failing.items()):
            entry = self.find(check)
            if entry is None:
                if n == repeats:
                    # 한 밤에 전부 실패한 검사는 '간헐'이 아니다 — 격리가 아니라 회귀
                    decisions.append({"check": check, "failed": n, "kind": "regression"})
                    escalated.append(decisions[-1])
                    self.history.setdefault(check, []).append((night, n))
                    continue
                hist = self.history.get(check, []) + [(night, n)]
                window = [h for h in hist if h[0] >= night - self.policy["window_nights"] + 1]
                hits = sum(1 for h in window if h[1] > 0)
                if hits >= self.policy["auto_after"]:
                    if len(self.active()) < self.policy["max_entries"]:
                        entry = Entry(
                            check=check,
                            reason="TIMING" if check.startswith("timing::") else "ENV",
                            created=today_s,
                            review_by=(today + dt.timedelta(days=self.policy["review_days"])).isoformat(),
                            history=[{"night": h[0], "failed": h[1], "runs": repeats} for h in hist],
                            note=f"{self.policy['window_nights']}밤 안에 {hits}번 실패 — 자동 격리",
                        )
                        self.entries.append(entry)
                        self.counters["quarantined"] += 1
                        decisions.append({"check": check, "failed": n, "kind": "quarantined_now"})
                        absorbed += 1
                        notes.append(f"격리 등록: {check} ({hits}/{self.policy['window_nights']}밤)")
                    else:
                        self.counters["capacity_blocks"] += 1
                        decisions.append({"check": check, "failed": n, "kind": "quarantine_full"})
                        escalated.append(decisions[-1])
                        notes.append(f"정원 초과({self.policy['max_entries']}): {check} 는 격리 대신 빨간불")
                else:
                    decisions.append(
                        {"check": check, "failed": n, "kind": "regression" if n == repeats else "flaky"}
                    )
                    escalated.append(decisions[-1])
            else:
                rate = n / repeats
                if today_s >= entry.review_by:
                    decisions.append({"check": check, "failed": n, "kind": "expired"})
                    escalated.append(decisions[-1])
                elif n == repeats:
                    decisions.append({"check": check, "failed": n, "kind": "quarantined_deterministic"})
                    escalated.append(decisions[-1])
                    notes.append(f"격리 중인데 전부 실패: {check} → 회귀로 승격")
                elif rate > self.policy["max_fail_rate"]:
                    decisions.append({"check": check, "failed": n, "kind": "quarantined_rate"})
                    escalated.append(decisions[-1])
                else:
                    decisions.append({"check": check, "failed": n, "kind": "absorbed"})
                    absorbed += 1
            if entry is not None:
                entry.history.append({"night": night, "failed": n, "runs": repeats})
            self.history.setdefault(check, []).append((night, n))

        # ④ 통과한 검사 — 연속 통과면 재승격
        for check in result["checks"]:
            if check in failing:
                continue
            entry = self.find(check)
            if entry is None or entry.status != "quarantined":
                continue
            entry.streak += 1
            if entry.streak >= self.policy["promote_after_passes"]:
                entry.status = "promoted"
                entry.note = f"{entry.streak}연속 통과 — 재승격"
                self.counters["promoted"] += 1
                notes.append(f"재승격: {check}")

        # 만료는 실패가 없어도 빨간불(사람이 갱신해야 풀린다)
        expired_now = [e for e in self.entries if e.status == "expired"]
        if expired_now and not any(d["kind"] == "expired" for d in decisions):
            for e in expired_now:
                decisions.append({"check": e.check, "failed": 0, "kind": "expired"})

        if any(d["kind"] == "expired" for d in decisions):
            verdict, exit_code = "EXPIRED", 4
        elif any(d["kind"] in ("quarantined_deterministic", "regression", "quarantine_full") for d in decisions):
            verdict, exit_code = "REGRESSION", 1
        elif any(d["kind"] == "quarantined_rate" for d in decisions):
            verdict, exit_code = "REGRESSION", 1
        elif any(d["kind"] in ("flaky",) for d in decisions):
            verdict, exit_code = "FLAKY", 2
        elif absorbed:
            verdict, exit_code = "PASS_ABSORBED", 0
        else:
            verdict, exit_code = "PASS", 0

        self.counters["absorbed_failures"] += absorbed
        self.counters["absorbed_nights"] += int(absorbed > 0 and verdict == "PASS_ABSORBED")
        self.counters["red"] += int(exit_code != 0)
        self.counters["expired_nights"] += int(verdict == "EXPIRED")
        self.counters["escalations"] += sum(
            1 for d in decisions if d["kind"] in ("quarantined_deterministic", "quarantined_rate", "quarantine_full")
        )
        return self._record(night, result, verdict, decisions, notes, exit_code)

    def _record(
        self,
        night: int,
        result: dict[str, Any],
        verdict: str,
        decisions: list[dict[str, Any]],
        notes: list[str],
        exit_code: int,
    ) -> dict[str, Any]:
        self.counters["nights"] += 1
        self.counters["final_entries"] = len(self.active())
        self.counters["max_entries_seen"] = max(self.counters["max_entries_seen"], len(self.active()))
        row = {
            "night": night,
            "date": self.date_for(night).isoformat(),
            "repeats": result["repeats"],
            "failed": {k: v for k, v in result["failed"].items() if v > 0},
            "p99": result.get("p99", {}),
            "verdict": verdict,
            "exit": exit_code,
            "decisions": decisions,
            "notes": notes,
            "entries": [e.as_dict() for e in self.entries],
        }
        self.nights.append(row)
        return row


# ────────────────────────────── 기록 · 리플레이 ──────────────────────────────
SCENARIO: list[dict[str, Any]] = (
    [{"night": n, "tree": "base"} for n in range(1, 9)]
    + [{"night": 9, "tree": "mutant", "mutant": "watchdog-default-750"}]
    + [{"night": 10, "tree": "base"}]
    + [{"night": 11, "tree": "tight"}]
    + [{"night": n, "tree": "base"} for n in range(12, 15)]
)


def _emit_night(repeats: int = 5) -> dict[str, Any]:
    return run_night(repeats, load_budget())


def _subprocess_night(tree: Path, repeats: int) -> dict[str, Any]:
    proc = subprocess.run(
        [sys.executable, "-m", "experiments.quarantine", "--emit", "--repeats", str(repeats)],
        cwd=tree,
        capture_output=True,
        text=True,
        timeout=600,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"밤 측정 실패({tree}): {proc.stderr[-400:]}")
    return json.loads(proc.stdout.strip().splitlines()[-1])


def record(
    nights: int = 12,
    repeats: int = 5,
    out: Path | None = None,
    trees_dir: Path | None = None,
) -> list[dict[str, Any]]:
    """실제로 밤을 돌린다 — 부하를 건 채 timing 검사를 재고, 회귀 밤에는 결함을 심은 사본을 쓴다."""
    out = out or REPORTS / "nights.jsonl"
    trees_dir = trees_dir or REPORTS / "trees"
    out.parent.mkdir(parents=True, exist_ok=True)
    scenario = [s for s in SCENARIO if s["night"] <= nights]
    procs, stop = _start_load(os.cpu_count() or 4)
    time.sleep(0.4)
    rows: list[dict[str, Any]] = []
    try:
        for step in scenario:
            night = step["night"]
            if step["tree"] == "base":
                res = run_night(repeats, load_budget())
            else:
                tree = trees_dir / f"night{night}-{step['tree']}"
                if tree.exists():
                    shutil.rmtree(tree)
                copy_repo(tree)
                if step["tree"] == "mutant":
                    mutant = next(m for m in DEFAULT_MUTANTS if m.mid == step["mutant"])
                    apply_mutant(tree, mutant)
                else:  # tight: 사람이 문턱 파일을 코드로 낮춘 상황(이미 격리된 검사에 적용)
                    budget = load_budget()
                    budget["checks"]["timing::wake_p99_100hz"]["deadline_ms"] = 0.05
                    (tree / "qa" / "timing_budget.json").write_text(
                        json.dumps(budget, ensure_ascii=False, indent=1), encoding="utf-8"
                    )
                res = _subprocess_night(tree, repeats)
            res.update({"night": night, "group": step["tree"], "mutant": step.get("mutant", "")})
            rows.append(res)
            summary = ", ".join(f"{k}={v}" for k, v in sorted(res["failed"].items()) if v) or "전부 통과"
            print(f"  night {night:>2} [{step['tree']:<6}] {res['wall_s']:>5.1f}s · {summary}")
            with out.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(res, ensure_ascii=False) + "\n")
    finally:
        _stop_load(procs, stop)
    return rows


def load_nights(path: Path | None = None) -> list[dict[str, Any]]:
    path = path or REPORTS / "nights.jsonl"
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def seed_manifest(nights: list[dict[str, Any]]) -> list[Entry]:
    """시리즈 시작 시점의 격리 목록 — 100 Hz 검사는 이미 격리돼 만료가 다가오고,
    작년 검사 하나는 스위트에 없는데 목록에만 남아 있다(정리 대상)."""
    start = dt.date(2026, 12, 16)
    return [
        Entry(
            check="timing::wake_p99_100hz",
            reason="TIMING",
            created=(start - dt.timedelta(days=20)).isoformat(),
            review_by=(start + dt.timedelta(days=4)).isoformat(),
            history=[{"night": -2, "failed": 2, "runs": 5}],
            note="20밤 전 격리 · 갱신 2주",
        ),
        Entry(
            check="legacy::scan_frame_timing",
            created=(start - dt.timedelta(days=90)).isoformat(),
            review_by=(start - dt.timedelta(days=30)).isoformat(),
            history=[],
            note="작년 검사 — 스위트에서 이미 사라졌다",
        ),
    ]


def replay(
    nights: list[dict[str, Any]],
    *,
    seed: Sequence[Entry] | None = None,
    policy: dict[str, Any] | None = None,
    renewals: dict[int, list[str]] | None = None,
) -> dict[str, Any]:
    """같은 기록에 정책을 두 번 적용한다 — 한 번은 그냥, 한 번은 격리 목록과 함께."""
    renewals = renewals or {}
    with_policy = Board(policy=policy, entries=seed, apply_policy=True)
    without = Board(policy=policy, entries=[], apply_policy=False)
    rows = []
    for night in nights:
        no = int(night["night"])
        for check in renewals.get(no, []):
            with_policy.renew(check, no)
        rows.append({"night": no, "baseline": without.run(no, night), "policy": with_policy.run(no, night)})
    summary = {
        "nights": len(nights),
        "baseline_red": without.counters["red_no_policy"],
        "policy_red": with_policy.counters["red"],
        "absorbed_failures": with_policy.counters["absorbed_failures"],
        "absorbed_nights": with_policy.counters["absorbed_nights"],
        "escalations": with_policy.counters["escalations"],
        "expired_nights": with_policy.counters["expired_nights"],
        "promotions": with_policy.counters["promoted"],
        "retired": with_policy.counters["retired"],
        "quarantined": with_policy.counters["quarantined"],
        "capacity_blocks": with_policy.counters["capacity_blocks"],
        "max_entries": with_policy.counters["max_entries_seen"],
        "final_entries": with_policy.counters["final_entries"],
        "policy": with_policy.policy,
    }
    return {"summary": summary, "nights": rows, "final_manifest": [e.as_dict() for e in with_policy.entries]}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="간헐 실패 격리 목록 · 야간 게이트 연계")
    ap.add_argument("--record", action="store_true", help="실제 밤을 돌려 기록한다")
    ap.add_argument("--emit", action="store_true", help="한 밤만 측정해 JSON 한 줄로 찍는다")
    ap.add_argument("--replay", action="store_true", help="기록에 정책을 적용해 비교한다")
    ap.add_argument("--nights", type=int, default=12)
    ap.add_argument("--repeats", type=int, default=5)
    ap.add_argument("--nights-out", default=str(REPORTS / "nights.jsonl"))
    ap.add_argument("--json-out", default=str(REPORTS / "replay.json"))
    ap.add_argument("--reset", action="store_true", help="기록 파일을 비우고 새로 시작")
    args = ap.parse_args(argv)
    if not (args.record or args.emit or args.replay):
        args.replay = True

    if args.emit:
        print(json.dumps(_emit_night(args.repeats), ensure_ascii=False))
        return 0

    if args.record:
        path = Path(args.nights_out)
        if args.reset and path.exists():
            path.unlink()
        if path.exists():
            path.unlink()  # 한 시리즈 = 한 파일(이어 붙이면 night 번호가 겹친다)
        print(f"[quarantine] {args.nights}밤 × {args.repeats}회 측정")
        record(args.nights, args.repeats, path)
        print(f"  → {path}")

    if args.replay:
        nights = load_nights(Path(args.nights_out))
        payload = replay(nights, seed=seed_manifest(nights), renewals={7: ["timing::wake_p99_100hz"]})
        s = payload["summary"]
        print(f"[quarantine] {s['nights']}밤 리플레이")
        print(f"  정책 없이: 빨간불 {s['baseline_red']}밤")
        print(
            f"  정책 적용: 빨간불 {s['policy_red']}밤 · 흡수한 실패 {s['absorbed_failures']}건"
            f"({s['absorbed_nights']}밤) · 승격 {s['escalations']} · 만료 {s['expired_nights']}밤"
            f" · 재승격 {s['promotions']} · 정리 {s['retired']}"
        )
        print(f"  목록: 등록 {s['quarantined']} · 최대 {s['max_entries']}개(정원 {s['policy']['max_entries']}) · 남은 {s['final_entries']}")
        for row in payload["nights"]:
            p = row["policy"]
            mark = {"PASS": "green", "PASS_ABSORBED": "green*", "FLAKY": "RED", "REGRESSION": "RED", "EXPIRED": "RED(4)"}[p["verdict"]]
            kinds = ",".join(sorted({d["kind"] for d in p["decisions"]})) or "-"
            print(f"  night {row['night']:>2} {p['date']}  {mark:<7} {kinds}")
        out = Path(args.json_out)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"  → {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
