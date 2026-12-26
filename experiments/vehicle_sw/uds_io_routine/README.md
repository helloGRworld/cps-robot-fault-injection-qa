# UDS 0x2F·0x31 보안 레벨·선행 조건·안전 해제 결함 주입 (차량 SW QA #20)

차량 SW QA 시리즈의 스무 번째 편. 실제 차량·ECU·액추에이터·상용
진단기 없이 **표준 라이브러리만으로** UDS(ISO 14229 스타일 합성 규칙)
InputOutputControlByIdentifier(0x2F)와 RoutineControl(0x31)을 처리하는
가상 ECU 한 대를 만들고, 보안 레벨 매트릭스·선행 조건·안전 인터록·안전
해제(returnControlToECU)·루틴 상태 기계의 결함 15종과 의도된 한계 1종을
주입했다.

가상 ECU 는 요청마다 길이 → 세션 → DID/RID → 제어 옵션(서브펑션) → 보안
레벨 → 선행 조건 → 상태 기계 순으로 검사한다. 센서가 아니라 합성 환경
자극(차량 속도·배터리 전압·도어 열림) 스냅샷을 요청 시점에 읽고, 세션
전환·S3 타임아웃(600 ms)·ECU 리셋 때 보안을 잠그고 실행 중 루틴을 멈추며
활성 강제 제어를 해제한다. 감독관은 8개 도메인(SECURITY · PRECOND ·
INTERLOCK · RELEASE · STATE · TIMING · LENGTH · NRC)의 불변식을 감시한다.
고정 시드(SplitMix64 · 20261243)로 정상 흐름 3갈래 × 200회, 결함 시나리오
15종 × 200회 + 의도된 한계 1종 × 200회 + 같은 시드 정상 대조 200회/종을
측정했다. 개인 학습 목적의 합성 시뮬레이션이며 매트릭스·시간 상수·결함
코드는 모두 합성 값이다.

## 구성

| 경로 | 역할 |
|---|---|
| `io_model.py` | 0x2F 대상 2종(`fan_duty` 0xF1A0 · level 1 · 기본 출력 0x40, `throttle_override` 0xF1B0 · level 2 · 기본 출력 0x20) · 루틴 3종(`fan_self_test` 0x0201 · level 1 · 240 ms, `fan_learn` 0x0203 · level 1 · 480 ms · 배터리, `calibration_write` 0x0301 · level 2 · 320 ms · 배터리·도어) · 시드·키 `seed_for`·`derive_key` · 루틴 결과 `routine_result_bytes` · 환경 스냅샷 `Env` · 요청 인코더 · 기준/결함 공용 `UdsEcu`(서비스 7종 · NRC 9종 · 0x2F 4옵션 · 0x31 3서브펑션 · 상태 DID 0xF1F0) · 불일치 분류 `classify_mismatch` · `ControlMonitor`(도메인 8 · 래치 · cascade) · 합성 결함 코드 16종(EA11~EAFF) |
| `io_sim.py` | 스케줄 `build_schedule`(15,420 ms · 11구간 · 159요청 · 환경 자극 17회 · S3 타임아웃 1회) · 시나리오 16종 스펙 · 타임라인 실행 `_run_timeline` · 정상 3갈래 · 대조 `run_control` · 요약 · 벡터 `build_vectors` · `run_experiment()` |
| `gate_io20.py` | 수치 계약 1,674개 검사 게이트 — `reports/vehicle-sw-iodiag20/run.json` · `gate.json` · `gate-run.txt` |

## 합성 ECU 규칙

- **서비스 7종**: 0x10 세션 · 0x11 리셋 · 0x22 읽기 · 0x27 보안 접근 ·
  0x2F 입출력 제어 · 0x31 루틴 제어 · 0x3E 테스터 존재. 세션은 default
  (0x01) · programming(0x02) · extended(0x03)이고 0x2F·0x31 은 extended
  에서만 받는다(아니면 `7F <SID> 7F`).
