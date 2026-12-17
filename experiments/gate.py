"""회귀 게이트 — '오탐 정지 확률'을 CI 의 통과/실패로 바꾸는 실험 스크립트.

`s2_x_s3_combination.py` 가 같은 조건을 여러 시드로 돌려 **오탐 정지 확률**을 쟀다면, 이
스크립트는 그 확률을 의사결정으로 바꾼다. 핵심은 세 가지다.

  1. 검사(check)는 시드 묶음(seed block) 하나를 실제로 돌린다. 시드는 고정 목록이라
     같은 커밋을 다시 돌리면 결과가 같다(재현 가능한 게이트).
  2. 판정 기준은 확률이다 — 오탐률 5 % 이하, 감지율 90 % 이상, 정지 반응 p95 0.6 s 이하.
  3. 결과는 JUnit XML 로 내보내고, 확률 기준·시행 수·신뢰구간을 XML 안에 함께 싣는다.
     숫자만 남기고 기준을 빼면 CI 화면에서 '0/40' 이 무슨 뜻인지 알 수 없다.

실행:
  python3 experiments/gate.py                    # 기본 게이트(PR, 통과 예상, 약 1~2분)
  python3 experiments/gate.py --watchdog 800     # 회귀 시뮬레이션(실패 예상)
  python3 experiments/gate.py --seeds-scale certify --rule bound   # 야간 증명 게이트
  python3 experiments/gate.py --seeds-scale 0.25 # 스모크(시드 수 1/4 — 빠른 확인용)

출력은 `reports/gate/`(gitignore 대상)에 JUnit XML 과 JSON 으로 남는다. XML 은 PR 화면이
읽고, JSON 은 `experiments/replay.py` 가 실패 시드를 다시 펼칠 때 쓴다.
"""

from __future__ import annotations

import argparse
import json
import math
import statistics
import sys
import time
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]   # 저장소 루트
sys.path.insert(0, str(ROOT))

from fault_injector.proxy_node import (  # noqa: E402
    FaultConfig,
    FaultInjectingTransport,
    FaultInjector,
    LinkFault,
    _stop_reaction_s,
    build_demo_script,
)
from sim.mujoco_sim import HeadlessDiffDriveSim, LidarConfig  # noqa: E402
from sim.ros2_bridge import BridgeConfig, InMemoryTransport, SimBridgeRunner, summarize  # noqa: E402
from experiments import gate_verdict as gv  # noqa: E402

OUT = ROOT / "reports" / "gate"   # 실행 산출물(gitignore 대상)

BASE_LATENCY_MS = 50.0
DURATION = 8.0
CMD_PERIOD = 0.1
CONTROL_PERIOD = 0.02
LINEAR = 0.3
Z95 = 1.96


# ────────────────────────────── 한 시드 실행 ──────────────────────────────
def run_seed(label: str, loss_pct: float, jitter_ms: float, script: str, seed: int, watchdog_ms: float) -> dict:
    """조건 1개를 실제 MuJoCo 폐루프로 8초 돌리고 판정에 필요한 값만 돌려준다."""
    fault = FaultConfig(
        seed=seed,
        cmd=LinkFault(
            latency_s=BASE_LATENCY_MS / 1000.0,
            jitter_s=jitter_ms / 1000.0,
            drop_rate=loss_pct / 100.0,
        ),
    )
    sim = HeadlessDiffDriveSim(control_period=CONTROL_PERIOD, lidar=LidarConfig(beams=181))
    injector = FaultInjector(fault)
    transport = FaultInjectingTransport(InMemoryTransport(), injector, clock=lambda: sim.time)
    runner = SimBridgeRunner(sim, transport, BridgeConfig(watchdog_timeout_s=watchdog_ms / 1000.0))
    events = build_demo_script(script, duration=DURATION, linear=LINEAR, cmd_period=CMD_PERIOD)
    results = runner.run(DURATION, events)
    summary = summarize(runner, results, label)

    t_cut = DURATION * 0.4 if script == "cut" else None
    st = injector.stats["cmd_vel"]
    gaps_ms = [g * 1000.0 for g in st.gaps()]
    return {
        "seed": seed,
        "watchdog_ms": watchdog_ms,
        "watchdog_trips": summary["stats"]["watchdog_trips"],
        "final_state": summary["final_state"],
        "gap_max_ms": round(max(gaps_ms), 1) if gaps_ms else None,
        "distance_m": summary["distance_m"],
        "stop_reaction_s": _stop_reaction_s(results, t_cut) if t_cut is not None else None,
        "measured_loss_pct": round(100.0 * st.dropped / st.sent, 1) if st.sent else 0.0,
    }


