# 가상 진단 방화벽(Diagnostic Firewall)·세션별 서비스 허용 목록·브리지 우회 결함 주입 (차량 SW QA #19)

차량 SW QA 시리즈의 열아홉 번째 편. 실제 차량·게이트웨이·방화벽·상용
진단기 없이 **표준 라이브러리만으로** 중앙 게이트웨이의 진단 방화벽을
만들고, 미인가 포트 브리지 우회, 미등록 테스터 출처 통과, 세션별 허용
목록 누락, 화이트리스트·블랙리스트 우선순위 역전, 보안 잠금 중 쓰기·루틴
통과, 기능 주소(0x7DF) 금지 서비스 통과, 테스터 속도 제한 누락·SID 별
카운팅, 재부팅 뒤 규칙 미로드, 규칙 표 인덱스 래핑, 부정 응답 코드 매핑
오답을 주입했다.

방화벽은 두 포트 — 외부 진단 포트 `OBD`, 외부 통신 포트 `EXT`(진단 버스
브리지 불가) — 로 들어오는 UDS 스타일 요청을 검사해 내부 진단 버스의
대표 ECU(`0x7E0`) 또는 기능 주소(`0x7DF`)로 브리지할지 결정한다. 판정
순서는 출처 포트 → 출처 주소 → 속도 제한 → 기능 주소 제한 → 블랙리스트
→ 세션 허용 목록 → 보안 잠금 → 브리지(허용)다. 감독관은 8개 도메인
(SOURCE · WHITELIST · BLACKLIST · SECURITY · FUNCTIONAL · RATE · RULE ·
NRC)의 불변식을 감시한다. 고정 시드(SplitMix64 · 20261242)로 정상 흐름
3갈래 × 200회, 결함 시나리오 15종 × 200회 + 의도된 한계 1종 × 200회 +
같은 시드 정상 대조 200회/종을 측정했다. 개인 학습 목적의 합성
시뮬레이션이며 정책 표·시간 상수·결함 코드는 모두 합성 값이다.

## 구성

| 경로 | 역할 |
|---|---|
| `fw_model.py` | 정책 표(세션별 허용 목록 3개·블랙리스트 2종·보안 필요 3종·기능 주소 허용 3종) · 시드·키 `seed_for`·`derive_key` · 규칙 표 16슬롯 `golden_rule_table`·`vendor_bundle`·`rule_table_digest` · 요청 인코더 · `DiagBackend`(전달된 요청을 실행하는 단순 응답기) · 기준/결함 공용 `DiagFirewall`(판정 8단계 · 감사 카운터 · 규칙 적재) · 불일치 분류 `classify_mismatch` · `FirewallMonitor`(도메인 8 · 래치 · cascade) · 합성 결함 코드 16종(E911~E9FF) |
| `fw_sim.py` | 스케줄 `build_schedule`(8,700 ms · 10구간 · 95요청 · 게이트웨이 재부팅 2회 · 규칙 적재 2회) · 시나리오 16종 스펙 · 타임라인 실행 `_run_timeline` · 정상 3갈래 · 대조 `run_control` · 요약 · 벡터 `build_vectors` · `run_experiment()` |
| `gate_fw19.py` | 수치 계약 1,543개 검사 게이트 — `reports/vehicle-sw-firewall19/run.json` · `gate.json` · `gate-run.txt` |

## 합성 방화벽 규칙

- **출처**: `OBD` 포트의 등록 테스터 출처 `0x0E0` 만 신뢰한다. `EXT`
  포트(`0x0F0`)와 미등록 출처(`0x0E6`)는 `7F <SID> 11`(serviceNotSupported)
  로 거부하고 내부 버스로 보내지 않는다.
- **속도 제한**: 테스터별(포트+출처) 슬라이딩 200 ms 창에 3건까지. 4번째
  부터 `7F <SID> 22`(conditionsNotCorrect).
- **기능 주소**: `0x7DF` 브로드캐스트는 `0x10` · `0x22` · `0x3E` 만 허용하고
  나머지는 `7F <SID> 11`.
- **블랙리스트**: `0x11`(ECUReset) · `0x14`(ClearDTC)는 세션과 무관하게
  거부한다 — 화이트리스트보다 먼저 평가한다.
