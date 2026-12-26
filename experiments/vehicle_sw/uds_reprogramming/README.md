# 가상 UDS 재프로그래밍(0x34/0x36/0x37) 흐름 제어·주소 검증 결함 주입 (차량 SW QA #18)

차량 SW QA 시리즈의 열여덟 번째 편. 실제 차량·ECU·부트로더·플래시 메모리·상용
진단기 없이 **표준 라이브러리만으로** UDS(ISO 14229 스타일 합성 규칙)
재프로그래밍 서비스 0x34 RequestDownload · 0x36 TransferData · 0x37
RequestTransferExit 를 처리하는 가상 ECU 를 만들고, 주소·정렬 검증 누락, 세션·
보안 게이트 누락, 블록 시퀀스 카운터(BSC) 건너뜀·중복·래핑 오류, 블록 길이 초과,
재전송 오프셋 어긋남, 조기 0x37·CRC 불일치 수락, 쓰기 비트 반전, 전원 차단 시
미완 플래그 누락, NRC 매핑 오답을 주입했다.

가상 메모리 맵은 32비트 주소다. 부트로더 영역 0x0000_0000~0x0001_0000 은 0x34
대상이 아니고, 애플리케이션 영역은 0x0001_0000~0x0001_2000(8 KiB, 정렬 32바이트)
하나다. 8,192바이트 가상 이미지(앞 8,188바이트 본문 + 뒤 4바이트 CRC-32)를 32바이트
블록 256개(BSC 0x01~0xFF → 0x00 래핑)로 내려 쓴다. `maxNumberOfBlockLength` 는
0x22(34 = SID 1 + BSC 1 + 데이터 32)다.

재프로그래밍 스케줄은 10,304 ms 여섯 구간이다. 명목 다운로드(0~2,376 ms) →
검증 프로브 17개(2,376~6,072 ms) → 플래시 쓰기 중 전원 차단(6,072~7,112 ms) →
중단·재전송(7,112~7,472 ms) → CRC 불일치 불량 이미지(7,472~7,896 ms) →
복구 다운로드(7,896~10,304 ms). 감독관은 8개 도메인(ACCESS · ADDRESS · BSC ·
LENGTH · FLOW · DATA · NVM · NRC)의 불변식을 감시한다. 고정 시드(SplitMix64 ·
20261241)로 정상 흐름 3갈래 × 200회, 결함 시나리오 14종 × 200회 + 의도된 한계
1종 × 200회 + 같은 시드 정상 대조 200회/종을 측정했다. 개인 학습 목적의 합성
시뮬레이션이며 서비스 규칙·시간 상수·결함 코드는 모두 합성 값이다.

## 구성

| 경로 | 역할 |
|---|---|
| `prog_model.py` | 메모리 맵 상수 · 시드·키 파생 `seed_for`·`derive_key` · 이미지 `make_image`·`corrupt_image` · 요청 인코더 · 기준/결함 공용 `ProgrammingEcu`(서비스 7종 · NRC 10종 · 전송 상태 `Transfer` · NVM `app_valid`/`prog_in_progress`/`flash`·마모) · 불일치 분류 `classify_mismatch` · `ReprogMonitor`(도메인 8 · 래치 · cascade) · 합성 결함 코드 15종(E811~E8FF) |
| `prog_sim.py` | 스케줄 `build_schedule` · 시나리오 15종 스펙 · 타임라인 실행 `_run_timeline` · 정상 3갈래 · 대조 `run_control` · 요약 · 벡터 `build_vectors` · `run_experiment()` |
| `gate_reprog18.py` | 수치 계약 1,332개 검사 게이트 — `reports/vehicle-sw-reprog18/run.json` · `gate.json` · `gate-run.txt` |

## 합성 재프로그래밍 규칙

