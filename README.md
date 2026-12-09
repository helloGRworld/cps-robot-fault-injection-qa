# CPS Robot Fault-Injection QA

**ROS2 + MuJoCo + Robot Framework 기반 모바일 로봇 통신 장애 주입 자동 검증 프레임워크**
*Automated fault-injection QA framework for mobile robots — ROS2 · MuJoCo · Robot Framework*

---

## 1. 개요

모바일 로봇의 실제 필드 장애는 대부분 "기능이 틀렸다"가 아니라 **통신이 흔들릴 때 시스템이 어떻게 버티는가**에서 갈린다.
무선 구간의 **지연 스파이크(latency spike)**, **패킷 유실(packet loss)**, **재연결(rejoin)** 상황에서 로봇은
토픽을 놓치고, 명령을 중복 적용하고, 위치 추정이 틀어지고, 결국 미션을 실패한다.
그런데 이 장애는 실기에서 재현이 거의 불가능하다 — 발생 시점이 비결정적이고, 재현하려면 필드에 나가야 하고, 재현됐다는 증거도 남기 어렵다.

이 프로젝트는 그 지점을 뒤집는다.

> **로봇을 시뮬레이션(MuJoCo + ROS2)에 올려 두고, 통신·센서·노드 장애를 의도적으로 "주입"해서, 미션 성능이 무너지는 지점을 측정 가능한 수치로 찾아낸다.**

바꿔 말하면, **통신 도메인에서 검증하던 링크 품질·패킷 이상 주입 기법을 로봇 제어·물리 시뮬레이션(ROS2 + MuJoCo) 도메인에 직접 임베딩**하는 작업이다.
장애를 "가끔 나는 현장 사고"가 아니라 **파라미터가 있는 결정론적 테스트 케이스**(지연 200 ms ± 50 ms, 유실 5 %, 3초 단절 …)로 만든다.

## 2. 설계 의도: 통신 검증 기법의 로봇 도메인 임베딩

통신 계층의 품질 저하가 물리적인 로봇 오동작으로 전이되는 과정을 검증하기 위해 네 가지 원칙을 적용했다.

- **평균은 거짓말을 한다.** 평균 지연 20 ms인 링크도 p99가 400 ms면 로봇 제어 루프는 이미 깨져 있다. 그래서 지표는 p95/p99 테일 레이턴시와 최악 구간으로 본다.
- **장애는 겹쳐서 온다.** 유실 1 %는 혼자서는 아무 일도 안 일으킨다. 유실 1 % + 지연 스파이크 + 대역폭 제한이 겹칠 때 시스템이 무너진다. 시나리오는 단일 장애가 아니라 **조합**으로 설계한다.
- **복구가 성능보다 중요하다.** 단절 후 몇 초 만에 정상 주행으로 돌아오는가(Recovery Time), 그 사이 로봇이 안전 정지(E-Stop) 상태를 지켰는가가 실제 사고를 막는다.
- **증거가 남아야 한다.** 재현 안 되는 장애는 개선되지 않는다. 모든 실행은 시드(seed)·파라미터·궤적·로그를 남겨 **같은 장애를 다시 돌릴 수 있어야** 한다.

Robot Framework를 오케스트레이션 계층에 둔 이유도 같다. 시나리오를 사람이 읽는 문장(`When Network Delay Is 200ms With 5% Loss`)으로 남기고, 결과는 `report.html` 한 장과 CI용 JUnit XML로 떨어지게 하려는 것이다.

### 기존 실무 검증의 한계 vs 본 프레임워크의 이점

| 구분 | 기존 실무 방식 (실기체 필드 테스트 · 수동 장애 유발) | 본 프레임워크 (시뮬레이션 기반 통신 장애 주입 QA) |
|---|---|---|
| **재현성** | 공유기 차단·현장 간섭 등 비결정적이라 동일 조건 재현 불가 | 시드(Seed)·YAML 파라미터 고정으로 **100% 결정론적 재현** |
| **테스트 안전성** | 실기체 충돌·파손 위험 때문에 극한 장애 조건 테스트 회피 | 가상 물리 환경(MuJoCo)에서 **안전 리스크 없이 극한·조합 장애 반복** |
| **원인 분리·증적** | 통신 문제인지 제어 로직 결함인지 분리 및 정량 증적 어려움 | 로봇 코드 수정 없이 전송 계층만 개입해 **인과관계·KPI 자동 측정** |
| **회귀 자동화** | 매 릴리즈마다 인력·장비 투입 필요, CI/CD 편입 곤란 | Robot Framework + Docker로 **릴리즈 전 무인 회귀 게이트** 운영 |

## 3. 아키텍처

