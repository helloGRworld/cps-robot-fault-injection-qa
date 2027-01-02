# experiments — 실험 인덱스

시나리오(`tests/scenarios/`)가 고정하는 판정과 별개로, 각 실험의 질문·방법·실측 수치는 폴더별 README에 있다.
모든 스크립트는 저장소 루트에서 실행하고, 산출물은 `reports/`(gitignore 대상)에만 쓴다.

- 이전 상세 기록(실험별 결과 표·가정·해석): [docs/EXPERIMENTS_LOG.md](../docs/EXPERIMENTS_LOG.md)
- 실험 범위 구분: [README.md](../README.md)

## 최상위 스크립트

| 스크립트 | 하는 일 |
|---|---|
| [`s2_x_s3_combination.py`](s2_x_s3_combination.py) | 유실×지터 격자를 시드 반복으로 훑어 오탐률 측정 |
| [`gate.py`](gate.py) | 오탐·감지·반응·콜드스타트 검사를 시드 묶음으로 돌려 CI 게이트 판정 |
| [`gate_verdict.py`](gate_verdict.py) | 낮 게이트·야간 게이트 판정을 세 값(PROVEN/REFUTED/UNDECIDED)으로 통일 |
| [`verdict_audit.py`](verdict_audit.py) | 통일 판정이 기존 규칙과 어떻게 다른지 감사 |
| [`replay.py`](replay.py) | 실패 시드를 같은 조건으로 다시 돌려 패킷 타임라인·판정 사유 출력 |
| [`mutants.py`](mutants.py) | 안전 코어 뮤턴트 8종을 심어 스위트가 잡는지 확인 |
| [`suite_cost.py`](suite_cost.py) | 테스트별 방어당 비용(µs/킬)으로 스위트 축소안 계산 |
| [`defense_gate.py`](defense_gate.py) | 최소 세트 이름 고정·뮤턴트 검출·예산 게이트 |
| [`history_pairs.py`](history_pairs.py) | 상태 지속성·Paired History·묵은 명령 재생 검증 |
| [`jitter_probe.py`](jitter_probe.py) | 스레드 깨어남 지연(jitter) 분포 측정 |
| [`nightly_gate.py`](nightly_gate.py) | 컨테이너 E2E 반복 실행 → 회귀/오탐 분리·시간 문턱·증적 |
| [`e2e_artifacts.py`](e2e_artifacts.py) | E2E 실행별 증적 보존·정리와 manifest |
| [`default_contract.py`](default_contract.py) | `BridgeConfig()` 기본값 계약 검사 |
| [`quarantine.py`](quarantine.py) | 간헐 실패 격리 목록과 야간 게이트 연계 |
| [`ci_summary.py`](ci_summary.py) | CI 산출물을 GitHub Actions Job Summary 표로 접기 |

## `wireless/` — 무선 FW QA

