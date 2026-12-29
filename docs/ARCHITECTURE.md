# ARCHITECTURE — CPS 로봇 통신 장애 주입 QA

이 문서는 **왜 이렇게 만들었는가**를 남긴다. 코드가 무엇을 하는지는 각 모듈 docstring 이 더
자세하고, 여기서는 계층 사이의 계약·시간 모델·결정론의 출처·검증 설계와, 실제로 밟은 함정을
정리한다. 수치는 전부 이 저장소에서 재현 가능한 값이다(`python3 experiments/...`).

---

## 1. 한눈에 보기

```text
                 (3) 실행 모드 — 같은 코어, 세 가지 경로
  ┌──────────────────────────────────────────────────────────────────────────────┐
  │ ① 헤드리스 CI        Robot Framework / pytest / CLI                          │
  │     sim + bridge + in-memory transport + FaultInjectingTransport             │
  │ ② 스텁 E2E 계약      tests/e2e — 실제 to_ros_*/from_ros_* + 토픽 그래프      │
  │ ③ 실환경 ROS2        docker/e2e — rclpy 노드 3개, DDS, ROS_DOMAIN_ID 43      │
  └───────────────┬──────────────────────────────────────────────────────────────┘
                  │
  ┌───────────────▼───────────────┐   /cmd_vel_in                ┌──────────────┐
  │ 제어기(스크립트·RF 키워드)     │─────────────────────────────▶│  프록시 노드  │
  │  하트비트 100 ms               │                              │ 지연·유실·잡음│
  │  E-Stop 요청                   │◀────── /odom_faulty /scan_faulty ──┐         │
  └───────────────┬───────────────┘   /cmd_vel (열화된 링크)     └──────┬───────┘
                  │ /estop (안전 채널 — 주입 우회)                      │
  ┌───────────────▼──────────────────────────────────────────────────▼───────┐
  │ 브리지 (sim/ros2_bridge.py)                                                │
  │   ROS2BridgeCore : Watchdog · E-Stop · 상한 · NaN  ← stdlib 만, rclpy 무관 │
  │   SimBridgeRunner: 1 제어 주기 = 1 물리 틱, /odom·/scan·/estop_state 발행   │
  └───────────────┬──────────────────────────────────────────────────────────┘
                  │ set_cmd_vel(v, w)
  ┌───────────────▼──────────────────────────────────────────────────────────┐
  │ MuJoCo 차동구동 (sim/mujoco_sim.py, sim/robot_model.xml)                  │
  │   물리 정답(x, y, yaw) / 엔코더 오도메트리 / 181빔 LiDAR(mj_ray)           │
  └───────────────┬──────────────────────────────────────────────────────────┘
                  │ 틱 시계열 · 프레임 · 이벤트
  ┌───────────────▼──────────────────────────────────────────────────────────┐
  │ 증적: RF output/log/report · JUnit XML · reports/*.png·md·html · 게이트    │
  └──────────────────────────────────────────────────────────────────────────┘
```

Mermaid 로 같은 그림:

```mermaid
flowchart LR
  C["제어기<br/>하트비트 / E-Stop"] -- "/cmd_vel_in" --> P["프록시<br/>지연·유실·잡음"]
  P -- "/cmd_vel" --> B["브리지 코어<br/>Watchdog · E-Stop · 상한"]
  C -- "/estop (우회)" --> B
  B -- "set_cmd_vel" --> S["MuJoCo<br/>차동구동 + LiDAR"]
  S -- "정답 · 엔코더" --> B
  B -- "/odom · /scan" --> P
  P -- "/odom_faulty · /scan_faulty" --> C
  B -- "/estop_state (우회)" --> C
  S --> E["증적<br/>RF · JUnit · PNG · 게이트"]
```

**핵심 원칙:** 프록시는 로봇을 고치지 않는다. `if test_mode` 같은 분기를 로봇 코드에 넣지 않고
전송 계층과 노드 수명만 건드려, 주입 결과가 실기 성능으로 이어지게 한다. 이 원칙이 깨지면
"시뮬에서 통과"가 "실기에서 통과"를 뜻하지 않게 된다.

---

## 2. 컴포넌트 계약

### 2.1 시뮬레이터 — `sim/robot_model.xml`, `sim/mujoco_sim.py`

