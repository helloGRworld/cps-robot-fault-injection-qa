# 가상 CAN→게이트웨이(E2E)→SOME/IP→UDS/DTC 크로스 도메인 결함 전파·복구 (차량 SW QA #11)

차량 SW QA 시리즈의 열한 번째 편. 실제 차량·게이트웨이 ECU·CAN/Ethernet 하드웨어·AUTOSAR
스택 없이 **표준 라이브러리만으로** 가상 크로스 도메인 통합 파이프라인을 만들고 도메인 간
결함 전파·복구를 측정했다.

경로는 **CAN 센서 → 게이트웨이(E2E 보호 · 매핑 · 송신 큐 · DTC · UDS 서버) → SOME/IP → 컨슈머
(상관 시각 · 범위 · 품질 · 타임아웃 · 유실률 감독)** 다. CAN 프레임은 `0x180` 8바이트(16비트
시퀀스 · 16비트 raw 차속 0.01 km/h/LSB · E2E 4비트 카운터+alive · E2E CRC-8 SAE-J1850 ·
CAN CRC-16 CCITT-FALSE), SOME/IP 이벤트는 16바이트 헤더 + 16바이트 페이로드(서비스 `0x1234` ·
이벤트 `0x8001` · quality · correlation_id), UDS 는 `19 02` ReadDTCInformation ·
`14` ClearDiagnosticInformation 이다. 고정 시드(SplitMix64 · 20261235)로 정상 흐름 3갈래 × 200회,
결함 전파 시나리오 12종 × 200회 + 의도된 한계 1종 × 200회 + 같은 시드 정상 대조 200회/종을
측정했다. 개인 학습 목적의 합성 시뮬레이션이며 임계·시간 상수는 모두 합성 값이다.

## 구성

| 경로 | 역할 |
|---|---|
| `pipeline.py` | CRC-16/CCITT-FALSE · CRC-8/SAE-J1850 · 8바이트 CAN 프레임 코덱 · 32바이트 SOME/IP 이벤트 코덱 · DTC 13종(게이트웨이 7 · 컨슈머 6) · UDS(`19 02`·`14`·NRC `0x22`·`0x31`) · `DtcStore`(활성→50 ms 유지 확정→치유→pending 500 ms 에이징→재부팅→삭제) · `GatewayEcu` · `ConsumerEcu` |
| `cross_sim.py` | 시나리오 13종 스펙 · 1 ms 틱 시뮬레이션(`_simulate`) · 정상 3갈래(`_simulate_normal`) · 대조(`run_control`) · 요약(`summarize_scenario`) · 벡터(`build_vectors`) · `run_experiment()` |
| `gate_cross11.py` | 수치 계약 536개 검사 게이트 — `reports/vehicle-sw-cross11/run.json` · `gate.json` · `gate-run.txt` |

## 시나리오 13종 (합성 값)

