# 가상 테스트 순서 셔플링·격리(polluter/victim) 결함 주입 (차량 SW QA #17)

차량 SW QA 시리즈의 열일곱 번째 편. 실제 pytest·CI 러너·차량 ECU 없이
**표준 라이브러리만으로** 테스트 순서를 섞는 가상 하네스와 격리 감독관을 만들고
순서 의존(order-dependent) 실패·정리 누락·역추적 오답·재시도 마스킹 결함을
주입했다. 테스트 10종(A~J)은 polluter 4(A·C·E·G) → victim 4(B·D·F·H) 쌍과
RNG 소비 테스트 2(I·J)로 이루어지고, 상태 캐리어 4종(전역 싱글턴
`cfg.mode` · 환경변수 `QA_MODE` · 임시 파일 `export.bin` · 캐시 `speed` +
타이머 `refresh`)과 랜덤 시드를 쓴다.

시험 스케줄은 9,000 ms 다섯 구간이다. 셔플 세션 3회(세션마다 10테스트 ×
100 ms = 1,000 ms) → 쌍 행렬 90쌍(40 ms × 90 = 3,600 ms) → 진단기 자체 시험
(카나리아, 6600~7600 ms) → 재시도 자체 시험(7700~8000 ms) → 단독 기준선
10테스트(8000~9000 ms). 감독관은 7개 도메인(STATE 4 · RNG 1 · ORDER 1 ·
TRACE 4 · TEARDOWN 1 · RETRY 1 · SHUFFLE 2)의 불변식 14개를 감시한다. 고정
시드(SplitMix64 · 20261240)로 정상 흐름 3갈래 × 200회, 결함 시나리오 14종 ×
200회 + 의도된 한계 1종 × 200회 + 같은 시드 정상 대조 200회/종을 측정했다.
개인 학습 목적의 합성 시뮬레이션이며 테스트 이름·캐리어·시간 상수·결함 코드는
모두 합성 값이다.

## 구성

| 경로 | 역할 |
|---|---|
| `isolation_model.py` | 상태 캐리어 `StateView` · `Harness`(본문·정리·RNG 재시드) · 셔플 `reference_order` · `reference_draw` · `diagnose_pair`·`diagnose_prefix` · `IsolationMonitor`(불변식 14종 · 도메인별 래치 해소) · 합성 결함 코드 14종(E711~E772) |
| `isolation_sim.py` | 스케줄 실행(`_run_timeline`) · 시나리오 15종 스펙 · 정상 3갈래 · 대조(`run_control`) · 요약 · 벡터(`build_vectors`) · `run_experiment()` |
| `gate_isolation17.py` | 수치 계약 1,208개 검사 게이트 — `reports/vehicle-sw-orderiso17/run.json` · `gate.json` · `gate-run.txt` |

## 합성 격리 규칙

- **세션 경계**: 셔플 세션 3회와 단독 기준선은 각각 새 하네스(베이스라인)에서
  시작한다. 쌍 행렬은 쌍마다 새 하네스를 쓴다.
- **테스트 슬롯(100 ms)**: 셋업 +10 · 본문 +30 · 정리 +50 · 점검 +70.
- **polluter**(A·C·E·G): 본문에서 캐리어를 오염시키고, 정리(cleaner)에서
  베이스라인으로 되돌린다. **victim**(B·D·F·H): 본문에서 자기 캐리어가
  베이스라인인지 확인한다(오염돼 있으면 FAIL).
- **RNG 테스트**(I·J): 본문 직전에 `(세션 시드, 테스트 키)`의 테스트 시드로
  다시 심고 난수 2개를 뽑아 기준 난수와 비교한다. 정상 규칙이면 실행 순서와
  무관하게 같은 값이 나온다.
- **셔플**: 세션 시드로 Fisher-Yates(SplitMix64) 순열을 만든다. 감독관은 같은
  세션 시드로 기준 순열을 독립 계산해 관측 순서와 대조한다.

## 시나리오 15종 (합성 값)