| 항목 | 값 / 계약 |
|---|---|
| 모델 | MJCF 차동구동 베이스, 바퀴 반경·윤거는 `Geometry` 로 노출 |
| 제어 주기 | 기본 20 ms (`control_period`), 물리 substep 은 timestep 으로 분할 |
| 자세 | `sim.pose` = **물리 정답** (x, y, yaw) |
| 오도메트리 | `sim.odometry` = 엔코더 적분값 — 정답과 분리해 둔다(드리프트 측정의 기준) |
| LiDAR | 181빔, ±135°, `mj_ray` — 빔 인덱스 0 이 `angle_min`(오른쪽), REP-103 규약 |
| 시간 | 시뮬레이션 시계만. 벽시계·스레드 없음 → 같은 입력 = 비트 단위 같은 결과 |
| 무작위성 | 없음(물리만). 모든 난수는 주입기에서 온다 |

### 2.2 브리지 — `sim/ros2_bridge.py`

**안전 코어(`ROS2BridgeCore`)** 를 rclpy 밖에 두는 것이 이 파일의 설계 중심이다. Watchdog 과
E-Stop 은 "통신을 잃었을 때 무엇을 하지 않는가"의 규칙이고, 그 규칙은 ROS2 설치 여부와 무관하게
검증되어야 한다.

```text
NOMINAL ──(age ≥ watchdog_timeout)──▶ WATCHDOG_STOP ──(새 /cmd_vel)──▶ NOMINAL
NOMINAL / WATCHDOG_STOP ──(/estop true)──▶ ESTOP ──(/estop false)──▶ NOMINAL
```

| 입력 | 판정 | 근거 |
|---|---|---|
| `/cmd_vel` NaN·Inf | 버리고 **마지막 수신 시각도 갱신하지 않는다** | NaN 이 계속 흐르면 Watchdog 이 영원히 리셋되어 마지막 정상 명령으로 계속 달린다 |
| `/cmd_vel` 상한 초과 | `max_linear_speed`(0.5)·`max_angular_speed`(2.0) 로 포화 | 기구 상한 이전 1차 방어, 포화 사실을 이벤트로 남긴다 |
| E-Stop 중 명령 | 수신만 기록, 인가 0 (`cmd_vel_rejected`) | 정지 중 명령은 증거일 뿐 구동이 아니다 |
| E-Stop 해제 | `last_cmd`·`last_cmd_t` 를 지운다 → **새 명령으로만 재출발** | 끊긴 사이 쌓인 옛 명령 재실행이 실제 사고 경로 |
| 명령 없음 | age 계산 불가 → 서 있기만 한다(Watchdog 미가동) | "한 번도 못 받은 링크"와 "끊긴 링크"는 다르다 |

**전송 계약 (덕 타이핑, 5+1 메서드)** — 러너는 전송을 아래로만 본다. 이 계약 덕분에 같은 러너가
인메모리·주입 shim·ROS2 싱크 어디서든 돈다.

```text
poll_cmd_vel() -> Twist | None          poll_estop() -> bool | None
publish_odom(frame) / publish_scan(frame) / publish_estop_state(frame)
publish_ground_truth(frame)            # publish_ground_truth 설정 시에만
```

**발행 주기** `/odom` 50 Hz(매 틱) · `/scan` 10 Hz · `/estop_state` 2 Hz + **변화 시 즉시**.
`/estop_state` 는 `TRANSIENT_LOCAL`(depth 1) — 늦게 붙은 모니터도 마지막 상태를 받는다.

**관측 계약(중요):** `/estop_state` 의 Bool 은 **E-Stop 래치 전용**이다. Watchdog 정지는 여기에
나타나지 않는다 — 자동 복귀하는 상태와 사람이 푸는 상태를 한 비트에 섞으면 모니터가 "누가
멈췄나"를 구분할 수 없다. Watchdog 정지는 `/odom` twist 가 0 이 되는 것으로 읽는다.
(`tests/e2e/test_ros2_e2e_contract.py::test_watchdog_stop_is_visible_only_through_odom_not_estop_state`)

### 2.3 주입기 — `fault_injector/proxy_node.py`

| 채널 | 방향 | 기본 장애 |
|---|---|---|
| `cmd_vel` | 상향(제어기→로봇) | 지연·지터·유실·명령 잡음 |
| `odom`, `scan` | 하향(로봇→제어기) | 유실·위치/거리 잡음 |
| `estop`, `estop_state` | 안전 | **구조적 무손실** (지연 0, 유실 0, 잡음 0) |

