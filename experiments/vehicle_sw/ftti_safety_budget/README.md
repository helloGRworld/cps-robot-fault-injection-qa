# 가상 기능안전(ISO 26262 스타일) FTTI 안전예산·진단 커버리지 결함 주입 (차량 SW QA #9)

차량 SW QA 시리즈의 아홉 번째 편. 실제 차량·ISO 26262 인증·FMEDA 실측 없이 **표준
라이브러리만으로** FTTI(Fault Tolerant Time Interval) 예산을 FDTI(결함 검출 시간) +
FRTI(결함 반응 시간) + 설계 여유로 분해하고, 안전 메커니즘의 진단 주기(DTI)·디바운스·
반응 체인(버스 전달 + 액추에이터 지연 + 드라이버 주기 양자화)·워치독 창·E2E(CRC·지연·
타임아웃)·잠재 고장 시험(LFT)·FMEDA 진단 커버리지(DC)를 하나의 감독기
`FttiBudgetMonitor` 로 묶어 1 ms 틱의 가상 안전 제어기 위에서 돌렸다. 고정 시드
(SplitMix64 · 20261233+)로 정상 감독 3갈래 × 200회, 결함·예산 초과 시나리오 12종 ×
200회 + 의도된 한계 1종 × 200회 + 같은 시드 정상 대조 200회/종을 측정했다. 개인 학습
목적의 합성 시뮬레이션이며 임계·고장률·환경 상수는 모두 합성 값이다.

## 구성

| 경로 | 역할 |
|---|---|
| `ftti_model.py` | 예산 상수(FTTI 100 = FDTI 60 + FRTI 40, 최소 여유 20 ms) · 최악 검출/반응 시간 함수 · 합성 FMEDA 결함 목록 12종(SPF 7 · RF 1 · MPF 잠재 2 · MPF 인지 1 · Safe 1)과 `compute_fmeda()`(SPFM·LFM·PMHF) · `FttiBudgetMonitor`(탐지 사유 17종, 에피소드 FDTI/FRTI 분해, 100 ms 복구 홀드오프) · `SplitMix64` · `wilson_upper_pct` |
| `ftti_sim.py` | 1 ms 틱 가상 안전 제어기(안전 태스크 5 ms · 샘플 2 ms · 드라이버 주기 2 ms) · 정상 감독 3갈래 · 결함·예산 초과 시나리오 12종 + 한계 1종 · 정상 대조 · `run_experiment()` |
| `gate_ftti09.py` | 수치 계약 625개 검사 게이트 — `reports/vehicle-sw-ftti09/run.json` · `gate.json` · `gate-run.txt` |

## 예산 분해 (합성 값)

- FTTI 100 ms = FDTI 예산 **60 ms** + FRTI 예산 **40 ms**. 구현은 여기에 **설계 여유
  20 ms** 를 더 요구한다 → 에피소드의 FDTI + FRTI 가 **80 ms(MARGIN_LIMIT)** 를 넘으면
  각 예산 안이라도 `ftti_margin_violation` 이다.
- 최악 검출 시간 FDTI_wc = (디바운스−1)×태스크 주기 + (태스크 주기−1).
  명목 디바운스 3 → 10 + 4 = **14 ms**. 디바운스 11 → 54 ms · 14 → 69 ms.
- 최악 반응 시간 FRTI_wc = 버스 3 + 액추에이터 지연 + (드라이버 주기−1).
  명목 지연 12 → 3 + 12 + 1 = **16 ms**. 지연 28 → 32 ms · 45 → 49 ms.
- 명목 최악 합계 30 ms → 최악 여유 70 ms(최소 여유 20 ms 대비 50 ms 남음).
- 판정 순서: 편협한 쪽부터 `fdti_budget_exceeded` → `frti_budget_exceeded` →
  `ftti_margin_violation` → `compliant`. 고착이 원인이면 그 에피소드는
  `stuck_attributed` 로 다시 예산 위반을 세지 않는다.