| 폴더 | 내용 |
|---|---|
| [`wireless-layer-qa/`](wireless/wireless-layer-qa/README.md) | #1~#5 레이어·해제 순서·재키잉 PN·저전력 GTK·로밍 |
| [`day6/`](wireless/day6/) | 지터·버스트 유실과 SDK 타임아웃 |
| [`day7/`](wireless/day7/README.md) | OTA 롤백·시큐어부트 |
| [`day8/`](wireless/day8/README.md) | STRIDE/TARA 위협 모델 |
| [`day9/`](wireless/day9/README.md) | 상태 지속성·paired history |
| [`day10/`](wireless/day10/README.md) | 72 h 번인·워치독 리셋 분류 |
| [`day11/`](wireless/day11/README.md) | RF 혼잡·간섭 분류 |
| [`day12/`](wireless/day12/README.md) | 호스트 버스 경합·로그 시각 동기 |
| [`day13/`](wireless/day13/README.md) | HIL 자동화 벤치 |
| [`day14/`](wireless/day14/README.md) | Wilson CI 릴리스 게이트 |
| [`day16/`](wireless/day16/README.md) | 순차 검정·alpha spending |
| [`day17/`](wireless/day17/README.md) | 다중 지표 × 순차 검정(Bonferroni·Holm·BH) |
| [`day18/`](wireless/day18/README.md) | 비정상·비독립 HIL 스트림 순차 게이트 |
| [`day19/`](wireless/day19/README.md) | 과대산포 보정(베타-이항) 게이트 |
| [`day20/`](wireless/day20/README.md) | 수축 ρ̂(계층 EB)·버스트 선택 2단 확인 |
| [`day21/`](wireless/day21/README.md) | alpha spending 재설계(OBF·Pocock) |
| [`day22/`](wireless/day22/README.md) | EB-X·버스트 선행 적응 소비 |
| [`day23/`](wireless/day23/README.md) | 드리프트 인식 가드(기울기 스크린) |
| [`day24/`](wireless/day24/README.md) | 기저율 조건부 드리프트 스크린 |
| [`day25/`](wireless/day25/README.md) | 드리프트 공분산 보완·순위/런 스크린 |
| [`day26/`](wireless/day26/README.md) | 드리프트 EB-X 사전분포·평균(z²) 스크린 |
| [`day27/`](wireless/day27/) | 2단 열쇠·조건부 평균 z² 경계 지도 |
| [`day28/`](wireless/day28/README.md) | 후보 제외 드리프트 지도·상한 |
| [`day29/`](wireless/day29/README.md) | 적응 배수·버스트 스위치 |
| [`day30/`](wireless/day30/README.md) | 조건부 드리프트 가드·미세 드리프트 스크린 |
| [`day31/`](wireless/day31/README.md) | 수준 돌출 통계·열별 조건부 가드 |
| [`day32/`](wireless/day32/README.md) | 후보 열 자기 시간 산포 조용 조건 |
| [`day33/`](wireless/day33/README.md) | 배경 비율 적응 문턱 |
| [`day34/`](wireless/day34/README.md) | 비율 앵커 경계표 |
| [`day35/`](wireless/day35/README.md) | 중앙값 로버스트 배경 산포·이른 열람 앵커 |
| [`day36/`](wireless/day36/README.md) | 늦은 열람 무이득 정지·KD2 이른 앵커 |

## `physical_ai/` — Physical AI QA · 로봇 QA

개요·공통 규칙은 [`physical_ai/README.md`](physical_ai/README.md)에 있다.

