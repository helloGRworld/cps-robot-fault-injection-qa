"""차량 SW QA #26 — DoIP(ISO 13400-2) 라우팅 활성화·논리 주소·KeepAlive 모델.

개인 학습용 합성 가상 시뮬레이션이다. 실제 차량·게이트웨이·DoIP 스택·이더넷
장비를 쓰지 않았고, 주소 범위·타이머·응답 코드·규칙은 학습용으로 단순화한
합성 규칙이다. 가상 DoIP 게이트웨이 두 대(기준·결함)를 락스텝 대조한다.

합성 규칙 요약
- TCP 연결 소켓 5칸(1~5) · 라우팅 활성화 등록 정원 4칸(합성 단순화).
- 라우팅 활성화 요청(0x0005) 응답 코드: 0x10 성공 · 0x06 출처 주소 범위 밖 ·
  0x0C 미지원 활성화 타입 · 0x08 이미 활성화된 소켓의 다른 출처 주소 ·
  0x09 다른 소켓에서 이미 활성화된 출처 주소 · 0x07 등록 정원 초과.
- 진단 메시지(0x8001): 활성화 + 출처 주소 일치 확인 → 긍정 응답 0x8002(0x00)
  + 대상 ECU 로 전달. 방송 주소 0xE400 은 ECU 3개로 팬아웃. 모르는 대상은
  부정 응답 0x8003(0x03), 활성화 안 됨/출처 불일치는 0x8003(0x02).
- KeepAlive(Alive Check): 활성화 소켓이 900 ms 동안 테스터 프레임이 없으면
  게이트웨이가 Alive Check 요청(0x0007)을 보내고, 300 ms 안에 등록된 출처
  주소가 담긴 Alive Check 응답(0x0008)이 없거나 주소가 다르면 소켓을 닫고
  등록을 해제한다. 연결만 된 소켓은 1,500 ms 무활동이면 닫는다.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any

SCHEMA_VERSION = 1
MODULE_NUMBER = 26
TITLE = "차량 SW QA #26: DoIP 라우팅 활성화·논리 주소·KeepAlive 결함 주입"
EXPERIMENT = "vehicle_sw/doip_routing"
BASE_SEED = 20261249
DEFAULT_TRIALS = 200

# ── 합성 DoIP 규칙 상수 ──────────────────────────────────────────────────────

MASK64 = (1 << 64) - 1
STEP_MS = 100
ANOMALY_LATCH_MS = 300

PHASE_STEPS = 20
NUM_PHASES = 15
TOTAL_STEPS = PHASE_STEPS * NUM_PHASES
TOTAL_MS = TOTAL_STEPS * STEP_MS
WINDOW_START_STEP = 8
WINDOW_END_STEP = 15

MAX_SOCKETS = 5
MAX_REGISTRATIONS = 4

GATEWAY_ADDRESS = 0xE000
BROADCAST_ADDRESS = 0xE400
TESTER_ADDR_MIN = 0x0E00
TESTER_ADDR_MAX = 0x0EFF
TESTER_ADDRESSES: tuple[int, ...] = (0x0E00, 0x0E01, 0x0E02, 0x0E03, 0x0E04)
TESTER_LABELS: dict[int, str] = {
    0x0E00: "T1",
    0x0E01: "T2",
    0x0E02: "T3",
    0x0E03: "T4",
    0x0E04: "T5",
}
UNKNOWN_SOURCE_ADDRESS = 0x0F00
DEFAULT_ACTIVATOR = 0x00
CENTRAL_ACTIVATOR = 0xE0
ALLOWED_ACTIVATOR_TYPES: tuple[int, ...] = (DEFAULT_ACTIVATOR, CENTRAL_ACTIVATOR)
UNSUPPORTED_ACTIVATOR = 0x55

ECU_TARGETS: tuple[int, ...] = (0x0001, 0x0002, 0x0003)
ECU_NAMES: dict[int, str] = {
    0x0001: "CHASSIS",
    0x0002: "BODY",
    0x0003: "POWERTRAIN",
}
UNKNOWN_TARGET = 0x0042

MESSAGE_POOL_SIZE = 32

# 라우팅 활성화 응답 코드(합성)
RC_SUCCESS = 0x10
RC_UNKNOWN_SOURCE = 0x06
RC_ALL_SOCKETS_BUSY = 0x07
RC_SA_DIFFERENT_ON_SOCKET = 0x08
RC_SA_ALREADY_ACTIVE = 0x09
RC_UNSUPPORTED_ACTIVATION_TYPE = 0x0C

# 진단 메시지 부정 응답 코드(합성)
NACK_INVALID_SOURCE = 0x02
NACK_UNKNOWN_TARGET = 0x03

IDLE_ALIVE_MS = 900
ALIVE_TIMEOUT_MS = 300
GENERAL_IDLE_MS = 1500

SOCK_CLOSED = "CLOSED"
SOCK_CONNECTED = "CONNECTED"
SOCK_ACTIVATED = "ACTIVATED"

# ── 조작 종류 ────────────────────────────────────────────────────────────────

OP_CONNECT = "CONNECT"
OP_ACT = "ACT"
OP_DIAG = "DIAG"
OP_ALIVE = "ALIVE"
OP_CLOSE = "CLOSE"
OP_RESET = "RESET"
OP_IDLE = "IDLE"

OP_KINDS: tuple[str, ...] = (
    OP_CONNECT,
    OP_ACT,
    OP_DIAG,
    OP_ALIVE,
    OP_CLOSE,
    OP_RESET,
    OP_IDLE,
)

# ── 도메인 · 결함 시나리오 ───────────────────────────────────────────────────

DOMAIN_ORDER: tuple[str, ...] = (
    "ACTIVATE",
    "ADDRESS",
    "CAP",
    "ROUTING",
    "ACK",
    "KEEPALIVE",
)

LIMITATION_KEY = "tcp_retransmit_timer_unobservable"
UNCLASSIFIED_REASON = "unclassified_mismatch"
RETRANSMIT_SAMPLES_PER_FRAME = 4

SCENARIO_ORDER: tuple[str, ...] = (
    "unknown_sa_activation_accepted",
    "unsupported_activator_type_accepted",
    "sa_change_on_active_socket_accepted",
    "duplicate_sa_other_socket_accepted",
    "fifth_registration_accepted",
    "unactivated_socket_diag_forwarded",
    "source_sa_mismatch_forwarded",
    "unknown_target_forwarded",
    "broadcast_not_fanned_out",
    "positive_ack_missing",
    "alive_check_not_sent",
    "alive_check_timeout_ignored",
    "alive_check_wrong_sa_accepted",
    "closed_socket_registration_leaked",
    LIMITATION_KEY,
)

FAULT_DOMAINS: dict[str, str] = {
    "unknown_sa_activation_accepted": "ACTIVATE",
    "unsupported_activator_type_accepted": "ACTIVATE",
    "sa_change_on_active_socket_accepted": "ADDRESS",
    "source_sa_mismatch_forwarded": "ADDRESS",
    "duplicate_sa_other_socket_accepted": "ADDRESS",
    "fifth_registration_accepted": "CAP",
    "closed_socket_registration_leaked": "CAP",
    "unactivated_socket_diag_forwarded": "ROUTING",
    "unknown_target_forwarded": "ROUTING",
    "broadcast_not_fanned_out": "ROUTING",
    "positive_ack_missing": "ACK",
    "alive_check_not_sent": "KEEPALIVE",
    "alive_check_timeout_ignored": "KEEPALIVE",
    "alive_check_wrong_sa_accepted": "KEEPALIVE",
}

FAULT_SWITCHES: tuple[str, ...] = (
    *FAULT_DOMAINS.keys(),
    LIMITATION_KEY,
)
EMPTY_FAULTS: frozenset[str] = frozenset()

# 관측 카운터 이름
COUNTER_KEYS: tuple[str, ...] = (
    "connects",
    "resets",
    "act_ok",
    "act_denied",
    "diag_ok",
    "diag_nack",
    "fwd",
    "alive_req",
    "alive_ok",
    "alive_bad_sa",
    "alive_timeout_ignored",
    "alive_suppressed",
    "closed_alive_timeout",
    "closed_bad_sa",
    "closed_idle",
    "closed_tester",
    "leak_kept",
    "retransmit_samples",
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


def pick_message_id(seed: int, slot: int) -> int:
    """진단 메시지 ID(0x01~0x20) — 시드와 슬롯이 고른다."""
    mix = (seed ^ ((slot + 1) * 0x9E3779B97F4A7C15)) & MASK64
    return SplitMix64(mix).next_u64() % MESSAGE_POOL_SIZE + 1


def wilson_interval_pct(
    successes: int, total: int, z: float = 1.959963984540054
) -> tuple[float, float]:
    """Wilson 95 % 신뢰구간(%)."""
    if total <= 0:
        return 0.0, 100.0
    p = successes / total
    denom = 1.0 + z * z / total
    centre = (p + z * z / (2.0 * total)) / denom
    half = (
        z
        * math.sqrt(p * (1.0 - p) / total + z * z / (4.0 * total * total))
        / denom
    )
    lo = max(0.0, centre - half) * 100.0
    hi = min(1.0, centre + half) * 100.0
    return round(lo, 4), round(hi, 4)


def is_tester_address(sa: int) -> bool:
    return TESTER_ADDR_MIN <= sa <= TESTER_ADDR_MAX


# ── 가상 DoIP 게이트웨이 ─────────────────────────────────────────────────────


@dataclass
class SocketEntry:
    socket_id: int
    state: str = SOCK_CLOSED
    registered_sa: int = 0
    alive_outstanding: bool = False
    alive_sent_t: int = 0
    last_tester_t: int = 0


class Gateway:
    """합성 DoIP 게이트웨이 1대 — 소켓 5칸 · 등록 표 · Alive Check 타이머."""

    def __init__(self) -> None:
        self.sockets: list[SocketEntry] = [
            SocketEntry(i) for i in range(MAX_SOCKETS + 1)
        ]
        self.registrations: dict[int, int] = {}
        self.faults: frozenset[str] = EMPTY_FAULTS
        self.outputs: list[str] = []
        self.counters: dict[str, int] = {k: 0 for k in COUNTER_KEYS}

    # ── 관측 ──
    def view(self) -> tuple[Any, ...]:
        regs = tuple(sorted(self.registrations.items()))
        socks = tuple(
            (e.state, e.registered_sa, 1 if e.alive_outstanding else 0)
            for e in self.sockets[1:]
        )
        return (regs, socks, tuple(self.outputs))

    def state_key(self) -> tuple[Any, ...]:
        return (self.view(), tuple(sorted(self.counters.items())))

    def _bump(self, name: str, amount: int = 1) -> None:
        self.counters[name] += amount

    def _emit(self, line: str) -> None:
        self.outputs.append(line)
        if LIMITATION_KEY in self.faults:
            self._bump("retransmit_samples", RETRANSMIT_SAMPLES_PER_FRAME)

    # ── 상태 변경 ──
    def _release_socket(self, socket_id: int) -> None:
        entry = self.sockets[socket_id]
        entry.state = SOCK_CLOSED
        entry.alive_outstanding = False
        sa = entry.registered_sa
        entry.registered_sa = 0
        for key in [k for k, v in self.registrations.items() if v == socket_id]:
            self.registrations.pop(key, None)
        if sa and self.registrations.get(sa) == socket_id:
            self.registrations.pop(sa, None)

    def _reset_state(self) -> None:
        for entry in self.sockets[1:]:
            entry.state = SOCK_CLOSED
            entry.registered_sa = 0
            entry.alive_outstanding = False
            entry.alive_sent_t = 0
            entry.last_tester_t = 0
        self.registrations.clear()
        self._bump("resets")

    def _act_rsp(self, socket_id: int, rc: int) -> None:
        self._emit(f"ACT_RSP s{socket_id} rc={rc:02X}")

    def _handle_connect(self, socket_id: int, t_ms: int) -> None:
        entry = self.sockets[socket_id]
        if entry.state != SOCK_CLOSED:
            return
        entry.state = SOCK_CONNECTED
        entry.registered_sa = 0
        entry.alive_outstanding = False
        entry.alive_sent_t = 0
        entry.last_tester_t = t_ms
        self._bump("connects")

    def _handle_activation(
        self, socket_id: int, sa: int, activator: int, t_ms: int
    ) -> None:
        entry = self.sockets[socket_id]
        if entry.state == SOCK_CLOSED:
            return
        entry.last_tester_t = t_ms
        faults = self.faults
        if entry.state == SOCK_ACTIVATED:
            if sa == entry.registered_sa:
                self._act_rsp(socket_id, RC_SUCCESS)
                self._bump("act_ok")
                return
            if "sa_change_on_active_socket_accepted" in faults:
                self.registrations.pop(entry.registered_sa, None)
                entry.registered_sa = sa
                self.registrations[sa] = socket_id
                self._act_rsp(socket_id, RC_SUCCESS)
                self._bump("act_ok")
                return
            self._act_rsp(socket_id, RC_SA_DIFFERENT_ON_SOCKET)
            self._bump("act_denied")
            return
        if not is_tester_address(sa):
            if "unknown_sa_activation_accepted" not in faults:
                self._act_rsp(socket_id, RC_UNKNOWN_SOURCE)
                self._bump("act_denied")
                return
        if activator not in ALLOWED_ACTIVATOR_TYPES:
            if "unsupported_activator_type_accepted" not in faults:
                self._act_rsp(socket_id, RC_UNSUPPORTED_ACTIVATION_TYPE)
                self._bump("act_denied")
                return
        owner = self.registrations.get(sa)
        if owner is not None and owner != socket_id:
            if "duplicate_sa_other_socket_accepted" not in faults:
                self._act_rsp(socket_id, RC_SA_ALREADY_ACTIVE)
                self._bump("act_denied")
                return
        if (
            len(self.registrations) >= MAX_REGISTRATIONS
            and sa not in self.registrations
        ):
            if "fifth_registration_accepted" not in faults:
                self._act_rsp(socket_id, RC_ALL_SOCKETS_BUSY)
                self._bump("act_denied")
                return
        entry.state = SOCK_ACTIVATED
        entry.registered_sa = sa
        entry.alive_outstanding = False
        self.registrations[sa] = socket_id
        self._act_rsp(socket_id, RC_SUCCESS)
        self._bump("act_ok")

    def _handle_diag(
        self, socket_id: int, sa: int, target: int, mid: int, t_ms: int
    ) -> None:
        entry = self.sockets[socket_id]
        entry.last_tester_t = t_ms
        faults = self.faults
        active_ok = entry.state == SOCK_ACTIVATED and entry.registered_sa == sa
        if not active_ok:
            bypass = (
                "unactivated_socket_diag_forwarded" in faults
                or "source_sa_mismatch_forwarded" in faults
            )
            if not bypass:
                self._emit(f"NACK {NACK_INVALID_SOURCE:02X}")
                self._bump("diag_nack")
                return
        if target == BROADCAST_ADDRESS:
            targets = list(ECU_TARGETS)
            if "broadcast_not_fanned_out" in faults:
                targets = [ECU_TARGETS[-1]]
        elif target in ECU_TARGETS:
            targets = [target]
        elif "unknown_target_forwarded" in faults:
            targets = [ECU_TARGETS[0]]
        else:
            self._emit(f"NACK {NACK_UNKNOWN_TARGET:02X}")
            self._bump("diag_nack")
            return
        if "positive_ack_missing" not in faults:
            self._emit("ACK 00")
        for ecu in targets:
            self._emit(f"FWD {ecu:04X}:{mid:02X}")
        self._bump("fwd", len(targets))
        self._bump("diag_ok")

    def _handle_alive_response(
        self, socket_id: int, sa: int, t_ms: int
    ) -> None:
        entry = self.sockets[socket_id]
        if entry.state != SOCK_ACTIVATED or not entry.alive_outstanding:
            return
        if sa == entry.registered_sa:
            entry.alive_outstanding = False
            entry.last_tester_t = t_ms
            self._bump("alive_ok")
            return
        if "alive_check_wrong_sa_accepted" in self.faults:
            entry.alive_outstanding = False
            entry.last_tester_t = t_ms
            self._bump("alive_ok")
            return
        entry.alive_outstanding = False
        self._release_socket(socket_id)
        self._emit(f"CLOSE s{socket_id}")
        self._bump("alive_bad_sa")
        self._bump("closed_bad_sa")

    def _handle_tester_close(self, socket_id: int) -> None:
        entry = self.sockets[socket_id]
        if entry.state == SOCK_CLOSED:
            return
        leak = (
            "closed_socket_registration_leaked" in self.faults
            and entry.state == SOCK_ACTIVATED
        )
        if not leak:
            self._release_socket(socket_id)
        else:
            entry.state = SOCK_CLOSED
            entry.registered_sa = 0
            entry.alive_outstanding = False
            self._bump("leak_kept")
        self._bump("closed_tester")

    def _advance_timers(self, t_ms: int) -> None:
        faults = self.faults
        for entry in self.sockets[1:]:
            sid = entry.socket_id
            if entry.state == SOCK_CONNECTED:
                if t_ms - entry.last_tester_t >= GENERAL_IDLE_MS:
                    entry.state = SOCK_CLOSED
                    entry.registered_sa = 0
                    self._emit(f"CLOSE s{sid}")
                    self._bump("closed_idle")
                continue
            if entry.state != SOCK_ACTIVATED:
                continue
            if entry.alive_outstanding:
                if t_ms - entry.alive_sent_t >= ALIVE_TIMEOUT_MS:
                    if "alive_check_timeout_ignored" in faults:
                        entry.alive_outstanding = False
                        entry.last_tester_t = t_ms
                        self._bump("alive_timeout_ignored")
                    else:
                        self._release_socket(sid)
                        self._emit(f"CLOSE s{sid}")
                        self._bump("closed_alive_timeout")
            elif t_ms - entry.last_tester_t >= IDLE_ALIVE_MS:
                if "alive_check_not_sent" in faults:
                    self._bump("alive_suppressed")
                else:
                    entry.alive_outstanding = True
                    entry.alive_sent_t = t_ms
                    self._emit(f"ALIVE_REQ s{sid}")
                    self._bump("alive_req")

    def step(self, op: tuple[str, int, int, int, int], t_ms: int) -> None:
        self.outputs = []
        kind, socket_id, sa, v1, v2 = op
        if kind == OP_RESET:
            self._reset_state()
            return
        if kind == OP_CONNECT:
            self._handle_connect(socket_id, t_ms)
        elif kind == OP_ACT:
            self._handle_activation(socket_id, sa, v1, t_ms)
        elif kind == OP_DIAG:
            self._handle_diag(socket_id, sa, v1, v2, t_ms)
        elif kind == OP_ALIVE:
            self._handle_alive_response(socket_id, sa, t_ms)
        elif kind == OP_CLOSE:
            self._handle_tester_close(socket_id)
        self._advance_timers(t_ms)


# ── 감독관 · 사유 분류 ───────────────────────────────────────────────────────


RC_REASON_MAP: dict[int, str] = {
    RC_UNKNOWN_SOURCE: "unknown_sa_activation_accepted",
    RC_UNSUPPORTED_ACTIVATION_TYPE: "unsupported_activator_type_accepted",
    RC_SA_DIFFERENT_ON_SOCKET: "sa_change_on_active_socket_accepted",
    RC_SA_ALREADY_ACTIVE: "duplicate_sa_other_socket_accepted",
    RC_ALL_SOCKETS_BUSY: "fifth_registration_accepted",
}


def _rc_of(out: tuple[str, ...]) -> int:
    for line in out:
        if line.startswith("ACT_RSP "):
            return int(line.rsplit("rc=", 1)[1], 16)
    return -1


def classify_mismatch(ctx: str, ref_view: Any, flt_view: Any) -> str:
    """기준·결함 관측 차이 1건 → 합성 사유 코드."""
    r_regs, r_socks, r_out = ref_view
    _f_regs, _f_socks, f_out = flt_view
    parts = ctx.split()
    kind = parts[0] if parts else ""
    fields: dict[str, str] = {}
    for tok in parts[1:]:
        if "=" in tok:
            key, _, value = tok.partition("=")
            fields[key] = value
    r_rc = _rc_of(r_out)
    f_rc = _rc_of(f_out)
    if r_rc != f_rc and r_rc >= 0 and f_rc >= 0:
        denied = f_rc if r_rc == RC_SUCCESS else r_rc
        if denied in RC_REASON_MAP:
            return RC_REASON_MAP[denied]
    if kind == OP_DIAG:
        r_fwd = tuple(o for o in r_out if o.startswith("FWD "))
        f_fwd = tuple(o for o in f_out if o.startswith("FWD "))
        target = int(fields.get("target", "0"), 16)
        if r_fwd != f_fwd:
            if target == BROADCAST_ADDRESS:
                return "broadcast_not_fanned_out"
            if not r_fwd:
                if f"NACK {NACK_UNKNOWN_TARGET:02X}" in r_out:
                    return "unknown_target_forwarded"
                sid = int(fields.get("s", "1")) - 1
                state = r_socks[sid][0] if 0 <= sid < len(r_socks) else ""
                if state != SOCK_ACTIVATED:
                    return "unactivated_socket_diag_forwarded"
                return "source_sa_mismatch_forwarded"
        if ("ACK 00" in r_out) and ("ACK 00" not in f_out):
            return "positive_ack_missing"
    r_alive = any(o.startswith("ALIVE_REQ ") for o in r_out)
    f_alive = any(o.startswith("ALIVE_REQ ") for o in f_out)
    if r_alive and not f_alive:
        return "alive_check_not_sent"
    r_close = any(o.startswith("CLOSE ") for o in r_out)
    f_close = any(o.startswith("CLOSE ") for o in f_out)
    if r_close and not f_close:
        if kind == OP_ALIVE:
            return "alive_check_wrong_sa_accepted"
        if kind == OP_IDLE:
            return "alive_check_timeout_ignored"
    if kind == OP_CLOSE and r_regs != _f_regs:
        return "closed_socket_registration_leaked"
    return UNCLASSIFIED_REASON


class RoutingMonitor:
    """기준·결함 게이트웨이 락스텝 대조 감독관 — 래치 · 사유 · 복구."""

    def __init__(self) -> None:
        self.fault_counts: dict[str, int] = {}
        self.fault_times: dict[str, int] = {}
        self.fault_log: list[tuple[int, str]] = []
        self.latched: dict[str, int] = {}
        self.latched_cleared_t: int | None = None
        self.checkpoints = 0
        self.active_reason: str | None = None

    def _flag(self, t_ms: int, reason: str) -> None:
        self.fault_counts[reason] = self.fault_counts.get(reason, 0) + 1
        if reason not in self.fault_times:
            self.fault_times[reason] = t_ms
        self.fault_log.append((t_ms, reason))
        self.latched[reason] = t_ms

    def active_domains(self) -> tuple[str, ...]:
        domains = {
            FAULT_DOMAINS[reason]
            for reason in self.fault_counts
            if reason in FAULT_DOMAINS
        }
        return tuple(sorted(domains))

    def checkpoint(
        self,
        t_ms: int,
        ctx: str,
        *,
        ref_view: Any,
        flt_view: Any,
    ) -> list[str]:
        self.checkpoints += 1
        if ref_view == flt_view:
            self.active_reason = None
            if self.latched:
                self.latched.clear()
                self.latched_cleared_t = t_ms
            return []
        if self.active_reason is None:
            self.active_reason = classify_mismatch(ctx, ref_view, flt_view)
        self._flag(t_ms, self.active_reason)
        return [self.active_reason]


def format_view(view: Any) -> str:
    """프로브 벡터용 관측 문자열."""
    regs, socks, outs = view
    reg_s = ",".join(f"{sa:04X}>{sid}" for sa, sid in regs) or "-"
    sock_s = ",".join(
        f"{i + 1}:{state[:3]}:{sa:04X}"
        for i, (state, sa, _alive) in enumerate(socks)
        if state != SOCK_CLOSED
    ) or "-"
    out_s = "+".join(outs) or "-"
    return f"out[{out_s}] reg[{reg_s}] sock[{sock_s}]"


def format_probe(view: Any) -> str:
    """프로브 표용 짧은 관측 — 출력과 등록 표만."""
    regs, _socks, outs = view
    reg_s = ",".join(f"{sa:04X}>{sid}" for sa, sid in regs) or "-"
    out_s = "+".join(outs) or "-"
    return f"{out_s} | reg {reg_s}"