| 항목 | 값 (ms) |
|---|---|
| 틱 / 정상 종료 / 시나리오 종료 / 결함 시작 | 1 / 1,500 / 1,050 / 400 |
| 주입 창 / 재검증 에피소드 | 400~700(300 ms) / 730~790(60 ms) |
| 안전 태스크 주기 / 샘플 주기 / 드라이버 주기 | 5 / 2 / 2 |
| E2E 지연 한계 / 타임아웃 | 10 / 20 |
| 진단 최대 주기(DTI) / 워치독 창 | 15 / 20 |
| 태스크 지터 한계 / 우선순위 역전 정지 한계 | 7 / 15 |
| 안전 상태 승인 타임아웃 / 승인 지연 | 30 / 2 |
| LFT 주기 / 시험 시간 | 50 / 2 |
| FMEDA 검사 주기 / 계산 시간 | 20 / 1 |
| 복구 홀드오프 | 100 |

## 합성 FMEDA 12종과 진단 커버리지

| 결함 모드 | 분류 | λ(FIT) | 메커니즘 | DC(명목) |
|---|---|---:|---|---:|
| `torque_sensor_drift` | SPF | 120 | torque_plausibility | 0.92 |
| `torque_adc_stuck` | SPF | 80 | adc_reference_check | 0.92 |
| `torque_can_crc_corruption` | SPF | 60 | e2e_crc | 0.99 |
| `torque_can_message_delay` | SPF | 40 | e2e_timeout | 0.95 |
| `cpu_register_corruption` | SPF | 50 | cpu_lockstep | 0.99 |
| `safety_task_hang` | SPF | 30 | watchdog | 0.99 |
| `torque_cmd_path_stuck` | SPF | 25 | redundant_path_crosscheck | 0.90 |
| `sensor_supply_short` | RF | 10 | — | — |
| `plausibility_comparator_stuck` | MPF_latent | 15 | lifecycle_lft | 0.95 |
| `watchdog_clock_drift` | MPF_latent | 10 | lifecycle_lft | 0.90 |
| `shared_adc_reference_drift` | MPF_perceived | 12 | — | — |
| `mcu_power_loss_safe` | safe | 300 | — | — |

- SPFM = 1 − (Σ_SPF λ·(1−DC) + Σ_RF λ) / Σλ · LFM = 1 − Σ_latent λ·(1−DC_LFT) /
  (Σ_latent λ + Σ_perceived λ) · PMHF(/h) = (Σ_SPF 잔여 + Σ_RF + Σ_latent 잔여) × 1e-9.
- ASIL B 스타일 목표: SPFM ≥ 90 % · LFM ≥ 60 % · PMHF < 1e-7 /h.
- **명목**: λ_total 752 FIT(SPF 405 · RF 10 · 잠재 25 · 인지 12 · Safe 300) ·
  SPF 잔여 21.9 FIT · 잠재 잔여 1.75 FIT → **SPFM 95.758 % · LFM 95.2703 % ·
  PMHF 3.365e-8 /h** (모두 목표 충족).
- **열화**(`torque_sensor_drift` DC 0.92 → 0.45): SPF 잔여 78.3 FIT →
  **SPFM 88.258 % < 90 %**(목표 미달) · LFM 95.2703 % · PMHF 9.005e-8 /h(아직 < 1e-7).
- 트라이얼마다 DC 에 ±0.005 균등 지터를 더한다(명목 SPFM 94.7~96.8 % · 열화
  SPFM 87.9~88.6 % — 정상과 위반이 겹치지 않는다).

## 실측 (2026-12-25 · Linux x86_64 · 4 vCPU · CPython 3.12.16 · 고정 시드 20261233 · 합성 시뮬레이션)

### 정상 감독 3갈래 × 200회

