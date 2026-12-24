"""무선 FW QA #8 — 무선·임베디드 STRIDE/TARA 위협모델링 실무.

DFD(자산·신뢰 경계) → STRIDE 위협 도출 → TARA(공격 가능성 × 영향도) 위험 등급
→ QA TC·CI 게이트 매핑까지 한 번에 돌리는 모델.

무엇을 계산하나
  1. DFD: 요소 12개 · 데이터 흐름 14개 · 신뢰 경계 4개
  2. STRIDE 위협 28건(6범주 × 4축: 무선 암호화·시큐어부트·권한 제어·취약점 점검)
  3. TARA: 공격 가능성(AP 0~10 → 4단계) × 영향도(C/I/A → 4단계) = 위험 점수 1~16
  4. 커버리지: 기존 릴리스 게이트 8종 vs TARA 뒤에 붙인 7종
     — 위험 가중 커버리지, 등급별 누락, 분당 위험 감소(비용 효율)
  5. 탐지 실험: 위협별 5시드 × 60회 시도, Wilson 95 % 구간

실행
    python3 experiments/wireless/day8/threat_model.py
    python3 experiments/wireless/day8/threat_model.py --json reports/wireless-day8/threat_model.json
"""

from __future__ import annotations

import argparse
import json
import math
import os
import random
from dataclasses import asdict, dataclass, field
from pathlib import Path


def _default_out() -> Path:
    """리포 안에서 돌면 <repo>/reports/wireless-day8, 작업 폴더에서 돌면 ./reports."""
    here = Path(__file__).resolve()
    for p in here.parents:
        if (p / "experiments" / "wireless").is_dir():
            return p / "reports" / "wireless-day8"
    return here.parent / "reports"


OUT = Path(os.environ.get("WIRELESS_DAY8_OUT", _default_out()))

SEEDS = 5
ATTEMPTS = 60
BASE_SEED = 20261212

STRIDE_NAMES = {
    "S": "Spoofing",
    "T": "Tampering",
    "R": "Repudiation",
    "I": "Information disclosure",
    "D": "Denial of service",
    "E": "Elevation of privilege",
}

BANDS = ("critical", "high", "medium", "low")


# ────────────────────────────── 1. DFD ──────────────────────────────
@dataclass(frozen=True)
class Element:
    eid: str
    name: str
    kind: str  # entity / process / store
    zone: str  # 신뢰 구역


@dataclass(frozen=True)
class Flow:
    fid: str
    src: str
    dst: str
    label: str
    boundary: str  # 넘는 신뢰 경계(없으면 "")


ELEMENTS = [
    Element("EE1", "모바일 앱 / 클라우드", "entity", "외부"),
    Element("EE2", "AP · 무선 인프라", "entity", "외부"),
    Element("P1", "MAC 수신 경로(프레임 파싱)", "process", "무선 경계 안"),
    Element("P2", "네트워크 스택(IP/DTLS/TLS)", "process", "무선 경계 안"),
    Element("P3", "클라우드 에이전트(명령·텔레메트리)", "process", "앱 구역"),
    Element("P4", "OTA 에이전트(다운로드·검증·설치)", "process", "앱 구역"),
    Element("P5", "시큐어부트 ROM · 부트로더", "process", "루트 오브 트러스트"),
    Element("P6", "키 저장소(KEK/DEK·기기 인증서)", "store", "루트 오브 트러스트"),
    Element("P7", "진단·로그(UART/SWD/텔레메트리)", "process", "제조·서비스 구역"),
    Element("DS1", "NVM 설정(보안 플래그 포함)", "store", "앱 구역"),
    Element("DS2", "플래시 A/B 파티션", "store", "앱 구역"),
    Element("DS3", "로그 버퍼(PII)", "store", "앱 구역"),
]

