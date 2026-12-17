"""한 기준표, 한 판정 함수 — 낮 PR 게이트와 밤 증명 게이트의 판정을 통일한다.

지금까지 두 문은 같은 임계값을 서로 다른 규칙으로 판정했다.

  · 낮 PR 문   — 시드 10/5/5/5 개, **점추정**을 임계값과 바로 비교(한 번이라도 넘으면 빨강)
  · 밤 증명 문 — 시드 96/96/20/20 개, 비율 지표만 **Wilson 95 % 구간 전체**가 기준 안쪽이면 초록
                 (반응 p95·이동 거리는 밤에도 점추정이었다)

같은 커밋이 두 문에서 다른 답을 받는 이유는 크게 셋이다.

  1. 규칙이 다르다 — 점추정은 표본이 작을수록 기준 근처의 정상 코드를 빨강으로 만든다.
  2. 지표마다 구간이 다르다 — 비율 두 개만 구간 판정을 받고 분위수·최댓값 두 개는 점추정이었다.
  3. 어휘가 다르다 — 게이트는 PASS/FAIL, 야간 게이트는 PASS/FLAKY/REGRESSION, 격리 목록은
     PASS_ABSORBED/EXPIRED. 같은 '미결'인데 이름이 세 가지다.

이 모듈은 그 셋을 하나로 모은다.

  · 기준표 하나   — `qa/gate_policy.json` (임계값·시드 블록·신뢰수준·모드별 규약)
  · 판정 함수 하나 — `judge()` → **PROVEN / REFUTED / UNDECIDED** 세 값
  · 시드 블록 중첩 — 낮 문 시드는 밤 문 시드의 접두사다(seed0 공유). 같은 증거가 자라기만 한다.

세 값의 뜻은 모드와 무관하게 같다.

  PROVEN    — 95 % 구간 전체가 기준을 만족한다(증명)
  REFUTED   — 95 % 구간 전체가 기준을 위반한다(반증)
  UNDECIDED — 구간이 기준을 가로지른다(표본 부족)

모드가 바꾸는 것은 "무엇을 초록으로 부를지" 뿐이다.

  · PR 문    — REFUTED 만 막는다. UNDECIDED 는 초록이되 이름이 **PROVISIONAL(미증명)** 이다.
  · 밤 증명 문 — PROVEN 만 초록이다. UNDECIDED 는 **UNPROVEN(exit 2)**, REFUTED 는 red(exit 1).
"""

from __future__ import annotations

import json
import math
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Mapping, Sequence

ROOT = Path(__file__).resolve().parents[1]
POLICY_PATH = ROOT / "qa" / "gate_policy.json"
Z95 = 1.96
Z99 = 2.5758

PROVEN = "PROVEN"
REFUTED = "REFUTED"
UNDECIDED = "UNDECIDED"
STATES = (PROVEN, REFUTED, UNDECIDED)


# ────────────────────────────── 기준표 ──────────────────────────────
@dataclass(frozen=True)
class CheckPolicy:
    """검사 1개의 정책 — 임계값·사건·시드 블록. 모든 문이 이 객체 하나를 읽는다."""

    cid: str
    kind: str              # "rate" | "zero"
    event: str             # "trip" | "reaction_over" | "distance_over"
    op: str                # "<=" | ">="
    threshold: float
    seed0: int
    pr_seeds: int
    night_seeds: int
    escalate_to: int
    metric_threshold: float | None = None   # latency: 반응 시간 기준(0.75 s)
    budget_pct: float = 5.0                 # zero 검사·latency 위반율 예산
    unit: str = ""

    def seeds_for(self, mode: str) -> int:
        if mode == "pr":
            return self.pr_seeds
        if mode == "nightly":
            return self.night_seeds
        raise ValueError(f"알 수 없는 모드: {mode}")

    def seed_block(self, n: int) -> list[int]:
        return [self.seed0 + i for i in range(n)]

    @property
    def nested(self) -> bool:
        """밤 블록이 낮 블록의 접두사인가 — 같은 증거가 자라기만 하는 조건."""
        return 0 < self.pr_seeds <= self.escalate_to <= self.night_seeds


