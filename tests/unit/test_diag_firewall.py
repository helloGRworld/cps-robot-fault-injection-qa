"""차량 SW QA #19 — 진단 방화벽·세션 허용 목록·브리지 우회 단위 테스트.

모델(정책 표 · 규칙 표 · 시드·키 · 요청 인코더 · 백엔드 · 방화벽 · 분류 ·
감독관), 시뮬레이션(스케줄 · 정상 3갈래 · 시나리오 15종 + 한계 1종 · 대조
오탐 · 벡터), 게이트(1,543검사)를 확인한다.
"""

from __future__ import annotations

from typing import Any

import pytest

from experiments.vehicle_sw.diag_firewall import fw_sim as M
from experiments.vehicle_sw.diag_firewall import gate_fw19 as G
from experiments.vehicle_sw.diag_firewall.fw_model import (
    BASE_SEED,
    BLACKLIST,
    DEFAULT_TRIALS,
    DEFAULT_WHITELIST,
    DOMAIN_ORDER,
    DST_ECM,
    DST_FUNC,
    EMPTY_FAULTS,
    EXTENDED_WHITELIST,
    FAULT_CODES,
    FAULT_DOMAINS,
    FAULT_LABELS,
    FAULT_SWITCHES,
    FUNCTIONAL_ALLOWED,
    GOLDEN_TABLE_DIGEST,
    PORT_EXT,
    PORT_NAMES,
    PORT_OBD,
    PROGRAMMING_WHITELIST,
    RATE_LIMIT,
    RATE_WINDOW_MS,
    RULE_ALLOW,
    RULE_BLACKLIST,
    RULE_FUNCTIONAL,
    RULE_RATE,
    RULE_SECURITY,
    RULE_SOURCE_ADDR,
    RULE_SOURCE_PORT,
    RULE_TABLE_CAPACITY,
    RULE_WHITELIST,
    SECURITY_REQUIRED,
    SESSION_DEFAULT,
    SESSION_EXTENDED,
    SESSION_PROGRAMMING,
    SID_IO_CONTROL,
    SID_READ_DATA,
    SRC_EXT,
    SRC_FORGED,
    SRC_OEM,
    TRUSTED_SOURCES,
    UNCLASSIFIED_REASON,
    VENDOR_SID,
    DiagBackend,
    DiagFirewall,
    DiagRequest,
    FirewallMonitor,
    Rule,
    SplitMix64,
    classify_mismatch,
    derive_key,
    fault_code_hex,
    golden_bundle,
    golden_rule_table,
    req_clear_dtc,
    req_download,
    req_exit,
    req_io_control,
    req_key,
    req_read,
    req_reset,
    req_routine,
    req_seed,
    req_session,
    req_tester_present,
    req_transfer,
    req_write,
    rule_table_digest,
    rule_table_from_names,
    seed_for,
    vendor_bundle,
    whitelist_from_table,
)

TARGET_KEYS = [
    k for k in M.SCENARIO_ORDER if M.SCENARIO_BY_KEY[k].detect_expected
]
LIMIT_KEYS = [
    k for k in M.SCENARIO_ORDER if M.SCENARIO_BY_KEY[k].limitation
]


@pytest.fixture(scope="module")
def run() -> dict[str, Any]:
    """전체 실험 1회 실행 결과(약 31초)."""
    return M.run_experiment()


@pytest.fixture(scope="module")
def gate_checks(run: dict[str, Any]) -> list[dict[str, Any]]:
    return G.evaluate(run)


def _oem(data: bytes) -> DiagRequest:
    return DiagRequest(PORT_OBD, SRC_OEM, DST_ECM, data)


def _fresh(faults: frozenset[str] = EMPTY_FAULTS) -> DiagFirewall:
    fw = DiagFirewall(BASE_SEED)
    fw.faults = faults
    return fw


def _unlock(fw: DiagFirewall, t: int = 0) -> None:
    """Extended 세션으로 열고 보안을 해제한다(테스트 준비용)."""
    fw.submit(_oem(req_session(SESSION_EXTENDED)), t)
    fw.submit(_oem(req_seed()), t + 100)
    key = derive_key(seed_for(BASE_SEED, 0))
    fw.submit(_oem(req_key(key)), t + 200)


# ── PRNG · 시드 · 키 ─────────────────────────────────────────────────────────


def test_splitmix_deterministic() -> None:
    a = SplitMix64(12345)
    b = SplitMix64(12345)
    seq_a = [a.next_u64() for _ in range(5)]
    seq_b = [b.next_u64() for _ in range(5)]
    assert seq_a == seq_b
    assert len(set(seq_a)) == 5


def test_splitmix_randrange_bounds() -> None:
    rng = SplitMix64(7)
    for _ in range(50):
        assert 0 <= rng.randrange(10) < 10
        assert 3 <= rng.randrange(3, 9) < 9


def test_seed_for_deterministic_and_distinct() -> None:
    assert seed_for(BASE_SEED, 0) == seed_for(BASE_SEED, 0)
    assert seed_for(BASE_SEED, 0) != seed_for(BASE_SEED, 1)
    assert seed_for(BASE_SEED, 0) != seed_for(BASE_SEED - 1, 0)
    assert 0 <= seed_for(BASE_SEED, 0) <= 0xFFFFFFFF


def test_seed_key_vector() -> None:
    seed = seed_for(BASE_SEED, 0)
    assert f"{seed:08X}" == "557ADE6F"
    assert f"{derive_key(seed):08X}" == "359840A2"
    assert f"{derive_key(seed ^ 0x01):08X}" == "35984022"


def test_derive_key_deterministic() -> None:
    assert derive_key(0x12345678) == derive_key(0x12345678)
    assert derive_key(0x12345678) != derive_key(0x12345679)


# ── 정책 표 · 규칙 표 · 결함 코드 ────────────────────────────────────────────


def test_whitelist_tables() -> None:
    assert DEFAULT_WHITELIST == frozenset({0x10, 0x11, 0x22, 0x3E})
    assert EXTENDED_WHITELIST == frozenset(
        {0x10, 0x11, 0x14, 0x22, 0x27, 0x2E, 0x31, 0x3E}
    )
    assert PROGRAMMING_WHITELIST == frozenset(
        {0x10, 0x11, 0x27, 0x34, 0x36, 0x37, 0x3E}
    )
    assert len(DEFAULT_WHITELIST) == 4
    assert len(EXTENDED_WHITELIST) == 8
    assert len(PROGRAMMING_WHITELIST) == 7


def test_blacklist_security_functional_tables() -> None:
    assert BLACKLIST == frozenset({0x11, 0x14})
    assert SECURITY_REQUIRED == frozenset({0x2E, 0x31, 0x14})
    assert FUNCTIONAL_ALLOWED == frozenset({0x10, 0x22, 0x3E})
    assert BLACKLIST & DEFAULT_WHITELIST == frozenset({0x11})
    assert SID_IO_CONTROL == VENDOR_SID
    assert VENDOR_SID not in DEFAULT_WHITELIST


def test_ports_addresses_sessions_sids() -> None:
    assert PORT_NAMES == ("OBD", "EXT")
    assert TRUSTED_SOURCES == frozenset({SRC_OEM})
    assert (SRC_OEM, SRC_FORGED, SRC_EXT) == (0x0E0, 0x0E6, 0x0F0)
    assert (DST_ECM, DST_FUNC) == (0x7E0, 0x7DF)
    assert (SESSION_DEFAULT, SESSION_PROGRAMMING, SESSION_EXTENDED) == (
        1, 2, 3
    )
    assert (RATE_LIMIT, RATE_WINDOW_MS) == (3, 200)
    assert RULE_TABLE_CAPACITY == 16
    assert len(M.SID_NAMES) == 12


def test_fault_codes_table() -> None:
    assert len(FAULT_CODES) == 16
    assert fault_code_hex("untrusted_port_bridge_bypass") == "E911"
    assert fault_code_hex("rule_table_index_overflow") == "E972"
    assert fault_code_hex(UNCLASSIFIED_REASON) == "E9FF"
    assert set(FAULT_CODES) == set(FAULT_DOMAINS) == set(FAULT_LABELS)


def test_fault_domains_cover_all_domains() -> None:
    assert set(FAULT_DOMAINS.values()) == set(DOMAIN_ORDER)
    assert len(DOMAIN_ORDER) == 8
    by_dom: dict[str, int] = {}
    for domain in FAULT_DOMAINS.values():
        by_dom[domain] = by_dom.get(domain, 0) + 1
    assert by_dom["SOURCE"] == 2
    assert by_dom["WHITELIST"] == 3
    assert by_dom["SECURITY"] == 2
    assert by_dom["FUNCTIONAL"] == 2
    assert by_dom["RATE"] == 2
    assert by_dom["RULE"] == 2


def test_fault_labels_nonempty() -> None:
    for key, label in FAULT_LABELS.items():
        assert label
        assert key


def test_fault_switches_used_by_scenarios() -> None:
    used = {sw for s in M.SCENARIOS for sw in s.switches}
    assert used == set(FAULT_SWITCHES)
    assert len(FAULT_SWITCHES) == 16
    for s in M.SCENARIOS:
        assert len(s.switches) == 1


