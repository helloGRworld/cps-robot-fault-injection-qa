# 가상 DTC 저장소 UDS 스냅샷·확장 데이터·에이징 카운터 무결성 결함 주입 (차량 SW QA #16)

차량 SW QA 시리즈의 열여섯 번째 편. 실제 차량·ECU·NVM 플래시·상용 진단기 없이
**표준 라이브러리만으로** UDS(ISO 14229 스타일 합성 규칙) DTC 저장소와 조회·소거
서비스를 처리하는 가상 ECU 에 결함을 주입했다. DTC 2종(P0101 · P0300), 8비트 상태
바이트 6상태(신규 고장 보류 0x27 · 보류 사이클 시작 0x64 · 보류 통과 0x24 · 확정 고장
0xAF · 확정 사이클 시작 0xEC · 확정 통과 0xAC), Freeze Frame 스냅샷(주행거리 3 ·
속도 1 · 냉각수 1 · 전압 2 = 7바이트), 확장 데이터 레코드(발생 횟수 · 에이징 ·
고장 감지 카운터 FDC · 마지막 고장 사이클), 에이징 카운터(임계 6회), 보류(Pending)→
확정(Confirmed) 승격, 0x14 ClearDiagnosticInformation, NVM 커밋과 소거 마모(예산 60)를
갖는다.

진단 테스터는 21개 동작 사이클(각 1,000 ms, 총 21 s) 스크립트로 점화 켜짐 → 시험
결과(fail·pass) → 조회 묶음(0x19 0x02 FF · 0x19 0x02 08 · 0x19 0x04 · 0x19 0x06,
일부 사이클에 0x19 0x01 08 추가) → 0x14 소거(사이클 16·19·20) → 점화 꺼짐을 보낸다.
감독관은 시험 결과로 정상 규칙의 기준 상태를 다시 계산하고, ECU 내부 상태 스냅샷과
조회 응답을 기준과 대조해 6개 도메인(STATUS 3 · SNAPSHOT 3 · EXTDATA 2 · AGING 3 ·
CLEAR 1 · NVM 1)의 불변식 13개를 감시한다. 고정 시드(SplitMix64 · 20261239)로 정상
흐름 3갈래 × 200회, 결함 시나리오 13종 × 200회 + 의도된 한계 1종 × 200회 + 같은 시드
정상 대조 200회/종을 측정했다. 개인 학습 목적의 합성 시뮬레이션이며 상태 비트 규칙·
임계·레코드 배치·시간 상수·결함 코드는 모두 합성 값이다.

## 구성

| 경로 | 역할 |
|---|---|
| `dtc_aging.py` | 스냅샷 코덱(7바이트) · 상태 바이트 계산(6상태) · `DtcRecord` · `DtcAgingEcu`(시험 결과 · 보류→확정 승격 · 에이징 · 0x19 4종 서브펑션 · 0x14 · NVM 커밋/마모) · `DtcAgingMonitor`(불변식 13종 · 도메인별 래치 해소 · NVM 재동기) · 합성 결함 코드 13종(E611~E661) |
| `dtc_aging_sim.py` | 동작 사이클 스크립트(21 사이클 · 110교환)와 정상 2갈래 변형 · 시나리오 14종 스펙 · 타임라인 실행(`_run_steps`) · 정상 3갈래 · 대조(`run_control`) · 요약 · 벡터(`build_vectors`) · `run_experiment()` |
| `gate_dtcaging16.py` | 수치 계약 796개 검사 게이트 — `reports/vehicle-sw-dtcaging16/run.json` · `gate.json` · `gate-run.txt` |

## 합성 수명주기 규칙

- **사이클 시작(점화 켜짐)**: 직전 사이클을 완료 처리한다 — 고장이 없던 사이클이면
  확정 DTC 의 에이징을 1 올리고 임계(6)에서 DTC 를 삭제한다(에이징 아웃). 확정이 아닌
  보류 DTC 는 고장 없는 사이클 뒤 보류 비트를 지운다. 이어서 시험 실패 비트를 지우고
  '이번 사이클 미시험' 비트를 세운다. NVM 유실 결함이면 저장분 전체를 잃는다.
