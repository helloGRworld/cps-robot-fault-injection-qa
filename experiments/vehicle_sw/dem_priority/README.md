# DEM 이벤트 메모리 우선순위·포화 퇴출·확인/보류 보호 결함 주입 (차량 SW QA #25)

차량 SW QA 시리즈의 스물다섯 번째 편. 실제 차량·ECU·AUTOSAR DEM 스택 없이
**표준 라이브러리만으로** 가상 DEM 이벤트 메모리 2대(기준·결함)를 만들고,
정원 12칸 이벤트 메모리 · 이벤트 우선순위(숫자가 작을수록 높음) · 발생 횟수 ·
에이징 카운터(한도 4) · 확인(Confirmed)/보류(Pending) 보호 · 우선순위/발생
횟수 퇴출 규칙의 결함 14종과 의도된 한계 1종을 주입했다.

개인 학습·합성 가상 시뮬레이션이며 실제 차량 진단 통신·실제 ECU·상용 DEM
스택 검증이 아니다. 이벤트 ID · DTC 번호 · 시드 파생 풀 선택은 모두 합성
값이고, 규칙은 학습용으로 단순화한 합성 규칙이다.

## 구성

| 경로 | 역할 |
|---|---|
| `dem_model.py` | 합성 DEM 상수 · 이벤트 카탈로그 48개(우선순위 4단계) · `DemEntry` · `DemMemory`(정원 12칸 · 우선순위 퇴출 · 확인/보류 보호 · 발생 횟수 · 에이징 · 합성 결함 15종) · `classify_mismatch` · `ControlMonitor` · SplitMix64 · 시드 파생(`pool_offset` · `pick_pool_event`) · Wilson 구간 |
| `dem_sim.py` | 15구간 246스텝(100 ms 격자 · 24,600 ms) 타임라인 · 시나리오 14종 + 한계 1종 스펙 · `_run_timeline` · 정상 3갈래 · 같은 시드 대조 · 고정 프로브 40행 · 대표 추적 · `run_experiment()` |
| `gate_dem25.py` | 골든 계약 2,040개 검사 게이트 — `reports/vehicle-sw-dem25/run.json` · `gate.json` · `gate-run.txt` |

## 합성 DEM 규칙

- **이벤트 카탈로그 48개**: 우선순위 CRITICAL `1`(ID 0~5, 6개) · HIGH `5`
  (6~15, 10개) · MEDIUM `20`(16~27, 12개) · LOW `50`(28~47, 20개).
  AUTOSAR `DemEventPriority` 처럼 **숫자가 작을수록 높은 우선순위**다.
  합성 DTC 는 `0xC10000 + event_id`(예: 28 → `C1 00 1C`).
- **상태 바이트(ISO 14229-1 스타일 단순화)**: `TF 0x01` ·
  `TFTOC 0x02` · `PDTC 0x04`(보류) · `CDTC 0x08`(확인) · `TFSLC 0x20`.
- **보고(FAILED)**: 새 이벤트면 정원(12칸) 안에 슬롯을 만들고
  `TF|TFTOC|PDTC|TFSLC = 0x27` · `occurrence 1` · `aging 4` 로 시작한다.
  이미 있는 이벤트면 `occurrence + 1`(같은 운영 사이클 반복 실패 포함) ·
  `TF|TFTOC|PDTC|TFSLC` 를 세우고, **서로 다른 두 운영 사이클**에서 실패하면
  (`failed_cycles >= 2`) `CDTC` 를 세운다.
- **보고(PASSED)**: `TF` 만 지운다. `TFTOC` 는 새 운영 사이클에서,
  `PDTC` 는 실패가 없던 사이클이 끝난 뒤 다음 운영 사이클에서 지워진다.
- **운영 사이클(CYCLE)**: `TFTOC` 를 지우고, 깨끗한 사이클이면 `PDTC` 해제 ·
  `failed_this_cycle` 초기화.
- **에이징(AGE)**: `TF == 0` 이고 `PDTC == 0` 인 항목만 `aging − 1`,
  `0` 이 되면 슬롯을 삭제한다. 확인 항목은 에이징으로 회복(heal)된다.