- 최상위 실험 스크립트: [`bottlenecks.py`](physical_ai/bottlenecks.py)(#17 3대 병목) · [`sysid_active.py`](physical_ai/sysid_active.py)(#18 SysID·도메인 랜덤화) · [`nonlinear_closed_loop.py`](physical_ai/nonlinear_closed_loop.py)(#19 비선형·부분 관측) · [`guard_aware_drift.py`](physical_ai/guard_aware_drift.py)(#20 감시 포함 DR·드리프트 보정) · [`constrained_recal.py`](physical_ai/constrained_recal.py)(#21 제약 조건부 재보정) · [`er_oracle_gate.py`](physical_ai/er_oracle_gate.py)(#22 ER 교차 검증) · [`wam_residual_gate.py`](physical_ai/wam_residual_gate.py)(#23 WAM 잔차 감시) · [`online_residual_calib.py`](physical_ai/online_residual_calib.py)(#24 온라인 공분산·AR(1)) · [`calib_budget_attribution.py`](physical_ai/calib_budget_attribution.py)(#25 캘리브레이션 예산·MYT) · [`lead_time_budget.py`](physical_ai/lead_time_budget.py)(#26 리드 타임 예산·기준선 수명) · [`cause_lead_time.py`](physical_ai/cause_lead_time.py)(#27 원인별 적응 리드 타임) · [`compound_refreeze.py`](physical_ai/compound_refreeze.py)(#28 드리프트 위 계단·재동결) · [`freeze_drift_est.py`](physical_ai/freeze_drift_est.py)(#29 동결 중 드리프트 추정) · [`min_visible_track.py`](physical_ai/min_visible_track.py)(#30 최소 가시 시간·긴 창 기울기)

| 폴더 | 내용 |
|---|---|
| [`day31/`](physical_ai/day31/README.md) | 로봇 QA #31 창 앞 변화점 가드 |
| [`day32/`](physical_ai/day32/README.md) | 로봇 QA #32 조기 창 앞 가드 |
| [`day33/`](physical_ai/day33/README.md) | 로봇 QA #33 분산 보정 창 앞 가드 |
| [`day34/`](physical_ai/day34/) | 로봇 QA #34 동결 중 분산 재척도 |
| [`day35/`](physical_ai/day35/README.md) | 로봇 QA #35 큰 계단 기준선 승격 |
| [`day36/`](physical_ai/day36/README.md) | 로봇 QA #36 동결 시작 계단 승격 |
| [`day37/`](physical_ai/day37/README.md) | 로봇 QA #37 동결 시작 문의 단계 문턱 |
| [`day38/`](physical_ai/day38/README.md) | 로봇 QA #38 동결 시작 문의 연속 확인 |
| [`day39/`](physical_ai/day39/README.md) | 로봇 QA #39 승격 뒤 사후 확인·되돌림 |

## `vehicle_sw/` — 차량 SW QA

각 모듈 폴더의 README에 실행법과 결과가 있다.

| 편 | 모듈 | 내용 |
|---|---|---|
| 1 | [`can_fault_injection/`](vehicle_sw/can_fault_injection/README.md) | 가상 CAN 신호 결함 주입·Fail-safe |
| 2 | [`uds_diagnostics/`](vehicle_sw/uds_diagnostics/README.md) | UDS 진단 세션·DTC 디바운싱·NRC |
| 3 | [`e2e_protection/`](vehicle_sw/e2e_protection/README.md) | AUTOSAR E2E Profile 1·2·5 종단간 보호 |
| 4 | [`ota_rollback/`](vehicle_sw/ota_rollback/README.md) | OTA/부트로더 A/B 슬롯·안티롤백·전원 차단 복구 |
| 5 | [`someip_sd/`](vehicle_sw/someip_sd/README.md) | SOME/IP·SOME/IP-SD 프레이밍·구독·타임아웃 |
| 6 | [`power_state_machine/`](vehicle_sw/power_state_machine/README.md) | 전원 모드 상태머신 전이·랜덤 퍼징 |
| 7 | [`time_sync_gptp/`](vehicle_sw/time_sync_gptp/README.md) | gPTP 클록 오프셋·드리프트·비대칭 |
| 8 | [`hil_sensor_plausibility/`](vehicle_sw/hil_sensor_plausibility/README.md) | HIL 센서/액추에이터 플라우지빌리티 |
| 9 | [`ftti_safety_budget/`](vehicle_sw/ftti_safety_budget/README.md) | FTTI 안전예산·진단 커버리지 |
| 10 | [`flaky_delta_debug/`](vehicle_sw/flaky_delta_debug/README.md) | 플레이키 진단·시드 재현·ddmin |
| 11 | [`cross_domain_e2e/`](vehicle_sw/cross_domain_e2e/README.md) | CAN→게이트웨이→SOME/IP→UDS/DTC 크로스 도메인 |
| 12 | [`regression_matrix_summary/`](vehicle_sw/regression_matrix_summary/README.md) | #1~#11 통합 회귀 매트릭스 |
| 13 | [`someip_e2e_fanout/`](vehicle_sw/someip_e2e_fanout/README.md) | SOME/IP 페이로드 E2E·다중 컨슈머 팬아웃 |
| 14 | [`gw_routing_fault/`](vehicle_sw/gw_routing_fault/README.md) | 게이트웨이 라우팅 표·필터·우선순위 |
| 15 | [`uds_security_access/`](vehicle_sw/uds_security_access/README.md) | UDS 세션·SecurityAccess(0x27)·잠금 타이머 |
| 16 | [`uds_dtc_aging/`](vehicle_sw/uds_dtc_aging/README.md) | DTC 스냅샷·확장 데이터·에이징 카운터 |
| 17 | [`order_isolation_shuffle/`](vehicle_sw/order_isolation_shuffle/README.md) | 테스트 순서 셔플링·격리 |
| 18 | [`uds_reprogramming/`](vehicle_sw/uds_reprogramming/README.md) | UDS 재프로그래밍(0x34/0x36/0x37) |
| 19 | [`diag_firewall/`](vehicle_sw/diag_firewall/README.md) | 진단 방화벽·서비스 허용 목록·브리지 우회 |
| 20 | [`uds_io_routine/`](vehicle_sw/uds_io_routine/README.md) | UDS 0x2F·0x31 보안 레벨·선행 조건 |
| 21 | [`dem_permanent_dtc/`](vehicle_sw/dem_permanent_dtc/README.md) | DEM 영구 DTC·에이징 주기 백업·리셋 |
| 22 | [`season23_summary/`](vehicle_sw/season23_summary/README.md) | #13~#22 통합 회귀 매트릭스 |
| 23 | [`secoc_cmac/`](vehicle_sw/secoc_cmac/README.md) | SecOC CMAC·신선도·키 수명·재전송 |
| 24 | [`s3_testerpresent/`](vehicle_sw/s3_testerpresent/README.md) | S3 세션 타임아웃·TesterPresent(0x3E) |
| 25 | [`dem_priority/`](vehicle_sw/dem_priority/README.md) | DEM 이벤트 메모리 우선순위·포화 퇴출 |
| 26 | [`doip_routing/`](vehicle_sw/doip_routing/README.md) | DoIP 라우팅 활성화·논리 주소·KeepAlive |
| 27 | [`doip_identification/`](vehicle_sw/doip_identification/README.md) | DoIP 차량 식별·엔티티 상태 질의 |
| 28 | [`doip_diag_p2/`](vehicle_sw/doip_diag_p2/README.md) | DoIP 진단 라우팅·UDS P2/P2* 감독 |
| 29 | [`nm_busoff/`](vehicle_sw/nm_busoff/README.md) | CAN NM 상태 전이·버스오프 복구 |
| 30 | [`nm_contention/`](vehicle_sw/nm_contention/README.md) | 다중 노드 CAN NM 경합·NM PDU 비트 |
| 31 | [`canfd_supervision/`](vehicle_sw/canfd_supervision/README.md) | CAN FD 프레임 감독(BRS·ESI·CRC·DLC 패딩) |
| 32 | [`canfd_error_state/`](vehicle_sw/canfd_error_state/README.md) | CAN FD 오류 속박(TEC/REC·BUS_OFF·29비트 중재) |

## `static_analysis/` — 정적 분석 QA

- [`static_analysis/README.md`](static_analysis/README.md) — cppcheck·ruff·mypy·bandit CI 게이트, 래칫·버킷 예산·억제 대장·뮤테이션 비교
- [`gate_static.py`](static_analysis/gate_static.py) · [`baseline_ratchet.py`](static_analysis/baseline_ratchet.py) · [`bucket_budget.py`](static_analysis/bucket_budget.py) · [`suppression_ledger.py`](static_analysis/suppression_ledger.py) · [`mutation_compare.py`](static_analysis/mutation_compare.py) · [`c_mutation_compare.py`](static_analysis/c_mutation_compare.py) · [`static_junit.py`](static_analysis/static_junit.py)
- 결함/수정 샘플: [`c_samples/`](static_analysis/c_samples/) · [`python_samples/`](static_analysis/python_samples/) · [`mutation_samples/`](static_analysis/mutation_samples/)
