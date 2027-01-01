"""39편 게이트 — 승격 뒤 사후 확인(PV)과 되돌림(rollback).

· setup    — 환경 · 상수(PV 25/50/800/5.0 · 다음 체크 4.0 · Q6 (40,6.0)) · 추천 PVD ·
             FLAGS39 65키 · 코어 10 · 세기 19 · 표본 수 · 결정론
· calib    — 승격 교정(2.0σ q50 5.91 · pass8 6.0→1.0 · 승격률 FSC3 3.0 % vs Q6K2 53 %) ·
             PV Q_pv 분포(승격 378스트림 · 나이 25 max 1.96 · 나이 50 max 1.63) ·
             오되돌림 0.0 %(문턱 3~8 · 방향 무관·되돌림 방향 모두)
· strength — gap 700 세기: 3.0σ FSC3 1.6116 = PVD 1.6116(pvrb 0) · PV 1.7120(pvrb 0.08)
             · FS8_PV 1.5547 · Q6K2 1.4069 · Q6K2_PV 1.7924 · 2.0σ PV 2.6098 ·
             FS8_PV 2.3670
· bnd      — 큰 계단 3.0σ: 300~1,500 PVD = FSC3(13/13) · 900 PV 1.8225(이득) ·
             700 PV 1.7120(손해) · 13 gap 평균 FSC3 1.8498 · FS8_PV 1.7549
· single   — 단일 계단: FSC3 = PVD 0.7018/0.7236/1.2493 · 되돌림 0 · 통과율 78.3/100.0
· revert   — 되돌림: 3.0σ 2.1899 → PVD 1.8917(post 0.8322 → 0.5271) · 2.0σ 2.5051 →
             PVD 2.3351(post 0.9916 → 0.3883) · PV 2.1489/2.4156
· flash    — 짧은 계단(250틱): 3.0σ 6.4812 → PVD 2.2931(post 11.4014 → 3.0705 · 100 %) ·
             2.5σ 3.9283 → 1.3728(post 6.9798 → 1.8243 · 80 %) · 재승격 연쇄 1.98 → 1.00
· loop     — 조용한 4 그대로 · step_clear 1.0833 → 0.9725(post 0.5014 → 0.2490) ·
             step·drift_step·step_two 는 PVD = FSC3
· varf     — var_step 1.2996 · var_step_3 0.9438 · var_step_g700 1.8634(PVD = FSC3) ·
             PV 1.8812(손해)
· composite— 35행 평균 FSC3 1.7799 → PV 1.5873 · PVD 1.5707 · FS8_PV 1.5029 ·
             PVD vs FSC3 5승 30무 0패 · PV vs FSC3 8/18/9(패 9행 모두 2단계) ·
             FS8_PV vs FSC3 30/4/1 · vs FS8 8/19/8

  python3 experiments/physical_ai/day39/gate39.py --json <run.json>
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
    from experiments.physical_ai.day39 import pv_rollback as S39
except ImportError:  # 스크립트로 직접 실행할 때
    if str(_ROOT) not in sys.path:
        sys.path.insert(0, str(_ROOT))
    from experiments.physical_ai.day39 import pv_rollback as S39  # type: ignore

BASE = "S100RK_F1200"
P35 = "S100RK_P_F1200"
FS10 = "S100RK_FS10_F1200"
FS8 = "S100RK_FS_F1200"
FSR = "S100RK_FSR_F1200"
FSC3 = "S100RK_FSC3_F1200"
PV = "S100RK_FSC3_PV_F1200"
PVD = "S100RK_FSC3_PVD_F1200"
PVN = "S100RK_FSC3_PVN_F1200"
PVS = "S100RK_FSC3_PVS_F1200"
PVW = "S100RK_FSC3_PVW_F1200"
PVL = "S100RK_FSC3_PVL_F1200"
PVH = "S100RK_FSC3_PVH_F1200"
PVX = "S100RK_FSC3_PVX_F1200"
FS8PV = "S100RK_FS8_PV_F1200"
FS8PVD = "S100RK_FS8_PVD_F1200"
FSRPV = "S100RK_FSR_PV_F1200"
Q6K2 = "S100RK_Q6K2_F1200"
Q6K2PV = "S100RK_Q6K2_PV_F1200"
CORE = (BASE, P35, FS10, FS8, FSR, FSC3, PV, PVD, FS8PV, FSRPV)
STRENGTH = CORE + (
    PVN, PVS, PVW, PVL, PVH, PVX, FS8PVD, Q6K2, Q6K2PV,
)
CLEAN = ("null", "drift_002", "drift_004", "var_drift")
LOOP_SC = (
    "null", "drift_002", "drift_004", "var_drift",
    "step", "step_clear", "drift_step", "step_two",
)
SCEN_KEYS = ("strength", "boundary", "single", "revert", "flash", "loop",
             "varfreeze")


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


def _fl(res: dict[str, Any], amp: float, policy: str) -> dict[str, Any]:
    return _row(res["flash"]["rows"], amp2=amp, policy=policy)


def _lp(res: dict[str, Any], scen: str, policy: str) -> dict[str, Any]:
    return _row(res["loop"]["rows"], scenario=scen, policy=policy)


def _vf(res: dict[str, Any], scen: str, policy: str) -> dict[str, Any]:
    return _row(res["varfreeze"]["rows"], scenario=scen, policy=policy)


def _cal(res: dict[str, Any], amp: float, n: int) -> dict[str, Any]:
    return _row(res["calibration"]["rows"], amp=amp, n=n)


def _promo(res: dict[str, Any], amp: float, key: str) -> float:
    return float(_row(res["calibration"]["promo"], amp=amp, key=key)["promo_pct"])


def _pvrow(res: dict[str, Any], amp: float, age: int) -> dict[str, Any]:
    return _row(res["calibration"]["pv"]["rows"], amp=amp, age=age)


def _pvrb(res: dict[str, Any], amp: float, th: float) -> dict[str, Any]:
    return _row(res["calibration"]["pv"]["stream_rb"], amp=amp, th=th)


def _near(a: Any, b: float, tol: float = 1e-4) -> bool:
    return a is not None and abs(float(a) - b) < tol


def _scenario_rows(res: dict[str, Any]) -> list[tuple[str, dict[str, Any]]]:
    """일곱 시나리오 갈래의 (갈래, 행) — 정책 1개당 35행."""
    out: list[tuple[str, dict[str, Any]]] = []
    for key in SCEN_KEYS:
        for r in res[key]["rows"]:
            out.append((key, r))
    return out


def _pairwise(res: dict[str, Any], a: str, b: str) -> tuple[int, int, int]:
    """35행에서 정책 a 의 alarm_pct 가 b 보다 낮은/같은/높은 행 수."""
    by: dict[tuple[Any, ...], dict[str, dict[str, Any]]] = {}
    for key, r in _scenario_rows(res):
        ident = (key, r.get("gap"), r.get("amp2"), r.get("scenario"))
        by.setdefault(ident, {})[r["policy"]] = r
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
    fp_calc = S39._skeleton(res["seeds"]["base"])["determinism"]
    fl = S39.FLAGS39
    new_names = (Q6K2, PV, PVD, PVN, PVS, PVW, PVL, PVH, PVX, FS8PV, FS8PVD,
                 FSRPV, Q6K2PV)
    pv_names = (PV, PVD, PVN, PVS, PVW, PVL, PVH, PVX, FS8PV, FS8PVD, FSRPV,
                Q6K2PV)
    old_same = all(fl[k] == S39.S38.FLAGS38[k] for k in S39.S38.FLAGS38)
    pv_ok = (
        fl[PV]["pv"] == "refreeze" and fl[PV]["pv_dir"] == "any"
        and fl[PVD]["pv"] == "refreeze" and fl[PVD]["pv_dir"] == "back"
        and fl[PVN]["pv_win"] == 25 and fl[PVN]["pv_span"] == 25
        and fl[PVN]["pv_th"] == 4.0 and fl[PVN]["pv_delay"] == 25
        and fl[PVS]["pv_span"] == 200 and fl[PVW]["pv_win"] == 100
        and fl[PVL]["pv_th"] == 3.0 and fl[PVH]["pv_th"] == 8.0
        and fl[PVX]["pv"] == "restore" and fl[FS8PV]["fs"] == "threshold"
        and fl[FS8PV]["pv"] == "refreeze" and fl[FS8PVD]["pv_dir"] == "back"
        and fl[FSRPV]["fs"] == "ramp" and fl[Q6K2]["fs_ramp"]
        == S39.FSC3_Q6_STAGES and fl[Q6K2]["fs_confirm"] == 2
        and fl[Q6K2PV]["pv"] == "refreeze"
        and all(fl[n]["pv"] is not None for n in pv_names)
        and all(fl[n].get("pv") is None for n in CORE[:6])
        and sum(1 for v in fl.values() if v.get("pv") is not None) == 12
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
            "상수 — PV_DELAY 25 · PV_WIN 50 · PV_SPAN 800 · PV_TH 5.0 · "
            "PV_NEXT_TH 4.0 · Q6 (40, 6.0) · 추천 PVD(FSC3 + 되돌림 방향)",
            S39.PV_DELAY == 25
            and S39.PV_WIN == 50
            and S39.PV_SPAN == 800
            and S39.PV_TH == 5.0
            and S39.PV_NEXT_TH == 4.0
            and S39.PV_TH_SWEEP == (3.0, 4.0, 5.0, 6.0, 8.0)
            and S39.PV_AGES == (25, 50, 100, 200, 400, 600)
            and S39.FSC3_Q6_STAGES == ((40, 6.0),)
            and S39.REC38 == FSC3
            and S39.REC39 == PVD
            and S39.FLASH_AMPS == (2.5, 3.0)
            and S39.FLASH_LEN == 250
            and c["pv_delay"] == 25
            and c["pv_win"] == 50
            and c["pv_span"] == 800
            and c["pv_th"] == 5.0
            and c["pv_next_th"] == 4.0
            and c["pv_th_sweep"] == [3.0, 4.0, 5.0, 6.0, 8.0]
            and c["pv_ages"] == [25, 50, 100, 200, 400, 600]
            and c["fsc3_q6_stages"] == [[40, 6.0]]
            and c["rec39"] == PVD
            and c["flash_len"] == 250,
            f"PV {c['pv_delay']}/{c['pv_win']}/{c['pv_span']}/{c['pv_th']} · "
            f"next {c['pv_next_th']} · rec {c['rec39']}",
        ),
        (
            "정책 — FLAGS39 65키 · 38편 52키 그대로 · 신규 13정책 pv 설정 · "
            "PV 12정책 · pv 없는 정책 53",
            len(fl) == 65
            and old_same
            and pv_ok
            and all(n in fl for n in new_names),
            f"keys {len(fl)} · pv 정책 "
            f"{sum(1 for v in fl.values() if v.get('pv') is not None)} · "
            f"FSC3 pv {fl[FSC3].get('pv')}",
        ),
        (
            "코어 10정책 · 세기 19정책 · run.json core_pol·strength_pol 일치",
            tuple(c["core_pol"]) == CORE
            and tuple(c["strength_pol"]) == STRENGTH
            and c["core_pol"] == list(S39.CORE39)
            and c["strength_pol"] == list(S39.STRENGTH_POL39)
            and len(CORE) == 10
            and len(STRENGTH) == 19,
            f"core {len(c['core_pol'])} · strength {len(c['strength_pol'])}",
        ),
        (
            "표본 수 — 교정 1,200스트림 · 9,600점검 · 틱 20,976,000 / "
            "35,880,000 / 8,280,000 / 5,520,000 / 5,520,000 / 22,080,000 / "
            "8,280,000",
            smp["calibration_streams"] == 1200
            and smp["calibration_checks"] == 9600
            and smp["strength_ticks"] == 20976000
            and smp["boundary_ticks"] == 35880000
            and smp["single_ticks"] == 8280000
            and smp["revert_ticks"] == 5520000
            and smp["flash_ticks"] == 5520000
            and smp["loop_ticks"] == 22080000
            and smp["varfreeze_ticks"] == 8280000,
            f"cal {smp['calibration_streams']}s/{smp['calibration_checks']}c · "
            f"str {smp['strength_ticks']:,} · bnd {smp['boundary_ticks']:,}",
        ),
        (
            "결정론 — 저장 지문 = 재계산 지문 · 기본 씨드 291001 · 씨드 9종 · "
            "cal_ns 8개(15·40·65·90·115·140·165·190) · cal T 2,200",
            res["determinism"] == fp_calc
            and seeds["base"] == 291001
            and seeds["calibration"] == 291701
            and seeds["loop"] == 291301
            and seeds["flash"] == 291801
            and seeds["single"] == 291901
            and c["cal_ns"] == [15, 40, 65, 90, 115, 140, 165, 190]
            and c["cal_n"] == 200
            and c["cal_t"] == 2200
            and c["cal_t0"] == 1000
            and c["cal_tfz"] == 1050,
            f"d2 {res['determinism']['d2_mean_16x120']} · "
            f"lag1 {res['determinism']['lag1_mean']} · ns {c['cal_ns']}",
        ),
    ]
    return _pack(checks)


# ═══════════════════════════════════════════════════════════════════════════
# B. 교정 — 승격 문턱 + 사후 확인 Q_pv 분포 + 오되돌림률
# ═══════════════════════════════════════════════════════════════════════════
def calib_gate(res: dict[str, Any]) -> dict[str, Any]:
    c = res["calibration"]
    ns8 = (40, 65, 90, 115, 140, 165, 190)
    p20 = [_cal(res, 2.0, n)["pass"]["8"] for n in ns8]
    p25 = [_cal(res, 2.5, n)["pass"]["8"] for n in ns8]
    p30_10 = [_cal(res, 3.0, n)["pass"]["10"] for n in ns8]
    th_q6 = [_cal(res, 2.0, n)["pass_th"]["q6"] for n in ns8]
    th_q6_25 = [_cal(res, 2.5, n)["pass_th"]["q6"] for n in ns8]
    th_fsc3 = [_cal(res, 2.0, n)["pass_th"]["fs8"] for n in ns8]
    pvrows = c["pv"]["rows"]
    all_max = max(
        float(r["max"]) for r in pvrows if r["max"] is not None
    )
    rb_zero = all(
        _pvrb(res, a, th)["any"] == 0.0 and _pvrb(res, a, th)["back"] == 0.0
        for a in (2.0, 2.5, 3.0)
        for th in (3.0, 4.0, 5.0, 6.0, 8.0)
    )
    promoted = {x["amp"]: x["n"] for x in c["pv"]["promoted"]}
    checks = [
        (
            "0σ · 1.0σ — 0σ q50 0.31(n=40) → 0.10(190) · 1.0σ q50 1.69(n=40) · "
            "pass8 0.0 % · 1.0σ max 4.59",
            _cal(res, 0.0, 40)["q50"] == 0.31
            and _cal(res, 0.0, 190)["q50"] == 0.1
            and _cal(res, 1.0, 40)["q50"] == 1.69
            and _cal(res, 1.0, 40)["max"] == 4.59
            and all(
                _cal(res, a, n)["pass"]["8"] == 0.0
                for a in (0.0, 1.0)
                for n in ns8
            ),
            f"0σ q50@40 {_cal(res, 0.0, 40)['q50']} · 1.0σ "
            f"q50@40 {_cal(res, 1.0, 40)['q50']} · "
            f"max@40 {_cal(res, 1.0, 40)['max']}",
        ),
        (
            "2.0σ — q50 5.91(40) · pass8 6.0(40) → 2.0(65) → 1.0(190) · "
            "pass10 0.5(40) → 0.0(90) · pass12 0.0 · Q6 통과율 47.0(40)",
            _cal(res, 2.0, 40)["q50"] == 5.91
            and p20 == [6.0, 2.0, 2.0, 2.5, 2.0,2.5, 1.0]
            and _cal(res, 2.0, 40)["pass"]["10"] == 0.5
            and _cal(res, 2.0, 90)["pass"]["10"] == 0.0
            and all(_cal(res, 2.0, n)["pass"]["12"] == 0.0 for n in ns8)
            and th_q6 == [47.0, 44.5, 41.5, 46.0, 44.5, 42.0, 43.0]
            and th_fsc3 == p20,
            f"pass8 {p20} · q6 {th_q6}",
        ),
        (
            "2.5σ — q50 9.28(40) · pass8 76.0 → 78.0 → 81.0 → 83.5(115) · "
            "pass10 39.5(40) · pass12 11.0(40) · Q6 99.5(40) → 100.0(65)",
            _cal(res, 2.5, 40)["q50"] == 9.28
            and p25[:4] == [76.0, 78.0, 81.0, 83.5]
            and _cal(res, 2.5, 40)["pass"]["10"] == 39.5
            and _cal(res, 2.5, 40)["pass"]["12"] == 11.0
            and th_q6_25[0] == 99.5
            and th_q6_25[1] == 100.0,
            f"pass8 {p25} · q6 {th_q6_25[:2]}",
        ),
        (
            "3.0σ — q50 13.23(40) · pass10 95.0(40) → 98.5(90) · pass12 "
            "71.5(40) → 75.5(65) · pass8 100.0",
            _cal(res, 3.0, 40)["q50"] == 13.23
            and p30_10[:3] == [95.0, 97.5, 98.5]
            and _cal(res, 3.0, 40)["pass"]["12"] == 71.5
            and _cal(res, 3.0, 65)["pass"]["12"] == 75.5
            and all(_cal(res, 3.0, n)["pass"]["8"] == 100.0 for n in ns8),
            f"q50@40 {_cal(res, 3.0, 40)['q50']} · pass10 {p30_10[:3]}",
        ),
        (
            "표 — rows 48 · promo 60 · pv rows 36 · stream_rb 30 · "
            "schedules 6(fs10·fs8·fsr·conf·conf65·q6) · q6 stages [[40, 6.0]]",
            len(c["rows"]) == 48
            and len(c["promo"]) == 60
            and len(pvrows) == 36
            and len(c["pv"]["stream_rb"]) == 30
            and len(c["schedules"]) == 6
            and c["fsc3_q6_stages"] == [[40, 6.0]]
            and c["pv"]["ages"] == [25, 50, 100, 200, 400, 600]
            and c["pv"]["win"] == 50
            and c["pv"]["span"] == 800,
            f"rows {len(c['rows'])} · promo {len(c['promo'])} · "
            f"pv {len(pvrows)}",
        ),
        (
            "승격률 2.0σ — fs10 0.5 · fs8 7.0 · fsr 3.0 · conf K1 3.0 · "
            "CONF K2 2.5 · FSC3 3.0 · Q6 K1 67.0 · Q6 K2 53.0",
            _promo(res, 2.0, "fs10") == 0.5
            and _promo(res, 2.0, "fs8") == 7.0
            and _promo(res, 2.0, "fsr") == 3.0
            and _promo(res, 2.0, "conf_k1") == 3.0
            and _promo(res, 2.0, "conf") == 2.5
            and _promo(res, 2.0, "fsc3") == 3.0
            and _promo(res, 2.0, "q6_k1") == 67.0
            and _promo(res, 2.0, "q6_k2") == 53.0
            and _promo(res, 2.0, "fsr_k2") == 2.0
            and _promo(res, 2.0, "conf65_k2") == 2.5,
            f"2.0σ fs8 {_promo(res, 2.0, 'fs8')} · fsc3 "
            f"{_promo(res, 2.0, 'fsc3')} · q6_k2 {_promo(res, 2.0, 'q6_k2')}",
        ),
        (
            "승격률 2.5σ — fs10 47.0 · fs8 91.5 · fsr 88.5 · conf K1 89.5 · "
            "CONF 85.0 · FSC3 86.0 · Q6 K2 100.0 · 3.0σ fs10 99.0 · 나머지 "
            "100.0 · 1.5σ q6_k1 1.5 · q6_k2 0.5 · 나머지 0.0",
            _promo(res, 2.5, "fs10") == 47.0
            and _promo(res, 2.5, "fs8") == 91.5
            and _promo(res, 2.5, "fsr") == 88.5
            and _promo(res, 2.5, "conf_k1") == 89.5
            and _promo(res, 2.5, "conf") == 85.0
            and _promo(res, 2.5, "fsc3") == 86.0
            and _promo(res, 2.5, "q6_k2") == 100.0
            and _promo(res, 3.0, "fs10") == 99.0
            and all(
                _promo(res, 3.0, k) == 100.0
                for k in ("fs8", "fsr", "conf", "fsc3", "q6_k2")
            )
            and _promo(res, 1.5, "q6_k1") == 1.5
            and _promo(res, 1.5, "q6_k2") == 0.5
            and all(
                _promo(res, 1.5, k) == 0.0
                for k in ("fs10", "fs8", "fsr", "conf", "fsc3")
            )
            and all(
                _promo(res, 1.0, k) == 0.0
                for k in ("fs8", "fsc3", "q6_k1", "q6_k2")
            ),
            f"2.5σ fsc3 {_promo(res, 2.5, 'fsc3')} · fs8 "
            f"{_promo(res, 2.5, 'fs8')} · 1.5σ q6_k1 "
            f"{_promo(res, 1.5, 'q6_k1')}",
        ),
        (
            "PV Q_pv — 승격 스트림 2.0σ 6 · 2.5σ 172 · 3.0σ 200(합 378) · "
            "3.0σ 나이 25 q50 0.59·q95 1.14·max 1.96 · 나이 50 q50 0.36·"
            "q95 0.78·max 1.38 · 나이 600 q50 0.34·max 1.15 · 전체 max 1.96",
            promoted == {0.0: 0, 1.0: 0, 1.5: 0, 2.0: 6, 2.5: 172, 3.0: 200}
            and _pvrow(res, 3.0, 25)["q50"] == 0.59
            and _pvrow(res, 3.0, 25)["q95"] == 1.14
            and _pvrow(res, 3.0, 25)["max"] == 1.96
            and _pvrow(res, 3.0, 50)["q50"] == 0.36
            and _pvrow(res, 3.0, 50)["q95"] == 0.78
            and _pvrow(res, 3.0, 50)["max"] == 1.38
            and _pvrow(res, 3.0, 600)["q50"] == 0.34
            and _pvrow(res, 3.0, 600)["max"] == 1.15
            and _pvrow(res, 2.5, 50)["q50"] == 0.36
            and _pvrow(res, 2.5, 50)["max"] == 1.63
            and _pvrow(res, 2.0, 25)["q50"] == 0.68
            and _pvrow(res, 2.0, 25)["max"] == 1.66
            and _near(all_max, 1.96),
            f"promoted {promoted} · max 전체 {all_max}",
        ),
        (
            "오되돌림 — 진짜 계단 승격 378스트림 · 유예 800틱 매 체크(25틱) · "
            "문턱 3·4·5·6·8 × 방향 무관·되돌림 방향 모두 0.0 %",
            rb_zero
            and all(
                _pvrow(res, a, ag)["rb"]["5"] == 0.0
                for a in (2.0, 2.5, 3.0)
                for ag in (25, 50, 100, 200, 400, 600)
            ),
            f"2.5σ th3 {_pvrb(res, 2.5, 3.0)} · 3.0σ th5 "
            f"{_pvrb(res, 3.0, 5.0)}",
        ),
    ]
    return _pack(checks)


# ═══════════════════════════════════════════════════════════════════════════
# C. 세기 스윕 — gap 700틱 · 1.0~3.0σ × 19정책
# ═══════════════════════════════════════════════════════════════════════════
def strength_gate(res: dict[str, Any]) -> dict[str, Any]:
    f3, d3, r3 = _st(res, 3.0, FSC3), _st(res, 3.0, FS10), _st(res, 3.0, FSR)
    f2, d2, r2 = _st(res, 2.0, FSC3), _st(res, 2.0, FS10), _st(res, 2.0, FSR)
    f15, d15, r15 = _st(res, 1.5, FSC3), _st(res, 1.5, FS10), _st(res, 1.5, FSR)
    f1, d1, r1 = _st(res, 1.0, FSC3), _st(res, 1.0, FS10), _st(res, 1.0, FSR)
    pvd_same = all(
        _st(res, a, PVD)["alarm_pct"] == _st(res, a, FSC3)["alarm_pct"]
        and _st(res, a, PVD)["pv_rollbacks_per_episode"] == 0.0
        for a in (1.0, 1.5, 2.0, 3.0)
    )
    checks = [
        (
            "3.0σ — FS10 1.6496 → FSR 1.6312 → FSC3 1.6116(883 fs 0.18) → "
            "PVD 1.6116 = FSC3(pvrb 0.00 · pass 100.0) · PV 1.7120(pvrb 0.08 · "
            "pass 100.0) · FS8 1.4728 · FS8_PV 1.5547 · FS8_PVD 1.4728",
            f3["alarm_pct"] == 1.6116
            and d3["alarm_pct"] == 1.6496
            and r3["alarm_pct"] == 1.6312
            and _st(res, 3.0, PVD)["alarm_pct"] == 1.6116
            and _st(res, 3.0, PVD)["pv_rollbacks_per_episode"] == 0.0
            and _st(res, 3.0, PVD)["pv_pass_stream_pct"] == 100.0
            and _st(res, 3.0, PV)["alarm_pct"] == 1.712
            and _st(res, 3.0, PV)["pv_rollbacks_per_episode"] == 0.08
            and _st(res, 3.0, FS8)["alarm_pct"] == 1.4728
            and _st(res, 3.0, FS8PV)["alarm_pct"] == 1.5547
            and _st(res, 3.0, FS8PVD)["alarm_pct"] == 1.4728
            and _st(res, 3.0, FS8PVD)["pv_rollbacks_per_episode"] == 0.0,
            f"FSC3 {f3['alarm_pct']} · PVD {_st(res, 3.0, PVD)['alarm_pct']}"
            f" · PV {_st(res, 3.0, PV)['alarm_pct']} · FS8_PV "
            f"{_st(res, 3.0, FS8PV)['alarm_pct']}",
        ),
        (
            "2.0σ — FS10 2.7149 → FSR 2.6627 → FSC3 2.6605 = PVD(pvrb 0.00 · "
            "pass 23.3) · PV 2.6098(pvrb 0.10) · FSR_PV 2.6105 · FS8 2.4906 · "
            "FS8_PV 2.3670(pvrb 0.18) · Q6K2 1.6627 · Q6K2_PV 1.9652(pvrb 0.48)",
            f2["alarm_pct"] == 2.6605
            and d2["alarm_pct"] == 2.7149
            and r2["alarm_pct"] == 2.6627
            and _st(res, 2.0, PVD)["alarm_pct"] == 2.6605
            and _st(res, 2.0, PVD)["pv_pass_stream_pct"] == 23.3
            and _st(res, 2.0, PV)["alarm_pct"] == 2.6098
            and _st(res, 2.0, PV)["pv_rollbacks_per_episode"] == 0.1
            and _st(res, 2.0, FSRPV)["alarm_pct"] == 2.6105
            and _st(res, 2.0, FS8)["alarm_pct"] == 2.4906
            and _st(res, 2.0, FS8PV)["alarm_pct"] == 2.367
            and _st(res, 2.0, FS8PV)["pv_rollbacks_per_episode"] == 0.18
            and _st(res, 2.0, Q6K2)["alarm_pct"] == 1.6627
            and _st(res, 2.0, Q6K2PV)["alarm_pct"] == 1.9652
            and _st(res, 2.0, Q6K2PV)["pv_rollbacks_per_episode"] == 0.48,
            f"FSC3 {f2['alarm_pct']} · PV {_st(res, 2.0, PV)['alarm_pct']} · "
            f"FS8_PV {_st(res, 2.0, FS8PV)['alarm_pct']}",
        ),
        (
            "1.5σ — FS10 1.9174 → FSR 1.8848 → FSC3 1.8652 = PVD(pvrb 0.00) · "
            "PV 1.8725(pvrb 0.02) · PV_LOW 1.8989(pvrb 0.08) · FS8 1.7127 = "
            "FS8_PV = FS8_PVD",
            f15["alarm_pct"] == 1.8652
            and d15["alarm_pct"] == 1.9174
            and r15["alarm_pct"] == 1.8848
            and _st(res, 1.5, PVD)["alarm_pct"] == 1.8652
            and _st(res, 1.5, PV)["alarm_pct"] == 1.8725
            and _st(res, 1.5, PVL)["alarm_pct"] == 1.8989
            and _st(res, 1.5, PVL)["pv_rollbacks_per_episode"] == 0.08
            and _st(res, 1.5, FS8)["alarm_pct"] == 1.7127
            and _st(res, 1.5, FS8PV)["alarm_pct"] == 1.7127
            and _st(res, 1.5, FS8PVD)["alarm_pct"] == 1.7127,
            f"FSC3 {f15['alarm_pct']} · PV {_st(res, 1.5, PV)['alarm_pct']} · "
            f"FS {_st(res, 1.5, FS8)['alarm_pct']}",
        ),
        (
            "1.0σ — FS10 2.7196(det2 96.67) → FSR 2.6938(95.0) → FSC3 2.6587"
            "(93.33) = PVD · FS8 2.3047(90.0) · Q6K2 1.3935(det2 80.0) = "
            "Q6K2_PV 1.3935(pvrb 0.00)",
            f1["alarm_pct"] == 2.6587
            and f1["detect2_200_pct"] == 93.33
            and d1["alarm_pct"] == 2.7196
            and d1["detect2_200_pct"] == 96.67
            and r1["alarm_pct"] == 2.6938
            and r1["detect2_200_pct"] == 95.0
            and _st(res, 1.0, FS8)["alarm_pct"] == 2.3047
            and _st(res, 1.0, FS8)["detect2_200_pct"] == 90.0
            and _st(res, 1.0, Q6K2)["alarm_pct"] == 1.3935
            and _st(res, 1.0, Q6K2)["detect2_200_pct"] == 80.0
            and _st(res, 1.0, Q6K2PV)["alarm_pct"] == 1.3935
            and _st(res, 1.0, Q6K2PV)["pv_rollbacks_per_episode"] == 0.0,
            f"FSC3 det2 {f1['detect2_200_pct']} · FS8 "
            f"{_st(res, 1.0, FS8)['detect2_200_pct']} · Q6K2 "
            f"{_st(res, 1.0, Q6K2)['detect2_200_pct']}",
        ),
        (
            "PVD = FSC3 네 세기 4/4 · 되돌림 0.00 · 두 번째 계단(같은 방향)을 "
            "되돌리지 않는다",
            pvd_same,
            " / ".join(
                f"{a}σ {_st(res, a, FSC3)['alarm_pct']} → "
                f"{_st(res, a, PVD)['alarm_pct']}"
                for a in (1.0, 1.5, 2.0, 3.0)
            ),
        ),
        (
            "변형(3.0σ) — PVN 1.6116 · PVS 1.6116(= FSC3 · 되돌림 0) · PVW "
            "1.7264 · PVL 1.7326 · PVH 1.7199 · PVX 1.7558(복원만) · 사후 확인 "
            "창·문턱 변형은 모두 3.0σ 2단계에서 되돌림이 생겨 FSC3 보다 높다",
            _st(res, 3.0, PVN)["alarm_pct"] == 1.6116
            and _st(res, 3.0, PVS)["alarm_pct"] == 1.6116
            and _st(res, 3.0, PVW)["alarm_pct"] == 1.7264
            and _st(res, 3.0, PVL)["alarm_pct"] == 1.7326
            and _st(res, 3.0, PVH)["alarm_pct"] == 1.7199
            and _st(res, 3.0, PVX)["alarm_pct"] == 1.7558
            and _st(res, 3.0, PVN)["pv_rollbacks_per_episode"] == 0.0
            and _st(res, 3.0, PVS)["pv_rollbacks_per_episode"] == 0.0
            and _st(res, 3.0, PVW)["pv_rollbacks_per_episode"] == 0.08
            and _st(res, 3.0, PVL)["pv_rollbacks_per_episode"] == 0.1
            and _st(res, 3.0, PVH)["pv_rollbacks_per_episode"] == 0.08
            and _st(res, 3.0, PVX)["pv_rollbacks_per_episode"] == 0.08,
            f"PVN {_st(res, 3.0, PVN)['alarm_pct']} · PVS "
            f"{_st(res, 3.0, PVS)['alarm_pct']} · PVW "
            f"{_st(res, 3.0, PVW)['alarm_pct']} · PVL "
            f"{_st(res, 3.0, PVL)['alarm_pct']} · PVH "
            f"{_st(res, 3.0, PVH)['alarm_pct']} · PVX "
            f"{_st(res, 3.0, PVX)['alarm_pct']}",
        ),
    ]
    return _pack(checks)


# ═══════════════════════════════════════════════════════════════════════════
# D. 큰 계단 경계 — gap 300~1,500틱 · 3.0σ × 10정책
# ═══════════════════════════════════════════════════════════════════════════
def boundary_gate(res: dict[str, Any]) -> dict[str, Any]:
    gaps = res["boundary"]["gaps"]
    small = [g for g in gaps if g <= 1100]

    def _mean(pol: str, gs: list[int]) -> float:
        return round(
            sum(_bnd(res, g, pol)["alarm_pct"] for g in gs) / len(gs), 4
        )

    w = sum(
        _bnd(res, g, PVD)["alarm_pct"] < _bnd(res, g, FSC3)["alarm_pct"]
        for g in gaps
    )
    lo = sum(
        _bnd(res, g, PVD)["alarm_pct"] > _bnd(res, g, FSC3)["alarm_pct"]
        for g in gaps
    )
    checks = [
        (
            "gap 300 — FSC3 1.9203 = PVD(pvrb 0.00) · PV 1.9572(pvrb 0.08) · "
            "FS8_PV 1.8971 · FS 1.9754 · FSR 1.9083",
            _bnd(res, 300, FSC3)["alarm_pct"] == 1.9203
            and _bnd(res, 300, PVD)["alarm_pct"] == 1.9203
            and _bnd(res, 300, PVD)["pv_rollbacks_per_episode"] == 0.0
            and _bnd(res, 300, PV)["alarm_pct"] == 1.9572
            and _bnd(res, 300, PV)["pv_rollbacks_per_episode"] == 0.08
            and _bnd(res, 300, FS8PV)["alarm_pct"] == 1.8971
            and _bnd(res, 300, FS8)["alarm_pct"] == 1.9754
            and _bnd(res, 300, FSR)["alarm_pct"] == 1.9083,
            f"FSC3 {_bnd(res, 300, FSC3)['alarm_pct']} · PV "
            f"{_bnd(res, 300, PV)['alarm_pct']}",
        ),
        (
            "gap 700 — FS10 1.6496 → FSR 1.6312 → FSC3 1.6116 = PVD · PV "
            "1.7120(pvrb 0.08) · FS8 1.4728 · FS8_PV 1.5547(pvrb 0.10)",
            _bnd(res, 700, FS10)["alarm_pct"] == 1.6496
            and _bnd(res, 700, FSR)["alarm_pct"] == 1.6312
            and _bnd(res, 700, FSC3)["alarm_pct"] == 1.6116
            and _bnd(res, 700, PVD)["alarm_pct"] == 1.6116
            and _bnd(res, 700, PV)["alarm_pct"] == 1.712
            and _bnd(res, 700, PV)["pv_rollbacks_per_episode"] == 0.08
            and _bnd(res, 700, FS8)["alarm_pct"] == 1.4728
            and _bnd(res, 700, FS8PV)["alarm_pct"] == 1.5547
            and _bnd(res, 700, FS8PV)["pv_rollbacks_per_episode"] == 0.1,
            f"FSC3 {_bnd(res, 700, FSC3)['alarm_pct']} · PV "
            f"{_bnd(res, 700, PV)['alarm_pct']} · FS8_PV "
            f"{_bnd(res, 700, FS8PV)['alarm_pct']}",
        ),
        (
            "gap 900 — FSC3 1.9004(late2 0.3611) = PVD · PV 1.8225(pvrb 0.02 · "
            "이득) · FS8_PV 1.8178 · FS 1.7199",
            _bnd(res, 900, FSC3)["alarm_pct"] == 1.9004
            and _bnd(res, 900, FSC3)["late2_alarm_pct"] == 0.3611
            and _bnd(res, 900, PVD)["alarm_pct"] == 1.9004
            and _bnd(res, 900, PV)["alarm_pct"] == 1.8225
            and _bnd(res, 900, PV)["pv_rollbacks_per_episode"] == 0.02
            and _bnd(res, 900, FS8PV)["alarm_pct"] == 1.8178
            and _bnd(res, 900, FS8)["alarm_pct"] == 1.7199,
            f"FSC3 {_bnd(res, 900, FSC3)['alarm_pct']} · PV "
            f"{_bnd(res, 900, PV)['alarm_pct']}",
        ),
        (
            "gap 1,200 · 1,300 · 1,500 — FSC3 2.3707 · 1.8040 · 1.7645(pvrb 0) "
            "· FSR 2.4232 · 1.6935 · 1.7228 · FS10 2.4851 · 1.7388 · 1.8714 · "
            "FS 2.2149 · 1.5406 · 1.6138",
            _bnd(res, 1200, FSC3)["alarm_pct"] == 2.3707
            and _bnd(res, 1300, FSC3)["alarm_pct"] == 1.804
            and _bnd(res, 1500, FSC3)["alarm_pct"] == 1.7645
            and _bnd(res, 1500, FSC3)["pv_rollbacks_per_episode"] == 0.0
            and _bnd(res, 1200, FSR)["alarm_pct"] == 2.4232
            and _bnd(res, 1300, FSR)["alarm_pct"] == 1.6935
            and _bnd(res, 1500, FSR)["alarm_pct"] == 1.7228
            and _bnd(res, 1200, FS10)["alarm_pct"] == 2.4851
            and _bnd(res, 1300, FS10)["alarm_pct"] == 1.7388
            and _bnd(res, 1500, FS10)["alarm_pct"] == 1.8714
            and _bnd(res, 1200, FS8)["alarm_pct"] == 2.2149
            and _bnd(res, 1300, FS8)["alarm_pct"] == 1.5406
            and _bnd(res, 1500, FS8)["alarm_pct"] == 1.6138,
            f"1,200 {_bnd(res, 1200, FSC3)['alarm_pct']} · 1,300 "
            f"{_bnd(res, 1300, FSC3)['alarm_pct']} · 1,500 "
            f"{_bnd(res, 1500, FSC3)['alarm_pct']}",
        ),
        (
            "300~1,100 평균 — FS10 1.8617 · FSR 1.8066 · FSC3 1.8079 = PVD "
            "1.8079 · PV 1.8265 · FS8_PV 1.7545 · FS 1.7343 · 13 gap 평균 "
            "FSC3 1.8498 · PV 1.8627 · FS8_PV 1.7549",
            _near(_mean(FS10, small), 1.8617)
            and _near(_mean(FSR, small), 1.8066)
            and _near(_mean(FSC3, small), 1.8079)
            and _near(_mean(PVD, small), 1.8079)
            and _near(_mean(PV, small), 1.8265)
            and _near(_mean(FS8PV, small), 1.7545)
            and _near(_mean(FS8, small), 1.7343)
            and _near(_mean(FSC3, gaps), 1.8498)
            and _near(_mean(PV, gaps), 1.8627)
            and _near(_mean(FS8PV, gaps), 1.7549)
            and _near(_mean(FS8, gaps), 1.7409),
            f"small PVD {_mean(PVD, small)} · PV {_mean(PV, small)} · "
            f"all13 FSC3 {_mean(FSC3, gaps)} · FS8_PV "
            f"{_mean(FS8PV, gaps)}",
        ),
        (
            "PVD vs FSC3 13 gap — 0승 13무 0패 · 같은 방향 두 번째 계단을 "
            "되돌리지 않는다",
            w == 0 and lo == 0,
            f"vs FSC3 {w}승 {lo}패",
        ),
    ]
    return _pack(checks)


# ═══════════════════════════════════════════════════════════════════════════
# E. 단일 계단 — +2.0/2.5/3.0σ 영구 × 10정책
# ═══════════════════════════════════════════════════════════════════════════
def single_gate(res: dict[str, Any]) -> dict[str, Any]:
    f3, d3, r3 = _sg(res, 3.0, FSC3), _sg(res, 3.0, FS10), _sg(res, 3.0, FSR)
    f25, d25, r25 = _sg(res, 2.5, FSC3), _sg(res, 2.5, FS10), _sg(res, 2.5, FSR)
    f20, d20, r20 = _sg(res, 2.0, FSC3), _sg(res, 2.0, FS10), _sg(res, 2.0, FSR)
    checks = [
        (
            "3.0σ — FS10 0.7775/0.9 → FSR 0.7678/0.7056 → FSC3 0.7018/0.1444"
            "(fs 1.0 · q 12.93 · 동결 4.25 % · 176.2틱) = PVD(pvrb 0 · 통과 "
            "100.0) · FS 0.7225/0.7111 · FS8_PV 0.7225",
            f3["alarm_pct"] == 0.7018
            and f3["late_alarm_pct"] == 0.1444
            and f3["fs_promo_q_median"] == 12.93
            and f3["freeze_pct"] == 4.25
            and f3["mean_freeze_len"] == 176.2
            and _sg(res, 3.0, PVD)["alarm_pct"] == 0.7018
            and _sg(res, 3.0, PVD)["pv_rollbacks_per_episode"] == 0.0
            and _sg(res, 3.0, PVD)["pv_pass_stream_pct"] == 100.0
            and d3["alarm_pct"] == 0.7775
            and r3["alarm_pct"] == 0.7678
            and _sg(res, 3.0, FS8)["alarm_pct"] == 0.7225
            and _sg(res, 3.0, FS8PV)["alarm_pct"] == 0.7225,
            f"FSC3 {f3['alarm_pct']}/{f3['late_alarm_pct']} · PVD "
            f"{_sg(res, 3.0, PVD)['alarm_pct']}",
        ),
        (
            "2.5σ — FS10 1.6178/5.5944(fs 0.4) → FSR 0.808/1.8944(n 115) → "
            "FSC3 0.7236/1.6889(fs 0.78 · n 65 · q 9.26 · 동결 8.35 % · 520.2틱)"
            " = PVD(통과 78.3) · FS 0.5696/1.2222 · FS8_PV 0.5696(pass 85.0)",
            f25["alarm_pct"] == 0.7236
            and f25["late_alarm_pct"] == 1.6889
            and f25["fs_promo_n_median"] == 65.0
            and f25["fs_promo_q_median"] == 9.26
            and f25["freeze_pct"] == 8.35
            and f25["mean_freeze_len"] == 520.2
            and _sg(res, 2.5, PVD)["alarm_pct"] == 0.7236
            and _sg(res, 2.5, PVD)["pv_pass_stream_pct"] == 78.3
            and d25["alarm_pct"] == 1.6178
            and r25["alarm_pct"] == 0.808
            and _sg(res, 2.5, FS8)["alarm_pct"] == 0.5696
            and _sg(res, 2.5, FS8PV)["alarm_pct"] == 0.5696
            and _sg(res, 2.5, FS8PV)["pv_pass_stream_pct"] == 85.0,
            f"FSC3 {f25['alarm_pct']}/{f25['late_alarm_pct']} · FSR "
            f"{r25['alarm_pct']} · FS {_sg(res, 2.5, FS8)['alarm_pct']}",
        ),
        (
            "2.0σ — FS10 1.3696(fs 0.0) → FSR 1.308(fs 0.03 · n 115) → FSC3 "
            "1.2493(fs 0.07 · 6.7 % · n 77.5 · q 8.28) = PVD(통과 6.7) · FS "
            "1.1333(fs 0.13 · 13.3 %) · FS8_PV 1.1333 · FSR_PV 1.308",
            d20["alarm_pct"] == 1.3696
            and r20["alarm_pct"] == 1.308
            and r20["fs_promo_per_episode"] == 0.03
            and f20["alarm_pct"] == 1.2493
            and f20["fs_promo_per_episode"] == 0.07
            and f20["fs_promo_stream_pct"] == 6.7
            and f20["fs_promo_n_median"] == 77.5
            and f20["fs_promo_q_median"] == 8.28
            and _sg(res, 2.0, PVD)["alarm_pct"] == 1.2493
            and _sg(res, 2.0, PVD)["pv_pass_stream_pct"] == 6.7
            and _sg(res, 2.0, FS8)["alarm_pct"] == 1.1333
            and _sg(res, 2.0, FS8)["fs_promo_per_episode"] == 0.13
            and _sg(res, 2.0, FS8PV)["alarm_pct"] == 1.1333
            and _sg(res, 2.0, FSRPV)["alarm_pct"] == 1.308,
            f"FSC3 {f20['alarm_pct']} fs {f20['fs_promo_per_episode']} · "
            f"FS {_sg(res, 2.0, FS8)['alarm_pct']}",
        ),
        (
            "사후 확인은 진짜 계단 승격을 되돌리지 않는다 — 세 세기 × 6정책"
            "(PV·PVD·FS8_PV·FSR_PV) 되돌림 0.00 · 통과율 2.5σ 78.3 · 3.0σ "
            "100.0",
            all(
                _sg(res, a, p)["pv_rollbacks_per_episode"] == 0.0
                for a in (2.0, 2.5, 3.0)
                for p in (PV, PVD, FS8PV, FSRPV)
            )
            and _sg(res, 2.5, PV)["pv_pass_stream_pct"] == 78.3
            and _sg(res, 3.0, PV)["pv_pass_stream_pct"] == 100.0
            and _sg(res, 3.0, FSRPV)["pv_pass_stream_pct"] == 100.0,
            f"2.5σ 통과 PV {_sg(res, 2.5, PV)['pv_pass_stream_pct']} · 3.0σ "
            f"{_sg(res, 3.0, PV)['pv_pass_stream_pct']}",
        ),
    ]
    return _pack(checks)


# ═══════════════════════════════════════════════════════════════════════════
# F. 되돌림 — 800틱 뒤 큰 계단이 원래대로 (2.0/3.0σ)
# ═══════════════════════════════════════════════════════════════════════════
def revert_gate(res: dict[str, Any]) -> dict[str, Any]:
    f3, d3, r3 = _rv(res, 3.0, FSC3), _rv(res, 3.0, FS10), _rv(res, 3.0, FSR)
    f2, d2, r2 = _rv(res, 2.0, FSC3), _rv(res, 2.0, FS10), _rv(res, 2.0, FSR)
    p3, p2 = _rv(res, 3.0, PVD), _rv(res, 2.0, PVD)
    checks = [
        (
            "3.0σ — FSC3 2.1899/late2 0.1722/해제 뒤 0.8322(재무장 81.7) → "
            "PVD 1.8917/0.1722/0.5271(pvrb 0.67 · 66.7 % · 지연 800 · 통과 "
            "33.3 · 재무장 90.0) · PV 2.1489/0.1944/0.8900(pvrb 0.77)",
            f3["alarm_pct"] == 2.1899
            and f3["late2_alarm_pct"] == 0.1722
            and f3["post_clear_alarm_pct"] == 0.8322
            and f3["rearm_pct"] == 81.7
            and p3["alarm_pct"] == 1.8917
            and p3["late2_alarm_pct"] == 0.1722
            and p3["post_clear_alarm_pct"] == 0.5271
            and p3["pv_rollbacks_per_episode"] == 0.67
            and p3["pv_rollback_stream_pct"] == 66.7
            and p3["pv_rb_delay_median"] == 800.0
            and p3["pv_pass_stream_pct"] == 33.3
            and p3["rearm_pct"] == 90.0
            and _rv(res, 3.0, PV)["alarm_pct"] == 2.1489
            and _rv(res, 3.0, PV)["pv_rollbacks_per_episode"] == 0.77,
            f"FSC3 {f3['alarm_pct']}/{f3['post_clear_alarm_pct']} → PVD "
            f"{p3['alarm_pct']}/{p3['post_clear_alarm_pct']}",
        ),
        (
            "2.0σ — FSC3 2.5051/late2 4.3167/해제 뒤 0.9916 → PVD 2.3351/"
            "4.3167/0.3883(pvrb 0.13 · 13.3 % · 지연 775 · 통과 11.7 · 재무장 "
            "95.0) · PV 2.4156/0.4492(pvrb 0.27 · 20.0 %) · FS8_PV 2.3888",
            f2["alarm_pct"] == 2.5051
            and f2["late2_alarm_pct"] == 4.3167
            and f2["post_clear_alarm_pct"] == 0.9916
            and p2["alarm_pct"] == 2.3351
            and p2["late2_alarm_pct"] == 4.3167
            and p2["post_clear_alarm_pct"] == 0.3883
            and p2["pv_rollbacks_per_episode"] == 0.13
            and p2["pv_rollback_stream_pct"] == 13.3
            and p2["pv_rb_delay_median"] == 775.0
            and p2["pv_pass_stream_pct"] == 11.7
            and p2["rearm_pct"] == 95.0
            and _rv(res, 2.0, PV)["alarm_pct"] == 2.4156
            and _rv(res, 2.0, PV)["pv_rollbacks_per_episode"] == 0.27
            and _rv(res, 2.0, FS8PV)["alarm_pct"] == 2.3888,
            f"FSC3 {f2['alarm_pct']}/{f2['post_clear_alarm_pct']} → PVD "
            f"{p2['alarm_pct']}/{p2['post_clear_alarm_pct']}",
        ),
        (
            "비교군 — 3.0σ FS10 2.3373/1.0759 · FSR 2.1239/0.8575 · FS 1.9895/"
            "0.8557 · FS8_PV 1.9533 · 2.0σ FS10 2.6877 · FSR 2.6062 · FS "
            "2.3877/0.8831 · FS8_PV late2 3.9111",
            d3["alarm_pct"] == 2.3373
            and d3["post_clear_alarm_pct"] == 1.0759
            and r3["alarm_pct"] == 2.1239
            and r3["post_clear_alarm_pct"] == 0.8575
            and _rv(res, 3.0, FS8)["alarm_pct"] == 1.9895
            and _rv(res, 3.0, FS8)["post_clear_alarm_pct"] == 0.8557
            and _rv(res, 3.0, FS8PV)["alarm_pct"] == 1.9533
            and d2["alarm_pct"] == 2.6877
            and r2["alarm_pct"] == 2.6062
            and _rv(res, 2.0, FS8)["alarm_pct"] == 2.3877
            and _rv(res, 2.0, FS8)["post_clear_alarm_pct"] == 0.8831
            and _rv(res, 2.0, FS8PV)["late2_alarm_pct"] == 3.9111,
            f"3.0σ FSR {r3['alarm_pct']} · FS {_rv(res, 3.0, FS8)['alarm_pct']}"
            f" · FS8_PV {_rv(res, 3.0, FS8PV)['alarm_pct']}",
        ),
        (
            "PVD < FSC3 두 세기 모두(2.0σ −0.170 · 3.0σ −0.298) · PV 도 낮다"
            "(−0.090 · −0.041) · PVD 는 두 세기 모두 PV 보다 낮다",
            p2["alarm_pct"] < f2["alarm_pct"]
            and p3["alarm_pct"] < f3["alarm_pct"]
            and _rv(res, 3.0, PV)["alarm_pct"] < f3["alarm_pct"]
            and _rv(res, 2.0, PV)["alarm_pct"] < f2["alarm_pct"]
            and p3["alarm_pct"] < _rv(res, 3.0, PV)["alarm_pct"]
            and p2["alarm_pct"] < _rv(res, 2.0, PV)["alarm_pct"],
            f"3.0σ {f3['alarm_pct']} → PV {_rv(res, 3.0, PV)['alarm_pct']} → "
            f"PVD {p3['alarm_pct']} · 2.0σ {f2['alarm_pct']} → PV "
            f"{_rv(res, 2.0, PV)['alarm_pct']} → PVD {p2['alarm_pct']}",
        ),
    ]
    return _pack(checks)


# ═══════════════════════════════════════════════════════════════════════════
# G. 짧은 계단(flash) — +2.5/3.0σ 가 250틱만 버티고 사라진다
# ═══════════════════════════════════════════════════════════════════════════
def flash_gate(res: dict[str, Any]) -> dict[str, Any]:
    f3, d3, r3 = _fl(res, 3.0, FSC3), _fl(res, 3.0, FS10), _fl(res, 3.0, FSR)
    f25, d25 = _fl(res, 2.5, FSC3), _fl(res, 2.5, FS10)
    p3, p25 = _fl(res, 3.0, PVD), _fl(res, 2.5, PVD)
    checks = [
        (
            "3.0σ — FSC3 6.4812/해제 뒤 11.4014(fs 1.98) → PVD 2.2931/3.0705"
            "(fs 1.00 · pvrb 1.00 · 100.0 % · 지연 200 · 통과 0.0) · PV = PVD · "
            "FS8_PV 2.2228 · FSR_PV 2.1913",
            f3["alarm_pct"] == 6.4812
            and f3["post_clear_alarm_pct"] == 11.4014
            and f3["fs_promo_per_episode"] == 1.98
            and p3["alarm_pct"] == 2.2931
            and p3["post_clear_alarm_pct"] == 3.0705
            and p3["fs_promo_per_episode"] == 1.0
            and p3["pv_rollbacks_per_episode"] == 1.0
            and p3["pv_rollback_stream_pct"] == 100.0
            and p3["pv_rb_delay_median"] == 200.0
            and p3["pv_pass_stream_pct"] == 0.0
            and _fl(res, 3.0, PV)["alarm_pct"] == 2.2931
            and _fl(res, 3.0, FS8PV)["alarm_pct"] == 2.2228
            and _fl(res, 3.0, FSRPV)["alarm_pct"] == 2.1913,
            f"FSC3 {f3['alarm_pct']}/{f3['post_clear_alarm_pct']} → PVD "
            f"{p3['alarm_pct']}/{p3['post_clear_alarm_pct']}",
        ),
        (
            "2.5σ — FSC3 3.9283/6.9798(fs 1.37) → PVD 1.3728/1.8243(fs 0.82 · "
            "pvrb 0.80 · 80.0 % · 지연 200 · 통과 1.7) · FSR_PV 1.2243 · "
            "FS8_PV 1.8467 · FS10 3.8768 · FS 4.9779 · FSR 3.1120",
            f25["alarm_pct"] == 3.9283
            and f25["post_clear_alarm_pct"] == 6.9798
            and f25["fs_promo_per_episode"] == 1.37
            and p25["alarm_pct"] == 1.3728
            and p25["post_clear_alarm_pct"] == 1.8243
            and p25["fs_promo_per_episode"] == 0.82
            and p25["pv_rollbacks_per_episode"] == 0.8
            and p25["pv_rollback_stream_pct"] == 80.0
            and p25["pv_rb_delay_median"] == 200.0
            and p25["pv_pass_stream_pct"] == 1.7
            and _fl(res, 2.5, FSRPV)["alarm_pct"] == 1.2243
            and _fl(res, 2.5, FS8PV)["alarm_pct"] == 1.8467
            and d25["alarm_pct"] == 3.8768
            and _fl(res, 2.5, FS8)["alarm_pct"] == 4.9779
            and _fl(res, 2.5, FSR)["alarm_pct"] == 3.112,
            f"FSC3 {f25['alarm_pct']}/{f25['post_clear_alarm_pct']} → PVD "
            f"{p25['alarm_pct']}/{p25['post_clear_alarm_pct']}",
        ),
        (
            "비교군 3.0σ — FS10 8.2649(15.5408 · fs 1.62) · FS 9.2312(17.6778"
            " · fs 1.85) · FSR 7.5960(14.0601 · fs 1.92) · P 2.7141 · "
            "S100RK 2.9268 · 검출 100.0 전 정책",
            d3["alarm_pct"] == 8.2649
            and d3["post_clear_alarm_pct"] == 15.5408
            and d3["fs_promo_per_episode"] == 1.62
            and _fl(res, 3.0, FS8)["alarm_pct"] == 9.2312
            and _fl(res, 3.0, FS8)["post_clear_alarm_pct"] == 17.6778
            and _fl(res, 3.0, FS8)["fs_promo_per_episode"] == 1.85
            and r3["alarm_pct"] == 7.596
            and r3["post_clear_alarm_pct"] == 14.0601
            and r3["fs_promo_per_episode"] == 1.92
            and _fl(res, 3.0, P35)["alarm_pct"] == 2.7141
            and _fl(res, 3.0, BASE)["alarm_pct"] == 2.9268
            and all(
                _fl(res, a, p)["detect_200_pct"] == 100.0
                for a in (2.5, 3.0)
                for p in CORE
            ),
            f"FS10 {d3['alarm_pct']} · FS {_fl(res, 3.0, FS8)['alarm_pct']} · "
            f"FSR {r3['alarm_pct']}",
        ),
        (
            "되돌림이 재승격 연쇄를 끊는다 — 3.0σ fs 승격 1.98 → 1.00 · "
            "해제 뒤 알람 −73.1 %(11.4014 → 3.0705) · 전체 −64.6 % · 2.5σ "
            "−65.0 % · 3.0σ PV = PVD(되돌림 방향 계단이라 같다)",
            p3["fs_promo_per_episode"] == 1.0
            and _near(
                (p3["post_clear_alarm_pct"] / f3["post_clear_alarm_pct"] - 1)
                * 100,
                -73.1,
                0.1,
            )
            and _near(
                (p3["alarm_pct"] / f3["alarm_pct"] - 1) * 100, -64.6, 0.1
            )
            and _near(
                (p25["alarm_pct"] / f25["alarm_pct"] - 1) * 100, -65.0, 0.1
            )
            and _fl(res, 3.0, PV)["alarm_pct"] == p3["alarm_pct"]
            and _fl(res, 2.5, PV)["alarm_pct"] == p25["alarm_pct"],
            f"3.0σ fs {f3['fs_promo_per_episode']} → "
            f"{p3['fs_promo_per_episode']} · post "
            f"{f3['post_clear_alarm_pct']} → {p3['post_clear_alarm_pct']}",
        ),
    ]
    return _pack(checks)


# ═══════════════════════════════════════════════════════════════════════════
# H. 폐루프 — 10정책 × 8시나리오
# ═══════════════════════════════════════════════════════════════════════════
def loop_gate(res: dict[str, Any]) -> dict[str, Any]:
    quiet_ok = True
    for sc, val in zip(CLEAN, (0.1355, 0.2395, 0.9442, 0.2797), strict=True):
        for pol in CORE:
            r = _lp(res, sc, pol)
            quiet_ok = quiet_ok and r["alarm_pct"] == val
            quiet_ok = quiet_ok and r["fs_promo_per_episode"] == 0.0
            quiet_ok = quiet_ok and r["pv_rollbacks_per_episode"] == 0.0
    checks = [
        (
            "조용한 4시나리오 — null 0.1355 · drift_002 0.2395 · drift_004 "
            "0.9442 · var_drift 0.2797 코어 10정책 모두 같다(승격·되돌림 0)",
            quiet_ok,
            " / ".join(f"{sc} {_lp(res, sc, FSC3)['alarm_pct']}" for sc in CLEAN),
        ),
        (
            "step — FS10 1.2841 → FSR 1.2312 → FSC3 1.1851 = PV = PVD(fs 0.07 "
            "· pvrb 0.00 · 통과 6.7) · FS8_PV 1.1522 · 검출 100.0",
            _lp(res, "step", FS10)["alarm_pct"] == 1.2841
            and _lp(res, "step", FSR)["alarm_pct"] == 1.2312
            and _lp(res, "step", FSC3)["alarm_pct"] == 1.1851
            and _lp(res, "step", PVD)["alarm_pct"] == 1.1851
            and _lp(res, "step", PVD)["pv_rollbacks_per_episode"] == 0.0
            and _lp(res, "step", PVD)["pv_pass_stream_pct"] == 6.7
            and _lp(res, "step", FS8PV)["alarm_pct"] == 1.1522
            and _lp(res, "step", FSC3)["detect_200_pct"] == 100.0,
            f"FSC3 {_lp(res, 'step', FSC3)['alarm_pct']} · FS8_PV "
            f"{_lp(res, 'step', FS8PV)['alarm_pct']}",
        ),
        (
            "step_clear — FS10 1.0884(해제 뒤 0.2646) → FSR 1.1116(0.4277) → "
            "FSC3 1.0833/0.5014(재무장 85.0) → PVD 0.9725/0.2490(pvrb 0.10 · "
            "통과 1.7 · 재무장 95.0) = PV · FS8_PV 0.8870/0.2345 · 검출 98.33",
            _lp(res, "step_clear", FS10)["alarm_pct"] == 1.0884
            and _lp(res, "step_clear", FS10)["post_clear_alarm_pct"] == 0.2646
            and _lp(res, "step_clear", FSR)["alarm_pct"] == 1.1116
            and _lp(res, "step_clear", FSR)["post_clear_alarm_pct"] == 0.4277
            and _lp(res, "step_clear", FSC3)["alarm_pct"] == 1.0833
            and _lp(res, "step_clear", FSC3)["post_clear_alarm_pct"] == 0.5014
            and _lp(res, "step_clear", FSC3)["rearm_pct"] == 85.0
            and _lp(res, "step_clear", PVD)["alarm_pct"] == 0.9725
            and _lp(res, "step_clear", PVD)["post_clear_alarm_pct"] == 0.249
            and _lp(res, "step_clear", PVD)["pv_rollbacks_per_episode"] == 0.1
            and _lp(res, "step_clear", PVD)["pv_pass_stream_pct"] == 1.7
            and _lp(res, "step_clear", PVD)["rearm_pct"] == 95.0
            and _lp(res, "step_clear", PV)["alarm_pct"] == 0.9725
            and _lp(res, "step_clear", FS8PV)["alarm_pct"] == 0.887
            and _lp(res, "step_clear", FS8PV)["post_clear_alarm_pct"] == 0.2345
            and _lp(res, "step_clear", FSC3)["detect_200_pct"] == 98.33,
            f"FSC3 {_lp(res, 'step_clear', FSC3)['alarm_pct']} → PVD "
            f"{_lp(res, 'step_clear', PVD)['alarm_pct']} · post "
            f"{_lp(res, 'step_clear', FSC3)['post_clear_alarm_pct']} → "
            f"{_lp(res, 'step_clear', PVD)['post_clear_alarm_pct']}",
        ),
        (
            "drift_step — FS10 1.3826(96.67) → FSR 1.408(96.67) → FSC3 1.4062"
            "(95.0 · fs 0.90) = PVD(pvrb 0.00 · 통과 90.0) · PV 1.4043 · "
            "FS8_PV 1.3714",
            _lp(res, "drift_step", FS10)["alarm_pct"] == 1.3826
            and _lp(res, "drift_step", FS10)["detect_200_pct"] == 96.67
            and _lp(res, "drift_step", FSR)["alarm_pct"] == 1.408
            and _lp(res, "drift_step", FSC3)["alarm_pct"] == 1.4062
            and _lp(res, "drift_step", FSC3)["detect_200_pct"] == 95.0
            and _lp(res, "drift_step", FSC3)["fs_promo_per_episode"] == 0.9
            and _lp(res, "drift_step", PVD)["alarm_pct"] == 1.4062
            and _lp(res, "drift_step", PVD)["pv_rollbacks_per_episode"] == 0.0
            and _lp(res, "drift_step", PVD)["pv_pass_stream_pct"] == 90.0
            and _lp(res, "drift_step", PV)["alarm_pct"] == 1.4043
            and _lp(res, "drift_step", FS8PV)["alarm_pct"] == 1.3714,
            f"FSC3 {_lp(res, 'drift_step', FSC3)['alarm_pct']} · PV "
            f"{_lp(res, 'drift_step', PV)['alarm_pct']}",
        ),
        (
            "step_two — FS10 2.4391 → FSR 2.3428 → FSC3 2.2957(late2 3.9278) "
            "= PV = PVD(pvrb 0.00 · 통과 13.3) · FS8_PV 2.1833 = FS · det2 100",
            _lp(res, "step_two", FS10)["alarm_pct"] == 2.4391
            and _lp(res, "step_two", FSR)["alarm_pct"] == 2.3428
            and _lp(res, "step_two", FSC3)["alarm_pct"] == 2.2957
            and _lp(res, "step_two", FSC3)["late2_alarm_pct"] == 3.9278
            and _lp(res, "step_two", PVD)["alarm_pct"] == 2.2957
            and _lp(res, "step_two", PVD)["pv_rollbacks_per_episode"] == 0.0
            and _lp(res, "step_two", PVD)["pv_pass_stream_pct"] == 13.3
            and _lp(res, "step_two", FS8PV)["alarm_pct"] == 2.1833
            and _lp(res, "step_two", FS8)["alarm_pct"] == 2.1833
            and _lp(res, "step_two", FSC3)["detect2_200_pct"] == 100.0,
            f"FSC3 {_lp(res, 'step_two', FSC3)['alarm_pct']} · PVD "
            f"{_lp(res, 'step_two', PVD)['alarm_pct']}",
        ),
    ]
    return _pack(checks)


# ═══════════════════════════════════════════════════════════════════════════
# I. 동결 중 분산 드리프트 — 3시나리오 × 10정책
# ═══════════════════════════════════════════════════════════════════════════
def varfreeze_gate(res: dict[str, Any]) -> dict[str, Any]:
    v1, r1 = _vf(res, "var_step", FSC3), _vf(res, "var_step", FSR)
    v3, r3 = _vf(res, "var_step_3", FSC3), _vf(res, "var_step_3", FSR)
    vg, rg = _vf(res, "var_step_g700", FSC3), _vf(res, "var_step_g700", FSR)
    checks = [
        (
            "var_step — FS10 1.4 → FSR 1.3772 → FSC3 1.2996 = PVD(pvrb 0.00 · "
            "통과 10.0) · FS 1.2058 · FS8_PV 1.2058 · S100RK = P 1.4862",
            _vf(res, "var_step", FS10)["alarm_pct"] == 1.4
            and r1["alarm_pct"] == 1.3772
            and v1["alarm_pct"] == 1.2996
            and _vf(res, "var_step", PVD)["alarm_pct"] == 1.2996
            and _vf(res, "var_step", PVD)["pv_rollbacks_per_episode"] == 0.0
            and _vf(res, "var_step", PVD)["pv_pass_stream_pct"] == 10.0
            and _vf(res, "var_step", FS8)["alarm_pct"] == 1.2058
            and _vf(res, "var_step", FS8PV)["alarm_pct"] == 1.2058
            and _vf(res, "var_step", BASE)["alarm_pct"] == 1.4862,
            f"FSR {r1['alarm_pct']} → FSC3 {v1['alarm_pct']}",
        ),
        (
            "var_step_3 — FS10 0.8536 → FSR 0.7975(n 40) → FSC3 0.9438(fs 1.0 "
            "· n 65 · 대기 1.0) = PVD(pvrb 0.00 · 통과 100.0) · FS 0.7826",
            _vf(res, "var_step_3", FS10)["alarm_pct"] == 0.8536
            and r3["alarm_pct"] == 0.7975
            and r3["fs_promo_n_median"] == 40.0
            and v3["alarm_pct"] == 0.9438
            and v3["fs_promo_n_median"] == 65.0
            and _vf(res, "var_step_3", PVD)["alarm_pct"] == 0.9438
            and _vf(res, "var_step_3", PVD)["pv_rollbacks_per_episode"] == 0.0
            and _vf(res, "var_step_3", PVD)["pv_pass_stream_pct"] == 100.0
            and _vf(res, "var_step_3", FS8)["alarm_pct"] == 0.7826,
            f"FSR {r3['alarm_pct']} → FSC3 {v3['alarm_pct']}",
        ),
        (
            "var_step_g700 — P 1.9848 → FS10 1.9478 → FSR 1.9083 → FSC3 "
            "1.8634 = PVD(pvrb 0.00 · 통과 6.7) · PV 1.8812(pvrb 0.03 · 손해) "
            "· FS8_PV 1.8319 · det2 100.0",
            _vf(res, "var_step_g700", P35)["alarm_pct"] == 1.9848
            and _vf(res, "var_step_g700", FS10)["alarm_pct"] == 1.9478
            and rg["alarm_pct"] == 1.9083
            and vg["alarm_pct"] == 1.8634
            and _vf(res, "var_step_g700", PVD)["alarm_pct"] == 1.8634
            and _vf(res, "var_step_g700", PVD)["pv_rollbacks_per_episode"] == 0.0
            and _vf(res, "var_step_g700", PVD)["pv_pass_stream_pct"] == 6.7
            and _vf(res, "var_step_g700", PV)["alarm_pct"] == 1.8812
            and _vf(res, "var_step_g700", PV)["pv_rollbacks_per_episode"] == 0.03
            and _vf(res, "var_step_g700", FS8PV)["alarm_pct"] == 1.8319
            and vg["detect2_200_pct"] == 100.0,
            f"FSR {rg['alarm_pct']} → FSC3 {vg['alarm_pct']} · PV "
            f"{_vf(res, 'var_step_g700', PV)['alarm_pct']}",
        ),
    ]
    return _pack(checks)


# ═══════════════════════════════════════════════════════════════════════════
# J. 35행 종합 — 일곱 갈래 × 정책
# ═══════════════════════════════════════════════════════════════════════════
def composite_gate(res: dict[str, Any]) -> dict[str, Any]:
    wd, td, ld = _pairwise(res, PVD, FSC3)
    wa, ta, la = _pairwise(res, PV, FSC3)
    w8, t8, l8 = _pairwise(res, FS8PV, FSC3)
    wf, tf, lf = _pairwise(res, FS8PV, FS8)
    wpf, tpf, lpf = _pairwise(res, PVD, FSR)
    w10, t10, l10 = _pairwise(res, PVD, FS10)
    pvd_wins = sorted(
        (key, r.get("gap"), r.get("amp2"), r.get("scenario"))
        for key, r in _scenario_rows(res)
        if r["policy"] == PVD
        and r["alarm_pct"]
        < _row(
            [x for x in res[key]["rows"]
             if x.get("gap") == r.get("gap")
             and x.get("amp2") == r.get("amp2")
             and x.get("scenario") == r.get("scenario")],
            policy=FSC3,
        )["alarm_pct"]
    )
    pv_losses = [
        (key, r.get("gap"), r.get("amp2"), r.get("scenario"))
        for key, r in _scenario_rows(res)
        if r["policy"] == PV
        and r["alarm_pct"]
        > _row(
            [x for x in res[key]["rows"]
             if x.get("gap") == r.get("gap")
             and x.get("amp2") == r.get("amp2")
             and x.get("scenario") == r.get("scenario")],
            policy=FSC3,
        )["alarm_pct"]
    ]
    two_step = all(
        (k in ("strength", "boundary", "varfreeze") or sc == "step_two")
        for k, _, _, sc in pv_losses
    )
    checks = [
        (
            "35행 평균 — S100RK 4.1282 · P 2.7076 · FS10 1.9045 · FS 1.7940 · "
            "FSR 1.7971 · FSC3 1.7799 · PV 1.5873 · PVD 1.5707 · FS8_PV 1.5029 "
            "· FSR_PV 1.5895",
            _mean_alarm(res, BASE) == 4.1282
            and _mean_alarm(res, P35) == 2.7076
            and _mean_alarm(res, FS10) == 1.9045
            and _mean_alarm(res, FS8) == 1.794
            and _mean_alarm(res, FSR) == 1.7971
            and _mean_alarm(res, FSC3) == 1.7799
            and _mean_alarm(res, PV) == 1.5873
            and _mean_alarm(res, PVD) == 1.5707
            and _mean_alarm(res, FS8PV) == 1.5029
            and _mean_alarm(res, FSRPV) == 1.5895
            and len(_scenario_rows(res)) == 386,
            f"FSC3 {_mean_alarm(res, FSC3)} · PV {_mean_alarm(res, PV)} · "
            f"PVD {_mean_alarm(res, PVD)} · FS8_PV "
            f"{_mean_alarm(res, FS8PV)}",
        ),
        (
            "PVD vs FSC3 — 5승 30무 0패 · 승 = 되돌림 2.0·3.0σ · flash "
            "2.5·3.0σ · step_clear(5행) · 어느 행도 나빠지지 않는다",
            (wd, td, ld) == (5, 30, 0)
            and len(pvd_wins) == 5
            and {x[0] for x in pvd_wins} == {"revert", "flash", "loop"},
            f"W/T/L {wd}/{td}/{ld} · 승 {[x[0] for x in pvd_wins]}",
        ),
        (
            "PV(방향 무관) vs FSC3 — 8승 18무 9패 · 패 9행 모두 같은 방향 "
            "두 번째 계단(gap 300~800 3.0σ · gap 700 1.5σ · var_step_g700)",
            (wa, ta, la) == (8, 18, 9)
            and len(pv_losses) == 9
            and two_step,
            f"W/T/L {wa}/{ta}/{la} · 패 {len(pv_losses)}행",
        ),
        (
            "FS8_PV vs FSC3 — 30승 4무 1패(유일한 패 single 3.0σ 0.7225 vs "
            "0.7018 = FS8 값) · FS8_PV vs FS8 — 8승 19무 8패",
            (w8, t8, l8) == (30, 4, 1)
            and (wf, tf, lf) == (8, 19, 8)
            and _sg(res, 3.0, FS8PV)["alarm_pct"] == 0.7225,
            f"vs FSC3 {w8}/{t8}/{l8} · vs FS8 {wf}/{tf}/{lf}",
        ),
        (
            "PVD vs FSR — 23승 4무 8패 · PVD vs FS10 — 28승 4무 3패",
            (wpf, tpf, lpf) == (23, 4, 8)
            and (w10, t10, l10) == (28, 4, 3),
            f"vs FSR {wpf}/{tpf}/{lpf} · vs FS10 {w10}/{t10}/{l10}",
        ),
    ]
    return _pack(checks)


SECTIONS = (
    ("setup", "설정·상수·정책·결정론", setup_gate),
    ("calib", "교정 — 승격 문턱 · PV Q_pv 분포 · 오되돌림 0 %", calib_gate),
    ("strength", "세기 스윕 — gap 700틱 · 1.0~3.0σ × 19정책", strength_gate),
    ("bnd", "큰 계단 경계 — gap 300~1,500틱 · 3.0σ × 10정책", boundary_gate),
    ("single", "단일 계단 — 2.0/2.5/3.0σ × 10정책", single_gate),
    ("revert", "되돌림 — 800틱 뒤 큰 계단이 원래대로 (2.0/3.0σ)", revert_gate),
    ("flash", "짧은 계단 — 250틱만 버티는 계단 (2.5/3.0σ)", flash_gate),
    ("loop", "폐루프 — 10정책 × 8시나리오", loop_gate),
    ("varf", "동결 중 분산 드리프트 — 3시나리오 × 10정책", varfreeze_gate),
    ("composite", "35행 종합 — 일곱 갈래 × 정책 · 승/무/패", composite_gate),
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
        "--json", required=True, help="pv_rollback.py --json 결과 경로"
    )
    ap.add_argument("--out", default=None)
    ap.add_argument("--txt", default=None)
    args = ap.parse_args()

    res = json.loads(Path(args.json).read_text(encoding="utf-8"))
    ev = evaluate(res)

    lines: list[str] = []
    lines.append("39편 게이트 — 승격 뒤 사후 확인(PV)과 되돌림(rollback)")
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
        p.write_text(
            json.dumps(ev, ensure_ascii=False, indent=1), encoding="utf-8"
        )
    if args.txt:
        p = Path(args.txt)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")
    return 0 if ev["green"] else 1


if __name__ == "__main__":
    sys.exit(main())
