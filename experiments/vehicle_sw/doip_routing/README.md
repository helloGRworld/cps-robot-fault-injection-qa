# DoIP 라우팅 활성화·논리 주소·KeepAlive(Alive Check) 결함 주입 (차량 SW QA #26)

차량 SW QA 시리즈의 스물여섯 번째 편. 실제 차량·게이트웨이·DoIP 스택·이더넷
장비 없이 **표준 라이브러리만으로** 가상 DoIP(ISO 13400-2) 게이트웨이 2대
(기준·결함)를 만들고, 라우팅 활성화(0x0005/0x0006) · 논리 주소 범위 ·
진단 메시지(0x8001) 라우팅과 팬아웃 · 긍정/부정 응답(0x8002/0x8003) ·
Alive Check(0x0007/0x0008) KeepAlive 타이머의 결함 14종과 의도된 한계 1종을
주입했다.

개인 학습·합성 가상 시뮬레이션이며 실제 차량 진단 통신·실제 ECU·상용 DoIP
스택 검증이 아니다. 주소 범위·타이머·응답 코드·규칙은 학습용으로 단순화한
합성 규칙이고, 진단 메시지 ID(0x01~0x20)는 시드가 고르는 합성 값이다.

## 구성

| 경로 | 역할 |
|---|---|
| `doip_model.py` | 합성 DoIP 상수 · `SocketEntry` · `Gateway`(소켓 5칸 · 등록 정원 4칸 · 라우팅 활성화 · 진단 라우팅 · Alive Check 타이머 · 합성 결함 15종) · `RoutingMonitor` · `classify_mismatch` · SplitMix64 · 시드 파생(`seed_for` · `pick_message_id`) · Wilson 구간 |
| `doip_sim.py` | 15구간 300스텝(100 ms 격자 · 30,000 ms) 타임라인 · 시나리오 14종 + 한계 1종 스펙 · `_run_timeline` · 정상 3갈래 · 같은 시드 대조 · 고정 프로브 40행 · 대표 추적 · `run_experiment()` |
| `gate_doip26.py` | 골든 계약 2,231개 검사 게이트 — `reports/vehicle-sw-doip26/run.json` · `gate.json` · `gate-run.txt` |

## 합성 DoIP 규칙

- **소켓 5칸 · 라우팅 활성화 등록 정원 4칸**(합성 단순화): TCP 연결 소켓은
  1~5 번, 그중 라우팅 활성화로 등록되는 수는 4칸까지다. 5번째 활성화 요청은
  0x07(등록 정원 초과)로 거절한다.
- **논리 주소(합성 범위)**: 외부 테스터 0x0E00~0x0EFF · 게이트웨이 0xE000 ·
  ECU 대상 0x0001(CHASSIS) · 0x0002(BODY) · 0x0003(POWERTRAIN) · 방송
  0xE400 · 모르는 대상 0x0042 · 범위 밖 출처 주소 0x0F00.
- **활성화 타입**: 0x00(기본) · 0xE0(중앙 보안) 허용, 0x55 는 미지원(0x0C).
- **라우팅 활성화 요청(0x0005) 판정 순서(합성)**: ① 이미 활성화된 소켓 →
  같은 출처 주소면 0x10(멱등 재활성화), 다르면 0x08 → ② 출처 주소가
  테스터 범위 밖이면 0x06 → ③ 미지원 활성화 타입이면 0x0C → ④ 다른 소켓에
  이미 활성화된 출처 주소면 0x09 → ⑤ 등록 정원 4칸이 찬 상태의 새 주소면
  0x07 → ⑥ 모두 통과하면 0x10 성공 + 등록 표 `출처 주소 → 소켓`.
- **진단 메시지(0x8001)**: 소켓이 활성화돼 있고 출처 주소가 그 소켓의 등록
  주소와 같아야 한다. 아니면 부정 응답 0x8003(0x02). 대상이 ECU 3개 중
  하나면 긍정 응답 0x8002(0x00) 뒤 해당 ECU 로 1건 전달, 방송 0xE400 이면
  ECU 3개로 팬아웃(ACK 1 + FWD 3). 모르는 대상은 부정 응답 0x8003(0x03).
  전달 프레임에는 시드가 고른 합성 진단 메시지 ID(`FWD 0001:1A`)가 붙는다.
- **KeepAlive(Alive Check)**: 활성화 소켓에 900 ms 동안 테스터 프레임이 없으면
  게이트웨이가 `ALIVE_REQ`(0x0007)를 보내고, 300 ms 안에 등록된 출처 주소가
  담긴 Alive Check 응답(0x0008)이 없거나 주소가 다르면 소켓을 닫고 등록을
  해제한다(`CLOSE`). 연결만 된 소켓은 1,500 ms 무활동이면 닫는다.
