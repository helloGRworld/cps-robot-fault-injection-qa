"""차량 SW QA #29 — CAN 네트워크 관리(NM) 상태 전이·버스오프 복구 감독 결함 주입 모델.

개인 학습용 합성 가상 시뮬레이션이다. 실제 차량·ECU·CAN 트랜시버·CANoe·AUTOSAR
CanNm 스택·ISO 11898-1 하드웨어를 쓰지 않았고, NM 상태 5종·타이머(메시지 주기
500 ms · 반복 메시지 600 ms · NM 타임아웃 1,500 ms · 대기 슬립 500 ms · 느린
복구 지연 400 ms)·오류 구속 규칙(TEC/REC · 오류 능동/수동 · 버스오프)은 학습용으로
단순화한 합성 규칙이다. 가상 NM 노드 두 벌(기준·결함)을 100 ms 격자로 락스텝 대조한다.

합성 규칙 요약
- 감독 노드 A(합성 주소 풀 4택)가 CAN NM 상태 5종을 오간다 — BUS_SLEEP(BS) ·
  PREPARE_BUS_SLEEP(PBS) · REPEAT_MESSAGE(RM) · NORMAL_OPERATION(NO) ·
  READY_SLEEP(RS). 피어 B(합성 주소 풀 4택)가 보내는 NM PDU(rm 비트 0/1)와
  로컬 네트워크 요청(NET_REQ_ON/OFF)이 전이를 부른다.
- NM PDU: RM·NO·RS 에서 메시지 주기 500 ms 마다 송신, RM 에서만 rm 비트 1.
  로컬 요청(BS→RM · PBS→RM · RS→NO)과 수신(BS/PBS→RM 수동 기동, rm 비트 1 수신
  → RM 재진입)이 상태를 움직인다. RM 600 ms 뒤 요청이 있으면 NO, 없으면 RS.
  RS 에서 NM PDU 를 1,500 ms 동안 받지 못하면 PBS, PBS 에서 500 ms 뒤 BS.
- 오류 구속(합성): 송신 오류 1건마다 TEC +8(버스트 = 4건 · +32). TEC > 127 이면
  ERROR_PASSIVE, TEC > 255 면 BUS_OFF. 버스오프 동안 NM 상태·타이머를 동결하고
  NM PDU 송신을 멈춘다. 느린 복구 지연 400 ms 뒤 매 스텝 16개씩 128개의 연속
  열성 비트 열(합성 단위)을 세어 128 이 되면 TEC·REC 0 · ERROR_ACTIVE 로 복구하고
  동결했던 타이머의 남은 시간을 이어 붙인다.
- 감독관: 기준·결함 세그먼트의 관측 (NM 상태·오류 상태·카운터·요청·복구 진행,
  이번 스텝 출력)을 락스텝 대조하고, 어긋남 구간(epoch)이 끝나면 관측 전체로
  사유를 분류한다.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any

SCHEMA_VERSION = 1
MODULE_NUMBER = 29
TITLE = "차량 SW QA #29: CAN NM 상태 전이·버스오프 복구 감독"
EXPERIMENT = "vehicle_sw/nm_busoff"
BASE_SEED = 20261252
DEFAULT_TRIALS = 200

# ── 합성 CAN NM·오류 구속 상수 ──────────────────────────────────────────────

MASK64 = (1 << 64) - 1
STEP_MS = 100
ANOMALY_LATCH_MS = 300

PHASE_STEPS = 36
NUM_PHASES = 17
TOTAL_STEPS = PHASE_STEPS * NUM_PHASES
TOTAL_MS = TOTAL_STEPS * STEP_MS
WINDOW_START_STEP = 7
WINDOW_END_STEP = 29

# 합성 NM 타이머(스텝 = 100 ms)
NM_MSG_CYCLE_MS = 500
NM_REPEAT_MS = 600
NM_REPEAT_EARLY_MS = 200
NM_TIMEOUT_MS = 1500
NM_WAIT_BUS_SLEEP_MS = 500

NM_MSG_CYCLE_STEPS = NM_MSG_CYCLE_MS // STEP_MS
NM_REPEAT_STEPS = NM_REPEAT_MS // STEP_MS
NM_REPEAT_EARLY_STEPS = NM_REPEAT_EARLY_MS // STEP_MS
NM_TIMEOUT_STEPS = NM_TIMEOUT_MS // STEP_MS
NM_WAIT_BUS_SLEEP_STEPS = NM_WAIT_BUS_SLEEP_MS // STEP_MS

# 합성 오류 구속·버스오프 복구
TEC_TX_ERR = 8
TEC_PASSIVE_TH = 127
TEC_BUSOFF_TH = 255
REC_PASSIVE_TH = 127
ERR_BURST_COUNT = 4
BOFF_RECOVER_SEQ = 128
BOFF_PER_STEP = 16
BOFF_EARLY_PER_STEP = 32
SLOW_RECOVERY_DELAY_MS = 400
SLOW_RECOVERY_STEPS = SLOW_RECOVERY_DELAY_MS // STEP_MS
ARB_LOST_SAMPLES_PER_TX = 4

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

# 합성 오류 구속 상태 3종
ERR_ACTIVE = "ACTIVE"
ERR_PASSIVE = "PASSIVE"
ERR_BUS_OFF = "BUS_OFF"
ERR_STATES: tuple[str, ...] = (ERR_ACTIVE, ERR_PASSIVE, ERR_BUS_OFF)

# ── 조작 종류 ────────────────────────────────────────────────────────────────

OP_RESET = "RESET"
OP_NET_REQ_ON = "NET_REQ_ON"
OP_NET_REQ_OFF = "NET_REQ_OFF"
OP_PEER_NM = "PEER_NM"
OP_ERR_BURST = "ERR_BURST"
OP_IDLE = "IDLE"

OP_KINDS: tuple[str, ...] = (
    OP_RESET,
    OP_NET_REQ_ON,
    OP_NET_REQ_OFF,
    OP_PEER_NM,
    OP_ERR_BURST,
    OP_IDLE,
)

Op = tuple[str, int, int]

# ── 도메인 · 결함 시나리오 ───────────────────────────────────────────────────

DOMAIN_ORDER: tuple[str, ...] = (
    "WAKE",
    "REPEAT",
    "SLEEP",
    "RX",
    "CONFINE",
    "RECOVER",
)

LIMITATION_KEY = "arbitration_lost_unobservable"
UNCLASSIFIED_REASON = "unclassified_mismatch"

SCENARIO_ORDER: tuple[str, ...] = (
    "wake_ignored",
    "wake_skips_repeat_message",
    "repeat_message_not_exited",
    "repeat_message_exits_early",
    "repeat_bit_tx_missing",
    "ready_sleep_request_ignored",
    "nm_timeout_not_entered",
    "bus_sleep_still_transmits",
    "passive_wakeup_ignored",
    "repeat_bit_ignored_in_ready_sleep",
    "nm_rx_not_resetting_timeout",
    "error_passive_not_entered",
    "bus_off_not_entered",
    "bus_off_tx_allowed",
    "recovery_early",
    "slow_recovery_delay_skipped",
    LIMITATION_KEY,
)

FAULT_DOMAINS: dict[str, str] = {
    "wake_ignored": "WAKE",
    "wake_skips_repeat_message": "WAKE",
    "repeat_message_not_exited": "REPEAT",
    "repeat_message_exits_early": "REPEAT",
    "repeat_bit_tx_missing": "REPEAT",
    "ready_sleep_request_ignored": "SLEEP",
    "nm_timeout_not_entered": "SLEEP",
    "bus_sleep_still_transmits": "SLEEP",
    "passive_wakeup_ignored": "RX",
    "repeat_bit_ignored_in_ready_sleep": "RX",
    "nm_rx_not_resetting_timeout": "RX",
    "error_passive_not_entered": "CONFINE",
    "bus_off_not_entered": "CONFINE",
    "bus_off_tx_allowed": "CONFINE",
    "recovery_early": "RECOVER",
    "slow_recovery_delay_skipped": "RECOVER",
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
    "nm_tx_rm1",
    "nm_rx",
    "tx_error_bursts",
    "tx_errors",
    "err_passive_enters",
    "busoff_enters",
    "busoff_recovers",
    "arb_lost_samples",
)

# 합성 노드 주소 풀 — 시드가 고른다(관측 줄에는 쓰지 않고 다이제스트에만 반영)
NODE_ADDR_POOL: tuple[int, ...] = (0x21, 0x24, 0x2A, 0x31)
PEER_ADDR_POOL: tuple[int, ...] = (0x22, 0x23, 0x25, 0x26)
NM_ID_BASE = 0x400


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
    """시드가 고르는 합성 버스 식별자 — 감독 노드·피어 주소, NM CAN ID, VIN 꼬리."""

    node_addr: int
    peer_addr: int
    nm_id: int
    vin_tag: int

    def as_dict(self) -> dict[str, str]:
        return {
            "node_addr": f"{self.node_addr:02X}",
            "peer_addr": f"{self.peer_addr:02X}",
            "nm_id": f"{self.nm_id:03X}",
            "vin_tag": f"{self.vin_tag:04X}",
        }


def pick_identity(seed: int) -> BusIdentity:
    """시드가 고르는 합성 버스 식별자 — 노드 4택 · 피어 4택 · NM ID · VIN 꼬리."""
    raw = SplitMix64(seed ^ 0x29B0000000000029).next_u64()
    node_addr = NODE_ADDR_POOL[raw % len(NODE_ADDR_POOL)]
    peer_addr = PEER_ADDR_POOL[(raw >> 8) % len(PEER_ADDR_POOL)]
    nm_id = NM_ID_BASE + ((raw >> 16) & 0xFF)
    vin_tag = (raw >> 32) & 0xFFFF
    return BusIdentity(
        node_addr=node_addr,
        peer_addr=peer_addr,
        nm_id=nm_id,
        vin_tag=vin_tag,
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


class Segment:
    """합성 CAN NM 노드 1벌 — NM 상태 5종 · 오류 구속 · 버스오프 복구 · 결함 17종."""

    def __init__(self, identity: BusIdentity) -> None:
        self.identity = identity
        self.faults: frozenset[str] = EMPTY_FAULTS
        self.outputs: list[str] = []
        self.counters: dict[str, int] = {k: 0 for k in COUNTER_KEYS}
        self.nm_state: str = NM_BUS_SLEEP
        self.net_req = False
        self.err_state: str = ERR_ACTIVE
        self.tec = 0
        self.rec = 0
        self.boff_count = 0
        self.slow_left = 0
        self.busoff_entry_step = 0
        self.repeat_deadline: int | None = None
        self.cycle_deadline: int | None = None
        self.timeout_deadline: int | None = None
        self.wait_deadline: int | None = None

    # ── 관측 ──
    def state_key(self) -> tuple[Any, ...]:
        return (
            self.nm_state,
            self.err_state,
            self.tec,
            self.rec,
            int(self.net_req),
            self.boff_count,
        )

    def view(self) -> tuple[tuple[Any, ...], tuple[str, ...]]:
        return (self.state_key(), tuple(self.outputs))

    def _bump(self, name: str, amount: int = 1) -> None:
        self.counters[name] += amount

    def _emit(self, line: str) -> None:
        self.outputs.append(line)

    # ── 상태 변경 ──
    def _reset_state(self) -> None:
        self.nm_state = NM_BUS_SLEEP
        self.net_req = False
        self.err_state = ERR_ACTIVE
        self.tec = 0
        self.rec = 0
        self.boff_count = 0
        self.slow_left = 0
        self.busoff_entry_step = 0
        self.repeat_deadline = None
        self.cycle_deadline = None
        self.timeout_deadline = None
        self.wait_deadline = None
        self._bump("resets")

    def _in_bus_off(self) -> bool:
        return self.err_state == ERR_BUS_OFF

    def _enter_rm(self, step: int) -> None:
        """REPEAT_MESSAGE 진입 — 반복 타이머 시작, 이번 스텝 즉시 NM PDU 송신."""
        self.nm_state = NM_REPEAT_MESSAGE
        repeat_steps = (
            NM_REPEAT_EARLY_STEPS
            if "repeat_message_exits_early" in self.faults
            else NM_REPEAT_STEPS
        )
        self.repeat_deadline = step + repeat_steps
        self.cycle_deadline = step
        self.wait_deadline = None
        if self.timeout_deadline is None:
            self.timeout_deadline = step + NM_TIMEOUT_STEPS

    def _emit_tx(self, step: int, state_for_line: str | None = None) -> None:
        state = state_for_line if state_for_line is not None else self.nm_state
        rm = 1 if state == NM_REPEAT_MESSAGE else 0
        if rm == 1 and "repeat_bit_tx_missing" in self.faults:
            rm = 0
        self._emit(f"NM_TX rm={rm} state={state}")
        self._bump("nm_tx")
        if rm == 1:
            self._bump("nm_tx_rm1")
        if LIMITATION_KEY in self.faults:
            self._bump("arb_lost_samples", ARB_LOST_SAMPLES_PER_TX)
        self.cycle_deadline = step + NM_MSG_CYCLE_STEPS

    # ── 조작 처리 ──
    def _on_net_req_on(self, step: int) -> None:
        self.net_req = True
        if self.nm_state == NM_BUS_SLEEP:
            if "wake_ignored" in self.faults:
                return
            if "wake_skips_repeat_message" in self.faults:
                self.nm_state = NM_NORMAL_OPERATION
                self.repeat_deadline = None
                self.cycle_deadline = step
                self.wait_deadline = None
                if self.timeout_deadline is None:
                    self.timeout_deadline = step + NM_TIMEOUT_STEPS
                self._bump("local_wakes")
                self._emit("WAKE local state=NO")
                return
            self._bump("local_wakes")
            self._emit("WAKE local state=RM")
            self._enter_rm(step)
        elif self.nm_state == NM_PREPARE_BUS_SLEEP:
            self._bump("local_wakes")
            self._emit("WAKE local state=RM")
            self._enter_rm(step)
        elif self.nm_state == NM_READY_SLEEP:
            self.nm_state = NM_NORMAL_OPERATION
            self._bump("resumes")
            self._emit("RESUME state=NO")

    def _on_net_req_off(self) -> None:
        self.net_req = False
        if (
            self.nm_state == NM_NORMAL_OPERATION
            and "ready_sleep_request_ignored" not in self.faults
        ):
            self.nm_state = NM_READY_SLEEP
            self._bump("releases")
            self._emit("RELEASE state=RS")

    def _on_peer_nm(self, step: int, rm_bit: int) -> None:
        faults = self.faults
        self._emit(f"NM_RX rm={rm_bit}")
        self._bump("nm_rx")
        if self.nm_state in (
            NM_REPEAT_MESSAGE,
            NM_NORMAL_OPERATION,
            NM_READY_SLEEP,
        ) and "nm_rx_not_resetting_timeout" not in faults:
            self.timeout_deadline = step + NM_TIMEOUT_STEPS
        if self.nm_state == NM_BUS_SLEEP:
            if "passive_wakeup_ignored" in faults:
                return
            self._bump("passive_wakes")
            self._emit("WAKE passive state=RM")
            self._enter_rm(step)
            return
        if self.nm_state == NM_PREPARE_BUS_SLEEP:
            self._bump("passive_wakes")
            self._emit("WAKE passive state=RM")
            self._enter_rm(step)
            return
        if rm_bit != 1:
            return
        if (
            self.nm_state == NM_READY_SLEEP
            and "repeat_bit_ignored_in_ready_sleep" in faults
        ):
            return
        self._bump("rm_reenters")
        self._emit("RM_REENTER state=RM")
        self._enter_rm(step)

    # ── 오류 구속 · 버스오프 복구 ──
    def _apply_tx_burst(self, step: int) -> None:
        self._bump("tx_error_bursts")
        for _ in range(ERR_BURST_COUNT):
            self.tec += TEC_TX_ERR
            self._bump("tx_errors")
        self._emit(f"ERR tx tec={self.tec}")
        self._update_err_state(step)

    def _update_err_state(self, step: int) -> None:
        faults = self.faults
        if self.err_state == ERR_BUS_OFF:
            return
        if self.tec > TEC_BUSOFF_TH:
            if "bus_off_not_entered" in faults:
                if self.err_state != ERR_PASSIVE:
                    self.err_state = ERR_PASSIVE
                    self._bump("err_passive_enters")
                    self._emit(f"ERR_PASSIVE tec={self.tec}")
                return
            self.err_state = ERR_BUS_OFF
            self.boff_count = 0
            self.slow_left = (
                0
                if "slow_recovery_delay_skipped" in faults
                else SLOW_RECOVERY_STEPS
            )
            self.busoff_entry_step = step
            self._bump("busoff_enters")
            self._emit(f"BUSOFF tec={self.tec}")
            return
        if self.tec > TEC_PASSIVE_TH or self.rec > REC_PASSIVE_TH:
            if "error_passive_not_entered" in faults:
                return
            if self.err_state != ERR_PASSIVE:
                self.err_state = ERR_PASSIVE
                self._bump("err_passive_enters")
                self._emit(f"ERR_PASSIVE tec={self.tec}")
        else:
            self.err_state = ERR_ACTIVE

    def _recovery_tick(self, step: int) -> None:
        if self.err_state != ERR_BUS_OFF:
            return
        if self.slow_left > 0:
            self.slow_left -= 1
            return
        per = (
            BOFF_EARLY_PER_STEP
            if "recovery_early" in self.faults
            else BOFF_PER_STEP
        )
        self.boff_count += per
        if self.boff_count >= BOFF_RECOVER_SEQ:
            shift = step - self.busoff_entry_step
            if self.repeat_deadline is not None:
                self.repeat_deadline += shift
            if self.cycle_deadline is not None:
                self.cycle_deadline += shift
            if self.timeout_deadline is not None:
                self.timeout_deadline += shift
            if self.wait_deadline is not None:
                self.wait_deadline += shift
            self.tec = 0
            self.rec = 0
            self.err_state = ERR_ACTIVE
            self.boff_count = 0
            self.slow_left = 0
            self._bump("busoff_recovers")
            self._emit("BOFF_RECOVER seq=128")

    # ── NM 타이머 · 송신 ──
    def _nm_cycle(self, step: int) -> None:
        faults = self.faults
        if self.err_state == ERR_BUS_OFF:
            if (
                "bus_off_tx_allowed" in faults
                and self.nm_state
                in (NM_REPEAT_MESSAGE, NM_NORMAL_OPERATION, NM_READY_SLEEP)
                and self.cycle_deadline is not None
                and step >= self.cycle_deadline
            ):
                self._emit_tx(step)
            return
        if (
            self.nm_state == NM_REPEAT_MESSAGE
            and self.repeat_deadline is not None
            and step >= self.repeat_deadline
            and "repeat_message_not_exited" not in faults
        ):
            if self.net_req:
                self.nm_state = NM_NORMAL_OPERATION
                self._emit("REPEAT_EXIT to=NO")
            else:
                self.nm_state = NM_READY_SLEEP
                self._emit("REPEAT_EXIT to=RS")
            self.repeat_deadline = None
            self._bump("repeat_exits")
        if (
            self.nm_state
            in (NM_REPEAT_MESSAGE, NM_NORMAL_OPERATION, NM_READY_SLEEP)
            and self.timeout_deadline is not None
            and step >= self.timeout_deadline
            and "nm_timeout_not_entered" not in faults
        ):
            self.nm_state = NM_PREPARE_BUS_SLEEP
            self.repeat_deadline = None
            self.timeout_deadline = None
            self.wait_deadline = step + NM_WAIT_BUS_SLEEP_STEPS
            self._bump("timeouts")
            self._emit("NM_TMO state=PBS")
        if (
            self.nm_state == NM_PREPARE_BUS_SLEEP
            and self.wait_deadline is not None
            and step >= self.wait_deadline
        ):
            self.nm_state = NM_BUS_SLEEP
            self.wait_deadline = None
            self.cycle_deadline = step + NM_MSG_CYCLE_STEPS
            self._bump("sleep_enters")
            self._emit("SLEEP_ENTER state=BS")
        if (
            self.nm_state
            in (NM_REPEAT_MESSAGE, NM_NORMAL_OPERATION, NM_READY_SLEEP)
            and self.cycle_deadline is not None
            and step >= self.cycle_deadline
        ):
            self._emit_tx(step)
        elif (
            self.nm_state == NM_BUS_SLEEP
            and "bus_sleep_still_transmits" in faults
            and self.cycle_deadline is not None
            and step >= self.cycle_deadline
        ):
            self._emit_tx(step, NM_BUS_SLEEP)

    # ── 스텝 실행 ──
    def step(self, op: Op, step_index: int) -> None:
        self.outputs = []
        kind = op[0]
        if kind == OP_RESET:
            self._reset_state()
            return
        step = step_index
        if not self._in_bus_off():
            if kind == OP_NET_REQ_ON:
                self._on_net_req_on(step)
            elif kind == OP_NET_REQ_OFF:
                self._on_net_req_off()
            elif kind == OP_PEER_NM:
                self._on_peer_nm(step, op[2])
            elif kind == OP_ERR_BURST:
                self._apply_tx_burst(step)
        self._recovery_tick(step)
        self._nm_cycle(step)


# ── 감독관 · 사유 분류 ───────────────────────────────────────────────────────

EpochRow = tuple[int, tuple[str, ...], tuple[str, ...], str, str]


def _side_lines(rows: list[EpochRow], side: int) -> list[tuple[int, str]]:
    out: list[tuple[int, str]] = []
    for t_ms, ref_out, flt_out, _ref_st, _flt_st in rows:
        for line in ref_out if side == 0 else flt_out:
            out.append((t_ms, line))
    return out


def _has(lines: list[tuple[int, str]], prefix: str) -> bool:
    return any(line.startswith(prefix) for _, line in lines)


def _count(lines: list[tuple[int, str]], prefix: str) -> int:
    return sum(1 for _, line in lines if line.startswith(prefix))


def _first_t(lines: list[tuple[int, str]], prefix: str) -> int | None:
    for t_ms, line in lines:
        if line.startswith(prefix):
            return t_ms
    return None


def _field(state_s: str, key: str) -> str:
    for token in state_s.split():
        if token.startswith(key + "="):
            return token.split("=", 1)[1]
    return ""


def _field_int(state_s: str, key: str) -> int:
    raw = _field(state_s, key)
    try:
        return int(raw)
    except ValueError:
        return 0


def classify_epoch(ctx: str, rows: list[EpochRow]) -> str | None:
    """어긋남 구간(epoch) 관측 전체 → 합성 사유 코드 1개."""
    if not rows:
        return None
    ref = _side_lines(rows, 0)
    flt = _side_lines(rows, 1)
    if _has(flt, "WAKE local state=NO"):
        return "wake_skips_repeat_message"
    if _has(ref, "WAKE local") and not _has(flt, "WAKE local"):
        return "wake_ignored"
    if _has(ref, "WAKE passive") and not _has(flt, "WAKE passive"):
        return "passive_wakeup_ignored"
    if (
        _has(ref, "RM_REENTER")
        and not _has(flt, "RM_REENTER")
        and not _has(flt, "NM_TMO")
    ):
        return "repeat_bit_ignored_in_ready_sleep"
    if _has(flt, "NM_TX rm=0 state=BS"):
        return "bus_sleep_still_transmits"
    if _has(ref, "RELEASE") and not _has(flt, "RELEASE"):
        return "ready_sleep_request_ignored"
    if _has(ref, "REPEAT_EXIT") and not _has(flt, "REPEAT_EXIT"):
        return "repeat_message_not_exited"
    ref_exit = _first_t(ref, "REPEAT_EXIT")
    flt_exit = _first_t(flt, "REPEAT_EXIT")
    if flt_exit is not None and ref_exit is not None and flt_exit < ref_exit:
        return "repeat_message_exits_early"
    if _has(flt, "NM_TX rm=0 state=RM"):
        return "repeat_bit_tx_missing"
    if _has(flt, "NM_TX rm=0 state=RS") and _has(ref, "NM_TX rm=0 state=RS"):
        return "repeat_bit_ignored_in_ready_sleep"
    if _has(ref, "ERR_PASSIVE") and not _has(flt, "ERR_PASSIVE"):
        return "error_passive_not_entered"
    if _has(ref, "BUSOFF") and not _has(flt, "BUSOFF"):
        return "bus_off_not_entered"
    if (
        _field(rows[0][4], "err") == ERR_BUS_OFF
        and _count(flt, "NM_TX") > _count(ref, "NM_TX")
    ):
        return "bus_off_tx_allowed"
    if _has(flt, "BOFF_RECOVER"):
        flt_boff = _field_int(rows[0][4], "boff")
        ref_boff = _field_int(rows[0][3], "boff")
        if flt_boff > 0 and ref_boff == 0:
            return "slow_recovery_delay_skipped"
        return "recovery_early"
    if _has(flt, "NM_TMO") and not _has(ref, "NM_TMO"):
        return "nm_rx_not_resetting_timeout"
    if _has(ref, "NM_TMO") and not _has(flt, "NM_TMO"):
        return "nm_timeout_not_entered"
    return UNCLASSIFIED_REASON


class NmMonitor:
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
        events = [(t, reason) for t, _r, _f, _rs, _fs in rows]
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
        ref_state, ref_out = ref_view
        flt_state, flt_out = flt_view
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
        self._epoch_rows.append(
            (
                t_ms,
                tuple(ref_out),
                tuple(flt_out),
                format_state(ref_state),
                format_state(flt_state),
            )
        )
        self.last_mismatch_t = t_ms
        self.mismatch_times.append(t_ms)
        self.active_reason = classify_epoch(self._epoch_ctx, self._epoch_rows)
        return []

    def finalize(self, t_ms: int) -> list[tuple[int, str]]:
        """실행이 끝날 때 열린 epoch 가 남아 있으면 닫는다."""
        if self._epoch_open:
            return self._close_epoch(t_ms)
        return []


def format_state(state: tuple[Any, ...]) -> str:
    """관측 상태 문자열 — 프로브·감독관 행 공용."""
    nm, err, tec, rec, req, boff = state
    return f"nm={nm} err={err} tec={tec} rec={rec} req={req} boff={boff}"


def format_view(view: tuple[tuple[Any, ...], tuple[str, ...]]) -> str:
    """프로브 벡터용 관측 문자열(전체 값)."""
    state, outs = view
    out_s = " + ".join(outs) or "-"
    return f"{format_state(state)} | out[{out_s}]"


def format_probe(view: tuple[tuple[Any, ...], tuple[str, ...]]) -> str:
    """프로브 표용 관측 — 스텝별 출력과 마지막 상태."""
    _state, outs = view
    return " + ".join(outs) if outs else "-"
