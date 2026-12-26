# DEM 영구 DTC·에이징 주기 백업·리셋 내구성 결함 주입 (차량 SW QA #21)

차량 SW QA 시리즈의 스물한 번째 편. 실제 차량·ECU·DEM·NVM 플래시·상용
진단기 없이 **표준 라이브러리만으로** UDS(ISO 14229 스타일 합성 규칙)
ReadDTCInformation(0x19 0x01·0x02·0x04·0x06·0x09·0x0A·0x15)과
ClearDiagnosticInformation(0x14)을 처리하는 가상 DEM 한 대를 만들고,
영구 DTC(Permanent DTC) 승격·에이징 카운터·이중 뱅크 NVM 백업(CRC-16)·
리셋 내구성의 결함 13종과 의도된 한계 1종을 주입했다.

가상 DEM 은 지원 DTC 5종(P0101 · P0300 · P0420 · P0562 · P0171)에 8비트
상태 바이트(합성 영구 비트 0x80 포함)를 두고, 확정(confirmedDTC) 상태로
동작 사이클이 끝나면 영구 비트를 세워 영구 슬롯(3개)에 배정한다. 워밍업
최소 상승 22 °C · 최소 가동 1,800 ms · 최소 주행 800 m 를 모두 채운
워밍업 사이클에서 그 사이클 시험이 완료·통과된 확정·영구 DTC 의 에이징
카운터를 1 올리고, 임계 3 에서 해제(heal)한다. 재발하면 카운터를 0 으로
되돌리고, 보류(pendingDTC)만 있는 DTC 는 에이징하지 않는다. 에이징
카운터는 NVM 이중 뱅크에 gen·aging·CRC-16 레코드로 번갈아 커밋되고,
부팅 때 CRC 가 맞는 유효 뱅크 중 가장 높은 세대를 고른다. 감독관은 8개
도메인(PROMOTION · CLEAR · AGING · CYCLE · NVM · RECORD · SLOT · READ)의
불변식을 감시한다. 고정 시드(SplitMix64 · 20261244)로 정상 흐름
3갈래 × 200회, 결함 시나리오 13종 × 200회 + 의도된 한계 1종 × 200회 +
같은 시드 정상 대조 200회/종을 측정했다. 개인 학습 목적의 합성
시뮬레이션이며 상태 비트 규칙·임계·시간 상수·결함 코드는 모두 합성 값이다.

## 구성

| 경로 | 역할 |
|---|---|
| `dem_model.py` | DTC 5종 정의 · 상태 비트 8종 · 요청 인코더 · `WarmStats`(자격 판정) · `Bank`/`bank_crc`(CRC-16/CCITT-FALSE) · `snapshot_for` · `DemEcu`(승격 · 에이징 · 해제 · 이중 뱅크 커밋 · 리셋 재적재 · 0x19 7서브펑션 · 0x14 · 0x11 · 0x22 DID 0xF1F2 · NRC 5종 · 합성 결함 스위치 14종) · `classify_mismatch` · `ControlMonitor`(도메인 8 · 래치 · 사유 13 + 센티널) · 합성 결함 코드 EB11~EBFF |
| `dem_sim.py` | 스케줄 `build_schedule`(19,440 ms · 14구간 · 243스텝 · 요청 75) · 시나리오 14종 스펙 · 락스텝 타임라인 `_run_timeline`(기준·결함 ECU 비교 · 결함 창 종료 뒤 첫 재기동/리셋에서 상태 수렴) · 정상 3갈래 · 대조 `run_control` · 요약 · 벡터 `build_vectors` · `run_experiment()` |
| `gate_dem21.py` | 수치 계약 1,502개 검사 게이트 — `reports/vehicle-sw-dem21/run.json` · `gate.json` · `gate-run.txt` |

## 합성 DEM 규칙

- **서비스 6종**: 0x10 세션 · 0x11 리셋 · 0x14 소거 · 0x19 조회 · 0x22 읽기
  · 0x3E 테스터 존재. 세션은 default(0x01) · extended(0x03), 0x22 DID 는
  0xF1F2(영구 개수 · 남은 슬롯 · 활성 세대 · 영구 에이징 합) 하나다.
