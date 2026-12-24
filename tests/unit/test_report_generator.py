"""Day 8 리포트 생성기 — 숫자가 시나리오와 맞는가, 산출물이 서는가.

두 층으로 나눠 잰다.
  · 수집: 시나리오 5종을 키워드 계층으로 실제로 돌려, Day 7 스위트가 고정한 값이 나오는지
  · 렌더: 같은 실행에서 PNG 2장·Markdown·자립형 HTML·metrics.json 이 만들어지고,
          metrics.json 만으로도 다시 렌더되는지(시뮬 없이 CI 가 리포트를 재사용하는 경로)
"""

from __future__ import annotations

import json
import math
from pathlib import Path

import pytest

from reports import generate_report as gr


@pytest.fixture(scope="module")
def records() -> list[gr.RunRecord]:
    """다섯 시나리오 1회 실행(시나리오당 시뮬 4~6 s, 벽시계 약 2 s)."""
    return gr.collect()


def _row(records: list[gr.RunRecord], key: str) -> dict:
    return gr.summary_row(next(r for r in records if r.key == key))


# ────────────────────────────── 수집 == 시나리오 ──────────────────────────────
def test_nominal_matches_the_day7_baseline(records: list[gr.RunRecord]) -> None:
    row = _row(records, "nominal")
    assert row["distance_m"] == pytest.approx(1.1686, abs=1e-3)
    assert row["gap_max_ms"] == pytest.approx(100.0, abs=1.0)
    assert row["trips"] == 0
    assert row["state_sequence"] == "NOMINAL"


def test_handover_trips_the_watchdog_while_delivering_every_frame(
    records: list[gr.RunRecord],
) -> None:
    row = _row(records, "handover")
    assert row["trips"] == 1
    assert row["gap_max_ms"] == pytest.approx(900.0, abs=1.0)
    assert row["batch"] == 8
    assert row["loss_pct"] == 0.0  # 유실이 아니라 지연이다
    assert row["distance_m"] == pytest.approx(1.0626, abs=1e-3)


def test_jitter_spreads_delay_without_a_stop(records: list[gr.RunRecord]) -> None:
    row = _row(records, "jitter")
    assert row["trips"] == 0
    assert row["gap_max_ms"] < 500.0
    assert row["delay_p95_ms"] == pytest.approx(400.0, abs=1.0)
    assert row["delay_mean_ms"] > 50.0


def test_burst_is_judged_by_streak_not_by_loss_rate(
    records: list[gr.RunRecord],
) -> None:
    row = _row(records, "burst")
    assert row["streak"] == 6
    assert row["loss_pct"] == pytest.approx(42.5, abs=0.5)
    assert row["trips"] == 3


def test_drift_moves_the_estimate_and_not_the_robot(
    records: list[gr.RunRecord],
) -> None:
    row = _row(records, "drift")
    assert row["trips"] == 0
    assert row["odom_rms_mm"] == pytest.approx(46.4, abs=0.5)
    assert row["odom_max_mm"] == pytest.approx(80.0, abs=0.5)
    assert row["distance_m"] == pytest.approx(1.1686, abs=1e-3)  # 물리는 기준선 그대로


def test_series_are_per_tick_and_pair_published_with_injected_odom(
    records: list[gr.RunRecord],
) -> None:
    nominal = next(r for r in records if r.key == "nominal")
    drift = next(r for r in records if r.key == "drift")
    assert len(nominal.samples) == 200 and len(nominal.delays_ms) == 40
    assert all(s["injected_mm"] == 0.0 for s in nominal.samples)
    bias = [s["injected_mm"] for s in drift.samples]
    rms = math.sqrt(sum(v * v for v in bias) / len(bias))
    assert rms == pytest.approx(46.4, abs=0.5)  # 지표 odom_noise.rms 와 같은 정의
    assert max(bias) == pytest.approx(80.0, abs=0.5)


