"""차량 SW QA #5 — 가상 SOME/IP & SOME/IP-SD 결함 주입 시뮬레이션.

표준 라이브러리만으로 가상 서버(SOME/IP-SD OfferService · SubscribeAck ·
메서드 응답 · 이벤트 통지)와 클라이언트(FindService · SubscribeEventgroup ·
Request · 통지 수신·타임아웃 판정)를 이벤트 시계 위에서 돌린다.

    · 정상 시퀀스 3갈래 × 200회 — Find→Offer→Subscribe→Ack→요청/응답→통지,
      주기 Offer 갱신, 재부팅 플래그를 본 정상 재부팅 복귀
    · 결함 시나리오 14종 × 200회 + 같은 시드 정상 대조 200회/종
      1. offer_ttl_expired               OfferService TTL 만료(갱신 누락)
      2. subscribe_ack_timeout           SubscribeEventgroupAck 유실
      3. subscribe_nack_rejected         SubscribeAck TTL=0 (NACK)
      4. method_response_timeout         메서드 응답 유실 → 50 ms 타임아웃
      5. session_id_jump_or_dup          응답 Session ID 점프·이전 세션 중복
      6. protocol_version_mismatch       응답 Protocol Version 0x02
      7. interface_version_mismatch      응답 Interface Version 0x02
      8. invalid_return_code             응답 반환 코드 0x7F(미정의)
      9. length_field_mismatch           SOME/IP Length 필드 +4
     10. event_burst_drop                이벤트 통지 3~7개 연속 유실
     11. client_id_spoof                 응답 Client ID 바꿔치기
     12. reboot_flag_reset_missed        재부팅 Offer 유실 → SD 세션 되돌아감
     13. malformed_sd_option_overrun     SD 옵션 Length 0x0009→0x000A
     14. wrong_message_type              응답 Message Type 0x80→0x00
    · 의도된 한계 1종 — source_endpoint_spoof_unseen(출발지 엔드포인트 미검증)

실제 차량·ECU·이더넷/TSN 스택·vsomeip·AUTOSAR 스택 실측이 아니며 AUTOSAR 적합성
인증도 아니다. 가상 시계 상수(ms)와 전달 지연 1~2 ms 는 합성 값이다.

    python3 experiments/vehicle_sw/someip_sd/someip_sim.py \\
        --json reports/vehicle-sw-someip05/run.json
"""

from __future__ import annotations

import argparse
import datetime as dt
import heapq
import json
import os
import platform
import struct
import sys
import time
from collections import Counter
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from functools import partial
from pathlib import Path
from typing import Any

if str(Path(__file__).resolve().parents[3]) not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from experiments.vehicle_sw.someip_sd import someip as P
from experiments.vehicle_sw.someip_sd.someip import (
    CLIENT_ID,
    CLIENT_IP,
    CLIENT_PORT,
    EVENT_ID,
    EVENTGROUP_ID,
    INSTANCE_ID,
    INTERFACE_VERSION,
    L4_UDP,
    MAJOR_VERSION,
    METHOD_GET,
    MINOR_VERSION,
    SERVER_IP,
    SERVER_PORT,
    SERVICE_ID,
    SdClient,
    SdEntryType,
    SdOption,
    SomeIpMessage,
    SplitMix64,
    SubState,
    build_sd_datagram,
    corrupt_length_field,
    corrupt_sd_option_length,
    offer_entry,
    patch_u8,
    patch_u16,
    subscribe_ack_entry,
    subscribe_entry,
)

SCHEMA_VERSION = 1
BASE_SEED = 20261229
DEFAULT_NORMAL_TRIALS = 200
DEFAULT_FAULT_TRIALS = 200

NORMAL_SUITES: tuple[str, ...] = (
    "normal_find_subscribe_flow",
    "normal_periodic_offer_renewal",
    "normal_server_reboot_with_flag",
)


# ── 결함 계획·시나리오 계약 ─────────────────────────────────────────────────
@dataclass(frozen=True)
class FaultPlan:
    """한 시행에 켜는 결함 스위치와 시험 길이(ms)."""

    key: str
    duration_ms: float = 900.0
    periodic_offer_from_ms: float | None = 1000.0
    find_at_ms: float | None = 5.0
    stop_offer_renewals: bool = False
    drop_subscribe_ack: bool = False
    nack_subscribe: bool = False
    drop_first_response: bool = False
    response_fault: str = ""
    event_drop: bool = False
    reboot_at_ms: float | None = None
    drop_reboot_offer: bool = False
    corrupt_sd_option_length: bool = False
    spoof_response_endpoint: bool = False


@dataclass(frozen=True)
class ScenarioSpec:
    """결함 시나리오 한 개의 계약."""

    key: str
    title: str
    fault_kind: str
    fault_description: str
    expected_reasons: tuple[str, ...]
    expected_final_state: str
    recovered_expected: bool
    detection: str  # "detected" | "limitation"
    limitation: str
    detail: str
    plan: FaultPlan


