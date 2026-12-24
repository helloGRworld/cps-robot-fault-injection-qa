"""HIL automation bench model: power cycle, relay/USB reset, firmware flash, reproducibility gate.

Wireless FW QA day 13.  A HIL bench looks like a loop anyone can write:

    flash → repeat N times [ reset → wait for boot banner → run the test ] → verdict

Three things decide whether that loop tells the truth about the firmware.

* **A reset is something the rail does, not something the script asks for.**  After the relay
  opens, the bulk capacitors still hold the rail above brown-out for a while.  The DUT is
  discharged on a normal draw around ``DISCHARGE_MEAN_MS`` (600 ms, sd 45 ms).  A relay
  off-time shorter than that leaves the DUT running: there is no boot banner, the run times
  out, and a residency that is fine 81 % of the time looks like a flaky firmware bug.
* **What the reset clears is layered.**  A DTR toggle (soft reset) clears RAM, the USB port
  power cycle only re-enumerates the bridge, but a hardware latch left by the previous
  negative test survives both.  Only a cold power cycle (rail below brown-out) clears it.
  Reuse the latch across runs and run 2 fails every time: the bench reports a deterministic
  regression on healthy firmware.
* **A flash is not verified until you read it back.**  The serial bootloader writes a
  512 KiB image as 64 × 8 KiB blocks at 921 600 8N1 (5.69 s a pass).  Each block fails to
  write with 5 × 10⁻⁴: 3.15 % of images are corrupted.  Write + readback verify doubles the
  time to 11.38 s and catches every corruption; one retry costs another 0.36 s on average
  and drops the chance all attempts fail from 3.15 % to 0.099 %.
* **The reproducibility gate only sees PASS/FAIL.**  With 5 repeats it calls all-pass GREEN,
  all-fail RED (deterministic regression) and mixed FLAKY.  Every bench fault above walks
  into one of those buckets as if it were firmware, unless the gate knows its own floor.

    python3 experiments/wireless/day13/hil_auto.py --json reports/wireless-day13/hil.json
"""

from __future__ import annotations

import argparse
import json
import math
import os
import platform
import statistics
from pathlib import Path

import numpy as np

# ── bench constants ─────────────────────────────────────────────────────────
JOBS = 600  # jobs simulated per scenario per seed
RUNS_PER_JOB = 5  # repeats behind one reproducibility verdict
SEEDS = (13, 26, 39)

# firmware image and the serial bootloader (921600 8N1 → 10 bit per byte)
IMAGE_KB = 512
IMAGE_BLOCKS = 64  # 8 KiB blocks
P_BLOCK_ERR = 5e-4  # write failure per block
BL_FLASH_BPS = 921600.0
FLASH_WRITE_MS = IMAGE_KB * 1024.0 * 10.0 / BL_FLASH_BPS * 1000.0  # 5688.9 ms
FLASH_VERIFY_MS = FLASH_WRITE_MS  # read back at the same rate
FLASH_RETRIES = 2  # extra attempts after a verify mismatch

# power rail: relay opens, the rail decays through the bulk capacitance
DISCHARGE_MEAN_MS = 600.0  # time for the rail to fall below brown-out
DISCHARGE_SD_MS = 45.0
OFF_MS = 1500.0  # nominal relay off-time

# boot and wait policy
BOOT_MEDIAN_MS = 850.0  # lognormal median, power-on → boot banner
BOOT_SIGMA = 0.32
BOOT_TIMEOUT_MS = 5000.0  # handshake: wait for the banner, up to this
FIXED_SLEEP_MS = 2000.0  # fixed sleep: the classic "sleep 2 seconds"

# other reset paths
DTR_TOGGLE_MS = 150.0  # DTR/RTS toggle pulse
SOFT_BOOT_MS = 180.0  # soft reset → banner (no boot ROM)
USB_CYCLE_MS = 400.0  # hub port power off
USB_ENUM_MEAN_MS = 1400.0  # bridge re-enumeration
USB_ENUM_SD_MS = 250.0

TEST_MS = 4000.0  # the scenario itself
PRECHECK_MS = 50.0  # read the latch / state precondition