| 시나리오 | 결함 주입 | 기대 감독 이유 |
|---|---|---|
| `can_drop_propagates_to_dtc` | 300~600 ms CAN 송신 중단(프레임 30장 유실) | 게이트웨이 35 ms 타임아웃 0xC10001 → SOME/IP STALE 0xC20006 + 컨슈머 SAFE |
| `can_crc_error_blocked_at_gw` | 300~600 ms CAN CRC-16 1비트 반전 | 게이트웨이 3연속 오류 0xC10002, 오염 프레임 0장 전달(격리) |
| `e2e_counter_stuck_to_someip_degrade` | 300~600 ms E2E 카운터 고착(델타 0) | 2연속 실패 0xC10003 → SOME/IP DEGRADED 0xC20004 + 컨슈머 DEGRADED |
| `gw_queue_overflow_latency_spike` | 300~420 ms 이더넷 송신 정체(120 ms) | 9번째 프레임에서 큐 8칸 초과 0xC10004 · 오버플로 4~5장 · 최대 지연 120 ms · 컨슈머 타임아웃 0xC20001 · 유실률 0xC20005 |
| `gw_mapping_scale_bug` | 300~600 ms 매핑 배율 0.01→0.1(×10) | 600 km/h → 게이트웨이 0xC10005, SAFE·0 km/h 클램프 → 컨슈머 0xC20003(범위 밖 값 적용 0회) |
| `someip_timeout_triggers_safe_state` | 300~600 ms 이더넷 이벤트 전량 유실 | 컨슈머 60 ms 무수신 0xC20001 + SAFE(게이트웨이 DTC 0건) |
| `uds_read_dtc_during_active_fault` | CAN 유실 중 t=400 `19 02 FF` | 응답 `5902FFC100012F`(DTC C10001 · 상태 0x2F) |
| `uds_clear_rejected_until_healed` | CAN 유실 중 t=450 `14 FF FF FF` → 치유 뒤 t=750 재요청 | `7F1422`(NRC 0x22) → `54` → `800` 읽기 `5902FF` |
| `compound_can_jitter_plus_someip_drop` | 300~600 ms CAN 주기 10→28 ms + SOME/IP 격프레임 유실(50 %) | 게이트웨이 0xC10006 + 컨슈머 유실률 0xC20005 |
| `clock_skew_breaks_correlation_id` | 300~600 ms 게이트웨이 시계 +150 ms | 컨슈머 상관 나이 −150 ms → 0xC20002, 수용 거부 → 60 ms 무수신 0xC20001 |
| `partial_recovery_stale_flag` | CAN 유실 뒤 600 ms 프레임 정상, 품질 래치 고착(t=900 해제) | 게이트웨이 100 ms 감시 0xC10007 |
| `reboot_clears_transient_keeps_confirmed_dtc` | 300~330 ms CRC 오류 3장(미확정) → t=400 재부팅 · 500~570 ms CRC 오류 7장(확정) → t=700 재부팅 | 410 `5902FF` · 710 `5902FFC1000208` · 750 `54` · 800 `5902FF` |
| `mapping_bias_within_tolerance_unseen` (한계) | 300~600 ms 매핑 배율 0.0101(+1 %) | 탐지 없음 — 60 km/h 가 60.6 km/h 로 들어와 어느 감독에도 안 걸림(0/200) |

- 같은 시드 정상 대조(결함 끔) 200회/종 — 탐지 이유 0건·DTC 0건·NOMINAL.
- 격리 불변식: 범위 밖·오염 값 제어 적용 0회 · CRC/E2E 실패 프레임 발행 0장.

## 실측 (2026-12-25 · Linux x86_64 · 4 vCPU · CPython 3.12.16 · 고정 시드 20261235 · 합성 시뮬레이션 · 실행 약 29.3초)

### 정상 흐름 3갈래 × 200회

| 갈래 | 시행 | 오탐 | 프레임 | 이벤트 | 최대 CAN 간격(예산 20) | 최대 지연(예산 50) | 여유(간격·지연) | 카운터 랩 | 허용 단일 드롭 |
|---|---:|---:|---:|---:|---:|---:|---|---:|---:|
| normal_steady_cruise | 200 | 0/200 | 24,019 | 23,993 | 10 ms | 2 ms | 10·48 ms | 1,400 | 0 |
| normal_speed_ramp_with_benign_jitter | 200 | 0/200 | 24,004 | 23,616 | 12 ms | 40 ms | 8·10 ms | 1,400 | 0 |
| normal_counter_wrap_and_single_drop | 200 | 0/200 | 23,216 | 23,191 | 20 ms | 2 ms | 0·48 ms | 1,400 | 800 |
| 합계 | 600 | **0/600 (0.0 %, Wilson 95 % 상한 0.6362 %)** | 71,239 | 70,800 | 20 ms | 40 ms | 0·10 ms | 4,200 | 800 |

- UDS `19 02 FF` 읽기 7,200회 전부 `5902FF`(빈 목록). 큐 최대 깊이 5(8칸 안) · 최대 상관 나이 40 ms(한계 250).
- 단일 프레임 드롭은 간격 20 ms(= 예산 경계)·카운터 델타 2(≤ MaxDeltaCounter 2)로 허용되고,
  유실률 감시는 missing ≥ 2 일 때만 울려 1장 유실 800회에 오탐 0이다.

### 결함 전파 시나리오 12종 × 200회 + 의도된 한계 1종 × 200회