```text
┌───────────────────────────────────────────────────────────────────────────┐
│ ① Test Orchestration                                                      │
│    Robot Framework suites (tests/)                                        │
│    시나리오 YAML 로드 → 장애 주입 → 미션 실행 → 지표 수집 → 판정          │
└───────────────┬───────────────────────────────────────────────────────────┘
                │  scenario + parameters (yaml, seed 고정)
┌───────────────▼───────────────────────────────────────────────────────────┐
│ ② Fault Injector (fault_injector/)                                        │
│    · transport shim : delay / jitter / loss / duplicate / bandwidth cap   │
│    · ROS2 tap       : rclpy 퍼블리셔·서브스크라이버 래퍼로 토픽 단위 개입  │
│    · node control   : 노드 kill/restart, 네트워크 파티션, 클럭 스큐       │
└───────────────┬───────────────────────────────────────────────────────────┘
                │  열화된 전송 / 노드 상태
┌───────────────▼───────────────────────────────────────────────────────────┐
│ ③ Robot Under Test (sim/)                                                 │
│    · MuJoCo 물리 (MJCF 모델, 차동구동 베이스)                             │
│    · ROS2 노드: controller · odometry · lidar/imu bridge · mission FSM    │
└───────────────┬───────────────────────────────────────────────────────────┘
                │  telemetry, /cmd_vel, /odom, /scan, node logs
┌───────────────▼───────────────────────────────────────────────────────────┐
│ ④ Evidence & Metrics (reports/)                                           │
│    · Robot Framework: output.xml · log.html · report.html                 │
│    · metrics: mission success, latency p50/p95/p99, pose drift,           │
│               recovery time, safe-stop 준수 여부                          │
│    · matplotlib 플롯 + JUnit XML (CI 게이트)                              │
└───────────────────────────────────────────────────────────────────────────┘
```

**핵심 원칙:** ②는 ③을 **고치지 않는다**. 로봇 코드에 `if test_mode` 같은 분기를 넣지 않고, 전송 계층과 노드 수명만 건드려
"실기에서 벌어지는 일"을 그대로 흉내 낸다. 그래야 주입 결과가 실기 성능으로 이어진다.

## 4. 5대 검증 시나리오

| # | 시나리오 | 주입 내용 | 관측 지표 | 합격 기준(초기 목표) |
|---|----------|-----------|-----------|------------------------|
| S1 | **명령 지연 스파이크** | `/cmd_vel`에 200 ms ± 50 ms 지연, 3초 주기 스파이크 | 명령–자세 반영 지연 p95/p99, 경로 이탈(CTE) | p99 < 400 ms, CTE < 0.15 m, 미션 성공률 100 % |
| S2 | **패킷 유실·중복** | 명령/텔레메트리 5 % 유실, 1 % 중복 | 미션 완료율, 중복 명령 적용 횟수, 주행 거리 오차 | 중복 적용 0건, 최종 위치 오차 < 0.3 m |
| S3 | **대역폭 제한 + 지터** | 토픽 rate cap, 10~80 ms 지터 | 텔레메트리 지연·갱신율, QoS 드롭 수, 판단 지연 | 갱신율 ≥ 5 Hz 유지, 안전 정지 오탐 0건 |
| S4 | **센서 열화** | LiDAR 30 % 프레임 드롭, IMU 바이어스 주입 | 위치 추정 드리프트, 장애물 회피 실패 횟수 | 드리프트 < 0.5 m/10 m, 충돌 0건 |
| S5 | **단절·복구** | 5초 네트워크 파티션, 제어 노드 강제 종료/재기동 | 안전 정지 도달 시간, 복구 시간(RTO), 상태 일관성 | 정지 300 ms 이내, 복구 10초 이내, 상태 불일치 0건 |

각 시나리오는 **단독 실행 + 조합 실행**(예: S2 × S3)으로 돌려, 단일 장애로는 안 보이던 붕괴 지점을 찾는 것을 목표로 한다.

## 5. 디렉터리 구조

```text
cps-robot-fault-injection-qa/
├── README.md
├── requirements.txt
├── .gitignore
├── docker/
│   ├── Dockerfile            # ros:humble-ros-base, ARM64/AMD64 호환
│   └── docker-compose.yml    # ros2-sim 서비스 (MUJOCO_GL=osmesa, ROS_DOMAIN_ID=42)
├── sim/                      # MuJoCo 모델(MJCF), 로봇 ROS2 노드, 월드
├── fault_injector/           # 지연/유실/파티션/노드 제어 주입기
├── tests/                    # Robot Framework 스위트 + 시나리오 YAML
│   ├── unit/                 # pytest — 코어 단위(주입기·Watchdog) + 폐루프
│   ├── smoke/ · scenarios/   # RF 시나리오 (스모크 3 + 5대 시나리오 19)
│   └── keywords/ · resources/
├── experiments/              # 게이트·리플레이·뮤테이션·반복 실험 스크립트
├── .github/workflows/ci.yml  # PR 게이트 + 야간 증명 (pytest · robot · gate)
└── reports/                  # output.xml, log.html, report.html, 플롯 (git 제외)
```

