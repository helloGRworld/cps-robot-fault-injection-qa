"""동결 시작 문의 연속 확인 — 문턱을 넘은 체크가 K회 연속이어야 승격한다.

로봇 QA #38. 37편의 단계 문턱(FSR)은 관측 나이 n 에 따라 Q12→Q10→Q8 로 문턱을 낮춰
2.5σ 단일 계단의 알람을 1.6178 % → 0.808 % 로 줄였다. 그런데 37편은 체크 한 번이
문턱을 넘으면 곧바로 승격하므로 두 한계가 남았다.

  · 조기 문턱의 비용 — 2.0σ 꼬리를 막으려 n < 65 는 Q12, n < 115 는 Q10 으로 묶어
    두었다. 그래서 2.5σ 승격은 n=115(Q8)에서야 열리고(승격 0.77 · 지연 중앙값 125틱),
    1.0σ det2 95.0(FS10 96.67) · step_clear 1.0884→1.1116 · drift_step 1.3826→1.408
    처럼 늦은 문턱의 대가가 남았다.
  · 한 번의 우연 — 문턱을 낮추면(Q8 고정 FS) 2.0σ 꼬리가 n=40 에서 13.0 % 통과해
    조기 승격 0.13 이 생긴다. 한 체크의 요동 하나로 기준선이 넘어간다.

38편의 질문: **문턱을 넘은 체크가 K=2회 연속(지속 조건)일 때만 승격하면 — 첫 문턱을
낮춰도 2.0σ 조기 오승격을 막고 2.5σ 승격을 앞당길 수 있는가?**

  · FSC3 (추천, `S100RK_FSC3_F1200`) — Q8 고정(n≥40) + 연속 2회 확인 · 수명 200틱.
    첫 승격 기회는 n=65(40·65 두 체크 연속 통과). 38편 실행에서 33행 평균 알람이
    가장 낮았다(1.5724 — FSR 1.5815 · FS10 1.6520).
  · FSC (`S100RK_FSC_F1200`) — 단계 문턱 (n≥40 Q10 · n≥90 Q8) + 연속 2회 확인.
  · FSC1 (`S100RK_FSC1_F1200`) — 37편 단계 문턱(12→10→8) 그대로에 연속 2회 확인만.
  · FSC65 (`S100RK_FSC65_F1200`) — (n≥40 Q10 · n≥65 Q8) + 연속 2회 확인.
  · FSCK3 (`S100RK_FSCK3_F1200`) — FSC 와 같은 문턱에 연속 3회 확인.
  · 비교군: FSR(37편 추천, 확인 1회) · FS10 · FS · P · S100RK · FSR2 · FS12.

검증은 37편과 같은 갈래다 — 교정(0~3.0σ × n 8개 · 문턱표 · 연속 확인 통과율) ·
세기(gap 700) · 큰 계단 경계(gap 300~1,500 · 3.0σ) · 단일 계단(2.0/2.5/3.0σ) ·
되돌림(2.0/3.0σ · 800틱) · 폐루프 8시나리오 · 동결 중 분산 3시나리오.

고정 시드(기본 291001 — 30~37편과 같은 스트림)의 6성분 표준화 잔차 AR(1) φ=0.3 합성
스트림만 쓴다(실기 로봇·GPU 월드모델 측정값이 아니다).

실행:
    python3 experiments/physical_ai/day38/fs_confirm.py \\
        --json reports/physical-ai-day38/run.json
    python3 experiments/physical_ai/day38/gate38.py \\
        --json reports/physical-ai-day38/run.json \\
        --out reports/physical-ai-day38/gate.json
"""

from __future__ import annotations

import argparse
import json
import os
import platform
import sys
import time
from pathlib import Path
from typing import Any

sys.dont_write_bytecode = True  # 저장소는 읽기 전용 — __pycache__ 생성 금지

_ROOT = Path(__file__).resolve().parents[3]
try:  # 저장소 안에서 패키지로 불릴 때
    import numpy as np

    from experiments.physical_ai import calib_budget_attribution as D25
    from experiments.physical_ai import cause_lead_time as C27
    from experiments.physical_ai import compound_refreeze as C28
    from experiments.physical_ai import freeze_drift_est as F29
    from experiments.physical_ai.day33 import variance_scaled_guard as V33
    from experiments.physical_ai.day34 import midfreeze_rescale as M34
    from experiments.physical_ai.day35 import step_promote as S35
    from experiments.physical_ai.day36 import freeze_start_promote as S36
    from experiments.physical_ai.day37 import fs_ramp as S37
except ImportError:  # 스크립트로 직접 실행할 때 — 저장소 루트를 먼저 넣는다
    if str(_ROOT) not in sys.path:
        sys.path.insert(0, str(_ROOT))
    import numpy as np  # type: ignore

    from experiments.physical_ai import (  # type: ignore
        calib_budget_attribution as D25,
    )
    from experiments.physical_ai import cause_lead_time as C27  # type: ignore
    from experiments.physical_ai import compound_refreeze as C28  # type: ignore
    from experiments.physical_ai import freeze_drift_est as F29  # type: ignore
    from experiments.physical_ai.day33 import (  # type: ignore
        variance_scaled_guard as V33,
    )
    from experiments.physical_ai.day34 import (  # type: ignore
        midfreeze_rescale as M34,
    )
    from experiments.physical_ai.day35 import (  # type: ignore
        step_promote as S35,
    )
    from experiments.physical_ai.day36 import (  # type: ignore
        freeze_start_promote as S36,
    )
    from experiments.physical_ai.day37 import (  # type: ignore
        fs_ramp as S37,
    )

D = D25.D
PHI = D25.PHI
R_INV = D25.R_INV
R_CORR = D25.R_CORR

W0 = M34.W0  # 200 — 기준선 창
V0 = M34.V0  # 100 — 홀드아웃 검증
L0 = M34.L0  # 300 — 표준 리드 타임
THR = M34.THR  # 24.1625 — W=200 Hotelling 보정 99.9 % 임계값
A_MIN = M34.A_MIN
A_MAX = M34.A_MAX
A_STAR_CONST = M34.A_STAR_CONST
BLK_L = M34.BLK_L  # 10 — 블록 길이(틱)
BLK_B = M34.BLK_B  # 80 — 800틱 창의 블록 수
TH_STEP = M34.TH_STEP  # 20.0
TH_VAR = M34.TH_VAR  # 1.30 — 분산비 진단 문턱(var_pred)
CHECK_C = M34.CHECK_C  # 25
CLEAR_Q = M34.CLEAR_Q  # 50
CLEAR_HOLD = M34.CLEAR_HOLD  # 2
H_ALLOW = M34.H_ALLOW  # 1
COMP_CONFIRM = M34.COMP_CONFIRM  # 2
CLEAR_THR = M34.CLEAR_THR
TH_TRACK = M34.TH_TRACK  # 32.0
TH_JUMP = M34.TH_JUMP  # 1.5
TH_SPLIT = M34.TH_SPLIT  # 31.0
SPLIT_BLOCKS = M34.SPLIT_BLOCKS  # 20
SPAN_W = M34.SPAN_W  # 1600
TH_TRACK_W = M34.TH_TRACK_W  # 30.0
M_VIS = M34.M_VIS  # 600
QUIET_MIN = M34.QUIET_MIN  # 2
CONFIRM_EV = M34.CONFIRM_EV  # 2
TH_PRE = M34.TH_PRE  # 2.0 — 31편 창 앞 계단 증거 문턱
EARLY_MARGIN = M34.EARLY_MARGIN  # 100
EARLY_MIN = M34.EARLY_MIN  # 100
EARLY_QCL = M34.EARLY_QCL  # 100.0
GAPS32 = M34.GAPS32
AMP32 = M34.AMP32  # (1.0, 1.5, 2.0, 3.0)
STRENGTH_GAP32 = M34.STRENGTH_GAP32  # 700
N_C = M34.N_C  # 60
T_C = M34.T_C  # 4800
WARM = M34.WARM  # 800
LOOP_SCEN = M34.LOOP_SCEN
CHECKS33 = M34.CHECKS33  # 49체크(1,000~2,200 · 25틱)
VF_SCEN = M34.VF_SCEN  # ("var_step", "var_step_g700", "var_step_3")
FR_TH15 = M34.FR_TH15  # 1.5

pre_change_test = M34.pre_change_test
seg_slope_wide = M34.seg_slope_wide
gap_stream = M34.gap_stream

# ── 35편: 큰 계단 기준선 승격 ────────────────────────────────────────────────
Q_TH = 8.0  # 추천 승격 문턱 — 2.0σ Q(≈5.5) 와 3.0σ Q(≈12.45) 사이
P_SAFE = 25  # 승격 최소 관측 — 계단 뒤 틱이 체크 간격만큼 쌓인 뒤
PROMO_SAFES = (25, 50, 100, 200)  # P_SAFE 민감도(200 = 전체 창 교체)
Q_THS = (6.0, 8.0, 10.0, 12.0)  # 문턱 민감도 · 교정 통과율
PROMO_MODES = ("threshold", "always", "jump")
V_ARMS = ("S100RK_F1200", "S100RK_P_F1200", "S100RK_PA_F1200", "S100RK_PJ_F1200")
P_ARMS = (
    "S100RK_P_F1200",
    "S100RK_PA_F1200",
    "S100RK_PJ_F1200",
    "S100RK_P50_F1200",
    "S100RK_P100_F1200",
    "S100RK_P200_F1200",
)
Q_ARMS = ("S100RK_Q6_F1200", "S100RK_Q10_F1200", "S100RK_Q12_F1200")
CORE35 = ("S100RK_F1200",) + P_ARMS  # 7정책
STRENGTH_POL35 = CORE35 + Q_ARMS  # 10정책
SMALL_BND_POL35 = ("S100RK_F1200", "S100RK_P_F1200")
SMALL_BND_GAPS = (300, 500, 700, 900, 1100, 1300, 1500)
LARGE_AMP35 = 3.0  # 큰 계단 경계의 두 번째 계단 세기
REVERT_GAP = 700  # 되돌림 시나리오 — 두 번째 계단 gap
REVERT_LEN = 800  # 두 번째 계단이 되돌아오기까지 버티는 틱
REVERT_AMPS = (2.0, 3.0)

CAL35_AMPS = (0.0, 1.0, 1.5, 2.0, 3.0)
CAL35_NS = (25, 50, 100, 200)
CAL35_N = 200
CAL35_T = 1400
CAL35_T0 = 1000  # 계단 시각 — 계단 앞 창 [800, 1000)
CAL35_QTHS = (6.0, 8.0, 10.0, 12.0)
CAL35_BIAS_AMPS = (2.0, 3.0)
CAL35_BIAS_N = 60
CAL35_STEP1 = 2.0  # 창 안 첫 계단(2σ)·둘째 계단까지 gap 700틱


def _promo(name: str, mode: str | None, q_th: float = Q_TH,
           p_safe: int = P_SAFE) -> dict[str, Any]:
    """34편 정책 골격 + 승격 규칙(promo · q_th · p_safe)."""
    fl = dict(M34.FLAGS34[name])
    fl["promo"] = mode
    fl["q_th"] = q_th
    fl["p_safe"] = p_safe
    return fl


