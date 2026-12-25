# 가상 차량 이더넷 SOME/IP & SOME/IP-SD 메시지 프레이밍·구독·타임아웃 검증과 결함 주입 (차량 SW QA #5)

차량 SW QA 시리즈의 다섯 번째 편. 실제 차량·ECU·이더넷/TSN 스택·vsomeip·AUTOSAR
스택 실측 없이 **표준 라이브러리만으로** SOME/IP 16바이트 헤더(Request · Response ·
Notification · Error)와 SOME/IP-SD(Service Discovery) 페이로드(플래그 · 16바이트
엔트리 · 옵션), 가상 서버(OfferService · SubscribeAck · 메서드 응답 · 이벤트 통지)
와 클라이언트(FindService · SubscribeEventgroup · Request · 통지 수신·타임아웃 판정)
를 만들고, 고정 시드로 정상 시퀀스 3갈래 × 200회와 결함 14종 × 200회 + 같은 시드
정상 대조 200회/종, 의도된 한계 1종 × 200회를 돌려 탐지·복구율을 쟀다. 개인 학습
목적의 합성 시뮬레이션이며 가상 시계 상수(ms)와 전달 지연 1~2 ms 는 합성 값이다.

## 구성

| 경로 | 역할 |
|---|---|
| `someip.py` | SOME/IP 헤더 `SomeIpMessage`·`decode_someip`, SD `SdEntry`(16바이트)·`SdOption`(IPv4 엔드포인트 12바이트)·`SdPayload`·`build_sd_datagram`, `SdClient`(발견·구독·요청/응답·통지·재부팅 플래그·타임아웃 판정) · 바이트 패치 도우미 · SplitMix64 · Wilson/분위수 |
| `someip_sim.py` | 이벤트 시계 위 가상 서버 1대 + 클라이언트 1대 `_Sim`, 정상 3갈래 × 200회 · 결함 14종 + 한계 1종 × 200회 + 대조 200회/종 · `run_experiment()` |
| `gate_someip05.py` | 수치 계약 176개 검사 게이트 — `reports/vehicle-sw-someip05/run.json` · `gate.json` · `gate-run.txt` |

## SOME/IP 헤더(16바이트)

| 필드 | 크기 | 값(모의) |
|---|---|---|
| Message ID | 4바이트 | Service ID(2) + Method ID(2) — 예: `1234 0001` |
| Length | 4바이트 빅엔디언 | Request ID 부터 끝까지 = `8 + payload 길이` |
| Request ID | 4바이트 | Client ID(2) + Session ID(2) — 예: `0010 0001` |
| Protocol Version | 1바이트 | `0x01` |
| Interface Version | 1바이트 | `0x01` |
| Message Type | 1바이트 | REQUEST `0x00` · REQUEST_NO_RETURN `0x01` · NOTIFICATION `0x02` · RESPONSE `0x80` · ERROR `0x81` |
| Return Code | 1바이트 | E_OK `0x00` ~ E_WRONG_MESSAGE_TYPE `0x0A` (11종) |
| Payload | 가변 | 합성 |

- 벡터: REQUEST `123400010000000C0010000101010000DEADBEEF` · RESPONSE
  `123400010000000C0010000101018000DEADBEEF` (뒤 1바이트만 `80`).
- `decode_someip` 는 16바이트 미만이면 `truncated`, `Length < 8` 이거나
  `Length ≠ len(data) - 8` 이면 `length_field_mismatch` 로 거부한다.
- 반환 코드 11종 밖의 값(예: `0x7F`)은 RESPONSE·NOTIFICATION·ERROR 어디서든
  `invalid_return_code` 다. RESPONSE 의 E_NOT_OK(`0x01`), ERROR 의 E_OK(`0x00`)도
  같은 사유로 거부한다 — ERROR + E_NOT_OK 는 정상 오류 응답으로 수락한다.

## SOME/IP-SD 페이로드

- 플래그 1바이트: 재부팅 `0x80` · 유니캐스트 `0x40` · 명시적 초기 데이터 `0x20`
  (나머지 3바이트 예약 0) + 엔트리 배열 길이(4) + 엔트리 + 옵션 배열 길이(4) + 옵션.
- 엔트리는 **항상 16바이트**. 서비스 엔트리(Find `0x00` · Offer `0x01`)는 12~15바이트
  가 Minor Version(4), 이벤트그룹 엔트리(Subscribe `0x06` · SubscribeAck `0x07`)는
  12바이트 예약 · 13바이트 I-flag(0x80)+Counter(하위 4비트) · 14~15바이트 Eventgroup ID.