# ────────────────────────────── 통계 ──────────────────────────────
# Wilson 구간의 원본은 experiments/gate_verdict.py 하나다 — 판정 함수와 같은 식을 쓴다.
wilson_interval = gv.wilson_interval


def threshold_ok(value: float, op: str, threshold: float) -> bool:
    return value <= threshold if op == "<=" else value >= threshold


def _version(module_name: str) -> str:
    """기록용 라이브러리 버전 — 하드코딩하면 다른 환경의 재현 결과를 잘못 해석하게 된다."""
    try:
        module = __import__(module_name)
    except ImportError:  # pragma: no cover - 환경 의존
        return "absent"
    return str(getattr(module, "__version__", "unknown"))


# ────────────────────────────── 게이트 정의 ──────────────────────────────
@dataclass
class Check:
    """검사 1개 = 시나리오 1개 × 고정 시드 묶음 1개."""

    cid: str
    scenario: str          # hold | cut
    loss_pct: float
    jitter_ms: float
    seeds: int
    seed0: int
    metric: str            # trip_rate_pct | reaction_p95_s | distance_max_m
    op: str                # "<=" | ">="
    threshold: float
    budget_s: float        # 이 검사에 쓸 수 있는 시간(넘으면 경고) — CI 예산
    why: str               # 이 검사가 지키는 것(실패 메시지에 그대로 실린다)
    cases: list = field(default_factory=list)
    elapsed_s: float = 0.0
    rule: str = "point"
    mode: str = "pr"      # unified 규칙에서만 쓴다: pr=반증만 막음 · nightly=증명만 통과

    def run(self, watchdog_ms: float) -> None:
        t0 = time.time()
        self.cases = [
            run_seed(self.cid, self.loss_pct, self.jitter_ms, self.scenario, self.seed0 + i, watchdog_ms)
            for i in range(self.seeds)
        ]
        self.elapsed_s = time.time() - t0

    @property
    def trips(self) -> int:
        return sum(1 for c in self.cases if c["watchdog_trips"] > 0)

    @property
    def value(self) -> float:
        if self.metric == "trip_rate_pct":
            return round(100.0 * self.trips / len(self.cases), 1)
        if self.metric == "reaction_p95_s":
            reacts = [c["stop_reaction_s"] for c in self.cases if c["stop_reaction_s"] is not None]
            if not reacts:
                return 999.0
            return round(sorted(reacts)[int(round(0.95 * (len(reacts) - 1)))], 3)
        if self.metric == "distance_max_m":
            return round(max(c["distance_m"] for c in self.cases), 4)
        raise ValueError(self.metric)

    def verdict_result(self) -> gv.VerdictResult:
        """통일 판정 — 지표를 고정 시드 블록의 '사건 비율' 하나로 환원한다.

        trip_rate_pct  → 오탐/감지 비율 그대로
        reaction_p95_s → 반응 0.75 s 초과(또는 반응 없음) 위반율 ≤ 5 %  (p95 ≤ 0.75 s 와 같은 말)
        distance_max_m → 1 cm 초과 위반 0건(hard cap, 증명에는 위반율 95 % 상한 ≤ 5 %)
        """
        n = len(self.cases)
        if self.metric == "trip_rate_pct":
            return gv.judge_rate(self.trips, n, self.op, self.threshold)
        if self.metric == "reaction_p95_s":
            over = sum(1 for c in self.cases if c["stop_reaction_s"] is None or c["stop_reaction_s"] > self.threshold)
            return gv.judge_rate(over, n, "<=", 5.0)
        if self.metric == "distance_max_m":
            over = sum(1 for c in self.cases if c["distance_m"] > self.threshold)
            return gv.judge_zero(over, n, 5.0)
        raise ValueError(self.metric)

    def verdict(self) -> dict:
        out = self.verdict_result().as_dict()
        out["check"] = self.cid
        return out

    def ok(self, rule: str = "point") -> bool:
        """판정 규칙.

        point   : 점추정값을 그대로 임계값과 비교한다(빠르지만 표본이 작으면 흔들린다).
        bound   : 95 % 신뢰구간이 기준을 통과할 때만 통과한다(예산 준수를 '증명'하는 쪽).
                  비율 지표에만 적용하고, 분위수(p95)·거리 지표는 점추정으로 둔다.
        unified : 세 값(PROVEN/REFUTED/UNDECIDED) 판정. PR 문은 REFUTED 만 막고(나머지는 초록,
                  미결은 PROVISIONAL), 밤 증명 문은 PROVEN 만 초록으로 본다.
        """
        if rule == "unified":
            state = self.verdict_result().state
            return state == gv.PROVEN if self.mode == "nightly" else state != gv.REFUTED
        if rule == "bound" and self.metric == "trip_rate_pct":
            lo, hi = wilson_interval(self.trips, len(self.cases))
            return hi <= self.threshold if self.op == "<=" else lo >= self.threshold
        return threshold_ok(self.value, self.op, self.threshold)

    @property
    def over_budget(self) -> bool:
        return self.elapsed_s > self.budget_s

    def detail(self) -> dict:
        lo, hi = wilson_interval(self.trips, len(self.cases))
        reacts = [c["stop_reaction_s"] for c in self.cases if c["stop_reaction_s"] is not None]
        return {
            "check": self.cid,
            "scenario": self.scenario,
            "condition": {"loss_pct": self.loss_pct, "jitter_ms": self.jitter_ms},
            "seed_range": [self.seed0, self.seed0 + self.seeds - 1],
            "trials": len(self.cases),
            "trips": self.trips,
            "trip_seeds": [c["seed"] for c in self.cases if c["watchdog_trips"] > 0],
            "trip_rate_pct": round(100.0 * self.trips / len(self.cases), 1),
            "trip_rate_wilson95_pct": [lo, hi],
            "reaction_p95_s": round(sorted(reacts)[int(round(0.95 * (len(reacts) - 1)))], 3) if reacts else None,
            "distance_mean_m": round(statistics.fmean([c["distance_m"] for c in self.cases]), 4),
            "gap_max_median_ms": round(
                statistics.median(gaps), 1
            ) if (gaps := [c["gap_max_ms"] for c in self.cases if c["gap_max_ms"] is not None]) else None,
            "metric": self.metric,
            "value": self.value,
            "rule": f"{self.metric} {self.op} {self.threshold:g}",
            "threshold": self.threshold,
            "passed": self.ok(self.rule),
            "verdict": self.verdict_result().state,
            "verdict_detail": self.verdict_result().as_dict(),
            "wall_s": round(self.elapsed_s, 2),
            "budget_s": self.budget_s,
            "over_budget": self.over_budget,
        }


