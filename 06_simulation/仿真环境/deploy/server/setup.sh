#!/usr/bin/env bash
# 服务器一次性准备（幂等）：docker-compose-plugin 补装 + registry 镜像源 + nvidia runtime 注册
# 网络探测结论（2026-12-22）：TUNA 全可达；docker hub 与多数国内镜像源不可达；
# 可用 registry 镜像源: docker.1panel.live（daemon.json 中旧镜像源全部失效，统一替换）
set -uo pipefail
LOG() { echo "[setup] $*"; }
MIRROR_HOST="${REGISTRY_MIRROR:-https://docker.1panel.live}"
TUNA_DOCKER="https://mirrors.tuna.tsinghua.edu.cn/docker-ce/linux/ubuntu"

# 1) docker-compose-plugin：经 TUNA docker-ce 仓库安装（失败退 pip v1）
if docker compose version >/dev/null 2>&1; then
  LOG "compose v2 OK"
elif command -v docker-compose >/dev/null 2>&1; then
  LOG "docker-compose v1 OK"
else
  LOG "配置 TUNA docker-ce 仓库并安装 docker-compose-plugin"
  install -m 0755 -d /etc/apt/keyrings
  if wget -qO /etc/apt/keyrings/docker.asc "$TUNA_DOCKER/gpg" \
     && echo "deb [signed-by=/etc/apt/keyrings/docker.asc] $TUNA_DOCKER focal stable" > /etc/apt/sources.list.d/docker.list \
     && apt-get update -qq \
     && apt-get install -y -qq docker-compose-plugin >/dev/null 2>&1 \
     && docker compose version >/dev/null 2>&1; then
    LOG "docker-compose-plugin 已安装（TUNA）"
  else
    LOG "apt 安装失败，退回 pip docker-compose v1"
    command -v pip3 >/dev/null 2>&1 || apt-get install -y -qq python3-pip >/dev/null 2>&1
    pip3 install --quiet docker-compose && LOG "docker-compose v1 已安装（pip）" || LOG "ERROR: compose 安装失败，需人工介入"
  fi
fi

# 2) daemon.json：registry 镜像源 + nvidia runtime（合并写入，单次 reload）
if docker info 2>/dev/null | grep -qi nvidia; then
  LOG "nvidia runtime 已注册（跳过 daemon.json 变更）"
else
  RUNNING=$(docker ps -q 2>/dev/null | wc -l)
  LOG "改写 daemon.json（registry-mirrors=$MIRROR_HOST + nvidia runtime；运行容器数: ${RUNNING}）"
  python3 - "$MIRROR_HOST" <<'PY'
import json, sys
p = '/etc/docker/daemon.json'
try:
    d = json.load(open(p))
except Exception:
    d = {}
d['registry-mirrors'] = [sys.argv[1]]
d.setdefault('runtimes', {})['nvidia'] = {'path': 'nvidia-container-runtime', 'runtimeArgs': []}
json.dump(d, open(p, 'w'), indent=2)
print('daemon.json updated')
PY
  if command -v nvidia-ctk >/dev/null 2>&1; then
    nvidia-ctk runtime configure --runtime=docker >/dev/null 2>&1 && LOG "nvidia-ctk 校验完成"
  fi
  systemctl reload docker 2>/dev/null || systemctl restart docker
  sleep 3
  if docker info 2>/dev/null | grep -qi nvidia; then
    LOG "nvidia runtime 注册成功"
  else
    LOG "WARN: nvidia runtime 未生效，请将 USE_SOFTWARE_RENDER=1 退回软渲染"
  fi
fi

# 3) registry 拉取自检（小镜像）
if docker pull eclipse-mosquitto:2 >/dev/null 2>&1; then
  LOG "registry 拉取自检 OK（eclipse-mosquitto:2）"
else
  LOG "WARN: registry 拉取失败，请检查镜像源 $MIRROR_HOST"
fi

# 4) 部署根目录
mkdir -p /opt/inspection-sim
LOG "done"
