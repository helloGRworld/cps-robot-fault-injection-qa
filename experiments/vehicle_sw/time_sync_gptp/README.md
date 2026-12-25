# 가상 차량 시간 동기화(gPTP) 결함 주입 — 클록 오프셋·드리프트·비대칭·타임스탬프 역전 (차량 SW QA #7)

차량 SW QA 시리즈의 일곱 번째 편. 실제 차량·이더넷 스택·하드웨어 PTP 타임스탬핑 NIC·
IEEE 802.1AS/TSN 적합성 인증 실측 없이 **표준 라이브러리만으로** gPTP 스타일 메시지
코덱(Sync · Follow_Up · Pdelay_Req · Pdelay_Resp · Pdelay_Resp_Follow_Up · Announce)과
수신 포트의 시간 동기화 감독·servo(`GptpPort`)를 만들고, Grandmaster 1대 → 브리지
(스위치) 1대 → ECU 4대(ECU1_GATEWAY · ECU2_ADAS · ECU3_TELEMATICS · ECU4_BODY)를
이벤트 힙 위에서 돌렸다. 고정 시드(SplitMix64 · 20261231+)로 정상 동기화 3갈래 ×
200회, 결함 12종 × 200회 + 의도된 한계 1종 × 200회 + 같은 시드 정상 대조 200회/종을
돌려 탐지·복구율과 불변식을 쟀다. 개인 학습 목적의 합성 시뮬레이션이며 가상 시계
상수(ms · ns · ppm)와 환경 지연은 합성 값이다.

## 구성

| 경로 | 역할 |
|---|---|
| `gptp.py` | `MessageType`(6종)·`GptpMessage`·`encode_message`/`decode_message`·`DecodeError`, 타임스탬프(48비트 초 + 32비트 나노초) · PortIdentity(10B) · correctionField(부호 있는 64비트 2^-16 ns) 도우미, `GptpPort`(수신 포트 + 감독 12사유 + servo) · `SplitMix64` · `median` · `wilson_upper_pct` |
| `gptp_sim.py` | 이벤트 힙 위 가상 네트워크 `_Sim`(GM·브리지 거주 시간 지터·백업 GM·Pdelay 응답기), 정상 3갈래 · 결함 12종 + 한계 1종 · 정상 대조 · `run_experiment()` |
| `gate_gptp07.py` | 수치 계약 242개 검사 게이트 — `reports/vehicle-sw-gptp07/run.json` · `gate.json` · `gate-run.txt` |

## 메시지 형식(합성 코덱)

- 헤더 34바이트: transportSpecific(0x1)·messageType(4비트), versionPTP 2, messageLength,
  domainNumber, flags(twoStep 0x0200), correctionField(부호 있는 64비트, 2^-16 ns 단위),
  sourcePortIdentity(10B), sequenceId(16비트), controlField, logMessageInterval.
- 본문: Sync · Follow_Up · Pdelay_Req 10바이트(preciseOriginTimestamp 등 타임스탬프),
  Pdelay_Resp · Pdelay_Resp_Follow_Up 20바이트(타임스탬프 + requestingPortIdentity),
  Announce 30바이트(priority1 · clockQuality · grandmasterIdentity 등). 타임스탬프는
  48비트 초 + 32비트 나노초(합성 코덱은 빅엔디언).
- 고정 벡터(SHA 없이 hex 그대로 게이트 고정):

| 메시지 | 길이 | hex |
|---|---|---|
| Sync | 44 | `1002002C00000200000000000708000000000000001B19FFFE0000010001004200FD00000000000000000000` |
| Follow_Up | 44 | `1802002C00000200000000000708000000000000001B19FFFE0000010001004202FD00006553F10007735940` |
| Pdelay_Req | 44 | `1202002C0000000000000000000000000000000000EC00010000000100010007050000000000000000000000` |
| Pdelay_Resp | 54 | `13020036000000000000000000000000000000000080C2FFFE00001000010007050000006553F10007735B3400EC0001000000010001` |
| Pdelay_Resp_Follow_Up | 54 | `1A020036000000000000000000000000000000000080C2FFFE00001000010007050000006553F10007735BFC00EC0001000000010001` |
| Announce | 64 | `1B02004000000000000000000000000000000000001B19FFFE00000100010001050000006553F10007735940000000800000004A80001B19FFFE000001000020` |

- 보정 필드 상한 1 ms. 64비트 랩(초기 raw 가 `2^63-1` 근처에서 거주 시간을 더해
  음수로 넘침)은 해석값 **-140,737,488,353,530 ns** 로 상한을 넘어 표본 거부 사유가 된다.

## 감독 임계·가상 시계 상수 (합성 값)

