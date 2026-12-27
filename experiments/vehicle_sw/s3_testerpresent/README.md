# UDS S3 세션 타임아웃·TesterPresent·상태 복귀 결함 주입 (차량 SW QA #24)

차량 SW QA 시리즈의 스물네 번째 편. 실제 차량·ECU·UDS 스택 없이 **표준
라이브러리만으로** 가상 UDS 서버 2대(기준·결함)를 만들고, ISO 14229-1
스타일의 S3Server 타이머(5,000 ms) · TesterPresent(0x3E 0x00 / 0x80) ·
DiagnosticSessionControl(0x10) · SecurityAccess(0x27) ·
CommunicationControl(0x28) · Write/ReadDataByIdentifier(0x2E/0x22) ·
ECUReset(0x11) 의 결함 14종과 의도된 한계 1종을 주입했다.

개인 학습·합성 가상 시뮬레이션이며 실제 차량 진단 통신·실제 ECU·상용 UDS
스택 검증이 아니다. 시드 · 키 · DID 값은 모두 시행 시드에서 파생한 합성
값이고, 서비스 규칙은 학습용으로 단순화한 합성 규칙이다.

## 구성

| 경로 | 역할 |
|---|---|
| `s3_model.py` | 합성 프로토콜 상수 · `Request` · `ServerState`(S3 타이머 · 세션 · 보안 레벨 · 통신 제어 · 세션 DID · 합성 결함 15종) · `classify_mismatch` · `ControlMonitor` · SplitMix64 · 시드 파생(`access_seed` · `expected_key` · `did_value_for`) · Wilson 구간 |
| `s3_sim.py` | 16구간 82스텝(100 ms 격자 · 62,000 ms) 타임라인 · 시나리오 14종 + 한계 1종 스펙 · `_run_timeline` · 정상 3갈래 · 같은 시드 대조 · 고정 프로브 35행 · 대표 추적 · `run_experiment()` |
| `gate_s3_24.py` | 골든 계약 2,027개 검사 게이트 — `reports/vehicle-sw-s3-24/run.json` · `gate.json` · `gate-run.txt` |

## 합성 UDS 규칙

- **세션**: 기본 `0x01` · 프로그래밍 `0x02` · 확장 `0x03`.
  `0x10 0x02` 는 보안 레벨 1(해제) 상태에서만 허용하고 아니면 NRC `0x33`,
  `0x10 0x01` 은 기본 세션 복귀(보안 · 통신 제어 · 세션 DID · S3 초기화).
- **S3 타이머**: 비기본 세션으로 들어갈 때 무장(armed)되고 기본 세션에서는
  돌지 않는다. 기준 시간 `S3 = 5,000 ms`. 요청을 처리하기 **전에**
  `t − 마지막활동 ≥ S3` 이면 만료로 보고 기본 세션으로 복귀한다
  (정확히 5,000 ms 에 도착한 요청은 만료가 먼저다).
- **타이머 재시작**: 인식된 서비스 ID(`0x10 · 0x11 · 0x22 · 0x27 · 0x28 ·
  0x2E · 0x3E`) 요청을 받으면 비기본 세션에서 `마지막활동 = t`.
  **부정 응답(NRC)이어도 재시작한다.** 미지 서비스 ID(`0x99` → NRC `0x11`)와
  다른 주소(`0x7E8`)의 프레임은 재시작하지 않는다.
- **TesterPresent(0x3E)**: `0x00` → `7E 00` 응답 + 타이머 재시작 ·
  `0x80`(suppressPosRsp) → 응답 억제(`SUPPRESSED`) + 타이머 재시작 ·
  그 밖의 하위 기능 → NRC `0x12`(인식 서비스라 타이머는 재시작).
- **SecurityAccess(0x27)**: 비기본 세션 전용(기본 세션이면 NRC `0x7F`).
  `0x27 0x01` → `67 01 <2바이트 합성 시드>` · `0x27 0x02 <키>` →
  키가 `시드 XOR 0x5AA5` 면 `67 02` 와 보안 레벨 1, 아니면 NRC `0x35`.
