# 가상 SOME/IP 페이로드 E2E 보호·다중 컨슈머 팬아웃 결함 주입 (차량 SW QA #13)

차량 SW QA 시리즈의 열세 번째 편. 실제 차량·ECU·이더넷 스택·AUTOSAR E2E Library 없이
**표준 라이브러리만으로** SOME/IP 이벤트 통지 페이로드 위에 E2E 보호(DataID · 16비트 카운터 ·
CRC-32)를 얹고, 한 프로바이더의 이벤트를 컨슈머 3대(A·B·C)로 복사하는 팬아웃 라우터에 결함을
주입했다.

프레임은 SOME/IP 헤더 16바이트 + E2E 헤더 8바이트(DataID 2 · 카운터 2 · CRC-32 4) + 차량
동역학 데이터 12바이트(속도 0.01 km/h/LSB · 요레이트 0.01 deg/s · 가속도 0.001 g · 브레이크 % ·
기어 · 플래그 · 샘플 틱 · 예약) = 36바이트다. 컨슈머는 길이 → DataID → CRC-32 → 카운터 델타
(1·2 허용, 0 반복, 3 이상 시퀀스 오류) → 범위(플라우지빌리티) 순으로 검사하고, 오류 1회는 WARN,
2연속은 SAFE, 정상 3연속에 SAFE 를 푼다. 시퀀스 오류가 3연속이면 현재 프레임 카운터로 재동기한다.
감독관은 같은 세션(프레임)을 세 컨슈머가 어떻게 판정했는지 모아 **분열 판정**(수용·거부가 갈림),
**값 불일치**(수용 값이 서로 다름), **포트 유실**(100 ms 창 50 % 미만), **큐 오버플로**를 잡는다.
고정 시드(SplitMix64 · 20261236)로 정상 흐름 3갈래 × 200회, 결함 시나리오 12종 × 200회 + 의도된
한계 1종 × 200회 + 같은 시드 정상 대조 200회/종을 측정했다. 개인 학습 목적의 합성 시뮬레이션이며
임계·시간 상수는 모두 합성 값이다.

## 구성

| 경로 | 역할 |
|---|---|
| `e2e_fanout.py` | CRC-32/ISO-HDLC · 동역학 12바이트 코덱(범위 검사) · E2E 페이로드 20바이트 코덱 · SOME/IP 이벤트 통지 36바이트 코덱 · `E2eReceiver`(길이→DataID→CRC→카운터→범위, WARN/SAFE, 재동기, 60 ms 타임아웃) · `FanoutRouter`(포트별 큐 8칸·지연·백프레셔) · `FanoutSupervisor`(분열·값 불일치·포트 유실·큐 오버플로) · 합성 결함 코드 11종 |
| `fanout_sim.py` | 시나리오 13종 스펙 · 1 ms 틱 시뮬레이션(`_simulate`) · 정상 3갈래(`_simulate_normal`) · 대조(`run_control`) · 요약(`summarize_scenario`) · 벡터(`build_vectors`) · `run_experiment()` |
| `gate_fanout13.py` | 수치 계약 676개 검사 게이트 — `reports/vehicle-sw-fanout13/run.json` · `gate.json` · `gate-run.txt` |

## 시나리오 13종 (합성 값)