FLOWS = [
    Flow("F1", "EE2", "P1", "802.11 관리·데이터 프레임", "TB1 RF"),
    Flow("F2", "P1", "P2", "복호화된 프레임", ""),
    Flow("F3", "EE1", "P3", "제어 명령(MQTT over TLS)", "TB2 클라우드"),
    Flow("F4", "P3", "EE1", "텔레메트리 업로드", "TB2 클라우드"),
    Flow("F5", "EE1", "P4", "OTA 이미지 매니페스트·페이로드", "TB2 클라우드"),
    Flow("F6", "P4", "DS2", "이미지 기록(A/B)", ""),
    Flow("F7", "P5", "P6", "서명 검증용 공개키 조회", ""),
    Flow("F8", "P5", "DS2", "이미지 해시·서명 확인", ""),
    Flow("F9", "P4", "DS1", "보안 플래그·부팅 카운터 갱신", ""),
    Flow("F10", "P3", "DS3", "로그 기록", ""),
    Flow("F11", "DS3", "EE1", "로그 전송", "TB2 클라우드"),
    Flow("F12", "P7", "P6", "키 프로비저닝(UART)", "TB3 제조"),
    Flow("F13", "P7", "DS1", "설정 변경(진단 명령)", "TB4 서비스"),
    Flow("F14", "P6", "P1", "세션 키 주입(4-way/GTK)", ""),
]

BOUNDARIES = [
    ("TB1 RF", "전파가 닿는 모든 것 — 인증 전에 프레임이 들어온다"),
    ("TB2 클라우드", "TLS 종단 — 서버·앱이 기기 펌웨어를 신뢰하는 경계"),
    ("TB3 제조", "공장에서만 열리는 경계 — 키가 평문으로 지나간다"),
    ("TB4 서비스", "현장 진단 — 물리 접근이 전제된다"),
]


# ────────────────────────────── 2. 위협 28건 ──────────────────────────────
@dataclass(frozen=True)
class Threat:
    tid: str
    stride: str
    axis: str
    element: str
    flow: str
    title: str
    c: int  # 기밀성 영향 0~3
    i: int  # 무결성 영향
    a: int  # 가용성 영향
    elapsed: int  # 공격 소요 시간 0(≤1주) 1(≤1개월) 2(>1개월)
    expertise: int  # 전문성 0(일반) 1(숙련) 2(전문)
    knowledge: int  # 내부 지식 0(공개) 1(제한) 2(기밀)
    window: int  # 기회 창 0(무제한) 1(보통) 2(어려움)
    equipment: int  # 장비 0(표준) 1(특수) 2(맞춤)
    manifest_p: float  # 경로를 두드릴 때 취약 상태가 드러날 확률(시도당)


