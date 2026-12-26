"""차량 SW QA #17 — 가상 테스트 순서 셔플링·격리(polluter/victim) 모델.

실제 pytest·CI 러너·차량 ECU 가 아니라 표준 라이브러리만으로 만든 합성
시뮬레이션이다. 테스트 10종(A~J)이 상태 캐리어 4종(전역 싱글턴 · 임시 파일 ·
환경변수 · 타이머/캐시)과 랜덤 시드(RNG)를 쓰고 지우는 흐름을 흉내 내고,
순서를 섞은 세션(shuffle session)과 쌍 행렬(pair probe) · 진단기 · 재시도
위에서 결함을 주입한다.

  · 상태 캐리어: singleton("cfg.mode") · env("QA_MODE") · tmp("export.bin")
    · cache("speed") + timer("refresh") · RNG(SplitMix64 스트림)
  · polluter 4(A·C·E·G) → victim 4(B·D·F·H) 쌍과 RNG 소비 테스트 2(I·J)
  · 감독관 도메인 7: STATE · RNG · ORDER · TRACE · TEARDOWN · RETRY · SHUFFLE
  · 감독관 사유 14종, 합성 결함 코드 E711~E772
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from enum import IntEnum, StrEnum

MASK64 = 0xFFFFFFFFFFFFFFFF

BASE_SEED = 20261240
DEFAULT_TRIALS = 200

TICK_MS = 10
ANOMALY_LATCH_MS = 300

#: 셔플 세션 — 테스트 슬롯 100 ms(셋업 +10 · 본문 +30 · 정리 +50 · 점검 +70).
TEST_SLOT_MS = 100
SETUP_OFFSET_MS = 10
BODY_OFFSET_MS = 30
TEARDOWN_OFFSET_MS = 50
CHECK_OFFSET_MS = 70
SESSION_MS = 1000
SESSION_COUNT = 3
SESSIONS_END_MS = SESSION_COUNT * SESSION_MS

#: 쌍 행렬 — 90개 순서 쌍, 쌍당 40 ms(앞 +2/+6/+10/+14, 뒤 +22/+26/+30/+34).
PAIR_START_MS = 3000
PAIR_SLOT_MS = 40
PAIR_FIRST_SETUP_MS = 2
PAIR_FIRST_BODY_MS = 6
PAIR_FIRST_TEARDOWN_MS = 10
PAIR_FIRST_CHECK_MS = 14
PAIR_SECOND_SETUP_MS = 22
PAIR_SECOND_BODY_MS = 26
PAIR_SECOND_TEARDOWN_MS = 30
PAIR_SECOND_CHECK_MS = 34
PAIRS_END_MS = PAIR_START_MS + 90 * PAIR_SLOT_MS

#: 진단기 자체 시험(카나리아) — 100 ms 간격 단계.
DIAG_START_MS = 6600
DIAG_STEP_MS = 100
PAIR_DECISION_MS = 7000
PREFIX_DECISION_MS = 7500
TRACE_VERIFY_MS = 7600
DIAG_END_MS = 7700

#: 재시도 자체 시험.
RETRY_ATTEMPT1_MS = 7700
RETRY_CHECK_MS = 7800
RETRY_VERIFY_MS = 7900

#: 단독(격리) 기준선.
SOLO_START_MS = 8000
SIM_END_MS = 9000

SUITE: tuple[str, ...] = ("A", "B", "C", "D", "E", "F", "G", "H", "I", "J")

CARRIERS: tuple[str, ...] = ("singleton", "env", "tmp", "cache")
RNG_TESTS: frozenset[str] = frozenset({"I", "J"})
CLEANER_TESTS: frozenset[str] = frozenset({"A", "C", "E", "G"})

DRAW_MOD = 1_000_000
HARNESS_RNG_SEED = 0x00C0FFEE12345678

CANARY_VICTIM = "B"
CANARY_POLLUTER = "A"
CANARY_PREFIX: tuple[str, ...] = ("A",)
CANARY_CANDIDATES: tuple[str, ...] = ("A", "C", "E", "G")
CANARY_PAIR_PROBES: tuple[tuple[str, str, str], ...] = (
    ("A", "B", "FAIL"),
    ("C", "B", "PASS"),
    ("E", "B", "PASS"),
    ("G", "B", "PASS"),
)
CANARY_PREFIX_PROBES: tuple[tuple[tuple[str, ...], str], ...] = (
    (("C", "E", "G", "B"), "PASS"),
    (("A", "E", "G", "B"), "FAIL"),
    (("A", "G", "B"), "FAIL"),
    (("A", "B"), "FAIL"),
)


# ── 감독관 도메인·합성 결함 코드 ─────────────────────────────────────────────


class Domain(StrEnum):
    """감독관 이상 분류(영향 도메인)."""

    STATE = "STATE"
    RNG = "RNG"
    ORDER = "ORDER"
    TRACE = "TRACE"
    TEARDOWN = "TEARDOWN"
    RETRY = "RETRY"
    SHUFFLE = "SHUFFLE"


#: 감독관 합성 결함 코드(E7xx) — 상태 E71x · 랜덤 E72x · 순서 E73x ·
#: 역추적 E74x · 정리 E75x · 재시도 E76x · 셔플 E77x.
class FaultCode(IntEnum):
    """합성 결함 코드(16진 4자리)."""

    SINGLETON_RESIDUE = 0xE711
    TMPDIR_RESIDUE = 0xE712
    ENV_RESIDUE = 0xE713
    CACHE_RESIDUE = 0xE714
    RNG_SEED_MISMATCH = 0xE721
    ORDER_DEPENDENT_VERDICT = 0xE731
    PAIR_POLLUTER_WRONG = 0xE741
    PAIR_POLLUTER_MISSING = 0xE742
    PREFIX_NOT_MINIMAL = 0xE743
    PREFIX_BACKTRACE_FAILED = 0xE744
    TEARDOWN_MISSING = 0xE751
    RETRY_MASKED_FAILURE = 0xE761
    SHUFFLE_ORDER_MISMATCH = 0xE771
    SHUFFLE_PERMUTATION_INCOMPLETE = 0xE772


#: 사유 키 → 합성 결함 코드.
FAULT_CODES: dict[str, int] = {
    "singleton_residue": int(FaultCode.SINGLETON_RESIDUE),
    "tmpdir_residue": int(FaultCode.TMPDIR_RESIDUE),
    "env_residue": int(FaultCode.ENV_RESIDUE),
    "cache_residue": int(FaultCode.CACHE_RESIDUE),
    "rng_seed_mismatch": int(FaultCode.RNG_SEED_MISMATCH),
    "order_dependent_verdict": int(FaultCode.ORDER_DEPENDENT_VERDICT),
    "pair_polluter_wrong": int(FaultCode.PAIR_POLLUTER_WRONG),
    "pair_polluter_missing": int(FaultCode.PAIR_POLLUTER_MISSING),
    "prefix_not_minimal": int(FaultCode.PREFIX_NOT_MINIMAL),
    "prefix_backtrace_failed": int(FaultCode.PREFIX_BACKTRACE_FAILED),
    "teardown_missing": int(FaultCode.TEARDOWN_MISSING),
    "retry_masked_failure": int(FaultCode.RETRY_MASKED_FAILURE),
    "shuffle_order_mismatch": int(FaultCode.SHUFFLE_ORDER_MISMATCH),
    "shuffle_permutation_incomplete": int(
        FaultCode.SHUFFLE_PERMUTATION_INCOMPLETE
    ),
}

FAULT_LABELS: dict[str, str] = {
    "singleton_residue": "전역 싱글턴 상태(cfg.mode) 잔류",
    "tmpdir_residue": "임시 파일(export.bin) 잔해",
    "env_residue": "환경변수(QA_MODE) 오염 잔류",
    "cache_residue": "타이머·캐시 미초기화 잔류",
    "rng_seed_mismatch": "테스트별 RNG 시드 비고정 누수",
    "order_dependent_verdict": "polluter 뒤 victim 판정 뒤집힘(순서 의존)",
    "pair_polluter_wrong": "쌍 역추적이 틀린 polluter 지목",
    "pair_polluter_missing": "쌍 역추적이 polluter 미지목",
    "prefix_not_minimal": "prefix 역추적이 최소 집합이 아님",
    "prefix_backtrace_failed": "prefix 역추적 실패(빈·오답 집합)",
    "teardown_missing": "클리너(teardown) 실행 누락",
    "retry_masked_failure": "재시도 통과로 순서 의존 실패 마스킹",
    "shuffle_order_mismatch": "셔플 시드와 다른 실행 순서",
    "shuffle_permutation_incomplete": "셔플 순열 누락·중복(커버리지 구멍)",
}

#: 사유 키 → 영향 도메인.
FAULT_DOMAINS: dict[str, str] = {
    "singleton_residue": str(Domain.STATE),
    "tmpdir_residue": str(Domain.STATE),
    "env_residue": str(Domain.STATE),
    "cache_residue": str(Domain.STATE),
    "rng_seed_mismatch": str(Domain.RNG),
    "order_dependent_verdict": str(Domain.ORDER),
    "pair_polluter_wrong": str(Domain.TRACE),
    "pair_polluter_missing": str(Domain.TRACE),
    "prefix_not_minimal": str(Domain.TRACE),
    "prefix_backtrace_failed": str(Domain.TRACE),
    "teardown_missing": str(Domain.TEARDOWN),
    "retry_masked_failure": str(Domain.RETRY),
    "shuffle_order_mismatch": str(Domain.SHUFFLE),
    "shuffle_permutation_incomplete": str(Domain.SHUFFLE),
}

DOMAIN_ORDER: tuple[str, ...] = tuple(d.value for d in Domain)

#: 캐리어 → 잔류 사유 키.
RESIDUE_REASON: dict[str, str] = {
    "singleton": "singleton_residue",
    "env": "env_residue",
    "tmp": "tmpdir_residue",
    "cache": "cache_residue",
}


def fault_code_hex(kind: str) -> str:
    """사유 키의 합성 결함 코드(16진 4자리)."""
    return f"{FAULT_CODES[kind]:04X}"


#: 합성 결함 스위치 키 — 시나리오마다 하나를 켠다.
FAULT_SWITCHES: tuple[str, ...] = (
    "singleton_clean_skip",
    "tmp_clean_skip",
    "env_clean_skip",
    "cache_clean_skip",
    "rng_reseed_skip",
    "sequential_leak",
    "diag_pair_wrong",
    "diag_pair_missing",
    "diag_prefix_superset",
    "diag_prefix_empty",
    "teardown_omit_A",
    "retry_clean_context",
    "shuffle_ignore_seed",
    "shuffle_drop_last",
    "latency_pollution",
)

EMPTY_FAULTS: frozenset[str] = frozenset()


# ── 결정론 PRNG ──────────────────────────────────────────────────────────────


class SplitMix64:
    """결정론 64비트 PRNG(플랫폼 독립)."""

    def __init__(self, seed: int) -> None:
        self.state = seed & MASK64

    def next_u64(self) -> int:
        self.state = (self.state + 0x9E3779B97F4A7C15) & MASK64
        z = self.state
        z = ((z ^ (z >> 30)) * 0xBF58476D1CE4E5B9) & MASK64
        z = ((z ^ (z >> 27)) * 0x94D049BB133111EB) & MASK64
        return z ^ (z >> 31)

    def randrange(self, a: int, b: int | None = None) -> int:
        if b is None:
            return self.next_u64() % a
        return a + self.next_u64() % (b - a)


# ── 테스트 스위트 ────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class TestSpec:
    """가상 테스트 1종 — 쓰고 지우는 캐리어와 polluter/victim 관계."""

    key: str
    name: str
    role: str  # "polluter" | "victim" | "rng"
    carrier: str | None
    polluter: str | None
    victim: str | None

    def as_dict(self) -> dict[str, str | None]:
        return {
            "key": self.key,
            "name": self.name,
            "role": self.role,
            "carrier": self.carrier,
            "polluter": self.polluter,
            "victim": self.victim,
        }


SUITE_SPECS: tuple[TestSpec, ...] = (
    TestSpec("A", "test_config_override", "polluter", "singleton", None, "B"),
    TestSpec("B", "test_config_default", "victim", "singleton", "A", None),
    TestSpec("C", "test_env_override", "polluter", "env", None, "D"),
    TestSpec("D", "test_env_default", "victim", "env", "C", None),
    TestSpec("E", "test_export_artifact", "polluter", "tmp", None, "F"),
    TestSpec("F", "test_workspace_clean", "victim", "tmp", "E", None),
    TestSpec("G", "test_cache_warmup", "polluter", "cache", None, "H"),
    TestSpec("H", "test_cache_cold", "victim", "cache", "G", None),
    TestSpec("I", "test_rng_draw", "rng", None, None, None),
    TestSpec("J", "test_rng_replay", "rng", None, None, None),
)

SPEC_BY_KEY: dict[str, TestSpec] = {s.key: s for s in SUITE_SPECS}
CARRIER_OF: dict[str, str] = {
    s.key: s.carrier for s in SUITE_SPECS if s.carrier is not None
}
POLLUTER_OF: dict[str, str] = {
    s.key: s.polluter for s in SUITE_SPECS if s.polluter is not None
}
VICTIM_OF: dict[str, str] = {
    s.key: s.victim for s in SUITE_SPECS if s.victim is not None
}

#: 캐리어별 정상 기준값(베이스라인).
BASELINE_SINGLETON_MODE = "comfort"
POLLUTED_SINGLETON_MODE = "sport"
BASELINE_ENV_VALUE: str | None = None
POLLUTED_ENV_VALUE = "hil"
TMP_ARTIFACT = "export.bin"
CACHE_KEY = "speed"
CACHE_VALUE = 42
TIMER_NAME = "refresh"


def rng_seed_for(session_seed: int, key: str) -> int:
    """테스트별 RNG 시드 — 실행 순서와 무관하게 (세션 시드, 테스트 키)로 고정."""
    return (session_seed ^ ((ord(key) + 1) * 0x9E3779B97F4A7C15)) & MASK64


def reference_draw(session_seed: int, key: str) -> tuple[int, int]:
    """테스트 1종의 격리 기준 난수 2개(테스트 시드 SplitMix64 스트림)."""
    rng = SplitMix64(rng_seed_for(session_seed, key))
    return (rng.next_u64() % DRAW_MOD, rng.next_u64() % DRAW_MOD)


def session_seed_for(trial_seed: int, index: int) -> int:
    """시행 시드와 세션 번호로 세션 시드를 파생한다."""
    mix = ((index + 1) * 0x632BE59BD9B4E019) & MASK64
    return SplitMix64(trial_seed ^ mix).next_u64()


def reference_order(
    session_seed: int, suite: Sequence[str] = SUITE
) -> tuple[str, ...]:
    """세션 시드로 정해지는 기준 셔플 순서(Fisher-Yates · SplitMix64)."""
    rng = SplitMix64(session_seed)
    items = list(suite)
    for i in range(len(items) - 1, 0, -1):
        j = rng.randrange(i + 1)
        items[i], items[j] = items[j], items[i]
    return tuple(items)


# ── 상태 스냅샷 ──────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class StateView:
    """테스트 정리 직후의 캐리어 스냅샷(불변)."""

    singleton_mode: str
    env_qa: str | None
    tmp_entries: tuple[str, ...]
    cache_entries: tuple[tuple[str, int], ...]
    timers: tuple[str, ...]

    def polluted_carriers(self) -> tuple[str, ...]:
        """베이스라인과 다른 캐리어 목록."""
        out: list[str] = []
        if self.singleton_mode != BASELINE_SINGLETON_MODE:
            out.append("singleton")
        if self.env_qa != BASELINE_ENV_VALUE:
            out.append("env")
        if self.tmp_entries:
            out.append("tmp")
        if self.cache_entries or self.timers:
            out.append("cache")
        return tuple(out)

    def is_clean(self) -> bool:
        return not self.polluted_carriers()

    def canonical(self) -> str:
        """정규 직렬화 — 고정 벡터·다이제스트용."""
        tmp = ",".join(sorted(self.tmp_entries)) or "-"
        cache = (
            ",".join(f"{k}={v}" for k, v in sorted(self.cache_entries)) or "-"
        )
        timers = ",".join(self.timers) or "-"
        env_text = self.env_qa if self.env_qa is not None else "-"
        return (
            f"mode={self.singleton_mode};qa={env_text};"
            f"tmp={tmp};cache={cache};timers={timers}"
        )


BASELINE_STATE = StateView(
    singleton_mode=BASELINE_SINGLETON_MODE,
    env_qa=BASELINE_ENV_VALUE,
    tmp_entries=(),
    cache_entries=(),
    timers=(),
)


@dataclass(frozen=True)
class CheckRecord:
    """테스트 1회 실행 뒤 감독관이 보는 관측."""

    t: int
    test: str
    verdict: str  # "PASS" | "FAIL"
    draws: tuple[int, int] | None
    state: StateView
    teardown: str  # "clean" | "missing" | "not_applicable"


# ── 가상 테스트 하네스 ───────────────────────────────────────────────────────


class Harness:
    """가상 테스트 하네스 — 캐리어 4종·RNG·클리너를 실제로 쓰고 지운다.

    새 세션(하네스 인스턴스)은 베이스라인에서 시작한다. RNG 는 세션 시작 시
    고정 상수 시드로 초기화되고, 정상 규칙이면 테스트 본문 직전에 테스트별
    시드로 다시 심는다. 결함 스위치가 켜지면 정리(cleaner)나 재시드를 건너뛴다.
    """

    def __init__(self) -> None:
        self.singleton: dict[str, str] = {
            "cfg.mode": BASELINE_SINGLETON_MODE
        }
        self.env: dict[str, str] = {}
        self.tmp: set[str] = set()
        self.cache: dict[str, int] = {}
        self.timers: list[str] = []
        self.rng = SplitMix64(HARNESS_RNG_SEED)
        self.warm = False
        self.body_runs = 0
        self.teardowns = 0

    def state_view(self) -> StateView:
        return StateView(
            singleton_mode=self.singleton["cfg.mode"],
            env_qa=self.env.get("QA_MODE"),
            tmp_entries=tuple(sorted(self.tmp)),
            cache_entries=tuple(sorted(self.cache.items())),
            timers=tuple(self.timers),
        )

    def run_body(
        self,
        key: str,
        session_seed: int,
        faults: frozenset[str] = EMPTY_FAULTS,
    ) -> tuple[str, tuple[int, int] | None, int]:
        """테스트 본문 — (판정, RNG 난수 2개 또는 None, 본문 ms)."""
        self.body_runs += 1
        spec = SPEC_BY_KEY[key]
        body_ms = 10
        if "latency_pollution" in faults and self.warm:
            body_ms = 4
        if spec.role == "polluter":
            if spec.carrier == "singleton":
                self.singleton["cfg.mode"] = POLLUTED_SINGLETON_MODE
            elif spec.carrier == "env":
                self.env["QA_MODE"] = POLLUTED_ENV_VALUE
            elif spec.carrier == "tmp":
                self.tmp.add(TMP_ARTIFACT)
            elif spec.carrier == "cache":
                self.cache[CACHE_KEY] = CACHE_VALUE
                self.timers.append(TIMER_NAME)
            self.warm = True
            return "PASS", None, body_ms
        if spec.role == "victim":
            ok = self._victim_ok(spec.carrier)
            return ("PASS" if ok else "FAIL"), None, body_ms
        # RNG 소비 테스트 — 테스트별 시드로 다시 심지 않으면 직전 상태를 잇는다.
        if "rng_reseed_skip" not in faults:
            self.rng = SplitMix64(rng_seed_for(session_seed, key))
        draws = (
            self.rng.next_u64() % DRAW_MOD,
            self.rng.next_u64() % DRAW_MOD,
        )
        verdict = (
            "PASS" if draws == reference_draw(session_seed, key) else "FAIL"
        )
        return verdict, draws, body_ms

    def _victim_ok(self, carrier: str | None) -> bool:
        if carrier == "singleton":
            return self.singleton["cfg.mode"] == BASELINE_SINGLETON_MODE
        if carrier == "env":
            return "QA_MODE" not in self.env
        if carrier == "tmp":
            return not self.tmp
        if carrier == "cache":
            return not self.cache and not self.timers
        return True

    def run_teardown(
        self, key: str, faults: frozenset[str] = EMPTY_FAULTS
    ) -> str:
        """클리너(teardown) — 'clean' | 'missing' | 'not_applicable'."""
        spec = SPEC_BY_KEY[key]
        if spec.role != "polluter":
            return "not_applicable"
        if key == "A" and "teardown_omit_A" in faults:
            return "missing"
        self.teardowns += 1
        carrier = spec.carrier
        if carrier == "singleton" and "singleton_clean_skip" not in faults:
            self.singleton["cfg.mode"] = BASELINE_SINGLETON_MODE
        elif carrier == "env" and "env_clean_skip" not in faults:
            self.env.pop("QA_MODE", None)
        elif carrier == "tmp" and "tmp_clean_skip" not in faults:
            self.tmp.discard(TMP_ARTIFACT)
        elif carrier == "cache" and "cache_clean_skip" not in faults:
            self.cache.clear()
            self.timers.clear()
        return "clean"


# ── 진단기(쌍·prefix 역추적) ─────────────────────────────────────────────────


def diagnose_pair(
    probes: Sequence[tuple[str, str, str]],
) -> str | None:
    """쌍 행렬 결과에서 victim 의 polluter 를 찾는다(실패한 쌍의 앞 테스트)."""
    for first, _victim, verdict in probes:
        if verdict == "FAIL":
            return first
    return None


def diagnose_prefix(
    probes: Sequence[tuple[tuple[str, ...], str]],
    victim: str,
) -> tuple[str, ...]:
    """prefix 축소 결과에서 victim 을 실패하게 만드는 최소 선행 집합.

    victim 으로 끝나는 FAIL 시퀀스 가운데 가장 짧은 것의 마지막 원소(victim)
    를 뺀 집합을 최소 선행 집합으로 답한다.
    """
    failing = [
        seq
        for seq, verdict in probes
        if verdict == "FAIL" and seq[-1] == victim
    ]
    if not failing:
        return ()
    return tuple(min(failing, key=len)[:-1])


# ── 감독관 ───────────────────────────────────────────────────────────────────


class IsolationMonitor:
    """테스트 격리 감독관 — 7개 도메인 불변식을 감시한다.

    기준(독립 계산): 격리 실행이면 모든 테스트는 PASS, 정리 뒤 캐리어는
    베이스라인, 셔플 순서는 세션 시드의 기준 순열, 카나리아 진단은 polluter
    'A' · 최소 집합 {'A'}, 재시도는 같은 조건이라 계속 FAIL 이어야 한다.

    도메인별 점검이 통과한 관측이 나오면 그 도메인의 래치를 해소한다.
    """

    def __init__(self) -> None:
        self.fault_counts: dict[str, int] = {}
        self.fault_times: dict[str, int] = {}
        self.fault_log: list[tuple[int, str]] = []
        self.latched: dict[str, int] = {}
        self.latched_cleared_t: int | None = None
        #: 정리 누락으로 잔류가 cascade 로 묶인 캐리어(세션 리셋까지 유지).
        self.omitted_carriers: set[str] = set()
        self.checkpoints = 0
        self.observed_checks = 0
        self.observed_orders = 0
        self.observed_pair_decisions = 0
        self.observed_prefix_decisions = 0
        self.observed_retries = 0
        self.failed_verdicts = 0

    # ── 내부 ──
    def _flag(self, t: int, kind: str) -> None:
        self.fault_counts[kind] = self.fault_counts.get(kind, 0) + 1
        if kind not in self.fault_times:
            self.fault_times[kind] = t
        self.fault_log.append((t, kind))
        self.latched[kind] = t

    def _clear_domain(self, t: int, domain: str) -> None:
        before = len(self.latched)
        for kind in list(self.latched):
            if FAULT_DOMAINS[kind] == domain:
                del self.latched[kind]
        if before and not self.latched:
            self.latched_cleared_t = t

    def _finish(
        self, t: int, evaluated: set[str], reasons: list[str]
    ) -> None:
        """도메인별 점검 결과를 반영한다(위반은 래치, 통과는 해소)."""
        self.checkpoints += 1
        unique = list(dict.fromkeys(reasons))
        flagged_domains = {FAULT_DOMAINS[r] for r in unique}
        for kind in unique:
            self._flag(t, kind)
        for domain in sorted(evaluated):
            if domain in flagged_domains:
                continue
            self._clear_domain(t, domain)

    def active_domains(self) -> tuple[str, ...]:
        return tuple(sorted({FAULT_DOMAINS[k] for k in self.fault_counts}))

    # ── 셔플 순서 관측 ──
    def observe_order(
        self, t: int, order: Sequence[str], session_seed: int
    ) -> None:
        self.observed_orders += 1
        reasons: list[str] = []
        complete = len(order) == len(SUITE) and set(order) == set(SUITE)
        if not complete:
            reasons.append("shuffle_permutation_incomplete")
        elif tuple(order) != reference_order(session_seed):
            reasons.append("shuffle_order_mismatch")
        self._finish(t, {"SHUFFLE"}, reasons)

    # ── 테스트 점검 관측 ──
    def observe_check(
        self, t: int, rec: CheckRecord, session_seed: int
    ) -> None:
        self.observed_checks += 1
        reasons: list[str] = []
        polluted = rec.state.polluted_carriers()
        if not polluted:
            self.omitted_carriers.clear()
        if rec.teardown == "missing":
            reasons.append("teardown_missing")
            carrier = CARRIER_OF.get(rec.test)
            if carrier is not None:
                self.omitted_carriers.add(carrier)
        for carrier in polluted:
            if carrier in self.omitted_carriers:
                continue
            reasons.append(RESIDUE_REASON[carrier])
        if rec.verdict == "FAIL":
            self.failed_verdicts += 1
            if rec.test in RNG_TESTS:
                if rec.draws != reference_draw(session_seed, rec.test):
                    reasons.append("rng_seed_mismatch")
            else:
                carrier = CARRIER_OF.get(rec.test)
                cascade = (
                    carrier in polluted
                    or carrier in self.omitted_carriers
                )
                if not cascade:
                    reasons.append("order_dependent_verdict")
        evaluated = {"STATE", "ORDER"}
        if rec.test in CLEANER_TESTS:
            evaluated.add("TEARDOWN")
        if rec.test in RNG_TESTS:
            evaluated.add("RNG")
        self._finish(t, evaluated, reasons)

    # ── 진단기 관측 ──
    def observe_pair_decision(
        self, t: int, answer: str | None
    ) -> None:
        self.observed_pair_decisions += 1
        reasons: list[str] = []
        if answer is None:
            reasons.append("pair_polluter_missing")
        elif answer != CANARY_POLLUTER:
            reasons.append("pair_polluter_wrong")
        self._finish(t, {"TRACE"}, reasons)

    def _prefix_reasons(
        self, answer: Sequence[str]
    ) -> list[str]:
        ans = list(answer)
        if ans == list(CANARY_PREFIX):
            return []
        if set(CANARY_PREFIX) < set(ans):
            return ["prefix_not_minimal"]
        return ["prefix_backtrace_failed"]

    def observe_prefix_decision(
        self, t: int, answer: Sequence[str]
    ) -> None:
        self.observed_prefix_decisions += 1
        reasons = self._prefix_reasons(answer)
        self._finish(t, {"TRACE"}, reasons)

    def observe_trace_verify(
        self, t: int, pair_answer: str | None, prefix_answer: Sequence[str]
    ) -> None:
        """진단 재확인 — 같은 카나리아에 다시 답한 결과를 한 번에 점검."""
        self.observed_pair_decisions += 1
        self.observed_prefix_decisions += 1
        reasons: list[str] = []
        if pair_answer is None:
            reasons.append("pair_polluter_missing")
        elif pair_answer != CANARY_POLLUTER:
            reasons.append("pair_polluter_wrong")
        reasons += self._prefix_reasons(prefix_answer)
        self._finish(t, {"TRACE"}, reasons)

    # ── 재시도 관측 ──
    def observe_retry(
        self, t: int, attempt1: str, retry: str, verdict: str
    ) -> None:
        self.observed_retries += 1
        reasons: list[str] = []
        if attempt1 != "FAIL" or retry != "FAIL" or verdict != "persistent":
            reasons.append("retry_masked_failure")
        self._finish(t, {"RETRY"}, reasons)
