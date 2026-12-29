# SecOC CMAC·신선도 값·키 수명·재전송 공격 결함 주입 (차량 SW QA #23)

차량 SW QA 시리즈의 스물세 번째 편. 실제 차량·ECU·HSM·상용 AUTOSAR
SecOC 스택 없이 **표준 라이브러리만으로** 가상 송신기 1대와 가상 수신기
2대(기준·결함)를 만들고, SecOC 스타일 인증 PDU 의 신선도 값(FV) · 절단
MAC · 키 epoch · 재전송 · 동기화 · 인증 실패 잠금 · 빌드 시도 예산의 결함
14종과 의도된 한계 1종을 주입했다.

개인 학습·합성 가상 시뮬레이션이며 실제 차량 인증·실제 암호키·HSM·상용
AUTOSAR 스택 검증이 아니다. MAC 은 표준 라이브러리 `hmac` + `hashlib.sha256`
의 앞 3바이트(24비트)를 자른 합성 절단 MAC 이고, 키는 공개 교육용 라벨에서
파생한 합성 키다. 실제 키나 비밀 값은 전혀 쓰지 않는다.

## 구성

| 경로 | 역할 |
|---|---|
| `secoc_model.py` | 합성 FV(5B) · `AuthFrame`/`SyncFrame` · HMAC-SHA256 절단 MAC(24b) · 합성 epoch 키 파생 · `ReceiverState`(키 정책 · 길이 · MAC · 신선도 · 재전송 · 동기화 · 잠금 · 합성 결함 15종) · `build_result`(빌드 시도 예산 4) · `ControlMonitor` · SplitMix64 · Wilson 구간 |
| `secoc_sim.py` | 15구간 150스텝(80 ms · 12,000 ms) 스케줄 · 시나리오 14종 + 한계 1종 스펙 · 송신기 · 락스텝 타임라인 `_run_timeline` · 정상 3갈래 · 같은 시드 대조 · 고정 프로브 27행 · 대표 추적 · `run_experiment()` |
| `gate_secoc23.py` | 골든 계약 1,846개 검사 게이트 — `reports/vehicle-sw-secoc23/run.json` · `gate.json` · `gate-run.txt` |

## 합성 SecOC 규칙

- **신선도 값 FV(5바이트)**: TripCounter 16비트 + ResetCounter 8비트 +
  MessageCounter 16비트(빅엔디언). 비교는 `(trip, reset, message)` 사전순.
- **인증 PDU**: CAN ID `0x180` · 키 epoch(1B) · FV(5B) · 페이로드 8B ·
  절단 MAC(기본 3B = 24비트). FV 동기화 프레임은 CAN ID `0x7F0` ·
  제안 FV · FV_SYNC 도메인 MAC 이다.
- **도메인 분리 태그**: `SECOC23|AUTH_PDU|v1|` · `SECOC23|FV_SYNC|v1|` ·
  `SECOC23|GENERIC|v1|`. MAC 입력은 태그 + CAN ID(2B) + epoch(1B) +
  FV(5B) + 페이로드 길이(1B) + 페이로드다.
- **합성 키 epoch**: 0 · 1 · 2. 공개 라벨 `SECOC23-EDUCATIONAL-SYNTHETIC-KDF-ROOT-NOT-REAL`
  에서 `HMAC-SHA256(root, "SECOC23|KEY|v1|epoch=N")` 으로 파생한 32바이트.
  rotation 은 유예 400 ms 동안 직전 epoch 를 허용하고 그 뒤 만료한다.
- **검증 순서**: 잠금 확인 → epoch 정책 → MAC 길이 · 도메인 · MAC 비교 →
  신선도(중복 · 역순 · 창 4 초과 간격). 실패 3회면 480 ms 잠금.
- **FV 동기화 창**: 전진 폭 1..12 만 허용하고 0 이하 역행·창 밖은 거부.
- **빌드 시도 예산**: 한 빌드에 최대 4회 시도. 4회 모두 실패하면
  `BUILD_BUDGET_EXHAUSTED` 로 끝난다.