| 시나리오 | 탐지 | 격리·복구 | 첫 탐지 ms (min~med~max) | 진단 완료 ms | 전파 ms (med) | 복구 ms (med) | 대조 오탐 |
|---|---:|---|---|---|---:|---:|---:|
| can_drop_propagates_to_dtc | 200/200 | 200·200 | 26~30~35 | 27~32~37 | 32 | 16 | 0/200 |
| can_crc_error_blocked_at_gw | 200/200 | 200·200 | 20~25~29 | 20~25~29 | 26 | 26 | 0/200 |
| e2e_counter_stuck_to_someip_degrade | 200/200 | 200·200 | 10~14~19 | 11~16~21 | 16 | 26 | 0/200 |
| gw_queue_overflow_latency_spike | 200/200 | 200·200 | 78~83~88 | 78~83~88 | 56 | 117 | 0/200 |
| gw_mapping_scale_bug | 200/200 | 200·200 | 0~4~9 | 1~6~11 | 6 | 16 | 0/200 |
| someip_timeout_triggers_safe_state | 200/200 | 200·200 | 51~56~60 | 51~56~60 | 56 | 5 | 0/200 |
| uds_read_dtc_during_active_fault | 200/200 | 200·200 | 100~100~100 | 100 | 32 | 16 | 0/200 |
| uds_clear_rejected_until_healed | 200/200 | 200·200 | 150~150~150 | 150 | 32 | 16 | 0/200 |
| compound_can_jitter_plus_someip_drop | 200/200 | 200·200 | 28~33~37 | 94~117~121 | 117 | 94 | 0/200 |
| clock_skew_breaks_correlation_id | 200/200 | 200·200 | 1~6~11 | 1~6~11 | 6 | 16 | 0/200 |
| partial_recovery_stale_flag | 200/200 | 200·200 | 100~105~109 | 100~105~109 | 32 | 16 | 0/200 |
| reboot_clears_transient_keeps_confirmed_dtc | 200/200 | 200·200 | 110~110~110 | 450 | 26 | 26 | 0/200 |
| mapping_bias_within_tolerance_unseen (한계) | **0/200** | 200·200 | — | — | — | — | 0/200 |

- 탐지 12종 × 200회 = **2,400/2,400(100.0 %)**, 격리 2,400, 복구 2,400, 같은 시드 대조 오탐 **0/2,600**,
  한계 1종 **0/200**(Wilson 95 % 상한 1.8845 %), 최대 편향 **1.0 %**.
- `partial_recovery_stale_flag` 의 첫 탐지 지연은 부분 복구(600 ms) 기준이고, `reboot` · `uds` 는
  요청·검증 시각 기준이다. `reboot` 의 진단 완료 450 ms 는 세 번째 UDS 검증(t=750)까지다.
- `gw_queue_overflow_latency_spike`: 최대 종단 지연 117(112~122) ms, 오버플로 4(4~5)장.
- `gw_mapping_scale_bug`: 범위 밖 거부 30회(200회 모두), `clock_skew` 상관 거부 30회.
- 부가 감독 이유: `can_crc_error_blocked_at_gw` 는 CRC 오류가 이어져 타임아웃·STALE 도 함께 울리고,
  `gw_queue_overflow` 는 컨슈머 타임아웃과 유실률(오버플로 4장)이, `clock_skew` 는 60 ms 무수신 타임아웃이,
  `reboot` 는 두 구간의 CRC·타임아웃·STALE 이 함께 기록된다(게이트 계약에 고정).

## 고정 벡터

- CRC-16/CCITT-FALSE(`123456789`) = `29B1` · CRC-8/SAE-J1850(`123456789`) = `4B` · DataID `0042`.
- CAN 프레임(seq `1234` · raw 6000 · counter 5) `3412701715EF2513` — CRC-16만 반전하면 CAN CRC 실패·E2E 통과, E2E CRC만 반전하면 그 반대.
- SOME/IP 이벤트(service `1234` · event `8001` · session 7 · can_seq `1234` · rx 1000 · 60.0 km/h · counter 5)
  `1234800100000018001100070101020000001234000003E81770000500002345` — 헤더 `12348001000000180011000701010200` · 페이로드 `00001234000003E81770000500002345` · 왕복 동일.
- UDS: 읽기 요청 `1902FF` · 활성 응답 `5902FFC100012F` · 확정 응답 `5902FFC1000208` · 빈 응답 `5902FF` ·
  삭제 요청 `14FFFFFF` · 활성 중 거부 `7F1422` · 치유 뒤 양성 `54`.

## 핵심 교훈

