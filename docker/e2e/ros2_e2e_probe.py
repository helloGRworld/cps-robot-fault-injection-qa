#!/usr/bin/env python3
"""ROS2 Humble 컨테이너 전용 E2E 프로브 — **실제 rclpy 노드 3개**로 4개 토픽을 확인한다.

    python3 docker/e2e/ros2_e2e_probe.py --json
    docker compose -f docker/docker-compose.yml run --rm e2e

토폴로지 (컨테이너 안에서 실제 ROS2 그래프로 뜬다)

    monitor(/cmd_vel_in, /estop) ──▶ FaultProxyNode ──▶ /cmd_vel ──▶ ROS2BridgeNode(MuJoCo)
                                        │                                   │
                                        └──── /odom_faulty · /scan_faulty ◀── /odom · /scan
    monitor 는 /odom_faulty·/scan_faulty·/estop_state 를 구독해 개수와 이동을 센다.

이 프로브가 확인하는 것 (스텁 계약 테스트로는 볼 수 없는 것들)
    ① 실제 ROS2 메시지 직렬화·QoS 로 4 개 토픽이 오간다
    ② `/cmd_vel_in` → 프록시(60 ms 지연) → `/cmd_vel` → 로봇이 실제로 움직인다
    ③ `/odom_faulty`·`/scan_faulty` 로 텔레메트리가 도착한다(빈도·필드)
    ④ `/estop` 을 켜면 1 초 안에 이동이 멈추고 `/estop_state` 가 true 로 바뀐다
    ⑤ 끄면 다시 `/cmd_vel` 을 받아 재출발한다

판정은 **느슨하게** 둔다 — 실시간 스케줄링·DDS 발견 지연이 끼므로 ms 단위 등식은 스텁 테스트의
몫이고, 여기서는 \"고리가 닫혔는가\"만 본다. 실패하면 exit 1, 성공하면 JSON 한 줄을 남긴다.

`--artifacts-dir` 를 주면 판정과 무관하게 증적 네 가지를 그 디렉터리에 쓴다(14편).
    probe.json     판정 결과(검사별 값·프록시 통계)
    timeline.jsonl 발견 · 주행 · E-Stop · 해제 · 판정의 시각과 값
    topics.json    그 시점 ROS2 그래프(토픽별 타입·발행자·구독자 수)
    env.json       ROS_DISTRO · RMW · DOMAIN_ID · python · CPU — 컨테이너는 다음 실행에서 사라진다
"""

from __future__ import annotations

import argparse
import json
import math
import sys
import threading
import time
from pathlib import Path

EXIT_OK = 0
EXIT_FAIL = 1
EXIT_NO_ROS2 = 3


def _write_artifacts(
    directory: str, result: dict, timeline: list, topics: dict, env: dict
) -> None:
    """실행 1회의 증적을 디렉터리에 떨어뜨린다 — **실패해도** 쓴다.

    야간 게이트는 실패한 실행에서만 이 파일들을 읽는다. 성공한 실행의 파일은 게이트가
    보존 규칙으로 지우므로 여기서는 종류를 가리지 않고 전부 쓴다.
    """
    try:
        root = Path(directory)
        root.mkdir(parents=True, exist_ok=True)
        (root / "probe.json").write_text(
            json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8"
        )
        with (root / "timeline.jsonl").open("w", encoding="utf-8") as fh:
            for event in timeline:
                fh.write(json.dumps(event, ensure_ascii=False) + "\n")
        (root / "topics.json").write_text(
            json.dumps(topics, ensure_ascii=False, indent=1), encoding="utf-8"
        )
        (root / "env.json").write_text(
            json.dumps(env, ensure_ascii=False, indent=1), encoding="utf-8"
        )
    except OSError as exc:  # 증적을 못 써도 판정은 바꾸지 않는다
        print(f"[e2e] 증적 쓰기 실패: {type(exc).__name__}: {exc}", file=sys.stderr)


