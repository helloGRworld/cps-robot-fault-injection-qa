"""CI 산출물을 GitHub Actions Job Summary 로 접는다 — 아티팩트를 내려받지 않고도 숫자를 본다.

`gate.py` 가 JUnit XML 에 확률 기준을 함께 실은 이유와 같다. CI 화면에서 "빨강"만 보이면
무엇이 얼마나 어긋났는지 알 수 없고, 아티팩트를 열어야 통과/실패의 근거를 볼 수 있다.
여기서는 세 가지 증적을 한 표로 만든다.

  · pytest    — `pytest-junit.xml` (단위·폐루프 테스트)
  · Robot     — `robot/output.xml` (스모크 + 5 시나리오)
  · Gate      — `gate*.xml` (장애 주입 게이트, 검사별 판정·신뢰구간·소요)

어떤 파일이 없어도 실패하지 않는다(야간 잡에는 pytest 가 없다). 요약은 부가 정보다 —
판정은 각 테스트·게이트의 종료코드가 한다.

    python experiments/ci_summary.py reports/ci >> "$GITHUB_STEP_SUMMARY"
"""

from __future__ import annotations

import sys
import xml.etree.ElementTree as ET
from pathlib import Path


def _junit_totals(path: Path) -> dict | None:
    root = ET.parse(path).getroot()
    suites = [root] if root.tag == "testsuite" else root.findall("testsuite")
    if not suites:
        return None
    return {
        "tests": sum(int(s.get("tests", 0)) for s in suites),
        "failures": sum(int(s.get("failures", 0)) for s in suites),
        "errors": sum(int(s.get("errors", 0)) for s in suites),
        "skipped": sum(int(s.get("skipped", 0)) for s in suites),
        "time": sum(float(s.get("time", 0.0)) for s in suites),
    }


def _robot_totals(path: Path) -> dict | None:
    root = ET.parse(path).getroot()
    total = root.find("./statistics/total/stat")
    if total is None:
        return None
    top = root.find("./suite/status")
    return {
        "tests": int(total.get("pass", 0)) + int(total.get("fail", 0)) + int(total.get("skip", 0)),
        "failures": int(total.get("fail", 0)),
        "skipped": int(total.get("skip", 0)),
        # 통계 노드에는 시간이 없다 — 최상위 스위트 status 의 elapsed 를 쓴다
        "time": float(top.get("elapsed", 0.0)) if top is not None else 0.0,
    }


def _verdict(totals: dict) -> str:
    if totals["failures"] or totals.get("errors"):
        return "FAIL"
    return "PASS"


def _line(label: str, totals: dict | None) -> str:
    if totals is None:
        return f"| {label} | — | — |"
    parts = [f"{totals['tests']} tests", f"{totals['failures']} failed"]
    if totals.get("errors"):
        parts.append(f"{totals['errors']} errors")
    if totals.get("skipped"):
        parts.append(f"{totals['skipped']} skipped")
    return f"| {label} | {'PASS' if _verdict(totals) == 'PASS' else 'FAIL'} ({', '.join(parts)}) | {totals['time']:.1f} s |"


def gate_section(path: Path) -> list[str]:
    root = ET.parse(path).getroot()
    suite = root if root.tag == "testsuite" else root.find("testsuite")
    if suite is None:
        return []
    props = {p.get("name"): p.get("value") for p in suite.findall("./properties/property")}
    rule = props.get("gate.rule", "?")
    unified = rule == "unified"
    rows = [
        "",
        f"**{path.name}** — rule `{rule}` · mode `{props.get('gate.mode', '?')}` · watchdog {props.get('gate.watchdog_ms', '?')} ms · "
        f"{props.get('gate.total_wall_s', '?')} s · seed 정책 {props.get('gate.seed_policy', '?')}",
        "",
        ("| check | verdict | 통과 | rule | 값 | CI95 |" if unified else "| check | 판정 | rule | 값 | CI95 |"),
        ("|---|---|---|---|---|---|" if unified else "|---|---|---|---|---|"),
    ]
    for case in suite.findall("testcase"):
        cid = (case.get("name") or "").split(" ")[0]
        passed = case.find("failure") is None
        rule = props.get(f"check.{cid}.rule", "?")
        # 신뢰구간은 확률 지표에만 의미가 있다(반응 p95·이동 거리에는 붙이지 않는다)
        if unified:
            lo, hi = props.get(f"check.{cid}.verdict_low_pct", ""), props.get(f"check.{cid}.verdict_high_pct", "")
            interval = "{}~{} %".format(lo, hi) if lo else "—"
        else:
            interval = (
                "{}~{} %".format(
                    props.get(f"check.{cid}.wilson95_low_pct", "?"),
                    props.get(f"check.{cid}.wilson95_high_pct", "?"),
                )
                if "trip_rate" in rule
                else "—"
            )
        if unified:
            rows.append(
                "| `{}` | **{}** | {} | `{}` | {} | {} |".format(
                    cid,
                    props.get(f"check.{cid}.verdict", "?"),
                    "PASS" if passed else "**FAIL**",
                    rule,
                    props.get(f"check.{cid}.value", "?"),
                    interval,
                )
            )
        else:
            rows.append(
                "| `{}` | {} | `{}` | {} | {} |".format(
                    cid,
                    "PASS" if passed else "**FAIL**",
                    rule,
                    props.get(f"check.{cid}.value", "?"),
                    interval,
                )
            )
    rows += [
        "",
        "기준: 오탐 ≤ {} %, 감지 ≥ {} %, 정지 반응 p95 ≤ {} s, 콜드스타트 이동 ≤ {} m (신뢰 {})".format(
            props.get("gate.threshold.false_alarm_pct", "?"),
            props.get("gate.threshold.detection_pct", "?"),
            props.get("gate.threshold.stop_latency_p95_s", "?"),
            props.get("gate.threshold.coldstart_distance_m", "?"),
            props.get("gate.confidence_level", "?"),
        ),
    ]
    return rows


def main(argv: list[str]) -> int:
    directory = Path(argv[1] if len(argv) > 1 else "reports/ci")
    out: list[str] = ["### 로봇 QA 검증 요약", "", "| 증적 | 결과 | 소요 |", "|---|---|---|"]
    out.append(_line("pytest (단위·폐루프)", _junit_totals(directory / "pytest-junit.xml") if (directory / "pytest-junit.xml").exists() else None))
    out.append(_line("Robot Framework (스모크+시나리오)", _robot_totals(directory / "robot" / "output.xml") if (directory / "robot" / "output.xml").exists() else None))

    gates = sorted(directory.glob("gate*.xml"))
    for gate in gates:
        totals = _junit_totals(gate)
        out.append(_line(f"게이트 `{gate.name}`", totals))
    if not gates:
        out.append(_line("장애 주입 게이트", None))

    for gate in gates:
        out += gate_section(gate)

    print("\n".join(out))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