FLAGS35: dict[str, dict[str, Any]] = {
    k: dict(fl, promo=None, q_th=Q_TH, p_safe=P_SAFE)
    for k, fl in M34.FLAGS34.items()
}
FLAGS35.update(
    {
        "S100RK_P_F1200": _promo("S100RK_F1200", "threshold"),  # 추천
        "S100RK_PA_F1200": _promo("S100RK_F1200", "always", 0.0),  # 항상 승격
        "S100RK_PJ_F1200": _promo("S100RK_F1200", "jump"),  # 회귀 jump 즉시
        "S100RK_P50_F1200": _promo("S100RK_F1200", "threshold", Q_TH, 50),
        "S100RK_P100_F1200": _promo("S100RK_F1200", "threshold", Q_TH, 100),
        "S100RK_P200_F1200": _promo("S100RK_F1200", "threshold", Q_TH, 200),
        "S100RK_Q6_F1200": _promo("S100RK_F1200", "threshold", 6.0),
        "S100RK_Q10_F1200": _promo("S100RK_F1200", "threshold", 10.0),
        "S100RK_Q12_F1200": _promo("S100RK_F1200", "threshold", 12.0),
    }
)

# ── 36편: 동결 시작 계단 승격 ────────────────────────────────────────────────
FS_Q_TH = 8.0  # 동결 시작 승격 문턱 — 35편 Q_TH 8.0 그대로
FS_P_SAFE = 25  # 동결 시작 뒤 최소 관측(틱) — 한 블록(10틱)을 비우고 그 뒤 25틱
FS_QTHS = (6.0, 8.0, 10.0, 12.0)  # 문턱 민감도 · 교정 통과율
FS_SAFES = (25, 50, 100)  # P_SAFE 민감도(FS50 · FS100)
FS_MODES = ("threshold", "always")
FS_SKIP = BLK_L  # 10 — 동결 시각 t_fz 뒤 한 블록을 비운다(동결은 계단 뒤 ~31틱)
FS_HORIZON = W0  # 200 — 동결 시작 승격 관측 창 수명(틱). 지나면 후보를 버린다
REC36 = "S100RK_FS10_F1200"  # 36편 추천 — 35편 P + 동결 시작 문, 문턱 10.0 · 수명 200틱
CORE36 = (
    "S100RK_F1200",  # 34편 기준
    "S100RK_P_F1200",  # 35편 추천 — 조기 재동결 문만
    REC36,  # 36편 추천 — 35편 P + 동결 시작 문(Q10 · 25)
    "S100RK_FS_F1200",  # 같은 문, 문턱 8.0
    "S100RK_FS12_F1200",  # 같은 문, 문턱 12.0
    "S100RK_S_F1200",  # 동결 시작 문만(조기 승격 없음)
    "S100RK_FSA_F1200",  # 동결 시작 항상 승격(문턱 0)
)  # 7정책
STRENGTH_POL36 = CORE36 + (
    "S100RK_FS6_F1200",
    "S100RK_FS50_F1200",
    "S100RK_FS100_F1200",
)  # 10정책
SINGLE_AMPS = (2.0, 2.5, 3.0)  # 새 시나리오 step_single 의 계단 세기
SINGLE_T_RANGE = (1800, 2200)  # 계단 시각 t1 — gap 700 스트림의 첫 계단과 같은 자리

CAL36_AMPS = (0.0, 1.0, 1.5, 2.0, 2.5, 3.0)
CAL36_NS = (15, 40, 65, 115, 190)  # t_fz+10 뒤 관측 — 체크 t_fz+25/50/75/125/200
CAL36_N = 200
CAL36_T = 1400
CAL36_T0 = 1000  # 계단 시각
CAL36_TFZ = 1050  # 동결 시각 — 계단 뒤 첫 체크(25틱 격자)


def _fs(
    name: str,
    mode: str | None,
    q_th: float = FS_Q_TH,
    p_safe: int = FS_P_SAFE,
) -> dict[str, Any]:
    """35편 정책 골격(FLAGS35) + 동결 시작 승격(fs · fs_qth · fs_safe)."""
    fl = dict(FLAGS35[name])
    fl["fs"] = mode
    fl["fs_qth"] = q_th
    fl["fs_safe"] = p_safe
    return fl


FLAGS36: dict[str, dict[str, Any]] = {
    k: dict(fl, fs=None, fs_qth=FS_Q_TH, fs_safe=FS_P_SAFE)
    for k, fl in FLAGS35.items()
}
FLAGS36.update(
    {
        "S100RK_FS_F1200": _fs("S100RK_P_F1200", "threshold"),  # 문턱 8.0
        "S100RK_FS6_F1200": _fs("S100RK_P_F1200", "threshold", 6.0),
        "S100RK_FS10_F1200": _fs("S100RK_P_F1200", "threshold", 10.0),
        "S100RK_FS12_F1200": _fs("S100RK_P_F1200", "threshold", 12.0),
        "S100RK_FS50_F1200": _fs("S100RK_P_F1200", "threshold", FS_Q_TH, 50),
        "S100RK_FS100_F1200": _fs("S100RK_P_F1200", "threshold", FS_Q_TH, 100),
        "S100RK_FSA_F1200": _fs("S100RK_P_F1200", "always", 0.0),  # 항상 승격
        "S100RK_S_F1200": _fs("S100RK_F1200", "threshold"),  # 동결 시작 문만
    }
)

# ── 37편: 동결 시작 문의 단계 문턱(관측 나이 n 에 따라 낮춘다) ────────────────
RAMP_STAGES = ((40, 12.0), (65, 10.0), (115, 8.0))  # (최소 관측 n, 문턱) — FSR
RAMP2_STAGES = ((40, 12.0), (115, 8.0))  # FSR2 — 12 에서 8 로 한 번에
RAMP3_STAGES = ((40, 10.0), (115, 8.0))  # FSR3 — 10 에서 8 로
RAMP_HORIZON = FS_HORIZON  # 200 — 36편과 같은 관측 수명
H400_HORIZON = 400  # 수명 민감도 — 2.0σ pass8 이 n=190 에 2.0 % 로 식은 뒤에도 기회
RAMP_MIN_N = RAMP_STAGES[0][0]  # 40 — 첫 체크(n=15)는 p_safe 25 미만이라 시작은 n=40
RAMP_THS = (8.0, 10.0, 12.0)
REC37 = "S100RK_FSR_F1200"  # 37편 추천 — P + 동결 시작 3단 문턱(12→10→8), 수명 200
CORE37 = (
    "S100RK_F1200",  # 34편 기준
    "S100RK_P_F1200",  # 35편 추천 — 조기 재동결 문만
    "S100RK_FS10_F1200",  # 36편 추천 — 고정 문턱 10
    "S100RK_FS_F1200",  # 36편 — 고정 문턱 8
    REC37,  # 37편 추천 — 3단 문턱 12→10→8
    "S100RK_FSR2_F1200",  # 2단 문턱 12→8
    "S100RK_FSR3_F1200",  # 2단 문턱 10→8
    "S100RK_FSRH400_F1200",  # FSR + 수명 400틱
)  # 8정책
STRENGTH_POL37 = CORE37 + (
    "S100RK_FS12_F1200",
    "S100RK_FSA_F1200",
    "S100RK_FS6_F1200",
)  # 11정책
SINGLE_AMPS = (2.0, 2.5, 3.0)  # 새 시나리오 step_single 의 계단 세기
SINGLE_T_RANGE = (1800, 2200)  # 계단 시각 t1 — gap 700 스트림의 첫 계단과 같은 자리

CAL36_AMPS = (0.0, 1.0, 1.5, 2.0, 2.5, 3.0)
CAL37_NS = (15, 40, 65, 90, 115, 140, 190)  # 37편 교정 관측 나이 n
CAL36_N = 200
CAL36_T = 1400
CAL36_T0 = 1000  # 계단 시각
CAL36_TFZ = 1050  # 동결 시각 — 계단 뒤 첫 체크(25틱 격자)


def ramp_threshold(n: Any, stages: tuple[tuple[int, float], ...]) -> np.ndarray:
    """관측 나이 n 에 해당하는 문턱 — n 이상인 마지막 단계의 q. 아직 없으면 inf."""
    na = np.asarray(n, dtype=float)
    th = np.full(na.shape, np.inf)
    for min_n, q in stages:
        th = np.where(na >= min_n, q, th)
    return th


def _ramp(name: str, stages: tuple[tuple[int, float], ...],
          horizon: int = RAMP_HORIZON) -> dict[str, Any]:
    """36편 정책 골격(FS10) + 단계 문턱(fs=\"ramp\" · fs_ramp · fs_horizon)."""
    fl = dict(FLAGS36[name])
    fl["fs"] = "ramp"
    fl["fs_ramp"] = stages
    fl["fs_horizon"] = horizon
    return fl


FLAGS37: dict[str, dict[str, Any]] = {k: dict(fl) for k, fl in FLAGS36.items()}
FLAGS37.update(
    {
        REC37: _ramp("S100RK_FS10_F1200", RAMP_STAGES),
        "S100RK_FSR2_F1200": _ramp("S100RK_FS10_F1200", RAMP2_STAGES),
        "S100RK_FSR3_F1200": _ramp("S100RK_FS10_F1200", RAMP3_STAGES),
        "S100RK_FSRH400_F1200": _ramp("S100RK_FS10_F1200", RAMP_STAGES, H400_HORIZON),
    }
)


# ── 38편: 동결 시작 문의 연속 확인 — 문턱을 넘은 체크가 K회 연속이어야 승격 ──────
CONF_STAGES = ((40, 10.0), (90, 8.0))  # FSC — Q10 으로 열고 n≥90 에서 Q8
CONF65_STAGES = ((40, 10.0), (65, 8.0))  # FSC65 — n≥65 에서 Q8
Q8_STAGES = ((40, 8.0),)  # FSC3 — Q8 고정
CONF_K = 2  # 연속 확인 횟수 — 문턱 이상을 이만큼 잇달아 넘어야 승격
CONF_K3 = 3  # 강한 확인 민감도
REC38 = "S100RK_FSC3_F1200"  # 38편 추천 — Q8 고정 · 연속 2회 확인 · 수명 200
CORE38 = (
    "S100RK_F1200",  # 34편 기준
    "S100RK_P_F1200",  # 35편 추천 — 조기 재동결 문만
    "S100RK_FS10_F1200",  # 36편 추천 — 고정 문턱 10
    "S100RK_FS_F1200",  # 36편 — 고정 문턱 8
    "S100RK_FSR_F1200",  # 37편 추천 — 3단 문턱 12→10→8 · 확인 1회
    REC38,  # 38편 추천 — Q8 고정 + 연속 2회
    "S100RK_FSC_F1200",  # 2단 문턱 10→8 · 연속 2회
    "S100RK_FSC1_F1200",  # 37편 문턱 + 연속 2회
    "S100RK_FSC65_F1200",  # 2단 문턱 10→8(n≥65) + 연속 2회
)  # 9정책
STRENGTH_POL38 = CORE38 + (
    "S100RK_FSCK3_F1200",
    "S100RK_FSR2_F1200",
    "S100RK_FS12_F1200",
)  # 12정책
SINGLE_AMPS = (2.0, 2.5, 3.0)  # 새 시나리오 step_single 의 계단 세기
SINGLE_T_RANGE = (1800, 2200)  # 계단 시각 t1 — gap 700 스트림의 첫 계단과 같은 자리

