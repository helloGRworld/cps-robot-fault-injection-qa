"""24편 게이트 — 온라인 공분산 재추정 · 오염 · 자기상관(프리화이트닝)을 한 화면에.

  · setup            — 환경 · 상수(χ²₄ 18.4668 · 중앙값 3.3567 · CUSUM k 5.4142) · AR(1) 검증 · 표본 · 결정론
  · online_cov       — 실험실 고정 임계값은 불일치에 폭발(S3 32.8 % · C3 10.6 %) ·
                       EWMA 공분산은 300틱 안에 수렴(trace 비 1.0) · 틱당 오탐 0.21 % ·
                       중앙값 비율 재적합으로 0.18~0.19 % (예산 0.10 % 의 ~1.9배, 32.8 % 대비 170배↓)
  · contamination    — 라벨 없는 학습 구간의 4σ 버스트 오염(0→9.5 %) · EWMA 원본은 공분산 2.42× 부풀고
                       임계값은 0.57× 로 내려가 검출 지연 7.5→20.1틱(마스킹) · 자기 게이트는 1.02× 유지
  · autocorr_fpr     — AR(1) φ 0→0.9: CHI2 는 명목 유지(틱당 0.10 %) · EWMA 1.6→83.3 % · CUSUM 1.5→95.8 % ·
                       프리화이트닝으로 8.8 % · 14.8 % 까지 내려가지만 φ̂ 추정오차(±0.02)가 남긴 꼬리 ·
                       접두 100→600틱이면 CUSUM 20.3→5.5 %
  · autocorr_delay   — 프리화이트닝은 분산 고장(×1.6)을 φ=0.9 에서도 91~97 % / 23~42틱에 잡지만
                       평균 이동(+2σ)은 19~37 % 로 눈먼다 · 같은 φ 로 임계값을 다시 잡은 원신호(RAW_CAL)는
                       평균 이동 97 % / 110틱, 분산 고장은 99 % / 62틱(느림) — 두 갈래를 함께 돌려야 한다

    python3 experiments/physical_ai/gate24.py --json reports/physical-ai-day24/run.json
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

sys.dont_write_bytecode = True

_ROOT = Path(__file__).resolve().parents[2]
try:  # 저장소 안에서 패키지로 불릴 때
    from experiments.physical_ai import online_residual_calib as W
except ImportError:  # 스크립트로 직접 실행할 때 — 저장소 루트를 sys.path 에 넣는다
    if str(_ROOT) not in sys.path:
        sys.path.insert(0, str(_ROOT))
    from experiments.physical_ai import online_residual_calib as W  # type: ignore

DET = ("CHI2", "EWMA", "CUSUM")
CONFIG_IDS = ("S0", "S1", "S2", "S3", "C1", "C2", "C3")
PHI_KEYS = ("0.00", "0.20", "0.40", "0.60", "0.75", "0.90")
PHI_D_KEYS = ("0.0", "0.3", "0.6", "0.9")
FAULTS = ("mean_step", "var_scale", "var_drift")


def _pack(checks: list[tuple[str, bool, Any]]) -> dict[str, Any]:
    passed = sum(1 for _, ok, _ in checks if ok)
    return {
        "passed": passed,
        "total": len(checks),
        "green": passed == len(checks),
        "checks": [{"label": l, "ok": bool(ok), "value": v} for l, ok, v in checks],
    }


# ═══════════════════════════════════════════════════════════════════════════
# A. 설정 · 결정론
# ═══════════════════════════════════════════════════════════════════════════
def setup_gate(res: dict[str, Any]) -> dict[str, Any]:
    env = res["env"]
    c = res["constants"]
    s = res["setup"]
    smp = res["samples"]
    det = res["determinism"]

    import numpy as np

    rng = np.random.default_rng(res["seeds"]["a"] + 13)
    A = W.mismatch_matrix("scale", 1.25)
    z = W.apply_mismatch(W.gen_ar1(rng, 64, W.T_A, W.PHI_A), A)
    oc = W.online_ewma_cov(z, W.BETA)
    re_fp = {
        "S1_first_d2_mean": round(float(oc["d2"][:, 0].mean()), 4),
        "S1_tr_100": round(float(oc["tr"][:, 99].mean()), 4),
    }
    det_ok = re_fp == det

    checks = [
        (
            "환경 — Linux x86_64 · CPython 3.12.x · numpy",
            env["machine"] == "x86_64"
            and env["python"].startswith("3.12.")
            and "Linux" in env["platform"],
            f"{env['platform']} · CPython {env['python']} · numpy {env['numpy']}",
        ),
        (
            "상수 — 4성분 · 실험실 sd [0.7 mm, 0.7 mm, 7 mm/s, 7 mm/s] · C_lab 고유값 [0.35,0.65,1.05,1.95] · "
            "χ²₄ 상위 0.1 % 18.4668 · 중앙값 3.3567 · CUSUM k 5.4142",
            c["D"] == 4
            and s["lab_sd_mm"] == [0.7, 0.7, 7.0, 7.0]
            and min(s["c_lab_eig"]) > 0.3
            and abs(c["chi2_q999"] - 18.46683) < 1e-4
            and abs(c["chi2_median"] - 3.356694) < 1e-4
            and abs(c["cusum_k"] - 5.4142) < 1e-3,
            f"D={c['D']} · sd {s['lab_sd_mm']} · eig min {min(s['c_lab_eig'])} · q999 {c['chi2_q999']}",
        ),
        (
            "AR(1) 생성기 — φ=0.6 에서 lag1 0.600 · lag2 0.361 (이론 0.60 · 0.36)",
            abs(s["ar1_check"]["lag1"] - 0.6) < 0.02
            and abs(s["ar1_check"]["lag2"] - 0.36) < 0.03,
            f"lag1 {s['ar1_check']['lag1']} · lag2 {s['ar1_check']['lag2']}",
        ),
        (
            "표본 — A 7설정×2000=14,000 · B 5×2000=10,000 · C 3000+6×2000=15,000 · D 4×(2000+1000+1500)=18,000 스트림(고정 시드)",
            smp["online_cov"] == 14000
            and smp["contamination"] == 10000
            and smp["autocorr_fpr"] == 15000
            and smp["autocorr_delay"] == 18000,
            smp,
        ),
        (
            "결정론 — 같은 씨드로 다시 굴린 64스트림 지문이 기록과 일치",
            det_ok,
            f"{re_fp} vs {det}",
        ),
    ]
    return _pack(checks)


# ═══════════════════════════════════════════════════════════════════════════
# B. 온라인 공분산 재추정
# ═══════════════════════════════════════════════════════════════════════════
def online_cov_gate(res: dict[str, Any]) -> dict[str, Any]:
    oc = res["online_cov"]
    f = {k: oc[k]["fixed_fpr_pct"] for k in CONFIG_IDS}
    e = {k: oc[k]["ewma_fpr_pct"] for k in CONFIG_IDS}
    rf = {k: oc[k]["refit_fpr_pct"] for k in CONFIG_IDS}
    tr = {k: oc[k]["trace_ratio"] for k in CONFIG_IDS}
    thr_r = {k: oc[k]["refit_thr_ratio"] for k in CONFIG_IDS}
    d2e = {k: oc[k]["ewma_d2_mean"] for k in CONFIG_IDS}

    checks = [
        (
            "실험실 일치(S0) — 고정 임계값 오탐 0.101 %(예산 0.1 %) · d² 평균 4.01",
            0.07 <= f["S0"] <= 0.15 and 3.9 <= oc["S0"]["fixed_d2_mean"] <= 4.1,
            f"FPR {f['S0']}% · d² {oc['S0']['fixed_d2_mean']}",
        ),
        (
            "스케일 불일치 — 고정 임계값 오탐 0.10→1.87→8.43→32.83 % (g 1→2), 단조 폭발",
            f["S0"] < f["S1"] < f["S2"] < f["S3"] and f["S3"] >= 25.0,
            [f["S0"], f["S1"], f["S2"], f["S3"]],
        ),
        (
            "상관 시어 불일치 — 고정 임계값 오탐 0.57→3.46→10.62 % (c 0.5→1.5), 단조 폭발",
            f["S0"] < f["C1"] < f["C2"] < f["C3"] and f["C3"] >= 8.0,
            [f["S0"], f["C1"], f["C2"], f["C3"]],
        ),
        (
            "EWMA 공분산 수렴 — 300·600·800틱 trace 비 0.97~1.03 (전 설정) · S3 는 100틱에 0.90(느린 출발)",
            all(
                0.97 <= tr[k][t] <= 1.03
                for k in CONFIG_IDS
                for t in ("300", "600", "800")
            )
            and tr["S3"]["100"] <= 0.93,
            f"S3 {tr['S3']} · C3 {tr['C3']} · S0 {tr['S0']}",
        ),
        (
            "EWMA 후 틱당 오탐 — 전 설정 0.21~0.22 %(예산의 2.1배) · d² 평균 4.21(추정기 자유도 ≈ 1/β)",
            max(e.values()) <= 0.30 and all(4.1 <= d2e[k] <= 4.3 for k in CONFIG_IDS),
            f"ewma FPR {[e[k] for k in CONFIG_IDS]} · d² {d2e['S3']}",
        ),
        (
            "중앙값 비율 임계값 재적합 — 전 설정 0.18~0.19 %(예산의 1.9배) · (M0.18<0.25) · S3 32.83→0.19 %(173배↓)",
            max(rf.values()) <= 0.25
            and all(1.0 <= thr_r[k] <= 1.08 for k in CONFIG_IDS)
            and f["S3"] / rf["S3"] >= 50.0,
            f"refit {[rf[k] for k in CONFIG_IDS]} · thr× {thr_r['S3']} · S3 {f['S3']}→{rf['S3']}",
        ),
    ]
    return _pack(checks)


# ═══════════════════════════════════════════════════════════════════════════
# C. 오염 민감도
# ═══════════════════════════════════════════════════════════════════════════
def contamination_gate(res: dict[str, Any]) -> dict[str, Any]:
    lv = res["contamination"]["levels"]
    keys = ("0.000", "0.010", "0.020", "0.050", "0.100")
    raw_tr = [lv[k]["RAW"]["trace_ratio"] for k in keys]
    gat_tr = [lv[k]["GATED"]["trace_ratio"] for k in keys]
    clean = lv["0.000"]
    r10 = lv["0.100"]["RAW"]
    g10 = lv["0.100"]["GATED"]
    realized = [lv[k]["realized_pct"] for k in keys]

    checks = [
        (
            "오염 점유율 — ε 0/1/2/5/10 % → 실측 0.00 / 1.00 / 2.01 / 4.90 / 9.51 % (버스트 길이 5틱)",
            all(abs(realized[i] - 100.0 * W.CONTAM_LEVELS[i]) <= 0.6 for i in range(5)),
            realized,
        ),
        (
            "오염 0(깨끗한 학습) — 양쪽 trace 1.00 · 분산 고장 100 %/7.5틱 · 평균 이동 83 %/83틱",
            abs(clean["RAW"]["trace_ratio"] - 1.0) <= 0.02
            and clean["RAW"]["var_det_pct"] >= 99.5
            and clean["RAW"]["var_delay"] <= 9.0
            and clean["RAW"]["mean_det_pct"] >= 80.0,
            f"RAW tr {clean['RAW']['trace_ratio']} · var {clean['RAW']['var_det_pct']}%/{clean['RAW']['var_delay']} · "
            f"mean {clean['RAW']['mean_det_pct']}%/{clean['RAW']['mean_delay']}",
        ),
        (
            "EWMA 원본 오염 팽창 — trace 1.00→1.15→1.30→1.73→2.42× (ε 0→9.5 %), 단조",
            all(raw_tr[i] < raw_tr[i + 1] for i in range(4))
            and r10["trace_ratio"] >= 2.0,
            raw_tr,
        ),
        (
            "자기 게이트 — 전 오염 수준에서 trace 0.99~1.02×(ε=10 % 에서 1.02 vs 원본 2.42)",
            max(gat_tr) <= 1.05 and g10["trace_ratio"] <= 1.05,
            gat_tr,
        ),
        (
            "마스킹 — ε=10 % EWMA 원본: 분산 고장 지연 7.5→20.1틱(2.7배) · 평균 이동 검출 83→66.8 %",
            r10["var_delay"] >= 2.0 * clean["RAW"]["var_delay"]
            and r10["mean_det_pct"] <= clean["RAW"]["mean_det_pct"] - 10.0,
            f"var delay {clean['RAW']['var_delay']}→{r10['var_delay']} · "
            f"mean det {clean['RAW']['mean_det_pct']}→{r10['mean_det_pct']}",
        ),
        (
            "임계값 역전과 게이트 이득 — 원본 thr×0.57(공분산 2.42× 와 상쇄되어 오탐은 0.57 % 로 조용) · "
            "게이트는 thr×1.14 · 분산 지연 10.9틱(원본 20.1틱)",
            r10["thr_ratio"] <= 0.70
            and g10["thr_ratio"] <= 1.20
            and g10["var_delay"] <= 12.0
            and g10["var_delay"] < r10["var_delay"],
            f"RAW thr×{r10['thr_ratio']} postFPR {r10['post_fpr_pct']}% · "
            f"GATED thr×{g10['thr_ratio']} var {g10['var_delay']}틱",
        ),
    ]
    return _pack(checks)


# ═══════════════════════════════════════════════════════════════════════════
# D. 자기상관 φ 의 명목 오탐
# ═══════════════════════════════════════════════════════════════════════════
def autocorr_fpr_gate(res: dict[str, Any]) -> dict[str, Any]:
    a = res["autocorr_fpr"]
    rows = a["rows"]
    thr = a["thresholds"]
    raw = {p: {d: rows[p]["RAW"][d]["episode_fpr_pct"] for d in DET} for p in PHI_KEYS}
    wht = {
        p: {d: rows[p]["WHITE"][d]["episode_fpr_pct"] for d in DET} for p in PHI_KEYS
    }
    tick_raw = [rows[p]["RAW"]["CHI2"]["tick_q999_pct"] for p in PHI_KEYS]
    tick_wht = [rows[p]["WHITE"]["CHI2"]["tick_q999_pct"] for p in PHI_KEYS]
    ps = a["prefix_sweep"]["0.9"]

    checks = [
        (
            "φ=0 캘리브레이션 임계값(에피소드 최대 통계량 99 % 분위) — CHI2 27.58 · EWMA 9.64 · CUSUM 36.65",
            abs(thr["CHI2"] - 27.578) < 0.5
            and abs(thr["EWMA"] - 9.638) < 0.3
            and abs(thr["CUSUM"] - 36.648) < 2.0
            and abs(a["cusum_k"] - 5.4142) < 1e-3,
            thr,
        ),
        (
            "φ̂ 추정(접두 200틱) — 전 φ 에서 편향 ≤ 0.01 · sd 0.016~0.035 (φ=0.9 에서 0.016)",
            all(
                abs(rows[p]["phi_hat_mean"] - float(p)) <= 0.01
                and 0.01 <= rows[p]["phi_hat_sd"] <= 0.04
                for p in PHI_KEYS
            ),
            {p: (rows[p]["phi_hat_mean"], rows[p]["phi_hat_sd"]) for p in PHI_KEYS},
        ),
        (
            "AR(1) 생성 확인 — 원신호 lag-1 0.20~0.90 그대로 · 프리화이트닝 후 lag-1 ≤ 0.01",
            all(abs(rows[p]["raw_lag1"] - float(p)) <= 0.01 for p in PHI_KEYS)
            and all(abs(rows[p]["white_lag1"]) <= 0.01 for p in PHI_KEYS),
            {p: (rows[p]["raw_lag1"], rows[p]["white_lag1"]) for p in PHI_KEYS},
        ),
        (
            "CHI2(순간 임계) — 에피소드 오탐 전 φ 에서 0.7~1.4 %(명목 1 %) — 한계분포는 φ 와 무관",
            all(0.5 <= raw[p]["CHI2"] <= 2.0 for p in PHI_KEYS),
            {p: raw[p]["CHI2"] for p in PHI_KEYS},
        ),
        (
            "CHI2 틱당 초과율(18.4668) — 원신호 0.099~0.107 % · 화이트닝 0.104~0.171 % (φ 추정오차만큼 꼬리)",
            all(0.09 <= tick_raw[i] <= 0.11 for i in range(len(PHI_KEYS)))
            and all(0.09 <= tick_wht[i] <= 0.18 for i in range(len(PHI_KEYS))),
            {"raw": tick_raw, "white": tick_wht},
        ),
        (
            "EWMA 원신호 — φ=0.2→0.9 에서 2.4→8.8→29.5→59.7→83.3 % (명목 1 %), 단조 폭발",
            raw["0.20"]["EWMA"]
            < raw["0.40"]["EWMA"]
            < raw["0.60"]["EWMA"]
            < raw["0.75"]["EWMA"]
            < raw["0.90"]["EWMA"]
            and raw["0.60"]["EWMA"] >= 25.0
            and raw["0.90"]["EWMA"] >= 75.0,
            {p: raw[p]["EWMA"] for p in PHI_KEYS},
        ),
        (
            "CUSUM 원신호 — φ=0.2→0.9 에서 2.8→12.1→41.9→78.1→95.8 %, 단조 폭발",
            raw["0.20"]["CUSUM"]
            < raw["0.40"]["CUSUM"]
            < raw["0.60"]["CUSUM"]
            < raw["0.75"]["CUSUM"]
            < raw["0.90"]["CUSUM"]
            and raw["0.60"]["CUSUM"] >= 35.0
            and raw["0.90"]["CUSUM"] >= 90.0,
            {p: raw[p]["CUSUM"] for p in PHI_KEYS},
        ),
        (
            "프리화이트닝 — φ=0.6 EWMA 29.5→2.1 % · CUSUM 41.9→3.2 % · φ=0.9 EWMA 83.3→8.8 % · CUSUM 95.8→14.8 % "
            "(큰 폭으로 줄지만 명목 1 % 까지는 못 돌아온다)",
            wht["0.60"]["EWMA"] <= 3.0
            and wht["0.60"]["CUSUM"] <= 5.0
            and wht["0.90"]["EWMA"] <= 10.0
            and wht["0.90"]["CUSUM"] <= 16.0
            and wht["0.90"]["CUSUM"] < raw["0.90"]["CUSUM"] / 5.0,
            f"φ=0.6 {wht['0.60']} · φ=0.9 {wht['0.90']}",
        ),
        (
            "접두 길이 스윕(φ=0.9) — 100→200→400→600틱에서 CUSUM 20.3→13.2→7.4→5.5 % · EWMA 13.6→7.7→4.2→3.3 % · "
            "CHI2 4.9→2.8→2.1→2.0 %, 세 검출기 모두 단조 감소",
            all(
                ps["100"]["episode_fpr_pct"][d]
                > ps["200"]["episode_fpr_pct"][d]
                > ps["400"]["episode_fpr_pct"][d]
                > ps["600"]["episode_fpr_pct"][d]
                for d in DET
            )
            and ps["600"]["episode_fpr_pct"]["CUSUM"] <= 6.0
            and ps["600"]["episode_fpr_pct"]["EWMA"] <= 3.5,
            {pl: ps[pl]["episode_fpr_pct"] for pl in ("100", "200", "400", "600")},
        ),
    ]
    return _pack(checks)


# ═══════════════════════════════════════════════════════════════════════════
# E. 자기상관 φ 의 탐지 지연 — RAW · WHITE · RAW_CAL
# ═══════════════════════════════════════════════════════════════════════════
def autocorr_delay_gate(res: dict[str, Any]) -> dict[str, Any]:
    a = res["autocorr_delay"]
    rows = a["rows"]

    def g(phi: str, fault: str, treat: str, det: str, key: str) -> float:
        return float(rows[phi][fault][treat][det][key])

    # φ=0 — RAW 와 WHITE 가 같은가
    id_ok = True
    id_max = 0.0
    for fault in FAULTS:
        for det in DET:
            dd = abs(
                g("0.0", fault, "RAW", det, "det_pct")
                - g("0.0", fault, "WHITE", det, "det_pct")
            )
            dl = abs(
                g("0.0", fault, "RAW", det, "delay")
                - g("0.0", fault, "WHITE", det, "delay")
            )
            id_max = max(id_max, dd, dl)
            if dd > 1.5 or dl > 3.0:
                id_ok = False

    fpr_ok = all(
        0.1 <= a["raw_cal_fpr"][phi][det] <= 2.5 for phi in PHI_D_KEYS for det in DET
    )

    checks = [
        (
            "φ=0 — RAW 와 WHITE 가 사실상 같다(검출률 차 ≤ 1.5 pp · 지연 차 ≤ 3틱 — CHI2 평균 이동만 추정오차로 2.4틱)",
            id_ok,
            f"max diff {id_max}",
        ),
        (
            "φ=0.9 평균 이동(+2σ) — WHITE CUSUM 19.0 % 로 눈먼다 · RAW_CAL CUSUM 97.3 %/110틱 · "
            "RAW CUSUM 은 선알람 81.2 %(오탐 폭발)로 오히려 19.4 %",
            g("0.9", "mean_step", "WHITE", "CUSUM", "det_pct") <= 30.0
            and g("0.9", "mean_step", "RAW_CAL", "CUSUM", "det_pct") >= 90.0
            and g("0.9", "mean_step", "RAW_CAL", "CUSUM", "delay") <= 130.0
            and g("0.9", "mean_step", "RAW", "CUSUM", "pre_alarm_pct") >= 75.0
            and g("0.9", "mean_step", "RAW", "CUSUM", "det_pct") <= 30.0,
            f"WHITE {g('0.9', 'mean_step', 'WHITE', 'CUSUM', 'det_pct')}% · "
            f"RAW_CAL {g('0.9', 'mean_step', 'RAW_CAL', 'CUSUM', 'det_pct')}%/{g('0.9', 'mean_step', 'RAW_CAL', 'CUSUM', 'delay')} · "
            f"RAW {g('0.9', 'mean_step', 'RAW', 'CUSUM', 'det_pct')}% pre {g('0.9', 'mean_step', 'RAW', 'CUSUM', 'pre_alarm_pct')}%",
        ),
        (
            "φ=0.6 평균 이동 — WHITE EWMA 20.4 % · CUSUM 55.8 % vs RAW_CAL EWMA 95.9 % · CUSUM 98.9 %/34틱",
            g("0.6", "mean_step", "WHITE", "EWMA", "det_pct") <= 30.0
            and g("0.6", "mean_step", "RAW_CAL", "EWMA", "det_pct") >= 90.0
            and g("0.6", "mean_step", "RAW_CAL", "CUSUM", "det_pct") >= 95.0
            and g("0.6", "mean_step", "RAW_CAL", "CUSUM", "delay") <= 40.0,
            f"WHITE {g('0.6', 'mean_step', 'WHITE', 'EWMA', 'det_pct')}/{g('0.6', 'mean_step', 'WHITE', 'CUSUM', 'det_pct')} vs "
            f"RAW_CAL {g('0.6', 'mean_step', 'RAW_CAL', 'EWMA', 'det_pct')}/{g('0.6', 'mean_step', 'RAW_CAL', 'CUSUM', 'det_pct')}",
        ),
        (
            "φ=0.9 분산 확대(×1.6) — WHITE CHI2 96.8 %/42틱(RAW 88틱) · EWMA 95.0 %/23틱 · CUSUM 90.9 %/34틱",
            g("0.9", "var_scale", "WHITE", "CHI2", "det_pct") >= 95.0
            and g("0.9", "var_scale", "WHITE", "CHI2", "delay") <= 50.0
            and g("0.9", "var_scale", "WHITE", "EWMA", "det_pct") >= 90.0
            and g("0.9", "var_scale", "WHITE", "EWMA", "delay") <= 30.0
            and g("0.9", "var_scale", "WHITE", "CUSUM", "det_pct") >= 90.0
            and g("0.9", "var_scale", "WHITE", "CUSUM", "delay") <= 40.0
            and g("0.9", "var_scale", "WHITE", "CHI2", "delay")
            < g("0.9", "var_scale", "RAW", "CHI2", "delay"),
            f"WHITE {g('0.9', 'var_scale', 'WHITE', 'CHI2', 'det_pct')}/{g('0.9', 'var_scale', 'WHITE', 'CHI2', 'delay')} · "
            f"EWMA {g('0.9', 'var_scale', 'WHITE', 'EWMA', 'det_pct')}/{g('0.9', 'var_scale', 'WHITE', 'EWMA', 'delay')} · "
            f"CUSUM {g('0.9', 'var_scale', 'WHITE', 'CUSUM', 'det_pct')}/{g('0.9', 'var_scale', 'WHITE', 'CUSUM', 'delay')}",
        ),
        (
            "φ=0.9 분산 확대에서 RAW 누적 검출기는 무력 — CUSUM 19.4 %/245틱(선알람 81.2 %) · EWMA 41.3 %/183틱(선알람 59.1 %)",
            g("0.9", "var_scale", "RAW", "CUSUM", "det_pct") <= 30.0
            and g("0.9", "var_scale", "RAW", "EWMA", "det_pct") <= 50.0
            and g("0.9", "var_scale", "RAW", "EWMA", "pre_alarm_pct") >= 50.0,
            f"RAW CUSUM {g('0.9', 'var_scale', 'RAW', 'CUSUM', 'det_pct')}% pre {g('0.9', 'var_scale', 'RAW', 'CUSUM', 'pre_alarm_pct')}% · "
            f"EWMA {g('0.9', 'var_scale', 'RAW', 'EWMA', 'det_pct')}% pre {g('0.9', 'var_scale', 'RAW', 'EWMA', 'pre_alarm_pct')}%",
        ),
        (
            "φ=0.9 점진 확대 — WHITE CUSUM 90.9 %/97.6틱 vs RAW CUSUM 19.4 %/254틱 · RAW_CAL 98.7 %/148.6틱",
            g("0.9", "var_drift", "WHITE", "CUSUM", "det_pct") >= 90.0
            and g("0.9", "var_drift", "WHITE", "CUSUM", "delay") <= 110.0
            and g("0.9", "var_drift", "RAW", "CUSUM", "det_pct") <= 30.0,
            f"WHITE {g('0.9', 'var_drift', 'WHITE', 'CUSUM', 'det_pct')}/{g('0.9', 'var_drift', 'WHITE', 'CUSUM', 'delay')} · "
            f"RAW {g('0.9', 'var_drift', 'RAW', 'CUSUM', 'det_pct')}/{g('0.9', 'var_drift', 'RAW', 'CUSUM', 'delay')} · "
            f"RAW_CAL {g('0.9', 'var_drift', 'RAW_CAL', 'CUSUM', 'det_pct')}/{g('0.9', 'var_drift', 'RAW_CAL', 'CUSUM', 'delay')}",
        ),
        (
            "RAW_CAL(같은 φ 로 임계값 재적합) — 정상 오탐 전 φ·검출기 0.2~2.1 % · CUSUM 임계값 37.1→269.0(φ=0.9, 7.3배)",
            fpr_ok
            and a["raw_cal_thresholds"]["0.9"]["CUSUM"] >= 250.0
            and a["raw_cal_thresholds"]["0.0"]["CUSUM"] <= 40.0,
            {
                "fpr": a["raw_cal_fpr"],
                "cusum_thr": {
                    p: a["raw_cal_thresholds"][p]["CUSUM"] for p in PHI_D_KEYS
                },
            },
        ),
        (
            "φ=0.9 에서 두 갈래가 다르다 — RAW_CAL 은 분산 확대를 잡지만 느리고(CUSUM 99.0 %/61.8틱 vs WHITE 90.9 %/34.0틱 · "
            "EWMA 96.8 %/80.4틱 vs WHITE 95.0 %/23.3틱) 평균 이동은 RAW_CAL 만 잡는다",
            g("0.9", "var_scale", "RAW_CAL", "EWMA", "delay")
            >= g("0.9", "var_scale", "WHITE", "EWMA", "delay") + 15.0
            and g("0.9", "var_scale", "RAW_CAL", "CUSUM", "det_pct") >= 95.0
            and g("0.9", "mean_step", "RAW_CAL", "CUSUM", "det_pct") >= 90.0
            and g("0.9", "mean_step", "WHITE", "CUSUM", "det_pct") <= 30.0,
            f"var EWMA delay RAW_CAL {g('0.9', 'var_scale', 'RAW_CAL', 'EWMA', 'delay')} vs "
            f"WHITE {g('0.9', 'var_scale', 'WHITE', 'EWMA', 'delay')} · "
            f"mean CUSUM RAW_CAL {g('0.9', 'mean_step', 'RAW_CAL', 'CUSUM', 'det_pct')} vs "
            f"WHITE {g('0.9', 'mean_step', 'WHITE', 'CUSUM', 'det_pct')}",
        ),
        (
            "선알람 폭발(φ=0.9) — RAW EWMA/CUSUM 선알람 59.1 / 81.2 % → WHITE 5.0 / 9.3 % · RAW_CAL 1.0 / 1.3 %",
            g("0.9", "var_scale", "RAW", "EWMA", "pre_alarm_pct") >= 50.0
            and g("0.9", "var_scale", "RAW", "CUSUM", "pre_alarm_pct") >= 75.0
            and g("0.9", "var_scale", "WHITE", "EWMA", "pre_alarm_pct") <= 8.0
            and g("0.9", "var_scale", "WHITE", "CUSUM", "pre_alarm_pct") <= 12.0
            and g("0.9", "var_scale", "RAW_CAL", "EWMA", "pre_alarm_pct") <= 5.0,
            f"var_scale pre: RAW {g('0.9', 'var_scale', 'RAW', 'EWMA', 'pre_alarm_pct')}/"
            f"{g('0.9', 'var_scale', 'RAW', 'CUSUM', 'pre_alarm_pct')} · "
            f"WHITE {g('0.9', 'var_scale', 'WHITE', 'EWMA', 'pre_alarm_pct')}/"
            f"{g('0.9', 'var_scale', 'WHITE', 'CUSUM', 'pre_alarm_pct')}",
        ),
    ]
    return _pack(checks)


SECTIONS = (
    ("setup", "설정·결정론", setup_gate),
    ("online_cov", "온라인 공분산 재추정", online_cov_gate),
    ("contamination", "오염 민감도", contamination_gate),
    ("autocorr_fpr", "자기상관 명목 오탐", autocorr_fpr_gate),
    ("autocorr_delay", "자기상관 탐지 지연", autocorr_delay_gate),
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
        "--json", required=True, help="online_residual_calib.py --json 결과 경로"
    )
    ap.add_argument("--out", default=None)
    ap.add_argument("--txt", default=None)
    args = ap.parse_args()

    res = json.loads(Path(args.json).read_text(encoding="utf-8"))
    ev = evaluate(res)

    lines: list[str] = []
    lines.append("24편 게이트 — 온라인 잔차 공분산·자기상관(프리화이트닝)")
    lines.append(
        f"종합: {ev['passed']}/{ev['total']} · {'GREEN' if ev['green'] else 'RED'}"
    )
    for key, label, _ in SECTIONS:
        s = ev["sections"][key]
        lines.append("")
        lines.append(
            f"[{key}] {label} — {s['passed']}/{s['total']} {'GREEN' if s['green'] else 'RED'}"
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
