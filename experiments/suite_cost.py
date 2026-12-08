"""스위트를 '방어당 비용'으로 정렬해 줄이는 도구 (로봇 QA #12).

11편의 Kill Matrix 는 "누가 어떤 뮤턴트를 죽이는가"까지만 알려 줬다. 스위트를 줄이려면
"그 방어를 유지하는 값"이 필요하다. 여기서는 테스트별 실행 시간을 붙여 µs/킬을 내고,
그 순서로 다섯 가지 변형을 실제로 만들어 잰다.

    python3 experiments/suite_cost.py --plan reports/suite/suite_plan.json
    python3 experiments/suite_cost.py --apply reports/suite/suite_plan.json \
        --out reports/suite/suite_reduce.json

  --plan    깨끗한 1회(JUnit) 로 테스트별 시간 → 킬 매트릭스 재사용(또는 재측정) → 비용표,
            최소 킬 세트(그리디), 무킬/중복 목록을 JSON 으로 쓴다
  --apply   변형(그대로·무킬 제거·최소 세트·유일 킬만·비용 예산)마다 트리를 복사해
            테스트 함수를 지우고, 스위트 초록/뮤턴트 점수/벽시계를 잰다

테스트별 시간은 JUnit `testcase@time`(본문 호출 시간)을 쓴다. 스위트가 마이크로초
단위로 싸면 이 값이 0.00 으로 뭉개지므로, `--in-process` 로 모듈을 import 해 반복 호출해
µs 해상도로 잴 수도 있다(픽스처를 쓰는 테스트에는 쓸 수 없다).
"""

from __future__ import annotations

import argparse
import ast
import importlib.util
import json
import shutil
import statistics
import subprocess
import sys
import time
import xml.etree.ElementTree as ET
from pathlib import Path

IGNORE = shutil.ignore_patterns(".git", "__pycache__", ".pytest_cache", "*.pyc", "reports")
PYTEST = [sys.executable, "-m", "pytest", "-q", "--no-header", "-p", "no:cacheprovider"]


