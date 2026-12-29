# CAN 네트워크 관리(NM) 상태 전이·버스오프 복구 감독 결함 주입 (차량 SW QA #29)

차량 SW QA 시리즈의 스물아홉 번째 편. 실제 차량·ECU·CAN 트랜시버·CANoe·AUTOSAR
CanNm 스택·ISO 11898-1 하드웨어 없이 **표준 라이브러리만으로** 가상 CAN NM 노드
두 벌(기준·결함)을 만들었다. 노드 A(합성 주소 풀 4택)가 NM 상태 5종 —
BUS_SLEEP(BS) · PREPARE_BUS_SLEEP(PBS) · REPEAT_MESSAGE(RM) · NORMAL_OPERATION(NO) ·
READY_SLEEP(RS) — 을 오가고, 피어 B(합성 주소 풀 4택)의 NM PDU(rm 비트 0/1)와 로컬
네트워크 요청이 전이를 부른다. 오류 구속(송신 오류 TEC +8 × 4 · ERROR_PASSIVE 127 ·
BUS_OFF 255)과 버스오프 복구(느린 복구 지연 400 ms → 16개/스텝 × 8스텝 = 128개
열성 비트 열)의 결함 16종과 의도된 한계 1종을 주입했다.

개인 학습·합성 가상 시뮬레이션이며 실제 차량 버스·ECU·NM 스택 검증이 아니다.
상태 이름·타이머·오류 카운터 규칙은 학습용으로 단순화한 합성 규칙이고, 노드 주소·
NM CAN ID·VIN 꼬리는 시드가 고르는 합성 값이다.

## 구성

| 경로 | 역할 |
|---|---|
| `nm_busoff_model.py` | 합성 NM 상수 · `BusIdentity` · `pick_identity` · `Segment`(NM 상태 5종 · 타이머 4종 · 오류 구속 · 버스오프 복구 · 합성 결함 17종) · `NmMonitor`(epoch 분류) · `classify_epoch` · SplitMix64 · 시드 파생(`seed_for`) · Wilson 구간 |
| `nm_busoff_sim.py` | 17구간 612스텝(100 ms 격자 · 61,200 ms) 타임라인 · 시나리오 16종 + 한계 1종 스펙 · `_run_timeline` · 정상 3갈래 · 같은 시드 대조 · 고정 프로브 27행 · 대표 추적 · `run_experiment()` |
| `gate_nm29.py` | 골든 계약 3,857개 검사 게이트 — `reports/vehicle-sw-nm29/run.json` · `gate.json` · `gate-run.txt` |

## 합성 CAN NM·오류 구속 규칙

- **노드**: 감독 노드 A(합성 주소 풀 0x21·0x24·0x2A·0x31) · 피어 B(0x22·0x23·0x25·0x26) ·
  NM CAN ID 0x400~0x4FF · VIN 꼬리 2바이트. 관측 줄에는 주소를 쓰지 않고 시행
  다이제스트에만 반영한다.
- **NM PDU 송신**: RM·NO·RS 에서 메시지 주기 500 ms 마다 송신하고 rm 비트는 RM 에서만
  1 이다. RM 진입 시 그 스텝에 바로 1건 보낸다.
- **NM 상태 전이(합성)**
  - 로컬 요청(NET_REQ_ON): BS→RM, PBS→RM, RS→NO. BS 에서 요청이 없으면 RM 에서
    600 ms 뒤 RS, 요청이 있으면 NO 로 간다.
  - NM PDU 수신(PEER_NM): BS/PBS 에서 rm 비트와 무관하게 기동(RM), 깨어 있는
    상태에서 rm=1 이면 RM 재진입(반복 타이머·송신 주기 재시작). 수신은 NM 타임아웃
    (1,500 ms)을 갱신한다.
  - 요청 해제(NET_REQ_OFF): NO→RS.
  - NM 타임아웃: RS·NO·RM 에서 1,500 ms 동안 NM PDU 를 받지 못하면 PBS, PBS 에서
    대기 슬립 500 ms 뒤 BS. PBS 에서도 NM PDU 나 로컬 요청은 RM 기동이다.
- **오류 구속(합성)**: 송신 오류 버스트는 4건(TEC +32)이다. TEC > 127 이면 ERROR_PASSIVE,
  TEC > 255 면 BUS_OFF. 버스오프 동안 NM 상태·타이머를 동결하고 NM PDU 송신을 멈춘다.
  버스오프에 들어간 스텝부터 느린 복구 지연 4스텝(400 ms)을 센 뒤 매 스텝 16개씩
  128개 열성 비트 열을 채우면 TEC·REC 0 · ERROR_ACTIVE 로 복구하고, 동결했던 타이머
  마감을 버스오프 기간만큼 민다.
