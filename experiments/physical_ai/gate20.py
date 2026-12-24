"""20편 게이트 — 감시 포함 DR · 파라미터 드리프트 · 온라인 감지 · 자동 재보정을 한 화면에.

  · 감시 문   — 19편 사후분포·정책 재현(65.0 % · 1.5 %) · 감시 비용 재현(−8 %p) ·
                감시 포함 DR 성공률 ≥ legacy+8 %p · 위반 ≤ 2 % · 최악 ≤ 0.535 m ·
                감시 없이 돌리면 위반 ≥ 5 % (감시는 한 몸) · 고장 주입 확인
  · 드리프트 문 — 마찰 1.25×·1.5×에서 성공률 하락 · 지연 +1·+2틱에서 성공률 하락·위반 증가 ·
                마모 1.6×에서 최악 위치 증가 · 합계 드리프트 성공률 ≤ 50 % · nominal ≥ 70 %
  · 감지 문   — 정상 60 에피소드(36,000틱)에서 EWMA·CUSUM·EKF 오탐 0 & 문턱 미달 ·
                네 드리프트 조건 EWMA·CUSUM 감지율 100 % · 중앙 지연 ≤ 50틱(EWMA)·≤ 60틱(CUSUM) ·
                EKF 파라미터는 마찰에서 100 %(μc +23 %), 마모·지연은 ≤ 50 %(상호 보완) ·
                지연 오프셋 탐색 4조건 10/10
  · 재보정 문 — SysID 재식별 오차(gap·μc ≤ 5 %, μs ≤ 8 %) · 센서 지연 2틱 유지 ·
                마찰·합계 드리프트 성공률 사전 대비 +20 %p · 마모 성공률 비감소 ·
                지연 드리프트 성공률 유지 & 위반 ≤ 3 % · 재보정 후 위반 ≤ 4 % ·
                평균 성공률 ≥ 사전 +10 %p · 최악 ≤ 0.58 m

    python3 experiments/physical_ai/gate20.py
    python3 experiments/physical_ai/gate20.py --json reports/physical-ai-day20/run.json
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

sys.dont_write_bytecode = True

try:  # 저장소 안에서 패키지로 불릴 때
    from experiments.physical_ai import guard_aware_drift as G
except ImportError:  # 워크스페이스에서 단독 실행할 때
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import guard_aware_drift as G  # type: ignore


def _pack(checks: list[tuple[str, bool, Any]]) -> dict[str, Any]:
    passed = sum(1 for _, ok, _ in checks if ok)
    return {
        "passed": passed,
        "total": len(checks),
        "green": passed == len(checks),
        "checks": [{"label": l, "ok": bool(ok), "value": v} for l, ok, v in checks],
    }


def guard_dr_gate(res: dict[str, Any]) -> dict[str, Any]:
    comm = res["commissioning"]
    g = res["guard_aware_dr"]
    c = g["conditions"]
    leg_raw, leg_g = c["legacy__raw"], c["legacy__guard17"]
    gd_raw, gd_g = c["guard_aware__raw"], c["guard_aware__guard17"]
    exp_th = [1.809805, 0.947106, 0.246969, 0.455637, 0.06649, 0.008081]
    exp_sd = [0.010878, 0.032611, 0.014838, 0.012318, 0.005235, 0.000315]
    same_post = (
        max(abs(a - b) for a, b in zip(comm["theta_hat"], exp_th)) < 1e-5
        and max(abs(a - b) for a, b in zip(comm["sd"], exp_sd)) < 1e-5
        and comm["delay"] == 2
    )
    checks = [
        (
            "커미셔닝 사후분포가 19편 run.json 과 일치 (θ̂·sd·지연 2틱)",
            same_post,
            [comm["theta_hat"], comm["sd"], comm["delay"]],
        ),
        (
            "19편 legacy 정책 재현 — 감시 켠 성공률 65.0 % · 위반 1.5 %",
            leg_g["success_pct"] == 65.0 and leg_g["violation_pct"] == 1.5,
            f"{leg_g['success_pct']} % / {leg_g['violation_pct']} %",
        ),
        (
            "19편 감시 비용 재현 — legacy 감시 없음 73.0 % → 켬 65.0 % (−8.0 %p)",
            leg_raw["success_pct"] == 73.0
            and round(leg_raw["success_pct"] - leg_g["success_pct"], 1) == 8.0,
            f"{leg_raw['success_pct']} → {leg_g['success_pct']} %",
        ),
        (
            "감시 포함 DR 성공률 ≥ legacy+8 %p",
            round(gd_g["success_pct"] - leg_g["success_pct"], 1) >= 8.0,
            f"{leg_g['success_pct']} → {gd_g['success_pct']} % (+{round(gd_g['success_pct'] - leg_g['success_pct'], 1)} %p)",
        ),
        (
            "감시 포함 DR 위반 ≤ 2 %",
            gd_g["violation_pct"] <= 2.0,
            gd_g["violation_pct"],
        ),
        ("감시 포함 DR 최악 위치 ≤ 0.535 m", gd_g["worst_x"] <= 0.535, gd_g["worst_x"]),
        (
            "감시 포함 DR 최악 위치 ≤ legacy guard 최악",
            gd_g["worst_x"] <= leg_g["worst_x"],
            f"{gd_g['worst_x']} ≤ {leg_g['worst_x']}",
        ),
        (
            "감시 포함 DR을 감시 없이 돌리면 위반 ≥ 5 % (감시와 한 몸)",
            gd_raw["violation_pct"] >= 5.0,
            gd_raw["violation_pct"],
        ),
        (
            "감시 포함 DR 정착 시간 중앙 ≤ legacy guard",
            (gd_g["median_settle_s"] or 9) <= (leg_g["median_settle_s"] or 0),
            f"{gd_g['median_settle_s']} vs {leg_g['median_settle_s']} s",
        ),
        (
            "고장 주입 확인 — 글리치·스톨 틱 > 0, 워치독 ≥ 50회",
            gd_g["glitch_ticks_total"] > 0
            and gd_g["stall_ticks_total"] > 0
            and gd_g["episodes_with_glitch"] > 0
            and gd_g["episodes_with_stall"] > 0
            and gd_g["watchdog_triggers_total"] >= 50,
            f"glitch {gd_g['glitch_ticks_total']} · stall {gd_g['stall_ticks_total']} · wd {gd_g['watchdog_triggers_total']}",
        ),
    ]
    return _pack(checks)


def drift_gate(res: dict[str, Any]) -> dict[str, Any]:
    lv = {s["name"]: s for s in res["drift_sweep"]["levels"]}
    nom, w16 = lv["nominal"], lv["wear1.6"]
    f125, f15 = lv["fric1.25"], lv["fric1.5"]
    d1, d2 = lv["delay+1"], lv["delay+2"]
    comb = lv["wear1.6+fric1.5"]
    checks = [
        ("nominal 성공률 ≥ 70 %", nom["success_pct"] >= 70.0, nom["success_pct"]),
        (
            "마찰 1.25× 성공률 ≤ nominal − 5 %p",
            f125["success_pct"] <= nom["success_pct"] - 5.0,
            f"{nom['success_pct']} → {f125['success_pct']} %",
        ),
        ("마찰 1.5× 성공률 ≤ 45 %", f15["success_pct"] <= 45.0, f15["success_pct"]),
        (
            "지연 +1틱 성공률 ≤ nominal − 5 %p",
            d1["success_pct"] <= nom["success_pct"] - 5.0,
            f"{nom['success_pct']} → {d1['success_pct']} %",
        ),
        (
            "지연 +2틱 위반 ≥ 5 % & > delay+1 위반",
            d2["violation_pct"] >= 5.0 and d2["violation_pct"] > d1["violation_pct"],
            f"{d1['violation_pct']} → {d2['violation_pct']} %",
        ),
        (
            "마모 1.6× 최악 위치 ≥ nominal + 0.03 m",
            w16["worst_x"] >= nom["worst_x"] + 0.03,
            f"{nom['worst_x']} → {w16['worst_x']} m",
        ),
        (
            "마모 1.6× 성공률 ≥ 70 % (성공률은 유지)",
            w16["success_pct"] >= 70.0,
            w16["success_pct"],
        ),
        (
            "합계(마모1.6+마찰1.5) 성공률 ≤ 50 %",
            comb["success_pct"] <= 50.0,
            comb["success_pct"],
        ),
    ]
    return _pack(checks)


def detection_gate(res: dict[str, Any]) -> dict[str, Any]:
    d = res["detection"]
    c = d["conditions"]
    th = d["thresholds"]
    nom = c["nominal"]
    drifts = [k for k in c if k != "nominal"]
    checks = [
        (
            "정상 60 에피소드(36,000틱) EWMA 오탐 0 & 최대 < 문턱",
            nom["ewma_false_alarms"] == 0
            and nom["max_ewma_max"] < th["ewma_threshold"],
            f"FA {nom['ewma_false_alarms']} · max {nom['max_ewma_max']} < {th['ewma_threshold']}",
        ),
        (
            "정상 CUSUM 오탐 0 & 최대 < 문턱",
            nom["cusum_false_alarms"] == 0
            and nom["max_cusum_max"] < th["cusum_threshold"],
            f"FA {nom['cusum_false_alarms']} · max {nom['max_cusum_max']} < {th['cusum_threshold']}",
        ),
        (
            "정상 EKF 파라미터 오탐 0 & 최대 < 10 %",
            nom["ekf_param_detect_pct"] == 0.0
            and nom["ekf_param_max_rel_pct_max"] < th["ekf_param_threshold_pct"],
            f"max {nom['ekf_param_max_rel_pct_max']} %",
        ),
        (
            "네 드리프트 조건 잔차 EWMA 감지율 100 %",
            all(c[k]["ewma_detect_pct"] == 100.0 for k in drifts),
            {k: c[k]["ewma_detect_pct"] for k in drifts},
        ),
        (
            "네 드리프트 조건 잔차 CUSUM 감지율 100 %",
            all(c[k]["cusum_detect_pct"] == 100.0 for k in drifts),
            {k: c[k]["cusum_detect_pct"] for k in drifts},
        ),
        (
            "EWMA 중앙 감지 지연 ≤ 50틱 (1.0 s)",
            max(c[k]["ewma_delay_median_ticks"] for k in drifts) <= 50.0,
            {k: c[k]["ewma_delay_median_ticks"] for k in drifts},
        ),
        (
            "CUSUM 중앙 감지 지연 ≤ 60틱 (1.2 s)",
            max(c[k]["cusum_delay_median_ticks"] for k in drifts) <= 60.0,
            {k: c[k]["cusum_delay_median_ticks"] for k in drifts},
        ),
        (
            "EKF 파라미터 변화 — 마찰 드리프트 100 % (μc 중앙 +20 % 이상)",
            c["fric1.5"]["ekf_param_detect_pct"] == 100.0
            and c["fric1.5"]["ekf_param_median_rel_pct"]["mu_c"] >= 20.0
            and c["wear1.6+fric1.5"]["ekf_param_detect_pct"] == 100.0,
            f"μc {c['fric1.5']['ekf_param_median_rel_pct']['mu_c']} % · 지연 {c['fric1.5']['ekf_param_delay_median_ticks']}틱",
        ),
        (
            "EKF 파라미터 변화는 마모·지연에서 ≤ 50 % (잔차 감지와 상호 보완)",
            c["wear1.6"]["ekf_param_detect_pct"] <= 50.0
            and c["delay+1"]["ekf_param_detect_pct"] <= 50.0,
            f"마모 {c['wear1.6']['ekf_param_detect_pct']} % · 지연 {c['delay+1']['ekf_param_detect_pct']} %",
        ),
        (
            "지연 오프셋 탐색 — 네 조건 모두 10/10 정확",
            all(
                res["delay_search"][k]["picks"][str(res["delay_search"][k]["expected"])]
                == 10
                for k in res["delay_search"]
            ),
            {k: v["picks"] for k, v in res["delay_search"].items()},
        ),
    ]
    return _pack(checks)


def recalibration_gate(res: dict[str, Any]) -> dict[str, Any]:
    rc = res["recalibration"]
    w, f, d, cf = rc["wear1.6"], rc["fric1.5"], rc["delay+1"], rc["wear1.6+fric1.5"]
    true_gap_wear = G.N.THETA_NL_TRUE[5] * 1.6
    true_muc_fric = G.N.THETA_NL_TRUE[2] * 1.5
    true_mus_fric = G.N.THETA_NL_TRUE[3] * 1.5
    true_gap_cf = G.N.THETA_NL_TRUE[5] * 1.6
    true_muc_cf = G.N.THETA_NL_TRUE[2] * 1.5

    def rel(a: float, b: float) -> float:
        return abs(a - b) / b * 100.0

    gap_wear_err = rel(w["sysid_retrigger"]["theta_hat"][5], true_gap_wear)
    muc_fric_err = rel(f["sysid_retrigger"]["theta_hat"][2], true_muc_fric)
    mus_fric_err = rel(f["sysid_retrigger"]["theta_hat"][3], true_mus_fric)
    gap_cf_err = rel(cf["sysid_retrigger"]["theta_hat"][5], true_gap_cf)
    muc_cf_err = rel(cf["sysid_retrigger"]["theta_hat"][2], true_muc_cf)
    hdr = [w, f, d, cf]
    after_succ = [x["after"]["success_pct"] for x in hdr]
    before_succ = [x["before"]["success_pct"] for x in hdr]
    after_viol = [x["after"]["violation_pct"] for x in hdr]
    after_worst = [x["after"]["worst_x"] for x in hdr]
    avg_before = sum(before_succ) / 4.0
    avg_after = sum(after_succ) / 4.0
    checks = [
        (
            "SysID 재식별 — 마모 gap 오차 ≤ 5 %",
            gap_wear_err <= 5.0,
            f"{gap_wear_err:.2f} %",
        ),
        (
            "SysID 재식별 — 마찰 μc ≤ 5 % · μs ≤ 8 %",
            muc_fric_err <= 5.0 and mus_fric_err <= 8.0,
            f"μc {muc_fric_err:.2f} % · μs {mus_fric_err:.2f} %",
        ),
        (
            "SysID 재식별 — 합계 gap ≤ 5 % · μc ≤ 5 %",
            gap_cf_err <= 5.0 and muc_cf_err <= 5.0,
            f"gap {gap_cf_err:.2f} % · μc {muc_cf_err:.2f} %",
        ),
        (
            "SysID 재식별 — 센서(관측) 지연 2틱 선택 유지",
            all(x["sysid_retrigger"]["sensor_delay_pick"] == 2 for x in hdr),
            [x["sysid_retrigger"]["sensor_delay_pick"] for x in hdr],
        ),
        (
            "지연 드리프트만 e_hat=1, 나머지는 e_hat=0",
            d["delay_offset"] == 1
            and w["delay_offset"] == 0
            and f["delay_offset"] == 0
            and cf["delay_offset"] == 0,
            {k: v["delay_offset"] for k, v in rc.items()},
        ),
        (
            "마찰 드리프트 재보정 후 성공률 ≥ 사전 + 20 %p",
            f["after"]["success_pct"] >= f["before"]["success_pct"] + 20.0,
            f"{f['before']['success_pct']} → {f['after']['success_pct']} % (+{round(f['after']['success_pct'] - f['before']['success_pct'], 1)} %p)",
        ),
        (
            "합계 드리프트 재보정 후 성공률 ≥ 사전 + 20 %p",
            cf["after"]["success_pct"] >= cf["before"]["success_pct"] + 20.0,
            f"{cf['before']['success_pct']} → {cf['after']['success_pct']} % (+{round(cf['after']['success_pct'] - cf['before']['success_pct'], 1)} %p)",
        ),
        (
            "마모 드리프트 재보정 후 성공률 ≥ 사전",
            w["after"]["success_pct"] >= w["before"]["success_pct"],
            f"{w['before']['success_pct']} → {w['after']['success_pct']} %",
        ),
        (
            "지연 드리프트 재보정 후 성공률 ≥ 사전 − 1 %p & 위반 ≤ 3 % (감시 지연 여유 6틱)",
            d["after"]["success_pct"] >= d["before"]["success_pct"] - 1.0
            and d["after"]["violation_pct"] <= 3.0,
            f"성공 {d['before']['success_pct']} → {d['after']['success_pct']} % · 위반 {d['before']['violation_pct']} → {d['after']['violation_pct']} %",
        ),
        ("재보정 후 네 조건 모두 위반율 ≤ 4 %", max(after_viol) <= 4.0, after_viol),
        (
            "재보정 후 네 조건 평균 성공률 ≥ 사전 + 10 %p",
            avg_after >= avg_before + 10.0,
            f"{avg_before:.1f} → {avg_after:.1f} % (+{avg_after - avg_before:.1f} %p)",
        ),
        ("재보정 후 최악 위치 ≤ 0.58 m", max(after_worst) <= 0.58, after_worst),
    ]
    return _pack(checks)


def evaluate(res: dict[str, Any]) -> dict[str, Any]:
    gates = {
        "guard_dr": guard_dr_gate(res),
        "drift": drift_gate(res),
        "detection": detection_gate(res),
        "recalibration": recalibration_gate(res),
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
        help="guard_aware_drift.py --json 으로 저장한 결과를 읽는다",
    )
    ap.add_argument(
        "--save", default=None, help="실행 결과를 이 경로에 JSON 으로 남긴다"
    )
    args = ap.parse_args()

    if args.json and Path(args.json).exists():
        res = json.loads(Path(args.json).read_text(encoding="utf-8"))
    else:
        res = G.run_all()
        if args.save:
            p = Path(args.save)
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(
                json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8"
            )

    report = evaluate(res)
    for name in ("guard_dr", "drift", "detection", "recalibration"):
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