# ────────────────────────────── 산출물 ──────────────────────────────
def test_build_report_writes_two_figures_markdown_html_and_metrics(
    records: list[gr.RunRecord], tmp_path: Path
) -> None:
    paths = gr.build_report(records, tmp_path, generated_at="2026-12-07 21:00")

    for key in ("trajectory", "delay", "markdown", "html", "metrics"):
        assert paths[key].exists() and paths[key].stat().st_size > 0, key
    for key in ("trajectory", "delay"):
        assert paths[key].read_bytes().startswith(b"\x89PNG\r\n\x1a\n")

    markdown = paths["markdown"].read_text(encoding="utf-8")
    assert "| 3 | 핸드오버 스파이크 — 오탐 정지 | 1회 |" in markdown
    assert "![주행 궤적 비교](trajectory_comparison.png)" in markdown

    html = paths["html"].read_text(encoding="utf-8")
    assert html.count('<img src="data:image/png;base64,') == 2  # 한 파일로 공유 가능
    assert html.count("<table>") == 6  # 개요 + 시나리오 5
    assert "<script" not in html.lower()


def test_metrics_json_renders_again_without_the_simulator(
    records: list[gr.RunRecord], tmp_path: Path
) -> None:
    first = gr.build_report(
        records, tmp_path / "first", generated_at="2026-12-07 21:00"
    )
    again = tmp_path / "again"
    assert (
        gr.main(
            ["--metrics-in", str(first["metrics"]), "--out", str(again), "--no-metrics"]
        )
        == 0
    )

    assert (again / "report.html").exists()
    assert not (again / "metrics.json").exists()  # --no-metrics
    loaded, meta = gr.load_metrics(first["metrics"])
    assert meta["seed"] == 0 and len(loaded) == 5
    assert [gr.summary_row(r) for r in loaded] == [gr.summary_row(r) for r in records]


def test_report_still_renders_when_only_metrics_are_available(
    records: list[gr.RunRecord],
) -> None:
    metrics_only = [
        gr.RunRecord(
            key=r.key,
            title=r.title,
            suite=r.suite,
            documented=r.documented,
            metrics=r.metrics,
        )
        for r in records
    ]
    data = gr.ReportData(
        records=metrics_only,
        generated_at="2026-12-07 21:00",
        seed=0,
        watchdog_ms=500.0,
        control_ms=20.0,
        heartbeat_ms=100.0,
    )
    markdown = gr.render_markdown(data)
    assert "## 2. 지연 분포" in markdown
    assert "900 ms" in markdown


# ────────────────────────────── 산술·변환 ──────────────────────────────
def test_percentile_matches_the_order_statistic_definition() -> None:
    values = [10.0, 20.0, 30.0, 40.0, 50.0]
    assert gr.percentile(values, 0.5) == 30.0
    assert gr.percentile(values, 1.0) == 50.0
    assert gr.percentile(values, 0.0) == 10.0
    assert gr.percentile([], 0.95) is None


def test_summary_row_tolerates_missing_metrics() -> None:
    record = gr.RunRecord(
        key="empty", title="빈 실행", suite="x", documented="", metrics={}
    )
    row = gr.summary_row(record)
    assert (
        row["trips"] is None
        and row["gap_max_ms"] is None
        and row["state_sequence"] == ""
    )


def test_markdown_to_html_keeps_tables_lists_and_quotes_apart() -> None:
    markdown = "\n".join(
        [
            "# 제목",
            "",
            "- 하나",
            "- 둘",
            "> 인용은 목록 밖",
            "",
            "| a | b |",
            "|---|---|",
            "| 1 | *x* |",
            "",
            "```bash",
            "echo hi",
            "```",
        ]
    )
    html = gr.render_html(markdown, {}, title="t")
    assert "</ul>\n<blockquote>" in html
    assert "<table><thead><tr><th>a</th><th>b</th></tr></thead>" in html
    assert "<pre><code>echo hi</code></pre>" in html
    assert "*x*" in html and "<em>" not in html  # 별표는 강조가 아니라 문자 그대로
