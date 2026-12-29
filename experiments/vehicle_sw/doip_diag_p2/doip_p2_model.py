"""차량 SW QA #28 — DoIP 진단 라우팅·P2/P2* 응답 타임아웃 감독 결함 주입 모델.

개인 학습용 합성 가상 시뮬레이션이다. 실제 차량·게이트웨이·ECU·DoIP/UDS 스택·
이더넷 장비를 쓰지 않았고, 논리 주소·타이머(P2 200 ms · P2* 1,500 ms ·
T_RA 300 ms · T_ACK 100 ms · T_CONFIRM 500 ms)와 응답 규칙은 학습용으로
단순화한 합성 규칙이다. 가상 DoIP 세그먼트 두 벌(기준·결함)을 100 ms 격자로
락스텝 대조한다.

합성 규칙 요약
- 노드: 진단기 T(0x0E80) · 게이트웨이 G(0xE000) · 대상 ECU 3대(ECM 0x0100 ·
  TCU 0x0200 · BCM 0x0300).
- 라우팅 활성화(0x0005/0x0006): T 가 G 에 0x0005 를 보내면 G 가 100 ms 뒤
  0x0006 을 돌려준다. 기본 활성화 타입 0x00 은 응답 코드 0x10(성공)으로 바로
  활성되고, 0xE0 은 1단계에서 0x11(확인 필요)을 돌려준 뒤 T 의 확인 0x0005
  (T_CONFIRM 500 ms 안)에 0x10 으로 답하는 2단계 활성화다. T 는 T_RA 300 ms
  안에 0x0006 을 받지 못하거나, 응답의 Tester LA·엔티티 LA·응답 코드가
  어긋나면 활성화 실패로 본다.
- 진단 메시지(0x8001): 활성 라우트가 있을 때만 G 가 요청을 받아 100 ms 안에
  ACK(0x8002 · 코드 0x00)를 보내고 대상 ECU 로 0x8001 을 전달한다. 라우트가
  없으면 NACK(0x8003 · 코드 0x02), 모르는 대상이면 NACK 코드 0x03 이다.
- UDS 응답 타이머(합성): 요청 뒤 P2 200 ms 안에 첫 응답(긍정 · 부정 또는
  NRC 0x78)이 와야 한다. NRC 0x78(ResponsePending)을 받으면 P2* 1,500 ms 로
  늘리고, 0x78 이 다시 오면 그 시점부터 P2* 를 다시 잰다. 0x78 은 요청당
  5회까지(합성 상한) 허용하고 6회째에 중단한다.
- 감독관: 기준·결함 세그먼트의 관측 (진단기 상태, 이번 스텝 출력)을 락스텝
  대조하고, 어긋남 구간(epoch)이 끝나면 관측 전체로 사유를 분류한다.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any

SCHEMA_VERSION = 1
MODULE_NUMBER = 28
TITLE = "차량 SW QA #28: DoIP 진단 라우팅·UDS P2/P2* 타임아웃 감독"
EXPERIMENT = "vehicle_sw/doip_diag_p2"
BASE_SEED = 20261251
DEFAULT_TRIALS = 200

# ── 합성 DoIP 진단 라우팅·응답 타이머 상수 ───────────────────────────────────

MASK64 = (1 << 64) - 1
STEP_MS = 100
ANOMALY_LATCH_MS = 300

PHASE_STEPS = 36
NUM_PHASES = 17
TOTAL_STEPS = PHASE_STEPS * NUM_PHASES
TOTAL_MS = TOTAL_STEPS * STEP_MS
WINDOW_START_STEP = 7
WINDOW_END_STEP = 29

# 합성 타이머(스텝 = 100 ms)
T_RA_MS = 300
T_CONFIRM_MS = 500
T_ACK_MS = 100
P2_MS = 200
P2STAR_MS = 1500
PENDING_MAX = 5

T_RA_STEPS = T_RA_MS // STEP_MS
T_CONFIRM_STEPS = T_CONFIRM_MS // STEP_MS
T_ACK_STEPS = T_ACK_MS // STEP_MS
P2_STEPS = P2_MS // STEP_MS
P2STAR_STEPS = P2STAR_MS // STEP_MS

RA_RSP_LATENCY_STEPS = 1
ACK_LATENCY_STEPS = 1
FWD_LATENCY_STEPS = 1
RESP_LATENCY_STEPS = 1
ROUTINE_FINAL_DELAY_STEPS = 3
INTERNAL_QUEUE_SAMPLES_PER_REQUEST = 4

# DoIP 페이로드 타입(합성 · ISO 13400-2 이름 차용)
PAYLOAD_RA_REQ = 0x0005
PAYLOAD_RA_RSP = 0x0006
PAYLOAD_DIAG = 0x8001
PAYLOAD_ACK = 0x8002
PAYLOAD_NACK = 0x8003

# 합성 논리 주소 · 노드
TESTER_LA = 0x0E80
GATEWAY_LA = 0xE000
ECM_LA = 0x0100
TCU_LA = 0x0200
BCM_LA = 0x0300
TARGETS: tuple[int, ...] = (ECM_LA, TCU_LA, BCM_LA)
ECU_ORDER: tuple[str, ...] = ("ECM", "TCU", "BCM")
NODE_NAME_BY_LA: dict[int, str] = {
    TESTER_LA: "T",
    GATEWAY_LA: "G",
    ECM_LA: "ECM",
    TCU_LA: "TCU",
    BCM_LA: "BCM",
}

# 라우팅 활성화(합성)
RA_TYPE_DEFAULT = 0x00
RA_TYPE_CENTRAL = 0xE0
RA_CODE_SUCCESS = 0x10
RA_CODE_CONFIRM = 0x11
RA_CODE_UNSUPPORTED_TYPE = 0x06

# 진단 메시지 ACK/NACK(합성)
ACK_OK = 0x00
ACK_BAD = 0x10
NACK_INVALID_SA = 0x02
NACK_UNKNOWN_TARGET = 0x03

# UDS(합성)
SID_RDBI = 0x22
SID_ROUTINE = 0x31
POS_SID_OFFSET = 0x40
NRC_RESPONSE_PENDING = 0x78
NEG_RESPONSE_SID = 0x7F
DIDS: tuple[int, ...] = (0xF187, 0xF189, 0xF18C, 0xF190)
RIDS: tuple[int, ...] = (0x0202, 0x0203, 0xFF00)
DID_POOL_NOTE = (
    "합성 DID 풀(F187·F189·F18C·F190)과 루틴 ID 풀(0202·0203·FF00)에서 시드가 고른다"
)

# 합성 진단기 상태
RA_IDLE = "IDLE"
RA_WAIT = "WAIT_RA"
RA_CONFIRM_WAIT = "CONFIRM_WAIT"
RA_ACTIVE = "ACTIVE"
RA_FAILED = "FAILED"

# ── 조작 종류 ────────────────────────────────────────────────────────────────

OP_RESET = "RESET"
OP_RA_REQ = "RA_REQ"
OP_RA_REQ_CONFIRM = "RA_REQ_CONFIRM"
OP_RA_CONFIRM = "RA_CONFIRM"
OP_DIAG_RDBI = "DIAG_RDBI"
OP_DIAG_ROUTINE = "DIAG_ROUTINE"
OP_IDLE = "IDLE"

OP_KINDS: tuple[str, ...] = (
    OP_RESET,
    OP_RA_REQ,
    OP_RA_REQ_CONFIRM,
    OP_RA_CONFIRM,
    OP_DIAG_RDBI,
    OP_DIAG_ROUTINE,
    OP_IDLE,
)

Op = tuple[str, int, int]

# ── 도메인 · 결함 시나리오 ───────────────────────────────────────────────────

DOMAIN_ORDER: tuple[str, ...] = ("RA", "ACK", "ROUTE", "P2", "P2STAR")

LIMITATION_KEY = "ecu_queue_depth_unobservable"
UNCLASSIFIED_REASON = "unclassified_mismatch"

SCENARIO_ORDER: tuple[str, ...] = (
    "ra_gateway_silent",
    "ra_wrong_response_code",
    "ra_wrong_tester_la",
    "ra_confirmation_loop",
    "ack_missing",
    "ack_wrong_code",
    "nack_for_valid_target",
    "forward_wrong_target",
    "response_wrong_source",
    "response_misrouted_tester",
    "response_missing",
    "response_after_p2",
    "response_wrong_sid",
    "pending_no_final",
    "pending_final_after_p2star",
    "pending_exceeds_max",
    LIMITATION_KEY,
)

FAULT_DOMAINS: dict[str, str] = {
    "ra_gateway_silent": "RA",
    "ra_wrong_response_code": "RA",
    "ra_wrong_tester_la": "RA",
    "ra_confirmation_loop": "RA",
    "ack_missing": "ACK",
    "ack_wrong_code": "ACK",
    "nack_for_valid_target": "ACK",
    "forward_wrong_target": "ROUTE",
    "response_wrong_source": "ROUTE",
    "response_misrouted_tester": "ROUTE",
    "response_missing": "P2",
    "response_after_p2": "P2",
    "response_wrong_sid": "P2",
    "pending_no_final": "P2STAR",
    "pending_final_after_p2star": "P2STAR",
    "pending_exceeds_max": "P2STAR",
}

FAULT_SWITCHES: tuple[str, ...] = (
    *FAULT_DOMAINS.keys(),
    LIMITATION_KEY,
)
EMPTY_FAULTS: frozenset[str] = frozenset()

COUNTER_KEYS: tuple[str, ...] = (
    "resets",
    "ra_requests",
    "ra_responses",
    "ra_active",
    "ra_fail",
    "diag_requests",
    "acks",
    "ack_bad",
    "nacks",
    "forwards",
    "diag_responses",
    "neg_78",
    "done_ok",
    "orphans",
    "tmo_ra",
    "tmo_confirm",
    "tmo_ack",
    "tmo_p2",
    "tmo_p2star",
    "pend_over",
    "resp_src",
    "resp_sid",
    "internal_queue_samples",
)


class SplitMix64:
    """결정론 64비트 PRNG(플랫폼 독립)."""

    def __init__(self, seed: int) -> None:
        self.state = seed & MASK64

    def next_u64(self) -> int:
        self.state = (self.state + 0x9E3779B97F4A7C15) & MASK64
        z = self.state
        z = ((z ^ (z >> 30)) * 0xBF58476D1CE4E5B9) & MASK64
        z = ((z ^ (z >> 27)) * 0x94D049BB133111EB) & MASK64
        return z ^ (z >> 31)


def seed_for(trial_seed: int, salt: int = 0) -> int:
    """시행 시드에서 파생한 결정론 스트림 시드."""
    mix = (trial_seed ^ ((salt + 1) * 0x9E3779B97F4A7C15)) & MASK64
    return SplitMix64(mix).next_u64()


@dataclass(frozen=True)
class DiagIdentity:
    """시드가 고르는 합성 UDS 식별자 묶음 — 읽을 DID·값, 루틴 ID·결과."""

    did: int
    did_value: int
    rid: int
    routine_result: int

    def as_dict(self) -> dict[str, str]:
        return {
            "did": f"{self.did:04X}",
            "did_value": f"{self.did_value:04X}",
            "rid": f"{self.rid:04X}",
            "routine_result": f"{self.routine_result:04X}",
        }


def pick_identity(seed: int) -> DiagIdentity:
    """시드가 고르는 합성 식별자(DID 4택 · 2바이트 값 · 루틴 ID 3택 · 결과)."""
    raw = SplitMix64(seed ^ 0x28A5000000000028).next_u64()
    did = DIDS[raw % len(DIDS)]
    did_value = (raw >> 8) & 0xFFFF
    rid = RIDS[(raw >> 24) % len(RIDS)]
    routine_result = (raw >> 32) & 0xFFFF
    return DiagIdentity(
        did=did,
        did_value=did_value,
        rid=rid,
        routine_result=routine_result,
    )


def wilson_interval_pct(
    successes: int, total: int, z: float = 1.959963984540054
) -> tuple[float, float]:
    """Wilson 95 % 신뢰구간(%)."""
    if total <= 0:
        return 0.0, 100.0
    p = successes / total
    denom = 1.0 + z * z / total
    centre = (p + z * z / (2.0 * total)) / denom
    half = z * math.sqrt(p * (1.0 - p) / total + z * z / (4.0 * total * total)) / denom
    lo = max(0.0, centre - half) * 100.0
    hi = min(1.0, centre + half) * 100.0
    return round(lo, 4), round(hi, 4)


def _node(la: int) -> str:
    name = NODE_NAME_BY_LA.get(la)
    if name is not None:
        return name
    return f"{la:04X}"


def _hex(data: tuple[int, ...]) -> str:
    return "".join(f"{b:02X}" for b in data)


@dataclass
class PendingTxn:
    """진단기 관점의 진행 중 요청 1건 — 타이머 단계(P2/P2*)와 0x78 횟수."""

    target_la: int
    sid: int
    phase: str
    cnt: int
    deadline: int


@dataclass
class Frame:
    """세그먼트 내부 전송 예약 1건 — due 스텝에 선로 라인을 내고 수신자에 건넨다."""

    due: int
    seq: int
    kind: str
    wire: str
    receiver: str
    src_la: int = 0
    dst_la: int = 0
    target_la: int = 0
    code: int = 0
    tester_la: int = 0
    entity_la: int = 0
    data: tuple[int, ...] = ()


class Segment:
    """합성 DoIP 진단 세그먼트 1벌 — 진단기 감독 상태 · 게이트웨이 라우트 · ECU."""

    def __init__(self, identity: DiagIdentity) -> None:
        self.identity = identity
        self.faults: frozenset[str] = EMPTY_FAULTS
        self.outputs: list[str] = []
        self.counters: dict[str, int] = {k: 0 for k in COUNTER_KEYS}
        self._queue: list[Frame] = []
        self._seq = 0
        self._central_requests = 0
        self._ra_confirmations = 0
        self.ra_state = RA_IDLE
        self.ra_type = RA_TYPE_DEFAULT
        self.ra_deadline: int | None = None
        self.route_active = False
        self.ack_deadline: int | None = None
        self.pending: PendingTxn | None = None
        self.result = "none"

    # ── 관측 ──
    def state_key(self) -> tuple[Any, ...]:
        pend: tuple[Any, ...] | None = None
        if self.pending is not None:
            p = self.pending
            pend = (p.target_la, p.sid, p.phase, p.cnt, p.deadline)
        return (
            self.ra_state,
            self.route_active,
            self.result,
            pend,
            self.ack_deadline,
            self.ra_deadline,
        )

    def view(self) -> tuple[tuple[Any, ...], tuple[str, ...]]:
        return (self.state_key(), tuple(self.outputs))

    def _bump(self, name: str, amount: int = 1) -> None:
        self.counters[name] += amount

    def _emit(self, line: str) -> None:
        self.outputs.append(line)

    def _schedule(
        self,
        due: int,
        kind: str,
        wire: str,
        receiver: str,
        *,
        src_la: int = 0,
        dst_la: int = 0,
        target_la: int = 0,
        code: int = 0,
        tester_la: int = 0,
        entity_la: int = 0,
        data: tuple[int, ...] = (),
    ) -> None:
        self._seq += 1
        self._queue.append(
            Frame(
                due=due,
                seq=self._seq,
                kind=kind,
                wire=wire,
                receiver=receiver,
                src_la=src_la,
                dst_la=dst_la,
                target_la=target_la,
                code=code,
                tester_la=tester_la,
                entity_la=entity_la,
                data=data,
            )
        )

    # ── 상태 변경 ──
    def _reset_state(self) -> None:
        self._queue.clear()
        self._central_requests = 0
        self._ra_confirmations = 0
        self.ra_state = RA_IDLE
        self.ra_type = RA_TYPE_DEFAULT
        self.ra_deadline = None
        self.route_active = False
        self.ack_deadline = None
        self.pending = None
        self.result = "none"
        self._bump("resets")

    def _ra_fail(self, result: str) -> None:
        self.ra_state = RA_FAILED
        self.route_active = False
        self.ra_deadline = None
        self.result = result
        self._bump("ra_fail")

    # ── 진단기: 요청 송신 ──
    def _tester_ra_request(self, step: int, ra_type: int, confirm: bool) -> None:
        self.ra_type = ra_type
        self.ra_state = RA_WAIT
        self.ra_deadline = step + T_RA_STEPS
        if confirm:
            line = "RA_REQ T>G type=E0 confirm"
        else:
            line = f"RA_REQ T>G type={ra_type:02X}"
        self._emit(line)
        self._bump("ra_requests")
        self._gateway_ra_request(step, ra_type)

    def _tester_ra_confirm(self, step: int) -> None:
        if self.ra_state != RA_CONFIRM_WAIT:
            return
        self._tester_ra_request(step, RA_TYPE_CENTRAL, confirm=True)

    def _tester_diag_request(self, step: int, target_la: int, sid: int) -> None:
        ident = self.identity
        data: tuple[int, ...]
        if sid == SID_RDBI:
            data = (
                SID_RDBI,
                (ident.did >> 8) & 0xFF,
                ident.did & 0xFF,
            )
        else:
            data = (
                SID_ROUTINE,
                0x01,
                (ident.rid >> 8) & 0xFF,
                ident.rid & 0xFF,
            )
        self.pending = PendingTxn(
            target_la=target_la,
            sid=sid,
            phase="P2",
            cnt=0,
            deadline=step + P2_STEPS,
        )
        self.ack_deadline = step + T_ACK_STEPS
        self.result = "pending"
        self._emit(f"DIAG T>{_node(target_la)} data={_hex(data)}")
        self._bump("diag_requests")
        self._gateway_diag_request(step, target_la, data)

    # ── 게이트웨이 ──
    def _gateway_ra_request(self, step: int, ra_type: int) -> None:
        faults = self.faults
        if "ra_gateway_silent" in faults:
            return
        if ra_type == RA_TYPE_CENTRAL:
            self._central_requests += 1
            if self._central_requests == 1:
                code = RA_CODE_CONFIRM
            elif "ra_confirmation_loop" in faults:
                code = RA_CODE_CONFIRM
            else:
                code = RA_CODE_SUCCESS
        else:
            code = RA_CODE_SUCCESS
        if "ra_wrong_response_code" in faults:
            code = RA_CODE_UNSUPPORTED_TYPE
        tester_la = TESTER_LA
        if "ra_wrong_tester_la" in faults:
            tester_la = TESTER_LA + 1
        entity_la = GATEWAY_LA
        if "ra_wrong_entity_la" in faults:
            entity_la = ECM_LA
        wire = f"RA_RSP G>T code={code:02X} tla={tester_la:04X} ela={entity_la:04X}"
        self._schedule(
            step + RA_RSP_LATENCY_STEPS,
            "RA_RSP",
            wire,
            "tester",
            code=code,
            tester_la=tester_la,
            entity_la=entity_la,
        )

    def _gateway_diag_request(
        self, step: int, target_la: int, data: tuple[int, ...]
    ) -> None:
        faults = self.faults
        if not self.route_active:
            wire = f"NACK G>T code={NACK_INVALID_SA:02X} tgt={_node(target_la)}"
            self._schedule(
                step + ACK_LATENCY_STEPS,
                "NACK",
                wire,
                "tester",
                code=NACK_INVALID_SA,
                target_la=target_la,
            )
            return
        if target_la not in TARGETS or "nack_for_valid_target" in faults:
            code = NACK_UNKNOWN_TARGET
            wire = f"NACK G>T code={code:02X} tgt={_node(target_la)}"
            self._schedule(
                step + ACK_LATENCY_STEPS,
                "NACK",
                wire,
                "tester",
                code=code,
                target_la=target_la,
            )
            return
        if "ack_missing" not in faults:
            ack_code = ACK_OK
            if "ack_wrong_code" in faults:
                ack_code = ACK_BAD
            wire = f"ACK G>T code={ack_code:02X} tgt={_node(target_la)}"
            self._schedule(
                step + ACK_LATENCY_STEPS,
                "ACK",
                wire,
                "tester",
                code=ack_code,
                target_la=target_la,
            )
        fwd_target = target_la
        if "forward_wrong_target" in faults:
            fwd_target = TCU_LA if target_la != TCU_LA else ECM_LA
        wire = f"FWD G>{_node(fwd_target)} data={_hex(data)}"
        self._schedule(
            step + FWD_LATENCY_STEPS,
            "FWD",
            wire,
            "ecu",
            src_la=GATEWAY_LA,
            dst_la=fwd_target,
            target_la=fwd_target,
            data=data,
        )

    # ── ECU ──
    def _ecu_receive(self, frame: Frame, step: int) -> None:
        self._bump("forwards")
        if LIMITATION_KEY in self.faults:
            self._bump(
                "internal_queue_samples",
                INTERNAL_QUEUE_SAMPLES_PER_REQUEST,
            )
        data = frame.data
        if not data:
            return
        sid = data[0]
        if sid == SID_RDBI:
            self._ecu_rdbi(step, frame.dst_la)
        elif sid == SID_ROUTINE:
            self._ecu_routine(step, frame.dst_la)

    def _ecu_rdbi(self, step: int, ecu_la: int) -> None:
        faults = self.faults
        ident = self.identity
        resp = (
            SID_RDBI + POS_SID_OFFSET,
            (ident.did >> 8) & 0xFF,
            ident.did & 0xFF,
            (ident.did_value >> 8) & 0xFF,
            ident.did_value & 0xFF,
        )
        if "response_missing" in faults:
            return
        delay = RESP_LATENCY_STEPS
        if "response_after_p2" in faults:
            delay = RESP_LATENCY_STEPS + 1
        if "response_wrong_sid" in faults:
            resp = (SID_RDBI + POS_SID_OFFSET + 1, *resp[1:])
        src_la = ecu_la
        if "response_wrong_source" in faults:
            src_la = BCM_LA
        dst_la = TESTER_LA
        if "response_misrouted_tester" in faults:
            dst_la = TESTER_LA + 1
        receiver = "tester" if dst_la == TESTER_LA else "wire"
        wire = f"DIAG {_node(src_la)}>{_node(dst_la)} data={_hex(resp)}"
        self._schedule(
            step + delay,
            "RESP",
            wire,
            receiver,
            src_la=src_la,
            dst_la=dst_la,
            data=resp,
        )

    def _schedule_routine_frame(
        self,
        due: int,
        src_la: int,
        dst_la: int,
        data: tuple[int, ...],
    ) -> None:
        wire = f"DIAG {_node(src_la)}>{_node(dst_la)} data={_hex(data)}"
        self._schedule(
            due,
            "RESP",
            wire,
            "tester",
            src_la=src_la,
            dst_la=dst_la,
            data=data,
        )

    def _ecu_routine(self, step: int, ecu_la: int) -> None:
        faults = self.faults
        ident = self.identity
        neg = (NEG_RESPONSE_SID, SID_ROUTINE, NRC_RESPONSE_PENDING)
        final = (
            SID_ROUTINE + POS_SID_OFFSET,
            0x01,
            (ident.rid >> 8) & 0xFF,
            ident.rid & 0xFF,
            (ident.routine_result >> 8) & 0xFF,
            ident.routine_result & 0xFF,
        )
        first_due = step + RESP_LATENCY_STEPS
        if "pending_exceeds_max" in faults:
            for k in range(PENDING_MAX + 1):
                self._schedule_routine_frame(first_due + k, ecu_la, TESTER_LA, neg)
            self._schedule_routine_frame(
                first_due + PENDING_MAX + ROUTINE_FINAL_DELAY_STEPS,
                ecu_la,
                TESTER_LA,
                final,
            )
            return
        self._schedule_routine_frame(first_due, ecu_la, TESTER_LA, neg)
        if "pending_no_final" in faults:
            return
        if "pending_final_after_p2star" in faults:
            self._schedule_routine_frame(
                first_due + P2STAR_STEPS + 1, ecu_la, TESTER_LA, final
            )
            return
        self._schedule_routine_frame(
            first_due + ROUTINE_FINAL_DELAY_STEPS,
            ecu_la,
            TESTER_LA,
            final,
        )

    # ── 진단기: 수신 ──
    def _tester_receive(self, frame: Frame, step: int) -> None:
        if frame.kind == "RA_RSP":
            self._tester_on_ra_rsp(frame, step)
        elif frame.kind == "ACK":
            self._tester_on_ack(frame)
        elif frame.kind == "NACK":
            self._tester_on_nack(frame)
        elif frame.kind == "RESP":
            self._tester_on_response(frame, step)

    def _tester_on_ra_rsp(self, frame: Frame, step: int) -> None:
        self._bump("ra_responses")
        if self.ra_state != RA_WAIT:
            self._emit(f"ORPHAN RA_RSP code={frame.code:02X}")
            return
        if frame.tester_la != TESTER_LA:
            self._emit(f"V RA_TLA tla={frame.tester_la:04X}")
            self._ra_fail("ra_tla")
            return
        if frame.entity_la != GATEWAY_LA:
            self._emit(f"V RA_ELA ela={frame.entity_la:04X}")
            self._ra_fail("ra_ela")
            return
        if frame.code == RA_CODE_CONFIRM:
            if self.ra_type == RA_TYPE_CENTRAL and self._ra_confirmations == 0:
                self._ra_confirmations += 1
                self.ra_state = RA_CONFIRM_WAIT
                self.ra_deadline = step + T_CONFIRM_STEPS
                return
            self._emit("RA_ABORT reason=confirm_loop")
            self._ra_fail("ra_confirm_loop")
            return
        if frame.code == RA_CODE_SUCCESS:
            if self.ra_type == RA_TYPE_CENTRAL and self._ra_confirmations == 0:
                self._emit("V RA_CONFIRM_SKIP")
                self._ra_fail("ra_confirm_skip")
                return
            self.ra_state = RA_ACTIVE
            self.route_active = True
            self.ra_deadline = None
            self.result = "ra_ok"
            self._bump("ra_active")
            return
        self._emit(f"V RA_CODE code={frame.code:02X}")
        self._ra_fail("ra_code")

    def _tester_on_ack(self, frame: Frame) -> None:
        self._bump("acks")
        self.ack_deadline = None
        if frame.code != ACK_OK:
            self._emit(f"V ACK_CODE code={frame.code:02X}")
            self._bump("ack_bad")

    def _tester_on_nack(self, frame: Frame) -> None:
        self._bump("nacks")
        self._emit(f"V NACK code={frame.code:02X}")
        self.ack_deadline = None
        self.pending = None
        self.result = "nack"

    def _tester_on_response(self, frame: Frame, step: int) -> None:
        self._bump("diag_responses")
        data = frame.data
        if self.pending is None:
            self._emit(f"ORPHAN RX tgt={_node(frame.src_la)} data={_hex(data)}")
            self._bump("orphans")
            return
        node = _node(self.pending.target_la)
        if frame.src_la != self.pending.target_la:
            self._emit(f"V RESP_SRC got={_node(frame.src_la)} want={node}")
            self.pending = None
            self.result = "resp_src"
            self._bump("resp_src")
            return
        if (
            len(data) >= 3
            and data[0] == NEG_RESPONSE_SID
            and data[1] == self.pending.sid
        ):
            nrc = data[2]
            if nrc == NRC_RESPONSE_PENDING:
                self.pending.cnt += 1
                self._bump("neg_78")
                if self.pending.cnt > PENDING_MAX:
                    self._emit(f"V PEND_OVER cnt={self.pending.cnt}")
                    self.pending = None
                    self.result = "pend_over"
                    self._bump("pend_over")
                    return
                self._emit(f"PEND tgt={node} cnt={self.pending.cnt}")
                self.pending.phase = "P2*"
                self.pending.deadline = step + P2STAR_STEPS
                return
            self._emit(f"DONE NRC={nrc:02X}")
            self.pending = None
            self.result = "nrc"
            return
        want_sid = self.pending.sid + POS_SID_OFFSET
        if data and data[0] == want_sid:
            self._emit(f"DONE OK tgt={node} sid={data[0]:02X}")
            self.pending = None
            self.result = "ok"
            self._bump("done_ok")
            return
        got_sid = data[0] if data else 0
        self._emit(f"V RESP_SID got={got_sid:02X} want={want_sid:02X}")
        self.pending = None
        self.result = "resp_sid"
        self._bump("resp_sid")

    # ── 스텝 실행 ──
    def _process_due_frames(self, step: int) -> None:
        for _ in range(256):
            idx = -1
            best: tuple[int, int] | None = None
            for i, frame in enumerate(self._queue):
                if frame.due != step:
                    continue
                key = (frame.due, frame.seq)
                if best is None or key < best:
                    best = key
                    idx = i
            if idx < 0:
                break
            frame = self._queue.pop(idx)
            self._emit(frame.wire)
            if frame.receiver == "tester":
                self._tester_receive(frame, step)
            elif frame.receiver == "ecu":
                self._ecu_receive(frame, step)

    def _check_deadlines(self, step: int) -> None:
        if self.ra_deadline is not None and step >= self.ra_deadline:
            if self.ra_state == RA_WAIT:
                self._emit("TMO RA")
                self._bump("tmo_ra")
                self._ra_fail("ra_tmo")
            elif self.ra_state == RA_CONFIRM_WAIT:
                self._emit("TMO CONFIRM")
                self._bump("tmo_confirm")
                self._ra_fail("confirm_tmo")
            self.ra_deadline = None
        if self.ack_deadline is not None and step >= self.ack_deadline:
            self.ack_deadline = None
            self._emit("V ACK_TMO")
            self._bump("tmo_ack")
        if self.pending is not None and step >= self.pending.deadline:
            node = _node(self.pending.target_la)
            if self.pending.phase == "P2":
                self._emit(f"TMO P2 tgt={node}")
                self._bump("tmo_p2")
                self.result = "tmo_p2"
            else:
                self._emit(f"TMO P2STAR tgt={node}")
                self._bump("tmo_p2star")
                self.result = "tmo_p2star"
            self.pending = None

    def step(self, op: Op, step_index: int) -> None:
        self.outputs = []
        kind, target, _arg = op
        if kind == OP_RESET:
            self._reset_state()
        elif kind == OP_RA_REQ:
            self._tester_ra_request(step_index, RA_TYPE_DEFAULT, False)
        elif kind == OP_RA_REQ_CONFIRM:
            self._tester_ra_request(step_index, RA_TYPE_CENTRAL, False)
        elif kind == OP_RA_CONFIRM:
            self._tester_ra_confirm(step_index)
        elif kind == OP_DIAG_RDBI:
            self._tester_diag_request(step_index, target, SID_RDBI)
        elif kind == OP_DIAG_ROUTINE:
            self._tester_diag_request(step_index, target, SID_ROUTINE)
        self._process_due_frames(step_index)
        self._check_deadlines(step_index)


# ── 감독관 · 사유 분류 ───────────────────────────────────────────────────────

EpochRow = tuple[int, tuple[str, ...], tuple[str, ...]]


def _side_lines(rows: list[EpochRow], side: int) -> list[tuple[int, str]]:
    out: list[tuple[int, str]] = []
    for t_ms, ref_out, flt_out in rows:
        for line in ref_out if side == 0 else flt_out:
            out.append((t_ms, line))
    return out


def _has(lines: list[tuple[int, str]], prefix: str) -> bool:
    return any(line.startswith(prefix) for _, line in lines)


def _ctx_target(ctx: str) -> str:
    for tok in ctx.split():
        if tok.startswith("tgt="):
            return tok[4:]
    return ""


def classify_epoch(ctx: str, rows: list[EpochRow]) -> str | None:
    """어긋남 구간(epoch) 관측 전체 → 합성 사유 코드 1개."""
    if not rows:
        return None
    flt = _side_lines(rows, 1)
    if _has(flt, "TMO RA"):
        return "ra_gateway_silent"
    if _has(flt, "RA_ABORT reason=confirm_loop"):
        return "ra_confirmation_loop"
    if _has(flt, "V RA_TLA"):
        return "ra_wrong_tester_la"
    if _has(flt, "V RA_ELA"):
        return "ra_wrong_entity_la"
    if _has(flt, "V RA_CODE"):
        return "ra_wrong_response_code"
    if _has(flt, "V ACK_TMO"):
        return "ack_missing"
    if _has(flt, "V ACK_CODE"):
        return "ack_wrong_code"
    if _has(flt, "V NACK"):
        return "nack_for_valid_target"
    target_node = _ctx_target(ctx)
    for _, line in flt:
        if line.startswith("FWD G>") and target_node:
            fwd_node = line[len("FWD G>") :].split(" ", 1)[0]
            if fwd_node != target_node:
                return "forward_wrong_target"
    if _has(flt, "V RESP_SRC"):
        return "response_wrong_source"
    for _, line in flt:
        if line.startswith("DIAG ") and ">" in line:
            dst = line.split(" ", 2)[1].split(">", 1)[1]
            if dst != "T":
                return "response_misrouted_tester"
    if _has(flt, "V RESP_SID"):
        return "response_wrong_sid"
    if _has(flt, "V PEND_OVER"):
        return "pending_exceeds_max"
    if _has(flt, "TMO P2STAR"):
        tmo_t = next(t for t, line in flt if line.startswith("TMO P2STAR"))
        late = any(line.startswith("DIAG ") and t > tmo_t for t, line in flt)
        if late:
            return "pending_final_after_p2star"
        return "pending_no_final"
    if _has(flt, "TMO P2"):
        has_diag = any(line.startswith("DIAG ") for _, line in flt)
        if has_diag:
            return "response_after_p2"
        return "response_missing"
    return UNCLASSIFIED_REASON


class DiagMonitor:
    """기준·결함 세그먼트 락스텝 대조 감독관 — epoch 분류 · 래치 · 복구."""

    def __init__(self) -> None:
        self.fault_counts: dict[str, int] = {}
        self.fault_times: dict[str, int] = {}
        self.fault_log: list[tuple[int, str]] = []
        self.closed_times: list[int] = []
        self.checkpoints = 0
        self.active_reason: str | None = None
        self.first_mismatch_t: int | None = None
        self.last_mismatch_t: int | None = None
        self.mismatch_times: list[int] = []
        self.epoch_count = 0
        self._epoch_open = False
        self._epoch_start: int | None = None
        self._epoch_ctx = ""
        self._epoch_rows: list[EpochRow] = []

    @property
    def epoch_open(self) -> bool:
        return self._epoch_open

    def active_domains(self) -> tuple[str, ...]:
        domains = {
            FAULT_DOMAINS[reason]
            for reason in self.fault_counts
            if reason in FAULT_DOMAINS
        }
        return tuple(sorted(domains))

    def _close_epoch(self, t_ms: int) -> list[tuple[int, str]]:
        self._epoch_open = False
        rows = self._epoch_rows
        reason = classify_epoch(self._epoch_ctx, rows) or UNCLASSIFIED_REASON
        start = self._epoch_start if self._epoch_start is not None else 0
        self.epoch_count += 1
        self.fault_counts[reason] = self.fault_counts.get(reason, 0) + len(rows)
        if reason not in self.fault_times:
            self.fault_times[reason] = start
        self.fault_log.append((start, reason))
        self.closed_times.append(t_ms)
        events = [(t, reason) for t, _r, _f in rows]
        self._epoch_rows = []
        self._epoch_start = None
        return events

    def checkpoint(
        self,
        t_ms: int,
        ctx: str,
        *,
        ref_view: tuple[tuple[Any, ...], tuple[str, ...]],
        flt_view: tuple[tuple[Any, ...], tuple[str, ...]],
    ) -> list[tuple[int, str]]:
        self.checkpoints += 1
        _ref_state, ref_out = ref_view
        _flt_state, flt_out = flt_view
        if ref_view == flt_view:
            events: list[tuple[int, str]] = []
            if self._epoch_open:
                events = self._close_epoch(t_ms)
            self.active_reason = None
            return events
        if not self._epoch_open:
            self._epoch_open = True
            self._epoch_start = t_ms
            self._epoch_ctx = ctx
            self._epoch_rows = []
            if self.first_mismatch_t is None:
                self.first_mismatch_t = t_ms
        self._epoch_rows.append((t_ms, tuple(ref_out), tuple(flt_out)))
        self.last_mismatch_t = t_ms
        self.mismatch_times.append(t_ms)
        self.active_reason = classify_epoch(self._epoch_ctx, self._epoch_rows)
        return []

    def finalize(self, t_ms: int) -> list[tuple[int, str]]:
        """실행이 끝날 때 열린 epoch 가 남아 있으면 닫는다."""
        if self._epoch_open:
            return self._close_epoch(t_ms)
        return []


def format_view(view: tuple[tuple[Any, ...], tuple[str, ...]]) -> str:
    """프로브 벡터용 관측 문자열(전체 값)."""
    state, outs = view
    out_s = " + ".join(outs) or "-"
    st_s = (
        f"ra={state[0]} route={int(bool(state[1]))} res={state[2]} "
        f"pend={state[3] if state[3] is not None else '-'}"
    )
    return f"{st_s} | out[{out_s}]"


def format_probe(view: tuple[tuple[Any, ...], tuple[str, ...]]) -> str:
    """프로브 표용 관측 — 스텝별 출력과 마지막 진단기 상태."""
    _state, outs = view
    return " + ".join(outs) if outs else "-"
