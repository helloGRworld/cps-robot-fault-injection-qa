# CAN FD 프레임 감독 — BRS·ESI·CRC-17/21·DLC 패딩 결함 주입 (차량 SW QA #31)

차량 SW QA 시리즈의 서른한 번째 편. 실제 차량·ECU·CAN FD 컨트롤러·CANoe·ISO 11898-1
인증 시험 없이 **표준 라이브러리만으로** CAN FD 프레임 구조(11비트 ID · BRS · ESI ·
DLC→길이 · 동적 스터프 · 스터프 카운트 그레이+패리티 · CRC-17/21 · 고정 스터프 · 패딩)를
합성하고, 수신 감독기가 어느 검사에서 잡는지 쟀다. 개인 학습용 합성 모델이며 상용
컨트롤러·실차 버스 실측이 아니다.

## 구성

| 경로 | 역할 |
|---|---|
| `canfd_frame_model.py` | 합성 상수 · `MessageConfig` 4종 · `crc_canfd` · `stuff_bits` · `stuff_count_bits`(그레이+패리티) · `crc_field_bits`(고정 스터프) · `encode_frame` · `parse_frame` · `FrameSupervisor` · `make_payload` · SplitMix64 · Wilson 구간 |
| `canfd_frame_sim.py` | 100 ms 격자 24스텝(2,400 ms) 타임라인 · 결함 15종 + 의도된 한계 1종 스펙 · 정상 3갈래 · 같은 시드 대조 · 고정 벡터 · `run_experiment` |
| `gate_canfd31.py` | 고정 계약 **493개** 검사 게이트 — `reports/vehicle-sw-canfd31/run.json` · `gate.json` · `gate-run.txt` |

## 합성 CAN FD 프레임 규칙

- **논리 비트 22개**: SOF(0) · ID 11비트 · RRS(0) · IDE(0) · FDF(1) · res(0) · BRS · ESI ·
  DLC 4비트. BRS 는 17번째 비트(index 16), ESI 는 18번째(index 17)다.
- **DLC→길이**: 0~8 → 0~8바이트, 9~15 → 12·16·20·24·32·48·64바이트.
- **동적 스터프**: SOF부터 데이터 끝까지 5연속 동일 비트 뒤 반대 비트 1개. 스터프 비트는
  다음 연속 구간의 첫 비트로 센다.
- **스터프 카운트 4비트**: 동적 스터프 개수 mod 8 을 3비트 그레이 코드로 쓰고, 그 3비트의
  XOR 을 짝수 패리티 비트로 붙인다.
- **CRC 입력**: 동적 스터프를 포함한 SOF~데이터 실제 비트 + 스터프 카운트 4비트.
  고정 스터프는 넣지 않는다. 초기 레지스터는 최상위 비트만 1(CRC-17 `0x10000` ·
  CRC-21 `0x100000`), 출력 반전·최종 XOR 없음.
- **CRC 다항식**: 데이터 길이 ≤16바이트면 CRC-17 `0x1685B`, >16바이트면 CRC-21
  `0x102899`. 검증용 공개 참조 벡터 — ID `0x5AA` · 8바이트 `0xFF` · BRS=1 → CRC-17
  `0x6BD` · 스터프 12개 · 스터프 카운트 비트 `1100` · 동적 스터프 포함 98비트.
- **CRC 필드**: 스터프 카운트 4비트 → 고정 스터프 1비트 → CRC(4비트마다, 그리고 마지막
  비트 뒤 고정 스터프). 고정 스터프는 앞 비트의 반대값이다. 고정 스터프 개수는 CRC-17
  6개(1+5) · CRC-21 7개(1+6)다.
- **꼬리 13비트**: CRC 구분자(1) · ACK 슬롯(0) · ACK 구분자(1) · EOF 7비트(1) · IFS 3비트(1).
- **패딩(합성 규약)**: `payload_len` 을 넘는 데이터 바이트는 `0xAA`.
- **롤링 카운터**: 모든 메시지 페이로드 바이트 0 이 프레임마다 +1(mod 256).
- **프레임 시간**: SOF~BRS 구간과 꼬리는 500 kbit/s(2.0 µs/비트). BRS=1 이면 ESI부터
  CRC 필드 끝까지 2 Mbit/s(0.5 µs/비트). 메시지별 시간 예산(`max_frame_us`)을 넘으면
  `FRAME_TOO_LONG`.

## 메시지 4종