| 시나리오 | 결함 주입 | 기대 감독 이유 |
|---|---|---|
| `port_a_payload_bitflip_crc` | 300~600 ms 포트 A 사본 speed_raw 비트 1개 반전 | A CRC-32 불일치 → SAFE. B·C 정상 |
| `all_ports_payload_bitflip_crc` | 300~600 ms 세 포트 모두 비트 반전 | A·B·C CRC-32 불일치 |
| `port_b_router_loss_sequence` | 300~600 ms 포트 B 3프레임 중 2프레임 드롭 | B 델타 3·6·9 시퀀스 오류 + 감독관 포트 유실 |
| `ports_a_c_reorder_sequence` | 300~600 ms 포트 A·C 프레임 쌍 순서 반전(31,30) | 델타 2 허용 뒤 역행(델타 65535) → A·C 시퀀스 오류 |
| `port_a_duplicate_repeated_counter` | 300~600 ms 포트 A 모든 프레임 중복 배달 | 두 번째 사본 델타 0 → A 카운터 반복 |
| `port_c_cross_event_data_id_mismatch` | 300~600 ms 포트 C 에 다른 이벤트(DataID 0x1A14) 페이로드 | C DataID 불일치 → SAFE |
| `consumer_b_stale_counter_restore` | t=400 컨슈머 B 카운터를 8칸 뒤진 NVM 값으로 복원 | 델타 9·10·11 → B 시퀀스 오류, 3연속 뒤 재동기 |
| `provider_restart_counter_reset` | t=400 프로바이더 E2E 재초기화(카운터 0) | A·B·C 역행 시퀀스 오류 → 재동기 |
| `provider_truncated_payload_length` | 300~600 ms E2E 페이로드 20 → 16바이트 잘림 | A·B·C 길이 불일치 |
| `port_c_slow_consumer_queue_overflow` | 300~430 ms 컨슈머 C 처리 정지(포트 큐 8칸 포화) | 감독관 큐 오버플로(+ 포트 유실·C 타임아웃) + 재개 뒤 C 시퀀스 오류 |
| `port_c_e2e_disabled_bitflip_divergence` | 컨슈머 C E2E 검사 꺼짐 + 300~600 ms 포트 C 비트 반전 | 감독관 값 불일치(C 가 10.24 km/h 낮은 값을 그대로 적용) |
| `all_ports_e2e_valid_range_violation` | 300~600 ms 프로바이더가 400 km/h 를 정상 E2E 로 전송 | E2E 통과·범위 이탈 → A·B·C 플라우지빌리티 거부 |
| `provider_scale_bias_valid_e2e` (한계) | 300~600 ms 프로바이더 +2.5 % 배율 오차(CRC 정상 계산) | 탐지 없음 — 0/200, 최대 값 이탈 2.5091 % |

- 같은 시드 정상 대조(결함 끔) 200회/종 — 탐지 이유 0건·적용 값 이탈 0·NOMINAL.
- 격리 불변식: 기대 영향 컨슈머 밖에서는 결함 사유 0·값 불일치 적용 0.

## 실측 (2026-12-26 · Linux x86_64 · 4 vCPU · CPython 3.12.16 · 고정 시드 20261236 · 합성 시뮬레이션 · 실행 약 36.2초)

### 정상 흐름 3갈래 × 200회

| 갈래 | 시행 | 오탐 | 발행 프레임 | 수용 | 거부 | 허용 갭(델타 2) | 카운터 랩 | 최대 지연 | 최대 큐 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| normal_nominal_fanout | 200 | 0/200 | 24,000 | 71,914 | 0 | 0 | 1 | 2 ms | 1 |
| normal_jitter_single_drop_and_wrap | 200 | 0/200 | 24,000 | 71,226 | 0 | 600 | 200 | 6 ms | 1 |
| normal_late_join_and_leave | 200 | 0/200 | 24,000 | 57,897 | 0 | 0 | 0 | 2 ms | 1 |
| 합계 | 600 | **0/600 (0.0 %, Wilson 95 % 상한 0.6362 %)** | 72,000 | 201,037 | 0 | 600 | 201 | 6 ms | 1 |

- 컨슈머별 수용(중앙값, 최소~최대): 갈래 1 A·B·C 120(119~120) · 갈래 2 A·B·C 119(118~119) ·
  갈래 3 A·B 120(119~120) · C 50(49~50, 300 ms 구독 → 800 ms 해지 사이 50프레임).
- 갈래 2 는 카운터를 65530~65533 에서 출발시켜 랩(65535→0)을 200회 모두 겪고, 포트마다 서로 다른
  프레임 1장(17·44·73)을 버린다 — 델타 2 로 허용되어 오탐 0. 지연 지터는 1~6 ms(예산 60 ms).