- **0x19 서브펑션 7종**: `0x01` 상태 마스크별 개수 · `0x02` 상태 마스크별
  목록 · `0x04` 스냅샷(5바이트: 냉각수 · RPM 2B · 속도 · 부하) · `0x06`
  확장 데이터(발생 · 에이징 · 워밍업 횟수 · 활성 백업 세대) · `0x09` 심각도
  · `0x0A` 지원 DTC 전체 상태 · `0x15` 영구 DTC 목록. NRC 는 11 · 12 · 13
  · 31 · 7F 다섯이다(로그 0x22 F190 → 7F 22 31, 0x14 000000 → 7F 14 31).
- **상태 바이트 8비트**: `0x01` testFailed · `0x02` testFailedThisOperationCycle
  · `0x04` pendingDTC · `0x08` confirmedDTC · `0x10` testNotCompletedSinceLastClear
  · `0x20` testFailedSinceLastClear · `0x40` testNotCompletedThisOperationCycle
  · `0x80` permanentDTC(합성 비트 — ISO 의 warningIndicatorRequested 자리).
  초기값 `0x50`, 첫 실패 `0x27`, 다음 사이클 시작 `0x64`, 확정 `0x2F`,
  승격 `0xAF`, 사이클 시작 `0xEC`, 통과 `0xAC`, 소거 뒤 영구 `0x80`.
- **확정 → 영구 승격**: `power_off` 에서 confirmedDTC 가 선 DTC 는 영구
  비트를 세우고 슬롯을 받는다. 슬롯 3개가 차 있으면 **기존 영구 DTC 를
  퇴거하지 않고 승격을 보류**한다(다음 사이클에도 confirmed 유지).
- **에이징**: `warm` 자극이 상승 ≥ 22 °C · 가동 ≥ 1,800 ms · 주행 ≥ 800 m 를
  모두 채우고, 그 사이클 시험이 완료·통과(TNCTOC 0x40 없음 · TF 0x01 없음)
  한 확정·영구 DTC 만 카운터를 1 올린다. 임계 3 에서 해제: 상태를 초기값
  0x50 으로, 발생·스냅샷·에이징을 0 으로, 영구 슬롯 반환. 실패하면 카운터를
  0 으로 되돌리고 뱅크에도 0 을 커밋한다. 보류만 있는 DTC 는 세지 않는다.
- **이중 뱅크 NVM**: 뱅크 레코드는 `gen 1B + aging 1B + CRC-16`(dtc 3B + gen
  + aging = 5바이트, 다항식 0x1021 · 초기 0xFFFF). 커밋은 유효 최고 세대의
  반대편 뱅크에 `gen+1` 로 쓰고, 부팅(`0x11 01`) 재적재는 CRC 가 맞는 뱅크
  중 가장 높은 세대를 고른다. 유효 뱅크가 없으면 aging 0. 상태·발생·
  스냅샷·영구 순서는 별도 NVM 이미지로 커밋된다.
- **0x14 0xFFFFFF**: 영구 DTC 는 유지(상태 0x80 · 에이징 보존 · 발생 0 ·
  스냅샷 삭제), 그 밖의 DTC 는 초기화한다. 스냅샷을 읽으면 `7F 19 31`.
- **커밋 마모**: 커밋 1회(상태 커밋 또는 뱅크 커밋)마다 마모 1. 합성 예산은
  160 이며 응답·상태에 드러나지 않는다.

## 스케줄 19,440 ms · 14구간 · 243스텝 · 요청 75

