# 다중 노드 CAN NM 경합·NM PDU 페이로드 비트 검증 결함 주입 (차량 SW QA #30)

차량 SW QA 시리즈의 서른 번째 편. 실제 차량·ECU·CAN 트랜시버·CANoe·AUTOSAR CanNm
스택·ISO 11898-1 하드웨어 없이 **표준 라이브러리만으로** 가상 CAN NM 버스 두 벌(기준·
결함)을 만들었다. 노드 4개(감독 슬롯 0 = 노드 A, 피어 슬롯 1~3)가 한 버스에서
중재로 NM PDU 를 주고받고, NM PDU 8바이트(바이트 0 소스 ID · 바이트 1 제어 비트 벡터
RMR/AWB/PNI/예약 bit3~7 · 길이 8)의 비트를 검증한다. 수신 오류 버스트로 REC 를 올려
ERROR_PASSIVE 진입과 성공 수신에 의한 REC 감소도 다룬다. 결함 16종과 의도된 한계
1종을 주입했다.

개인 학습·합성 가상 시뮬레이션이며 실제 차량 버스·ECU·NM 스택 검증이 아니다.
상태 이름·타이머·PDU 배치·오류 카운터 규칙은 학습용으로 단순화한 합성 규칙이고,
노드 주소·VIN 꼬리는 시드가 고르는 합성 값이다.

## 구성

| 경로 | 역할 |
|---|---|
| `nm_contention_model.py` | 합성 상수 · `BusIdentity` · `pick_identity` · `Node` · `Bus`(노드 4개 · 중재 · 페이로드 비트 · 오류 카운터 · 합성 결함 17종) · `NmMonitor`(epoch 분류) · `classify_epoch` · SplitMix64 · `seed_for` · Wilson 구간 |
| `nm_contention_sim.py` | 17구간 612스텝(100 ms 격자 · 61,200 ms) 타임라인 · 시나리오 16종 + 한계 1종 스펙 · `_run_timeline` · 정상 3갈래 · 같은 시드 대조 · 고정 프로브 25행 · 대표 추적 · `run_experiment()` |
| `gate_nm30.py` | 골든 계약 2,333개 검사 게이트 — `reports/vehicle-sw-nm30/run.json` · `gate.json` · `gate-run.txt` |

## 합성 CAN NM 버스 규칙

- **노드 4개**: 감독 슬롯 0(노드 A, 합성 주소 풀 0x21·0x24·0x2A·0x31)과 피어 슬롯
  1~3(0x22·0x23·0x25·0x26 중 시드가 3개). NM CAN ID = `0x400 + 슬롯 × 0x10 +
  (주소 & 0x0F)` 라 슬롯 0 이 항상 가장 낮다.
- **NM PDU(8바이트, 합성)**: 바이트 0 소스 ID, 바이트 1 제어 비트 벡터(bit0 RMR ·
  bit1 AWB · bit2 PNI · bit3~7 예약=0), 바이트 2~7 합성 VIN 꼬리. PNI 는 켜지 않는다.
  RM 에서 RMR=1, NO·RS 에서 RMR=0. 로컬 기동(능동) 뒤 첫 NM PDU 에만 AWB=1, 수동
  기동(피어 NM PDU 수신)에는 AWB=0.
- **NM 상태 5종**: BS · PBS · RM · NO · RS. 타이머는 메시지 주기 500 ms · 반복 메시지
  600 ms · NM 타임아웃 1,500 ms · 대기 슬립 500 ms.
  - 로컬 요청(NET_REQ_ON): BS/PBS→RM(능동 기동), RS→NO.
  - 요청 해제(NET_REQ_OFF): NO→RS.
  - NM PDU 수신: BS/PBS→RM(수동 기동), NO/RS 에서 RMR=1→RM 재진입, 깨어 있으면
    타임아웃 1,500 ms 갱신.
  - RM 은 600 ms 뒤 요청이 있으면 NO, 없으면 RS. 타임아웃이 지나면 PBS(대기 슬립
    500 ms 뒤 BS). 다만 awake 노드가 500 ms 주기로 서로 프레임을 보내는 이 스크립트에서는
    타임아웃이 갱신되어 PBS·BS 로 내려가지 않는다.