- **세션·보안**: 0x10 01/02/03 세션 전환(세션 전환 시 보안 해제·전송 초기화),
  0x27 01 시드 → 0x27 02 키(합성 파생). 0x34·0x36·0x37 은 프로그래밍 세션
  + 보안 해제에서만 허용한다(아니면 7F xx 7F / 7F xx 33).
- **지우기**: `31 01 FF 00` 은 프로그래밍 세션 + 해제 상태에서만. 플래시를 0xFF 로
  채우고 `app_valid=False` · `prog_in_progress=True` · 마모 +1 을 세운다(예산 16).
- **0x34**: `34 00 44 <4B 주소> <4B 길이>` → 주소 범위 → 길이 범위 → 정렬 순으로
  검증하고 실패하면 7F 34 31(형식 오류 13 · 세션 7F · 보안 33 · 중복 전송 24).
  성공하면 `74 20 00 22`.
- **0x36**: `36 <BSC> <데이터>` → 데이터 1~32바이트(요청 ≤ 34). 직전과 같은 BSC 는
  재전송으로 보고 76 만 돌려주고 쓰지 않는다. 다음 기대 카운터가 아니면
  7F 36 73(전송 정지). 0xFF 다음은 0x00 으로 래핑한다.
- **0x37**: 받은 양이 요청 길이와 같아야 하고(아니면 7F 37 24), CRC-32 를 플래시에서
  읽어 마지막 4바이트와 비교한다(불일치 7F 37 72). 성공하면 `app_valid=True` ·
  `prog_in_progress=False` · `77`.
- **부팅 판정**: `app_valid and not prog_in_progress` 일 때만 app, 아니면
  bootloader. 0x11 01 리셋과 전원 투입에서 판정한다.
- **전원 차단**: 40블록(1,280바이트)을 쓰던 중 400 ms 전원을 끊고 다시 넣는다.
  휘발성 상태(세션·보안·전송)는 사라지고 NVM 상태는 남는다.

## 스케줄 10,304 ms · 705 교환

| 구간 | 시간 ms | 내용 |
|---|---:|---|
| 명목 다운로드 | 0~2,376 | 10 02 → 27 01/02 → 31 01 FF 00 → 34 → 블록 1~10 · BSC 0x0C 오답 1회 · 재전송 · 12~256(256번째 BSC 0x00) → 37 → 11 01 → 부팅 관측 |
| 검증 프로브 17개 | 2,376~6,072 | 재장전(10 01 · 10 02 · 27 01 · 27 02 = 160 ms) 뒤 프로브: 주소 1 · 길이 2 · 정렬 2 · 세션/보안 3 · 형식 2 · 전송 없음 2 · BSC 시작 오답 · 길이 초과 · BSC 건너뜀 · 중복 BSC · 조기 0x37 |
| 전원 차단 | 6,072~7,112 | 재장전 → 지우기 → 34 → 블록 40개(6,312~6,624) → 6,632 전원 차단 → 7,032 전원 투입 → 7,072 부팅 관측(기준 bootloader) |
| 중단·재전송 | 7,112~7,472 | 재장전 → 지우기 → 34 → 블록 1~3 → BSC 0x05 오답(73) → 0x04 재전송 → 조기 37(24) → 10 01 |
| 불량 이미지 | 7,472~7,896 | 재장전 → 지우기 → 34(256바이트) → 8블록 → 37(CRC 불일치 72) → 11 01 → 부팅 관측(bootloader) |
| 복구 다운로드 | 7,896~10,304 | 재장전 → 지우기 → 34 → 256블록 → 37(77) → 11 01 → 부팅 관측(app) |

- 요청 간격 40 ms · 블록 슬롯 8 ms · 부팅 관측은 리셋·전원 투입 +40 ms ·
  이상 래치 300 ms. 프로브 반환 지점 `probe_mid` = 4,136 ms.