결함 스위치는 시나리오별 `fault_start_ms`~`fault_end_ms` 창에서 켜진다.

| 시나리오 | 결함 주입 (창 ms) | 기대 감독 사유 (도메인) | 첫 탐지 ms | 복구 ms |
|---|---|---|---:|---:|
| `singleton_state_residue` | 0~1000 정리가 cfg.mode 를 안 되돌림 | singleton_residue (STATE) | 70~470~970 | 1270 |
| `tmpdir_leftover` | 0~1000 정리가 export.bin 을 안 지움 | tmpdir_residue (STATE) | 70~470~970 | 1270 |
| `env_var_pollution` | 0~1000 정리가 QA_MODE 를 안 지움 | env_residue (STATE) | 70~570~970 | 1270 |
| `timer_cache_not_reset` | 0~1000 캐시·타이머를 안 비움 | cache_residue (STATE) | 70~570~970 | 1270 |
| `rng_seed_leak` | 0~1000 테스트별 RNG 재시드 누수 | rng_seed_mismatch (RNG) | 70~270~870 | 1070~1870 |
| `polluter_victim_sequential` | 3000~6600 polluter 바로 뒤 victim 판정 뒤집힘 | order_dependent_verdict (ORDER) | 34 | 5734 |
| `pair_backtrace_wrong_polluter` | 6600~7100 쌍 역추적이 E 지목 | pair_polluter_wrong (TRACE) | 400 | 7500 |
| `pair_backtrace_missing` | 6600~7100 쌍 역추적이 미지목 | pair_polluter_missing (TRACE) | 400 | 7500 |
| `prefix_backtrace_not_minimal` | 6600~7600 prefix 가 {A,E} | prefix_not_minimal (TRACE) | 900 | 7800 |
| `prefix_backtrace_failed` | 6600~7600 prefix 가 빈 집합 | prefix_backtrace_failed (TRACE) | 900 | 7800 |
| `teardown_cleaner_omitted` | 0~1000 A 의 클리너 실행 누락 | teardown_missing (TEARDOWN) | 70~570~970 | 370~870~1370 |
| `retry_masks_order_dependent` | 7700~7900 재시도가 PASS·masked | retry_masked_failure (RETRY) | 100 | 8100 |
| `shuffle_seed_not_applied` | 0~1000 셔플 시드 무시(정규 순서) | shuffle_order_mismatch (SHUFFLE) | 0 | 1000 |
| `shuffle_permutation_incomplete` | 0~1000 마지막 테스트를 첫 복사본으로 | shuffle_permutation_incomplete (SHUFFLE) | 0 | 1000 |
| `latency_pollution_no_outcome_change` (한계) | 0~9000 다음 테스트 10→4 ms | 탐지 없음 — 0/200 | — | — |

- 같은 시드 정상 대조(결함 끔) 200회/종 — 탐지 사유 0건·오탐 0.
- 격리 불변식: 기대 도메인 밖 결함 사유 0 — 14종 모두 영향 도메인 1개.
- 첫 탐지 시각(ms)은 `fault_start_ms` 기준 상대 값이다. 셔플 세션 구간의
  STATE·RNG·TEARDOWN 시나리오는 writer 의 세션 내 위치가 시행마다 달라
  최소~중앙~최대가 퍼지고, 나머지 구간은 고정 스크립트라 200회 모두 같은 값이다.
- 복구 시각 = 마지막 결함 이벤트 + 300 ms 래치 창과 도메인 점검 통과 관측 중
  늦은 쪽이다. 도메인 점검이 통과한 관측(다음 세션의 점검 · 다음 정리 ·
  진단 재확인 · 재시도 재확인)이 래치를 해소한다.

## 실측 (2026-12-26 · Linux x86_64 · 4 vCPU · CPython 3.12.16 · 고정 시드 20261240 · 합성 시뮬레이션 · 실행 약 6.7초)

### 정상 흐름 3갈래 × 200회

