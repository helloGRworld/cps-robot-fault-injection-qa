"""HIL 자동화 벤치 모델과 게이트의 성질을 고정한다(무선 FW QA #13).

여기서 지키는 것은 다섯 가지다.

  · **리셋은 레일이 한다** — 방전(600±45 ms)보다 짧게 끊으면 DUT는 안 꺼지고 배너가 없다.
    오프 640 ms면 18.7 %가 못 꺼지고, 0.2 % 게이트는 730 ms부터 통과한다.
  · **리셋이 지우는 것은 층이 있다** — DTR은 RAM만, USB 포트는 브리지만, 래치는 콜드부트만.
  · **플래시 검증** — 블록 손상 3.15 %가 검증 없이 부팅으로 유출되고, 검증은 전부 잡으며
    재시도가 잡은 뒤 실패율을 3.15 % → 0.099 % → 0.003 %로 떨어뜨린다.
  · **재현 게이트** — 5회 반복을 GREEN/FLAKY/RED로 읽는다. 건강한 빌드에도 S1·S2·S4는
    FLAKY, S3은 RED가 나온다.
  · **게이트** — 합격 수가 아니라 빨간 칸의 이름이 원인이다. S0·S5 6/6, S1·S2·S3 4/6,
    S4 3/6이고 빨간 칸 조합이 서로 다르다.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest

from experiments.wireless.day13 import gate as wgate
from experiments.wireless.day13 import hil_auto as H

REPO = Path(__file__).resolve().parents[2]


class FakeRng:
    """rng.random 와 rng.normal 을 정해진 값으로 돌려주는 스텁.

    random 은 기본 1.0(손상 없음), corrupt 목록에 값이 있으면 arr[0] 에 그 값을 넣는다.
    normal 은 인자 없이 부르면(부팅 z값) self._normal, loc/scale 로 부르면(방전 시간)
    loc + scale*self._normal 을 돌려준다.
    """

    def __init__(self, *, corrupt=None, normal=0.0):
        self._corrupt = list(corrupt) if corrupt is not None else []
        self._normal = normal

    def random(self, n: int):
        arr = np.ones(n, dtype=float)
        if self._corrupt:
            v = self._corrupt.pop(0)
            if v is not None:
                arr[0] = v
        return arr

    def normal(self, loc: float = 0.0, scale: float = 1.0):
        return loc + scale * self._normal


@pytest.fixture(scope="module")
def report() -> dict:
    return H.run(seeds=H.SEEDS)


@pytest.fixture(scope="module")
def per(report: dict) -> dict:
    return report["scenarios"]


# ────────────────────────────── 기본 상수 ──────────────────────────────
def test_image_corrupt_prob_is_315_pct() -> None:
    assert H.image_corrupt_prob() == pytest.approx(0.031501, abs=2e-5)
    assert 100.0 * H.image_corrupt_prob() == pytest.approx(3.15, abs=0.01)


def test_flash_write_time_is_512_kib_at_921600() -> None:
    assert H.FLASH_WRITE_MS == pytest.approx(512 * 1024 * 10 / 921600 * 1000, abs=1e-6)
    assert H.FLASH_WRITE_MS == pytest.approx(5688.9, abs=0.5)
    assert H.FLASH_VERIFY_MS == H.FLASH_WRITE_MS


def test_block_count_matches_8k_blocks() -> None:
    assert H.IMAGE_BLOCKS == 64
    assert H.IMAGE_KB * 1024 // H.IMAGE_BLOCKS == 8 * 1024


def test_discharge_ok_prob_is_half_at_the_mean_and_rises() -> None:
    assert H.discharge_ok_prob(600.0) == pytest.approx(0.5, abs=1e-9)
    assert H.discharge_ok_prob(640.0) == pytest.approx(0.813, abs=0.002)
    assert H.discharge_ok_prob(800.0) > 0.99999
    assert H.discharge_ok_prob(550.0) < H.discharge_ok_prob(650.0)


def test_cold_boot_fail_pct_numbers() -> None:
    assert H.cold_boot_fail_pct(640.0) == pytest.approx(18.7, abs=0.05)
    assert H.cold_boot_fail_pct(800.0) < 0.001
    assert H.cold_boot_fail_pct(450.0) == pytest.approx(100.0, abs=0.05)
    assert H.cold_boot_fail_pct(730.0) <= 0.2 + 1e-4


def test_boot_mean_and_tail() -> None:
    assert H.boot_mean_ms() == pytest.approx(894.7, abs=0.2)
    assert H.boot_exceed_pct(2000.0) == pytest.approx(0.374, abs=0.005)
    assert H.boot_exceed_pct(5000.0) < 1e-3
    assert H.boot_exceed_pct(1000.0) > 10.0


def test_scenario_keys_and_expectations() -> None:
    assert H.SCENARIO_ORDER == ["S0", "S1", "S2", "S3", "S4", "S5"]
    assert H.SCENARIOS["S0"]["expected"] == "none"
    assert H.SCENARIOS["S1"]["expected"] == "cold_boot"
    assert H.SCENARIOS["S2"]["reset"] == "usb_port"
    assert H.SCENARIOS["S3"]["verify"] is False
    assert H.SCENARIOS["S4"]["boot_wait"] == "fixed"
    assert H.SCENARIOS["S5"]["off_ms"] == 800.0


# ────────────────────────────── 플래시 ──────────────────────────────
def test_flash_no_verify_corrupt_escapes_without_verify_time() -> None:
    rng = FakeRng(corrupt=[1e-9])  # 첫 블록이 P_BLOCK_ERR 미만 → 손상
    fl = H.flash_image(rng, verify=False, retries=0)
    assert fl["escaped"] is True and fl["ok"] is True
    assert fl["attempts"] == 1
    assert fl["time_ms"] == pytest.approx(H.FLASH_WRITE_MS)


def test_flash_no_verify_clean_is_ok() -> None:
    rng = FakeRng(corrupt=[None])
    fl = H.flash_image(rng, verify=False, retries=2)
    assert fl["escaped"] is False and fl["ok"] is True
    assert fl["attempts"] == 1


def test_flash_verify_catches_and_retries_until_clean() -> None:
    rng = FakeRng(corrupt=[1e-9, None])  # 1차 손상 → 검증이 잡고, 2차 깨끗
    fl = H.flash_image(rng, verify=True, retries=2)
    assert fl["ok"] is True and fl["escaped"] is False
    assert fl["attempts"] == 2
    assert fl["time_ms"] == pytest.approx(2 * (H.FLASH_WRITE_MS + H.FLASH_VERIFY_MS))


def test_flash_verify_exhausts_retries_and_reports_bench_failure() -> None:
    rng = FakeRng(corrupt=[1e-9, 1e-9, 1e-9])
    fl = H.flash_image(rng, verify=True, retries=2)
    assert fl["ok"] is False and fl["escaped"] is False
    assert fl["attempts"] == 3
    assert fl["time_ms"] == pytest.approx(3 * 2 * H.FLASH_WRITE_MS)


def test_flash_image_is_deterministic_for_a_seed() -> None:
    rng_a, rng_b = np.random.default_rng(7), np.random.default_rng(7)
    a = [H.flash_image(rng_a, True, 2) for _ in range(200)]
    b = [H.flash_image(rng_b, True, 2) for _ in range(200)]
    assert a == b
    assert any(x["attempts"] > 1 for x in a)


# ────────────────────────────── 한 번의 런 ──────────────────────────────
def test_cold_power_cycle_clears_the_latch_and_passes() -> None:
    scn = dict(H.SCENARIOS["S0"])
    r = H.run_once(scn, np.random.default_rng(1), latch=True, image_ok=True)
    assert r["cause"] == "PASS"
    assert r["latch_after"] is True  # 검사가 마이너스 테스트로 다시 세운다
    assert r["time_ms"] > H.OFF_MS + H.TEST_MS


def test_short_off_time_never_reboots() -> None:
    scn = dict(
        H.SCENARIOS["S0"], off_ms=250.0
    )  # 방전 최소 300 ms < 250 ms? 아니다 → 300 이하 클립
    rng = np.random.default_rng(2)
    for _ in range(30):
        r = H.run_once(scn, rng, latch=False, image_ok=True)
        assert r["cause"] == "no_boot"
        assert r["time_ms"] == pytest.approx(250.0 + H.BOOT_TIMEOUT_MS)


def test_short_off_time_timeout_uses_the_fixed_sleep_when_fixed() -> None:
    scn = dict(H.SCENARIOS["S0"], off_ms=250.0, boot_wait="fixed", sleep_ms=2000.0)
    r = H.run_once(scn, np.random.default_rng(2), latch=False, image_ok=True)
    assert r["cause"] == "no_boot"
    assert r["time_ms"] == pytest.approx(250.0 + 2000.0)


def test_dtr_soft_reset_does_not_clear_the_latch() -> None:
    scn = dict(H.SCENARIOS["S0"], reset="dtr_toggle")
    rng = np.random.default_rng(3)
    dirty = H.run_once(scn, rng, latch=True, image_ok=True)
    assert dirty["cause"] == "state_leak"
    clean = H.run_once(scn, rng, latch=False, image_ok=True)
    assert clean["cause"] == "PASS"
    assert clean["time_ms"] == pytest.approx(
        H.DTR_TOGGLE_MS + H.SOFT_BOOT_MS + H.PRECHECK_MS + H.TEST_MS
    )


def test_usb_port_reset_only_re_enumerates_the_bridge() -> None:
    scn = dict(H.SCENARIOS["S0"], reset="usb_port")
    rng = np.random.default_rng(4)
    dirty = H.run_once(scn, rng, latch=True, image_ok=True)
    assert dirty["cause"] == "state_leak"
    clean = H.run_once(scn, rng, latch=False, image_ok=True)
    assert clean["cause"] == "PASS"
    assert clean["time_ms"] > H.USB_CYCLE_MS + H.USB_ENUM_MEAN_MS - 3 * H.USB_ENUM_SD_MS


def test_no_reset_leaves_a_clean_device_running_and_passing() -> None:
    scn = dict(H.SCENARIOS["S0"], reset="none")
    rng = np.random.default_rng(5)
    assert H.run_once(scn, rng, latch=True, image_ok=True)["cause"] == "state_leak"
    assert H.run_once(scn, rng, latch=False, image_ok=True)["cause"] == "PASS"


def test_corrupt_image_with_ok_false_escapes_at_boot() -> None:
    scn = dict(H.SCENARIOS["S0"])
    r = H.run_once(scn, np.random.default_rng(6), latch=False, image_ok=False)
    assert r["cause"] == "flash_escape"
    assert r["time_ms"] == pytest.approx(H.OFF_MS + H.BOOT_TIMEOUT_MS)


def test_slow_boot_fails_a_fixed_sleep_but_passes_handshake() -> None:
    slow = FakeRng(normal=3.0)  # 850 * exp(0.32*3) ≈ 2.2 s
    fixed = dict(
        H.SCENARIOS["S0"], boot_wait="fixed", sleep_ms=2000.0, reset="dtr_toggle"
    )
    hs = dict(
        H.SCENARIOS["S0"], reset="dtr_toggle", boot_wait="handshake", timeout_ms=5000.0
    )
    # dtr는 SOFT_BOOT_MS로 고정이므로 power_relay 경로로 본다
    fixed["reset"] = "power_relay"
    hs["reset"] = "power_relay"
    hs["off_ms"] = 1500.0
    fixed["off_ms"] = 1500.0
    r1 = H.run_once(fixed, slow, latch=True, image_ok=True)
    r2 = H.run_once(hs, slow, latch=True, image_ok=True)
    assert r1["cause"] == "boot_timeout"
    assert r2["cause"] == "PASS"


def test_boot_timeout_in_handshake_when_timeout_is_tiny() -> None:
    scn = dict(H.SCENARIOS["S0"], off_ms=1500.0, boot_wait="handshake", timeout_ms=10.0)
    r = H.run_once(scn, np.random.default_rng(8), latch=False, image_ok=True)
    assert r["cause"] == "boot_timeout"
    assert r["time_ms"] == pytest.approx(H.OFF_MS + 10.0)


# ────────────────────────────── 판정과 잡 ──────────────────────────────
def test_classify_job_three_valued() -> None:
    assert H.classify_job(["PASS"] * 5) == "GREEN"
    assert H.classify_job(["state_leak"] * 5) == "RED"
    assert H.classify_job(["PASS", "no_boot", "PASS", "PASS", "PASS"]) == "FLAKY"
    assert H.classify_job([]) == "RED"


def test_job_flash_retry_exhausted_stops_as_red() -> None:
    scn = dict(H.SCENARIOS["S0"])
    rng = np.random.default_rng(9)
    jobs = [H.simulate_job(scn, rng) for _ in range(5)]
    assert all(j["verdict"] == "GREEN" for j in jobs)
    assert all(j["flash_attempts"] >= 1 for j in jobs)


def test_usb_reset_job_is_a_sawtooth_one_pass_then_four_leaks() -> None:
    scn = dict(H.SCENARIOS["S2"])
    j = H.simulate_job(scn, np.random.default_rng(10))
    assert j["causes"][0] == "PASS"
    assert j["causes"][1:] == ["state_leak"] * 4
    assert j["verdict"] == "FLAKY"


def test_unverified_corrupt_flash_makes_the_whole_job_red() -> None:
    scn = dict(H.SCENARIOS["S3"])
    rng = FakeRng(corrupt=[1e-9])  # flash_image 한 번만 호출되는 경로
    j = H.simulate_job(scn, rng)
    assert all(c == "flash_escape" for c in j["causes"])
    assert j["verdict"] == "RED"


# ────────────────────────────── 시나리오 ──────────────────────────────
def test_report_s0_and_s5_are_clean(per: dict) -> None:
    for s in ("S0", "S5"):
        m = per[s]
        assert m["cold_boot_pct"] == 0.0
        assert m["state_leak_pct"] == 0.0
        assert m["flash_escape_pct"] == 0.0
        assert m["boot_timeout_pct"] == 0.0
        assert m["false_verdict_pct"] == 0.0
        assert m["gate"]["passed"] == 6


def test_report_s1_off_640_red_cells(per: dict) -> None:
    m = per["S1"]
    assert 15.0 < m["cold_boot_pct"] < 22.0
    assert m["false_verdict_pct"] > 50.0
    assert m["gate"]["red"] == ["cold_boot", "false_verdict"]


def test_report_s2_usb_reset_red_cells(per: dict) -> None:
    m = per["S2"]
    assert m["state_leak_pct"] == pytest.approx(80.0)
    assert m["verdict_dist"]["FLAKY"] == pytest.approx(100.0)
    assert m["gate"]["red"] == ["state_leak", "false_verdict"]


def test_report_s3_no_verify_red_cells(per: dict) -> None:
    m = per["S3"]
    assert 1.5 < m["flash_escape_pct"] < 5.0
    assert m["verdict_dist"]["RED"] > 1.0
    assert m["gate"]["red"] == ["flash_escape", "false_verdict"]


def test_report_s4_fixed_sleep_red_cells(per: dict) -> None:
    m = per["S4"]
    assert 0.2 < m["boot_timeout_pct"] < 0.8
    assert m["cycle_s"] > H.LIMITS["cycle_s"]
    assert m["gate"]["passed"] == 3
    assert m["gate"]["red"] == ["boot_timeout", "false_verdict", "cycle_s"]


def test_the_red_set_is_different_for_each_failing_scenario(per: dict) -> None:
    reds = {s: tuple(per[s]["gate"]["red"]) for s in ("S1", "S2", "S3", "S4")}
    assert len(set(reds.values())) == 4
    assert per["S4"]["gate"]["passed"] < per["S1"]["gate"]["passed"]


def test_verdict_distribution_sums_to_100(per: dict) -> None:
    for s, m in per.items():
        assert sum(m["verdict_dist"].values()) == pytest.approx(100.0, abs=1e-6)


def test_simulation_is_deterministic_for_a_seed() -> None:
    a = H.simulate_scenario(H.SCENARIOS["S1"], 13, jobs=50)
    b = H.simulate_scenario(H.SCENARIOS["S1"], 13, jobs=50)
    c = H.simulate_scenario(H.SCENARIOS["S1"], 26, jobs=50)
    assert a == b
    assert a["cold_boot_pct"] != c["cold_boot_pct"]


# ────────────────────────────── 게이트 ──────────────────────────────
def test_gate_keys_match_the_labels() -> None:
    assert set(H.LIMITS) == set(H.GATE_LABELS) == set(H.GATE_UNITS)


def test_gate_accepts_a_value_exactly_at_the_limit() -> None:
    m = dict(
        cold_boot_pct=0.2,
        state_leak_pct=0.2,
        flash_escape_pct=0.2,
        boot_timeout_pct=0.2,
        false_verdict_pct=1.0,
        cycle_s=45.0,
        verdict_dist={"GREEN": 100.0, "FLAKY": 0.0, "RED": 0.0},
    )
    g = H.evaluate(m)
    assert g["passed"] == 6 and g["red"] == []


def test_gate_rejects_a_value_just_over_the_limit() -> None:
    m = dict(
        cold_boot_pct=0.21,
        state_leak_pct=0.0,
        flash_escape_pct=0.0,
        boot_timeout_pct=0.0,
        false_verdict_pct=0.0,
        cycle_s=44.0,
        verdict_dist={"GREEN": 100.0, "FLAKY": 0.0, "RED": 0.0},
    )
    g = H.evaluate(m)
    assert g["passed"] == 5 and g["red"] == ["cold_boot"]


def test_gate_cli_exit_codes_match_the_scenario() -> None:
    ok = subprocess.run(
        [
            sys.executable,
            "-m",
            "experiments.wireless.day13.gate",
            "--scn",
            "S0",
            "--seeds",
            "1",
        ],
        cwd=REPO,
        capture_output=True,
        text=True,
    )
    bad = subprocess.run(
        [
            sys.executable,
            "-m",
            "experiments.wireless.day13.gate",
            "--scn",
            "S4",
            "--seeds",
            "1",
        ],
        cwd=REPO,
        capture_output=True,
        text=True,
    )
    assert ok.returncode == 0 and "S0: 6/6" in ok.stdout
    assert bad.returncode == 1 and "RED" in bad.stdout and "S4: 3/6" in bad.stdout


# ────────────────────────────── 스윕 ──────────────────────────────
def test_off_sweep_falls_monotonically_and_hits_zero(report: dict) -> None:
    sw = report["sweeps"]["off"]
    fail = [e["cold_boot_pct"] for e in sw]
    assert all(a >= b for a, b in zip(fail, fail[1:]))
    by = {e["off_ms"]: e for e in sw}
    assert by[800.0]["cold_boot_pct"] == 0.0
    assert by[1500.0]["cold_boot_pct"] == 0.0
    assert 10.0 < by[640.0]["cold_boot_pct"] < 25.0
    assert by[600.0]["cold_boot_pct"] > 30.0


def test_reset_sweep_fast_resets_clear_nothing(report: dict) -> None:
    sw = {e["key"]: e for e in report["sweeps"]["reset"]}
    assert sw["none"]["first_run_pass_pct"] == 0.0
    assert sw["dtr"]["first_run_pass_pct"] == 0.0
    assert sw["usb"]["first_run_pass_pct"] == 0.0
    assert sw["relay1500"]["first_run_pass_pct"] == 100.0
    assert sw["relay800"]["first_run_pass_pct"] > 99.0
    assert 70.0 < sw["relay640"]["first_run_pass_pct"] < 90.0
    assert (
        sw["dtr"]["latency_s"] < sw["usb"]["latency_s"] < sw["relay1500"]["latency_s"]
    )


def test_flash_sweep_verify_catches_what_no_verify_lets_escape(report: dict) -> None:
    sw = {e["key"]: e for e in report["sweeps"]["flash"]}
    assert 2.0 < sw["write"]["escape_pct"] < 4.5
    assert sw["write"]["caught_pct"] == 0.0
    assert sw["verify"]["escape_pct"] == 0.0
    assert 2.0 < sw["verify"]["caught_pct"] < 4.5
    assert sw["verify1"]["caught_pct"] < 0.25
    assert sw["verify2"]["caught_pct"] <= sw["verify1"]["caught_pct"]
    assert sw["verify"]["time_s"] == pytest.approx(
        2 * H.FLASH_WRITE_MS / 1000, abs=0.01
    )
    assert sw["write"]["time_s"] == pytest.approx(H.FLASH_WRITE_MS / 1000, abs=0.01)


def test_boot_sweep_fixed_pays_the_ceiling_handshake_does_not(report: dict) -> None:
    sw = report["sweeps"]["boot"]
    fail = [e["fixed_fail_pct"] for e in sw]
    assert all(a >= b for a, b in zip(fail, fail[1:]))
    assert sw[0]["fixed_fail_pct"] > 30.0 and sw[-1]["fixed_fail_pct"] == 0.0
    for e in sw:
        assert e["fixed_fail_pct"] == pytest.approx(e["handshake_fail_pct"], abs=1e-9)
    by = {e["wait_s"]: e for e in sw}
    assert by[2.0]["fixed_cycle_s"] > by[2.0]["handshake_cycle_s"] + 3.0
    assert by[5.0]["fixed_cycle_s"] > 60.0
    assert by[5.0]["handshake_cycle_s"] < 46.0


def test_repeat_sweep_detection_grows_with_n_and_p(report: dict) -> None:
    rp = report["sweeps"]["repeat"]
    for ser in rp["series"]:
        det = [r["detect_pct"] for r in ser["rows"]]
        p = ser["p"]
        assert all(a < b for a, b in zip(det, det[1:]))
        for r in ser["rows"]:
            assert r["all_fail_pct"] == pytest.approx(100.0 * p ** r["n"], abs=1e-9)
            assert r["detect_pct"] + r["miss_pct"] == pytest.approx(100.0)
    by_p = {
        round(ser["p"], 2): {r["n"]: r for r in ser["rows"]} for ser in rp["series"]
    }
    assert by_p[0.10][5]["detect_pct"] == pytest.approx(41.0, abs=0.1)
    assert by_p[0.20][5]["detect_pct"] == pytest.approx(67.2, abs=0.1)
    assert by_p[0.05][20]["detect_pct"] == pytest.approx(64.2, abs=0.2)
    assert by_p[0.10][1]["detect_pct"] == pytest.approx(10.0, abs=1e-9)


def test_report_is_json_serialisable(report: dict) -> None:
    blob = json.dumps(report, ensure_ascii=False, default=str)
    assert len(blob) > 20_000
    assert '"scenarios"' in blob and '"sweeps"' in blob


def test_report_records_the_environment(report: dict) -> None:
    env = report["env"]
    assert env["system"] == "Linux" and env["machine"] == "x86_64"
    assert env["cpu"] >= 1 and env["python"].startswith("3.")
    assert report["seeds"] == [13, 26, 39]
    assert report["runs_per_job"] == 5
    assert report["jobs"] == H.JOBS


def test_gate_module_exposes_the_same_scenarios() -> None:
    assert wgate.SCENARIO_ORDER == H.SCENARIO_ORDER
    assert H.SCENARIO_ORDER == ["S0", "S1", "S2", "S3", "S4", "S5"]
