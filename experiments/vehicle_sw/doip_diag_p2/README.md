# DoIP 진단 라우팅·UDS P2/P2* 응답 타임아웃 감독 결함 주입 (차량 SW QA #28)

차량 SW QA 시리즈의 스물여덟 번째 편. 실제 차량·게이트웨이·ECU·DoIP/UDS 스택·
이더넷 장비 없이 **표준 라이브러리만으로** 가상 DoIP 진단 세그먼트 두 벌(기준·
결함)을 만들었다. 세그먼트마다 진단기 T · 게이트웨이 G · 대상 ECU 3대(ECM ·
TCU · BCM)가 있고, 라우팅 활성화(0x0005/0x0006 · 0x11 2단계 활성화) ·
진단 메시지(0x8001 · 0x8002 ACK · 0x8003 NACK) · UDS 응답 타이머(P2 200 ms ·
P2* 1,500 ms · NRC 0x78 상한 5회) 감독의 결함 16종과 의도된 한계 1종을 주입했다.

개인 학습·합성 가상 시뮬레이션이며 실제 차량 진단 통신·실제 ECU·상용 DoIP/UDS
스택 검증이 아니다. 논리 주소·타이머·응답 규칙은 학습용으로 단순화한 합성
규칙이고, DID·루틴 ID·값은 시드가 고르는 합성 값이다.

## 구성

| 경로 | 역할 |
|---|---|
| `doip_p2_model.py` | 합성 DoIP/UDS 상수 · `DiagIdentity` · `pick_identity` · `PendingTxn` · `Frame` · `Segment`(진단기 감독 상태 · 게이트웨이 라우트 · ECU 응답 · 합성 결함 17종) · `DiagMonitor`(epoch 분류) · `classify_epoch` · SplitMix64 · 시드 파생(`seed_for`) · Wilson 구간 |
| `doip_p2_sim.py` | 17구간 612스텝(100 ms 격자 · 61,200 ms) 타임라인 · 시나리오 16종 + 한계 1종 스펙 · `_run_timeline` · 정상 3갈래 · 같은 시드 대조 · 고정 프로브 25행 · 대표 추적 · `run_experiment()` |
| `gate_doip28.py` | 골든 계약 4,246개 검사 게이트 — `reports/vehicle-sw-doip28/run.json` · `gate.json` · `gate-run.txt` |

## 합성 DoIP 진단 규칙

- **노드**: 진단기 T(0x0E80) · 게이트웨이 G(0xE000) · 대상 ECU 3대 ECM(0x0100) ·
  TCU(0x0200) · BCM(0x0300).
- **라우팅 활성화(0x0005/0x0006)**: T 가 G 에 0x0005 를 보내면 G 가 100 ms 뒤
  0x0006 을 돌려준다. 활성화 타입 0x00 은 응답 코드 0x10(성공)으로 바로 활성,
  타입 0xE0 은 1단계에서 0x11(확인 필요)을 돌려주고 T 의 확인 0x0005
  (T_CONFIRM 500 ms 안)에 0x10 으로 답하는 2단계 활성화다. T 는 T_RA 300 ms
  안에 0x0006 을 받지 못하거나 Tester LA · 엔티티 LA · 응답 코드가 어긋나면
  활성화 실패로 본다. 응답의 확인 반복(0x11 두 번)은 `RA_ABORT` 다.
- **진단 메시지(0x8001)**: 활성 라우트가 있을 때만 G 가 요청을 받아 100 ms 안에
  ACK(0x8002 · 코드 0x00)를 보내고 대상 ECU 로 0x8001 을 전달한다(T_ACK 100 ms).
  라우트가 없으면 NACK(0x8003 · 코드 0x02), 모르는 대상이면 NACK 코드 0x03.
- **UDS 응답 타이머(합성)**: 요청 뒤 P2 200 ms 안에 첫 응답(긍정 · 부정 또는
  NRC 0x78)이 와야 한다. NRC 0x78(ResponsePending)을 받으면 P2* 1,500 ms 로
  늘고, 0x78 이 다시 오면 그 시점부터 P2* 를 다시 잰다. 0x78 은 요청당 5회까지
  (합성 상한) 허용하고 6회째에 `V PEND_OVER` 로 중단한다. 타임아웃 뒤 도착한
  응답은 `ORPHAN RX` 로 센다.
- **감독관**: 기준·결함 세그먼트의 관측 `(진단기 상태, 이번 스텝 출력)`을 락스텝
  대조하고, 어긋남 구간(epoch)이 닫힐 때 구간 전체 관측으로 사유를 분류한다.
  어긋남은 300 ms 래치 뒤 복구로 센다.

## 타임라인 61,200 ms · 17구간 · 612스텝

- 구간 = 시나리오 1종, 36스텝(3,600 ms) · 스텝 100 ms 격자.
- 스텝 0 = `RESET`, 스텝 1~6 = 준비(라우팅 활성화), 스텝 7~28 = 결함 창,
  스텝 29 = `RESET`(수렴), 스텝 30~35 = `IDLE`.
