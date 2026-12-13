"""E2E 실행 1회의 증적(evidence)을 한 묶음으로 만든다 — 실패한 뒤에 모으면 늦다.

야간 게이트에서 실패했을 때 필요한 것은 빨간불이 아니라 **그 순간의 상태**다. 컨테이너는
다음 실행에서 사라지고, 로그는 스크롤에 묻히고, 토픽 덤프는 다시 만들 수 없다. 그래서
실행이 끝나는 즉시(성공·실패 무관) 한 디렉터리에 모으고 매니페스트에 크기·해시를 적는다.

지키는 두 가지
  1. **상한**: 한 파일과 묶음 전체에 상한을 두고, 넘으면 자른 사실을 매니페스트에 남긴다.
     조용히 자르면 증적이 없는 것과 구분되지 않는다.
  2. **보존**: 통과한 실행은 요약만 남기고 지운다(야간 5회 × 30일이면 저장소가 터진다).
     지운 목록도 남겨서 "왜 이 실행은 로그가 없나"를 나중에 답할 수 있게 한다.
"""

from __future__ import annotations

import hashlib
import json
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

TRUNCATION_NOTE = "\n… [증적 상한 초과: 원본 {total} bytes 중 {kept} bytes 만 보관]"


@dataclass(frozen=True)
class Policy:
    """상한과 보존 규칙. 값은 '야간 5회 × 30일'을 가정해 정했다."""

    max_file_bytes: int = 512_000
    max_bundle_bytes: int = 4_000_000
    keep_on_pass: tuple[str, ...] = ("result.json", "manifest.json")


@dataclass
class Bundle:
    """실행 1회의 증적 디렉터리. 파일을 넣을 때마다 크기·해시를 기록한다."""

    root: Path
    run_id: str
    policy: Policy = field(default_factory=Policy)
    files: list[dict[str, Any]] = field(default_factory=list)
    deleted: list[str] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)
    _total: int = 0

    def __post_init__(self) -> None:
        self.root.mkdir(parents=True, exist_ok=True)

    @property
    def path(self) -> Path:
        return self.root

    # ────────────────────────────── 넣기 ──────────────────────────────
    def _budget_left(self) -> int:
        return max(0, self.policy.max_bundle_bytes - self._total)

    def _store(self, name: str, data: bytes, truncated: bool, original: int) -> None:
        target = self.root / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
        self._total += len(data)
        self.files.append(
            {
                "name": name,
                "bytes": len(data),
                "original_bytes": original,
                "truncated": truncated,
                "sha256": hashlib.sha256(data).hexdigest()[:16],
            }
        )

    def add_bytes(self, name: str, data: bytes) -> bool:
        """상한을 적용해 저장한다. 저장했으면 True, 자리가 없어 건너뛰었으면 False."""
        original = len(data)
        left = self._budget_left()
        if left <= 0:
            self.skipped.append(name)
            return False
        cap = min(self.policy.max_file_bytes, left)
        if original <= cap:
            self._store(name, data, False, original)
            return True
        # 잘라야 한다면 안내 문구가 들어갈 자리를 먼저 뺀다. 문구만 남는 파일은 증적이 아니다.
        note_len = len(TRUNCATION_NOTE.format(total=original, kept=0).encode("utf-8"))
        if cap <= note_len + 32:
            self.skipped.append(name)
            return False
        kept = data[: cap - note_len]
        kept += TRUNCATION_NOTE.format(total=original, kept=len(kept)).encode("utf-8")
        self._store(name, kept, True, original)
        return True

    def add_text(self, name: str, text: str) -> bool:
        return self.add_bytes(name, text.encode("utf-8", errors="replace"))

    def add_json(self, name: str, payload: Any) -> bool:
        return self.add_text(name, json.dumps(payload, ensure_ascii=False, indent=1))

    def add_file(self, name: str, source: Path) -> bool:
        """다른 곳에 이미 있는 파일을 복사해 넣는다(없으면 건너뛴다)."""
        if not source.is_file():
            self.skipped.append(name)
            return False
        return self.add_bytes(name, source.read_bytes())

    def register(self, name: str) -> bool:
        """이 묶음 안에 이미 놓인 파일(예: pytest가 직접 쓴 junit XML)을 목록에 올린다."""
        target = self.root / name
        if not target.is_file():
            self.skipped.append(name)
            return False
        data = target.read_bytes()
        self._total += len(data)
        self.files.append(
            {
                "name": name,
                "bytes": len(data),
                "original_bytes": len(data),
                "truncated": False,
                "sha256": hashlib.sha256(data).hexdigest()[:16],
            }
        )
        return True

    # ────────────────────────────── 마무리 ──────────────────────────────
    def finalize(self, passed: bool) -> dict[str, Any]:
        """매니페스트를 쓰고, 통과한 실행이면 보존 규칙대로 지운다.

        지운 파일도 목록에 `pruned: true` 로 남긴다 — "이 실행은 로그가 없나"가 아니라
        "로그가 있었고 얼마였는데 정책이 지웠나"를 나중에 답할 수 있어야 한다.
        """
        full_bytes = self._total
        if passed:
            keep = set(self.policy.keep_on_pass)
            for entry in self.files:
                if entry["name"] in keep:
                    continue
                target = self.root / entry["name"]
                if target.is_file():
                    target.unlink()
                entry["pruned"] = True
                self.deleted.append(entry["name"])
            total = sum(e["bytes"] for e in self.files if not e.get("pruned"))
        else:
            total = self._total

        manifest = {
            "run_id": self.run_id,
            "created_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
            "passed": passed,
            "policy": {
                "max_file_bytes": self.policy.max_file_bytes,
                "max_bundle_bytes": self.policy.max_bundle_bytes,
                "keep_on_pass": list(self.policy.keep_on_pass),
            },
            "files": self.files,
            "total_bytes": total,
            "pre_retention_bytes": full_bytes,
            "deleted_on_pass": self.deleted,
            "skipped": self.skipped,
        }
        (self.root / "manifest.json").write_text(
            json.dumps(manifest, ensure_ascii=False, indent=1), encoding="utf-8"
        )
        return manifest


def summarize_bundles(manifests: list[dict[str, Any]]) -> dict[str, Any]:
    """여러 실행의 묶음 크기를 한 줄로 — 보존 정책이 실제로 얼마를 아꼈는지."""
    kept = sum(m["total_bytes"] for m in manifests)
    full = sum(m.get("pre_retention_bytes", m["total_bytes"]) for m in manifests)
    return {
        "runs": len(manifests),
        "kept_bytes": kept,
        "full_bytes_if_kept": full,
        "pruned_bytes": max(0, full - kept),
        "shrink_pct": round(100.0 * (1 - kept / full), 1) if full else 0.0,
    }