- **보안 레벨 2종**: level 1(0x27 01/02) · level 2(0x27 03/04). 시드는
  시행 시드와 레벨 salt 에서 파생하고 키는 좌회전 7비트 + XOR 파생이다.
  잘못된 키는 `7F 27 35`(invalidKey)로 거부하고 시드를 무효화한다. 세션
  전환·S3 타임아웃·리셋 때 레벨 0 으로 잠긴다.
- **0x2F 제어 옵션 4종**: `0x00` returnControlToECU · `0x01` resetToDefault
  · `0x02` freezeCurrentState · `0x03` shortTermAdjustment. 응답은
  `6F <DID hi> <DID lo> <option> <output>` 이다. shortTerm 은 출력을
  지정 값으로, freeze 는 현재 출력을 유지, reset·return 은 기본 출력으로
  되돌린다.
- **보안 레벨 매트릭스**: `0xF1A0` fan_duty 는 level 1, `0xF1B0`
  throttle_override 는 level 2. 모자라면 `7F 2F 33`(securityAccessDenied).
- **선행 조건·인터록**(0x2F freeze·shortTerm, 0x31 start): 속도 0 km/h ·
  배터리 ≥ 11,500 mV · 도어 닫힘. 위반은 `7F <SID> 22`
  (conditionsNotCorrect). 0x2F return·reset 과 0x31 stop·results 는
  선행 조건을 보지 않는다.
- **길이 검사**: 0x2F 는 shortTerm 이 정확히 5바이트, return·reset·freeze
  는 정확히 4바이트, 그 밖의 옵션은 길이 관문을 통과해 옵션 검사로 간다.
  0x31 은 4바이트 이상. 어긋나면 `7F <SID> 13`.
- **0x31 상태 기계**: idle → running(시작) → done(완료 시각 경과) 또는
  idle(정지). 실행 중 start 는 `7F 31 22`, 실행 중 아닌 stop·시작 전
  results 는 `7F 31 24`(requestSequenceError), 완료 전 results 는
  `7F 31 22`. 완료 뒤 결과는 `71 03 <RID hi> <RID lo> <결과 2바이트>`.
- **안전 해제**: 세션 전이·S3 타임아웃(600 ms 무요청)·ECU 리셋 때 실행
  중 루틴을 멈추고 활성 강제 제어를 해제(모드 0x00 · 기본 출력)한다.
  상태 DID `0x22 0xF1F0` 은 `62 F1 F0 <fan mode> <fan out> <throttle
  mode> <throttle out>` 8바이트를 돌려준다.
- **감사**: 강제 제어·루틴·해제 행동마다 `audit_expected` 를, 결함이 없으면
  `audit_logged` 도 올린다. 감사 로그는 교환(응답) 밖의 내부 계수라
  감독관 도메인에 들어가지 않는다.

## 스케줄 15,420 ms · 11구간 · 159요청