- **CommunicationControl(0x28)**: 비기본 세션 전용. `0x00` NORMAL · `0x03`
  disableRxAndTx → `68 <sub>`, 그 밖의 하위 기능은 NRC `0x12`.
- **WriteDataByIdentifier(0x2E F199)**: 확장 세션에서만 `6E F1 99` 와 함께
  2바이트 세션 한정 DID 를 기록한다(프로그래밍 · 기본 세션이면 NRC `0x7F`).
- **ReadDataByIdentifier(0x22)**: `0xF186` → `62 F1 86 <세션>` ·
  `0xF199` → `62 F1 99 <hi> <lo>` · 그 밖의 DID → NRC `0x31`.
- **ECUReset(0x11 0x01)**: `51 01` 과 함께 기본 세션 · 보안 0 · 통신 제어
  NORMAL · 세션 DID 0 · S3 해제.
- **S3 만료 복귀**: 세션 → 기본, 보안 레벨 → 0, 통신 제어 → NORMAL,
  세션 DID → `0000`, S3 해제. 결함은 이 복귀의 일부만 빠뜨린다.
- **감독관 도메인 8**: S3 · TP · SUPP · ADDR · SESSION · SEC · STATE · CFG.
  기준 · 결함 서버의 관측 상태 `(세션, 보안 레벨, 통신 제어, 세션 DID, S3
  무장)` 와 응답을 락스텝으로 대조하고, 결함 창이 닫힌 뒤 첫 `ECU_RESET` 에서
  상태가 수렴하면 300 ms 래치 뒤 복구로 센다.

## 타임라인 62,000 ms · 16구간 · 82스텝

```
enter_extended(0~900) → timeout_revert(1000~6200) → tp_refresh_cycle(6300~11400)
→ suppress_response(11500~11800) → suppress_refresh_cycle(11900~17000)
→ invalid_tp_subfunction(17100~17400) → foreign_address_tp(17500~22600)
→ unknown_service_id(22700~27900) → nrc_then_idle(28000~33200)
→ session_change_reset_s3(33300~38800) → programming_without_security(38900~39300)
→ security_on_revert(39400~44800) → comm_control_on_revert(44900~50200)
→ did_on_revert(50300~55600) → short_timeout_config(55700~60700)
→ timer_jitter_tail(60800~61600)
```

- 스텝 사이 빈칸은 무요청 대기다(스텝은 요청 시점과 만료 확인 시점에만 둔다).
- 스텝 82개 중 요청 64개(IDLE 18개). 시나리오마다 결함 스위치는
  `fault_start_ms <= t < fault_end_ms` 창에서만 켜진다.
- 바퀴 타임아웃 시나리오의 창은 결함이 실제로 행동을 바꾸는 스텝부터 탐지 ·
  수렴 직전까지 덮는다(예: `tester_present_not_refreshing` 6400~11400).
- 정상 갈래는 3개다 — 전체 흐름(16구간) · 세션 진입·유지·만료
  복귀(3구간: `enter_extended`~`tp_refresh_cycle`) · 보안·통신 제어·DID 상태
  복귀(5구간: `security_on_revert`~`timer_jitter_tail`).

## 시나리오 15종 (14 탐지 대상 + 1 의도된 한계)