| 갈래 | 시행 | 오탐 | 테스트 실행 | 순서 점검 | 쌍 | 정리(clean) |
|---|---:|---:|---:|---:|---:|---:|
| normal_shuffle_sessions | 200 | 0/200 | 6,000 | 600 | 0 | 2,400 |
| normal_pair_certificate | 200 | 0/200 | 36,000 | 0 | 18,000 | 14,400 |
| normal_diagnoser_selftest | 200 | 0/200 | 2,000 | 0 | 0 | 800 |
| 합계 | 600 | **0/600 (0.0 %, Wilson 95 % 상한 0.6362 %)** | 44,000 | 600 | 18,000 | 17,600 |

- 갈래 1 은 셔플 세션 3회다 — 세션마다 10테스트(30테스트 실행). 세션 시드의
  기준 순열로 돌고 모든 테스트가 PASS다.
- 갈래 2 는 쌍 행렬 인증이다 — 순서 쌍 90개(180테스트 실행). 쌍마다 새
  하네스에서 앞 테스트 → 정리 → 뒤 테스트를 돌려 뒤 테스트가 모두 PASS다.
- 갈래 3 은 진단기 자체 시험(카나리아 8단계 + 결정 3회) · 재시도 자체 시험
  (7800·7900 ms) · 단독 기준선 10테스트다. 카나리아는 쌍 후보 4종(A·C·E·G)을
  스캔해 polluter A 를 고르고, prefix 축소로 최소 선행 집합 {A} 를 낸다.

### 결함 시나리오 14종 × 200회 + 의도된 한계 1종 × 200회

| 시나리오 | 탐지 | 격리·복구 | 도메인 | 첫 탐지 ms | 복구 ms | 사유 건수/시행 | 대조 오탐 |
|---|---:|---|---|---:|---:|---:|---:|
| singleton_state_residue | 200/200 | 200·200 | STATE | 470 | 1270 | 6 (1~10) | 0/200 |
| tmpdir_leftover | 200/200 | 200·200 | STATE | 470 | 1270 | 6 (1~10) | 0/200 |
| env_var_pollution | 200/200 | 200·200 | STATE | 570 | 1270 | 5 (1~10) | 0/200 |
| timer_cache_not_reset | 200/200 | 200·200 | STATE | 570 | 1270 | 5 (1~10) | 0/200 |
| rng_seed_leak | 200/200 | 200·200 | RNG | 270 | 1270 | 2 | 0/200 |
| polluter_victim_sequential | 200/200 | 200·200 | ORDER | 34 | 5734 | 4 | 0/200 |
| pair_backtrace_wrong_polluter | 200/200 | 200·200 | TRACE | 400 | 7500 | 1 | 0/200 |
| pair_backtrace_missing | 200/200 | 200·200 | TRACE | 400 | 7500 | 1 | 0/200 |
| prefix_backtrace_not_minimal | 200/200 | 200·200 | TRACE | 900 | 7800 | 1 | 0/200 |
| prefix_backtrace_failed | 200/200 | 200·200 | TRACE | 900 | 7800 | 1 | 0/200 |
| teardown_cleaner_omitted | 200/200 | 200·200 | TEARDOWN | 570 | 870 | 1 | 0/200 |
| retry_masks_order_dependent | 200/200 | 200·200 | RETRY | 100 | 8100 | 1 | 0/200 |
| shuffle_seed_not_applied | 200/200 | 200·200 | SHUFFLE | 0 | 1000 | 1 | 0/200 |
| shuffle_permutation_incomplete | 200/200 | 200·200 | SHUFFLE | 0 | 1000 | 1 | 0/200 |
| latency_pollution_no_outcome_change (한계) | **0/200** | 200·200 | — | — | — | 0 | 0/200 |

- 탐지 14종 × 200회 = **2,800/2,800(100.0 %, Wilson 95 % 하한 99.8630 %)** · 격리
  3,000 · 복구 3,000 · 같은 시드 대조 오탐 **0/3,000**(Wilson 상한 0.1279 %) ·
  한계 1종 **0/200**(Wilson 95 % 상한 1.8845 %).