- 갈래 3 은 다른 이벤트(메시지 ID 0x12348002)를 20 ms 마다 12,000회 발행하지만 구독자가 없다 —
  전부 무시되어 오탐 0, C 의 비구독 구간도 유실·타임아웃 감시에서 제외된다.

### 결함 시나리오 12종 × 200회 + 의도된 한계 1종 × 200회

| 시나리오 | 탐지 | 격리·복구 | 영향 컨슈머 | 첫 탐지 ms (min~med~max) | 완료 ms (med) | 복구 ms (med) | 대조 오탐 |
|---|---:|---|---:|---|---:|---:|---:|
| port_a_payload_bitflip_crc | 200/200 | 200·200 | 1 | 1~6~10 | 6 | 36 | 0/200 |
| all_ports_payload_bitflip_crc | 200/200 | 200·200 | 3 | 1~5~10 | 5 | 35 | 0/200 |
| port_b_router_loss_sequence | 200/200 | 200·200 | 1 | 31~36~40 | 87 | 36 | 0/200 |
| ports_a_c_reorder_sequence | 200/200 | 200·200 | 2 | 12~16~21 | 16 | 5 | 0/200 |
| port_a_duplicate_repeated_counter | 200/200 | 200·200 | 1 | 2~6~11 | 6 | 5 | 0/200 |
| port_c_cross_event_data_id_mismatch | 200/200 | 200·200 | 1 | 1~6~10 | 6 | 36 | 0/200 |
| consumer_b_stale_counter_restore | 200/200 | 200·200 | 1 | 100~105~109 | 105 | 55 | 0/200 |
| provider_restart_counter_reset | 200/200 | 200·200 | 3 | 101~106~110 | 106 | 56 | 0/200 |
| provider_truncated_payload_length | 200/200 | 200·200 | 3 | 1~6~10 | 6 | 36 | 0/200 |
| port_c_slow_consumer_queue_overflow | 200/200 | 200·200 | 1 | 50~55~59 | 138 | 57 | 0/200 |
| port_c_e2e_disabled_bitflip_divergence | 200/200 | 200·200 | 1 | 31~36~40 | 36 | — | 0/200 |
| all_ports_e2e_valid_range_violation | 200/200 | 200·200 | 3 | 1~6~10 | 6 | 26 | 0/200 |
| provider_scale_bias_valid_e2e (한계) | **0/200** | 200·200 | 0 | — | — | — | 0/200 |

- 탐지 12종 × 200회 = **2,400/2,400(100.0 %, Wilson 95 % 하한 99.8402 %)** · 격리 2,400 · 복구
  2,400 · 같은 시드 대조 오탐 **0/2,600** · 한계 1종 **0/200**(Wilson 95 % 상한 1.8845 %).
- 부가 감독 이유(게이트 계약에 고정): CRC·DataID·길이 오류가 창 끝난 뒤 카운터 점프(30칸)를 만들면
  3연속 시퀀스 오류 뒤 재동기로 복구한다 → `port_a_payload_bitflip_crc`·`all_ports...`·
  `port_c_cross_event...`·`provider_truncated...` 에 `*.e2e_sequence_error` 가 더해진다.
  소비자 한쪽만 거부하는 시나리오 1·3·4·5·6·7·10 은 감독관 `fanout_split_verdict` 도 남긴다.
  `port_c_slow_consumer_queue_overflow` 는 `C:e2e_timeout`(60 ms)·`fanout_port_loss`(100 ms 창)·
  `fanout_split_verdict` 가 함께 기록된다.
- `port_c_slow_consumer_queue_overflow`: 큐 최대 깊이 8, 오버플로 200회 합계 1,038장(시행당 5~6장),
  대기 8프레임은 1 ms 씩 배출(늦은 판정 8건/시행), C 수용 중앙 112프레임.
- `port_c_e2e_disabled_bitflip_divergence`: C 가 적용한 오염 값 6,000건(시행당 30건), 발산 세션
  30/시행, 최대 값 이탈 18.6182 %, C 는 끝까지 NOMINAL(자체 결함 기록 0) — 감독관 값 불일치만 잡는다.
