"""36편 게이트 — 동결 시작 계단 승격을 한 화면에.

· setup    — 환경 · 35편 상수 그대로 · 새 상수(FS_Q_TH 8.0 · FS_P_SAFE 25 ·
             FS_HORIZON 200 · FS_SKIP 10 · 문턱 6/8/10/12 · P_SAFE 25/50/100) ·
             추천 FS10 · 43정책 플래그 · 표본 수 · 결정론
· calib    — 동결 시작 Q: 0σ max 2.18 · 1.5σ pass8 0.0 · 2.0σ q50 6.05 ·
             pass8 13.0 · pass10 0.5 · 2.5σ q50 9.21 · pass10 37.5 ·
             3.0σ q50 13.39 · pass10 97.0 · pass12 72.0 · pass8 100.0
· strength — gap 700 세기: 3.0σ S100RK 7.4210/22.4611 → P 1.7957/0.15 →
             FS10 1.6496/0.1778 (fs 0.1 · promo 0.97 · det2 100.0) ·
             1.0σ 검출: FS6 73.33 · FS 90.0 · FS10 96.67 · FS12 100.0 ·
             FSA 45.0
· bnd      — 큰 계단(3.0σ) 경계 gap 300~1,500: 승격 0 이던 gap 1,300~1,500 이
             FS10 에서 late2 25.7667 → 0.1833 · gap 300~1,200 은 P 와 같거나 낫다
· single   — 새 시나리오 단일 계단: 3.0σ 6.3670/23.5333 → FS10 0.7775/0.90
             (fs 0.98 · q 최소 10.0 · 지연 50틱 · 검출 100.0) ·
             2.5σ 3.0656/11.6667 → 1.6178/5.5944 · 2.0σ FS10 그대로 ·
             FSA 2.0σ 검출 90.0
· revert   — 되돌림 3.0σ: P 되돌림 뒤 15.7575 (재무장 20.0) → FS10 1.0759
             (재무장 76.7) · 총 알람 6.5105 → 2.3373 · 2.0σ 는 P 와 같다
· loop     — 8시나리오: null·drift·var_drift·step_two 그대로 ·
             step 1.3264 → FS10 1.2841 (검출 100.0) · step_clear P 와 동일 ·
             drift_step FS 는 검출 95.0 로 내려간다
· varf     — 동결 중 분산: var_step 1.4862 → FS10 1.4000 ·
             var_step_3 5.2366 → 0.8536 · var_step_g700 1.9848 → 1.9478 ·
             FSA g700 검출 96.67

  python3 experiments/physical_ai/day36/gate36.py --json <run.json>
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
    from experiments.physical_ai.day36 import freeze_start_promote as S36
except ImportError:  # 스크립트로 직접 실행할 때
    if str(_ROOT) not in sys.path:
        sys.path.insert(0, str(_ROOT))
    from experiments.physical_ai.day36 import (  # type: ignore
        freeze_start_promote as S36,
    )

BASE = "S100RK_F1200"
P35 = "S100RK_P_F1200"
FS = "S100RK_FS_F1200"
FS6 = "S100RK_FS6_F1200"
FS10 = "S100RK_FS10_F1200"
FS12 = "S100RK_FS12_F1200"
FS50 = "S100RK_FS50_F1200"
FS100 = "S100RK_FS100_F1200"
FSA = "S100RK_FSA_F1200"
SONLY = "S100RK_S_F1200"
CORE = (BASE, P35, FS10, FS, FS12, SONLY, FSA)
STRENGTH = CORE + (FS6, FS50, FS100)


def _pack(checks: list[tuple[str, bool, Any]]) -> dict[str, Any]:
    passed = sum(1 for _, ok, _ in checks if ok)
    return {
        "passed": passed,
        "total": len(checks),
        "green": passed == len(checks),
        "checks": [{"label": lbl, "ok": bool(ok), "value": v} for lbl, ok, v in checks],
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


def _pair(r: dict[str, Any], late: str = "late2_alarm_pct") -> str:
    return f"{r['alarm_pct']}/{r[late]} fs {r['fs_promo_per_episode']}"


# ═══════════════════════════════════════════════════════════════════════════
# A. 설정 · 상수 · 정책 · 결정론
# ═══════════════════════════════════════════════════════════════════════════
def setup_gate(res: dict[str, Any]) -> dict[str, Any]:
    env, c, smp, det = (
        res["env"],
        res["constants"],
        res["samples"],
        res["determinism"],
    )
    import numpy as np

    z = S36.D25.gen_ar1(
        np.random.default_rng(res["seeds"]["base"] + 13), 16, 120, S36.PHI
    )
    fp = {
        "d2_mean_16x120": round(float(S36.D25.d2_with_true_cov(z).mean()), 6),
        "lag1_mean": round(
            float(
                np.mean(
                    (z[:, 1:] * z[:, :-1]).sum(axis=(1, 2))
                    / (z[:, :-1] ** 2).sum(axis=(1, 2))
                )
            ),
            6,
        ),
    }
    fl = S36.FLAGS36
    new_names = (FS, FS6, FS10, FS12, FS50, FS100, FSA, SONLY)
    fs_ok = True
    for name in new_names:
        f = fl[name]
        fs_ok = fs_ok and f["fs"] in ("threshold", "always")
        if name != SONLY:  # S 는 35편 승격 없이(34편 골격) fs 만 단다
            fs_ok = fs_ok and f["promo"] == S36.FLAGS35[P35]["promo"]
    old_fs_none = all(
        fl[k]["fs"] is None for k in fl if k not in new_names
    )
    f10 = fl[FS10]
    rows = (
        res["calibration"]["rows"],
        res["strength"]["rows"],
        res["boundary"]["rows"],
        res["single"]["rows"],
        res["revert"]["rows"],
        res["loop"]["rows"],
        res["varfreeze"]["rows"],
    )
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
            "새 상수 — FS_Q_TH 8.0 · FS_P_SAFE 25 · FS_SKIP 10 · FS_HORIZON 200 · 문턱 "
             "6/8/10/12 "
            "· P_SAFE 25/50/100 · 추천 FS10",
            S36.FS_Q_TH == 8.0
            and S36.FS_P_SAFE == 25
            and S36.FS_SKIP == 10
            and S36.FS_HORIZON == 200
            and S36.FS_QTHS == (6.0, 8.0, 10.0, 12.0)
            and S36.FS_SAFES == (25, 50, 100)
            and S36.REC36 == FS10
            and c["fs_q_th"] == 8.0
            and c["fs_p_safe"] == 25
            and c["fs_horizon"] == 200
            and c["fs_skip"] == 10
            and c["rec_pol"] == FS10,
            f"qth {c['fs_q_th']} · safe {c['fs_p_safe']} · "
            f"hor {c['fs_horizon']} · "
            f"skip {c['fs_skip']} · rec {c['rec_pol']}",
        ),
        (
            "정책 — FLAGS36 43키 · 신규 8정책 fs 있음 · 나머지 fs None · FS10 = 35편 P "
             "+ fs(10·25)",
            len(fl) == 43
            and fs_ok
            and old_fs_none
            and f10["promo"] == "threshold"
            and f10["q_th"] == 8.0
            and f10["p_safe"] == 25
            and f10["fs"] == "threshold"
            and f10["fs_qth"] == 10.0
            and f10["fs_safe"] == 25
            and fl[FSA]["fs"] == "always"
            and fl[SONLY]["promo"] is None,
            f"keys {len(fl)} · FS10 fs {f10['fs']} "
            f"q {f10['fs_qth']} safe {f10['fs_safe']} · "
            f"S promo {fl[SONLY]['promo']} · FSA fs {fl[FSA]['fs']}",
        ),
        (
            "코어 7정책 · 세기 10정책 · run.json core_pol == CORE36",
            tuple(c["core_pol"]) == CORE
            and tuple(c["strength_pol"]) == STRENGTH
            and c["core_pol"] == list(S36.CORE36)
            and c["strength_pol"] == list(S36.STRENGTH_POL36)
            and len(CORE) == 7
            and len(STRENGTH) == 10,
            f"core {len(c['core_pol'])} · strength {len(c['strength_pol'])}",
        ),
        (
            "표본 — 교정 1,200스트림 × 5관측 = 6,000점검 · 세기 11,040,000 · 경계 "
             "25,116,000 "
             "· "
            "단일 5,796,000 · 되돌림 3,864,000 · 폐루프 15,456,000 · 분산 5,796,000틱",
            smp["calibration_streams"] == 1200
            and smp["calibration_checks"] == 6000
            and smp["strength_ticks"] == 11040000
            and smp["boundary_ticks"] == 25116000
            and smp["single_ticks"] == 5796000
            and smp["revert_ticks"] == 3864000
            and smp["loop_ticks"] == 15456000
            and smp["varfreeze_ticks"] == 5796000,
            f"cal {smp['calibration_checks']} · str {smp['strength_ticks']} · "
            f"bnd {smp['boundary_ticks']} · single {smp['single_ticks']} · "
            f"rev {smp['revert_ticks']} · loop {smp['loop_ticks']} · "
            f"vf {smp['varfreeze_ticks']}",
        ),
        (
            "행 수 — 교정 30 · 세기 40 · 경계 91 · 단일 21 · 되돌림 14 · 폐루프 56 · "
             "분산 "
             "21 · "
            "결정론 지문 일치",
            [len(r) for r in rows] == [30, 40, 91, 21, 14, 56, 21]
            and det == fp,
            f"{[len(r) for r in rows]} · fp {det['d2_mean_16x120']}/{det['lag1_mean']}",
        ),
    ]
    return _pack(checks)


# ═══════════════════════════════════════════════════════════════════════════
# B. 동결 시작 Q 교정
# ═══════════════════════════════════════════════════════════════════════════
def calib_gate(res: dict[str, Any]) -> dict[str, Any]:
    c = res["calibration"]
    r0 = _cal(res, 0.0, 15)
    r0_40 = _cal(res, 0.0, 40)
    r10 = _cal(res, 1.0, 40)
    r15 = _cal(res, 1.5, 40)
    r20 = _cal(res, 2.0, 40)
    r25 = _cal(res, 2.5, 40)
    r30 = _cal(res, 3.0, 40)
    amps = [float(a) for a in c["amps"]]
    q50s = [_cal(res, a, 40)["q50"] for a in amps]
    mono = all(q50s[i] < q50s[i + 1] for i in range(len(q50s) - 1))
    order_ok = all(
        _cal(res, a, n)["pass"]["8"] >= _cal(res, a, n)["pass"]["10"]
        >= _cal(res, a, n)["pass"]["12"]
        for a in amps
        for n in c["ns"]
    )
    checks = [
        (
            "0σ 귀무 — n=15 최대 2.18 · 문턱 6/8/10/12 통과 모두 0.0 %",
            r0["max"] == 2.18
            and r0["pass"] == {"6": 0.0, "8": 0.0, "10": 0.0, "12": 0.0}
            and _cal(res, 0.0, 40)["max"] == 0.99,
            f"n15 max {r0['max']} q50 {r0['q50']} · "
            f"n40 max {r0_40['max']}",
        ),
        (
            "1.0σ·1.5σ — n=40 q50 1.72 · 3.47 · 1.5σ 최대 5.45 로 문턱 8 아래",
            _cal(res, 1.0, 40)["q50"] == 1.72
            and r15["q50"] == 3.47
            and r15["max"] == 5.45
            and r15["pass"]["8"] == 0.0
            and _cal(res, 1.5, 15)["max"] == 8.32,
            f"1.0 q50 {r10['q50']} · 1.5 q50 {r15['q50']} "
            f"max {r15['max']}",
        ),
        (
            "2.0σ — n=40 q50 6.05 · q95 8.92 · 최대 10.31 · 문턱 8 통과 13.0 % · 10 "
             "0.5 "
             "% · 12 0.0 %",
            r20["q50"] == 6.05
            and r20["q95"] == 8.92
            and r20["max"] == 10.31
            and r20["pass"] == {"6": 52.5, "8": 13.0, "10": 0.5, "12": 0.0},
            f"q50 {r20['q50']} q95 {r20['q95']} max {r20['max']} pass {r20['pass']}",
        ),
        (
            "2.5σ — n=40 q50 9.21 · 문턱 8 73.0 % · 10 37.5 % · 12 8.5 %",
            r25["q50"] == 9.21
            and r25["pass"] == {"6": 98.5, "8": 73.0, "10": 37.5, "12": 8.5},
            f"q50 {r25['q50']} pass {r25['pass']}",
        ),
        (
            "3.0σ — n=40 q50 13.39 · 최소 10.2 · 문턱 8 100.0 % · 10 97.0 % · 12 72.0 "
             "%",
            r30["q50"] == 13.39
            and r30["q05"] == 10.2
            and r30["pass"] == {"6": 100.0, "8": 100.0, "10": 97.0, "12": 72.0},
            f"q50 {r30['q50']} q05 {r30['q05']} pass {r30['pass']}",
        ),
        (
            "세기 순 단조 — n=40 q50 이 0 → 3.0σ 까지 오른다 · 통과율 8 ≥ 10 ≥ 12 · "
            "3.0σ n=190 문턱 8 100.0 %",
            mono and order_ok and _cal(res, 3.0, 190)["pass"]["8"] == 100.0
            and _cal(res, 2.0, 190)["pass"]["8"] == 2.0,
            f"q50 {q50s}",
        ),
        (
            "관측 n 5단 — 15/40/65/115/190틱 체크 격자 · 3.0σ n=15 q50 13.55",
            c["ns"] == [15, 40, 65, 115, 190]
            and _cal(res, 3.0, 15)["q50"] == 13.55,
            f"ns {c['ns']} · n15 q50 {_cal(res, 3.0, 15)['q50']}",
        ),
    ]
    return _pack(checks)


# ═══════════════════════════════════════════════════════════════════════════
# C. 세기 스윕 — gap 700 × 1.0/1.5/2.0/3.0σ × 10정책
# ═══════════════════════════════════════════════════════════════════════════
def strength_gate(res: dict[str, Any]) -> dict[str, Any]:
    pols = res["strength"]["policies"]
    s3b = _st(res, 3.0, BASE)
    s3p = _st(res, 3.0, P35)
    s3 = _st(res, 3.0, FS10)
    s3f = _st(res, 3.0, FS)
    s2p = _st(res, 2.0, P35)
    s2 = _st(res, 2.0, FS10)
    s1 = _st(res, 1.0, FS10)
    s1f = _st(res, 1.0, FS)
    s1_12 = _st(res, 1.0, FS12)
    s1_6 = _st(res, 1.0, FS6)
    s1a = _st(res, 1.0, FSA)
    dets = {p: _st(res, 1.0, p)["detect2_200_pct"] for p in pols}
    checks = [
        (
            "3.0σ — S100RK 7.4210/22.4611 · P 1.7957/0.15 · FS10 1.6496/0.1778 (fs 0.1 "
             "· promo 0.97)",
            s3b["alarm_pct"] == 7.421
            and s3b["late2_alarm_pct"] == 22.4611
            and s3p["alarm_pct"] == 1.7957
            and s3p["late2_alarm_pct"] == 0.15
            and s3["alarm_pct"] == 1.6496
            and s3["late2_alarm_pct"] == 0.1778
            and s3["fs_promo_per_episode"] == 0.1
            and s3["promo_per_episode"] == 0.97
            and s3["detect2_200_pct"] == 100.0,
            "FS10 " + _pair(s3) + " "
            f"promo {s3['promo_per_episode']}",
        ),
        (
            "3.0σ FS(8) 1.4728/0.1833 fs 0.28 · FS12 = P 그대로(1.7957/0.15 fs 0) · "
            "FS50 1.6116 · FS100 1.6667 · FSA 0.7543",
            s3f["alarm_pct"] == 1.4728
            and s3f["late2_alarm_pct"] == 0.1833
            and s3f["fs_promo_per_episode"] == 0.28
            and _st(res, 3.0, FS12)["alarm_pct"] == 1.7957
            and _st(res, 3.0, FS12)["fs_promo_per_episode"] == 0.0
            and _st(res, 3.0, FS50)["alarm_pct"] == 1.6116
            and _st(res, 3.0, FS100)["alarm_pct"] == 1.6667
            and _st(res, 3.0, FSA)["alarm_pct"] == 0.7543,
            f"FS {s3f['alarm_pct']} · FS12 {_st(res, 3.0, FS12)['alarm_pct']} · "
            f"FSA {_st(res, 3.0, FSA)['alarm_pct']}",
        ),
        (
            "2.0σ — S100RK 2.9435/4.6833 · P 2.85/4.2278 · FS10 2.7149/4.3778 (fs 0.07 "
             "· promo 0.13)",
            _st(res, 2.0, BASE)["alarm_pct"] == 2.9435
            and s2p["alarm_pct"] == 2.85
            and s2["alarm_pct"] == 2.7149
            and s2["late2_alarm_pct"] == 4.3778
            and s2["fs_promo_per_episode"] == 0.07
            and s2["promo_per_episode"] == 0.13,
            "FS10 " + _pair(s2),
        ),
        (
            "1.0σ 검출 — 문턱이 작은 계단 승격을 막는다: FS6 73.33 → FS 90.0 → FS10 "
             "96.67 "
             "→ "
            "FS12 100.0 · FSA 45.0",
            dets[FS6] == 73.33
            and dets[FS] == 90.0
            and dets[FS10] == 96.67
            and dets[FS12] == 100.0
            and dets[FSA] == 45.0
            and dets[BASE] == 100.0
            and dets[P35] == 100.0,
            f"FS6 {dets[FS6]} · FS {dets[FS]} · FS10 {dets[FS10]} · "
            f"FS12 {dets[FS12]} · FSA {dets[FSA]}",
        ),
        (
            "1.0σ — FS10 2.7196/9.4611 fs 0.07 (S100RK 3.0725/11.0 · P 3.0736/11.0222) "
             "· "
            "FS12 = P",
            s1["alarm_pct"] == 2.7196
            and s1["late2_alarm_pct"] == 9.4611
            and s1f["alarm_pct"] == 2.3047
            and s1f["late2_alarm_pct"] == 7.9389
            and s1_6["alarm_pct"] == 1.1228
            and s1_12["alarm_pct"] == 3.0736
            and s1a["alarm_pct"] == 0.2373,
            f"FS10 {s1['alarm_pct']}/{s1['late2_alarm_pct']} · FS {s1f['alarm_pct']} · "
            f"FS12 {s1_12['alarm_pct']}",
        ),
        (
            "1.5σ — FS10 1.9174/1.7778 fs 0.07 (S100RK 2.033/1.5389 · P 2.0725/1.7167) "
             "· "
            "FSA 0.2717 det2 78.33",
            _st(res, 1.5, FS10)["alarm_pct"] == 1.9174
            and _st(res, 1.5, FS10)["late2_alarm_pct"] == 1.7778
            and _st(res, 1.5, BASE)["alarm_pct"] == 2.033
            and _st(res, 1.5, P35)["alarm_pct"] == 2.0725
            and _st(res, 1.5, FSA)["alarm_pct"] == 0.2717
            and _st(res, 1.5, FSA)["detect2_200_pct"] == 78.33,
            f"FS10 {_st(res, 1.5, FS10)['alarm_pct']} · FSA det2 "
            f"{_st(res, 1.5, FSA)['detect2_200_pct']}",
        ),
        (
            "검출 불변 — 3.0σ 는 10정책 모두 det2 100.0 · FS 계열(FSA 제외)은 모든 "
             "세기에서 "
            "det2 ≥ 90.0 · fs 승격 지연 중앙 50틱",
            all(_st(res, 3.0, p)["detect2_200_pct"] == 100.0 for p in pols)
            and all(
                _st(res, a, p)["detect2_200_pct"] >= 90.0
                for a in res["strength"]["amps"]
                for p in (FS, FS10, FS12, FS50, FS100, SONLY)
            )
            and dets[FS6] == 73.33
            and s3["fs_promo_delay_median"] == 50.0
            and s3["fs_promo_q_median"] == 11.49
            and s3["fs_promo_q_min"] == 10.04,
            f"3σ det2 all 100 · FS10 delay {s3['fs_promo_delay_median']} q "
            f"{s3['fs_promo_q_median']}/{s3['fs_promo_q_min']}",
        ),
        (
            "FS6·FSA 검출 붕괴 — FS6 1.0σ det2 73.33 · FSA 2.0σ det2 95.0 · FSA 1.0σ "
             "det2 "
             "45.0 · "
            "문턱 없는 승격은 검출을 먹는다",
            dets[FS6] == 73.33
            and _st(res, 2.0, FSA)["detect2_200_pct"] == 95.0
            and dets[FSA] == 45.0
            and _st(res, 2.0, FS6)["fs_promo_per_episode"] == 0.87,
            f"FS6 1.0σ det2 {dets[FS6]} · FSA 1.0σ det2 {dets[FSA]} · FS6 2.0σ fs "
            f"{_st(res, 2.0, FS6)['fs_promo_per_episode']}",
        ),
    ]
    return _pack(checks)


# ═══════════════════════════════════════════════════════════════════════════
# D. 큰 계단 경계 — gap 300~1,500 · 3.0σ × 7정책
# ═══════════════════════════════════════════════════════════════════════════
def boundary_gate(res: dict[str, Any]) -> dict[str, Any]:
    gaps = res["boundary"]["gaps"]
    b13p, b13 = _bnd(res, 1300, P35), _bnd(res, 1300, FS10)
    b14p, b14 = _bnd(res, 1400, P35), _bnd(res, 1400, FS10)
    b15p, b15 = _bnd(res, 1500, P35), _bnd(res, 1500, FS10)
    mid = [g for g in gaps if 300 <= g <= 1200]
    diffs = [
        _bnd(res, g, FS10)["alarm_pct"] - _bnd(res, g, P35)["alarm_pct"]
        for g in mid
    ]
    s7 = _bnd(res, 700, SONLY)
    fs7 = _bnd(res, 700, FS)["alarm_pct"]
    fs6 = _bnd(res, 600, FS)["alarm_pct"]
    mean_p = sum(_bnd(res, g, P35)["alarm_pct"] for g in mid) / len(mid)
    mean_10 = sum(_bnd(res, g, FS10)["alarm_pct"] for g in mid) / len(mid)
    face = [g for g in (1300, 1400, 1500)]
    better = all(
        _bnd(res, g, FS10)["late2_alarm_pct"] < _bnd(res, g, P35)["late2_alarm_pct"]
        and _bnd(res, g, FS10)["alarm_pct"] < _bnd(res, g, P35)["alarm_pct"]
        for g in face
    )
    checks = [
        (
            "gap 1,300 — P 승격 0 (8.1308/25.7667) → FS10 1.7388/0.1833 · fs 1.0 · "
             "det2 "
             "100.0",
            b13p["promo_per_episode"] == 0.0
            and b13p["alarm_pct"] == 8.1308
            and b13p["late2_alarm_pct"] == 25.7667
            and b13["alarm_pct"] == 1.7388
            and b13["late2_alarm_pct"] == 0.1833
            and b13["fs_promo_per_episode"] == 1.0
            and b13["detect2_200_pct"] == 100.0,
            f"P {b13p['alarm_pct']}/{b13p['late2_alarm_pct']} → FS10 "
            f"{b13['alarm_pct']}/{b13['late2_alarm_pct']}",
        ),
        (
            "gap 1,400 — P 8.0504/25.7889 → FS10 1.8801/0.4167 · fs 0.98",
            b14p["alarm_pct"] == 8.0504
            and b14p["late2_alarm_pct"] == 25.7889
            and b14["alarm_pct"] == 1.8801
            and b14["late2_alarm_pct"] == 0.4167
            and b14["fs_promo_per_episode"] == 0.98,
            "FS10 " + _pair(b14),
        ),
        (
            "gap 1,500 — P 7.8536/25.0444 → FS10 1.8714/0.65 · fs 1.0",
            b15p["alarm_pct"] == 7.8536
            and b15p["late2_alarm_pct"] == 25.0444
            and b15["alarm_pct"] == 1.8714
            and b15["late2_alarm_pct"] == 0.65
            and b15["fs_promo_per_episode"] == 1.0,
            "FS10 " + _pair(b15),
        ),
        (
            "gap 1,300~1,500 3/3 — FS10 이 P 보다 알람·late2 모두 낮다 · FS(8) gap "
             "1,300 "
             "1.5406 · "
            "FS12 2.1964 · FSA 0.5967",
            better
            and _bnd(res, 1300, FS)["alarm_pct"] == 1.5406
            and _bnd(res, 1300, FS12)["alarm_pct"] == 2.1964
            and _bnd(res, 1300, FSA)["alarm_pct"] == 0.5967,
            f"better {better} · FS13 {_bnd(res, 1300, FS)['alarm_pct']} · "
            f"FS12 {_bnd(res, 1300, FS12)['alarm_pct']}",
        ),
        (
            "gap 300~1,200 — FS10 이 P 와 같거나 조금 낫다: 차 최대 +0.0547 %p(gap "
             "300) "
             "· 최소 "
            "−0.1584 %p(gap 1,100) · 평균 FS10 < P",
            max(diffs) <= 0.06
            and min(diffs) < -0.15
            and mean_10 < mean_p
            and _bnd(res, 300, FS10)["alarm_pct"] == 2.0
            and _bnd(res, 700, FS10)["alarm_pct"] == 1.6496
            and _bnd(res, 1200, FS10)["alarm_pct"] == 2.4851,
            f"diff max {max(diffs):.4f} min {min(diffs):.4f} · mean P {mean_p:.4f} → "
            f"FS10 {mean_10:.4f}",
        ),
        (
            "FS(8) gap 300~1,200 — P 보다 낮거나 비슷: gap 700 1.4728 · gap 600 1.6681 "
             "· "
            "gap 1,200 2.2149",
            _bnd(res, 700, FS)["alarm_pct"] == 1.4728
            and _bnd(res, 600, FS)["alarm_pct"] == 1.6681
            and _bnd(res, 1200, FS)["alarm_pct"] == 2.2149,
            f"FS 700 {fs7} · 600 {fs6}",
        ),
        (
            "두 문의 분업 — S(동결 시작 문만)는 gap 1,300 은 1.5406 으로 잡지만 gap "
             "700 "
             "은 "
            "6.5264/20.1611 로 P(1.7957/0.15) 없이는 못 잡는다",
            _bnd(res, 1300, SONLY)["alarm_pct"] == 1.5406
            and _bnd(res, 700, SONLY)["alarm_pct"] == 6.5264
            and _bnd(res, 700, SONLY)["late2_alarm_pct"] == 20.1611
            and _bnd(res, 700, P35)["alarm_pct"] == 1.7957,
            f"S 1300 {_bnd(res, 1300, SONLY)['alarm_pct']} · S 700 "
            f"{s7['alarm_pct']}/{s7['late2_alarm_pct']}",
        ),
    ]
    return _pack(checks)


# ═══════════════════════════════════════════════════════════════════════════
# E. 단일 계단 — 새 시나리오 2.0/2.5/3.0σ × 7정책
# ═══════════════════════════════════════════════════════════════════════════
def single_gate(res: dict[str, Any]) -> dict[str, Any]:
    s3b, s3p, s3, s3f = (
        _sg(res, 3.0, BASE),
        _sg(res, 3.0, P35),
        _sg(res, 3.0, FS10),
        _sg(res, 3.0, FS),
    )
    s25b, s25 = _sg(res, 2.5, BASE), _sg(res, 2.5, FS10)
    dl = [_sg(res, a, BASE)["median_delay"] for a in res["single"]["amps"]]
    s2b, s2, s2f = _sg(res, 2.0, BASE), _sg(res, 2.0, FS10), _sg(res, 2.0, FS)
    checks = [
        (
            "3.0σ — S100RK = P 6.3670/23.5333 → FS10 0.7775/0.90 · fs 0.98 · q 중앙 "
             "12.75 "
             "· "
            "최소 10.0 · 지연 50틱 · det 100.0",
            s3b["alarm_pct"] == 6.367
            and s3p["alarm_pct"] == 6.367
            and s3["alarm_pct"] == 0.7775
            and s3["late_alarm_pct"] == 0.9
            and s3["fs_promo_per_episode"] == 0.98
            and s3["fs_promo_q_median"] == 12.75
            and s3["fs_promo_q_min"] == 10.0
            and s3["fs_promo_delay_median"] == 50.0
            and s3["detect_200_pct"] == 100.0,
            "FS10 " + _pair(s3, "late_alarm_pct") + " "
            f"q {s3['fs_promo_q_median']}/{s3['fs_promo_q_min']}",
        ),
        (
            "3.0σ 다른 정책 — FS 0.7225/0.7111 (fs 1.0) · FS12 1.7591/4.5278 (fs 0.75) "
             "· "
            "FSA 0.5004/0.1611 · S = FS 0.7225",
            s3f["alarm_pct"] == 0.7225
            and s3f["late_alarm_pct"] == 0.7111
            and s3f["fs_promo_per_episode"] == 1.0
            and _sg(res, 3.0, FS12)["alarm_pct"] == 1.7591
            and _sg(res, 3.0, FS12)["fs_promo_per_episode"] == 0.75
            and _sg(res, 3.0, FSA)["alarm_pct"] == 0.5004
            and _sg(res, 3.0, SONLY)["alarm_pct"] == 0.7225,
            f"FS {s3f['alarm_pct']} · FS12 {_sg(res, 3.0, FS12)['alarm_pct']} · "
            f"FSA {_sg(res, 3.0, FSA)['alarm_pct']}",
        ),
        (
            "2.5σ — S100RK 3.0656/11.6667 → FS10 1.6178/5.5944 (fs 0.4) · FS "
             "0.5696/1.2222 "
            "(fs 0.85) · FS12 2.6275",
            s25b["alarm_pct"] == 3.0656
            and s25b["late_alarm_pct"] == 11.6667
            and s25["alarm_pct"] == 1.6178
            and s25["late_alarm_pct"] == 5.5944
            and s25["fs_promo_per_episode"] == 0.4
            and _sg(res, 2.5, FS)["alarm_pct"] == 0.5696
            and _sg(res, 2.5, FS12)["alarm_pct"] == 2.6275,
            "FS10 " + _pair(s25, "late_alarm_pct"),
        ),
        (
            "2.0σ — FS10 은 S100RK 그대로(1.3696/4.8611 · fs 0.0) · FS 1.1333/3.9611 "
             "(fs "
             "0.13) · "
            "FSA 0.2217 det 90.0",
            s2b["alarm_pct"] == 1.3696
            and s2["alarm_pct"] == 1.3696
            and s2["late_alarm_pct"] == 4.8611
            and s2["fs_promo_per_episode"] == 0.0
            and s2f["alarm_pct"] == 1.1333
            and s2f["late_alarm_pct"] == 3.9611
            and s2f["fs_promo_per_episode"] == 0.13
            and _sg(res, 2.0, FSA)["alarm_pct"] == 0.2217
            and _sg(res, 2.0, FSA)["detect_200_pct"] == 90.0,
            f"FS10 {s2['alarm_pct']} fs {s2['fs_promo_per_episode']} · "
            f"FS {s2f['alarm_pct']} · "
            f"FSA det {_sg(res, 2.0, FSA)['detect_200_pct']}",
        ),
        (
            "검출·지연 불변 — FS10·FS·FS12·FSA 제외 전 행 det 100.0 · 지연 중앙 S100RK "
             "와 같다 "
            "(13.0/5.0/3.0) · FSA 2.0σ 만 90.0",
            all(
                r["detect_200_pct"] == 100.0
                for r in res["single"]["rows"]
                if not (r["policy"] == FSA and r["amp2"] == 2.0)
            )
            and all(
                _sg(res, a, p)["median_delay"] == _sg(res, a, BASE)["median_delay"]
                for a in res["single"]["amps"]
                for p in CORE
            )
            and _sg(res, 3.0, BASE)["median_delay"] == 3.0
            and _sg(res, 2.5, BASE)["median_delay"] == 5.0
            and _sg(res, 2.0, BASE)["median_delay"] == 13.0,
            f"delays {dl}",
        ),
        (
            "동결 줄어듦 — 3.0σ 동결 26.18 → FS10 6.02 % · 평균 동결 길이 1,128.9 → "
             "335.6틱 "
             "· "
            "2.0σ FS10 은 26.19 그대로",
            s3b["freeze_pct"] == 26.18
            and s3["freeze_pct"] == 6.02
            and s3b["mean_freeze_len"] == 1128.9
            and s3["mean_freeze_len"] == 335.6
            and s2["freeze_pct"] == 26.19,
            f"freeze {s3b['freeze_pct']} → {s3['freeze_pct']} · len "
            f"{s3b['mean_freeze_len']} → {s3['mean_freeze_len']}",
        ),
    ]
    return _pack(checks)


# ═══════════════════════════════════════════════════════════════════════════
# F. 되돌림 — 800틱 뒤 큰 계단이 원래대로 (2.0/3.0σ)
# ═══════════════════════════════════════════════════════════════════════════
def revert_gate(res: dict[str, Any]) -> dict[str, Any]:
    b3, p3, f3 = _rv(res, 3.0, BASE), _rv(res, 3.0, P35), _rv(res, 3.0, FS10)
    b2, p2, f2 = _rv(res, 2.0, BASE), _rv(res, 2.0, P35), _rv(res, 2.0, FS10)
    checks = [
        (
            "되돌림 3.0σ — P 되돌림 뒤 15.7575 (재무장 20.0) → FS10 1.0759 (재무장 "
             "76.7)",
            p3["post_clear_alarm_pct"] == 15.7575
            and p3["rearm_pct"] == 20.0
            and f3["post_clear_alarm_pct"] == 1.0759
            and f3["rearm_pct"] == 76.7,
            f"P {p3['post_clear_alarm_pct']} (rearm {p3['rearm_pct']}) → FS10 "
            f"{f3['post_clear_alarm_pct']} (rearm {f3['rearm_pct']})",
        ),
        (
            "되돌림 3.0σ 총 알람 — S100RK 6.9844 · P 6.5105 · FS10 2.3373 · FS 1.9895 "
             "· "
            "FS12 2.9710 · FSA 0.9721",
            b3["alarm_pct"] == 6.9844
            and p3["alarm_pct"] == 6.5105
            and f3["alarm_pct"] == 2.3373
            and _rv(res, 3.0, FS)["alarm_pct"] == 1.9895
            and _rv(res, 3.0, FS12)["alarm_pct"] == 2.971
            and _rv(res, 3.0, FSA)["alarm_pct"] == 0.9721,
            f"FS10 {f3['alarm_pct']} · FS {_rv(res, 3.0, FS)['alarm_pct']} · "
            f"FS12 {_rv(res, 3.0, FS12)['alarm_pct']}",
        ),
        (
            "되돌림 3.0σ — FS10 fs 0.67 · promo 1.3 · late2 0.2 · det 100.0 · FS12 "
             "되돌림 "
             "뒤 "
            "3.2854 재무장 61.7",
            f3["fs_promo_per_episode"] == 0.67
            and f3["promo_per_episode"] == 1.3
            and f3["late2_alarm_pct"] == 0.2
            and f3["detect_200_pct"] == 100.0
            and _rv(res, 3.0, FS12)["post_clear_alarm_pct"] == 3.2854
            and _rv(res, 3.0, FS12)["rearm_pct"] == 61.7,
            f"FS10 fs {f3['fs_promo_per_episode']} · FS12 뒤 "
            f"{_rv(res, 3.0, FS12)['post_clear_alarm_pct']}",
        ),
        (
            "되돌림 2.0σ — S100RK 2.5337/0.2912 · P 2.7232/1.2467 · FS10 2.6877/1.2486 "
             "(fs 0.02) · "
            "FS 2.3877/0.8831",
            b2["alarm_pct"] == 2.5337
            and b2["post_clear_alarm_pct"] == 0.2912
            and p2["alarm_pct"] == 2.7232
            and p2["post_clear_alarm_pct"] == 1.2467
            and f2["alarm_pct"] == 2.6877
            and f2["post_clear_alarm_pct"] == 1.2486
            and _rv(res, 2.0, FS)["alarm_pct"] == 2.3877,
            "FS10 " + _pair(f2, "post_clear_alarm_pct"),
        ),
        (
            "두 문의 분업 — S(동결 시작 문만)는 되돌림에 6.4663/6.2766 으로 P(15.7575) "
             "와 "
            "같이 못 잡는다 · 검출 100.0 (FSA 95.0)",
            _rv(res, 3.0, SONLY)["alarm_pct"] == 6.4663
            and _rv(res, 3.0, SONLY)["post_clear_alarm_pct"] == 6.2766
            and f3["detect_200_pct"] == 100.0
            and _rv(res, 3.0, FSA)["detect_200_pct"] == 95.0,
            f"S {_rv(res, 3.0, SONLY)['alarm_pct']}/"
            f"{_rv(res, 3.0, SONLY)['post_clear_alarm_pct']} · FSA det "
            f"{_rv(res, 3.0, FSA)['detect_200_pct']}",
        ),
    ]
    return _pack(checks)


# ═══════════════════════════════════════════════════════════════════════════
# G. 폐루프 — 7정책 × 8시나리오
# ═══════════════════════════════════════════════════════════════════════════
def loop_gate(res: dict[str, Any]) -> dict[str, Any]:
    quiet = ("null", "drift_002", "drift_004", "var_drift")
    pols_nf = [p for p in CORE if p != FSA]
    q10 = [_lp(res, sc, FS10)["alarm_pct"] for sc in quiet]
    l10 = _lp(res, "step", FS10)["alarm_pct"]
    lf = _lp(res, "step", FS)["alarm_pct"]
    st10 = _lp(res, "step_two", FS10)
    same_quiet = all(
        len({_lp(res, sc, p)["alarm_pct"] for p in pols_nf}) == 1
        for sc in quiet
    )
    checks = [
        (
            "조용한 4시나리오 — FS 계열 6정책 모두 S100RK 와 같은 값: null 0.1355 · "
             "drift_002 "
            "0.2395 · drift_004 0.9442 · var_drift 0.2797 (승격 0)",
            same_quiet
            and _lp(res, "null", FS10)["alarm_pct"] == 0.1355
            and _lp(res, "drift_002", FS10)["alarm_pct"] == 0.2395
            and _lp(res, "drift_004", FS10)["alarm_pct"] == 0.9442
            and _lp(res, "var_drift", FS10)["alarm_pct"] == 0.2797
            and _lp(res, "drift_002", FS10)["fs_promo_per_episode"] == 0.0,
            f"same {same_quiet} · FS10 {q10}",
        ),
        (
            "step (2.0σ) — S100RK = P 1.3264 → FS10 1.2841 (fs 0.02) · FS 1.1522 (fs "
             "0.1) "
             "· "
            "FS12 = P · 검출 100.0",
            _lp(res, "step", BASE)["alarm_pct"] == 1.3264
            and _lp(res, "step", FS10)["alarm_pct"] == 1.2841
            and _lp(res, "step", FS10)["fs_promo_per_episode"] == 0.02
            and _lp(res, "step", FS)["alarm_pct"] == 1.1522
            and _lp(res, "step", FS12)["alarm_pct"] == 1.3264
            and _lp(res, "step", FS10)["detect_200_pct"] == 100.0,
            f"FS10 {l10} · FS {lf}",
        ),
        (
            "step_clear — FS10 은 P 와 같다(1.0884 · 되돌림 뒤 0.2646) · FS 0.9917 "
             "이지만 "
             "되돌림 "
            "뒤 0.4712 로 오히려 오른다 · 검출 98.33",
            _lp(res, "step_clear", P35)["alarm_pct"] == 1.0884
            and _lp(res, "step_clear", FS10)["alarm_pct"] == 1.0884
            and _lp(res, "step_clear", FS10)["post_clear_alarm_pct"] == 0.2646
            and _lp(res, "step_clear", FS)["alarm_pct"] == 0.9917
            and _lp(res, "step_clear", FS)["post_clear_alarm_pct"] == 0.4712
            and _lp(res, "step_clear", FS10)["detect_200_pct"] == 98.33,
            f"FS10 {_lp(res, 'step_clear', FS10)['alarm_pct']} · FS "
            f"{_lp(res, 'step_clear', FS)['alarm_pct']}",
        ),
        (
            "drift_step — S100RK = P 1.3391 검출 96.67 · FS10 1.3826 검출 96.67 · FS "
             "1.4225 "
            "검출 95.0 (내려간다)",
            _lp(res, "drift_step", BASE)["alarm_pct"] == 1.3391
            and _lp(res, "drift_step", FS10)["alarm_pct"] == 1.3826
            and _lp(res, "drift_step", FS10)["detect_200_pct"] == 96.67
            and _lp(res, "drift_step", FS)["alarm_pct"] == 1.4225
            and _lp(res, "drift_step", FS)["detect_200_pct"] == 95.0,
            f"FS10 {_lp(res, 'drift_step', FS10)['alarm_pct']} det "
            f"{_lp(res, 'drift_step', FS10)['detect_200_pct']} · FS det "
            f"{_lp(res, 'drift_step', FS)['detect_200_pct']}",
        ),
        (
            "step_two — S100RK = P 2.5489/late2 4.3 → FS10 2.4391/4.2833 · FS "
             "2.1833/3.6333 "
             "· "
            "검출 100.0 · FSA 0.2996 검출 95.0",
            _lp(res, "step_two", BASE)["alarm_pct"] == 2.5489
            and _lp(res, "step_two", BASE)["late2_alarm_pct"] == 4.3
            and _lp(res, "step_two", FS10)["alarm_pct"] == 2.4391
            and _lp(res, "step_two", FS10)["late2_alarm_pct"] == 4.2833
            and _lp(res, "step_two", FS)["alarm_pct"] == 2.1833
            and _lp(res, "step_two", FS)["late2_alarm_pct"] == 3.6333
            and _lp(res, "step_two", FS10)["detect_200_pct"] == 100.0
            and _lp(res, "step_two", FSA)["detect_200_pct"] == 95.0,
            f"FS10 {st10['alarm_pct']}/{st10['late2_alarm_pct']}",
        ),
    ]
    return _pack(checks)


# ═══════════════════════════════════════════════════════════════════════════
# H. 동결 중 분산 드리프트 — 3시나리오 × 7정책
# ═══════════════════════════════════════════════════════════════════════════
def varfreeze_gate(res: dict[str, Any]) -> dict[str, Any]:
    v10 = [
        _vf(res, sc, FS10)["alarm_pct"]
        for sc in ("var_step", "var_step_g700", "var_step_3")
    ]
    checks = [
        (
            "var_step — P 1.4862 · FS10 1.4000 (fs 0.03) · FS 1.2058 (fs 0.17) · FS12 "
             "1.4862",
            _vf(res, "var_step", P35)["alarm_pct"] == 1.4862
            and _vf(res, "var_step", FS10)["alarm_pct"] == 1.4
            and _vf(res, "var_step", FS10)["fs_promo_per_episode"] == 0.03
            and _vf(res, "var_step", FS)["alarm_pct"] == 1.2058
            and _vf(res, "var_step", FS12)["alarm_pct"] == 1.4862,
            f"FS10 {_vf(res, 'var_step', FS10)['alarm_pct']} · FS "
            f"{_vf(res, 'var_step', FS)['alarm_pct']}",
        ),
        (
            "var_step_3 (3.0σ) — S100RK = P 5.2366 → FS10 0.8536 (fs 0.97) · FS 0.7826 "
             "(fs 1.0) · "
            "FS12 1.1207 (fs 0.88)",
            _vf(res, "var_step_3", BASE)["alarm_pct"] == 5.2366
            and _vf(res, "var_step_3", P35)["alarm_pct"] == 5.2366
            and _vf(res, "var_step_3", FS10)["alarm_pct"] == 0.8536
            and _vf(res, "var_step_3", FS10)["fs_promo_per_episode"] == 0.97
            and _vf(res, "var_step_3", FS)["alarm_pct"] == 0.7826
            and _vf(res, "var_step_3", FS12)["alarm_pct"] == 1.1207,
            f"FS10 {_vf(res, 'var_step_3', FS10)['alarm_pct']} · FS "
            f"{_vf(res, 'var_step_3', FS)['alarm_pct']}",
        ),
        (
            "var_step_g700 (2.0σ) — S100RK 1.9225 · P 1.9848 · FS10 1.9478 (fs 0.02) · "
            "FS 1.8279 (fs 0.12) · 검출 100.0 (FSA 96.67)",
            _vf(res, "var_step_g700", BASE)["alarm_pct"] == 1.9225
            and _vf(res, "var_step_g700", P35)["alarm_pct"] == 1.9848
            and _vf(res, "var_step_g700", FS10)["alarm_pct"] == 1.9478
            and _vf(res, "var_step_g700", FS)["alarm_pct"] == 1.8279
            and _vf(res, "var_step_g700", FS10)["detect2_200_pct"] == 100.0
            and _vf(res, "var_step_g700", FSA)["detect2_200_pct"] == 96.67,
            f"FS10 {_vf(res, 'var_step_g700', FS10)['alarm_pct']} · FSA det2 "
            f"{_vf(res, 'var_step_g700', FSA)['detect2_200_pct']}",
        ),
        (
            "분산 드리프트 전수 — 3시나리오 × 7정책 21행 · g700(계단 2차) det2 FSA "
             "제외 "
             "100.0 · "
            "FS10 은 모든 행에서 max(S100RK, P) 이하",
            len(res["varfreeze"]["rows"]) == 21
            and all(
                _vf(res, "var_step_g700", p)["detect2_200_pct"] == 100.0
                for p in (BASE, P35, FS, FS10, FS12, SONLY)
            )
            and all(
                _vf(res, sc, FS10)["alarm_pct"]
                <= max(
                    _vf(res, sc, BASE)["alarm_pct"],
                    _vf(res, sc, P35)["alarm_pct"],
                )
                for sc in ("var_step", "var_step_g700", "var_step_3")
            ),
            f"rows {len(res['varfreeze']['rows'])} · FS10 "
            f"{v10}",
        ),
    ]
    return _pack(checks)


SECTIONS = (
    ("setup", "설정·상수·정책·결정론", setup_gate),
    ("calib", "교정 — 동결 시작 Q 분포 · 문턱 통과율", calib_gate),
    ("strength", "세기 스윕 — gap 700틱 · 1.0~3.0σ × 10정책", strength_gate),
    ("bnd", "큰 계단 경계 — gap 300~1,500틱 · 3.0σ × 7정책", boundary_gate),
    ("single", "단일 계단 — 2.0/2.5/3.0σ × 7정책(새 시나리오)", single_gate),
    ("revert", "되돌림 — 800틱 뒤 큰 계단이 원래대로 (2.0/3.0σ)", revert_gate),
    ("loop", "폐루프 — 7정책 × 8시나리오", loop_gate),
    ("varf", "동결 중 분산 드리프트 — 3시나리오 × 7정책", varfreeze_gate),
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
        "--json", required=True, help="freeze_start_promote.py --json 결과 경로"
    )
    ap.add_argument("--out", default=None)
    ap.add_argument("--txt", default=None)
    args = ap.parse_args()

    res = json.loads(Path(args.json).read_text(encoding="utf-8"))
    ev = evaluate(res)

    lines: list[str] = []
    lines.append("36편 게이트 — 동결 시작 계단 승격")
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
