# 가상 차량 전원 모드 상태머신 전이 검증·랜덤 퍼징·웨이크업 경합 결함 주입 (차량 SW QA #6)

차량 SW QA 시리즈의 여섯 번째 편. 실제 차량·BCM/ECU·AUTOSAR EcuM/BswM 스택 실측 없이
**표준 라이브러리만으로** 전원 모드 상태기(SLEEP · OFF · ACC · IGN · CRANK · RUN ·
SHUTDOWN)와 전이 검증·안전 복구 감독을 만들고, 고정 시드로 정상 전원 사이클 3갈래 ×
200회, 닫힌 루프 랜덤 퍼징 200회, 임의 신호 폭풍 200회, 결함 12종 × 200회 + 의도된 한계
1종 × 200회 + 같은 시드 정상 대조 200회/종을 돌려 탐지·복구율과 불변식을 쟀다. 개인
학습 목적의 합성 시뮬레이션이며 가상 시계 상수(ms)와 환경 지연은 합성 값이다.

## 구성

| 경로 | 역할 |
|---|---|
| `power_fsm.py` | `PowerState`(7상태)·`LEGAL_EDGES`(허용 전이 14개)·`InputKind`·`ActionKind`·`InputEvent`·`Transition`·`Detection`·`Action`, `PowerController`(상태기 + 전이 검증·안전 복구 감독) · `SplitMix64` · `median` · `wilson_upper_pct` |
| `power_sim.py` | 이벤트 힙 위 가상 환경 `_Sim`(엔진 시동 지연 · NVM 플러시 80 ms · NM 슬립 Ack 15 ms · 배터리 전압), 정상 3갈래 · 닫힌 루프 퍼징 · 신호 폭풍 · 결함 12종 + 한계 1종 · `run_experiment()` |
| `gate_power06.py` | 수치 계약 220개 검사 게이트 — `reports/vehicle-sw-power06/run.json` · `gate.json` · `gate-run.txt` |

## 전원 상태표(7상태 · 허용 전이 14개)

| 상태 | 들어가는 전이(허용) |
|---|---|
| SLEEP | SHUTDOWN → SLEEP (플러시·NM Ack 모두 완료) |
| OFF | SLEEP → OFF(웨이크) · ACC → OFF · SHUTDOWN → OFF(중단) |
| ACC | OFF → ACC · IGN → ACC · RUN → ACC(안전 정지) |
| IGN | ACC → IGN · CRANK → IGN(중단·실패·타임아웃) · RUN → IGN(스톨) |
| CRANK | IGN → CRANK |
| RUN | CRANK → RUN(시동 성공) |
| SHUTDOWN | OFF → SHUTDOWN · ACC → SHUTDOWN |

- 이 표에 없는 전이는 전이 검증에서 거부(`illegal_transition`)하고, SLEEP 직접 요청이면
  순서 있는 종료 경로(RUN→ACC→OFF→SHUTDOWN→SLEEP)로 복구한다.
- SHUTDOWN→SLEEP 는 `flush_done` 과 `nm_ack` 가 모두 참일 때만 허용한다. 500 ms 안에
  끝나지 않으면 강제 SLEEP(방전 방지)이고, NM Ack 가 100 ms 안에 없으면 SHUTDOWN 을
  중단하고 OFF 뒤 150 ms 후 재시도한다.
- RESET 뒤 복원 모드는 OFF 만 정상이다. RUN·ACC·IGN·SHUTDOWN 복원은 부팅 검사(20 ms)
  에서 `wrong_mode_restore` 로 잡아 OFF 로 안전 복원(`reset_safe`)한다.

## 감독 임계·가상 시계 상수 (합성 값)

