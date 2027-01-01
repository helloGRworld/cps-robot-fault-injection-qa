"""무선 FW QA #36 게이트 — 늦은 열람 무이득 정지(futility stop).

``futility_stop.run()`` 의 몬테카를로 결과(9개 시나리오 × 30,000회, 고정 시드)로
#18~#33 의 여덟 기준을 열일곱 규칙으로 채점하고, 이번 편이 주장한 수치 계약을
함께 확인한다.

  · i.i.d. 기준 셋  — α edge(G1) · α norm(G0) · miss 급성(B1)
  · 비정상 다섯 — α drift(G2) · α burst(G3) · miss 점진(B4) ·
    오귀인(B3) · savings

주 규칙 17개: #35 의 12개 그대로 + 새 규칙 다섯
  EB_X_ACDGLRS_AR_RA_RM_FS        — #35 RM + 늦은 열람 무이득 정지(열람 6, γ=1.0, λ=1.0)
  EB_X_ACDGLRS_AR_RA_RM_FS_L56    — 무이득 정지 열람 5(γ=0.5) ~ 6(γ=1.0)
  EB_X_ACDGLRS_AR_RA_RM_FS_KD2    — 무이득 정지 + KD2 이른 앵커(열람 ≤6) [#36 추천]
  EB_X_ACDGLRS_AR_RA_RM_KD2       — KD2 이른 앵커(열람 ≤6) 단독
  EB_X_ACDGLRS_AR_RA_RM_KD2_U3    — KD2 이른 앵커(열람 ≤3) 단독
참고 행(합산 제외): #35 참고 9개 + FS_SL000 · FS_SL050 · FS_AVG · FS_G080 ·
                    FS_POC · FS_KD2_U3 · POC_U3

    python3 experiments/wireless/day36/gate36.py \\
        --from-json reports/wireless-day36/run.json \\
        --json reports/wireless-day36/gate.json \\
        --txt reports/wireless-day36/gate-run.txt
    python3 experiments/wireless/day36/gate36.py \\
        --from-json reports/wireless-day36/run.json \\
        --method EB_X_ACDGLRS_AR_RA_RM_FS_KD2
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[3]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

try:  # 패키지로 불릴 때
    from experiments.wireless.day35 import gate35 as G35  # type: ignore
    from experiments.wireless.day36 import futility_stop as D36  # type: ignore
except ImportError:  # 스크립트로 직접 실행할 때
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import futility_stop as D36  # type: ignore

CRITERIA = G35.CRITERIA
CRIT_KEYS = G35.CRIT_KEYS
IID_KEYS = G35.IID_KEYS
NONSTATIONARY_KEYS = G35.NONSTATIONARY_KEYS
SCN_SHORT = G35.SCN_SHORT
RECOMMENDED = ("EB_X_ACDGLRS_AR_RA_RM_FS_KD2",)  # #36 추천 — 첫 8/8
STANDING = ("EB_X_ACDGLRS_AR_RA_RM",)  # #35 7/8 — 유지
NEW_RULES = D36.NEW_MAIN


def _g(rep: dict, scn: str, m: str) -> dict:
    return rep["grid"][scn]["methods"][m]


def metrics_for(rep: dict, m: str) -> dict:
    """한 규칙의 여덟 기준 측정값."""
    return dict(
        alpha_edge=_g(rep, "G1", m)["p_block"],
        alpha_norm=_g(rep, "G0", m)["p_block"],
        miss_acute=_g(rep, "B1", m)["miss_pct"],
        alpha_drift=_g(rep, "G2", m)["p_block"],
        alpha_burst=_g(rep, "G3", m)["p_block"],
        miss_ramp=_g(rep, "B4", m)["miss_pct"],
        misattrib=_g(rep, "B3", m)["wrong_reason"],
        savings=rep["reliability"][m]["savings"],
    )


def _score_row(rep: dict, m: str) -> dict:
    met = metrics_for(rep, m)
    checks = []
    for key, short, direction, limit, unit, group, desc in CRITERIA:
        raw = met[key]
        disp = round(raw, 1)
        ok = (disp <= limit + 1e-9) if direction == "le" else (disp >= limit - 1e-9)
        checks.append(
            dict(
                key=key,
                label=short,
                direction=direction,
                limit=limit,
                unit=unit,
                group=group,
                desc=desc,
                value=disp,
                raw=round(raw, 3),
                ok=bool(ok),
            )
        )
    return dict(
        method=m,
        label=D36.METHOD_LABELS[m],
        error=D36.METHOD_ERROR[m],
        metrics=met,
        checks=checks,
        passed=sum(1 for c in checks if c["ok"]),
        total=len(checks),
        red=[c["key"] for c in checks if not c["ok"]],
        iid_passed=sum(1 for c in checks if c["ok"] and c["group"] == "iid"),
        nonstationary_passed=sum(
            1 for c in checks if c["ok"] and c["group"] == "nonstationary"
        ),
    )


def evaluate(rep: dict) -> dict:
    rows = {m: _score_row(rep, m) for m in D36.METHODS}
    extra_rows = {m: _score_row(rep, m) for m in D36.EXTRA_METHODS}
    green = [m for m in D36.METHODS if rows[m]["passed"] == rows[m]["total"]]
    extra_green = [
        m
        for m in D36.EXTRA_METHODS
        if extra_rows[m]["passed"] == extra_rows[m]["total"]
    ]
    return dict(
        criteria=[
            dict(key=k, label=sh, direction=d, limit=lim, unit=u, group=gr, desc=desc)
            for k, sh, d, lim, u, gr, desc in CRITERIA
        ],
        rows=rows,
        extra_rows=extra_rows,
        green=green,
        extra_green=extra_green,
        total_cells=len(D36.METHODS) * len(CRITERIA),
        green_cells=sum(rows[m]["passed"] for m in D36.METHODS),
        green_iid=sum(rows[m]["iid_passed"] for m in D36.METHODS),
        total_iid=len(D36.METHODS) * len(IID_KEYS),
        green_nonstationary=sum(rows[m]["nonstationary_passed"] for m in D36.METHODS),
        total_nonstationary=len(D36.METHODS) * len(NONSTATIONARY_KEYS),
    )


def _pct(rep: dict, scn: str, m: str) -> float:
    g = _g(rep, scn, m)
    return float(g["p_block"] if rep["grid"][scn]["good"] else g["power_any"])


def _drift(rep: dict, sigma: float) -> dict:
    for row in rep["drift_sweep"]:
        if abs(float(row["sigma"]) - sigma) < 1e-9:
            return row["methods"]
    raise KeyError(sigma)


def _burst(rep: dict, rate: float) -> dict:
    for row in rep["burst_sweep"]:
        if abs(float(row["rate"]) - rate) < 1e-9:
            return row["methods"]
    raise KeyError(rate)


def _ramp(rep: dict, p_end: float) -> dict:
    for row in rep["ramp_sweep"]:
        if abs(float(row["p_end_pct"]) - p_end) < 1e-9:
            return row["methods"]
    raise KeyError(p_end)


def _sweep(rep: dict, group: str, label: str) -> dict:
    for row in rep[f"sweeps_{group}"]:
        if row["label"] == label:
            return row
    raise KeyError((group, label))


def _near(x: float, target: float, tol: float) -> bool:
    return abs(float(x) - target) <= tol


def contracts(rep: dict) -> list[tuple[str, bool, object]]:
    """#36 이 주장한 수치 계약 — 하나라도 깨지면 RED(종료 코드 1)."""
    out: list[tuple[str, bool, object]] = []

    def add(label: str, ok: bool, value: object) -> None:
        out.append((label, bool(ok), value))

    try:
        _contracts_body(rep, add)
    except (KeyError, TypeError, StopIteration) as exc:
        out.append(("run.json 필수 키", False, type(exc).__name__))
    return out