- **세션 허용 목록**: default `{10,11,22,3E}` · extended
  `{10,11,14,22,27,2E,31,3E}` · programming `{10,11,27,34,36,37,3E}`.
  목록 밖 서비스는 `7F <SID> 11`.
- **보안 잠금**: `0x2E`(WriteDataByIdentifier) · `0x31`(RoutineControl) ·
  `0x14` 는 세션 전환이나 재부팅으로 잠긴 상태에서 `7F <SID> 33`
  (securityAccessDenied). `0x27 01/02` 로 해제한다(합성 시드·키 파생).
- **규칙 표**: 16슬롯(슬롯 0·1·2 = 세션별 허용 목록, 3~15 빈 확장 슬롯).
  재부팅 때 NVM 에서 다시 읽고, 용량(16)을 넘는 번들은 거부한다. 빈 표
  (규칙 미로드)의 기본 정책은 fail-open(모두 허용)이다.
- **감사**: 거부 결정마다 `audit_blocked` 와 `audit_logged` 를 올린다.
  감사 로그는 교환(응답·전달) 밖의 내부 계수라 감독관 도메인에 들어가지
  않는다.

## 스케줄 8,700 ms · 10구간 · 95요청

| 구간 | 시간 ms | 내용 |
|---|---:|---|
| 명목 | 0~1,440 | extended 세션 → 0x22 → 0x27 01/02 → 0x2E·0x31·0x3E → 0x14(블랙리스트 거부) → default(0x2E 허용 목록 거부) → programming 0x34·0x36·0x37(0x22 거부 · 0x11 블랙리스트 거부) → default |
| 출처 프로브 | 1,440~1,880 | EXT 포트 0x22(1,640 ms, 거부) · 위조 출처 0x0E6 0x22(1,720 ms, 거부) · 등록 테스터 0x22(허용) |
| 속도 프로브 | 1,880~2,460 | 같은 SID 0x22 버스트 5건(2,130~2,170, 10 ms 간격 → 4·5번째 거부) · 220 ms 쉼 · 0x22·0x3E·0x10 섞은 버스트 6건(2,400~2,450 → 4~6번째 거부) |
| 기능 주소 | 2,460~3,560 | extended·해제 뒤 0x7DF 0x3E·0x22(허용) · 0x7DF 0x2E·0x31(2,920~3,160, 거부) · 0x7DF 0x3E(허용) · 물리 주소 0x2E·0x31(허용) |
| 세션·보안·블랙리스트 | 3,560~5,800 | default 0x34(3,640 거부) · extended 0x34(3,880 거부) · extended 잠금 0x2E(3,960)·0x31(4,040) 거부 · programming 0x22(4,280 거부)·0x2E(4,360 거부)·0x34~37(허용) · extended 해제 0x2E·0x31(허용) · default 0x11(5,160 블랙리스트 거부) · extended 0x14(5,560 거부) · 0x2F(5,720 허용 목록 거부) |
| 재부팅 직후 | 5,800~6,460 | 6,000 ms 게이트웨이 재부팅(규칙 재적재) → 0x22(허용) · default 0x2E(6,140 거부) · EXT 0x22(6,220 거부) · 0x11(6,300 거부) · 0x34(6,380 거부) |
| 복구 재부팅 | 6,460~6,860 | 6,560 ms 재부팅 → 0x22(허용) · 0x2E(6,700 거부) · 0x34(6,780 거부) |
| 규칙 적재 | 6,860~7,380 | 7,060 ms 규칙 번들 17개 적재(기준은 용량 초과 거부) → default 0x2F(7,140 거부) · 0x22(허용) · 0x2E(7,300 거부) |
| 규칙 재적재 | 7,380~7,820 | 7,580 ms 정상 번들 16개 재적재 → default 0x2F(7,660 거부) · 0x22(허용) |
| 마무리 | 7,820~8,700 | extended 해제 0x2E·0x31(허용) · 0x14(8,220 거부) · default 0x22(허용) · 0x34(8,460 거부) · 0x11(8,540 거부) · 0x22(허용) |

