"""Headless MuJoCo differential-drive simulation loop.

`sim/robot_model.xml`(MJCF) 을 그대로 물리 엔진에 올리고, 로봇 제어기 관점에서
쓰기 좋은 최소 인터페이스만 노출한다.

    cmd_vel(선속도 v [m/s], 각속도 w [rad/s])
        → 좌/우 바퀴 목표 각속도  w_L = (v - w·L/2)/r ,  w_R = (v + w·L/2)/r
        → MuJoCo velocity actuator
    step()
        → 물리 스텝 N 회(제어 주기 20 ms = 2 ms × 10)
        → (x, y, yaw) / 실측 속도 / 바퀴 회전수 기반 오도메트리 / LiDAR 스캔

설계 포인트
  · 형상 상수(바퀴 반지름 r, 윤거 L, 최대 각속도)는 MJCF 에서 읽는다.
    모델을 고치면 운동학 환산도 자동으로 따라오므로 상수 불일치가 생기지 않는다.
  · 물리 스텝(2 ms)과 제어 주기(20 ms)를 분리한다. 실제 로봇의 제어 루프 주기와
    맞추고, 이후 지연/유실 주입(Day 4~5)도 이 제어 주기 단위로 넣을 수 있게 한다.
  · 오도메트리는 바퀴 엔코더(qvel)만으로 적분한다. 기준 자세(qpos, ground truth)와
    따로 기록해 두면 "통신 장애가 위치 추정을 얼마나 틀어놓는가"를 나중에 뺄셈만으로
    측정할 수 있다(S4 센서 열화 시나리오의 기반).
  · LiDAR 는 MuJoCo ray casting(mj_ray)으로 2D 수평 스캔을 만든다.
    렌더링에 의존하지 않으므로 OSMesa/GPU 없이도 헤드리스에서 동작한다.

실행 예
    python3 -m sim.mujoco_sim --demo straight --linear 0.3 --duration 3
    python3 -m sim.mujoco_sim --demo square --csv /tmp/day2_run.csv
    python3 -m sim.mujoco_sim --demo scan          # 스캔만 확인
"""

from __future__ import annotations

import argparse
import csv
import json
import math
import time
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Sequence

import numpy as np

DEFAULT_MODEL_PATH = Path(__file__).with_name("robot_model.xml")
BASE_REST_HEIGHT = (
    0.0599  # 접지 정착 시 본체 원점 높이 [m] (MJCF 바퀴 반지름 0.06 기준)
)


# ────────────────────────────── 설정 ──────────────────────────────
@dataclass(frozen=True)
class LidarConfig:
    """2D LiDAR 스캔 파라미터."""

    beams: int = 181  # 빔 개수 (181 → 1.5° 간격)
    fov_deg: float = 270.0  # 시야각 [deg] (정면 기준 좌우 대칭)
    max_range: float = 5.0  # 최대 측정 거리 [m]
    min_range: float = 0.05  # 최소 측정 거리 [m]


@dataclass(frozen=True)
class RobotGeometry:
    """MJCF 에서 읽어온 차동구동 기구 상수."""

    wheel_radius: float  # 바퀴 반지름 r [m]
    track_width: float  # 좌/우 바퀴 중심 거리 L [m]
    max_wheel_speed: float  # 바퀴 각속도 상한 [rad/s]
    max_linear_speed: float  # 환산된 선속도 상한 [m/s]
    max_angular_speed: float  # 제자리 회전 각속도 상한 [rad/s]


@dataclass
class SimSample:
    """제어 주기 1회분 계측값 (로그/CSV 한 줄)."""

    t: float
    x: float
    y: float
    yaw: float
    v: float  # 실측 선속도 [m/s]
    w: float  # 실측 각속도 [rad/s]
    cmd_v: float
    cmd_w: float
    wheel_left: float  # 좌 바퀴 각속도 [rad/s]
    wheel_right: float
    odom_x: float
    odom_y: float
    odom_yaw: float
    scan_min: float  # 스캔 최소 거리 [m]

    def as_row(self) -> dict[str, float]:
        return {k: round(v, 6) for k, v in asdict(self).items()}