- 프로브 17개는 `재장전 4교환 + 프로브`로 재장전 시간이 매번 160 ms 다.
- 시나리오 결함 창은 구간 경계에서 읽는다 — 명목 전체, 프로브 앞(2,376~4,136) ·
  뒤(4,136~6,072), 전원 차단, 중단·재전송, 불량 이미지, 시행 전체(한계).

## 시나리오 15종 (합성 값)

결함 스위치는 시나리오별 `fault_start_ms`~`fault_end_ms` 창에서 켜진다.

| 시나리오 | 결함 주입 (창 ms) | 기대 감독 사유 (도메인) | 첫 탐지 ms | 복구 ms |
|---|---|---|---:|---:|
| `addr_out_of_range_accepted` | 2376~4136 주소 범위 검사 누락 | addr_out_of_range_accepted (ADDRESS) | 160 | 2836 |
| `length_out_of_range_accepted` | 2376~4136 길이 범위 검사 누락 | length_out_of_range_accepted (ADDRESS) | 360 | 3236 |
| `alignment_violation_accepted` | 2376~4136 정렬 검사 누락 | alignment_violation_accepted (ADDRESS) | 760 | 3636 |
| `unauthorized_session_request` | 2376~4136 세션·보안 게이트 누락 | unauthorized_session_request (ACCESS) | 1200 | 4396 |
| `bsc_skip_accepted` | 4136~6072 건너뛴 BSC 수락 | bsc_skip_accepted (BSC) | 1000 | 6332 |
| `bsc_duplicate_rejected` | 4136~6072 중복 BSC 73 거부 | bsc_duplicate_rejected (BSC) | 1672 | 6108 |
| `bsc_wrap_error` | 0~2376 0xFF 뒤 0x01 기대 | bsc_wrap_error (BSC) | 2248 | 6332 |
| `max_block_length_exceeded` | 4136~6072 길이 검사 누락 | max_block_length_exceeded (LENGTH) | 1224 | 6332 |
| `resend_after_abort_mismatch` | 7112~7472 재전송 오프셋 +32 | resend_offset_mismatch (DATA) | 272 | 7692 |
| `transfer_exit_early_accepted` | 4136~6072 조기 0x37 수락 | transfer_exit_early_accepted (FLOW) | 1896 | 7392 |
| `checksum_fail_accepted` | 7472~7896 CRC 검사 누락 | checksum_fail_accepted (DATA) | 304 | 8156 |
| `flash_write_bitflip_undetected` | 0~2376 100번째 블록 비트 반전 | flash_write_bitflip_undetected (DATA) | 1000 | 6332 |
| `power_loss_incomplete_flag_missing` | 6072~7112 지우기 미완 플래그 누락 | incomplete_flag_missing (NVM) | 1000 | 7856 |
| `nrc_mapping_error` | 2376~4136 31→12 · 73→22 | nrc_mapping_error (NRC) | 160 | 3636 |
| `erase_wear_unobservable` (한계) | 0~10304 지우기 마모 4배 | 탐지 없음 — 0/200 | — | — |

- 같은 시드 정상 대조(결함 끔) 200회/종 — 탐지 사유 0건·오탐 0.
- 격리 불변식: 기대 도메인 밖 결함 사유 0 — 14종 모두 영향 도메인 1개.
- 첫 탐지 시각(ms)은 `fault_start_ms` 기준 상대 값이다. 고정 스크립트라 200회 모두
  같은 값이다.
- 복구 시각 = 마지막 결함 이벤트 + 300 ms 래치 창과 도메인 점검 통과 관측 중
  늦은 쪽. `bsc_skip_accepted`·`bsc_wrap_error`·`max_block_length_exceeded`·
  `flash_write_bitflip_undetected` 는 플래시가 지워지는 전원 차단 구간의 지우기
  (6,232 ms)에서 수렴한다. `transfer_exit_early_accepted` 는 중단·재전송의 조기
  0x37(7,392 ms), `power_loss_incomplete_flag_missing` 은 불량 이미지의 부팅 관측
  (7,856 ms), `checksum_fail_accepted` 는 복구 구간 지우기(8,056 ms)다.

