# 차량 SW #1~#11 통합 회귀 매트릭스와 총결산 (차량 SW QA #12)

차량 SW QA 시리즈의 열두 번째 편이자 10/10 최종 완결편·`#1~#12` 총결산이다. 새로운 가상
시뮬레이션을 더하지 않고, 이미 쌓인 `experiments/vehicle_sw/*` 11개 모듈의 README·시뮬레이션
정의·게이트·단위 테스트·커밋 이력을 저장소 파일에서 직접 읽어 하나의 회귀 매트릭스로 묶는다.
실차·ECU·HIL 장비 없이 표준 라이브러리만으로 읽고 집계하는 개인 학습 기록의 요약이다.

## 구성

| 경로 | 역할 |
|---|---|
| `matrix.py` | 11개 모듈 발견(README 제목 `차량 SW QA #N`) · README 수치 파싱 · 시뮬레이션 모듈의 시나리오·한계 키 읽기 · 테스트 수집 수 계산 · `.git/logs/HEAD` 커밋 검증 · 합계·커버리지·추적성·다이제스트 |
| `run_matrix.py` | 통합 회귀 매트릭스 실행기 — `reports/vehicle-sw-summary12/run.json` 생성 |
| `gate_summary12.py` | 수치 계약 333개 검사 게이트 — `reports/vehicle-sw-summary12/run.json` · `gate.json` · `gate-run.txt` |
| `README.md` | 이 문서 |

### 읽어 오는 원천(리포 실제 파일)

- `experiments/vehicle_sw/*/README.md` — 편 번호·제목, 고정 시드, 게이트 합계·그룹, 단위
  테스트 수, 정상 오탐·탐지·복구·대조 오탐 수, 실행 시간, 고정 벡터.
- 시뮬레이션 모듈(`*_sim.py` · `fault_injection.py` · `e2e_profiles.py` · `flaky_model.py` ·
  `cross_sim.py`)의 `SCENARIOS`/`PATTERNS`/`SCENARIO_SPECS` — 시나리오 키와 의도된 한계 키.
- `tests/unit/test_*.py` — `def test_*` 함수 × `@pytest.mark.parametrize` 인자 수로 pytest 수집 수.
- `.git/logs/HEAD` — 기능 커밋 SHA와 제목(얕은 클론에서는 대장 SHA 만 검증).

## 통합 회귀 매트릭스 (#1~#11)

| # | 모듈 | 시드 | 시나리오 | 한계 | 탐지·재현 | 복구 | 게이트 | 테스트 | 실행(초) |
|---|---|---|---:|---:|---|---|---|---:|---:|
| 1 | can_fault_injection | 20261225 | 7 | 0 | 1,400/1,400 (100.0 %) | — | 38/38 | 29 | 13.0 |
| 2 | uds_diagnostics | 20261226 | 17 | 0 | 3,400/3,400 (100.0 %) | — | 90/90 | 75 | 0.26 |
| 3 | e2e_protection | 20261227 | 14 | 2 | 2,400/2,400 (100.0 %) | — | 115/115 | 69 | 5.1 |
| 4 | ota_rollback | 20261228 | 12 | 1 | 2,400/2,400 (100.0 %) | 2,200/2,400 (91.6667 %) | 106/106 | 93 | 13.4 |
| 5 | someip_sd | 20261229 | 15 | 1 | 2,800/2,800 (100.0 %) | 2,800/2,800 (100.0 %) | 176/176 | 147 | 1.6 |
| 6 | power_state_machine | 20261230 | 13 | 1 | 2,400/2,400 (100.0 %) | 2,400/2,400 (100.0 %) | 220/220 | 116 | 0.5 |
| 7 | time_sync_gptp | 20261231 | 13 | 1 | 2,400/2,400 (100.0 %) | 2,400/2,400 (100.0 %) | 242/242 | 124 | 12.8 |
| 8 | hil_sensor_plausibility | 20261232 | 15 | 1 | 2,800/2,800 (100.0 %) | 2,800/2,800 (100.0 %) | 502/502 | 140 | 63.0 |
| 9 | ftti_safety_budget | 20261233 | 13 | 1 | 2,400/2,400 (100.0 %) | 2,400/2,400 (100.0 %) | 625/625 | 120 | 27.5 |
| 10 | flaky_delta_debug | 20261234 | 13 | 1 | 261/2,400 (10.875 %) | — | 731/731 | 193 | 4.2 |
| 11 | cross_domain_e2e | 20261235 | 13 | 1 | 2,400/2,400 (100.0 %) | 2,400/2,400 (100.0 %) | 536/536 | 227 | 29.3 |