SCENARIOS: tuple[ScenarioSpec, ...] = (
    ScenarioSpec(
        key="offer_ttl_expired",
        title="OfferService TTL 만료(갱신 누락)",
        fault_kind="offer_renewal_stopped",
        fault_description="주기 OfferService 갱신(1,000 ms)을 3회 멈춰 "
        "TTL 3,000 ms 가 지나게 한다",
        expected_reasons=("offer_ttl_expired",),
        expected_final_state="up/SUBSCRIBED",
        recovered_expected=True,
        detection="detected",
        limitation="",
        detail="TTL 3,000 ms + 유예 50 ms 뒤 만료 판정 → FindService 재발견·"
        "재구독 → 다시 Offer를 받으면 복구",
        plan=FaultPlan(
            key="offer_ttl_expired",
            duration_ms=3500.0,
            periodic_offer_from_ms=1000.0,
            find_at_ms=5.0,
            stop_offer_renewals=True,
        ),
    ),
    ScenarioSpec(
        key="subscribe_ack_timeout",
        title="SubscribeEventgroupAck 유실",
        fault_kind="subscribe_ack_dropped",
        fault_description="첫 구독의 SubscribeEventgroupAck 를 전달하지 않는다",
        expected_reasons=("subscribe_ack_timeout",),
        expected_final_state="up/SUBSCRIBED",
        recovered_expected=True,
        detection="detected",
        limitation="",
        detail="Ack 100 ms 안에 없으면 NONE 으로 되돌리고 재구독",
        plan=FaultPlan(
            key="subscribe_ack_timeout",
            drop_subscribe_ack=True,
        ),
    ),
    ScenarioSpec(
        key="subscribe_nack_rejected",
        title="SubscribeAck TTL=0 (NACK)",
        fault_kind="subscribe_nack",
        fault_description="첫 SubscribeEventgroupAck 의 TTL 을 0 으로 보낸다",
        expected_reasons=("subscribe_nack_rejected",),
        expected_final_state="up/SUBSCRIBED",
        recovered_expected=True,
        detection="detected",
        limitation="",
        detail="Ack TTL 0 → REJECTED, 25 ms 뒤 재구독으로 복구",
        plan=FaultPlan(
            key="subscribe_nack_rejected",
            nack_subscribe=True,
        ),
    ),
    ScenarioSpec(
        key="method_response_timeout",
        title="메서드 응답 유실(50 ms 타임아웃)",
        fault_kind="response_dropped",
        fault_description="첫 Request 에 대한 Response 를 전달하지 않는다",
        expected_reasons=("method_response_timeout",),
        expected_final_state="up/SUBSCRIBED",
        recovered_expected=True,
        detection="detected",
        limitation="",
        detail="요청 50 ms 타임아웃(세션 1) → 새 세션(2)으로 재요청",
        plan=FaultPlan(
            key="method_response_timeout",
            drop_first_response=True,
        ),
    ),
    ScenarioSpec(
        key="session_id_jump_or_dup",
        title="Session ID 점프 또는 이전 세션 중복",
        fault_kind="session_id_mismatch",
        fault_description="시드에 따라 첫 응답의 Session ID 를 +3 점프시키거나 "
        "둘째 요청 응답 자리에 1번 세션 응답을 중복 전달한다",
        expected_reasons=("session_id_mismatch", "session_id_duplicate"),
        expected_final_state="up/SUBSCRIBED",
        recovered_expected=True,
        detection="detected",
        limitation="",
        detail="진행 중 요청 세션과 다른 응답 세션 → 거부 후 새 세션으로 재요청",
        plan=FaultPlan(
            key="session_id_jump_or_dup",
            response_fault="session_jump_or_dup",
        ),
    ),
    ScenarioSpec(
        key="protocol_version_mismatch",
        title="Protocol Version 불일치",
        fault_kind="protocol_version",
        fault_description="첫 응답 헤더의 Protocol Version(0x01)을 0x02 로 바꾼다",
        expected_reasons=("protocol_version_mismatch",),
        expected_final_state="up/SUBSCRIBED",
        recovered_expected=True,
        detection="detected",
        limitation="",
        detail="헤더 Protocol Version != 0x01 → 응답 거부·재요청",
        plan=FaultPlan(
            key="protocol_version_mismatch",
            response_fault="protocol_version",
        ),
    ),
    ScenarioSpec(
        key="interface_version_mismatch",
        title="Interface Version 불일치",
        fault_kind="interface_version",
        fault_description="첫 응답 헤더의 Interface Version(0x01)을 0x02 로 바꾼다",
        expected_reasons=("interface_version_mismatch",),
        expected_final_state="up/SUBSCRIBED",
        recovered_expected=True,
        detection="detected",
        limitation="",
        detail="서비스 기대 Interface Version 과 다름 → 응답 거부·재요청",
        plan=FaultPlan(
            key="interface_version_mismatch",
            response_fault="interface_version",
        ),
    ),
    ScenarioSpec(
        key="invalid_return_code",
        title="미정의 반환 코드",
        fault_kind="return_code_invalid",
        fault_description="첫 RESPONSE 의 Return Code 를 미정의 값 0x7F 로 바꾼다",
        expected_reasons=("invalid_return_code",),
        expected_final_state="up/SUBSCRIBED",
        recovered_expected=True,
        detection="detected",
        limitation="",
        detail="반환 코드 0x7F 는 E_OK~E_WRONG_MESSAGE_TYPE 밖 → 응답 거부·재요청",
        plan=FaultPlan(
            key="invalid_return_code",
            response_fault="invalid_return_code",
        ),
    ),
    ScenarioSpec(
        key="length_field_mismatch",
        title="SOME/IP Length 필드 불일치",
        fault_kind="length_field",
        fault_description="첫 응답의 Length 필드 선언값을 실제보다 4 늘린다",
        expected_reasons=("length_field_mismatch",),
        expected_final_state="up/SUBSCRIBED",
        recovered_expected=True,
        detection="detected",
        limitation="",
        detail="Length ≠ 데이터그램 길이 - 8 → 프레이밍 단계에서 폐기·재요청",
        plan=FaultPlan(
            key="length_field_mismatch",
            response_fault="length",
        ),
    ),
    ScenarioSpec(
        key="event_burst_drop",
        title="이벤트 통지 연속 유실",
        fault_kind="event_burst_drop",
        fault_description="구독 뒤 이벤트를 3~7개 연속으로 전달하지 않는다"
        "(첫 유실 위치 2~4는 시드별)",
        expected_reasons=("event_sequence_gap", "event_timeout"),
        expected_final_state="up/SUBSCRIBED",
        recovered_expected=True,
        detection="detected",
        limitation="",
        detail="3개 유실은 다음 통지에서 세션·payload seq 점프(약 300 ms), "
        "4개 이상은 450 ms 타임아웃 → 프로브 요청·통지 재개로 복구",
        plan=FaultPlan(
            key="event_burst_drop",
            duration_ms=1500.0,
            event_drop=True,
        ),
    ),
    ScenarioSpec(
        key="client_id_spoof",
        title="응답 Client ID 바꿔치기",
        fault_kind="client_id_spoof",
        fault_description="첫 응답의 Client ID 를 0x0010 → 0x0099 로 바꾼다",
        expected_reasons=("client_id_spoof",),
        expected_final_state="up/SUBSCRIBED",
        recovered_expected=True,
        detection="detected",
        limitation="",
        detail="요청자 Client ID 와 다른 응답 → 거부·재요청",
        plan=FaultPlan(
            key="client_id_spoof",
            response_fault="client_id",
        ),
    ),
    ScenarioSpec(
        key="reboot_flag_reset_missed",
        title="재부팅 플래그 누락(SD 세션 되돌아감)",
        fault_kind="reboot_flag_dropped",
        fault_description="700 ms 서버 재부팅 직후 재부팅 플래그를 단 Offer 를 "
        "전달하지 않는다",
        expected_reasons=("reboot_flag_reset_missed",),
        expected_final_state="up/SUBSCRIBED",
        recovered_expected=True,
        detection="detected",
        limitation="",
        detail="재부팅으로 SD 세션이 1부터 다시 시작 — 플래그를 못 본 클라이언트가 "
        "다음 주기 Offer(세션 2 ≤ 직전 2)에서 누락을 판정 → 상태 초기화·재구독",
        plan=FaultPlan(
            key="reboot_flag_reset_missed",
            duration_ms=1300.0,
            reboot_at_ms=P.REBOOT_AT_MS,
            drop_reboot_offer=True,
        ),
    ),
    ScenarioSpec(
        key="malformed_sd_option_overrun",
        title="SD 옵션 Length 경계 초과",
        fault_kind="sd_option_length",
        fault_description="첫 Offer 의 IPv4 엔드포인트 옵션 Length 를 "
        "0x0009 → 0x000A 로 1 늘린다",
        expected_reasons=("sd_length_mismatch",),
        expected_final_state="up/SUBSCRIBED",
        recovered_expected=True,
        detection="detected",
        limitation="",
        detail="옵션 Length 가 남은 옵션 배열 바이트를 넘어섬 → SD 폐기·"
        "FindService 재요청",
        plan=FaultPlan(
            key="malformed_sd_option_overrun",
            corrupt_sd_option_length=True,
        ),
    ),
    ScenarioSpec(
        key="wrong_message_type",
        title="응답 Message Type 바꿔치기",
        fault_kind="wrong_message_type",
        fault_description="첫 RESPONSE(0x80)의 Message Type 을 REQUEST(0x00)로 "
        "바꾼다",
        expected_reasons=("wrong_message_type",),
        expected_final_state="up/SUBSCRIBED",
        recovered_expected=True,
        detection="detected",
        limitation="",
        detail="RESPONSE 가 아닌 메시지 타입 → 거부·재요청",
        plan=FaultPlan(
            key="wrong_message_type",
            response_fault="wrong_type",
        ),
    ),
    ScenarioSpec(
        key="source_endpoint_spoof_unseen",
        title="출발지 엔드포인트 위조(의도된 한계)",
        fault_kind="source_endpoint_spoof",
        fault_description="정상 응답 대신 다른 출발지 엔드포인트에서 보낸 위조 "
        "응답(헤더·세션·버전은 모두 유효)을 클라이언트에 전달한다",
        expected_reasons=(),
        expected_final_state="up/SUBSCRIBED",
        recovered_expected=False,
        detection="limitation",
        limitation="SOME/IP 헤더에는 출발지 IP·포트가 없고 이 모델은 수신 "
        "엔드포인트를 전달하지 않는다 — 출발지 검증·SecOC/TLS 는 범위 밖",
        detail="같은 세션·Client ID·버전의 위조 응답을 정상 응답으로 받아들인다",
        plan=FaultPlan(
            key="source_endpoint_spoof_unseen",
            spoof_response_endpoint=True,
        ),
    ),
)