| 구간 | 시간 ms | 내용 |
|---|---:|---|
| `nominal_promotion` | 0~3,200 | P0101 실패(보류 0x27)·통과·확정(0x2F)·승격(0xAF→0xEC)·0x14 경계(0x80)·워밍업 통과로 에이징 1→2, 미달 워밍업(상승 10 °C) 1회 삽입, 세 번째 워밍업에서 해제 |
| `clear_boundary` | 3,200~4,640 | P0101 재승격 → 0x14 뒤에도 영구 유지 → 0x11 01 리셋 뒤에도 유지·에이징 0 |
| `warmup_qualification` | 4,640~6,800 | P0300 승격 → 미달 워밍업 3종(상승만 · 가동만 · 셋 다 미달) → 통과 워밍업 1회(에이징 1) |
| `reset_commit_durability` | 6,800~8,320 | P0420 승격 → 워밍업 통과(에이징 1 커밋) → 0x11 01 리셋 → 재적재 에이징 1 유지 |
| `backup_crc_recovery` | 8,320~9,600 | P0101 에이징 1→2 → 활성 뱅크 손상(aging XOR 0x5A) → 리셋 → 유효 백업(에이징 1) 복구 |
| `stale_backup` | 9,600~10,400 | P0420 에이징 1→2 → 리셋 → 최고 세대(2) 재적재 |
| `promotion_missing` | 10,400~12,160 | P0300 해제로 슬롯 1개 비움(에이징 1→2→3) → P0171 확정·승격(0xAF→0xEC) |
| `pending_early_aging` | 12,160~14,000 | P0562 보류 → 실패 없는 워밍업 통과 사이클 3회(보류 해제 또는 0x19 0x06 에이징) |
| `snapshot_status_mismatch` | 14,000~14,560 | P0171 통과(0xAC) → 0x19 0x06 · 0x19 0x04 · 0x19 0x09 · 0x19 0x15 |
| `recurrence` | 14,560~15,520 | P0101 에이징 1→2 → 재발(에이징 0 · 발생 3) → 통과 워밍업(에이징 1) |
| `slot_eviction` | 15,520~16,560 | 슬롯 3개 포화([P0101, P0420, P0171]) → P0300 확정 → 승격 시도(보류) |
| `read_list_missing` | 16,560~16,960 | 0x19 0x15 영구 목록 [P0101, P0420, P0171] |
| `reset_durability` | 16,960~18,320 | P0101 해제(에이징 1→2→3)로 슬롯 1개 → 보류 P0300 승격 → 0x11 01 리셋 |
| `warm_counter_double` | 18,320~19,440 | P0171 통과 → 워밍업 통과 2회(에이징 1→2, 두 번째에서 해제) |

- 요청 간격 80 ms · 이상 래치 300 ms. 시행당 요청 75(조회 68 — 0x19 0x06 31
  · 0x19 0x15 20 · 0x19 0x0A 9 · 0x19 0x09 4 · 0x19 0x04 3 · 0x19 0x02 1
  · 0x14 2 · 0x11 5) · 긍정 74 · 부정 1(NRC 0x31) · 워밍업 자극 23 · 시험
  결과 41 · 전원 전이 103(power_on 54 · power_off 49) · NVM 손상 1 ·
  해제 3 · 승격 6(보류 5) · 커밋 112(마모 112) · 감독관 점검 243.

## 시나리오 14종 (합성 값)

결함 스위치는 시나리오별 `fault_start_ms`~`fault_end_ms` 창에서 켜진다.
첫 결함 스텝 80 ms 전에 창이 열리고 마지막 결함 스텝 뒤 10 ms 에 닫힌다.

| 시나리오 | 결함 주입 (창 ms) | 기대 감독 사유 (도메인) | 첫 탐지 ms | 복구 시각 ms |
|---|---|---|---:|---:|
| `clear_removes_permanent_dtc` | 3760~3850 0x14 소거가 영구 DTC 도 삭제 | clear_removes_permanent_dtc (CLEAR) | 3840 | 4460 |
| `warmup_insufficient_clears_permanent` | 5280~6170 미달 워밍업 3종을 에이징으로 계산 | warmup_insufficient_clears_permanent (CYCLE) | 5360 | 6620 |
| `warmup_counter_double_increment` | 18400~18890 한 워밍업에 에이징 2회 증가 | warmup_counter_double_increment (CYCLE) | 18480 | 19420 |
| `nvm_commit_lost_on_reset` | 7440~7690 워밍업 커밋을 NVM 에 쓰지 않고 리셋 | nvm_commit_lost_on_reset (NVM) | 7600 | 7980 |
| `backup_crc_recovery_failed` | 8880~8970 손상 뱅크의 CRC 를 무시하고 재적재 | backup_crc_recovery_failed (NVM) | 8960 | 9260 |
| `aging_backup_stale_restored` | 9760~9850 부팅 때 가장 오래된 유효 뱅크 선택 | aging_backup_stale_restored (NVM) | 9840 | 10140 |
| `confirmed_permanent_promotion_missing` | 11360~11450 확정 DTC 의 영구 승격 누락 | confirmed_permanent_promotion_missing (PROMOTION) | 11440 | 11740 |
| `pending_early_aging` | 12560~13450 보류 DTC 도 워밍업 통과 때 에이징·3회에 해제 | pending_early_aging (AGING) | 12640 | 13980 |
| `snapshot_status_bit_mismatch` | 14080~14250 0x19 0x06·0x04 상태 바이트에서 0x80 누락 | snapshot_status_bit_mismatch (RECORD) | 14160 | 14540 |
| `aging_not_reset_on_recurrence` | 14720~14810 재발 때 에이징 카운터 유지 | aging_not_reset_on_recurrence (AGING) | 14800 | 15340 |
| `permanent_slot_eviction` | 15840~15930 슬롯 포화 시 가장 오래된 영구 DTC 퇴거 | permanent_slot_eviction (SLOT) | 15920 | 16220 |
| `permanent_lost_after_reset` | 17520~17930 승격 영구 비트를 NVM 에 커밋하지 않음 | permanent_lost_after_reset (NVM) | 17920 | 18220 |
| `permanent_read_list_missing` | 16560~16650 0x19 0x15 영구 목록 첫 항목 누락 | permanent_read_list_missing (READ) | 16640 | 16940 |
| `nvm_write_wear_unobservable` (한계) | 0~19441 커밋마다 마모 4배(448 > 예산 160) | 탐지 없음 — 0/200 | — | — |