| 항목 | 값 |
|---|---|
| 웨이크 디바운스 / 래치 | 5 ms / 50 ms |
| IGN 디바운스 | 20 ms |
| ACC 키프얼라이브 / 감독 유예 | 30,000 ms / +500 ms |
| ACC 종료 경로 | ACC→OFF→SHUTDOWN→SLEEP (플러시 80 ms, NM Ack 15 ms) |
| CRANK 최대 | 1,500 ms |
| 크랭크 브라운아웃 | 9.0 V 미만 2표본(5 ms 간격) → 중단 · 재시도 12.0 V 이상 · 쿨다운 500 ms · 최대 3회 |
| SHUTDOWN 배수 타임아웃 | 500 ms |
| NM 슬립 Ack 타임아웃 / 재시도 백오프 | 100 ms / 150 ms |
| 부팅 검사 | 20 ms |
| RUN 전압 정상 범위 / 센서 교차검사 허용 | 11.5~15.0 V / 0.5 V |
| 글리치 웨이크 | 5 ms 미만 펄스 거부(시나리오 1.5 ms) |
| 합성 환경 지연 | 엔진 시동 400 ms(±20) · 플러시 80 ms(±4) · NM Ack 15 ms(±2) · RUN 14.2 V · 정지 12.6 V · 브라운아웃 7.8 V · 센서 편향 0.4 V |

## 실측 (2026-12-25 · Linux x86_64 · 4 vCPU · CPython 3.12.16 · 고정 시드 20261230 · 합성 시뮬레이션)

### 정상 전원 사이클 3갈래 × 200회

| 갈래 | 시행 | 오탐 | 전이 수 | 관측 |
|---|---|---|---|---|
| normal_full_power_cycle (SLEEP→OFF→ACC→IGN→CRANK→RUN→ACC→OFF→SHUTDOWN→SLEEP) | 200 | 0/200 | 9 | 최종 SLEEP 200 · 플러시 깨끗 200 |
| normal_wakeup_acc_timeout_sleep (ACC 키프얼라이브 30,300 ms → 종료) | 200 | 0/200 | 5 | 최종 SLEEP 200 · 플러시 깨끗 200 |
| normal_short_acc_shutdown (ACC 종료 요청 → ACC→OFF→SHUTDOWN→SLEEP) | 200 | 0/200 | 5 | 최종 SLEEP 200 · 플러시 깨끗 200 |
| 합계 | 600 | **0/600 (0.0 %, Wilson 95 % 상한 0.6362 %)** | 중앙 5 | 불변식 위반 0 · SLEEP 600 |

### 랜덤 퍼징(고정 시드)

| 갈래 | 실행 | 오탐 | 불변식 위반 | 관측 |
|---|---|---|---|---|
| 닫힌 루프 정상 조작 (`run_fuzz_trial`) | 200회 · 26스텝 | **0/200 (0.0 %, Wilson 95 % 상한 1.8846 %)** | 0 | 조작 3,939 · 이벤트 6,200 · 전이 4,241(회당 중앙 21, 9~31) · 상태 7/7 방문 |
| 임의 신호 폭풍 (`run_storm_trial`) | 200회 · 40스텝 | — (정당 탐지 793) | **0** | 이벤트 10,330 · 전이 1,380(회당 중앙 7) · 허용 밖 전이 0 · 안전 밖 RUN 이탈 0 · 플러시 누락 SLEEP 0 · 거부된 비허용 요청 299 |

- 폭풍 탐지 793건은 모두 실제로 주입된 위반에 대한 정당한 기록이다 —
  `phantom_wakeup_rejected` 390 · `illegal_transition` 299 · `voltage_sensor_mismatch` 38 ·
  `unsafe_shutdown_deferred` 37 · `run_voltage_out_of_range` 27 · `wrong_mode_restore` 2.
- 닫힌 루프 퍼징은 현재 상태를 읽고 정상 조작만 고르는 랜덤 워크(가속·기어·정차·종료·
  키프얼라이브·웨이크)다 — 오탐 0을 확인한다. 폭풍은 임의 원시 입력(직접 SLEEP 요청,
  짧은 웨이크 글리치, IGN 바운스, 임의 기어·속도·리셋)을 섞어 **허용 밖 전이가 절대
  수락되지 않음**을 확인한다.

### 결함 시나리오 12종 × 200회 + 의도된 한계 1종 × 200회 · 같은 시드 정상 대조 200회/종