| 시나리오 | 도메인 | 결함 주입 (창 ms) | 첫 탐지 ms | 복구 시각 ms | 탐지 |
|---|---|---|---:|---:|---|
| `timeout_does_not_revert_session` | S3 | 6000~6200 만료 시 타이머만 정리(세션 유지) | 6000 | 6400 | 200/200 |
| `tester_present_not_refreshing` | TP | 6400~11400 0x3E 0x00 이 타이머 재시작 누락 | 11300 | 11600 | 200/200 |
| `suppress_bit_sends_response` | SUPP | 11600~11700 0x3E 0x80 에 `7E 00` 응답 | 11600 | 11900 | 200/200 |
| `suppress_bit_not_refreshing` | SUPP | 12000~17000 0x3E 0x80 이 재시작 누락 | 16900 | 17200 | 200/200 |
| `invalid_tp_subfunction_accepted` | TP | 17200~17300 0x3E 0x01 수용(`7E 01`) | 17200 | 17500 | 200/200 |
| `foreign_address_tp_refreshes` | ADDR | 17600~22600 0x7E8 주소 TesterPresent 가 연장 | 22500 | 22800 | 200/200 |
| `unknown_service_refreshes_s3` | S3 | 22900~27900 0x99(NRC 0x11) 가 재시작 | 27800 | 28100 | 200/200 |
| `nrc_does_not_refresh_s3` | S3 | 28200~33200 NRC 0x35 요청이 재시작 누락 | 33100 | 33400 | 200/200 |
| `session_change_not_restarting_s3` | SESSION | 33800~38800 확장→프로그래밍 전환 재시작 누락 | 38700 | 39000 | 200/200 |
| `programming_without_security_allowed` | SESSION | 39100~39300 잠금 상태 0x10 0x02 수용 | 39100 | 39500 | 200/200 |
| `security_not_locked_on_timeout` | SEC | 44600~44800 만료 뒤 보안 레벨 1 유지 | 44600 | 45000 | 200/200 |
| `comm_control_not_restored_on_timeout` | STATE | 50000~50200 만료 뒤 통신 제어 0x03 유지 | 50000 | 50400 | 200/200 |
| `session_did_not_restored_on_timeout` | STATE | 55400~55600 만료 뒤 세션 DID 유지 | 55400 | 55800 | 200/200 |
| `s3_timeout_short_config` | CFG | 55700~59800 타임아웃 4,000 ms 단축 | 59700 | 60700 | 200/200 |
| `timer_jitter_unobservable` (한계) | — | 0~62000 지터 보정 샘플 적재(관측 변화 없음) | — | — | **0/200** |

- 복구 시각 = 마지막 결함 이벤트 + 300 ms 래치 창과 수렴 관측 중 늦은 쪽.
- `timeout_does_not_revert_session` · `programming_without_security_allowed` ·
  `security_not_locked_on_timeout` · `comm_control_not_restored_on_timeout` ·
  `session_did_not_restored_on_timeout` 는 연속 두 체크포인트에서 갈려
  2건/시행, 나머지 탐지 대상은 1건/시행이다.
- `s3_timeout_short_config` 는 마지막 이벤트(59700) 뒤 기준이 60700 에
  만료돼 수렴하므로 복구 지연이 1,000 ms 다(나머지는 300 ms).
- 한계 `timer_jitter_unobservable` 은 타이머를 점검할 때마다 지터 보정 샘플을
  적재해 시행당 52개 · 전체 10,400개를 남기지만 응답 · 관측 상태가 같아
  사유 0건이다.

## 고정 벡터

- 시드 20261247: `seed_for 0 A1F58D30BDE687A9` · `1 4A95BDD9A1C8F42C`
  · 시행 시드 `0,0 A1F58D30BDE687A9`.
- 시드 샘플(S0 = `seed_for(BASE,0)`): `access_seed 70FB` · `expected_key 2A5E`
  · `did_value_for 0 01BA` · `1 3FF8`.
- 프로브 35행(요청 → 응답): `default_read_session 62 F1 86 01` ·
  `enter_extended 50 03` · `extended_read_session 62 F1 86 03` ·
  `tp_positive 7E 00` · `tp_suppressed SUPPRESSED` · `tp_invalid_sub 7F 3E 12` ·
  `tp_foreign_ignored IGNORED` · `unknown_sid_rejected 7F 99 11` ·
  `session_invalid_sub 7F 10 12` · `programming_without_security 7F 10 33` ·
  `sec_seed_sample 67 01 70 FB` · `sec_key_wrong 7F 27 35` ·
  `sec_key_ok 67 02` · `programming_with_key 50 02` ·
  `write_did_in_programming 7F 2E 7F` · `back_to_extended 50 03` ·
  `comm_disable 68 03` · `comm_invalid_sub 7F 28 12` ·
  `write_did_extended 6E F1 99` · `read_did_setting 62 F1 99 12 34` ·
  `read_unknown_did 7F 22 31` · `ecu_reset 51 01` ·
  `after_reset_read_session 62 F1 86 01` · `sec_seed_in_default 7F 27 7F` ·
  `comm_in_default 7F 28 7F` · `write_did_in_default 7F 2E 7F` ·
  `timeout_not_yet_4900 62 F1 86 03` · `timeout_at_5000_reverts 62 F1 86 01` ·
  `keepalive_tp_alive_9800 62 F1 86 03` ·
  `keepalive_tp_timeout_14800 62 F1 86 01` ·
  `suppressed_tp_alive_9800 62 F1 86 03` ·
  `timeout_clears_security 7F 10 33` · `timeout_clears_did 62 F1 99 00 00` ·
  `session_change_restarts_s3 62 F1 86 02`.