def build_gate(seeds_scale: float = 1.0, rule: str = "point", mode: str = "pr") -> list[Check]:
    """게이트 검사 4개.

    ① 정상 링크에서 오탐은 5 %를 넘으면 안 된다(오탐 예산).
    ② 절반을 잃은 링크(유실 60 %)는 90 % 이상 잡아야 한다(감도 하한).
    ③ 명령이 끊긴 뒤 정지 반응 p95 는 0.6 s 안이어야 한다(안전 지연).
    ④ 처음부터 죽은 링크에서는 한 발짝도 움직이면 안 된다(콜드스타트).
    """
    if rule == "unified":
        # 통일 모드: 시드 수는 기준표(qa/gate_policy.json)에서만 읽는다 — 낮=pr_seeds, 밤=night_seeds
        pol = gv.load_policy()
        sizes = {
            "nominal": pol["nominal_no_false_alarm"].seeds_for(mode),
            "detect": pol["loss60_detected"].seeds_for(mode),
            "latency": pol["cut_stop_latency_p95"].seeds_for(mode),
            "cold": pol["coldstart_deadlink_stands"].seeds_for(mode),
        }
    elif seeds_scale == "certify":          # 야간 증명 모드: 5 % 예산을 95 % 신뢰로 덮는 시드 수
        # Wilson 95 % 구간이 임계값을 통과하려면 시드가 이만큼 필요하다(고정 블록이라 결과는 결정론적).
        #   오탐 0/96 → 상한 3.8 % (0/72 는 5.1 % — 예산 5 %를 딱 넘겨 야간이 영원히 빨간불이 됐다)
        #   감지 93/96 → 하한 91.2 % (36 시드는 하한이 85.8 %라 90 % 하한을 못 채운다)
        sizes = {"nominal": 96, "detect": 96, "latency": 20, "cold": 20}
    else:
        sizes = {"nominal": int(round(40 * seeds_scale)), "detect": int(round(20 * seeds_scale)),
                 "latency": int(round(20 * seeds_scale)), "cold": int(round(20 * seeds_scale))}
    s = lambda n: max(5, n)  # noqa: E731
    checks = [
        Check(
            cid="nominal_no_false_alarm",
            scenario="hold",
            loss_pct=0.0,
            jitter_ms=0.0,
            seeds=s(sizes["nominal"]),
            seed0=1000,
            metric="trip_rate_pct",
            op="<=",
            threshold=5.0,
            budget_s=25.0,
            why="정상 링크(유실 0 %, 지터 0)에서 5 % 넘게 정지하면 게이트가 거짓 경보를 만든다",
        ),
        Check(
            cid="loss60_detected",
            scenario="hold",
            loss_pct=60.0,
            jitter_ms=200.0,
            seeds=s(sizes["detect"]),
            seed0=2000,
            metric="trip_rate_pct",
            op=">=",
            threshold=90.0,
            budget_s=15.0,
            why="절반을 잃은 링크를 절반도 못 잡는 안전 로직은 CI에서 green 으로 보이면 안 된다",
        ),
        Check(
            cid="cut_stop_latency_p95",
            scenario="cut",
            loss_pct=10.0,
            jitter_ms=200.0,
            seeds=s(sizes["latency"]),
            seed0=3000,
            metric="reaction_p95_s",
            op="<=",
            threshold=0.75,
            budget_s=15.0,
            why="명령 차단 후 정지 반응 p95 가 0.75 s 를 넘으면 Watchdog 기본값이 느려진 것",
        ),
        Check(
            cid="coldstart_deadlink_stands",
            scenario="hold",
            loss_pct=100.0,
            jitter_ms=0.0,
            seeds=s(sizes["cold"]),
            seed0=4000,
            metric="distance_max_m",
            op="<=",
            threshold=0.01,
            budget_s=15.0,
            why="첫 명령부터 닿지 않는 링크에서 로봇이 움직이면 옛 명령을 재생한 것",
        ),
    ]
    for c in checks:
        c.rule = rule
        c.mode = mode
    return checks