| 시나리오 | 결함 주입 | 탐지 | 복구 | 지연 중앙 ms (min~max) | 검출 사유 | 최종 상태 | 대조 오탐 |
|---|---|---|---|---|---|---|---|
| illegal_direct_sleep_from_run | RUN 에서 SLEEP 직접 전이 요청 | 200/200 | 200/200 | 0.0 (0.0~0.0) | `illegal_transition` 200 | SLEEP | 0/200 |
| crank_low_voltage_brownout | CRANK 중 7.8 V 2표본(9.0 V 미만) | 200/200 | 200/200 | 5.0 (5.0~5.0) | `crank_brownout` 200 | RUN | 0/200 |
| wakeup_sleep_race | SLEEP 확정 1 ms 전 웨이크(경합 창에서 버림) | 200/200 | 200/200 | 1.0 (1.0~1.0) | `wakeup_sleep_race` 200 | ACC | 0/200 |
| stuck_in_shutdown_drain | SHUTDOWN 에서 FLUSH_DONE 미도착 | 200/200 | 200/200 | 500.0 (500.0~500.0) | `shutdown_drain_timeout` 200 | SLEEP | 0/200 |
| missing_ign_debounce | IGN 4 ms 간격 바운스 5엣지(디바운스 우회) | 200/200 | 200/200 | 4.0 (4.0~4.0) | `ign_chatter` 200 | IGN | 0/200 |
| acc_keepalive_timeout_bypass | ACC 1차 키프얼라이브 타이머 우회 | 200/200 | 200/200 | 30500.0 (30500.0~30500.0) | `acc_keepalive_bypass` 200 | SLEEP | 0/200 |
| double_wakeup_reentry | 10 ms 간격 웨이크 두 번(래치 우회) | 200/200 | 200/200 | 5.0 (5.0~5.0) | `duplicate_wakeup` 200 | ACC | 0/200 |
| can_nm_sleep_without_ack | 첫 NM 슬립 Ack 유실 | 200/200 | 200/200 | 100.0 (100.0~100.0) | `nm_sleep_ack_timeout` 200 | SLEEP | 0/200 |
| watchdog_reset_wrong_mode | 와치독 리셋 뒤 NVM 그림자 RUN 복원 | 200/200 | 200/200 | 20.0 (20.0~20.0) | `wrong_mode_restore` 200 | RUN | 0/200 |
| phantom_wakeup_glitch | 1.5 ms 웨이크 글리치 | 200/200 | 200/200 | 1.5 (1.5~1.5) | `phantom_wakeup_rejected` 200 | SLEEP | 0/200 |
| reverse_gear_shutdown_unsafe | 후진·12 km/h 주행 중 종료 요청 | 200/200 | 200/200 | 0.0 (0.0~0.0) | `unsafe_shutdown_deferred` 200 | SLEEP | 0/200 |
| nvm_flush_skipped_on_sleep | 플러시 생략 + 완료 거짓 보고 | 200/200 | 200/200 | 14.834 (13.0~16.991) | `nvm_flush_missing` 200 | SLEEP | 0/200 |
| sensor_bias_within_band_unseen (한계) | 전압 센서 +0.4 V 편향(허용 0.5 V 이내) | **0/200** | 0/200 | 검출 없음 | — | RUN | 0/200 |

- 탐지 12종 × 200회 = **2,400/2,400 (100.0 %)** · 안전 복구 **2,400/2,400 (100.0 %)** ·
  같은 시드 정상 대조 오탐 **0/2,600**.
- 의도된 한계 1종: `sensor_bias_within_band_unseen` — ADC 전압과 CAN 전압의 차가 허용
  0.5 V 이내인 +0.4 V 편향은 정상으로 받아들인다(0/200). 같은 검사가 0.6 V 차이는
  잡는다(`p_voltage_sensor_mismatch_over_tolerance`). 중복 센서·편향 보정은 범위 밖이다.
- 복구 판정 술어(시나리오별): 순서 종료·플러시 깨끗 · 2회 크랭크 시도 모두 RUN · 웨이크
  되살림 1회 · 강제 SLEEP 1회 · 채터 동결 1회·정규화 1회 · 키프얼라이브 우회 복구 ·
  초기화 1회 · NM 2회 시도 · 안전 복원 뒤 ACC→IGN→CRANK→RUN 재시도 · SLEEP 유지·전이 0 ·
  정차·P 뒤 순서 종료 · 실제 플러시 뒤 재진입.
- 게이트: **220/220 PASS** (codec 48 · protocol 54 · normal 27 · scenario 77 · contract 13 ·
  replay 1). 단위 테스트: `tests/unit/test_power_state_machine.py` **116개**.
- 실행 시간: 시뮬레이션 약 0.5초.

## 핵심 교훈

