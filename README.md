# CPS Robot Fault-Injection QA

**ROS2 + MuJoCo + Robot Framework 기반 모바일 로봇 통신 장애 주입 자동 검증 프레임워크**
*Deterministic fault injection for mobile robots — measure where a live link breaks the mission, then gate every commit on it.*

---

## 1. 개요

모바일 로봇의 필드 장애는 대개 "기능이 틀렸다"가 아니라 **통신이 흔들릴 때 시스템이 어떻게
버티는가**에서 갈린다. 무선 구간의 지연 스파이크, 패킷 유실, 재결합(rejoin) 상황에서 로봇은
토픽을 놓치고, 옛 명령을 다시 실행하고, 위치 추정이 조용히 틀어지고, 결국 미션을 실패한다.
문제는 이 장애를 실기에서 재현하기가 거의 불가능하다는 것이다 — 발생 시점이 비결정적이고,
재현하려면 필드에 나가야 하고, 재현됐다는 증거도 남기기 어렵다.

이 프로젝트는 그 지점을 뒤집는다.

> 로봇을 시뮬레이션(MuJoCo + ROS2)에 올려 두고, 통신·센서 장애를 **파라미터가 있는 결정론적
> 테스트 케이스**(지연 200 ms ± 50 ms, 유실 5 %, 0.8 s 단절 …)로 주입해, 미션 성능이 무너지는
> 지점을 **측정 가능한 수치**로 찾아낸다.

- **로봇 코드는 고치지 않는다.** 주입기는 제어기와 로봇 사이의 토픽 경로에만 끼어든다.
- **같은 커밋·같은 시드면 같은 숫자**가 나온다. 안전 판정은 시뮬레이션 시계만 본다.
- **증거가 남는다.** 모든 실행이 시드·파라미터·궤적·이벤트 로그와 JUnit XML 을 남긴다.
- **rclpy 없이도 전부 돈다.** 안전 코어는 stdlib 만 쓰고, CI 는 ROS2 없이 단위·폐루프·프로토콜
  계약을 검사한다. 실제 ROS2 흐름은 컨테이너 프로브가 확인한다.

---