# ────────────────────────────── 시뮬레이터 ──────────────────────────────
class HeadlessDiffDriveSim:
    """MuJoCo 위에서 차동구동 로봇을 헤드리스로 굴리는 시뮬레이터.

    Examples
    --------
    >>> sim = HeadlessDiffDriveSim()
    >>> sim.reset(pose=(0.0, 0.0, 0.0))
    >>> samples = sim.run(duration=1.0, linear=0.3, angular=0.0)
    >>> samples[-1].x > 0.2
    True
    """

    def __init__(
        self,
        model_path: Path | str | None = None,
        *,
        control_period: float = 0.02,
        lidar: LidarConfig = LidarConfig(),
        settle_steps: int = 500,
    ) -> None:
        try:
            import mujoco  # 지역 임포트: mujoco 미설치 환경에서도 모듈 구조 검증이 가능하게
        except ModuleNotFoundError as exc:  # pragma: no cover - 환경 의존
            raise ModuleNotFoundError(
                "MuJoCo 가 설치되어 있지 않습니다. `pip install -r requirements.txt` "
                "또는 Docker 환경(docker/docker-compose.yml)에서 실행하세요."
            ) from exc

        self._mujoco = mujoco
        self.model_path = Path(model_path) if model_path else DEFAULT_MODEL_PATH
        self.model = mujoco.MjModel.from_xml_path(str(self.model_path))
        self.data = mujoco.MjData(self.model)

        self.control_period = float(control_period)
        self.lidar = lidar
        self.settle_steps = int(settle_steps)

        self._substeps = max(
            1, int(round(self.control_period / self.model.opt.timestep))
        )
        self.geometry = self._read_geometry()

        # 이름 → id 캐시 (매 스텝 문자열 조회를 피한다)
        self._robot_body = mujoco.mj_name2id(
            self.model, mujoco.mjtObj.mjOBJ_BODY, "robot"
        )
        self._lidar_site = mujoco.mj_name2id(
            self.model, mujoco.mjtObj.mjOBJ_SITE, "lidar_site"
        )
        # 스캔 광선은 로봇 자신의 형체(하우징·바퀴)에 막히면 안 되므로 하우징 바디를 제외한다
        self._lidar_body = mujoco.mj_name2id(
            self.model, mujoco.mjtObj.mjOBJ_BODY, "lidar"
        )
        self._free_qpos = self.model.jnt_qposadr[
            mujoco.mj_name2id(self.model, mujoco.mjtObj.mjOBJ_JOINT, "base_freejoint")
        ]
        self._wheel_dof = (
            self.model.jnt_dofadr[
                mujoco.mj_name2id(
                    self.model, mujoco.mjtObj.mjOBJ_JOINT, "wheel_left_joint"
                )
            ],
            self.model.jnt_dofadr[
                mujoco.mj_name2id(
                    self.model, mujoco.mjtObj.mjOBJ_JOINT, "wheel_right_joint"
                )
            ],
        )
        self._wheel_ctrl = (0, 1)  # actuator 순서 = MJCF 선언 순서(좌, 우)

        # LiDAR 빔 방향(로봇 정면 기준, 수평면)
        half = math.radians(self.lidar.fov_deg) / 2.0
        self._beam_offsets = (
            np.linspace(-half, half, self.lidar.beams)
            if self.lidar.beams > 1
            else np.zeros(1)
        )
        self._geomid = np.zeros(1, dtype=np.int32)
        self._geomgroup = np.ones(6, dtype=np.uint8)

        self.time = 0.0
        self._cmd = (0.0, 0.0)
        self._odom = [0.0, 0.0, 0.0]
        self.reset()

    # ── 초기화 / 리셋 ───────────────────────────────────────────
    def reset(self, pose: tuple[float, float, float] = (0.0, 0.0, 0.0)) -> None:
        """로봇을 지정 자세로 되돌리고 접지가 안정될 때까지 정착시킨다."""
        mujoco = self._mujoco
        self.data.qpos[:] = 0.0
        self.data.qvel[:] = 0.0
        self.data.ctrl[:] = 0.0
        x, y, yaw = pose
        self.data.qpos[self._free_qpos + 0] = x
        self.data.qpos[self._free_qpos + 1] = y
        self.data.qpos[self._free_qpos + 2] = BASE_REST_HEIGHT
        half = yaw / 2.0
        self.data.qpos[self._free_qpos + 3 : self._free_qpos + 7] = [
            math.cos(half),
            0.0,
            0.0,
            math.sin(half),
        ]
        mujoco.mj_forward(self.model, self.data)
        for _ in range(self.settle_steps):
            mujoco.mj_step(self.model, self.data)

        self.time = 0.0
        self._cmd = (0.0, 0.0)
        # 정착 과정에서 생긴 미세 변위를 0으로 맞춘다
        self.data.qpos[self._free_qpos + 0] = x
        self.data.qpos[self._free_qpos + 1] = y
        self.data.qvel[:] = 0.0
        mujoco.mj_forward(self.model, self.data)
        self._odom = [x, y, yaw]

    # ── 기구 상수 (MJCF → 시뮬레이터) ───────────────────────────
    def _read_geometry(self) -> RobotGeometry:
        mujoco = self._mujoco
        m = self.model
        left = mujoco.mj_name2id(m, mujoco.mjtObj.mjOBJ_BODY, "wheel_left")
        right = mujoco.mj_name2id(m, mujoco.mjtObj.mjOBJ_BODY, "wheel_right")
        radius = float(
            m.geom_size[mujoco.mj_name2id(m, mujoco.mjtObj.mjOBJ_GEOM, "wheel_left")][0]
        )
        track = float(abs(m.body_pos[left][1] - m.body_pos[right][1]))
        act = mujoco.mj_name2id(m, mujoco.mjtObj.mjOBJ_ACTUATOR, "wheel_left_actuator")
        max_wheel = float(m.actuator_ctrlrange[act][1])
        return RobotGeometry(
            wheel_radius=radius,
            track_width=track,
            max_wheel_speed=max_wheel,
            max_linear_speed=max_wheel * radius,
            max_angular_speed=2.0 * max_wheel * radius / track,
        )

    # ── 명령 ────────────────────────────────────────────────────
    def set_cmd_vel(self, linear: float, angular: float) -> tuple[float, float]:
        """(v, w) 를 좌/우 바퀴 각속도로 환산해 액추에이터에 넣는다.

        기구 한계를 넘는 명령은 포화시킨다(실제 드라이버의 속도 제한과 동일한 동작).
        반환값은 포화 이후 실제로 인가된 (v, w).
        """
        g = self.geometry
        max_v, max_w = g.max_linear_speed, g.max_angular_speed
        v = float(np.clip(linear, -max_v, max_v))
        w = float(np.clip(angular, -max_w, max_w))
        half_track = g.track_width / 2.0
        wl = (v - w * half_track) / g.wheel_radius
        wr = (v + w * half_track) / g.wheel_radius
        # 바퀴 각속도 상한까지 다시 포화
        scale = max(1.0, abs(wl) / g.max_wheel_speed, abs(wr) / g.max_wheel_speed)
        wl, wr = wl / scale, wr / scale
        self.data.ctrl[self._wheel_ctrl[0]] = wl
        self.data.ctrl[self._wheel_ctrl[1]] = wr
        self._cmd = (v, w)
        return v, w

    def stop(self) -> None:
        self.set_cmd_vel(0.0, 0.0)

    # ── 스텝 ────────────────────────────────────────────────────
    def step(self) -> SimSample:
        """제어 주기 1회(물리 서브스텝 N회)를 진행하고 계측값을 돌려준다."""
        mujoco = self._mujoco
        dt = self.model.opt.timestep
        prev = (self._odom[0], self._odom[1], self._odom[2])

        for _ in range(self._substeps):
            mujoco.mj_step(self.model, self.data)
        self.time += self._substeps * dt

        # 바퀴 엔코더 기반 오도메트리 (중점 적분)
        wl = float(self.data.qvel[self._wheel_dof[0]])
        wr = float(self.data.qvel[self._wheel_dof[1]])
        g = self.geometry
        v_odom = g.wheel_radius * (wl + wr) / 2.0
        w_odom = g.wheel_radius * (wr - wl) / g.track_width
        mid_yaw = prev[2] + w_odom * self.control_period / 2.0
        self._odom[0] = prev[0] + v_odom * math.cos(mid_yaw) * self.control_period
        self._odom[1] = prev[1] + v_odom * math.sin(mid_yaw) * self.control_period
        self._odom[2] = _wrap_to_pi(prev[2] + w_odom * self.control_period)

        x, y, yaw = self.pose
        v_body, w_body = self.body_velocity
        scan = self.get_scan()
        return SimSample(
            t=self.time,
            x=x,
            y=y,
            yaw=yaw,
            v=v_body,
            w=w_body,
            cmd_v=self._cmd[0],
            cmd_w=self._cmd[1],
            wheel_left=wl,
            wheel_right=wr,
            odom_x=self._odom[0],
            odom_y=self._odom[1],
            odom_yaw=self._odom[2],
            scan_min=float(scan.min()) if scan.size else self.lidar.max_range,
        )

    def run(
        self,
        duration: float,
        linear: float = 0.0,
        angular: float = 0.0,
        *,
        final_zero: bool = False,
    ) -> list[SimSample]:
        """일정 시간 동안 고정 (v, w) 로 주행하며 샘플을 수집한다.

        `final_zero=True` 면 마지막 1 제어 주기를 정지 명령으로 보내
        정지 거동까지 기록한다.
        """
        n = max(1, int(round(duration / self.control_period)))
        self.set_cmd_vel(linear, angular)
        samples: list[SimSample] = []
        for i in range(n):
            if final_zero and i >= n - 1:
                self.stop()
            samples.append(self.step())
        return samples

    def drive_path(
        self, segments: Sequence[tuple[float, float, float]]
    ) -> list[SimSample]:
        """(duration, v, w) 구간 목록을 순서대로 실행한다(경로/시나리오 실행용)."""
        out: list[SimSample] = []
        for duration, v, w in segments:
            out.extend(self.run(duration, v, w))
        return out

    # ── 계측 ────────────────────────────────────────────────────
    @property
    def pose(self) -> tuple[float, float, float]:
        """기준 자세 (x, y, yaw[rad]) — ground truth."""
        q = self.data.qpos
        o = self._free_qpos
        yaw = _quat_to_yaw(q[o + 3 : o + 7])
        return float(q[o]), float(q[o + 1]), yaw

    @property
    def odometry(self) -> tuple[float, float, float]:
        """바퀴 엔코더로 적분한 추정 자세 (x, y, yaw)."""
        return self._odom[0], self._odom[1], self._odom[2]

    @property
    def body_velocity(self) -> tuple[float, float]:
        """로봇 진행방향 기준 실측 (선속도, 각속도)."""
        _, _, yaw = self.pose
        cvel = self.data.cvel[self._robot_body]
        vx, vy = float(cvel[3]), float(cvel[4])
        v = vx * math.cos(yaw) + vy * math.sin(yaw)
        return v, float(cvel[2])

    def get_imu(self) -> dict[str, np.ndarray]:
        """IMU 센서값(자이로 [rad/s], 가속도 [m/s²]) — 로봇 좌표계."""
        out: dict[str, np.ndarray] = {}
        for name in ("imu_gyro", "imu_accel"):
            sid = self._mujoco.mj_name2id(
                self.model, self._mujoco.mjtObj.mjOBJ_SENSOR, name
            )
            adr = int(self.model.sensor_adr[sid])
            dim = int(self.model.sensor_dim[sid])
            out[name] = np.array(self.data.sensordata[adr : adr + dim], dtype=float)
        return out

    def get_scan(self) -> np.ndarray:
        """수평 2D LiDAR 스캔 [m]. 빔 순서는 angle_min(우, -fov/2) → angle_max(좌, +fov/2).

        인덱스가 커질수록 반시계(+y) 방향이므로 ROS sensor_msgs/LaserScan 규약과 같다.
        (Day 2 표기였던 "좌 → 우" 는 실제 배열과 반대여서 Day 3 테스트로 바로잡았다.)
        """
        mujoco = self._mujoco
        pnt = np.array(self.data.site_xpos[self._lidar_site], dtype=float)
        _, _, yaw = self.pose
        ranges = np.empty(self.lidar.beams, dtype=float)
        for i, off in enumerate(self._beam_offsets):
            a = yaw + off
            vec = np.array([math.cos(a), math.sin(a), 0.0])
            dist = mujoco.mj_ray(
                self.model,
                self.data,
                pnt,
                vec,
                self._geomgroup,
                1,  # 정적 지오메트리는 포함
                self._lidar_body,  # 스캐너 하우징(자기 자신)은 제외
                self._geomid,
            )
            if dist < 0:
                ranges[i] = self.lidar.max_range
            else:
                ranges[i] = float(
                    np.clip(dist, self.lidar.min_range, self.lidar.max_range)
                )
        return ranges

    # ── 로깅 ────────────────────────────────────────────────────
    @staticmethod
    def to_csv(samples: Sequence[SimSample], path: Path | str) -> Path:
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        fields = list(SimSample.__dataclass_fields__)
        with path.open("w", newline="", encoding="utf-8") as fp:
            writer = csv.DictWriter(fp, fieldnames=fields)
            writer.writeheader()
            for s in samples:
                writer.writerow(s.as_row())
        return path

    def summary(self, samples: Sequence[SimSample]) -> dict[str, object]:
        if not samples:
            return {}
        first, last = samples[0], samples[-1]
        dist = math.hypot(last.x - first.x, last.y - first.y)
        return {
            "model": str(self.model_path.name),
            "steps": len(samples),
            "sim_time_s": round(self.time, 3),
            "geometry": asdict(self.geometry),
            "start_pose": [
                round(first.x, 4),
                round(first.y, 4),
                round(math.degrees(first.yaw), 2),
            ],
            "end_pose": [
                round(last.x, 4),
                round(last.y, 4),
                round(math.degrees(last.yaw), 2),
            ],
            "delta_yaw_deg": round(math.degrees(_wrap_to_pi(last.yaw - first.yaw)), 2),
            "displacement_m": round(dist, 4),
            "odom_error_m": round(
                math.hypot(last.odom_x - last.x, last.odom_y - last.y), 4
            ),
            "mean_abs_v": round(float(np.mean([abs(s.v) for s in samples])), 4),
            "max_abs_w": round(float(np.max([abs(s.w) for s in samples])), 4),
            "scan_min_m": round(float(np.min([s.scan_min for s in samples])), 4),
        }