SCENARIO_BY_KEY: dict[str, ScenarioSpec] = {s.key: s for s in SCENARIOS}


@dataclass
class TrialOutcome:
    detected: bool
    reason: str
    latency_ms: float | None
    recovered: bool
    final_state: str
    signals: list[str]
    first_signal_ms: float | None
    requests_ok: int
    events_ok: int
    events_after_signal: int
    probe_ok: bool
    reboots_seen: int
    subscribes: int
    offers_accepted: int


def _trial_seed(base_seed: int, stream_id: int, trial: int) -> int:
    """스트림·시행마다 독립적인 64비트 시드."""
    masked = (1 << 64) - 1
    mixed = (
        base_seed * 0x9E3779B1
        + stream_id * 0x85EBCA77
        + trial * 0xC2B2AE3D
        + 0x27D4EB2F
    )
    return mixed & masked


# ── 이벤트 시계 위의 가상 SOME/IP 노드 한 쌍 ────────────────────────────────
class _Sim:
    """가상 서버 1대 + 클라이언트 1대 — 이벤트 시계로 한 시행을 돌린다."""

    def __init__(self, plan: FaultPlan, seed: int, *, inject: bool) -> None:
        self.plan = plan
        self.inject = inject
        self.rng = SplitMix64(seed)
        self.t = 0.0
        self._heap: list[tuple[float, int, Callable[[], None]]] = []
        self._seq = 0

        self.client = SdClient()
        self.client_sd_session = 0

        self.server_sd_session = 0
        self.server_subscribed = False
        self.server_event_session = 0
        self.server_event_seq = 0
        self.server_event_index = 0
        self._event_generation = 0

        self.injected_at: float | None = None
        self.signals: list[P.Signal] = []
        self._signal_seen = 0
        self._first_signal: P.Signal | None = None
        self._recovery_scheduled = False
        self._sub_scheduled = False
        self._tick_at: float | None = None
        self._last_sub_state = SubState.NONE
        self._normal_requests_ok = 0
        self._probe_scheduled = False
        self._probe_ok = False
        self._events_after_signal = 0
        self._requests_ok = 0

        self._drop_start = 0
        self._drop_count = 0
        self._session_fault_mode = ""
        self._response_fault_done = False
        self._spoof_done = False
        self._ack_dropped = False
        self._ack_nacked = False
        self._sd_corrupt_done = False

        if inject and plan.event_drop:
            self._drop_start = self.rng.randint(2, 4)
            self._drop_count = self.rng.randint(3, 7)
        if inject and plan.response_fault == "session_jump_or_dup":
            self._session_fault_mode = (
                "jump" if self.rng.randint(0, 1) == 0 else "dup"
            )

    # ── 이벤트 시계 ──────────────────────────────────────────────────────────
    def at(self, when: float, fn: Callable[[], None]) -> None:
        self._seq += 1
        heapq.heappush(self._heap, (when, self._seq, fn))

    def after(self, delay: float, fn: Callable[[], None]) -> None:
        self.at(self.t + delay, fn)

    def _delay(self) -> float:
        return P.TX_DELAY_MIN_MS + self.rng.uniform() * (
            P.TX_DELAY_MAX_MS - P.TX_DELAY_MIN_MS
        )

    def _run_until(self, end_ms: float) -> None:
        while self._heap and self._heap[0][0] <= end_ms:
            when, _seq, fn = heapq.heappop(self._heap)
            self.t = when
            fn()
        self.t = end_ms

    def _note_injection(self) -> None:
        if self.inject and self.injected_at is None:
            self.injected_at = self.t

    # ── 클라이언트 상태 변화 공통 처리 ──────────────────────────────────────
    def _collect_signals(self) -> None:
        while self._signal_seen < len(self.client.signals):
            sig = self.client.signals[self._signal_seen]
            self._signal_seen += 1
            self.signals.append(sig)
            if self._first_signal is None:
                self._first_signal = sig
            if not self._recovery_scheduled:
                self._recovery_scheduled = True
                self.at(self.t + P.RECOVERY_DELAY_MS, self._recover)

    def _schedule_tick(self) -> None:
        deadline = self.client.next_deadline_ms()
        if deadline is None:
            return
        when = deadline + 0.001
        if self._tick_at is not None and self._tick_at <= when + 0.0005:
            return
        self._tick_at = when
        self.at(when, self._on_tick)

    def _on_tick(self) -> None:
        self._tick_at = None
        self.client.tick(self.t)
        self._after_client_change()

    def _after_client_change(self) -> None:
        self._collect_signals()
        c = self.client
        if (
            c.service_available
            and c.sub_state in (SubState.NONE, SubState.LOST)
            and not self._sub_scheduled
        ):
            self._sub_scheduled = True
            self.at(self.t + P.SUBSCRIBE_DELAY_MS, self._client_send_subscribe)
        if (
            c.sub_state is SubState.SUBSCRIBED
            and self._last_sub_state is not SubState.SUBSCRIBED
        ):
            self._on_subscribed()
        self._last_sub_state = c.sub_state
        self._schedule_tick()

    def _on_subscribed(self) -> None:
        if self.signals:
            if not self._probe_scheduled and not self._probe_ok:
                self._probe_scheduled = True
                self.at(
                    self.t + P.REQUEST_DELAY_MS,
                    lambda: self._client_send_request(True),
                )
            return
        if self._normal_requests_ok == 0:
            self.at(
                self.t + P.REQUEST_DELAY_MS,
                lambda: self._client_send_request(False),
            )

    # ── 클라이언트 송신 ──────────────────────────────────────────────────────
    def _client_send_find(self) -> None:
        self.client_sd_session += 1
        data = self.client.build_find(self.client_sd_session)
        self.after(self._delay(), partial(self._server_on_sd, data))

    def _client_send_subscribe(self) -> None:
        self._sub_scheduled = False
        c = self.client
        if not c.service_available or c.sub_state not in (
            SubState.NONE,
            SubState.LOST,
        ):
            return
        self.client_sd_session += 1
        c.begin_subscribe(self.t)
        data = c.build_subscribe(self.client_sd_session)
        self._schedule_tick()
        self.after(self._delay(), partial(self._server_on_sd, data))

    def _client_send_request(self, probe: bool) -> None:
        c = self.client
        if c.pending_session is not None or c.sub_state is not SubState.SUBSCRIBED:
            return
        if probe:
            self._probe_scheduled = False
        session = c.session_counter + 1
        payload = struct.pack(">II", session, 0xA5000000 | session)
        msg = c.begin_request(self.t, payload)
        self._schedule_tick()
        self.after(
            self._delay(),
            partial(self._server_on_request, msg, probe),
        )

    def _recover(self) -> None:
        """첫 결함 신호 뒤 재발견·재구독·프로브 요청으로 복구를 시도한다."""
        self._recovery_scheduled = False
        c = self.client
        if not c.service_available:
            self._client_send_find()
            return
        if c.sub_state is SubState.PENDING:
            return
        if c.sub_state is not SubState.SUBSCRIBED:
            if c.sub_state is SubState.REJECTED:
                c.sub_state = SubState.NONE
            if not self._sub_scheduled:
                self._sub_scheduled = True
                self.at(self.t, self._client_send_subscribe)
            return
        if (
            c.pending_session is None
            and not self._probe_scheduled
            and not self._probe_ok
        ):
            self._probe_scheduled = True
            self.at(
                self.t + P.REQUEST_DELAY_MS,
                lambda: self._client_send_request(True),
            )

    # ── 클라이언트 수신 ──────────────────────────────────────────────────────
    def _client_on_sd(self, data: bytes) -> None:
        self.client.on_datagram(self.t, data)
        self._after_client_change()

    def _client_on_response(self, data: bytes, probe: bool) -> None:
        before = self.client.response_ok_count
        self.client.on_datagram(self.t, data)
        self._after_client_change()
        if self.client.response_ok_count > before:
            self._requests_ok += 1
            if probe:
                self._probe_ok = True
            elif not self.signals:
                self._normal_requests_ok += 1
                if self._normal_requests_ok < 2:
                    self.at(
                        self.t + 5.0,
                        lambda: self._client_send_request(False),
                    )

    def _client_on_notification(self, data: bytes) -> None:
        before = self.client.events_ok
        self.client.on_datagram(self.t, data)
        self._after_client_change()
        if self.client.events_ok > before and self.signals:
            self._events_after_signal += 1

    # ── 서버 ─────────────────────────────────────────────────────────────────
    def _periodic_offer(self) -> None:
        self.at(self.t + P.OFFER_CYCLE_MS, self._periodic_offer)
        if self.inject and self.plan.stop_offer_renewals and self.t > 1.0:
            self._note_injection()
            return
        self._server_send_offer(unicast=False)

    def _server_send_offer(self, *, unicast: bool, reboot: bool = False) -> None:
        self.server_sd_session += 1
        entry = offer_entry(
            SERVICE_ID,
            INSTANCE_ID,
            MAJOR_VERSION,
            P.OFFER_TTL_S,
            minor_version=MINOR_VERSION,
            num_options=1,
        )
        option = SdOption(
            option_type=P.IPV4_ENDPOINT_OPTION,
            ip=SERVER_IP,
            protocol=L4_UDP,
            port=SERVER_PORT,
        )
        data = build_sd_datagram(
            [entry],
            [option],
            session_id=self.server_sd_session,
            reboot=reboot,
            unicast=unicast,
        )
        if (
            self.inject
            and self.plan.corrupt_sd_option_length
            and unicast
            and not self._sd_corrupt_done
        ):
            self._sd_corrupt_done = True
            self._note_injection()
            data = corrupt_sd_option_length(data)
        self.after(self._delay(), partial(self._client_on_sd, data))

    def _server_send_ack(self, *, ttl: int) -> None:
        self.server_sd_session += 1
        entry = subscribe_ack_entry(
            EVENTGROUP_ID,
            service_id=SERVICE_ID,
            instance_id=INSTANCE_ID,
            major_version=MAJOR_VERSION,
            ttl=ttl,
            counter=1,
            initial_data=True,
            num_options=0,
        )
        data = build_sd_datagram(
            [entry], [], session_id=self.server_sd_session, unicast=True
        )
        self.after(self._delay(), partial(self._client_on_sd, data))

    def _server_on_sd(self, data: bytes) -> None:
        msg, reason = P.decode_someip(data)
        if msg is None or reason != "ok":
            return
        sd, sd_reason = P.decode_sd_payload(msg.payload)
        if sd is None or sd_reason != "ok":
            return
        for entry in sd.entries:
            if entry.entry_type == SdEntryType.FIND_SERVICE:
                if (
                    entry.service_id == SERVICE_ID
                    and entry.instance_id == INSTANCE_ID
                    and entry.major_version == MAJOR_VERSION
                ):
                    self._server_send_offer(unicast=True)
            elif entry.entry_type == SdEntryType.SUBSCRIBE_EVENTGROUP:
                if (
                    entry.service_id == SERVICE_ID
                    and entry.instance_id == INSTANCE_ID
                    and entry.eventgroup_id == EVENTGROUP_ID
                ):
                    self._server_handle_subscribe()

    def _server_handle_subscribe(self) -> None:
        if (
            self.inject
            and self.plan.nack_subscribe
            and not self._ack_nacked
        ):
            self._ack_nacked = True
            self._note_injection()
            self.server_subscribed = False
            self._server_send_ack(ttl=0)
            return
        if (
            self.inject
            and self.plan.drop_subscribe_ack
            and not self._ack_dropped
        ):
            self._ack_dropped = True
            self._note_injection()
            self.server_subscribed = False
            return
        self.server_subscribed = True
        self.server_event_session = 0
        self.server_event_seq = 0
        self.server_event_index = 0
        self._server_send_ack(ttl=P.SUBSCRIBE_TTL_S)
        self._start_events()

    def _start_events(self) -> None:
        self._event_generation += 1
        gen = self._event_generation
        self.at(
            self.t + P.EVENT_FIRST_DELAY_MS,
            partial(self._server_event_tick, gen),
        )

    def _server_event_tick(self, gen: int) -> None:
        if gen != self._event_generation or not self.server_subscribed:
            return
        self.at(
            self.t + P.EVENT_PERIOD_MS,
            partial(self._server_event_tick, gen),
        )
        self.server_event_session += 1
        self.server_event_seq += 1
        self.server_event_index += 1
        idx = self.server_event_index
        value = (self.server_event_seq * 2654435761) & 0xFFFFFFFF
        payload = struct.pack(">II", self.server_event_seq, value)
        msg = SomeIpMessage(
            service_id=SERVICE_ID,
            method_id=EVENT_ID,
            client_id=0,
            session_id=self.server_event_session,
            payload=payload,
            interface_version=INTERFACE_VERSION,
            message_type=P.MessageType.NOTIFICATION,
            return_code=P.ReturnCode.E_OK,
        )
        if (
            self.inject
            and self.plan.event_drop
            and self._drop_start <= idx < self._drop_start + self._drop_count
        ):
            self._note_injection()
            return
        data = msg.encode()
        self.after(self._delay(), partial(self._client_on_notification, data))

    def _server_reboot(self) -> None:
        self.server_subscribed = False
        self._event_generation += 1
        self.server_sd_session = 0
        self.server_event_session = 0
        self.server_event_seq = 0
        self.server_event_index = 0
        self.at(self.t + P.REBOOT_OFFER_DELAY_MS, self._send_reboot_offer)

    def _send_reboot_offer(self) -> None:
        if self.inject and self.plan.drop_reboot_offer:
            self._note_injection()
            return
        self._server_send_offer(unicast=True, reboot=True)

    def _fault_mode_for_session(self, session: int) -> str:
        fault = self.plan.response_fault
        if fault != "session_jump_or_dup":
            return fault if session == 1 else ""
        if self._session_fault_mode == "jump" and session == 1:
            return "session_jump"
        if self._session_fault_mode == "dup" and session == 2:
            return "session_dup"
        return ""

    def _apply_response_fault(
        self, mode: str, data: bytes, session: int
    ) -> bytes:
        if mode == "session_jump":
            return patch_u16(data, P.OFF_SESSION_ID, session + 3)
        if mode == "session_dup":
            return patch_u16(data, P.OFF_SESSION_ID, 1)
        if mode == "protocol_version":
            return patch_u8(data, P.OFF_PROTOCOL_VERSION, 0x02)
        if mode == "interface_version":
            return patch_u8(data, P.OFF_INTERFACE_VERSION, 0x02)
        if mode == "invalid_return_code":
            return patch_u8(data, P.OFF_RETURN_CODE, 0x7F)
        if mode == "wrong_type":
            return patch_u8(data, P.OFF_MESSAGE_TYPE, int(P.MessageType.REQUEST))
        if mode == "length":
            return corrupt_length_field(data, 4)
        if mode == "client_id":
            return patch_u16(data, P.OFF_CLIENT_ID, 0x0099)
        raise ValueError(f"알 수 없는 응답 결함: {mode}")

    def _server_on_request(self, msg: SomeIpMessage, probe: bool) -> None:
        if self.inject and not self._response_fault_done:
            if self.plan.drop_first_response and msg.session_id == 1:
                self._response_fault_done = True
                self._note_injection()
                return
            if self.plan.response_fault:
                mode = self._fault_mode_for_session(msg.session_id)
                if mode:
                    self._response_fault_done = True
                    self._note_injection()
                    resp = SomeIpMessage(
                        service_id=msg.service_id,
                        method_id=msg.method_id,
                        client_id=msg.client_id,
                        session_id=msg.session_id,
                        payload=b"RESP" + msg.payload,
                        interface_version=INTERFACE_VERSION,
                        message_type=P.MessageType.RESPONSE,
                        return_code=P.ReturnCode.E_OK,
                    )
                    data = self._apply_response_fault(
                        mode, resp.encode(), msg.session_id
                    )
                    self.after(
                        self._delay(),
                        partial(self._client_on_response, data, probe),
                    )
                    return
        if (
            self.inject
            and self.plan.spoof_response_endpoint
            and not self._spoof_done
            and msg.session_id == 1
        ):
            self._spoof_done = True
            self._note_injection()
            spoof = SomeIpMessage(
                service_id=msg.service_id,
                method_id=msg.method_id,
                client_id=msg.client_id,
                session_id=msg.session_id,
                payload=b"SPOOF" + msg.payload,
                interface_version=INTERFACE_VERSION,
                message_type=P.MessageType.RESPONSE,
                return_code=P.ReturnCode.E_OK,
            )
            data = spoof.encode()
            self.after(
                self._delay(),
                partial(self._client_on_response, data, probe),
            )
            return
        resp = SomeIpMessage(
            service_id=msg.service_id,
            method_id=msg.method_id,
            client_id=msg.client_id,
            session_id=msg.session_id,
            payload=b"RESP" + msg.payload,
            interface_version=INTERFACE_VERSION,
            message_type=P.MessageType.RESPONSE,
            return_code=P.ReturnCode.E_OK,
        )
        data = resp.encode()
        self.after(
            self._delay(),
            partial(self._client_on_response, data, probe),
        )

    # ── 시행 ─────────────────────────────────────────────────────────────────
    def run(self) -> TrialOutcome:
        p = self.plan
        if p.periodic_offer_from_ms is not None:
            self.at(p.periodic_offer_from_ms, self._periodic_offer)
        if p.find_at_ms is not None:
            self.at(p.find_at_ms, self._client_send_find)
        if p.reboot_at_ms is not None:
            self.at(p.reboot_at_ms, self._server_reboot)
        self._run_until(p.duration_ms)

        c = self.client
        final_state = (
            f"{'up' if c.service_available else 'down'}/{c.sub_state.value}"
        )
        first = self._first_signal
        latency = None
        if first is not None and self.injected_at is not None:
            latency = round(first.time_ms - self.injected_at, 3)
        recovered = bool(
            self._probe_ok
            and c.service_available
            and c.sub_state is SubState.SUBSCRIBED
            and self._events_after_signal >= 1
        )
        return TrialOutcome(
            detected=first is not None,
            reason=first.reason if first is not None else "",
            latency_ms=latency,
            recovered=recovered,
            final_state=final_state,
            signals=[s.reason for s in self.signals],
            first_signal_ms=first.time_ms if first is not None else None,
            requests_ok=self._requests_ok,
            events_ok=c.events_ok,
            events_after_signal=self._events_after_signal,
            probe_ok=self._probe_ok,
            reboots_seen=c.reboot_seen_count,
            subscribes=c.subscribe_count,
            offers_accepted=c.offers_accepted,
        )