CAL36_AMPS = (0.0, 1.0, 1.5, 2.0, 2.5, 3.0)
CAL38_NS = (15, 40, 65, 90, 115, 140, 165, 190)  # t_fz+10 뒤 관측 나이 n
CAL36_N = 200
CAL36_T = 1400
CAL36_T0 = 1000  # 계단 시각
CAL36_TFZ = 1050  # 동결 시각 — 계단 뒤 첫 체크(25틱 격자)


def _conf(
    name: str,
    stages: tuple[tuple[int, float], ...],
    confirm: int = CONF_K,
    horizon: int = RAMP_HORIZON,
) -> dict[str, Any]:
    """37편 정책 골격(FS10) + 단계 문턱(fs_ramp · fs_confirm)."""
    fl = dict(FLAGS37[name])
    fl["fs"] = "ramp"
    fl["fs_ramp"] = stages
    fl["fs_confirm"] = confirm
    fl["fs_horizon"] = horizon
    return fl


FLAGS38: dict[str, dict[str, Any]] = {k: dict(fl) for k, fl in FLAGS37.items()}
FLAGS38.update(
    {
        REC38: _conf("S100RK_FS10_F1200", Q8_STAGES),
        "S100RK_FSC_F1200": _conf("S100RK_FS10_F1200", CONF_STAGES),
        "S100RK_FSC1_F1200": _conf("S100RK_FS10_F1200", RAMP_STAGES),
        "S100RK_FSC65_F1200": _conf("S100RK_FS10_F1200", CONF65_STAGES),
        "S100RK_FSCK3_F1200": _conf("S100RK_FS10_F1200", CONF_STAGES, CONF_K3),
    }
)


