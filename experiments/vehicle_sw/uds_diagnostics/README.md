# 가상 UDS 진단 세션 · DTC 디바운싱 · NRC 결함 주입 (차량 SW QA #2)

차량 SW QA 시리즈의 두 번째 편. 실제 차량·ECU·CANoe/vTESTstudio·OEM Seed/Key 알고리즘·
ISO 14229 전 규격 인증 없이 **표준 라이브러리만으로** 가상 ISO-TP 채널(단일 프레임 ·
멀티 프레임 · 흐름 제어)과 UDS(ISO 14229 스타일) 진단 서버를 만들고, 고정 시드로 결함을
주입해 테스터가 얼마나 정확히 검출하는지 쟀다. 개인 학습 목적의 합성 시뮬레이션이며
실차 진단기·게이트웨이·HIL 실측이 아니다.

## 구성

| 경로 | 역할 |
|---|---|
| `isotp.py` | ISO-TP(ISO 15765-2) 단순 코덱 — SF(≤7바이트) · FF(12비트 길이, ≤4,095) · CF(시퀀스 1..15→0) · FC(CTS/WAIT/OVFLW) · 0xCC 패딩 · 재조립기 |
| `uds_server.py` | 가상 UDS 서버 — 세션 0x10(Default/Extended · S3) · DID 0x22 · DTC 읽기 0x19 · Clear 0x14 · SecurityAccess 0x27(모의 Seed/Key · 실패 잠금 · 지연) · TesterPresent 0x3E · NRC · DTC 디바운서(Prefailed/Failed/Confirmed/Pending/Healed) · 결함 스위치 10종 |
| `uds_sim.py` | 이벤트 시뮬레이션 테스터(ISO-TP 프레임 · P2/P2*/N_Cr 타이머) · 결함 시나리오 17종 · 정상 대조 2종 · `run_experiment()` |
| `gate_uds02.py` | 수치 계약 90개 검사 게이트 — `reports/vehicle-sw-uds02/run.json` · `gate.json` · `gate-run.txt` |

## 가상 채널과 시간 계약

| 항목 | 값 | 뜻 |
|---|---|---|
| 요청 · 응답 CAN ID | 0x7E0 · 0x7E8 | 11비트 클래식 CAN, 8바이트 프레임 |
| SF / FF 최대 페이로드 | 7 / 4,095바이트 | PCI 0x0L · 0x1LLL · CF 0x2N · FC 0x3FS |
| 패딩 · STmin · FC 지연 | 0xCC · 5 ms · 0.2 ms | 남는 바이트 0xCC, FF 뒤 FC(BS 0) → CF 5 ms 간격 |
| P2 / P2* / S3 / N_Cr | 50 · 5,000 · 5,000 · 1,000 ms | 응답 대기 · 0x78 뒤 대기 · 세션 유지 · CF 대기 |
| 보안 잠금 · 실패 한도 | 10,000 ms · 3회 | 틀린 키 3회 뒤 Seed 요청 NRC 0x37 |
| DTC 문턱 F / C / H | 3 / 6 / 3표본 | 연속 실패 Failed · Confirmed · 연속 정상 Healed (표본 주기 10 ms) |
| 빠른 응답 / 느린 응답 지연 | 2~12 ms / 0x78 3~10 ms + 최종 60~95 ms | 느린 서비스: 0x19 0x02 · 0x27 0x01 |

- 세션: `0x10 0x03` Extended(응답 `50 03 00 32 01 F4` = P2 50 ms · P2* 500×10 ms),
  `0x10 0x01` Default. Extended 에서 S3 5,000 ms 를 넘기면 Default 복귀 + 보안 잠금.
  모든 요청과 TesterPresent(0x3E)가 S3 를 다시 5,000 ms 로 늘린다.
- 모의 Seed→Key: `key = rotl32(seed, 5) XOR 0x5A5A5A5A` (OEM 알고리즘 아님).
  벡터: seed `0x12345678` → key `0x1CD09558`.

## 서비스와 NRC

| 서비스 | 정상 응답 | 대표 NRC |
|---|---|---|
| 0x10 DiagnosticSessionControl | `50 01` · `50 03 00 32 01 F4` | 0x12 지원 안 하는 서브펑션 · 0x13 길이 오류 |
| 0x22 ReadDataByIdentifier | `62 DID data` (F190 VIN 17바이트 등) | 0x33 보안 잠금 · 0x31 미지 DID · 0x13 |
| 0x19 ReadDTCInformation | `59 02 FF · DTC(3)+status(1)*` · `59 01 FF 00 count` | 0x12 지원 안 하는 서브펑션 · 0x13 |
| 0x14 ClearDiagnosticInformation | `54` | 0x7F Default 세션 · 0x22 조건 미충족 · 0x31 |
| 0x27 SecurityAccess | `67 01 seed` · `67 02` | 0x7E Default 세션 · 0x37 잠금 중 · 0x35 틀린 키 · 0x24 순서 오류 |
| 0x3E TesterPresent | `7E 00` (0x80 억제 비트면 무응답) | 0x12 · 0x13 |
| 미지원 서비스(0x2E 등) | — | 0x11 |