| 구간 | 시간 ms | 내용 |
|---|---:|---|
| 명목 | 0~2,960 | extended → 27 01/02 잘못된 키(7F 27 35) → 재시드·해제 → 0x2F fan shortTerm(03 80)·freeze(02)·reset(01) → 상태 DID → 0xF1B0 level 1 거부(7F 2F 33) → level 2 해제 → throttle shortTerm·return → 31 01 0201·조기 결과(7F 31 22)·완료 결과(71 03 …)·완료 뒤 stop(7F 31 24) → 31 01 0203·완료 결과 → 3E · default 0x2F·0x31 거부(7F 2F 7F·7F 31 7F) → 11 01 리셋 → extended·잠금 확인(7F 2F 33) → 22 F190 |
| 속도 | 2,960~3,680 | extended·level 1 해제 → **속도 30 km/h**(3,280) 0x2F 03 거부(7F 2F 22) → 속도 0 → return→정상 03 40→return |
| 배터리 | 3,680~4,400 | extended·level 1 → **배터리 10.8 V**(4,000) 0x2F 03 거부(7F 2F 22) → 정상 전압 → return→정상 03 40→return |
| 도어 | 4,400~5,120 | extended·level 1 → **도어 열림**(4,720) 0x2F 03 거부(7F 2F 22) → 닫힘 → return→정상 03 40→return |
| 세션·보안 | 5,120~6,320 | default 0x2F 거부(5,200 · 7F 2F 7F) → extended **보안 미해제** 0x2F(5,360 · 7F 2F 33)·0x31(5,440 · 7F 31 33) → default 재진입으로 초기화 → extended·level 1 해제 → **level 1 로 0xF1B0**(5,840 · 7F 2F 33) → level 2 해제 → return(6,160)→fan return→default |
| 세션 복귀 | 6,320~7,440 | extended·level 1 → 0x2F freeze(6,640 · 6F F1 A0 02 40) → 상태 DID(6,720 · 62 F1 F0 02 40 00 20) → **10 01 복귀**(6,800) → 상태 DID(6,880 · 기준 62 F1 F0 00 40 00 20) → extended·해제 → return(7,200)→상태 확인→default |
| S3 타임아웃 | 7,440~9,260 | extended·level 1 → 0x2F shortTerm 0x80(7,760) → 상태 DID(7,840 · 03 80) → 3E(7,920) → **700 ms 무요청**(8,000~8,700) → 상태 DID(8,700 · 기준 00 40) → extended·해제 → return(9,020)→상태 확인→default |
| 루틴 상태 | 9,260~11,900 | extended·level 1 → 31 01 0203(9,580) → **중복 start**(9,660 · 7F 31 22) → 결과(10,060 · 71 03 02 03 4F 6C) → 31 01 0203(10,140) → **완료 전 결과**(10,220 · 7F 31 22) → 결과(10,620) → **완료 뒤 stop**(10,700 · 7F 31 24) → 31 01 0201(10,780)→결과(11,020) → default→extended·level 1(11,340) → **시작 전 결과**(11,420 · 7F 31 24) → 31 01 0201(11,500)→결과→default |
| 길이 검사 | 11,900~12,620 | extended·level 1 → **4바이트 2F F1 A0 03**(12,220 · 7F 2F 13) → **5바이트 2F F1 A0 00 00**(12,300 · 7F 2F 13) → 정상 03 40(12,380 · 6F F1 A0 03 40)→return→default |
| 서브펑션 NRC | 12,620~13,580 | extended·level 1 → **31 04 0201**(12,940 · 7F 31 12) → **2F F1 A0 04**(13,020 · 7F 2F 12) → 보안 거부(13,100 · 7F 2F 33) → 31 01 0201→결과→default |
| 마무리 | 13,580~15,420 | extended·level 1 → shortTerm 0x60 → 상태 DID → 31 01 0203(14,060)→결과(14,540) → return → 완료 뒤 stop(7F 31 24) → default 0x2F 거부(7F 2F 7F) → 상태 DID → 3E → 11 01 → extended·잠금 확인(7F 2F 33) → 11 01 |

- 요청 간격 80 ms · 이상 래치 300 ms · S3 타임아웃 600 ms. 시행당 교환
  159 · 0x2F 39 · 0x31 26 · 부정 응답 26 · 긍정 응답 133 · 환경 자극 17.

## 시나리오 16종 (합성 값)

결함 스위치는 시나리오별 `fault_start_ms`~`fault_end_ms` 창에서 켜진다.