- TTL 은 9~11바이트 **24비트 빅엔디언 초 단위**. `0` 은 Stop(Offer 중단·NACK)이다.
- IPv4 엔드포인트 옵션(타입 `0x04`)은 **12바이트**: Length `0x0009`(Length·Type 필드를
  뺀 나머지 9바이트) + Type + Reserved + IPv4 4바이트 + Reserved + L4 프로토콜
  (`0x11` UDP, `0x06` TCP) + Port 2바이트.
- 엔트리 벡터: Offer `01000001123400010100000300000000` · Subscribe
  `06000000123400010100000500031001` · Ack `07000000123400010100000300811001`.
- 옵션 벡터: `00090400C0A801640011771A` (192.168.1.100 · UDP · 30490).
- OfferService SD 데이터그램: **56바이트**(헤더 16 + SD 페이로드 40, SOME/IP Length
  48). Find 44바이트(옵션 없음), Subscribe 56바이트.
- 전체 Offer 데이터그램 벡터:
  `FFFF81000000003000000001010102000000000000000010010000011234000101000003000000000000000C00090400C0A8000A00117725`.
- 옵션 Length 를 `0x0009→0x000A` 로 1 늘리면 남은 옵션 배열 바이트(12)를 13으로
  읽어 `sd_length_mismatch`, 모르는 엔트리 타입 `0x09` 는 `sd_unknown_entry_type` 다.

## 구독·요청·통지와 타이머

- 합성 서비스: Service `0x1234` · Instance `0x0001` · Major `1` · Eventgroup
  `0x1001` · Method `0x0001` · Event `0x8001` · 클라이언트 `0x0010` ·
  서버 `192.168.0.10:30501` · 클라이언트 `192.168.0.20:30502` · SD `30490/UDP`.
- 정상 흐름: 클라이언트 FindService → 서버 OfferService(유니캐스트) →
  SubscribeEventgroup(클라이언트 엔드포인트 옵션) → SubscribeEventgroupAck(TTL 3초) →
  Request 2회/Response → 100 ms 주기 Notification(세션 1,2,3… · payload seq 1,2,3…).
  주기 OfferService 1,000 ms·TTL 3초로 갱신한다.
- 클라이언트 판정 순서(응답): 프레이밍(길이) → 메시지 타입 → Client ID → Session ID →
  Protocol Version → Interface Version → 반환 코드 → 수락. 거부하면 대기 요청을
  폐기(`abandoned_sessions`)하고 25 ms 뒤 새 세션으로 재요청한다.
- 통지: 세션·payload seq 가 앞으로 건너뛰면 `event_sequence_gap`, 450 ms 넘게 통지가
  없으면 `event_timeout`(다음 통지에서 재동기), seq 가 되돌아가면
  `session_id_duplicate`, 세션이 되돌아가면 재부팅 플래그 없이 재시작한 것이라
  `reboot_flag_reset_missed` 다. 새 구독(재구독)은 통지 기준선을 초기화한다.
- 재부팅: 서버가 재부팅하면 SD 세션과 구독을 초기화하고 재부팅 플래그(`0x80`)를 단
  Offer 를 한 번 보낸다. 클라이언트는 플래그 상승 모서리를 보면 조용히 피어 상태를
  초기화하고(정상), 플래그를 못 본 채 SD 세션이 직전 값 이하로 돌아오면 누락을
  판정한다.
- 가상 시계 상수(ms): Offer TTL 3,000 · 주기 1,000 · 유예 50 · Ack 타임아웃 100 ·
  메서드 타임아웃 50 · 통지 첫 20·주기 100 · 이벤트 타임아웃 450 · 구독 지연 2 ·
  요청 지연 3 · 복구 지연 25 · 전달 지연 1~2 · 재부팅 700 · 재부팅 Offer 10.

## 실측 (2026-12-25 · Linux x86_64 · 4 vCPU · CPython 3.12.16 · 고정 시드 20261229 · 합성 시뮬레이션)

### 정상 시퀀스 3갈래 × 200회

| 갈래 | 시행 | 오탐 | 관측 |
|---|---|---|---|
| normal_find_subscribe_flow (Find→Offer→Subscribe→Ack→요청 2회→통지) | 200 | 0/200 | 응답 2 · 통지 9 · 구독 1 · Offer 1 |
| normal_periodic_offer_renewal (0·1,000 ms 주기 Offer 갱신) | 200 | 0/200 | Offer 2 · 통지 12 · 구독 1 |
| normal_server_reboot_with_flag (700 ms 재부팅 플래그 정상 수신) | 200 | 0/200 | 재부팅 1 · 구독 2 · Offer 3 · 통지 13 |
| 합계 | 600 | **0/600 (0.0 %, Wilson 95 % 상한 0.6362 %)** | 통지 9~13개(중앙 12) |

### 결함 시나리오 14종 × 200회 + 의도된 한계 1종 × 200회 · 같은 시드 정상 대조 200회/종