- 가상 DID: 공개 F190(VIN 17바이트) · F187(부품 번호 11바이트) · F195(SW 1.4.2) · 0100,
  보호 F1A0(보정 서명 16바이트 — 잠금 상태면 0x33).
- 가상 DTC 3개: `0xC10001` 모터 토크 센서 · `0xC10002` 냉각수 온도 · `0xC10003` 통신 버스 타임아웃.
- DTC 상태 비트: testFailed 0x01 · testFailedThisOperationCycle 0x02 · pendingDTC 0x04 ·
  confirmedDTC 0x08 · testFailedSinceLastClear 0x20 · warningIndicatorRequested 0x80.

## DTC 디바운스 상태 전이

| 상태 | 들어가는 조건 | 상태 바이트 |
|---|---|---|
| PASSED | 시작 · Clear 뒤 | 0x00 |
| PREFAILED | 연속 실패 1~2표본 | 0x00 (카운터만) |
| FAILED | 연속 실패 3표본 | 0x27 (실패·이번 주기 실패·pending·lastClear 실패) |
| CONFIRMED | 연속 실패 6표본 | 0xAF (+confirmedDTC 0x08 · warning 0x80) |
| HEALED | FAILED/CONFIRMED 뒤 연속 정상 3표본 | 0x28 (testFailed·pending·warning 지움 · confirmed 유지) |
| Clear(0x14) | 정지(0 km/h) + 고장 지속 아님 | 0x00 (모든 상태·카운터·이력) |

- 정상 표본 한 번이 실패 카운터를 0 으로 되돌리므로 `실패 2·정상 1` 채터링은 Failed 에도 못 간다.
- Fault Counter 기반 전이를 실험용으로 단순화한 모델이다(operation cycle 단위 규칙·Dem 전체 상태
  비트는 ISO 14229-1/AUTOSAR Dem 원문과 다를 수 있다).

## 실측 (2026-12-26 · Linux x86_64 · 4 vCPU · CPython 3.12.16 · 고정 시드 20261226 · 합성 시뮬레이션)

### 정상 대조 (컴플라이언트 ECU)

| 대조 | 시행 | 이상 | 요청 | 관측 |
|---|---|---|---|---|
| 정상 진단 시퀀스 12요청 | 200 | 0/200 (0.0 %, Wilson 95 % 상한 1.8846 %) | 2,400 | 타임아웃 0 · 0x78 pending 400 · 멀티프레임 600 · 빠른 최대 17.484 ms · 느린 최대 95.199 ms |
| 정상 DTC 수명주기(실패 6 → 정상 3 → 소거) | 200 | 0/200 (0.0 %) | — | Failed 3표본 · Confirmed 6표본(0xAF) · Healed 9표본(0x28) · Clear 뒤 기록 0건 |

- 빠른 응답 지연(ms 중앙): `read_protected_locked` 7.143 · `enter_extended` 7.065 · `send_key` 6.885 ·
  `tester_present` 7.141 · `back_to_default` 7.293 · `clear_in_default` 6.529
- 멀티프레임 응답(0x78 뒤 최종 포함): `read_vin` 12.439 · `read_part` 12.357 · `read_protected_unlocked` 12.474
- 느린 서비스(0x78 pending + 최종): `request_seed` 78.368 (60.412~95.199) · `read_dtc_all` 77.124 (60.265~95.154)

### 결함 시나리오 17종 × 200회 · 정상 대조 200회

| 시나리오 | 결함 주입 | 탐지 | 지연 중앙 ms (min~max) | 대조 오탐 |
|---|---|---|---|---|
| s3_timeout_bypass | S3 5,000 ms 뒤 Default 복귀·보안 잠금 누락 | 200/200 | 278.14 (63.387~510.167) | 0/200 |
| nrc_misclassify | NRC 오분류(0x13↔0x12 · 0x7E/0x7F→0x11), 탐침 12종 | 200/200 | 24.905 (14.765~33.4) | 0/200 |
| protected_did_bypass | 잠금 상태에서 0xF1A0 응답(0x33 누락) | 200/200 | 12.18 (7.547~17.481) | 0/200 |
| security_lockout_missing | 틀린 키 3회 뒤 10,000 ms 잠금 누락 | 200/200 | 87.403 (70.601~104.962) | 0/200 |
| dtc_debounce_chatter | 채터링(실패 2·정상 1 × 30주기)에서 오확정(8표본) | 200/200 | 907.57 (902.208~912.191) | 0/200 |
| dtc_confirm_early | 연속 실패 5표본에서 Confirmed | 200/200 | 57.12 (52.244~62.182) | 0/200 |
| dtc_confirm_late | 연속 실패 6표본에서 Confirmed 없음 | 200/200 | 84.41 (75.375~93.498) | 0/200 |
| dtc_heal_stuck | 정상 3표본에도 testFailed 유지 | 200/200 | 131.404 (118.884~142.938) | 0/200 |
| dtc_heal_early | 정상 1표본 만에 Healed | 200/200 | 77.077 (72.25~82.184) | 0/200 |
| dtc_clear_while_driving | 30 km/h 에서 ClearDTC 허용 | 200/200 | 6.684 (2.313~12.171) | 0/200 |
| dtc_clear_active_fault | 고장 지속 중 ClearDTC 허용 | 200/200 | 7.127 (2.282~12.117) | 0/200 |
| dtc_clear_healed_refused | 정지·정상인데 ClearDTC 거부 | 200/200 | 7.518 (2.237~12.171) | 0/200 |
| p2_response_delay | 0x78 없이 응답 +60~100 ms (P2 초과) | 200/200 | 50.0 (50.0~50.0) | 0/200 |
| p2_pending_missing | 0x78 누락 후 응답 60~95 ms (P2 초과) | 200/200 | 50.0 (50.0~50.0) | 0/200 |
| p2star_timeout | 0x78 뒤 최종 응답 +5,100~5,300 ms (P2* 초과) | 200/200 | 5006.81 (5003.235~5010.176) | 0/200 |
| isotp_cf_loss | 20바이트 응답 CF 2 유실 → N_Cr | 200/200 | 1007.157 (1002.503~1012.436) | 0/200 |
| response_lost | 응답 전체 유실 → P2 | 200/200 | 50.0 (50.0~50.0) | 0/200 |