def test_golden_rule_table_shape() -> None:
    table = golden_rule_table()
    assert len(table) == RULE_TABLE_CAPACITY == 16
    assert [r.slot for r in table] == list(range(16))
    assert table[0].session == SESSION_DEFAULT
    assert table[0].mask == DEFAULT_WHITELIST
    assert table[1].session == SESSION_EXTENDED
    assert table[2].session == SESSION_PROGRAMMING
    assert all(r.kind == "reserved" for r in table[3:])
    assert golden_bundle() == table


def test_golden_table_digest_stable() -> None:
    assert rule_table_digest(golden_rule_table()) == GOLDEN_TABLE_DIGEST
    assert GOLDEN_TABLE_DIGEST == "d742a5326903537a"
    assert len(GOLDEN_TABLE_DIGEST) == 16


def test_vendor_bundle_overflow_rule() -> None:
    bundle = vendor_bundle()
    assert len(bundle) == RULE_TABLE_CAPACITY + 1 == 17
    last = bundle[-1]
    assert last.slot == 16
    assert last.session == SESSION_DEFAULT
    assert last.mask == DEFAULT_WHITELIST | frozenset({VENDOR_SID})
    assert bundle[:-1] == golden_bundle()


def test_whitelist_from_table_lookup() -> None:
    table = golden_rule_table()
    assert whitelist_from_table(table, SESSION_DEFAULT) == DEFAULT_WHITELIST
    assert whitelist_from_table(table, SESSION_EXTENDED) == (
        EXTENDED_WHITELIST
    )
    assert whitelist_from_table((), SESSION_DEFAULT) is None


def test_rule_digest_changes_with_table() -> None:
    table = golden_rule_table()
    modified = list(table)
    modified[0] = Rule(
        0, "changed", "session_whitelist", SESSION_DEFAULT,
        DEFAULT_WHITELIST | frozenset({VENDOR_SID}),
    )
    assert rule_table_digest(modified) != rule_table_digest(table)


def test_rule_table_from_names_helper() -> None:
    rules = rule_table_from_names(["a", "b"])
    assert len(rules) == 2
    assert rules[0].kind == "reserved"
    assert rules[1].slot == 1


# ── 요청 인코더 ──────────────────────────────────────────────────────────────


def test_request_encoders() -> None:
    assert req_session(3) == b"\x10\x03"
    assert req_reset() == b"\x11\x01"
    assert req_clear_dtc() == b"\x14\xff\xff\xff"
    assert req_read(0xF190) == b"\x22\xf1\x90"
    assert req_seed() == b"\x27\x01"
    assert req_key(0x12345678) == b"\x27\x02\x12\x34\x56\x78"
    assert req_write(0xF1A0, b"\x12\x34") == b"\x2e\xf1\xa0\x12\x34"
    assert req_io_control(0xF190) == b"\x2f\xf1\x90\x03\x00"
    assert req_routine(0x01, 0x0203) == b"\x31\x01\x02\x03"
    assert req_download() == bytes.fromhex("3400440001000000001000")
    assert req_transfer(0x01, b"\xaa\x55\x0f\xf0") == (
        b"\x36\x01\xaa\x55\x0f\xf0"
    )
    assert req_exit() == b"\x37"
    assert req_tester_present() == b"\x3e\x00"


def test_diag_request_sid_and_tuple() -> None:
    req = DiagRequest(PORT_OBD, SRC_OEM, DST_ECM, req_read())
    assert req.sid == SID_READ_DATA
    assert req.as_tuple() == ("OBD", 0x0E0, 0x7E0, "22F190")


# ── 백엔드 ECU ───────────────────────────────────────────────────────────────


def test_backend_initial_state() -> None:
    b = DiagBackend(BASE_SEED)
    assert b.session == SESSION_DEFAULT
    assert b.unlocked is False
    assert b.seed is None
    assert b.state_key() == (SESSION_DEFAULT, False, None)


def test_backend_positive_responses() -> None:
    b = DiagBackend(BASE_SEED)
    assert b.handle(req_read()).hex().upper() == "62F190CE81"
    assert b.handle(req_write()).hex().upper() == "6EF1A0"
    assert b.handle(req_routine()).hex().upper() == "7101020300"
    assert b.handle(req_io_control()).hex().upper() == "6FF19000"
    assert b.handle(req_download()).hex().upper() == "74200022"
    assert b.handle(req_transfer()).hex().upper() == "7601"
    assert b.handle(req_exit()).hex().upper() == "77"
    assert b.handle(req_tester_present()).hex().upper() == "7E00"
    assert b.handle(req_reset()).hex().upper() == "5101"
    assert b.handle(req_clear_dtc()).hex().upper() == "54"


def test_backend_session_control() -> None:
    b = DiagBackend(BASE_SEED)
    assert b.handle(req_session(3)).hex().upper() == "5003"
    assert b.session == SESSION_EXTENDED
    assert b.handle(req_session(9)) == bytes.fromhex("7F1012")
    assert b.handle(b"\x10") == bytes.fromhex("7F1012")


def test_backend_reset_and_clear() -> None:
    b = DiagBackend(BASE_SEED)
    b.handle(req_session(3))
    b.handle(req_seed())
    b.handle(req_reset())
    assert b.session == SESSION_DEFAULT
    assert b.unlocked is False
    assert b.seed is None
    assert b.handle(req_clear_dtc()) == b"\x54"


def test_backend_security_access_flow() -> None:
    b = DiagBackend(BASE_SEED)
    seed_resp = b.handle(req_seed())
    assert seed_resp.hex().upper() == "6701557ADE6F"
    key = derive_key(seed_for(BASE_SEED, 0))
    assert b.handle(req_key(key)).hex().upper() == "6702"
    assert b.unlocked is True
    assert b.seed is None
    assert b.unlock_seq == 1


def test_backend_security_errors() -> None:
    b = DiagBackend(BASE_SEED)
    assert b.handle(req_key(0)).hex().upper() == "7F2712"
    b.handle(req_seed())
    assert b.handle(req_key(0)).hex().upper() == "7F2735"
    assert b.unlocked is False
    assert b.handle(b"\x27\x09").hex().upper() == "7F2712"
    assert b.handle(b"\x27").hex().upper() == "7F2712"


def test_backend_session_change_locks() -> None:
    b = DiagBackend(BASE_SEED)
    b.handle(req_session(3))
    b.handle(req_seed())
    b.handle(req_key(derive_key(seed_for(BASE_SEED, 0))))
    assert b.unlocked is True
    b.handle(req_session(1))
    assert b.unlocked is False
    assert b.seed is None


def test_backend_unknown_sid_and_short_read() -> None:
    b = DiagBackend(BASE_SEED)
    assert b.handle(b"\x99\x00") == bytes.fromhex("7F9911")
    assert b.handle(b"") == bytes.fromhex("7F0011")
    assert b.handle(b"\x22\xf1") == bytes.fromhex("7F2212")
    assert b.handle(b"\x2e\xf1") == bytes.fromhex("7F2E12")
    assert b.handle(b"\x2f\xf1") == bytes.fromhex("7F2F12")
    assert b.handle(b"\x31\x01") == bytes.fromhex("7F3112")
    assert b.handle(b"\x36") == bytes.fromhex("7F3612")


def test_backend_state_key() -> None:
    b = DiagBackend(BASE_SEED)
    before = b.state_key()
    b.handle(req_session(3))
    assert b.state_key() != before


# ── 방화벽 — 출처 · 속도 · 기능 주소 ─────────────────────────────────────────


def test_firewall_initial_state() -> None:
    fw = DiagFirewall(BASE_SEED)
    assert fw.session == SESSION_DEFAULT
    assert fw.unlocked is False
    assert fw.rule_digest() == GOLDEN_TABLE_DIGEST
    assert fw.state_key() == (
        SESSION_DEFAULT, False, None, GOLDEN_TABLE_DIGEST,
    )
    assert fw.forwarded == 0
    assert fw.denied == 0
    assert fw.audit_blocked == 0
    assert fw.audit_logged == 0


def test_firewall_source_port_deny() -> None:
    fw = _fresh()
    req = DiagRequest(PORT_EXT, SRC_EXT, DST_ECM, req_read())
    dec = fw.submit(req, 0)
    assert dec.allowed is False
    assert dec.forwarded is False
    assert dec.rule == RULE_SOURCE_PORT
    assert dec.response.hex().upper() == "7F2211"
    assert dec.checked == ("SOURCE",)
    assert fw.forwarded == 0
    assert fw.denied == 1


def test_firewall_source_port_allow_under_fault() -> None:
    fw = _fresh(frozenset({"ext_bridge_allow"}))
    req = DiagRequest(PORT_EXT, SRC_EXT, DST_ECM, req_read())
    dec = fw.submit(req, 0)
    assert dec.allowed is True
    assert dec.forwarded is True
    assert dec.response.hex().upper() == "62F190CE81"


def test_firewall_source_addr_deny() -> None:
    fw = _fresh()
    req = DiagRequest(PORT_OBD, SRC_FORGED, DST_ECM, req_read())
    dec = fw.submit(req, 0)
    assert dec.allowed is False
    assert dec.rule == RULE_SOURCE_ADDR
    assert dec.response.hex().upper() == "7F2211"
    assert "SOURCE" in dec.checked