- **포화 퇴출(정원 12칸 · 새 이벤트)**:
  1. 퇴출 후보 = **확인·보류 비트가 없는** 항목. 후보가 없으면 거부.
  2. 새 이벤트 우선순위가 후보 중 **최약 우선순위(가장 큰 숫자)보다 낮으면
     거부**한다.
  3. 후보 중 **우선순위 최하 → 발생 횟수 최소 → 먼저 저장된 항목**을
     퇴출한다.
- **초기화(CLEAR)**: 이벤트 메모리 전체를 비운다(확인 항목 포함).
- **감독관 도메인 9**: `PRIO` · `PROTECT` · `TIE` · `DUP` · `COUNT` ·
  `AGING` · `CLEAR` · `STATUS` · `CAP`. 기준·결함 메모리의 관측 상태
  `(이벤트, 상태, 발생, 에이징)` 정렬 튜플을 락스텝으로 대조하고, 결함 창이
  닫힌 뒤 첫 `CLEAR` 에서 상태가 수렴하면 300 ms 래치 뒤 복구로 센다.

## 타임라인 24,600 ms · 15구간 · 246스텝

```
no_displacement_on_full(0~1800) → displace_higher_priority(1900~3700)
→ displace_when_lower_priority(3800~5600) → displace_confirmed_allowed(5700~8000)
→ displace_pending_allowed(8100~9900) → tie_ignores_occurrence(10000~12800)
→ duplicate_entry_created(12900~13900) → occurrence_not_incremented(14000~14800)
→ aging_ages_pending(14900~16200) → confirmed_never_ages(16300~17700)
→ clear_keeps_confirmed(17800~19300) → pending_not_set(19400~19800)
→ confirmed_too_early(19900~20300) → capacity_over_accepts(20400~22200)
→ displacement_wear_unobservable(22300~24600)
```

- 각 구간은 `pre`(정상, 결함 꺼짐) → `window`(결함 켬) → `post`(수렴을 위한
  래치·`CLEAR`, `CLEAR` 스텝만 결함 끔) 순서다. 구간마다 앞 구간의 `CLEAR`
  로 빈 메모리에서 시작한다.
- 스텝 246개 중 조작 201개(IDLE 45개) — FAIL 126 · PASS(OK) 14 · CYCLE 37 ·
  AGE 8 · CLEAR 16.
- 시나리오마다 결함 스위치는 `fault_start_ms <= t < fault_end_ms` 창에서만
  켜진다(창 끝 = 수렴을 부르는 `CLEAR` 스텝 시각).
- 정상 갈래는 3개다 — 전체 흐름(15구간) · 정원 채움·우선순위 퇴출·보호
  (5구간: `no_displacement_on_full`~`displace_pending_allowed`) ·
  에이징·초기화·상태 비트(5구간: `aging_ages_pending`~`confirmed_too_early`).

## 시나리오 15종 (14 탐지 대상 + 1 의도된 한계)