| 메시지 | ID | 노드 | 주기 · 위상 | 페이로드 | DLC → 길이 | 패딩 | BRS | CRC | 시간 예산 | 정상 프레임 시간 |
|---|---|---|---|---|---|---|---|---|---|---|
| M210 | 0x210 | A | 50 ms · 0/50 | 8 B | 8 → 8 B | 0 | 0 | CRC-17 | 400 µs | 260 µs (130비트) |
| M221 | 0x221 | A | 100 ms · 10 | 13 B | 10 → 16 B | 3 | 1 | CRC-17 | 220 µs | 141 µs (192비트) |
| M232 | 0x232 | B | 100 ms · 30 | 24 B | 12 → 24 B | 0 | 1 | CRC-21 | 260 µs | 178 µs (266비트) |
| M243 | 0x243 | B | 100 ms · 70 | 30 B | 13 → 32 B | 2 | 1 | CRC-21 | 300 µs | 211 µs (332비트) |

## 수신 감독기 검사 (우선순위 순)

`STUFF_ERROR` → `FORM_ERROR` → `FIXED_STUFF_ERROR` → `STUFF_PARITY_ERROR` →
`STUFF_COUNT_MISMATCH` → `CRC_MISMATCH` → `ESI_MISMATCH` → `BRS_MISMATCH` →
`DLC_MISMATCH` → `PADDING_ERROR` → `COUNTER_ERROR` → `FRAME_TOO_LONG` → `UNKNOWN_ID`.

- **ESI**: 노드별 오류 카운터 거울(TEC)이 127을 넘으면 ESI=1 을 기대한다. 버스 오류
  사유(스터프·형식·고정 스터프·스터프 패리티/카운트·CRC)가 한 프레임에 나면 그 노드
  TEC +8, 정상 프레임이면 −1(0 아래로는 안 내려간다). RESET 스텝에서 TEC 0.
- **같은 시드 대조**: 시나리오별 시드를 그대로 쓰고 결함만 끈 실행.

## 타임라인 2,400 ms · 24스텝(100 ms)

- 스텝 6~16(600~1,700 ms)이 결함 창, 스텝 18(1,800 ms)에서 TEC·감독 상태를 RESET.
- 프레임 도착 시각 = 주기 위상 + 0~0.9 ms 결정론 지터 + 프레임 시간.
- 위반이 끊긴 뒤 300 ms 래치가 지나고 처음 온 정상 프레임 시각을 복구 시각으로 센다.

## 결함 15종 + 의도된 한계 1종

| 시나리오 | 대상 | 주입 | 1차 사유 | 탐지 중앙 | 복구 중앙 |
|---|---|---|---|---|---|
| `crc17_corrupt` | 0x221 | CRC-17 1비트 반전 | CRC_MISMATCH | 610.577 ms | 1,920.608 ms |
| `crc21_corrupt` | 0x232 | CRC-21 1비트 반전 | CRC_MISMATCH | 630.638 ms | 1,931.032 ms |
| `crc_poly_wrong` | 0x232 | CRC-17 다항식을 21비트 폭에 사용 | CRC_MISMATCH | 630.635 ms | 1,950.356 ms |
| `crc_width_short` | 0x232 | 17비트 CRC 필드 | FORM_ERROR | 630.580 ms | 1,931.049 ms |
| `stuff_count_off` | 0x221 | 스터프 카운트 +1 오계수 | STUFF_COUNT_MISMATCH | 610.666 ms | 1,911.026 ms |
| `stuff_count_parity` | 0x232 | 패리티 비트 반전 | STUFF_PARITY_ERROR | 630.600 ms | 1,950.349 ms |
| `stuff_bit_wrong` | 0x243 | 스터프 비트 1개 극성 반전 | STUFF_ERROR | 671.130 ms | 2,000.718 ms |
| `fixed_stuff_flip` | 0x221 | 고정 스터프 비트 반전 | FIXED_STUFF_ERROR | 610.548 ms | 1,911.006 ms |
| `brs_lost` | 0x243 | BRS=0 | BRS_MISMATCH | 671.083 ms | 2,000.623 ms |
| `brs_unexpected` | 0x210 | BRS=1 | BRS_MISMATCH | 600.624 ms | 1,951.077 ms |
| `esi_missed_passive` | 0x232 | 노드 B error passive 뒤 ESI=0 고정 | ESI_MISMATCH | 630.668 ms | 1,971.086 ms |
| `esi_false_passive` | 0x210 | error active 노드 A 가 ESI=1 | ESI_MISMATCH | 600.748 ms | 1,951.133 ms |
| `dlc_understate` | 0x243 | DLC=12(24바이트) | DLC_MISMATCH | 670.656 ms | 1,971.075 ms |
| `padding_byte_wrong` | 0x221 | 패딩 3바이트 0x00 | PADDING_ERROR | 610.500 ms | 1,930.292 ms |
| `counter_stuck` | 0x232 | 카운터를 결함 창 내내 고정 | COUNTER_ERROR | 630.567 ms | 2,050.318 ms |
| `payload_out_of_range` | 0x243 | CRC 유효한 범위 초과 신호값(한계) | — (미관찰) | — | — |