THREATS = [
    # ── 무선 암호화 축 ───────────────────────────────────────────────
    Threat(
        "T01",
        "S",
        "무선 암호화",
        "P1",
        "F1",
        "AP 위장(evil twin)으로 STA를 가짜 AP에 붙인다",
        2,
        1,
        0,
        0,
        1,
        0,
        0,
        0,
        0.90,
    ),
    Threat(
        "T02",
        "T",
        "무선 암호화",
        "P1",
        "F1",
        "RSN IE 조작으로 핸드셰이크 협상 암호를 낮춘다",
        1,
        2,
        0,
        0,
        1,
        1,
        0,
        0,
        0.75,
    ),
    Threat(
        "T03",
        "I",
        "무선 암호화",
        "P1",
        "F14",
        "해제 프레임 직전 TX 큐에 남은 프레임이 평문으로 나간다",
        3,
        0,
        0,
        0,
        1,
        1,
        1,
        0,
        0.45,
    ),
    Threat(
        "T04",
        "T",
        "무선 암호화",
        "P6",
        "F14",
        "재부팅 뒤 키 슬롯 복원으로 PN이 0에서 다시 시작한다",
        1,
        3,
        0,
        0,
        2,
        2,
        2,
        1,
        0.35,
    ),
    Threat(
        "T05",
        "I",
        "무선 암호화",
        "P6",
        "F14",
        "슬립 중 GTK 갱신을 놓쳐 브로드캐스트를 평문으로 처리한다",
        3,
        0,
        1,
        0,
        1,
        1,
        1,
        0,
        0.55,
    ),
    Threat(
        "T06",
        "S",
        "무선 암호화",
        "P1",
        "F1",
        "PMF 없이 위조 deauth를 받아들여 연결을 끊는다",
        0,
        1,
        2,
        0,
        0,
        0,
        0,
        0,
        0.95,
    ),
    Threat(
        "T07",
        "I",
        "무선 암호화",
        "P7",
        "F12",
        "키 프로비저닝이 UART 평문이라 옆에서 캡처된다",
        3,
        1,
        0,
        1,
        0,
        1,
        2,
        1,
        0.80,
    ),
    # ── 시큐어부트 축 ────────────────────────────────────────────────
    Threat(
        "T08",
        "T",
        "시큐어부트",
        "P4",
        "F6",
        "검증 후 재기록 경로로 서명 확인을 우회한 이미지를 올린다",
        1,
        3,
        0,
        0,
        2,
        2,
        1,
        0,
        0.70,
    ),
    Threat(
        "T09",
        "E",
        "시큐어부트",
        "P5",
        "F8",
        "개발 모드 부트 분기가 양산 FW에 남아 서명 확인을 건너뛴다",
        1,
        3,
        0,
        0,
        1,
        1,
        0,
        0,
        0.90,
    ),
    Threat(
        "T10",
        "T",
        "시큐어부트",
        "P5",
        "F8",
        "SVN을 되돌려 알려진 취약 FW를 다시 설치한다",
        2,
        3,
        0,
        0,
        2,
        2,
        1,
        1,
        0.95,
    ),
    Threat(
        "T11",
        "T",
        "시큐어부트",
        "DS2",
        "F6",
        "전원 차단으로 메타가 깨져 검증 없이 새 슬롯으로 부팅한다",
        1,
        3,
        2,
        0,
        1,
        0,
        1,
        0,
        0.50,
    ),
    Threat(
        "T12",
        "I",
        "시큐어부트",
        "P5",
        "F8",
        "부트 로그에 키 해시·시리얼이 찍혀 서비스 로그로 나간다",
        2,
        0,
        0,
        0,
        0,
        0,
        0,
        0,
        0.95,
    ),
    # ── 권한 제어 축 ────────────────────────────────────────────────
    Threat(
        "T13",
        "E",
        "권한 제어",
        "P4",
        "F6",
        "OTA 이미지 파서가 루트로 돌아 파싱 취약점이 코드 실행이 된다",
        2,
        3,
        1,
        1,
        2,
        1,
        2,
        1,
        0.60,
    ),
    Threat(
        "T14",
        "E",
        "권한 제어",
        "P3",
        "F3",
        "토픽 ACL 오설정으로 남의 기기 명령을 구독·발행한다",
        2,
        3,
        0,
        0,
        1,
        1,
        2,
        0,
        0.85,
    ),
    Threat(
        "T15",
        "E",
        "권한 제어",
        "P7",
        "F13",
        "SWD 잠금이 풀린 채 출하돼 펌웨어를 읽고 고친다",
        3,
        3,
        1,
        2,
        2,
        2,
        2,
        2,
        0.35,
    ),
    Threat(
        "T16",
        "R",
        "권한 제어",
        "DS3",
        "F10",
        "공장초기화·키 삭제 명령이 감사로그 없이 실행된다",
        0,
        2,
        1,
        0,
        0,
        1,
        0,
        0,
        0.95,
    ),
    Threat(
        "T17",
        "E",
        "권한 제어",
        "DS1",
        "F9",
        "설정 파티션에 서명이 없어 보안 플래그를 바꾼다",
        1,
        3,
        1,
        0,
        1,
        1,
        1,
        0,
        0.85,
    ),
    # ── 취약점 점검 축 ──────────────────────────────────────────────
    Threat(
        "T18",
        "D",
        "취약점 점검",
        "P1",
        "F1",
        "deauth 플러드로 재연결 폭주를 일으켜 전력·가용성을 깎는다",
        0,
        0,
        2,
        0,
        0,
        0,
        0,
        0,
        0.95,
    ),
    Threat(
        "T19",
        "D",
        "취약점 점검",
        "P2",
        "F2",
        "지터·버스트에서 SDK 콜백이 데드라인을 넘긴다",
        0,
        1,
        2,
        0,
        0,
        1,
        0,
        0,
        0.85,
    ),
    Threat(
        "T20",
        "D",
        "취약점 점검",
        "P1",
        "F1",
        "로밍 중 미도착 구간이 길어져 제어 명령이 끊긴다",
        0,
        1,
        2,
        0,
        0,
        1,
        0,
        0,
        0.80,
    ),
    Threat(
        "T21",
        "I",
        "취약점 점검",
        "DS3",
        "F11",
        "텔레메트리에 PII가 마스킹 없이 실려 올라간다",
        2,
        0,
        0,
        0,
        0,
        0,
        0,
        0,
        0.90,
    ),
    Threat(
        "T22",
        "T",
        "취약점 점검",
        "P2",
        "F3",
        "시간을 되돌려 만료된 인증서·토큰을 통과시킨다",
        1,
        2,
        0,
        0,
        1,
        1,
        1,
        0,
        0.75,
    ),
    Threat(
        "T23",
        "S",
        "취약점 점검",
        "P6",
        "F12",
        "기기 인증서 개인키가 공용 이미지에 들어간다",
        3,
        3,
        0,
        1,
        0,
        0,
        0,
        0,
        0.95,
    ),
    Threat(
        "T24",
        "I",
        "취약점 점검",
        "P6",
        "F12",
        "플래시 덤프로 키를 추출한다(물리 접근)",
        3,
        2,
        0,
        2,
        1,
        1,
        2,
        1,
        0.30,
    ),
    Threat(
        "T25",
        "D",
        "취약점 점검",
        "DS1",
        "F9",
        "전원 차단 반복으로 부팅 카운터를 소진해 복구 모드에 가둔다",
        0,
        1,
        2,
        0,
        0,
        0,
        1,
        0,
        0.60,
    ),
    Threat(
        "T26",
        "R",
        "취약점 점검",
        "P4",
        "F6",
        "OTA 설치 이력을 조작해 이전 설치를 지운다",
        0,
        2,
        0,
        0,
        1,
        1,
        1,
        0,
        0.85,
    ),
    Threat(
        "T27",
        "T",
        "취약점 점검",
        "P7",
        "F13",
        "진단 설정 API에 인증이 없어 시큐어부트 퓨즈 상태를 바꾼다",
        1,
        3,
        1,
        1,
        1,
        1,
        1,
        0,
        0.80,
    ),
    Threat(
        "T28",
        "E",
        "취약점 점검",
        "EE1",
        "F3",
        "설정 페이지 CSRF로 보안 설정을 사용자 몰래 바꾼다",
        1,
        2,
        0,
        0,
        0,
        0,
        0,
        0,
        0.90,
    ),
]

