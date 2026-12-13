# experiments — 재현 가능한 QA 실험

시나리오(`tests/scenarios/`)가 **고정하는** 판정과 별개로, 여기 있는 스크립트는 "이 결론이
우연인가, 구조인가"를 재는 실험이다. 모두 저장소 루트에서 실행하고, 산출물은 `reports/`
아래(gitignore 대상)에만 쓴다 — 워킹 트리를 더럽히지 않는다.

| 스크립트 | 질문 | 출력 |
|---|---|---|
| `s2_x_s3_combination.py` | 같은 조건을 시드만 바꿔 30번 돌리면 오탐 정지가 몇 % 나는가 | `reports/s2_x_s3/*.json` |
| `gate.py` | 그 확률을 CI 의 통과/실패로 바꾸면 어느 커밋이 빨간불인가 | `reports/gate/gate.xml`(JUnit) · `gate.json` |
| `replay.py` | 게이트가 빨간불을 켠 시드에서 **무슨 일이** 있었나 | `reports/replay/seed<N>/` (JSON·CSV·PNG) |
| `mutants.py` | 안전 코어의 한 줄을 망가뜨리면 스위트가 잡는가 | `reports/mutation/matrix.json` |
| `suite_cost.py` | 남길 테스트를 '방어당 비용'으로 정렬하면 스위트를 얼마나 줄일 수 있고, 줄이면 무엇을 잃는가 | `reports/suite/suite_plan.json` · `suite_reduce.json` |
| `defense_gate.py` | 그 최소 세트가 이름으로 남아 있고 여전히 뮤턴트를 죽이는가 | `reports/suite/gate.json` |
| `history_pairs.py` | 가림·단절 뒤에도 안전 상태·자세·목표가 남는가, **같은 자세·다른 과거**의 두 세계가 같은 미래를 갖는가, 끝난 안전정지가 되살아나는가 | `reports/pokeworld/history_pairs.json` |
| `jitter_probe.py` | 주기적으로 깨어나야 하는 스레드가 실제로 몇 ms 늦는가(부하·CPU 고정별) | `reports/jitter/jitter.json` |
| `nightly_gate.py` | 컨테이너 E2E를 5회 돌려 실패를 회귀/오탐으로 가르고, 시간 문턱을 측정값으로 만든다 | `reports/nightly/nightly.xml`(JUnit) · `nightly.json` · 실행별 증적 |
| `e2e_artifacts.py` | 실패한 실행에서 무엇이 남아야 하고, 통과한 실행은 얼마나 지워도 되는가 | 실행별 `manifest.json` |

## 1. 반복 실행 — 확률로 재기

```bash
python3 experiments/s2_x_s3_combination.py repeat        # 5조건 × 30시드 (약 6분)
python3 experiments/s2_x_s3_combination.py key 200 25 40 # 핵심 셀만 (약 2분)
python3 experiments/s2_x_s3_combination.py one 10 200 7  # 한 시드 — 단일 판정의 함정
```

한 번의 8초 실행은 프레임이 80개뿐이라 판정이 시드에 좌우된다. 유실률과 지터를 격자로
훑으면 "유실 25 % · 지터 ±200 ms 에서 오탐이 절반" 같은 경계가 드러난다.

## 2. 회귀 게이트 — 확률을 의사결정으로

```bash
python3 experiments/gate.py                              # PR 게이트 (통과 예상)
python3 experiments/gate.py --watchdog 800                # 회귀 시뮬레이션 (빨간불 예상)
python3 experiments/gate.py --seeds-scale certify --rule bound   # 야간 증명 모드
```

검사 4개가 시드 묶음을 고정 목록으로 돌린다(같은 커밋 → 같은 결과).

| 모드 | 시드 (오탐·감지·반응·콜드스타트) | 판정 규칙 | 쓰는 곳 |
|---|---|---|---|
| PR 스모크 | `--seeds-scale 0.25` → 10·5·5·5 (25런) | `point` | GitHub Actions PR/푸시 (약 10 s) |
| 기본 | 40·20·20·20 (100런) | `point` | 로컬 확인 |
| 야간 증명 | `certify` → 96·96·20·20 (232런) | `bound` | GitHub Actions 야간 (약 90 s) |