def run_policy38(
    z: np.ndarray,
    step_t: np.ndarray | None,
    policy: str,
    clear_t: np.ndarray | None = None,
    step2_t: np.ndarray | None = None,
) -> dict[str, Any]:
    """36편 run_policy38 의 확장 — 동결 시작 문의 문턱을 관측 나이 n 에 따라 낮춘다.

    36편 정책(FLAGS36 에 있는 이름)은 `S36.run_policy36` 에 그대로 위임한다(수치 같음).
    새 정책(fs="ramp")은 36편 루프와 같되, 동결 시작 문의 문턱만 관측 나이
    n = t − (t_fz + 10) 에 따라 바꾼다:

      · n 이 gates[(i)][0] 이상이면 문턱은 gates[i][1] — FSR 은 40→12 · 65→10 · 115→8.
      · 후보는 수명(기본 200틱, FSRH400 은 400틱) 안에서만 재고, 못 넘으면 버린다.
      · 승격할 때의 n 과 어느 문턱에서 승격됐는지(fs_promo_qreq)를 남긴다.
    """
    if policy in S37.FLAGS37:
        r = S37.run_policy37(z, step_t, policy, clear_t, step2_t)
        r["fs_streak_wait_per_episode"] = 0.0
        r["fs_confirm"] = 1
        return r
    if policy in S36.FLAGS36:
        r = S36.run_policy36(z, step_t, policy, clear_t, step2_t)
        r["fs_promo_n_median"] = None
        r["fs_promo_n_min"] = None
        r["fs_promo_n_max"] = None
        r["fs_promo_q12_per_episode"] = 0.0
        r["fs_promo_q10_per_episode"] = 0.0
        r["fs_promo_q8_per_episode"] = 0.0
        return r
    fl = FLAGS38[policy]
    if fl["fs"] is None:
        r = S35.run_policy35(z, step_t, policy, clear_t, step2_t)
        r["fs_promo_per_episode"] = 0.0
        r["fs_promo_stream_pct"] = 0.0
        r["fs_promo_attempt_per_episode"] = 0.0
        r["fs_promo_reject_per_episode"] = 0.0
        r["fs_drop_per_episode"] = 0.0
        r["fs_promo_delay_median"] = None
        r["fs_promo_q_median"] = None
        r["fs_promo_q_min"] = None
        r["fs_promo_q_max"] = None
        return r

    N, T, _ = z.shape
    cs1, cs2 = D25.rolling_sums(z)
    m0, inv0 = C27.D26.win_stats(cs1, cs2, W0, W0)
    S0 = np.linalg.inv(inv0)

    m_act = m0.copy()
    S_act = S0.copy()
    S_vref = S0.copy()
    inv_act = inv0.copy()
    t_est = np.full(N, W0)
    phase = np.zeros(N, dtype=int)
    plan = np.zeros(N, dtype=int)
    last_pred = np.zeros(N, dtype=int)
    collect_start = np.zeros(N, dtype=int)
    verify_cnt = np.zeros(N, dtype=int)
    verify_alarms = np.zeros(N, dtype=int)
    clear_cnt = np.zeros(N, dtype=int)
    comp_cnt = np.zeros(N, dtype=int)
    freeze_start = np.full(N, -1, dtype=int)
    cand_m = np.zeros((N, D))
    cand_inv = np.zeros((N, D, D))
    cand_t_est = np.zeros(N, dtype=int)
    promotions = np.zeros(N, dtype=int)
    refusals = np.zeros(N, dtype=int)
    rescales = np.zeros(N, dtype=int)
    refreezes = np.zeros(N, dtype=int)
    unfreezes = np.zeros(N, dtype=int)
    first_refreeze = np.full(N, -1, dtype=int)
    first_freeze = np.full(N, -1, dtype=int)
    first_prom_after_clear = np.full(N, -1, dtype=int)
    split_refreezes = np.zeros(N, dtype=int)
    pre_refreezes = np.zeros(N, dtype=int)
    early_refreezes = np.zeros(N, dtype=int)
    freeze_rescales = np.zeros(N, dtype=int)
    freeze_rescaled = np.zeros(N, dtype=bool)
    first_early = np.full(N, -1, dtype=int)
    defers = np.zeros(N, dtype=int)
    # 추적 상태
    tr_on = np.zeros(N, dtype=bool)
    tr_level = np.zeros((N, D))
    tr_slope = np.zeros((N, D))
    tr_ck = np.zeros(N, dtype=int)
    anchor_next = np.zeros(N, dtype=bool)
    # 최소 가시 시간 — 마지막 계단 증거 시각과 빈 체크 수
    last_ev = np.full(N, -(10**6), dtype=int)
    ev_run = np.zeros(N, dtype=int)
    quiet = np.full(N, 10**3, dtype=int)
    quiet_store = np.zeros(N, dtype=int)

    alarms = np.zeros((N, T), dtype=bool)
    alarm_cnt = 0
    freeze_ticks = 0
    freeze_alarm_cnt = 0
    track_ticks = 0
    duty_ticks = 0
    age_sum = 0.0
    age_n = 0
    freeze_len_sum = 0
    freeze_len_n = 0
    gate_checks = 0
    gate_on_checks = 0
    # 35편 — 승격 상태
    promo_cnt = np.zeros(N, dtype=int)
    promo_pending = np.zeros(N, dtype=bool)
    promo_cp = np.zeros(N, dtype=int)
    promo_q = np.full(N, np.nan)
    promo_delay = np.full(N, -1, dtype=int)
    promo_attempt = 0
    promo_reject = 0
    # 36편 — 동결 시작 승격 상태
    fs_pending = np.zeros(N, dtype=bool)
    fs_t0 = np.zeros(N, dtype=int)
    fs_promo_cnt = np.zeros(N, dtype=int)
    fs_promo_q = np.full(N, np.nan)
    fs_promo_delay = np.full(N, -1, dtype=int)
    fs_attempt = 0
    fs_reject = 0
    fs_drop = 0
    # 37편 — 단계 문턱 승격: 승격 당시 관측 나이 n 과 적중한 문턱
    fs_promo_n = np.full(N, -1, dtype=int)
    fs_promo_qreq = np.full(N, np.nan)
    fs_streak = np.zeros(N, dtype=int)
    fs_streak_wait = 0

    life = 1200
    trk = fl["track"]
    wide = bool(fl["wide"])
    mvis = fl["mvis"]
    pre = bool(fl["pre"])
    th_early = float(fl["th_early"])
    margin = int(fl["margin"])
    need_qcl = bool(fl.get("need_qcl", True))
    scale = fl["scale"]
    fr_mode = fl["fr"]
    fref = bool(fl["fref"])
    promo_mode = fl["promo"]
    q_th = float(fl["q_th"])
    p_safe = int(fl["p_safe"])
    fs_mode = fl["fs"]
    fs_qth = float(fl["fs_qth"])
    fs_safe = int(fl["fs_safe"])
    fs_ramp = fl.get("fs_ramp", RAMP_STAGES)
    fs_horizon = int(fl.get("fs_horizon", FS_HORIZON))
    fs_confirm = int(fl.get("fs_confirm", 1))

    for t in range(W0, T):
        # 1) 현재 기준선으로 알람 — 동결 중 추적이 켜진 스트림은 추적 기준선을 쓴다
        m_use = m_act
        if trk is not None and (phase == 3).any():
            on = (phase == 3) & tr_on
            if on.any():
                m_use = m_act.copy()
                m_use[on] = tr_level[on] + tr_slope[on] * (t - tr_ck[on])[:, None]
        x = z[:, t] - m_use
        d2 = np.einsum("ni,nij,nj->n", x, inv_act, x)
        al = d2 > THR
        sh = (phase == 1) & (plan == C28.PLAN_SHRINK)
        if sh.any():
            idx = np.where(sh)[0]
            n = (t - collect_start[idx]).astype(float)
            w = n / (n + W0)
            s1 = cs1[idx, t] - cs1[idx, collect_start[idx]]
            m_n = s1 / n[:, None]
            nd = np.maximum(n - 1, 1.0)
            q = (cs2[idx, t] - cs2[idx, collect_start[idx]]) / nd[:, None]
            S_n = np.empty((len(idx), D, D))
            for k, (i, j) in enumerate(zip(*D25.IU, strict=True)):
                val = q[:, k] - s1[:, i] * s1[:, j] / (nd * n)
                S_n[:, i, j] = val
                S_n[:, j, i] = val
            early_age = n < 2
            if early_age.any():
                S_n[early_age] = S_act[idx[early_age]]
            m_bl = (1 - w)[:, None] * m_act[idx] + w[:, None] * m_n
            S_bl = (1 - w)[:, None, None] * S_act[idx] + w[:, None, None] * S_n
            inv_bl = np.linalg.inv(S_bl)
            xb = z[idx, t] - m_bl
            al[idx] = np.einsum("ni,nij,nj->n", xb, inv_bl, xb) > THR
        alarms[:, t] = al
        alarm_cnt += int(al.sum())
        freeze_ticks += int(np.sum(phase == 3))
        freeze_alarm_cnt += int((al & (phase == 3)).sum())
        if trk is not None:
            track_ticks += int(np.sum((phase == 3) & tr_on))
        duty_ticks += int(np.sum((phase == 1) | (phase == 2)))
        act = phase != 3
        if act.any():
            age_sum += float((t - (t_est[act] - W0 / 2.0)).sum())
            age_n += int(act.sum())
        if t < WARM:
            continue

        # 2) VERIFY 카운트 — 후보 기준선으로의 알람
        v = phase == 2
        if v.any():
            idx = np.where(v)[0]
            xc = z[idx, t] - cand_m[idx]
            d2c = np.einsum("ni,nij,nj->n", xc, cand_inv[idx], xc)
            verify_alarms[idx] += (d2c > THR).astype(int)
            verify_cnt[idx] += 1

        # 3) 적응 만료 나이 A_t
        m1 = (cs1[:, t] - cs1[:, t - W0]) / W0
        m2 = (cs1[:, t - 3 * W0] - cs1[:, t - 4 * W0]) / W0
        dm = m1 - m2
        qq = np.einsum("ni,ij,nj->n", dm, R_INV, dm)
        dhat = np.sqrt(np.maximum(qq, 0.0)) / (3 * W0)
        with np.errstate(divide="ignore"):
            a_t = np.where(dhat > 1e-12, W0 / 2 + A_STAR_CONST / dhat, A_MAX)
        a_t = np.clip(a_t, A_MIN, A_MAX)

        # 4) 진단 체크(25틱마다)
        if (t - WARM) % CHECK_C == 0:
            d = C28.diag28(cs1, cs2, t, S_act)
            pred = C28.classify5(
                d["tlin"], d["tstep"], d["var"], d["tkink"], d["cstar"]
            )
            va_scaled = np.maximum(d["var"], 1e-6)
            drift_pred = pred == C28.PRED_DRIFT
            var_pred = pred == C28.PRED_VAR
            comp_now = pred == C28.PRED_CSTEP
            comp_cnt = np.where(comp_now, comp_cnt + 1, 0)
            tstep_scaled = d["tstep"] / va_scaled
            step_pred = C28.is_step_class(pred) & (
                ~comp_now | (tstep_scaled >= TH_STEP) | (comp_cnt >= COMP_CONFIRM)
            )
            xbar = (cs1[:, t] - cs1[:, t - CLEAR_Q]) / CLEAR_Q
            dd = xbar - m_use
            qcl = (CLEAR_Q / C27.V_Q) * np.einsum("ni,nij,nj->n", dd, inv_act, dd)
            qcl = qcl / va_scaled
            last_pred = pred
            fz = step_pred & (phase != 3) & (qcl >= THR)
            if fz.any():
                phase[fz] = 3
                freeze_start[fz] = t
                clear_cnt[fz] = 0
                tr_on[fz] = False
                S_vref[fz] = S_act[fz]
                ff = fz & (first_freeze < 0)
                first_freeze[ff] = t
                if fs_mode is not None:
                    # 동결을 부른 계단(phase != 3 → 3)도 같은 문턱으로 승격할 후보
                    fs_pending[fz] = True
                    fs_t0[fz] = t
            vr = var_pred & (phase == 0)
            if vr.any():
                idx = np.where(vr)[0]
                amt = va_scaled[idx]
                S_act[idx] = S_act[idx] * amt[:, None, None]
                inv_act[idx] = inv_act[idx] / amt[:, None, None]
                rescales[idx] += 1
            if fr_mode is not None:
                frz = var_pred & (phase == 3)
                if fr_mode == "th15":
                    frz = frz & (va_scaled >= FR_TH15)
                if frz.any():
                    fidx = np.where(frz)[0]
                    famt = va_scaled[fidx].copy()
                    if fr_mode == "sqrt":
                        famt = np.sqrt(famt)
                    S_act[fidx] = S_act[fidx] * famt[:, None, None]
                    inv_act[fidx] = inv_act[fidx] / famt[:, None, None]
                    freeze_rescales[fidx] += 1
                    freeze_rescaled[fidx] = True
            fz2 = phase == 3
            if fz2.any():
                idx = np.where(fz2)[0]
                ok = qcl[idx] < CLEAR_THR
                clear_cnt[idx] = np.where(ok, clear_cnt[idx] + 1, 0)
                out = idx[clear_cnt[idx] >= CLEAR_HOLD]
                if len(out):
                    phase[out] = 0
                    clear_cnt[out] = 0
                    tr_on[out] = False
                    freeze_len_sum += int((t - freeze_start[out]).sum())
                    freeze_len_n += len(out)
                    freeze_start[out] = -1
                    unfreezes[out] += 1

            # 4) 동결 중 드리프트 성분 추적 — 체크마다 다시 적는다
            if trk is not None:
                fr = np.where(phase == 3)[0]
                if len(fr):
                    gate_checks += len(fr)
                    r_s = F29.seg_slope(cs1[fr], t)
                    gate = r_s["tstat"] >= TH_TRACK
                    gate_on_checks += int(gate.sum())
                    # 게이트 판정은 29편 그대로(800틱 tstat) — 값만 1,600틱 창에서
                    r = seg_slope_wide(cs1[fr], t) if (wide and t >= SPAN_W) else r_s
                    # 해제된 스트림은 먼저 이전 기울기로 지금 시각까지 수준을 옮긴다
                    was_on = tr_on[fr].copy()
                    if was_on.any():
                        oi = fr[was_on]
                        tr_level[oi] = (
                            tr_level[oi] + tr_slope[oi] * (t - tr_ck[oi])[:, None]
                        )
                        tr_ck[oi] = t
                    newly = (freeze_start[fr] == t) | anchor_next[fr]
                    anchor_next[fr] = False
                    # 닻(수준)을 다시 잡을 수 있는 조건: 동결에 막 들어갔거나,
                    # 창 안에 계단 증거가 보일 때
                    can_anchor = gate & (newly | (r["jump_ev"] >= TH_JUMP))
                    anchor = can_anchor
                    if anchor.any():
                        ai = fr[anchor]
                        tr_level[ai] = r["line_t"][anchor]
                        tr_slope[ai] = r["beta"][anchor]
                        tr_ck[ai] = t
                        tr_on[ai] = True
                    # 이미 추적 중이고 계단이 창 밖으로 나갔으면 계단 없는 기울기로만
                    upd = gate & (~anchor) & (tr_on[fr] | was_on)
                    if upd.any():
                        ui = fr[upd]
                        tr_slope[ui] = r["beta_plain"][upd]
                        tr_on[ui] = True
                    # 게이트가 꺼진 추적 중 스트림은 이전 기울기를 유지(수준만 앞으로)

                    # 4a) 최소 가시 시간 — 동결 중 '새 계단' 증거의 시작 시각을 센다.
                    jev = np.zeros(N)
                    jev[fr] = r["jump_ev"]
                    ev_strong = step_pred & (phase == 3) & (jev >= TH_JUMP)
                    first = ev_strong & (ev_run == 0)
                    quiet_store[first] = quiet[first]
                    ev_run = np.where(ev_strong, ev_run + 1, 0)
                    new_ev = (
                        ev_strong & (ev_run == CONFIRM_EV) & (quiet_store >= QUIET_MIN)
                    )
                    last_ev[new_ev] = t
                    quiet = np.where(ev_strong, 0, np.minimum(quiet + 1, 10**3))

        # 5) 체크(25틱마다) — 조기 창 앞 가드 → 동결 수명 만료(분할 · 창 앞 · 최소 가시)
        if (t - WARM) % CHECK_C == 0:
            # 5a) 33편 분산 보정 조기 가드 — 수명이 남아도 창 앞 계단이 보이면 재동결
            age = t - freeze_start
            cand = (phase == 3) & (freeze_start >= 0) & (age >= EARLY_MIN)
            if cand.any():
                idx = np.where(cand)[0]
                rp = pre_change_test(cs1[idx], t)
                cpv = rp["cp"]
                # 해제로 가는 아래쪽 계단은 새 계단이 아니다 — 50틱 평균이 아직 알람
                # 문턱(THR 24.1625)만큼 기준선에서 멀어진 스트림만 조기 재동결한다
                q_ok = (
                    qcl[idx] >= EARLY_QCL
                    if need_qcl
                    else np.ones(len(idx), dtype=bool)
                )
                tstat_eff = rp["tstat"]
                if scale is not None:
                    s_ref = S_vref[idx] if fref else S_act[idx]
                    vsc = V33.variance_scale(cs1, cs2, idx, t, rp, s_ref, scale)
                    tstat_eff = tstat_eff / vsc
                hitp = (
                    (tstat_eff >= th_early)
                    & (cpv - freeze_start[idx] >= margin)
                    & q_ok
                )
                if hitp.any():
                    pidx = idx[hitp]
                    cp = cpv[hitp]
                    # 승격 정책은 경계 한 블록(10틱)을 비워 창을 잡는다 — 블록 경계
                    # 추정이 계단을 지나쳐 잡으면 창 끝이 계단 뒤 틱을 먹어 공분산이
                    # 부풀기 때문이다(계단 앞 창 [cp−10−W, cp−10) 은 항상 계단 앞).
                    cpe = cp - BLK_L if promo_mode is not None else cp
                    cm, cinv = C27.D26.win_stats(cs1, cs2, cpe, W0, pidx)
                    m_act[pidx] = cm
                    inv_act[pidx] = cinv
                    S_act[pidx] = np.linalg.inv(cinv)
                    S_vref[pidx] = S_act[pidx]
                    t_est[pidx] = cp
                    phase[pidx] = 3
                    clear_cnt[pidx] = 0
                    freeze_start[pidx] = t
                    tr_on[pidx] = False
                    anchor_next[pidx] = True
                    pre_refreezes[pidx] += 1
                    early_refreezes[pidx] += 1
                    fe = first_early[pidx] < 0
                    first_early[pidx[fe]] = t
                    fr0 = first_refreeze[pidx] < 0
                    first_refreeze[pidx[fr0]] = t
                    if promo_mode == "jump":
                        jv = rp["jump"][hitp]
                        m_act[pidx] = m_act[pidx] + jv
                        phase[pidx] = 0
                        freeze_start[pidx] = -1
                        tr_on[pidx] = False
                        anchor_next[pidx] = False
                        t_est[pidx] = cp
                        promo_cnt[pidx] += 1
                        promo_delay[pidx] = 0
                        promo_q[pidx] = np.einsum(
                            "ni,nij,nj->n", jv, inv_act[pidx], jv
                        )
                    elif promo_mode is not None:
                        promo_pending[pidx] = True
                        promo_cp[pidx] = cp

            # 5a-2) 큰 계단 기준선 승격 — 계단 뒤 관측이 P_SAFE 틱 쌓인 체크에서
            #       Δ = 평균[cp, t) − 기준선, Q = Δᵀ inv_act Δ 가 문턱 이상이면
            #       기준선을 계단 뒤 수준으로 승격하고 동결을 푼다.
            if promo_mode in ("threshold", "always"):
                gone = promo_pending & (phase != 3)
                promo_pending[gone] = False
                # 계단 뒤 관측은 경계 한 블록 뒤([cp+10, t)) 부터 — 앞 블록이 계단을
                # 먹었을 수 있어 한 블록을 건너뛴다. P_SAFE 틱이 차면 매 체크에서 재고,
                # 문턱에 못 미치면 동결을 유지한 채 다음 체크에 다시 잰다.
                p0 = promo_cp + BLK_L
                pend = promo_pending & ((t - p0) >= p_safe)
                if pend.any():
                    pid = np.where(pend)[0]
                    npost = (t - p0[pid]).astype(float)
                    dm = (
                        (cs1[pid, t] - cs1[pid, p0[pid]]) / npost[:, None]
                        - m_act[pid]
                    )
                    qv = np.einsum("ni,nij,nj->n", dm, inv_act[pid], dm)
                    promo_attempt += len(pid)
                    if promo_mode == "always":
                        hitq = np.ones(len(pid), dtype=bool)
                    else:
                        hitq = qv >= q_th
                    promo_reject += int((~hitq).sum())
                    if hitq.any():
                        pid = pid[hitq]
                        dm = dm[hitq]
                        qv = qv[hitq]
                        promo_pending[pid] = False
                        big = (t - p0[pid]) >= W0
                        if big.any():
                            bid = pid[big]
                            bm, binv = C27.D26.win_stats(cs1, cs2, t, W0, bid)
                            m_act[bid] = bm
                            inv_act[bid] = binv
                            S_act[bid] = np.linalg.inv(binv)
                            S_vref[bid] = S_act[bid]
                            t_est[bid] = t
                        sm = ~big
                        if sm.any():
                            sid = pid[sm]
                            m_act[sid] = m_act[sid] + dm[sm]
                            t_est[sid] = promo_cp[sid]
                        phase[pid] = 0
                        clear_cnt[pid] = 0
                        freeze_start[pid] = -1
                        tr_on[pid] = False
                        anchor_next[pid] = False
                        promo_cnt[pid] += 1
                        promo_q[pid] = qv
                        promo_delay[pid] = t - promo_cp[pid]

            # 5a-3) 동결 시작 계단 승격 — 35편 승격은 조기 재동결(early guard) 문에만
            #       붙어 있었다. 동결을 부른 계단 자체도 동결 시각 뒤 한 블록
            #       ([t_fz+10, t))부터 관측해 Δ = 평균 − m_act ·
            #       Q = Δᵀ inv_act Δ ≥ fs_qth 면 승격한다(내려가는 계단이면 내린다).
            if fs_mode is not None:
                fs_pending &= (phase == 3) & (freeze_start == fs_t0)
                # 동결 시작 뒤 한 창(W0=200틱) 안에서만 잰다 — 그 안에 못 넘으면
                # 계단이 작다는 뜻이므로 후보를 버리고 동결을 유지한다
                stale = fs_pending & ((t - fs_t0) > fs_horizon)
                if stale.any():
                    fs_pending[stale] = False
                    fs_streak[stale] = 0
                    fs_drop += int(stale.sum())
                p0 = fs_t0 + FS_SKIP
                pend = fs_pending & ((t - p0) >= fs_safe)
                if pend.any():
                    pid = np.where(pend)[0]
                    npost = (t - p0[pid]).astype(float)
                    dm = (
                        (cs1[pid, t] - cs1[pid, p0[pid]]) / npost[:, None]
                        - m_act[pid]
                    )
                    qv = np.einsum("ni,nij,nj->n", dm, inv_act[pid], dm)
                    fs_attempt += len(pid)
                    if fs_mode == "ramp":
                        # 37편 — 관측 나이 n 에 따라 문턱을 낮춘다(조기 엄격→후기 완화)
                        qreq = ramp_threshold(t - p0[pid], fs_ramp)
                        hitq = qv >= qreq
                    elif fs_mode == "always":
                        hitq = np.ones(len(pid), dtype=bool)
                        qreq = np.zeros(len(pid))
                    else:
                        hitq = qv >= fs_qth
                        qreq = np.full(len(pid), fs_qth)
                    if fs_confirm > 1:
                        # 38편 — 문턱 이상을 fs_confirm 회 잇달아 넘어야 승격
                        fs_streak[pid] = np.where(hitq, fs_streak[pid] + 1, 0)
                        fs_streak_wait += int(
                            (hitq & (fs_streak[pid] < fs_confirm)).sum()
                        )
                        hitq = hitq & (fs_streak[pid] >= fs_confirm)
                    fs_reject += int((~hitq).sum())
                    if hitq.any():
                        pid = pid[hitq]
                        dm = dm[hitq]
                        qv = qv[hitq]
                        qreq = qreq[hitq]
                        fs_pending[pid] = False
                        fs_streak[pid] = 0
                        big = (t - p0[pid]) >= W0
                        if big.any():
                            bid = pid[big]
                            bm, binv = C27.D26.win_stats(cs1, cs2, t, W0, bid)
                            m_act[bid] = bm
                            inv_act[bid] = binv
                            S_act[bid] = np.linalg.inv(binv)
                            S_vref[bid] = S_act[bid]
                            t_est[bid] = t
                        sm = ~big
                        if sm.any():
                            sid = pid[sm]
                            m_act[sid] = m_act[sid] + dm[sm]
                            t_est[sid] = fs_t0[sid]
                        phase[pid] = 0
                        clear_cnt[pid] = 0
                        freeze_start[pid] = -1
                        tr_on[pid] = False
                        anchor_next[pid] = False
                        fs_promo_cnt[pid] += 1
                        fs_promo_q[pid] = qv
                        fs_promo_delay[pid] = t - fs_t0[pid]
                        fs_promo_n[pid] = t - p0[pid]
                        fs_promo_qreq[pid] = qreq

            # 5b) 동결 수명 — F 틱이 지나면 재동결(+ 분할 가드 · 최소 가시 시간)
            exp = (phase == 3) & (freeze_start >= 0) & ((t - freeze_start) >= life)
            if exp.any():
                idx = np.where(exp)[0]
                normal = idx
                if fl["split"]:
                    Tm, cb = F29.split_stat(cs1[idx], t)
                    hit = Tm >= TH_SPLIT
                    normal = idx[~hit]
                    hidx = idx[hit]
                    if len(hidx):
                        cp = t - (SPLIT_BLOCKS - cb[hit]) * BLK_L
                        cm, cinv = C27.D26.win_stats(cs1, cs2, cp, W0, hidx)
                        m_act[hidx] = cm
                        inv_act[hidx] = cinv
                        S_act[hidx] = np.linalg.inv(cinv)
                        S_vref[hidx] = S_act[hidx]
                        t_est[hidx] = cp
                        phase[hidx] = 3
                        clear_cnt[hidx] = 0
                        freeze_start[hidx] = t
                        tr_on[hidx] = False
                        anchor_next[hidx] = True
                        split_refreezes[hidx] += 1
                        fr0 = first_refreeze[hidx] < 0
                        first_refreeze[hidx[fr0]] = t
                # 31편 창 앞 변화점 가드 — 넓힌 창 [t−800, t) 의 절편 이동 증거.
                if pre and len(normal):
                    rp = pre_change_test(cs1[normal], t)
                    hitp = rp["tstat"] >= TH_PRE
                    if hitp.any():
                        pidx = normal[hitp]
                        cp = t - (BLK_B - rp["cstar"][hitp]) * BLK_L
                        cm, cinv = C27.D26.win_stats(cs1, cs2, cp, W0, pidx)
                        m_act[pidx] = cm
                        inv_act[pidx] = cinv
                        S_act[pidx] = np.linalg.inv(cinv)
                        S_vref[pidx] = S_act[pidx]
                        t_est[pidx] = cp
                        phase[pidx] = 3
                        clear_cnt[pidx] = 0
                        freeze_start[pidx] = t
                        tr_on[pidx] = False
                        anchor_next[pidx] = True
                        pre_refreezes[pidx] += 1
                        frp = first_refreeze[pidx] < 0
                        first_refreeze[pidx[frp]] = t
                    normal = normal[~hitp]
                if mvis is not None and len(normal):
                    young = (t - last_ev[normal]) < mvis
                    if young.any():
                        defers[normal[young]] += 1
                    normal = normal[~young]
                if len(normal):
                    cm, cinv = C27.D26.win_stats(cs1, cs2, t, W0, normal)
                    m_act[normal] = cm
                    inv_act[normal] = cinv
                    S_act[normal] = np.linalg.inv(cinv)
                    S_vref[normal] = S_act[normal]
                    t_est[normal] = t
                    phase[normal] = 0
                    clear_cnt[normal] = 0
                    tr_on[normal] = False
                    freeze_len_sum += int((t - freeze_start[normal]).sum())
                    freeze_len_n += len(normal)
                    freeze_start[normal] = -1
                    refreezes[normal] += 1
                    fr = first_refreeze[normal] < 0
                    first_refreeze[normal[fr]] = t

        # 6) 일정 트리거
        ages = t - (t_est - W0 / 2.0)
        trig = (phase == 0) & (ages >= a_t - L0)
        if trig.any():
            idx = np.where(trig)[0]
            phase[idx] = 1
            collect_start[idx] = t
            plan[idx] = np.where(drift_pred[idx], C28.PLAN_SHRINK, C28.PLAN_STD)

        # 7) COLLECT 완료
        col = (phase == 1) & ((t - collect_start) >= W0)
        if col.any():
            idx = np.where(col)[0]
            cm, cinv = C27.D26.win_stats(cs1, cs2, t, W0, idx)
            cand_m[idx] = cm
            cand_inv[idx] = cinv
            cand_t_est[idx] = t
            nv = idx[plan[idx] != 0]
            if len(nv):
                m_act[nv] = cand_m[nv]
                inv_act[nv] = cand_inv[nv]
                S_act[nv] = np.linalg.inv(cand_inv[nv])
                S_vref[nv] = S_act[nv]
                t_est[nv] = cand_t_est[nv]
                phase[nv] = 0
                promotions[nv] += 1
                if clear_t is not None:
                    fc = (first_prom_after_clear[nv] < 0) & (t >= clear_t[nv])
                    first_prom_after_clear[nv[fc]] = t
            vv = idx[plan[idx] == 0]
            if len(vv):
                phase[vv] = 2
                verify_cnt[vv] = 0
                verify_alarms[vv] = 0

        # 8) VERIFY 완료 → 승격 / 거절
        done = (phase == 2) & (verify_cnt >= V0)
        if done.any():
            idx = np.where(done)[0]
            ok = verify_alarms[idx] <= H_ALLOW
            pr = idx[ok]
            if len(pr):
                m_act[pr] = cand_m[pr]
                inv_act[pr] = cand_inv[pr]
                S_act[pr] = np.linalg.inv(cand_inv[pr])
                S_vref[pr] = S_act[pr]
                t_est[pr] = cand_t_est[pr]
                phase[pr] = 0
                promotions[pr] += 1
                if clear_t is not None:
                    fc = (first_prom_after_clear[pr] < 0) & (t >= clear_t[pr])
                    first_prom_after_clear[pr[fc]] = t
            rf = idx[~ok]
            if len(rf):
                refusals[rf] += 1
                lp = last_pred[rf]
                step_rf = rf[C28.is_step_class(lp)]
                drift_rf = rf[lp == C28.PRED_DRIFT]
                if len(step_rf):
                    phase[step_rf] = 3
                    freeze_start[step_rf] = t
                    clear_cnt[step_rf] = 0
                    tr_on[step_rf] = False
                    S_vref[step_rf] = S_act[step_rf]
                    ff = step_rf[first_freeze[step_rf] < 0]
                    first_freeze[ff] = t
                if len(drift_rf):
                    m_act[drift_rf] = cand_m[drift_rf]
                    inv_act[drift_rf] = cand_inv[drift_rf]
                    S_act[drift_rf] = np.linalg.inv(cand_inv[drift_rf])
                    S_vref[drift_rf] = S_act[drift_rf]
                    t_est[drift_rf] = cand_t_est[drift_rf]
                    promotions[drift_rf] += 1
                rest = np.setdiff1d(
                    rf, np.union1d(step_rf, drift_rf), assume_unique=False
                )
                phase[rest] = 0

    total = N * (T - W0)
    res: dict[str, Any] = {
        "policy": policy,
        "alarm_pct": round(alarm_cnt / total * 100, 4),
        "promotions_per_episode": round(float(promotions.mean()), 2),
        "refusals_per_episode": round(float(refusals.mean()), 2),
        "rescales_per_episode": round(float(rescales.mean()), 2),
        "freeze_rescales_per_episode": round(float(freeze_rescales.mean()), 2),
        "freeze_rescaled_stream_pct": round(
            float(freeze_rescaled.mean() * 100), 1
        ),
        "s_trace_ratio_end": round(
            float(np.trace(S_act, axis1=1, axis2=2).mean() / np.trace(R_CORR)), 3
        ),
        "refreezes_per_episode": round(float(refreezes.mean()), 2),
        "split_refreezes_per_episode": round(float(split_refreezes.mean()), 2),
        "pre_refreezes_per_episode": round(float(pre_refreezes.mean()), 2),
        "early_refreezes_per_episode": round(float(early_refreezes.mean()), 2),
        "unfreezes_per_episode": round(float(unfreezes.mean()), 2),
        "defer_checks_per_episode": round(float(defers.mean()), 2),
        "defer_ticks_per_episode": round(float(defers.mean() * CHECK_C), 1),
        "mean_freeze_len": (
            round(freeze_len_sum / freeze_len_n, 1) if freeze_len_n else None
        ),
        "duty_pct": round(duty_ticks / total * 100, 1),
        "freeze_pct": round(freeze_ticks / total * 100, 2),
        "freeze_alarm_pct": round(freeze_alarm_cnt / max(freeze_ticks, 1) * 100, 4),
        "mean_age": round(age_sum / max(age_n, 1), 1),
        "promo_per_episode": round(float(promo_cnt.mean()), 2),
        "promo_stream_pct": round(float((promo_cnt > 0).mean() * 100), 1),
        "promo_attempt_per_episode": round(promo_attempt / N, 2),
        "promo_reject_per_episode": round(promo_reject / N, 2),
        "promo_delay_median": (
            round(float(np.median(promo_delay[promo_delay >= 0])), 1)
            if (promo_delay >= 0).any()
            else None
        ),
        "promo_q_median": (
            round(float(np.nanmedian(promo_q)), 2)
            if np.isfinite(promo_q).any()
            else None
        ),
        "promo_q_min": (
            round(float(np.nanmin(promo_q)), 2)
            if np.isfinite(promo_q).any()
            else None
        ),
        "promo_q_max": (
            round(float(np.nanmax(promo_q)), 2)
            if np.isfinite(promo_q).any()
            else None
        ),
        "fs_promo_per_episode": round(float(fs_promo_cnt.mean()), 2),
        "fs_promo_stream_pct": round(float((fs_promo_cnt > 0).mean() * 100), 1),
        "fs_promo_attempt_per_episode": round(fs_attempt / N, 2),
        "fs_promo_reject_per_episode": round(fs_reject / N, 2),
        "fs_drop_per_episode": round(fs_drop / N, 2),
        "fs_promo_delay_median": (
            round(float(np.median(fs_promo_delay[fs_promo_delay >= 0])), 1)
            if (fs_promo_delay >= 0).any()
            else None
        ),
        "fs_promo_q_median": (
            round(float(np.nanmedian(fs_promo_q)), 2)
            if np.isfinite(fs_promo_q).any()
            else None
        ),
        "fs_promo_q_min": (
            round(float(np.nanmin(fs_promo_q)), 2)
            if np.isfinite(fs_promo_q).any()
            else None
        ),
        "fs_promo_q_max": (
            round(float(np.nanmax(fs_promo_q)), 2)
            if np.isfinite(fs_promo_q).any()
            else None
        ),
        "fs_promo_n_median": (
            round(float(np.median(fs_promo_n[fs_promo_n >= 0])), 1)
            if (fs_promo_n >= 0).any()
            else None
        ),
        "fs_promo_n_min": (
            int(fs_promo_n[fs_promo_n >= 0].min())
            if (fs_promo_n >= 0).any()
            else None
        ),
        "fs_promo_n_max": (
            int(fs_promo_n[fs_promo_n >= 0].max())
            if (fs_promo_n >= 0).any()
            else None
        ),
        "fs_promo_q12_per_episode": round(
            float(np.sum(np.isclose(fs_promo_qreq, 12.0)) / N), 2
        ),
        "fs_promo_q10_per_episode": round(
            float(np.sum(np.isclose(fs_promo_qreq, 10.0)) / N), 2
        ),
        "fs_promo_q8_per_episode": round(
            float(np.sum(np.isclose(fs_promo_qreq, 8.0)) / N), 2
        ),
        "fs_streak_wait_per_episode": round(fs_streak_wait / N, 2),
        "fs_confirm": int(fs_confirm),
    }
    if trk is not None:
        res["track_share_pct"] = round(track_ticks / max(freeze_ticks, 1) * 100, 1)
        res["gate_on_checks_pct"] = round(gate_on_checks / max(gate_checks, 1) * 100, 1)
    if step_t is not None and step_t[0] >= 0:
        det, delays = 0, []
        late_alarm, late_ticks = 0, 0
        for i in range(N):
            ts = int(step_t[i])
            hit = np.where(alarms[i, ts : min(ts + 200, T)])[0]
            if hit.size:
                det += 1
                delays.append(int(hit[0]))
            l0, l1 = ts + 300, min(ts + 600, T)
            late_alarm += int(alarms[i, l0:l1].sum())
            late_ticks += max(l1 - l0, 0)
        res["detect_200_pct"] = round(det / N * 100, 2)
        res["median_delay"] = round(float(np.median(delays)), 1) if delays else None
        res["late_alarm_pct"] = round(late_alarm / max(late_ticks, 1) * 100, 4)
        fd = [
            (int(first_freeze[i]) - int(step_t[i]))
            for i in range(N)
            if first_freeze[i] >= 0
        ]
        res["freeze_delay_median"] = round(float(np.median(fd)), 1) if fd else None
        res["frozen_pct"] = round(len(fd) / N * 100, 1)
        pa, pn = 0, 0
        for i in range(N):
            fr = int(first_refreeze[i])
            if fr >= 0 and fr + 100 < T:
                pa += int(alarms[i, fr + 100 :].sum())
                pn += T - (fr + 100)
        if pn:
            res["post_refreeze_alarm_pct"] = round(pa / pn * 100, 4)
    if clear_t is not None:
        rp = (first_prom_after_clear >= 0) & (first_prom_after_clear < T)
        res["rearm_ticks_median"] = (
            round(float(np.median(first_prom_after_clear[rp] - clear_t[rp])), 1)
            if rp.any()
            else None
        )
        res["rearm_pct"] = round(float(rp.mean() * 100), 1)
        pc, pn = 0, 0
        for i in range(N):
            a0 = int(clear_t[i]) + 400
            if a0 < T:
                pc += int(alarms[i, a0:].sum())
                pn += T - a0
        res["post_clear_alarm_pct"] = round(pc / max(pn, 1) * 100, 4)
    if step2_t is not None and step_t is not None:
        det2, delays2 = 0, []
        late2, late2n = 0, 0
        gap, gapn = 0, 0
        ov = bef = aft = 0
        vis = []
        for i in range(N):
            t1 = int(step_t[i])
            t2 = int(step2_t[i])
            hit = np.where(alarms[i, t2 : min(t2 + 200, T)])[0]
            if hit.size:
                det2 += 1
                delays2.append(int(hit[0]))
            l0, l1 = t2 + 300, min(t2 + 600, T)
            late2 += int(alarms[i, l0:l1].sum())
            late2n += max(l1 - l0, 0)
            g0, g1 = t1 + 800, min(t2, T)
            gap += int(alarms[i, g0:g1].sum())
            gapn += max(g1 - g0, 0)
            fr = int(first_refreeze[i])
            if fr >= 0:
                vis.append(fr - t2)
                if fr - W0 <= t2 <= fr:
                    ov += 1
                elif t2 < fr - W0:
                    bef += 1
                else:
                    aft += 1
        res["detect2_200_pct"] = round(det2 / N * 100, 2)
        res["delay2_median"] = round(float(np.median(delays2)), 1) if delays2 else None
        res["late2_alarm_pct"] = round(late2 / max(late2n, 1) * 100, 4)
        res["gap_alarm_pct"] = round(gap / max(gapn, 1) * 100, 4)
        res["overlap_pct"] = round(ov / N * 100, 1)
        res["before_window_pct"] = round(bef / N * 100, 1)
        res["after_refreeze_pct"] = round(aft / N * 100, 1)
        res["step2_visible_median"] = round(float(np.median(vis)), 1) if vis else None
        ed = [
            int(first_early[i]) - int(step2_t[i])
            for i in range(N)
            if first_early[i] >= 0
        ]
        res["early_after_steps_pct"] = round(len(ed) / N * 100, 1)
        res["early_delay2_median"] = round(float(np.median(ed)), 1) if ed else None
    return res