THREAT_BY_ID = {t.tid: t for t in THREATS}


# ────────────────────────────── 3. 점수 ──────────────────────────────
def attack_potential(t: Threat) -> int:
    """ISO 21434식 공격 가능성 인자 합(0 = 가장 쉽다, 10 = 가장 어렵다)."""
    return t.elapsed + t.expertise + t.knowledge + t.window + t.equipment


def feasibility(ap: int) -> int:
    """공격 가능성 수준 1~5 (5 = 매우 높음). AP 0~10을 다섯 칸으로 나눈다."""
    if ap <= 1:
        return 5
    if ap <= 3:
        return 4
    if ap <= 5:
        return 3
    if ap <= 7:
        return 2
    return 1


def impact_points(t: Threat) -> int:
    """영향도 원점수 — 기밀성 3 · 무결성 2 · 가용성 2 가중. 0~21."""
    return 3 * t.c + 2 * t.i + 2 * t.a


def impact_level(t: Threat) -> int:
    """영향도 1~5."""
    p = impact_points(t)
    if p >= 15:
        return 5
    if p >= 10:
        return 4
    if p >= 6:
        return 3
    if p >= 3:
        return 2
    return 1


def risk_score(t: Threat) -> int:
    return impact_level(t) * feasibility(attack_potential(t))