- **시험 실패**: 보류 비트를 세우고, 직전부터 보류였으면 확정으로 승격한다(WIR 포함).
  발생 횟수 +1(≤255) · FDC +40(≤127) · 첫 고장이면 스냅샷 저장(이후 불변) · 에이징 0.
- **시험 통과**: 시험 실패 비트를 지우고 FDC −40(≥0).
- **0x14 0xFFFFFF**: 상태·카운터·스냅샷·확장 데이터 전부 삭제(NVM 커밋 1회).
- **조회**: `19 01 <mask>` → `59 01 FF <count 2>` · `19 02 <mask>` → `59 02 FF
  [DTC 3 · status 1]…` · `19 04 <DTC 3> <rec>` → `59 04 <DTC 3> <status> <rec 01>
  <7바이트>` · `19 06 <DTC 3> <rec>` → `59 06 <DTC 3> <status> <rec 01> <occ> <aging>
  <fdc> <last_fail_cycle>`. NRC 는 11 · 12 · 13 · 31 넷이다.

## 시나리오 14종 (합성 값)

결함 스위치는 시나리오별 `fault_start_ms`~`fault_end_ms` 창에서 켜진다.

| 시나리오 | 결함 주입 (창 ms) | 기대 감독 사유 (도메인) | 첫 탐지 시각 | 복구 시각 | 사유 건수/시행 |
|---|---|---|---:|---:|---:|
| `pending_to_confirmed_promotion_missing` | 0~1200 확정 승격 누락 | pending_not_promoted_to_confirmed (STATUS) | 1100 | 6300 | 32 |
| `status_bitmask_filter_error` | 0~2400 마스크에서 0x08 무시 | status_bitmask_error (STATUS) | 1310 | 2610 | 3 |
| `status_byte_reported_wrong` | 0~2400 응답 상태에서 0x08 삭제 | status_byte_mismatch (STATUS) | 1300 | 2610 | 4 |
| `snapshot_overwrite` | 0~1200 재고장 때 스냅샷 덮어쓰기 | snapshot_overwrite (SNAPSHOT) | 1100 | 13000 | 73 |
| `snapshot_missing` | 0~6200 첫 고장 스냅샷 미저장 | snapshot_missing (SNAPSHOT) | 100 | 13000 | 79 |
| `snapshot_record_number_error` | 0~2400 레코드 번호 0x02 응답 | snapshot_wrong_record (SNAPSHOT) | 320 | 2620 | 3 |
| `extdata_occurrence_counter_mismatch` | 0~2400 발생 횟수 1 고정 | occurrence_counter_mismatch (EXTDATA) | 1330 | 3000 | 2 |
| `extdata_aging_counter_stale` | 0~3400 에이징 값 0 고정 | extdata_aging_mismatch (EXTDATA) | 3330 | 4000 | 1 |
| `aging_counter_not_incremented` | 2500~4500 에이징 미증가 | aging_counter_not_incremented (AGING) | 3000 | 5300 | 13 |
| `aging_counter_early_delete` | 0~10000 임계 2회에 조기 삭제 | aging_early_delete (AGING) | 4000 | 13000 | 31 |
| `aging_reset_missing_on_refailure` | 5050~5150 재고장 뒤 에이징 미초기화 | aging_reset_missing (AGING) | 5100 | 6300 | 7 |
| `clear_residual_data` | 19550~19700 0x14 뒤 스냅샷·확장 잔존 | clear_residual_data (CLEAR) | 19600 | 20640 | 12 |
| `power_cycle_nvm_loss` | 18950~19100 재기동 때 NVM 저장분 유실 | power_cycle_nvm_loss (NVM) | 19000 | 20000 | 1 |
| `nvm_erase_wear_unobservable` (한계) | 0~21000 NVM 소거 4배(96 > 예산 60) | 탐지 없음 — 0/200 | — | — | 0 |

