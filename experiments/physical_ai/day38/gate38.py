"""38편 게이트 — 동결 시작 문의 연속 확인(문턱을 넘은 체크가 K회 연속이어야 승격).

· setup    — 환경 · 상수(CONF 40→10·90→8 · CONF65 40→10·65→8 · Q8 40→8 · K=2/3) ·
             추천 FSC3(Q8 고정 + 연속 2회) · FLAGS38 52키 · 표본 수 · 결정론
· calib    — 문턱표와 연속 확인 통과율: 2.0σ pass8 13.0(40) → 2.0(190) · 2.0σ 승격
             FS 15.0 → FSC3 8.0 % · 2.5σ 87.0 → 83.0 % · FSR 82.5 % · 2.5σ conf 81.5
· strength — gap 700 세기: 3.0σ FS10 1.6496 → FSR 1.6312 → FSC3 1.6116 · 1.0σ det2
             96.67 → 95.0 → 93.33
· bnd      — 큰 계단 3.0σ: 1,200 2.4851 → 2.3707 · 1,400/1,500 0.4167/0.65 → 0.1611/
             0.0944 · 300~1,100 평균 1.8617 → 1.8079 · 13 gap 중 12 승 1 패(gap 1,300)
· single   — 단일 계단: 2.5σ FS10 1.6178/5.5944 → FSR 0.808/1.8944 → FSC3 0.7236/1.6889
             (n 65 · 지연 75) · 2.0σ 승격 0.13(FS) → 0.07 · 3.0σ 0.7018/0.1444
· revert   — 되돌림 3.0σ FSR 2.1239/0.8575 → FSC3 2.1899/0.8322 · 2.0σ 2.6062 → 2.5051
· loop     — 조용한 4 그대로 · step 1.2841 → 1.1851 · step_clear 1.0884 → 1.0833 ·
             step_two 2.4391 → 2.2957 · drift_step 1.3826 → 1.4062(det 95.0)
· varf     — var_step 1.4 → 1.2996 · var_step_3 0.8536 → 0.9438(오른 행) · var_step_g700
             1.9478 → 1.8634 · 33행 종합 FSC3 vs FSR 승 20·무 4·패 9 · 평균 1.6520 →
             1.5815 → 1.5724

  python3 experiments/physical_ai/day38/gate38.py --json <run.json>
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
    from experiments.physical_ai.day38 import fs_confirm as S38
except ImportError:  # 스크립트로 직접 실행할 때
    if str(_ROOT) not in sys.path:
        sys.path.insert(0, str(_ROOT))
    from experiments.physical_ai.day38 import fs_confirm as S38  # type: ignore

BASE = "S100RK_F1200"
P35 = "S100RK_P_F1200"
FS10 = "S100RK_FS10_F1200"
FS8 = "S100RK_FS_F1200"
FSR = "S100RK_FSR_F1200"
FSC3 = "S100RK_FSC3_F1200"
FSC = "S100RK_FSC_F1200"
FSC1 = "S100RK_FSC1_F1200"
FSC65 = "S100RK_FSC65_F1200"
FSCK3 = "S100RK_FSCK3_F1200"
FSR2 = "S100RK_FSR2_F1200"
FS12 = "S100RK_FS12_F1200"
CORE = (BASE, P35, FS10, FS8, FSR, FSC3, FSC, FSC1, FSC65)
STRENGTH = CORE + (FSCK3, FSR2, FS12)
CLEAN = ("null", "drift_002", "drift_004", "var_drift")
LOOP_SC = (
    "null",
    "drift_002",
    "drift_004",
    "var_drift",
    "step",
    "step_clear",
    "drift_step",
    "step_two",
)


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


def _promo(res: dict[str, Any], amp: float, key: str) -> float:
    return float(_row(res["calibration"]["promo"], amp=amp, key=key)["promo_pct"])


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
        ident = (r.get("gap"), r.get("amp2"), r.get("scenario"))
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
    fp_calc = S38._skeleton(res["seeds"]["base"])["determinism"]
    fl = S38.FLAGS38
    new_names = (FSC3, FSC, FSC1, FSC65, FSCK3)
    k_ok = (
        all(fl[n]["fs"] == "ramp" for n in new_names)
        and all(fl[n]["fs_confirm"] == 2 for n in new_names[:4])
        and fl[FSCK3]["fs_confirm"] == 3
        and fl[FSC3]["fs_ramp"] == S38.Q8_STAGES
        and fl[FSC]["fs_ramp"] == S38.CONF_STAGES
        and fl[FSC1]["fs_ramp"] == S38.RAMP_STAGES
        and fl[FSC65]["fs_ramp"] == S38.CONF65_STAGES
        and all(fl[n]["fs_horizon"] == 200 for n in new_names)
    )
    other_same = all(fl[k] == S38.S37.FLAGS37[k] for k in S38.S37.FLAGS37)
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
            "상수 — CONF (40→10 · 90→8) · CONF65 (40→10 · 65→8) · Q8 (40→8) · "
            "CONF_K 2 · CONF_K3 3 · 추천 FSC3",
            S38.CONF_STAGES == ((40, 10.0), (90, 8.0))
            and S38.CONF65_STAGES == ((40, 10.0), (65, 8.0))
            and S38.Q8_STAGES == ((40, 8.0),)
            and S38.CONF_K == 2
            and S38.CONF_K3 == 3
            and S38.REC38 == FSC3
            and S38.RAMP_STAGES == ((40, 12.0), (65, 10.0), (115, 8.0))
            and S38.RAMP_HORIZON == 200
            and c["conf_stages"] == [[40, 10.0], [90, 8.0]]
            and c["conf65_stages"] == [[40, 10.0], [65, 8.0]]
            and c["q8_stages"] == [[40, 8.0]]
            and c["conf_k"] == 2
            and c["conf_k3"] == 3
            and c["rec_pol"] == FSC3,
            f"conf {c['conf_stages']} · q8 {c['q8_stages']} · K "
            f"{c['conf_k']}/{c['conf_k3']} · rec {c['rec_pol']}",
        ),
        (
            "정책 — FLAGS38 52키 · 신규 5정책 fs_confirm 2/2/2/2/3 · 나머지 47키는 "
            "FLAGS37 과 같다",
            len(fl) == 52
            and k_ok
            and other_same
            and fl[FSR].get("fs_confirm") is None
            and fl[FS10]["fs"] == "threshold"
            and fl[FS10]["fs_qth"] == 10.0
            and sum(1 for v in fl.values() if "fs_confirm" in v) == 5,
            f"keys {len(fl)} · FSC3 K {fl[FSC3]['fs_confirm']} · "
            f"FSCK3 K {fl[FSCK3]['fs_confirm']} · FSR fs {fl[FSR]['fs']}",
        ),
        (
            "코어 9정책 · 세기 12정책 · run.json core_pol·strength_pol 일치",
            tuple(c["core_pol"]) == CORE
            and tuple(c["strength_pol"]) == STRENGTH
            and c["core_pol"] == list(S38.CORE38)
            and c["strength_pol"] == list(S38.STRENGTH_POL38)
            and len(CORE) == 9
            and len(STRENGTH) == 12,
            f"core {len(c['core_pol'])} · strength {len(c['strength_pol'])}",
        ),
        (
            "표본 수 — 교정 1,200스트림 · 9,600점검 · 틱 13,248,000 / 32,292,000 / "
            "7,452,000 / 4,968,000 / 19,872,000 / 7,452,000",
            smp["calibration_streams"] == 1200
            and smp["calibration_checks"] == 9600
            and smp["strength_ticks"] == 13248000
            and smp["boundary_ticks"] == 32292000
            and smp["single_ticks"] == 7452000
            and smp["revert_ticks"] == 4968000
            and smp["loop_ticks"] == 19872000
            and smp["varfreeze_ticks"] == 7452000,
            f"cal {smp['calibration_streams']}s/{smp['calibration_checks']}c · "
            f"bnd {smp['boundary_ticks']:,} · str {smp['strength_ticks']:,}",
        ),
        (
            "결정론 — 저장 지문 = 재계산 지문 · 기본 씨드 291001 · 씨드 8종 고정 · "
            "cal_ns 8개(15·40·65·90·115·140·165·190)",
            res["determinism"] == fp_calc
            and seeds["base"] == 291001
            and seeds["calibration"] == 291701
            and seeds["loop"] == 291301
            and c["cal_ns"] == [15, 40, 65, 90, 115, 140, 165, 190]
            and c["cal_n"] == 200
            and c["cal_t0"] == 1000
            and c["cal_tfz"] == 1050,
            f"d2 {res['determinism']['d2_mean_16x120']} · "
            f"lag1 {res['determinism']['lag1_mean']} · ns {c['cal_ns']}",
        ),
    ]
    return _pack(checks)


# ═══════════════════════════════════════════════════════════════════════════
# B. 교정 — Q 분포 · 문턱표 · 연속 확인 통과율
# ═══════════════════════════════════════════════════════════════════════════
def calib_gate(res: dict[str, Any]) -> dict[str, Any]:
    c = res["calibration"]
    ns8 = (40, 65, 90, 115, 140, 165, 190)
    null_ok = all(
        _cal(res, 0.0, n)["q50"] <= 0.66
        and all(
            v in (0.0, None) for v in _cal(res, 0.0, n)["pass_th"].values()
        )
        for n in c["ns"]
    )
    lo_ok = all(
        all(v == 0.0 for v in _cal(res, a, n)["pass_th"].values())
        for a in (1.0, 1.5)
        for n in ns8
    )
    p20 = [_cal(res, 2.0, n)["pass"]["8"] for n in ns8]
    p25_8 = [_cal(res, 2.5, n)["pass"]["8"] for n in ns8]
    p25_10 = [_cal(res, 2.5, n)["pass"]["10"] for n in ns8]
    p30_10 = [_cal(res, 3.0, n)["pass"]["10"] for n in ns8]
    p30_12 = [_cal(res, 3.0, n)["pass"]["12"] for n in ns8]
    th_fsr = [_cal(res, 2.0, n)["pass_th"]["fsr"] for n in ns8]
    th_fs8 = [_cal(res, 2.0, n)["pass_th"]["fs8"] for n in ns8]
    th_conf = [_cal(res, 2.0, n)["pass_th"]["conf"] for n in ns8]
    th_conf65 = [_cal(res, 2.0, n)["pass_th"]["conf65"] for n in ns8]
    checks = [
        (
            "0σ — q50 ≤ 0.66 · 문턱 통과 0.0 %(n=15 는 아직 문턱 없음)",
            null_ok and _cal(res, 0.0, 40)["q50"] == 0.31,
            f"q50 n=15 {_cal(res, 0.0, 15)['q50']} · n=40 "
            f"{_cal(res, 0.0, 40)['q50']} · n=190 {_cal(res, 0.0, 190)['q50']}",
        ),
        (
            "2.0σ — q50 6.05(n=40) → 5.77(190) · pass8 13.0(40) → 8.0(65) → 6.0(90) → "
            "5.0(115) → 4.0(140) → 3.5(165) → 2.0(190)",
            p20 == [13.0, 8.0, 6.0, 5.0, 4.0, 3.5, 2.0]
            and _cal(res, 2.0, 40)["q50"] == 6.05
            and _cal(res, 2.0, 190)["q50"] == 5.77
            and _cal(res, 2.0, 40)["pass"]["10"] == 0.5
            and _cal(res, 2.0, 40)["pass"]["12"] == 0.0
            and _cal(res, 2.0, 190)["pass"]["10"] == 0.0,
            f"pass8 {p20} · q50@40 {_cal(res, 2.0, 40)['q50']} · "
            f"pass10@40 {_cal(res, 2.0, 40)['pass']['10']}",
        ),
        (
            "2.5σ — q50 9.21(40) · pass8 73.0(40) → 75.0 · 77.5 · 76.5(115) · "
            "pass10 37.5 → 31.5 → 28.0 → 27.0",
            _cal(res, 2.5, 40)["q50"] == 9.21
            and p25_8[:4] == [73.0, 75.0, 77.5, 76.5]
            and p25_10[:4] == [37.5, 31.5, 28.0, 27.0]
            and _cal(res, 2.5, 40)["pass"]["12"] == 8.5,
            f"pass8 {p25_8[:4]} · pass10 {p25_10[:4]}",
        ),
        (
            "3.0σ — q50 13.39(40) · pass10 97.0(40) → 99.0(65) · pass12 72.0(40) → "
            "76.0(65)",
            _cal(res, 3.0, 40)["q50"] == 13.39
            and p30_10[:2] == [97.0, 99.0]
            and p30_12[:2] == [72.0, 76.0],
            f"q50@40 {_cal(res, 3.0, 40)['q50']} · pass10 {p30_10[:2]} · "
            f"pass12 {p30_12[:2]}",
        ),
        (
            "1.0σ · 1.5σ — n≥40 전 문턱 통과 0.0 % · 1.5σ max 5.45(n=40) · "
            "1.0σ max 3.98(n=40)",
            lo_ok
            and _cal(res, 1.5, 40)["max"] == 5.45
            and _cal(res, 1.0, 40)["max"] == 3.98,
            f"1.5σ max@40 {_cal(res, 1.5, 40)['max']} · "
            f"1.0σ max@40 {_cal(res, 1.0, 40)['max']}",
        ),
        (
            "문턱표(2.0σ 통과율) — FSR 0/0/0/5/4/3.5/2 · FS8 13/8/6/5/4/3.5/2 · "
            "CONF 0.5/0/6/5/4/3.5/2 · CONF65 0.5/8/6/5/4/3.5/2 · rows 48",
            th_fsr == [0.0, 0.0, 0.0, 5.0, 4.0, 3.5, 2.0]
            and th_fs8 == [13.0, 8.0, 6.0, 5.0, 4.0, 3.5, 2.0]
            and th_conf == [0.5, 0.0, 6.0, 5.0, 4.0, 3.5, 2.0]
            and th_conf65 == [0.5, 8.0, 6.0, 5.0, 4.0, 3.5, 2.0]
            and len(c["rows"]) == 48
            and len(c["promo"]) == 54
            and c["conf_stages"] == [list(x) for x in S38.CONF_STAGES],
            f"fsr {th_fsr} · conf {th_conf} · rows {len(c['rows'])}",
        ),
        (
            "연속 확인 통과율(수명 200틱) — 2.0σ FS8 15.0 → FSC3 8.0 · FSR 6.0 · "
            "CONF K1 7.0 → K2 5.0 → K3 4.0 · FSR K2 4.0",
            _promo(res, 2.0, "fs8") == 15.0
            and _promo(res, 2.0, "fs8_k2") == 8.0
            and _promo(res, 2.0, "fsr") == 6.0
            and _promo(res, 2.0, "conf_k1") == 7.0
            and _promo(res, 2.0, "conf") == 5.0
            and _promo(res, 2.0, "conf_k3") == 4.0
            and _promo(res, 2.0, "fsr_k2") == 4.0
            and _promo(res, 2.0, "conf65_k2") == 6.0
            and _promo(res, 2.0, "fs10") == 0.5,
            f"2.0σ fs8 {_promo(res, 2.0, 'fs8')} → fs8_k2 "
            f"{_promo(res, 2.0, 'fs8_k2')} · conf K1 "
            f"{_promo(res, 2.0, 'conf_k1')} → K2 {_promo(res, 2.0, 'conf')}",
        ),
        (
            "2.5σ 승격 — FS10 44.5 · FS8 87.0 → FSC3 83.0 · FSR 82.5 · CONF K1 84.5 → "
            "K2 81.5 → K3 78.5 · FSR K2 80.5 · CONF65 K2 83.0 · 3.0σ 전부 100.0",
            _promo(res, 2.5, "fs10") == 44.5
            and _promo(res, 2.5, "fs8") == 87.0
            and _promo(res, 2.5, "fs8_k2") == 83.0
            and _promo(res, 2.5, "fsr") == 82.5
            and _promo(res, 2.5, "conf_k1") == 84.5
            and _promo(res, 2.5, "conf") == 81.5
            and _promo(res, 2.5, "conf_k3") == 78.5
            and _promo(res, 2.5, "fsr_k2") == 80.5
            and _promo(res, 2.5, "conf65_k2") == 83.0
            and all(_promo(res, 3.0, k) == 100.0 for k in ("fs8", "fs8_k2", "conf")),
            f"2.5σ fs8 {_promo(res, 2.5, 'fs8')} → fs8_k2 "
            f"{_promo(res, 2.5, 'fs8_k2')} · conf {_promo(res, 2.5, 'conf')} · "
            f"fsr {_promo(res, 2.5, 'fsr')}",
        ),
    ]
    return _pack(checks)


# ═══════════════════════════════════════════════════════════════════════════
# C. 세기 스윕 — gap 700틱 · 1.0~3.0σ × 12정책
# ═══════════════════════════════════════════════════════════════════════════
def strength_gate(res: dict[str, Any]) -> dict[str, Any]:
    f3, d3, r3 = _st(res, 3.0, FSC3), _st(res, 3.0, FS10), _st(res, 3.0, FSR)
    f2, d2, r2 = _st(res, 2.0, FSC3), _st(res, 2.0, FS10), _st(res, 2.0, FSR)
    f15, d15, r15 = _st(res, 1.5, FSC3), _st(res, 1.5, FS10), _st(res, 1.5, FSR)
    f1, d1, r1 = _st(res, 1.0, FSC3), _st(res, 1.0, FS10), _st(res, 1.0, FSR)
    lower_fs10 = all(
        _st(res, a, FSC3)["alarm_pct"] < _st(res, a, FS10)["alarm_pct"]
        for a in (1.0, 1.5, 2.0, 3.0)
    )
    lower_fsr = all(
        _st(res, a, FSC3)["alarm_pct"] < _st(res, a, FSR)["alarm_pct"]
        for a in (1.0, 1.5, 2.0, 3.0)
    )
    checks = [
        (
            "3.0σ — FS10 1.6496/0.1778 → FSR 1.6312/0.1833(n 40 · q 12.6) → "
            "FSC3 1.6116/0.1778(fs 0.18 · n 65 · 지연 75 · q 13.07) · S100RK "
            "7.421/22.4611 · P 1.7957/0.15 · FS 1.4728",
            f3["alarm_pct"] == 1.6116
            and f3["late2_alarm_pct"] == 0.1778
            and f3["fs_promo_per_episode"] == 0.18
            and f3["fs_promo_n_median"] == 65.0
            and f3["fs_promo_delay_median"] == 75.0
            and f3["fs_promo_q_median"] == 13.07
            and r3["alarm_pct"] == 1.6312
            and r3["fs_promo_n_median"] == 40.0
            and r3["fs_promo_q_median"] == 12.6
            and d3["alarm_pct"] == 1.6496
            and _st(res, 3.0, BASE)["alarm_pct"] == 7.421
            and _st(res, 3.0, BASE)["late2_alarm_pct"] == 22.4611
            and _st(res, 3.0, P35)["alarm_pct"] == 1.7957
            and _st(res, 3.0, P35)["late2_alarm_pct"] == 0.15
            and _st(res, 3.0, FS8)["alarm_pct"] == 1.4728,
            f"FSC3 {f3['alarm_pct']}/{f3['late2_alarm_pct']} fs "
            f"{f3['fs_promo_per_episode']} · FSR {r3['alarm_pct']} · "
            f"FS10 {d3['alarm_pct']}",
        ),
        (
            "2.0σ — FS10 2.7149/4.3778 → FSR 2.6627/4.3056 → FSC3 2.6605/4.4056 · "
            "FS 2.4906 · P 2.85",
            f2["alarm_pct"] == 2.6605
            and f2["late2_alarm_pct"] == 4.4056
            and r2["alarm_pct"] == 2.6627
            and d2["alarm_pct"] == 2.7149
            and _st(res, 2.0, FS8)["alarm_pct"] == 2.4906
            and _st(res, 2.0, P35)["alarm_pct"] == 2.85,
            f"FSC3 {f2['alarm_pct']} · FSR {r2['alarm_pct']} · "
            f"FS10 {d2['alarm_pct']} · FS {_st(res, 2.0, FS8)['alarm_pct']}",
        ),
        (
            "1.5σ — FS10 1.9174(det2 98.33) → FSR 1.8848/1.7389 → FSC3 "
            "1.8652/1.7889(det2 98.33 · fs 0.1 · n 65) · FS 1.7127",
            f15["alarm_pct"] == 1.8652
            and f15["late2_alarm_pct"] == 1.7889
            and f15["detect2_200_pct"] == 98.33
            and f15["fs_promo_per_episode"] == 0.1
            and f15["fs_promo_n_median"] == 65.0
            and r15["alarm_pct"] == 1.8848
            and d15["alarm_pct"] == 1.9174
            and _st(res, 1.5, FS8)["alarm_pct"] == 1.7127,
            f"FSC3 {f15['alarm_pct']}/{f15['late2_alarm_pct']} det2 "
            f"{f15['detect2_200_pct']}",
        ),
        (
            "1.0σ — FS10 2.7196(det2 96.67) → FSR 2.6938(95.0) → FSC3 2.6587"
            "(93.33) · FS 2.3047(90.0) · FS12 3.0736(100.0)",
            f1["alarm_pct"] == 2.6587
            and f1["detect2_200_pct"] == 93.33
            and r1["alarm_pct"] == 2.6938
            and r1["detect2_200_pct"] == 95.0
            and d1["alarm_pct"] == 2.7196
            and d1["detect2_200_pct"] == 96.67
            and _st(res, 1.0, FS8)["alarm_pct"] == 2.3047
            and _st(res, 1.0, FS8)["detect2_200_pct"] == 90.0
            and _st(res, 1.0, FS12)["alarm_pct"] == 3.0736
            and _st(res, 1.0, FS12)["detect2_200_pct"] == 100.0,
            f"FSC3 det2 {f1['detect2_200_pct']} · FSR {r1['detect2_200_pct']} · "
            f"FS10 {d1['detect2_200_pct']}",
        ),
        (
            "FSC3 < FS10 · FSC3 < FSR — 네 세기 4/4 행에서 알람이 낮다",
            lower_fs10 and lower_fsr,
            " / ".join(
                f"{a}σ {_st(res, a, FS10)['alarm_pct']} → "
                f"{_st(res, a, FSR)['alarm_pct']} → "
                f"{_st(res, a, FSC3)['alarm_pct']}"
                for a in (1.0, 1.5, 2.0, 3.0)
            ),
        ),
        (
            "변형 — FSC 3.0σ 1.6449 · FSC1 1.6511 · FSC65 1.6355 · FSCK3 1.6514 · "
            "FSR2 1.6330 · FS12 = P 1.7957(fs 0.0)",
            _st(res, 3.0, FSC)["alarm_pct"] == 1.6449
            and _st(res, 3.0, FSC1)["alarm_pct"] == 1.6511
            and _st(res, 3.0, FSC65)["alarm_pct"] == 1.6355
            and _st(res, 3.0, FSCK3)["alarm_pct"] == 1.6514
            and _st(res, 3.0, FSR2)["alarm_pct"] == 1.633
            and _st(res, 3.0, FS12)["alarm_pct"] == 1.7957
            and _st(res, 3.0, FS12)["fs_promo_per_episode"] == 0.0,
            f"FSC {_st(res, 3.0, FSC)['alarm_pct']} · FSC1 "
            f"{_st(res, 3.0, FSC1)['alarm_pct']} · FSC65 "
            f"{_st(res, 3.0, FSC65)['alarm_pct']} · FSCK3 "
            f"{_st(res, 3.0, FSCK3)['alarm_pct']}",
        ),
    ]
    return _pack(checks)


# ═══════════════════════════════════════════════════════════════════════════
# D. 큰 계단 경계 — gap 300~1,500틱 · 3.0σ × 9정책
# ═══════════════════════════════════════════════════════════════════════════
def boundary_gate(res: dict[str, Any]) -> dict[str, Any]:
    gaps = res["boundary"]["gaps"]
    small = [g for g in gaps if g <= 1100]

    def _mean(pol: str, gs: list[int]) -> float:
        return round(
            sum(_bnd(res, g, pol)["alarm_pct"] for g in gs) / len(gs), 4
        )

    w = sum(
        _bnd(res, g, FSC3)["alarm_pct"] < _bnd(res, g, FS10)["alarm_pct"]
        for g in gaps
    )
    lo = sum(
        _bnd(res, g, FSC3)["alarm_pct"] > _bnd(res, g, FS10)["alarm_pct"]
        for g in gaps
    )
    wf = sum(
        _bnd(res, g, FSC3)["alarm_pct"] < _bnd(res, g, FSR)["alarm_pct"]
        for g in gaps
    )
    lf = sum(
        _bnd(res, g, FSC3)["alarm_pct"] > _bnd(res, g, FSR)["alarm_pct"]
        for g in gaps
    )
    b13 = _bnd(res, 1300, FSC3)
    checks = [
        (
            "gap 1,300 — FS10 1.7388/0.1833 · FSR 1.6935/0.2056 → FSC3 1.8040/"
            "0.1833(오른 행 · fs 1.03 · n 65 · 대기 1.15) · P 8.1308/25.7667",
            b13["alarm_pct"] == 1.804
            and b13["late2_alarm_pct"] == 0.1833
            and b13["fs_promo_per_episode"] == 1.03
            and b13["fs_promo_n_median"] == 65.0
            and b13["fs_streak_wait_per_episode"] == 1.15
            and _bnd(res, 1300, FSR)["alarm_pct"] == 1.6935
            and _bnd(res, 1300, FS10)["alarm_pct"] == 1.7388
            and _bnd(res, 1300, P35)["alarm_pct"] == 8.1308
            and _bnd(res, 1300, P35)["late2_alarm_pct"] == 25.7667,
            f"FSC3 {b13['alarm_pct']}/{b13['late2_alarm_pct']} · FSR "
            f"{_bnd(res, 1300, FSR)['alarm_pct']}",
        ),
        (
            "gap 1,400 · 1,500 — FSC3 1.8366/0.1611 · 1.7645/0.0944 "
            "(FS10 1.8801/0.4167 · 1.8714/0.65 · FSR 1.8301 · 1.7228)",
            _bnd(res, 1400, FSC3)["alarm_pct"] == 1.8366
            and _bnd(res, 1400, FSC3)["late2_alarm_pct"] == 0.1611
            and _bnd(res, 1500, FSC3)["alarm_pct"] == 1.7645
            and _bnd(res, 1500, FSC3)["late2_alarm_pct"] == 0.0944
            and _bnd(res, 1400, FS10)["alarm_pct"] == 1.8801
            and _bnd(res, 1400, FS10)["late2_alarm_pct"] == 0.4167
            and _bnd(res, 1500, FS10)["alarm_pct"] == 1.8714
            and _bnd(res, 1500, FS10)["late2_alarm_pct"] == 0.65
            and _bnd(res, 1400, FSR)["alarm_pct"] == 1.8301
            and _bnd(res, 1500, FSR)["alarm_pct"] == 1.7228,
            f"1,400 {_bnd(res, 1400, FSC3)['alarm_pct']} · 1,500 "
            f"{_bnd(res, 1500, FSC3)['alarm_pct']}",
        ),
        (
            "gap 1,200 — FS10 2.4851/1.8056 → FSR 2.4232/1.6 → FSC3 2.3707/1.6056"
            "(fs 0.15 · n 65 · q 11.31)",
            _bnd(res, 1200, FS10)["alarm_pct"] == 2.4851
            and _bnd(res, 1200, FS10)["late2_alarm_pct"] == 1.8056
            and _bnd(res, 1200, FSR)["alarm_pct"] == 2.4232
            and _bnd(res, 1200, FSR)["late2_alarm_pct"] == 1.6
            and _bnd(res, 1200, FSC3)["alarm_pct"] == 2.3707
            and _bnd(res, 1200, FSC3)["late2_alarm_pct"] == 1.6056
            and _bnd(res, 1200, FSC3)["fs_promo_per_episode"] == 0.15
            and _bnd(res, 1200, FSC3)["fs_promo_n_median"] == 65.0
            and _bnd(res, 1200, FSC3)["fs_promo_q_median"] == 11.31,
            f"FSR {_bnd(res, 1200, FSR)['alarm_pct']} → FSC3 "
            f"{_bnd(res, 1200, FSC3)['alarm_pct']}",
        ),
        (
            "gap 300 · 500 · 700 · 1,000 · 1,100 — FSC3 1.9203 · 1.8649 · 1.6116 · "
            "1.8946 · 1.7725 (FS10 2.0 · 1.8819 · 1.6496 · 2.0072 · 1.8304)",
            _bnd(res, 300, FSC3)["alarm_pct"] == 1.9203
            and _bnd(res, 500, FSC3)["alarm_pct"] == 1.8649
            and _bnd(res, 700, FSC3)["alarm_pct"] == 1.6116
            and _bnd(res, 1000, FSC3)["alarm_pct"] == 1.8946
            and _bnd(res, 1100, FSC3)["alarm_pct"] == 1.7725
            and _bnd(res, 300, FS10)["alarm_pct"] == 2.0
            and _bnd(res, 500, FS10)["alarm_pct"] == 1.8819
            and _bnd(res, 700, FS10)["alarm_pct"] == 1.6496
            and _bnd(res, 1000, FS10)["alarm_pct"] == 2.0072
            and _bnd(res, 1100, FS10)["alarm_pct"] == 1.8304,
            f"300 {_bnd(res, 300, FSC3)['alarm_pct']} · 700 "
            f"{_bnd(res, 700, FSC3)['alarm_pct']} · 1000 "
            f"{_bnd(res, 1000, FSC3)['alarm_pct']}",
        ),
        (
            "300~1,100 평균 — FS10 1.8617 · FSR 1.8066 → FSC3 1.8079 · FS 1.7343 · "
            "13 gap 평균 FS10 1.9024 · FSR 1.8407 → FSC3 1.8498",
            _near(_mean(FS10, small), 1.8617)
            and _near(_mean(FSR, small), 1.8066)
            and _near(_mean(FSC3, small), 1.8079)
            and _near(_mean(FS8, small), 1.7343)
            and _near(_mean(FS10, gaps), 1.9024)
            and _near(_mean(FSR, gaps), 1.8407)
            and _near(_mean(FSC3, gaps), 1.8498),
            f"small FSR {_mean(FSR, small)} / FSC3 {_mean(FSC3, small)} · "
            f"all13 FS10 {_mean(FS10, gaps)} / FSC3 {_mean(FSC3, gaps)}",
        ),
        (
            "FSC3 vs FS10 13 gap — 12 승 1 패(gap 1,300) · FSC3 vs FSR — 6 승 7 패",
            w == 12 and lo == 1 and _bnd(res, 1300, FS10)["alarm_pct"] == 1.7388
            and wf == 6 and lf == 7,
            f"vs FS10 {w}승 {lo}패 · vs FSR {wf}승 {lf}패",
        ),
        (
            "변형 13 gap 평균 — FSC 1.8784 · FSC1 1.8928 · FSC65 1.8650 · "
            "FS 1.7409 · P 3.3585",
            _near(_mean(FSC, gaps), 1.8784)
            and _near(_mean(FSC1, gaps), 1.8928)
            and _near(_mean(FSC65, gaps), 1.865)
            and _near(_mean(FS8, gaps), 1.7409)
            and _near(_mean(P35, gaps), 3.3585),
            f"FSC {_mean(FSC, gaps)} · FSC1 {_mean(FSC1, gaps)} · FSC65 "
            f"{_mean(FSC65, gaps)} · FS {_mean(FS8, gaps)}",
        ),
    ]
    return _pack(checks)


# ═══════════════════════════════════════════════════════════════════════════
# E. 단일 계단 — +2.0/2.5/3.0σ 영구 × 9정책
# ═══════════════════════════════════════════════════════════════════════════
def single_gate(res: dict[str, Any]) -> dict[str, Any]:
    f3, d3, r3 = _sg(res, 3.0, FSC3), _sg(res, 3.0, FS10), _sg(res, 3.0, FSR)
    f25, d25, r25 = _sg(res, 2.5, FSC3), _sg(res, 2.5, FS10), _sg(res, 2.5, FSR)
    f20, d20, r20 = _sg(res, 2.0, FSC3), _sg(res, 2.0, FS10), _sg(res, 2.0, FSR)
    checks = [
        (
            "3.0σ — FS10 0.7775/0.9 → FSR 0.7678/0.7056 → FSC3 0.7018/0.1444(fs 1.0 · "
            "n 65 · 지연 75 · q 12.93 · 대기 1.0) · FS 0.7225/0.7111",
            f3["alarm_pct"] == 0.7018
            and f3["late_alarm_pct"] == 0.1444
            and f3["fs_promo_per_episode"] == 1.0
            and f3["fs_promo_n_median"] == 65.0
            and f3["fs_promo_delay_median"] == 75.0
            and f3["fs_promo_q_median"] == 12.93
            and f3["fs_streak_wait_per_episode"] == 1.0
            and r3["alarm_pct"] == 0.7678
            and r3["late_alarm_pct"] == 0.7056
            and d3["alarm_pct"] == 0.7775
            and d3["late_alarm_pct"] == 0.9
            and _sg(res, 3.0, FS8)["alarm_pct"] == 0.7225,
            f"FSC3 {f3['alarm_pct']}/{f3['late_alarm_pct']} · FSR "
            f"{r3['alarm_pct']}/{r3['late_alarm_pct']}",
        ),
        (
            "2.5σ — FS10 1.6178/5.5944(fs 0.4) → FSR 0.808/1.8944(fs 0.77 · n 115 · "
            "지연 125 · q 9.35) → FSC3 0.7236/1.6889(fs 0.78 · n 65 · 지연 75 · "
            "q 9.26 · 8.02~14.01 · 대기 0.88) · FS 0.5696/1.2222",
            f25["alarm_pct"] == 0.7236
            and f25["late_alarm_pct"] == 1.6889
            and f25["fs_promo_per_episode"] == 0.78
            and f25["fs_promo_n_median"] == 65.0
            and f25["fs_promo_delay_median"] == 75.0
            and f25["fs_promo_q_median"] == 9.26
            and f25["fs_promo_q_min"] == 8.02
            and f25["fs_promo_q_max"] == 14.01
            and f25["fs_streak_wait_per_episode"] == 0.88
            and r25["alarm_pct"] == 0.808
            and r25["late_alarm_pct"] == 1.8944
            and r25["fs_promo_n_median"] == 115.0
            and r25["fs_promo_delay_median"] == 125.0
            and r25["fs_promo_q_median"] == 9.35
            and d25["alarm_pct"] == 1.6178
            and d25["late_alarm_pct"] == 5.5944
            and d25["fs_promo_per_episode"] == 0.4
            and _sg(res, 2.5, FS8)["alarm_pct"] == 0.5696
            and _sg(res, 2.5, FS8)["late_alarm_pct"] == 1.2222,
            f"FSC3 {f25['alarm_pct']}/{f25['late_alarm_pct']} fs "
            f"{f25['fs_promo_per_episode']} · FSR {r25['alarm_pct']}/"
            f"{r25['late_alarm_pct']} · FS10 {d25['alarm_pct']}",
        ),
        (
            "2.5σ 동결 — FS10 18.23 % · 887.3틱 → FSR 8.59 % · 589.1틱 → FSC3 "
            "8.35 % · 520.2틱 (frozen 100.0 · detect 100.0 · 지연 중앙 5.0)",
            d25["freeze_pct"] == 18.23
            and d25["mean_freeze_len"] == 887.3
            and r25["freeze_pct"] == 8.59
            and r25["mean_freeze_len"] == 589.1
            and f25["freeze_pct"] == 8.35
            and f25["mean_freeze_len"] == 520.2
            and f25["frozen_pct"] == 100.0
            and f25["detect_200_pct"] == 100.0
            and f25["median_delay"] == 5.0,
            f"freeze {d25['freeze_pct']} → {r25['freeze_pct']} → "
            f"{f25['freeze_pct']} · len {d25['mean_freeze_len']} → "
            f"{r25['mean_freeze_len']} → {f25['mean_freeze_len']}",
        ),
        (
            "2.0σ — FS10 1.3696(fs 0.0) → FSR 1.308(fs 0.03 · n 115) → FSC3 1.2493"
            "(fs 0.07 · 6.7 % · n 77.5 · 지연 87.5 · q 8.28 · 8.07~8.85 · 대기 "
            "0.15) vs FS 1.1333(fs 0.13 · 13.3 %)",
            d20["alarm_pct"] == 1.3696
            and d20["fs_promo_per_episode"] == 0.0
            and r20["alarm_pct"] == 1.308
            and r20["fs_promo_per_episode"] == 0.03
            and f20["alarm_pct"] == 1.2493
            and f20["fs_promo_per_episode"] == 0.07
            and f20["fs_promo_stream_pct"] == 6.7
            and f20["fs_promo_n_median"] == 77.5
            and f20["fs_promo_delay_median"] == 87.5
            and f20["fs_promo_q_median"] == 8.28
            and f20["fs_promo_q_min"] == 8.07
            and f20["fs_promo_q_max"] == 8.85
            and f20["fs_streak_wait_per_episode"] == 0.15
            and _sg(res, 2.0, FS8)["alarm_pct"] == 1.1333
            and _sg(res, 2.0, FS8)["fs_promo_per_episode"] == 0.13
            and _sg(res, 2.0, FS8)["fs_promo_stream_pct"] == 13.3,
            f"FSR {r20['alarm_pct']} fs {r20['fs_promo_per_episode']} · FSC3 "
            f"{f20['alarm_pct']} fs {f20['fs_promo_per_episode']} · FS "
            f"{_sg(res, 2.0, FS8)['alarm_pct']} fs "
            f"{_sg(res, 2.0, FS8)['fs_promo_per_episode']}",
        ),
        (
            "승격 문턱 — 2.5σ FSR Q12 0.07 · Q10 0.25 · Q8 0.45 → FSC3 Q8 0.78 "
            "(고정 Q8) · 3.0σ FSR Q12 0.67 · Q10 0.30 · Q8 0.03 → FSC3 Q8 1.0",
            r25["fs_promo_q12_per_episode"] == 0.07
            and r25["fs_promo_q10_per_episode"] == 0.25
            and r25["fs_promo_q8_per_episode"] == 0.45
            and f25["fs_promo_q8_per_episode"] == 0.78
            and f25["fs_promo_q10_per_episode"] == 0.0
            and r3["fs_promo_q12_per_episode"] == 0.67
            and r3["fs_promo_q10_per_episode"] == 0.3
            and r3["fs_promo_q8_per_episode"] == 0.03
            and f3["fs_promo_q10_per_episode"] == 0.0
            and f3["fs_promo_q8_per_episode"] == 1.0,
            f"2.5σ FSR {r25['fs_promo_q12_per_episode']}/"
            f"{r25['fs_promo_q10_per_episode']}/{r25['fs_promo_q8_per_episode']} · "
            f"FSC3 Q8 {f25['fs_promo_q8_per_episode']}",
        ),
        (
            "2단 문턱 + 연속 2회(FSC) — 2.5σ 0.8533/2.0222 · 2.0σ 1.3091 · "
            "FSC1 2.5σ 0.9275 · FSC65 2.5σ 0.7873/1.8667",
            _sg(res, 2.5, FSC)["alarm_pct"] == 0.8533
            and _sg(res, 2.5, FSC)["late_alarm_pct"] == 2.0222
            and _sg(res, 2.0, FSC)["alarm_pct"] == 1.3091
            and _sg(res, 2.5, FSC1)["alarm_pct"] == 0.9275
            and _sg(res, 2.5, FSC65)["alarm_pct"] == 0.7873
            and _sg(res, 2.5, FSC65)["late_alarm_pct"] == 1.8667,
            f"FSC 2.5σ {_sg(res, 2.5, FSC)['alarm_pct']} · FSC1 "
            f"{_sg(res, 2.5, FSC1)['alarm_pct']} · FSC65 "
            f"{_sg(res, 2.5, FSC65)['alarm_pct']}",
        ),
    ]
    return _pack(checks)


# ═══════════════════════════════════════════════════════════════════════════
# F. 되돌림 — 800틱 뒤 원래대로 (2.0/3.0σ)
# ═══════════════════════════════════════════════════════════════════════════
def revert_gate(res: dict[str, Any]) -> dict[str, Any]:
    f3, d3, r3 = _rv(res, 3.0, FSC3), _rv(res, 3.0, FS10), _rv(res, 3.0, FSR)
    f2, d2, r2 = _rv(res, 2.0, FSC3), _rv(res, 2.0, FS10), _rv(res, 2.0, FSR)
    checks = [
        (
            "3.0σ — P 6.5105/15.7575 → FS10 2.3373/1.0759(재무장 76.7) → FSR "
            "2.1239/0.8575(78.3) → FSC3 2.1899/0.8322(fs 0.90 · n 65 · 재무장 81.7 · "
            "재무장 425.0틱) · FS 1.9895/0.8557",
            _rv(res, 3.0, P35)["alarm_pct"] == 6.5105
            and _rv(res, 3.0, P35)["post_clear_alarm_pct"] == 15.7575
            and d3["alarm_pct"] == 2.3373
            and d3["post_clear_alarm_pct"] == 1.0759
            and d3["rearm_pct"] == 76.7
            and r3["alarm_pct"] == 2.1239
            and r3["post_clear_alarm_pct"] == 0.8575
            and r3["rearm_pct"] == 78.3
            and f3["alarm_pct"] == 2.1899
            and f3["post_clear_alarm_pct"] == 0.8322
            and f3["fs_promo_per_episode"] == 0.9
            and f3["fs_promo_n_median"] == 65.0
            and f3["rearm_pct"] == 81.7
            and f3["rearm_ticks_median"] == 425.0
            and _rv(res, 3.0, FS8)["alarm_pct"] == 1.9895,
            f"FSC3 {f3['alarm_pct']}/{f3['post_clear_alarm_pct']} · FSR "
            f"{r3['alarm_pct']}/{r3['post_clear_alarm_pct']}",
        ),
        (
            "2.0σ — FS10 2.6877/1.2486(fs 0.02) → FSR 2.6062/1.2467(fs 0.07) → "
            "FSC3 2.5051/0.9916(fs 0.12 · n 65 · 재무장 83.3) · FS 2.3877/0.8831",
            d2["alarm_pct"] == 2.6877
            and d2["post_clear_alarm_pct"] == 1.2486
            and d2["fs_promo_per_episode"] == 0.02
            and r2["alarm_pct"] == 2.6062
            and r2["post_clear_alarm_pct"] == 1.2467
            and r2["fs_promo_per_episode"] == 0.07
            and f2["alarm_pct"] == 2.5051
            and f2["post_clear_alarm_pct"] == 0.9916
            and f2["fs_promo_per_episode"] == 0.12
            and f2["fs_promo_n_median"] == 65.0
            and f2["rearm_pct"] == 83.3
            and _rv(res, 2.0, FS8)["alarm_pct"] == 2.3877,
            f"FSC3 {f2['alarm_pct']}/{f2['post_clear_alarm_pct']} · FSR "
            f"{r2['alarm_pct']}/{r2['post_clear_alarm_pct']}",
        ),
        (
            "FSC3 vs FSR — 2.0σ 낮다(2.5051 < 2.6062) · 3.0σ 높다(2.1899 > 2.1239 "
            "+0.066) · 두 세기 모두 FS10 보다 낮다",
            f2["alarm_pct"] < r2["alarm_pct"]
            and f3["alarm_pct"] > r3["alarm_pct"]
            and f3["alarm_pct"] < d3["alarm_pct"]
            and f2["alarm_pct"] < d2["alarm_pct"],
            f"2.0σ {r2['alarm_pct']} → {f2['alarm_pct']} · 3.0σ "
            f"{r3['alarm_pct']} → {f3['alarm_pct']}",
        ),
        (
            "late2 — 3.0σ FSC3 0.1722 = FSR · 2.0σ FSC3 4.3167 < FSR 4.4278 · "
            "검출 3.0σ 100.0(두 정책) · 2.0σ 98.33(두 정책)",
            f3["late2_alarm_pct"] == 0.1722
            and r3["late2_alarm_pct"] == 0.1722
            and f2["late2_alarm_pct"] == 4.3167
            and r2["late2_alarm_pct"] == 4.4278
            and f3["detect_200_pct"] == 100.0
            and r3["detect_200_pct"] == 100.0
            and f2["detect_200_pct"] == 98.33
            and r2["detect_200_pct"] == 98.33,
            f"late2 3.0σ {f3['late2_alarm_pct']} · 2.0σ {f2['late2_alarm_pct']}",
        ),
    ]
    return _pack(checks)


# ═══════════════════════════════════════════════════════════════════════════
# G. 폐루프 — 9정책 × 8시나리오
# ═══════════════════════════════════════════════════════════════════════════
def loop_gate(res: dict[str, Any]) -> dict[str, Any]:
    quiet_ok = True
    for sc, val in zip(CLEAN, (0.1355, 0.2395, 0.9442, 0.2797), strict=True):
        for pol in CORE:
            r = _lp(res, sc, pol)
            quiet_ok = quiet_ok and r["alarm_pct"] == val
            quiet_ok = quiet_ok and r["fs_promo_per_episode"] == 0.0
    lw = sum(
        _lp(res, sc, FSC3)["alarm_pct"] < _lp(res, sc, FSR)["alarm_pct"]
        for sc in LOOP_SC
    )
    ll = sum(
        _lp(res, sc, FSC3)["alarm_pct"] > _lp(res, sc, FSR)["alarm_pct"]
        for sc in LOOP_SC
    )
    w10 = sum(
        _lp(res, sc, FSC3)["alarm_pct"] < _lp(res, sc, FS10)["alarm_pct"]
        for sc in LOOP_SC
    )
    l10 = sum(
        _lp(res, sc, FSC3)["alarm_pct"] > _lp(res, sc, FS10)["alarm_pct"]
        for sc in LOOP_SC
    )
    checks = [
        (
            "조용한 4시나리오 — null 0.1355 · drift_002 0.2395 · drift_004 0.9442 · "
            "var_drift 0.2797 코어 9정책 모두 같다(승격 0)",
            quiet_ok,
            " / ".join(f"{sc} {_lp(res, sc, FSC3)['alarm_pct']}" for sc in CLEAN),
        ),
        (
            "step — FS10 1.2841(fs 0.02) → FSR 1.2312(n 115) → FSC3 1.1851"
            "(fs 0.07 · n 77.5 · 지연 87.5) · FS 1.1522 · 검출 100.0",
            _lp(res, "step", FS10)["alarm_pct"] == 1.2841
            and _lp(res, "step", FSR)["alarm_pct"] == 1.2312
            and _lp(res, "step", FSC3)["alarm_pct"] == 1.1851
            and _lp(res, "step", FSC3)["fs_promo_per_episode"] == 0.07
            and _lp(res, "step", FSC3)["fs_promo_n_median"] == 77.5
            and _lp(res, "step", FSC3)["fs_promo_delay_median"] == 87.5
            and _lp(res, "step", FSC3)["detect_200_pct"] == 100.0
            and _lp(res, "step", FS8)["alarm_pct"] == 1.1522,
            f"FS10 {_lp(res, 'step', FS10)['alarm_pct']} → FSR "
            f"{_lp(res, 'step', FSR)['alarm_pct']} → FSC3 "
            f"{_lp(res, 'step', FSC3)['alarm_pct']}",
        ),
        (
            "step_clear — FS10 1.0884/0.2646(재무장 95.0) → FSR 1.1116/0.4277(90.0) → "
            "FSC3 1.0833/0.5014(85.0) · FS 0.9917 · 검출 98.33",
            _lp(res, "step_clear", FS10)["alarm_pct"] == 1.0884
            and _lp(res, "step_clear", FS10)["post_clear_alarm_pct"] == 0.2646
            and _lp(res, "step_clear", FS10)["rearm_pct"] == 95.0
            and _lp(res, "step_clear", FSR)["alarm_pct"] == 1.1116
            and _lp(res, "step_clear", FSR)["post_clear_alarm_pct"] == 0.4277
            and _lp(res, "step_clear", FSR)["rearm_pct"] == 90.0
            and _lp(res, "step_clear", FSC3)["alarm_pct"] == 1.0833
            and _lp(res, "step_clear", FSC3)["post_clear_alarm_pct"] == 0.5014
            and _lp(res, "step_clear", FSC3)["rearm_pct"] == 85.0
            and _lp(res, "step_clear", FSC3)["detect_200_pct"] == 98.33,
            f"FSR {_lp(res, 'step_clear', FSR)['alarm_pct']} → FSC3 "
            f"{_lp(res, 'step_clear', FSC3)['alarm_pct']} · 재무장 "
            f"{_lp(res, 'step_clear', FSC3)['rearm_pct']}",
        ),
        (
            "drift_step — FS10 1.3826(96.67) → FSR 1.408(96.67 · fs 0.90) → FSC3 "
            "1.4062(95.0 · fs 0.90 · n 65)",
            _lp(res, "drift_step", FS10)["alarm_pct"] == 1.3826
            and _lp(res, "drift_step", FSR)["alarm_pct"] == 1.408
            and _lp(res, "drift_step", FSR)["detect_200_pct"] == 96.67
            and _lp(res, "drift_step", FSC3)["alarm_pct"] == 1.4062
            and _lp(res, "drift_step", FSC3)["detect_200_pct"] == 95.0
            and _lp(res, "drift_step", FSC3)["fs_promo_per_episode"] == 0.9
            and _lp(res, "drift_step", FSC3)["fs_promo_n_median"] == 65.0,
            f"FSC3 {_lp(res, 'drift_step', FSC3)['alarm_pct']} det "
            f"{_lp(res, 'drift_step', FSC3)['detect_200_pct']}",
        ),
        (
            "step_two — FS10 2.4391/4.2833 → FSR 2.3428/4.05 → FSC3 2.2957/3.9278"
            "(fs 0.15 · n 65) · DS 2.1833 · det2 100.0",
            _lp(res, "step_two", FS10)["alarm_pct"] == 2.4391
            and _lp(res, "step_two", FS10)["late2_alarm_pct"] == 4.2833
            and _lp(res, "step_two", FSR)["alarm_pct"] == 2.3428
            and _lp(res, "step_two", FSR)["late2_alarm_pct"] == 4.05
            and _lp(res, "step_two", FSC3)["alarm_pct"] == 2.2957
            and _lp(res, "step_two", FSC3)["late2_alarm_pct"] == 3.9278
            and _lp(res, "step_two", FSC3)["fs_promo_per_episode"] == 0.15
            and _lp(res, "step_two", FSC3)["fs_promo_n_median"] == 65.0
            and _lp(res, "step_two", FSC3)["detect2_200_pct"] == 100.0,
            f"FS10 {_lp(res, 'step_two', FS10)['alarm_pct']} → FSR "
            f"{_lp(res, 'step_two', FSR)['alarm_pct']} → FSC3 "
            f"{_lp(res, 'step_two', FSC3)['alarm_pct']}",
        ),
        (
            "폐루프 8행 — FSC3 vs FSR 승 4(step · step_clear · drift_step · step_two) "
            "패 0 · FSC3 vs FS10 승 3 패 1(step_clear)",
            lw == 4 and ll == 0 and w10 == 3 and l10 == 1,
            f"vs FSR {lw}승 {ll}패 · vs FS10 {w10}승 {l10}패",
        ),
    ]
    return _pack(checks)


# ═══════════════════════════════════════════════════════════════════════════
# H. 동결 중 분산 드리프트 — 3시나리오 × 9정책
# ═══════════════════════════════════════════════════════════════════════════
def varfreeze_gate(res: dict[str, Any]) -> dict[str, Any]:
    v1, r1 = _vf(res, "var_step", FSC3), _vf(res, "var_step", FSR)
    v3, r3 = _vf(res, "var_step_3", FSC3), _vf(res, "var_step_3", FSR)
    vg, rg = _vf(res, "var_step_g700", FSC3), _vf(res, "var_step_g700", FSR)
    w, t, lo = _pairwise(res, FSC3, FSR)
    w10, t10, lo10 = _pairwise(res, FSC3, FS10)
    wd, td, lod = _pairwise(res, FSC3, FS8)
    wf, _, _ = _pairwise(res, FSC, FSR)
    checks = [
        (
            "var_step — FS10 1.4(fs 0.03) → FSR 1.3772(fs 0.05 · n 65) → FSC3 "
            "1.2996(fs 0.1 · n 65) · FS 1.2058 · S100RK = P 1.4862",
            _vf(res, "var_step", FS10)["alarm_pct"] == 1.4
            and r1["alarm_pct"] == 1.3772
            and r1["fs_promo_per_episode"] == 0.05
            and v1["alarm_pct"] == 1.2996
            and v1["fs_promo_per_episode"] == 0.1
            and v1["fs_promo_n_median"] == 65.0
            and _vf(res, "var_step", FS8)["alarm_pct"] == 1.2058
            and _vf(res, "var_step", BASE)["alarm_pct"] == 1.4862
            and _vf(res, "var_step", P35)["alarm_pct"] == 1.4862,
            f"FSR {r1['alarm_pct']} → FSC3 {v1['alarm_pct']}",
        ),
        (
            "var_step_3 — FS10 0.8536 → FSR 0.7975(fs 1.0 · n 40 · Q12 0.83) → FSC3 "
            "0.9438(오른 행 · fs 1.0 · n 65 · 대기 1.0) · FS 0.7826",
            _vf(res, "var_step_3", FS10)["alarm_pct"] == 0.8536
            and r3["alarm_pct"] == 0.7975
            and r3["fs_promo_n_median"] == 40.0
            and r3["fs_promo_q12_per_episode"] == 0.83
            and v3["alarm_pct"] == 0.9438
            and v3["fs_promo_per_episode"] == 1.0
            and v3["fs_promo_n_median"] == 65.0
            and v3["fs_streak_wait_per_episode"] == 1.0
            and _vf(res, "var_step_3", FS8)["alarm_pct"] == 0.7826,
            f"FSR {r3['alarm_pct']} → FSC3 {v3['alarm_pct']}",
        ),
        (
            "var_step_g700 — P 1.9848/2.4778 → FS10 1.9478/2.4944 → FSR 1.9083/2.45 → "
            "FSC3 1.8634/2.4389(fs 0.07 · n 77.5) · FS 1.8279 · det2 100.0",
            _vf(res, "var_step_g700", P35)["alarm_pct"] == 1.9848
            and _vf(res, "var_step_g700", P35)["late2_alarm_pct"] == 2.4778
            and _vf(res, "var_step_g700", FS10)["alarm_pct"] == 1.9478
            and rg["alarm_pct"] == 1.9083
            and vg["alarm_pct"] == 1.8634
            and vg["late2_alarm_pct"] == 2.4389
            and vg["fs_promo_per_episode"] == 0.07
            and vg["fs_promo_n_median"] == 77.5
            and _vf(res, "var_step_g700", FS8)["alarm_pct"] == 1.8279
            and vg["detect2_200_pct"] == 100.0,
            f"FSR {rg['alarm_pct']} → FSC3 {vg['alarm_pct']}/{vg['late2_alarm_pct']}",
        ),
        (
            "전체 33행 — FSC3 vs FSR 승 20 · 무 4 · 패 9 · 평균 FS10 1.6520 · FSR "
            "1.5815 → FSC3 1.5724 (FS 1.4721) · FSC3 vs FS10 26/4/3 · FSC vs FSR "
            "2/9/22",
            (w, t, lo) == (20, 4, 9)
            and (w10, t10, lo10) == (26, 4, 3)
            and _mean_alarm(res, FS10) == 1.652
            and _mean_alarm(res, FSR) == 1.5815
            and _mean_alarm(res, FSC3) == 1.5724
            and _mean_alarm(res, FS8) == 1.4721
            and _mean_alarm(res, FSC) == 1.6079
            and _mean_alarm(res, FSC1) == 1.6196
            and _mean_alarm(res, FSC65) == 1.5915
            and wf == 2
            and wd == 3,
            f"W/T/L {w}/{t}/{lo} · mean {_mean_alarm(res, FS10)} → "
            f"{_mean_alarm(res, FSR)} → {_mean_alarm(res, FSC3)} · FS "
            f"{_mean_alarm(res, FS8)}",
        ),
    ]
    return _pack(checks)


SECTIONS = (
    ("setup", "설정·상수·정책·결정론", setup_gate),
    ("calib", "교정 — Q 분포 · 문턱표 · 연속 확인 통과율", calib_gate),
    ("strength", "세기 스윕 — gap 700틱 · 1.0~3.0σ × 12정책", strength_gate),
    ("bnd", "큰 계단 경계 — gap 300~1,500틱 · 3.0σ × 9정책", boundary_gate),
    ("single", "단일 계단 — 2.0/2.5/3.0σ × 9정책", single_gate),
    ("revert", "되돌림 — 800틱 뒤 큰 계단이 원래대로 (2.0/3.0σ)", revert_gate),
    ("loop", "폐루프 — 9정책 × 8시나리오", loop_gate),
    ("varf", "동결 중 분산 드리프트 — 3시나리오 × 9정책", varfreeze_gate),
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
        "--json", required=True, help="fs_confirm.py --json 결과 경로"
    )
    ap.add_argument("--out", default=None)
    ap.add_argument("--txt", default=None)
    args = ap.parse_args()

    res = json.loads(Path(args.json).read_text(encoding="utf-8"))
    ev = evaluate(res)

    lines: list[str] = []
    lines.append("38편 게이트 — 동결 시작 문의 연속 확인(문턱을 넘은 체크 K회 연속)")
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