def risk_band(score: int) -> str:
    if score >= 16:
        return "critical"
    if score >= 10:
        return "high"
    if score >= 5:
        return "medium"
    return "low"


def impact_only_rank() -> list[str]:
    """가능성을 빼고 영향도만으로 줄 세운 순서(동점은 위험 점수로)."""
    return [
        t.tid
        for t in sorted(
            THREATS, key=lambda t: (-impact_level(t), -risk_score(t), t.tid)
        )
    ]


def tara_rank() -> list[str]:
    return [t.tid for t in sorted(THREATS, key=lambda t: (-risk_score(t), t.tid))]


def wilson_interval(k: int, n: int, z: float = 1.96) -> tuple[float, float]:
    """이항 비율의 Wilson 점수 구간(%). 0/n 이라고 0 % 라고 말하지 않기 위해서."""
    if n == 0:
        return 0.0, 100.0
    p = k / n
    d = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / d
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    low = min(100.0, max(0.0, round(100 * (centre - half), 6)))
    high = min(100.0, max(0.0, round(100 * (centre + half), 6)))
    return low, high


# ────────────────────────────── 4. 테스트와 게이트 ──────────────────────────────
@dataclass(frozen=True)
class Test:
    tid: str
    name: str
    seconds: int
    targets: dict = field(default_factory=dict)  # 위협 id → 확인 품질 0~1


LEGACY = [
    Test("L1", "해제 시 TX 플러시·키 제로화 순서", 210, {"T03": 1.00}),
    Test("L2", "재키잉 PN 리셋·재생 카운터", 95, {"T04": 0.50}),
    Test("L3", "슬립 복귀 GTK 동기화", 380, {"T05": 1.00}),
    Test("L4", "로밍 미도착 구간·비콘 유실", 300, {"T20": 1.00}),
    Test("L5", "지터·버스트 데드라인", 420, {"T19": 1.00}),
    Test("L6", "OTA 전원 차단·메타 원자성", 240, {"T11": 1.00, "T25": 0.40}),
    Test("L7", "서명 변조 이미지 거부", 60, {"T08": 0.70}),
    Test("L8", "SVN 다운그레이드 차단", 40, {"T10": 1.00}),
]

TARA_ADD = [
    Test("N1", "키 프로비저닝 인증·채널 암호화", 120, {"T07": 1.00, "T23": 0.80}),
    Test("N2", "검증 후 재기록 경로 재검증", 90, {"T08": 1.00}),
    Test("N3", "개발 모드·디버그 잠금 확인", 70, {"T09": 1.00, "T15": 0.80}),
    Test("N4", "토픽 ACL 교차 기기 발행 거부", 110, {"T14": 1.00}),
    Test("N5", "설정 파티션 서명 검증", 130, {"T17": 1.00, "T27": 0.90, "T28": 0.90}),
    Test("N6", "관리 명령 감사로그·이력 검증", 80, {"T16": 1.00, "T26": 0.90}),
    Test("N7", "OTA 파서 권한 강등 확인", 60, {"T13": 1.00}),
]


def coverage(tests: list[Test]) -> dict:
    """게이트가 덮는 위협, 위험 점수 기준 커버리지, 등급별 누락."""
    quality: dict[str, float] = {}
    for t in tests:
        for tid, q in t.targets.items():
            quality[tid] = max(quality.get(tid, 0.0), q)
    total = sum(risk_score(t) for t in THREATS)
    covered = sum(risk_score(THREAT_BY_ID[tid]) * q for tid, q in quality.items())
    by_band = {b: {"total": 0, "covered": 0, "ids": []} for b in BANDS}
    for t in THREATS:
        band = risk_band(risk_score(t))
        by_band[band]["total"] += 1
        if quality.get(t.tid, 0.0) >= 0.8:  # 품질 0.8 미만은 '부분 확인'으로 본다
            by_band[band]["covered"] += 1
        else:
            by_band[band]["ids"].append(t.tid)
    mapped_categories = {THREAT_BY_ID[tid].stride for tid in quality}
    return {
        "tests": len(tests),
        "seconds": sum(t.seconds for t in tests),
        "mapped_threats": len(quality),
        "mapped_pct": round(100 * len(quality) / len(THREATS), 1),
        "risk_covered_pct": round(100 * covered / total, 1),
        "risk_total": total,
        "risk_covered": round(covered, 2),
        "risk_residual": round(total - covered, 2),
        "partial": {tid: round(q, 2) for tid, q in quality.items() if q < 0.8},
        "by_band": by_band,
        "stride_unmapped": sorted(set(STRIDE_NAMES) - mapped_categories),
        "quality": quality,
    }