# ═══════════════════════════════════════════════════════════════════════════
# 2. 동결 시작 시점 Q 교정 — 동결(t_fz) 뒤 한 블록 지난 창에서 계단 크기 분포
# ═══════════════════════════════════════════════════════════════════════════


def _vq(v: np.ndarray) -> dict[str, float]:
    return {
        "q05": round(float(np.quantile(v, 0.05)), 2),
        "q50": round(float(np.quantile(v, 0.50)), 2),
        "q95": round(float(np.quantile(v, 0.95)), 2),
        "min": round(float(v.min()), 2),
        "max": round(float(v.max()), 2),
    }


def _pass_rates36(q: np.ndarray) -> dict[str, float]:
    return {f"{th:.0f}": round(float((q >= th).mean() * 100), 1) for th in FS_QTHS}


def calibration38(seed: int) -> dict[str, Any]:
    """동결 시작 Q — 계단 t0=1,000 뒤 동결(t_fz=1,050) 한 블록 뒤 [1,060, 1,060+n) 의
    평균을 계단 앞 기준선 창 [800, 1,000) 통계와 견준 Δᵀ inv Δ 의 분포.

    체크는 25틱 격자다 — n=15(t_fz+25) · 40 · 65 · 90 · 115 · 140 · 165 · 190.
    P_SAFE 25 면 첫 문(체크)은 n=40 이다. 각 행에 문턱 6·8·10·12 통과율과 문턱표별
    통과율(fs10 · fs8 · fsr · conf · conf65)을 붙이고, 세기별로 수명 200틱 안에서
    문턱표(과 연속 확인 K)가 승격을 부르는 비율(promo %)을 따로 적는다.
    """
    rng = np.random.default_rng(seed)
    idx = np.arange(CAL36_N)
    sched = (
        ("fs10", ((40, 10.0),)),
        ("fs8", ((40, 8.0),)),
        ("fsr", RAMP_STAGES),
        ("conf", CONF_STAGES),
        ("conf65", CONF65_STAGES),
    )
    promo_defs = (
        ("fs10", "fs10", 1),
        ("fs8", "fs8", 1),
        ("fsr", "fsr", 1),
        ("conf_k1", "conf", 1),
        ("conf", "conf", CONF_K),
        ("conf_k3", "conf", CONF_K3),
        ("fsr_k2", "fsr", CONF_K),
        ("conf65_k2", "conf65", CONF_K),
        ("fs8_k2", "fs8", CONF_K),
    )
    out: dict[str, Any] = {
        "n": CAL36_N,
        "t": CAL36_T,
        "t0": CAL36_T0,
        "tfz": CAL36_TFZ,
        "skip": FS_SKIP,
        "amps": list(CAL36_AMPS),
        "ns": list(CAL38_NS),
        "qths": list(FS_QTHS),
        "ramp_stages": [list(x) for x in RAMP_STAGES],
        "conf_stages": [list(x) for x in CONF_STAGES],
        "conf65_stages": [list(x) for x in CONF65_STAGES],
        "q8_stages": [list(x) for x in Q8_STAGES],
        "conf_k": CONF_K,
        "conf_k3": CONF_K3,
        "schedules": [
            {"key": k, "stages": [list(x) for x in st]} for k, st in sched
        ],
        "promo_defs": [
            {"key": k, "sched": sk, "k": kk} for k, sk, kk in promo_defs
        ],
        "rows": [],
        "promo": [],
    }
    p0 = CAL36_TFZ + FS_SKIP
    th_map = dict(sched)
    for a in CAL36_AMPS:
        z = D25.gen_ar1(rng, CAL36_N, CAL36_T, PHI)
        if a > 0:
            z[:, CAL36_T0 :, 0] += a
        cs1, cs2 = D25.rolling_sums(z)
        m_pre, inv_pre = C27.D26.win_stats(cs1, cs2, CAL36_T0, W0, idx)
        qm = np.empty((CAL36_N, len(CAL38_NS)))
        for j, n in enumerate(CAL38_NS):
            post = (cs1[:, p0 + n] - cs1[:, p0]) / n - m_pre
            q = np.einsum("ni,nij,nj->n", post, inv_pre, post)
            qm[:, j] = q
            row: dict[str, Any] = {"amp": a, "n": n, **_vq(q)}
            row["pass"] = _pass_rates36(q)
            row["pass_th"] = {}
            for k, st in sched:
                th = float(ramp_threshold(n, st))
                row["pass_th"][k] = (
                    None
                    if not np.isfinite(th)
                    else round(float((q >= th).mean() * 100), 1)
                )
            out["rows"].append(row)
        for key, sk, kk in promo_defs:
            stages = th_map[sk]
            promo = 0
            for i in range(CAL36_N):
                streak = 0
                ok = False
                for j, n in enumerate(CAL38_NS):
                    if n < FS_P_SAFE:
                        continue
                    th = float(ramp_threshold(n, stages))
                    if np.isfinite(th) and float(qm[i, j]) >= th:
                        streak += 1
                        if streak >= kk:
                            ok = True
                            break
                    else:
                        streak = 0
                promo += int(ok)
            out["promo"].append(
                {
                    "amp": a,
                    "key": key,
                    "k": kk,
                    "promo_pct": round(promo / CAL36_N * 100, 1),
                }
            )
    return out


