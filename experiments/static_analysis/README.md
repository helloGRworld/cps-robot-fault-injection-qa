# 정적 분석 CI 게이트 — cppcheck(C) · ruff · mypy · bandit(Python)

동적 테스트(SIL·HIL·E2E) 앞에 **정적 분석**을 CI 문으로 붙이는 실험이다. 범용 임베디드·전장
패턴을 단순화한 결함 샘플(`buggy_samples`)과 수정본(`fixed_samples`)을 두고, 도구가 버그본의
결함 범주를 **전부** 검출하는지 + 수정본은 **0건**인지를 기계적으로 판정한다. 실제 제품 코드는
포함하지 않는다.

## 구성

| 경로 | 역할 |
|---|---|
| `c_samples/buggy_samples.c` | 결함 7범주(Null 역참조·배열 경계·미초기화·버퍼 경계·음수 시프트·메모리 누수·0 나눗셈)를 담은 C 샘플 |
| `c_samples/fixed_samples.c` | 같은 결함을 없앤 수정본 + 정당한 억제 예시 1건(`cppcheck-suppress unreadVariable` + 사유 주석) |
| `c_samples/advanced_buggy.c` | 심화 결함 7종 — `pointerSize`(sizeof pointer) · `deallocuse`(UAF) · `doubleFree` · `returnDanglingLifetime`(스택 주소 반환) · `knownConditionTrueFalse`(signed/unsigned 래핑 검사) · `unsignedLessThanZero` · `memsetValueOutOfRange` |
| `c_samples/advanced_fixed.c` | 심화 결함 7종을 고친 수정본 — cppcheck 0건 |
| `python_samples/buggy_samples.py` | ruff·mypy·bandit 이 각각 잡는 Python 결함 패턴(미사용 import/변수, 맨 except, 가변 기본 인자, 하드코딩 비밀번호, pickle, eval, shell=True, `/tmp`, 타입 오류) |
| `python_samples/fixed_samples.py` | 수정본 — 세 도구 모두 0건(정당한 `# nosec` + `# noqa` 억제 2건, 사유 주석 포함) |
| `python_samples/advanced_buggy.py` | 심화 Python 결함 11종(보안 6 · 타입 5) — `os.system` · `yaml.load(Loader=Loader)` · `hashlib.md5` · `tempfile.mktemp` · `except Exception: pass` · SQL f-string · `Optional` 속성/인자 · 타입 없는 함수 · 인자 수 불일치 · 빈 리스트 타입 주석 누락 |
| `python_samples/advanced_fixed.py` | 심화 결함 11종을 고친 수정본 — ruff·mypy `--strict`·bandit 모두 0건(정당한 subprocess 억제 3건, 사유·대장 등록) |
| `gate_static.py` | 도구 실행·출력 파싱(XML/JSON/JSONL)·기대 검출 행렬 판정·`reports/static-analysis/run.json` 저장(`--advanced-only`는 심화 C 샘플, `--advanced-python-only`는 심화 Python 샘플만 검사) |
| `baseline_ratchet.py` | 레거시 기준선 래칫 게이트 — scope(테스트/소스) 분리·테스트 `assert` 관용구 제외·우선순위 버킷 집계·`baseline.json` 대비 증가 시 FAIL |
| `baseline.json` | 레거시 현재 기준선 — 분리 전(raw)과 분리 후(gated) 수치를 나란히 기록하고 `cleanup`(cppcheck 1건 정리) 이력 포함 |
| `suppression_ledger.py` | 억제 주석(`cppcheck-suppress`·`# noqa`·`# nosec`)을 COMMENT 토큰에서만 스캔해 대장과 대조 — 미등록·만료·사유 누락·필드 누락·날짜 오류·stale·TTL 초과 시 FAIL(종료 코드 1) |
| `suppressions.json` | 억제 관리 대장(schema 1) — `scope`(experiments/static_analysis) · `policy.ttl_limit_days` 365 · 항목 25개(`tool`·`rule_id`·`file`·`reason`·`owner`·`created_on`·`expires_on`) |
| `legacy_suppressions_report.py` | 관리 범위 밖 레거시 억제 주석(#4 기준 130건 · 46파일 → #5 웨이브 1·#7 E731·#8 E402 웨이브 2·#9 E402 웨이브 3 정리 후 14건 · 10파일)을 규칙·디렉터리 버킷·사유 유무로 집계하고 점진 등록 웨이브를 매기는 정보성 리포트(비차단) |
| `misra_probe.py` | `cppcheck --addon=misra` 실측 프로브 — 실행 가능 여부·규칙 ID별 참고 매핑·규칙 텍스트 부재 한계를 정보성으로 기록(비차단, 인증 아님) |
| `mutation_compare.py` | 정적 vs 동적(뮤테이션) 검출 비교 — 뮤턴트 12종을 ruff·mypy `--strict`·bandit 과 pytest 단위 테스트로 각각 실측해 4사분면(정적만·동적만·둘 다·생존) 행렬을 판정(정적 분석 QA #5) |
| `mutation_samples/python/` | 뮤턴트 12종(`m01`~`m12`)과 뮤턴트별 pytest 테스트 12파일 — 표본·테스트 모두 억제 주석 없음 |
| `c_mutation_compare.py` | C 뮤턴트 쌍둥이 — C 뮤턴트 10종을 cppcheck 정적 축과 컴파일·실행 동적 축(gcc 일반 빌드 + sanitizer 빌드)으로 따로 실측해 4사분면(정적만·동적만·둘 다·생존) 행렬을 판정(정적 분석 QA #6) |
| `mutation_samples/c/` | C 뮤턴트 10종(`c01`~`c10`) — 각 파일의 `main()` 이 테스트 하네스, 억제 주석 없음 |
| `bucket_budget.py` | 래칫 버킷별 예산 게이트 — critical_security(zero_growth) · type_bug(capped) · style(budget) 정책을 `bucket_policy.json` 으로 적용하고 도구·폴더·규칙별 상한을 본다(정적 분석 QA #6) |
| `bucket_policy.json` | 버킷별 정책(schema 1) — 기준선·상한·감축 목표와 도구·폴더·규칙별 상한(목록에 없는 항목은 상한 0으로 간주) |
| `static_junit.py` | 게이트 결과 JSON 5종(ratchet·bucket-budget·suppression-ledger·mutation-compare·c-mutation-compare)을 표준 JUnit XML 하나로 접는 비차단 리포터 — 종료 코드 0(쓰기 실패만 2), 리포트 누락은 skipped·깨진 JSON은 failure(정적 분석 QA #8) |
| `e501_profile.py` | E501 장문 라인(88자 초과) 분포 분석 — ruff E501 JSON 과 토큰 인덱스로 줄마다 패턴(주석·독스트링·f-string·문자열·assert·호출/리터럴·시그니처·import·URL·억제 주석)을 분류하고 폴더별 정리 난이도(줄바꿈 후보·주석/문자열·그대로)와 우선순위 로드맵을 내는 정보성 리포트(비차단, 종료 코드 0, 쓰기 실패만 2)(정적 분석 QA #9) |

## 도구별 역할과 검출 범주

| 도구 | 대상 | 주로 잡는 것 | 버그본에서 요구하는 규칙 ID |
|---|---|---|---|
| `cppcheck` (`--enable=warning,style,performance,portability`) | C 샘플 | 실행 경로 기반 결함: NULL 역참조, 배열·버퍼 경계 초과, 미초기화 변수, 메모리 누수, 0 나눗셈, 미정의 시프트 | `nullPointer` · `arrayIndexOutOfBounds` · `bufferAccessOutOfBounds` · `uninitvar` · `memleak` · `zerodivcond` · `shiftNegative` |
| `ruff` (`E,F,W,B,S,UP,I,ANN`) | Python 샘플 | 문법·린트·보안 패턴: 미사용 import/변수, 맨 except, 가변 기본 인자, 하드코딩 비밀번호, pickle, eval, shell=True, `/tmp` | `F401` · `F841` · `E722` · `B006` · `S105` · `S301` · `S307` · `S602` |
| `mypy --strict` | Python 샘플 | 정적 타입: 제네릭 인자 누락, `Any` 반환, `Optional` 인덱싱, 반환형 불일치, 연산자 타입 불일치 | `type-arg` · `no-any-return` · `index` · `return-value` · `operator` |
| `bandit` | Python 샘플 | 보안 약점(CWE 축): 하드코딩 비밀번호, `/tmp`, pickle, eval, 비암호학적 난수, shell=True | `B105` · `B108` · `B301` · `B307` · `B311` · `B602` |

cppcheck 출력의 `cwe` 필드로 CWE 참고 매핑을 함께 남긴다(예: `nullPointer` → CWE-476,
`arrayIndexOutOfBounds`·`bufferAccessOutOfBounds` → CWE-788, `uninitvar` → CWE-457,
`memleak` → CWE-401, `zerodivcond` → CWE-369, `shiftNegative` → CWE-758). **MISRA 적합성
인증이나 규칙별 준수 판정이 아니라 결함 범주를 CWE 번호로 참고 매핑한 수준**이다.

## 상용 도구(Coverity · QAC · Polyspace) 대비 한계

- **라이선스**: 상용 정적 분석 도구는 라이선스 서버·좌석이 필요해 공개 저장소의 CI
  러너에서 직접 실행할 수 없다. 이 실험은 무료·오픈 도구만으로 CI에서 **매번 같은 기준으로**
  돌 수 있는 문을 만드는 데 초점을 맞췄다.
- **분석 깊이**: cppcheck 는 경로 민감(path-sensitive) 분석의 일부를 제공하지만, 상용 도구가
  하는 절차 간(inter-procedural) 데이터플로·추상 해석·MISRA 전 규칙 자동 판정과는 범위가 다르다.
  `--addon=misra` 같은 애드온이 있어도 규칙 텍스트·매핑표가 별도이고, 여기서는 사용하지 않는다.
- **오탐/미탐**: 상용 도구 대비 미탐(놓치는 결함)이 많을 수 있고, 스타일 규칙(`style`)은
  오탐이 섞인다. 그래서 이 게이트는 "상용 도구를 대체한다"가 아니라 **싼 1차 문(문턱)** 으로
  쓰고, 결함 판정의 최종 근거는 동적 테스트·리뷰에 둔다.
- **표준 인증 아님**: 위 CWE 번호는 참고용 매핑이며, ISO 26262·MISRA·CERT 인증/적합성 주장이
  아니다.

## 오탐(False Positive) 억제 기준

억제는 **규칙 ID 단위로 좁혀** 걸고, 같은 줄 또는 바로 윗줄에 **사유 주석**을 반드시 단다.
파일 전체 제외나 도구 옵션으로 규칙을 통째로 끄는 방식은 쓰지 않는다.

1. **구조상 의도된 코드**(하드웨어 레지스터 읽기, 외부 HAL 콜백 시그니처 등):
   `// cppcheck-suppress unreadVariable` + `// 사유: IRQ 상태 레지스터는 읽기 자체가 클리어
   부수효과다.`(C 수정본), `# nosec B404 - 사유: ...` / `# nosec B603 - 사유: ...`(Python 수정본).
2. **신뢰 경계가 명확한 도구 출력**: 로컬 cppcheck 가 만든 XML 만 읽으므로
   `# noqa: S314  # nosec B314`(사유 주석 포함)로 XML 파서 경고를 억제한다(`gate_static.py`).
3. **수정본이 0건이어야 한다는 계약**은 억제로 통과시키지 않는다 — 수정본의 억제는 위 1~2처럼
   사유가 코드에 남는 "의도된 예외"뿐이며, `gate_static.py` 가 사유 주석 유무까지 확인한다
   (`check_suppression_example`).

## 심화 C 결함 7종 — cppcheck(정적 분석 QA #3)

기존 `buggy_samples.c` 7범주와 겹치지 않는 임베디드·전장 다발 결함 7종을
`c_samples/advanced_buggy.c` 에 담았다. 기대 ID 7개는 `gate_static.py` 의
`ADVANCED_CPPCHECK_IDS` 에 박아 두고 `--advanced-only` 로 검사한다(수정본 0건).

| # | 결함 | 규칙 ID | CWE | 수정 요지 |
|---|---|---|---|---|
| 1 | `sizeof(pointer)` 오용 — 매개변수 포인터의 크기(8B)만 memset | `pointerSize` | 467 | `count * sizeof(*buf)` |
| 2 | 해제 후 사용(use-after-free) — free 뒤 역참조 | `deallocuse` | 416 | 해제 전에 값을 꺼내 둠 |
| 3 | 이중 해제(double free) — 오류 경로 + 공통 경로 | `doubleFree` | 415 | 오류 경로 즉시 반환 |
| 4 | 스택 주소 반환 — 지역 변수 `&sample` 반환 | `returnDanglingLifetime` | 562 | 호출자 포인터에 기록 |
| 5 | signed/unsigned 래핑 검사 — `total < (unsigned)len` 항상 거짓 | `knownConditionTrueFalse` | 570 | 덧셈 전 상한 검사 |
| 6 | `unsigned < 0` 비교 — 부호 없는 값이 0보다 작을 수 없다 | `unsignedLessThanZero` | 570 | `== 0u` 비교 |
| 7 | memset 채움값 범위 초과 — 256은 unsigned char 에 못 들어감 | `memsetValueOutOfRange` | 686 | `0xFF` |

- **버전 호환 확인**: cppcheck 2.16.2(구버전 확인용)와 2.22.0(로컬)에서 같은 7개 ID·같은 건수로
  검출됐고 수정본은 양쪽 0건이었다. `unsigned` 비교 한 줄은 2.22.0 이 `compareValueOutOfTypeRangeError`
  로 바꿔 보고해 ID 가 갈렸으므로, 두 버전이 같은 ID 로 보고하는 래핑 검사 줄만 채택했다.
  CI apt cppcheck 2.19.0 에서도 같은 7/7 검출·수정본 0건이다.

## 오탐 억제 관리 대장(suppression ledger) — 정적 분석 QA #3

억제 주석은 정적 분석을 조용히 무력화한다. 코드에서 사라진 정당한 억제, 오래돼 잊힌 억제,
사유 없는 억제를 파일 조회로는 잡기 어렵다. `suppression_ledger.py` 는 관리 범위
(`scope` = `experiments/static_analysis`) 안 모든 소스 파일의 **주석 토큰에서만**
`# noqa` · `# nosec` · `cppcheck-suppress` 를 스캔해 대장(`suppressions.json`)과 대조한다.
문자열 리터럴 안의 같은 글자는 세지 않는다(Python 은 `tokenize` COMMENT 토큰, C 는 문자열·문자
리터럴을 건너뛴 주석 구간만 본다).

| 판정 | 조건 | 종류 |
|---|---|---|
| FAIL | 코드에 있는데 대장에 없는 억제 주석 | `unregistered` |
| FAIL | `expires_on` < 오늘 | `expired` |
| FAIL | `reason` 이 비어 있음 | `missing_reason` |
| FAIL | `owner`·`expires_on`·`file`·`tool`·`rule_id` 가 빈칸 | `missing_field` |
| FAIL | `expires_on`·`created_on` 이 ISO 날짜가 아님 | `invalid_date` |
| FAIL | 대장에만 있고 코드에서 사라졌거나 중복 등록 | `stale` |
| FAIL | `expires_on - created_on` > `policy.ttl_limit_days`(365) | `ttl_exceeded` |
| PASS | 전부 일치(중복 키는 차례대로 소비) | — |

- **대장 스키마**: `scope`(스캔할 루트 상대경로 목록) · `policy.ttl_limit_days` · `entries`
  각 항목은 `id` · `tool`(ruff/bandit/cppcheck) · `rule_id` · `file` · `reason` · `owner` ·
  `created_on` · `expires_on`. 대조 키는 `(file, tool, rule_id)` 의 다중집합이라 줄 번호가
  밀려도 같은 억제로 인식하고, 같은 키가 코드보다 많이 등록되면 남는 항목을 `stale` 로 잡는다.
- **관리 범위 결정**: #1·#2 와 같은 원칙으로 엄격 게이트가 보는 `experiments/static_analysis`
  만 차단 대상으로 두고, 범위 밖 레거시 억제는 `--repo-audit` 로 정보성만 센다(비차단, 실측
  130건 · 46파일 — 모두 ruff). 관리 범위 안의 19건(bandit 8 · ruff 10 · cppcheck 1)은 모두 사유·
  소유자·만료일을 대장에 올렸다.

## Python 심화 결함 11종 — ruff · mypy · bandit(정적 분석 QA #4)

기존 `buggy_samples.py` 8범주(미사용 import·맨 except·pickle·eval·shell=True·`/tmp` 등)와
겹치지 않는 심화 결함 11종(보안 6 · 타입 5)을 `python_samples/advanced_buggy.py` 에 담았다.
기대 ID 는 `gate_static.py` 의 `ADVANCED_PY_REQUIRED_IDS` 에 박고 `--advanced-python-only` 로
검사한다(수정본 0건).

| # | 결함 | ruff | mypy `--strict` | bandit | 수정 요지 |
|---|---|---|---|---|---|
| 1 | `os.system` 셸 명령 인젝션 | `S605` | — | `B605` | 셸 없이 실행 파일·인자 배열로 나눔 |
| 2 | `yaml.load(Loader=Loader)` 안전하지 않은 역직렬화 | `S506` | — | `B506` | `yaml.safe_load` |
| 3 | `hashlib.md5` 약한 해시 | `S324` | — | `B324` | `hashlib.sha256` |
| 4 | `tempfile.mktemp` 안전하지 않은 임시 파일 | `S306` | — | `B306` | `NamedTemporaryFile` |
| 5 | `except Exception: pass` 예외 삼킴 | `S110` | — | `B110` | `except ValueError` 로 좁힘 |
| 6 | SQL f-string 쿼리 | `S608` | — | `B608` | `?` 바인딩 파라미터 |
| 7 | `Optional` 속성 접근(`record.strip()`) | — | `union-attr` | — | `None` 분기 |
| 8 | `Optional` 을 `int()` 에 전달 | — | `arg-type` | — | `None` 분기·기본값 |
| 9 | 타입 없는 함수 정의 | `ANN001` · `ANN201` | `no-untyped-def` | — | 매개변수·반환형 주석 |
| 10 | 인자 수 불일치 호출 | — | `call-arg` | — | 단위 인자까지 전달 |
| 11 | 빈 리스트 타입 주석 누락 | — | `var-annotated` | — | `tags: list[str] = []` |

- **버그본 검출**: ruff 8건/8ID · mypy 5건/5코드 · bandit 6건/6ID → **모두 11종 커버**.
- **수정본 0건**: `advanced_fixed.py` 는 ruff·mypy `--strict`·bandit 모두 0건이다. 정당한 억제는
  subprocess 3건(`S603` · `B404` · `B603` — 셸을 거치지 않고 인자 배열로만 실행)뿐이고
  `suppressions.json` 대장에 사유·만료일과 함께 등록했다(SUP-015~017).
- **PyYAML 스텁 부재**: `import yaml` 줄에 `# type: ignore[import-untyped]` 만 붙였다(타입 스텁이
  설치돼 있지 않다는 환경 사정만 예외 처리하고, 결함 판정에는 영향이 없다).
- **repo mypy 스캔 경계 일치**: `scan_mypy_repo()` 에 `--exclude experiments/static_analysis` 를
  붙여 ruff·bandit repo 스캔과 경계를 맞췄다. 이전에는 buggy_samples.py 의 타입 오류 3건이
  레거시 mypy 수치(462)에 섞여 있었고, 제외 후 **459건**이 됐다(래칫 PASS, `baseline.json` 하향).

## cppcheck `--addon=misra` 실측 — 애드온은 돌지만 규칙 텍스트는 없다(정적 분석 QA #4)

- **실행 확인**: cppcheck 2.22.0(cppcheck-wheel 1.5.3)에 `addons/misra.py` 가 함께 들어 있어
  `--addon=misra` 가 **별도 설치 없이 실행**된다(규칙 텍스트 파일 없이도 ID 는 뜸).
  CI 우분투 러너의 apt cppcheck 2.19.0 에서도 애드온이 실행됐고 같은 42건·9규칙이 나왔다.
- **수정본 참고 매핑**: `fixed_samples.c` **20건/8규칙** · `advanced_fixed.c` **22건/6규칙**
  (합계 42건 · 서로 다른 규칙 9개). 규칙별 1위는 양쪽 모두 `misra-c2012-8.4`(외부 linkage 함수의
  프로토타입 필요 — 9건 · 7건)이고, 그 밖에 `15.5`(한 경로만 return) · `21.3`(stdio 등) ·
  `17.7`(반환값 무시) · `14.4` · `12.1`/`12.2` · `10.1` · `8.9` 가 보인다.
- **규칙 텍스트 한계**: 메시지는 `misra violation (use --rule-texts=<file> to get proper output)`
  일반 문구로만 나온다. MISRA 규칙 텍스트는 라이선스 때문에 공개 배포·저장소 저장이 불가능해
  넣지 않았고, cppcheck 2.x 에서 텍스트를 쓰려면 애드온 JSON 설정이나 `cppcheck --dump` →
  `misra.py --rule-texts=<file>` 경로가 따로 필요하다(`--rule-texts` 는 cppcheck CLI 옵션이 아님).
- **애드온 부재 시**: `Did not find addon misra.py` 같은 오류 줄을 `misra_probe.py` 가 그대로
  `addon_error` 로 기록하고 `addon_available: false` 로 남긴다(CI 의 apt cppcheck 버전이 다르면
  그 환경의 사실대로 기록된다).
- **인증 아님**: 이 수치는 cppcheck 가 검출한 MISRA 규칙 ID 의 참고 매핑이며 **MISRA C 2012
  적합성 인증도 규칙별 준수 판정도 아니다**. 수정본(학습용 샘플)에도 프로토타입·return 경로 같은
  스타일 위반이 남는 것은 MISRA 전 규칙을 따르도록 작성된 코드가 아니기 때문이다.

## 범위 밖 레거시 억제 130건 분류 — 점진 등록 로드맵(정적 분석 QA #4)

`legacy_suppressions_report.py` 는 관리 범위 밖 레거시 억제 주석(130건 · 46파일 · 모두 ruff)을
규칙 ID · 디렉터리 버킷 · 사유 유무로 집계하고 점진 등록 순서(웨이브)를 매긴다(정보성 · 비차단,
종료 코드는 항상 0). `suppression_ledger.out_of_scope_directives()` 를 공유해 `--repo-audit` 수치와
같다.

| 규칙 | 건수 | 파일 | 사유 | 분류 | 위험 | 작업 | 웨이브 |
|---|---|---|---|---|---|---|---|
| `E402` (import 위치) | 112 | 45 | 3/112 | import_placement | low | mechanical | 1 |
| `E731` (lambda 대입) | 12 | 7 | 0/12 | style | low | mechanical | 1 |
| `BLE001` (맹목 except) | 4 | 4 | 4/4 | exception_handling | medium | review | 2 |
| `B018` (무의미 표현식) | 1 | 1 | 0/1 | correctness | medium | review | 2 |
| `SLF001` (비공개 멤버) | 1 | 1 | 1/1 | encapsulation | low | review | 3 |

| 웨이브 | 내용 | 건수 | 비중 | 규칙 | 디렉터리 버킷 |
|---|---|---|---|---|---|
| 1 | 빠른 승리(기계적·저위험) | 124 | 95.4% | `E402` · `E731` | experiments/wireless 60 · experiments/physical_ai 36 · experiments 22 · tests 6 |
| 2 | 예외·정확성 검토 필요 | 5 | 3.9% | `BLE001` · `B018` | experiments/wireless 4 · tests/unit 1 |
| 3 | 설계 검토(비공개 멤버) | 1 | 0.8% | `SLF001` | experiments 1 |

- 사유 텍스트가 붙은 억제는 **8건**(BLE001 4 · SLF001 1 · E402 3), 나머지 **122건**은 규칙 코드만 있다.
- 우선순위: 웨이브 1 은 기계적으로 고칠 수 있는 `E402`/`E731` 부터 폴더 단위(wireless → physical_ai →
  experiments 루트 → tests)로, 웨이브 2·3 은 예외 의미·캡슐화를 확인해야 해 파일 단위로 하나씩
  대장에 올린다. 레거시 코드는 강제로 고치지 않는다(회귀 방지).

## CI 게이트 설계 — 신규는 차단 · 레거시는 정보성 + 래칫

| 층 | 대상 | 판정 | CI 동작 |
|---|---|---|---|
| **strict** | `experiments/static_analysis/` 결함 샘플·수정본 + `gate_static.py` 자신 | 버그본 필수 ID 전부 검출 + 수정본 0건 + 자체 0건 | 하나라도 어긋나면 **종료 코드 1(빨간불)** |
| **repo** | 기존 레거시 폴더(`experiments`·`sim`·`fault_injector`·`qa`·`tests`·`cpp`) | 정보성 요약만 | 실패해도 **비차단**(`--repo-only || true`), `run.json` 아티팩트·Step Summary 로 기록 |
| **ratchet** | 기존 레거시(tests/ 는 test scope, 테스트 `assert` `S101`/`B101` 제외) | `baseline.json` 대비 규칙별·도구 합계 **증가 시 FAIL** | 증가하면 **종료 코드 1**, 동일·감소면 PASS(감소 시 기준선 하향 권고) |

레거시 코드에 지금부터 엄격 문을 걸면 기존 1,000여 테스트와 무관하게 CI 가 영구히 빨간불이
된다(실제로 로컬 측정에서 레거시 ruff 9,399건 · bandit 3,766건 · mypy 514건이 나왔다 —
mypy 는 `--no-site-packages` 를 붙여 CI 와 같은 462건에 맞추고, #4 에서 엄격 범위
(`experiments/static_analysis`)를 `--exclude` 로 빼 459건으로 낮췄다). 그래서 신규 실험 폴더에만
엄격 문을 걸고, 레거시는 추세를 보는 정보성 리포트와 **늘지 않을 때만 통과하는 래칫 게이트**로
분리했다.

## 실행 방법

```bash
# 1) 엄격 게이트 (도구가 PATH 에 있어야 한다)
python3 experiments/static_analysis/gate_static.py

# 2) 엄격 게이트 + 레거시 정보성 요약
python3 experiments/static_analysis/gate_static.py --repo-report \
    --json reports/static-analysis/run.json --md reports/static-analysis/summary.md

# 3) 레거시 정보성 요약만 (CI 비차단 단계)
python3 experiments/static_analysis/gate_static.py --repo-only \
    --json reports/static-analysis/repo.json || true

# 4) 레거시 기준선 래칫 게이트 (baseline.json 대비 증가 시 종료 코드 1)
python3 experiments/static_analysis/baseline_ratchet.py \
    --json reports/static-analysis/ratchet.json --md reports/static-analysis/ratchet.md

# 5) 기준선 갱신 (감소를 확인한 뒤에만)
python3 experiments/static_analysis/baseline_ratchet.py --update-baseline

# 6) 심화 C 샘플 게이트 (advanced_buggy.c 7/7 검출 + advanced_fixed.c 0건)
python3 experiments/static_analysis/gate_static.py --advanced-only \
    --json reports/static-analysis/advanced.json --md reports/static-analysis/advanced.md

# 7) 오탐 억제 관리 대장 게이트 (+ 관리 범위 밖 레거시 정보성 집계)
python3 experiments/static_analysis/suppression_ledger.py \
    --ledger experiments/static_analysis/suppressions.json \
    --json reports/static-analysis/suppression-ledger.json \
    --md reports/static-analysis/suppression-ledger.md --repo-audit

# 8) 단위 테스트 (외부 도구 없이 파서·판정·샘플 계약·래칫 비교·억제 대장·심화 샘플·뮤테이션 비교 검증)
python3 -m pytest tests/unit/test_static_analysis_gate.py \
    tests/unit/test_baseline_ratchet.py tests/unit/test_suppression_ledger.py \
    tests/unit/test_advanced_c_samples.py tests/unit/test_advanced_py_samples.py \
    tests/unit/test_legacy_suppressions_report.py tests/unit/test_misra_probe.py \
    tests/unit/test_mutation_compare.py -q

# 9) 심화 Python 샘플 게이트 (advanced_buggy.py 11종 검출 + advanced_fixed.py 0건)
python3 experiments/static_analysis/gate_static.py --advanced-python-only \
    --json reports/static-analysis/advanced-python.json \
    --md reports/static-analysis/advanced-python.md

# 10) cppcheck --addon=misra 참고 매핑 프로브 (정보성 · 인증 아님)
python3 experiments/static_analysis/misra_probe.py \
    --json reports/static-analysis/misra-probe.json \
    --md reports/static-analysis/misra-probe.md

# 11) 범위 밖 레거시 억제 116건 분류 리포트 (정보성 · 비차단)
python3 experiments/static_analysis/legacy_suppressions_report.py \
    --json reports/static-analysis/legacy-suppressions.json \
    --md reports/static-analysis/legacy-suppressions.md

# 12) 정적 vs 동적(뮤테이션) 검출 비교 — 뮤턴트 12종 · 4사분면 행렬
python3 experiments/static_analysis/mutation_compare.py \
    --json reports/static-analysis/mutation-compare.json \
    --md reports/static-analysis/mutation-compare.md
```

도구 설치(로컬 확인용): `pip install ruff mypy bandit cppcheck`(cppcheck 휠 2.22.0 포함) 또는
Ubuntu CI 러너의 `sudo apt-get install -y cppcheck`. CI 워크플로는 `.github/workflows/static-analysis.yml` 이다.

## 실제 결과 (2026-12-24, Linux x86_64 · CPython 3.12.16)

도구 버전: cppcheck 2.22.0 · ruff 0.17.8 · mypy 2.5.0 · bandit 1.9.4. `gate_static.py` 실행 1회(3.1 s)
기준이며 수치는 `reports/static-analysis/run.json` 에 그대로 남는다.

### strict — 결함 샘플(buggy) vs 수정본(fixed)

| 도구 | 버그본 검출 | 버그본 규칙별 | 필수 ID 누락 | 수정본 | 판정 |
|---|---|---|---|---|---|
| cppcheck | 9건 | `arrayIndexOutOfBounds` 2 · `nullPointer` 2 · `bufferAccessOutOfBounds` 1 · `uninitvar` 1 · `shiftNegative` 1 · `memleak` 1 · `zerodivcond` 1 | 0 | **0건** | PASS |
| ruff | 11건 | `F401` 2 · `B006` · `E722` · `F841` · `S105` · `S108` · `S301` · `S307` · `S311` · `S602` 각 1 | 0 | **0건** | PASS |
| mypy (`--strict`) | 9건 | `no-any-return` 3 · `type-arg` 3 · `index` 1 · `return-value` 1 · `operator` 1 | 0 | **0건** | PASS |
| bandit | 8건 | `B403` · `B404` · `B301` · `B307` · `B311` · `B105` · `B108` · `B602` 각 1 | 0 | **0건** | PASS |

- 억제 예시(C 수정본): `cppcheck-suppress unreadVariable` + 사유 주석 1건 → PASS.
- 게이트 스크립트 자신(`ruff` · `mypy --strict` · `bandit`): 0 / 0 / 0건 → PASS.

### repo — 기존 저장소 정보성 요약(비차단)

static-analysis.yml 은 repo 요약 뒤에 ratchet 게이트를 이어 돌린다. 아래 수치는 정적 분석 QA #7
에서 갱신(`baseline_ratchet.py --update-baseline`, 2026-12-24)한 실측이다. #5~#7 의 새 단위
테스트·정리로 raw 와 test 관용구가 함께 바뀌었고, 게이트 대상은 6,402 → 6,190건으로 줄었다.

| 도구 | 검출(raw) | 상위 규칙 | 게이트 대상(gated) |
|---|---|---|---|
| cppcheck (`cpp/safety_monitor/src`, C++17) | 0건 | — (`useStlAlgorithm` 1건을 `std::all_of` 로 정리) | 0 |
| ruff (저장소 전체, 신규 샘플 제외) | 9,708건 | `E501` 4,867 · `S101` 4,142(테스트 4,132 제외) · `B905` 128 · `UP006` 74 · `B007` 66 · `F401` 56 | 5,576 |
| mypy (비엄격, `--no-site-packages`, 엄격 범위 제외) | 459건 | `index` 143 · `arg-type` 85 · `assignment` 81 · `attr-defined` 52 · `operator` 24 · `union-attr` 19 | 459 |
| bandit (파이썬 폴더 전체) | 4,287건 | `B101` 4,142(테스트 4,132 제외) · `B311` 63 · `B603` 30 · `B404` 14 · `B314` 9 · `B607` 9 · `B105` 7 · `B405` 7 | 155 |

raw 합계 14,454건 중 8,264건(57.2 %)이 테스트 `assert`(`S101`/`B101`)다. `tests/` 아래 파일을
test scope 로 나누고 test scope 의 `S101`/`B101` 을 결함이 아닌 테스트 관용구(`test_idiom`)로
빼면 게이트 대상은 **6,190건**(source 5,048 + test 비관용구 1,142)으로 줄어든다.

### ratchet — 테스트 `assert` 분리 전후와 기준선 게이트

| 도구 | 분리 전(raw) | 테스트 assert(제외) | 게이트 대상(gated) | source | test(비관용구) | 버킷(치명·보안 / 타입·버그 / 스타일) |
|---|---|---|---|---|---|---|
| cppcheck | 0 | 0 | 0 | 0 | 0 | 0 / 0 / 0 |
| ruff | 9,708 | 4,132 | 5,576 | 4,491 | 1,085 | 128 / 300 / 5,148 |
| mypy | 459 | 0 | 459 | 459 | 0 | 0 / 459 / 0 |
| bandit | 4,287 | 4,132 | 155 | 98 | 57 | 155 / 0 / 0 |
| **합계** | **14,454** | **8,264** | **6,190** | **5,048** | **1,142** | **283 / 759 / 5,148** |

- **scope 분리**: 경로에 `tests` 세그먼트가 있으면 test scope, 나머지(프로덕션·실험)는 source scope.
  source scope 의 `assert`(`experiments/physical_ai`·`fault_injector`·`sim` 등 10건)는 테스트 관용구가
  아니므로 그대로 게이트 대상(`source:S101`, critical_security 버킷)이다.
- **버킷 분류**: `critical_security` = bandit 전 규칙 + ruff `S*` + cppcheck 메모리·경계·NULL 규칙,
  `type_bug` = mypy 전 코드 + ruff `F`/`B`/`E9`/`W6` + cppcheck warning/error/performance/portability,
  `style` = ruff `E501`·`UP*`·`I*` 등 나머지.
- **기준선 파일**: `baseline.json` 에 도구별 `raw_total`·`test_idiom_total`·`gated_total`·`source_total`·
  `test_total`·`by_rule`(scope:rule)·`buckets` 와 `totals` 를 남긴다. 도구 버전·정책(`policy`)·
  정리 이력(`cleanup`)도 함께 들어간다.

```bash
python3 experiments/static_analysis/baseline_ratchet.py \
    --baseline experiments/static_analysis/baseline.json \
    --json reports/static-analysis/ratchet.json --md reports/static-analysis/ratchet.md
# → PASS (증가 0 · 감소 0) · exit 0
```

- **래칫 비교**: 규칙별(`scope:rule`) 건수와 도구별 `gated_total` 을 기준선과 비교한다. 어느 하나라도
  늘면 `FAIL`(리그레션 목록 · 종료 코드 1), 같으면 `PASS`, 줄면 `PASS` 와 함께
  `recommend_update: true` 와 "`--update-baseline` 로 기준선을 내릴 것" 권고를 남긴다. 한 규칙이
  줄고 다른 규칙이 같은 수만큼 늘어 합계가 같아도 규칙별 증가라 `FAIL` 이다. 새로 등장한 규칙은
  기준선 0 에서 →1 이므로 리그레션으로 잡힌다.
- **cppcheck `useStlAlgorithm` 1건 정리**: `cpp/safety_monitor/src/safety_monitor.cpp:40` 의
  `all_finite()` raw loop(`for (double x : v) if (!is_finite(x)) return false;`)가 유일한 검출이었다.
  `<algorithm>` 의 `std::all_of` + `noexcept` 람다로 바꿔 cppcheck 0건(분리 전 1 → 후 0)이 됐다.
  같은 커밋에서 CI 의 `cpp safety monitor (C++17 · GoogleTest 30)` 이 초록불이다.
- **래칫이 바로 일한 경우**: cppcheck 가 1 → 0 으로 줄어 래칫은 `PASS + 기준선 하향 권고`를 냈고,
  `--update-baseline` 으로 `baseline.json` 의 cppcheck gated 0 을 확정했다. 단위 테스트 16개
  (`tests/unit/test_baseline_ratchet.py`: 경로 정규화·scope 분리·버킷·테스트 관용구 제외·증가 FAIL·
  감소 PASS + 권고·합계 동일 규칙 이동 FAIL·신규/소멸 규칙·JSON 왕복·CLI 진입점).

### advanced — 심화 C 결함 7종(buggy vs fixed)

| 도구 | 버전 | 버그본 검출 | 규칙별 | 누락 | 수정본 | 판정 |
|---|---|---|---|---|---|---|
| cppcheck | 2.22.0 (로컬) · 2.19.0 (CI) | 7건 | `pointerSize` · `deallocuse` · `doubleFree` · `returnDanglingLifetime` · `knownConditionTrueFalse` · `unsignedLessThanZero` · `memsetValueOutOfRange` 각 1 | 0 | **0건** | PASS |

- 버그본 7줄 7ID·7건, 수정본 0건(0.71 s). CWE 참고 매핑: 467 · 416 · 415 · 562 ·
  570(2종) · 686. 2.16.2(구버전 확인용)에서도 같은 7/7 검출·수정본 0건이었다.

### suppression ledger — 오탐 억제 관리 대장

| 항목 | 실측 |
|---|---|
| 관리 범위 | `experiments/static_analysis` |
| 코드 억제 주석 | **19건** (bandit 8 · ruff 10 · cppcheck 1) |
| 대장 항목 | **19건** (전부 일치, `(file, tool, rule_id)` 다중집합 대조) |
| 위반 | unregistered 0 · expired 0 · missing_reason 0 · missing_field 0 · invalid_date 0 · stale 0 · ttl_exceeded 0 · invalid_entry 0 |
| 관리 범위 밖(정보성) | 130건 · 46파일 (ruff 130) |
| 단위 테스트 | 16건(`tests/unit/test_suppression_ledger.py`: 스캔 3 · 대조 10 · CLI 2 · 실제 저장소 계약 1) |

- `suppressions.json` 19건은 모두 `created_on` 2026-12-24 · `expires_on` 2027-06-30(188일, 상한 365일 이내) ·
  소유자 `static-analysis-qa` 로 등록했다(#4 에서 SUP-015~019 5건 추가 — advanced_fixed.py 의
  subprocess 3건 + 새 리포트 스크립트 2개의 `E402`). `baseline_ratchet.py` 의 `# noqa: E402` 에도 사유 주석을 붙였다.
- `--repo-audit` 의 130건(ruff `# noqa` 130 · 46파일)은 레거시 개발 도구·차트 스크립트쪽이라
  차단하지 않고 수치만 남긴다(래칫 원칙과 같음). 분류·우선순위는 `legacy_suppressions_report.py` 가 낸다.

### advanced-python — 심화 Python 결함 11종(buggy vs fixed)

| 도구 | 버전 | 버그본 검출 | 규칙별 | 누락 | 수정본 | 판정 |
|---|---|---|---|---|---|---|
| ruff | 0.17.8 | 8건 | `ANN001` · `ANN201` · `S110` · `S306` · `S324` · `S506` · `S605` · `S608` 각 1 | 0 | **0건** | PASS |
| mypy (`--strict`) | 2.5.0 | 5건 | `arg-type` · `call-arg` · `no-untyped-def` · `union-attr` · `var-annotated` 각 1 | 0 | **0건** | PASS |
| bandit | 1.9.4 | 6건 | `B110` · `B306` · `B324` · `B506` · `B605` · `B608` 각 1 | 0 | **0건** | PASS |

- 버그본 19건(8+5+6건 = 결함 11종 전부) → 수정본 0/0/0건(1.35 s). `gate_static.py` 자체 0건 유지.
- 단위 테스트 24건 추가(`test_advanced_py_samples.py` 7 · `test_legacy_suppressions_report.py` 8 ·
  `test_misra_probe.py` 9) — 전체 `pytest` **1,117 passed**(기존 1,093 + 24).

### misra probe — cppcheck `--addon=misra` 참고 매핑(정보성 · 인증 아님)

| 대상 | 위반(참고) | 서로 다른 규칙 | 규칙별 상위 |
|---|---|---|---|
| `fixed_samples.c` | 20건 | 8개 | `8.4` 9 · `15.5` 3 · `14.4` 2 · `21.3` 2 · `10.1` 1 · `12.2` 1 · `17.7` 1 · `8.9` 1 |
| `advanced_fixed.c` | 22건 | 6개 | `8.4` 7 · `15.5` 6 · `21.3` 5 · `17.7` 2 · `12.1` 1 · `14.4` 1 |

- 합계 **42건 · 서로 다른 규칙 9개** · cppcheck 2.19.0(CI apt)에서도 `addon_available: true`·같은
  42건/9규칙 · 로컬 2.22.0(cppcheck-wheel 1.5.3) 동일 · 규칙 텍스트 미제공(메시지는 일반 문구).
  이 수치는 참고 매핑이고 인증이 아니다.

### legacy suppressions — 범위 밖 레거시 억제 130건 분류(정보성 · 비차단)

- 130건 · 46파일 · ruff 130 → `E402` 112(45파일) · `E731` 12(7파일) · `BLE001` 4(4파일) ·
  `B018` 1 · `SLF001` 1. 사유 있음 8건 / 없음 122건.
- 웨이브 1(기계적·저위험) **124건(95.4%)** — `experiments/wireless` 60 · `experiments/physical_ai` 36 ·
  `experiments` 루트 22 · `tests` 6 / 웨이브 2(검토) 5건 / 웨이브 3(설계 검토) 1건.
- `suppression_ledger.repo_audit()` 와 같은 `out_of_scope_directives()` 를 공유해 수치가 일치한다.

## 정적 vs 동적(뮤테이션) 검출 비교 — 정적 분석 QA #5

같은 뮤턴트 12종(Python)을 두고 **정적 축**(ruff `E,F,W,B,S,UP,I,ANN` · mypy `--strict` ·
bandit)과 **동적 축**(뮤턴트별 pytest 단위 테스트 1파일, 통과=생존 · 실패=킬)을 따로 실측해
4사분면으로 나눈다. 표본은 `mutation_samples/python/` 에 뮤턴트 `m01`~`m12` 와 테스트 12파일로
있고, 억제 주석은 하나도 붙이지 않았다.

| ID | 뮤턴트 | 변이 | 정적 검출 | 동적 | 사분면 |
|---|---|---|---|---|---|
| M01 | 경계값 오프바이원 | `range(len(values) - 1)` | — | 킬 | 동적만 |
| M02 | 부호 반전 | `previous - current` | — | 킬 | 동적만 |
| M03 | 잘못된 상수 | `RETRY_LIMIT 3 → 5` | — | 킬 | 동적만 |
| M04 | 미사용 지역 변수 | `unused_scale` | ruff `F841` | 생존 | 정적만 |
| M05 | Iterable 인덱싱(타입 불일치) | `Iterable[int]` 에 `values[0]` | mypy `index` · `no-any-return` | 생존 | 정적만 |
| M06 | shell=True 명령 인젝션 | `subprocess.run(..., shell=True)` | ruff `S602` · bandit `B404`·`B602` | 생존 | 정적만 |
| M07 | eval 사용 | `eval(text)` | ruff `S307` · bandit `B307` | 생존 | 정적만 |
| M08 | None 가드 누락 | `str \| None` 에 `.strip()` | mypy `union-attr` | 킬 | 둘 다 |
| M09 | 0 나눗셈 가드 누락 | `sum / len` | — | 킬 | 동적만 |
| M10 | SQL f-string 인젝션 | `WHERE name = '{name}'` | ruff `S608` · bandit `B608` | 생존 | 정적만 |
| M11 | 테스트 미커버 경계(생존) | `price < 0 → price <= 0` | — | 생존 | 생존(둘 다 놓침) |
| M12 | 타입 불일치 연산 | `first + str(second)` | mypy `operator` | 킬 | 둘 다 |

- **4사분면 실측**: 정적만 **5** · 동적만 **4** · 둘 다 **2** · 생존 **1** (합계 12).
- **정적만**(M04·M05·M06·M07·M10): 미사용 변수·타입 계약 위반·셸 인젝션·eval·SQL f-string
  은 도구가 규칙 ID 로 잡지만, 동작이 그대로라 해당 단위 테스트는 통과한다(생존).
- **동적만**(M01·M02·M03·M09): 오프바이원·부호 반전·상수 변경·0 나눗셈 가드는 정적 도구가
  조용하고, 입력 경계를 확인하는 단위 테스트만 실패해 킬한다.
- **둘 다**(M08·M12): `None` 가드 누락은 mypy `union-attr` 와 `AttributeError` 테스트가,
  `int + str` 은 mypy `operator` 와 `TypeError` 테스트가 각각 잡는다.
- **생존**(M11): `price < 0` → `price <= 0` 변경은 테스트가 `-100` 만 확인하고 `0` 경계를
  확인하지 않아 통과하고, 정적 도구도 경계 의미를 모르므로 아무도 못 잡는다.
- **게이트 계약**: 뮤턴트마다 기대 사분면·기대 정적 규칙 ID·기대 동적 결과를 `MUTANTS` 에 박아 두고,
  하나라도 어긋나면 종료 코드 1 이다(도구 미설치·pytest 미설치 시 2). 실측 로컬 실행 **11.4 s**
  (ruff 0.17.8 · mypy 2.5.0 · bandit 1.9.4 · pytest 9.2.0).

## 레거시 E402 웨이브 1(14건) 정리 — 정적 분석 QA #5

#4 에서 `legacy_suppressions_report.py` 가 분류한 웨이브 1 `E402` 112건 중 **안전한 샘플 배치**
14건(13파일)을 정리했다. 대상은 `experiments/physical_ai/` 의 `except ImportError:` fallback
블록 안(들여쓰기) import 줄에 붙어 있던 `# noqa: E402` 다 — `E402` 는 모듈 최상위 import 가
코드 뒤에 있을 때만 나오는데, 함수·블록 안 import 에까지 억제가 붙어 불필요했다.

| 항목 | 정리 전 | 정리 후 | 변화 |
|---|---|---|---|
| 범위 밖 레거시 억제(전체) | 130건 · 46파일 | **116건 · 38파일** | −14건 · −8파일 |
| `E402` | 112건 · 45파일 | **98건 · 32파일** | −14건 · −13파일 |
| `experiments/physical_ai` 버킷 | 25건 (`E402` 25 · `E731` 11) | **22건** (`E402` 11 · `E731` 11) | −14건 |
| 웨이브 1 | 124건 (95.4 %) | **110건** | −14건 |
| 사유 있음 / 없음 | 8 / 122 | 8 / 108 | 없음 −14 |
| 래칫 게이트 대상(gated) | 6,402건 | **6,402건** | 0 (PASS 유지) |
| 억제 대장 | 19건 | **20건**(SUP-020 추가) | +1 |

- 대상 13파일: `gate20`~`gate29`(10) · `bottlenecks.py` · `nonlinear_closed_loop.py`(2) ·
  `sysid_active.py`(1) = 14줄. 모두 `# type: ignore` 는 남기고 `# noqa: E402` 만 제거했다.
- 정리 후 수정 파일의 `ruff --select E402` 는 0건, `py_compile` 통과, 래칫은 raw ruff 9,762 ·
  bandit 4,129(새 단위 테스트 assert 포함)에서 test 관용구 분리 후 gated **6,402건 그대로 PASS**다.
- `mutation_compare.py` 의 E402 억제 1건은 `suppressions.json` SUP-020(사유·만료일)으로 등록해
  억제 대장 **20 = 20 일치**를 유지한다.
- 남은 웨이브 1 은 110건(`E402` 98 · `E731` 12)이고, 다음 배치로 이어간다.

## C 뮤턴트 쌍둥이 — 정적(cppcheck) vs 동적(컴파일·실행) — 정적 분석 QA #6

#5 의 Python 뮤턴트 12종에 대응하는 C 표본 10종(`mutation_samples/c/c01`~`c10`)을 두고
정적 축(cppcheck)과 동적 축(컴파일·실행)을 따로 실측한다. 각 C 파일의 `main()` 이 테스트
하네스다 — 일반 빌드(`gcc -O1`)와 sanitizer 빌드(`-fsanitize=address,undefined`, 환경이
막으면 `-fsanitize=undefined`)를 컴파일·실행해 종료 코드 0 이 아니면 킬(테스트 실패·시그널·
sanitizer 보고), 0 이면 생존으로 본다. 컴파일 실패·시간 초과는 킬이 아니라 오류다.
LeakSanitizer 는 끈다(`ASAN_OPTIONS=detect_leaks=0`) — 누수 검출은 환경 차이가 커서 로컬과
CI 에서 C08 결과가 갈리지 않게 하려는 것이다.

| ID | 뮤턴트 | 변이 | cppcheck | 동적(일반/산화) | 사분면 |
|---|---|---|---|---|---|
| C01 | 오프바이원 루프 경계 | `i < count - 1` | — | 킬/킬 | 동적만 |
| C02 | 부호 반전 | `previous - current` | — | 킬/킬 | 동적만 |
| C03 | 미사용 지역 변수 | `int scale = factor * 2` | `unreadVariable` | 생존/생존 | 정적만 |
| C04 | NULL 가드 누락 | NULL 포인터 역참조 | `nullPointer` | 킬/킬 | 둘 다 |
| C05 | 배열 경계 초과 | `slots[4]` 를 `i <= 4` 로 | `arrayIndexOutOfBounds` | 생존/킬 | 둘 다 |
| C06 | 이중 해제 | `free(q)` 두 번 | `doubleFree` | 킬/킬 | 둘 다 |
| C07 | 0 나눗셈 가드 누락 | `divisor == 0` 분기에서 `100 / divisor` | `zerodivcond` | 킬/킬 | 둘 다 |
| C08 | 메모리 누수 | malloc 버퍼 미해제 | `memleak` | 생존/생존 | 정적만 |
| C09 | 미초기화 변수 | `enable=0` 에서 `gain` 미초기화 | `uninitvar` | 생존/생존 | 정적만 |
| C10 | 미커버 경계(생존) | `price < 0 → <= 0` | — | 생존/생존 | 생존(둘 다 놓침) |

- **4사분면 실측**: 정적만 **3** · 동적만 **2** · 둘 다 **4** · 생존 **1** (합계 10).
- **둘 다**(C04~C07): cppcheck 가 실행 경로 기반 결함(NULL·배열 경계·이중 해제·0 나눗셈)을
  먼저 잡고, 실행도 시그널(-11 SIGSEGV · -6 SIGABRT · -8 SIGFPE)이나 UBSan 보고로 죽는다.
  C05 는 일반 빌드에서 우연히 통과하지만(`생존`) sanitizer 빌드가 배열 경계를 잡아 킬한다.
- **정적만**(C03·C08·C09): 미사용 변수·메모리 누수·미초기화 변수는 cppcheck 가 규칙 ID 로
  잡지만, 테스트가 그 경로를 지나지 않거나 누수 검출을 꺼 둔 실행이라 생존한다.
- **동적만**(C01·C02): 오프바이원·부호 반전은 문법·경로가 깨끗해 cppcheck 가 조용하고
  테스트 하네스만 실패한다.
- **생존**(C10): `price < 0` → `<= 0` 은 테스트가 `0` 경계를 확인하지 않아 통과하고 정적
  도구도 경계 의미는 모른다.
- **환경 폴백**: ASan 은 그림자 메모리 예약이 막힌 환경(로컬 샌드박스)에서 런타임이 뜨지
  않는다. `select_sanitizer` 가 `address,undefined` → `undefined` → 없음 순으로 프로브해
  실제로 동작하는 첫 모드를 고르고 `environment.sanitizer` 에 남긴다. 실측 로컬은
  `undefined`(gcc 14.2.0 · cppcheck 2.22.0 · 3.1 s), CI 는 `address,undefined` 로 돈다.
- **로컬 vs CI 차이**: 로컬(gcc 14.2.0 · sanitizer `undefined`)은 C05 생존/킬 · C06 킬/킬,
  CI(gcc Ubuntu 15.2.0 · sanitizer `address,undefined` · cppcheck 2.19.0)는 C05 킬/킬 · C06
  생존/킬이었다. 일반 빌드의 결과는 컴파일러 최적화·스택 값·glibc `tcache` 이중 해제 검출에 따라
  갈리지만 sanitizer 빌드가 둘 다 잡아 **사분면은 로컬·CI 모두 3/2/4/1 로 같다**(동적 축은 plain
  또는 sanitized 중 하나라도 킬이면 킬). CI 실측 4.16 s · 단위 128 passed · Static analysis 런
  `51504842825` success.
- **게이트 계약**: 뮤턴트마다 기대 사분면·기대 cppcheck 규칙 ID·기대 동적 결과를 `MUTANTS`
  에 박아 두고 하나라도 어긋나면 종료 코드 1(도구·컴파일러 미설치 시 2). 표본에는
  `cppcheck-suppress` 억제 주석이 없어야 한다는 계약도 단위 테스트로 고정했다.

## 래칫 버킷별 예산 게이트 — 정적 분석 QA #6

`baseline_ratchet.py` 의 규칙별 래칫을 버킷별 정책으로 나눈다(`bucket_budget.py` ·
`bucket_policy.json`). 같은 검출을 `critical_security` · `type_bug` · `style` 버킷으로
나눈 뒤 버킷마다 다른 잣대를 적용한다.

| 버킷 | 모드 | 기준선 | 현재 | 상한 | 목표 | 여유 | 상태 |
|---|---|---|---|---|---|---|---|
| critical_security | zero_growth | 283 | 283 | 283 | — | 0 | PASS |
| type_bug | capped | 759 | 759 | 759 | — | 0 | PASS |
| style | budget | 5,360 | 5,360 | 5,360 | 5,200 | 0 | WARN |

- **critical_security — zero_growth**: 1건도 늘릴 수 없다. 도구별(bandit 155 · ruff 128)·
  폴더별(experiments 165 · tests 102 · fault_injector 8 · docker 4 · reports 2 · sim 2)
  상한도 기준선과 같다. 보안 1건 증가 시 `bucket_growth` 위반으로 FAIL.
- **type_bug — capped**: 총량 759 + 도구별(mypy 459 · ruff 300) + 폴더별(experiments 625 ·
  tests 70 · fault_injector 52 · sim 11 · reports 1) + 규칙별 21개(mypy:index 143 ·
  ruff:B905 128 · …) 상한. 상한 목록에 없는 새 규칙·새 폴더는 0으로 간주해 1건만 생겨도 FAIL.
- **style — budget**: 허용치(cap 5,360) 이하이면 통과, 감축 목표(target 5,200 ≈ 3%)를 넘으면
  WARN(비차단)으로 알린다. 규칙별 상한은 두지 않아 총량 예산 안에서 규칙 간 이동(리팩토링)을
  허용한다(예: `E501` 1건을 `UP006` 1건으로 바꿔도 총량이 허용치 안이면 PASS).
- **실측**: gated 6,402건 · critical 283 PASS · type_bug 759 PASS · style 5,360 WARN(목표
  5,200까지 160건) · 위반 0건 PASS · 로컬 13.7 s. `--policy`·`--json`·`--md` 인자.
- **억제 대장**: 새 모듈 2개의 `# noqa: E402` 3건(c_mutation_compare 1 · bucket_budget 2)을
  SUP-021~023 으로 등록해 관리 범위 **23 = 23 일치**(bandit 8 · ruff 14 · cppcheck 1) PASS.

## style 감축·E731 웨이브 정리 — 정적 분석 QA #7

#6 에서 띄운 `style` 버킷 감축 목표(5,200, WARN)를 실제 정리로 PASS 로 바꾸고, 레거시 억제
`E731`(lambda 대입) 12건을 7파일에서 모두 정리했다.

```bash
ruff check --select UP006,UP045 --fix <6개 파일>                  # 193건 자동 수정 + import 정리
python3 experiments/static_analysis/baseline_ratchet.py --update-baseline   # baseline 6,190 · style 5,148
python3 experiments/static_analysis/bucket_budget.py \
    --policy experiments/static_analysis/bucket_policy.json \
    --json reports/static-analysis/bucket-budget.json --md reports/static-analysis/bucket-budget.md   # 283 PASS · 759 PASS · 5,148 PASS
python3 experiments/static_analysis/legacy_suppressions_report.py \
    --json reports/static-analysis/legacy-suppressions.json --md reports/static-analysis/legacy-suppressions.md   # 104건 · 33파일
python3 experiments/static_analysis/suppression_ledger.py --ledger experiments/static_analysis/suppressions.json \
    --json reports/static-analysis/suppression-ledger.json --md reports/static-analysis/suppression-ledger.md --repo-audit   # 23 = 23 PASS
```

| 버킷 | 모드 | 기준선 | 현재 | 상한 | 목표 | 여유 | 상태 |
|---|---|---|---|---|---|---|---|
| critical_security | zero_growth | 283 | 283 | 283 | — | 0 | PASS |
| type_bug | capped | 759 | 759 | 759 | — | 0 | PASS |
| style | budget | 5,148 | 5,148 | 5,148 | 5,148 | 0 | PASS |

- **UP006/UP045 타입 표기 현대화 193건**: `fault_injector/proxy_node.py` 68 · `sim/ros2_bridge.py` 56 ·
  `reports/generate_report.py` 33 · `sim/mujoco_sim.py` 18 · `docker/e2e/ros2_e2e_probe.py` 10 ·
  `fault_injector/profiles.py` 8. `typing.List/Dict/Tuple/Optional/Deque` 를 `list/dict/tuple/X | None/
  collections.deque` 로 바꿨고, 더 이상 쓰지 않게 된 `typing` import 를 정리하고 `collections.deque`
  import 를 표준 라이브러리 블록으로 옮겼다. 6파일 모두 `from __future__ import annotations` 가
  있어 애노테이션 평가 시점의 동작 변경은 없고, Python 3.12 런타임에서도 내장 제네릭·`X | None`
  표기는 그대로 유효하다.
- **style 5,360 → 5,148 (−212)**: UP006 206→74(−132) · UP045 86→25(−61) · UP035 46→30(−16,
  정리한 import 의 deprecated 표기가 함께 사라짐) · E501 4,870→4,867(−3, 애노테이션이 짧아져
  88자 초과 3줄 해소). 폴더별 fault_injector 281→198 · sim 169→87 · reports 118→83 · docker 42→30,
  experiments 3,780 · tests 970 은 그대로다. `critical_security` 283 · `type_bug` 759(ruff F401 56
  포함)는 1건도 늘지 않았다.
- **E731 12건/7파일 정리**: `experiments/gate.py` 1 · `physical_ai/gate25.py` 4 · `gate26.py` 1 ·
  `gate27.py` 1 · `gate28.py` 1 · `gate29.py` 2 · `guard_aware_drift.py` 2 의 `lambda` 대입을
  같은 의미의 중첩 `def` 문으로 바꾸고 `# noqa: E731` 을 제거했다. 정리 후 범위 밖 레거시 억제는
  **116건·38파일 → 104건·33파일**, 규칙별 `E402` 98 · `BLE001` 4 · `B018` 1 · `SLF001` 1(E731 0),
  사유 있음 8 / 없음 96, 웨이브 1은 110 → 98건(`E402`만 남음), `experiments/physical_ai` 버킷
  22 → 11건(`E402` 11). `experiments` 버킷 23 → 22건.
- **기준선·정책 갱신**: `baseline_ratchet.py --update-baseline` 으로 `baseline.json` 을 다시 썼다.
  gated **6,402 → 6,190**(raw 14,454 · 테스트 `assert` 제외 8,264 · source 5,048 + test 1,142),
  버킷 283 / 759 / 5,148. `bucket_policy.json` 은 `baseline_commit` b9b95db · `baseline_gated_total`
  6,190 · style 상한·목표 5,148(옛 목표 5,200 달성) · per_folder_cap(fault_injector 198 · sim 87 ·
  reports 83 · docker 30 · experiments 3,780 · tests 970)으로 내렸다.
- **실측**: critical 283 PASS · type_bug 759 PASS · style 5,148 PASS(위반 0 · 경고 0) · gated 6,190
  PASS · 억제 대장 23 = 23 PASS(관리 범위 밖 104건·33파일 정보성) · 스타일 감축 −212건 · E731 −12건.
  단위 테스트 계약도 새 수치로 갱신(`test_bucket_budget.py` 5148/PASS · `target == cap == 5148` ·
  `baseline_gated_total == 6190` · warnings 없음, `test_legacy_suppressions_report.py` 104건/33파일 ·
  E731 0 · 웨이브 [98, 5, 1]).
- **CI**: **Static analysis 런 `51508537618` success**(HEAD 9cc0e26 · cppcheck 2.19.0 · bucket PASS
  9.57 s · ratchet PASS 9.63 s · ledger 23=23 · legacy 104건·33파일 · 단위 127 passed·1 skipped) ·
  **CI 런 `51508537336` success**(pytest 1,088 passed · 72 skipped = 1,160 · GoogleTest 30/30 ·
  Robot suites 24+27 · ROS2 docker e2e smoke). 워크플로는 legacy 단계 이름 116→104만 갱신했다.

## JUnit 리포트·E402 웨이브 2 — 정적 분석 QA #8

#7 에서 남긴 두 숙제를 마무리했다 — 레거시 억제 `E402` 98건의 웨이브 2 정리와, 게이트 결과 JSON 5종을
표준 JUnit XML 한 장으로 접는 `static_junit.py` 다.

```bash
ruff check --select E,F,W,B,S,UP,I,RUF100 --exclude experiments/static_analysis .   # 미사용 E402 noqa 37건
python3 experiments/static_analysis/static_junit.py \
    --reports reports/static-analysis \
    --out reports/static-analysis/static-analysis-junit.xml   # 5 suites · 59 testcases · 0 failure · 0 skipped
python3 experiments/static_analysis/legacy_suppressions_report.py \
    --json reports/static-analysis/legacy-suppressions.json --md reports/static-analysis/legacy-suppressions.md   # 67건 · 27파일
```

| 스위트 | 테스트케이스 | 개수 |
|---|---|---|
| ratchet | 도구 4개 + 합계 게이트 | 5 |
| bucket-budget | 버킷 3개 + 전체 게이트 | 4 |
| suppression-ledger | 대장 23개 + 전체 게이트 | 24 |
| mutation-compare | 뮤턴트 12개 + 행렬 + 전체 게이트 | 14 |
| c-mutation-compare | 뮤턴트 10개 + 행렬 + 전체 게이트 | 12 |

- **E402 웨이브 2 — 미사용 noqa 37건 제거**: `RUF100`(미사용 noqa)을 `E,F,W,B,S,UP,I` 와 함께
  돌려 E402 noqa 98건 중 37건이 미사용임을 확인해 10파일에서 지웠다.
  `experiments/wireless/day6~day13/gen_charts.py` 8파일 34건(`matplotlib.use("Agg")` 직후 import를
  ruff 0.17.8 이 E402로 보지 않음) · `physical_ai/constrained_recal.py` 2건 ·
  `guard_aware_drift.py` 1건(`except ImportError` 블록 안 `sys.path` 조정 뒤 import). 코드 변경 0 ·
  `py_compile` OK · 저장소 전체 ruff E402 는 기존 physical_ai 10건 그대로. 남은 61건은
  `sys.path` 부트스트랩 직후 import 등 실제로 필요한 곳이라 유지했다.
- **범위 밖 레거시 억제 104건·33파일 → 67건·27파일**: E402 98→61건(32→22파일) · BLE001 4 ·
  B018 1 · SLF001 1, 사유 있음 8→7 / 없음 96→60, 웨이브 [98, 5, 1] → [61, 5, 1],
  experiments/wireless 64→30 · experiments/physical_ai 11→8 · experiments 22 · tests/unit 4 ·
  tests/keywords 3. 갱신한 `test_legacy_suppressions_report.py` 계약은 67건/27파일 · E402 61 ·
  사유 7/60 · 웨이브 [61, 5, 1] · physical_ai 8건이다.
- **`static_junit.py`**: `testsuites`/`testsuite`/`testcase`/`failure`/`skipped`/`system-out` 과
  `tests`·`failures`·`errors`·`skipped`·`time`·`timestamp` 속성. 실패는 `failure message` + detail,
  리포트 JSON 누락은 `skipped`(report not found), 깨진 JSON은 `failure`(report invalid), 버킷 WARN은
  통과 + `system-out`. CI 실측 XML 은 `tests=59 failures=0 errors=0 skipped=0 time=49.13` 이고 로그에
  `[static-junit] tests=59 failures=0 skipped=0 suites=5` 가 남는다.
- **단위 테스트 14건 추가(`tests/unit/test_static_junit.py`)**: 행복 경로 2 · 실패 message 6 ·
  누락→skipped/깨짐→failure 2 · 이스케이프·unknown 2 · CLI 2. assert 87건은 ruff S101·bandit
  B101(test_idiom)로 분리돼 gated 6,190 은 그대로고 raw만 ruff 9,708→9,795 · bandit
  4,287→4,374 로 늘었다.
- **워크플로**: `static-analysis.yml` 에 `JUnit report` 단계(`if: always()`) · `Upload JUnit report`
  아티팩트(`static-analysis-junit`, 14일) · 게이트 JSON 5단계에 `if: always()` · 단위 테스트 목록에
  `test_static_junit.py` · legacy 단계명 104→67건. 워크플로 커밋 `96160ab` · 코드 커밋 `d087680`.
- **CI**: **Static analysis 런 `51513360771` success**(bucket PASS 16.13 s · ratchet PASS 15.73 s ·
  ledger 23=23 · legacy 67건·27파일 · JUnit 59/0/0 · 단위 141 passed·1 skipped) · **CI 런
  `51513360648` attempt 2 success**(pytest 1,102 passed · 72 skipped = 1,174 · GoogleTest 30/30 ·
  Robot suites 24+27 · ROS2 docker e2e smoke). attempt 1 은 `test_physical_ai_qa` 2건이 실행 시간
  타이밍으로 실패(2 failed · 1,100 passed · 72 skipped)해 같은 커밋을 재실행해 success였다.


## E501 분포 분석·E402 웨이브 3 — 정적 분석 QA #9

#8 에서 "실제로 필요하다"고 남긴 E402 61건 중 53건을 `sys.path` 부트스트랩 인라인으로 없애고
(→ 8건, physical_ai 4파일은 사유 보강), style 버킷 대부분(4,867건)인 E501 장문 라인을
폴더·패턴·정리 난이도로 분류하는 `e501_profile.py` 를 추가했다.

```bash
python3 experiments/static_analysis/e501_profile.py \
    --json reports/static-analysis/e501-profile.json --md reports/static-analysis/e501-profile.md   # 4,867건 · 154파일 · 10폴더
python3 experiments/static_analysis/legacy_suppressions_report.py \
    --json reports/static-analysis/legacy-suppressions.json --md reports/static-analysis/legacy-suppressions.md   # 14건 · 10파일
python3 experiments/static_analysis/suppression_ledger.py --ledger experiments/static_analysis/suppressions.json \
    --json reports/static-analysis/suppression-ledger.json --md reports/static-analysis/suppression-ledger.md --repo-audit   # 25 = 25 PASS
```

| 폴더 | 건수 | 파일 | 줄바꿈 후보 | 주석·문자열 | 그대로 | 주요 패턴 |
|---|---|---|---|---|---|---|
| experiments/physical_ai | 1,741 | 26 | 1,262 | 464 | 15 | 호출·리터럴 |
| experiments/wireless | 1,392 | 52 | 743 | 632 | 17 | 호출·리터럴 |
| tests/unit | 659 | 48 | 472 | 187 | 0 | assert |
| experiments | 486 | 15 | 244 | 233 | 9 | 호출·리터럴 |
| fault_injector | 194 | 3 | 54 | 131 | 9 | 독스트링 |
| tests/e2e | 110 | 5 | 65 | 44 | 1 | 독스트링 |
| tests/keywords | 104 | 1 | 13 | 91 | 0 | 독스트링 |
| reports | 81 | 1 | 34 | 34 | 13 | 호출·리터럴 |
| sim | 70 | 2 | 43 | 23 | 4 | 호출·리터럴 |
| docker/e2e | 30 | 1 | 22 | 8 | 0 | 호출·리터럴 |

- **E402 웨이브 3 — 부트스트랩 인라인 53건 제거**: ruff 0.17.8 의 E402 는 `sys.path.insert(...)`
  직후 import 를 허용한다. 그동안 E402 가 났던 이유는 부트스트랩 앞의 `ROOT = Path(__file__)...`
  대입문이라, 그 대입을 `sys.path` 식 안으로 인라인하고(뒤에서 ROOT 를 쓰는 파일은 import 블록
  뒤로 대입을 옮김) 18파일 53건을 지웠다 — `experiments/wireless/day18~25` 8파일 26 ·
  `experiments` 8파일 21 · `tests` 2파일 6(`RobotSimLibrary.py` 는 `try/except ImportError` robot
  import 블록을 fault_injector·sim import 뒤로 이동). 동작 변경 0 · `py_compile` OK · 저장소 전체
  ruff E402 는 기존 physical_ai 10건 그대로.
- **physical_ai 8건은 유지·사유 보강**: 4파일은 import 전에 `sys.dont_write_bytecode = True`
  대입이 있어 인라인해도 E402 가 1→3~4건으로 늘었다. 억제를 유지하되 88자 제한 때문에 import
  를 괄호로 나눠 첫 줄에 `# noqa: E402 - sys.dont_write_bytecode 설정 뒤 부트스트랩 임포트`
  사유를 붙였다.
- **범위 밖 레거시 억제 67건·27파일 → 14건·10파일**: E402 61→8(22→4파일) · BLE001 4 ·
  B018 1 · SLF001 1, 사유 있음 7→13 / 없음 60→1(92.9%), 웨이브 [61, 5, 1] → [8, 5, 1],
  버킷은 experiments/physical_ai 8 · experiments/wireless 4(BLE001) · experiments 1(SLF001) ·
  tests/unit 1(B018). 계약 테스트 `test_legacy_suppressions_report.py` 를 새 수치로 갱신.
- **`e501_profile.py`**: ruff `--select E501 --output-format json` + `tokenize`(주석 열 · 독스트링 행 ·
  Py3.12 `FSTRING_START`/`FSTRING_END` 행 · 여러 줄 문자열 행)로 줄마다 패턴 10종을 분류 — 호출·리터럴
  2,515(51.7%) · 독스트링 877(18.0%) · f-string 738(15.2%) · assert 256 · 시그니처 176 · 문자열 125 ·
  주석 107 · 기타 51 · 억제 주석 17 · import 5. 난이도는 줄바꿈 후보 2,952(60.7%) · 주석·문자열
  정리 1,847(37.9%) · 그대로 두기 68(1.4%), 폭은 최소 89 · 중앙 96 · p90 115 · 최대 347이며
  한글 전각 폭 때문만 88자 초과인 줄이 1,425건(29.3%). 정보성(비차단, 종료 코드 0, 쓰기 실패만 2).
- **단위 테스트 21건 추가(`tests/unit/test_e501_profile.py`)**: ruff JSON 파싱 2 · 토큰 인덱스 5 ·
  패턴 분류 5 · 헬퍼 1 · 집계·로드맵 4 · 마크다운 1 · CLI 2 · 저장소 계약 1(4,867건·154파일·
  10폴더, ruff 없으면 skip). `suppressions.json` 에 e501_profile 의 bandit B404·B603 을 SUP-024/025 로
  등록해 대장 25 = 25 PASS, JUnit 은 61 테스트케이스(suppression-ledger 26). 새 assert 93건은
  test_idiom 분리로 gated 6,190 불변(raw ruff 9,795→9,888 · bandit 4,374→4,467).
- **워크플로**: `E501 profile` 단계(`if: always()`) · Publish step summary 에 `e501-profile.md` ·
  단위 목록에 `test_e501_profile.py` · legacy 단계명 67→14건 · 헤더 주석 ⑬. 코드 커밋 `6d3f492` ·
  워크플로 커밋 `0d27752`(Contents API PAT) · 테스트 수정 `b1760dc`.
- **CI**: **Static analysis 런 `51523077772` success**(0d27752 · bucket PASS 11.55 s · ratchet PASS
  11.22 s · ledger 25=25 · legacy 14건·10파일 · e501-profile 4,867건·154파일 · JUnit 61/0/0 ·
  단위 162 passed·1 skipped). CI 런 `51523077789`(0d27752)는 pytest 잡에 ruff 가 없어
  `test_repo_e501_profile_contract` 가 `FileNotFoundError` 로 실패(1 failed · 1,122 passed ·
  72 skipped) → `shutil.which("ruff")` 부재 시 skip 가드를 넣은 `b1760dc` 에서 **Static analysis
  런 `51523827038` success · CI 런 `51523826988` success**(1,122 passed·73 skipped = 1,195 ·
  GoogleTest 30/30 · Robot 24+27 · e2e smoke). 로컬 전체 `pytest` 1,194 passed·1 skipped(194.44 s) ·
  정적 단위 12파일 162 passed·1 skipped(32.63 s).

## E501 소형 폴더 1차 감축·사유 100% — 정적 분석 QA #10

```bash
ruff format docker/e2e/ros2_e2e_probe.py sim/mujoco_sim.py sim/ros2_bridge.py reports/generate_report.py
python3 experiments/static_analysis/e501_profile.py \
    --json reports/static-analysis/e501-profile.json --md reports/static-analysis/e501-profile.md   # 4,749건 · 154파일 · 10폴더
python3 experiments/static_analysis/legacy_suppressions_report.py \
    --json reports/static-analysis/legacy-suppressions.json --md reports/static-analysis/legacy-suppressions.md   # 14건 · 10파일 · 사유 14/0
```

| 폴더 | 전 | 후 | 감축 | 남은 난이도 |
|---|---|---|---|---|
| docker/e2e | 30 | 6 | −24 | 독스트링 6 |
| sim | 70 | 21 | −49 | 텍스트 20 · wrap 1 |
| reports | 81 | 43 | −38 | 텍스트 31 · 그대로 7 · wrap 5 |
| experiments(앵커 갱신) | 486 | 479 | −7 | — |
| **합계** | **4,867** | **4,749** | **−118** | wrap 2,856 · text 1,835 · leave 58 |

- **E501 4,867 → 4,749(−118)**: 3개 소형 폴더 4파일을 `ruff format` 으로 감싸 181→70건(−111),
  포맷이 나눈 뮤턴트 앵커 5곳을 갱신하다 `experiments/mutants.py` · `nightly_gate.py` 에서 7건이 더 줄었다.
  전후 Python AST(`ast.dump`)가 4파일 모두 동일(동작 변화 0), `py_compile` OK. 포맷이 만든 I001 1건은
  `--select I001 --fix` 로 정리. 난이도는 wrap 2,952→2,856 · text 1,847→1,835 · leave 68→58,
  전각 폭 때문만 넘는 줄 1,425→1,406. 폭 구간 89~100 3,145 · 101~110 908 · 111~120 336 ·
  121~150 279 · 151+ 81, 중앙 96 · p90 116 · 최대 347.
- **뮤턴트 앵커 5곳**: `mutants.py` M03·M07·M08, `nightly_gate.py` `estop-qos-volatile` 은 앵커를
  멀티라인 블록으로, `default_contract.py` 의 `max_linear_speed: float = 0.5` 는 `sim/ros2_bridge.py`
  주석을 84폭 한 줄로 다듬어 앵커를 유지했다. 계약 테스트 3파일 56 passed.
- **레거시 억제 사유 커버리지 13/14(92.9%) → 14/14(100%)**: `tests/unit/test_overdispersed_gate.py`
  의 `hist[7][0] = hist[7][0]  # noqa: B018` 에 `- 사유: rep0 자기 대입 잔여(동작 없음)` 를 붙였다.
  `test_legacy_suppressions_report.py` 가 `with_reason 14 / without_reason 0` 과 규칙별
  `without_reason == 0` 을 고정한다. 14건·10파일 · E402 8 · BLE001 4 · B018 1 · SLF001 1 ·
  웨이브 [8, 5, 1] · 버킷 physical_ai 8 · wireless 4 · experiments 1 · tests/unit 1.
- **정책·기준선 하향**: `bucket_policy.json` style cap/target 5,148 → 5,030(per_folder 실험 3,773 ·
  docker 6 · sim 38 · reports 45, per_tool ruff 5,030), `baseline_gated_total` 6,190 → 6,072.
  `baseline.json` `--update-baseline`(gated 6,072 · raw 14,706 · source 4,930 · test_idiom 8,634 ·
  test 1,142). 계약 테스트 `test_bucket_budget.py` · `test_e501_profile.py` 새 수치로 갱신.
- **게이트 실측**: 래칫 PASS(증가 0·감소 0, ruff raw 9,775 · assert 제외 4,317 · gated 5,458 =
  source 4,373 + test 1,085, mypy 459, bandit gated 155 · raw 4,472) · 버킷 **critical 283 ·
  type_bug 759 · style 5,030 PASS**(gated 6,072 · raw 14,706) · 억제 대장 **25 = 25 PASS**(bandit 10 ·
  ruff 14 · cppcheck 1, 대장 밖 14건·10파일 정보성) · strict PASS · JUnit `tests=61 failures=0
  errors=0 skipped=0 suites=5`. 로컬 전체 `pytest` 1,194 passed·1 skipped(192.77 s) · 정적 단위
  12파일 162 passed·1 skipped(37.47 s).
- **CI**: **Static analysis 런 `51530712065` success**(0e6b0a6 · cppcheck 2.19.0 · strict PASS ·
  bucket PASS 12.3 s · ratchet PASS 12.35 s · ledger 25=25 · legacy 14건·10파일 사유 14/0 ·
  e501-profile 4,749건·154파일 · JUnit 61/0/0 · suites 5) · **CI 런 `51530712163` success**
  (pytest 1,122 passed·73 skipped = 1,195 in 206.73 s · GoogleTest 30/30 · Robot 24+27 · e2e smoke).

## 중형 폴더 ruff format 2차·style 5,000선 돌파 — 정적 분석 QA #11

```bash
ruff format tests/keywords/RobotSimLibrary.py tests/e2e/*.py fault_injector/*.py
python3 experiments/static_analysis/e501_profile.py \
    --json reports/static-analysis/e501-profile.json --md reports/static-analysis/e501-profile.md   # 4,600건 · 153파일 · 10폴더
python3 experiments/static_analysis/baseline_ratchet.py --update-baseline
python3 experiments/static_analysis/bucket_budget.py --policy experiments/static_analysis/bucket_policy.json \
    --json reports/static-analysis/bucket-budget.json --md reports/static-analysis/bucket-budget.md   # 283 / 759 / 4,880 PASS
```

| 폴더 | 전 | 후 | 감축 | 남은 난이도 |
|---|---|---|---|---|
| tests/keywords | 104 | 90 | −14 | text 87 · wrap 3 |
| tests/e2e | 110 | 44 | −66 | text 44 (파일 5→4) |
| fault_injector | 194 | 125 | −69 | text 123 · wrap 2 |
| **합계** | **4,749** | **4,600** | **−149** | wrap 2,729 · text 1,823 · leave 48 |

- **E501 4,749 → 4,600(−149)**: 9파일 중 8파일을 `ruff format` 이 다시 썼고(`fault_injector/__init__.py`
  그대로) 전후 `ast.dump` 9/9 동일 · `py_compile` OK · 전체 `pytest` 1,194 passed + 1 skipped.
  파일별 `RobotSimLibrary.py` 104→90 · `stub_ros2.py` 40→27 · `test_docker_e2e_assets.py` 24→4 ·
  `test_nightly_gate_assets.py` 14→2 · `test_ros2_e2e_contract.py` 31→11 · `docker_e2e_helpers.py` 1→0 ·
  `profiles.py` 78→64 · `proxy_node.py` 111→56 · `__init__.py` 5→5. 파일 수 154→153.
  난이도 wrap 2,856→2,729 · text 1,835→1,823 · leave 58→48 · 전각 폭만 1,406→1,360.
  남은 259건 중 254건(98.1%)이 text(독스트링·주석·문자열), wrap 은 5건. 포맷이 import 블록을 정리한
  `test_ros2_e2e_contract.py` 덕에 I001 37→36(−1).
- **포맷이 옮긴 `# type: ignore` 1곳**: `proxy_node.py` 의 `odom=LinkFault(...)` 한 줄 끝에 있던
  `# type: ignore[attr-defined]` 가 멀티라인으로 나뉘며 닫는 괄호 줄에만 남아 mypy attr-defined
  52→54(+2) · mypy 459→461 · type_bug 759→761 FAIL → 인자 두 줄에 각각 지시를 붙여(표시 폭 86·75)
  459건·759건으로 복구. AST 동일이 도구 줄 지시의 동일은 아니다.
- **정책·기준선**: `bucket_policy.json` style 5,030 → 4,880(cap/target 동일, per_tool ruff 4,880 ·
  per_folder tests 970→889 · fault_injector 198→129), `baseline_gated_total` 6,072 → 5,922.
  `baseline.json` gated 5,922 · raw 14,562 · source 4,861 · test_idiom 8,640 · test 1,061.
  계약 테스트 `test_bucket_budget.py`(4,880/5,922) · `test_e501_profile.py`(4,600 · 153파일 · 10폴더 ·
  2,729/1,823/48 · 전각 1,360 · tests/keywords 90 · tests/e2e 44 · fault_injector 125) 갱신.
  새 한글 주석(표시 폭 90)이 E501 1건을 만들어 4,881 로 FAIL → 주석 축약으로 해소.
- **게이트 실측**: 래칫 PASS · 버킷 critical 283 · type_bug 759 · style 4,880 PASS(gated 5,922 ·
  raw 14,562) · 억제 대장 25=25 PASS · 레거시 14건·10파일 사유 14/0 불변 · strict PASS · JUnit 61/0/0/5.
  로컬 전체 `pytest` 1,194 passed + 1 skipped(193.15 s) · 정적 단위 12파일 162 passed + 1 skipped(34.11 s).
- **CI**: **Static analysis 런 `51535035950` success**(df5c87e · cppcheck 2.19.0 · strict PASS ·
  bucket PASS 9.6 s · ratchet PASS 9.54 s · ledger 25=25 · legacy 14건·10파일 사유 14/0 · e501-profile
  4,600건·153파일 · JUnit 61/0/0 suites 5) · **CI 런 `51535035951` success**(pytest 1,122 passed ·
  73 skipped = 1,195 in 207.90 s · GoogleTest 30/30 · Robot 24+27 · ROS2 docker e2e smoke).

## physical_ai gate20~29 ruff format 3차·style 4,500선 돌파 — 정적 분석 QA #12

```bash
ruff format experiments/physical_ai/gate20.py ... experiments/physical_ai/gate29.py
python3 experiments/static_analysis/e501_profile.py \
    --json reports/static-analysis/e501-profile.json --md reports/static-analysis/e501-profile.md   # 4,130건 · 153파일 · 10폴더
python3 experiments/static_analysis/baseline_ratchet.py --update-baseline
python3 experiments/static_analysis/bucket_budget.py --policy experiments/static_analysis/bucket_policy.json \
    --json reports/static-analysis/bucket-budget.json --md reports/static-analysis/bucket-budget.md   # 283 / 759 / 4,410 PASS
```

| 파일 | 전 | 후 | 감축 | 줄 수 |
|---|---|---|---|---|
| gate20.py | 41 | 15 | −26 | 239 → 367 |
| gate21.py | 95 | 50 | −45 | 280 → 494 |
| gate22.py | 66 | 36 | −30 | 277 → 487 |
| gate23.py | 115 | 69 | −46 | 405 → 675 |
| gate24.py | 73 | 57 | −16 | 381 → 525 |
| gate25.py | 104 | 58 | −46 | 352 → 584 |
| gate26.py | 106 | 51 | −55 | 327 → 571 |
| gate27.py | 114 | 44 | −70 | 335 → 594 |
| gate28.py | 128 | 46 | −82 | 362 → 712 |
| gate29.py | 91 | 37 | −54 | 361 → 655 |
| **합계** | **933** | **463** | **−470** | **3,319 → 5,664** |

- **E501 4,600 → 4,130(−470)**: 10파일 모두 `ruff format` 이 다시 썼고 전후 `ast.dump` 10/10 동일 ·
  `py_compile` OK · 전체 `pytest` 1,194 passed + 1 skipped. 감축률 50.4%(파일당 평균 93→46건).
  `experiments/physical_ai` 1,741→1,271, 폴더 1위는 `experiments/wireless` 1,392건(physical_ai 는 2위,
  줄바꿈 후보 기준으로는 777 > 743 로 로드맵 1순위 그대로). 난이도 wrap 2,729→2,244 · text 1,823→1,838
  (문자열 조각 31→59 · f-string 203→190) · leave 48 · 전각 폭만 1,360→1,345 · 파일 수 153 그대로.
- **포맷이 바꾼 독스트링 10/10**: ruff format 0.17.8 은 모듈 독스트링 본문의 공통 2칸 들여쓰기를 지워
  `__doc__` 을 바꾼다 → 포맷만 돌리면 `ast.dump` 동일 0/10(문자열 Constant 만 공백 차이). 원문
  독스트링을 되돌려 AST 동일 10/10 유지 — 대가로 독스트링 줄 E501 6건이 남았다(457 → 463건).
  10파일의 `# type: ignore` 10곳은 한 줄짜리 import 라 그대로, mypy 459 불변.
- **남은 463건**: 호출 235(719→235) · f-string 123(136→123) · 독스트링 75 · 문자열 조각 29(1→29) · 주석 1.
- **정책·기준선**: `bucket_policy.json` style 4,880 → 4,410(cap/target 동일, per_tool ruff 4,410 ·
  per_folder experiments 3,773→3,303), `baseline_gated_total` 5,922 → 5,452. `baseline.json` gated
  5,452 · raw 14,094 · source 4,391 · test_idiom 8,642 · test 1,061. 계약 테스트 `test_bucket_budget.py`
  (4,410/5,452) · `test_e501_profile.py`(4,130 · 153파일 · 10폴더 · 2,244/1,838/48 · 전각 1,345 ·
  wireless 1,392 1위 · physical_ai 1,271 2위) 갱신. assert 1개 추가로 test_idiom 8,640→8,642(+2).
- **게이트 실측**: 래칫 PASS · 버킷 critical 283 · type_bug 759 · style 4,410 PASS(gated 5,452 ·
  raw 14,094) · 억제 대장 25=25 PASS · 레거시 14건·10파일 사유 14/0 불변 · strict PASS · JUnit 61/0/0/5.
  로컬 전체 `pytest` 1,194 passed + 1 skipped(195.69 s) · 정적 단위 12파일 162 passed + 1 skipped(35.62 s).
- **CI**: **Static analysis 런 `51539000088` success**(6dbb695 · cppcheck 2.19.0 · strict PASS · bucket PASS
  16.32 s · ratchet PASS 16.19 s · ledger 25=25 · legacy 14건·10파일 사유 14/0 · e501-profile 4,130건·153파일 ·
  JUnit 61/0/0 suites 5) · **CI 런 `51539000084` success(2번째 시도)** — 1번째 시도는 `ros2 docker e2e smoke`
  스텝이 `[e2e] PASS` 출력 뒤 종료 코드 139(rclpy 종료 경로의 `terminate called without an active exception`)로
  실패 → 실패 잡만 재실행해 통과(pytest 1,122 passed · 73 skipped = 1,195 in 148.70 s · GoogleTest 30/30 ·
  Robot 24+27 · ROS2 docker e2e smoke PASS).

## physical_ai 나머지 16파일 ruff format 4차·style 4,000선 돌파 — 정적 분석 QA #13

```bash
ruff format experiments/physical_ai/*.py   # gate20~29 제외 16파일
python3 experiments/static_analysis/e501_profile.py \
    --json reports/static-analysis/e501-profile.json --md reports/static-analysis/e501-profile.md   # 3,539건 · 153파일 · 10폴더
python3 experiments/static_analysis/baseline_ratchet.py --update-baseline
python3 experiments/static_analysis/bucket_budget.py --policy experiments/static_analysis/bucket_policy.json \
    --json reports/static-analysis/bucket-budget.json --md reports/static-analysis/bucket-budget.md   # 283 / 758 / 3,819 PASS
```

| 파일 | 전 | 후 | 감축 | 줄 수 |
|---|---|---|---|---|
| constrained_recal.py | 108 | 25 | −83 | 777 → 1,171 |
| guard_aware_drift.py | 93 | 12 | −81 | 881 → 1,244 |
| nonlinear_closed_loop.py | 83 | 19 | −64 | 1,150 → 1,439 |
| er_oracle_gate.py | 59 | 12 | −47 | 816 → 1,025 |
| bottlenecks.py | 74 | 30 | −44 | 1,156 → 1,436 |
| gate19.py | 44 | 6 | −38 | 166 → 308 |
| sysid_active.py | 53 | 17 | −36 | 669 → 787 |
| compound_refreeze.py | 43 | 12 | −31 | 929 → 1,114 |
| freeze_drift_est.py | 45 | 18 | −27 | 969 → 1,116 |
| online_residual_calib.py | 41 | 17 | −24 | 689 → 831 |
| cause_lead_time.py | 28 | 4 | −24 | 890 → 1,017 |
| wam_residual_gate.py | 35 | 12 | −23 | 734 → 881 |
| calib_budget_attribution.py | 25 | 6 | −19 | 688 → 814 |
| gate18.py | 23 | 4 | −19 | 128 → 203 |
| lead_time_budget.py | 37 | 19 | −18 | 765 → 896 |
| gate.py | 17 | 4 | −13 | 115 → 181 |
| **합계** | **808** | **217** | **−591** | **11,522 → 14,463** |

- **E501 4,130 → 3,539(−591)**: 16파일 모두 `ruff format` 이 다시 썼고 전후 `ast.dump` 16/16 동일 ·
  `py_compile` OK · 전체 `pytest` 1,194 passed + 1 skipped(199.69 s). 감축률 73.1%(파일당 평균 51→14건).
  `experiments/physical_ai` 1,271→680(폴더 2위, 1위 wireless 1,392). 줄바꿈 후보 로드맵 1순위는 wireless(743).
  난이도 wrap 2,244→1,706 · text 1,838→1,797 · leave 48→36 · 전각 폭만 1,345→1,302 · 파일 수 153 그대로.
- **독스트링 정규화 2/16**: gate18·gate19 에서 모듈 독스트링 공통 들여쓰기 정규화가 발생(포맷만 돌리면
  `ast.dump` 2/16 다름) → 원문 독스트링을 되돌려 AST 동일 16/16(E501 은 217건 그대로).
- **`# type: ignore` 줄바꿈 이동 3건**: 포맷 뒤 mypy arg-type 85→88 FAIL → bottlenecks 의 `out.append(tuple(...))`
  분할로 닫는 괄호 줄로 밀린 주석을 인자 줄로 옮기고, lead_time_budget 의 `round(LAM0/1/10, 4)` 세 줄에
  각각 `# type: ignore[arg-type]` 를 달아 해소. 그 결과 mypy 459→458 · type_bug 759→758(−1).
- **남은 217건**: 독스트링 126 · f-string 56 · 주석 28 · 호출 4 · 기타 3(시그니처·문자열 0).
- **정책·기준선**: `bucket_policy.json` style 4,410 → 3,819(cap/target 동일, per_tool ruff 3,819 ·
  per_folder experiments 3,303→2,712) · type_bug 759→758(mypy 459→458 · experiments 625→624 · arg-type 85→84),
  `baseline_gated_total` 5,452 → 4,860. `baseline.json` gated 4,860 · raw 13,502 · source 3,799 · test_idiom 8,642 ·
  test 1,061. 계약 테스트 `test_bucket_budget.py`(3,819/4,860 · type_bug 758) · `test_e501_profile.py`(3,539 ·
  153파일 · 10폴더 · 1,706/1,797/36 · 전각 1,302 · wireless 1,392 1위 · physical_ai 680 2위 · 로드맵 1순위 wireless) 갱신.
- **게이트 실측**: 래칫 PASS · 버킷 critical 283 · type_bug 758 · style 3,819 PASS(gated 4,860 ·
  raw 13,502) · 억제 대장 25=25 PASS · 레거시 14건·10파일 사유 14/0 불변 · strict PASS · JUnit 61/0/0/5.
  로컬 전체 `pytest` 1,194 passed + 1 skipped(199.69 s) · 정적 단위 12파일 162 passed + 1 skipped.
- **CI**: **Static analysis 런 `51544174490` success**(71b64df · cppcheck 2.19.0 · strict PASS · bucket PASS
  16.25 s · ratchet PASS 16.23 s · ledger 25=25 · legacy 14건·10파일 사유 14/0 · e501-profile 3,539건·153파일 ·
  JUnit 61/0/0 suites 5) · **CI 런 `51544174495` success**(1번째 시도 · pytest 1,122 passed · 73 skipped = 1,195 in
  106.12 s · GoogleTest 30/30 · Robot 24+27 · ROS2 docker e2e smoke PASS).

## wireless 전반부 30파일 ruff format 5차 — 정적 분석 QA #14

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
```

| 파일 | 전 | 후 | 감축 | 줄 수 |
|---|---|---|---|---|
| day13/gen_charts.py | 68 | 6 | −62 | 570 → 958 |
| day7/gen_charts.py | 41 | 3 | −38 | 484 → 882 |
| day11/gen_charts.py | 40 | 3 | −37 | 441 → 682 |
| day12/gen_charts.py | 41 | 4 | −37 | 478 → 750 |
| day8/gen_charts.py | 39 | 5 | −34 | 420 → 775 |
| day8/threat_model.py | 41 | 10 | −31 | 569 → 1,083 |
| day13/hil_auto.py | 52 | 22 | −30 | 580 → 804 |
| day9/gen_charts.py | 33 | 8 | −25 | 393 → 698 |
| day12/bus_sync.py | 33 | 11 | −22 | 543 → 749 |
| day10/gen_charts.py | 23 | 3 | −20 | 377 → 606 |
| day6/gen_charts.py | 21 | 1 | −20 | 393 → 613 |
| day11/rf_congestion.py | 31 | 12 | −19 | 552 → 805 |
| day6/sim.py | 24 | 8 | −16 | 427 → 586 |
| day10/soak.py | 23 | 8 | −15 | 455 → 661 |
| wireless-layer-qa/day2_disassoc_order.py | 17 | 4 | −13 | 281 → 361 |
| wireless-layer-qa/day5_handover_beacon.py | 20 | 9 | −11 | 417 → 515 |
| day7/secureboot.py | 13 | 3 | −10 | 265 → 337 |
| day7/sim.py | 22 | 12 | −10 | 419 → 565 |
| day9/persistence.py | 26 | 16 | −10 | 696 → 804 |
| day9/gate.py | 9 | 2 | −7 | 117 → 176 |
| wireless-layer-qa/day3_rekey_pn.py | 13 | 7 | −6 | 321 → 380 |
| wireless-layer-qa/day4_power_save_gtk.py | 11 | 6 | −5 | 254 → 304 |
| wireless-layer-qa/day1_layer_faults.py | 6 | 3 | −3 | 330 → 369 |
| day7/gate.py | 7 | 5 | −2 | 134 → 191 |
| day8/gate.py | 6 | 4 | −2 | 132 → 189 |
| wireless-layer-qa/gate.py | 2 | 1 | −1 | 190 → 199 |
| day10/gate.py | 4 | 4 | 0 | 62 → 72 |
| day11/gate.py | 3 | 3 | 0 | 63 → 69 |
| day12/gate.py | 1 | 1 | 0 | 58 → 60 |
| day13/gate.py | 2 | 2 | 0 | 62 → 64 |
| **합계** | **672** | **186** | **−486** | **10,483 → 15,307** |
- **E501 3,539 → 3,053(−486)**: `experiments/wireless` 전반부 30파일(672→186, −72.3%)을 `ruff format` 이 다시 썼고
  전후 `ast.dump` 30/30 동일 · `py_compile` OK · 전체 `pytest` 1,194 passed + 1 skipped(195.36 s).
  `experiments/wireless` 1,392→906(52파일 그대로, 1위 유지) · physical_ai 680 2위 · tests/unit 659 3위.
  줄바꿈 후보 로드맵 1순위가 **tests/unit(wrap 472)** 로 바뀌고 wireless(wrap 743→363)가 2순위가 됐다.
  난이도 wrap 1,706→1,326 · text 1,797→1,703 · leave 36→24 · 전각 폭만 1,302→1,144 · 파일 수 153 그대로.
- **I001 7건 동반 해소**: 포맷이 import 블록을 정규화하며 30파일의 I001 이 9→2 로 줄어 style 버킷 감소는
  E501 486 + I001 7 = 493건(3,819 → 3,326).
- **독스트링 정규화 9/30**: day6~day13 `gen_charts.py` 8파일의 모듈 독스트링과 `day11/rf_congestion.py` 의 함수
  `aci_index` 독스트링이 들여쓰기 정규화로 바뀜(포맷만 돌리면 `ast.dump` 9/30 다름, E501 183) → 원문 독스트링을
  되돌려 AST 동일 30/30, E501 186(+3).
- **`# type: ignore` 1곳 보정**: 포맷 뒤 mypy index 143→144 FAIL. `day11/rf_congestion.py` 의 `f = dict(...)` 인자가
  줄로 나뉘며 한 줄에 묶여 중복 제거되던 index 오류가 2건으로 드러남 → `label=SCENARIOS[s]["label"]` 줄에
  `# type: ignore[index]` 를 달아 mypy 458(arg-type 84 · index 143) · `type_bug` 758 유지.
- **30파일 남은 186건**: f-string 82 · 독스트링 77 · 호출 10 · 문자열 9 · 주석 8(시그니처·기타 0).
- **정책·기준선**: `bucket_policy.json` style 3,819 → 3,326(cap/target 동일, per_tool ruff 3,326 ·
  per_folder experiments 2,712→2,219) · `baseline_gated_total` 4,860 → 4,367. `baseline.json` gated 4,367 ·
  raw 13,009 · source 3,306 · test_idiom 8,642 · test 1,061(ruff raw 8,075 · gated 3,754 = 2,750 + 1,004). 계약 테스트
  `test_bucket_budget.py`(3,326/4,367 · type_bug 758) · `test_e501_profile.py`(3,053 · 153파일 · 10폴더 ·
  1,326/1,703/24 · 전각 1,144 · wireless 906 1위 · physical_ai 680 2위 · 로드맵 1순위 tests/unit) 갱신.
- **게이트 실측**: 래칫 PASS · 버킷 critical 283 · type_bug 758 · style 3,326 PASS(gated 4,367 · raw 13,009) ·
  억제 대장 25=25 PASS · 레거시 14건·10파일 사유 14/0 불변 · strict PASS · JUnit 61/0/0/5.
  로컬 전체 `pytest` 1,194 passed + 1 skipped(195.36 s) · 정적 단위 12파일 162 passed + 1 skipped(35.84 s).
- **CI**: **Static analysis 런 `51549347435` success**(99aec46 · cppcheck 2.19.0 · strict PASS · bucket PASS 11.21 s ·
  ratchet PASS 11.09 s · ledger 25=25 · legacy 14건·10파일 사유 14/0 · e501-profile 3,053건·153파일 · JUnit 61/0/0
  suites 5) · **CI 런 `51549347397` success**(1번째 시도 · pytest 1,122 passed · 73 skipped = 1,195 in 208.53 s ·
  GoogleTest 30/30 · Robot 24+27 · ROS2 docker e2e smoke PASS).

## wireless 후반부 22파일 ruff format 6차 — 정적 분석 QA #15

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
```

| 파일 | 전 | 후 | 감축 | 줄 수 |
|---|---|---|---|---|
| day25/drift_cov_rank.py | 61 | 18 | −43 | 1,000 → 1,370 |
| day23/drift_guard.py | 48 | 13 | −35 | 660 → 854 |
| day22/ebx_spending.py | 46 | 13 | −33 | 760 → 967 |
| day24/drift_screen_v2.py | 56 | 26 | −30 | 853 → 1,167 |
| day18/nonstationary_gate.py | 31 | 5 | −26 | 475 → 667 |
| day20/shrunk_rho_gate.py | 28 | 3 | −25 | 583 → 744 |
| day19/overdispersed_gate.py | 31 | 7 | −24 | 967 → 1,215 |
| day25/gate25.py | 49 | 26 | −23 | 328 → 524 |
| day24/gate24.py | 49 | 28 | −21 | 320 → 514 |
| day21/spending_gate.py | 28 | 8 | −20 | 732 → 919 |
| day21/gate.py | 43 | 26 | −17 | 299 → 478 |
| day20/gate.py | 34 | 18 | −16 | 280 → 437 |
| day23/gate.py | 43 | 27 | −16 | 310 → 486 |
| day18/gate.py | 30 | 15 | −15 | 262 → 412 |
| day19/gate.py | 33 | 18 | −15 | 280 → 437 |
| day22/gate.py | 45 | 30 | −15 | 300 → 476 |
| day17/multi_sequential_gate.py | 14 | 5 | −9 | 572 → 691 |
| day17/gate.py | 14 | 8 | −6 | 247 → 376 |
| day16/gate.py | 10 | 5 | −5 | 228 → 304 |
| day14/gate.py | 10 | 6 | −4 | 81 → 112 |
| day14/wilson_gate.py | 9 | 5 | −4 | 561 → 712 |
| day16/sequential_gate.py | 8 | 4 | −4 | 526 → 669 |
| **합계** | **720** | **314** | **−406** | **10,624 → 14,531** |
- **E501 3,053 → 2,647(−406)**: `experiments/wireless` 후반부 22파일(720→314, −56.4%)을 `ruff format` 이 다시 썼고
  전후 `ast.dump` 22/22 동일 · `py_compile` OK · 전체 `pytest` 1,194 passed + 1 skipped(192.52 s).
  `experiments/wireless` 906→500(52파일 그대로) · physical_ai 680 1위 · tests/unit 659 2위 · wireless 500 3위 ·
  experiments 479 4위. 줄바꿈 후보 로드맵은 tests/unit(wrap 472) 1순위 → experiments(241) → physical_ai(239) →
  wireless(wrap 363→40) → reports(5). 난이도 wrap 1,326→1,003 · text 1,703→1,625 · leave 24→19 ·
  전각 폭만 1,144→1,114 · 파일 수 153 그대로.
- **I001 1건 동반 해소**: `day14/gate.py` 1건이 0건이 되어 style 버킷 감소는 E501 406 + I001 1 = 407건(3,326 → 2,919).
- **독스트링 정규화 1/22**: `day19/overdispersed_gate.py` 의 함수 `simulate_drift` 독스트링 들여쓰기가 4칸으로
  정규화돼(포맷만: `ast.dump` 21/22 동일) 원문을 되돌려 AST 동일 22/22, E501 314 그대로.
- **`# type: ignore` 보정 없음**: 포맷 뒤 mypy 458건과 코드별 분포(arg-type 84 · index 143 · assignment 81 …)가
  전후 같아 `type_bug` 758 유지에 손댈 곳이 없었다.
- **22파일 남은 314건**: f-string 145 · 독스트링 124 · 호출 30 · 문자열 10 · 주석 5(시그니처·기타·import 0).
- **정책·기준선**: `bucket_policy.json` style 3,326 → 2,919(cap/target 동일, per_tool ruff 2,919 ·
  per_folder experiments 2,219→1,812) · `baseline_gated_total` 4,367 → 3,960. `baseline.json` gated 3,960 ·
  raw 12,606 · source 2,899 · test_idiom 8,646 · test 1,061(ruff raw 7,670 · gated 3,347 = 2,343 + 1,004 ·
  bandit raw 4,478 · assert 제외 4,323). 계약 테스트 `test_bucket_budget.py`(2,919/3,960 · type_bug 758) ·
  `test_e501_profile.py`(2,647 · 153파일 · 10폴더 · 1,003/1,625/19 · 전각 1,114 · physical_ai 680 1위 ·
  tests/unit 659 2위 · 로드맵 1순위 tests/unit · 2순위 experiments) 갱신.
- **게이트 실측**: 래칫 PASS · 버킷 critical 283 · type_bug 758 · style 2,919 PASS(gated 3,960 · raw 12,606) ·
  억제 대장 25=25 PASS · 레거시 14건·10파일 사유 14/0 불변 · strict PASS · JUnit 61/0/0/5.
  로컬 전체 `pytest` 1,194 passed + 1 skipped(192.52 s) · 정적 단위 12파일 162 passed + 1 skipped(33.38 s).
- **CI**: **Static analysis 런 `51554665127` success**(bb2395a · cppcheck 2.19.0 · strict PASS · bucket PASS 8.41 s ·
  ratchet PASS 8.68 s · ledger 25=25 · legacy 14건·10파일 사유 14/0 · e501-profile 2,647건·153파일 · JUnit 61/0/0
  suites 5) · **CI 런 `51554665040` success**(1번째 시도 · pytest 1,122 passed · 73 skipped = 1,195 in 157.21 s ·
  GoogleTest 30/30 · Robot 24+27 · ROS2 docker e2e smoke PASS).

## tests/unit 48파일 ruff format 7차·시리즈 결산 — 정적 분석 QA #16

```bash
ruff format $(ruff check --select E501 --output-format json tests/unit \
    | python3 -c "import json,sys; print(' '.join(sorted({x['filename'] for x in json.load(sys.stdin)})))")   # 48파일
python3 experiments/static_analysis/e501_profile.py \
    --json reports/static-analysis/e501-profile.json --md reports/static-analysis/e501-profile.md   # 2,167건 · 144파일 · 10폴더
python3 experiments/static_analysis/baseline_ratchet.py --update-baseline
python3 experiments/static_analysis/bucket_budget.py --policy experiments/static_analysis/bucket_policy.json \
    --json reports/static-analysis/bucket-budget.json --md reports/static-analysis/bucket-budget.md   # 283 / 758 / 2,439 PASS
```

| 파일 | 전 | 후 | 감축 | 줄 수 |
|---|---|---|---|---|
| test_gate_verdict.py | 46 | 4 | −42 | 379 → 542 |
| test_profiles.py | 50 | 15 | −35 | 457 → 522 |
| test_overdispersed_gate.py | 34 | 7 | −27 | 394 → 498 |
| test_experiments.py | 19 | 2 | −17 | 202 → 261 |
| test_fault_proxy.py | 22 | 5 | −17 | 342 → 386 |
| test_multi_sequential_gate.py | 24 | 7 | −17 | 315 → 367 |
| test_compound_refreeze.py | 18 | 2 | −16 | 330 → 426 |
| test_physical_ai_qa.py | 19 | 3 | −16 | 362 → 416 |
| test_drift_screen_v2.py | 15 | 0 | −15 | 306 → 379 |
| test_cause_lead_time.py | 15 | 1 | −14 | 262 → 326 |
| test_ros2_bridge.py | 17 | 3 | −14 | 253 → 304 |
| test_freeze_drift_est.py | 19 | 6 | −13 | 343 → 390 |
| test_shrunk_rho_gate.py | 13 | 0 | −13 | 290 → 329 |
| test_wilson_gate.py | 13 | 0 | −13 | 496 → 620 |
| test_nonlinear_closed_loop.py | 15 | 3 | −12 | 264 → 303 |
| 나머지 33파일 | 320 | 121 | −199 | 7,940 → 8,914 |
| **합계** | **659** | **179** | **−480** | **12,935 → 14,983** |

- **ruff format 48파일 — 동작 변화 0**: 47파일 재작성 · 1파일(`test_safety_defaults_snapshot.py`, E501 4건) 그대로.
  전후 `ast.dump` **48/48 동일**(독스트링 정규화 0파일) · `py_compile` OK · `pytest` 1,194 passed + 1 skipped(191.66 s).
  659 → 179(−480, −72.8%), 줄 수 12,935 → 14,983(+15.8%), diff +3,098/−1,050(47파일).
  **9파일이 0건**(test_drift_screen_v2 · test_shrunk_rho_gate · test_wilson_gate · test_sequential_gate ·
  test_threat_model · test_wireless_layer_qa · test_rf_congestion · test_suite_cost · test_soak).
- **부수 효과 · mypy 없음**: I001·UP 등 다른 규칙 변동 0(style 감소 = E501 480). `# type: ignore` 보정 0곳 —
  포맷 뒤 mypy 458건과 코드별 분포(arg-type 84 · index 143 · assignment 81 …)가 전후 동일해 `type_bug` 758 유지.
- **E501 2,647 → 2,167(−480)**: `tests/unit` 659 → 179(48 → 39파일). 폴더 순위 physical_ai 680 · wireless 500 ·
  experiments 479 · **tests/unit 179(4위)** · fault_injector 125 · tests/keywords 90. 로드맵은 1순위 experiments(wrap 241) →
  2순위 physical_ai(239) → 3순위 wireless(40) → 4순위 reports(5) → 5순위 tests/keywords(3) → 6순위 tests/unit(wrap 2·text 177).
  wrap 1,003→533(−470) · text 1,625→1,615(−10) · leave 19 · 전각 1,114→1,056(−58, 48.7%) · 파일 153→144(−9).
- **tests/unit 남은 179건**: 독스트링 134 · 주석 37 · 문자열 5 · f-string 1 · 호출 1 · 시그니처 1(assert 222→0 · wrap 472→2).
- **정책·기준선**: `bucket_policy.json` style 2,919 → 2,439(cap/target 동일, per_tool ruff 2,439 · per_folder tests 889→409) ·
  `baseline_gated_total` 3,960 → 3,480. `baseline.json` gated 3,480 · raw 12,134 · source 2,899 · test_idiom 8,654 ·
  test 581(ruff raw 7,194 · gated 2,867 = 2,343 + 524 · bandit raw 4,482 · assert 제외 4,327).
  계약 테스트 `test_bucket_budget.py`(2,439/3,480 · type_bug 758) · `test_e501_profile.py`(2,167 · 144파일 · 10폴더 ·
  533/1,615/19 · 전각 1,056 · physical_ai 680 1위 · wireless 500 2위 · experiments 479 3위 · tests/unit 179 4위 ·
  로드맵 1순위 experiments · 2순위 physical_ai) 갱신 — 새 assert 4개로 test_idiom 8,646 → 8,654(+8).
- **시리즈 결산(#1~#16)**: E501 4,870 → 2,167(−2,703, −55.5%) · style 5,360 → 2,439(−2,921, −54.5%) ·
  gated 6,402 → 3,480(−2,922) · 레거시 억제 130건·46파일 → 14건·10파일 · 사유 14/14(100%) · critical 283 불변 ·
  type_bug 762 → 758(mypy 462 → 458) · 억제 대장 14 → 25항목 일치 · JUnit 0 → 61 테스트케이스 · pytest 1,055 → 1,194.
- **게이트 실측**: 래칫 PASS · 버킷 critical 283 · type_bug 758 · style 2,439 PASS(gated 3,480 · raw 12,134) ·
  억제 대장 25=25 PASS · 레거시 14건·10파일 사유 14/0 불변 · strict PASS · JUnit 61/0/0/5.
  로컬 전체 `pytest` 1,194 passed + 1 skipped(191.66 s) · 정적 단위 12파일 162 passed + 1 skipped(36.04 s).
- **CI**: **Static analysis 런 `51559776431` success**(2e43153 · cppcheck 2.19.0 · strict PASS · bucket PASS 15.56 s ·
  ratchet PASS 15.36 s · ledger 25=25 · legacy 14건·10파일 사유 14/0 · e501-profile 2,167건·144파일 · JUnit 61/0/0
  suites 5) · **CI 런 `51559776439` success**(1번째 시도 · pytest 1,122 passed · 73 skipped = 1,195 in 116.60 s ·
  GoogleTest 30/30 · Robot 24+27 · ROS2 docker e2e smoke PASS).

## 한계와 다음

- 억제 대장은 관리 범위(`experiments/static_analysis`) 안의 주석 토큰만 센다. C 블록 주석이
  여러 줄에 걸쳐 `cppcheck-suppress` 를 담는 특이한 형식은 줄 단위 스캔이라 놓칠 수 있고,
  레거시 범위 밖 14건(`E402` 8 · `BLE001` 4 · `B018` 1 · `SLF001` 1, 사유 14/14)은 정보성 수치·분류 리포트만 남긴다(점진적 등록 후보).
- 심화 C 샘플은 7종, 심화 Python 샘플은 11종이다. cppcheck ID 는 버전에 따라 갈릴 수 있다(`compareValueOutOfTypeRangeError`
  vs `knownConditionTrueFalse` 사례) — 2.16.2·2.22.0 양쪽에서 같은 ID 로 나오는 것만 채택했다.
  Python 심화 샘플도 도구 버전이 바뀌면 규칙 ID 가 달라질 수 있다(현재 ruff 0.17.8 · mypy 2.5.0 · bandit 1.9.4).
- `--advanced-only` 는 cppcheck 만, `--advanced-python-only` 는 ruff·mypy·bandit 만 돌린다.
- **MISRA 애드온은 참고 매핑만**: `misra_probe.py` 는 규칙 텍스트 없이 ID 별 건수만 남긴다.
  적합성 인증·규칙별 준수 판정이 아니며, CI 의 apt cppcheck 에 애드온이 없으면 `addon_available: false`
  와 오류 줄만 기록한다. 뮤테이션 실험(Python 12종 · C 10종)과 래칫 버킷 예산은 #5~#6에서 다뤘다.
- 샘플은 학습용으로 단순화한 코드이며 실제 펌웨어의 커널/RTOS·동시성(데이터 레이스)·DMA
  정렬 같은 결함은 다루지 않는다.
- 도구 버전이 바뀌면 규칙 ID·검출 수가 달라질 수 있다(`run.json` 의 `environment.tools` 에
  버전을 함께 남긴다). 래칫 비교는 규칙별 정확 일치라 ruff/mypy/bandit 버전을 올리는 커밋에서는
  `--update-baseline` 으로 기준선을 함께 갱신해야 한다. mypy repo 요약은 `--no-site-packages` 로
  설치 패키지 영향을 없애고 `--exclude experiments/static_analysis` 로 엄격 범위를 빼 로컬과 CI 수치를 같게 했다.
- 다음 단계 후보(정적 분석 QA #16 으로 시리즈 종료): 남은 E501 2,167건 중 wrap 후보는 533건(24.6%)이고
  1순위 experiments(479건·wrap 241) → 2순위 physical_ai(680건·wrap 239) → 3순위 wireless(500건·wrap 40) 순이다.
  f-string·독스트링 줄 나누기, C 뮤턴트를 GoogleTest 하네스로 확장, JUnit XML 을 PR annotation 으로 연결도 남아 있다.
  CI `ros2 docker e2e smoke` 는 프로브 PASS 뒤 종료 시 rclpy 정리에서 간헐적으로 종료 코드 139 를 낼 수 있다
  (같은 커밋 재실행으로 통과 — 회귀와 구분해 로그의 `[e2e] PASS` 출력을 먼저 본다). 뮤테이션 비교는
  Python 12종만 다루고 정적 도구와 단위 테스트 중 하나의 축만 보므로
  커버리지 자체(브랜치·뮤테이션 스코어)를 재는 것이 아니다.