def _topic_dump(node: object) -> dict:
    """지금 ROS2 그래프에 떠 있는 토픽·타입·발행자/구독자 수. 실패 시점의 상태를 남긴다."""
    dump: dict = {"topics": {}, "errors": []}
    try:
        for name, types in sorted(node.get_topic_names_and_types()):  # type: ignore[attr-defined]
            dump["topics"][name] = {
                "types": types,
                "publishers": node.count_publishers(name),  # type: ignore[attr-defined]
                "subscribers": node.count_subscribers(name),  # type: ignore[attr-defined]
            }
    except Exception as exc:  # pragma: no cover - 그래프 API 는 환경 의존
        dump["errors"].append(f"{type(exc).__name__}: {exc}")
    return dump


def _env_dump() -> dict:
    """어느 환경에서 돌았는가 — 컨테이너는 다음 실행에서 사라지므로 지금 적어 둔다."""
    import os
    import platform

    return {
        "ros_distro": os.environ.get("ROS_DISTRO", ""),
        "rmw": os.environ.get("RMW_IMPLEMENTATION", "default"),
        "ros_domain_id": os.environ.get("ROS_DOMAIN_ID", "0"),
        "mujoco_gl": os.environ.get("MUJOCO_GL", ""),
        "python": platform.python_version(),
        "machine": platform.machine(),
        "cpu_count": os.cpu_count(),
        "hostname": platform.node(),
    }