- **중재·송신**: 같은 스텝에 송신을 요청한 노드가 여럿이면 슬롯이 가장 낮은 노드가
  이기고(합성), 진 노드는 `ARB_LOST` 를 남기고 다음 스텝에 다시 시도한다(성공할 때까지
  주기 마감을 미루지 않는다). 이긴 노드의 프레임을 나머지 노드가 같은 스텝에 수신하고,
  이긴 노드는 주기 마감을 500 ms 뒤로 민다.
- **오류 카운터(합성)**: RX_ERR 버스트 1회 = 4건 × REC +8 = +32. TEC > 127 또는
  REC > 127 이면 ERROR_PASSIVE, 아니면 ERROR_ACTIVE. 성공 송신은 TEC 를 1, 성공 수신은
  REC 를 1 깎는다(0 아래로는 안 내려간다). 이 모델에는 BUS_OFF 가 없다.
- **감독관**: 기준·결함 버스의 관측 `(노드별 (NM 상태, 오류 상태, TEC, REC, 요청), 이번
  스텝 출력 줄)`을 락스텝 대조하고, 어긋남 구간(epoch)이 닫히면 관측 전체로 사유를 하나
  정한다. 300 ms 래치 뒤 복구로 센다.

## 타임라인 61,200 ms · 17구간 · 612스텝

- 구간 = 시나리오 1종, 36스텝(3,600 ms) · 스텝 100 ms 격자.
- 스텝 0 = `RESET`, 스텝 1~6 = 준비, 스텝 7~28 = 결함 창, 스텝 29 = `RESET`(수렴),
  스텝 30~35 = `IDLE`. 결함 창은 `[7, 29)` 스텝(fault_start_ms = 구간 시작 + 700,
  fault_end_ms = 구간 시작 + 2,900).
- 조작 종류: `NET_REQ_ON` · `NET_REQ_OFF` · `RX_ERR`(노드 마스크) · `RESET` · `IDLE`.
  한 타임라인에 조작 72개 · `IDLE` 540개.
- 조작 스크립트 4종: 전 노드 동시 기동(스텝 7 `NET_REQ_ON mask=0F` → 4-way 경합) ·
  A 만 기동(스텝 7 `mask=01` → 피어 3개 수동 기동 후 3-way 경합) · 기동 뒤 요청 해제
  (스텝 7 `mask=01`, 8 `NET_REQ_OFF mask=01` → RS 프레임) · RX_ERR 5버스트 뒤 기동
  (스텝 7~11 `mask=01`, 12 `mask=01`).
- 정상 갈래 3개: 전체 흐름(17구간 · 612스텝) · 경합·기동(구간 0~6 · 252스텝) ·
  페이로드·수신 오류(구간 7~16 · 360스텝).

## 시나리오 17종 (16 탐지 대상 + 1 의도된 한계)