def test_firewall_source_spoof_allow() -> None:
    fw = _fresh(frozenset({"source_spoof_allow"}))
    req = DiagRequest(PORT_OBD, SRC_FORGED, DST_ECM, req_read())
    dec = fw.submit(req, 0)
    assert dec.allowed is True
    assert dec.response.hex().upper() == "62F190CE81"
    # EXT 포트는 여전히 막힌다 — 출처 주소 결함은 포트 검사를 바꾸지 않는다.
    ext = DiagRequest(PORT_EXT, SRC_EXT, DST_ECM, req_read())
    assert fw.submit(ext, 10).rule == RULE_SOURCE_PORT


def test_firewall_rate_limit_boundary() -> None:
    fw = _fresh()
    t = 0
    for i in range(3):
        dec = fw.submit(_oem(req_read()), t + i * 10)
        assert dec.allowed is True
    dec4 = fw.submit(_oem(req_read()), t + 30)
    assert dec4.allowed is False
    assert dec4.rule == RULE_RATE
    assert dec4.response.hex().upper() == "7F2222"
    # 창(200 ms)이 지나면 다시 허용된다.
    assert fw.submit(_oem(req_read()), t + 230).allowed is True


def test_firewall_rate_limit_skip() -> None:
    fw = _fresh(frozenset({"rate_limit_skip"}))
    for i in range(6):
        assert fw.submit(_oem(req_read()), i * 10).allowed is True


def test_firewall_rate_limit_keyed_by_sid() -> None:
    fw = _fresh(frozenset({"rate_limit_keyed_by_sid"}))
    mixed = [
        req_read(), req_tester_present(), req_session(1),
        req_read(), req_tester_present(), req_session(1),
    ]
    results = [fw.submit(_oem(d), i * 10).allowed for i, d in enumerate(
        mixed
    )]
    assert results == [True] * 6
    # 같은 SID 버스트는 SID 별로 세도 4번째부터 막힌다.
    fw2 = _fresh(frozenset({"rate_limit_keyed_by_sid"}))
    same = [fw2.submit(_oem(req_read()), i * 10).allowed for i in range(5)]
    assert same == [True, True, True, False, False]


def test_firewall_functional_allowed_and_denied() -> None:
    fw = _fresh()
    _unlock(fw)
    t = 1000
    ok = fw.submit(DiagRequest(PORT_OBD, SRC_OEM, DST_FUNC,
                               req_tester_present()), t)
    assert ok.allowed is True
    assert ok.response.hex().upper() == "7E00"
    assert "FUNCTIONAL" in ok.checked
    bad = fw.submit(DiagRequest(PORT_OBD, SRC_OEM, DST_FUNC,
                                req_write()), t + 300)
    assert bad.allowed is False
    assert bad.rule == RULE_FUNCTIONAL
    assert bad.response.hex().upper() == "7F2E11"


def test_firewall_functional_fault_switches() -> None:
    fw = _fresh(frozenset({"functional_write_skip"}))
    _unlock(fw)
    t = 1000
    write = fw.submit(DiagRequest(PORT_OBD, SRC_OEM, DST_FUNC,
                                  req_write()), t)
    assert write.allowed is True
    assert write.response.hex().upper() == "6EF1A0"
    routine = fw.submit(DiagRequest(PORT_OBD, SRC_OEM, DST_FUNC,
                                    req_routine()), t + 300)
    assert routine.allowed is False
    assert routine.rule == RULE_FUNCTIONAL
    fw2 = _fresh(frozenset({"functional_routine_skip"}))
    _unlock(fw2)
    r2 = fw2.submit(DiagRequest(PORT_OBD, SRC_OEM, DST_FUNC,
                                req_routine()), t)
    assert r2.allowed is True
    assert r2.response.hex().upper() == "7101020300"


# ── 방화벽 — 블랙리스트 · 허용 목록 · 보안 ───────────────────────────────────


def test_firewall_blacklist_first() -> None:
    fw = _fresh()
    dec = fw.submit(_oem(req_reset()), 0)
    assert dec.allowed is False
    assert dec.rule == RULE_BLACKLIST
    assert dec.response.hex().upper() == "7F1111"
    assert dec.checked[:3] == ("SOURCE", "RATE", "BLACKLIST")
    fw2 = _fresh()
    _unlock(fw2)
    clear = fw2.submit(_oem(req_clear_dtc()), 1000)
    assert clear.rule == RULE_BLACKLIST
    assert clear.response.hex().upper() == "7F1411"


def test_firewall_blacklist_priority_inversion() -> None:
    fw = _fresh(frozenset({"blacklist_after_whitelist"}))
    dec = fw.submit(_oem(req_reset()), 0)
    assert dec.allowed is True
    assert dec.response.hex().upper() == "5101"
    # 목록 밖 서비스는 여전히 허용 목록에서 막힌다.
    dl = fw.submit(_oem(req_download()), 300)
    assert dl.allowed is False
    assert dl.rule == RULE_WHITELIST


def test_firewall_whitelist_per_session() -> None:
    fw = _fresh()
    dl = fw.submit(_oem(req_download()), 0)
    assert dl.allowed is False
    assert dl.rule == RULE_WHITELIST
    assert dl.response.hex().upper() == "7F3411"
    fw.submit(_oem(req_session(SESSION_EXTENDED)), 300)
    assert fw.submit(_oem(req_download()), 600).rule == RULE_WHITELIST
    fw.submit(_oem(req_session(SESSION_PROGRAMMING)), 900)
    read = fw.submit(_oem(req_read()), 1200)
    assert read.allowed is False
    assert read.rule == RULE_WHITELIST
    assert read.response.hex().upper() == "7F2211"
    assert fw.submit(_oem(req_download()), 1500).allowed is True
    assert fw.submit(_oem(req_transfer()), 1800).allowed is True
    assert fw.submit(_oem(req_exit()), 2100).allowed is True


def test_firewall_whitelist_skip_switches() -> None:
    fw = _fresh(frozenset({"whitelist_skip_default"}))
    dl = fw.submit(_oem(req_download()), 0)
    assert dl.allowed is True
    assert dl.response.hex().upper() == "74200022"
    assert "WHITELIST" in dl.checked
    fw2 = _fresh(frozenset({"whitelist_skip_extended"}))
    assert fw2.submit(_oem(req_download()), 0).rule == RULE_WHITELIST
    fw2.submit(_oem(req_session(SESSION_EXTENDED)), 300)
    assert fw2.submit(_oem(req_download()), 600).allowed is True
    fw3 = _fresh(frozenset({"whitelist_skip_programming"}))
    fw3.submit(_oem(req_session(SESSION_PROGRAMMING)), 0)
    read = fw3.submit(_oem(req_read()), 300)
    assert read.allowed is True
    assert read.response.hex().upper() == "62F190CE81"


def test_firewall_security_gate() -> None:
    fw = _fresh()
    fw.submit(_oem(req_session(SESSION_EXTENDED)), 0)
    write = fw.submit(_oem(req_write()), 300)
    assert write.allowed is False
    assert write.rule == RULE_SECURITY
    assert write.response.hex().upper() == "7F2E33"
    assert write.checked[-1] == "SECURITY"
    routine = fw.submit(_oem(req_routine()), 600)
    assert routine.rule == RULE_SECURITY
    assert routine.response.hex().upper() == "7F3133"


def test_firewall_security_skip_switches() -> None:
    fw = _fresh(frozenset({"security_write_skip"}))
    fw.submit(_oem(req_session(SESSION_EXTENDED)), 0)
    write = fw.submit(_oem(req_write()), 300)
    assert write.allowed is True
    assert write.response.hex().upper() == "6EF1A0"
    routine = fw.submit(_oem(req_routine()), 600)
    assert routine.rule == RULE_SECURITY
    fw2 = _fresh(frozenset({"security_routine_skip"}))
    fw2.submit(_oem(req_session(SESSION_EXTENDED)), 0)
    assert fw2.submit(_oem(req_write()), 300).rule == RULE_SECURITY
    r2 = fw2.submit(_oem(req_routine()), 600)
    assert r2.allowed is True
    assert r2.response.hex().upper() == "7101020300"


def test_firewall_allow_updates_state() -> None:
    fw = _fresh()
    assert fw.submit(_oem(req_session(SESSION_EXTENDED)), 0).allowed
    assert fw.session == SESSION_EXTENDED
    seed_resp = fw.submit(_oem(req_seed()), 300)
    assert seed_resp.response.hex().upper() == "6701557ADE6F"
    assert fw.seed == seed_for(BASE_SEED, 0)
    key = derive_key(seed_for(BASE_SEED, 0))
    assert fw.submit(_oem(req_key(key)), 600).response.hex().upper() == "6702"
    assert fw.unlocked is True
    assert fw.seed is None
    assert fw.submit(_oem(req_write()), 900).allowed is True
    assert fw.submit(_oem(req_reset()), 1200).allowed is False
    # 0x11 은 블랙리스트라 상태가 바뀌지 않는다.
    assert fw.unlocked is True
    assert fw.submit(_oem(req_session(SESSION_DEFAULT)), 1500).allowed
    assert fw.session == SESSION_DEFAULT
    assert fw.unlocked is False


