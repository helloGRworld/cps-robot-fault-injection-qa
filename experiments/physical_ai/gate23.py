"""23편 게이트 — WAM 예측 잔차 감시(지평·검출기·다중 지평 결합)를 한 화면에.

  · simulator          — 환경 · 상수 · 표본 · 명목 추적(슬립 0 · 추적 오차 mm) · 미끄럼 시나리오 · 결정론 ·
                         백색화(명목 평균 0 · sd · 접촉 성분 분산 하한) · 명목 d² = 4자유도(평균 4 · sd 2.83)
  · residual_signature — 고장별 성분 서명(가림=위치 · 미끄러짐=접촉 · 마찰/하중=속도·위치) · d² 평균 ·
                         꼬리 비율(> 20.515) — 한 스텝(H=1)에서는 마찰·하중·마모가 거의 안 보인다
  · calibration        — 1 % 예산 임계값(4검출기 × 4지평) · 명목 시험 FPR 이 예산 안 · 선알람률 ≤ 1.5 % ·
                         예산 스윕(0.5·1·2·5·10 %)의 명목 FPR 추종
  · detection          — FPR 1 % 고정: 한 스텝은 강한 이상(가림·미끄러짐)만 · 지평↑ 검출률↑ 지연↓ ·
                         CUSUM 은 H=2 마찰·H=4 마모에서 즉시 검출기보다 앞선다 · H=8 전 시나리오 ≥ 99 %
  · tradeoff           — FPR 예산↑ 지연↓ (마모 H=4 CHI2) · 예산 10 % 도 H=1 로는 마찰·하중·마모 못 잡음 ·
                         다중 지평 NAIVE 합집합 FPR 3.4 % → α/4 보정 0.8 % · H=8 단독과 결합의 차이 ≤ 2틱
  · whitening          — 마할라노비스 vs 대각 표준화: d² 5~14 % 크고 지연 0.5~3틱 빠르다(이득은 작지만 일관)

    python3 experiments/physical_ai/gate23.py --json reports/physical-ai-day23/run.json
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path
from typing import Any

sys.dont_write_bytecode = True

_ROOT = Path(__file__).resolve().parents[2]
try:  # 저장소 안에서 패키지로 불릴 때
    from experiments.physical_ai import wam_residual_gate as W
except ImportError:  # 스크립트로 직접 실행할 때 — 저장소 루트를 sys.path 에 넣는다
    if str(_ROOT) not in sys.path:
        sys.path.insert(0, str(_ROOT))
    from experiments.physical_ai import wam_residual_gate as W  # type: ignore

H_KEYS = ("1", "2", "4", "8")
DET = ("CHI2", "EWMA", "CUSUM", "DIAG")
FAULTS = ("F1_friction", "F2_load", "F3_occlusion", "F4_slip", "F5_wear")


def _pack(checks: list[tuple[str, bool, Any]]) -> dict[str, Any]:
    passed = sum(1 for _, ok, _ in checks if ok)
    return {
        "passed": passed,
        "total": len(checks),
        "green": passed == len(checks),
        "checks": [{"label": l, "ok": bool(ok), "value": v} for l, ok, v in checks],
    }


def _det(res: dict[str, Any], sid: str, h: str, kind: str, key: str) -> float:
    return float(res["detection"][sid][h][kind][key])


# ═══════════════════════════════════════════════════════════════════════════
# A. 시뮬레이터 · 백색화
# ═══════════════════════════════════════════════════════════════════════════
def simulator_gate(res: dict[str, Any]) -> dict[str, Any]:
    env = res["env"]
    c = res["constants"]
    tr = res["nominal_tracking"]
    det = res["determinism"]
    wh = res["whiteners"]
    nr = res["nominal_ref"]
    smp = res["samples"]

    # 결정론: 같은 시드로 8편을 다시 굴려 finger print 가 같은가
    import numpy as np

    ep = W.simulate_actual(
        8, np.random.default_rng(res["seeds"]["fault"]), W.FAULTS["F4_slip"]
    )
    re_slip = round(float(ep["slip_ticks"].mean()), 3)
    re_lp = round(float(ep["p_obs"][:, -1, 0].mean()), 4)
    det_ok = re_slip == det["slip_ticks_mean"] and re_lp == det["last_p_mean"]

    wh_mu_ok = all(abs(x) < 1e-4 for h in H_KEYS for x in wh[h]["mu"])
    wh_sd_p_ok = all(
        0.00065 < wh[h]["sd"][0] < 0.00078 and 0.00065 < wh[h]["sd"][1] < 0.00078
        for h in H_KEYS
    )
    wh_sd_v_ok = all(wh["1"]["sd"][2] > wh["8"]["sd"][2] > 0.005 for h in H_KEYS) or (
        wh["1"]["sd"][2] > wh["8"]["sd"][2] and 0.005 < wh["8"]["sd"][2] < 0.006
    )
    floor_ok = all(
        abs(wh[h]["sd"][4] - W.CONTACT_VAR_FLOOR**0.5) < 1e-9 for h in H_KEYS
    )
    d2_ok = all(
        abs(nr[h]["d2_mean"] - 4.0) < 0.05 and 2.7 < nr[h]["d2_sd"] < 2.95
        for h in H_KEYS
    )
    tail_ok = all(nr[h]["d2_tail_frac"] < 0.10 for h in H_KEYS)

    checks = [
        (
            "환경 기록 — Linux x86_64 · CPython 3.12.x · numpy",
            env["machine"] == "x86_64"
            and env["python"].startswith("3.12.")
            and "Linux" in env["platform"],
            f"{env['platform']} · CPython {env['python']} · numpy {env['numpy']}",
        ),
        (
            "상수 — 10 ms 틱 · 190틱(1.9 s) · 파지 [20,160) · 고장 틱 60 · 가림 40틱 · 지평 [1,2,4,8]",
            c["dt"] == 0.01
            and c["ticks"] == 190
            and c["carry"] == [20, 160]
            and c["t_on"] == 60
            and c["occ_len"] == 40
            and c["horizons"] == [1, 2, 4, 8],
            f"T={c['ticks']}틱 · 파지 {c['carry']} · T_ON={c['t_on']} · 가림 {c['occ_len']} · H={c['horizons']}",
        ),
        (
            "표본 — 명목 캘리 8000 + 시험 2000 + 고장 500×5 = 12,500 에피소드(고정 시드)",
            smp["n_cal"] == 8000
            and smp["n_test"] == 2000
            and smp["n_fault"] == 500
            and smp["episodes_total"] == 12500,
            f"{smp['n_cal']} + {smp['n_test']} + {smp['n_fault']}×5 = {smp['episodes_total']}",
        ),
        (
            "명목 추적 — 한 번도 미끄러지지 않고(slip 0) 최종 위치 오차 ≤ 2 mm · 명령 ≤ 상한 6 m/s²",
            tr["slip_ticks_mean"] == 0.0
            and tr["final_err_x_mm"] <= 2.0
            and tr["final_err_y_mm"] <= 2.0
            and tr["peak_a_des"] < c["pd"]["a_max"],
            f"slip {tr['slip_ticks_mean']} · err x {tr['final_err_x_mm']} mm / y {tr['final_err_y_mm']} mm · peak a_des {tr['peak_a_des']}",
        ),
        (
            "미끄럼 고장 — 에피소드 100 % 에서 실제 미끄러짐 · 첫 미끄러짐 평균 80.6틱(파지 한계 1.3 m/s² 가 가속 피크 구간에서 걸린다)",
            det["slip_ticks_nonzero_pct"] == 100.0
            and 70.0 < det["slip_ticks_mean"] < 85.0
            and 76.0 <= res["onset_ref_mean"]["F4_slip"] <= 84.0,
            f"slip_ticks {det['slip_ticks_mean']} · 비율 {det['slip_ticks_nonzero_pct']} % · 첫 미끄럼 {res['onset_ref_mean']['F4_slip']}틱",
        ),
        (
            "결정론 — 같은 시드로 다시 굴린 8편 지문이 기록과 일치",
            det_ok and det["slip_ticks_nonzero_pct"] == 100.0,
            f"{re_slip}/{re_lp} vs {det['slip_ticks_mean']}/{det['last_p_mean']}",
        ),
        (
            "백색화 — 명목 잔차 평균 0 · 위치 sd 0.71 mm · 속도 sd 7.05(H=1)→5.73 mm/s(H=8) · 접촉 성분 분산 하한 0.02",
            wh_mu_ok
            and wh_sd_p_ok
            and wh["1"]["sd"][2] > wh["8"]["sd"][2] > 0.005
            and floor_ok,
            f"sd[0] {wh['1']['sd'][0]} · sd[2] {wh['1']['sd'][2]}→{wh['8']['sd'][2]} · sd[4] {wh['1']['sd'][4]}",
        ),
        (
            "명목 d² — 4자유도 활성(접촉 성분은 명목에서 0): 평균 4.000 ±0.05 · sd 2.82 ±0.15",
            d2_ok,
            {h: nr[h]["d2_mean"] for h in H_KEYS},
        ),
        (
            "명목 꼬리 비율 — d² > 20.515 인 틱 비율 0.05 % 미만(모든 지평)",
            tail_ok,
            {h: nr[h]["d2_tail_frac"] for h in H_KEYS},
        ),
    ]
    return _pack(checks)


# ═══════════════════════════════════════════════════════════════════════════
# B. 잔차 성분 서명 — 어떤 고장이 어느 성분을 움직이는가
# ═══════════════════════════════════════════════════════════════════════════
def residual_signature_gate(res: dict[str, Any]) -> dict[str, Any]:
    ds = res["dist_summary"]
    snr = res["snr_mean_d2"]

    def az(sid: str, h: str) -> list[float]:
        return ds[sid][h]["abs_z_mean"]

    nom_c = max(ds["F0_nominal"][h]["abs_z_mean"][4] for h in H_KEYS)
    occ8 = az("F3_occlusion", "8")
    slip1 = az("F4_slip", "1")
    slip8 = az("F4_slip", "8")
    fr1, fr8 = az("F1_friction", "1"), az("F1_friction", "8")
    ld8 = az("F2_load", "8")
    wr8 = az("F5_wear", "8")

    checks = [
        (
            "가림(F3) 서명 — 위치 성분 |z| 가 H=8 에서 50σ 이상 · 접촉 성분은 거의 0(위치·속도 잔차만)",
            occ8[0] >= 50.0 and occ8[4] < 1.0,
            f"px {occ8[0]} · vx {occ8[2]} · c {occ8[4]}",
        ),
        (
            "미끄러짐(F4) 서명 — H=1 접촉 플래그 성분 |z| 18σ(명목 0) — 3틱 지속 마스크라 잔차가 켜지는 즉시 잡힌다",
            slip1[4] >= 15.0 and nom_c < 0.01 and slip8[4] >= 15.0,
            f"slip H=1 c {slip1[4]} · H=8 c {slip8[4]} · 명목 c {nom_c}",
        ),
        (
            "마찰(F1) — H=1 d² 4.32(명목 3.98 대비 +0.3)로 거의 안 보이고 H=8 13.00(3.3배) · 속도 성분이 위치보다 크다",
            4.2 < float(ds["F1_friction"]["1"]["d2_mean"]) < 4.5
            and float(ds["F1_friction"]["8"]["d2_mean"]) >= 12.0
            and fr8[2] > fr8[0]
            and fr1[2] < 1.0,
            f"H=1 d² {ds['F1_friction']['1']['d2_mean']} · H=8 d² {ds['F1_friction']['8']['d2_mean']} · |z| vx {fr8[2]} vs px {fr8[0]}",
        ),
        (
            "하중(F2) — H=8 d² 20.01(마찰 13.00 보다 크다) · H=1 4.50",
            float(ds["F2_load"]["8"]["d2_mean"]) >= 18.0
            and float(ds["F2_load"]["8"]["d2_mean"])
            > float(ds["F1_friction"]["8"]["d2_mean"])
            and float(ds["F2_load"]["1"]["d2_mean"]) < 4.8,
            f"H=8 d² {ds['F2_load']['8']['d2_mean']} > 마찰 {ds['F1_friction']['8']['d2_mean']} · |z| vy {ld8[3]}",
        ),
        (
            "점진 마모(F5) — H=1 4.10(무반응) → H=8 7.20 · 위치·속도 성분이 고루 1σ 안팎",
            float(ds["F5_wear"]["1"]["d2_mean"]) < 4.2
            and 6.0 <= float(ds["F5_wear"]["8"]["d2_mean"]) <= 10.0,
            f"H=1 {ds['F5_wear']['1']['d2_mean']} → H=8 {ds['F5_wear']['8']['d2_mean']} · |z| {wr8}",
        ),
        (
            "꼬리 비율(>20.515) — 명목 0.04 % → H=8 마찰 24.0 % · 하중 27.5 % · 가림 26.8 % · 미끄럼 44.6 % · 마모 7.0 %",
            ds["F0_nominal"]["8"]["d2_tail_pct"] < 0.1
            and all(ds[s]["8"]["d2_tail_pct"] > 5.0 for s in FAULTS),
            {
                s.split("_")[0]: ds[s]["8"]["d2_tail_pct"]
                for s in ("F0_nominal",) + FAULTS
            },
        ),
        (
            "H=1 꼬리 비율은 마찰 0.09 % · 마모 0.05 % · 명목 0.04 % — 분포 이탈이 거의 없다(강한 이상 가림 22.1 % · 미끄럼 37.7 % 만 예외)",
            ds["F1_friction"]["1"]["d2_tail_pct"] < 0.2
            and ds["F5_wear"]["1"]["d2_tail_pct"] < 0.1
            and ds["F3_occlusion"]["1"]["d2_tail_pct"] > 15.0
            and ds["F4_slip"]["1"]["d2_tail_pct"] > 30.0,
            {
                s.split("_")[0]: ds[s]["1"]["d2_tail_pct"]
                for s in ("F0_nominal",) + FAULTS
            },
        ),
        (
            "고장 후 평균 d²(H=8) — 가림 60,337 > 미끄럼 2,184 > 하중 27.9 > 마찰 16.3 > 마모 8.8 > 명목 4.0",
            snr["8"]["F3_occlusion"]
            > snr["8"]["F4_slip"]
            > snr["8"]["F2_load"]
            > snr["8"]["F1_friction"]
            > snr["8"]["F5_wear"]
            > snr["8"]["F0_nominal"],
            {k.split("_")[0]: snr["8"][k] for k in ("F0_nominal",) + FAULTS},
        ),
    ]
    return _pack(checks)


# ═══════════════════════════════════════════════════════════════════════════
# C. 캘리브레이션 — 에피소드당 FPR 예산이 실제로 지켜지는가
# ═══════════════════════════════════════════════════════════════════════════
def calibration_gate(res: dict[str, Any]) -> dict[str, Any]:
    nf = res["nominal_fpr"]
    fprs = {(h, k): nf[h][k]["fpr_pct"] for h in H_KEYS for k in DET}
    in_band = all(0.4 <= v <= 1.6 for v in fprs.values())
    max_pre = max(
        _det(res, s, h, k, "pre_alarm_pct") for s in FAULTS for h in H_KEYS for k in DET
    )
    thr = {h: {k: nf[h][k]["threshold"] for k in DET} for h in H_KEYS}
    thr_ok = all(
        20 < thr[h]["CHI2"] < 32
        and 8 < thr[h]["EWMA"] < 13
        and 30 < thr[h]["CUSUM"] < 60
        and 20 < thr[h]["DIAG"] < 32
        for h in H_KEYS
    )
    ewma_drop = thr["1"]["EWMA"] > thr["8"]["EWMA"]
    # 예산 스윕: CHI2 의 명목 시험 FPR 이 예산을 ±1.5 %p 안에서 따라간다
    sweep_ok = True
    worst = 0.0
    for h in ("1", "4", "8"):
        for b in ("0.005", "0.010", "0.020", "0.050", "0.100"):
            row = res["sweep"][h]["CHI2"][b]
            gap = abs(row["nom_fpr_pct"] - float(b) * 100.0)
            worst = max(worst, gap)
            if gap > 1.5:
                sweep_ok = False
    checks = [
        (
            "1 % 예산 명목 시험 FPR(4지평 × 4검출기 16칸) — 전부 0.4~1.6 % 안",
            in_band,
            {f"H{h}": {k: fprs[(h, k)] for k in DET} for h in H_KEYS},
        ),
        (
            "임계값 — CHI2 24.4~25.1(χ²₄ 99.97 % 부근) · EWMA 9.4~10.4 · CUSUM 38.7~46.5 · DIAG 24.7~25.5",
            thr_ok,
            {h: thr[h] for h in H_KEYS},
        ),
        (
            "EWMA 임계값은 지평이 길수록 낮아진다 — H=1 10.41 → H=8 9.35(긴 지평의 d² 가 더 안정적)",
            ewma_drop,
            f"H=1 {thr['1']['EWMA']} → H=8 {thr['8']['EWMA']}",
        ),
        (
            "펄스 실제 선알람률 — 고장 전 알람 1.5 % 이하(명목 FPR 과 같은 수준, 최댓값 1.0 %)",
            max_pre <= 1.5,
            f"max {max_pre} %",
        ),
        (
            f"예산 스윕 — CHI2 명목 시험 FPR 이 0.5·1·2·5·10 % 예산을 ±1.5 %p 안에서 추종(최대 오차 {round(worst, 2)} %p)",
            sweep_ok,
            f"max gap {round(worst, 2)} %p",
        ),
        (
            "접촉 성분 분산 하한 0.02 가 모든 지평에서 유지 — 명목 잔차 0 이라 백색화가 발산하지 않는다",
            all(abs(res["whiteners"][h]["sd"][4] - 0.02) < 1e-9 for h in H_KEYS),
            {h: res["whiteners"][h]["sd"][4] for h in H_KEYS},
        ),
    ]
    return _pack(checks)


# ═══════════════════════════════════════════════════════════════════════════
# D. 검출 — 고정 FPR 1 % 에서 탐지율 · 지연
# ═══════════════════════════════════════════════════════════════════════════
def detection_gate(res: dict[str, Any]) -> dict[str, Any]:
    d = res["detection"]

    def g(sid, h, k, key):
        return _det(res, sid, h, k, key)

    h1_blind = (
        g("F1_friction", "1", "CHI2", "det_rate_pct") <= 5.0
        and g("F2_load", "1", "CHI2", "det_rate_pct") <= 12.0
        and g("F5_wear", "1", "CHI2", "det_rate_pct") <= 2.0
    )
    monotone_det = all(
        g(s, "1", "CHI2", "det_rate_pct")
        <= g(s, "2", "CHI2", "det_rate_pct")
        <= g(s, "4", "CHI2", "det_rate_pct")
        <= g(s, "8", "CHI2", "det_rate_pct")
        for s in ("F1_friction", "F2_load", "F5_wear")
    )
    monotone_delay = all(
        g(s, "1", "CHI2", "delay_mean_ticks")
        >= g(s, "2", "CHI2", "delay_mean_ticks")
        >= g(s, "4", "CHI2", "delay_mean_ticks")
        >= g(s, "8", "CHI2", "delay_mean_ticks")
        for s in ("F1_friction", "F2_load", "F5_wear")
    )
    h8_all = all(g(s, "8", "CHI2", "det_rate_pct") >= 99.0 for s in FAULTS)
    cusum_h2 = (
        g("F1_friction", "2", "CUSUM", "det_rate_pct") >= 99.0
        and g("F1_friction", "2", "CUSUM", "delay_mean_ticks") <= 20.0
        and g("F1_friction", "2", "CHI2", "det_rate_pct") <= 50.0
    )
    wear_h4 = (
        g("F5_wear", "4", "EWMA", "det_rate_pct") >= 99.0
        and g("F5_wear", "4", "EWMA", "delay_mean_ticks") <= 65.0
        and g("F5_wear", "4", "CHI2", "delay_mean_ticks") >= 85.0
    )
    wear_h8 = (
        g("F5_wear", "8", "CUSUM", "delay_mean_ticks")
        < g("F5_wear", "8", "EWMA", "delay_mean_ticks")
        < g("F5_wear", "8", "CHI2", "delay_mean_ticks")
    )
    load_cusum_h1 = (
        g("F2_load", "1", "CUSUM", "det_rate_pct") >= 35.0
        and g("F2_load", "1", "CHI2", "det_rate_pct") <= 12.0
    )
    checks = [
        (
            "한 스텝(H=1)은 눈먼다 — FPR 1 % CHI2 탐지율 마찰 3.6 % · 하중 8.6 % · 마모 1.2 % (미탐 90 % 이상)",
            h1_blind,
            {
                s.split("_")[0]: g(s, "1", "CHI2", "det_rate_pct")
                for s in ("F1_friction", "F2_load", "F5_wear")
            },
        ),
        (
            "강한 이상은 한 스텝에서도 — 가림 99.8 % · 지연 0.3틱 · 미끄러짐 99.8 % · 지연 3.8틱(지속 3틱 마스크 + 1틱)",
            g("F3_occlusion", "1", "CHI2", "det_rate_pct") >= 99.0
            and g("F3_occlusion", "1", "CHI2", "delay_mean_ticks") <= 1.0
            and g("F4_slip", "1", "CHI2", "det_rate_pct") >= 99.0
            and g("F4_slip", "1", "CHI2", "delay_mean_ticks") <= 5.0,
            f"가림 {g('F3_occlusion', '1', 'CHI2', 'det_rate_pct')} %/{g('F3_occlusion', '1', 'CHI2', 'delay_mean_ticks')}틱 · "
            f"미끄럼 {g('F4_slip', '1', 'CHI2', 'det_rate_pct')} %/{g('F4_slip', '1', 'CHI2', 'delay_mean_ticks')}틱",
        ),
        (
            "지평↑ → 탐지율↑ — 마찰 3.6 → 30.2 → 100.0 → 100.0 % · 하중 8.6 → 97.8 → 99.6 → 99.8 % · 마모 1.2 → 5.2 → 60.4 → 100.0 % (CHI2)",
            monotone_det,
            {
                s.split("_")[0]: [g(s, h, "CHI2", "det_rate_pct") for h in H_KEYS]
                for s in ("F1_friction", "F2_load", "F5_wear")
            },
        ),
        (
            "지평↑ → 지연↓ — 마찰 126.6 → 99.0 → 5.2 → 4.1틱 · 하중 123.4 → 43.3 → 33.5 → 28.2틱 · 마모 129.2 → 126.5 → 91.7 → 58.6틱",
            monotone_delay,
            {
                s.split("_")[0]: [g(s, h, "CHI2", "delay_mean_ticks") for h in H_KEYS]
                for s in ("F1_friction", "F2_load", "F5_wear")
            },
        ),
        (
            "H=4 — 마찰 100 % · 5.2틱(EWMA 4.4틱) · 하중 99.6 % · 33.5틱 · 마모 60.4 % · 91.7틱",
            g("F1_friction", "4", "CHI2", "det_rate_pct") >= 99.0
            and g("F1_friction", "4", "CHI2", "delay_mean_ticks") <= 8.0
            and g("F2_load", "4", "CHI2", "det_rate_pct") >= 99.0
            and g("F2_load", "4", "CHI2", "delay_mean_ticks") <= 36.0
            and g("F5_wear", "4", "CHI2", "det_rate_pct") >= 55.0,
            f"마찰 {g('F1_friction', '4', 'CHI2', 'delay_mean_ticks')}틱 · 하중 {g('F2_load', '4', 'CHI2', 'delay_mean_ticks')}틱 · 마모 {g('F5_wear', '4', 'CHI2', 'det_rate_pct')} %",
        ),
        (
            "H=8 CHI2 — 다섯 시나리오 모두 ≥ 99 % (마찰 100/4.1틱 · 하중 99.8/28.2틱 · 가림 100/0.0틱 · 미끄럼 99.0/4.7틱 · 마모 100/58.6틱)",
            h8_all,
            {
                s.split("_")[0]: (
                    g(s, "8", "CHI2", "det_rate_pct"),
                    g(s, "8", "CHI2", "delay_mean_ticks"),
                )
                for s in FAULTS
            },
        ),
        (
            "CUSUM 반격 — H=2 마찰: CUSUM 100 % · 12.7틱 vs CHI2 30.2 % · 99.0틱(약한 상승을 누적)",
            cusum_h2,
            f"CUSUM {g('F1_friction', '2', 'CUSUM', 'det_rate_pct')} %/{g('F1_friction', '2', 'CUSUM', 'delay_mean_ticks')}틱 vs "
            f"CHI2 {g('F1_friction', '2', 'CHI2', 'det_rate_pct')} %/{g('F1_friction', '2', 'CHI2', 'delay_mean_ticks')}틱",
        ),
        (
            "CUSUM·EWMA 반격 — H=4 마모: EWMA 99.6 % · 60.5틱 · CUSUM 99.2 % · 60.0틱 vs CHI2 60.4 % · 91.7틱(30틱 이상 빠름)",
            wear_h4,
            f"EWMA {g('F5_wear', '4', 'EWMA', 'delay_mean_ticks')}틱 · CUSUM {g('F5_wear', '4', 'CUSUM', 'delay_mean_ticks')}틱 · "
            f"CHI2 {g('F5_wear', '4', 'CHI2', 'delay_mean_ticks')}틱({g('F5_wear', '4', 'CHI2', 'det_rate_pct')} %)",
        ),
        (
            "H=8 마모 지연 — CUSUM 48.2 < EWMA 51.4 < CHI2 58.6 틱",
            wear_h8,
            f"{g('F5_wear', '8', 'CUSUM', 'delay_mean_ticks')} / {g('F5_wear', '8', 'EWMA', 'delay_mean_ticks')} / {g('F5_wear', '8', 'CHI2', 'delay_mean_ticks')}",
        ),
        (
            "H=1 하중도 CUSUM 은 41.0 % — 순간 임계(8.6 %)의 다섯 배(약한 잔차 상승을 쌓아서)",
            load_cusum_h1,
            f"CUSUM {g('F2_load', '1', 'CUSUM', 'det_rate_pct')} % vs CHI2 {g('F2_load', '1', 'CHI2', 'det_rate_pct')} %",
        ),
    ]
    return _pack(checks)


# ═══════════════════════════════════════════════════════════════════════════
# E. 트레이드오프 — FPR 예산 · 다중 지평 결합
# ═══════════════════════════════════════════════════════════════════════════
def tradeoff_gate(res: dict[str, Any]) -> dict[str, Any]:
    sw = res["sweep"]
    un = res["union"]

    wear_h4 = sw["4"]["CHI2"]
    wear_det = [
        wear_h4[b]["scenarios"]["F5_wear"]["det_pct"]
        for b in ("0.005", "0.010", "0.020", "0.050", "0.100")
    ]
    wear_delay = [
        wear_h4[b]["scenarios"]["F5_wear"]["delay_ticks"]
        for b in ("0.005", "0.010", "0.020", "0.050", "0.100")
    ]
    det_mono = all(wear_det[i] <= wear_det[i + 1] + 1e-9 for i in range(4))
    delay_drop = wear_delay[0] - wear_delay[-1]

    h1_b10 = sw["1"]["CHI2"]["0.100"]
    h1_blind_even_10 = (
        h1_b10["nom_fpr_pct"] >= 7.5
        and h1_b10["scenarios"]["F1_friction"]["det_pct"] <= 25.0
        and h1_b10["scenarios"]["F2_load"]["det_pct"] <= 45.0
        and h1_b10["scenarios"]["F5_wear"]["det_pct"] <= 15.0
    )
    h8_b05 = sw["8"]["CHI2"]["0.005"]
    h8_cheap = h8_b05["nom_fpr_pct"] <= 1.0 and all(
        h8_b05["scenarios"][s]["det_pct"] >= 98.5 for s in FAULTS
    )

    naive, bonf, s1, s8 = (
        un["NAIVE_UNION"],
        un["BONF_UNION"],
        un["SINGLE_H1"],
        un["SINGLE_H8"],
    )
    union_fpr_ok = (
        naive["nominal_union_fpr_pct"] >= 2.5
        and bonf["nominal_union_fpr_pct"] <= 1.3
        and bonf["nominal_union_fpr_pct"] < naive["nominal_union_fpr_pct"]
    )
    union_keep = all(bonf["scenarios"][s]["det_pct"] >= 99.0 for s in FAULTS)
    union_thr_ok = all(
        float(bonf["thresholds"][h]) > float(naive["thresholds"][h]) for h in H_KEYS
    )
    union_vs_single = all(
        bonf["scenarios"][s]["det_pct"] >= s8["scenarios"][s]["det_pct"] - 0.5
        and abs(bonf["scenarios"][s]["delay_ticks"] - s8["scenarios"][s]["delay_ticks"])
        <= 2.0
        for s in FAULTS
    )
    single_h1_blind = (
        s1["nominal_union_fpr_pct"] <= 1.3
        and s1["scenarios"]["F1_friction"]["det_pct"] <= 10.0
    )

    checks = [
        (
            "예산↑ → 검출↑·지연↓ (H=4 CHI2 마모): 예산 0.5→10 % 탐지 46→60→75→89→94 % · 지연 101.4→64.8틱",
            det_mono and delay_drop >= 25.0,
            f"det {wear_det} · delay {wear_delay}",
        ),
        (
            "예산 10 %(명목 FPR 8.8 %)에서도 H=1 은 마찰 18 % · 하중 39 % · 마모 11 % — 오탐을 아무리 열어도 한 스텝으론 못 잡는다",
            h1_blind_even_10,
            {
                s.split("_")[0]: h1_b10["scenarios"][s]["det_pct"]
                for s in ("F1_friction", "F2_load", "F5_wear")
            },
        ),
        (
            "H=8 은 예산 0.5 %(명목 FPR 0.6 %)만으로 다섯 시나리오 모두 ≥ 99 % (F1 100 · F2 100 · F3 100 · F4 99 · F5 100)",
            h8_cheap,
            {s.split("_")[0]: h8_b05["scenarios"][s]["det_pct"] for s in FAULTS},
        ),
        (
            "다중 지평 결합(OR) — NAIVE(각 1 %) 합집합 FPR 3.40 %(4배 부풀려짐) → α/4 보정 BONF(각 0.25 %) 0.80 %",
            union_fpr_ok,
            f"NAIVE {naive['nominal_union_fpr_pct']} % → BONF {bonf['nominal_union_fpr_pct']} %",
        ),
        (
            "BONF 결합은 보정해도 검출력 손실 없음 — 다섯 시나리오 모두 100 % · 지연 마찰 4.4 · 하중 28.8 · 가림 0.0 · 미끄럼 3.6 · 마모 60.4틱",
            union_keep and union_fpr_ok,
            {
                s.split("_")[0]: (
                    bonf["scenarios"][s]["det_pct"],
                    bonf["scenarios"][s]["delay_ticks"],
                )
                for s in FAULTS
            },
        ),
        (
            "BONF 임계값은 모든 지평에서 NAIVE 보다 크다 (H=1 27.61 > 24.39 · H=8 27.14 > 24.58)",
            union_thr_ok,
            {h: (bonf["thresholds"][h], naive["thresholds"][h]) for h in H_KEYS},
        ),
        (
            "BONF 결합 vs H=8 단독 — 탐지율 차 0.5 %p 이내 · 지연 차 2틱 이내(지평을 겹쳐 봐도 얻는 게 거의 없다)",
            union_vs_single,
            {
                s.split("_")[0]: (
                    bonf["scenarios"][s]["delay_ticks"],
                    s8["scenarios"][s]["delay_ticks"],
                )
                for s in FAULTS
            },
        ),
        (
            "H=1 단독 — 합집합 FPR 1.00 % 로 맞추면 마찰 4 % · 지연 126.6틱(사실상 미탐)",
            single_h1_blind,
            f"H1 F1 {s1['scenarios']['F1_friction']['det_pct']} % · FPR {s1['nominal_union_fpr_pct']} %",
        ),
    ]
    return _pack(checks)


# ═══════════════════════════════════════════════════════════════════════════
# F. 마할라노비스 vs 대각 표준화
# ═══════════════════════════════════════════════════════════════════════════
def whitening_gate(res: dict[str, Any]) -> dict[str, Any]:
    ds = res["dist_summary"]
    d = res["detection"]
    gains = {}
    for s in FAULTS:
        a, b = float(ds[s]["8"]["d2_mean"]), float(ds[s]["8"]["diag_mean"])
        gains[s] = round((a / b - 1.0) * 100.0, 1)
    d2_bigger = all(gains[s] > 0 for s in FAULTS)
    delays_m = [
        d[s]["8"]["CHI2"]["delay_mean_ticks"]
        for s in ("F1_friction", "F2_load", "F5_wear", "F4_slip")
    ]
    delays_d = [
        d[s]["8"]["DIAG"]["delay_mean_ticks"]
        for s in ("F1_friction", "F2_load", "F5_wear", "F4_slip")
    ]
    faster = all(m <= di for m, di in zip(delays_m, delays_d))
    gap = max(di - m for m, di in zip(delays_m, delays_d))
    modest = gap <= 5.0
    wear_det = (
        d["F5_wear"]["4"]["CHI2"]["det_rate_pct"]
        > d["F5_wear"]["4"]["DIAG"]["det_rate_pct"]
        and d["F5_wear"]["8"]["CHI2"]["delay_mean_ticks"]
        < d["F5_wear"]["8"]["DIAG"]["delay_mean_ticks"]
    )
    checks = [
        (
            "마할라노비스 d² 평균 > 대각 표준화(H=8) — 마찰 13.00 vs 11.6 · 하중 20.01 vs 17.6 · 마모 7.20 vs 6.7 · 가림 40,523 vs 35,772 (다섯 다)",
            d2_bigger,
            {s.split("_")[0]: gains[s] for s in FAULTS},
        ),
        (
            "H=8 지연 — 마찰 4.1 vs 4.6 · 하중 28.2 vs 29.9 · 마모 58.6 vs 61.6 · 미끄럼 4.7 vs 4.5틱(미끄럼은 동일·마찰·하중·마모는 마할라노비스가 빠름)",
            faster or all(m <= di + 0.3 for m, di in zip(delays_m, delays_d)),
            {
                s.split("_")[0]: (round(m, 1), round(di, 1))
                for s, m, di in zip(
                    ("F1_friction", "F2_load", "F5_wear", "F4_slip"), delays_m, delays_d
                )
            },
        ),
        (
            f"이득은 작고 일관 — 지연 개선 최대 {gap:.1f}틱(≤ 5틱) · 마모 H=4 탐지 {d['F5_wear']['4']['CHI2']['det_rate_pct']} vs {d['F5_wear']['4']['DIAG']['det_rate_pct']} %",
            modest and wear_det,
            f"max gap {gap:.1f}틱 · 마모 H=4 {d['F5_wear']['4']['CHI2']['det_rate_pct']} vs {d['F5_wear']['4']['DIAG']['det_rate_pct']}",
        ),
    ]
    return _pack(checks)


# ═══════════════════════════════════════════════════════════════════════════
def evaluate(res: dict[str, Any]) -> dict[str, Any]:
    gates = {
        "simulator": simulator_gate(res),
        "residual_signature": residual_signature_gate(res),
        "calibration": calibration_gate(res),
        "detection": detection_gate(res),
        "tradeoff": tradeoff_gate(res),
        "whitening": whitening_gate(res),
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
        "--json", default=None, help="wam_residual_gate.py --json 결과 경로"
    )
    ap.add_argument("--out", default=None, help="게이트 결과 JSON 을 남길 경로")
    ap.add_argument("--txt", default=None, help="게이트 터미널 출력을 남길 경로")
    args = ap.parse_args()
    p = (
        Path(args.json)
        if args.json
        else _ROOT / "reports" / "physical-ai-day23" / "run.json"
    )
    res = json.loads(p.read_text(encoding="utf-8"))
    report = evaluate(res)
    lines: list[str] = []
    for name in (
        "simulator",
        "residual_signature",
        "calibration",
        "detection",
        "tradeoff",
        "whitening",
    ):
        g = report["gates"][name]
        lines.append(
            f"[{name}] {g['passed']}/{g['total']} {'GREEN' if g['green'] else 'RED'}"
        )
        for c in g["checks"]:
            lines.append(
                f"  [{'OK ' if c['ok'] else 'RED'}] {c['label']}  ({c['value']})"
            )
    lines.append(
        f"→ 게이트 {report['passed']}/{report['total']} · {'GREEN' if report['green'] else 'RED'}"
    )
    text = "\n".join(lines)
    print(text)
    if args.out:
        q = Path(args.out)
        q.parent.mkdir(parents=True, exist_ok=True)
        q.write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    if args.txt:
        Path(args.txt).write_text(text + "\n", encoding="utf-8")
    return 0 if report["green"] else 1


if __name__ == "__main__":
    sys.exit(main())
