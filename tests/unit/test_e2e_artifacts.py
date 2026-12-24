"""14편 — 증적 묶음의 상한·보존·매니페스트를 고정한다.

여기서 지키는 것은 **실패했을 때 남는 것**이다. 상한을 조용히 넘기면 증적이 잘린 줄 모르고,
보존 규칙이 틀리면 야간 30일치가 저장소를 덮거나 반대로 필요한 로그가 사라진다.
"""

from __future__ import annotations

import json

from experiments.e2e_artifacts import Policy, Bundle, summarize_bundles


def _bundle(tmp_path, policy: Policy | None = None) -> Bundle:
    return Bundle(tmp_path / "run1", "run1", policy or Policy())


# ────────────────────────────── 상한 ──────────────────────────────
def test_a_file_over_the_cap_is_truncated_and_says_so(tmp_path) -> None:
    bundle = _bundle(tmp_path, Policy(max_file_bytes=1000, max_bundle_bytes=1_000_000))
    payload = "A" * 5000
    assert bundle.add_text("container.log", payload)

    stored = (bundle.path / "container.log").read_text(encoding="utf-8")
    assert len(stored) < 5000
    assert "증적 상한 초과" in stored, (
        "잘린 사실을 남기지 않으면 증적이 없는 것과 구분되지 않는다"
    )

    entry = bundle.files[0]
    assert entry["truncated"] is True
    assert entry["original_bytes"] == 5000
    assert entry["bytes"] == len(stored.encode("utf-8"))
    assert len(entry["sha256"]) == 16


def test_a_file_is_cut_to_the_leftover_budget_not_dropped(tmp_path) -> None:
    bundle = _bundle(tmp_path, Policy(max_file_bytes=1000, max_bundle_bytes=1500))
    assert bundle.add_bytes("a.log", b"x" * 1000)
    assert bundle.add_bytes("b.log", b"y" * 1000), "남은 예산만큼은 남겨야 한다"
    assert bundle.files[-1]["truncated"] is True
    assert bundle.files[-1]["bytes"] < 1000


def test_nothing_more_is_written_once_the_budget_is_gone(tmp_path) -> None:
    bundle = _bundle(tmp_path, Policy(max_file_bytes=2000, max_bundle_bytes=1000))
    assert bundle.add_bytes("a.log", b"x" * 999)
    assert not bundle.add_bytes("b.log", b"y" * 10), "예산이 없는데도 썼다"
    assert "b.log" in bundle.skipped
    assert not (bundle.path / "b.log").exists()


def test_missing_source_file_is_skipped_not_raised(tmp_path) -> None:
    bundle = _bundle(tmp_path)
    assert not bundle.add_file("probe.json", tmp_path / "nope.json")
    assert "probe.json" in bundle.skipped


def test_register_records_a_file_that_is_already_in_the_bundle(tmp_path) -> None:
    bundle = _bundle(tmp_path)
    (bundle.path / "pytest-junit.xml").write_text("<testsuites/>", encoding="utf-8")
    assert bundle.register("pytest-junit.xml")
    assert bundle.files[-1]["name"] == "pytest-junit.xml"
    assert bundle.files[-1]["bytes"] > 0


# ────────────────────────────── 보존 ──────────────────────────────
def test_a_passing_run_keeps_only_the_summary(tmp_path) -> None:
    bundle = _bundle(tmp_path)
    bundle.add_text("stdout.log", "ok\n")
    bundle.add_text("stderr.log", "")
    bundle.add_json("result.json", {"passed": True})
    manifest = bundle.finalize(passed=True)

    names = {p.name for p in bundle.path.iterdir()}
    assert names == {"result.json", "manifest.json"}, names
    assert set(manifest["deleted_on_pass"]) == {"stdout.log", "stderr.log"}
    assert manifest["total_bytes"] < manifest["pre_retention_bytes"]


def test_a_failing_run_keeps_everything(tmp_path) -> None:
    bundle = _bundle(tmp_path)
    bundle.add_text("stdout.log", "FAILED ...\n")
    bundle.add_json("result.json", {"passed": False})
    manifest = bundle.finalize(passed=False)

    names = {p.name for p in bundle.path.iterdir()}
    assert {"stdout.log", "result.json", "manifest.json"} <= names
    assert manifest["deleted_on_pass"] == []
    assert manifest["pre_retention_bytes"] == manifest["total_bytes"]


def test_manifest_carries_the_policy_that_was_applied(tmp_path) -> None:
    bundle = _bundle(tmp_path, Policy(max_file_bytes=256, max_bundle_bytes=4096))
    bundle.add_text("a.log", "z" * 2000)
    manifest = json.loads(json.dumps(bundle.finalize(passed=False)))
    assert manifest["policy"]["max_file_bytes"] == 256
    assert manifest["policy"]["max_bundle_bytes"] == 4096
    assert manifest["policy"]["keep_on_pass"] == ["result.json", "manifest.json"]
    assert manifest["files"][0]["truncated"] is True


# ────────────────────────────── 집계 ──────────────────────────────
def test_summary_separates_what_was_kept_from_what_would_have_been(tmp_path) -> None:
    manifests = []
    for i in range(3):
        bundle = Bundle(tmp_path / f"run{i}", f"run{i}", Policy())
        bundle.add_text("stdout.log", "x" * 9000)
        bundle.add_json("result.json", {"passed": True})
        manifests.append(bundle.finalize(passed=True))

    summary = summarize_bundles(manifests)
    assert summary["runs"] == 3
    assert summary["full_bytes_if_kept"] > summary["kept_bytes"] > 0
    assert (
        summary["pruned_bytes"] == summary["full_bytes_if_kept"] - summary["kept_bytes"]
    )
    assert 0 < summary["shrink_pct"] < 100