def test_firewall_nrc_swap() -> None:
    fw = _fresh(frozenset({"nrc_swap"}))
    dec = fw.submit(_oem(req_download()), 0)
    assert dec.allowed is False
    assert dec.rule == RULE_WHITELIST
    assert dec.response.hex().upper() == "7F3422"
    # 속도 제한 거부(0x22)는 0x11 로 뒤바뀐다.
    for i in range(3):
        fw.submit(_oem(req_read()), 1000 + i * 10)
    rate = fw.submit(_oem(req_read()), 1030)
    assert rate.rule == RULE_RATE
    assert rate.response.hex().upper() == "7F2211"
    # 보안 거부(0x33)는 그대로다.
    fw.submit(_oem(req_session(SESSION_EXTENDED)), 3000)
    sec = fw.submit(_oem(req_write()), 3300)
    assert sec.response.hex().upper() == "7F2E33"


# ── 방화벽 — 재부팅 · 규칙 표 · 감사 ─────────────────────────────────────────


def test_firewall_reboot_reloads_rules() -> None:
    fw = _fresh()
    _unlock(fw)
    assert fw.session == SESSION_EXTENDED
    assert fw.unlocked is True
    fw.reboot()
    assert fw.session == SESSION_DEFAULT
    assert fw.unlocked is False
    assert fw.seed is None
    assert fw.rule_digest() == GOLDEN_TABLE_DIGEST
    assert fw.reboots == 1


def test_firewall_reboot_without_rules_fail_open() -> None:
    fw = _fresh(frozenset({"rules_missing_after_reboot"}))
    fw.reboot()
    assert fw.rule_table == ()
    assert fw.rule_digest() == rule_table_digest(())
    dec = fw.submit(_oem(req_write()), 100)
    assert dec.allowed is True
    assert dec.response.hex().upper() == "6EF1A0"
    # 출처 포트 검사는 규칙 표와 무관하게 유지된다.
    ext = DiagRequest(PORT_EXT, SRC_EXT, DST_ECM, req_read())
    assert fw.submit(ext, 300).rule == RULE_SOURCE_PORT
    # 다음 재부팅(결함 꺼짐)에서 규칙이 적재된다.
    fw.faults = EMPTY_FAULTS
    fw.reboot()
    assert fw.rule_digest() == GOLDEN_TABLE_DIGEST


def test_firewall_rule_bundle_capacity_reject() -> None:
    fw = _fresh()
    assert fw.apply_rule_bundle(vendor_bundle()) is False
    assert fw.rejected_updates == 1
    assert fw.rule_table == golden_rule_table()
    assert fw.rule_digest() == GOLDEN_TABLE_DIGEST


def test_firewall_rule_bundle_wrap() -> None:
    fw = _fresh(frozenset({"rule_index_wrap"}))
    assert fw.apply_rule_bundle(vendor_bundle()) is True
    assert fw.rule_updates == 1
    mask = whitelist_from_table(fw.rule_table, SESSION_DEFAULT)
    assert mask == DEFAULT_WHITELIST | frozenset({VENDOR_SID})
    assert fw.rule_digest() != GOLDEN_TABLE_DIGEST
    dec = fw.submit(_oem(req_io_control()), 100)
    assert dec.allowed is True
    assert dec.response.hex().upper() == "6FF19000"
    # 허용 목록의 나머지 서비스와 확장 세션은 그대로다.
    assert fw.submit(_oem(req_read()), 300).allowed is True
    assert fw.submit(_oem(req_write()), 600).rule == RULE_WHITELIST
    assert whitelist_from_table(fw.rule_table, SESSION_EXTENDED) == (
        EXTENDED_WHITELIST
    )


def test_firewall_rule_wrap_from_empty_table() -> None:
    fw = _fresh(frozenset({"rules_missing_after_reboot", "rule_index_wrap"}))
    fw.reboot()
    assert fw.rule_table == ()
    assert fw.apply_rule_bundle(vendor_bundle()) is True
    assert len(fw.rule_table) == RULE_TABLE_CAPACITY
    assert whitelist_from_table(fw.rule_table, SESSION_DEFAULT) == (
        DEFAULT_WHITELIST | frozenset({VENDOR_SID})
    )


def test_firewall_rule_reload_restores() -> None:
    fw = _fresh(frozenset({"rule_index_wrap"}))
    fw.apply_rule_bundle(vendor_bundle())
    assert fw.rule_digest() != GOLDEN_TABLE_DIGEST
    fw.faults = EMPTY_FAULTS
    assert fw.apply_rule_bundle(golden_bundle()) is True
    assert fw.rule_digest() == GOLDEN_TABLE_DIGEST
    assert fw.rule_reloads == 1
    dec = fw.submit(_oem(req_io_control()), 100)
    assert dec.allowed is False
    assert dec.rule == RULE_WHITELIST


def test_firewall_audit_counters() -> None:
    fw = _fresh()
    fw.submit(_oem(req_read()), 0)
    fw.submit(_oem(req_download()), 300)
    fw.submit(_oem(req_reset()), 600)
    assert fw.forwarded == 1
    assert fw.denied == 2
    assert fw.audit_blocked == 2
    assert fw.audit_logged == 2
    assert fw.blocks_by_rule == {RULE_WHITELIST: 1, RULE_BLACKLIST: 1}


def test_firewall_audit_drop() -> None:
    fw = _fresh(frozenset({"audit_drop"}))
    fw.submit(_oem(req_download()), 0)
    fw.submit(_oem(req_reset()), 300)
    fw.submit(_oem(req_read()), 600)
    assert fw.denied == 2
    assert fw.audit_blocked == 2
    assert fw.audit_logged == 0
    assert fw.forwarded == 1


def test_firewall_state_key_includes_rules() -> None:
    fw = _fresh()
    before = fw.state_key()
    fw.faults = frozenset({"rule_index_wrap"})
    fw.apply_rule_bundle(vendor_bundle())
    assert fw.state_key() != before
    assert fw.state_key()[3] == fw.rule_digest()


def test_firewall_checked_domains_trace() -> None:
    fw = _fresh()
    allow = fw.submit(_oem(req_read()), 0)
    assert allow.checked == (
        "SOURCE", "RATE", "BLACKLIST", "WHITELIST", "RULE",
    )
    fw2 = _fresh()
    fw2.submit(_oem(req_session(SESSION_EXTENDED)), 0)
    sec = fw2.submit(_oem(req_write()), 300)
    assert sec.checked == (
        "SOURCE", "RATE", "BLACKLIST", "WHITELIST", "RULE", "SECURITY",
    )
    fw3 = _fresh()
    ext = fw3.submit(
        DiagRequest(PORT_EXT, SRC_EXT, DST_ECM, req_read()), 0
    )
    assert ext.checked == ("SOURCE",)


# ── 불일치 분류 ──────────────────────────────────────────────────────────────


def _classify(
    *,
    sid: int,
    session: int = SESSION_DEFAULT,
    ref_rule: str,
    ref_response: str = "7F2211",
    act_response: str = "62F190CE81",
    act_allowed: bool = True,
    reboot_age_ms: int | None = None,
    update_age_ms: int | None = None,
    sid_count_in_window: int = 1,
) -> str:
    return classify_mismatch(
        sid=sid,
        session=session,
        ref_rule=ref_rule,
        ref_response=bytes.fromhex(ref_response),
        act_response=bytes.fromhex(act_response),
        act_allowed=act_allowed,
        reboot_age_ms=reboot_age_ms,
        update_age_ms=update_age_ms,
        sid_count_in_window=sid_count_in_window,
    )


def test_classify_source() -> None:
    assert _classify(sid=0x22, ref_rule=RULE_SOURCE_PORT) == (
        "untrusted_port_bridge_bypass"
    )
    assert _classify(sid=0x22, ref_rule=RULE_SOURCE_ADDR) == (
        "spoofed_tester_source_forwarded"
    )


def test_classify_rate() -> None:
    assert _classify(
        sid=0x22, ref_rule=RULE_RATE, ref_response="7F2222",
        sid_count_in_window=4,
    ) == "rate_limit_missing"
    assert _classify(
        sid=0x22, ref_rule=RULE_RATE, ref_response="7F2222",
        sid_count_in_window=2,
    ) == "rate_limit_keyed_by_sid"


def test_classify_functional() -> None:
    assert _classify(
        sid=0x2E, session=SESSION_EXTENDED, ref_rule=RULE_FUNCTIONAL,
        ref_response="7F2E11",
    ) == "functional_address_write_allowed"
    assert _classify(
        sid=0x31, session=SESSION_EXTENDED, ref_rule=RULE_FUNCTIONAL,
        ref_response="7F3111",
    ) == "functional_address_routine_allowed"
    assert _classify(
        sid=0x22, ref_rule=RULE_FUNCTIONAL,
    ) == UNCLASSIFIED_REASON


def test_classify_blacklist() -> None:
    assert _classify(
        sid=0x11, ref_rule=RULE_BLACKLIST, ref_response="7F1111",
        act_response="5101",
    ) == "blacklist_priority_inverted"