## 감독관 — 도메인 8 · 사유 14종 + 미분류 센티널 1종

감독관은 기준 ECU(결함 스위치 없음)와 결함 ECU 를 같은 요청 스트림으로 나란히
돌려 응답·플래시·상태·부팅 판정을 대조한다. 어긋난 관측은 사유 키로 래치하고,
해당 도메인의 점검이 통과한 관측이 나오면 그 도메인의 래치를 해소한다. 두 ECU 의
상태(세션·보안·시드·전송·NVM·플래시)가 아직 어긋나 있는 동안의 후속 불일치는
cascade 로 묶어 처음 사유 하나로 센다.

| 사유 (도메인) | 어기면 | 코드 |
|---|---|---|
| `unauthorized_session_request` (ACCESS) | 세션·보안 없이 0x34 수락 | E811 |
| `addr_out_of_range_accepted` (ADDRESS) | 범위 밖 0x34 주소 수락 | E821 |
| `length_out_of_range_accepted` (ADDRESS) | 영역을 넘는 0x34 길이 수락 | E822 |
| `alignment_violation_accepted` (ADDRESS) | 정렬 위반 0x34 수락 | E823 |
| `bsc_skip_accepted` (BSC) | 건너뛴 BSC 수락 | E831 |
| `bsc_duplicate_rejected` (BSC) | 중복 BSC 재전송 거부 | E832 |
| `bsc_wrap_error` (BSC) | 0xFF 뒤 0x00 대신 0x01 기대 | E833 |
| `max_block_length_exceeded` (LENGTH) | maxNumberOfBlockLength 초과 수락 | E841 |
| `transfer_exit_early_accepted` (FLOW) | 미완 전송 0x37 조기 수락 | E851 |
| `resend_offset_mismatch` (DATA) | 73 뒤 재전송 블록 오프셋 어긋남 | E861 |
| `checksum_fail_accepted` (DATA) | CRC 불일치 이미지 0x37 수락 | E862 |
| `flash_write_bitflip_undetected` (DATA) | 쓰기 비트 반전을 버퍼 CRC로 통과 | E863 |
| `incomplete_flag_missing` (NVM) | 전원 차단 뒤 부분 이미지 부팅 | E871 |
| `nrc_mapping_error` (NRC) | 부정 응답 코드 매핑 오답 | E881 |
| `unclassified_mismatch` (NRC) | 분류되지 않은 불일치(미발생 센티널) | E8FF |

- 응답 불일치는 `classify_mismatch` 가 규칙 키(addr_range · length_range ·
  alignment · session · security · format · bsc_wrong · checksum)와 기준 응답으로
  사유를 정한다. 같은 부정 응답끼리 코드가 다르면 NRC 다.
- 플래시 대조는 0x36 · 0x37 · 0x31 교환에서만 한다 — 응답이 같아도 플래시 내용이
  다르면 DATA 사유다(73 뒤 재전송이면 `resend_offset_mismatch`, 아니면
  `flash_write_bitflip_undetected`).
- 부팅 관측은 0x11 01 리셋과 전원 투입 +40 ms 마다 한다 — 기준과 결함의 부팅 모드가
  다르면 NVM 사유다.

## 고정 벡터

- 메모리 맵: app_base 0x00010000(65536) · app_end 0x00012000(73728) · app_size
  8192 · align 32 · max_block_data 32 · max_block_length 34 · max_blocks 256 ·
  small_size 256(8블록) · bsc 0xFF→0x00 · erase_budget 16 · wear_multiplier 4 ·
  bitflip_block 100(offset 3168).