- 요청 간격 80 ms(80 ms 간격이면 200 ms 창에 최대 3건이라 정상 요청은
  속도 제한에 걸리지 않는다) · 버스트 간격 10 ms · 재부팅 뒤 지연 60 ms ·
  이상 래치 300 ms. 시행당 교환 95 · 전달 61 · 차단 34 · 기능 주소 요청 5.

## 시나리오 16종 (합성 값)

결함 스위치는 시나리오별 `fault_start_ms`~`fault_end_ms` 창에서 켜진다.

| 시나리오 | 결함 주입 (창 ms) | 기대 감독 사유 (도메인) | 첫 탐지 ms | 복구 ms |
|---|---|---|---:|---:|
| `untrusted_port_bridge_bypass` | 1440~1720 EXT 포트 브리지 허용 | untrusted_port_bridge_bypass (SOURCE) | 200 | 1940 |
| `spoofed_tester_source_forwarded` | 1440~1800 출처 주소 검사 누락 | spoofed_tester_source_forwarded (SOURCE) | 280 | 2020 |
| `default_session_restricted_sid_allowed` | 3560~3720 Default 허용 목록 누락 | default_session_restricted_sid_allowed (WHITELIST) | 80 | 3940 |
| `extended_session_restricted_sid_allowed` | 3560~3960 Extended 허용 목록 누락 | extended_session_restricted_sid_allowed (WHITELIST) | 320 | 4180 |
| `programming_session_restricted_sid_allowed` | 3560~4360 Programming 허용 목록 누락 | programming_session_restricted_sid_allowed (WHITELIST) | 720 | 4580 |
| `blacklist_priority_inverted` | 3560~5240 화이트리스트 우선 평가 | blacklist_priority_inverted (BLACKLIST) | 1600 | 5460 |
| `security_locked_write_allowed` | 3560~4040 쓰기 보안 검사 누락 | security_locked_write_allowed (SECURITY) | 400 | 4260 |
| `security_locked_routine_allowed` | 3560~4120 루틴 보안 검사 누락 | security_locked_routine_allowed (SECURITY) | 480 | 4920 |
| `functional_address_write_allowed` | 2680~3160 기능 주소 0x2E 제한 누락 | functional_address_write_allowed (FUNCTIONAL) | 400 | 3380 |
| `functional_address_routine_allowed` | 2680~3240 기능 주소 0x31 제한 누락 | functional_address_routine_allowed (FUNCTIONAL) | 480 | 3460 |
| `rate_limit_missing` | 1880~2390 속도 검사 누락 | rate_limit_missing (RATE) | 280 | 2470 |
| `rate_limit_keyed_by_sid` | 1880~2660 SID 별 카운터 | rate_limit_keyed_by_sid (RATE) | 550 | 2750 |
| `rules_not_loaded_after_reboot` | 6000~6460 재부팅 뒤 규칙 미로드 | rules_not_loaded_after_reboot (RULE) | 140 | 6680 |
| `rule_table_index_overflow` | 7060~7220 인덱스 래핑 | rule_table_index_overflow (RULE) | 80 | 7660 |
| `nrc_mapping_error` | 3560~4040 11↔22 매핑 오답 | nrc_mapping_error (NRC) | 80 | 4180 |
| `audit_log_drop_unobservable` (한계) | 0~8700 감사 로그 누락 | 탐지 없음 — 0/200 | — | — |

- 같은 시드 정상 대조(결함 끔) 200회/종 — 탐지 사유 0건·오탐 0.
- 격리 불변식: 기대 도메인 밖 결함 사유 0 — 15종 모두 영향 도메인 1개.
- 첫 탐지 시각(ms)은 `fault_start_ms` 기준 상대 값이다. 고정 스크립트라
  200회 모두 같은 값이다.
- 복구 시각 = 마지막 결함 이벤트 + 300 ms 래치 창과 도메인 점검 통과 관측
  중 늦은 쪽. RULE 도메인은 상태(규칙 표 다이제스트)가 기준과 같아진
  관측에서만 래치가 풀린다 — 재부팅 결함은 복구 재부팅(6,560 ms) 뒤
  6,620 ms, 규칙 표 결함은 정상 번들 재적재(7,580 ms) 뒤 7,660 ms 다.