| 시나리오 | 도메인 | 결함 주입 (창 ms) | 첫 탐지 ms | 복구 시각 ms | 탐지 |
|---|---|---|---:|---:|---|
| `no_displacement_on_full` | PRIO | 1400~1800 정원 포화 시 퇴출 없이 거부 | 1400 | 2000 | 200/200 |
| `displace_higher_priority` | PRIO | 3300~3700 퇴출 대상을 최고 우선순위(CRITICAL)로 | 3300 | 3900 | 200/200 |
| `displace_when_lower_priority` | PRIO | 5200~5600 더 낮은 LOW 가 MEDIUM 을 밀어냄 | 5200 | 5800 | 200/200 |
| `displace_confirmed_allowed` | PROTECT | 7600~8000 확인 LOW 항목 보호 무시 | 7600 | 8200 | 200/200 |
| `displace_pending_allowed` | PROTECT | 9500~9900 보류 LOW 항목 보호 무시 | 9500 | 10100 | 200/200 |
| `tie_ignores_occurrence` | TIE | 12400~12800 같은 우선순위에서 발생 3 항목을 퇴출 | 12400 | 13000 | 200/200 |
| `duplicate_entry_created` | DUP | 13500~13900 재실패 시 중복 슬롯 추가 | 13500 | 14100 | 200/200 |
| `occurrence_not_incremented` | COUNT | 14400~14800 재실패 시 발생 횟수 그대로 | 14400 | 15000 | 200/200 |
| `aging_ages_pending` | AGING | 15600~16200 보류 항목 에이징(카운터 1 에서 삭제) | 15800 | 16400 | 200/200 |
| `confirmed_never_ages` | AGING | 17000~17700 확인 항목이 에이징되지 않음 | 17000 | 17900 | 200/200 |
| `clear_keeps_confirmed` | CLEAR | 18900~19300 ClearDTC 뒤 확인 항목 잔존 | 18900 | 19500 | 200/200 |
| `pending_not_set` | STATUS | 19400~19800 첫 실패에 Pending 비트 미설정 | 19400 | 20000 | 200/200 |
| `confirmed_too_early` | STATUS | 19900~20300 첫 실패에 Confirmed 조기 설정 | 19900 | 20500 | 200/200 |
| `capacity_over_accepts` | CAP | 21800~22200 정원 12칸 초과 13번째 슬롯 수용 | 21800 | 22400 | 200/200 |
| `displacement_wear_unobservable` (한계) | — | 0~24600 NVM 쓰기 표본 적재(관측 변화 없음) | — | — | **0/200** |

- 복구 시각 = 마지막 결함 이벤트 + 300 ms 래치 창과 수렴 관측 중 늦은 쪽.
- 첫 탐지는 대부분 창 시작에서 바로 갈린다(지연 0 ms). `aging_ages_pending`
  만 창 첫 두 스텝(FAIL → PASS)에는 관측이 같고 세 번째 `AGE` 스텝에서
  갈려 200 ms 지연이다.
- 시행당 결함 이벤트는 4건(창 스텝 + 래치 IDLE 3)이고,
  `confirmed_never_ages` 만 7건(창 AGE 1 + 후속 AGE 3 + IDLE 3)이다.
- 한계 `displacement_wear_unobservable` 은 저장·퇴출마다 NVM 쓰기 표본을
  쌓아 시행당 128개 · 전체 25,600개를 남기지만 관측 상태가 같아 사유 0건이다.

## 고정 벡터

- 시드 20261248: `seed_for 0 295E9A9246CEE269` · `1 AFA149F96133B8E9`.
- 풀 회전 오프셋(`seed_for(BASE,0)` 기준): LOW 14 · MED 2 · HIGH 4 · CRIT 2.
- 시드 샘플(BASE 기준 풀 선택): LOW 0 → 40 · 1 → 41 · 12 → 32 ·
  MED 0 → 20 · HIGH 0 → 8 · CRIT 0 → 4.
- 프로브 40행(`이름 = 관측`): `empty_view = (empty)` · `fail_low_28 = 28:27:1:4`
  · `pass_clears_tf = 28:26:1:4` · `cycle_1_clears_tftoc = 28:24:1:4` ·
  `cycle_2_clears_pending = 28:20:1:4` · `second_cycle_fail_confirms = 28:2F:2:4`
  · `pass_after_confirm = 28:2E:2:4` · `cycle_after_confirm = 28:2C:2:4` ·
  `cycle_2_after_confirm = 28:28:2:4` · `age_decrements = 28:28:2:3` ·
  `age_three_more_removes = (empty)` · `aging_down_to_1 = 28:20:1:1` ·
  `pending_blocks_aging = 28:2E:2:1` · `fault_aging_ages_pending = (empty)` ·
  `fault_confirmed_never_ages = 28:28:2:4` · `displace_oldest_lowest_priority`
  (28 퇴출 → 6 저장) · `fault_no_displacement_on_full` (6 거부) ·
  `displace_mixed_priority` (28 퇴출) · `fault_displace_higher_priority`
  (0 CRITICAL 퇴출) · `lower_priority_rejected` · `fault_displace_when_lower_priority`
  · `confirmed_protected` · `fault_displace_confirmed_allowed` ·
  `pending_protected` · `fault_displace_pending_allowed` ·
  `tie_lowest_occurrence_evicted = 29:20:3:4` · `fault_tie_ignores_occurrence`
  (30 잔존) · `refail_updates_in_place = 28:2F:2:4 29:27:1:4 30:27:1:4` ·
  `fault_duplicate_entry_created = 28:20:1:4 28:27:1:4 29:27:1:4 30:27:1:4` ·
  `fault_occurrence_not_incremented = 28:2F:1:4` · `clear_removes_all = (empty)`
  · `fault_clear_keeps_confirmed = 28:28:2:4` · `fault_pending_not_set = 28:23:1:4`
  · `fault_confirmed_too_early = 28:2F:1:4` · `fault_capacity_over_accepts`
  (13칸) · `limitation_wear_view_equal` (view 동일 · wear=16) ·
  `dtc_low_28 = C1 00 1C` · `dtc_high_6 = C1 00 06` · `priority_low_28 = 50` ·
  `priority_high_6 = 5`.