# ── the six scenarios ───────────────────────────────────────────────────────
SCENARIOS = {
    "S0": dict(
        label="정상 벤치",
        reset="power_relay",
        off_ms=OFF_MS,
        verify=True,
        flash_retries=FLASH_RETRIES,
        boot_wait="handshake",
        sleep_ms=FIXED_SLEEP_MS,
        timeout_ms=BOOT_TIMEOUT_MS,
        expected="none",
    ),
    "S1": dict(
        label="전원 오프 640 ms",
        reset="power_relay",
        off_ms=640.0,
        verify=True,
        flash_retries=FLASH_RETRIES,
        boot_wait="handshake",
        sleep_ms=FIXED_SLEEP_MS,
        timeout_ms=BOOT_TIMEOUT_MS,
        expected="cold_boot",
    ),
    "S2": dict(
        label="USB 포트 리셋만",
        reset="usb_port",
        off_ms=OFF_MS,
        verify=True,
        flash_retries=FLASH_RETRIES,
        boot_wait="handshake",
        sleep_ms=FIXED_SLEEP_MS,
        timeout_ms=BOOT_TIMEOUT_MS,
        expected="state_leak",
    ),
    "S3": dict(
        label="플래시 검증 생략",
        reset="power_relay",
        off_ms=OFF_MS,
        verify=False,
        flash_retries=0,
        boot_wait="handshake",
        sleep_ms=FIXED_SLEEP_MS,
        timeout_ms=BOOT_TIMEOUT_MS,
        expected="flash_escape",
    ),
    "S4": dict(
        label="고정 대기 2.0 s",
        reset="power_relay",
        off_ms=OFF_MS,
        verify=True,
        flash_retries=FLASH_RETRIES,
        boot_wait="fixed",
        sleep_ms=FIXED_SLEEP_MS,
        timeout_ms=BOOT_TIMEOUT_MS,
        expected="boot_timeout",
    ),
    "S5": dict(
        label="참조 오프 800 ms",
        reset="power_relay",
        off_ms=800.0,
        verify=True,
        flash_retries=FLASH_RETRIES,
        boot_wait="handshake",
        sleep_ms=FIXED_SLEEP_MS,
        timeout_ms=BOOT_TIMEOUT_MS,
        expected="none",
    ),
}
SCENARIO_ORDER = list(SCENARIOS)

# ── the six release criteria ────────────────────────────────────────────────
LIMITS = dict(
    cold_boot=0.2,
    state_leak=0.2,
    flash_escape=0.2,
    boot_timeout=0.2,
    false_verdict=1.0,
    cycle_s=45.0,
)

GATE_LABELS = {
    "cold_boot": "전원 미방전(배너 없음)",
    "state_leak": "래치 잔존",
    "flash_escape": "플래시 손상 유출",
    "boot_timeout": "대기 초과 거짓 실패",
    "false_verdict": "재현 판정 비-GREEN",
    "cycle_s": "잡당 사이클 시간",
}
GATE_UNITS = {
    "cold_boot": "%",
    "state_leak": "%",
    "flash_escape": "%",
    "boot_timeout": "%",
    "false_verdict": "%",
    "cycle_s": "s",
}

OUTCOME_KEYS = (
    "PASS",
    "no_boot",
    "state_leak",
    "flash_escape",
    "boot_timeout",
    "flash_retry",
)
VERDICTS = ("GREEN", "FLAKY", "RED")

RESET_KINDS = ("none", "dtr_toggle", "usb_port", "power_relay")


# ── small helpers ───────────────────────────────────────────────────────────
def image_corrupt_prob() -> float:
    """Probability that at least one of the blocks writes badly."""
    return 1.0 - (1.0 - P_BLOCK_ERR) ** IMAGE_BLOCKS


def discharge_ok_prob(off_ms: float) -> float:
    """P(rail has fallen below brown-out within ``off_ms``) under the normal model."""
    return statistics.NormalDist(DISCHARGE_MEAN_MS, DISCHARGE_SD_MS).cdf(off_ms)