- 결함 창은 `[7, 29)` 스텝(fault_start_ms = 구간 시작 + 700,
  fault_end_ms = 구간 시작 + 2,900). 라우팅 활성화 결함은 스텝 7 의 0x0005,
  진단 결함은 스텝 7 의 0x8001 에서 갈린다.
- 조작 종류: `RA_REQ` · `RA_REQ_CONFIRM` · `RA_CONFIRM` · `DIAG_RDBI`(0x22) ·
  `DIAG_ROUTINE`(0x31 01) · `RESET` · `IDLE`. 한 타임라인에 조작 65개 ·
  `IDLE` 547개.
- 정상 갈래 3개: 전체 흐름(17구간 · 612스텝) · 라우팅 활성화(구간 0~3 · 144스텝) ·
  진단·응답 타이머(구간 4~16 · 468스텝).

## 시나리오 17종 (16 탐지 대상 + 1 의도된 한계)

| 시나리오 | 도메인 | 결함 주입 (창 ms) | 첫 탐지 ms | 복구 시각 ms | 탐지 |
|---|---|---|---:|---:|---|
| `ra_gateway_silent` | RA | 700~2900 0x0005 에 0x0006 무응답 → T_RA 300 ms 타임아웃 | 800 | 3100 | 200/200 |
| `ra_wrong_response_code` | RA | 0x0006 코드를 0x10 대신 0x06(지원하지 않는 활성화 타입) | 4400 | 6700 | 200/200 |
| `ra_wrong_tester_la` | RA | 0x0006 Tester LA 를 0x0E80 대신 0x0E81 로 | 8000 | 10300 | 200/200 |
| `ra_confirmation_loop` | RA | 타입 0xE0 확인 0x0005 뒤에도 0x11 반복 → RA_ABORT | 11800 | 13900 | 200/200 |
| `ack_missing` | ACK | 0x8001 뒤 0x8002 ACK 누락 → T_ACK 100 ms 타임아웃 | 15200 | 15500 | 200/200 |
| `ack_wrong_code` | ACK | 0x8002 ACK 코드를 0x00 대신 0x10 | 18800 | 19100 | 200/200 |
| `nack_for_valid_target` | ACK | 유효 대상 ECM 요청에 0x8003 NACK 코드 0x03 | 22400 | 24700 | 200/200 |
| `forward_wrong_target` | ROUTE | ECM 대상 요청을 TCU 로 전달 → TCU 가 응답 | 26000 | 28300 | 200/200 |
| `response_wrong_source` | ROUTE | ECM 요청에 BCM 주소로 응답 | 29700 | 31900 | 200/200 |
| `response_misrouted_tester` | ROUTE | ECU 응답을 Tester 0x0E80 대신 0x0E81 로 라우팅 | 33300 | 35500 | 200/200 |
| `response_missing` | P2 | ECM 긍정 응답 없음 → P2 200 ms 타임아웃 | 36900 | 39100 | 200/200 |
| `response_after_p2` | P2 | 요청 +300 ms 긍정 응답 → P2 타임아웃 뒤 도착 | 40500 | 42700 | 200/200 |
| `response_wrong_sid` | P2 | 0x22 요청에 SID 0x63(0x62 대신)으로 응답 | 44100 | 46300 | 200/200 |
| `pending_no_final` | P2STAR | 0x31 에 0x78 만 보내고 최종 응답 없음 → P2* 1,500 ms 타임아웃 | 48000 | 49900 | 200/200 |
| `pending_final_after_p2star` | P2STAR | 0x78 뒤 최종 응답을 P2* +100 ms 에 전송 | 51600 | 53500 | 200/200 |
| `pending_exceeds_max` | P2STAR | 0x31 에 NRC 0x78 을 6회(합성 상한 5회) → V PEND_OVER | 55000 | 57100 | 200/200 |
| `ecu_queue_depth_unobservable` (한계) | — | 전달마다 내부 진단 큐 깊이 표본 4개(시행당 4 · 전체 800) | — | — | **0/200** |

- 첫 탐지 ms 는 타임라인 전체 기준(구간 k = k×3,600 ms + 결함 창 시작 700 ms).
  탐지 지연 = 첫 탐지 − 결함 창 시작: 라우팅 무응답·코드·LA 결함 · ACK 결함 ·
  NACK · 전달 대상은 100 ms, 응답 출처·라우팅·P2 계열은 200 ms,
  `ra_confirmation_loop` 과 `pending_exceeds_max` 는 300 ms,
  0x78 뒤 최종 응답 누락 2종은 500 ms(기준 편이 최종 응답을 내는 1,200 ms 시점에
  갈리고, 진단기 P2* 타임아웃 사건은 2,400 ms 에 난다).
