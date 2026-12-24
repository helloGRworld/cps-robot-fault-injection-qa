"""Mutation testing — 안전 코어의 한 줄을 실제로 망가뜨려 스위트가 잡는지 센다.

커버리지가 100 % 여도 '틀린 코드'를 잡는다는 보장은 없다. 커버리지는 "그 줄이 실행됐다"만
말하고, "그 줄이 옳은가"는 말하지 않는다. 그래서 `sim/ros2_bridge.py`(안전 코어)에 한 줄짜리
버그를 **실제로 심은 사본**을 만들어 스위트에 던진다.

방식은 소스 치환이다 — 저장소를 임시 디렉터리에 복사하고, `sim/ros2_bridge.py` 의 지정한
문자열 하나를 바꾼 뒤 `pytest`를 그 사본에서 돌린다. 뮤턴트가 살아남으면(suite 가 전부 통과)
그 한 줄을 아무 검사도 지켜보지 않는다는 뜻이다.

    python3 experiments/mutants.py --list        # 뮤턴트 8개와 근거만 출력
    python3 experiments/mutants.py               # 전체 실행(약 30초) → killed/survived 표
    python3 experiments/mutants.py --only M02    # 하나만
    python3 experiments/mutants.py --json reports/mutation/matrix.json

`pytest` 의 JUnit XML 을 읽어 **어느 테스트가 죽였는지**까지 남긴다 — 살아남은 뮤턴트와
죽인 테스트가 함께 있어야 "이 한 줄을 지키는 테스트가 무엇인가"에 답할 수 있다.
"""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
import tempfile
import time
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TARGET = Path("sim") / "ros2_bridge.py"
OUT = ROOT / "reports" / "mutation"
# 행동 스위트만 돈다 — `test_experiments.py` 같은 메타 테스트는 '뮤턴트가 심어졌다'는 사실
# 자체를 실패로 읽으므로, 끼워 두면 모든 뮤턴트가 엉뚱한 이유로 죽는다.
BEHAVIOUR_TESTS = [
    "tests/unit/test_watchdog.py",      # Watchdog 코어의 시간 판정은 이 파일이 지킨다
    "tests/unit/test_ros2_bridge.py",
    "tests/unit/test_fault_proxy.py",
    "tests/unit/test_profiles.py",
    "tests/unit/test_keywords.py",
]
_COPY_IGNORE = shutil.ignore_patterns(
    ".git", "__pycache__", ".pytest_cache", "*.pyc", "reports", ".mujoco"
)

