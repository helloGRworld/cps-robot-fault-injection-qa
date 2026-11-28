# syntax=docker/dockerfile:1
#
# ROS2 Humble + MuJoCo (+ Robot Framework) 검증 환경
#   - 공식 이미지가 linux/amd64, linux/arm64 멀티 아키텍처를 제공하므로
#     Apple Silicon(M1)과 Intel/AMD 호스트에서 같은 파일을 쓴다.
#   - 헤드리스 렌더링은 OSMesa 소프트웨어 렌더러로 처리한다(MUJOCO_GL=osmesa).
#
FROM ros:humble-ros-base

ARG TARGETARCH=arm64
LABEL org.opencontainers.image.title="cps-robot-fault-injection-qa" \
      org.opencontainers.image.description="ROS2 + MuJoCo + Robot Framework fault-injection QA environment" \
      org.opencontainers.image.base.name="ros:humble-ros-base"

ENV DEBIAN_FRONTEND=noninteractive \
    MUJOCO_GL=osmesa \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    ROS_DOMAIN_ID=42

# MuJoCo headless 렌더링에 필요한 GL/OSMesa 런타임과 pip
RUN apt-get update && apt-get install -y --no-install-recommends \
        python3-pip \
        libgl1 \
        libosmesa6 \
        git \
        iproute2 \
        iputils-ping \
        net-tools \
    && rm -rf /var/lib/apt/lists/*

# Python 의존성 (mujoco·numpy·matplotlib·robotframework·pytest·pyyaml)
COPY requirements.txt /tmp/requirements.txt
RUN python3 -m pip install --upgrade pip \
    && python3 -m pip install -r /tmp/requirements.txt \
    && rm /tmp/requirements.txt

WORKDIR /workspace

# 소스는 compose 볼륨으로 마운트해서 쓰고, 이미지에는 기본 진입점만 둔다.
CMD ["bash"]