def cold_boot_fail_pct(off_ms: float) -> float:
    """Percent of relay off-times that are shorter than the discharge time."""
    return 100.0 * (1.0 - discharge_ok_prob(off_ms))


def discharge_required_ms(rng: np.random.Generator) -> float:
    return float(max(300.0, rng.normal(DISCHARGE_MEAN_MS, DISCHARGE_SD_MS)))


def sample_boot_ms(rng: np.random.Generator) -> float:
    """Lognormal power-on → banner time."""
    return float(BOOT_MEDIAN_MS * math.exp(BOOT_SIGMA * rng.normal()))


def sample_enum_ms(rng: np.random.Generator) -> float:
    return float(max(200.0, rng.normal(USB_ENUM_MEAN_MS, USB_ENUM_SD_MS)))


def boot_mean_ms() -> float:
    return BOOT_MEDIAN_MS * math.exp(0.5 * BOOT_SIGMA**2)


def boot_exceed_pct(limit_ms: float) -> float:
    """P(power-on → banner exceeds ``limit_ms``) in percent."""
    if limit_ms <= 0:
        return 100.0
    z = (math.log(limit_ms / BOOT_MEDIAN_MS)) / BOOT_SIGMA
    return 100.0 * 0.5 * math.erfc(z / math.sqrt(2.0))


# ── firmware flash ──────────────────────────────────────────────────────────
def flash_attempt_corrupt(rng: np.random.Generator) -> bool:
    """One image write: 64 blocks, each failing with P_BLOCK_ERR."""
    return bool((rng.random(IMAGE_BLOCKS) < P_BLOCK_ERR).any())


def flash_image(rng: np.random.Generator, verify: bool, retries: int) -> dict:
    """Flash one image.  Without verify a corrupt write is handed to the boot anyway."""
    attempts = 0
    time_ms = 0.0
    max_attempts = 1 + (max(0, int(retries)) if verify else 0)
    for _ in range(max_attempts):
        attempts += 1
        corrupt = flash_attempt_corrupt(rng)
        time_ms += FLASH_WRITE_MS + (FLASH_VERIFY_MS if verify else 0.0)
        if not verify:
            # no readback: a corrupt write is handed to the boot as if it were fine
            return dict(ok=True, escaped=corrupt, time_ms=time_ms, attempts=attempts)
        if not corrupt:
            return dict(ok=True, escaped=False, time_ms=time_ms, attempts=attempts)
    return dict(ok=False, escaped=False, time_ms=time_ms, attempts=attempts)


# ── one run and one job ─────────────────────────────────────────────────────
def run_once(
    scn: dict, rng: np.random.Generator, *, latch: bool, image_ok: bool
) -> dict:
    """One repeat: reset → (boot banner) → precheck → test.

    Returns ``cause``: PASS, no_boot, state_leak, flash_escape or boot_timeout.
    The DUT carries one hardware latch that the previous run's negative test set; only a
    cold power cycle (rail below brown-out) clears it.
    """
    t = 0.0
    kind = scn["reset"]
    rebooted = False
    soft = False

    if kind == "power_relay":
        off = float(scn["off_ms"])
        t += off
        if off + 1e-9 < discharge_required_ms(rng):
            # rail stayed above brown-out: no reboot, no boot banner
            t += float(
                scn["timeout_ms"]
                if scn["boot_wait"] == "handshake"
                else scn["sleep_ms"]
            )
            return dict(cause="no_boot", time_ms=t, latch_after=latch)
        rebooted = True
    elif kind == "dtr_toggle":
        t += DTR_TOGGLE_MS
        rebooted = True
        soft = True
    elif kind == "usb_port":
        t += USB_CYCLE_MS + sample_enum_ms(rng)  # bridge only; the DUT keeps running
        rebooted = False
    elif kind == "none":
        rebooted = False
    else:  # pragma: no cover - guarded by SCENARIOS
        raise ValueError(kind)

    if rebooted:
        if not image_ok:  # corrupt image escaped an unverified flash
            t += float(
                scn["timeout_ms"]
                if scn["boot_wait"] == "handshake"
                else scn["sleep_ms"]
            )
            return dict(cause="flash_escape", time_ms=t, latch_after=latch)
        boot = SOFT_BOOT_MS if soft else sample_boot_ms(rng)
        if scn["boot_wait"] == "handshake":
            if boot > float(scn["timeout_ms"]):
                t += float(scn["timeout_ms"])
                return dict(cause="boot_timeout", time_ms=t, latch_after=latch)
            t += boot
        else:
            sleep_ms = float(scn["sleep_ms"])
            t += sleep_ms
            if boot > sleep_ms:
                return dict(cause="boot_timeout", time_ms=t, latch_after=latch)
        if kind == "power_relay":
            latch = False  # cold boot clears the hardware latch

    if latch:
        t += PRECHECK_MS
        return dict(cause="state_leak", time_ms=t, latch_after=True)
    t += PRECHECK_MS + TEST_MS  # the scenario passes; its negative test sets the latch
    return dict(cause="PASS", time_ms=t, latch_after=True)


