"""리포트 생성기 — Day 7 시나리오 실행을 궤적·지연 분포·지표 표 한 장으로 묶는다.

시나리오 스위트(`tests/scenarios/*.robot`)는 "통과/실패"만 말한다. 같은 실행에서 **어떤 지표가
그 판정을 만들었는지**는 로그를 뒤져야 보인다 — 이 생성기는 그것을 한 장에 모은다.

입력은 시나리오와 같은 키워드 계층(`tests/keywords/RobotSimLibrary.py`)이다. 여기서 시나리오를
다시 구현하지 않고 키워드를 그대로 부르므로, 리포트의 숫자는 Day 7 스위트가 고정한 값과 같은
부품·같은 시간 규칙에서 나온다.

산출물 (기본 `reports/day8/`):

  1. `trajectory_comparison.png` — 기준선 vs 핸드오버 vs 드리프트의 x-y 궤적, x(t), 위치 오차
  2. `delay_histogram.png`      — `cmd_vel.delay_ms` 분포(지터 vs 핸드오버)와 mean/p95·타임아웃
  3. `report.md` / `report.html` — 핵심 QA 지표 요약(HTML 은 PNG 를 data URI 로 품는다)
  4. `metrics.json`             — 수집 원자료. `--metrics-in` 으로 시뮬 없이 다시 렌더할 수 있다

    python3 reports/generate_report.py
    python3 reports/generate_report.py --out /tmp/day8 --no-open
    python3 reports/generate_report.py --metrics-in reports/day8/metrics.json --out /tmp/day8

그림의 축 레이블은 ASCII 로 둔다 — CJK 폰트가 없는 CI 컨테이너에서도 같은 그림이 나오도록.
보고서 본문은 한국어다.
"""

from __future__ import annotations

import argparse
import base64
import html as html_mod
import json
import math
import statistics
import sys
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Callable, Sequence

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
_KEYWORDS_DIR = ROOT / "tests" / "keywords"
if str(_KEYWORDS_DIR) not in sys.path:  # RF 가 라이브러리를 부르는 방식과 같게 둔다
    sys.path.insert(0, str(_KEYWORDS_DIR))

from RobotSimLibrary import RobotSimLibrary  # noqa: E402

DEFAULT_OUT = ROOT / "reports" / "day8"

# 시나리오 조건 — `tests/resources/common.resource` 의 기본값과 같다(같은 조건 = 같은 지표).
WATCHDOG_S = 0.5
CONTROL_S = 0.02
HEARTBEAT_S = 0.1
BEAMS = 181
LINEAR_SPEED = 0.3
SEED = 0


# ────────────────────────────── 시나리오 정의 ──────────────────────────────
@dataclass(frozen=True)
class ScenarioSpec:
    """시나리오 1종 = Day 7 스위트 1개 + 같은 조건을 부르는 키워드 조합."""

    key: str
    title: str
    suite: str
    documented: str  # Day 7 스위트가 고정한 값(리포트의 대조 열)
    run: Callable[[RobotSimLibrary], None]


def _run_nominal(lib: RobotSimLibrary) -> None:
    lib.hold_velocity(LINEAR_SPEED, 4.0)


def _run_jitter(lib: RobotSimLibrary) -> None:
    # 02 스위트: 유실 0 인 지연 스파이크 두 겹(짧고 잦은 150 ms + 길고 드문 250 ms)
    lib.inject_burst_loss(period=1.0, length=0.5, first=0.6, loss=0.0, latency_ms=150.0)
    lib.inject_burst_loss(
        period=1.7, length=0.4, first=1.1, loss=0.0, latency_ms=250.0, jitter=0.05
    )
    lib.hold_velocity(LINEAR_SPEED, 5.0)
    lib.hold_velocity(LINEAR_SPEED, 0.5)  # 큐에 남은 지연 프레임을 흘려보내는 꼬리


def _run_handover(lib: RobotSimLibrary) -> None:
    # 03 스위트: 3 s 주기 · 0.8 s 단절 · 1.0 s 첫 스파이크 · 잔여 20 ms
    lib.inject_handover_spike(period=3.0, duration=0.8, first=1.0, residual_ms=20.0)
    lib.hold_velocity(LINEAR_SPEED, 4.0)


def _run_burst(lib: RobotSimLibrary) -> None:
    # 04 스위트: 1.5 s 주기 · 0.6 s 버스트 · 유실 100 %
    lib.inject_burst_loss(period=1.5, length=0.6, first=0.5, loss=1.0)
    lib.hold_velocity(LINEAR_SPEED, 4.0)


def _run_drift(lib: RobotSimLibrary) -> None:
    # 05 스위트: 엔코더 20 mm/s + yaw 10 mrad/s
    lib.inject_sensor_drift(odom_mmps=20.0, yaw_mradps=10.0)
    lib.hold_velocity(LINEAR_SPEED, 4.0)


SCENARIOS: tuple[ScenarioSpec, ...] = (
    ScenarioSpec(
        key="nominal",
        title="기준선 — 정상 주행",
        suite="tests/scenarios/01_nominal_drive.robot",
        documented="1.1686 m · 간격 100 ms · 정지 0 · odom 오차 ≤ 23 mm",
        run=_run_nominal,
    ),
    ScenarioSpec(
        key="jitter",
        title="지연·지터 — 느린 링크",
        suite="tests/scenarios/02_latency_jitter.robot",
        documented="55/55 · 간격 360 ms · 평균 125 / p95 400 ms · 정지 0",
        run=_run_jitter,
    ),
    ScenarioSpec(
        key="handover",
        title="핸드오버 스파이크 — 오탐 정지",
        suite="tests/scenarios/03_handover_spike.robot",
        documented="40/40 · 간격 900 ms · batch 8 · 정지 1 · 1.0626 m",
        run=_run_handover,
    ),
    ScenarioSpec(
        key="burst",
        title="RF 버스트 유실 — 연속 길이",
        suite="tests/scenarios/04_burst_loss.robot",
        documented="연속 6 · 유실 42.5 % · 간격 700 ms · 정지 3 · 1.017 m",
        run=_run_burst,
    ),
    ScenarioSpec(
        key="drift",
        title="센서 드리프트 — 조용한 이탈",
        suite="tests/scenarios/05_sensor_noise_recovery.robot",
        documented="odom rms 46.4 / 최대 80.0 mm · 정지 0 · 1.1686 m",
        run=_run_drift,
    ),
)
SPEC_BY_KEY = {spec.key: spec for spec in SCENARIOS}