def run_trial(key: str, seed: int, *, inject: bool = True) -> TrialOutcome:
    """한 시행 — 시나리오 계획으로 가상 노드 한 쌍을 돌린다."""
    spec = SCENARIO_BY_KEY[key]
    return _Sim(spec.plan, seed, inject=inject).run()


def _normal_plan(suite: str) -> FaultPlan:
    if suite == "normal_find_subscribe_flow":
        return FaultPlan(
            key=suite,
            duration_ms=900.0,
            periodic_offer_from_ms=1000.0,
            find_at_ms=5.0,
        )
    if suite == "normal_periodic_offer_renewal":
        return FaultPlan(
            key=suite,
            duration_ms=1150.0,
            periodic_offer_from_ms=0.0,
            find_at_ms=None,
        )
    return FaultPlan(
        key=suite,
        duration_ms=1300.0,
        periodic_offer_from_ms=1000.0,
        find_at_ms=5.0,
        reboot_at_ms=P.REBOOT_AT_MS,
    )


def _int_stats(values: Sequence[int]) -> dict[str, float]:
    floats = [float(v) for v in values]
    return {
        "median": round(P.median(floats), 3),
        "min": min(values),
        "max": max(values),
    }


def _normal_block(normal_trials: int, base_seed: int) -> dict[str, Any]:
    suites: dict[str, Any] = {}
    total_trials = 0
    total_false = 0
    all_events: list[int] = []
    for idx, suite in enumerate(NORMAL_SUITES):
        plan = _normal_plan(suite)
        false_count = 0
        finals: Counter[str] = Counter()
        ev: list[int] = []
        rq: list[int] = []
        reb: list[int] = []
        sub: list[int] = []
        off: list[int] = []
        for trial in range(normal_trials):
            seed = _trial_seed(base_seed, 20 + idx, trial)
            out = _Sim(plan, seed, inject=False).run()
            clean = (
                not out.signals
                and out.final_state == "up/SUBSCRIBED"
                and out.requests_ok >= 2
                and out.events_ok >= 5
            )
            if suite == "normal_periodic_offer_renewal":
                clean = clean and out.offers_accepted >= 2
            if suite == "normal_server_reboot_with_flag":
                clean = (
                    clean
                    and out.reboots_seen >= 1
                    and out.subscribes >= 2
                )
            if not clean:
                false_count += 1
            finals[out.final_state] += 1
            ev.append(out.events_ok)
            rq.append(out.requests_ok)
            reb.append(out.reboots_seen)
            sub.append(out.subscribes)
            off.append(out.offers_accepted)
        all_events.extend(ev)
        total_trials += normal_trials
        total_false += false_count
        suites[suite] = {
            "trials": normal_trials,
            "false_alarms": false_count,
            "final_states": dict(sorted(finals.items())),
            "events_ok": _int_stats(ev),
            "requests_ok": _int_stats(rq),
            "reboots_seen": _int_stats(reb),
            "subscribes": _int_stats(sub),
            "offers_accepted": _int_stats(off),
        }
    return {
        "trials": total_trials,
        "false_alarms": total_false,
        "false_positive_rate_pct": round(
            100.0 * total_false / max(1, total_trials), 4
        ),
        "wilson95_upper_pct": round(
            P.wilson_upper_pct(total_false, total_trials), 4
        ),
        "suite_order": list(NORMAL_SUITES),
        "suites": suites,
        "events_ok": _int_stats(all_events),
    }