def _gv(rep: dict, scn: str, m: str, key: str) -> float:
    return float(_g(rep, scn, m)[key])


def _contracts_body(rep: dict, add) -> None:  # type: ignore[no-untyped-def]
    rows = evaluate(rep)["rows"]
    ex = evaluate(rep)["extra_rows"]
    rel = rep["reliability"]
    add(
        "reps 30,000 · seed 20261223 · 배경 비율 격자 4개 × 8,000 스트림"
        "(시드 20261290) · #35 RM 골격 그대로(중앙값 both · q99 · 배경 수준 0.75 % · "
        "앵커 게이트 0.6 % · 앵커 ρ_x · OBF 경계표) · "
        "무이득 정지: 열람 6 · γ 1.0 · λ 1.0 · γ5 0.5 · 마지막 열람 경계(ρ=0 행)",
        rep["reps"] >= 30000
        and rep["seed_base"] == 20261223
        and rep["rate_reps"] == 8000
        and rep["rate_seed"] == 20261290
        and [round(float(x), 4) for x in rep["rate_grid"]]
        == [0.005, 0.010, 0.015, 0.020]
        and rep["rm_scope"] == "both"
        and rep["rm_quiet_q"] == "q99"
        and abs(float(rep["rm_bg_level"]) - 0.0075) < 1e-12
        and rep["fut_last"] == 6
        and rep["fut_look"] == 6
        and abs(float(rep["fut_gamma"]) - 1.0) < 1e-12
        and abs(float(rep["fut_slope"]) - 1.0) < 1e-12
        and abs(float(rep["fut_gamma5"]) - 0.5) < 1e-12
        and rep["fut_looks"] == [5, 6]
        and rep["early_safe"]
        == [["poc", 6], ["poc", 3], ["kd1.5", 6], ["kd1.5", 3], ["kd2", 6], ["kd2", 3]],
        [
            rep["fut_look"],
            rep["fut_gamma"],
            rep["fut_slope"],
            rep["rm_bg_level"],
        ],
    )
    add(
        "운영점 상속 (#35 와 동일): 지도 q95 · 적응 k 2.0 · 수준 q99 · 자기 산포 q95 · "
        "배경 시간 산포 q99 · 앵커 게이트 0.6 % · 앵커 시작 열람 2 · 앵커 ρ_x · "
        "이른 앵커 0.5 % 격자 OBF·Pocock·KD1.5·KD2 표 그대로",
        rep["map_top"] == "q95"
        and abs(rep["adapt_k"] - 2.0) < 1e-12
        and rep["ra_lv_q"] == "q99"
        and rep["ar_own_q"] == "q95"
        and rep["ar_quiet_q"] == "q99"
        and rep["rate_scheme"] == "nearest_log"
        and abs(float(rep["bg_level"]) - 0.010) < 1e-12
        and abs(float(rep["ra_bg_max"]) - 0.006) < 1e-12
        and rep["ra_scheme"] == "nearest_log"
        and rep["ra_look_from"] == 2
        and rep["ra_rho"] == "x"
        and rep["anchor_curve"] == "obf"
        and abs(rep["anchor_level"] - rep["level"]) < 1e-12
        and [round(float(x), 4) for x in rep["anchor_rates"]]
        == [0.005, 0.010, 0.015, 0.020]
        and rep["anchor_tables"]["0.005"][0] == [8, 9, 11, 13, 13, 12, 11, 11]
        and rep["early_tables"]["poc"][0] == [3, 4, 4, 5, 5, 6, 9, 12]
        and rep["early_tables"]["kd2"][0] == [4, 5, 5, 6, 6, 7, 9, 11],
        [rep["ra_bg_max"], rep["early_tables"]["kd2"][0]],
    )
    add(
        "무이득 경계 = 마지막 열람 앵커 경계표의 ρ=0 행(가장 좁은 행): "
        "0.5 % → 11 · 1.0 % → 18 · 2.0 % → 28(= _HI_FIXED[7]) — "
        "ρ_x 행을 쓰면 지표 하나가 올라간 스트림에서 경계가 넓어져 일찍 멈춘다",
        rep["hi_fixed"][7] == 28
        and rep["anchor_tables"]["0.005"][0][7] == 11
        and rep["anchor_tables"]["0.010"][0][7] == 18
        and rep["anchor_tables"]["0.020"][0][7] == 28,
        [
            rep["anchor_tables"]["0.005"][0][7],
            rep["anchor_tables"]["0.010"][0][7],
        ],
    )
    add(
        "#35 스탠딩 RM 수치 그대로(7/8 · 빨간 칸 savings 하나): "
        "G1 0.22 · G0 0.23 · G2 1.75 · G3 1.17 · B1 98.63(miss 1.37) · "
        "B4 95.28(miss 4.72) · B3w 0.33 · 절감 12.34",
        rows["EB_X_ACDGLRS_AR_RA_RM"]["passed"] == 7
        and rows["EB_X_ACDGLRS_AR_RA_RM"]["red"] == ["savings"]
        and _near(_pct(rep, "G1", "EB_X_ACDGLRS_AR_RA_RM"), 0.22, 0.01)
        and _near(_pct(rep, "G0", "EB_X_ACDGLRS_AR_RA_RM"), 0.23, 0.01)
        and _near(_pct(rep, "G2", "EB_X_ACDGLRS_AR_RA_RM"), 1.75, 0.02)
        and _near(_pct(rep, "G3", "EB_X_ACDGLRS_AR_RA_RM"), 1.17, 0.02)
        and _near(_pct(rep, "B1", "EB_X_ACDGLRS_AR_RA_RM"), 98.63, 0.02)
        and _near(_pct(rep, "B4", "EB_X_ACDGLRS_AR_RA_RM"), 95.28, 0.02)
        and _near(_gv(rep, "B3", "EB_X_ACDGLRS_AR_RA_RM", "wrong_reason"), 0.33, 0.02)
        and _near(rel["EB_X_ACDGLRS_AR_RA_RM"]["savings"], 12.34, 0.02),
        [
            round(_pct(rep, "G2", "EB_X_ACDGLRS_AR_RA_RM"), 2),
            round(rel["EB_X_ACDGLRS_AR_RA_RM"]["savings"], 2),
        ],
    )
    add(
        "무이득 정지 단독 RM_FS(7/8 · 빨간 칸 savings 하나): "
        "절감 12.34 → 17.53(+5.19 %p) · G2 1.75 → 1.68 · G3 1.17 → 1.16 · "
        "B1 miss 1.37 → 1.66 · B4 miss 4.72 → 7.77 · B3w 0.33 그대로",
        rows["EB_X_ACDGLRS_AR_RA_RM_FS"]["passed"] == 7
        and rows["EB_X_ACDGLRS_AR_RA_RM_FS"]["red"] == ["savings"]
        and _near(rel["EB_X_ACDGLRS_AR_RA_RM_FS"]["savings"], 17.53, 0.02)
        and _near(_pct(rep, "G2", "EB_X_ACDGLRS_AR_RA_RM_FS"), 1.68, 0.02)
        and _near(_pct(rep, "G3", "EB_X_ACDGLRS_AR_RA_RM_FS"), 1.16, 0.02)
        and _near(_pct(rep, "B1", "EB_X_ACDGLRS_AR_RA_RM_FS"), 98.34, 0.02)
        and _near(_pct(rep, "B4", "EB_X_ACDGLRS_AR_RA_RM_FS"), 92.23, 0.02)
        and _near(_gv(rep, "B3", "EB_X_ACDGLRS_AR_RA_RM_FS", "wrong_reason"), 0.33,
                  0.02),
        [
            round(rel["EB_X_ACDGLRS_AR_RA_RM_FS"]["savings"], 2),
            round(_pct(rep, "B4", "EB_X_ACDGLRS_AR_RA_RM_FS"), 2),
        ],
    )
    add(
        "RM_FS 무이득 종료율(스트림 %): G0 43.9 · G1 25.2 · G2 12.7 · G3 3.6 · "
        "B1 0.3 · B4 3.6 · B5 0.0 · G0 평균 런 765 → 596.1 · G1 765 → 668.0 · "
        "G2 763 → 714.4 — 차단률은 오르지 않는다(G0 0.23 → 0.17 · G2 1.75 → 1.68)",
        _near(_gv(rep, "G0", "EB_X_ACDGLRS_AR_RA_RM_FS",
                  "futility_stream_pct"), 43.9, 0.1)
        and _near(_gv(rep, "G1", "EB_X_ACDGLRS_AR_RA_RM_FS",
                      "futility_stream_pct"), 25.2, 0.1)
        and _near(_gv(rep, "G2", "EB_X_ACDGLRS_AR_RA_RM_FS",
                      "futility_stream_pct"), 12.7, 0.1)
        and _near(_gv(rep, "G3", "EB_X_ACDGLRS_AR_RA_RM_FS",
                      "futility_stream_pct"), 3.6, 0.1)
        and _near(_gv(rep, "B1", "EB_X_ACDGLRS_AR_RA_RM_FS",
                      "futility_stream_pct"), 0.3, 0.1)
        and _near(_gv(rep, "B4", "EB_X_ACDGLRS_AR_RA_RM_FS",
                      "futility_stream_pct"), 3.6, 0.1)
        and _near(_gv(rep, "B5", "EB_X_ACDGLRS_AR_RA_RM_FS",
                      "futility_stream_pct"), 0.0, 0.05)
        and _near(_gv(rep, "G0", "EB_X_ACDGLRS_AR_RA_RM_FS", "mean_runs"), 596.1, 0.5)
        and _near(_gv(rep, "G1", "EB_X_ACDGLRS_AR_RA_RM_FS", "mean_runs"), 668.0, 0.5)
        and _near(_gv(rep, "G2", "EB_X_ACDGLRS_AR_RA_RM_FS", "mean_runs"), 714.4, 0.5)
        and _near(_gv(rep, "G0", "EB_X_ACDGLRS_AR_RA", "mean_runs"), 765.0, 0.1),
        [
            round(_gv(rep, "G0", "EB_X_ACDGLRS_AR_RA_RM_FS", "futility_stream_pct"), 1),
            round(_gv(rep, "G2", "EB_X_ACDGLRS_AR_RA_RM_FS", "futility_stream_pct"), 1),
        ],
    )
    add(
        "이른 앵커 안전 끝 단독: KD2(열람 ≤6) 7/8 절감 17.28 · G2 2.23 · G3 1.68 · "
        "KD2(열람 ≤3) 7/8 절감 13.78 · G2 1.97 · G3 1.22 · "
        "Pocock(열람 ≤3) 7/8 절감 14.21 · G2 2.12 · G3 1.27 · "
        "Pocock(열람 ≤6) #35 18.23 · G2 2.53 · G3 2.22",
        rows["EB_X_ACDGLRS_AR_RA_RM_KD2"]["passed"] == 7
        and _near(rel["EB_X_ACDGLRS_AR_RA_RM_KD2"]["savings"], 17.28, 0.02)
        and _near(_pct(rep, "G2", "EB_X_ACDGLRS_AR_RA_RM_KD2"), 2.23, 0.02)
        and _near(_pct(rep, "G3", "EB_X_ACDGLRS_AR_RA_RM_KD2"), 1.68, 0.02)
        and rows["EB_X_ACDGLRS_AR_RA_RM_KD2_U3"]["passed"] == 7
        and _near(rel["EB_X_ACDGLRS_AR_RA_RM_KD2_U3"]["savings"], 13.78, 0.02)
        and _near(_pct(rep, "G2", "EB_X_ACDGLRS_AR_RA_RM_KD2_U3"), 1.97, 0.02)
        and _near(_pct(rep, "G3", "EB_X_ACDGLRS_AR_RA_RM_KD2_U3"), 1.22, 0.02)
        and _near(rel["EB_X_ACDGLRS_AR_RA_RM_POC_U3"]["savings"], 14.21, 0.02)
        and _near(_pct(rep, "G2", "EB_X_ACDGLRS_AR_RA_RM_POC_U3"), 2.12, 0.02)
        and _near(_pct(rep, "G3", "EB_X_ACDGLRS_AR_RA_RM_POC_U3"), 1.27, 0.02)
        and _near(rel["EB_X_ACDGLRS_AR_RA_RM_EA"]["savings"], 18.23, 0.02)
        and _near(_pct(rep, "G2", "EB_X_ACDGLRS_AR_RA_RM_EA"), 2.53, 0.02),
        [
            round(rel["EB_X_ACDGLRS_AR_RA_RM_KD2"]["savings"], 2),
            round(_pct(rep, "G2", "EB_X_ACDGLRS_AR_RA_RM_KD2_U3"), 2),
        ],
    )
    rk = rows["EB_X_ACDGLRS_AR_RA_RM_FS_KD2"]
    add(
        "RM_FS_KD2 = 첫 8/8 GREEN: G1 0.20 · G0 0.19 · G2 2.16 · G3 1.67 · "
        "B1 miss 1.45(98.55) · B4 miss 7.77(92.23) · B3w 0.51 · 절감 22.44 "
        "(RM 12.34 대비 +10.10 %p · RM_EA 18.23 대비 +4.21 %p)",
        rk["passed"] == 8
        and rk["red"] == []
        and _near(_pct(rep, "G1", "EB_X_ACDGLRS_AR_RA_RM_FS_KD2"), 0.20, 0.01)
        and _near(_pct(rep, "G0", "EB_X_ACDGLRS_AR_RA_RM_FS_KD2"), 0.19, 0.01)
        and _near(_pct(rep, "G2", "EB_X_ACDGLRS_AR_RA_RM_FS_KD2"), 2.16, 0.02)
        and _near(_pct(rep, "G3", "EB_X_ACDGLRS_AR_RA_RM_FS_KD2"), 1.67, 0.02)
        and _near(_pct(rep, "B1", "EB_X_ACDGLRS_AR_RA_RM_FS_KD2"), 98.55, 0.02)
        and _near(_pct(rep, "B4", "EB_X_ACDGLRS_AR_RA_RM_FS_KD2"), 92.23, 0.02)
        and _near(_gv(rep, "B3", "EB_X_ACDGLRS_AR_RA_RM_FS_KD2",
                      "wrong_reason"), 0.51, 0.02)
        and _near(rel["EB_X_ACDGLRS_AR_RA_RM_FS_KD2"]["savings"], 22.44, 0.02),
        [
            rk["passed"],
            round(rel["EB_X_ACDGLRS_AR_RA_RM_FS_KD2"]["savings"], 2),
            round(_pct(rep, "G2", "EB_X_ACDGLRS_AR_RA_RM_FS_KD2"), 2),
        ],
    )
    add(
        "RM_FS_KD2 평균 런: G0 596.0 · G1 668.0 · G2 711.3 · G3 742.7 · "
        "B1 332.6 · B2 427.3 · B3 700.8 · B4 680.2 · B5 481.1 · "
        "이른 앵커 스트림 B1 64.2 % · B5 65.1 % · B2 49.2 % · B3 18.1 % · "
        "무이득 종료율 G0 43.9 % · G2 12.6 % · B4 3.6 %",
        _near(_gv(rep, "G0", "EB_X_ACDGLRS_AR_RA_RM_FS_KD2", "mean_runs"), 596.0, 0.5)
        and _near(_gv(rep, "G1", "EB_X_ACDGLRS_AR_RA_RM_FS_KD2", "mean_runs"),
                  668.0, 0.5)
        and _near(_gv(rep, "G2", "EB_X_ACDGLRS_AR_RA_RM_FS_KD2", "mean_runs"),
                   711.3, 0.5)
        and _near(_gv(rep, "G3", "EB_X_ACDGLRS_AR_RA_RM_FS_KD2", "mean_runs"),
                   742.7, 0.5)
        and _near(_gv(rep, "B1", "EB_X_ACDGLRS_AR_RA_RM_FS_KD2", "mean_runs"),
                   332.6, 0.5)
        and _near(_gv(rep, "B2", "EB_X_ACDGLRS_AR_RA_RM_FS_KD2", "mean_runs"),
                   427.3, 0.5)
        and _near(_gv(rep, "B3", "EB_X_ACDGLRS_AR_RA_RM_FS_KD2", "mean_runs"),
                   700.8, 0.5)
        and _near(_gv(rep, "B4", "EB_X_ACDGLRS_AR_RA_RM_FS_KD2", "mean_runs"),
                   680.2, 0.5)
        and _near(_gv(rep, "B5", "EB_X_ACDGLRS_AR_RA_RM_FS_KD2", "mean_runs"),
                   481.1, 0.5)
        and _near(
            _gv(rep, "B1", "EB_X_ACDGLRS_AR_RA_RM_FS_KD2", "early_stream_pct"),
            64.2, 0.05
        )
        and _near(
            _gv(rep, "B5", "EB_X_ACDGLRS_AR_RA_RM_FS_KD2", "early_stream_pct"),
            65.1, 0.05
        )
        and _near(
            _gv(rep, "G0", "EB_X_ACDGLRS_AR_RA_RM_FS_KD2", "futility_stream_pct"),
            43.9, 0.1
        )
        and _near(
            _gv(rep, "G2", "EB_X_ACDGLRS_AR_RA_RM_FS_KD2", "futility_stream_pct"),
            12.6, 0.1
        ),
        [
            round(_gv(rep, "B1", "EB_X_ACDGLRS_AR_RA_RM_FS_KD2", "mean_runs"), 1),
            round(_gv(rep, "B4", "EB_X_ACDGLRS_AR_RA_RM_FS_KD2", "mean_runs"), 1),
        ],
    )
    add(
        "판정 신뢰도(정상 4 · 불량 5): RM_FS_KD2 오탐 1.06 % · 검출 74.53 % · "
        "정확도 86.74 % · PPV 98.60 % (RM 0.84 / 73.14 / 86.15 / 98.86 · "
        "RM_EA 1.34 / 75.82 / 87.24 / 98.27) · 정확도 RM 대비 +0.59 %p",
        _near(rel["EB_X_ACDGLRS_AR_RA_RM_FS_KD2"]["false_alarm"], 1.06, 0.01)
        and _near(rel["EB_X_ACDGLRS_AR_RA_RM_FS_KD2"]["detection"], 74.53, 0.05)
        and _near(rel["EB_X_ACDGLRS_AR_RA_RM_FS_KD2"]["accuracy"], 86.74, 0.05)
        and _near(rel["EB_X_ACDGLRS_AR_RA_RM_FS_KD2"]["ppv"], 98.60, 0.05)
        and _near(rel["EB_X_ACDGLRS_AR_RA_RM"]["savings"], 12.34, 0.02)
        and _near(rel["EB_X_ACDGLRS_AR_RA_RM_EA"]["savings"], 18.23, 0.02),
        [
            round(rel["EB_X_ACDGLRS_AR_RA_RM_FS_KD2"]["detection"], 2),
            round(rel["EB_X_ACDGLRS_AR_RA_RM_FS_KD2"]["accuracy"], 2),
        ],
    )
    add(
        "기울기 λ 와 참고 행: λ=0 (SL000) 8/8 표시지만 B4 miss 10.04(표시 10.0 — "
        "한계선에 걸침) · 절감 21.35 · λ=0.5 7/8 절감 19.88 · "
        "λ=−1 평균 속도 7/8 B4 miss 15.45(빨간불) · 절감 23.42 · "
        "γ=0.8 7/8 절감 15.58 · FS_POC 8/8 이나 G2 2.46(여유 0.04 %p) · 절감 23.38 · "
        "FS_KD2_U3 7/8 절감 18.96",
        ex["EB_X_ACDGLRS_AR_RA_RM_FS_SL000"]["passed"] == 8
        and _near(rel["EB_X_ACDGLRS_AR_RA_RM_FS_SL000"]["savings"], 21.35, 0.02)
        and _near(
            _g(rep, "B4", "EB_X_ACDGLRS_AR_RA_RM_FS_SL000")["miss_pct"], 10.04, 0.02
        )
        and ex["EB_X_ACDGLRS_AR_RA_RM_FS_SL050"]["passed"] == 7
        and _near(rel["EB_X_ACDGLRS_AR_RA_RM_FS_SL050"]["savings"], 19.88, 0.02)
        and ex["EB_X_ACDGLRS_AR_RA_RM_FS_AVG"]["passed"] == 7
        and ex["EB_X_ACDGLRS_AR_RA_RM_FS_AVG"]["red"] == ["miss_ramp"]
        and _near(
            _g(rep, "B4", "EB_X_ACDGLRS_AR_RA_RM_FS_AVG")["miss_pct"], 15.45, 0.02
        )
        and _near(rel["EB_X_ACDGLRS_AR_RA_RM_FS_AVG"]["savings"], 23.42, 0.02)
        and ex["EB_X_ACDGLRS_AR_RA_RM_FS_G080"]["passed"] == 7
        and _near(rel["EB_X_ACDGLRS_AR_RA_RM_FS_G080"]["savings"], 15.58, 0.02)
        and ex["EB_X_ACDGLRS_AR_RA_RM_FS_POC"]["passed"] == 8
        and _near(_pct(rep, "G2", "EB_X_ACDGLRS_AR_RA_RM_FS_POC"), 2.46, 0.02)
        and _near(rel["EB_X_ACDGLRS_AR_RA_RM_FS_POC"]["savings"], 23.38, 0.02)
        and ex["EB_X_ACDGLRS_AR_RA_RM_FS_KD2_U3"]["passed"] == 7
        and _near(rel["EB_X_ACDGLRS_AR_RA_RM_FS_KD2_U3"]["savings"], 18.96, 0.02),
        [
            round(
                _g(rep, "B4", "EB_X_ACDGLRS_AR_RA_RM_FS_SL000")["miss_pct"], 2
            ),
            round(_pct(rep, "G2", "EB_X_ACDGLRS_AR_RA_RM_FS_POC"), 2),
        ],
    )
    add(
        "게이트: 17규칙 98/136칸 · GREEN 1/17 (RM_FS_KD2) · 7/8 일곱(RA · RM · "
        "RM_EA · RM_FS · RM_FS_L56 · RM_KD2 · RM_KD2_U3) · 6/8 하나(AR) · "
        "5/8 다섯(DS·AC·ACDGC·ACDGLR·ACDGLRS) · 4/8 KD15 · 3/8 둘(OBF·EB_X) · "
        "i.i.d. 45/51 · 비정상 53/85",
        evaluate(rep)["green"] == ["EB_X_ACDGLRS_AR_RA_RM_FS_KD2"]
        and evaluate(rep)["green_cells"] == 98
        and evaluate(rep)["total_cells"] == 136
        and evaluate(rep)["green_iid"] == 45
        and evaluate(rep)["green_nonstationary"] == 53
        and evaluate(rep)["extra_green"]
        == [
            "EB_X_ACDGLRS_AR_RA_RM_FS_SL000",
            "EB_X_ACDGLRS_AR_RA_RM_FS_POC",
        ],
        [
            evaluate(rep)["green_cells"],
            evaluate(rep)["total_cells"],
            evaluate(rep)["green"],
        ],
    )
    add(
        "스윕(열람 6, RM_FS): γ 1.0 → 절감의 원천 G0 43.9 % · γ 0.75 → B4 종료 2.5 % · "
        "γ 0.5 → 종료 0.1 %(사실상 RM) · λ 0 → B4 90.0 · λ 0.5 → 91.4 · "
        "λ 1.0 → 92.2 · 평균 속도 λ −1 → 84.6 · "
        "열람 5 추가는 B4 92.2 → 91.7 로 이득 없음",
        _near(_sweep(rep, "futil_gamma", "g_100")["G2_fut"], 12.7, 0.1)
        and _near(_sweep(rep, "futil_gamma", "g_075")["B4_fut"], 2.5, 0.1)
        and _near(_sweep(rep, "futil_gamma", "g_050")["B4_fut"], 0.1, 0.05)
        and _near(_sweep(rep, "futil_gamma", "g_050")["B4"], 95.2, 0.05)
        and _near(_sweep(rep, "futil_slope", "lam_000")["B4"], 90.0, 0.05)
        and _near(_sweep(rep, "futil_slope", "lam_050")["B4"], 91.4, 0.05)
        and _near(_sweep(rep, "futil_slope", "lam_100")["B4"], 92.2, 0.05)
        and _near(_sweep(rep, "futil_slope", "avg")["B4"], 84.6, 0.05)
        and _near(_sweep(rep, "futil_look", "l56_g050")["B4"], 91.7, 0.05)
        and _near(_sweep(rep, "futil_look", "l56_g050")["B4_run"], 680.2, 0.5),
        [
            _sweep(rep, "futil_slope", "lam_000")["B4"],
            _sweep(rep, "futil_slope", "lam_100")["B4"],
        ],
    )
    add(
        "이른 앵커 조합 스윕(열람 6, 무이득 정지 위): Pocock ≤6 → G2 2.46 · G3 2.21 · "
        "B1 98.6 · B5 91.4 · 절감 외에 런 B1 321.7 · KD2 ≤6 → G2 2.16 · G3 1.67 · "
        "B1 98.6 · B5 91.2 · B1 런 332.6 · KD1.5 ≤6 → G2 2.28 · G3 1.77 · "
        "KD2 ≤3 → G2 1.90 · G3 1.21 · B1 런 411.3 · 없음 → G2 1.68 · G3 1.16",
        _near(_sweep(rep, "futil_early", "fs_poc_u6")["G2"], 2.46, 0.03)
        and _near(_sweep(rep, "futil_early", "fs_poc_u6")["G3"], 2.21, 0.03)
        and _near(_sweep(rep, "futil_early", "fs_poc_u6")["B1_run"], 321.7, 0.5)
        and _near(_sweep(rep, "futil_early", "fs_kd2_u6")["G2"], 2.16, 0.03)
        and _near(_sweep(rep, "futil_early", "fs_kd2_u6")["G3"], 1.67, 0.03)
        and _near(_sweep(rep, "futil_early", "fs_kd2_u6")["B1_run"], 332.6, 0.5)
        and _near(_sweep(rep, "futil_early", "fs_kd15_u6")["G2"], 2.28, 0.03)
        and _near(_sweep(rep, "futil_early", "fs_kd15_u6")["G3"], 1.77, 0.03)
        and _near(_sweep(rep, "futil_early", "fs_kd2_u3")["G2"], 1.90, 0.03)
        and _near(_sweep(rep, "futil_early", "fs_none")["G2"], 1.68, 0.03),
        [
            _sweep(rep, "futil_early", "fs_poc_u6")["G3"],
            _sweep(rep, "futil_early", "fs_kd2_u6")["G3"],
        ],
    )
    add(
        "드리프트 σ0.30: RM_FS 1.85 · RM_FS_KD2 1.88 (RM 2.06 · #34 2.06) · "
        "버스트 λ0.30: RM_FS 2.64 · RM_FS_KD2 2.66 (RM 2.69) · "
        "램프 검출 8 %: RM_FS 92.26 · RM_FS_KD2 92.25 (RM 95.38) · "
        "12 %: 98.62 / 98.61 (RM 99.06) — 무이득 정지는 FWER 을 낮추는 쪽으로만 작동",
        _near(_drift(rep, 0.30)["EB_X_ACDGLRS_AR_RA_RM_FS"]["fwer"], 1.85, 0.02)
        and _near(_drift(rep, 0.30)["EB_X_ACDGLRS_AR_RA_RM_FS_KD2"]["fwer"], 1.88, 0.02)
        and _near(_drift(rep, 0.30)["EB_X_ACDGLRS_AR_RA_RM"]["fwer"], 2.06, 0.02)
        and _near(_burst(rep, 0.30)["EB_X_ACDGLRS_AR_RA_RM_FS"]["fwer"], 2.64, 0.02)
        and _near(_burst(rep, 0.30)["EB_X_ACDGLRS_AR_RA_RM_FS_KD2"]["fwer"], 2.66, 0.02)
        and _near(_ramp(rep, 8.0)["EB_X_ACDGLRS_AR_RA_RM_FS"]["power_any"], 92.26, 0.03)
        and _near(_ramp(rep, 8.0)["EB_X_ACDGLRS_AR_RA_RM_FS_KD2"]["power_any"], 92.25,
                  0.03)
        and _near(_ramp(rep, 12.0)["EB_X_ACDGLRS_AR_RA_RM_FS"]["power_any"], 98.62,
                  0.03),
        [
            round(_drift(rep, 0.30)["EB_X_ACDGLRS_AR_RA_RM_FS"]["fwer"], 2),
            round(_ramp(rep, 8.0)["EB_X_ACDGLRS_AR_RA_RM_FS"]["power_any"], 2),
        ],
    )
    add(
        "진단(RM_FS): 무이득 종료 열람 6 — G0 43.9 % · G1 25.2 % · G2 12.7 % · "
        "G3 3.6 % · B1 0.3 % · B4 3.6 % · B5 0.0 % · "
        "B1 판정 열람 5/6/7 17.4/74.5/93.6 % · B4 6/7 17.6/94.7 % · "
        "생존 스트림(열람 7) G0 56.1 % · G1 74.8 % · G2 86.9 %",
        _near(rep["futility_profile"]["G0"]["futility_by_look"]["6"], 43.9, 0.1)
        and _near(rep["futility_profile"]["G1"]["futility_by_look"]["6"], 25.2, 0.1)
        and _near(rep["futility_profile"]["G2"]["futility_by_look"]["6"], 12.7, 0.1)
        and _near(rep["futility_profile"]["B5"]["futility_by_look"]["6"], 0.0, 0.05)
        and _near(rep["futility_profile"]["B1"]["rej_by_look"]["5"], 17.4, 0.1)
        and _near(rep["futility_profile"]["B1"]["rej_by_look"]["6"], 74.5, 0.1)
        and _near(rep["futility_profile"]["B1"]["rej_by_look"]["7"], 93.6, 0.1)
        and _near(rep["futility_profile"]["B4"]["rej_by_look"]["6"], 17.6, 0.1)
        and _near(rep["futility_profile"]["G0"]["alive_by_look"]["7"], 56.1, 0.1)
        and _near(rep["futility_profile"]["G2"]["alive_by_look"]["7"], 86.9, 0.1),
        [
            round(rep["futility_profile"]["G0"]["futility_by_look"]["6"], 1),
            round(rep["futility_profile"]["B4"]["futility_by_look"]["6"], 1),
        ],
    )