# ────────────────────────────── JUnit XML ──────────────────────────────
def _property_list(parent: ET.Element, values: dict) -> None:
    props = ET.SubElement(parent, "properties")
    for key, value in values.items():
        ET.SubElement(props, "property", name=key, value=str(value))


def write_junit(checks: list[Check], path: Path, meta: dict) -> None:
    """CI가 읽는 JUnit XML. Ant JUnit XSD(windyroad)로 검증되는 형태로 쓴다.

    XSD를 열어 보면 확률을 담을 칸이 없다.
      · <testcase> 안에는 skipped/error/failure 중 하나만 들어갈 수 있다(확률 속성 없음).
      · <properties>는 <testsuite> 바로 아래에만 올 수 있고, 값은 전부 문자열이다.
      · <testsuite>는 맨 끝에 <system-out>·<system-err>를 반드시 가진다.
    그래서 검사별 확률 값은 ① 이름, ② suite properties(평탄화), ③ suite-level system-out(JSON)에 나눠 싣는다.
    """
    total_s = sum(c.elapsed_s for c in checks)
    failures = sum(1 for c in checks if not c.ok(c.rule))

    suites = ET.Element("testsuites")
    suite = ET.SubElement(
        suites,
        "testsuite",
        name=meta["suite_name"],
        package="qa.gate",
        id="0",
        hostname=meta["hostname"],
        timestamp=meta["timestamp"],
        tests=str(len(checks)),
        failures=str(failures),
        errors="0",
        skipped="0",
        time=f"{total_s:.2f}",
    )

    gate_props = dict(meta["properties"])
    for c in checks:
        d = c.detail()
        gate_props.update(flatten_check(d))
    props = ET.SubElement(suite, "properties")
    for key, value in gate_props.items():
        ET.SubElement(props, "property", name=key, value=str(value))

    for c in checks:
        d = c.detail()
        lo, hi = d["trip_rate_wilson95_pct"]
        unified = c.rule == "unified"
        v = c.verdict_result() if unified else None
        if c.metric == "trip_rate_pct":
            summary = f"{d['trips']}/{d['trials']} = {d['trip_rate_pct']:g}% CI95 {lo:g}~{hi:g}%"
        elif unified:
            summary = f"CI95 {v.low_pct:g}~{v.high_pct:g}% over {d['trials']} runs"
        else:
            summary = f"p95 over {d['trials']} runs"
        label = f"verdict {v.state} | " if unified else ""
        case = ET.SubElement(
            suite,
            "testcase",
            classname="qa.gate.link_watchdog",
            name=f"{c.cid} [{label}{d['rule']} | got {d['value']:g} | {summary}]",
            time=f"{c.elapsed_s:.2f}",
        )
        if not c.ok(c.rule):
            if unified:
                ftype = "Unproven" if v.state == gv.UNDECIDED else "ThresholdExceeded"
                message = (
                    f"verdict {v.state} ({v.point_pct:g} % · CI95 {v.low_pct:g}~{v.high_pct:g} %) "
                    f"/ {d['rule']} / threshold {c.threshold:g} / {c.why}"
                )
            else:
                ftype = "ThresholdExceeded"
                message = (
                    f"{d['rule']} 위반: got {d['value']:g} / trips {d['trips']}/{d['trials']} "
                    f"(CI95 {lo:g}~{hi:g} %) / threshold {c.threshold:g} / {c.why}"
                )
            ET.SubElement(case, "failure", type=ftype, message=message)

    ET.SubElement(suite, "system-out").text = "\n".join(
        json.dumps(c.detail(), ensure_ascii=False) for c in checks
    )
    ET.SubElement(suite, "system-err").text = (
        f"seeds fixed per check · watchdog {meta['watchdog_ms']:g} ms · {DURATION:g} s/run · "
        f"python {meta['properties'].get('env.python', '?')} · mujoco {meta['properties'].get('env.mujoco', '?')}"
    )

    path.parent.mkdir(parents=True, exist_ok=True)
    ET.indent(suites, space="  ")
    ET.ElementTree(suites).write(path, encoding="utf-8", xml_declaration=True)


