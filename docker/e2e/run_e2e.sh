#!/usr/bin/env bash
# ─────────────────────────────────────────────────────────────────────────────
# Day 10 — ROS2 E2E 스모크 진입점 (로컬·Docker 공용)
#
#   docker/e2e/run_e2e.sh                 # rclpy 있으면 실환경 프로브, 없으면 계약 테스트
#   docker/e2e/run_e2e.sh --contract-only # 계약 테스트만 (CI·노트북)
#   docker/e2e/run_e2e.sh --ros2-only     # rclpy 없으면 실패 (컨테이너 검증용)
#   docker/e2e/run_e2e.sh --print-plan    # 무엇이 돌지 출력만
#   docker/e2e/run_e2e.sh --json --duration 6   # 남는 인자는 프로브로 전달
#   docker/e2e/run_e2e.sh --ros2-only --artifacts-dir reports/nightly/run1
#                                             # 증적 4종(probe·timeline·topics·env)을 남긴다
#
# 왜 두 갈래인가: 이 저장소는 rclpy 없이도 안전 코어·시나리오·CI 가 전부 돌아야 하고
# (README §1), 동시에 "실제 ROS2 토픽으로도 돈다"는 증거가 필요하다. 그래서 같은 진입점이
# 환경을 보고 알맞은 검사를 고른다 — 로컬 노트북은 계약, 컨테이너는 실환경.
#
#   docker compose -f docker/docker-compose.yml run --rm e2e
# ─────────────────────────────────────────────────────────────────────────────
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(cd "${HERE}/../.." && pwd)"
cd "${ROOT}"

# 저장소 루트를 import 경로에 둔다.
#   프로브를 `python3 docker/e2e/ros2_e2e_probe.py` 로 파일 경로 실행하면 sys.path[0] 이
#   docker/e2e 가 되어 `fault_injector`·`sim` 이 보이지 않는다(ModuleNotFoundError). 이미
#   들어 있으면 건너뜀 — 컨테이너(Dockerfile ENV)·로컬 어느 쪽에서 돌려도 한 번은 든다.
case ":${PYTHONPATH:-}:" in
  *":${ROOT}:"*) ;;
  *) export PYTHONPATH="${ROOT}${PYTHONPATH:+:${PYTHONPATH}}" ;;
esac

MODE="auto"
FORWARD=()
ARTIFACTS_DIR=""
prev=""
for arg in "$@"; do
  case "${arg}" in
    --contract-only) MODE="contract" ;;
    --ros2-only)     MODE="ros2" ;;
    --print-plan)    MODE="plan" ;;
    *)               FORWARD+=("${arg}") ;;
  esac
  if [ "${prev}" = "--artifacts-dir" ]; then ARTIFACTS_DIR="${arg}"; fi
  prev="${arg}"
done

if python3 -c 'import rclpy' >/dev/null 2>&1; then
  HAVE_ROS2=1
else
  HAVE_ROS2=0
fi

if [ "${MODE}" = "plan" ]; then
  echo "[e2e] repo = ${ROOT}"
  echo "[e2e] rclpy = ${HAVE_ROS2}"
  echo "[e2e] artifacts = ${ARTIFACTS_DIR:-none}"
  if [ "${HAVE_ROS2}" = "1" ]; then
    echo "[e2e] plan = docker/e2e/ros2_e2e_probe.py (실제 ROS2 노드 3개: bridge · proxy · monitor)"
  else
    echo "[e2e] plan = python3 -m pytest -q tests/e2e (스텁 프로토콜 계약)"
  fi
  exit 0
fi

if [ "${MODE}" = "contract" ]; then
  echo "[e2e] 프로토콜 계약 테스트 — tests/e2e (rclpy 불필요)"
  exec python3 -m pytest -q tests/e2e
fi

if [ "${MODE}" = "ros2" ] && [ "${HAVE_ROS2}" = "0" ]; then
  echo "[e2e] --ros2-only 인데 rclpy 가 없습니다." >&2
  echo "      docker compose -f docker/docker-compose.yml run --rm e2e" >&2
  exit 3
fi

if [ "${HAVE_ROS2}" = "1" ]; then
  echo "[e2e] 실환경 ROS2 프로브 — /cmd_vel_in → /cmd_vel → /odom_faulty · /scan_faulty · /estop"
  exec python3 docker/e2e/ros2_e2e_probe.py "${FORWARD[@]+"${FORWARD[@]}"}"
fi

echo "[e2e] rclpy 없음 — 실환경 프로브 대신 프로토콜 계약 테스트로 대체합니다."
echo "      (실제 ROS2 흐름: docker compose -f docker/docker-compose.yml run --rm e2e)"
exec python3 -m pytest -q tests/e2e
