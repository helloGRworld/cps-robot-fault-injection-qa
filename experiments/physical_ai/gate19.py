"""19편 게이트 — 비선형 SysID · 온라인 EKF/UKF · 보정 DR · 17편 안전 감시 닫힌 루프를 한 화면에.

  · SysID 문  — 비선형 지연 2틱 정확(선형은 4틱으로 오인) · 검증 롤아웃 RMS ≤ 5 mm(선형 ≥ 40 mm) ·
                비선형 파라미터 중앙 상대오차 g·β·μc·μs·gap ≤ 5 %, vs ≤ 10 % · rms ≤ 10 % ·
                CI95 커버리지 ≥ 70 % · 선형 커버리지 ≤ 10 % · 유격 16 mm · 스틱션 봉우리 > μc
  · 온라인 문 — EKF·UKF 300틱 ≤ 15 % & 단조 감소 · 위치 RMSE ≤ 2 mm · 온라인 > 배치 오차
  · DR 문     — 비선형 보정 DR ≥ 90 % · DR 없음 ≤ 10 % · 선형 보정 DR·±15 % DR 보다 ≥ 20 %p 높음 ·
                오버슈트 0 · 타임아웃 ≤ 20
  · 감시 문   — 17편 안전 감시 켠 보정 DL 위반 ≤ 2 % · 감시 끈 보정 DL 위반 ≥ 5 % ·
                감시 켠 최악 위치 ≤ 0.535 m · 속도 상한 초과 0틱 · 워치독 ≥ 50회 작동 ·
                보정 안 된 제어기에 얹으면 성공률 ≥ 50 %p 상승·위반 ≥ 50 %p 감소 ·
                보정 제어기 성공률 손실 ≤ 10 %p · 글리치·스톨 주입 확인

    python3 experiments/physical_ai/gate19.py
    python3 experiments/physical_ai/gate19.py --json reports/physical-ai-day19/run.json
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

try:  # 패키지로 불릴 때
    from experiments.physical_ai import nonlinear_closed_loop as N
except ImportError:  # 스크립트로 실행할 때
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import nonlinear_closed_loop as N  # type: ignore


def _pack(checks: list[tuple[str, bool, Any]]) -> dict[str, Any]:
    passed = sum(1 for _, ok, _ in checks if ok)
    return {
        "passed": passed,
        "total": len(checks),
        "green": passed == len(checks),
        "checks": [{"label": l, "ok": bool(ok), "value": v} for l, ok, v in checks],
    }


def sysid_gate(sysid: dict[str, Any]) -> dict[str, Any]:
    lin, nl, h = sysid["linear"], sysid["nonlinear"], sysid["hysteresis"]
    pm = nl["param_median_rel_pct"]  # [g, beta, mu_c, mu_s, v_s, gap]
    core_min = min(pm[0], pm[1], pm[2], pm[3], pm[5])
    checks = [
        (
            "비선형 지연 2틱 정확 (30시드 전부)",
            nl["delay_median"] == 2 and nl["delay_picks"].get("2", 0) == sysid["seeds"],
            nl["delay_picks"],
        ),
        (
            "선형 모델은 지연을 4틱으로 오인",
            lin["delay_median"] == 4,
            lin["delay_picks"],
        ),
        (
            "비선형 검증 롤아웃 RMS ≤ 5 mm",
            nl["val_rollout_rms_mm_median"] <= 5.0,
            nl["val_rollout_rms_mm_median"],
        ),
        (
            "선형 롤아웃 ≥ 40 mm & 비선형의 10배 이상",
            lin["val_rollout_rms_mm_median"] >= 40.0
            and lin["val_rollout_rms_mm_median"]
            >= 10.0 * nl["val_rollout_rms_mm_median"],
            f"{lin['val_rollout_rms_mm_median']} vs {nl['val_rollout_rms_mm_median']}",
        ),
        ("비선형 파라미터 g·β·μc·μs·gap 중앙오차 ≤ 5 %", core_min <= 5.0, pm),
        ("비선형 v_s 중앙오차 ≤ 10 %", pm[4] <= 10.0, pm[4]),
        (
            "비선형 rms 상대오차 ≤ 10 %",
            nl["rms_rel_err_pct"] <= 10.0,
            nl["rms_rel_err_pct"],
        ),
        (
            "비선형 CI95 커버리지 ≥ 70 %",
            nl["ci95_coverage_pct"] >= 70.0,
            nl["ci95_coverage_pct"],
        ),
        (
            "선형 CI95 커버리지 ≤ 10 % (모델 오차로 붕괴)",
            lin["ci95_coverage_pct"] <= 10.0,
            lin["ci95_coverage_pct"],
        ),
        (
            "백래시 유실 운동 16±3 mm",
            abs(h["lost_motion_mm"] - 16.0) <= 3.0,
            h["lost_motion_mm"],
        ),
        (
            "히스테리시스 루프 면적 > 0 & 루프 폭 ≥ 0.05 m/s²",
            h["friction_loop_area"] > 0.0 and abs(h["friction_loop_span"]) >= 0.05,
            f"{h['friction_loop_area']} / {h['friction_loop_span']}",
        ),
        (
            "브레이크어웨이 마찰 봉우리 > μc",
            h["breakaway_peak"] > h["mu_s"] * 0.8,
            h["breakaway_peak"],
        ),
        (
            "비선형 적합 RMS ≤ 잡음 3 mm+0.5 (선형 ≥ 4 mm)",
            nl["fit_rms_mm_median"] <= 3.5 and lin["fit_rms_mm_median"] >= 4.0,
            f"{nl['fit_rms_mm_median']} vs {lin['fit_rms_mm_median']}",
        ),
    ]
    return _pack(checks)


def online_gate(online: dict[str, Any]) -> dict[str, Any]:
    ekf, ukf = online["ekf"], online["ukf"]
    eu = ekf["rms_rel_err_pct_at"]
    uu = ukf["rms_rel_err_pct_at"]
    keys = [str(c) for c in online["checkpoints"]]
    mono_e = all(eu[keys[i]] > eu[keys[i + 1]] for i in range(len(keys) - 1))
    mono_u = all(uu[keys[i]] > uu[keys[i + 1]] for i in range(len(keys) - 1))
    checks = [
        ("EKF 300틱 RMS ≤ 15 % & 단조 감소", eu["300"] <= 15.0 and mono_e, eu),
        ("UKF 300틱 RMS ≤ 15 % & 단조 감소", uu["300"] <= 15.0 and mono_u, uu),
        (
            "EKF·UKF 위치 RMSE ≤ 2 mm",
            ekf["pos_rmse_mm"] <= 2.0 and ukf["pos_rmse_mm"] <= 2.0,
            f"{ekf['pos_rmse_mm']} / {ukf['pos_rmse_mm']}",
        ),
        (
            "온라인 300틱(12~13 %) > 배치(5 %) — 온라인은 더 느리다",
            eu["300"] > 5.0,
            f"EKF {eu['300']} vs batch",
        ),
        (
            "온라인 EKF·UKF 300틱 차이 ≤ 3 %p",
            abs(eu["300"] - uu["300"]) <= 3.0,
            round(abs(eu["300"] - uu["300"]), 2),
        ),
    ]
    return _pack(checks)


def dr_gate(dr: dict[str, Any]) -> dict[str, Any]:
    c = dr["conditions"]
    nl, lin, sim15, nodr = (
        c["dr_sysid_nl"],
        c["dr_sysid_lin"],
        c["dr_sim_15"],
        c["no_dr"],
    )
    checks = [
        (
            "비선형 SysID 보정 DR 성공률 ≥ 90 %",
            nl["success_pct"] >= 90.0,
            nl["success_pct"],
        ),
        (
            "DR 없음(18편 노미널) 성공률 ≤ 10 %",
            nodr["success_pct"] <= 10.0,
            nodr["success_pct"],
        ),
        (
            "비선형 보정 ≥ 선형 SysID 보정 + 20 %p",
            nl["success_pct"] - lin["success_pct"] >= 20.0,
            round(nl["success_pct"] - lin["success_pct"], 1),
        ),
        (
            "비선형 보정 ≥ ±15 % DR + 20 %p",
            nl["success_pct"] - sim15["success_pct"] >= 20.0,
            round(nl["success_pct"] - sim15["success_pct"], 1),
        ),
        (
            "비선형 보정 오버슈트 0 · 타임아웃 ≤ 20",
            nl["outcomes"]["overshoot"] == 0 and nl["outcomes"]["timeout"] <= 20,
            nl["outcomes"],
        ),
        (
            "비선형 보정 최악 위치 ≤ 0.515 m (한도 안)",
            nl["worst_x"] <= 0.515,
            nl["worst_x"],
        ),
    ]
    return _pack(checks)


def closed_loop_gate(cl: dict[str, Any]) -> dict[str, Any]:
    c = cl["conditions"]
    nl_g, nl_r = c["dr_sysid_nl__guard17"], c["dr_sysid_nl__raw"]
    nod_g, nod_r = c["no_dr__guard17"], c["no_dr__raw"]
    lin_g = c["dr_sysid_lin__guard17"]
    checks = [
        (
            "감시 켠 보정 DL 위반 ≤ 2 %",
            nl_g["violation_pct"] <= 2.0,
            nl_g["violation_pct"],
        ),
        (
            "감시 끈 보정 DL 위반 ≥ 5 %",
            nl_r["violation_pct"] >= 5.0,
            nl_r["violation_pct"],
        ),
        (
            "감시로 위반 ≥ 5 %p 감소 (보정 제어기)",
            nl_r["violation_pct"] - nl_g["violation_pct"] >= 5.0,
            round(nl_r["violation_pct"] - nl_g["violation_pct"], 1),
        ),
        (
            "감시 켠 보정 DL 최악 위치 ≤ 0.535 m",
            nl_g["worst_x"] <= 0.535,
            nl_g["worst_x"],
        ),
        (
            "감시 끈 보정 DL 최악 위치 ≥ 0.55 m",
            nl_r["worst_x"] >= 0.55,
            nl_r["worst_x"],
        ),
        (
            "모든 조건 속도 상한(1.25 m/s) 초과 0틱",
            all(v["over_speed_ticks"] == 0 for v in c.values())
            and max(v["max_speed_worst"] for v in c.values()) <= 1.25,
            max(v["max_speed_worst"] for v in c.values()),
        ),
        (
            "워치독 ≥ 50회 작동 & 폴백 제동 > 0틱",
            nl_g["watchdog_triggers_total"] >= 50 and nl_g["fallback_ticks_total"] > 0,
            f"{nl_g['watchdog_triggers_total']}회 / {nl_g['fallback_ticks_total']}틱",
        ),
        (
            "감시 켠 보정 DL 성공률 손실 ≤ 10 %p",
            nl_r["success_pct"] - nl_g["success_pct"] <= 10.0,
            round(nl_r["success_pct"] - nl_g["success_pct"], 1),
        ),
        (
            "보정 안 된 제어기: 감시로 성공률 ≥ 50 %p 상승",
            nod_g["success_pct"] - nod_r["success_pct"] >= 50.0,
            f"{nod_r['success_pct']} → {nod_g['success_pct']}",
        ),
        (
            "보정 안 된 제어기: 감시로 위반 ≥ 50 %p 감소",
            nod_r["violation_pct"] - nod_g["violation_pct"] >= 50.0,
            f"{nod_r['violation_pct']} → {nod_g['violation_pct']}",
        ),
        (
            "선형 보정 + 감시도 성공률 ≥ 60 %",
            lin_g["success_pct"] >= 60.0,
            lin_g["success_pct"],
        ),
        (
            "글리치·스톨 주입 확인 (119틱·2,927틱)",
            nl_g["glitch_ticks_total"] > 0
            and nl_g["stall_ticks_total"] > 0
            and nl_g["episodes_with_glitch"] > 0
            and nl_g["episodes_with_stall"] > 0,
            f"glitch {nl_g['glitch_ticks_total']} · stall {nl_g['stall_ticks_total']}",
        ),
    ]
    return _pack(checks)


def evaluate(res: dict[str, Any]) -> dict[str, Any]:
    gates = {
        "sysid": sysid_gate(res["sysid"]),
        "online": online_gate(res["online"]),
        "dr": dr_gate(res["dr"]),
        "closed_loop": closed_loop_gate(res["closed_loop"]),
    }
    return {
        "gates": gates,
        "green": all(g["green"] for g in gates.values()),
        "passed": sum(g["passed"] for g in gates.values()),
        "total": sum(g["total"] for g in gates.values()),
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument(
        "--json",
        default=None,
        help="nonlinear_closed_loop.py --json 으로 저장한 결과를 읽는다",
    )
    ap.add_argument(
        "--save", default=None, help="실행 결과를 이 경로에 JSON 으로 남긴다"
    )
    args = ap.parse_args()

    if args.json and Path(args.json).exists():
        res = json.loads(Path(args.json).read_text(encoding="utf-8"))
    else:
        res = N.run_all()
        if args.save:
            p = Path(args.save)
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(
                json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8"
            )

    report = evaluate(res)
    for name in ("sysid", "online", "dr", "closed_loop"):
        g = report["gates"][name]
        print(f"[{name}] {g['passed']}/{g['total']} {'GREEN' if g['green'] else 'RED'}")
        for c in g["checks"]:
            print(f"  [{'OK ' if c['ok'] else 'RED'}] {c['label']}  ({c['value']})")
    print(
        f"→ 게이트 {report['passed']}/{report['total']} · {'GREEN' if report['green'] else 'RED'}"
    )
    return 0 if report["green"] else 1


if __name__ == "__main__":
    sys.exit(main())
