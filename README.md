# Embedded Fault-Injection QA

임베디드·로봇 시스템의 통신·센서·전원이 흔들릴 때 언제 멈추고 언제 사고가 나는지 장애 주입 시뮬레이션으로 재는 개인 프로젝트입니다. 무선 펌웨어, 차량 SW, 로봇/CPS, C++17 안전 모니터 네 영역을 아우릅니다.

> **AI 사용**: 코드 작성·리팩토링·실험 정리 과정에 AI 코딩 도구를 활용했습니다. 실험 결과와 수치는 저장소의 스크립트와 CI로 재현할 수 있습니다.

[![CI](https://github.com/helloGRworld/cps-robot-fault-injection-qa/actions/workflows/ci.yml/badge.svg)](https://github.com/helloGRworld/cps-robot-fault-injection-qa/actions/workflows/ci.yml)

Blog: <https://teo5.tistory.com> (Nodak's Lab)

## 요약

통신·센서·전원이 흔들릴 때 시스템이 어디서 무너지는지, 파라미터가 있는 결정론적 테스트 케이스로 주입해 수치로 찾고 통계 기반 CI 게이트로 고정한다. 대상은 로봇/CPS(ROS2 + MuJoCo), 무선 펌웨어 SIL, 차량 SW(가상 CAN·UDS·E2E·OTA·SecOC·DEM·DoIP·CAN NM), C++17 안전 모니터다.

> **구분**: 무선 FW QA 파트는 현업 경험을 바탕으로 한 내용이고, 로봇·Physical AI·ROS2/MuJoCo 파트와 차량 SW QA 파트는 개인 스터디에서 표준 라이브러리 합성 시뮬레이션 모델로 직접 구현·검증한 학습 기록이다. 실차·ECU·CANoe·AUTOSAR·ISO 26262 인증이나 실장비 측정 결과가 아니다.

- 같은 커밋·같은 시드면 같은 숫자가 나온다 — 시드·시뮬레이션 시계·전송 shim을 고정한다.
- 검증은 Python `pytest`, Robot Framework 시나리오, C++ GoogleTest로 한다. 최신 수치는 상단 CI 배지와 GitHub Actions 실행 로그 참고.

### 핵심 성과

| 영역 | 하는 일 | 대표 결과 | 경로 |
|---|---|---|---|
| 로봇·CPS 통신 장애 주입 | 지연·유실·핸드오버·버스트·드리프트를 고정 시드로 주입 | 핸드오버 최대 간격 900 ms | `sim/` · `fault_injector/` · `tests/scenarios/` |
| 무선 FW QA | 레이어·전원·로밍·OTA·HIL·통계 게이트를 합성 스트림으로 검증 | OBF 경계 오탐 2.3 % | `experiments/wireless/` |
| 차량 SW QA | 가상 CAN·UDS·E2E·OTA·SecOC·DEM·DoIP·CAN NM 결함을 합성 모델로 주입 | 결함 16종 전량 탐지 | `experiments/vehicle_sw/` |
| Physical AI QA · 안전 모니터 | Real-to-Sim 경계·SysID·드리프트 감지·재보정, C++17 안전 상태기계 | 경계 커버리지 79.6 % | `experiments/physical_ai/` · `cpp/safety_monitor/` |

표의 숫자는 영역별 대표 실험에서 가져왔다. 회귀 게이트·야간 판정·정적 분석을 포함한 전체 결과는 [experiments/README.md](experiments/README.md) 인덱스와 각 모듈 README, [docs/EXPERIMENTS_LOG.md](docs/EXPERIMENTS_LOG.md)에 있다.

### 빠른 실행

```bash
# Python — 단위·폐루프·실험·계약 E2E
python3 -m pip install -r requirements.txt
python3 -m pytest

# C++17 안전 모니터 — GoogleTest (GTest 가 없으면 FetchContent 로 자동 다운로드)
cmake -S cpp/safety_monitor -B cpp/safety_monitor/build -DCMAKE_BUILD_TYPE=Release
cmake --build cpp/safety_monitor/build
ctest --test-dir cpp/safety_monitor/build --output-on-failure
```

---

## 1. 개요

차량 ECU·무선 펌웨어·모바일 로봇·안전 모니터는 통신·센서·전원이 흔들릴 때 실패한다. 지연 스파이크, 패킷 유실, 재결합(rejoin), 세션·전원 전환 상황에서 시스템은 명령을 놓치고, 옛 명령을 다시 실행하고, 위치 추정이 틀어져 미션을 실패한다. 이런 장애는 실기에서 재현하기 어렵다 — 발생 시점이 비결정적이고, 재현 조건과 증거를 남기기 어렵다.

이 저장소는 장애를 파라미터가 있는 결정론적 테스트 케이스로 주입해 성능이 무너지는 경계값을 수치로 찾고, 그 수치를 통계 게이트로 CI에 고정한다.

- 대상 코드는 고치지 않는다. 주입기는 경계 계층(제어기와 로봇 사이의 토픽 경로, 전송·레이어 경계)에만 끼어든다.
- 같은 커밋·같은 시드면 같은 숫자가 나온다. 안전 판정은 시뮬레이션 시계만 본다.
- 모든 실행이 시드·파라미터·궤적·이벤트 로그와 JUnit XML을 남긴다.
- 안전 코어는 stdlib만 쓰고, CI는 ROS2 없이 단위·폐루프·프로토콜 계약을 검사한다. 실제 ROS2 흐름은 컨테이너 프로브가 확인한다.

---

## 2. 로봇/CPS 축 — 통신 장애 주입 시나리오 6종 (시뮬레이션 결과)

시나리오는 Robot Framework 문장으로 남고, 판정은 각 스위트의 `Should Be ...` 가 한다. 아래 숫자는 `python3 -m robot tests` 로 그대로 재현된다(0.3 m/s · 하트비트 100 ms · Watchdog 500 ms).

| # | 시나리오 | 질문 | 측정 결과 |
|---|---|---|---|
| 01 | 기준선 주행 | 같은 조건에서 무엇이 "정상"인가 | 4 s 주행 **1.1686 m** · 도착 간격 100 ms · 40/40 전달 · 안전정지 0 |
| 02 | 지연 지터 | 평균이 멀쩡한 링크가 왜 위험한가 | 간격 360 ms · 평균 125 / p95 **400 ms** · 재정렬 9건 · **정지 0회** (평균은 정상 범위지만 p95가 크다) |
| 03 | Wi-Fi 핸드오버 | 40/40 전달인데 로봇이 멈췄다 — 오탐인가? | 최대 간격 **900 ms** · 재결합 **batch 8** · 재정렬 8 · **오탐 정지 1회** · 1.0626 m (−0.11 m) |
| 04 | RF 간섭 버스트 | 유실률이 같은데 왜 하나는 서고 하나는 달리나 | 연속 유실 **6** vs 균일 3 · 42.5 % · **정지 3회** · 1.0172 m |
| 05 | 센서 드리프트 | 안전정지 없이 실패하는 모드 | odom 오차 rms **46.4 mm** / 최대 80 mm · 정지 0 · **물리 bit 동일** (위치 오차만 커진다) |
| 06 | 상태 지속성·이력 검증 | 잠깐 안 보였다 돌아왔을 때 상태가 남는가, 과거가 미래를 바꾸는가 | 단절 중 E-Stop 래치 유지 · 정지 중 인가 **0.000 m/s** · 자세 점프 6.1 mm · **k/3 = 3/3** · 같은 자세·다른 이력의 이후 궤적 **비트 동일** · 묵은 명령 재생 **1건 → 가드 0건** |

세 실패 모드는 모두 "전달률 100 %" 같은 상위 모니터를 통과한다. 평균 지연이 아니라 p95(03), 유실률이 아니라 연속 유실 길이(04), 안전정지 여부가 아니라 odom 드리프트(05)가 실패를 갈랐다.

---

## 3. 아키텍처 요약

```text
제어기 ──/cmd_vel_in──▶ [프록시: 지연·유실·잡음] ──/cmd_vel──▶ 브리지 코어 ──▶ MuJoCo 로봇
   ▲                     (fault_injector/)          Watchdog·E-Stop        (sim/)
   │                                                       │
   └──/odom_faulty · /scan_faulty ◀── /odom · /scan ───────┘
        /estop · /estop_state  ← 안전 채널은 주입을 우회한다 (구조적 무손실)
```

- **① 오케스트레이션** Robot Framework(`tests/scenarios`) · pytest(`tests/unit`) · 실험(`experiments/`)
- **② 장애 주입** 패킷 단위 코어(`FaultInjector`) + 시간 의존 프로파일(핸드오버·버스트·드리프트)
- **③ 로봇** MuJoCo 차동구동 + 181빔 LiDAR, ROS2 브리지(안전 코어는 rclpy 밖)
- **④ 증적** RF report/log · JUnit XML · 궤적·지연 PNG · 게이트 JSON
- **⑤ 같은 안전 규칙의 C++17 구현** `cpp/safety_monitor/` — 워치독·관절 한계·접촉 디바운스/히스테리시스·E-stop 래치·안전 리셋

전체 다이어그램, 컴포넌트 계약, 결정론 설계, 트러블슈팅은 **[docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)**.

---

## 4. 실행 가이드

### 4.1 설치 (로컬 · CI 공통)

```bash
python3 -m pip install -r requirements.txt     # mujoco · numpy · matplotlib · robotframework · pytest · pyyaml
```

Python 3.12 · MuJoCo 4.x · Robot Framework 7.5 · pytest 9 에서 검증했다. ROS2 가 없어도 아래 헤드리스 경로는 전부 돈다.

### 4.2 빠른 확인

```bash
python3 -m pytest -q                                   # 단위·폐루프·실험·계약 E2E
python3 -m robot tests                                 # 스모크 + 시나리오
python3 -m sim.ros2_bridge --demo watchdog             # Watchdog 자동 정지·복귀
python3 -m fault_injector.proxy_node --demo handover   # 오탐 정지 재현 (기준선과 나란히 출력)
python3 experiments/gate.py --rule unified --mode pr          # CI 게이트와 같은 PR 예산 25런 · PROVISIONAL
python3 reports/generate_report.py                     # 5시나리오 궤적·지연 PNG + 단일 HTML 리포트

# C++17 + GoogleTest 안전 모니터
cmake -S cpp/safety_monitor -B cpp/safety_monitor/build -DCMAKE_BUILD_TYPE=Release
cmake --build cpp/safety_monitor/build
ctest --test-dir cpp/safety_monitor/build --output-on-failure

# 무선 FW QA · Physical AI QA (각 폴더 README 에 실행법·결과표)
python3 experiments/wireless/wireless-layer-qa/gate.py        # 무선 레이어 6종 게이트 매트릭스
python3 experiments/wireless/day14/gate.py                    # 윌슨 CI 릴리스 게이트
python3 experiments/physical_ai/bottlenecks.py --json reports/physical-ai-day17/run.json
python3 experiments/physical_ai/gate.py --json reports/physical-ai-day17/run.json   # 16/16 GREEN
```

차트 PNG 는 무선 실험 폴더(`experiments/wireless/day*`)의 `gen_charts.py` 가 만들고, 로봇 5시나리오 리포트의 차트는 `reports/generate_report.py` 가 만든다. `reports/` 아래 `*.png` 는 gitignore 대상이다.

### 4.3 Docker — 실환경 ROS2 와 E2E

```bash
# 개발 셸 (ROS2 Humble + MuJoCo/OSMesa, ROS_DOMAIN_ID=42)
docker compose -f docker/docker-compose.yml build
docker compose -f docker/docker-compose.yml run --rm ros2-sim bash

# 컨테이너 안: 실제 rclpy 노드로 노드 기동
python3 -m sim.ros2_bridge --mode ros2 --node-name sim_bridge
python3 -m fault_injector.proxy_node --mode ros2 --demo handover   # /cmd_vel_in → /cmd_vel

# 실환경 E2E (브리지·프록시·모니터 3노드, ROS_DOMAIN_ID=43)
docker compose -f docker/docker-compose.yml --profile e2e run --rm e2e
```

`docker/e2e/run_e2e.sh` 는 환경을 보고 갈래를 고른다 — rclpy 가 있으면 실제 ROS2 프로브, 없으면 같은 4개 토픽 흐름을 스텁 프로토콜 계약(`tests/e2e`)으로 검사한다. `--print-plan` 으로 무엇이 돌지 먼저 볼 수 있고, rclpy 가 없는데 `--ros2-only` 면 exit 3(거짓 초록 금지).

프로브에 `--artifacts-dir` 를 주면 판정과 무관하게 증적 네 가지를 남긴다 — `probe.json`(판정 값) · `timeline.jsonl`(발견·주행·E-Stop·해제·판정의 시각) · `topics.json`(그 시점 ROS2 그래프) · `env.json`(ROS_DISTRO·RMW·DOMAIN_ID·CPU).

### 4.4 CI 구성

| 워크플로 | 트리거 | 도는 것 | 측정 |
|---|---|---|---|
| 회귀 | `push`·`pull_request` | `pytest` → `robot tests` → 게이트 25런 | 회귀 잡 **760 s** (2026-12-31 push 실행 · 설치 포함) |
| 컨테이너 스모크 | `push`·`pull_request` | `docker compose --profile e2e` 프로브 1회 | 잡 **약 60~70 s** (2026-12-29 push 67 s) |
| 야간 E2E 판정 | `schedule`(KST 04:00)·수동 | 흔들림 측정 → 컨테이너 프로브 **5회** → 판정·증적 | **PASS 5/5** · 뮤턴트 **4/5** 포착 |
| 야간 증명 | `schedule`(KST 04:00)·수동 | 게이트 **338런**(오탐 96 · 감지 96 · 지연 73 · 콜드스타트 73) · 세 값 판정 전부 PROVEN | **4/4 PROVEN → CERTIFIED** · 84.6 s |

증적(`pytest-junit.xml`·`robot/output.xml`·`gate.xml`)은 아티팩트로 올라가고, `experiments/ci_summary.py` 가 Job Summary 표로 접는다. 야간은 시드가 고정이라 같은 커밋이면 같은 판정이 나온다.

야간 E2E 판정(`experiments/nightly_gate.py`)은 스모크와 다르게 실패를 두 종류로 가른다 — 모든 실행에서 실패한 검사는 회귀(exit 1), 일부 실행에서만 실패한 검사는 격리 대상(exit 2). 실행마다 증적을 묶고, 통과한 실행은 요약만 남긴다(18,300 → 1,105 bytes, 94 % 절감).

---

## 5. 실험 스크립트와 결과

| 스크립트 | 질문 | 핵심 결과 |
|---|---|---|
| `experiments/s2_x_s3_combination.py` | 유실×지터 격자에서 오탐은 몇 %인가 | 유실 25 % · 지터 ±200 ms 경계에서 오탐이 절반 |
| `experiments/gate.py` | 그 확률을 CI 의 통과/실패로 바꾸면 | 오탐 ≤ 5 % · 감지 ≥ 90 % · 반응 p95 ≤ 0.75 s · 콜드스타트 ≤ 1 cm |
| `experiments/replay.py` | 빨간불 시드에서 **무슨 일이** 있었나 | 판정 4종(DETECTED / MISSED_BREACH / EARLY_TRIP / NOT_EXERCISED) + 패킷별 타임라인 |
| `experiments/mutants.py` | 안전 코어 한 줄을 망가뜨리면 스위트가 잡는가 | 뮤턴트 **8/8 killed** (M07·M08 은 각각 테스트 1개만이 잡음) |
| `experiments/suite_cost.py` · `defense_gate.py` | 스위트를 줄이면 무엇을 잃는가 | 방어당 비용으로 정렬한 최소 세트 + 이름 고정 게이트 |
| `experiments/history_pairs.py` | 끝난 정지가 되살아나는가, 과거가 미래를 바꾸는가 | 재생 **1건(0.72 s 묵음) → 가드 0건** · 쌍둥이 세계 궤적 **비트 동일** · k/3 = 3/3 |
| `experiments/default_contract.py` · `quarantine.py` | 기동 기본값 계약과 간헐 실패는 어떻게 지키나 | 계약 검사 8/8 · 뮤턴트 **8/8 검출** · 14밤 빨간불 9 → 4밤 · 회귀 은폐 0건 |
| `experiments/gate_verdict.py` · `verdict_audit.py` | 두 게이트의 판정을 세 값으로 통일하면 | 낮 25런 PROVISIONAL(6.4 s) · 밤 338런 **CERTIFIED**(84.6 s) |
| `qa/regression_diff.py` | 두 게이트 실행(gate.json)이 달라졌다면 무엇이 왜 달라졌나 | 회귀·개선·사라짐·신규 판정 + Wilson 95 % CI 겹침(잡음 범위) + 비교 가능 판정(config_diff·시드 수) · 50 경계 테스트 |
| `experiments/wireless/wireless-layer-qa/` | 무선 4계층·해제 순서·재키잉 PN·저전력 GTK·로밍의 판단 지점은 어디인가 | 참조 변형 6/6 · Kr00k류 제로키 프레임 **9,347 → 0** |
| `experiments/wireless/` (`day*` 폴더별 README) | 지터·버스트 유실, OTA/시큐어부트, STRIDE/TARA, 영속성, 72 h 소크, RF 혼잡, 호스트 버스·로그 동기, HIL 자동화, 윌슨 CI 게이트 | OTA 브릭 **0/2000** · HIL 재시도 한도 **730 ms** · 윌슨 0/189 → 2.0 % **20.3분** |
| `experiments/wireless/` (`day*` 폴더별 README) | 여러 번 열람·여러 지표·비정상 스트림에서 α 를 예산 안에 두려면 | OBF **2.3 %**·Pocock **2.1 %**(무보정 15.6 %) · M=12 경계 FWER 61.5 → **2.4 %** |
| `experiments/vehicle_sw/` | 가상 CAN·UDS·E2E·OTA·SOME/IP·gPTP·HIL·FTTI·SecOC·DEM·DoIP·CAN NM | 지속 확장 — 누적 집계는 각 모듈 README·CI 로그 참고 |
| `experiments/physical_ai/` | 피지컬 AI QA 의 데이터·실시간·평가 병목, SysID·DR·비선형·드리프트 감지·제약 재보정 | 경계 커버리지 **79.6 %** · TTC+워치독 **0/40** · 비선형 DR **92.0 %** · 재보정 56.0 → **69.6 %** |
| `cpp/safety_monitor/` | 안전 감시 규칙을 C++17 상태기계로 옮기면 | 워치독 · 관절 한계 · 접촉 디바운스/히스테리시스 · E-stop 래치 · 안전 리셋 — GoogleTest 스위트 |
| `reports/generate_report.py` | 5시나리오를 한 장으로 | 궤적 비교·지연 히스토그램 PNG + PNG 를 품은 단일 HTML |

리포트가 데이터에서 계산한 문장의 예: "지터의 평균 지연은 125 ms 로 핸드오버 94 ms 보다 크지만 p95 는 400 vs 620 ms — 정지를 가른 쪽은 p95였다."

로봇 QA(World Action Model 예측 잔차 감시·온라인 캘리브레이션·적응 리드 타임·드리프트 재동결·큰 계단 기준선 승격·동결 시작 승격·관측 나이 단계 문턱·연속 확인)와 정적 분석 QA(`experiments/static_analysis/` — cppcheck·ruff·mypy·bandit CI 게이트)을 포함한 무선 FW QA · Physical AI QA · 차량 SW QA 의 전체 결과 표와 모델 가정은 각 모듈 README, [docs/EXPERIMENTS_LOG.md](docs/EXPERIMENTS_LOG.md)(실험 기록 아카이브), 블로그 <https://teo5.tistory.com>에 정리했다.

---

## 6. 디렉터리

```text
cps-robot-fault-injection-qa/
├── sim/                       MuJoCo 차동구동 모델·물리 루프·ROS2 브리지(안전 코어 포함)
├── fault_injector/            패킷 주입기 코어 · 전송 shim · ROS2 프록시 · 시간 의존 프로파일
├── tests/
│   ├── unit/                  pytest — 코어·폐루프·실험·무선·피지컬 AI·차량 SW·도구
│   ├── scenarios/             RF 시나리오 01~06
│   ├── smoke/                 RF 스모크
│   ├── e2e/                   rclpy 없는 프로토콜 계약 + Docker·야간 게이트 자산 검사
│   ├── keywords/ · resources/ RF 커스텀 키워드 · 공용 변수
├── experiments/               게이트·리플레이·뮤턴트·비용·상태 지속성·이력 검증
│   ├── wireless/              무선 FW QA SIL 시뮬레이터와 통계 게이트 (하위 `day*` 폴더별 README)
│   ├── physical_ai/           피지컬 AI QA + 로봇 QA (경계·SysID·DR·드리프트 감지·재동결·기준선 승격·동결 시작 승격)
│   ├── vehicle_sw/            차량 SW QA (가상 CAN·UDS·E2E·OTA·SecOC·DEM·DoIP·CAN NM)
│   └── static_analysis/       정적 분석 QA — cppcheck·ruff·mypy·bandit CI 게이트 (결함 샘플·래칫·억제 대장·뮤테이션 비교)
├── cpp/safety_monitor/        C++17 + GoogleTest 안전 감시 미니 모듈 (헤더·구현·테스트·README)
├── qa/ · contracts/           게이트 정책 · 격리 목록 · 타이밍 예산 · 실행 비교(regression_diff.py) · 안전 기본값 계약
├── reports/                   리포트 생성기 + 산출물(gitignore)
├── docker/                    Dockerfile · compose · e2e/ (실환경 프로브·실행 스크립트)
├── docs/ARCHITECTURE.md       계약·결정론·검증 설계·트러블슈팅
├── docs/EXPERIMENTS_LOG.md    실험 상세 기록 아카이브
└── .github/workflows/         ci.yml(회귀·컨테이너 스모크·야간 E2E 판정·야간 증명) · static-analysis.yml(정적 분석)
```

---

## 7. 진행 로그 (초기 10일 로드맵 + 이후 확장)

| Day | 추가한 것 | 증거 |
|---|---|---|
| 1 | 저장소 뼈대·아키텍처·Docker(ROS2 Humble + MuJoCo/OSMesa) | `docker compose build` |
| 2 | MJCF 차동구동 모델 + 헤드리스 물리 루프 | 직진 0.577 m vs 해석 0.60 m · 폐합오차 7 mm · 17× 실시간 |
| 3 | ROS2 브리지(안전 코어·Watchdog·E-Stop) + CLI | 정확히 0.500 s 트리거 · E-Stop 중 명령 11/11 차단 |
| 4 | 지연·유실·잡음 주입 엔진 + 인메모리 shim + ROS2 프록시 | 일정 지연은 Watchdog 을 울리지 않는다 · NaN 100 % 유실 스윕 |
| 5 | 핸드오버·버스트·드리프트 프로파일 | 오탐 정지 1회 · 연속 유실 6 · 드리프트 rms 46.4 mm |
| 6 | Robot Framework 키워드 계층 | 키워드 = CLI 동일 수치(1.1686 m) |
| 7 | 5대 시나리오 (01~05) | 19 테스트로 위 표의 숫자를 고정 |
| 8 | 리포트 생성기 (궤적·지연·요약) | 단일 HTML · 데이터에서 계산한 문장 |
| 9 | pytest 유닛 정리 + GitHub Actions CI | 128 → 174 테스트 · PR 25런 / 야간 232런 |
| 10 | ROS2 E2E(스텁 계약 + 컨테이너 프로브) · 상태 지속성·이력 검증 · 문서 | 23 E2E · 시나리오 06 · **묵은 명령 재생 결함 발견** |
| 14 | 컨테이너 E2E → 야간 회귀 게이트(증적·지터 문턱·다회 판정) | 흔들림 p99 **2.95 ms** · 뮤턴트 **4/5** · 증적 **94 % 절감** |
| 확장 | 안전 기본값 계약 · 간헐 실패 격리 · 세 값 판정 통일 | 계약 8/8 · 14밤 빨간불 9 → 4밤 · 야간 338런 CERTIFIED |
| 확장 | 무선 FW QA — 레이어·전원·OTA·보안·소크·혼잡·HIL·윌슨 게이트 | Kr00k 9,347 → 0 · OTA 브릭 0/2000 · HIL 730 ms |
| 확장 | 무선 FW QA — 순차 검정·과대산포·EB-X·드리프트 가드·수준 돌출·배경률 격자·로버스트 산포 | OBF 2.3 %·Pocock 2.1 % · M=12 FWER 2.4 % |
| 확장 | Physical AI QA — 경계·SysID/DR·비선형·드리프트 감지·제약 재보정 | 커버리지 79.6 % · DR 92.0 % · 재보정 56.0 → 69.6 % |
| 확장 | 차량 SW QA — 가상 CAN·UDS·E2E·OTA·SOME/IP·gPTP·HIL·FTTI·SecOC·DEM·DoIP·CAN NM | 지속 확장 — 누적 집계는 `experiments/vehicle_sw/` 모듈별 README 참고 |
| 확장 | 로봇 QA — 동결 시작 승격·관측 나이 단계 문턱·연속 2회 확인 | 3.0σ 두 번째 계단 late2 25.77 → 0.18 % · 단일 2.5σ 알람 1.62 → 0.72 % |
| 확장 | `cpp/safety_monitor` — C++17 + GoogleTest 안전 모니터 | `ctest` 전체 통과 (실행 로그 참고) |

---

## 8. 설계 메모

1. **결정론적 재현.** 시드·시뮬레이션 시계·전송 shim 세 가지로 비결정적 필드 장애를 CI에서 도는 결정론적 검사로 만들었다.
2. **판단 근거를 수치로 남긴다.** 평균 지연이 아니라 p95, 유실률이 아니라 연속 유실 길이, 안전정지 0회가 아니라 odom 드리프트를 본다. 셋 다 "전달률 100 %" 모니터를 통과하는 실패 모드다.
3. **안전 코어를 rclpy 밖에 둔다.** 안전 코어(stdlib) / 전송(5메서드 덕 타이핑) / ROS2 어댑터로 나눠, ROS2가 없는 환경에서도 단위 테스트 스위트가 약 11~12분에 돌고 같은 코어가 컨테이너 실환경 프로브에서 그대로 쓰인다.
4. **E2E를 두 갈래로 나눈다.** 스텁 계약 테스트는 토픽 이름·메시지 필드·QoS 상수·안전정지 전파를 실제 변환 코드로 검사하고, 컨테이너 프로브는 DDS로 4토픽 흐름을 확인한다. rclpy가 없으면 exit 3으로 끝나 건너뛴 검사가 초록으로 읽히지 않게 한다.
5. **RNG 스트림을 분리한다.** 채널×목적별 RNG 스트림 분리, 해시 기반 스케줄 지터, 합성 순서 보존으로 "지연만 바꿨는데 잡음까지 달라져 결과를 못 믿는" 상황을 없앴다.
6. **기본값은 건드리지 않는다.** 해제 뒤 묵은 명령이 로봇을 재출발시키는 경로를 상태 지속성·이력 검증이 잡았고(0.72 s 묵음 · 0.163 m), 전송 가드가 0.007 m로 줄였다. 기존 기준선 수치를 흔들지 않으려고 가드는 옵션으로 두고 실험에 증거를 남겼다.
7. **CI 예산을 나눴다.** PR은 25런(10 s)으로 빠르게, 야간은 Wilson 95 % 구간이 기준을 통과할 수 있는 최소 시드(338런)로 돌린다. 72·36 시드로는 `--rule bound`가 구조적으로 통과 불가라는 것을 계산으로 보이고 시드를 재산정했다.
8. **반복 열람을 오류 예산에 포함한다.** 같은 CI를 배치마다 다시 볼 때 경계 빌드의 오탐이 15.6 %로 늘어나는 것을 계산으로 보이고, OBF/Pocock alpha spending과 Bonferroni/Holm/BH(FDR)로 지표 12개 × 열람 8회에서도 오류 예산을 지켰다(OBF 2.3 %, M=12 FWER 2.4 %).
9. **같은 안전 규칙을 C++ 상태기계로 옮겼다.** `cpp/safety_monitor`는 워치독 timeout, 관절 한계(포함 경계), 접촉 디바운스+히스테리시스, E-stop 래치와 "위반이 살아 있으면 거부되는 리셋"을 C++17 상태기계로 구현하고 GoogleTest로 고정한다. 스레드·벽시계 없는 순수 코어다.

---

## 9. 한계

- 무선 링크 자체(802.11 재전송·로밍 시간)는 재현하지 않는다 — 애플리케이션 계층 주입과 프로파일 파라미터로 근사한다.
- 스텁 E2E는 QoS를 집행하지 않고 상수만 고정한다(실제 동작은 컨테이너).
- 로봇/CPS 축의 실기 하드웨어 검증은 다음 단계다. 브리지의 `ROS2BridgeNode`가 그 자리를 비워 두었다.
- `cpp/safety_monitor`는 순수 상태기계 코어이며 실기 드라이버·RT 스케줄러 통합은 범위 밖이다.
- 각 실험이 가정한 모델과 합성 스트림 조건은 해당 모듈 README에 적었다. 실험 범위 구분은 맨 위 안내를 참고.

---

## 10. 참고

- ROS2 Humble Hawksbill — <https://docs.ros.org/en/humble/>
- MuJoCo — <https://mujoco.readthedocs.io/>
- Robot Framework — <https://robotframework.org/>
- GoogleTest — <https://google.github.io/googletest/>
- 상태 지속성·이력 검증 설계: [PokéWorld](https://sisyphm.com/pokeworld-page/)(서울대 박재식 교수 연구실)의 Control·Persistence·Events 및 Paired Rollout 평가 축 아이디어를 참고해 로봇 장애 주입 시나리오로 재설계
- 내부 설계 문서 — [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) · 실험 인덱스 — [experiments/README.md](experiments/README.md) · 실험 기록 아카이브 — [docs/EXPERIMENTS_LOG.md](docs/EXPERIMENTS_LOG.md) · C++ 안전 모니터 — [cpp/safety_monitor/README.md](cpp/safety_monitor/README.md)
