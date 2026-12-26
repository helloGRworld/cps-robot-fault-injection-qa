# 가상 진단 ECU UDS 세션·SecurityAccess(0x27) 접근 제어·잠금 타이머 결함 주입 (차량 SW QA #15)

차량 SW QA 시리즈의 열다섯 번째 편. 실제 차량·ECU·진단 스택·AUTOSAR 없이 **표준
라이브러리만으로** UDS(ISO 14229 스타일 합성 규칙) 진단 요청·응답을 처리하는 가상
ECU 에 결함을 주입했다. 진단 세션 3종(Default 0x01 · Programming 0x02 · Extended
0x03), 서비스 5종(0x10 세션 제어 · 0x11 ECU 리셋 · 0x27 SecurityAccess · 0x2E 보호
쓰기 · 0x3E TesterPresent), 보안 레벨 2단(레벨 1 은 Extended·Programming, 레벨 2 는
Programming 전용), 4바이트 시드·키(합성 회전·XOR 파생), 실패 시도 카운터(3회),
잠금 타이머(delayTimer 10,000 ms, 비휘발성 메모리 보존), S3 세션 유지 타이머
(5,000 ms)를 갖는다.

진단 테스터는 19 s 스크립트(기본 48교환)로 세션 전환 → 레벨 1·2 잠금 해제 → 보호
쓰기 → 잠금 3회 실패 → 0x36 + 0x37 → 2500 ms ECU 리셋 → 재기동 뒤 잠금 유지 → 만료
뒤 해제 → S3 유휴 복귀 → 리플레이 프로브 → Closing 세션 전환을 보낸다. 감독관은
관측한 교환과 상태 스냅샷으로 13개 불변식(접근 2 · 인증 4 · 잠금 5 · 세션 1 · NRC
1)을 감시한다. 고정 시드(SplitMix64 · 20261238)로 정상 흐름 3갈래 × 200회, 결함
시나리오 13종 × 200회 + 의도된 한계 1종 × 200회 + 같은 시드 정상 대조 200회/종을
측정했다. 개인 학습 목적의 합성 시뮬레이션이며 시드·키 알고리즘·임계·시간 상수·NRC
매핑은 모두 합성 값이다.

## 구성

| 경로 | 역할 |
|---|---|
| `uds_security.py` | 합성 키 파생(rol32·XOR) · `SeedSource`(0 아님·직전과 다름, 고정·약한 카운터 결함) · `SecurityEcu`(세션 3종 · 0x27 · 0x2E · 0x11 · 0x3E · NRC 12종 · 시도 카운터 · 잠금 타이머 · S3 · 리셋 재기동) · `SecurityMonitor`(불변식 13종 · 래치 해소 규칙 · S3 만료 검사) · 합성 결함 코드 13종(E511~E551) |
| `security_sim.py` | 테스터 스크립트(기본 48교환 · NRC 경계 35 · 유지·NVM 25)와 변형 · 시나리오 14종 스펙 · 10 ms 틱 시뮬레이션(`_simulate`) · 정상 3갈래 · 대조(`run_control`) · 요약 · 벡터(`build_vectors`) · `run_experiment()` |
| `gate_udssecurity15.py` | 수치 계약 753개 검사 게이트 — `reports/vehicle-sw-udssecurity15/run.json` · `gate.json` · `gate-run.txt` |

## 시나리오 14종 (합성 값)

결함 스위치는 0 ms(부팅 직후)부터 켜지고 시나리오별 `fault_end_ms` 에 복구된다.