- **감독관 도메인 6**: `ACTIVATE` · `ADDRESS` · `CAP` · `ROUTING` · `ACK` ·
  `KEEPALIVE`. 기준·결함 게이트웨이의 관측 `(등록 표, 소켓 5칸 상태, 이번 스텝
  출력)`을 락스텝으로 대조하고, 결함 창이 닫힌 뒤 `RESET` 에서 상태가 수렴하면
  300 ms 래치 뒤 복구로 센다. 사유는 어긋남이 시작된 스텝에서 한 번 분류한다.

## 타임라인 30,000 ms · 15구간 · 300스텝

- 구간 = 시나리오 1종, 구간 길이 20스텝(2,000 ms) · 스텝 100 ms 격자.
- 스텝 0 = `RESET`(소켓·등록 표 초기화), 스텝 1~7 = 준비(정상), 스텝 8~14 =
  결함 창(`fault_start_ms = 구간 시작 + 800`, `fault_end_ms = 구간 시작 +
  1,500`), 스텝 15 = `RESET`(수렴), 스텝 16~19 = `IDLE`.
- 조작 종류: `CONNECT` · `ACT` · `DIAG` · `ALIVE` · `CLOSE` · `RESET` ·
  `IDLE`. 한 타임라인에 조작 82개 · `IDLE` 218개.
- 정상 갈래 3개: 전체 흐름(15구간 · 300스텝) · 활성화·주소·정원(구간 0~4 ·
  100스텝) · 라우팅·응답·KeepAlive(구간 5~14 · 200스텝).

## 시나리오 15종 (14 탐지 대상 + 1 의도된 한계)

| 시나리오 | 도메인 | 결함 주입 (창 ms) | 첫 탐지 ms | 복구 시각 ms | 탐지 |
|---|---|---|---:|---:|---|
| `unknown_sa_activation_accepted` | ACTIVATE | 800~1500 0x0F00 활성화를 0x10 으로 수용 | 800 | 1700 | 200/200 |
| `unsupported_activator_type_accepted` | ACTIVATE | 2800~3500 활성화 타입 0x55 를 0x10 으로 수용 | 2800 | 3700 | 200/200 |
| `sa_change_on_active_socket_accepted` | ADDRESS | 4800~5500 활성 소켓 1 의 출처 주소를 0x0E01 로 덮어씀 | 4800 | 5700 | 200/200 |
| `duplicate_sa_other_socket_accepted` | ADDRESS | 6800~7500 소켓 2 에서 같은 0x0E00 을 0x10 으로 수용 | 6800 | 7700 | 200/200 |
| `fifth_registration_accepted` | CAP | 8800~9500 등록 정원 4칸 뒤 5번째 0x0E04 를 수용 | 9000 | 9700 | 200/200 |
| `unactivated_socket_diag_forwarded` | ROUTING | 10800~11500 비활성 소켓 진단 메시지를 전달 | 10800 | 11100 | 200/200 |
| `source_sa_mismatch_forwarded` | ADDRESS | 12800~13500 출처 주소 0x0E01 메시지를 전달 | 12800 | 13100 | 200/200 |
| `unknown_target_forwarded` | ROUTING | 14800~15500 모르는 대상 0x0042 를 0x0001 로 전달 | 14800 | 15100 | 200/200 |
| `broadcast_not_fanned_out` | ROUTING | 16800~17500 방송 0xE400 을 0x0003 하나로만 전달 | 16800 | 17100 | 200/200 |
| `positive_ack_missing` | ACK | 18800~19500 긍정 응답 0x8002(0x00) 누락 | 18800 | 19100 | 200/200 |
| `alive_check_not_sent` | KEEPALIVE | 20800~21500 무활동 900 ms 에 Alive Check 미송신 | 21100 | 21700 | 200/200 |
| `alive_check_timeout_ignored` | KEEPALIVE | 22800~23500 Alive Check 무응답 300 ms 를 무시 | 23400 | 23700 | 200/200 |
| `alive_check_wrong_sa_accepted` | KEEPALIVE | 24800~25500 잘못된 출처 주소 응답을 수용 | 25200 | 25700 | 200/200 |
| `closed_socket_registration_leaked` | CAP | 26800~27500 닫은 소켓의 출처 주소 등록을 표에 남김 | 26800 | 27700 | 200/200 |
| `tcp_retransmit_timer_unobservable` (한계) | — | 28800~29500 전달 프레임마다 재전송 표본 4개 적재 | — | — | **0/200** |