- 같은 시드 정상 대조(결함 끔) 200회/종 — 탐지 사유 0건·오탐 0.
- 격리 불변식: 기대 도메인 밖 결함 사유 0 — 13종 모두 영향 도메인 1개.
- 첫 탐지 시각과 복구 시각은 고정 스크립트라 200회 모두 같은 값(최소=중앙=최대)이다.
  복구 시각 = 마지막 결함 이벤트 + 300 ms 래치 창과 도메인 점검 통과 관측 중 늦은
  쪽이다. 도메인 점검이 통과한 관측(다음 조회·사이클 시작·소거)이 래치를 해소한다.

## 실측 (2026-12-26 · Linux x86_64 · 4 vCPU · CPython 3.12.16 · 고정 시드 20261239 · 합성 시뮬레이션 · 실행 약 11.0초)

### 정상 흐름 3갈래 × 200회

| 갈래 | 시행 | 오탐 | 교환 | 긍정 | NRC | 확정 승격 | 에이징 아웃 | 스냅샷 | 소거 | NVM 소거 |
|---|---:|---:|---:|---:|---|---:|---:|---:|---:|---:|
| normal_full_dtc_lifecycle | 200 | 0/200 | 22,000 | 20,000 | 31:2,000 | 600 | 200 | 600 | 600 | 4,800 |
| normal_clear_and_rearm_cycle | 200 | 0/200 | 11,000 | 10,200 | 31:800 | 400 | 0 | 600 | 400 | 2,400 |
| normal_read_only_nrc_edges | 200 | 0/200 | 7,000 | 3,200 | 11:200 · 12:200 · 13:600 · 31:2,800 | 0 | 0 | 0 | 200 | 1,400 |
| 합계 | 600 | **0/600 (0.0 %, Wilson 95 % 상한 0.6362 %)** | 40,000 | 33,400 | — | 1,000 | 200 | 1,200 | 1,200 | 8,600 |

- 갈래 1 은 전체 수명주기(110교환)다 — c0 고장(0x27) → c1 재고장 확정(0xAF) → c2 통과
  (0xAC) → c3~c5 에이징 1~3 → c5 재고장(에이징 0·발생 3) → c6 재고장(발생 4·스냅샷
  불변) → c7~c12 통과 6회 → c13 시작에서 에이징 아웃 → c14·c15 P0300 확정 → c16
  소거 → c17 재무장 → c18 NVM 재기동 뒤 확정 → c19 재기동 유지·소거 → c20 소거.
  고장 8 · 통과 9 · 스냅샷 3 · 승격 3 · 에이징 아웃 1 · 소거 3 · NVM 소거 24회.
- 갈래 2 는 소거·재무장(55교환, 10 사이클)이다 — 확정 → 2600 ms 소거 → 재고장 →
  재확정 → 6100 ms 에이징 1 → 7600 ms 소거 → P0300 보류(0xAC·발생 1)로 끝난다.
- 갈래 3 은 조회 전용·NRC 경계(35교환)다 — 빈 저장소 조회, 레코드 2(0x31), 모르는
  DTC(0x31), 서브펑션 0x07(0x12), 짧은 요청 2종(0x13), 미지원 서비스 0x22(0x11), 잘못된
  소거 그룹(0x31), 짧은 소거(0x13), 정상 소거(0x54)를 정상 경로로 확인한다.

### 결함 시나리오 13종 × 200회 + 의도된 한계 1종 × 200회