| 시나리오 | 결함 주입 (창 ms) | 기대 감독 사유 (도메인) | 첫 탐지 | 복구 |
|---|---|---|---:|---:|
| `unauthorized_programming_session` | 0~1100 0x10 0x02 잠금 전제 검사 누락 | unauthorized_session (ACCESS) | 1000 | 1600 |
| `protected_write_without_unlock` | 0~1200 0x2E 보안 레벨 검사 누락 | unauthorized_service (ACCESS) | 1100 | 1500 |
| `seed_fixed_constant` | 0~11700 requestSeed 상수 5A5A5A5A | seed_reuse (AUTH) | 1200 | 1000 |
| `seed_replay_accepted` | 0~18400 소진된 시드·키 쌍 재전송 수용 | seed_replay_accepted (AUTH) | 1050 | 450 |
| `key_verify_bypass` | 0~250 틀린 키 수용(비교 생략) | key_verify_bypass (AUTH) | 200 | 300 |
| `attempt_counter_not_incremented` | 0~1800 잘못된 키에 카운터 미증가 | attempt_counter_not_incremented (LOCKOUT) | 1300 | 10400 |
| `attempt_counter_reset_on_request` | 0~1800 requestSeed 마다 카운터 리셋 | attempt_counter_reset_early (LOCKOUT) | 1400 | 10500 |
| `delay_timer_early_release` | 0~2800 잠금 타이머 10 s → 1 s | delay_timer_early_release (LOCKOUT) | 2800 | 1100 |
| `delay_timer_not_started` | 0~1750 0x36 뒤 잠금 타이머 미시작 | delay_timer_missing (LOCKOUT) | 1700 | 10400 |
| `boot_delay_missing` | 0~2700 리셋 재기동이 잠금 타이머 소실 | boot_delay_missing (LOCKOUT) | 2600 | 9500 |
| `s3_timeout_not_reverted` | 0~17300 S3 타이머 꺼짐 | s3_timeout_not_reverted (SESSION) | 17200 | 300 |
| `security_not_reset_on_session_change` | 0~550 세션 전환 시 보안 미초기화 | security_not_reset_on_session_change (ACCESS) | 500 | 400 |
| `nrc_mapping_error` | 0~1750 3회째 잘못된 키에 0x36 대신 0x35 | nrc_mapping_error (NRC) | 1700 | 900 |
| `seed_low_entropy_weak_prng` (한계) | 0~19000 시드 8비트 카운터(1,2,3…) | 탐지 없음 — 0/200 | — | — |

- 같은 시드 정상 대조(결함 끔) 200회/종 — 탐지 사유 0건·오탐 0.
- 격리 불변식: 기대 도메인 밖 결함 사유 0 — 13종 모두 영향 도메인 1개.
- 복구 지연은 **마지막 결함 이벤트부터 래치 해소 + 300 ms 래치 창이 지나 정상으로
  돌아오는 시점까지**다. 복구 시점은 시나리오마다 500~12100 ms 이고, 세션 전환
  (긍정 0x10) · 잠금 해제 성공(긍정 sendKey) · 재기동 완료 · 잠금 타이머 만료가 래치를
  해소한다.

## 실측 (2026-12-26 · Linux x86_64 · 4 vCPU · CPython 3.12.16 · 고정 시드 20261238 · 합성 시뮬레이션 · 실행 약 4.7초)

### 정상 흐름 3갈래 × 200회

| 갈래 | 시행 | 오탐 | 교환 | 긍정 | 수용 쓰기 | 잠금 해제 | 시드 발급 | 리셋·재기동 | S3 복귀 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| normal_full_diagnostic_flow | 200 | 0/200 | 9,600 | 6,600 | 1,000 | 1,000 | 1,600 | 200·200 | 200 |
| normal_nrc_edge_cases | 200 | 0/200 | 7,000 | 3,400 | 600 | 600 | 800 | 0·0 | 200 |
| normal_keepalive_and_nvm_cycle | 200 | 0/200 | 5,000 | 3,800 | 400 | 400 | 1,000 | 200·200 | 200 |
| 합계 | 600 | **0/600 (0.0 %, Wilson 95 % 상한 0.6362 %)** | 21,600 | 13,800 | 2,000 | 2,000 | 3,400 | 400·400 | 600 |

- 갈래 1 은 기본 스크립트(48교환)다 — 세션 전환 9회, 레벨 1·2 잠금 해제 5회, 보호
  쓰기 5회, 잠금 3회 실패 → 0x36 → 0x37 3회, 2500 ms 리셋 뒤 0x37 유지, 11700 ms
  만료 뒤 해제, 17200 ms S3 복귀, 리플레이 프로브 2회(0x24). 부정 응답 2,800건
  (22:200 · 24:400 · 33:600 · 35:400 · 36:200 · 37:600 · 7F:600)이 모두 정상 매핑이다.
