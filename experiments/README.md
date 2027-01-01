# experiments — 재현 가능한 QA 실험

> **구분**: 무선 FW QA 파트는 현업 경험을 바탕으로 한 내용(실장비 수치 없이 합성 스트림으로 검증한 통계 편 포함)이고, 로봇·Physical AI·ROS2/MuJoCo 파트는 현업이 아닌 개인 스터디에서 시뮬레이션으로 직접 구현·검증해 정리한 학습 기록이다. 차량 SW QA 파트도 개인 스터디에서 표준 라이브러리 합성 시뮬레이션 모델로 구현·검증한 기록이다.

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
| `default_contract.py` | 기본값(`BridgeConfig()`)이 스펙 안에 있는가, 어떤 기본값 결함을 어느 검사가 잡는가 | `reports/contract/contract.json` · `matrix.json` |
| `quarantine.py` | 간헐 실패를 격리 목록으로 분리하면 야간 게이트가 몇 밤을 덜 세우고, 회귀는 계속 잡는가 | `reports/quarantine/nights.jsonl` · `replay.json` |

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

## 5. 상태 지속성·이력 검증 — Persistence · Paired History · No replay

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


## 7. 안전 기본값 계약 — 행동이 아니라 '기동 기본값'을 본다

```bash
python3 experiments/default_contract.py --check          # 계약 검사 8개
python3 experiments/default_contract.py --mutants        # 결함 8 + 대조군 3 × 스위트 3
```

14편의 야간 게이트는 **행동**을 봤다. 그래서 `BridgeConfig()` 의 기본 정지 시간이 0.5 s 에서
0.75 s 로 바뀐 것은 24개 계약 검사를 전부 통과했다 — 기본값을 인자 없이 쓰는 곳이 없었기
때문이다. 계약 검사는 두 겹으로 그 구멍을 막는다.

| 겹 | 무엇을 보는가 | 실측 (2026-12-16 로컬) |
|---|---|---|
| `run_checks` 8개 | 기본값으로 **상태기계를 실제로 돌려** 정지 지연·포화·링버퍼를 재고, 발행 주기는 스펙 산술로 판정 | 정지 지연 **0.50 s**(예산 0.75) · 한 패킷 유실(0.205 s)에 정지 **0회** · 링버퍼 **512건** · 검사 8개 **0.06 s** |
| `snapshot` 1개 | 안전 관련 기본값 8개를 `contracts/safety_defaults.json` 과 전부 대조 — 범위 안이어도 합의값이 아니면 멈춘다 | 불일치 시 실패(검토 신호) |

허용 구간은 스펙에서 유도한다: 정지 시간은 `2×명령 주기 + 흔들림 = 0.205 s` 이상,
`예산 − 제어 1주기 = 0.73 s` 이하. 그래서 0.75 s 는 두 이유로 걸린다 — 구간을 넘고, 실제
정지 명령이 37.5번째 틱이 아니라 **38번째 틱(0.76 s)** 에 나가 예산을 넘는다.

뮤턴트 행렬(결함 8 + 대조군 3):

| 스위트 | 검출률 | 오탐률 | 검사 수 | 1회 |
|---|---|---|---|---|
| `tests/e2e` (13편 계약 E2E) | **25 %** (2/8) | 0 % | 33 | 1.73 s |
| `run_checks` (기본값 계약) | **100 %** (8/8) | 0 % | 8 | 0.06 s |
| `snapshot` | 100 % (8/8) | 100 % (3/3) | 1 | 0.06 s |

e2e 가 살려둔 것: `watchdog-default-750` · `-1000` · `-100` · `linear-cap-700` · `event-log-64` ·
`ground-truth-on`. 스냅샷의 100 % 오탐은 고장이 아니라 목적이다 — 안전 범위 안의 무해한 변경
(`watchdog-default-350` · `event-log-1024` · `linear-cap-450`)도 멈춰 세워 사람이 계약 파일을
같이 고치게 만든다. **검출은 계약 검사가, 검토는 스냅샷이** 맡는다.

## 8. 간헐 실패 격리 — 지우지도, 무시하지도 않기

```bash
python3 experiments/quarantine.py --record --nights 14 --repeats 6   # 실제 밤을 돌려 기록(약 80 s)
python3 experiments/quarantine.py --replay                            # 같은 기록에 정책을 두 번
python3 experiments/quarantine.py --emit --repeats 6                  # 한 밤만 측정해 JSON 으로
```

timing 검사 2개(`50 Hz` · `100 Hz` p99 기상 지연 ≤ 0.2 ms)는 이 호스트에서 **태생적으로 간헐
실패**한다(측정 1회당 약 12 %, 선점 스파이크). 정책 없이 14밤을 돌리면 빨간불이 **9밤**이다.

격리 목록(`qa/quarantine.json`)은 검사를 지우지 않고 옮긴다. 여섯 규칙과 실측 결과:

| 규칙 | 값 | 이 시리즈에서 |
|---|---|---|
| ① 자동 격리 | 5밤 안에 2번 실패 | `timing::wake_p99_50hz` 가 5·9밤에 실패해 격리 등록 |
| ② 결정적 실패 | 격리 중이어도 한 밤 전부 실패면 회귀 | 11밤 `100 Hz` 6/6 → **빨간불 유지** |
| ③ 만료 | `review_by` 경과 | 6밤 만료(exit 4) → 7밤 사람이 갱신 |
| ④ 재승격 | 5연속 통과 | 이 시리즈에선 미발생(단위 테스트로 고정) |
| ⑤ 정원 | 4개 | 최대 2개 — 미달 |
| ⑥ 없는 검사 | 스위트에 없으면 정리 | `legacy::scan_frame_timing` 1밤에 retired |

결과: 같은 14밤에서 빨간불 **9 → 4밤**, 흡수한 실패 **7건(6밤)**, 회귀 은폐 **0건**(9밤 회귀와
11밤 승격은 그대로 빨간불), 목록 최대 2개. 남은 4밤은 첫 실패(1밤) · 만료(1밤) · 회귀 2밤이다.

## 9. 게이트 판정 통일 — 한 기준표, 한 판정 함수, 세 값

```bash
python3 experiments/gate.py --rule unified --mode pr        # 낮 PR 문 25런 (반증만 막음)
python3 experiments/gate.py --rule unified --mode nightly   # 밤 증명 문 338런 (증명만 통과)
python3 experiments/verdict_audit.py --record               # 실제 MuJoCo 시드 338개 기록(약 85 s)
python3 experiments/verdict_audit.py                        # 같은 기록의 판정 감사 → reports/verdict/audit.json
```

두 문(`regression` 25런 점추정 · `certification` 232런 Wilson bound)이 같은 네 임계값을 서로 다른
규칙·표본·어휘로 판정하고 있었다. `qa/gate_policy.json` 하나에 임계값·시드 블록·신뢰수준을 두고,
`experiments/gate_verdict.py` 의 `judge()` 가 **PROVEN / REFUTED / UNDECIDED** 세 값만 돌려준다.

| 세 값 | 뜻 | 낮 PR 문 (`unified/pr`) | 밤 증명 문 (`unified/nightly`) |
|---|---|---|---|
| PROVEN | 95 % 구간 전체가 기준 안쪽 | 통과 (드묾) | 초록 · CERTIFIED (exit 0) |
| UNDECIDED | 구간이 기준을 가로지름 | 통과 · **PROVISIONAL** (exit 0) | 빨강 · **UNPROVEN** (exit 2) |
| REFUTED | 95 % 구간 전체가 기준 밖 | 빨강 · BLOCKED (exit 1) | 빨강 · REFUTED (exit 1) |

네 검사를 모두 고정 시드 블록의 사건 비율 하나로 환원한다: 오탐(trip) ≤ 5 % · 감지(trip) ≥ 90 % ·
정지 반응 0.75 s 초과 위반율 ≤ 5 %(p95 ≤ 0.75 s) · 콜드스타트 1 cm 초과 위반 0건(증명은 위반율 상한 ≤ 5 %).
시드는 중첩이다 — 낮 10/5/5/5시드는 밤 96/96/73/73시드의 접두사다. 실측:

| 항목 | 실측 (2026-12-18, Linux x86_64 · 4 vCPU · CPython 3.12.16) |
|---|---|
| 낮 문 (`unified/pr`, 25런) | 4/4 UNDECIDED · **PROVISIONAL** · 6.4 s |
| 밤 문 (`unified/nightly`, 338런) | 0/96 PROVEN(0~3.8 %) · 95/96 PROVEN(94.3~99.8 %) · 0/73 PROVEN(0~5.0 %) × 2 · **CERTIFIED** · 84.6 s (기존 232런 61.1 s) |
| 시드 접두사 첫 PROVEN | 오탐 n=73 (+63런) · 감지 n=35 → 36(시드 2035) 미결 → 53 재증명 · 지연·콜드스타트 n=73 |
| 시드 창 스캔 | 감지 5시드 창 92개 중 기존 점추정 빨강 **5개**(시작 2031~2035) · 통일 반증 **0개** |
| 두 단계 이항 (p=95 % 감지) | 기존 낮 빨강 22.6 % → 통일 반증 2.3 % · 모순 3.4 % → 0.12 % |
| 두 단계 이항 (p=5 % 지연 위반) | 기존 낮 빨강 22.6 % → 2.3 % · 모순 9.4 % → 0 % |
| 두 단계 이항 (p=2 % 오탐) | 기존 낮 빨강 18.3 % → 1.6 % · 모순 0 % → 0 % |

밤에 점추정이던 지연·콜드스타트는 위반율 검사로 환원하자 0/20 상한 16.1 %로 미결 — 시드를 73으로
늘려 0/73(상한 5.0 %)에서 증명했다. 승격(`escalate_pr`)은 낮 문에서 점추정이 기준 밖이고 구간이 미결일
때만 접두 시드를 상한까지 늘린다(실제 창 2031~2035: 5시드 80.0 % → 10시드 90.0 %에서 점추정 복귀, 미결).
남은 숙제는 14편 야간 E2E 게이트·15편 격리 목록의 어휘를 세 값으로 옮기는 것(`map_legacy_outcome` 매핑만 둠).


## 10. 피지컬 AI QA의 3대 병목 — 데이터·실시간 판단·평가

```bash
python3 experiments/physical_ai/bottlenecks.py --json reports/physical-ai-day17/run.json   # 11 s
python3 experiments/physical_ai/gate.py --json reports/physical-ai-day17/run.json           # 16/16 GREEN
```

| 병목 | 무엇을 쟀나 | 실측 (2026-12-19, Linux x86_64 · 4 vCPU · CPython 3.12.16) |
|---|---|---|
| 데이터 | 실패 로그 20,000건(실패 610, 3.05 %)으로 시뮬레이터 간극을 되찾고(보정 전 오분류 551 → 0/1,800) 경계를 양쪽에서 덮은 칸(108칸) | 같은 1,200회 예산: 정상 무작위 7.4 % · 시뮬레이터만 3.7 % · 실패 로그 되감기 25.0 % · **Real-to-Sim 경계 재구성+결함 주입 79.6 %** (밴드 표본 1,080) |
| 실시간 판단 | 30 Hz 추론(평균 23.0 ms, p99 407.5 ms, p99.9 621.9 ms, 최대 649.1 ms · 스톨 2 %) + 0.4 % 오작동, 100 Hz 폐루프 20 s × 40시드 | 충돌: 리미터만 8/40 → 워치독 추가 1/40 → **TTC 캡+워치독 0/40** · TTC 위반 틱 1,310 → 83 → **0** · 감시 실행 p50 0.76 µs · p99 0.97 µs · 최대 47.2 µs |
| 평가 | 후보 4개 × 40시드: 이분법 오라클 vs 불변식+연속 여유(TTC·저크·토크·에너지) 결합 오라클 vs 16편 세 값 회귀 게이트 | 이분법 PASS 145/160 — 그중 120건(75.0 %)이 회귀. baseline PROVEN, risky는 이분법 40/40 PASS면서 결합 게이트 REFUTED(결합 여유 0.000) |

`risky`(이분법 100 % PASS·TTC 여유 0 %·저크 여유 3 %)가 이 실험의 요점이다. 이분법은
"충돌 없음·제때 정지"만 보고 통과시켰고, 결합 오라클만 그것을 REFUTED로 막았다.

## 11. 무선 FW QA #1~#5 — 레이어·순서·논스·저전력·로밍 아카이브

```bash
python3 experiments/wireless/wireless-layer-qa/gate.py             # 다섯 편 6종 게이트 매트릭스
python3 experiments/wireless/wireless-layer-qa/gate.py --day 3     # 한 편만
python3 -m pytest tests/unit/test_wireless_layer_qa.py -q          # 48 passed
```

`experiments/wireless/wireless-layer-qa/` 에 무선 FW QA #1~#5 원본 시뮬레이터를 모았다
(모듈 이름과 출력 경로만 리포에 맞게 정리, 원본 수치·모델은 그대로). 게이트 기준은 각 편의
6종 기준을 `gate.py` 에 모았고, 참조 변형(1편 baseline · 2편 B · 3~5편 D)만 6/6 이면 exit 0 이다.

| 편 | 모듈 | 핵심 | 게이트 (참조 외 변형) |
|---|---|---|---|
| 1 | `day1_layer_faults.py` | 4계층(PHY·MAC·Driver·SDK) 장애 — 앱 지표 3종은 PHY·MAC 열화에서 모두 통과, 계층 카운터만 어느 층인지 말한다 | baseline 6/6 · phy 5 · mac 5 · driver 3 · sdk 4 |
| 2 | `day2_disassoc_order.py` | Kr00k류 해제 순서 — 제로화 먼저면 0 키 프레임 9,347(67.5 %), 게이트→DMA→flush→제로화는 0 | A 2 · B 6 · C 2 · D 0 · E 3 |
| 3 | `day3_rekey_pn.py` | 재키잉 PN·replay — PN 리셋은 nonce 재사용·재생 수용·조용한 블랙아웃 중 하나로 드러난다 | A 2 · B 4 · C 1 · D 6 |
| 4 | `day4_power_save_gtk.py` | 저전력 복귀 GTK — 좀비 상태는 ping 100 %·ARP 1.7 %, 복구 방식은 1.2 s 재연결 vs 40 ms 재요청 | A 0 · B 4 · C 5 · D 6 |
| 5 | `day5_handover_beacon.py` | 핸드오버·Beacon Loss — 판단 파라미터(A·B·C) 0~1/6, 절차 변경 사전 스캔+FT(D)만 6/6 (미도착 49 ms) | A 1 · B 0 · C 0 · D 6 |

## 12. 시스템 식별·도메인 랜덤화·능동 탐색 — Real-to-Sim 간극과 실패 경계

```bash
python3 experiments/physical_ai/sysid_active.py --json reports/physical-ai-day18/run.json   # 10 s
python3 experiments/physical_ai/gate18.py --json reports/physical-ai-day18/run.json          # 21/21 GREEN
python3 -m pytest tests/unit/test_sysid_active.py -q                                         # 19 passed
```

| 갈래 | 무엇을 쟀나 | 실측 (2026-12-20, Linux x86_64 · 4 vCPU · CPython 3.12.16) |
|---|---|---|
| SysID | 1축 서보(g·u − β·v − μ·tanh(v/0.05)) 6 s·50 Hz·σ 3 mm 위치 궤적으로 (g, β, μ) 식별 — 실기 (1.8, 0.9, 0.35) vs 시뮬레이터 (2.25, 0.60, 0.18), 30시드 | RMS 오차: 무자극 36.9 % · 정상상태 1점 5.94 %(cond 2.4천만) · 느린 사인 1.00 % · ±1 스텝 0.369 %(cond 2.9만) · PRBS 0.746 % · **A-최적 설계 0.068 %(cond 27.7)** · CI95 커버리지 86.7~100 % · EKF 온라인 60틱 20.6 % → 120틱 3.44 % → 180틱 1.54 % → 300틱 1.07 % |
| 도메인 랜덤화 | SysID 사후분포로 DR 범위를 캘리브레이션해 CEM 제어기 학습 → 실기 운용 변화(마찰 0.65~1.35× · 페이로드 1.0~2.2× · 지연 0~4틱) 200 시나리오 | 실기 성공률: DR 없음 23.0 %(오버슈트 154) · 시뮬레이터 ±15 % 90.0 % · ±30 % 83.0 % · ±50 % 20.5 % · PRBS 보정 95.5 % · **A-최적 보정 95.5 %** (p90 정착 2.72 s vs ±15 % 2.92 s, 타임아웃 8~9) |
| 능동 탐색 | 17편 경계 (f,p,l)·108칸 앵커, 같은 300회 예산 | 균등 1.9 % · LHS 0.0 % · 실패 씨앗 이분법(능동) 12.0 % · 보정 안 된 시뮬레이터 가이드 0.0 % · **SysID 보정 시뮬레이터 가이드 95.4 %** (30회 13.9 → 60회 26.9 → 120회 53.7 → 180회 78.7 %). 잔차 스윕: ±0.005 94~96 % · ±0.01 92.6~95.4 % · ±0.015 63.9~66.7 % · ±0.02 4.6~10.2 % |

`sysid_active.py` 는 `bottlenecks.py`(17편)의 `real_margins`·`boundary_anchors`·`covered_anchors` 를 그대로 재사용한다 —
17편 M3 가 1,200회에 79.6 % 를 덮은 경계를, 18편은 SysID 보정 시뮬레이터를 사전분포로 삼아 300회에 95.4 % 덮는다.

## 13. 윌슨 CI 릴리스 게이트 — 확률적 실패 판정과 게이트 통과 기준

```bash
python3 experiments/wireless/day14/wilson_gate.py --json reports/wireless-day14/gate.json   # < 1 s
python3 experiments/wireless/day14/gate.py                                                  # 두 정책 6×6 매트릭스
python3 -m pytest tests/unit/test_wilson_gate.py -q                                         # 67 passed
```

| 무엇을 쟀나 | 실측 (2026-12-20, Linux x86_64 · 4 vCPU · CPython 3.12.16) |
|---|---|
| 윌슨 95 % 구간 | 0/5 상한 43.4 % · 1/5 하한 3.6 % · 5/5 하한 56.6 % · 0/20 16.1 % · 0/73 5.0 % · 0/189 2.0 % · 0/765 0.5 % · 0/1917 0.2 % |
| 0실패 증명 표본 수 n = z²(1−θ)/θ | θ 2 % → **189런(20.3분)** · 1 % → 381 · 0.5 % → 765(82.2분) · 0.2 % → 1917(3.43 h) · 5 % → 73. 기준 θ 2 %에서 z 90/95/99 % = 133 / 189 / 326 |
| 세 값 판정 + 분류 (θ 2.0 %, RED 하한 95 %, 계단 20→73→189→765→1917, 런 6.4447 s, 2000 빌드×시드 3) | 기존 5회 게이트 30/36 vs 윌슨 게이트 33/36. S0 p 0.1 % 30.4분 6/6 · S1 p 0.5 % 61.4분 6/6(기존 5/6 오탐 2.5 %) · S2 p 1.0 % 평균 1178런·126.5분 3/6(통과 93.7 %·오탐 2.0 %·예산 초과) · S3 p 10 % 5.0분 6/6(기존 GREEN 58 %) · S4 p 70 % 2.4분 6/6(기존 RED 오인 17.0 %) · S5 p 100 % 7.8분 6/6 |
| 결정적(RED) 증명 단가 | 0/73 실패 → 실패율 하한 95.0 % (50 %→4 · 80 %→16 · 90 %→35 · 99 %→381). p 2 %(임계값) 다중 열람 오탐 16.1 %, 고정 n=20에서 6.0 % |

## 14. 비선형(백래시·히스테리시스 마찰)·부분 관측 SysID + 보정 DR + 17편 안전 감시 닫힌 루프

```bash
python3 experiments/physical_ai/nonlinear_closed_loop.py --json reports/physical-ai-day19/run.json   # 24 s
python3 experiments/physical_ai/gate19.py --json reports/physical-ai-day19/run.json                 # 36/36 GREEN
python3 -m pytest tests/unit/test_nonlinear_closed_loop.py -q                                      # 22 passed
```

18편의 선형 1축 서보( g·u − β·v − μ·tanh(v/V0) ) 위에 **LuGre·Stribeck 히스테리시스 마찰**
(σ0·z + σ1·ż + σ2·v, ż = v − σ0|v|z / g(v), g(v) = μc + (μs − μc)e^(−(v/vs)²)) 과 **백래시 play 연산자**
(x = play(q, gap), 총 유격 16 mm)를 올렸다. 관측은 부하 위치만, 2틱(40 ms) 지연 + σ 3 mm 잡음.

| 갈래 | 무엇을 쟀나 | 실측 (2026-12-21, Linux x86_64 · 4 vCPU · CPython 3.12.16) |
|---|---|---|
| 비선형 SysID | 참 θ=(1.80, 0.90, 0.26, 0.46, 0.06, 0.008) · 30시드 · 지연 0~4틱 격자 탐색 | 선형(18편) 모델: 지연을 **4틱으로 오인**(30/30) · 적합 4.99 mm · 검증 롤아웃 **45.14 mm** · CI95 커버리지 **0 %**(모델 오차로 편향). 비선형: 지연 **2틱 정확**(30/30) · 적합 2.94 mm(잡음 바닥) · 롤아웃 **2.49 mm** · 파라미터 중앙오차 g 0.47 · β 1.31 · μc 2.89 · μs 1.74 · vs 7.13 · gap 2.38 % · CI95 76.7 % |
| 히스테리시스·백래시 | 정지→느린 램프→반전 자극 | 유실 운동(2·gap) **16.84 mm** · 마찰 루프 면적 ∮F·dv 0.0130 · 루프 폭 0.138 m/s² · 브레이크어웨이 봉우리 0.387 m/s²(> μc 0.26) |
| 온라인 추정 | 11상태 [q, v, z, x_{t−1}, x_{t−2}, g, β, μc, μs, vs, gap] EKF·UKF — 지연 측정 | EKF 30.2 → 17.5 → 13.9 → **12.86 %**(60/120/180/300틱) · UKF 27.3 → 19.7 → 14.8 → **12.73 %** · 위치 RMSE 1.34 / 1.69 mm · 온라인은 배치(5.1 %)보다 느리다(브레이크어웨이가 초반에 지나간다) |
| 보정 DR 제어기 | 0 → 0.5 m · 3.0 s · ±5 mm 정착 · 오버슈트 +15 mm 한도 · 실기 변화(마찰 0.65~1.35× · 질량 1.0~2.2× · 지연 0~4틱 · 유격 마모 0.8~1.6×) 200 시나리오 · 정책 4개(kp, kd, ki, 마찰 FF) CEM 26×40 | DR 없음(18편 노미널) **5.0 %**(오버슈트 190) · 시뮬 ±15 % DR 59.5 % · 선형 SysID 보정 DR **67.0 %** · **비선형 SysID 보정 DR 92.0 %**(오버슈트 0 · 타임아웃 16 · 최악 0.5134 m · p90 2.76 s) |
| 17편 안전 감시 닫힌 루프 | 리미터(v_cap 1.25) · 정지경계 가드(a_brake 0.95 · 지연 5틱 · 경계 0.512 m) · 워치독(150 ms 폴백) · 글리치 0.4 % · 측정 스톨 150~650 ms (119틱 글리치·2,927틱 스톨·워치독 157회) | 비선형 보정 DL: 감시 없음 73.0 % 성공·**9.0 % 위반**(최악 0.5949) → 감시 **65.0 %·1.5 % 위반**(최악 0.5282, 위반 −7.5 %p, 성공 −8 %p). 선형 보정: 55.5 %·38.5 % → 70.0 %·9.0 %. 보정 안 됨: 4.0 %·95.0 % → 69.5 %·11.5 %. 속도 상한 초과 0틱(최대 0.811 m/s) |

`nonlinear_closed_loop.py` 는 `sysid_active.py`(18편)의 `simulate`·`THETA_SIM`·`DT`·`N_BENCH`·`X_SIGMA`/`V0` 와
`bottlenecks.py`(17편)의 `CERT_V_CAP`·`JERK_LIMIT`·`WATCHDOG_MS`·`A_BRAKE`·`GLITCH_P`·스톨 창(150~650 ms)을 그대로 재사용한다.

## 15. 안전 감시 포함 DR 재학습 · 파라미터 드리프트 온라인 감지·자동 재보정 (로봇 QA #20)

```bash
python3 experiments/physical_ai/guard_aware_drift.py --json reports/physical-ai-day20/run.json   # 168 s
python3 experiments/physical_ai/gate20.py --json reports/physical-ai-day20/run.json              # 40/40 GREEN
python3 -m pytest tests/unit/test_guard_aware_drift.py -q                                        # 13 passed
```

19편은 17편 안전 감시를 켜면 성공률이 73.0 % → 65.0 %(−8 %p)로 떨어졌고(위반 9.0 % → 1.5 %),
운용 중 유격 마모·마찰 증가·제어 지연 같은 파라미터 드리프트는 다루지 않았다.
20편은 커미셔닝 사후분포(19편 시드 0: θ̂ = (1.8098, 0.9471, 0.2470, 0.4556, 0.0665, 8.08 mm), 지연 2틱, RMS 3.141 mm)를 그대로 이어받아
**감시를 학습 루프 안에 넣어 DR을 다시 학습**하고, **패리티 잔차 EWMA·CUSUM + 11상태 EKF로 드리프트를 감지해 자동 재보정**하는 파이프라인을 닫는다.

| 갈래 | 무엇을 쟀나 | 실측 (2026-12-21, Linux x86_64 · 4 vCPU · CPython 3.12.16 · numpy 2.5.4) |
|---|---|---|
| 감시 포함 DR | 17편 감시(리미터 v_cap 1.25 · 정지경계 가드 · 워치독 150 ms) + 글리치 0.400 %/틱·스톨 150~650 ms를 넣고 CEM(학습 시나리오 32 × 고장 스트림 2 = 64 에피소드, 30세대 × 44개체, 상위 9) 재학습 · 배포 200 시나리오 | 19편 DR: 감시 없음 **73.0 %**·9.0 %·0.5949 m(정착 2.26 s) → 17편 감시 **65.0 %**·1.5 %·0.5281 m(2.56 s). 감시 포함 DR: 감시 없음 18.5 %·65.5 %·0.6015 m → 감시 **74.0 %**·1.0 %·0.5174 m(2.32 s) · 정책 (kp, kd, ki, ff) = (4.43, 2.5408, 0.7407, 0.0529) · 워치독 157회 · 폴백 2,115틱 · 가드 제동 3,882틱 (글리치 119·스톨 2,927틱) |
| 파라미터 드리프트 | 감시 포함 DR + 17편 감시에 유격 마모 1.2~1.6× · 마찰 1.25~1.5× · 지연 +1·+2틱 · 합계 · 배포 200 시나리오 | nominal 74.0 %·1.0 %·0.5174 m · 마모 1.2/1.4/1.6× 74.0/74.5/74.5 %·1.5/2.0/2.0 %·**0.5454/0.5766/0.5599 m** · 마찰 1.25× 67.0 %·0.0 %·0.5124 m · 마찰 1.5× **43.0 %**·0.0 %·0.5104 m · 지연 +1틱 66.0 %·1.5 %·0.5702 m · 지연 +2틱 62.0 %·**6.5 %**·0.5376 m · 마모 1.6×+마찰 1.5× **40.5 %**·0.5 %·0.5447 m · 합계 **41.0 %**·1.0 %·0.5591 m |
| 온라인 감지 | 패리티 잔차 r = y − x̂(t−2), z = \|r\|/3 mm, EWMA(λ 0.1·문턱 1.9) · CUSUM(k 1.0·문턱 30) · EKF 파라미터 상대변화 10 % · 정상 60 에피소드(36,000틱), 드리프트 2주기(틱 150) 시작 · 잔차 재생 지연 오프셋 탐색 e ∈ {0,1,2} | 정상 오탐 **0** — 최대 EWMA 1.596(중앙 1.243) · CUSUM 18.38(5.54) · EKF 7.29 %(3.21 %). 감지율 EWMA·CUSUM 네 조건 **100 %** · 중앙 지연 EWMA 마모 39/마찰 28/지연 20/합계 20틱, CUSUM 49/33/26/25.5틱(p90 EWMA 97/34/34/24). EKF 100 %는 마찰(μc **+23.2 %**, 60틱)과 합계(+22.8 %, 63틱)뿐, 마모 25 %(gap +6.0 %)·지연 26.7 %(최대 6.6 %). 지연 오프셋 탐색 4조건 **10/10** |
| 자동 재보정 | 감지 뒤 SysID 리트리거(벤치 6 s·50 Hz 3회 평균) → 지연 오프셋 → 새 사후분포 LHS 32 시나리오 → 감시 포함 CEM 재학습 → 감시 재무장 · 같은 드리프트 배포 200 시나리오 전/후 | SysID 오차: 마모 gap 1.97 % · 마찰 μc 1.52 %·μs 5.00 % · 합계 gap 0.79 %·μc 0.30 % · 센서 지연 2틱 유지(4/4) · e_hat = (0, 0, 1, 0). 전 → 후 성공률·위반율: 마모 74.5 %·2.0 % → **77.0 %**·1.5 % · 마찰 43.0 %·0.0 % → **67.0 %**(+24.0 %p)·3.5 % · 합계 40.5 %·0.5 % → **68.5 %**(+28.0 %p)·3.5 % · 지연+1틱(감시 여유 5→6틱) 66.0 %·1.5 % → 66.0 %·2.5 %. 네 조건 평균 **56.0 → 69.6 %(+13.6 %p)** · 최악 위치 0.5253~0.5716 m |

`guard_aware_drift.py` 는 `nonlinear_closed_loop.py`(19편)의 비선형 플랜트·`deploy_scenario_nl`·`deployment_scenarios`·
`MonitorConfig`·`simulate_episode` 와 `bottlenecks.py`(17편)의 안전 감시 상수를 그대로 재사용한다.
게이트 `gate20.py` 는 감시 포함 DR 10 · 드리프트 8 · 감지 10 · 재보정 12 = **40/40 GREEN** 이고,
잔차 플랜트·감지 실험은 모두 고정 시드의 결정론적 시뮬레이터다(실기 측정값 없음).

## 16. 순차 검정·다중 열람 보정 — 윌슨 게이트 확장 (무선 FW QA #16)

```bash
python3 experiments/wireless/day16/sequential_gate.py --json reports/wireless-day16/run.json   # ~0.2 s
python3 experiments/wireless/day16/gate.py --json reports/wireless-day16/gate.json \
    --txt reports/wireless-day16/gate-run.txt                                                 # 6방법 × 8기준
python3 -m pytest tests/unit/test_sequential_gate.py -q                                       # 11 passed
```

14편 윌슨 게이트는 고정 189런 단일 열람이었다(θ=2.0 % 0실패 증명 20.3분). CI는 배치마다 들여다보고
결론이 났으면 거기서 멈추고 싶어 하는데, 같은 95 % 구간을 다시 볼 때마다 제1종 오류 α가 오른다.
16편은 같은 배치 8개(`10·20·40·80·120·189·380·765` = 1.1~82.2분, 1런 6.4447초)에서 여섯 판정 규칙을
**정확 이항 DP**(몬테카를로 없음)로 채점한다 — FIXED(고정 189 단일 열람) · NAIVE(무보정 열람) ·
OBF/Pocock(Lan-DeMets alpha spending 정확 이항 경계) · SPRT(Wald, H0 0.5 % vs H1 2.0 %, α=β=1 %) ·
ALWAYS(Beta-mixture e-value, E ≥ 1/α=40, Ville).

| 갈래 | 무엇을 쟀나 | 실측 (2026-12-21, Linux x86_64 · 4 vCPU · CPython 3.12.16 · numpy 2.5.4) |
|---|---|---|
| 무보정 열람 | 같은 95 % 윌슨 CI를 배치마다(최대 매 런) 다시 볼 때 경계 p=2.0 % 오탐 | 1회 3.7 % → 배치 6회 11.8 % → 배치 8회 15.6 % → 매 런 27.0 % · 정상 p=0.5 % 차단도 매 런 4.4 % · 거짓 PROVEN 189런 창 2.2 % → 8배치 4.3 % |
| OBF alpha spending | t=n/765 정보 비율 위 Lan-DeMets OBF 곡선, H0 이항 합성곱 정수 경계 `lo=[-1,…,-1,0,7]` · `hi=[10,12,16,15,14,14,17,24]` | 경계 오탐 **2.3 %**·거짓 증명 1.5 % · 정상 0.1/0.5 % PROVEN 100.0/95.9 % · 불량 5/10/70/100 % REFUTED 99.5/100/100/100 % · 평균 **380.3런·40.8분**(고정 765 대비 50.3 % 절감) |
| Pocock alpha spending | 같은 곡선의 Pocock 판 `lo=[-1,…,-1,1,7]` · `hi=[4,4,5,7,8,10,16,25]` | 경계 오탐 **2.1 %**·거짓 증명 1.7 % · 정상 100.0/96.0 % · 불량 99.3/100/100/100 % · 평균 **312.7런·33.6분**(59.1 % 절감) |
| Wald SPRT | H0 p=0.5 % vs H1 p=2.0 %, α=β=1 % (로그 경계 ±4.595, LLR 기울기 log 4) | 불량 5/10/70/100 % REFUTED 100/100/100/100 %(133.8/57.9/10.1/10.0런) · 정상 0.5 % PROVEN 81.4 % · 그러나 경계 p=2.0 %가 H1이라 **84.8 %를 REFUTED**(α 기준 위반) |
| always-valid e-value | Beta(1/2,1/2)를 θ 양쪽으로 자른 mSPRT, E ≥ 40 (Ville) | 경계 오탐 0.2 %·거짓 증명 0.4 % · 매 런 189회 열람에도 경계 REFUTED **2.50 %**(Ville 상한에 딱) · 정상 0.5 % PROVEN 70.7 %·불량 5 % REFUTED 84.2 % — 느리다 |
| 릴리스 게이트 | 6방법 × 8기준(α block ≤2.5 · α prove ≤2.5 · false block ≤1 · false pass ≤1 · decision ≥95 · undecided ≤5 · budget ≤120분 · savings ≥25 %) | **38/48칸 통과 · OBF·Pocock 8/8 GREEN** (참고: 고정 765 단일 열람 6/8 — 경계 오탐 3.8 %, 절감 0 %) · 189런 창 6배치에서는 OBF/Pocock 경계 오탐 1.5/2.2 %(무보정 11.8 %, 고정 3.7 %), 정상 0.5 % PROVEN 38.8 %(고정과 동일), 5 % 검출 61.1/63.5 %(고정 73.3 %) |

`gate.py` 는 6방법 × 8기준을 채점해 OBF·Pocock 8/8 GREEN 이면 종료 코드 0, 아니면 1을 낸다.
`sequential_gate.py` 는 14편 `wilson_gate.py` 의 `wilson`·윌슨 95 % 구간과 13편 벤치 런 6.4447초를 그대로 이어받는다.

## 17. 제약 조건부 재보정(라그랑주 위반 예산) · 지연 드리프트 보상 (로봇 QA #21)

```bash
python3 experiments/physical_ai/constrained_recal.py --json reports/physical-ai-day21/run.json   # 94 s
python3 experiments/physical_ai/gate21.py --json reports/physical-ai-day21/run.json              # 43/43 GREEN
python3 -m pytest tests/unit/test_constrained_recal.py -q                                       # 10 passed
```

20편은 감시 포함 DR 재학습 · 드리프트 온라인 감지 · 자동 재보정까지 닫았지만 두 가지가 남았다.
재보정 뒤 위반율(>0.515 m)이 0.0~2.0 % → 1.5~3.5 %로 올라갔고(재보정 점수에 위반율 제약이 없었다),
지연 +1틱 드리프트는 감시 지연 여유만 5→6틱 늘렸을 뿐 성공률이 66.0 % 그대로였다.
21편은 **A. 위반율 예산 1.0 % 를 쌍대 변수(라그랑주 승수 λ)로 거는 제약 CEM 재보정**과
**B. 관측 지연 예측 지평 보상 · 대기명령 열(queue-aware) 정지경계 가드 · 가드 여유 자동 튜닝**을 더한다.

| 갈래 | 무엇을 쟀나 | 실측 (2026-12-21, Linux x86_64 · 4 vCPU · CPython 3.12.16 · numpy 2.5.4) |
|---|---|---|
| 제약 CEM | 후보마다 학습 에피소드 64개(32 LHS × 고장 스트림 2벌)의 위반율 v(p)를 세어 J(p;λ) = perf(p) − λ·max(0, v(p) − 1.0 %), λ ← max(0, λ + η(v_elite − B)) · 30세대 × 44개체 · 시드 7 · 마모 1.6× · 마찰 1.5× · 복합 | 학습 위반율 세 조건 모두 **0/64 = 0.0 %**(feasible) · λ 9세대까지 활성 · 정책 (kp, kd, ki, ff): 마모 (4.6259, 2.5852, 0.7381, 0.0415) · 마찰 (4.2908, 2.6179, 0.9721, 0.07) · 복합 (4.4094, 2.7068, 0.9146, 0.121) |
| 제약 재보정 결과 | 같은 드리프트 배포 200 시나리오, 20편 after 와 비교 | 마모 1.6×: 성공 77.0 → **75.0 %** · 위반 **1.5 → 1.0 %** · 최악 0.5631 m · 마찰 1.5×: 67.0 → **67.0 %** · 위반 **3.5 → 1.0 %** · 최악 0.5200 m · 복합: 68.5 → **68.5 %** · 위반 3.5 → 3.5 %(200표본) · **1000표본 3.9 → 2.6 %** · 최악 0.5698 m. 세 조건 평균 위반율 **2.83 → 1.83 %**, 평균 성공률 70.83 → 70.17 %(−0.67 %p) |
| 1000표본 · 8벌 스트림 절제 | 배포 1000 시나리오 · 복합 드리프트를 고장 스트림 8벌(256 에피소드, 20세대 × 40)로 학습 | 1000표본 세 조건 평균 위반율 20편 after 2.77 → **1.90 %** · 성공률 70.93 → 68.60 %(−2.33 %p) · 8벌 스트림: 학습 위반 1/256 = 0.39 % · 배포 성공 64.5 % · 위반 1.0 % |
| 지연 오프셋 · SysID | 잔차 재생 지연 오프셋 탐색에 지연 +2틱 추가(5조건 × 10회) · SysID 재식별 오차 | 마모·마찰·복합 e=0 10/10 · 지연 +1 e=1 10/10 · **지연 +2 e=2 10/10** · gap 1.97/0.88/0.79/0.18 % · μc 1.52/0.30/1.43 % · μs 5.00/4.26 % · 센서 지연 2틱 유지 |
| 지연 드리프트 보상 | before → 20편 방식(지연 여유만) → +예측 지평 보상(lead = 2 + e_hat틱) → +대기명령 가드(대기 명령 열 H = 5 + e_hat 틱 전개) → +가드 여유 자동 튜닝(guard_frac ∈ {0.8, 0.7, 0.6}) | 지연 +1틱: 66.0 %·1.5 % → 66.0 %·2.5 % → 66.0 %·3.0 % → 73.0 %·1.5 % → **70.0 %·1.0 %**(gf 0.6) · 지연 +2틱: 62.0 %·6.5 % → 57.0 %·6.0 % → 54.5 %·5.5 % → 63.0 %·3.5 % → **63.0 %·3.5 %**(gf 0.8) · 두 조건 평균 성공 61.5 → 66.5 %(+5.0 %p) · 위반 4.25 → 2.25 %(−2.0 %p) · 대기명령 가드 제동 개입 3483 < 4168 · 3553 < 4527틱(20편 가드보다 적게 개입하고 더 안전) |

`constrained_recal.py` 는 `guard_aware_drift.py`(20편)의 탐색·재보정·감시 헬퍼와 `nonlinear_closed_loop.py`(19편)를 그대로 재사용하고,
20편 기록값은 `reports/physical-ai-day20/run.json` 에서 읽는다(없으면 20편 스크립트를 먼저 돌린다).
게이트 `gate21.py` 는 baseline 9 · delay_sysid 7 · constrained 15 · delay_comp 12 = **43/43 GREEN** 이고,
모든 실측은 고정 시드의 결정론적 시뮬레이터다(실기 측정값 없음).

## 18. 다중 지표 × 순차 검정 — Bonferroni·Holm·BH(FDR) × OBF/Pocock (무선 FW QA #17)

```bash
python3 experiments/wireless/day17/multi_sequential_gate.py --json reports/wireless-day17/run.json   # ~24 s
python3 experiments/wireless/day17/gate.py --from-json reports/wireless-day17/run.json \
    --json reports/wireless-day17/gate.json --txt reports/wireless-day17/gate-run.txt               # 5규칙 × 8기준
python3 -m pytest tests/unit/test_multi_sequential_gate.py -q                                       # 10 passed (< 1 s)
```

16편은 지표 하나(런당 실패율)를 배치 8개로 나눠 보며 OBF·Pocock alpha spending 으로 α를 묶었다.
실제 무선 FW 릴리스 게이트는 지표 M=6~12개(CRC 오류율·지터·드롭률·재전송률·전원 복귀 실패·로그 손실·HIL 유출·힙 누수·OTA 롤백·키 교환·상태 전이 이탈·응답 타임아웃)를 동시에 보고,
그중 하나라도 θ=2.0 %를 넘으면 빌드를 막는다. 17편은 이 **다중 지표 × 순차 검정**에서 FWER 이 얼마나 터지는지 세고,
**Bonferroni · Holm step-down · Benjamini-Hochberg(FDR)** 세 보정을 16편의 **OBF·Pocock alpha spending** 위에 얹어
정확 이항 정수 경계로 비교한다. M 스윕 1·4·6·8·12 × 상관 ρ=0/0.5(공통 충격) × 6 시나리오(S0 정상 0.5 % · S1 경계 2.0 % ·
S2 1개 5 % · S3 1개 10 % · S4 3개 5 % · S5 3개 10 %) × 규칙 8개(5주 + 보조 3 = 보정 3 × 소비 함수 2 격자),
60,000회 고정 시드 몬테카를로(20261221부터).

| 갈래 | 무엇을 쟀나 | 실측 (2026-12-21, Linux x86_64 · 4 vCPU · CPython 3.12.16 · numpy 2.5.4) |
|---|---|---|
| FWER 폭발 | 경계 빌드(S1, 전 지표 2.0 %, ρ=0) M=1→12 · SINGLE(단일 열람 765) vs 무보정(배치 8회) | SINGLE 2.3 → 8.7 → 12.7 → 16.7 → **23.8 %** · 무보정 7.6 → 27.1 → 37.9 → 47.1 → **61.5 %** (정확 DP 검산 1−(1−q)^M: q 2.259 % → 23.98 %, q 7.654 % → 61.54 %) · ρ=0.5: SINGLE 14.7 % · 무보정 40.0 % · 정상 빌드(S0 0.5 %) 차단 무보정 1.5 %(ρ=0)·1.1 %(ρ=0.5) |
| 보정 3규칙 | BONF_OBF · HOLM_OBF · BH_POCOCK, M=1~12 × ρ=0/0.5 | 경계 FWER BONF·HOLM **1.3~2.4 %** · BH×Pocock **1.8~2.4 %** · 정상 0.0 % · 부분 불량(S2~S5) FWER·FDR 0.0 % · 1개 5 % 검출력 최소 96.6/96.6/95.4 % · 3개 5 % 복합 검출력 99.6~99.8 % · 6 시나리오 평균 런 절감(M=12, 최악 ρ) 27.8/27.8/44.8 % (ρ=0: 29.5/29.5/46.2 %) |
| 경계 (M=12, 765런) | 레벨 L 의 소비 곡선 위 H0(p=θ) 정확 이항 정수 경계 hi(L) | 무보정 k≥24 · OBF α/12 **k≥28** `[10,12,16,20,21,20,22,28]` · OBF α k≥24(`[10,12,16,15,14,14,17,24]`) · Pocock α/12 **k≥29** `[4,5,7,8,10,13,18,29]` · Pocock α k≥25(`[4,4,5,7,8,10,16,25]`) · Bonferroni α/12 exact_cross 0.203 % → FWER 상한 2.41 % · Holm×OBF 는 이산 경계 때문에 Bonferroni×OBF 와 전 셀 동일 · p-값을 Pocock 예산과 직접 비교하면 3.31 % 초과 → 정수 경계(2.15 %) |
| 3×2 격자 (M=12, ρ=0) | 보정 3 × 소비 함수 2: 경계 FWER / 1개 5 % 검출 / 3개 5 % 기각 / 절감 | BONF×OBF 2.4 / 96.9 / 64.0 / 29.5 · BONF×Pocock 2.4 / 95.6 / 50.8 / 46.1 · HOLM×Pocock 2.4 / 95.6 / 50.9 / 46.1 · BH×OBF 2.4 / 96.9 / 69.4 / 29.7 · BH×Pocock 2.4 / 95.6 / 55.2 / 46.2 |
| 검출력 · 상관 스윕 | M=12 1개 불량 p_bad 3/4/5/10 % (ρ=0) · ρ=0→0.9 | 검출력 SINGLE 44.1/91.0/99.5/100 · 무보정 51.8/91.6/98.4/99.1 · BONF·HOLM 16.6/71.0/96.8/100 · BH×Pocock 13.6/65.6/95.5/100 · S1 FWER ρ 0→0.9: SINGLE 23.8→6.5 · 무보정 61.5→20.0 · BONF·HOLM 2.5→0.7 · BH×Pocock 2.5→1.5 · S4 기각률 BONF·HOLM 64.0→87.4 · BH×Pocock 55.2→86.5 |
| 릴리스 게이트 | 5규칙 × 8기준(α edge ≤2.5 · α norm ≤1 · α partial ≤2.5 · FDR ≤2.5 · power 5 % ≥95 · power 3× ≥95 · budget ≤75분 · savings ≥25 %) | **40칸 중 35칸 통과 · BONF_OBF·HOLM_OBF·BH_POCOCK 8/8 GREEN**(보조 3규칙도 8/8) · SINGLE 5/8(경계 23.8 %·budget 82.2분·savings 0 %) · 무보정 6/8(경계 61.5 %·정상 차단 1.5 %) |

`gate.py` 는 5규칙 × 8기준을 채점해 추천 3규칙(BONF_OBF·HOLM_OBF·BH_POCOCK)이 8/8 GREEN 이면 종료 코드 0, 아니면 1을 낸다.
`multi_sequential_gate.py` 는 16편 `sequential_gate.py` 의 배치 8개·기준 θ·한쪽 α·벤치 런 6.4447초를 그대로 이어받고,
경계·검산은 정확 이항 DP, 판정 확률은 고정 시드 몬테카를로 모형 계산이다(실기 측정값 없음).

## 19. Embodied Reasoning 교차 검증 · 단측 상단 신뢰한도 chance constraint (로봇 QA #22)

```bash
python3 experiments/physical_ai/er_oracle_gate.py --json reports/physical-ai-day22/run.json          # 4.5 s (30,000 에피소드)
python3 experiments/physical_ai/gate22.py --json reports/physical-ai-day22/run.json \
    --out reports/physical-ai-day22/gate.json > reports/physical-ai-day22/gate-run.txt              # 41/41 GREEN
python3 -m pytest tests/unit/test_er_oracle_gate.py -q                                              # 18 passed
```

21편의 "위반율 1.0 % 예산"은 학습 64 에피소드에서 0건이라는 **점추정**이었다. "위반율 ≤ 1.0 %" 를
**신뢰**로 말하려면 표본이 얼마나 있어야 하는가 — 0/64 의 단측 95 % Clopper-Pearson 상단한도는
**4.573 %** 다. 8벌 스트림 절제의 0/256 도 1.163 % 로 아직 1.0 % 를 넘는다. 이 편은 박스 안착 시뮬레이터와
VLM 판단기 모사로 **판단기 단독 · 결정론적 제약 오라클 단독 · 교차 검증(AND)** 을 비교하고, 표본에서
위반율 상한을 말하는 **chance constraint 게이트**를 세운다.

| 갈래 | 무엇을 쟀나 | 실측 (2026-12-22, Linux x86_64 · 4 vCPU · CPython 3.12.16 · numpy 2.5.4) |
|---|---|---|
| 안착 시뮬레이터 | 1축 슬롯 박스 안착 + 손 뗌, 2.6 s(260틱 · 10 ms) · 위치 4 mm · 자세 3° · 접촉 2.0 N/0.8 N 디바운스 3틱 · 그리퍼 30 mm · 손 여유 30 mm · 정지 창 5틱(속도 0.02 m/s) · 측정 잡음(위치 0.5 mm·자세 0.25°·힘 0.12 N·속도 0.003 m/s) · 글리치/스톨 · 6 시나리오 × 5000 = 30,000 에피소드(고정 시드) | 참 위반율 S0 명목 2.80 % · S1 위치 경계 11.62 % · S2 저마찰 미끄럼 32.12 % · S3 손 뗌·안착 불량 27.74 % · S4 카메라 가림 10.96 % · S5 복합 31.62 % · 위반 모드 6종(offset 3,378 · yaw 476 · jam 405 · no_release 1,533 · still_sliding 447 · wrong_item 528) |
| 세 판정의 채택 위반율 P(참 위반 \| 통과) | 판단기 단독(Embodied Reasoning 모사) · 오라클 단독(제약 5개) · 교차 검증(둘 다 통과) | 판단기 단독 S0 0.74 · S1 7.78 · S2 20.74 · S3 11.69 · S4 9.25 · S5 21.46 % · 오라클 단독 0.86 / 1.46 / 1.34 / 3.25 / 1.49 / 4.05 % · 교차 검증 **0.04 / 0.73 / 0.67 / 1.18 / 1.08 / 1.89 %** (S0~S2 ≤ 1.0 % < S3~S5) |
| 어디서 새는가 | 모드별 탐지율(6 시나리오 합산) · 가림 효과 | offset: 판단기 44.61 % vs 오라클 97.39 % · still_sliding: 19.02 vs 100 % · wrong_item: 오라클 25.0 % vs 판단기 67.05 % · 카메라 가림(S4) 판단기 거짓 성공 77.19 %(S1 61.62 %) — "안 보이니 완료" 낙관 편향 0.90 · 교차 검증 거짓 거부 3.31~7.50 % |
| 단측 상단한도 (Clopper-Pearson · Wilson) | U_CP(k,n,α): P(Bin(n,p) ≤ k) = α · n_min(k=0) · 정확 이항 커버리지 | 0건 상단한도 64 → 4.573 % · 256 → 1.1634 % · 298 → 1.0002 % · **299 → 0.9969 %** · n_min(0건·1.0 %) CP 230/299/459 (90/95/99 %) · Wilson 163/268/536 (95 % 에서 모자라게, 99 % 에서 과하게) · 커버리지 최소 CP 299 **95.003 %** vs Wilson 268 **93.594 %** · 관측 k=0..6 n_min CP 299·473·628·773·913·1049·1182 · n=299 상단한도 k=0..5 0.9969/1.5767/2.0905/2.5726/3.0351/3.4837 % |
| 감사 표본 게이트 | 규칙별 예산 p=1.0 % 에서 통과 확률 α · 조기 중단 기대 감사 건수 · 전체 표본(5000) CP 상단한도 | NAIVE_100(0/100) α **36.603 %** · WILSON_268 6.764 % · **CP_299 4.954 %** · CP_473(k≤1) 4.98 % · 조기 중단 기대 감사 CP_299 p=0 → 299 · 1 % → 95.0 · 2 % → 49.9 건 · 판단기 위임 시 첫 위반까지 S1~S5 12.85/4.82/8.55/10.81/4.66 건 · 교차 검증 299 청정 확률 S0 88.73 % → S3 2.87 % → S5 0.33 % · 전체 표본 CP 상단한도 교차 검증 S0~S2 통과(0.134·0.983·0.959 %) · S3~S5 불합격(1.523·1.384·2.328 %), 판단기 단독은 S0(0.977 %)만, 오라클 단독은 전부 불합격 |
| 가드밴드 | 오라클 임계값을 g 배로 조임(1.00→0.80) — 거짓 통과 vs 거짓 거부 | pooled false pass 8.28 → 7.10 → 6.74 → 6.64 → 6.52 % · false reject 0.53 → 1.18 → 2.28 → 3.44 → 4.91 % · 교차 검증 채택 위반 0.88 → 0.56 % (g=0.90) · 조여도 wrong_item 몫(≈6.5 %)은 남는다 — 오라클 제약 목록에 없는 실패는 오라클이 영원히 못 본다 |

`er_oracle_gate.py` 의 시뮬레이터·판단기는 모두 고정 시드의 결정론적 모형이고(실기 측정값 없음),
신뢰한도·커버리지·통과 확률·기대 감사 건수는 전부 **정확 이항 합**이다(몬테카를로 없음).
`gate22.py` 는 simulator 7 · cross_check 11 · confidence_bounds 9 · audit_gate 10 · guard_band 4 = **41/41 GREEN** 이다.

## 20. 비정상·비독립 HIL 스트림 — 드리프트·버스트·펌웨어 릴리즈 회귀에서의 보정 다중지표 순차 게이트 (무선 FW QA #18)

```bash
python3 experiments/wireless/day18/nonstationary_gate.py --json reports/wireless-day18/run.json   # 12 s (50,000회/설정)
python3 experiments/wireless/day18/gate.py --from-json reports/wireless-day18/run.json \
    --json reports/wireless-day18/gate.json --txt reports/wireless-day18/gate-run.txt              # 17/40 · 0/5 GREEN
python3 experiments/wireless/day18/gate.py --from-json reports/wireless-day18/run.json --method BH_POCOCK
python3 -m pytest tests/unit/test_nonstationary_gate.py -q                                        # 10 passed
```

17편은 지표 M=12개를 배치 8개(10·20·40·80·120·189·380·765런)로 나눠 보며 Bonferroni·Holm·BH(FDR) 보정을
OBF·Pocock alpha spending 위에 얹었지만, **각 런이 같은 실패율 p 로 독립(i.i.d.)** 이라는 가정 위에 있었다.
18편은 그 다섯 규칙(SINGLE·NAIVE·BONF_OBF·HOLM_OBF·BH_POCOCK)을 세 가족의 비정상·비독립 합성 스트림에 그대로 적용한다.
① 드리프트 — 열람 구간 8개의 AR(1)(φ=0.7) 잠재 상태로 `p_i = clip(p·exp(σ z_i − σ²/2), 0, 1)`(평균 p 유지).
② 버스트 — 구간마다 시작 E~Poisson(λ·d/100) · 길이 Geom(평균 L=12런) · 버스트 중 실패율 0.35, 평균 실패율 `p_base(1−f)+0.35f` (f=1−exp(−λL/100)).
③ 점진 회귀 — 불량 지표 실패율이 `p(t)=p_start+(p_end−p_start)·t` 로 오른다.
9개 릴리스 회귀 시나리오 × 50,000회(고정 시드 20261222)이며, 경계·기각 마스크는 17편의 정확 이항 DP를 그대로 재사용한다(실기 측정값 없음).

| 갈래 | 무엇을 쟀나 | 실측 (2026-12-22, Linux x86_64 · 4 vCPU · CPython 3.12.16 · numpy 2.5.4) |
|---|---|---|
| 드리프트 스윕 | 경계 빌드(전 지표 2.0 %)에 σ=0→0.60 · 과대산포 = Var(K)/이항분산 | 분산비 ×1.00 → 1.10 → 1.24 → 1.43 → 1.98 → 3.29 → 5.34 · BONF·HOLM FWER **2.5 → 3.8 → 6.7 → 11.1 → 25.9 → 50.9 → 67.4 %** · BH×Pocock 2.4 → 3.5 → 5.7 → 9.5 → 23.4 → 49.5 → 68.2 % · SINGLE 24.3 → 85.5 % · NAIVE 61.6 → 95.1 % |
| 버스트 스윕 | 기준 1.5 % 빌드에 λ=0→0.45 (평균 1.50→3.26 %) — 괄호는 같은 평균의 i.i.d. 참조 | λ=0.05(평균 1.70 %, 분산비 ×1.84): BONF·HOLM **16.9 %**(i.i.d. 0.2 %) · BH×Pocock **30.3 %**(0.4 %) · λ=0.10(1.90 %, ×2.51): 37.8 %(1.2 %) / 55.2 %(1.4 %) · λ=0.20(2.29 %, ×3.51): 74.4 %(13.7 %) / 85.5 %(11.5 %) · λ=0.45(3.26 %, ×4.98): 99.5 %(98.3 %) / 99.8 %(97.4 %) · SINGLE λ=0.05 34.0 %(4.2 %) |
| 정상 빌드 오탐 (G0~G3) | 50,000회 차단률 — G0 정상 0.5 % · G1 경계 2.0 % · G2 1.5 %+드리프트 σ=0.6(분산비 ×4.26) · G3 0.5 %+버스트 λ=0.30(평균 1.72 %, ×6.29) | SINGLE 0.0 / 23.8 / 51.8 / 80.3 % · NAIVE 1.4 / 61.3 / 72.6 / 97.7 % · BONF·HOLM **0.0 / 2.4 / 31.7 / 65.4 %** · BH×Pocock 0.0 / 2.3 / 31.6 / 85.4 % |
| 회귀 검출 (B1~B5) | 회귀 지표를 하나라도 기각한 비율 · 평균 런 — B1 급성 1개 5 % · B2 회귀 5 %+드리프트 σ=0.6 · B3 회귀 5 %+버스트 λ=0.30 · B4 점진 0.5→8 % · B5 급성 3개 5 % | BONF·HOLM 96.8 / 65.6 / 80.3 / 81.4 / 100 % (662·629·474·765·529런) · BH×Pocock 95.4 / 66.5 / 46.3 / 75.9 / 100 % (481·506·178·763·286런) · SINGLE 99.5 / 75.5 / 99.9 / 95.4 / 100 % (전부 765런) · 버스트 동반 B3 차단률은 99.6~99.8 %지만 회귀 지표를 못 짚은 **오귀인 19.4 %(BONF·HOLM) / 53.5 %(BH×Pocock)** · SINGLE 0.08 % |
| 점진 회귀 스윕 | 1개 지표 0.5 % → p_end(2·3·4·6·8·12 %) 검출력 | p_end=4 %: BONF·HOLM 0.9 % · BH×Pocock 0.5 % · SINGLE 7.0 % · 6 %: 28.8 / 22.5 / 59.6 % · 8 %: 81.5 / 76.2 / 95.4 % · 12 %: 100 / 99.9 / 100 % · BONF·HOLM 평균 런 765런(검출돼도 막판) |
| 통합 판정 신뢰도 | 정상 4·불량 5 시나리오 동일 가중 — 오탐 · 검출 · 정확도 · PPV · 평균 런 절감 | SINGLE 오탐 39.0 %·검출 94.1 %·정확도 77.6 %·PPV 70.7 %·절감 0 % · NAIVE 58.3 / 95.7 / 68.7 / 62.2 / 55.5 % · **BONF·HOLM 24.9 / 88.7 / 81.9 / 78.1 / 13.5 %** · BH×Pocock 29.8 / 87.5 / 78.8 / 74.6 / 31.6 % |
| 게이트 | 5규칙 × 8기준(i.i.d. 3: α edge·α norm·miss 급성 + 비정상 5: α drift·α burst·miss 점진·오귀인·savings) | **17/40칸 · 0/5 GREEN** (i.i.d. 12/15 · 비정상 5/25) · BONF·HOLM 3/8 · BH×Pocock 4/8 · SINGLE 4/8 · NAIVE 3/8 · #17 보정은 i.i.d. 기준 셋을 모두 통과하지만 비정상 기준에서는 전부 빨강 |

`nonstationary_gate.py` 의 스트림은 전부 고정 시드의 결정론적 합성 모형이고, 경계·기각 마스크는 17편 `SG.reject_mask`·`SG.boundary_table` 을 그대로 쓴다.
`gate.py` 는 0/5 GREEN 이면 종료 코드 1을 낸다(비정상 스트림 기준 미통과 — #19에서 과대산포 보정/안정성 사전 점검으로 이어간다).

## 21. World Action Model 예측 잔차 감시 — 지평·검출기·다중 지평 결합 (로봇 QA #23)

```bash
python3 experiments/physical_ai/wam_residual_gate.py --json reports/physical-ai-day23/run.json   # 3.1 s (12,500 에피소드)
python3 experiments/physical_ai/gate23.py --json reports/physical-ai-day23/run.json \
    --out reports/physical-ai-day23/gate.json --txt reports/physical-ai-day23/gate-run.txt       # 44/44 GREEN
python3 -m pytest tests/unit/test_wam_residual_gate.py -q                                        # 17 passed
```

22편의 "다음 상태가 맞았는가"를 **행동 조건부 예측**으로 옮긴다. 2차원 박스 이송 시뮬레이터(1.9 s ·
190틱 · 10 ms · PD+기준 궤적 피드포워드 · 파지 가속도 한계)에서 명목 파라미터를 아는 **WAM 예측기 모사**가
관측 o_t 에서 H 스텝을 자유 롤아웃해 o_{t+H} 와 비교한다. 잔차 r = [위치 2 · 속도 2 · 접촉 플래그 1]을 명목
캘리브레이션(8,000편)의 공분산으로 백색화한 **마할라노비스 d²**(4자유도 활성 — 접촉 성분은 명목에서 0, 분산 하한 0.02)
를 CHI2(순간 임계) · EWMA(λ 0.2) · CUSUM(k = μ+0.5σ) · DIAG(대각 표준화)로 감시한다. 임계값은 명목 캘리브레이션의
**에피소드당 최대 통계량 분위수**로 잡아 에피소드당 FPR 예산을 지키고 시험 2,000편으로 검증한다.
고장 5종(틱 60 주입): 마찰 c_d 0.8→2.4 · 하중 1.0→1.5 · 가림 40틱(관측 고정) · 미끄러짐(파지 한계 8.0→1.3 m/s²,
가속 요구가 한계를 넘는 평균 80.6틱에서 실제 미끄러짐) · 점진 마모(70틱 선형). 접촉 플래그 글리치 0.4 %/틱은
3틱 지속 불일치 마스크로 거른다. 모두 고정 시드 결정론적 모형이며 실제 GPU WAM 모델·실기 측정값은 없다.

| 갈래 | 무엇을 쟀나 | 실측 (2026-12-22, Linux x86_64 · 4 vCPU · CPython 3.12.16 · numpy 2.5.4 · 고정 시드 232001/232002/232101) |
|---|---|---|
| 명목 기준 | 백색화 sd · 명목 d² · 꼬리 비율(>20.515) | 위치 0.71 mm · 속도 7.05(H=1)→5.73 mm/s(H=8) · 접촉 0.02 · 명목 d² 평균 4.000 · sd 2.82 · 꼬리 0.038 % |
| 잔차 서명 | 시나리오별 d² 평균 · 성분 \|z\| (H=1 → H=8) | 마찰 4.32→13.00(\|z\| vx 1.52 > px 1.19) · 하중 4.50→20.01(vy 2.04) · 가림 3,466→40,523(px 57.6σ, 접촉 0.2) · 미끄럼 943.6→1,465(접촉 18.5σ) · 마모 4.10→7.20 · 꼬리: 명목 0.04 % → H=8 마찰 24.0 · 하중 27.5 · 가림 26.8 · 미끄럼 44.6 · 마모 7.0 % (H=1 마찰 0.09 % · 마모 0.05 %) |
| 캘리브레이션 (FPR 1 %) | 4지평 × 4검출기 명목 시험 FPR · 임계값 | CHI2 임계 24.4~25.1 · EWMA 9.35~10.41 · CUSUM 38.7~46.5 · DIAG 24.7~25.5 · 명목 시험 FPR 0.60~1.15 %(16칸 전부 0.4~1.6 %) · 선알람률 최대 1.0 % |
| 한 스텝(H=1) | CHI2 탐지율 · 지연(틱) | 마찰 3.6 % · 하중 8.6 % · 마모 1.2 % (사실상 미탐) — 가림 99.8 %/0.3틱 · 미끄럼 99.8 %/3.8틱은 잡힌다 |
| 지평 효과 (CHI2) | 탐지율 → 지연 | 마찰 3.6→30.2→100→100 % · 126.6→99.0→5.2→4.1틱 · 하중 8.6→97.8→99.6→99.8 % · 123.4→43.3→33.5→28.2틱 · 마모 1.2→5.2→60.4→100 % · 129.2→126.5→91.7→58.6틱 (H=1·2·4·8) |
| 누적 검출기 | CUSUM·EWMA vs CHI2 | H=2 마찰 CUSUM **100 %·12.7틱** vs CHI2 30.2 %·99.0틱(EWMA 74.4 %·45.8틱) · H=4 마모 EWMA 99.6 %·60.5틱·CUSUM 99.2 %·60.0틱 vs CHI2 60.4 %·91.7틱 · H=8 마모 CUSUM 48.2 < EWMA 51.4 < CHI2 58.6틱 · H=1 하중 CUSUM 41.0 % vs CHI2 8.6 % |
| H=8 (CHI2) | 최적 지평 — 5시나리오 | 마찰 100 %/4.1틱 · 하중 99.8 %/28.2틱(EWMA 25.4) · 가림 100 %/0.0틱 · 미끄럼 99.0 %/4.7틱 · 마모 100 %/58.6틱(CUSUM 48.2) |
| 예산 트레이드오프 | H=4 CHI2 마모, 예산 0.5→10 % | 명목 FPR 0.50→8.95 % · 탐지 45.8→60.4→74.6→89.0→93.8 % · 지연 101.4→91.7→81.6→70.2→64.8틱 · H=1 은 예산 10 %(FPR 8.8 %)에서도 마찰 17.6 %·하중 39.0 %·마모 10.6 % |
| 다중 지평 결합 (OR) | NAIVE(각 1 %) vs α/4 BONF(각 0.25 %) vs H=8 단독 | NAIVE 합집합 FPR **3.40 %** → BONF **0.80 %** (임계 24.4→27.6 등) · BONF 탐지 다섯 다 100 % · 지연 4.4/28.8/0.0/3.6/60.4틱 · H=8 단독 0.90 % · 4.1/28.2/0.0/4.7/58.6틱 — 겹쳐 봐도 지연 차 ≤ 2틱 |
| 마할라노비스 vs 대각 | d² 평균 · H=8 지연 | d² +5.4~13.9 %(마찰 13.00 vs 11.61 · 하중 20.01 vs 17.57 · 가림 40,523 vs 35,772) · 지연 마찰 4.1 vs 4.6 · 하중 28.2 vs 29.9 · 마모 58.6 vs 61.6 · 미끄럼 4.7 vs 4.5틱 — 이득은 작지만(최대 3틱) 일관 |

`wam_residual_gate.py` 는 고정 시드 결정론적 시뮬레이터이고(실제 WAM 모델·실기 측정 없음), `gate23.py` 는
simulator 9 · residual_signature 8 · calibration 6 · detection 10 · tradeoff 8 · whitening 3 = **44/44 GREEN** 이다.
핵심 교훈: 한 스텝 잔차는 숨은 파라미터 변화(마찰·하중·마모)에 거의 눈먼다 — H=4~8 롤아웃이 이를 드러내지만
지평을 여러 개 겹쳐 감시하면 FPR 이 3.4 % 로 부풀므로 α/4 보정이 필요하고, 보정해도 H=8 단독 대비 얻는 것이
거의 없다. 지평은 "오탐 예산 안에서 가장 긴 것" 하나를 골라 쓰고, 점진 변화는 순간 임계보다 누적(CUSUM·EWMA)으로
감시하는 것이 맞다.

## 22. 과대산포 보정 게이트 — 베타-이항 경계 · 안정성 사전 점검 · 2단 확인 (무선 FW QA #19)

```bash
python3 experiments/wireless/day19/overdispersed_gate.py --json reports/wireless-day19/run.json   # 28 s (30,000회/설정)
python3 experiments/wireless/day19/gate.py --from-json reports/wireless-day19/run.json \
    --json reports/wireless-day19/gate.json --txt reports/wireless-day19/gate-run.txt              # 20/56 · 0/7 GREEN
python3 experiments/wireless/day19/gate.py --from-json reports/wireless-day19/run.json --method STAB_2S
python3 -m pytest tests/unit/test_overdispersed_gate.py -q                                        # 16 passed
```

18편은 #17 보정 게이트(BONF×OBF · M=12 지표 × 배치 8개 10→765런 · θ=2.0 % · 한쪽 α=2.5 %)가 드리프트·버스트·점진 회귀 스트림에서 무너지는 것을 보였다(G2 31.7 % · G3 65.4 % · B3 오귀인 19.3 % · 17/40칸 · 0/5 GREEN). 원인은 과대산포 — 비정상 스트림의 누적 실패 수 분산이 이항분산 n·p(1−p)보다 크다. 19편은 같은 골격 위에 세 층을 얹는다. ① **베타-이항 경계** — 잠재 실패율 p ~ Beta(평균 θ, 상관 ρ), Var(K_n)=n·p(1−p)·(1+(n−1)ρ). OBF 소비 목표는 그대로 두고 240개 로그 구적 노드의 이항 순차 DP를 가중 합해 정수 경계 `hi_i(ρ)` 를 계산한다(ρ=0 이면 17편 이항 경계와 동일: 765런 28 → 31 → 34 → 39 → 47 → 61 → 84). ρ 는 고정 ρ0(BB_STATIC=0.002) 또는 매 열람 플러그인 ρ̂=max(0,(φ̂−1)/(n−1))(BB_PLUGIN) — φ̂ = max(시간 방향 풀링 Pearson, 지표 12개 가로 중앙값 분산비)를 격자로 올림 스냅. ② **안정성 사전 점검** — 파일럿 120런(열람 4)부터 매 열람에서 분산비 VR>1.5 · 간격 잔차 자기상관 ACF1>0.20 · 파일럿 이진 결과열의 Wald–Wolfowitz 런 테스트 z<−2(실패≥8) 중 하나라도 울리면 비정상 표본으로 분리한다. ③ **2단 확인(LOO)** — 1차 경계를 넘은 지표의 초과분 최대 구간 하나를 빼고 잔여 데이터로 한쪽 α₂=0.01/c(c=후보 수) 이항 재검정 — 확인되면 차단·귀인, 아니면 알람 철회 후 계속. 규칙 7개 × #18 의 8기준 = 56칸으로 채점한다(전부 고정 시드 합성 스트림, 실기 측정 없음).

| 갈래 | 무엇을 쟀나 | 실측 (2026-12-22, Linux x86_64 · 4 vCPU · CPython 3.12.16 · numpy 2.5.4 · 고정 시드 20261223 · 30,000회/설정) |
|---|---|---|
| 베타-이항 경계표 | OBF α/12, 열람 8개의 정수 hi_i — FIXED 와 ρ 격자 | FIXED [10,12,16,20,21,20,22,28] · ρ=.0005 [10,13,16,21,22,22,24,31] · .001 [10,13,17,22,24,23,26,34] · .002 [10,14,18,25,27,27,30,39] · .004 [11,15,20,29,32,32,36,47] · .008 [11,16,24,37,42,43,49,61] · .016 [11,19,29,48,58,62,70,84] |
| 정상 빌드 오탐 (G0~G3) | 30,000회 차단률 — G0 0.5 % · G1 경계 2.0 % · G2 1.5 %+드리프트 σ=0.6 · G3 0.5 %+버스트 λ=0.30 | FIXED 0.0 / 2.4 / **31.1** / **65.3 %** · BB_STATIC 0.0 / 0.0 / 6.5 / 21.6 % · BB_PLUGIN 0.0 / 1.0 / **5.5** / **4.0 %** · STAB 0.0 / 1.9 / 7.6 / 6.2 % · FIXED_2S 0.0 / 0.3 / 10.2 / 16.2 % · BB_PLUGIN_2S 0.0 / 0.1 / 3.1 / 2.2 % · STAB_2S 0.0 / 1.8 / 6.9 / 4.9 % |
| 회귀 검출 (B1~B5) | 회귀 지표를 기각·확인한 비율 — B1 급성 1개 5 % · B2 회귀+드리프트 · B3 회귀+버스트 · B4 점진 0.5→8 % · B5 급성 3개 5 % | FIXED 96.9 / 65.8 / 80.5 / 81.7 / 100 % · BB_STATIC 47.7 / 40.3 / 73.4 / 14.0 / 85.5 % · BB_PLUGIN 77.7 / 46.9 / **17.5** / 55.3 / 75.9 % · STAB 79.6 / 49.0 / 19.0 / 60.1 / 76.6 % · FIXED_2S 76.6 / 48.9 / **81.9** / **1.9** / 96.9 % · BB_PLUGIN_2S 64.0 / 39.0 / 16.7 / 1.6 / 73.2 % · STAB_2S 78.5 / 47.4 / 18.4 / 55.9 / 76.0 % |
| B3 귀인 (오귀인 · FDR) | 회귀 5 %+버스트에서 차단했지만 회귀 지표를 못 짚은 비율 · FDR | FIXED **19.2** / 32.5 % · BB_STATIC 9.6 / 13.9 % · BB_PLUGIN **1.7** / 2.0 % · STAB 2.7 / 3.4 % · FIXED_2S **7.2** / 9.1 % · BB_PLUGIN_2S **1.0** / 1.2 % · STAB_2S **2.3** / 2.8 % |
| 사전 점검 분리율 | 진단별 — 런 테스트(파일럿 120런) · VR(765런) · ACF1(765런) | 런 테스트: G3 **75.8 %** · B3 **68.4 %** · 나머지 2.8~5.9 %. VR(765): G2 78.7 · G3 92.0 · B3 95.2 · B5 60.6 vs G1 13.9 · B1 29.6 · G0 19.7 %. ACF1>0.20: 전 시나리오 ≤1.3 %(신호 없음) · any(G3 파일럿 77.3 → 765 98.0 %) · any(G2 23.4 → 80.1 %) · any(G1 14.1 → 17.7 %) |
| 드리프트 스윕 | 경계 2.0 % 빌드, σ=0→0.60 · 과대산포 ×1.00→×5.35 | FIXED 2.4→4.0→6.6→11.0→25.9→51.3→**68.0 %** · BB_PLUGIN 1.0→…→5.8→9.7→14.0 % · STAB_2S 1.8→…→11.0→14.1→16.0 % · FIXED_2S 0.4→…→6.3→19.1→33.7 % · BB_PLUGIN_2S 0.2→…→2.0→5.5→9.9 % |
| 버스트 스윕 | 기준 1.5 % 빌드, λ=0→0.45 (평균 1.50→3.26 %) · 괄호는 같은 평균 i.i.d. 참조 FIXED | λ=0.05: FIXED 17.0(0.2) · BB_PLUGIN 5.1 · FIXED_2S 0.9 · BB_PLUGIN_2S 0.5 % · λ=0.10: 37.6(1.2) / 8.8 / 4.6 / 2.0 % · λ=0.20: 74.5(13.3) / 13.2 / 18.4 / 5.1 % · λ=0.30: 92.9(55.6) / 17.3 / 38.0 / 9.7 % · λ=0.45: 99.5(98.4) / 24.6 / 68.0 / 17.7 % |
| 점진 회귀 스윕 | 1개 지표 0.5 % → p_end(2·3·4·6·8·12 %) 검출력 | p_end=8 %: FIXED 81.7 · BB_PLUGIN 55.2 · STAB_2S 55.8 · **FIXED_2S 1.9** · BB_PLUGIN_2S 1.6 % · 12 %: 100 · 92.5 · 74.0 · **20.9** · 20.3 % · 6 %: 29.3 · 16.8 · 19.8 · 0.2 · 0.2 % |
| 고정 ρ0 스윕 | BB_STATIC — ρ0 0→.016 의 G2·G3 오탐과 B1 검출력 | ρ0=0: G2 31.1 · G3 65.5 · B1 96.7 % · .0005: 20.4 · 51.7 · 90.4 % · .001: 13.6 · 39.4 · 78.0 % · .002: 6.7 · 22.1 · 47.1 % · .004: 2.3 · 7.5 · 8.7 % · .008: 0.4 · 0.9 · 0.0 % — 어느 점에서도 둘 다 못 잡는다 |
| 통합 판정 신뢰도 | 정상 4·불량 5 동일 가중 — 오탐 · 검출 · 정확도 · PPV · 평균 런 절감 | FIXED 24.67 / 88.8 / 82.1 / 78.3 / 13.6 % · BB_STATIC 7.02 / 54.1 / 73.5 / 88.5 / 3.0 % · BB_PLUGIN 2.63 / 55.0 / 76.2 / 95.4 / 4.9 % · STAB 3.93 / 57.4 / 76.7 / 93.6 / 5.6 % · FIXED_2S 6.70 / 62.7 / 78.0 / 90.3 / 9.5 % · BB_PLUGIN_2S 1.36 / 39.1 / 68.9 / 96.7 / 4.1 % · STAB_2S 3.42 / 55.7 / 76.1 / 94.2 / 5.5 % |
| 게이트 | 7규칙 × #18 과 같은 8기준(i.i.d. 3 + 비정상 5) | **20/56칸 · 0/7 GREEN** (i.i.d. 15/21 · 비정상 5/35) · FIXED 3/8 · BB_STATIC 2/8 · BB_PLUGIN 3/8 · STAB 3/8 · FIXED_2S 2/8 · BB_PLUGIN_2S 4/8 · STAB_2S 3/8 |

`overdispersed_gate.py` 의 스트림은 전부 고정 시드의 결정론적 합성 모형이고, 소비 함수·이항 pmf·이항 경계는 17편 `SG.spending_cum`·`SG.binom_pmf`·`SG.boundary_table` 을 그대로 쓴다. `gate.py` 는 추천 규칙(BB_PLUGIN_2S · STAB_2S)이 8/8 이 아니면 종료 코드 1을 낸다. 핵심 교훈: 베타-이항 경계는 비정상 스트림의 오탐·오귀인을 크게 줄이지만(α drift 31.1→5.5 % · α burst 65.3→4.0 % · B3 오귀인 19.2→1.7 %) 추정기 잡음 때문에 i.i.d. 검출력을 잃고(미탐 3.1→22.3 %) 버스트 속 5 % 회귀를 지운다(검출 80.5→17.5 %). 2단 확인(LOO)은 경계를 넓히지 않고 오귀인만 7.2 %로 줄이지만(B3 검출 81.9 % 유지) 늦게 오르는 점진 회귀를 놓친다(미탐 1.9 %→98.1 %). 안정성 사전 점검의 런 테스트는 버스트를, 분산비는 늦은 열람의 드리프트를 잡고 자기상관은 신호가 없다. 다음 편(#20)은 추정기 잡음을 줄이는 계층적 ρ̂ 추정과, 비율 조건으로 버스트 구간만 빼는 2단 확인으로 이 약점들을 다룬다.

## 23. 온라인 잔차 공분산 재추정 · 자기상관(AR(1)) · 프리화이트닝 게이트 (로봇 QA #24)

```bash
python3 experiments/physical_ai/online_residual_calib.py --json reports/physical-ai-day24/run.json   # 12 s
python3 experiments/physical_ai/gate24.py --json reports/physical-ai-day24/run.json \
    --out reports/physical-ai-day24/gate.json --txt reports/physical-ai-day24/gate-run.txt           # 35/35 GREEN
python3 -m pytest tests/unit/test_online_residual_calib.py -q                                        # 13 passed
```

23편은 실험실 캘리브레이션을 그대로 현장 배포를 가정한 시뮬레이션에 올려 잔차 d² 를 감시했다. 24편은 **라벨 없는 현장(배포) 정상 구간을 가정한 합성 스트림**에서
(1) 잔차 공분산이 실험실과 다를 때(스케일 g 1→2 · 상관 시어 c 0→1.5) EWMA 공분산 `S_t = (1−β)S_{t−1} + β r_t r_tᵀ`
(β=0.02, 역행렬은 Sherman-Morrison)으로 온라인 재추정하고, 최근 W=200틱 d² 중앙값 / χ²₄ 중앙값(3.3567) 비율로
임계값(χ²₄ 상위 0.1 % = 18.4668)을 재적합하며, (2) 라벨 없는 학습 구간에 4σ·5틱 버스트가 ε=0~10 % 섞일 때의
오염 민감도(원본 업데이트 vs 자기 게이트 d²≤18.4668), (3) AR(1) φ=0→0.9 가 명목 오탐과 탐지 지연에 미치는
영향(프리화이트닝 e_t=(z_t−φ̂ z_{t−1})/sqrt(1−φ̂²), φ̂ 는 접두 200틱에서 추정)을 잰다. 4성분은 실험실 백색화
좌표(위치 0.7 mm · 속도 7 mm/s 기준)이고, 전부 고정 시드 합성 스트림(실기 측정값 없음)이다.

| 갈래 | 무엇을 쟀나 | 실측 (2026-12-22, Linux x86_64 · 4 vCPU · CPython 3.12.16 · numpy 2.5.4 · 고정 시드 241–244k) |
|---|---|---|
| 불일치 (틱당 FPR, 예산 0.1 %) | 실험실 고정 Σ·임계 vs EWMA 공분산 vs +중앙값 비율 재적합 — 스케일 g 1·1.25·1.5·2.0, 상관 시어 c 0.5·1·1.5 | 고정 **0.10 → 1.87 → 8.43 → 32.83 %** (g) · **0.57 → 3.46 → 10.62 %** (c) · EWMA 수렴 후 **0.21~0.22 %**(d² 평균 4.21) · 재적합 **0.18~0.19 %** (thr×1.04, S3 32.83→0.19 % = 173배↓) · trace 비 100틱 0.90(S3)→300틱 0.995→800틱 1.002 |
| 오염 (학습 600틱, ε 0→9.5 %) | 공분산 trace 비 · 재적합 임계 비 · 이후 200틱 오탐 · 분산 ×1.6 · 평균 +2σ (분산 7.5틱/평균 83 % 기준) | RAW trace **1.00→1.15→1.30→1.73→2.42×** · thr **1.04→0.97→0.90→0.74→0.57×** (오탐은 0.23→0.57 % 로 조용, 마스킹!) · 분산 지연 **7.5→8.6→10.9→15.9→20.1틱** · 평균 검출 83.0→66.8 % · GATED trace 0.99~1.02× · thr 1.05~1.14× · 분산 지연 **7.5→10.9틱** · 평균 검출 83.2→67.6 % |
| 자기상관 명목 오탐 (에피소드 1 %) | φ=0 임계값(CHI2 27.58 · EWMA 9.64 · CUSUM 36.65)을 φ>0 에 그대로 — RAW / 프리화이트닝 | RAW: CHI2 1.4/1.2/0.9/1.0/0.7/0.7 % (φ 0→.9) · EWMA **1.6→2.4→8.8→29.5→59.7→83.3 %** · CUSUM **1.5→2.8→12.1→41.9→78.1→95.8 %** · WHITE: EWMA 1.8→8.8 % · CUSUM 1.5→14.8 % · CHI2 1.4→3.3 % · 틱당 0.1 % 초과율 RAW 0.099~0.107 % (불변), WHITE 0.104→0.171 % · φ̂ 편향 ≤0.002 · sd 0.035(φ=0)→0.016(φ=.9) |
| φ̂ 추정오차 꼬리 | 접두 100·200·400·600틱에서 화이트닝 후 에피소드 오탐(φ=0.9, CHI2/EWMA/CUSUM) | **4.9/13.6/20.3 → 2.75/7.65/13.15 → 2.1/4.2/7.4 → 2.05/3.3/5.55 %** (φ=0.6: 1.1/2.9/5.2 → 0.8/1.3/1.4 %) — 참 φ 를 알면 0.6/0.9/1.1 % |
| 탐지 지연 (틱 300 주입, 300틱 창) | 평균 이동(+2σ) · 분산 확대(×1.6) · 점진 확대(×1→1.6/150틱), RAW(φ=0 임계) vs WHITE vs RAW_CAL(같은 φ 로 재적합) | φ=0.9 평균 이동: WHITE EWMA 26.1 %/225틱 · CUSUM 18.9 %/252틱 vs **RAW_CAL CUSUM 97.1 %/109.8틱**(EWMA 59.3 %/197틱) · RAW CUSUM 19.1 %(선알람 80.9 %). φ=0.9 분산 확대: WHITE CHI2 97.3 %/42.3틱 · EWMA 95.1 %/22.6틱 · CUSUM 90.7 %/34.2틱 vs RAW CUSUM 19.1 %/245틱 · RAW_CAL CUSUM 99.2 %/62.2틱(EWMA 96.9 %/80.1틱) · φ=0.9 점진: WHITE CUSUM 90.7 %/97.8틱 · RAW_CAL 99.1 %/149.3틱 · RAW 19.1 %/253.9틱 |
| 게이트 | 5절 35기준(설정 5 · 온라인 공분산 6 · 오염 6 · 자기상관 오탐 9 · 지연 9) | **35/35 GREEN** · `gate24.py` 종료 코드 0 |

`online_residual_calib.py` 의 스트림은 전부 고정 시드의 결정론적 AR(1) 합성 모형이고(실기 로봇·GPU 월드모델
측정값 없음), EWMA 공분산 역행렬·d²·검출기 재귀는 단위 테스트로 직접 재귀와 대조했다. 핵심 교훈:
① 실험실 공분산을 그대로 쓰면 현장 배포를 가정한 스케일·상관 불일치만으로 틱당 오탐이 0.1 % → 33 % 로 폭발한다 —
EWMA 공분산으로 300틱 안에 수렴하고 중앙값 비율 재적합으로 예산의 1.9배까지 돌아오지만, 추정기 자유도(≈1/β)
때문에 꼬리는 명목 0.1 % 보다 2배 두껍게 남는다. ② 라벨 없는 구간을 그대로 학습하면 10 % 오염만으로 공분산이
2.4배 부풀고 임계값은 0.57배로 내려가 — 오탐률은 조용한 채 분산 고장 지연 7.5→20.1틱, 평균 이동 검출 83→67 %
의 **마스킹**이 온다. 자기 게이트(현재 d² ≤ χ²₄ 99.9 % 인 샘플만 반영)가 trace 1.02×·지연 10.9틱으로 막는다.
③ AR(1) φ>0 은 순간 CHI2 의 한계분포를 건드리지 않지만(틱당 0.10 % 불변) φ=0 임계값을 쓴 EWMA·CUSUM 의
에피소드 오탐을 83·96 % 까지 폭발시킨다. 프리화이트닝은 이를 8.8·14.8 % 로 줄이지만 φ̂ 추정오차(±0.02)만으로
누적 검출기 꼬리가 되살아나고(참 φ 를 알면 1 %), 접두를 600틱으로 늘려야 5.5 % 가 된다. ④ 프리화이트닝은
분산 고장을 φ=0.9 에서도 91~97 %/23~42틱에 잡지만, 지속 평균 이동은 19~37 % 로 눈먼다(레벨 편향이
sqrt((1−φ)/(1+φ)) 로 줄어 누적되지 않는다). 같은 φ 로 임계값을 다시 잡은 원신호(RAW_CAL)는 평균 이동을
97 %/110틱에 잡지만 분산 고장은 62~80틱으로 느리다 — **화이트닝 혁신 검출기(분산) + φ 인식 레벨 검출기(편향)의
이중 트랙**이 필요하다. 다음 편(#25)은 온라인 캘리브레이션 구간을 얼마나 길게·얼마나 자주 다시 잡아야 하는지
(캘리브레이션 예산과 드리프트 추적)와, 잔차 이상을 성분별 기여로 고장에 귀인하는 법을 다룬다.

## 24. 수축 ρ̂(계층 EB) · 버스트 선별 조건부 2단 게이트 (무선 FW QA #20)

```bash
python3 experiments/wireless/day20/shrunk_rho_gate.py --json reports/wireless-day20/run.json   # 25 s (30,000회/설정)
python3 experiments/wireless/day20/gate.py --from-json reports/wireless-day20/run.json \
    --json reports/wireless-day20/gate.json --txt reports/wireless-day20/gate-run.txt            # 29/64 · 0/8 GREEN · EB_2S 5/8
python3 experiments/wireless/day20/gate.py --from-json reports/wireless-day20/run.json --method EB_2S
python3 -m pytest tests/unit/test_shrunk_rho_gate.py -q                                          # 20 passed
```

19편의 최선 규칙 BB_PLUGIN_2S 는 4/8(i.i.d. 2/3 · 비정상 2/5)이었고 빨간 칸 셋은 miss 급성 36.0 % · miss 점진 98.4 % · α drift 3.1 % 였다. 20편은 (A) 시간 방향 φ̂_time 과 지표 방향 φ̂_cross(중앙값 주변 z² 절사평균)를 표준화해 최댓값 u 로 합친 뒤, 운영 이력 캘리브레이션 앙상블(시드 20261239 · 8,000스트림 = 안정 70 % · 드리프트 σ=0.6 15 % · 버스트 λ=0.30 15 %)에서 EM 으로 적합한 두 집단 EB 사전분포(영가설 점질량 + 과대산포 슬랩)의 사후평균 E[φ−1|u]/(n−1) 로 ρ̃ 를 수축하고 ρ 격자를 45칸으로 촘촘히 했으며, (B) 1차 경계를 넘은 지표가 "뜨거운 구간 하나가 초과분의 절반 이상(H≥0.5)이면서 그 구간을 뺀 나머지가 θ 이하"일 때만 LOO 2단 확인을 거는 조건부 규칙을 넣었다.

| 갈래 | 무엇을 쟀나 | 실측 (2026-12-22, Linux x86_64 · 4 vCPU · CPython 3.12.16 · numpy 2.5.4 · 고정 시드 20261223 · 30,000회/설정) |
|---|---|---|
| EB 사전분포 적합 | 열람 4·6·7 의 π1 · μ1 · τ² · 영가설 (mu0, vu0) · (mt, st) · (mc, sc) | i4: π1 0.157 · μ1 1.018 · τ² 0.185 · mu0 0.232 · vu0 0.0944 (−0.272, 0.234) · (−0.340, 0.502) · i6: 0.304 · 1.091 · 0.171 · 0.212 · 0.0850 · i7: 0.318 · 1.345 · 0.186 · 0.209 · 0.0810 |
| 정상 빌드 오탐 (G0~G3) | 차단률 — G0 0.5 % · G1 경계 2.0 % · G2 1.5 %+드리프트 σ=0.6 · G3 0.5 %+버스트 λ=0.30 | FIXED 0.0 / 2.4 / **31.1** / **65.3 %** · BB_PLUGIN 0.0 / 1.0 / 5.5 / 4.0 % · BB_PLUGIN_2S 0.0 / 0.3 / 3.2 / 2.3 % · BB_PLUGIN_COND 0.0 / 1.0 / 5.3 / 3.3 % · **EB 0.0 / 0.8 / 2.9 / 2.1 %** · **EB_2S 0.0 / 0.3 / 1.8 / 1.2 %** · EB_COND 0.0 / 0.8 / 2.9 / 1.8 % · EB_ROB_COND 0.0 / 0.8 / 5.1 / 3.5 % |
| 회귀 검출 (B1~B5) | 회귀 지표를 기각·확인한 비율 — B1 급성 1개 5 % · B2 회귀+드리프트 · B3 회귀+버스트 · B4 점진 0.5→8 % · B5 급성 3개 5 % | FIXED 96.9 / 65.8 / 80.5 / 81.7 / 100 % · BB_PLUGIN 77.7 / 46.9 / 17.5 / 55.3 / 75.9 % · BB_PLUGIN_2S 65.2 / 39.5 / 16.7 / **1.7** / 73.4 % · BB_PLUGIN_COND 77.6 / 46.6 / 17.5 / 42.8 / 75.9 % · **EB 83.1 / 39.5 / 12.2 / 60.6 / 0.0 %** · EB_2S 69.7 / 34.5 / 11.9 / 1.8 / 0.0 % · **EB_COND 83.0 / 39.4 / 12.2 / 46.8 / 0.0 %** · EB_ROB_COND 85.6 / 46.0 / 22.0 / 49.0 / 65.4 % |
| B3 귀인 · 통합 신뢰도 | B3 오귀인 · FDR · 통합 오탐/검출/정확도/PPV/절감 | FIXED 19.2 / 32.5 · 24.67 / 88.8 / 82.1 / 78.3 / 13.6 % · BB_PLUGIN 1.7 / 2.0 · 2.63 / 55.0 / 76.2 / 95.4 / 4.9 % · BB_PLUGIN_2S 1.1 / 1.2 · 1.44 / 39.5 / 69.0 / 96.5 / 4.1 % · EB **0.1** / **0.1** · 1.45 / 39.1 / 68.8 / 96.4 / 2.0 % · EB_2S 0.1 / 0.1 · 0.82 / 23.6 / 61.4 / 96.6 / 1.7 % · EB_COND 0.1 / 0.1 · 1.34 / 36.3 / 67.5 / 96.4 / 2.0 % · EB_ROB_COND 1.3 / 1.7 · 2.37 / 53.9 / 75.7 / 95.8 / 3.2 % |
| ρ̂ 수축 분포 (열람 7) | 중앙값 ρ_plug → ρ_EB · hi_plug → hi_EB (FIXED 28) | G1 0.0005→0.0000 · 31→29 · G2 0.0040→0.0036 · 47→47 · G3 0.0080→0.0059 · 61→57 · B1 0.0000→0.0001 · 28→29 · B2 0.0020→0.0027 · 39→42 · B3 0.0080→0.0079 · 61→61 · B4 0.0005→0.0001 · 31→29 · B5 0.0020→**0.0160** · 39→**84** |
| 드리프트 스윕 | 경계 2.0 % 빌드 σ 0→0.60, FWER % | FIXED 2.4→11.0→25.9→51.3→**68.0** · BB_PLUGIN 1.0→3.0→5.8→9.7→14.0 · BB_PLUGIN_2S 0.3→1.0→2.3→5.6→9.9 · EB 0.7→3.0→5.1→6.1→**7.8** · EB_2S 0.3→1.1→2.1→3.5→**5.9** · EB_COND 0.7→3.0→5.0→6.0→7.7 · EB_ROB_COND 0.8→3.7→7.2→10.2→13.1 % |
| 버스트 스윕 | 기준 1.5 % 빌드 λ 0→0.45 (평균 1.50→3.26 %), FWER % | FIXED 0.0→16.9→37.9→58.5→75.0→93.0→99.5 · BB_PLUGIN 0.0→5.2→8.7→11.4→13.5→17.2→24.4 · BB_PLUGIN_2S 0.0→0.7→2.0→3.9→5.7→9.8→17.9 · EB 0.0→5.7→8.4→10.2→11.1→13.7→22.4 · EB_2S 0.0→0.6→1.8→3.1→4.4→7.7→16.1 · EB_COND 0.0→3.6→6.1→8.0→9.1→12.2→21.2 % |
| 점진 회귀 스윕 | 1개 지표 0.5 % → p_end(2·3·4·6·8·12 %) 검출력 | p_end=8 %: FIXED 81.7 · BB_PLUGIN 55.2 · BB_PLUGIN_2S **1.7** · BB_PLUGIN_COND 42.6 · EB 60.4 · EB_2S 1.9 · EB_COND 46.9 · EB_ROB_COND 48.8 % · 12 %: 100 · 92.5 · 20.3 · 87.6 · 96.1 · 20.7 · 90.9 · 91.7 % |
| 조건부 2단 발동 | 1차 알람 중 버스트 의심 표시 (EB_COND, 9 시나리오) | G1 0/231 · G2 24/880 · G3 109/634 · B1 7/24,919 · B2 61/11,871 · B3 3/3,693 · B4 4,143/18,172 (23 %) — 램프에서도 뜨거운 구간이 마지막 하나라 절반 가까이가 의심으로 잡힌다 |
| 게이트 | 8규칙 × #18/#19 와 같은 8기준(i.i.d. 3 + 비정상 5) | **29/64칸 · 0/8 GREEN** (i.i.d. 17/24 · 비정상 12/40) · FIXED 3/8 · BB_PLUGIN 3/8 · BB_PLUGIN_2S 4/8 · BB_PLUGIN_COND 3/8 · EB 4/8 · **EB_2S 5/8** · EB_COND 4/8 · EB_ROB_COND 3/8 |

`shrunk_rho_gate.py` 는 19편 `overdispersed_gate` 의 시뮬레이터·베타-이항 경계표·이항 꼬리표를 그대로 재사용하고, 고정 시드 합성 스트림만 쓴다(실장비 측정 없음). `gate.py` 는 추천 규칙(EB_2S)이 8/8 이 아니면 종료 코드 1을 낸다. 핵심 교훈: ① EB 수축만으로(Layer A) 세 목표 빨간 칸이 모두 좋아졌다 — miss 급성 22.3→16.9 %, miss 점진 44.7→39.4 %, α drift 5.5→2.9 %, α burst 4.0→2.1 %, 오귀인 1.7→0.1 % (플러그인 ρ̂ 의 격자 올림 잡음과 교차통계 꼬리가 사라진 효과). ② 무조건 LOO 2단(EB_2S)이 이번 최선 5/8 — α drift 1.8 %, α burst 1.2 % 로 둘 다 녹색이 되지만 급성 30.3 %·점진 98.2 % 로 검출력을 깎는다. ③ 조건부 2단(EB_COND)은 설계대로 램프를 1.8→46.8 % 로 살렸으나, 지속 드리프트 알람은 "버스트 의심"으로 잡히지 않아 α drift 가 2.9 % 로 되돌아갔다 — 4/8. ④ B5(3개 지표 동시 회귀)는 EB 에서 검출 0 % — 절사 1 교차통계가 3개 불량 지표를 과대산포로 읽는다. 절사 3 강건 변형(EB_ROB_COND)은 B5 를 65.4 % 로 되살리지만 drift/burst 보호를 잃는다. ⑤ OBF α/12 소비 곡선은 FIXED 로도 B4 90 % 검출을 주지 못한다(81.7 %) — 남은 빨간 칸(miss 급성 · 점진 · savings)은 추정기만이 아니라 **경계 소비 함수** 자체의 구조적 한계다. 다음 편(#21)은 경계 소비 함수(OBF vs Pocock·적응 소비)를 다시 설계해 급성·점진·절감을 함께 노린다.

## 25. 온라인 캘리브레이션 예산(W·K) · MYT 성분별 귀인 (로봇 QA #25)

```bash
python3 experiments/physical_ai/calib_budget_attribution.py --json reports/physical-ai-day25/run.json   # 30 s
python3 experiments/physical_ai/gate25.py --json reports/physical-ai-day25/run.json \
    --out reports/physical-ai-day25/gate.json --txt reports/physical-ai-day25/gate-run.txt              # 39/39 GREEN
python3 -m pytest tests/unit/test_calib_budget_attribution.py -q                                         # 19 passed
```

6성분 표준화 잔차 [위치 x·y · 속도 x·y · 토크 · 접촉] (상관 R: 위치–속도 0.50 · 토크–접촉 −0.60 · 고유값 0.27~1.88)의
AR(1) φ=0.3 합성 스트림으로 (A) 창 길이 W·재적합 주기 K 가 명목 FPR(틱당 0.1 %)·느린 드리프트 흡수(blindness)·
급성 계단 검출을 어떻게 맞바꾸는지, (B) 마할라노비스 d² 를 MYT 조건부 기여로 쪼개 위치·속도·토크·접촉 고장을
귀인하는 법을 쟀다(고정 시드 251001, 실기 로봇·GPU 월드모델 측정 아님).

| 갈래 | 실측 (2026-12-22, Linux x86_64 · 4 vCPU · CPython 3.12.16 · numpy 2.5.4 · 합성 스트림) |
|---|---|
| 창 길이 꼬리 (A) | χ²₆ 22.4577 임계값 그대로: 오탐 W=25 **4.43 %** · 50 1.03 % · 100 0.37 % · 200 0.17 % · 400 0.11 % · 800 0.10 % · 1600 0.14 %. 참 R d² 오탐은 전 W 0.08~0.13 %. Hotelling T²→F(6,W−6) 99.9 % 이론값 46.8·30.9·26.1·24.2·23.3·22.9·22.7 이 W≥100 에서 실측 52.5·32.5·26.4·24.0·22.9·22.7·23.4 와 4 % 안. n_eff=0.54W 를 F 에 넣으면 W=25 141.6(과보정 2.7배) |
| 드리프트·주기 (B1) | 기준선(무드리프트) 오탐 15칸 0.07~0.23 %. 분산 드리프트 1→1.45: W=50·K=25 0.17 %(흡수 blind) → W=1600·K=25/100/200 0.54/0.76/1.13 %. 평균 드리프트 0→6σ: K=25 전 W 0.14~0.18 %(blind) · W=200 K=25/100/200 0.14/2.34/**18.96 %** · W=1600·K=200 **0.28 %**(창이 드리프트를 품어 공분산 2.3배 → 마스킹) |
| 급성 계단·가드 (B2) | +2σ 계단(틱 1800, T=3600): 가드 없음 말기 알람 전 15칸 0.07~0.22 %(W 틱 뒤 흡수) · 가드 W=200·K=100 4.16 %(가드 없음 0.13) · W=400·K=200 5.54 %(0.10). K=25 면 동결이 한 주기라 말기 0.05~0.49 %. 200틱 검출 W=200 K=25/100/200(가드 없음) 77.0/99.0/99.5 % · W=50·K=25 62.0 %. 지연 중앙값 8~18틱 |
| 같은 예산 W/K=8 | (200,25) vs (800,100) vs (1600,200): 분산 드리프트 알람 0.17/0.42/1.13 % · 평균 0.14/1.62/0.28 % · 급성 200틱 검출 78.5/99.5/99.5 % · 말기 알람 0.22/4.13/4.08 % — 짧은 창·잦은 갱신은 FPR, 긴 창·드문 갱신은 급성 검출 |
| MYT 귀인 (C) | 3σ 정귀인: cond_var **96.97 %** · cond_group 96.60 · marginal_var 94.26 · marginal_group 93.60 · 직교(순서 고정) 85.05 %(속도 98.55·접촉 99.60 vs 위치 84.00·토크 58.05). 2σ: cond_var 90.21 vs marginal_var 84.21. 오귀인(3σ 그룹 주변) 토크 9.35·접촉 9.05 → 조건부 3.25·3.55. 귀무 알람 400건(0.100 %) 중 조건부 Bonferroni(χ²₁>14.17) 기각 25.75 % |
| 게이트 | `gate25.py` **39/39 GREEN** (setup 6 · window_tail 7 · drift 7 · step_guard 6 · budget 4 · attribution 9) · 단위 테스트 19개 |

`calib_budget_attribution.py` 는 순수 numpy(불완전 베타로 F 분위수 구현)이고 합성 스트림만 쓴다. `gate25.py` 는
모든 주장을 수치로 박아 두고, 하나라도 깨지면 종료 코드 1을 낸다. 다음 편(#26)은 리드 타임 예산과 재검증 주기 —
새 캘리브레이션을 언제 다시 잡고 얼마나 오래 쓸 수 있는지를 다룬다.

## 26. 경계 소비 함수 재설계 · 적응 소비 (무선 FW QA #21)

```bash
python3 experiments/wireless/day21/spending_gate.py --json reports/wireless-day21/run.json   # 20 s (30,000회/설정)
python3 experiments/wireless/day21/gate.py --from-json reports/wireless-day21/run.json \
    --json reports/wireless-day21/gate.json --txt reports/wireless-day21/gate-run.txt          # 31/64 · 0/8 GREEN
python3 experiments/wireless/day21/gate.py --from-json reports/wireless-day21/run.json --method EB_ADAPT
python3 -m pytest tests/unit/test_spending_gate.py -q                                          # 17 passed
```

20편의 최선 규칙 EB_2S 는 5/8, 빨간 칸 셋은 miss 급성 30.3 % · miss 점진 98.2 % · savings 1.7 % 였고, 남은 한계는 "OBF 하나로 고정된 소비 곡선"이었다(#16~#20). 21편은 지표당 레벨 L = α/M = 0.0020833 을 그대로 두고 **누적 소비 목표 L·F(t)** 를 다시 설계한다 — OBF · Pocock · Kim–DeMets(t^ρ, ρ=0.5~4) · Hwang–Shih–DeCani((1−e^{−γt})/(1−e^{−γ}), γ=−4~+4) 15곡선을 정확 이항 DP(과대산포 보정 시 베타-이항 구적 DP)로 경계표로 만들고, 앞당김 지수 F(189) 로 세 칸의 맞바꿈을 잰다. 적응 소비는 (a) eb 이른 곡선 전환(EB_ADAPT: 열람 6=380런부터, EB 과대산포 사후확률 P1<0.5 인 안정 스트림의 유망 지표(CP≥0.5)에 KD1.5 고정 경계)과 (b) 무용 정지(EB_ADAPT_F: 열람 6부터 모든 지표 z<0 & CP<0.05 → 조기 통과)다.

| 갈래 | 무엇을 쟀나 | 실측 (2026-12-22, Linux x86_64 · 4 vCPU · CPython 3.12.16 · numpy 2.5.4 · 고정 시드 20261223 · 30,000회/설정) |
|---|---|---|
| 소비 곡선 사다리 (정확 DP, 단일 지표) | F(189) · FWER₁₂ · B1 검출/기대 런 · B4 램프 검출 | OBF F189 0.0000 · FWER₁₂ 2.407 % · B1 96.76 %/660.6런 · B4 81.55 % · KD2.5 0.0303 · 1.487 % · 95.30 %/539.1 · 76.11 % · KD1.5 0.1228 · 1.622 % · 95.32 %/522.3 · 76.11 % · KD1 0.2471 · 1.765 % · 95.33 %/516.3 · 76.11 % · POC 0.3538 · 2.400 % · 95.46 %/**478.8** · 76.11 % · KD0.5 0.4971 · 2.337 % · 95.37 %/493.2 · 76.11 % · HSDP2 0.4509 · 2.239 % · 93.68 %/461.8 · **69.96 %** |
| 경계 민감도 (정확 DP) | 최종 765 경계 1칸 · 380 경계 3칸의 값 | hi₇₆₅ 28→27: 램프 81.55→86.20 % · 26: **90.01 %** · 25: 93.02 % (단일 열람 꼬리 26=0.7257 % = 3.48×L, 27=0.3901 %, 28=0.2026 %) · 380 경계 22→21·20·19: B1 기대 런 660.6→629.8·595.6·**559.6**(검출 96.76~96.80 % 불변) |
| 정상 빌드 오탐 (G0~G3) | 차단률 — G0 0.5 % · G1 2.0 % · G2 1.5 %+드리프트 σ=0.6 · G3 0.5 %+버스트 λ=0.30 | OBF 0.0/2.4/31.1/65.3 % · HSDM4 0.0/1.3/28.1/77.8 % · KD2.5 0.0/1.4/28.8/78.2 % · KD1.5 0.0/1.5/29.3/81.6 % · KD0.5 0.0/2.3/30.6/85.5 % · POC 0.0/2.3/31.0/85.1 % · EB_OBF 0.0/0.8/2.9/2.1 % · **EB_ADAPT 0.0/1.2/4.6/2.5 %** · EB_ADAPT_F 0.0/1.2/4.6/2.4 % · EB_2S 0.0/0.3/1.8/1.2 % |
| 회귀 검출 (B1~B5) | B1 급성 5 % · B2 회귀+드리프트 · B3 회귀+버스트 · B4 점진 0.5→8 % · B5 3개 5 % | OBF 96.9/65.8/80.5/81.7/100 % · HSDM4 95.3/64.6/52.8/76.2/100 % · KD2.5 95.4/65.1/55.0/76.2/100 % · KD1.5 95.4/65.6/48.7/76.2/100 % · KD0.5 95.4/66.7/42.7/76.2/100 % · POC 95.5/66.9/44.6/76.2/100 % · EB_OBF 83.1/39.5/12.2/60.6/**0.0** % · **EB_ADAPT 86.6/43.5/12.5/64.1/0.0 %** · EB_ADAPT_F 86.6/43.4/12.5/49.1/0.0 % · EB_2S 69.7/34.5/11.9/1.8/0.0 % |
| B3 귀인 · 통합 신뢰도 | B3 오귀인/FDR · 통합 오탐/검출/정확도/PPV/절감 | OBF 19.2/32.5 · 24.67/85.0/80.1/77.5/13.6 % · KD1.5 51.1/57.3 · 28.11/77.2/74.5/73.3/28.4 % · POC 55.3/61.3 · 29.61/76.6/73.5/72.1/31.5 % · EB_OBF 0.1/0.1 · 1.45/39.1/68.8/96.4/2.0 % · EB_ADAPT 0.1/0.1 · 2.07/41.4/69.6/95.2/4.0 % · EB_ADAPT_F 0.1/0.1 · 2.06/38.3/68.1/94.9/12.0 % |
| 적응 전환 진단 (열람 6=380) | EB 안정(P1<0.5) · 유망(CP≥0.5) · 전환 비율, P1 중앙값 | G1 P1 0.05 안정 95 % 유망 24 % 전환 20 % · G2 0.65 44 % 38 % 10 % · G3 1.00 4 % 79 % 1 % · B1 0.10 76 % 91 % **69 %** · B2 0.53 49 % 66 % 32 % · B3 1.00 1 % 99 % 1 % · B4 0.10 77 % 7 % 5 % (열람 7 82 %/66 %) · B5 1.00 0 % 100 % 0 % |
| 드리프트 스윕 | 경계 2.0 %, σ 0→0.60, FWER % | OBF 2.4→4.0→11.0→25.9→51.3→68.0 · KD2.5 1.4→2.6→7.9→21.0→46.6→65.8 · KD1.5 1.5→2.8→8.1→21.4→47.1→66.5 · POC 2.3→3.7→9.4→23.3→49.5→68.5 · EB_OBF 0.7→1.4→3.0→5.1→6.1→7.8 · EB_ADAPT 1.1→2.0→4.7→8.2→10.1→**10.9 %** |
| 버스트 스윕 | 기준 1.5 %, λ 0→0.45, FWER % | OBF 0.0→16.9→37.9→58.5→75.0→93.0→99.5 · KD2.5 0.0→23.4→46.8→65.8→80.5→94.7→99.6 · KD1.5 0.1→26.3→50.8→69.1→83.0→95.6→99.7 · POC 0.1→30.0→55.6→73.3→85.8→96.6→99.8 · EB_OBF 0.0→5.7→8.4→10.2→11.1→13.7→22.4 · EB_ADAPT 0.0→9.4→14.1→15.9→16.2→17.0→**23.7 %** |
| 점진 회귀 스윕 | 1개 지표 0.5 % → p_end(2·3·4·6·8·12 %) 검출력 | p_end=8 %: OBF 81.7 · KD1.5 76.2 · POC 76.2 · EB_OBF 60.4 · EB_ADAPT 63.9 % · 12 %: 100 · 99.9 · 99.9 · 96.1 · 96.2 % |
| 게이트 | 8규칙 × #18~#20 과 같은 8기준(i.i.d. 3 + 비정상 5) + 참고 2행 | **31/64칸 · 0/8 GREEN** (i.i.d. 22/24 · 비정상 9/40) · OBF 3/8 · HSDM4 4/8 · KD2.5 4/8 · KD1.5 4/8 · KD0.5 4/8 · POC 4/8 · EB_OBF 4/8 · EB_ADAPT 4/8 · (참고) EB_ADAPT_F 4/8 · EB_2S 5/8 |

`spending_gate.py` 는 17~20편의 시뮬레이터·이항 꼬리표·베타-이항 구적·EB 사전분포(같은 캘리브레이션)를 재사용하고 고정 시드 합성 스트림과 정확 DP 만 쓴다(실장비 측정 없음). `gate.py` 는 추천 규칙(EB_ADAPT)이 8/8 이 아니면 종료 코드 1을 낸다. 핵심 교훈: ① 곡선은 "기각하느냐"를 바꾸지 않고 "언제"를 바꾼다 — B1 5 % 검출은 95.3~96.8 % 로 거의 같고 기대 런이 660.6(OBF) → 478.8(POC, −27.5 %)로 줄어 savings 가 13.6 → 24.7~31.8 % 로 녹색이 된다. ② 대가는 최종 경계 +1칸(28→29, HSD+2 30) — 램프 검출 81.55 → 76.11 %(−5.4 pp). 8 % 램프 90 % 검출은 hi₇₆₅=26 이 필요한데 그 꼬리는 0.7257 % 로 L 의 3.48배다. ③ 앞당길수록 비정상 α 가 커진다(α burst 65.3 → 86 %, 오귀인 19.2 → 57 %). 곡선만으로는 α drift·burst·오귀인을 못 넘는다. ④ EB 수축(#20)만이 그 셋을 잡지만 단일 회귀 지표(B1·B4·B5)를 과대산포로 읽어 급성 16.9 %·점진 39.4 %·절감 2.0 % 로 되돌린다. ⑤ EB 게이트 적응 소비(EB_ADAPT)는 B1 69 % 전환으로 급성 16.9→13.4 · 점진 39.4→35.9 · 절감 2.0→4.0 을 얻지만, 열람 6에서 아직 안정해 보이는 G2(10 % 전환)에서 새어 α drift 2.9→4.6 % · α burst 2.1→2.5 %. ⑥ 무용 정지는 절감 4.0→12.0 %(G0 평균 384런)을 주지만 열람 6에서 조용한 램프를 조기 통과시켜 점진 35.9→50.9 %. ⑦ 세 빨간 칸은 **앞당김(곡선)** 과 **과대산포 가드(EB)** 가 서로 반대 방향으로 당기는 구조적 맞바꿈이라 어떤 규칙도 8/8 이 못 된다(8규칙 최고 4/8). 다음 편(#22)은 과대산포 증거에서 후보 지표를 빼고 재는 EB-X 와, 열람 6 이전 전환을 허용하되 버스트를 먼저 거르는 적응 소비로 세 칸을 다시 노린다.

## 27. 리드 타임 예산 · 기준선 수명 a*(δ) · 오래된 기준선 폐기 규칙 (로봇 QA #26)

```bash
python3 experiments/physical_ai/lead_time_budget.py --json reports/physical-ai-day26/run.json   # 28 s
python3 experiments/physical_ai/gate26.py --json reports/physical-ai-day26/run.json \
    --out reports/physical-ai-day26/gate.json --txt reports/physical-ai-day26/gate-run.txt          # 35/35 GREEN
python3 -m pytest tests/unit/test_lead_time_budget.py -q                                          # 16 passed
```

25편은 창 W·주기 K 로 기준선 예산을 쟀다. 26편은 기준선을 **교체하는 데 걸리는 시간**을 예산으로 친다 — 창 W=200틱 채우기 + 홀드아웃 V=100틱 검증 = 리드 타임 L=300틱. 6성분 표준화 잔차의 AR(1) φ=0.3 합성 스트림(상관 R·분포 도우미·AR(1) 생성기는 25편 재사용, 고정 시드 261001, 실기 로봇·GPU 월드모델 측정 아님)으로 (A) 리드 타임 동안 옛 기준선을 유지(HOLD)·폐기(EVICT)·점진 혼합(SHRINK)했을 때의 오탐과 계단 검출, (B) 기준선 나이 a 에서 틱당 오탐 = 비중심 χ²₆(λ = λ₀ + c(δ(a−W/2))²(R⁻¹)₀₀) 과 틱당 1 % 가 되는 수명 a*(δ) = W/2 + 1.2416/δ, (C) 7가지 만료 규칙(NEVER · FIXED/ADAPT × EVICT/HOLD/PROACTIVE)의 4,800틱 폐루프, (D) 홀드아웃 검증 V(h=1건 허용)의 오거절과 거절력을 쟀다.

| 갈래 | 실측 (2026-12-23, Linux x86_64 · 4 vCPU · CPython 3.12.16 · numpy 2.5.4 · 합성 스트림) |
|---|---|
| 리드 타임 해부 (A) | 기준선 잡음: HOLD 0.129 · SHRINK 0.088 · EVICT 0 %. 드리프트 δ=0.005(σ/틱) 에서 HOLD **4.049 %**(d² 11.10 vs 6.36) · SHRINK 0.717 % · EVICT 0 %. 계단 +2σ(트리거+50틱) 검출: HOLD **100 %**(지연 중앙값 16틱) · SHRINK 68.5 %(18틱) · EVICT **0 %**. 승격 뒤 후보 창(고장 50틱 포함)이 서면 세 정책 모두 0.077 %(흡수) · 드리프트는 승격 뒤에도 계속 낡아 9.97 % |
| 기준선 수명 (B) | 임계값 F 보정 24.1625 · λ₀ 0.4856(0.1 %) · λ₁ 3.1518(1 %) · λ₁₀ 8.9015(10 %) · c=1.25 · (R⁻¹)₀₀ 1.3836. a*(δ) 이론/실측(3,000에피소드): δ=0.001 1342/1250 · 0.002 **721/738** · 0.003 514/538 · 0.004 **410/398** · 0.006 307/300 · 0.008 255/261 · 0.010 **224/227** — δ 0.002~0.010 전부 8 % 안. 나이 600틱 오탐(실측/이론): 0.002 0.53/0.53 · 0.004 4.64/6.47 · 0.006 27.8/36.6 · 0.008 65.9/81.1 %. 분산 드리프트(κ/틱): 0.0004 **511/510**(s* 1.164) · 0.0002 921/816 · 0.0001 1743/1371 |
| 리드 타임 예산 | 승격 직후 기준선 나이 V + W/2 = 200 · 연속 교체의 최소 만료 나이 **A_min = W/2 + V + L = 500**(= 1.5W + 2V) · A_max 1500 · **δ_crit = 1.2416/(500−100) = 0.0031 σ/틱**(2,400틱에 7.4σ) — 이보다 빠른 드리프트는 A_min=500 안에 1 % 수명이 안 들어온다 |
| 폐기 규칙 폐루프 (C) | 정상 알람(승격): NEVER 0.131(0회) · FIXED_EVICT 0.065(블라인드 45.5 %·7회) · FIXED_HOLD 0.122(7회·오버스테이 45.4 %) · FIXED_PROACTIVE 0.126(**13회**) · ADAPT_EVICT 0.114(13.3 %·2회) · ADAPT_HOLD 0.131(2회) · **ADAPT_PROACTIVE 0.130(3회)**. δ=0.002 알람: NEVER **62.4 %** · FIXED_HOLD 0.778 · FIXED_PROACTIVE 0.475 · FIXED_EVICT 0.177(활성 기준 0.324) · ADAPT_EVICT 0.256 · ADAPT_HOLD 1.001 · ADAPT_PROACTIVE 0.556(승격 9.5회). δ=0.004: NEVER **81.7 %** · FIXED_HOLD **8.61 %** · FIXED_PROACTIVE 3.89 % · FIXED_EVICT 1.04 %(활성 1.92) · ADAPT 는 FIXED 와 같다(A_t 가 하한 500 에 붙음). 분산 드리프트: NEVER 3.64 % · FIXED_PROACTIVE 0.221 % vs ADAPT_PROACTIVE **0.420 %**(평균 드리프트 추정기는 분산 추세를 못 본다). 계단(200틱 검출/지연 후 알람): NEVER 100 %/5.08 % · FIXED_EVICT **68.0 %**/0.233 · FIXED_HOLD 100 %/2.37 · FIXED_PROACTIVE 100 %/0.48 · ADAPT_EVICT **99.0 %**/0.07(블라인드 19.5 %) · ADAPT_HOLD 100 %/1.82 · ADAPT_PROACTIVE 100 %/0.91 |
| 홀드아웃 검증 (D) | h=1 거절(h=0) V=25/50/100/200 — 정상 **0.00/0.25/1.25/2.50 %**(h=0 12.25 %, 홀드아웃 알람 평균 0.14건) · 홀드아웃에서 시작한 +2σ 계단 **33.0/65.5/88.75/98.5 %**(평균 4.96건) · 창을 채우는 동안 이미 있던 고장 0.00/0.00/**0.75**/3.75 %(검증 통과 → 한계) · 드리프트 V=100: δ=0.002 1.25 · 0.004 2.0 · 0.006 4.0 · 0.008 8.0 · **0.010 14.25 %**(V=200 은 δ=0.008 69.75 · 0.010 **85.75 %**) |
| 게이트 | `gate26.py` **35/35 GREEN** (setup 6 · lead_time 7 · lifetime 7 · eviction 8 · promotion 7) · 단위 테스트 16개 |

`lead_time_budget.py` 는 25편 모듈의 분포 도우미·상관행렬·AR(1) 생성기를 그대로 재사용하고, 비중심 χ² 생존함수는 Poisson 혼합(짝수 자유도 생존함수 점화식)으로 직접 구현했다. `gate26.py` 는 모든 주장을 수치로 박아 두고 하나라도 깨지면 종료 코드 1을 낸다. 핵심 교훈: ① **리드 타임 L=300틱은 공짜가 아니다** — 그동안 옛 기준선을 유지(HOLD)하면 드리프트 δ=0.005 에서 틱당 오탐이 4.05 % 로 터지고, 폐기(EVICT)하면 오탐은 0 %지만 그 사이 들어온 +2σ 계단을 0 %밖에 못 잡는다. 점진 혼합(SHRINK)이 오탐 0.72 %·검출 68.5 % 로 사이를 잡는다. ② **기준선 나이는 곧 비중심도다** — 나이 a 에서 오탐은 비중심 χ²₆(λ₀ + c(δ(a−W/2))²(R⁻¹)₀₀), 틱당 1 % 수명은 a*(δ) = W/2 + 1.2416/δ 이고 실측이 8 % 안에 맞는다. 승격 직후 나이(V+W/2=200)에 리드 타임을 더하면 A_min=500 — 이보다 빠른 δ_crit 0.0031 σ/틱 이상에서는 만료 나이 규칙만으로 1 % 아래를 유지할 수 없다. ③ **폐기·유지·예측** — 만료되면 폐기(drop)는 리드 타임이 블라인드가 되어 계단 검출을 잃고(68 %), 유지(hold)는 리드 타임만큼 낡아 오탐을 낸다(8.6 %). 만료 L틱 전에 창을 미리 채우는 **PROACTIVE** 가 블라인드 0 %·검출 100 % 이지만, 드리프트가 δ_crit 보다 빠르면 하루 종일 채우고 갈아야 한다(승격 13회·수집 부하 87 %). ④ **적응 만료는 평균 이동만 본다** — 정상·느린 드리프트에서 승격을 13→3~9.5회로 줄이지만, 분산 드리프트에서는 창 분산 추세가 추정기에 없어 고정 500 보다 오탐이 높다(0.42 vs 0.22 %). ⑤ **홀드아웃 V 검증**은 리드 타임 중에 새로 시작된 고장을 거절한다(2σ 계단 V=100 88.75 % · V=200 98.5 %, 정상 오거절 h=1 1.25 %·h=0 12.25 %). 다만 창을 채우는 동안 이미 들어와 있던 고장은 후보 창 자체가 오염돼 검증을 통과한다(0.75 %) — 알람 중에는 재적립을 시작하지 않는 동결 가드와 함께 써야 한다. 다음 편(#27)은 이 리드 타임을 창 밖으로 — 기준선 교체를 알람 원인(계단·드리프트·분산)에 따라 다르게 예산 배분하는 적응 리드 타임 정책을 다뤄 볼 수 있다.

## 28. EB-X(후보 지표 제외 과대산포) · 버스트 선행 적응 소비 (무선 FW QA #22)

```bash
python3 experiments/wireless/day22/ebx_spending.py --json reports/wireless-day22/run.json   # 79 s (30,000회/설정)
python3 experiments/wireless/day22/gate.py --from-json reports/wireless-day22/run.json \
    --json reports/wireless-day22/gate.json --txt reports/wireless-day22/gate-run.txt          # 27/64 · 0/8 GREEN
python3 experiments/wireless/day22/gate.py --from-json reports/wireless-day22/run.json --method EB_X_BA
python3 -m pytest tests/unit/test_ebx_spending.py -q                                          # 19 passed
```

21편의 후보 EB_ADAPT 는 4/8, 최선은 EB_2S 5/8 이었고 빨간 칸은 miss 급성 13.4 % · miss 점진 35.9 % · savings 4.0 % 였다. 20~21편의 EB 수축은 시간 방향 풀링 피어슨 분산비(12지표 합산)와 지표 방향 교차 산포(중앙값 주변 z² 절사 평균)를 쓰는데, 지표 하나만 5 % 로 튀면 그 지표가 교차 산포를 밀어 올려 **후보 지표 자신**의 경계까지 넓어지는 자기 오염이 생긴다. 22편은 (①) **EB-X** — 시간 방향은 12지표 풀링 그대로 두고 지표 방향 교차 산포만 후보 j 를 뺀 나머지 11지표의 중앙값 주변 절사 평균(양끝 1개씩, 9지표)으로 재고, 두 집단 EB 사전분포를 LOO 캘리브레이션 앙상블(같은 8,000스트림 · 시드 20261239)에서 다시 적합해 지표마다 다른 ρ̃_j 경계를 고른다; (②) **버스트 선행 필터** — 지표별 구간 잔차 r² 의 최댓값 T1 을 쓰고, 상수 실패율 영가설에서 K 가 주어지면 구간 분할이 정확히 Multinomial(K; d_j/n) 이라는 점을 이용해 (look, K) 조건부 몬테카를로 p값(4,000회/칸 · 시드 31415) ≤ 0.01 이면 버스트 의심으로 본다(희박 기저에서 χ² 분위수 근사는 위양성이 3~5 % 로 터진다); (③) **버스트 선행 적응 소비 EB_X_BA** — 21편의 적응 소비를 열람 6 이전인 열람 5(n=189)부터 허용하되, 버스트 의심 스트림·지표는 전환에서 빼고(스트림에 의심이 하나라도 있으면 그 열람의 스트림 전체가 전체 EB 경계로 후퇴), P1_x < 0.5 이고 CP ≥ 0.5 인 지표만 KD1.5 고정 경계로 시험한다.

| 갈래 | 무엇을 쟀나 | 실측 (2026-12-23, Linux x86_64 · 4 vCPU · CPython 3.12.16 · numpy 2.5.4 · 고정 시드 20261223 · 30,000회/설정) |
|---|---|---|
| EB-X 사전분포 | LOO 캘리브레이션 EM (열람 6/7) | mu0 0.223/0.220 · vu0 0.094/0.089 · π1 0.299/0.320 · μ1 1.11/1.34 · τ² 0.179/0.200 (20편 스트림 단위와 거의 같다) |
| EB-X 증거 (열람 6) | 로그 교차 산포 전체 → 후보 제외 · 경계 EB → EB-X(hot) → 고정 | B1 −0.03 → **−0.29** · 23 → 22 → 22 · B4 −0.05 → −0.32 · 23 → 22 → 22 · G2 0.40 → 0.12 · 33 → 25 → 22 · G3 1.29 → 0.92 · 58 → 49 → 22 · B5 3.01 → 2.32 · 70 → 70 → 22 |
| 버스트 선행 필터 | 지표당/스트림 의심률 (열람 5·6·7) | G0 0.1/0.3/0.5 % · G1 0.3/0.6/0.6 % · B1 0.1/0.3/0.5 % · B4 0.1/0.3/0.4 % · G2 0.5/1.1/1.6 % · **G3 12.4/16.9/21.4 % (스트림 79.5/89.1/94.6 %)** · B3 12.0/16.2/20.4 % |
| 정상 빌드 오탐 (G0~G3) | 차단률 — G0 0.5 % · G1 2.0 % · G2 1.5 %+드리프트 σ=0.6 · G3 0.5 %+버스트 λ=0.30 | OBF 0.0/2.4/**31.1**/**65.3** % · KD15 0.0/1.5/29.3/81.6 % · EB_OBF 0.0/0.8/**2.9**/**2.1** % · EB_ADAPT 0.0/1.2/4.6/2.5 % · EB_X 0.0/1.0/**7.2**/**5.3** % · EB_X_BG 0.0/1.0/7.2/**3.9** % · **EB_X_BA 0.0/1.4/10.6/4.4 %** · EB_X_BA6 0.0/1.3/9.6/3.2 % · EB_X_BA_NF 0.0/1.4/11.7/**15.2** % · EB_2S 0.0/0.3/1.8/1.2 % |
| 회귀 검출 (B1~B5) | B1 급성 5 % · B2 회귀+드리프트 · B3 회귀+버스트 · B4 점진 0.5→8 % · B5 3개 5 % | OBF 96.9/65.8/80.5/81.7/100 % · KD15 95.4/65.6/48.7/76.2/100 % · EB_OBF 83.1/39.5/12.2/60.6/**0.0** % · EB_ADAPT 86.6/43.5/12.5/64.1/0.0 % · EB_X 90.5/50.4/23.7/69.3/0.1 % · EB_X_BG 90.4/50.2/22.4/69.3/0.1 % · **EB_X_BA 92.2/55.9/16.0/71.0/6.1 %** · EB_X_BA6 92.0/53.5/14.1/71.0/0.2 % · EB_X_BA_NF 92.6/57.1/28.5/71.6/6.2 % · EB_2S 69.7/34.5/11.9/1.8/0.0 % |
| B3 귀인 · 통합 신뢰도 | B3 오귀인/FDR · 통합 오탐/검출/정확도/PPV/절감 | OBF 19.2/32.5 · 24.67/85.0/80.1/77.5/13.6 % · EB_OBF 0.1/0.1 · 1.45/39.1/68.8/96.4/2.0 % · EB_X 1.6/1.9 · 3.40/46.8/71.7/93.2/3.1 % · EB_X_BG 0.9/1.0 · 3.03/46.5/71.7/93.9/2.9 % · **EB_X_BA 1.0/1.2 · 4.10/48.2/72.1/92.2/7.4 %** · EB_X_BA6 0.5/0.6 · 3.54/46.2/71.3/92.9/5.1 % · EB_X_BA_NF 4.2/5.2 · 7.08/51.2/72.1/87.9/9.0 % |
| 전환·가드 비율 | EB_X_BA 스트림 전환 · 가드 (%) | G1 66/10 · G2 **50**/19 · G3 9/**94** · B1 **96**/5 · B2 73/9 · B3 11/92 · B4 73/5 · B5 17/7 · 필터를 끈 EB_X_BA_NF: G3 전환 32 %·가드 0 %(α burst 15.2 %) |
| 드리프트 스윕 | 경계 2.0 %, σ 0→0.60, FWER % | OBF 2.4→4.0→6.6→11.0→25.9→51.3→68.0 · EB_OBF 0.7→1.4→2.0→3.0→5.1→6.1→7.8 · EB_X 1.0→1.9→3.1→5.0→10.2→14.7→17.2 · EB_X_BA 1.4→2.4→4.0→6.5→13.8→21.3→**25.6 %** |
| 버스트 스윕 | 기준 1.5 %, λ 0→0.45, FWER % | OBF 0.0→16.9→37.9→58.5→75.0→93.0→99.5 · EB_OBF 0.0→5.7→8.4→10.2→11.1→13.7→22.4 · EB_X 0.0→8.8→15.4→20.2→22.8→27.1→37.5 · EB_X_BG 0.0→8.2→14.2→17.9→20.2→23.4→32.8 · EB_X_BA 0.0→11.6→18.2→21.2→22.2→22.2→27.5 % |
| 점진 회귀 스윕 | 1개 지표 0.5 % → p_end(2·3·4·6·8·12 %) 검출력 | p_end=8 %: OBF 81.7 · KD15 76.2 · EB_OBF 60.4 · EB_X 69.5 · EB_X_BG 69.5 · EB_X_BA 71.1 % · 12 %: 100 · 99.9 · 96.1 · 98.6 · 98.6 · 98.5 % |
| 게이트 | 8규칙 × #18~#21 과 같은 8기준(i.i.d. 3 + 비정상 5) + 참고 2행 | **27/64칸 · 0/8 GREEN** (i.i.d. 18/24 · 비정상 9/40) · OBF 3/8 · KD15 4/8 · EB_OBF 4/8 · EB_ADAPT 4/8 · EB_X 3/8 · EB_X_BG 3/8 · **EB_X_BA 3/8** · EB_X_BA6 3/8 · (참고) EB_X_BA_NF 3/8 · EB_2S 5/8 |

`ebx_spending.py` 는 20~21편의 시뮬레이터·EB 사전분포 스케줄·45칸 ρ 격자 경계표를 그대로 재사용하고, 고정 시드 합성 스트림과 결정론적 다항 몬테카를로 표만 쓴다(실장비 측정 없음). `gate.py` 는 추천 규칙(EB_X_BA)이 8/8 이 아니면 종료 코드 1을 낸다. 핵심 교훈: ① **EB-X 는 단일 회귀 검출을 실제로 살린다** — B1 급성 83.1→90.5 %(miss 16.9→9.5 %), B4 60.6→69.3 %, B2 39.5→50.4 %, B3 12.2→23.7 %. 열람 6 에서 가장 뜨거운 후보의 경계가 EB 23 → EB-X 22(고정 22)로 내려오고 로그 교차 산포는 B1 에서 −0.03→−0.29 로 떨어진다. ② **그러나 비정상 α 를 키운다** — α drift 2.9→7.2 %, α burst 2.1→5.3 %. 후보를 뺀 나머지 11지표로 판단하면 시스템 전체가 과대산포일 때 증거가 1/12 만큼 약해지고, 경계 함수가 그 문턱에서 급하다. ③ **버스트 선행 필터는 버스트를 되찾는다** — 지표당 의심률은 i.i.d. 0.3~0.6 %, 드리프트 1.1~1.6 %, 버스트 12.4→21.4 %(스트림 79→95 %). α burst 5.3→3.9 %, 필터를 켠 EB_X_BA 는 15.2→4.4 % 로 필터의 몫이 크다. ④ **전환 시작을 열람 5로 당기면 savings 3.1→7.4 %**(B1 평균 런 688→552)와 급성 9.5→7.8 % 를 얻지만, G2 50 % 전환으로 α drift 7.2→10.6 % 가 된다 — 열람 6 시작(EB_X_BA6)은 그 누수를 절반(9.6 %)으로 줄이고 α burst 도 3.2 % 로 낮추는 대신 savings 5.1 % 다. ⑤ 남은 병목은 **드리프트**다 — 버스트는 구간 몫으로 거르지만 느린 드리프트는 시간 방향 증거(EB 수축)가 유일한 방어선이고, EB-X 는 그 방어선을 조금씩 깎는다. 다음 편(#23)은 드리프트 인식 가드(드리프트 스크린)와 EB-X 경계의 하한을 다뤄 볼 수 있다.

## 29. 알람 원인별 적응 리드 타임 · 보류 재시도 정책 (로봇 QA #27)

```bash
python3 experiments/physical_ai/cause_lead_time.py --json reports/physical-ai-day27/run.json   # 35 s
python3 experiments/physical_ai/gate27.py --json reports/physical-ai-day27/run.json \
    --out reports/physical-ai-day27/gate.json --txt reports/physical-ai-day27/gate-run.txt      # 35/35 GREEN
python3 -m pytest tests/unit/test_cause_lead_time.py -q                                         # 18 passed
```

26편은 리드 타임 L = W + V = 300틱을 예산으로 재고, 그동안의 HOLD·EVICT·SHRINK 와 기준선 수명 a*(δ) 를 쟀다. 27편은 그 리드 타임을 **원인별로 다르게 쓴다** — 트리거 시점에 마지막 800틱을 10틱 블록 80개로 나눠 (1) 블록 평균의 선형 추세 개선 T_lin(드리프트), (2) 변화점 하나를 허용했을 때 선형 대비 개선 T_step(계단), (3) 최근 100틱 중심 공분산 대각합 ÷ 기준선 대각합 var(분산) 를 계산하고, var ≥ 1.30 → VARIANCE · T_step/var ≥ 20 → STEP · T_lin/var ≥ 20 → DRIFT · 나머지 NONE 으로 분류한다(임계값은 정상 스트림 1,500표본으로 교정: q99 T_lin 18.72 · T_step 18.05 · var 1.226). 원인별 예산은 **DRIFT → SHRINK 혼합 창 200·검증 0(200틱)**, **VARIANCE → 공분산 재척도(리드 0틱)**, **STEP → 동결(FREEZE, 기준선을 갈아 끼우지 않음)**, NONE → 표준(W 200 + V 100 = 300틱)이다. 홀드아웃 검증(h=1)이 거절하면 RESTART·SLIDE·EXTEND·CAUSE(거절 시점 원인 재진단) 중 하나로 재시도하고, 6정책 × 6시나리오(정상 · δ=0.002 · δ=0.004 · 분산 드리프트 · 계단 · 계단 뒤 회복)를 4,800틱 폐루프로 돌렸다(27편 폐루프는 검증과 재시도를 포함한다 — 26편은 검증 없이 승격했다).

| 갈래 | 무엇을 쟀나 | 실측 (2026-12-23, Linux x86_64 · 4 vCPU · CPython 3.12.16 · numpy 2.5.4 · 고정 시드 271001 · AR(1) φ=0.3 합성 스트림) |
|---|---|---|
| 진단기 교정 | 정상 1,500표본 q99 (임계값) · 오분류 | T_lin 18.72 (20) · T_step 18.05 (20) · var 1.226 (1.30) → 0.47 / 0.73 / 0.33 % |
| 진단 정확도 | 정상 · 드리프트 · 분산 · 계단 | NONE 99.2 % · DRIFT 96.2/100/99.8 % (δ 0.001/0.002/0.004; T_lin 중앙값 38.9→141.8→550.2) · VARIANCE 80.7/99.2/100 % (κ 0.0002/0.0004/0.0008; var 1.44→1.93→3.29) · STEP 76.5/94.8/90.0 % (시작 +10/+25/+50틱; T_step 28.8→58.1→122.0; +50틱의 10 % 는 VARIANCE 로 읽힘) |
| 예산 배분 해부 (트리거 1개) | STD(300틱 HOLD) vs 원인별 계획 — 리드 알람 · 승격 뒤 | 정상 0.117 % → 0.125 % (NONE 은 STD) · 드리프트 δ=0.005 **4.03 % → 0.497 %**(200틱, 승격 뒤 2.828 → 0.986 %) · 분산 κ=0.0006 **1.942 % → 0.714 %**(재척도, 리드 0틱, var 평균 1.198) · 계단 +2σ **승격 뒤 0.074 %(흡수) → 동결 4.755 %**(리드 중 알람과 같은 값) |
| 보류 재시도 | 계단이 홀드아웃 첫 틱(step_verify) · 창 안(step_window) · 드리프트 | step_verify 승격률 RESTART 100 %(600틱) · SLIDE 100 %(400틱) · EXTEND 49.7 %(500틱) · **CAUSE 13.0 %**(첫 검증 우연 통과 몫; 87 % 동결) · step_window 100 %(CAUSE 99.7 %) · δ=0.012 EXTEND 85.0 vs CAUSE 100 % · δ=0.008 EXTEND 95.0 vs 100 % · 정상은 넷 다 100 %(300틱) |
| 폐루프 정상 · 드리프트 | 알람 % — CAUSE vs ADAPT/FIXED | 정상 CAUSE 0.1199 %(승격 3.0회·부하 19.5 %) vs FIXED 0.1203 %(12.88회·86.7 %) · δ=0.002 **0.2337 %** vs ADAPT 0.588 % (NEVER 62.78 %) · δ=0.004 **0.9804 %** vs ADAPT(=FIXED) 4.2054 % (NEVER 81.87 %) |
| 폐루프 분산 · 계단 · 회복 | 알람 % · 고장 뒤 300~600틱 알람 · 재장전 | 분산 드리프트 CAUSE **0.2645 %**(재척도 1.73회) vs ADAPT 0.3859 % · FIXED 0.2228 % (NEVER 3.4775 %) · 계단 검출 100 %(지연 13.5틱), 뒤 알람 CAUSE **4.3889 %** vs ADAPT 0.85 % · FIXED 0.4167 % · 회복(step_clear): 동결 18.83 % · 뒤 알람 4.2667 % · 재장전 381.5틱 · 회복 뒤 알람 0.1181 % |
| 절제 | 동결만/계획만 끔 | CAUSE_NO_FREEZE 계단 뒤 0.7278 %(동결의 몫) · CAUSE_NO_PLAN 계단 뒤 4.8833 %, 드리프트 0.004 4.2054 %·0.002 0.588 %·분산 0.3841 %(리드 타임 배분의 몫) |
| 게이트 | `gate27.py` | **35/35 GREEN** (setup 6 · diagnose 7 · allocation 6 · retry 6 · loop 10) · 단위 테스트 18개 |

`cause_lead_time.py` 는 25·26편의 분포 도우미·상관행렬·AR(1) 생성기·창 통계(`win_stats`)를 그대로 재사용하고, 고정 시드 합성 스트림만 쓴다(실기 로봇·GPU 월드모델 측정값 없음). `gate27.py` 는 모든 주장을 수치로 박아 두고 하나라도 깨지면 종료 코드 1을 낸다. 핵심 교훈: ① **원인을 가르면 리드 타임 예산을 바꿔 쓸 수 있다** — 드리프트 δ=0.004 에서 ADAPT(=FIXED) 4.2054 % 가 CAUSE 에서 0.9804 % 로 내려간다. 비결은 검증 V 100틱을 건너뛰고(SHRINK·V0) 수집 중 옛 기준선과 점진 혼합하는 것, 그리고 분산 드리프트에서 창을 다시 채우지 않고 공분산만 현 스케일로 곱하는 재척도(리드 0틱)다. ② **계단은 갈아 끼우면 흡수된다** — STD 는 서서히 3.98 % 를 보다가 승격 뒤 0.074 % 로 고장을 삼키지만, 동결(FREEZE)은 기준선을 그대로 두어 4.389 % 로 계단을 계속 보인다(검출 100 %, 지연 13.5틱). 회복(step_clear)하면 최근 50틱 평균이 기준선 안으로 돌아온 뒤 2회 연속 확인에 동결을 풀고 381.5틱 만에 재장전한다. ③ **보류 재시도만 바꿔서는 계단을 못 막는다** — 홀드아웃에서 시작된 계단을 RESTART·SLIDE 는 100 %, EXTEND 는 49.7 % 가 결국 승격해 흡수한다(EXTEND 는 드리프트에서도 조용한 블록을 기다리다 δ=0.012 에서 15 % 를 잃는다). 거절 시점에 원인을 다시 진단해 STEP 이면 동결·DRIFT 면 승격하는 CAUSE 만이 13.0 %(첫 검증을 우연히 통과한 몫)로 막는다. ④ **한계** — 후보 창 안에서 시작된 계단은 창 자체가 오염돼 검증을 통과하고(100 %), 계단이 100틱 분산 창 한가운데 걸치면 10 % 가 VARIANCE 로 읽히며, 드리프트 위에 겹친 계단은 800틱 창에서 선형 추세로 읽힌다. 임계값·진단 주기(CHECK_C 25틱)는 이 합성 스트림에서 교정한 값이다.

## 30. 드리프트 인식 가드 — 시간 방향 기울기 스크린 · EB-X 경계의 하한 (무선 FW QA #23)

```bash
python3 experiments/wireless/day23/drift_guard.py --json reports/wireless-day23/run.json   # 110 s (30,000회/설정)
python3 experiments/wireless/day23/gate.py --from-json reports/wireless-day23/run.json \
    --json reports/wireless-day23/gate.json --txt reports/wireless-day23/gate-run.txt      # 28/64 · 0/8 GREEN
python3 experiments/wireless/day23/gate.py --from-json reports/wireless-day23/run.json --method EB_X_DS
python3 -m pytest tests/unit/test_drift_guard.py -q                                        # 17 passed
```

22편의 후보 EB_X_BA 는 3/8 이었고 α drift 10.6 % · α burst 4.4 % 가 빨간 칸이었다. 드리프트 누수는 두 갈래다 — (1) 시스템 전체가 드리프트하면 후보 지표를 뺀 교차 증거가 1/12 약해져 EB-X 경계가 스트림 EB 경계보다 훨씬 낮게 내려가고(열람 6 뜨거운 지표 중앙값 25 vs 33), (2) 열람 5의 적응 소비(KD 1.5 전환)가 드리프트 증거가 쌓이기 전에 켜진다. 23편은 **드리프트 스크린**과 **EB-X 경계의 하한**을 넣는다. 스크린은 열람 i 의 구간 잔차에서 지표별 시간 방향 기울기 z(코크런–아미티지 선형 대비, t_j = 구간 중점)와 1차 자기상관 acf1 을 구해 12지표의 **중앙값**으로 모은다 — 지표 하나만 오르는 급성 회귀(B1)·램프(B4)는 중앙값을 못 움직이고, 12지표가 각자 흔들리는 드리프트(G2·G3)만 움직인다. 문턱은 EB 사전분포와 같은 캘리브레이션 앙상블의 안정 구간(θ=2 %, 5,600스트림)에서 열람마다 경험적 분위수 q=0.80(운영점)으로 잡고, 한 번 의심되면 그 스트림은 끝까지(sticky) 가드한다. 가드는 ① 경계를 `hi(ρ_eb + ρ_d)` 밑으로 내리지 않고(하한, 드리프트 여유 ρ_d=0.001) ② 적응 소비(KD 1.5 전환)를 막는다. 자기상관 채널은 희박 기저(K<3)에서 잔차가 전부 음수로 몰려 acf1 이 +1 로 튀는 이산 인공물 때문에 K≥3 지표만 쓰며, 게이트 규칙에는 기울기 채널만 넣고 자기상관은 절제 행(EB_X_BA_DSA)으로 분리했다.

| 갈래 | 무엇을 쟀나 | 실측 (2026-12-23, Linux x86_64 · 4 vCPU · CPython 3.12.16 · numpy 2.5.4 · 고정 시드 20261223 · 30,000회/설정) |
|---|---|---|
| 스크린 문턱 | 안정 캘리브레이션 S_slope 분위수 q=0.80 (열람 2~7) | 0.364 · 0.603 · 0.650 · 0.728 · 0.748 · 0.769 |
| 스크린 의심률 (열람 6) | 기울기 채널 · sticky | G0 7.0 · G1 20.2 · **G2 34.7 (sticky 61.2)** · **G3 67.7 (sticky 79.4)** · B1 7.4 · B2 10.2 · B3 66.2 · **B4 10.5 (sticky 17.7)** · B5 9.3 % |
| 기울기 통계 (열람 6) | S_slope 중앙값 / q90 | G1 0.46 / 0.94 · G2 0.60 / 1.23 · G3 1.07 / 2.28 · B1 0.42 / 0.65 · B4 0.47 / 0.79 |
| 경계 하한 진단 (열람 6) | EB 경계 · EB-X(뜨거운 지표) · 하한 hi(ρ_eb+ρ_d) · 낙폭 | G2 33 · 25 (p10 22) · 37 · 낙폭 3 · 결선 95.6 % (열람 5: 23 · 21 · 27 · 낙폭 1) · G1 22 · 22 · 27 · 낙폭 0 |
| α drift 개선 | G2 차단률 % — #22 → 가드 | EB_X_BA 10.6 → **EB_X_BA_DS 4.2** · EB_X_BA_DS0 5.3 → EB_X 7.2 → **EB_X_DS 2.5** · EB_OBF 2.9 · EB_2S 1.8 |
| α burst 개선 | G3 차단률 % | EB_X_BA 4.4 → EB_X_BA_DS 2.7 · EB_X_BA_DS0 3.4 → EB_X 5.3 → **EB_X_DS 1.7** · EB_OBF 2.1 |
| 검출 손해 | B1 급성 · B3 · B4 램프 검출 % | EB_X_BA 92.2 / 16.0 / 71.0 → EB_X_BA_DS 85.4 / 10.5 / 54.4 · EB_X_BA_DS0 90.5 / 14.4 / 67.1 · **EB_X_DS 82.6 / 8.4 / 53.2** · EB_OBF 83.1 / 12.2 / 60.6 |
| 가드 비율 (스트림 %) | 드리프트 가드 · 스위치 · 가드 전체 | EB_X_DS: G1 69.1/0/71.0 · G2 **79.2**/0/81.9 · G3 96.7/0/99.2 · B1 25.7/0/29.0 · B4 38.9/0/41.4 · EB_X_BA_DS: G2 78.2/26.3/80.8 (EB_X_BA 스위치 50.5 %) · G1 69.0/30.5/70.9 |
| 드리프트 스윕 | 경계 2.0 %, σ → FWER % (0→0.60) | EB_X_BA 1.4→2.4→4.0→6.5→13.8→21.3→25.6 · EB_X_BA_DS 0.5→0.8→1.3→2.0→4.2→6.9→9.8 · **EB_X_DS 0.3→0.6→0.9→1.4→2.8→4.4→6.0** · EB_OBF 0.7→1.4→2.0→3.0→5.1→6.1→7.8 |
| 버스트 스윕 | 기준 1.5 %, λ=0.30 → FWER % | OBF 93.0 · KD15 95.6 · EB_OBF 13.7 · EB_X 27.1 · EB_X_BA 22.2 · EB_X_BA_DS 9.7 · **EB_X_DS 7.9** |
| 점진 회귀 스윕 | p_end=8 % 검출력 % | OBF 81.7 · KD15 76.2 · EB_OBF 60.4 · EB_X 69.5 · EB_X_BA 71.1 · EB_X_BA_DS 55.3 · EB_X_DS 53.9 |
| 게이트 | 8규칙 × #18~#22 와 같은 8기준 + 참고 2행 | **28/64칸 · 0/8 GREEN** (i.i.d. 18/24 · 비정상 10/40) · OBF 3/8 · KD15 4/8 · EB_OBF 4/8 · EB_X 3/8 · EB_X_BA 3/8 · EB_X_BA_DS 3/8 · EB_X_BA_DS0 3/8 · **EB_X_DS 5/8** · (참고) EB_X_BA_DSA 4/8 · EB_2S 5/8 |

`drift_guard.py` 는 22편의 EB-X 사전분포·사후량·버스트 선행 필터·45칸 ρ 격자 경계표를 그대로 재사용하고, 고정 시드 합성 스트림과 결정론적 다항 몬테카를로 표만 쓴다(실장비 측정 없음). `gate.py` 는 추천 규칙(EB_X_DS)이 8/8 이 아니면 종료 코드 1을 낸다. 핵심 교훈: ① **드리프트 스크린은 듣는다** — 중앙값 기울기 통계는 B1 7.4 %·B4 10.5 % 에서만 켜지고 G2 34.7 %·G3 67.7 %(열람 6)에서 켜진다. 가드를 넣으면 α drift 10.6→4.2 %(EB_X_BA_DS), EB_X 7.2→2.5 %(EB_X_DS), α burst 4.4→2.7·5.3→1.7 % 로 내려간다. ② **EB_X_DS 가 5/8** — EB_2S 와 같은 점수이지만 miss 급성 17.4 vs 30.3 %·savings 2.5 vs 1.7 % 로 낫고 α drift 2.487 % 로 기준(≤2.5 %)을 간신히 넘겼다. ③ **가드를 켜면 적응 소비는 손해다** — EB_X_BA_DS 는 EB_X_DS 보다 miss 급성(14.6 vs 17.4)·savings(6.3 vs 2.5)를 얻지만 α drift(4.2 vs 2.5)·α burst(2.7 vs 1.7)를 잃어 3/8 이다. 드리프트 아래에서 KD 1.5 전환은 드리프트 증거가 덜 쌓인 열람 5·6 에 켜진다. ④ **여유 ρ_d 의 몫** — EB_X_BA_DS(ρ_d 0.001)는 DS0(ρ_d 0)보다 α drift 5.3→4.2 % 를 얻고 miss 급성 9.5→14.6 %·miss 점진 32.9→45.6 % 를 잃는다. ⑤ **자기상관 채널은 못 쓴다** — 희박 기저 이산 인공물과 B4 오탐으로 EB_X_BA_DSA 는 α drift 3.0 % 를 얻는 대가로 miss 급성 22.5 %·miss 점진 59.2 % 가 됐다. 다음 편(#24)은 드리프트 스크린의 오탐(안정 G1 에서 sticky 61.8 %, B4 17.7 %)을 줄이는 방향 — 기울기 통계를 기저율에 조건부로 표준화하고, 스크린을 적응 소비의 허용 조건(전환 게이트)으로만 쓰는 변형을 다뤄 볼 수 있다.

## 31. 드리프트 위 계단(복합 원인) · 재동결 · 동결 수명 (로봇 QA #28)

```bash
python3 experiments/physical_ai/compound_refreeze.py --json reports/physical-ai-day28/run.json   # 114 s
python3 experiments/physical_ai/gate28.py --json reports/physical-ai-day28/run.json \
    --out reports/physical-ai-day28/gate.json --txt reports/physical-ai-day28/gate-run.txt      # 38/38 GREEN
python3 -m pytest tests/unit/test_compound_refreeze.py -q                                       # 19 passed
```

27편 CAUSE 는 알람 트리거 시점의 원인을 네 가지(NONE·DRIFT·VARIANCE·STEP)로 진단해 리드 타임 예산을 원인별로 나눴고(드리프트 SHRINK·검증 0, 분산 재척도, 계단 동결), 35/35 GREEN 이었다. 그런데 27편의 한계 절이 인정한 두 구멍이 실제로는 더 컸다. (①) **원인을 하나만 가정했다** — 드리프트가 도는 중에 계단이 겹치면 800틱 블록 창에서 선형 추세가 계단을 삼켜 T_step 이 음수가 되고(δ=0.002 + 2σ, 시작 +25틱: T_step 중앙값 −43.6) 27편 분류는 94.0 % 를 DRIFT 로 읽는다. 드리프트 δ=0.004 위 계단이 홀드아웃 검증에서 걸리면 CAUSE 는 거절 시점 재진단에서 DRIFT 를 보고 **승격 100 %** — 계단을 기준선에 흡수한다. 또 +3σ 계단은 최근 100틱 분산 창 한가운데 걸치면 분산비가 1.3 을 넘어 27편 분류의 43.3 % 가 VARIANCE 로 읽히고, VARIANCE 계획(재척도)은 공분산을 부풀려 계단을 부드럽게 만든다. (②) **동결에 수명이 없다** — 27편 동결은 최근 50틱 평균이 기준선 안으로 돌아와야만 풀린다. 영구적인 계단이나 드리프트 위 계단에서는 영원히 동결로 남아 알람 4.4 %(드리프트 위에서는 30~40 % 대)를 끝까지 보인다 — 운영자는 그 줄을 무시하고, 그 순간 감시는 멈춘 것과 같다.

28편은 **복합 원인 진단기(5분류)** 와 **동결 수명 F · 재동결**을 넣는다. ① **T_kink(추세 위 계단)** — 800틱 블록 평균 80개에 선형 추세를 적합한 잔차 r 에 변화점 하나 h̃_c(1[b≥c] 를 [1, x] 에 직교화)를 더했을 때의 SSE 감소 `T_kink(c) = δ_cᵀ R⁻¹ δ_c`(δ_c = h̃_cᵀ r)의 최댓값. 선형 드리프트는 잔차에서 다 빠지므로 T_kink 는 정상과 같은 분포이고(중앙값 15.1~15.4), 계단이 있으면 커진다. ② **T_slope = T_kink − T_step** — 계단 모형 위에 기울기를 더한 개선. 순수 계단은 5.8(임계 20 아래), 드리프트 위 계단은 108.7~354.4 로 갈린다. ③ **분할 분산비 var_seg** — 최근 100틱을 최적 변화점 c* 에서 두 토막 내 각자 중심화해 합동 분산으로 잰다. 계단이 분산 창에 걸쳐 생기던 부푼 분산(+3σ: 1.272 → 1.041)을 걷어 내고 진짜 분산 드리프트(κ=0.0008: 3.146)는 그대로 잡는다. ④ **최근성과 연속 확인** — 드리프트 단독 스트림에서도 T_kink 는 0.47 %/검사 꼴로 우연히 30 을 넘는다(정상과 같은 분포라서). 새 계단은 변화점이 창 끝(최근 120틱, c* ≥ 68)에 있고, kink 경로로 동결할 때는 25틱 간격 두 번 연속 확인한다 — 드리프트 오분류 0.68 → 0.11 %/검사, 연속 이탈 0.010 %/검사. ⑤ **동결 수명 F 와 재동결** — 동결은 영구 상태가 아니라 수명 F 틱을 갖는다. 수명이 다하면 검증 없이 최근 W=200틱 창으로 기준선을 새로 동결한다(재동결) — 계단은 F틱 동안 그대로 경보로 보인 뒤, 새 수준이 기준선으로 확정되고 감시가 이어진다. 회복(최근 50틱 평균이 기준선 안, 연속 2회)은 수명과 무관하게 종전처럼 동결을 푼다.

모든 스트림은 25·26·27편과 같은 6성분 표준화 잔차 [위치 x·y · 속도 x·y · 토크 · 접촉] 의 AR(1) φ=0.3 합성 스트림이고(실기 로봇·GPU 월드모델 측정값 없음), 상관행렬 R·분포 도우미·AR(1) 생성기·창 통계·27편 진단기(`diag_batch`)를 그대로 재사용한다.

| 갈래 | 무엇을 쟀나 | 실측 (2026-12-24, Linux x86_64 · 4 vCPU · CPython 3.12.16 · numpy 2.5.4 · 고정 시드 281001 · 6성분 AR(1) φ=0.3 합성 스트림) |
|---|---|---|
| 정상 교정 | 1,500표본 99.5 % 분위 / 임계값 · 검사당 오분류 | T_lin 17.73/20 · T_step 19.50/20 · var 1.247/1.30 · **T_kink 29.40/30** · **T_slope 18.90/20** → 0.13~0.47 %/검사 |
| 진단 정확도 (18시나리오×600) | 5분류 정확도 (27편 4분류 정확도) | 정상 98.5 (98.7) · 드리프트 δ 0.001/0.002/0.004 **95.3/100.0/99.8** (95.3/100.0/100.0) · 분산 κ 0.0004/0.0008 **99.0/100.0** (99.2/100.0) · 계단 +2σ +10/+25/+50틱 **81.3/99.2/99.2** (78.3/94.0/88.0) · **+3σ +25틱 99.5 (56.7)** |
| 드리프트 위 계단 (+2σ) | 5분류 DRIFT_STEP % (27편 정확도 % — 대부분 DRIFT 로 읽음) | δ=0.001 +25/+50틱 **94.5/91.8** (38.0/0.8 · +STEP 4.3/8.2 → 계단 계열 98.8/100) · δ=0.002 +25/+50/+100틱 **99.3/100.0/99.7** (94.0/58.5/5.3) · δ=0.004 +25/+50틱 **99.8/100.0** (91.2/85.5) · δ=0.002 +3σ +25틱 **99.3** (40.0) |
| T_slope 분리 | 중앙값 (임계 20) | 순수 계단 +25/+50/+3σ **5.84/5.81/5.87** vs 복합 δ0.002+2σ 108.74 · δ0.002+2σ·50틱 117.70 · δ0.004 242.78 · δ0.004·50틱 354.37 · δ=0.001+2σ 37.29/33.30 · δ=0.002+3σ 128.75 |
| 분할 분산비 | +3σ 계단 +25틱 var 중앙값 (옛 분산비) · VARIANCE 오분류 % | **1.041** (1.272) · VARIANCE 오분류 **0.2** (43.3) · +2σ +25/+50틱 1.004/0.986 (1.119/1.165) · 분산 드리프트 κ=0.0004 1.922 (1.94, 99.0 %) · κ=0.0008 3.146 (3.197, 100.0 %) |
| 홀드아웃 거절 재진단 (N=300) | 검증 거절 % · 거절 뒤 행동 (27편 → 28편) | 순수 계단 91.0 % · FREEZE 99.7 → 99.7 · δ=0.001+계단 95.3 % · 99.7 → 99.7 · **δ=0.002+계단 97.3 % · 승격 3.8 → 0.0 (동결 95.9→99.7)** · **δ=0.004+계단 100.0 % · 승격 100 → 0 (동결 0→100)** · δ=0.002 단독 거절 0.3 % · 승격 100 → 100 · 정상 거절 1.0 % · 새 창 100 → 100 |
| 폐루프 정상 · 드리프트 | 알람 % — CAUSE vs CAUSE_K_F1200 vs F600 (CAUSE_K ∞) | 정상 0.1290 vs **0.1283** vs 0.1283 (0.1283) · δ=0.002 0.2362 vs 0.2514 vs 0.2384 (**0.7862** — 수명 없는 거짓 동결) · δ=0.004 1.0062 vs 1.0076 vs 1.0076 (1.0076) · 분산 드리프트 0.2511 vs 0.2591 vs 0.2591 (0.2591) · ADAPT 정상 0.1337·0.5942·4.5888·0.4178 |
| 폐루프 계단 (지속) | 검출 % · 300~600틱 알람 % · 재동결 뒤 % · 전체 알람 % | CAUSE 100 · 3.9222 · — · 2.2768(영구 동결 53.25 %) · CAUSE_K 100 · 4.5278 · — · 2.5822 · **F1200 100 · 4.5278 · 0.1416 · 1.3319** · F600 100 · 4.5278 · 0.1188 · 0.7395 · F300 100 · **0.7056** · 0.1266 · 0.4623 (가시성 소실) · ADAPT 100 · 0.9944 |
| 드리프트 위 계단 (δ=0.002 + 계단) | 동결까지 틱 중앙값 · 알람 % · 300~600틱 · 재동결 뒤 % | CAUSE 78.0틱 · 32.4449 · 34.4944 · — · CAUSE_K 44.0틱 · 34.7681 · 39.1611 · — · **F1200 44.0 · 13.8601 · 39.1611 · 0.1698** · F600 4.4623 · F300 1.7246 · 4.7056 · 0.2369 · ADAPT 2.4786 · 5.2556 · NEVER 63.5457 · 99.9889 |
| 계단 뒤 회복 (800틱) | 재동결 횟수 · 알람 % · 재장전 틱 · 회복 뒤 알람 % | CAUSE_K 0 · 18.89 % 동결 · 380.0 · 0.1212 · **F1200 0 · 0.9373 · 380.0 · 0.1212(무변)** · **F600 2.0 · 1.4736 · 2029.0 · 0.9289**(수명 < 회복) · F300 2.0 · 0.8326 · 730.0 · 0.1092 · CAUSE 0 · 0.7928 · 376.5 · 0.1201 · ADAPT 395.5 · 0.1146 |
| 두 번째 계단 (1,600틱 뒤) | 알람 % · gap(1차 동결 뒤~2차 전) · 2차 검출 % · 2차 뒤 300~600틱 | CAUSE 17.0399 · 3.9021 · 100 · 61.2167 · CAUSE_K 17.6960 · 4.1646 · 100 · 63.3167 · **F1200 2.4739 · 2.3792 · 98.33(지연 16틱) · 5.2278** · F600 1.2975 · 0.1187 · 100 · 4.7167 · F300 0.7467 · 0.1104 · 100 · 0.5722 · ADAPT 0.8145 · 0.1479 · 100 · 0.7722 |
| 동결 수명 스윕 | 계단 알람 % (F 300→600→1200→2400→∞) | **0.4623 → 0.7395 → 1.3319 → 2.4714 → 2.5822** (가시성 300~600틱: 0.7056 → 4.5278 → 4.5278 → 4.5278 → 4.5278) · 드리프트 위 계단 1.7246 → 4.4623 → 13.8601 → 34.3496 → 34.7681 |
| 게이트 | `gate28.py` | **38/38 GREEN** (setup 6 · diagnose 12 · refusal 5 · loop 15) · 단위 테스트 19개 |

`compound_refreeze.py` 는 27편 모듈(`cause_lead_time`)을 그대로 불러다 쓰고 고정 시드 합성 스트림만 쓴다(실기 측정 없음). `gate28.py` 는 모든 주장을 수치로 박아 두고 하나라도 깨지면 종료 코드 1을 낸다. 핵심 교훈: ① **추세 위 계단은 따로 재야 보인다** — 드리프트 위 계단에서 T_step 은 −43.6 이다(선형 추세가 계단을 삼킨다). 선형 적합 뒤 잔차의 변화점 T_kink 는 65.6, 계단 위 기울기 T_slope 는 108.7 로 갈라 5분류 정확도가 94.0 → 99.3 %(δ=0.002, +25틱), 5.3 → 99.7 %(+100틱), 홀드아웃 거절 뒤 승격(흡수) 3.8 → 0 %(δ=0.004 는 100 → 0 %)가 된다. ② **분산비는 계단에 오염된다** — 최근 100틱을 통째로 중심화하면 계단이 든 창의 분산이 부푼다(+3σ: 1.272, 43.3 % 가 VARIANCE). 최적 변화점에서 두 토막 내 각자 중심화하면 1.041 로 돌아오고(오분류 0.2 %), 분산 드리프트는 그대로 잡는다. ③ **수명 없는 동결은 감시를 멈춘 것과 같다** — 영구 계단에서 CAUSE 는 53.25 % 를 동결로 살며 알람 2.2768 %, 드리프트 위 계단에서는 32.4 % 까지 오른다. 수명 F=1200 재동결은 계단 가시성(300~600틱 4.5278 %)을 그대로 유지하면서 전체 알람 1.3319 %(드리프트 위 13.86 %), 재동결 뒤 0.14~0.17 % 로 돌아온다. ④ **수명은 회복 시간보다 길어야 한다** — F=600 은 800틱 회복 계단 도중에 재동결이 걸려(2회) 기준선이 계단 위에 남고, 돌아올 때 재장전 2029틱·회복 뒤 알람 0.93 % 로 F=1200(380틱·0.12 %)보다 나쁘다. 반대로 F=300 은 가시성(300~600틱 0.71 %)을 잃는다. ⑤ **한계** — 드리프트 위 계단 동결은 계속되는 드리프트를 안고 알람이 부푼다(F1200 13.86 % — 드리프트 0.002 단독 CAUSE 0.24 % 의 58배). 동결 중 기준선을 드리프트 추정 기울기로 따라 옮기는 변형은 추정기(3W 이동평균 차분)가 계단 자체에 오염돼(순수 계단에서 기울기를 계단/600 으로 읽음) 계단을 서서히 흡수하므로 채택하지 않았다. 진입하다 2번째 계단이 재동결 직전 창에 걸치는 경계(F1200 에서 2차 검출 98.33 %, 한 스트림 누락)도 남았다. 임계값·분할 조건은 이 합성 스트림에서 교정한 값이다.

## 32. 기저율 조건부 드리프트 스크린 · 적응 소비 전환 게이트 (무선 FW QA #24)

```bash
python3 experiments/wireless/day24/drift_screen_v2.py --json reports/wireless-day24/run.json   # ~170 s
python3 experiments/wireless/day24/gate24.py --from-json reports/wireless-day24/run.json \
    --json reports/wireless-day24/gate.json --txt reports/wireless-day24/gate-run.txt          # 29/64 · 0/8 GREEN
python3 -m pytest tests/unit/test_drift_screen_v2.py -q                                         # 19 passed
```

23편 드리프트 스크린(`S_slope = median_m z²` 정규근사, 문턱 q=0.80)은 `EB_X_DS` 로 5/8 이었지만, 기저율에 따라 오탐률이 크게 흔들렸다(θ=0.5 % sticky 13 % · θ=2 % 62 % · θ=4 % 87 %). 24편은 기울기 통계를 **총 실패 수 K 에 조건부로 표준화**한다. 열람 i, K 를 고정하면 구간 분할은 Multinomial(K; d_j/n) 이므로 (열람, K) 조건부 다항 표(4,000회/K · K≤60, seed 20261224)에서 선형 대비 `T = Σ c_j k_j` 의 정확한 조건부 꼬리를 mid-p 로 읽어 `z_m = Φ⁻¹(1−p_m)`, `S_cond = median_{K_m≥1} z_m²` 를 만든다(K≥1 지표 6개 미만은 맑음). 문턱은 안정 앙상블 경험적 분위수이며 기준 운영점을 q=0.05(열람당 5 %)로 낮췄다. 스크린의 쓰임도 나눠 잰다 — 하한 가드(`EB_X_DS_CK`: 의심 스트림 `hi ← max(hi, hi(ρ_eb+ρ_d))`, ρ_d=0.001)와 **적응 소비 전환 게이트**(`EB_X_BA_GATE`: 의심이면 하한+KD1.5 전환 금지, 맑으면 #22 버스트 선행 적응 소비), 게이트만(`EB_X_BA_GATE0`: 하한 없이 전환만 차단).

| 갈래 | 무엇을 쟀나 | 실측 (2026-12-24, Linux x86_64 · 4 vCPU · CPython 3.12.16 · numpy 2.5.4 · 고정 시드 20261223+ · 9시나리오×30,000회 · 합성 스트림, 실장비 측정 없음) |
|---|---|---|
| 기저율 무관성 | i.i.d. θ 별 조건부 스크린 sticky (열람 2..7) vs 구 스크린 | θ 0.5 % 0.0→14.3 (구 0.0→25.8) · 1 % 0.8→19.0 (2.2→49.3) · 1.5 % 2.5→22.1 (9.0→60.7) · 2 % 3.0→23.2 (18.8→69.8) · 4 % 2.3→26.3 (48.6→86.9) — 열람 3~6 의 열람당 의심률은 모든 θ 에서 4~6 % |
| 스크린 진단 (열람 6, n=189) | 조건부 의심/sticky (구 의심/sticky) | G0 4.6/8.7 (7.0/13.1) · G1 5.5/**20.0** (20.2/**61.8**) · G2 16.1/31.9 (34.7/61.2) · G3 55.5/73.1 (67.7/79.4) · B1 4.5/10.5 (7.4/14.9) · B2 9.6/17.2 (10.2/16.8) · B3 52.0/71.9 (66.2/79.2) · B4 7.2/12.1 (10.5/17.7) · B5 4.6/15.3 (9.3/20.2) |
| 9개 시나리오 (정상=차단률 · 불량=검출력 %) | EB_X_DS(#23 추천) · EB_X_DS_CK · EB_X_BA_GATE · EB_X_BA_GATE0 | G1 0.4/0.8/1.1/1.3 · G2 **2.5/4.2/7.0/9.3** · G3 1.7/1.8/2.9/3.8 · G0 0/0/0/0 · B1 82.6/85.7/88.0/92.0 · B4 53.2/60.0/61.5/70.5 · B3 오귀인 0.3/0.3/0.7/0.8 · savings 2.5/2.5/6.6/6.8 · EB_X_BA 10.6·7.8·7.4 (참고) |
| 가드·스위치 % | G1·G2·B4 가드 % / 스위치 % | EB_X_DS_CK 23.8/48.0/22.2 (스위치 0) · EB_X_BA_GATE 23.8/47.0/22.2 (스위치 G1 55.6·G2 39.2·B4 57.8) · EB_X_BA_DS 69.0/78.2/38.8 (스위치 30.5/26.3/45.8) · EB_X_BA (스위치 65.8/50.5/72.7) |
| 운영점 q 격자 (EB_X_DS_CK) | q 0.05→0.25: G2 차단% · G2 가드% · B1 검출% · B4 검출% | 4.17→1.91 · 48.0→91.3 · 85.7→70.0 · 60.0→37.4 (q=0.18: 2.24·84.6·72.7·41.0 → 5/8 이지만 B1/B4 가 구 스크린보다 나쁨) |
| 스윕 | σ=0.60 FWER% · λ=0.30 FWER% · 램프 8 % 검출% | EB_X_DS 6.0·7.9·53.9 · EB_X_DS_CK 9.6·9.8·60.5 · EB_X_BA_GATE 16.9·13.6·62.1 |
| 게이트 | `gate24.py` (8규칙 × 8기준) | **29/64칸 · 0/8 GREEN** (직전 28/64 — 23편의 EB_X_BA_DS·EB_X_BA_DS0 두 규칙을 새 두 규칙으로 교체) · OBF 3 · KD15 4 · EB_OBF 4 · EB_X 3 · EB_X_BA 3 · **EB_X_DS 5** · EB_X_DS_CK 4 · EB_X_BA_GATE 3 · (참고) EB_X_BA_DS 3 · EB_X_BA_GATE0 3 · EB_X_DS_CK_Q18 5 · EB_2S 5 · 단위 테스트 19개 |

`drift_screen_v2.py` 는 22·23편의 EB-X 사전분포·경계표·버스트 표를 그대로 재사용하고 고정 시드 합성 스트림과 (열람, K) 조건부 다항 표만 쓴다(실장비 측정 없음). `gate24.py` 는 추천 규칙(EB_X_DS)이 8/8 이 아니면 종료 코드 1을 낸다. 핵심 교훈: ① **기저율 조건부 표준화는 보정을 고친다** — 정규근사 z 는 희박 K 에서 이산·치우침을 못 담아 θ=0.5 % 와 θ=4 % 의 오탐이 3.4 배 벌어졌는데, 조건부 mid-p 는 모든 기저율에서 열람당 4~6 % 로 평평해졌다(G1 sticky 61.8→20.0 %, θ=4 % 86.9→26.3 %). ② **오탐을 줄이면 드리프트 커버리지가 준다** — q=0.05 의 조건부 스크린은 G2 가드 커버리지 48.0 %(구 79.2 %)라 α drift 4.17 %(구 2.49)로 기준(≤2.5 %)을 넘겼고, q 격자에서 α drift 와 B1/B4 미탐이 정확히 맞바뀐다(q=0.18 에서 2.24 % 통과·5/8, 그러나 B1 72.7·B4 41.0). 구 스크린의 기저율 의존이 0.5 % 기저(B1·B4)에서 우연히 보수적으로 작동해 미탐을 줄여 준 몫이 컸다. ③ **전환 게이트만으로는 경계 누수를 못 막는다** — 전환만 차단(`EB_X_BA_GATE0`)은 G2 스위치 50.5→39.2 %, α drift 10.6→9.3 % 에 그쳤다(EB_X 단독 7.2 % 의 경계 누수가 더 큼). 스크린이 의심을 덜 잡으면 하한과 무관하게 EB-X 경계가 드리프트에서 낮아진다. ④ **한계** — 이 합성 모형(G2: 기저 1.5 % + 지표별 독립 AR(1) σ=0.6·φ=0.7)에서 조건부 기울기 스크린의 G2/G1 판별력이 약해, 오탐 5 %/열람에서 G2 sticky 는 31.9 %(구 61.2 %)에 머문다. 조건부 표준화의 값은 보정의 투명성이지 이 게이트 점수의 향상이 아니었다(29/64 vs 28/64). 다음 편(#25)은 드리프트 검출기 자체를 바꾸는 방향 — EB-X 경계의 드리프트 누수 원인(리브-원-아웃 증거가 드리프트에서 1/12 얇아지는 몫)을 드리프트 공분산 추정으로 보완하거나, 스크린 통계를 기울기 대비 대신 조건부 순위·런 통계로 바꿔 G2/G1 판별력을 재는 쪽.

## 33. 동결 중 드리프트 성분 분리 추정 · 분할 재동결 (로봇 QA #29)

```bash
python3 experiments/physical_ai/freeze_drift_est.py --json reports/physical-ai-day29/run.json   # ~151 s
python3 experiments/physical_ai/gate29.py --json reports/physical-ai-day29/run.json \
    --out reports/physical-ai-day29/gate.json --txt reports/physical-ai-day29/gate-run.txt       # 31/31 GREEN
python3 -m pytest tests/unit/test_freeze_drift_est.py -q                                          # 20 passed
```

28편은 드리프트 위 계단을 DRIFT_STEP 으로 읽어 동결하고 수명 F=1200틱 뒤 재동결했다 — 영구 동결의 알람 부풂(32~35 %)을 13.86 % 로 줄였지만 두 구멍이 남았다. ① 동결은 기준선을 계단 앞 수준에 묶어 두므로 계속되는 드리프트가 그대로 쌓여 동결 중 300~600틱 알람이 순수 계단 4.53 % 에서 39.16 %(전체 13.86 %)로 부푼다. 3W 이동평균 차분으로 기준선을 따라 옮기던 변형은 계단 자체를 기울기로 읽어(순수 계단에서 계단/600) 계단을 서서히 흡수해 거절했었다. ② 재동결 창(W=200)이 두 번째 계단과 겹치면 창이 계단 양쪽을 섞어 새 기준선이 두 번째 계단의 일부를 흡수한다(28편 step_two gap 1,600틱에서 한 스트림 누락, 98.33 %).

29편은 두 가지를 고친다. ① **평행선 회귀** — 마지막 800틱을 10틱 블록 80개로 나눠 U_b = α + β·x_b + γ·1[b ≥ c] 를 후보 c 4..76 중 잔차 최소인 곳에서 적는다. 절편 이동 γ 가 계단을 먹으므로 공통 기울기 β 는 계단에 오염되지 않은 드리프트 성분이다(변화점을 뺀 두 토막의 기울기를 하나로 묶은 것). 기울기 증거 T_slope = x_cᵀx_c·βᵀΣ⁻¹β 가 게이트 TH_TRACK(32.0 — 정상 2,000표본 99.5 % 분위 31.98, 변화점 선택 때문에 정규근사 χ²₆ 문턱 16.81 의 약 2배)을 넘을 때만 동결 기준선을 변화점 앞 직선의 연장선으로 옮긴다. 동결에 들어간 체크에서 닻(수준)을 잡고, 창에 계단 증거(절편 이동의 마할라노비스 jump_ev ≥ 1.5)가 보이면 다시 잡으며, 계단이 창 밖으로 나가면 계단 없는 선형 기울기로만 갱신한다. ② **분할 재동결 가드** — 재동결 수명이 다한 체크에서 창 [t−W, t) 의 10틱 블록 20개 경계 c=4..16 마다 T_split(c) = (dᵀR⁻¹d)/(1/c + 1/(20−c)) 를 최대로 하는 변화점을 찾는다. 최댓값 ≥ TH_SPLIT(31.0 — 정상 1,500창 q995 25.2, 드리프트 창 오탐 0.5 %)이면 재동결 창을 그 변화점 앞([cp−W, cp))으로 밀어 계단 전 수준으로 재동결하고 수명을 다시 센다.

| 갈래 | 무엇을 쟀나 | 실측 (2026-12-24, Linux x86_64 · 4 vCPU · CPython 3.12.16 · numpy 2.5.4 · 고정 시드 291001+ · 6성분 AR(1) φ=0.3 합성 스트림) |
|---|---|---|
| 기울기 문턱 교정 | 정상 2,000표본 T_slope 분위수 | q50 11.11 · q90 19.52 · q99 29.41 · q995 31.98 · q999 34.91 → 문턱 32.0 오탐 0.5 % (χ²₆ 99.5 % 16.81 의 약 2배 — c 선택 편향) |
| 계단 오염 | β₀ 중앙값 (참 0) · 절편 이동 · 게이트 % | null −0.00000 (gate 0.8 %) · +2σ +0.00004 (jump 1.96 · gate 0.2 %) · +3σ +0.00008 (jump 2.93 · gate 0.0 %) vs 3W 차분 **+0.00213 / +0.00319** (현재 수준 1.48 — 계단 74 % 흡수) |
| 드리프트 회복 | β₀ 중앙값 · RMSE · T_slope · gate % | δ 0.001 0.00102 / 0.00045 / 27.0 / 37.0 % · 0.002 0.00200 / 0.00046 / 75.6 / 94.3 % · 0.004 0.00404 / 0.00047 / 266.2 / 100.0 % |
| 드리프트 위 계단 회복 | β₀ · jump · T_slope · gate % (3W 차분) | δ0.002+2σ **0.00205** · jump 1.95 · 96.0 · **100.0 %** (3W 차분 0.00411) · δ0.004+2σ **0.00402** · jump 1.97 · 360.3 · 100.0 % (3W 차분 0.00612) · RMSE 0.00027 |
| 기울기 표준오차 | 중앙값 z/틱 (1,200틱 누적) | 0.00026~0.00032 → 0.31~0.38σ (추적 잡음 크기) |
| 분할 창 검정 | 정상 1,500창 최댓값 · 드리프트 600창 · 위치별 검출력 | 정상 q50 10.3 · q99 23.3 · q995 25.2 · q999 27.8 (문턱 31.0 오탐 0.07 %) · 드리프트 δ0.002 중앙 12.3 · q99 28.7 · 오탐 0.5 % · +2σ 위치 4~16블록(뒤 160~40틱) 100.0 % · 18블록(뒤 20틱) 54.0 % · +3σ 18블록 99.0 % |
| 폐루프 정상 · 드리프트 | 알람 % (CAUSE_K_F1200 → TRACK → NAIVE) | 정상 0.1355 → 0.1355 → 0.1359 (TRACK_NG 0.1348 이나 동결 1.52 % vs 0.23 %) · δ0.002 0.2685 → **0.2391** (동결 0.43→0.04 %) → 0.2395 · δ0.004 0.9442 그대로 · 분산 0.2801 그대로 |
| 폐루프 순수 계단 +2σ | 알람 % · 300~600틱 · 검출 200틱 · unfreeze | CAUSE 1.3333 · 4.5556 · 100.0 · 0.08 → **TRACK 1.3373 · 4.5333 · 100.0 · 0.08** (gate 0.2 % · 추적 몫 1.7 %) → NAIVE **0.5928 · 0.8889 · 90.0 · 5.92**(계단 흡수) · TRACK_NG 1.1797 · 4.7389 · 98.33 |
| 폐루프 계단 뒤 회복(800틱) | 알람 % · 300~600틱 | CAUSE 1.0475 · 5.2444 → TRACK 1.0971 · 5.2278 (+0.05 %p, gate 0.5 %) → TRACK_NG 1.6054 · 5.8444 → NAIVE 0.3601 · 0.8833 |
| 폐루프 드리프트 위 계단 | 알람 % · 300~600틱 · 검출 200틱 · 재동결 뒤 | CAUSE 13.7565 · 37.6833 · 100.0 · 0.1671 → **TRACK 1.2457 · 4.5000 · 96.67 · 0.1671** (전체 11.0배 · 가시 창 8.4배 감소, gate 94.0 % · 추적 몫 100 % · 재동결 1.0) → TRACK_NG 1.2605 · 4.7278 → NAIVE 3.2047 · 5.4611 · 95.0 (unfreeze 4.62 · 재동결 0) |
| 폐루프 두 번째 계단(gap 1,600틱) | 알람 % · late2 % · 검출2 % · 겹침 % | CAUSE = TRACK = TRACK_SPLIT 2.5609 · 4.4222 · 100.0 · 0.0 (분할 0회) → NAIVE 1.0551 · 0.8056 · 90.0 |
| 경계 gap 1,100틱 (겹침 100 %) | late2 % · 전체 알람 % · 분할 재동결 · 검출2 % | CAUSE/TRACK 0.0889 · 3.0982 · 0.0 · 100.0 → **SPLIT 4.2556 · 4.2221 · 1.0 · 100.0** |
| 경계 gap 1,200틱 (겹침 100 %) | 같은 열 | TRACK 0.5056 · 1.8228 · 0.0 · 100.0 → **SPLIT 4.4889 · 2.8554 · 0.83 · 100.0** |
| 경계 gap 1,300/1,400/1,500틱 (창 뒤 100 %) | late2 % · 검출2 % · 분할 재동결 | 5.0444 / 4.9056 / 4.7056 · 100.0 / 98.33 / 100.0 · 0.0 (SPLIT = TRACK) |
| 경계 gap 1,000틱 (창 앞 100 %) | late2 % · gap 알람 % · 검출2 % | 0.1667 · 4.8417 · 100.0 (지연 0틱, 244틱만 보이고 재동결이 흡수 — 남은 한계) |
| 게이트 | `gate29.py` | **31/31 GREEN** (setup 6 · slope 6 · split 4 · loop 10 · boundary 5) · 단위 테스트 20개 |

`freeze_drift_est.py` 는 28편 모듈(`compound_refreeze`)의 AR(1) 생성기·창 통계·5분류 진단기·폐루프를 그대로 확장해 쓰고 고정 시드 합성 스트림만 쓴다(실기 측정 없음). `gate29.py` 는 모든 주장을 수치로 박아 두고 하나라도 깨지면 종료 코드 1을 낸다. 핵심 교훈: ① **기울기의 답은 계단을 절편 이동으로 빼는 것이다** — 3W 이동평균 차분은 순수 계단 +2σ 를 0.00213 의 기울기로 읽고 현재 수준을 1.48(계단의 74 %)까지 끌어올려 동결을 무너뜨렸다(unfreeze 5.92회 · 검출 90 %). 평행선 회귀는 같은 계단에서 β₀ +0.00004, 절편 이동 1.96 으로 갈라 주고, 드리프트 위 계단에서 β₀ 0.00205(참 0.002)를 되찾아 게이트 100 % 로 켜진다. ② **동결 중 알람 부풂의 8할은 드리프트였다** — 드리프트 위 계단에서 전체 알람 13.7565 → 1.2457 %(11.0배), 300~600틱 알람 37.6833 → 4.5000 %(순수 계단 4.53 % 와 같아짐). 대가는 조기 검출 100 → 96.67 %(2/60 스트림이 계단+200틱 안에 알람을 못 냄) — 드리프트가 보태던 알람을 걷어 낸 몫이다. ③ **게이트가 있어야 계단을 지킨다** — 문턱 32.0 은 정상 0.8 %·+2σ 계단 0.2 % 에서만 켜져 순수 계단 알람(1.3333 → 1.3373 %)을 거의 건드리지 않는다. 게이트 없이 항상 추적하면 정상 동결 0.23 → 1.52 %, 계단 뒤 회복 1.0475 → 1.6054 % 로 잡음이 들어온다. ④ **재동결 창이 두 번째 계단을 먹는다** — gap 1,100/1,200틱(창 겹침 100 %)에서 28편식 재동결은 2차 계단을 거의 통째로 흡수해 300~600틱 알람이 0.09 / 0.51 % 에 그쳤다. 분할 가드는 창을 변화점 앞으로 밀어 late2 를 4.26 / 4.49 % 로 되살리고 검출2 100 % 를 지킨다. 대가로 2차 계단이 다음 수명(1,200틱) 동안 4.5 %/틱 보이므로 전체 알람이 3.10 → 4.22 %, 1.85 → 2.86 % 로 오른다(조용함 대신 흡수하지 않음). ⑤ **한계** — 같은 경계라도 2차 계단이 창 앞에 먼저 들어오면(gap 1,000틱, before 100 %) 가드는 켜지지 않고 재동결이 계단을 흡수한다(late2 0.17 %, 244틱만 보임). 또 분할 검정은 창 끝 20틱 안의 계단을 54 % 밖에 못 잡고, 추적 잡음(기울기 표준오차 0.00026~0.00032 z/틱 → 1,200틱 누적 0.31~0.38σ)은 합성 모형에서 교정한 값이다. 다음 편(#30)은 재동결 전 최소 가시 시간(수명 연장)이나 계단 뒤 기준선을 드리프트 직선에 맞춰 재는 방향이 남았다.

## 34. EB-X 경계의 드리프트 공분산 보완 · 조건부 순위·런 스크린 (무선 FW QA #25)

```bash
python3 experiments/wireless/day25/drift_cov_rank.py --json reports/wireless-day25/run.json   # ~150 s
python3 experiments/wireless/day25/gate25.py --from-json reports/wireless-day25/run.json \
    --json reports/wireless-day25/gate.json --txt reports/wireless-day25/gate-run.txt          # 30/64 · 0/8 GREEN
python3 -m pytest tests/unit/test_drift_cov_rank.py -q                                         # 15 passed
```

24편은 기울기 대비를 기저율 K 에 조건부로 표준화한 스크린을 만들었지만 ① q=0.05 에서 G2 드리프트 커버리지가 48 % 로 떨어져 α drift 4.17 %(구 스크린 EB_X_DS 2.5 %·5/8), ② EB-X 경계가 드리프트에서 1/12 얇아지는 몫이 남았다. 25편은 두 숙제를 직접 잰다. ① **드리프트 공분산 보완** — 구간 Pearson 잔차의 lag-1 자기공분산을 AR(1) 로 적분한 K_acf 는 모든 시나리오·열람에서 0 이었다(G2 look 7 e_mean +0.054 · c_mean −0.053: 잔차 수준 공분산은 스트림 합계 K 를 먹는 p̂ 가 흡수해 음수로 남는다). 작동한 보완은 **스트림 풀링 하한 ρ̃_j ← max(ρ̃_j, ρ20)**(EB_X_PF) — EB-X 가 제외한 11/12 대신 12지표 전체 EB 증거를 하한으로 되돌린다. 약한 고리 진단: G2 look 7 차단 6.72 % 의 뚫은 지표 ρ̃ 0.0004 vs 스트림 최대 ρ̃ 0.0044. 풀링 하한은 G2 look 7 차단 6.72→2.5 %·G3 3.44→1.2 % 로 잡지만 B1 검출 90.5→82.5 %(EB_OBF 83.1) — EB-X 의 단일 지표 이득을 되돌려 준다. ② **조건부 순위(Spearman)·런(부호열 런 수) 스크린** — (열람, K) 다항 표 4,000회(seed 20261225, K≤90)로 mid-p 표준화. G2/G1 판별력은 기울기 대비가 더 낫다(q=0.05 sticky 2..6: G2/G1 승수 기울기 1.60 vs 순위 1.15·런 1.32·max 1.07) — 선형 대비가 AR(1) 드리프트의 국소 최강 검정이고, 순위·런은 버스트 특이도가 높다(G3 의심률 73.1 %→16.3/24.9 %). 게이트는 **30/64칸 · 0/8 GREEN**(24편 29/64) — EB_X_PF 4/8(α drift 2.9), EB_X_DC_RR 3/8(α drift 5.7), 참고 EB_X_PF_CK 5/8(α drift 2.2·B1 79.1), 스탠딩 최선 EB_X_DS 5/8 유지. 단위 테스트 15개.

## 35. 정적 분석 CI 게이트 — cppcheck 임베디드 결함 샘플 · ruff·mypy·bandit (정적 분석 QA #1)

```bash
python3 experiments/static_analysis/gate_static.py --repo-report \
    --json reports/static-analysis/run.json --md reports/static-analysis/summary.md   # ~24 s (도구 4종)
python3 -m pytest tests/unit/test_static_analysis_gate.py -q                          # 23 passed (도구 없으면 22 + 1 skip)
```

동적 테스트(SIL·HIL·E2E) 앞에 **정적 분석**을 CI 문으로 붙인 첫 실험이다. 범용 임베디드·전장
패턴 7범주를 단순화한 `c_samples/buggy_samples.c`(NULL 역참조 · 배열 경계 · 미초기화 변수 · 버퍼
경계 · 음수 시프트 · 메모리 누수 · 0 나눗셈)와 Python 결함 샘플(`python_samples/buggy_samples.py`)
을 두고, 도구가 버그본의 필수 규칙 ID 를 전부 검출하고 수정본(`fixed_samples`)은 0건인지
`gate_static.py` 가 판정한다. 공개 저장소 CI 러너에서는 상용 도구(Coverity·QAC·Polyspace)를
라이선스 때문에 실행할 수 없으므로 무료 도구만으로 매번 같은 기준의 문을 세웠다. cppcheck 의
`cwe` 필드로 결함 범주를 CWE 번호로 참고 매핑한 수준이며 MISRA 인증·적합성 판정이 아니다.

로컬 실측(Linux x86_64 · CPython 3.12.16 · cppcheck 2.22.0 · ruff 0.17.8 · mypy 2.5.0 · bandit
1.9.4, strict 실행 3.1 s): **cppcheck** 버그본 9건/7규칙(`arrayIndexOutOfBounds` 2 · `nullPointer` 2
· `bufferAccessOutOfBounds` 1 · `uninitvar` 1 · `shiftNegative` 1 · `memleak` 1 · `zerodivcond` 1)
→ 수정본 0건(억제 `cppcheck-suppress unreadVariable` + 사유 주석 1건) · **ruff** 11건
(`F401` 2, `B006`·`E722`·`F841`·`S105`·`S108`·`S301`·`S307`·`S311`·`S602` 각 1) → 0건 · **mypy
--strict** 9건(`no-any-return` 3 · `type-arg` 3 · `index` 1 · `return-value` 1 · `operator` 1)
→ 0건 · **bandit** 8건(`B403`·`B404`·`B301`·`B307`·`B311`·`B105`·`B108`·`B602` 각 1) → 0건(정당한
`# nosec` + `# noqa` 2건에 사유 주석) · 게이트 스크립트 자신도 ruff·mypy --strict·bandit 0/0/0건
→ **strict PASS**. 기존 저장소 정보성 요약(비차단): cppcheck(`cpp/safety_monitor/src`) 1건
(`useStlAlgorithm`) · ruff 9,399건(154파일; `E501` 4,870 · `S101` 3,621 · `UP006` 206 · `B905` 128
· `B007` 66 · `F401` 56 · `F841` 37 · `I001` 37) · mypy 비엄격 514건(69파일; `index` 144 ·
`assignment` 103 · `arg-type` 91 · `attr-defined` 52 · `operator` 26 · `call-overload` 24 ·
`union-attr` 19) · bandit 3,766건(80파일; `B101` 3,621 · `B311` 63 · `B603` 30 · `B404` 14 · `B314` 9
· `B607` 9 · `B105` 7 · `B405` 7). 레거시까지 차단하면 CI 가 영구히 빨간불이 되므로 **신규
`experiments/static_analysis/` + 게이트 스크립트만 엄격 차단**, 레거시는 정보성 리포트로 분리
했다. CI 워크플로는 `.github/workflows/static-analysis.yml`(apt cppcheck + pip ruff·mypy·bandit,
strict 게이트 · repo 정보성 `|| true` · 단위 테스트 · 아티팩트 업로드). 억제는 규칙 ID 단위로
좁히고 사유 주석을 의무화했으며 파일 전체 제외는 쓰지 않는다. 단위 테스트 23개
(`tests/unit/test_static_analysis_gate.py`: 파서 4종 · 행렬 판정 · 샘플 계약 · 스텁 진입점 · 도구가
있을 때만 도는 통합 1건).

## 36. 레거시 기준선 래칫 게이트 — 테스트 assert 분리 · 우선순위 버킷 · cppcheck useStlAlgorithm 정리 (정적 분석 QA #2)

```bash
python3 experiments/static_analysis/baseline_ratchet.py \
    --json reports/static-analysis/ratchet.json --md reports/static-analysis/ratchet.md   # ~16 s · PASS
python3 experiments/static_analysis/baseline_ratchet.py --update-baseline               # 기준선 갱신
python3 -m pytest tests/unit/test_static_analysis_gate.py tests/unit/test_baseline_ratchet.py -q   # 23 + 16
```

정적 분석 QA #1 은 신규 `experiments/static_analysis/` 에만 엄격 문(strict)을 걸고 레거시는 정보성
요약으로 남겼다. #2 는 레거시에 **문턱**을 건다 — 기존 부채는 그대로 인정하되 **늘지 않을 때만**
CI 를 통과시키는 baseline/ratchet 게이트다. 그 전에 레거시 숫자가 실제로 무엇인지 분해했다.

- **테스트 코드 `assert` 오탐 분리(`test_idiom`)**: 레거시 raw 검출 13,783건 중 7,378건(53.5 %)이
  `tests/` 아래의 `assert` — ruff `S101` 3,689건 · bandit `B101` 3,689건이다. 경로에 `tests`
  세그먼트가 있으면 test scope 로 나누고 test scope 의 `S101`/`B101` 은 게이트 계산에서 뺀다.
  source scope 의 assert(`experiments/physical_ai`·`fault_injector`·`sim` 등 10건)는 그대로 게이트
  대상이다. 분리 후 게이트 대상은 **6,405건**(source 5,263 + test 비관용구 1,142)이다.
  도구별: cppcheck raw 0(정리 전 1) · ruff raw 9,477 → gated 5,788(source 4,703 · test 1,085) ·
  mypy 462 → 462 · bandit raw 3,844 → gated 155(source 98 · test 57).
- **규칙 우선순위 버킷**: `critical_security`(bandit 전 규칙 · ruff `S*` · cppcheck 메모리/경계/NULL
  규칙) 283건 · `type_bug`(mypy 전 코드 · ruff `F`/`B`/`E9`/`W6` · cppcheck warning/error/perf/portability)
  762건 · `style`(ruff `E501` 4,870 포함) 5,360건.
- **래칫 비교**: `baseline.json` 대비 규칙별(`scope:rule`)과 도구별 `gated_total` 을 비교해 하나라도
  늘면 FAIL(종료 코드 1), 같으면 PASS, 줄면 PASS + `recommend_update`("--update-baseline 로 내릴 것").
  한 규칙이 줄고 다른 규칙이 같은 수만큼 늘어 합계가 같아도 FAIL 이다. 새 규칙(기준선 0 → 1)도 FAIL.
- **mypy 기준선 고정**: repo 요약 mypy 가 로컬 514건 vs CI 462건으로 달랐던 원인은 로컬에 설치된
  서드파티 패키지 스텁이었다. `scan_mypy_repo()` 에 `--no-site-packages` 를 붙여 양쪽 462건으로
  맞췄다(같은 규칙별 분포: index 144 · arg-type 85 · assignment 81 · attr-defined 52 · operator 25 ·
  union-attr 19).
- **cppcheck `useStlAlgorithm` 1건**: `cpp/safety_monitor/src/safety_monitor.cpp:40` 의
  `all_finite()` raw loop 가 유일한 검출이었다. `<algorithm>` 의 `std::all_of` + `noexcept` 람다로
  정리해 cppcheck 0건(1 → 0). CI `cpp safety monitor (C++17 · GoogleTest 30)` 초록불 유지.
  래칫이 `PASS + 기준선 하향 권고`를 냈고 `--update-baseline` 으로 cppcheck gated 0 을 확정했다.
- **CI 반영**: `.github/workflows/static-analysis.yml` 에 ratchet 단계 추가(`reports/static-analysis/ratchet.json`
  · `ratchet.md` → Step Summary·아티팩트). 단위 테스트 16개(`tests/unit/test_baseline_ratchet.py`:
  경로 정규화 · scope 분리 · 버킷 · 테스트 관용구 제외 · 증가 FAIL · 감소 PASS+권고 · 합계 동일
  규칙 이동 FAIL · 신규/소멸 규칙 · JSON 왕복 · CLI). 전체 `pytest` 1,071 passed(1,055 + 16).

## 37. cppcheck 심화 결함 7종 · 오탐 억제 관리 대장 CI 게이트 (정적 분석 QA #3)

```bash
python3 experiments/static_analysis/gate_static.py --advanced-only \
    --json reports/static-analysis/advanced.json --md reports/static-analysis/advanced.md   # 7/7 검출 · 수정본 0건
python3 experiments/static_analysis/suppression_ledger.py \
    --ledger experiments/static_analysis/suppressions.json \
    --json reports/static-analysis/suppression-ledger.json \
    --md reports/static-analysis/suppression-ledger.md --repo-audit                          # 14/14 PASS · 범위 밖 130건
python3 -m pytest tests/unit/test_suppression_ledger.py tests/unit/test_advanced_c_samples.py -q   # 16 + 6 passed
```

#1 은 C 결함 7범주(Null 역참조·배열 경계·미초기화·버퍼 경계·음수 시프트·메모리 누수·0 나눗셈)를
`buggy_samples.c` 로, #2 는 레거시 기준선 래칫을 세웠다. #3 은 두 방향을 보탠다.

- **cppcheck 심화 결함 7종(`c_samples/advanced_*.c`)**: `pointerSize`(함수 매개변수 `int *buf` 에
  `sizeof(buf)` → 포인터 크기 8B 만 memset · CWE-467) · `deallocuse`(free 뒤 역참조 UAF · CWE-416) ·
  `doubleFree`(오류 경로와 공통 경로에서 같은 포인터를 두 번 free · CWE-415) ·
  `returnDanglingLifetime`(지역 변수 `&sample` 반환 · CWE-562) · `knownConditionTrueFalse`
  (`int` 길이에 16을 더한 `unsigned` 래핑 검사가 항상 거짓 · CWE-570) · `unsignedLessThanZero`
  (`attempts < 0` · CWE-570) · `memsetValueOutOfRange`(memset 채움값 256 · CWE-686). 기존 7 규칙 ID 와
  겹치지 않고, cppcheck 2.16.2(구버전 확인)·2.22.0(로컬)·2.19.0(CI apt) 모두 버그본 7건/7ID ·
  수정본 0건이다. `unsigned` 비교 한 줄은 2.22.0 이 `compareValueOutOfTypeRangeError` 로 바꿔
  보고해 ID 가 갈렸으므로, 버전 간 같은 ID 로 나오는 래핑 검사 줄만 채택했다. `gate_static.py`
  `--advanced-only` 가 `ADVANCED_CPPCHECK_IDS` 7개를 박고 판정한다.
- **오탐 억제 관리 대장(`suppression_ledger.py` + `suppressions.json`)**: 코드 안의 모든 억제
  주석(`cppcheck-suppress` · `# noqa` · `# nosec`)을 **주석 토큰에서만**(Python `tokenize` COMMENT,
  C 는 문자열·문자 리터럴 밖 주석 구간) 스캔해 대장과 `(file, tool, rule_id)` 다중집합으로 대조한다.
  미등록(`unregistered`) · 만료(`expired`) · 사유 누락(`missing_reason`) · 필수 필드 누락
  (`missing_field`) · 날짜 형식(`invalid_date`) · stale(코드에서 사라짐 또는 중복 등록) ·
  TTL 초과(`ttl_exceeded`, `policy.ttl_limit_days` 365) 중 하나라도 있으면 종료 코드 1 이다.
  관리 범위는 #1·#2 와 같은 원칙으로 `experiments/static_analysis` 만 차단하고, 범위 밖 레거시는
  `--repo-audit` 로 정보성만 센다.
- **실측(2026-12-24, Linux x86_64 · CPython 3.12.16 · cppcheck 2.22.0 · ruff 0.17.8 · mypy 2.5.0 ·
  bandit 1.9.4)**: 심화 버그본 **7건/7ID**(`deallocuse` · `doubleFree` · `knownConditionTrueFalse` ·
  `memsetValueOutOfRange` · `pointerSize` · `returnDanglingLifetime` · `unsignedLessThanZero` 각 1) →
  수정본 **0건** PASS(0.71 s). 억제 대장 **14건**(bandit 6 · ruff 7 · cppcheck 1) = 대장 14항목 전부
  일치, 위반 0건 PASS · 관리 범위 밖 레거시 **130건/46파일**(ruff `# noqa` 130) 정보성. 14항목은 모두
  소유자 `static-analysis-qa` · `created_on` 2026-12-24 · `expires_on` 2027-06-30(188일 ≤ 365일). 새
  단위 테스트 22개(`test_suppression_ledger.py` 16: 스캔 3·대조 10·CLI 2·실제 저장소 계약 1,
  `test_advanced_c_samples.py` 6: ID 계약·expect 마커·evaluate·CLI 스텁·통합) — assert 80개가
  늘어 레거시 raw 는 ruff 9,477→9,557 · bandit 3,844→3,924 이지만 test scope assert 관용구로 빠져
  래칫 게이트 대상은 **6,405건 그대로 PASS**(증가 0 · 감소 0). 전체 `pytest` **1,093 passed**
  (기존 1,071 + 22). CI 워크플로 `.github/workflows/static-analysis.yml` 에 `cppcheck advanced`
  (`--advanced-only`) · `suppression ledger` 단계와 단위 테스트 2파일을 추가했다.

## 38. Python 심화 결함 11종 · cppcheck MISRA 애드온 실측 · 레거시 억제 130건 분류 (정적 분석 QA #4)

```bash
python3 experiments/static_analysis/gate_static.py --advanced-python-only \
    --json reports/static-analysis/advanced-python.json --md reports/static-analysis/advanced-python.md   # 11종 검출 · 수정본 0건
python3 experiments/static_analysis/misra_probe.py \
    --json reports/static-analysis/misra-probe.json --md reports/static-analysis/misra-probe.md            # 참고 매핑 · 인증 아님
python3 experiments/static_analysis/legacy_suppressions_report.py \
    --json reports/static-analysis/legacy-suppressions.json --md reports/static-analysis/legacy-suppressions.md   # 130건 · 비차단
python3 -m pytest tests/unit/test_advanced_py_samples.py tests/unit/test_legacy_suppressions_report.py tests/unit/test_misra_probe.py -q   # 7 + 8 + 9 passed
```

#1 은 C 결함 7범주, #2 는 레거시 기준선 래칫, #3 은 C 심화 결함 7종과 억제 대장 CI 게이트를 세웠다.
#4 는 "C 만 위험한 게 아니다" — 테스트·자동화 스크립트(Python)의 보안·타입 결함과, 지금까지
정보성 수치로만 보던 두 가지(MISRA 애드온·범위 밖 레거시 130건)를 실측해 정리했다.

- **Python 심화 결함 11종(`python_samples/advanced_*.py`)**: #1 의 8범주와 겹치지 않는 보안 6종 —
  `os.system` 셸 인젝션(ruff `S605` · bandit `B605`) · `yaml.load(Loader=Loader)` 안전하지 않은
  역직렬화(`S506` · `B506`) · `hashlib.md5` 약한 해시(`S324` · `B324`) · `tempfile.mktemp`
  (`S306` · `B306`) · `except Exception: pass` 예외 삼킴(`S110` · `B110`) · SQL f-string
  (`S608` · `B608`) — 과 타입 5종 — `Optional` 속성 접근(`union-attr`) · `Optional` 을 `int()` 에
  전달(`arg-type`) · 타입 없는 함수(`no-untyped-def` + ruff `ANN001`·`ANN201`) · 인자 수 불일치
  (`call-arg`) · 빈 리스트 타입 주석 누락(`var-annotated`). `gate_static.py --advanced-python-only`
  가 `ADVANCED_PY_REQUIRED_IDS` 8/5/6개 ID 를 박고 판정한다. 버그본 ruff 8건/8ID · mypy 5건/5코드 ·
  bandit 6건/6ID → 수정본 0/0/0건 PASS(1.35 s). 수정본의 정당한 억제는 subprocess 3건(S603·B404·B603,
  셸 없이 인자 배열로만 실행)뿐이고 `suppressions.json` 대장 SUP-015~017 로 등록했다. PyYAML 타입
  스텁이 없어 `import yaml` 줄에만 `# type: ignore[import-untyped]` 를 붙였다.
- **cppcheck `--addon=misra` 실측(`misra_probe.py`)**: cppcheck 2.22.0(cppcheck-wheel 1.5.3)에
  `addons/misra.py` 가 들어 있어 규칙 텍스트 파일 없이도 `--addon=misra` 가 실행됐고, CI의 apt
  cppcheck 2.19.0 에서도 같은 결과가 나왔다. 수정본
  `fixed_samples.c` **20건/8규칙** · `advanced_fixed.c` **22건/6규칙**(합계 42건 · 9규칙, 1위
  `misra-c2012-8.4` 16건)이 참고 매핑으로 나왔다. 메시지는 `misra violation (use --rule-texts=<file>
  to get proper output)` 일반 문구뿐이다 — MISRA 규칙 텍스트는 라이선스상 배포할 수 없어 저장소에
  넣지 않았고, cppcheck 2.x 에서 텍스트를 쓰려면 애드온 JSON 설정이나 `cppcheck --dump` →
  `misra.py --rule-texts=` 경로가 필요하다(`--rule-texts` 는 cppcheck CLI 옵션이 아니다). 애드온이
  없는 환경이면 `Did not find addon misra.py` 를 그대로 `addon_error` 로 기록한다. **MISRA C 2012
  적합성 인증도 규칙별 준수 판정도 아닌 참고 매핑**이며, 수정본에도 스타일 위반이 남는 이유를 솔직히 적는다.
- **범위 밖 레거시 억제 130건 분류(`legacy_suppressions_report.py`)**: `suppression_ledger.py` 의
  `out_of_scope_directives()` 를 공유해 정보성 수치(130건 · 46파일 · ruff 130)를 규칙별로 나눴다 —
  `E402` 112(45파일) · `E731` 12(7파일) · `BLE001` 4(4파일) · `B018` 1 · `SLF001` 1. 사유 있음 8건 /
  없음 122건. 점진 등록 웨이브: 1(기계적·저위험) **124건 95.4%** = `E402`·`E731`(experiments/wireless
  60 · physical_ai 36 · experiments 루트 22 · tests 6) / 2(예외·정확성 검토) 5건 = `BLE001`·`B018` /
  3(비공개 멤버) 1건 = `SLF001`. 회귀를 만들지 않도록 비차단(종료 코드 항상 0) 감사 리포트다.
- **실측(2026-12-24, Linux x86_64 · CPython 3.12.16 · cppcheck 2.22.0 · ruff 0.17.8 · mypy 2.5.0 ·
  bandit 1.9.4)**: `scan_mypy_repo()` 에 `--exclude experiments/static_analysis` 를 붙여 ruff·bandit
  repo 스캔과 경계를 맞췄다(buggy_samples.py 타입 오류 3건이 레거시 수치에 섞여 있던 것을 분리 —
  mypy **462 → 459건**, `baseline.json` 하향 갱신). 억제 대장 **19건**(bandit 8 · ruff 10 · cppcheck 1)
  = 대장 19항목 전부 일치 · 위반 0건 PASS, 관리 범위 밖 130건 정보성. 래칫 게이트 대상 **6,402건
  PASS**(증가 0 · 감소 0, raw 14,232 중 테스트 assert 7,830 제외). 새 단위 테스트 22개
  (`test_advanced_py_samples.py` 7: ID 계약·expect 마커·evaluate·CLI 스텁·repo mypy 제외·실도구 통합,
  `test_legacy_suppressions_report.py` 8: 버킷·사유·집계·CLI·저장소 계약, `test_misra_probe.py` 9:
  파서·부재 감지·스텁 프로브·CLI·실 cppcheck 통합) — 전체 `pytest` **1,117 passed**(기존 1,093 + 24).
  CI 워크플로 `.github/workflows/static-analysis.yml` 에 `Python advanced`(`--advanced-python-only`) ·
  `misra probe`(정보성) · `legacy suppressions`(정보성) 단계와 단위 테스트 3파일을 추가했다.

## 39. 정적 vs 동적(뮤테이션) 검출 비교 · E402 웨이브 1 정리 (정적 분석 QA #5)

```bash
python3 experiments/static_analysis/mutation_compare.py \
    --json reports/static-analysis/mutation-compare.json --md reports/static-analysis/mutation-compare.md   # 4사분면 5/4/2/1
python3 experiments/static_analysis/legacy_suppressions_report.py \
    --json reports/static-analysis/legacy-suppressions.json --md reports/static-analysis/legacy-suppressions.md   # 116건 · 38파일
python3 experiments/static_analysis/baseline_ratchet.py \
    --json reports/static-analysis/ratchet.json --md reports/static-analysis/ratchet.md   # gated 6,402 PASS
python3 experiments/static_analysis/suppression_ledger.py --ledger experiments/static_analysis/suppressions.json \
    --json reports/static-analysis/suppression-ledger.json --md reports/static-analysis/suppression-ledger.md --repo-audit   # 20 = 20 PASS
python3 -m pytest tests/unit/test_mutation_compare.py -q   # 11 passed
```

#1~#4 는 정적 도구의 문(게이트)과 억제 대장을 세웠다. #4 마지막에서 다음 숙제로 꼽았던
"정적 vs 동적 검출 비교"와 "E402 112건 웨이브 1 정리"를 하나의 견본 배치로 실측했다.

- **뮤턴트 12종 4사분면(`mutation_compare.py` · `mutation_samples/python/`)**: 결정론적
  뮤턴트 `m01`~`m12` 를 두고 정적 축(ruff `E,F,W,B,S,UP,I,ANN` · mypy `--strict` · bandit)과
  동적 축(뮤턴트별 pytest 테스트 1파일, 통과=생존 · 실패=킬)을 따로 쟀다. 실측 **정적만 5 ·
  동적만 4 · 둘 다 2 · 생존 1**. 정적만 — M04 미사용 변수(ruff `F841`) · M05 Iterable 인덱싱
  (mypy `index` · `no-any-return`) · M06 `shell=True`(ruff `S602` · bandit `B404`/`B602`) ·
  M07 `eval`(ruff `S307` · bandit `B307`) · M10 SQL f-string(ruff `S608` · bandit `B608`).
  동적만 — M01 오프바이원 · M02 부호 반전 · M03 상수 변경 · M09 0 나눗셈 가드 누락. 둘 다 —
  M08 None 가드 누락(mypy `union-attr` · `AttributeError`) · M12 `int + str`(mypy `operator` ·
  `TypeError`). 생존 — M11 `price < 0` → `<= 0` (테스트가 `0` 경계를 안 봐서 통과, 정적 도구도
  경계 의미는 모름). 표본·테스트에는 억제 주석을 붙이지 않았다. `MUTANTS` 에 기대 사분면·기대
  정적 규칙 ID·기대 동적 결과를 박아 두고 하나라도 어긋나면 종료 코드 1(도구·pytest 미설치 시 2).
  로컬 실행 11.4 s(ruff 0.17.8 · mypy 2.5.0 · bandit 1.9.4 · pytest 9.2.0).
- **레거시 E402 웨이브 1 14건 정리**: `experiments/physical_ai/` 의 `except ImportError:` fallback
  블록 안(들여쓰기) import 에 붙은 불필요한 `# noqa: E402` 14건(13파일 — `gate20`~`gate29` 10 ·
  `bottlenecks.py` 1 · `nonlinear_closed_loop.py` 2 · `sysid_active.py` 1)을 제거했다(# type: ignore 는
  유지). 정리 전후: 범위 밖 레거시 억제 **130건·46파일 → 116건·38파일**, `E402` **112건·45파일 →
  98건·32파일**, `experiments/physical_ai` 버킷 36→22(`E402` 25→11 · `E731` 11 그대로), 웨이브 1
  124→110, 사유 있음 8 그대로/없음 122→108. 수정 파일 `ruff --select E402` 0건 · `py_compile` OK.
  래칫은 raw ruff 9,762 · bandit 4,129(새 단위 테스트 assert 포함)에서 test 관용구 분리 후 gated
  **6,402건 그대로 PASS**다. `mutation_compare.py` 의 E402 억제 1건은 `suppressions.json` SUP-020 으로
  등록해 억제 대장 **20 = 20 일치**(bandit 8 · ruff 11 · cppcheck 1)를 유지했다.
- **실측(2026-12-24, Linux x86_64 · CPython 3.12.16)**: 뮤테이션 행렬 5/4/2/1 · 뮤턴트 12종 · 뮤턴트당
  pytest 1회(11.4 s) · legacy 116건·38파일 · ratchet 6,402 PASS · ledger 20=20 PASS · strict 4/4 PASS ·
  advanced 7/7→0 · advanced-python 19→0. 새 단위 테스트 11건(`tests/unit/test_mutation_compare.py`)과
  저장소 계약 갱신(`test_legacy_suppressions_report.py` 116건/38파일 · `test_suppression_ledger.py` 20건)
  을 포함한 전체 `pytest` 수치는 이 절을 커밋한 뒤 마지막 CI·로컬 실행으로 확인해 아래에 적는다.
  CI 워크플로 `.github/workflows/static-analysis.yml` 에 `Mutation compare` 단계와 단위 테스트 파일 1개,
  Step Summary·아티팩트에 `mutation-compare.md` 를 추가했다.

## 40. C 뮤턴트 쌍둥이 · 래칫 버킷별 예산 게이트 (정적 분석 QA #6)

```bash
python3 experiments/static_analysis/c_mutation_compare.py \
    --json reports/static-analysis/c-mutation-compare.json --md reports/static-analysis/c-mutation-compare.md   # 4사분면 3/2/4/1
python3 experiments/static_analysis/bucket_budget.py --policy experiments/static_analysis/bucket_policy.json \
    --json reports/static-analysis/bucket-budget.json --md reports/static-analysis/bucket-budget.md               # critical 283 · type_bug 759 · style 5,360 WARN
python3 experiments/static_analysis/baseline_ratchet.py \
    --json reports/static-analysis/ratchet.json --md reports/static-analysis/ratchet.md   # gated 6,402 PASS
python3 experiments/static_analysis/suppression_ledger.py --ledger experiments/static_analysis/suppressions.json \
    --json reports/static-analysis/suppression-ledger.json --md reports/static-analysis/suppression-ledger.md --repo-audit   # 23 = 23 PASS
python3 -m pytest tests/unit/test_c_mutation_compare.py tests/unit/test_bucket_budget.py -q   # 32 passed
```

#5 에서 예고한 두 축 — **C 뮤턴트 쌍둥이(정적 vs 동적 검출 비교)** 와 **래칫 버킷별 예산
게이트** — 를 하나로 묶어 실측했다.

- **C 뮤턴트 쌍둥이(`c_mutation_compare.py` · `mutation_samples/c/`)**: #5 의 Python 뮤턴트
  12종에 대응하는 C 결함·뮤턴트 10종(`c01`~`c10`)을 두고 정적 축(cppcheck)과 동적 축(컴파일·
  실행)을 따로 쟀다. 각 C 파일의 `main()` 이 테스트 하네스이고, 동적 축은 일반 빌드
  (`gcc -O1`)와 sanitizer 빌드(`-fsanitize=address,undefined`, 환경이 막으면 `undefined`)를
  컴파일·실행해 종료 코드 0 이 아니면 킬(테스트 실패·시그널·sanitizer 보고)로 본다. 실측
  **정적만 3 · 동적만 2 · 둘 다 4 · 생존 1**. 둘 다 — C04 NULL 가드 누락(`nullPointer`, -11
  SIGSEGV) · C05 배열 경계 초과(`arrayIndexOutOfBounds`, 일반 빌드는 생존·UBSan 킬) · C06 이중
  해제(`doubleFree`, -6 SIGABRT) · C07 0 나눗셈(`zerodivcond`, -8 SIGFPE). 정적만 — C03 미사용
  변수(`unreadVariable`) · C08 메모리 누수(`memleak`, LSan 끔) · C09 미초기화 변수(`uninitvar`).
  동적만 — C01 오프바이원 루프 경계 · C02 부호 반전. 생존 — C10 `price < 0` → `<= 0` (테스트가
  0 경계를 안 봐서 통과). ASan 이 그림자 메모리 예약을 못 잡는 환경에서는 `undefined` 로
  폴백하고 고른 모드를 리포트에 남긴다(로컬 `undefined` 3.1 s · gcc 14.2.0 · cppcheck 2.22.0).
- **래칫 버킷별 예산 게이트(`bucket_budget.py` · `bucket_policy.json`)**: 단일 합계 6,402건
  대신 버킷마다 정책을 명문화했다. `critical_security`(283)는 **zero_growth**(증가 0 허용,
  도구·폴더별 상한도 기준선과 같음), `type_bug`(759)는 **capped**(총량 + 도구·폴더·규칙별
  21개 상한, 목록에 없는 새 규칙·폴더는 상한 0), `style`(5,360)은 **budget**(허용치 5,360
  이하 PASS · 감축 목표 5,200 초과는 WARN 비차단 · 규칙별 상한 없이 총량 안 이동 허용).
  실측 critical 283 PASS · type_bug 759 PASS · style 5,360 WARN(목표까지 160건) · 위반 0건 PASS
  (로컬 13.7 s).
- **단위 테스트 32건 추가**: `test_c_mutation_compare.py` 15건(카탈로그 10종 분포 4/3/2/1 ·
  억제 주석 부재 · sanitizer 폴백 프로브 · evaluate 판정 · 스텁 CLI · 실도구 통합) ·
  `test_bucket_budget.py` 17건(집계·테스트 관용구 제외 · 보안 1건 증가 FAIL · 보안 도구 상한
  이동 FAIL · 타입 폴더/새 규칙/새 폴더 상한 FAIL · 스타일 목표 초과 WARN · 허용치 초과 FAIL ·
  규칙 간 이동 PASS · 정책 스키마 검증 · 저장소 정책 계약 · 실도구 통합).
- **억제 대장**: 새 모듈 2개의 `# noqa: E402` 3건(c_mutation_compare 1 · bucket_budget 2)을
  SUP-021~023 으로 등록해 관리 범위 **23 = 23 일치**(bandit 8 · ruff 14 · cppcheck 1) PASS.
  래칫은 지난 편과 동일한 **gated 6,402건 PASS**(증가 0 · 감소 0).
- **CI**: 워크플로 `.github/workflows/static-analysis.yml` 에 `C mutation compare` ·
  `Bucket budget` 단계와 단위 테스트 2파일, Step Summary·아티팩트에 `c-mutation-compare.md` ·
  `bucket-budget.md` 를 추가했다. **Static analysis 런 `51504842825` success**(HEAD `148f063` ·
  cppcheck 2.19.0 · gcc Ubuntu 15.2.0 · sanitizer `address,undefined` · C 뮤턴트 4/3/2/1 4.16 s ·
  bucket budget PASS 9.49 s · ratchet PASS 9.48 s · ledger 23=23 PASS · 단위 **128 passed** =
  96+32) · **CI 런 `51504842757` success**(pytest 1,088 passed 72 skipped = **1,160** · GoogleTest
  30/30 · ROS2 docker e2e smoke success). 로컬 전체 `pytest` **1,160 passed**(기존 1,128 + 신규 32,
  195.20 s). 로컬에서 일반 빌드 결과가 CI 와 갈린 두 뮤턴트(C05·C06)가 있지만 sanitizer 빌드가
  둘 다 잡아 사분면은 같다 — 로컬 C05 생존/킬·C06 킬/킬, CI C05 킬/킬·C06 생존/킬.

## 41. style 버킷 감축과 E731 웨이브 정리 (정적 분석 QA #7)

```bash
python3 experiments/static_analysis/bucket_budget.py --policy experiments/static_analysis/bucket_policy.json \
    --json reports/static-analysis/bucket-budget.json --md reports/static-analysis/bucket-budget.md   # critical 283 · type_bug 759 · style 5,148 PASS
python3 experiments/static_analysis/legacy_suppressions_report.py \
    --json reports/static-analysis/legacy-suppressions.json --md reports/static-analysis/legacy-suppressions.md   # 104건 · 33파일 (E731 0)
python3 experiments/static_analysis/baseline_ratchet.py \
    --json reports/static-analysis/ratchet.json --md reports/static-analysis/ratchet.md   # gated 6,190 PASS
python3 experiments/static_analysis/suppression_ledger.py --ledger experiments/static_analysis/suppressions.json \
    --json reports/static-analysis/suppression-ledger.json --md reports/static-analysis/suppression-ledger.md --repo-audit   # 23 = 23 PASS
python3 -m pytest tests/unit/test_bucket_budget.py tests/unit/test_legacy_suppressions_report.py -q   # 25 passed
```

#6 에서 `style` 버킷에 남긴 **감축 목표 5,200(WARN)** 을 실제 정리로 **PASS** 로 바꾸고,
웨이브 1 에서 남겨 둔 레거시 억제 **`E731` 12건/7파일** 을 모두 정리한 부채 상환 편이다.

- **UP006/UP045 타입 표기 현대화 193건**: 프로덕션·시뮬레이션 코드 6파일에서
  `typing.List/Dict/Tuple/Optional/Deque` 를 `list/dict/tuple/X | None/collections.deque` 로 바꿨다
  (`fault_injector/proxy_node.py` 68 · `sim/ros2_bridge.py` 56 · `reports/generate_report.py` 33 ·
  `sim/mujoco_sim.py` 18 · `docker/e2e/ros2_e2e_probe.py` 10 · `fault_injector/profiles.py` 8).
  쓰지 않게 된 `typing` import 를 정리하고 `from collections import deque` 를 표준 라이브러리
  블록으로 옮겼다. 6파일 모두 `from __future__ import annotations` 가 있어 동작 변경은 없다.
- **style 5,360 → 5,148 (−212, WARN → PASS)**: UP006 206→74(−132) · UP045 86→25(−61) · UP035
  46→30(−16, 정리한 import 의 deprecated 표기) · E501 4,870→4,867(−3, 애노테이션이 짧아져 해소).
  폴더별 fault_injector 281→198 · sim 169→87 · reports 118→83 · docker 42→30, experiments 3,780 ·
  tests 970 은 그대로다. `critical_security` 283 · `type_bug` 759 는 1건도 늘지 않았다.
- **E731 12건/7파일 정리**: `experiments/gate.py` 1 · `physical_ai/gate25.py` 4 · `gate26.py` 1 ·
  `gate27.py` 1 · `gate28.py` 1 · `gate29.py` 2 · `guard_aware_drift.py` 2 의 `lambda` 대입을
  중첩 `def` 문으로 바꾸고 `# noqa: E731` 을 제거했다. 범위 밖 레거시 억제 **116건·38파일 →
  104건·33파일**, 규칙별 `E402` 98 · `BLE001` 4 · `B018` 1 · `SLF001` 1(E731 0), 사유 있음 8 /
  없음 96, 웨이브 1 110 → 98건(`E402`), `experiments/physical_ai` 버킷 22 → 11건(`E402` 11).
- **기준선·정책 갱신**: `baseline_ratchet.py --update-baseline` 으로 `baseline.json` 을 다시 썼다 —
  gated **6,402 → 6,190**(raw 14,454 · 테스트 `assert` 제외 8,264 · source 5,048 + test 1,142),
  버킷 283 / 759 / 5,148. `bucket_policy.json` 은 `baseline_commit` b9b95db · `baseline_gated_total`
  6,190 · style 상한·목표 5,148(옛 목표 5,200 달성) · per_folder_cap(fault_injector 198 · sim 87 ·
  reports 83 · docker 30 · experiments 3,780 · tests 970)으로 하향했다.
- **실측**: critical 283 PASS · type_bug 759 PASS · style 5,148 PASS(위반 0 · 경고 0) · gated 6,190
  PASS · 억제 대장 23 = 23 PASS(관리 범위 밖 104건·33파일 정보성). 단위 테스트 계약 갱신
  (`test_bucket_budget.py` 5148 PASS · `target == cap == 5148` · `baseline_gated_total == 6190` ·
  warnings 없음, `test_legacy_suppressions_report.py` 104건/33파일 · E731 0 · 웨이브 [98, 5, 1]).
- **CI**: 워크플로 단계 이름을 104건으로 고친 `9cc0e26`(코드 `004a14f`)에서 **Static analysis 런
  `51508537618` success**(cppcheck 2.19.0 · strict PASS · bucket PASS 9.57 s · ratchet PASS 9.63 s ·
  ledger 23=23 · legacy 104건·33파일 · 단위 127 passed·1 skipped) · **CI 런 `51508537336` success**
  (pytest 1,088 passed · 72 skipped = 1,160 · GoogleTest 30/30 · Robot suites 24+27 · ROS2 docker e2e
  smoke). 로컬 전체 `pytest`는 1,159 passed + 1 skipped(exit 0, c_mutation gcc skip)였다.

## 42. E402 웨이브 2 와 JUnit 리포트 연동 (정적 분석 QA #8)

```bash
ruff check --select E,F,W,B,S,UP,I,RUF100 --exclude experiments/static_analysis .   # 미사용 E402 noqa 37건 확인
python3 experiments/static_analysis/static_junit.py \
    --reports reports/static-analysis \
    --out reports/static-analysis/static-analysis-junit.xml   # 5 suites · 59 testcases · 0 failure · 0 skipped
python3 experiments/static_analysis/legacy_suppressions_report.py \
    --json reports/static-analysis/legacy-suppressions.json --md reports/static-analysis/legacy-suppressions.md   # 67건 · 27파일 (E402 61)
python3 experiments/static_analysis/bucket_budget.py --policy experiments/static_analysis/bucket_policy.json \
    --json reports/static-analysis/bucket-budget.json --md reports/static-analysis/bucket-budget.md   # critical 283 · type_bug 759 · style 5,148 PASS
python3 experiments/static_analysis/baseline_ratchet.py \
    --json reports/static-analysis/ratchet.json --md reports/static-analysis/ratchet.md   # gated 6,190 PASS
python3 -m pytest tests/unit/test_static_junit.py tests/unit/test_legacy_suppressions_report.py -q   # 22 passed
```

#7 에서 남긴 두 숙제 — **E402 억제 98건의 웨이브 2 정리** 와 **게이트 결과를 표준 JUnit XML로
모으는 리포트** — 를 함께 마무리한 편이다.

- **E402 웨이브 2 — 미사용 noqa 37건 제거**: ruff `RUF100`(미사용 noqa)을 `E,F,W,B,S,UP,I` 와
  함께 돌려 범위 밖 레거시 억제 중 E402 noqa 37건이 아무것도 막고 있지 않음을 확인해 10파일에서
  지웠다. `experiments/wireless/day6~day13/gen_charts.py` 8파일 34건은 `matplotlib.use("Agg")`
  직후 import를 ruff 0.17.8이 E402로 보지 않았고, `experiments/physical_ai/constrained_recal.py`
  2건 · `guard_aware_drift.py` 1건은 `except ImportError` 블록 안에서 `sys.path` 를 조정한 뒤의
  import였다. 코드 변경은 0 · `py_compile` OK · 저장소 전체 ruff E402는 기존 physical_ai 10건
  그대로다. 남은 61건(`wireless/day17~25` · `experiments/gate.py` · `tests/keywords` 등)은
  `sys.path` 부트스트랩 직후 import라 noqa가 실제로 필요해 유지했다.
- **범위 밖 레거시 억제 104건·33파일 → 67건·27파일**: E402 98→61건(32→22파일) · BLE001 4 ·
  B018 1 · SLF001 1, 사유 있음 8→7 / 없음 96→60, 웨이브 [98, 5, 1] → [61, 5, 1]. 폴더 버킷은
  experiments/wireless 64→30 · experiments/physical_ai 11→8(−3) · experiments 22 · tests/unit 4 ·
  tests/keywords 3. day6~9 gen_charts 4파일과 physical_ai 2파일이 E402만 있던 파일이라 목록에서
  빠져 파일 33→27(day10~13 은 BLE001 4건이 남아 유지). 래칫 gated 6,190 · 억제 대장 23=23 불변.
- **`static_junit.py` — 결과 JSON 5종 → 표준 JUnit XML**: `ratchet.json` → `ratchet.<도구>` 4 +
  `ratchet.gate`(5) · `bucket-budget.json` → `bucket.<버킷>` 3 + `bucket.gate`(4) ·
  `suppression-ledger.json` → `ledger.SUP-xxx` 23 + `ledger.gate` + `ledger.violation.N.<종류>`(24) ·
  `mutation-compare.json` → `mutation.Mxx` 12 + `matrix` + `gate`(14) · `c-mutation-compare.json`
  → `c-mutation.Cxx` 10 + `matrix` + `gate`(12) = **59 테스트케이스**. `testsuites`/`testsuite`/
  `testcase`/`failure`/`skipped`/`system-out` 과 `tests`·`failures`·`errors`·`skipped`·`time`·
  `timestamp` 속성을 쓰고, 리포트 JSON이 없으면 `skipped`, 깨진 JSON이면 `failure`, 버킷 WARN은
  통과 + `system-out` 으로 남긴다. 게이트를 다시 돌리지 않는 비차단 리포터(종료 코드 0, 쓰기 실패만 2).
- **단위 테스트 14건 추가(`tests/unit/test_static_junit.py`)**: 합성 픽스처로 행복 경로 2 · 실패
  message 6(래칫 regression · 버킷 위반 · WARN · 대장 stale과 위반 · 뮤턴트 missing_rules와 행렬
  불일치 · C 뮤턴트 static_ok) · 누락→skipped/깨짐→failure 2 · 이스케이프·unknown 2 · CLI 2.
  부모·자식 `tests`·`failures`·`skipped` 개수 일치를 매번 검산한다. 새 테스트 assert 87건은 ruff
  S101·bandit B101(test_idiom)로 분리돼 gated 6,190 은 그대로고 raw만 ruff 9,708→9,795 · bandit
  4,287→4,374 로 늘었다. `test_legacy_suppressions_report.py` 계약은 67건/27파일 · E402 61 ·
  사유 7/60 · 웨이브 [61, 5, 1] · physical_ai 8건으로 갱신(작업 중 docstring 한 줄이 88자를 넘어
  test:E501 873→874 로 래칫이 먼저 FAIL을 냈고 줄을 나눠 해결).
- **워크플로**: `.github/workflows/static-analysis.yml` 에 `JUnit report` 단계(`if: always()`) ·
  `Upload JUnit report` 아티팩트(`static-analysis-junit`, 14일) · 게이트 JSON 5단계(Mutation ·
  C mutation · Ratchet · Bucket · Ledger)에 `if: always()` · 단위 테스트 목록에
  `test_static_junit.py` · legacy 단계명 104→67건을 반영했다. 워크플로 커밋 `96160ab`(Contents API) ·
  코드 커밋 `d087680`.
- **CI**: **Static analysis 런 `51513360771` success**(HEAD 96160ab · cppcheck 2.19.0 · strict
  PASS · bucket PASS 16.13 s · ratchet PASS 15.73 s · ledger 23=23 · legacy 67건·27파일 · JUnit
  `tests=59 failures=0 errors=0 skipped=0 time=49.13` · 단위 **141 passed·1 skipped**) · **CI 런
  `51513360648` attempt 2 success**(pytest 1,102 passed · 72 skipped = **1,174** · GoogleTest 30/30 ·
  Robot suites 24+27 · ROS2 docker e2e smoke). attempt 1은 `test_physical_ai_qa` 2건이 실시간 게이트
  실행 시간 타이밍으로 실패(2 failed · 1,100 passed · 72 skipped)해 같은 커밋을 재실행해 success였다.
  로컬 전체 `pytest` **1,173 passed + 1 skipped**(190.02 s, c_mutation gcc skip) · 로컬 정적 단위
  11파일 **141 passed + 1 skipped**(32.07 s).

## 43. E402 웨이브 3 와 E501 장문 라인 분포 분석 (정적 분석 QA #9)

#8 에서 "sys.path 부트스트랩 직후 import라 필요하다"고 남긴 E402 61건을 다시 들여다봤다.
ruff 0.17.8 의 E402 는 `sys.path.insert(...)` 직후 import 를 허용하는데, E402 가 났던 이유는
부트스트랩 앞의 `ROOT = Path(__file__)...` 대입문 한 줄이었다. 그 대입을 `sys.path` 식 안으로
인라인해 18파일 53건을 동작 변화 없이 지웠고, style 버킷 대부분(4,867건)인 E501 장문 라인을
폴더·패턴·정리 난이도로 분류하는 `e501_profile.py` 를 더했다.

```bash
ruff check --select E402 --exclude experiments/static_analysis .   # 10건(기존 physical_ai numpy 줄) 그대로
python3 experiments/static_analysis/e501_profile.py \
    --json reports/static-analysis/e501-profile.json --md reports/static-analysis/e501-profile.md   # 4,867건 · 154파일 · 10폴더
python3 experiments/static_analysis/legacy_suppressions_report.py \
    --json reports/static-analysis/legacy-suppressions.json --md reports/static-analysis/legacy-suppressions.md   # 14건 · 10파일 (E402 8)
python3 experiments/static_analysis/suppression_ledger.py --ledger experiments/static_analysis/suppressions.json \
    --json reports/static-analysis/suppression-ledger.json --md reports/static-analysis/suppression-ledger.md --repo-audit   # 25 = 25 PASS
python3 -m pytest tests/unit/test_e501_profile.py tests/unit/test_legacy_suppressions_report.py -q   # 29 passed
```

- **E402 웨이브 3 — 부트스트랩 인라인 53건 제거**: `experiments/wireless/day18~day25` 8파일 26건 ·
  `experiments` 8파일 21건(`gate`·`quarantine`·`history_pairs`·`replay`·`s2_x_s3_combination`·
  `default_contract`·`nightly_gate`·`verdict_audit`) · `tests` 2파일 6건(`test_keywords.py` ·
  `RobotSimLibrary.py`, robot 데코레이터 try/except 블록을 import 블록 뒤로 이동) = 18파일 53건.
  뒤에서 ROOT 를 쓰는 파일은 `ROOT = Path(__file__).resolve().parents[1]` 대입을 import 블록 뒤로
  옮겼고, `history_pairs.py` 의 if 줄 주석은 윗줄로 옮겨 88자 안에 넣었다. `py_compile` OK ·
  저장소 전체 ruff E402 는 기존 physical_ai 10건 그대로 · 래칫 gated 6,190 증가 0 · 버킷 283/759/5,148 불변.
- **physical_ai 4파일 8건은 유지 + 사유 보강**: import 전에 `sys.dont_write_bytecode = True`
  대입이 있어 인라인해도 E402 가 1→3~4건으로 늘었다. 억제는 유지하되 88자 제한 때문에 import 를
  괄호로 나눠 첫 줄에 `# noqa: E402 - sys.dont_write_bytecode 설정 뒤 부트스트랩 임포트` 사유를 붙였다.
- **범위 밖 레거시 억제 67건·27파일 → 14건·10파일**: E402 61→8건(22→4파일), BLE001 4 · B018 1 ·
  SLF001 1 은 그대로, 사유 있음 7→13 / 없음 60→1(92.9%), 웨이브 [61, 5, 1] → [8, 5, 1], 버킷은
  experiments/physical_ai 8 · experiments/wireless 4(BLE001) · experiments 1(SLF001) · tests/unit 1(B018).
- **`e501_profile.py` — E501 4,867건 분포 분석**: ruff `--select E501 --output-format json` 을 읽고
  파일마다 `tokenize` 인덱스(주석 열 · 독스트링 행 · Py3.12 `FSTRING_START`/`FSTRING_END` 행 ·
  여러 줄 문자열 행)로 줄마다 패턴을 분류한다 — 호출·리터럴 2,515(51.7%) · 독스트링 877(18.0%) ·
  f-string 738(15.2%) · assert 256(5.3%) · 시그니처 176(3.6%) · 문자열 125 · 주석 107 · 기타 51 ·
  억제 주석 17 · import 5. 난이도는 줄바꿈 후보 2,952(60.7%) · 주석·문자열 정리 1,847(37.9%) ·
  그대로 두기 68(1.4%). 폭은 최소 89 · 중앙 96 · p90 115 · 최대 347이고 89~100 구간이 3,227건(66.3%),
  글자 수는 88 이하인데 한글 전각 폭 때문에만 넘는 줄이 1,425건(29.3%)이다. 폴더 상위는
  experiments/physical_ai 1,741 · experiments/wireless 1,392 · tests/unit 659 · experiments 486(4폴더 87.9%),
  1순위 정리 대상은 줄바꿈 후보가 과반인 physical_ai(1,262) · wireless(743) · tests/unit(472) ·
  experiments(244) · tests/e2e(65) 이다. 이번 편은 분석·로드맵까지만 하고 코드는 고치지 않아 style 5,148 PASS 그대로.
- **단위 테스트 21건 추가(`tests/unit/test_e501_profile.py`)**: ruff JSON 파싱 2 · 토큰 인덱스 5 ·
  패턴 분류 5 · 헬퍼 1 · 집계·로드맵 4 · 마크다운 1 · CLI 2 · 저장소 계약 1(4,867건·154파일·10폴더 ·
  난이도 2,952/1,847/68 · 전각 1,425 · 1순위 physical_ai, ruff 없으면 skip). `suppressions.json` 에
  e501_profile 의 bandit B404·B603 을 SUP-024/025 로 등록해 대장 25 = 25 PASS(by_tool bandit 10),
  JUnit 은 61 테스트케이스(suppression-ledger 26). `test_legacy_suppressions_report.py` ·
  `test_suppression_ledger.py` 계약 갱신. 새 assert 93건은 test_idiom 분리로 gated 6,190 불변, raw 만
  ruff 9,795→9,888 · bandit 4,374→4,467.
- **워크플로**: `E501 profile` 단계(`if: always()`, 비차단) · Publish step summary 에 `e501-profile.md` ·
  단위 목록에 `test_e501_profile.py` · legacy 단계명 67→14건 · 헤더 주석 ⑬. 코드 커밋 `6d3f492` ·
  워크플로 커밋 `0d27752`(Contents API PAT) · 테스트 수정 `b1760dc`.
- **CI**: **Static analysis 런 `51523077772` success**(0d27752 · cppcheck 2.19.0 · strict PASS ·
  bucket PASS 11.55 s · ratchet PASS 11.22 s · ledger 25=25 · legacy 14건·10파일 · e501-profile
  4,867건·154파일 · JUnit `tests=61 failures=0 errors=0 skipped=0 suites=5` · 단위 162 passed·1 skipped).
  CI 런 `51523077789`(0d27752)는 pytest 잡에 ruff 가 없어 `test_repo_e501_profile_contract` 가
  `FileNotFoundError: 'ruff'` 로 실패(1 failed · 1,122 passed · 72 skipped) → `shutil.which("ruff")`
  부재 시 skip 가드를 넣은 `b1760dc` 에서 **Static analysis 런 `51523827038` success · CI 런
  `51523826988` success**(1,122 passed · 73 skipped = 1,195 · GoogleTest 30/30 · Robot suites 24+27 ·
  ROS2 docker e2e smoke). 로컬 전체 `pytest` **1,194 passed + 1 skipped**(194.44 s) · 로컬 정적 단위
  12파일 **162 passed + 1 skipped**(32.63 s).

## 44. E501 소형 폴더 1차 감축과 억제 사유 100% (정적 분석 QA #10)

#9 에서 만든 `e501_profile.py` 분류에서 "줄바꿈만 하면 해소" 되는 줄바꿈 후보(wrap)를 작은
폴더부터 실제로 줄였다. 대상은 E501 이 30·70·81건이던 `docker/e2e` · `sim` · `reports` 3폴더
4파일. 코드 줄은 `ruff format` 으로 감싸고(동작 변화 0 — 4파일 모두 `ast.dump` 전후 동일),
포맷이 바꾼 뮤턴트 앵커 5곳을 맞춘 뒤 남은 독스트링·주석·문자열 70건은 2차 몫으로 남겼다.
함께 범위 밖 레거시 억제의 마지막 사유 미기재 1건(B018)을 채워 **사유 커버리지 100%** 를 완성했다.

```bash
ruff format docker/e2e/ros2_e2e_probe.py sim/mujoco_sim.py sim/ros2_bridge.py reports/generate_report.py
python3 experiments/static_analysis/e501_profile.py \
    --json reports/static-analysis/e501-profile.json --md reports/static-analysis/e501-profile.md   # 4,749건 · 154파일 · 10폴더
python3 experiments/static_analysis/legacy_suppressions_report.py \
    --json reports/static-analysis/legacy-suppressions.json --md reports/static-analysis/legacy-suppressions.md   # 14건 · 10파일 · 사유 14/0
python3 experiments/static_analysis/baseline_ratchet.py --update-baseline
python3 experiments/static_analysis/bucket_budget.py --policy experiments/static_analysis/bucket_policy.json \
    --json reports/static-analysis/bucket-budget.json --md reports/static-analysis/bucket-budget.md   # 283 / 759 / 5,030 PASS
python3 -m pytest -q   # 1,194 passed + 1 skipped
```

- **E501 4,867 → 4,749 (−118)**: `docker/e2e` 30→6(−24) · `sim` 70→21(−49) · `reports` 81→43(−38)
  · `experiments` 486→479(−7, 뮤턴트 앵커 갱신분). 난이도는 wrap 2,952→2,856(−96) ·
  text 1,847→1,835(−12) · leave 68→58(−10), 한글 전각 폭 때문만 넘던 줄 1,425→1,406(−19).
  남은 70건(텍스트 53 · 그대로 17)은 독스트링·주석·문자열이라 손으로 다듬는 2차 대상.
- **`ruff format` 4파일 — 동작 변화 0**: 181건 중 111건이 한 번에 해소됐다(`ros2_e2e_probe.py`
  30→6 · `mujoco_sim.py` 25→9 · `ros2_bridge.py` 45→12 · `generate_report.py` 81→43).
  전후 Python AST(`ast.dump`)가 4파일 모두 동일함을 확인했고 `py_compile` OK. 포맷이 만든 I001
  한 줄(블록 import 사이 빈 줄)은 `ruff check --select I001 --fix` 로 정리해 새 지적 0.
- **뮤턴트 앵커 5곳 갱신**: 포맷으로 줄이 나뉜 곳을 뮤턴트 앵커가 못 찾아 계약 테스트 3건이
  FAIL 했다 — `experiments/mutants.py` M03(watchdog 복귀 블록) · M07(NaN `_log` 블록) ·
  M08(`cmd.saturated` 호출) · `experiments/nightly_gate.py` `estop-qos-volatile`(durability 줄) ·
  `experiments/default_contract.py` `max_linear_speed: float = 0.5` 앵커는 유지되도록
  `sim/ros2_bridge.py` 주석을 84폭 한 줄로 다듬었다. `test_default_contract` · `test_experiments` ·
  `test_nightly_gate` 56 passed.
- **레거시 억제 사유 13/14 → 14/14 (100%)**: 유일한 미기재는 `tests/unit/test_overdispersed_gate.py`
  의 `hist[7][0] = hist[7][0]  # noqa: B018` — rep0 준비 루프의 자기 대입 잔여(동작 없음)라
  `# noqa: B018 - 사유: rep0 자기 대입 잔여(동작 없음)`(표시 폭 84)로 사유를 붙였다. 계약 테스트
  `test_legacy_suppressions_report.py` 가 `with_reason 14 / without_reason 0` 과 규칙별
  `without_reason == 0` 을 고정한다. 14건·10파일 · E402 8 · BLE001 4 · B018 1 · SLF001 1 ·
  웨이브 [8, 5, 1] · 버킷 physical_ai 8 · wireless 4 · experiments 1 · tests/unit 1 그대로.
- **정책·기준선 하향**: `bucket_policy.json` style cap/target 5,148 → 5,030(per_folder 실험 3,773 ·
  docker 6 · sim 38 · reports 45, per_tool ruff 5,030), `baseline_gated_total` 6,190 → 6,072.
  `baseline.json` 은 `--update-baseline` 으로 갱신(gated 6,072 · raw 14,706 · source 4,930 ·
  test_idiom 8,634 · test 1,142). 계약 테스트 `test_bucket_budget.py`(5,030/6,072) ·
  `test_e501_profile.py`(4,749 · 154파일 · 10폴더 · 2,856/1,835/58 · 전각 1,406 · 폴더별
  docker/e2e 6 · sim 21 · reports 43) 갱신.
- **게이트 실측**: 래칫 PASS(증가 0·감소 0, ruff raw 9,775 · assert 제외 4,317 · gated 5,458 =
  source 4,373 + test 1,085, mypy 459, bandit gated 155 · raw 4,472) · 버킷 **critical 283 ·
  type_bug 759 · style 5,030 PASS**(gated 6,072 · raw 14,706) · 억제 대장 **25 = 25 PASS**
  (bandit 10 · ruff 14 · cppcheck 1, 대장 밖 14건·10파일 정보성) · strict PASS · JUnit
  `tests=61 failures=0 errors=0 skipped=0 suites=5`. 로컬 전체 `pytest` **1,194 passed + 1 skipped**
  (192.77 s), 정적 단위 12파일 162 passed + 1 skipped(37.47 s).
- **문서**: `e501_profile.py`·`legacy_suppressions_report.py` 머리말 기준 수치 갱신
  (4,749건 · 14건/10파일 사유 14/14). 워크플로 변경 없음(기존 단계가 그대로 돈다).
- **CI**: **Static analysis 런 `51530712065` success**(0e6b0a6 · cppcheck 2.19.0 · strict PASS ·
  bucket PASS 12.3 s · ratchet PASS 12.35 s · ledger 25=25 · legacy 14건·10파일 사유 14/0 ·
  e501-profile 4,749건·154파일 · JUnit `tests=61 failures=0 errors=0 skipped=0 suites=5`) ·
  **CI 런 `51530712163` success**(pytest 1,122 passed · 73 skipped = 1,195 in 206.73 s ·
  GoogleTest 30/30 · Robot suites 24+27 · ROS2 docker e2e smoke).

## 45. 중형 폴더 ruff format 2차와 style 5,000선 돌파 (정적 분석 QA #11)

#10 에서 소형 폴더 3곳(4파일)을 `ruff format` 으로 감싸 118건을 줄인 다음, 한 단계 큰 중형 폴더
3곳 9파일(`tests/keywords` 104 · `tests/e2e` 110 · `fault_injector` 194, 합계 408건)에 같은 방법을
적용했다. 408건이 259건으로 149건 줄어 **style 버킷 5,030 → 4,880 PASS**(5,000선 아래 첫 진입),
래칫 gated 6,072 → 5,922 PASS, E501 4,749 → 4,600건(154 → 153파일)이 됐다.
`critical_security` 283 · `type_bug` 759 는 1건도 늘지 않았다.

```bash
ruff format tests/keywords/RobotSimLibrary.py tests/e2e/docker_e2e_helpers.py tests/e2e/stub_ros2.py \
    tests/e2e/test_docker_e2e_assets.py tests/e2e/test_nightly_gate_assets.py tests/e2e/test_ros2_e2e_contract.py \
    fault_injector/__init__.py fault_injector/profiles.py fault_injector/proxy_node.py
python3 experiments/static_analysis/e501_profile.py \
    --json reports/static-analysis/e501-profile.json --md reports/static-analysis/e501-profile.md   # 4,600건 · 153파일 · 10폴더
python3 experiments/static_analysis/baseline_ratchet.py --update-baseline
python3 experiments/static_analysis/bucket_budget.py --policy experiments/static_analysis/bucket_policy.json \
    --json reports/static-analysis/bucket-budget.json --md reports/static-analysis/bucket-budget.md   # 283 / 759 / 4,880 PASS
python3 -m pytest   # 1,194 passed + 1 skipped
```

- **ruff format 9파일 — 동작 변화 0**: 8파일을 다시 썼고 `fault_injector/__init__.py` 1파일은 그대로.
  전후 Python AST(`ast.dump`)가 9파일 모두 동일, `py_compile` OK, 전체 `pytest` 1,194 passed + 1 skipped.
  파일별 E501: `tests/keywords/RobotSimLibrary.py` 104→90(−14) · `tests/e2e/stub_ros2.py` 40→27(−13) ·
  `tests/e2e/test_docker_e2e_assets.py` 24→4(−20) · `tests/e2e/test_nightly_gate_assets.py` 14→2(−12) ·
  `tests/e2e/test_ros2_e2e_contract.py` 31→11(−20) · `tests/e2e/docker_e2e_helpers.py` 1→0(−1) ·
  `fault_injector/profiles.py` 78→64(−14) · `fault_injector/proxy_node.py` 111→56(−55) ·
  `fault_injector/__init__.py` 5→5(0).
- **E501 4,749 → 4,600(−149)**: `tests/keywords` 104→90 · `tests/e2e` 110→44 · `fault_injector` 194→125,
  파일 수 154→153(`docker_e2e_helpers.py` 가 0건). 난이도는 wrap 2,856→2,729(−127) ·
  text 1,835→1,823(−12) · leave 58→48(−10), 한글 전각 폭 때문만 넘는 줄 1,406→1,360(−46).
  남은 259건은 wrap 5 · text 254(98.1%) · leave 0 — 포맷터가 건드리지 않는 독스트링·주석·문자열이다.
  포맷이 `tests/e2e/test_ros2_e2e_contract.py` 의 import 블록을 정리해 I001 도 37→36(−1).
- **포맷이 옮긴 `# type: ignore` 1곳**: `fault_injector/proxy_node.py` 의 한 줄짜리
  `odom=LinkFault(latency_s=args.odom_latency_ms / 1000.0, drop_rate=args.odom_drop_rate),  # type: ignore[attr-defined]`
  가 여러 줄로 나뉘며 지시가 닫는 괄호 줄에만 남았다. mypy 가 attr-defined 2건을 새로 보고해
  mypy 459→461 · type_bug 759→761 · 래칫/버킷 게이트 FAIL → 인자 두 줄에 각각
  `# type: ignore[attr-defined]` 를 붙이고(표시 폭 86·75) 닫는 괄호 줄의 지시를 지워 459건으로 되돌렸다.
- **정책·기준선 하향**: `bucket_policy.json` style baseline/cap/target 5,030 → 4,880(per_tool ruff 4,880 ·
  per_folder tests 970→889 · fault_injector 198→129, 실험 3,773 · sim 38 · reports 45 · docker 6 그대로),
  `baseline_gated_total` 6,072 → 5,922. `baseline.json` `--update-baseline`(gated 5,922 · raw 14,562 ·
  source 4,861 · test_idiom 8,640 · test 1,061 · ruff raw 9,628 · gated 5,308(4,304+1,004) · mypy 459 ·
  bandit raw 4,475 · assert 제외 4,320). 계약 테스트 `test_bucket_budget.py`(4,880/5,922) ·
  `test_e501_profile.py`(4,600 · 153파일 · 10폴더 · wrap 2,729/text 1,823/leave 48 · 전각 1,360 ·
  tests/keywords 90 · tests/e2e 44 · fault_injector 125) 갱신. 새로 단 주석 한 줄이 표시 폭 90
  (한글 전각 2칸)으로 E501 1건을 만들어 4,881 로 FAIL 하다 주석을 줄여 해소.
- **게이트 실측**: 래칫 PASS(증가 0·감소 0) · 버킷 **critical 283 · type_bug 759 · style 4,880 PASS**
  (gated 5,922 · raw 14,562) · 억제 대장 **25 = 25 PASS**(bandit 10 · ruff 14 · cppcheck 1, 대장 밖
  14건·10파일 사유 14/0 정보성) · 레거시 14건·10파일 불변 · strict PASS · JUnit
  `tests=61 failures=0 errors=0 skipped=0 suites=5`. 로컬 전체 `pytest` 1,194 passed + 1 skipped(193.15 s),
  정적 단위 12파일 162 passed + 1 skipped(34.11 s).
- **문서**: `e501_profile.py`(4,600건 기준)·`legacy_suppressions_report.py`(QA #11 기준 14건·10파일)
  머리말 갱신. 워크플로 변경 없음.
- **CI**: **Static analysis 런 `51535035950` success**(df5c87e · cppcheck 2.19.0 · strict PASS ·
  bucket PASS 9.6 s · ratchet PASS 9.54 s · ledger 25=25 · legacy 14건·10파일 사유 14/0 · e501-profile
  4,600건·153파일 · JUnit `tests=61 failures=0 errors=0 skipped=0 suites=5`) · **CI 런 `51535035951` success**
  (pytest 1,122 passed · 73 skipped = 1,195 in 207.90 s · GoogleTest 30/30 · Robot suites 24+27 · ROS2 docker e2e smoke).

## 46. physical_ai gate20~29 ruff format 3차와 style 4,500선 돌파 (정적 분석 QA #12)

#11 에서 중형 폴더 3곳 9파일을 `ruff format` 으로 감싸 149건을 줄인 다음, 최대 핫스팟인
`experiments/physical_ai/` 의 gate20~29 열 파일(933건, physical_ai 1,741건의 54%)에 같은 방법을
적용했다. 933건이 463건으로 470건(50.4%) 줄어 **style 버킷 4,880 → 4,410 PASS**(4,500선 돌파),
래칫 gated 5,922 → 5,452 PASS, E501 4,600 → 4,130건(153파일 그대로)이 됐다.
`critical_security` 283 · `type_bug` 759 는 1건도 늘지 않았다.

```bash
ruff format experiments/physical_ai/gate20.py experiments/physical_ai/gate21.py \
    experiments/physical_ai/gate22.py experiments/physical_ai/gate23.py experiments/physical_ai/gate24.py \
    experiments/physical_ai/gate25.py experiments/physical_ai/gate26.py experiments/physical_ai/gate27.py \
    experiments/physical_ai/gate28.py experiments/physical_ai/gate29.py
python3 experiments/static_analysis/e501_profile.py \
    --json reports/static-analysis/e501-profile.json --md reports/static-analysis/e501-profile.md   # 4,130건 · 153파일 · 10폴더
python3 experiments/static_analysis/baseline_ratchet.py --update-baseline
python3 experiments/static_analysis/bucket_budget.py --policy experiments/static_analysis/bucket_policy.json \
    --json reports/static-analysis/bucket-budget.json --md reports/static-analysis/bucket-budget.md   # 283 / 759 / 4,410 PASS
python3 -m pytest   # 1,194 passed + 1 skipped
```

- **ruff format 10파일 — 동작 변화 0**: 열 파일 모두 다시 썼고 전후 Python AST(`ast.dump`) 10/10 동일,
  `py_compile` OK, 전체 `pytest` 1,194 passed + 1 skipped. 파일별 E501: gate28 128→46(−82) ·
  gate27 114→44(−70) · gate26 106→51(−55) · gate29 91→37(−54) · gate23 115→69(−46) ·
  gate25 104→58(−46) · gate21 95→50(−45) · gate22 66→36(−30) · gate20 41→15(−26) ·
  gate24 73→57(−16) = **933 → 463 (−470, −50.4%)**. 줄 수 3,319 → 5,664(+70.7%), diff +4,038/−1,693.
- **포맷이 바꾼 독스트링 10/10**: ruff format 0.17.8 은 모듈 독스트링 본문의 공통 2칸 들여쓰기를
  지운다. 포맷만 돌리면 `ast.dump` 동일 0/10(문자열 Constant 만 공백 차이, `__doc__` 변경) →
  원문 독스트링을 되돌려 AST 동일 10/10 유지. 대가로 독스트링 줄 E501 6건이 남았다(457 → 463건).
  열 파일 어디에도 `__doc__` 를 읽는 코드는 없다. `# type: ignore` 10곳은 한 줄짜리 import 라 그대로.
- **E501 4,600 → 4,130(−470)**: `experiments/physical_ai` 1,741→1,271(−470). 이제
  `experiments/wireless` 1,392건이 폴더 1위, physical_ai 1,271건 2위(줄바꿈 후보 기준은
  physical_ai 777 > wireless 743 로 로드맵 1순위 그대로). 난이도 wrap 2,729→2,244(−485) ·
  text 1,823→1,838(+15: 문자열 조각 31→59 · f-string 203→190) · leave 48 그대로, 한글 전각 폭
  때문에만 넘는 줄 1,360→1,345(−15), 파일 수 153 그대로.
- **gate20~29 남은 463건**: 호출 235(719→235) · f-string 123(136→123) · 독스트링 75(그대로) ·
  문자열 조각 29(1→29) · 주석 1. 포맷터가 나눌 수 있는 호출은 다 나눴고, 남은 호출은 인자가
  88자를 넘는 문자열·f-string 인 경우다.
- **정책·기준선 하향**: `bucket_policy.json` style baseline/cap/target 4,880 → 4,410(per_tool ruff
  4,410 · per_folder experiments 3,773→3,303, tests 889 · fault_injector 129 · sim 38 · reports 45 ·
  docker 6 그대로), `baseline_gated_total` 5,922 → 5,452. `baseline.json` `--update-baseline`
  (gated 5,452 · raw 14,094 · source 4,391 · test_idiom 8,642 · test 1,061 · ruff raw 9,159 ·
  gated 4,838(3,834+1,004) · mypy 459 · bandit raw 4,476 · assert 제외 4,321). 계약 테스트
  `test_bucket_budget.py`(4,410/5,452) · `test_e501_profile.py`(4,130 · 153파일 · 10폴더 ·
  wrap 2,244/text 1,838/leave 48 · 전각 1,345 · wireless 1,392 1위 · physical_ai 1,271 2위) 갱신.
  assert 1개 추가로 test_idiom 제외 8,640→8,642(+2).
- **게이트 실측**: 래칫 PASS(증가 0·감소 0) · 버킷 **critical 283 · type_bug 759 · style 4,410 PASS**
  (gated 5,452 · raw 14,094) · 억제 대장 **25 = 25 PASS**(bandit 10 · ruff 14 · cppcheck 1, 대장 밖
  14건·10파일 사유 14/0 정보성) · 레거시 14건·10파일 불변 · strict PASS · JUnit
  `tests=61 failures=0 errors=0 skipped=0 suites=5`. 로컬 전체 `pytest` 1,194 passed + 1 skipped(195.69 s),
  정적 단위 12파일 162 passed + 1 skipped(35.62 s).
- **문서**: `e501_profile.py`(4,130건 기준)·`legacy_suppressions_report.py`(QA #12 기준 14건·10파일)
  머리말 갱신. 워크플로 변경 없음.
- **CI**: **Static analysis 런 `51539000088` success**(6dbb695 · cppcheck 2.19.0 · strict PASS ·
  bucket PASS 16.32 s · ratchet PASS 16.19 s · ledger 25=25 · legacy 14건·10파일 사유 14/0 ·
  e501-profile 4,130건·153파일 · JUnit `tests=61 failures=0 errors=0 skipped=0 suites=5`) ·
  **CI 런 `51539000084` success(2번째 시도)** — 1번째 시도는 `ros2 docker e2e smoke` 스텝이
  `[e2e] PASS` 출력 뒤 종료 코드 139(`terminate called without an active exception`, rclpy 종료 경로)로
  실패 → 실패 잡만 재실행해 통과(pytest 1,122 passed · 73 skipped = 1,195 in 148.70 s · GoogleTest 30/30 ·
  Robot suites 24+27 · ROS2 docker e2e smoke PASS).

## 47. physical_ai 나머지 16파일 ruff format 4차와 style 4,000선 돌파 (정적 분석 QA #13)

#12 에서 gate20~29 열 파일을 마친 뒤 `experiments/physical_ai/` 에 남은 16파일(808건)에 같은 방법을
적용해 physical_ai 폴더를 완결했다. 808건이 217건으로 591건(73.1%) 줄어 **style 버킷 4,410 → 3,819 PASS**
(4,000선 돌파), 래칫 gated 5,452 → 4,860 PASS, E501 4,130 → 3,539건(153파일 그대로)이 됐다.
`critical_security` 283 은 불변이고 `type_bug` 는 759 → 758 로 1건 줄었다(mypy 459 → 458).

```bash
ruff format experiments/physical_ai/*.py   # gate20~29 제외 16파일
python3 experiments/static_analysis/e501_profile.py \
    --json reports/static-analysis/e501-profile.json --md reports/static-analysis/e501-profile.md   # 3,539건 · 153파일 · 10폴더
python3 experiments/static_analysis/baseline_ratchet.py --update-baseline
python3 experiments/static_analysis/bucket_budget.py --policy experiments/static_analysis/bucket_policy.json \
    --json reports/static-analysis/bucket-budget.json --md reports/static-analysis/bucket-budget.md   # 283 / 758 / 3,819 PASS
python3 -m pytest   # 1,194 passed + 1 skipped
```

- **ruff format 16파일 — 동작 변화 0**: 16파일 모두 다시 썼고 전후 Python AST(`ast.dump`) **16/16 동일**,
  `py_compile` OK, 전체 `pytest` 1,194 passed + 1 skipped(199.69 s). 파일별 E501: constrained_recal 108→25(−83) ·
  guard_aware_drift 93→12(−81) · nonlinear_closed_loop 83→19(−64) · er_oracle_gate 59→12(−47) ·
  bottlenecks 74→30(−44) · gate19 44→6(−38) · sysid_active 53→17(−36) · compound_refreeze 43→12(−31) ·
  freeze_drift_est 45→18(−27) · online_residual_calib 41→17(−24) · cause_lead_time 28→4(−24) ·
  wam_residual_gate 35→12(−23) · calib_budget_attribution 25→6(−19) · gate18 23→4(−19) ·
  lead_time_budget 37→19(−18) · gate 17→4(−13) = **808 → 217 (−591, −73.1%)**. 줄 수 11,522 → 14,463(+25.5%),
  diff +4,832/−1,891(16파일).
- **독스트링 정규화 2/16**: gate18·gate19 두 파일에서 ruff format 0.17.8 의 모듈 독스트링 공통 들여쓰기
  정규화가 발생(포맷만 돌리면 `ast.dump` 2/16 다름) → 원문 독스트링을 되돌려 **AST 동일 16/16**.
  이번에는 독스트링 줄 수가 그대로여서 E501 은 217건(원문 보존 후에도 217). 나머지 14파일은 독스트링 변화 없음.
- **`# type: ignore` 줄바꿈 이동 3건을 로컬에서 잡음**: 포맷 뒤 mypy arg-type 85 → 88(+3) FAIL.
  bottlenecks 1곳은 `out.append(tuple(...))` 이 여러 줄로 나뉘며 `# type: ignore[arg-type]` 이 닫는 괄호 줄로
  밀려 오류가 드러났고 → 인자 줄에 주석을 옮겨 해소. lead_time_budget 의 `round(LAM0/1/10, 4)` 3건은
  한 줄이던 호출이 세 줄로 나뉘며 mypy 가 한 줄 1건으로 중복 제거하던 오류가 3건으로 드러났고 →
  세 줄에 각각 `# type: ignore[arg-type]` 를 달아 해소. 그 결과 mypy 459 → 458(arg-type 85 → 84),
  `type_bug` 759 → 758(−1) — 포맷 줄 분할이 드러낸 2건을 지우고 중복으로 묻혀 있던 1건도 정리된 결과다.
- **E501 4,130 → 3,539(−591)**: `experiments/physical_ai` 1,271→680(−591, gate 10파일 463 그대로 + 나머지 16파일 217).
  폴더 순위는 wireless 1,392 1위 · physical_ai 680 2위 · tests/unit 659 3위 · experiments 479 4위.
  줄바꿈 후보 기준 로드맵은 이제 wireless(743건)가 1순위다(physical_ai wrap 239 — 큰 폭으로 감소).
  난이도 wrap 2,244→1,706(−538) · text 1,838→1,797(−41) · leave 48→36(−12), 전각 폭만 1,345→1,302(−43, 36.8%),
  파일 수 153 그대로.
- **16파일 남은 217건**: 독스트링 126(그대로) · f-string 56(67→56) · 주석 28(그대로) · 호출 4(474→4) ·
  기타 3. 시그니처 68→0 · 문자열 30→0. 포맷터가 나눌 수 있는 호출·시그니처·문자열은 사실상 다 나눴다.
- **정책·기준선 하향**: `bucket_policy.json` style baseline/cap/target 4,410 → 3,819(per_tool ruff 3,819 ·
  per_folder experiments 3,303→2,712), `type_bug` 759→758(mypy 459→458 · per_folder experiments 625→624 ·
  per_rule mypy:arg-type 85→84). `baseline_gated_total` 5,452 → 4,860. `baseline.json` `--update-baseline`
  (gated 4,860 · raw 13,502 · source 3,799 · test_idiom 8,642 · test 1,061 · ruff raw 8,568 · gated 4,247(3,243+1,004) ·
  mypy 458 · bandit raw 4,476 · assert 제외 4,321). 계약 테스트 `test_bucket_budget.py`(3,819/4,860 · type_bug 758) ·
  `test_e501_profile.py`(3,539 · 153파일 · 10폴더 · wrap 1,706/text 1,797/leave 36 · 전각 1,302 ·
  wireless 1,392 1위 · physical_ai 680 2위 · 로드맵 1순위 wireless) 갱신. 새 assert 없음(test_idiom 8,642 그대로).
- **게이트 실측**: 래칫 PASS(증가 0·감소 0) · 버킷 **critical 283 · type_bug 758 · style 3,819 PASS**
  (gated 4,860 · raw 13,502) · 억제 대장 **25 = 25 PASS**(bandit 10 · ruff 14 · cppcheck 1, 대장 밖
  14건·10파일 사유 14/0 정보성) · 레거시 14건·10파일 불변 · strict PASS · JUnit
  `tests=61 failures=0 errors=0 skipped=0 suites=5`. 로컬 전체 `pytest` 1,194 passed + 1 skipped(199.69 s),
  정적 단위 12파일 162 passed + 1 skipped.
- **문서**: `e501_profile.py`(3,539건 기준)·`legacy_suppressions_report.py`(QA #13 기준 14건·10파일) 머리말 갱신.
  워크플로 변경 없음.
- **CI**: **Static analysis 런 `51544174490` success**(71b64df · cppcheck 2.19.0 · strict PASS · bucket PASS 16.25 s ·
  ratchet PASS 16.23 s · ledger 25=25 · legacy 14건·10파일 사유 14/0 · e501-profile 3,539건·153파일 ·
  JUnit `tests=61 failures=0 errors=0 skipped=0 suites=5`) · **CI 런 `51544174495` success**(1번째 시도 ·
  pytest 1,122 passed · 73 skipped = 1,195 in 106.12 s · GoogleTest 30/30 · Robot 24+27 · ROS2 docker e2e smoke PASS).


## 48. wireless 전반부 30파일 ruff format 5차 (정적 분석 QA #14)

#13 에서 `experiments/physical_ai/` 를 완결한 뒤 최대 핫스팟인 `experiments/wireless/`(1,392건·52파일)의
전반부 30파일 — `wireless-layer-qa`(day1~5 + gate 6파일)와 `day6`~`day13`(24파일), 672건 — 에 `ruff format`
을 적용했다. 672건이 186건으로 486건(72.3%) 줄어 **style 버킷 3,819 → 3,326 PASS**, 래칫 gated 4,860 → 4,367 PASS,
E501 3,539 → 3,053건(153파일 그대로)이 됐다. `critical_security` 283 은 불변이고 `type_bug` 758(mypy 458)도 그대로다.

```bash
ruff format experiments/wireless/wireless-layer-qa/*.py \
    experiments/wireless/day6/*.py experiments/wireless/day7/*.py experiments/wireless/day8/*.py \
    experiments/wireless/day9/*.py experiments/wireless/day10/*.py experiments/wireless/day11/*.py \
    experiments/wireless/day12/*.py experiments/wireless/day13/*.py
python3 experiments/static_analysis/e501_profile.py \
    --json reports/static-analysis/e501-profile.json --md reports/static-analysis/e501-profile.md   # 3,053건 · 153파일 · 10폴더
python3 experiments/static_analysis/baseline_ratchet.py --update-baseline
python3 experiments/static_analysis/bucket_budget.py --policy experiments/static_analysis/bucket_policy.json \
    --json reports/static-analysis/bucket-budget.json --md reports/static-analysis/bucket-budget.md   # 283 / 758 / 3,326 PASS
python3 -m pytest   # 1,194 passed + 1 skipped
```

- **ruff format 30파일 — 동작 변화 0**: 30파일 모두 다시 썼고 전후 Python AST(`ast.dump`) **30/30 동일**,
  `py_compile` OK, 전체 `pytest` 1,194 passed + 1 skipped(195.36 s). 파일별 E501: day13/gen_charts 68→6(−62) ·
  day7/gen_charts 41→3(−38) · day11/gen_charts 40→3(−37) · day12/gen_charts 41→4(−37) · day8/gen_charts 39→5(−34) ·
  day8/threat_model 41→10(−31) · day13/hil_auto 52→22(−30) · day9/gen_charts 33→8(−25) · day12/bus_sync 33→11(−22) ·
  day10/gen_charts 23→3(−20) · day6/gen_charts 21→1(−20) · day11/rf_congestion 31→12(−19) · day6/sim 24→8(−16) ·
  day10/soak 23→8(−15) · day2_disassoc_order 17→4(−13) · day5_handover_beacon 20→9(−11) · day7/secureboot 13→3(−10) ·
  day7/sim 22→12(−10) · day9/persistence 26→16(−10) · day9/gate 9→2(−7) · day3_rekey_pn 13→7(−6) ·
  day4_power_save_gtk 11→6(−5) · day1_layer_faults 6→3(−3) · day7/gate 7→5(−2) · day8/gate 6→4(−2) ·
  wireless-layer-qa/gate 2→1(−1) · day10/gate 4→4 · day11/gate 3→3 · day12/gate 1→1 · day13/gate 2→2
  = **672 → 186 (−486, −72.3%)**. 줄 수 10,483 → 15,307(+46.0%), diff +7,062/−2,238(30파일).
- **I001 7건도 함께 해소(−7)**: 포맷이 여러 줄로 나뉜 import 를 정규화하며 30파일의 I001 이 9 → 2 로 줄었다
  (day10/gate 2 · day11/gate 1 · day8/gate 1 · day8/threat_model 1 · day9/gate 2 해소, day6/sim · day7/gen_charts 2건은 남았다).
  그래서 style 버킷 감소는 E501 486 + I001 7 = **493건**(3,819 → 3,326)이다.
- **독스트링 정규화 9/30**: ruff format 0.17.8 이 모듈 독스트링(day6~day13 `gen_charts.py` 8파일)과
  `day11/rf_congestion.py` 의 함수 `aci_index` 독스트링 공통 들여쓰기를 지웠다(포맷만 돌리면 `ast.dump` 9/30 다름,
  E501 183건) → 원문 독스트링을 되돌려 **AST 동일 30/30**, E501 은 186건(독스트링 3줄 복원 +3).
- **`# type: ignore` 1곳 보정**: 포맷 뒤 mypy index 143 → 144(+1) FAIL. `day11/rf_congestion.py` 의 `f = dict(...)`
  인자들이 한 줄씩 나뉘며 `label=SCENARIOS[s]["label"]` · `expected=SCENARIOS[s]["expected"]` 가 두 줄이 됐고,
  mypy 가 한 줄 1건으로 중복 제거하던 같은 메시지가 2건으로 드러났다 → `label` 줄에 `# type: ignore[index]` 를 달아
  mypy 458(arg-type 84 · index 143) · `type_bug` 758 유지.
- **E501 3,539 → 3,053(−486)**: `experiments/wireless` 1,392 → 906(−486, 52파일 그대로) ·
  physical_ai 680 2위 · tests/unit 659 3위 · experiments 479 4위. 폴더 순위는 그대로이고, 줄바꿈 후보 기준
  로드맵은 **1순위 tests/unit(wrap 472)** → 2순위 wireless(wrap 743→363) → 3순위 experiments(241) → 4순위 physical_ai(239).
  난이도 wrap 1,706→1,326(−380) · text 1,797→1,703(−94) · leave 36→24(−12), 전각 폭만 1,302→1,144(−158, 37.5%),
  파일 수 153 그대로.
- **30파일 남은 186건**: f-string 82(142→82) · 독스트링 77(그대로) · 호출 10(378→10) · 문자열 9(43→9) · 주석 8(그대로).
  시그니처 12→0 · 기타 12→0. 포맷터가 나눌 수 있는 호출·시그니처는 사실상 다 나눴고, 남은 줄의 90%(168/186)가
  문자열 내용(독스트링·f-string·문자열)이다.
- **정책·기준선 하향**: `bucket_policy.json` style baseline/cap/target 3,819 → 3,326(per_tool ruff 3,326 ·
  per_folder experiments 2,712→2,219, tests 889 · fault_injector 129 · sim 38 · reports 45 · docker 6 그대로),
  `baseline_gated_total` 4,860 → 4,367. `baseline.json` `--update-baseline`(gated 4,367 · raw 13,009 · source 3,306 ·
  test_idiom 8,642 · test 1,061 · ruff raw 8,075 · gated 3,754(2,750+1,004) · mypy 458 · bandit raw 4,476 · assert 제외 4,321).
  계약 테스트 `test_bucket_budget.py`(3,326/4,367 · type_bug 758) · `test_e501_profile.py`(3,053 · 153파일 · 10폴더 ·
  wrap 1,326/text 1,703/leave 24 · 전각 1,144 · wireless 906 1위 · physical_ai 680 2위 · 로드맵 1순위 tests/unit ·
  wireless 906) 갱신. 새 assert 없음(test_idiom 8,642 그대로).
- **게이트 실측**: 래칫 PASS(증가 0·감소 0) · 버킷 **critical 283 · type_bug 758 · style 3,326 PASS**
  (gated 4,367 · raw 13,009) · 억제 대장 **25 = 25 PASS**(bandit 10 · ruff 14 · cppcheck 1, 대장 밖
  14건·10파일 사유 14/0 정보성) · 레거시 14건·10파일 불변 · strict PASS · JUnit
  `tests=61 failures=0 errors=0 skipped=0 suites=5`. 로컬 전체 `pytest` 1,194 passed + 1 skipped(195.36 s),
  정적 단위 12파일 162 passed + 1 skipped(35.84 s).
- **문서**: `e501_profile.py`(3,053건 기준)·`legacy_suppressions_report.py`(QA #14 기준 14건·10파일) 머리말 갱신.
  워크플로 변경 없음.
- **CI**: **Static analysis 런 `51549347435` success**(99aec46 · cppcheck 2.19.0 · strict PASS · bucket PASS 11.21 s ·
  ratchet PASS 11.09 s · ledger 25=25 · legacy 14건·10파일 사유 14/0 · e501-profile 3,053건·153파일 ·
  JUnit `tests=61 failures=0 errors=0 skipped=0 suites=5`) · **CI 런 `51549347397` success**(1번째 시도 ·
  pytest 1,122 passed · 73 skipped = 1,195 in 208.53 s · GoogleTest 30/30 · Robot 24+27 · ROS2 docker e2e smoke PASS).


## 49. wireless 후반부 22파일 ruff format 6차 (정적 분석 QA #15)

#14 에서 `experiments/wireless/` 전반부 30파일을 정리한 뒤 남은 후반부 22파일 — `day14`~`day25`
(day15 없음, 11개 day 폴더), 720건 — 에 `ruff format` 을 적용해 wireless 52파일을 마무리했다.
720건이 314건으로 406건(56.4%) 줄어 **style 버킷 3,326 → 2,919 PASS**, 래칫 gated 4,367 → 3,960 PASS,
E501 3,053 → 2,647건(153파일 그대로)이 됐다. **style 3,000선 · E501 3,000선 · gated 4,000선을 함께 돌파**했다.
`critical_security` 283 은 불변이고 `type_bug` 758(mypy 458)도 그대로다.

```bash
ruff format experiments/wireless/day14/*.py experiments/wireless/day16/*.py experiments/wireless/day17/*.py \
    experiments/wireless/day18/*.py experiments/wireless/day19/*.py experiments/wireless/day20/*.py \
    experiments/wireless/day21/*.py experiments/wireless/day22/*.py experiments/wireless/day23/*.py \
    experiments/wireless/day24/*.py experiments/wireless/day25/*.py
python3 experiments/static_analysis/e501_profile.py \
    --json reports/static-analysis/e501-profile.json --md reports/static-analysis/e501-profile.md   # 2,647건 · 153파일 · 10폴더
python3 experiments/static_analysis/baseline_ratchet.py --update-baseline
python3 experiments/static_analysis/bucket_budget.py --policy experiments/static_analysis/bucket_policy.json \
    --json reports/static-analysis/bucket-budget.json --md reports/static-analysis/bucket-budget.md   # 283 / 758 / 2,919 PASS
python3 -m pytest   # 1,194 passed + 1 skipped
```

- **ruff format 22파일 — 동작 변화 0**: 22파일 모두 다시 썼고 전후 Python AST(`ast.dump`) **22/22 동일**,
  `py_compile` OK, 전체 `pytest` 1,194 passed + 1 skipped(192.52 s). 파일별 E501: day25/drift_cov_rank 61→18(−43) ·
  day23/drift_guard 48→13(−35) · day22/ebx_spending 46→13(−33) · day24/drift_screen_v2 56→26(−30) ·
  day18/nonstationary_gate 31→5(−26) · day20/shrunk_rho_gate 28→3(−25) · day19/overdispersed_gate 31→7(−24) ·
  day25/gate25 49→26(−23) · day24/gate24 49→28(−21) · day21/spending_gate 28→8(−20) · day21/gate 43→26(−17) ·
  day20/gate 34→18(−16) · day23/gate 43→27(−16) · day18/gate 30→15(−15) · day19/gate 33→18(−15) ·
  day22/gate 45→30(−15) · day17/multi_sequential_gate 14→5(−9) · day17/gate 14→8(−6) · day16/gate 10→5(−5) ·
  day14/gate 10→6(−4) · day14/wilson_gate 9→5(−4) · day16/sequential_gate 8→4(−4)
  = **720 → 314 (−406, −56.4%)**. 줄 수 10,624 → 14,531(+36.8%), diff +6,203/−2,296(22파일).
- **I001 1건도 함께 해소(−1)**: `day14/gate.py` 1건. style 버킷 감소는 E501 406 + I001 1 = **407건**(3,326 → 2,919)이다.
- **독스트링 정규화 1/22**: `day19/overdispersed_gate.py` 의 함수 `simulate_drift` 독스트링 공통 들여쓰기가 4칸으로
  정규화돼(포맷만 돌리면 `ast.dump` 21/22, docstring DIFF 1) 원문을 되돌려 **AST 동일 22/22**. E501 은 314 그대로
  (독스트링 줄이 원래 폭 그대로라 변동 0).
- **`# type: ignore` 보정 없음**: 포맷 뒤 mypy 458건과 코드별 분포(arg-type 84 · index 143 · assignment 81 …)가
  전후 동일해 손댈 곳이 없었다. `type_bug` 758 유지.
- **E501 3,053 → 2,647(−406)**: `experiments/wireless` 906 → 500(−406, 52파일 그대로).
  이제 **1위 physical_ai 680 · 2위 tests/unit 659 · 3위 wireless 500 · 4위 experiments 479**.
  줄바꿈 후보 기준 로드맵은 **1순위 tests/unit(wrap 472)** → 2순위 experiments(241) → 3순위 physical_ai(239) →
  4순위 wireless(wrap 363→40) → 5순위 reports(5). 난이도 wrap 1,326→1,003(−323) · text 1,703→1,625(−78) ·
  leave 24→19(−5), 전각 폭만 1,144→1,114(−30, 42.1%), 파일 수 153 그대로.
- **22파일 남은 314건**: f-string 145(223→) · 독스트링 124(그대로) · 호출 30(337→) · 문자열 10(그대로) · 주석 5(그대로).
  시그니처 15→0 · 기타 5→0 · import 1→0. 포맷터가 나눌 수 있는 호출·시그니처를 다 나눴고, 남은 314건의 89%(279/314)가
  문자열 내용(독스트링·f-string·문자열)이다.
- **정책·기준선 하향**: `bucket_policy.json` style baseline/cap/target 3,326 → 2,919(per_tool ruff 2,919 ·
  per_folder experiments 2,219→1,812, tests 889 · fault_injector 129 · sim 38 · reports 45 · docker 6 그대로),
  `baseline_gated_total` 4,367 → 3,960. `baseline.json` `--update-baseline`(gated 3,960 · raw 12,606 · source 2,899 ·
  test_idiom 8,646 · test 1,061 · ruff raw 7,670 · gated 3,347(2,343+1,004) · mypy 458 · bandit raw 4,478 · assert 제외 4,323).
  직전 기준선(#14)은 로컬 실행 시점에 raw 13,009·assert 제외 4,321을 기록했고 이후 로컬·CI 실측은 13,013·4,323
  (테스트 assert 2건이 ruff·bandit 각각 +2)이어서, 이번 `--update-baseline`에서 전후를 같은 실측(13,013 → 12,606)으로 맞췄다.
  계약 테스트 `test_bucket_budget.py`(2,919/3,960 · type_bug 758) · `test_e501_profile.py`(2,647 · 153파일 · 10폴더 ·
  wrap 1,003/text 1,625/leave 19 · 전각 1,114 · physical_ai 680 1위 · tests/unit 659 2위 · 로드맵 1순위 tests/unit ·
  2순위 experiments · wireless 500) 갱신. 새 assert 없음(test_idiom 8,646은 직전 실측과 동일).
- **게이트 실측**: 래칫 PASS(증가 0·감소 0) · 버킷 **critical 283 · type_bug 758 · style 2,919 PASS**
  (gated 3,960 · raw 12,606) · 억제 대장 **25 = 25 PASS**(bandit 10 · ruff 14 · cppcheck 1, 대장 밖
  14건·10파일 사유 14/0 정보성) · 레거시 14건·10파일 불변 · strict PASS · JUnit
  `tests=61 failures=0 errors=0 skipped=0 suites=5`. 로컬 전체 `pytest` 1,194 passed + 1 skipped(192.52 s),
  정적 단위 12파일 162 passed + 1 skipped(33.38 s).
- **문서**: `e501_profile.py`(2,647건 기준)·`legacy_suppressions_report.py`(QA #15 기준 14건·10파일) 머리말 갱신.
  워크플로 변경 없음.
- **CI**: **Static analysis 런 `51554665127` success**(bb2395a · cppcheck 2.19.0 · strict PASS · bucket PASS 8.41 s ·
  ratchet PASS 8.68 s · ledger 25=25 · legacy 14건·10파일 사유 14/0 · e501-profile 2,647건·153파일 · style 2,919 ·
  gated 3,960(raw 12,606) · JUnit `tests=61 failures=0 errors=0 skipped=0 suites=5`) · **CI 런 `51554665040` success**
  (1번째 시도 · pytest 1,122 passed · 73 skipped = 1,195 in 157.21 s · GoogleTest 30/30 · Robot 24+27 · ROS2 docker e2e smoke PASS).

## 50. tests/unit 48파일 ruff format 완결과 시리즈 결산 (정적 분석 QA #16)

로드맵 1순위였던 `tests/unit/` 전체 — E501 이 659건(48파일, 그중 wrap 후보 472건) — 에 `ruff format` 을 적용했다.
659건이 179건으로 480건(72.8%) 줄어 **style 버킷 2,919 → 2,439 PASS**, 래칫 gated 3,960 → 3,480 PASS,
E501 2,647 → 2,167건(153 → 144파일, 9파일 0건)이 됐다. **style 2,500선 · E501 2,200선 · gated 3,500선** 아래로 내려왔고,
`critical_security` 283 은 불변이며 `type_bug` 758(mypy 458)도 그대로다. 정적 분석 QA 시리즈(#1~#16)의 마지막 편이다.

```bash
ruff format $(ruff check --select E501 --output-format json tests/unit \
    | python3 -c "import json,sys; print(' '.join(sorted({x['filename'] for x in json.load(sys.stdin)})))")   # 48파일
python3 experiments/static_analysis/e501_profile.py \
    --json reports/static-analysis/e501-profile.json --md reports/static-analysis/e501-profile.md   # 2,167건 · 144파일 · 10폴더
python3 experiments/static_analysis/baseline_ratchet.py --update-baseline
python3 experiments/static_analysis/bucket_budget.py --policy experiments/static_analysis/bucket_policy.json \
    --json reports/static-analysis/bucket-budget.json --md reports/static-analysis/bucket-budget.md   # 283 / 758 / 2,439 PASS
python3 -m pytest   # 1,194 passed + 1 skipped
```

- **ruff format 48파일 — 동작 변화 0**: 47파일을 다시 썼고 1파일(`test_safety_defaults_snapshot.py`, E501 4건)은 그대로였다.
  전후 Python AST(`ast.dump`) **48/48 동일**(독스트링 정규화 0파일 · 원문 복원 불필요), `py_compile` OK,
  전체 `pytest` 1,194 passed + 1 skipped(191.66 s). 파일별 E501: test_gate_verdict 46→4(−42) · test_profiles 50→15(−35) ·
  test_overdispersed_gate 34→7(−27) · test_experiments 19→2(−17) · test_fault_proxy 22→5(−17) ·
  test_multi_sequential_gate 24→7(−17) · test_compound_refreeze 18→2(−16) · test_physical_ai_qa 19→3(−16) ·
  test_drift_screen_v2 15→0(−15) · test_cause_lead_time 15→1(−14) · test_ros2_bridge 17→3(−14) ·
  test_freeze_drift_est 19→6(−13) · test_shrunk_rho_gate 13→0(−13) · test_wilson_gate 13→0(−13) ·
  test_nonlinear_closed_loop 15→3(−12) · test_hil_auto 13→2(−11) · test_default_contract 16→6(−10) ·
  test_er_oracle_gate 12→2(−10) · test_history_pairs 17→7(−10) · test_report_generator 12→2(−10) · 나머지 28파일 250→102(−148)
  = **659 → 179 (−480, −72.8%)**. 줄 수 12,935 → 14,983(+15.8%), diff +3,098/−1,050(47파일).
  **9파일이 0건**이 됐다(test_drift_screen_v2 · test_shrunk_rho_gate · test_wilson_gate · test_sequential_gate ·
  test_threat_model · test_wireless_layer_qa · test_rf_congestion · test_suite_cost · test_soak).
- **부수 효과 없음**: I001·UP 정리 등 다른 규칙 변동 0. style 감소는 E501 480건 그대로다(2,919 → 2,439).
- **독스트링 정규화 0/48 · `# type: ignore` 보정 0곳**: 포맷 직후부터 `ast.dump` 48/48 동일이었고, mypy 458건과 코드별 분포
  (arg-type 84 · index 143 · assignment 81 …)도 전후 동일해 손댈 곳이 없었다. `type_bug` 758 유지.
- **E501 2,647 → 2,167(−480)**: `tests/unit` 659 → 179(−480, 48 → 39파일). 폴더 순위는 **1위 physical_ai 680 ·
  2위 wireless 500 · 3위 experiments 479 · 4위 tests/unit 179 · 5위 fault_injector 125 · 6위 tests/keywords 90**.
  줄바꿈 후보 기준 로드맵은 **1순위 experiments(wrap 241)** → 2순위 physical_ai(239) → 3순위 wireless(40) →
  4순위 reports(5) → 5순위 tests/keywords(3) → 6순위 tests/unit(wrap 2, text 177). 난이도 wrap 1,003→533(−470) ·
  text 1,625→1,615(−10) · leave 19 그대로, 전각 폭만 1,114→1,056(−58, 48.7%), 파일 153→144(−9).
- **tests/unit 에 남은 179건**: 독스트링 134(그대로) · 주석 37(그대로) · 문자열 5(15→) · f-string 1(그대로) ·
  호출 1(208→) · 시그니처 1(42→). assert 222→0 · wrap 후보 472→2 로, 포맷터가 나눌 수 있는 줄은 사실상 모두 나눴다.
- **정책·기준선 하향**: `bucket_policy.json` style baseline/cap/target 2,919 → 2,439(per_tool ruff 2,439 ·
  per_folder tests 889→409, experiments 1,812 · fault_injector 129 · sim 38 · reports 45 · docker 6 그대로),
  `baseline_gated_total` 3,960 → 3,480. `baseline.json` `--update-baseline`(gated 3,480 · raw 12,134 · source 2,899 ·
  test_idiom 8,654 · test 581 · ruff raw 7,194 · gated 2,867(2,343+524) · mypy 458 · bandit raw 4,482 · assert 제외 4,327).
  계약 테스트 두 파일(`test_bucket_budget.py` 2,439/3,480 · type_bug 758, `test_e501_profile.py` 2,167 · 144파일 ·
  10폴더 · wrap 533/text 1,615/leave 19 · 전각 1,056 · physical_ai 680 1위 · wireless 500 2위 · experiments 479 3위 ·
  tests/unit 179 4위 · 로드맵 1순위 experiments · 2순위 physical_ai)를 새 수치로 바꾸며 assert 4개를 새로 넣어
  test_idiom 이 8,646 → 8,654(+8, ruff S101·bandit B101 각 +4)가 됐다. ruff gated test 는 1,004 → 524(E501 −480).
- **시리즈 결산(#1~#16)**: `E501` **4,870 → 2,167(−2,703, −55.5%)** · `style` **5,360 → 2,439(−2,921, −54.5%)** ·
  `gated` **6,402 → 3,480(−2,922)** · 레거시 억제 **130건·46파일 → 14건·10파일, 사유 14/14(100%)** ·
  `critical_security` 283 불변 · `type_bug` 762 → 758(mypy 462 → 458) · 억제 대장 14 → 25항목 모두 일치 ·
  JUnit 0 → 61 테스트케이스(5 스위트 · 실패 0) · `pytest` 1,055 → 1,194 passed(+1 skipped).

| 편 | 핵심 작업 | E501 | style | gated | 비고 |
|---|---|---|---|---|---|
| #1 | 정적 CI 게이트 도입(cppcheck·ruff·mypy·bandit) | 4,870 | — | — | strict PASS · ruff raw 9,399 |
| #2 | 레거시 래칫 · assert 분리 · 우선순위 버킷 | 4,870 | 5,360 | 6,402 | critical 283 · type_bug 762 |
| #3 | 심화 C 결함 7종 · 억제 대장 CI 게이트 | 4,870 | 5,360 | 6,402 | ledger 14=14 |
| #4 | 심화 Python 11종 · MISRA 실측 · 레거시 130 분류 | 4,870 | 5,360 | 6,402 | 레거시 130건·46파일 |
| #5 | 뮤테이션 비교 12종 · E402 웨이브 1 | 4,870 | 5,360 | 6,402 | 레거시 116건·38파일 |
| #6 | C 뮤턴트 10종 · 버킷 예산 게이트 | 4,870 | 5,360 WARN | 6,402 | ledger 23=23 |
| #7 | style −212(UP006/UP045) · E731 12→0 | 4,867 | 5,148 | 6,190 | 레거시 104건·33파일 |
| #8 | E402 웨이브 2 · JUnit XML 리포트 | 4,867 | 5,148 | 6,190 | 레거시 67건·27파일 |
| #9 | E402 웨이브 3 · E501 분포 프로파일 | 4,867 | 5,148 | 6,190 | 레거시 14건·10파일 |
| #10 | 소형 폴더 3곳 1차 감축 · 사유 100% | 4,749 | 5,030 | 6,072 | 레거시 사유 14/14 |
| #11 | 중형 폴더 3곳 2차 감축 | 4,600 | 4,880 | 5,922 | tests/keywords·tests/e2e·fault_injector |
| #12 | physical_ai gate20~29 3차 감축 | 4,130 | 4,410 | 5,452 | |
| #13 | physical_ai 나머지 16파일 4차 감축 | 3,539 | 3,819 | 4,860 | type_bug 758(mypy 458) |
| #14 | wireless 전반부 30파일 5차 감축 | 3,053 | 3,326 | 4,367 | |
| #15 | wireless 후반부 22파일 6차 감축 | 2,647 | 2,919 | 3,960 | |
| **#16** | **tests/unit 48파일 7차 감축 · 시리즈 결산** | **2,167** | **2,439** | **3,480** | **9파일 0건 · AST 48/48** |

- **게이트 실측**: 래칫 PASS(증가 0·감소 0) · 버킷 **critical 283 · type_bug 758 · style 2,439 PASS**
  (gated 3,480 · raw 12,134) · 억제 대장 **25 = 25 PASS**(bandit 10 · ruff 14 · cppcheck 1, 대장 밖
  14건·10파일 사유 14/0 정보성) · 레거시 14건·10파일 불변 · strict PASS · JUnit
  `tests=61 failures=0 errors=0 skipped=0 suites=5`. 로컬 전체 `pytest` 1,194 passed + 1 skipped(191.66 s),
  정적 단위 12파일 162 passed + 1 skipped(36.04 s).
- **문서**: `e501_profile.py`(2,167건 기준)·`legacy_suppressions_report.py`(QA #16 기준 14건·10파일) 머리말 갱신.
  워크플로 변경 없음.
- **CI**: **Static analysis 런 `51559776431` success**(2e43153 · cppcheck 2.19.0 · strict PASS · bucket PASS 15.56 s ·
  ratchet PASS 15.36 s · ledger 25=25 · legacy 14건·10파일 사유 14/0 · e501-profile 2,167건·144파일 · style 2,439 ·
  gated 3,480(raw 12,134) · JUnit `tests=61 failures=0 errors=0 skipped=0 suites=5`) · **CI 런 `51559776439` success**
  (1번째 시도 · pytest 1,122 passed · 73 skipped = 1,195 in 116.60 s · GoogleTest 30/30 · Robot 24+27 · ROS2 docker e2e smoke PASS).

## 51. 재동결 전 최소 가시 시간 · 긴 창 기울기 추정 (로봇 QA #30)

```bash
python3 experiments/physical_ai/min_visible_track.py \
    --json reports/physical-ai-day30/run.json   # ~213 s
python3 experiments/physical_ai/gate30.py --json reports/physical-ai-day30/run.json \
    --out reports/physical-ai-day30/gate.json --txt reports/physical-ai-day30/gate-run.txt   # 34/34 GREEN
python3 -m pytest tests/unit/test_min_visible_track.py -q                                         # 20 passed
```

29편은 평행선 회귀(800틱 = 10틱 블록 80개, 변화점 하나 + 공통 기울기)와 분할 재동결 가드로 드리프트 위 계단의 알람 부풂(13.7565 → 1.2457 %)과 겹침 경계(gap 1,100/1,200틱)의 계단 흡수를 걷어 냈지만 두 구멍이 남았다. ① **창 앞 경계(gap 1,000틱)** — 두 번째 계단이 재동결 창 [t_ref−200, t_ref] 보다 먼저(창 앞) 들어오면 분할 가드가 켜지지 않고 재동결이 계단을 통째로 흡수했다(late2 0.1667 %, 보인 시간 234틱). 29편의 한계 절에 "재동결이 2차 계단을 먹는다"로 적어 둔 자리다. ② **추적 잡음** — 기울기 표준오차 0.00026~0.00032 z/틱이 1,200틱 수명 동안 쌓이면 0.31~0.38σ 다.

30편은 두 구멍을 고친다. ① **긴 창 기울기 추정** — 평행선 회귀 창을 800 → 1,600틱(10틱 블록 160개, 후보 c 4..156)으로 두 배로 늘린다. 실험 A 는 같은 스트림·같은 시점(t=2400, 창 [800,2400))에서 두 창을 나란히 재고 각 창의 정상 2,000표본 분위수로 문턱을 따로 교정한다(800틱 q995 31.83 → 32.0 · 1,600틱 q995 29.26 → 30.0 — 후보 c 가 73→153개로 늘었는데 분위수는 오히려 낮다). 폐루프의 게이트 판정은 29편 그대로 800틱 tstat(32.0)으로 두고, 게이트가 켜졌을 때 기울기·절편을 적는 회귀만 1,600틱 창으로 넓힌다 — 두 계단이 1,600틱 창에 함께 들어오면 단일 변화점 모형이 가짜 기울기를 읽어 1,600틱 tstat 혼자서는 gap 1,000틱 스트림의 체크 36.24 %에서 켜진다(gate probe: 800틱 gate 0.32 %). ② **재동결 전 최소 가시 시간(min-visible, M=600틱)** — 동결 중 '새 계단' 증거가 나타난 시각(last_ev)을 기억한다. 새 계단은 (i) 5분류 진단이 계단 계열이고 (ii) 회귀의 절편 이동 증거 jump_ev ≥ TH_JUMP(1.5)이며 (iii) 그 증거가 연속 CONFIRM_EV=2 체크 서고 그 전에 연속 QUIET_MIN=2 체크(50틱) 이상 증거가 비어 있던 자리일 때만 센다. 재동결 수명이 다한 체크에서 t − last_ev < 600 이면 재동결을 미루고 다음 체크(25틱 뒤)에 다시 본다. 분할 가드가 켜진 재동결(창을 변화점 앞으로 미는 것)은 흡수가 아니라서 그대로 둔다. M 은 0/300/450/600/750 스윕으로 정했다.

| 갈래 | 무엇을 쟀나 | 실측 (2026-12-25, Linux x86_64 · 4 vCPU · CPython 3.12.16 · numpy 2.5.4 · 고정 시드 291001+ · 6성분 AR(1) φ=0.3 합성 스트림) |
|---|---|---|
| 문턱 재교정 | 정상 2,000표본 T_slope 분위수 (800 → 1,600틱) | q50 10.84→10.17 · q90 19.72→18.57 · q99 29.07→27.10 · q995 31.83→29.26 · q999 40.27→35.25 → 문턱 32.0→30.0 · 오탐 0.5→0.4 % |
| 잡음 | 기울기 표준오차 · 1,200틱 누적 (8시나리오) | 0.00026~0.00032 → **0.00008~0.00011 z/틱**(2.82~3.25배) · 누적 **0.309~0.381σ → 0.096~0.131σ** |
| 기울기 RMSE | 참값과의 오차 (800 → 1,600틱) | null 0.00046→0.00016 · drift_002 0.00046→0.00016 · drift_004 0.00045→0.00017 · d002_step2 0.00027→0.00008 |
| 계단 오염 | β₀ 중앙값 · jump · gate % | step_2 +0.00003 / +0.00001 · jump 1.96 / 1.97 · gate 0.0 / 0.2 % · step_3 jump 2.95 / 2.97 · gate 0.0 / 0.0 % |
| 드리프트 회복 | β₀ · T_slope · gate % | δ 0.001 0.00101 / 140.6 / 100.0 % (800틱 gate 37.7 %) · 0.002 0.00200 / 557.6 / 100.0 % (94.7 %) · 0.004 0.00400 / 1944.1 / 100.0 % |
| 드리프트 위 계단 | β₀ · jump · gate % | δ0.002+2σ 0.00201 · 1.98 · 100.0 % (800틱 99.8 → 100.0) · δ0.004+2σ 0.00401 · 1.97 · 100.0 % |
| 게이트 탐침 | gap 1,000 두 번째 계단 뒤 47체크×60 = 2,820표본 | 800틱 tstat gate **0.32 %** (q99 26.5) vs 1,600틱 tstat 혼자 **36.24 %** (q99 334.2 · both 0.0 %) |
| 경계 gap 1,000틱 (창 앞 100 %) | late2 % · 보인 시간 · 전체 알람 % | 29편 0.1667 · 234틱 · 4.4757 → **30편 64.65 · 643틱 · 10.3554** (유예 16.18체크 = 404.6틱 · 검출2 100.0 %) |
| 경계 gap 900틱 (창 앞 98.3 %) | 같은 열 | 29편 6.4889 · 327틱 · 6.0141 → **30편 66.45 · 644.5틱 · 10.9859** (유예 13.13체크 = 328.3틱) |
| 경계 gap 1,100/1,200틱 (겹침 100 %) | 분할 재동결 · late2 · 유예 | 분할 1.0 / 0.83회 · late2 4.2556 / 4.5 % 그대로 · 유예 0.47 / 0.22체크 (알람 4.2159→4.2239 · 2.8873→2.8880) |
| 경계 gap 1,300~1,500틱 (창 뒤 100 %) | late2 % · 검출2 % · 유예 | 5.0444 / 4.8889 / 4.7167 · 100 / 98.33 / 100 · 유예 ≤ 0.13체크 (분할 0회) |
| M 스윕 gap 1,000 | M 0/300/450/600/750 | late2 0.1667 / 10.0722 / 42.5889 / **64.65** / 64.9444 % · 보인 시간 234 / 343 / 493 / **643** / 793틱 · 알람 4.5565 / 6.1554 / 8.2801 / **10.3554** / 12.4043 % |
| M 스윕 gap 1,100/1,200 | 같은 M | 알람 4.2159~4.2279 / 2.8873~2.8880 % 로 평평(유예 ≤ 0.57체크) — 분할 가드가 이미 잡는다 |
| 폐루프 정상 · 드리프트 | 알람 % (CAUSE → TRACK → SMOOTH) | null 0.1355 그대로 · δ0.002 0.2685 → 0.2391 → 0.2395 (동결 0.43→0.03 %) · δ0.004 0.9442 · 분산 0.2801 그대로 |
| 폐루프 순수 계단 +2σ | 알람 % · late · 유예 | CAUSE 1.3333 · TRACK 1.3373 · SMOOTH 1.3264 · SMOOTH_MV600 **1.3264** (late 4.5667 · 유예 0.0체크 — 가드가 아무것도 안 바꾼다) |
| 폐루프 계단 뒤 회복(800틱) | 알람 % | CAUSE 1.0475 · TRACK 1.0971 · SMOOTH 1.0685 · SMOOTH_MV600 1.0826 (유예 0.32체크) |
| 폐루프 드리프트 위 계단 | 알람 % · late · 동결 중 알람 | CAUSE 13.7565 · 37.6833 → TRACK 1.2457 · 4.5 · **3.8167** → SMOOTH 1.3822 · 4.1333 · **4.3403** (검출 96.67 · 재동결 뒤 0.1671 그대로) |
| 폐루프 두 번째 계단(gap 1,600틱) | 알람 % · late2 % · 유예 | CAUSE = TRACK 2.5609 · SMOOTH 2.5699 · SMOOTH_MV600 2.6065 (late2 4.4222 → 4.4722 · 유예 0.65체크) |
| 게이트 | `gate30.py` | **34/34 GREEN** (setup 6 · smooth 7 · boundary 7 · sweep 5 · loop 9) · 단위 테스트 20개 |

`min_visible_track.py` 는 29편 모듈(`freeze_drift_est`)의 분포 도우미·AR(1) 생성기·진단기·폐루프를 그대로 확장해 쓰고 고정 시드(291001 — 29편과 같은 루프·경계 스트림) 합성 스트림만 쓴다(실기 측정 없음). `gate30.py` 는 모든 주장을 수치로 박아 두고 하나라도 깨지면 종료 코드 1을 낸다. 핵심 교훈: ① **기울기 잡음은 창 길이로 줄인다** — 같은 스트림·같은 시점에서 창만 800 → 1,600틱으로 늘리니 표준오차가 3.1배(0.00031 → 0.00010 z/틱, 1,200틱 누적 0.37 → 0.13σ), RMSE 도 0.00046 → 0.00016 으로 줄었고 계단 오염은 그대로 0 이다(jump 1.97). 드리프트 δ=0.001 에서 게이트가 37.7 → 100.0 % 로 켜지는 부수 효과도 있다. ② **문턱은 창마다 따로 교정한다** — 1,600틱 창은 후보 c 가 73 → 153개로 늘었는데 정상 분위수는 오히려 낮아졌다(q995 31.83 → 29.26). ③ **게이트는 800틱 tstat 그대로** — 두 계단이 1,600틱 창에 함께 들어오면 단일 변화점 모형이 두 계단 사이의 계단을 가짜 기울기로 읽는다(gap 1,000틱에서 1,600틱 tstat 혼자 36.24 % 켜짐 vs 800틱 0.32 %). 넓힌 것은 '게이트가 켜졌을 때 적는 회귀'뿐이다. ④ **최소 가시 시간은 창 앞 경계를 되살린다** — gap 1,000틱에서 29편은 0.1667 %(234틱)로 조용히 흡수했지만, M=600 은 재동결을 404.6틱 미뤄 두 번째 계단을 643틱 동안 보이게 한다(late2 64.65 %). gap 900틱도 6.49 → 66.45 %. 대가는 그 경계에서 전체 알람 4.4757 → 10.3554 %(두 계단이 기준선 위 +4σ 라 보이는 동안 65 %/틱). 겹침(gap 1,100/1,200)은 분할 가드가 이미 잡아 M 이 거의 안 켜지고(≤ 0.47체크), 창 뒤(1,300~1,500)와 순수 계단·정상·드리프트에서는 잠잠하다(단일 계단 유예 0.0체크 · step_clear +0.014 %p · step_two +0.037 %p). ⑤ **M=600 이 포화점** — 측정 창 300~600틱을 다 덮는 600 에서 late2 가 64.65 % 로 선 뒤 750 은 64.9444 % 로 거의 그대로이고 알람만 12.4043 %(+2.05 %p)로 오른다. ⑥ **1,600틱 창은 29편의 늦은 동결 치우침을 드러낸다** — 29편의 800틱 창은 계단이 창의 아래 경계(블록 4 = 40틱)에 닿는 순간(동결 760~800틱) 변화점이 잘려 '계단 앞 직선'이 계단 위쪽을 섞어 잡고, 그 닻이 계단이 창 밖으로 나간 뒤(800~1,200틱)까지 남아 동결 중 알람이 3.8167 % 로 내려앉는다. 1,600틱 창은 계단이 수명 1,200틱 내내 창 안(c* 150 근처 → 40)에 있어 치우침이 없다 — 동결 중 알람 4.3403 %, 드리프트 위 계단 전체 알람 1.2457 → 1.3822 %(29편의 조용함에 늦은 동결의 반쯤 흡수가 섞여 있었다). 한계: 두 계단이 800틱 안에 연달아 오면(gap ≤ 800틱) 계단 증거가 비지 않아 '새 계단'을 못 센다 · 최소 가시 시간은 새 계단이 마지막으로 보인 뒤에만 세므로 여러 계단이 600틱 간격으로 이어지면 동결이 계속 길어진다 · gap 1,000틱의 65 %/틱 가시 알람은 조용한 대안(창 앞 변화점을 찾아 기준선을 계단 전 수준으로 재동결)을 아직 재지 않은 몫이다. 다음 편(#31) 후보: 창 앞 변화점 가드(분할 검정 창을 [t−W−M, t) 로 넓혀 창 앞 계단을 찾아 [cp−W, cp) 로 재동결) 또는 29편 늦은 동결 치우침을 드리프트 위 계단에서 따로 격리하기.

## 52. 드리프트 인식 EB-X 사전분포 · 조건부 지표 산포 하한 · 평균(z²) 스크린 (무선 FW QA #26)

```bash
python3 experiments/wireless/day26/drift_prior_gate.py \
    --json reports/wireless-day26/run.json   # ~174 s
python3 experiments/wireless/day26/gate26.py --from-json reports/wireless-day26/run.json \
    --json reports/wireless-day26/gate.json --txt reports/wireless-day26/gate-run.txt   # 31/64칸 · 0/8 GREEN · 계약 17/17
python3 -m pytest tests/unit/test_drift_prior_gate.py -q                                         # 18 passed
```

25편은 EB-X 경계의 드리프트 누수(약한 고리)를 스트림 풀링 하한(`EB_X_PF`)으로 막았지만 단일 지표 회귀(B1) 검출이 90.5 → 82.5 % 로 주저앉았고, 순위·런 스크린은 기울기 대비보다 G2/G1 판별력이 낮았으며(승수 1.15·1.32 vs 1.60), 조건부 기울기 가드(`EB_X_DS_CK`)는 α drift 4.2 % 로 기준 2.5 % 를 넘겼다. 26편은 그 README 가 남긴 세 갈래를 같은 고정 시드 합성 스트림(9개 시나리오 × 30,000회, 실장비 측정 아님)으로 잰다.

① **드리프트 인식 EB-X 사전분포(`EB_X_DR`)** — 안정 영가설·중심은 그대로 두고 과대산포 슬랩을 운영 이력의 드리프트 블록(8,000 중 1,200 스트림 × 12지표 = 14,400 표본/열람)만으로 따로 적합한다. 스트림 수준 드리프트 사후 `P_D`(12지표 `u` 의 결합 우도비, 사전확률 15 %)로 지표별 ρ̃ 를 `(1−P_D)ρ_S + P_D ρ_D` 로 섞는다. G2 차단 7.24 → 4.3 % 로 내려가지만 B1 검출도 90.5 → 86.3 % 로 함께 빠진다 — P_D≥0.5 가 G2 80.7 % 인데 B1 도 16.1 %(열람 7)로 켜진다: EB-X 의 시간 분산 증거 `yt` 가 12지표 풀링이라 단일 지표 회귀에서도 12지표 `u` 가 모두 올라가기 때문이다(드리프트 슬랩도 안정 슬랩과 거의 같다: μ_d 1.478 vs μ₁ ~1.35). EB_X_PF(2.9 % / B1 82.5 %)와 EB_X(7.2 % / 90.5 %) 사이의 소프트 혼합.

② **조건부 지표 산포 하한(`EB_X_CF`)** — #24 조건부 기울기 스크린의 K 조건부 정규점수 `z_m` 을 지표 방향으로 모아 최댓값 지표 1개를 뺀 평균 `z²` 을 지표 산포 통계 `S_scatter` 로 쓴다(K 조건부라 기저율에 평평). 안정 캘리브레이션의 열람별 (1−q) 분위수(q=0.05, sticky)를 넘는 스트림에만 `ρ̃_j ← max(ρ̃_j, ρ20)` 하한을 건다. 트리거 sticky: G2 54.5 % · G3 99.0 % · G1 22.8 % · B1 9.2 % · B4 18.6 % · G0 7.7 %. 결과 G2 7.24 → **4.65 %**, G3 5.34 → **2.32 %** 이면서 B1 **89.5 %**(EB_X_PF 82.5 %)·B4 **67.4 %**(59.9 %)를 지킨다. q 스윕(0.01/0.02/0.05/0.10): G2 5.7/5.3/4.7/4.0 %, B1 90.1/89.9/89.5/88.9 %. α drift 2.5 % 선은 못 넘어 4/8(EB_X_DS_CK 와 같은 칸 수지만 B1·B4 검출이 높다).

③ **평균(z²) 풀링 조건부 기울기 스크린(`S_cond_mean`)** — #24 스크린의 지표 풀링을 중앙값에서 평균으로 바꾼다(`mean_{K≥1} z_m²`, 정보 지표 6개 이상, q=0.05 재교정). sticky(2..6) G2/G1 이 31.9/20.0 → **35.9/17.7 %**(승수 1.59 → **2.02**), G0 8.7 → 5.5 %, B1 10.5 → 7.8 %, B4 12.1 → 10.1 %; q=0.05/0.10/0.20 승수 2.02/1.60/1.27(중앙값 1.59/1.38/1.22). 대가는 버스트 민감도 — G3 의심률 73.1 → **97.0 %**(B3 71.9 → 96.7 %, 버스트 스위치가 받는다), θ=4 % 에서 sticky(2..7) 30.6 vs 26.3 %. 가드 규칙 `EB_X_DS_CM` 은 평균 통계 `S_mean`([1])을 평균 문턱과 비교해(초기 구현의 중앙값 [0] 오사용 정정) B1 87.4 %·G1 0.8 %·G3 1.3 %·G2 3.63 %(EB_X_DS_CK 85.7·0.8·1.8·4.17 %), 가드가 켜지는 G2 57.6 %(CK 48.0 %)로 α drift 를 3.6 % 로 낮췄지만 2.5 % 선은 못 넘고 램프 B4 에도 켜져(37.3 % vs 22.2 %) B4 검출 53.8 %(60.0 %)로 4/8.

| 갈래 | 무엇을 쟀나 | 실측 (2026-12-25, Linux x86_64 · 4 vCPU · CPython 3.12.16 · numpy 2.5.4 · 고정 시드 20261223+ · 6성분 AR(1) φ=0.3 합성 스트림) |
|---|---|---|
| EB_X_DR | P_D≥0.5 (열람 7) · G2 차단 · B1 검출 | G2 80.7 % · G1 3.3 % · B1 16.1 % → G2 7.24 → **4.3 %**, G3 5.34 → 2.3 %, B1 90.5 → 86.3 %, B4 69.3 → 64.5 % (4/8) |
| EB_X_CF | S_scatter 트리거 sticky(q=0.05) · 차단/검출 | G2 54.5 % · G3 99.0 % · G1 22.8 % · B1 9.2 % · B4 18.6 % → G2 **4.65 %**, G3 **2.32 %**, B1 **89.5 %**, B4 **67.4 %**, G1 0.97 % (4/8) |
| S_cond_mean | 중앙값 → 평균 풀링 sticky(2..6) | G0 8.7→5.5 · G1 20.0→17.7 · G2 31.9→35.9 · G3 73.1→97.0 · B1 10.5→7.8 · B4 12.1→10.1 % · 승수 1.59→2.02 |
| EB_X_DS_CM | 평균 스크린 가드 규칙 | G2 3.6 % · G3 1.3 % · B1 87.4 % · B4 53.8 % · 가드 G2 57.6 % (4/8) |
| 게이트 | `gate26.py` 8규칙 × 8기준 + 계약 17개 | **31/64칸 · 0/8 GREEN** (i.i.d. 18/24 · 비정상 13/40) · 스탠딩 최선 EB_X_DS 5/8 · 계약 **17/17 GREEN** · 단위 테스트 18개 |
| 신뢰도 | 통합 오탐·검출·PPV | EB_X 3.40/46.8/93.2 · EB_X_CF 1.99/43.4/95.6 · EB_X_DR 1.90/41.6/95.6 · EB_X_DS_CM 1.44/38.8/96.4 · EB_X_PF 1.44/38.7/96.4 · EB_X_DS 1.14/37.6/97.1 % |
| 스윕 | 드리프트 σ0.60 / 버스트 λ0.30 / 램프 p_end 8 % | EB_X 17.2/27.1/69.5 · EB_X_DR 11.3/14.7/64.6 · EB_X_CF 10.6/14.3/67.5 · EB_X_DS_CM 8.1/7.6/54.6 · EB_X_DS 6.0/7.9/53.9 % |

`drift_prior_gate.py` 는 #24 조건부 기울기 스크린의 K 조건부 정규점수(`cond_z`)를 지표 방향으로 모아 평균·산포 통계를 만들고, 캘리브레이션 드리프트 블록으로 EB-X 슬랩을 따로 적합해 스트림 사후 P_D 를 계산한다. `gate26.py` 는 8규칙×8기준 점수판에 더해 이번 편의 수치 계약 17개(평균 스크린 승수 > 중앙값, P_D 선택도, EB_X_CF·EB_X_DR 의 검출 지킴 등)를 검산하고 하나라도 깨지면 종료 코드 1을 낸다. 핵심 교훈: ① **조건부 지표 산포는 드리프트를 단일 지표 회귀와 가른다** — 최댓값 1개를 뺀 평균 z² 은 G2 54.5 % · B1 9.2 % 로 켜져, 하한을 드리프트에만 걸어 α drift 를 7.24 → 4.65 % 낮추면서 B1 89.5 %·B4 67.4 % 를 지켰다(EB_X_PF 는 2.9 % / 82.5 % / 59.9 %). ② **드리프트 인식 사전분포는 소프트 혼합으로는 부족하다** — P_D 는 G2 80.7 % · G1 3.3 % 로 선택적이지만 B1 도 16.1 % 켜지고(풀링 시간 분산), 섞어도 α drift 4.3 % 에 그친다. ③ **평균 풀링은 판별력을 올리고 버스트 민감도를 판다** — G2/G1 승수 1.59 → 2.02, G0 8.7 → 5.5 %, 대가로 G3 97.0 %; 가드로 택하면(`EB_X_DS_CM`) 스크린이 G2 에 더 켜져(57.6 % vs CK 48.0 %) α drift 가 4.2 → 3.6 % 로 내려가지만 램프 B4 에도 켜져 B4 검출이 67.6 → 53.8 % 로 깎인다. 한계: S_scatter 트리거는 열람당 영가설 5 %(sticky 24 %)를 쓰는 한 G2 54.5 % 가 천장이고, 드리프트 슬랩이 안정 슬랩과 거의 같은 모양이라 P_D 의 선택도는 yt 풀링에 막힌다. 다음 편(#27) 후보: q=0.10 트리거 + 평균(z²) 스크린 2단 열쇠의 조건부 하한, 또는 조건부 평균 z² 이 ρ20 대신 경계를 정하는 지표별 사상, 혹은 스트림 우도에서 풀링 `yt` 를 빼낸 드리프트 사후.

## 53. 가상 CAN 신호 결함 주입과 Fail-safe 검증 (차량 SW QA #1)

```bash
python3 experiments/vehicle_sw/can_fault_injection/fault_injection.py \
    --json reports/vehicle-sw-can01/run.json   # ~13 s
python3 experiments/vehicle_sw/can_fault_injection/gate_can01.py \
    --from-json reports/vehicle-sw-can01/run.json \
    --gate-json reports/vehicle-sw-can01/gate.json \
    --txt reports/vehicle-sw-can01/gate-run.txt   # 38/38 PASS (codec 10 · adapter 2 · normal 4 · scenario 21 · replay 1)
python3 -m pytest tests/unit/test_can_fault_injection.py -q                # 29 passed
```

차량 도메인 시리즈의 첫 실험이다. 실제 차량·ECU·CANoe/CAPL·HIL 없이 표준 라이브러리만으로 가상 CAN 버스와 DBC 신호 코덱(리틀 엔디안 Intel · 빅 엔디안 Motorola · 부호 있는 2의 보수 · 스케일·오프셋 · 물리값 범위 · CRC-8/SAE-J1850 · Alive Counter mod 16)을 만들고, 차량 제어 프레임 3개(VEH_DYN 0x120 10 ms · VEH_TQ 0x121 20 ms · VEH_BRK 0x122 20 ms, 신호 13개)에 결함 7종을 고정 시드(SplitMix64 · 20261225+)로 주입해 수신측 Fail-safe 모니터의 탐지율·오탐률·탐지 지연(ms)·Fail-safe 진입 시점을 실측했다. 정상 트래픽은 200회 × 5,000 ms(가상 시간) = 200,000프레임, 결함 시나리오는 각 200회(첫 결함 프레임 예정 시각 500 ms 고정)다.

| 시나리오 | 메시지 (주기) | 탐지율 | 지연 중앙 ms (min~max) | 진입 프레임 | 사유 |
|---|---|---|---|---|---|
| frame_drop (5프레임 누락) | VEH_DYN (10 ms) | 200/200 | 20.788 (20.034~21.92) | 0 | TIMEOUT |
| jitter_stretch (10→22 ms × 4) | VEH_DYN (10 ms) | 200/200 | 34.493 (34.001~34.997) | 2 | JITTER |
| alive_stuck (값 반복) | VEH_TQ (20 ms) | 200/200 | 20.486 (20.005~20.999) | 2 | ALIVE_STUCK |
| alive_skip (+2씩 증가) | VEH_BRK (20 ms) | 200/200 | 20.487 (20.007~21.0) | 2 | ALIVE_SKIP |
| crc_corrupt (XOR 0x5A) | VEH_TQ (20 ms) | 200/200 | 20.437 (20.001~20.987) | 2 | CRC |
| range_violation (300 bar > 250) | VEH_BRK (20 ms) | 200/200 | 0.477 (0.01~0.99) | 1 | RANGE |
| stuck_at (5프레임 동결) | VEH_DYN (10 ms) | 200/200 | 40.502 (40.005~40.999) | 5 | STUCK_AT |

`dbc.py` 는 CRC-8/SAE-J1850(poly 0x1D · init 0xFF · xorout 0xFF · `123456789` → 0x4B)과 비트 배치(VEH_SPEED 0\|16@1 · STEER_ANGLE 16\|16@1 오프셋 −780 · BRAKE_PRESS 32\|12@1 · TQ_REQ 7\|12@0 부호 · BRK_PRESSURE 15\|16@0 · ALIVE_CNT 4비트 · CRC8 56\|8), `VirtualCanBus`·`VirtualBusAdapter`, python-can 지연 import `PythonCanAdapter`·`open_socketcan` 어댑터를 제공한다. `fault_injection.py` 의 `FailSafeMonitor` 는 1 ms 틱 타임아웃 → CRC(2회 연속) → 지터(2회 연속) → Alive 정지/건너뜀(2회 연속) → 물리값 범위(1회) → 스턱(5프레임 동결) 순서로 검사하고 한 번 진입하면 래치한다. 정상 트래픽은 신호마다 3 LSB 표준편차 잡음과 예정 시각 + 0..1 ms 도착 지연을 넣었다.

| 갈래 | 무엇을 쟀나 | 실측 (2026-12-25, Linux x86_64 · 4 vCPU · CPython 3.12.16 · 고정 시드 20261225+ · 합성 시뮬레이션) |
|---|---|---|
| 정상 트래픽 | 오탐률 · 프레임 | 200회 × 5,000 ms · 200,000프레임 · **0/200 (0.0 %)** · Wilson 95 % 상한 **1.8846 %** · 정상 프레임 100 % CRC·Alive·범위 통과 |
| frame_drop | VEH_DYN 500~540 ms 5프레임 누락 → 30 ms 타임아웃 | 200/200 · 지연 중앙 20.788 ms(20.034~21.92) · 2.08주기 · 진입 520.788 ms · TIMEOUT |
| jitter_stretch | VEH_DYN 주기 22 ms × 4 → 15 ms 상한 2회 위반 | 200/200 · 지연 중앙 34.493 ms(34.001~34.997) · 2프레임째 · 진입 534.493 ms · JITTER |
| alive_stuck | VEH_TQ Alive Counter 8 고정 | 200/200 · 지연 중앙 20.486 ms(20.005~20.999) · 2프레임째 · 진입 520.486 ms · ALIVE_STUCK |
| alive_skip | VEH_BRK Alive Counter +2씩(홀수 누락) | 200/200 · 지연 중앙 20.487 ms(20.007~21.0) · 2프레임째 · 진입 520.487 ms · ALIVE_SKIP |
| crc_corrupt | VEH_TQ 3프레임 CRC 바이트 XOR 0x5A | 200/200 · 지연 중앙 20.437 ms(20.001~20.987) · 2프레임째 · 진입 520.437 ms · CRC |
| range_violation | VEH_BRK BRK_PRESSURE 300.00 bar(최대 250) | 200/200 · 지연 중앙 0.477 ms(0.01~0.99) · 1프레임째 · 진입 500.477 ms · RANGE |
| stuck_at | VEH_DYN 물리 신호 3개 490 ms 값으로 동결 | 200/200 · 지연 중앙 40.502 ms(40.005~40.999) · 5프레임째 · 진입 540.502 ms · STUCK_AT |
| Fail-safe 명령 | 진입 시 제어 명령 | 7시나리오 × 200회 = 1,400회 전부 **SAFE_STATE**(TQ_REQ=0 · TQ_EN=0) |
| 코덱 계약 | CRC 검산 · 비트 플립 · 엔디안 · 왕복 | 0x4B · 단일 비트 플립 64/64 · 부호 TQ_REQ −25.0 → F0 60 · 왕복 32/32 · 범위 이탈 300 bar 거부/허용 |
| 어댑터 · 재현 | 가상 버스 왕복 · python-can 가짜 Bus 변환 · 같은 시드 재실행 | 왕복 일치 · 송신 id 0x120 → 수신 0x121 · t 1250.0 ms · 같은 시드 동일 진입 시각 |
| 게이트 | `gate_can01.py` | **38/38 PASS** (codec 10 · adapter 2 · normal 4 · scenario 21 · replay 1) · 단위 테스트 29개 |

핵심 교훈: ① **검출 사유가 먼저 갈린다** — 같은 5프레임 누락도 30 ms 타임아웃이 520.788 ms 에 잡고, 주기를 22 ms 로 늘리면 타임아웃(30 ms) 전에 지터 위반 2회(34.493 ms)가 잡는다. 장애 종류마다 먼저 켜지는 문이 다르다. ② **디바운스 2회의 가격은 한 주기다** — CRC·Alive·지터는 2회 연속 위반에서 Fail-safe 로 들어가 20 ms 주기 메시지는 20.4~20.5 ms, 10 ms 주기 지터는 34.5 ms 가 걸린다. ③ **물리값 범위 위반은 즉시다** — 300 bar 프레임 한 장이 도착하자마자(0.477 ms) RANGE 로 들어갔다. ④ **정상 잡음으로는 오탐이 없다** — 3 LSB 잡음 + 0..1 ms 지연에서 200,000프레임 동안 스턱·지터·타임아웃·CRC·Alive·범위 오탐 0회. 한계: 실제 차량·ECU·HIL 수치가 아니고 `python-can`/`vcan0`(SocketCAN) 왕복은 CI 에 python-can 이 없어 미실행이다(`PythonCanAdapter` 변환은 가짜 Bus·Message 로만 검증, `open_socketcan()` 은 호스트 확장 지점). ISO 26262·AUTOSAR E2E 적합성 검증도 아니다. 다음 편 후보: `python-can`+vcan0 왕복 실측, E2E Profile 1 의 Data ID·시퀀스 오류 카운트 추가, 결함 동시 2종(누락+CRC)에서 우선순위 판정.

## 54. 가상 UDS 진단 세션 · DTC 디바운싱 · NRC 결함 주입 (차량 SW QA #2)

```bash
python3 experiments/vehicle_sw/uds_diagnostics/uds_sim.py \
    --json reports/vehicle-sw-uds02/run.json   # ~0.3 s
python3 experiments/vehicle_sw/uds_diagnostics/gate_uds02.py \
    --from-json reports/vehicle-sw-uds02/run.json \
    --gate-json reports/vehicle-sw-uds02/gate.json \
    --txt reports/vehicle-sw-uds02/gate-run.txt   # 90/90 PASS (isotp 9 · protocol 14 · normal 10 · scenario 34 · control 17 · contract 5 · replay 1)
python3 -m pytest tests/unit/test_uds_diagnostics.py -q                # 75 passed
```

차량 SW QA 시리즈의 두 번째 실험이다. 실제 차량·ECU·CANoe/vTESTstudio·OEM Seed/Key 알고리즘·ISO 14229 전 규격 인증 없이 표준 라이브러리만으로 가상 ISO-TP 채널(단일 프레임 ≤7바이트 · 첫 프레임 12비트 길이 ≤4,095 · 연속 프레임 1..15→0 · 흐름 제어 CTS/WAIT/OVFLW · 0xCC 패딩)과 UDS(ISO 14229 스타일) 진단 서버를 만들고, 고정 시드(SplitMix64 · 20261226+)로 결함 16종을 17개 시나리오로 주입해 테스터가 정확히 검출하는지 쟀다. 정상 대조는 진단 시퀀스 12요청 × 200회와 DTC 수명주기 200회, 결함 시나리오는 17종 × 200회 + 같은 시드의 정상 대조 200회다.

| 시나리오 | 결함 주입 | 탐지 | 지연 중앙 ms (min~max) | 대조 오탐 |
|---|---|---|---|---|
| s3_timeout_bypass | S3 5,000 ms 뒤 Default 복귀·보안 잠금 누락 | 200/200 | 278.14 (63.387~510.167) | 0/200 |
| nrc_misclassify | NRC 오분류(0x13↔0x12 · 0x7E/0x7F→0x11), 탐침 12종 | 200/200 | 24.905 (14.765~33.4) | 0/200 |
| protected_did_bypass | 잠금 상태에서 0xF1A0 응답(0x33 누락) | 200/200 | 12.18 (7.547~17.481) | 0/200 |
| security_lockout_missing | 틀린 키 3회 뒤 10,000 ms 잠금 누락 | 200/200 | 87.403 (70.601~104.962) | 0/200 |
| dtc_debounce_chatter | 채터링(실패 2·정상 1 × 30주기)에서 오확정(8표본) | 200/200 | 907.57 (902.208~912.191) | 0/200 |
| dtc_confirm_early | 연속 실패 5표본에서 Confirmed | 200/200 | 57.12 (52.244~62.182) | 0/200 |
| dtc_confirm_late | 연속 실패 6표본에서 Confirmed 없음 | 200/200 | 84.41 (75.375~93.498) | 0/200 |
| dtc_heal_stuck | 정상 3표본에도 testFailed 유지 | 200/200 | 131.404 (118.884~142.938) | 0/200 |
| dtc_heal_early | 정상 1표본 만에 Healed | 200/200 | 77.077 (72.25~82.184) | 0/200 |
| dtc_clear_while_driving | 30 km/h 에서 ClearDTC 허용 | 200/200 | 6.684 (2.313~12.171) | 0/200 |
| dtc_clear_active_fault | 고장 지속 중 ClearDTC 허용 | 200/200 | 7.127 (2.282~12.117) | 0/200 |
| dtc_clear_healed_refused | 정지·정상인데 ClearDTC 거부 | 200/200 | 7.518 (2.237~12.171) | 0/200 |
| p2_response_delay | 0x78 없이 응답 +60~100 ms (P2 초과) | 200/200 | 50.0 (50.0~50.0) | 0/200 |
| p2_pending_missing | 0x78 누락 후 응답 60~95 ms (P2 초과) | 200/200 | 50.0 (50.0~50.0) | 0/200 |
| p2star_timeout | 0x78 뒤 최종 응답 +5,100~5,300 ms (P2* 초과) | 200/200 | 5006.81 (5003.235~5010.176) | 0/200 |
| isotp_cf_loss | 20바이트 응답 CF 2 유실 → N_Cr | 200/200 | 1007.157 (1002.503~1012.436) | 0/200 |
| response_lost | 응답 전체 유실 → P2 | 200/200 | 50.0 (50.0~50.0) | 0/200 |

`isotp.py` 는 SF/FF/CF/FC 코덱과 재조립기를 제공한다. PCI 벡터: `0x22 0xF1 0x90` → `03 22 F1 90 CC CC CC CC`, 20바이트 → FF `10 14` + CF `21` `22`, 120바이트 → CF 17장(1..15→0→1), 4,095바이트 허용·4,096바이트 거부, FC CTS `30 00 05`. `uds_server.py` 의 `UdsServer` 는 서비스 0x10(Default 0x01 · Extended 0x03 · S3 5,000 ms) · 0x22 ReadDataByIdentifier(공개 F190 VIN 17바이트 · F187 부품 번호 11바이트 · F195 · 0100, 보호 F1A0 보정 서명 16바이트) · 0x19 ReadDTCInformation(0x02 상태 마스크 · 0x01 개수) · 0x14 ClearDiagnosticInformation · 0x27 SecurityAccess(모의 Seed/Key `rotl32(seed,5) XOR 0x5A5A5A5A`, seed `0x12345678` → key `0x1CD09558`, 틀린 키 3회 → 10,000 ms 잠금 NRC 0x37) · 0x3E TesterPresent(0x80 억제 비트)를 처리하고 NRC 0x11·0x12·0x13·0x22·0x24·0x31·0x33·0x35·0x37·0x78·0x7E·0x7F 를 돌려준다. `DtcDebouncer` 는 Fault Counter 기반으로 연속 실패 3표본 Failed(0x27) → 6표본 Confirmed(0xAF) → 연속 정상 3표본 Healed(0x28, confirmed 유지) → Clear 0x00 전이를 한다. `uds_sim.py` 의 `transact()` 는 이벤트 시뮬레이션으로 SF/FF/CF 프레임과 FC 핸드셰이크, P2 50 ms · P2* 5,000 ms · N_Cr 1,000 ms 타이머를 재현한다. 빠른 응답은 2~12 ms, 느린 서비스(0x19 0x02 · 0x27 0x01)는 0x78(3~10 ms) 뒤 최종 60~95 ms 다.

| 갈래 | 무엇을 쟀나 | 실측 (2026-12-26, Linux x86_64 · 4 vCPU · CPython 3.12.16 · 고정 시드 20261226 · 합성 시뮬레이션) |
|---|---|---|
| 정상 진단 시퀀스 | 이상률 · 요청 · 관측 | 0/200 (0.0 %, Wilson 95 % 상한 1.8846 %) · 요청 2,400 · 타임아웃 0 · 0x78 pending 400 · 멀티프레임 600 · 빠른 최대 17.484 ms < P2 50 · 느린 최대 95.199 ms < P2* 5,000 |
| 정상 응답 지연(중앙 ms) | 빠른 · 멀티프레임 · 느린 | 읽기(잠금) 7.143 · 대화 세션 진입 7.065 · Key 6.885 · TesterPresent 7.141 · Default 복귀 7.293 · Clear in Default 6.529 / VIN 12.439 · 부품 번호 12.357 · 보호 DID 12.474 / Seed 78.368 (60.412~95.199) · ReadDTC 77.124 (60.265~95.154) |
| 정상 DTC 수명주기 | 이상 · 상태 바이트 | 0/200 (0.0 %) · Failed 3표본 · Confirmed 6표본 0xAF · Healed 9표본 0x28 · Clear 뒤 기록 0건 |
| S3 타임아웃 | 복귀·잠금 누락 탐지 | 200/200 · 지연 중앙 278.14 ms (63.387~510.167, S3 5,000 ms + idle 50~500 ms + 응답) · 대조 0/200 (보호 DID 0x33 · Seed 0x7E) |
| NRC 오분류 | 탐침 12종(0x11·0x12·0x13·0x31·0x7E·0x7F) | 200/200 · 지연 24.905 ms (14.765~33.4) · 첫 불일치 탐침 2(`session_len_error` 기대 0x13 → 수신 0x12) · 대조 12/12 통과 |
| 보안 접근 | 보호 DID · 실패 잠금 | `protected_did_bypass` 200/200 12.18 ms (7.547~17.481) · `security_lockout_missing` 200/200 87.403 ms (70.601~104.962) · 대조 0/200 |
| DTC 디바운스 | 채터링 · 조기/지연 확정 · Healed | 채터링 오확정 8표본 → 200/200 907.57 ms (902.208~912.191) · 조기 Confirmed 5표본 57.12 ms (52.244~62.182) · 지연 Confirmed 6표본 미진입 84.41 ms (75.375~93.498) · Healed 정지 131.404 ms (118.884~142.938) · Healed 조기 1표본 77.077 ms (72.25~82.184) · 대조 모두 0/200 |
| ClearDTC 조건 | 주행 · 고장 지속 · 조건 충족 거부 | 200/200 씩 · 6.684 / 7.127 / 7.518 ms (2.2~12.2) · 대조 0x22 + 기록 유지 또는 0x54 + 기록 0건 |
| 응답 시간·프레임 | P2 · 0x78 누락 · P2* · N_Cr · 응답 유실 | 200/200 씩 · 50.0 / 50.0 / 5006.81 (5003.235~5010.176) / 1007.157 (1002.503~1012.436) / 50.0 ms · 대조 모두 정상 응답 |
| 게이트 | `gate_uds02.py` 90개 검사 | **90/90 PASS** (isotp 9 · protocol 14 · normal 10 · scenario 34 · control 17 · contract 5 · replay 1) · 단위 테스트 75개 |

핵심 교훈: ① **탐지 사유가 먼저 갈린다** — "응답 없음" 하나도 P2 50 ms(응답 지연 · 0x78 누락 · 응답 유실), 0x78 뒤 P2* 5,000 ms, FF 뒤 N_Cr 1,000 ms 로 문이 셋이다. 0x78(ResponsePending)을 보내면 60~95 ms 느린 서비스도 정상이고(빠른 응답 최대 17.484 ms < P2), 0x78 을 빠뜨리면 같은 지연이 P2 위반이 된다. ② **디바운스 문턱은 선형이 아니다** — 실패 2·정상 1 채터링 90표본은 Failed(3 연속)에조차 못 가고, 3표본 Failed(0x27) → 6표본 Confirmed(0xAF) → 정상 3표본 Healed(0x28)다. 정상 표본에서 실패 카운터를 리셋하지 않는 결함은 8표본 만에 Confirmed 되고 907.57 ms 뒤 관측된다. ③ **보안은 세션 수명과 묶여 있다** — S3 5,000 ms 를 넘기면 Extended 복귀와 보안 해제가 같이 일어나 보호 DID 가 다시 NRC 0x33 이 된다. 이 복귀를 빠뜨리면 잠금 해제된 보정 서명이 그대로 읽힌다. ④ **Clear 는 조건이 둘이다** — 차속 0 km/h 와 고장 지속 아님(testFailed 0). 하나라도 어기면 NRC 0x22 이고 둘 다 맞으면 0x54 뒤 기록 0건이다. 한계: 실제 차량·ECU·게이트웨이·진단기·HIL 측정이 아니고 ISO 14229-1·ISO 15765-2 전 규격 인증도 아니다(서비스 부분집합 0x10·0x14·0x19·0x22·0x27·0x3E · 단순화한 DTC 상태 규칙 · 공개 모의 Seed/Key · 응답 지연 분포 합성). CAN FD·24비트 DID·NRC 우선순위 규칙 전체·AUTOSAR Dem/DCM 스택 실측은 범위 밖이다. 다음 편 후보: UDS 0x19 0x04 스냅샷 기록과 0x2E WriteDataByIdentifier 조건부 쓰기, ISO-TP 블록 크기(BS>0) 흐름 제어와 WAIT 프레임, ClearDTC 뒤 재발생 cycle 규칙.

## 55. 가상 AUTOSAR E2E Profile 1·2·5 종단간 보호 검증과 결함 주입 (차량 SW QA #3)

```bash
python3 experiments/vehicle_sw/e2e_protection/e2e_sim.py \
    --json reports/vehicle-sw-e2e03/run.json   # ~5.1 s
python3 experiments/vehicle_sw/e2e_protection/gate_e2e03.py \
    --from-json reports/vehicle-sw-e2e03/run.json \
    --gate-json reports/vehicle-sw-e2e03/gate.json \
    --txt reports/vehicle-sw-e2e03/gate-run.txt   # 115/115 PASS (codec 12 · protocol 19 · normal 9 · scenario 66 · contract 8 · replay 1)
python3 -m pytest tests/unit/test_e2e_protection.py -q                # 69 passed
```

차량 SW QA 시리즈의 세 번째 실험이다. 실제 차량·ECU·CANoe·상용 AUTOSAR E2E 스택·ISO 26262 기능안전 인증 없이 표준 라이브러리만으로 E2E(End-to-End) 보호 필드(DataID · Alive/Sequence Counter · CRC-8/SAE-J1850 · CRC-16/CCITT-FALSE)와 수신 상태기(OK · REPEATED · WRONG_SEQUENCE · ERROR · INITIAL · OK_SOME_LOST)를 만들고, 고정 시드(SplitMix64 · 20261227+)로 결함 14종을 주입해 수신 상태가 얼마나 정확히 잡아내는지 쟀다. 정상 시퀀스는 P01·P02·P05 각 200회 × 400프레임, 결함 시나리오는 14종 × 200회 + 같은 시드 정상 대조 200회다. 프로파일은 P01(데이터 8바이트 · DataID 0x0012 하위 니블 4비트 · 카운터 4비트 mod 16 · CRC-8 · 10바이트 · MaxDeltaCounter 1) · P02(12바이트 · DataID 0x1234 16비트 · 카운터 8비트 mod 64 · CRC-8 · 14바이트 · MaxDeltaCounter 3 · WindowSize 10 · MaxNoNewOrRepeatedData 15) · P05(16바이트 · DataID 0x2234 · 카운터 8비트 mod 256 · CRC-16/CCITT-FALSE · 19바이트 · MaxDeltaCounter 1 · Offset 2)이고, SyncCounterInit 은 0 이다.

| 시나리오 | 프로파일 | 결함 주입 | 탐지 | 지연 중앙 ms (min~max) | 대조 오탐 |
|---|---|---|---|---|---|
| single_bit_flip | P01 | 데이터 1비트 반전 | 200/200 | 0.273 (0.002~0.497) | 0/200 |
| burst_bit_flip | P02 | 연속 5프레임 1~2비트 반전 | 200/200 | 0.271 (0.001~10.424) | 0/200 |
| counter_skip | P01 | 카운터 +2 건너뜀(delta 2 > 1) | 200/200 | 0.25 (0.002~0.5) | 0/200 |
| counter_stuck | P01 | 카운터 20프레임 동결 | 200/200 | 0.22 (0.0~0.5) | 0/200 |
| repeated_frame | P05 | 직전 프레임 재전송 | 200/200 | 0.261 (0.0~0.496) | 0/200 |
| delayed_out_of_order | P05 | frame 6 을 95 ms 로 지연 | 200/200 | 10.255 (10.001~10.492) | 0/200 |
| dataid_mismatch | P02 | 틀린 DataID 0x1235 로 CRC | 200/200 | 0.255 (0.001~0.499) | 0/200 |
| silent_loss_beyond_window | P02 | 13프레임 무음 손실 → delta 14 | 200/200 | 130.244 (130.003~130.498) | 0/200 |
| sync_recovery_failure | P02 | 재시작 뒤 SyncCounterInit 재동기 누락 | 200/200 | 0.248 (0.001~0.499) | 0/200 |
| spoofed_crc_wrong_dataid | P05 | DataID 0x9999 로 CRC 재계산 | 200/200 | 0.263 (0.005~0.499) | 0/200 |
| partial_burst_loss | P02 | 2프레임 손실 → delta 3 OK_SOME_LOST | 200/200 | 20.266 (20.0~20.5) | 0/200 |
| no_new_data_timeout | P02 | 카운터 20프레임 정지 | 200/200 | 0.209 (0.0~0.496) | 0/200 |
| dataid_low_nibble_collision | P01 | DataID 0x0012→0x0042(하위 니블 동일) | 0/200 | 검출 없음(한계) | 0/200 |
| crc_check_skipped | P05 | 수신기 CRC 검사 누락 + 1비트 반전 | 0/200 | 검출 없음(한계) | 0/200 |

`e2e_profiles.py` 는 CRC-8/SAE-J1850(poly 0x1D · init 0xFF · xorout 0xFF · `123456789` → 0x4B)과 CRC-16/CCITT-FALSE(poly 0x1021 · init 0xFFFF · `123456789` → 0x29B1), 프레임 보호 `protect`·파싱 `parse`, 수신 상태기 `E2eReceiver` 를 제공한다. 프레임 벡터는 P01 `050001020304050607BB` · P02 `07000102030405060708090A0B0F` · P05 `09000102030405060708090A0B0C0D0E0F499E` 이다. 수신 상태는 INITIAL → 동기(카운터 == SyncCounterInit 또는 delta ≤ MaxDeltaCounter) OK, delta 1 OK, delta 0 REPEATED, delta > MaxDeltaCounter WRONG_SEQUENCE(받은 카운터로 재동기), CRC·길이 오류 ERROR, P02 1 < delta ≤ MaxDeltaCounter OK_SOME_LOST, P02 MaxNoNewOrRepeatedData 15 초과 ERROR 로 판정한다. 수신기 결함 스위치 `skip_crc_check`·`skip_resync` 2종이 있다. `e2e_sim.py` 는 도착 지터 0~0.5 ms·프레임 주기 10 ms·무작위 데이터로 정상·결함 스트림을 만들고 상태 기록에서 첫 이상(REPEATED · WRONG_SEQUENCE · ERROR · OK_SOME_LOST)까지의 지연을 잰다.

| 갈래 | 무엇을 쟀나 | 실측 (2026-12-25, Linux x86_64 · 4 vCPU · CPython 3.12.16 · 고정 시드 20261227 · 합성 시뮬레이션) |
|---|---|---|
| 정상 시퀀스 | 오탐률 · 프레임 | P01 · P02 · P05 각 200회 × 400프레임 = 600회 · **0/600 (0.0 %)** · Wilson 95 % 상한 **0.6362 %** · 240,000프레임 전부 OK · CRC 통과 100 % · 카운터 랩 6,200회(P01 4,800 · P02 1,200 · P05 200) · OK 최대 delta 1 |
| 비트 반전 | 단일 · 연속 5프레임 | single_bit_flip 200/200 0.273 ms (0.002~0.497) ERROR/crc_mismatch · burst_bit_flip 200/200 0.271 ms (0.001~10.424) ERROR/crc_mismatch — 같은 비트에 겹친 2비트가 상쇄되면 다음 프레임에서 검출 |
| 카운터 이상 | 건너뜀 · 동결 · 재전송 | counter_skip 200/200 0.25 ms WRONG_SEQUENCE/counter_delta · counter_stuck 200/200 0.22 ms REPEATED/counter_repeated · repeated_frame 200/200 0.261 ms REPEATED/counter_repeated |
| 순서·지연 | 지연 도착 · 무음 손실 | delayed_out_of_order 200/200 10.255 ms (10.001~10.492) — 먼저 온 frame 7 의 delta 2 · silent_loss_beyond_window 200/200 130.244 ms (130.003~130.498) WRONG_SEQUENCE/counter_delta_beyond_window · partial_burst_loss 200/200 20.266 ms (20.0~20.5) OK_SOME_LOST/some_lost |
| DataID·위조 | 불일치 · 위조 CRC · 재동기 · 새 데이터 초과 | dataid_mismatch 200/200 0.255 ms ERROR/crc_mismatch · spoofed_crc_wrong_dataid 200/200 0.263 ms ERROR/crc_mismatch · sync_recovery_failure 200/200 0.248 ms WRONG_SEQUENCE/counter_delta_beyond_window · no_new_data_timeout 200/200 0.209 ms REPEATED/counter_repeated + 150.226 ms (frame 25) ERROR/max_no_new_or_repeated_exceeded |
| 의도된 한계 | 상태만 보는 검증기의 미탐 | dataid_low_nibble_collision(P01 0x0012→0x0042) **0/200** · crc_check_skipped(skip_crc_check) **0/200** — 수신 상태는 전부 OK |
| 합계 · 게이트 | 검출 대상 · 대조 · 계약 | 검출 대상 12종 × 200회 = **2,400/2,400 (100.0 %)** · 같은 시드 대조 오탐 **0/2,800** · **115/115 PASS** (codec 12 · protocol 19 · normal 9 · scenario 66 · contract 8 · replay 1) · 단위 테스트 69개 |

핵심 교훈: ① **탐지 사유가 먼저 갈린다** — 같은 카운터 이상도 delta 0 은 REPEATED(리플레이·동결), delta > MaxDeltaCounter 는 WRONG_SEQUENCE(건너뜀·순서 뒤바뀜·무음 손실), P02 1 < delta ≤ MaxDeltaCounter 는 OK_SOME_LOST 다. ② **DataID 가 CRC 에 들어가는 비트 수가 한계를 정한다** — P01 은 하위 니블 4비트만 CRC 에 넣어 0x0012→0x0042 를 못 잡고(0/200), P02·P05 는 16비트 전체를 덮는다. 위조 프레임이 DataID 0x9999 로 CRC 를 다시 계산해도 수신 기대 DataID 와 어긋나 ERROR 다. ③ **무음 손실은 다음 프레임이 온 뒤에야 보인다** — 13프레임 손실은 130.244 ms 에 WRONG_SEQUENCE, 2프레임 손실은 20.266 ms 에 OK_SOME_LOST, 지연 도착은 먼저 온 frame 7 의 delta 2 로 10.255 ms 에 잡힌다. ④ **상태 스트림으로는 CRC 검사 누락 결함을 못 본다** — 수신기가 CRC 를 건너뛰면 1비트 반전 프레임이 OK 로 통과한다(0/200). 한계: 실제 차량·ECU·게이트웨이·상용 AUTOSAR E2E 스택 실측이 아니고 ISO 26262·AUTOSAR 적합성 인증도 아니다 — AUTOSAR E2E Profile 1·2·5 의 파라미터·상태 이름을 빌린 학습용 단순화 모델이며 카운터 mod(16·64·256)·WRONG_SEQUENCE 뒤 재동기·OK_SOME_LOST·MaxNoNewOrRepeatedData·Offset 규칙은 명세 원문과 다를 수 있다. CRC 검출 능력은 단일 비트·8비트 버스트·16바이트 전 바이트 변화에 대해서만 확인했다. 다음 편 후보: E2E Profile 4·7(CRC-32) 비교, 다중 프레임 페이로드(>8바이트) 분할 시 DataID·카운터 배치, 게이트웨이 전달(Offset·변환)에서 동시 2결함 우선순위.

## 56. 가상 차량 OTA/부트로더 A/B 슬롯·안티롤백·전원 차단 복구 검증과 결함 주입 (차량 SW QA #4)

```bash
python3 experiments/vehicle_sw/ota_rollback/ota_sim.py \
    --json reports/vehicle-sw-ota04/run.json   # ~13.4 s
python3 experiments/vehicle_sw/ota_rollback/gate_ota04.py \
    --from-json reports/vehicle-sw-ota04/run.json \
    --gate-json reports/vehicle-sw-ota04/gate.json \
    --txt reports/vehicle-sw-ota04/gate-run.txt   # 106/106 PASS (codec 21 · protocol 20 · normal 7 · scenario 48 · contract 9 · replay 1)
python3 -m pytest tests/unit/test_ota_rollback.py -q                # 93 passed
```

차량 SW QA 시리즈의 네 번째 실험이다. 실제 차량·ECU·하드웨어 HSM·상용 부트로더·ISO 24089 인증 없이 표준 라이브러리만으로 OTA 이미지(헤더 48바이트 + 모의 HMAC-SHA256 서명 32바이트 + 페이로드 16,384바이트 = 16,464바이트·4,096바이트 5청크), A/B 슬롯 플래시, 메타데이터 2뱅크(CRC-32 + JSON, 레코드 361바이트), 부트로더 상태기(BOOT_OK · TRIAL_BOOT · COMMITTED · ROLLED_BACK · SAFE_RECOVERY)를 만들고, 고정 시드(SplitMix64 · 20261228+)로 정상 시퀀스 3갈래 × 200회와 결함 12종 × 200회 + 같은 시드 정상 대조 200회/종을 돌렸다. 서명 키는 공개된 모의 테스트 키(26바이트)이고 가상 시계 상수(메타 로드 3 · 쓰기 8 · 재읽기 3 · 지우기 15 · 청크 쓰기 20 · 검증 12 · 부팅 250 · 건강 검사 100 · 워치독 300 · 재부팅 100 · 동작 지터 0~1 ms)는 합성 값이다.

| 시나리오 | 결함 주입 | 탐지 | 복구 | 지연 중앙 ms (min~max) | 최종 상태 | 대조 오탐 |
|---|---|---|---|---|---|---|
| download_truncation | 헤더 뒤 임의 위치에서 잘림 | 200/200 | 200/200 | 12.475 (12.009~12.998) | A:v1 | 0/200 |
| image_hash_tamper | 페이로드 1비트 변조 | 200/200 | 200/200 | 12.532 (12.005~12.997) | A:v1 | 0/200 |
| bad_signature | 서명 1비트 변조 | 200/200 | 200/200 | 12.494 (12.001~12.995) | A:v1 | 0/200 |
| anti_rollback_downgrade | v2 커밋 뒤 구버전 v1(sec 1) | 200/200 | 200/200 | 12.482 (12.002~12.984) | B:v2 | 0/200 |
| incompatible_hw_id | HW02용 이미지 | 200/200 | 200/200 | 12.506 (12.002~12.995) | A:v1 | 0/200 |
| metadata_crc_corruption | 활성 메타데이터 뱅크 1비트 | 200/200 | 200/200 | 104.031 (103.077~104.922) | B:v2 | 0/200 |
| power_loss_mid_write | 스테이징 1~4청크 뒤 차단 | 200/200 | 200/200 | 119.554 (118.283~120.699) | B:v2 | 0/200 |
| power_loss_before_boot_commit | 커밋 직전 차단 2회 | 200/200 | 200/200 | 579.861 (577.944~582.185) | A:v1 | 0/200 |
| watchdog_boot_loop_auto_rollback | 건강 검사 2회 실패 | 200/200 | 200/200 | 1281.5 (1278.861~1284.071) | A:v1 | 0/200 |
| slot_swap_stuck | 커밋 쓰기 유실 | 200/200 | 200/200 | 11.974 (11.072~12.935) | B:v2 | 0/200 |
| double_fault_both_slots_unbootable | 양 슬롯 비트 로트 | 200/200 | **0/200** | 137.544 (136.195~138.905) | SAFE_RECOVERY | 0/200 |
| torn_metadata_write | 커밋 쓰기 중 찢김 | 200/200 | 200/200 | 12.043 (11.074~12.868) | B:v2 | 0/200 |

`bootloader.py` 는 이미지 형식(magic `OTA4` · hw_id `HW01` · image_version · security_version · payload_len · payload_sha256 32바이트 · HMAC-SHA256 서명 32바이트)과 검증 순서(길이·매직 → payload_len → HW ID → 안티롤백 → 페이로드 해시 → 서명), `MetadataStore`(두 뱅크를 번갈아 쓰고 CRC-32 가 맞는 레코드 중 seq 최대를 고름 — 최신 뱅크가 깨지면 한 번의 쓰기 이전 상태인 백업 뱅크로 폴백), `BootloaderDevice`(부팅 한 번 = 메타데이터 로드 → 끊긴 스테이징 정리 → 후보 검증 → 시험 부팅·커밋·롤백·SAFE_RECOVERY, `ota_stage` 검증 → 비활성 슬롯 지우기·쓰기 → 재읽기 검증 → pending 기록)를 제공한다. `MAX_TRIAL_BOOTS = 2` — 워치독 만료와 커밋 직전 전원 차단을 같은 실패로 세고, 두 번 넘기면 세 번째 부팅에서 pending 슬롯을 `INVALID` 로 바꾸고 활성 슬롯으로 롤백한다. 커밋 뒤 재읽기에서 활성 슬롯이 그대로면 `commit_not_persisted`(슬롯 스와프 미반영)다. `ota_sim.py` 는 정상 시퀀스 3갈래(normal_update_commit — v2→v3 슬롯 교대 2연속 커밋, normal_rollback_watchdog — 건강 검사 실패 → 워치독 2회 → `trial_exhausted` 롤백, normal_idle_boot)와 결함 12종, 같은 시드 정상 대조를 돌린다.

| 갈래 | 무엇을 쟀나 | 실측 (2026-12-25, Linux x86_64 · 4 vCPU · CPython 3.12.16 · 고정 시드 20261228 · 합성 시뮬레이션) |
|---|---|---|
| 정상 시퀀스 3갈래 | 오탐률 · 커밋·롤백 | normal_update_commit 200회(커밋 400회, A→B→A · 안티롤백 1→2→3) · normal_rollback_watchdog 200회(워치독 2회 → A:v1 · B INVALID · 안티롤백 1 유지) · normal_idle_boot 200회 = **0/600 (0.0 %)** · Wilson 95 % 상한 **0.6362 %** |
| 검증 거부 5종 | 잘림 · 해시 · 서명 · 안티롤백 · HW ID | download_truncation 200/200 12.475 ms · image_hash_tamper 200/200 12.532 ms · bad_signature 200/200 12.494 ms · anti_rollback_downgrade 200/200 12.482 ms · incompatible_hw_id 200/200 12.506 ms — 전부 A:v1(안티롤백은 B:v2) 유지 · 대조 오탐 0/200씩 |
| 메타데이터 | 손상 · 찢긴 쓰기 | metadata_crc_corruption 200/200 104.031 ms (103.077~104.922) · torn_metadata_write 200/200 12.043 ms (11.074~12.868, `metadata_crc_fallback` 2회) — 백업 뱅크 폴백 → 재시험 1회 → 재커밋 B:v2 |
| 전원 차단 | 스테이징 중 · 커밋 직전 2회 | power_loss_mid_write 200/200 119.554 ms (118.283~120.699) — 끊긴 B 정리(`dirty_staging_erased`) → 재시도 커밋 B:v2 · power_loss_before_boot_commit 200/200 579.861 ms (577.944~582.185) — 시험 한도 소진(`trial_exhausted`) → A:v1 롤백 |
| 부팅 루프 · 커밋 미반영 | 워치독 · 슬롯 스와프 | watchdog_boot_loop_auto_rollback 200/200 1281.5 ms (1278.861~1284.071) — 부팅 3회 · trial_exhausted → A:v1 · slot_swap_stuck 200/200 11.974 ms (11.072~12.935) — `commit_not_persisted` → 2번째 시험에서 커밋 B:v2 |
| 의도된 한계 | 이중 고장(양 슬롯 비트 로트) | double_fault_both_slots_unbootable — 탐지 200/200 (`hash_mismatch` 2회 → `both_slots_invalid`) · SAFE_RECOVERY 200/200 · **자동 복구 0/200** |
| 합계 · 게이트 | 탐지 · 복구 · 대조 · 계약 | 탐지 12종 × 200회 = **2,400/2,400 (100.0 %)** · 자동 복구 대상 11종 = **2,200/2,200 (100.0 %)** · 전체 복구 2,200/2,400 = 91.6667 % · 같은 시드 대조 오탐 **0/2,400** · **106/106 PASS** (codec 21 · protocol 20 · normal 7 · scenario 48 · contract 9 · replay 1) · 단위 테스트 93개 |

핵심 교훈: ① **탐지 시점이 단계마다 다르다** — 검증 거부 5종은 OTA 검증에서 바로(약 12.5 ms), 메타데이터 손상은 재부팅 뒤 로드(약 104 ms), 스테이징 중 전원 차단은 다음 부팅의 더러운 슬롯 정리(약 120 ms), 시험 한도·워치독 롤백은 3번째 부팅(약 580~1,282 ms)에서 난다. ② **백업 뱅크는 한 번의 쓰기 이전 상태다** — 커밋 직후 최신 뱅크가 깨지면 직전 상태(시험 1회 완료)로 돌아가 새 슬롯을 한 번 더 시험 부팅해 재커밋한다. ③ **전원 차단도 시험 실패로 센다** — 커밋 직전 전원이 두 번 끊기면 세 번째 부팅에서 `trial_exhausted` 로 구 슬롯 v1 이 부팅하고, 커밋 쓰기 한 번 유실은 2번째 시험에서 커밋에 성공한다(`dropped_commit_write_recovery`). ④ **안티롤백은 롤백의 반대편에 있다** — 커밋 전에는 구 슬롯으로 롤백할 수 있지만 커밋으로 `anti_rollback_version` 이 오른 뒤에는 구 슬롯 v1 이 `anti_rollback` 으로 거부된다 — 커밋 뒤 활성 슬롯이 손상되면 폴백 없이 SAFE_RECOVERY(`anti_rollback_blocks_old_slot_at_boot`). ⑤ **자동 복구의 끝은 SAFE_RECOVERY다** — 양 슬롯 검증 실패는 탐지 200/200 이지만 자동 복구 0/200 이고, 게이트가 탐지와 복구를 따로 고정한다. 한계: 실제 차량·ECU·게이트웨이·플래시·하드웨어 HSM·상용 부트로더 실측이 아니고 ISO 24089·UNECE R156 인증도 아니다 — 서명은 HMAC-SHA256 공개 모의 테스트 키라 ECDSA/RSA·키 보관·키 회전·인증서 사슬·보안 부팅 체인은 모델링하지 않았고, 가상 시계 상수·동작 지터 0~1 ms·16 KB 합성 페이로드·4,096바이트 5청크는 모의 값이다. 메타데이터는 2뱅크 직전 상태 폴백만 구현했다(이중 쓰기·저널링·타임스탬프 단조성 없음). 커밋 뒤 안티롤백이 구 슬롯 폴백을 막는 것은 이 모델의 설계이며 실제 OEM 정책은 다를 수 있다. 다음 편 후보: secure boot 체인(부트로더→앱 이미지 단계별 검증)과 키 ID·키 회전, 커밋 직후 두 뱅크 동시 쓰기(저널) 방식 비교, 배터리 저전압·플래시 쓰기 중 읽기 방해(전류 강하) 주입.

## 57. 가상 차량 이더넷 SOME/IP & SOME/IP-SD 프레이밍·구독·타임아웃 검증과 결함 주입 (차량 SW QA #5)

```bash
python3 experiments/vehicle_sw/someip_sd/someip_sim.py \
    --json reports/vehicle-sw-someip05/run.json   # ~1.6 s
python3 experiments/vehicle_sw/someip_sd/gate_someip05.py \
    --from-json reports/vehicle-sw-someip05/run.json \
    --gate-json reports/vehicle-sw-someip05/gate.json \
    --txt reports/vehicle-sw-someip05/gate-run.txt   # 176/176 PASS (codec 22 · protocol 30 · normal 6 · scenario 107 · contract 10 · replay 1)
python3 -m pytest tests/unit/test_someip_sd.py -q                # 147 passed
```

차량 SW QA 시리즈의 다섯 번째 실험이다. 실제 차량·ECU·이더넷/TSN 스택·vsomeip·AUTOSAR 스택 실측 없이 표준 라이브러리만으로 SOME/IP 16바이트 헤더(Message ID · Length · Request ID · Protocol Version 0x01 · Interface Version 0x01 · Message Type REQUEST 0x00/REQUEST_NO_RETURN 0x01/NOTIFICATION 0x02/RESPONSE 0x80/ERROR 0x81 · Return Code E_OK 0x00~E_WRONG_MESSAGE_TYPE 0x0A), SOME/IP-SD 페이로드(플래그 재부팅 0x80·유니캐스트 0x40·명시적 초기 0x20 + 16바이트 엔트리 + IPv4 엔드포인트 옵션 12바이트 Length 0x0009·Type 0x04)를 만들고, 가상 서버(OfferService · SubscribeAck · 메서드 응답 · 이벤트 통지)와 클라이언트(FindService · SubscribeEventgroup · Request · 통지 판정)를 이벤트 시계 위에서 돌렸다. 고정 시드(SplitMix64 · 20261229+)로 정상 시퀀스 3갈래 × 200회와 결함 14종 × 200회 + 같은 시드 정상 대조 200회/종, 의도된 한계 1종 × 200회다. 합성 서비스는 Service 0x1234 · Instance 0x0001 · Major 1 · Eventgroup 0x1001 · Method 0x0001 · Event 0x8001 · Client 0x0010 · 서버 192.168.0.10:30501 · 클라이언트 192.168.0.20:30502 · SD 30490/UDP 이고 가상 시계 상수(Offer TTL 3,000 · 주기 1,000 · 유예 50 · Ack 타임아웃 100 · 메서드 타임아웃 50 · 통지 첫 20·주기 100 · 이벤트 타임아웃 450 · 구독 지연 2 · 요청 지연 3 · 복구 지연 25 · 전달 지연 1~2 · 재부팅 700 · 재부팅 Offer 10 ms)는 합성 값이다.

| 시나리오 | 결함 주입 | 탐지 | 복구 | 지연 중앙 ms (min~max) | 대조 오탐 |
|---|---|---|---|---|---|
| offer_ttl_expired | 주기 Offer 갱신 3회 누락 → TTL 3초 만료 | 200/200 | 200/200 | 2058.006 (2057.07~2058.965) | 0/200 |
| subscribe_ack_timeout | 첫 SubscribeAck 유실 | 200/200 | 200/200 | 98.477 (98.007~98.995) | 0/200 |
| subscribe_nack_rejected | 첫 Ack TTL=0 (NACK) | 200/200 | 200/200 | 1.54 (1.011~1.994) | 0/200 |
| method_response_timeout | 첫 요청 응답 유실 | 200/200 | 200/200 | 48.513 (48.004~48.999) | 0/200 |
| session_id_jump_or_dup | 응답 세션 +3 점프(98) 또는 1번 세션 중복(102) | 200/200 | 200/200 | 1.496 (1.006~1.996) | 0/200 |
| protocol_version_mismatch | 응답 Protocol Version 0x02 | 200/200 | 200/200 | 1.583 (1.005~1.999) | 0/200 |
| interface_version_mismatch | 응답 Interface Version 0x02 | 200/200 | 200/200 | 1.45 (1.0~1.998) | 0/200 |
| invalid_return_code | 응답 반환 코드 0x7F(미정의) | 200/200 | 200/200 | 1.484 (1.002~1.997) | 0/200 |
| length_field_mismatch | 응답 Length 필드 +4 | 200/200 | 200/200 | 1.449 (1.008~1.999) | 0/200 |
| event_burst_drop | 통지 3개(45회)·4~7개(155회) 연속 유실 | 200/200 | 200/200 | 351.291 (301.006~352.0) | 0/200 |
| client_id_spoof | 응답 Client ID 0x0010→0x0099 | 200/200 | 200/200 | 1.442 (1.001~1.995) | 0/200 |
| reboot_flag_reset_missed | 재부팅 Offer 유실 → SD 세션 2→2 | 200/200 | 200/200 | 291.507 (291.011~291.994) | 0/200 |
| malformed_sd_option_overrun | SD 옵션 Length 0x0009→0x000A | 200/200 | 200/200 | 1.524 (1.002~1.998) | 0/200 |
| wrong_message_type | 응답 Message Type 0x80→0x00 | 200/200 | 200/200 | 1.551 (1.009~1.997) | 0/200 |
| source_endpoint_spoof_unseen | 다른 출발지에서 보낸 위조 응답(헤더·세션 유효) | **0/200** | 0/200 | 검출 없음(한계) | 0/200 |

`someip.py` 는 `SomeIpMessage`(헤더 16바이트 + payload, Length = 8 + payload 길이)와 `decode_someip`(16바이트 미만 `truncated`, Length 가 실제 길이 - 8 과 다르면 `length_field_mismatch`), `SdEntry`(16바이트 — 서비스 엔트리 12~15바이트 Minor Version, 이벤트그룹 엔트리 12 예약·13 I-flag 0x80+Counter 하위 4비트·14~15 Eventgroup ID, TTL 24비트 오프셋 9~11), `SdOption`(IPv4 엔드포인트 12바이트: Length 0x0009 + Type 0x04 + Reserved + IPv4 + Reserved + L4 0x11 UDP/0x06 TCP + Port), `SdPayload`·`build_sd_datagram`, 클라이언트 상태기 `SdClient` 를 제공한다. 헤더 벡터: REQUEST `123400010000000C0010000101010000DEADBEEF` · RESPONSE `123400010000000C0010000101018000DEADBEEF` · Offer 엔트리 `01000001123400010100000300000000` · Subscribe 엔트리 `06000000123400010100000500031001` · Ack 엔트리 `07000000123400010100000300811001` · 옵션 `00090400C0A801640011771A` · Offer SD 데이터그램 56바이트(Length 48) `FFFF81000000003000000001010102000000000000000010010000011234000101000003000000000000000C00090400C0A8000A00117725` · Find 44바이트 · Subscribe 56바이트. 클라이언트 응답 판정 순서는 프레이밍 → 메시지 타입 → Client ID → Session ID → Protocol/Interface Version → 반환 코드 → 수락이고, 거부하면 대기 요청을 폐기하고 25 ms 뒤 새 세션으로 재요청한다. 통지는 세션·payload seq 점프 → `event_sequence_gap`, 450 ms 무통지 → `event_timeout`(다음 통지에서 재동기), seq 되돌아감 → `session_id_duplicate`, 세션 되돌아감 → `reboot_flag_reset_missed`, SD 세션이 직전 값 이하로 돌아가면 `reboot_flag_reset_missed`, SD 옵션 경계 초과는 `sd_length_mismatch` 다. `someip_sim.py` 의 `_Sim` 은 이벤트 시계(heap) 위에서 가상 서버 1대(주기 Offer 1,000 ms·TTL 3초, Ack·응답·100 ms 통지, 700 ms 재부팅 시 재부팅 플래그 Offer 1회)와 클라이언트 1대를 돌린다.

| 갈래 | 무엇을 쟀나 | 실측 (2026-12-25, Linux x86_64 · 4 vCPU · CPython 3.12.16 · 고정 시드 20261229 · 합성 시뮬레이션) |
|---|---|---|
| 정상 시퀀스 3갈래 | 오탐률 · 관측 | normal_find_subscribe_flow(Find→Offer→Subscribe→Ack→요청 2회→통지 9회) · normal_periodic_offer_renewal(Offer 2회 갱신 · 통지 12회) · normal_server_reboot_with_flag(재부팅 1·재구독 2째·Offer 3·통지 13회) = **0/600 (0.0 %, Wilson 95 % 상한 0.6362 %)** · 통지 9~13개(중앙 12) |
| 응답·프레이밍 결함 8종 | 버전·타입·클라이언트·세션·반환 코드·길이 | protocol 200/200 1.583 ms · interface 200/200 1.45 ms · invalid_return_code 200/200 1.484 ms · length 200/200 1.449 ms · client_id_spoof 200/200 1.442 ms · wrong_message_type 200/200 1.551 ms · session 점프 98회(1.54 ms)·중복 102회(1.449 ms) — 전부 1~2 ms · 대조 오탐 0/200씩 |
| 구독·요청 타이머 | Ack 100 ms · 메서드 50 ms · TTL 3초 | subscribe_ack_timeout 200/200 98.477 ms (98.007~98.995) · subscribe_nack_rejected 200/200 1.54 ms (1.011~1.994) · method_response_timeout 200/200 48.513 ms (48.004~48.999) · offer_ttl_expired 200/200 2058.006 ms (2057.07~2058.965) — FindService 재발견·재구독 후 프로브·통지 재개로 복구 |
| 통지 유실 | 3개 점프 · 4개 이상 타임아웃 | event_burst_drop 200/200 복구 200/200 · `event_sequence_gap` 45회 중앙 301.547 ms (301.006~301.982) · `event_timeout` 155회 중앙 351.48 ms (351.004~352.0) |
| 재부팅·SD 프레이밍 | 플래그 누락 · 옵션 경계 초과 | reboot_flag_reset_missed 200/200 복구 200/200 291.507 ms (291.011~291.994) — SD 세션 2→2 · malformed_sd_option_overrun 200/200 1.524 ms (1.002~1.998) `sd_length_mismatch` → Find 재요청 |
| 의도된 한계 | 출발지 엔드포인트 위조 | source_endpoint_spoof_unseen — 헤더·세션·버전이 유효한 위조 응답을 정상으로 수락, 탐지 **0/200** |
| 합계 · 게이트 | 탐지 · 복구 · 대조 · 계약 | 탐지 14종 × 200회 = **2,800/2,800 (100.0 %)** · 복구 **2,800/2,800 (100.0 %)** · 한계 1종 0/200 · 같은 시드 대조 오탐 **0/3,000** · **176/176 PASS** (codec 22 · protocol 30 · normal 6 · scenario 107 · contract 10 · replay 1) · 단위 테스트 147개 |

핵심 교훈: ① **프레이밍 문이 먼저다** — Length 필드가 실제 길이와 어긋나면 헤더조차 해석하지 않고(약 1.4 ms), 그 뒤 메시지 타입 → Client ID → Session ID → Protocol/Interface Version → 반환 코드 순으로 판정해 응답 결함 8종 모두 1~2 ms 안에 다른 사유를 남긴다. ② **타이머는 종류마다 문이 다르다** — 같은 "응답 없음"도 Ack 100 ms(98.5 ms)·메서드 50 ms(48.5 ms)·Offer TTL 3초+유예 50 ms(2,058 ms)·이벤트 450 ms(351.5 ms)로 네 개의 문이다. ③ **재부팅 플래그는 세션 되돌아감으로만 드러난다** — 플래그를 못 보면 다음 SD 메시지의 세션(2 ≤ 직전 2)에서 누락을 알고, 플래그를 정상으로 받으면 신호 없이 조용히 재구독한다. ④ **이벤트 유실은 점프와 타임아웃 둘로 나뉜다** — 3개 유실은 다음 통지에서(약 301.5 ms), 4개 이상은 450 ms 타임아웃이 먼저 울린다(약 351.5 ms). ⑤ **출발지 위조는 이 모델이 못 본다** — 헤더·세션·반환 코드가 유효하면 다른 엔드포인트에서 온 응답도 정상 응답이고(0/200), 게이트는 이 한계를 탐지 14종 100 % 와 따로 고정한다. 한계: 실제 차량·ECU·게이트웨이·이더넷/TSN 스택·vsomeip·AUTOSAR SOME/IP-SD 스택 실측이 아니고 AUTOSAR 적합성 인증도 아니다 — SD 는 Find/Offer/Subscribe/Ack 와 IPv4 엔드포인트 옵션만 모델링했고 TCP·IPv6·멀티캐스트 옵션·엔트리 정렬·2차 옵션 런·StopSubscribeEventgroup·TTL 갱신 구독·Initial Data Requested 동작은 다루지 않았다. TP SOME/IP·소켓·MTU·단편화·재정렬은 모델링하지 않았고 전달 지연은 1~2 ms 합성 값이다. 재부팅 플래그는 재부팅 뒤 첫 SD 메시지 한 번에만 세우며, UDP 중복·재전송으로 같은 SD 세션이 두 번 오면 누락으로 본다. 클라이언트는 단일 진행 요청만 두고 프레이밍 오류 데이터그램은 진행 중 요청의 응답으로 간주해 대기를 푼다. 출발지 IP·포트 검증·SecOC/TLS 는 범위 밖이어서 출발지 위조 시나리오가 의도된 한계(0/200)다. 다음 편 후보: SOME/IP-TP 분할(>1,400바이트)과 세그먼트 유실 재조립, E2E 보호(DataID·카운터·CRC)를 SOME/IP 페이로드 위에 얹은 종단간 검증, SD TTL 갱신 구독과 StopSubscribeEventgroup, TCP 연결 기반 구독과 연결 끊김 재연결.

## 58. 가상 차량 전원 모드 상태머신 전이 검증·랜덤 퍼징·웨이크업 경합 결함 주입 (차량 SW QA #6)

```bash
python3 experiments/vehicle_sw/power_state_machine/power_sim.py \
    --json reports/vehicle-sw-power06/run.json   # ~0.5 s
python3 experiments/vehicle_sw/power_state_machine/gate_power06.py \
    --from-json reports/vehicle-sw-power06/run.json \
    --gate-json reports/vehicle-sw-power06/gate.json \
    --txt reports/vehicle-sw-power06/gate-run.txt   # 220/220 PASS (codec 48 · protocol 54 · normal 27 · scenario 77 · contract 13 · replay 1)
python3 -m pytest tests/unit/test_power_state_machine.py -q                # 116 passed
```

차량 SW QA 시리즈의 여섯 번째 실험이다. 실제 차량·BCM/ECU·AUTOSAR EcuM/BswM 스택 실측 없이 표준 라이브러리만으로 전원 모드 상태기(SLEEP · OFF · ACC · IGN · CRANK · RUN · SHUTDOWN — 허용 전이 14개)와 전이 검증·안전 복구 감독을 만들고, 이벤트 힙 위 가상 환경(엔진 시동 400 ms · NVM 플러시 80 ms · NM 슬립 Ack 15 ms · RUN 14.2 V · 정지 12.6 V · 브라운아웃 7.8 V · 센서 편향 0.4 V)을 붙여 고정 시드(SplitMix64 · 20261230+)로 정상 전원 사이클 3갈래 × 200회, 닫힌 루프 랜덤 퍼징 200회, 임의 신호 폭풍 200회, 결함 12종 × 200회 + 의도된 한계 1종 × 200회 + 같은 시드 정상 대조 200회/종을 돌렸다. 감독 임계(합성 ms)는 웨이크 디바운스 5 · 래치 50 · IGN 디바운스 20 · ACC 키프얼라이브 30,000(+유예 500) · CRANK 최대 1,500 · 브라운아웃 9.0 V 미만 2표본 · 재시도 12.0 V·쿨다운 500·최대 3회 · SHUTDOWN 배수 타임아웃 500 · NM Ack 타임아웃 100·백오프 150 · 부팅 검사 20 · RUN 전압 11.5~15.0 V · 센서 교차검사 허용 0.5 V 다. SHUTDOWN→SLEEP 는 `flush_done` 과 `nm_ack` 가 모두 참일 때만 허용하고, 표 밖 전이는 거부한 뒤 순서 있는 종료 경로(RUN→ACC→OFF→SHUTDOWN→SLEEP)로 복구한다.

| 시나리오 | 결함 주입 | 탐지 | 복구 | 지연 중앙 ms (min~max) | 대조 오탐 |
|---|---|---|---|---|---|
| illegal_direct_sleep_from_run | RUN 에서 SLEEP 직접 전이 요청 → 거부·순서 종료 | 200/200 | 200/200 | 0.0 (0.0~0.0) | 0/200 |
| crank_low_voltage_brownout | CRANK 중 7.8 V 2표본(9.0 V 미만) → 중단·재시도 | 200/200 | 200/200 | 5.0 (5.0~5.0) | 0/200 |
| wakeup_sleep_race | SLEEP 확정 1 ms 전 웨이크 → 버려진 웨이크 되살림 | 200/200 | 200/200 | 1.0 (1.0~1.0) | 0/200 |
| stuck_in_shutdown_drain | SHUTDOWN 에서 FLUSH_DONE 미도착 → 500 ms 강제 SLEEP | 200/200 | 200/200 | 500.0 (500.0~500.0) | 0/200 |
| missing_ign_debounce | IGN 4 ms 바운스 5엣지(디바운스 우회) → 채터 동결·정규화 | 200/200 | 200/200 | 4.0 (4.0~4.0) | 0/200 |
| acc_keepalive_timeout_bypass | ACC 1차 키프얼라이브 타이머 우회 → 감독 30.5 s 강제 종료 | 200/200 | 200/200 | 30500.0 (30500.0~30500.0) | 0/200 |
| double_wakeup_reentry | 10 ms 간격 웨이크 두 번(래치 우회) → 재진입 차단 | 200/200 | 200/200 | 5.0 (5.0~5.0) | 0/200 |
| can_nm_sleep_without_ack | 첫 NM 슬립 Ack 유실 → 100 ms 타임아웃·중단·재시도 | 200/200 | 200/200 | 100.0 (100.0~100.0) | 0/200 |
| watchdog_reset_wrong_mode | 와치독 리셋 뒤 RUN 복원 → 부팅 검사가 OFF 안전 복원 | 200/200 | 200/200 | 20.0 (20.0~20.0) | 0/200 |
| phantom_wakeup_glitch | 1.5 ms 웨이크 글리치 → 상태 유지(SLEEP) | 200/200 | 200/200 | 1.5 (1.5~1.5) | 0/200 |
| reverse_gear_shutdown_unsafe | 후진·12 km/h 종료 요청 → 정차·P 까지 보류 | 200/200 | 200/200 | 0.0 (0.0~0.0) | 0/200 |
| nvm_flush_skipped_on_sleep | 플러시 생략·완료 거짓 보고 → 깨워 실제 플러시 | 200/200 | 200/200 | 14.834 (13.0~16.991) | 0/200 |
| sensor_bias_within_band_unseen | 전압 센서 +0.4 V 편향(허용 0.5 V 이내) | **0/200** | 0/200 | 검출 없음(한계) | 0/200 |

`power_fsm.py` 는 `PowerState`(7상태)·`LEGAL_EDGES`(허용 전이 14개 — SLEEP→OFF·OFF→ACC·OFF→SHUTDOWN·ACC→OFF·ACC→IGN·ACC→SHUTDOWN·IGN→ACC·IGN→CRANK·CRANK→RUN·CRANK→IGN·RUN→ACC·RUN→IGN·SHUTDOWN→SLEEP·SHUTDOWN→OFF)·`InputKind`(17입력)·`ActionKind`(START_FLUSH·NM_SLEEP_REQ)·`PowerController`(전이 요청 `_request` 의 전이 검증, 디바운스·타이머 힙, 감독 검사 15사유, 안전 복구)를 제공한다. `power_sim.py` 의 `_Sim` 은 이벤트 힙 위에서 컨트롤러와 가상 환경을 시간 순으로 돌린다.

| 갈래 | 무엇을 쟀나 | 실측 (2026-12-25, Linux x86_64 · 4 vCPU · CPython 3.12.16 · 고정 시드 20261230 · 합성 시뮬레이션) |
|---|---|---|
| 정상 3갈래 × 200회 | 오탐·전이·불변식 | normal_full_power_cycle(전이 9 · SLEEP 200) · normal_wakeup_acc_timeout_sleep(전이 5 · SLEEP 200) · normal_short_acc_shutdown(전이 5 · SLEEP 200) = **0/600 (0.0 %, Wilson 95 % 상한 0.6362 %)** · 불변식 위반 0 · 플러시 깨끗한 SLEEP 600 |
| 닫힌 루프 랜덤 퍼징 | 정상 조작 랜덤 워크 | 200회(26스텝) · 조작 3,939 · 이벤트 6,200 · 전이 4,241(회당 중앙 21, 9~31) · 상태 7/7 방문 · **오탐 0/200 (0.0 %, Wilson 상한 1.8846 %) · 불변식 위반 0** |
| 임의 신호 폭풍 | 적대적 원시 입력 | 200회(40스텝) · 이벤트 10,330 · 전이 1,380 · 정당 탐지 793(phantom 390 · illegal 299 · sensor 38 · unsafe 37 · voltage 27 · wrong_mode 2) · **허용 밖 전이 0 · 안전 밖 RUN 이탈 0 · 플러시 누락 SLEEP 0** |
| 전이 검증·브라운아웃·경합 | 즉시 잡히는 결함 | illegal 0.0 ms · crank_brownout 5.0 ms(2표본·500 ms 쿨다운·재시도) · wakeup_sleep_race 1.0 ms · ign_chatter 4.0 ms · duplicate_wakeup 5.0 ms · phantom 1.5 ms · unsafe_shutdown_deferred 0.0 ms — 전부 200/200 탐지·복구, 대조 오탐 0/200씩 |
| 타이머·플러시·NM·리셋 | 시간 문이 있는 결함 | watchdog 20.0 ms · nm_sleep_ack_timeout 100.0 ms · nvm_flush_missing 14.834 ms(13.0~16.991) · shutdown_drain_timeout 500.0 ms · acc_keepalive_bypass 30500.0 ms — 전부 200/200 탐지·복구, 대조 오탐 0/200씩 |
| 의도된 한계 | 전압 센서 +0.4 V 편향 | sensor_bias_within_band_unseen — 허용 0.5 V 이내 편향은 정상으로 수락, 탐지 **0/200** (0.6 V 차이는 `voltage_sensor_mismatch`) |
| 합계 · 게이트 | 탐지·복구·계약 | 탐지 12종 × 200회 = **2,400/2,400 (100.0 %)** · 복구 **2,400/2,400 (100.0 %)** · 한계 1종 0/200 · 같은 시드 대조 오탐 **0/2,600** · **220/220 PASS** (codec 48 · protocol 54 · normal 27 · scenario 77 · contract 13 · replay 1) · 단위 테스트 116개 |

핵심 교훈: ① **전이 검증이 먼저다** — RUN→SLEEP 직접 요청은 즉시(0 ms) 거부하고 순서 있는 종료 경로로 복구하며, 폭풍 200회에서 거부된 비허용 요청 299건 전부가 `illegal_transition` 이고 수락된 전이는 0건이다. ② **타이머마다 문이 다르다** — 같은 \"끝나지 않음\"도 브라운아웃 2표본 5 ms·글리치 1.5 ms·채터 4 ms·중복 웨이크 5 ms·부팅 검사 20 ms·NM Ack 100 ms·배수 500 ms·키프얼라이브 30,500 ms 로 문이 달라 지연 중앙이 0~30,500 ms 로 갈린다. ③ **플러시는 SLEEP 의 문이다** — SHUTDOWN→SLEEP 는 `flush_done`·`nm_ack` 둘 다 필요하고, 걸림은 500 ms 강제 SLEEP(방전 방지)·Ack 없음은 100 ms 중단·OFF·150 ms 재시도·플러시 생략은 SLEEP 진입 순간(약 15 ms) 더티 그림자로 잡아 깨워 실제 플러시 뒤 재진입한다. ④ **웨이크업-슬립 경합은 확정 직후에 보인다** — 확정 1 ms 전에 버려진 웨이크는 SLEEP 진입 순간 `wakeup_sleep_race` 로 잡아 SLEEP→OFF 로 되살리고, 정상 대조에서는 디바운스 5 ms 뒤 OFF 로 가 탐지가 없다. ⑤ **안전 조건은 종료 요청보다 앞선다** — 후진·12 km/h 종료 요청은 정차·P 까지 RUN 을 유지한 뒤 순서 있게 종료하고, 안전 조건 없는 RUN→ACC 는 폭풍에서도 0건이다. 한계: 실제 차량·BCM/ECU·AUTOSAR EcuM/BswM 스택 실측이 아니고 적합성 인증도 아니다 — 상태·전이는 7상태·14전이로 단순화했으며 다중 전원 레일·키 인증·BMS·수면 종류는 모델링하지 않았다. NVM 플러시·CAN NM·와치독은 가상 지연(80·100·20 ms) 이벤트로만 표현했고, 전압은 단일 ADC 와 CAN 보고 값의 교차검사(허용 0.5 V)만 모델링해 0.4 V 편향이 의도된 한계(0/200)다. 크랭크 시동 성공은 환경의 `ENGINE_STARTED` 로 표현했고 실제 RPM·연료·점화 판정은 없다. 퍼징은 고정 시드 두 갈래(닫힌 루프 정상 조작·임의 신호 폭풍)뿐이며 모델 기반 커버리지 최적화는 하지 않았다. 다음 편 후보: 다중 전원 레일·도어/트렁크 입력과 수면 모드 계층, 배터리 저전압·전압 강하와 크랭크 재시도 정책, 상태 커버리지 기반 모델 퍼징(전이 쌍·전이 커버리지 게이트), NVM 플러시 부분 쓰기·전원 차단 중 복구.

## 59. 가상 차량 시간 동기화(gPTP) 클록 오프셋·드리프트·비대칭·타임스탬프 역전 결함 주입 (차량 SW QA #7)

```bash
python3 experiments/vehicle_sw/time_sync_gptp/gptp_sim.py \
    --json reports/vehicle-sw-gptp07/run.json   # ~12.8 s
python3 experiments/vehicle_sw/time_sync_gptp/gate_gptp07.py \
    --from-json reports/vehicle-sw-gptp07/run.json \
    --gate-json reports/vehicle-sw-gptp07/gate.json \
    --txt reports/vehicle-sw-gptp07/gate-run.txt   # 242/242 PASS (codec 63 · protocol 25 · normal 23 · scenario 117 · contract 12 · replay 2)
python3 -m pytest tests/unit/test_time_sync_gptp.py -q                # 124 passed
```

차량 SW QA 시리즈의 일곱 번째 실험이다. 실제 차량·이더넷 스택·하드웨어 PTP 타임스탬핑 NIC·IEEE 802.1AS/TSN 적합성 인증 실측 없이 표준 라이브러리만으로 gPTP 스타일 메시지 코덱(Sync · Follow_Up · Pdelay_Req · Pdelay_Resp · Pdelay_Resp_Follow_Up · Announce — 헤더 34B · 본문 10/20/30B · correctionField 부호 있는 64비트 2^-16 ns · 타임스탬프 48비트 초 + 32비트 나노초)과 수신 포트의 시간 동기화 감독·servo(`GptpPort`)를 만들고, Grandmaster 1대 → 브리지 1대 → ECU 4대(ECU1_GATEWAY · ECU2_ADAS · ECU3_TELEMATICS · ECU4_BODY)를 이벤트 힙 위에서 돌렸다. 고정 시드(SplitMix64 · 20261231+)로 정상 동기화 3갈래 × 200회, 결함 12종 × 200회 + 의도된 한계 1종 × 200회 + 같은 시드 정상 대조 200회/종을 돌렸다. 감독 임계(합성 ms·ns·ppm)는 Sync 주기 125 · Announce 주기 250 · Pdelay 주기 500 · Sync 타임아웃 1,000 · Follow_Up 타임아웃 50 · Pdelay 타임아웃 150(재시도 100) · GM 타임아웃 750 · 페일오버 한계 1,000 · 드리프트 한계 100 ppm · 오프셋 경보 1,500 ns · 잠금 밴드 500 ns · 스텝 임계 100 µs · 보정 필드 상한 1 ms · 위상 slew 20 µs/표본이고 환경은 GM→브리지 600 ns · 브리지 거주 1,200 ns(±200) · 링크 500 ns · Pdelay turnaround 200 ns · Follow_Up 0.2 ms · 초기 오프셋 ±5 ms · 정상 드리프트 ±20 ppm 이다.

| 시나리오 | 결함 주입 | 탐지 | 복구 | 지연 중앙 ms (min~max) | 대조 오탐 |
|---|---|---|---|---|---|
| sync_timeout | 대상 ECU Sync/Follow_Up 10주기(1,500~2,625 ms) 유실 → 1,000 ms 타임아웃·홀드오버 | 200/200 | 200/200 | 875.002 (875.002~875.003) | 0/200 |
| followup_missing | two-step Sync 1개 뒤 Follow_Up 유실 → 50 ms 타임아웃 | 200/200 | 200/200 | 50.002 (50.002~50.002) | 0/200 |
| pdelay_timeout | 첫 Pdelay 응답 유실 → 150 ms 타임아웃·100 ms 뒤 재시도 | 200/200 | 200/200 | 160.154 (160.154~160.154) | 0/200 |
| clock_drift_excess | 로컬 오실레이터 +230 ppm 추가 드리프트 → 주파수 보상 | 200/200 | 200/200 | 125.202 (125.202~125.203) | 0/200 |
| asymmetric_path_delay | Sync 경로 4주기 +4 µs 전방 비대칭 → 오프셋 1.5 µs 초과 거부 | 200/200 | 200/200 | 0.206 (0.206~0.206) | 0/200 |
| step_jump_forward | 잠금 뒤 로컬 시계 +5 ms 스텝 → 100 µs 임계·되돌림 | 200/200 | 200/200 | 125.202 (125.202~125.202) | 0/200 |
| step_jump_backward | 잠금 뒤 로컬 시계 -3 ms 스텝 → 100 µs 임계·되돌림 | 200/200 | 200/200 | 125.202 (125.202~125.202) | 0/200 |
| timestamp_inversion | Follow_Up 원점 시각을 직전보다 2 ms 뒤로 → 시간 역전 거부 | 200/200 | 200/200 | 0.202 (0.202~0.202) | 0/200 |
| domain_id_mismatch | 대상 ECU 에 도메인 1 Sync/Follow_Up 1쌍(1 ms 뒤) → 폐기 | 200/200 | 200/200 | 1.002 (1.002~1.002) | 0/200 |
| gm_failover_slow | GM 상실 뒤 백업 GM 1.8 s 지연 인수 → 1,000 ms 한계 경보·복구 | 200/200 | 200/200 | 800.15 (800.15~800.15) | 0/200 |
| sequence_id_dup_or_skip | 같은 시퀀스 중복(100) 또는 +1 건너뜀(100) → 폐기·재동기 | 200/200 | 200/200 | 0.502 (0.002~1.002) | 0/200 |
| correction_field_overflow | Follow_Up 보정 필드 64비트 랩 → 1 ms 상한 초과 거부 | 200/200 | 200/200 | 0.202 (0.202~0.203) | 0/200 |
| standing_asymmetry_600ns_unseen | 지속 전방 +600 ns 비대칭(경보 밴드 이내) → 경보 없이 -612 ns 편향 | **0/200** | 0/200 | 검출 없음(한계) | 0/200 |

`gptp.py` 는 메시지 헤더 34바이트(transportSpecific·messageType · versionPTP 2 · messageLength · domainNumber · flags twoStep 0x0200 · correctionField 64비트 2^-16 ns · sourcePortIdentity 10B · sequenceId · controlField · logMessageInterval)와 본문(Sync·Follow_Up·Pdelay_Req 10B · Pdelay_Resp·Pdelay_Resp_Follow_Up 20B · Announce 30B), 고정 hex 벡터 6종(Sync 44B `1002002C…0000` · Follow_Up 44B · Pdelay_Req 44B · Pdelay_Resp 54B · Pdelay_Resp_Follow_Up 54B · Announce 64B), `GptpPort`(Pdelay 왕복 평균 지연·오프셋 계산 `rx_local - (origin + correction + path)`·첫 표본 조대 스텝·둘째 표본 드리프트 추정·잠금·스텝→드리프트→오프셋 경보 판정·홀드오버·GM 페일오버)를 제공한다. 보정 필드 랩 벡터는 `-9223372036736911009` raw → `-140737488353530 ns` 로 상한 1 ms 초과다.

| 갈래 | 무엇을 쟀나 | 실측 (2026-12-25, Linux x86_64 · 4 vCPU · CPython 3.12.16 · 고정 시드 20261231 · 합성 시뮬레이션) |
|---|---|---|
| 정상 3갈래 × 200회 | 오탐·잠금·Pdelay | normal_initial_lock_steady(잠금 최대 250.2025 ms · 수용 Sync 18,400) · normal_pdelay_refresh(Pdelay 성공 4,800 · 수용 16,000) · normal_fast_gm_failover(백업 인수 200/200 · 재잠금 1,850.2025 ms · 수용 17,600) = **0/600 (0.0 %, Wilson 95 % 상한 0.6362 %)** · ECU 잠금 2,400/2,400 · Pdelay 성공 14,400 · 수용 Sync 52,000 · 최종 \|오프셋\| 0 ns |
| 즉시 검증·프레이밍 결함 | 도메인·보정·역전·시퀀스 | domain_id_mismatch 1.002 ms(2메시지×200=400) · correction_field_overflow 0.202 ms · timestamp_inversion 0.202 ms · sequence_id_dup_or_skip 0.502 ms(중복 100 · 건너뜀 100) · asymmetric_path_delay 0.206 ms(4표본×200=800) — 전부 200/200 탐지·복구, 대조 오탐 0/200씩 |
| 타이머 결함 | 50 ms·150 ms·875 ms·800 ms | followup_missing 50.002 ms · pdelay_timeout 160.154 ms(150 ms 타임아웃 + 100 ms 재시도 예약) · sync_timeout 875.002 ms(마지막 Sync 1,375 ms + 1,000 ms − 기준 1,500 ms) · gm_failover_slow 800.15 ms(마지막 Announce 1,300.15 + 1,000 − 1,500) — 전부 200/200 탐지·복구 |
| 클록·스텝 결함 | 125 ms 표본 | clock_drift_excess 125.202 ms(+230 ppm → servo 보상) · step_jump_forward 125.202 ms(+5 ms 되돌림) · step_jump_backward 125.202 ms(-3 ms 되돌림) — 전부 200/200 탐지·복구, 최종 오프셋 0 ns |
| 의도된 한계 | 지속 전방 +600 ns 비대칭 | standing_asymmetry_600ns_unseen — 경보 밴드 1.5 µs 안이라 탐지 **0/200**, 최종 오프셋 **-612 ns** (4 µs 버스트는 `asymmetric_path_delay` 로 200/200 탐지) |
| 합계 · 게이트 | 탐지·복구·계약 | 탐지 12종 × 200회 = **2,400/2,400 (100.0 %)** · 복구 **2,400/2,400 (100.0 %)** · 한계 1종 0/200 · 같은 시드 대조 오탐 **0/2,600** · **242/242 PASS** (codec 63 · protocol 25 · normal 23 · scenario 117 · contract 12 · replay 2) · 단위 테스트 124개 |

핵심 교훈: ① **시간 문이 곧 탐지 지연이다** — 도메인·보정 필드·시퀀스·비대칭·역전은 도착 즉시(0.2~1 ms), Follow_Up 유실은 50 ms, Pdelay 유실은 150 ms(재시도 100 ms 뒤 성공), 스텝·드리프트는 다음 Sync(125 ms), GM 페일오버 한계는 상실 1,000 ms 뒤(800.15 ms 지연), Sync 타임아웃은 마지막 Sync 뒤 1,000 ms(875.002 ms 지연)에 울린다. ② **스텝과 드리프트를 나눈다** — 기준 오프셋에서 100 µs 넘게 튀면 스텝으로 되돌리고, 그보다 작은 변화의 변화율이 100 ppm 을 넘으면 드리프트로 주파수를 보상한다. 4 µs 경로 비대칭은 변화율 32 ppm(<100)이라 스텝·드리프트를 피하고 오프셋 경보 밴드 1.5 µs 에서 `asymmetric_path_delay` 로 분류된다. ③ **드리프트 경보는 상태다** — +230 ppm 은 보상 뒤에도 본질 드리프트가 남아 매 표본 카운터가 늘지만 경보 기록은 에피소드당 한 번만 남긴다. ④ **보정 필드는 부호 있는 64비트·2^-16 ns 다** — 거주 시간을 더하다 2^63 을 넘기면 랩되어 약 -1.407e14 ns 로 해석되므로 상한 검사를 먼저 해야 한다. ⑤ **지속 비대칭은 이 모델이 못 본다** — 전방 +600 ns 가 계속되면 Pdelay 왕복 평균에 섞여 수신 시계가 -612 ns 편향을 품고 안정적으로 잠긴다. 한계: 실제 차량·ECU·이더넷 스위치·하드웨어 PTP NIC·IEEE 802.1AS/TSN 스택 실측이 아니고 적합성 인증도 아니다 — 코덱은 표준 뼈대를 단순화한 합성 코덱(타임스탬프 빅엔디언·최소 Announce 본문)이며 BMCA 전체 투표·TC/BC 지연 수정 적합성은 다루지 않았고, 단일 홉 사슬·드리프트 ppm 상수(±20 정상, +230 주입)·EWMA servo(α=0.25)·위상 slew 20 µs/표본·링크 500 ns·거주 1,200 ns(±200)는 합성 값이다. 온도·전압 시변 드리프트·Allan/TDEV·멀티홉·FRER 리던던시는 범위 밖이고, 랜덤 퍼징·신호 폭풍은 이번 편에 넣지 않았다. 다음 편 후보: 시변 드리프트(온도 기울기)와 홀드오버 MTIE, Pdelay 응답 시간 비대칭·turnaround 공격, BMCA 우선순위 투표와 백업 GM 선출, gPTP+TSN 시간 인식 스케줄러 결합.

## 60. 가상 차량 HIL 센서/액추에이터 플라우지빌리티 결함 주입 (차량 SW QA #8)

```bash
python3 experiments/vehicle_sw/hil_sensor_plausibility/hil_sim.py \
    --json reports/vehicle-sw-hil08/run.json   # ~63.0 s
python3 experiments/vehicle_sw/hil_sensor_plausibility/gate_hil08.py \
    --from-json reports/vehicle-sw-hil08/run.json \
    --gate-json reports/vehicle-sw-hil08/gate.json \
    --txt reports/vehicle-sw-hil08/gate-run.txt   # 502/502 PASS (codec 74 · monitor 55 · normal 50 · scenario 247 · contract 72 · replay 4)
python3 -m pytest tests/unit/test_hil_sensor_plausibility.py -q                # 140 passed
```

차량 SW QA 시리즈의 여덟 번째 실험이다. 실제 차량·ADC·dSPACE/NI HIL 장비·ISO 26262 인증 실측 없이 표준 라이브러리만으로 12비트 ADC 감각 채널(가속 페달 이중 채널 APS1·APS2 · 브레이크 페달 BPP · 스로틀 피드백 TPS)과 4륜 휠 스피드 펄스 카운트 · 조향각(SAS) · ADC 표본 시각을 CAN 스타일 8바이트 프레임(`pedal` 0x310 · `throttle_steer` 0x311 · `wheel` 0x312 · `adc_status` 0x313, 체크섬 1바이트)으로 부호화하고, 경계값·변화율·이중 채널 정합·채널 고착·브레이크/가속 겹침·히스테리시스/채터·액추에이터 추종·휠 스피드 교차검사·조향각-요 래이트 정합·ADC 표본 나이를 감독하는 `HilSensorMonitor` 를 10 ms 틱 가상 차량 위에서 돌렸다. 고정 시드(SplitMix64 · 20261232+)로 정상 주행 3갈래 × 200회, 결함 14종 × 200회 + 의도된 한계 1종 × 200회 + 같은 시드 정상 대조 200회/종을 돌렸다. 감독 임계(합성)는 레일 ≤100 mV·≥4,900 mV · 동작 범위 200~4,800 mV · 이중 채널 차 3 %(3표본) · 단일 채널 고착 raw 10틱(다른 채널 3 % 변화) · 변화율 25 %/틱 · 글리치 35 %(raw 1433, 3표본 중앙값) · 브레이크 스위치 12 % on/5 % off(디바운스 2표본 · 채터 100 ms 창 4전이) · 겹침 APP>20 %·BPP>20 %(5표본) · 액추에이터 오차 10 %(고착 10틱 정지 · 지연 25틱 이동 · 복구 유예 600 ms) · 표본 나이 50 ms · 휠 고착 5프레임·짝 바퀴 2.25 km/h · 앞뒤 축 4 km/h(2프레임) · 조향 3 km/h(2프레임, 10 km/h 이상) · 복구 홀드오프 300 ms 이고 차량은 구동 6.0·제동 8.0 m/s² · 스로틀 τ 20 ms·기울기 4 %/틱 · ADC 잡음 σ 2 mV·조향각 σ 0.15° 이다.

| 시나리오 | 결함 주입 | 탐지 | 복구 | 지연 중앙 ms (min~max) | 복구 지연 중앙 ms | 대조 오탐 |
|---|---|---|---|---|---|---|
| short_to_ground | APS1 0 V(접지 단락) 600 ms → 레일 하한 | 200/200 | 200/200 | 10.0 (10.0~10.0) | 890 | 0/200 |
| short_to_battery | APS2 5 V(전원 단락) 600 ms → 레일 상한 | 200/200 | 200/200 | 10.0 (10.0~10.0) | 890 | 0/200 |
| open_circuit_stuck | APS1 70 % 값 고착 · APS2 70→90 % → 단일 채널 고착 | 200/200 | 200/200 | 100.0 (70.0~100.0) | 790 | 0/200 |
| dual_channel_drift_mismatch | APS1 +6 % 옵셋 이탈 → 차 3 % 초과 3표본 | 200/200 | 200/200 | 30.0 (30.0~30.0) | 870 | 0/200 |
| sensor_freeze_while_moving | 가속 중 앞왼 바퀴 카운트 고착 1.2 s → 짝 바퀴 변화 교차검사 | 200/200 | 200/200 | 250.0 (250.0~250.0) | 1240 | 0/200 |
| spike_noise_glitch | APS1 단일 표본 −45 % 스파이크 1틱 → 중앙값 필터 거부 | 200/200 | 200/200 | 10.0 (10.0~10.0) | — | 0/200 |
| rate_of_change_limit_exceed | APS1·APS2 60→90 % 계단 → 변화율 25 %/틱 초과 | 200/200 | 200/200 | 10.0 (10.0~10.0) | 300 | 0/200 |
| actuator_feedback_lag | 스로틀 피드백 굼뜬 추종 0.2 %/틱 → 오차 >10 % 250 ms 이동 | 200/200 | 200/200 | 330.0 (330.0~330.0) | 300 | 0/200 |
| actuator_stuck_command | 스로틀 플레이트 물리 고착 800 ms → 오차 >10 % 100 ms 정지 | 200/200 | 200/200 | 170.0 (170.0~170.0) | 300 | 0/200 |
| hysteresis_chatter_fault | 브레이크 3↔14 %·스위치 채터 300 ms → 100 ms 창 전이 4회 | 200/200 | 200/200 | 30.0 (30.0~30.0) | 630 | 0/200 |
| implausible_brake_accel_overlap | 가속 50 %·브레이크 40 % 동시 600 ms → 5표본 | 200/200 | 200/200 | 50.0 (50.0~50.0) | 850 | 0/200 |
| stale_adc_sample_age | ADC 표본 시각 고정 600 ms → 표본 나이 50 ms 초과 | 200/200 | 200/200 | 60.0 (60.0~60.0) | 830 | 0/200 |
| steering_angle_mismatch | 조향각 +25° 옵셋(실제 8°) 1.2 s → 좌우 차-요 래이트 불일치 | 200/200 | 200/200 | 50.0 (50.0~50.0) | 1440 | 0/200 |
| wheel_speed_axle_mismatch | 뒤축 휠 스피드 ×1.15 이득 오차 1.2 s → 앞뒤 축 차 4 km/h | 200/200 | 200/200 | 50.0 (50.0~50.0) | 1440 | 0/200 |
| dual_channel_equal_drift_unseen | 두 채널 공통 ×1.05 이득 오차 1.2 s → 탐지 없이 최대 4.5 % 편향(의도된 한계) | **0/200** | 0/200 | 검출 없음(한계) | — | 0/200 |

`hil_sensor_plausibility/sensors.py` 는 프레임 코덱 4종(고정 hex: pedal 8B `094704A404292A4F` · throttle_steer 8B `080001F4007B1189` · wheel 8B `2D2E2C2D6407001F` · adc_status 7B `03E800000FA09A`), 12비트 ADC LSB 1.221 mV(APS1 `500+40·%` · APS2 `250+20·%` · BPP·TPS `500+40·%`) · 휠 카운트 0.75 km/h(96이빨·둘레 2.0 m·100 ms 창) · 자전거 모델 좌우 차(33.75 km/h·10° = 3.462421, 35° = 13.74953 km/h), `GlitchFilter`(3표본 중앙값 — 단일 스파이크 보류·확정, 계단 2표본 수용) · `HysteresisSwitch` · `Debouncer`, `HilSensorMonitor`(탐지 사유 14종 · 글리치 포함 15동작, 안전 동작 6종 torque_cut 0 % / limp_home 7 % / sensor_timeout_hold 20 % / degrade_speed_limit 80 km/h / filtered_no_action 100 %)를 제공한다.

| 갈래 | 무엇을 쟀나 | 실측 (2026-12-25, Linux x86_64 · 4 vCPU · CPython 3.12.16 · 고정 시드 20261232 · 합성 시뮬레이션) |
|---|---|---|
| 정상 3갈래 × 200회 | 오탐·주행·정차·스위치 | normal_city_drive(5.779 km · 20.581 km/h · 정차 200 · 스위치 상승 400) · normal_stop_and_go_hysteresis(1.399 km · 6.513 km/h · 정차 400 · 스위치 400) · normal_cornering_steer(16.236 km · 45.113 km/h · 정차 0 · 스위치 200) = **0/600 (0.0 %, Wilson 95 % 상한 0.6362 %)** · 틱 600,000 · 23.413 km |
| 정상 여유 | 임계까지 거리 | 이중 채널 차 0.4579 %(3) · 변화율 1.7399 %/틱(25) · 액추에이터 오차 3.1624 %(10) · 조향 좌우 차 오차 1.1298 km/h(3) · 축 차 0.0 km/h(4) · 채터 1회(4) · 겹침 0틱(5) · 표본 나이 0 ms(50) · 최소 동작 여유 44.2 mV |
| 즉시 검증 결함 | 10~60 ms 문 | short_to_ground 10 ms · short_to_battery 10 ms · spike_noise_glitch 10 ms(래치·토크 무변화) · rate_of_change_limit_exceed 10 ms · dual_channel_drift_mismatch 30 ms · hysteresis_chatter_fault 30 ms · implausible_brake_accel_overlap 50 ms · steering_angle_mismatch 50 ms · wheel_speed_axle_mismatch 50 ms · stale_adc_sample_age 60 ms — 전부 200/200 탐지·복구 |
| 지연 문 결함 | 70~330 ms 문 | open_circuit_stuck 70~100 ms(raw 10틱 고정) · actuator_stuck_command 170 ms · sensor_freeze_while_moving 250 ms(5프레임+짝 바퀴) · actuator_feedback_lag 330 ms(25틱 이동) — 전부 200/200 탐지·복구 |
| 의도된 한계 | 두 채널 공통 +5 % 이득 오차 | dual_channel_equal_drift_unseen — 서로 정합·범위 안이라 탐지 **0/200**, 최대 **4.5 %** 편향(단일 채널 +6 % 이탈은 200/200 탐지) |
| 합계 · 게이트 | 탐지·복구·계약 | 탐지 14종 × 200회 = **2,800/2,800 (100.0 %)** · 복구 **2,800/2,800 (100.0 %)** · 한계 1종 0/200 · 같은 시드 대조 오탐 **0/3,000** · **502/502 PASS** (codec 74 · monitor 55 · normal 50 · scenario 247 · contract 72 · replay 4) · 단위 테스트 140개 |

핵심 교훈: ① **문마다 탐지 지연이 다르다** — 레일·변화율·글리치·채터·조향·축 불일치는 10~50 ms, 이중 채널 30 ms·오버랩 50 ms·stale 60 ms·고착 채널 70~100 ms·액추에이터 고착 170 ms·휠 고착 250 ms·액추에이터 지연 330 ms 순이고, 지연은 디바운스 표본×10 ms + 필터 지연 1~2틱 + 교차 조건에서 나온다. ② **단일 스파이크는 버리되 계단은 받는다** — 3표본 중앙값 필터는 한 표본만 벗어나면 보류하고 다음이 돌아오면 `spike_glitch_rejected`(동작 없음), 다음도 벗어나면 계단으로 두 표본 수용해 레일 단락(10 ms)을 놓치지 않는다(70 %→25 % 스파이크 raw 폭 1475 > 1433). ③ **고착 채널과 이중 채널 이탈을 가른다** — raw 비트 단위 10틱 고정 + 다른 채널 3 % 변화는 `sensor_frozen_open_circuit`, 그 후보(raw 3틱 고정) 동안 이중 채널 불일치를 보류한다. ④ **고착과 굼뜸은 "움직이느냐"로 가른다** — 오차 >10 % 10틱 정지(150 ms 창 ≤1 %)는 `actuator_stuck_command`, 25틱 이동(0.2 %/틱)은 `actuator_feedback_lag`; 복구 뒤 토크 상한이 바뀐 직후 600 ms 유예로 따라오는 스로틀 오탐을 막는다. ⑤ **휠 고착은 같은 쪽 짝 바퀴와 본다** — 코너링에서 "다른 바퀴 평균"과 비교하면 정상 바퀴가 고착으로 보이므로 FL↔RL·FR↔RR 짝(5프레임·2.25 km/h)으로 보고, 앞뒤 축 4 km/h(2프레임)·조향 좌우 차 3 km/h(2프레임)는 따로 본다. ⑥ **히스테리시스는 채터를, 디바운스는 스파이크를 막는다** — 6↔10 % 경계 왕복은 스위치 전이 0, 3↔14 % 채터는 30 ms 만에 잡는다. 한계: 실제 차량·ADC·HIL 장비·ISO 26262 적합성 인증이 아니고 프레임은 체크섬 합 1바이트 합성 코덱이며, 결함은 센서 읽기 경로와 스로틀 플레이트에 주입했고 배선 임피던스·접지 옵셋·EMI·온도 드리프트는 모델링하지 않았다. 차량은 단일 질량 종운동·자전거 모델 조향뿐이고 타이어 슬립·ABS·경사·차체 롤은 없다. 액추에이터는 τ 20 ms·기울기 4 %/틱 1차 지연이고 공통 이득 오차(+5 %)는 두 채널이 함께 변해 정합 검사로 보이지 않는 의도된 한계(0/200)다. 랜덤 퍼징·다중 결함 동시 주입은 이번 편에 넣지 않았다. 다음 편 후보: 리던던트 TPS 2채널 교차검사, ADC 레퍼런스 전압 감시·타임아웃의 이중 채널 비교, 센서 스트림 위 레이트 리미트·스무딩 필터, 랜덤 신호 폭풍과 다중 결함 동시 주입.
## 61. 가상 기능안전(ISO 26262 스타일) FTTI 안전예산·진단 커버리지 결함 주입 (차량 SW QA #9)

```bash
python3 experiments/vehicle_sw/ftti_safety_budget/ftti_sim.py \
    --json reports/vehicle-sw-ftti09/run.json   # ~27.5 s
python3 experiments/vehicle_sw/ftti_safety_budget/gate_ftti09.py \
    --from-json reports/vehicle-sw-ftti09/run.json \
    --gate-json reports/vehicle-sw-ftti09/gate.json \
    --txt reports/vehicle-sw-ftti09/gate-run.txt   # 625/625 PASS (model 86 · monitor 63 · normal 75 · scenario 260 · contract 137 · replay 4)
python3 -m pytest tests/unit/test_ftti_safety_budget.py -q                # 120 passed
```

차량 SW QA 시리즈의 아홉 번째 실험이다. 실제 차량·ISO 26262 인증·FMEDA 실측 없이 표준 라이브러리만으로 FTTI(Fault Tolerant Time Interval) 예산을 FDTI(결함 검출 시간) + FRTI(결함 반응 시간) + 설계 여유로 분해하고(FDTI 예산 60 ms · FRTI 예산 40 ms · 최소 여유 20 ms → 합 80 ms 초과 시 위반), 1 ms 틱의 가상 안전 제어기(안전 태스크 5 ms · 샘플 2 ms · 드라이버 주기 2 ms · 버스 3 ms · 액추에이터 지연 12 ms) 위에서 `FttiBudgetMonitor` 를 돌렸다. 감독기는 플라우지빌리티 디바운스(3주기)로 결함을 검출해 에피소드의 FDTI·FRTI·합계·여유를 계산하고, 진단 주기(최대 15 ms) · 워치독 창(20 ms) · 태스크 지터(7 ms) · 우선순위 역전 정지(15 ms) · E2E(지연 10 ms · 타임아웃 20 ms · CRC) · 리던던트 경로 불일치(2주기) · 안전 상태 승인 타임아웃(30 ms) · 잠재 고장 시험(LFT 50 ms 주기 · 2 ms 시험) · 합성 FMEDA 12종(λ_total 752 FIT · ASIL B 스타일 SPFM ≥ 90 % · LFM ≥ 60 % · PMHF < 1e-7/h · DC 지터 ±0.005)을 17개 사유로 감독한다. 고정 시드(SplitMix64 · 20261233+)로 정상 감독 3갈래 × 200회, 결함·예산 초과 시나리오 12종 × 200회 + 의도된 한계 1종 × 200회 + 같은 시드 정상 대조 200회/종을 돌렸다.

| 시나리오 | 결함 주입 | 탐지 | 복구 | 지연 중앙 ms (min~max) | 복구 지연 중앙 ms | 대조 오탐 |
|---|---|---|---|---|---|---|
| fdti_overrun_slow_debounce | 디바운스 3→14주기 → FDTI 65~69 ms > 예산 60 | 200/200 | 200/200 | 83.0 (80.0~86.0) | 373 | 0/200 |
| frti_overrun_actuator_lag | 액추에이터 지연 12→45 ms → FRTI 48~49 ms > 예산 40 | 200/200 | 200/200 | 61.0 (58.0~64.0) | 397 | 0/200 |
| total_ftti_margin_violation | 디바운스 11주기(50~54)·지연 28 ms(31~32) → 합 81~86 > 80 | 200/200 | 200/200 | 84.0 (81.0~87.0) | 373 | 0/200 |
| latent_mpf_undetected | 비교기 잠재 고착(정상 경로 무영향) → 주기 LFT 검출 | 200/200 | 200/200 | 26.0 (2.0~51.0) | 399 | 0/200 |
| diagnostic_period_too_long | 진단 주기 5→40 ms > 최대 15 ms | 200/200 | 200/200 | 38.0 (36.0~40.0) | 369 | 0/200 |
| watchdog_window_miss | 워치독 서비스 300 ms 누락 → 20 ms 창 초과 | 200/200 | 200/200 | 18.0 (16.0~20.0) | 383 | 0/200 |
| safe_state_transition_stuck | 전이 승인 고착 → 30 ms 타임아웃 | 200/200 | 200/200 | 43.0 (41.0~46.0) | 366 | 0/200 |
| crc_e2e_plus_delay_compound | E2E CRC 오류 + 11~17 ms 지연 동시(한계 10) | 200/200 | 200/200 | 15.0 (11.0~18.0) | 398 | 0/200 |
| cpu_load_jitter_spike | 태스크 4주기 × 3 ms 지각 → 간격 8 ms > 7 | 200/200 | 200/200 | 5.0 (3.0~7.0) | 104 | 0/200 |
| priority_inversion_stall | 뮤텍스 점유 35 ms → 안전 태스크 15 ms 초과 정지 | 200/200 | 200/200 | 13.0 (11.0~15.0) | 128 | 0/200 |
| redundant_path_cut | 경로 B 절단 → 교차검사 2주기 불일치 | 200/200 | 200/200 | 7.0 (5.0~10.0) | 394 | 0/200 |
| spfm_dc_below_target | DC 0.92→0.45 → SPFM 88.26 % < 90 % | 200/200 | 200/200 | 10.0 (1.0~20.0) | 399 | 0/200 |
| common_cause_dual_path_gain_unseen | 두 경로 공통 ×1.07 이득 오차 → 탐지 없이 5.6 % 편향(한계) | **0/200** | 0/200 | 검출 없음(한계) | — | 0/200 |

`ftti_model.py` 는 FTTI 100 ms = FDTI 예산 60 + FRTI 예산 40 · 최소 여유 20 ms(합계 한계 80 ms), 최악 검출 시간 `(디바운스−1)×5 + 4`(디바운스 3 → 14 ms · 11 → 54 · 14 → 69), 최악 반응 시간 `3 + 지연 + 1`(지연 12 → 16 ms · 28 → 32 · 45 → 49), 합성 FMEDA 12종(SPF 7 · RF 1 · MPF 잠재 2 · MPF 인지 1 · Safe 1 · λ 752 FIT: 명목 SPF 잔여 21.9·잠재 1.75 → SPFM 95.758 % · LFM 95.2703 % · PMHF 3.365e-8/h, 열화 SPF 잔여 78.3 → SPFM 88.258 % · PMHF 9.005e-8/h), `compute_fmeda()`, `FttiBudgetMonitor`(탐지 사유 17종 · 에피소드 FDTI/FRTI 분해 · 100 ms 복구 홀드오프 · `debounce_cycles` 설정 오염 허용)를 제공한다. 예산 시나리오는 설정 복원(700 ms) 뒤 730~790 ms 재검증 에피소드가 `compliant` 판정을 받은 다음 홀드오프 뒤 복구한다.

| 갈래 | 무엇을 쟀나 | 실측 (2026-12-25, Linux x86_64 · 4 vCPU · CPython 3.12.16 · 고정 시드 20261233 · 합성 시뮬레이션) |
|---|---|---|
| 정상 3갈래 × 200회 | 오탐·정상 에피소드·여유 | normal_quiet_supervision(지각 공차 2회 · 에피소드 0 · 최대 간격 6.0 ms) · normal_compliant_budget_episodes(에피소드 600 · 여유 70.0 ms) · normal_episodes_with_benign_jitter(에피소드 400 · 여유 69.0 ms) = **0/600 (0.0 %, Wilson 95 % 상한 0.6362 %)** · 틱 900,000 · 에피소드 1,000 · 위반 에피소드 0 |
| 정상 여유 | 임계까지 거리 | 최대 태스크 간격 6.0 ms(7) · 워치독 6.0 ms(20) · 진단 6.0 ms(15) · E2E 지연 5.0 ms(10) · E2E 간격 5.0 ms(20) · SPFM 95.5663 %(≥ 90) · LFM 94.9426 %(≥ 60) · PMHF 3.5064e-8/h(< 1e-7) · FDTI 15.0 ms · FRTI 16.0 ms · 최소 여유 69.0 ms(≥ 20) |
| 예산 초과 결함 | 에피소드 FDTI·FRTI 분해 | slow_debounce FDTI 67.0(65~69) > 60 → `fdti_budget_exceeded` · actuator_lag FRTI 48.0(48~49) > 40 → `frti_budget_exceeded` · margin FDTI 52.0(50~54)·FRTI 32.0(31~32)·합 84.0(81~86) > 80 → `ftti_margin_violation` — 전부 200/200 탐지·복구 |
| 즉시 검증 결함 | 3~20 ms 문 | cpu_load_jitter_spike 5.0 ms(3~7) · redundant_path_cut 7.0 ms(5~10) · spfm_dc_below_target 10.0 ms(1~20) · priority_inversion_stall 13.0 ms(11~15) · crc_e2e_plus_delay_compound 15.0 ms(11~18) · watchdog_window_miss 18.0 ms(16~20) — 전부 200/200 탐지·복구 |
| 주기·타이머 결함 | 26~51 ms 문 | latent_mpf_undetected 26.0 ms(2~51, LFT 50 ms 주기) · diagnostic_period_too_long 38.0 ms(36~40) · safe_state_transition_stuck 43.0 ms(41~46, 승인 타임아웃 30 ms) — 전부 200/200 탐지·복구 |
| 의도된 한계 | 공통 원인 ×1.07 이득 오차 | common_cause_dual_path_gain_unseen — 정합·교차검사·범위 모두 정상이라 탐지 **0/200**, 80 % 토크 기준 **5.6 %** 편향(최종 상태 nominal) |
| 합계 · 게이트 | 탐지·복구·계약 | 탐지 12종 × 200회 = **2,400/2,400 (100.0 %)** · 복구 **2,400/2,400 (100.0 %)** · 한계 1종 0/200 · 같은 시드 대조 오탐 **0/2,600** · **625/625 PASS** (model 86 · monitor 63 · normal 75 · scenario 260 · contract 137 · replay 4) · 단위 테스트 120개 |

핵심 교훈: ① **예산은 합 + 여유로 본다** — FDTI 50~54·FRTI 31~32 ms 는 각각 예산(60·40) 안이지만 합 81~86 ms 가 여유 한계 80 ms 를 넘어 `ftti_margin_violation` 이다. ② **탐지 지연은 문마다 다르다** — 지터 3~7 ms · 리던던트 5~10 ms · E2E 11~18 ms · 정지 11~15 ms · 워치독 16~20 ms · 진단 주기 36~40 ms · 고착 41~46 ms · LFT 2~51 ms · FMEDA 검사 1~20 ms 이고 예산 시나리오는 에피소드가 완결돼야(FDTI+FRTI) 울린다. ③ **승인(ack)과 도달(reached)을 나눈다** — 안전 상태가 늦는 것(지연 45 ms)과 승인이 아예 없는 것(고착)을 구분하고, 승인 타임아웃 30 ms 는 FRTI 예산 40 ms 안에 두어 고착을 예산 초과로 세기 전에 잡는다. ④ **판정 순서가 사유를 가른다** — FDTI 초과와 FRTI 초과가 겹치면 FDTI, SPFM·LFM·PMHF 가 같이 무너지면 SPFM, 워치독과 우선순위 역전은 먼저 시간이 도달하는 쪽(정지 15 ms < 워치독 20 ms)이 래치되며 래치 중 다른 조건은 새 탐지로 세지 않는다. ⑤ **잠재 다중점 결함은 주기 LFT 가 본다** — 비교기가 조용히 죽어도 정상 경로는 멀쩡해 보이고, 50 ms 주기 LFT 가 2 ms 만에 판정해 2~51 ms 안에 잡으며 LFM 95.27 %(≥ 60 %)로 커버리지를 지탱한다. ⑥ **공통 원인 이득 오차는 이 모델이 못 본다** — 두 경로가 같은 방향으로 7 % 기울면 정합·교차검사·같은 레퍼런스 어느 것도 울리지 않아 의도된 한계(0/200)로 게이트에 고정했다. 한계: 실제 차량·ECU·ISO 26262 적합성 인증·FMEDA 실측이 아니라 표준 라이브러리 합성 시뮬레이션이고 시간 상수·FIT·DC 는 합성 값이며 ASIL B 목표 수치는 스타일 참고용이다. 안전 메커니즘은 진단 주기·디바운스·버스 3 ms·액추에이터 지연 12 ms·드라이버 주기 2 ms 양자화의 1차 시간 모델뿐이고 하드웨어 아키텍처(FMEDA 안전 메커니즘 분해·DIA)와 소프트웨어 흐름은 모델링하지 않았다. 결함 주입은 시간·설정·커버리지 수준이고 전기적 결함·물리 신호는 다른 편(#8)의 범위다. E2E 는 CRC·지연·타임아웃 3값만 보고 카운터·시퀀스·데이터 ID 는 다루지 않았으며 PMHF 는 합성 λ·DC 곱셈으로 계산해 FMEDA 도구 절차를 재현하지 않았다. 공통 원인 이득 오차(×1.07)는 의도된 한계(0/200)이고 랜덤 퍼징·다중 결함 동시 주입은 이번 편에 넣지 않았다. 다음 편 후보: 안전 상태 전이 시퀀스(다단 안전 상태·재시도 정책), E2E 카운터·데이터 ID·시퀀스 검증, FMEDA 안전 메커니즘 분해(DIA)와 잠재 고장 노출 시간(LFT 주기 최적화), 다중 결함 동시 주입(공통 원인·우선순위 역전+워치독).

## 62. 가상 회귀 스위트 플레이키(Flaky) 진단·시드 재현·최소 반례 축소(ddmin) (차량 SW QA #10)

```bash
python3 experiments/vehicle_sw/flaky_delta_debug/flaky_sim.py \
    --json reports/vehicle-sw-flaky10/run.json   # ~4.2 s
python3 experiments/vehicle_sw/flaky_delta_debug/gate_flaky10.py \
    --from-json reports/vehicle-sw-flaky10/run.json \
    --gate-json reports/vehicle-sw-flaky10/gate.json \
    --txt reports/vehicle-sw-flaky10/gate-run.txt   # 731/731 PASS (model 164 · ddmin 35 · normal 30 · scenario 425 · contract 69 · replay 8)
python3 -m pytest tests/unit/test_flaky_delta_debug.py -q                # 193 passed
```

차량 SW QA 시리즈의 열 번째 실험이다. 실제 차량·실제 CI 인프라·상용 테스트 프레임워크 없이 표준 라이브러리만으로 가상 회귀 스위트(테스트 24개)의 플레이키 패턴 12종 + 의도된 한계 1종을 돌렸다. 실패한 실행의 이벤트 트레이스(길이 38~53)를 오라클로 부분집합 재실행하고 Zeller 의 ddmin(Delta Debugging)으로 1-최소 반례(1~3개)를 찾는다. 패턴은 timing_jitter_race · order_dependent_state_leak · async_callback_reorder · uninitialized_buffer_flake · shared_temp_resource_contention · clock_boundary_rounding · seed_dependent_rare_fault · retry_masks_real_bug · intermittent_bus_drop · timeout_threshold_border · two_event_interaction_bug · three_event_min_repro 이고 한계는 background_bitflip_rare_unseen(1/5000)이다.

| 갈래 | 무엇을 쟀나 | 실측 (2026-12-25, Linux x86_64 · 4 vCPU · CPython 3.12.16 · 고정 시드 20261234 · 합성 시뮬레이션) |
|---|---|---|
| 정상 스위트 3갈래 × 200회 | 오탐·테스트 실행 | normal_stable_suite · normal_benign_jitter(2 ms ≤ 한계 5 ms) · normal_ordered_callback(콜백 A → B) = **0/600 (0.0 %, Wilson 95 % 상한 0.6362 %)** · 테스트 실행 14,400회 실패 0 · 트레이스 길이 40~47 |
| 플레이키 패턴 12종 × 200회 | 재현율·Wilson 95 % | 재현 **261/2,400 (10.875 %)** · 스위트 표시 실패 224(retry 37회는 진단 모드에서만) · 패턴별 재현율 5.5~18.5 %: async_callback_reorder 33/200(16.5 %) · timing_jitter_race 29/200(14.5 %) · timeout_threshold_border 24/200(12.0 %) · order_dependent_state_leak 22/200(11.0 %) · shared_temp_resource_contention 22/200(11.0 %) · clock_boundary_rounding 21/200(10.5 %) · uninitialized_buffer_flake 17/200(8.5 %) · seed_dependent_rare_fault 16/200(8.0 %) · two_event_interaction_bug 16/200(8.0 %) · intermittent_bus_drop 13/200(6.5 %) · three_event_min_repro 11/200(5.5 %) · retry_masks_real_bug 37/200(18.5 %) |
| ddmin 최소 반례 | 원본 → 최소·축소율·호출 | ddmin 261회 전부 1-최소 검증 · 서명 일치 261/261 · 분류 261/261 · 원본 평균 45.364 → 최소 평균 1.889 (**평균 축소율 95.845 %**) · 오라클 호출 합 14,287(평균 54.739) · 한 이벤트 9회(축소 97.647~97.619 %) · 두 이벤트 60~72회 · 세 이벤트 121회(축소 94.0 %) |
| 안정 재현 · 시드 | 새 환경 시드 재주입 | 최소 반례를 새 환경 시드 200개로 다시 주입 → **52,200/52,200 재현** · 같은 시드 재실행 동일 2,600/2,600 · 같은 시드 정상 대조 오탐 0/2,600 |
| 의도된 한계 | 초희귀 1/5000 비트플립 | background_bitflip_rare_unseen — 재현 **0/200**, ddmin·분류 0회(200회 시행이 못 보는 재현율) |
| 합계 · 게이트 | 계약 | **731/731 PASS** (model 164 · ddmin 35 · normal 30 · scenario 425 · contract 69 · replay 8) · 단위 테스트 193개 |

핵심 교훈: ① 같은 시드는 같은 결과를 낸다(2,600/2,600) — 실패 시드를 잡으면 재현된다. ② ddmin 최소 반례는 새 환경 시드 200개에서도 52,200/52,200 재현되는 안정 반례이고, 재현율(5.5~18.5 %)과 안정 재현율(100 %)은 다른 숫자다. ③ 축소율은 길이가 아니라 핵심 이벤트 수가 정한다 — 1개면 호출 9회, 3개면 121회다. ④ 재시도가 덮은 실패는 스위트에서 보이지 않는다 — retry_masks_real_bug 는 스위트 표시 실패 0/200, 재시도 끈 진단 재실행 재현 37/200. ⑤ 양성 변동(2 ms 지터 ≤ 한계 5 ms, 콜백 A → B)은 정상 600회 오탐 0으로 구분된다. ⑥ 최소 반례의 잔여 이벤트 서명으로 12종을 261/261 분류했다. ⑦ 1/5000 비트플립은 200회에서 0/200 — 너무 희귀한 플레이키는 재현 시행이 못 본다. 한계: 실제 차량·실제 CI 인프라·상용 테스트 프레임워크가 아니라 표준 라이브러리 합성 시뮬레이션이고 확률·임계·트레이스 길이는 합성 값이다. 실패 조건은 이벤트 트레이스 위의 합성 오라클(선행 관계 6 · 동시 존재 4 · 단일 3)이고 실제 코드 타이밍·메모리·스케줄러는 모델링하지 않았다. ddmin 은 이벤트 부분집합 축소만 하고 코드 diff 축소·실행 순서 셔플링·테스트 격리 실험은 넣지 않았다. 배경 비트플립은 의도된 한계(0/200)이고 병렬 실행 경합·네트워크 지연 같은 축은 이번 편에 넣지 않았다. 다음 편 후보: 테스트 실행 순서 셔플링·격리 실험(polluter/victim 짝 찾기), 코드 diff 축소(라인 단위 ddmin), 병렬 워커 경합·리소스 락 플레이키, 플레이키 이력 저장소와 재발 추적.

## 63. 가상 CAN→게이트웨이(E2E)→SOME/IP→UDS/DTC 크로스 도메인 결함 전파·복구 (차량 SW QA #11)

```bash
python3 experiments/vehicle_sw/cross_domain_e2e/cross_sim.py \
    --json reports/vehicle-sw-cross11/run.json   # ~29.3 s
python3 experiments/vehicle_sw/cross_domain_e2e/gate_cross11.py \
    --from-json reports/vehicle-sw-cross11/run.json \
    --gate-json reports/vehicle-sw-cross11/gate.json \
    --txt reports/vehicle-sw-cross11/gate-run.txt   # 536/536 PASS (model 118 · normal 53 · scenario 228 · contract 127 · replay 10)
python3 -m pytest tests/unit/test_cross_domain_e2e.py -q                # 227 passed
```

차량 SW QA 시리즈의 열한 번째 실험이다. 실제 차량·게이트웨이 ECU·CAN/Ethernet 하드웨어·AUTOSAR 스택 없이 표준 라이브러리만으로 가상 크로스 도메인 통합 파이프라인을 만들고 도메인 간 결함 전파·복구를 측정했다. 경로는 CAN 센서 → 게이트웨이(E2E 보호·매핑·송신 큐·DTC·UDS 서버) → SOME/IP → 컨슈머(상관 시각·범위·품질·타임아웃·유실률 감독)다. CAN 프레임은 `0x180` 8바이트(16비트 시퀀스 · raw 차속 0.01 km/h/LSB · E2E 4비트 카운터+alive · E2E CRC-8 SAE-J1850 · CAN CRC-16 CCITT-FALSE), SOME/IP 이벤트는 16바이트 헤더+16바이트 페이로드, UDS 는 `19 02` ReadDTCInformation·`14` ClearDiagnosticInformation 이다. 고정 시드(SplitMix64 · 20261235)로 정상 흐름 3갈래 × 200회, 결함 전파 시나리오 12종 × 200회 + 의도된 한계 1종 × 200회 + 같은 시드 정상 대조 200회/종을 돌렸다.

| 시나리오 | 결함 주입 | 탐지 | 격리·복구 | 첫 탐지 ms (min~med~max) | 전파 ms | 복구 ms | 대조 오탐 |
|---|---|---|---|---|---|---|---|
| can_drop_propagates_to_dtc | 300~600 ms CAN 송신 중단 | 200/200 | 200·200 | 26~30~35 | 32 | 16 | 0/200 |
| can_crc_error_blocked_at_gw | 300~600 ms CAN CRC-16 1비트 반전 | 200/200 | 200·200 | 20~25~29 | 26 | 26 | 0/200 |
| e2e_counter_stuck_to_someip_degrade | 300~600 ms E2E 카운터 고착(델타 0) | 200/200 | 200·200 | 10~14~19 | 16 | 26 | 0/200 |
| gw_queue_overflow_latency_spike | 300~420 ms 이더넷 송신 정체(120 ms) | 200/200 | 200·200 | 78~83~88 | 56 | 117 | 0/200 |
| gw_mapping_scale_bug | 300~600 ms 매핑 배율 ×10 | 200/200 | 200·200 | 0~4~9 | 6 | 16 | 0/200 |
| someip_timeout_triggers_safe_state | 300~600 ms 이벤트 전량 유실 | 200/200 | 200·200 | 51~56~60 | 56 | 5 | 0/200 |
| uds_read_dtc_during_active_fault | 고장 중 t=400 `19 02 FF` | 200/200 | 200·200 | 100~100~100 | 32 | 16 | 0/200 |
| uds_clear_rejected_until_healed | 고장 중 `14` → 거부, 치유 뒤 `14` → 수락 | 200/200 | 200·200 | 150~150~150 | 32 | 16 | 0/200 |
| compound_can_jitter_plus_someip_drop | CAN 주기 10→28 ms + SOME/IP 50 % 유실 | 200/200 | 200·200 | 28~33~37 | 117 | 94 | 0/200 |
| clock_skew_breaks_correlation_id | 게이트웨이 시계 +150 ms | 200/200 | 200·200 | 1~6~11 | 6 | 16 | 0/200 |
| partial_recovery_stale_flag | CAN 복구 뒤 STALE 품질 래치 고착 | 200/200 | 200·200 | 100~105~109 | 32 | 16 | 0/200 |
| reboot_clears_transient_keeps_confirmed_dtc | 미확정·확정 DTC 뒤 재부팅 2회 | 200/200 | 200·200 | 110~110~110 | 26 | 26 | 0/200 |
| mapping_bias_within_tolerance_unseen (한계) | 매핑 +1 % 이득 편향 | **0/200** | 200·200 | — | — | — | 0/200 |

`pipeline.py` 는 CRC-16/CCITT-FALSE(`123456789`→`29B1`) · CRC-8/SAE-J1850(`123456789`→`4B`) · CAN 프레임(seq `1234`·raw 6000·counter 5 → `3412701715EF2513`, CRC-16만 반전하면 CAN CRC 실패·E2E 통과, E2E CRC만 반전하면 그 반대) · SOME/IP 이벤트(32B `1234800100000018001100070101020000001234000003E81770000500002345`) · DTC 13종(게이트웨이 7 · 컨슈머 6) · UDS(`1902FF` · `5902FFC100012F` · `5902FFC1000208` · `5902FF` · `14FFFFFF` · `7F1422` · `54`) · `DtcStore`(활성 0x27 → 50 ms 유지 확정 0x2F → 치유 0x28 → pending 500 ms 에이징 → 재부팅이 미확정 삭제·확정 0x08 유지 → `14` 활성 중 거부·치유 뒤 수락) · `GatewayEcu`(CRC 3연속·E2E 2연속·35 ms 타임아웃·20 ms 간격 예산·큐 8칸·매핑 범위 클램프·타임아웃 해제 프레임 카운터 재동기·STALE 지연 감시·UDS 서버) · `ConsumerEcu`(상관 나이 0~250 ms·범위 0~250 km/h·DEGRADED/STALE/SAFE·60 ms 타임아웃·100 ms 창 유실률)를 제공한다.

| 갈래 | 무엇을 쟀나 | 실측 (2026-12-25, Linux x86_64 · 4 vCPU · CPython 3.12.16 · 고정 시드 20261235 · 합성 시뮬레이션 · 실행 약 29.3초) |
|---|---|---|
| 정상 3갈래 × 200회 | 오탐·여유 | normal_steady_cruise · normal_speed_ramp_with_benign_jitter(간격 8~12 ms·지연 2~40 ms) · normal_counter_wrap_and_single_drop → **0/600 (0.0 %, Wilson 95 % 상한 0.6362 %)** · 프레임 71,239 · 이벤트 70,800 · UDS `19 02 FF` 7,200회 전부 `5902FF` · 최대 간격 20 ms(예산 20) · 최대 지연 40 ms(예산 50) · 여유 0·10 ms · 큐 최대 5(8칸) · 최대 상관 나이 40 ms(250) · 카운터 랩 4,200 · 허용 단일 드롭 800 |
| 즉시 검증 결함 | 1~29 ms 문 | clock_skew_breaks_correlation_id 6 ms(1~11, 상관 거부 30회) · gw_mapping_scale_bug 4 ms(0~9, 게이트웨이 0xC10005 → 컨슈머 0xC20003, 범위 거부 30회) · e2e_counter_stuck 14 ms(10~19 → DEGRADED 0xC20004) · can_crc_error 25 ms(20~29, 오염 프레임 0장 전달) · can_drop 30 ms(26~35 → STALE 0xC20006) — 전부 200/200 탐지·격리·복구 |
| 타이머·큐 결함 | 33~150 ms 문 | compound_can_jitter 33 ms 첫 탐지(28~37) → 유실률 완료 117 ms(94~121) · someip_timeout 56 ms(51~60) · gw_queue_overflow 83 ms(78~88, 최대 지연 117(112~122) ms, 오버플로 4~5장, 컨슈머 타임아웃 56 ms) · uds_read 100 ms · partial_recovery_stale_flag 105 ms(100~109, 부분 복구 600 ms 기준) · reboot 110 ms · uds_clear 150 ms |
| 의도된 한계 | 매핑 +1 % 이득 편향 | mapping_bias_within_tolerance_unseen — 탐지 **0/200**(Wilson 상한 1.8845 %), 60 km/h → 60.6 km/h, 최대 편향 **1.0 %**, 최종 NOMINAL |
| 합계 · 게이트 | 탐지·격리·복구·계약 | 탐지 12종 × 200회 = **2,400/2,400 (100.0 %)** · 격리 **2,400** · 복구 **2,400** · 한계 1종 0/200 · 같은 시드 대조 오탐 **0/2,600** · 첫 탐지 중앙값의 중앙 44.5 ms(0~150) · 전파 32.0 ms · 복구 16.0 ms · 제어 적용 0회 · **536/536 PASS**(model 118 · normal 53 · scenario 228 · contract 127 · replay 10) · 단위 테스트 227 |

핵심 교훈: ① **도메인마다 탐지 문이 다르다** — 게이트웨이는 2연속 E2E(10~19 ms)·3연속 CAN CRC(20~29 ms)·35 ms 타임아웃(26~35 ms)·20 ms 간격 예산(28~37 ms)·큐 8칸(78~88 ms), 컨슈머는 상관 시각(1~11 ms)·60 ms 타임아웃(51~60 ms)·100 ms 창 유실률(94~121 ms)에서 울린다. ② **격리는 게이트웨이에서 끝난다** — CRC/E2E 실패 프레임은 이더넷으로 0장, 매핑 범위 밖 값은 SAFE·0 km/h 클램프로 내보내고 컨슈머도 범위 검사로 제어 적용 0회다. ③ **타임아웃 뒤 카운터는 재동기한다** — 끊겼다 돌아온 프레임의 카운터 점프를 재동기 1장으로 흡수하지 않으면 정상 복구마다 E2E DTC 가 거짓으로 선다. ④ **재부팅은 미확정만 지운다** — 30 ms 오류는 pending 뿐이라 재부팅이 지우고, 50 ms 이상 오류는 confirmed 0x08 로 남아 `5902FFC1000208` 로 읽힌다. 활성 중 `14` 는 `7F1422`, 치유 뒤 `14` 는 `54`다. ⑤ **부분 복구는 복구가 아니다** — CAN 이 돌아와도 STALE 품질 래치가 남으면 컨슈머는 SAFE 이고, 정상 5프레임·타임아웃 해제 100 ms 뒤에도 STALE 이면 복구 감시가 0xC10007 로 잡는다. ⑥ **+1 % 매핑 편향은 못 본다** — 범위·상관·타임아웃·유실률 어느 문에도 안 걸려 의도된 한계(0/200)로 고정했다. 한계: 실제 차량·게이트웨이 ECU·CAN/Ethernet 하드웨어·AUTOSAR 스택이 아니라 표준 라이브러리 합성 시뮬레이션이고 임계·시간 상수·DTC·UDS 응답 코드는 합성 값이다. CAN 은 클래식 8바이트 1프레임만, SOME/IP 는 이벤트 통지 1종만 다루며 SD·메서드·TCP·TP 분할이 없고, 게이트웨이 1대·송신 큐 1개·컨슈머 1대다. E2E 는 CRC-8·4비트 카운터·MaxDeltaCounter 2 로 단순화했고 AUTOSAR E2E 적합성 인증이 아니다. 랜덤 퍼징·다중 결함 동시 주입은 이번 편에 넣지 않았다. 다음 편 후보: SOME/IP 페이로드 위 E2E 보호, 다중 컨슈머 팬아웃, 게이트웨이 라우팅 표 오염, UDS 세션·보안 접근 제어와 DTC 스냅샷·확장 데이터.

## 64. 차량 SW #1~#11 통합 회귀 매트릭스와 총결산 (차량 SW QA #12)

```bash
python3 experiments/vehicle_sw/regression_matrix_summary/run_matrix.py \
    --json reports/vehicle-sw-summary12/run.json   # ~0.2 s
python3 experiments/vehicle_sw/regression_matrix_summary/gate_summary12.py \
    --from-json reports/vehicle-sw-summary12/run.json \
    --gate-json reports/vehicle-sw-summary12/gate.json \
    --txt reports/vehicle-sw-summary12/gate-run.txt   # 333/333 PASS (contract 10 · traceability 108 · coverage 136 · performance 19 · determinism 8 · aggregate 47 · replay 5)
python3 -m pytest tests/unit/test_regression_matrix_summary.py -q   # 106 passed
```

차량 SW QA 시리즈의 열두 번째 편이자 10/10 최종 완결편·총결산이다. 새 시뮬레이션을 더하지 않고 `experiments/vehicle_sw/*` 11개 모듈의 README·시뮬레이션 정의·게이트·단위 테스트·커밋 이력을 저장소 파일에서 직접 읽어 하나의 통합 회귀 매트릭스로 묶었다. `matrix.py` 는 README 제목 `차량 SW QA #N` 으로 11개 모듈(+자기 #12)을 발견하고, README 실측 절에서 시드·게이트 합계·그룹·단위 테스트·정상 오탐·탐지·복구·대조 오탐·실행 시간·고정 벡터를 파싱한다. 시나리오 정의(`SCENARIOS`/`PATTERNS`/`SCENARIO_SPECS`)에서 시나리오 키와 의도된 한계 키를 읽고, 테스트 모듈의 `def test_*` × `parametrize` 인자 수로 pytest 수집 수를 세고, `.git/logs/HEAD` 에서 기능 커밋 SHA·제목을 확인한다. 두 번 빌드한 다이제스트가 같은지(결정론 재현성), 44개 파일 1.48 MB 를 약 0.13초에 파싱하는지(성능), 11개 모듈의 시드가 20261225~20261235 로 연속인지(추적성), 총계약(게이트 3,381 · 단위 테스트 1,333 · 시나리오 145)이 맞는지(게이트 집계)를 333개 검사로 채점한다.

| # | 모듈 | 시드 | 시나리오 | 한계 | 탐지·재현 | 복구 | 게이트 | 테스트 | 실행(초) |
|---|---|---|---:|---:|---|---|---|---:|---:|
| 1 | can_fault_injection | 20261225 | 7 | 0 | 1,400/1,400 (100.0 %) | — | 38/38 | 29 | 13.0 |
| 2 | uds_diagnostics | 20261226 | 17 | 0 | 3,400/3,400 (100.0 %) | — | 90/90 | 75 | 0.26 |
| 3 | e2e_protection | 20261227 | 14 | 2 | 2,400/2,400 (100.0 %) | — | 115/115 | 69 | 5.1 |
| 4 | ota_rollback | 20261228 | 12 | 1 | 2,400/2,400 (100.0 %) | 2,200/2,400 (91.6667 %) | 106/106 | 93 | 13.4 |
| 5 | someip_sd | 20261229 | 15 | 1 | 2,800/2,800 (100.0 %) | 2,800/2,800 (100.0 %) | 176/176 | 147 | 1.6 |
| 6 | power_state_machine | 20261230 | 13 | 1 | 2,400/2,400 (100.0 %) | 2,400/2,400 (100.0 %) | 220/220 | 116 | 0.5 |
| 7 | time_sync_gptp | 20261231 | 13 | 1 | 2,400/2,400 (100.0 %) | 2,400/2,400 (100.0 %) | 242/242 | 124 | 12.8 |
| 8 | hil_sensor_plausibility | 20261232 | 15 | 1 | 2,800/2,800 (100.0 %) | 2,800/2,800 (100.0 %) | 502/502 | 140 | 63.0 |
| 9 | ftti_safety_budget | 20261233 | 13 | 1 | 2,400/2,400 (100.0 %) | 2,400/2,400 (100.0 %) | 625/625 | 120 | 27.5 |
| 10 | flaky_delta_debug | 20261234 | 13 | 1 | 261/2,400 (10.875 %) | — | 731/731 | 193 | 4.2 |
| 11 | cross_domain_e2e | 20261235 | 13 | 1 | 2,400/2,400 (100.0 %) | 2,400/2,400 (100.0 %) | 536/536 | 227 | 29.3 |

| 갈래 | 무엇을 쟀나 | 실측 (2026-12-25, Linux x86_64 · 4 vCPU · CPython 3.12.16 · 저장소 파일 파싱) |
|---|---|---|
| 총결산 | 11개 모듈 합계 | 시나리오 **145종**(탐지 대상 136 · 의도된 한계 10) · 한계 시행 2,000회(탐지 200 온 #4 · 미탐 1,800) · 결함 시행 **27,200회** |
| 안전 집계 | 정상·대조·탐지·복구 | 정상 오탐 **0/6,000** · 대조 오탐 **0/27,600** · 탐지 **24,800/24,800 (100.0 %)** · 플레이키 재현 **261/2,400 (10.875 %)** · 복구 **17,400/17,600 (98.8636 %)** · 자동 복구 대상 17,400/17,400 (100.0 %) |
| 게이트 합계 | 11개 게이트 | **3,381/3,381 PASS** — 12그룹(codec 250 · scenario 1,630 · contract 462 · model 368 · normal 294 · protocol 162 · monitor 118 · ddmin 35 · replay 34 · control 17 · isotp 9 · adapter 2) · 단위 테스트 **1,333개** |
| 성능 | 파싱·시뮬레이션 시간 | 파싱 44파일 1,475,333바이트 약 0.13초(예산 30초) · 시뮬레이션 실행 합 170.66초 · 최대 #8 63.0초(예산 300초) |
| 결정론 | 두 번 빌드 다이제스트 | `8ad4a2117a0b…f44af` 일치(modules+totals+traceability+coverage) · 모듈 순서 1..11 · 시나리오 키 145 |
| #12 게이트 | 통합 매트릭스 계약 | **333/333 PASS** — contract 10 · traceability 108 · coverage 136 · performance 19 · determinism 8 · aggregate 47 · replay 5 · 단위 테스트 106개 |

핵심 교훈: ① **추적 사슬은 파일 하나가 아니라 다섯 고리다** — README ↔ 시뮬레이션 시나리오 정의 ↔ 게이트 ↔ 단위 테스트 ↔ 커밋이 11편 모두 이어져야 시드 20261225~20261235·편 번호 1..11 연속성이 성립한다. ② **집계는 다시 계산해 검증한다** — 게이트 replay 그룹은 run.json 의 모듈 행에서 합계·커버리지·게이트 그룹·다이제스트를 다시 계산해 저장값과 대조한다. ③ **탐지율과 재현율은 다른 지표다** — #10 플레이키 261/2,400(10.875 %)은 탐지 100 % 10개 모듈 합계 24,800/24,800 와 섞지 않고 따로 센다. ④ **#4 의 의도된 한계는 탐지 한계가 아니라 복구 한계다** — `double_fault_both_slots_unbootable` 은 탐지 200/200·자동 복구 0/200 이라 전체 복구율 17,400/17,600(98.8636 %)을 만들고, 자동 복구 대상만 보면 17,400/17,400(100.0 %)이다. ⑤ **한계 10종 중 9종은 0/200 미탐이다** — 각 편이 의도한 미탐을 숨기지 않고 한계 시행 1,800회로 따로 고정했다. 한계: 실제 차량·ECU·HIL 실측이 아니라 합성 시뮬레이션 11편의 README·소스·테스트를 읽어 집계한 요약이다. 시뮬레이션을 다시 돌리지 않고 각 편의 실측 기록과 게이트 계약을 대조하므로 기록이 틀리면 요약도 같은 값을 비춘다. 얕은 클론(CI)에서는 `.git/logs/HEAD` 이력이 없어 커밋 대장 SHA 만 검증한다(`traceability.git_history_mode`). 단위 테스트 수집 수는 `def test_*` × `parametrize` 인자 수로 계산하므로 클래스 기반 테스트가 추가되면 다시 맞춰야 한다.

## 65. 2단 열쇠 · 조건부 평균 z² 경계 지도 · 풀링 yt 를 뺀 드리프트 사후 (무선 FW QA #27)

```bash
python3 experiments/wireless/day27/two_stage_key.py \
    --json reports/wireless-day27/run.json   # ~191 s
python3 experiments/wireless/day27/gate27.py --from-json reports/wireless-day27/run.json \
    --json reports/wireless-day27/gate.json --txt reports/wireless-day27/gate-run.txt   # 31/64칸 · 0/8 GREEN · 계약 19/19
python3 -m pytest tests/unit/test_two_stage_key.py -q                                         # 21 passed
```

26편은 지표 산포 트리거(q=0.05, sticky)에서만 풀링 하한을 거는 `EB_X_CF` 로 α drift 7.24 → 4.65 % 를 만들었지만, 트리거가 G2 의 54.5 % 만 덮어 2.5 % 문턱에 닿지 못했다(EB_X_DS 5/8 스탠딩, 게이트 31/64칸). 27편은 26편 README 가 남긴 세 갈래를 같은 고정 시드 합성 스트림(9개 시나리오 × 30,000회, 실장비 측정 아님)으로 잰다.

① **2단 열쇠(`EB_X_2K`)** — 1단 산포 트리거를 q=0.10 으로 넓히고, 2단에 평균(z²) 풀링 조건부 기울기 스크린(q=0.05)을 두 번째 열쇠로 건다. 두 열쇠가 모두 켜진 스트림(열람별 sticky)에만 `ρ̃_j ← max(ρ̃_j, ρ20)` 하한. 커버리지 sticky(열람 2..7): 1단 G2 71.9 % · G1 41.4 % → 두 열쇠 **G2 55.0 % · G1 19.6 % · B1 8.3 % · B4 24.1 %**(평균 스크린 단독 57.9 %). 결과 G2 **4.64 %** · G1 0.98 % · G3 2.26 % · B1 **89.6 %** · B4 **66.9 %** — EB_X_CF(4.65 / 89.5 / 67.4)와 0.5 %p 이내 동률(4/8). 스크린 문턱 스윕(q=0.05/0.10/0.20): G2 4.6/4.2/4.0 %, B1 89.6/89.2/88.9 %. 하한을 ρ20+0.001 로 올린 `EB_X_2K_M` 은 G2 3.97 % · B1 88.2 % · B4 60.2 %(4/8).

② **조건부 평균 z² 경계 지도(`EB_X_CM`)** — 켜짐/꺼짐 대신, 열람별 안정 앙상블의 S_mean 중앙값(q50)에서 가중치 0, q95 문턱에서 1 이 되는 선형 사상 `w(S_mean)` 으로 하한의 세기를 정한다: `ρ̃_j ← max(ρ̃_j, ρ20·w)`(열람 2..7 max, sticky). 평균 w: G0 0.33 · G1 0.60 · G2 0.84 · B1 0.37 · B4 0.71 · G3 1.00(33 % → 100 %, w=1 비율 G2 57.9 % · G1 21.4 % · B1 10.0 %). 결과 G2 **3.37 %** · G1 0.87 % · G3 2.14 % · B1 **88.0 %** · B4 **62.5 %**(4/8) — EB_X_CF 보다 α drift 를 1.3 %p 더 깎으면서 B1 을 88 % 지킨다. 상단 문턱 스윕(q_top 0.05/0.10/0.20): G2 3.4/3.1/3.0 %, B1 88.0/87.3/86.4 %. 상단을 ρ20+0.001 로 올린 `EB_X_CM_M` 은 G2 **2.13 %** 로 2.5 % 문턱을 넘지만(5/8) B4 가 **41.5 %** 로 무너진다(EB_X_CF 67.4 %).

③ **풀링 yt 를 뺀 드리프트 사후(`EB_X_PD`)** — 26편 `EB_X_DR` 의 스트림 우도 `u_j = max(log φ_time^(−j) − mt, log φ_cross^(−j) − mc)` 에서 12지표 풀링 시간 분산 `yt` 를 뺀다. 지표 j 자신의 교차 산포 `yc_j`(다른 11지표의 중앙값 주변 z²)만으로 `u_j = log yc_j − mc` 를 만들고, 안정 정규 `N(mu0, vu0)` 대 드리프트 슬랩(드리프트 블록 1,200 스트림, 14,400 표본/열람)의 결합 우도비 `Σ_j log f_d/f_s` 로 스트림 사후 P_D 를 구해 `ρ̃ = (1−P_D)ρ_S + P_D ρ_D` 로 섞는다. P_D≥0.5(열람 7): G2 **83.5 %** · G1 4.8 % · B1 21.2 % · B4 20.9 %(EB_X_DR G2 80.7 % · G1 3.3 % · B1 16.1 % · B4 15.9 %). 결과 G2 **3.08 %**(EB_X_DR 4.30 %)지만 B1 **77.8 %**(86.3 %) · B4 **59.1 %**(64.5 %)로 함께 빠진다(4/8). 중앙값 ρ_s 0.0036 → ρ_pd 0.0044 (G2, 열람 7).

| 갈래 | 무엇을 쟀나 | 실측 (2026-12-26, Linux x86_64 · 4 vCPU · CPython 3.12.16 · numpy 2.5.4 · 고정 시드 20261223+ · 합성 스트림) |
|---|---|---|
| EB_X_2K | 2단 열쇠 sticky 커버리지 · 차단/검출 | G2 71.9→**55.0 %** · G1 19.6 % · B1 8.3 % → G2 **4.64 %**, G3 2.26 %, B1 **89.6 %**, B4 **66.9 %**, G1 0.98 % (4/8) |
| EB_X_CM | 경계 지도 평균 w · 차단/검출 | w G0 0.33 · G1 0.60 · G2 0.84 · B1 0.37 · B4 0.71 → G2 **3.37 %**, G3 2.14 %, B1 **88.0 %**, B4 **62.5 %**, G1 0.87 % (4/8) |
| EB_X_PD | P_D≥0.5 (열람 7) · 차단/검출 | G2 **83.5 %** · G1 4.8 % · B1 21.2 % → G2 **3.08 %**, G3 2.31 %, B1 **77.8 %**, B4 **59.1 %** (4/8) |
| EB_X_2K_M | 2단 열쇠 + 하한 ρ20+0.001 | G2 3.97 % · G1 0.85 % · G3 2.20 % · B1 88.2 % · B4 60.2 % (4/8) |
| EB_X_CM_M | 경계 지도 + 상단 ρ20+0.001 | G2 **2.13 %** · G1 0.23 % · G3 2.03 % · B1 81.9 % · B4 **41.5 %** (5/8) |
| 게이트 | `gate27.py` 8규칙 × 8기준 + 계약 19개 | **31/64칸 · 0/8 GREEN** (i.i.d. 18/24 · 비정상 13/40) · 스탠딩 EB_X_DS 5/8 · 계약 **19/19 GREEN** · 단위 테스트 21개 |
| 신뢰도 | 통합 오탐·검출·PPV | EB_X 3.40/46.8/93.2 · EB_X_2K 1.97/43.3/95.7 · EB_X_CM 1.59/41.3/96.3 · EB_X_PD 1.57/37.7/96.0 · EB_X_CF 1.99/43.4/95.6 · EB_X_DR 1.90/41.6/95.6 · EB_X_DS 1.14/37.6/97.1 % |
| 스윕 | 드리프트 σ0.60 / 버스트 λ0.30 / 램프 p_end 8 % | EB_X 17.2/27.1/69.5 · EB_X_2K 10.7/14.1/67.0 · EB_X_CM 8.6/13.8/62.4 · EB_X_PD 9.1/13.7/58.9 · EB_X_DS 6.0/7.9/53.9 % |

`two_stage_key.py` 는 #26 `mean_flag_arrays` 와 같은 평균(z²) 통계([1]) 기준 평균 스크린 플래그(`mean_screen_flags`)를 쓰고, 2단 열쇠·연속 가중치 지도(`map_weight_arrays`)·교차 전용 드리프트 사후(`cross_log_excl`·`fit_cross_pd`·`cross_pd_posterior`)를 새로 구현한다. `gate27.py` 는 8규칙×8기준 점수판에 더해 이번 편의 수치 계약 19개(2단 열쇠 커버리지 ⊆ 1단, EB_X_2K ≈ EB_X_CF 동률, EB_X_CM 의 G2 개선·B1/B4 보존, 교차 전용 P_D 의 G2/G1 선택도, EB_X_PD 의 B1 하락, EB_X_CM_M 의 문턱 통과·B4 붕괴 등)를 검산하고 하나라도 깨지면 종료 코드 1을 낸다. 핵심 교훈: ① **2단 열쇠로는 커버리지가 안 늘어난다** — 1단 q=0.10 은 G2 71.9 % 를 덮지만 2단 평균 스크린과의 교집합은 55.0 % 로 평균 스크린 하나(57.9 %)와 사실상 같아 EB_X_CF 와 동률(4.64 vs 4.65 %)이다. ② **연속 지도는 ρ20 하한의 세기를 S_mean 에 맡겨 α drift 를 4.65 → 3.37 % 로 낮추지만**, 하한 위로 margin 을 얹는 순간(EB_X_CM_M) 2.13 % 로 문턱을 넘는 대가로 점진 회귀 B4 가 41.5 % 로 무너진다 — 평균 스크린은 B4(램프)도 드리프트처럼 크게 본다. ③ **풀링 yt 를 빼면 선택도가 아니라 민감도가 오른다** — 교차 전용 P_D 는 G2 83.5 %(EB_X_DR 80.7 %)지만 B1 21.2 %(16.1 %)로 함께 커져 G2 3.08 % · B1 77.8 % 로 EB_X_DR 과 맞바꿈이다. 한계: 하한 ρ20 자체가 EB_X_PF(2.9 %) 수준이라 전부 덮어도 2.5 % 는 margin 없이 못 넘고, 8칸 중 miss 급성·miss 점진·savings 세 칸은 EB-X 계열 공통의 벽으로 남는다. 다음 편(#28) 후보: margin 없는 문턱을 넘기는 다른 경계 — 지표별 ρ̃ 상한·하한 비대칭, 또는 버스트 스위치와 드리프트 스크린의 역할 분리.

## 66. SOME/IP 페이로드 위 E2E 보호(DataID·16비트 카운터·CRC-32)와 다중 컨슈머 팬아웃 결함 주입 (차량 SW QA #13)

```bash
python3 experiments/vehicle_sw/someip_e2e_fanout/fanout_sim.py \
    --json reports/vehicle-sw-fanout13/run.json   # ~36.2 s
python3 experiments/vehicle_sw/someip_e2e_fanout/gate_fanout13.py \
    --from-json reports/vehicle-sw-fanout13/run.json \
    --gate-json reports/vehicle-sw-fanout13/gate.json \
    --txt reports/vehicle-sw-fanout13/gate-run.txt   # 676/676 PASS (model 100 · normal 85 · scenario 352 · contract 122 · replay 17)
python3 -m pytest tests/unit/test_someip_e2e_fanout.py -q                # 277 passed
```

차량 SW QA 시리즈의 열세 번째 실험이다. 실제 차량·ECU·이더넷 스택·AUTOSAR E2E Library 없이 표준 라이브러리만으로 SOME/IP 이벤트 통지 페이로드 위에 E2E 보호(DataID · 16비트 카운터 · CRC-32)를 얹고, 한 프로바이더의 이벤트를 컨슈머 3대(A·B·C)로 복사하는 팬아웃 라우터에 결함을 주입했다. 프레임은 SOME/IP 헤더 16바이트 + E2E 헤더 8바이트(DataID 2 · 카운터 2 · CRC-32 4) + 차량 동역학 데이터 12바이트 = 36바이트다. 컨슈머는 길이 → DataID → CRC-32 → 카운터 델타(1·2 허용, 0 반복, 3 이상 시퀀스 오류) → 범위 순으로 검사하고 오류 1회 WARN · 2연속 SAFE · 정상 3연속에 해제, 시퀀스 오류 3연속이면 재동기한다. 감독관은 세션 단위로 분열 판정 · 값 불일치 · 포트 유실(100 ms 창 50 % 미만) · 큐 오버플로를 잡는다. 고정 시드(SplitMix64 · 20261236)로 정상 흐름 3갈래 × 200회, 결함 시나리오 12종 × 200회 + 의도된 한계 1종 × 200회 + 같은 시드 정상 대조 200회/종을 돌렸다.

| 시나리오 | 결함 주입 | 탐지 | 격리·복구 | 영향 | 첫 탐지 ms (min~med~max) | 완료 ms | 복구 ms | 대조 오탐 |
|---|---|---|---:|---:|---|---:|---:|---:|
| port_a_payload_bitflip_crc | 포트 A 사본 비트 반전 | 200/200 | 200·200 | 1 | 1~6~10 | 6 | 36 | 0/200 |
| all_ports_payload_bitflip_crc | 세 포트 모두 비트 반전 | 200/200 | 200·200 | 3 | 1~5~10 | 5 | 35 | 0/200 |
| port_b_router_loss_sequence | 포트 B 3프레임 중 2프레임 드롭 | 200/200 | 200·200 | 1 | 31~36~40 | 87 | 36 | 0/200 |
| ports_a_c_reorder_sequence | 포트 A·C 프레임 쌍 순서 반전 | 200/200 | 200·200 | 2 | 12~16~21 | 16 | 5 | 0/200 |
| port_a_duplicate_repeated_counter | 포트 A 모든 프레임 중복 배달 | 200/200 | 200·200 | 1 | 2~6~11 | 6 | 5 | 0/200 |
| port_c_cross_event_data_id_mismatch | 포트 C 에 다른 DataID 페이로드 | 200/200 | 200·200 | 1 | 1~6~10 | 6 | 36 | 0/200 |
| consumer_b_stale_counter_restore | 컨슈머 B 카운터 8칸 뒤 NVM 복원 | 200/200 | 200·200 | 1 | 100~105~109 | 105 | 55 | 0/200 |
| provider_restart_counter_reset | 프로바이더 E2E 재초기화(카운터 0) | 200/200 | 200·200 | 3 | 101~106~110 | 106 | 56 | 0/200 |
| provider_truncated_payload_length | 페이로드 20 → 16바이트 잘림 | 200/200 | 200·200 | 3 | 1~6~10 | 6 | 36 | 0/200 |
| port_c_slow_consumer_queue_overflow | 컨슈머 C 130 ms 정지·큐 8칸 포화 | 200/200 | 200·200 | 1 | 50~55~59 | 138 | 57 | 0/200 |
| port_c_e2e_disabled_bitflip_divergence | C E2E 꺼짐 + 비트 반전 | 200/200 | 200·200 | 1 | 31~36~40 | 36 | — | 0/200 |
| all_ports_e2e_valid_range_violation | E2E 유효·400 km/h 범위 이탈 | 200/200 | 200·200 | 3 | 1~6~10 | 6 | 26 | 0/200 |
| provider_scale_bias_valid_e2e (한계) | 프로바이더 +2.5 % 배율 오차 | **0/200** | 200·200 | 0 | — | — | — | 0/200 |

`e2e_fanout.py` 는 CRC-32/ISO-HDLC(`123456789`→`CBF43926`) · 동역학 12바이트(`1770FB5000FA0C030003E800`) · E2E 페이로드 20바이트(`1A130005CECEF1DB1770FB5000FA0C030003E800`, DataID `1A13`·카운터 5·CRC `CECEF1DB` = 3,469,668,827, 비트 반전 시 속도 raw 6000 → 4976) · SOME/IP 통지 36바이트(`123480010000001C00210007010102001A130005CECEF1DB1770FB5000FA0C030003E800`, 길이 필드 28, 4바이트 잘림 → 32바이트·페이로드 16바이트) · `E2eReceiver`(수신기 스크립트 16단계 · 카운터 랩 65535→0 · E2E 꺼짐 수용 · 타임아웃 59 ms NOMINAL·60 ms SAFE) · `FanoutRouter`(포트별 큐 8칸 · 지연 1 ms · 틱당 1장 배출 · 정지 창) · `FanoutSupervisor`(30 ms 세션 마감 · 분열 판정 · 값 불일치와 다수결 · 포트 유실 100 ms 창 50 % · 큐 오버플로 · 늦은 판정) · 합성 결함 코드 11종(E101~E107 · E201~E204)을 제공한다.

| 갈래 | 무엇을 쟀나 | 실측 (2026-12-26, Linux x86_64 · 4 vCPU · CPython 3.12.16 · 고정 시드 20261236 · 합성 시뮬레이션 · 실행 약 36.2초) |
|---|---|---|
| 정상 3갈래 × 200회 | 오탐·여유 | normal_nominal_fanout · normal_jitter_single_drop_and_wrap(지터 1~6 ms·포트별 단일 드롭 600·카운터 랩 200) · normal_late_join_and_leave(C 300 ms 구독·800 ms 해지, 다른 이벤트 12,000회 무시) → **0/600 (0.0 %, Wilson 95 % 상한 0.6362 %)** · 프레임 72,000 · 수용 201,037 · 거부 0 · 허용 갭 600 · 카운터 랩 201 · 최대 지연 6 ms(예산 60) · 최대 큐 1 |
| 즉시 검증 결함 | 1~11 ms 문 | port_a_payload_bitflip_crc 6 ms(1~10, 영향 1) · all_ports 5 ms(1~10, 영향 3) · port_a_duplicate 6 ms(2~11) · port_c_cross_event_data_id 6 ms(1~10) · provider_truncated 6 ms(1~10) · all_ports_e2e_valid_range 6 ms(1~10) — 전부 200/200 탐지·격리·복구 |
| 순서·유실·정지 결함 | 16~138 ms 문 | ports_a_c_reorder 16 ms(12~21, 허용 갭 30·시퀀스 오류 15, 복구 5 ms) · port_b_router_loss 36 ms(31~40, 완료 87 ms, 유실 창 기록) · port_c_slow_consumer 55 ms 타임아웃 → 완료 138 ms(138~141, 큐 최대 8·오버플로 1,038장·시행당 5~6장·늦은 판정 8·C 수용 112) · consumer_b_stale_counter 105 ms(100~109, 재동기 1) · provider_restart 106 ms(101~110, 재동기 3) |
| 감독관 단독 탐지 | 값 불일치 | port_c_e2e_disabled_bitflip_divergence 36 ms(31~40) — C 적용 오염 값 6,000건(최대 이탈 18.6182 %), 발산 세션 30/시행, C 자체 결함 기록 0 |
| 의도된 한계 | +2.5 % 배율 오차 | provider_scale_bias_valid_e2e — 탐지 **0/200**(Wilson 상한 1.8845 %), 최대 값 이탈 **2.5091 %**, 사유 0건 |
| 합계 · 게이트 | 탐지·격리·복구·계약 | 탐지 12종 × 200회 = **2,400/2,400 (100.0 %, Wilson 하한 99.8402 %)** · 격리 2,400 · 복구 2,400 · 한계 0/200 · 대조 오탐 **0/2,600** · 재동기 4,200 · 허용 갭 6,000 · 큐 오버플로 1,038 · 값 불일치 적용 6,000 · **676/676 PASS**(model 100 · normal 85 · scenario 352 · contract 122 · replay 17) · 단위 테스트 277 · 대표 시행 추적 66이벤트(301 ms A CRC → 311 ms SAFE → 331 ms 분열 → 601 ms 재동기 → 631 ms NOMINAL) · 재현 다이제스트 `33a6ad15…26f9d9` 일치 |

핵심 교훈: ① **E2E 는 포트 하나에서 끝난다** — 포트 A 사본 비트 반전은 A 만 SAFE(영향 1), 프로바이더 쪽 결함(전 포트 비트 반전·잘림·카운터 초기화·범위 이탈)은 세 컨슈머가 함께 거부(영향 3). ② **재동기 규칙이 없으면 복구가 불가능하다** — 창이 끝나면 카운터가 30칸 점프해 있어 3연속 시퀀스 오류 뒤 재동기하지 않으면 정상 복구가 영원히 오류로 남는다(재동기 뒤 31~40 ms 에 NOMINAL, 대가로 정상 재초기화도 같은 오류). ③ **감독관은 컨슈머가 못 보는 것을 본다** — C 의 E2E 가 꺼지면 C 는 18.6 % 이탈 값을 적용하고도 조용하지만 세션 단위 값 불일치 감독관이 31~40 ms 에 잡는다. 분열 판정은 포트 국소 결함의 지문이다. ④ **유실은 시퀀스보다 먼저 문이 있어야 한다** — 포트 B 3프레임 중 2프레임 드롭은 B 시퀀스 31~40 ms, 감독관 100 ms 창 유실은 82~91 ms. ⑤ **순서가 뒤바뀌면 델타 2 가 먼저 허용된다** — 짝수 칸이 먼저 와 수용되고 뒤따른 칸이 역행으로 거부(허용 갭 30·오류 15). ⑥ **E2E 는 전송 무결성만 본다** — 400 km/h 도 CRC·DataID·카운터를 통과하고 범위 검사만 거부하며, +2.5 % 배율 오차는 세 컨슈머가 같은 값으로 수용한다(한계 0/200). 한계: 실제 차량·ECU·이더넷 스택·AUTOSAR E2E Library 가 아닌 표준 라이브러리 합성 시뮬레이션이고 임계·시간 상수·결함 코드는 합성 값이다. SOME/IP 이벤트 통지 1종·SD/TCP/TP 없음, 컨슈머 3대 고정, E2E 는 DataID·16비트 카운터·CRC-32 만(적합성 인증 아님, 길이 필드·오프셋 단순화). 랜덤 퍼징·다중 결함 동시 주입·구독 그룹 변화는 넣지 않았다. 다음 편 후보: SOME/IP-SD 구독 그룹과 다중 프로바이더, 라우팅 표 오염, UDS 세션·보안 접근 제어, SecOC(CMAC)와 E2E 의 역할 분담.

## 67. 게이트웨이 라우팅 표 오염·필터링 누락·우선순위 역전 결함 주입 (차량 SW QA #14)

```bash
python3 experiments/vehicle_sw/gw_routing_fault/routing_sim.py \
    --json reports/vehicle-sw-gwrouting14/run.json   # ~57.4 s
python3 experiments/vehicle_sw/gw_routing_fault/gate_gwrouting14.py \
    --from-json reports/vehicle-sw-gwrouting14/run.json \
    --gate-json reports/vehicle-sw-gwrouting14/gate.json \
    --txt reports/vehicle-sw-gwrouting14/gate-run.txt   # 703/703 PASS (model 109 · normal 85 · scenario 365 · contract 127 · replay 17)
python3 -m pytest tests/unit/test_gw_routing_fault.py -q                # 265 passed
```

차량 SW QA 시리즈의 열네 번째 실험이다. 실제 차량·중앙 게이트웨이 ECU·AUTOSAR COM 스택 없이 표준 라이브러리만으로 18바이트 가상 게이트웨이 PDU(헤더 8 + 신호 페이로드 8 + CRC-16 2)를 라우팅 표 6행(0x120 BRAKE_REQ·0x121 STEER_ANGLE→ADAS 우선순위 1 안전, 0x220 DOOR_STATUS·0x221 CLIMATE·0x222 SEAT_STATUS→BODY 우선순위 5, 0x320 DIAG_HEARTBEAT→DIAG 우선순위 6)으로 내보내는 중앙 게이트웨이에 결함을 주입했다. 게이트웨이는 msg_id 로 표 행을 찾고 발신 포트 허용 목록 → DLC 8 → 신호 범위 필터를 통과한 프레임만 우선순위 큐 8단(단별 8칸) 공유 이그레스 링크(1 ms 슬롯)에 넣는다. 컨슈머 3대(ADAS 20 ms 예산 · BODY·DIAG 50 ms 예산)는 누출 → 발신 포트 → DLC → 시퀀스 델타(1·2 허용, 0 반복, 3 이상 오류) → 범위를 검사하고 WARN 1회 · SAFE 2연속 · 정상 3연속 해제, 30 ms 타임아웃에 유실을 선언한다. 게이트웨이 감독은 우선순위 역전 · 지연 예산 초과 · 큐 오버플로 · 표 무결성(50 ms 주기 · 위상 25 ms CRC-32 다이제스트 `DA3B5F4F`)을 잡는다. 고정 시드(SplitMix64 · 20261237)로 정상 흐름 3갈래 × 200회, 결함 시나리오 12종 × 200회 + 의도된 한계 1종 × 200회 + 같은 시드 정상 대조 200회/종을 돌렸다.

| 시나리오 | 결함 주입 | 탐지 | 격리·복구 | 영향 | 첫 탐지 ms (min~med~max) | 완료 ms | 복구 ms | 대조 오탐 |
|---|---|---|---:|---:|---|---:|---:|---:|
| route_poison_steer_to_body | 0x121 다음 홉 ADAS→BODY | 200/200 | 200·200 | 2 | 1~5~10 | 25 | 30 | 0/200 |
| route_poison_brake_mirror_duplicate | 0x120 미러 행 추가(dst BODY) | 200/200 | 200·200 | 1 | 2~7.5~11 | 25 | 27.5 | 0/200 |
| route_poison_swap_brake_door | 0x120↔0x220 다음 홉 맞바꿈 | 200/200 | 200·200 | 2 | 1~3~6 | 28 | 27 | 0/200 |
| route_poison_source_field | 0x120 발신 포트 필드 PT→BD | 200/200 | 200·200 | 1 | 21~25~25 | 26 | 50 | 0/200 |
| route_poison_diag_hb_to_adas | 0x320 다음 홉 DIAG→ADAS | 200/200 | 200·200 | 2 | 1~5~10 | 25 | 30 | 0/200 |
| filter_omit_range_brake_pct | 범위 필터 누락 + brake_pct 250 | 200/200 | 200·200 | 1 | 1~6.5~10 | 6.5 | 2 | 0/200 |
| filter_omit_dlc_check | DLC 필터 누락 + DLC 6 | 200/200 | 200·200 | 1 | 1~5~10 | 5 | 2 | 0/200 |
| filter_omit_source_allowlist | 발신 필터 누락 + BD 0x120 위장 | 200/200 | 200·200 | 1 | 1~5~10 | 5 | 3 | 0/200 |
| filter_omit_range_climate_temp | 범위 필터 누락 + temp_raw 900 | 200/200 | 200·200 | 1 | 1~6~10 | 6 | 2 | 0/200 |
| priority_inversion_with_body_burst | 스케줄러 역전 + 0x220 폭주(1 ms×30) | 200/200 | 200·200 | 2(최대 3) | 0~3~7 | 30 | 5 | 0/200 |
| priority_inversion_phase_collision | 위상 충돌 + 스케줄러 역전 | 200/200 | 200·200 | 1 | 0~3~8 | 3 | 10 | 0/200 |
| priority_poison_safety_demoted_with_burst | 표의 안전 우선순위 1→7 + 0x220 폭주 | 200/200 | 200·200 | 2 | 0~2~7 | 53 | 18 | 0/200 |
| priority_inversion_staggered_no_burst (한계) | 스케줄러 역전 단독(위상 엇갈림) | **0/200** | 200·200 | 0 | — | — | — | 0/200 |

`gw_routing.py` 는 CRC-16/CCITT-FALSE(`123456789`→`29B1`) · CRC-32/ISO-HDLC(`123456789`→`CBF43926`) · 18바이트 PDU(`0001200005010801001800B4000300007407`, msg `0x120`·seq 5·priority 1·DLC 8·flags `01`·신호 24·180·3, 조향각 `0101210007010801FB2E0032012C0000F134` 는 −1234·50·300) · 골든 라우팅 표 6행과 `RouteTable`(lookup·정규 직렬화 405자·다이제스트 `DA3B5F4F`) · `EgressScheduler`(정상 `BRAKE_REQ→DOOR_STATUS→DIAG_HEARTBEAT` · 역전 `DIAG_HEARTBEAT→DOOR_STATUS→BRAKE_REQ` · 안전 대기 수 · 9장째 오버플로 · 건강 깊이 전체/단별) · `GatewaySupervisor`(역전·지연 예산·오버플로·표 무결성·10 ms 이상 래치) · `EgressConsumer`(경계 18단계·타임아웃 129 ms NOMINAL·130 ms SAFE·타임아웃 뒤 재동기) · 합성 결함 코드 11종(E301~E307 · E401~E404)을 제공한다.

| 갈래 | 무엇을 쟀나 | 실측 (2026-12-26, Linux x86_64 · 4 vCPU · CPython 3.12.16 · 고정 시드 20261237 · 합성 시뮬레이션 · 실행 약 57.4초) |
|---|---|---|
| 정상 3갈래 × 200회 | 오탐·여유 | staggered(위상 0·2·4·5·6·8 ms → 큐 1·지연 1 ms·프레임 144,000·수용 143,879) · phase_collision(동시 도착 6장 → 큐 6·단별 3·지연 6 ms·수용 143,575) · single_gap_reload(단일 누락 1,200=델타 2 허용·랩 201·표 재적재 200 → 수용 142,679) → **0/600 (0.0 %, Wilson 95 % 상한 0.6362 %)** · 프레임 430,800 · 수용 430,133 · 거부 0 · 허용 갭 1,200 · 카운터 랩 204 · 역전 0 · 지연 위반 0 · 오버플로 0 · 무결성 불일치 0 |
| 표 오염 5종 | 무결성 + 행동 | steer_to_body(누출+유실, 1~10 ms, 영향 2) · mirror_duplicate(BODY 누출만·영향 1) · swap_brake_door(교차 누출·유실·영향 2) · source_field(발신 필터가 정상 프레임 차단 → ADAS 유실만, 첫 탐지 21~25 ms, 복구 50 ms) · diag_hb_to_adas(ADAS 누출·DIAG 유실) — 무결성 불일치 6회/시행(325~575 ms) · 전부 200/200 탐지·격리·복구 |
| 필터 누락 4종 | 소비자 플라우지빌리티 | brake_pct 250(ADAS 범위, 6.5 ms) · DLC 6(ADAS 길이, 5 ms + 창 뒤 시퀀스 오류 1) · BD 0x120 위장(ADAS 발신자, 5 ms) · climate temp_raw 900(BODY 범위, 6 ms) — 무결성 불일치 **0회**, 복구 2~3 ms, 전부 200/200 |
| 우선순위 역전 2종 + 표 오염형 1종 | 역전·지연·오버플로 | with_body_burst(역전 27회·ADAS 지연 위반 522건·최대 31 ms·큐 오버플로 739장=우선순위 5·최대 큐 14·BODY 시퀀스 오류 152/유실 70·DIAG 유실 51/200·재동기 4·복구 5 ms) · phase_collision(역전 120회·지연 6 ms·지연 위반 0·컨슈머 사유 0·영향 ADAS 1대) · safety_demoted(무결성 1회 325 ms·역전 50회·ADAS 지연 위반 1,200건·최대 52 ms·ADAS 유실+시퀀스 오류·DIAG 유실·재동기 11·복구 18 ms) |
| 의도된 한계 | 역전 단독(위상 엇갈림) | priority_inversion_staggered_no_burst — 역전 사건 0·사유 0·탐지 **0/200**(Wilson 상한 1.8845 %) |
| 합계 · 게이트 | 탐지·격리·복구·계약 | 탐지 12종 × 200회 = **2,400/2,400 (100.0 %, Wilson 하한 99.8402 %)** · 격리 2,400 · 복구 2,400 · 한계 0/200 · 대조 오탐 **0/2,600** · 역전 39,496 · 지연 위반 1,722 · 큐 오버플로 739 · 무결성 실패 6,200 · 재동기 4,151 · 허용 갭 139 · **703/703 PASS**(model 109 · normal 85 · scenario 365 · contract 127 · replay 17) · 단위 테스트 265 · 대표 시행 105이벤트(303 ms BODY route_leak → 323 ms ADAS 타임아웃 SAFE → 325 ms 무결성 MISMATCH → 351 ms NOMINAL) · 재현 다이제스트 `79364eda…697a08b` 일치 |

핵심 교훈: ① **표 무결성 검사는 오염만 본다** — 표를 바꾸는 6종은 50 ms 주기 CRC-32 검사가 잡고, 표를 건드리지 않는 필터 누락 4종·스케줄러 역전 2종은 `audit_failures` 0 이다. ② **누출과 유실은 짝을 이룬다** — 다음 홉 변경은 누출+유실(영향 2), 미러는 누출만, 발신 필드 오염은 발신 필터가 정상 프레임을 버려 유실만(그리고 이 경우에만 25 ms 표 검사가 먼저 운다). ③ **필터 누락은 소비자의 마지막 방어선이 잡는다** — 1~10 ms 만에 ADAS·BODY 의 누출·발신자·길이·플라우지빌리티가 걸린다. ④ **우선순위 역전은 부하가 있어야 드러난다** — 폭주 없으면 0/200, 위상 충돌만으로는 역전만 울리고 지연 6 ms·컨슈머 무사, 폭주가 오면 20 ms 예산·30 ms 타임아웃·복구 5 ms 가 드러난다. ⑤ **폭주는 자기 자신과 낮은 우선순위를 함께 문다** — 역전+바디 폭주에서 BODY 는 큐 8칸이 차 739장을 버려 시퀀스 오류·유실(영향 2~3대), 표로 안전을 7 로 떨어뜨리면 진단(6)도 밀려 200/200 유실(영향 2대). ⑥ **표 오염형 역전은 무결성과 행동이 함께 잡는다** — 325 ms 무결성 1회·역전 50회·지연 위반 6건·최대 52 ms, 복구 확인은 다음 주기 검사까지 기다린다. 한계: 실제 차량·게이트웨이 ECU·AUTOSAR COM 스택이 아닌 표준 라이브러리 합성 시뮬레이션이고 임계·시간 상수·신호 범위·결함 코드는 합성 값이다. PDU 18바이트 6 메시지, 이그레스 링크 1개(1 ms 슬롯), 컨슈머 3대, 우선순위 8단·단별 8칸 고정, 폭주는 0x220 하나만 1 ms×30 으로 고정했으며 다중 결함 동시 주입·랜덤 퍼징·동적 라우팅(SD)은 넣지 않았다. 다음 편 후보: SecOC(CMAC)와 게이트웨이 인증 필터, UDS 세션·보안 접근 제어, SOME/IP-SD 구독 그룹과 동적 라우팅, 게이트웨이 페일오버(이중화 표) 복구 시간.

## 68. UDS 진단 세션·SecurityAccess(0x27) 접근 제어·잠금 타이머 결함 주입 (차량 SW QA #15)

```bash
python3 experiments/vehicle_sw/uds_security_access/security_sim.py \
    --json reports/vehicle-sw-udssecurity15/run.json   # ~4.7 s
python3 experiments/vehicle_sw/uds_security_access/gate_udssecurity15.py \
    --from-json reports/vehicle-sw-udssecurity15/run.json \
    --gate-json reports/vehicle-sw-udssecurity15/gate.json \
    --txt reports/vehicle-sw-udssecurity15/gate-run.txt   # 753/753 PASS (model 114 · normal 74 · scenario 406 · contract 137 · replay 22)
python3 -m pytest tests/unit/test_uds_security_access.py -q            # 193 passed
```

차량 SW QA 시리즈의 열다섯 번째 실험이다. 실제 차량·ECU·진단 스택 없이 표준 라이브러리만으로 UDS(ISO 14229 스타일 합성 규칙) 요청·응답을 처리하는 가상 ECU 에 결함을 주입했다. 진단 세션 3종(Default 0x01 · Programming 0x02 · Extended 0x03), 서비스 5종(0x10 세션 제어 · 0x11 ECU 리셋 · 0x27 SecurityAccess · 0x2E 보호 쓰기 · 0x3E TesterPresent), 보안 레벨 2단(레벨 1 은 Extended·Programming, 레벨 2 는 Programming 전용), 4바이트 시드·키(합성 회전·XOR 파생), 실패 시도 카운터(3회), 잠금 타이머(10,000 ms · 비휘발성 메모리 보존), S3 세션 유지 타이머(5,000 ms)를 갖는다. 테스터는 19 s 스크립트(48교환)로 세션 전환 → 레벨 1·2 해제 → 보호 쓰기 → 잠금 3회 실패 → 0x36·0x37 → 2500 ms 리셋 → 재기동 뒤 잠금 유지 → 만료 뒤 해제 → S3 복귀 → 리플레이 프로브 → Closing 전환을 보낸다. 감독관은 관측한 교환과 상태 스냅샷으로 13개 불변식(접근 2 · 인증 4 · 잠금 5 · 세션 1 · NRC 1)을 감시한다. 고정 시드(SplitMix64 · 20261238)로 정상 흐름 3갈래 × 200회, 결함 시나리오 13종 × 200회 + 의도된 한계 1종 × 200회 + 같은 시드 정상 대조 200회/종을 돌렸다.

| 시나리오 | 결함 주입 (창 ms) | 탐지 | 격리·복구 | 도메인 | 첫 탐지 ms | 복구 ms | 대조 오탐 |
|---|---|---|---:|---|---:|---:|---:|
| unauthorized_programming_session | 0~1100 0x10 0x02 잠금 전제 누락 | 200/200 | 200·200 | ACCESS | 1000 | 1600 | 0/200 |
| protected_write_without_unlock | 0~1200 0x2E 권한 검사 누락 | 200/200 | 200·200 | ACCESS | 1100 | 1500 | 0/200 |
| seed_fixed_constant | 0~11700 상수 시드 5A5A5A5A | 200/200 | 200·200 | AUTH | 1200 | 1000 | 0/200 |
| seed_replay_accepted | 0~18400 소진된 시드·키 재전송 수용 | 200/200 | 200·200 | AUTH | 1050 | 450 | 0/200 |
| key_verify_bypass | 0~250 틀린 키 수용 | 200/200 | 200·200 | AUTH | 200 | 300 | 0/200 |
| attempt_counter_not_incremented | 0~1800 잘못된 키에 카운터 미증가 | 200/200 | 200·200 | LOCKOUT | 1300 | 10400 | 0/200 |
| attempt_counter_reset_on_request | 0~1800 requestSeed 마다 카운터 리셋 | 200/200 | 200·200 | LOCKOUT | 1400 | 10500 | 0/200 |
| delay_timer_early_release | 0~2800 잠금 타이머 10 s→1 s | 200/200 | 200·200 | LOCKOUT | 2800 | 1100 | 0/200 |
| delay_timer_not_started | 0~1750 0x36 뒤 타이머 미시작 | 200/200 | 200·200 | LOCKOUT | 1700 | 10400 | 0/200 |
| boot_delay_missing | 0~2700 재기동이 잠금 타이머 소실 | 200/200 | 200·200 | LOCKOUT | 2600 | 9500 | 0/200 |
| s3_timeout_not_reverted | 0~17300 S3 타이머 꺼짐 | 200/200 | 200·200 | SESSION | 17200 | 300 | 0/200 |
| security_not_reset_on_session_change | 0~550 세션 전환 시 보안 미초기화 | 200/200 | 200·200 | ACCESS | 500 | 400 | 0/200 |
| nrc_mapping_error | 0~1750 3회째 잘못된 키에 0x35 | 200/200 | 200·200 | NRC | 1700 | 900 | 0/200 |
| seed_low_entropy_weak_prng (한계) | 0~19000 8비트 카운터 시드 | **0/200** | 200·200 | — | — | — | 0/200 |

`uds_security.py` 는 합성 키 파생(seed `12345678` L1 → `E4A81F17` · L2 → `B50BE853` · seed 1 L1 → `FE83239E` · seed `FFFFFFFF` L2 → `C03B15EA` · 틀린 키 `1B57E0E8`) · `SeedSource`(0 아님·직전과 다름, 고정·약한 카운터 결함) · `SecurityEcu`(세션 3종 · 0x27 · 0x2E · 0x11 · 0x3E · NRC 12종 · 시도 카운터 · 잠금 타이머 · S3 · 재기동) · `SecurityMonitor`(불변식 13종 · 래치 해소 규칙 · S3 만료) · 합성 결함 코드 13종(E511~E551)을 제공한다. 스크립트 시드 `E3888852`·`B9554C78`·`0E403BB1`·`6CD6549A`, 잠금 경계 10590 ms `7F 27 37` → 10600 ms 시드 발급·카운터 0, S3 경계 5190 ms Extended → 5200 ms Default, NRC 14항목(11·12·13·22·24·31·33·35·36·37·7E·7F), 세션 전환 8행을 고정 벡터로 둔다.

| 갈래 | 무엇을 쟀나 | 실측 (2026-12-26, Linux x86_64 · 4 vCPU · CPython 3.12.16 · 고정 시드 20261238 · 합성 시뮬레이션 · 실행 약 4.7초) |
|---|---|---|
| 정상 3갈래 × 200회 | 오탐·여유 | 기본 48교환(교환 9,600·긍정 6,600·쓰기 1,000·해제 1,000) · NRC 경계 35교환(7,000·3,400·600·600) · 유지·NVM 25교환(5,000·3,800·400·400) → **0/600 (0.0 %, Wilson 95 % 상한 0.6362 %)** · 교환 21,600 · 긍정 13,800 · 수용 쓰기 2,000 · 잠금 해제 2,000 · 시드 3,400 · 리셋·재기동 400·400 · S3 복귀 600 |
| 접근 제어 2종 | 세션·서비스 문 | unauthorized_programming_session 1000 ms(복구 1600 ms·재기동) · protected_write_without_unlock 1100 ms(복구 1500 ms) — 둘 다 ACCESS, 200/200 |
| 시드·키 3종 | 인증 문 | key_verify_bypass 200 ms(복구 300 ms) · seed_replay_accepted 1050 ms(사유 2건/시행·복구 450 ms) · seed_fixed_constant 1200 ms(사유 3건/시행·복구 1000 ms=재기동) — AUTH, 200/200 |
| 잠금 5종 | 카운터·타이머·NVM | attempt_counter_not_incremented 1300 ms(사유 3건) · attempt_counter_reset_on_request 1400 ms(사유 2건) · delay_timer_not_started 1700 ms · boot_delay_missing 2600 ms · delay_timer_early_release 2800 ms(사유 2건) — 복구 1100~10500 ms(모두 12100 ms 해제) |
| 세션·NRC 2종 | S3·부정 응답 | s3_timeout_not_reverted 17200 ms(복구 300 ms) · nrc_mapping_error 1700 ms(복구 900 ms=재기동) |
| 의도된 한계 | 8비트 카운터 시드 | seed_low_entropy_weak_prng — 탐지 **0/200**(Wilson 상한 1.8845 %), 이벤트 0건 |
| 합계 · 게이트 | 탐지·격리·복구·계약 | 탐지 13종 × 200회 = **2,600/2,600 (100.0 %, Wilson 하한 99.8525 %)** · 격리 2,600 · 복구 2,600 · 한계 0/200 · 대조 오탐 **0/2,800** · 결함 이벤트 4,000 · 수용 쓰기 14,400 · 해제 14,200 · S3 복귀 2,800 · 재기동 2,800 · **753/753 PASS**(model 114 · normal 74 · scenario 406 · contract 137 · replay 22) · 단위 테스트 193 · 대표 시행 52이벤트(1000 ms 10 02→50 02 + unauthorized_session → 2600 ms boot → 11700 ms delay_expired → 17200 ms s3_revert) · 재현 다이제스트 `4c49e4ac…3c86323a` 일치 |

핵심 교훈: ① **세션 게이트와 서비스 게이트는 다른 문이다** — Programming 전환의 레벨 1 전제와 0x2E 보안 레벨 검사는 별개 코드이고, 어느 쪽이 빠져도 ACCESS 도메인에서 200/200 으로 잡힌다(1000·1100 ms, 재기동 2600 ms 복구). ② **시드는 한 번 쓰고 버려야 한다** — 상수 시드 1200 ms · 리플레이 1050 ms · 틀린 키 수용 200 ms, 셋 다 AUTH 도메인이고 2600/18800/500 ms 의 보안 초기화 사건이 있어야 래치가 풀린다. ③ **카운터와 타이머는 따로 어긋난다** — 미증가·조기 리셋은 0x36 과 잠금 자체를 막고, 미시작은 0x36 이 나와도 잠금이 없으며, 1 s 타이머는 10 s 창보다 먼저 열린다(잠금 5종 복구는 모두 12100 ms 해제 시점). ④ **리셋이 잠금을 지우면 안 된다** — 재기동에서 타이머가 사라지면 2600 ms boot_delay_missing, 정상이면 10590 ms 0x37 → 10600 ms 시드 발급으로 정확히 갈린다. ⑤ **S3 와 NRC 는 상태가 아니라 응답이다** — S3 유휴 5 s 뒤 Default 복귀(5190→5200 ms)와 3회째 잘못된 키의 0x36 이 각각 SESSION·NRC 도메인의 계약이다. ⑥ **상태 불변식 감독관은 엔트로피를 못 본다** — 8비트 카운터 시드도 매번 달라 정상 규칙을 모두 통과한다(한계 0/200). 한계: 실제 차량·ECU·진단 스택이 아닌 표준 라이브러리 합성 시뮬레이션이고 서비스 5종·DID 1개·레벨 2단(독립)·4바이트 합성 시드·키로 단순화했으며 ISO-TP·CAN 프레임·P2/P2*·0x29 인증·정식 시드 난수 요건·외부 버스 전용 모니터는 넣지 않았다. 다음 편 후보: SecOC(CMAC)와 키 수명, UDS 재프로그래밍(0x34/0x36/0x37), 진단 방화벽과 세션별 서비스 허용 목록, 0x2F·0x31 의 보안 레벨 매트릭스.

## 69. UDS DTC 스냅샷·확장 데이터·에이징 카운터 무결성 결함 주입 (차량 SW QA #16)

```bash
python3 experiments/vehicle_sw/uds_dtc_aging/dtc_aging_sim.py \
    --json reports/vehicle-sw-dtcaging16/run.json   # ~11.0 s
python3 experiments/vehicle_sw/uds_dtc_aging/gate_dtcaging16.py \
    --from-json reports/vehicle-sw-dtcaging16/run.json \
    --gate-json reports/vehicle-sw-dtcaging16/gate.json \
    --txt reports/vehicle-sw-dtcaging16/gate-run.txt   # 796/796 PASS (model 131 · normal 77 · scenario 420 · contract 142 · replay 26)
python3 -m pytest tests/unit/test_uds_dtc_aging.py -q            # 90 passed
```

차량 SW QA 시리즈의 열여섯 번째 실험이다. 실제 차량·ECU·NVM 플래시 없이 표준 라이브러리만으로 UDS(ISO 14229 스타일 합성 규칙) DTC 저장소와 조회·소거 서비스를 처리하는 가상 ECU 에 결함을 주입했다. DTC 2종(P0101 · P0300), 8비트 상태 바이트 6상태(0x27 · 0x64 · 0x24 · 0xAF · 0xEC · 0xAC), Freeze Frame 스냅샷 7바이트(주행거리 3 · 속도 1 · 냉각수 1 · 전압 2), 확장 데이터 4바이트(발생 횟수 · 에이징 · FDC · 마지막 고장 사이클), 에이징 임계 6회, 보류→확정 승격, 0x19 4종 서브펑션(01·02·04·06), 0x14 소거, NVM 커밋과 소거 마모(예산 60)를 갖는다. 테스터는 21개 동작 사이클(1,000 ms 씩 21 s · 110교환)로 점화 → 시험 결과 → 조회 묶음 → 소거(사이클 16·19·20) → 점화 꺼짐을 보낸다. 감독관은 시험 결과로 정상 규칙의 기준 상태를 다시 계산해 ECU 내부 상태와 조회 응답을 대조하고 6개 도메인(STATUS · SNAPSHOT · EXTDATA · AGING · CLEAR · NVM)의 불변식 13개를 감시한다. 고정 시드(SplitMix64 · 20261239)로 정상 흐름 3갈래 × 200회, 결함 시나리오 13종 × 200회 + 의도된 한계 1종 × 200회 + 같은 시드 정상 대조 200회/종을 돌렸다.

| 시나리오 | 결함 주입 (창 ms) | 탐지 | 격리·복구 | 도메인 | 첫 탐지 ms | 복구 시각 ms | 대조 오탐 |
|---|---|---|---:|---|---:|---:|---:|
| pending_to_confirmed_promotion_missing | 0~1200 확정 승격 누락 | 200/200 | 200·200 | STATUS | 1100 | 6300 | 0/200 |
| status_bitmask_filter_error | 0~2400 마스크에서 0x08 무시 | 200/200 | 200·200 | STATUS | 1310 | 2610 | 0/200 |
| status_byte_reported_wrong | 0~2400 응답 상태에서 0x08 삭제 | 200/200 | 200·200 | STATUS | 1300 | 2610 | 0/200 |
| snapshot_overwrite | 0~1200 재고장 때 스냅샷 덮어쓰기 | 200/200 | 200·200 | SNAPSHOT | 1100 | 13000 | 0/200 |
| snapshot_missing | 0~6200 첫 고장 스냅샷 미저장 | 200/200 | 200·200 | SNAPSHOT | 100 | 13000 | 0/200 |
| snapshot_record_number_error | 0~2400 레코드 번호 0x02 응답 | 200/200 | 200·200 | SNAPSHOT | 320 | 2620 | 0/200 |
| extdata_occurrence_counter_mismatch | 0~2400 발생 횟수 1 고정 | 200/200 | 200·200 | EXTDATA | 1330 | 3000 | 0/200 |
| extdata_aging_counter_stale | 0~3400 에이징 값 0 고정 | 200/200 | 200·200 | EXTDATA | 3330 | 4000 | 0/200 |
| aging_counter_not_incremented | 2500~4500 에이징 미증가 | 200/200 | 200·200 | AGING | 3000 | 5300 | 0/200 |
| aging_counter_early_delete | 0~10000 임계 2회에 조기 삭제 | 200/200 | 200·200 | AGING | 4000 | 13000 | 0/200 |
| aging_reset_missing_on_refailure | 5050~5150 재고장 뒤 에이징 미초기화 | 200/200 | 200·200 | AGING | 5100 | 6300 | 0/200 |
| clear_residual_data | 19550~19700 0x14 뒤 스냅샷·확장 잔존 | 200/200 | 200·200 | CLEAR | 19600 | 20640 | 0/200 |
| power_cycle_nvm_loss | 18950~19100 재기동 때 NVM 저장분 유실 | 200/200 | 200·200 | NVM | 19000 | 20000 | 0/200 |
| nvm_erase_wear_unobservable (한계) | 0~21000 NVM 소거 4배(96 > 예산 60) | **0/200** | 200·200 | — | — | — | 0/200 |

`dtc_aging.py` 는 스냅샷 코덱(7바이트 — `00 2E E0 3E 58 37 78` = 12000 km · 62 km/h · 88 °C · 14200 mV) · 상태 바이트 6상태(0x27 · 0x64 · 0x24 · 0xAF · 0xEC · 0xAC) · `DtcAgingEcu`(시험 결과 · 보류→확정 승격 · 에이징 임계 6 · 0x19 0x01/0x02/0x04/0x06 · 0x14 · NVM 커밋/마모) · `DtcAgingMonitor`(불변식 13종 · 도메인별 래치 해소 · NVM 재동기) · 합성 결함 코드 13종(E611~E661)을 제공한다. 확정 P0101(발생 2 · FDC 80 · 마지막 고장 사이클 1)의 조회 표 `19 01 08`→`59 01 FF 00 01` · `19 02 08`→`59 02 FF 01 01 00 AF` · `19 04 01 01 00 01`→`59 04 01 01 00 AF 01 00 2E E0 3E 58 37 78` · `19 06 01 01 00 01`→`59 06 01 01 00 AF 01 02 00 50 01` · 레코드 2·모르는 DTC→`7F 19 31` · `19 07`→`7F 19 12` · 짧은 요청→`7F 19 13` · `22 F1 90`→`7F 22 11` · `14 12 34 56`→`7F 14 31` · `14 FF FF`→`7F 14 13` · `14 FF FF FF`→`54` 를 고정 벡터로 둔다. 에이징 경계는 c12 시작 에이징 5 유지(`EC`·발생 4) → c13 시작 에이징 6 삭제(`00`), NVM 마모는 정상 24회·한계 96회(예산 60)다.

| 갈래 | 무엇을 쟀나 | 실측 (2026-12-26, Linux x86_64 · 4 vCPU · CPython 3.12.16 · 고정 시드 20261239 · 합성 시뮬레이션 · 실행 약 11.0초) |
|---|---|---|
| 정상 3갈래 × 200회 | 오탐·여유 | 전체 수명주기 110교환(교환 22,000·긍정 20,000·NRC 31:2,000·승격 600·아웃 200·스냅샷 600·소거 600) · 소거·재무장 55교환(11,000·10,200·800·400·0·600·400) · 조회 전용 NRC 경계 35교환(7,000·3,200·11:200·12:200·13:600·31:2,800·0·0·0·200) → **0/600 (0.0 %, Wilson 95 % 상한 0.6362 %)** · 교환 40,000 · 긍정 33,400 · 승격 1,000 · 아웃 200 · 스냅샷 1,200 · 소거 1,200 · NVM 소거 8,600 |
| 상태 3종 | 승격·마스크·바이트 | pending_to_confirmed_promotion_missing 1100 ms(사유 32건·복구 6300 ms=c6 정상 승격) · status_bitmask_filter_error 1310 ms(3건·2610 ms) · status_byte_reported_wrong 1300 ms(4건·2610 ms) — 모두 STATUS, 200/200 |
| 스냅샷 3종 | 불변·누락·레코드 | snapshot_overwrite 1100 ms(73건) · snapshot_missing 100 ms(79건) — 16600 ms 소거로 13000 ms 판정 복구 · snapshot_record_number_error 320 ms(3건·2620 ms) — SNAPSHOT, 200/200 |
| 확장 데이터 2종 | 보고 필드 | extdata_occurrence_counter_mismatch 1330 ms(2건·복구 3000 ms) · extdata_aging_counter_stale 3330 ms(1건·4000 ms) — EXTDATA, 200/200 |
| 에이징 3종 | 증가·삭제·초기화 | aging_counter_not_incremented 3000 ms(13건·5300 ms) · aging_counter_early_delete 4000 ms(31건·13000 ms) · aging_reset_missing_on_refailure 5100 ms(7건·6300 ms) — AGING, 200/200 |
| 소거·NVM 2종 | 잔여·유실 | clear_residual_data 19600 ms(12건·복구 20640 ms=20600 ms 정상 소거) · power_cycle_nvm_loss 19000 ms(1건·20000 ms=다음 정상 재기동) — CLEAR·NVM, 200/200 |
| 의도된 한계 | NVM 소거 4배 마모 | nvm_erase_wear_unobservable — 커밋 24·소거 96(예산 60 초과)인데 사유 0·이벤트 0·탐지 **0/200**(Wilson 상한 1.8845 %) |
| 합계 · 게이트 | 탐지·격리·복구·계약 | 탐지 13종 × 200회 = **2,600/2,600 (100.0 %, Wilson 하한 99.8525 %)** · 격리 2,600 · 복구 2,600 · 한계 0/200 · 대조 오탐 **0/2,800** · 결함 이벤트 52,200 · 확정 승격 8,600 · 에이징 아웃 3,000 · 스냅샷 8,600 · 소거 8,400 · NVM 소거 81,600 · **796/796 PASS**(model 131 · normal 77 · scenario 420 · contract 142 · replay 26) · 단위 테스트 90 · 대표 시행 184이벤트(1100 ms fail P0101 → pending_not_promoted_to_confirmed → 13000 ms ageout:P0101 → 16600/19600/20600 ms clear_all) · 재현 다이제스트 `d79992a0…871eb0a0` 일치 |

핵심 교훈: ① **스냅샷은 첫 고장 문맥이어야 한다** — 덮어쓰기 1100 ms · 누락 100 ms 는 16600 ms 소거까지 기준과 어긋나 복구가 늦고(13000 ms 판정), 레코드 번호 오답 320 ms 는 일찍 잡혀 2620 ms 에 복구된다. ② **같은 바이트를 두 겹으로 본다** — 마스크 필터 오답 1310 ms 와 상태 바이트 오답 1300 ms 는 내부 레코드가 정상이라 다음 사이클 점검 뒤 바로 복구된다. ③ **확정 승격은 상태 기계의 분기다** — 승격이 빠지면 pending·aging 도 어긋나지만 감독관은 같은 DTC 의 승격 분기로 묶어 사유 하나로 세고, 6100 ms 정상 승격에서 기준과 같아진다. ④ **에이징은 값과 삭제 시점을 따로 본다** — 미증가 3000 ms · 조기 삭제 4000 ms · 재고장 미초기화 5100 ms 로 갈리고 세 결함 모두 정상 전환(재고장·임계 도달) 뒤 복구된다. ⑤ **확장 데이터는 보고 채널이다** — 내부를 건드리지 않고 응답 필드만 바꾸는 2종은 EXTDATA 도메인으로만 격리되고 다음 점검에서 복구된다. ⑥ **소거와 재기동은 상태를 지우는 두 문이다** — 잔여 오염은 다음 정상 소거(20600 ms), NVM 유실은 다음 정상 재기동(20000 ms)이라는 사건이 있어야 복구된다. ⑦ **상태 불변식 감독관은 NVM 마모를 못 본다** — 소거 96회(예산 60)라도 응답이 모두 정상 규칙을 따르면 이벤트 0건이다(한계 0/200). 한계: 실제 차량·ECU·NVM 플래시가 아닌 표준 라이브러리 합성 시뮬레이션이고 서비스는 0x19 4종 서브펑션·0x14 하나, DTC 2종·스냅샷 7바이트·확장 데이터 4바이트 1레코드·에이징 6·NVM 커밋 1회로 단순화했으며 ISO-TP·CAN 프레임·P2/P2*·DTC 별 주기·영구 DTC(0x09)·0x19 0x0A·다중 레코드·실제 플래시 시뮬레이션은 넣지 않았다. 다음 편 후보: UDS 재프로그래밍(0x34/0x36/0x37) 흐름 제어와 주소 검증, 진단 방화벽과 세션별 서비스 허용 목록, 0x2F·0x31 보안 레벨 매트릭스, DEM 영구 DTC 와 에이징 주기 백업.

## 70. 테스트 순서 셔플링·격리(polluter/victim) 결함 주입 (차량 SW QA #17)

```bash
python3 experiments/vehicle_sw/order_isolation_shuffle/isolation_sim.py \
    --json reports/vehicle-sw-orderiso17/run.json   # ~6.7 s
python3 experiments/vehicle_sw/order_isolation_shuffle/gate_isolation17.py \
    --from-json reports/vehicle-sw-orderiso17/run.json \
    --gate-json reports/vehicle-sw-orderiso17/gate.json \
    --txt reports/vehicle-sw-orderiso17/gate-run.txt   # 1208/1208 PASS (model 173 · normal 92 · scenario 706 · contract 182 · replay 55)
python3 -m pytest tests/unit/test_order_isolation_shuffle.py -q            # 117 passed
```

차량 SW QA 시리즈의 열일곱 번째 실험이다. 실제 pytest·CI 러너·차량 ECU 없이 표준 라이브러리만으로 테스트 순서를 섞는 가상 하네스와 격리 감독관을 만들었다. 테스트 10종(A~J — polluter 4 A·C·E·G, victim 4 B·D·F·H, RNG 소비 2 I·J), 상태 캐리어 4종(전역 싱글턴 cfg.mode · 환경변수 QA_MODE · 임시 파일 export.bin · 캐시 speed + 타이머 refresh), RNG 는 테스트별 시드 `(세션 시드, 테스트 키)`로 다시 심는다. 시험 스케줄은 9,000 ms 다섯 구간 — 셔플 세션 3회(세션마다 10테스트 × 100 ms), 쌍 행렬 90쌍(40 ms × 90, 3000~6600 ms), 진단기 자체 시험(카나리아, 6600~7600 ms), 재시도 자체 시험(7700~8000 ms), 단독 기준선 10테스트(8000~9000 ms)다. 감독관은 7개 도메인(STATE · RNG · ORDER · TRACE · TEARDOWN · RETRY · SHUFFLE)의 불변식 14개를 감시한다. 고정 시드(SplitMix64 · 20261240)로 정상 흐름 3갈래 × 200회, 결함 시나리오 14종 × 200회 + 의도된 한계 1종 × 200회 + 같은 시드 정상 대조 200회/종을 돌렸다.

| 시나리오 | 결함 주입 (창 ms) | 탐지 | 격리·복구 | 도메인 | 첫 탐지 ms | 복구 시각 ms | 대조 오탐 |
|---|---|---|---:|---|---:|---:|---:|
| singleton_state_residue | 0~1000 정리가 cfg.mode 미복원 | 200/200 | 200·200 | STATE | 70~470~970 | 1270 | 0/200 |
| tmpdir_leftover | 0~1000 정리가 export.bin 미삭제 | 200/200 | 200·200 | STATE | 70~470~970 | 1270 | 0/200 |
| env_var_pollution | 0~1000 정리가 QA_MODE 미복원 | 200/200 | 200·200 | STATE | 70~570~970 | 1270 | 0/200 |
| timer_cache_not_reset | 0~1000 캐시·타이머 미초기화 | 200/200 | 200·200 | STATE | 70~570~970 | 1270 | 0/200 |
| rng_seed_leak | 0~1000 테스트별 RNG 재시드 누수 | 200/200 | 200·200 | RNG | 70~270~870 | 1070~1870 | 0/200 |
| polluter_victim_sequential | 3000~6600 polluter 직후 victim 판정 뒤집힘 | 200/200 | 200·200 | ORDER | 34 | 5734 | 0/200 |
| pair_backtrace_wrong_polluter | 6600~7100 쌍 역추적 E 지목 | 200/200 | 200·200 | TRACE | 400 | 7500 | 0/200 |
| pair_backtrace_missing | 6600~7100 쌍 역추적 미지목 | 200/200 | 200·200 | TRACE | 400 | 7500 | 0/200 |
| prefix_backtrace_not_minimal | 6600~7600 prefix 가 {A,E} | 200/200 | 200·200 | TRACE | 900 | 7800 | 0/200 |
| prefix_backtrace_failed | 6600~7600 prefix 가 빈 집합 | 200/200 | 200·200 | TRACE | 900 | 7800 | 0/200 |
| teardown_cleaner_omitted | 0~1000 A 클리너 실행 누락 | 200/200 | 200·200 | TEARDOWN | 70~570~970 | 370~870~1370 | 0/200 |
| retry_masks_order_dependent | 7700~7900 재시도 PASS·masked | 200/200 | 200·200 | RETRY | 100 | 8100 | 0/200 |
| shuffle_seed_not_applied | 0~1000 셔플 시드 무시·정규 순서 | 200/200 | 200·200 | SHUFFLE | 0 | 1000 | 0/200 |
| shuffle_permutation_incomplete | 0~1000 마지막 테스트를 첫 복사본으로 | 200/200 | 200·200 | SHUFFLE | 0 | 1000 | 0/200 |
| latency_pollution_no_outcome_change (한계) | 0~9000 다음 테스트 10→4 ms | **0/200** | 200·200 | — | — | — | 0/200 |

`isolation_model.py` 는 상태 캐리어 정규 직렬화(`mode=comfort;qa=-;tmp=-;cache=-;timers=-`, 다이제스트 `b361955c66324e4b`) · Fisher-Yates 셔플(`20261240` → `D,B,C,I,E,A,G,J,F,H`) · RNG 기준 난수(I → `[171811, 898945]`, J → `[473154, 674320]`) · `Harness`(본문·정리·RNG 재시드·지연 결함) · `diagnose_pair`·`diagnose_prefix` · `IsolationMonitor`(불변식 14종 · 도메인별 래치 해소 · cascade 묶음) · 합성 결함 코드 14종(E711~E772)을 제공한다. 카나리아는 쌍 후보 `A→B FAIL · C→B PASS · E→B PASS · G→B PASS` → 답 `A`, prefix `C,E,G,B PASS · A,E,G,B FAIL · A,G,B FAIL · A,B FAIL` → 최소 집합 `[A]`, 재시도 `FAIL · FAIL · persistent`다.

| 갈래 | 무엇을 쟀나 | 실측 (2026-12-26, Linux x86_64 · 4 vCPU · CPython 3.12.16 · 고정 시드 20261240 · 합성 시뮬레이션 · 실행 약 6.7초) |
|---|---|---|
| 정상 3갈래 × 200회 | 오탐·여유 | 셔플 세션 3회 30테스트(6,000 실행·순서 점검 600) · 쌍 행렬 90쌍 180테스트(36,000 실행·쌍 18,000) · 진단기·재시도 자체 시험 + 단독 기준선 10테스트(2,000 실행·카나리아 1,600·재시도 200) → **0/600 (0.0 %, Wilson 상한 0.6362 %)** · 실행 44,000 · 정리(clean) 17,600 · 실패 판정 0 · 이벤트 0 |
| STATE 잔류 4종 | 정리 미복원 잔류 | singleton(사유 1,162) · tmpdir(1,116) · env(1,078) · cache(1,084) — writer 점검 70~970 ms 에 첫 기록, 마지막 970 ms 까지 이어지고 세션 2 첫 점검(1070 ms)이 베이스라인을 확인해 1270 ms(=970+300) 복구. victim 판정 뒤집힘(시행당 0~1 FAIL)은 잔류 cascade 로 묶어 ORDER 로 세지 않음 |
| RNG 누수 1종 | 테스트별 재시드 누수 | rng_seed_leak — 세션 1 의 I·J 가 고정 상수 시드 스트림으로 뽑아 기준 난수와 달라짐(사유 2건/시행). 세션 2 첫 RNG 테스트가 정상 재시드로 기준 일치 → 1070~1870 ms 복구 |
| ORDER 1종 | 스냅샷 깨끗·판정만 뒤집힘 | polluter_victim_sequential — 쌍 행렬 (A→B)(C→D)(E→F)(G→H) 4쌍만 FAIL(첫 34 ms·마지막 5434 ms). 캐리어 잔류 0 → `order_dependent_verdict` 하나로 격리, 다음 쌍 점검(5454 ms) 뒤 5734 ms 복구 |
| TRACE 4종 | 쌍·prefix 역추적 오답 | pair_backtrace_wrong_polluter(7000 ms E 지목) · pair_backtrace_missing(7000 ms 미지목) → 7500 ms prefix 정상으로 복구 · prefix_backtrace_not_minimal(7500 ms {A,E}) · prefix_backtrace_failed(7500 ms 빈 집합) → 7600 ms 진단 재확인 뒤 7800 ms 복구 |
| TEARDOWN 1종 | 클리너 실행 누락 | teardown_cleaner_omitted — 세션 1 A 정리 기록 자체가 없음. `teardown_missing` 하나만 기록(잔류·victim 실패는 cascade), 다음 writer 점검 뒤 370~1370 ms 복구 |
| RETRY 1종 | 재시도 마스킹 | retry_masks_order_dependent — 7800 ms 재시도 PASS·masked → `retry_masked_failure`, 7900 ms 재확인(FAIL·persistent) 뒤 8100 ms 복구 |
| SHUFFLE 2종 | 순서 무결성·커버리지 | shuffle_seed_not_applied(0 ms 정규 순서) · shuffle_permutation_incomplete(0 ms 누락·중복 순열) → 세션 2 정상 셔플(1000 ms)에서 복구 |
| 의도된 한계 | 지연 오염 | latency_pollution_no_outcome_change — 빠른 실행 51~63회/시행(본문 합 1,840 ms 대 2,200 ms)인데 판정·캐리어·순서·진단 답은 정상 규칙과 같아 이벤트 0건·탐지 **0/200**(Wilson 상한 1.8845 %) |
| 합계 · 게이트 | 탐지·격리·복구·계약 | 탐지 14종 × 200회 = **2,800/2,800 (100.0 %, Wilson 하한 99.8630 %)** · 격리 3,000 · 복구 3,000 · 한계 0/200 · 대조 오탐 **0/3,000**(상한 0.1279 %) · 테스트 실행 660,000 · 결함 이벤트 7,240 · 쌍 실패 800 · 정리 누락 200 · 실패 판정 1,696 · 빠른 실행 11,879 · **1,208/1,208 PASS**(model 173 · normal 92 · scenario 706 · contract 182 · replay 55) · 단위 테스트 117 · 대표 시행 64이벤트(`singleton_state_residue`, 시드 `12524420845279765733`: 0 ms `session_0:I,J,H,B,F,E,C,A,G,D` → 770 ms 첫 `singleton_residue` → 1000 ms 세션 1 재셔플 → 6600 ms `pairs=90` → 7000 ms `pair=A` → 7500 ms `prefix=A` → 7600 ms verify → 7800·7900 ms 재시도 → 8030~8930 ms 단독 기준선) · 재현 다이제스트 `25a795ac…c17a80b6` 일치 |

핵심 교훈: ① **격리는 정리가 지운 뒤의 스냅샷으로 본다** — STATE 4종은 writer 점검 시각(70~970 ms)에 잔류를 기록하고 victim 판정 뒤집힘은 잔류 cascade 로 묶어 ORDER 로 세지 않는다(14종 모두 영향 도메인 1개). ② **시드가 새면 순서가 판정을 좌우한다** — RNG 재시드 누수는 I·J 가 직전 스트림을 이어 받아 기준 난수와 달라지는 것으로만 잡힌다(테스트별 시드가 `(세션 시드, 테스트 키)`로 고정). ③ **스냅샷이 깨끗한데 판정만 뒤집히면 ORDER 다** — polluter 직후 victim 네 쌍(34~5434 ms)은 캐리어 잔류가 없어 `order_dependent_verdict` 하나로 격리된다. ④ **정리 누락은 기록 누락으로 먼저 본다** — 클리너가 실행되지 않으면 `teardown_missing` 하나만 남고 잔류·victim 실패는 세션 리셋까지 cascade 로 묶는다. ⑤ **역추적은 답의 내용과 최소성을 따로 본다** — 틀린 polluter(7000 ms)·미지목(7000 ms)·비최소 prefix(7500 ms)·빈 prefix(7500 ms)를 각각 세고 진단 재확인(7600 ms)이 래치를 푼다. ⑥ **재시도가 깨끗한 문맥에서 돌면 실패가 사라진다** — 7800 ms PASS·masked 가 `retry_masked_failure`, 7900 ms 재확인이 복구를 확인한다. ⑦ **셔플이 시드를 무시하면 커버리지가 무너진다** — 정규 순서 고정과 누락·중복 순열을 0 ms 순서 점검에서 가르고 세션 2 정상 셔플(1000 ms)에서 복구한다. ⑧ **판정 감독관은 지연 오염을 못 본다** — polluter 뒤 테스트가 10→4 ms 로 빨라져도 판정·캐리어·순서·진단이 정상 규칙이면 이벤트 0건이다(한계 0/200). 한계: 실제 pytest·CI 러너·차량 ECU 가 아닌 표준 라이브러리 합성 시뮬레이션이고 테스트 10종·캐리어 4종·셔플 세션 3회·쌍 행렬 90쌍·카나리아 고정 표로 단순화했으며 프로세스 격리·fixture 스코프·병렬 실행(xdist)·네트워크·실제 CI 이력은 넣지 않았다. 다중 결함 동시 주입·랜덤 퍼징은 없다. 다음 편 후보: UDS 재프로그래밍(0x34/0x36/0x37) 흐름 제어와 주소 검증, 진단 방화벽과 세션별 서비스 허용 목록, 0x2F·0x31 보안 레벨 매트릭스, 시즌 2 총결산.

## 71. UDS 재프로그래밍(0x34/0x36/0x37) 흐름 제어·주소 검증 결함 주입 (차량 SW QA #18)

```bash
python3 experiments/vehicle_sw/uds_reprogramming/prog_sim.py \
    --json reports/vehicle-sw-reprog18/run.json   # ~22.9 s
python3 experiments/vehicle_sw/uds_reprogramming/gate_reprog18.py \
    --from-json reports/vehicle-sw-reprog18/run.json \
    --gate-json reports/vehicle-sw-reprog18/gate.json \
    --txt reports/vehicle-sw-reprog18/gate-run.txt   # 1332/1332 PASS (model 230 · normal 90 · scenario 736 · contract 206 · replay 70)
python3 -m pytest tests/unit/test_uds_reprogramming.py -q            # 114 passed
```

차량 SW QA 시리즈의 열여덟 번째 실험이다. 실제 차량·ECU·부트로더·플래시 메모리·상용 진단기 없이 표준 라이브러리만으로 UDS(ISO 14229 스타일 합성 규칙) 재프로그래밍 서비스 0x34 RequestDownload · 0x36 TransferData · 0x37 RequestTransferExit 를 처리하는 가상 ECU 를 만들었다. 가상 메모리는 부트로더 영역(0x0000_0000~0x0001_0000, 0x34 대상 아님)과 애플리케이션 영역(0x0001_0000~0x0001_2000, 8 KiB, 정렬 32바이트) 하나다. 8,192바이트 가상 이미지(앞 8,188바이트 본문 + 4바이트 CRC-32)를 32바이트 블록 256개(BSC 0x01~0xFF → 0x00 래핑)로 내려 쓰고, maxNumberOfBlockLength 는 0x22(34 = SID 1 + BSC 1 + 데이터 32)다. 서비스는 0x10 세션 · 0x11 리셋 · 0x27 보안 접근 · 0x31 루틴(지우기) · 0x34 · 0x36 · 0x37 일곱, NRC 는 0x12·0x13·0x22·0x24·0x31·0x33·0x35·0x72·0x73·0x7F 열 종이다. 스케줄은 10,304 ms 여섯 구간 — 명목 다운로드(0~2,376) → 검증 프로브 17개(2,376~6,072) → 전원 차단(6,072~7,112) → 중단·재전송(7,112~7,472) → 불량 이미지(7,472~7,896) → 복구 다운로드(7,896~10,304)다. 감독관은 8개 도메인(ACCESS · ADDRESS · BSC · LENGTH · FLOW · DATA · NVM · NRC)의 불변식을 감시하고 사유 14종 + 미분류 센티널 1종(E811~E8FF)을 쓴다. 고정 시드(SplitMix64 · 20261241)로 정상 흐름 3갈래 × 200회, 결함 시나리오 14종 × 200회 + 의도된 한계 1종 × 200회 + 같은 시드 정상 대조 200회/종을 돌렸다.

| 시나리오 | 결함 주입 (창 ms) | 탐지 | 격리·복구 | 도메인 | 첫 탐지 ms | 복구 시각 ms | 대조 오탐 |
|---|---|---|---:|---|---:|---:|---:|
| addr_out_of_range_accepted | 2376~4136 주소 범위 검사 누락 | 200/200 | 200·200 | ADDRESS | 160 | 2836 | 0/200 |
| length_out_of_range_accepted | 2376~4136 길이 범위 검사 누락 | 200/200 | 200·200 | ADDRESS | 360 | 3236 | 0/200 |
| alignment_violation_accepted | 2376~4136 정렬 검사 누락 | 200/200 | 200·200 | ADDRESS | 760 | 3636 | 0/200 |
| unauthorized_session_request | 2376~4136 세션·보안 게이트 누락 | 200/200 | 200·200 | ACCESS | 1200 | 4396 | 0/200 |
| bsc_skip_accepted | 4136~6072 건너뛴 BSC 수락 | 200/200 | 200·200 | BSC | 1000 | 6332 | 0/200 |
| bsc_duplicate_rejected | 4136~6072 중복 BSC 73 거부 | 200/200 | 200·200 | BSC | 1672 | 6108 | 0/200 |
| bsc_wrap_error | 0~2376 0xFF 뒤 0x01 기대 | 200/200 | 200·200 | BSC | 2248 | 6332 | 0/200 |
| max_block_length_exceeded | 4136~6072 길이 검사 누락 | 200/200 | 200·200 | LENGTH | 1224 | 6332 | 0/200 |
| resend_after_abort_mismatch | 7112~7472 재전송 오프셋 +32 | 200/200 | 200·200 | DATA | 272 | 7692 | 0/200 |
| transfer_exit_early_accepted | 4136~6072 조기 0x37 수락 | 200/200 | 200·200 | FLOW | 1896 | 7392 | 0/200 |
| checksum_fail_accepted | 7472~7896 CRC 검사 누락 | 200/200 | 200·200 | DATA | 304 | 8156 | 0/200 |
| flash_write_bitflip_undetected | 0~2376 100번째 블록 비트 반전 | 200/200 | 200·200 | DATA | 1000 | 6332 | 0/200 |
| power_loss_incomplete_flag_missing | 6072~7112 지우기 미완 플래그 누락 | 200/200 | 200·200 | NVM | 1000 | 7856 | 0/200 |
| nrc_mapping_error | 2376~4136 31→12 · 73→22 | 200/200 | 200·200 | NRC | 160 | 3636 | 0/200 |
| erase_wear_unobservable (한계) | 0~10304 지우기 마모 4배 | **0/200** | 200·200 | — | — | — | 0/200 |

`prog_model.py` 는 메모리 맵(app_base 0x00010000 · app_end 0x00012000 · app_size 8192 · align 32 · max_block_length 34 · max_blocks 256 · small_size 256 · erase_budget 16 · wear_multiplier 4 · bitflip 100번째 블록) · 시드·키 파생(`seed_for`·`derive_key`: 시행 시드 20261241 → seed `AFC1DEE7` · key `681804DF` · 틀린 키 `6818045F`) · 이미지(`make_image` CRC `FE4AA4E0` · 다이제스트 `ab1c7a5f852bf7c2`, 불량 이미지 CRC `19009515`) · 요청 인코더 · 기준/결함 공용 `ProgrammingEcu`(세션 3종 · NRC 10종 · 전송 상태 `Transfer` · NVM `app_valid`/`prog_in_progress`/`flash` · 마모) · 불일치 분류 `classify_mismatch` · `ReprogMonitor`(도메인 8 · 래치 · cascade) · 합성 결함 코드 15종(E811~E8FF)을 제공한다. 프로브 요청→응답 34행은 `p01:addr_low 3400440000F00000002000 → 7F3431` · `p06:download → 7F347F` · `p08:download → 7F3433` · `p09:format_truncated 3400440001 → 7F3413` · `p13:b_skip_start → 7F3673` · `p14:b02_too_long 33바이트 → 7F3613` · `p16:b01_dup → 7601` · `p17:exit_early 37 → 7F3724` · `p13:download → 74200022` 를 포함해 게이트 계약에 고정했다.

| 갈래 | 무엇을 쟀나 | 실측 (2026-12-26, Linux x86_64 · 4 vCPU · CPython 3.12.16 · 고정 시드 20261241 · 합성 시뮬레이션 · 실행 약 22.9초) |
|---|---|---|
| 정상 3갈래 × 200회 | 오탐·여유 | 명목 다운로드 52,800교환(블록 51,200·지우기 200·리셋 200·부팅 200·부정 200) · 검증 프로브 20,400(블록 1,600·중복 200·부정 3,200) · 전원 차단·복구 67,800(블록 61,600·지우기 800·리셋 400·부팅 600·전원 200·부정 600) → **0/600 (0.0 %, Wilson 95 % 상한 0.6362 %)** · 교환 141,000 · 블록 114,400 · 중복 200 · 지우기 1,000 · 리셋 600 · 부팅 800 · 전원 200 · 부정 4,000 · 긍정 137,000 · 이벤트 0 |
| ADDRESS 3종 | 0x34 주소·길이·정렬 | addr_out_of_range_accepted 160 ms(복구 2836 ms) · length_out_of_range_accepted 360 ms(사유 2건/시행·3236 ms) · alignment_violation_accepted 760 ms(2건·3636 ms) — 200/200 |
| ACCESS 1종 | 세션·보안 게이트 | unauthorized_session_request 1200 ms(3건/시행·4396 ms) — 200/200 |
| BSC 3종 | 카운터 | bsc_skip_accepted 1000 ms(11건·6332 ms) · bsc_duplicate_rejected 1672 ms(1건·6108 ms) · bsc_wrap_error 2248 ms(18건·6332 ms) — 200/200 |
| LENGTH 1종 | 블록 길이 | max_block_length_exceeded 1224 ms(10건·6332 ms) — 200/200 |
| FLOW 1종 | 0x37 조기 | transfer_exit_early_accepted 1896 ms(1건·7392 ms) — 200/200 |
| DATA 3종 | 재전송·CRC·비트 | resend_after_abort_mismatch 272 ms(2건·7692 ms) · checksum_fail_accepted 304 ms(2건·8156 ms) · flash_write_bitflip_undetected 1000 ms(173건·6332 ms) — 200/200 |
| NVM 1종 | 전원 차단 미완 | power_loss_incomplete_flag_missing 1000 ms(1건·7856 ms) — 200/200 |
| NRC 1종 | 부정 응답 코드 | nrc_mapping_error 160 ms(5건·3636 ms) — 200/200 |
| 의도된 한계 | 지우기 마모 4배 | erase_wear_unobservable — 마모 5→20(예산 16) · 사유 0 · 탐지 **0/200**(Wilson 상한 1.8845 %) |
| 합계 · 게이트 | 탐지·격리·복구·계약 | 탐지 14종 × 200회 = **2,800/2,800 (100.0 %, Wilson 하한 99.863 %)** · 격리 3,000 · 복구 3,000 · 한계 0/200 · 대조 오탐 **0/3,000**(상한 0.1279 %) · 교환 2,115,000 · 블록 1,716,000 · 중복 3,000 · 지우기 15,000 · 리셋 9,000 · 부팅 12,000 · 전원 3,000 · 부정 60,000 · 결함 이벤트 46,400 · **1,332/1,332 PASS**(model 230 · normal 90 · scenario 736 · contract 206 · replay 70) · 단위 테스트 114 · 대표 시행 64이벤트(2536 ms `addr_out_of_range_accepted`, 시드 14600694199676489689) · 재현 다이제스트 `3da82cc3867fedb1d68348c5d66c4d1a4f36ae079bdffcf69530f2a672054741` 일치 |

핵심 교훈: ① **0x34 검증은 문이 셋이다** — 세션·보안(ACCESS), 주소·길이·정렬(ADDRESS), 형식(LENGTH)이 각각 다른 코드 경로다. 게이트를 하나 빼도 세션 1종과 주소 3종 시나리오가 200/200 으로 잡히고 160·360·760·1,200 ms 에 걸린다. ② **카운터는 세 자리에서 어긋난다** — 건너뜀은 73을 내야 할 자리에 76을 냈고(1000 ms), 중복 재전송은 76을 내야 할 자리에 73을 냈으며(1672 ms), 래핑은 0x00 대신 0x01을 기대해 256번째 블록(2,248 ms)에서 깨졌다. ③ **전송 정지 뒤의 재전송은 오프셋이 계약이다** — 잘못된 BSC 0x05 뒤 0x04 재전송을 응답은 76으로 같지만 플래시에는 오프셋 128에 쓰여(272 ms) 플래시 대조로만 잡힌다. ④ **CRC 는 어디를 읽는지가 계약이다** — 불량 이미지를 77로 통과시키는 결함(304 ms)은 0x37 응답에서, 100번째 블록의 1비트 반전은 플래시가 아닌 수신 버퍼로 CRC 를 계산해 통과하므로 플래시 대조(1000 ms)에서만 잡힌다. ⑤ **전원 차단은 NVM 문이다** — 지우기가 미완 플래그를 세우지 않으면 40블록(1,280바이트)을 쓰다 400 ms 끊고 다시 넣은 부팅(7,072 ms·1000 ms)에서 부분 이미지를 app 으로 올린다. ⑥ **NRC 는 부정 응답끼리 코드가 다르면 잡힌다** — 0x31→0x12 · 0x73→0x22 매핑 오답은 상태를 바꾸지 않아 NRC 도메인으로만 격리된다. ⑦ **상태 감독관은 마모를 못 본다** — 지우기 5회가 마모 5→20(예산 16)으로 불어나도 응답·플래시·부팅이 모두 기준과 같으면 사유 0건이다(한계 0/200). 한계: 실제 차량·ECU·부트로더·플래시가 아닌 표준 라이브러리 합성 시뮬레이션이고 서비스 7종·루틴 1종·영역 1개(8 KiB)·블록 32바이트·시드 고정·CRC-32 하나·단일 전원 차단 1회로 단순화했으며 ISO-TP·CAN 프레임·P2/P2*·펌웨어 서명·A/B 파티션·다중 이미지·실제 플래시 셀 특성은 넣지 않았다. 다음 편 후보: 진단 방화벽과 세션별 서비스 허용 목록, 0x2F·0x31 보안 레벨 매트릭스, SecOC(CMAC) 키 수명, 시즌 3 중간 점검.

## 72. 진단 방화벽·세션별 서비스 허용 목록·브리지 우회 결함 주입 (차량 SW QA #19)

```bash
python3 experiments/vehicle_sw/diag_firewall/fw_sim.py \
    --json reports/vehicle-sw-firewall19/run.json   # ~31.4 s
python3 experiments/vehicle_sw/diag_firewall/gate_fw19.py \
    --from-json reports/vehicle-sw-firewall19/run.json \
    --gate-json reports/vehicle-sw-firewall19/gate.json \
    --txt reports/vehicle-sw-firewall19/gate-run.txt   # 1543/1543 PASS (model 283 · normal 98 · scenario 866 · contract 222 · replay 74)
python3 -m pytest tests/unit/test_diag_firewall.py -q            # 135 passed
```

차량 SW QA 시리즈의 열아홉 번째 실험이다. 실제 차량·게이트웨이·방화벽·상용 진단기 없이 표준 라이브러리만으로 중앙 게이트웨이의 진단 방화벽(Diagnostic Firewall)을 만들었다. 두 포트 — 외부 진단 포트 `OBD`, 외부 통신 포트 `EXT`(진단 버스 브리지 불가) — 로 들어오는 UDS 스타일 요청을 검사해 내부 진단 버스의 대표 ECU(`0x7E0`) 또는 기능 주소(`0x7DF`)로 브리지할지 결정한다. 판정 순서는 출처 포트 → 출처 주소 → 속도 제한 → 기능 주소 제한 → 블랙리스트 → 세션 허용 목록 → 보안 잠금 → 브리지(허용)다. 정책은 신뢰 출처 `0x0E0`(위조 `0x0E6` · EXT `0x0F0`), 세션별 허용 목록 3개(default `{10,11,22,3E}` · extended `{10,11,14,22,27,2E,31,3E}` · programming `{10,11,27,34,36,37,3E}`), 전역 블랙리스트 `{0x11,0x14}`, 보안 잠금 필요 `{0x2E,0x31,0x14}`, 기능 주소 허용 `{0x10,0x22,0x3E}`, 테스터별 속도 제한(200 ms 창 3건), 규칙 표 16슬롯이다. 스케줄은 8,700 ms 10구간 — 명목(0~1,440) → 출처 프로브(1,440~1,880) → 속도 프로브(1,880~2,460) → 기능 주소(2,460~3,560) → 세션·보안·블랙리스트(3,560~5,800) → 재부팅 직후(5,800~6,460, 6,000 ms 재부팅) → 복구 재부팅(6,460~6,860, 6,560 ms) → 규칙 적재(6,860~7,380, 7,060 ms 17번째 규칙) → 규칙 재적재(7,380~7,820, 7,580 ms 정상 번들 16개) → 마무리(7,820~8,700)로 95요청 · 재부팅 2회 · 규칙 적재 2회다. 감독관은 8개 도메인(SOURCE · WHITELIST · BLACKLIST · SECURITY · FUNCTIONAL · RATE · RULE · NRC)의 불변식을 감시하고 사유 15종 + 미분류 센티널 1종(E911~E9FF)을 쓴다. 고정 시드(SplitMix64 · 20261242)로 정상 흐름 3갈래 × 200회, 결함 시나리오 15종 × 200회 + 의도된 한계 1종 × 200회 + 같은 시드 정상 대조 200회/종을 돌렸다.

| 시나리오 | 결함 주입 (창 ms) | 탐지 | 격리·복구 | 도메인 | 첫 탐지 ms | 복구 시각 ms | 대조 오탐 |
|---|---|---|---:|---|---:|---:|---:|
| untrusted_port_bridge_bypass | 1440~1720 EXT 포트 브리지 허용 | 200/200 | 200·200 | SOURCE | 200 | 1940 | 0/200 |
| spoofed_tester_source_forwarded | 1440~1800 출처 주소 검사 누락 | 200/200 | 200·200 | SOURCE | 280 | 2020 | 0/200 |
| default_session_restricted_sid_allowed | 3560~3720 Default 허용 목록 누락 | 200/200 | 200·200 | WHITELIST | 80 | 3940 | 0/200 |
| extended_session_restricted_sid_allowed | 3560~3960 Extended 허용 목록 누락 | 200/200 | 200·200 | WHITELIST | 320 | 4180 | 0/200 |
| programming_session_restricted_sid_allowed | 3560~4360 Programming 허용 목록 누락 | 200/200 | 200·200 | WHITELIST | 720 | 4580 | 0/200 |
| blacklist_priority_inverted | 3560~5240 화이트리스트 우선 평가 | 200/200 | 200·200 | BLACKLIST | 1600 | 5460 | 0/200 |
| security_locked_write_allowed | 3560~4040 쓰기 보안 검사 누락 | 200/200 | 200·200 | SECURITY | 400 | 4260 | 0/200 |
| security_locked_routine_allowed | 3560~4120 루틴 보안 검사 누락 | 200/200 | 200·200 | SECURITY | 480 | 4920 | 0/200 |
| functional_address_write_allowed | 2680~3160 기능 주소 0x2E 제한 누락 | 200/200 | 200·200 | FUNCTIONAL | 400 | 3380 | 0/200 |
| functional_address_routine_allowed | 2680~3240 기능 주소 0x31 제한 누락 | 200/200 | 200·200 | FUNCTIONAL | 480 | 3460 | 0/200 |
| rate_limit_missing | 1880~2390 속도 검사 누락 | 200/200 | 200·200 | RATE | 280 | 2470 | 0/200 |
| rate_limit_keyed_by_sid | 1880~2660 SID 별 카운터 | 200/200 | 200·200 | RATE | 550 | 2750 | 0/200 |
| rules_not_loaded_after_reboot | 6000~6460 재부팅 뒤 규칙 미로드 | 200/200 | 200·200 | RULE | 140 | 6680 | 0/200 |
| rule_table_index_overflow | 7060~7220 인덱스 래핑 | 200/200 | 200·200 | RULE | 80 | 7660 | 0/200 |
| nrc_mapping_error | 3560~4040 11↔22 매핑 오답 | 200/200 | 200·200 | NRC | 80 | 4180 | 0/200 |
| audit_log_drop_unobservable (한계) | 0~8700 감사 로그 누락 | **0/200** | 200·200 | — | — | — | 0/200 |

`fw_model.py` 는 정책 표 · 시드·키 파생(`seed_for`·`derive_key`: 시행 시드 20261242 → seed `557ADE6F` · key `359840A2` · 틀린 키 `35984022`) · 규칙 표 16슬롯(`golden_rule_table` 다이제스트 `d742a5326903537a` · 확장 번들 17개 `vendor_bundle` — 마지막 규칙 `vendor_ext_default` slot 16 · mask `[16, 17, 34, 47, 62]`) · 요청 인코더 · `DiagBackend`(전달된 요청을 실행하는 단순 응답기: `22 F1 90 → 62 F1 90 CE 81` · `2E F1 A0 12 34 → 6E F1 A0` · `31 01 02 03 → 71 01 02 03 00` · `34 → 74 20 00 22` · `27 01 → 67 01 557ADE6F` · `27 02 <key> → 67 02`) · 기준/결함 공용 `DiagFirewall`(판정 8단계 · 감사 카운터 · 재부팅·규칙 적재) · 불일치 분류 `classify_mismatch` · `FirewallMonitor`(도메인 8 · 래치 · cascade) · 합성 결함 코드 16종(E911~E9FF)을 제공한다. 표식 프로브 17행은 `src:ext_port_read → 7F2211(source_port)` · `src:forged_read → 7F2211(source_addr)` · `rate1:read4 → 7F2222` · `rate2:mix4 → 7F2222` · `func:write_broadcast → 7F2E11` · `func:routine_broadcast → 7F3111` · `ss:download_default → 7F3411` · `ss:write_locked → 7F2E33` · `ss:routine_locked → 7F3133` · `ss:read_programming → 7F2211` · `ss:reset_default → 7F1111` · `ss:io_control_extended → 7F2F11` · `rb:write_default → 7F2E11` · `ru:io_control_default → 7F2F11` 등을 게이트 계약에 고정했다.

| 갈래 | 무엇을 쟀나 | 실측 (2026-12-26, Linux x86_64 · 4 vCPU · CPython 3.12.16 · 고정 시드 20261242 · 합성 시뮬레이션 · 실행 약 31.4초) |
|---|---|---|
| 정상 3갈래 × 200회 | 오탐·여유 | 인가된 진단 흐름 5,800교환(전달 4,400·차단 1,400) · 경계 프로브 10,600(전달 7,000·차단 3,600·기능 주소 1,000) · 재부팅·규칙 적재 2,600(전달 800·차단 1,800·재부팅 400·규칙 적재 200·재적재 200) → **0/600 (0.0 %, Wilson 95 % 상한 0.6362 %)** · 교환 19,000 · 전달 12,200 · 차단 6,800 · 부정 응답 6,800 · 긍정 응답 12,200 · 이벤트 0 |
| SOURCE 2종 | 출처·브리지 | untrusted_port_bridge_bypass 200 ms(복구 1940 ms) · spoofed_tester_source_forwarded 280 ms(2020 ms) — 200/200 |
| WHITELIST 3종 | 세션 허용 목록 | default 80 ms(3940 ms) · extended 320 ms(4180 ms) · programming 720 ms(4580 ms) — 200/200 |
| BLACKLIST 1종 | 우선순위 역전 | blacklist_priority_inverted 1600 ms(5460 ms) — 200/200 |
| SECURITY 2종 | 보안 잠금 | write 400 ms(4260 ms) · routine 480 ms(4920 ms) — 200/200 |
| FUNCTIONAL 2종 | 기능 주소 | write 400 ms(3380 ms) · routine 480 ms(3460 ms) — 200/200 |
| RATE 2종 | 속도 제한 | missing 280 ms(2470 ms·사유 2건/시행) · keyed_by_sid 550 ms(2750 ms·3건/시행) — 200/200 |
| RULE 2종 | 재부팅·규칙 표 | rules_not_loaded_after_reboot 140 ms(6680 ms·3건/시행) · rule_table_index_overflow 80 ms(7660 ms) — 200/200 |
| NRC 1종 | 부정 응답 코드 | nrc_mapping_error 80 ms(4180 ms·2건/시행) — 200/200 |
| 의도된 한계 | 감사 로그 누락 | audit_log_drop_unobservable — 차단 34 대비 감사 기록 0(누락 34건/시행) · 사유 0 · 탐지 **0/200**(Wilson 상한 1.8845 %) |
| 합계 · 게이트 | 탐지·격리·복구·계약 | 탐지 15종 × 200회 = **3,000/3,000 (100.0 %, Wilson 하한 99.8721 %)** · 격리 3,200 · 복구 3,200 · 한계 0/200 · 대조 오탐 **0/3,200**(상한 0.1199 %) · 교환 304,000 · 전달 195,200 · 차단 108,800 · 기능 주소 16,000 · 재부팅 6,400 · 규칙 적재 3,200 · 재적재 3,200 · 결함 이벤트 4,200 · 감사 누락 6,800 · **1,543/1,543 PASS**(model 283 · normal 98 · scenario 866 · contract 222 · replay 74) · 단위 테스트 135 · 대표 시행 110이벤트(1640 ms `untrusted_port_bridge_bypass`, 시드 14842789361132692930) · 재현 다이제스트 `b9813bd3a7526fd7e52b0d978d2396967dffea804f4b5508a0f24e4b2ded14ca` 일치 |

핵심 교훈: ① **출처 검사는 두 문이다** — 포트 검사(`EXT`)와 출처 주소 검사(`0x0E6`)가 따로이고, 출처 주소 결함은 `EXT` 포트를 열지 않는다. ② **허용 목록은 세션마다 세 벌이다** — 같은 `0x34` 라도 default(80 ms)·extended(320 ms)에서, 같은 허용 목록 누락이라도 세션별로 다른 시점(programming 은 `0x22` 로 720 ms)에 걸린다. ③ **블랙리스트는 화이트리스트보다 먼저다** — `0x11` 은 default 허용 목록에 있지만 블랙리스트가 이겨야 하고, 우선순위를 뒤집으면 `51 01` 로 리셋까지 실행된다(1600 ms). ④ **보안 잠금과 기능 주소는 별도 문이다** — 같은 `0x2E` 라도 보안 잠금은 `7F 2E 33`(400 ms), 기능 주소 제한은 `7F 2E 11`(400 ms)로 다른 코드·다른 도메인이다. ⑤ **속도 제한은 키가 계약이다** — 테스터별 카운터가 빠지면 같은 SID 버스트의 4·5번째가(280 ms), 카운터 키가 SID 로 바뀌면 서비스를 섞은 버스트의 4~6번째가(550 ms) 통과한다. ⑥ **재부팅·규칙 표는 상태를 본다** — 규칙이 로드되지 않은 빈 표는 fail-open 으로 모든 허용 목록 검사를 무력화해 6,140 ms 에 걸리고, 17번째 규칙의 4비트 래핑은 슬롯 0 을 덮어써 벤더 SID `0x2F` 하나만 연다(7,140 ms). 두 결함 모두 표가 기준과 같아진 관측(재부팅·재적재)에서만 복구된다. ⑦ **감사 로그는 교환 밖이다** — 차단 34건의 감사 기록이 0건이어도 응답·전달이 같으면 감독관은 아무것도 못 본다(한계 0/200). 한계: 실제 차량·게이트웨이·방화벽이 아닌 표준 라이브러리 합성 시뮬레이션이고 포트 2종·세션 3종·서비스 12종·대표 ECU 1대·규칙 슬롯 16개·고정 스케줄 단일 테스터 흐름으로 단순화했으며 CAN 프레임·ISO-TP·실제 게이트웨이 라우팅 표·다중 ECU·동적 규칙 갱신 프로토콜·퍼징은 넣지 않았다. 다음 편 후보: 0x2F·0x31 보안 레벨 매트릭스, SecOC(CMAC) 키 수명, 시즌 3 중간 점검, 진단 세션 타임아웃(S3) 감독.

## 73. UDS 0x2F·0x31 보안 레벨·선행 조건·안전 해제 결함 주입 (차량 SW QA #20)

```bash
python3 experiments/vehicle_sw/uds_io_routine/io_sim.py \
    --json reports/vehicle-sw-iodiag20/run.json   # ~10~14 s
python3 experiments/vehicle_sw/uds_io_routine/gate_io20.py \
    --from-json reports/vehicle-sw-iodiag20/run.json \
    --gate-json reports/vehicle-sw-iodiag20/gate.json \
    --txt reports/vehicle-sw-iodiag20/gate-run.txt   # 1674/1674 PASS (model 457 · normal 86 · scenario 835 · contract 222 · replay 74)
python3 -m pytest tests/unit/test_uds_io_routine.py -q            # 126 passed
```

차량 SW QA 시리즈의 스무 번째 실험이다. 실제 차량·ECU·액추에이터·상용 진단기 없이 표준 라이브러리만으로 UDS(ISO 14229 스타일 합성 규칙) InputOutputControlByIdentifier(0x2F)와 RoutineControl(0x31)을 처리하는 가상 ECU 한 대를 만들었다. 서비스 7종(0x10·0x11·0x22·0x27·0x2F·0x31·0x3E), 세션 3종(default·programming·extended), 보안 레벨 2종(level 1 = 0x27 01/02 · level 2 = 0x27 03/04), 0x2F 제어 옵션 4종(0x00 returnControlToECU · 0x01 resetToDefault · 0x02 freezeCurrentState · 0x03 shortTermAdjustment), 0x2F 대상 2종(fan_duty 0xF1A0 · level 1 · 기본 출력 0x40, throttle_override 0xF1B0 · level 2 · 기본 출력 0x20), 0x31 루틴 3종(fan_self_test 0x0201 · level 1 · 240 ms, fan_learn 0x0203 · level 1 · 480 ms · 배터리, calibration_write 0x0301 · level 2 · 320 ms · 배터리·도어)이다. 선행 조건·인터록은 속도 0 km/h · 배터리 ≥ 11,500 mV · 도어 닫힘, S3 타임아웃 600 ms 이며, 세션 전이·S3 타임아웃·ECU 리셋 때 보안을 잠그고 실행 중 루틴을 멈추며 활성 강제 제어를 해제(상태 DID 0x22 0xF1F0 이 모드·출력을 드러낸다). 스케줄은 15,420 ms 11구간 — 명목(0~2,960) → 속도(2,960~3,680, 3,280 ms 30 km/h) → 배터리(3,680~4,400, 4,000 ms 10.8 V) → 도어(4,400~5,120, 4,720 ms 열림) → 세션·보안(5,120~6,320) → 세션 복귀(6,320~7,440, 6,800 ms 10 01) → S3 타임아웃(7,440~9,260, 700 ms 무요청 뒤 8,700 ms 상태 읽기) → 루틴 상태(9,260~11,900) → 길이 검사(11,900~12,620) → 서브펑션 NRC(12,620~13,580) → 마무리(13,580~15,420)로 159요청 · 환경 자극 17회다. 감독관은 8개 도메인(SECURITY · PRECOND · INTERLOCK · RELEASE · STATE · TIMING · LENGTH · NRC)의 불변식을 감시하고 사유 15종 + 미분류 센티널 1종(EA11~EAFF)을 쓴다. 고정 시드(SplitMix64 · 20261243)로 정상 흐름 3갈래 × 200회, 결함 시나리오 15종 × 200회 + 의도된 한계 1종 × 200회 + 같은 시드 정상 대조 200회/종을 돌렸다.

| 시나리오 | 결함 주입 (창 ms) | 탐지 | 격리·복구 | 도메인 | 첫 탐지 ms | 복구 시각 ms | 대조 오탐 |
|---|---|---|---:|---|---:|---:|---:|
| io_control_without_security | 5120~5440 보안 미해제 0x2F 통과 | 200/200 | 200·200 | SECURITY | 240 | 5660 | 0/200 |
| routine_start_without_security | 5120~5520 보안 미해제 0x31 시작 통과 | 200/200 | 200·200 | SECURITY | 320 | 5740 | 0/200 |
| security_level_underflow | 5760~5920 level 1 로 level 2 대상 통과 | 200/200 | 200·200 | SECURITY | 80 | 6140 | 0/200 |
| io_control_at_speed | 2960~3360 속도 검사 누락 | 200/200 | 200·200 | PRECOND | 320 | 3580 | 0/200 |
| io_control_in_default_session | 5120~5280 세션 검사 누락 | 200/200 | 200·200 | PRECOND | 80 | 5500 | 0/200 |
| battery_low_interlock_ignored | 3680~4080 배터리 인터록 누락 | 200/200 | 200·200 | INTERLOCK | 320 | 4300 | 0/200 |
| door_open_interlock_ignored | 4400~4800 도어 인터록 누락 | 200/200 | 200·200 | INTERLOCK | 320 | 5020 | 0/200 |
| return_control_omitted_on_session_change | 6800~6880 default 복귀 미해제 | 200/200 | 200·200 | RELEASE | 80 | 7200 | 0/200 |
| s3_timeout_control_stuck | 8000~8780 S3 타임아웃 미해제 | 200/200 | 200·200 | RELEASE | 700 | 9020 | 0/200 |
| routine_duplicate_start_allowed | 9580~9740 중복 start 수락 | 200/200 | 200·200 | STATE | 80 | 10060 | 0/200 |
| routine_stop_without_start_allowed | 10620~10780 start 없이 stop 수락 | 200/200 | 200·200 | STATE | 80 | 11000 | 0/200 |
| routine_results_without_start_allowed | 11340~11500 start 없이 결과 수락 | 200/200 | 200·200 | STATE | 80 | 11720 | 0/200 |
| routine_result_before_complete | 10140~10300 완료 전 결과 반환 | 200/200 | 200·200 | TIMING | 80 | 10620 | 0/200 |
| invalid_length_accepted | 11900~12380 0x2F 길이 검사 누락 | 200/200 | 200·200 | LENGTH | 320 | 12600 | 0/200 |
| subfunction_nrc_error | 12620~13100 0x12→0x11 매핑 오답 | 200/200 | 200·200 | NRC | 320 | 13320 | 0/200 |
| audit_log_drop_unobservable (한계) | 0~15420 감사 로그 누락 | **0/200** | 200·200 | — | — | — | 0/200 |

`io_model.py` 는 0x2F 대상·루틴 정의 · 시드·키 파생(`seed_for`·`derive_key`: 시행 시드 20261243 → seed_l1 `F9F70A2E` · key_l1 `73726074` · 틀린 키 `737260F4` · seed_l2 `DA35D0FD` · key_l2 `921F09E5`) · 루틴 결과(`routine_result_bytes`: fan_self_test `30E4` · fan_learn `4F6C` · calibration_write `4B5A`) · 환경 스냅샷 `Env`(속도 · 배터리 mV · 도어) · 요청 인코더 · 기준/결함 공용 `UdsEcu`(처리 순서: 길이 → 세션 → DID/RID → 제어 옵션·서브펑션 → 보안 레벨 → 선행 조건·인터록 → 상태 기계 · S3 `tick` · 세션 전이 `_transition` · 감사 계수) · 불일치 분류 `classify_mismatch` · `ControlMonitor`(도메인 8 · 래치 · cascade · RELEASE 는 수렴 시에만 해제) · 합성 결함 코드 16종(EA11~EAFF)을 제공한다. 표식 프로브 49행은 `ac:io_default_denied 2FF1A00380 → 7F2F7F` · `ac:io_no_security_denied → 7F2F33` · `ac:routine_no_security_denied 31010201 → 7F3133` · `ac:underflow_denied 2FF1B00399 → 7F2F33` · `sp:io_at_speed_denied → 7F2F22` · `bt:io_low_battery_denied → 7F2F22` · `dr:io_door_open_denied → 7F2F22` · `sr:status_frozen 22F1F0 → 62F1F002400020` · `sr:status_after_default → 62F1F000400020` · `s3:status_after_timeout → 62F1F000400020` · `rs:fan_learn_dup_start 31010203 → 7F3122` · `rs:fan_learn_results_early 31030203 → 7F3122` · `rs:fan_learn_results_2 → 710302034F6C` · `rs:fan_learn_stop_done 31020203 → 7F3124` · `rs:results_without_start → 7F3124` · `ln:short_record_denied 2FF1A003 → 7F2F13` · `ln:extra_record_denied 2FF1A00000 → 7F2F13` · `nf:unsupported_sub_denied 31040201 → 7F3112` · `nf:unsupported_option_denied 2FF1A004 → 7F2F12` 등을 게이트 계약에 고정했다.

| 갈래 | 무엇을 쟀나 | 실측 (2026-12-26, Linux x86_64 · 4 vCPU · CPython 3.12.16 · 고정 시드 20261243 · 합성 시뮬레이션 · 실행 약 10~14초) |
|---|---|---|
| 정상 3갈래 × 200회 | 오탐·여유 | 명목 제어 흐름 9,800교환(0x2F 2,400 · 0x31 2,000 · 부정 2,000) · 선행 조건·보안 매트릭스 8,400(3,400 · 200 · 1,400) · 해제·루틴 경계 13,600(2,000 · 3,000 · 1,800) → **0/600 (0.0 %, Wilson 95 % 상한 0.6362 %)** · 교환 31,800 · 0x2F 7,800 · 0x31 5,200 · 부정 5,200 · 긍정 26,600 · 이벤트 0 |
| SECURITY 3종 | 보안 레벨 매트릭스 | io_control_without_security 240 ms(복구 5660 ms) · routine_start_without_security 320 ms(5740 ms) · security_level_underflow 80 ms(6140 ms) — 200/200 |
| PRECOND 2종 | 속도·세션 선행 조건 | io_control_at_speed 320 ms(3580 ms) · io_control_in_default_session 80 ms(5500 ms) — 200/200 |
| INTERLOCK 2종 | 배터리·도어 인터록 | battery_low_interlock_ignored 320 ms(4300 ms) · door_open_interlock_ignored 320 ms(5020 ms) — 200/200 |
| RELEASE 2종 | 세션 복귀·S3 타임아웃 해제 | return_control_omitted_on_session_change 80 ms(7200 ms) · s3_timeout_control_stuck 700 ms(9020 ms) — 200/200 |
| STATE 3종 | 루틴 상태 기계 | routine_duplicate_start_allowed 80 ms(10060 ms) · routine_stop_without_start_allowed 80 ms(11000 ms) · routine_results_without_start_allowed 80 ms(11720 ms) — 200/200 |
| TIMING 1종 | 루틴 완료 시점 | routine_result_before_complete 80 ms(10620 ms) — 200/200 |
| LENGTH 1종 | 0x2F 길이 검사 | invalid_length_accepted 320 ms(12600 ms · 사유 2건/시행) — 200/200 |
| NRC 1종 | 서브펑션 NRC 매핑 | subfunction_nrc_error 320 ms(13320 ms · 사유 2건/시행) — 200/200 |
| 의도된 한계 | 감사 로그 누락 | audit_log_drop_unobservable — 감사 대상 34 대비 기록 0(누락 34건/시행) · 사유 0 · 탐지 **0/200**(Wilson 상한 1.8845 %) |
| 합계 · 게이트 | 탐지·격리·복구·계약 | 탐지 15종 × 200회 = **3,000/3,000 (100.0 %, Wilson 하한 99.8721 %)** · 격리 3,200 · 복구 3,200 · 한계 0/200 · 대조 오탐 **0/3,200**(상한 0.1199 %) · 교환 508,800 · 0x2F 124,800 · 0x31 83,200 · 부정 83,200 · 긍정 425,600 · 결함 이벤트 3,400 · 감사 누락 6,800 · **1,674/1,674 PASS**(model 457 · normal 86 · scenario 835 · contract 222 · replay 74) · 단위 테스트 126 · 대표 시행 188이벤트(5360 ms `io_control_without_security`, 시드 14520471745613409841) · 재현 다이제스트 `a376705e525cbc4520a4b313cf7e826b8ac191dcf6446daf8af0f203e8378fae` 일치 |

핵심 교훈: ① **보안은 한 문이 아니라 레벨 문이다** — 같은 `0x2F` 라도 보안 미해제(0x2F·레벨 0 → 240 ms)와 레벨 부족(0xF1B0·레벨 1 → 80 ms)이 다른 코드 경로이고 `0x31` 은 또 다른 문이다(320 ms). ② **선행 조건과 인터록은 응답 코드가 같아도 도메인이 다르다** — 속도(320 ms) · 배터리(320 ms) · 도어(320 ms)가 모두 `7F 2F 22` 이지만 자극과 검사 도메인으로 갈린다. ③ **안전 해제는 상태 DID 로만 보인다** — 세션 복귀(80 ms)와 S3 타임아웃(700 ms) 모두 응답은 그대로 긍정이고 상태 DID 의 모드 바이트(0x02 · 0x03 대 0x00)가 다를 때만 잡힌다. 마지막 해제 원인이 두 사유를 가른다. ④ **루틴 상태 기계는 세 관문이다** — 중복 start(80 ms) · 미시작 stop(80 ms) · 미시작 결과(80 ms)가 `7F 31 22` · `7F 31 24` · `7F 31 24` 로 갈리고 완료 전 결과(80 ms)는 같은 `7F 31 22` 라도 TIMING 도메인이다. ⑤ **길이와 NRC 는 문 앞의 문이다** — 4바이트 `2F F1 A0 03` 과 남는 바이트 `2F F1 A0 00 00` 이 둘 다 `7F 2F 13`(320 ms, 사유 2건)으로 걸리고 서브펑션 `0x12` 를 `0x11` 로 바꾸는 결함은 `7F 31 12` → `7F 31 11`(320 ms, 사유 2건)으로만 드러난다. ⑥ **감사 로그는 교환 밖이다** — 감사 기록 34건이 0건이어도 응답·상태가 같으면 감독관은 아무것도 못 본다(한계 0/200). 한계: 실제 차량·ECU·액추에이터가 아닌 표준 라이브러리 합성 시뮬레이션이고 서비스 7종·0x2F 대상 2종·루틴 3종·보안 레벨 2종·환경 자극 3종(속도·배터리·도어)·고정 스케줄 단일 테스터 흐름으로 단순화했으며 CAN 프레임·ISO-TP·P2/P2* 타이밍·실제 액추에이터 동역학·다중 ECU·퍼징은 넣지 않았다. 다음 편 후보: SecOC(CMAC) 키 수명, 시즌 3 중간 점검, 진단 세션 타임아웃(S3) 감독, 0x2F 제어 권한 양도.

## 74. DEM 영구 DTC·에이징 주기 백업·리셋 내구성 결함 주입 (차량 SW QA #21)

```bash
python3 experiments/vehicle_sw/dem_permanent_dtc/dem_sim.py \
    --json reports/vehicle-sw-dem21/run.json   # ~43 s
python3 experiments/vehicle_sw/dem_permanent_dtc/gate_dem21.py \
    --from-json reports/vehicle-sw-dem21/run.json \
    --gate-json reports/vehicle-sw-dem21/gate.json \
    --txt reports/vehicle-sw-dem21/gate-run.txt   # 1502/1502 PASS (model 312 · normal 79 · scenario 190 · contract 900 · replay 21)
python3 -m pytest tests/unit/test_dem_permanent_dtc.py -q            # 138 passed
```

차량 SW QA 시리즈의 스물한 번째 실험이다. 실제 차량·ECU·DEM·NVM 플래시·상용 진단기 없이 표준 라이브러리만으로 UDS(ISO 14229 스타일 합성 규칙) ReadDTCInformation(0x19 0x01·0x02·0x04·0x06·0x09·0x0A·0x15)과 ClearDiagnosticInformation(0x14)을 처리하는 가상 DEM 한 대를 만들었다. 서비스 6종(0x10·0x11·0x14·0x19·0x22·0x3E), 세션 2종(default·extended), DID 1개(0xF1F2 = 영구 개수·남은 슬롯·활성 세대·영구 에이징 합), 지원 DTC 5종(P0101 010100 · P0300 030000 · P0420 042000 · P0562 056200 · P0171 017100)과 8비트 상태 바이트(0x01 testFailed · 0x02 testFailedThisOperationCycle · 0x04 pendingDTC · 0x08 confirmedDTC · 0x10 testNotCompletedSinceLastClear · 0x20 testFailedSinceLastClear · 0x40 testNotCompletedThisOperationCycle · 0x80 permanentDTC 합성 비트)이다. 확정(confirmedDTC) 상태로 동작 사이클(power_off)이 끝나면 영구 비트를 세우고 영구 슬롯(3개)에 배정하며, 슬롯이 차면 기존 영구 DTC 를 퇴거하지 않고 승격을 보류한다. 에이징은 워밍업 최소 상승 22 °C · 최소 가동 1,800 ms · 최소 주행 800 m 를 모두 채우고 그 사이클 시험이 완료·통과한 확정·영구 DTC 만 1 오르고 임계 3 에서 해제(상태 0x50 · 발생·스냅샷·에이징 0 · 슬롯 반환)하며, 재발하면 카운터를 0 으로 되돌리고 보류(pendingDTC)만 있는 DTC 는 세지 않는다. 에이징 카운터는 NVM 이중 뱅크에 gen 1B · aging 1B · CRC-16(다항식 0x1021 · 초기 0xFFFF, dtc 3B + gen + aging) 레코드로 번갈아 커밋하고, 부팅(0x11 01) 재적재는 CRC 가 맞는 뱅크 중 가장 높은 세대를 고른다(유효 뱅크 없으면 aging 0). 0x14 0xFFFFFF 는 영구 DTC 를 유지(상태 0x80 · 에이징 보존 · 발생 0 · 스냅샷 삭제)하고 나머지를 초기화하며, 커밋 1회마다 마모 1(합성 예산 160)이다. 스케줄은 19,440 ms 14구간 · 243스텝(요청 75 · 워밍업 자극 23 · 시험 결과 41 · 전원 전이 103 · NVM 손상 1) — 명목·승격·0x14 경계(0~3,200) → 소거·리셋 경계(3,200~4,640) → 워밍업 자격(4,640~6,800, 미달 3종 + 통과 1) → 커밋·리셋 내구성(6,800~8,320) → CRC 손상 백업 복구(8,320~9,600) → 오래된 뱅크(9,600~10,400) → 승격 누락(10,400~12,160) → 보류 조기 에이징(12,160~14,000) → 레코드 상태 비트(14,000~14,560) → 재발 초기화(14,560~15,520) → 슬롯 포화 퇴거(15,520~16,560) → 영구 목록 누락(16,560~16,960) → 리셋 유실(16,960~18,320) → 워밍업 중복 증가(18,320~19,440)다. 감독관은 8개 도메인(PROMOTION · CLEAR · AGING · CYCLE · NVM · RECORD · SLOT · READ)의 불변식을 감시하고 사유 13종 + 미분류 센티널 1종(EB11~EBFF)을 쓴다. 고정 시드(SplitMix64 · 20261244)로 정상 흐름 3갈래 × 200회, 결함 시나리오 13종 × 200회 + 의도된 한계 1종 × 200회 + 같은 시드 정상 대조 200회/종을 돌렸다.

| 시나리오 | 결함 주입 (창 ms) | 탐지 | 격리·복구 | 도메인 | 첫 탐지 ms | 복구 시각 ms | 대조 오탐 |
|---|---|---|---:|---|---:|---:|---:|
| clear_removes_permanent_dtc | 3760~3850 0x14 소거가 영구 DTC 삭제 | 200/200 | 200·200 | CLEAR | 3840 | 4460 | 0/200 |
| warmup_insufficient_clears_permanent | 5280~6170 미달 워밍업을 에이징으로 계산 | 200/200 | 200·200 | CYCLE | 5360 | 6620 | 0/200 |
| warmup_counter_double_increment | 18400~18890 한 워밍업에 에이징 2회 | 200/200 | 200·200 | CYCLE | 18480 | 19420 | 0/200 |
| nvm_commit_lost_on_reset | 7440~7690 커밋 전 리셋으로 에이징 유실 | 200/200 | 200·200 | NVM | 7600 | 7980 | 0/200 |
| backup_crc_recovery_failed | 8880~8970 손상 뱅크 CRC 무시 | 200/200 | 200·200 | NVM | 8960 | 9260 | 0/200 |
| aging_backup_stale_restored | 9760~9850 부팅 때 가장 오래된 뱅크 | 200/200 | 200·200 | NVM | 9840 | 10140 | 0/200 |
| confirmed_permanent_promotion_missing | 11360~11450 확정→영구 승격 누락 | 200/200 | 200·200 | PROMOTION | 11440 | 11740 | 0/200 |
| pending_early_aging | 12560~13450 보류 DTC 조기 에이징 | 200/200 | 200·200 | AGING | 12640 | 13980 | 0/200 |
| snapshot_status_bit_mismatch | 14080~14250 레코드 상태 바이트 0x80 누락 | 200/200 | 200·200 | RECORD | 14160 | 14540 | 0/200 |
| aging_not_reset_on_recurrence | 14720~14810 재발 때 에이징 미초기화 | 200/200 | 200·200 | AGING | 14800 | 15340 | 0/200 |
| permanent_slot_eviction | 15840~15930 슬롯 포화 시 최고참 퇴거 | 200/200 | 200·200 | SLOT | 15920 | 16220 | 0/200 |
| permanent_lost_after_reset | 17520~17930 영구 비트 NVM 미커밋 | 200/200 | 200·200 | NVM | 17920 | 18220 | 0/200 |
| permanent_read_list_missing | 16560~16650 0x19 0x15 첫 항목 누락 | 200/200 | 200·200 | READ | 16640 | 16940 | 0/200 |
| nvm_write_wear_unobservable (한계) | 0~19441 커밋 마모 4배(448 > 예산 160) | **0/200** | 200·200 | — | — | — | 0/200 |

`dem_model.py` 는 DTC 정의 · 상태 비트 · 요청 인코더 · `WarmStats`(자격 판정) · `Bank`/`bank_crc`(CRC-16) · `snapshot_for`(5바이트 스냅샷: P0101 `5709F63923` · P0300 `5D0B2C382B` · P0420 `56099D3729` · P0562 `5D0B752E2A` · P0171 `5B09D12F21`) · 기준/결함 공용 `DemEcu`(승격 · 에이징 · 해제 · 뱅크 커밋 · 리셋 재적재 · 0x19 7서브펑션 · 0x14 · 0x11 · 0x22 · NRC 5종 · 합성 결함 스위치 14종) · `classify_mismatch` · `ControlMonitor`(도메인 8 · 래치 · active_reason · 사유 13 + 센티널) · 합성 결함 코드 14종(EB11~EBFF)을 제공한다. 시드·CRC 벡터: 시행 시드 20261244 → `seed_for 0 AD195A348D30BF8B` · `1 D0E5E6FA49AF09E2` · CRC-16 빈 입력 `FFFF` · `bank_crc(P0101,0,0) CDE9` · `(P0101,1,1) EEF9` · `(P0101,2,0x5A) 5034`. 표식 프로브 41행(요청 → 응답)은 `init_read_permanent 1915 → 5915FF` · `lc_fail_pending 190A → 590AFF01010027…` · `lc_fail_ext → 5906010100270101000001` · `lc_promoted_permanent 1915 → 5915FF010100AF` · `lc_promoted_did 22F1F2 → 62F1F201020200` · `lc_cycle_start_permanent → 5915FF010100EC` · `lc_clear 14FFFFFF → 54` · `lc_after_clear_permanent → 5915FF01010080` · `lc_after_clear_snapshot → 7F1931` · `lc_after_clear_ext → 5906010100800100000002` · `lc_warm1_ext → 5906010100800100010103` · `lc_unqualified_ext → 5906010100800100010103` · `lc_warm2_ext → 5906010100800100020204` · `lc_healed_permanent → 5915FF` · `nrc_bad_subfunction 1907 → 7F1912` · `nrc_short_ext → 7F1913` · `nrc_unknown_dtc → 7F1931` · `nrc_unknown_service 2EF19000 → 7F2E11` · `nrc_bad_clear_group 14000000 → 7F1431` · `nrc_bad_reset_sub 1102 → 7F1112` 등을 게이트 계약에 고정했다.

| 갈래 | 무엇을 쟀나 | 실측 (2026-12-27, Linux x86_64 · 4 vCPU · CPython 3.12.16 · 고정 시드 20261244 · 합성 시뮬레이션 · 실행 약 43초) |
|---|---|---|
| 정상 3갈래 × 200회 | 오탐·여유 | 전체 수명주기(14구간) 15,000교환 · 소거·리셋 경계(2구간) 5,200 · 워밍업·백업·에이징(6구간) 4,800 → **0/600 (0.0 %, Wilson 95 % 상한 0.6362 %)** · 교환 25,000 · 조회 22,400 · 긍정 24,600 · 부정 400(NRC 0x31) · 해제 800 · 승격 2,000(보류 1,000) · 리셋 1,800 · 소거 800 · 커밋 36,600 · 마모 36,600 · 이벤트 0 |
| CLEAR 1종 | 0x14 경계 | clear_removes_permanent_dtc 3840 ms(복구 4460 ms·사유 5건/시행) — 200/200 |
| CYCLE 2종 | 워밍업 자격·계수 | warmup_insufficient_clears_permanent 5360 ms(6620 ms·13건/시행) · warmup_counter_double_increment 18480 ms(19420 ms·9건/시행) — 200/200 |
| NVM 4종 | 커밋·CRC·세대·리셋 유실 | nvm_commit_lost_on_reset 7600 ms(7980 ms·2건) · backup_crc_recovery_failed 8960 ms(9260 ms) · aging_backup_stale_restored 9840 ms(10140 ms) · permanent_lost_after_reset 17920 ms(18220 ms) — 200/200 |
| PROMOTION 1종 | 확정→영구 승격 | confirmed_permanent_promotion_missing 11440 ms(11740 ms) — 200/200 |
| AGING 2종 | 보류 에이징·재발 초기화 | pending_early_aging 12640 ms(13980 ms·14건/시행) · aging_not_reset_on_recurrence 14800 ms(15340 ms·4건/시행) — 200/200 |
| RECORD 1종 | 스냅샷·확장 상태 비트 | snapshot_status_bit_mismatch 14160 ms(14540 ms·2건/시행) — 200/200 |
| SLOT 1종 | 슬롯 포화 퇴거 | permanent_slot_eviction 15920 ms(16220 ms) — 200/200 |
| READ 1종 | 0x19 0x15 영구 목록 | permanent_read_list_missing 16640 ms(16940 ms) — 200/200 |
| 의도된 한계 | NVM 마모 4배 | nvm_write_wear_unobservable — 기준 112 · 결함 448 대 예산 160 · 사유 0 · 탐지 **0/200**(Wilson 상한 1.8845 %) |
| 합계 · 게이트 | 탐지·격리·복구·계약 | 탐지 13종 × 200회 = **2,600/2,600 (100.0 %, Wilson 하한 99.8525 %)** · 격리 2,800 · 복구 2,800 · 한계 0/200 · 대조 오탐 **0/2,800**(상한 0.137 %) · 교환 210,000 · 조회 190,400 · 부정 2,800 · 긍정 207,200 · 결함 이벤트 11,000 · 해제 8,400 · 승격 16,800 · 마모(기준/결함) 313,600/382,600 · **1,502/1,502 PASS**(model 312 · normal 79 · scenario 190 · contract 900 · replay 21) · 단위 테스트 138 · 대표 추적 94이벤트(14구간 · 요청 75 · 결함 5, 시드 12473099824732880779) · 재현 다이제스트 `69df55fc9e2faa55` 일치 |

핵심 교훈: ① **영구 DTC 의 적은 0x14 가 아니라 워밍업 사이클이다** — 0x14 는 영구 비트(0x80)를 남기고 스냅샷만 지운다(3840 ms). 미달 워밍업 세 종류(상승 10 °C · 가동 1000 ms · 셋 다 미달)는 기준에서 에이징을 0 에 묶어 두지만, 이들을 세면 해제가 3사이클로 당겨진다(5360 ms). ② **승격은 사이클 끝에서 하고, 슬롯은 퇴거하지 않는다** — 확정(0x2F)은 같은 사이클 안에서 0xAF 로 승격되지 않고 `power_off` 에서 0xAF 가 된다. 슬롯 3개가 차면 네 번째 확정은 보류(0x6C)로 남고, 기준은 최고참을 지키는데 결함은 P0101 의 0x80 을 벗겨 P0300 을 끼워 넣는다(15920 ms · 0x19 0x15 목록이 [P0420, P0171, P0300]). ③ **NVM 내구성은 세대와 CRC 로만 보인다** — 워밍업 커밋 전 리셋은 0x19 0x06 활성 세대 바이트(5 대 4)와 리셋 뒤 에이징(1 대 0)으로 드러나고(7600 ms), 활성 뱅크의 에이징을 `^0x5A` 로 뒤집으면 CRC 가 맞는 옛 뱅크(에이징 1)로 떨어져야 하는데 결함은 손상 뱅크(0x58)를 그대로 읽는다(8960 ms). 유효 뱅크가 둘일 때 가장 낮은 세대를 고르면 리셋 뒤 에이징이 2 대 1 로 어긋난다(9840 ms). ④ **리셋 내구성은 커밋 시점이 계약이다** — 승격된 영구 비트(0xAF)를 NVM 에 쓰지 않으면 리셋 직전까지 RAM 상태가 같아 보이지만 `0x11 01` 재적재에서 사라진다(17920 ms). ⑤ **재발은 카운터를 0 으로 되돌린다** — 에이징 1 에서 재발하면 기준은 0 으로 돌아가고 뱅크에도 0 이 커밋되는데, 결함은 1 을 유지해 다음 워밍업에서 3 에 닿아 일찍 해제한다(14800 ms). ⑥ **보류는 아직 확정이 아니다** — 보류만 있는 P0562 는 워밍업 통과 사이클에서 기준은 보류를 지우지만, 결함은 에이징을 시작해 3사이클 뒤 레코드를 초기화한다(12640 ms · 0x19 0x06 에이징 1). ⑦ **스냅샷·확장 데이터는 상태 바이트를 복사한다** — 0x19 0x06·0x04 응답의 상태 바이트에서 0x80 만 빠뜨려도 0x0A·0x09·0x15 가 모두 정상인데 감독관에 걸린다(14160 ms). ⑧ **마모는 응답 밖이다** — 커밋 마모를 4배로 세어 448 > 예산 160 이어도 응답·상태가 같으면 보이지 않는다(한계 0/200). 한계: 실제 차량·ECU·DEM·NVM 플래시가 아닌 표준 라이브러리 합성 시뮬레이션이고 DTC 5종·슬롯 3개·에이징 임계 3·워밍업 조건 3종·뱅크 2개·고정 스케줄 단일 테스터 흐름으로 단순화했으며 CAN 프레임·ISO-TP·P2/P2* 타이밍·실제 플래시 센서 셀·다중 ECU·랜덤 퍼징은 넣지 않았다. 다음 편 후보: SecOC(CMAC) 키 수명, 시즌 3 중간 점검, 진단 세션 타임아웃(S3) 감독, DEM 이벤트 메모리 우선순위.

## 75. 차량 SW 시즌 2~3(#13~#22) 통합 회귀 매트릭스와 총결산 (차량 SW QA #22)

```bash
python3 experiments/vehicle_sw/season23_summary/run_summary.py \
    --json reports/vehicle-sw-summary22/run.json   # ~0.4 s
python3 experiments/vehicle_sw/season23_summary/gate_summary22.py \
    --from-json reports/vehicle-sw-summary22/run.json \
    --gate-json reports/vehicle-sw-summary22/gate.json \
    --txt reports/vehicle-sw-summary22/gate-run.txt   # 407/407 PASS (contract 16 · traceability 119 · coverage 140 · performance 17 · determinism 10 · aggregate 99 · replay 6)
python3 -m pytest tests/unit/test_season23_summary.py -q            # 119 passed
```

차량 SW QA 시리즈의 스물두 번째 편이자 시즌 2(#13~#17)와 시즌 3(#18~#22) 10편의 총결산이다. 새 가상 차량 시뮬레이션을 더하지 않고, `experiments/vehicle_sw/*` 9개 모듈(#13~#21)의 README 실측(표 형식 #13~#17, 요약 행 형식 #18~#21) · 시뮬레이션 정의(`SCENARIO_SPECS`/`SCENARIOS`)의 시나리오·한계 키 · 각 게이트의 `TOTALS_CONTRACT`/`META_CONTRACT` 골든 계약 · `tests/unit/test_*.py` 수집 수(함수 × parametrize 인자) · `.git/logs/HEAD` 커밋을 저장소 파일에서 직접 읽어 하나의 회귀 매트릭스로 묶는다. 실제 차량·ECU·HIL 장비·상용 진단기가 아닌 표준 라이브러리 합성 실험 기록의 집계다.

| # | 모듈 | 시드 | 시나리오 | 한계 | 탐지 | 격리 | 복구 | 게이트 | 테스트 | 실행(초) |
|---|---|---|---:|---:|---|---|---|---:|---:|---:|
| 13 | someip_e2e_fanout | 20261236 | 13 | 1 | 2,400/2,400 (100.0 %) | 2,400/2,400 | 2,400/2,400 | 676/676 | 277 | 36.2 |
| 14 | gw_routing_fault | 20261237 | 13 | 1 | 2,400/2,400 (100.0 %) | 2,400/2,400 | 2,400/2,400 | 703/703 | 265 | 57.4 |
| 15 | uds_security_access | 20261238 | 14 | 1 | 2,600/2,600 (100.0 %) | 2,600/2,600 | 2,600/2,600 | 753/753 | 193 | 4.7 |
| 16 | uds_dtc_aging | 20261239 | 14 | 1 | 2,600/2,600 (100.0 %) | 2,600/2,600 | 2,600/2,600 | 796/796 | 90 | 11.0 |
| 17 | order_isolation_shuffle | 20261240 | 15 | 1 | 2,800/2,800 (100.0 %) | 3,000/3,000 | 3,000/3,000 | 1,208/1,208 | 117 | 6.7 |
| 18 | uds_reprogramming | 20261241 | 15 | 1 | 2,800/2,800 (100.0 %) | 3,000/3,000 | 3,000/3,000 | 1,332/1,332 | 114 | 22.9 |
| 19 | diag_firewall | 20261242 | 16 | 1 | 3,000/3,000 (100.0 %) | 3,200/3,200 | 3,200/3,200 | 1,543/1,543 | 135 | 31.4 |
| 20 | uds_io_routine | 20261243 | 16 | 1 | 3,000/3,000 (100.0 %) | 3,200/3,200 | 3,200/3,200 | 1,674/1,674 | 126 | 12.0* |
| 21 | dem_permanent_dtc | 20261244 | 14 | 1 | 2,600/2,600 (100.0 %) | 2,800/2,800 | 2,800/2,800 | 1,502/1,502 | 138 | 43.0 |

- 합계: 모듈 9개 + 총결산 #22 = 10편 · 시나리오 130종(탐지 대상 121 · 의도된 한계 9) · 결함 시행 24,200/24,200 (100.0 %) · 격리 25,200/25,200 · 복구 25,200/25,200 (100.0 %) · 정상 오탐 0/5,400 · 같은 시드 대조 오탐 0/26,000 · 의도된 한계 9종 × 200회 = 1,800회 전부 미탐 0/200 · 게이트 10,187/10,187 PASS(5그룹: contract 2,260 · model 1,909 · normal 766 · replay 376 · scenario 4,876) · 단위 테스트 1,455개 · 시뮬레이션 실행 합 225.3초(최대 #14 57.4초) · README↔게이트 계약 교차 검증 9/9 · 결정론 다이제스트 두 빌드 일치.
- 시즌 소계: 시즌 2(#13~#17) 모듈 5 · 시나리오 69 · 탐지 12,800/12,800 · 격리·복구 13,000 · 게이트 4,136 · 테스트 942 · 실행 116.0초. 시즌 3(#18~#22) 모듈 4(+총결산 #22) · 시나리오 61 · 탐지 11,400/11,400 · 격리·복구 12,200 · 게이트 6,051 · 테스트 513 · 실행 109.3초.
- * #20 의 실행 시간은 README 가 `약 10~14초` 범위로만 적어 두어 중간값 12.0초를 합계에 썼다(상·하한은 `runtime.low_sec`·`high_sec`).
- 격리·복구 시행 범위가 모듈마다 다르다 — #13~#16 은 탐지 대상만(2,400~2,600), #17~#21 은 의도된 한계 200회까지 포함(2,800~3,200)해 합계 25,200회는 각 모듈 공표값의 합이고 같은 분모의 비율로 다시 계산하지 않는다.
- 게이트 407개: contract 16 · traceability 119 · coverage 140 · performance 17 · determinism 10 · aggregate 99 · replay 6. 모듈별 12필드 커버리지 108/108(100.0 %). #12 `matrix.py`(`SUMMARY_NUMBER(12)` 제한)는 건드리지 않았고, 이 모듈의 요약 범위는 #13~#22다. 시드 20261236~20261244 연속, 총결산 시드 20261245.
- 한계: 시뮬레이션을 다시 돌리지 않고 기록·정의·게이트 계약을 읽어 집계하므로 기록이 틀리면 요약도 같은 값을 비춘다. 얕은 클론에서는 커밋 대장 SHA 만 검증하고, 테스트 수집 수는 함수 × parametrize 인자 수 규칙에 의존한다.


## 76. SecOC CMAC·신선도 값·키 수명·재전송 공격 결함 주입 (차량 SW QA #23)

```bash
python3 experiments/vehicle_sw/secoc_cmac/secoc_sim.py \
    --json reports/vehicle-sw-secoc23/run.json   # ~8 s
python3 experiments/vehicle_sw/secoc_cmac/gate_secoc23.py \
    --from-json reports/vehicle-sw-secoc23/run.json \
    --gate-json reports/vehicle-sw-secoc23/gate.json \
    --txt reports/vehicle-sw-secoc23/gate-run.txt   # 1846/1846 PASS (model 157 · normal 161 · scenario 254 · contract 1242 · replay 32)
python3 -m pytest tests/unit/test_secoc_cmac.py -q            # 186 passed
```

차량 SW QA 시리즈의 스물세 번째 실험이다. 실제 차량·ECU·HSM·상용 AUTOSAR SecOC 스택 없이 표준 라이브러리만으로 HMAC-SHA256 앞 3바이트(24비트) 절단 MAC 과 합성 epoch 키(공개 교육용 라벨에서 HMAC 파생)를 쓰는 SecOC 스타일 인증 PDU 검증기를 만들었다. FV 는 TripCounter 16b + ResetCounter 8b + MessageCounter 16b = 5바이트이고, 인증 PDU 는 CAN ID 0x180 · epoch 1B · FV 5B · 페이로드 8B · MAC 3B, FV 동기화 프레임은 CAN ID 0x7F0 · 제안 FV · FV_SYNC 도메인 MAC 이다. 도메인 분리 태그는 `SECOC23|AUTH_PDU|v1|` · `SECOC23|FV_SYNC|v1|` · `SECOC23|GENERIC|v1|` 이고, 검증은 잠금 → epoch 정책(회전 유예 400 ms) → 길이 → MAC(도메인 분리) → 신선도(중앙 창 4 · 동기화 창 12 · 중복·역순 거부) 순이다. 실패 3회면 480 ms 잠금, 빌드 시도 예산 4회, 감독관 도메인 8(FV · MAC · KEY · REPLAY · RESYNC · AUTH · LENGTH · CONFIG)이다. 15구간 150스텝(80 ms · 12,000 ms) 스케줄에서 정상 3갈래 × 200회, 결함 시나리오 14종 × 200회 + 의도된 한계 1종 × 200회 + 같은 시드 정상 대조 200회/종을 돌렸다.

| 시나리오 | 결함 주입 (창 ms) | 탐지 | 격리·복구 | 도메인 | 첫 탐지 ms | 복구 시각 ms | 대조 오탐 |
|---|---|---|---:|---|---:|---:|---:|
| replay_old_frame_accepted | 960~970 같은 FV(msg 10) 재전송 수용 | 200/200 | 200·200 | REPLAY | 960 | 1260 | 0/200 |
| out_of_order_lower_counter_accepted | 1840~1850 msg 5(<8) 역순 수용 | 200/200 | 200·200 | REPLAY | 1840 | 2140 | 0/200 |
| resync_beyond_window_accepted | 2800~2810 전진 폭 13(창 12) 제안 수용 | 200/200 | 200·200 | RESYNC | 2800 | 3100 | 0/200 |
| resync_rolls_counter_backward | 3360~3370 msg 5→2 역행 제안 수용 | 200/200 | 200·200 | RESYNC | 3360 | 3660 | 0/200 |
| key_expired_frame_accepted | 4400~4410 유예 지난 epoch 0 수용 | 200/200 | 200·200 | KEY | 4400 | 4700 | 0/200 |
| key_rotation_not_applied | 4800~4810 epoch 2 회전 미적용 | 200/200 | 200·200 | KEY | 4800 | 5100 | 0/200 |
| key_epoch_rollback_accepted | 5600~5610 폐기 epoch 1 수용 | 200/200 | 200·200 | KEY | 5600 | 5900 | 0/200 |
| mac_excludes_freshness | 6480~6490 FV 없는 MAC 수용 | 200/200 | 200·200 | FV | 6480 | 6780 | 0/200 |
| tampered_payload_accepted | 7280~7290 페이로드 1비트 변조 수용 | 200/200 | 200·200 | MAC | 7280 | 7580 | 0/200 |
| mac_prefix_only_compare | 8080~8090 앞 1바이트만 맞춘 MAC 수용 | 200/200 | 200·200 | MAC | 8080 | 8380 | 0/200 |
| mac_length_mismatch_accepted | 8880~8890 2바이트로 잘린 MAC 수용 | 200/200 | 200·200 | LENGTH | 8880 | 9180 | 0/200 |
| verify_fail_threshold_ignored | 9600~9850 실패 3회 잠금 무시 · 9840 ms 유효 프레임 수용 | 200/200 | 200·200 | AUTH | 9760 | 10140 | 0/200 |
| build_attempt_budget_ignored | 10400~10410 5번째 빌드 시도 허용 | 200/200 | 200·200 | CONFIG | 10400 | 10700 | 0/200 |
| domain_separation_omitted | 11280~11290 GENERIC 도메인 MAC 수용 | 200/200 | 200·200 | AUTH | 11280 | 11580 | 0/200 |
| key_material_leak_unobservable (한계) | 0~12000 키 복사(관측 상태·응답 변화 없음) | **0/200** | 200·200 | — | — | — | 0/200 |

`secoc_model.py` 는 FV 5바이트 · `AuthFrame`/`SyncFrame` · 도메인 분리 MAC 입력 · `derive_epoch_key`(합성 키 앞 8바이트 epoch 0 `0AA7276B74095D4A` · 1 `BB770F1D1072C1ED` · 2 `DD9085B344C95F50`) · `ReceiverState`(키 정책 · 길이 · MAC · 신선도 · 재전송 · 동기화 · 잠금 · 합성 결함 스위치 15종) · `build_result`(예산 4회) · `classify_mismatch` · `ControlMonitor`(도메인 8 · 래치) · SplitMix64 · Wilson 구간을 제공한다. 시드·MAC 벡터: 시행 시드 20261246 → `seed_for 0 7498159C96819B0C` · `1 165499F289E56B77` · `FV(1,2,0x1234) 0001021234` · 샘플 MAC `A6E650` · FV_SYNC 샘플 `F83D6C`. 프로브 27행(요청 → 응답)은 `first_frame_accept ACCEPTED` · `duplicate_rejected REJECT_REPLAY_DUPLICATE` · `older_rejected REJECT_REPLAY_OLD` · `fv_gap_rejected REJECT_FV_GAP` · `window_edge_accept ACCEPTED` · `bad_mac_rejected REJECT_MAC_INVALID` · `short_mac_rejected REJECT_LENGTH_MISMATCH` · `lockout_rejects_valid REJECT_LOCKOUT` · `lockout_expires_accept ACCEPTED` · `grace_epoch_accept ACCEPTED` · `expired_epoch_reject REJECT_KEY_EXPIRED` · `resync_within_window_accept RESYNC_ACCEPTED` · `resync_beyond_window_reject RESYNC_REJECTED_OUT_OF_WINDOW` · `resync_rollback_reject RESYNC_REJECTED_ROLLBACK` · `build_4_attempts_built BUILT` · `build_5_attempts_exhausted BUILD_BUDGET_EXHAUSTED` · `builder_ignored_budget_built BUILT` · `generic_domain_rejected REJECT_MAC_INVALID` · `no_fv_binding_rejected REJECT_MAC_INVALID` · `prefix_only_mac_rejected REJECT_MAC_INVALID` 등을 게이트 계약에 고정했다.

| 갈래 | 무엇을 쟀나 | 실측 (2026-12-27, Linux x86_64 · 4 vCPU · CPython 3.12.16 · 고정 시드 20261246 · 합성 시뮬레이션 · 실행 약 8.2초) |
|---|---|---|
| 정상 3갈래 × 200회 | 오탐·여유 | 전체 흐름(15구간) 검증 25,400 · 신선도·재전송·동기화(5구간) 8,200 · 키 회전·MAC·인증 잠금·빌드(10구간) 17,200 → **0/600 (0.0 %, Wilson 95 % 상한 0.6362 %)** · 검증 50,800(수락 43,600 · 거부 7,200) · 동기화 1,200(수락 400 · 거부 800) · 빌드 800(예산 소진 400) · 회전 800 · 리셋 5,200 · 유실 8,000 · 체크포인트 60,000 · 이벤트 0 |
| REPLAY 2종 | 재전송·역순 | replay_old_frame_accepted 960 ms(복구 1260 ms) · out_of_order_lower_counter_accepted 1840 ms(2140 ms) — 200/200 |
| RESYNC 2종 | 동기화 창·역행 | resync_beyond_window_accepted 2800 ms(3100 ms) · resync_rolls_counter_backward 3360 ms(3660 ms) — 200/200 |
| KEY 3종 | epoch 만료·회전·롤백 | key_expired_frame_accepted 4400 ms(4700 ms) · key_rotation_not_applied 4800 ms(5100 ms) · key_epoch_rollback_accepted 5600 ms(5900 ms) — 200/200 |
| FV 1종 | MAC 의 FV 미결합 | mac_excludes_freshness 6480 ms(6780 ms) — 200/200 |
| MAC 2종 | 페이로드 변조·접두 비교 | tampered_payload_accepted 7280 ms(7580 ms) · mac_prefix_only_compare 8080 ms(8380 ms) — 200/200 |
| LENGTH 1종 | 잘린 MAC 길이 | mac_length_mismatch_accepted 8880 ms(9180 ms) — 200/200 |
| AUTH 2종 | 실패 잠금·도메인 분리 | verify_fail_threshold_ignored 9760 ms(10140 ms·2건/시행) · domain_separation_omitted 11280 ms(11580 ms) — 200/200 |
| CONFIG 1종 | 빌드 시도 예산 | build_attempt_budget_ignored 10400 ms(10700 ms) — 200/200 |
| 의도된 한계 | 키 복사 관측 불가 | key_material_leak_unobservable — 키 사본 15,200회 · 사유 0 · 탐지 **0/200**(Wilson 상한 1.8845 %) |
| 합계 · 게이트 | 탐지·격리·복구·계약 | 탐지 14종 × 200회 = **2,800/2,800 (100.0 %, Wilson 하한 99.863 %)** · 격리 3,000 · 복구 3,000 · 한계 0/200 · 대조 오탐 **0/3,000**(상한 0.1279 %) · 검증 381,000(수락 327,000 · 거부 54,000) · 동기화 9,000(수락 3,000 · 거부 6,000) · 빌드 6,000(기준 시도 24,000/예산 소진 3,000 · 결함 시도 24,200/2,800) · 결함 이벤트 3,000 · 회전 6,000 · 리셋 39,000 · 유실 60,000 · **1,846/1,846 PASS**(model 157 · normal 161 · scenario 254 · contract 1242 · replay 32) · 단위 테스트 186 · 대표 추적 166이벤트(구간 15 · 스텝 150 · 결함 1, 시드 14590797958256889446) · 재현 다이제스트 `c91e7fa5560a77b6` 일치 |

핵심 교훈: ① **신선도 값은 카운터가 아니라 세션 3중 키다** — `(trip, reset, message)` 중 어느 축이 낮아지면 재전송·역순이고 같은 값은 중복이다(960 ms · 1840 ms). ② **MAC 앞 1바이트 비교와 길이 미검사는 따로 열린다** — 접두만 맞춘 위조 MAC 은 8080 ms, 2바이트로 잘린 MAC 은 8880 ms 로 MAC 과 LENGTH 도메인이 갈린다. ③ **FV 는 MAC 입력에 묶여야 한다** — MAC 입력에서 FV 를 빼면 6480 ms 에 가짜 FV 프레임이 수용된다. ④ **키 회전은 active 와 유예 두 축이다** — 4400 ms 만료 epoch 0 · 4800 ms 회전 미적용 · 5600 ms 폐기 epoch 1 롤백이 KEY 도메인 세 사유다. ⑤ **동기화 창과 인증 창은 다르다** — 일반 인증 창은 4, 동기화 창은 12 이며 13 전진(2800 ms)과 역행(3360 ms)이 동기화 도메인에서 갈린다. ⑥ **실패 잠금은 상태로만 보인다** — 실패 3회째 9760 ms 에 잠금 상태가 기준에만 서고, 9840 ms 유효 프레임이 기준에서 거부되는 순간 두 번째 불일치가 난다. ⑦ **빌드 예산은 응답 코드가 다르다** — 5번째 시도를 허용하면 기준 `BUILD_BUDGET_EXHAUSTED` · 결함 `BUILT` 로 10400 ms 에 갈린다. ⑧ **키 유출은 프로토콜 밖이다** — 키 사본을 15,200회 남겨도 응답·상태가 같아 보이지 않는다(한계 0/200). 한계: 실제 차량·ECU·HSM·AUTOSAR SecOC 스택이 아닌 표준 라이브러리 합성 시뮬레이션이고 MAC 은 HMAC-SHA256 절단(24비트)이며 AES-CMAC 이 아니다. CAN 프레임·ISO-TP·SecOC 프로파일·하드웨어 보안 모듈·실제 키 주입·다중 수신기·랜덤 퍼징은 넣지 않았다. 다음 편 후보: 진단 세션 타임아웃(S3) 감독, DEM 이벤트 메모리 우선순위, SecOC 32비트 MAC 비교.

## 77. 후보 제외 드리프트 지도(지표별 ρ̃ 하한) · 후보 제외 상한 (무선 FW QA #28)

```bash
python3 experiments/wireless/day28/loo_drift_map.py \
    --json reports/wireless-day28/run.json   # ~182 s
python3 experiments/wireless/day28/gate28.py --from-json reports/wireless-day28/run.json \
    --json reports/wireless-day28/gate.json --txt reports/wireless-day28/gate-run.txt   # 31/64칸 · 0/8 GREEN · 계약 29/29
python3 -m pytest tests/unit/test_loo_drift_map.py -q                                        # 22 passed
```

27편은 스트림마다 하나인 지도 가중치 `w(S_mean)` 로 12지표에 같은 하한을 걸었고(`EB_X_CM` α drift 3.37 %·B4 62.5 %), 하한 위에 고정 여유 +0.001 을 얹은 `EB_X_CM_M` 만이 2.5 % 문턱을 넘으면서(2.13 %) 램프 B4 를 41.5 % 로 무너뜨렸다. 27편 README 가 남긴 갈래는 "지표별 ρ̃ 상한·하한 비대칭" 과 "버스트 스위치·드리프트 스크린의 역할 분리" 였다. 28편은 하한과 상한을 모두 **후보 지표 j 를 뺀 나머지 11지표의 증거**로 지표마다 따로 정한다(같은 고정 시드 합성 스트림 9개 시나리오 × 30,000회, 실장비 측정 아님).

① **후보 제외 드리프트 지도(`EB_X_LG` · `EB_X_LG2`)** — 지표 j 의 가중치 `w_j = clip((S^(−j) − q50_i)/(q95_i − q50_i), 0, 1)`, `S^(−j) = mean_{m≠j, K_m≥1} z_m²`(K 조건부 정규점수 제곱, 정보 지표 5개 이상), sticky(열람 2..7 최대) 하한 `ρ̃_j ← max(ρ̃_j, mul·ρ20·w_j)`. 회귀 지표는 자기 자신을 뺀 나머지가 영가설 수준이라 하한을 받지 않는다(열람 5 가중치 B1 0.133 vs 나머지 0.153 · B4 0.132 vs 0.157 · B2 0.164 vs 0.235). G2 평균 w 0.83 · w=1 68.2 %, G3 평균 w 1.00. **배수 1(`EB_X_LG`)**: G2 7.24 → **3.66 %**, G3 5.34 → 2.19 %, B1 **88.07 %**, B4 **66.19 %**(4/8 — 배수 1 만으로는 문턱 미달; 스트림 지도 `EB_X_CM` 3.37 / 87.98 / 62.51 보다 G2 는 0.29 %p 높고 B4 는 +3.7 %p). **배수 2(`EB_X_LG2`)**: 고정 여유 대신 스트림 ρ20 에 비례한 하한 `2·ρ20·w_j` — G2 **2.18 %** · G3 **0.84 %** · G1 0.77 % · B1 **85.00 %** · B4 **63.07 %** · 통합 오탐 **0.95 %** · 검출 **38.11 %** → **5/8**(스탠딩 `EB_X_DS` 2.49 / 82.65 / 53.18 / 1.14 / 37.56 대비 G2 −0.31 %p · B1 +2.35 %p · B4 +9.89 %p · 오탐 −0.19 %p · 검출 +0.55 %p, 대신 B3 8.44 → 2.17 %). 배수 스윕(1.0→3.0): G2 3.66 → 3.04 → 2.61 → **2.18** → 1.89 → 1.69 %, G3 2.19 → 0.65 %, B1 88.07 → 82.78 %, B4 66.19 → 60.98 % — 1.5 는 2.61 % 로 미달, 2.0 이 첫 통과. 상단 문턱 스윕(q90/q95/q99): G2 1.95 / 2.18 / 2.71 %, B1 83.83 / 85.00 / 86.88 %.

② **후보 제외 상한(`EB_X_LU` · `EB_X_LU1`)** — 후보 j 를 뺀 교차 산포 `yc_j` 만으로 만든 EB-X 사후 `ρ^{yc}_j`(안정 사전 공유, 증거 `u = log yc_j − mc`)로 `ρ̃_j ← min(ρ̃_j, cap·ρ^{yc}_j)`. **절반 상한(`EB_X_LU`, cap 0.5)**: B1 **92.87 %** · B4 **72.34 %** 로 EB_X(90.47 / 69.34)보다 검출은 오르지만 G2 **9.83 %** · G3 3.37 % 로 더 새어 3/8(bite G2 열람 5 99.99 %, ρ̃ 0.00313 → 0.00157). **상한 그대로(`EB_X_LU1`, cap 1.0)**: G2 6.65 % · B1 90.30 % 로 EB_X 와 거의 같다(3/8) — EB-X 우도 `max(yt, yc)` 자체가 교차 산포에 지배돼 상한을 그대로 걸어도 거의 바뀌지 않는다. 절반 상한을 배수 2 하한 위에 얹은 `EB_X_LU_LG2` 는 5/8(검출 39.12 %, G2 2.35 % — 문턱 여유가 얇다).

| 갈래 | 무엇을 쟀나 | 실측 (2026-12-27, Linux x86_64 · 4 vCPU · CPython 3.12.16 · numpy 2.5.4 · 고정 시드 20261223+ · 합성 스트림) |
|---|---|---|
| EB_X_LG | 후보 제외 지도 sticky 가중치 · 차단/검출 | G2 w=1 68.2 % · B1/B4 회귀 지표 w 0.133/0.132(vs 나머지 0.153/0.157) → G2 **3.66 %**, G3 2.19 %, B1 **88.07 %**, B4 **66.19 %**, G1 0.87 % (4/8) |
| EB_X_LG2 | 배수 2 하한(여유 없음) · 차단/검출 | G2 **2.18 %**, G3 **0.84 %**, G1 0.77 %, B1 **85.00 %**, B4 **63.07 %**, B2 40.25 % → 5/8 · 통합 오탐 **0.95 %**, 검출 **38.11 %**, PPV 97.57 % |
| EB_X_LU / LU1 | 후보 제외 상한 0.5 / 1.0 | LU: G2 9.83 %, B1 92.87 %, B4 72.34 % (3/8) · LU1: G2 6.65 %, B1 90.30 %, B4 69.52 % (3/8) |
| EB_X_LU_LG2 | 절반 상한 + 배수 2 하한 | G2 2.35 %, G3 0.91 %, B1 86.54 %, B4 64.69 %, 검출 39.12 % (5/8) |
| 게이트 | `gate28.py` 8규칙 × 8기준 + 계약 29개 | **31/64칸 · 0/8 GREEN** (i.i.d. 18/24 · 비정상 13/40) · 5/8 규칙 2개(EB_X_DS · EB_X_LG2) · 계약 **29/29 GREEN** · 단위 테스트 22개 |
| 스윕 | 드리프트 σ0.30/0.60 · 버스트 λ0.30/0.45 · 램프 p_end 8 % | LG2 vs DS: σ0.30 **4.83 vs 2.79 %**(약점) · σ0.60 4.67 vs 6.02 % · λ0.30 **4.57 vs 7.89 %** · λ0.45 4.58 vs 13.84 % · 램프 8 % **63.31 vs 53.95 %**(EB_X 69.47 %, OBF 81.73 %) |

`loo_drift_map.py` 는 후보 제외 평균 z² 지도(`loo_mean_z2`·`calibrate_loo_map`·`loo_weight_arrays`)와 교차 산포 전용 상한(`cross_only_rho`·`cap_rho_arrays`)을 새로 구현하고, 기존 15규칙은 #27 `evaluate_method` 에 위임한다. `gate28.py` 는 8규칙×8기준 점수판에 더해 이번 편의 수치 계약 29개(배수 단조 감소·1.5 미달/2.0 첫 통과·상단 q99 미달·지도 비대칭·상한 bite·중간 드리프트 약점·버스트/램프 스윕 등)를 검산하고 하나라도 깨지면 종료 코드 1을 낸다. 핵심 교훈: ① **하한을 후보 제외 증거로 정하면 고정 여유 없이 문턱을 넘는다** — 회귀 지표는 자기 증거로 하한을 받지 않아(w 0.132~0.133 vs 0.153~0.157) 배수 2 를 올려도 B4 가 63.07 % 를 지킨다(고정 여유 `EB_X_CM_M` 은 41.48 %). ② **배수 하한은 버스트와 드리프트를 함께 막고 B3 를 판다** — G3 0.84 %(DS 1.70 %)·λ0.45 4.58 %(DS 13.84 %)지만 B3 검출 2.17 %(DS 8.44 %) — 버스트 스위치를 기존 스트림 교체로 둔 참고 `EB_X_LG2R` 이 B3 11.46 %·G3 2.12 %·검출 40.24 % 로 일부를 돌려받는다(5/8). ③ **상한은 방향이 반대다** — 조인 상한은 검출만 올리고 α drift 를 키우며(9.83 %), 그대로 건 상한은 EB_X 와 같은 값이 된다. 한계: σ=0.30 중간 드리프트에서 LG2 가 DS 보다 샌다(4.83 vs 2.79 %) — 배수가 스트림 적응이 아니라 고정 2배라서다. 다음 편(#29) 후보: 배수를 드리프트 사후 `P_D` 나 `S^(−j)` 열별 산포로 스트림마다 정하는 적응 배수, 또는 버스트 스위치의 지표별 전환(`EB_X_LG2R`) 정식 채택. 기준선 게이트 31/64 · 0/8 GREEN · 5/8 규칙 EB_X_DS · EB_X_LG2 · 계약 29/29.

## 78. 창 앞 변화점 가드 — 넓힌 창 [t−800, t) 의 절편 이동 증거로 [cp−W, cp) 재동결 (로봇 QA #31)

```bash
python3 experiments/physical_ai/day31/prewindow_change_guard.py \
    --json reports/physical-ai-day31/run.json   # ~328 s (조각: --only "cal;bnd:600,700;loop:0,1")
python3 experiments/physical_ai/day31/gate31.py --json reports/physical-ai-day31/run.json \
    --out reports/physical-ai-day31/gate.json --txt reports/physical-ai-day31/gate-run.txt   # 34/34 GREEN
python3 -m pytest tests/unit/test_prewindow_change_guard.py -q                                         # 22 passed
```

30편은 재동결 전 최소 가시 시간(M=600틱)으로 창 앞 경계(gap 1,000틱)의 계단 흡수를 되살렸지만(late2 0.1667 → 64.65 %) 그 가시 창 동안 기준선이 계단 앞(0)에 머물러 두 계단이 기준선 위 +4σ 로 보이는 65 %/틱 알람을 643틱 내왔다(전체 알람 4.4757 → 10.3554 %). 겹침 경계(gap 1,100/1,200틱)는 분할 가드가 재동결 창을 변화점 앞([cp−W, cp))으로 밀어 같은 계단을 약 4.5 %/틱(기준선 +2σ · 계단 +4σ)에 보여 준다. 31편은 창 앞 계단도 그렇게 조용히 보이게 하는 **창 앞 변화점 가드**다.

**창 앞 변화점 가드** — 재동결 수명이 다한 체크에서 분할 검정 창을 [t−W, t) 에서 [t−W−M, t) = [t−800, t) 으로 넓혀(10틱 블록 80개, 후보 c 4..76) 창 앞 계단을 찾는다. 변화점 cp = t − (80 − c*)·10 이 나오면 창을 [cp−W, cp) 로 밀어 재동결한다(계단 전 수준 기준선 · 수명 다시 1,200틱). 넓힌 창에는 드리프트가 들어오므로 **단순 80블록 분할 검정은 못 쓴다** — 문턱을 정상 q999(32.9 · 정상 오탐 0.1 %)로 잡아도 δ=0.002 창의 100.0 %(q50 120.185), δ=0.004 창의 100.0 %(q50 430.997)에 켜진다(분산 드리프트 14.85 %). 대신 평행선 회귀 `U_b = α + β·x_b + γ·1[b≥c]` 의 절편 이동 증거 `T_pre = jumpᵀR⁻¹jump` 를 쓴다 — 드리프트는 β 가 먹고 계단만 γ 로 남는다. 재동결 창 분할 가드(TH_SPLIT 31.0)는 그대로 앞에 둔다: 겹침(gap 1,100/1,200틱)은 분할 가드가 먼저 잡고, 가드가 못 잡은 '창 앞' 계단만 넓힌 창이 잡는다. 문턱 TH_PRE 2.0 은 정상 2,000창(q50 0.419 · q995 1.126 · q999 1.293 · max 1.401)과 선형 드리프트 2,000창(δ=0.002 max 1.652 · δ=0.004 max 1.457, 오탐 0.00 %) 위, 분산 드리프트 1→1.5 배(q50 0.763 · q995 2.086 · max 2.985, 오탐 0.70 %)가 남는 자리다.

| 갈래 | 무엇을 쟀나 | 실측 (2026-12-27, Linux x86_64 · 4 vCPU · CPython 3.12.16 · numpy 2.5.4 · 고정 시드 291001+ · 6성분 AR(1) φ=0.3 합성 스트림) |
|---|---|---|
| 문턱 교정 | [800, 1600) 창 T_pre 분위 (n=2,000씩) | 정상 q50 0.419 · q995 1.126 · q999 1.293 · max 1.401(TH_PRE 2.0 오탐 0.00 %) · δ0.002 q50 0.418 · max 1.652 · 오탐 0.00 % · δ0.004 max 1.457 · 오탐 0.00 % · 분산 드리프트 q50 0.763 · q995 2.086 · max 2.985 · 오탐 0.70 % |
| 단순 분할 비교 | 80블록 분할 검정(문턱 = 정상 q999 32.9) | 정상 오탐 0.1 % · δ0.002 q50 120.185 · q995 174.116 · **오탐 100.0 %** · δ0.004 q50 430.997 · q995 541.114 · **100.0 %** · 분산 드리프트 14.85 % |
| 위치 검출력 | 블록 4..76 9곳 +2σ (300표본씩) | 검출 **99.67~100.0 %** · c* 중앙값 = 참 c(9/9) · c* 정확 95.7~99.3 % |
| 세기 검출력 | 블록 40 · 1.0/1.5/2.0/3.0σ | 1.0σ 19.33 %(q50 1.539) · 1.5σ 98.0 %(3.263) · 2.0σ 100.0 %(5.768) · 3.0σ 100.0 %(12.78) · 드리프트·분산 위 2σ 100.0 %(c* 40) |
| 경계 gap 1,000 (창 앞 100 %) | 알람 % · late2 % · 동결 중 알람 · 동결 몫 | 30편 MV600 10.3554 · 64.65 · 28.9268 · 35.35 → **PRE 5.6707 · 4.2944 · 10.6678 · 52.22** (창 앞 재동결 1.0 · 분할 0 · 유예 0 · 검출2 100.0 · 평균 동결 1,163.3틱) · 흡수 SMOOTH 4.5565 · 0.1667 |
| 경계 gap 900 | 같은 열 | SMOOTH 6.012(6.4889) · MV600 10.9859(66.45 · 유예 13.13 · 동결 중 31.8429) → **PRE 7.1138 · late2 10.4833 · 13.3471** (창 앞 재동결 1.02) |
| 경계 gap 600/700/800 | 알람 % | PRE 6.2246 / 9.5210 / 8.0572 · MV600 8.0786 / 10.1569 / 8.0239 · SMOOTH 5.1779 / 8.4109 / 6.8721 · 창 앞 재동결 0.97 / 1.0 / 1.0 |
| 경계 gap 1,100/1,200 (겹침) | PRE vs SMOOTH | PRE = SMOOTH 정확히 같다 — 4.2159(분할 1.0 · late2 4.2556) / 2.8873(분할 0.83 · late2 4.5) · 창 앞 재동결 0.0 |
| 경계 gap 1,300~1,500 (창 뒤) | PRE vs SMOOTH | 2.6261 / 2.6870 / 2.6612 그대로 · late2 5.0444 / 4.8889 / 4.7167 · 검출2 100 / 98.33 / 100 · 창 앞 재동결 0 |
| 세기 스윕 (gap 1,000) | MV600 / PRE / PRE_MV600 · PRE late2 | 1.0σ 4.8841 / 2.4855(재동결 0.13) / 3.9373(유예 14.03) · 1.5σ 7.6645 / 3.8054 / 3.8775 · 2.0σ 10.3554 / 5.6707 / 5.6707 · 3.0σ 14.1717 / 11.2888 / 11.2888(20.7944) |
| M 스윕 (gap 1,000) | M 0/150/300/450/600/750 | 여섯 M 모두 5.6707 · late2 4.2944 · 재동결 1.0 · 유예 0.0 — 폴백이 한 번도 안 켜진다 |
| 폐루프 정상 · 드리프트 | 알람 % | null 0.1355 그대로(6정책) · δ0.002 TRACK_SPLIT 0.2391 · 나머지 0.2395 · δ0.004 0.9442 · 분산 0.2801 · 창 앞 재동결 0 |
| 폐루프 순수 계단 · 드리프트 위 계단 | 알람 % | step CAUSE 1.3333 · TRACK 1.3373 · SMOOTH = PRE 1.3264 · drift_step CAUSE 13.7565 · TRACK 1.2457 · SMOOTH = PRE 1.3822(동결 중 4.3403 · 검출 96.67) |
| 폐루프 step_two · step_clear | 알람 % | step_two(gap 1,600) CAUSE = TRACK 2.5609 · SMOOTH = PRE 2.5699 · MV600 = PRE_MV600 2.6065 · step_clear SMOOTH 1.0685 · MV600 1.0826 · TRACK 1.0971 · **PRE 1.0993**(창 앞 재동결 0.05회) |
| 게이트 | `gate31.py` | **34/34 GREEN** (setup 6 · calib 7 · boundary 8 · strength 4 · sweep 2 · loop 7) · 단위 테스트 22개 |

`prewindow_change_guard.py` 는 30편 모듈(`min_visible_track`)의 `run_policy30` 을 확장한 `run_policy31`(pre 플래그 · pre 재동결 카운터)과 창 앞 계단 증거 `pre_change_test`(=`seg_slope` 의 `jump_ev`·`cstar`·`cp`), 비교용 단순 분할 검정 `wide_blocked_split`, 경계 스트림 `gap_stream` 을 제공한다. `gate31.py` 는 모든 주장을 수치로 박아 두고 하나라도 깨지면 종료 코드 1을 낸다. 핵심 교훈: ① **재동결을 늦추는 대신 계단 전 수준으로 밀면 계단이 조용히 보인다** — gap 1,000틱에서 30편 M=600 은 흡수(0.1667 %) 대신 65 %/틱 가시(전체 10.3554 %)를 골랐지만, 창 앞 가드는 [cp−W, cp) 재동결로 기준선을 계단 전(+2σ)에 두어 late2 4.2944 % · 전체 5.6707 % 로 보인다(MV600 대비 −4.685 %p · 동결 중 알람 28.9268 → 10.6678 %, 2.71배). ② **넓힌 창의 분할 검정은 드리프트에 100 % 켜진다** — 단순 80블록 분할 검정은 정상 문턱에서도 δ=0.002/0.004 창 100.0 % 오탐이다. 평행선 회귀의 절편 이동 증거는 정상 max 1.401 · δ0.002 max 1.652 · δ0.004 max 1.457(오탐 0 %)로 조용하다. ③ **변화점은 정확히 짚는다** — 위치 9곳에서 c* 중앙값이 참 c 와 같고(정확 95.7~99.3 %), 2σ 검출은 99.67~100.0 %다. 1.5σ 는 98.0 %, 1.0σ 는 19.33 % 뿐이다. ④ **겹침·창 뒤는 건드리지 않는다** — gap 1,100/1,200 은 분할 가드가 먼저 잡아 PRE = SMOOTH 정확히 같고(창 앞 재동결 0), gap 1,300~1,500 도 같다. ⑤ **드리프트·정상·순수 계단·드리프트 위 계단·step_two 일곱 시나리오에서 SMOOTH 와 같다** — 유일한 비용은 step_clear(해제 계단을 계단으로 읽는 꼬리 3/60 스트림 · 0.05회/시행 · +0.031 %p). ⑥ **가드가 못 잡는 약한 계단은 폴백 M=600 이 맡는다** — 1.0σ 에서 PRE 는 13 % 만 잡아 흡수(2.4855 · late2 0.2611)하고 PRE_MV600 은 유예 14.03 으로 3.9373(14.4333)이다. gap 1,000 의 M 스윕(0~750)이 평평한 것은 가드가 60스트림을 다 잡기 때문이다. 한계: 분산 드리프트 창에서 T_pre 오탐 0.70 % · 최대 3σ 계단은 계단 전 기준선 위 +3σ 라 20.7944 %/틱 · 두 번째 계단이 t_ref 보다 760틱 이상 앞(gap ≤ 약 500틱)이면 창 [t−800, t) 밖이라 못 잡는다 · 재동결은 여전히 수명 F=1,200틱이 다한 체크에서만 한다(창 앞 계단을 본 즉시 재동결하는 조기 가드는 다음 몫). 다음 편(#32) 후보: 동결 중 창 앞 계단이 보이면 수명을 기다리지 않고 재동결하는 조기 창 앞 가드, 또는 분산 드리프트에서 T_pre 누수를 막는 스케일 보정. 기준선 게이트 34/34 · SMOOTH_MV600 gap 1,000 10.3554 · PRE 5.6707 · 29편 TRACK_SPLIT 4.4757.

## 79. UDS S3 세션 타임아웃·TesterPresent(0x3E)·상태 복귀 결함 주입 (차량 SW QA #24)

```bash
python3 experiments/vehicle_sw/s3_testerpresent/s3_sim.py \
    --json reports/vehicle-sw-s3-24/run.json   # ~2 s
python3 experiments/vehicle_sw/s3_testerpresent/gate_s3_24.py \
    --from-json reports/vehicle-sw-s3-24/run.json \
    --gate-json reports/vehicle-sw-s3-24/gate.json \
    --txt reports/vehicle-sw-s3-24/gate-run.txt   # 2027/2027 PASS (model 207 · normal 165 · scenario 404 · contract 1217 · replay 34)
python3 -m pytest tests/unit/test_s3_testerpresent.py -q            # 174 passed
```

차량 SW QA 시리즈의 스물네 번째 실험이다. 실제 차량·ECU·UDS 스택 없이 표준 라이브러리만으로 ISO 14229-1 스타일의 가상 UDS 서버 2대(기준·결함)를 만들었다. 세션은 기본 0x01 · 프로그래밍 0x02 · 확장 0x03, S3Server 타이머는 5,000 ms 로 비기본 세션에서만 무장되며 요청 처리 전에 `t − 마지막활동 ≥ 5,000 ms` 이면 기본 세션으로 복귀한다(세션 · 보안 레벨 0 · 통신 제어 NORMAL · 세션 DID 0000 · S3 해제). 인식 서비스 ID(0x10 · 0x11 · 0x22 · 0x27 · 0x28 · 0x2E · 0x3E) 요청은 부정 응답(NRC)이어도 타이머를 재시작하고, 미지 서비스 ID(0x99 → NRC 0x11)와 다른 주소(0x7E8) 프레임은 재시작하지 않는다. TesterPresent 는 0x3E 0x00 → `7E 00` · 0x3E 0x80 → 응답 억제(`SUPPRESSED`) 이며 둘 다 타이머를 재시작한다. SecurityAccess 시드는 시행 시드에서 파생한 16비트이고 키는 `시드 XOR 0x5AA5`, 0x10 0x02 는 보안 레벨 1 에서만 허용(NRC 0x33), 0x2E F199 는 확장 세션 전용 2바이트 세션 한정 DID, 0x22 F186 은 현재 세션을 돌려준다. 감독관 도메인 8(S3 · TP · SUPP · ADDR · SESSION · SEC · STATE · CFG), 16구간 82스텝(100 ms 격자 · 62,000 ms) 스케줄에서 정상 3갈래 × 200회, 결함 시나리오 14종 × 200회 + 의도된 한계 1종 × 200회 + 같은 시드 정상 대조 200회/종을 돌렸다.

| 시나리오 | 결함 주입 (창 ms) | 탐지 | 격리·복구 | 도메인 | 첫 탐지 ms | 복구 시각 ms | 대조 오탐 |
|---|---|---|---:|---|---:|---:|---:|
| timeout_does_not_revert_session | 6000~6200 만료 시 타이머만 정리(세션 유지) | 200/200 | 200·200 | S3 | 6000 | 6400 | 0/200 |
| tester_present_not_refreshing | 6400~11400 0x3E 0x00 이 타이머 재시작 누락 | 200/200 | 200·200 | TP | 11300 | 11600 | 0/200 |
| suppress_bit_sends_response | 11600~11700 0x3E 0x80 에 `7E 00` 응답 | 200/200 | 200·200 | SUPP | 11600 | 11900 | 0/200 |
| suppress_bit_not_refreshing | 12000~17000 0x3E 0x80 이 재시작 누락 | 200/200 | 200·200 | SUPP | 16900 | 17200 | 0/200 |
| invalid_tp_subfunction_accepted | 17200~17300 0x3E 0x01 수용(`7E 01`) | 200/200 | 200·200 | TP | 17200 | 17500 | 0/200 |
| foreign_address_tp_refreshes | 17600~22600 0x7E8 주소 TesterPresent 가 연장 | 200/200 | 200·200 | ADDR | 22500 | 22800 | 0/200 |
| unknown_service_refreshes_s3 | 22900~27900 0x99(NRC 0x11) 가 재시작 | 200/200 | 200·200 | S3 | 27800 | 28100 | 0/200 |
| nrc_does_not_refresh_s3 | 28200~33200 NRC 0x35 요청이 재시작 누락 | 200/200 | 200·200 | S3 | 33100 | 33400 | 0/200 |
| session_change_not_restarting_s3 | 33800~38800 확장→프로그래밍 전환 재시작 누락 | 200/200 | 200·200 | SESSION | 38700 | 39000 | 0/200 |
| programming_without_security_allowed | 39100~39300 잠금 상태 0x10 0x02 수용 | 200/200 | 200·200 | SESSION | 39100 | 39500 | 0/200 |
| security_not_locked_on_timeout | 44600~44800 만료 뒤 보안 레벨 1 유지 | 200/200 | 200·200 | SEC | 44600 | 45000 | 0/200 |
| comm_control_not_restored_on_timeout | 50000~50200 만료 뒤 통신 제어 0x03 유지 | 200/200 | 200·200 | STATE | 50000 | 50400 | 0/200 |
| session_did_not_restored_on_timeout | 55400~55600 만료 뒤 세션 DID 유지 | 200/200 | 200·200 | STATE | 55400 | 55800 | 0/200 |
| s3_timeout_short_config | 55700~59800 타임아웃 4,000 ms 단축 | 200/200 | 200·200 | CFG | 59700 | 60700 | 0/200 |
| timer_jitter_unobservable (한계) | 0~62000 지터 보정 샘플 적재(관측 변화 없음) | **0/200** | 200·200 | — | — | — | 0/200 |

`s3_model.py` 는 `Request` · `ServerState`(세션 · 보안 레벨 · 통신 제어 · 세션 DID · S3 무장 · 만료 복귀 · 합성 결함 스위치 15종) · `classify_mismatch` · `ControlMonitor`(도메인 8 · 300 ms 래치) · SplitMix64 · `access_seed` · `expected_key` · `did_value_for` · Wilson 구간을 제공한다. 시드·프로브 벡터: 시행 시드 20261247 → `seed_for 0 A1F58D30BDE687A9` · `1 4A95BDD9A1C8F42C`, `access_seed 70FB` · `expected_key 2A5E` · `did_value_for 0 01BA` · `1 3FF8`. 프로브 35행(요청 → 응답)은 `default_read_session 62 F1 86 01` · `enter_extended 50 03` · `tp_positive 7E 00` · `tp_suppressed SUPPRESSED` · `tp_invalid_sub 7F 3E 12` · `tp_foreign_ignored IGNORED` · `unknown_sid_rejected 7F 99 11` · `programming_without_security 7F 10 33` · `sec_seed_sample 67 01 70 FB` · `sec_key_wrong 7F 27 35` · `sec_key_ok 67 02` · `programming_with_key 50 02` · `comm_disable 68 03` · `write_did_extended 6E F1 99` · `read_did_setting 62 F1 99 12 34` · `ecu_reset 51 01` · `timeout_not_yet_4900 62 F1 86 03` · `timeout_at_5000_reverts 62 F1 86 01` · `keepalive_tp_alive_9800 62 F1 86 03` · `keepalive_tp_timeout_14800 62 F1 86 01` · `suppressed_tp_alive_9800 62 F1 86 03` · `timeout_clears_security 7F 10 33` · `timeout_clears_did 62 F1 99 00 00` · `session_change_restarts_s3 62 F1 86 02` 등을 게이트 계약에 고정했다.

| 갈래 | 무엇을 쟀나 | 실측 (2026-12-27, Linux x86_64 · 4 vCPU · CPython 3.12.16 · 고정 시드 20261247 · 합성 시뮬레이션 · 실행 약 1.7초) |
|---|---|---|
| 정상 3갈래 × 200회 | 오탐·여유 | 전체 흐름(16구간) 요청 12,800 · 세션 수명주기(3구간) 3,000 · 상태 복귀(5구간) 4,000 → **0/600 (0.0 %, Wilson 95 % 상한 0.6362 %)** · 요청 19,800(긍정 17,600 · 부정 1,200 · 억제 800 · 무시 200) · S3 만료 3,400 · 리셋 3,800 · 세션 전환 4,600 · TesterPresent 2,800 · 체크포인트 25,000 · 이벤트 0 |
| S3 3종 | 만료 복귀 · 미지 서비스 · NRC 재시작 | timeout_does_not_revert_session 6000 ms(복구 6400) · unknown_service_refreshes_s3 27800 ms(28100) · nrc_does_not_refresh_s3 33100 ms(33400) — 200/200 |
| TP 2종 | TesterPresent 재시작 · 하위 기능 | tester_present_not_refreshing 11300 ms(11600 · 지연 4900) · invalid_tp_subfunction_accepted 17200 ms(17500) — 200/200 |
| SUPP 2종 | 억제 비트 응답 · 재시작 | suppress_bit_sends_response 11600 ms(11900) · suppress_bit_not_refreshing 16900 ms(17200 · 지연 4900) — 200/200 |
| ADDR 1종 | 외부 주소 TesterPresent | foreign_address_tp_refreshes 22500 ms(22800 · 지연 4900) — 200/200 |
| SESSION 2종 | 세션 전환 재시작 · 보안 없이 진입 | session_change_not_restarting_s3 38700 ms(39000 · 지연 4900) · programming_without_security_allowed 39100 ms(39500·2건/시행) — 200/200 |
| SEC 1종 | 만료 뒤 보안 잠금 누락 | security_not_locked_on_timeout 44600 ms(45000·2건/시행) — 200/200 |
| STATE 2종 | 통신 제어 · 세션 DID 복원 | comm_control_not_restored_on_timeout 50000 ms(50400·2건/시행) · session_did_not_restored_on_timeout 55400 ms(55800·2건/시행) — 200/200 |
| CFG 1종 | 타임아웃 단축 설정 | s3_timeout_short_config 59700 ms(60700 · 지연 4000 · 복구 지연 1000) — 200/200 |
| 의도된 한계 | 지터 보정 관측 불가 | timer_jitter_unobservable — 지터 샘플 10,400개 · 사유 0 · 탐지 **0/200**(Wilson 상한 1.8845 %) |
| 합계 · 게이트 | 탐지·격리·복구·계약 | 탐지 14종 × 200회 = **2,800/2,800 (100.0 %, Wilson 하한 99.863 %)** · 격리 3,000 · 복구 3,000 · 한계 0/200 · 대조 오탐 **0/3,000**(상한 0.1279 %) · 요청 192,000(긍정 165,000 · 부정 15,000 · 억제 9,000 · 무시 3,000) · 결함 이벤트 3,800 · 만료 33,000 · 리셋 39,000 · 세션 전환 48,000 · TesterPresent 27,000 · **2,027/2,027 PASS**(model 207 · normal 165 · scenario 404 · contract 1217 · replay 34) · 단위 테스트 174 · 대표 추적 99이벤트(구간 16 · 스텝 82 · 결함 1, 시드 13292015409244912228) · 재현 다이제스트 `5ce825a1299ebee7` 일치 |

핵심 교훈: ① **S3 는 요청을 받기 전에 먼저 만료를 본다** — 정확히 5,000 ms 에 도착한 요청은 만료 복귀 뒤 기본 세션에서 처리된다(4900 ms 는 아직 세션 유지, 5000 ms 는 기본 세션). ② **TesterPresent 는 응답 억제 비트여도 타이머를 재시작한다** — 0x3E 0x80 은 응답 없이도 수명을 늘리고, 그 재시작이 빠지면 기준보다 100 ms 먼저 만료돼 4900 ms 지연(11300 ms)으로 잡힌다. ③ **타이머 재시작 대상은 인식 서비스 ID 뿐이다** — 4,900 ms 에 온 미지 서비스 0x99 와 외부 주소 0x7E8 TesterPresent 는 기준에서 무시되어 22500/27800 ms 에 만료가 먼저 오지만, 결함에서는 타이머가 연장돼 기준이 먼저 만료된다. 반대로 NRC 0x35 응답 요청은 기준에서 재시작한다(결함만 누락 → 33100 ms). ④ **세션 전환은 타이머를 새로 시작한다** — 확장→프로그래밍 전환에서 재시작이 빠지면 4,900 ms 뒤 기준은 아직 프로그래밍 세션인데 결함은 기본 세션으로 복귀한다(38700 ms). ⑤ **만료 복귀는 세션만이 아니다** — 세션 · 보안 레벨 · 통신 제어 · 세션 DID 를 함께 되돌려야 하고, 하나씩 빠뜨리면 44600 · 50000 · 55400 ms 에 갈리며 다음 체크포인트(0x10 0x02 · 0xF199 읽기)에서 한 번 더 갈린다. ⑥ **보안 없이 프로그래밍 진입은 두 스텝에서 갈린다** — 39100 ms 응답(NRC 0x33 vs 50 02)과 39200 ms 세션 읽기(03 vs 02)가 모두 다르다. ⑦ **타임아웃 설정 단축은 만료 시각 자체를 옮긴다** — 4,000 ms 단축이면 기준보다 1,000 ms 먼저 만료(59700 ms)되고, 수렴은 기준 만료(60700 ms)에서야 이뤄져 복구 지연이 1,000 ms 다. ⑧ **지터 보정은 프로토콜 밖이다** — 샘플을 10,400개 남겨도 응답·상태가 같아 보이지 않는다(한계 0/200). 한계: 실제 차량·ECU·UDS 스택이 아닌 표준 라이브러리 합성 시뮬레이션이고, 서비스 규칙(S3 재시작 범위 · 만료 시 통신 제어·DID 복원)은 학습용 단순화다. CAN 프레임·ISO-TP·P2/P2* 타임아웃·ResponsePending(0x78)·다중 테스터·기능 주소·실제 시드/키 알고리즘·랜덤 퍼징은 넣지 않았다. 다음 편 후보: P2/P2* 응답 대기 타임아웃 감독, DEM 이벤트 메모리 우선순위, SecOC 32비트 MAC 비교. 기준선 게이트 2,027/2,027 · 정상 0/600 · 탐지 2,800/2,800 · 격리·복구 3,000 · 한계 0/200 · 대조 0/3,000.

## 80. 적응 배수(열별 최소 가중치 w_min · 드리프트 사후 P_D) + 버스트 스위치 지표별 전환 (무선 FW QA #29)

```bash
python3 experiments/wireless/day29/adaptive_floor.py \
    --json reports/wireless-day29/run.json   # ~221 s
python3 experiments/wireless/day29/gate29.py --from-json reports/wireless-day29/run.json \
    --json reports/wireless-day29/gate.json --txt reports/wireless-day29/gate-run.txt   # 34/64칸 · 0/8 GREEN · 계약 33/33
python3 -m pytest tests/unit/test_adaptive_floor.py -q                                        # 20 passed
```

28편은 후보 제외 드리프트 지도(지표별 하한)에 고정 배수 2 를 얹은 EB_X_LG2 로 α drift 2.18 % · B1 85.00 % · B4 63.07 % — 5/8 을 얻고 두 갈래를 남겼다: 배수를 스트림 적응으로 정하기(드리프트 사후 P_D 또는 S^(−j) 열별 산포), 버스트 스위치의 지표별 전환. 29편은 둘 다 다룬다(같은 고정 시드 합성 스트림 9개 시나리오 × 30,000회, 실장비 측정 아님).

① **열별 최소 가중치 적응 배수(`EB_X_AC`, 추천)** — 한 열람에서 12지표 sticky 가중치의 가장 작은 열 w_min = min_j w_j 를 열람 2..7 최댓값으로 누적하고 mul_s = 1 + k·w_min (k = 2 → 1~3배), 하한 ρ̃_j ← max(ρ̃_j, mul_s·ρ20·w_j). 단일 지표 회귀는 회귀 지표 열이 낮아 w_min ≈ 0 → 배수 1.31(B1) · 1.26(G0) · 1.59(B4), 드리프트·버스트는 2.25(G2) · 2.99(G3). 결과 G2 **2.07 %** · G3 **0.68 %** · B1 **86.06 %** · B4 63.08 % · 통합 오탐 **0.88 %** · 검출 **38.22 %** · PPV 97.74 % 로 5/8 — EB_X_LG2(2.18 / 0.84 / 85.00 / 63.07 / 0.95 / 38.11)보다 모든 축에서 낫거나 같다. k 스윕 0.5→3.0: G2 2.92→2.52→2.28→2.07→1.97→1.86 %, B1 87.46→85.44 %, B4 65.27→62.07 % 로 모두 단조(1.0 은 2.52 % 로 문턱 밖, 1.5 가 첫 통과).

② **드리프트 사후 P_D 적응 배수(`EB_X_AM`)** — #27 교차 산포 전용 사후 P_D 를 **열람마다 그대로**(sticky 아님) 써서 mul_s = 1 + 2·P_D(i). 초기 열람 P_D 는 정상에서도 높지만(열람 2 G0 0.93) 그때 w_j ≈ 0 이라 하한에 실리지 않고, 열람 7 에서 G0 0.069 vs G2 0.834 로 갈린다. G2 2.14 % · G3 0.81 % · B4 63.68 % 지만 평균 배수가 G2 2.67 · B1 1.42(B1 84.52 % · 통합 검출 37.63 %)라 B1·검출에서 AC 보다 못하다. k 스윕 G2 2.79→2.03 %, B1 86.85→83.61 % 단조.

③ **버스트 스위치 지표별 교체(`EB_X_ACM` · `EB_X_ACR`)** — 버스트 필터가 지표 j 에서 켜지면 그 열만 스트림 ρ20 경계로 갈아 끼운다. 지표별 교체 ACM: B3 **3.14 %**(AC 1.13 %) · G3 1.54 % · 통합 검출 38.70 % · 오탐 1.11 %. 스트림 교체 ACR: B3 **11.39 %** · G3 2.11 % · 통합 검출 **40.60 %**(5/8 중 최고) · 오탐 1.31 %. 고정 배수 2 판(LG2M 3.89 % · LG2R 11.46 %)과 같은 방향.

④ **중간 드리프트 σ = 0.30 의 벽** — 적응 배수는 σ = 0.30 을 고치지 못한다(DS 2.79 % vs AC 4.92 % · ACM 4.95 % · AM 5.41 %) — 그 세기에서는 지도 가중치가 낮아 배수가 켜지지 않는다. #23 구 기울기 가드(q = 0.80 sticky)를 결합한 `EB_X_ACG` 만이 σ = 0.30 을 **1.97 %** 로 이기지만(G2 1.43 % · G3 0.61 %), 가드가 B4 램프의 38.9 % 에서 켜져 B4 가 63.08→**50.46 %**(검출 33.98 %)로 무너진다(LG2G 50.38 % · AMG 50.51 %). 버스트 λ = 0.30: AC 3.11 % vs DS 7.89 %, 램프 p_end 8 %: AC 63.32 % vs DS 53.95 %.

| 갈래 | 무엇을 쟀나 | 실측 (2026-12-27, Linux x86_64 · 4 vCPU · CPython 3.12.16 · numpy 2.5.4 · 고정 시드 20261223+ · 합성 스트림) |
|---|---|---|
| EB_X_AC (w_min 적응 배수 k2) | 추천 · 차단/검출 | G2 **2.07 %** · G3 **0.68 %** · B1 **86.06 %** · B4 63.08 % · 오탐 0.88 % · 검출 38.22 % · PPV 97.74 % (5/8) · 평균 배수 G0 1.26 · G1 1.71 · G2 2.25 · G3 2.99 · B1 1.31 · B4 1.59 |
| EB_X_AM (P_D 적응 배수 k2) | 열람별 P_D · 차단/검출 | G2 2.14 % · G3 0.81 % · B1 84.52 % · B4 63.68 % · 검출 37.63 % (5/8) · P_D(열람 7) G0 0.069 vs G2 0.834 |
| EB_X_ACM / ACR | 버스트 지표별 / 스트림 교체 | ACM: B3 3.14 % · G3 1.54 % · 검출 38.70 % (5/8) · ACR: B3 11.39 % · G3 2.11 % · 검출 40.60 % (5/8) |
| k 스윕 | w_min · P_D, k 0.5→3.0 | w_min G2 2.92→1.86 % · B1 87.46→85.44 % · B4 65.27→62.07 % (1.0 2.52 문턱 밖, 1.5 첫 통과) · P_D G2 2.79→2.03 % · B1 86.85→83.61 % |
| σ=0.30 · 구 가드 | 드리프트·버스트·램프 스윕 | σ0.30 DS **2.79 %** · AC 4.92 · AM 5.41 · ACG **1.97 %**(B4 50.46) · σ0.60 AC 4.28 vs DS 6.02 · λ0.30 AC **3.11** vs DS 7.89 · 램프 8 % AC **63.32** vs DS 53.95 |
| 게이트 | `gate29.py` 8규칙 × 8기준 + 계약 33개 | **34/64칸 · 0/8 GREEN** (i.i.d. 18/24 · 비정상 16/40) · 5/8 규칙 4개(EB_X_DS · EB_X_AM · EB_X_AC · EB_X_ACM) · 계약 **33/33 GREEN** · 단위 테스트 20개 |

`adaptive_floor.py` 는 w_min·P_D 적응 배수와 지표별/스트림 버스트 스위치·구 가드 결합을 `eb_x_adapt` kind 하나로 평가하고, #18~#28 규칙은 #28 `evaluate_method` 에 위임한다. `gate29.py` 는 8규칙×8기준 점수판에 더해 이번 편의 수치 계약 33개(적응 배수 k 단조성과 첫 통과 k · AC 가 LG2 를 이기는 축 · P_D 열람 7 분리 · 지표별 교체 B3 회복 · σ=0.30 벽과 구 가드의 B4 대가 등)를 검산하고 하나라도 깨지면 종료 코드 1을 낸다. 핵심 교훈: ① **적응 통계는 "모든 열이 함께 들렸는가"를 보는 w_min 이 P_D 보다 날카롭다** — 단일 회귀(B1)에서 평균 배수 1.31 vs 1.42, B1 86.06 % vs 84.52 %. ② **버스트 스위치를 지표별로 바꾸면 B3 를 되살린다** — ACM 3.14 %(AC 1.13 %), 스트림 교체 ACR 은 11.39 % · 통합 검출 40.60 %. ③ **적응 배수는 중간 드리프트(σ=0.30)를 고치지 못한다** — 지도 가중치가 낮아 배수가 안 켜지고, 구 기울기 가드 결합만이 이기지만(1.97 %) 램프 B4 를 50.46 % 로 판다. 한계: EB-X 계열의 세 벽(miss 급성·miss 점진·savings)은 그대로이고, B4 는 AC·LG2·ACM 모두 63 % 수준이다. 다음 편(#30) 후보: 램프 서명(B4 의 회귀 지표 w 가 나머지보다 낮음)으로 가드를 막는 조건부 가드, 또는 미세 드리프트 전용 스크린. 기준선 게이트 34/64 · 0/8 GREEN · 5/8 규칙 4개 · 계약 33/33.

## 81. 조기 창 앞 가드 — 동결 중 25틱마다 넓힌 창 [t−800, t) 의 변화점을 보고 바로 재동결 (로봇 QA #32)

```bash
python3 experiments/physical_ai/day32/early_prewindow_guard.py \
    --json reports/physical-ai-day32/run.json   # 조각 합계 743.97 s (--only "cal;bnd:600,700;loop:0,1")
python3 experiments/physical_ai/day32/gate32.py --json reports/physical-ai-day32/run.json \
    --out reports/physical-ai-day32/gate.json --txt reports/physical-ai-day32/gate-run.txt   # 36/36 GREEN
python3 -m pytest tests/unit/test_early_prewindow_guard.py -q                                         # 19 passed
```

31편의 창 앞 변화점 가드(넓힌 창 [t−800, t) 의 절편 이동 증거 T_pre, 문턱 2.0)는 재동결 수명 F=1,200틱이 다한 체크에서만 돌았다. 그래서 두 번째 계단이 수명보다 먼저 오는 창 앞 경계(gap 600~900틱)에서는 수명 만료까지 동결 기준선이 첫 계단 앞(0)에 머물러 두 계단이 기준선 위 +4σ 로 보이는 65 %/틱 알람을 그대로 냈다(gap 700: 전체 9.5210 % · late2 51.3389 %). 32편은 동결 중 체크(25틱마다)에서 동결 시작 뒤 EARLY_MIN(100)틱이 지난 스트림의 T_pre ≥ 문턱(2.0) · cp ≥ freeze_start + EARLY_MARGIN(100) · qcl ≥ EARLY_QCL(100) 이면 수명 만료를 기다리지 않고 [cp−W, cp) 로 재동결하는 **조기 창 앞 가드**다. cp 마진은 동결을 부른 첫 계단이 창에 남아 있을 때의 재점화(마진 0: step_clear 0.08회 · step_two 0.05회 → 마진 100: 0.02 · 0.00회)를, qcl 하한은 해제(아래쪽) 계단을 조기 재동결해 기준선이 계단 위에 남는 것을 막는다(qcl 하한 없는 EARLY_NOQCL 은 step_clear 2.1543 % · 조기 1.02회 · 동결 44.01 % → EARLY 1.1036 % · 0.02회).

| 갈래 | 무엇을 쟀나 | 실측 (2026-12-27, Linux x86_64 · 4 vCPU · CPython 3.12.16 · numpy 2.5.4 · 고정 시드 291001+ · 6성분 AR(1) φ=0.3 합성 스트림) |
|---|---|---|
| 조기 점검 교정 | 200스트림 × 49체크(25틱, 1,000~2,200) | 정상 체크당 오탐 0.00 %(max T_pre q50 0.918 · max 1.917) · δ0.002 q50 0.920 · max 1.913 · δ0.004 max 1.677 · 분산 드리프트 체크당 0.21 % → 49체크 누적 **10.5 %**(TH 2.0) / 1.5 %(2.5) / 0.0 %(3.0) · 계단 gap 300~1,000 200틱 내 검출 100.0 % · 지연 중앙 25틱 · 계단 전 오탐 0.0 % · 세기 1.0σ 36.5 %(200틱) · 44.0 %(전체) · 1.5σ 99.0 % · 2.0σ 100.0 % · 마진 0~200 재점화 0.0 %(오프라인) |
| 경계 gap 700 (창 앞 최악) | 알람 % · late2 % · 동결 중 알람 | 30편 MV600 10.1569 · 53.8 · 34.6972 · 31편 PRE 9.5210 · 51.3389 · 18.0615 → **EARLY 2.9562 · 4.6833 · 6.7622** (조기 재동결 1.0 · 한 번에 보인 시간 532.0 → 63.0틱 · 유예 0.0 · 검출2 100.0 · 평균 동결 1,128.5틱) · 흡수 SMOOTH 8.4109 |
| 경계 gap 600/800/900 | 알람 % · 한 번에 보인 시간 | PRE 6.2246(631.5틱) / 8.0572(432.0) / 7.1138(327.0) → **EARLY 3.6315(108.0) / 2.7279(36.0) / 2.8134(36.0)** · MV600 8.0786 / 8.0239 / 10.9859 · SMOOTH 5.1779 / 6.8721 / 6.0120 |
| 경계 gap 1,000 / 1,100 (겹침) | 알람 % | 1,000 PRE 5.6707 → EARLY 2.8942(234.0 → 39.0틱) · 1,100 은 31편 SMOOTH = PRE 4.2159(분할 가드) → EARLY **2.8888**(조기 1.0 · 125.0 → 39.0틱) |
| 경계 gap 300/400/500 (31편 창 밖) | 알람 % | SMOOTH 3.8649 / 5.9812 / 7.8464 · PRE 3.8649 / 5.9812 / 8.6862 → **EARLY 3.7587 / 4.3746 / 5.9054** (조기 1.07 / 0.88 / 0.93회) · MV600 4.9460 / 7.8159 / 10.4920 |
| 경계 gap 1,200 / 1,300~1,500 | 알람 % | 1,200 2.8873 → 2.8851(조기 0.75 · 분할 0.08) · 1,300/1,400/1,500 EARLY = SMOOTH 2.6261 / 2.6870 / 2.6612(조기 0) |
| 문턱 2.5 / 3.0 | 경계 알람 % | 600~1,100 에서 2.0 과 사실상 같다(700: 2.9562 · 2.9601 · 1,000: 2.9304 · 2.9406) · 좁은 gap 손해(400: 5.0196 · 5.6167 vs 4.3746 · 300: 3.9127 · 4.1257) · 폐루프 8시나리오는 EARLY 와 정확히 같다 |
| 세기 스윕 (gap 700) | EARLY / PRE / MV600 알람 % · EARLY late2 | 1.0σ 3.0087 / 3.6464 / 3.7301(10.5444 · 조기 0.4회 · 40.0 % · 지연 140.5) · 1.5σ 2.0225 / 6.4018 / 6.3565(1.5389 · 1.0 · 74.0)· 2.0σ 2.9562 / 9.5210 / 10.1569(4.6833 · 63.0) · 3.0σ 7.4699 / 17.0312 / 11.5428(22.4611 · 43.0) |
| 폐루프 정상 · 드리프트 · 순수 계단 | 알람 % | null 0.1355 · δ0.002 0.2395 · δ0.004 0.9442 · 분산 0.2801 · step 1.3264 · drift_step 1.3822 — 10정책 모두 같고 조기 재동결 0 |
| 폐루프 step_two · step_clear | 알람 % | step_two(gap 1,600) SMOOTH = PRE = EARLY 2.5699(EARLY_M0 2.5732 · 조기 0.05 · EARLY_MV600 2.6065) · step_clear SMOOTH 1.0685 · PRE 1.0993 · **EARLY 1.1036**(조기 0.02 · EARLY_M0 1.1022 · **EARLY_NOQCL 2.1543**, 조기 1.02 · 동결 44.01 %) |
| 게이트 | `gate32.py` | **36/36 GREEN** (setup 6 · calib 6 · boundary 12 · strength 4 · loop 8) · 단위 테스트 19개 |

`early_prewindow_guard.py` 는 31편 모듈(`prewindow_change_guard`)의 `pre_change_test` · `gap_stream` · 문턱을 그대로 쓰고, 비조기 정책은 `run_policy31` 에 위임한다. `run_policy32` 가 조기 창 앞 가드(early · th_early · margin · need_qcl)와 조기 재동결 카운터(`early_refreezes_per_episode` · `early_after_steps_pct` · `early_delay2_median`)를 더한다. `early_calibration` 은 25틱 간격 49번 반복 점검의 오탐 예산 · 검출 지연 · 마진 스윕을 따로 잰다. `gate32.py` 는 모든 주장을 수치로 박아 두고 하나라도 깨지면 종료 코드 1을 낸다. 핵심 교훈: ① **수명을 기다리지 않고 계단을 본 즉시 재동결하면 창 앞 경계가 조용해진다** — gap 700틱에서 31편 PRE 9.5210 %(late2 51.3389) → EARLY 2.9562 %(late2 4.6833), 한 번에 보인 시간 532 → 63틱. gap 600~1,100 모두 2.7~3.6 % 로 내려가고, 31편이 못 잡던 gap 300~500 도 잡는다(MV600 대비 −1.2 ~ −4.6 %p). ② **한 번이 아니라 49번 보면 드리프트 누수가 쌓인다** — 정상·선형 드리프트는 0.0 % 지만 분산 드리프트는 체크당 0.21 % 가 49체크 누적 10.5 %의 스트림에서 켜진다(TH 2.5 면 1.5 % · 3.0 이면 0 %). 폐루프 var_drift 는 동결 노출이 0.56 % 뿐이라 0.2801 % 그대로다. ③ **반복 점검은 약한 계단 검출도 올린다** — 1.0σ 한 창 19.33 % → 반복 44.0 %(200틱 내 36.5 %) · gap 700 1.0σ EARLY 3.0087 %(late2 10.5444 · 조기 0.4회) vs PRE 3.6464(16.9889). ④ **두 문(cp 마진 · qcl 하한)이 없으면 해제 계단이 조기 가드를 오염시킨다** — 마진 0 은 step_clear 0.08회 · step_two 0.05회 재점화, qcl 하한 없는 NOQCL 은 step_clear 2.1543 %(동결 44.01 %). ⑤ **겹침(gap 1,100)과 좁은 gap(300~500)까지 조기 가드가 덮는다** — 1,100 은 SMOOTH = PRE 4.2159 → 2.8888 %, 1,300~1,500(창 뒤)은 EARLY = SMOOTH 그대로. 한계: 분산 드리프트 반복 누수 10.5 %(TH 2.0) · 3.0σ 계단은 계단 전 기준선 위 +3σ 라 late2 22.4611 % · step_clear 꼬리 +0.0351 %p(vs SMOOTH) · 문턱(2.0 · 100 · 100)과 창 길이는 이 합성 스트림에서 교정한 값이라 φ·상관 구조가 바뀌면 다시 잡아야 한다. 다음 편(#33) 후보: 분산 드리프트에서 T_pre 반복 누수를 막는 스케일 보정, 또는 3.0σ 급 계단의 기준선 갱신(계단 뒤 수준으로 바로 승격). 기준선 게이트 36/36 · gap 700 EARLY 2.9562 · PRE 9.5210 · MV600 10.1569.

## 82. DEM 이벤트 메모리 우선순위 · 포화 퇴출 · 확인/보류 보호 결함 주입 (차량 SW QA #25)

```bash
python3 experiments/vehicle_sw/dem_priority/dem_sim.py \
    --json reports/vehicle-sw-dem25/run.json   # ~6 s
python3 experiments/vehicle_sw/dem_priority/gate_dem25.py --from-json reports/vehicle-sw-dem25/run.json \
    --gate-json reports/vehicle-sw-dem25/gate.json --txt reports/vehicle-sw-dem25/gate-run.txt   # 2040/2040 PASS
python3 -m pytest tests/unit/test_dem_priority.py -q                                        # 129 passed
```

차량 SW QA #25 는 AUTOSAR DEM 스타일의 **이벤트 메모리(정원 12칸)** 를 표준 라이브러리 합성으로 만들고, 우선순위(숫자가 작을수록 높음: CRITICAL 1 · HIGH 5 · MEDIUM 20 · LOW 50) · 발생 횟수 · 에이징 카운터(한도 4) · **확인(Confirmed 0x08)/보류(Pending 0x04) 보호** · **포화 퇴출**(우선순위 최하 → 발생 횟수 최소 → 먼저 저장) 규칙의 결함 14종과 의도된 한계 1종(NVM 쓰기 마모 관측 불가)을 주입한다. 이벤트 카탈로그 48개, 15구간 246스텝(100 ms 격자 · 24,600 ms), 정상 3갈래 × 200회 · 시나리오 15종 × 200회 · 같은 시드 대조 200회/종, 고정 시드 20261248 · 실행 약 5.9초(Linux x86_64 · 4 vCPU · CPython 3.12.16 · 실기 아님).

| 갈래 | 무엇을 쟀나 | 실측 (2026-12-27, Linux x86_64 · 4 vCPU · CPython 3.12.16 · 고정 시드 20261248 · 합성 시뮬레이션 · 약 5.9초) |
|---|---|---|
| 정상 3갈래 × 200회 | 오탐·여유 | 전체 흐름(15구간) 조작 40,200 · 정원 채움·우선순위 퇴출·보호(5구간) 17,000 · 에이징·초기화·상태 비트(5구간) 8,000 → **0/600 (0.0 %, Wilson 95 % 상한 0.6362 %)** · 조작 65,200(FAIL 40,200 · OK 4,400 · CYCLE 12,000 · AGE 3,200 · CLEAR 5,400 · IDLE 15,000) · 체크포인트 80,200 · 저장 37,400 · 퇴출 3,000 · 거부 400 · 에이징 삭제 400 · 이벤트 0 |
| PRIO 3종 | 퇴출 누락 · 대상 역전 · 하위 우선순위 퇴출 | no_displacement_on_full 1400 ms(복구 2000) · displace_higher_priority 3300 ms(3900) · displace_when_lower_priority 5200 ms(5800) — 200/200 |
| PROTECT 2종 | 확인·보류 보호 무시 | displace_confirmed_allowed 7600 ms(8200) · displace_pending_allowed 9500 ms(10100) — 200/200 |
| TIE 1종 | 같은 우선순위에서 발생 횟수 무시 | tie_ignores_occurrence 12400 ms(13000) — 200/200 |
| DUP 1종 | 재실패 시 중복 슬롯 생성 | duplicate_entry_created 13500 ms(14100 · 중복 200건) — 200/200 |
| COUNT 1종 | 발생 횟수 증가 누락 | occurrence_not_incremented 14400 ms(15000) — 200/200 |
| AGING 2종 | 보류 에이징 · 확인 미에이징 | aging_ages_pending 15800 ms(16400 · 지연 200) · confirmed_never_ages 17000 ms(17900 · 7건/시행) — 200/200 |
| CLEAR 1종 | ClearDTC 뒤 확인 항목 잔존 | clear_keeps_confirmed 18900 ms(19500) — 200/200 |
| STATUS 2종 | Pending 미설정 · Confirmed 조기 설정 | pending_not_set 19400 ms(20000) · confirmed_too_early 19900 ms(20500) — 200/200 |
| CAP 1종 | 정원 12칸 초과 수용 | capacity_over_accepts 21800 ms(22400) — 200/200 |
| 의도된 한계 | NVM 쓰기 마모 관측 불가 | displacement_wear_unobservable — 표본 25,600개 · 사유 0 · 탐지 **0/200**(Wilson 상한 1.8845 %) |
| 합계 · 게이트 | 탐지·격리·복구·계약 | 탐지 14종 × 200회 = **2,800/2,800 (100.0 %, Wilson 하한 99.863 %)** · 격리 2,800 · 복구 2,800 · 한계 0/200 · 대조 오탐 **0/3,000**(상한 0.1279 %) · 조작 603,000 · 체크포인트 738,000 · 결함 이벤트 11,800 · 저장 351,000 · 퇴출 33,000 · 거부 3,000 · 에이징 삭제 3,000 · **2,040/2,040 PASS**(model 188 · normal 26 · scenario 355 · contract 1,451 · replay 20) · 단위 테스트 129 |

`dem_model.py` 는 `DemEntry`(이벤트 · 우선순위 · 발생 횟수 · 에이징 · 상태 바이트 · 저장 순번)와 `DemMemory`(정원 12칸 · `report_failed` · `report_passed` · `start_operation_cycle` · `aging_cycle` · `clear_dtc` · 합성 결함 스위치 15종) · `ControlMonitor`(도메인 9 · 300 ms 래치) · SplitMix64 · `pick_pool_event` · Wilson 구간을 제공한다. 상태 바이트는 TF 0x01 · TFTOC 0x02 · PDTC 0x04 · CDTC 0x08 · TFSLC 0x20 이고, 새 실패 슬롯은 `0x27`(TF|TFTOC|PDTC|TFSLC) · 발생 1 · 에이징 4 로 시작한다. 서로 다른 두 운영 사이클에서 실패하면(`failed_cycles >= 2`) 확인 비트가 서고, 깨끗한 사이클이 지나면 보류 비트가 풀린다. `dem_sim.py` 는 15구간(구간마다 `pre` 정상 → `window` 결함 → `post` 래치·`CLEAR`) 246스텝 타임라인과 고정 프로브 40행(`fail_low_28 = 28:27:1:4` · `second_cycle_fail_confirms = 28:2F:2:4` · `pending_blocks_aging = 28:2E:2:1` · `fault_duplicate_entry_created = 28:20:1:4 28:27:1:4 29:27:1:4 30:27:1:4` · `fault_capacity_over_accepts` 13칸 등)을 만들고, 대표 추적 `tie_ignores_occurrence` 시드 `1049534663361116460` 이 265이벤트(구간 15 · 스텝 246 · 결함 4) · 12400 ms 첫 탐지 · 13000 ms 복구 · 다이제스트 `93ba46a0ae239bf3` 를 고정한다. `gate_dem25.py` 는 모델·벡터, 정상 3갈래, 시나리오 15종, 골든 계약(1,451), 재현 다섯 그룹 2,040검사를 채점한다.

핵심 교훈: ① **퇴출은 보호를 먼저 보고 약한 쪽을 고른다** — 정원이 찬 상태에서 더 높은 우선순위 HIGH 가 와도 확인·보류 항목은 후보에서 빠지고, 남은 후보 중 우선순위 최하 → 발생 횟수 최소 → 먼저 저장된 항목이 나간다. ② **우선순위 숫자는 작을수록 높다** — 최고 우선순위(1)를 뽑는 결함은 기준이 LOW(50)를 밀어낼 때 CRITICAL(1)을 지운다. ③ **같은 우선순위에서는 발생 횟수가 이긴다** — 발생 3(LOW, 먼저 저장)과 발생 1(LOW, 나중 저장)이 함께 있을 때 기준은 발생 1, 결함은 먼저 저장된 발생 3 을 퇴출한다. ④ **보호는 두 비트다** — `PDTC 0x04` 는 깨끗한 사이클이 지나야 풀리고, `CDTC 0x08` 은 두 번째 운영 사이클 실패에서 선다. ⑤ **에이징은 실패·보류 항목을 건너뛴다** — 카운터 1 인 항목이 실패해 보류가 붙으면 기준은 카운터를 유지하고 보류를 무시하는 결함만 삭제한다. ⑥ **확인 항목은 에이징으로 회복된다** — 기준은 4→3 으로 줄지만 확인 항목이 에이징되지 않는 결함은 4 에 머문다. ⑦ **초기화는 확인 항목까지 지운다**. ⑧ **NVM 쓰기 마모는 관측 밖이다** — 표본 25,600개를 남겨도 관측이 같아 보이지 않는다(한계 0/200). 한계: 실제 차량·ECU·AUTOSAR DEM 스택이 아닌 표준 라이브러리 합성 시뮬레이션이고, 규칙(정원 12칸 · 에이징 한도 4 · 확인 임계 2사이클 · 보호 비트)은 학습용 단순화다. DEM 콜백·프리즈 프레임·이벤트 메모리 종류(Primary/Secondary)·DTC 설정 조건·UDS 0x19/0x14 서비스 계층·NVM 블록 관리·다중 결함 동시 주입은 넣지 않았다. 다음 편 후보: P2/P2* 응답 대기 타임아웃 감독, SecOC 32비트 MAC 비교, DEM 프리즈 프레임·확장 데이터 우선순위 결함. 기준선 게이트 2,040/2,040 · 정상 0/600 · 탐지 2,800/2,800 · 한계 0/200 · 대조 0/3,000.

## 83. 조건부 드리프트 가드(램프 서명 게이트 · 열별 면제) + 미세 드리프트 전용 스크린 (무선 FW QA #30)

```bash
python3 experiments/wireless/day30/conditional_guard.py --reps 30000 --only scn --json reports/wireless-day30/part_scn.json
python3 experiments/wireless/day30/conditional_guard.py --reps 30000 --only prof,drift --json reports/wireless-day30/part_prof_drift.json
python3 experiments/wireless/day30/conditional_guard.py --reps 30000 --only burst,ramp --json reports/wireless-day30/part_burst_ramp.json
python3 experiments/wireless/day30/conditional_guard.py --reps 30000 --only sweep --json reports/wireless-day30/part_sweep.json
# 네 조각을 run.json 으로 합친 뒤
python3 experiments/wireless/day30/gate30.py --from-json reports/wireless-day30/run.json \
    --json reports/wireless-day30/gate.json --txt reports/wireless-day30/gate-run.txt   # 35/64칸 · 0/8 GREEN · 계약 26/26
python3 -m pytest tests/unit/test_conditional_guard.py -q                                        # 21 passed
```

29편은 열별 최소 가중치 적응 배수 `EB_X_AC` 로 5/8 을 얻고 σ = 0.30 중간 드리프트 벽을 남겼다 — 그 벽을 넘는 유일한 수단은 #23 구 기울기 가드(중앙값 기울기 점수² q = 0.80, sticky)를 결합한 `EB_X_ACG`(σ = 0.30 1.97 %) 였는데, 가드가 램프 B4 의 38.9 % 에서 켜져 B4 검출을 63.08 → 50.46 % 로 팔았다. 30편은 그 가드를 **조건부**로 만든다(같은 고정 시드 합성 스트림 9개 시나리오 × 30,000회, 실장비 측정 아님).

① **스트림 램프 서명 게이트(`EB_X_ACGR`)** — 한 열람에서 한 지표가 유독 튀는 서명 `Z_max = max_{m: K_m≥1} z_m²`(조건부 정규점수 제곱, 안정 앙상블 열람별 q95 문턱: 열람 2 3.52 · 열람 5 7.15 · 열람 7 7.97)이 보이면 그 스트림의 구 가드를 끈다(off). B4 50.46 → **57.19 %**(+6.7 %p) 지만 σ = 0.30 은 1.97 → 2.59 % 로 돌아선다 — 서명이 G2 41.4 % · G1 15.0 % 에서도 보여 진짜 드리프트의 가드까지 꺼지기 때문이다. 스트림 게이트만으로는 2.5 % 문턱을 못 넘는다.

② **열별 조건부 가드(`EB_X_ACGC_Q95` · `EB_X_ACGC`)** — 서명을 스트림이 아니라 **열**에 건다. 돌출 열(그 지표의 z² > 안정 앙상블 열 분위수 q0.95)만 가드에서 빼고 나머지 11열은 하한을 유지한다. B4 에서는 램프 지표 한 열만 뜨므로(열 셀 3.06 % vs G0 1.60 %) 그 열의 경계가 EB_X_AC 수준으로 남는다 → B4 **61.08 %**(col_q 0.95) · 58.09 %(col_q 0.99). 열별 게이트가 없으면 B4 48.59 %, 게이트 모드 B4: none 50.46 < block 54.07 < off 57.19 < col 61.08.

③ **미세 드리프트 전용 스크린(`excl`) + 열별 가드(`EB_X_ACDGC`, 추천)** — 구 가드는 12지표 기울기 점수² 의 중앙값(q0.80)을 보는데, 이를 **최댓값 한 지표를 뺀 나머지 11지표의 평균** `S_excl` 로 바꾸고 문턱을 q0.75 로 연다. 같은(q0.75, 열 q0.95)에서 old 60.77 / excl **61.16** / mean 61.56 %(B4), B1 79.20 / 81.79 / 82.63 %, S30 1.91 / 2.06 / 2.15 %. **EB_X_ACDGC**: G1 0.22 · G2 1.58 · G3 0.65 · B1 **81.79** · B4 **61.16** · 오귀인 0.18 · 통합 오탐 **0.61** · 검출 **36.66** · PPV 98.36 · 정확도 68.02 · savings 2.25 → 5/8. σ = 0.30 **2.06 %**(ACG 1.97 · AC 4.92 · DS 2.79) · σ = 0.45 2.94 % · σ = 0.60 3.12 % · 버스트 λ0.30 2.69 % · 램프 8 % 61.43 %.

| 갈래 | 무엇을 쟀나 | 실측 (2026-12-27, Linux x86_64 · 4 vCPU · CPython 3.12.16 · numpy 2.5.4 · 고정 시드 20261223+ · 합성 스트림) |
|---|---|---|
| 램프 서명 | `zmax` q95 문턱 · 발동률 | 문턱 열람 2 3.52(이산 동률 q90=q95=q99) · 열람 5 7.15 · 열람 7 7.97(q99 11.36) · 서명 sticky: G0 5.0 % · G1 15.0 % · G2 41.4 % · G3 99.2 % · B4 **53.1 %** · 열 셀 돌출(z² q95): G0 1.60 % · G1 3.95 % · G2 5.87 % · B4 3.06 % |
| 스트림 게이트 모드 | B4 · S30 | none(ACG) 50.46 / 1.97 · off(ACGR) **57.19 / 2.59** · block(ACGH) 54.07 / 2.07 · col(ACGC_Q95) **61.08 / 2.39** |
| 스트림 게이트 스윕 | zmax q · slope_max | zmax q0.90 3.22 / 58.85 · q0.95 2.59 / 57.19 · q0.99 2.12 / 53.19 · slope_max q0.95 2.70 / 57.20 (S30 / B4) |
| 열별 문턱③ | col_q 0.95→0.99 | B4 61.16 → 60.18 → 58.93 → 57.69 % · S30 2.06 → 1.95 → 1.82 → 1.74 % · 게이트 없음 48.59 / 1.59 (단조) |
| 전용 스크린② | screen_q 0.70→0.90 | S30 1.83 → 2.06 → 2.43 → 2.85 → 3.39 % · B4 60.62 → 61.16 → 61.63 → 62.06 → 62.53 % (2.5 문턱은 0.80–0.85 사이, 운영점 0.75 = 여유 0.44 %p) |
| 스크린 통계① | old · excl · mean |(q0.75, 열 q0.95) B4 60.77 / **61.16** / 61.56 · B1 79.20 / 81.79 / 82.63 · S30 1.91 / 2.06 / 2.15 % |
| **EB_X_ACDGC (추천)** | 차단/검출 · 신뢰도 | G1 0.22 · G2 1.58 · G3 0.65 · B1 81.79 · B4 **61.16** · 오귀인 0.18 · 오탐 **0.61** · 검출 36.66 · PPV 98.36 · 정확도 68.02 · 절감 2.25 (5/8) |
| 스윕 | σ · λ · 램프 | σ0.30 **2.06** (AC 4.92 · ACG 1.97 · DS 2.79) · σ0.45 2.94 · σ0.60 3.12 · λ0.30 **2.69** (AC 3.11) · 램프 8 % **61.43** (ACG 51.41 · AC 63.32) |
| 가드 진단 | excl q0.75 sticky 발동 | G0 21.7 · G1 81.1 · G2 88.5 · G3 99.9 · B1 24.1 · B2 42.8 · B4 45.9 · B3 99.8 % |
| 게이트 | `gate30.py` 8규칙 × 8기준 + 계약 26개 | **35/64칸 · 0/8 GREEN** (i.i.d. 18/24 · 비정상 17/40) · 5/8 규칙 다섯(EB_X_DS · EB_X_AC · EB_X_ACG · EB_X_ACGR · EB_X_ACDGC) · 계약 **26/26 GREEN** · 단위 테스트 21개 |

핵심 교훈: ① **구 가드의 램프 비용은 \"어디를 굳히는가\"의 문제다** — 12열을 한꺼번에 굳히면 램프 지표 한 열이 검출을 잃는다. 돌출 열 하나만 빼면(열별 조건부 가드) σ = 0.30 보호(2.06 vs 1.97 %)를 거의 지키고 B4 를 50.46 → 61.16 % 로 되찾는다(AC 63.08 % 와 1.9 %p 차이). ② **스트림 단위 램프 서명 게이트는 부족하다** — 서명이 G2 41.4 % · G1 15.0 % 에서도 보여 가드를 꺼 버리고 σ0.30 이 2.59 % 로 돌아선다. ③ **미세 드리프트 전용 스크린은 한 열 제외 평균이 중앙값보다 낫다** — 같은 문턱에서 B1 79.20 → 81.79 % · B4 60.77 → 61.16 %, S30 은 1.91 → 2.06 % 로 2.5 % 아래. ④ **열별 문턱과 스크린 문턱 모두 단조** — col_q 0.95→0.99 에서 B4 61.16→57.69 % · S30 2.06→1.74 %, screen_q 0.70→0.90 에서 S30 1.83→2.39→3.39 %. 한계: EB-X 계열의 세 빨간 칸(miss 급성 · miss 점진 · savings)은 그대로이고, 열별 돌출 문턱은 열을 풀링한 안정 q95 라 열람별로는 조정하지 않는다. 다음 편(#31) 후보: 급성 회귀는 시간 몰림 z² 를 올리지 않으므로 수준 기반 돌출 통계 결합, 또는 열별 문턱의 열람별 적응. 기준선 게이트 35/64 · 0/8 GREEN · 5/8 규칙 5개 · 계약 26/26.

## 84. 분산 보정 창 앞 가드 — 동결 중 T_pre 를 국소 분산비 v̂ 로 나눠 49체크 누수 10.5 % → 0.0 % (로봇 QA #33)

```bash
python3 experiments/physical_ai/day33/variance_scaled_guard.py --json reports/physical-ai-day33/parts/p_cal.json --only cal
python3 experiments/physical_ai/day33/variance_scaled_guard.py --json reports/physical-ai-day33/parts/p_bnd1.json --only "bnd:300,400,500"
python3 experiments/physical_ai/day33/variance_scaled_guard.py --json reports/physical-ai-day33/parts/p_str.json --only strength
python3 experiments/physical_ai/day33/variance_scaled_guard.py --json reports/physical-ai-day33/parts/p_loop1.json --only "loop:0,1"
python3 experiments/physical_ai/day33/variance_scaled_guard.py --json reports/physical-ai-day33/parts/p_varf.json --only varf
# 조각 11개를 run.json 으로 합친 뒤
python3 experiments/physical_ai/day33/gate33.py --json reports/physical-ai-day33/run.json \
    --out reports/physical-ai-day33/gate.json --txt reports/physical-ai-day33/gate-run.txt   # 38/38 GREEN
python3 -m pytest tests/unit/test_variance_scaled_guard.py -q                                    # 17 passed
```

32편의 조기 창 앞 가드(EARLY_F1200, 문턱 2.0)는 49체크 반복 점검에서 정상·선형 드리프트 0.0 % 였지만 **분산 드리프트(표준편차 1→1.5 배)** 에서 체크당 0.21 % → 49체크 누적 **10.5 %** 의 스트림에서 한 번은 켜졌다(문턱 2.5 1.5 % · 3.0 0.0 %). T_pre 는 잔차 분산에 비례해 커지는데 기준선 R 은 분산 1 일 때 값이라, 49체크 구간의 분산비(1.42~2.03 배 · v100 q50 1.649)만큼 귀무에서도 부푼다. 33편은 **같은 T_pre 를 그 시점의 분산비 추정치 v̂ 로 나눠**(T_pre / v̂ ≥ 2.0) 문턱을 올리지 않고 누수를 닫는다(같은 고정 시드 합성 스트림 · 실기 측정 아님).

① **v̂ 다섯 모드** — `v100` 최근 100틱 분할 분산비(`compound_refreeze.var_segment` — 32편 진단기의 `var` 와 같은 식) · `v100c` 그 값의 하한 1(`max(1, v̂)`, 추천)** · `v100h` `sqrt(max(1, v̂))` 반보정 · `v800` 넓힌 창 800틱 평행선 회귀 잔차의 분산비(80블록 잔차 trace ÷ 기준선 trace) · `v800c` 그 값의 하한 1. 정책은 `S100_F1200`(v100c) · `S100U_F1200`(v100) · `S100H_F1200`(v100h) · `S800_F1200`(v800c) · `S800U_F1200`(v800). 나머지 두 문(cp ≥ freeze_start + 100 · qcl ≥ 100)과 재동결 동작은 32편 그대로다.

② **반복 점검 교정(200스트림 × 49체크 · 모두 문턱 2.0 에 맞춰 비교)** — 분산 드리프트 누적 **raw20 10.5 % → raw25(문턱 2.5) 1.5 % → raw30 0.0 % · s100 0.0 % · s100u 0.0 % · s100h 1.5 % · s800 0.0 % · s800u 0.0 %**; 정상·δ0.002·δ0.004 는 전 규칙 누적 0.0 %(s100u 만 정상 체크당 0.01 %). 분산 드리프트 max T s100(q50 0.876 · q95 1.333 · max 1.639) vs raw20(1.475 · 2.251 · 2.747). 1.0σ(gap 700) 검출 200틱/400틱/전체: raw20 36.5/42.0/44.0 % · **s100 35.0/40.5/42.0 %** · s100h 36.0/41.5/43.0 % · s800 32.5/38.0/40.0 % · s100u 41.0/48.5/49.5 % · **raw25 10.0/12.0/13.0 % · raw30 2.5 %**. 1.5σ: raw20 99.0 % · s100 99.0 % · raw25 96.5 % · raw30 84.0 %. 2.0σ·3.0σ 전 규칙 100 %(보정 지연 25틱 · 문턱 2.5/3.0 50틱). 계단 gap 300~1,000 8개 모든 규칙 200틱 내 100 % · 계단 전 오탐 0.0 % · 마진 0/50/100/200 재점화 0.0 %.

③ **경계(gap 300~1,500 × 10정책 × 60스트림 — 32편과 같은 스트림)** — S100 은 EARLY 와 사실상 같다(13 gap 알람 차 최대 **+0.0682 %p**(gap 500: 5.9054 → 5.9736) · 최소 0.0 %p · late2 최대 +0.0278 %p). gap 700 EARLY = S100 = **2.9562**(late2 4.6833 · early 1.0 · 63틱 · 동결 42.09 % · 동결 중 알람 6.7622 %). 문턱만 올린 대조군 비용: **raw25 최대 +0.6450 %p**(gap 400: 4.3746 → 5.0196) · raw30 +1.2421 · S100H +0.2718 · S100U +0.3504 · S800 +0.5616(gap 600 에서 −0.1406 이득도). gap 300: EARLY 3.7587 · S100 3.7598 · S100U 3.7366 · raw25 3.9127 · raw30 4.1257. gap 600: 3.6315 · raw25 3.5221 · S800 3.4909. gap 1,300~1,500 은 전 정책 SMOOTH·PRE 와 같다(조기 0).

④ **세기(gap 700 · 7정책)** — 1.0σ MV600 3.7301 · PRE 3.6464 · EARLY 3.0087(late2 10.5444 · 조기 0.4) · S100 **3.0725**(11.0 · 0.38) · raw25 3.5453(15.9167 · 0.07) · S100H 3.0540 · S800 3.0870; 1.5σ EARLY 2.0225 · S100 2.0391 · raw25 2.3736; 2.0σ EARLY 계열 모두 2.9562; 3.0σ EARLY 계열 모두 7.4699 · late2 22.4611(PRE 17.0312 · MV600 11.5428 — 세기는 v̂ ≈ 1 이라 무변경).

⑤ **폐루프(8시나리오 × 10정책)** — 열 정책이 같다: null 0.1355 · drift_002 0.2395 · drift_004 0.9442 · var_drift 0.2801 · step 1.3264 · drift_step 1.3822 · step_clear 1.1036(SMOOTH 1.0826 · PRE 1.0993) · step_two 2.5699(MV600 2.6065).

⑥ **동결 중 분산 드리프트 — 33편 새 시나리오 2개 × 6정책**(t1 ∈ [2000, 2600) +2σ 계단 뒤 1,200틱에 걸쳐 표준편차 1→1.5 배 · 계단은 자란 잡음 뒤에 더함) — `var_step`: EARLY 거짓 조기 재동결 **0.03회/에피소드**(60스트림 중 2건 — 스트림 37·49) · S100·S100U·S800·raw25·SMOOTH **0.0**; 알람 EARLY 4.5243 vs S100 4.5554(= SMOOTH). 그 두 스트림은 EARLY 에서 알람이 더 낮다(4.4130 vs 4.4783 · 2.7174 vs 4.5217) — 거짓 재동결이 기준선 공분산을 분산이 자란 창으로 다시 잡아 준 부수효과다. `var_step_g700`: 조기 재동결 EARLY 1.07 · raw25 1.03 · **S100 1.00** · S800 1.02; 알람 EARLY 4.2178 · S100 4.2790 · late2 6.3667 vs 6.3111 · 한 번에 보인 57 vs 58틱 · SMOOTH 10.2380(late2 58.0389 · 동결 중 알람 37.0023).

| 갈래 | 무엇을 쟀나 | 실측 (2026-12-27, Linux x86_64 · 4 vCPU · CPython 3.12.16 · numpy 2.5.4 · 고정 시드 291001+ · 합성 스트림 · 조각 965.53 s) |
|---|---|---|
| 반복 점검 누수 | 분산 드리프트 49체크 누적 | raw20 **10.5 %** · raw25 1.5 % · raw30 0.0 % · **s100 0.0 %** · s100u 0.0 % · s100h 1.5 % · s800 0.0 % · 정상·δ0.002·δ0.004 0.0 % |
| 잃은 검출 | 1.0σ(200틱/전체) | raw20 36.5/44.0 · **s100 35.0/42.0** · raw25 10.0/13.0 · raw30 2.5/2.5 · s100u 41.0/49.5 · s800 32.5/40.0 · s100h 36.0/43.0 |
| 분산비 추정치 | 분산 드리프트 v̂ | v100 q50 1.649 · q95 2.030 · 평균 1.664 · v800 q50 1.472 · q95 1.821 · 평균 1.482 (정상 v100 q50 0.985 · q95 1.108) |
| 경계 비용 | S100 − EARLY 알람 | 최대 **+0.0682 %p**(gap 500) · 최소 0.0 · late2 최대 +0.0278 %p · gap 700 2.9562 동일 · raw25 최대 +0.6450 %p(gap 400) |
| 세기 비용 | S100 − EARLY 알람 | 1.0σ +0.0638 · 1.5σ +0.0166 · 2.0σ 0 · 3.0σ 0 (raw25 각각 +0.5366 · +0.3511) |
| 폐루프 | 8시나리오 × 10정책 | 열 정책 동일 — 비용 0 |
| 동결 중 분산 | var_step / var_step_g700 조기 재동결 | EARLY 0.03 / 1.07 → S100 0.0 / 1.00 · 알람 4.5243 / 4.2178 vs 4.5554 / 4.2790 |
| 게이트 | `gate33.py` 6섹션 | **38/38 GREEN** · 단위 테스트 17개 |

핵심 교훈: ① **문턱을 올리는 것보다 통계를 나누는 쪽이 싸다** — 같은 누수 예산을 문턱 2.5 로 사면 1.0σ 검출이 36.5 → 10.0 % 로 무너지는데, T_pre 를 v100 분산비로 나눈 S100 은 문턱 2.0 그대로 누수 0.0 % · 1.0σ 35.0 % 를 지킨다. ② **하한 1 이 안전장치다** — v̂<1 일 때도 문턱을 낮추는 s100u 는 1.0σ 41.0 % 로 더 민감하지만 정상에서 체크당 0.01 %(max 2.172)가 처음 생긴다. ③ **v800 은 분산이 갓 자랄 때 늦다** — 800틱 평균이라 q50 1.472(v100 1.649), 경계 비용도 더 크다(gap 400 +0.5616). ④ **거짓 조기 재동결은 공짜가 아니지만 알람에는 작게 보인다** — var_step 의 2건은 우연히 기준선 공분산을 다시 잡아 알람을 낮췄고, 보정본은 SMOOTH 와 같은 값으로 돌아간다. 한계: v100 은 100틱·6성분 표본 하나라 그 자체 변동이 있고(정상 q95 1.108), 동결 중 분산 재척도(phase 3 에서 S_act 갱신)는 범위 밖이다. 다음 편 후보: 동결 중 분산 재척도, 또는 3.0σ 급 계단의 기준선 승격(late2 22.4611 % — cp 추정 오차). 기준선 게이트 38/38 · S100 경계 최대 +0.0682 %p · 누수 0.0 % · 1.0σ 35.0 %.

## 85. DoIP 라우팅 활성화·논리 주소·KeepAlive(Alive Check) 결함 주입 (차량 SW QA #26)

```bash
python3 experiments/vehicle_sw/doip_routing/doip_sim.py --json reports/vehicle-sw-doip26/run.json
python3 experiments/vehicle_sw/doip_routing/gate_doip26.py --from-json reports/vehicle-sw-doip26/run.json \
    --gate-json reports/vehicle-sw-doip26/gate.json --txt reports/vehicle-sw-doip26/gate-run.txt   # 2,231/2,231 PASS
python3 -m pytest tests/unit/test_doip_routing.py -q                                              # 124 passed
```

25편은 가상 DEM 이벤트 메모리였다. 26편은 통신 계층으로 올라가 **DoIP(ISO 13400-2) 라우팅 활성화**를
다룬다 — 소켓 5칸 · 라우팅 활성화 등록 정원 4칸 · 테스터 주소 범위 0x0E00~0x0EFF · 활성화 응답 코드
(0x10 성공 · 0x06 · 0x0C · 0x08 · 0x09 · 0x07) · 진단 메시지 라우팅과 방송 0xE400 팬아웃 ·
Alive Check(0x0007/0x0008) KeepAlive 타이머(900 ms 무활동 → 요청 · 300 ms 무응답/잘못된 출처 주소 →
소켓 닫기 · 연결만 된 소켓 1,500 ms 무활동 → 닫기)를 표준 라이브러리 합성 게이트웨이 두 대(기준·결함)로
락스텝 대조한다(실차·실제 DoIP 스택 아님 · 고정 시드 20261249 · 15구간 20스텝 = 300스텝 · 30,000 ms).

① **정상 3갈래 × 200회 오탐 0/600**(0.0 %, Wilson 95 % 상한 **0.6362 %**) — 조작 32,800 · 체크포인트
120,000 · 활성화 성공 6,400 · 거절 2,000 · 진단 OK 1,200 · 부정 응답 1,200 · 전달 2,000 ·
Alive Check 요청 2,400 · 유효 응답 400 · 잘못된 출처 주소 400 · 시간초과 닫기 800 · 테스터 닫기 400.
갈래별 조작/체크포인트: 전체 흐름 16,400/60,000(시행당 82) · 활성화·주소·정원 6,400/20,000(32) ·
라우팅·응답·KeepAlive 10,000/40,000(50).

② **결함 14종 × 200회 = 탐지·격리·복구 2,800/2,800**(100.0 %, Wilson 95 % 하한 **99.863 %**) ·
같은 시드 정상 대조 **0/3,000**(상한 0.1279 %) · 의도된 한계 1종 `tcp_retransmit_timer_unobservable`
**0/200**(상한 1.8845 %, 재전송 표본 1,600). 도메인 6: ACTIVATE 2 · ADDRESS 3 · CAP 2 · ROUTING 3 ·
ACK 1 · KEEPALIVE 3. 첫 탐지 800~26,800 ms · 복구 시각 1,100~27,700 ms · 탐지 지연 0 ms 9종 ·
`fifth_registration_accepted` 200 ms · `alive_check_not_sent` 300 ms ·
`alive_check_wrong_sa_accepted` 400 ms · `alive_check_timeout_ignored` 600 ms.
15종 합계: 조작 246,000(ACT 63,000 · ALIVE 6,000 · CLOSE 3,000 · CONNECT 66,000 · DIAG 18,000 ·
RESET 90,000 · IDLE 654,000) · 체크포인트 900,000 · 결함 이벤트 10,600 · 기준 활성화 성공 48,000 ·
거절 15,000 · 진단 OK 9,000 · 부정 응답 9,000 · 전달 15,000 · Alive Check 요청 18,000 ·
시간초과 닫기 6,000 · 결함 활성화 성공 48,800 · 거절 14,200 · 진단 OK 9,600 · 부정 응답 8,400 ·
전달 15,200 · 요청 17,800 · 억제 800 · 시간초과 무시 200 · 시간초과 닫기 5,600 · 누수 200 ·
재전송 표본 1,600.

③ **대표 추적** `sa_change_on_active_socket_accepted` 시드 `14536280425132876083` — 300스텝 ·
결함 이벤트 7 · 4,800 ms 첫 탐지 · 5,400 ms 마지막 이벤트 · 5,700 ms 복구 · 다이제스트
`aa933a99b0acd640`(같은 시드 두 번 일치). 활성화된 소켓 1 에 0x0E01 로 재활성화 요청이 오면 기준은
0x08 거절(0x0E00 유지), 결함은 0x10 응답 + 출처 주소 덮어쓰기(0x0E01).

④ **고정 프로브 40행 · 게이트 `gate_doip26.py` 2,231/2,231 PASS**(model 158 · normal 37 · scenario
277 · contract 1,742 · replay 17) · 단위 테스트 124개.

| 갈래 | 무엇을 쟀나 | 실측 (2026-12-27, Linux x86_64 · 4 vCPU · CPython 3.12.16 · 고정 시드 20261249 · 합성 시뮬레이션 · 약 6.8초) |
|---|---|---|
| 정상 3갈래 | 오탐 · 조작 · 체크포인트 | **0/600 (0.0 %, 상한 0.6362 %)** · 조작 32,800 · 체크포인트 120,000 · 활성화 성공 6,400 · 거절 2,000 |
| 탐지 14종 | 탐지·격리·복구 · 지연 | **2,800/2,800 (100.0 %, 하한 99.863 %)** · 지연 0 ms 9종 · 200/300/400/600 ms 4종 |
| 타임아웃 시나리오 | 첫 탐지 · 복구 시각 | `fifth_registration_accepted` 9,000/9,700 · `alive_check_not_sent` 21,100/21,700 · `alive_check_timeout_ignored` 23,400/23,700 · `alive_check_wrong_sa_accepted` 25,200/25,700 |
| 상태형 시나리오 | 첫 탐지 · 복구 시각 | `unknown_sa` 800/1,700 · `unsupported_type` 2,800/3,700 · `sa_change` 4,800/5,700 · `duplicate_sa` 6,800/7,700 · `closed_socket_registration_leaked` 26,800/27,700 (이벤트 7건/시행) |
| 출력형 5종 | 이벤트 · 복구 | 1건/시행 · 복구 = 마지막 이벤트 + 300 ms(10,800→11,100 · 12,800→13,100 · 14,800→15,100 · 16,800→17,100 · 18,800→19,100) |
| 한계 1종 | 재전송 표본 vs 관측 | **0/200 (상한 1.8845 %)** · 표본 1,600(시행당 8) · 관측 변화 0 |
| 대조 | 같은 시드 정상 대조 | **0/3,000 (상한 0.1279 %)** · 시행 다이제스트 200개 모두 다름 |
| 게이트 | `gate_doip26.py` 5그룹 | **2,231/2,231 PASS** · model 158 · normal 37 · scenario 277 · contract 1,742 · replay 17 · 단위 테스트 124개 |

핵심 교훈: ① **활성화 판정은 순서가 계약이다** — 활성 소켓의 출처 주소 교체(0x08) · 범위 밖 주소(0x06) ·
미지원 타입(0x0C) · 다른 소켓 중복(0x09) · 정원 초과(0x07)가 각각 다른 스텝에서 갈리고, 결함 하나가
그 순서를 건너뛰면 바로 같은 자리에서 사유가 분류된다. ② **출력만 어긋나는 결함은 1건으로 잡힌다** —
비활성 소켓 전달·출처 불일치·모르는 대상·방송 팬아웃 누락·긍정 응답 누락은 상태를 바꾸지 않아 결함 창
첫 스텝에서 갈리고 300 ms 래치 뒤 복구로 센다(1건/시행). ③ **타이머 결함은 만료 스텝에서 갈린다** —
Alive Check 미송신은 900 ms 무활동 스텝(+300 ms), 시간초과 무시는 요청 + 300 ms(+600 ms), 잘못된 출처
주소 수용은 응답 스텝(+400 ms)에서 처음 보인다. ④ **닫힌 소켓 누수는 다음 활성화를 막는다** — 테스터가
닫은 소켓의 등록을 표에 남기면 같은 출처 주소가 다른 소켓에서 0x09 로 거절돼 정상 재활성화(0x10)와
갈린 뒤 `RESET` 까지 7건이 이어진다. 한계: 실제 차량·게이트웨이·DoIP 스택이 아닌 합성 시뮬레이션이고,
주소 범위·타이머(900/300/1,500 ms)·응답 코드·판정 순서는 학습용 단순화다. TCP/TLS·헤더 버전 검사·차량
식별(0x0001~0x0004)·확인(0x11) 2단계 활성화·다중 게이트웨이·동시 결함 주입은 넣지 않았다. 다음 편
후보: DoIP 차량 식별·엔티티 상태 질의, 활성화 확인(0x11) 2단계, 진단 응답 타임아웃(P2/P2*) 감독.
기준선 게이트 2,231/2,231 · 정상 0/600 · 탐지 2,800/2,800 · 한계 0/200 · 대조 0/3,000.


## 86. 수준 기반 돌출 통계(후보 제외 중앙값 기준 수준 z) + 배경 조용 조건의 수준 돌출 열 경계 되돌리기 (무선 FW QA #31)

```bash
python3 experiments/wireless/day31/level_standout.py --reps 30000 --only scn --json reports/wireless-day31/part_scn.json
python3 experiments/wireless/day31/level_standout.py --reps 30000 --only prof,drift --json reports/wireless-day31/part_prof_drift.json
python3 experiments/wireless/day31/level_standout.py --reps 30000 --only burst,ramp --json reports/wireless-day31/part_burst_ramp.json
python3 experiments/wireless/day31/level_standout.py --reps 30000 --only sweep --json reports/wireless-day31/part_sweep.json
# 네 조각을 run.json 으로 합친 뒤
python3 experiments/wireless/day31/gate31.py --from-json reports/wireless-day31/run.json \
    --json reports/wireless-day31/gate.json --txt reports/wireless-day31/gate-run.txt   # 35/64칸 · 0/8 GREEN · 계약 23/23
python3 -m pytest tests/unit/test_level_standout.py -q                                        # 22 passed
```

30편은 램프 서명(조건부 시간 몰림 z²)을 열별로 보고 그 열만 가드 하한에서 빼 `EB_X_ACDGC` 로 5/8 을 얻었지만, **급성 회귀(B1)는 시간 몰림 z² 를 올리지 않는다**(실패가 시간에 고르게 5 %). 31편은 **수준 돌출 통계**를 둘째 축으로 더한다(같은 고정 시드 합성 스트림 9개 시나리오 × 30,000회, 실장비 측정 아님).

① **수준 돌출 통계 `L_m`** — 열람 i(n ≥ 40)·지표 m 에서 후보를 뺀 나머지 11열의 중앙값 `m̃_m`, 평탄화 비율 `p̃_m = (m̃_m + 0.5)/(n + 1)`, `L_m = (K_m − n·p̃_m)/sqrt(n·p̃_m(1 − p̃_m))`. 문턱은 안정(θ = 2 %) 앙상블의 **스트림 최댓값** `max_m L_m` 분위수 q99(열람 2 5.06 → 열람 4 4.55 → 열람 7 3.71, 단조 감소). 급성 회귀 열은 L_m 이 크고 램프 열은 늦은 열람에서 커진다.

② **배경 조용 조건**(인정된 돌출 열만 쓴다) — ㉠ 나머지 11열 중앙값 비율 `m̃_m/n ≤ 1.0 %`(= 합격 기준 θ 2.0 % 의 절반), ㉡ 나머지 11열의 시간 산포 `log φ_time^(−m)` 가 안정 셀 q0.90 이하(열람 2 −0.27 → 열람 7 0.22), ㉢ 교차 산포 로그 `log(max(log φ_cross^(−m), 1e−12))` 도 안정 셀 q0.90 이하(바닥 −27.63 → 열람 7 −1.71). 원시 수준 돌출은 G2 70.8 % · G3 98.9 % · B1 100 % 에서 보이지만, 세 조건을 통과한 스트림은 B1 **98.3 %** · B4 **87.6 %** · G2 **10.9 %** · G3 **66.2 %** · G1 **1.0 %** 로 갈린다.

③ **열람별 통과율(열람 2..7, 스트림 %)** — B1 4.9 → 33.1 → 63.2 → 81.7 → 79.8 → 78.0 · B4 0.0 → 0.1 → 4.6 → 9.7 → 46.8 → 78.2 · G3 24.6 → 36.0 → 37.9 → 14.2 → 2.7 → 0.2 (이른 열람의 버스트 통과가 G3 의 비용).

④ **EB_X_ACDGLR(추천) — 인정된 돌출 열의 경계를 고정 OBF 경계(ρ = 0)로 되돌리기** — 그 열람에 한해 EB-X 과대산포 인플레이션·적응 배수·가드 하한을 모두 취소한다. **G1 0.22 · G2 1.79 · G3 2.12 · B1 88.55 · B4 71.15 · 오귀인 0.82 · 통합 오탐 1.03 · 검출 41.57 · PPV 97.58 · 정확도 70.27 · savings 3.08 → 5/8**. EB_X_ACDGC(81.79 / 61.16 / G2 1.58 / G3 0.65) 대비 B1 +6.8 %p · B4 +10.0 %p, 대가는 G2 +0.21 %p · G3 +1.47 %p(둘 다 2.5 % 이하). 가드 면제만 더한 `EB_X_ACDGL` 은 B1 84.85 · B4 62.70 · G2 1.61 · G3 0.67.

| 갈래 | 무엇을 쟀나 | 실측 (2026-12-27, Linux x86_64 · 4 vCPU · CPython 3.12.16 · numpy 2.5.4 · 고정 시드 20261223+ · 합성 스트림) |
|---|---|---|
| 수준 돌출 문턱 | 스트림 최댓값 `max_m L_m` 분위수 | q50 1.29–1.69 · q90 2.62–3.62 · q99 **5.06 → 4.55 → 3.71**(열람 2·4·7) · q999 4.47–6.50 (열람 따라 단조 감소) |
| 배경 조용 문턱 | `log φ_time^(−m)` · `log log φ_cross^(−m)` q0.90 | yt −0.27 → 0.04 → 0.12 → 0.20 → 0.22 · yc −27.63(열람 2) → −0.93 → −1.16 → −1.36 → −1.58 → −1.71 |
| 돌출 진단 | 원시 → 통과 스트림 % | G0 8.1 → 7.2 · G1 3.3 → **1.0** · G2 70.8 → **10.9** · G3 98.9 → 66.2 · B1 100 → **98.3** · B3 100 → 66.5 · B4 100 → **87.6** · B2 98.6 → 90.2 · B5 100 → 67.8 |
| **EB_X_ACDGLR (추천)** | 차단/검출 · 신뢰도 | G1 0.22 · G2 1.79 · G3 2.12 · B1 **88.55** · B4 **71.15** · 오귀인 0.82 · 오탐 1.03 · 검출 41.57 · PPV 97.58 · 정확도 70.27 · 절감 3.08 (5/8) |
| 가드 면제만 | `EB_X_ACDGL` | B1 84.85 · B4 62.70 · G2 1.61 · G3 0.67 · 오탐 0.62 · 검출 37.77 · 절감 2.32 (5/8) |
| 배경 시간 산포 문턱 | quiet_q q50→no_quiet | B1 84.77 → 85.95 → **88.55** → 90.64 → 94.18 → 96.88 · B4 66.11 → 81.71 · G2 1.64 → 1.68 → **1.79** → 1.94 → 2.33 → 4.67 (S30 2.06 불변) |
| 배경 수준 문턱 | bg 0.75 → 1.50 · no_bg | G2 1.58 → **1.79** → 2.61(첫 실패) → 3.70 → 4.39 · no_bg S30 6.89 · B1/B4 는 88.55 / 71.15 불변 |
| 수준 돌출 문턱 | level_q q90→q999 | 다섯 점 모두 B1 88.55 · B4 71.15 · G2 1.79 (배경 조용 조건이 발동을 결정) |
| 모드 | guard · reset · no gate | B1/B4 guard 84.85/62.70 < reset **88.55/71.15** · 배경 조건 없음(reset_no_gate) G2 **30.59** · S30 **16.47** · B1 96.88 · B4 81.71 |
| 스윕 | σ · λ · 램프 | σ0.30 **2.06**(ACDGC 2.06 · AC 4.92) · σ0.45 2.94 · σ0.60 3.13 · λ0.30 **2.77**(ACDGC 2.69) · 램프 6 % 24.09(16.29) · 8 % **71.43**(61.43) · 12 % 96.30 |
| 게이트 | `gate31.py` 8규칙 × 8기준 + 계약 23개 | **35/64칸 · 0/8 GREEN** (i.i.d. 18/24 · 비정상 17/40) · 5/8 규칙 다섯(EB_X_DS · EB_X_AC · EB_X_ACG · EB_X_ACDGC · EB_X_ACDGLR) · 계약 **23/23 GREEN** · 단위 테스트 22개 |

핵심 교훈: ① **수준 돌출 열을 찾는 것은 쉽고, 쓸 만하게 만드는 것은 배경 조건이다** — 원시 수준 돌출만으로 경계를 되돌리면(reset_no_gate) B1 96.88 · B4 81.71 로 OBF 수준이 되지만 G2 30.59 · S30 16.47 % 로 무너진다. 배경 수준 ≤ 1.0 % 와 배경 시간·교차 산포 q0.90 두 조건이 G2 10.9 % · G1 1.0 % 로 걸러낸다. ② **수준 돌출은 시간 몰림 z² 가 못 잡는 급성 회귀를 잡는다** — B1 81.79 → 88.55 %(+6.8 %p), 램프 B4 도 61.16 → 71.15 %(+10.0 %p). ③ **경계 되돌리기는 가드 면제보다 강하다** — 가드 면제만(84.85/62.70)보다 고정 OBF 경계로 되돌리기(88.55/71.15)가 B1·B4 에서 더 낫고, σ = 0.30 은 그대로 2.06 % 를 지킨다. ④ **수준 돌출 문턱(q0.90~q0.999)은 inert** — 운영점에서는 문턱이 아니라 배경 조용 조건이 발동을 결정한다. ⑤ **남은 비용은 G3(2.12 %)와 이른 열람** — G3 통과율이 열람 2~4 에서 24.6·36.0·37.9 % 로 높다. 한계: 세 빨간 칸(miss 급성 11.45 % · miss 점진 28.85 % · savings 3.08 %)은 여전하고, 5/8 은 그대로다. 다음 편(#32) 후보: 이른 열람의 시간 산포 문턱을 열람 인식형으로 만들기, 또는 열별 문턱의 열람별 적응. 기준선 게이트 35/64 · 0/8 GREEN · 5/8 규칙 5개 · 계약 23/23.

## 87. 동결 중 분산 재척도 — 동결(phase 3) 중 var_pred 면 S_act 를 키워 var_step 알람 4.5554 → 1.4862 % · v̂ 기준선 고정 (로봇 QA #34)

```bash
python3 experiments/physical_ai/day34/midfreeze_rescale.py --json reports/physical-ai-day34/parts/p_cal.json --only cal
python3 experiments/physical_ai/day34/midfreeze_rescale.py --json reports/physical-ai-day34/parts/p_bnd1.json --only "bnd:300,400,500"
python3 experiments/physical_ai/day34/midfreeze_rescale.py --json reports/physical-ai-day34/parts/p_str.json --only strength
python3 experiments/physical_ai/day34/midfreeze_rescale.py --json reports/physical-ai-day34/parts/p_loop1.json --only "loop:0,1"
python3 experiments/physical_ai/day34/midfreeze_rescale.py --json reports/physical-ai-day34/parts/p_varf.json --only varf
# 조각 11개를 run.json 으로 합친 뒤
python3 experiments/physical_ai/day34/gate34.py --json reports/physical-ai-day34/run.json \
    --out reports/physical-ai-day34/gate.json --txt reports/physical-ai-day34/gate-run.txt   # 36/36 GREEN
python3 -m pytest tests/unit/test_midfreeze_rescale.py -q                                    # 14 passed
```

33편(S100_F1200)은 동결 중 체크에서 창 앞 계단 증거 T_pre 를 국소 분산비 v̂ 로 나눠 조기 재동결 누수를 닫았지만, 기준선 공분산의 **분산 재척도**(S_act *= var, 5분류 VARIANCE 즉 var ≥ 1.30 일 때)는 phase 0(평상)에서만 돌았다. 동결(phase 3) 중에는 분산이 자라도 S_act 가 그대로라, 계단 뒤 분산이 자라는 **var_step** 에서 동결 중 알람이 잡음 성장 탓에 부풀었다(S100 알람 4.5554 % · 동결 중 알람 16.4924 % · 동결 재척도 0). 34편은 **동결 중에도 같은 재척도를 돌리면** 어떻게 되는지 잰다(같은 고정 시드 합성 스트림 · 실기 측정 아님).

① **다섯 정책** — `full` phase 3 에서 var_pred 면 S_act *= var(1.30 이상) · `sqrt` 반재척도 · `th15` 진입 문턱 1.50. **함정**: 재척도가 S_act 를 키우면 33편 v100c v̂ 의 분모(trace S_act)도 함께 커져 보호가 풀린다 → **v̂ 기준선을 동결 진입 때 공분산 S_vref 로 고정**(`fref`). 정책은 `S100R_F1200`(naive · v̂ 는 재척도된 S_act) · **`S100RK_F1200`(추천 · 재척도 + 고정)** · `S100RKH_F1200`(sqrt + 고정) · `S100RKT_F1200`(th15 + 고정) · `EARLYR_F1200`(32편 EARLY + 재척도만). 기준 4정책(SMOOTH_MV600 · PRE · EARLY · S100)은 33편 `run_policy33` 위임이다.

② **반복 점검 교정(800스트림 × 49체크 = 39,200점검 · 동결 진입 기준선 R 고정)** — 분산 드리프트(1→1.5 배) 누수: **raw20 10.5 %(0.21 %/체크 · max 1.475·2.251·2.747) → s100 0.0 % → naive s100R 8.0 %(0.16 %/체크 · 1.406·2.172·2.708)** → 기준선 고정 s100RK **0.0 %** · s100RH 0.0 % · s100RT 0.0 %. 정상·δ0.002·δ0.004 는 전 6모드 누적 0.0 %. var_pred 진입률(체크당): 분산 드리프트 raw20·s100 97.19 % → 재척도 후 s100R·RK **4.08 %** · RH 7.52 % · RT 2.18 %; 정상 0.03 % → 0.01 %(스트림 0.5 %) · δ0.002 0.01 % · δ0.004 0.0 %. 끝 재척도 배수: s100R·RK **1.873** · RH 1.75 · RT 1.602 (정상·δ0.002 1.002 · 1.001 · 1.0).

③ **경계(gap 300~1,500 × 9정책 × 60스트림 — 33편과 같은 스트림)** — S100RK 는 13 gap 가운데 12 gap 에서 S100 보다 낮고 gap 1,100 에서 같다(최대 이득 **−0.2597 %p** gap 400: 4.3746 → 4.1149 · gap 300 −0.2265: 3.7598 → 3.5333 · 손해 0). gap 700: S100 2.9562 → S100RK **2.9435**(late2 4.6833 그대로 · 조기 1.0 그대로 · 동결 중 알람 6.7622 → 6.7321 · 동결 재척도 0.1). **naive S100R 만 gap 500 에서 손해**(5.9736 → 6.1047, +0.1311 %p). gap 1,300~1,500: S100 2.6261·2.6870·2.6612 → S100RK 2.5768·2.6286·2.6072. late2 최대 차 0.0 %p · 조기 재동결은 13 gap 모두 S100 과 같다 · detect2 200틱 100.0 %(gap ≤1,300 · gap 1,400 98.33 % 로 S100 과 같다).

④ **세기(gap 700 × 9정책)** — 1.0σ S100·S100RK 동일 3.0725(재척도 0) · 1.5σ 2.0391 → 2.0330 · 2.0σ 2.9562 → 2.9435 · 3.0σ 7.4699 → **7.4210**(동결 중 알람 17.4773 · 재척도 0.1 · 스트림 8.3 % · 끝 배수 1.011). late2 22.4611 · 조기 1.0 · 한 번에 보인 43틱은 그대로다(검출 손실 없음). 세기 비용 S100RK − EARLY: 1.0σ +0.0638 · 1.5σ +0.0105 · 2.0σ −0.0127 · 3.0σ −0.0489.

⑤ **폐루프(8시나리오 × 9정책)** — null 0.1355 · drift_002 0.2395 · drift_004 0.9442 · step 1.3264 은 9정책 모두 같다(재척도 0). var_drift 0.2801 → 0.2797 · drift_step 1.3822 → **1.3391** · step_clear 1.1036 → 1.0895 · step_two 2.5699 → 2.5489(late2 4.4222 → 4.3). S100RK 는 8시나리오에서 S100 과 같거나 낮다(최대 이득 −0.0431 %p) · 동결·해제·승격·조기 횟수는 S100 과 같다.

⑥ **동결 중 분산 드리프트 3시나리오 × 9정책** — `var_step`(계단 +2σ 뒤 1,200틱 σ 1→1.5 배): S100 4.5554 → S100RK **1.4862**(−67.4 % · 동결 중 알람 16.4924 → 5.0335 · 재척도 2.33회 · 스트림 100.0 % · 끝 배수 2.209) · EARLY 4.5243. `var_step_g700`: S100 4.2790 → **1.9225**(late2 6.3111 → **2.3056** · 동결 중 알람 9.7551 → 4.2547 · 재동결 뒤 4.4986 → 1.4505 · 조기 1.00 그대로 · 한 번에 보인 58틱 그대로 · 검출2 100.0). 새 `var_step_3`(+3σ 계단): 11.0192 → **5.2366**(동결 중 알람 39.5347 → 18.2514). 반재척도 S100RKH 1.8076 / 2.3344 / 6.0906 · 문턱 1.50 S100RKT 2.0120 / 2.5746 / 6.3254. **거짓 조기 재동결**: var_step EARLY 0.03 · naive S100R 0.02 → S100RK 0.0 · g700 naive 1.07 → 고정 1.00 · var_step_3 naive 0.05 → 고정 0.0. 동결 구조: 동결 26.78 % · 평균 835.4틱 · 해제 0.42 · 승격 1.63 · 재동결 0.87 모두 S100 과 같다.

| 갈래 | 무엇을 쟀나 | 실측 (2026-12-27, Linux x86_64 · 4 vCPU · CPython 3.12.16 · numpy 2.5.4 · 고정 시드 291001+ · 합성 스트림 · 조각 1147.54 s) |
|---|---|---|
| 반복 점검 누수 | 분산 드리프트 49체크 | raw20 **10.5 %** · s100 0.0 % · naive s100R **8.0 %** · 고정 s100RK **0.0 %** · s100RH 0.0 % · s100RT 0.0 % · 정상·δ0.002·δ0.004 0.0 % |
| var_pred 진입 | 체크당 %(분산 드리프트) | raw20·s100 97.19 → 재척도 s100R·RK **4.08** · RH 7.52 · RT 2.18 (정상 0.03 → 0.01) · 끝 배수 1.873 / 1.75 / 1.602 |
| 경계 비용 | S100RK − S100 알람 | 12 gap 낮음 · gap 1,100 0.0 · 최대 **−0.2597 %p**(gap 400) · naive S100R 최대 **+0.1311 %p**(gap 500) · late2 최대 0.0 %p |
| 세기 | gap 700 · 1.0~3.0σ | 1.0σ 3.0725 동일 · 1.5σ 2.0391 → 2.0330 · 2.0σ 2.9562 → 2.9435 · 3.0σ 7.4699 → **7.4210**(late2 22.4611 · 조기 1.0 · 43틱 그대로) |
| 폐루프 | 8시나리오 | null·drift_002·drift_004·step 그대로 · var_drift 0.2797 · drift_step 1.3391 · step_clear 1.0895 · step_two 2.5489 |
| **동결 중 분산** | var_step / var_step_g700 / var_step_3 | S100 4.5554 · 4.2790 · 11.0192 → **S100RK 1.4862 · 1.9225 · 5.2366** · late2 6.3111 → 2.3056 · 동결 중 알람 16.4924 → 5.0335 |
| 거짓 조기 재동결 | EARLY / naive / 고정 | var_step 0.03 / 0.02 / **0.0** · g700 1.07 / 1.07 / **1.00** · var_step_3 0.10 / 0.05 / **0.0** |
| 게이트 | `gate34.py` 6섹션 | **36/36 GREEN** · 단위 테스트 14개 |

핵심 교훈: ① **동결 중에도 재척도하면 잡음 몫이 걷힌다** — var_step 알람 4.5554 → 1.4862 %(−67.4 %) · 동결 중 알람 16.4924 → 5.0335 % · late2 6.3111 → 2.3056 %, 동결 구조(동결·해제·승격·조기 횟수)는 그대로다. ② **재척도와 v̂ 기준선 고정은 한 쌍이다** — 재척도가 S_act 를 키우면 v100c 의 분모도 커져 naive S100R 은 교정 누수 8.0 %(33편 s100 0.0 %)로 돌아가고 gap 500 에서 +0.1311 %p 손해다. 동결 진입 때 S_vref 로 고정하면 0.0 % · 손해 0 · 거짓 조기 재동결 0.0 이다. ③ **반재척도(sqrt)·문턱 1.50 은 중간 대조군** — var_step 1.8076 · 2.0120, 재척도 4.23 · 1.40회, 경계·세기·폐루프에서는 RK 와 같거나 S100 그대로다. ④ **세기·경계에서 손실이 없다** — 1.0σ 동일, 3.0σ −0.0489 %p, late2·조기·한 번에 보인 시간 모두 그대로다. 한계: var_pred 진입이 분산비 1.30 문턱에 달려 있어 완만한 분산 성장의 초반에는 늦다(진입 4.08 %, 스트림 100 %). 재척도는 동결 중 S_act 만 바꾸고 동결 수명·qcl 문은 그대로다. 다음 편 후보: 3.0σ 급 계단의 기준선 승격(late2 22.4611 % — cp 추정 오차). 기준선 게이트 36/36 · var_step 1.4862 % · 교정 누수 s100RK 0.0 % · 경계 최대 −0.2597 %p.


## 88. DoIP 차량 식별·엔티티 상태 질의(UDP 0x0001~0x0004 · 0x4001~0x4004) 결함 주입 (차량 SW QA #27)

```bash
python3 experiments/vehicle_sw/doip_identification/doip_id_sim.py --json reports/vehicle-sw-doip27/run.json
python3 experiments/vehicle_sw/doip_identification/gate_doip27.py --from-json reports/vehicle-sw-doip27/run.json \
    --gate-json reports/vehicle-sw-doip27/gate.json --txt reports/vehicle-sw-doip27/gate-run.txt   # 2,250/2,250 PASS
python3 -m pytest tests/unit/test_doip_identification.py -q                                       # 122 passed
```

26편은 TCP 기반 DoIP 라우팅 활성화·KeepAlive 를 다뤘고 차량 식별(0x0001~0x0004)·엔티티 상태 질의(0x4001~0x4004)는 넣지 않았다. 27편은 같은 합성 DoIP 세계의 **UDP 쪽 차량 식별·엔티티 상태 질의**를 다룬다 — 가상 세그먼트 두 벌(기준·결함)에 DoIP 엔티티 3대(게이트웨이 G · 샤시 C · 바디 B)를 두고, 전원 인가 뒤 차량 안내(0x0004) 3회 · 방송/EID 지정/VIN 지정 차량 식별 요청(0x0001~0x0003) · 엔티티 상태(0x4001/0x4002) · 전원 모드 질의(0x4003/0x4004)의 결함 16종 + 의도된 한계 1종을 주입했다(같은 고정 시드 합성 스트림, 실장비 측정 아님).

① **합성 차량 식별자** — VIN 17자(접두어 `KNASY26A0` + 8자리 일련번호) · EID 3개 + 모르는 EID(6바이트 `A1B2C3D4E5xx`) · GID(6바이트 `0102030405xx`)를 시드가 고른다. 같은 차량이므로 VIN·GID 는 3대가 공유하고 EID 만 다르다(다른 VIN·다른 GID 는 +1, 모르는 EID 는 +0x80). 기준 시드 20261250 → VIN `KNASY26A057526311` · EID G `…E557` · C `…E558` · B `…E559` · 모르는 EID `…E5D7` · GID `…0589`.

② **차량 안내(0x0004)** — `POWER_ON` 뒤 각 엔티티가 100 ms 간격으로 3회 안내한다(게이트웨이 FAR 0x10 · ECU FAR 0x00 · sync 0x00). 결함 6종이 첫 안내 슬롯(전원 인가 +100 ms = 800 ms)에서 갈린다: 미송신(G 없음) · 중복(매 회차 2회, 6회) · VIN +1 · 논리 주소 0x0001 · EID 를 샤시 것으로 · FAR 0x00. 안내 결함은 이벤트 3건/시행 · 복구 = 마지막 안내 + 300 ms.

③ **차량 식별 요청** — 0x0001 방송은 READY 인 3대가 모두 답하고, 0x0002 EID 지정은 그 EID 한 대만, 0x0003 VIN 지정은 VIN 이 맞는 3대만 답한다. NOT_READY 엔티티는 침묵한다. 결함 6종: 방송에 샤시 무응답 · 바디 응답 중복 · 응답 GID +1 · EID 필터 무시(C·B 도 응답) · 모르는 EID 에 샤시가 응답 · 다른 VIN 요청에 게이트웨이가 응답(VIN 지정은 2스텝: 맞는 VIN 요청은 정상 통과, 다른 VIN 요청에서 갈림 → 탐지 지연 200 ms).

④ **엔티티 상태·전원 모드** — 0x4001 은 지정 논리 주소의 엔티티가 `nt · sock · data=4096`(게이트웨이 nt=00 sock=4 · ECU nt=01 sock=1)로 답한다. 0x4003 은 현재 전원 모드(0x00 NOT_READY · 0x01 READY)를 돌려준다. 결함 4종: 상태 요청 무응답 · 소켓 4→8 과대 보고 · NOT_READY 인데 READY 로 응답 · 전원 모드 질의 무응답.

⑤ **한계 1종** `udp_multicast_rx_drop_unobservable` — 응답 프레임마다 UDP 수신 버퍼 드롭 표본 4개를 쌓아 시행당 12개(전체 2,400개)를 남기지만 관측 `(전원 모드 3대, 출력)`이 같아 사유 0건이다.

| 갈래 | 무엇을 쟀나 | 실측 (2026-12-27, Linux x86_64 · 4 vCPU · CPython 3.12.16 · 고정 시드 20261250 · 합성 시뮬레이션 · 약 13.7초) |
|---|---|---|
| 정상 3갈래 | 오탐 · 조작 · 체크포인트 | **0/600 (0.0 %, 상한 0.6362 %)** · 조작 26,000 · 체크포인트 136,000 · 안내 61,200 · 0x0004 응답 4,800 |
| 탐지 16종 | 탐지·격리·복구 · 이벤트 | **3,200/3,200 (100.0 %, 하한 99.8801 %)** · 이벤트 5,600 · 안내 결함 6종 3건/시행 · 요청형 10종 1건/시행 |
| 차량 안내 6종 | 첫 탐지 · 복구 | `announcement_missing` 800/1300 · `announcement_duplicate` 2800/3300 · `announcement_wrong_vin` 4800/5300 · `announcement_wrong_la` 6800/7300 · `announcement_wrong_eid` 8800/9300 · `announcement_wrong_far` 10800/11300 |
| 요청형 10종 | 첫 탐지 · 복구 | `vid_req_node_silent` 12800/13100 … `vin_filter_ignored` 22900/23200(지연 200 ms) … `power_mode_request_ignored` 30800/31100 |
| 한계 1종 | 표본 vs 관측 | **0/200 (상한 1.8845 %)** · 표본 2,400(시행당 12) · 관측 변화 0 |
| 대조 | 같은 시드 정상 대조 | **0/3,400 (상한 0.1129 %)** · 시행 다이제스트 200개 모두 다름 |
| 게이트 | `gate_doip27.py` 5그룹 | **2,250/2,250 PASS** · model 191 · normal 35 · scenario 315 · contract 1,692 · replay 17 · 단위 테스트 122개 |

핵심 교훈: ① **차량 안내 결함은 슬롯 수로 드러난다** — 게이트웨이 안내 0회·6회·필드 오류 4종 모두 첫 슬롯 800 ms 에서 갈리고, 안내는 3회를 채우면 멈추므로 복구는 마지막 안내 + 300 ms(1300·3300 ms 등)다. ② **필터는 지정 요청에서만 보인다** — 방송 요청(G·C·B 3대 응답)은 정상이고 0x0002·0x0003 지정 요청에서만 여분 응답(필터 무시)이 드러나며, 0x0003 은 맞는 VIN 요청(3대 응답)을 정상 통과시킨 뒤 다른 VIN 요청에서 갈려 탐지 지연만 200 ms 다. ③ **침묵과 여분 응답은 반대 방향 결함** — 무응답(샤시) · 중복(바디) · 무응답(상태·전원 모드)과 여분 응답(EID·VIN 필터)은 같은 요청 스텝에서 서로 다른 사유로 분류된다. ④ **전원 모드 상태 자체는 같아도 응답이 거짓이면 잡힌다** — `power_mode_always_ready` 는 SET_POWER 로 NOT_READY 인 상태는 기준과 같고 0x4004 응답 코드만 0x01 로 달라 한 스텝에서 갈린다. 한계: 실제 차량·게이트웨이·DoIP 스택이 아닌 합성 시뮬레이션이고, VIN·EID·GID·논리 주소·타이머(100 ms 안내 간격 · 300 ms 래치)는 학습용 단순화다. UDP/IP·멀티캐스트·TCP 연결·TLS·DoIP 헤더 버전 검사·라우팅 활성화(0x0005)·확인(0x11) 2단계 활성화·진단 메시지 라우팅·진단 응답 타임아웃(P2/P2*) 감독은 넣지 않았다. 다음 편 후보: 활성화 확인(0x11) 2단계 활성화, 진단 응답 대기 타임아웃(P2/P2*) 감독, 차량 안내 재전송 간격 감독. 기준선 게이트 2,250/2,250 · 정상 0/600 · 탐지 3,200/3,200 · 한계 0/200 · 대조 0/3,400.

## 89. 후보 열 자기 시간 산포 조용 조건 — 수준 돌출 인정에 φ_time^(m) 추가 · 배경 시간 산포 문턱 q0.95 (무선 FW QA #32)

```bash
python3 experiments/wireless/day32/self_dispersion.py --reps 30000 --only scn --json reports/wireless-day32/part_scn.json
python3 experiments/wireless/day32/self_dispersion.py --reps 30000 --only prof,drift --json reports/wireless-day32/part_prof_drift.json
python3 experiments/wireless/day32/self_dispersion.py --reps 30000 --only burst,ramp --json reports/wireless-day32/part_burst_ramp.json
python3 experiments/wireless/day32/self_dispersion.py --reps 30000 --only sw_a --json reports/wireless-day32/part_sw_a.json
python3 experiments/wireless/day32/self_dispersion.py --reps 30000 --only sw_b --json reports/wireless-day32/part_sw_b.json
# 다섯 조각을 run.json 으로 합친 뒤
python3 experiments/wireless/day32/gate32.py --from-json reports/wireless-day32/run.json \
    --json reports/wireless-day32/gate.json --txt reports/wireless-day32/gate-run.txt   # 35/64칸 · 0/8 GREEN · 계약 25/25
python3 -m pytest tests/unit/test_self_dispersion.py -q                                  # 20 passed
```

31편은 수준 돌출 열의 경계를 고정 OBF 경계로 되돌려 5/8 을 얻었지만, 버스트(G3 2.12 %)에서는 **배경 11열이 조용한데 후보 열 하나만** 수준이 튀어 급성 회귀와 같은 모양이 됐다 — '배경 조용' 조건은 후보 열 **자신**의 시간 산포를 보지 않았다. 32편은 후보 열 자신의 시간 방향 분산비 `φ_time^(m) = X²_m / i` 가 안정(θ = 2 %) 앙상블 지표 셀 q0.95 이하일 때만 수준 돌출을 인정한다(같은 고정 시드 합성 스트림 9개 시나리오 × 30,000회, 실장비 측정 아님).

① **자기 시간 산포 문턱 `log φ_time^(m)`**(셀 분포) — q95 0.13 → 0.53 → 0.65 → 0.73 → 0.83 → 0.84(열람 2..7) · q50 −0.84 → −0.22 · q99 0.98 → 1.27. 급성 회귀(B1)는 실패가 고르게 흩어져 log φ 중앙값이 −0.3~0.0 이지만, 버스트(G3)는 버스트 구간에 몰려 인정 셀의 중앙값이 **1.3~1.4** 다.

② **EB_X_ACDGLRS(추천)** — #31 골격(수준 돌출 열 경계 되돌리기)에 자기 산포 조건을 더하고, 자기 조건이 버스트를 걸러 주는 만큼 배경 시간 산포 문턱을 q0.90 → **q0.95** 로 올렸다. **G1 0.22 · G0 0.00 · G2 1.92 · G3 0.74 · B1 90.32 · B4 73.42 · 오귀인 0.19 · 통합 오탐 0.72 · 검출 42.72 · PPV 98.34 · 정확도 71.00 · savings 3.03 → 5/8**. #31 `EB_X_ACDGLR`(B1 88.55 · B4 71.15 · G3 2.12 · G2 1.79 · 오귀인 0.82 · 절감 3.08) 대비 B1 +1.77 %p · B4 +2.27 %p · **G3 −1.38 %p** · 오귀인 −0.63 %p, 대가는 G2 +0.13 %p· savings −0.05 %p 뿐이다. 자기 조건 없이 배경만 q0.95 로 올린 `EB_X_ACDGLRS_NOOWN` 은 G3 **2.64** 로 빨개진다 — 자기 조건이 완화를 사들인다.

③ **진단(원시 → 배경만 → 자기까지, 스트림 %)** — G3 98.9 → 70.4 → **18.4** · G2 70.8 → 12.8 → 11.7 · B1 100.0 → 99.2 → **97.7** · B4 100.0 → 92.9 → **87.2** · G1 3.3 → 1.0 → 0.8. 열람별 G3 자기까지: 26.0·37.5·41.5 %(배경만) → **0.3·7.4·8.9 %** · B1 83.8(열람 6) · B4 79.5(열람 7).

| 갈래 | 무엇을 쟀나 | 실측 (2026-12-28, Linux x86_64 · 4 vCPU · CPython 3.12.16 · numpy 2.5.4 · 고정 시드 20261223+ · 합성 스트림) |
|---|---|---|
| 자기 산포 문턱 | `log φ_time^(m)` 셀 분포 | q50 −0.84 → −0.22 · **q95 0.13 → 0.53 → 0.65 → 0.73 → 0.83 → 0.84** · q99 0.98 → 1.27 |
| 자기 산포 진단 | 원시 → 배경만 → 자기까지 스트림 % | G3 98.9 → 70.4 → **18.4** · G2 70.8 → 12.8 → 11.7 · B1 100.0 → 99.2 → **97.7** · B4 100.0 → 92.9 → **87.2** · G1 3.3 → 1.0 → 0.8 · B3 100.0 → 70.4 → 35.9 |
| **EB_X_ACDGLRS (추천)** | 차단/검출 · 신뢰도 | G1 0.22 · G2 1.92 · G3 **0.74** · B1 **90.32** · B4 **73.42** · 오귀인 0.19 · 오탐 0.72 · 검출 42.72 · PPV 98.34 · 정확도 71.00 · 절감 3.03 (5/8) |
| 기준 #31 | `EB_X_ACDGLR` | B1 88.55 · B4 71.15 · G3 2.12 · G2 1.79 · 오귀인 0.82 · 오탐 1.03 · 검출 41.57 · 절감 3.08 (5/8) |
| 자기 조건 없음 | `EB_X_ACDGLRS_NOOWN` (배경 q95 만) | G3 **2.64**(실패) · B1 90.64 · B4 74.03 · 오귀인 0.97 → 4/8 |
| 자기 문턱 스윕 | own_q q50→no_own | B1 85.59 → 88.02 → 89.80 → **90.32** → 90.57 → 90.64 · B4 63.55 → 67.55 → 71.69 → **73.42** → 74.01 → 74.03 · G3 인정 스트림 1.7 → 5.3 → 11.3 → **18.4** → 33.0 → 70.4 · G3 차단률 0.65 → 2.64 |
| 배경 시간 산포 문턱 | bg q50→no_bg_time | B1 84.66 → 85.80 → 88.30 → **90.32** → 93.74 → 96.37 · G2 1.63 → 1.67 → 1.77 → **1.92** → 2.26 → 4.41(실패) · S30 2.06 불변 |
| 배경 수준 문턱 | bg 0.75 → no_bg | G2 1.59 → **1.92** → 3.33(첫 실패) → 5.08 → 6.19 · no_bg S30 8.93 · B1/B4 90.32/73.42 불변 |
| 수준 돌출 문턱 | level_q q90→q999 | 8기준 다섯 점 동일(B1 90.32 · B4 73.42 · G2 1.92 · G3 0.74) · 인정 스트림 G3 만 34.75 → 9.95 |
| 모드 | guard · reset · no gate | B1/B4 guard 85.15/62.87 < reset **90.32/73.42** · 배경 조건 없음 G2 **28.90** · G3 **21.17** · S30 16.14 · B1 96.37 · B4 80.47 |
| 스윕 | σ · λ · 램프 | σ0.30 **2.06**(ACDGLR·ACDGC 동일) · σ0.45 2.94(세 규칙 동일 — #30 골격 몫) · σ0.60 3.14 · λ0.30 **2.69**(ACDGLR 2.77) · 램프 6 % 25.54(24.09) · 8 % **73.54**(71.43) · 12 % 96.47 |
| 게이트 | `gate32.py` 8규칙 × 8기준 + 계약 25개 | **35/64칸 · 0/8 GREEN** (i.i.d. 18/24 · 비정상 17/40) · 5/8 규칙 다섯(EB_X_DS · EB_X_AC · EB_X_ACDGC · EB_X_ACDGLR · EB_X_ACDGLRS) · 계약 **25/25 GREEN** · 단위 테스트 20개 |

핵심 교훈: ① **배경이 조용한 것과 후보 열이 고른 것은 다르다** — 버스트는 후보 열 하나에만 시간적으로 몰리므로 배경 11열은 조용하다. 후보 열 자신의 시간 분산비 φ_time^(m) q0.95 조건 하나가 G3 인정 스트림을 70.4 → 18.4 % 로 줄이고 G3 차단률을 2.12 → 0.74 % 로 낮춘다. ② **자기 조건이 배경 문턱 완화를 산다** — 그 여유로 배경 시간 산포 문턱을 q0.90 → q0.95 로 올려 B1 88.55 → 90.32 % · B4 71.15 → 73.42 % 를 되찾는다. 자기 조건 없이 배경만 올리면 G3 2.64 % 로 빨개진다. ③ **수준 돌출 문턱은 여전히 inert** — q0.90~q0.999 다섯 점에서 8기준이 같고 인정 스트림만 줄어든다. ④ **σ0.45(2.94 %)와 S30(2.06 %)은 #30 골격의 몫** — ACDGC·ACDGLR·ACDGLRS 세 규칙이 똑같다. 한계: 세 빨간 칸(miss 급성 9.68 % · miss 점진 26.58 % · savings 3.03 %)은 남고 5/8 이다. 다음 편 후보: B1·B4 를 막는 것은 이제 배경 교차 산포 조건(θ = 2 % 앙상블에서 맞춘 q0.95) — 배경 비율에 상대적인 적응 문턱이나 이른 열람의 열람 인식 문턱. 기준선 게이트 35/64 · 0/8 GREEN · 5/8 규칙 5개 · 계약 25/25.


## 90. 큰 계단 기준선 승격 — 3.0σ 급 두 번째 계단은 계단 전 기준선에 붙들지 않고 계단 뒤로 올린다 · late2 22.4611 → 0.15 % · 되돌림 비용 (로봇 QA #35)

```bash
python3 experiments/physical_ai/day35/step_promote.py --json reports/physical-ai-day35/parts/p_cal.json --only cal
python3 experiments/physical_ai/day35/step_promote.py --json reports/physical-ai-day35/parts/p_str1.json --only "str:1.0,1.5"
python3 experiments/physical_ai/day35/step_promote.py --json reports/physical-ai-day35/parts/p_str2.json --only "str:2.0,3.0"
python3 experiments/physical_ai/day35/step_promote.py --json reports/physical-ai-day35/parts/p_bnd3_1.json --only "bnd3:300,400,500"
python3 experiments/physical_ai/day35/step_promote.py --json reports/physical-ai-day35/parts/p_bnd2.json --only bnd2
python3 experiments/physical_ai/day35/step_promote.py --json reports/physical-ai-day35/parts/p_rev.json --only rev
python3 experiments/physical_ai/day35/step_promote.py --json reports/physical-ai-day35/parts/p_loop1.json --only "loop:0,1,2,3"
python3 experiments/physical_ai/day35/step_promote.py --json reports/physical-ai-day35/parts/p_varf.json --only varf
# 조각 12개를 run.json 으로 합친 뒤
python3 experiments/physical_ai/day35/gate35.py --json reports/physical-ai-day35/run.json \
    --out reports/physical-ai-day35/gate.json --txt reports/physical-ai-day35/gate-run.txt   # 48/48 GREEN
python3 -m pytest tests/unit/test_step_promote.py -q                                     # 14 passed
```

34편(S100RK_F1200)은 동결 중 분산 재척도로 var_step 알람을 4.5554 → 1.4862 % 로 걷어 냈지만, **3.0σ 급 두 번째 계단**(gap 700)에서는 늦은 알람(late2, 계단 뒤 300~600틱)이 **22.4611 %** 로 남았다(2.0σ 는 4.6833 %). 원인은 조기 창 앞 가드의 재동결 창 [cp−W, cp) 이 **계단 앞** 수준에 기준선을 다시 잡기 때문이다 — 계단 뒤 수준은 계단 전 기준선 위 +3σ 라 Hotelling d² = 3² × (R⁻¹)₀₀ = 12.45 로 알람 문턱 THR 24.1625 바로 아래에 붙어, 동결 수명 1,200틱 내내 22 %/틱 알람이 이어진다. 35편은 **계단 크기를 재어 큰 계단이면 기준선을 계단 뒤로 승격**하면 어떻게 되는지 잰다(같은 고정 시드 합성 스트림 · 실기 측정 아님).

① **승격 규칙 세 갈래** — 조기 재동결(hitp) 뒤 계단 뒤 관측이 P_SAFE(25)틱 쌓이면 Δ = 평균[cp, t) − m_act(계단 전 창) · Q = Δᵀ inv_act Δ 를 재고 Q ≥ Q_TH(8.0) 이면 m_act += Δ 로 **승격**하고 동결을 푼다(못 넘으면 동결 유지 · 다음 체크에 다시 잰다). `P`=문턱 · `PA`=항상(Q 0) · `PJ`=대기 없이 회귀 추정 jump 를 즉시 더한다. **경계 블록 비움**: cp 는 블록 경계 추정이라 ±1블록(10틱) 오차가 있어, 기준선 창은 [cp−10−W, cp−10), 계단 뒤 창은 [cp+10, t) 로 한 블록을 비운다 — cp 가 계단을 지나쳐 잡으면 창 끝이 계단 뒤 틱을 먹어 S₀₀ 이 0.908 → 1.464 로 부풀고 Q 가 12.45 → 7.7 로 떨어지기 때문이다(스트림 15 실측). 34편 정책(S100RK 등)은 `run_policy34` 위임이다.

② **계단 크기 교정(200스트림 × 5세기 × 4관측 = 4,000점검)** — Q(25틱): 0σ q50 0.46 · max 2.05 · 문턱 6/8/10/12 통과 0.0 % · 1.0σ q50 1.9 · max 4.67 · 1.5σ q50 3.61 · pass8 0.0 % · 2.0σ q50 6.08 · q95 8.88 · **pass8 10.5 %** · pass10 3.0 % · **3.0σ q05 9.47 · q50 13.52 · pass8 99.0 % · pass10 92.5 % · pass12 69.0 %**. 관측 200틱이면 2.0σ pass8 2.0 % · pass10 0.0 % · 3.0σ q50 12.98 · pass8 100.0 %. **회귀 jump 는 창에 첫 계단(2σ)이 남으면 편향된다** — 3.0σ jump0 중앙 2.433(1.468~3.135) · 2.0σ 1.755 · q_jump 8.15 < q_post 10.12. cp−t2 는 q50 −3 · q95 +4 · 최대 +5 (한 블록 안).

③ **세기(gap 700 × 10정책)** — 3.0σ: S100RK 7.4210 / late2 22.4611 → **P 1.7957 / 0.15(promo 1.0 · 60/60 · q 중앙 13.17 · q 최소 9.23 · 지연 40틱 · 동결 41.65 → 23.98 % · 동결 알람 17.4773 → 6.9226 %)**. PA·Q6 = P(3.0σ 에서는 문턱이 안 걸린다) · PJ 1.8203 / 0.2167(q 9.65) · P50 1.9214 / 0.1222 · P100 2.1866 / 0.1611 · P200 2.7373 / 0.1056(늦게 승격할수록 알람↑) · Q10 promo 1.0(q 최소 10.12 · 재검사 1.18) 1.8105 / 0.1611 · Q12 promo 0.88 2.2877 / 1.8389. **2.0σ**: S100RK 2.9435 / 4.6833 · P promo 0.13(문턱 꼬리) 2.85 / 4.2278 · PA 1.8098 / 0.1056 · Q6 promo 0.72 2.0493 / 1.1111 · Q10 promo 0.02 3.0116 / 4.9667. **1.5σ**: P promo 0.0(거절 49.0회/시행) 2.0725 / 1.7167 · PA 1.663 / 0.1333. **1.0σ**: P 3.0736 = S100RK 3.0725 · PA promo 0.38 3.0127. 40행 전부 detect2 200틱 100.0 % · gap 알람 0.0 %.

④ **큰 계단 경계(3.0σ × gap 300~1,500 × 7정책)** — gap 300~1,100 아홉 곳 모두 P < S100RK(9/9 · P 평균 1.9011 vs 5.8605→6.0884 · late2 평균 1.079). gap 300: 4.4717 → 1.9453(late2 12.5222 → 2.8444) · gap 400 3.5210 → 1.9670(late2 6.6278 → 2.9667) · gap 700 7.4210 → 1.7957 · gap 800 8.1859 → 1.6351 · gap 1,100 8.2736 → 1.9888. gap 1,200 promo 0.88 · 2.5149 / 1.9333(8.3529 / 25.1889). **남은 한계 — gap 1,300~1,500 은 promo 0**(수명 만료 재동결 직후 100틱 안에 오는 계단은 조기 가드 마진 100에 걸린다) → P = S100RK 그대로(gap 1,300 8.1308 / 25.7667). 평균 알람(gap 300~1,100): P25 1.9011 · P50 1.8723 · P100 2.1087 · P200 2.6268 · PA 1.9159 · PJ 2.3777.

⑤ **작은 계단 경계(2.0σ × gap 7곳 × 2정책)** — S100RK 는 34편과 같은 값(gap 300 3.5333 · 500 5.8957 · 700 2.9435 · 900 2.7674 · 1100 2.9058 · 1300 2.5768 · 1500 2.6072). P 는 2.0σ 에서 거의 그대로(알람 차 −0.1207 ~ 0.0000 %p · 승격률 0.0~0.13 · gap 1,300·1,500 승격 0 이라 동일).

⑥ **되돌림(새 시나리오 — 두 번째 계단이 800틱 뒤 원래대로 · gap 700)** — 3.0σ: S100RK 총 6.9844 · late2 21.9944 · **되돌림 뒤 5.9607** → P 총 **6.5105(−6.8 %)** · late2 0.2 · **되돌림 뒤 15.7575(2.64배)** · 재무장 73.3 → 20.0 % · PA = P. PJ 총 4.5750 · 되돌림 뒤 9.4267(회귀 jump 가 0.57σ 덜 올려 반대 계단이 약하다) · P50 7.8377 · P100 8.829 · P200 9.4525(승격이 늦을수록 되돌림이 길게 물린다). 2.0σ: S100RK 2.5337 · 되돌림 뒤 0.2912 · P promo 0.17 2.7232 · 1.2467 · **PA promo 1.15 2.8862 · 되돌림 뒤 4.1131** · PJ 3.1728.

⑦ **폐루프 8시나리오 × 7정책 · 동결 중 분산 3시나리오 × 7정책** — null 0.1355 · drift_002 0.2395 · drift_004 0.9442 · var_drift 0.2797 · step 1.3264 · drift_step 1.3391 · step_two 2.5489 는 7정책 모두 같다(승격 0). step_clear 만 승격 0.02(60스트림 중 1): 1.0895 → P 1.0884 · PA 1.0862 · 되돌림 뒤 0.2345 → 0.2646. var_step 1.4862 · var_step_3 5.2366 그대로(승격 0) · var_step_g700: S100RK 1.9225 → P 1.9848(promo 0 · 경계 블록 비움 몫 +0.0623) · PA promo 1.0 1.4714(late2 2.3056 → 0.7278) · PJ 1.458.

| 갈래 | 무엇을 쟀나 | 실측 (2026-12-28, Linux x86_64 · 4 vCPU · CPython 3.12.16 · numpy 2.5.4 · 고정 시드 291001+ · 합성 스트림 · 조각 782.84 s) |
|---|---|---|
| 계단 크기 Q | 200스트림 × 5세기 × 4관측 | 0σ max 2.05 · 1.0σ q50 1.9 · 1.5σ q50 3.61(pass8 0.0) · **2.0σ q50 6.08(pass8 10.5)** · **3.0σ q50 13.52(pass8 99.0 · pass10 92.5)** · n=200: 2.0σ pass8 2.0 · 3.0σ q50 12.98(pass8 100.0) |
| 회귀 jump 편향 | gap 700 · 첫 2σ + 둘째 | 3.0σ jump0 중앙 2.433 · q_jump 8.15 < q_post 10.12 · 2.0σ jump0 1.755 · cp−t2 q50 −3 · q95 +4 |
| **세기 3.0σ** | gap 700 · 10정책 | S100RK 7.4210 / **22.4611** → **P 1.7957 / 0.15**(promo 1.0 · q 9.23~13.17 · 지연 40틱) · PA·Q6 = P · PJ 1.8203 / 0.2167 · P50 1.9214 · P100 2.1866 · P200 2.7373 · Q10 1.8105(promo 1.0) · Q12 2.2877(promo 0.88) |
| 세기 2.0σ | gap 700 | S100RK 2.9435 / 4.6833 · P promo 0.13 · 2.85 / 4.2278 · PA 1.8098 / 0.1056 · Q6 promo 0.72 2.0493 · Q10 promo 0.02 3.0116 |
| 세기 1.5σ · 1.0σ | gap 700 | 1.5σ P promo 0.0 2.0725(PA 1.663) · 1.0σ P 3.0736 = S100RK 3.0725(PA promo 0.38 3.0127) |
| **큰 계단 경계** | 3.0σ × gap 300~1,100 | 9/9 P < S100RK · 평균 알람 6.0884 → **1.9011** · late2 평균 1.079 · gap 700 1.7957 / 0.15 · gap 800 8.1859 → 1.6351 |
| 끝 경계 | gap 1,200 · 1,300~1,500 | gap 1,200 promo 0.88 · 2.5149 / 1.9333 · gap 1,300~1,500 **promo 0** = S100RK(gap 1,300 8.1308 / 25.7667) |
| 작은 계단 경계 | 2.0σ × gap 7곳 | S100RK = 34편(gap 300 3.5333 · 700 2.9435 · 1500 2.6072) · P 차 −0.1207 ~ 0.0000 %p · 승격 0.0~0.13 |
| **되돌림 3.0σ** | 800틱 뒤 원래대로 | S100RK 총 6.9844 · late2 21.9944 · **되돌림 뒤 5.9607** → P 총 6.5105(−6.8 %) · late2 0.2 · **되돌림 뒤 15.7575** · PJ 총 4.5750 · P50 7.8377 · P200 9.4525 |
| 되돌림 2.0σ | 800틱 뒤 원래대로 | S100RK 2.5337 / 뒤 0.2912 · P 2.7232 / 1.2467(promo 0.17) · **PA 2.8862 / 4.1131**(promo 1.15) |
| 폐루프 | 8시나리오 × 7정책 | 7시나리오 S100RK 와 같음(승격 0) · step_clear 1.0895 → 1.0884(승격 0.02) |
| 동결 중 분산 | 3시나리오 × 7정책 | var_step 1.4862 · var_step_3 5.2366 그대로 · var_step_g700 P 1.9848(promo 0) · PA 1.4714(promo 1.0 · late2 0.7278) |
| 게이트 | `gate35.py` 8섹션 | **48/48 GREEN** · 단위 테스트 14개 |

핵심 교훈: ① **큰 계단은 동결 대신 승격한다** — 조기 재동결 뒤 계단 뒤 관측으로 Δ 를 재어 Q = Δᵀ S⁻¹ Δ ≥ 8 이면 기준선을 계단 뒤로 올리면, 3.0σ 두 번째 계단의 late2 가 22.4611 → 0.15 %(−99.3 %) · 알람 7.4210 → 1.7957 %(−75.8 %) · 동결 41.65 → 23.98 % · 검출2 100 % 그대로다. ② **문턱 8 은 2.0σ 와 3.0σ 를 가른다** — 계단 크기 Q 는 2.0σ q50 6.08 · 3.0σ q50 13.52, 1.5σ 이하는 max 7.03 이다. 2.0σ 는 13 % 만 문턱을 넘어(분포 꼬리) 살짝 승격된다. ③ **cp 추정 오차가 창을 오염시킨다** — cp 는 블록 경계라 ±1블록 오차가 있고, cp 가 계단을 지나쳐 잡으면 창 끝이 계단 뒤 틱을 먹어 S₀₀ 0.908 → 1.464 · Q 12.45 → 7.7 로 떨어진다. 경계 한 블록(10틱)을 비워 [cp−10−W, cp−10) 로 잡으면 60/60 승격(q 최소 9.23)이다. ④ **되돌림이 승격의 값이다** — 큰 계단이 800틱 뒤 돌아오면 승격된 기준선이 반대 계단이 되어 되돌림 뒤 알람이 5.9607 → 15.7575 %(2.64배) 늘고, 총 알람은 6.9844 → 6.5105 %(−6.8 %) 로 거의 상쇄된다. 늦게 승격할수록(P50~P200) 되돌림 비용이 더 커진다(7.8377 ~ 9.4525). ⑤ **회귀 jump 는 첫 계단에 편향된다** — 창에 첫 계단(+2σ)이 남아 jump0 중앙 2.433(참 3.0) 이라 PJ 는 0.57σ 를 덜 올려 되돌림에는 유리하고(4.5750) 승격 알람은 조금 높다(1.8203). 한계: gap 1,300~1,500(수명 만료 재동결 직후 100틱 안의 계단)은 조기 가드 마진 100에 걸려 승격 자체가 없다(late2 25.7667 그대로) · 되돌림 스트림에서 승격의 이득이 거의 상쇄된다 · 2.0σ 꼬리 13 % 가 승격된다(문턱 10 이면 2 %). 다음 편 후보: gap 1,300~1,500 조기 가드 마진 완화 또는 3.0σ 되돌림의 반대 계단을 먼저 재는 되돌림 인식, 또는 문턱을 창 길이에 맞춰 재검사하는 적응 문턱. 기준선 게이트 48/48 · 3.0σ late2 0.15 % · 알람 1.7957 % · 승격 60/60 · 되돌림 뒤 15.7575 %.

## 91. DoIP 진단 라우팅·UDS P2/P2* 응답 타임아웃 감독 결함 주입 (차량 SW QA #28)

```bash
python3 experiments/vehicle_sw/doip_diag_p2/doip_p2_sim.py --json reports/vehicle-sw-doip28/run.json
python3 experiments/vehicle_sw/doip_diag_p2/gate_doip28.py --from-json reports/vehicle-sw-doip28/run.json \
    --gate-json reports/vehicle-sw-doip28/gate.json --txt reports/vehicle-sw-doip28/gate-run.txt   # 4,246/4,246 PASS
python3 -m pytest tests/unit/test_doip_diag_p2.py -q                                              # 138 passed
```

27편은 UDP 차량 식별·엔티티 상태 질의를 다뤘고 라우팅 활성화·진단 메시지·UDS 응답 타이머는 넣지 않았다. 28편은 같은 합성 DoIP 세계의 **진단 경로**를 다룬다 — 라우팅 활성화(0x0005/0x0006 · 0x11 2단계 활성화 · T_RA 300 ms), 진단 메시지(0x8001 · 0x8002 ACK 100 ms · 0x8003 NACK), UDS 응답 타이머(P2 200 ms · P2* 1,500 ms · NRC 0x78 상한 5회). 가상 세그먼트 두 벌(기준·결함)에 진단기 T(0x0E80)·게이트웨이 G(0xE000)·대상 ECU 3대(ECM 0x0100·TCU 0x0200·BCM 0x0300)를 두고, 결함 16종 + 의도된 한계 1종을 17구간 × 36스텝(100 ms 격자 · 61,200 ms · 결함 창 [700, 2900) ms)으로 주입했다(고정 시드 20261251 합성 스트림, 실장비 측정 아님).

① **합성 식별자** — DID 풀 4택(F187·F189·F18C·F190) · 2바이트 값 · 루틴 ID 풀 3택(0202·0203·FF00) · 2바이트 결과를 시드가 고른다. 기준 시드 → DID `F189` · 값 `5307` · 루틴 `FF00` · 결과 `01C2`(응답 `62F1895307` · `7101FF0001C2`). 대표 추적 시드 `10286304461006761716` → DID `F190` · 값 `35B5` · 루틴 `0202` · 결과 `0F44`.

② **라우팅 활성화 4종** — 0x0005 에 G 가 100 ms 뒤 0x0006 을 돌려준다(타입 0x00 → 코드 0x10 · 타입 0xE0 → 0x11 확인 필요 → T 의 확인 0x0005 에 0x10). 결함: 게이트웨이 무응답(T_RA 300 ms 타임아웃 `TMO RA`) · 응답 코드 0x06(`V RA_CODE`) · Tester LA 0x0E81(`V RA_TLA`) · 확인 뒤에도 0x11 반복(`RA_ABORT reason=confirm_loop`). 첫 탐지 지연 100 ms 3종 · 확인 반복만 300 ms(1단계 0x11 은 정상 통과, 확인 응답에서 갈림).

③ **진단 메시지 라우팅 6종** — 활성 라우트가 있으면 G 가 ACK(0x8002 코드 0x00)와 ECU 전달(`FWD G>ECM`)을 내고 ECU 가 P2 경계(요청 +200 ms)에 긍정 응답(`62…`)을 보낸다. 라우트 없음은 NACK 0x02 · 모르는 대상은 NACK 0x03. 결함: ACK 누락(`V ACK_TMO`, T_ACK 100 ms) · ACK 코드 0x10(`V ACK_CODE`) · 유효 대상에 NACK 0x03 · 다른 ECU 로 전달(TCU 응답 → `V RESP_SRC`) · 응답 출처 BCM · 응답을 Tester 0x0E81 로 라우팅(도착 안 함 → P2 타임아웃). ACK 2종은 어긋남이 1스텝뿐이라 시행당 이벤트 1건, 나머지는 어긋남이 리셋(스텝 29)까지 이어져 20~21건이다.

④ **P2/P2* 타이머 6종** — 요청 뒤 P2 200 ms 안에 첫 응답(긍정·부정·0x78)이 와야 하고, 0x31 루틴 요청의 정상 흐름은 `7F3178`(요청 +200 ms) → `7101…`(+500 ms) → `DONE OK sid=71` 다. 결함: 응답 없음(`TMO P2` 200 ms) · 요청 +300 ms 늦은 응답(P2 타임아웃 뒤 `ORPHAN RX`) · SID 0x63(`V RESP_SID got=63 want=62`) · 0x78 뒤 최종 응답 없음(`TMO P2STAR` 1,500 ms) · 0x78 뒤 P2* +100 ms 최종 응답(타임아웃 뒤 `ORPHAN RX`) · 0x78 6회(`V PEND_OVER cnt=6` → 중단, 최종 응답은 `ORPHAN RX`). P2* 타임아웃 사건은 요청 +2,400 ms 에 난다.

⑤ **한계 1종** `ecu_queue_depth_unobservable` — 전달(`FWD`)마다 내부 진단 큐 깊이 표본 4개를 쌓아 시행당 4개(전체 800개)를 남기지만 관측이 기준과 같아 사유 0건이다.

| 갈래 | 무엇을 쟀나 | 실측 (2026-12-29, Linux x86_64 · 4 vCPU · CPython 3.12.16 · 고정 시드 20261251 · 합성 시뮬레이션 · 약 7.3초) |
|---|---|---|
| 정상 3갈래 | 오탐 · 조작 · 체크포인트 | **0/600 (0.0 %, 상한 0.6362 %)** · 조작 26,000 · 체크포인트 244,800 · 0x0006 7,200 · ACK 5,200 · 0x78 1,200 · 활성 6,800 |
| 탐지 16종 | 탐지·격리·복구 · 이벤트 | **3,200/3,200 (100.0 %, 하한 99.8801 %)** · 격리 3,200 · 복구 3,200 · 이벤트 55,800 · 시행당 1~21건(ACK 2종 1건) |
| 라우팅 활성화 4종 | 첫 탐지 · 복구(ms) | `ra_gateway_silent` 800/3100 · `ra_wrong_response_code` 4400/6700 · `ra_wrong_tester_la` 8000/10300 · `ra_confirmation_loop` 11800/13900 |
| ACK·ROUTE 6종 | 첫 탐지 · 복구(ms) | `ack_missing` 15200/15500 · `ack_wrong_code` 18800/19100 · `nack_for_valid_target` 22400/24700 · `forward_wrong_target` 26000/28300 · `response_wrong_source` 29700/31900 · `response_misrouted_tester` 33300/35500 |
| P2·P2* 6종 | 첫 탐지 · 복구(ms) | `response_missing` 36900/39100 · `response_after_p2` 40500/42700 · `response_wrong_sid` 44100/46300 · `pending_no_final` 48000/49900 · `pending_final_after_p2star` 51600/53500 · `pending_exceeds_max` 55000/57100 |
| 한계 1종 | 표본 vs 관측 | **0/200 (상한 1.8845 %)** · 표본 800(시행당 4) · 관측 변화 0 |
| 대조 | 같은 시드 정상 대조 | **0/3,400 (상한 0.1129 %)** · 시행 다이제스트 200개 모두 다름(시나리오 17종 서로 다른 다이제스트) |
| 게이트 | `gate_doip28.py` 5그룹 | **4,246/4,246 PASS** · model 205 · normal 195 · scenario 1,904 · contract 1,923 · replay 19 · 단위 테스트 138개 |

핵심 교훈: ① **타이머는 단계마다 따로 잰다** — P2 200 ms(첫 응답)와 P2* 1,500 ms(0x78 뒤 다음 응답)를 나눠 두면, 응답 없음(P2 타임아웃)과 0x78 뒤 무응답(P2* 타임아웃)이 다른 사유·다른 시각(200 ms vs 1,500 ms)으로 갈린다. 정상 긍정 응답이 P2 경계(요청 +200 ms)에 딱 닿아도 경계 포함으로 통과한다. ② **첫 어긋남과 진단기 타임아웃은 다르다** — `pending_no_final`·`pending_final_after_p2star` 는 기준 편이 최종 응답을 내는 1,200 ms(요청 +500 ms)에 락스텝 대조로 갈리지만, 진단기 P2* 타임아웃 사건(`TMO P2STAR`)은 2,400 ms 에 난다. 탐지 지연 500 ms 는 이 차이다. ③ **라우팅 결함은 1단계 정상 통과 뒤에 드러난다** — 2단계 활성화(0xE0)는 1단계 0x11 을 기준과 똑같이 받으므로, 확인 0x0005 뒤 응답에서 갈리고 탐지가 100 ms 가 아니라 300 ms 다. ④ **ACK 는 응답 성공과 별개다** — ACK 가 없거나 코드가 틀려도 ECU 응답이 P2 안에 도착하면 진단기는 요청을 완료한다(`ack_missing`·`ack_wrong_code` 는 `DONE OK` 로 끝나고 어긋남은 1스텝). ACK 스텝을 감독하지 않으면 이 결함 2종은 관측에서 사라진다. ⑤ **0x78 상한은 진단기 정책** — 6회째 `V PEND_OVER` 로 끊으면 ECU 최종 응답(요청 +1,000 ms)은 `ORPHAN RX` 가 된다. 한계: 실제 차량·게이트웨이·DoIP/UDS 스택이 아닌 합성 시뮬레이션이고, 타이머(P2 200 ms·P2* 1,500 ms·T_RA 300 ms·T_ACK 100 ms·T_CONFIRM 500 ms)와 0x78 상한 5회는 학습용 단순화다. TCP 연결·TLS·Alive Check(0x0007/0x0008)·S3 세션 유지·보안 접근(0x27)·페이로드 분할은 넣지 않았다. 다음 편 후보: Alive Check(0x0007/0x0008) keep-alive 감독, TesterPresent(S3) 병행 중 요청, 0x78 재전송 주기(진단기 문턱 대비 %) 감독. 기준선 게이트 4,246/4,246 · 정상 0/600 · 탐지 3,200/3,200 · 한계 0/200 · 대조 0/3,400.


## 92. 배경 비율에 맞춘 적응 문턱 — 배경 비율 격자(0.5·1.0·1.5·2.0 %)에서 고른 문턱 · EB_X_ACDGLRS_AR 6/8 · miss 급성 9.68 → 4.85 % (무선 FW QA #33)

```bash
python3 experiments/wireless/day33/bg_rate_adaptive.py --reps 30000 --only scn --json reports/wireless-day33/part_scn.json
python3 experiments/wireless/day33/bg_rate_adaptive.py --reps 30000 --only prof --json reports/wireless-day33/part_prof.json
python3 experiments/wireless/day33/bg_rate_adaptive.py --reps 30000 --only drift --json reports/wireless-day33/part_drift.json
python3 experiments/wireless/day33/bg_rate_adaptive.py --reps 30000 --only burst,ramp --json reports/wireless-day33/part_burst_ramp.json
python3 experiments/wireless/day33/bg_rate_adaptive.py --reps 30000 --only sw_a --json reports/wireless-day33/part_sw_a.json
python3 experiments/wireless/day33/bg_rate_adaptive.py --reps 30000 --only sw_b --json reports/wireless-day33/part_sw_b.json
python3 experiments/wireless/day33/bg_rate_adaptive.py --reps 30000 --only sw_c --json reports/wireless-day33/part_sw_c.json
# 일곱 조각을 run.json 으로 합친 뒤
python3 experiments/wireless/day33/gate33.py --from-json reports/wireless-day33/run.json \
    --json reports/wireless-day33/gate.json --txt reports/wireless-day33/gate-run.txt   # 41/72칸 · 0/9 GREEN · 계약 28/28
python3 -m pytest tests/unit/test_bg_rate_adaptive.py -q                                  # 22 passed
```

32편은 수준 돌출 인정에 후보 열 자기 시간 산포 조용 조건을 더해 `EB_X_ACDGLRS` 로 B1 90.32 % · B4 73.42 % · G3 0.74 % 를 얻고 5/8 에 머물렀다. 남은 병목은 문턱 셋(수준 돌출 z · 배경 시간 산포 yt/yc · 자기 시간 산포 own)을 모두 **안정 θ = 2 % 앙상블에서만** 맞췄다는 것이었다 — 급성(B1·B2)·점진(B4) 회귀의 배경 11열은 **0.5 %** 이고, 이산 계수에서 피어슨 분산비의 영 분포는 배경 비율에 따라 달라진다. 33편은 배경 비율 격자 **{0.5, 1.0, 1.5, 2.0} %**(= 0.25θ…θ)마다 안정 i.i.d. 앙상블을 따로 만들어(각 8,000 스트림 · 시드 20261290) 열람별 문턱표 네 벌을 만들고, 스트림마다 관측 배경 비율(나머지 11열 중앙값 K/n · `bg_rate`)을 로그 눈금 최근접 격자로 반올림해 그 비율의 문턱을 쓴다(같은 고정 시드 합성 스트림 9개 시나리오 × 30,000회, 실장비 측정 아님).

① **격자 문턱은 비율 따라 움직인다** — 열람 6 `log yc` q0.95 가 0.5 % **−0.40** vs 2.0 % **−0.99**(0.59 차) · 열람 7 −0.86 vs −1.07. 반대로 `log yt` q0.95 열람 6 은 0.5 % 0.14 < 2.0 % 0.28(저비율에서 더 조임), 자기 산포 `log φ_time` q0.95 열람 7 은 0.5 % 1.03 > 2.0 % 0.82. 수준 돌출 z q99 는 열람 2 에서 0.5 % 3.62 vs 2.0 % 5.06 이지만 적응 범위에 넣어도 결과가 같다(inert). θ = 2 % 에서 맞춘 `yc` q0.95 가 0.5 % 배경의 B1·B4 를 열람 6~7 에서 막고 있었다.

② **EB_X_ACDGLRS_AR(추천 · 6/8 — 시리즈 첫 6/8)** — #32 골격에서 배경 시간 산포 문턱을 적응 격자 **q0.99**, 자기 산포 문턱을 적응 격자 **q0.95**(로그 최근접 · 배경 수준 1.0 % · 수준 돌출 q99 유지)로 고른다. **G1 0.22 · G0 0.00 · G2 2.39 · G3 0.94 · B1 95.15(miss 4.85 ✓) · B4 79.78(miss 20.22) · 오귀인 0.23 · 통합 오탐 0.89 · 검출 47.17 · PPV 98.15 · 정확도 73.14 · savings 3.54 → 6/8**. #32 `EB_X_ACDGLRS`(B1 90.32 · B4 73.42 · G2 1.92 · G3 0.74 · 오귀인 0.19 · 절감 3.03 · 5/8) 대비 **B1 +4.83 %p**(미탐 9.68 → 4.85 % — 5 % 문턱 아래로 처음) · **B4 +6.35 %p** · savings +0.51 %p, 대가는 G2 +0.47 %p(2.39 — 한계 2.5 % 와의 여유 **0.11 %p**로 가장 얇은 칸) · G3 +0.20 %p 뿐이다.

③ **진단** — 인정 스트림(기준 #32 → 적응) B1 97.69 → **98.78** (열람 6 83.8 → 94.5 · 열람 7 83.5 → 96.0) · B4 87.17 → **96.71** (열람 7 79.5 → 95.3) · B2 88.26 → 93.44 · G2 11.67 → 14.94 · **G3 18.37 → 14.58(버스트 인정 감소)** · G0 7.19 → 7.63. 열람 7 격자 버킷: B1·B4·B2 0.5 % **97.6 %**(중앙 배경 0.52 %) · G2 0.6/38.4/53.0/8.0 %(중앙 1.31 %) · G1 2.0 % 87.9 %(중앙 1.96 %).

④ **이른 열람 완화는 탐지에 inert** — 열람 2~3 에서만 수준 돌출 q99 → q95/q90 으로 낮추는 변형(E95·E90)은 #32 와 B1 90.32 · B4 73.42 · G2 1.92 · G3 0.74 가 **소수 둘째 자리까지 같다**. 고정 OBF 경계 `_HI_FIXED`(열람 2~4 = 16·20·21)는 5 % 회귀 열이 열람 2~4 에 닿을 수 있는 값이 아니다(n=40 기대 2). 인정만 G2 11.66 → 17.61 → 23.33 % · G3 18.36 → 21.85 → 28.79 % 로 부풀린다 → 채택하지 않는다.

| 갈래 | 무엇을 쟀나 | 실측 (2026-12-29, Linux x86_64 · 4 vCPU · CPython 3.12.16 · numpy 2.5.4 · 고정 시드 20261223+ · 합성 스트림) |
|---|---|---|
| 격자 문턱 | 비율별 영 분포 (열람 6) | `yc` q0.95 **−0.40**(0.5 %)/−0.81/0.97→−0.97/−0.99(2.0 %) · `yt` q0.95 0.14 → 0.28 · `own` q0.95 열람 7 1.03 → 0.82 · `lv` q99 열람 2 3.62 → 5.06 |
| **EB_X_ACDGLRS_AR (추천)** | 차단/검출 · 신뢰도 | G1 0.22 · G0 0.00 · G2 **2.39** · G3 0.94 · B1 **95.15**(miss 4.85) · B4 **79.78** · 오귀인 0.23 · 오탐 0.89 · 검출 47.17 · 정확도 73.14 · PPV 98.15 · 절감 3.54 → **6/8** |
| 기준 #32 | `EB_X_ACDGLRS` | B1 90.32 · B4 73.42 · G2 1.92 · G3 0.74 · 오귀인 0.19 · 오탐 0.72 · 검출 42.72 · 절감 3.03 → 5/8 |
| 적응 범위 스윕 | none → bg → own → bg+own → all | 90.32/73.42 → 91.54/75.08 → 90.42/73.90 → **91.68/75.63** → 91.68/75.63(수준 z 적응 inert) · S30 2.06 |
| 격자 선택 스윕 | nearest_log · ceil · floor | 91.68/75.63 · 91.40/75.14 · 91.68/75.63 (B1/B4) |
| 자기 산포 문턱 스윕 | own_q q50→none (적응 q0.99) | B1 83.76 → 90.12 → 94.73 → **95.15** → 95.38 → 95.41(G3 3.55 실패) · G3 인정 0.20 → 64.50 |
| 배경 시간 산포 문턱 스윕 | bg_q q50→none (적응) | B1 83.57 → 85.38 → 88.97 → 91.68 → **95.15** → 96.61(G2 4.44 실패) · q0.99 마지막 통과 · G2 인정 2.53 → 24.04 |
| 이른 열람 완화 | none · q95 · q90 | 세 점 모두 B1 90.32 · B4 73.42 · G2 1.92 · G3 0.74 동일 · G2 인정 11.66 → 17.61 → 23.33 · G3 인정 18.36 → 21.85 → 28.79 |
| 드리프트 스윕 | σ 0.30·0.45·0.60 | 2.06(ACDGLRS·ACDGC 동일) · 2.95 · 3.17 |
| 버스트 스윕 | λ 0.30·0.45 | 2.69(= ACDGLRS) · 1.98 |
| 램프 스윕 | p_end 4·6·8·12 % | 0.90 · 28.47(25.54) · **79.77**(73.54 → +6.23) · 98.47(96.47) |
| 참고 변형 | Q95·CEIL·FLOOR·BG·OWN·OWNQ90·OWNQ99·GUARD | Q95 5/8(B1 91.68 · G2 1.96) · CEIL 6/8(B1 94.98) · FLOOR 5/8(G2 2.59) · BG 6/8(B1 94.96) · OWN 5/8 · OWNQ90 5/8 · OWNQ99 6/8(G3 1.59) · GUARD 5/8(B1 85.87) |
| 게이트 | `gate33.py` 9규칙 × 8기준 + 계약 28개 | **41/72칸 · 0/9 GREEN · 6/8 규칙 하나(EB_X_ACDGLRS_AR) · 5/8 규칙 다섯** (i.i.d. 21/27 · 비정상 20/45) · 계약 **28/28 GREEN** · 단위 테스트 22개 |

핵심 교훈: ① **문턱은 배경 비율의 함수다** — 같은 `log yc` q0.95 라도 0.5 % 배경에서는 −0.40, 2.0 % 배경에서는 −0.99 다. θ = 2 % 앙상블에서만 맞춘 문턱은 저비율 배경의 B1·B4 를 열람 6~7 에서 막았고, 관측 배경 비율로 격자 문턱을 고르면 B1 90.32 → 95.15 % · B4 73.42 → 79.78 % 가 된다. ② **적응 격자가 배경 시간 산포 문턱 q0.99 를 살 수 있게 한다** — 적응 없이 q0.99(93.74 %)로는 5 % 미탐 문턱을 넘지 못했다. 대가는 G2 2.39 %(여유 0.11 %p)다. ③ **이른 열람 완화는 inert** — 경계 `_HI_FIXED` 가 열람 2~4 에선 16·20·21 이라 5 % 회귀 열이 닿지 못한다. 인정만 늘고 탐지력은 그대로다. ④ **수준 z 적응도 inert** — bg+own 에 수준 적응을 더해도 91.68/75.63 그대로다. ⑤ **G3 는 오히려 줄었다** — 버스트 인정 18.37 → 14.58 %, G3 차단률 0.74 → 0.94 %. 한계: G2 여유가 0.11 %p(2.39 ≤ 2.50)로 가장 얇고, 남은 빨간 칸은 miss 점진 20.22 %(B4 는 OBF 단독으로도 81.71 % 가 상한)와 savings 3.54 % 다. 다음 편 후보: 인정 열에 수준 상대 경계, 또는 열람 6 이전의 램프 전용 인정. 기준선 게이트 41/72 · 0/9 GREEN · 6/8 규칙 하나 · 계약 28/28.

## 93. 동결 시작 계단 승격 — 동결을 부른 계단에도 같은 크기 문턱(Q 10.0 · 수명 200틱) · gap 1,300~1,500 · 되돌림 · 단일 계단 (로봇 QA #36)

```bash
python3 experiments/physical_ai/day36/freeze_start_promote.py --json reports/physical-ai-day36/parts/p_cal.json --only cal
python3 experiments/physical_ai/day36/freeze_start_promote.py --json reports/physical-ai-day36/parts/p_str1.json --only "str:1.0,1.5"
python3 experiments/physical_ai/day36/freeze_start_promote.py --json reports/physical-ai-day36/parts/p_str2.json --only "str:2.0,3.0"
python3 experiments/physical_ai/day36/freeze_start_promote.py --json reports/physical-ai-day36/parts/p_bnd1.json --only "bnd:300,400,500"
python3 experiments/physical_ai/day36/freeze_start_promote.py --json reports/physical-ai-day36/parts/p_single1.json --only "single:2.0,2.5"
python3 experiments/physical_ai/day36/freeze_start_promote.py --json reports/physical-ai-day36/parts/p_single2.json --only "single:3.0"
python3 experiments/physical_ai/day36/freeze_start_promote.py --json reports/physical-ai-day36/parts/p_rev.json --only rev
python3 experiments/physical_ai/day36/freeze_start_promote.py --json reports/physical-ai-day36/parts/p_loop1.json --only "loop:0,1,2,3"
python3 experiments/physical_ai/day36/freeze_start_promote.py --json reports/physical-ai-day36/parts/p_varf.json --only varf
# 조각 13개를 run.json 으로 합친 뒤
python3 experiments/physical_ai/day36/gate36.py --json reports/physical-ai-day36/run.json \
    --out reports/physical-ai-day36/gate.json --txt reports/physical-ai-day36/gate-run.txt   # 48/48 GREEN
python3 -m pytest tests/unit/test_freeze_start_promote.py -q                                  # 16 passed
```

35편 승격(`S100RK_P_F1200`)은 조기 창 앞 가드가 재동결한 **뒤에만** 붙는 문이었다. 그래서 35편이 남긴 두 한계가 그대로 열려 있었다 — ① **gap 1,300~1,500**: 첫 계단의 동결이 수명 1,200틱을 다하고 [t−W, t) 로 재동결된 직후에 두 번째 계단이 온다. 동결을 부른 계단은 동결 바로 그 자리(계단 뒤 ~31틱)라 조기 가드 마진(`cp − freeze_start ≥ 100`)에 걸리지 않아 승격 0 · late2 25.7667 % 그대로다. ② **되돌림**: 승격된 기준선 위에서 계단이 800틱 뒤 걷히면 그 −3σ 가 새 계단이 되는데 35편은 동결만 하고 기준선을 내리지 않는다(되돌림 뒤 5.9607 → 15.7575 %). 36편은 **동결을 부른 계단 자체에도 같은 크기 문턱 Q 를 달면** 어떻게 되는지 잰다(같은 고정 시드 합성 스트림 · 실기 측정 아님).

① **동결 시작 문** — 동결을 부른 계단(step_pred & phase ≠ 3 & qcl ≥ THR)이 phase 3 으로 들어간 체크에서 그 시각 t_fz 를 적는다. 동결 시각 뒤 한 블록([t_fz+10, t))부터 관측을 모아, 체크(25틱)마다 Δ = 평균[t_fz+10, t) − m_act · Q = Δᵀ inv_act Δ 를 재고 **Q ≥ fs_qth 이면 기준선을 계단 뒤로 옮기고 동결을 푼다**(오르면 승격 · 내려가는 계단이면 내린다 · 누적 관측 ≥ W0 이면 [t−W, t) 창 통계로 교체). 관측은 동결 시작 뒤 **한 창(FS_HORIZON = W0 = 200틱)** 안에서만 재고, 못 넘으면 계단이 작다는 뜻이라 후보를 버린다 — 수명을 묶지 않으면 800틱 뒤 섞인 창으로 승격하는 스트림이 생겼다(프로토 fs 0.57 · 지연 850틱 → 묶은 뒤 0.18 · 지연 50틱). 정책: **FS10**(추천 · 문턱 10.0 · P_SAFE 25) · FS(8) · FS6 · FS12 · FS50 · FS100 · FSA(문턱 0 · 항상) · S(동결 시작 문만 · 35편 조기 승격 없음). 35편 정책은 `run_policy35` 위임(같은 수치 보장).

② **동결 시작 Q 교정(200스트림 × 6세기 × 5관측 = 6,000점검 · n = 15/40/65/115/190틱)** — 0σ max 2.18(n=15) · 문턱 6/8/10/12 통과 0.0 %. 1.0σ n=40 q50 1.72 · 1.5σ q50 3.47 · max 5.45 · pass8 0.0 %. **2.0σ q50 6.05 · q95 8.92 · max 10.31 · pass8 13.0 % · pass10 0.5 % · pass12 0.0 %**. 2.5σ q50 9.21 · pass8 73.0 · pass10 37.5 · pass12 8.5 %. **3.0σ q50 13.39 · q05 10.2 · pass8 100.0 · pass10 97.0 · pass12 72.0 %**(n=190: pass10 99.5 · pass12 80.5). 문턱 10 은 1.5σ 이하 최대 5.45 아래이고 2.0σ 꼬리를 13.0 → 0.5 % 로 줄인다.

③ **세기(gap 700 × 10정책)** — 3.0σ: S100RK 7.4210 / late2 22.4611 → P 1.7957 / 0.15 → **FS10 1.6496 / 0.1778**(fs 0.1 · promo 0.97 · q 중앙 11.49 · q 최소 10.04 · 지연 50틱 · det2 100.0) · FS 1.4728 / 0.1833(fs 0.28) · FS12 = P(1.7957 / 0.15 · fs 0) · FS50 1.6116 · FS100 1.6667 · FSA 0.7543. 2.0σ: S100RK 2.9435 / 4.6833 · P 2.85 / 4.2278 · FS10 2.7149 / 4.3778(fs 0.07) · FS 2.4906. 1.5σ: S100RK 2.033 · P 2.0725 · FS10 1.9174(fs 0.07) · FSA 0.2717 det2 78.33. **1.0σ 검출이 문턱을 가른다** — det2 FS6 73.33 · FS 90.0 · FS10 96.67 · FS12 100.0 · FSA 45.0(S100RK · P 100.0). 2.0σ 동결 시작 계단의 문턱 꼬리가 승격되면 그 뒤에 오는 +1.0σ 계단이 새 기준선 기준 1σ 가 되어 검출이 깎인다 — FS10 의 det2 96.67 은 60스트림 중 2곳, FS6(2.0σ fs 0.87)는 73.33 이다.

④ **큰 계단 경계(3.0σ × gap 300~1,500 × 7정책)** — **gap 1,300~1,500 이 열린다**: gap 1,300 P 승격 0 (8.1308 / 25.7667) → FS10 **1.7388 / 0.1833**(fs 1.0 · det2 100.0) · gap 1,400 8.0504 / 25.7889 → **1.8801 / 0.4167** · gap 1,500 7.8536 / 25.0444 → **1.8714 / 0.65**(fs 1.0). FS(8) 1.5406 / 0.1944 · FS12 2.1964 / 1.55 · FSA 0.5967. gap 300~1,200 은 FS10 이 P 와 같거나 조금 낫다(차 최대 +0.0547 %p gap 300 · 최소 −0.1584 %p gap 1,100 · 평균 1.9625 → 1.9241 · gap 300~1,100 평균 1.9011 → 1.8617 · FS 1.7343). **두 문의 분업** — S(동결 시작 문만)는 gap 1,300 은 1.5406 으로 잡지만 gap 700 은 6.5264 / 20.1611 로 35편 조기 승격(P 1.7957) 없이는 못 잡는다.

⑤ **단일 계단(새 시나리오 · +2.0/2.5/3.0σ 영구 · t1 ∈ [1800, 2200))** — 3.0σ: S100RK = P 6.3670 / 23.5333(late, 계단 뒤 300~600틱) → **FS10 0.7775 / 0.90**(fs 0.98 · q 중앙 12.75 · 최소 10.0 · 지연 50틱 · 동결 26.18 → 6.02 % · 평균 동결 길이 1,128.9 → 335.6틱 · 검출 100.0 · 지연 중앙 3.0 그대로) · FS 0.7225 / 0.7111(fs 1.0) · FS12 1.7591 / 4.5278(fs 0.75) · FSA 0.5004. 2.5σ: 3.0656 / 11.6667 → FS10 1.6178 / 5.5944(fs 0.4) · FS 0.5696 / 1.2222(fs 0.85) · FS12 2.6275. 2.0σ: 1.3696 / 4.8611 → **FS10 그대로(fs 0.0)** · FS 1.1333 / 3.9611(fs 0.13) · FSA 0.2217 det **90.0**.

⑥ **되돌림(800틱 뒤 원래대로 · gap 700)** — 3.0σ: S100RK 총 6.9844 · 되돌림 뒤 5.9607 → P 총 6.5105 · **되돌림 뒤 15.7575(재무장 20.0)** → **FS10 총 2.3373 · 되돌림 뒤 1.0759(재무장 76.7)** · fs 0.67 · promo 1.3 · late2 0.2 · 검출 100.0 · FS 1.9895 / 0.8557 · FS12 2.9710 / 3.2854(재무장 61.7) · FSA 0.9721 / 0.1372(검출 95.0). 2.0σ: S100RK 2.5337 / 0.2912 · P 2.7232 / 1.2467 · FS10 2.6877 / 1.2486(fs 0.02) · FS 2.3877 / 0.8831. S(동결 시작 문만)는 되돌림에 6.4663 / 6.2766 으로 P 와 같이 못 잡는다.

⑦ **폐루프 8시나리오 · 동결 중 분산 3시나리오 × 7정책** — null 0.1355 · drift_002 0.2395 · drift_004 0.9442 · var_drift 0.2797 은 FS 계열 6정책 모두 S100RK 와 같다(승격 0 · FSA 만 0.1359 / 0.2380 / 0.9442 / 0.2761). step 1.3264 → FS10 1.2841(fs 0.02 · 검출 100.0) · FS 1.1522 · FSA 0.204 검출 98.33. step_clear FS10 = P(1.0884 · 되돌림 뒤 0.2646) · FS 0.9917 이지만 되돌림 뒤 0.4712 로 오히려 오른다. drift_step S100RK = P 1.3391 검출 96.67 · FS10 1.3826 검출 96.67 · FS 1.4225 검출 95.0. step_two 2.5489 / late2 4.3 → FS10 2.4391 / 4.2833 · FS 2.1833 / 3.6333 · FSA 검출 95.0. 분산: var_step 1.4862 → FS10 1.4000(fs 0.03) · **var_step_3 5.2366 → 0.8536(fs 0.97)** · var_step_g700 1.9225 / P 1.9848 → FS10 1.9478(fs 0.02) · FS 1.8279 · FSA 검출 96.67.

| 갈래 | 무엇을 쟀나 | 실측 (2026-12-30, Linux x86_64 · 4 vCPU · CPython 3.12.16 · numpy 2.5.4 · 고정 시드 291001+ · 합성 스트림 · 조각 700.99 s) |
|---|---|---|
| 동결 시작 Q | 200스트림 × 6세기 × 5관측 | 0σ max 2.18 · 1.5σ max 5.45(pass8 0.0) · **2.0σ q50 6.05(pass8 13.0 · pass10 0.5)** · 2.5σ q50 9.21(pass10 37.5) · **3.0σ q50 13.39(q05 10.2 · pass10 97.0 · pass12 72.0)** |
| **세기 3.0σ** | gap 700 · 10정책 | S100RK 7.4210 / 22.4611 → P 1.7957 / 0.15 → **FS10 1.6496 / 0.1778**(fs 0.1 · promo 0.97 · q 10.04~11.49) · FS 1.4728 / 0.1833 · FS12 = P · FSA 0.7543 |
| 세기 1.0σ 검출 | det2 200틱 | FS6 73.33 · FS 90.0 · **FS10 96.67** · FS12 100.0 · FSA 45.0 (S100RK · P 100.0) |
| **큰 계단 경계** | 3.0σ × gap 300~1,500 | gap 1,300 **8.1308 / 25.7667 → 1.7388 / 0.1833** · gap 1,400 → 1.8801 / 0.4167 · gap 1,500 → 1.8714 / 0.65 · gap 300~1,200 P 와 같거나 조금 낫다(평균 1.9625 → 1.9241) |
| **단일 계단** | +2.0/2.5/3.0σ · 새 시나리오 | 3.0σ 6.3670 / 23.5333 → **FS10 0.7775 / 0.90**(fs 0.98 · q 최소 10.0) · 2.5σ 3.0656 / 11.6667 → 1.6178 / 5.5944 · 2.0σ 그대로(fs 0.0) · FSA 2.0σ 검출 90.0 |
| **되돌림 3.0σ** | 800틱 뒤 원래대로 | P 6.5105 · **되돌림 뒤 15.7575** → **FS10 2.3373 · 1.0759**(재무장 20.0 → 76.7) · FS 1.9895 / 0.8557 · FS12 2.9710 / 3.2854 · 2.0σ P 와 같다(1.2486) |
| 폐루프 | 8시나리오 × 7정책 | 4 조용한 시나리오 그대로 · step 1.3264 → FS10 1.2841(검출 100.0) · step_clear = P · drift_step FS 95.0 · step_two 2.5489 → 2.4391 |
| 동결 중 분산 | 3시나리오 × 7정책 | var_step 1.4862 → 1.4000 · **var_step_3 5.2366 → 0.8536** · var_step_g700 1.9848 → 1.9478 |
| 게이트 | `gate36.py` 8섹션 | **48/48 GREEN** · 단위 테스트 16개 |

핵심 교훈: ① **동결 시작 문이 35편의 두 구멍을 함께 막는다** — 같은 Q 문턱을 동결을 부른 계단에도 달면 gap 1,300~1,500 의 late2 가 25.7667 → 0.1833 % 로 내려가고(승격 1.0), 되돌림 −3σ 는 같은 규칙이 기준선을 아래로 다시 잡아 되돌림 뒤 알람이 15.7575 → 1.0759 %(재무장 20.0 → 76.7 %)로 준다. 단일 3.0σ 계단도 6.3670 → 0.7775 % 다. ② **동결 시작 문에는 문턱을 올려야 한다** — 35편의 Q 8 을 그대로 쓰면 2.0σ 꼬리 13.0 % 가 승격돼, 뒤따르는 +1.0σ 작은 계단이 새 기준선 기준 1σ 가 되어 검출이 깎인다(gap 700 amp 1.0 det2 FS 90.0 · FS10 96.67 · FS12 100.0 · FS6 73.33). 문턱 10 이 2.0σ 꼬리를 0.5 % 로 줄이면서 3.0σ 승격 0.98 을 지킨다. ③ **관측 창 수명이 필요하다** — 수명을 묶지 않으면 동결이 길게 이어지며 800틱 뒤 섞인 창으로 승격(지연 850틱 · fs 0.57)이 생긴다. 한 창(200틱) 안에서만 재고 못 넘으면 후보를 버린다. ④ **문턱 없는 승격은 검출을 먹는다** — FSA 는 1.0σ det2 45.0 · 2.0σ 단일 90.0 · 폐루프 step·step_clear·step_two 95.0~98.33 로 내려간다. ⑤ **두 문은 분업한다** — 동결 중에 오는 두 번째 계단은 35편 조기 승격 문이, 동결을 부른 계단은 동결 시작 문이 맡는다(S 는 gap 1,300 은 잡지만 gap 700·되돌림은 35편 문 없이 못 잡는다). 한계: FS10 도 gap 700 amp 1.0 에서 det2 96.67 %(60스트림 중 2곳 — 2.0σ 꼬리 0.5 % 승격 몫) · FS12 는 검출 100.0 % 를 지키지만 3.0σ 승격이 0.98 → 0.75 · 문턱·수명·P_SAFE 는 이 합성 스트림에서 교정한 값이라 φ · 상관 구조가 바뀌면 다시 잡아야 한다. 다음 편 후보: 2.0σ 꼬리를 지우는 두 체크 확인(승격 전 재확인), 또는 시리즈 정리. 기준선 게이트 48/48 · gap 1,300 late2 0.1833 % · 단일 3.0σ 0.7775 % · 되돌림 뒤 1.0759 %.

## 94. CAN NM 상태 전이·버스오프 복구 감독 결함 주입 (차량 SW QA #29)

```bash
python3 experiments/vehicle_sw/nm_busoff/nm_busoff_sim.py --json reports/vehicle-sw-nm29/run.json
python3 experiments/vehicle_sw/nm_busoff/gate_nm29.py --from-json reports/vehicle-sw-nm29/run.json \
    --gate-json reports/vehicle-sw-nm29/gate.json --txt reports/vehicle-sw-nm29/gate-run.txt   # 3,857/3,857 PASS
python3 -m pytest tests/unit/test_nm_busoff.py -q                                              # 140 passed
```

26~28편이 DoIP(식별·라우팅·진단 타이머)를 다뤘다면 29편은 버스 쪽으로 내려와 **CAN 네트워크 관리(NM) 상태 전이와 버스오프 복구**를 다룬다. 가상 NM 노드 두 벌(기준·결함)에 NM 상태 5종(BUS_SLEEP·PREPARE_BUS_SLEEP·REPEAT_MESSAGE·NORMAL_OPERATION·READY_SLEEP), NM PDU 주기 500 ms · 반복 메시지 600 ms · NM 타임아웃 1,500 ms · 대기 슬립 500 ms, 오류 구속(송신 오류 버스트 4건 TEC +32 · ERROR_PASSIVE 127 · BUS_OFF 255)과 버스오프 복구(느린 복구 지연 400 ms → 스텝당 16개 × 8스텝 = 128개 열성 비트 열)의 결함 16종 + 의도된 한계 1종을 17구간 × 36스텝(100 ms 격자 · 61,200 ms · 결함 창 [700, 2900) ms)으로 주입했다(고정 시드 20261252 합성 스트림, 실장비 측정 아님).

① **NM 상태 전이** — 로컬 요청(NET_REQ_ON)은 BS→RM · PBS→RM · RS→NO, 요청 해제(NET_REQ_OFF)는 NO→RS. RM 은 600 ms 뒤 요청이 있으면 NO, 없으면 RS. NM PDU 수신은 BS/PBS 에서 기동(RM), 깨어 있는 상태에서 rm=1 이면 RM 재진입이고 NM 타임아웃(1,500 ms)을 갱신한다. 타임아웃이 지나면 PBS → 500 ms 뒤 BS. NM PDU 는 RM·NO·RS 에서 500 ms 마다, rm 비트는 RM 에서만 1 이다.

② **오류 구속·버스오프 복구** — 송신 오류 버스트는 4건(TEC +32)이다. 기준 시나리오는 7~14스텝 8버스트로 TEC 32→256: 10스텝 TEC 128 에 ERROR_PASSIVE(`ERR_PASSIVE tec=128`), 14스텝 TEC 256 에 BUS_OFF(`BUSOFF tec=256`). 버스오프 동안 NM 상태·타이머를 동결하고 NM PDU 송신을 멈춘다(16·21스텝 송신 주기 억제). 느린 복구 지연 4스텝(14~17) 뒤 18~25스텝에 스텝당 16개씩 128개를 채워 25스텝에 복구(`BOFF_RECOVER seq=128`)하고, 동결했던 타이머 마감을 11스텝 민다(타임아웃·송신 주기 16 → 27). 27스텝에서 타임아웃이 먼저 가 PBS.

③ **탐지 지연** — 0 ms 4종(기동 무시 · RM 건너뜀 · rm 비트 · 수동 기동 무시) · 100 ms 1종(요청 해제 무시) · 200 ms 1종(반복 메시지 조기 종료) · 300 ms 1종(오류 수동 미진입) · 600 ms 1종(반복 메시지 갇힘) · 700 ms 2종(BUS_OFF 미진입 · 느린 복구 지연 건너뜀) · 900 ms 1종(BUS_OFF 중 송신) · 1,000 ms 3종(타임아웃 미진입 · rm=1 무시 · 수신 타임아웃 미갱신) · 1,100 ms 1종(조기 복구) · 2,000 ms 1종(버스 슬립 중 송신).

④ **두 복구 결함은 같은 시각에 복구되지만 다른 자리에서 갈린다** — `slow_recovery_delay_skipped`(지연 건너뜀)와 `recovery_early`(스텝당 32개)는 둘 다 21스텝에 복구된다. 지연 건너뜀은 버스오프 진입 스텝(14)부터 복구 진행이 16(boff)이라 즉시 갈리고(지연 700 ms), 조기 복구는 18스텝에 진행이 2배(32 vs 16)로 갈린다(지연 1,100 ms).

⑤ **한계 1종** `arbitration_lost_unobservable` — NM PDU 송신마다 중재 패배 표본 4개를 쌓아 시행당 20개(전체 4,000개)를 남기지만 관측이 기준과 같아 사유 0건이다.

| 갈래 | 무엇을 쟀나 | 실측 (2026-12-30, Linux x86_64 · 4 vCPU · CPython 3.12.16 · 고정 시드 20261252 · 합성 시뮬레이션 · 약 5.7초) |
|---|---|---|
| 정상 3갈래 | 오탐 · 조작 · 체크포인트 | **0/600 (0.0 %, 상한 0.6362 %)** · 조작 56,800 · 체크포인트 244,800 · RESET 13,600 · NM_TX 30,400(RM 15,200) · NM_RX 18,800 · 타임아웃 3,200 · BUS_OFF 진입·복구 2,000·2,000 |
| 탐지 16종 | 탐지·격리·복구 · 이벤트 | **3,200/3,200 (100.0 %, 하한 99.8801 %)** · 격리 3,200 · 복구 3,200 · 이벤트 35,000 · 시행당 1~22건 |
| WAKE 2종 | 첫 탐지 · 복구(ms) | `wake_ignored` 700/3000 · `wake_skips_repeat_message` 4300/5200 |
| REPEAT 3종 | 첫 탐지 · 복구(ms) | `repeat_message_not_exited` 8500/10300 · `repeat_message_exits_early` 11700/12400 · `repeat_bit_tx_missing` 15100/15900 |
| SLEEP 3종 | 첫 탐지 · 복구(ms) | `ready_sleep_request_ignored` 18800/21100 · `nm_timeout_not_entered` 23300/24700 · `bus_sleep_still_transmits` 27900/28200 |
| RX 3종 | 첫 탐지 · 복구(ms) | `passive_wakeup_ignored` 29500/31900 · `repeat_bit_ignored_in_ready_sleep` 34100/35400 · `nm_rx_not_resetting_timeout` 37700/39100 |
| CONFINE 3종 | 첫 탐지 · 복구(ms) | `error_passive_not_entered` 40600/41200 · `bus_off_not_entered` 44600/46300 · `bus_off_tx_allowed` 48400/49200 |
| RECOVER 2종 | 첫 탐지 · 복구(ms) | `recovery_early` 52200/53500 · `slow_recovery_delay_skipped` 55400/57100 |
| 한계 1종 | 표본 vs 관측 | **0/200 (상한 1.8845 %)** · 표본 4,000(시행당 20) · 관측 변화 0 |
| 대조 | 같은 시드 정상 대조 | **0/3,400 (상한 0.1129 %)** · 시행 다이제스트 200개 모두 다름(시나리오 17종 서로 다른 다이제스트) |
| 게이트 | `gate_nm29.py` 5그룹 | **3,857/3,857 PASS** · model 201 · normal 172 · scenario 1,723 · contract 1,742 · replay 19 · 단위 테스트 140개 |

핵심 교훈: ① **NM 타임아웃은 상태마다 다르게 작용한다** — 깨어 있는 상태에서 1,500 ms 동안 NM PDU 를 받지 못하면 RS·NO·RM 어디서든 PBS 로 가고, 수신이 타임아웃을 갱신하는지를 빼면 시간이 조금 일찍 온다(지연 1,000 ms · 16스텝). ② **버스오프 동안 타이머를 동결해야 한다** — 동결하지 않으면 11스텝 버스오프 동안 타임아웃(1,500 ms)이 먼저 지나 NM 상태가 어긋난다. 복구 때 마감을 버스오프 기간만큼 밀어(16 → 27) 기준과 결함이 같은 시각에 같은 전이를 낸다. ③ **복구는 지연과 세기로 따로 잰다** — 느린 복구 지연 400 ms 와 128개 열성 비트 열(스텝당 16)을 나누면 지연 건너뜀(진입 스텝에서 진행 16)과 조기 복구(18스텝에서 32)가 서로 다른 자리에서 갈린다. ④ **송신 주기 위상이 남는다** — RS 에서 rm=1 을 무시하면 상태는 갈리지 않지만 송신 주기가 기준과 5스텝 어긋나 26스텝에 한 번 더 어긋남(같은 사유)이 생긴다(2 epoch). ⑤ **BUS_OFF 중 송신은 관측의 구멍** — BUS_OFF 상태에서 송신을 허용해도 상태 키만 보면 NM 상태가 그대로라, 이번 스텝 출력(NM_TX)을 감독하지 않으면 사라진다. 한계: 실제 차량·CAN 트랜시버·AUTOSAR CanNm 스택이 아닌 합성 시뮬레이션이고, NM 타이머와 오류 구속·복구 규칙(버스트 4건 · 스텝당 16개 · 128개 · 지연 400 ms)은 학습용 단순화다. NM PDU 페이로드 비트 배치·다중 노드 경합·부분 네트워킹(PNC)·SecOC·수신 오류 시나리오는 넣지 않았다. 다음 편 후보: 다중 노드 NM 경합과 수동 기동, 수신 오류(REC) 증가와 오류 수동, NM PDU 페이로드 비트 검증. 기준선 게이트 3,857/3,857 · 정상 0/600 · 탐지 3,200/3,200 · 한계 0/200 · 대조 0/3,400.

## 95. 배경 비율 앵커 경계 — 비율별 β-이항 OBF 경계표(0.5·1.0·1.5·2.0 %)로 수준 돌출 열 경계 되돌리기 · EB_X_ACDGLRS_AR_RA 7/8 · 시리즈 첫 7/8 (무선 FW QA #34)

```bash
python3 experiments/wireless/day34/rate_anchored.py --reps 30000 --only scn --json reports/wireless-day34/part_scn.json
python3 experiments/wireless/day34/rate_anchored.py --reps 30000 --only prof,drift --json reports/wireless-day34/part_prof_drift.json
python3 experiments/wireless/day34/rate_anchored.py --reps 30000 --only burst,ramp --json reports/wireless-day34/part_burst_ramp.json
python3 experiments/wireless/day34/rate_anchored.py --reps 30000 --only sw_a --json reports/wireless-day34/part_sw_a.json
python3 experiments/wireless/day34/rate_anchored.py --reps 30000 --only sw_b --json reports/wireless-day34/part_sw_b.json
python3 experiments/wireless/day34/rate_anchored.py --reps 30000 --only sw_c --json reports/wireless-day34/part_sw_c.json
# 여섯 조각을 run.json 으로 합친 뒤
python3 experiments/wireless/day34/gate34.py --from-json reports/wireless-day34/run.json \
    --json reports/wireless-day34/gate.json --txt reports/wireless-day34/gate-run.txt   # 48/80칸 · 0/10 GREEN · 계약 31/31
python3 -m pytest tests/unit/test_rate_anchored.py -q                                    # 23 passed
```

33편은 배경 비율 격자에서 조용 조건 문턱을 골라 `EB_X_ACDGLRS_AR` 로 시리즈 첫 6/8(B1 95.15 · B4 79.78 · G2 2.39)을 지났다. 남은 빨간 칸은 miss 점진 20.22 % · savings 3.54 % 였고, README 가 가리킨 다음 질문은 **경계 자체의 앵커**였다 — #18~#33 의 모든 경계표 `_HI_OBF[ρ, 열람]` 는 합격 기준 θ = 2.0 % 이항 분포 위 OBF 소비 곡선으로 만들었는데, B1·B2·B4 의 배경 11열은 **0.5 %** 다. 수준 돌출로 인정된 열의 경계를 되돌리는 고정 OBF 경계 `_HI_FIXED`(열람 2..7 = 16·20·21·20·22·28)가 0.5 % 배경에는 너무 높아 B4 는 고정 경계만으로 81.71 % 가 상한이었다. 34편은 같은 β-이항 구적 DP · 같은 OBF 소비(L = α/M)를 비율 r ∈ {0.5, 1.0, 1.5, 2.0} % 에서 다시 돌려 **경계표 네 벌** `_HI_OBF_RATE[r]`(45 ρ × 8 열람)을 만든다(2.0 % 벌은 `_HI_OBF` 와 정확히 같다 — 계약 검산 · 같은 고정 시드 합성 스트림 9개 시나리오 × 30,000회, 실장비 측정 아님).

① **비율 앵커 경계표(ρ=0)** — 0.5 % `[8,9,11,13,13,12,11,11]` · 1.0 % `[9,11,13,16,16,15,15,18]` · 1.5 % `[9,12,14,19,19,18,19,23]` · 2.0 % `[10,12,16,20,21,20,22,28]`(= `_HI_FIXED`). 열람 7 에서 28 → **11**(2.55 배) · 열람 6 22 → 11 · 열람 5 20 → 12. ρ 최상단(0.016) 행은 열람 7 0.5 % **52** · 2.0 % 84 로 과대산포가 보이면 함께 넓어진다.

② **EB_X_ACDGLRS_AR_RA(추천 · 7/8 — 시리즈 첫 7/8)** — #33 AR 골격(수준 돌출 인정: 원시 z > 격자 lv q0.99 · 배경 시간 산포 yt·yc ≤ 격자 q0.99 · 배경 수준 ≤ 1.0 % · 자기 산포 ≤ 격자 q0.95)의 인정 열 경계를 `min(_HI_FIXED, _HI_OBF_RATE[bucket][snap_ρ(ρ_x), 열람])` 로 되돌린다 — 단 관측 배경 비율 ≤ **0.6 %** 일 때만. **G1 0.22 · G0 0.23 · G2 2.44 · G3 1.12 · B1 98.51(miss 1.49 ✓) · B4 94.93(miss 5.07 ✓) · 오귀인 0.29 · 통합 오탐 1.00 · 검출 55.45 · 정확도 77.22 · PPV 98.22 · savings 10.20 → 7/8**(빨간 칸 savings 하나). #33 `EB_X_ACDGLRS_AR`(B1 95.15 · B4 79.78 · G2 2.39 · G3 0.94 · 절감 3.54 · 6/8) 대비 **B1 +3.36 %p** · **B4 +15.15 %p**(미탐 20.22 → 5.07 % — 10 % 문턱 아래로 처음) · savings **+6.65 %p**, 대가는 G2 +0.05 %p(2.44 — 여유 0.06 %p) · G3 +0.18 %p · G0 +0.23 %p 뿐이다. 평균 런 B1 663.5 → **424.9** · B2 641.6 → 518.9 · B4 765.0 → 696.8.

③ **앵커 게이트가 핵심 스위치** — 1.0 %(= 없음)까지 열면 G2 **3.09 %** 실패(B4 97.11) · 0.75 % 는 G2 **2.50 %** 로 한계선 · 0.6 % 운영점 **2.44 · B4 94.93** · 0.5 % 는 G2 2.39 · B4 86.75(BG50 6/8). 앵커 G2 인정 10.5 → 11.6 → 11.7 → 18.6 %. 격자 수준 z 문턱은 탐지에 inert(q90~q995 동일)지만 앵커 G2 인정을 26.2 → 21.0 → 11.6 → 7.8 % 로 깎는다.

④ **진단** — 앵커 스트림: B1 **96.9 %**(판정 열람 5 17.4 → 6 75.1 → 7 92.7 %) · B2 89.0 % · B4 **88.2 %**(열람 6 앵커 45.0 % · 열람 7 81.8 % · 판정 열람 6 17.7 → 7 93.8 %) · B3 29.3 % · B5 69.8 % · G2 11.6 %(열람 7 0.0 %) · G3 12.1 %(열람 7 0.0 %) · G0 2.4 % · G1 2.9 %.

⑤ **스윕** — 앵커 ρ 0 고정은 G2 2.87 · G3 2.27(B1 99.00 · B4 95.64 · 절감 12.90) 로 실패, ρ_x + 여유는 G2 2.39 · G3 0.99(B1 98.09 · B4 94.44 · 절감 7.08). 앵커 격자 올림은 B1 98.11 · B4 94.38 · G2 2.40, 내림 = 최근접. 시작 열람 2~6 모두 B4 94.93(B1 98.51 → 98.42 · 앵커 G2 인정 11.6 → 0.6 %). 자기 문턱 q99 는 G2 2.50 · G3 1.84 · B1 98.75, 없음은 G3 6.92 % 실패. 드리프트·버스트 스윕은 #33 과 같다(S30 2.06 · S45 2.95 · λ0.30 2.69 · λ0.45 1.98). 램프 스윕 검출력은 2 % 11.81(0.00) · 3 % 40.61(0.01) · 4 % 66.65(0.90) · 6 % 85.56(28.47) · 8 % 95.00(79.77) · 12 % 98.70(98.47) 로 전 구간이 열렸다.

| 갈래 | 무엇을 쟀나 | 실측 (2026-12-30, Linux x86_64 · 4 vCPU · CPython 3.12.16 · numpy 2.5.4 · 고정 시드 20261223+ · 합성 스트림) |
|---|---|---|
| 앵커 경계표 | ρ=0 행 (열람 2..7) | 0.5 % `[8,9,11,13,13,12,11,11]` · 1.0 % `[9,11,13,16,16,15,15,18]` · 1.5 % `[9,12,14,19,19,18,19,23]` · 2.0 % `[10,12,16,20,21,20,22,28]` = `_HI_FIXED` · ρ0.016 열람 7 52 vs 84 |
| **EB_X_ACDGLRS_AR_RA (추천)** | 차단/검출 · 신뢰도 | G1 0.22 · G0 0.23 · G2 **2.44** · G3 1.12 · B1 **98.51**(miss 1.49) · B4 **94.93**(miss 5.07) · 오귀인 0.29 · 오탐 1.00 · 검출 55.45 · 정확도 77.22 · PPV 98.22 · 절감 10.20 → **7/8** |
| 기준 #33 | `EB_X_ACDGLRS_AR` | B1 95.15 · B4 79.78 · G2 2.39 · G3 0.94 · 오귀인 0.23 · 오탐 0.89 · 검출 47.17 · 절감 3.54 → 6/8 |
| 앵커 게이트 스윕 | 0.5 · 0.6 · 0.75 · 1.0 %(없음) | B4 86.75/94.93/97.00/97.11 · G2 2.39/**2.44**/2.50/3.09 · 앵커 G2 인정 10.5/11.6/11.7/18.6 % |
| 격자 수준 z 문턱 스윕 | q90 · q95 · q99 · q995 | 결과 동일(98.51 · 94.93 · 2.44) · 앵커 G2 인정 26.2 → 21.0 → 11.6 → 7.8 % |
| 앵커 격자 선택 | nearest_log · ceil · floor | 98.51/94.93 · 98.11/94.38(G2 2.40) · 98.51/94.93 (B1/B4) |
| 앵커 시작 열람 | 2 · 3 · 4 · 5 · 6 | B4 94.93 모두 · B1 98.51 → 98.42 · 앵커 G2 인정 11.6 → 8.2 → 2.5 → 1.6 → 0.6 % |
| 앵커 ρ 스윕 | ρ_x · 0 고정 · ρ_x + 여유 | 2.44/1.12 · 2.87/2.27(실패 · B1 99.00 · B4 95.64 · 절감 12.90) · 2.39/0.99(B1 98.09 · B4 94.44 · 절감 7.08) |
| 자기 문턱 스윕 | q90 · q95 · q99 · 없음 | B4 92.61(G2 2.36) · 94.93 · 95.26(G2 2.50 · G3 1.84 · B1 98.75) · G3 6.92 실패 |
| 램프 스윕 | p_end 2·3·4·6·8·12 % | **11.81** · **40.61** · **66.65** · **85.56** · **95.00** · 98.70 (#33 0.00/0.01/0.90/28.47/79.77/98.47) |
| 드리프트 · 버스트 | σ 0.30/0.45/0.60 · λ 0.30/0.45 | 2.06 · 2.95 · 3.17 · 2.69 · 1.98 (#33 과 동일) |
| 진단 (앵커 스트림) | B1 · B4 · G2 · G3 · G0 · G1 | 96.9 · 88.2 · 11.6 · 12.1 · 2.4 · 2.9 % · 판정 열람 B1 5/6/7 = 17.4/75.1/92.7 · B4 6/7 = 17.7/93.8 % |
| 참고 변형 | BG50·BG75·BG100·NOBG·CEIL·FLOOR·LVQ95/995·FROM4/5·NORHO·MARGIN·OWNQ90·NOOWN | BG50 6/8 · BG75 7/8(G2 2.50) · BG100·NOBG 6/8 · CEIL 7/8 · FLOOR 7/8 · LVQ95 7/8(G0 0.66) · LVQ995 7/8(G0 0.07) · MARGIN 7/8 · OWNQ90 7/8 · NORHO·NOOWN 6/8 |
| 게이트 | `gate34.py` 10규칙 × 8기준 + 계약 31개 | **48/80칸 · 0/10 GREEN · 7/8 규칙 하나(EB_X_ACDGLRS_AR_RA) · 6/8 하나 · 5/8 다섯** (i.i.d. 24/30 · 비정상 24/50) · 계약 **31/31 GREEN** · 단위 테스트 23개 |

핵심 교훈: ① **경계도 배경 비율의 함수다** — 같은 OBF 소비(L = α/M)라도 θ = 2.0 % 대신 관측 배경 비율 0.5 % 로 다시 앵커하면 열람 7 경계가 28 → 11 로 줄어 수준 돌출 인정 열의 경계 되돌리기가 B1·B4 를 실제로 잡는다(B4 79.78 → 94.93 %). ② **비율 앵커는 게이트가 있어야 안전하다** — 배경 비율 1.0 % 까지 열면 드리프트 G2 가 3.09 % 로 실패한다. 관측 배경 비율 0.6 % 이하에서만 앵커 경계를 쓰면 G2 2.44 % 로 버티면서 B4 94.93 % 다. ③ **ρ_x 조정이 앵커에도 필요하다** — 앵커 ρ 를 0 으로 고정하면 G2 2.87 · G3 2.27 % 로 실패한다. 과대산포가 보이면 앵커 경계도 함께 넓어져야 한다. ④ **격자 수준 z 문턱은 탐지에 inert, 안전에 유효** — 탐지력은 같지만 앵커가 드리프트 스트림에서 켜지는 비율을 26.2 → 11.6 % 로 줄인다. ⑤ **남은 빨간 칸은 savings 10.20 %**(기준 ≥ 20 %) 하나이고 가장 얇은 칸은 G2 2.44 %(여유 0.06 %p)다. B5(3개 지표 회귀)는 다른 두 불량 열이 "조용한 배경" 조건을 망가뜨려 탐지 4.17 % 에 머문다. 한계: 합성 스트림 몬테카를로이고 앵커 게이트 0.6 % · ρ_x · 자기 문턱은 이 스트림에서 교정한 값이라 배경 비율 구조가 바뀌면 다시 잡아야 한다. 다음 편 후보: 중앙값 기반 로버스트 배경 산포(B5·다중 지표 회귀), savings 를 위한 이른 열람 앵커. 기준선 게이트 48/80 · 0/10 GREEN · 7/8 규칙 하나 · 계약 31/31.

## 96. 동결 시작 문의 단계 문턱 — 관측 나이 n 에 따라 Q12→Q10→Q8 · 단일 2.5σ 1.6178 → 0.808 % (로봇 QA #37)

```bash
python3 experiments/physical_ai/day37/fs_ramp.py --json reports/physical-ai-day37/parts/p_cal.json --only cal
python3 experiments/physical_ai/day37/fs_ramp.py --json reports/physical-ai-day37/parts/p_str1.json --only "str:1.0,1.5"
python3 experiments/physical_ai/day37/fs_ramp.py --json reports/physical-ai-day37/parts/p_str2.json --only "str:2.0,3.0"
python3 experiments/physical_ai/day37/fs_ramp.py --json reports/physical-ai-day37/parts/p_bnd1.json --only "bnd:300,400,500"
python3 experiments/physical_ai/day37/fs_ramp.py --json reports/physical-ai-day37/parts/p_bnd2.json --only "bnd:600,700,800"
python3 experiments/physical_ai/day37/fs_ramp.py --json reports/physical-ai-day37/parts/p_bnd3.json --only "bnd:900,1000,1100"
python3 experiments/physical_ai/day37/fs_ramp.py --json reports/physical-ai-day37/parts/p_bnd4.json --only "bnd:1200,1300,1400,1500"
python3 experiments/physical_ai/day37/fs_ramp.py --json reports/physical-ai-day37/parts/p_single1.json --only "single:2.0,2.5"
python3 experiments/physical_ai/day37/fs_ramp.py --json reports/physical-ai-day37/parts/p_single2.json --only "single:3.0"
python3 experiments/physical_ai/day37/fs_ramp.py --json reports/physical-ai-day37/parts/p_rev.json --only rev
python3 experiments/physical_ai/day37/fs_ramp.py --json reports/physical-ai-day37/parts/p_loop1.json --only "loop:0,1,2,3"
python3 experiments/physical_ai/day37/fs_ramp.py --json reports/physical-ai-day37/parts/p_loop2.json --only "loop:4,5,6,7"
python3 experiments/physical_ai/day37/fs_ramp.py --json reports/physical-ai-day37/parts/p_varf.json --only varf
# 조각 13개를 run.json 으로 합친 뒤
python3 experiments/physical_ai/day37/gate37.py --json reports/physical-ai-day37/run.json \
    --out reports/physical-ai-day37/gate.json --txt reports/physical-ai-day37/gate-run.txt   # 48/48 GREEN
python3 -m pytest tests/unit/test_fs_ramp.py -q                                              # 20 passed
```

36편 `FS10` 은 동결을 부른 계단에 Q ≥ 10.0 이라는 **고정 문턱**을 달아 gap 1,300~1,500 의 late2 25.7667 % 를 0.1833 % 로 걷어냈다. 그 문턱이 하나로 고정된 탓에 두 한계가 남았다 — ① **2.5σ 단일 계단**: Q 분포 중앙이 9.0~9.2 로 10 바로 아래라 Q ≥ 10 통과율이 n=40 37.5 % · 115 27.0 % · 190 24.5 % 에 그쳐 승격 0.40 · 알람 1.6178 %(late 5.5944 %) 가 남는다(문턱 8 은 승격 0.85 · 0.5696 % 지만 2.0σ 꼬리를 조기에 승격 — 교정 2.0σ pass8 n=40 13.0 %). ② **관측 수명**: Q 기대값은 관측이 길어져도 그대로고 분산만 1/n 로 준다 — 2.0σ 의 pass8 은 n=40 13.0 → 65 8.0 → 115 5.0 → 190 2.0 % 로 식고, 2.5σ·3.0σ 는 8 을 거의 확실히 넘는다(78.5 % · 100 %). 37편은 **문턱을 관측 나이 n = t − (t_fz + 10) 이 쌓인 만큼 낮추면** 이른 체크의 오탐(2.0σ)은 막고 늦은 체크에서 2.5σ 승격을 열 수 있는지 잰다(같은 고정 시드 합성 스트림 · 실기 측정 아님).

① **단계 문턱 FSR** — 동결을 부른 계단(step_pred & phase ≠ 3 & qcl ≥ THR)이 phase 3 으로 들어간 체크에서 t_fz 를 적고, [t_fz+10, t) 관측으로 체크(25틱)마다 Δ·Q 를 잰다. 문턱은 **n < 65: Q ≥ 12.0 · 65 ≤ n < 115: Q ≥ 10.0 · n ≥ 115: Q ≥ 8.0**. 첫 체크는 n=40(p_safe 25 · 25틱 격자 · skip 10 이라 n=15 는 25 미만), 수명은 36편 그대로 200틱이라 못 넘으면 후보를 버린다. 정책: **FSR**(추천 · `S100RK_FSR_F1200`) · FSR2(12→8) · FSR3(10→8) · FSRH400(FSR + 수명 400틱) + 비교군 FS10(Q10) · FS(Q8) · FS12 · FSA · FS6 · P · S100RK. 36편 정책은 `S36.run_policy36` 위임(48/48 계약으로 같은 수치 확인). 승격 때의 n 과 적중 문턱(fs_promo_qreq → Q12/Q10/Q8 비율)을 함께 남긴다.

② **문턱표(200스트림 × 6세기 × 7관측 = 8,400점검)** — 0σ max 2.18(n=15) · q50 0.31(n=40) · 통과 0 %. 1.0σ max 3.98 · 1.5σ max 5.45 · 통과 0 %. **2.0σ q50 6.05 · pass8@40 13.0 · pass10@40 0.5** · 단계 문턱 통과율 n=40/65/90 **0.0/0.0/0.0** → 115 5.0 · 140 4.0 · 190 2.0 %. **2.5σ q50 9.21** · 통과율 8.5/31.5/28.0/**76.5**/78.5/78.5 %. **3.0σ q50 13.39 · q05 10.2** · 통과율 **72.0**/99.0/99.0/**100.0**/100.0/100.0 %. 문턱을 늦게 낮추면 2.0σ 는 n=115 안에 5 % 만 넘고(조기 Q8 이면 13.0 %), 2.5σ 는 Q8 이 되는 n=115 에 76.5 % 가 넘는다.

③ **단일 계단(2.0/2.5/3.0σ 영구 · t1 ∈ [1800, 2200))** — **2.5σ: 3.0656/11.6667 → FS10 1.6178/5.5944(승격 0.40 · 동결 18.23 % · 887.3틱) → FSR 0.808/1.8944(승격 0.77 · n 115 · 지연 125 · Q 9.35(8.02~14.55) · Q12 0.07 · Q10 0.25 · Q8 0.45 · 동결 8.59 % · 589.1틱)** · FS 0.5696/1.2222(0.85) · FSR2 0.8409 · FSR3 0.7819 · FSRH400 0.7167/1.4333(0.82). 3.0σ: FS10 0.7775/0.9 → **FSR 0.7678/0.7056(승격 1.0 · n 40 · Q12 0.67 · Q10 0.30 · Q8 0.03)** · FS 0.7225/0.7111 · FSR3 0.7355. 2.0σ: FS10 1.3696(승격 0) → **FSR 1.308(승격 0.03 · n 115 · Q8 0.03)** vs FS 1.1333(0.13) — 이른 문턱(Q12·Q10)에서 2.0σ 가 0.0 % 로 닫힌다.

④ **세기(gap 700 × 11정책)** — 3.0σ: S100RK 7.4210/22.4611 → P 1.7957/0.15 → FS10 1.6496/0.1778(승격 0.10) → **FSR 1.6312/0.1833(승격 0.15 · n 40 · q 10.24~14.78)** · FS 1.4728/0.1833(0.28) · FSR2 1.6330 · FSR3 1.6254 · FS12 = P · FSA 0.7543 · FS6 1.1783. 2.0σ: 2.9435/4.6833 → FS10 2.7149/4.3778 → FSR 2.6627/4.3056 · FS 2.4906. 1.5σ: 2.033 → FS10 1.9174 → FSR 1.8848/1.7389(det2 98.33) · FS 1.7127 · FS6 1.1149(det2 93.33) · FSA 0.2717(78.33). 1.0σ: S100RK 3.0725 → FS10 2.7196(det2 96.67) → FSR 2.6938(det2 **95.0**) · FS 2.3047(90.0) · FS12 3.0736(100.0) · FS6 1.1228(73.33) · FSA 0.2373(45.0). FSR 은 네 세기 4/4 에서 FS10 보다 낮다 — 대가는 1.0σ det2 96.67 → 95.0(60스트림 중 1곳).

⑤ **큰 계단 경계(3.0σ × gap 300~1,500 × 8정책)** — gap 1,300 P 8.1308/25.7667(승격 0) → **FSR 1.6935/0.2056(승격 1.05 · n 40 · q 10.35~19.85 · Q12 0.7 · Q10 0.3)** · FS10 1.7388/0.1833 · FS 1.5406/0.1944 · FSR2 1.737/0.2111 · FSR3 1.6605/0.2056 · FSRH400 1.6609/0.2. gap 1,400 FS10 1.8801/0.4167 → FSR 1.8301/0.1889 · gap 1,500 1.8714/0.65 → **1.7228/0.0944**. gap 1,200 FS10 2.4851/1.8056 → FSR 2.4232/1.6(승격 0.08 · n 115 · q 8.8) · FS 2.2149/1.6. gap 300·600·700·1,000·1,100 FSR 1.9083·1.7663·1.6312·1.929·1.779(FS10 2.0·1.8569·1.6496·2.0072·1.8304). 300~1,100 평균 S100RK 6.0884 · P 1.9011 · FS10 1.8617 → **FSR 1.8066** · FS 1.7343 · 13 gap 평균 1.9024 → 1.8407. 13 gap 중 **12 승 1 패** — 패는 gap 500 1.8833 vs 1.8819(+0.0014 %p · n=115 Q8 승격 0.03 몫).

⑥ **되돌림(800틱 뒤 원래대로 · gap 700)** — 3.0σ: S100RK 6.9844/5.9607 · P 6.5105/15.7575(재무장 20.0) → FS10 2.3373/1.0759(승격 0.67 · 재무장 76.7) → **FSR 2.1239/0.8575(승격 0.90 · 재무장 78.3 · Q12 0.48 · Q10 0.20 · Q8 0.02)** · FS 1.9895/0.8557 · FSR2 2.1583 · FSR3 2.1011/0.8593. 2.0σ: S100RK 2.5337 · P 2.7232/1.2467 → FS10 2.6877/1.2486(승격 0.02) → **FSR 2.6062/1.2467(승격 0.07)** · FS 2.3877/0.8831.

⑦ **폐루프 8시나리오 · 동결 중 분산 3시나리오 × 8정책** — null 0.1355 · drift_002 0.2395 · drift_004 0.9442 · var_drift 0.2797 은 8정책 모두 같다(승격 0). step 1.3264 → FS10 1.2841(0.02) → **FSR 1.2312(0.05 · n 115)** · FS 1.1522 · FSR3 1.1888. step_clear FS10 1.0884/0.2646 → **FSR 1.1116/0.4277(재무장 95.0 → 90.0 — 알람이 오른 행)** · FS 0.9917/0.4712. drift_step S100RK = P 1.3391(96.67) · FS10 1.3826(96.67) → **FSR 1.408(96.67 · n 65 · 승격 0.90)** · FS 1.4225(95.0). step_two 2.5489/4.3 → FS10 2.4391/4.2833 → **FSR 2.3428/4.05(0.12 · n 115)** · FS 2.1833/3.6333. 폐루프 8행 승 2(step · step_two) · 무 4 · 패 2(step_clear · drift_step). 분산: var_step 1.4862 → FS10 1.4(0.03) → **FSR 1.3772(0.05 · n 65)** · FS 1.2058 · var_step_3 5.2366 → FS10 0.8536(0.97) → **FSR 0.7975(1.0 · n 40 · Q12 0.83)** · FS 0.7826 · FSR3 0.7851 · var_step_g700 1.9225 / P 1.9848/2.4778 → FS10 1.9478/2.4944 → **FSR 1.9083/2.45(0.05)** · FS 1.8279.

| 갈래 | 무엇을 쟀나 | 실측 (2026-12-30, Linux x86_64 · 4 vCPU · CPython 3.12.16 · numpy 2.5.4 · 고정 시드 291001+ · 합성 스트림 · 조각 887.43 s) |
|---|---|---|
| 문턱표 | 200스트림 × 6세기 × 7관측 | 2.0σ **0.0/0.0/0.0**/5.0/4.0/2.0(pass8@40 13.0) · 2.5σ 8.5/31.5/28.0/**76.5**/78.5/78.5 · 3.0σ **72.0**/99.0/99.0/**100.0**/100.0/100.0 |
| **단일 계단 2.5σ** | 8정책 | FS10 1.6178/5.5944(승격 0.40) → **FSR 0.808/1.8944(승격 0.77 · n 115 · Q8 0.45)** · FS 0.5696/1.2222 · FSRH400 0.7167/1.4333 |
| 단일 2.0σ · 3.0σ | 8정책 | 2.0σ FS10 1.3696(0) → FSR 1.308(0.03) vs FS 1.1333(0.13) · 3.0σ 0.7775 → **0.7678/0.7056**(1.0 · n 40) |
| 세기(gap 700) | 4세기 × 11정책 | 3.0σ 1.6496 → 1.6312 · 2.0σ 2.7149 → 2.6627 · 1.5σ 1.9174 → 1.8848 · 1.0σ 2.7196 → 2.6938(det2 95.0 vs 96.67) · 4/4 승 |
| **큰 계단 경계** | 3.0σ × gap 300~1,500 | 1,300 **1.7388/0.1833 → 1.6935/0.2056** · 1,400 0.4167 → 0.1889 · 1,500 0.65 → 0.0944 · 300~1,100 평균 1.8617 → 1.8066 · 12 승 1 패 |
| 되돌림 | 800틱 뒤 원래대로 | 3.0σ FS10 2.3373/1.0759 → **FSR 2.1239/0.8575**(재무장 78.3) · 2.0σ 2.6877 → 2.6062 |
| 폐루프 | 8시나리오 × 8정책 | 조용한 4 그대로 · step 1.2841 → 1.2312 · step_two 2.4391 → 2.3428 · step_clear 1.0884 → 1.1116 · drift_step 1.3826 → 1.408 |
| 동결 중 분산 | 3시나리오 × 8정책 | var_step 1.4 → 1.3772 · **var_step_3 0.8536 → 0.7975** · var_step_g700 1.9478 → 1.9083 |
| **33행 종합** | 6갈래 × 정책 | FSR vs FS10 **승 26 · 무 4 · 패 3** · 평균 1.6520 → **1.5815** (FS 1.4721 · FSR2 1.5893 · FSR3 1.5754 · FSRH400 1.5703) |
| 게이트 | `gate37.py` 8섹션 | **48/48 GREEN** · 단위 테스트 20개 |

핵심 교훈: ① **문턱은 시간의 함수로 둘 수 있다** — 관측 나이 n 에 따라 Q12 → Q10 → Q8 로 낮추면 2.0σ 꼬리는 이른 체크(Q12·Q10)에서 0.0 % 로 닫히고(교정), 2.5σ 는 Q8 이 되는 n=115 에 76.5 % 가 넘어 단일 2.5σ 알람이 1.6178 → 0.808 %(late 5.5944 → 1.8944 %) 로 반으로 준다(승격 0.40 → 0.77). ② **고정 문턱 FS10 보다 33행 중 26행이 낮고 3행만 높다** — 평균 1.6520 → 1.5815 · 큰 계단 1,300~1,500 · 되돌림 3.0σ · var_step_3 이 모두 내려간다. ③ **FS(Q8) 와의 차이를 지키는 것은 이른 체크다** — FS 는 33행 모두 알람이 더 낮지만(평균 1.4721) 2.0σ 승격이 13 %(교정 n=40)이고 단일 2.0σ 알람 1.1333 · 1.0σ det2 90.0 이다. FSR 은 2.0σ 승격 0.03 · det2 95.0 으로 그 끝을 지키면서 2.5σ 이득의 77 % 를 가져온다. ④ **수명 400틱(FSRH400)은 거의 무익** — 단일 2.5σ 0.7167 까지 내려가지만 평균 이득 0.011 %p 에 gap 400 에서 n=390 Q8.49 승격 0.15 가 생긴다. ⑤ 남은 비용 — step_clear 1.0884 → 1.1116 · drift_step 1.3826 → 1.408(알람이 오른 두 행, +0.0254 %p 이하) · 1.0σ det2 96.67 → 95.0 · gap 500 +0.0014 %p. 한계: 합성 AR(1) φ=0.3 스트림이고 12/10/8 문턱과 n=65/115 경계는 이 스트림의 교정표에서 고른 값이라 φ · 상관 구조가 바뀌면 다시 잡아야 한다. 기준선 게이트 48/48 · 단일 2.5σ 0.808 % · 33행 평균 1.5815 %.

## 97. 다중 노드 CAN NM 경합과 NM PDU 페이로드 비트 검증 — 4-way 경합·AWB/RMR/소스 ID/길이·REC 오류 수동 (차량 SW QA #30)

```bash
python3 experiments/vehicle_sw/nm_contention/nm_contention_sim.py --json reports/vehicle-sw-nm30/run.json
python3 experiments/vehicle_sw/nm_contention/gate_nm30.py --from-json reports/vehicle-sw-nm30/run.json \
    --gate-json reports/vehicle-sw-nm30/gate.json --txt reports/vehicle-sw-nm30/gate-run.txt   # 2,333/2,333 PASS
python3 -m pytest tests/unit/test_nm_contention.py -q                                          # 121 passed
```

29편의 가상 NM 노드 한 대(감독 노드 + 피어)를 **노드 4개가 한 버스에서 중재로 NM PDU 를 주고받는 합성 CAN NM 버스**로 넓히고, NM PDU 8바이트(바이트 0 소스 ID · 바이트 1 제어 비트 벡터 RMR·AWB·PNI·예약 bit3~7 · 길이 8)의 비트를 검증한다. 합성 NM CAN ID `0x400 + 슬롯 × 0x10 + (주소 & 0x0F)` 라 슬롯 0(A)→3 이 우선순위다. 같은 스텝에 송신을 요청한 노드가 여럿이면 슬롯이 가장 낮은 노드가 이기고, 진 노드는 `ARB_LOST` 를 남기고 다음 스텝에 다시 시도한다(성공할 때까지 주기 마감 500 ms 를 미루지 않는다). 이긴 노드의 프레임을 나머지 노드가 같은 스텝에 수신해 타임아웃(1,500 ms)을 갱신하고 REC 를 1 깎으며, BS·PBS 면 수동 기동(RM)으로 깨고 NO·RS 에서 RMR=1 을 받으면 RM 으로 재진입한다. 수신 오류 버스트(RX_ERR) 1회 = 4건 × REC +8 = +32 · TEC > 127 또는 REC > 127 이면 ERROR_PASSIVE · 성공 송신 TEC -1 · 성공 수신 REC -1 이다(BUS_OFF 없음). 결함 16종은 도메인 4개 — CONTEND 4종 · WAKE 3종 · PAYLOAD 5종 · RXERR 4종 — 이고, 의도된 한계 1종 `bus_load_sample_unobservable` 이 있다.

① **경합은 4-way 에서 6패배** — 전 노드 동시 기동(스텝 7 `NET_REQ_ON mask=0F`)이면 스텝 7 에 A 가 이기고 B·C·D 가 `ARB_LOST`(3), 8 에 B(2), 9 에 C(1), 10 에 D(0) — 4스텝 만에 프레임 4개와 중재 패배 6건이 나온다. A 만 기동하면 스텝 7 에 A 의 능동 기동 프레임(`cbv=03`, RMR=1 AWB=1)에 피어 3개가 수동 기동하고 스텝 8·9·10 에 3-way 경합(3패배)이 된다. 정상 전체 타임라인 1회에 조작 72개 · 중재 패배 66건 · NM_TX 290건(awb=1 32건 · rmr=1 85건) · NM_RX 870건이다.

② **탐지 지연 0 ms 10종 · 100 ms 2종 · 300 ms 1종 · 500 ms 1종 · 600 ms 2종** — `arb_lost_not_retried` 는 스텝 7 에 패배한 3노드가 주기를 넘겨 스텝 8 에 아무도 송신하지 않아 다음 스텝(800 ms)에 갈리고, `awb_sticky` 는 스텝 6 의 두 번째 A 프레임(RM)부터, `rmr_bit_stuck_rs` 는 스텝 13 의 첫 RS 프레임(B)부터, `rec_not_decrementing` 은 스텝 13 의 첫 성공 수신(REC 159 vs 160)부터 갈린다. `rec_passive_not_entered` 는 4번째 버스트ে REC 128 로 기준만 ERROR_PASSIVE 가 되는 스텝 10 에 드러난다.

③ **RS 의 RMR=1 하나가 버스 전체를 RM 으로 되돌린다** — 기준은 스텝 13 에 모든 노드가 RS 로 내려가 B 프레임이 `cbv=00` 인데, 결함은 B 프레임이 `cbv=01` 이라 RS 의 A·C·D 가 그 자리에서 RM 으로 재진입한다(RM_REENTER 3). 다음 스텝부터 A·C·D 가 3-way 경합하고 그 RM 프레임(RMR=1)을 받은 B 가 다시 RM 으로 재진입해 16스텝 내내 경합 파동이 반복된다(스텝 13~28 16행 · 재진입 12건 · 중재 패배 66 → 82/시행 · 타임아웃 0 유지(RM 프레임이 RS 타임아웃을 계속 갱신)).

④ **REC 160 과 성공 수신 3번 = 157** — RX_ERR 5버스트로 REC 32·64·96·128(스텝 10 PASSIVE)·160 이 된다. 스텝 12 에 깨어나 피어 3개 프레임을 받으면 REC 가 159·158·157 로 깎이는데, `rec_not_decrementing` 은 160 에 머문다. `rx_error_counts_tec` 는 같은 160 이 REC 가 아니라 TEC 로 쌓여 `ERR_PASSIVE tec=128` · TEC 160 이 된다.

| 갈래 | 무엇을 쟀나 | 실측 (2026-12-30, Linux x86_64 · 4 vCPU · CPython 3.12.16 · 고정 시드 20261253 · 합성 시뮬레이션 · 약 28초) |
|---|---|---|
| 정상 3갈래 | 오탐 · 조작 · 체크포인트 | **0/600 (0.0 %, 상한 0.6362 %)** · 조작 28,800 · 체크포인트 244,800 · ARB_LOST 26,400 · NM_TX 116,000(awb=1 12,800 · rmr=1 34,000) · NM_RX 348,000 · ERROR_PASSIVE 1,600 |
| 탐지 16종 | 탐지·격리·복구 · 이벤트 | **3,200/3,200 (100.0 %, 하한 99.8801 %)** · 격리 3,200 · 복구 3,200 · 이벤트 47,800 · 시행당 1~22건 |
| CONTEND 4종 | 탐지 지연 · 이벤트/시행 | `arb_lost_not_retried` 100 ms·18 · `arb_winner_highest_id` 0·18 · `arb_lost_counts_tec` 0·22 · `arb_collision_allowed` 0·19 |
| WAKE 3종 | 탐지 지연 · 이벤트/시행 | `awb_missing` 0·1 · `awb_sticky` 500·4 · `passive_wake_sets_awb` 100·3 |
| PAYLOAD 5종 | 탐지 지연 · 이벤트/시행 | `rmr_bit_missing` 0·5 · `rmr_bit_stuck_rs` 600·16 · `src_id_wrong` 0·18 · `reserved_bits_nonzero` 0·18 · `payload_len_short` 0·18 |
| RXERR 4종 | 탐지 지연 · 이벤트/시행 | `rx_error_not_counted` 0·22 · `rx_error_counts_tec` 0·22 · `rec_passive_not_entered` 300·19 · `rec_not_decrementing` 600·16 |
| 한계 1종 | 표본 vs 관측 | **0/200 (상한 1.8845 %)** · 부하 표본 4,800(시행당 24) · 관측 변화 0 |
| 대조 | 같은 시드 정상 대조 | **0/3,400 (상한 0.1129 %)** · 시행 다이제스트 200개 모두 다름(시나리오 17종 서로 다른 다이제스트) |
| 카운터 합계 | 기준 → 결함 | ARB_LOST 224,400 → 230,400 · NM_TX 986,000 → 981,800 · NM_RX 2,958,000 → 2,945,400 · RM 재진입 0 → 3,600 · 타임아웃 0 → 400 · ERROR_PASSIVE 13,600 → 13,200 · NM_TX rmr=1 289,000 → 290,400 · awb=1 108,800 → 109,000 · 수동 기동 122,400 → 122,800 · 반복 종료 231,200 → 233,200 |
| 게이트 | `gate_nm30.py` 5그룹 | **2,333/2,333 PASS** · model 193 · normal 158 · scenario 1,856 · contract 100 · replay 26 · 단위 테스트 121개 |

핵심 교훈: ① **중재 패배는 출력으로만 보인다** — 패배 노드의 재시도 여부는 상태 키(NM 상태·오류 상태·TEC·REC·요청)에 흔적을 남기지 않고 그 스텝의 출력 줄(`ARB_LOST`·`TX`)에만 드러나므로 프레임 출력을 관측에 넣어야 잡힌다. ② **AWB 는 첫 프레임 한 번만** — 수동 기동에 AWB=1 을 세우는 결함과 활성 기동 비트를 지우지 않는 결함은 같은 비트 차이지만, 최근 `WAKE ... passive` 이력이 있는지를 같이 보면 갈린다. ③ **소스 ID·예약 비트·길이는 한 바이트안에서도 다음 노드의 동작을 바꾸지 않는다** — `src_id_wrong`·`reserved_bits_nonzero`·`payload_len_short` 는 NM 상태·카운터가 기준과 같아 상태만 보면 놓치고, 감독관의 프레임 비트 대조가 잡는다. ④ **RMR=1 은 RS 에서도 버스를 깨운다** — 비트 하나가 RM 재진입을 불러 경합 파동과 타임아웃까지 만든다(기준 타임아웃 0 → 결함 400). ⑤ **REC 는 쌓는 것만큼 깎이는 것을 봐야 한다** — 5버스트 160 에서 성공 수신 3번이면 157, 깎이지 않으면 160 에 남는다.

## 98. 중앙값 로버스트 배경 산포 + 이른 열람 앵커(Pocock) — B5 4.17 → 89.50 % · G2 여유 0.06 → 0.75 %p · EB_X_ACDGLRS_AR_RA_RM 7/8 (무선 FW QA #35)

```bash
python3 experiments/wireless/day35/robust_early.py --reps 30000 --only scn --json reports/wireless-day35/part_scn.json
python3 experiments/wireless/day35/robust_early.py --reps 30000 --only prof,drift --json reports/wireless-day35/part_prof_drift.json
python3 experiments/wireless/day35/robust_early.py --reps 30000 --only burst,ramp --json reports/wireless-day35/part_burst_ramp.json
python3 experiments/wireless/day35/robust_early.py --reps 30000 --only sw_a --json reports/wireless-day35/part_sw_a.json
python3 experiments/wireless/day35/robust_early.py --reps 30000 --only sw_b --json reports/wireless-day35/part_sw_b.json
python3 experiments/wireless/day35/robust_early.py --reps 30000 --only sw_c --json reports/wireless-day35/part_sw_c.json
# 여섯 조각을 run.json 으로 합친 뒤
python3 experiments/wireless/day35/gate35.py --from-json reports/wireless-day35/run.json \
    --json reports/wireless-day35/gate.json --txt reports/wireless-day35/gate-run.txt   # 62/96칸 · 0/12 GREEN · 계약 16/16
python3 -m pytest tests/unit/test_robust_early.py -q                                    # 24 passed
```

#34 의 7/8(`EB_X_ACDGLRS_AR_RA`)에서 남은 빨간 칸은 savings(10.20 %) 하나, 맨 아래 칸은 B5(3개 지표 급성 5 % 회귀, 4.17 %)·G2 여유 0.06 %p 였다. #35 는 **수준 돌출 인정의 배경 산포 두 개(시간 `yt` · 교차 `yc`)를 후보를 뺀 11열의 중앙값**으로 바꾸고(같은 비율 격자 i.i.d. 앙상블에서 q99 재보정) **배경 수준 문턱을 1.0 → 0.75 %** 로 낮췄으며, **0.5 % 격자에서 소비 곡선만 Pocock(또는 Kim–DeMets 1.5·2.0)으로 바꾼 이른 열람 앵커 경계표**를 열람 2..6 에 겹쳤다(직전 열람에서도 같은 열이 수준 돌출 인정일 때만 — 지속 조건). B5 가 안 잡힌 까닭은 #22 `cross_dispersion_excl` 의 trim=1 평균(9열)이 회귀 열 둘 중 하나를 남겨 교차 산포를 부풀리기 때문이다(열람 6: `yc` 조건 통과 0.2 % vs `yt` 99.3 % · `own` 96.1 % · `bg` 97.9 %).

| 무선 #35 (30,000회 · 시드 20261223+ · 합성 스트림) | #34 RA | **RM (추천)** | RM_EA (이른 앵커) | 기준 |
|---|---|---|---|---|
| α edge G1 | 0.22 | 0.22 | 0.25 | ≤ 2.5 % |
| α norm G0 | 0.23 | 0.23 | 0.35 | ≤ 1.0 % |
| α drift G2 | 2.44 | **1.75** | 2.53(표시 2.5) | ≤ 2.5 % |
| α burst G3 | 1.12 | 1.17 | 2.22 | ≤ 2.5 % |
| miss 급성 B1 | 1.49 | 1.37 | 1.23 | ≤ 5 % |
| miss 점진 B4 | 5.07 | 4.72 | 4.79 | ≤ 10 % |
| 오귀인 B3 | 0.29 | 0.33 | 0.75 | ≤ 5 % |
| savings | 10.20 ✗ | 12.34 ✗ | 18.23 ✗ | ≥ 20 % |
| 점수 | 7/8 | **7/8** | 7/8 | |

① **B5 4.17 → 89.50 % (+85.33 %p) · 평균 런 741.3 → 593.8** — 중앙값 교차 산포가 회귀 열 둘을 무시한다(열람 6 회귀 열 통과 0.2 → 92.7 %). B1 98.63 · B4 95.28 · B2 77.77. ② **배경 수준 문턱 1.0 %(#34 값)로는 G2 3.65 % 빨간불**(BG100 6/8 · B5 96.15) — 0.75 % 가 드리프트 스트림을 수준 인정에서 빼 G2 를 1.75 %(여유 0.75 %p)로 지킨다. 0.5 % 는 너무 조여 B1 91.03 · B4 78.58 · B5 23.38. ③ **이른 앵커(0.5 % Pocock `[3,4,4,5,5,6,9,12]` · ρ 최상단 `[4,6,7,11,14,18,30,53]` · Kim–DeMets 1.5 `[4,4,5,5,6,7,9,12]` · 2.0 `[4,5,5,6,6,7,9,11]`)**: 절감 12.34 → 18.23 %(+5.89 %p · B1 평균 런 426.8 → 322.7 · B5 593.8 → 461.7 · 이른 앵커 스트림 B1 64.2 % · B5 65.1 %) 지만 G2 2.53(한계선) · G3 2.22. 지속 조건을 빼면 절감 25.14 지만 G2 4.89 · G3 7.25(6/8). KD2 이른 곡선은 G2 2.23 · G3 1.68 · 절감 17.28, 열람 ≤3 은 G2 2.12 · G3 1.27. ④ **게이트 12규칙 62/96칸 · 0/12 GREEN · 7/8 셋(RA · RM · RM_EA) · 6/8 하나(AR) · 5/8 다섯** · i.i.d. 30/36 · 비정상 32/60 · 계약 16/16 · 단위 테스트 24개. ⑤ 스윕: 범위 off B5 3.99 → both 89.50 · q995 B5 92.79 · 드리프트 σ0.30 2.06(= #34 2.06) · 버스트 λ0.30 2.69(= 2.69) · 램프 8 % 95.38(#34 95.00) · 12 % 99.06. ⑥ 참고 행: RM_YC 7/8(89.41) · RM_TRIM2 7/8(85.68) · RM_Q95 7/8(76.46) · EA_U4 7/8(17.26) · KD15 7/8(17.60).

핵심 교훈: **중앙값은 G2 를 먼저 엿본다** — 중앙값만 씌우면 B5 가 96 % 로 오르지만 G2 도 2.44 → 3.65 로 오른다(드리프트에서도 위쪽 절반을 버려 조용 조건이 풀린다). **배경 수준 문턱을 0.75 % 로** 내려 드리프트 스트림을 수준 인정에서 빼면 둘 다 잡힌다. **이른 앵커는 지속 조건과 함께** — 같은 열이 직전 열람에서도 수준 돌출 인정을 받았을 때만 겹치면 G2 이른 앵커가 11.3 → 1.3 % 로 줄고 G3 7.25 → 2.22. 8/8 은 아직이다 — savings 20 % 와 G2 2.5 % 사이의 맞바꿈이 남았다.

## 99. 동결 시작 문의 연속 확인 — 문턱을 넘은 체크가 K회 연속이어야 승격 · 2.5σ 0.808 → 0.7236 % · 33행 평균 1.5724 (로봇 QA #38)

37편 `FSR`(관측 나이 n 에 따라 Q12→Q10→Q8)은 체크 한 번이 문턱을 넘으면 곧바로 승격했다. 그래서 2.0σ 꼬리를 막으려 n < 115 를 Q10·Q12 로 묶어 두어 2.5σ 승격이 n=115 에서야 열렸고(지연 125틱), 문턱을 Q8 로 낮추면(Q8 고정 FS) 2.0σ 승격이 0.13(교정 15.0 %)으로 늘었다. 38편은 **동결 시작 문에 연속 확인(persistence)을 달았다** — 문턱 이상을 K회 잇달아 넘어야 승격하고, 한 번이라도 못 넘으면 줄기를 0으로 되돌린다(`fs_confirm`, 수명 200틱).

- `FSC3` (추천 · `S100RK_FSC3_F1200`) — Q8 고정(n≥40) + 연속 2회 · 첫 승격 기회 n=65
- `FSC` — (40→10 · 90→8) + 연속 2회 · `FSC1` — 37편 문턱(12→10→8) + 연속 2회 · `FSC65` — (40→10 · 65→8) + 연속 2회 · `FSCK3` — FSC + 연속 3회
- 비교군: `FSR`(37편) · `FS10` · `FS` · `FSR2` · `FS12` · `P` · `S100RK`

| 로봇 #38 (고정 시드 291001+ · 합성 스트림 · 실기 아님) | FS10 | FSR | **FSC3 (추천)** | FS |
|---|---|---|---|---|
| 단일 2.5σ 알람 / late % | 1.6178 / 5.5944 | 0.808 / 1.8944 | **0.7236 / 1.6889** | 0.5696 / 1.2222 |
| 단일 2.5σ 승격 · n · 지연 | 0.40 · – · 50 | 0.77 · 115 · 125 | **0.78 · 65 · 75** | 0.85 · – · 50 |
| 단일 2.0σ 알람(승격) | 1.3696(0.0) | 1.308(0.03) | **1.2493(0.07)** | 1.1333(0.13) |
| 단일 3.0σ 알람 / late % | 0.7775 / 0.9 | 0.7678 / 0.7056 | **0.7018 / 0.1444** | 0.7225 / 0.7111 |
| 세기 3.0σ · 1.0σ det2 % | 1.6496 · 96.67 | 1.6312 · 95.0 | **1.6116 · 93.33** | 1.4728 · 90.0 |
| 큰 계단 300~1,100 평균 | 1.8617 | 1.8066 | 1.8079 | 1.7343 |
| 되돌림 3.0σ · 2.0σ | 2.3373 · 2.6877 | 2.1239 · 2.6062 | 2.1899 · **2.5051** | 1.9895 · 2.3877 |
| 폐루프 step · step_two | 1.2841 · 2.4391 | 1.2312 · 2.3428 | **1.1851 · 2.2957** | 1.1522 · 2.1833 |
| 동결 중 분산 var_step / var_step_3 | 1.4 / 0.8536 | 1.3772 / 0.7975 | **1.2996** / 0.9438 | 1.2058 / 0.7826 |
| 33행 평균 · FSC3 vs FSR 승/무/패 | 1.6520 | 1.5815 | **1.5724 · 20/4/9** | 1.4721 |

① **교정(1,200스트림 × 6세기 × 8관측 = 9,600점검)** — 2.0σ pass8 n=40 13.0 → 65 8.0 → 90 6.0 → 115 5.0 → 140 4.0 → 165 3.5 → 190 2.0. 수명 200틱 안 승격 확률은 2.0σ **FS 15.0 → FSC3 8.0 %**(FSR 6.0 · CONF K1 7.0 → K2 5.0 → K3 4.0 · FSR K2 4.0 · CONF65 K2 6.0), 2.5σ FS 87.0 → FSC3 83.0(FSR 82.5 · CONF K1 84.5 → K2 81.5 → K3 78.5), 3.0σ 전부 100.0. ② **단일 계단** — 2.5σ 0.808/1.8944 → **0.7236/1.6889**(동결 8.59 %·589.1틱 → 8.35 %·520.2틱 · q 중앙 9.35 → 9.26), 2.0σ 1.308 → 1.2493(승격 0.03 → 0.07 · 스트림 6.7 % · n 77.5), 3.0σ 0.7678/0.7056 → 0.7018/0.1444. ③ **세기 gap 700**: 3.0σ 1.6496 → 1.6312 → 1.6116 · 2.0σ 2.7149 → 2.6605 · 1.5σ 1.9174 → 1.8652 · 1.0σ 2.7196(det2 96.67) → 2.6587(det2 **93.33** — 검출이 조금 떨어졌다). ④ **경계 3.0σ**: 1,200 2.4851 → 2.3707 · 1,400 1.8801/0.4167 → 1.8366/0.1611 · 1,500 1.8714/0.65 → 1.7645/0.0944 · 300~1,100 평균 1.8617 → 1.8079(FSR 1.8066) · 13 gap 중 12 승 1 패(gap 1,300 1.8040 vs 1.7388). ⑤ **되돌림**: 3.0σ 2.3373/1.0759 → 2.1899/0.8322(재무장 76.7 → 81.7 · 재무장 425.0틱 · FSR 2.1239/0.8575 보다 0.066 높다) · 2.0σ 2.6877 → 2.5051/0.9916. ⑥ **폐루프**: 조용한 4 그대로 · step 1.2841 → 1.1851(fs 0.07 · n 77.5) · step_clear 1.0884 → 1.0833(post_clear 0.2646 → 0.5014 · 재무장 95.0 → 85.0) · drift_step 1.3826 → 1.4062(det 95.0) · step_two 2.4391/4.2833 → 2.2957/3.9278 — FSC3 vs FSR 4승 0패. ⑦ **동결 중 분산**: var_step 1.4 → 1.2996 · var_step_3 0.8536 → 0.9438(오른 행) · var_step_g700 1.9478/2.4944 → 1.8634/2.4389. ⑧ **33행 종합**: FSC3 vs FSR 승 20 · 무 4 · 패 9 · 평균 1.6520 → 1.5815 → 1.5724(FS 1.4721) · FSC3 vs FS10 26/4/3 · **FSC vs FSR 승 2 · 무 9 · 패 22(1.6079)** · FSC1 1.6196 · FSC65 1.5915. ⑨ **게이트 47/47 GREEN**(setup 6 · calib 8 · strength 6 · bnd 7 · single 6 · revert 4 · loop 6 · varf 4) · 단위 테스트 22개.

핵심 교훈: **연속 확인은 문턱을 낮출 수 있게 해 주지만, 문턱을 단계로 나누면 이득이 사라진다.** Q10→Q8 단계 문턱을 유지한 채 연속 2회를 요구한 FSC 는 2.5σ 승격이 Q8 문턱의 두 번째 체크(115틱)에서야 이뤄져 FSR 보다 나빴고(FSC vs FSR 승 2·패 22), 연속 3회(FSCK3)는 더 늦었다. **문턱은 Q8 하나로 두고 두 번 연속을 요구하면**(FSC3) 2.0σ 승격 기회가 FS 의 15.0 % → 8.0 % 로 줄면서 2.5σ 승격은 n=65(지연 75틱)로 앞당겨졌다. 대가는 1.0σ det2 95.0 → 93.33 · gap 1,300 · var_step_3 · 되돌림 3.0σ.

```bash
python3 experiments/physical_ai/day38/fs_confirm.py --json reports/physical-ai-day38/run.json --only cal
python3 -m pytest tests/unit/test_fs_confirm.py -q
```

---

[PokéWorld](https://sisyphm.com/pokeworld-page/)(서울대 박재식 교수 연구실)의 Control·Persistence·Events 및 Paired Rollout 평가 축 아이디어를 참고해 설계

## 100. CAN FD 프레임 감독 — BRS·ESI·CRC-17/21·스터프 카운트·고정 스터프·DLC 패딩 결함 주입 · 3,000/3,000 · 오탐 0/600 (차량 SW QA #31)

```bash
python3 experiments/vehicle_sw/canfd_supervision/canfd_frame_sim.py --json reports/vehicle-sw-canfd31/run.json
python3 experiments/vehicle_sw/canfd_supervision/gate_canfd31.py --from-json reports/vehicle-sw-canfd31/run.json \
    --gate-json reports/vehicle-sw-canfd31/gate.json --txt reports/vehicle-sw-canfd31/gate-run.txt   # 493/493 PASS
python3 -m pytest tests/unit/test_canfd_frame.py -q                                                # 32 passed
```

30편의 CAN NM 프레임 비트 검증과 달리, 31편은 **CAN FD 프레임 한 개의 구조 자체**(SOF·11비트 ID·RRS·IDE·FDF·res·BRS·ESI·DLC→길이·동적 스터프·스터프 카운트 그레이 3비트 + 짝수 패리티·CRC-17/21·고정 스터프·패딩·롤링 카운터·프레임 시간)를 표준 라이브러리만으로 합성하고 수신 감독기가 어느 검사에서 잡는지 쟀다. DLC→길이 표(0~8 → 0~8바이트 · 9~15 → 12·16·20·24·32·48·64바이트)와 CRC 입력 규칙(동적 스터프 포함 · 스터프 카운트 4비트 포함 · 고정 스터프 제외 · 초기값 최상위 비트만 1)을 ISO CAN FD 구조대로 두었다. 공개 참조 벡터(ID `0x5AA` · 8바이트 `0xFF` · BRS=1 → CRC-17 `0x6BD` · 스터프 12개 · 스터프 카운트 `1100` · 스터프 포함 98비트)를 게이트가 대조한다. 메시지 4종(0x210 8B DLC 8 BRS 0 · 0x221 13B→DLC 10 16B 패딩 3 BRS 1 · 0x232 24B→DLC 12 BRS 1 CRC-21 · 0x243 30B→DLC 13 32B 패딩 2 CRC-21)이 100 ms 격자 24스텝(2,400 ms) 타임라인에 0x210 만 스텝당 2프레임으로 송신된다(전체 120프레임/시행). 결함 창은 스텝 6~16(600~1,700 ms), 스텝 18 RESET(TEC 0), 위반 뒤 300 ms 래치.

| 갈래 | 무엇을 쟀나 | 실측 (2027-01-02, Linux x86_64 · 4 vCPU · CPython 3.12.16 · 고정 시드 20270102 · 합성 시뮬레이션 · 약 72초) |
|---|---|---|
| 정상 3갈래 × 200 | 오탐 · 프레임 | **0/600 (0.0 %, 상한 0.6362 %)** · 전체 순환 24,000 · CRC-17 경계 14,400 · CRC-21+패딩 9,600 = **48,000프레임** |
| 결함 15종 × 200 | 탐지 · 위반 | **3,000/3,000 (100.0 %, 하한 99.8721 %)** · 위반 39,827프레임 · 시행당 120프레임 |
| CRC 4종 | 1차 사유 · 탐지 중앙 | `crc17_corrupt` CRC_MISMATCH·610.577 ms · `crc21_corrupt` CRC_MISMATCH·630.638 · `crc_poly_wrong` CRC_MISMATCH·630.635 · `crc_width_short` FORM_ERROR·630.580(형식·고정 스터프·CRC 세 사유) |
| 스터프 4종 | 1차 사유 · 탐지 중앙 | `stuff_count_off` STUFF_COUNT_MISMATCH·610.666 · `stuff_count_parity` STUFF_PARITY_ERROR·630.600 · `stuff_bit_wrong` STUFF_ERROR·671.130 · `fixed_stuff_flip` FIXED_STUFF_ERROR·610.548 |
| 제어 4종 | 1차 사유 · 탐지 중앙 | `brs_lost` BRS_MISMATCH·671.083(+FRAME_TOO_LONG 664 µs > 300 µs) · `brs_unexpected` BRS_MISMATCH·600.624 · `esi_missed_passive` ESI_MISMATCH(기대 시각 1,430.659 · 최대 TEC 149) · `esi_false_passive` ESI_MISMATCH·600.748 |
| 길이 3종 | 1차 사유 · 탐지 중앙 | `dlc_understate` DLC_MISMATCH·670.656 · `padding_byte_wrong` PADDING_ERROR·610.500 · `counter_stuck` COUNTER_ERROR·630.567(복구 2,050.318) |
| 한계 1종 | 미탐지 상한 | **0/200 (상한 1.8845 %)** — `payload_out_of_range`(CRC 유효·카운터 정상인 범위 초과 신호값, 프레임 계층은 신호값을 보지 않는다) |
| 대조 | 같은 시드 정상 대조 | **0/3,200 (상한 0.1199 %)** — 결함만 끄면 위반 0 |
| 게이트 | `gate_canfd31.py` 7그룹 | **493/493 PASS** · setup 83 · vectors 72 · normal 19 · scenarios 286 · limit 9 · control 5 · totals 19 · 단위 테스트 32개 |

① **스터프 카운트 오계수는 CRC 가 못 잡는다** — 송신측이 스터프 개수를 +1 로 세어 그레이 코드를 잘못 보내도 CRC 는 전송한 스터프 카운트 4비트를 포함해 다시 계산되므로 일치한다(CRC_MISMATCH 0). `STUFF_COUNT_MISMATCH` 2,200건만이 잡는다. 패리티 비트 반전도 CRC 는 맞고 패리티 검사만 잡는다(둘 다 2,200). ② **CRC 폭이 짧으면 형식 오류가 먼저** — 24바이트(CRC-21 자리)에 17비트 CRC 필드를 보내면 수신기는 DLC 로 21비트를 기대하고 4비트 고정 스터프 경계가 밀려 `FORM_ERROR` 가 1차(2,200건)이고 CRC_MISMATCH·FIXED_STUFF_ERROR 가 함께 붙는다. ③ **BRS 를 잃으면 시간 예산도 넘는다** — 0x243(32바이트)의 정상 프레임은 211 µs(예산 300 µs)인데 BRS=0 이면 664 µs 로 늘어 BRS_MISMATCH 와 FRAME_TOO_LONG 이 2,200건씩 나온다. 반대로 8바이트 0x210 에 BRS=1 을 세우면 BRS_MISMATCH 만 잡힌다(시간은 오히려 짧아진다). ④ **ESI 는 TEC 거울로 잡는다** — 노드 B 두 메시지의 CRC 를 스텝 6~13 에 반전해 TEC 를 128까지 올린 뒤(CRC_MISMATCH 3,800건) 스텝 14~16 에 0x232 의 ESI 만 0 으로 묶으면 거울 TEC>127 이 ESI=1 을 기대해 ESI_MISMATCH 600건(시행당 3프레임)이 난다. ⑤ **패딩·카운터·DLC 는 CRC 가 유효해도 잡힌다** — 패딩 0x00 2,200 · 카운터 고정 2,400(창 밖 첫 프레임까지 1건 더) · DLC 12 2,200. ⑥ **프레임 계층의 한계** — CRC 가 유효하고 카운터·패딩·길이가 맞는 범위 초과 신호값은 0/200(상한 1.8845 %)으로 통과한다 — 신호 플라우지빌리티 검사는 이 감독기 밖이다.

핵심 교훈: ① **CRC 는 전송 오류용이고, 송신기 로직 오류는 별도 감독이 필요하다** — 스터프 카운트·패리티·BRS·ESI·DLC·패딩·카운터는 CRC 가 통과한 프레임에서 잡힌다. ② **CRC 입력에 스터프 비트와 스터프 카운트가 들어가는 것이 역설적으로 오계수를 가린다** — 송신기가 스터프를 잘못 세면 CRC 도 그 잘못된 값을 포함해 맞춰지므로 스터프 카운트 필드 자체를 받아쓰는 검사가 따로 있어야 한다. ③ **고정 스터프 비트는 계산을 막지 않고 구조를 지킨다** — 반전된 고정 스터프 비트는 CRC 값은 그대로 두고 FIXED_STUFF_ERROR 만 낸다. ④ **ESI 는 오류 카운터와 함께 봐야 한다** — ESI 비트만 보면 정상인지 거짓인지 모르지만 노드별 TEC 거울(버스 오류 +8 · 정상 −1 · RESET 0)과 대조하면 passive 누락과 거짓 passive 가 갈린다.

## 101. 늦은 열람 무이득 정지(futility stop) + KD2 이른 앵커 — 첫 8/8 · 절감 12.34 → 22.44 % (무선 FW QA #36)

```bash
python3 experiments/wireless/day36/futility_stop.py --reps 30000 --only scn --json reports/wireless-day36/part_scn.json
python3 experiments/wireless/day36/futility_stop.py --reps 30000 --only prof,drift --json reports/wireless-day36/part_prof_drift.json
python3 experiments/wireless/day36/futility_stop.py --reps 30000 --only burst,ramp --json reports/wireless-day36/part_burst_ramp.json
python3 experiments/wireless/day36/futility_stop.py --reps 30000 --only sw_a --json reports/wireless-day36/part_sw_a.json
python3 experiments/wireless/day36/futility_stop.py --reps 30000 --only sw_b --json reports/wireless-day36/part_sw_b.json
python3 experiments/wireless/day36/futility_stop.py --reps 30000 --only sw_c --json reports/wireless-day36/part_sw_c.json
# 여섯 조각을 run.json 으로 합친 뒤
python3 experiments/wireless/day36/gate36.py --from-json reports/wireless-day36/run.json \
    --json reports/wireless-day36/gate.json --txt reports/wireless-day36/gate-run.txt   # 98/136칸 · 1/17 GREEN · 계약 16/16
python3 -m pytest tests/unit/test_futility_stop.py -q                                    # 21 passed
```

#35 의 7/8(`EB_X_ACDGLRS_AR_RA_RM`)에서 남은 빨간 칸은 savings(12.34 %) 하나였고, 이른 앵커(`RM_EA`)는 절감을 18.23 % 로 올리려고 G2 2.53 · G3 2.22 로 이른 알파를 썼다. #36 은 **이른 알파를 한 푼도 쓰지 않는 절감 장치** — **늦은 열람 무이득 정지(futility stop)** — 를 만든다. 열람 6(n=380)에서 살아 있는 스트림의 12개 지표가 모두 "마지막 열람 계수 예상치가 그 열람의 경계에 못 닿는다"면 **거절하지 않고 무회귀로 검사를 끝낸다**. 경계는 #34 앵커 경계표의 **열람 7 ρ=0 행**(가장 좁은 행 · 0.5 % → 11 · 1.0 % → 18 · 2.0 % → 28)이고, 예상 최종 계수는 최근 구간(191틱) 비율의 상승분을 λ 번 더해 남은 385틱에 이어 붙인다(`p_fut = p_int + λ (p_int − p_avg)` · λ=1 · γ=1.0).

| 무선 #36 (30,000회 · 시드 20261223+ · 합성 스트림) | #34 RA | RM (#35, 스탠딩) | RM_FS (무이득 단독) | RM_KD2 | **RM_FS_KD2 (추천)** | 기준 |
|---|---|---|---|---|---|---|
| α edge G1 | 0.22 | 0.22 | 0.19 | 0.23 | **0.20** | ≤ 2.5 % |
| α norm G0 | 0.23 | 0.23 | 0.17 | 0.25 | **0.19** | ≤ 1.0 % |
| α drift G2 | 2.44 | 1.75 | 1.68 | 2.23 | **2.16** | ≤ 2.5 % |
| α burst G3 | 1.12 | 1.17 | 1.16 | 1.68 | **1.67** | ≤ 2.5 % |
| miss 급성 B1 | 1.49 | 1.37 | 1.66 | 1.23 | **1.45** | ≤ 5 % |
| miss 점진 B4 | 5.07 | 4.72 | 7.77 | 4.72 | **7.77** | ≤ 10 % |
| 오귀인 B3 | 0.29 | 0.33 | 0.33 | 0.51 | **0.51** | ≤ 5 % |
| savings | 10.20 ✗ | 12.34 ✗ | 17.53 ✗ | 17.28 ✗ | **22.44 ✓** | ≥ 20 % |
| 점수 | 7/8 | 7/8 | 7/8 | 7/8 | **8/8** | |

① **무이득 정지 단독(RM_FS)은 알파를 안 쓰고 절감 +5.19 %p** — G0 0.23 → 0.17 · G2 1.75 → 1.68 · G3 1.17 → 1.16 · G0 평균 런 765 → 596.1 · G1 765 → 668.0 · G2 763 → 714.4(무이득 종료율 G0 43.9 % · G1 25.2 % · G2 12.7 % · G3 3.6 % · B1 0.3 % · B4 3.6 % · B5 0.0 %). 대가는 B4 램프 미탐 4.72 → 7.77. ② **기울기 λ 가 램프를 지킨다** — B4 검출 λ=−1(평균 속도) 84.6(빨간불) · λ=0 90.0(B4 미탐 10.04 로 한계선) · 0.5 91.4 · **1.0 92.2** · γ 0.75 → B4 종료 2.5 % · γ 0.5 → 0.1 %(사실상 RM) · 열람 5 추가는 B4 92.2 → 91.7 로 이득 없음. ③ **KD2 이른 앵커(열람 ≤6, 지속 조건)를 얹으면 첫 8/8** — 절감 22.44 %(+10.10 %p vs RM · +4.21 vs RM_EA) · G2 2.16 · G3 1.67 · B1 미탐 1.45 · B4 미탐 7.77 · B3w 0.51 · 정확도 86.74 % · 검출 74.53 % · PPV 98.60 %. 평균 런 B1 332.6 · B2 427.3 · B3 700.8 · B4 680.2 · B5 481.1 · G0 596.0 · G1 668.0 · G2 711.3 · G3 742.7. ④ **게이트 17규칙 98/136칸 · GREEN 1/17(RM_FS_KD2) · 계약 16/16 · 단위 21개** — 참고 행 8/8 둘: FS_SL000(λ=0, B4 미탐 10.04 표시 10.0 한계선) · FS_POC(G2 2.46, 여유 0.04 %p). ⑤ 이른 앵커 안전 끝 단독: KD2 ≤6 7/8(17.28 · G2 2.23 · G3 1.68) · KD2 ≤3 7/8(13.78 · G2 1.97 · G3 1.22) · Pocock ≤3 7/8(14.21 · G2 2.12 · G3 1.27) · Pocock ≤6 7/8(18.23 · G2 2.53 · G3 2.22). ⑥ 드리프트 σ0.30 RM_FS 1.85 · RM_FS_KD2 1.88(RM 2.06) · 버스트 λ0.30 2.64 / 2.66(2.69) · 램프 8 % 92.26 / 92.25(95.38) · 12 % 98.62 / 98.61(99.06).

핵심 교훈: ① **거절하지 않고 멈추는 규칙은 FWER 을 절대 올리지 못한다** — 무이득 정지는 정상 스트림의 남은 385틱을 회수해 절감을 +5 %p 올리면서 G2·G3 차단률은 오히려 내렸다. ② **무이득 정지의 진짜 비용은 점진 회귀다** — 램프는 열람 6 에서도 아직 낮아(계수 ≈ 9) 정상 잡음과 겹치고, 최근 구간 비율의 상승 기울기(λ)를 한 번 더 외삽해야 램프를 살리면서 정상 스트림을 절반 가까이 끊을 수 있다. ③ **8/8 은 두 레버의 합** — 이른 알파를 안 쓰는 무이득 정지(+5.19 %p)와 안전 쪽 이른 앵커 KD2(+4.94 %p)를 합쳐 절감 22.44 % 로 기준선을 넘겼다. ④ **경계는 가장 좁은 행(ρ=0)으로** — ρ_x 행을 쓰면 지표 하나가 올라간 스트림에서 경계가 넓어져 오히려 일찍 멈춘다.


---

## 102. 승격 뒤 사후 확인·되돌림(rollback) — 짧은 계단 6.4812 → 2.2931 % · 되돌림 3.0σ 2.1899 → 1.8917 % · 35행 5승 30무 0패 (로봇 QA #39)

38편 `FSC3` 는 동결을 부른 계단을 Q8 문턱 두 번 연속으로 통과하면 새 기준선으로 승격했지만, 승격한 뒤에는 그 기준선을 다시 재지 않았다. 그래서 계단이 사라지면(되돌림·해제·짧은 계단) 기준선이 틀어진 채 남아 재동결·재승격까지 알람이 쌓였다(되돌림 3.0σ 2.1899 % · 해제 뒤 0.5014 % · flash 3.0σ 6.4812 %). 39편은 **빠른 승격 두 문(35편 P 문 · 동결 시작 문)이 기준선을 바꾸면 사후 확인(probation)을 열어**fresh 창(최근 50틱 평균)이 새 기준선에서 얼마나 벗어났는지 Q_pv = Δᵀ inv Δ 로 재고, 문턱 5.0 이상이면 **승격 전 기준선을 복원하고 다시 동결**한다(rollback). `pv_dir="back"` 이면 Δ 가 승격 이동 dm 과 반대 방향일 때만 되돌린다.

- `PVD` (추천 · `S100RK_FSC3_PVD_F1200`) — 38편 FSC3 + 되돌림 방향 사후 확인(유예 800틱 · 매 체크 25틱 · 창 50 · 문턱 5.0)
- `PV` — 방향 무관 사후 확인 · `PVN` — 승격 다음 체크 한 번(창 25 · 문턱 4.0) · `PVS` 유예 200 · `PVW` 창 100 · `PVL` 문턱 3.0 · `PVH` 문턱 8.0 · `PVX` 복원만
- 공격적 승격 + 사후 확인: `FS8_PV`(확인 1회 Q8 + PV) · `FS8_PVD` · `FSR_PV` · `Q6K2`(Q6 고정 + 연속 2회) · `Q6K2_PV`
- 비교군: `S100RK`(34편) · `P`(35편) · `FS10`(36편) · `FS8` · `FSR`(37편) · `FSC3`(38편)

| 로봇 #39 (고정 시드 291001+ · 합성 스트림 · 실기 아님) | FSC3 (#38) | PV (방향 무관) | **PVD (추천)** | FS8_PV | FSR_PV |
|---|---|---|---|---|---|
| flash 3.0σ 알람 / 해제 뒤 % | 6.4812 / 11.4014 | 2.2931 / 3.0705 | **2.2931 / 3.0705** | 2.2228 / 3.2223 | 2.1913 / 3.0705 |
| flash 2.5σ 알람 / 해제 뒤 % | 3.9283 / 6.9798 | 1.3728 / 1.8243 | **1.3728 / 1.8243** | 1.8467 / 2.9953 | 1.2243 / 1.3947 |
| 되돌림 3.0σ 알람 / 해제 뒤 % | 2.1899 / 0.8322 | 2.1489 / 0.8900 | **1.8917 / 0.5271** | 1.9533 / 0.7528 | 2.1029 / 0.8845 |
| 되돌림 2.0σ 알람 / 해제 뒤 % | 2.5051 / 0.9916 | 2.4156 / 0.4492 | **2.3351 / 0.3883** | 2.3888 / 0.6681 | 2.4783 / 0.6814 |
| step_clear 알람 / 해제 뒤 % | 1.0833 / 0.5014 | 0.9725 / 0.2490 | **0.9725 / 0.2490** | 0.8870 / 0.2345 | 1.0283 / 0.2367 |
| gap 700 3.0σ 알람 (되돌림) | 1.6116 (0.00) | 1.7120 (0.08) | **1.6116 (0.00)** | 1.5547 (0.10) | 1.6862 (0.07) |
| 35행 평균 | 1.7799 | 1.5873 | **1.5707** | **1.5029** | 1.5895 |
| vs FSC3 승/무/패 | — | 8/18/**9** | **5/30/0** | 30/4/1 | 11/4/20 |

① **교정(1,200스트림 × 6세기 × 8관측 = 9,600점검)** — 2.0σ pass8 6.0(40) → 2.0(65) → 1.0(190) · 승격률 2.0σ **FSC3 3.0 · FS8 7.0 · Q6K2 53.0 %** · 2.5σ FSC3 86.0 · FS8 91.5 · FS10 47.0 % · 3.0σ FSC3 100.0 · FS10 99.0 %. ② **Q_pv 분포** — FSC3 로 승격한 378스트림(2.0σ 6 · 2.5σ 172 · 3.0σ 200)의 fresh 창 Q_pv 는 3.0σ 나이 25 q50 0.59·q95 1.14·**max 1.96**, 나이 50 q50 0.36·q95 0.78·max 1.38, 나이 600 max 1.15 였고, 유예 800틱 동안 매 체크(25틱) 다시 재도 **문턱 3·4·5·6·8 × 방향 무관·되돌림 방향 모두 오되돌림 0.0 %**. ③ **방향이 핵심** — 방향 무관 PV 는 35행 8승 18무 **9패**였고 패 9행은 모두 같은 방향 두 번째 계단(gap 300~800 3.0σ · gap 700 1.5σ · var_step_g700)이었다(첫 승격을 되돌려 버린다). 되돌림 방향만(PVD) 보면 gap 13개·strength 4세기·single 3세기에서 FSC3 와 완전히 같고(13/13 무 · 되돌림 0.00), 되돌림·flash·step_clear 5행에서만 내려간다. ④ **짧은 계단(flash 250틱)** — 3.0σ FS10 8.2649(해제 뒤 15.5408) · FS 9.2312(17.6778) · FSR 7.5960(14.0601) · FSC3 6.4812(11.4014 · 승격 1.98회) → **PVD 2.2931(3.0705 · 되돌림 100 % · 지연 200틱 · 승격 1.00)** · 2.5σ 3.9283 → **1.3728**(80 %). ⑤ **되돌림(800틱)** — 3.0σ 2.1899/0.8322 → **1.8917/0.5271**(되돌림 66.7 % · 지연 800 · 재무장 81.7 → 90.0) · 2.0σ 2.5051/0.9916 → **2.3351/0.3883**(13.3 %) · PV 는 2.1489/2.4156 으로 덜 내려간다(방향 무관 되돌림이 먼저 엉뚱한 곳에서 발동). ⑥ **단일 계단** — FSC3 = PVD 3.0σ 0.7018/0.1444 · 2.5σ 0.7236/1.6889 · 2.0σ 1.2493 · 되돌림 0.00 · 통과율 78.3/100.0 % — 사후 확인은 진짜 승격을 건드리지 않는다. ⑦ **폐루프** — 조용한 4 그대로 · step 1.1851 = PVD · drift_step 1.4062 = PVD · step_two 2.2957 = PVD · step_clear 1.0833/0.5014 → **0.9725/0.2490**(재무장 85.0 → 95.0). ⑧ **동결 중 분산** — var_step 1.2996 = PVD · var_step_3 0.9438 = PVD · var_step_g700 1.8634 = PVD(PV 1.8812 손해). ⑨ **35행 종합** — 평균 FSC3 1.7799 → PV 1.5873 → **PVD 1.5707**(5승 30무 0패) · FS8_PV 1.5029(30/4/1 · FS8 대비 8/19/8) · PVD vs FSR 23/4/8 · vs FS10 28/4/3. ⑩ **게이트 52/52 GREEN**(setup 6 · calib 9 · strength 6 · bnd 6 · single 4 · revert 4 · flash 4 · loop 5 · varf 3 · composite 5) · 단위 테스트 22개.

핵심 교훈: ① **진짜 계단 승격 뒤 fresh 창은 새 기준선 주위의 잡음뿐이다** — 승격 378스트림의 Q_pv 최대가 1.96 이라 문턱 3.0 에서도 오되돌림 0.0 % 였다. 사후 확인은 진짜 승격을 건드리지 않고, 승격 문턱을 낮출 여지만 남긴다. ② **방향을 따지지 않으면 같은 방향의 두 번째 계단을 되돌림으로 오인한다** — 방향 무관 PV 의 35행 9패가 전부 2단계 계단이었다. Δ·dm < 0 인 되돌림만 되돌리면 손해가 0이 된다(5승 30무 0패). ③ **사후 확인의 제자리는 계단이 사라지는 곳이다** — 짧은 계단(flash 3.0σ)에서 FSC3 는 승격 1.98회 · 6.4812 % 였던 것이 PVD 는 100 % 되돌려 2.2931 %(해제 뒤 11.4014 → 3.0705 %)다. 되돌림 3.0σ 2.1899 → 1.8917, step_clear 해제 뒤 0.5014 → 0.2490 도 같은 이유다. ④ **공격적 승격 + 사후 확인은 아직 조건부** — 확인 1회 FS8 + PV 는 35행 평균 1.5029 로 가장 낮았지만 방향 무관 PV 의 2단계 손해가 남았고(FS8 대비 8/19/8), Q6 문턱(Q6K2)은 2.0σ 승격을 53 % 로 열어 1.0σ det2 80.0(93.33)까지 잃었다. 방향을 따진 FS8_PVD 는 strength 4세기에서 FS8 과 완전히 같았으니(되돌림 0) 다음 편의 후보다.

```bash
python3 experiments/physical_ai/day39/pv_rollback.py --json reports/physical-ai-day39/run.json --only cal
python3 experiments/physical_ai/day39/gate39.py --json reports/physical-ai-day39/run.json --out reports/physical-ai-day39/gate.json   # 52/52 GREEN
python3 -m pytest tests/unit/test_pv_rollback.py -q                                                  # 22 passed
```

---

## 103. CAN FD 오류 속박 — TEC/REC·BUS_OFF 복구·ESI·29비트 확장 ID 중재 · 3,200/3,200 · 오탐 0/600 (차량 SW QA #32)

31편 `canfd_supervision` 은 프레임 한 개의 비트(BRS·ESI·CRC-17/21·스터프·패딩)를 봤다. 32편은 노드의 **오류 속박**을 본다 — 송신 오류 TEC +8 · 수신 오류 REC +1 · 성공 −1 · TEC/REC > 127 이면 error passive · TEC > 255 면 BUS_OFF · BUS_OFF 복구는 128회 × 11연속 recessive 비트(1,408비트 · 2,816 µs). 여기에 29비트 확장 FD 프레임(IDE=1)의 29비트 ID 중재와 CRC-17/21 선택을 붙였다.

- `canfd_error_model.py` — `FrameSpec` 6종(`A210` 0x210 · `B232` 0x232 · `C_EXT16` 0x08400001 · `D_EXT24` 0x08400002 · `E_EXT8` 0x08440000 · `S211` 0x211) · 확장 헤더 41비트 · `arbitrate`(기본 ID 11 → SRR/IDE → 확장 18비트) · `Confinement`(TEC/REC·BUS_OFF·결함 손잡이)
- `canfd_error_sim.py` — 0~2,000 ms 타임라인 · 자극 6종(`clean_full`·`tx_burst20`·`ack_burst20`·`rx_burst`·`rx_burst60`·`mixed255`·`busoff_recovery`) · 결함 16종 + 한계 1종 · 정상 3갈래 · 같은 시드 대조 · 고정 벡터
- `gate_canfd32.py` — **571/571 GREEN** (setup 90 · vectors 142 · normal 28 · scenarios 273 · limit 15 · control 5 · totals 18)
- `tests/unit/test_canfd_error.py` — **47 passed**

| 차량 #32 (고정 시드 20270102 · 200시행 · 합성, 실차 아님) | 결과 |
|---|---|
| 정상 3갈래 × 200 (`clean_full`·`passive_roundtrip`·`busoff_recovery`) | 245,000프레임 · 위반 **0/600** (Wilson 상한 0.6362 %) |
| passive 왕복 (tx 오류 20회 → TEC 160 → 성공 33회) | 진입 175.695 ms · 복귀 456.437 ms (지속 280.7 ms) |
| BUS_OFF 복구 (tx 오류 32회 → TEC 256 → 조밀 트래픽 → 700 ms 정적) | 진입 255.752 ms · 복구 지연 **2,816.0 µs** · 복구 703.391 ms |
| 결함 16종 × 200 | **3,200/3,200 탐지**(100.0 % · Wilson 하한 98.1155 %) · 위반 172,600 · 1,437,100프레임 |
| 의도된 한계 `rec_step_2_hidden` (REC +2 · 60회 → 120 < 127) | **0/200** (Wilson 상한 1.8845 %) · 최대 REC 120 |
| 같은 시드 대조 17시나리오 × 200 | 3,400시행 · 위반 **0** |

주요 결함 — ① ACK 오류 미계수/TEC +1 은 passive 진입 예정 프레임(180.469 ms)에서 ESI=0 → `ESI_MISMATCH` 8,200건. ② TEC 감소 누락은 464.423 ms(복귀 예정 프레임)에서 ESI=1 고정 38,600건. ③ `passive_entry_at_127`(TEC ≥127)은 복귀 경계 한 프레임만 어긋나 200건(1시행 1건)으로 잡혔다. ④ REC +8 은 130.466 ms(DUT) vs 354.435 ms(참조) passive, 수신 오류 1건에 8씩 올라 135.418 ms 첫 ESI 불일치. ⑤ passive 인데 dominant 오류 플래그 → `ERROR_FLAG_POLARITY` 800건. ⑥ TEC 255 조기 BUS_OFF → `BUSOFF_ENTRY_EARLY` 400건 + ESI 25,800건. ⑦ 복구 127×11(2,794 µs)은 703.369 ms 에 11비트 부족 복구 → `BUSOFF_RECOVERY_EARLY` 200건, dominant 에 리셋 안 하는 누적은 조밀 구간 258.913 ms 에 조기 복구. ⑧ 복구 뒤 TEC 미초기화 → 복구 프레임 ESI=1 `ESI_MISMATCH` 26,000건. ⑨ 확장 IDE=0 → `ARB_ID_MISMATCH` 2,600건(8.454 ms), 확장 18비트 무시 → 40 ms 경합 `ARB_ORDER_MISMATCH` 200건. ⑩ 24B CRC-17(2.436 ms · 1,000건) · 8B CRC-21(5.429 ms · 2,800건) → `CRC_WIDTH_MISMATCH`.

고정 벡터 — 중재 4쌍: std 0x210 vs ext 0x08400001 → 표준이 비트 12(RRS/SRR) 승 · ext 0x08400001 vs 0x08400002 → 비트 30(확장 ID) 승 · std 0x211 vs 0x210 → 비트 11 승 · ext 기본 0x210 vs 0x211 → 비트 11 승. 프레임: `A210` 129비트 258.0 µs CRC `0x019285` · `B232` 263비트 176.5 µs CRC `0x191C55`(CRC-21) · `C_EXT16` 216비트 181.5 µs CRC `0x00568E`(CRC-17) · `D_EXT24` 288비트 217.5 µs CRC `0x1FDB42` · `E_EXT8` 151비트 149.0 µs CRC `0x017F60` · ext 16B 0xFF ESI=1 → CRC `0x005587` · ext 24B 0x00 → CRC `0x15F2AD`.

핵심 교훈: ① **오류 속박은 버스에서 보이는 세 가지(ESI·오류 플래그 극성·BUS_OFF 시각)로만 감독된다** — 내부 TEC/REC 가 어긋나도 임계선을 넘기 전에는 관찰되지 않는다(한계 `rec_step_2_hidden` 0/200). ② **복구는 연속 recessive 비트 1,408개다** — 트래픽이 2 ms 마다 끼면 영영 복구되지 않고, dominant 를 리셋하지 않고 누적하면 258.9 ms 에 조기 복구한다. 11비트 모자란 2,794 µs 도 첫 프레임 시각으로 잡힌다. ③ **경계는 한 프레임으로도 잡힌다** — TEC ≥127 이면 복귀 경계(464.423 ms)에서 ESI 가 한 번 어긋난다. ④ **같은 기본 ID 면 표준이 확장을 이긴다** — 29비트 중재는 SRR/IDE 뒤 18비트에서 갈리고, 그 비트를 안 보면 40 ms 경합에서 승자가 뒤집힌다.

한계: 합성 모델이다. 실제 CAN FD 컨트롤러·트랜시버·오실로스코프·ISO 11898-1 적합성 시험이 아니고, 고전 CAN(CC) 혼재·비트 타이밍 동기화·오류 플래그 뒤 첫 비트 REC+8 예외의 다중 노드 상호작용·재전송(자동 재시도)은 단순화했다.

```bash
python3 experiments/vehicle_sw/canfd_error_state/canfd_error_sim.py --json reports/vehicle-sw-canfd32/run.json
python3 experiments/vehicle_sw/canfd_error_state/gate_canfd32.py --from-json reports/vehicle-sw-canfd32/run.json --gate-json reports/vehicle-sw-canfd32/gate.json --txt reports/vehicle-sw-canfd32/gate-run.txt   # 571/571 GREEN
python3 -m pytest tests/unit/test_canfd_error.py -q                                                  # 47 passed
```