| 시나리오 | 탐지 | 격리·복구 | 도메인 | 첫 탐지 ms | 복구 ms | 복구 시각 | 사유 건수/시행 | 대조 오탐 |
|---|---:|---|---|---:|---:|---:|---:|---:|
| pending_to_confirmed_promotion_missing | 200/200 | 200·200 | STATUS | 1100 | 300 | 6300 | 32 | 0/200 |
| status_bitmask_filter_error | 200/200 | 200·200 | STATUS | 1310 | 300 | 2610 | 3 | 0/200 |
| status_byte_reported_wrong | 200/200 | 200·200 | STATUS | 1300 | 300 | 2610 | 4 | 0/200 |
| snapshot_overwrite | 200/200 | 200·200 | SNAPSHOT | 1100 | 670 | 13000 | 73 | 0/200 |
| snapshot_missing | 200/200 | 200·200 | SNAPSHOT | 100 | 670 | 13000 | 79 | 0/200 |
| snapshot_record_number_error | 200/200 | 200·200 | SNAPSHOT | 320 | 300 | 2620 | 3 | 0/200 |
| extdata_occurrence_counter_mismatch | 200/200 | 200·200 | EXTDATA | 1330 | 670 | 3000 | 2 | 0/200 |
| extdata_aging_counter_stale | 200/200 | 200·200 | EXTDATA | 3330 | 670 | 4000 | 1 | 0/200 |
| aging_counter_not_incremented | 200/200 | 200·200 | AGING | 3000 | 300 | 5300 | 13 | 0/200 |
| aging_counter_early_delete | 200/200 | 200·200 | AGING | 4000 | 670 | 13000 | 31 | 0/200 |
| aging_reset_missing_on_refailure | 200/200 | 200·200 | AGING | 5100 | 300 | 6300 | 7 | 0/200 |
| clear_residual_data | 200/200 | 200·200 | CLEAR | 19600 | 300 | 20640 | 12 | 0/200 |
| power_cycle_nvm_loss | 200/200 | 200·200 | NVM | 19000 | 1000 | 20000 | 1 | 0/200 |
| nvm_erase_wear_unobservable (한계) | **0/200** | 200·200 | — | — | — | — | 0 | 0/200 |

- 탐지 13종 × 200회 = **2,600/2,600(100.0 %, Wilson 95 % 하한 99.8525 %)** · 격리
  2,600 · 복구 2,600 · 같은 시드 대조 오탐 **0/2,800**(Wilson 상한 0.1370 %) · 한계
  1종 **0/200**(Wilson 95 % 상한 1.8845 %).
- 첫 탐지 ms 는 `fault_start_ms` 기준 상대 값이다(창 0 시작인 10종은 시각과 같다).
  `fault_start_ms` 가 0 이 아닌 3종은 5100−5050=50 · 19600−19550=50 · 19000−18950=50.
- `pending_to_confirmed_promotion_missing`: c1 1100 ms 재고장(보류 유지)에서 확정
  비트가 서지 않아 미승격을 기록하고, 미확정 보류 DTC 가 고장 없는 사이클을 마치며
  생기는 후속 차이(pending·aging)는 같은 DTC 의 승격 분기로 묶어 다른 사유로 세지
  않는다. 5100 ms 재고장 → 6100 ms 재고장에서 정상 승격이 이뤄져 기준과 같아지며
  6300 ms 에 복구된다(사유 32건: c1~c6 매 점검).
- `status_bitmask_filter_error` / `status_byte_reported_wrong`: 확정 뒤 첫 조회(1310 ·
  1300 ms)에서 각각 마스크 0x08 선택 빈 목록 · 상태 0xA7(0xAF−0x08)로 걸린다. 내부
  상태는 정상이라 두 번째 사이클 조회 뒤 300 ms 래치 창이 지나 2610 ms 에 복구된다.
- `snapshot_overwrite` / `snapshot_missing`: 1100 ms 덮어쓰기(문맥 A→B) · 100 ms 첫
  고장부터 스냅샷 부재로 걸리고, 매 조회·시험에서 반복 기록되다 16600 ms 0x14 소거가
  기준과 ECU 스냅샷을 함께 비워 13000 ms 판정 시각(마지막 기록 12330+670)에 복구된다.
