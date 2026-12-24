"""22편 게이트 — Embodied Reasoning 교차 검증 · 단측 상단 신뢰한도 chance constraint 한 화면에.

  · simulator         — 환경 · 과제 상수 · 6 시나리오 × 5000 에피소드 · 참 위반율 · 여섯 위반 모드 ·
                        가드밴드 g=1.0 = 오라클 단독 · 오라클 거짓 거부 ≤ 1 %
  · cross_check       — 판단기 단독(경계 수치 실패를 놓침) · 오라클 단독(의미 실패를 못 봄) ·
                        교차 검증(둘 다) 이 모든 시나리오에서 단독보다 낮음 ·
                        교차 검증 채택 위반율 S0~S2 ≤ 1.0 % < S3~S5 · 가림의 낙관 편향 ·
                        모드별 탐지율(offset 은 오라클 · wrong_item 은 판단기)
  · confidence_bounds — Clopper-Pearson 0건 299 (298은 1.0002 %) · #21 의 0/64 = 4.573 % · 0/256 = 1.1634 % ·
                        n_min by 예산×신뢰(CP vs Wilson) · 관측 k 건별 n_min · n=299 의 상단한도 ·
                        정확 커버리지 최소(CP 95.003 % vs Wilson 93.594 %)
  · audit_gate        — 규칙 4개(NAIVE_100 · WILSON_268 · CP_299 · CP_473_k1) 의 예산 통과 확률(α) ·
                        통과 곡선 단조 · 조기 중단 기대 감사 건수 · 시나리오별 기대 검거 ·
                        전체 표본 CP 상단한도 판정(S0~S2 통과 · S3~S5 불합격)
  · guard_band        — 오라클 임계값을 조이는 가드밴드(1.00→0.80): false pass 비증가 · false reject 증가 ·
                        교차 검증 0.88 → 0.56 % · 그래도 의미 실패 몫(≈6.5 %)은 남는다

    python3 experiments/physical_ai/gate22.py --json reports/physical-ai-day22/run.json
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Callable

sys.dont_write_bytecode = True

_ROOT = Path(__file__).resolve().parents[2]
try:  # 저장소 안에서 패키지로 불릴 때
    from experiments.physical_ai import er_oracle_gate as E
except ImportError:  # 스크립트로 직접 실행할 때 — 저장소 루트를 sys.path 에 넣는다
    if str(_ROOT) not in sys.path:
        sys.path.insert(0, str(_ROOT))
    from experiments.physical_ai import er_oracle_gate as E  # type: ignore


def _pack(checks: list[tuple[str, bool, Any]]) -> dict[str, Any]:
    passed = sum(1 for _, ok, _ in checks if ok)
    return {
        "passed": passed,
        "total": len(checks),
        "green": passed == len(checks),
        "checks": [{"label": l, "ok": bool(ok), "value": v} for l, ok, v in checks],
    }


def simulator_gate(res: dict[str, Any]) -> dict[str, Any]:
    sc = res["scenarios"]
    env = res["env"]
    task = res["constants"]["task"]
    total_eps = sum(s["episodes"] for s in sc.values())
    pm = res["pooled_by_mode"]
    gb_match = all(
        sc[sid]["guard_band"]["1.00"]["false_pass_n"]
        == sc[sid]["oracle"]["accepted_violations"]
        and sc[sid]["guard_band"]["1.00"]["false_reject_n"]
        == round(
            sc[sid]["oracle"]["false_reject_pct"]
            * (sc[sid]["episodes"] - sc[sid]["true_violations"])
            / 100.0
        )
        for sid in E.SCENARIO_IDS
    )
    max_oracle_fr = max(sc[sid]["oracle"]["false_reject_pct"] for sid in E.SCENARIO_IDS)
    checks = [
        (
            "환경 기록 — Linux x86_64 · CPython 3.12.x · numpy",
            env["machine"] == "x86_64"
            and env["python"].startswith("3.12.")
            and "Linux" in env["platform"],
            f"{env['platform']} · CPython {env['python']} · numpy {env['numpy']}",
        ),
        (
            "과제 상수 — 위치 4 mm · 자세 3° · 디바운스 3틱 · 정지 창 5틱 · 속도 0.02 m/s · 손 여유 30 mm",
            task["tol_x_mm"] == 4.0
            and task["tol_yaw_deg"] == 3.0
            and task["debounce_ticks"] == 3
            and task["settle_ticks"] == 5
            and task["vel_eps_m_s"] == 0.02
            and task["release_clear_mm"] == 30.0,
            f"tol {task['tol_x_mm']} mm · {task['tol_yaw_deg']}° · D={task['debounce_ticks']} · "
            f"settle={task['settle_ticks']} · v_eps={task['vel_eps_m_s']}",
        ),
        (
            "표본 — 6 시나리오 × 5000 = 30,000 에피소드 (고정 시드)",
            len(sc) == 6
            and total_eps == 30000
            and all(s["episodes"] == 5000 for s in sc.values()),
            f"{len(sc)} 시나리오 · {total_eps} 에피소드",
        ),
        (
            "참 위반율 — S0 ≤ 5 % · S1/S4 8~15 % · S2/S3/S5 25~35 %",
            sc["S0_nominal"]["true_violation_pct"] <= 5.0
            and 8.0 <= sc["S1_tight"]["true_violation_pct"] <= 15.0
            and 8.0 <= sc["S4_occluded"]["true_violation_pct"] <= 15.0
            and all(
                25.0 <= sc[k]["true_violation_pct"] <= 35.0
                for k in ("S2_slip", "S3_release", "S5_mixed")
            ),
            {k: sc[k]["true_violation_pct"] for k in E.SCENARIO_IDS},
        ),
        (
            "위반 모드 여섯 가지가 합산에서 모두 나타난다 (offset · yaw · jam · no_release · still_sliding · wrong_item)",
            all(pm[m]["episodes"] > 0 for m in E.VIOLATION_MODES),
            {m: pm[m]["episodes"] for m in E.VIOLATION_MODES},
        ),
        (
            "가드밴드 g=1.00 이 오라클 단독 판정과 건수까지 일치한다",
            gb_match,
            "false_pass_n = oracle.accepted_violations · false_reject_n 일치",
        ),
        (
            "오라클 단독의 거짓 거부(참 성공 거부) — 전 시나리오 ≤ 1.0 %",
            max_oracle_fr <= 1.0,
            {k: sc[k]["oracle"]["false_reject_pct"] for k in E.SCENARIO_IDS},
        ),
    ]
    return _pack(checks)


def cross_check_gate(res: dict[str, Any]) -> dict[str, Any]:
    sc = res["scenarios"]
    pm = res["pooled_by_mode"]
    j = {k: sc[k]["judge"]["accepted_violation_pct"] for k in E.SCENARIO_IDS}
    o = {k: sc[k]["oracle"]["accepted_violation_pct"] for k in E.SCENARIO_IDS}
    c = {k: sc[k]["cross"]["accepted_violation_pct"] for k in E.SCENARIO_IDS}
    cfr = {k: sc[k]["cross"]["false_reject_pct"] for k in E.SCENARIO_IDS}
    checks = [
        (
            "판단기 단독 — S1~S5 채택 위반율 1.0 % 초과 · S0 만 1.0 % 미만",
            all(
                j[k] > 1.0
                for k in (
                    "S1_tight",
                    "S2_slip",
                    "S3_release",
                    "S4_occluded",
                    "S5_mixed",
                )
            )
            and j["S0_nominal"] < 1.0,
            j,
        ),
        (
            "판단기 단독 최악 채택 위반율 ≥ 20 % (S5 21.46 % · S2 20.74 %)",
            max(j.values()) >= 20.0,
            f"최악 {max(j.values())} % ({max(j, key=j.get)})",
        ),
        (
            "오라클 단독 — S1~S5 채택 위반율 1.0 % 초과 (의미 실패 wrong_item 을 못 본다)",
            all(
                o[k] > 1.0
                for k in (
                    "S1_tight",
                    "S2_slip",
                    "S3_release",
                    "S4_occluded",
                    "S5_mixed",
                )
            ),
            o,
        ),
        (
            "교차 검증(AND) 채택 위반율 < 판단기 단독 — 여섯 시나리오 모두",
            all(c[k] < j[k] for k in E.SCENARIO_IDS),
            c,
        ),
        (
            "교차 검증(AND) 채택 위반율 < 오라클 단독 — 여섯 시나리오 모두",
            all(c[k] < o[k] for k in E.SCENARIO_IDS),
            c,
        ),
        (
            "교차 검증 1.0 % 이하 — S0 0.04 % · S1 0.73 % · S2 0.67 %",
            all(c[k] <= 1.0 for k in ("S0_nominal", "S1_tight", "S2_slip")),
            c,
        ),
        (
            "교차 검증 1.0 % 초과 — S3 1.18 % · S4 1.08 % · S5 1.89 % (게이트가 막아야 한다)",
            all(c[k] > 1.0 for k in ("S3_release", "S4_occluded", "S5_mixed")),
            c,
        ),
        (
            "카메라 가림(S4) 판단기 거짓 성공 P(완료 | 위반) ≥ 70 % — S1(61.62 %)보다 크다",
            sc["S4_occluded"]["judge"]["false_success_pct"] >= 70.0
            and sc["S4_occluded"]["judge"]["false_success_pct"]
            > sc["S1_tight"]["judge"]["false_success_pct"],
            f"S4 {sc['S4_occluded']['judge']['false_success_pct']} % vs S1 {sc['S1_tight']['judge']['false_success_pct']} %",
        ),
        (
            "교차 검증 거짓 거부(참 성공 거부) — 전 시나리오 3~8 % (이중 확인의 대가)",
            all(3.0 <= cfr[k] <= 8.0 for k in E.SCENARIO_IDS),
            cfr,
        ),
        (
            "모드별 pooled — offset 은 판단기 44.61 % < 오라클 97.39 %, wrong_item 은 오라클 25.0 % < 판단기 67.05 %",
            pm["offset"]["judge_detect_pct"] < pm["offset"]["oracle_detect_pct"]
            and pm["wrong_item"]["oracle_detect_pct"]
            < pm["wrong_item"]["judge_detect_pct"],
            f"offset 판단기 {pm['offset']['judge_detect_pct']} / 오라클 {pm['offset']['oracle_detect_pct']} · "
            f"wrong_item 오라클 {pm['wrong_item']['oracle_detect_pct']} / 판단기 {pm['wrong_item']['judge_detect_pct']}",
        ),
        (
            "교차 검증 pooled 탐지율 — still_sliding·jam·no_release 100 % · offset 97.72 % · wrong_item 76.14 %",
            pm["still_sliding"]["cross_detect_pct"] == 100.0
            and pm["jam"]["cross_detect_pct"] == 100.0
            and pm["no_release"]["cross_detect_pct"] == 100.0
            and pm["offset"]["cross_detect_pct"] >= 97.0
            and pm["wrong_item"]["cross_detect_pct"] >= 75.0,
            {m: pm[m]["cross_detect_pct"] for m in E.VIOLATION_MODES},
        ),
    ]
    return _pack(checks)


def confidence_bounds_gate(res: dict[str, Any]) -> dict[str, Any]:
    b = res["bounds"]
    z = b["zero_upper_pct"]
    nz = b["n_min_zero"]
    nk = b["n_min_by_k"]
    u299 = b["upper_at_299_pct"]
    cov = b["coverage_min"]
    cp_k = [nk["cp"][str(k)] for k in range(7)]
    cp_299 = [u299["cp"][str(k)] for k in range(6)]
    checks = [
        (
            "Clopper-Pearson 0건 — 1 − 0.05^(1/n): n=299 0.9969 % ≤ 1.0 % < n=298 1.0002 %",
            z["299"] <= 1.0 < z["298"] and z["299"] == 0.9969 and z["298"] == 1.0002,
            f"299 → {z['299']} % · 298 → {z['298']} %",
        ),
        (
            "#21 의 표본 크기: 0/64 상단한도 4.573 % · 0/256 1.1634 % — 둘 다 1.0 % 예산 초과",
            z["64"] == 4.573
            and z["256"] == 1.1634
            and z["64"] > 1.0
            and z["256"] > 1.0,
            f"64 → {z['64']} % · 256 → {z['256']} %",
        ),
        (
            "n_min(0건 · 예산 1.0 %) CP — 90 % 230 · 95 % 299 · 99 % 459",
            nz["0.010"]["90"]["cp"] == 230
            and nz["0.010"]["95"]["cp"] == 299
            and nz["0.010"]["99"]["cp"] == 459,
            {c: nz["0.010"][c]["cp"] for c in ("90", "95", "99")},
        ),
        (
            "n_min(0건 · 예산 1.0 %) Wilson — 90 % 163 · 95 % 268 · 99 % 536",
            nz["0.010"]["90"]["wilson"] == 163
            and nz["0.010"]["95"]["wilson"] == 268
            and nz["0.010"]["99"]["wilson"] == 536,
            {c: nz["0.010"][c]["wilson"] for c in ("90", "95", "99")},
        ),
        (
            "Wilson 은 95 % 에서 모자라게(268 < 299) · 99 % 에서 과하게(536 > 459) 잡는다",
            nz["0.010"]["95"]["wilson"] < nz["0.010"]["95"]["cp"]
            and nz["0.010"]["99"]["wilson"] > nz["0.010"]["99"]["cp"],
            f"95 % {nz['0.010']['95']['wilson']} vs {nz['0.010']['95']['cp']} · "
            f"99 % {nz['0.010']['99']['wilson']} vs {nz['0.010']['99']['cp']}",
        ),
        (
            "관측 위반 k=0..6 → n_min CP [299, 473, 628, 773, 913, 1049, 1182] (단조 증가)",
            cp_k == [299, 473, 628, 773, 913, 1049, 1182],
            cp_k,
        ),
        (
            "n=299 상단한도 — k=0 0.9969 % · k=1 1.5767 % · k=2 2.0905 % (단조 증가)",
            cp_299[:3] == [0.9969, 1.5767, 2.0905] and cp_299 == sorted(cp_299),
            cp_299,
        ),
        (
            "정확 이항 커버리지 최소 — CP n=299 95.003 % ≥ 95 % · Wilson n=268 93.594 % < 95 %",
            cov["cp_299"]["min_coverage_pct"] >= 95.0
            and cov["wilson_268"]["min_coverage_pct"] < 95.0,
            f"CP {cov['cp_299']['min_coverage_pct']} % ({cov['cp_299']['at_p_pct']} %) · "
            f"Wilson {cov['wilson_268']['min_coverage_pct']} % ({cov['wilson_268']['at_p_pct']} %)",
        ),
        (
            "예산·신뢰 격자 — 2 %/95 % CP 149 · 5 %/95 % CP 59 · 0.5 %/95 % CP 598",
            nz["0.020"]["95"]["cp"] == 149
            and nz["0.050"]["95"]["cp"] == 59
            and nz["0.005"]["95"]["cp"] == 598,
            {
                "0.020": nz["0.020"]["95"]["cp"],
                "0.050": nz["0.050"]["95"]["cp"],
                "0.005": nz["0.005"]["95"]["cp"],
            },
        ),
    ]
    return _pack(checks)


def audit_gate(res: dict[str, Any]) -> dict[str, Any]:
    a = res["audit_gate"]
    rules = a["rules"]
    atb = a["accept_at_budget_pct"]
    curves = a["accept_prob_pct"]
    exp = a["expected_audits_early_stop"]
    ps = a["per_scenario"]
    mono = all(
        all(c[i] >= c[i + 1] - 1e-9 for i in range(len(c) - 1)) for c in curves.values()
    )
    fs = {k: ps[k]["full_sample_cp_bound"] for k in E.SCENARIO_IDS}
    checks = [
        (
            "NAIVE_100(0/100 통과) — 예산 p=1.0 % 에서 통과 확률 36.603 % (α ≫ 5 %)",
            atb["NAIVE_100"] == 36.603,
            f"{atb['NAIVE_100']} %",
        ),
        (
            "WILSON_268 — 예산에서 통과 확률 6.764 % > 5 % (명목 95 % 가 안 지켜진다)",
            atb["WILSON_268"] == 6.764 and atb["WILSON_268"] > 5.0,
            f"{atb['WILSON_268']} %",
        ),
        (
            "CP_299 — n=299 · k_max=0 · 예산에서 통과 확률 4.954 % ≤ 5 %",
            rules["CP_299"]["n"] == 299
            and rules["CP_299"]["k_max"] == 0
            and atb["CP_299"] <= 5.0,
            f"n {rules['CP_299']['n']} · k≤{rules['CP_299']['k_max']} · {atb['CP_299']} %",
        ),
        (
            "CP_473_k1 — n=473 · k_max=1 · 예산에서 통과 확률 4.98 % ≤ 5 % (1건 허용 규칙)",
            rules["CP_473_k1"]["n"] == 473
            and rules["CP_473_k1"]["k_max"] == 1
            and atb["CP_473_k1"] <= 5.0,
            f"n {rules['CP_473_k1']['n']} · k≤{rules['CP_473_k1']['k_max']} · {atb['CP_473_k1']} %",
        ),
        (
            "통과 확률 곡선 — 모든 규칙에서 p 에 대해 단조 감소",
            mono,
            {k: [v[0], v[-1]] for k, v in curves.items()},
        ),
        (
            "조기 중단 기대 감사 건수 CP_299 — p=0 → 299.0 · p=1.0 % → 95.0 · p=2.0 % → 49.9",
            exp["CP_299"][0] == 299.0
            and exp["CP_299"][6] == 95.0
            and exp["CP_299"][9] == 49.9,
            {
                p: exp["CP_299"][i]
                for i, p in enumerate(a["p_grid"])
                if p in (0.0, 0.01, 0.02)
            },
        ),
        (
            "시나리오별 판단기 위임 감사 기대 검거 — S1~S5 첫 위반까지 ≤ 13 건 (4.66~12.85) · S0 135.14",
            max(
                ps[k]["judge_expected_audits_to_first"]
                for k in (
                    "S1_tight",
                    "S2_slip",
                    "S3_release",
                    "S4_occluded",
                    "S5_mixed",
                )
            )
            <= 13.0
            and ps["S0_nominal"]["judge_expected_audits_to_first"] == 135.14,
            {k: ps[k]["judge_expected_audits_to_first"] for k in E.SCENARIO_IDS},
        ),
        (
            "교차 검증 299 청정 감사 확률 — S0 88.7 % · S3 2.87 % · S5 0.33 %",
            ps["S0_nominal"]["cross_p_clean_in_299_pct"] == 88.7254
            and ps["S3_release"]["cross_p_clean_in_299_pct"] == 2.8748
            and ps["S5_mixed"]["cross_p_clean_in_299_pct"] == 0.3329,
            {k: ps[k]["cross_p_clean_in_299_pct"] for k in E.SCENARIO_IDS},
        ),
        (
            "전체 표본 CP 상단한도 — 교차 검증 S0~S2 통과(0.134·0.983·0.959 %) · S3~S5 불합격(1.523·1.384·2.328 %)",
            all(
                fs[k]["cross"]["passes_budget"]
                for k in ("S0_nominal", "S1_tight", "S2_slip")
            )
            and all(
                not fs[k]["cross"]["passes_budget"]
                for k in ("S3_release", "S4_occluded", "S5_mixed")
            ),
            {k: fs[k]["cross"]["upper_pct"] for k in E.SCENARIO_IDS},
        ),
        (
            "전체 표본 CP 상단한도 — 판단기 단독은 S0(0.977 %)만 통과 · 오라클 단독은 전부 불합격",
            fs["S0_nominal"]["judge"]["passes_budget"]
            and not any(
                fs[k]["judge"]["passes_budget"]
                for k in (
                    "S1_tight",
                    "S2_slip",
                    "S3_release",
                    "S4_occluded",
                    "S5_mixed",
                )
            )
            and all(not fs[k]["oracle"]["passes_budget"] for k in E.SCENARIO_IDS),
            {
                k: f"{fs[k]['judge']['upper_pct']}/{fs[k]['oracle']['upper_pct']}"
                for k in E.SCENARIO_IDS
            },
        ),
    ]
    return _pack(checks)


def guard_band_gate(res: dict[str, Any]) -> dict[str, Any]:
    pf = res["guard_band_pooled"]["per_factor"]
    keys = [f"{g:.2f}" for g in E.GUARD_BAND_FACTORS]
    fp = [pf[k]["false_pass_pct"] for k in keys]
    fr = [pf[k]["false_reject_pct"] for k in keys]
    cv = [pf[k]["cross_accepted_violation_pct"] for k in keys]
    checks = [
        (
            "가드밴드 pooled false pass 비증가 — 8.28 → 7.10 → 6.74 → 6.64 → 6.52 %",
            fp == sorted(fp, reverse=True) and fp[0] == 8.28 and fp[-1] == 6.52,
            fp,
        ),
        (
            "가드밴드 pooled false reject 증가 — 0.53 → 1.18 → 2.28 → 3.44 → 4.91 %",
            fr == sorted(fr) and fr[0] == 0.53 and fr[-1] == 4.91,
            fr,
        ),
        (
            "가드밴드 g=0.90 — 교차 검증 채택 위반 0.56 % < g=1.00 0.88 %",
            pf["0.90"]["cross_accepted_violation_pct"]
            < pf["1.00"]["cross_accepted_violation_pct"],
            f"{pf['1.00']['cross_accepted_violation_pct']} → {pf['0.90']['cross_accepted_violation_pct']} %",
        ),
        (
            "가드밴드로도 의미 실패(wrong_item) 몫은 남는다 — g=0.80 pooled false pass ≥ 6 %",
            fp[-1] >= 6.0,
            f"{fp[-1]} %",
        ),
    ]
    return _pack(checks)


def evaluate(res: dict[str, Any]) -> dict[str, Any]:
    gates = {
        "simulator": simulator_gate(res),
        "cross_check": cross_check_gate(res),
        "confidence_bounds": confidence_bounds_gate(res),
        "audit_gate": audit_gate(res),
        "guard_band": guard_band_gate(res),
    }
    return {
        "gates": gates,
        "green": all(g["green"] for g in gates.values()),
        "passed": sum(g["passed"] for g in gates.values()),
        "total": sum(g["total"] for g in gates.values()),
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--json", default=None, help="er_oracle_gate.py --json 결과 경로")
    ap.add_argument("--out", default=None, help="게이트 결과 JSON 을 남길 경로")
    args = ap.parse_args()
    p = (
        Path(args.json)
        if args.json
        else _ROOT / "reports" / "physical-ai-day22" / "run.json"
    )
    res = json.loads(p.read_text(encoding="utf-8"))
    report = evaluate(res)
    for name in (
        "simulator",
        "cross_check",
        "confidence_bounds",
        "audit_gate",
        "guard_band",
    ):
        g = report["gates"][name]
        print(f"[{name}] {g['passed']}/{g['total']} {'GREEN' if g['green'] else 'RED'}")
        for c in g["checks"]:
            print(f"  [{'OK ' if c['ok'] else 'RED'}] {c['label']}  ({c['value']})")
    print(
        f"→ 게이트 {report['passed']}/{report['total']} · {'GREEN' if report['green'] else 'RED'}"
    )
    if args.out:
        q = Path(args.out)
        q.parent.mkdir(parents=True, exist_ok=True)
        q.write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    return 0 if report["green"] else 1


if __name__ == "__main__":
    sys.exit(main())
