"""37편 게이트 — 동결 시작 문의 단계 문턱(관측 나이에 따라 Q12→Q10→Q8)을 한 화면에.

· setup    — 환경 · 상수(RAMP 40→12 · 65→10 · 115→8 · 수명 200/400 · 첫 체크 40) ·
             추천 FSR · FLAGS37 47키 · 표본 수 · 결정론
· calib    — 문턱표: 2.0σ pass_th 0.0(n=40·65·90) → 5.0(115) → 2.0(190) ·
             2.5σ 8.5(40) → 31.5(65) → 76.5(115) · 3.0σ 72.0(40) → 99.0(65) → 100.0(115)
· strength — gap 700 세기: 3.0σ FS10 1.6496 → FSR 1.6312 · 1.0σ det2 95.0(FS10 96.67)
· bnd      — 큰 계단 3.0σ: gap 1,300 FS10 1.7388 → FSR 1.6935 · 1,400 0.4167 → 0.1889 ·
             1,500 0.65 → 0.0944 · 300~1,100 평균 1.8617 → 1.8066 · 13 gap 중 12 승 1 패
· single   — 단일 계단 2.5σ FS10 1.6178/5.5944 → FSR 0.808/1.8944(승격 0.40 → 0.77 ·
             n 115) · 2.0σ FSR 1.308(승격 0.03 · FS 0.13) · 3.0σ 0.7775 → 0.7678
· revert   — 되돌림 3.0σ FS10 2.3373/1.0759 → FSR 2.1239/0.8575 · 2.0σ 2.6877 → 2.6062
· loop     — 조용한 4 그대로 · step 1.2841 → 1.2312 · step_two 2.4391 → 2.3428 ·
             step_clear 1.0884 → 1.1116 · drift_step 1.3826 → 1.408(알람이 오른 행)
· varf     — var_step 1.4 → 1.3772 · var_step_3 0.8536 → 0.7975 · var_step_g700 1.9478 →
             1.9083 · 33행 종합 승/무/패 26/4/3 · 평균 1.6520 → 1.5815

  python3 experiments/physical_ai/day37/gate37.py --json <run.json>
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

sys.dont_write_bytecode = True

_ROOT = Path(__file__).resolve().parents[3]
try:  # 저장소 안에서 패키지로 불릴 때
    from experiments.physical_ai.day37 import fs_ramp as S37
except ImportError:  # 스크립트로 직접 실행할 때
    if str(_ROOT) not in sys.path:
        sys.path.insert(0, str(_ROOT))
    from experiments.physical_ai.day37 import fs_ramp as S37  # type: ignore

BASE = "S100RK_F1200"
P35 = "S100RK_P_F1200"
FS10 = "S100RK_FS10_F1200"
FS8 = "S100RK_FS_F1200"
FSR = "S100RK_FSR_F1200"
FSR2 = "S100RK_FSR2_F1200"
FSR3 = "S100RK_FSR3_F1200"
H400 = "S100RK_FSRH400_F1200"
FS12 = "S100RK_FS12_F1200"
FSA = "S100RK_FSA_F1200"
FS6 = "S100RK_FS6_F1200"
CORE = (BASE, P35, FS10, FS8, FSR, FSR2, FSR3, H400)
STRENGTH = CORE + (FS12, FSA, FS6)
CLEAN = ("null", "drift_002", "drift_004", "var_drift")


def _pack(checks: list[tuple[str, bool, Any]]) -> dict[str, Any]:
    passed = sum(1 for _, ok, _ in checks if ok)
    return {
        "passed": passed,
        "total": len(checks),
        "green": passed == len(checks),
        "checks": [
            {"label": lbl, "ok": bool(ok), "value": v} for lbl, ok, v in checks
        ],
    }


def _row(rows: list[dict[str, Any]], **match: Any) -> dict[str, Any]:
    for x in rows:
        if all(x.get(k) == v for k, v in match.items()):
            return x
    raise KeyError(match)


def _bnd(res: dict[str, Any], gap: int, policy: str) -> dict[str, Any]:
    return _row(res["boundary"]["rows"], gap=gap, policy=policy)


def _st(res: dict[str, Any], amp: float, policy: str) -> dict[str, Any]:
    return _row(res["strength"]["rows"], amp2=amp, policy=policy)


def _sg(res: dict[str, Any], amp: float, policy: str) -> dict[str, Any]:
    return _row(res["single"]["rows"], amp2=amp, policy=policy)


def _rv(res: dict[str, Any], amp: float, policy: str) -> dict[str, Any]:
    return _row(res["revert"]["rows"], amp2=amp, policy=policy)


def _lp(res: dict[str, Any], scen: str, policy: str) -> dict[str, Any]:
    return _row(res["loop"]["rows"], scenario=scen, policy=policy)


def _vf(res: dict[str, Any], scen: str, policy: str) -> dict[str, Any]:
    return _row(res["varfreeze"]["rows"], scenario=scen, policy=policy)


def _cal(res: dict[str, Any], amp: float, n: int) -> dict[str, Any]:
    return _row(res["calibration"]["rows"], amp=amp, n=n)


def _near(a: Any, b: float, tol: float = 1e-4) -> bool:
    return a is not None and abs(float(a) - b) < tol


def _scenario_rows(res: dict[str, Any]) -> list[tuple[str, dict[str, Any]]]:
    """여섯 시나리오 갈래의 (갈래, 행) — 정책 1개당 33행."""
    out: list[tuple[str, dict[str, Any]]] = []
    for key in ("strength", "boundary", "single", "revert", "loop", "varfreeze"):
        for r in res[key]["rows"]:
            out.append((key, r))
    return out


def _pairwise(res: dict[str, Any], a: str, b: str) -> tuple[int, int, int]:
    """33행에서 정책 a 의 alarm_pct 가 b 보다 낮은/같은/높은 행 수."""
    by: dict[tuple[str, Any], dict[str, dict[str, Any]]] = {}
    for key, r in _scenario_rows(res):
        ident = (
            r.get("gap"),
            r.get("amp2"),
            r.get("scenario"),
        )
        by.setdefault((key, ident), {})[r["policy"]] = r
    wins = ties = losses = 0
    for pols in by.values():
        x, y = pols[a]["alarm_pct"], pols[b]["alarm_pct"]
        wins += int(x < y)
        ties += int(x == y)
        losses += int(x > y)
    return wins, ties, losses


def _mean_alarm(res: dict[str, Any], policy: str) -> float:
    vals = [r["alarm_pct"] for _, r in _scenario_rows(res) if r["policy"] == policy]
    return round(sum(vals) / len(vals), 4)


# ═══════════════════════════════════════════════════════════════════════════
# A. 설정 · 상수 · 정책 · 결정론
# ═══════════════════════════════════════════════════════════════════════════
def setup_gate(res: dict[str, Any]) -> dict[str, Any]:
    env, c, smp = res["env"], res["constants"], res["samples"]
    import numpy as np

    fp_calc = S37._skeleton(res["seeds"]["base"])["determinism"]
    fl = S37.FLAGS37
    new_names = (FSR, FSR2, FSR3, H400)
    ramp_ok = all(fl[n]["fs"] == "ramp" for n in new_names)
    other_same = all(fl[k] == S37.FLAGS36[k] for k in S37.FLAGS36)
    th = [float(S37.ramp_threshold(n, S37.RAMP_STAGES)) for n in (15, 40, 65)]
    th_b = [float(S37.ramp_threshold(n, S37.RAMP_STAGES)) for n in (90, 115, 190)]
    th_ok = (
        np.isinf(th[0])
        and th[1:] == [12.0, 10.0]
        and th_b == [10.0, 8.0, 8.0]
    )
    seeds = res["seeds"]
    checks = [
        (
            "환경 — Linux x86_64 · CPython 3.12.x · numpy 2.5.4 · 4 vCPU",
            env["machine"] == "x86_64"
            and env["python"].startswith("3.12")
            and env["numpy"] == "2.5.4"
            and env["cpu"] == 4,
            f"{env['machine']} · {env['python']} · "
            f"numpy {env['numpy']} · {env['cpu']} vCPU",
        ),
        (
            "상수 — RAMP_STAGES (40→12 · 65→10 · 115→8) · RAMP2 (40→12 · 115→8) · "
            "RAMP3 (40→10 · 115→8) · 수명 200/400 · 첫 체크 n=40 · 추천 FSR",
            S37.RAMP_STAGES == ((40, 12.0), (65, 10.0), (115, 8.0))
            and S37.RAMP2_STAGES == ((40, 12.0), (115, 8.0))
            and S37.RAMP3_STAGES == ((40, 10.0), (115, 8.0))
            and S37.RAMP_HORIZON == 200
            and S37.H400_HORIZON == 400
            and S37.RAMP_MIN_N == 40
            and S37.RAMP_THS == (8.0, 10.0, 12.0)
            and S37.REC37 == FSR
            and c["ramp_stages"] == [[40, 12.0], [65, 10.0], [115, 8.0]]
            and c["ramp_horizon"] == 200
            and c["h400_horizon"] == 400
            and c["rec_pol"] == FSR,
            f"stages {c['ramp_stages']} · hor {c['ramp_horizon']}/"
            f"{c['h400_horizon']} · rec {c['rec_pol']}",
        ),
        (
            "정책 — FLAGS37 47키 · 신규 4정책 fs=ramp · 나머지 43키 FLAGS36 과 같음 · "
            "문턱표 n=15 inf · 40 12 · 65 10 · 90 10 · 115 8 · 190 8",
            len(fl) == 47
            and ramp_ok
            and other_same
            and th_ok
            and fl[FSR]["fs_ramp"] == S37.RAMP_STAGES
            and fl[FSR]["fs_horizon"] == 200
            and fl[H400]["fs_horizon"] == 400
            and fl[FSR]["promo"] == "threshold"
            and fl[FSR]["q_th"] == 8.0
            and fl[FSR]["p_safe"] == 25
            and fl[FS10]["fs"] == "threshold"
            and fl[FS10]["fs_qth"] == 10.0,
            f"keys {len(fl)} · FSR fs {fl[FSR]['fs']} "
            f"hor {fl[FSR]['fs_horizon']} · FS10 fs {fl[FS10]['fs']} "
            f"q {fl[FS10]['fs_qth']}",
        ),
        (
            "코어 8정책 · 세기 11정책 · run.json core_pol·strength_pol 일치",
            tuple(c["core_pol"]) == CORE
            and tuple(c["strength_pol"]) == STRENGTH
            and c["core_pol"] == list(S37.CORE37)
            and c["strength_pol"] == list(S37.STRENGTH_POL37)
            and len(CORE) == 8
            and len(STRENGTH) == 11,
            f"core {len(c['core_pol'])} · strength {len(c['strength_pol'])}",
        ),
        (
            "표본 수 — 교정 1,200스트림 · 8,400점검 · 틱 12,144,000 / 28,704,000 / "
            "6,624,000 / 4,416,000 / 17,664,000 / 6,624,000",
            smp["calibration_streams"] == 1200
            and smp["calibration_checks"] == 8400
            and smp["strength_ticks"] == 12144000
            and smp["boundary_ticks"] == 28704000
            and smp["single_ticks"] == 6624000
            and smp["revert_ticks"] == 4416000
            and smp["loop_ticks"] == 17664000
            and smp["varfreeze_ticks"] == 6624000,
            f"cal {smp['calibration_streams']}s/{smp['calibration_checks']}c · "
            f"bnd {smp['boundary_ticks']:,} · str {smp['strength_ticks']:,}",
        ),
        (
            "결정론 — 저장 지문 = 재계산 지문 · 기본 씨드 291001 · 씨드 8종 고정 · "
            "cal_ns 7개(15·40·65·90·115·140·190)",
            res["determinism"] == fp_calc
            and seeds["base"] == 291001
            and seeds["calibration"] == 291701
            and seeds["loop"] == 291301
            and c["cal_ns"] == [15, 40, 65, 90, 115, 140, 190]
            and c["cal_n"] == 200
            and c["cal_t0"] == 1000
            and c["cal_tfz"] == 1050,
            f"d2 {res['determinism']['d2_mean_16x120']} · "
            f"lag1 {res['determinism']['lag1_mean']} · ns {c['cal_ns']}",
        ),
    ]
    return _pack(checks)


# ═══════════════════════════════════════════════════════════════════════════
# B. 교정 — 문턱표와 세기별 통과율
# ═══════════════════════════════════════════════════════════════════════════
def calib_gate(res: dict[str, Any]) -> dict[str, Any]:
    c = res["calibration"]
    th_exp = {15: None, 40: 12.0, 65: 10.0, 90: 10.0, 115: 8.0, 140: 8.0, 190: 8.0}
    th_ok = all(r["th"] == th_exp[r["n"]] for r in c["rows"])

    def _pt(amp: float, n: int) -> float:
        return float(_cal(res, amp, n)["pass_th"])

    null_ok = all(
        _cal(res, 0.0, n)["pass_th"] in (0.0, None)
        and _cal(res, 0.0, n)["q50"] <= 0.66
        for n in c["ns"]
    )
    lo_ok = all(_pt(a, n) == 0.0 for a in (1.0, 1.5) for n in c["ns"] if n >= 40)
    p20 = [_pt(2.0, n) for n in (40, 65, 90, 115, 140, 190)]
    p25 = [_pt(2.5, n) for n in (40, 65, 90, 115, 140, 190)]
    p30 = [_pt(3.0, n) for n in (40, 65, 90, 115, 140, 190)]
    ov = _cal(res, 2.0, 40)["pass"]
    checks = [
        (
            "0σ — q50 ≤ 0.66 · 문턱 통과 0.0 %(n=15 는 아직 문턱 없음)",
            null_ok and _cal(res, 0.0, 40)["q50"] == 0.31,
            f"q50 n=40 {_cal(res, 0.0, 40)['q50']} · "
            f"n=190 {_cal(res, 0.0, 190)['q50']}",
        ),
        (
            "2.0σ — q50 6.05(n=40) · pass_th n=40/65/90 0.0 → 115 5.0 · 140 4.0 · "
            "190 2.0",
            [round(x) for x in p20] == [0, 0, 0, 5, 4, 2]
            and _cal(res, 2.0, 40)["q50"] == 6.05
            and _cal(res, 2.0, 40)["pass"]["8"] == 13.0
            and _cal(res, 2.0, 40)["pass"]["10"] == 0.5,
            f"pass_th {p20} · pass8@40 {_cal(res, 2.0, 40)['pass']['8']}",
        ),
        (
            "2.5σ — pass_th 8.5(40·Q12) → 31.5(65·Q10) → 28.0(90) → 76.5(115·Q8) → "
            "78.5(140) → 78.5(190) · q50 9.21(40)",
            [round(x) for x in p25] == [8, 32, 28, 76, 78, 78]
            and round(p25[0], 1) == 8.5
            and p25[1] == 31.5
            and p25[2] == 28.0
            and p25[3] == 76.5
            and p25[4] == 78.5
            and p25[5] == 78.5
            and _cal(res, 2.5, 40)["q50"] == 9.21,
            f"pass_th {p25} · q50@40 {_cal(res, 2.5, 40)['q50']}",
        ),
        (
            "3.0σ — pass_th 72.0(40·Q12) → 99.0(65·Q10) → 99.0(90) → 100.0(115·140·190)"
            " · q50 13.39(40)",
            p30 == [72.0, 99.0, 99.0, 100.0, 100.0, 100.0]
            and _cal(res, 3.0, 40)["q50"] == 13.39
            and _cal(res, 3.0, 40)["pass"]["10"] == 97.0
            and _cal(res, 3.0, 65)["pass"]["10"] == 99.0,
            f"pass_th {p30} · q50@40 {_cal(res, 3.0, 40)['q50']}",
        ),
        (
            "1.0σ · 1.5σ — 전 n 문턱 통과 0.0 % · 1.5σ max 5.45(n=40)",
            lo_ok
            and _cal(res, 1.5, 40)["max"] == 5.45
            and _cal(res, 1.0, 40)["max"] == 3.98,
            f"1.5σ max@40 {_cal(res, 1.5, 40)['max']} · "
            f"1.0σ max@40 {_cal(res, 1.0, 40)['max']}",
        ),
        (
            "문턱표 — 전 세기 행 th = None/12/10/10/8/8/8 · calibration.ramp_stages = "
            "RAMP_STAGES",
            th_ok
            and c["ramp_stages"] == [list(x) for x in S37.RAMP_STAGES]
            and len(c["rows"]) == 6 * 7,
            f"rows {len(c['rows'])} · th {[r['th'] for r in c['rows'][:7]]}",
        ),
        (
            "36편 겹침 — (2.0,40) pass 52.5/13.0/0.5/0.0 · (2.5,40) pass8 73.0 · "
            "(3.0,115) pass10 99.5 · (3.0,190) pass12 80.5",
            ov == {"6": 52.5, "8": 13.0, "10": 0.5, "12": 0.0}
            and _cal(res, 2.5, 40)["pass"]["8"] == 73.0
            and _cal(res, 3.0, 115)["pass"]["10"] == 99.5
            and _cal(res, 3.0, 190)["pass"]["12"] == 80.5
            and _cal(res, 2.5, 115)["q50"] == 9.01,
            f"(2.0,40) {ov} · (3.0,190) pass12 "
            f"{_cal(res, 3.0, 190)['pass']['12']}",
        ),
    ]
    return _pack(checks)


# ═══════════════════════════════════════════════════════════════════════════
# C. 세기 스윕 — gap 700틱 · 1.0~3.0σ × 11정책
# ═══════════════════════════════════════════════════════════════════════════
def strength_gate(res: dict[str, Any]) -> dict[str, Any]:
    f3, d3 = _st(res, 3.0, FSR), _st(res, 3.0, FS10)
    f2, d2 = _st(res, 2.0, FSR), _st(res, 2.0, FS10)
    f15, d15 = _st(res, 1.5, FSR), _st(res, 1.5, FS10)
    f1, d1 = _st(res, 1.0, FSR), _st(res, 1.0, FS10)
    lower_all = all(
        _st(res, a, FSR)["alarm_pct"] < _st(res, a, FS10)["alarm_pct"]
        for a in (1.0, 1.5, 2.0, 3.0)
    )
    fs12 = {a: _st(res, a, FS12) for a in (1.0, 1.5, 2.0, 3.0)}
    p = {a: _st(res, a, P35) for a in (1.0, 1.5, 2.0, 3.0)}
    fs12_ok = all(
        fs12[a]["alarm_pct"] == p[a]["alarm_pct"]
        and fs12[a]["fs_promo_per_episode"] == 0.0
        for a in (1.0, 1.5, 2.0, 3.0)
    )
    checks = [
        (
            "3.0σ — FS10 1.6496/0.1778(fs 0.1) → FSR 1.6312/0.1833 · fs 0.15 · "
            "promo 0.93 · q 10.24~14.78 · n 40 · S100RK 7.421/22.4611 · P 1.7957/0.15",
            f3["alarm_pct"] == 1.6312
            and f3["late2_alarm_pct"] == 0.1833
            and f3["fs_promo_per_episode"] == 0.15
            and f3["promo_per_episode"] == 0.93
            and f3["fs_promo_q_min"] == 10.24
            and f3["fs_promo_q_max"] == 14.78
            and f3["fs_promo_n_median"] == 40.0
            and d3["alarm_pct"] == 1.6496
            and d3["fs_promo_per_episode"] == 0.1
            and _st(res, 3.0, BASE)["alarm_pct"] == 7.421
            and _st(res, 3.0, BASE)["late2_alarm_pct"] == 22.4611
            and _st(res, 3.0, P35)["alarm_pct"] == 1.7957
            and _st(res, 3.0, P35)["late2_alarm_pct"] == 0.15
            and _st(res, 3.0, FS8)["alarm_pct"] == 1.4728,
            f"FSR {f3['alarm_pct']}/{f3['late2_alarm_pct']} fs "
            f"{f3['fs_promo_per_episode']} · FS10 {d3['alarm_pct']}",
        ),
        (
            "2.0σ — FS10 2.7149/4.3778 → FSR 2.6627/4.3056(fs 0.08) · FS 2.4906 · "
            "P 2.85",
            f2["alarm_pct"] == 2.6627
            and f2["late2_alarm_pct"] == 4.3056
            and f2["fs_promo_per_episode"] == 0.08
            and d2["alarm_pct"] == 2.7149
            and _st(res, 2.0, FS8)["alarm_pct"] == 2.4906
            and p[2.0]["alarm_pct"] == 2.85,
            f"FSR {f2['alarm_pct']} · FS10 {d2['alarm_pct']} · "
            f"FS {_st(res, 2.0, FS8)['alarm_pct']}",
        ),
        (
            "1.5σ — FS10 1.9174 → FSR 1.8848/1.7389(det2 98.33) · FS 1.7127 · "
            "FS6 1.1149(det2 93.33) · FSA 0.2717(det2 78.33)",
            f15["alarm_pct"] == 1.8848
            and f15["late2_alarm_pct"] == 1.7389
            and f15["detect2_200_pct"] == 98.33
            and d15["alarm_pct"] == 1.9174
            and _st(res, 1.5, FS8)["alarm_pct"] == 1.7127
            and _st(res, 1.5, FS6)["alarm_pct"] == 1.1149
            and _st(res, 1.5, FS6)["detect2_200_pct"] == 93.33
            and _st(res, 1.5, FSA)["alarm_pct"] == 0.2717
            and _st(res, 1.5, FSA)["detect2_200_pct"] == 78.33,
            f"FSR {f15['alarm_pct']}/{f15['late2_alarm_pct']} det2 "
            f"{f15['detect2_200_pct']}",
        ),
        (
            "1.0σ 검출 — FSR 2.6938(det2 95.0) · FS10 2.7196(96.67) · FS 2.3047(90.0) "
            "· FS12 3.0736(100.0) · FS6 1.1228(73.33) · FSA 0.2373(45.0)",
            f1["alarm_pct"] == 2.6938
            and f1["detect2_200_pct"] == 95.0
            and d1["alarm_pct"] == 2.7196
            and d1["detect2_200_pct"] == 96.67
            and _st(res, 1.0, FS8)["alarm_pct"] == 2.3047
            and _st(res, 1.0, FS8)["detect2_200_pct"] == 90.0
            and fs12[1.0]["alarm_pct"] == 3.0736
            and fs12[1.0]["detect2_200_pct"] == 100.0
            and _st(res, 1.0, FS6)["alarm_pct"] == 1.1228
            and _st(res, 1.0, FS6)["detect2_200_pct"] == 73.33
            and _st(res, 1.0, FSA)["alarm_pct"] == 0.2373
            and _st(res, 1.0, FSA)["detect2_200_pct"] == 45.0,
            f"FSR det2 {f1['detect2_200_pct']} · FS10 {d1['detect2_200_pct']} · "
            f"FS {_st(res, 1.0, FS8)['detect2_200_pct']}",
        ),
        (
            "FSR < FS10 — 네 세기 4/4 행에서 알람이 낮다",
            lower_all,
            " / ".join(
                f"{a}σ {_st(res, a, FS10)['alarm_pct']} → "
                f"{_st(res, a, FSR)['alarm_pct']}"
                for a in (1.0, 1.5, 2.0, 3.0)
            ),
        ),
        (
            "FS12 = P — 3.0σ 1.7957/0.15 · 2.0σ 2.85 · 1.5σ 2.0725 · 1.0σ 3.0736 · "
            "fs 0.0 네 세기 모두",
            fs12_ok
            and fs12[3.0]["late2_alarm_pct"] == 0.15
            and fs12[1.5]["alarm_pct"] == 2.0725,
            f"FS12 3.0σ {fs12[3.0]['alarm_pct']}/{fs12[3.0]['late2_alarm_pct']}",
        ),
        (
            "FSA·FS6 — FSA 3.0σ 0.7543(fs 3.95) · 2.0σ 0.3322(fs 3.92) · "
            "FS6 3.0σ 1.1783(fs 1.05) · 2.0σ 1.3942(fs 0.87)",
            _st(res, 3.0, FSA)["alarm_pct"] == 0.7543
            and _st(res, 3.0, FSA)["fs_promo_per_episode"] == 3.95
            and _st(res, 2.0, FSA)["alarm_pct"] == 0.3322
            and _st(res, 2.0, FSA)["fs_promo_per_episode"] == 3.92
            and _st(res, 3.0, FS6)["alarm_pct"] == 1.1783
            and _st(res, 3.0, FS6)["fs_promo_per_episode"] == 1.05
            and _st(res, 2.0, FS6)["alarm_pct"] == 1.3942
            and _st(res, 2.0, FS6)["fs_promo_per_episode"] == 0.87,
            f"FSA 3.0σ {_st(res, 3.0, FSA)['alarm_pct']} fs "
            f"{_st(res, 3.0, FSA)['fs_promo_per_episode']} · FS6 3.0σ "
            f"{_st(res, 3.0, FS6)['alarm_pct']}",
        ),
    ]
    return _pack(checks)


# ═══════════════════════════════════════════════════════════════════════════
# D. 큰 계단 경계 — gap 300~1,500틱 · 3.0σ × 8정책
# ═══════════════════════════════════════════════════════════════════════════
def boundary_gate(res: dict[str, Any]) -> dict[str, Any]:
    b13, b13d = _bnd(res, 1300, FSR), _bnd(res, 1300, FS10)
    b13p = _bnd(res, 1300, P35)
    gaps = res["boundary"]["gaps"]
    small = [g for g in gaps if g <= 1100]

    def _mean(pol: str, gs: list[int]) -> float:
        return round(sum(_bnd(res, g, pol)["alarm_pct"] for g in gs) / len(gs), 4)

    w = sum(
        _bnd(res, g, FSR)["alarm_pct"] < _bnd(res, g, FS10)["alarm_pct"]
        for g in gaps
    )
    lo = sum(
        _bnd(res, g, FSR)["alarm_pct"] > _bnd(res, g, FS10)["alarm_pct"]
        for g in gaps
    )
    checks = [
        (
            "gap 1,300 — P 8.1308/25.7667(승격 0) → FSR 1.6935/0.2056(fs 1.05 · n 40 · "
            "q 10.35~19.85 · Q12 0.7 · Q10 0.3) · FS10 1.7388/0.1833",
            b13["alarm_pct"] == 1.6935
            and b13["late2_alarm_pct"] == 0.2056
            and b13["fs_promo_per_episode"] == 1.05
            and b13["fs_promo_n_median"] == 40.0
            and b13["fs_promo_q_min"] == 10.35
            and b13["fs_promo_q_max"] == 19.85
            and b13["fs_promo_q12_per_episode"] == 0.7
            and b13["fs_promo_q10_per_episode"] == 0.3
            and b13["detect2_200_pct"] == 100.0
            and b13p["alarm_pct"] == 8.1308
            and b13p["late2_alarm_pct"] == 25.7667
            and b13p["promo_per_episode"] == 0.0
            and b13d["alarm_pct"] == 1.7388
            and b13d["late2_alarm_pct"] == 0.1833,
            f"FSR {b13['alarm_pct']}/{b13['late2_alarm_pct']} · "
            f"FS10 {b13d['alarm_pct']}/{b13d['late2_alarm_pct']}",
        ),
        (
            "gap 1,400 · 1,500 — FSR 1.8301/0.1889 · 1.7228/0.0944 "
            "(FS10 1.8801/0.4167 · 1.8714/0.65)",
            _bnd(res, 1400, FSR)["alarm_pct"] == 1.8301
            and _bnd(res, 1400, FSR)["late2_alarm_pct"] == 0.1889
            and _bnd(res, 1400, FS10)["alarm_pct"] == 1.8801
            and _bnd(res, 1400, FS10)["late2_alarm_pct"] == 0.4167
            and _bnd(res, 1500, FSR)["alarm_pct"] == 1.7228
            and _bnd(res, 1500, FSR)["late2_alarm_pct"] == 0.0944
            and _bnd(res, 1500, FS10)["alarm_pct"] == 1.8714
            and _bnd(res, 1500, FS10)["late2_alarm_pct"] == 0.65,
            f"1,400 {_bnd(res, 1400, FSR)['alarm_pct']} · "
            f"1,500 {_bnd(res, 1500, FSR)['alarm_pct']}",
        ),
        (
            "gap 1,200 — FS10 2.4851/1.8056 → FSR 2.4232/1.6(fs 0.08 · n 115 · "
            "q 8.8) · FS 2.2149/1.6",
            _bnd(res, 1200, FS10)["alarm_pct"] == 2.4851
            and _bnd(res, 1200, FS10)["late2_alarm_pct"] == 1.8056
            and _bnd(res, 1200, FSR)["alarm_pct"] == 2.4232
            and _bnd(res, 1200, FSR)["late2_alarm_pct"] == 1.6
            and _bnd(res, 1200, FSR)["fs_promo_per_episode"] == 0.08
            and _bnd(res, 1200, FSR)["fs_promo_n_median"] == 115.0
            and _bnd(res, 1200, FSR)["fs_promo_q_median"] == 8.8
            and _bnd(res, 1200, FS8)["alarm_pct"] == 2.2149,
            f"FSR {_bnd(res, 1200, FSR)['alarm_pct']}/"
            f"{_bnd(res, 1200, FSR)['late2_alarm_pct']}",
        ),
        (
            "gap 300 · 600 · 700 · 1,000 · 1,100 — FSR 1.9083 · 1.7663 · 1.6312 · "
            "1.929 · 1.779 (FS10 2.0 · 1.8569 · 1.6496 · 2.0072 · 1.8304)",
            _bnd(res, 300, FSR)["alarm_pct"] == 1.9083
            and _bnd(res, 600, FSR)["alarm_pct"] == 1.7663
            and _bnd(res, 700, FSR)["alarm_pct"] == 1.6312
            and _bnd(res, 1000, FSR)["alarm_pct"] == 1.929
            and _bnd(res, 1100, FSR)["alarm_pct"] == 1.779
            and _bnd(res, 300, FS10)["alarm_pct"] == 2.0
            and _bnd(res, 600, FS10)["alarm_pct"] == 1.8569
            and _bnd(res, 700, FS10)["alarm_pct"] == 1.6496
            and _bnd(res, 1000, FS10)["alarm_pct"] == 2.0072
            and _bnd(res, 1100, FS10)["alarm_pct"] == 1.8304,
            f"300 {_bnd(res, 300, FSR)['alarm_pct']} · "
            f"1000 {_bnd(res, 1000, FSR)['alarm_pct']}",
        ),
        (
            "300~1,100 평균 — S100RK 6.0884 · P 1.9011 · FS10 1.8617 → FSR 1.8066 · "
            "FS 1.7343 · 13 gap 평균 FS10 1.9024 → FSR 1.8407",
            _near(_mean(BASE, small), 6.0884)
            and _near(_mean(P35, small), 1.9011)
            and _near(_mean(FS10, small), 1.8617)
            and _near(_mean(FSR, small), 1.8066)
            and _near(_mean(FS8, small), 1.7343)
            and _near(_mean(FS10, gaps), 1.9024)
            and _near(_mean(FSR, gaps), 1.8407),
            f"small FS10 {_mean(FS10, small)} → FSR {_mean(FSR, small)} · "
            f"all13 {_mean(FS10, gaps)} → {_mean(FSR, gaps)}",
        ),
        (
            "FSR vs FS10 13 gap — 12 승 1 패(gap 500 +0.0014: 1.8833 vs 1.8819)",
            w == 12
            and lo == 1
            and _bnd(res, 500, FSR)["alarm_pct"] == 1.8833
            and _bnd(res, 500, FS10)["alarm_pct"] == 1.8819,
            f"wins {w} · losses {lo}",
        ),
        (
            "변형 1,300 — FSR2 1.737/0.2111 · FSR3 1.6605/0.2056 · FSRH400 1.6609/0.2"
            " · FS 1.5406/0.1944 · FS10 1.7388/0.1833",
            _bnd(res, 1300, FSR2)["alarm_pct"] == 1.737
            and _bnd(res, 1300, FSR2)["late2_alarm_pct"] == 0.2111
            and _bnd(res, 1300, FSR3)["alarm_pct"] == 1.6605
            and _bnd(res, 1300, FSR3)["late2_alarm_pct"] == 0.2056
            and _bnd(res, 1300, H400)["alarm_pct"] == 1.6609
            and _bnd(res, 1300, H400)["late2_alarm_pct"] == 0.2
            and _bnd(res, 1300, FS8)["alarm_pct"] == 1.5406
            and _bnd(res, 1300, FS8)["late2_alarm_pct"] == 0.1944
            and _bnd(res, 1300, FS10)["alarm_pct"] == 1.7388
            and _bnd(res, 1300, FS10)["late2_alarm_pct"] == 0.1833,
            f"FSR2 {_bnd(res, 1300, FSR2)['alarm_pct']} · "
            f"FSR3 {_bnd(res, 1300, FSR3)['alarm_pct']} · "
            f"H400 {_bnd(res, 1300, H400)['alarm_pct']}",
        ),
    ]
    return _pack(checks)


# ═══════════════════════════════════════════════════════════════════════════
# E. 단일 계단 — +2.0/2.5/3.0σ 영구 × 8정책
# ═══════════════════════════════════════════════════════════════════════════
def single_gate(res: dict[str, Any]) -> dict[str, Any]:
    f3, d3 = _sg(res, 3.0, FSR), _sg(res, 3.0, FS10)
    f25, d25 = _sg(res, 2.5, FSR), _sg(res, 2.5, FS10)
    f20, d20 = _sg(res, 2.0, FSR), _sg(res, 2.0, FS10)
    checks = [
        (
            "3.0σ — FS10 0.7775/0.9 → FSR 0.7678/0.7056(fs 1.0 · n 40 · Q12 0.67 · "
            "Q10 0.30 · Q8 0.03 · 지연 50 · q 8.89~19.6) · FS 0.7225/0.7111",
            f3["alarm_pct"] == 0.7678
            and f3["late_alarm_pct"] == 0.7056
            and f3["fs_promo_per_episode"] == 1.0
            and f3["fs_promo_n_median"] == 40.0
            and f3["fs_promo_q12_per_episode"] == 0.67
            and f3["fs_promo_q10_per_episode"] == 0.3
            and f3["fs_promo_q8_per_episode"] == 0.03
            and f3["fs_promo_delay_median"] == 50.0
            and f3["fs_promo_q_min"] == 8.89
            and f3["fs_promo_q_max"] == 19.6
            and d3["alarm_pct"] == 0.7775
            and d3["late_alarm_pct"] == 0.9
            and _sg(res, 3.0, FS8)["alarm_pct"] == 0.7225
            and _sg(res, 3.0, FS8)["late_alarm_pct"] == 0.7111
            and _sg(res, 3.0, FSR3)["alarm_pct"] == 0.7355,
            f"FSR {f3['alarm_pct']}/{f3['late_alarm_pct']} · "
            f"FS10 {d3['alarm_pct']}/{d3['late_alarm_pct']}",
        ),
        (
            "2.5σ — FS10 1.6178/5.5944(fs 0.4) → FSR 0.808/1.8944(fs 0.77 · n 115 · "
            "Q12 0.07 · Q10 0.25 · Q8 0.45 · 지연 125 · q 8.02~14.55) · "
            "FS 0.5696/1.2222",
            f25["alarm_pct"] == 0.808
            and f25["late_alarm_pct"] == 1.8944
            and f25["fs_promo_per_episode"] == 0.77
            and f25["fs_promo_n_median"] == 115.0
            and f25["fs_promo_q12_per_episode"] == 0.07
            and f25["fs_promo_q10_per_episode"] == 0.25
            and f25["fs_promo_q8_per_episode"] == 0.45
            and f25["fs_promo_delay_median"] == 125.0
            and f25["fs_promo_q_min"] == 8.02
            and f25["fs_promo_q_max"] == 14.55
            and d25["alarm_pct"] == 1.6178
            and d25["late_alarm_pct"] == 5.5944
            and d25["fs_promo_per_episode"] == 0.4
            and _sg(res, 2.5, FS8)["alarm_pct"] == 0.5696
            and _sg(res, 2.5, FS8)["late_alarm_pct"] == 1.2222
            and _sg(res, 2.5, FSR2)["alarm_pct"] == 0.8409
            and _sg(res, 2.5, FSR3)["alarm_pct"] == 0.7819
            and _sg(res, 2.5, H400)["alarm_pct"] == 0.7167
            and _sg(res, 2.5, H400)["late_alarm_pct"] == 1.4333,
            f"FSR {f25['alarm_pct']}/{f25['late_alarm_pct']} fs "
            f"{f25['fs_promo_per_episode']} · FS10 {d25['alarm_pct']}/"
            f"{d25['late_alarm_pct']}",
        ),
        (
            "2.5σ 동결 — FS10 동결 18.23 % · 길이 887.3틱 → FSR 8.59 % · 589.1틱 "
            "(frozen 100.0 · detect 100.0 · q 중앙 9.35)",
            d25["freeze_pct"] == 18.23
            and d25["mean_freeze_len"] == 887.3
            and f25["freeze_pct"] == 8.59
            and f25["mean_freeze_len"] == 589.1
            and f25["frozen_pct"] == 100.0
            and f25["detect_200_pct"] == 100.0
            and f25["fs_promo_q_median"] == 9.35,
            f"freeze {d25['freeze_pct']} → {f25['freeze_pct']} · len "
            f"{d25['mean_freeze_len']} → {f25['mean_freeze_len']}",
        ),
        (
            "2.0σ — FS10 1.3696(fs 0.0) → FSR 1.308(fs 0.03 · n 115 · Q8 0.03) vs FS "
            "1.1333(fs 0.13) · FSR2·FSR3 1.308 · H400 1.2797",
            d20["alarm_pct"] == 1.3696
            and d20["fs_promo_per_episode"] == 0.0
            and f20["alarm_pct"] == 1.308
            and f20["fs_promo_per_episode"] == 0.03
            and f20["fs_promo_n_median"] == 115.0
            and f20["fs_promo_q8_per_episode"] == 0.03
            and _sg(res, 2.0, FS8)["alarm_pct"] == 1.1333
            and _sg(res, 2.0, FS8)["fs_promo_per_episode"] == 0.13
            and _sg(res, 2.0, FSR2)["alarm_pct"] == 1.308
            and _sg(res, 2.0, FSR3)["alarm_pct"] == 1.308
            and _sg(res, 2.0, H400)["alarm_pct"] == 1.2797,
            f"FSR {f20['alarm_pct']} fs {f20['fs_promo_per_episode']} · "
            f"FS {_sg(res, 2.0, FS8)['alarm_pct']} fs "
            f"{_sg(res, 2.0, FS8)['fs_promo_per_episode']}",
        ),
        (
            "변형 — 2.5σ FSR2 0.8409 · FSR3 0.7819 · H400 0.7167/1.4333(fs 0.82) · "
            "2.0σ H400 1.2797(fs 0.05)",
            _sg(res, 2.5, FSR2)["alarm_pct"] == 0.8409
            and _sg(res, 2.5, FSR3)["alarm_pct"] == 0.7819
            and _sg(res, 2.5, H400)["alarm_pct"] == 0.7167
            and _sg(res, 2.5, H400)["late_alarm_pct"] == 1.4333
            and _sg(res, 2.5, H400)["fs_promo_per_episode"] == 0.82
            and _sg(res, 2.0, H400)["alarm_pct"] == 1.2797
            and _sg(res, 2.0, H400)["fs_promo_per_episode"] == 0.05,
            f"FSR2 2.5σ {_sg(res, 2.5, FSR2)['alarm_pct']} · FSR3 "
            f"{_sg(res, 2.5, FSR3)['alarm_pct']} · H400 "
            f"{_sg(res, 2.5, H400)['alarm_pct']}",
        ),
        (
            "문턱 사다리 — 3.0σ Q12 0.67 → Q10 0.30 → Q8 0.03 · 2.5σ Q12 0.07 → "
            "Q10 0.25 → Q8 0.45 · 2.0σ Q8 0.03",
            f3["fs_promo_q12_per_episode"] > f25["fs_promo_q12_per_episode"]
            and f25["fs_promo_q8_per_episode"] > f25["fs_promo_q10_per_episode"]
            and f25["fs_promo_q10_per_episode"] > f25["fs_promo_q12_per_episode"]
            and f20["fs_promo_q12_per_episode"] == 0.0
            and f20["fs_promo_q10_per_episode"] == 0.0,
            f"3.0σ Q12/Q10/Q8 {f3['fs_promo_q12_per_episode']}/"
            f"{f3['fs_promo_q10_per_episode']}/{f3['fs_promo_q8_per_episode']}",
        ),
    ]
    return _pack(checks)


# ═══════════════════════════════════════════════════════════════════════════
# F. 되돌림 — 800틱 뒤 원래대로 (2.0/3.0σ)
# ═══════════════════════════════════════════════════════════════════════════
def revert_gate(res: dict[str, Any]) -> dict[str, Any]:
    f3, d3 = _rv(res, 3.0, FSR), _rv(res, 3.0, FS10)
    f2, d2 = _rv(res, 2.0, FSR), _rv(res, 2.0, FS10)
    checks = [
        (
            "3.0σ — P 6.5105/15.7575 → FS10 2.3373/1.0759(fs 0.67 · 재무장 76.7) → "
            "FSR 2.1239/0.8575(fs 0.90 · 재무장 78.3) · FS 1.9895/0.8557 · "
            "S100RK 6.9844/5.9607",
            _rv(res, 3.0, P35)["alarm_pct"] == 6.5105
            and _rv(res, 3.0, P35)["post_clear_alarm_pct"] == 15.7575
            and d3["alarm_pct"] == 2.3373
            and d3["post_clear_alarm_pct"] == 1.0759
            and d3["fs_promo_per_episode"] == 0.67
            and d3["rearm_pct"] == 76.7
            and f3["alarm_pct"] == 2.1239
            and f3["post_clear_alarm_pct"] == 0.8575
            and f3["fs_promo_per_episode"] == 0.9
            and f3["rearm_pct"] == 78.3
            and _rv(res, 3.0, FS8)["alarm_pct"] == 1.9895
            and _rv(res, 3.0, FS8)["post_clear_alarm_pct"] == 0.8557
            and _rv(res, 3.0, BASE)["alarm_pct"] == 6.9844
            and _rv(res, 3.0, BASE)["post_clear_alarm_pct"] == 5.9607,
            f"FSR {f3['alarm_pct']}/{f3['post_clear_alarm_pct']} · "
            f"FS10 {d3['alarm_pct']}/{d3['post_clear_alarm_pct']}",
        ),
        (
            "3.0σ FSR — late2 0.1722 · promo 1.18 · 검출 100.0 · Q12 0.48 · Q10 0.20 "
            "· Q8 0.02 · n 40 · q 9.52~20.71",
            f3["late2_alarm_pct"] == 0.1722
            and f3["promo_per_episode"] == 1.18
            and f3["detect_200_pct"] == 100.0
            and f3["fs_promo_q12_per_episode"] == 0.48
            and f3["fs_promo_q10_per_episode"] == 0.2
            and f3["fs_promo_q8_per_episode"] == 0.02
            and f3["fs_promo_n_median"] == 40.0
            and f3["fs_promo_q_min"] == 9.52
            and f3["fs_promo_q_max"] == 20.71,
            f"late2 {f3['late2_alarm_pct']} · promo {f3['promo_per_episode']}",
        ),
        (
            "2.0σ — FS10 2.6877/1.2486(fs 0.02) → FSR 2.6062/1.2467(fs 0.07) · "
            "FS 2.3877/0.8831 · P 2.7232 · S100RK 2.5337",
            d2["alarm_pct"] == 2.6877
            and d2["post_clear_alarm_pct"] == 1.2486
            and d2["fs_promo_per_episode"] == 0.02
            and f2["alarm_pct"] == 2.6062
            and f2["post_clear_alarm_pct"] == 1.2467
            and f2["fs_promo_per_episode"] == 0.07
            and _rv(res, 2.0, FS8)["alarm_pct"] == 2.3877
            and _rv(res, 2.0, FS8)["post_clear_alarm_pct"] == 0.8831
            and _rv(res, 2.0, P35)["alarm_pct"] == 2.7232
            and _rv(res, 2.0, BASE)["alarm_pct"] == 2.5337,
            f"FSR {f2['alarm_pct']} · FS10 {d2['alarm_pct']}",
        ),
        (
            "FSR < FS10 두 세기 모두",
            f3["alarm_pct"] < d3["alarm_pct"] and f2["alarm_pct"] < d2["alarm_pct"],
            f"3.0σ {d3['alarm_pct']} → {f3['alarm_pct']} · "
            f"2.0σ {d2['alarm_pct']} → {f2['alarm_pct']}",
        ),
        (
            "재무장 — FS10 76.7 → FSR 78.3(3.0σ) · 81.7 → 81.7(2.0σ) · "
            "FSR2 2.1583 · FSR3 2.1011(3.0σ)",
            d2["rearm_pct"] == 81.7
            and f2["rearm_pct"] == 81.7
            and _rv(res, 3.0, FSR2)["alarm_pct"] == 2.1583
            and _rv(res, 3.0, FSR3)["alarm_pct"] == 2.1011
            and _rv(res, 3.0, FSR3)["post_clear_alarm_pct"] == 0.8593,
            f"rearm 3.0σ {d3['rearm_pct']} → {f3['rearm_pct']} · "
            f"FSR3 {_rv(res, 3.0, FSR3)['alarm_pct']}",
        ),
    ]
    return _pack(checks)


# ═══════════════════════════════════════════════════════════════════════════
# G. 폐루프 — 8정책 × 8시나리오
# ═══════════════════════════════════════════════════════════════════════════
def loop_gate(res: dict[str, Any]) -> dict[str, Any]:
    quiet_ok = True
    for sc, val in zip(CLEAN, (0.1355, 0.2395, 0.9442, 0.2797), strict=True):
        for pol in CORE:
            r = _lp(res, sc, pol)
            quiet_ok = quiet_ok and r["alarm_pct"] == val
            quiet_ok = quiet_ok and r["fs_promo_per_episode"] == 0.0
    w, t, lo_all = _pairwise(res, FSR, FS10)
    # 폐루프 8행만 따로 센다
    lw = sum(
        _lp(res, sc, FSR)["alarm_pct"] < _lp(res, sc, FS10)["alarm_pct"]
        for sc in ("null", "drift_002", "drift_004", "var_drift", "step",
                   "step_clear", "drift_step", "step_two")
    )
    ll = sum(
        _lp(res, sc, FSR)["alarm_pct"] > _lp(res, sc, FS10)["alarm_pct"]
        for sc in ("null", "drift_002", "drift_004", "var_drift", "step",
                   "step_clear", "drift_step", "step_two")
    )
    checks = [
        (
            "조용한 4시나리오 — null 0.1355 · drift_002 0.2395 · drift_004 0.9442 · "
            "var_drift 0.2797 FS 계열 8정책 모두 같다(승격 0)",
            quiet_ok,
            " / ".join(f"{sc} {_lp(res, sc, FSR)['alarm_pct']}" for sc in CLEAN),
        ),
        (
            "step — FS10 1.2841(fs 0.02) → FSR 1.2312(fs 0.05 · n 115 · Q8 0.05) · "
            "FS 1.1522 · FSR3 1.1888 · 검출 100.0",
            _lp(res, "step", FS10)["alarm_pct"] == 1.2841
            and _lp(res, "step", FS10)["fs_promo_per_episode"] == 0.02
            and _lp(res, "step", FSR)["alarm_pct"] == 1.2312
            and _lp(res, "step", FSR)["fs_promo_per_episode"] == 0.05
            and _lp(res, "step", FSR)["fs_promo_n_median"] == 115.0
            and _lp(res, "step", FSR)["fs_promo_q8_per_episode"] == 0.05
            and _lp(res, "step", FS8)["alarm_pct"] == 1.1522
            and _lp(res, "step", FSR3)["alarm_pct"] == 1.1888
            and _lp(res, "step", FSR)["detect_200_pct"] == 100.0,
            f"FS10 {_lp(res, 'step', FS10)['alarm_pct']} → FSR "
            f"{_lp(res, 'step', FSR)['alarm_pct']}",
        ),
        (
            "step_clear — FS10 1.0884/0.2646 → FSR 1.1116/0.4277(알람이 오른 행) · "
            "FS 0.9917/0.4712 · 재무장 95.0 → 90.0",
            _lp(res, "step_clear", FS10)["alarm_pct"] == 1.0884
            and _lp(res, "step_clear", FS10)["post_clear_alarm_pct"] == 0.2646
            and _lp(res, "step_clear", FSR)["alarm_pct"] == 1.1116
            and _lp(res, "step_clear", FSR)["post_clear_alarm_pct"] == 0.4277
            and _lp(res, "step_clear", FS8)["alarm_pct"] == 0.9917
            and _lp(res, "step_clear", FS8)["post_clear_alarm_pct"] == 0.4712
            and _lp(res, "step_clear", FS10)["rearm_pct"] == 95.0
            and _lp(res, "step_clear", FSR)["rearm_pct"] == 90.0,
            f"FSR {_lp(res, 'step_clear', FSR)['alarm_pct']}/"
            f"{_lp(res, 'step_clear', FSR)['post_clear_alarm_pct']}",
        ),
        (
            "drift_step — FS10 1.3826(96.67) → FSR 1.408(96.67 · n 65 · fs 0.90) · "
            "FS 1.4225(95.0) · S100RK = P 1.3391(96.67)",
            _lp(res, "drift_step", FS10)["alarm_pct"] == 1.3826
            and _lp(res, "drift_step", FSR)["alarm_pct"] == 1.408
            and _lp(res, "drift_step", FSR)["detect_200_pct"] == 96.67
            and _lp(res, "drift_step", FSR)["fs_promo_n_median"] == 65.0
            and _lp(res, "drift_step", FSR)["fs_promo_per_episode"] == 0.9
            and _lp(res, "drift_step", FS8)["alarm_pct"] == 1.4225
            and _lp(res, "drift_step", FS8)["detect_200_pct"] == 95.0
            and _lp(res, "drift_step", BASE)["alarm_pct"] == 1.3391
            and _lp(res, "drift_step", P35)["alarm_pct"] == 1.3391,
            f"FSR {_lp(res, 'drift_step', FSR)['alarm_pct']} det "
            f"{_lp(res, 'drift_step', FSR)['detect_200_pct']}",
        ),
        (
            "step_two — FS10 2.4391/4.2833 → FSR 2.3428/4.05(fs 0.12 · n 115) · "
            "FS 2.1833/3.6333 · det2 100.0",
            _lp(res, "step_two", FS10)["alarm_pct"] == 2.4391
            and _lp(res, "step_two", FS10)["late2_alarm_pct"] == 4.2833
            and _lp(res, "step_two", FSR)["alarm_pct"] == 2.3428
            and _lp(res, "step_two", FSR)["late2_alarm_pct"] == 4.05
            and _lp(res, "step_two", FSR)["fs_promo_per_episode"] == 0.12
            and _lp(res, "step_two", FSR)["fs_promo_n_median"] == 115.0
            and _lp(res, "step_two", FS8)["alarm_pct"] == 2.1833
            and _lp(res, "step_two", FS8)["late2_alarm_pct"] == 3.6333
            and _lp(res, "step_two", FSR)["detect2_200_pct"] == 100.0,
            f"FS10 {_lp(res, 'step_two', FS10)['alarm_pct']} → FSR "
            f"{_lp(res, 'step_two', FSR)['alarm_pct']}",
        ),
        (
            "폐루프 8행 — FSR vs FS10 승 2(step · step_two) 무 4 패 2"
            "(step_clear · drift_step)",
            lw == 2 and ll == 2 and t >= 0 and w >= 2 and lo_all == 3,
            f"loop wins {lw} · losses {ll}",
        ),
    ]
    return _pack(checks)


# ═══════════════════════════════════════════════════════════════════════════
# H. 동결 중 분산 드리프트 — 3시나리오 × 8정책
# ═══════════════════════════════════════════════════════════════════════════
def varfreeze_gate(res: dict[str, Any]) -> dict[str, Any]:
    v1, v1d = _vf(res, "var_step", FSR), _vf(res, "var_step", FS10)
    v3, v3d = _vf(res, "var_step_3", FSR), _vf(res, "var_step_3", FS10)
    vg, vgd = _vf(res, "var_step_g700", FSR), _vf(res, "var_step_g700", FS10)
    w, t, lo_all = _pairwise(res, FSR, FS10)
    w8, _, _ = _pairwise(res, FSR, FS8)
    lower_all = all(
        _vf(res, sc, FSR)["alarm_pct"] < _vf(res, sc, FS10)["alarm_pct"]
        for sc in ("var_step", "var_step_g700", "var_step_3")
    )
    checks = [
        (
            "var_step — FS10 1.4(fs 0.03) → FSR 1.3772(fs 0.05 · n 65) · FS 1.2058 · "
            "S100RK = P 1.4862",
            v1d["alarm_pct"] == 1.4
            and v1d["fs_promo_per_episode"] == 0.03
            and v1["alarm_pct"] == 1.3772
            and v1["fs_promo_per_episode"] == 0.05
            and v1["fs_promo_n_median"] == 65.0
            and _vf(res, "var_step", FS8)["alarm_pct"] == 1.2058
            and _vf(res, "var_step", BASE)["alarm_pct"] == 1.4862
            and _vf(res, "var_step", P35)["alarm_pct"] == 1.4862,
            f"FSR {v1['alarm_pct']} · FS10 {v1d['alarm_pct']}",
        ),
        (
            "var_step_3 — FS10 0.8536(fs 0.97) → FSR 0.7975(fs 1.0 · n 40 · Q12 0.83)"
            " · FS 0.7826 · FSR3 0.7851 · FSR2 0.8221",
            v3d["alarm_pct"] == 0.8536
            and v3d["fs_promo_per_episode"] == 0.97
            and v3["alarm_pct"] == 0.7975
            and v3["fs_promo_per_episode"] == 1.0
            and v3["fs_promo_n_median"] == 40.0
            and v3["fs_promo_q12_per_episode"] == 0.83
            and _vf(res, "var_step_3", FS8)["alarm_pct"] == 0.7826
            and _vf(res, "var_step_3", FSR3)["alarm_pct"] == 0.7851
            and _vf(res, "var_step_3", FSR2)["alarm_pct"] == 0.8221,
            f"FSR {v3['alarm_pct']} · FS10 {v3d['alarm_pct']}",
        ),
        (
            "var_step_g700 — P 1.9848/2.4778 → FS10 1.9478/2.4944 → FSR 1.9083/2.45"
            "(fs 0.05) · FS 1.8279 · det2 100.0",
            _vf(res, "var_step_g700", P35)["alarm_pct"] == 1.9848
            and _vf(res, "var_step_g700", P35)["late2_alarm_pct"] == 2.4778
            and vgd["alarm_pct"] == 1.9478
            and vgd["late2_alarm_pct"] == 2.4944
            and vg["alarm_pct"] == 1.9083
            and vg["late2_alarm_pct"] == 2.45
            and vg["fs_promo_per_episode"] == 0.05
            and _vf(res, "var_step_g700", FS8)["alarm_pct"] == 1.8279
            and vg["detect2_200_pct"] == 100.0,
            f"FSR {vg['alarm_pct']}/{vg['late2_alarm_pct']}",
        ),
        (
            "전체 33행 — FSR vs FS10 승 26 · 무 4 · 패 3 · 평균 1.6520 → 1.5815 "
            "(FS 1.4721) · FS 대비 33행 모두 알람이 높다",
            (w, t, lo_all) == (26, 4, 3)
            and _mean_alarm(res, FS10) == 1.652
            and _mean_alarm(res, FSR) == 1.5815
            and _mean_alarm(res, FS8) == 1.4721
            and w8 == 2
            and lower_all,
            f"W/T/L {w}/{t}/{lo_all} · mean {_mean_alarm(res, FS10)} → "
            f"{_mean_alarm(res, FSR)} · FS {_mean_alarm(res, FS8)}",
        ),
    ]
    return _pack(checks)


SECTIONS = (
    ("setup", "설정·상수·정책·결정론", setup_gate),
    ("calib", "교정 — Q 분포와 단계 문턱표", calib_gate),
    ("strength", "세기 스윕 — gap 700틱 · 1.0~3.0σ × 11정책", strength_gate),
    ("bnd", "큰 계단 경계 — gap 300~1,500틱 · 3.0σ × 8정책", boundary_gate),
    ("single", "단일 계단 — 2.0/2.5/3.0σ × 8정책", single_gate),
    ("revert", "되돌림 — 800틱 뒤 큰 계단이 원래대로 (2.0/3.0σ)", revert_gate),
    ("loop", "폐루프 — 8정책 × 8시나리오", loop_gate),
    ("varf", "동결 중 분산 드리프트 — 3시나리오 × 8정책", varfreeze_gate),
)


def evaluate(res: dict[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = {"sections": {}, "passed": 0, "total": 0}
    for key, label, fn in SECTIONS:
        pack = fn(res)
        pack["label"] = label
        out["sections"][key] = pack
        out["passed"] += pack["passed"]
        out["total"] += pack["total"]
    out["green"] = out["passed"] == out["total"]
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument(
        "--json", required=True, help="fs_ramp.py --json 결과 경로"
    )
    ap.add_argument("--out", default=None)
    ap.add_argument("--txt", default=None)
    args = ap.parse_args()

    res = json.loads(Path(args.json).read_text(encoding="utf-8"))
    ev = evaluate(res)

    lines: list[str] = []
    lines.append("37편 게이트 — 동결 시작 문의 단계 문턱(관측 나이 → Q12/Q10/Q8)")
    lines.append(
        f"종합: {ev['passed']}/{ev['total']} · {'GREEN' if ev['green'] else 'RED'}"
    )
    for key, label, _ in SECTIONS:
        s = ev["sections"][key]
        lines.append("")
        lines.append(
            f"[{key}] {label} — {s['passed']}/{s['total']} "
            f"{'GREEN' if s['green'] else 'RED'}"
        )
        for c in s["checks"]:
            mark = "PASS" if c["ok"] else "FAIL"
            lines.append(f"  {mark}  {c['label']}")
            lines.append(f"        → {c['value']}")

    text = "\n".join(lines) + "\n"
    print(text, end="")
    if args.out:
        p = Path(args.out)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(ev, ensure_ascii=False, indent=1), encoding="utf-8")
    if args.txt:
        p = Path(args.txt)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")
    return 0 if ev["green"] else 1


if __name__ == "__main__":
    sys.exit(main())