# ────────────────────────────── 유틸 ──────────────────────────────
def _wrap_to_pi(angle: float) -> float:
    return math.atan2(math.sin(angle), math.cos(angle))


def _quat_to_yaw(q: Sequence[float]) -> float:
    """MuJoCo quaternion (w, x, y, z) → yaw [rad]."""
    w, x, y, z = q
    return math.atan2(2.0 * (w * z + x * y), 1.0 - 2.0 * (y * y + z * z))


STRAIGHT_SPEED = 0.25  # [m/s]
TURN_RATE = 0.8  # [rad/s]

# 데모 경로: (duration[s], v[m/s], w[rad/s])
DEMOS: dict[str, list[tuple[float, float, float]]] = {
    # 직진 후 정지
    "straight": [(2.0, 0.30, 0.0), (0.5, 0.0, 0.0)],
    # 정사각형 1바퀴 (한 변 0.4 m, 회전 90°) — 시작 자세로 돌아오는지로 궤적 폐합도 확인
    "square": [
        seg
        for _ in range(4)
        for seg in (
            (0.4 / STRAIGHT_SPEED, STRAIGHT_SPEED, 0.0),
            (math.pi / 2 / TURN_RATE, 0.0, TURN_RATE),
        )
    ],
    # 제자리 회전 — 오도메트리/자이로 대조
    "spin": [(1.0, 0.0, 0.8), (0.3, 0.0, 0.0)],
    # 곡선 주행(원호)
    "arc": [(3.0, 0.25, 0.5), (0.5, 0.0, 0.0)],
}