야간 시드 수는 Wilson 95 % 구간이 임계값을 통과할 수 있는 최소치에서 잡았다 — 0/96 의 상한은
3.8 %(예산 5 %), 93/96 의 하한은 91.2 %(하한 90 %). 72·36 시드로는 0/72 상한 5.1 % · 35/36 하한
85.8 % 라 `--rule bound` 가 영원히 실패한다.

| 검사 | 기준 |
|---|---|
| `nominal_no_false_alarm` | 정상 링크 오탐률 ≤ 5 % |
| `loss60_detected` | 유실 60 % 감지율 ≥ 90 % |
| `cut_stop_latency_p95` | 명령 두절 후 정지 반응 p95 ≤ 0.75 s |
| `coldstart_deadlink_stands` | 죽은 링크에서 이동 ≤ 1 cm |

비율 지표에는 **Wilson 95 % 신뢰구간**을 함께 남긴다(`--rule bound` 면 구간 전체가 기준을
통과해야 통과). JUnit XML 은 Ant JUnit 스키마 형태로 쓴다 — 스키마에 확률을 담을 칸이 없어
`<properties>`(평탄화)와 `<system-out>`(JSON)에 나눠 싣고, 실패 메시지에 기준·시행 수·구간을
같이 적는다. 숫자만 남기고 기준을 빼면 CI 화면의 `0/40` 이 무슨 뜻인지 알 수 없다.

## 3. 실패 시드 리플레이 — 숫자 한 줄을 시간축으로

```bash
python3 experiments/replay.py --seed 2035 --loss 60 --jitter 200 --expect 700.0
```

게이트 로그의 `trips 35/36` 만으로는 왜 한 번 놓쳤는지 알 수 없다. 리플레이는 같은 시드를
다시 돌려 패킷별 송신·도착·지연, 브리지가 본 age, Watchdog 임계값과의 여유, 그 순간의 주행
위치를 남긴다. 판정은 `DETECTED` / `MISSED_BREACH` / `EARLY_TRIP` / `NOT_EXERCISED` 넷.
`--expect 로 기록값과 재현값이 다르면 종료코드 1` — 숫자가 흔들리면 그 자체가 재현성 실패다.

## 4. Mutation testing — 커버리지는 '옳음'을 말하지 않는다

```bash
python3 experiments/mutants.py --list
python3 experiments/mutants.py            # 8개 × 전체 스위트(약 30초)
python3 experiments/mutants.py --only M02
```

`sim/ros2_bridge.py` 에 한 줄짜리 버그 8개(타임아웃 2배, Watchdog 비활성, 복귀 경로 제거,
E-Stop 무시·통과, 해제 시 옛 명령 재생, NaN 이 시계 리셋, 속도 상한 제거)를 실제로 심어
스위트에 던진다. 살아남은 뮤턴트는 "그 한 줄을 아무 검사도 지켜보지 않는다"는 뜻이고,
JUnit XML 을 읽어 **어느 테스트가 죽였는지**까지 남긴다.

## 공통 규칙

- 시간은 시뮬레이션 시계만 쓴다(벽시계 없음) — 같은 커밋·같은 시드면 숫자가 같다.
- 산출물은 `reports/<실험>/` 에만 쓰고 `.gitignore` 로 제외한다(바이너리를 커밋하지 않는다).
- 그림의 축 레이블은 ASCII 로 둔다 — CJK 폰트가 없는 CI 컨테이너에서도 같은 그림이 나오도록.

## 5. PokéWorld — Persistence · Paired History · No replay

```bash
python3 experiments/history_pairs.py                        # 세 실험 · 요약 표
python3 experiments/history_pairs.py persistence --seeds 3  # k/3
python3 experiments/history_pairs.py stale                   # 진단 vs 가드
python3 experiments/history_pairs.py all --json --write      # reports/pokeworld/history_pairs.json
```

시나리오 06 은 **한 번**을 고정하고, 이 스크립트는 그 성질이 **우연이 아님**을 잰다.