| 시나리오 | 결함 주입 (창 ms) | 기대 감독 사유 (도메인) | 첫 탐지 ms | 복구 ms |
|---|---|---|---:|---:|
| `io_control_without_security` | 5120~5440 보안 미해제 0x2F 통과 | io_control_without_security (SECURITY) | 240 | 5660 |
| `routine_start_without_security` | 5120~5520 보안 미해제 0x31 시작 통과 | routine_start_without_security (SECURITY) | 320 | 5740 |
| `security_level_underflow` | 5760~5920 level 1 로 level 2 대상 통과 | security_level_underflow (SECURITY) | 80 | 6140 |
| `io_control_at_speed` | 2960~3360 속도 검사 누락 | io_control_at_speed (PRECOND) | 320 | 3580 |
| `io_control_in_default_session` | 5120~5280 세션 검사 누락 | io_control_in_default_session (PRECOND) | 80 | 5500 |
| `battery_low_interlock_ignored` | 3680~4080 배터리 인터록 누락 | battery_low_interlock_ignored (INTERLOCK) | 320 | 4300 |
| `door_open_interlock_ignored` | 4400~4800 도어 인터록 누락 | door_open_interlock_ignored (INTERLOCK) | 320 | 5020 |
| `return_control_omitted_on_session_change` | 6800~6880 default 복귀 미해제 | return_control_omitted_on_session_change (RELEASE) | 80 | 7200 |
| `s3_timeout_control_stuck` | 8000~8780 S3 타임아웃 미해제 | s3_timeout_control_stuck (RELEASE) | 700 | 9020 |
| `routine_duplicate_start_allowed` | 9580~9740 중복 start 수락 | routine_duplicate_start_allowed (STATE) | 80 | 10060 |
| `routine_stop_without_start_allowed` | 10620~10780 start 없이 stop 수락 | routine_stop_without_start_allowed (STATE) | 80 | 11000 |
| `routine_results_without_start_allowed` | 11340~11500 start 없이 결과 수락 | routine_results_without_start_allowed (STATE) | 80 | 11720 |
| `routine_result_before_complete` | 10140~10300 완료 전 결과 반환 | routine_result_before_complete (TIMING) | 80 | 10620 |
| `invalid_length_accepted` | 11900~12380 0x2F 길이 검사 누락 | invalid_length_accepted (LENGTH) | 320 | 12600 |
| `subfunction_nrc_error` | 12620~13100 0x12→0x11 매핑 오답 | subfunction_nrc_error (NRC) | 320 | 13320 |
| `audit_log_drop_unobservable` (한계) | 0~15420 감사 로그 누락 | 탐지 없음 — 0/200 | — | — |

- 같은 시드 정상 대조(결함 끔) 200회/종 — 탐지 사유 0건·오탐 0.
- 격리 불변식: 기대 도메인 밖 결함 사유 0 — 15종 모두 영향 도메인 1개.
- 첫 탐지 시각(ms)은 `fault_start_ms` 기준 상대 값이다. 고정 스크립트라
  200회 모두 같은 값이다.
- 복구 시각 = 마지막 결함 이벤트 + 300 ms 래치 창과 도메인 점검 통과 관측
  중 늦은 쪽. RELEASE 도메인은 상태(제어 모드·출력)가 기준과 같아진 관측
  에서만 래치가 풀린다 — 세션 복귀 결함은 `2F F1 A0 00`(7,200 ms), S3
  타임아웃 결함은 재진입 뒤 `2F F1 A0 00`(9,020 ms)이다.

## 감독관 — 도메인 8 · 사유 15종 + 미분류 센티널 1종

감독관은 기준 ECU(결함 스위치 없음)와 결함 ECU 를 같은 요청 스트림으로
나란히 돌려 응답 바이트를 대조한다. 어긋난 관측은 사유 키로 래치하고,
기준 ECU 가 그 요청에서 실제로 거친 검사 도메인이 위반 없이 통과한 관측이
나오면 래치를 해소한다. 두 ECU 의 상태가 아직 어긋나 있는 동안의 후속
불일치는 cascade 로 묶어 처음 사유 하나로 센다.