- **감독관**: 기준·결함 노드의 관측 `(NM 상태, 오류 상태, TEC, REC, 요청, 복구 진행,
  이번 스텝 출력)`을 락스텝 대조하고, 어긋남 구간(epoch)이 닫히면 구간 전체의 관측
  (상태 문자열 포함)으로 사유를 하나 정한다. 300 ms 래치 뒤 복구로 센다.

## 타임라인 61,200 ms · 17구간 · 612스텝

- 구간 = 시나리오 1종, 36스텝(3,600 ms) · 스텝 100 ms 격자.
- 스텝 0 = `RESET`, 스텝 1~6 = 준비, 스텝 7~28 = 결함 창, 스텝 29 = `RESET`(수렴),
  스텝 30~35 = `IDLE`. 결함 창은 `[7, 29)` 스텝(fault_start_ms = 구간 시작 + 700,
  fault_end_ms = 구간 시작 + 2,900).
- 조작 종류: `NET_REQ_ON` · `NET_REQ_OFF` · `PEER_NM`(rm 0/1) · `ERR_BURST` · `RESET` ·
  `IDLE`. 한 타임라인에 조작 142개 · `IDLE` 470개.
- 정상 갈래 3개: 전체 흐름(17구간 · 612스텝) · 기동·반복 메시지(구간 0~4 · 180스텝) ·
  슬립·오류 구속(구간 5~16 · 432스텝).

## 시나리오 17종 (16 탐지 대상 + 1 의도된 한계)

| 시나리오 | 도메인 | 결함 주입 (창 ms) | 첫 탐지 ms | 복구 시각 ms | 탐지 |
|---|---|---|---:|---:|---|
| `wake_ignored` | WAKE | 700~2900 BUS_SLEEP 에서 NET_REQ_ON 무시 | 700 | 3000 | 200/200 |
| `wake_skips_repeat_message` | WAKE | NET_REQ_ON 에 RM 대신 NO 로 바로 진입 | 4300 | 5200 | 200/200 |
| `repeat_message_not_exited` | REPEAT | 반복 타이머 600 ms 가 끝나도 RM 유지 | 8500 | 10300 | 200/200 |
| `repeat_message_exits_early` | REPEAT | 반복 타이머 600 ms → 200 ms 조기 종료 | 11700 | 12400 | 200/200 |
| `repeat_bit_tx_missing` | REPEAT | RM 송신 NM PDU 의 rm 비트 0 | 15100 | 15900 | 200/200 |
| `ready_sleep_request_ignored` | SLEEP | NO 에서 NET_REQ_OFF 무시 | 18800 | 21100 | 200/200 |
| `nm_timeout_not_entered` | SLEEP | RS 에서 NM 타임아웃 1,500 ms 미진입 | 23300 | 24700 | 200/200 |
| `bus_sleep_still_transmits` | SLEEP | BS 에서 주기마다 NM PDU 송신 | 27900 | 28200 | 200/200 |
| `passive_wakeup_ignored` | RX | BS 에서 피어 NM PDU(rm=1) 무시 | 29500 | 31900 | 200/200 |
| `repeat_bit_ignored_in_ready_sleep` | RX | RS 에서 rm=1 수신 무시 | 34100 | 35400 | 200/200 |
| `nm_rx_not_resetting_timeout` | RX | NM PDU 수신이 타임아웃 미갱신 | 37700 | 39100 | 200/200 |
| `error_passive_not_entered` | CONFINE | TEC > 127 에도 ACTIVE 유지 | 40600 | 41200 | 200/200 |
| `bus_off_not_entered` | CONFINE | TEC > 255 에도 PASSIVE 유지 | 44600 | 46300 | 200/200 |
| `bus_off_tx_allowed` | CONFINE | BUS_OFF 중 주기가 되면 NM PDU 송신 | 48400 | 49200 | 200/200 |
| `recovery_early` | RECOVER | 복구를 스텝당 32개씩 세어 4스텝 일찍 | 52200 | 53500 | 200/200 |
| `slow_recovery_delay_skipped` | RECOVER | 느린 복구 지연 400 ms 건너뜀 | 55400 | 57100 | 200/200 |
| `arbitration_lost_unobservable` (한계) | — | NM_TX 마다 중재 패배 표본 4개(시행당 20 · 전체 4,000) | — | — | **0/200** |

- 첫 탐지 ms 는 타임라인 전체 기준(구간 k = k×3,600 ms + 결함 창 시작 700 ms).
  탐지 지연 = 첫 탐지 − 결함 창 시작: 0 ms 4종(기동 무시 · RM 건너뜀 · rm 비트 ·
  수동 기동 무시), 100 ms 1종(요청 해제 무시), 200 ms 1종(반복 메시지 조기 종료),
  300 ms 1종(오류 수동 미진입), 600 ms 1종(반복 메시지 갇힘), 700 ms 2종(BUS_OFF
  미진입 · 느린 복구 지연 건너뜀), 900 ms 1종(BUS_OFF 중 송신), 1,000 ms 3종(타임아웃
  미진입 · rm=1 무시 · 수신 타임아웃 미갱신), 1,100 ms 1종(조기 복구), 2,000 ms 1종
  (버스 슬립 중 송신)이다.