def load_policy(path: Path | str = POLICY_PATH) -> dict[str, CheckPolicy]:
    raw = json.loads(Path(path).read_text(encoding="utf-8"))
    budget_default = float(raw.get("budget_pct", 5.0))
    out: dict[str, CheckPolicy] = {}
    for cid, c in raw["checks"].items():
        out[cid] = CheckPolicy(
            cid=cid,
            kind=c.get("kind", "rate"),
            event=c["event"],
            op=c["op"],
            threshold=float(c["threshold"]),
            seed0=int(c["seed0"]),
            pr_seeds=int(c["pr_seeds"]),
            night_seeds=int(c["night_seeds"]),
            escalate_to=int(c.get("escalate_to", c["pr_seeds"])),
            metric_threshold=(float(c["metric_threshold_s"]) if "metric_threshold_s" in c else None),
            budget_pct=float(c.get("budget_pct", budget_default)),
            unit=c.get("unit", ""),
        )
    return out


# ────────────────────────────── 구간과 판정 ──────────────────────────────
def wilson_interval(hits: int, trials: int, z: float = Z95) -> tuple[float, float]:
    """이항 비율의 Wilson 신뢰구간(%). 소표본에서도 0~0 % 로 붕괴하지 않는다.

    `experiments/gate.py` 의 `wilson_interval` 과 같은 식이다(이제 이 함수가 원본이고
    gate.py 가 이 함수를 다시 내보낸다).
    """
    if trials == 0:
        return (0.0, 100.0)
    p = hits / trials
    denom = 1.0 + z * z / trials
    centre = (p + z * z / (2.0 * trials)) / denom
    half = z * math.sqrt(p * (1.0 - p) / trials + z * z / (4.0 * trials * trials)) / denom
    return (round(100.0 * max(0.0, centre - half), 1), round(100.0 * min(1.0, centre + half), 1))


def _compare(value: float, op: str, threshold: float) -> bool:
    return value <= threshold if op == "<=" else value >= threshold


@dataclass(frozen=True)
class VerdictResult:
    state: str
    hits: int
    trials: int
    point_pct: float
    low_pct: float
    high_pct: float
    rule: str
    kind: str

    def as_dict(self) -> dict[str, Any]:
        return {
            "state": self.state,
            "hits": self.hits,
            "trials": self.trials,
            "point_pct": self.point_pct,
            "wilson95_pct": [self.low_pct, self.high_pct],
            "rule": self.rule,
            "kind": self.kind,
        }


def judge_rate(hits: int, trials: int, op: str, threshold: float, z: float = Z95) -> VerdictResult:
    """비율 지표의 세 값 판정(%). op 는 '<= threshold' 또는 '>= threshold'."""
    if trials <= 0:
        return VerdictResult(UNDECIDED, 0, 0, 0.0, 0.0, 100.0, f"rate {op} {threshold:g}", "rate")
    low, high = wilson_interval(hits, trials, z)
    point = round(100.0 * hits / trials, 1)
    if op == "<=":
        state = PROVEN if high <= threshold else (REFUTED if low > threshold else UNDECIDED)
    elif op == ">=":
        state = PROVEN if low >= threshold else (REFUTED if high < threshold else UNDECIDED)
    else:
        raise ValueError(op)
    return VerdictResult(state, hits, trials, point, low, high, f"rate {op} {threshold:g}", "rate")


def judge_zero(violations: int, trials: int, budget_pct: float = 5.0, z: float = Z95) -> VerdictResult:
    """0건 허용(hard cap) 검사.

    한 건이라도 관측되면 그 자리에서 반증이다(최댓값이 기준을 넘었다는 직접 증거).
    0건이면 95 % 상한이 예산 안으로 들어올 만큼 표본이 있어야 증명이고, 모자라면 미결이다.
    """
    low, high = wilson_interval(violations, trials, z)
    point = round(100.0 * violations / trials, 1) if trials else 0.0
    if violations > 0:
        state = REFUTED
    elif trials > 0 and high <= budget_pct:
        state = PROVEN
    else:
        state = UNDECIDED
    return VerdictResult(state, violations, trials, point, low, high, f"zero <= {budget_pct:g}", "zero")


def observe(spec: CheckPolicy, row: Mapping[str, Any]) -> int:
    """시드 1개의 결과 행 → 그 시드에서 사건이 났는가(1/0)."""
    if spec.event == "trip":
        return 1 if int(row.get("watchdog_trips", 0)) > 0 else 0
    if spec.event == "reaction_over":
        threshold = spec.metric_threshold if spec.metric_threshold is not None else spec.threshold
        reaction = row.get("stop_reaction_s")
        return 1 if (reaction is None or float(reaction) > threshold) else 0
    if spec.event == "distance_over":
        return 1 if float(row.get("distance_m", 0.0)) > spec.threshold else 0
    raise ValueError(spec.event)