- **감독관 도메인 8**: FV · MAC · KEY · REPLAY · RESYNC · AUTH · LENGTH · CONFIG.
  기준·결함 수신기의 관측 상태와 응답을 락스텝으로 대조하고, 결함 창이
  닫힌 뒤 리셋/키 재적용에서 상태가 수렴하면 300 ms 래치 뒤 복구로 센다.

## 스케줄 12,000 ms · 15구간 · 150스텝

| 구간 | 시간 ms | 내용 |
|---|---:|---|
| `nominal_secure_flow` | 0~800 | 정상 인증 PDU · 중복(dup) · 이전 FV 거부 · 정상 5프레임 |
| `replay_window` | 800~1,600 | 960 ms 중복 FV 재전송(목표) → 리셋 세션 · 재전송 거부 회귀 |
| `order_inversion` | 1,600~2,400 | 1840 ms 현재 8 보다 낮은 msg 5 역순 수용(목표) |
| `resync_window` | 2,400~3,200 | 7프레임 유실 → 간격 거부 → 동기화 창 안 수용 → 13프레임 유실 → 2800 ms 창 밖 제안(목표) |
| `resync_rollback` | 3,200~4,000 | 3360 ms msg 5→2 역행 제안(목표) |
| `key_rotation_grace` | 4,000~4,800 | 4000 ms epoch 1 회전 → 유예 중 epoch 0 수용 → 4400 ms 만료 epoch 수용(목표) |
| `key_rotation_missing` | 4,800~5,600 | 4800 ms epoch 2 회전 미적용(목표) → 키 재적용 |
| `key_epoch_rollback` | 5,600~6,400 | 5600 ms 폐기 epoch 1 프레임 수용(목표) |
| `mac_freshness_binding` | 6,400~7,200 | 6480 ms FV 없는 MAC(FV 미결합) 수용(목표) |
| `payload_integrity` | 7,200~8,000 | 7280 ms 페이로드 1비트 변조 수용(목표) |
| `mac_prefix_compare` | 8,000~8,800 | 8080 ms MAC 앞 1바이트만 맞춘 위조 수용(목표) |
| `mac_length_mismatch` | 8,800~9,600 | 8880 ms 2바이트로 잘린 MAC 수용(목표) |
| `verify_fail_threshold` | 9,600~10,400 | 9600~9850 ms 실패 3회 잠금 무시 · 9840 ms 유효 프레임 수용(목표) |
| `build_attempt_budget` | 10,400~11,200 | 10400 ms 강제 실패 4회 뒤 5번째 빌드 시도 수용(목표) |
| `domain_separation` | 11,200~12,000 | 11280 ms GENERIC 도메인 MAC 을 AUTH 로 수용(목표) |

- 스텝 80 ms · 150스텝(0..11,920 ms) · 요청 동작은 구간별 10개.
- 정상 갈래는 3개다 — 전체 흐름(15구간) · 신선도·재전송·동기화(5구간:
  `nominal_secure_flow`~`resync_rollback`) · 키 회전·MAC·인증 잠금·빌드
  (10구간: `key_rotation_grace`~`domain_separation`).
- 시나리오마다 결함 스위치는 `fault_start_ms <= t < fault_end_ms` 창에서만
  켜지고, 단일 스텝 창은 10 ms 폭([t, t+10))이다. 검증 실패 임계 시나리오만
  연속 실패 3회 + 유효 프레임 1개를 덮도록 9600~9850 ms 다.
- 결함 창이 닫힌 뒤 첫 `RESET_SESSION`/`RELOAD_KEYS`/`ROTATE`에서 결함
  수신기가 기준 수신기 상태로 수렴한다. 한계 시나리오는 전 구간 키 복사를
  수행하지만 관측 상태·응답을 바꾸지 않는다.

## 시나리오 15종 (14 탐지 대상 + 1 의도된 한계)