- 결함 시나리오 17종 × 200회 = **3,400/3,400 (100.0 %)** · 같은 시드 정상 대조 3,400회 오탐 **0/3,400**.
- 서로 다른 결함 종류 **16종**(clear_conditions_ignored 가 두 시나리오 공유).
- 게이트: **90/90 PASS** (isotp 9 · protocol 14 · normal 10 · scenario 34 · control 17 · contract 5 · replay 1).
- 단위 테스트: `tests/unit/test_uds_diagnostics.py` **75개**.

## 핵심 교훈

① **탐지 사유가 먼저 갈린다** — 같은 "응답 없음"도 P2 50 ms(응답 지연·0x78 누락·응답 유실),
0x78 뒤 P2* 5,000 ms, FF 뒤 N_Cr 1,000 ms 로 문이 셋이다. 0x78(ResponsePending)을 보내면
60~95 ms 걸리는 느린 서비스도 정상이고(빠른 응답 최대 17.484 ms < P2), 0x78 을 빠뜨리면 같은
지연이 P2 위반이 된다.
② **디바운스 문턱은 선형이 아니다** — 실패 2·정상 1 채터링 90표본은 Failed(3 연속)에조차
못 가고, 3표본에서 Failed, 6표본에서 Confirmed, 정상 3표본에서 Healed(상태 0xAF → 0x28)다.
정상 표본 한 번이 실패 카운터를 리셋하지 않으면(결함) 8표본 만에 Confirmed(907.57 ms 뒤 관측)된다.
③ **보안은 세션 수명과 묶여 있다** — S3 5,000 ms 를 넘기면 Extended 복귀·보안 해제가 같이 일어나
보호 DID 가 다시 0x33 이 된다. 이 복귀를 빠뜨리면 잠금 해제된 보호 DID 가 그대로 읽힌다.
④ **Clear 는 조건이 두 개다** — 차속 0 km/h 와 고장 지속 아님(testFailed 0). 하나라도 어기면
0x22 이고, 둘 다 맞으면 0x54 뒤 DTC 기록이 0건이다.

## 한계

- 실제 차량·ECU·게이트웨이·진단기·HIL 에서 잰 값이 아니다. 표준 라이브러리 합성 시뮬레이션이다.
- ISO 14229-1·ISO 15765-2 전 규격 인증이 아니다 — 서비스 부분집합(0x10·0x14·0x19·0x22·0x27·0x3E),
  단순화한 DTC 상태 규칙, 공개 모의 Seed/Key 다. CAN FD·24비트 DID·NRC 우선순위 규칙 전체·
  AUTOSAR Dem·DCM 스택 실측은 범위 밖이다.
- 응답 지연 분포(빠른 2~12 ms · 느린 0x78 3~10 ms + 최종 60~95 ms)와 잡음(시드 지터)은
  합성 값이다. 실차 ECU 스케줄링 특성에 따라 달라질 수 있다.
- 로컬 실행 시간은 약 0.26초(시뮬레이션)이며, CI 초록불은 커밋 뒤 확인한다.

## 실행

```bash
python3 experiments/vehicle_sw/uds_diagnostics/uds_sim.py \
    --json reports/vehicle-sw-uds02/run.json            # ~0.3 s
python3 experiments/vehicle_sw/uds_diagnostics/gate_uds02.py \
    --from-json reports/vehicle-sw-uds02/run.json \
    --gate-json reports/vehicle-sw-uds02/gate.json \
    --txt reports/vehicle-sw-uds02/gate-run.txt         # 90/90 PASS
python3 -m pytest tests/unit/test_uds_diagnostics.py -q # 75 passed
```