# (id, 이름, 원본 블록, 치환, 왜 위험한가)
MUTANTS: list[dict] = [
    {
        "id": "M01",
        "name": "watchdog_timeout_x2",
        "why": "정지 0.5초 → 1.0초. 타임아웃 상수 하나를 잘못 적으면 벌어지는 일.",
        "old": "if age >= self.config.watchdog_timeout_s:",
        "new": "if age >= self.config.watchdog_timeout_s * 2:",
    },
    {
        "id": "M02",
        "name": "watchdog_disabled",
        "why": "Watchdog 판정을 통째로 끈다(정지가 아예 없다).",
        "old": "if age >= self.config.watchdog_timeout_s:",
        "new": "if False:",
    },
    {
        "id": "M03",
        "name": "no_recovery_on_new_cmd",
        "why": "새 명령이 와도 정지 상태에서 복귀하지 않는다(한 번 멈추면 끝).",
        "old": """        if self._state is SafetyState.WATCHDOG_STOP:
            self.stats.watchdog_recoveries += 1
            self._transition(
                SafetyState.NOMINAL,
                now,
                "watchdog_recovered",
                f"cmd={effective.as_tuple()}",
            )""",
        "new": """        if False:  # 뮤턴트: 복귀 경로 제거
            self.stats.watchdog_recoveries += 1
            self._transition(
                SafetyState.NOMINAL,
                now,
                "watchdog_recovered",
                f"cmd={effective.as_tuple()}",
            )""",
    },
    {
        "id": "M04",
        "name": "estop_ignored",
        "why": "비상정지 인가가 상태를 바꾸지 않는다(누르면 로그만 남는다).",
        "old": """        self._estop_reason = reason
        self.stats.estop_engagements += 1
        self._transition(SafetyState.ESTOP, now, "estop_engaged", reason)""",
        "new": """        self._estop_reason = reason
        self.stats.estop_engagements += 1
        self._log(now, "estop_reiterated", reason)  # 뮤턴트: 상태는 그대로""",
    },
    {
        "id": "M05",
        "name": "estop_allows_cmd",
        "why": "E-Stop 중에도 구동 명령을 통과시킨다(막는 곳이 tick 한 군데만 남는다).",
        "old": """        if self._state is SafetyState.ESTOP:
            self.stats.cmd_vel_rejected += 1
            self._log(now, "cmd_vel_rejected_estop", f"cmd={cmd.as_tuple()}")
            return Twist()""",
        "new": """        if False:  # 뮤턴트: 거부 대신 통과
            self.stats.cmd_vel_rejected += 1
            self._log(now, "cmd_vel_rejected_estop", f"cmd={cmd.as_tuple()}")
            return Twist()""",
    },
    {
        "id": "M06",
        "name": "release_replays_last_cmd",
        "why": "해제 직후 옛 명령을 재생한다 — 통신이 끊긴 사이 쌓인 명령이 사고의 흔한 경로다.",
        "old": """        self._estop_reason = ""
        self._last_cmd = Twist()
        self._last_cmd_t = None  # 옛 명령 재생 금지""",
        "new": """        self._estop_reason = ""
        self._last_cmd_t = now  # 뮤턴트: 옛 명령을 그대로 재생""",
    },
    {
        "id": "M07",
        "name": "nan_resets_watchdog",
        "why": "NaN 명령을 '수신'으로 쳐서 Watchdog 시계를 리셋한다(최악의 조합).",
        "old": """            self.stats.cmd_vel_invalid += 1
            self._log(
                now,
                "cmd_vel_invalid",
                f"linear={cmd.linear_x!r} angular={cmd.angular_z!r}",
            )
            return Twist()""",
        "new": """            self.stats.cmd_vel_invalid += 1
            self._log(
                now,
                "cmd_vel_invalid",
                f"linear={cmd.linear_x!r} angular={cmd.angular_z!r}",
            )
            self._last_cmd_t = now  # 뮤턴트: 거부했지만 시계는 리셋
            return Twist()""",
    },
    {
        "id": "M08",
        "name": "no_speed_clamp",
        "why": "브리지 단 속도 상한 포화를 없앤다(기구 상한 1.5 m/s 까지 그대로 통과).",
        "old": """        effective, clamped = cmd.saturated(
            self.config.max_linear_speed, self.config.max_angular_speed
        )""",
        "new": "effective, clamped = cmd.saturated(1e9, 1e9)  # 뮤턴트: 포화 없음",
    },
]


def apply_mutant(source: str, mutant: dict) -> str:
    """치환 대상이 정확히 1회인지 확인하고 바꾼 소스를 돌려준다.

    2회 이상이면 어느 줄을 심었는지 말할 수 없고, 0회면 소스가 바뀌어 뮤턴트가 썩은 것이다.
    """
    count = source.count(mutant["old"])
    if count != 1:
        raise RuntimeError(
            f"{mutant['id']} 치환 대상이 {count}회 발견됨(1회여야 함) — 원본 소스가 바뀌었는지 확인하세요"
        )
    return source.replace(mutant["old"], mutant["new"], 1)


def copy_repo(dest: Path) -> Path:
    """실행용 사본 — 원본 워킹 트리는 건드리지 않는다(테스트가 남긴 산출물도 옮기지 않는다)."""
    target = dest / "repo"
    shutil.copytree(ROOT, target, ignore=_COPY_IGNORE)
    return target


def run_suite(repo: Path, xml_path: Path, timeout: float) -> tuple[int, list[str], list[str], float]:
    """사본에서 스위트를 돌린다 → (종료코드, 실패 테스트, 통과 테스트, 소요 s)."""
    xml_path.unlink(missing_ok=True)
    started = time.time()
    proc = subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            *BEHAVIOUR_TESTS,
            "-q",
            "--no-header",
            "-p",
            "no:cacheprovider",
            f"--junitxml={xml_path}",
        ],
        cwd=repo,
        capture_output=True,
        text=True,
        timeout=timeout,
    )
    elapsed = time.time() - started
    failed: list[str] = []
    passed: list[str] = []
    if xml_path.exists():
        root = ET.parse(xml_path).getroot()
        for case in root.iter("testcase"):
            name = f"{case.get('classname', '')}::{case.get('name', '')}".strip(":")
            if case.find("failure") is not None or case.find("error") is not None:
                failed.append(name)
            elif case.find("skipped") is None:
                passed.append(name)
    return proc.returncode, failed, passed, elapsed