## 6. 실행 환경 — Apple Silicon (M1 ARM64) Docker

개발 머신이 Apple Silicon이므로, ROS2 Humble 공식 이미지의 **linux/arm64** 태그를 그대로 사용한다.
MuJoCo 렌더링은 디스플레이 없이 돌도록 **OSMesa 소프트웨어 렌더링**(`MUJOCO_GL=osmesa`)을 기본값으로 둔다.

```bash
# 1) 이미지 빌드 (M1에서는 linux/arm64로 자동 해석)
docker compose -f docker/docker-compose.yml build

# 2) 컨테이너 기동
docker compose -f docker/docker-compose.yml up -d

# 3) 셸 접속
docker compose -f docker/docker-compose.yml exec ros2-sim bash

# 4) 스모크 체크 — 패키지 임포트 / ROS2 토픽
python3 -c "import mujoco, numpy, robot, pytest, yaml; print('mujoco', mujoco.__version__, '| numpy', numpy.__version__)"
ros2 topic list
```

- `ROS_DOMAIN_ID=42`로 호스트의 다른 ROS2 노드와 섞이지 않게 격리한다.
- 저장소 루트가 `/workspace`로 마운트되므로, 호스트에서 고친 코드가 컨테이너에 바로 반영된다.
- AMD64 호스트에서 돌릴 때는 compose의 플랫폼 주석을 참고해 `platform`을 바꾸면 된다(기본값은 호스트 아키텍처 자동).
- GUI(RViz)가 필요해지면 `MUJOCO_GL=glfw` + X11 포워딩으로 전환한다. Day 1에서는 헤드리스 경로만 보장한다.

## 7. 진행 상태

- [x] **Day 1** — 저장소 뼈대, 아키텍처 정의, M1 ARM64 Docker 환경(Humble + MuJoCo/OSMesa)
- [ ] Day 2 — MuJoCo 차동구동 베이스 + ROS2 브리지, `/cmd_vel` 추종 스모크
- [ ] Day 3 — 전송 shim(지연/유실) + 지표 수집기
- [ ] Day 4 — Robot Framework 시나리오 S1·S2 자동화, report.html 산출
- [ ] Day 5 — S3~S5 + 조합 시나리오, CI 게이트(JUnit) 연동

## 8. CI — 통과/실패로 바뀌는 두 개의 문

`.github/workflows/ci.yml` 은 같은 스위트를 두 예산으로 돌린다.

| 문 | 트리거 | 도는 것 | 시간 |
|---|---|---|---|
| **회귀** | `push`·`pull_request`(main) | `pytest`(128) → `robot tests`(22) → 게이트 25런(`--seeds-scale 0.25 --rule point`) | 약 1분 |
| **야간 증명** | `schedule`(KST 04:00)·`workflow_dispatch` | 게이트 232런(`--seeds-scale certify --rule bound`) — Wilson 95 % 구간 전체가 기준을 통과해야 함 | 약 1.5분 |

- 증적은 `reports/ci/` 에만 쓰고(gitignore) `actions/upload-artifact@v4`(v4, `if: always()`)로 14/30일 보관한다:
  `pytest-junit.xml` · `robot/output.xml` · `gate.xml`(`gate.json`) · `gate-certify.xml`
- `experiments/ci_summary.py` 가 그 XML 을 Job Summary 표로 접는다 — 아티팩트를 내려받지 않고도
  검사별 값과 신뢰구간을 Actions 화면에서 본다.
- 야간 잡은 **시드 고정 블록**이라 결과가 결정론적이다. 초록이면 내일도 초록이고, 빨강이 되면
  그건 안전 코어가 실제로 바뀌였다는 뜻이다(플레이키 알람이 아니다).
- `MUJOCO_GL` 은 잡지 않는다 — 시뮬은 렌더링 없이 물리와 `mj_ray` 만 쓰고, matplotlib 은 `MPLBACKEND=Agg` 로 파일만 쓴다.

## 9. 참고

- ROS2 Humble Hawksbill — <https://docs.ros.org/en/humble/>
- MuJoCo — <https://mujoco.readthedocs.io/>
- Robot Framework — <https://robotframework.org/>