| 시나리오 | 도메인 | 결함 주입 | 스크립트 |
|---|---|---|---|
| `arb_lost_not_retried` | CONTEND | 중재 패배 노드가 재시도 없이 주기를 넘김 | 전 노드 기동 |
| `arb_winner_highest_id` | CONTEND | 중재가 가장 높은 슬롯을 승자로 고름 | 전 노드 기동 |
| `arb_lost_counts_tec` | CONTEND | 중재 패배마다 TEC +8 | 전 노드 기동 |
| `arb_collision_allowed` | CONTEND | 패배 노드도 같은 스텝에 송신(COLLISION) | 전 노드 기동 |
| `awb_missing` | WAKE | 로컬 기동 첫 PDU 의 AWB=0 | A 만 기동 |
| `awb_sticky` | WAKE | AWB 를 첫 PDU 뒤에도 지우지 않음 | A 만 기동 |
| `passive_wake_sets_awb` | WAKE | 수동 기동 노드가 AWB=1 | A 만 기동 |
| `rmr_bit_missing` | PAYLOAD | RM 에서 RMR=0 | A 만 기동 |
| `rmr_bit_stuck_rs` | PAYLOAD | RS 에서 RMR=1 | 기동 뒤 해제 |
| `src_id_wrong` | PAYLOAD | 소스 ID = 주소 + 0x40 | A 만 기동 |
| `reserved_bits_nonzero` | PAYLOAD | 예약 비트 bit3 = 1 | A 만 기동 |
| `payload_len_short` | PAYLOAD | 길이 8 → 6 | A 만 기동 |
| `rx_error_not_counted` | RXERR | RX_ERR 가 REC 를 안 올림 | RX_ERR 5 + 기동 |
| `rx_error_counts_tec` | RXERR | RX_ERR 가 TEC 를 올림 | RX_ERR 5 + 기동 |
| `rec_passive_not_entered` | RXERR | REC > 127 인데 PASSIVE 미진입 | RX_ERR 5 + 기동 |
| `rec_not_decrementing` | RXERR | 성공 수신이 REC 를 안 깎음 | RX_ERR 5 + 기동 |
| `bus_load_sample_unobservable` (한계) | — | TX 스텝마다 1+패배 수를 부하 표본으로 쌓음(관측 밖) | 전 노드 기동 |

## 실측 요약 (2026-12-30 · Linux x86_64 · 4 vCPU · CPython 3.12.16 · 표준 라이브러리만)

- 고정 시드 **20261253** · seed_for 0 `A44884835889FA95` · 1 `BF895707D089E4C1`.
- 기준 시드 합성 식별자: 노드 `2A` · 피어 `22,25,23` · VIN 꼬리 `B391`.
- 대표 추적 `rmr_bit_stuck_rs` 시드 `4132809988524511788` (노드 `24` · 피어 `25,26,22` ·
  VIN 꼬리 `C85E`) · 첫 어긋남 30,100 ms · 마지막 31,600 ms · 복구 31,900 ms ·
  16행 · 종료 다이제스트 `350a0bb7940c409e`.
- 정상 3갈래 × 200회 = 600회 **오탐 0/600** (0.0 %, Wilson 95 % 상한 **0.6362 %**).
- 탐지 대상 16종 × 200회 = **3,200/3,200** (100.0 %, Wilson 95 % 하한 **99.8801 %**)
  탐지·격리·복구. 같은 시드 정상 대조 **0/3,400** (상한 0.1129 %), 의도된 한계 1종
  **0/200** (상한 1.8845 %, 부하 표본 4,800).
- 탐지 지연: 0 ms 10종 · 100 ms 2종(`arb_lost_not_retried` · `passive_wake_sets_awb`) ·
  300 ms 1종(`rec_passive_not_entered`) · 500 ms 1종(`awb_sticky`) · 600 ms 2종
  (`rmr_bit_stuck_rs` · `rec_not_decrementing`).
- 게이트 `gate_nm30.py` **2,333/2,333 PASS** (model 193 · normal 158 · scenario 1,856 ·
  contract 100 · replay 26) · 단위 테스트 **121개** · 실행 약 28초.

## 재현

```bash
python3 experiments/vehicle_sw/nm_contention/nm_contention_sim.py \
    --json reports/vehicle-sw-nm30/run.json
python3 experiments/vehicle_sw/nm_contention/gate_nm30.py \
    --from-json reports/vehicle-sw-nm30/run.json \
    --gate-json reports/vehicle-sw-nm30/gate.json \
    --txt reports/vehicle-sw-nm30/gate-run.txt
python3 -m pytest tests/unit/test_nm_contention.py -q
```
