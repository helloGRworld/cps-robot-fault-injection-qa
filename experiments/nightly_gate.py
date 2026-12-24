"""컨테이너 E2E를 야간 회귀 게이트로 승격한다 — 증적·문턱·다회 판정.

13편에서 고리를 닫았다(`docker compose ... run --rm e2e`). 그건 "고리가 닫히는가"를 **한 번**
보는 스모크다. 이걸 야간 문에 세우면 세 가지가 새로 필요하다.

  ① 실패의 증적   컨테이너 로그·토픽 덤프·프로브 JSON·타임라인을 실행마다 남긴다
  ② 문턱의 근거   실시간 흔들림을 잰 값에서 여유를 계산한다(`experiments/jitter_probe.py`)
  ③ 다회 판정     한 번 빨간 것과 매번 빨간 것을 가른다 — 오탐과 회귀는 처방이 다르다

이 스크립트가 실제로 하는 일

    · 같은 대상을 N회 실행하고, 실행마다 `experiments/e2e_artifacts.py` 로 증적을 묶는다
    · 검사 이름별 실패 횟수를 세어 PASS / FLAKY / REGRESSION 으로 가른다
    · 실행 시간은 '웜 기준선 + 측정된 콜드스타트 + 흔들림 p99×3' 으로 문턱을 만든다
    · `--mutants` 면 저장소 사본에 결함을 심고, 그 결함을 게이트가 잡는지 재본다

실행

    python3 experiments/nightly_gate.py --source contract --repeats 5
    python3 experiments/nightly_gate.py --source docker  --repeats 5        # 컨테이너(CI 야간)
    python3 experiments/nightly_gate.py --source contract --repeats 3 --mutants

`--source contract` 는 이 저장소가 rclpy 없이도 도는 경로(tests/e2e 스텁 계약)를 1회 실행으로
친다. 컨테이너 데몬이 없는 환경에서 게이트 **절차**를 실제로 돌려보기 위한 대체 경로이고,
판정되는 검사 이름은 컨테이너 프로브의 다섯 판정과 다르다. 어느 쪽을 돌렸는지는 결과 JSON 의
`source` 에 남는다.

종료 코드: 0 PASS · 1 REGRESSION · 2 FLAKY(격리 대상) · 3 실행 자체 실패
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import statistics
import subprocess
import sys
import time
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Sequence

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from experiments.e2e_artifacts import Bundle, Policy, summarize_bundles
from experiments.jitter_probe import percentile

ROOT = Path(__file__).resolve().parents[1]

OUT = ROOT / "reports" / "nightly"
Z95 = 1.96


# ────────────────────────────── 실행 1회 ──────────────────────────────
@dataclass
class RunOutcome:
    index: int
    passed: bool
    checks: dict[str, bool]
    wall_s: float
    artifact_dir: Path
    note: str = ""
    error: str = ""

    @property
    def failing(self) -> list[str]:
        return sorted(name for name, ok in self.checks.items() if not ok)

    def as_dict(self) -> dict[str, Any]:
        return {
            "run": self.index,
            "passed": self.passed,
            "wall_s": round(self.wall_s, 3),
            "checks": len(self.checks),
            "failing": self.failing,
            "artifacts": str(self.artifact_dir),
            "note": self.note,
            "error": self.error,
        }


def parse_junit(path: Path) -> dict[str, bool]:
    """pytest JUnit XML → {검사 이름: 통과}. 이름은 classname.name 으로 유일하게 만든다."""
    if not path.is_file():
        return {}
    try:
        root = ET.parse(path).getroot()
    except ET.ParseError:
        return {}
    checks: dict[str, bool] = {}
    for case in root.iter("testcase"):
        name = case.get("name") or "?"
        classname = case.get("classname") or ""
        failed = any(child.tag in ("failure", "error") for child in case)
        key = f"{classname}::{name}" if classname else name
        checks[key] = checks.get(key, True) and not failed
    return checks


# ────────────────────────────── 실행 경로 ──────────────────────────────
class ContractSource:
    """스텁 계약 E2E(1회 = `pytest tests/e2e`)를 게이트의 판정 대상으로 쓴다."""

    name = "contract"

    def __init__(self, repo: Path = ROOT, timeout_s: float = 600.0) -> None:
        self.repo = repo
        self.timeout_s = timeout_s

    def run(self, index: int, bundle: Bundle) -> RunOutcome:
        junit = bundle.path / "pytest-junit.xml"
        cmd = [sys.executable, "-m", "pytest", "-q", "tests/e2e", f"--junitxml={junit}"]
        t0 = time.perf_counter()
        try:
            proc = subprocess.run(
                cmd, cwd=self.repo, capture_output=True, text=True, timeout=self.timeout_s
            )
            wall = time.perf_counter() - t0
            stdout, stderr, code = proc.stdout, proc.stderr, proc.returncode
            error = ""
        except subprocess.TimeoutExpired as exc:
            wall = time.perf_counter() - t0
            stdout, stderr = (exc.stdout or ""), (exc.stderr or "")
            if isinstance(stdout, bytes):
                stdout = stdout.decode("utf-8", "replace")
            if isinstance(stderr, bytes):
                stderr = stderr.decode("utf-8", "replace")
            code, error = 124, f"timeout {self.timeout_s:g}s"
        bundle.add_text("stdout.log", stdout)
        bundle.add_text("stderr.log", stderr)
        bundle.register("pytest-junit.xml")
        checks = parse_junit(junit)
        if not checks:  # 수집 단계에서 죽으면 junit 이 없다 — 그 사실 자체를 판정으로 남긴다
            checks = {"pytest_collected_and_passed": False}
            error = error or f"pytest exit {code} without junit"
        return RunOutcome(
            index=index,
            passed=bool(checks) and all(checks.values()) and code == 0,
            checks=checks,
            wall_s=wall,
            artifact_dir=bundle.path,
            note=f"exit {code}",
            error=error,
        )


class DockerSource:
    """컨테이너 프로브 1회 — 증적은 컨테이너 안에서 같은 디렉터리에 떨어진다(볼륨 마운트)."""

    name = "docker"

    def __init__(self, repo: Path = ROOT, timeout_s: float = 900.0) -> None:
        self.repo = repo
        self.timeout_s = timeout_s

    def command_for(self, artifacts_rel: str) -> list[str]:
        """컨테이너 안에서 프로브를 돌리는 명령. 증적 경로는 저장소 상대경로여야 호스트로 돌아온다."""
        return [
            "docker", "compose", "-f", "docker/docker-compose.yml", "--profile", "e2e",
            "run", "--rm", "e2e",
            "bash", "docker/e2e/run_e2e.sh", "--ros2-only", "--artifacts-dir", artifacts_rel,
        ]

    def run(self, index: int, bundle: Bundle) -> RunOutcome:
        rel = os.path.relpath(bundle.path, self.repo)
        cmd = self.command_for(rel)
        t0 = time.perf_counter()
        try:
            proc = subprocess.run(
                cmd, cwd=self.repo, capture_output=True, text=True, timeout=self.timeout_s
            )
            wall = time.perf_counter() - t0
            stdout, stderr, code = proc.stdout, proc.stderr, proc.returncode
            error = ""
        except FileNotFoundError:
            return RunOutcome(
                index=index,
                passed=False,
                checks={"docker_available": False},
                wall_s=time.perf_counter() - t0,
                artifact_dir=bundle.path,
                error="docker 실행 파일이 없다",
            )
        except subprocess.TimeoutExpired as exc:
            wall = time.perf_counter() - t0
            stdout = exc.stdout or ""
            stderr = exc.stderr or ""
            if isinstance(stdout, bytes):
                stdout = stdout.decode("utf-8", "replace")
            if isinstance(stderr, bytes):
                stderr = stderr.decode("utf-8", "replace")
            code, error = 124, f"timeout {self.timeout_s:g}s"

        bundle.add_text("container.stdout.log", stdout)
        bundle.add_text("container.stderr.log", stderr)
        for name in ("probe.json", "timeline.jsonl", "topics.json", "env.json"):
            bundle.register(name)

        probe_path = bundle.path / "probe.json"
        raw: dict[str, Any] = {}
        if probe_path.is_file():
            try:
                raw = json.loads(probe_path.read_text(encoding="utf-8"))
            except json.JSONDecodeError as exc:
                error = error or f"probe.json 파싱 실패: {exc}"
        checks = {k: v for k, v in (raw.get("checks") or {}).items() if isinstance(v, bool)}
        if not checks:
            checks = {"probe_reported_checks": False}
            error = error or raw.get("error") or f"probe ok={raw.get('ok')} exit {code}"
        return RunOutcome(
            index=index,
            passed=bool(raw.get("ok")) and code == 0,
            checks=checks,
            wall_s=wall,
            artifact_dir=bundle.path,
            note=" · ".join(str(n) for n in raw.get("notes", [])) or f"exit {code}",
            error=error,
        )


def make_source(kind: str, repo: Path) -> ContractSource | DockerSource:
    return DockerSource(repo) if kind == "docker" else ContractSource(repo)


# ────────────────────────────── 다회 판정 ──────────────────────────────
@dataclass
class Verdict:
    outcome: str                     # PASS | FLAKY | REGRESSION
    runs: int
    passes: int
    deterministic_failures: list[str] = field(default_factory=list)
    flaky_checks: dict[str, int] = field(default_factory=dict)
    reason: str = ""

    @property
    def exit_code(self) -> int:
        return {"PASS": 0, "REGRESSION": 1, "FLAKY": 2}[self.outcome]

    def as_dict(self) -> dict[str, Any]:
        return {
            "outcome": self.outcome,
            "runs": self.runs,
            "passes": self.passes,
            "deterministic_failures": self.deterministic_failures,
            "flaky_checks": self.flaky_checks,
            "reason": self.reason,
        }


def adjudicate(outcomes: Sequence[RunOutcome], *, strict: bool = False) -> Verdict:
    """실패를 두 종류로 가른다.

    결정적(deterministic)  같은 검사가 **모든 실행**에서 실패 → 회귀. 고칠 것은 코드다.
    간헐적(flaky)          일부 실행에서만 실패 → 오탐 후보. 고칠 것은 문턱이나 환경이다.
    한 번뿐인 실행은 이 구분이 불가능하다 — 그래서 실패로 두고 `runs=1` 을 함께 남긴다.
    """
    runs = len(outcomes)
    passes = sum(1 for o in outcomes if o.passed)
    fail_count: dict[str, int] = {}
    for o in outcomes:
        for name in o.failing:
            fail_count[name] = fail_count.get(name, 0) + 1

    deterministic = sorted(name for name, n in fail_count.items() if n == runs)
    flaky = {name: n for name, n in sorted(fail_count.items()) if 0 < n < runs}

    if not fail_count:
        return Verdict("PASS", runs, passes, reason=f"{passes}/{runs} 실행 전부 통과")
    if deterministic or runs == 1:
        return Verdict(
            "REGRESSION",
            runs,
            passes,
            deterministic_failures=deterministic or sorted(fail_count),
            flaky_checks=flaky,
            reason=(f"{len(deterministic)}개 검사가 {runs}회 전부 실패" if runs > 1 else "1회뿐이라 간헐과 회귀를 가를 수 없다"),
        )
    if strict:
        return Verdict(
            "REGRESSION",
            runs,
            passes,
            deterministic_failures=[],
            flaky_checks=flaky,
            reason="--strict: 간헐 실패도 빨간불로 본다",
        )
    return Verdict(
        "FLAKY",
        runs,
        passes,
        flaky_checks=flaky,
        reason=f"{len(flaky)}개 검사가 일부 실행에서만 실패({passes}/{runs} 통과) — 격리 후 문턱·환경을 다시 본다",
    )


def wilson_upper(failures: int, trials: int, z: float = Z95) -> float:
    """실패율의 Wilson 95 % 상한(%). 0/5 를 '0 %'로 읽지 않기 위해 쓴다."""
    if trials == 0:
        return 100.0
    p = failures / trials
    denom = 1.0 + z * z / trials
    centre = (p + z * z / (2 * trials)) / denom
    half = z * ((p * (1 - p) / trials + z * z / (4 * trials * trials)) ** 0.5) / denom
    return round(100.0 * min(1.0, centre + half), 1)


def runs_needed_for(upper_target_pct: float = 5.0, z: float = Z95) -> int:
    """0회 실패로 '실패율 < 5 %'를 95 % 신뢰로 말하려면 몇 회가 필요한가."""
    n = 1
    while wilson_upper(0, n, z) > upper_target_pct and n < 10_000:
        n += 1
    return n


# ────────────────────────────── 시간 문턱 ──────────────────────────────
def timing_budget(
    wall_times: Sequence[float], jitter_p99_ms: float, *, headroom_ms: float = 0.0, k_jitter: float = 3.0
) -> dict[str, Any]:
    """실행 시간 문턱 = 웜 기준선 + 측정된 콜드스타트 + 흔들림 꼬리 + 손으로 정한 여유.

    손으로 정한 숫자 하나(`--time-budget 8`)를 쓰면, 그 숫자가 어디서 왔는지 아무도 모른다.
    여기서는 ① 첫 실행에서 뺀 웜 중앙값, ② 첫 실행과 웜 중앙값의 차이(콜드스타트 실측),
    ③ 스케줄링 흔들림 p99 × k 를 더해 문턱을 만든다. 첫 실행을 빼는 이유는, 그것이
    이미지 빌드·DDS 발견·MuJoCo 로딩이 한꺼번에 끼는 값이기 때문이다.
    """
    if not wall_times:
        return {"threshold_s": None, "samples": 0}
    ordered = list(wall_times)
    cold = ordered[0]
    warm = ordered[1:] or ordered
    warm_median = statistics.median(warm)
    cold_penalty = max(0.0, cold - warm_median)
    jitter_s = k_jitter * jitter_p99_ms / 1000.0
    threshold = warm_median + cold_penalty + jitter_s + headroom_ms / 1000.0
    # 손으로 정했다면 흔히 이렇게 정한다: 웜 실행을 보고 0.5 s 단위로 올린다.
    rounded = max(0.5, round(warm_median * 2 + 0.999) / 2)
    over_rounded = sum(1 for w in ordered if w > rounded)
    over_cold = sum(1 for w in ordered if w > cold)
    return {
        "samples": len(ordered),
        "cold_s": round(cold, 3),
        "warm_median_s": round(warm_median, 3),
        "warm_p95_s": round(percentile(warm, 0.95), 3),
        "warm_max_s": round(max(warm), 3),
        "cold_penalty_s": round(cold_penalty, 3),
        "jitter_p99_ms": jitter_p99_ms,
        "jitter_margin_s": round(jitter_s, 3),
        "headroom_ms": headroom_ms,
        "threshold_s": round(threshold, 3),
        "threshold_pass": max(ordered) <= threshold,
        "rounded_budget_s": rounded,
        "over_rounded_budget": over_rounded,
        "cold_budget_s": round(cold, 3),
        "over_cold_budget": over_cold,
        "max_s": round(max(ordered), 3),
        "spread_ratio": round(max(ordered) / min(ordered), 2) if min(ordered) > 0 else None,
    }


def load_jitter_p99(path: Path, rate_key: str = "10hz") -> float:
    """`jitter_probe.py` 결과에서 게이트가 쓸 p99(ms)를 읽는다. 없으면 0 으로 두고 표시한다."""
    if not path.is_file():
        return 0.0
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return 0.0
    worst = payload.get("worst_p99_ms_by_rate") or {}
    return float(worst.get(rate_key, 0.0))


# ────────────────────────────── 뮤턴트 캠페인 ──────────────────────────────
@dataclass(frozen=True)
class Mutant:
    """저장소 사본에 심는 결함 1개. 계약 E2E가 이걸 잡는가가 게이트의 검출력이다."""

    mid: str
    path: str
    old: str
    new: str
    why: str


MUTANTS: tuple[Mutant, ...] = (
    Mutant(
        mid="bridge-odom-topic",
        path="sim/ros2_bridge.py",
        old='self.pub_odom = self.create_publisher(OdometryMsg, "/odom", 10)',
        new='self.pub_odom = self.create_publisher(OdometryMsg, "/odom_raw", 10)',
        why="한 글자 다른 토픽 이름 — 2편에서 실제로 났던 결함",
    ),
    Mutant(
        mid="proxy-cmd-out",
        path="fault_injector/proxy_node.py",
        old='cmd_vel_out: str = "/cmd_vel",',
        new='cmd_vel_out: str = "/cmd_vel_faulty",',
        why="프록시 출력 배선이 틀리면 명령이 로봇에 닿지 않는다",
    ),
    Mutant(
        mid="estop-qos-volatile",
        path="sim/ros2_bridge.py",
        old="depth=1, history=HistoryPolicy.KEEP_LAST, durability=DurabilityPolicy.TRANSIENT_LOCAL",
        new="depth=1, history=HistoryPolicy.KEEP_LAST, durability=DurabilityPolicy.VOLATILE",
        why="늦게 붙은 모니터가 마지막 E-Stop 상태를 놓친다",
    ),
    Mutant(
        mid="scan-frame-id",
        path="sim/ros2_bridge.py",
        old='    frame_id: str = "lidar_link"',
        new='    frame_id: str = "laser"',
        why="TF 프레임 이름이 틀리면 스캔이 지도에 안 붙는다",
    ),
    Mutant(
        mid="watchdog-default-750",
        path="sim/ros2_bridge.py",
        old="watchdog_timeout_s: float = 0.5",
        new="watchdog_timeout_s: float = 0.75",
        why="기본 정지 시간을 늘려도 잡히는가 — 아무도 기본값을 검사하지 않으면 살아남는다",
    ),
)


def copy_repo(dst: Path) -> None:
    shutil.copytree(
        ROOT,
        dst,
        ignore=shutil.ignore_patterns(".git", "reports", ".pytest_cache", "__pycache__", "*.pyc", "work"),
        dirs_exist_ok=True,
    )


def apply_mutant(tree: Path, mutant: Mutant) -> None:
    target = tree / mutant.path
    text = target.read_text(encoding="utf-8")
    if mutant.old not in text:
        raise AssertionError(f"뮤턴트 앵커를 찾지 못했다: {mutant.mid} ({mutant.path})")
    target.write_text(text.replace(mutant.old, mutant.new, 1), encoding="utf-8")


def mutant_campaign(repeats: int, out_dir: Path, timeout_s: float = 300.0) -> list[dict[str, Any]]:
    """결함 1개당 repeats 회 실행해 '잡혔는가 · 매번 잡혔는가'를 남긴다."""
    results = []
    for mutant in MUTANTS:
        tree = out_dir / "trees" / mutant.mid
        if tree.exists():
            shutil.rmtree(tree)
        copy_repo(tree)
        apply_mutant(tree, mutant)
        outcomes = []
        for i in range(repeats):
            bundle = Bundle(out_dir / "runs" / mutant.mid / f"run{i + 1}", mutant.mid, Policy())
            outcome = ContractSource(tree, timeout_s).run(i, bundle)
            bundle.finalize(outcome.passed)
            outcomes.append(outcome)
        verdict = adjudicate(outcomes)
        results.append(
            {
                "mutant": mutant.mid,
                "why": mutant.why,
                "runs": repeats,
                "caught": repeats - verdict.passes,
                "detected_rate_pct": round(100.0 * (repeats - verdict.passes) / repeats, 1),
                "deterministic": bool(verdict.deterministic_failures),
                "failing_checks": sorted({c for o in outcomes for c in o.failing}),
                "flaky_checks": verdict.flaky_checks,
                "wall_median_s": round(statistics.median([o.wall_s for o in outcomes]), 2),
            }
        )
        mark = "CAUGHT" if verdict.passes == 0 else ("SURVIVED" if verdict.passes == repeats else "FLAKY")
        print(
            f"  {mark:<8} {mutant.mid:<22} {repeats - verdict.passes}/{repeats} 실행 실패 · "
            f"{len(results[-1]['failing_checks'])}개 검사"
        )
    return results


# ────────────────────────────── JUnit & 보고 ──────────────────────────────
def write_junit(
    verdict: Verdict, outcomes: Sequence[RunOutcome], timing: dict[str, Any], meta: dict[str, Any], path: Path
) -> None:
    total = sum(o.wall_s for o in outcomes)
    failures = 0 if verdict.outcome == "PASS" else 1
    suites = ET.Element("testsuites")
    suite = ET.SubElement(
        suites,
        "testsuite",
        name="nightly-e2e-gate",
        package="qa.nightly",
        id="0",
        hostname=os.uname().nodename if hasattr(os, "uname") else "localhost",
        timestamp=time.strftime("%Y-%m-%dT%H:%M:%S"),
        tests=str(len(outcomes) + 1),
        failures=str(failures),
        errors="0",
        skipped="0",
        time=f"{total:.2f}",
    )
    props = ET.SubElement(suite, "properties")
    flat = {
        "gate.source": meta["source"],
        "gate.rule": "deterministic-fail=regression · partial-fail=flaky",
        "gate.runs": verdict.runs,
        "gate.passes": verdict.passes,
        "gate.outcome": verdict.outcome,
        "gate.fail_rate_wilson95_upper_pct": wilson_upper(verdict.runs - verdict.passes, verdict.runs),
        "gate.runs_for_5pct_upper": runs_needed_for(5.0),
        "gate.time_threshold_s": timing.get("threshold_s"),
        "gate.time_warm_median_s": timing.get("warm_median_s"),
        "gate.time_cold_penalty_s": timing.get("cold_penalty_s"),
        "gate.jitter_p99_ms": timing.get("jitter_p99_ms"),
        "gate.artifact_kept_bytes": meta.get("artifacts", {}).get("kept_bytes"),
    }
    for key, value in flat.items():
        ET.SubElement(props, "property", name=key, value=str(value))

    for outcome in outcomes:
        case = ET.SubElement(
            suite,
            "testcase",
            classname="qa.nightly.e2e",
            name=f"run{outcome.index} [{'pass' if outcome.passed else 'fail'} | {outcome.wall_s:.2f}s | {len(outcome.checks)} checks]",
            time=f"{outcome.wall_s:.2f}",
        )
        if not outcome.passed:
            ET.SubElement(
                case,
                "failure",
                type="CheckFailed",
                message="실패 검사: " + ", ".join(outcome.failing[:6]) + (f" · {outcome.error}" if outcome.error else ""),
            )

    verdict_case = ET.SubElement(
        suite, "testcase", classname="qa.nightly.gate", name=f"verdict [{verdict.outcome}]", time="0.00"
    )
    if verdict.outcome != "PASS":
        ET.SubElement(verdict_case, "failure", type=verdict.outcome, message=verdict.reason)

    ET.SubElement(suite, "system-out").text = "\n".join(
        json.dumps(o.as_dict(), ensure_ascii=False) for o in outcomes
    )
    ET.SubElement(suite, "system-err").text = json.dumps(timing, ensure_ascii=False)
    path.parent.mkdir(parents=True, exist_ok=True)
    ET.indent(suites, space="  ")
    ET.ElementTree(suites).write(path, encoding="utf-8", xml_declaration=True)


def print_summary(verdict: Verdict, outcomes: Sequence[RunOutcome], timing: dict[str, Any], artifacts: dict[str, Any]) -> None:
    print(
        f"  판정 {verdict.outcome} — {verdict.passes}/{verdict.runs} 실행 통과 · "
        f"실패율 95% 상한 {wilson_upper(verdict.runs - verdict.passes, verdict.runs):g} %"
    )
    if verdict.deterministic_failures:
        print(f"    결정적 실패: {', '.join(verdict.deterministic_failures[:5])}")
    for name, count in list(verdict.flaky_checks.items())[:5]:
        print(f"    간헐 실패 {count}/{verdict.runs}: {name}")
    print(f"    이유: {verdict.reason}")
    if timing.get("threshold_s") is not None:
        print(
            f"  시간 문턱 {timing['threshold_s']:g} s = 웜 {timing['warm_median_s']:g} + 콜드 {timing['cold_penalty_s']:g} "
            f"+ 흔들림 {timing['jitter_margin_s']:g} · 실측 최대 {timing['max_s']:g} s → "
            f"{'통과' if timing['threshold_pass'] else '초과'} · 웜 값을 0.5 s 로 올린 예산 "
            f"{timing['rounded_budget_s']:g} s 로 잡으면 {timing['over_rounded_budget']}회 빨간불"
        )
    print(
        f"  증적 {artifacts['kept_bytes']:,} bytes 보관 / 전체로 두면 {artifacts['full_bytes_if_kept']:,} bytes "
        f"({artifacts['shrink_pct']:g} % 절감)"
    )
    print(f"  '실패율 < 5 %'를 95 % 신뢰로 말하려면 실패 0회 기준 {runs_needed_for(5.0)}회 필요(이번 {verdict.runs}회)")


# ────────────────────────────── main ──────────────────────────────
def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="컨테이너 E2E 야간 회귀 게이트")
    ap.add_argument("--source", choices=("contract", "docker"), default="contract")
    ap.add_argument("--repeats", type=int, default=5)
    ap.add_argument("--strict", action="store_true", help="간헐 실패도 빨간불로")
    ap.add_argument("--mutants", action="store_true", help="뮤턴트 캠페인도 돌린다")
    ap.add_argument("--mutant-repeats", type=int, default=3)
    ap.add_argument("--jitter", default=str(ROOT / "reports" / "jitter" / "jitter.json"))
    ap.add_argument("--time-headroom-ms", type=float, default=500.0, help="문턱에 더할 손수 여유")
    ap.add_argument("--label", default="nightly")
    ap.add_argument("--out", default=str(OUT / "nightly.xml"))
    ap.add_argument("--json-out", default=str(OUT / "nightly.json"))
    args = ap.parse_args(argv)

    run_id = time.strftime("%Y%m%dT%H%M%S")
    root = Path(args.out).parent / f"{args.label}-{run_id}"
    jitter_p99 = load_jitter_p99(Path(args.jitter))
    print(
        f"[{args.label}] source {args.source} · {args.repeats}회 · 흔들림 p99 {jitter_p99:g} ms"
        f"({'측정값' if jitter_p99 else 'jitter.json 없음 — 0 으로 둔다'})"
    )

    source = make_source(args.source, ROOT)
    outcomes: list[RunOutcome] = []
    manifests: list[dict[str, Any]] = []
    started = time.time()
    for i in range(args.repeats):
        bundle = Bundle(root / f"run{i + 1}", f"{run_id}-run{i + 1}", Policy())
        outcome = source.run(i, bundle)
        bundle.add_json("result.json", outcome.as_dict())  # 통과해도 남기는 최소 요약
        manifests.append(bundle.finalize(outcome.passed))
        outcomes.append(outcome)
        print(
            f"  run{i + 1} {'pass' if outcome.passed else 'FAIL'} {outcome.wall_s:6.2f} s · "
            f"검사 {len(outcome.checks)}개 · 실패 {len(outcome.failing)}개"
            + (f" · {outcome.note}" if outcome.note else "")
        )

    verdict = adjudicate(outcomes, strict=args.strict)
    timing = timing_budget(
        [o.wall_s for o in outcomes], jitter_p99, headroom_ms=args.time_headroom_ms
    )
    artifacts = summarize_bundles(manifests)

    mutant_results: list[dict[str, Any]] = []
    if args.mutants:
        print(f"  뮤턴트 캠페인 — {len(MUTANTS)}개 × {args.mutant_repeats}회")
        mutant_results = mutant_campaign(args.mutant_repeats, root)

    payload = {
        "meta": {
            "label": args.label,
            "source": args.source,
            "measured_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
            "repeats": args.repeats,
            "wall_s": round(time.time() - started, 2),
            "jitter_p99_ms": jitter_p99,
            "jitter_source": args.jitter,
            "strict": args.strict,
            "python": sys.version.split()[0],
        },
        "verdict": verdict.as_dict(),
        "timing": timing,
        "artifacts": artifacts,
        "runs": [o.as_dict() for o in outcomes],
        "mutants": mutant_results,
    }
    json_out = Path(args.json_out)
    json_out.parent.mkdir(parents=True, exist_ok=True)
    json_out.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
    write_junit(verdict, outcomes, timing, payload["meta"] | {"artifacts": artifacts}, Path(args.out))

    print_summary(verdict, outcomes, timing, artifacts)
    if mutant_results:
        caught = sum(1 for m in mutant_results if m["caught"] == m["runs"])
        print(f"  뮤턴트 {caught}/{len(mutant_results)}개를 매번 잡았다")
    print(f"  → {args.out} · {json_out} · 증적 {root}")
    if verdict.exit_code != 0:
        return verdict.exit_code
    return 0 if timing.get("threshold_pass", True) else 1


if __name__ == "__main__":
    raise SystemExit(main())