| 시나리오 | 도메인 | 결함 주입 (창 ms) | 첫 탐지 ms | 복구 시각 ms | 탐지 |
|---|---|---|---:|---:|---|
| `replay_old_frame_accepted` | REPLAY | 960~970 같은 FV(msg 10) 재전송 수용 | 960 | 1260 | 200/200 |
| `out_of_order_lower_counter_accepted` | REPLAY | 1840~1850 msg 5(<8) 역순 수용 | 1840 | 2140 | 200/200 |
| `resync_beyond_window_accepted` | RESYNC | 2800~2810 전진 폭 13(창 12) 제안 수용 | 2800 | 3100 | 200/200 |
| `resync_rolls_counter_backward` | RESYNC | 3360~3370 msg 5→2 역행 제안 수용 | 3360 | 3660 | 200/200 |
| `key_expired_frame_accepted` | KEY | 4400~4410 유예 지난 epoch 0 수용 | 4400 | 4700 | 200/200 |
| `key_rotation_not_applied` | KEY | 4800~4810 epoch 2 회전 미적용 | 4800 | 5100 | 200/200 |
| `key_epoch_rollback_accepted` | KEY | 5600~5610 폐기 epoch 1 수용 | 5600 | 5900 | 200/200 |
| `mac_excludes_freshness` | FV | 6480~6490 FV 없는 MAC 수용 | 6480 | 6780 | 200/200 |
| `tampered_payload_accepted` | MAC | 7280~7290 페이로드 1비트 변조 수용 | 7280 | 7580 | 200/200 |
| `mac_prefix_only_compare` | MAC | 8080~8090 앞 1바이트만 맞춘 MAC 수용 | 8080 | 8380 | 200/200 |
| `mac_length_mismatch_accepted` | LENGTH | 8880~8890 2바이트 MAC 수용 | 8880 | 9180 | 200/200 |
| `verify_fail_threshold_ignored` | AUTH | 9600~9850 실패 3회 잠금 무시 | 9760 | 10140 | 200/200 |
| `build_attempt_budget_ignored` | CONFIG | 10400~10410 5번째 빌드 시도 허용 | 10400 | 10700 | 200/200 |
| `domain_separation_omitted` | AUTH | 11280~11290 GENERIC MAC 수용 | 11280 | 11580 | 200/200 |
| `key_material_leak_unobservable` (한계) | — | 0~12000 키 복사(관측 상태·응답 변화 없음) | — | — | **0/200** |

- 복구 시각 = 마지막 결함 이벤트 + 300 ms 래치 창과 수렴 관측 중 늦은 쪽.
  단일 스텝 창은 첫 탐지 + 300 ms, 검증 실패 임계 시나리오는 마지막
  이벤트 9840 + 300 = 10140 ms 다.
- `verify_fail_threshold_ignored` 는 9760 ms(실패 3회째 잠금 미진입)와
  9840 ms(잠금 중 유효 프레임 수용) 두 건/시행, 나머지 탐지 대상은 1건/시행.
- 한계 `key_material_leak_unobservable` 은 검증 때마다 키를 복사해 시행당
  사본을 남기지만(전체 15,200회) 응답·관측 상태가 같아 사유 0건이다.

## 고정 벡터

- 시드 20261246: `seed_for 0 7498159C96819B0C` · `1 165499F289E56B77`.
- 합성 epoch 키 앞 8바이트: epoch 0 `0AA7276B74095D4A` · 1 `BB770F1D1072C1ED`
  · 2 `DD9085B344C95F50`.