def _fmt(v: float, unit: str) -> str:
    return f"{v:.1f}{unit}"


def render_text(ev: dict, rep: dict) -> str:
    rows = ev["rows"]
    extra = ev["extra_rows"]
    env = rep["env"]
    lo = []
    lo.append("무선 FW QA #36 — 늦은 열람 무이득 정지(열람 6) (17×8)")
    lo.append(
        f"실행 환경: {env['system']} {env['machine']} · {env['cpu']} vCPU · "
        f"CPython {env['python']} · numpy {env['numpy']}"
    )
    lo.append(
        f"몬테카를로 {rep['reps']:,}회/설정 · 고정 시드 {rep['seed_base']}부터 · "
        f"M=12 · 배치 8개 {rep['looks']} "
        f"(최대 {D36.N_MAX}런 = {D36.N_MAX * D36.RUN_S / 60:.1f}분)"
    )
    lo.append(
        f"기준 θ={rep['theta_ok']} % · 한쪽 α={rep['alpha_side'] * 100:.1f} % · "
        f"지표당 레벨 L=α/M={rep['level']:.7f} · "
        f"ρ 격자 45칸(0 + 기하 44, 1e-5~{rep['rho_cap']})"
    )
    lo.append(
        f"#33 배경 비율 격자 {rep['rate_grid']} × {rep['rate_reps']:,} 스트림"
        f"(시드 {rep['rate_seed']}) · #34 앵커 경계표 비율 {rep['anchor_rates']} · "
        f"앵커 게이트 {100.0 * rep['ra_bg_max']:.1f} % · "
        f"격자 수준 z {rep['ra_lv_q']} · 앵커 시작 열람 {rep['ra_look_from']} · "
        f"앵커 ρ {rep['ra_rho']}"
    )
    lo.append(
        f"#35 RM 골격 그대로(중앙값 범위 {rep['rm_scope']} · "
        f"분위수 {rep['rm_quiet_q']} · "
        f"배경 수준 문턱 {100.0 * rep['rm_bg_level']:.2f} %) · "
        f"#36 무이득 정지: 마지막 열람 {rep['fut_last']} 판정 · "
        f"첫 열람 {rep['fut_look']} · "
        f"γ {rep['fut_gamma']} · γ5 {rep['fut_gamma5']} · "
        f"기울기 λ {rep['fut_slope']} · "
        f"경계 = 앵커 표 열람 7 ρ=0 행"
    )
    lo.append("")
    lo.append("기준 (#18~#33 과 동일 — i.i.d. 3 + 비정상 5):")
    for i, crit in enumerate(CRITERIA, 1):
        lo.append(f"  {i}. [{crit[0]:<11}] ({crit[5]:<13}) {crit[6]}")
    lo.append("")
    head = (
        "방법             "
        + " ".join(f"{i:>11}" for i in range(1, len(CRITERIA) + 1))
        + "   점수  (iid / 비정상)"
    )
    lo.append(head)
    lo.append("                 " + " ".join(f"{c[1]:>11}" for c in CRITERIA))
    lo.append("-" * (len(head) + 18))
    for m in D36.METHODS:
        row = rows[m]
        cells = []
        for c in row["checks"]:
            mark = "OK " if c["ok"] else "RED"
            cells.append(f"{_fmt(c['value'], c['unit']):>7} {mark}")
        lo.append(
            f"{m:<16}"
            + " ".join(cells)
            + f"   {row['passed']}/{row['total']}  "
            + f"({row['iid_passed']}/3, {row['nonstationary_passed']}/5)"
        )
    lo.append("  " + "-" * (len(head) + 10) + "  (참고 행 — 합산 제외)")
    for m in D36.EXTRA_METHODS:
        row = extra[m]
        cells = []
        for c in row["checks"]:
            mark = "OK " if c["ok"] else "RED"
            cells.append(f"{_fmt(c['value'], c['unit']):>7} {mark}")
        lo.append(
            f"{m:<26}"
            + " ".join(cells)
            + f"   {row['passed']}/{row['total']}  "
            + f"({row['iid_passed']}/3, {row['nonstationary_passed']}/5)"
        )
    lo.append("")
    lo.append(
        f"GREEN: {', '.join(ev['green']) if ev['green'] else '없음'} · "
        f"17규칙 {ev['green_cells']}/{ev['total_cells']}칸 통과 "
        f"(i.i.d. {ev['green_iid']}/{ev['total_iid']} · "
        f"비정상 {ev['green_nonstationary']}/{ev['total_nonstationary']}) · "
        f"참고 GREEN: {', '.join(ev['extra_green']) if ev['extra_green'] else '없음'}"
    )
    lo.append("")
    lo.append("빨간 칸과 이유:")
    for m in D36.ALL_METHODS:
        row = rows.get(m) or extra.get(m)
        tag = "" if m in rows else " (참고)"
        if not row["red"]:
            lo.append(f"  {m}{tag}: 없음 — {row['passed']}/{row['total']} GREEN")
        else:
            desc = []
            for c in row["checks"]:
                if not c["ok"]:
                    cond = "≤" if c["direction"] == "le" else "≥"
                    desc.append(
                        f"{c['label']} {_fmt(c['value'], c['unit'])} "
                        f"(기준 {cond}{_fmt(c['limit'], c['unit'])})"
                    )
            lo.append(
                f"  {m}{tag}: {row['passed']}/{row['total']} — " + " · ".join(desc)
            )
    lo.append("")
    lo.append(
        "9개 릴리스 회귀 시나리오 — 정상=차단률(오탐) · "
        "불량=회귀 지표 검출력 · 평균 런:"
    )
    lo.append(
        "  시나리오                 구분  "
        + " ".join(f"{m.replace('EB_X_', ''):>14}" for m in D36.METHODS)
    )
    for s in rep["scenario_order"]:
        good = rep["grid"][s]["good"]
        cells = []
        for m in D36.METHODS:
            g = _g(rep, s, m)
            if good:
                cells.append(f"{g['p_block']:>6.1f}% {g['mean_runs']:>4.0f}")
            else:
                cells.append(f"{g['power_any']:>6.1f}% {g['mean_runs']:>4.0f}")
        lo.append(
            f"  {s} {SCN_SHORT[s]:<20} {'정상' if good else '불량'}  " + " ".join(cells)
        )
    lo.append("")
    lo.append(
        "대표 지표 — B3(회귀+버스트) 오귀인률 · FDR · 정상 4·불량 5 통합 판정 신뢰도:"
    )
    lo.append(
        "  방법            B3 오귀인  B3 FDR  통합 오탐  검출력  정확도   PPV   절감"
    )
    for m in D36.ALL_METHODS:
        b3 = _g(rep, "B3", m)
        rl = rep["reliability"][m]
        lo.append(
            f"  {m:<22}  {b3['wrong_reason']:>7.1f}%  {b3['fdr']:>6.1f}%  "
            f"{rl['false_alarm']:>7.2f}%  {rl['detection']:>6.1f}%  "
            f"{rl['accuracy']:>6.1f}%  "
            f"{rl['ppv']:>5.1f}%  {rl['savings']:>5.1f}%"
        )
    lo.append("")
    lo.append(
        "무이득 정지 진단(RM_FS) — 시나리오별 무이득 종료·판정·생존 스트림 %"
        " (열람 2..7)"
    )
    for s in D36.PROFILE_SCENARIOS:
        p = rep["futility_profile"][s]
        fb = " ".join(
            f"{p['futility_by_look'].get(str(i), 0.0):5.1f}" for i in range(2, 8)
        )
        rj = " ".join(f"{p['rej_by_look'].get(str(i), 0.0):5.1f}" for i in range(2, 8))
        al = " ".join(
            f"{p['alive_by_look'].get(str(i), 0.0):5.1f}" for i in range(2, 8)
        )
        lo.append(
            f"  {s:<3} 무이득 {p['futility_stream_pct']:5.1f}% · "
            f"판정 {p['stop_pct']:5.2f}% "
            f"· 평균 런 {p['mean_runs']:5.1f} | 무이득 열람 {fb} | 판정 열람 {rj} "
            f"| 생존 {al}"
        )
    lo.append("")
    lo.append("드리프트 스윕 (경계 2.0 %, σ → FWER %):")
    for row in rep["drift_sweep"]:
        lo.append(
            f"  σ={row['sigma']:.2f}  "
            + " ".join(
                f"{m[-12:]}:{row['methods'][m]['fwer']:5.2f}" for m in D36.METHODS
            )
        )
    lo.append("")
    lo.append("버스트 스윕 (기준 1.5 %, λ → FWER %):")
    for row in rep["burst_sweep"]:
        lo.append(
            f"  λ={row['rate']:.2f} 평균 {row['p_avg_pct']:.2f}%  "
            + " ".join(
                f"{m[-12:]}:{row['methods'][m]['fwer']:5.2f}" for m in D36.METHODS
            )
        )
    lo.append("")
    lo.append("점진 회귀 스윕 (1개 지표 0.5 % → p_end, 검출력 %):")
    for row in rep["ramp_sweep"]:
        lo.append(
            f"  p_end={row['p_end_pct']:4.1f}%  "
            + " ".join(
                f"{m[-12:]}:{row['methods'][m]['power_any']:5.2f}" for m in D36.METHODS
            )
        )
    lo.append("")

    def sweep_block(group: str, title: str) -> None:
        lo.append(title)
        for row in rep[f"sweeps_{group}"]:
            lo.append(
                f"  {row['label']:<12} G1 {row['G1']:4.2f} · G2 {row['G2']:5.2f} · "
                f"G3 {row['G3']:5.2f} · B1 {row['B1']:5.2f} · B4 {row['B4']:5.2f} · "
                f"B5 {row['B5']:5.2f} · S30 {row['S30']:5.2f} · "
                f"S45 {row['S45']:5.2f} | "
                f"무이득 G2 {row['G2_fut']:5.1f} B4 {row['B4_fut']:4.1f} · "
                f"런 G1 {row['G1_run']:5.1f} G2 {row['G2_run']:5.1f} "
                f"B1 {row['B1_run']:5.1f} B4 {row['B4_run']:5.1f}"
            )

    sweep_block("futil_gamma", "운용점 스윕 — 무이득 속도 계수 γ (열람 6, λ=1.0):")
    sweep_block(
        "futil_slope",
        "무이득 투영 기울기 λ (0 = 최근 구간 비율 · −1 = 평균 속도):",
    )
    sweep_block("futil_look", "무이득 판정 첫 열람(6 단독 · 5~6):")
    sweep_block("futil_early", "무이득 정지 위 이른 앵커 조합(슬로프 λ=1.0 · γ 1.0):")
    sweep_block("early_safe", "이른 앵커 안전 끝 단독(무이득 정지 없음):")
    lo.append("")
    rec = RECOMMENDED[0]
    r = rows[rec]
    verdict = (
        f"{rec} 가 8/8 GREEN"
        if r["passed"] == r["total"]
        else f"{rec} {r['passed']}/{r['total']} — 빨간 칸: " + " · ".join(r["red"])
    )
    lo.append(f"추천 판정: {verdict}")
    st = STANDING[0]
    rs = rows[st]
    lo.append(
        f"스탠딩 {st}: {rs['passed']}/{rs['total']} — 빨간 칸: " + " · ".join(rs["red"])
    )
    lo.append(
        "참고 — #36 새 규칙: "
        + " · ".join(f"{m} {rows[m]['passed']}/{rows[m]['total']}" for m in NEW_RULES)
    )
    lo.append("")
    lo.append("수치 계약 (#36 주장 검산):")
    ck = contracts(rep)
    for lbl, ok, val in ck:
        lo.append(f"  [{'GREEN' if ok else 'RED  '}] {lbl} — {val}")
    passed = sum(1 for _, ok, _ in ck if ok)
    lo.append(f"  계약: {passed}/{len(ck)} · {'GREEN' if passed == len(ck) else 'RED'}")
    return "\n".join(lo) + "\n"


