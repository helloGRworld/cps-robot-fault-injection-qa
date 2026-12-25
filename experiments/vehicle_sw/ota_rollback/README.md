# 가상 차량 OTA/부트로더 A/B 슬롯·안티롤백·전원 차단 복구 검증과 결함 주입 (차량 SW QA #4)

차량 SW QA 시리즈의 네 번째 편. 실제 차량·ECU·하드웨어 HSM·상용 부트로더·ISO 24089
인증 없이 **표준 라이브러리만으로** OTA 이미지(헤더 + SHA-256 + 모의 HMAC-SHA256
서명), A/B 슬롯 플래시, 메타데이터 2뱅크(CRC-32), 부트로더 상태기(시험 부팅 →
부팅 커밋 또는 워치독·시험 한도 롤백, 안티롤백, SAFE_RECOVERY)를 만들고, 고정
시드로 정상 업데이트·커밋·롤백 시퀀스와 결함 12종을 돌려 탐지·복구율을 쟀다.
개인 학습 목적의 합성 시뮬레이션이며 서명 키는 공개된 모의 테스트 키(비밀 아님),
가상 시계 상수(ms)는 합성 값이다.

## 구성

| 경로 | 역할 |
|---|---|
| `bootloader.py` | 이미지 헤더·SHA-256·모의 HMAC-SHA256 서명, `verify_image`, 메타데이터 2뱅크 `MetadataStore`(CRC-32), `BootloaderDevice`(부팅·시험 부팅·커밋·워치독·롤백·안티롤백·SAFE_RECOVERY·OTA 스테이징) · SplitMix64 · Wilson/분위수 |
| `ota_sim.py` | 정상 시퀀스 3갈래 × 200회 · 결함 시나리오 12종 × 200회 · 같은 시드 정상 대조 200회/종 · `run_experiment()` |
| `gate_ota04.py` | 수치 계약 106개 검사 게이트 — `reports/vehicle-sw-ota04/run.json` · `gate.json` · `gate-run.txt` |

## 이미지 형식과 검증 순서

| 필드 | 크기 | 값(모의) |
|---|---|---|
| magic | 4바이트 | `OTA4` (`4F544134`) |
| hw_id | 4바이트 | `HW01` (기기 불일치 시 `hw_mismatch`) |
| image_version | 2바이트 빅엔디언 | 예: `0002` (v2) |
| security_version | 2바이트 빅엔디언 | 예: `0002` — 안티롤백 기준 |
| payload_len | 4바이트 빅엔디언 | `00004000` = 16,384 |
| payload_sha256 | 32바이트 | 페이로드 SHA-256 |
| signature | 32바이트 | HMAC-SHA256(모의 테스트 키, 헤더 접두 48바이트) |
| payload | 16,384바이트 | 합성 난수 |

- 헤더 48 + 서명 32 = **80바이트**, 이미지 **16,464바이트**, 4,096바이트 **5청크**.
- 검증 순서: 길이·매직 → `payload_len` 일치 → HW ID → 안티롤백
  (`security_version < anti_rollback_version` 이면 `anti_rollback`) → 페이로드
  해시 → 서명. 페이로드와 서명이 둘 다 손상되면 해시를 먼저 봐 `hash_mismatch` 다.
- 헤더의 버전 필드만 바꾸면(해시는 그대로) 서명이 덮는 접두가 달라져
  `signature_invalid` 다.
- 벡터: SHA-256(`"abc"`) = `ba7816bf…f20015ad` · HMAC-SHA256 RFC 4231 TC2
  (`Jefe`/`what do ya want for nothing?`) = `5bdcc146…ec3843` · v2 이미지 접두
  16바이트 = `4F544134485730310002000200004000` · 꼬리 8바이트 = `CBD2D9E0E7EEF5FC`
  · 페이로드 SHA-256 = `ab571d12…d8f6fbc0` · 서명 = `77b01ffa…6d34565`.

## 메타데이터 2뱅크와 부팅 흐름

- 메타데이터 레코드 = **CRC-32(4바이트) + 정규화 JSON**(seq · active_slot ·
  pending_slot · trial_boots · anti_rollback_version · 슬롯별 state·version·
  security_version·payload_sha256·image_len). 레코드 361바이트.