- 갈래 2 는 NRC 경계 프로브(35교환)다 — 0x11·0x12(2종)·0x13(3종)·0x22·0x24·0x31·
  0x33(2종)·0x35·0x7E·0x7F(2종)를 정상 경로로 만들어 오탐 0 을 확인한다.
- 갈래 3 은 유지·NVM 주기(25교환)다 — TesterPresent 로 S3 만료를 막으며 잠금 중
  리셋(5000 ms) → 재기동(5100 ms) → 타이머 보존(0x37) → 만료(11100 ms) 뒤 해제 →
  11400 ms 첫 요청 뒤 S3 복귀(16400 ms)까지 오탐 0.

### 결함 시나리오 13종 × 200회 + 의도된 한계 1종 × 200회

| 시나리오 | 탐지 | 격리·복구 | 도메인 | 첫 탐지 ms | 복구 ms | 사유 건수/시행 | 대조 오탐 |
|---|---:|---|---|---:|---:|---:|---:|
| unauthorized_programming_session | 200/200 | 200·200 | ACCESS | 1000 | 1600 | 1 | 0/200 |
| protected_write_without_unlock | 200/200 | 200·200 | ACCESS | 1100 | 1500 | 1 | 0/200 |
| seed_fixed_constant | 200/200 | 200·200 | AUTH | 1200 | 1000 | 3 | 0/200 |
| seed_replay_accepted | 200/200 | 200·200 | AUTH | 1050 | 450 | 2 | 0/200 |
| key_verify_bypass | 200/200 | 200·200 | AUTH | 200 | 300 | 1 | 0/200 |
| attempt_counter_not_incremented | 200/200 | 200·200 | LOCKOUT | 1300 | 10400 | 3 | 0/200 |
| attempt_counter_reset_on_request | 200/200 | 200·200 | LOCKOUT | 1400 | 10500 | 2 | 0/200 |
| delay_timer_early_release | 200/200 | 200·200 | LOCKOUT | 2800 | 1100 | 2 | 0/200 |
| delay_timer_not_started | 200/200 | 200·200 | LOCKOUT | 1700 | 10400 | 1 | 0/200 |
| boot_delay_missing | 200/200 | 200·200 | LOCKOUT | 2600 | 9500 | 1 | 0/200 |
| s3_timeout_not_reverted | 200/200 | 200·200 | SESSION | 17200 | 300 | 1 | 0/200 |
| security_not_reset_on_session_change | 200/200 | 200·200 | ACCESS | 500 | 400 | 1 | 0/200 |
| nrc_mapping_error | 200/200 | 200·200 | NRC | 1700 | 900 | 1 | 0/200 |
| seed_low_entropy_weak_prng (한계) | **0/200** | 200·200 | — | — | — | 0 | 0/200 |

- 탐지 13종 × 200회 = **2,600/2,600(100.0 %, Wilson 95 % 하한 99.8525 %)** · 격리
  2,600 · 복구 2,600 · 같은 시드 대조 오탐 **0/2,800**(Wilson 상한 0.1370 %) ·
  한계 1종 **0/200**(Wilson 95 % 상한 1.8845 %).
- 첫 탐지 시각은 결함이 활성화된 0 ms 이후 **그 결함을 드러내는 요청이 온 시각**이다.
  요청·상태가 시드 값과 무관하게 고정 스크립트라 200회 모두 같은 값(최소=중앙=최대)이
  나온다. `key_verify_bypass` 200 ms · `security_not_reset_on_session_change` 500 ms ·
  `seed_replay_accepted` 1050 ms 가 빠르고, 유휴 5 s 가 있어야 드러나는
  `s3_timeout_not_reverted` 만 17200 ms 다.
- `seed_fixed_constant`: 100 ms 첫 시드는 그대로 키로 통과하고, 잠금 3회 실패 구간의
  1200·1400·1600 ms 재요청이 같은 5A5A5A5A 를 다시 내줘 3회 울린다(사유 600건/200회).
  잠금 타이머는 정상이어서 11700 ms 만료 → 12000 ms 새 난수 시드 → 12100 ms 해제까지
  정상으로 흐르고, 래치는 2600 ms 재기동에서 해소된다(복구 1000 ms).