# ────────────────────────────── 수집 ──────────────────────────────
@dataclass
class RunRecord:
    """시나리오 1회 실행의 지표 + 시계열(리포트가 읽는 전부)."""

    key: str
    title: str
    suite: str
    documented: str
    metrics: dict[str, object]
    samples: list[dict[str, float]] = field(
        default_factory=list
    )  # t, x, y, odom, faulty, cmd
    delays_ms: list[float] = field(default_factory=list)  # cmd_vel 도착 지연(프레임별)

    def to_json(self) -> dict[str, object]:
        return {
            "key": self.key,
            "title": self.title,
            "suite": self.suite,
            "documented": self.documented,
            "metrics": self.metrics,
            "samples": self.samples,
            "delays_ms": self.delays_ms,
        }

    @classmethod
    def from_json(cls, payload: dict[str, object]) -> "RunRecord":
        missing = [name for name in ("key", "metrics") if name not in payload]
        if missing:
            raise ValueError(f"metrics.json 레코드에 {', '.join(missing)} 가 없습니다")
        key = str(payload["key"])
        spec = SPEC_BY_KEY.get(key)
        return cls(
            key=key,
            title=str(payload.get("title") or (spec.title if spec else key)),
            suite=str(payload.get("suite") or (spec.suite if spec else "")),
            documented=str(
                payload.get("documented") or (spec.documented if spec else "")
            ),
            metrics=dict(payload["metrics"]),  # type: ignore[arg-type]
            samples=list(payload.get("samples") or []),  # type: ignore[arg-type]
            delays_ms=[float(v) for v in (payload.get("delays_ms") or [])],  # type: ignore[union-attr]
        )


def capture_scenario(
    spec: ScenarioSpec,
    *,
    seed: int = SEED,
    watchdog_s: float = WATCHDOG_S,
) -> RunRecord:
    """시나리오 1종을 키워드 계층으로 실행하고 지표·시계열을 모은다.

    `Stop Robot Sim` 은 지표를 반환하며 세션을 끝내므로, 시계열은 그 전에 읽어 둔다.
    """
    lib = RobotSimLibrary()
    lib.start_robot_sim(
        watchdog_timeout=watchdog_s,
        control_period=CONTROL_S,
        beams=BEAMS,
        heartbeat=HEARTBEAT_S,
        seed=seed,
    )
    session = lib.session
    if session is None:  # pragma: no cover - start 가 보장하지만 계약을 명시한다
        raise RuntimeError("시뮬 세션이 시작되지 않았습니다")
    try:
        spec.run(lib)
        metrics = session.metrics()
        # 주입 후 도착한 /odom 프레임(stamp 기준) — 시나리오가 재는 odom_noise 와 같은 쌍이다.
        injected = {round(frame.stamp, 6): frame for frame in session.inner.odom}
        samples = []
        for result in session.results:
            sample = result.sample
            published = result.odom
            faulty = (
                injected.get(round(published.stamp, 6))
                if published is not None
                else None
            )
            samples.append(
                {
                    "t": round(result.t, 3),
                    "x": round(sample.x, 4),
                    "y": round(sample.y, 4),
                    "odom_x": round(sample.odom_x, 4),
                    "odom_y": round(sample.odom_y, 4),
                    "faulty_x": round(faulty.x, 4)
                    if faulty is not None
                    else round(sample.odom_x, 4),
                    "faulty_y": round(faulty.y, 4)
                    if faulty is not None
                    else round(sample.odom_y, 4),
                    "injected_mm": (
                        round(
                            math.hypot(faulty.x - published.x, faulty.y - published.y)
                            * 1000.0,
                            2,
                        )
                        if faulty is not None and published is not None
                        else 0.0
                    ),
                    "cmd": round(result.command.linear_x, 4),
                }
            )
        stats = session.injector.stats["cmd_vel"]
        delays = [round(d * 1000.0, 2) for d in stats.delays]
    finally:
        lib.stop_robot_sim()
    return RunRecord(
        key=spec.key,
        title=spec.title,
        suite=spec.suite,
        documented=spec.documented,
        metrics=metrics,
        samples=samples,
        delays_ms=delays,
    )


def collect(
    *, seed: int = SEED, specs: Sequence[ScenarioSpec] = SCENARIOS
) -> list[RunRecord]:
    """다섯 시나리오를 순서대로 실행한다(시나리오당 4~6 s 시뮬레이션)."""
    return [capture_scenario(spec, seed=seed) for spec in specs]


# ────────────────────────────── 지표 접근 ──────────────────────────────
def percentile(values: Sequence[float], q: float) -> float | None:
    """최근접 순위 분위수(빈 리스트면 None) — 다른 스크립트의 p95 정의와 같다."""
    if not values:
        return None
    ordered = sorted(values)
    index = min(len(ordered) - 1, max(0, int(round(q * (len(ordered) - 1)))))
    return ordered[index]


def _cmd(record: RunRecord) -> dict[str, object]:
    return record.metrics.get("cmd_vel", {})  # type: ignore[return-value]


def _num(value: object) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        number = float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None
    return None if math.isnan(number) else number