전송 순서는 고정이다: **유실 판정 → 잡음(송신 시점 1회) → 지연 → 힙**. 잡음을 송신 시점에
적용하므로 지연을 바꿔도 같은 프레임은 같은 잡음값을 갖는다. 지연은 `stamp` 를 바꾸지 않고 도착
시각만 늦춘다(왜곡이 아니라 이동).

`ChannelStats` 는 유실률만이 아니라 **연속 유실 길이(`max_drop_streak`)** 와 **재결합 몰림
(`max_batch`)** 을 남긴다 — 안전 여유를 가르는 것이 그 둘이기 때문이다.

### 2.4 프로파일 — `fault_injector/profiles.py`

| 프로파일 | 주입 모양 | 핵심 성질 |
|---|---|---|
| `HandoverSpikeProfile` | 구간 동안 보낸 프레임이 **구간 종료까지 대기** 후 한꺼번에 도착 | 일정 지연으로는 재현되지 않는 "도착 정지" — 제어기는 40/40 보냈는데 오탐 정지 |
| `BurstLossProfile` | 버스트 구간에서 **연속** 유실 | 같은 유실률의 균일 유실보다 위험: 유실률이 아니라 연속 길이가 정지를 가른다 |
| `SensorDriftProfile` | 프레임 **타임스탬프**에 비례한 바이어스(무상태) | 물리는 그대로, 위치 추정만 조용히 틀어진다 |
| `LayeredProfile` / `layered()` | 지연 합 · 유실 OR · 잡음 순차 | **넘긴 순서가 계약** — 앞이 버린 패킷의 난수는 뒤가 소비하지 않는다 |

주기 지터는 공유 RNG 를 쓰지 않고 `blake2b(seed:tag:index)` 로 만든다 — 스케줄 파라미터를
바꿔도 잡음 실현값이 밀리지 않는다.

### 2.5 오케스트레이션 — `tests/keywords/RobotSimLibrary.py`

키워드 1회 = 물리 1틱. `Hold Velocity` 가 하트비트 스케줄을 힙에 넣고 `advance_to()` 가 틱 시작
시각마다 만기분을 전송하는 규칙은 `SimBridgeRunner.run()` 과 같다 — 그래서 키워드로 돌린 4초
주행이 CLI `run_case(script="hold")` 와 같은 숫자(1.1686 m · final_x 1.173088)를 낸다.
`tests/unit/test_keywords.py::test_hold_matches_cli_baseline` 이 이를 고정한다.

키워드는 **사실만 만들고 판정하지 않는다**. 라이브러리에 임계값을 넣으면 시나리오마다 기준이
다른데도 한 곳에 뭉치고, 리포트에서 "왜 떨어졌는지"의 근거가 사라진다.

---

## 3. 결정론 — 숫자가 같은 이유

1. **시계는 하나다.** 모든 판단(Watchdog 경과, 도착 예정 시각, 메시지 stamp)이 `sim.time` 을 쓴다.
   실시간 속도가 흔들려도 안전 판정은 변하지 않는다. ROS2 노드에서도 `use_sim_time` 을 쓰면 같다.
2. **시드 → 스트림이 함수다.** `random.Random(f"{seed}:{channel}:{purpose}")` — 채널(3) × 목적
   (drop/delay/noise) 스트림이 독립이다. 지연 파라미터만 바꿔도 잡음 실현값이 그대로라,
   "무엇 때문에 결과가 달라졌는가"를 한 축으로 좁힐 수 있다.
3. **스케줄 난수는 해시다.** 프로파일의 주기 지터는 해시 기반이라 RNG 소비 순서와 무관하다.
4. **합성 순서가 고정이다.** `layered()` 는 넘긴 순서를 보존하고, 같은 시드·같은 순서면 같은 결과.
5. **양자화를 숨기지 않는다.** 20 ms 제어 주기에서 3 ms 지연은 다음 틱 도착이다. `delay_ms` 는
   설정값이 아니라 실제 큐 체류 시간을 기록한다.

증명: 같은 커밋에서 `pytest` 전부 통과 · 게이트 야간 시드 블록(338런)이 결정론적 · CI(py3.12,
mujoco 4.1.0)와 로컬(mujoco 4.0.1)의 certify 값이 숫자까지 동일(오탐 0/96, 감지 95/96, p95 0.66 s).