def greedy_order(tests: list[Test]) -> list[Test]:
    """위험 감소 ÷ 실행 시간이 큰 TC부터 — 같은 예산에서 더 많이 덮는 순서."""
    left = list(tests)
    have: dict[str, float] = {}
    order: list[Test] = []
    total = sum(risk_score(t) for t in THREATS)
    while left:
        best, best_gain = None, -1.0
        for t in left:
            gain = 0.0
            for tid, q in t.targets.items():
                before = have.get(tid, 0.0)
                after = max(before, q)
                gain += risk_score(THREAT_BY_ID[tid]) * (after - before)
            per_min = gain / (t.seconds / 60)
            if per_min > best_gain:
                best, best_gain = t, per_min
        assert best is not None
        order.append(best)
        for tid, q in best.targets.items():
            have[tid] = max(have.get(tid, 0.0), q)
        left.remove(best)
    # 각 지점의 누적 커버리지
    curve, acc = [], {}
    covered = 0.0
    secs = 0
    for t in order:
        secs += t.seconds
        for tid, q in t.targets.items():
            before = acc.get(tid, 0.0)
            after = max(before, q)
            covered += risk_score(THREAT_BY_ID[tid]) * (after - before)
            acc[tid] = after
        curve.append(
            {
                "tests": len(curve) + 1,
                "seconds": secs,
                "pct": round(100 * covered / total, 1),
                "tid": t.tid,
            }
        )
    return order, curve


def cumulative_curve(tests: list[Test]) -> list[dict]:
    """주어진 순서 그대로 실행했을 때의 누적 커버리지."""
    total = sum(risk_score(t) for t in THREATS)
    acc: dict[str, float] = {}
    covered, secs, curve = 0.0, 0, []
    for t in tests:
        secs += t.seconds
        for tid, q in t.targets.items():
            before = acc.get(tid, 0.0)
            after = max(before, q)
            covered += risk_score(THREAT_BY_ID[tid]) * (after - before)
            acc[tid] = after
        curve.append(
            {
                "tests": len(curve) + 1,
                "seconds": secs,
                "pct": round(100 * covered / total, 1),
                "tid": t.tid,
            }
        )
    return curve


# ────────────────────────────── 5. 탐지 실험 ──────────────────────────────
def run_detection(
    tests: list[Test],
    seeds: int = SEEDS,
    attempts: int = ATTEMPTS,
    seed: int = BASE_SEED,
) -> list[dict]:
    """위협별로 시드 5 × 시도 60회. 경로가 드러나고(manifest) 단언이 잡으면(detect) 검출."""
    quality = coverage(tests)["quality"]
    rng = random.Random(seed)
    rows = []
    for t in THREATS:
        q = quality.get(t.tid, 0.0)
        p = t.manifest_p * q
        hits = 0
        per_seed = []
        for _ in range(seeds):
            k = sum(1 for _ in range(attempts) if rng.random() < p)
            per_seed.append(k)
            hits += k
        n = seeds * attempts
        low, high = wilson_interval(hits, n)
        rows.append(
            {
                "tid": t.tid,
                "risk": risk_score(t),
                "band": risk_band(risk_score(t)),
                "quality": q,
                "hits": hits,
                "trials": n,
                "rate": round(100 * hits / n, 1),
                "low": round(low, 1),
                "high": round(high, 1),
                "per_seed": per_seed,
            }
        )
    return rows


