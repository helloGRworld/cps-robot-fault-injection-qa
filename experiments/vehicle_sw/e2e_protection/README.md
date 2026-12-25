# 가상 AUTOSAR E2E Profile 1·2·5 종단간 보호 검증과 결함 주입 (차량 SW QA #3)

차량 SW QA 시리즈의 세 번째 편. 실제 차량·ECU·CANoe·상용 AUTOSAR E2E 스택·
ISO 26262 기능안전 인증 없이 **표준 라이브러리만으로** E2E(End-to-End) 보호
필드(DataID · Alive/Sequence Counter · CRC-8/SAE-J1850 · CRC-16/CCITT)와 수신
상태기(OK · REPEATED · WRONG_SEQUENCE · ERROR · INITIAL · OK_SOME_LOST)를 만들고,
고정 시드로 결함을 주입해 수신 상태가 얼마나 정확히 잡아내는지 쟀다. 개인 학습
목적의 합성 시뮬레이션이며 AUTOSAR 명세 원문과 100 % 같지는 않은 단순화 모델이다.

## 구성

| 경로 | 역할 |
|---|---|
| `e2e_profiles.py` | E2E 코덱·수신 상태기 — CRC-8/SAE-J1850 · CRC-16/CCITT-FALSE · `E2eProfile`(P01·P02·P05) · `protect`/`parse` · `E2eReceiver` · `ReceiverFaults` · 시나리오 14종 정의 · SplitMix64 · Wilson/분위수 |
| `e2e_sim.py` | 정상 시퀀스 3프로파일 × 200회 × 400프레임 · 결함 시나리오 14종 × 200회 · 같은 시드 정상 대조 200회 · `run_experiment()` |
| `gate_e2e03.py` | 수치 계약 115개 검사 게이트 — `reports/vehicle-sw-e2e03/run.json` · `gate.json` · `gate-run.txt` |

## 프로파일과 프레임 레이아웃

| 프로파일 | 데이터 | DataID | 카운터 | CRC | 프레임 | 주요 파라미터 |
|---|---|---|---|---|---|---|
| P01 | 8바이트 | 0x0012(하위 니블 4비트만 CRC) | 4비트 mod 16 | CRC-8/SAE-J1850 | 10바이트 | MaxDeltaCounter 1 · SyncCounterInit 0 |
| P02 | 12바이트 | 0x1234(16비트 모두 CRC) | 8비트 mod 64 | CRC-8/SAE-J1850 | 14바이트 | MaxDeltaCounter 3 · WindowSize 10 · MaxNoNewOrRepeatedData 15 |
| P05 | 16바이트 | 0x2234(16비트 모두 CRC) | 8비트 mod 256 | CRC-16/CCITT-FALSE | 19바이트 | MaxDeltaCounter 1 · Offset 2 · SyncCounterInit 0 |

- 와이어 레이아웃: `[카운터 1바이트][데이터][CRC 1바이트(P01·P02) 또는 2바이트 빅엔디언(P05)]`.
- CRC 입력: P01 은 `[DataID 하위 니블, 카운터 하위 니블, 데이터…]`, P02 는
  `[DataID 상위, DataID 하위, 카운터, 데이터…]`, P05 는 `[DataID 상위, DataID 하위,
  카운터, 데이터[Offset:]…]` — 앞 Offset 2바이트(게이트웨이가 덧붙인 머리)는 CRC
  에서 뺀다.
- CRC 벡터: CRC-8/SAE-J1850(`"123456789"`) → **0x4B** · CRC-16/CCITT-FALSE(`"123456789"`)
  → **0x29B1**. 프레임 벡터: P01 `050001020304050607BB` · P02 `07000102030405060708090A0B0F`
  · P05 `09000102030405060708090A0B0C0D0E0F499E`.
- P01 은 DataID 하위 4비트만 CRC 에 넣으므로 0x0012 → 0x0042 는 **같은 프레임**이
  되고(구분 불가), 0x0012 → 0x0013 은 다른 프레임이 된다. P02·P05 는 16비트 전체를 덮는다.

## 수신 상태 판정

| 상태 | 조건(이 모델의 규칙) | 비고 |
|---|---|---|
| INITIAL | 시작 · 재시작 직후 | 유효 프레임 없음 |
| OK | 정상 동기(카운터 == SyncCounterInit 또는 delta ≤ MaxDeltaCounter), 이후 delta 1 | 랩(15→0 · 63→0 · 255→0) 포함 |
| REPEATED | delta 0 — 같은 카운터 반복 | P02 는 15회 연속 초과하면 ERROR |
| WRONG_SEQUENCE | delta > MaxDeltaCounter · delta > WindowSize(사유 `counter_delta_beyond_window`) · 동기 불일치 | 받은 카운터로 재동기 |
| ERROR | CRC 불일치 · 길이 오류 · P02 MaxNoNewOrRepeatedData 초과 | |
| OK_SOME_LOST | P02 — 1 < delta ≤ MaxDeltaCounter(일부 프레임 손실) | 사유 `some_lost` |