| 시나리오 | 결함 주입 | 탐지 | 복구 | 지연 중앙 ms (min~max) | 검출 사유 | 대조 오탐 |
|---|---|---|---|---|---|---|
| offer_ttl_expired | 주기 Offer 갱신 3회 누락 → TTL 3초 만료 | 200/200 | 200/200 | 2058.006 (2057.07~2058.965) | `offer_ttl_expired` 200 | 0/200 |
| subscribe_ack_timeout | 첫 SubscribeAck 유실 | 200/200 | 200/200 | 98.477 (98.007~98.995) | `subscribe_ack_timeout` 200 | 0/200 |
| subscribe_nack_rejected | 첫 Ack TTL=0 (NACK) | 200/200 | 200/200 | 1.54 (1.011~1.994) | `subscribe_nack_rejected` 200 | 0/200 |
| method_response_timeout | 첫 요청 응답 유실 | 200/200 | 200/200 | 48.513 (48.004~48.999) | `method_response_timeout` 200 | 0/200 |
| session_id_jump_or_dup | 응답 세션 +3 점프(98) 또는 1번 세션 중복(102) | 200/200 | 200/200 | 1.496 (1.006~1.996) | `session_id_mismatch` 98 · `session_id_duplicate` 102 | 0/200 |
| protocol_version_mismatch | 응답 Protocol Version 0x02 | 200/200 | 200/200 | 1.583 (1.005~1.999) | `protocol_version_mismatch` 200 | 0/200 |
| interface_version_mismatch | 응답 Interface Version 0x02 | 200/200 | 200/200 | 1.45 (1.0~1.998) | `interface_version_mismatch` 200 | 0/200 |
| invalid_return_code | 응답 반환 코드 0x7F(미정의) | 200/200 | 200/200 | 1.484 (1.002~1.997) | `invalid_return_code` 200 | 0/200 |
| length_field_mismatch | 응답 Length 필드 +4 | 200/200 | 200/200 | 1.449 (1.008~1.999) | `length_field_mismatch` 200 | 0/200 |
| event_burst_drop | 통지 3개(45회)·4~7개(155회) 연속 유실 | 200/200 | 200/200 | 351.291 (301.006~352.0) | `event_sequence_gap` 45 · `event_timeout` 155 | 0/200 |
| client_id_spoof | 응답 Client ID 0x0010→0x0099 | 200/200 | 200/200 | 1.442 (1.001~1.995) | `client_id_spoof` 200 | 0/200 |
| reboot_flag_reset_missed | 재부팅 Offer 유실 → SD 세션 2→2 | 200/200 | 200/200 | 291.507 (291.011~291.994) | `reboot_flag_reset_missed` 200 | 0/200 |
| malformed_sd_option_overrun | SD 옵션 Length 0x0009→0x000A | 200/200 | 200/200 | 1.524 (1.002~1.998) | `sd_length_mismatch` 200 | 0/200 |
| wrong_message_type | 응답 Message Type 0x80→0x00 | 200/200 | 200/200 | 1.551 (1.009~1.997) | `wrong_message_type` 200 | 0/200 |
| source_endpoint_spoof_unseen (한계) | 다른 출발지에서 보낸 위조 응답(헤더·세션 유효) | **0/200** | 0/200 | 검출 없음 | — | 0/200 |

- 탐지 14종 × 200회 = **2,800/2,800 (100.0 %)** · 복구 **2,800/2,800 (100.0 %)** ·
  같은 시드 대조 오탐 **0/3,000**.
- 의도된 한계 1종: `source_endpoint_spoof_unseen` — 같은 세션·Client ID·버전의 위조
  응답을 정상 응답으로 받아들인다(0/200). SOME/IP 헤더에는 출발지 IP·포트가 없고 이
  모델은 수신 엔드포인트를 전달하지 않는다 — 출발지 검증·SecOC/TLS 는 범위 밖이다.
- `event_burst_drop` 사유별: 3개 유실은 다음 통지에서 세션·seq 점프로
  `event_sequence_gap` (중앙 301.547 ms, 301.006~301.982), 4개 이상은 450 ms
  타임아웃으로 `event_timeout` (중앙 351.48 ms, 351.004~352.0) → 프로브 요청 성공과
  통지 재개(신호 이후 통지 5~11개)로 복구.
- `session_id_jump_or_dup` 사유별: 중복 102회(중앙 1.449 ms) · 점프 98회(중앙
  1.54 ms) — 둘 다 25 ms 뒤 새 세션(점프는 세션 2, 중복은 세션 3)으로 재요청해 복구.