- Wilson 95 % 구간: 0/600 [0.0, 0.6362] · 0/200 [0.0, 1.8845] · 200/200
  [98.1155, 100.0] · 180/200 [85.0594, 93.433] · 0/3000 [0.0, 0.1279] ·
  0/3800 [0.0, 0.101] · 2800/2800 [99.863, 100.0] · 0/2800 [0.0, 0.137].
- 대표 추적 `tester_present_not_refreshing` 시드 `13292015409244912228` —
  99이벤트(구간 16 · 스텝 82 · 결함 1), 11300 ms 첫 탐지, 11600 ms 복구,
  다이제스트 `5ce825a1299ebee7`. 같은 시드 두 번 일치.

## 실측 (2026-12-27 · Linux x86_64 · 4 vCPU · CPython 3.12.16 · 고정 시드 20261247 · 약 1.7초)

| 갈래 | 무엇을 쟀나 | 실측 |
|---|---|---|
| 정상 3갈래 × 200회 | 오탐·여유 | 전체 흐름(16구간) 요청 12,800 · 세션 수명주기(3구간) 3,000 · 상태 복귀(5구간) 4,000 → **0/600 (0.0 %, Wilson 95 % 상한 0.6362 %)** · 요청 19,800(긍정 17,600 · 부정 1,200 · 억제 800 · 무시 200) · S3 만료 3,400 · 리셋 3,800 · 세션 전환 4,600 · TesterPresent 2,800 · 체크포인트 25,000 · 이벤트 0 |
| S3 3종 | 만료 복귀 · 미지 서비스 · NRC 재시작 | timeout_does_not_revert_session 6000 ms(복구 6400) · unknown_service_refreshes_s3 27800 ms(28100) · nrc_does_not_refresh_s3 33100 ms(33400) — 200/200 |
| TP 2종 | TesterPresent 재시작 · 하위 기능 | tester_present_not_refreshing 11300 ms(11600 · 지연 4900) · invalid_tp_subfunction_accepted 17200 ms(17500) — 200/200 |
| SUPP 2종 | 억제 비트 응답 · 재시작 | suppress_bit_sends_response 11600 ms(11900) · suppress_bit_not_refreshing 16900 ms(17200 · 지연 4900) — 200/200 |
| ADDR 1종 | 외부 주소 TesterPresent | foreign_address_tp_refreshes 22500 ms(22800 · 지연 4900) — 200/200 |
| SESSION 2종 | 세션 전환 재시작 · 보안 없이 진입 | session_change_not_restarting_s3 38700 ms(39000 · 지연 4900) · programming_without_security_allowed 39100 ms(39500·2건/시행) — 200/200 |
| SEC 1종 | 만료 뒤 보안 잠금 누락 | security_not_locked_on_timeout 44600 ms(45000·2건/시행) — 200/200 |
| STATE 2종 | 통신 제어 · 세션 DID 복원 | comm_control_not_restored_on_timeout 50000 ms(50400·2건/시행) · session_did_not_restored_on_timeout 55400 ms(55800·2건/시행) — 200/200 |
| CFG 1종 | 타임아웃 단축 설정 | s3_timeout_short_config 59700 ms(60700 · 지연 4000 · 복구 지연 1000) — 200/200 |
| 의도된 한계 | 지터 보정 관측 불가 | timer_jitter_unobservable — 지터 샘플 10,400개 · 사유 0 · 탐지 **0/200**(Wilson 상한 1.8845 %) |
| 합계 · 게이트 | 탐지·격리·복구·계약 | 탐지 14종 × 200회 = **2,800/2,800 (100.0 %, Wilson 하한 99.863 %)** · 격리 3,000 · 복구 3,000 · 한계 0/200 · 대조 오탐 **0/3,000**(상한 0.1279 %) · 요청 192,000(긍정 165,000 · 부정 15,000 · 억제 9,000 · 무시 3,000) · 결함 이벤트 3,800 · 만료 33,000 · 리셋 39,000 · 세션 전환 48,000 · TesterPresent 27,000 · **2,027/2,027 PASS**(model 207 · normal 165 · scenario 404 · contract 1,217 · replay 34) · 단위 테스트 174 |