- 같은 시드 정상 대조(결함 끔) 200회/종 — 탐지 사유 0건·오탐 0.
- 격리 불변식: 기대 도메인 밖 결함 사유 0 — 13종 모두 영향 도메인 1개.
- 첫 탐지 시각·복구 시각은 고정 스크립트라 200회 모두 같은 값이다. 첫 탐지
  지연(창 시작 기준)은 12종이 80 ms, `nvm_commit_lost_on_reset` 160 ms(앞선
  0x19 0x06 응답의 활성 백업 세대 바이트 5 대 4), `permanent_lost_after_reset`
  400 ms(리셋 직전까지 RAM 상태가 같아 리셋 재적재에서야 드러남)다.
- 복구 시각 = 마지막 결함 이벤트 + 300 ms 래치 창과 수렴 관측 중 늦은 쪽.
  결함 창이 닫힌 뒤 첫 `power_on`/`0x11 01` 에서 결함 ECU 가 기준 ECU 상태로
  수렴한다.

## 감독관 — 도메인 8 · 사유 13종 + 미분류 센티널 1종

감독관은 기준 ECU(결함 스위치 없음)와 결함 ECU 를 같은 이벤트 스트림으로
나란히 돌려 관측 상태(상태 · 발생 · 에이징 · 워밍업 횟수 · 스냅샷 · 영구
순서)와 응답 바이트를 대조한다. 처음 불일치가 난 관측에서 사유를 한 번
분류해 `active_reason` 으로 고정하고, 두 ECU 상태가 수렴하는 관측이 나오면
래치를 푼다. 결함 창이 닫힌 뒤 첫 `power_on`/리셋에서 결함 ECU 가 기준
상태로 수렴하므로 그 관측이 복구가 된다.

| 사유 (도메인) | 어기면 | 코드 |
|---|---|---|
| `clear_removes_permanent_dtc` (CLEAR) | 0x14 소거가 영구 DTC 삭제 | EB11 |
| `warmup_insufficient_clears_permanent` (CYCLE) | 미달 워밍업 사이클 계산 | EB12 |
| `warmup_counter_double_increment` (CYCLE) | 한 워밍업 사이클에 2회 증가 | EB13 |
| `nvm_commit_lost_on_reset` (NVM) | 커밋 전 리셋으로 에이징 유실 | EB14 |
| `backup_crc_recovery_failed` (NVM) | CRC 손상 뱅크를 걸러내지 못함 | EB15 |
| `aging_backup_stale_restored` (NVM) | 부팅 때 가장 오래된 뱅크 선택 | EB16 |
| `confirmed_permanent_promotion_missing` (PROMOTION) | 확정 DTC 영구 승격 누락 | EB17 |
| `pending_early_aging` (AGING) | 보류 DTC 조기 에이징 | EB18 |
| `snapshot_status_bit_mismatch` (RECORD) | 레코드 응답 상태 바이트 불일치 | EB19 |
| `aging_not_reset_on_recurrence` (AGING) | 재발 때 에이징 미초기화 | EB1A |
| `permanent_slot_eviction` (SLOT) | 슬롯 포화 시 최고참 퇴거 | EB1B |
| `permanent_lost_after_reset` (NVM) | 영구 비트 NVM 미커밋으로 리셋 유실 | EB1C |
| `permanent_read_list_missing` (READ) | 0x19 0x15 목록 첫 항목 누락 | EB1D |
| `unclassified_mismatch` (미분류) | 분류되지 않은 불일치(미발생 센티널) | EBFF |

