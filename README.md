# CPS Robot Fault-Injection QA

**결정론적 장애 주입 · 통계 기반 CI 게이트 · 경계값 검증 — 차량 SW · 무선 펌웨어 · 로봇/CPS · C++17 안전 모니터**
*Deterministic fault injection, statistical CI gates, and boundary-value verification across vehicle SW, wireless firmware, robot/CPS, and a C++17 safety monitor.*

[![CI](https://github.com/helloGRworld/cps-robot-fault-injection-qa/actions/workflows/ci.yml/badge.svg)](https://github.com/helloGRworld/cps-robot-fault-injection-qa/actions/workflows/ci.yml)

Blog: <https://teo5.tistory.com> (Nodak's Lab)

## 요약

차량 ECU·무선 펌웨어·모바일 로봇·안전 모니터 공통의 문제 — 통신·센서 장애를 **파라미터가 있는 결정론적
테스트 케이스**로 주입해 시스템이 무너지는 경계를 숫자로 찾고, 그 숫자를 통계 기반 CI 게이트로 고정한다.
같은 방법론(결정론적 장애 주입 · 경계값 검증 · 통계 게이트)을 네 축에 적용했다 — 차량 SW(가상 CAN·UDS·E2E·OTA·SecOC·DEM·DoIP),
무선 펌웨어 SIL(레이어·전원·로밍·OTA·HIL·릴리스 통계), 로봇/CPS(ROS2 + MuJoCo, Physical AI Real-to-Sim 경계·안전 감시·드리프트),
C++17 + GoogleTest 안전 모니터(같은 안전 규칙을 상태기계로).

> **구분**: 무선 FW QA 파트는 현업 경험을 바탕으로 한 내용(실장비 수치 없이 합성 스트림으로 검증한 통계 편 포함)이고, 로봇·Physical AI·ROS2/MuJoCo 파트와 차량 SW QA 파트는 현업이 아닌 개인 스터디에서 시뮬레이션으로 직접 구현·검증해 정리한 학습 기록이다. 차량 SW QA 는 실차·ECU·CANoe·AUTOSAR·ISO 26262 인증이 아니라 표준 라이브러리 합성 시뮬레이션 모델 기반 결과다.

- **결정론**: 시드 · 시뮬레이션 시계 · 고정 시드 블록 — 같은 커밋이면 같은 숫자가 나온다.
- **측정이 판단을 바꾼 사례**: 평균이 아니라 꼬리(03), 유실률이 아니라 연속 길이(04), 정지가 아니라 조용한 드리프트(05).
- **검증 규모**: Python `pytest` **5,609 passed** (unit 5,576 · e2e 33, skipped 160) · Robot Framework **27 passed** (시나리오 01~06 + 스모크) · C++ GoogleTest **30 passed** (2027-01-01 `main` CI 실행 기준).

### 핵심 성과 한눈에 보기

| 영역 | 핵심 기법 | 대표 정량 결과 | 모듈 경로 |
|---|---|---|---|
| 차량 SW QA #1~#30 (합성 시뮬레이션 · 개인 학습 — 실차·ECU·CANoe·AUTOSAR·ISO 26262 인증 아님) | 가상 CAN·UDS(세션·SecurityAccess·DTC·재프로그래밍·방화벽·0x2F/0x31·0x3E)·E2E·OTA A/B·SOME/IP·SOME/IP-SD·전원 상태기·gPTP·HIL 센서 플라우지빌리티·FTTI·플레이키 ddmin·크로스 도메인·SecOC CMAC·DEM 이벤트 메모리·DoIP 라우팅·차량 식별·DoIP P2/P2* 감독·CAN NM 상태·버스오프 복구·NM 경합 | 시나리오 **403종** · 탐지 **73,000/73,000 (100.0 %)** · 게이트 **35,138/35,138 PASS** · 단위 테스트 **4,147** · 정상 오탐 **0/16,200** · 같은 시드 대조 오탐 **0/79,200** · 의도된 한계 27종 | `experiments/vehicle_sw/` |
| 로봇 통신 장애 주입 QA | ROS2 + MuJoCo 폐루프, 시드 고정 지연·유실·핸드오버·버스트·드리프트 프로파일, RF 시나리오 01~06 | 기준선 4 s **1.1686 m** · 핸드오버 최대 간격 **900 ms**·오탐 정지 1회 · 버스트 연속 유실 **6**·정지 3회 · 드리프트 odom rms **46.4 mm**(물리 bit 동일) · 묵은 명령 재생 1건(0.163 m) → 가드 **0건**(0.007 m) | `sim/` · `fault_injector/` · `tests/scenarios/` |
| 회귀 게이트 · 뮤테이션 | 세 값 판정(PROVEN/REFUTED/UNDECIDED), Wilson 95 % 구간, 고정 시드 접두 블록, 뮤턴트 주입 | 오탐 ≤ 5 % · 감지 ≥ 90 % · 반응 p95 ≤ 0.75 s · 콜드스타트 ≤ 1 cm · 뮤턴트 **8/8 killed** · 야간 338런 **CERTIFIED** (0/96 · 95/96 · 0/73 ×2 PROVEN) | `experiments/gate.py` · `gate_verdict.py` · `mutants.py` · `qa/gate_policy.json` |
| CI · 야간 E2E 판정 | 컨테이너 프로브 5회 반복, 실측 지터 문턱, 실패를 회귀/오탐으로 분리, 증적 보존 정책 | 뮤턴트 **4/5** 포착 · 지터 p99 **2.95 ms** → 문턱 2.108 s · 증적 **18,300 → 1,105 B(94 % 절감)** · pytest 5,609 · robot 27 | `experiments/nightly_gate.py` · `jitter_probe.py` · `e2e_artifacts.py` · `.github/workflows/ci.yml` |
| 안전 기본값 계약 · 간헐 실패 격리 | 기본값 스냅샷 + 상태기계 실주행 계약 검사, 격리 목록 6규칙 | 계약 검사 **8/8**(검출) · 뮤턴트 **8/8** · 14밤 빨간불 **9 → 4밤** · 회귀 은폐 **0건** | `experiments/default_contract.py` · `quarantine.py` · `contracts/safety_defaults.json` |
| 무선 FW QA #1~#14 | 4계층·해제 순서·재키잉 PN·저전력 GTK·로밍 시뮬레이터, STRIDE/TARA 28위협, 72 h 소크, RF 혼잡, 호스트 버스/로그 동기, HIL 자동화, OTA·시큐어부트, 윌슨 CI 게이트 | Kr00k류 제로키 프레임 **9,347 → 0** · OTA 브릭 **0/2000** · 72 h × 3시드 **216 device-hours** · HIL 재시도 한도 0.2 % → **730 ms** · 윌슨 게이트 0/189 → **20.3분**에 2.0 % 증명 | `experiments/wireless/wireless-layer-qa/` · `experiments/wireless/day6`~`day14/` |
| 무선 FW QA #16~#35 (순차 검정·과대산포·드리프트 가드·배경률 적응) | Lan-DeMets OBF/Pocock alpha spending, SPRT, always-valid e-value, Bonferroni/Holm/BH(FDR), 베타-이항 과대산포, 계층 EB 수축 ρ̂·EB-X, 적응 소비, 드리프트 가드·수준 돌출 통계, 배경률 격자·배경률 앵커 경계·중앙값 로버스트 배경 산포·이른 열람 앵커 | 무보정 8회 열람 경계 오탐 **15.6 %** → OBF **2.3 %**(평균 380.3런, 50.3 % 절감) · Pocock **2.1 %**(312.7런, 59.1 % 절감) · M=12 경계 FWER 61.5 → **2.4 %** · #32 `EB_X_ACDGLRS` 5/8 — G2 **1.92 %** · G3 **0.74 %** · B1 **90.32 %** · B4 **73.42 %** · 통합 오탐 **0.72 %** · 검출 **42.72 %** · #35 `EB_X_ACDGLRS_AR_RA_RM` 7/8 — G2 **1.75 %** · B1 **98.63 %** · B4 **95.28 %** · B5 4.17 → **89.50 %** · 절감 12.34 % (합성 스트림 9시나리오 × 30,000회) | `experiments/wireless/day16`~`day35/` |
| Physical AI QA #17~#21 | Real-to-Sim 경계 재구성, SysID·도메인 랜덤화·능동 탐색, 비선형(LuGre·백래시) 부분 관측, 감시 포함 DR, 드리프트 EWMA/CUSUM/EKF, 제약 CEM(라그랑주 승수) | 경계 커버리지 **79.6 %**(1,200회) · TTC+워치독 충돌 **0/40** · 이분법 PASS 145/160 중 **120(75 %)이 회귀** · A-최적 SysID **0.068 %** · 비선형 보정 DR **92.0 %** · 드리프트 감지 **100 %**·정상 오탐 0 · 재보정 성공률 56.0 → **69.6 %** · 평균 위반율 2.83 → **1.83 %** | `experiments/physical_ai/` |
| C++17 안전 모니터 | 워치독 timeout, 관절 한계(위치·속도·토크), 접촉 디바운스 + 히스테리시스, E-stop 래치 & 안전 리셋, NaN/역행 입력 감지 | GoogleTest **30 passed** (2 suites) — 경계값 허용, 단발 노이즈 무시, 지속 위반만 트립, 위반이 살아 있으면 reset 거부 | `cpp/safety_monitor/` |

### 빠른 실행

```bash
# Python — 단위·폐루프·실험·계약 E2E (5,609 passed, 160 skipped)
python3 -m pip install -r requirements.txt
python3 -m pytest

# C++17 안전 모니터 — GoogleTest 30 passed (GTest 가 없으면 FetchContent 로 자동 다운로드)
cmake -S cpp/safety_monitor -B cpp/safety_monitor/build -DCMAKE_BUILD_TYPE=Release
cmake --build cpp/safety_monitor/build
ctest --test-dir cpp/safety_monitor/build --output-on-failure
```

---

## 1. 개요

차량 ECU·무선 펌웨어·모바일 로봇·안전 모니터의 필드 장애는 대개 "기능이 틀렸다"가 아니라 **통신·센서·전원이
흔들릴 때 시스템이 어떻게 버티는가**에서 갈린다. 지연 스파이크, 패킷 유실, 재결합(rejoin), 세션·전원
전환 상황에서 시스템은 명령을 놓치고, 옛 명령을 다시 실행하고, 위치 추정이 조용히 틀어지고, 결국 미션을
실패한다. 문제는 이 장애를 실기에서 재현하기가 거의 불가능하다는 것이다 — 발생 시점이 비결정적이고,
재현하려면 필드에 나가야 하고, 재현됐다는 증거도 남기기 어렵다.

범위를 먼저 밝혀 둔다 — 무선 FW QA 파트는 현업 경험을 바탕으로 한 내용(실장비 수치 없이 합성 스트림으로 검증한 통계 편 포함)이고, 로봇·Physical AI·ROS2/MuJoCo 파트는 현업이 아닌 개인 스터디에서 시뮬레이션으로 직접 구현·검증해 정리한 학습 기록이다. 차량 SW QA 파트도 실차·ECU·CANoe·AUTOSAR·ISO 26262 인증이 아닌 표준 라이브러리 합성 시뮬레이션 모델 기반 개인 학습 기록이다.

이 프로젝트는 그 지점을 뒤집는다 — 장애를 **파라미터가 있는 결정론적 테스트 케이스**로 주입해 성능이
무너지는 지점(**경계값**)을 **측정 가능한 수치**로 찾고, 그 수치를 통계 게이트로 CI 에 고정한다.

- **대상 코드는 고치지 않는다.** 주입기는 경계 계층(제어기와 로봇 사이의 토픽 경로, 전송·레이어 경계)에만 끼어든다.
- **같은 커밋·같은 시드면 같은 숫자**가 나온다. 안전 판정은 시뮬레이션 시계만 본다.
- **증거가 남는다.** 모든 실행이 시드·파라미터·궤적·이벤트 로그와 JUnit XML 을 남긴다.
- **rclpy 없이도 전부 돈다.** 안전 코어는 stdlib 만 쓰고, CI 는 ROS2 없이 단위·폐루프·프로토콜
  계약을 검사한다. 실제 ROS2 흐름은 컨테이너 프로브가 확인한다.

> 로봇 예시 — 로봇을 시뮬레이션(MuJoCo + ROS2)에 올려 두고, 통신·센서 장애를 파라미터가 있는 결정론적
> 테스트 케이스(지연 200 ms ± 50 ms, 유실 5 %, 0.8 s 단절 …)로 주입해 미션 성능이 무너지는 지점을
> 측정 가능한 수치로 찾아낸다. 같은 방법론을 차량 SW·무선 펌웨어 SIL·C++17 안전 모니터에 옮겼다.

---

## 2. 로봇/CPS 축 — 통신 장애 주입 5+1 시나리오 (실측)

시나리오는 Robot Framework 문장으로 남고, 판정은 각 스위트의 `Should Be ...` 가 한다. 아래 숫자는
`python3 -m robot tests` 로 그대로 재현된다(0.3 m/s · 하트비트 100 ms · Watchdog 500 ms).

| # | 시나리오 | 질문 | 실측 결과 |
|---|---|---|---|
| 01 | 기준선 주행 | 같은 조건에서 무엇이 "정상"인가 | 4 s 주행 **1.1686 m** · 도착 간격 100 ms · 40/40 전달 · 안전정지 0 |
| 02 | 지연 지터 | 평균이 멀쩡한 링크가 왜 위험한가 | 간격 360 ms · 평균 125 / p95 **400 ms** · 재정렬 9건 · **정지 0회** (조용하지만 안전하지 않다) |
| 03 | Wi-Fi 핸드오버 | 40/40 전달인데 로봇이 멈췄다 — 오탐인가? | 최대 간격 **900 ms** · 재결합 **batch 8** · 재정렬 8 · **오탐 정지 1회** · 1.0626 m (−0.11 m) |
| 04 | RF 간섭 버스트 | 유실률이 같은데 왜 하나는 서고 하나는 달리나 | 연속 유실 **6** vs 균일 3 · 42.5 % · **정지 3회** · 1.0172 m |
| 05 | 센서 드리프트 | 안전정지 없이 실패하는 모드 | odom 오차 rms **46.4 mm** / 최대 80 mm · 정지 0 · **물리 bit 동일** (조용히 지도에서 벗어난다) |
| 06 | PokéWorld (Day 10) | 잠깐 안 보였다 돌아왔을 때 상태가 남는가, 과거가 미래를 바꾸는가 | 단절 중 E-Stop 래치 유지 · 정지 중 인가 **0.000 m/s** · 자세 점프 6.1 mm · **k/3 = 3/3** · 같은 자세·다른 이력의 이후 궤적 **비트 동일** · 묵은 명령 재생 **1건 → 가드 0건** |

한 줄 요약: **평균이 아니라 꼬리(03), 유실률이 아니라 연속 길이(04), 정지가 아니라 조용한
드리프트(05)** 가 실패를 가른다. 그리고 그 셋은 모두 "전달률 100 %" 같은 상위 모니터를 통과한다.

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

Python 3.12 · MuJoCo 4.x · Robot Framework 7.5 · pytest 9 에서 검증했다. ROS2 가 없어도 아래
헤드리스 경로는 전부 돈다.

### 4.2 빠른 확인

```bash
python3 -m pytest -q                                   # 단위·폐루프·실험·계약 E2E — 5,609 passed, 160 skipped
python3 -m robot tests                                 # 스모크 + 시나리오 — 27 passed
python3 -m sim.ros2_bridge --demo watchdog             # Watchdog 자동 정지·복귀
python3 -m fault_injector.proxy_node --demo handover   # 오탐 정지 재현 (기준선과 나란히 출력)
python3 experiments/gate.py --rule unified --mode pr          # CI 게이트와 같은 PR 예산 25런 · PROVISIONAL
python3 reports/generate_report.py                     # 5시나리오 궤적·지연 PNG + 단일 HTML 리포트

# C++17 + GoogleTest 안전 모니터 — 30 passed
cmake -S cpp/safety_monitor -B cpp/safety_monitor/build -DCMAKE_BUILD_TYPE=Release
cmake --build cpp/safety_monitor/build
ctest --test-dir cpp/safety_monitor/build --output-on-failure

# 무선 FW QA · Physical AI QA (각 폴더 README 에 실행법·실측표)
python3 experiments/wireless/wireless-layer-qa/gate.py        # 무선 #1~#5 6종 게이트 매트릭스
python3 experiments/wireless/day14/gate.py                    # 윌슨 CI 릴리스 게이트
python3 experiments/physical_ai/bottlenecks.py --json reports/physical-ai-day17/run.json
python3 experiments/physical_ai/gate.py --json reports/physical-ai-day17/run.json   # 16/16 GREEN
```

차트 PNG 는 무선 실험 폴더(`experiments/wireless/day*`)의 `gen_charts.py` 가 만들고, 로봇 5시나리오 리포트의
차트는 `reports/generate_report.py` 가 만든다. `reports/` 아래 `*.png` 는 gitignore 대상이다.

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

`docker/e2e/run_e2e.sh` 는 환경을 보고 갈래를 고른다 — rclpy 가 있으면 실제 ROS2 프로브,
없으면 같은 4개 토픽 흐름을 스텁 프로토콜 계약(`tests/e2e`)으로 검사한다. `--print-plan` 으로
무엇이 돌지 먼저 볼 수 있고, rclpy 가 없는데 `--ros2-only` 면 exit 3(거짓 초록 금지).

프로브에 `--artifacts-dir` 를 주면 판정과 무관하게 증적 네 가지를 남긴다 —
`probe.json`(판정 값) · `timeline.jsonl`(발견·주행·E-Stop·해제·판정의 시각) ·
`topics.json`(그 시점 ROS2 그래프) · `env.json`(ROS_DISTRO·RMW·DOMAIN_ID·CPU).

### 4.4 CI — 네 개의 문

| 문 | 트리거 | 도는 것 | 실측 |
|---|---|---|---|
| 회귀 | `push`·`pull_request` | `pytest`(5,609) → `robot tests`(27) → 게이트 25런 | 회귀 잡 **760 s** (2026-12-31 push 실행 · 설치 포함) |
| 컨테이너 스모크 | `push`·`pull_request` | `docker compose --profile e2e` 프로브 1회 | 잡 **약 60~70 s** (2026-12-29 push 67 s) |
| 야간 E2E 판정 | `schedule`(KST 04:00)·수동 | 흔들림 측정 → 컨테이너 프로브 **5회** → 판정·증적 | **PASS 5/5** · 뮤턴트 **4/5** 포착 |
| 야간 증명 | `schedule`(KST 04:00)·수동 | 게이트 **338런**(오탐 96 · 감지 96 · 지연 73 · 콜드스타트 73) · 세 값 판정 전부 PROVEN | **4/4 PROVEN → CERTIFIED** · 84.6 s |

증적(`pytest-junit.xml`·`robot/output.xml`·`gate.xml`)은 아티팩트로 올라가고,
`experiments/ci_summary.py` 가 Job Summary 표로 접는다. 야간은 시드 고정 블록이라
초록이면 내일도 초록이고, 빨강이면 안전 코어가 실제로 바뀐 것이다.

야간 E2E 판정(`experiments/nightly_gate.py`)은 스모크와 다르게 **실패를 두 종류로 가른다** —
모든 실행에서 실패한 검사는 회귀(exit 1), 일부 실행에서만 실패한 검사는 격리 대상(exit 2).
실행마다 증적을 묶고, 통과한 실행은 요약만 남긴다(실측 18,300 → 1,105 bytes, 94 % 절감).

---

## 5. 실험 — "이 결론이 우연인가"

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
| `experiments/wireless/day6`~`day14/` | 지터·버스트 유실, OTA/시큐어부트, STRIDE/TARA, 영속성, 72 h 소크, RF 혼잡, 호스트 버스·로그 동기, HIL 자동화, 윌슨 CI 게이트 | OTA 브릭 **0/2000** · HIL 재시도 한도 **730 ms** · 윌슨 0/189 → 2.0 % **20.3분** |
| `experiments/wireless/day16`~`day35/` | 여러 번 열람·여러 지표·비정상 스트림에서 α 를 예산 안에 두려면 | OBF **2.3 %**·Pocock **2.1 %**(무보정 15.6 %) · M=12 경계 FWER 61.5 → **2.4 %** · #32 `EB_X_ACDGLRS` 5/8 — G2 **1.92 %** · G3 **0.74 %** · B1 **90.32 %** · B4 **73.42 %** · #35 `EB_X_ACDGLRS_AR_RA_RM` 7/8 — G2 **1.75 %** · B1 **98.63 %** · B4 **95.28 %** · B5 4.17 → **89.50 %** |
| `experiments/vehicle_sw/` | 가상 CAN·UDS·E2E·OTA·SOME/IP·gPTP·HIL·FTTI·SecOC·DEM·DoIP·CAN NM #1~#30 | 시나리오 **403종** · 탐지 **73,000/73,000 (100 %)** · 게이트 **35,138/35,138 PASS** · 단위 테스트 **4,147** — 표준 라이브러리 합성 시뮬레이션(실차·ECU·CANoe·AUTOSAR·ISO 26262 인증 아님) |
| `experiments/physical_ai/` | 피지컬 AI QA 의 데이터·실시간·평가 병목, SysID·DR·비선형·드리프트 감지·제약 재보정 | 경계 커버리지 **79.6 %** · TTC+워치독 **0/40** · 비선형 DR **92.0 %** · 재보정 56.0 → **69.6 %** |
| `cpp/safety_monitor/` | 안전 감시 규칙을 C++17 상태기계로 옮기면 | 워치독 · 관절 한계 · 접촉 디바운스/히스테리시스 · E-stop 래치 · 안전 리셋 — **GoogleTest 30/30** |
| `reports/generate_report.py` | 5시나리오를 한 장으로 | 궤적 비교·지연 히스토그램 PNG + PNG 를 품은 단일 HTML |

리포트가 데이터에서 계산한 문장의 예: "지터의 평균 지연은 125 ms 로 핸드오버 94 ms 보다 크지만
p95 는 400 vs 620 ms — **정지를 가른 것은 평균이 아니라 꼬리**다."

로봇 QA #22~#38(World Action Model 예측 잔차 감시·온라인 캘리브레이션·적응 리드 타임·드리프트 재동결·큰 계단 기준선 승격·동결 시작 승격·관측 나이 단계 문턱·연속 확인)와
정적 분석 QA #1~#16(`experiments/static_analysis/` — cppcheck·ruff·mypy·bandit CI 게이트)을 포함한
무선 FW QA · Physical AI QA · 차량 SW QA 의 전체 실측 표와 모델 가정은 **[experiments/README.md](experiments/README.md)**
와 각 모듈 README 에 정리했다.

---

## 6. 디렉터리

```text
cps-robot-fault-injection-qa/
├── sim/                       MuJoCo 차동구동 모델·물리 루프·ROS2 브리지(안전 코어 포함)
├── fault_injector/            패킷 주입기 코어 · 전송 shim · ROS2 프록시 · 시간 의존 프로파일
├── tests/
│   ├── unit/                  pytest — 코어·폐루프·실험·무선·피지컬 AI·차량 SW·도구 (5,576 passed · 160 skipped)
│   ├── scenarios/             RF 시나리오 01~06 (24 테스트)
│   ├── smoke/                 RF 스모크 (3)
│   ├── e2e/                   rclpy 없는 프로토콜 계약 + Docker·야간 게이트 자산 검사 (33)
│   ├── keywords/ · resources/ RF 커스텀 키워드 · 공용 변수
├── experiments/               게이트·리플레이·뮤턴트·비용·PokéWorld
│   ├── wireless/              무선 FW QA #1~#14·#16~#35 SIL 시뮬레이터와 통계 게이트
│   ├── physical_ai/           피지컬 AI QA #17~#21 + 로봇 QA #22~#38 (경계·SysID·DR·드리프트 감지·재동결·기준선 승격·동결 시작 승격)
│   ├── vehicle_sw/            차량 SW QA #1~#30 (가상 CAN·UDS·E2E·OTA·SecOC·DEM·DoIP·CAN NM — 합성 시뮬레이션)
│   └── static_analysis/       정적 분석 QA #1~#16 — cppcheck·ruff·mypy·bandit CI 게이트 (결함 샘플·래칫·억제 대장·뮤테이션 비교)
├── cpp/safety_monitor/        C++17 + GoogleTest 안전 감시 미니 모듈 (헤더·구현·테스트·README)
├── qa/ · contracts/           게이트 정책 · 격리 목록 · 타이밍 예산 · 실행 비교(regression_diff.py) · 안전 기본값 계약
├── reports/                   리포트 생성기 + 산출물(gitignore)
├── docker/                    Dockerfile · compose · e2e/ (실환경 프로브·실행 스크립트)
├── docs/ARCHITECTURE.md       계약·결정론·검증 설계·트러블슈팅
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
| 10 | ROS2 E2E(스텁 계약 + 컨테이너 프로브) · PokéWorld · 문서 | 23 E2E · 시나리오 06 · **묵은 명령 재생 결함 발견** |
| 14 | 컨테이너 E2E → 야간 회귀 게이트(증적·지터 문턱·다회 판정) | 흔들림 p99 **2.95 ms** · 뮤턴트 **4/5** · 증적 **94 % 절감** |
| 확장 | 안전 기본값 계약 · 간헐 실패 격리 · 세 값 판정 통일 | 계약 8/8 · 14밤 빨간불 9 → 4밤 · 야간 338런 CERTIFIED |
| 확장 | 무선 FW QA #1~#14 — 레이어·전원·OTA·보안·소크·혼잡·HIL·윌슨 게이트 | Kr00k 9,347 → 0 · OTA 브릭 0/2000 · HIL 730 ms |
| 확장 | 무선 FW QA #16~#35 — 순차 검정·과대산포·EB-X·드리프트 가드·수준 돌출·배경률 격자·로버스트 산포 | OBF 2.3 %·Pocock 2.1 % · M=12 FWER 2.4 % · #35 EB_X_ACDGLRS_AR_RA_RM 7/8 (B5 4.17 → 89.50 % · G2 1.75 %) |
| 확장 | Physical AI QA #17~#21 — 경계·SysID/DR·비선형·드리프트 감지·제약 재보정 | 커버리지 79.6 % · DR 92.0 % · 재보정 56.0 → 69.6 % |
| 확장 | 차량 SW QA #1~#30 — 가상 CAN·UDS·E2E·OTA·SOME/IP·gPTP·HIL·FTTI·SecOC·DEM·DoIP·CAN NM | 탐지 73,000/73,000 · 게이트 35,138/35,138 PASS · 단위 4,147 (합성 시뮬레이션) |
| 확장 | 로봇 QA #36~#38 — 동결 시작 승격·관측 나이 단계 문턱·연속 2회 확인 | 3.0σ 두 번째 계단 late2 25.77 → 0.18 % · 단일 2.5σ 알람 1.62 → 0.72 % |
| 확장 | `cpp/safety_monitor` — C++17 + GoogleTest 안전 모니터 | `ctest` **30/30 passed** |

---

## 8. 핵심 설계 포인트

1. **문제를 "재현 불가"에서 "파라미터가 있는 케이스"로 바꿨다.** 시드·시뮬레이션 시계·전송 shim
   세 가지로 비결정적 필드 장애를 CI 에서 도는 결정론적 검사로 만들었다.
2. **측정이 판단을 바꾼 사례를 숫자로 말할 수 있다.** 평균 지연 vs p95(정지를 가른 것은 꼬리),
   유실률 vs 연속 유실 길이, 안전정지 0회인데 odom 46 mm 드리프트. 셋 다 "전달률 100 %" 모니터를
   통과하는 실패 모드다.
3. **계층을 rclpy 밖으로 잘라 CI 를 가능하게 했다.** 안전 코어(stdlib) / 전송(5메서드 덕 타이핑) /
   ROS2 어댑터. 덕분에 ROS2 가 없는 환경에서 5,576개 단위 테스트가 약 11~12분에 돌고, 같은 코어가
   컨테이너의 실환경 프로브에서 그대로 쓰인다.
4. **E2E 를 두 갈래로 나눠 "증명할 수 있는 것"을 구분했다.** 스텁 계약 테스트는 토픽 이름·메시지
   필드·QoS 상수·안전정지 전파를 실제 변환 코드로 검사하고, 컨테이너 프로브는 DDS 로 4토픽 흐름을
   확인한다. rclpy 가 없으면 exit 3 — 건너뛴 검사가 초록으로 읽히지 않게.
5. **결정론을 설계로 강제했다.** 채널×목적별 RNG 스트림 분리, 스케줄 지터는 해시 기반, 합성 순서
   보존. 그래서 "지연만 바꿨는데 잡음까지 달라져 결과를 못 믿는" 상황이 없다.
6. **결함을 찾고, 최소 개입으로 0 으로 만들고, 기본값은 건드리지 않았다.** 해제 뒤 묵은 명령이
   로봇을 재출발시키는 경로를 PokéWorld 가 잡았고(0.72 s 묵음 · 0.163 m), 전송 가드가 0.007 m 로
   줄였다. 기존 기준선 수치를 흔들지 않으려고 가드는 옵션으로 두고 실험에 증거를 남겼다.
7. **CI 비용을 설계했다.** PR 은 25런(10 s)으로 빠르게, 야간은 Wilson 95 % 구간이 기준을 통과할
   수 있는 최소 시드(338런)로 느리게. 72·36 시드로는 `--rule bound` 가 구조적으로 통과 불가라는
   것을 계산으로 보이고 시드를 재산정했다.
8. **통계를 "몇 번 봤는지"까지 포함해 설계했다.** 같은 CI 를 배치마다 다시 볼 때 경계 빌드의 오탐이
   15.6 % 로 불어나는 것을 계산으로 보이고, OBF/Pocock alpha spending 과 Bonferroni/Holm/BH(FDR) 로
   지표 12개 × 열람 8회에서도 오류 예산을 지켰다(OBF 2.3 %, M=12 FWER 2.4 %).
9. **안전 규칙을 언어까지 옮겨 실패 경계값으로 고정했다.** `cpp/safety_monitor` 는 워치독 timeout,
   관절 한계(포함 경계), 접촉 디바운스+히스테리시스, E-stop 래치와 "위반이 살아 있으면 거부되는
   리셋"을 C++17 상태기계로 구현하고 GoogleTest 30건으로 고정한다 — 스레드·벽시계 없는 순수 코어다.

---

## 9. 한계

- 무선 링크 자체(802.11 재전송·로밍 시간)는 재현하지 않는다 — 애플리케이션 계층 주입과 프로파일
  파라미터로 근사한다.
- 스텁 E2E 는 QoS 를 집행하지 않고 상수만 고정한다(실제 동작은 컨테이너).
- 로봇/CPS 축의 실기 하드웨어 검증은 다음 단계다. 브리지의 `ROS2BridgeNode` 가 그 자리를 비워 두었다.
- 무선 FW QA 실험은 현업 경험을 바탕으로 한 합성 스트림 검증이다 — 실장비 측정값이 아니라 결정론적
  스트림 모델의 결과다. 로봇·Physical AI·차량 SW 실험은 개인 학습 시뮬레이터 모델의 결과로, 어느 모델을
  가정했는지 각 모듈 README 에 적었고 실기 측정값과 구분해 읽어야 한다. `cpp/safety_monitor` 도 순수 상태기계
  코어이며 실기 드라이버·RT 스케줄러 통합은 범위 밖이다.

---

## 10. 참고

- ROS2 Humble Hawksbill — <https://docs.ros.org/en/humble/>
- MuJoCo — <https://mujoco.readthedocs.io/>
- Robot Framework — <https://robotframework.org/>
- GoogleTest — <https://google.github.io/googletest/>
- 내부 설계 문서 — [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) · 실험 안내 — [experiments/README.md](experiments/README.md) · C++ 안전 모니터 — [cpp/safety_monitor/README.md](cpp/safety_monitor/README.md)
