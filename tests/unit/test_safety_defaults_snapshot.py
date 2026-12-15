"""안전 기본값 스냅샷 — 이 검사는 버그를 잡는 검사가 아니라 **변경을 사람 앞으로 끌고 오는** 검사다.

`run_checks` 는 기본값이 스펙 밖으로 나가면 실패한다. 그런데 허용 구간 안에 들어오는 변경
(예: 정지 시간 0.5 → 0.35 s)은 거동 검사를 다 통과한다. 그래도 그 값은 상위 제어기·안전
문서·현장 점검표와 합의된 값이라, 코드만 바뀌고 계약은 그대로면 아무도 그 사실을 모른다.

그래서 이 파일은 `contracts/safety_defaults.json` 의 `defaults` 와 `BridgeConfig()` 를
**전부** 비교한다. 기본값을 바꾸려면 계약 파일의 `version` 을 올리고 여기 실패를 통과시켜야
한다 — 실패가 아니라 "멈춰서 보라"는 신호다.
"""

from __future__ import annotations

from experiments.default_contract import load_contract, snapshot_diff
from sim.ros2_bridge import BridgeConfig


def test_shipped_defaults_equal_the_contract_snapshot() -> None:
    snap = snapshot_diff()
    assert snap["match"], (
        "안전 기본값이 계약 파일과 다르다 — 의도한 변경이면 contracts/safety_defaults.json 의 "
        f"defaults·version 을 함께 고쳐라. 차이: {snap['diff']}"
    )
    assert snap["fields"] == 8


def test_contract_declares_the_fields_the_bridge_actually_has() -> None:
    contract = load_contract()
    live = {f.name for f in __import__("dataclasses").fields(BridgeConfig)}
    assert set(contract.defaults) <= live, "계약에 브리지에 없는 필드가 있다"