- 두 뱅크를 번갈아 쓰고, 불러올 때 CRC-32 가 맞는 레코드 중 `seq` 가 가장 큰
  것을 고른다. 최신 뱅크가 깨지면 **한 번의 쓰기 이전 상태**인 백업 뱅크로
  폴백한다(`metadata_crc_fallback`). 두 뱅크 모두 무효면 `SAFE_RECOVERY`.
- 부팅 한 번: 메타데이터 로드 → `EMPTY` 인데 내용이 남은 슬롯(끊긴 스테이징)
  정리(`dirty_staging_erased`) → 후보 검증 → 판정.

| 결과 | 조건(이 모델의 규칙) |
|---|---|
| `BOOT_OK` | pending 없음 · 활성 슬롯 검증 통과 |
| `TRIAL_BOOT` | pending 슬롯 검증 통과 → `trial_boots` 1 증가(최대 2회) |
| `COMMITTED` | 시험 부팅 뒤 건강 검사 통과 → 활성 전환·`anti_rollback = max(기존, sec)`·커밋 재읽기 일치 |
| `ROLLED_BACK` | 시험 한도 소진(`trial_exhausted`) 또는 검증 실패 → pending 무효화 → 활성 슬롯 부팅 |
| `SAFE_RECOVERY` | 양 슬롯 검증 실패 (`both_slots_invalid`) 또는 메타데이터 두 뱅크 무효 |

- 시험 부팅 한도 `MAX_TRIAL_BOOTS = 2`. 워치독 만료(건강 검사 실패)와 커밋 직전
  전원 차단을 같은 실패로 세고, 두 번 넘기면 세 번째 부팅에서 pending 슬롯을
  `INVALID` 로 바꾸고 활성 슬롯으로 롤백한다.
- 커밋 뒤 재읽기(readback)에서 활성 슬롯이 바뀌지 않았으면 `commit_not_persisted`
  다(슬롯 스와프 미반영).
- **커밋 뒤에는 안티롤백이 구 슬롯 폴백도 막는다** — v2 커밋(anti_rollback 2) 뒤
  활성 B 가 손상되면 구 슬롯 A(v1, sec 1)는 `anti_rollback` 으로 거부되어
  `SAFE_RECOVERY` 다. 게이트 `anti_rollback_blocks_old_slot_at_boot` 이 이 동작을
  고정한다. 롤백이 가능한 구간은 커밋 전 시험 부팅까지다.
- 가상 시계 상수(ms): 메타 로드 3 · 쓰기 8 · 재읽기 3 · 지우기 15 · 청크 쓰기 20
  · 검증 12 · 부팅 250 · 건강 검사 100 · 워치독 300 · 재부팅 100 · 동작 지터 0~1.

## 실측 (2026-12-25 · Linux x86_64 · 4 vCPU · CPython 3.12.16 · 고정 시드 20261228 · 합성 시뮬레이션)

### 정상 시퀀스 3갈래 × 200회

| 갈래 | 시행 | 오탐 | 관측 |
|---|---|---|---|
| normal_update_commit (v2 → v3, 슬롯 교대) | 200 (커밋 400회) | 0/200 | 활성 A→B→A · 안티롤백 1→2→3 · 시험 부팅 1회씩 |
| normal_rollback_watchdog (건강 검사 실패) | 200 (롤백 200회) | 0/200 | 워치독 2회 → `trial_exhausted` → A:v1 복귀 · B INVALID · 안티롤백 1 유지 |
| normal_idle_boot (업데이트 없음) | 200 | 0/200 | BOOT_OK A:v1 · 결함 신호 0 |
| 합계 | 600 | **0/600 (0.0 %, Wilson 95 % 상한 0.6362 %)** | — |

### 결함 시나리오 12종 × 200회 · 같은 시드 정상 대조 200회/종