def detection_sweep(
    tid: str,
    tests: list[Test],
    attempts_list=(20, 60, 120, 240, 480),
    seeds: int = SEEDS,
    seed: int = BASE_SEED,
) -> list[dict]:
    """시도 수를 늘리면 하한이 어떻게 올라가는가(같은 취약점, 같은 테스트)."""
    t = THREAT_BY_ID[tid]
    q = coverage(tests)["quality"].get(tid, 0.0)
    p = t.manifest_p * q
    rng = random.Random(seed + 7)
    out = []
    for attempts in attempts_list:
        hits = sum(
            sum(1 for _ in range(attempts) if rng.random() < p) for _ in range(seeds)
        )
        n = seeds * attempts
        low, high = wilson_interval(hits, n)
        out.append(
            {
                "attempts": attempts,
                "trials": n,
                "rate": round(100 * hits / n, 1),
                "low": round(low, 1),
                "high": round(high, 1),
            }
        )
    return out


# ────────────────────────────── 6. 리포트 ──────────────────────────────
def build_report() -> dict:
    legacy_gate = coverage(LEGACY)
    both = LEGACY + TARA_ADD
    tara_gate = coverage(both)
    det_legacy = run_detection(LEGACY)
    det_tara = run_detection(both)
    order, greedy_curve = greedy_order(both)
    legacy_curve = cumulative_curve(LEGACY)
    legacy_then_new = cumulative_curve(both)

    bands = {b: 0 for b in BANDS}
    for t in THREATS:
        bands[risk_band(risk_score(t))] += 1

    axis = {}
    for t in THREATS:
        a = axis.setdefault(
            t.axis,
            {"total": 0, "critical": 0, "high": 0, "legacy_covered": 0, "risk": 0},
        )
        a["total"] += 1
        a["risk"] += risk_score(t)
        if risk_band(risk_score(t)) == "critical":
            a["critical"] += 1
        if risk_band(risk_score(t)) == "high":
            a["high"] += 1
        if legacy_gate["quality"].get(t.tid, 0.0) >= 0.8:
            a["legacy_covered"] += 1

    stride_dist = {k: 0 for k in STRIDE_NAMES}
    for t in THREATS:
        stride_dist[t.stride] += 1

    top10_impact = impact_only_rank()[:10]
    top10_tara = tara_rank()[:10]
    overlap = len(set(top10_impact) & set(top10_tara))

    det_by_tid_legacy = {r["tid"]: r for r in det_legacy}
    det_by_tid_tara = {r["tid"]: r for r in det_tara}
    crit_high = [
        t.tid for t in THREATS if risk_band(risk_score(t)) in ("critical", "high")
    ]

    findings = {
        "threats": len(THREATS),
        "stride": stride_dist,
        "bands": bands,
        "risk_total": legacy_gate["risk_total"],
        "legacy": legacy_gate,
        "tara": tara_gate,
        "curves": {
            "legacy": legacy_curve,
            "legacy_then_new": legacy_then_new,
            "greedy": greedy_curve,
        },
        "greedy_order": [t.tid for t in order],
        "ranking": {
            "impact_only": top10_impact,
            "tara": top10_tara,
            "overlap": overlap,
        },
        "detection": {"legacy": det_legacy, "tara": det_tara},
        "detection_sweep": detection_sweep("T04", LEGACY),
        "critical_high": crit_high,
        "legacy_detects_critical_high": sum(
            1 for tid in crit_high if det_by_tid_legacy[tid]["hits"] > 0
        ),
        "tara_detects_critical_high": sum(
            1 for tid in crit_high if det_by_tid_tara[tid]["hits"] > 0
        ),
        "zero_rate_example": next(r for r in det_legacy if r["hits"] == 0),
        "axis": axis,
        "greedy_eighty": next((c for c in greedy_curve if c["pct"] >= 80), None),
        "legacy_pct": legacy_gate["risk_covered_pct"],
        "tara_pct": tara_gate["risk_covered_pct"],
    }
    return findings