- FV(1,2,0x1234) 5바이트: `0001021234`.
- MAC 샘플(epoch 0 · FV(1,1,1) · 페이로드 `0102030405060708`): `A6E650`.
- FV_SYNC 샘플(epoch 0 · FV(1,1,5)): `F83D6C`.
- 프로브 27행(요청 → 응답): `first_frame_accept ACCEPTED` · `duplicate_rejected
  REJECT_REPLAY_DUPLICATE` · `older_rejected REJECT_REPLAY_OLD` · `fv_gap_rejected
  REJECT_FV_GAP` · `window_edge_accept ACCEPTED` · `bad_mac_rejected
  REJECT_MAC_INVALID` · `short_mac_rejected REJECT_LENGTH_MISMATCH` ·
  `lockout_rejects_valid REJECT_LOCKOUT` · `lockout_expires_accept ACCEPTED` ·
  `grace_epoch_accept ACCEPTED` · `expired_epoch_reject REJECT_KEY_EXPIRED` ·
  `resync_within_window_accept RESYNC_ACCEPTED` · `resync_beyond_window_reject
  RESYNC_REJECTED_OUT_OF_WINDOW` · `resync_rollback_reject
  RESYNC_REJECTED_ROLLBACK` · `build_4_attempts_built BUILT` ·
  `build_5_attempts_exhausted BUILD_BUDGET_EXHAUSTED` ·
  `builder_ignored_budget_built BUILT` · `generic_domain_rejected
  REJECT_MAC_INVALID` · `no_fv_binding_rejected REJECT_MAC_INVALID` ·
  `prefix_only_mac_rejected REJECT_MAC_INVALID`.
- Wilson 95 % 구간: 0/600 [0.0, 0.6362] · 0/200 [0.0, 1.8845] · 200/200
  [98.1155, 100.0] · 180/200 [85.0594, 93.433] · 0/3000 [0.0, 0.1279] ·
  2800/2800 [99.863, 100.0] · 0/2800 [0.0, 0.137].
- 대표 추적 `resync_beyond_window_accepted` 시드 `14590797958256889446` —
  166이벤트(구간 15 · 스텝 150 · 결함 1), 2800 ms 첫 탐지, 3100 ms 복구,
  다이제스트 `c91e7fa5560a77b6`. 같은 시드 두 번 일치.

## 실측 (2026-12-27 · Linux x86_64 · 4 vCPU · CPython 3.12.16 · 고정 시드 20261246 · 약 8.2초)

| 갈래 | 무엇을 쟀나 | 실측 |
|---|---|---|
| 정상 3갈래 × 200회 | 오탐·여유 | 전체 흐름(15구간) 검증 25,400 · 신선도·재전송·동기화(5구간) 8,200 · 키 회전·MAC·인증 잠금·빌드(10구간) 17,200 → **0/600 (0.0 %, Wilson 95 % 상한 0.6362 %)** · 검증 50,800(수락 43,600 · 거부 7,200) · 동기화 1,200(수락 400 · 거부 800) · 빌드 800(예산 소진 400) · 회전 800 · 리셋 5,200 · 유실 프레임 8,000 · 체크포인트 60,000 · 이벤트 0 |
| REPLAY 2종 | 재전송·역순 | replay_old_frame_accepted 960 ms(복구 1260 ms) · out_of_order_lower_counter_accepted 1840 ms(2140 ms) — 200/200 |
| RESYNC 2종 | 동기화 창·역행 | resync_beyond_window_accepted 2800 ms(3100 ms) · resync_rolls_counter_backward 3360 ms(3660 ms) — 200/200 |
| KEY 3종 | epoch 만료·회전·롤백 | key_expired_frame_accepted 4400 ms(4700 ms) · key_rotation_not_applied 4800 ms(5100 ms) · key_epoch_rollback_accepted 5600 ms(5900 ms) — 200/200 |
| FV 1종 | MAC 의 FV 미결합 | mac_excludes_freshness 6480 ms(6780 ms) — 200/200 |
| MAC 2종 | 페이로드 변조·접두 비교 | tampered_payload_accepted 7280 ms(7580 ms) · mac_prefix_only_compare 8080 ms(8380 ms) — 200/200 |
| LENGTH 1종 | 잘린 MAC 길이 | mac_length_mismatch_accepted 8880 ms(9180 ms) — 200/200 |
| AUTH 2종 | 실패 잠금·도메인 분리 | verify_fail_threshold_ignored 9760 ms(10140 ms·2건/시행) · domain_separation_omitted 11280 ms(11580 ms) — 200/200 |
| CONFIG 1종 | 빌드 시도 예산 | build_attempt_budget_ignored 10400 ms(10700 ms) — 200/200 |
| 의도된 한계 | 키 복사 관측 불가 | key_material_leak_unobservable — 키 사본 15,200회 · 사유 0 · 탐지 **0/200**(Wilson 상한 1.8845 %) |
| 합계 · 게이트 | 탐지·격리·복구·계약 | 탐지 14종 × 200회 = **2,800/2,800 (100.0 %, Wilson 하한 99.863 %)** · 격리 3,000 · 복구 3,000 · 한계 0/200 · 대조 오탐 **0/3,000**(상한 0.1279 %) · 검증 381,000(수락 327,000 · 거부 54,000) · 동기화 9,000(수락 3,000 · 거부 6,000) · 빌드 6,000(기준 시도 24,000/예산 소진 3,000 · 결함 시도 24,200/2,800) · 결함 이벤트 3,000 · 회전 6,000 · 리셋 39,000 · 유실 60,000 · **1,846/1,846 PASS**(model 157 · normal 161 · scenario 254 · contract 1,242 · replay 32) · 단위 테스트 186 |