① **전이 검증이 먼저다** — RUN→SLEEP 직접 요청은 즉시(0 ms) 거부하고 순서 있는 종료
경로로 복구한다. 정상 대조에서 같은 명령이 없으면 탐지 0이고, 폭풍 200회에서 거부된
비허용 요청 299건이 모두 `illegal_transition` 으로 남았는데 수락된 전이는 0건이다.

② **타이머마다 문이 다르다** — 같은 "끝나지 않음"도 크랭크 저전압 2표본(5 ms), ACC
키프얼라이브 30.5 s, SHUTDOWN 배수 500 ms, NM Ack 100 ms, 부팅 검사 20 ms, 웨이크
디바운스 5 ms/글리치 1.5 ms 로 문이 다르다. 지연 중앙이 0 / 1 / 1.5 / 4 / 5 / 20 /
100 / 500 / 30,500 ms 로 갈리는 이유다.

③ **플러시는 SLEEP 의 문이다** — SHUTDOWN→SLEEP 는 `flush_done` 과 `nm_ack` 둘 다
있어야 통과한다. 플러시가 걸리면 500 ms 에서 강제 SLEEP(방전 방지)로, NM Ack 가 없으면
100 ms 에 중단·OFF·150 ms 뒤 재시도로 갈린다. 플러시를 건너뛰고 완료로 보고하면 SLEEP
진입 순간(약 15 ms) 더티 그림자로 잡아 깨워 실제 플러시 뒤 재진입한다.

④ **웨이크업-슬립 경합은 확정 직후에 보인다** — SLEEP 확정 1 ms 전에 들어와 버려진
웨이크는 SLEEP 진입 순간(1 ms) `wakeup_sleep_race` 로 잡아 SLEEP→OFF 로 되살린다.
정상 대조에서는 같은 타이밍의 웨이크가 디바운스(5 ms) 뒤 OFF 로 가고 탐지가 없다.

⑤ **안전 조건은 종료 요청보다 앞선다** — 후진·12 km/h 종료 요청은 `unsafe_shutdown_deferred`
로 보류하고 정차·P 전환(2200 ms)까지 RUN 을 유지한 뒤 순서 있게 종료한다. 안전 조건
없는 RUN→ACC 전이는 폭풍 200회에서도 0건이다. 같은 시드 대조에서는 요청 자체가 없어
탐지가 0이다.

## 한계

- 실제 차량·BCM/ECU·게이트웨이·AUTOSAR EcuM/BswM 스택 실측이 아니다. 표준 라이브러리
  합성 시뮬레이션이며 AUTOSAR 적합성 인증도 아니다.
- 상태·전이는 7상태·14전이로 단순화했다 — 실제 BCM 의 다중 전원 레일, 도어·트렁크
  입력, 이모빌라이저·키 인증, 배터리 관리(BMS)·충전 상태, 수면 모드 종류(Deep Sleep 등)
  는 모델링하지 않았다.
- NVM 플러시·CAN NM·와치독 리셋은 가상 지연·이벤트(80 ms·100 ms·20 ms)로만 표현했다.
  실제 플래시 쓰기 시간·전압 강하 물리·NM 링 메시지 프레임은 다루지 않았다.
- 전압은 단일 ADC 값과 CAN 보고 값의 교차검사만 모델링했다. 허용 0.5 V 이내 편향은
  의도된 한계(탐지 0/200)이며, 중복 센서·온도 보정·내부 저항 추정은 범위 밖이다.
- 크랭크 시동 성공은 환경이 `ENGINE_STARTED` 를 주는 것으로 표현했다(실제 RPM·연료·
  점화 판정 없음).
- 랜덤 퍼징은 고정 시드 SplitMix64 로 재현 가능한 두 갈래(닫힌 루프 정상 조작 · 임의
  신호 폭풍)뿐이며, 모델 기반 커버리지(전이 쌍·상태 커버리지) 최적화는 하지 않았다.

## 실행

```bash
python3 experiments/vehicle_sw/power_state_machine/power_sim.py \
    --json reports/vehicle-sw-power06/run.json            # ~0.5 s
python3 experiments/vehicle_sw/power_state_machine/gate_power06.py \
    --from-json reports/vehicle-sw-power06/run.json \
    --gate-json reports/vehicle-sw-power06/gate.json \
    --txt reports/vehicle-sw-power06/gate-run.txt         # 220/220 PASS
python3 -m pytest tests/unit/test_power_state_machine.py -q  # 116 passed
```