def print_report(f: dict) -> None:
    L, T = f["legacy"], f["tara"]
    print("=" * 74)
    print("무선·임베디드 STRIDE/TARA 위협모델링 — DFD → 위협 → 위험 → TC")
    print("=" * 74)
    print(
        f"DFD 요소 {len(ELEMENTS)} · 흐름 {len(FLOWS)} · 신뢰 경계 {len(BOUNDARIES)} | 위협 {f['threats']}"
    )
    print("STRIDE 분포:", " ".join(f"{k}={v}" for k, v in f["stride"].items()))
    print(
        "위험 등급:",
        " ".join(f"{k}={v}" for k, v in f["bands"].items()),
        f"| 위험 점수 합 {f['risk_total']}",
    )
    print("-" * 74)
    print(
        f"기존 게이트  {L['tests']:>2}종 {L['seconds']:>5}s | 매핑 {L['mapped_threats']}/{f['threats']}"
        f" ({L['mapped_pct']}%) | 위험 커버리지 {L['risk_covered_pct']}% | 잔여 {L['risk_residual']}"
    )
    print(
        f"TARA 게이트  {T['tests']:>2}종 {T['seconds']:>5}s | 매핑 {T['mapped_threats']}/{f['threats']}"
        f" ({T['mapped_pct']}%) | 위험 커버리지 {T['risk_covered_pct']}% | 잔여 {T['risk_residual']}"
    )
    for name, c in (("기존", L), ("TARA", T)):
        print(
            f"  {name} 등급별: "
            + " ".join(
                f"{b} {c['by_band'][b]['covered']}/{c['by_band'][b]['total']}"
                for b in BANDS
            )
        )
    print("-" * 74)
    print(
        "축별:",
        " | ".join(
            f"{k} {v['total']}건(치명 {v['critical']}·높음 {v['high']}) 기존 {v['legacy_covered']}건"
            for k, v in f["axis"].items()
        ),
    )
    print(f"영향도만 상위10 vs TARA 상위10 겹침: {f['ranking']['overlap']}/10")
    print(
        f"치명·높음 {len(f['critical_high'])}건 중 실제 검출: "
        f"기존 {f['legacy_detects_critical_high']}건 → TARA {f['tara_detects_critical_high']}건"
    )
    z = f["zero_rate_example"]
    print(
        f"0건 예시: {z['tid']} {z['hits']}/{z['trials']} = {z['rate']}% "
        f"(Wilson 95 % 상한 {z['high']}%)"
    )
    print(
        "시도 수 스윕(T04):",
        ", ".join(f"{r['attempts']}회→하한 {r['low']}%" for r in f["detection_sweep"]),
    )
    g4 = f["curves"]["greedy"][3]
    print(
        f"위험÷시간 순 greedy 4개 {g4['seconds']}s({g4['seconds'] / 60:.1f}분)에 {g4['pct']}%"
        f" — 기존 8종 29분은 {f['legacy_pct']}%"
    )
    print("=" * 74)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--json", help="리포트를 쓸 경로")
    args = ap.parse_args()
    f = build_report()
    print_report(f)
    if args.json:
        out = Path(args.json)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(
            json.dumps(
                {
                    "params": {"seeds": SEEDS, "attempts": ATTEMPTS, "seed": BASE_SEED},
                    "dfd": {
                        "elements": [asdict(e) for e in ELEMENTS],
                        "flows": [asdict(f_) for f_ in FLOWS],
                        "boundaries": [{"id": b, "why": w} for b, w in BOUNDARIES],
                    },
                    "threats": [
                        {
                            **asdict(t),
                            "ap": attack_potential(t),
                            "feasibility": feasibility(attack_potential(t)),
                            "impact": impact_level(t),
                            "risk": risk_score(t),
                            "band": risk_band(risk_score(t)),
                        }
                        for t in THREATS
                    ],
                    "tests": [asdict(t) for t in LEGACY + TARA_ADD],
                    "legacy_ids": [t.tid for t in LEGACY],
                    "findings": f,
                },
                ensure_ascii=False,
                indent=1,
            )
        )
        print("wrote", out)


if __name__ == "__main__":
    main()