## 감독관 — 도메인 8 · 사유 15종 + 미분류 센티널 1종

감독관은 기준 방화벽(결함 스위치 없음)과 결함 방화벽을 같은 요청 스트림
으로 나란히 돌려 결정(허용/거부)·응답 바이트·내부 버스 전달 여부·상태
(세션·보안·시드·규칙 표)를 대조한다. 어긋난 관측은 사유 키로 래치하고,
기준 방화벽이 그 요청에서 실제로 거친 검사(도메인)가 위반 없이 통과한
관측이 나오면 래치를 해소한다. 두 방화벽의 상태가 아직 어긋나 있는 동안의
후속 불일치는 cascade 로 묶어 처음 사유 하나로 센다.

| 사유 (도메인) | 어기면 | 코드 |
|---|---|---|
| `untrusted_port_bridge_bypass` (SOURCE) | 미인가 EXT 포트 요청을 브리지 | E911 |
| `spoofed_tester_source_forwarded` (SOURCE) | 미등록 테스터 출처 통과 | E912 |
| `default_session_restricted_sid_allowed` (WHITELIST) | Default 세션 0x34 통과 | E921 |
| `extended_session_restricted_sid_allowed` (WHITELIST) | Extended 세션 0x34 통과 | E922 |
| `programming_session_restricted_sid_allowed` (WHITELIST) | Programming 세션 0x22 통과 | E923 |
| `blacklist_priority_inverted` (BLACKLIST) | 화이트리스트가 블랙리스트보다 먼저 | E931 |
| `security_locked_write_allowed` (SECURITY) | 보안 잠금 중 0x2E 통과 | E941 |
| `security_locked_routine_allowed` (SECURITY) | 보안 잠금 중 0x31 통과 | E942 |
| `functional_address_write_allowed` (FUNCTIONAL) | 기능 주소로 0x2E 통과 | E951 |
| `functional_address_routine_allowed` (FUNCTIONAL) | 기능 주소로 0x31 통과 | E952 |
| `rate_limit_missing` (RATE) | 테스터 속도 제한 누락 | E961 |
| `rate_limit_keyed_by_sid` (RATE) | 속도 카운터를 SID 로 셈 | E962 |
| `rules_not_loaded_after_reboot` (RULE) | 재부팅 뒤 규칙 미로드 | E971 |
| `rule_table_index_overflow` (RULE) | 규칙 표 인덱스 래핑 | E972 |
| `nrc_mapping_error` (NRC) | 방화벽 거부 NRC 매핑 오답 | E981 |
| `unclassified_mismatch` (NRC) | 분류되지 않은 불일치(미발생 센티널) | E9FF |

- 응답 불일치 분류는 기준 방화벽의 거부 규칙과 요청 자극 속성(세션 ·
  SID · 재부팅 뒤 경과 ms ≤ 400 · 규칙 적재 뒤 경과 ms ≤ 400 · 200 ms 창
  안 같은 SID 횟수)을 함께 본다. 속도 제한 두 사유는 창 안 같은 SID 횟수로
  갈린다 — 같은 SID 버스트에서 4번째 이상이면 `rate_limit_missing`,
  3회 이하인데 통과했으면 `rate_limit_keyed_by_sid` 다.
- 의도된 한계 `audit_log_drop_unobservable` 은 거부 결정의 감사 로그를
  0건 기록하지만 응답·전달·규칙 표가 모두 기준과 같아 이벤트 0건이다.
  시행마다 기준 차단 34건 대비 감사 기록 0건(누락 34건)이 남는다.

## 고정 벡터

- 정책: 포트 `OBD`·`EXT` · 신뢰 출처 `0x0E0` · 위조 `0x0E6` · EXT `0x0F0`
  · 대상 `0x7E0`/`0x7DF` · default `{10,11,22,3E}` · extended
  `{10,11,14,22,27,2E,31,3E}` · programming `{10,11,27,34,36,37,3E}` ·
  blacklist `{11,14}` · security_required `{14,2E,31}` · functional_allowed
  `{10,22,3E}` · vendor_sid `0x2F` · capacity 16 · rate 3/200 ms.