- 복구 시각 = 마지막 어긋남 스텝 + 300 ms 래치(수렴 리셋이 더 늦으면 그 시점).
- `ack_missing`·`ack_wrong_code` 는 어긋남이 ACK 스텝 1스텝뿐이라 결함 이벤트가
  시행당 1건이고, 나머지 14종은 17~21건(어긋남이 리셋까지 이어지는 스텝 수)이다.
- 한계 `ecu_queue_depth_unobservable` 은 전달마다 내부 큐 깊이 표본 4개를 쌓아
  시행당 4개 · 전체 800개를 남기지만 관측이 기준과 같아 사유 0건이다.

## 고정 벡터

- 시드 20261251: `seed_for 0 CC1E0593558B5EDB` · `1 A3775B91AC1FB1C4`.
- 기준 시드 합성 식별자: DID `F189` · 값 `5307` · 루틴 ID `FF00` · 결과 `01C2`.
- 대표 추적(`pending_final_after_p2star`) 시드 `10286304461006761716` · DID
  `F190` · 값 `35B5` · 루틴 `0202` · 결과 `0F44`.
- 대표 추적: 612스텝 · 어긋남 17스텝(51,600~53,200 ms) · 첫 탐지 51,600 ms ·
  복구 53,500 ms(래치 300 ms) · 종료 다이제스트 `28f516324f19533e`
  (같은 시드 두 번 일치).
- Wilson 95 % 구간: 0/600 [0.0, 0.6362] · 0/200 [0.0, 1.8845] · 200/200
  [98.1155, 100.0] · 0/3200 [0.0, 0.1199] · 3200/3200 [99.8801, 100.0] ·
  0/3400 [0.0, 0.1129] · 0/4200 [0.0, 0.0914].
- 프로브 25행(스텝별 출력 · 마지막 진단기 상태): `empty_view` = `- || ra=IDLE
  route=0 res=none pend=-` · `rdbi_ok` = `@1 RA_REQ T>G type=00 ; @2 RA_RSP
  G>T code=10 tla=0E80 ela=E000 ; @4 DIAG T>ECM data=22F189 ; @5 ACK G>T
  code=00 tgt=ECM ; @5 FWD G>ECM data=22F189 ; @6 DIAG ECM>T data=62F1895307 ;
  @6 DONE OK tgt=ECM sid=62 || ra=ACTIVE route=1 res=ok pend=-` ·
  `routine_ok`(`@6 7F3178 + PEND cnt=1` → `@9 DIAG ECM>T data=7101FF0001C2 +
  DONE OK sid=71`) · `fault_response_after_p2`(`@6 TMO P2 tgt=ECM` → `@7 DIAG
  ECM>T data=62F1895307 + ORPHAN RX`) · `fault_pending_final_after_p2star`
  (`@21 TMO P2STAR tgt=ECM` → `@22 DIAG ECM>T data=7101FF0001C2 + ORPHAN RX`) ·
  `fault_limit_queue_depth` == `rdbi_ok`.

## 실행

```bash
python3 experiments/vehicle_sw/doip_diag_p2/doip_p2_sim.py \
    --json reports/vehicle-sw-doip28/run.json
python3 experiments/vehicle_sw/doip_diag_p2/gate_doip28.py \
    --from-json reports/vehicle-sw-doip28/run.json \
    --gate-json reports/vehicle-sw-doip28/gate.json \
    --txt reports/vehicle-sw-doip28/gate-run.txt      # 4,246/4,246 PASS
python3 -m pytest tests/unit/test_doip_diag_p2.py -q   # 138 passed
```

- Linux x86_64 · 4 vCPU · CPython 3.12.16 · 표준 라이브러리만 · 실행 약 7.3초.
- 게이트 그룹: model 205 · normal 195 · scenario 1,904 · contract 1,923 · replay 19.

## 한계

- 실제 차량·게이트웨이·ECU·DoIP/UDS 스택(ISO 13400-2 · ISO 14229-1/2) 검증이
  아닌 표준 라이브러리 합성 시뮬레이션이다. 논리 주소·타이머(P2 200 ms ·
  P2* 1,500 ms · T_RA 300 ms · T_ACK 100 ms · T_CONFIRM 500 ms)와 응답 규칙은
  학습용으로 단순화한 합성 값이다(실제 P2/P2* 기본값은 50 ms/5,000 ms 등).
- TCP 연결·TLS·동적 소켓·Alive Check(0x0007/0x0008)·동시 요청·세션 유지(S3)·
  보안 접근(0x27)·Segmentation(ISO-TP/DoIP 페이로드 분할)은 넣지 않았다.
  요청 한 건이 끝나야 다음 요청을 보내는 순차 시나리오이고, 라우팅 활성화의
  인증·확인 콜백(OEM 데이터)도 응답 코드 0x10/0x11 만 다룬다.
- 0x78 횟수 상한 5회는 표준 공통값이 아닌 진단기 정책(합성)이다. 한계 1종처럼
  내부 큐 깊이 표본처럼 관측 밖 상태는 이 감독관으로 잡히지 않는다.