- `seed_replay_accepted`: 1050 ms 와 18350 ms 리플레이 프로브가 모두 긍정 응답
  (0x67 0x02)으로 수용된다(사유 400건). 1050 ms 수용으로 레벨 1 이 풀린 채 남아
  1200~1800 ms 요청이 0값 시드·0x24 로 흐르지만 추가 위반은 없고, 18800 ms Closing
  세션 전환에서 래치가 해소된다(복구 450 ms).
- `attempt_counter_not_incremented`: 1300·1500·1700 ms 잘못된 키가 모두 0x35 로
  끝나 잠금이 시작되지 않는다(사유 600건). 카운터가 0에 머물러 0x36 문턱도 잠금
  타이머도 없다.
- `attempt_counter_reset_on_request`: 1400·1600 ms requestSeed 에서 카운터가 1→0
  으로 어긴다(사유 400건). 1700 ms 세 번째 잘못된 키도 0x35(카운터 1)로 끝난다.
- `delay_timer_early_release`: 1700 ms 0x36 이 만료를 2700 ms 로 잡아 1800 ms 0x37
  은 막히지만 2700 ms 에 만료·카운터 0 → 2800 ms 재요청이 시드를 받고, 11000 ms
  재요청도 시드를 받는다(사유 400건). 감독관의 10,000 ms 창(만료 11700 ms) 안의
  0x37 아닌 응답 2건이 문이다.
- `delay_timer_not_started`: 1700 ms 0x36 에 카운터는 3 이지만 ECU 에 잠금이 없어
  `delay_timer_missing` 1건, 1800 ms 부터 재요청이 시드를 받는다. 감독관은 창을
  무장하지 않아 뒤따르는 조기 해제 오탐이 0이다.
- `boot_delay_missing`: 1700 ms 0x36(만료 11700 ms) → 2500 ms 0x11 0x01 → 2600 ms
  재기동에서 타이머가 사라진 것을 감독관이 기록(1건)하고, 2800 ms 요청이 시드를
  받는다. 정상 갈래 3 에서는 같은 리셋에도 2800 ms 요청이 0x37 로 막힌다.
- `nrc_mapping_error`: 1700 ms 3회째 잘못된 키가 0x35 를 돌려주지만 카운터 3·잠금
  타이머(만료 11700 ms)는 정상이라 1800·2800·11000 ms 요청은 0x37 로 막힌다.
  감독관은 카운터가 3에 닿은 교환에서 0x35 를 보고 1건 기록, 2600 ms 재기동이
  래치를 해소한다.
- 합계: 결함 이벤트 4,000 · 수용 쓰기 14,400 · 잠금 해제 14,200 · S3 복귀 2,800 ·
  재기동 2,800.

## 고정 벡터

- 합성 키 파생(rol32·XOR): seed `12345678` 레벨 1 → `E4A81F17` · 레벨 2 → `B50BE853` ·
  seed `00000001` 레벨 1 → `FE83239E` · seed `FFFFFFFF` 레벨 2 → `C03B15EA` · 틀린 키
  (`12345678` 레벨 1 의 보수) → `1B57E0E8`.
- 스크립트 시드 4개(고정 시드원 `0x5EED0015`): `E3888852`·`B9554C78`·`0E403BB1`·
  `6CD6549A`. 26단계 시드-키 경계 스크립트: Default 에서 0x27 0x01 → `7F 27 7F` ·
  Extended 전환 `50 03` · 레벨 1 해제 `67 02` · 해제 뒤 requestSeed `67 01 00 00 00 00` ·
  쓰기 `6E 12 34` · Programming 전환 `50 02`(해제 초기화) · 잠금 쓰기 `7F 2E 33` ·
  레벨 2 해제 `67 04`(Programming 전용; Extended 의 0x27 0x03 은 `7F 27 7E`) ·
  시드 없는 sendKey `7F 27 24` · 잘못된 서브펑션 `7F 27 12` · 길이 오류 `7F 27 13` ·
  틀린 키 1회 `7F 27 35`(카운터 1) → 정상 해제로 카운터 0 · 기본 세션 쓰기 `7F 2E 7F`
  · 미지원 서비스 `7F 99 11`. 종료 상태: 해제 `[]` · 수용 쓰기 2 · 시드 발급 4 ·
  해제 3회.