- `extdata_occurrence_counter_mismatch` / `extdata_aging_counter_stale`: 응답 필드만
  조작하므로 내부 상태는 정상이다. 1330 ms(발생 2 대신 1) · 3330 ms(에이징 1 대신 0)에
  걸리고 다음 점검(3000 · 4000 ms)에서 복구된다.
- `aging_counter_not_incremented`: 3000 ms c3 시작에서 기준 에이징 1 대신 0 을 기록하고
  5000 ms c5 시작(기준 3 · ECU 1)에서 한 번 더 걸린 뒤 5100 ms 재고장이 양쪽을 0 으로
  되돌려 5300 ms 에 복구된다(사유 13건).
- `aging_counter_early_delete`: 4000 ms c4 시작에서 임계 2 로 P0101 이 삭제돼 조기
  삭제를 기록한다. 분기가 유지되는 동안은 후속 재등장을 다른 사유로 세지 않고, 13000 ms
  기준도 임계 6 에 닿아 함께 삭제되며 복구된다(사유 31건).
- `aging_reset_missing_on_refailure`: 5100 ms 재고장이 에이징을 0 으로 되돌리지 않아
  남은 3 을 기록하고, 6100 ms 재고장이 정상 초기화를 하며 6300 ms 에 복구된다.
- `clear_residual_data`: 19600 ms 0x14 가 상태만 비우고 P0300 스냅샷·확장 데이터를
  남긴다. 19700 ms 조회 · 20000 ms 재기동 · 20300 ms 조회에서 잔여를 기록하고 20600 ms
  정상 소거가 레코드를 지워 20640 ms 에 복구된다(사유 12건).
- `power_cycle_nvm_loss`: 19000 ms 재기동이 확정 P0300 저장분을 복원하지 않아 1건이
  걸리고 감독관 기준을 재기동 상태로 맞춘다. 20000 ms 다음 재기동이 저장분을 정상
  복원하며 복구된다.
- `nvm_erase_wear_unobservable`: 24회 커밋에 소거 96회(예산 60 초과)지만 조회·상태·
  스냅샷·에이징 응답이 모두 정상 규칙과 같아 이벤트 0건·탐지 0/200 이다.
- 합계: 결함 이벤트 52,200 · 확정 승격 8,600 · 에이징 아웃 3,000 · 스냅샷 8,600 ·
  소거 8,400 · 점화 58,800 · NVM 소거 81,600(한계 시나리오 19,200 포함) · 교환 308,000.

## 고정 벡터

- 스냅샷 코덱(7바이트): A `00 2E E0 3E 58 37 78`(12000 km · 62 km/h · 88 °C ·
  14200 mV) · B `00 2F 12 5F 65 33 2C` · C `00 30 0C 28 5C 36 4C` · 디코드 왕복 일치.
- 상태 바이트 6상태: 신규 고장 보류 `27` · 보류 사이클 시작 `64` · 보류 통과 `24` ·
  확정 고장 `AF` · 확정 사이클 시작 `EC` · 확정 통과 `AC` · 소거 뒤 `00`.
- 수명주기 17단계(c0_fail_A … c13_boot): c1_fail_B_promote `AF`·발생 2·FDC 80·스냅샷
  A 유지, c3_boot_aging1 `EC`·에이징 1, c5_fail_C_reset `AF`·발생 3·에이징 0,
  c6_fail_D `AF`·발생 4·FDC 80, c12_boot 에이징 5 유지(`EC`·에이징 5·발생 4),
  c13_boot 소거(에이징 6 → 아웃) `00`.