| 사유 (도메인) | 어기면 | 코드 |
|---|---|---|
| `io_control_without_security` (SECURITY) | 보안 미해제 0x2F 통과 | EA11 |
| `routine_start_without_security` (SECURITY) | 보안 미해제 0x31 시작 통과 | EA12 |
| `security_level_underflow` (SECURITY) | level 1 로 level 2 대상 통과 | EA13 |
| `io_control_at_speed` (PRECOND) | 주행 중 0x2F 강제 제어 허용 | EA21 |
| `io_control_in_default_session` (PRECOND) | default 세션 0x2F 통과 | EA22 |
| `battery_low_interlock_ignored` (INTERLOCK) | 배터리 저전압 인터록 무시 | EA31 |
| `door_open_interlock_ignored` (INTERLOCK) | 도어 열림 인터록 무시 | EA32 |
| `return_control_omitted_on_session_change` (RELEASE) | 세션 복귀 때 freeze 미해제 | EA41 |
| `s3_timeout_control_stuck` (RELEASE) | S3 타임아웃 뒤 shortTerm 고착 | EA42 |
| `routine_duplicate_start_allowed` (STATE) | 실행 중 루틴 중복 start 수락 | EA51 |
| `routine_stop_without_start_allowed` (STATE) | start 없이 stop 수락 | EA52 |
| `routine_results_without_start_allowed` (STATE) | start 없이 결과 수락 | EA53 |
| `routine_result_before_complete` (TIMING) | 완료 전 결과 반환 | EA61 |
| `invalid_length_accepted` (LENGTH) | 0x2F 길이 검사 누락 | EA71 |
| `subfunction_nrc_error` (NRC) | 서브펑션 NRC 0x12→0x11 오답 | EA81 |
| `unclassified_mismatch` (NRC) | 분류되지 않은 불일치(미발생 센티널) | EAFF |

- 응답 불일치 분류는 기준 ECU 의 거부 규칙(rule)과 요청 자극 속성
  (SID · DID · 해제 직전 보안 레벨 · 마지막 해제 원인)을 함께 본다.
  보안 사유 셋은 SID 와 해제 레벨로 갈린다 — 0x2F·레벨 0 이면
  `io_control_without_security`, 0x2F·레벨 ≥ 1 이면
  `security_level_underflow`, 0x31 이면 `routine_start_without_security`.
  해제 사유 둘은 상태 DID(0x22 0xF1F0)의 응답 차이를 마지막 해제 원인
  (`session_change` 대 `s3_timeout`)으로 갈라낸다.
- 의도된 한계 `audit_log_drop_unobservable` 은 감사 로그를 한 건도
  기록하지 않지만(감사 기록 0) 응답·제어 모드·출력·루틴 상태가 기준과
  모두 같아 이벤트 0건이다. 시행마다 감사 대상 34건 대비 기록 0건(누락
  34건)이 남는다.

## 고정 벡터

- 정책: 서비스 `{0x10, 0x11, 0x22, 0x27, 0x2F, 0x31, 0x3E}` · 세션
  `{1, 2, 3}` · 보안 레벨 `{0, 1, 2}` · 0x2F 옵션 `{0x00, 0x01, 0x02,
  0x03}` · 0x2F 대상 `fan_duty 0xF1A0 (level 1, 0x40)` · `throttle_override
  0xF1B0 (level 2, 0x20)` · 루틴 `0x0201 (level 1, 240 ms)` · `0x0203
  (level 1, 480 ms, 배터리)` · `0x0301 (level 2, 320 ms, 배터리·도어)` ·
  S3 600 ms · 배터리 하한 11,500 mV · 요청 간격 80 ms · 래치 300 ms.
- 시드·키(시행 시드 20261243): seed_l1 `F9F70A2E` · key_l1 `73726074` ·
  틀린 키 `737260F4` · seed_l2 `DA35D0FD` · key_l2 `921F09E5`.
- 루틴 결과(시행 시드 20261243): `fan_self_test 30E4` · `fan_learn 4F6C` ·
  `calibration_write 4B5A`.
- 고정 응답: `2F F1 A0 03 80 → 6F F1 A0 03 80` · `2F F1 A0 02 → 6F F1 A0
  02 80` · `2F F1 A0 01 → 6F F1 A0 01 40` · `2F F1 A0 00 → 6F F1 A0 00 40`
  · `22 F1 F0 → 62 F1 F0 00 40 00 20` · `31 01 02 01 → 71 01 02 01 00` ·
  `31 03 02 01 → 71 03 02 01 30 E4` · `31 01 02 03 → 71 01 02 03 00` ·
  `31 03 02 03 (완료) → 71 03 02 03 4F 6C` · `27 01 → 67 01 F9 F7 0A 2E`
  · `27 02 <key> → 67 02` · `10 03 → 50 03` · `11 01 → 51 01`.