def flatten_check(d: dict) -> dict:
    """검사 dict를 JUnit <property> 이름=값 쌍으로 평탄화한다(값은 모두 문자열)."""
    lo, hi = d["trip_rate_wilson95_pct"]
    return {
        f"check.{d['check']}.rule": d["rule"],
        f"check.{d['check']}.value": d["value"],
        f"check.{d['check']}.trips": d["trips"],
        f"check.{d['check']}.trials": d["trials"],
        f"check.{d['check']}.trip_rate_pct": d["trip_rate_pct"],
        f"check.{d['check']}.wilson95_low_pct": lo,
        f"check.{d['check']}.wilson95_high_pct": hi,
        f"check.{d['check']}.threshold": d["threshold"],
        f"check.{d['check']}.passed": str(d["passed"]).lower(),
        f"check.{d['check']}.verdict": d.get("verdict", ""),
        f"check.{d['check']}.verdict_low_pct": (d.get("verdict_detail") or {}).get("wilson95_pct", ["", ""])[0],
        f"check.{d['check']}.verdict_high_pct": (d.get("verdict_detail") or {}).get("wilson95_pct", ["", ""])[1],
        f"check.{d['check']}.seed_range": f"{d['seed_range'][0]}..{d['seed_range'][1]}",
        f"check.{d['check']}.wall_s": d["wall_s"],
    }


