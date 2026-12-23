---
name: trans-robot-sim-testing
description: >-
  Runbook for testing, regression-checking, and troubleshooting the trans_robot
  Gazebo simulation stack (192.168.3.189) and main-repo SIL-001/SIL-002 gates.
  Use when running simulation API retests, diagnosing waypoint_controller stalls,
  building the local .venv verification environment, or running SIL-001/SIL-002.
---

# trans_robot 仿真测试与主仓 SIL 验证指南

用于 `trans_robot` 仓库的仿真环境远程 API 回归测试、控制器排障，以及主仓 `SIL-001` / `SIL-002` 验证。

## 1. 环境与网络前置规则

- **禁用失效代理**：本机若存在失效代理（如 `127.0.0.1:7890`），访问内网 `192.168.3.189`、PyPI 或执行 Docker 构建时必须取消代理：
  - `curl`：`curl --noproxy '*' ...`
  - Shell / `pip` / `make`：`env -u http_proxy -u https_proxy -u HTTP_PROXY -u HTTPS_PROXY -u all_proxy -u ALL_PROXY ...`
  - Python `urllib`：`urllib.request.build_opener(urllib.request.ProxyHandler({}))`
- **远程部署边界**：`192.168.3.189` SSH 凭据按 `06_simulation/仿真环境/rules.md` A5 脱敏，无免密公钥时仅通过 HTTP/WS/MQTT 接口测试；修改 `sim/` 后在本地完成 `py_compile` 与单元测试，并向用户提供 `scp` + `docker compose restart sim-core` 热更新命令。

## 2. 仿真环境 API 回归与排障（192.168.3.189:8000）

1. **任务前置清理（遵守 rules.md B5/B9）**：
   - 先查 `GET /api/v1/tasks`，若存在未结束任务先 `DELETE /api/v1/tasks/{task_id}`（控制器忽略并发 `task_start`）；
   - 下发 `POST /api/v1/debug` `{"action": "reset_params"}` 与 `{"action": "rescue"}`，清除调试台改参残留并使小车复位原点 `(0,0)`；
   - 若测试过 `{"action": "gui_start"}`，结束后务必发送 `{"action": "gui_stop"}`，避免常驻 `gzclient` 占用大量 CPU。
2. **协议字段与 WS 实时采样注意**：
   - `GET /api/v1/tasks/{task_id}` 的状态字段为 `status`（如 `pending`/`running`/`done`），兼容读取 `data.get("status") or data.get("state")`；
   - `/ws/telemetry` 连接后会先回放最近 50 条历史消息，且 `status.ts` 为 13 位毫秒级时间戳。读取最新位姿时不要用本机秒级 `time.time()` 与 `ts` 比较，应先消费回放并等待至少 `1.0s` 获取最新 2Hz 实时帧。
3. **安全门改动必做双回归**：
   - 修改 `06_simulation/仿真环境/sim/src/sim_core/sim_core/waypoint_controller.py` 的激光防护逻辑后，必须**同时验证自由轨迹（`task_free=True`）和命名巡检点（`P01~P10`，`task_free=False`）**；
   - 命名巡检点距机柜仅 `0.3 m`（雷达实测约 `0.13–0.14 m`），驱动前向停障与原地旋转暂停门均需对命名点豁免，避免在 `P01` 触发 `hold=rotate` 死锁；若任务停滞，优先下发 35s 单点 `P01` 并实时打印 WS 的 `pose / front_min / hold` 定位根因。

## 3. 主仓 `.venv` 与 SIL-002 验证

1. **无 `ensurepip` 环境搭建 `.venv`**：
   ```sh
   python3 -m venv --without-pip .venv
   env -u http_proxy -u https_proxy -u HTTP_PROXY -u HTTPS_PROXY -u all_proxy -u ALL_PROXY \
     pip3 install -i https://pypi.tuna.tsinghua.edu.cn/simple \
     --target .venv/lib/python3.8/site-packages \
     -r 08_verification/requirements.txt paho-mqtt
   ```
2. **执行静态与运行时契约测试**：
   - 静态门禁：`.venv/bin/python 08_verification/check_repository.py`（核对 `JSON Schema: meta-schema valid; 4 positive and 7 negative cases passed.`，以及本次新增/修改文件 0 报错）；
   - 运行时回环：`.venv/bin/python 06_simulation/tests/test_sil002_mqtt_contract.py`（通过真实 MQTT Broker 验证 4 合法 + 7 非法 = 11/11 全通过）。

## 4. 主仓 SIL-001 无头仿真骨架冒烟

1. **构建与启动**：优先运行 `make sim-up`（取消失效代理变量）。若宿主机既有容器占满 Docker 默认新建子网池导致建网失败，**不要修改受控的 `07_deploy/docker-compose.sim.yml`**，改用临时 override 文件指定 `services.simulation.network_mode: bridge` 复用默认桥接网络启动。
2. **验证与清理**：
   - 确认 `gazebo-1`、`parameter_bridge-2`、`robot_state_publisher-3` 启动无报错；
   - 在容器内显式带消息类型采样两次 `/clock`，确认时间戳连续递增：
     ```sh
     source /opt/ros/jazzy/setup.bash
     ros2 topic info -v /clock
     timeout 8 ros2 topic echo /clock rosgraph_msgs/msg/Clock --once
     sleep 2
     timeout 8 ros2 topic echo /clock rosgraph_msgs/msg/Clock --once
     ```
   - 采集镜像 ID（`docker image inspect diy-inspection-robot/sim:dev --format '{{.Id}}'`）与日志后，立即执行 `down` 清理容器。