| 항목 | 값 |
|---|---|
| Sync 주기 / Announce 주기 / Pdelay 주기 | 125 ms / 250 ms / 500 ms |
| Sync 타임아웃(유효 Sync 없음) | 1,000 ms(8주기) |
| Follow_Up 타임아웃 | 50 ms |
| Pdelay 타임아웃 / 재시도 간격 | 150 ms / 100 ms |
| GM 타임아웃(Announce 상실) / 페일오버 한계 | 750 ms(3주기) / 1,000 ms |
| 드리프트 경보 한계 / servo 상한 | 100 ppm / ±400 ppm |
| 오프셋 경보 밴드(비대칭) / 잠금 밴드 | 1,500 ns / 500 ns |
| 스텝 임계 | 100 µs |
| 보정 필드 상한 | 1 ms |
| 위상 slew 상한(Sync 1회) | 20 µs |
| 합성 환경 지연 | GM→브리지 600 ns · 브리지 거주 1,200 ns(±200) · 링크 500 ns · Pdelay turnaround 200 ns · Follow_Up 0.2 ms · Announce 0.15 ms |
| 초기 오프셋 / 정상 드리프트 | ±5 ms / ±20 ppm |
| 결함 주입 | 대상 ECU2_ADAS · 드리프트 +230 ppm · 스텝 +5 ms/-3 ms · 비대칭 +4 µs(4주기) · 지속 비대칭 +600 ns · 타임스탬프 역전 -2 ms · 느린 페일오버 1,800 ms · Sync 유실 1,500~2,625 ms |

- two-step Sync 는 시각을 나르지 않고 Follow_Up 이 preciseOriginTimestamp 를 나른다.
  브리지는 GM→브리지 지연 + 거주 시간을 correctionField 에 넣고, 수신 포트는 Pdelay
  왕복으로 잰 평균 링크 지연(정상 500 ns)을 더해 `rx_local - (origin + correction + path)`
  로 오프셋을 계산한다.
- `GptpPort` 는 첫 표본을 조대 스텝 보정하고 둘째 표본에서 드리프트를 추정해 주파수
  보상(`servo_freq_ppm = -추정 드리프트`)과 잠금을 마친다. 잠금 뒤에는 ① 스텝(100 µs
  이상) → ② 드리프트(100 ppm 초과) → ③ 오프셋 경보(1,500 ns 초과, 비대칭) 순으로
  판정하고, 정상 표본은 드리프트 EWMA 와 위상 slew 로 보정한다. Sync 타임아웃·GM 상실
  동안은 홀드오버(마지막 주파수 보상 유지)로 간다.

## 실측 (2026-12-25 · Linux x86_64 · 4 vCPU · CPython 3.12.16 · 고정 시드 20261231 · 합성 시뮬레이션)

### 정상 동기화 3갈래 × 200회

| 갈래 | 시행 | 오탐 | ECU 잠금 | 수용 Sync | 관측 |
|---|---|---|---|---|---|
| normal_initial_lock_steady (0~3,000 ms 정상 유지) | 200 | 0/200 | 800/800 | 18,400 | 잠금 최대 250.2025 ms · 최종 \|오프셋\| 0 ns |
| normal_pdelay_refresh (Pdelay 주기 갱신 6회/대) | 200 | 0/200 | 800/800 | 16,000 | Pdelay 성공 4,800회 · 타임아웃 0 |
| normal_fast_gm_failover (1,500 ms GM 상실·1,600 ms 백업 인수) | 200 | 0/200 | 800/800 | 17,600 | 백업 인수 200/200 · 재잠금 최대 1,850.2025 ms |
| 합계 | 600 | **0/600 (0.0 %, Wilson 95 % 상한 0.6362 %)** | 2,400/2,400 | 52,000 | Pdelay 성공 14,400 · 최종 \|오프셋\| 최대 0 ns |

### 결함 시나리오 12종 × 200회 + 의도된 한계 1종 × 200회 · 같은 시드 정상 대조 200회/종