- 조회 요청-응답 표 21행(확정 P0101 · 발생 2 · FDC 80 · 마지막 고장 사이클 1):
  `19 01 08` → `59 01 FF 00 01` · `19 02 08` → `59 02 FF 01 01 00 AF` · `19 04 01 01 00
  01` → `59 04 01 01 00 AF 01 00 2E E0 3E 58 37 78` · `19 06 01 01 00 01` → `59 06 01
  01 00 AF 01 02 00 50 01` · 레코드 2/모르는 DTC → `7F 19 31` · `19 07` → `7F 19 12` ·
  짧은 요청 → `7F 19 13` · `22 F1 90` → `7F 22 11` · `14 12 34 56` → `7F 14 31` ·
  `14 FF FF` → `7F 14 13` · `14 FF FF FF` → `54` · 소거 뒤 `19 02 FF` → `59 02 FF` ·
  소거 뒤 `19 04 …` → `7F 19 31`.
- NVM 마모: 정상 커밋 24 · 소거 24 ≤ 예산 60 · 한계 시나리오 커밋 24 · 소거 96 > 60.
- 합성 결함 코드: `pending_not_promoted_to_confirmed` `E611` · `status_bitmask_error`
  `E612` · `status_byte_mismatch` `E613` · `snapshot_overwrite` `E621` ·
  `snapshot_missing` `E622` · `snapshot_wrong_record` `E623` ·
  `occurrence_counter_mismatch` `E631` · `extdata_aging_mismatch` `E632` ·
  `aging_counter_not_incremented` `E641` · `aging_early_delete` `E642` ·
  `aging_reset_missing` `E643` · `clear_residual_data` `E651` · `power_cycle_nvm_loss`
  `E661`.
- Wilson 95 %: 0/600 `[0.0, 0.6362]` · 0/200 `[0.0, 1.8845]` · 200/200
  `[98.1155, 100.0]` · 180/200 `[85.0594, 93.433]` · 0/2800 `[0.0, 0.137]`.
- 대표 시행(시드 20261299824220) 추적 184이벤트(교환 110 · 시험 17 · 점화 21 · 전이 4 ·
  결함 32): 1100 ms `fail P0101` 직후 `pending_not_promoted_to_confirmed` → 13000 ms
  `ageout:P0101` → 16600/19600/20600 ms `clear_all`. 첫 교환 `19 02 FF -> 59 02 FF 01 01
  00 27` · 마지막 교환 `19 01 08 -> 59 01 FF 00 00`. 두 번 실행한 다이제스트 일치
  `d79992a025a41546141bf87e9f8c71c7aa04aa90a3570a50f1b0b0f9871eb0a0`.

## 핵심 교훈

① **스냅샷은 첫 고장의 문맥이어야 한다** — 두 번째 고장에서 덮어쓰면 1100 ms 에
`snapshot_overwrite`, 아예 저장하지 않으면 100 ms 에 `snapshot_missing` 이다. 스냅샷은
0x14 소거가 함께 비워질 때까지 기준과 어긋나므로 복구가 늦다(13000 ms 판정). 레코드
번호 하나 바뀐 응답(`snapshot_wrong_record`, 320 ms)은 같은 SNAPSHOT 도메인이라도
훨씬 빨리 잡히고 2620 ms 에 복구된다.

② **같은 바이트를 두 겹으로 본다** — 0x19 0x02 의 선택(마스크 필터)과 상태 바이트
값은 서로 다른 계약이다. 마스크에서 확정 비트를 무시하면 1310 ms `status_bitmask_error`,
응답 상태 바이트에서 확정 비트만 지우면 1300 ms `status_byte_mismatch` 로 갈린다. 내부
레코드는 멀쩡하므로 다음 사이클 점검 뒤 바로 복구된다.

③ **확정 승격은 상태 기계의 분기다** — 보류였던 DTC 가 재고장에도 확정으로 서지 않으면
pending·aging 이 기준과 달라지기 시작하지만, 그것은 승격 누락의 후속 신호다. 감독관은
같은 DTC 의 승격 분기로 묶어 32건을 모두 `pending_not_promoted_to_confirmed` 하나로
셌고, 6100 ms 재고장에서 정상 승격이 이뤄지자 기준과 다시 같아졌다.