# ═══════════════════════════════════════════════════════════════════════════
# 3. 세기(gap 700) · 큰 계단 경계(3.0σ) · 단일 계단 · 되돌림 · 폐루프 · 분산
# ═══════════════════════════════════════════════════════════════════════════


def _gap_seed(seed: int, gap: int) -> int:
    """32~35편과 같은 gap 스트림 씨드 — gap 1,000 이면 seed + 500."""
    return seed + 500 + (gap - 1000)


def strength38(
    seed: int, amps: tuple[float, ...] | None = None
) -> dict[str, Any]:
    """gap 700틱 · 두 번째 계단 1.0/1.5/2.0/3.0σ × 10정책(35편과 같은 스트림)."""
    use = AMP32 if amps is None else amps
    rows: list[dict[str, Any]] = []
    for amp in use:
        rng = np.random.default_rng(_gap_seed(seed, STRENGTH_GAP32))
        z, step_t, _clear_t, step2_t = gap_stream(
            STRENGTH_GAP32, rng, N_C, amp2=amp
        )
        for policy in STRENGTH_POL38:
            r = run_policy38(z, step_t, policy, None, step2_t)
            r["scenario"] = f"step_two_g{STRENGTH_GAP32}_amp{amp:.1f}"
            r["gap"] = STRENGTH_GAP32
            r["amp2"] = amp
            rows.append(r)
    return {
        "rows": rows,
        "amps": [float(a) for a in use],
        "policies": list(STRENGTH_POL38),
        "gap": STRENGTH_GAP32,
        "T": T_C,
        "N": N_C,
    }