- 동기: INITIAL 상태에서 카운터가 SyncCounterInit(0)과 같으면 `sync_counter_init`,
  delta ≤ MaxDeltaCounter 면 `sync_within_delta` 로 OK 가 된다. 그 밖은
  `sync_counter_mismatch` WRONG_SEQUENCE 이고 초기화되지 않는다.
- 수신기 결함 스위치 2종: `skip_crc_check`(CRC 검사 누락) · `skip_resync`(재시작
  뒤 SyncCounterInit 재동기 누락).

## 실측 (2026-12-25 · Linux x86_64 · 4 vCPU · CPython 3.12.16 · 고정 시드 20261227 · 합성 시뮬레이션)

### 정상 시퀀스 (컴플라이언트 송·수신)

| 대조 | 시행 | 오탐 | 프레임 | 관측 |
|---|---|---|---|---|
| P01 · P02 · P05 각 200회 × 400프레임 | 600 | 0/600 (0.0 %, Wilson 95 % 상한 0.6362 %) | 240,000 | 전부 상태 OK(240,000) · CRC 통과 100 % · 카운터 랩 6,200회 · OK 최대 delta 1 |

- 프로파일별 오탐 0/200 씩 · 프레임 각 80,000 · 랩 P01 4,800 · P02 1,200 · P05 200회.
- 도착 지터 0~0.5 ms · 프레임 주기 10 ms · 데이터는 매 프레임 무작위.

### 결함 시나리오 14종 × 200회 · 같은 시드 정상 대조 200회

| 시나리오 | 프로파일 | 결함 주입 | 탐지 | 지연 중앙 ms (min~max) | 대조 오탐 |
|---|---|---|---|---|---|
| single_bit_flip | P01 | 데이터 1비트 반전 | 200/200 | 0.273 (0.002~0.497) | 0/200 |
| burst_bit_flip | P02 | 연속 5프레임 1~2비트 반전 | 200/200 | 0.271 (0.001~10.424) | 0/200 |
| counter_skip | P01 | 카운터 +2 건너뜀(delta 2 > 1) | 200/200 | 0.25 (0.002~0.5) | 0/200 |
| counter_stuck | P01 | 카운터 20프레임 동결 | 200/200 | 0.22 (0.0~0.5) | 0/200 |
| repeated_frame | P05 | 직전 프레임 재전송 | 200/200 | 0.261 (0.0~0.496) | 0/200 |
| delayed_out_of_order | P05 | frame 6 을 95 ms 로 지연 | 200/200 | 10.255 (10.001~10.492) | 0/200 |
| dataid_mismatch | P02 | 틀린 DataID 0x1235 로 CRC | 200/200 | 0.255 (0.001~0.499) | 0/200 |
| silent_loss_beyond_window | P02 | 13프레임 무음 손실 → delta 14 | 200/200 | 130.244 (130.003~130.498) | 0/200 |
| sync_recovery_failure | P02 | 재시작 뒤 SyncCounterInit 재동기 누락 | 200/200 | 0.248 (0.001~0.499) | 0/200 |
| spoofed_crc_wrong_dataid | P05 | DataID 0x9999 로 CRC 재계산 | 200/200 | 0.263 (0.005~0.499) | 0/200 |
| partial_burst_loss | P02 | 2프레임 손실 → delta 3 OK_SOME_LOST | 200/200 | 20.266 (20.0~20.5) | 0/200 |
| no_new_data_timeout | P02 | 카운터 20프레임 정지 | 200/200 | 0.209 (0.0~0.496) | 0/200 |
| dataid_low_nibble_collision | P01 | DataID 0x0012→0x0042(하위 니블 동일) | 0/200 | 검출 없음(한계) | 0/200 |
| crc_check_skipped | P05 | 수신기 CRC 검사 누락 + 1비트 반전 | 0/200 | 검출 없음(한계) | 0/200 |