- 시드 20261225~20261235는 편 번호 순서와 1:1로 연속이다.
- #10은 플레이키 재현율(10.875 %)이 탐지율과 다른 지표라 합계에서 따로 센다.
- #4의 의도된 한계(`double_fault_both_slots_unbootable`)는 탐지 200/200이지만 자동 복구 0/200이다.

## 총결산

| 항목 | 실측 |
|---|---|
| 모듈 | 11개(#1~#11) + 총결산 #12 = 12편 |
| 시나리오 | 145종(탐지 대상 136 · 의도된 한계 10) |
| 의도된 한계 | 10종 × 200회 = 2,000회 — 탐지 200(#4) · 미탐 1,800 |
| 결함 시행 | 27,200회(탐지 대상 136종 × 200회) |
| 탐지(100 % 모듈 10개) | 24,800/24,800 (100.0 %) · 같은 시드 대조 27,600회 오탐 0 |
| 플레이키 재현(#10) | 261/2,400 (10.875 %) |
| 정상 오탐 | 6,000회 오탐 0/6,000 (0.0 %) |
| 복구(7개 모듈) | 17,400/17,600 (98.8636 %) · 자동 복구 대상 17,400/17,400 (100.0 %) |
| 게이트 | 3,381/3,381 PASS — 12그룹(codec 250 · scenario 1,630 · contract 462 · model 368 · normal 294 · protocol 162 · monitor 118 · ddmin 35 · replay 34 · control 17 · isotp 9 · adapter 2) |
| 단위 테스트 | 1,333개 |
| 시뮬레이션 실행 | 합 170.66초 · 최대 #8 hil_sensor_plausibility 63.0초 |

## 게이트 (333/333 PASS)

| 그룹 | 검사 수 | 내용 |
|---|---:|---|
| contract | 10 | 스키마·제목·설정·모듈 수·ISO 시각 |
| traceability | 108 | 편 번호·시드 연속, 파일 4개 존재·경로·SHA-256, 커밋 대장·git 이력, 발견 11+자기 |
| coverage | 136 | 모듈별 시나리오·한계 키·벡터·탐지·복구·정상·대조·테스트 수, 커버리지 110/110 필드 |
| performance | 19 | 모듈별 실행 시간, 파싱 예산 30초·합계 예산 300초 |
| determinism | 8 | 두 번 빌드 다이제스트 일치, 모듈·시나리오 순서 |
| aggregate | 47 | 총결산 34항목 + 게이트 그룹 12 + 그룹 목록 |
| replay | 5 | run.json 에서 다이제스트·합계·커버리지·게이트 그룹 재계산 |

- 파싱 성능: 파일 44개 · 1,475,333바이트 · 약 0.13초(예산 30초).
- 결정론: 두 번 빌드한 다이제스트가 같은지 비교한다(`8ad4a2117a0b…`).

## 실행

```bash
python3 experiments/vehicle_sw/regression_matrix_summary/run_matrix.py \
    --json reports/vehicle-sw-summary12/run.json            # ~0.2 s
python3 experiments/vehicle_sw/regression_matrix_summary/gate_summary12.py \
    --from-json reports/vehicle-sw-summary12/run.json \
    --gate-json reports/vehicle-sw-summary12/gate.json \
    --txt reports/vehicle-sw-summary12/gate-run.txt         # 333/333 PASS
python3 -m pytest tests/unit/test_regression_matrix_summary.py -q   # 106 passed
```

## 한계

- 실제 차량·ECU·HIL 실측이 아니라 합성 시뮬레이션 11편의 README·소스·테스트를 읽어 집계한
  것이다. 시뮬레이션 자체를 다시 돌리지 않고 각 편이 남긴 실측 기록(README)과 게이트 계약을
  대조하므로, 기록이 틀리면 이 요약도 같은 틀린 값을 비춘다.
- 커밋 이력은 얕은 클론에서 `.git/logs/HEAD` 가 없으면 대장 SHA 만 검증한다(git-log 모드
  여부를 `traceability.git_history_mode` 에 남긴다).
- 단위 테스트 수집 수는 `def test_*` 함수와 `parametrize` 인자 수를 곱해 계산한다 — 클래스
  기반 테스트나 fixture 파라미터를 쓰는 테스트 파일이 추가되면 다시 맞춰야 한다.
- #1~#11 의 탐지율·복구율은 각 편의 합성 임계·시간 상수에 의존하며, 실제 차량·ISO 26262
  인증·AUTOSAR 적합성 검증과 무관하다.
