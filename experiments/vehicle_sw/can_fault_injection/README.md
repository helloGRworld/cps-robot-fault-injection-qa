# 가상 CAN 신호 결함 주입과 Fail-safe 검증 (차량 SW QA #1)

차량 SW QA 시리즈의 첫 편. 실제 차량·ECU·CANoe/CAPL·HIL 없이 **표준 라이브러리만으로**
가상 CAN 버스와 DBC 신호 코덱(리틀 엔디안 Intel · 빅 엔디안 Motorola · 부호 있는 2의 보수 ·
스케일·오프셋 · 물리값 범위 · CRC-8/SAE-J1850 · Alive Counter mod 16)을 만들고,
차량 제어 프레임 3개(10 ms · 20 ms)에 결함 7종을 고정 시드로 주입해 수신측 Fail-safe
모니터의 탐지율·오탐률·탐지 지연·진입 시점을 쟀다. 개인 학습 목적의 합성 시뮬레이션이며
ISO 26262 인증이나 AUTOSAR E2E 스택 실측이 아니다.

## 구성

| 경로 | 역할 |
|---|---|
| `dbc.py` | 가상 DBC 3메시지·13신호, 비트 배치(Intel/Motorola), 인코드·디코드, CRC-8/SAE-J1850, `VirtualCanBus`·`VirtualBusAdapter`, `PythonCanAdapter`·`open_socketcan`(python-can 지연 import) |
| `fault_injection.py` | 결정론적 PRNG(SplitMix64), 트래픽 생성, 결함 7종 주입, `FailSafeMonitor`, 시행·실험 집계 |
| `gate_can01.py` | 수치 계약 38개 검사 게이트 — `reports/vehicle-sw-can01/run.json` · `gate.json` · `gate-run.txt` |

## 가상 DBC

| 메시지 | ID | 주기 | 타임아웃 | 지터 상한 | 신호 |
|---|---|---|---|---|---|
| VEH_DYN | 0x120 | 10 ms | 30 ms | 15 ms | VEH_SPEED 0\|16@1 (0.01, 0) km/h · STEER_ANGLE 16\|16@1 (0.1, −780) deg · BRAKE_PRESS 32\|12@1 (0.1, 0) bar · ALIVE_CNT 44\|4@1 · CRC8 56\|8@1 |
| VEH_TQ | 0x121 | 20 ms | 60 ms | 30 ms | TQ_REQ 7\|12@0 부호 (0.1, 0) % · TQ_EN 11\|1@1 · ALIVE_CNT 16\|4@1 · CRC8 56\|8@1 |
| VEH_BRK | 0x122 | 20 ms | 60 ms | 30 ms | BRK_PEDAL 0\|8@1 (0.5, 0) % · BRK_PRESSURE 15\|16@0 (0.01, 0) bar · ALIVE_CNT 32\|4@1 · CRC8 56\|8@1 |

- CRC-8 은 CRC-8/SAE-J1850(poly 0x1D · init 0xFF · xorout 0xFF)으로 바이트 0..6 아래서
  계산해 바이트 7 에 넣는다. `b"123456789"` 검산값은 `0x4B`.
- 모니터 검출 순서: 타임아웃(1 ms 틱) → CRC(2회 연속) → 지터(2회 연속) →
  Alive 정지/건너뜀(2회 연속) → 물리값 범위(1회) → 스턱(5프레임 동결).
- 정상 트래픽: 신호마다 3 LSB 표준편차의 잡음, 도착 시각은 예정 시각 + 0..1 ms 지연.

## 실측 (2026-12-25 · Linux x86_64 · 4 vCPU · CPython 3.12.16 · 고정 시드 20261225+)

| 시나리오 | 메시지 (주기) | 탐지율 | 지연 중앙 (min~max) ms | 진입 프레임 | 사유 |
|---|---|---|---|---|---|
| frame_drop (5프레임 누락) | VEH_DYN (10 ms) | 200/200 | 20.788 (20.034~21.92) | 0 | TIMEOUT |
| jitter_stretch (10→22 ms × 4) | VEH_DYN (10 ms) | 200/200 | 34.493 (34.001~34.997) | 2 | JITTER |
| alive_stuck (값 반복) | VEH_TQ (20 ms) | 200/200 | 20.486 (20.005~20.999) | 2 | ALIVE_STUCK |
| alive_skip (+2씩 증가) | VEH_BRK (20 ms) | 200/200 | 20.487 (20.007~21.0) | 2 | ALIVE_SKIP |
| crc_corrupt (XOR 0x5A) | VEH_TQ (20 ms) | 200/200 | 20.437 (20.001~20.987) | 2 | CRC |
| range_violation (300 bar > 250) | VEH_BRK (20 ms) | 200/200 | 0.477 (0.01~0.99) | 1 | RANGE |
| stuck_at (5프레임 동결) | VEH_DYN (10 ms) | 200/200 | 40.502 (40.005~40.999) | 5 | STUCK_AT |

- 정상 트래픽: 200회 × 5,000 ms = **200,000프레임**, 오탐 **0/200 (0.0 %)**,
  Wilson 95 % 상한 1.8846 %. 모든 정상 프레임이 CRC·Alive·범위 검사를 통과했다.
- 모든 시나리오의 Fail-safe 진입 명령은 `SAFE_STATE`(TQ_REQ=0 · TQ_EN=0) 로 일치.
- 게이트: **38/38 PASS** (codec 10 · adapter 2 · normal 4 · scenario 21 · replay 1).

## 한계

- 실제 차량·ECU·게이트웨이·HIL 에서 잰 값이 아니다. 합성 트래픽의 시뮬레이션 결과다.
- `python-can`/`vcan0`(SocketCAN) 왕복은 이 CI 환경에 `python-can` 이 없어 미실행이다.
  `PythonCanAdapter` 변환은 가짜 Bus·Message 로만 검증했고,
  `open_socketcan()` 은 python-can 이 설치된 호스트에서 vcan0 로 확장할 수 있다.
- ISO 26262(ASIL)·AUTOSAR E2E Profile 1 적합성 검증이 아니다. CRC-8/SAE-J1850 과
  Alive Counter 검사는 그 개념을 단순화해 재현한 것이다.

## 실행

```bash
python3 experiments/vehicle_sw/can_fault_injection/fault_injection.py \
    --json reports/vehicle-sw-can01/run.json          # ~13 s
python3 experiments/vehicle_sw/can_fault_injection/gate_can01.py \
    --from-json reports/vehicle-sw-can01/run.json \
    --gate-json reports/vehicle-sw-can01/gate.json \
    --txt reports/vehicle-sw-can01/gate-run.txt       # 38/38 PASS
python3 -m pytest tests/unit/test_can_fault_injection.py -q   # 29 passed
```