def _method_detail(ev: dict, rep: dict, m: str) -> None:
    row = ev["rows"].get(m) or ev["extra_rows"].get(m)
    print(f"{m} · {D36.METHOD_LABELS[m]}  [{D36.METHOD_ERROR[m]}]")
    for c in row["checks"]:
        cond = "≤" if c["direction"] == "le" else "≥"
        print(
            f"  [{'OK ' if c['ok'] else 'RED'}] {c['label']:<10} ({c['group']:<13}) "
            f"{_fmt(c['value'], c['unit']):>8}  "
            f"({cond}{_fmt(c['limit'], c['unit'])})  {c['desc']}"
        )
    print(f"  {row['passed']}/{row['total']}  red={row['red']}")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument(
        "--from-json", default=None, help="futility_stop.py --json 결과 경로"
    )
    ap.add_argument("--json")
    ap.add_argument("--txt")
    ap.add_argument("--method", default=None)
    args = ap.parse_args()

    p = (
        Path(args.from_json)
        if args.from_json
        else _ROOT / "reports" / "wireless-day36" / "run.json"
    )
    rep = json.loads(p.read_text(encoding="utf-8"))
    ev = evaluate(rep)
    text = render_text(ev, rep)
    print(text, end="")
    if args.method:
        print()
        _method_detail(ev, rep, args.method)
    if args.txt:
        q = Path(args.txt)
        q.parent.mkdir(parents=True, exist_ok=True)
        q.write_text(text, encoding="utf-8")
        print("wrote", q)
    ck = contracts(rep)
    if args.json:
        q = Path(args.json)
        q.parent.mkdir(parents=True, exist_ok=True)
        slim = dict(
            criteria=ev["criteria"],
            green=ev["green"],
            extra_green=ev["extra_green"],
            total_cells=ev["total_cells"],
            green_cells=ev["green_cells"],
            green_iid=ev["green_iid"],
            total_iid=ev["total_iid"],
            green_nonstationary=ev["green_nonstationary"],
            total_nonstationary=ev["total_nonstationary"],
            reps=rep["reps"],
            seed_base=rep["seed_base"],
            env=rep["env"],
            rows=ev["rows"],
            extra_rows=ev["extra_rows"],
            contracts=[dict(label=lbl, ok=bool(ok), value=val) for lbl, ok, val in ck],
            contracts_passed=sum(1 for _, ok, _ in ck if ok),
            contracts_total=len(ck),
        )
        q.write_text(json.dumps(slim, ensure_ascii=False, indent=1), encoding="utf-8")
        print("wrote", q)

    ok = all(ok for _, ok, _ in ck)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