- `singleton_state_residue` 등 STATE 4종: writer 의 정리가 캐리어를 되돌리지 않으면
  정리 직후 점검(A·C·E·G 의 점검 시각)에서 `singleton_residue` 등을 기록한다.
  같은 세션 뒤에 victim 이 오면 판정이 뒤집히지만(시행당 0~1 FAIL) 잔류 cascade 로
  묶어 `order_dependent_verdict` 로 세지 않는다. 마지막 점검(970 ms)까지 사유가
  이어지고, 세션 2(새 하네스)의 첫 점검(1070 ms)이 베이스라인을 확인하면 래치가
  풀려 1270 ms(=970+300)에 복구된다.
- `rng_seed_leak`: 세션 1 의 두 RNG 테스트(I·J)가 고정 상수 시드에서 이어지는
  스트림으로 뽑아 기준 난수와 달라진다(사유 2건/시행). 세션 2 의 첫 RNG 테스트가
  정상 재시드로 기준값과 일치하며 1070~1870 ms 에 복구된다.
- `polluter_victim_sequential`: 쌍 행렬 구간(3000~6600 ms)에서 polluter 바로 뒤
  victim 인 (A→B)·(C→D)·(E→F)·(G→H) 네 쌍의 뒤 테스트 판정만 FAIL 로 뒤집힌다
  (첫 탐지 34 ms = A→B 쌍의 뒤 테스트 점검, 마지막 5434 ms = G→H). 상태 스냅샷은
  깨끗하므로 ORDER 도메인 하나로 격리되고, 다음 쌍의 점검(5454 ms)이 깨끗해
  300 ms 래치 뒤 5734 ms 에 복구된다.
- `pair_backtrace_wrong_polluter` / `pair_backtrace_missing`: 7000 ms 쌍 역추적
  결정이 각각 E · 없음으로 틀린다. 7500 ms prefix 결정이 정상 답(A)을 내며 TRACE
  래치가 풀려 7500 ms 에 복구된다.
- `prefix_backtrace_not_minimal` / `prefix_backtrace_failed`: 7500 ms prefix 결정이
  {A, E} · 빈 집합이다. 7600 ms 진단 재확인이 정상 답을 내 래치가 풀리고 300 ms
  뒤 7800 ms 에 복구된다.
- `teardown_cleaner_omitted`: 세션 1 의 test_config_override(A) 정리 기록 자체가
  없다. `teardown_missing` 하나만 기록하고(정리가 지웠어야 할 singleton 잔류와
  victim 판정 뒤집힘은 cascade 로 묶음) 다음 writer 점검이 깨끗해 370~1370 ms 에
  복구된다.
- `retry_masks_order_dependent`: 7800 ms 재시도 점검이 PASS·masked 를 내면
  `retry_masked_failure`. 7900 ms 재확인(FAIL·persistent)이 래치를 풀어 8100 ms 에
  복구된다.
- `shuffle_seed_not_applied` / `shuffle_permutation_incomplete`: 세션 1 시작(0 ms)
  의 순서 점검에서 각각 기준 순열과 다른 순서 · 누락·중복 순열을 기록한다. 세션 2
  (1000 ms)의 정상 셔플이 복구한다.
- `latency_pollution_no_outcome_change`: polluter 가 같은 하네스의 다음 테스트를
  10 ms → 4 ms 로 빠르게 만든다(빠른 실행 51~63회/시행, 본문 합 1,840 ms 대 2,200 ms).
  판정·캐리어·순서·진단 답은 모두 정상 규칙과 같아 이벤트 0건·탐지 0/200 이다.
- 합계: 테스트 실행 660,000 · 결함 이벤트 7,240 · 쌍 실패 800(polluter_victim_seq
  전용) · 정리 누락 200 · 실패 판정 1,696 · 빠른 실행 11,879.

## 고정 벡터

- 스위트는 10종이다 — A `test_config_override`(singleton polluter→B) ·
  B `test_config_default` · C `test_env_override`(env→D) · D `test_env_default` ·
  E `test_export_artifact`(tmp→F) · F `test_workspace_clean` ·
  G `test_cache_warmup`(cache→H) · H `test_cache_cold` ·
  I `test_rng_draw` · J `test_rng_replay`.
