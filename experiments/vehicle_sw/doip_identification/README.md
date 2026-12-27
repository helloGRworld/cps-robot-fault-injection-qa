# DoIP 차량 식별·엔티티 상태 질의(UDP 0x0001~0x0004 · 0x4001~0x4004) 결함 주입 (차량 SW QA #27)

차량 SW QA 시리즈의 스물일곱 번째 편. 실제 차량·게이트웨이·DoIP 스택·이더넷
장비 없이 **표준 라이브러리만으로** 가상 DoIP(UDP 기반 차량 식별·엔티티
상태 질의) 세그먼트 두 벌(기준·결함)을 만들었다. 세그먼트마다 DoIP 엔티티
3대(게이트웨이 G · 샤시 ECU C · 바디 ECU B)가 있고, 차량 안내(0x0004) ·
차량 식별 요청(0x0001 방송 · 0x0002 EID 지정 · 0x0003 VIN 지정) ·
엔티티 상태 요청(0x4001/0x4002) · 전원 모드 질의(0x4003/0x4004)의
결함 16종과 의도된 한계 1종을 주입했다.

개인 학습·합성 가상 시뮬레이션이며 실제 차량 진단 통신·실제 ECU·상용 DoIP
스택 검증이 아니다. VIN·EID·GID·논리 주소·타이머·응답 규칙은 학습용으로
단순화한 합성 규칙이고, VIN·EID·GID 는 시드가 고르는 합성 값이다.

## 구성

| 경로 | 역할 |
|---|---|
| `doip_id_model.py` | 합성 DoIP 상수 · `VehicleIdentity` · `pick_identity` · `NodeConfig` · `VidPayload` · `Segment`(엔티티 3대 · 전원 모드 · 안내 스케줄 · 식별 필터 · 엔티티 상태 · 전원 모드 · 합성 결함 17종) · `DiscoveryMonitor` · `classify_mismatch` · SplitMix64 · 시드 파생(`seed_for`) · Wilson 구간 |
| `doip_id_sim.py` | 17구간 340스텝(100 ms 격자 · 34,000 ms) 타임라인 · 시나리오 16종 + 한계 1종 스펙 · `_run_timeline` · 정상 3갈래 · 같은 시드 대조 · 고정 프로브 34행 · 대표 추적 · `run_experiment()` |
| `gate_doip27.py` | 골든 계약 2,250개 검사 게이트 — `reports/vehicle-sw-doip27/run.json` · `gate.json` · `gate-run.txt` |

## 합성 DoIP 규칙

- **엔티티 3대**: 게이트웨이 G(LA 0xE000 · 노드 타입 0x00 · 최대 소켓 4 ·
  Further Action Required 0x10) · 샤시 C(LA 0x0001 · 노드 타입 0x01 ·
  최대 소켓 1 · FAR 0x00) · 바디 B(LA 0x0002 · 노드 타입 0x01 · 최대 소켓 1 ·
  FAR 0x00). 같은 차량이므로 VIN(17자)과 GID 는 공유하고 EID 는 엔티티마다
  다르다. VIN·EID 3개 + 모르는 EID·GID 는 시드가 고르는 합성 값이다.
- **차량 안내(0x0004)**: `POWER_ON`(전원 인가) 뒤 각 엔티티가 100 ms 간격으로
  3회 안내를 보낸다(전원 인가 +100·+200·+300 ms). 스케줄 슬롯이 끝나면
  더 보내지 않고, `RESET` 은 전원 모드를 NOT_READY 로 되돌리고 남은 슬롯을
  버린다.
- **차량 식별 요청**: 0x0001(방송)은 전원이 READY 인 모든 엔티티가, 0x0002
  (EID 지정)는 지정 EID 의 엔티티만, 0x0003(VIN 지정)은 VIN 이 맞는 엔티티만
  차량 식별 응답(0x0004)으로 답한다. 전원이 NOT_READY 인 엔티티는 침묵한다.
  모르는 EID 나 다른 VIN 으로 온 요청에는 아무도 응답하지 않는다.
- **엔티티 상태(0x4001/0x4002)**: 지정 논리 주소의 엔티티가 `노드 타입 ·
  최대 동시 TCP 소켓 · 최대 데이터 크기 4,096` 으로 답한다.
- **전원 모드(0x4003/0x4004)**: 지정 논리 주소의 엔티티가 현재 전원 모드
  (0x00 NOT_READY · 0x01 READY)를 돌려준다. `SET_POWER` 로 모드를 바꾼다.
- **감독관 도메인 6**: `ANNOUNCE` · `IDENTITY` · `RESPONSE` · `FILTER` ·
  `ENTITY` · `POWERMODE`. 기준·결함 세그먼트의 관측 `(엔티티 3대 전원 모드,
  이번 스텝 출력)`을 락스텝으로 대조하고, 결함 창이 닫히고 관측이 같아지면
  300 ms 래치 뒤 복구로 센다. 사유는 어긋남이 시작된 스텝에서 한 번 분류한다.

## 타임라인 34,000 ms · 17구간 · 340스텝