def load_mutants(path: Path) -> list[dict]:
    spec = importlib.util.spec_from_file_location("suite_cost_mutants", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return list(module.MUTANTS)


def pytest_run(tree: Path, args: list[str], xml: Path | None = None) -> subprocess.CompletedProcess:
    cmd = [*PYTEST, *args]
    if xml:
        xml.parent.mkdir(parents=True, exist_ok=True)
        xml.unlink(missing_ok=True)
        cmd.append(f"--junitxml={xml}")
    return subprocess.run(cmd, cwd=tree, capture_output=True, text=True)


def junit_cases(xml: Path, exclude: str) -> dict[str, dict]:
    """테스트별 호출 시간과 실패 여부. `exclude` 가 든 테스트는 메타 테스트로 보고 뺀다."""
    if not xml.exists():
        return {}
    rows: dict[str, dict] = {}
    for case in ET.parse(xml).getroot().iter("testcase"):
        cls = case.get("classname", "").replace(".", "/")
        name = f"{cls}.py::{case.get('name')}"
        if exclude and exclude in name:
            continue
        kids = [c.tag for c in case]
        rows[name] = {"time": float(case.get("time") or 0.0),
                      "failed": "failure" in kids or "error" in kids}
    return rows


def collect(tree: Path, tests: str) -> list[str]:
    """테스트 함수 목록 — pytest 9 의 --collect-only 는 개수만 찍어서 AST 로 센다.

    파라미터화된 테스트는 함수 단위로 한 번만 잡힌다(킬러 이름은 JUnit 이 준다).
    """
    path = tree / tests
    files = [path] if path.suffix == ".py" else sorted(path.glob("**/test_*.py"))
    ids: list[str] = []
    for f in files:
        for node in ast.parse(f.read_text()).body:
            if isinstance(node, ast.FunctionDef) and node.name.startswith("test_"):
                ids.append(f"{f.relative_to(tree).as_posix()}::{node.name}")
    return ids


def clean(tree: Path) -> None:
    for d in tree.rglob("__pycache__"):
        shutil.rmtree(d, ignore_errors=True)


def suite_wall(tree: Path, tests: str, runs: int) -> dict:
    xs = []
    for _ in range(runs):
        t0 = time.perf_counter()
        pytest_run(tree, [tests])
        xs.append((time.perf_counter() - t0) * 1000.0)
    return {"min_ms": round(min(xs), 1), "median_ms": round(statistics.median(xs), 1),
            "max_ms": round(max(xs), 1), "runs": runs}


def in_process_us(tree: Path, nodeids: list[str]) -> dict[str, float]:
    """테스트 함수를 직접 반복 호출해 µs 해상도로 잰다(픽스처 없는 테스트 전용)."""
    out: dict[str, float] = {}
    for nodeid in nodeids:
        path, name = nodeid.split("::")
        spec = importlib.util.spec_from_file_location(f"bench_{path.replace('/', '_')}",
                                                      tree / path)
        mod = importlib.util.module_from_spec(spec)
        sys.path.insert(0, str(tree))
        try:
            spec.loader.exec_module(mod)
            fn = getattr(mod, name)
            for _ in range(20):
                fn()
            samples = []
            for _ in range(5):
                t0 = time.perf_counter_ns()
                for _ in range(200):
                    fn()
                samples.append((time.perf_counter_ns() - t0) / 200 / 1000.0)
            out[nodeid] = round(statistics.median(samples) / 1e6, 9)  # 초로 저장
        finally:
            if str(tree) in sys.path:
                sys.path.remove(str(tree))
            sys.modules.pop(spec.name, None)
    return out


def kill_matrix(tree: Path, mutants: list[dict], target: str, tests: str,
                exclude: str, work: Path) -> dict:
    module = tree / target
    matrix = {}
    for m in mutants:
        original = module.read_text()
        if m["old"] not in original:
            continue
        module.write_text(original.replace(m["old"], m["new"], 1))
        clean(tree)
        proc = pytest_run(tree, [tests], work / f"m-{m['id']}.xml")
        module.write_text(original)
        clean(tree)
        rows = junit_cases(work / f"m-{m['id']}.xml", exclude)
        matrix[m["id"]] = {"name": m["name"], "killed": proc.returncode != 0,
                           "killers": [t for t, r in rows.items() if r["failed"]]}
        print(f"  {m['id']} {m['name']:<26}"
              f"{'KILL ' + str(len(matrix[m['id']]['killers'])) if proc.returncode else 'SURVIVE'}")
    return matrix


def short(nodeid: str) -> str:
    path, _, name = nodeid.partition("::")
    return f"{path.rsplit('/', 1)[-1]}::{name}"


def analyse(matrix: dict, times: dict[str, float]) -> dict:
    per_test = {t: {"kills": [], "unique": [], "time_s": times.get(t, 0.0)}
                for t in times}
    for mid, row in matrix.items():
        for t in row["killers"]:
            per_test.setdefault(t, {"kills": [], "unique": [], "time_s": 0.0})["kills"].append(mid)
        if len(row["killers"]) == 1:
            per_test[row["killers"][0]]["unique"].append(mid)

    remaining = {m for m, r in matrix.items() if r["killed"]}
    minset: list[str] = []
    while remaining:
        best = max(per_test, key=lambda t: len(set(per_test[t]["kills"]) & remaining))
        gain = set(per_test[best]["kills"]) & remaining
        if not gain:
            break
        minset.append(best)
        remaining -= gain

    rows = []
    for t, info in per_test.items():
        n, u = len(info["kills"]), len(info["unique"])
        rows.append({**info, "test": t, "kill_n": n, "unique_n": u,
                     "us_per_kill": round(1e6 * info["time_s"] / n, 1) if n else None})
    rows.sort(key=lambda r: -(r["us_per_kill"] or 0))
    return {
        "mutants": len(matrix), "killed": sum(1 for r in matrix.values() if r["killed"]),
        "cells": sum(len(r["killers"]) for r in matrix.values()),
        "tests": len(per_test),
        "min_set": sorted(minset),
        "zero_yield": sorted(t for t, i in per_test.items() if not i["kills"]),
        "redundant": sorted(t for t, i in per_test.items() if i["kills"] and not i["unique"]),
        "unique_only": sorted(t for t, i in per_test.items() if i["unique"]),
        "rows": rows,
    }


def drop_in_file(path: Path, names: list[str]) -> list[str]:
    """파일 하나에서 테스트 함수를 AST 로 찾아 통째로 지운다. 지운 이름을 돌려준다."""
    src = path.read_text()
    blocks = {n.name: (n.lineno, n.end_lineno) for n in ast.parse(src).body
              if isinstance(n, ast.FunctionDef)}
    lines = src.splitlines(keepends=True)
    kill: set[int] = set()
    gone = []
    for name in names:
        if name not in blocks:
            continue
        start, end = blocks[name]
        kill.update(range(start - 1, end))
        gone.append(name)
    if gone:
        path.write_text("".join(l for i, l in enumerate(lines) if i not in kill))
    return gone


def drop_tests(tree: Path, names: list[str], tests: str = "tests") -> list[str]:
    """`tests/**.py::함수` 목록을 지우고 남은 테스트를 다시 수집한다."""
    for path in sorted(tree.glob("tests/**/test_*.py")):
        rel = path.relative_to(tree).as_posix()
        drop_in_file(path, [n.split("::")[-1] for n in names if rel == n.split("::")[0]])
    return collect(tree, tests)


def apply_variant(src: Path, name: str, drop: list[str], tests: str, exclude: str,
                  mutants: list[dict], target: str, work: Path, runs: int) -> dict:
    tree = work / name
    shutil.rmtree(tree, ignore_errors=True)
    shutil.copytree(src, tree, ignore=IGNORE)
    kept = drop_tests(tree, drop, tests)
    clean(tree)
    green = pytest_run(tree, [tests])
    matrix = kill_matrix(tree, mutants, target, tests, exclude, work)
    killed = sum(1 for r in matrix.values() if r["killed"])
    out = {"variant": name, "tests": len(kept), "dropped": drop,
           "green": green.returncode == 0, "mutants": len(matrix), "killed": killed,
           "survivors": [m for m, r in matrix.items() if not r["killed"]],
           "wall": suite_wall(tree, tests, runs)}
    print(f"  [{name}] {out['tests']}개 · 초록 {out['green']} · "
          f"{killed}/{out['mutants']} 뮤턴트 · {out['wall']['median_ms']} ms")
    return out


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--tree", default=".")
    ap.add_argument("--mutants", default="experiments/mutants.py")
    ap.add_argument("--target", default="sim/ros2_bridge.py")
    ap.add_argument("--tests", default="tests")
    ap.add_argument("--exclude", default="test_experiments",
                    help="킬러로 세지 않을 메타 테스트 이름 조각")
    ap.add_argument("--runs", type=int, default=3)
    ap.add_argument("--plan")
    ap.add_argument("--matrix")
    ap.add_argument("--apply")
    ap.add_argument("--out")
    ap.add_argument("--in-process", action="store_true")
    args = ap.parse_args(argv)

    tree = Path(args.tree).resolve()
    work = tree / "reports" / "suite"
    work.mkdir(parents=True, exist_ok=True)
    mutants = load_mutants((tree / args.mutants).resolve())

    if args.plan:
        nodeids = collect(tree, args.tests)
        if args.matrix:
            matrix = json.loads(Path(args.matrix).read_text())
        else:
            print(f"킬 매트릭스: 뮤턴트 {len(mutants)}개 × 테스트")
            matrix = kill_matrix(tree, mutants, args.target, args.tests, args.exclude, work)
        if args.in_process:
            times = in_process_us(tree, nodeids)
        else:
            clean(tree)
            pytest_run(tree, [args.tests], work / "clean.xml")
            times = {t: r["time"] for t, r in junit_cases(work / "clean.xml", args.exclude).items()}
        stats = analyse(matrix, times)
        stats["»"] = ("us_per_kill 은 테스트 1회 호출 시간 / 킬 수. "
                      "본문이 µs 단위면 --in-process 로 재야 순위가 나온다")
        stats["wall"] = suite_wall(tree, args.tests, args.runs)
        stats["plan"] = {"tree": str(tree), "target": args.target, "tests": args.tests,
                         "exclude": args.exclude, "matrix": matrix}
        Path(args.plan).write_text(json.dumps(stats, ensure_ascii=False, indent=1))
        print(f"\n{'test':<58}{'kills':>6}{'uniq':>5}{'µs/kill':>12}")
        for r in stats["rows"]:
            name = short(r["test"])
            name = name if len(name) <= 56 else "…" + name[-55:]
            print(f"{name:<58}{r['kill_n']:>6}{r['unique_n']:>5}"
                  f"{(r['us_per_kill'] or 0):>12.1f}")
        print(f"\n뮤턴트 {stats['killed']}/{stats['mutants']} · 킬 셀 {stats['cells']} · "
              f"최소 킬 세트 {len(stats['min_set'])} · 무킬 {len(stats['zero_yield'])} · "
              f"중복 킬 {len(stats['redundant'])}")
        return 0

    if args.apply:
        plan = json.loads(Path(args.apply).read_text())
        every = [r["test"] for r in plan["rows"]]
        variants = {
            "full": [],
            "nozero": plan["zero_yield"],
            "minset": [t for t in every if t not in plan["min_set"]],
            "unique": [t for t in every if t not in plan["unique_only"]],
        }
        out = []
        for name, drop in variants.items():
            out.append(apply_variant(tree, name, drop, args.tests, args.exclude,
                                     mutants, args.target, work, args.runs))
        payload = {"plan": str(args.apply), "variants": out}
        if args.out:
            Path(args.out).write_text(json.dumps(payload, ensure_ascii=False, indent=1))
        print(f"\n{'variant':<10}{'tests':>6}{'mutants':>9}{'median ms':>11}{'min ms':>8}")
        for v in out:
            print(f"{v['variant']:<10}{v['tests']:>6}{v['killed']:>5}/{v['mutants']:<3}"
                  f"{v['wall']['median_ms']:>11}{v['wall']['min_ms']:>8}")
        return 0

    ap.print_help()
    return 2


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
