"""차량 SW QA #30 — 다중 노드 CAN NM 경합·NM PDU 페이로드 비트 검증 결함 주입 모델.

개인 학습용 합성 가상 시뮬레이션이다. 실제 차량·ECU·CAN 트랜시버·CANoe·AUTOSAR
CanNm 스택·ISO 11898-1 하드웨어를 쓰지 않았고, NM 상태 5종·타이머(메시지 주기
500 ms · 반복 메시지 600 ms · NM 타임아웃 1,500 ms · 대기 슬립 500 ms)·NM PDU
페이로드 배치(바이트 0 소스 ID · 바이트 1 제어 비트 벡터 · 길이 8)·중재(슬롯 0→3
우선순위, 패배 노드는 다음 스텝 재시도)·오류 카운터(TEC·REC +8 · ERROR_PASSIVE
127 · 성공 송신 TEC -1 · 성공 수신 REC -1)는 학습용으로 단순화한 합성 규칙이다.

합성 NM PDU (8바이트)
- 바이트 0: 소스 노드 ID(합성 주소 풀 4택: 노드 A 0x21·0x24·0x2A·0x31, 피어 0x22·
  0x23·0x25·0x26 중 3택)
- 바이트 1: 제어 비트 벡터 — bit0 RMR(반복 메시지 요청) · bit1 AWB(능동 기동) ·
  bit2 PNI(부분 네트워크 정보) · bit3~7 예약(0 이어야 한다). PNI 는 이 모델에서
  켜지 않는다.
- 바이트 2~7: 합성 VIN 꼬리(시드가 고른 2바이트를 채움)
- 길이 8. RM 에서는 RMR=1, NO·RS 에서는 RMR=0. 로컬 기동(능동) 뒤 첫 NM PDU 에만
  AWB=1, 수동 기동(피어 NM PDU 수신)에는 AWB=0.

합성 버스 (노드 4개 = 감독 슬롯 0 · 피어 슬롯 1~3)
- NM CAN ID = 0x400 + 슬롯 × 0x10 + (주소 & 0x0F) 이라 슬롯 0 이 항상 가장 낮다.
  같은 스텝에 송신을 요청한 노드가 여럿이면 슬롯이 가장 낮은 노드가 이기고, 진
  노드는 ARB_LOST 를 남기고 다음 스텝에 다시 시도한다(성공할 때까지 주기 마감을
  미루지 않는다).
- 이긴 노드의 프레임을 나머지 노드가 같은 스텝에 수신한다. 수신 노드는 NM 타임아웃
  1,500 ms 를 갱신하고, REC 가 양수면 1 깎고, BUS_SLEEP·PREPARE_BUS_SLEEP 이면
  수동 기동(RM)으로 깨어나며, NO·READY_SLEEP 에서 RMR=1 을 받으면 RM 으로 재진입한다.
- 수신 오류 버스트(RX_ERR) 1회는 4건 × REC +8 = +32 다(합성). TEC > 127 또는
  REC > 127 이면 ERROR_PASSIVE, 둘 다 127 이하이면 ERROR_ACTIVE 다. 성공 송신은
  TEC 를 1, 성공 수신은 REC 를 1 깎는다(0 아래로는 안 내려간다).

감독관은 기준 버스와 결함 버스의 관측 (노드별 NM 상태·오류 상태·TEC·REC·요청,
이번 스텝의 출력 줄)을 100 ms 락스텝 대조하고, 어긋남 구간(epoch)이 끝나면 관측
전체로 사유를 하나 분류한다.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

SCHEMA_VERSION = 1
MODULE_NUMBER = 30
TITLE = "차량 SW QA #30: 다중 노드 NM 경합과 NM PDU 페이로드 비트 검증"
EXPERIMENT = "vehicle_sw/nm_contention"
BASE_SEED = 20261253
DEFAULT_TRIALS = 200

# ── 합성 타임라인·버스 상수 ──────────────────────────────────────────────────

MASK64 = (1 << 64) - 1
STEP_MS = 100
ANOMALY_LATCH_MS = 300

PHASE_STEPS = 36
NUM_PHASES = 17
TOTAL_STEPS = PHASE_STEPS * NUM_PHASES
TOTAL_MS = TOTAL_STEPS * STEP_MS
WINDOW_START_STEP = 7
WINDOW_END_STEP = 29

NUM_NODES = 4
RECENT_STEPS = 8

# 합성 NM 타이머(스텝 = 100 ms)
NM_MSG_CYCLE_MS = 500
NM_REPEAT_MS = 600
NM_TIMEOUT_MS = 1500
NM_WAIT_BUS_SLEEP_MS = 500

NM_MSG_CYCLE_STEPS = NM_MSG_CYCLE_MS // STEP_MS
NM_REPEAT_STEPS = NM_REPEAT_MS // STEP_MS
NM_TIMEOUT_STEPS = NM_TIMEOUT_MS // STEP_MS
NM_WAIT_BUS_SLEEP_STEPS = NM_WAIT_BUS_SLEEP_MS // STEP_MS

# 합성 오류 카운터
ERR_COUNTER_STEP = 8
RX_ERR_BURST_COUNT = 4
TEC_PASSIVE_TH = 127
REC_PASSIVE_TH = 127
TX_SUCCESS_TEC_DEC = 1
RX_SUCCESS_REC_DEC = 1

# 합성 NM PDU
PDU_LEN = 8
PDU_LEN_SHORT = 6
CBV_RMR = 0x01
CBV_AWB = 0x02
CBV_PNI = 0x04
CBV_RESERVED_MASK = 0xF8
RESERVED_LEAK_BIT = 0x08
WRONG_SRC_OFFSET = 0x40
WRONG_SRC_FLOOR = 0x40
NM_ID_BASE = 0x400
SLOT_ID_STRIDE = 0x10

# 합성 NM 상태 5종
NM_BUS_SLEEP = "BS"
NM_PREPARE_BUS_SLEEP = "PBS"
NM_REPEAT_MESSAGE = "RM"
NM_NORMAL_OPERATION = "NO"
NM_READY_SLEEP = "RS"
NM_STATES: tuple[str, ...] = (
    NM_BUS_SLEEP,
    NM_PREPARE_BUS_SLEEP,
    NM_REPEAT_MESSAGE,
    NM_NORMAL_OPERATION,
    NM_READY_SLEEP,
)
NM_AWAKE: tuple[str, ...] = (
    NM_REPEAT_MESSAGE,
    NM_NORMAL_OPERATION,
    NM_READY_SLEEP,
)

# 합성 오류 구속 상태 2종
ERR_ACTIVE = "ACTIVE"
ERR_PASSIVE = "PASSIVE"
ERR_STATES: tuple[str, ...] = (ERR_ACTIVE, ERR_PASSIVE)

# ── 조작 종류 ────────────────────────────────────────────────────────────────

OP_RESET = "RESET"
OP_NET_REQ_ON = "NET_REQ_ON"
OP_NET_REQ_OFF = "NET_REQ_OFF"
OP_RX_ERR = "RX_ERR"
OP_IDLE = "IDLE"

OP_KINDS: tuple[str, ...] = (
    OP_RESET,
    OP_NET_REQ_ON,
    OP_NET_REQ_OFF,
    OP_RX_ERR,
    OP_IDLE,
)

Op = tuple[str, int, int]

# ── 도메인 · 결함 시나리오 ───────────────────────────────────────────────────

DOMAIN_ORDER: tuple[str, ...] = (
    "CONTEND",
    "WAKE",
    "PAYLOAD",
    "RXERR",
)

LIMITATION_KEY = "bus_load_sample_unobservable"
UNCLASSIFIED_REASON = "unclassified_mismatch"

SCENARIO_ORDER: tuple[str, ...] = (
    "arb_lost_not_retried",
    "arb_winner_highest_id",
    "arb_lost_counts_tec",
    "arb_collision_allowed",
    "awb_missing",
    "awb_sticky",
    "passive_wake_sets_awb",
    "rmr_bit_missing",
    "rmr_bit_stuck_rs",
    "src_id_wrong",
    "reserved_bits_nonzero",
    "payload_len_short",
    "rx_error_not_counted",
    "rx_error_counts_tec",
    "rec_passive_not_entered",
    "rec_not_decrementing",
    LIMITATION_KEY,
)

FAULT_DOMAINS: dict[str, str] = {
    "arb_lost_not_retried": "CONTEND",
    "arb_winner_highest_id": "CONTEND",
    "arb_lost_counts_tec": "CONTEND",
    "arb_collision_allowed": "CONTEND",
    "awb_missing": "WAKE",
    "awb_sticky": "WAKE",
    "passive_wake_sets_awb": "WAKE",
    "rmr_bit_missing": "PAYLOAD",
    "rmr_bit_stuck_rs": "PAYLOAD",
    "src_id_wrong": "PAYLOAD",
    "reserved_bits_nonzero": "PAYLOAD",
    "payload_len_short": "PAYLOAD",
    "rx_error_not_counted": "RXERR",
    "rx_error_counts_tec": "RXERR",
    "rec_passive_not_entered": "RXERR",
    "rec_not_decrementing": "RXERR",
}

FAULT_SWITCHES: tuple[str, ...] = (
    *FAULT_DOMAINS.keys(),
    LIMITATION_KEY,
)
EMPTY_FAULTS: frozenset[str] = frozenset()

COUNTER_KEYS: tuple[str, ...] = (
    "resets",
    "local_wakes",
    "passive_wakes",
    "rm_reenters",
    "repeat_exits",
    "resumes",
    "releases",
    "timeouts",
    "sleep_enters",
    "nm_tx",
    "nm_tx_rmr",
    "nm_tx_awb",
    "nm_rx",
    "arb_lost",
    "err_rx_bursts",
    "rx_errors",
    "err_passive_enters",
    "bus_load_samples",
)

# 합성 주소 풀 — 시드가 고른다(관측 줄의 소스 ID·다이제스트에만 쓰인다)
NODE_ADDR_POOL: tuple[int, ...] = (0x21, 0x24, 0x2A, 0x31)
PEER_ADDR_POOL: tuple[int, ...] = (0x22, 0x23, 0x25, 0x26)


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
class BusIdentity:
    """시드가 고르는 합성 버스 식별자 — 노드 A 주소, 피어 3주소, VIN 꼬리."""

    node_addr: int
    peer_addrs: tuple[int, int, int]
    vin_tag: int

    def as_dict(self) -> dict[str, str]:
        peers = ",".join(f"{a:02X}" for a in self.peer_addrs)
        return {
            "node_addr": f"{self.node_addr:02X}",
            "peer_addrs": peers,
            "vin_tag": f"{self.vin_tag:04X}",
        }

    def addresses(self) -> tuple[int, int, int, int]:
        p0, p1, p2 = self.peer_addrs
        return (self.node_addr, p0, p1, p2)


def pick_identity(seed: int) -> BusIdentity:
    """시드가 고르는 합성 버스 식별자 — 노드 4택 · 피어 4택 중 3택 · VIN 꼬리."""
    raw = SplitMix64(seed ^ 0x30B0000000000030).next_u64()
    node_addr = NODE_ADDR_POOL[raw % len(NODE_ADDR_POOL)]
    pool = list(PEER_ADDR_POOL)
    peers: list[int] = []
    for i in range(3):
        j = int((raw >> (8 + 8 * i)) % len(pool))
        peers.append(pool.pop(j))
    vin_tag = (raw >> 40) & 0xFFFF
    return BusIdentity(
        node_addr=node_addr,
        peer_addrs=(peers[0], peers[1], peers[2]),
        vin_tag=vin_tag,
    )


def nm_id_for(slot: int, addr: int) -> int:
    """합성 NM CAN ID — 슬롯 × 0x10 이 하위 니블보다 커서 슬롯 순서가 우선순위다."""
    return NM_ID_BASE + slot * SLOT_ID_STRIDE + (addr & 0x0F)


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


class Node:
    """합성 NM 노드 1개 — NM 상태·타이머·오류 카운터·능동 기동 플래그."""

    def __init__(self, slot: int, addr: int) -> None:
        self.slot = slot
        self.addr = addr
        self.nm_id = nm_id_for(slot, addr)
        self.nm: str = NM_BUS_SLEEP
        self.net_req = False
        self.active_wake = False
        self.err: str = ERR_ACTIVE
        self.tec = 0
        self.rec = 0
        self.repeat_deadline: int | None = None
        self.cycle_deadline: int | None = None
        self.timeout_deadline: int | None = None
        self.wait_deadline: int | None = None

    def reset(self) -> None:
        self.nm = NM_BUS_SLEEP
        self.net_req = False
        self.active_wake = False
        self.err = ERR_ACTIVE
        self.tec = 0
        self.rec = 0
        self.repeat_deadline = None
        self.cycle_deadline = None
        self.timeout_deadline = None
        self.wait_deadline = None

    def state_key(self) -> tuple[str, str, int, int, int]:
        return (self.nm, self.err, self.tec, self.rec, int(self.net_req))


NodeState = tuple[str, str, int, int, int]
BusState = tuple[NodeState, ...]
BusView = tuple[BusState, tuple[str, ...]]
Frame = tuple[int, int, int, bool]


class Bus:
    """합성 CAN NM 버스 1벌 — 노드 4개 · 중재 · 페이로드 · 오류 카운터 · 결함 17종."""

    def __init__(self, identity: BusIdentity) -> None:
        self.identity = identity
        addrs = identity.addresses()
        self.nodes: list[Node] = [
            Node(slot, addrs[slot]) for slot in range(NUM_NODES)
        ]
        self.faults: frozenset[str] = EMPTY_FAULTS
        self.outputs: list[str] = []
        self.counters: dict[str, int] = {k: 0 for k in COUNTER_KEYS}

    # ── 관측 ──
    def state_key(self) -> BusState:
        return tuple(n.state_key() for n in self.nodes)

    def view(self) -> BusView:
        return (self.state_key(), tuple(self.outputs))

    def _bump(self, name: str, amount: int = 1) -> None:
        self.counters[name] += amount

    def _emit(self, line: str) -> None:
        self.outputs.append(line)

    # ── 상태 변경 ──
    def _reset_state(self) -> None:
        for node in self.nodes:
            node.reset()
        self._bump("resets")

    def _enter_rm(self, node: Node, step: int, *, active: bool) -> None:
        """REPEAT_MESSAGE 진입 — 반복 타이머·주기 시작, 이번 또는 다음 스텝 송신."""
        node.nm = NM_REPEAT_MESSAGE
        node.repeat_deadline = step + NM_REPEAT_STEPS
        node.cycle_deadline = step
        node.wait_deadline = None
        if node.timeout_deadline is None:
            node.timeout_deadline = step + NM_TIMEOUT_STEPS
        if active:
            node.active_wake = True

    def _frame(self, node: Node) -> Frame:
        """합성 NM PDU — (소스 ID, 제어 비트 벡터, 길이, 충돌 표시)."""
        faults = self.faults
        cbv = 0
        if node.nm == NM_REPEAT_MESSAGE and "rmr_bit_missing" not in faults:
            cbv |= CBV_RMR
        if node.nm == NM_READY_SLEEP and "rmr_bit_stuck_rs" in faults:
            cbv |= CBV_RMR
        if node.active_wake and "awb_missing" not in faults:
            cbv |= CBV_AWB
        if "reserved_bits_nonzero" in faults:
            cbv |= RESERVED_LEAK_BIT
        src = node.addr + WRONG_SRC_OFFSET if "src_id_wrong" in faults else node.addr
        length = PDU_LEN_SHORT if "payload_len_short" in faults else PDU_LEN
        return (src, cbv, length, False)

    def _emit_tx(self, frame: Frame) -> None:
        src, cbv, length, collision = frame
        line = f"TX {src:02X} cbv={cbv:02X} len={length}"
        if collision:
            line += " COLLISION"
        self._emit(line)

    def _apply_tx(self, node: Node, step: int) -> None:
        node.cycle_deadline = step + NM_MSG_CYCLE_STEPS
        if node.tec > 0:
            node.tec -= TX_SUCCESS_TEC_DEC
        if node.active_wake and "awb_sticky" not in self.faults:
            node.active_wake = False

    # ── 조작 처리 ──
    def _on_net_req_on(self, mask: int, step: int) -> None:
        for node in self.nodes:
            if not (mask >> node.slot) & 1:
                continue
            node.net_req = True
            if node.nm == NM_BUS_SLEEP:
                self._bump("local_wakes")
                self._emit(f"WAKE {node.addr:02X} local")
                self._enter_rm(node, step, active=True)
            elif node.nm == NM_PREPARE_BUS_SLEEP:
                self._bump("local_wakes")
                self._emit(f"WAKE {node.addr:02X} local")
                self._enter_rm(node, step, active=True)
            elif node.nm == NM_READY_SLEEP:
                node.nm = NM_NORMAL_OPERATION
                self._bump("resumes")
                self._emit(f"RESUME {node.addr:02X}")

    def _on_net_req_off(self, mask: int) -> None:
        for node in self.nodes:
            if not (mask >> node.slot) & 1:
                continue
            node.net_req = False
            if node.nm == NM_NORMAL_OPERATION:
                node.nm = NM_READY_SLEEP
                self._bump("releases")
                self._emit(f"RELEASE {node.addr:02X}")

    def _on_rx_err(self, mask: int) -> None:
        faults = self.faults
        for node in self.nodes:
            if not (mask >> node.slot) & 1:
                continue
            self._bump("err_rx_bursts")
            for _ in range(RX_ERR_BURST_COUNT):
                self._bump("rx_errors")
                if "rx_error_not_counted" in faults:
                    continue
                if "rx_error_counts_tec" in faults:
                    node.tec += ERR_COUNTER_STEP
                else:
                    node.rec += ERR_COUNTER_STEP
            self._emit(f"ERR rx {node.addr:02X} rec={node.rec} tec={node.tec}")

    # ── 오류 상태 ──
    def _update_err(self, node: Node) -> None:
        rec_passive = (
            node.rec > REC_PASSIVE_TH and "rec_passive_not_entered" not in self.faults
        )
        tec_passive = node.tec > TEC_PASSIVE_TH
        if tec_passive or rec_passive:
            if node.err != ERR_PASSIVE:
                node.err = ERR_PASSIVE
                self._bump("err_passive_enters")
                self._emit(
                    f"ERR_PASSIVE {node.addr:02X} tec={node.tec} rec={node.rec}"
                )
        else:
            node.err = ERR_ACTIVE

    def _update_err_all(self) -> None:
        for node in self.nodes:
            self._update_err(node)

    # ── NM 타이머 ──
    def _nm_timers(self, step: int) -> None:
        for node in self.nodes:
            if (
                node.nm == NM_REPEAT_MESSAGE
                and node.repeat_deadline is not None
                and step >= node.repeat_deadline
            ):
                node.nm = NM_NORMAL_OPERATION if node.net_req else NM_READY_SLEEP
                node.repeat_deadline = None
                self._bump("repeat_exits")
                self._emit(f"REPEAT_EXIT {node.addr:02X} to={node.nm}")
            if (
                node.nm in NM_AWAKE
                and node.timeout_deadline is not None
                and step >= node.timeout_deadline
            ):
                node.nm = NM_PREPARE_BUS_SLEEP
                node.repeat_deadline = None
                node.timeout_deadline = None
                node.wait_deadline = step + NM_WAIT_BUS_SLEEP_STEPS
                self._bump("timeouts")
                self._emit(f"NM_TMO {node.addr:02X}")
            if (
                node.nm == NM_PREPARE_BUS_SLEEP
                and node.wait_deadline is not None
                and step >= node.wait_deadline
            ):
                node.nm = NM_BUS_SLEEP
                node.wait_deadline = None
                self._bump("sleep_enters")
                self._emit(f"SLEEP_ENTER {node.addr:02X}")

    # ── 수신 ──
    def _rx(self, node: Node, cbv: int, step: int) -> None:
        self._bump("nm_rx")
        if node.rec > 0 and "rec_not_decrementing" not in self.faults:
            node.rec -= RX_SUCCESS_REC_DEC
        if node.nm in NM_AWAKE:
            node.timeout_deadline = step + NM_TIMEOUT_STEPS
        if node.nm in (NM_BUS_SLEEP, NM_PREPARE_BUS_SLEEP):
            self._bump("passive_wakes")
            self._emit(f"WAKE {node.addr:02X} passive")
            active = "passive_wake_sets_awb" in self.faults
            if active:
                node.active_wake = True
            self._enter_rm(node, step, active=False)
            return
        if node.nm in (NM_NORMAL_OPERATION, NM_READY_SLEEP) and (cbv & CBV_RMR):
            self._bump("rm_reenters")
            self._emit(f"RM_REENTER {node.addr:02X}")
            self._enter_rm(node, step, active=False)

    # ── 중재·송신 ──
    def _arbitrate(self, step: int) -> None:
        faults = self.faults
        due = [
            n
            for n in self.nodes
            if n.nm in NM_AWAKE
            and n.cycle_deadline is not None
            and step >= n.cycle_deadline
        ]
        if not due:
            return
        if "arb_winner_highest_id" in faults:
            winner = max(due, key=lambda n: n.slot)
        else:
            winner = min(due, key=lambda n: n.slot)
        losers = [n for n in due if n is not winner]
        frame = self._frame(winner)
        self._emit_tx(frame)
        self._bump("nm_tx")
        if frame[1] & CBV_RMR:
            self._bump("nm_tx_rmr")
        if frame[1] & CBV_AWB:
            self._bump("nm_tx_awb")
        self._apply_tx(winner, step)
        for node in losers:
            self._bump("arb_lost")
            self._emit(f"ARB_LOST {node.addr:02X}")
            if "arb_lost_counts_tec" in faults:
                node.tec += ERR_COUNTER_STEP
            if "arb_collision_allowed" in faults:
                self._emit_tx((*self._frame(node)[:3], True))
                self._apply_tx(node, step)
            elif "arb_lost_not_retried" in faults:
                node.cycle_deadline = step + NM_MSG_CYCLE_STEPS
        if LIMITATION_KEY in faults:
            self._bump("bus_load_samples", 1 + len(losers))
        for node in self.nodes:
            if node is winner:
                continue
            self._rx(node, frame[1], step)

    # ── 스텝 실행 ──
    def step(self, op: Op, step_index: int) -> None:
        self.outputs = []
        kind, arg1, _arg2 = op
        if kind == OP_RESET:
            self._reset_state()
            return
        step = step_index
        if kind == OP_NET_REQ_ON:
            self._on_net_req_on(arg1, step)
        elif kind == OP_NET_REQ_OFF:
            self._on_net_req_off(arg1)
        elif kind == OP_RX_ERR:
            self._on_rx_err(arg1)
        self._update_err_all()
        self._nm_timers(step)
        self._arbitrate(step)
        self._update_err_all()


# ── 감독관 · 사유 분류 ───────────────────────────────────────────────────────

EpochRow = tuple[int, tuple[str, ...], tuple[str, ...], BusState, BusState]


def _tx_records(lines: tuple[str, ...] | list[str]) -> list[Frame]:
    recs: list[Frame] = []
    for line in lines:
        if not line.startswith("TX "):
            continue
        parts = line.split()
        addr = int(parts[1], 16)
        cbv = int(parts[2].split("=", 1)[1], 16)
        length = int(parts[3].split("=", 1)[1])
        recs.append((addr, cbv, length, "COLLISION" in line))
    return recs


def _arb_addrs(lines: tuple[str, ...] | list[str]) -> list[int]:
    return [int(line.split()[1], 16) for line in lines if line.startswith("ARB_LOST ")]


def _has_passive_wake(history: tuple[str, ...], addr: int) -> bool:
    prefix = f"WAKE {addr:02X} passive"
    return any(line.startswith(prefix) for line in history)


def _max_counter(rows: list[EpochRow], side: int, key: int) -> int:
    best = 0
    for row in rows:
        states = row[3] if side == 0 else row[4]
        for node in states:
            best = max(best, node[2] if key == 2 else node[3])
    return best


def _err_differs(rows: list[EpochRow]) -> bool:
    for row in rows:
        ref_states, flt_states = row[3], row[4]
        for r_node, f_node in zip(ref_states, flt_states, strict=True):
            if r_node[1] != f_node[1]:
                return True
    return False


def _tx_addr_differs(rows: list[EpochRow]) -> bool:
    for row in rows:
        r_addrs = [f[0] for f in _tx_records(row[1])]
        f_addrs = [f[0] for f in _tx_records(row[2])]
        if r_addrs != f_addrs:
            return True
    return False


def classify_epoch(
    ctx: str,
    rows: list[EpochRow],
    history: tuple[str, ...] = (),
) -> str | None:
    """어긋남 구간(epoch) 관측 전체 → 합성 사유 코드 1개."""
    if not rows:
        return None
    flt_lines = [line for row in rows for line in row[2]]
    flt_tx = _tx_records(flt_lines)
    if any(frame[3] for frame in flt_tx):
        return "arb_collision_allowed"
    if any(frame[0] >= WRONG_SRC_FLOOR for frame in flt_tx):
        return "src_id_wrong"
    if any(frame[2] != PDU_LEN for frame in flt_tx):
        return "payload_len_short"
    if any(frame[1] & CBV_RESERVED_MASK for frame in flt_tx):
        return "reserved_bits_nonzero"
    for row in rows:
        rtx = _tx_records(row[1])
        ftx = _tx_records(row[2])
        if len(rtx) != len(ftx):
            continue
        for ref_frame, flt_frame in zip(rtx, ftx, strict=True):
            if ref_frame[0] != flt_frame[0]:
                continue
            r_rmr = bool(ref_frame[1] & CBV_RMR)
            f_rmr = bool(flt_frame[1] & CBV_RMR)
            r_awb = bool(ref_frame[1] & CBV_AWB)
            f_awb = bool(flt_frame[1] & CBV_AWB)
            if r_rmr and not f_rmr:
                return "rmr_bit_missing"
            if not r_rmr and f_rmr:
                return "rmr_bit_stuck_rs"
            if r_awb and not f_awb:
                return "awb_missing"
            if not r_awb and f_awb:
                if _has_passive_wake(history, flt_frame[0]):
                    return "passive_wake_sets_awb"
                return "awb_sticky"
    ref_tec = _max_counter(rows, 0, 2)
    flt_tec = _max_counter(rows, 1, 2)
    ref_rec = _max_counter(rows, 0, 3)
    flt_rec = _max_counter(rows, 1, 3)
    if flt_tec > ref_tec and flt_rec < ref_rec:
        return "rx_error_counts_tec"
    if flt_tec > ref_tec and flt_rec == ref_rec:
        return "arb_lost_counts_tec"
    if flt_tec == ref_tec and flt_rec < ref_rec:
        return "rx_error_not_counted"
    if flt_tec == ref_tec and flt_rec > ref_rec:
        return "rec_not_decrementing"
    if _err_differs(rows):
        return "rec_passive_not_entered"
    if _tx_addr_differs(rows):
        for row in rows:
            if len(_arb_addrs(row[1])) != len(_arb_addrs(row[2])):
                return "arb_lost_not_retried"
        return "arb_winner_highest_id"
    return UNCLASSIFIED_REASON


class NmMonitor:
    """기준·결함 버스 락스텝 대조 감독관 — epoch 분류 · 래치 · 복구."""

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
        self._epoch_history: tuple[str, ...] = ()
        self._recent: list[tuple[str, ...]] = []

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
        reason = (
            classify_epoch(self._epoch_ctx, rows, self._epoch_history)
            or UNCLASSIFIED_REASON
        )
        start = self._epoch_start if self._epoch_start is not None else 0
        self.epoch_count += 1
        self.fault_counts[reason] = self.fault_counts.get(reason, 0) + len(rows)
        if reason not in self.fault_times:
            self.fault_times[reason] = start
        self.fault_log.append((start, reason))
        self.closed_times.append(t_ms)
        events = [(t, reason) for t, _r, _f, _rs, _fs in rows]
        self._epoch_rows = []
        self._epoch_start = None
        return events

    def checkpoint(
        self,
        t_ms: int,
        ctx: str,
        *,
        ref_view: BusView,
        flt_view: BusView,
    ) -> list[tuple[int, str]]:
        self.checkpoints += 1
        ref_state, ref_out = ref_view
        flt_state, flt_out = flt_view
        events: list[tuple[int, str]] = []
        if ref_view == flt_view:
            if self._epoch_open:
                events = self._close_epoch(t_ms)
            self.active_reason = None
        else:
            if not self._epoch_open:
                self._epoch_open = True
                self._epoch_start = t_ms
                self._epoch_ctx = ctx
                self._epoch_rows = []
                self._epoch_history = tuple(
                    line for chunk in self._recent for line in chunk
                )
                if self.first_mismatch_t is None:
                    self.first_mismatch_t = t_ms
            self._epoch_rows.append(
                (t_ms, tuple(ref_out), tuple(flt_out), ref_state, flt_state)
            )
            self.last_mismatch_t = t_ms
            self.mismatch_times.append(t_ms)
            self.active_reason = classify_epoch(
                self._epoch_ctx, self._epoch_rows, self._epoch_history
            )
        self._recent.append(tuple(ref_out))
        if len(self._recent) > RECENT_STEPS:
            self._recent.pop(0)
        return events

    def finalize(self, t_ms: int) -> list[tuple[int, str]]:
        """실행이 끝날 때 열린 epoch 가 남아 있으면 닫는다."""
        if self._epoch_open:
            return self._close_epoch(t_ms)
        return []


SLOT_LABELS = ("A", "B", "C", "D")


def format_node_state(slot: int, state: NodeState) -> str:
    nm, err, tec, rec, req = state
    return (
        f"{SLOT_LABELS[slot]}:{nm}/{err}/tec={tec}/rec={rec}/req={req}"
    )


def format_state(state: BusState) -> str:
    """관측 상태 문자열 — 프로브·감독관 행 공용."""
    return " ".join(format_node_state(i, node) for i, node in enumerate(state))


def format_view(view: BusView) -> str:
    """프로브 벡터용 관측 문자열(전체 값)."""
    state, outs = view
    out_s = " + ".join(outs) or "-"
    return f"{format_state(state)} | out[{out_s}]"


def format_probe(view: BusView) -> str:
    """프로브 표용 관측 — 스텝별 출력."""
    _state, outs = view
    return " + ".join(outs) if outs else "-"


def describe_op(op: Op) -> str:
    """조작을 사람이 읽는 합성 문자열로 바꾼다."""
    kind, arg1, _arg2 = op
    if kind == OP_NET_REQ_ON:
        return f"NET_REQ_ON mask={arg1:02X}"
    if kind == OP_NET_REQ_OFF:
        return f"NET_REQ_OFF mask={arg1:02X}"
    if kind == OP_RX_ERR:
        return f"RX_ERR mask={arg1:02X}"
    return kind