---

## 4. 검증 설계 — 무엇을 어떤 층에서 증명하는가

| 층 | 도구 | 증명하는 것 | 증명하지 못하는 것 |
|---|---|---|---|
| 단위 | `tests/unit/test_watchdog.py`, `test_fault_injector.py`, `test_profiles.py` | 안전 코어의 경계값·전이·RNG 분리 | 실제 로봇 거동 |
| 폐루프 | `tests/unit/test_ros2_bridge.py`, `test_fault_proxy.py`, `test_keywords.py` | 주입이 물리를 통해 안전정지·주행거리로 나타남 | 토픽 이름·메시지 필드 |
| 시나리오 | `tests/scenarios/01~06` (RF) | 사람이 읽는 문장으로 고정된 판정 | 확률적 성질(시드 운) |
| 계약 E2E | `tests/e2e` (rclpy 없음) | 토픽 이름·QoS·메시지 왕복·안전정지 전파·텔레메트리 지연 | DDS 직렬화·실제 전달 |
| 실환경 E2E | `docker/e2e/ros2_e2e_probe.py` | 실제 rclpy 노드 3개로 4토픽 흐름·E-Stop·재출발 | 무선 링크 자체(앱 계층 주입) |
| 실험 | `experiments/*` | "이 결론이 우연인가" — 확률·재현·뮤턴트·비용·PokéWorld | 실기 하드웨어 |

### 4.1 스텁 E2E 가 실제 코드를 돌리는 방법

`tests/e2e/stub_ros2.py` 는 `sim.ros2_bridge` 의 모듈 전역 메시지 클래스(`OdometryMsg` 등)를
스텁으로 잠시 바꿔 끼우고 `_require_ros2` 를 무력화한다. 그러면 `to_ros_odom`·`from_ros_scan`
같은 **실제 변환 코드**가 스텁 위에서 실행된다 — 필드가 빠지면 AttributeError 로 즉시 깨진다.
노드 배선(`ROS2BridgeNode`·`FaultProxyNode`)은 같은 토픽·같은 콜백 의미로 재현하고, 한 제어
주기의 순서도 실제 스택과 같다.

```text
① 제어기 → /cmd_vel_in
② 프록시 flush → /cmd_vel → 브리지 콜백(core.on_cmd_vel)
③ 브리지 tick → 안전 판정 → 물리 1틱 → /odom · /scan · /estop_state
④ 프록시 flush → /odom_faulty · /scan_faulty
```

토픽 이름은 **소스에서 읽어** 계약 표와 대조한다(프록시는 기본 인자 리터럴). `/cmd_vel` 과
`/cmd_vel_in` 한 글자 차이는 모든 헤드리스 테스트를 통과하고 컨테이너에서만 침묵한다.

### 4.2 컨테이너 E2E

```bash
docker compose -f docker/docker-compose.yml --profile e2e run --rm e2e
#   rclpy 있음 → ros2_e2e_probe.py (노드 3개 · MultiThreadedExecutor · DDS)
#   rclpy 없음 → pytest -q tests/e2e (같은 진입점이 환경을 보고 고른다)
```

프로브는 느슨하게 판정한다(발견 8 s 대기, 이동 > 0.3 m, E-Stop 후 5 cm 이내, 재출발 > 0.1 m).
ms 단위 등식은 스텁 테스트의 몫이고, 여기서는 **고리가 닫혔는가**만 본다. rclpy 가 없으면
exit 3 — 건너뛴 검사가 초록으로 읽히지 않게.

`ROS_DOMAIN_ID` 는 개발 셸 42 / E2E 43 으로 분리한다. 같은 도메인이면 열어 둔 개발 컨테이너의
토픽과 섞여 "구독자가 왜 두 개인가" 같은 혼란이 생긴다.

### 4.3 PokéWorld — 성질이 우연인지 재기

시나리오 06 은 한 번을 고정하고, `experiments/history_pairs.py` 는 그 성질이 시드·이력과 무관하게
성립하는지 잰다.