| 갈래 | 시행 | 오탐 | 에피소드 | 최대 태스크 간격 | 최소 SPFM | 최소 여유 |
|---|---|---|---|---|---|---|
| normal_quiet_supervision (조용한 감독 · 1 ms 지각 공차 2회) | 200 | 0/200 | 0 | 6.0 ms | 95.5776 % | — |
| normal_compliant_budget_episodes (예산 안 정상 에피소드 3회) | 200 | 0/200 | 600 | 5.0 ms | 95.5663 % | 70.0 ms |
| normal_episodes_with_benign_jitter (에피소드 2회 + 지각 공차 2회) | 200 | 0/200 | 400 | 6.0 ms | 95.5918 % | 69.0 ms |
| 합계 | 600 | **0/600 (0.0 %, Wilson 95 % 상한 0.6362 %)** | 1,000 | 6.0 ms | 95.5663 % | 69.0 ms |

- 틱 900,000 · 위반 에피소드 0/1,000. 정상 최대 여유: 태스크 간격 6.0 ms(한계 7) ·
  워치독 간격 6.0 ms(20) · 진단 간격 6.0 ms(15) · E2E 지연 5.0 ms(10) · E2E 수신 간격
  5.0 ms(20) · SPFM 95.5663 %(≥ 90) · LFM 94.9426 %(≥ 60) · PMHF 3.5064e-8 /h(< 1e-7) ·
  FDTI 최대 15.0 ms · FRTI 최대 16.0 ms · 최소 여유 69.0 ms(≥ 20).

### 결함·예산 초과 시나리오 12종 × 200회 + 의도된 한계 1종 × 200회 · 같은 시드 정상 대조 200회/종

| 시나리오 | 결함 주입 | 탐지 | 복구 | 지연 중앙 ms (min~max) | 복구 지연 중앙 ms | 검출 사유 | 대조 오탐 |
|---|---|---|---|---|---|---|---|
| fdti_overrun_slow_debounce | 디바운스 3→14주기 | 200/200 | 200/200 | 83.0 (80.0~86.0) | 373 | `fdti_budget_exceeded` 200 | 0/200 |
| frti_overrun_actuator_lag | 액추에이터 지연 12→45 ms | 200/200 | 200/200 | 61.0 (58.0~64.0) | 397 | `frti_budget_exceeded` 200 | 0/200 |
| total_ftti_margin_violation | 디바운스 11주기 · 지연 28 ms | 200/200 | 200/200 | 84.0 (81.0~87.0) | 373 | `ftti_margin_violation` 200 | 0/200 |
| latent_mpf_undetected | 비교기 잠재 고착 → 주기 LFT | 200/200 | 200/200 | 26.0 (2.0~51.0) | 399 | `latent_mpf_detected` 200 | 0/200 |
| diagnostic_period_too_long | 진단 주기 5→40 ms | 200/200 | 200/200 | 38.0 (36.0~40.0) | 369 | `diagnostic_period_too_long` 200 | 0/200 |
| watchdog_window_miss | 워치독 서비스 300 ms 누락 | 200/200 | 200/200 | 18.0 (16.0~20.0) | 383 | `watchdog_window_miss` 200 | 0/200 |
| safe_state_transition_stuck | 전이 승인 고착 → 30 ms 타임아웃 | 200/200 | 200/200 | 43.0 (41.0~46.0) | 366 | `safe_state_transition_stuck` 200 | 0/200 |
| crc_e2e_plus_delay_compound | E2E CRC 오류 + 11~17 ms 지연 | 200/200 | 200/200 | 15.0 (11.0~18.0) | 398 | `e2e_crc_delay_violation` 200 | 0/200 |
| cpu_load_jitter_spike | 태스크 4주기 × 3 ms 지각 | 200/200 | 200/200 | 5.0 (3.0~7.0) | 104 | `cpu_load_jitter_spike` 200 | 0/200 |
| priority_inversion_stall | 뮤텍스 점유 35 ms 정지 | 200/200 | 200/200 | 13.0 (11.0~15.0) | 128 | `priority_inversion_stall` 200 | 0/200 |
| redundant_path_cut | 경로 B 절단 → 2주기 불일치 | 200/200 | 200/200 | 7.0 (5.0~10.0) | 394 | `redundant_path_cut` 200 | 0/200 |
| spfm_dc_below_target | DC 0.92→0.45 → SPFM 88.26 % | 200/200 | 200/200 | 10.0 (1.0~20.0) | 399 | `spfm_dc_below_target` 200 | 0/200 |
| common_cause_dual_path_gain_unseen (한계) | 두 경로 공통 ×1.07 이득 오차 | **0/200** | 0/200 | 검출 없음 | — | — | 0/200 |