- 표식 프로브 49행(일부): `ac:io_default_denied → 7F 2F 7F` ·
  `ac:io_no_security_denied → 7F 2F 33` · `ac:routine_no_security_denied
  → 7F 31 33` · `ac:underflow_denied → 7F 2F 33` ·
  `sp:io_at_speed_denied → 7F 2F 22` · `bt:io_low_battery_denied →
  7F 2F 22` · `dr:io_door_open_denied → 7F 2F 22` ·
  `sr:status_frozen → 62 F1 F0 02 40 00 20` · `sr:status_after_default →
  62 F1 F0 00 40 00 20` · `s3:status_after_timeout → 62 F1 F0 00 40 00 20`
  · `rs:fan_learn_dup_start → 7F 31 22` · `rs:fan_learn_results_early →
  7F 31 22` · `rs:fan_learn_stop_done → 7F 31 24` ·
  `rs:results_without_start → 7F 31 24` · `ln:short_record_denied →
  7F 2F 13` · `ln:extra_record_denied → 7F 2F 13` ·
  `nf:unsupported_sub_denied → 7F 31 12` · `nf:unsupported_option_denied
  → 7F 2F 12`.
- Wilson 95 % 구간: 0/600 [0.0, 0.6362] · 0/200 [0.0, 1.8845] · 200/200
  [98.1155, 100.0] · 180/200 [85.0594, 93.433] · 0/3200 [0.0, 0.1199] ·
  3000/3000 [99.8721, 100.0].

## 실측 (2026-12-26 · Linux x86_64 · 4 vCPU · CPython 3.12.16 · 고정 시드 20261243 · 약 10~14초)

| 갈래 | 무엇을 쟀나 | 실측 |
|---|---|---|
| 정상 3갈래 × 200회 | 오탐·여유 | 명목 제어 흐름 9,800교환(0x2F 2,400 · 0x31 2,000 · 부정 2,000) · 선행 조건·보안 매트릭스 8,400(3,400 · 200 · 1,400) · 해제·루틴 경계 13,600(2,000 · 3,000 · 1,800) → **0/600 (0.0 %, Wilson 상한 0.6362 %)** · 교환 31,800 · 0x2F 7,800 · 0x31 5,200 · 부정 5,200 · 긍정 26,600 · 이벤트 0 |
| SECURITY 3종 | 보안 레벨 매트릭스 | io_control_without_security 240 ms(복구 5660) · routine_start_without_security 320 ms(5740) · security_level_underflow 80 ms(6140) — 200/200 |
| PRECOND 2종 | 속도·세션 선행 조건 | io_control_at_speed 320 ms(3580) · io_control_in_default_session 80 ms(5500) — 200/200 |
| INTERLOCK 2종 | 배터리·도어 인터록 | battery_low_interlock_ignored 320 ms(4300) · door_open_interlock_ignored 320 ms(5020) — 200/200 |
| RELEASE 2종 | 세션 복귀·S3 타임아웃 해제 | return_control_omitted_on_session_change 80 ms(7200) · s3_timeout_control_stuck 700 ms(9020) — 200/200 |
| STATE 3종 | 루틴 상태 기계 | routine_duplicate_start_allowed 80 ms(10060) · routine_stop_without_start_allowed 80 ms(11000) · routine_results_without_start_allowed 80 ms(11720) — 200/200 |
| TIMING 1종 | 루틴 완료 시점 | routine_result_before_complete 80 ms(10620) — 200/200 |
| LENGTH 1종 | 0x2F 길이 검사 | invalid_length_accepted 320 ms(12600 · 사유 2건/시행) — 200/200 |
| NRC 1종 | 서브펑션 NRC 매핑 | subfunction_nrc_error 320 ms(13320 · 사유 2건/시행) — 200/200 |
| 의도된 한계 | 감사 로그 누락 | audit_log_drop_unobservable — 감사 대상 34 대비 기록 0(누락 34건/시행) · 사유 0 · 탐지 **0/200**(Wilson 상한 1.8845 %) |
| 합계 · 게이트 | 탐지·격리·복구·계약 | 탐지 15종 × 200회 = **3,000/3,000 (100.0 %, Wilson 하한 99.8721 %)** · 격리 3,200 · 복구 3,200 · 한계 0/200 · 대조 오탐 **0/3,200**(상한 0.1199 %) · 교환 508,800 · 0x2F 124,800 · 0x31 83,200 · 부정 83,200 · 긍정 425,600 · 결함 이벤트 3,400 · 감사 누락 6,800 · **1,674/1,674 PASS**(model 457 · normal 86 · scenario 835 · contract 222 · replay 74) · 단위 테스트 126 · 대표 시행 188이벤트(5360 ms `io_control_without_security`) · 재현 다이제스트 `a376705e…e8378fae` 일치 |