- 구간 = 시나리오 1종, 구간 길이 20스텝(2,000 ms) · 스텝 100 ms 격자.
- 스텝 0 = `RESET`, 스텝 1~14 = 준비·결함 창, 스텝 15 = `RESET`(수렴),
  스텝 16~19 = `IDLE`.
- 결함 창은 `[7, 15)` 스텝(fault_start_ms = 구간 시작 + 700,
  fault_end_ms = 구간 시작 + 1,500). 차량 안내 결함은 스텝 7의 `POWER_ON`
  부터 창이 열려 안내가 나가는 800·900·1,000 ms 에서 갈린다.
- 조작 종류: `POWER_ON` · `SET_POWER` · `REQ_VID` · `REQ_VID_EID` ·
  `REQ_VID_VIN` · `STATUS_REQ` · `POWERMODE_REQ` · `RESET` · `IDLE`.
  한 타임라인에 조작 65개 · `IDLE` 275개.
- 정상 갈래 3개: 전체 흐름(17구간 · 340스텝) · 차량 안내·식별(구간 0~11 ·
  240스텝) · 엔티티 상태·전원 모드(구간 12~16 · 100스텝).

## 시나리오 17종 (16 탐지 대상 + 1 의도된 한계)

| 시나리오 | 도메인 | 결함 주입 (창 ms) | 첫 탐지 ms | 복구 시각 ms | 탐지 |
|---|---|---|---:|---:|---|
| `announcement_missing` | ANNOUNCE | 700~1500 전원 인가 뒤 게이트웨이 차량 안내 3회를 보내지 않음 | 800 | 1300 | 200/200 |
| `announcement_duplicate` | ANNOUNCE | 2700~3500 게이트웨이 차량 안내를 매 회차 두 번씩(6회) 보냄 | 2800 | 3300 | 200/200 |
| `announcement_wrong_vin` | IDENTITY | 4700~5500 게이트웨이 안내의 VIN 마지막 자리를 +1 로 바꿔 보냄 | 4800 | 5300 | 200/200 |
| `announcement_wrong_la` | IDENTITY | 6700~7500 게이트웨이 안내의 논리 주소를 0xE000 대신 0x0001 로 보냄 | 6800 | 7300 | 200/200 |
| `announcement_wrong_eid` | IDENTITY | 8700~9500 게이트웨이 안내의 EID 를 샤시 EID 로 보냄 | 8800 | 9300 | 200/200 |
| `announcement_wrong_far` | IDENTITY | 10700~11500 게이트웨이 안내의 Further Action Required 를 0x00 으로 보냄 | 10800 | 11300 | 200/200 |
| `vid_req_node_silent` | RESPONSE | 12700~13500 0x0001 방송 요청에 샤시 C 가 응답하지 않음 | 12800 | 13100 | 200/200 |
| `duplicate_vid_response` | RESPONSE | 14700~15500 0x0001 방송 요청에 바디 B 가 응답을 두 번 보냄 | 14800 | 15100 | 200/200 |
| `vid_response_wrong_gid` | IDENTITY | 16700~17500 0x0001 응답에서 샤시 C 의 GID 를 다른 값(+1)으로 보냄 | 16800 | 17100 | 200/200 |
| `eid_filter_ignored` | FILTER | 18700~19500 0x0002 게이트웨이 EID 지정 요청에 C·B 도 응답 | 18800 | 19100 | 200/200 |
| `eid_unknown_answered` | FILTER | 20700~21500 0x0002 모르는 EID 지정 요청에 샤시 C 가 응답 | 20800 | 21100 | 200/200 |
| `vin_filter_ignored` | FILTER | 22700~23500 0x0003 은 맞는 VIN 에 응답, 다른 VIN 요청에도 게이트웨이가 응답 | 22900 | 23200 | 200/200 |
| `entity_status_ignored` | ENTITY | 24700~25500 0x4001 게이트웨이 엔티티 상태 요청에 응답 없음 | 24800 | 25100 | 200/200 |
| `entity_status_overreports_sockets` | ENTITY | 26700~27500 0x4002 최대 동시 TCP 소켓을 4 대신 8 로 보고 | 26800 | 27100 | 200/200 |
| `power_mode_always_ready` | POWERMODE | 28700~29500 전원 모드 0x00(NOT_READY)인데 0x4004 가 0x01 로 응답 | 28800 | 29100 | 200/200 |
| `power_mode_request_ignored` | POWERMODE | 30700~31500 0x4003 전원 모드 질의에 응답 없음 | 30800 | 31100 | 200/200 |
| `udp_multicast_rx_drop_unobservable` (한계) | — | 32700~33500 UDP 수신 프레임마다 버퍼 드롭 표본 4개 적재 | — | — | **0/200** |

- 복구 시각 = 마지막 결함 이벤트 + 300 ms 래치 창과 수렴 관측 중 늦은 쪽.
- 차량 안내 결함 6종은 안내 3슬롯(전원 인가 +100·+200·+300 ms)에서 갈려
  이벤트 3건/시행 · 복구 = 마지막 안내 + 300 ms(창 800 ms → 첫 탐지,
  +300 ms 래치 → 복구 1300 ms 등). 요청형 10종은 요청 스텝에서 한 번에
  갈려 이벤트 1건/시행 · 복구 = 결함 이벤트 + 300 ms.