- 잠금 타이머 경계: 600 ms 0x36(0x35·0x35·0x36) → 만료 10600 ms(정확히 +10000) →
  10590 ms `7F 27 37`(카운터 3, 잠금 유지) → 10600 ms 시드 발급·카운터 0·잠금 이벤트.
  잠금 중 리셋: 700 ms `51 01` → 800 ms 재기동 → 만료 10600 ms 보존 → 1000 ms 요청
  `7F 27 37`.
- S3 경계: 마지막 요청 200 ms → 5190 ms Extended·해제 `[1]` 유지 → 5200 ms Default·
  해제 `[]`·대기 시드 `[]`. TesterPresent 3000 ms → 7990 ms Extended 유지 · 8000 ms
  Default. Default 세션은 유휴 9000 ms 뒤에도 Default.
- 세션 전환 8행(예): Default·미해제 + 0x03 → 긍정 Extended · Default + 0x02 → `22` ·
  Extended·해제 `[1]` + 0x02 → 긍정 Programming·해제 `[]` · Extended·미해제 + 0x02 →
  `22` · Programming + 0x03 → 긍정 Extended · Extended·해제 `[1,2]` + 0x01 → Default·
  해제 `[]` · Programming·해제 `[2]` + 0x02 → `22`(레벨 1 미해제 — 레벨은 서로 독립).
- NRC 매핑 14항목: 서비스 미지원 `11` · 활성 세션 서비스 미지원 `7F` · 서브펑션 미지원
  `12` · 길이 오류 `13`(시드·키) · 조건 불충족 `22` · 요청 순서 오류 `24` · 활성 세션
  서브펑션 미지원 `7E` · 보안 접근 거부 `33` · 요청 범위 밖 `31` · 잘못된 키 `35` ·
  시도 초과 `36` · 잠금 타이머 미만료 `37`. 3회 실패 NRC 열 `[35, 35, 36]`.
- 합성 결함 코드: `unauthorized_session` `E511` · `key_verify_bypass` `E523` ·
  `delay_timer_early_release` `E533` · `s3_timeout_not_reverted` `E541` ·
  `nrc_mapping_error` `E551`.
- Wilson 95 %: 0/600 `[0.0, 0.6362]` · 0/200 `[0.0, 1.8845]` · 200/200
  `[98.1155, 100.0]` · 180/200 `[85.0594, 93.433]` · 0/2800 `[0.0, 0.137]`.
- 대표 시행(시드 20261298824217) 추적 52이벤트: 1000 ms `10 02 → 50 02` 수용 +
  `unauthorized_session` → 2600 ms 재기동 → 11700 ms `delay_expired` → 17200 ms
  `s3_revert`(세션 Default 복귀). 두 번 실행한 다이제스트 일치
  `4c49e4acb437956eea097db67b7c5c8749ab980f0b27afc4892b1cd39c86323a`.

## 핵심 교훈

① **세션 게이트와 서비스 게이트는 다른 문이다** — Programming 전환의 레벨 1 전제와
보호 쓰기(0x2E)의 보안 레벨 검사는 별개의 코드다. 어느 쪽이 빠져도 감독관은 ACCESS
도메인에서 200/200 으로 잡는다(첫 탐지 1000·1100 ms). 두 결함 모두 2600 ms 재기동이
세션을 Default 로 되돌리며 복구된다(복구 1600·1500 ms).

② **시드는 한 번 쓰고 버려야 한다** — 상수 시드는 1200 ms 첫 재요청에서 `seed_reuse`,
소진된 시드·키 재전송은 1050 ms 첫 리플레이 프로브에서 `seed_replay_accepted`, 틀린
키 수용은 200 ms 에 `key_verify_bypass` 로 걸린다. 셋 다 AUTH 도메인이고 복구 시점은
각각 2600 ms(재기동) · 18800 ms(세션 전환) · 500 ms(세션 전환)로, **시드·키 결함은
보안 상태가 초기화되는 사건이 있어야 래치가 풀린다.**