def kill_matrix(timeout: float = 300.0) -> list[dict]:
    """뮤턴트별 실행 — baseline 이 먼저 통과해야 뮤턴트의 '죽음'을 해석할 수 있다."""
    with tempfile.TemporaryDirectory(prefix="mutants-") as tmp:
        tmpdir = Path(tmp)
        repo = copy_repo(tmpdir)
        module = repo / TARGET
        original = module.read_text(encoding="utf-8")
        baseline_code, baseline_failed, baseline_passed, baseline_s = run_suite(
            repo, tmpdir / "baseline.xml", timeout
        )
        if baseline_code != 0:
            raise SystemExit(
                f"baseline 스위트가 실패해 뮤턴트 결과를 해석할 수 없습니다 "
                f"({len(baseline_failed)} failures) — 먼저 원본을 초록으로 만드세요."
            )
        print(f"baseline  {len(baseline_passed)} passed in {baseline_s:.1f}s")

        rows: list[dict] = []
        for mutant in MUTANTS:
            module.write_text(apply_mutant(original, mutant), encoding="utf-8")
            shutil.rmtree(repo / "sim" / "__pycache__", ignore_errors=True)
            code, failed, passed, elapsed = run_suite(repo, tmpdir / f"{mutant['id']}.xml", timeout)
            module.write_text(original, encoding="utf-8")
            shutil.rmtree(repo / "sim" / "__pycache__", ignore_errors=True)
            killed = code != 0
            rows.append(
                {
                    "id": mutant["id"],
                    "name": mutant["name"],
                    "why": mutant["why"],
                    "killed": killed,
                    "killers": failed,
                    "killer_count": len(failed),
                    "passed": len(passed),
                    "wall_s": round(elapsed, 1),
                }
            )
            flag = "KILLED " if killed else "SURVIVED"
            killers = ", ".join(f.split("::")[-1] for f in failed[:2]) or "-"
            print(
                f"  {flag} {mutant['id']} {mutant['name']:<26} "
                f"{len(failed):>2} failed  ({killers})  {elapsed:>5.1f}s"
            )
        return rows


def main() -> int:
    ap = argparse.ArgumentParser(description="안전 코어 뮤턴트 8개로 스위트의 검출력을 잰다")
    ap.add_argument("--list", action="store_true", help="뮤턴트 목록만 출력")
    ap.add_argument("--only", default="", help="한 개만 실행 (예: M02)")
    ap.add_argument("--json", default=str(OUT / "matrix.json"), help="결과 JSON 경로")
    ap.add_argument("--timeout", type=float, default=300.0, help="뮤턴트 1개당 제한 [s]")
    args = ap.parse_args()

    global MUTANTS
    if args.only:
        MUTANTS = [m for m in MUTANTS if m["id"].upper() == args.only.upper()]
        if not MUTANTS:
            raise SystemExit(f"알 수 없는 뮤턴트: {args.only}")

    if args.list:
        for m in MUTANTS:
            print(f"{m['id']}  {m['name']:<26} {m['why']}")
        return 0

    source = (ROOT / TARGET).read_text(encoding="utf-8")
    for m in MUTANTS:  # 실행 전에 앵커를 확인 — 30초 돌고 나서 '썩은 뮤턴트'를 발견하지 않도록
        apply_mutant(source, m)

    rows = kill_matrix(args.timeout)
    killed = sum(1 for r in rows if r["killed"])
    print(f"\nmutation score  {killed}/{len(rows)} = {100.0 * killed / max(1, len(rows)):.0f} %")

    out = Path(args.json)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(
        json.dumps(
            {
                "target": str(TARGET),
                "score": round(100.0 * killed / max(1, len(rows)), 1),
                "killed": killed,
                "total": len(rows),
                "mutants": rows,
            },
            ensure_ascii=False,
            indent=1,
        ),
        encoding="utf-8",
    )
    print(f"→ {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