| 질문 | 구성 | 지표 | 2026-12-10 실측 |
|---|---|---|---|
| **Persistence** | 단절 0.8 s 안에서 E-Stop, 재결합 배치가 쏟아진 뒤 해제 · odom/scan 코루션 σ20 mm · 시드 3 | `safe_state_held`(정지 중 인가 명령) · `estop_latched_across_blackout` · `pose_jump_m` · `resumed_m` · `odom_stamps_monotonic` | **k/3 = 3/3** · 0.000 m/s · 래치 유지 · 6.1 mm · 0.248 m · 주행 0.606 m(기준선 0.989, −384 mm) · odom rms 38.3~41.3 mm |
| **Paired History** | 같은 자세·시각(1.6 s)에 도달한 정상 / E-Stop 후 / Watchdog 후 세계 → 같은 입력 | 분기 자세차 · 이후 지문(9자리) 동일 여부 · 최대 편차 | 자세차 **0.000 m** · 궤적 **비트 동일(0.000 mm)** · 이력은 실제로 다름(음성 대조 포함) |
| **No replay** | 제어기 1.0 s 사망 · E-Stop 해제 1.5 s · 단절(0.8~1.6)에 갇힌 명령이 1.6 s 도착 | `replayed_after_release`(해제 전에 보낸 명령이 해제 후 인가된 건수) · `stop_episodes` | 진단 **1건 / 720 ms 묵음 / 0.163 m 재출발** → 전송 가드 **0건 / 0.007 m** |

**왜 이 세 질문인가.** 통신 장애 QA 에서 놓치기 쉬운 실패는 "기능이 틀렸다"가 아니라
"잠깐 안 보였다 돌아왔더니 상태가 달라져 있다"이다. Persistence 는 그 상태 보존을, Paired
History 는 **이력이 미래를 바꾸지 않는다**는 성질(안전 코어가 래치·타이머 잔향을 몰래 들고 있지
않음)을, No replay 는 사람이 안전정지를 푼 뒤 묵은 명령이 로봇을 다시 깨우는 경로를 겨냥한다.
세 번째는 실제로 결함을 찾았다 — 아래 트러블슈팅 6.

**가드는 기본 꺼짐.** `AuditedTransport` 는 송신 시각을 보존해 진단하고, `guard=True` 일 때만
해제 이전 프레임을 버린다. 기본 동작을 바꾸면 Day 7~9 의 기준선(1.1686 m · trips 1 · batch 8 …)이
전부 재산정 대상이 되기 때문에, 이 실험은 "진단 → 최소 개입 → 0" 을 같은 표에 남기는 쪽을 택했다.

---

## 5. CI — 네 개의 문

| 문 | 트리거 | 도는 것 | 실측 |
|---|---|---|---|
| 회귀 | `push`·`pull_request` | `pytest`(5,242) → `robot tests`(27) → 게이트 PR 예산(`--rule unified --mode pr`) | 잡 **769 s** (2026-12-29 push 실행 · 설치 포함) |
| 컨테이너 스모크 | `push`·`pull_request` | `docker compose --profile e2e` 프로브 1회 | 잡 **약 60~70 s** (2026-12-29 push 67 s · 2026-12-27 야간 79 s) |
| 야간 E2E 판정 | `schedule`(KST 04:00)·`workflow_dispatch` | 흔들림 측정 → 컨테이너 프로브 **5회** → 판정·증적 | 잡 176 s · PASS 5/5 · 뮤턴트 4/5 포착 (2026-12-27 야간) |
| 야간 증명 | `schedule`(KST 04:00)·`workflow_dispatch` | 게이트 **338런**(`--rule unified --mode nightly`: 오탐 96 · 감지 96 · 반응 73 · 콜드스타트 73) — Wilson 95 % 구간 전체가 기준 통과 | 잡 183 s · 게이트 자체 162.5 s · 4/4 PROVEN → CERTIFIED (2026-12-27 야간) |

- 증적은 `reports/ci/`(gitignore) → `actions/upload-artifact@v7`(`if: always()`) →
  `experiments/ci_summary.py` 가 Job Summary 표로 접는다.
- 야간은 **시드 고정 블록**이라 초록이면 내일도 초록이고, 빨강이면 안전 코어가 실제로 바뀐 것이다.
- certify 시드 수는 Wilson 구간이 임계값을 통과할 수 있는 최소치에서 잡았다(96·96·73·73). 72·36
  으로는 `--rule bound` 가 구조적으로 통과 불가(0/72 상한 5.1 % > 5 %, 35/36 하한 85.8 % < 90 %).