핵심 교훈: ① **S3 는 요청을 받기 전에 먼저 만료를 본다** — 정확히 5,000 ms 에
도착한 요청은 만료 복귀 뒤 기본 세션에서 처리된다(4999 ms 는 아직 세션 유지,
5000 ms 는 기본 세션). ② **TesterPresent 는 응답 억제 비트여도 타이머를
재시작한다** — 0x3E 0x80 은 응답 없이도 수명을 늘리고, 그 재시작이 빠지면
기준보다 100 ms 먼저 만료돼 4900 ms 지연으로 잡힌다(11300 ms). ③ **타이머
재시작 대상은 인식 서비스 ID 뿐이다** — 4,900 ms 에 온 미지 서비스 0x99 와
외부 주소 0x7E8 TesterPresent 는 기준에서 무시되어 22500/27800 ms 에 만료가
먼저 오지만, 결함에서는 타이머가 연장돼 기준이 먼저 만료된다. 반대로 NRC 0x35
응답 요청은 기준에서 재시작한다. ④ **세션 전환은 타이머를 새로 시작한다** —
확장→프로그래밍 전환에서 재시작이 빠지면 4,900 ms 뒤 기준은 아직 프로그래밍
세션인데 결함은 기본 세션으로 복귀한다(38700 ms). ⑤ **만료 복귀는 세션만이
아니다** — 세션 · 보안 레벨 · 통신 제어 · 세션 DID 를 함께 되돌려야 하고,
하나씩 빠뜨리면 각각 44600 · 50000 · 55400 ms 에 갈린다(다음 체크포인트에서
0x10 0x02 · 0xF199 읽기로 한 번 더 갈린다). ⑥ **보안 없이 프로그래밍 진입은
두 스텝에서 갈린다** — 39100 ms 응답(NRC 0x33 vs 50 02)과 39200 ms 세션 읽기
(03 vs 02)가 모두 다르다. ⑦ **타임아웃 설정 단축은 만료 시각 자체를 옮긴다** —
4,000 ms 단축이면 기준보다 1,000 ms 먼저 만료(59700 ms)되고, 수렴은 기준
만료(60700 ms)에서야 이뤄져 복구 지연이 1,000 ms 다. ⑧ **지터 보정은 프로토콜
밖이다** — 샘플을 10,400개 남겨도 응답·상태가 같아 보이지 않는다(한계 0/200).
한계: 실제 차량·ECU·UDS 스택이 아닌 표준 라이브러리 합성 시뮬레이션이고,
서비스 규칙(S3 재시작 범위 · 만료 시 통신 제어·DID 복원)은 학습용 단순화다.
CAN 프레임·ISO-TP·타임아웃 P2/P2* · 응답 대기(ResponsePending 0x78) · 다중
진단 테스터 · 기능 주소 브로드캐스트 · 실제 시드/키 알고리즘 · 랜덤 퍼징은
넣지 않았다. 다음 편 후보: P2/P2* 응답 대기 타임아웃 감독, DEM 이벤트 메모리
우선순위, SecOC 32비트 MAC 비교.

## 실행

```bash
python3 experiments/vehicle_sw/s3_testerpresent/s3_sim.py \
    --json reports/vehicle-sw-s3-24/run.json   # ~2 s
python3 experiments/vehicle_sw/s3_testerpresent/gate_s3_24.py \
    --from-json reports/vehicle-sw-s3-24/run.json \
    --gate-json reports/vehicle-sw-s3-24/gate.json \
    --txt reports/vehicle-sw-s3-24/gate-run.txt   # 2027/2027 PASS
python3 -m pytest tests/unit/test_s3_testerpresent.py -q    # 174 passed
```