- `provider_scale_bias_valid_e2e`: 최대 값 이탈 **2.5091 %**, 사유 0건, 세 컨슈머 모두 같은 값을
  수용해 값 불일치도 없다(0/200, 한계로 고정).
- 합계: 재동기 4,200 · 허용 갭 6,000 · 큐 오버플로 1,038 · 값 불일치 적용 6,000(모두 시나리오 11).

## 고정 벡터

- CRC-32/ISO-HDLC(`123456789`) = `CBF43926` · 빈 입력 = `00000000` · `a` = `E8B7BE43`.
- 동역학 데이터(속도 60.00 km/h · 요레이트 −12.00 deg/s · 가속도 0.250 g · 브레이크 12 % · 기어 3 ·
  틱 1000) `1770FB5000FA0C030003E800` (12바이트).
- E2E 페이로드(DataID `1A13` · 카운터 5) `1A130005CECEF1DB1770FB5000FA0C030003E800` (20바이트,
  헤더 `1A130005CECEF1DB` · CRC `CECEF1DB` = 3,469,668,827). 속도 비트(0x0400)를 반전하면 CRC 불일치,
  속도 raw 6000 → 4976(49.76 km/h).
- SOME/IP 통지(세션 7 · 클라이언트 `0021`)
  `123480010000001C00210007010102001A130005CECEF1DB1770FB5000FA0C030003E800` (36바이트, 길이 필드
  28). 4바이트를 잘라 길이 필드만 맞추면 32바이트·페이로드 16바이트 → 길이 불일치.
- 수신기 경계 16단계(합성 스크립트): 5 수용 → 6 수용 → 8(델타 2) 수용 → 8 반복 WARN →
  9 수용 → 20·21 시퀀스 오류(SAFE) → 22 재동기 → 23·24(SAFE 유지) → 25 NOMINAL →
  DataID 0x1A14 WARN → CRC 반전 SAFE → 잘린 페이로드 길이 오류 → 26 400 km/h 범위 오류 →
  27 수용(SAFE, 유효 1연속). 카운터 65535 → 0 랩 두 프레임 수용. E2E 검사 꺼짐 수신기는 반전
  프레임(4976) 수용. 타임아웃은 59 ms NOMINAL · 60 ms SAFE.
- Wilson 95 %: 0/600 `[0.0, 0.6362]` · 0/200 `[0.0, 1.8845]` · 200/200 `[98.1155, 100.0]` ·
  180/200 `[85.0594, 93.433]`.
- 대표 시행(시드 20261296824211) 추적 66이벤트: 301 ms A `e2e_crc_error`(WARN) → 311 ms SAFE →
  331 ms 감독관 `fanout_split_verdict` → 601 ms 재동기 → 631 ms NOMINAL. 두 번 실행한 다이제스트 일치
  `33a6ad150fd19aca8c74d4d9c2802fa3e032cfcb59111dd9ebff3afbc126f9d9`.

## 핵심 교훈

① **E2E 는 포트 하나에서 끝난다** — 포트 A 사본의 비트 반전은 A 만 SAFE 로 만들고 B·C 는 정상
수용한다(영향 1, 첫 탐지 6 ms). 반대로 프로바이더 쪽 결함(전 포트 비트 반전·잘림·카운터 초기화·범위
이탈)은 세 컨슈머가 같은 시각에 함께 거부한다(영향 3). 팬아웃에서 "몇 대가 같이 우는가"가 결함
위치를 가른다.

② **재동기 규칙이 없으면 복구가 불가능하다** — CRC·DataID·길이 오류가 끝나고 정상 프레임이 돌아와도
카운터는 30칸 점프해 있다. 시퀀스 오류 3연속 뒤 현재 프레임으로 재동기하지 않으면 모든 복구가
영원히 시퀀스 오류로 남는다. 반대로 재동기 규칙이 있으니 창이 끝나고 31~40 ms 안에 NOMINAL 로
돌아온다. 대가로 정상 재초기화(카운터 0)도 같은 오류로 보인다(첫 탐지 105~110 ms).