- 시드·키(시행 시드 20261241): seed `AFC1DEE7` · key `681804DF` · 틀린 키 `6818045F`.
- 이미지(시행 시드 20261241): CRC `FE4AA4E0` · 다이제스트 `ab1c7a5f852bf7c2` ·
  block1 `7295EEE3…603B997` · block100 `3880B000…0F0875` · block256 `513CB7D5…
  FE4AA4E0`. 불량 이미지(256바이트) CRC `19009515` · 다이제스트 `c6f237672d1b6f90`.
- 프로브 요청→응답 34행: `p01:addr_low 3400440000F00000002000 → 7F3431` ·
  `p06:download → 7F347F` · `p08:download → 7F3433` · `p09:format_truncated
  3400440001 → 7F3413` · `p13:b_skip_start → 7F3673` · `p14:b02_too_long 33바이트
  → 7F3613` · `p15:b03_skip → 7F3673` · `p16:b01_dup → 7601` ·
  `p17:exit_early 37 → 7F3724` · `p13:download → 74200022`.
- Wilson 95 % 구간: 0/600 [0.0, 0.6362] · 0/200 [0.0, 1.8845] · 200/200
  [98.1155, 100.0] · 180/200 [85.0594, 93.433] · 0/3000 [0.0, 0.1279].

## 실측 (2026-12-26 · Linux x86_64 · 4 vCPU · CPython 3.12.16 · 고정 시드 20261241 · 약 22.9초)

| 갈래 | 무엇을 쟀나 | 실측 |
|---|---|---|
| 정상 3갈래 × 200회 | 오탐·여유 | 명목 다운로드 52,800교환(블록 51,200·지우기 200·리셋 200·부팅 200) · 검증 프로브 20,400(블록 1,600·중복 200·부정 3,200) · 전원 차단·복구 67,800(블록 61,600·지우기 800·부팅 600·전원 200·부정 600) → **0/600 (0.0 %, Wilson 상한 0.6362 %)** · 교환 141,000 · 블록 114,400 · 중복 200 · 지우기 1,000 · 리셋 600 · 부팅 800 · 전원 200 · 부정 4,000 · 긍정 137,000 · 이벤트 0 |
| ADDRESS 3종 | 0x34 주소·길이·정렬 | addr_out_of_range 160 ms(복구 2836) · length_out_of_range 360 ms(2건/시행·3236) · alignment_violation 760 ms(2건·3636) — 200/200 |
| ACCESS 1종 | 세션·보안 게이트 | unauthorized_session_request 1200 ms(3건/시행·4396) — 200/200 |
| BSC 3종 | 카운터 | bsc_skip 1000 ms(11건·6332) · bsc_duplicate_rejected 1672 ms(1건·6108) · bsc_wrap_error 2248 ms(18건·6332) — 200/200 |
| LENGTH 1종 | 블록 길이 | max_block_length_exceeded 1224 ms(10건·6332) — 200/200 |
| FLOW 1종 | 0x37 조기 | transfer_exit_early_accepted 1896 ms(1건·7392) — 200/200 |
| DATA 3종 | 재전송·CRC·비트 | resend_after_abort_mismatch 272 ms(2건·7692) · checksum_fail_accepted 304 ms(2건·8156) · flash_write_bitflip 1000 ms(173건·6332) — 200/200 |
| NVM 1종 | 전원 차단 미완 | power_loss_incomplete_flag 1000 ms(1건·7856) — 200/200 |
| NRC 1종 | 부정 응답 코드 | nrc_mapping_error 160 ms(5건·3636) — 200/200 |
| 의도된 한계 | 지우기 마모 4배 | erase_wear_unobservable — 마모 5→20(예산 16) · 사유 0 · 탐지 **0/200**(Wilson 상한 1.8845 %) |
| 합계 · 게이트 | 탐지·격리·복구·계약 | 탐지 14종 × 200회 = **2,800/2,800 (100.0 %, Wilson 하한 99.863 %)** · 격리 3,000 · 복구 3,000 · 한계 0/200 · 대조 오탐 **0/3,000**(상한 0.1279 %) · 교환 2,115,000 · 블록 1,716,000 · 중복 3,000 · 지우기 15,000 · 리셋 9,000 · 부팅 12,000 · 전원 3,000 · 부정 60,000 · 결함 이벤트 46,400 · **1,332/1,332 PASS**(model 230 · normal 90 · scenario 736 · contract 206 · replay 70) · 단위 테스트 114 · 대표 시행 64이벤트(2536 ms `addr_out_of_range_accepted`) · 재현 다이제스트 `3da82cc3…72054741` 일치 |