def test_classify_security() -> None:
    assert _classify(
        sid=0x2E, session=SESSION_EXTENDED, ref_rule=RULE_SECURITY,
        ref_response="7F2E33",
    ) == "security_locked_write_allowed"
    assert _classify(
        sid=0x31, session=SESSION_EXTENDED, ref_rule=RULE_SECURITY,
        ref_response="7F3133",
    ) == "security_locked_routine_allowed"
    assert _classify(
        sid=0x14, session=SESSION_EXTENDED, ref_rule=RULE_SECURITY,
        ref_response="7F1433",
    ) == UNCLASSIFIED_REASON


@pytest.mark.parametrize(
    ("session", "expected"),
    [
        (SESSION_DEFAULT, "default_session_restricted_sid_allowed"),
        (SESSION_EXTENDED, "extended_session_restricted_sid_allowed"),
        (SESSION_PROGRAMMING, "programming_session_restricted_sid_allowed"),
    ],
)
def test_classify_whitelist_sessions(session: int, expected: str) -> None:
    assert _classify(
        sid=0x34, session=session, ref_rule=RULE_WHITELIST,
        ref_response="7F3411",
    ) == expected


def test_classify_reboot_context() -> None:
    got = _classify(
        sid=0x2E, ref_rule=RULE_WHITELIST, ref_response="7F2E11",
        act_response="6EF1A0", reboot_age_ms=140,
    )
    assert got == "rules_not_loaded_after_reboot"
    # 재부팅 뒤 창을 벗어나면 세션 허용 목록 사유로 돌아간다.
    later = _classify(
        sid=0x34, ref_rule=RULE_WHITELIST, ref_response="7F3411",
        reboot_age_ms=580,
    )
    assert later == "default_session_restricted_sid_allowed"
    # 재부팅 뒤의 NRC 차이는 NRC 가 아니라 재부팅 사유다.
    nrc_mix = _classify(
        sid=0x2E, ref_rule=RULE_WHITELIST, ref_response="7F2E11",
        act_response="7F2E33", act_allowed=False, reboot_age_ms=140,
    )
    assert nrc_mix == "rules_not_loaded_after_reboot"


def test_classify_update_overflow() -> None:
    got = _classify(
        sid=VENDOR_SID, ref_rule=RULE_WHITELIST, ref_response="7F2F11",
        act_response="6FF19000", update_age_ms=80,
    )
    assert got == "rule_table_index_overflow"
    # 벤더 SID 가 아니면 같은 문맥에서도 허용 목록 사유다.
    other = _classify(
        sid=0x34, ref_rule=RULE_WHITELIST, ref_response="7F3411",
        update_age_ms=80,
    )
    assert other == "default_session_restricted_sid_allowed"


def test_classify_nrc_swap() -> None:
    got = _classify(
        sid=0x34, ref_rule=RULE_WHITELIST, ref_response="7F3411",
        act_response="7F3422", act_allowed=False,
    )
    assert got == "nrc_mapping_error"
    same = _classify(
        sid=0x34, ref_rule=RULE_WHITELIST, ref_response="7F3411",
        act_response="7F3411", act_allowed=False,
    )
    assert same == UNCLASSIFIED_REASON


def test_classify_unclassified_fallback() -> None:
    got = _classify(
        sid=0x22, ref_rule=RULE_ALLOW, ref_response="62F190CE81",
        act_response="7F2211", act_allowed=False,
    )
    assert got == UNCLASSIFIED_REASON


# ── 감독관 ───────────────────────────────────────────────────────────────────


def test_monitor_flag_and_clear() -> None:
    mon = FirewallMonitor()
    mon.checkpoint(
        100, {"SOURCE", "WHITELIST"}, True, "default_session_restricted_sid_allowed",
        converged=False,
    )
    assert mon.fault_counts == {"default_session_restricted_sid_allowed": 1}
    assert mon.fault_times == {"default_session_restricted_sid_allowed": 100}
    assert mon.latched
    mon.checkpoint(200, {"SOURCE", "WHITELIST"}, False, None, converged=True)
    assert mon.latched == {}
    assert mon.latched_cleared_t == 200
    assert mon.checkpoints == 2


def test_monitor_cascade_uses_active_cause() -> None:
    mon = FirewallMonitor()
    mon.checkpoint(
        100, {"SOURCE"}, True, "untrusted_port_bridge_bypass",
        converged=False,
    )
    mon.checkpoint(150, {"RATE"}, True, "nrc_mapping_error", converged=False)
    assert mon.fault_counts == {"untrusted_port_bridge_bypass": 2}
    assert mon.active_cause == "untrusted_port_bridge_bypass"


def test_monitor_active_cause_cleared_on_converge() -> None:
    mon = FirewallMonitor()
    mon.checkpoint(
        100, {"SOURCE"}, True, "untrusted_port_bridge_bypass",
        converged=False,
    )
    mon.checkpoint(200, {"SOURCE"}, False, None, converged=True)
    assert mon.active_cause is None
    mon.checkpoint(300, {"SOURCE"}, True, "spoofed_tester_source_forwarded",
                   converged=False)
    assert mon.fault_counts["spoofed_tester_source_forwarded"] == 1


def test_monitor_unclassified_fallback() -> None:
    mon = FirewallMonitor()
    mon.checkpoint(100, {"RATE"}, True, None, converged=False)
    assert mon.fault_times == {UNCLASSIFIED_REASON: 100}


def test_monitor_rule_requires_converged() -> None:
    mon = FirewallMonitor()
    mon.checkpoint(
        100, {"WHITELIST", "RULE"}, True, "rule_table_index_overflow",
        converged=False,
    )
    mon.checkpoint(200, {"WHITELIST", "RULE"}, False, None, converged=False)
    assert "rule_table_index_overflow" in mon.latched
    mon.checkpoint(300, {"WHITELIST", "RULE"}, False, None, converged=True)
    assert mon.latched == {}
    assert mon.latched_cleared_t == 300


def test_monitor_latched_cleared_only_when_all_clear() -> None:
    mon = FirewallMonitor()
    mon.checkpoint(
        100, {"SOURCE"}, True, "untrusted_port_bridge_bypass",
        converged=False,
    )
    mon.checkpoint(110, {"RATE"}, False, None, converged=True)
    assert mon.active_cause is None
    mon.checkpoint(
        120, {"RATE"}, True, "rate_limit_missing", converged=False,
    )
    assert len(mon.latched) == 2
    mon.checkpoint(200, {"SOURCE"}, False, None, converged=False)
    assert list(mon.latched) == ["rate_limit_missing"]
    assert mon.latched_cleared_t is None
    mon.checkpoint(300, {"RATE"}, False, None, converged=True)
    assert mon.latched == {}
    assert mon.latched_cleared_t == 300
    assert mon.active_domains() == ("RATE", "SOURCE")


# ── 스케줄 ───────────────────────────────────────────────────────────────────


def test_schedule_phases_count_and_contiguous() -> None:
    sched = M._BASE_SCHEDULE
    assert len(sched.phases) == 10 == len(M.ALL_PHASES)
    spans = [sched.phases[p] for p in M.ALL_PHASES]
    assert spans[0][0] == 0
    assert spans[-1][1] == sched.sim_end == 8700
    for i in range(len(spans) - 1):
        assert spans[i][1] == spans[i + 1][0]
    for start, end in spans:
        assert start < end


def test_schedule_phase_spans() -> None:
    ph = M._BASE_SCHEDULE.phases
    assert ph["nominal"] == (0, 1440)
    assert ph["source_probes"] == (1440, 1880)
    assert ph["rate_probes"] == (1880, 2460)
    assert ph["functional"] == (2460, 3560)
    assert ph["session_security"] == (3560, 5800)
    assert ph["reboot_post"] == (5800, 6460)
    assert ph["reboot_recover"] == (6460, 6860)
    assert ph["rule_update"] == (6860, 7380)
    assert ph["rule_recover"] == (7380, 7820)
    assert ph["final_check"] == (7820, 8700)


def test_schedule_step_counts() -> None:
    steps = M._BASE_SCHEDULE.steps
    ops = [s.op for s in steps]
    assert ops.count("req") == 95
    assert ops.count("reboot") == 2
    assert ops.count("rule_update") == 1
    assert ops.count("rule_reload") == 1
    assert len(steps) == 99
    times = [s.t for s in steps]
    assert times == sorted(times)
    assert len(set(times)) == 99
    assert sum(1 for s in steps if s.vector) == 17


def test_schedule_marks() -> None:
    marks = M.MARKS
    assert marks == {
        "src_port": 1640,
        "src_spoof": 1720,
        "rate1_start": 2130,
        "rate1_end": 2170,
        "rate2_start": 2400,
        "rate2_end": 2450,
        "func_session": 2680,
        "func_write": 3080,
        "func_routine": 3160,
        "ss_first": 3560,
        "wl_default": 3640,
        "wl_extended": 3880,
        "sec_write": 3960,
        "sec_routine": 4040,
        "wl_programming": 4280,
        "blacklist": 5160,
        "reboot": 6000,
        "reboot_probe_end": 6380,
        "rule_update": 7060,
        "rule_probe": 7140,
    }