- 복구 시각 = 마지막 결함 이벤트 + 300 ms 래치 창과 수렴 관측 중 늦은 쪽.
- 출력만 어긋나고 상태가 같은 5종(비활성 소켓·출처 불일치·모르는 대상·방송
  팬아웃·긍정 응답 누락)은 결함 이벤트 1건 뒤 다음 스텝에서 수렴해 복구가
  300 ms 다. 상태가 어긋나는 시나리오는 `RESET`(스텝 15 = 창 끝)까지 이벤트가
  이어진다.
- 탐지 지연은 대부분 0 ms 이고, `fifth_registration_accepted` 200 ms(5번째
  활성화 스텝이 창 시작 200 ms 뒤) · `alive_check_not_sent` 300 ms ·
  `alive_check_wrong_sa_accepted` 400 ms · `alive_check_timeout_ignored`
  600 ms 는 타이머가 만료되는 스텝에서 갈린다.
- 시행당 결함 이벤트: 상태형 4종 7건 · `fifth_registration_accepted` 5건 ·
  `alive_check_not_sent` 4건 · `alive_check_wrong_sa_accepted` 3건 ·
  출력형 5종과 `alive_check_timeout_ignored` 각 1건.
- 한계 `tcp_retransmit_timer_unobservable` 은 전달 프레임마다 재전송 표본
  4개를 쌓아 시행당 8개 · 전체 1,600개를 남기지만 관측이 같아 사유 0건이다.

## 고정 벡터

- 시드 20261249: `seed_for 0 EDAB50F45277347B` · `1 36EE35FA1DF8F7E5`.
- 대표 추적(`sa_change_on_active_socket_accepted`) 시드 `14536280425132876083`.
- 진단 메시지 ID: 추적 시드 슬롯 0/8/68 → 27 · 22 · 6, 기준 시드 슬롯 0/1/2 →
  28 · 6 · 5 (0x01~0x20).
- 프로브 40행(`이름 = 출력 | 등록 표`): `act_success = ACT_RSP s1 rc=10 | reg
  0E00>1` · `sa_change_denied = ACT_RSP s1 rc=08 | reg 0E00>1` ·
  `duplicate_sa_denied = ACT_RSP s2 rc=09 | reg 0E00>1` · `diag_broadcast =
  ACK 00+FWD 0001:1A+FWD 0002:1A+FWD 0003:1A | reg 0E00>1` ·
  `alive_check_sent = ALIVE_REQ s1 | reg 0E00>1` ·
  `alive_check_timeout_closes = CLOSE s1 | reg -` ·
  `fault_close_leaks_registration = - | reg 0E00>1` ·
  `connected_idle_closes = CLOSE s1 | reg -`.
- 대표 추적: 300스텝 · 결함 이벤트 7 · 첫 탐지 4,800 ms · 마지막 이벤트
  5,400 ms · 복구 5,700 ms · 종료 다이제스트 `aa933a99b0acd640`(같은 시드 두 번
  일치).
- Wilson 95 % 구간: 0/600 [0.0, 0.6362] · 0/200 [0.0, 1.8845] · 200/200
  [98.1155, 100.0] · 180/200 [85.0594, 93.433] · 0/3000 [0.0, 0.1279] ·
  0/2800 [0.0, 0.137] · 2800/2800 [99.863, 100.0] · 0/3800 [0.0, 0.101].

## 실행

```bash
python3 experiments/vehicle_sw/doip_routing/doip_sim.py \
    --json reports/vehicle-sw-doip26/run.json
python3 experiments/vehicle_sw/doip_routing/gate_doip26.py \
    --from-json reports/vehicle-sw-doip26/run.json \
    --gate-json reports/vehicle-sw-doip26/gate.json \
    --txt reports/vehicle-sw-doip26/gate-run.txt      # 2,231/2,231 PASS
python3 -m pytest tests/unit/test_doip_routing.py -q  # 124 passed
```

- Linux x86_64 · 4 vCPU · CPython 3.12.16 · 표준 라이브러리만 · 실행 약 6.8초.
- 게이트 그룹: model 158 · normal 37 · scenario 277 · contract 1,742 · replay 17.

## 한계

- 실제 차량·게이트웨이·DoIP 스택(ISO 13400-2) 검증이 아닌 표준 라이브러리 합성
  시뮬레이션이다. 주소 범위·타이머(900/300/1,500 ms)·응답 코드·판정 순서는
  학습용으로 단순화한 합성 규칙이고 ISO 원문 값과 다르다.
- TCP/TLS 계층·DoIP 헤더 버전/역버전 검사·차량 식별(0x0001~0x0004)·
  확인(0x11) 2단계 활성화·DoIP 엔티티 상태 질의·다중 게이트웨이·동시 결함
  주입은 넣지 않았다.
- TCP 재전송·백프레셔 같은 전송 계층 타이머는 관측 밖이라 한계 1종으로 남겼다.