핵심 교훈: ① **0x34 검증은 문이 셋이다** — 세션·보안(ACCESS), 주소·길이·정렬
(ADDRESS), 형식(LENGTH)이 각각 다른 코드 경로다. 게이트를 하나 빼도 세션 1종과
주소 3종 시나리오가 200/200 으로 잡고, 각자 다른 시점(160·360·760·1,200 ms)에
걸린다. ② **카운터는 세 자리에서 어긋난다** — 건너뜀은 73을 내야 할 자리에 76을
냈고(1000 ms), 중복 재전송은 76을 내야 할 자리에 73을 냈으며(1672 ms), 래핑은
0x00 대신 0x01을 기대해 256번째 블록(2,248 ms)에서 깨졌다. ③ **전송 정지 뒤의
재전송은 오프셋이 계약이다** — 잘못된 BSC 0x05 뒤 0x04 재전송을 응답은 76으로
같지만 플래시에는 오프셋 128에 쓰여(272 ms) 플래시 대조로만 잡힌다. ④ **CRC 는
어디를 읽는지가 계약이다** — 불량 이미지를 77로 통과시키는 결함(304 ms)은 0x37
응답에서, 100번째 블록의 1비트 반전은 플래시를 읽지 않고 버퍼로 CRC 를 계산해
통과하므로 플래시 대조(1000 ms)에서만 잡힌다. ⑤ **전원 차단은 NVM 문이다** —
지우기가 미완 플래그를 세우지 않으면 40블록(1,280바이트)을 쓰다 400 ms 끊고 다시
넣은 부팅(7,072 ms·1000 ms)에서 부분 이미지를 app 으로 올린다. ⑥ **NRC 는 부정
응답끼리 코드가 다르면 잡힌다** — 0x31→0x12 · 0x73→0x22 매핑 오답은 상태를
바꾸지 않아 NRC 도메인으로만 격리된다. ⑦ **상태 감독관은 마모를 못 본다** — 지우기
5회가 마모 5→20(예산 16)으로 불어나도 응답·플래시·부팅이 모두 기준과 같으면 사유
0건(한계 0/200). 한계: 실제 차량·ECU·부트로더·플래시가 아닌 표준 라이브러리 합성
시뮬레이션이고 서비스 7종·루틴 1종·영역 1개(8 KiB)·블록 32바이트·시드 고정·CRC-32
하나·단일 전원 차단 1회로 단순화했으며 ISO-TP·CAN 프레임·P2/P2*·펌웨어 서명·
A/B 파티션·다중 이미지·실제 플래시 셀 특성은 넣지 않았다. 다음 편 후보: 진단
방화벽과 세션별 서비스 허용 목록, 0x2F·0x31 보안 레벨 매트릭스, SecOC(CMAC) 키
수명, 시즌 3 중간 점검.

## 실행

```bash
python3 experiments/vehicle_sw/uds_reprogramming/prog_sim.py \
    --json reports/vehicle-sw-reprog18/run.json   # ~22.9 s
python3 experiments/vehicle_sw/uds_reprogramming/gate_reprog18.py \
    --from-json reports/vehicle-sw-reprog18/run.json \
    --gate-json reports/vehicle-sw-reprog18/gate.json \
    --txt reports/vehicle-sw-reprog18/gate-run.txt   # 1332/1332 PASS
python3 -m pytest tests/unit/test_uds_reprogramming.py -q          # 114 passed
```