- 탐지 지연은 100 ms(결함 창 시작 뒤 첫 관측 스텝) 15종, `vin_filter_ignored`
  만 200 ms(맞는 VIN 요청은 정상 통과, 다른 VIN 요청이 1스텝 뒤라서).
- 한계 `udp_multicast_rx_drop_unobservable` 은 응답 프레임마다 UDP 수신 버퍼
  드롭 표본 4개를 쌓아 시행당 12개 · 전체 2,400개를 남기지만 관측이 기준과
  같아 사유 0건이다.

## 고정 벡터

- 시드 20261250: `seed_for 0 1460E03BEA56201E` · `1 C4A671E10AEDA3CA`.
- 기준 시드 차량 식별자: VIN `KNASY26A057526311`(다른 VIN `…312`) · GID
  `010203040589`(다른 GID `…058A`) · EID G `A1B2C3D4E557` · C `…E558` ·
  B `…E559` · 모르는 EID `…E5D7`.
- 대표 추적(`announcement_wrong_vin`) 시드 `4465773071225764700` · 식별자 VIN
  `KNASY26A070471506`(다른 VIN `…507`) · EID G `A1B2C3D4E509` · C `…E50A` ·
  B `…E50B` · 모르는 EID `…E589` · GID `0102030405A6`(다른 GID `…05A7`).
- 대표 추적: 340스텝 · 결함 이벤트 3건 · 첫 탐지 4,800 ms · 마지막 이벤트
  5,000 ms · 복구 5,300 ms(래치 300 ms) · 종료 다이제스트
  `861a58ec279ff71b`(같은 시드 두 번 일치).
- 진입 상수: 창 [7, 15)스텝 = 700~1500 ms · 안내 3회 · 100 ms 간격 ·
  중복 배수 2 · UDP 표본 4/프레임 · 래치 300 ms.
- 프로브 34행(짧은 표기 — 긴 식별자 앞부분을 `..` 로 줄임): `empty_view = -` ·
  `announce_all_nodes = ANN G la=E000 eid=..E557 gid=..0589 far=10 sync=00
  vin=..6311 + ANN C … + ANN B …` · `fault_announcement_missing = ANN C + ANN B` ·
  `fault_announcement_duplicate = ANN G + ANN G + ANN C + ANN B` ·
  `fault_announcement_wrong_vin = ANN G … vin=..6312 + …` ·
  `vid_eid_gateway_only = VRSP G …` · `vid_eid_unknown_silent = -` ·
  `fault_eid_filter_ignored = VRSP G + VRSP C + VRSP B` ·
  `status_gateway = STAT G nt=00 sock=4 data=4096` ·
  `fault_entity_status_overreports_sockets = STAT G nt=00 sock=8 data=4096` ·
  `powermode_not_ready_after_set = PM C mode=00` ·
  `fault_power_mode_always_ready = PM C mode=01` ·
  `fault_power_mode_request_ignored = -`.
- Wilson 95 % 구간: 0/600 [0.0, 0.6362] · 0/200 [0.0, 1.8845] · 200/200
  [98.1155, 100.0] · 0/3200 [0.0, 0.1199] · 3200/3200 [99.8801, 100.0] ·
  0/3400 [0.0, 0.1129] · 0/4200 [0.0, 0.0914].

## 실행

```bash
python3 experiments/vehicle_sw/doip_identification/doip_id_sim.py \
    --json reports/vehicle-sw-doip27/run.json
python3 experiments/vehicle_sw/doip_identification/gate_doip27.py \
    --from-json reports/vehicle-sw-doip27/run.json \
    --gate-json reports/vehicle-sw-doip27/gate.json \
    --txt reports/vehicle-sw-doip27/gate-run.txt      # 2,250/2,250 PASS
python3 -m pytest tests/unit/test_doip_identification.py -q
```

- Linux x86_64 · 4 vCPU · CPython 3.12.16 · 표준 라이브러리만 · 실행 약 13.7초.
- 게이트 그룹: model 191 · normal 35 · scenario 315 · contract 1,692 · replay 17.

## 한계

- 실제 차량·게이트웨이·DoIP 스택(ISO 13400-2) 검증이 아닌 표준 라이브러리 합성
  시뮬레이션이다. VIN·EID·GID·논리 주소·타이머(100 ms 안내 간격 · 300 ms 래치)·
  응답 규칙은 학습용으로 단순화한 합성 규칙이고 ISO 원문 값과 다르다.
- UDP/IP 계층·멀티캐스트·소켓 상태·TCP 연결·TLS·DoIP 헤더 버전 검사·
  라우팅 활성화(0x0005/0x0006)·확인(0x11) 2단계 활성화·진단 메시지 라우팅·
  진단 응답 타임아웃(P2/P2*) 감독은 넣지 않았다. 요청 대상 엔티티는 논리
  주소로 직접 지정하는 합성 방식이다.
- UDP 수신 버퍼 드롭 같은 전송 계층 표본은 관측 밖이라 한계 1종으로 남겼다.
