"""프로브 파일을 모듈로 읽어 온다 — rclpy 없이도 검사할 수 있는 부분만 꺼내 쓰기 위해서.

`docker/e2e/ros2_e2e_probe.py` 는 파일 경로로 실행되는 스크립트다(패키지가 아니다).
그래서 import 경로가 아니라 importlib 으로 읽는다. 모듈 수준에서 rclpy 를 import 하지
않으므로(import 는 main() 안에서 한다) 이 환경에서도 안전하게 올라온다.
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from types import ModuleType

REPO_ROOT = Path(__file__).resolve().parents[2]
PROBE_PATH = REPO_ROOT / "docker" / "e2e" / "ros2_e2e_probe.py"


def load_probe_module() -> ModuleType:
    spec = importlib.util.spec_from_file_location(
        "ros2_e2e_probe_under_test", PROBE_PATH
    )
    assert spec and spec.loader, f"프로브를 읽지 못했다: {PROBE_PATH}"
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module