- 불일치 분류는 마지막 상태 이벤트(`clear` · `reset` · `promote` · `warm` ·
  `fail` · `power_off`)와 응답 바이트 차이를 함께 본다. NVM 계열 셋은 리셋
  재적재 뒤 뱅크 상태로 갈린다 — 손상된 최고 세대 뱅크를 그대로 쓰면
  `backup_crc_recovery_failed`, 유효 최고 세대가 기준과 같은데 값만 다르면
  `aging_backup_stale_restored`, 최고 유효 세대 자체가 낮으면
  `nvm_commit_lost_on_reset`. `nvm_commit_lost_on_reset` 은 리셋 전에도 0x19
  0x06 의 활성 백업 세대 바이트가 기준(5)과 결함(4)으로 달라 먼저 드러난다.
- 의도된 한계 `nvm_write_wear_unobservable` 은 커밋마다 마모를 4배로 세어
  시행당 448 > 예산 160 이지만, 응답·상태가 기준과 모두 같아 이벤트
  0건이다(기준 마모 112 는 예산 이하).

## 고정 벡터

- 정책: 서비스 `{0x10, 0x11, 0x14, 0x19, 0x22, 0x3E}` · 0x19 서브펑션
  `{0x01, 0x02, 0x04, 0x06, 0x09, 0x0A, 0x15}` · DTC `P0101 010100 (0x20/0x1A)`
  · `P0300 030000 (0x40/0x1B)` · `P0420 042000 (0x20/0x21)` · `P0562 056200
  (0x20/0x28)` · `P0171 017100 (0x20/0x1A)` · 에이징 임계 3 · 영구 슬롯 3 ·
  워밍업 22 °C / 1,800 ms / 800 m · NVM 예산 160 · 마모 배수 4 · 요청
  간격 80 ms · 래치 300 ms.
- 시드·CRC(시행 시드 20261244): `seed_for 0 AD195A348D30BF8B` · `1
  D0E5E6FA49AF09E2` · CRC-16 빈 입력 `FFFF` · `bank_crc(P0101,0,0) CDE9` ·
  `(P0101,1,1) EEF9` · `(P0101,2,0x5A) 5034`.
- 스냅샷 5바이트: P0101 `5709F63923` · P0300 `5D0B2C382B` · P0420 `56099D3729`
  · P0562 `5D0B752E2A` · P0171 `5B09D12F21`.
- 고정 응답(수명주기 프로브): `19 0A → 59 0A FF 010100 50 … 017100 50` ·
  실패 `→ 01 01 00 27` · 확장 `19 06 010100 01 → 59 06 010100 27 01 01 00
  00 01` · 스냅샷 `→ 59 04 010100 27 01 5709F63923` · 사이클 시작 `0x64` ·
  확정 `0x2F` · 승격 `19 15 → 59 15 FF 010100 AF` · DID `22 F1F2 → 62 F1 F2
  01 02 02 00` · 사이클 시작 `0xEC` · 소거 `14 FFFFFF → 54` · 소거 뒤
  `19 15 → 59 15 FF 010100 80` · 소거 뒤 스냅샷 `7F 19 31` · 소거 뒤 확장
  `59 06 010100 80 01 00 00 00 02` · 워밍업 1 `59 06 010100 80 01 00 01 01
  03` · 미달 워밍업 변화 없음 · 워밍업 2 `59 06 010100 80 01 00 02 02 04` ·
  해제 뒤 `19 15 → 59 15 FF`.