def summary_row(record: RunRecord) -> dict[str, object]:
    """리포트 표 한 줄 — 지표 dict 에서 필요한 값만 꺼낸다(없으면 None)."""
    cmd = _cmd(record)
    gap = cmd.get("arrival_gap_ms", {}) or {}
    delay = cmd.get("delay_ms", {}) or {}
    noise = record.metrics.get("odom_noise", {}) or {}
    return {
        "key": record.key,
        "title": record.title,
        "trips": record.metrics.get("watchdog_trips"),
        "gap_max_ms": _num(gap.get("max")),  # type: ignore[union-attr]
        "streak": cmd.get("max_drop_streak"),
        "batch": cmd.get("max_batch"),
        "loss_pct": _num(cmd.get("loss_pct")),
        "delay_mean_ms": _num(delay.get("mean")),  # type: ignore[union-attr]
        "delay_p95_ms": _num(delay.get("p95")),  # type: ignore[union-attr]
        "odom_rms_mm": (lambda v: None if v is None else v * 1000.0)(
            _num(noise.get("rms_m"))
        ),  # type: ignore[union-attr]
        "odom_max_mm": (lambda v: None if v is None else v * 1000.0)(
            _num(noise.get("max_m"))
        ),  # type: ignore[union-attr]
        "distance_m": _num(record.metrics.get("distance_m")),
        "final_x_m": _num(record.metrics.get("final_x_m")),
        "state_sequence": record.metrics.get("state_sequence_text")
        or " → ".join(record.metrics.get("state_sequence") or []),  # type: ignore[arg-type]
    }


def _fmt_ms(value: float | None) -> str:
    return "–" if value is None else f"{value:.0f} ms"


def _fmt_mm(value: float | None) -> str:
    return "–" if value is None else f"{value:.1f} mm"


def _fmt_m(value: float | None, digits: int = 4) -> str:
    return "–" if value is None else f"{value:.{digits}f} m"


# ────────────────────────────── 그림 ──────────────────────────────
_TRAJECTORY_KEYS = ("nominal", "handover", "drift")