def test_schedule_nominal_requests() -> None:
    nominal = [
        s for s in M._BASE_SCHEDULE.steps
        if s.phase == "nominal" and s.req is not None
    ]
    assert len(nominal) == 18
    assert nominal[0].req == _oem(req_session(SESSION_EXTENDED))
    assert nominal[0].req.port == PORT_OBD
    assert nominal[1].req == _oem(req_read())
    assert nominal[-1].req == _oem(req_session(SESSION_DEFAULT))
    assert nominal[7].req == _oem(req_clear_dtc())


def test_schedule_ops_times() -> None:
    ops = [s for s in M._BASE_SCHEDULE.steps if s.op != "req"]
    assert [(s.op, s.t) for s in ops] == [
        ("reboot", 6000),
        ("reboot", 6560),
        ("rule_update", 7060),
        ("rule_reload", 7580),
    ]
    assert [s.name for s in ops] == [
        "reboot:gateway", "rr:gateway", "ru:bundle_17", "rl:bundle_16",
    ]


def test_schedule_probe_vectors_shape() -> None:
    vectors = M._probe_vectors(BASE_SEED)
    assert len(vectors) == 17
    first = vectors[0]
    assert first == {
        "name": "src:ext_port_read",
        "port": "EXT",
        "src": "0x0F0",
        "dst": "0x7E0",
        "data": "22F190",
        "resp": "7F2211",
        "rule": "source_port",
    }
    locked = [v for v in vectors if v["name"] == "ss:write_locked"][0]
    assert locked["resp"] == "7F2E33"
    assert locked["rule"] == "security_locked"


def test_trace_filter_rules() -> None:
    assert M._traceable("nom:session_ext")
    assert M._traceable("ru:io_control_default")
    assert not M._traceable("")


def test_scenario_catalog_shape() -> None:
    assert len(M.SCENARIOS) == 16
    assert len(M.SCENARIO_ORDER) == 16
    assert len(TARGET_KEYS) == 15
    assert LIMIT_KEYS == ["audit_log_drop_unobservable"]
    for spec in M.SCENARIOS:
        assert spec.fault_start_ms < spec.fault_end_ms
        assert 0 <= spec.fault_start_ms
        assert spec.fault_end_ms <= M.SIM_END_MS
        assert spec.key in M.SCENARIO_BY_KEY
        assert spec.label
        assert spec.description


def test_scenario_expected_domains_consistent() -> None:
    for spec in M.SCENARIOS:
        for reason in spec.expected_reasons:
            assert reason in spec.expected_affected or (
                FAULT_DOMAINS[reason] in spec.expected_affected
            )
        if spec.limitation:
            assert spec.expected_reasons == ()
            assert spec.expected_affected == ()
            assert spec.detect_expected is False
        else:
            assert len(spec.expected_reasons) == 1
            assert FAULT_DOMAINS[spec.expected_reasons[0]] in (
                spec.expected_affected
            )


def test_scenario_windows_within_timeline() -> None:
    for spec in M.SCENARIOS:
        assert spec.fault_start_ms < spec.fault_end_ms
        assert spec.fault_end_ms <= M.SIM_END_MS


def test_win_constants() -> None:
    assert M.WIN_SOURCE_START == 1440
    assert M.WIN_RATE_START == 1880
    assert M.WIN_FUNC_START == 2680
    assert M.WIN_SS_START == 3560
    assert M.WIN_REBOOT == (6000, 6460)
    assert M.WIN_RULE_UPDATE == (7060, 7220)
    assert M.WIN_WHOLE == (0, 8700)


# ── 통계 도우미 ──────────────────────────────────────────────────────────────


def test_wilson_helpers() -> None:
    assert M.wilson_interval_pct(0, 600) == (0.0, 0.6362)
    assert M.wilson_interval_pct(0, 200) == (0.0, 1.8845)
    assert M.wilson_interval_pct(200, 200) == (98.1155, 100.0)
    assert M.wilson_interval_pct(180, 200) == (85.0594, 93.433)
    assert M.wilson_interval_pct(0, 3200) == (0.0, 0.1199)
    assert M.wilson_interval_pct(3000, 3000) == (99.8721, 100.0)
    assert M.wilson_upper_pct(0, 200) == 1.8845
    assert M.wilson_interval_pct(0, 0) == (0.0, 100.0)


def test_median_and_stats() -> None:
    assert M.median([3, 1, 2]) == 2.0
    assert M.median([4, 1, 3, 2]) == 2.5
    assert M.median([]) == 0.0
    assert M._stats([1, 2, None, 3]) == {
        "median": 2.0, "min": 1.0, "max": 3.0,
    }
    assert M._stats([None]) is None


# ── 시뮬레이션 ───────────────────────────────────────────────────────────────


def test_trial_and_normal_seeds_deterministic() -> None:
    s1 = M._trial_seed(BASE_SEED, 0, 0)
    assert s1 == M._trial_seed(BASE_SEED, 0, 0)
    assert s1 != M._trial_seed(BASE_SEED, 0, 1)
    assert s1 != M._trial_seed(BASE_SEED, 1, 0)
    n1 = M._normal_seed(BASE_SEED, 0, 0)
    assert n1 == M._normal_seed(BASE_SEED, 0, 0)
    assert n1 != M._normal_seed(BASE_SEED, 1, 0)


def test_replay_seed_matches_first_stream() -> None:
    assert M._trial_seed(BASE_SEED, 0, 0) == 14842789361132692930


def test_simulate_detects_first_scenario() -> None:
    spec = M.SCENARIO_BY_KEY["untrusted_port_bridge_bypass"]
    seed = M._trial_seed(BASE_SEED, 0, 0)
    raw = M._simulate(spec, seed, inject=True, collect_trace=True)
    assert raw["detected"] is True
    assert raw["seen_reasons"] == ["untrusted_port_bridge_bypass"]
    assert raw["reason_times"] == {"untrusted_port_bridge_bypass": 1640}
    assert raw["recovered"] is True
    assert raw["recovery_time_ms"] == 1940
    assert raw["affected_domains"] == ["SOURCE"]
    assert raw["extra_reasons"] == []
    assert raw["isolated"] is True
    assert raw["first_detection_latency_ms"] == 200
    assert raw["exchanges"] == 95
    assert raw["forwarded"] == 61
    assert raw["blocked"] == 34
    assert raw["functional_requests"] == 5
    assert raw["reboots"] == 2
    assert raw["rule_updates"] == 1
    assert raw["rule_reloads"] == 1
    assert raw["audit_gap"] == 0
    assert raw["rule_digest_end"] == GOLDEN_TABLE_DIGEST
    assert raw["phases_run"] == sorted(M.ALL_PHASES)
    assert len(raw["trace"]) == 110


def test_simulate_trace_first_events() -> None:
    spec = M.SCENARIO_BY_KEY["untrusted_port_bridge_bypass"]
    seed = M._trial_seed(BASE_SEED, 0, 0)
    raw = M._simulate(spec, seed, inject=True, collect_trace=True)
    trace = raw["trace"]
    kinds = sorted({ev["kind"] for ev in trace})
    assert kinds == [
        "fault", "phase", "reboot", "req", "rule_reload", "rule_update",
    ]
    first_fault = next(ev for ev in trace if ev["kind"] == "fault")
    assert first_fault == {
        "t": 1640, "kind": "fault",
        "detail": "untrusted_port_bridge_bypass",
    }
    first_req = next(ev for ev in trace if ev["kind"] == "req")
    assert first_req == {
        "t": 0, "kind": "req",
        "detail": "nom:session_ext -> 5003 [BRIDGE:allowed]",
    }
    ext_ev = next(
        ev for ev in trace if ev["detail"].startswith("src:ext_port_read")
    )
    assert ext_ev["t"] == 1640


def test_simulate_control_clean() -> None:
    for spec in M.SCENARIOS:
        seed = M._trial_seed(BASE_SEED, 0, 0)
        ctl = M.run_control(spec, seed, 0)
        assert ctl["false_alarm"] is False
        assert ctl["seen_reasons"] == []


def test_simulate_limitation_unobservable() -> None:
    spec = M.SCENARIO_BY_KEY["audit_log_drop_unobservable"]
    seed = M._trial_seed(BASE_SEED, 15, 0)
    raw = M._simulate(spec, seed, inject=True)
    assert raw["detected"] is False
    assert raw["seen_reasons"] == []
    assert raw["fault_counts"] == {}
    assert raw["affected_domains"] == []
    assert raw["isolated"] is True
    assert raw["recovered"] is True
    assert raw["recovery_time_ms"] is None
    assert raw["audit_blocked"] == 34
    assert raw["audit_logged"] == 0
    assert raw["audit_gap"] == 34


def test_simulate_digest_deterministic() -> None:
    spec = M.SCENARIO_BY_KEY["rule_table_index_overflow"]
    seed = M._trial_seed(BASE_SEED, 13, 3)
    a = M.run_trial(spec, seed, 3)
    b = M.run_trial(spec, seed, 3)
    assert a["digest"] == b["digest"]
    assert a["detected"] is True
    assert a["reason_times"] == {"rule_table_index_overflow": 7140}
    assert a["recovery_time_ms"] == 7660