③ **카운터와 타이머는 따로 어긋난다** — 카운터 미증가(1300 ms)와 requestSeed 마다
카운터 리셋(1400 ms)은 0x36 과 잠금 자체를 시작하지 못하게 만들고, 0x36 뒤 타이머
미시작(1700 ms)은 0x36 이 나와도 잠금이 없다. 짧은 타이머(2800 ms)는 0x37 뒤에
10,000 ms 창보다 먼저 열린다. 잠금 계열 5종의 복구는 모두 12100 ms 정상 잠금 해제
시점이다(복구 1100~10500 ms) — 잠금 결함은 재인증 성공까지 시간을 지켜봐야 복구가
확인된다.

④ **리셋이 잠금을 지우면 안 된다** — 1700 ms 0x36 뒤 2500 ms 리셋 → 2600 ms 재기동에서
타이머가 사라지면 `boot_delay_missing`(2600 ms)이다. 정상 갈래 3 에서는 같은 리셋에도
2800 ms 요청이 0x37 로 막히고, 경계 벡터에서 10590 ms 는 0x37 · 10600 ms 는 시드
발급으로 정확히 갈린다 — 타이머는 100 ms 해상도의 시각 비교가 아니라 만료 시각 값으로
보존해야 한다.

⑤ **S3 와 NRC 는 상태가 아니라 응답이다** — S3 유휴 5000 ms 가 지나면 Extended 세션과
잠금 해제가 함께 사라져야 한다(5190 ms 유지 → 5200 ms Default). 그렇지 않으면 17200 ms
`s3_timeout_not_reverted`(SESSION 도메인)다. 3회째 잘못된 키의 NRC 를 0x36 에서 0x35 로
바꾸면 잠금 타이머가 정상으로 걸려도 1700 ms 에 `nrc_mapping_error`(NRC 도메인)가 따로
난다 — 잠금 상태와 그 응답 코드는 서로 다른 계약이다.

⑥ **상태 불변식 감독관은 엔트로피를 못 본다** — 시드가 0x00000001, 0x00000002 … 8비트
카운터여도 매번 달라 `seed_reuse` 에 걸리지 않고, 키 검증·카운터·잠금·S3·NRC 가 모두
정상 규칙을 따른다(한계 0/200). 시드 품질은 상태 검사가 아니라 분포·비트 엔트로피
같은 통계 검정의 몫이다.

한계: 실제 차량·ECU·진단 스택이 아니라 표준 라이브러리 합성 시뮬레이션이다. 서비스는
0x10·0x11·0x27·0x2E·0x3E 다섯 개, DID 는 0x1234 하나, 보안 레벨 2단(레벨은 독립),
시드·키는 4바이트 합성 회전·XOR 이고 ISO-TP·CAN 프레임·세션 타이밍 파라미터(P2/P2*)·
인증(0x29)·정식 0x27 시드 난수 요건은 넣지 않았다. 감독관은 ECU 내부 상태 스냅샷을
참고하므로 버스 위 트래픽만으로 세션·카운터를 추론하는 외부 모니터는 다루지 않았다.
다중 결함 동시 주입·랜덤 퍼징·적대적 키 대입(사전 공격)도 넣지 않았다.
`seed_low_entropy_weak_prng` 는 의도한 한계(0/200)다. 다음 편 후보: SecOC(CMAC)와 키
수명, UDS 재프로그래밍(0x34/0x36/0x37) 전송 계층, 진단 방화벽(게이트웨이 필터)과
세션별 서비스 허용 목록, 0x2F IO 제어·0x31 루틴 제어의 보안 레벨 매트릭스.

```bash
python3 experiments/vehicle_sw/uds_security_access/security_sim.py \
    --json reports/vehicle-sw-udssecurity15/run.json   # ~4.7 s
python3 experiments/vehicle_sw/uds_security_access/gate_udssecurity15.py \
    --from-json reports/vehicle-sw-udssecurity15/run.json \
    --gate-json reports/vehicle-sw-udssecurity15/gate.json \
    --txt reports/vehicle-sw-udssecurity15/gate-run.txt   # 753/753 PASS (model 114 · normal 74 · scenario 406 · contract 137 · replay 22)
python3 -m pytest tests/unit/test_uds_security_access.py -q            # 193 passed
```