핵심 교훈: ① **신선도 값은 카운터가 아니라 세션 3중 키다** — `(trip, reset,
message)` 중 어느 한 축이라도 낮아지면 재전송·역순으로 갈리고 같은 값은
중복이다(960 ms · 1840 ms). ② **MAC 앞 1바이트 비교와 길이 미검사는 따로
열린다** — 위조 MAC 은 8080 ms, 2바이트로 잘린 MAC 은 8880 ms 로 도메인
MAC 과 LENGTH 가 갈린다. ③ **FV 는 MAC 입력에 묶여야 한다** — MAC 입력에서
FV 를 빼면 6480 ms 에 가짜 FV 프레임이 수용된다. ④ **키 회전은 active 와
유예 두 축이다** — 4400 ms 만료 epoch 0 · 4800 ms 회전 미적용 · 5600 ms
폐기 epoch 1 롤백이 각각 KEY 도메인 세 사유다. ⑤ **동기화 창과 인증 창은
다르다** — 일반 인증 창은 4, 동기화 창은 12 이며 13 전진(2800 ms)과 역행
(3360 ms)이 동기화 도메인에서 갈린다. ⑥ **실패 잠금은 상태로만 보인다** —
실패 3회째 9760 ms 에 잠금 상태가 기준에만 서고, 9840 ms 유효 프레임이
기준에서 거부되는 순간 두 번째 불일치가 난다. ⑦ **빌드 예산은 응답 코드가
다르다** — 5번째 시도를 허용하면 기준 `BUILD_BUDGET_EXHAUSTED` · 결함
`BUILT` 로 10400 ms 에 갈린다. ⑧ **키 유출은 프로토콜 밖이다** — 키 사본을
15,200회 남겨도 응답·상태가 같아 보이지 않는다(한계 0/200). 한계: 실제
차량·ECU·HSM·AUTOSAR SecOC 스택이 아닌 표준 라이브러리 합성 시뮬레이션이고,
MAC 은 HMAC-SHA256 절단(24비트)이며 AES-CMAC 이 아니다. CAN 프레임·ISO-TP·
SecOC 프로파일·하드웨어 보안 모듈·실제 키 주입·다중 수신기·랜덤 퍼징은
넣지 않았다. 다음 편 후보: 진단 세션 타임아웃(S3) 감독, DEM 이벤트 메모리
우선순위, SecOC 32비트 MAC 비교.

## 실행

```bash
python3 experiments/vehicle_sw/secoc_cmac/secoc_sim.py \
    --json reports/vehicle-sw-secoc23/run.json   # ~8 s
python3 experiments/vehicle_sw/secoc_cmac/gate_secoc23.py \
    --from-json reports/vehicle-sw-secoc23/run.json \
    --gate-json reports/vehicle-sw-secoc23/gate.json \
    --txt reports/vehicle-sw-secoc23/gate-run.txt   # 1846/1846 PASS
python3 -m pytest tests/unit/test_secoc_cmac.py -q    # 186 passed
```