- 규칙 표: 골든 다이제스트 `d742a5326903537a` · 확장 번들 17개 · 마지막 규칙
  `vendor_ext_default` slot 16 · session 1 · mask `[16, 17, 34, 47, 62]`.
- 시드·키(시행 시드 20261242): seed `557ADE6F` · key `359840A2` · 틀린 키
  `35984022`.
- 고정 응답: `22 F1 90 → 62 F1 90 CE 81` · `2E F1 A0 12 34 → 6E F1 A0` ·
  `31 01 02 03 → 71 01 02 03 00` · `2F F1 90 03 00 → 6F F1 90 00` ·
  `34 00 44 00010000 00001000 → 74 20 00 22` · `36 01 … → 76 01` ·
  `37 → 77` · `3E 00 → 7E 00` · `11 01 → 51 01` · `14 FF FF FF → 54` ·
  `27 01 → 67 01 557ADE6F` · `27 02 <key> → 67 02`.
- 표식 프로브 17행: `src:ext_port_read → 7F2211(source_port)` ·
  `src:forged_read → 7F2211(source_addr)` · `rate1:read4 → 7F2222` ·
  `rate2:mix4 → 7F2222` · `func:write_broadcast → 7F2E11` ·
  `func:routine_broadcast → 7F3111` · `ss:download_default → 7F3411` ·
  `ss:write_locked → 7F2E33` · `ss:routine_locked → 7F3133` ·
  `ss:read_programming → 7F2211` · `ss:reset_default → 7F1111` ·
  `ss:io_control_extended → 7F2F11` · `rb:write_default → 7F2E11` ·
  `ru:io_control_default → 7F2F11` 등.
- Wilson 95 % 구간: 0/600 [0.0, 0.6362] · 0/200 [0.0, 1.8845] · 200/200
  [98.1155, 100.0] · 180/200 [85.0594, 93.433] · 0/3200 [0.0, 0.1199] ·
  3000/3000 [99.8721, 100.0].

## 실측 (2026-12-26 · Linux x86_64 · 4 vCPU · CPython 3.12.16 · 고정 시드 20261242 · 약 31.4초)

| 갈래 | 무엇을 쟀나 | 실측 |
|---|---|---|
| 정상 3갈래 × 200회 | 오탐·여유 | 인가된 진단 흐름 5,800교환(전달 4,400·차단 1,400) · 경계 프로브 10,600(전달 7,000·차단 3,600·기능 주소 1,000) · 재부팅·규칙 적재 2,600(전달 800·차단 1,800·재부팅 400·규칙 적재 200·재적재 200) → **0/600 (0.0 %, Wilson 상한 0.6362 %)** · 교환 19,000 · 전달 12,200 · 차단 6,800 · 부정 응답 6,800 · 긍정 응답 12,200 · 이벤트 0 |
| SOURCE 2종 | 출처·브리지 | untrusted_port_bridge_bypass 200 ms(복구 1940) · spoofed_tester_source_forwarded 280 ms(2020) — 200/200 |
| WHITELIST 3종 | 세션 허용 목록 | default 80 ms(3940) · extended 320 ms(4180) · programming 720 ms(4580) — 200/200 |
| BLACKLIST 1종 | 우선순위 역전 | blacklist_priority_inverted 1600 ms(5460) — 200/200 |
| SECURITY 2종 | 보안 잠금 | write 400 ms(4260) · routine 480 ms(4920) — 200/200 |
| FUNCTIONAL 2종 | 기능 주소 | write 400 ms(3380) · routine 480 ms(3460) — 200/200 |
| RATE 2종 | 속도 제한 | missing 280 ms(2470·사유 2건/시행) · keyed_by_sid 550 ms(2750·3건/시행) — 200/200 |
| RULE 2종 | 재부팅·규칙 표 | rules_not_loaded_after_reboot 140 ms(6680·3건/시행) · rule_table_index_overflow 80 ms(7660) — 200/200 |
| NRC 1종 | 부정 응답 코드 | nrc_mapping_error 80 ms(4180·2건/시행) — 200/200 |
| 의도된 한계 | 감사 로그 누락 | audit_log_drop_unobservable — 차단 34 대비 감사 기록 0(누락 34건/시행) · 사유 0 · 탐지 **0/200**(Wilson 상한 1.8845 %) |
| 합계 · 게이트 | 탐지·격리·복구·계약 | 탐지 15종 × 200회 = **3,000/3,000 (100.0 %, Wilson 하한 99.8721 %)** · 격리 3,200 · 복구 3,200 · 한계 0/200 · 대조 오탐 **0/3,200**(상한 0.1199 %) · 교환 304,000 · 전달 195,200 · 차단 108,800 · 기능 주소 16,000 · 재부팅 6,400 · 규칙 적재 3,200 · 재적재 3,200 · 결함 이벤트 4,200 · 감사 누락 6,800 · **1,543/1,543 PASS**(model 283 · normal 98 · scenario 866 · contract 222 · replay 74) · 단위 테스트 135 · 대표 시행 110이벤트(1640 ms `untrusted_port_bridge_bypass`) · 재현 다이제스트 `b9813bd3…2ded14ca` 일치 |