def _latency_stats(values: Sequence[float]) -> dict[str, float] | None:
    if not values:
        return None
    ordered = sorted(values)
    return {
        "median": round(P.median(ordered), 3),
        "min": round(ordered[0], 3),
        "max": round(ordered[-1], 3),
        "p05": round(P.percentile(ordered, 0.05), 3),
        "p95": round(P.percentile(ordered, 0.95), 3),
    }


def _control_clean(out: TrialOutcome) -> bool:
    return (
        not out.signals
        and out.final_state == "up/SUBSCRIBED"
        and out.requests_ok >= 2
        and out.events_ok >= 5
    )


def _scenario_block(
    spec: ScenarioSpec, index: int, fault_trials: int, base_seed: int
) -> dict[str, Any]:
    fault_stream = 100 + index * 2
    control_stream = 100 + index * 2 + 1
    detected = 0
    recovered = 0
    control_false = 0
    control_final: Counter[str] = Counter()
    latencies: list[float] = []
    latency_by_reason: dict[str, list[float]] = {}
    reason_counts: Counter[str] = Counter()
    final_counts: Counter[str] = Counter()
    signal_counts: Counter[str] = Counter()
    requests_ok: list[int] = []
    events_ok: list[int] = []
    events_after_signal: list[int] = []

    for trial in range(fault_trials):
        seed = _trial_seed(base_seed, fault_stream, trial)
        out = run_trial(spec.key, seed, inject=True)
        if spec.detection == "detected":
            if out.detected and out.reason in spec.expected_reasons:
                detected += 1
        elif out.detected:
            detected += 1
        if out.reason:
            reason_counts[out.reason] += 1
        if out.latency_ms is not None:
            latencies.append(out.latency_ms)
            latency_by_reason.setdefault(out.reason, []).append(out.latency_ms)
        if out.recovered:
            recovered += 1
        final_counts[out.final_state] += 1
        for sig in out.signals:
            signal_counts[sig] += 1
        requests_ok.append(out.requests_ok)
        events_ok.append(out.events_ok)
        events_after_signal.append(out.events_after_signal)

        seed_c = _trial_seed(base_seed, control_stream, trial)
        out_c = run_trial(spec.key, seed_c, inject=False)
        control_final[out_c.final_state] += 1
        if not _control_clean(out_c):
            control_false += 1

    return {
        "key": spec.key,
        "title": spec.title,
        "fault_kind": spec.fault_kind,
        "fault_description": spec.fault_description,
        "expected_reasons": list(spec.expected_reasons),
        "expected_final_state": spec.expected_final_state,
        "recovered_expected": spec.recovered_expected,
        "detection": spec.detection,
        "limitation": spec.limitation,
        "detail": spec.detail,
        "trials": fault_trials,
        "detected": detected,
        "detection_rate_pct": round(
            100.0 * detected / max(1, fault_trials), 4
        ),
        "recovered": recovered,
        "recovery_rate_pct": round(
            100.0 * recovered / max(1, fault_trials), 4
        ),
        "latency_ms": _latency_stats(latencies),
        "latency_by_reason": {
            reason: _latency_stats(values)
            for reason, values in sorted(latency_by_reason.items())
        },
        "reason_counts": dict(sorted(reason_counts.items())),
        "final_state_counts": dict(sorted(final_counts.items())),
        "signal_counts": dict(sorted(signal_counts.items())),
        "requests_ok": _int_stats(requests_ok),
        "events_ok": _int_stats(events_ok),
        "events_after_signal": _int_stats(events_after_signal),
        "control_trials": fault_trials,
        "control_false_alarms": control_false,
        "control_final_states": dict(sorted(control_final.items())),
    }