`esi_missed_passive` 는 스텝 6~13 에 노드 B 두 메시지의 CRC 를 전송 중 반전해 TEC 를
128까지 올리고(CRC_MISMATCH 19프레임/시행), 스텝 14~16 에 0x232 프레임을 깨끗하게 보내되
ESI 만 0 으로 묶어 ESI_MISMATCH 를 만든다(ESI_MISMATCH 3프레임/시행 · 최대 TEC 149).

## 실측 (2027-01-02 · Linux x86_64 · 4 vCPU · CPython 3.12.16 · 고정 시드 20270102 · 약 72초)

| 갈래 | 결과 | 비고 |
|---|---|---|
| 정상 3갈래 × 200 | **오탐 0/600 (0.0 %, Wilson 95 % 상한 0.6362 %)** | 전체 순환 24,000 · CRC-17 경계 14,400 · CRC-21+패딩 9,600 = **48,000프레임** |
| 결함 15종 × 200 | **3,000/3,000 (100.0 %, 하한 99.8721 %)** | 위반 39,827프레임(15종 합계 · 16종 전체 384,000프레임 중) |
| 의도된 한계 1종 × 200 | **0/200 (0.0 %, 상한 1.8845 %)** | `payload_out_of_range` — 프레임 계층은 신호값을 보지 않는다 |
| 같은 시드 대조 3,200 | **0/3,200 (0.0 %, 상한 0.1199 %)** | 결함만 끄면 위반 0 |
| 게이트 | **493/493 PASS** | setup 83 · vectors 72 · normal 19 · scenarios 286 · limit 9 · control 5 · totals 19 |
| 단위 테스트 | **32 passed** | `tests/unit/test_canfd_frame.py` |

- 메시지별 위반 수(15종 합계): 0x210 8,800 · 0x221 8,800 · 0x232 13,400 · 0x243 8,827
  — `brs_unexpected`·`esi_false_passive` 는 0x210 이 스텝당 2프레임이라 시행당 22건,
  `stuff_bit_wrong` 은 디스터프가 어긋나 부수 사유(패딩·카운터·CRC·시간)가 따라붙어 2,227건.
- `crc_width_short` 는 형식·고정 스터프·CRC 세 사유가 함께 붙지만 1차 사유는 FORM_ERROR.
- `brs_lost` 는 BRS_MISMATCH 와 FRAME_TOO_LONG(664 µs > 예산 300 µs)이 함께 붙는다.

## 실행

```bash
python3 experiments/vehicle_sw/canfd_supervision/canfd_frame_sim.py \
    --json reports/vehicle-sw-canfd31/run.json            # 약 72 s
python3 experiments/vehicle_sw/canfd_supervision/gate_canfd31.py \
    --from-json reports/vehicle-sw-canfd31/run.json \
    --gate-json reports/vehicle-sw-canfd31/gate.json \
    --txt reports/vehicle-sw-canfd31/gate-run.txt         # 493/493 PASS
python3 -m pytest tests/unit/test_canfd_frame.py -q        # 32 passed
```

## 한계

- 합성 프레임 모델이다. 실제 CAN FD 컨트롤러·트랜시버·버스 오실로스코프·ISO 11898-1
  적합성 시험이 아니다. CRC·스터프 카운트·고정 스터프는 공개 문헌의 ISO CAN FD 구조를
  학습용으로 단순화했고(패딩 0xAA·롤링 카운터·TEC 규칙은 합성 규약), 29비트 확장
  프레임·ACK 오류·오류 프레임·버스 중재·CAN CC 혼재는 다루지 않는다.
- 탐지 지연 중앙값은 그 메시지의 다음 주기 위상(0·10·30·70 ms)까지 기다린 시각이다.
  디코딩·검사 연산 시간은 모델에 넣지 않았다.
- `payload_out_of_range` 는 프레임 계층 감독의 의도된 한계다 — 신호값 범위·플라우지빌리티
  검사는 이 감독기에 없다(0/200).