## 2. 무엇을 검증하는가 — 5+1 시나리오 (실측)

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
python3 -m pytest -q                                   # 단위·폐루프·실험·계약 E2E — 274 passed
python3 -m robot tests                                 # 스모크 + 시나리오 — 27 passed
python3 -m sim.ros2_bridge --demo watchdog             # Watchdog 자동 정지·복귀
python3 -m fault_injector.proxy_node --demo handover   # 오탐 정지 재현 (기준선과 나란히 출력)
python3 experiments/gate.py --seeds-scale 0.25 --rule point   # CI 게이트와 같은 25런 · 4/4
python3 reports/generate_report.py                     # 5시나리오 궤적·지연 PNG + 단일 HTML 리포트
```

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

### 4.4 CI — 세 개의 문

| 문 | 트리거 | 도는 것 | 실측 |
|---|---|---|---|
| 회귀 | `push`·`pull_request` | `pytest`(274) → `robot tests`(27) → 게이트 25런 | CI 런 **43 s** (설치 포함) |
| 컨테이너 스모크 | `push`·`pull_request` | `docker compose --profile e2e` 프로브 1회 | 잡 **1 m 8 s** |
| 야간 E2E 판정 | `schedule`(KST 04:00)·수동 | 흔들림 측정 → 컨테이너 프로브 **5회** → 판정·증적 | **PASS 5/5** · 뮤턴트 **4/5** 포착 |
| 야간 증명 | `schedule`(KST 04:00)·수동 | 게이트 **232런** · Wilson 95 % 구간 전체가 기준 통과 | **4/4** · 88.3 s |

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
| `reports/generate_report.py` | 5시나리오를 한 장으로 | 궤적 비교·지연 히스토그램 PNG + PNG 를 품은 단일 HTML |

리포트가 데이터에서 계산한 문장의 예: "지터의 평균 지연은 125 ms 로 핸드오버 94 ms 보다 크지만
p95 는 400 vs 620 ms — **정지를 가른 것은 평균이 아니라 꼬리**다."

---

## 6. 디렉터리

```text
cps-robot-fault-injection-qa/
├── sim/                       MuJoCo 차동구동 모델·물리 루프·ROS2 브리지(안전 코어 포함)
├── fault_injector/            패킷 주입기 코어 · 전송 shim · ROS2 프록시 · 시간 의존 프로파일
├── tests/
│   ├── unit/                  pytest — 코어·폐루프·실험·PokéWorld (174건)
│   ├── scenarios/             RF 시나리오 01~06 (24 테스트)
│   ├── smoke/                 RF 스모크 (3)
│   ├── e2e/                   rclpy 없는 프로토콜 계약 + Docker·야간 게이트 자산 검사 (33)
│   ├── keywords/ · resources/ RF 커스텀 키워드 · 공용 변수
├── experiments/               게이트·리플레이·뮤턴트·비용·PokéWorld
├── reports/                   리포트 생성기 + 산출물(gitignore)
├── docker/                    Dockerfile · compose · e2e/ (실환경 프로브·실행 스크립트)
├── docs/ARCHITECTURE.md       계약·결정론·검증 설계·트러블슈팅
└── .github/workflows/ci.yml   회귀 + 야간 증명
```

---

## 7. 진행 로그 (10일 계획 · 하루 1~3커밋)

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
| 14 | 컨테이너 E2E → 야간 회귀 게이트(증적·지터 문턱·다회 판정) | 274 테스트 · 흔들림 p99 **2.95 ms** · 뮤턴트 **4/5** · 증적 **94 % 절감** |

---

## 8. 면접용 핵심 포인트

1. **문제를 "재현 불가"에서 "파라미터가 있는 케이스"로 바꿨다.** 시드·시뮬레이션 시계·전송 shim
   세 가지로 비결정적 필드 장애를 CI 에서 도는 결정론적 검사로 만들었다.
2. **측정이 판단을 바꾼 사례를 숫자로 말할 수 있다.** 평균 지연 vs p95(정지를 가른 것은 꼬리),
   유실률 vs 연속 유실 길이, 안전정지 0회인데 odom 46 mm 드리프트. 셋 다 "전달률 100 %" 모니터를
   통과하는 실패 모드다.
3. **계층을 rclpy 밖으로 잘라 CI 를 가능하게 했다.** 안전 코어(stdlib) / 전송(5메서드 덕 타이핑) /
   ROS2 어댑터. 덕분에 ROS2 가 없는 환경에서 174개 테스트가 25초에 돌고, 같은 코어가 컨테이너의
   실환경 프로브에서 그대로 쓰인다.
4. **E2E 를 두 갈래로 나눠 "증명할 수 있는 것"을 구분했다.** 스텁 계약 테스트는 토픽 이름·메시지
   필드·QoS 상수·안전정지 전파를 실제 변환 코드로 검사하고, 컨테이너 프로브는 DDS 로 4토픽 흐름을
   확인한다. rclpy 가 없으면 exit 3 — 건너뛴 검사가 초록으로 읽히지 않게.
5. **결정론을 설계로 강제했다.** 채널×목적별 RNG 스트림 분리, 스케줄 지터는 해시 기반, 합성 순서
   보존. 그래서 "지연만 바꿨는데 잡음까지 달라져 결과를 못 믿는" 상황이 없다.
6. **결함을 찾고, 최소 개입으로 0 으로 만들고, 기본값은 건드리지 않았다.** 해제 뒤 묵은 명령이
   로봇을 재출발시키는 경로를 PokéWorld 가 잡았고(0.72 s 묵음 · 0.163 m), 전송 가드가 0.007 m 로
   줄였다. 기존 기준선 수치를 흔들지 않으려고 가드는 옵션으로 두고 실험에 증거를 남겼다.
7. **CI 비용을 설계했다.** PR 은 25런(10 s)으로 빠르게, 야간은 Wilson 95 % 구간이 기준을 통과할
   수 있는 최소 시드(232런)로 느리게. 72·36 시드로는 `--rule bound` 가 구조적으로 통과 불가라는
   것을 계산으로 보이고 시드를 재산정했다.

---

## 9. 한계

- 무선 링크 자체(802.11 재전송·로밍 시간)는 재현하지 않는다 — 애플리케이션 계층 주입과 프로파일
  파라미터로 근사한다.
- 스텁 E2E 는 QoS 를 집행하지 않고 상수만 고정한다(실제 동작은 컨테이너).
- 실기 하드웨어 검증은 다음 단계다. 브리지의 `ROS2BridgeNode` 가 그 자리를 비워 두었다.

---

## 10. 참고

- ROS2 Humble Hawksbill — <https://docs.ros.org/en/humble/>
- MuJoCo — <https://mujoco.readthedocs.io/>
- Robot Framework — <https://robotframework.org/>
- 내부 설계 문서 — [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) · 실험 안내 — [experiments/README.md](experiments/README.md)