| 시나리오 | 결함 주입 | 탐지 | 복구 | 지연 중앙 ms (min~max) | 최종 상태 | 대조 오탐 |
|---|---|---|---|---|---|---|
| download_truncation | 헤더 뒤 임의 위치에서 잘림 | 200/200 | 200/200 | 12.475 (12.009~12.998) | A:v1 | 0/200 |
| image_hash_tamper | 페이로드 1비트 변조 | 200/200 | 200/200 | 12.532 (12.005~12.997) | A:v1 | 0/200 |
| bad_signature | 서명 1비트 변조 | 200/200 | 200/200 | 12.494 (12.001~12.995) | A:v1 | 0/200 |
| anti_rollback_downgrade | v2 커밋 뒤 구버전 v1(sec 1) | 200/200 | 200/200 | 12.482 (12.002~12.984) | B:v2 | 0/200 |
| incompatible_hw_id | HW02용 이미지 | 200/200 | 200/200 | 12.506 (12.002~12.995) | A:v1 | 0/200 |
| metadata_crc_corruption | 활성 메타데이터 뱅크 1비트 | 200/200 | 200/200 | 104.031 (103.077~104.922) | B:v2 | 0/200 |
| power_loss_mid_write | 스테이징 1~4청크 뒤 차단 | 200/200 | 200/200 | 119.554 (118.283~120.699) | B:v2 | 0/200 |
| power_loss_before_boot_commit | 커밋 직전 차단 2회 | 200/200 | 200/200 | 579.861 (577.944~582.185) | A:v1 | 0/200 |
| watchdog_boot_loop_auto_rollback | 건강 검사 2회 실패 | 200/200 | 200/200 | 1281.5 (1278.861~1284.071) | A:v1 | 0/200 |
| slot_swap_stuck | 커밋 쓰기 유실 | 200/200 | 200/200 | 11.974 (11.072~12.935) | B:v2 | 0/200 |
| double_fault_both_slots_unbootable | 양 슬롯 비트 로트 | 200/200 | **0/200** | 137.544 (136.195~138.905) | SAFE_RECOVERY | 0/200 |
| torn_metadata_write | 커밋 쓰기 중 찢김 | 200/200 | 200/200 | 12.043 (11.074~12.868) | B:v2 | 0/200 |

- 탐지 12종 × 200회 = **2,400/2,400 (100.0 %)** · 자동 복구 대상 11종 = **2,200/2,200
  (100.0 %)** · 전체 복구율 2,200/2,400 = 91.6667 % · 같은 시드 대조 오탐 **0/2,400**.
- 의도된 한계 1종: `double_fault_both_slots_unbootable` — 탐지는 200/200
  (`both_slots_invalid`·SAFE_RECOVERY 진입)이지만 자동 복구는 0/200 이다. 두 슬롯
  모두 검증에 실패하면 자동으로 부팅할 슬롯이 없어 복구 이미지·서비스가 필요하다.
- 시나리오별 부팅 중앙: 1회 — download_truncation·image_hash_tamper·bad_signature·
  incompatible_hw_id·double_fault(재부팅 1회 뒤 부팅 1회) · 2회 — anti_rollback_downgrade·
  metadata_crc_corruption·power_loss_mid_write·slot_swap_stuck·torn_metadata_write ·
  3회 — 시험 한도 롤백 2종(시험 부팅 2회 + 롤백 부팅 1회).
- 첫 결함 신호 사유: 시나리오마다 `expected_reason` 하나로 200/200 일치
  (`truncated` · `hash_mismatch` · `signature_invalid` · `anti_rollback` ·
  `hw_mismatch` · `metadata_crc_fallback` · `dirty_staging_erased` ·
  `trial_exhausted` ×2 · `commit_not_persisted` · `both_slots_invalid` ·
  `metadata_crc_fallback`).
- `torn_metadata_write`·`metadata_crc_corruption` 은 커밋 뒤 백업 뱅크(시험 1회 상태)
  로 돌아가 **시험 부팅을 한 번 더 거치고 재커밋**해 B:v2 로 끝난다. 찢긴 쓰기는
  `metadata_crc_fallback` 2회(재읽기 + 다음 부팅)가 난다.
- `double_fault` 는 `hash_mismatch` 가 2회(B·A 각각) 뒤 `both_slots_invalid` 가 난다.
- 게이트: **106/106 PASS** (codec 21 · protocol 20 · normal 7 · scenario 48 ·
  contract 9 · replay 1). 단위 테스트: `tests/unit/test_ota_rollback.py` **93개**.
- 실행 시간: 시뮬레이션 약 13.4초.