- NRC 프로브: `19 07 → 7F 19 12` · `19 06 010100 → 7F 19 13` · `19 09
  090909 → 7F 19 31` · `22 F1 90 → 7F 22 31` · `2E F1 90 00 → 7F 2E 11` ·
  `14 000000 → 7F 14 31` · `11 02 → 7F 11 12` · `19 06 010100 02 → 7F 19 31`
  · `10 02 → 7F 10 12` · `3E 01 → 7F 3E 12` · `14 FFFF → 7F 14 13`.
- 표식 프로브 41행(요청 → 응답)을 게이트 계약에 고정했다.
- Wilson 95 % 구간: 0/600 [0.0, 0.6362] · 0/200 [0.0, 1.8845] · 200/200
  [98.1155, 100.0] · 180/200 [85.0594, 93.433] · 0/2800 [0.0, 0.137] ·
  0/2600 [0.0, 0.1475] · 2600/2600 [99.8525, 100.0].

## 실측 (2026-12-27 · Linux x86_64 · 4 vCPU · CPython 3.12.16 · 고정 시드 20261244 · 약 43초)

| 갈래 | 무엇을 쟀나 | 실측 |
|---|---|---|
| 정상 3갈래 × 200회 | 오탐·여유 | 전체 수명주기(14구간) 15,000교환 · 소거·리셋 경계(2구간) 5,200 · 워밍업·백업·에이징(6구간) 4,800 → **0/600 (0.0 %, Wilson 95 % 상한 0.6362 %)** · 교환 25,000 · 조회 22,400 · 긍정 24,600 · 부정 400(NRC 0x31) · 해제 800 · 승격 2,000(보류 1,000) · 리셋 1,800 · 소거 800 · 커밋 36,600 · 마모 36,600 · 이벤트 0 |
| CLEAR 1종 | 0x14 경계 | clear_removes_permanent_dtc 3840 ms(복구 4460 ms·사유 5건/시행) — 200/200 |
| CYCLE 2종 | 워밍업 자격·계수 | warmup_insufficient_clears_permanent 5360 ms(6620 ms·13건) · warmup_counter_double_increment 18480 ms(19420 ms·9건) — 200/200 |
| NVM 4종 | 커밋·CRC·세대·리셋 유실 | nvm_commit_lost_on_reset 7600 ms(7980 ms·2건) · backup_crc_recovery_failed 8960 ms(9260 ms) · aging_backup_stale_restored 9840 ms(10140 ms) · permanent_lost_after_reset 17920 ms(18220 ms) — 200/200 |
| PROMOTION 1종 | 확정→영구 승격 | confirmed_permanent_promotion_missing 11440 ms(11740 ms) — 200/200 |
| AGING 2종 | 보류 에이징·재발 초기화 | pending_early_aging 12640 ms(13980 ms·14건) · aging_not_reset_on_recurrence 14800 ms(15340 ms·4건) — 200/200 |
| RECORD 1종 | 스냅샷·확장 상태 비트 | snapshot_status_bit_mismatch 14160 ms(14540 ms·2건) — 200/200 |
| SLOT 1종 | 슬롯 포화 퇴거 | permanent_slot_eviction 15920 ms(16220 ms) — 200/200 |
| READ 1종 | 0x19 0x15 영구 목록 | permanent_read_list_missing 16640 ms(16940 ms) — 200/200 |
| 의도된 한계 | NVM 마모 4배 | nvm_write_wear_unobservable — 기준 112 · 결함 448 대 예산 160 · 사유 0 · 탐지 **0/200**(Wilson 상한 1.8845 %) |
| 합계 · 게이트 | 탐지·격리·복구·계약 | 탐지 13종 × 200회 = **2,600/2,600 (100.0 %, Wilson 하한 99.8525 %)** · 격리 2,800 · 복구 2,800 · 한계 0/200 · 대조 오탐 **0/2,800**(상한 0.137 %) · 교환 210,000 · 조회 190,400 · 부정 2,800 · 긍정 207,200 · 결함 이벤트 11,000 · 해제 8,400 · 승격 16,800 · 마모(기준/결함) 313,600/382,600 · **1,502/1,502 PASS**(model 312 · normal 79 · scenario 190 · contract 900 · replay 21) · 단위 테스트 138 · 대표 추적 94이벤트(14구간 · 요청 75 · 결함 5) · 재현 다이제스트 `69df55fc9e2faa55` 일치 |