def classify_job(causes: list) -> str:
    """The reproducibility gate over N repeats: GREEN / FLAKY / RED."""
    n = len(causes)
    if n == 0:
        return "RED"
    fails = sum(1 for c in causes if c != "PASS")
    if fails == 0:
        return "GREEN"
    if fails == n:
        return "RED"
    return "FLAKY"


def simulate_job(scn: dict, rng: np.random.Generator) -> dict:
    """Flash once, then repeat the reset-boot-test loop RUNS_PER_JOB times."""
    fl = flash_image(rng, bool(scn["verify"]), int(scn.get("flash_retries", 0)))
    job = dict(
        flash_ok=fl["ok"],
        escaped=fl["escaped"],
        flash_attempts=fl["attempts"],
        flash_retry=not fl["ok"],
        time_ms=fl["time_ms"],
        causes=[],
        verdict="RED",
        latch_final=False,
    )
    if not fl["ok"]:
        # verify caught it every time: the job stops at the bench, no DUT verdict
        job["causes"] = ["flash_retry"] * RUNS_PER_JOB
        return job

    latch = False
    causes = []
    for _ in range(RUNS_PER_JOB):
        r = run_once(scn, rng, latch=latch, image_ok=not fl["escaped"])
        causes.append(r["cause"])
        job["time_ms"] += r["time_ms"]
        latch = r["latch_after"]
    job["causes"] = causes
    job["verdict"] = classify_job(causes)
    job["latch_final"] = latch
    return job


def simulate_scenario(scn: dict, seed: int, jobs: int = JOBS) -> dict:
    """Run ``jobs`` jobs on one bench set-up and score the rates."""
    rng = np.random.default_rng(seed)
    n_runs = 0
    counts = {k: 0 for k in OUTCOME_KEYS if k != "flash_retry"}
    verdicts = {v: 0 for v in VERDICTS}
    escaped_jobs = 0
    flash_retry_jobs = 0
    times_ms = []

    for _ in range(jobs):
        job = simulate_job(scn, rng)
        times_ms.append(job["time_ms"])
        verdicts[job["verdict"]] += 1
        if job["escaped"]:
            escaped_jobs += 1
        if job["flash_retry"]:
            flash_retry_jobs += 1
            continue
        for c in job["causes"]:
            n_runs += 1
            if c in counts:
                counts[c] += 1

    def pct_runs(v: int) -> float:
        return 100.0 * v / n_runs if n_runs else 0.0

    def pct_jobs(v: int) -> float:
        return 100.0 * v / jobs if jobs else 0.0

    return dict(
        jobs=jobs,
        runs=n_runs,
        pass_pct=pct_runs(counts["PASS"]),
        cold_boot_pct=pct_runs(counts["no_boot"]),
        state_leak_pct=pct_runs(counts["state_leak"]),
        flash_escape_run_pct=pct_runs(counts["flash_escape"]),
        boot_timeout_pct=pct_runs(counts["boot_timeout"]),
        flash_escape_pct=pct_jobs(escaped_jobs),
        flash_retry_pct=pct_jobs(flash_retry_jobs),
        false_verdict_pct=100.0 - pct_jobs(verdicts["GREEN"]),
        verdict_dist={v: pct_jobs(verdicts[v]) for v in VERDICTS},
        cycle_s=float(np.mean(times_ms)) / 1000.0 if times_ms else 0.0,
        counts=counts,
        verdict_counts=verdicts,
    )