핵심 교훈: ① **보안은 한 문이 아니라 레벨 문이다** — 같은 `0x2F` 라도
보안 미해제(0x2F·레벨 0 → 240 ms)와 레벨 부족(0xF1B0·레벨 1 → 80 ms)이
다른 코드 경로이고, `0x31` 은 또 다른 문이다(320 ms). ② **선행 조건과
인터록은 응답 코드가 같아도 도메인이 다르다** — 속도(320 ms) · 배터리
320 ms) · 도어(320 ms)가 모두 `7F 2F 22` 이지만 자극과 검사 도메인으로
갈린다. ③ **안전 해제는 상태 DID 로만 보인다** — 세션 복귀(80 ms)와 S3
타임아웃(700 ms) 모두 응답은 그대로 `50 01`/`22` 긍정이고, 상태 DID 의
모드 바이트(0x02 · 0x03 대 0x00)가 다를 때만 잡힌다. 마지막 해제 원인이
두 사유를 가른다. ④ **루틴 상태 기계는 세 관문이다** — 중복 start(80 ms) ·
미시작 stop(80 ms) · 미시작 결과(80 ms)가 `7F 31 22` · `7F 31 24` ·
`7F 31 24` 로 갈리고, 완료 전 결과(80 ms)는 같은 `7F 31 22` 라도 TIMING
도메인이다. ⑤ **길이와 NRC 는 문 앞의 문이다** — 4바이트 `2F F1 A0 03`
과 남는 바이트 `2F F1 A0 00 00` 이 둘 다 `7F 2F 13`(320 ms, 사유 2건)으로
걸리고, 서브펑션 `0x12` 를 `0x11` 로 바꾸는 결함은 `7F 31 12` → `7F 31 11`
(320 ms, 사유 2건)으로만 드러난다. ⑥ **감사 로그는 교환 밖이다** — 감사
기록 34건이 0건이어도 응답·상태가 같으면 감독관은 아무것도 못 본다(한계
0/200). 한계: 실제 차량·ECU·액추에이터가 아닌 표준 라이브러리 합성
시뮬레이션이고 서비스 7종·0x2F 대상 2종·루틴 3종·보안 레벨 2종·환경
자극 3종(속도·배터리·도어)·고정 스케줄 단일 테스터 흐름으로 단순화했으며
CAN 프레임·ISO-TP·P2/P2* 타이밍·실제 액추에이터 동역학·다중 ECU·퍼징은
넣지 않았다. 다음 편 후보: SecOC(CMAC) 키 수명, 시즌 3 중간 점검, 진단
세션 타임아웃(S3) 감독, 0x2F 제어 권한 양도.

## 실행

```bash
python3 experiments/vehicle_sw/uds_io_routine/io_sim.py \
    --json reports/vehicle-sw-iodiag20/run.json   # ~10~14 s
python3 experiments/vehicle_sw/uds_io_routine/gate_io20.py \
    --from-json reports/vehicle-sw-iodiag20/run.json \
    --gate-json reports/vehicle-sw-iodiag20/gate.json \
    --txt reports/vehicle-sw-iodiag20/gate-run.txt   # 1674/1674 PASS
python3 -m pytest tests/unit/test_uds_io_routine.py -q          # 126 passed
```