# ── 벡터·설정·카탈로그 ───────────────────────────────────────────────────────
def _bad_sd_reason(raw: bytes) -> str:
    msg, reason = P.decode_someip(raw)
    if msg is None:
        return reason
    return P.decode_sd_payload(msg.payload)[1]


def _vectors() -> dict[str, Any]:
    request = SomeIpMessage(
        service_id=SERVICE_ID,
        method_id=METHOD_GET,
        client_id=CLIENT_ID,
        session_id=1,
        payload=b"\xde\xad\xbe\xef",
        interface_version=INTERFACE_VERSION,
        message_type=P.MessageType.REQUEST,
        return_code=P.ReturnCode.E_OK,
    )
    response = SomeIpMessage(
        service_id=SERVICE_ID,
        method_id=METHOD_GET,
        client_id=CLIENT_ID,
        session_id=1,
        payload=b"\xde\xad\xbe\xef",
        interface_version=INTERFACE_VERSION,
        message_type=P.MessageType.RESPONSE,
        return_code=P.ReturnCode.E_OK,
    )
    offer = offer_entry(
        SERVICE_ID, INSTANCE_ID, MAJOR_VERSION, 3,
        minor_version=MINOR_VERSION, num_options=1,
    )
    subscribe = subscribe_entry(
        EVENTGROUP_ID,
        service_id=SERVICE_ID,
        instance_id=INSTANCE_ID,
        major_version=MAJOR_VERSION,
        ttl=5,
        counter=3,
        initial_data=False,
        num_options=0,
    )
    ack = subscribe_ack_entry(
        EVENTGROUP_ID,
        service_id=SERVICE_ID,
        instance_id=INSTANCE_ID,
        major_version=MAJOR_VERSION,
        ttl=3,
        counter=1,
        initial_data=True,
        num_options=0,
    )
    endpoint = SdOption(
        option_type=P.IPV4_ENDPOINT_OPTION,
        ip="192.168.1.100",
        protocol=L4_UDP,
        port=30490,
    )
    server_option = SdOption(
        option_type=P.IPV4_ENDPOINT_OPTION,
        ip=SERVER_IP,
        protocol=L4_UDP,
        port=SERVER_PORT,
    )
    offer_datagram = build_sd_datagram(
        [offer], [server_option], session_id=1, reboot=False, unicast=False
    )
    reboot_datagram = build_sd_datagram(
        [offer], [server_option], session_id=1, reboot=True, unicast=True
    )
    bad_length = corrupt_length_field(request.encode(), 4)
    bad_sd = corrupt_sd_option_length(offer_datagram)
    bad_entry_type = patch_u8(offer.encode(), 0, 0x09)
    decoded_offer, _ = P.decode_someip(offer_datagram)
    sd_offer_payload: P.SdPayload | None = None
    if decoded_offer is not None:
        sd_offer_payload, _ = P.decode_sd_payload(decoded_offer.payload)
    return {
        "request_hex": request.encode().hex().upper(),
        "response_hex": response.encode().hex().upper(),
        "offer_entry_hex": offer.encode().hex().upper(),
        "subscribe_entry_hex": subscribe.encode().hex().upper(),
        "ack_entry_hex": ack.encode().hex().upper(),
        "endpoint_option_hex": endpoint.encode().hex().upper(),
        "offer_datagram_hex": offer_datagram.hex().upper(),
        "reboot_datagram_hex": reboot_datagram.hex().upper(),
        "offer_datagram_len": len(offer_datagram),
        "offer_datagram_length_field": struct.unpack(
            ">I", offer_datagram[4:8]
        )[0],
        "header_len": P.HEADER_LEN,
        "sd_entry_len": P.SD_ENTRY_LEN,
        "option_len": len(endpoint.encode()),
        "entry_ttl_field_hex": offer.encode()[9:12].hex().upper(),
        "reboot_flag_hex": reboot_datagram[16:17].hex().upper(),
        "roundtrip_message": (
            P.decode_someip(request.encode())[0] == request
        ),
        "roundtrip_response": (
            P.decode_someip(response.encode())[0] == response
        ),
        "roundtrip_entry_offer": (
            P.decode_sd_entry(offer.encode())[0] == offer
        ),
        "roundtrip_entry_subscribe": (
            P.decode_sd_entry(subscribe.encode())[0] == subscribe
        ),
        "roundtrip_entry_ack": P.decode_sd_entry(ack.encode())[0] == ack,
        "roundtrip_option": (
            P.decode_sd_payload(
                P.SdPayload(entries=(), options=(endpoint,)).encode()
            )[0]
            == P.SdPayload(entries=(), options=(endpoint,))
        ),
        "decoded_offer_entries": len(sd_offer_payload.entries)
        if sd_offer_payload is not None else -1,
        "decoded_offer_options": len(sd_offer_payload.options)
        if sd_offer_payload is not None else -1,
        "decoded_offer_ip": sd_offer_payload.options[0].ip
        if sd_offer_payload is not None and sd_offer_payload.options
        else "",
        "decoded_offer_port": sd_offer_payload.options[0].port
        if sd_offer_payload is not None and sd_offer_payload.options
        else -1,
        "length_mismatch_reason": P.decode_someip(bad_length)[1],
        "truncated_reason": P.decode_someip(request.encode()[:15])[1],
        "bad_sd_reason": _bad_sd_reason(bad_sd),
        "bad_entry_reason": P.decode_sd_entry(bad_entry_type)[1],
        "unknown_return_code": 0x7F in P.VALID_RETURN_CODES,
        "valid_return_code_count": len(P.VALID_RETURN_CODES),
        "ttl_max_hex": P.SdEntry(
            entry_type=SdEntryType.OFFER_SERVICE,
            service_id=SERVICE_ID,
            instance_id=INSTANCE_ID,
            major_version=1,
            ttl=0xFFFFFF,
        ).encode()[9:12].hex().upper(),
        "counter_mask_hex": P.SdEntry(
            entry_type=SdEntryType.SUBSCRIBE_EVENTGROUP,
            service_id=SERVICE_ID,
            instance_id=INSTANCE_ID,
            major_version=1,
            ttl=3,
            eventgroup_id=EVENTGROUP_ID,
            counter=0x1F,
            initial_data=True,
        ).encode()[13:14].hex().upper(),
        "find_datagram_len": len(
            build_sd_datagram(
                [P.find_entry()], [], session_id=1
            )
        ),
        "subscribe_datagram_len": len(
            build_sd_datagram(
                [subscribe_entry(EVENTGROUP_ID, num_options=1)],
                [SdOption(ip=CLIENT_IP, port=CLIENT_PORT)],
                session_id=1,
            )
        ),
    }