③ **감독관은 컨슈머가 못 보는 것을 본다** — 컨슈머 C 의 E2E 검사가 꺼져 있으면 C 는 오염 값
(49.76 km/h, 최대 이탈 18.6 %)을 그대로 적용하고도 스스로는 아무 기록이 없다. 세 컨슈머의 수용
값을 세션 단위로 비교하는 값 불일치 감독관만이 31~40 ms 안에 잡는다(30세션/시행). 같은 프레임에
한쪽만 수용·거부하는 **분열 판정**은 포트 국소 결함(CRC·순서·유실)의 지문이다.

④ **유실은 시퀀스보다 먼저 문이 있어야 한다** — 포트 B 의 3프레임 중 2프레임 드롭은 B 시퀀스 오류로
31~40 ms 만에 보이지만, 감독관의 100 ms 창 유실 감시는 82~91 ms 에서야 완성된다(변경 완료 87 ms).
느린 컨슈머의 큐 8칸 오버플로는 C 의 60 ms 타임아웃(50~59 ms) → 큐 오버플로(첫 탐지) → 재개 뒤
시퀀스 오류(138 ms 완료) 순으로 드러난다.

⑤ **순서가 뒤바뀌면 델타 2 가 먼저 허용된다** — 쌍을 맞바꾸면 짝수 칸이 먼저 와 델타 2(정상 단일
유실 허용)로 수용되고, 뒤따른 칸이 역행(델타 65535)으로 거부된다. 시행당 허용 갭 30회·시퀀스 오류
15회가 번갈아 나와 WARN 과 NOMINAL 을 오가고, 창이 끝나면 5 ms 안에 안정된다.

⑥ **E2E 는 전송 무결성만 본다** — 400 km/h 를 정상 E2E 로 보내면 CRC·DataID·카운터는 모두 통과하고
범위 검사만이 거부한다. 프로바이더가 +2.5 % 배율 오차를 정상 CRC 로 계산해 보내면 세 컨슈머가
같은 오염 값을 수용한다(0/200, 한계로 고정). 송신처의 의미 오류·악의적 변조(CRC 재계산)는 E2E 로
잡지 못하며 별도 교차검사나 SecOC(CMAC)가 필요하다.

한계: 실제 차량·ECU·이더넷 스택·AUTOSAR E2E Library 가 아니라 표준 라이브러리 합성 시뮬레이션이고,
임계·시간 상수·결함 코드는 합성 값이다. SOME/IP 는 이벤트 통지 1종·UDP 유니캐스트 없음·SD/TCP/TP
분할 없음, 팬아웃은 컨슈머 3대 고정·라우터 1대이고 E2E 는 DataID·16비트 카운터·CRC-32 만 있다
(AUTOSAR E2E Profile 적합성 인증 아님, 길이 필드·DataID 오프셋·CRCOffset 는 단순화). 랜덤 퍼징·다중
결함 동시 주입·구독 그룹(SD) 변화는 이번 편에 넣지 않았고, `provider_scale_bias_valid_e2e`(+2.5 %
배율 오차)는 의도된 한계(0/200)다. 다음 편 후보: SOME/IP-SD 구독 그룹과 다중 프로바이더, 라우팅 표
오염(다른 이벤트를 다른 포트로), UDS 세션·보안 접근 제어, SecOC(CMAC)와 E2E 의 역할 분담.

```bash
python3 experiments/vehicle_sw/someip_e2e_fanout/fanout_sim.py \
    --json reports/vehicle-sw-fanout13/run.json   # ~36.2 s
python3 experiments/vehicle_sw/someip_e2e_fanout/gate_fanout13.py \
    --from-json reports/vehicle-sw-fanout13/run.json \
    --gate-json reports/vehicle-sw-fanout13/gate.json \
    --txt reports/vehicle-sw-fanout13/gate-run.txt   # 676/676 PASS (model 100 · normal 85 · scenario 352 · contract 122 · replay 17)
python3 -m pytest tests/unit/test_someip_e2e_fanout.py -q                # 277 passed
```