- 검출 대상 12종 × 200회 = **2,400/2,400 (100.0 %)** · 같은 시드 정상 대조 오탐 **0/2,800**.
- 의도된 한계 2종은 0/200(미탐) — P01 DataID 하위 니블 충돌, 수신기 CRC 검사 누락.
- 첫 이상 상태·사유: bit flip · dataid_mismatch · spoofed_crc → ERROR/`crc_mismatch` ·
  counter_skip · delayed_out_of_order → WRONG_SEQUENCE/`counter_delta` ·
  counter_stuck · repeated_frame · no_new_data_timeout → REPEATED/`counter_repeated` ·
  silent_loss_beyond_window · sync_recovery_failure → WRONG_SEQUENCE/`counter_delta_beyond_window` ·
  partial_burst_loss → OK_SOME_LOST/`some_lost`.
- no_new_data_timeout: 첫 이상 REPEATED 는 0.209 ms 에, MaxNoNewOrRepeatedData 15
  초과 ERROR 는 onset 뒤 **150.226 ms (frame 25)** 에 났다(200/200).
- burst_bit_flip 최대 10.424 ms — 1~2비트 위치가 같은 비트에 겹쳐 상쇄되면 그 프레임은
  CRC 를 통과하고 다음 결함 프레임에서 검출된다.
- 게이트: **115/115 PASS** (codec 12 · protocol 19 · normal 9 · scenario 66 · contract 8 · replay 1).
- 단위 테스트: `tests/unit/test_e2e_protection.py` **69개**.

## 핵심 교훈

① **탐지 사유가 먼저 갈린다** — 같은 "카운터 이상"도 delta 0 은 REPEATED(리플레이·동결),
delta > MaxDeltaCounter 는 WRONG_SEQUENCE(건너뜀·순서 뒤바뀜·무음 손실), 1 < delta ≤
MaxDeltaCounter(P02)는 OK_SOME_LOST 다. 상태 이름이 원인을 먼저 말해 준다.
② **DataID 가 CRC 에 들어가는 비트 수가 한계를 정한다** — P01 은 하위 니블 4비트만
CRC 에 넣어 0x0012→0x0042(하위 니블 동일)를 못 잡고(0/200), P02·P05 는 16비트 전체를
덮어 같은 유형을 잡는다. 위조 프레임도 DataID 0x9999 로 CRC 를 다시 계산해도 수신 기대
DataID 와 어긋나 ERROR 다(200/200).
③ **무음 손실은 다음 프레임이 온 뒤에야 보인다** — 13프레임을 버리면 10 ms 주기로
delta 가 커져 130.244 ms 에야 WRONG_SEQUENCE 가 난다(작은 손실 2프레임은 20.266 ms 만에
OK_SOME_LOST). 지연 도착은 먼저 도착한 frame 7 에서 delta 2 로 10.255 ms 에 잡힌다.
④ **상태 스트림으로는 CRC 검사 누락을 못 본다** — 수신기가 CRC 를 건너뛰면 1비트 반전
프레임이 OK 로 통과한다(0/200). 원시 프레임 CRC 를 따로 검산하는 검증기가 필요하다.

## 한계

- 실제 차량·ECU·게이트웨이·AUTOSAR E2E 스택(상용) 실측이 아니다. 표준 라이브러리
  합성 시뮬레이션이다.
- AUTOSAR E2E Profile 1·2·5 의 파라미터 이름과 상태 이름을 빌린 학습용 단순화 모델이다 —
  카운터 mod(16 · 64 · 256), WRONG_SEQUENCE 뒤 받은 카운터 재동기, P02 OK_SOME_LOST·
  MaxNoNewOrRepeatedData 규칙, P05 Offset 범위는 명세 원문과 다를 수 있다.
- ISO 26262·AUTOSAR 적합성 인증이 아니다. CRC-8·CRC-16 의 검출 능력은 단일 비트·8비트
  버스트·16바이트 전 바이트 변화에 대해 확인했고, 충돌 확률 전체를 증명하지 않는다.
- 도착 지터 0~0.5 ms·프레임 주기 10 ms·합성 데이터는 모의 값이다.
- 로컬 실행 시간은 약 5.1초(시뮬레이션)이며, CI 초록불은 커밋 뒤 확인한다.

## 실행

```bash
python3 experiments/vehicle_sw/e2e_protection/e2e_sim.py \
    --json reports/vehicle-sw-e2e03/run.json            # ~5.1 s
python3 experiments/vehicle_sw/e2e_protection/gate_e2e03.py \
    --from-json reports/vehicle-sw-e2e03/run.json \
    --gate-json reports/vehicle-sw-e2e03/gate.json \
    --txt reports/vehicle-sw-e2e03/gate-run.txt         # 115/115 PASS
python3 -m pytest tests/unit/test_e2e_protection.py -q # 69 passed
```