def _signal_catalog() -> list[dict[str, str]]:
    meanings = {
        "truncated": "데이터그램이 SOME/IP 헤더 16바이트보다 짧음",
        "length_field_mismatch": "SOME/IP Length 필드 != 실제 길이 - 8",
        "protocol_version_mismatch": "Protocol Version != 0x01",
        "interface_version_mismatch": "Interface Version 이 서비스 기대와 다름",
        "wrong_message_type": "응답·SD 자리에 다른 메시지 타입",
        "invalid_return_code": "미정의 반환 코드 또는 RESPONSE 에 E_OK 아님",
        "client_id_spoof": "응답·통지 Client ID 가 요청자·구독자와 다름",
        "session_id_mismatch": "응답 Session ID 가 진행 중 요청과 다름(점프)",
        "session_id_duplicate": "이미 끝난 세션의 응답·통지 중복",
        "method_response_timeout": "메서드 응답 50 ms 타임아웃",
        "subscribe_ack_timeout": "SubscribeEventgroupAck 100 ms 타임아웃",
        "subscribe_nack_rejected": "SubscribeEventgroupAck TTL=0 (NACK)",
        "offer_ttl_expired": "OfferService TTL 만료(갱신 누락)",
        "event_sequence_gap": "이벤트 통지 세션·payload seq 점프(유실)",
        "event_timeout": "이벤트 통지 450 ms 타임아웃",
        "reboot_flag_reset_missed": "재부팅 플래그 없이 세션·SD 세션 재시작",
        "sd_length_mismatch": "SD 페이로드·옵션 배열 길이 불일치",
        "sd_unknown_entry_type": "알 수 없는 SD 엔트리 타입",
    }
    return [
        {"reason": reason, "meaning": meanings[reason]}
        for reason in P.FAULT_REASONS
    ]