④ **에이징은 '구르는 값'과 '지우는 시점'을 따로 본다** — 고장 없던 사이클에 1 오르지
않으면 시작 시점(3000 ms)에 `aging_counter_not_incremented`, 재고장이 0 으로 되돌리지
않으면 고장 시점(5100 ms)에 `aging_reset_missing`, 임계 6 대신 2 에서 지우면 4000 ms
`aging_early_delete` 다. 세 결함 모두 재고장·임계 도달 같은 정상 전환 사건 뒤에 복구가
확인된다(5300 · 6300 · 13000 ms).

⑤ **확장 데이터는 보고 채널이다** — 발생 횟수(1330 ms)와 에이징 값(3330 ms) 결함은
내부 카운터를 건드리지 않고 0x19 0x06 응답 필드만 바꾼다. 감독관이 내부 상태와 응답을
따로 대조하기 때문에 EXTDATA 도메인으로만 격리되고 복구도 바로 다음 점검(3000 · 4000
ms)이다.

⑥ **소거와 재기동은 상태를 지우는 두 문이다** — 0x14 가 상태만 비우고 스냅샷·확장
데이터를 남기면 `clear_residual_data`(19600 ms), 재기동이 NVM 저장분을 복원하지 않으면
`power_cycle_nvm_loss`(19000 ms)다. 둘 다 시간이 지나면 저절로 같아지는 종류가 아니라
다음 정상 소거(20600 ms) · 다음 정상 재기동(20000 ms)이라는 사건이 있어야 복구된다.

⑦ **상태 불변식 감독관은 NVM 마모를 못 본다** — 커밋마다 소거를 4배 해 96회로 예산
60 을 넘겨도 조회 응답·상태·스냅샷·에이징이 모두 정상 규칙을 따르면 이벤트 0건이다
(한계 0/200). 마모는 응답이 아니라 누적 예산·수명 통계의 몫이다.

한계: 실제 차량·ECU·진단 스택·NVM 플래시가 아니라 표준 라이브러리 합성 시뮬레이션이다.
서비스는 0x19 4개 서브펑션과 0x14 하나, DTC 2종, 스냅샷 7바이트·확장 데이터 4바이트
1레코드, 에이징 임계 6, NVM 커밋은 점화 꺼짐·소거 시 1회로 단순화했으며 ISO-TP·CAN
프레임·P2/P2*·DTC 별 에이징 주기·영구 DTC(0x09)·0x19 0x0A·스냅샷 다중 레코드·실제
플래시 시뮬레이션은 넣지 않았다. 감독관은 시험 결과와 ECU 내부 상태 스냅샷을 참고하므로
버스 위 트래픽만으로 상태를 추론하는 외부 모니터는 다루지 않았다. 다중 결함 동시 주입·
랜덤 퍼징·적대적 NVM 손상은 넣지 않았다. `nvm_erase_wear_unobservable` 는 의도한
한계(0/200)다. 다음 편 후보: UDS 재프로그래밍(0x34/0x36/0x37) 흐름 제어와 메모리
주소 검증, 진단 방화벽과 세션별 서비스 허용 목록, 0x2F IO 제어·0x31 루틴 제어의 보안
레벨 매트릭스, DEM 영구 DTC(0x09)와 에이징 주기 백업.

```bash
python3 experiments/vehicle_sw/uds_dtc_aging/dtc_aging_sim.py \
    --json reports/vehicle-sw-dtcaging16/run.json   # ~11.0 s
python3 experiments/vehicle_sw/uds_dtc_aging/gate_dtcaging16.py \
    --from-json reports/vehicle-sw-dtcaging16/run.json \
    --gate-json reports/vehicle-sw-dtcaging16/gate.json \
    --txt reports/vehicle-sw-dtcaging16/gate-run.txt   # 796/796 PASS (model 131 · normal 77 · scenario 420 · contract 142 · replay 26)
python3 -m pytest tests/unit/test_uds_dtc_aging.py -q            # 90 passed
```