# ── the gate ────────────────────────────────────────────────────────────────
def evaluate(m: dict) -> dict:
    """Six release criteria; the red cell names which fix (or which knob) is missing."""
    checks = []

    def add(key: str, ok: bool, value: float, note: str) -> None:
        checks.append(
            dict(
                key=key,
                label=GATE_LABELS[key],
                ok=bool(ok),
                value=round(float(value), 3),
                limit=LIMITS[key],
                unit=GATE_UNITS[key],
                note=note,
            )
        )

    add(
        "cold_boot",
        m["cold_boot_pct"] <= LIMITS["cold_boot"],
        m["cold_boot_pct"],
        f"배너 없음 {m['cold_boot_pct']:.2f} % · 방전 평균 {DISCHARGE_MEAN_MS:.0f} ms",
    )
    add(
        "state_leak",
        m["state_leak_pct"] <= LIMITS["state_leak"],
        m["state_leak_pct"],
        f"래치 잔존 {m['state_leak_pct']:.1f} % · 첫 런만 통과 후 실패",
    )
    add(
        "flash_escape",
        m["flash_escape_pct"] <= LIMITS["flash_escape"],
        m["flash_escape_pct"],
        f"손상 이미지 유출 {m['flash_escape_pct']:.2f} % of 잡",
    )
    add(
        "boot_timeout",
        m["boot_timeout_pct"] <= LIMITS["boot_timeout"],
        m["boot_timeout_pct"],
        f"느린 부팅 거짓 실패 {m['boot_timeout_pct']:.2f} %",
    )
    vd = m["verdict_dist"]
    add(
        "false_verdict",
        m["false_verdict_pct"] <= LIMITS["false_verdict"],
        m["false_verdict_pct"],
        f"GREEN {vd['GREEN']:.1f} · FLAKY {vd['FLAKY']:.1f} · RED {vd['RED']:.1f} %",
    )
    add(
        "cycle_s",
        m["cycle_s"] <= LIMITS["cycle_s"],
        m["cycle_s"],
        f"잡당 {m['cycle_s']:.1f} s (플래시 1 + 런 {RUNS_PER_JOB}) · 예산 {LIMITS['cycle_s']:.0f} s",
    )

    red = [c["key"] for c in checks if not c["ok"]]
    return dict(
        checks=checks,
        passed=sum(1 for c in checks if c["ok"]),
        total=len(checks),
        red=red,
    )


def _mean(values) -> float:
    vals = [float(v) for v in values]
    return float(sum(vals) / len(vals)) if vals else 0.0


def _aggregate(ms: list, scn: str) -> dict:
    """Average per-seed metrics; keep the per-seed numbers for the report."""
    first = ms[0]
    agg = dict(
        scn=scn,
        label=SCENARIOS[scn]["label"],
        expected=SCENARIOS[scn]["expected"],
        jobs=int(first["jobs"]),
        runs=int(_mean(r["runs"] for r in ms)),
        pass_pct=_mean(r["pass_pct"] for r in ms),
        cold_boot_pct=_mean(r["cold_boot_pct"] for r in ms),
        state_leak_pct=_mean(r["state_leak_pct"] for r in ms),
        flash_escape_run_pct=_mean(r["flash_escape_run_pct"] for r in ms),
        boot_timeout_pct=_mean(r["boot_timeout_pct"] for r in ms),
        flash_escape_pct=_mean(r["flash_escape_pct"] for r in ms),
        flash_retry_pct=_mean(r["flash_retry_pct"] for r in ms),
        false_verdict_pct=_mean(r["false_verdict_pct"] for r in ms),
        verdict_dist={v: _mean(r["verdict_dist"][v] for r in ms) for v in VERDICTS},
        cycle_s=_mean(r["cycle_s"] for r in ms),
        seeds_detail=[
            dict(
                seed=s,
                cold_boot_pct=r["cold_boot_pct"],
                state_leak_pct=r["state_leak_pct"],
                flash_escape_pct=r["flash_escape_pct"],
                boot_timeout_pct=r["boot_timeout_pct"],
                false_verdict_pct=r["false_verdict_pct"],
                cycle_s=r["cycle_s"],
                verdict_dist=dict(r["verdict_dist"]),
            )
            for s, r in zip(SEEDS, ms)
        ],
    )
    return agg