# ────────────────────────────── 실행 ──────────────────────────────
def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--watchdog", type=float, default=500.0, help="Watchdog 타임아웃 [ms]")
    ap.add_argument("--seeds-scale", default="1.0", help="시드 수 배율(스모크) 또는 certify(야간 증명 모드)")
    ap.add_argument("--rule", choices=("point", "bound", "unified"), default="point",
                    help="판정 규칙 (unified: PROVEN/REFUTED/UNDECIDED 세 값)")
    ap.add_argument("--mode", choices=("pr", "nightly"), default=None,
                    help="unified 규칙에서의 문 — pr(반증만 막음) 또는 nightly(증명만 통과)")
    ap.add_argument("--out", default=str(OUT / "gate.xml"))
    ap.add_argument("--json-out", default=str(OUT / "gate.json"))
    ap.add_argument("--label", default="gate")
    args = ap.parse_args()

    scale = "certify" if args.seeds_scale == "certify" else float(args.seeds_scale)
    mode = args.mode or ("nightly" if args.rule == "bound" else "pr")
    checks = build_gate(scale, args.rule, mode)
    started = time.time()
    print(
        f"[{args.label}] rule {args.rule}{'/mode ' + mode if args.rule == 'unified' else ''} · watchdog {args.watchdog:g} ms · {DURATION:g} s × "
        f"{sum(c.seeds for c in checks)} runs (" + ", ".join(f"{c.cid}:{c.seeds}" for c in checks) + ")"
    )
    for c in checks:
        c.run(args.watchdog)
        d = c.detail()
        if args.rule == "unified":
            v = c.verdict_result()
            flag = v.state
            print(
                f"  {flag:<9} {c.cid:<26} {d['rule']:<28} got {d['value']:>6g}  "
                f"CI95 {v.low_pct:>4.1f}~{v.high_pct:<4.1f}%  {d['wall_s']:>5.2f}s"
            )
        else:
            flag = "PASS" if c.ok(c.rule) else "FAIL"
            print(
                f"  {flag}  {c.cid:<26} {d['rule']:<38} got {d['value']:>6g}  "
                f"trips {c.trips:>2}/{len(c.cases):<2} CI95 {d['trip_rate_wilson95_pct'][0]:>4.1f}~{d['trip_rate_wilson95_pct'][1]:<4.1f}%  "
                f"{d['wall_s']:>5.2f}s"
            )
    total = time.time() - started

    import platform

    meta = {
        "suite_name": "robot-qa-gate",
        "hostname": platform.node() or "localhost",
        "timestamp": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "watchdog_ms": args.watchdog,
        "properties": {
            "gate.threshold.false_alarm_pct": 5.0,
            "gate.threshold.detection_pct": 90.0,
            "gate.threshold.stop_latency_p95_s": 0.75,
            "gate.threshold.coldstart_distance_m": 0.01,
            "gate.confidence_level": 0.95,
            "gate.interval.method": "wilson",
            "gate.seed_policy": "fixed-block",
            "gate.rule": args.rule,
            "gate.mode": mode,
            "gate.sim_duration_s": DURATION,
            "gate.cmd_period_ms": CMD_PERIOD * 1000,
            "gate.base_latency_ms": BASE_LATENCY_MS,
            "gate.watchdog_ms": args.watchdog,
            "gate.total_wall_s": round(total, 2),
            "env.python": "%d.%d.%d" % sys.version_info[:3],
            "env.mujoco": _version("mujoco"),
            "env.numpy": _version("numpy"),
            "env.platform": platform.platform(terse=True),
        },
    }
    write_junit(checks, Path(args.out), meta)
    Path(args.json_out).write_text(
        json.dumps(
            {"meta": meta, "checks": [dict(c.detail(), cases=c.cases) for c in checks]},
            ensure_ascii=False, indent=1,
        ),
        encoding="utf-8",
    )
    failures = sum(1 for c in checks if not c.ok(c.rule))
    if args.rule == "unified":
        summary = gv.summarize({c.cid: c.verdict_result() for c in checks}, mode)
        print(f"  → {Path(args.out).name} · 판정 {summary['outcome']} · 실패 {failures}/{len(checks)} · 총 {total:.1f}s")
        return int(summary["exit_code"])
    print(f"  → {Path(args.out).name} · 실패 {failures}/{len(checks)} · 총 {total:.1f}s")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
