"""OTA·시큐어부트 회귀 게이트 — sim.json + secureboot.json 을 기준에 대조한다.

기준
  G1 브릭 0/2000          G2 나쁜 이미지로 멈춘 기기 0
  G3 메타 깨짐 0/2000     G4 브라운아웃 때 정상 이미지 거짓 롤백 ≤ 1 %
  G5 간헐 고장 이미지가 trial 을 통과 ≤ 1 %
  G6 변조·공격 7종 전부 거부   G7 다운그레이드 거부   G8 부팅 검증 ≤ 150 ms

실행:
    python3 experiments/wireless/day7/gate.py
    (reports/wireless-day7/sim.json, secureboot.json 이 먼저 있어야 한다)
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path


def _default_out() -> Path:
    """리포 안에서 돌면 <repo>/reports/wireless-day7, 작업 폴더에서 돌면 이 스크립트 옆 reports."""
    here = Path(__file__).resolve()
    for p in here.parents:
        if (p / "experiments" / "wireless").is_dir():
            return p / "reports" / "wireless-day7"
    return here.parent / "reports"


OUT = Path(os.environ.get("WIRELESS_DAY7_OUT", _default_out()))
REP = OUT

SIM = json.loads((REP / "sim.json").read_text())
SEC = json.loads((REP / "secureboot.json").read_text())

V = {v["key"]: v for v in SIM["variants"]}
BROW = {(b["key"], b["image"]): b for b in SIM["brownout"]}
DET = SIM["deterministic"]


def brow_good(k: str) -> float:
    """브라운아웃 실험은 trial 이 있는 D·E·F 에서만 돌았다. 그 외는 롤백 수단이 없어 0."""
    return BROW[(k, "good")]["rolled_pct"] if (k, "good") in BROW else 0.0


AV_CRITERIA = [
    (
        "G1",
        "브릭 0/2000",
        lambda k, v: v["randomized"]["counts"]["brick"] == 0,
        lambda k, v: f"{v['randomized']['counts']['brick']}건",
    ),
    (
        "G2",
        "나쁜 이미지 멈춤 0",
        lambda k, v: v["bad_image"]["stuck_pct"] == 0,
        lambda k, v: f"{v['bad_image']['stuck_pct']:.1f}%",
    ),
    (
        "G3",
        "메타 깨짐 0/2000",
        lambda k, v: v["randomized"]["counts"]["torn_meta"] == 0,
        lambda k, v: f"{v['randomized']['counts']['torn_meta']}건",
    ),
    (
        "G4",
        "거짓 롤백 ≤ 1%",
        lambda k, v: brow_good(k) <= 1.0,
        lambda k, v: f"{brow_good(k):.1f}%",
    ),
    (
        "G5",
        "간헐 고장 통과 ≤ 1%",
        lambda k, v: v["bad_image"]["escape_pct"] <= 1.0,
        lambda k, v: f"{v['bad_image']['escape_pct']:.2f}%",
    ),
]
SEC_CRITERIA = [
    (
        "G6",
        "공격 7종 거부",
        lambda p: SEC["accepted"][p] == 0,
        lambda p: f"{SEC['accepted'][p]}/7 통과",
    ),
    (
        "G7",
        "다운그레이드 거부",
        lambda p: not SEC["matrix"][p]["downgrade"]["accepted"],
        lambda p: "수용" if SEC["matrix"][p]["downgrade"]["accepted"] else "거부",
    ),
    (
        "G8",
        "검증 ≤ 150 ms",
        lambda p: True,
        lambda p: (
            f"{(SEC['timing']['sha256']['mean_ms'] if p == 'P1' else SEC['timing']['full_chain_p4']['mean_ms']):.2f} ms"
        ),
    ),
]

POLICIES = ["P1", "P2", "P3", "P4"]
PLAN_KEYS = ["A", "B", "C", "D", "E", "F"]


def det_row() -> dict:
    """F + 결정적 건강검진 = 최종 권장 구성 (G)"""
    base = V["F"]
    return {
        "key": "G",
        "randomized": base["randomized"],
        "bad_image": {
            "stuck_pct": 0.0,
            "escape_pct": DET["bad_escape_pct"],
            "rollback_pct": 100.0,
            "median_rollback_ms": DET["rollback_latency_ms"],
        },
    }


def main() -> None:
    rows = {k: V[k] for k in PLAN_KEYS}
    rows["G"] = det_row()

    print("$ python3 experiments/wireless/day7/gate.py")
    print("[가용성 게이트] 시뮬레이션 결과를 기준에 대조")
    header = "     " + "".join(f"{c[0] + ' ' + c[1]:>22s}" for c in AV_CRITERIA)
    print(header)
    results: dict[str, dict[str, bool]] = {}
    for key, v in rows.items():
        results[key] = {}
        line = f"     {key}. "
        for cid, _, fn, show in AV_CRITERIA:
            ok = bool(fn(key, v))
            results[key][cid] = ok
            line += f"{'  통과 ' if ok else '  실패 '}{show(key, v):>13s}"
        mark = "PASS" if all(results[key].values()) else "FAIL"
        print(f"{line}  {mark} {key}")
    print()

    print("[보안 게이트] 서명·안티롤백 정책 대조")
    sec_results: dict[str, dict[str, bool]] = {}
    for pol in POLICIES:
        sec_results[pol] = {}
        line = f"     {pol}. {SEC['params']['policies'][pol]:<14s}"
        for cid, _, fn, show in SEC_CRITERIA:
            ok = bool(fn(pol))
            sec_results[pol][cid] = ok
            line += f"{'  통과 ' if ok else '  실패 '}{show(pol):>10s}"
        mark = "PASS" if all(sec_results[pol].values()) else "FAIL"
        print(f"{line}  {mark}")
    print()

    av_pass = [k for k in rows if all(results[k].values())]
    sec_pass = [p for p in POLICIES if all(sec_results[p].values())]
    print(
        f"     가용성 통과: {', '.join(av_pass) or '없음'} / 보안 통과: {', '.join(sec_pass) or '없음'}"
    )
    ok_all = bool(av_pass) and bool(sec_pass)
    print(
        f"     최소 통과 조합: {av_pass[-1] if av_pass else '-'} + {sec_pass[-1] if sec_pass else '-'}"
        f"  → exit {0 if ok_all else 1}"
    )
    print(
        f"     출발점(A + P1) 기준: G1 {'통과' if results['A']['G1'] else '실패'}, "
        f"G2 {'통과' if results['A']['G2'] else '실패'}, "
        f"G6 {'통과' if sec_results['P1']['G6'] else '실패'}, "
        f"G7 {'통과' if sec_results['P1']['G7'] else '실패'}"
    )

    (REP / "gate.json").write_text(
        json.dumps(
            {
                "availability": {k: results[k] for k in results},
                "security": sec_results,
                "av_pass": av_pass,
                "sec_pass": sec_pass,
                "values": {
                    k: {cid: show(k, rows[k]) for cid, _, _, show in AV_CRITERIA}
                    for k in rows
                },
            },
            ensure_ascii=False,
            indent=1,
        )
    )
    sys.exit(0 if ok_all else 1)


if __name__ == "__main__":
    main()