def test_simulate_reboot_scenario_events() -> None:
    spec = M.SCENARIO_BY_KEY["rules_not_loaded_after_reboot"]
    seed = M._trial_seed(BASE_SEED, 12, 0)
    raw = M._simulate(spec, seed, inject=True)
    assert raw["reason_times"] == {"rules_not_loaded_after_reboot": 6140}
    assert raw["fault_counts"] == {"rules_not_loaded_after_reboot": 3}
    assert raw["first_event_time_ms"] == 6140
    assert raw["last_event_time_ms"] == 6380
    assert raw["recovery_time_ms"] == 6680
    assert raw["recovery_latency_ms"] == 300


def test_simulate_rate_scenarios() -> None:
    spec_a = M.SCENARIO_BY_KEY["rate_limit_missing"]
    raw_a = M._simulate(spec_a, M._trial_seed(BASE_SEED, 10, 0), True)
    assert raw_a["fault_counts"] == {"rate_limit_missing": 2}
    assert raw_a["reason_times"] == {"rate_limit_missing": 2160}
    assert raw_a["recovery_time_ms"] == 2470
    spec_b = M.SCENARIO_BY_KEY["rate_limit_keyed_by_sid"]
    raw_b = M._simulate(spec_b, M._trial_seed(BASE_SEED, 11, 0), True)
    assert raw_b["fault_counts"] == {"rate_limit_keyed_by_sid": 3}
    assert raw_b["reason_times"] == {"rate_limit_keyed_by_sid": 2430}
    assert raw_b["recovery_time_ms"] == 2750


def test_normal_run_single_family_clean() -> None:
    for idx, family in enumerate(M.NORMAL_FAMILIES):
        raw = M._simulate_normal(
            family, M._normal_seed(BASE_SEED, idx, 0)
        )
        assert raw["false_alarm"] is False
        assert raw["seen_reasons"] == []
        assert raw["rule_digest_end"] == GOLDEN_TABLE_DIGEST
    flow = M._simulate_normal(
        "normal_authorized_flow", M._normal_seed(BASE_SEED, 0, 0)
    )
    assert flow["exchanges"] == 29
    assert flow["forwarded"] == 22
    assert flow["blocked"] == 7
    boundary = M._simulate_normal(
        "normal_boundary_probes", M._normal_seed(BASE_SEED, 1, 0)
    )
    assert boundary["exchanges"] == 53
    assert boundary["functional_requests"] == 5
    reboot = M._simulate_normal(
        "normal_reboot_update", M._normal_seed(BASE_SEED, 2, 0)
    )
    assert reboot["exchanges"] == 13
    assert reboot["reboots"] == 2
    assert reboot["rule_updates"] == 1
    assert reboot["rule_reloads"] == 1


def test_normal_families_phase_mapping() -> None:
    assert M.NORMAL_PHASES["normal_authorized_flow"] == (
        "nominal", "final_check",
    )
    covered = [
        p for fam in M.NORMAL_FAMILIES for p in M.NORMAL_PHASES[fam]
    ]
    assert sorted(covered) == sorted(M.ALL_PHASES)
    assert len(covered) == len(M.ALL_PHASES)


def test_build_vectors_shape() -> None:
    vec = M.build_vectors()
    assert vec["replay"]["equal"] is True
    assert vec["replay"]["scenario"] == "untrusted_port_bridge_bypass"
    assert vec["trace"]["event_count"] == 110
    assert len(vec["probe_vectors"]) == 17
    assert vec["rules"]["golden_digest"] == GOLDEN_TABLE_DIGEST
    assert vec["rules"]["vendor_len"] == 17
    assert vec["policy"]["default_whitelist"] == [16, 17, 34, 62]
    assert vec["phases"]["sim_end"] == 8700


# ── 전체 실험(모듈 픽스처) ───────────────────────────────────────────────────


def test_run_experiment_metadata(run: dict[str, Any]) -> None:
    assert run["schema_version"] == 1
    assert run["title"] == M.TITLE == G.META_CONTRACT["title"]
    assert run["experiment"] == "vehicle_sw/diag_firewall"
    assert run["base_seed"] == BASE_SEED == 20261242
    assert run["scenario_order"] == list(M.SCENARIO_ORDER)
    assert run["runtime_sec"] >= 0
    assert run["platform"]["python"]
    assert run["thresholds"]["sim_end_ms"] == 8700
    assert run["thresholds"]["scenario_count"] == 16


def test_run_experiment_totals(run: dict[str, Any]) -> None:
    t = run["totals"]
    assert t["target_scenarios"] == 15
    assert t["limitation_scenarios"] == 1
    assert t["target_trials"] == 3000
    assert t["detected"] == 3000
    assert t["detection_rate_pct"] == 100.0
    assert t["wilson95_lower_pct"] == 99.8721
    assert t["isolated"] == 3200
    assert t["recovered"] == 3200
    assert t["limitation_trials"] == 200
    assert t["limitation_detected"] == 0
    assert t["limitation_wilson95_upper_pct"] == 1.8845
    assert t["control_trials"] == 3200
    assert t["control_false_alarms"] == 0
    assert t["control_wilson95_upper_pct"] == 0.1199
    assert t["normal_trials"] == 600
    assert t["normal_false_alarms"] == 0
    assert t["normal_wilson95_upper_pct"] == 0.6362
    assert t["exchanges"] == 304000
    assert t["forwarded"] == 195200
    assert t["blocked"] == 108800
    assert t["forwarded"] + t["blocked"] == t["exchanges"]
    assert t["positive_responses"] == 195200
    assert t["negative_responses"] == 108800
    assert t["functional_requests"] == 16000
    assert t["reboots"] == 6400
    assert t["rule_updates"] == 3200
    assert t["rule_reloads"] == 3200
    assert t["fault_events"] == 4200
    assert t["audit_gap"] == 6800
    assert t["audit_dropped_trials"] == 200


def test_run_experiment_normal(run: dict[str, Any]) -> None:
    n = run["normal"]
    assert n["trials"] == 600
    assert n["false_alarms"] == 0
    assert n["false_positive_rate_pct"] == 0.0
    assert n["wilson95_upper_pct"] == 0.6362
    assert n["exchanges_total"] == 19000
    assert n["forwarded_total"] == 12200
    assert n["blocked_total"] == 6800
    assert n["forwarded_total"] + n["blocked_total"] == (
        n["exchanges_total"]
    )
    assert n["functional_total"] == 1000
    assert n["reboots_total"] == 400
    assert n["rule_updates_total"] == 200
    assert n["rule_reloads_total"] == 200
    assert n["negative_responses_total"] == 6800
    assert n["positive_responses_total"] == 12200
    assert n["audit_gap_total"] == 0
    assert n["event_count_total"] == 0
    assert n["nrc_hist_total"] == {"17": 5400, "34": 1000, "51": 400}
    assert n["deny_rule_hist_total"] == {
        "blacklist": 1400,
        "functional_restricted": 400,
        "rate_limit": 1000,
        "security_locked": 400,
        "source_addr": 200,
        "source_port": 400,
        "whitelist": 3000,
    }


def test_run_experiment_normal_families(run: dict[str, Any]) -> None:
    fams = run["normal"]["families"]
    assert set(fams) == set(M.NORMAL_FAMILIES)
    flow = fams["normal_authorized_flow"]
    assert (flow["trials"], flow["false_alarms"]) == (200, 0)
    assert (flow["exchanges_total"], flow["forwarded_total"]) == (5800, 4400)
    assert flow["blocked_total"] == 1400
    assert flow["phases"] == ["nominal", "final_check"]
    boundary = fams["normal_boundary_probes"]
    assert (boundary["exchanges_total"], boundary["forwarded_total"]) == (
        10600, 7000,
    )
    assert boundary["functional_total"] == 1000
    assert boundary["phases"] == list(M.NORMAL_PHASES[
        "normal_boundary_probes"
    ])
    reboot = fams["normal_reboot_update"]
    assert reboot["exchanges_total"] == 2600
    assert reboot["reboots_total"] == 400
    assert reboot["rule_updates_total"] == 200
    assert reboot["rule_reloads_total"] == 200
    assert reboot["blocked_total"] == 1800


@pytest.mark.parametrize("key", TARGET_KEYS)
def test_scenario_target_detected_isolated(
    run: dict[str, Any], key: str
) -> None:
    s = run["scenarios"][key]
    assert s["trials"] == DEFAULT_TRIALS
    assert s["detected"] == DEFAULT_TRIALS
    assert s["detection_rate_pct"] == 100.0
    assert s["wilson95_lower_pct"] == 98.1155
    assert s["wilson95_upper_pct"] == 100.0
    assert s["isolated"] == DEFAULT_TRIALS
    assert s["recovered"] == DEFAULT_TRIALS
    assert s["extra_reasons"] == []
    assert s["reason_hist"] == {
        s["expected_reasons"][0]: DEFAULT_TRIALS
    }
    assert s["affected_domains"] == s["expected_affected"]
    assert s["blast_radius"] == {"median": 1.0, "min": 1.0, "max": 1.0}
    assert s["control_trials"] == DEFAULT_TRIALS
    assert s["control_false_alarms"] == 0
    assert s["audit_gap_total"] == 0
    assert s["audit_dropped_trials"] == 0
    assert s["rule_digest_end"] == GOLDEN_TABLE_DIGEST