def judge(spec: CheckPolicy, rows: Sequence[Mapping[str, Any]], z: float = Z95) -> VerdictResult:
    """행 목록 전체를 세어 세 값 중 하나를 돌려준다."""
    hits = sum(observe(spec, r) for r in rows)
    if spec.kind == "zero":
        return judge_zero(hits, len(rows), spec.budget_pct, z)
    return judge_rate(hits, len(rows), spec.op, spec.threshold, z)


# ────────────────────────────── 시드 승격(낮 문) ──────────────────────────────
@dataclass(frozen=True)
class Escalation:
    """낮 문이 미결일 때 접두 시드를 예산 한도까지 늘려 본 기록."""

    start_n: int
    final_n: int
    state: str
    steps: tuple[tuple[int, str, float], ...]   # (n, state, point) — 상태가 바뀐 지점만
    escalated: bool
    reason: str


def escalate_pr(spec: CheckPolicy, rows: Sequence[Mapping[str, Any]], z: float = Z95) -> Escalation:
    """PR 문의 승격 규칙.

    점추정이 기준 밖(빨강처럼 보임)인데 구간은 아직 미결이면, 그 자리에서 단정하지 않고
    같은 시드 블록의 접두사를 `escalate_to` 까지 한 개씩 늘려 결론(증명/반증)을 시도한다.
    점추정이 기준 안으로 돌아오거나 결론이 나면 멈춘다(예산 초과 없음).
    """
    start = min(spec.pr_seeds, len(rows))
    cap = min(spec.escalate_to, len(rows))
    history: list[tuple[int, str, float]] = []
    n = start
    last_state: str | None = None
    while True:
        res = judge(spec, rows[:n], z)
        history.append((n, res.state, res.point_pct))
        last_state = res.state
        point_failing = not _point_ok(spec, res)
        if res.state != UNDECIDED:
            reason = "resolved"
            break
        if not point_failing:
            reason = "point_back_inside"
            break
        if n >= cap:
            reason = "cap"
            break
        n += 1
    return Escalation(start, n, last_state or UNDECIDED, tuple(history), n > start, reason)


def _point_ok(spec: CheckPolicy, res: VerdictResult) -> bool:
    if spec.kind == "zero":
        return res.hits == 0
    return _compare(res.point_pct, spec.op, spec.threshold)


# ────────────────────────────── 모드별 판정 ──────────────────────────────
def summarize(results: Mapping[str, VerdictResult], mode: str) -> dict[str, Any]:
    """검사별 세 값 → 게이트 한 줄 판정과 종료 코드.

    · pr      : REFUTED 있으면 BLOCKED(1), 없고 UNDECIDED 있으면 PROVISIONAL(0), 전부 PROVEN 이면 PROVEN(0)
    · nightly : REFUTED 있으면 REFUTED(1), 없고 UNDECIDED 있으면 UNPROVEN(2), 전부 PROVEN 이면 CERTIFIED(0)
    """
    states = {cid: r.state for cid, r in results.items()}
    refuted = [cid for cid, s in states.items() if s == REFUTED]
    undecided = [cid for cid, s in states.items() if s == UNDECIDED]
    if mode == "pr":
        if refuted:
            outcome, exit_code = "BLOCKED", 1
        elif undecided:
            outcome, exit_code = "PROVISIONAL", 0
        else:
            outcome, exit_code = "PROVEN", 0
    elif mode == "nightly":
        if refuted:
            outcome, exit_code = "REFUTED", 1
        elif undecided:
            outcome, exit_code = "UNPROVEN", 2
        else:
            outcome, exit_code = "CERTIFIED", 0
    else:
        raise ValueError(f"알 수 없는 모드: {mode}")
    return {
        "mode": mode,
        "outcome": outcome,
        "exit_code": exit_code,
        "green": exit_code == 0,
        "states": states,
        "refuted": refuted,
        "undecided": undecided,
    }


# ────────────────────────────── 기존 어휘 → 세 값 ──────────────────────────────
LEGACY_OUTCOME = {
    # gate.py
    "PASS": PROVEN,
    "FAIL": REFUTED,
    # nightly_gate.py (14편)
    "REGRESSION": REFUTED,
    "FLAKY": UNDECIDED,
    # quarantine.py (15편)
    "PASS_ABSORBED": PROVEN,
    "EXPIRED": REFUTED,
}


def map_legacy_outcome(name: str) -> str:
    """기존 게이트·격리 목록의 어휘를 같은 세 값으로 옮긴다."""
    try:
        return LEGACY_OUTCOME[name]
    except KeyError as exc:  # pragma: no cover - 방어
        raise ValueError(f"모르는 판정 어휘: {name}") from exc