- 검증 순서 성격: 요청·구독 관련 결함은 응답이 도착하는 즉시(약 1~2 ms) 걸리지만,
  `offer_ttl_expired` 는 마지막 Offer 이후 TTL 3초+유예 50 ms(약 2,058 ms),
  `reboot_flag_reset_missed` 는 재부팅 뒤 다음 주기 Offer 에서(약 292 ms),
  `event_timeout` 은 마지막 통지 뒤 450 ms(약 351 ms)에서 걸린다.
- 게이트: **176/176 PASS** (codec 22 · protocol 30 · normal 6 · scenario 107 ·
  contract 10 · replay 1). 단위 테스트: `tests/unit/test_someip_sd.py` **147개**.
- 실행 시간: 시뮬레이션 약 1.6초.

## 핵심 교훈

① **프레이밍 문이 먼저다** — Length 필드가 실제 길이와 어긋나면 헤더조차 해석하지
않는다(약 1.4 ms). 그 뒤에 메시지 타입 → Client ID → Session ID → Protocol/Interface
Version → 반환 코드 순으로 판정해, 응답 결함 8종 모두 1~2 ms 안에 사유를 다르게
남긴다.

② **타이머는 종류마다 문이 다르다** — 같은 "응답 없음" 도 SubscribeAck 100 ms,
메서드 응답 50 ms, Offer TTL 3,000 ms+유예 50 ms, 이벤트 450 ms 로 네 개의 문이다.
실측 지연 중앙이 98.5 / 48.5 / 2,058 / 351 ms 로 갈리는 이유다.

③ **SOME/IP-SD 재부팅 플래그는 세션 되돌아감으로만 드러난다** — 플래그를 못 보면
클라이언트는 다음 SD 메시지의 세션(2 ≤ 직전 2)에서 누락을 안다. 플래그를 정상으로
받은 대조·정상 갈래에서는 신호 없이 조용히 재구독한다.

④ **이벤트 유실은 "점프" 와 "타임아웃" 둘로 나뉜다** — 3개 유실은 다음 통지가 와야
보인다(약 301.5 ms). 4개 이상은 다음 통지 전에 450 ms 타임아웃이 먼저 울린다(약
351.5 ms). 타임아웃 뒤 첫 통지는 새 기준으로 재동기해 추가 신호를 내지 않는다.

⑤ **출발지 위조는 이 모델이 못 본다** — 헤더·세션·반환 코드가 모두 유효하면 다른
엔드포인트에서 온 응답도 정상 응답이다(0/200). 게이트는 탐지 14종 100 % 와 함께 이
한계를 따로 고정한다.

## 한계

- 실제 차량·ECU·게이트웨이·이더넷/TSN 스택·vsomeip·AUTOSAR SOME/IP-SD 스택 실측이
  아니다. 표준 라이브러리 합성 시뮬레이션이며 AUTOSAR 적합성 인증도 아니다.
- SD 는 FindService · OfferService · SubscribeEventgroup · SubscribeEventgroupAck 와
  IPv4 엔드포인트 옵션만 모델링했다 — TCP·IPv6·멀티캐스트 옵션, 엔트리 정렬,
  엔드포인트 옵션 2개(1차·2차 런), StopSubscribeEventgroup, TTL 갱신 구독,
  Initial Data Requested 동작은 다루지 않았다.
- TP(전송 계층 분할) SOME/IP, UDP/TCP 소켓·체크섬·MTU·단편화·패킷 재정렬은 모델링하지
  않았다. 전달 지연은 1~2 ms 균등 합성 값이다.
- 재부팅 플래그는 재부팅 뒤 첫 SD 메시지 한 번에만 세운다. 세션 되돌아감 판정은 SD
  세션에만 의존하며, UDP 중복·재전송으로 같은 세션이 두 번 오면 누락으로 본다.
- 클라이언트는 단일 진행 요청만 둔다. 프레이밍 오류 데이터그램은 진행 중 요청의
  응답으로 간주해 대기를 푼다.
- 출발지 IP·포트 검증, SecOC/TLS·DTLS 같은 보안 계층은 범위 밖이다 — 그래서 출발지
  위조 시나리오가 의도된 한계(탐지 0/200)다.
- 로컬 실행 시간은 약 1.6초(시뮬레이션)이며, CI 초록불은 커밋 뒤 확인한다.

## 실행

```bash
python3 experiments/vehicle_sw/someip_sd/someip_sim.py \
    --json reports/vehicle-sw-someip05/run.json            # ~1.6 s
python3 experiments/vehicle_sw/someip_sd/gate_someip05.py \
    --from-json reports/vehicle-sw-someip05/run.json \
    --gate-json reports/vehicle-sw-someip05/gate.json \
    --txt reports/vehicle-sw-someip05/gate-run.txt         # 176/176 PASS
python3 -m pytest tests/unit/test_someip_sd.py -q          # 147 passed
```