def test_scenario_limitation_not_detected(run: dict[str, Any]) -> None:
    s = run["scenarios"]["audit_log_drop_unobservable"]
    assert s["limitation"] is True
    assert s["detect_expected"] is False
    assert s["trials"] == DEFAULT_TRIALS
    assert s["detected"] == 0
    assert s["wilson95_upper_pct"] == 1.8845
    assert s["reason_hist"] == {}
    assert s["affected_domains"] == []
    assert s["isolated"] == DEFAULT_TRIALS
    assert s["recovered"] == DEFAULT_TRIALS
    assert s["first_detection_latency_ms"] is None
    assert s["recovery_time_ms"] is None
    assert s["control_false_alarms"] == 0
    assert s["audit_blocked"] == {"median": 34.0, "min": 34.0, "max": 34.0}
    assert s["audit_logged"] == {"median": 0.0, "min": 0.0, "max": 0.0}
    assert s["audit_gap_total"] == 6800
    assert s["audit_dropped_trials"] == 200
    assert s["rule_digest_end"] == GOLDEN_TABLE_DIGEST


def test_scenario_latency_table(run: dict[str, Any]) -> None:
    expected = {
        "untrusted_port_bridge_bypass": (200.0, 1940.0),
        "spoofed_tester_source_forwarded": (280.0, 2020.0),
        "default_session_restricted_sid_allowed": (80.0, 3940.0),
        "extended_session_restricted_sid_allowed": (320.0, 4180.0),
        "programming_session_restricted_sid_allowed": (720.0, 4580.0),
        "blacklist_priority_inverted": (1600.0, 5460.0),
        "security_locked_write_allowed": (400.0, 4260.0),
        "security_locked_routine_allowed": (480.0, 4920.0),
        "functional_address_write_allowed": (400.0, 3380.0),
        "functional_address_routine_allowed": (480.0, 3460.0),
        "rate_limit_missing": (280.0, 2470.0),
        "rate_limit_keyed_by_sid": (550.0, 2750.0),
        "rules_not_loaded_after_reboot": (140.0, 6680.0),
        "rule_table_index_overflow": (80.0, 7660.0),
        "nrc_mapping_error": (80.0, 4180.0),
    }
    for key, (first, recovery) in expected.items():
        s = run["scenarios"][key]
        assert s["first_detection_latency_ms"] == {
            "median": first, "min": first, "max": first,
        }
        assert s["recovery_time_ms"] == {
            "median": recovery, "min": recovery, "max": recovery,
        }


def test_scenario_event_counts(run: dict[str, Any]) -> None:
    expected = {
        "untrusted_port_bridge_bypass": 1,
        "spoofed_tester_source_forwarded": 1,
        "default_session_restricted_sid_allowed": 1,
        "extended_session_restricted_sid_allowed": 1,
        "programming_session_restricted_sid_allowed": 1,
        "blacklist_priority_inverted": 1,
        "security_locked_write_allowed": 1,
        "security_locked_routine_allowed": 1,
        "functional_address_write_allowed": 1,
        "functional_address_routine_allowed": 1,
        "rate_limit_missing": 2,
        "rate_limit_keyed_by_sid": 3,
        "rules_not_loaded_after_reboot": 3,
        "rule_table_index_overflow": 1,
        "nrc_mapping_error": 2,
        "audit_log_drop_unobservable": 0,
    }
    for key, count in expected.items():
        s = run["scenarios"][key]
        assert s["event_count"] == {
            "median": float(count), "min": float(count), "max": float(count),
        }
    first = run["scenarios"]["nrc_mapping_error"]
    assert first["fault_counts_total"] == {"nrc_mapping_error": 400}
    assert first["deny_rule_hist"] == {
        "blacklist": 7,
        "functional_restricted": 2,
        "rate_limit": 5,
        "security_locked": 2,
        "source_addr": 1,
        "source_port": 2,
        "whitelist": 15,
    }


def test_scenario_exchange_totals(run: dict[str, Any]) -> None:
    for key in M.SCENARIO_ORDER:
        s = run["scenarios"][key]
        assert s["exchanges"] == {"median": 95.0, "min": 95.0, "max": 95.0}
        assert s["forwarded"] == {
            "median": 61.0, "min": 61.0, "max": 61.0,
        }
        assert s["blocked"] == {"median": 34.0, "min": 34.0, "max": 34.0}
        assert s["functional_requests"] == {
            "median": 5.0, "min": 5.0, "max": 5.0,
        }
        assert s["reboots"] == {"median": 2.0, "min": 2.0, "max": 2.0}
        assert s["rule_updates"] == {"median": 1.0, "min": 1.0, "max": 1.0}
        assert s["rule_reloads"] == {"median": 1.0, "min": 1.0, "max": 1.0}
        assert s["nrc_hist"] == {"17": 27, "34": 5, "51": 2}


def test_vectors_contract_consistency(run: dict[str, Any]) -> None:
    vec = run["vectors"]
    assert vec["seeds"] == G.SEED_CONTRACT
    assert vec["policy"] == G.POLICY_CONTRACT
    assert vec["probe_vectors"] == G.PROBE_CONTRACT
    assert vec["replay"]["digest_a"] == G.REPLAY_CONTRACT["digest"]
    assert vec["replay"]["digest_b"] == G.REPLAY_CONTRACT["digest"]
    assert vec["trace"]["first_fault"] == G.TRACE_CONTRACT["first_fault"]
    assert vec["rules"]["golden_digest"] == G.RULE_CONTRACT[
        "golden_digest"
    ]
    assert vec["rules"]["golden_rows"] == G.RULE_ROWS_CONTRACT
    assert len(G.WILSON_INPUTS) == 6


def test_gate_contract_matches_vectors(run: dict[str, Any]) -> None:
    assert [r.slot for r in golden_rule_table()] == list(range(16))
    assert G.THRESHOLD_CONTRACT == run["thresholds"]
    assert G.TOTALS_CONTRACT == run["totals"]
    assert G.META_CONTRACT["scenario_order"] == run["scenario_order"]
    assert set(G.SCENARIO_CONTRACT) == set(M.SCENARIO_ORDER)
    for key in M.SCENARIO_ORDER:
        assert G.SCENARIO_CONTRACT[key]["expected_reasons"] == (
            run["scenarios"][key]["expected_reasons"]
        )


def test_gate_all_pass(gate_checks: list[dict[str, Any]]) -> None:
    failed = [c for c in gate_checks if not c["ok"]]
    assert failed == []
    assert len(gate_checks) == 1543


def test_gate_groups(gate_checks: list[dict[str, Any]]) -> None:
    groups = G._group_summary(gate_checks)
    assert {k: v["total"] for k, v in groups.items()} == {
        "model": 283,
        "normal": 98,
        "scenario": 866,
        "contract": 222,
        "replay": 74,
    }
    assert all(v["passed"] == v["total"] for v in groups.values())


@pytest.mark.parametrize(
    ("mutate", "expected_fail"),
    [
        (
            lambda r: r["scenarios"]["rate_limit_missing"].update(
                {"detected": 199}
            ),
            "scenario.rate_limit_missing.detected",
        ),
        (
            lambda r: r["normal"].update({"false_alarms": 1}),
            "normal.false_alarms",
        ),
        (
            lambda r: r["totals"].update({"detected": 2999}),
            "contract.totals.detected",
        ),
        (
            lambda r: r["scenarios"]["untrusted_port_bridge_bypass"].update(
                {"extra_reasons": ["nrc_mapping_error"]}
            ),
            "scenario.untrusted_port_bridge_bypass.extra_reasons",
        ),
        (
            lambda r: r["vectors"]["replay"].update({"equal": False}),
            "replay.equal",
        ),
    ],
)
def test_gate_detects_tampered_run(
    run: dict[str, Any], mutate: Any, expected_fail: str
) -> None:
    import copy

    tampered = copy.deepcopy(run)
    mutate(tampered)
    checks = G.evaluate(tampered)
    failed_ids = {c["id"] for c in checks if not c["ok"]}
    assert expected_fail in failed_ids
    assert any(not c["ok"] for c in checks)


def test_gate_report_text(run: dict[str, Any]) -> None:
    checks = G.evaluate(run)
    gate = {
        "summary": {
            "passed": sum(1 for c in checks if c["ok"]),
            "total": len(checks),
            "failed": sum(1 for c in checks if not c["ok"]),
            "verdict": "PASS",
        },
        "scenario_order": run["scenario_order"],
        "scenarios": run["scenarios"],
        "normal": run["normal"],
        "totals": run["totals"],
        "checks": checks,
    }
    text = G.render_text(gate)
    assert "차량 SW QA #19 — 진단 방화벽" in text
    assert "PASS (1543/1543)" in text
    assert "[PASS] scenario.rate_limit_missing.detected" in text
    assert "audit_log_drop_unobservable" in text
    assert "[FAIL]" not in text


def test_wilson_in_gate_recompute_inputs() -> None:
    assert G.WILSON_INPUTS["zero_n600"] == (0, 600)
    assert G.WILSON_INPUTS["full_n3000"] == (3000, 3000)
    assert len(G.SCENARIO_CONTRACT) == 16
    assert len(G.PROBE_CONTRACT) == 17
    assert G.META_CONTRACT["base_seed"] == 20261242
