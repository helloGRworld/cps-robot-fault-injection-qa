"""방어 목록(defense list) 게이트 — 테스트가 사라지거나 약해지면 이름으로 잡는다.

래칫은 점수만 본다. 점수가 유지되는 한 스위트를 줄여도 초록이고, 22/22 가 유지되는 한
그중 하나가 사라져도 초록이다. 이 게이트는 점수 대신 "테스트 이름 → 그 테스트만 죽이는
뮤턴트" 짝을 파일로 박아 두고 셋을 본다.

  1) listed     목록의 테스트가 아직 있는가 (이름 변경·삭제)
  2) effective  그 테스트 하나로 뮤턴트를 여전히 죽이는가 (단언 약화)
  3) budget     스위트 초록 · 대상 모듈 라인 커버리지 100 % · 실행 시간 예산

    python3 experiments/defense_gate.py --emit reports/suite/suite_plan.json \
        --out .qa/defense.json
    python3 experiments/defense_gate.py --check .qa/defense.json --tree .

`--emit` 은 suite_cost.py --plan 이 쓴 plan(킬 매트릭스 + 최소 킬 세트)에서 목록을 만든다.
게이트 한 번에 방어 1건당 pytest 1회가 들므로, 스위트보다 훨씬 비싸다 — PR 마다 돌릴
것이 아니라 야간이나 큰 변경에 붙이는 게 맞다(12편 실측: 스위트 0.36 s · 게이트 20 s).
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import os
import shutil
import statistics
import subprocess
import sys
import time
from pathlib import Path

PYTEST = [sys.executable, "-m", "pytest", "-q", "--no-header", "-p", "no:cacheprovider"]
PROBE = '''
import json, os, pathlib, sys
TARGET = pathlib.Path(os.environ["TARGET"]).resolve()
hit = set()
def tracer(frame, event, arg):
    if event == "call":
        try:
            return tracer if pathlib.Path(frame.f_code.co_filename).resolve() == TARGET else None
        except OSError:
            return None
    if event == "line":
        hit.add(frame.f_lineno)
    return tracer
sys.path.insert(0, os.getcwd())
import pytest
sys.settrace(tracer)
code = pytest.main([os.environ["TESTS"], "-q", "--no-header", "-p", "no:cacheprovider", "--tb=no"])
sys.settrace(None)
import ast
tree = ast.parse(TARGET.read_text())
stmts = {n.lineno for n in ast.walk(tree) if isinstance(n, ast.stmt) and not isinstance(n, ast.Expr)}
pathlib.Path(os.environ["OUT"]).write_text(json.dumps(
    {"exit": int(code), "total": len(stmts), "hit": len(stmts & hit), "missed": sorted(stmts - hit)}))
'''


def emit(plan_path: Path, out: Path, floors: dict) -> dict:
    plan = json.loads(plan_path.read_text())
    matrix = plan["plan"]["matrix"]
    minset = plan["min_set"]
    owned: dict[str, list[str]] = {t: [] for t in minset}
    for mid, row in matrix.items():
        inside = [k for k in row["killers"] if k in minset]
        if len(inside) == 1:
            owned[inside[0]].append(mid)
    defense = {"from": str(plan_path), "target": plan["plan"]["target"],
               "tests": plan["plan"]["tests"], "exclude": plan["plan"]["exclude"],
               "defense": owned, **floors}
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(defense, ensure_ascii=False, indent=1))
    print(f"방어 목록 {len(owned)}개 · 뮤턴트 {sum(len(v) for v in owned.values())}/{len(matrix)}")
    for t, ms in owned.items():
        print(f"  {t:<58}{','.join(ms) or '-(공유 킬)'}")
    return defense


def clean(tree: Path) -> None:
    for d in tree.rglob("__pycache__"):
        shutil.rmtree(d, ignore_errors=True)


def kills(tree: Path, target: str, test: str, mutant: dict, work: Path) -> bool:
    module = tree / target
    original = module.read_text()
    if mutant["old"] not in original:
        return False
    module.write_text(original.replace(mutant["old"], mutant["new"], 1))
    clean(tree)
    test_file, name = test.split("::")
    proc = subprocess.run([*PYTEST, f"{test_file}::{name}"], cwd=tree,
                          capture_output=True, text=True)
    module.write_text(original)
    clean(tree)
    return proc.returncode != 0


def line_coverage(tree: Path, target: str, tests: str, work: Path) -> dict:
    probe = work / "_probe_line.py"
    probe.write_text(PROBE)
    out = work / "gate-line.json"
    out.unlink(missing_ok=True)
    env = dict(os.environ, TARGET=target, TESTS=tests, OUT=str(out),
               PYTHONPATH=str(tree))
    subprocess.run([sys.executable, str(probe)], cwd=tree, env=env,
                   capture_output=True, text=True)
    return json.loads(out.read_text())


def check(defense_path: Path, tree: Path, plan_mutants: str, runs: int = 5) -> dict:
    defense = json.loads(defense_path.read_text())
    work = tree / "reports" / "suite"
    work.mkdir(parents=True, exist_ok=True)
    spec = importlib.util.spec_from_file_location("gate_mutants", tree / plan_mutants)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    by_id = {m["id"]: m for m in mod.MUTANTS}

    proc = subprocess.run([*PYTEST, defense["tests"]], cwd=tree, capture_output=True, text=True)
    cost_spec = importlib.util.spec_from_file_location(
        "gate_suite_cost", Path(defense_path).resolve().parent.parent.parent
        / "experiments" / "suite_cost.py")
    cost = importlib.util.module_from_spec(cost_spec)
    cost_spec.loader.exec_module(cost)
    have = {n.split("::", 1)[-1] for n in cost.collect(tree, defense["tests"])}

    checks, t0 = [], time.time()
    for test, mids in defense["defense"].items():
        short = test.split("::", 1)[-1]
        if short not in have:
            checks.append(("listed", test, "FAIL", f"테스트 없음(이름 변경/삭제) · {','.join(mids)}"))
            continue
        checks.append(("listed", test, "PASS", "존재"))
        lost = [m for m in mids if not kills(tree, defense["target"], test, by_id[m], work)]
        checks.append(("effective", test, "FAIL" if lost else "PASS",
                       f"{','.join(lost)} 살아남음" if lost else "유효"))
    gate_ms = round((time.time() - t0) * 1000.0, 1)

    walls = []
    for _ in range(runs):
        t0 = time.perf_counter()
        subprocess.run([*PYTEST, defense["tests"]], cwd=tree, capture_output=True)
        walls.append((time.perf_counter() - t0) * 1000.0)
    cov = line_coverage(tree, defense["target"], defense["tests"], work)
    checks.append(("suite", "green", "PASS" if proc.returncode == 0 else "FAIL",
                   (proc.stdout.strip().splitlines() or [""])[-1]))
    checks.append(("budget", "line", "PASS" if cov["hit"] == cov["total"] else "FAIL",
                   f"{cov['hit']}/{cov['total']} 미커버 {cov['missed']}"))
    checks.append(("budget", "time", "PASS" if min(walls) <= defense["time_budget_ms"] else "FAIL",
                   f"{round(min(walls), 1)} ms (예산 {defense['time_budget_ms']})"))
    fails = [c for c in checks if c[2] == "FAIL"]
    print(f"[defense_gate] {tree} · 테스트 {len(have)} · 방어 "
          f"{sum(1 for c in checks if c[0] == 'listed' and c[2] == 'PASS')}/{len(defense['defense'])}"
          f" · 판정 {'FAIL' if fails else 'PASS'}")
    for kind, target, verdict, detail in checks:
        if verdict == "FAIL":
            print(f"  FAIL {kind:<10}{target:<56}{detail}")
    print(f"  게이트 실행 {gate_ms} ms (스위트 {round(min(walls), 1)} ms)")
    return {"tree": str(tree), "tests": len(have), "exit": 1 if fails else 0,
            "checks": [{"kind": k, "target": t, "verdict": v, "detail": d}
                       for k, t, v, d in checks], "gate_ms": gate_ms,
            "suite_ms": round(min(walls), 1)}


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--emit")
    ap.add_argument("--out")
    ap.add_argument("--check")
    ap.add_argument("--tree", default=".")
    ap.add_argument("--mutants", default="experiments/mutants.py")
    ap.add_argument("--line-floor", type=float, default=100.0)
    ap.add_argument("--time-budget-ms", type=float, default=600.0)
    args = ap.parse_args(argv)
    if args.emit:
        emit(Path(args.emit), Path(args.out or ".qa/defense.json"),
             {"line_floor": args.line_floor, "time_budget_ms": args.time_budget_ms})
        return 0
    if args.check:
        result = check(Path(args.check), Path(args.tree).resolve(), args.mutants)
        Path(args.tree).resolve().joinpath("reports", "suite", "gate.json").write_text(
            json.dumps(result, ensure_ascii=False, indent=1))
        return result["exit"]
    ap.print_help()
    return 2


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