핵심 교훈: ① **영구 DTC 의 적은 0x14 가 아니라 워밍업 사이클이다** — 0x14 는
영구 비트(0x80)를 남기고 스냅샷만 지운다(3840 ms). 미달 워밍업 세 종류
(상승 10 °C · 가동 1000 ms · 셋 다 미달)는 기준에서 에이징을 0 에 묶어
두지만, 이들을 세면 해제가 3사이클로 당겨진다(5360 ms). ② **승격은
사이클 끝에서 하고, 슬롯은 퇴거하지 않는다** — 확정(0x2F)은 같은 사이클
안에서 `0xAF` 로 승격되지 않고 `power_off` 에서 0xAF 가 된다. 슬롯 3개가
차면 네 번째 확정은 보류(0x6C)로 남고, 기준은 최고참을 지키는데 결함은
P0101 의 0x80 을 벗겨 P0300 을 끼워 넣는다(15920 ms · 0x19 0x15 목록이
[P0420, P0171, P0300] 으로 바뀐다). ③ **NVM 내구성은 세대와 CRC 로만
보인다** — 워밍업 커밋 전 리셋은 0x19 0x06 활성 세대 바이트(5 대 4)와 리셋
뒤 에이징(1 대 0)으로 드러나고(7600 ms), 활성 뱅크의 에이징을 `^0x5A` 로
뒤집으면 CRC 가 맞는 옛 뱅크(에이징 1)로 떨어져야 하는데 결함은 손상
뱅크(0x58)를 그대로 읽는다(8960 ms). 유효 뱅크가 둘일 때 가장 낮은 세대를
고르면 리셋 뒤 에이징이 2 대 1 로 어긋난다(9840 ms). ④ **리셋 내구성은
커밋 시점이 계약이다** — 승격된 영구 비트(0xAF)를 NVM 에 쓰지 않으면 리셋
직전까지 RAM 상태가 같아 보이지만 `0x11 01` 재적재에서 사라진다(17920 ms).
⑤ **재발은 카운터를 0 으로 되돌린다** — 에이징 1 에서 재발하면 기준은 0 으로
돌아가고 뱅크에도 0 이 커밋되는데, 결함은 1 을 유지해 다음 워밍업에서 3 에
닿아 일찍 해제한다(14800 ms). ⑥ **보류는 아직 확정이 아니다** — 보류만 있는
P0562 는 워밍업 통과 사이클에서 기준은 보류를 지우지만, 결함은 에이징을
시작해 3사이클 뒤 레코드를 초기화한다(12640 ms · 0x19 0x06 에이징 1). ⑦
**스냅샷·확장 데이터는 상태 바이트를 복사한다** — 0x19 0x06·0x04 응답의
상태 바이트에서 0x80 만 빠뜨려도 0x0A·0x09·0x15 가 모두 정상인데 감독관에
걸린다(14160 ms). ⑧ **마모는 응답 밖이다** — 커밋 마모를 4배로 세어 448 >
예산 160 이어도 응답·상태가 같으면 보이지 않는다(한계 0/200). 한계: 실제
차량·ECU·DEM·NVM 플래시가 아닌 표준 라이브러리 합성 시뮬레이션이고 DTC
5종·슬롯 3개·에이징 임계 3·워밍업 조건 3종·뱅크 2개·고정 스케줄 단일
테스터 흐름으로 단순화했으며 CAN 프레임·ISO-TP·P2/P2* 타이밍·실제 플래시
센서 셀·다중 ECU·램덤 퍼징은 넣지 않았다. 다음 편 후보: SecOC(CMAC) 키 수명,
시즌 3 중간 점검, 진단 세션 타임아웃(S3) 감독, DEM 이벤트 메모리 우선순위.

## 실행

```bash
python3 experiments/vehicle_sw/dem_permanent_dtc/dem_sim.py \
    --json reports/vehicle-sw-dem21/run.json   # ~43 s
python3 experiments/vehicle_sw/dem_permanent_dtc/gate_dem21.py \
    --from-json reports/vehicle-sw-dem21/run.json \
    --gate-json reports/vehicle-sw-dem21/gate.json \
    --txt reports/vehicle-sw-dem21/gate-run.txt   # 1502/1502 PASS
python3 -m pytest tests/unit/test_dem_permanent_dtc.py -q    # 138 passed
```