def boundary38(
    seed: int,
    gaps: tuple[int, ...] | None = None,
    amp: float = LARGE_AMP35,
    policies: tuple[str, ...] = CORE38,
) -> dict[str, Any]:
    """gap 300~1,500틱 × 정책 — 35편과 같은 gap 씨드, 계단 세기 3.0σ."""
    gaps_use = GAPS32 if gaps is None else gaps
    rows: list[dict[str, Any]] = []
    for gap in gaps_use:
        rng = np.random.default_rng(_gap_seed(seed, gap))
        z, step_t, _clear_t, step2_t = gap_stream(gap, rng, N_C, amp2=amp)
        for policy in policies:
            r = run_policy38(z, step_t, policy, None, step2_t)
            r["scenario"] = f"step_two_g{gap}_amp{amp:.1f}"
            r["gap"] = gap
            r["amp2"] = amp
            rows.append(r)
    return {
        "rows": rows,
        "gaps": [int(g) for g in gaps_use],
        "policies": list(policies),
        "amp": float(amp),
        "T": T_C,
        "N": N_C,
    }


def single_stream37(
    amp: float, rng: np.random.Generator, n: int
) -> tuple[np.ndarray, np.ndarray]:
    """계단 하나(+ampσ, 영구)가 t1 ∈ [1800, 2200) 에 오는 스트림 — step_single."""
    z = D25.gen_ar1(rng, n, T_C, PHI)
    lo, hi = SINGLE_T_RANGE
    t1 = rng.integers(lo, hi, size=n)
    for i in range(n):
        z[i, t1[i] :, 0] += amp
    return z, t1


def single38(
    seed: int, amps: tuple[float, ...] | None = None
) -> dict[str, Any]:
    """단일 계단 2.0/2.5/3.0σ × 7정책 — 동결을 부른 계단 하나가 승격되는지."""
    use = SINGLE_AMPS if amps is None else amps
    rows: list[dict[str, Any]] = []
    for amp in use:
        rng = np.random.default_rng(seed + 900 + int(amp * 10))
        z, t1 = single_stream37(amp, rng, N_C)
        for policy in CORE38:
            r = run_policy38(z, t1, policy, None, None)
            r["scenario"] = f"step_single_amp{amp:.1f}"
            r["amp2"] = amp
            rows.append(r)
    return {
        "rows": rows,
        "amps": [float(a) for a in use],
        "policies": list(CORE38),
        "T": T_C,
        "N": N_C,
    }


def revert38(
    seed: int, amps: tuple[float, ...] | None = None
) -> dict[str, Any]:
    """되돌림 2세기 × 7정책 — 35편과 같은 스트림(t1 +2σ · t2 = t1+700 · 800틱 뒤)."""
    use = REVERT_AMPS if amps is None else amps
    rows: list[dict[str, Any]] = []
    for amp in use:
        rng = np.random.default_rng(_gap_seed(seed, REVERT_GAP) + int(amp * 10))
        z, t1, t3, t2 = S35.revert_stream35(amp, rng, N_C)
        for policy in CORE38:
            r = run_policy38(z, t1, policy, t3, t2)
            r["scenario"] = f"step_revert_amp{amp:.1f}"
            r["amp2"] = amp
            rows.append(r)
    return {
        "rows": rows,
        "amps": [float(a) for a in use],
        "policies": list(CORE38),
        "gap": REVERT_GAP,
        "revert_len": REVERT_LEN,
        "T": T_C,
        "N": N_C,
    }


def loop38(seed: int, indices: tuple[int, ...] | None = None) -> dict[str, Any]:
    """폐루프 8시나리오 × 7정책 — 35편과 같은 씨드·스트림(조각내면 시나리오 번호)."""
    rows: list[dict[str, Any]] = []
    use = range(len(LOOP_SCEN)) if indices is None else indices
    for si in use:
        scen = LOOP_SCEN[si]
        rng = np.random.default_rng(seed + 100 * si)
        z, step_t, clear_t, step2_t = F29.loop_stream29(scen, rng, N_C)
        for policy in CORE38:
            r = run_policy38(
                z, step_t if step_t[0] >= 0 else None, policy, clear_t, step2_t
            )
            r["scenario"] = scen
            rows.append(r)
    return {
        "rows": rows,
        "scenarios": list(LOOP_SCEN),
        "policies": list(CORE38),
        "T": T_C,
        "N": N_C,
    }


def varfreeze38(
    seed: int, names: tuple[str, ...] | None = None
) -> dict[str, Any]:
    """동결 중 분산 드리프트 3시나리오 × 7정책 — 35편 스트림 그대로."""
    use = VF_SCEN if names is None else names
    rows: list[dict[str, Any]] = []
    for si, scen in enumerate(VF_SCEN):
        if scen not in use:
            continue
        rng = np.random.default_rng(seed + 100 * si)
        z, step_t, _clear_t, step2_t = M34.varfreeze_stream34(scen, rng, N_C)
        for policy in CORE38:
            r = run_policy38(z, step_t, policy, None, step2_t)
            r["scenario"] = scen
            rows.append(r)
    return {
        "rows": rows,
        "scenarios": [s for s in VF_SCEN if s in use],
        "policies": list(CORE38),
        "T": T_C,
        "N": N_C,
    }