| 시나리오 | 결함 주입 | 탐지 | 복구 | 지연 중앙 ms (min~max) | 검출 사유 | 최종 오프셋 | 대조 오탐 |
|---|---|---|---|---|---|---|---|
| sync_timeout | 대상 ECU Sync/Follow_Up 10주기(1,500~2,625 ms) 유실 | 200/200 | 200/200 | 875.002 (875.002~875.003) | `sync_timeout` 200 | 0 ns | 0/200 |
| followup_missing | two-step Sync 1개 뒤 Follow_Up 유실 | 200/200 | 200/200 | 50.002 (50.002~50.002) | `followup_missing` 200 | 0 ns | 0/200 |
| pdelay_timeout | 첫 Pdelay 응답 유실 | 200/200 | 200/200 | 160.154 (160.154~160.154) | `pdelay_timeout` 200 | 0 ns | 0/200 |
| clock_drift_excess | 로컬 오실레이터 +230 ppm 추가 드리프트 | 200/200 | 200/200 | 125.202 (125.202~125.203) | `clock_drift_excess` 200 | 0 ns | 0/200 |
| asymmetric_path_delay | Sync 경로 4주기 +4 µs 전방 비대칭 | 200/200 | 200/200 | 0.206 (0.206~0.206) | `asymmetric_path_delay` 800(4표본×200) | 0 ns | 0/200 |
| step_jump_forward | 잠금 뒤 로컬 시계 +5 ms 스텝 | 200/200 | 200/200 | 125.202 (125.202~125.202) | `step_jump_forward` 200 | 0 ns | 0/200 |
| step_jump_backward | 잠금 뒤 로컬 시계 -3 ms 스텝 | 200/200 | 200/200 | 125.202 (125.202~125.202) | `step_jump_backward` 200 | 0 ns | 0/200 |
| timestamp_inversion | Follow_Up 원점 시각을 직전보다 2 ms 뒤로 | 200/200 | 200/200 | 0.202 (0.202~0.202) | `timestamp_inversion` 200 | 0 ns | 0/200 |
| domain_id_mismatch | 대상 ECU 에 도메인 1 Sync/Follow_Up 1쌍(1 ms 뒤) | 200/200 | 200/200 | 1.002 (1.002~1.002) | `domain_id_mismatch` 400(2메시지×200) | 0 ns | 0/200 |
| gm_failover_slow | GM 상실 뒤 백업 GM 1.8 s 지연 인수 | 200/200 | 200/200 | 800.15 (800.15~800.15) | `gm_failover_slow` 200 | 0 ns | 0/200 |
| sequence_id_dup_or_skip | 같은 시퀀스 중복(100) 또는 +1 건너뜀(100) | 200/200 | 200/200 | 0.502 (0.002~1.002) | `sequence_id_dup_or_skip` 200 | 0 ns | 0/200 |
| correction_field_overflow | Follow_Up 보정 필드 64비트 랩 | 200/200 | 200/200 | 0.202 (0.202~0.203) | `correction_field_overflow` 200 | 0 ns | 0/200 |
| standing_asymmetry_600ns_unseen (한계) | 지속 전방 +600 ns 비대칭(경보 밴드 1.5 µs 이내) | **0/200** | 0/200 | 검출 없음 | — | **-612 ns** | 0/200 |

- 탐지 12종 × 200회 = **2,400/2,400 (100.0 %)** · 안전 복구 **2,400/2,400 (100.0 %)** ·
  같은 시드 정상 대조 오탐 **0/2,600** · 다른 ECU 3대 정상 200/200(시나리오마다).
- 의도된 한계 1종: `standing_asymmetry_600ns_unseen` — 순수 gPTP 에서 지속 경로
  비대칭은 Pdelay 왕복 평균에 섞여 오프셋 편향으로만 보이고, 그 편향이 경보 밴드
  1,500 ns 안(전방 +600 ns, 실측 최종 -612 ns)이면 경보가 나지 않는다. 탐지 0/200,
  최종 오프셋 -612 ns. 4 µs 버스트(밴드 밖)는 `asymmetric_path_delay` 로 잡는다.
- 복구 판정 술어(시나리오별): 1,000 ms 타임아웃 뒤 재잠금 · Follow_Up 50 ms 타임아웃
  뒤 재수용 · Pdelay 150 ms 타임아웃 뒤 재시도 성공(재시도 성공 카운터) · 드리프트
  보상(|servo + drift| < 25 ppm) · 비대칭 거부 뒤 정상 표본 · 스텝 되돌림 1회 ·
  역전 표본 거부 뒤 정상 표본 · 도메인 거부 뒤 정상 표본 · 백업 GM 인수·재잠금 ·
  중복/건너뜀 각 1회 · 오버플로 표본 거부 뒤 정상 표본 · 최종 상태 LOCKED ·
  최종 |오프셋| ≤ 500 ns.
- 게이트: **242/242 PASS** (codec 63 · protocol 25 · normal 23 · scenario 117 ·
  contract 12 · replay 2). 단위 테스트: `tests/unit/test_time_sync_gptp.py` **124개**.
- 실행 시간: 시뮬레이션 약 13.8초.

## 핵심 교훈