① **도메인마다 탐지 문이 다르다** — 게이트웨이는 3연속 CRC(20~29 ms), 2연속 E2E(10~19 ms), 35 ms 타임아웃(26~35 ms),
20 ms 간격 예산(28~37 ms), 큐 8칸(78~88 ms)에서 울리고, 컨슈머는 상관 시각(1~11 ms)·60 ms 타임아웃(51~60 ms)·
100 ms 창 유실률(94~121 ms)에서 울린다. 전파 지연 중앙값은 32 ms, 복구 중앙값은 16 ms다.

② **격리는 게이트웨이에서 끝난다** — CRC-16/E2E 검증 실패 프레임은 이더넷으로 0장 나가고(오염 값 0건),
매핑 범위 밖 값(600 km/h)은 SAFE·0 km/h 로 클램프해 발행한다. 컨슈머도 범위 검사를 따로 두어 제어 적용 0회다.

③ **타임아웃 뒤 카운터는 재동기한다** — 프레임이 끊겼다 돌아오면 카운터가 수십 칸 점프한다. 재동기 프레임 1장을
기준으로 새 시퀀스를 잡지 않으면 정상 복구마다 E2E 카운터 DTC 가 거짓으로 선다(이 모델은 타임아웃 해제 프레임을 재동기로 처리).

④ **재부팅은 미확정만 지우고 확정은 남긴다** — 30 ms(50 ms 확정 전) 오류는 pending 뿐이라 재부팅이 지우고,
50 ms 이상 이어진 오류는 confirmed 로 남아 `5902FFC1000208`(0x08)로 보인다. 치유된 뒤 `14` 삭제가 `54` 로 수락되고
활성 중 삭제는 `7F1422`(conditionsNotCorrect)로 거절된다.

⑤ **부분 복구는 복구가 아니다** — CAN 프레임이 돌아와도 STALE 품질 래치가 남으면 컨슈머는 계속 SAFE 다.
게이트웨이가 정상 5프레임·타임아웃 해제 100 ms 를 넘겨서도 STALE 을 발행하면 복구 감시가 0xC10007 로 잡는다.

⑥ **+1 % 매핑 편향은 못 본다** — 범위·상관·타임아웃·유실률 어느 문에도 걸리지 않고 60 km/h 가 60.6 km/h 로
들어온다(0/200, 한계로 고정). 독립 속도원과의 교차검사가 필요하다.

한계: 실제 차량·게이트웨이 ECU·CAN/Ethernet 하드웨어·AUTOSAR 스택이 아니라 표준 라이브러리 합성
시뮬레이션이고, 임계·시간 상수·DTC·UDS 응답 코드는 합성 값이다. CAN 은 클래식 8바이트 1프레임(0x180)만,
SOME/IP 는 이벤트 통지 1종만 다루며 SD·메서드·TCP·TP 분할은 없다. 게이트웨이는 단일 ECU·단일 송신 큐이고
컨슈머는 1대다. E2E 는 CRC-8·4비트 카운터·MaxDeltaCounter 2 로 단순화했고 AUTOSAR E2E Profile 1·2·5 적합성
인증은 아니다. 랜덤 퍼징·다중 결함 동시 주입은 이번 편에 넣지 않았고, `mapping_bias_within_tolerance_unseen`
(+1 % 이득 편향)은 의도된 한계(0/200)다. 다음 편 후보: SOME/IP 페이로드 위 E2E 보호(데이터 ID·카운터·CRC
종단간 검증), 다중 컨슈머·구독 그룹 팬아웃, 게이트웨이 라우팅 표 오염(다른 신호를 다른 ID 로), UDS 세션·보안
접근 제어와 DTC 스냅샷/확장 데이터.

```bash
python3 experiments/vehicle_sw/cross_domain_e2e/cross_sim.py \
    --json reports/vehicle-sw-cross11/run.json   # ~29.3 s
python3 experiments/vehicle_sw/cross_domain_e2e/gate_cross11.py \
    --from-json reports/vehicle-sw-cross11/run.json \
    --gate-json reports/vehicle-sw-cross11/gate.json \
    --txt reports/vehicle-sw-cross11/gate-run.txt   # 536/536 PASS (model 118 · normal 53 · scenario 228 · contract 127 · replay 10)
python3 -m pytest tests/unit/test_cross_domain_e2e.py -q                # 227 passed
```