# ── sweeps: what moves the number ───────────────────────────────────────────
def off_sweep(
    seed: int = SEEDS[0],
    offs=(450, 500, 550, 600, 640, 700, 750, 800, 1000, 1500),
    jobs: int = 100,
) -> list:
    """Relay off-time only: the cold-boot failure falls off a cliff around the discharge time."""
    out = []
    for off in offs:
        scn = dict(SCENARIOS["S0"], off_ms=float(off))
        m = simulate_scenario(scn, seed, jobs=jobs)
        out.append(
            dict(
                off_ms=float(off),
                cold_boot_pct=m["cold_boot_pct"],
                theory_fail_pct=cold_boot_fail_pct(float(off)),
                green_pct=m["verdict_dist"]["GREEN"],
                false_verdict_pct=m["false_verdict_pct"],
                cycle_s=m["cycle_s"],
            )
        )
    return out


def reset_sweep(seed: int = SEEDS[0], trials: int = 6000) -> list:
    """Each reset kind, started from a dirty latch: does the very next run pass?"""
    rng = np.random.default_rng(seed)
    specs = [
        ("none", "리셋 없음", dict(reset="none"), 0.0),
        (
            "dtr",
            "DTR 소프트 리셋",
            dict(reset="dtr_toggle"),
            (DTR_TOGGLE_MS + SOFT_BOOT_MS) / 1000.0,
        ),
        (
            "usb",
            "USB 포트 전원 리셋",
            dict(reset="usb_port"),
            (USB_CYCLE_MS + USB_ENUM_MEAN_MS) / 1000.0,
        ),
        (
            "relay640",
            "릴레이 오프 640 ms",
            dict(reset="power_relay", off_ms=640.0),
            (640.0 + boot_mean_ms()) / 1000.0,
        ),
        (
            "relay800",
            "릴레이 오프 800 ms",
            dict(reset="power_relay", off_ms=800.0),
            (800.0 + boot_mean_ms()) / 1000.0,
        ),
        (
            "relay1500",
            "릴레이 오프 1500 ms",
            dict(reset="power_relay", off_ms=1500.0),
            (1500.0 + boot_mean_ms()) / 1000.0,
        ),
    ]
    out = []
    for key, label, overrides, latency_s in specs:
        scn = dict(SCENARIOS["S0"], **overrides)
        passed = 0
        for _ in range(trials):
            r = run_once(scn, rng, latch=True, image_ok=True)
            if r["cause"] == "PASS":
                passed += 1
        out.append(
            dict(
                key=key,
                label=label,
                first_run_pass_pct=100.0 * passed / trials,
                latency_s=latency_s,
                clears_volatile=key in ("dtr", "relay640", "relay800", "relay1500"),
                clears_latch=100.0 * passed / trials,
            )
        )
    return out


def flash_sweep(seed: int = SEEDS[0], trials: int = 8000) -> list:
    """Write only, verify, verify + retries: escape, catch and the time it costs."""
    rng = np.random.default_rng(seed)
    opts = [
        ("write", "쓰기만", False, 0),
        ("verify", "쓰기+검증", True, 0),
        ("verify1", "검증+재시도 1", True, 1),
        ("verify2", "검증+재시도 2", True, 2),
    ]
    out = []
    for key, label, verify, retries in opts:
        escaped = caught = 0
        times = []
        for _ in range(trials):
            fl = flash_image(rng, verify, retries)
            if fl["escaped"]:
                escaped += 1
            elif not fl["ok"]:
                caught += 1
            times.append(fl["time_ms"] / 1000.0)
        out.append(
            dict(
                key=key,
                label=label,
                verify=verify,
                retries=retries,
                escape_pct=100.0 * escaped / trials,
                caught_pct=100.0 * caught / trials,
                time_s=_mean(times),
            )
        )
    return out