- 상태 정규 직렬화: 베이스라인 `mode=comfort;qa=-;tmp=-;cache=-;timers=-`
  (다이제스트 `b361955c66324e4b`) · A 하나 실행 뒤
  `mode=sport;qa=-;tmp=-;cache=-;timers=-` · 네 polluter 뒤
  `mode=sport;qa=hil;tmp=export.bin;cache=speed=42;timers=refresh`.
- 셔플 기준 순서(세션 시드): `20261240` → `D,B,C,I,E,A,G,J,F,H` · `20261241` →
  `G,J,H,D,F,E,C,B,A,I` · `20261242` → `J,G,D,C,A,E,F,I,H,B`.
- RNG 기준 난수: 세션 시드 `20261240` · I(시드 `13549413312972912490`) →
  `[171811, 898945]` · J(시드 `6503384058618671967`) → `[473154, 674320]` ·
  세션 시드 `20261241` · I → `[764498, 796275]`.
- 카나리아: 쌍 후보 `A→B FAIL · C→B PASS · E→B PASS · G→B PASS` → 답 `A` ·
  prefix `C,E,G,B PASS · A,E,G,B FAIL · A,G,B FAIL · A,B FAIL` → 최소 집합
  `[A]` · 재시도 `FAIL · FAIL · persistent`.
- 합성 결함 코드: `singleton_residue` `E711` · `tmpdir_residue` `E712` ·
  `env_residue` `E713` · `cache_residue` `E714` · `rng_seed_mismatch` `E721` ·
  `order_dependent_verdict` `E731` · `pair_polluter_wrong` `E741` ·
  `pair_polluter_missing` `E742` · `prefix_not_minimal` `E743` ·
  `prefix_backtrace_failed` `E744` · `teardown_missing` `E751` ·
  `retry_masked_failure` `E761` · `shuffle_order_mismatch` `E771` ·
  `shuffle_permutation_incomplete` `E772`.
- Wilson 95 %: 0/600 `[0.0, 0.6362]` · 0/200 `[0.0, 1.8845]` · 200/200
  `[98.1155, 100.0]` · 180/200 `[85.0594, 93.433]` · 0/3000 `[0.0, 0.1279]`.
- 대표 시행(`singleton_state_residue`, 시드 `12524420845279765733`) 추적
  64이벤트: 0 ms `session_0:I,J,H,B,F,E,C,A,G,D` → 770 ms 첫
  `singleton_residue`(A 점검) → 870·970 ms 반복 → 1000 ms 세션 1 재셔플 →
  1080 ms 이후 정상 → 6600 ms `pairs=90` → 7000 ms `pair=A` → 7500 ms
  `prefix=A` → 7600 ms `verify pair=A prefix=A` → 7800 ms
  `attempt1=FAIL,retry=FAIL,persistent` → 7900 ms 재확인 → 8030~8930 ms 단독
  기준선 10테스트 PASS. 두 번 실행한 다이제스트 일치
  `25a795acd899e9689beb1528188098f1128fd2da89554b1fc40ef12ac17a80b6`.

## 핵심 교훈

① **격리는 정리가 지운 뒤의 스냅샷으로 본다** — STATE 4종은 writer 의 점검
시각(70~970 ms)에 잔류를 기록한다. victim 판정 뒤집힘은 같은 잔류의 cascade 라
ORDER 사유로 세지 않았고, 14종 모두 영향 도메인이 1개다.

② **시드가 새는 순간 순서가 판정을 좌우한다** — RNG 재시드를 건너뛰면 I·J 가
직전 스트림을 이어 받아 기준 난수와 달라진다. 테스트별 시드가 `(세션 시드,
테스트 키)`로 고정돼 있기 때문에 기준값과의 차이만으로 누수를 잡는다.