- Wilson 95 % 구간: 0/600 [0.0, 0.6362] · 0/200 [0.0, 1.8845] · 200/200
  [98.1155, 100.0] · 180/200 [85.0594, 93.433] · 0/3000 [0.0, 0.1279] ·
  0/3800 [0.0, 0.101] · 2800/2800 [99.863, 100.0] · 0/2800 [0.0, 0.137].
- 대표 추적 `tie_ignores_occurrence` 시드 `1049534663361116460` —
  265이벤트(구간 15 · 스텝 246 · 결함 4), 12400 ms 첫 탐지, 13000 ms 복구,
  다이제스트 `93ba46a0ae239bf3`. 같은 시드 두 번 일치.

## 실측 (2026-12-27 · Linux x86_64 · 4 vCPU · CPython 3.12.16 · 고정 시드 20261248 · 약 5.9초)

| 갈래 | 무엇을 쟀나 | 실측 |
|---|---|---|
| 정상 3갈래 × 200회 | 오탐·여유 | 전체 흐름(15구간) 조작 40,200 · 퇴출·보호(5구간) 17,000 · 에이징·상태(5구간) 8,000 → **0/600 (0.0 %, Wilson 95 % 상한 0.6362 %)** · 조작 65,200(FAIL 40,200 · OK 4,400 · CYCLE 12,000 · AGE 3,200 · CLEAR 5,400 · IDLE 15,000) · 체크포인트 80,200 · 저장 37,400 · 퇴출 3,000 · 거부 400 · 에이징 삭제 400 · 이벤트 0 |
| PRIO 3종 | 퇴출 누락 · 대상 역전 · 하위 우선순위 퇴출 | no_displacement_on_full 1400 ms(복구 2000) · displace_higher_priority 3300 ms(3900) · displace_when_lower_priority 5200 ms(5800) — 200/200 |
| PROTECT 2종 | 확인·보류 보호 무시 | displace_confirmed_allowed 7600 ms(8200) · displace_pending_allowed 9500 ms(10100) — 200/200 |
| TIE 1종 | 같은 우선순위에서 발생 횟수 무시 | tie_ignores_occurrence 12400 ms(13000) — 200/200 |
| DUP 1종 | 재실패 시 중복 슬롯 | duplicate_entry_created 13500 ms(14100 · 중복 200건) — 200/200 |
| COUNT 1종 | 발생 횟수 증가 누락 | occurrence_not_incremented 14400 ms(15000) — 200/200 |
| AGING 2종 | 보류 에이징 · 확인 미에이징 | aging_ages_pending 15800 ms(16400 · 지연 200) · confirmed_never_ages 17000 ms(17900 · 7건/시행) — 200/200 |
| CLEAR 1종 | ClearDTC 뒤 확인 항목 잔존 | clear_keeps_confirmed 18900 ms(19500) — 200/200 |
| STATUS 2종 | Pending 미설정 · Confirmed 조기 설정 | pending_not_set 19400 ms(20000) · confirmed_too_early 19900 ms(20500) — 200/200 |
| CAP 1종 | 정원 12칸 초과 수용 | capacity_over_accepts 21800 ms(22400) — 200/200 |
| 의도된 한계 | NVM 쓰기 마모 관측 불가 | displacement_wear_unobservable — 표본 25,600개 · 사유 0 · 탐지 **0/200**(Wilson 상한 1.8845 %) |
| 합계 · 게이트 | 탐지·격리·복구·계약 | 탐지 14종 × 200회 = **2,800/2,800 (100.0 %, Wilson 하한 99.863 %)** · 격리 2,800 · 복구 2,800 · 한계 0/200 · 대조 오탐 **0/3,000**(상한 0.1279 %) · 조작 603,000 · 체크포인트 738,000 · 결함 이벤트 11,800 · 저장 351,000 · 퇴출 33,000 · 거부 3,000 · 에이징 삭제 3,000 · **2,040/2,040 PASS**(model 188 · normal 26 · scenario 355 · contract 1,451 · replay 20) · 단위 테스트 129 |