def plot_trajectories(records: Sequence[RunRecord], path: Path) -> Path:
    """x-y 궤적(왼쪽 위) · 위치 x(t)(오른쪽 위) · 위치 오차(t)(아래) 비교."""
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    by_key = {r.key: r for r in records}
    chosen = [by_key[k] for k in _TRAJECTORY_KEYS if k in by_key]
    if not chosen:
        raise ValueError(f"궤적 비교에는 {_TRAJECTORY_KEYS} 중 최소 하나가 필요합니다")

    colors = {"nominal": "#2f6db5", "handover": "#c0392b", "drift": "#2e8b57"}
    ink, grey = "#1f2430", "#7f8794"

    fig = plt.figure(figsize=(11.5, 8.2), dpi=170)
    grid = fig.add_gridspec(
        2,
        2,
        height_ratios=[1.0, 1.05],
        width_ratios=[1.0, 1.25],
        hspace=0.32,
        wspace=0.22,
    )
    ax_map = fig.add_subplot(grid[0, 0])
    ax_x = fig.add_subplot(grid[0, 1])
    ax_err = fig.add_subplot(grid[1, :])

    for record in chosen:
        color = colors.get(record.key, ink)
        xs = [s["x"] for s in record.samples]
        ys = [s["y"] for s in record.samples]
        odom_x = [s.get("faulty_x", s["odom_x"]) for s in record.samples]
        odom_y = [s.get("faulty_y", s["odom_y"]) for s in record.samples]
        ts = [s["t"] for s in record.samples]
        errors_mm = [
            s.get(
                "injected_mm",
                math.hypot(s["odom_x"] - s["x"], s["odom_y"] - s["y"]) * 1000.0,
            )
            for s in record.samples
        ]
        label = f"{record.key} (truth {xs[-1]:.3f} m)"

        ax_map.plot(xs, ys, color=color, linewidth=1.8, label=label)
        ax_map.plot(
            odom_x, odom_y, color=color, linewidth=1.1, linestyle="--", alpha=0.75
        )
        ax_x.plot(ts, xs, color=color, linewidth=1.8, label=record.key)
        ax_x.plot(ts, odom_x, color=color, linewidth=1.0, linestyle="--", alpha=0.75)
        ax_err.plot(ts, errors_mm, color=color, linewidth=1.8, label=record.key)

    ax_map.set_title(
        "x-y endpoint zoom (solid truth, dashed /odom)", fontsize=10.5, loc="left"
    )
    ax_map.set_xlabel("x (m)", fontsize=9.2)
    ax_map.set_ylabel("y (m)", fontsize=9.2)
    ax_map.set_xlim(
        0.95, 1.32
    )  # 정지선이 아니라 '도착점'이 궁금하다 — 세 실행의 끝이 여기서 갈린다
    ax_map.set_ylim(-0.02, 0.02)
    ax_map.axhline(0.0, color="#e6eaf1", linewidth=0.8, zorder=0)
    ax_map.legend(fontsize=8.0, frameon=False, loc="upper left")
    ax_map.grid(color="#eef1f6", linewidth=0.8)
    ax_map.set_axisbelow(True)
    for spine in ("top", "right"):
        ax_map.spines[spine].set_visible(False)

    ax_x.set_title("x(t): truth vs /odom", fontsize=10.5, loc="left")
    ax_x.set_xlabel("simulation time (s)", fontsize=9.2)
    ax_x.set_ylabel("x (m)", fontsize=9.2)
    ax_x.legend(fontsize=8.0, frameon=False, loc="upper left")
    ax_x.grid(color="#eef1f6", linewidth=0.8)
    ax_x.set_axisbelow(True)
    for spine in ("top", "right"):
        ax_x.spines[spine].set_visible(False)

    ax_err.set_title(
        "injected odometry bias |/odom_faulty − /odom| (mm) — what the fault added",
        fontsize=10.5,
        loc="left",
    )
    ax_err.set_xlabel("simulation time (s)", fontsize=9.2)
    ax_err.set_ylabel("error (mm)", fontsize=9.2)
    ax_err.legend(fontsize=8.2, frameon=False, loc="upper left")
    ax_err.grid(axis="y", color="#eef1f6", linewidth=0.8)
    ax_err.set_axisbelow(True)
    for spine in ("top", "right"):
        ax_err.spines[spine].set_visible(False)

    drift = by_key.get("drift")
    if drift is not None and drift.samples:
        bias = [s.get("injected_mm", 0.0) for s in drift.samples]
        rms = math.sqrt(statistics.fmean([v * v for v in bias])) if bias else 0.0
        ax_err.text(
            0.42,
            0.93,
            f"drift: {rms:.1f} mm rms · {max(bias):.1f} mm peak · 0 safety stops",
            transform=ax_err.transAxes,
            fontsize=8.8,
            color=colors["drift"],
        )
    handover = by_key.get("handover")
    if handover is not None and handover.samples:
        ax_x.annotate(
            f"handover ends {handover.samples[-1]['x']:.3f} m",
            xy=(handover.samples[-1]["t"], handover.samples[-1]["x"]),
            xytext=(handover.samples[-1]["t"] - 2.8, handover.samples[-1]["x"] - 0.18),
            fontsize=8.8,
            color=colors["handover"],
            arrowprops=dict(arrowstyle="->", color=colors["handover"], linewidth=1.0),
        )
    ax_err.text(
        0.995,
        0.06,
        "straight-line course: y stays 0, so the map view is a distance ruler",
        transform=ax_err.transAxes,
        ha="right",
        fontsize=8.2,
        color=grey,
    )

    fig.suptitle(
        "Trajectory comparison — same command (0.3 m/s, 4 s), three different outcomes",
        fontsize=12.2,
        color=ink,
        x=0.012,
        ha="left",
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(path, bbox_inches="tight", facecolor="white")
    plt.close(fig)
    return path


def plot_delay_histogram(
    records: Sequence[RunRecord], path: Path, *, watchdog_ms: float = 500.0
) -> Path:
    """`cmd_vel.delay_ms` 분포 — 지터 vs 핸드오버, mean/p95·Watchdog 타임아웃 표시."""
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    by_key = {r.key: r for r in records}
    series = [
        (key, by_key[key])
        for key in ("jitter", "handover")
        if key in by_key and by_key[key].delays_ms
    ]
    if not series:
        raise ValueError(
            "지연 히스토그램에는 jitter 또는 handover 의 지연 표본이 필요합니다"
        )

    colors = {"jitter": "#2f6db5", "handover": "#c0392b"}
    ink, grey, red = "#1f2430", "#7f8794", "#c0392b"
    all_delays = [d for _, r in series for d in r.delays_ms]
    upper = max(max(all_delays), watchdog_ms) * 1.05
    bins = [i * (upper / 40.0) for i in range(41)]

    fig, ax = plt.subplots(figsize=(9.6, 4.6), dpi=170)
    for key, record in series:
        color = colors.get(key, ink)
        mean = statistics.fmean(record.delays_ms)
        p95 = percentile(record.delays_ms, 0.95) or 0.0
        ax.hist(
            record.delays_ms,
            bins=bins,
            histtype="stepfilled",
            alpha=0.42,
            color=color,
            edgecolor=color,
            linewidth=1.2,
            label=f"{key} · n={len(record.delays_ms)}",
        )
        ax.axvline(mean, color=color, linestyle=":", linewidth=1.5)
        ax.axvline(p95, color=color, linestyle="--", linewidth=1.5)
        ax.text(
            p95,
            ax.get_ylim()[1] * (0.94 if key == "handover" else 0.84),
            f"  p95 {p95:.0f} ms",
            color=color,
            fontsize=8.8,
            ha="left",
            bbox=dict(
                boxstyle="round,pad=0.18",
                facecolor="white",
                edgecolor="none",
                alpha=0.85,
            ),
        )
        ax.text(
            mean,
            ax.get_ylim()[1] * (0.86 if key == "handover" else 0.74),
            f"  mean {mean:.0f} ms",
            color=color,
            fontsize=8.4,
            ha="left",
            bbox=dict(
                boxstyle="round,pad=0.18",
                facecolor="white",
                edgecolor="none",
                alpha=0.85,
            ),
        )

    ax.axvline(watchdog_ms, color=red, linewidth=1.4, alpha=0.9)
    ax.text(
        watchdog_ms,
        ax.get_ylim()[1] * 0.55,
        f"  watchdog {watchdog_ms:g} ms",
        color=red,
        fontsize=9.0,
    )
    ax.set_title(
        "cmd_vel per-frame delay — jitter never crosses the timeout, handover does",
        fontsize=10.8,
        loc="left",
        color=ink,
    )
    ax.set_xlabel("arrival delay after send (ms)", fontsize=9.4)
    ax.set_ylabel("frames", fontsize=9.4)
    ax.set_xlim(0, upper)
    ax.legend(
        fontsize=8.6,
        loc="upper center",
        frameon=True,
        facecolor="white",
        edgecolor="none",
        framealpha=0.9,
    )
    ax.grid(axis="y", color="#eef1f6", linewidth=0.8)
    ax.set_axisbelow(True)
    for spine in ("top", "right"):
        ax.spines[spine].set_visible(False)
    ax.text(
        0.995,
        0.62,
        "dotted = mean · dashed = p95",
        transform=ax.transAxes,
        ha="right",
        fontsize=8.0,
        color=grey,
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    fig.tight_layout()
    fig.savefig(path, bbox_inches="tight", facecolor="white")
    plt.close(fig)
    return path


# ────────────────────────────── 보고서 ──────────────────────────────
@dataclass
class ReportData:
    """보고서 렌더에 필요한 전부 — 수집 결과와 실행 환경."""

    records: list[RunRecord]
    generated_at: str
    seed: int
    watchdog_ms: float
    control_ms: float
    heartbeat_ms: float
    revision: str = ""

    @property
    def rows(self) -> list[dict[str, object]]:
        return [summary_row(record) for record in self.records]

    def by_key(self, key: str) -> RunRecord | None:
        return next((r for r in self.records if r.key == key), None)


def _overview_table(data: ReportData) -> str:
    lines = [
        "| # | 시나리오 | 안전정지 | 최대 도착 간격 | 연속 유실 | 지연 p95 | odom 오차 rms | 이동 거리 | 상태 이력 |",
        "|---|---|---:|---:|---:|---:|---:|---:|---|",
    ]
    for index, row in enumerate(data.rows, start=1):
        lines.append(
            f"| {index} | {row['title']} | {row['trips']}회 | {_fmt_ms(row['gap_max_ms'])} | "  # type: ignore[arg-type]
            f"{row['streak']} | {_fmt_ms(row['delay_p95_ms'])} | {_fmt_mm(row['odom_rms_mm'])} | "  # type: ignore[arg-type]
            f"{_fmt_m(row['distance_m'])} | `{row['state_sequence']}` |"  # type: ignore[arg-type]
        )
    return "\n".join(lines)


def _detail_table(record: RunRecord) -> str:
    row = summary_row(record)
    metrics = record.metrics
    cmd = _cmd(record)
    pair = [
        ("안전정지 (watchdog_trips)", f"{row['trips']}회"),
        ("상태 이력", f"`{row['state_sequence']}`"),
        ("최대 도착 간격", _fmt_ms(row["gap_max_ms"])),  # type: ignore[arg-type]
        ("도착 / 송신", f"{cmd.get('delivered')} / {cmd.get('sent')}"),
        ("유실률", f"{row['loss_pct']:.1f} %" if row["loss_pct"] is not None else "–"),
        ("최대 연속 유실 (max_drop_streak)", f"{row['streak']} 프레임"),
        ("재결합 몰림 (max_batch)", f"{row['batch']} 프레임"),
        ("재정렬", f"{cmd.get('reordered')} 건"),
        (
            "지연 mean / p95 / max",
            f"{_fmt_ms(row['delay_mean_ms'])} / {_fmt_ms(row['delay_p95_ms'])} / "  # type: ignore[arg-type]
            f"{_fmt_ms(_num((cmd.get('delay_ms') or {}).get('max')))}",
        ),
        (
            "odom 주입 오차 rms / max",
            f"{_fmt_mm(row['odom_rms_mm'])} / {_fmt_mm(row['odom_max_mm'])}",
        ),  # type: ignore[arg-type]
        (
            "정답 대비 /odom 최대 오차",
            _fmt_mm(
                (lambda v: None if v is None else v * 1000.0)(
                    _num(metrics.get("odom_error_max_m"))
                )
            ),
        ),
        (
            "이동 거리 / 최종 x",
            f"{_fmt_m(row['distance_m'])} / {_fmt_m(row['final_x_m'])}",
        ),  # type: ignore[arg-type]
    ]
    lines = ["| 지표 | 측정 |", "|---|---|"]
    lines += [f"| {name} | {value} |" for name, value in pair]
    return "\n".join(lines)


def _trajectory_numbers(data: ReportData) -> str:
    bullets: list[str] = []
    for key in _TRAJECTORY_KEYS:
        record = data.by_key(key)
        if record is None or not record.samples:
            continue
        first, last = record.samples[0], record.samples[-1]
        bias_mm = [s.get("injected_mm", 0.0) for s in record.samples]
        rms_mm = (
            math.sqrt(statistics.fmean([v * v for v in bias_mm])) if bias_mm else 0.0
        )
        bullets.append(
            f"- **{record.title}** — 정답 도착 {last['x']:.4f} m, /odom 이 아는 도착 {last['odom_x']:.4f} m, "
            f"주입 바이어스 rms {rms_mm:.1f} mm · 최대 {max(bias_mm):.1f} mm "
            f"({len(record.samples)} 틱)"
        )
    return "\n".join(bullets)


def _delay_numbers(data: ReportData) -> str:
    jitter = data.by_key("jitter")
    handover = data.by_key("handover")
    lines: list[str] = []
    if jitter is not None and jitter.delays_ms:
        rows = summary_row(jitter)
        lines.append(
            f"- **지터(02)** — 평균 {_fmt_ms(rows['delay_mean_ms'])}, p95 {_fmt_ms(rows['delay_p95_ms'])}, "  # type: ignore[arg-type]
            f"최대 {_fmt_ms(percentile(jitter.delays_ms, 1.0))}, 최대 도착 간격 {_fmt_ms(rows['gap_max_ms'])}, "  # type: ignore[arg-type]
            f"안전정지 {rows['trips']}회"
        )
    if handover is not None and handover.delays_ms:
        rows = summary_row(handover)
        lines.append(
            f"- **핸드오버(03)** — 평균 {_fmt_ms(rows['delay_mean_ms'])}, p95 {_fmt_ms(rows['delay_p95_ms'])}, "  # type: ignore[arg-type]
            f"최대 {_fmt_ms(percentile(handover.delays_ms, 1.0))}, 최대 도착 간격 {_fmt_ms(rows['gap_max_ms'])}, "  # type: ignore[arg-type]
            f"안전정지 {rows['trips']}회"
        )
    if (
        jitter is not None
        and handover is not None
        and jitter.delays_ms
        and handover.delays_ms
    ):
        mean_j = statistics.fmean(jitter.delays_ms)
        mean_h = statistics.fmean(handover.delays_ms)
        p95_j = percentile(jitter.delays_ms, 0.95) or 0.0
        p95_h = percentile(handover.delays_ms, 0.95) or 0.0
        verdict = (
            "정지를 가른 것은 평균이 아니라 꼬리다."
            if mean_h <= mean_j and p95_h > p95_j
            else "평균과 꼬리가 같은 방향을 가리킨다."
        )
        lines.append(
            f"> 평균은 지터 {mean_j:.0f} ms vs 핸드오버 {mean_h:.0f} ms, p95 는 {p95_j:.0f} ms vs "
            f"{p95_h:.0f} ms — {verdict} 평균 지연만 보는 SLO 는 핸드오버를 통과시킨다."
        )
    return "\n".join(lines)


def _lost_distance(data: ReportData) -> str:
    """오탐 정지가 앗아간 거리 — 기준선 대비(숫자를 문장에 손으로 적지 않는다)."""
    baseline, handover = data.by_key("nominal"), data.by_key("handover")
    if baseline is None or handover is None:
        return "정지한 시간만큼의 거리"
    base_m = summary_row(baseline)["distance_m"]
    hand_m = summary_row(handover)["distance_m"]
    if base_m is None or hand_m is None:
        return "정지한 시간만큼의 거리"
    return f"{(float(base_m) - float(hand_m)) * 1000:.0f} mm"


def render_markdown(data: ReportData, images: dict[str, str] | None = None) -> str:
    """보고서 본문(Markdown). `images` 는 캡션 → 상대 경로."""
    images = images or {
        "trajectory": "trajectory_comparison.png",
        "delay": "delay_histogram.png",
    }
    meta_line = (
        f"생성 {data.generated_at} · 시드 {data.seed} · Watchdog {data.watchdog_ms:g} ms · "
        f"제어 {data.control_ms:g} ms · 하트비트 {data.heartbeat_ms:g} ms"
    )
    if data.revision:
        meta_line += f" · 커밋 `{data.revision}`"

    parts = [
        "# 링크 장애 QA 리포트 — 시나리오 5종",
        "",
        meta_line,
        "",
        "Day 7 시나리오 5종을 같은 키워드 계층(`tests/keywords/RobotSimLibrary.py`)으로 다시 돌리고, "
        "그 실행에서 **어떤 지표가 판정을 만들었는지**를 궤적·지연 분포·지표 표로 묶었다. "
        "스위트는 통과/실패만 말한다 — 이 리포트는 그 사이의 숫자를 보여 준다.",
        "",
        "## 한눈에",
        "",
        _overview_table(data),
        "",
        "읽는 법:",
        "",
        "- 안전정지 0회가 안전을 뜻하지 않는다 — 드리프트(05)는 한 번도 멈추지 않고 지도에서 벗어난다.",
        "- 40/40 전달이 정지를 막지 않는다 — 핸드오버(03)는 유실 0 % 인데 멈춘다.",
        "- 유실률이 위험을 정하지 않는다 — 버스트(04)는 같은 100 % 유실에서 연속 길이가 결과를 가른다.",
        "",
        "## 1. 궤적 비교 — 같은 4 초, 다른 도착점",
        "",
        f"![주행 궤적 비교]({images['trajectory']})",
        "",
        _trajectory_numbers(data),
        "",
        f"세 실행 모두 제어기는 같은 명령(0.3 m/s · 4 s)을 보냈다. 차이는 링크와 센서가 만든 것이다. "
        f"핸드오버는 오탐 정지로 같은 4 초 기준선보다 {_lost_distance(data)} 덜 갔고, 드리프트는 물리적으로는 기준선과 같지만 "
        f"`/odom` 이 지도 위에서 앞서 나간다 — 같은 시간에 로봇이 두 곳에 있는 셈이다.",
        "",
        "## 2. 지연 분포 — 오탐은 어디서 갈리는가",
        "",
        f"![지연 히스토그램]({images['delay']})",
        "",
        _delay_numbers(data),
        "",
        "핸드오버의 지연은 끊긴 구간이 끝날 때 **한꺼번에** 도착한 프레임들이다. 그래서 분포의 오른쪽 "
        "꼬리가 0.5 s 타임아웃을 넘고, 그 순간 Watchdog 은 '명령이 끊겼다'고 읽는다. 전달률 100 % 인 "
        "링크에서 나는 정지다.",
        "",
        "## 3. 시나리오별 지표",
        "",
    ]
    for record in data.records:
        parts += [
            f"### {record.title}",
            "",
            f"`{record.suite}` · Day 7 스위트 기록: {record.documented}",
            "",
            _detail_table(record),
            "",
        ]
    parts += [
        "## 재현",
        "",
        "```bash",
        "python3 reports/generate_report.py          # 수집 → reports/day8/",
        "python3 -m robot tests                      # 같은 조건의 판정 스위트",
        "python3 experiments/gate.py                 # 확률 게이트(시드 묶음)",
        "```",
        "",
        "## 한계",
        "",
        "- 헤드리스 MuJoCo 폐루프만 돈다 — ROS2 노드·실기 토픽 지연(rclpy)은 이 리포트 범위 밖이다.",
        "- 같은 커밋·같은 MuJoCo 버전·같은 시드에서만 비트 단위로 재현된다(난수 스트림은 시드 고정).",
        "- 판정 임계값은 스위트와 실험 스크립트에 있고, 이 생성기는 판정하지 않는다 — 여기 숫자는 사실이다.",
        "",
    ]
    return "\n".join(parts)


_CSS = """
:root { color-scheme: light; }
body { margin: 0; padding: 48px 24px 80px; background: #f6f7f9; color: #1f2430;
       font-family: -apple-system, BlinkMacSystemFont, "Apple SD Gothic Neo", "Noto Sans KR",
                    "Malgun Gothic", "Segoe UI", sans-serif; line-height: 1.65; }
main { max-width: 1080px; margin: 0 auto; background: #fff; padding: 44px 52px 60px;
       border-radius: 14px; box-shadow: 0 1px 3px rgba(20, 30, 50, .07), 0 12px 32px rgba(20, 30, 50, .05); }
h1 { font-size: 1.72rem; margin: 0 0 8px; letter-spacing: -0.01em; }
h2 { font-size: 1.22rem; margin: 44px 0 12px; padding-bottom: 8px; border-bottom: 1px solid #eef1f6; }
h3 { font-size: 1.02rem; margin: 30px 0 8px; }
p.meta { color: #7f8794; font-size: .86rem; margin: 0 0 28px; }
p { margin: 10px 0; }
code { background: #f2f4f8; padding: 1px 5px; border-radius: 4px; font-size: .88em; }
table { border-collapse: collapse; width: 100%; margin: 14px 0 10px; font-size: .86rem; }
th, td { border-bottom: 1px solid #eef1f6; padding: 7px 9px; text-align: left; vertical-align: top; }
th { background: #fafbfd; font-weight: 600; color: #3a4252; }
td:nth-child(n+3), th:nth-child(n+3) { text-align: right; white-space: nowrap; }
/* the last column (state sequence) stays left-aligned */
td:last-child, th:last-child { text-align: left; }
tr:hover td { background: #fcfdff; }
img { width: 100%; height: auto; border: 1px solid #eef1f6; border-radius: 10px; margin: 8px 0 14px; }
blockquote { margin: 14px 0; padding: 10px 16px; background: #f7f9fc; border-left: 3px solid #2f6db5; color: #33405a; }
ul { margin: 8px 0 8px 18px; padding: 0; }
li { margin: 4px 0; }
pre { background: #f7f8fb; border: 1px solid #eef1f6; border-radius: 8px; padding: 12px 14px; overflow-x: auto; }
pre code { background: none; padding: 0; }
.note { color: #7f8794; font-size: .84rem; }
"""


def _md_inline(text: str) -> str:
    """아주 작은 인라인 변환 — `code` 와 **강조** 만(보고서 본문이 우리가 쓴 것이라 규칙이 좁다)."""
    escaped = html_mod.escape(text)
    import re

    escaped = re.sub(r"`([^`]+)`", r"<code>\1</code>", escaped)
    escaped = re.sub(r"\*\*([^*]+)\*\*", r"<strong>\1</strong>", escaped)
    return escaped


def _md_to_html(markdown: str, image_uris: dict[str, str]) -> str:
    """보고서 Markdown(우리 포맷)을 HTML 로 — 표·목록·인용·코드블록·이미지."""
    import re

    out: list[str] = []
    lines = markdown.splitlines()
    index = 0
    in_list = False

    def _close_list() -> None:
        nonlocal in_list
        if in_list:
            out.append("</ul>")
            in_list = False

    while index < len(lines):
        line = lines[index]
        stripped = line.strip()

        if stripped.startswith("```"):
            block: list[str] = []
            index += 1
            while index < len(lines) and not lines[index].strip().startswith("```"):
                block.append(lines[index])
                index += 1
            index += 1
            out.append(
                "<pre><code>" + html_mod.escape("\n".join(block)) + "</code></pre>"
            )
            continue

        if not stripped:
            if in_list:
                out.append("</ul>")
                in_list = False
            index += 1
            continue

        if stripped.startswith("!["):
            _close_list()
            match = re.match(r"!\[([^\]]*)\]\(([^)]+)\)", stripped)
            if match:
                caption, src = match.group(1), match.group(2)
                uri = image_uris.get(src, src)
                out.append(
                    f'<img src="{html_mod.escape(uri)}" alt="{html_mod.escape(caption)}">'
                )
                index += 1
                continue

        if stripped.startswith("|"):
            _close_list()
            rows: list[str] = []
            while index < len(lines) and lines[index].strip().startswith("|"):
                rows.append(lines[index].strip())
                index += 1
            out.append(_html_table(rows))
            continue

        if stripped.startswith("> "):
            _close_list()
            quote: list[str] = []
            while index < len(lines) and lines[index].strip().startswith("> "):
                quote.append(lines[index].strip()[2:])
                index += 1
            out.append("<blockquote>" + _md_inline(" ".join(quote)) + "</blockquote>")
            continue

        heading = re.match(r"^(#{1,4})\s+(.*)$", stripped)
        if heading:
            _close_list()
            level = len(heading.group(1))
            out.append(f"<h{level}>{_md_inline(heading.group(2))}</h{level}>")
            index += 1
            continue

        if stripped.startswith("- "):
            if not in_list:
                out.append("<ul>")
                in_list = True
            out.append("<li>" + _md_inline(stripped[2:]) + "</li>")
            index += 1
            continue

        if in_list:
            out.append("</ul>")
            in_list = False
        out.append("<p>" + _md_inline(stripped) + "</p>")
        index += 1

    if in_list:
        out.append("</ul>")
    return "\n".join(out)


def _html_table(rows: Sequence[str]) -> str:
    cells = [[cell.strip() for cell in row.strip("|").split("|")] for row in rows]
    if len(cells) >= 2 and all(set(cell) <= set("-: ") for cell in cells[1]):
        header, body = cells[0], cells[2:]
    else:
        header, body = cells[0], cells[1:]
    head = "".join(f"<th>{_md_inline(cell)}</th>" for cell in header)
    body_html = "".join(
        "<tr>" + "".join(f"<td>{_md_inline(cell)}</td>" for cell in row) + "</tr>"
        for row in body
    )
    return f"<table><thead><tr>{head}</tr></thead><tbody>{body_html}</tbody></table>"


def render_html(markdown: str, image_uris: dict[str, str], *, title: str) -> str:
    """자립형 HTML — PNG 를 data URI 로 품어 한 파일로 공유할 수 있게 한다."""
    body = _md_to_html(markdown, image_uris)
    return (
        '<!doctype html>\n<html lang="ko">\n<head>\n<meta charset="utf-8">\n'
        f"<title>{html_mod.escape(title)}</title>\n<style>{_CSS}</style>\n</head>\n<body>\n"
        f"<main>\n{body}\n</main>\n</body>\n</html>\n"
    )


# ────────────────────────────── 실행 ──────────────────────────────
def _git_revision() -> str:
    import subprocess

    try:
        return subprocess.run(
            ["git", "-C", str(ROOT), "rev-parse", "--short", "HEAD"],
            capture_output=True,
            text=True,
            timeout=5,
            check=True,
        ).stdout.strip()
    except Exception:  # pragma: no cover - git 없는 배포본
        return ""


def build_report(
    records: Sequence[RunRecord],
    outdir: Path,
    *,
    seed: int = SEED,
    watchdog_ms: float = WATCHDOG_S * 1000.0,
    generated_at: str | None = None,
    write_metrics: bool = True,
) -> dict[str, Path]:
    """수집 결과 → PNG 2종 · report.md · report.html · metrics.json."""
    outdir = Path(outdir)
    outdir.mkdir(parents=True, exist_ok=True)
    data = ReportData(
        records=list(records),
        generated_at=generated_at or datetime.now().strftime("%Y-%m-%d %H:%M"),
        seed=seed,
        watchdog_ms=watchdog_ms,
        control_ms=CONTROL_S * 1000.0,
        heartbeat_ms=HEARTBEAT_S * 1000.0,
        revision=_git_revision(),
    )

    paths = {
        "trajectory": outdir / "trajectory_comparison.png",
        "delay": outdir / "delay_histogram.png",
        "markdown": outdir / "report.md",
        "html": outdir / "report.html",
    }
    plot_trajectories(records, paths["trajectory"])
    plot_delay_histogram(records, paths["delay"], watchdog_ms=watchdog_ms)

    markdown = render_markdown(data)
    paths["markdown"].write_text(markdown + "\n", encoding="utf-8")
    image_uris = {
        "trajectory_comparison.png": _data_uri(paths["trajectory"]),
        "delay_histogram.png": _data_uri(paths["delay"]),
    }
    paths["html"].write_text(
        render_html(markdown, image_uris, title="링크 장애 QA 리포트 — 시나리오 5종"),
        encoding="utf-8",
    )

    if write_metrics:
        paths["metrics"] = outdir / "metrics.json"
        paths["metrics"].write_text(
            json.dumps(
                {
                    "meta": {
                        "generated_at": data.generated_at,
                        "seed": data.seed,
                        "watchdog_ms": data.watchdog_ms,
                        "control_ms": data.control_ms,
                        "heartbeat_ms": data.heartbeat_ms,
                        "revision": data.revision,
                    },
                    "records": [record.to_json() for record in records],
                },
                ensure_ascii=False,
                indent=1,
            ),
            encoding="utf-8",
        )
    return paths


def _data_uri(path: Path) -> str:
    payload = base64.b64encode(path.read_bytes()).decode("ascii")
    return f"data:image/png;base64,{payload}"


def load_metrics(path: Path) -> tuple[list[RunRecord], dict[str, object]]:
    """`metrics.json` 을 읽어 (레코드, 메타) 로 — 시뮬 없이 렌더하기 위한 경로."""
    payload = json.loads(Path(path).read_text(encoding="utf-8"))
    if isinstance(payload, list):  # 초기 포맷(레코드 배열)도 받는다
        return [RunRecord.from_json(item) for item in payload], {}
    records = [RunRecord.from_json(item) for item in payload.get("records", [])]
    if not records:
        raise ValueError(f"{path} 에 레코드가 없습니다")
    return records, dict(payload.get("meta", {}))


def main(argv: Sequence[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description="시나리오 5종 실행 → 궤적·지연 분포·지표 리포트"
    )
    ap.add_argument(
        "--out", default=str(DEFAULT_OUT), help="산출물 디렉터리(기본 reports/day8)"
    )
    ap.add_argument("--seed", type=int, default=SEED)
    ap.add_argument(
        "--watchdog",
        type=float,
        default=WATCHDOG_S * 1000.0,
        help="Watchdog 타임아웃 [ms]",
    )
    ap.add_argument(
        "--metrics-in", default="", help="수집 대신 이 metrics.json 으로 렌더"
    )
    ap.add_argument(
        "--no-metrics", action="store_true", help="metrics.json 을 쓰지 않는다"
    )
    args = ap.parse_args(argv)

    if args.metrics_in:
        records, meta = load_metrics(Path(args.metrics_in))
        seed = int(meta.get("seed", args.seed))  # type: ignore[arg-type]
        watchdog_ms = float(meta.get("watchdog_ms", args.watchdog))  # type: ignore[arg-type]
        source = f"metrics {Path(args.metrics_in)}"
    else:
        records = collect(seed=args.seed)
        seed, watchdog_ms = args.seed, args.watchdog
        source = "headless MuJoCo"

    paths = build_report(
        records,
        Path(args.out),
        seed=seed,
        watchdog_ms=watchdog_ms,
        write_metrics=not args.no_metrics,
    )

    print(
        f"[report] {len(records)} scenarios from {source} · seed {seed} · watchdog {watchdog_ms:g} ms"
    )
    for row in (summary_row(record) for record in records):
        print(
            f"  {str(row['key']):<9} trips {row['trips']} · gap {_fmt_ms(row['gap_max_ms']):>7} · "  # type: ignore[arg-type]
            f"streak {row['streak']} · odom rms {_fmt_mm(row['odom_rms_mm']):>8} · "  # type: ignore[arg-type]
            f"distance {_fmt_m(row['distance_m'])} · {row['state_sequence']}"  # type: ignore[arg-type]
        )
    for name, path in paths.items():
        print(f"  {name:<10} {path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