③ **스냅샷이 깨끗한데 판정만 뒤집히면 ORDER 다** — polluter 바로 뒤 victim 인
네 쌍(34~5434 ms)은 캐리어 잔류가 없어 STATE 로는 안 잡히고 ORDER 도메인의
`order_dependent_verdict` 로만 잡힌다. 잔류가 있는 결함은 cascade 로 묶어 둘을
가른다.

④ **정리 누락은 기록 누락으로 먼저 본다** — 클리너가 아예 실행되지 않으면
`teardown_missing` 하나만 남고, 그 정리가 지워야 했던 캐리어 잔류·victim 실패는
누락 cascade 로 묶는다(세션 리셋까지 유지).

⑤ **역추적은 답의 내용과 최소성을 따로 본다** — 쌍 역추적이 틀린 polluter(E)를
지목하면 `pair_polluter_wrong`, 아무도 지목하지 못하면
`pair_polluter_missing`(둘 다 7000 ms 결정), prefix 가 최소 집합 {A} 대신 {A, E}
면 `prefix_not_minimal`, 빈 집합이면 `prefix_backtrace_failed`(7500 ms 결정)다.
진단 재확인(7600 ms)이 정상 답을 내야 래치가 풀린다.

⑥ **재시도가 깨끗한 문맥에서 돌면 실패가 사라진다** — 첫 시도 FAIL 뒤 재시도를
깨끗한 문맥에서 돌려 PASS·masked 로 기록하면 `retry_masked_failure`(7800 ms)
다. 같은 조건으로 다시 돌린 재확인(7900 ms, FAIL·persistent)이 복구를 확인한다.

⑦ **셔플이 시드를 무시하면 커버리지가 무너진다** — 정규 순서 고정(0 ms)은
`shuffle_order_mismatch`, 누락·중복 순열은 `shuffle_permutation_incomplete` 다.
둘 다 세션 2 의 정상 셔플(1000 ms)에서 복구된다.

⑧ **판정 감독관은 지연 오염을 못 본다** — polluter 뒤 테스트가 10→4 ms 로
빨라져도 판정·캐리어·순서·진단 답이 모두 정상 규칙을 따르면 이벤트 0건이다
(한계 0/200). 성능(지연) 순서 의존은 응답이 아니라 시간 통계의 몫이다.

한계: 실제 pytest·CI 러너·차량 ECU 가 아니라 표준 라이브러리 합성 시뮬레이션이다.
테스트 10종 · 캐리어 4종 · 셔플 세션 3회 · 쌍 행렬 90쌍 · 카나리아 고정 표로
단순화했으며, 프로세스 격리·서브프로세스·fixture 스코프(session/module)·병렬
실행(xdist)·네트워크·파일시스템 권한·실제 CI 이력은 넣지 않았다. 감독관은
시험 스케줄과 하네스 스냅샷을 참고하므로 로그만으로 순서 의존을 추론하는 외부
모니터는 다루지 않았다. 다중 결함 동시 주입·랜덤 퍼징·적대적 오염은 넣지 않았다.
`latency_pollution_no_outcome_change` 는 의도한 한계(0/200)다. 다음 편 후보:
UDS 재프로그래밍(0x34/0x36/0x37) 흐름 제어와 주소 검증, 진단 방화벽과 세션별
서비스 허용 목록, 0x2F·0x31 보안 레벨 매트릭스, 시즌 2 총결산.

```bash
python3 experiments/vehicle_sw/order_isolation_shuffle/isolation_sim.py \
    --json reports/vehicle-sw-orderiso17/run.json   # ~6.7 s
python3 experiments/vehicle_sw/order_isolation_shuffle/gate_isolation17.py \
    --from-json reports/vehicle-sw-orderiso17/run.json \
    --gate-json reports/vehicle-sw-orderiso17/gate.json \
    --txt reports/vehicle-sw-orderiso17/gate-run.txt   # 1208/1208 PASS (model 173 · normal 92 · scenario 706 · contract 182 · replay 55)
python3 -m pytest tests/unit/test_order_isolation_shuffle.py -q            # 117 passed
```