① **시간 문이 곧 탐지 지연이다** — 같은 결함도 문이 다르다. 도메인·보정 필드·시퀀스·
비대칭·역전은 메시지가 도착하는 즉시(0.2~1 ms) 잡고, Follow_Up 유실은 50 ms, Pdelay
응답 유실은 150 ms(재시도 100 ms 뒤 성공), 스텝·드리프트는 다음 Sync(125 ms)에서,
GM 페일오버 한계는 상실 1,000 ms 뒤(800.15 ms 지연), Sync 타임아웃은 마지막 Sync
뒤 1,000 ms(875.002 ms 지연)에서 울린다.

② **잠금 뒤 스텝과 드리프트를 나눈다** — 기준 오프셋에서 100 µs 넘게 튀면 스텝으로
보고 되돌리고, 그보다 작은 변화의 변화율(ppm)이 100 ppm 을 넘으면 드리프트로 보아
주파수를 보상한다. 4 µs 경로 비대칭은 변화율 32 ppm(<100)이라 스텝·드리프트를 피하고
오프셋 경보 밴드 1.5 µs 에서 `asymmetric_path_delay` 로 분류된다.

③ **드리프트 경보는 상태다** — +230 ppm 은 한 표본에서 끝나지 않는다. 보상 뒤에도
본질 드리프트는 230 ppm 이므로 매 표본 `drift_excess_count` 는 증가하지만, 경보 기록은
에피소드당 한 번(200회)만 남기고 부채꼴 위상 slew 로 위상을 0 에 맞춘다.

④ **보정 필드는 부호 있는 64비트·2^-16 ns 다** — 거주 시간을 더하다 2^63 을 넘기면
랩되어 약 -1.407e14 ns 로 해석된다. 상한 1 ms 검사를 먼저 하지 않으면 오프셋 계산이
조용히 망가진다. 이 게이트는 랩 값을 코덱 벡터와 탐지 사유로 함께 고정한다.

⑤ **지속 비대칭은 이 모델이 못 본다** — 전방 +600 ns 가 계속되면 Pdelay 왕복 평균에
섞여 수신 시계는 그만큼 편향(-612 ns)을 품고 안정적으로 잠긴다. 경보 밴드 안이면
탐지 0/200 이고, 게이트는 이 한계를 탐지 12종 100 % 와 따로 고정한다. 대칭 경로를
가정하는 gPTP 의 본질적 한계이지 구현 누락이 아니다.

## 한계

- 실제 차량·ECU·이더넷 스위치·하드웨어 PTP 타임스탬핑 NIC·IEEE 802.1AS/TSN 스택
  실측이 아니고 IEEE 802.1AS 적합성 인증도 아니다. 메시지 코덱은 표준 형식의 뼈대를
  단순화한 합성 코덱이며(타임스탬프 빅엔디언, 최소 Announce 본문 등), BMCA 전체
  우선순위 투표·시간 소스 품질·TC/BC 내부 지연 수정 규격 적합성은 다루지 않았다.
- 네트워크는 GM 1대·브리지 1대·ECU 4대의 단일 홉 사슬이다. 멀티홉·링/리던던시(802.1CB
  FRER)·다중 도메인·VLAN·멀티캐스트 필터링·gPTP 와 TSN 스케줄러 결합은 모델링하지
  않았다.
- 오실레이터 드리프트는 ppm 상수 한 항(±20 ppm 정상, +230 ppm 주입)이고 온도·전압에
  따른 시변 드리프트, aging, Allan 분산·MTIE/TDEV 지표는 다루지 않았다. servo 는 P 계열
  EWMA(α=0.25)와 위상 slew 20 µs/표본의 합성 상한이다.
- 경로 지연은 링크 500 ns·브리지 거주 1,200 ns(±200)·상방향 600 ns 합성 값이다. 실제
  100BASE-T1/1000BASE-T1 PHY 지연·스위치 큐잉·프레임 우선순위·PTP 이벤트 큐는 단순화했다.
- 지속 비대칭(경보 밴드 이내)은 의도된 한계(0/200)다. 외부 기준 시계(1PPS·GNSS)나
  두 경로 교차측정 없이는 대칭 가정을 검증할 수 없다.
- 랜덤 퍼징·신호 폭풍은 이번 편에 넣지 않았다(정상 3갈래 × 200회와 결함 12종 × 200회,
  같은 시드 정상 대조에 집중).

## 실행

```bash
python3 experiments/vehicle_sw/time_sync_gptp/gptp_sim.py \
    --json reports/vehicle-sw-gptp07/run.json            # ~13.8 s
python3 experiments/vehicle_sw/time_sync_gptp/gate_gptp07.py \
    --from-json reports/vehicle-sw-gptp07/run.json \
    --gate-json reports/vehicle-sw-gptp07/gate.json \
    --txt reports/vehicle-sw-gptp07/gate-run.txt         # 242/242 PASS
python3 -m pytest tests/unit/test_time_sync_gptp.py -q    # 124 passed
```