# ═══════════════════════════════════════════════════════════════════════════
# 4. 실행
# ═══════════════════════════════════════════════════════════════════════════


def _skeleton(seed: int) -> dict[str, Any]:
    """환경 · 씨드 · 상수 · 표본 수 · 결정론 지문 — 모든 조각에 같은 꼴로 붙는다."""
    eig = np.sort(np.linalg.eigvalsh(R_CORR))
    zc = D25.gen_ar1(np.random.default_rng(seed + 7), 64, 300, 0.6)
    lag1 = float((zc[:, 1:] * zc[:, :-1]).sum() / (zc[:, :-1] ** 2).sum())
    zd = D25.gen_ar1(np.random.default_rng(seed + 13), 16, 120, PHI)
    fp = {
        "d2_mean_16x120": round(float(D25.d2_with_true_cov(zd).mean()), 6),
        "lag1_mean": round(
            float(
                np.mean(
                    (zd[:, 1:] * zd[:, :-1]).sum(axis=(1, 2))
                    / (zd[:, :-1] ** 2).sum(axis=(1, 2))
                )
            ),
            6,
        ),
    }
    return {
        "env": {
            "machine": platform.machine(),
            "platform": platform.platform(),
            "python": platform.python_version(),
            "numpy": np.__version__,
            "cpu": os.cpu_count(),
        },
        "seeds": {
            "base": seed,
            "calibration": seed + 700,
            "boundary": seed + 400,
            "strength": seed + 400,
            "single": seed + 900,
            "revert": seed + 400,
            "loop": seed + 300,
            "varfreeze": seed + 600,
        },
        "constants": {
            "D": D,
            "phi": PHI,
            "W": W0,
            "V": V0,
            "L": L0,
            "thr_w200": round(THR, 4),
            "blk_l": BLK_L,
            "blk_b": BLK_B,
            "th_pre": TH_PRE,
            "th_var": TH_VAR,
            "fr_th15": FR_TH15,
            "th_track": TH_TRACK,
            "th_jump": TH_JUMP,
            "th_split": TH_SPLIT,
            "split_blocks": SPLIT_BLOCKS,
            "check_c": CHECK_C,
            "clear_thr": round(CLEAR_THR, 2),
            "h_allow": H_ALLOW,
            "m_vis": M_VIS,
            "quiet_min": QUIET_MIN,
            "confirm_ev": CONFIRM_EV,
            "lifetime_f": 1200,
            "warm": WARM,
            "t_c": T_C,
            "n_c": N_C,
            "pre_gaps": list(GAPS32),
            "pre_amp": list(AMP32),
            "strength_gap": STRENGTH_GAP32,
            "early_margin": EARLY_MARGIN,
            "early_min": EARLY_MIN,
            "early_qcl": EARLY_QCL,
            "q_th": Q_TH,
            "p_safe": P_SAFE,
            "promo_modes": list(PROMO_MODES),
            "fs_q_th": FS_Q_TH,
            "fs_p_safe": FS_P_SAFE,
            "fs_q_ths": list(FS_QTHS),
            "fs_safes": list(FS_SAFES),
            "fs_modes": list(FS_MODES),
            "fs_skip": FS_SKIP,
            "fs_horizon": FS_HORIZON,
            "ramp_stages": [list(x) for x in RAMP_STAGES],
            "ramp2_stages": [list(x) for x in RAMP2_STAGES],
            "ramp3_stages": [list(x) for x in RAMP3_STAGES],
            "ramp_horizon": RAMP_HORIZON,
            "h400_horizon": H400_HORIZON,
            "ramp_min_n": RAMP_MIN_N,
            "ramp_ths": list(RAMP_THS),
            "conf_stages": [list(x) for x in CONF_STAGES],
            "conf65_stages": [list(x) for x in CONF65_STAGES],
            "q8_stages": [list(x) for x in Q8_STAGES],
            "conf_k": CONF_K,
            "conf_k3": CONF_K3,
            "rec_pol": REC38,
            "core_pol": list(CORE38),
            "strength_pol": list(STRENGTH_POL38),
            "large_amp": LARGE_AMP35,
            "revert_gap": REVERT_GAP,
            "revert_len": REVERT_LEN,
            "revert_amps": list(REVERT_AMPS),
            "single_amps": list(SINGLE_AMPS),
            "single_t_range": list(SINGLE_T_RANGE),
            "cal_amps": list(CAL36_AMPS),
            "cal_ns": list(CAL38_NS),
            "cal_n": CAL36_N,
            "cal_t": CAL36_T,
            "cal_t0": CAL36_T0,
            "cal_tfz": CAL36_TFZ,
            "vf_scen": list(VF_SCEN),
        },
        "setup": {
            "r_eig": [round(float(x), 4) for x in eig],
            "ar1_check": {"lag1": round(lag1, 4)},
            "sizes": {
                "n_cal": CAL36_N,
                "n_cal_amps": len(CAL36_AMPS),
                "n_cal_ns": len(CAL38_NS),
                "n_boundary_gaps": len(GAPS32),
                "n_strength_amps": len(AMP32),
                "n_strength_policies": len(STRENGTH_POL38),
                "n_single_amps": len(SINGLE_AMPS),
                "n_core_policies": len(CORE38),
                "n_loop_scenarios": len(LOOP_SCEN),
                "n_vf_scenarios": len(VF_SCEN),
                "N_C": N_C,
                "T_C": T_C,
            },
        },
        "samples": {
            "calibration_streams": CAL36_N * len(CAL36_AMPS),
            "calibration_checks": CAL36_N * len(CAL36_AMPS) * len(CAL38_NS),
            "strength_ticks": len(AMP32) * len(STRENGTH_POL38) * N_C * (T_C - W0),
            "boundary_ticks": len(GAPS32) * len(CORE38) * N_C * (T_C - W0),
            "single_ticks": len(SINGLE_AMPS) * len(CORE38) * N_C * (T_C - W0),
            "revert_ticks": len(REVERT_AMPS) * len(CORE38) * N_C * (T_C - W0),
            "loop_ticks": len(LOOP_SCEN) * len(CORE38) * N_C * (T_C - W0),
            "varfreeze_ticks": len(VF_SCEN) * len(CORE38) * N_C * (T_C - W0),
        },
        "determinism": fp,
    }


def _floats(txt: str) -> tuple[float, ...]:
    return tuple(float(x) for x in txt.split(","))


def run_all(seed: int = 291001, only: list[str] | None = None) -> dict[str, Any]:
    """전체 실험을 돌린다. only 로 조각을 고를 수 있다(긴 실행을 나눌 때).

    only 토큰: "cal" · "str" · "str:1.0,2.0" · "bnd:300,400" · "single" ·
               "single:2.0" · "rev" · "loop:0,1" · "varf:var_step".
    """
    t0 = time.perf_counter()
    res = _skeleton(seed)
    done: list[str] = []
    default_parts = ["cal", "str", "bnd", "single", "rev", "loop", "varf"]
    for tok in only if only is not None else default_parts:
        if tok == "cal":
            res["calibration"] = calibration38(seed + 700)
            done.append(tok)
        elif tok == "str" or tok.startswith("str:"):
            amps = AMP32 if ":" not in tok else _floats(tok.split(":", 1)[1])
            res["strength"] = strength38(seed + 400, amps)
            done.append(tok)
        elif tok == "bnd" or tok.startswith("bnd:"):
            gaps3 = (
                GAPS32
                if ":" not in tok
                else tuple(int(x) for x in tok.split(":", 1)[1].split(","))
            )
            res["boundary"] = boundary38(seed + 400, gaps3, LARGE_AMP35, CORE38)
            done.append(tok)
        elif tok == "single" or tok.startswith("single:"):
            amps = (
                SINGLE_AMPS
                if ":" not in tok
                else _floats(tok.split(":", 1)[1])
            )
            res["single"] = single38(seed, amps)
            done.append(tok)
        elif tok == "rev" or tok.startswith("rev:"):
            ramps = (
                REVERT_AMPS if ":" not in tok else _floats(tok.split(":", 1)[1])
            )
            res["revert"] = revert38(seed + 400, ramps)
            done.append(tok)
        elif tok == "loop" or tok.startswith("loop:"):
            idxs = (
                None
                if ":" not in tok
                else tuple(int(x) for x in tok.split(":", 1)[1].split(","))
            )
            res["loop"] = loop38(seed + 300, idxs)
            done.append(tok)
        elif tok == "varf" or tok.startswith("varf:"):
            names = (
                None
                if ":" not in tok
                else tuple(tok.split(":", 1)[1].split(","))
            )
            res["varfreeze"] = varfreeze38(seed + 600, names)
            done.append(tok)
        else:
            raise ValueError(tok)
    res["parts"] = done
    res["runtime_s"] = round(time.perf_counter() - t0, 2)
    return res


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--json", required=True)
    ap.add_argument("--seed", type=int, default=291001)
    ap.add_argument(
        "--only",
        default=None,
        help="예: cal / str:1.0,2.0 / bnd:300,400 / single:2.0 / loop:0,1 / varf",
    )
    args = ap.parse_args()
    only = None if not args.only else args.only.split(";")
    res = run_all(args.seed, only)
    out = Path(args.json)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"runtime {res['runtime_s']} s -> {out} parts {res['parts']}")
    for r in res.get("single", {}).get("rows", []):
        print(
            f"single amp{r['amp2']:.1f} {r['policy']:<19} alarm {r['alarm_pct']:7.4f} "
            f"late {r.get('late_alarm_pct')} fs {r['fs_promo_per_episode']} "
            f"q {r.get('fs_promo_q_median')} n {r.get('fs_promo_n_median')}"
        )
    for r in res.get("boundary", {}).get("rows", []):
        print(
            f"bnd gap{r['gap']} {r['policy']:<19} alarm {r['alarm_pct']:7.4f} "
            f"late2 {r.get('late2_alarm_pct')} fs {r['fs_promo_per_episode']} "
            f"promo {r['promo_per_episode']}"
        )
    for r in res.get("revert", {}).get("rows", []):
        print(
            f"rev amp{r['amp2']:.1f} {r['policy']:<19} alarm {r['alarm_pct']:7.4f} "
            f"late2 {r.get('late2_alarm_pct')} post {r.get('post_clear_alarm_pct')} "
            f"fs {r['fs_promo_per_episode']} promo {r['promo_per_episode']}"
        )
    for r in res.get("loop", {}).get("rows", []):
        print(
            f"loop {r['scenario']:<14} {r['policy']:<19} "
            f"alarm {r['alarm_pct']:7.4f} fs {r['fs_promo_per_episode']} "
            f"promo {r['promo_per_episode']}"
        )


if __name__ == "__main__":
    main()