## 핵심 교훈

① **탐지 시점이 단계마다 다르다** — 검증 거부 5종은 OTA 검증에서 바로(약 12.5 ms)
끝나고, 메타데이터 손상은 재부팅 뒤 로드(약 104 ms), 스테이징 중 전원 차단은 다음
부팅의 더러운 슬롯 정리(약 120 ms), 시험 한도·워치독 롤백은 3번째 부팅(약 580~1,282 ms)
에서 난다. "탐지가 빠르다"보다 "어느 문에서 걸리는가"를 먼저 본다.

② **백업 뱅크는 한 번의 쓰기 이전 상태다** — 메타데이터를 뱅크 2개에 번갈아 쓰므로
최신 뱅크가 깨지면 직전 상태로 돌아간다. 커밋 직후라면 직전 상태가 "시험 부팅 1회
완료"라서 새 슬롯을 한 번 더 시험 부팅해 재커밋한다. 시험 한도(2회) 안이기에 막히지
않는다.

③ **전원 차단도 시험 실패로 센다** — 커밋 직전에 전원이 두 번 끊기면 세 번째 부팅에서
`trial_boots` 가 한도에 닿아 `trial_exhausted` 로 구 슬롯 v1 이 부팅한다. 정상
업데이트가 1회 시험 부팅으로 커밋하는 것과 대비된다(게이트 `dropped_commit_write_recovery`
는 2번째 시험에서 커밋에 성공).

④ **안티롤백은 롤백의 반대편에 있다** — 커밋 전에는 구 슬롯으로 롤백할 수 있지만,
커밋으로 `anti_rollback_version` 이 올라간 뒤에는 구 슬롯 v1 이 `anti_rollback` 으로
거부된다. 그래서 커밋 뒤 활성 슬롯이 손상되면 폴백 없이 `SAFE_RECOVERY` 로 간다
(`anti_rollback_blocks_old_slot_at_boot`). 다운그레이드 차단과 폴백 여유는 같은
메타데이터 필드로 맞바꾸는 설계다.

⑤ **자동 복구의 끝은 SAFE_RECOVERY다** — 양 슬롯 검증 실패(이중 고장)는 탐지 200/200
이지만 자동 복구 0/200 이다. 게이트는 이 한계를 숨기지 않고 탐지와 복구를 따로
고정한다.

## 한계

- 실제 차량·ECU·게이트웨이·플래시·하드웨어 HSM·상용 부트로더 실측이 아니다. 표준
  라이브러리 합성 시뮬레이션이다.
- 서명은 HMAC-SHA256 공개 모의 테스트 키(26바이트)다 — ECDSA/RSA, 키 보관, 키 회전,
  인증서 사슬, 보안 부팅 체인은 모델링하지 않았다. ISO 24089·UNECE R156 인증도 아니다.
- 가상 시계 상수와 동작 지터 0~1 ms, 16 KB 합성 페이로드, 4,096바이트 5청크는 모두
  모의 값이다. 플래시 쓰기 도중 원자성·마모·읽기 방해 전류는 단순화했다.
- 메타데이터는 2뱅크 직전 상태 폴백만 구현했다 — 커밋 직후 두 뱅크가 같은 상태가
  되도록 이중 쓰기하는 방식이나 저널링, 타임스탬프 단조성은 다루지 않았다.
- 커밋 뒤 안티롤백이 구 슬롯 폴백을 막는 것은 이 모델의 설계다 — 실제 OEM 정책
  (롤백 허용 범위, recovery slot)은 다를 수 있다.
- 로컬 실행 시간은 약 13.4초(시뮬레이션)이며, CI 초록불은 커밋 뒤 확인한다.

## 실행

```bash
python3 experiments/vehicle_sw/ota_rollback/ota_sim.py \
    --json reports/vehicle-sw-ota04/run.json              # ~13.4 s
python3 experiments/vehicle_sw/ota_rollback/gate_ota04.py \
    --from-json reports/vehicle-sw-ota04/run.json \
    --gate-json reports/vehicle-sw-ota04/gate.json \
    --txt reports/vehicle-sw-ota04/gate-run.txt           # 106/106 PASS
python3 -m pytest tests/unit/test_ota_rollback.py -q      # 93 passed
```