def _config(
    normal_trials: int, fault_trials: int, base_seed: int
) -> dict[str, Any]:
    return {
        "base_seed": base_seed,
        "normal_trials": normal_trials,
        "fault_trials": fault_trials,
        "normal_suites": list(NORMAL_SUITES),
        "service_id": SERVICE_ID,
        "instance_id": INSTANCE_ID,
        "major_version": MAJOR_VERSION,
        "minor_version": MINOR_VERSION,
        "eventgroup_id": EVENTGROUP_ID,
        "method_id": METHOD_GET,
        "event_id": EVENT_ID,
        "client_id": CLIENT_ID,
        "server_endpoint": f"{SERVER_IP}:{SERVER_PORT}",
        "client_endpoint": f"{CLIENT_IP}:{CLIENT_PORT}",
        "sd_port": P.SD_PORT,
        "header_len": P.HEADER_LEN,
        "sd_entry_len": P.SD_ENTRY_LEN,
        "offer_ttl_s": P.OFFER_TTL_S,
        "subscribe_ttl_s": P.SUBSCRIBE_TTL_S,
        "clock_ms": {
            "offer_ttl": P.OFFER_TTL_MS,
            "offer_cycle": P.OFFER_CYCLE_MS,
            "offer_expiry_grace": P.OFFER_EXPIRY_GRACE_MS,
            "subscribe_ack_timeout": P.SUBSCRIBE_ACK_TIMEOUT_MS,
            "method_timeout": P.METHOD_TIMEOUT_MS,
            "event_first_delay": P.EVENT_FIRST_DELAY_MS,
            "event_period": P.EVENT_PERIOD_MS,
            "event_timeout": P.EVENT_TIMEOUT_MS,
            "subscribe_delay": P.SUBSCRIBE_DELAY_MS,
            "request_delay": P.REQUEST_DELAY_MS,
            "recovery_delay": P.RECOVERY_DELAY_MS,
            "tx_delay_min": P.TX_DELAY_MIN_MS,
            "tx_delay_max": P.TX_DELAY_MAX_MS,
            "reboot_at": P.REBOOT_AT_MS,
            "reboot_offer_delay": P.REBOOT_OFFER_DELAY_MS,
        },
    }


def run_experiment(
    *,
    base_seed: int = BASE_SEED,
    normal_trials: int = DEFAULT_NORMAL_TRIALS,
    fault_trials: int = DEFAULT_FAULT_TRIALS,
) -> dict[str, Any]:
    """정상 3갈래와 결함 14종 + 한계 1종을 돌려 run.json payload 를 만든다."""
    started = time.perf_counter()
    normal = _normal_block(normal_trials, base_seed)
    scenarios: dict[str, Any] = {}
    for index, spec in enumerate(SCENARIOS):
        scenarios[spec.key] = _scenario_block(
            spec, index, fault_trials, base_seed
        )
    elapsed = time.perf_counter() - started

    target_specs = [s for s in SCENARIOS if s.detection == "detected"]
    limitation_specs = [s for s in SCENARIOS if s.detection == "limitation"]
    target_trials = len(target_specs) * fault_trials
    detected = sum(int(scenarios[s.key]["detected"]) for s in target_specs)
    recovered = sum(int(scenarios[s.key]["recovered"]) for s in target_specs)
    limitation_detected = sum(
        int(scenarios[s.key]["detected"]) for s in limitation_specs
    )
    total_control = sum(
        int(s["control_false_alarms"]) for s in scenarios.values()
    )
    total_fault_trials = len(SCENARIOS) * fault_trials
    fault_kinds = sorted({spec.fault_kind for spec in SCENARIOS})
    return {
        "schema_version": SCHEMA_VERSION,
        "experiment": "vehicle_sw/someip_sd",
        "title": "차량 SW QA #5: 가상 SOME/IP & SOME/IP-SD 결함 주입 검증",
        "generated_at": dt.datetime.now(dt.UTC).isoformat(timespec="seconds"),
        "environment": {
            "python": platform.python_version(),
            "platform": platform.platform(),
            "machine": platform.machine(),
            "cpu_count": os.cpu_count(),
            "stdlib_only": True,
        },
        "config": _config(normal_trials, fault_trials, base_seed),
        "vectors": _vectors(),
        "signal_catalog": _signal_catalog(),
        "normal": normal,
        "fault_kinds": fault_kinds,
        "fault_kind_count": len(fault_kinds),
        "scenario_order": [spec.key for spec in SCENARIOS],
        "scenarios": scenarios,
        "totals": {
            "fault_scenarios": len(SCENARIOS),
            "fault_trials": total_fault_trials,
            "detected_scenarios": len(target_specs),
            "target_trials": target_trials,
            "detected": detected,
            "detection_rate_pct": round(
                100.0 * detected / max(1, target_trials), 4
            ),
            "recovered": recovered,
            "recovery_rate_pct": round(
                100.0 * recovered / max(1, target_trials), 4
            ),
            "limitation_scenarios": len(limitation_specs),
            "limitation_keys": [s.key for s in limitation_specs],
            "limitation_trials": len(limitation_specs) * fault_trials,
            "limitation_detected": limitation_detected,
            "control_trials": total_fault_trials,
            "control_false_alarms": total_control,
            "normal_trials": int(normal["trials"]),
            "normal_false_alarms": int(normal["false_alarms"]),
        },
        "runtime_sec": round(elapsed, 2),
    }


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="가상 SOME/IP & SOME/IP-SD 결함 주입 실험"
    )
    parser.add_argument("--json", type=Path, help="run.json 출력 경로")
    parser.add_argument(
        "--normal-trials", type=int, default=DEFAULT_NORMAL_TRIALS
    )
    parser.add_argument(
        "--fault-trials", type=int, default=DEFAULT_FAULT_TRIALS
    )
    parser.add_argument("--base-seed", type=int, default=BASE_SEED)
    args = parser.parse_args(argv)
    payload = run_experiment(
        base_seed=args.base_seed,
        normal_trials=args.normal_trials,
        fault_trials=args.fault_trials,
    )
    if args.json is not None:
        args.json.parent.mkdir(parents=True, exist_ok=True)
        args.json.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
    normal = payload["normal"]
    print(
        f"normal: 오탐 {normal['false_alarms']}/{normal['trials']} "
        f"({normal['false_positive_rate_pct']} %, Wilson 상한 "
        f"{normal['wilson95_upper_pct']} %)"
    )
    for key in payload["scenario_order"]:
        scn = payload["scenarios"][key]
        lat = scn["latency_ms"]
        lat_text = (
            f"중앙 {lat['median']} ms ({lat['min']}~{lat['max']})"
            if lat is not None
            else "검출 없음(한계)"
        )
        print(
            f"{key:32s} 탐지 {scn['detected']:>3}/{scn['trials']} "
            f"복구 {scn['recovered']:>3}/{scn['trials']} 지연 {lat_text} "
            f"대조 오탐 {scn['control_false_alarms']}"
        )
    totals = payload["totals"]
    print(
        f"totals: 결함 {totals['fault_scenarios']}종 × {args.fault_trials}회 = "
        f"탐지 {totals['detected']}/{totals['target_trials']} · 복구 "
        f"{totals['recovered']}/{totals['target_trials']} · 한계 "
        f"{totals['limitation_scenarios']}종 탐지 "
        f"{totals['limitation_detected']}/{totals['limitation_trials']} · "
        f"대조 오탐 {totals['control_false_alarms']}/{totals['control_trials']}"
    )
    print(f"runtime {payload['runtime_sec']} s")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