- 복구 시각 = 마지막 어긋남 + 300 ms 래치와 수렴 리셋(스텝 29) 중 늦은 쪽이다.
- 한계 `arbitration_lost_unobservable` 은 NM PDU 송신마다 중재 패배 표본 4개를
  쌓아 시행당 20개 · 전체 4,000개를 남기지만 관측이 기준과 같아 사유 0건이다.

## 고정 벡터

- 시드 20261252: `seed_for 0 14D78DE3710FB322` · `1 83B79EFAFEF629C3`.
- 기준 시드 합성 식별자: 노드 `31` · 피어 `25` · NM ID `460` · VIN 꼬리 `5510`.
- 대표 추적(`recovery_early`) 시드 `2117290152325032031` · 노드 `21` · 피어 `22` ·
  NM ID `423` · VIN 꼬리 `82A2`.
- 대표 추적: 612스텝 · 어긋남 11스텝(52,200~53,200 ms) · 첫 탐지 52,200 ms ·
  복구 53,500 ms(래치 300 ms) · 종료 다이제스트 `96af8e67a24a670c`
  (같은 시드 두 번 일치).
- 프로브 27행: `empty_view` = `- || nm=BS err=ACTIVE tec=0 rec=0 req=0 boff=0` ·
  `wake_local_cycle` = `@1 WAKE local state=RM ; @1 NM_TX rm=1 state=RM ; @6 NM_TX
  rm=1 state=RM ; @7 REPEAT_EXIT to=NO` · `bus_off_recover` = `@10 ERR_PASSIVE
  tec=128` → `@14 BUSOFF tec=256` → `@25 BOFF_RECOVER seq=128` → `@27 NM_TMO
  state=PBS` · `fault_bus_off_tx_allowed` = `@16 NM_TX rm=0 state=NO` ·
  `fault_limit_arbitration_lost` == `wake_local_cycle`.
- Wilson 95 % 구간: 0/600 [0.0, 0.6362] · 0/200 [0.0, 1.8845] · 200/200 [98.1155,
  100.0] · 0/3200 [0.0, 0.1199] · 3200/3200 [99.8801, 100.0] · 0/3400 [0.0, 0.1129] ·
  0/4200 [0.0, 0.0914].

## 실행

```bash
python3 experiments/vehicle_sw/nm_busoff/nm_busoff_sim.py \
    --json reports/vehicle-sw-nm29/run.json
python3 experiments/vehicle_sw/nm_busoff/gate_nm29.py \
    --from-json reports/vehicle-sw-nm29/run.json \
    --gate-json reports/vehicle-sw-nm29/gate.json \
    --txt reports/vehicle-sw-nm29/gate-run.txt      # 3,857/3,857 PASS
python3 -m pytest tests/unit/test_nm_busoff.py -q   # 140 passed
```

- Linux x86_64 · 4 vCPU · CPython 3.12.16 · 표준 라이브러리만 · 실행 약 5.7초.
- 게이트 그룹: model 201 · normal 172 · scenario 1,723 · contract 1,742 · replay 19.
- 정상 3갈래 × 200회 오탐 0/600 · 탐지 3,200/3,200 · 격리·복구 3,200 ·
  대조 오탐 0/3,400 · 한계 0/200.

## 한계

- 실제 차량·CAN 트랜시버·ECU·AUTOSAR CanNm 스택(ISO 11898-1 · ISO 17356-5 · AUTOSAR
  CanNm) 검증이 아닌 표준 라이브러리 합성 시뮬레이션이다. NM 타이머(500·600·1,500·
  500 ms)와 오류 구속·복구 규칙(버스트 4건 · 스텝당 16개 · 128개 · 느린 복구 지연
  400 ms · bus-off 시 타이머 동결)은 학습용으로 단순화한 합성 값이고, 실제 규격의
  기본값·비트 시퀀스 타이밍과 다르다.
- NM PDU 페이로드 비트 배치·다중 노드 경합·부분 네트워킹(PNC)·NM PDU 인증(SecOC)
  ·버스 오프 중 다른 노드 상태·수신 오류(REC) 증가 시나리오는 넣지 않았다. 오류
  구속은 송신 오류 버스트(TEC +8 × 4)만 썼다.
- 한계 1종처럼 관측 밖 상태(중재 패배 표본)는 이 감독관으로 잡히지 않는다.