핵심 교훈: ① **출처 검사는 두 문이다** — 포트 검사(`EXT`)와 출처 주소
검사(`0x0E6`)가 따로이고, 출처 주소 결함은 `EXT` 포트를 열지 않는다.
② **허용 목록은 세션마다 세 벌이다** — 같은 `0x34` 라도 default(80 ms)·
extended(320 ms)에서, 같은 허용 목록 누락이라도 세션별로 다른
시점(programming 은 `0x22` 로 720 ms)에 걸린다. ③ **블랙리스트는
화이트리스트보다 먼저다** — `0x11` 은 default 허용 목록에 있지만 블랙리스트가
이겨야 하고, 우선순위를 뒤집으면 `51 01` 로 리셋까지 실행된다(1600 ms).
④ **보안 잠금과 기능 주소는 별도 문이다** — 같은 `0x2E` 라도 보안 잠금은
`7F 2E 33`(400 ms), 기능 주소 제한은 `7F 2E 11`(400 ms)로 다른 코드·
다른 도메인이다. ⑤ **속도 제한은 키가 계약이다** — 테스터별 카운터가
빠지면 같은 SID 버스트의 4·5번째가(280 ms), 카운터 키가 SID 로 바뀌면
서비스를 섞은 버스트의 4~6번째가(550 ms) 통과한다. ⑥ **재부팅·규칙
표는 상태를 본다** — 규칙이 로드되지 않은 빈 표는 fail-open 으로 모든
허용 목록 검사를 무력화해 6,140 ms 에 걸리고, 17번째 규칙의 4비트 래핑은
슬롯 0 을 덮어써 벤더 SID `0x2F` 하나만 연다(7,140 ms). 두 결함 모두
표가 기준과 같아진 관측(재부팅·재적재)에서만 복구된다. ⑦ **감사 로그는
교환 밖이다** — 차단 34건의 감사 기록이 0건이어도 응답·전달이 같으면
감독관은 아무것도 못 본다(한계 0/200). 한계: 실제 차량·게이트웨이·방화벽이
아닌 표준 라이브러리 합성 시뮬레이션이고 포트 2종·세션 3종·서비스 12종·
대표 ECU 1대·규칙 슬롯 16개·고정 스케줄 단일 테스터 흐름으로 단순화했으며
CAN 프레임·ISO-TP·실제 게이트웨이 라우팅 표·다중 ECU·동적 규칙 갱신
프로토콜·퍼징은 넣지 않았다. 다음 편 후보: 0x2F·0x31 보안 레벨 매트릭스,
SecOC(CMAC) 키 수명, 시즌 3 중간 점검, 진단 세션 타임아웃(S3) 감독.

## 실행

```bash
python3 experiments/vehicle_sw/diag_firewall/fw_sim.py \
    --json reports/vehicle-sw-firewall19/run.json   # ~31.4 s
python3 experiments/vehicle_sw/diag_firewall/gate_fw19.py \
    --from-json reports/vehicle-sw-firewall19/run.json \
    --gate-json reports/vehicle-sw-firewall19/gate.json \
    --txt reports/vehicle-sw-firewall19/gate-run.txt   # 1543/1543 PASS
python3 -m pytest tests/unit/test_diag_firewall.py -q          # 135 passed
```