핵심 교훈: ① **퇴출은 보호를 먼저 보고 약한 쪽을 고른다** — 정원이 찬
상태에서 더 높은 우선순위 HIGH 가 와도 확인·보류 항목은 후보에서 빠지고,
남은 후보 중 우선순위 최하 → 발생 횟수 최소 → 먼저 저장된 항목이 나간다.
② **우선순위 숫자는 작을수록 높다** — `displace_higher_priority` 처럼
최고 우선순위(1)를 뽑으면, 새 HIGH(5)가 기준에서는 LOW(50)를 밀어내는데
결함에서는 CRITICAL(1)이 사라진다. ③ **같은 우선순위에서는 발생 횟수가
이긴다** — 발생 3(LOW, 먼저 저장)과 발생 1(LOW, 나중 저장)이 함께 있을 때
기준은 발생 1 을 퇴출하고 결함은 먼저 저장된 발생 3 을 퇴출한다.
④ **보호는 두 비트다** — `PDTC 0x04` 는 실패한 사이클이 끝나고 깨끗한
사이클이 지나야 풀리고, `CDTC 0x08` 은 두 번째 운영 사이클 실패에서 선다.
⑤ **에이징은 실패·보류 항목을 건너뛴다** — 카운터 1 인 항목이 실패해 보류가
붙으면 기준은 카운터를 유지하고, 보류를 무시하는 결함만 삭제한다.
⑥ **확인 항목은 에이징으로 회복된다** — 기준은 카운터가 4→3 으로 줄지만
확인 항목이 에이징되지 않는 결함은 4 에 머문다. ⑦ **초기화는 확인 항목까지
지운다** — ClearDTC 뒤 확인 항목을 남기면 다음 조회에서 갈린다.
⑧ **NVM 쓰기 마모는 관측 밖이다** — 표본 25,600개를 남겨도 관측이 같아
보이지 않는다(한계 0/200).

한계: 실제 차량·ECU·AUTOSAR DEM 스택이 아닌 표준 라이브러리 합성
시뮬레이션이고, 규칙(정원 12칸 · 에이징 한도 4 · 확인 임계 2사이클 · 보호
비트)은 학습용 단순화다. DEM 콜백·프리즈 프레임·이벤트 메모리 종류(Primary/
Secondary) · DTC 설정 조건 · UDS 0x19/0x14 서비스 계층 · NVM 블록 관리 ·
다중 결함 동시 주입은 넣지 않았다.

## 실행

```bash
python3 experiments/vehicle_sw/dem_priority/dem_sim.py \
    --json reports/vehicle-sw-dem25/run.json   # ~6 s
python3 experiments/vehicle_sw/dem_priority/gate_dem25.py \
    --from-json reports/vehicle-sw-dem25/run.json \
    --gate-json reports/vehicle-sw-dem25/gate.json \
    --txt reports/vehicle-sw-dem25/gate-run.txt   # 2040/2040 PASS
python3 -m pytest tests/unit/test_dem_priority.py -q    # 129 passed
```