def boot_sweep(
    seed: int = SEEDS[0], waits=(0.8, 1.0, 1.2, 1.5, 2.0, 3.0, 5.0), jobs: int = 100
) -> list:
    """Fixed sleep vs handshake at the same wait ceiling."""
    out = []
    for w in waits:
        fixed = dict(SCENARIOS["S0"], boot_wait="fixed", sleep_ms=float(w) * 1000.0)
        hs = dict(SCENARIOS["S0"], boot_wait="handshake", timeout_ms=float(w) * 1000.0)
        mf = simulate_scenario(fixed, seed, jobs=jobs)
        mh = simulate_scenario(hs, seed, jobs=jobs)
        out.append(
            dict(
                wait_s=float(w),
                theory_fail_pct=boot_exceed_pct(float(w) * 1000.0),
                fixed_fail_pct=mf["boot_timeout_pct"],
                handshake_fail_pct=mh["boot_timeout_pct"],
                fixed_false_verdict_pct=mf["false_verdict_pct"],
                handshake_false_verdict_pct=mh["false_verdict_pct"],
                fixed_cycle_s=mf["cycle_s"],
                handshake_cycle_s=mh["cycle_s"],
            )
        )
    return out


def repeat_sweep(ns=(1, 2, 3, 5, 10, 20), ps=(0.05, 0.10, 0.20)) -> dict:
    """What N repeats buy: chance to see an intermittent bug, and chance to call it deterministic."""
    series = []
    for p in ps:
        rows = []
        for n in ns:
            rows.append(
                dict(
                    n=int(n),
                    detect_pct=100.0 * (1.0 - (1.0 - p) ** n),
                    all_fail_pct=100.0 * p**n,
                    miss_pct=100.0 * (1.0 - p) ** n,
                )
            )
        series.append(dict(p=float(p), rows=rows))
    return dict(ns=[int(n) for n in ns], series=series)


def sweeps(seed: int = SEEDS[0]) -> dict:
    return dict(
        off=off_sweep(seed=seed),
        reset=reset_sweep(seed=seed),
        flash=flash_sweep(seed=seed),
        boot=boot_sweep(seed=seed),
        repeat=repeat_sweep(),
    )


# ── the whole report ────────────────────────────────────────────────────────
def run(seeds=SEEDS, jobs: int = JOBS) -> dict:
    per_scn = {}
    for s in SCENARIO_ORDER:
        ms = [simulate_scenario(SCENARIOS[s], seed, jobs=jobs) for seed in seeds]
        agg = _aggregate(ms, s)
        agg["gate"] = evaluate(agg)
        per_scn[s] = agg

    env = dict(
        system=platform.system(),
        machine=platform.machine(),
        release=platform.release(),
        cpu=os.cpu_count(),
        python=platform.python_version(),
        numpy=np.__version__,
    )
    return dict(
        jobs=jobs,
        runs_per_job=RUNS_PER_JOB,
        seeds=list(seeds),
        image_kb=IMAGE_KB,
        image_blocks=IMAGE_BLOCKS,
        p_block_err=P_BLOCK_ERR,
        image_corrupt_pct=100.0 * image_corrupt_prob(),
        flash_write_ms=FLASH_WRITE_MS,
        flash_verify_ms=FLASH_VERIFY_MS,
        flash_retries=FLASH_RETRIES,
        discharge_mean_ms=DISCHARGE_MEAN_MS,
        discharge_sd_ms=DISCHARGE_SD_MS,
        off_ms=OFF_MS,
        boot_median_ms=BOOT_MEDIAN_MS,
        boot_sigma=BOOT_SIGMA,
        boot_timeout_ms=BOOT_TIMEOUT_MS,
        fixed_sleep_ms=FIXED_SLEEP_MS,
        boot_mean_ms=boot_mean_ms(),
        test_ms=TEST_MS,
        dtr_toggle_ms=DTR_TOGGLE_MS,
        soft_boot_ms=SOFT_BOOT_MS,
        usb_cycle_ms=USB_CYCLE_MS,
        usb_enum_mean_ms=USB_ENUM_MEAN_MS,
        limits=dict(LIMITS),
        env=env,
        scenarios=per_scn,
        gate={s: per_scn[s]["gate"] for s in SCENARIO_ORDER},
        sweeps=sweeps(seeds[0]),
    )