def _print_report(
    sim: HeadlessDiffDriveSim, samples: Sequence[SimSample], demo: str
) -> None:
    s = sim.summary(samples)
    print(f"[{demo}] {s['model']} · {s['steps']} control ticks · {s['sim_time_s']} s")
    g = s["geometry"]
    print(
        f"  geometry: r={g['wheel_radius']:.3f} m, track={g['track_width']:.3f} m, "
        f"v_max={g['max_linear_speed']:.2f} m/s, w_max={g['max_angular_speed']:.2f} rad/s"
    )
    print(
        f"  start  : x={s['start_pose'][0]:+.3f} y={s['start_pose'][1]:+.3f} yaw={s['start_pose'][2]:+.1f}°"
    )
    print(
        f"  end    : x={s['end_pose'][0]:+.3f} y={s['end_pose'][1]:+.3f} yaw={s['end_pose'][2]:+.1f}°"
    )
    print(
        f"  delta_yaw={s['delta_yaw_deg']:+.1f}°  displacement={s['displacement_m']:.3f} m  odom_err={s['odom_error_m']:.3f} m"
    )
    print(
        f"  mean|v|={s['mean_abs_v']:.3f} m/s  max|w|={s['max_abs_w']:.3f} rad/s  scan_min={s['scan_min_m']:.3f} m"
    )
    imu = sim.get_imu()
    print(
        f"  imu    : gyro={np.round(imu['imu_gyro'], 3)} rad/s  "
        f"accel={np.round(imu['imu_accel'], 3)} m/s²"
    )
    scan = sim.get_scan()
    print(
        f"  scan   : {scan.size} beams, min={scan.min():.3f} m, "
        f"front={scan[scan.size // 2]:.3f} m, left={scan[-1]:.3f} m, right={scan[0]:.3f} m"
    )


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Headless MuJoCo diff-drive simulation"
    )
    parser.add_argument("--demo", choices=sorted(DEMOS) + ["scan"], default="straight")
    parser.add_argument(
        "--duration", type=float, default=None, help="데모 대신 고정 시간 주행"
    )
    parser.add_argument("--linear", type=float, default=0.3, help="[m/s]")
    parser.add_argument("--angular", type=float, default=0.0, help="[rad/s]")
    parser.add_argument("--model", default=str(DEFAULT_MODEL_PATH))
    parser.add_argument("--control-period", type=float, default=0.02)
    parser.add_argument("--lidar-beams", type=int, default=181)
    parser.add_argument("--csv", default=None, help="샘플 CSV 저장 경로")
    parser.add_argument("--json", action="store_true", help="요약을 JSON 으로 출력")
    args = parser.parse_args(argv)

    t0 = time.perf_counter()
    sim = HeadlessDiffDriveSim(
        args.model,
        control_period=args.control_period,
        lidar=LidarConfig(beams=args.lidar_beams),
    )
    load_s = time.perf_counter() - t0

    if args.demo == "scan":
        scan = sim.get_scan()
        print(
            f"scan: {scan.size} beams, min={scan.min():.3f} m, max={scan.max():.3f} m"
        )
        print("first 8:", np.round(scan[:8], 3).tolist())
        return 0

    if args.duration is not None:
        samples = sim.run(args.duration, args.linear, args.angular, final_zero=True)
    else:
        samples = sim.drive_path(DEMOS[args.demo])

    if args.csv:
        path = sim.to_csv(samples, args.csv)
        print(f"csv  : {path}")

    summary = sim.summary(samples)
    summary["load_time_s"] = round(load_s, 3)
    summary["realtime_factor"] = round(
        summary["sim_time_s"] / max(1e-9, time.perf_counter() - t0), 1
    )
    if args.json:
        print(json.dumps(summary, ensure_ascii=False, indent=2))
    else:
        _print_report(sim, samples, args.demo if args.duration is None else "fixed")
        print(f"  load={load_s:.3f}s  realtime_factor={summary['realtime_factor']}x")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
