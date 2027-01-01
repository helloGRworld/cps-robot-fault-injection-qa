# CAN FD 오류 속박 — TEC/REC·BUS_OFF·ESI·29비트 확장 ID 중재 결함 주입 (차량 SW QA #32)

차량 SW QA 시리즈의 서른두 번째 편. 실제 차량·ECU·CAN FD 컨트롤러·CANoe·ISO 11898-1 인증
시험 없이 **표준 라이브러리만으로** CAN FD 오류 프레임·ACK 오류·BUS_OFF 기반 TEC/REC 상태
전이(error passive 진입·복귀, BUS_OFF 복구 시각)와 ESI 맞물림, 29비트 확장 프레임(IDE=1) ID
중재, CRC-17/21 선택을 합성하고 감독 위반을 쟀다. 개인 학습용 합성 모델이며 상용
컨트롤러·실차 버스 실측이 아니다.

## 구성

| 경로 | 역할 |
|---|---|
| `canfd_error_model.py` | 상수 · `FrameSpec` 6종 · 표준/확장 헤더 · `encode_frame` · `arb_bits`/`arbitrate`/`arbitrate_faulty` · `Confinement`(TEC/REC·BUS_OFF·결함 손잡이) · Wilson |
| `canfd_error_sim.py` | 0~2,000 ms 타임라인 · 자극 6종 · 결함 16종 + 의도된 한계 1종 · 정상 3갈래 · 같은 시드 대조 · 고정 벡터 · `run_experiment` |
| `gate_canfd32.py` | 고정 계약 **571개** 검사 게이트 — `reports/vehicle-sw-canfd32/run.json` · `gate.json` · `gate-run.txt` |

프레임 비트·CRC·스터프는 31편 `canfd_supervision.canfd_frame_model` 의 함수를 그대로
위임한다(다항식 CRC-17 `0x1685B` · CRC-21 `0x102899`, 스터프 카운트 그레이+패리티, 고정
스터프, 꼬리 13비트).

## 합성 규칙

- **TEC/REC**: 송신 오류 TEC +8 · 수신 오류 REC +1(오류 플래그 뒤 첫 비트 dominant 예외 +8) ·
  성공 송신 TEC −1 · 성공 수신 REC −1(REC > 127 이면 127 로 내림).
- **상태**: TEC > 127 또는 REC > 127 → error passive · TEC > 255 → BUS_OFF · 복귀는 두
  카운터가 모두 ≤127 일 때.
- **ESI**: error passive 노드의 프레임 ESI=1, error active 는 0.
- **오류 플래그**: active 는 dominant 6비트, passive 는 recessive 6비트.
- **BUS_OFF 복구**: 128회 × 11연속 recessive 비트 = 1,408비트(500 kbit/s 에서 2,816 µs).
  dominant 가 끼면 처음부터 다시 센다. 복구 시 TEC·REC=0, 대기 프레임을 바로 보낸다(합성 규약).
- **확장 프레임(IDE=1)**: SOF · 기본 ID 11 · SRR(1) · IDE(1) · 확장 ID 18 · RRS(0) ·
  FDF(1) · res(0) · BRS · ESI · DLC(4) = 논리 41비트. 중재는 기본 ID 11 → SRR/IDE →
  확장 ID 18 순서로 dominant(0) 우선. 같은 기본 ID 면 표준(RRS=0)이 확장(SRR=1)을 이긴다.
- **CRC 폭**: 데이터 길이 ≤16바이트 → CRC-17 · >16바이트 → CRC-21.
- **프레임 6종**: `A210`(0x210 · 8B · BRS0 · 258.0 µs) · `B232`(0x232 · 24B · BRS1 · 176.5 µs) ·
  `C_EXT16`(0x08400001 · 기본 0x210 · 16B · CRC-17 · 181.5 µs) · `D_EXT24`(0x08400002 ·
  24B · CRC-21 · 217.5 µs) · `E_EXT8`(0x08440000 · 기본 0x211 · 8B · 149.0 µs) ·
  `S211`(0x211 · 8B · 252.0 µs).

## 타임라인과 자극

- 노드 A(시험 대상, `A210`)의 버스 거동과 프레임 필드를 참조 모델(결함 없는 `Confinement`)과
  대조한다. 환경 노드 B·C·D 가 표준·확장 프레임을 주기적으로 보낸다. 시각은 0~2,000 ms,
  이벤트마다 0~0.9 ms 결정론 지터(시드 파생).
- 자극 6종: `clean_full`(0~400 ms · 중재 경합 4쌍 20·40·60·80 ms) · `tx_burst20`(송신 오류
  20회 → passive → 성공 226프레임으로 복귀) · `ack_burst20`(ACK 오류 20회) · `rx_burst`(수신
  오류 150회 · 100~398 ms) · `rx_burst60`(60회) · `mixed255`(TEC 255 경계) ·
  `busoff_recovery`(송신 오류 32회 → BUS_OFF → 256~700 ms 조밀 트래픽 2 ms 주기로 복구 차단
  → 700 ms 정적 → 복구).