| 실험 | 구성 | 실측 (2026-12-10) |
|---|---|---|
| Persistence | 단절 0.8 s(1.0~1.8) · E-Stop 1.2 · 해제 2.4 · odom/scan 코루션 σ20 mm · 시드 3 | **k/3 = 3/3** · 정지 중 인가 **0.000 m/s** · E-Stop 래치 유지 · 자세 최대 점프 **6.1 mm** · 복귀 후 **0.248 m** 재주행 · 주행 0.606 m(기준선 0.989 m, **−384 mm**) · odom 오차 rms **38.3~41.3 mm**(시드별) |
| No replay | 제어기 1.0 s 사망 · 해제 1.5 s · 단절에 갇힌 명령이 1.6 s 도착 | 가드 없음 **묵은 명령 1건(0.72 s 묵음) 인가 → 해제 후 0.163 m 재출발** / 가드 **0건 · 0.007 m**(차단 2건) |
| Paired History | 같은 자세·시각(1.6 s)에 도달한 정상 / E-Stop / Watchdog 이력 | 분기 자세차 **0.000 m** · 이후 1 s 궤적 **비트 동일(최대 편차 0.000 mm)** · 이력은 실제로 다름 |

가드는 `AuditedTransport`(전송 shim)에만 있고 기본값은 꺼져 있다 — Day 7~9 의 기준선 수치를
건드리지 않는다. 진단(재생 1건)과 최소 개입(0건)을 같은 표에 남기는 것이 목적이다.

## 6. 야간 E2E 게이트 — 스모크를 판정으로 승격

```bash
python3 experiments/jitter_probe.py --duration 5                    # 문턱 재료(이 호스트의 흔들림)
python3 experiments/nightly_gate.py --source contract --repeats 5    # rclpy 없는 대체 경로로 절차 확인
python3 experiments/nightly_gate.py --source docker --repeats 5      # 컨테이너 프로브 5회(CI 야간)
python3 experiments/nightly_gate.py --source contract --repeats 3 --mutants   # 검출력까지
```

컨테이너 스모크(13편)는 "고리가 닫혔는가"를 한 번 본다. 야간 문에 세우면 세 가지가 더 필요하다.

| 축 | 하는 일 | 실측 (2026-12-14 로컬) |
|---|---|---|
| 증적 | 실행마다 `stdout/stderr · junit · probe.json · timeline.jsonl · topics.json · env.json` 을 묶고, 크기·해시를 매니페스트에 남긴다 | 실패 묶음 5,802 B · 통과 묶음 요약 221 B(정책 적용 후 5회 합계 **18,300 → 1,105 B, 94 % 절감**) |
| 문턱 | `웜 중앙값 + 실측 콜드 페널티 + 흔들림 p99×3 + 손수 여유` 로 실행 시간 문턱을 만든다 | 웜 1.577 s + 콜드 0.021 s + 흔들림 0.009 s + 0.5 s = **2.108 s** (실측 최대 1.615 s) |
| 판정 | 검사별 실패 횟수로 **모든 실행 실패 = 회귀(exit 1)**, **일부만 실패 = 오탐 후보(exit 2)** | 5/5 초록이어도 실패율 95 % 상한은 **43.4 %** — 5 % 를 말하려면 0/73 이 필요하다 |

뮤턴트 캠페인(`--mutants`)은 저장소 사본에 실제 결함을 심어 게이트의 검출력을 잰다. 계약 E2E가
`bridge-odom-topic` · `proxy-cmd-out` · `estop-qos-volatile` · `scan-frame-id` 는 4/4 실행에서
잡았고, `watchdog-default-750`(기본 정지 시간 0.75 s)은 **한 번도 잡지 못했다** — 기본값을
고정하는 검사가 없다는 뜻이고, 그 구멍이 다음 편의 숙제다.

`--source contract` 는 컨테이너 데몬이 없는 환경에서 게이트 **절차**를 돌리기 위한 대체 경로다.
판정 대상은 스텁 계약 E2E(24개)이고, 결과 JSON 의 `source` 에 어느 쪽을 돌렸는지 남는다.