- 탐지 12종 × 200회 = **2,400/2,400 (100.0 %)** · 복구 **2,400/2,400 (100.0 %)** ·
  같은 시드 정상 대조 오탐 **0/2,600**. 복구 판정 술어: 기대 사유로 탐지 · 추가 근거
  (`evidence_ok`: 예산 위반·재검증 에피소드, LFT 실패, 진단/워치독/E2E/지터/정지 관찰,
  고착 귀속, 리던던트 불일치, SPFM 하락) · 탐지·복구 각 1회 · 100 ms 홀드오프 뒤 해제 ·
  최종 상태 `nominal`.
- `spfm_dc_below_target` 의 최소 SPFM: 중앙 88.249 %(88.061~88.41 %) — 모두 < 90 %.

### 예산 분해 실측 — 에피소드 FDTI · FRTI · 합계 · 여유

| 시나리오 | FDTI 중앙 (min~max) | FRTI 중앙 (min~max) | 합계 중앙 (min~max) | 여유 중앙 (min~max) | 판정 |
|---|---|---|---|---|---|
| fdti_overrun_slow_debounce | 67.0 (65.0~69.0) | 16.0 (15.0~16.0) | 83.0 (80.0~85.0) | 17.0 (15.0~20.0) | FDTI 65~69 > 60 |
| frti_overrun_actuator_lag | 12.0 (10.0~14.0) | 48.0 (48.0~49.0) | 61.0 (58.0~63.0) | 39.0 (37.0~42.0) | FRTI 48~49 > 40 |
| total_ftti_margin_violation | 52.0 (50.0~54.0) | 32.0 (31.0~32.0) | 84.0 (81.0~86.0) | 16.0 (14.0~19.0) | 둘 다 예산 안, 합 > 80 |

- 지연(주입 400 ms → 탐지)은 `지연 = 샘플 정렬(0~1 ms) + FDTI + FRTI` 라서 예산
  시나리오의 지연 중앙(83·61·84 ms)은 에피소드 합계 중앙과 같거나 1 ms 크다.
- 세 예산 시나리오는 설정 복원(700 ms) 뒤 730~790 ms 재검증 에피소드에서 `compliant`
  판정을 받은 다음 홀드오프 뒤 복구한다(복구 지연 중앙 373·397·373 ms).

### 한계(의도된 0/200)

- `common_cause_dual_path_gain_unseen` — 두 리던던트 경로가 **공통으로 ×1.07** 이득
  오차를 함께 받으면 정합(차 0)·동작 범위 안이라 어떤 규칙도 울리지 않고, 80 % 토크
  기준 **5.6 %** 편향이 남는다. 탐지 0/200, 최종 상태 `nominal`, 편향 5.6 % 로 고정.
- 게이트: **625/625 PASS** (model 86 · monitor 63 · normal 75 · scenario 260 ·
  contract 137 · replay 4). 단위 테스트: `tests/unit/test_ftti_safety_budget.py`
  **120개**. 실행 시간: 시뮬레이션 약 27.5초.

## 핵심 교훈

① **예산은 합이 아니라 합 + 여유로 본다** — FDTI 50~54·FRTI 31~32 ms 는 각각 예산
(60·40) 안이지만 합 81~86 ms 가 여유 한계 80 ms 를 넘어 `ftti_margin_violation` 이다.
단일 예산만 보던 지표로는 통과해 버리는 경우다.