- 검사 사유 8종(우선순위 순): `ERROR_FLAG_POLARITY` → `BUSOFF_RECOVERY_EARLY` →
  `BUSOFF_RECOVERY_LATE` → `BUSOFF_ENTRY_EARLY` → `ESI_MISMATCH` → `CRC_WIDTH_MISMATCH` →
  `ARB_ID_MISMATCH` → `ARB_ORDER_MISMATCH`.

## 결함 16종 · 의도된 한계 1종 (각 200시행)

| # | 시나리오 | 자극 | 결함 | 기대 1차 사유 | 탐지 중앙 (ms) | 위반 |
|---|---|---|---|---|---|---|
| 1 | `ack_error_uncounted` | ack_burst20 | ACK 오류를 TEC 에 안 셈 | ESI_MISMATCH | 180.469 | 8,200 |
| 2 | `tec_step_1` | tx_burst20 | TEC +1 (표준 +8) | ESI_MISMATCH | 180.469 | 8,200 |
| 3 | `tec_no_decay` | tx_burst20 | 성공 송신 뒤 TEC 감소 없음 | ESI_MISMATCH | 464.423 | 38,600 |
| 4 | `passive_entry_at_127` | tx_burst20 | TEC ≥127 에서 passive | ESI_MISMATCH | 464.423 | 200 |
| 5 | `rec_step_8` | rx_burst | REC +8 (표준 +1) | ESI_MISMATCH | 135.418 | 4,400 |
| 6 | `passive_exit_ignores_rec` | rx_burst | 상태 판정이 REC 무시 | ESI_MISMATCH | 355.452 | 1,000 |
| 7 | `error_flag_passive_active` | tx_burst20 | passive 인데 dominant 플래그 | ERROR_FLAG_POLARITY | 180.727 | 800 |
| 8 | `busoff_at_255` | mixed255 | TEC 255 에서 BUS_OFF | BUSOFF_ENTRY_EARLY | 260.683 | 26,200 |
| 9 | `busoff_no_recovery` | busoff_recovery | 128×11 뒤에도 복구 안 됨 | BUSOFF_RECOVERY_LATE | 705.514 | 52,000 |
| 10 | `busoff_recovery_127` | busoff_recovery | 복구 127×11 (11비트 부족) | BUSOFF_RECOVERY_EARLY | 703.369 | 200 |
| 11 | `busoff_recovery_no_restart` | busoff_recovery | dominant 에도 누적 리셋 안 함 | BUSOFF_RECOVERY_EARLY | 258.913 | 200 |
| 12 | `busoff_no_reset` | busoff_recovery | 복구 뒤 TEC·REC 미초기화 | ESI_MISMATCH | 703.391 | 26,000 |
| 13 | `ide_ignored` | clean_full | 확장 프레임 IDE=0 | ARB_ID_MISMATCH | 8.454 | 2,600 |
| 14 | `ext_id_truncated` | clean_full | 확장 18비트 무시 | ARB_ORDER_MISMATCH | 40.478 | 200 |
| 15 | `crc_fixed17_long` | clean_full | 24B 에 CRC-17 | CRC_WIDTH_MISMATCH | 2.436 | 1,000 |
| 16 | `crc_fixed21_short` | clean_full | 8B 에 CRC-21 | CRC_WIDTH_MISMATCH | 5.429 | 2,800 |
| L | `rec_step_2_hidden` (한계) | rx_burst60 | REC +2 — 60회로 120 이하 | 미관찰 | — | 0 |

## 결과 요약 (고정 시드 20270102 · 200시행 · 실행 9.6초)

- 정상 3갈래 600시행 **245,000프레임 · 위반 0** (Wilson 95 % 상한 0.6362 %).
  - `passive_roundtrip`: passive 진입 중앙 175.695 ms · 복귀 456.437 ms (지속 280.7 ms).
  - `busoff_recovery`: BUS_OFF 진입 중앙 255.752 ms · 복구 지연 **2,816.0 µs 고정** · 복구 703.391 ms.
- 결함 16종 × 200 = **3,200/3,200 탐지(100.0 % · Wilson 하한 98.1155 %)** · 위반 172,600 ·
  1,437,100프레임.
- 의도된 한계 `rec_step_2_hidden` **0/200**(Wilson 상한 1.8845 %) · 최대 REC 120.
- 같은 시드 대조 17시나리오 × 200 = 3,400시행 **위반 0**.

```bash
python3 experiments/vehicle_sw/canfd_error_state/canfd_error_sim.py --json reports/vehicle-sw-canfd32/run.json
python3 experiments/vehicle_sw/canfd_error_state/gate_canfd32.py --from-json reports/vehicle-sw-canfd32/run.json \
    --gate-json reports/vehicle-sw-canfd32/gate.json --txt reports/vehicle-sw-canfd32/gate-run.txt   # 571/571 GREEN
python3 -m pytest tests/unit/test_canfd_error.py -q                                                  # 47 passed
```
