"""차량 SW QA #27 — DoIP 차량 식별·엔티티 상태 질의(0x0001~0x0004·0x4001~0x4004) 모델.

개인 학습용 합성 가상 시뮬레이션이다. 실제 차량·게이트웨이·DoIP 스택·이더넷
장비를 쓰지 않았고, VIN·EID·GID·논리 주소·타이머·응답 규칙은 학습용으로
단순화한 합성 규칙이다. 가상 DoIP 엔티티 3대(게이트웨이·샤시 ECU·바디 ECU)로
이루어진 세그먼트 두 벌(기준·결함)을 락스텝 대조한다.

합성 규칙 요약
- 엔티티 3대: 게이트웨이 G(LA 0xE000 · 노드 타입 0x00 · 최대 소켓 4) ·
  샤시 C(LA 0x0001 · 노드 타입 0x01 · 최대 소켓 1) · 바디 B(LA 0x0002 ·
  노드 타입 0x01 · 최대 소켓 1). 같은 차량이므로 VIN·GID 는 공유하고 EID 는
  엔티티마다 다르다. VIN·EID·GID 는 시드가 고르는 합성 값이다.
- POWER_ON(전원 인가) 되면 각 엔티티가 100 ms 간격으로 3회 차량 안내
  (0x0004)를 보낸다. 게이트웨이의 Further Action Required 는 0x10(라우팅
  활성화 필요), ECU 는 0x00 이다.
- 차량 식별 요청(0x0001 방송 · 0x0002 EID 지정 · 0x0003 VIN 지정)을 받으면
  전원이 READY 인 엔티티가 차량 식별 응답(0x0004)을 되돌린다. 0x0002 는 지정
  EID 의 엔티티만, 0x0003 은 VIN 이 맞는 엔티티만 응답한다.
- 엔티티 상태 요청(0x4001)은 지정 논리 주소의 엔티티가 0x4002(노드 타입 ·
  최대 동시 TCP 소켓 · 최대 데이터 크기 4,096)로 응답한다.
- 전원 모드 질의(0x4003)는 0x4004 로 현재 전원 모드(0x00 NOT_READY ·
  0x01 READY)를 돌려준다.
- 감독관 도메인 6: ANNOUNCE · IDENTITY · RESPONSE · FILTER · ENTITY ·
  POWERMODE. 기준·결함 세그먼트의 관측 (엔티티 3대 전원 모드, 이번 스텝
  출력)을 락스텝 대조하고, 어긋남이 끝나면 300 ms 래치 뒤 복구로 센다.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any

SCHEMA_VERSION = 1
MODULE_NUMBER = 27
TITLE = "차량 SW QA #27: DoIP 차량 식별·엔티티 상태 질의 결함 주입"
EXPERIMENT = "vehicle_sw/doip_identification"
BASE_SEED = 20261250
DEFAULT_TRIALS = 200

# ── 합성 DoIP 식별·상태 규칙 상수 ────────────────────────────────────────────

MASK64 = (1 << 64) - 1
STEP_MS = 100
ANOMALY_LATCH_MS = 300

PHASE_STEPS = 20
NUM_PHASES = 17
TOTAL_STEPS = PHASE_STEPS * NUM_PHASES
TOTAL_MS = TOTAL_STEPS * STEP_MS
WINDOW_START_STEP = 7
WINDOW_END_STEP = 15

# DoIP 페이로드 타입(합성 · ISO 13400-2 이름 차용)
PAYLOAD_VID_REQ = 0x0001
PAYLOAD_VID_REQ_EID = 0x0002
PAYLOAD_VID_REQ_VIN = 0x0003
PAYLOAD_VID_RSP = 0x0004
PAYLOAD_ENTITY_STATUS_REQ = 0x4001
PAYLOAD_ENTITY_STATUS_RSP = 0x4002
PAYLOAD_POWERMODE_REQ = 0x4003
PAYLOAD_POWERMODE_RSP = 0x4004

# 합성 차량 식별자
VIN_PREFIX = "KNASY26A0"
VIN_LENGTH = 17
EID_PREFIX = 0xA1B2C3D4E500
GID_PREFIX = 0x010203040500

# 합성 논리 주소 · 노드
NODE_GATEWAY = "G"
NODE_CHASSIS = "C"
NODE_BODY = "B"
NODE_ORDER: tuple[str, ...] = (NODE_GATEWAY, NODE_CHASSIS, NODE_BODY)

GATEWAY_LA = 0xE000
CHASSIS_LA = 0x0001
BODY_LA = 0x0002
NODE_BY_LA: dict[int, str] = {
    GATEWAY_LA: NODE_GATEWAY,
    CHASSIS_LA: NODE_CHASSIS,
    BODY_LA: NODE_BODY,
}

NODE_TYPE_GATEWAY = 0x00
NODE_TYPE_NODE = 0x01

GATEWAY_MAX_SOCKETS = 4
NODE_MAX_SOCKETS = 1
OVERREPORT_SOCKETS = 8
MAX_DATA_SIZE = 4096

FAR_NO_ACTION = 0x00
FAR_ROUTING_ACTIVATION = 0x10
SYNC_OK = 0x00

POWER_NOT_READY = 0x00
POWER_READY = 0x01

ANNOUNCE_COUNT = 3
ANNOUNCE_INTERVAL_MS = 100
DUPLICATE_MULTIPLIER = 2

UDP_SAMPLES_PER_FRAME = 4

# ── 조작 종류 ────────────────────────────────────────────────────────────────

OP_POWER_ON = "POWER_ON"
OP_SET_POWER = "SET_POWER"
OP_REQ_VID = "REQ_VID"
OP_REQ_VID_EID = "REQ_VID_EID"
OP_REQ_VID_VIN = "REQ_VID_VIN"
OP_STATUS_REQ = "STATUS_REQ"
OP_POWERMODE_REQ = "POWERMODE_REQ"
OP_RESET = "RESET"
OP_IDLE = "IDLE"

OP_KINDS: tuple[str, ...] = (
    OP_POWER_ON,
    OP_SET_POWER,
    OP_REQ_VID,
    OP_REQ_VID_EID,
    OP_REQ_VID_VIN,
    OP_STATUS_REQ,
    OP_POWERMODE_REQ,
    OP_RESET,
    OP_IDLE,
)

Op = tuple[str, int, int]

# ── 도메인 · 결함 시나리오 ───────────────────────────────────────────────────

DOMAIN_ORDER: tuple[str, ...] = (
    "ANNOUNCE",
    "IDENTITY",
    "RESPONSE",
    "FILTER",
    "ENTITY",
    "POWERMODE",
)

LIMITATION_KEY = "udp_multicast_rx_drop_unobservable"
UNCLASSIFIED_REASON = "unclassified_mismatch"

SCENARIO_ORDER: tuple[str, ...] = (
    "announcement_missing",
    "announcement_duplicate",
    "announcement_wrong_vin",
    "announcement_wrong_la",
    "announcement_wrong_eid",
    "announcement_wrong_far",
    "vid_req_node_silent",
    "duplicate_vid_response",
    "vid_response_wrong_gid",
    "eid_filter_ignored",
    "eid_unknown_answered",
    "vin_filter_ignored",
    "entity_status_ignored",
    "entity_status_overreports_sockets",
    "power_mode_always_ready",
    "power_mode_request_ignored",
    LIMITATION_KEY,
)

FAULT_DOMAINS: dict[str, str] = {
    "announcement_missing": "ANNOUNCE",
    "announcement_duplicate": "ANNOUNCE",
    "announcement_wrong_vin": "IDENTITY",
    "announcement_wrong_la": "IDENTITY",
    "announcement_wrong_eid": "IDENTITY",
    "announcement_wrong_far": "IDENTITY",
    "vid_req_node_silent": "RESPONSE",
    "duplicate_vid_response": "RESPONSE",
    "vid_response_wrong_gid": "IDENTITY",
    "eid_filter_ignored": "FILTER",
    "eid_unknown_answered": "FILTER",
    "vin_filter_ignored": "FILTER",
    "entity_status_ignored": "ENTITY",
    "entity_status_overreports_sockets": "ENTITY",
    "power_mode_always_ready": "POWERMODE",
    "power_mode_request_ignored": "POWERMODE",
}

FAULT_SWITCHES: tuple[str, ...] = (
    *FAULT_DOMAINS.keys(),
    LIMITATION_KEY,
)
EMPTY_FAULTS: frozenset[str] = frozenset()

COUNTER_KEYS: tuple[str, ...] = (
    "resets",
    "power_ons",
    "power_off_sets",
    "announcements",
    "vid_responses",
    "vid_eid_responses",
    "vid_vin_responses",
    "status_responses",
    "pm_responses",
    "udp_rx_samples",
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
class VehicleIdentity:
    """시드가 고르는 합성 차량 식별자 묶음 — VIN·GID 는 3대 공유, EID 는 엔티티별."""

    vin: str
    other_vin: str
    gid: int
    other_gid: int
    eid_gateway: int
    eid_chassis: int
    eid_body: int
    eid_unknown: int

    def as_dict(self) -> dict[str, Any]:
        return {
            "vin": self.vin,
            "other_vin": self.other_vin,
            "gid": f"{self.gid:012X}",
            "other_gid": f"{self.other_gid:012X}",
            "eid_gateway": f"{self.eid_gateway:012X}",
            "eid_chassis": f"{self.eid_chassis:012X}",
            "eid_body": f"{self.eid_body:012X}",
            "eid_unknown": f"{self.eid_unknown:012X}",
        }


def pick_identity(seed: int) -> VehicleIdentity:
    """시드가 고르는 합성 차량 식별자(VIN 17자 · EID 3개 + 모르는 EID · GID)."""
    raw = SplitMix64(seed ^ 0x26A5000000000027).next_u64()
    serial = raw % 100_000_000
    vin = f"{VIN_PREFIX}{serial:08d}"
    other_vin = f"{VIN_PREFIX}{(serial + 1) % 100_000_000:08d}"
    base = (raw >> 32) % 200
    eid_gateway = EID_PREFIX | base
    eid_chassis = EID_PREFIX | (base + 1)
    eid_body = EID_PREFIX | (base + 2)
    eid_unknown = EID_PREFIX | ((base + 0x80) & 0xFF)
    gid = GID_PREFIX | ((raw >> 16) % 250)
    other_gid = gid + 1
    return VehicleIdentity(
        vin=vin,
        other_vin=other_vin,
        gid=gid,
        other_gid=other_gid,
        eid_gateway=eid_gateway,
        eid_chassis=eid_chassis,
        eid_body=eid_body,
        eid_unknown=eid_unknown,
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
    half = (
        z
        * math.sqrt(p * (1.0 - p) / total + z * z / (4.0 * total * total))
        / denom
    )
    lo = max(0.0, centre - half) * 100.0
    hi = min(1.0, centre + half) * 100.0
    return round(lo, 4), round(hi, 4)


# ── 가상 DoIP 엔티티 · 세그먼트 ──────────────────────────────────────────────


@dataclass(frozen=True)
class NodeConfig:
    node_id: str
    logical_address: int
    eid: int
    node_type: int
    max_sockets: int
    far: int
    vin: str
    gid: int


@dataclass
class NodeState:
    power_mode: int = POWER_NOT_READY
    announce_remaining: int = 0
    announce_next_t: int = 0


@dataclass(frozen=True)
class VidPayload:
    """0x0004 차량 안내·차량 식별 응답 공통 페이로드(합성)."""

    la: int
    eid: int
    gid: int
    far: int
    sync: int
    vin: str

    def line(self, tag: str, node_id: str) -> str:
        return (
            f"{tag} {node_id} la={self.la:04X} eid={self.eid:012X} "
            f"gid={self.gid:012X} far={self.far:02X} sync={self.sync:02X} "
            f"vin={self.vin}"
        )


def build_nodes(identity: VehicleIdentity) -> tuple[NodeConfig, ...]:
    """차량 식별자 하나로 엔티티 3대 설정을 만든다(G · C · B)."""
    gateway = NodeConfig(
        node_id=NODE_GATEWAY,
        logical_address=GATEWAY_LA,
        eid=identity.eid_gateway,
        node_type=NODE_TYPE_GATEWAY,
        max_sockets=GATEWAY_MAX_SOCKETS,
        far=FAR_ROUTING_ACTIVATION,
        vin=identity.vin,
        gid=identity.gid,
    )
    chassis = NodeConfig(
        node_id=NODE_CHASSIS,
        logical_address=CHASSIS_LA,
        eid=identity.eid_chassis,
        node_type=NODE_TYPE_NODE,
        max_sockets=NODE_MAX_SOCKETS,
        far=FAR_NO_ACTION,
        vin=identity.vin,
        gid=identity.gid,
    )
    body = NodeConfig(
        node_id=NODE_BODY,
        logical_address=BODY_LA,
        eid=identity.eid_body,
        node_type=NODE_TYPE_NODE,
        max_sockets=NODE_MAX_SOCKETS,
        far=FAR_NO_ACTION,
        vin=identity.vin,
        gid=identity.gid,
    )
    return (gateway, chassis, body)


class Segment:
    """합성 DoIP 세그먼트 1벌 — 엔티티 3대 · 전원 모드 · 안내 스케줄 · 출력."""

    def __init__(self, identity: VehicleIdentity) -> None:
        self.identity = identity
        self.nodes: tuple[NodeConfig, ...] = build_nodes(identity)
        self.node_by_la: dict[int, NodeConfig] = {
            c.logical_address: c for c in self.nodes
        }
        self.states: dict[str, NodeState] = {
            c.node_id: NodeState() for c in self.nodes
        }
        self.faults: frozenset[str] = EMPTY_FAULTS
        self.outputs: list[str] = []
        self.counters: dict[str, int] = {k: 0 for k in COUNTER_KEYS}

    # ── 관측 ──
    def view(self) -> tuple[Any, ...]:
        power = tuple(self.states[n].power_mode for n in NODE_ORDER)
        return (power, tuple(self.outputs))

    def state_key(self) -> tuple[Any, ...]:
        return (self.view(), tuple(sorted(self.counters.items())))

    def _bump(self, name: str, amount: int = 1) -> None:
        self.counters[name] += amount

    def _emit(self, line: str) -> None:
        self.outputs.append(line)
        if LIMITATION_KEY in self.faults:
            self._bump("udp_rx_samples", UDP_SAMPLES_PER_FRAME)

    # ── 페이로드 ──
    def _announce_payload(self, cfg: NodeConfig) -> VidPayload:
        la = cfg.logical_address
        eid = cfg.eid
        gid = cfg.gid
        far = cfg.far
        vin = cfg.vin
        faults = self.faults
        if cfg.node_id == NODE_GATEWAY:
            if "announcement_wrong_la" in faults:
                la = CHASSIS_LA
            if "announcement_wrong_eid" in faults:
                eid = self.identity.eid_chassis
            if "announcement_wrong_vin" in faults:
                vin = self.identity.other_vin
            if "announcement_wrong_far" in faults:
                far = FAR_NO_ACTION
        return VidPayload(
            la=la, eid=eid, gid=gid, far=far, sync=SYNC_OK, vin=vin
        )

    def _vid_payload(self, cfg: NodeConfig) -> VidPayload:
        gid = cfg.gid
        if (
            cfg.node_id == NODE_CHASSIS
            and "vid_response_wrong_gid" in self.faults
        ):
            gid = self.identity.other_gid
        return VidPayload(
            la=cfg.logical_address,
            eid=cfg.eid,
            gid=gid,
            far=cfg.far,
            sync=SYNC_OK,
            vin=cfg.vin,
        )

    # ── 상태 변경 ──
    def _reset_state(self) -> None:
        for cfg in self.nodes:
            st = self.states[cfg.node_id]
            st.power_mode = POWER_NOT_READY
            st.announce_remaining = 0
            st.announce_next_t = 0
        self._bump("resets")

    def _handle_power_on(self, t_ms: int) -> None:
        faults = self.faults
        for cfg in self.nodes:
            st = self.states[cfg.node_id]
            st.power_mode = POWER_READY
            slots = ANNOUNCE_COUNT
            if (
                cfg.node_id == NODE_GATEWAY
                and "announcement_missing" in faults
            ):
                slots = 0
            st.announce_remaining = slots
            st.announce_next_t = t_ms + ANNOUNCE_INTERVAL_MS
            self._bump("power_ons")

    def _advance_announcements(self, t_ms: int) -> None:
        faults = self.faults
        for cfg in self.nodes:
            st = self.states[cfg.node_id]
            if st.announce_remaining <= 0 or t_ms < st.announce_next_t:
                continue
            payload = self._announce_payload(cfg)
            line = payload.line("ANN", cfg.node_id)
            self._emit(line)
            self._bump("announcements")
            if (
                cfg.node_id == NODE_GATEWAY
                and "announcement_duplicate" in faults
            ):
                for _ in range(DUPLICATE_MULTIPLIER - 1):
                    self._emit(line)
                    self._bump("announcements")
            st.announce_remaining -= 1
            st.announce_next_t += ANNOUNCE_INTERVAL_MS

    def _handle_set_power(self, la: int, mode: int) -> None:
        cfg = self.node_by_la.get(la)
        if cfg is None:
            return
        st = self.states[cfg.node_id]
        st.power_mode = mode
        if mode != POWER_READY:
            st.announce_remaining = 0
            self._bump("power_off_sets")

    def _is_ready(self, cfg: NodeConfig) -> bool:
        return self.states[cfg.node_id].power_mode == POWER_READY

    def _handle_req_vid(self) -> None:
        faults = self.faults
        for cfg in self.nodes:
            if not self._is_ready(cfg):
                continue
            if cfg.node_id == NODE_CHASSIS and "vid_req_node_silent" in faults:
                continue
            line = self._vid_payload(cfg).line("VRSP", cfg.node_id)
            self._emit(line)
            self._bump("vid_responses")
            if cfg.node_id == NODE_BODY and "duplicate_vid_response" in faults:
                self._emit(line)
                self._bump("vid_responses")

    def _handle_req_vid_eid(self, eid: int) -> None:
        faults = self.faults
        for cfg in self.nodes:
            if not self._is_ready(cfg):
                continue
            accept = cfg.eid == eid
            if "eid_filter_ignored" in faults:
                accept = True
            if cfg.node_id == NODE_CHASSIS and "eid_unknown_answered" in faults:
                accept = True
            if not accept:
                continue
            self._emit(self._vid_payload(cfg).line("VRSP", cfg.node_id))
            self._bump("vid_eid_responses")

    def _handle_req_vid_vin(self, vin_selector: int) -> None:
        faults = self.faults
        requested = (
            self.identity.vin
            if vin_selector == 0
            else self.identity.other_vin
        )
        for cfg in self.nodes:
            if not self._is_ready(cfg):
                continue
            accept = cfg.vin == requested
            if cfg.node_id == NODE_GATEWAY and "vin_filter_ignored" in faults:
                accept = True
            if not accept:
                continue
            self._emit(self._vid_payload(cfg).line("VRSP", cfg.node_id))
            self._bump("vid_vin_responses")

    def _handle_status_req(self, la: int) -> None:
        cfg = self.node_by_la.get(la)
        if cfg is None:
            return
        if (
            cfg.node_id == NODE_GATEWAY
            and "entity_status_ignored" in self.faults
        ):
            return
        node_type = cfg.node_type
        sockets = cfg.max_sockets
        if (
            cfg.node_id == NODE_GATEWAY
            and "entity_status_overreports_sockets" in self.faults
        ):
            sockets = OVERREPORT_SOCKETS
        self._emit(
            f"STAT {cfg.node_id} nt={node_type:02X} sock={sockets} "
            f"data={MAX_DATA_SIZE}"
        )
        self._bump("status_responses")

    def _handle_powermode_req(self, la: int) -> None:
        cfg = self.node_by_la.get(la)
        if cfg is None:
            return
        if (
            cfg.node_id == NODE_CHASSIS
            and "power_mode_request_ignored" in self.faults
        ):
            return
        st = self.states[cfg.node_id]
        mode = st.power_mode
        if (
            cfg.node_id == NODE_CHASSIS
            and "power_mode_always_ready" in self.faults
        ):
            mode = POWER_READY
        self._emit(f"PM {cfg.node_id} mode={mode:02X}")
        self._bump("pm_responses")

    def step(self, op: Op, t_ms: int) -> None:
        self.outputs = []
        kind, la, arg = op
        if kind == OP_RESET:
            self._reset_state()
            return
        if kind == OP_POWER_ON:
            self._handle_power_on(t_ms)
        elif kind == OP_SET_POWER:
            self._handle_set_power(la, arg)
        elif kind == OP_REQ_VID:
            self._handle_req_vid()
        elif kind == OP_REQ_VID_EID:
            self._handle_req_vid_eid(arg)
        elif kind == OP_REQ_VID_VIN:
            self._handle_req_vid_vin(arg)
        elif kind == OP_STATUS_REQ:
            self._handle_status_req(la)
        elif kind == OP_POWERMODE_REQ:
            self._handle_powermode_req(la)
        self._advance_announcements(t_ms)


# ── 감독관 · 사유 분류 ───────────────────────────────────────────────────────


def _parse_line(line: str) -> tuple[str, str, dict[str, str]]:
    """관측 1줄 → (태그, 노드, 필드 사전)."""
    parts = line.split()
    tag = parts[0] if parts else ""
    node = parts[1] if len(parts) > 1 else ""
    fields: dict[str, str] = {}
    for tok in parts[2:]:
        key, sep, value = tok.partition("=")
        if sep:
            fields[key] = value
    return tag, node, fields


ANN_FIELD_REASONS: tuple[tuple[str, str], ...] = (
    ("la", "announcement_wrong_la"),
    ("eid", "announcement_wrong_eid"),
    ("vin", "announcement_wrong_vin"),
    ("far", "announcement_wrong_far"),
    ("sync", "announcement_wrong_sync"),
    ("gid", "announcement_wrong_gid"),
)

VID_FIELD_REASONS: tuple[tuple[str, str], ...] = (
    ("gid", "vid_response_wrong_gid"),
    ("vin", "vid_response_wrong_vin"),
    ("la", "vid_response_wrong_la"),
    ("eid", "vid_response_wrong_eid"),
    ("far", "vid_response_wrong_far"),
)

STAT_FIELD_REASONS: tuple[tuple[str, str], ...] = (
    ("sock", "entity_status_overreports_sockets"),
    ("nt", "entity_status_wrong_node_type"),
    ("data", "entity_status_wrong_max_data"),
)


def _lines_of(
    lines: list[tuple[str, str, dict[str, str]]], tag: str, node: str
) -> list[tuple[str, str, dict[str, str]]]:
    return [p for p in lines if p[0] == tag and p[1] == node]


def _classify_ann(
    r_out: tuple[str, ...], f_out: tuple[str, ...]
) -> str | None:
    r_ann = [_parse_line(x) for x in r_out if x.startswith("ANN ")]
    f_ann = [_parse_line(x) for x in f_out if x.startswith("ANN ")]
    if not r_ann and not f_ann:
        return None
    for node in NODE_ORDER:
        r_lines = _lines_of(r_ann, "ANN", node)
        f_lines = _lines_of(f_ann, "ANN", node)
        if r_lines and not f_lines:
            return "announcement_missing"
        if f_lines and not r_lines:
            return "announcement_unexpected"
        if len(f_lines) > len(r_lines):
            return "announcement_duplicate"
        if len(r_lines) > len(f_lines):
            return "announcement_missing"
        r_fields = r_lines[0][2]
        f_fields = f_lines[0][2]
        for key, reason in ANN_FIELD_REASONS:
            if r_fields.get(key) != f_fields.get(key):
                return reason
    return UNCLASSIFIED_REASON


def _classify_vid(
    kind: str, r_out: tuple[str, ...], f_out: tuple[str, ...]
) -> str | None:
    r_vid = [_parse_line(x) for x in r_out if x.startswith("VRSP ")]
    f_vid = [_parse_line(x) for x in f_out if x.startswith("VRSP ")]
    if not r_vid and not f_vid:
        return None
    if kind == OP_REQ_VID:
        for node in NODE_ORDER:
            r_lines = _lines_of(r_vid, "VRSP", node)
            f_lines = _lines_of(f_vid, "VRSP", node)
            if r_lines and not f_lines:
                return "vid_req_node_silent"
            if len(f_lines) > len(r_lines):
                return "duplicate_vid_response"
            if len(r_lines) > len(f_lines):
                return "vid_req_node_silent"
        for node in NODE_ORDER:
            r_lines = _lines_of(r_vid, "VRSP", node)
            f_lines = _lines_of(f_vid, "VRSP", node)
            if not r_lines or not f_lines:
                continue
            r_fields = r_lines[0][2]
            f_fields = f_lines[0][2]
            for key, reason in VID_FIELD_REASONS:
                if r_fields.get(key) != f_fields.get(key):
                    return reason
        return UNCLASSIFIED_REASON
    if kind == OP_REQ_VID_EID:
        if not r_vid and f_vid:
            return "eid_unknown_answered"
        if f_vid and not r_vid:
            return "eid_request_unexpected"
        if len(f_vid) > len(r_vid):
            return "eid_filter_ignored"
        if len(f_vid) < len(r_vid):
            return "eid_req_target_silent"
        return UNCLASSIFIED_REASON
    if kind == OP_REQ_VID_VIN:
        if not r_vid and f_vid:
            return "vin_filter_ignored"
        if f_vid and not r_vid:
            return "vin_request_unexpected"
        if len(f_vid) < len(r_vid):
            return "vin_req_node_silent"
        return UNCLASSIFIED_REASON
    return UNCLASSIFIED_REASON


def _classify_stat(
    r_out: tuple[str, ...], f_out: tuple[str, ...]
) -> str | None:
    r_stat = [_parse_line(x) for x in r_out if x.startswith("STAT ")]
    f_stat = [_parse_line(x) for x in f_out if x.startswith("STAT ")]
    if not r_stat and not f_stat:
        return None
    if r_stat and not f_stat:
        return "entity_status_ignored"
    if f_stat and not r_stat:
        return "entity_status_unexpected"
    r_fields = r_stat[0][2]
    f_fields = f_stat[0][2]
    for key, reason in STAT_FIELD_REASONS:
        if r_fields.get(key) != f_fields.get(key):
            return reason
    return UNCLASSIFIED_REASON


def _classify_pm(
    r_out: tuple[str, ...], f_out: tuple[str, ...]
) -> str | None:
    r_pm = [_parse_line(x) for x in r_out if x.startswith("PM ")]
    f_pm = [_parse_line(x) for x in f_out if x.startswith("PM ")]
    if not r_pm and not f_pm:
        return None
    if r_pm and not f_pm:
        return "power_mode_request_ignored"
    if f_pm and not r_pm:
        return "power_mode_unexpected"
    if r_pm[0][2].get("mode") != f_pm[0][2].get("mode"):
        return "power_mode_always_ready"
    return UNCLASSIFIED_REASON


def classify_mismatch(ctx: str, ref_view: Any, flt_view: Any) -> str:
    """기준·결함 관측 차이 1건 → 합성 사유 코드."""
    _r_power, r_out = ref_view
    _f_power, f_out = flt_view
    kind = ctx.split()[0] if ctx else ""
    for classifier in (
        lambda: _classify_ann(r_out, f_out),
        lambda: _classify_vid(kind, r_out, f_out),
        lambda: _classify_stat(r_out, f_out),
        lambda: _classify_pm(r_out, f_out),
    ):
        reason = classifier()
        if reason is not None:
            return reason
    return UNCLASSIFIED_REASON


class DiscoveryMonitor:
    """기준·결함 세그먼트 락스텝 대조 감독관 — 래치 · 사유 · 복구."""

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
    """프로브 벡터용 관측 문자열(전체 값)."""
    power, outs = view
    out_s = " + ".join(outs) or "-"
    power_s = ",".join(f"{p}" for p in power)
    return f"out[{out_s}] power[{power_s}]"


def _short_line(line: str) -> str:
    """프로브 표용 짧은 표기 — 긴 식별자 앞부분을 `..` 로 줄인다."""
    parts = line.split()
    if not parts:
        return line
    tag = parts[0]
    node = parts[1] if len(parts) > 1 and "=" not in parts[1] else ""
    rest = parts[2:] if node else parts[1:]
    short: list[str] = []
    for tok in rest:
        key, sep, value = tok.partition("=")
        if sep and key == "eid" and len(value) == 12:
            tok = f"eid=..{value[8:]}"
        elif sep and key == "gid" and len(value) == 12:
            tok = f"gid=..{value[8:]}"
        elif sep and key == "vin" and len(value) == VIN_LENGTH:
            tok = f"vin=..{value[13:]}"
        short.append(tok)
    head = f"{tag} {node}" if node else tag
    return (head + " " + " ".join(short)).strip()


def format_probe(view: Any) -> str:
    """프로브 표용 관측 — 짧은 표기 여러 줄을 `+` 로 잇는다."""
    _power, outs = view
    if not outs:
        return "-"
    return " + ".join(_short_line(line) for line in outs)