- 같은 `ci.yml` 안에 C++17 안전 모니터 잡(GoogleTest 30 · 약 21~23 s)이 있고, 별도 `static-analysis.yml` 이
  push/PR 마다 정적 분석 게이트(cppcheck·ruff·mypy·bandit · 정적 분석 QA #1~#16 · 약 4분)를 돌린다.

---

## 6. 트러블슈팅 — 실제로 밟은 함정

1. **"평균은 멀쩡한데 멈춘다"** — 핸드오버의 평균 지연 125 ms 는 지터보다 낮은데 p95 는 400 vs
   620 ms. 정지를 가른 것은 평균이 아니라 **꼬리**다. 지표에 p95·최대 도착 간격을 넣은 이유.
2. **"유실률이 같은데 결과가 다르다"** — 버스트 42.5 % 와 균일 40 % 는 총량이 비슷하지만 연속
   길이 6 vs 3 이 정지 여부를 가른다. `max_drop_streak` 를 1급 지표로 둔 이유.
3. **"드리프트는 조용하다"** — 안전정지 0회·간격 100 ms 인데 odom rms 46.4 mm. 안전 지표만 보면
   통과하는 실패 모드라서, 정답–추정 쌍을 같은 stamp 로 짝지어 오차를 따로 잰다.
4. **Watchdog 이 보는 것은 나이의 절대값이 아니라 도착 간격이다.** 일정 지연(400 ms)은 간격을
   벌리지 않아 트리거 0회지만, 로봇은 늦은 명령을 계속 따른다(반응 0.82 s · 247 mm 더 주행).
   "정지하지 않았다"와 "안전하다"는 다르다.
5. **`robot --dryrun` 은 MuJoCo 없이 돈다** — 라이브러리가 RF 데코레이터·시뮬레이터를 지연
   임포트하고, RF 가 없으면 no-op 데코레이터로 폴백한다. CI 가 물리 엔진 없이 키워드 해석을
   검사할 수 있는 이유.
6. **묵은 명령 재생(찾은 결함)** — 지연 큐에 갇힌 프레임은 해제 이후에 도착해도 "새 명령"으로
   취급됐다. 제어기가 죽고 단절에 마지막 명령이 남은 경우, 해제 1.5 s 뒤 1.6 s 에 0.72 s 묵은
   프레임이 로봇을 0.163 m 재출발시켰다. 전송 가드(해제 이전 프레임 폐기)로 0.007 m(=물리
   코스트)까지 줄였다. 가드는 실험 계층에 있고 기본 꺼짐 — 안전 코어의 공개 계약을 바꾸지 않는다.
7. **토픽 한 글자** — `/cmd_vel` vs `/cmd_vel_in` 은 헤드리스 테스트 전부를 통과하고 컨테이너에서만
   침묵한다. 소스에서 토픽을 읽어 계약 표와 대조하는 테스트를 둔 이유.
8. **DDS 발견 지연** — 프로브가 구독자 수를 기다리지 않고 바로 발행하면 첫 명령이 사라진다.
   `count_subscribers("/cmd_vel_in") >= 1` 과 첫 텔레메트리를 8 s 까지 기다린 뒤 시작한다.
9. **CI 와 로컬의 mujoco 버전 차이(4.1.0 vs 4.0.1)** — certify 수치가 같았다. 물리 모델이 단순
   하고 접촉이 없어 해석적 해와 일치하기 때문. 버전을 README 에 적어 두는 이유이기도 하다.

---

## 7. 한계와 다음

- **무선 링크 자체를 재현하지 않는다.** 주입은 애플리케이션 계층(토픽 전송)에서 일어난다.
  실제 802.11 재전송·로밍 시간은 프로파일 파라미터로 근사한 값이다.
- **스텁 E2E 는 QoS 를 집행하지 않는다.** `transient_local` 은 상수로 선언만 하고, 실제 QoS
  동작은 컨테이너 프로브가 본다.
- **실기 하드웨어 검증은 없다.** 같은 코어를 실기 노드에 붙이는 것이 다음 단계다(브리지의
  `ROS2BridgeNode` 가 그 자리를 이미 비워 두었다).
- **가드는 프로토타입**이다. 안전 코어 계약으로 승격하려면 Day 7~9 기준선 재산정과 시나리오
  재승인이 필요하다.