def main() -> None:  # pragma: no cover - CLI
    ap = argparse.ArgumentParser()
    ap.add_argument("--json")
    ap.add_argument("--seeds", type=int, default=3)
    ap.add_argument("--jobs", type=int, default=JOBS)
    args = ap.parse_args()

    rep = run(SEEDS[: args.seeds], jobs=args.jobs)
    if args.json:
        p = Path(args.json)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(rep, ensure_ascii=False, indent=1, default=str))

    print(
        f"jobs={rep['jobs']} runs/job={rep['runs_per_job']} seeds={rep['seeds']} "
        f"image={rep['image_kb']}KB×{rep['image_blocks']} blocks "
        f"corrupt={rep['image_corrupt_pct']:.2f}% flash={rep['flash_write_ms']:.0f}ms"
    )
    print(
        f"{'':3} {'시나리오':<18} {'콜드부트%':>9} {'래치%':>7} {'유출%':>7} {'타임아웃%':>9} "
        f"{'비GREEN%':>9} {'사이클s':>8}  gate"
    )
    for s in SCENARIO_ORDER:
        m = rep["scenarios"][s]
        g = m["gate"]
        print(
            f"{s:3} {m['label']:<18} {m['cold_boot_pct']:9.2f} {m['state_leak_pct']:7.1f} "
            f"{m['flash_escape_pct']:7.2f} {m['boot_timeout_pct']:9.2f} "
            f"{m['false_verdict_pct']:9.2f} {m['cycle_s']:8.1f}  {g['passed']}/6 red={g['red']}"
        )
    print(" verdict dist (GREEN / FLAKY / RED %)")
    for s in SCENARIO_ORDER:
        v = rep["scenarios"][s]["verdict_dist"]
        print(f"  {s}: {v['GREEN']:6.1f} / {v['FLAKY']:6.1f} / {v['RED']:6.1f}")
    sw = rep["sweeps"]
    print(" off sweep (cold boot fail %)")
    for e in sw["off"]:
        print(
            f"   off {e['off_ms']:>6.0f} ms  fail {e['cold_boot_pct']:7.2f} %  "
            f"(theory {e['theory_fail_pct']:7.2f})  GREEN {e['green_pct']:5.1f} %  "
            f"cycle {e['cycle_s']:5.1f} s"
        )
    print(" reset sweep (first run from dirty latch)")
    for e in sw["reset"]:
        print(
            f"   {e['key']:<10} {e['label']:<16} pass {e['first_run_pass_pct']:6.1f} %  "
            f"latency {e['latency_s']:5.2f} s"
        )
    print(" flash sweep")
    for e in sw["flash"]:
        print(
            f"   {e['label']:<12} escape {e['escape_pct']:6.2f} %  caught {e['caught_pct']:5.2f} %  "
            f"time {e['time_s']:5.2f} s"
        )
    print(" boot sweep")
    for e in sw["boot"]:
        print(
            f"   wait {e['wait_s']:>4.1f} s  fixed fail {e['fixed_fail_pct']:6.2f} %  "
            f"hs fail {e['handshake_fail_pct']:6.2f} %  fixed cycle {e['fixed_cycle_s']:5.1f} s  "
            f"hs cycle {e['handshake_cycle_s']:5.1f} s"
        )
    print(" repeat sweep")
    for ser in sw["repeat"]["series"]:
        row = "  ".join(f"N={r['n']}:{r['detect_pct']:5.1f}%" for r in ser["rows"])
        print(f"   p={ser['p']:.2f}  {row}")


if __name__ == "__main__":  # pragma: no cover
    main()