② **탐지 지연은 문마다 다르다** — 지터 3~7 ms · 리던던트 5~10 ms · E2E 11~18 ms ·
정지 11~15 ms · 워치독 16~20 ms · 진단 주기 36~40 ms · 고착 41~46 ms · LFT 2~51 ms ·
FMEDA 검사 1~20 ms 이고, 예산 시나리오는 에피소드가 완결돼야(FDTI+FRTI) 울린다.
각 값은 주기·디바운스·정렬 지연(0~1 ms)·위상 추첨으로 결정된다.

③ **승인(ack)과 도달(reached)을 나눠야 한다** — 안전 상태가 늦는 것(지연 45 ms)과
승인이 아예 없는 것(고착)을 구분한다. 승인 타임아웃 30 ms 는 FRTI 예산 40 ms 안에
있어 고착을 예산 초과로 세기 전에 잡는다. 승인이 오면 느린 전이는 고착이 아니다.

④ **판정 순서가 사유를 가른다** — FDTI 초과와 FRTI 초과가 겹치면 FDTI, SPFM·LFM·PMHF
가 같이 무너지면 SPFM, 워치독과 우선순위 역전은 먼저 시간이 도달하는 쪽(정지 15 ms <
워치독 20 ms)이 래치된다. 래치 중에는 다른 조건이 겹쳐도 새 탐지로 세지 않는다.

⑤ **잠재 다중점 결함은 주기 LFT 가 본다** — 비교기가 조용히 죽어도 정상 경로는
멀쩡해 보인다. 50 ms 주기 잠재 고장 시험이 2 ms 만에 판정해 2~51 ms 안에 잡고,
LFM 95.27 %(≥ 60 %)로 커버리지를 지탱한다.

⑥ **공통 원인 이득 오차는 이 모델이 못 본다** — 두 경로가 같은 방향으로 7 % 기울면
정합·교차검사·같은 레퍼런스 어느 것도 울리지 않는다. 독립 기준이나 공통 원인 방지
설계 없이는 구분할 수 없어 의도된 한계(0/200)로 게이트에 고정했다.

## 한계

- 실제 차량·ECU·ISO 26262 적합성 인증·FMEDA 실측이 아니라 표준 라이브러리 합성
  시뮬레이션이다. 시간 상수·고장률(FIT)·DC 는 합성 값이고 ASIL B 목표 수치(SPFM ≥ 90 %·
  LFM ≥ 60 %·PMHF < 1e-7/h)는 스타일 참고용이다.
- 안전 메커니즘은 단순화한 1차 시간 모델이다 — 진단 주기·디바운스·버스 지연(3 ms)·
  액추에이터 지연(12 ms)·드라이버 주기(2 ms) 양자화뿐이고, 하드웨어 아키텍처(FMEDA의
  안전 메커니즘 분해·DIA)와 소프트웨어 흐름은 모델링하지 않았다.
- 결함 주입은 시간·설정·커버리지 수준(디바운스·지연·DTI·워치독 서비스·E2E 지연/CRC·
  태스크 스케줄·리던던트 경로·DC)이다. 전기적 결함(단락·개방)과 ADC·물리 신호는 다른
  편(#8)의 범위다.
- E2E 는 CRC·지연·타임아웃 3값만 보고 카운터·시퀀스·데이터 ID 는 다루지 않았다.
- PMHF 는 합성 λ·DC 곱셈으로 계산했고 신뢰도 예측(FMEDA 도구) 절차를 재현하지 않았다.
- 공통 원인 이득 오차(×1.07)는 의도된 한계(0/200)다. 랜덤 퍼징·다중 결함 동시 주입은
  이번 편에 넣지 않았다.

## 실행

```bash
python3 experiments/vehicle_sw/ftti_safety_budget/ftti_sim.py \
    --json reports/vehicle-sw-ftti09/run.json            # ~27.5 s
python3 experiments/vehicle_sw/ftti_safety_budget/gate_ftti09.py \
    --from-json reports/vehicle-sw-ftti09/run.json \
    --gate-json reports/vehicle-sw-ftti09/gate.json \
    --txt reports/vehicle-sw-ftti09/gate-run.txt         # 625/625 PASS
python3 -m pytest tests/unit/test_ftti_safety_budget.py -q    # 120 passed
```