def _wait_until(predicate, timeout: float, period: float = 0.05) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(period)
    return predicate()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="ROS2 실환경 E2E 스모크 프로브")
    parser.add_argument("--duration", type=float, default=4.0, help="[s] 주행 구간")
    parser.add_argument(
        "--heartbeat", type=float, default=0.1, help="[s] /cmd_vel_in 재전송 주기"
    )
    parser.add_argument("--linear", type=float, default=0.3, help="[m/s]")
    parser.add_argument("--watchdog-timeout", type=float, default=0.5, help="[s]")
    parser.add_argument(
        "--cmd-latency-ms", type=float, default=60.0, help="프록시가 주입하는 명령 지연"
    )
    parser.add_argument("--json", action="store_true", help="결과를 JSON 한 줄로 출력")
    parser.add_argument(
        "--artifacts-dir",
        default="",
        help="증적 디렉터리(probe.json · timeline.jsonl · topics.json · env.json)",
    )
    args = parser.parse_args(argv)

    env = _env_dump()
    timeline: list[dict[str, object]] = []
    started = time.time()

    def mark(event: str, **fields: object) -> None:
        """타임라인 1줄 — 실패했을 때 '언제 무엇까지 갔나'를 복원하는 유일한 재료다."""
        timeline.append(
            {"t": round(time.time() - started, 4), "event": event, **fields}
        )

    try:
        import rclpy
        from geometry_msgs.msg import Twist
        from nav_msgs.msg import Odometry
        from rclpy.executors import MultiThreadedExecutor
        from rclpy.node import Node
        from sensor_msgs.msg import LaserScan
        from std_msgs.msg import Bool
    except ImportError as exc:
        print(
            "rclpy 가 없습니다 — 이 프로브는 ROS2 Humble 컨테이너 전용입니다.\n"
            "  docker compose -f docker/docker-compose.yml run --rm e2e\n"
            f"  (import error: {type(exc).__name__}: {exc})",
            file=sys.stderr,
        )
        return EXIT_NO_ROS2

    from fault_injector.proxy_node import FaultConfig, FaultProxyNode, LinkFault
    from sim.mujoco_sim import HeadlessDiffDriveSim, LidarConfig
    from sim.ros2_bridge import BridgeConfig, ROS2BridgeNode

    rclpy.init()
    nodes = []
    monitor: object | None = None
    executor = MultiThreadedExecutor()
    spin_thread: threading.Thread | None = None

    try:
        sim = HeadlessDiffDriveSim(control_period=0.02, lidar=LidarConfig(beams=181))
        bridge = ROS2BridgeNode(
            sim,
            BridgeConfig(watchdog_timeout_s=args.watchdog_timeout),
            node_name="sim_bridge",
        )
        proxy = FaultProxyNode(
            FaultConfig(cmd=LinkFault(latency_s=args.cmd_latency_ms / 1000.0)),
            node_name="fault_proxy",
            log_period_s=60.0,
        )

        class Monitor(Node):  # type: ignore[misc, valid-type]
            """제어기 + 계측기 — `/cmd_vel_in` 을 보내고 텔레메트리를 센다."""

            def __init__(self) -> None:
                super().__init__("e2e_monitor")
                self.pub_cmd = self.create_publisher(Twist, "/cmd_vel_in", 10)
                self.pub_estop = self.create_publisher(Bool, "/estop", 10)
                self.odom: list[object] = []
                self.scan: list[object] = []
                self.estop_state: list[object] = []
                self.create_subscription(Odometry, "/odom_faulty", self.odom.append, 10)
                self.create_subscription(
                    LaserScan, "/scan_faulty", self.scan.append, 10
                )
                self.create_subscription(
                    Bool, "/estop_state", self.estop_state.append, 10
                )

            def send(self, linear: float) -> None:
                msg = Twist()
                msg.linear.x = float(linear)
                self.pub_cmd.publish(msg)

            def set_estop(self, active: bool) -> None:
                msg = Bool()
                msg.data = bool(active)
                self.pub_estop.publish(msg)

        monitor = Monitor()
        nodes.extend([bridge, proxy, monitor])
        for node in nodes:
            executor.add_node(node)

    except Exception as exc:  # 노드 구성 실패는 그대로 실패로 보고한다
        print(f"노드 기동 실패: {type(exc).__name__}: {exc}", file=sys.stderr)
        mark("node_setup_failed", error=f"{type(exc).__name__}: {exc}")
        if args.artifacts_dir:
            _write_artifacts(
                args.artifacts_dir,
                {
                    "ok": False,
                    "checks": {},
                    "notes": [],
                    "error": f"노드 기동 실패: {type(exc).__name__}",
                },
                timeline,
                {},
                env,
            )
        try:
            rclpy.shutdown()
        except Exception:
            pass
        return EXIT_FAIL

    mark(
        "nodes_up",
        nodes=len(nodes),
        cmd_latency_ms=args.cmd_latency_ms,
        watchdog_s=args.watchdog_timeout,
    )
    spin_thread = threading.Thread(target=executor.spin, daemon=True)
    spin_thread.start()

    result: dict[str, object] = {"ok": False, "checks": {}, "notes": []}
    try:
        # ① DDS 발견 대기 — 구독이 붙기 전에 보낸 명령은 사라진다
        discovered = _wait_until(
            lambda: (
                monitor.count_subscribers("/cmd_vel_in") >= 1 and len(monitor.scan) >= 1
            ),
            timeout=8.0,
        )
        result["notes"].append(f"discovery={'ok' if discovered else 'timeout'}")
        mark(
            "discovery",
            ok=discovered,
            cmd_vel_in_subs=monitor.count_subscribers("/cmd_vel_in"),
        )
        if not discovered:
            result["checks"]["discovery"] = False
            raise AssertionError("/cmd_vel_in 구독자·텔레메트리가 8 s 안에 붙지 않았다")

        # ② 주행 — 10 Hz 하트비트
        mark("drive_start", linear=args.linear, duration_s=args.duration)
        start = len(monitor.odom)
        deadline = time.monotonic() + args.duration
        while time.monotonic() < deadline:
            monitor.send(args.linear)
            time.sleep(args.heartbeat)
        time.sleep(0.3)  # 텔레메트리 지연(60 ms) 흡수
        driven = monitor.odom[start:]
        positions = [(m.pose.pose.position.x, m.pose.pose.position.y) for m in driven]
        travel = (
            math.hypot(
                positions[-1][0] - positions[0][0], positions[-1][1] - positions[0][1]
            )
            if len(positions) >= 2
            else 0.0
        )
        result["checks"]["odom_faulty_messages"] = len(driven)
        result["checks"]["scan_faulty_messages"] = len(monitor.scan)
        result["checks"]["travel_m"] = round(travel, 4)
        result["checks"]["moved"] = travel > 0.3
        mark(
            "drive_end",
            travel_m=round(travel, 4),
            odom=len(driven),
            scan=len(monitor.scan),
        )
        if not result["checks"]["moved"]:
            raise AssertionError(
                f"명령이 흘렀는데 로봇이 {travel:.3f} m 밖에 안 움직였다"
            )

        # ③ E-Stop — 1 초 안에 정지 + /estop_state true
        mark("estop_on")
        at_estop = positions[-1] if positions else (0.0, 0.0)
        for _ in range(10):
            monitor.set_estop(True)
            time.sleep(0.05)
        _wait_until(lambda: len(monitor.odom) > len(driven) + 10, timeout=1.5)
        time.sleep(0.4)
        tail = [
            (m.pose.pose.position.x, m.pose.pose.position.y) for m in monitor.odom[-15:]
        ]
        drift = max(
            (math.hypot(x - at_estop[0], y - at_estop[1]) for x, y in tail), default=9.9
        )
        result["checks"]["stop_drift_m"] = round(drift, 4)
        result["checks"]["stopped"] = drift < 0.05
        result["checks"]["estop_state_true"] = any(
            bool(m.data) for m in monitor.estop_state
        )
        mark(
            "estop_hold",
            drift_m=round(drift, 4),
            estop_state_msgs=len(monitor.estop_state),
        )
        if not result["checks"]["stopped"]:
            raise AssertionError(f"E-Stop 후에도 {drift:.3f} m 움직였다")
        if not result["checks"]["estop_state_true"]:
            raise AssertionError("/estop_state 가 true 로 바뀌지 않았다")

        # ④ 해제 후 재출발 — 새 명령으로만
        monitor.set_estop(False)
        mark("estop_off")
        time.sleep(0.2)
        resumed_from = len(monitor.odom)
        deadline = time.monotonic() + 1.0
        while time.monotonic() < deadline:
            monitor.send(args.linear)
            time.sleep(args.heartbeat)
        time.sleep(0.3)
        after = [
            (m.pose.pose.position.x, m.pose.pose.position.y)
            for m in monitor.odom[resumed_from:]
        ]
        resumed = (
            math.hypot(after[-1][0] - after[0][0], after[-1][1] - after[0][1])
            if len(after) >= 2
            else 0.0
        )
        result["checks"]["resumed_m"] = round(resumed, 4)
        result["checks"]["resumed"] = resumed > 0.1
        mark("resume_end", resumed_m=round(resumed, 4))
        if not result["checks"]["resumed"]:
            raise AssertionError(f"해제 후 재출발하지 않았다({resumed:.3f} m)")

        # ⑤ 프록시 통계 — 주입이 실제로 걸렸는가
        report = proxy.report()
        result["proxy"] = {
            "cmd": {
                k: report["channels"]["cmd_vel"][k]
                for k in ("sent", "delivered", "dropped")
            },
            "odom": {
                k: report["channels"]["odom"][k]
                for k in ("sent", "delivered", "dropped")
            },
            "delay_ms": report["channels"]["cmd_vel"]["delay_ms"],
        }
        result["ok"] = True
        mark("verdict", ok=True)
    except AssertionError as exc:
        result["error"] = str(exc)
        mark("verdict", ok=False, error=str(exc))
    finally:
        try:
            executor.shutdown()
        except Exception:
            pass
        for node in nodes:
            try:
                node.destroy_node()
            except Exception:
                pass
        try:
            rclpy.shutdown()
        except Exception:
            pass

    topics = _topic_dump(monitor) if monitor is not None else {}
    if args.artifacts_dir:
        _write_artifacts(args.artifacts_dir, result, timeline, topics, env)

    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        print(f"[e2e] {'PASS' if result['ok'] else 'FAIL'} — {result['checks']}")
        for note in result["notes"]:  # type: ignore[union-attr]
            print(f"  · {note}")
        if not result["ok"]:
            print(f"  ! {result.get('error', '알 수 없는 실패')}")
    return EXIT_OK if result["ok"] else EXIT_FAIL


if __name__ == "__main__":
    raise SystemExit(main())
