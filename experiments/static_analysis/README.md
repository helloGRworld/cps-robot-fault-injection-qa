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
| `python_samples/buggy_samples.py` | ruff·mypy·bandit 이 각각 잡는 Python 결함 패턴(미사용 import/변수, 맨 except, 가변 기본 인자, 하드코딩 비밀번호, pickle, eval, shell=True, `/tmp`, 타입 오류) |
| `python_samples/fixed_samples.py` | 수정본 — 세 도구 모두 0건(정당한 `# nosec` + `# noqa` 억제 2건, 사유 주석 포함) |
| `gate_static.py` | 도구 실행·출력 파싱(XML/JSON/JSONL)·기대 검출 행렬 판정·`reports/static-analysis/run.json` 저장 |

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

## CI 게이트 설계 — 신규만 차단, 레거시는 정보성

| 층 | 대상 | 판정 | CI 동작 |
|---|---|---|---|
| **strict** | `experiments/static_analysis/` 결함 샘플·수정본 + `gate_static.py` 자신 | 버그본 필수 ID 전부 검출 + 수정본 0건 + 자체 0건 | 하나라도 어긋나면 **종료 코드 1(빨간불)** |
| **repo** | 기존 레거시 폴더(`experiments`·`sim`·`fault_injector`·`qa`·`tests`·`cpp`) | 정보성 요약만 | 실패해도 **비차단**(`--repo-only || true`), `run.json` 아티팩트·Step Summary 로 기록 |

레거시 코드에 지금부터 엄격 문을 걸면 기존 1,000여 테스트와 무관하게 CI 가 영구히 빨간불이
된다(실제로 로컬 측정에서 레거시 ruff 9,399건 · bandit 3,766건 · mypy 514건이 나왔다). 그래서
신규 실험 폴더에만 차단 문을 걸고, 레거시는 추세를 보는 정보성 리포트로 분리했다.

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

# 4) 단위 테스트 (외부 도구 없이 파서·판정·샘플 계약 검증, 도구가 있으면 통합 1건 추가)
python3 -m pytest tests/unit/test_static_analysis_gate.py -q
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

| 도구 | 검출 | 상위 규칙 | 파일 수 |
|---|---|---|---|
| cppcheck (`cpp/safety_monitor/src`, C++17) | 1건 | `useStlAlgorithm` 1 | 1 |
| ruff (저장소 전체, 신규 샘플 제외) | 9,399건 | `E501` 4,870 · `S101` 3,621 · `UP006` 206 · `B905` 128 · `B007` 66 · `F401` 56 · `F841` 37 · `I001` 37 | 154 |
| mypy (비엄격, `fault_injector`·`sim`·`experiments`) | 514건 | `index` 144 · `assignment` 103 · `arg-type` 91 · `attr-defined` 52 · `operator` 26 · `call-overload` 24 · `union-attr` 19 | 69 |
| bandit (파이썬 폴더 전체) | 3,766건 | `B101` 3,621 · `B311` 63 · `B603` 30 · `B404` 14 · `B314` 9 · `B607` 9 · `B105` 7 · `B405` 7 | 80 |

레거시 검출의 대부분은 `E501`(줄 길이)과 `S101`/`B101`(테스트의 `assert`)로, 결함이라기보다
스타일·테스트 관용구다. 이 숫자가 크다고 CI 를 세우지 않고, 신규 폴더의 엄격 문만 세운다.

## 한계와 다음

- 샘플은 학습용으로 단순화한 코드이며 실제 펌웨어의 커널/RTOS·동시성(데이터 레이스)·DMA
  정렬 같은 결함은 다루지 않는다.
- 도구 버전이 바뀌면 규칙 ID·검출 수가 달라질 수 있다(`run.json` 의 `environment.tools` 에
  버전을 함께 남긴다).
- 다음 단계 후보: Python 쪽 `pytest` 기반 뮤테이션 실험과 결합해 "정적 검출 → 동적 검출"의
  문턱을 비교하거나, cppcheck `--addon=misra` 를 참고 매핑용으로만 돌려 보는 실험.
