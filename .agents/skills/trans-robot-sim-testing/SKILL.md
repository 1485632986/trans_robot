---
name: trans-robot-sim-testing
description: >-
  Runbook for testing, regression-checking, and troubleshooting the trans_robot
  Gazebo simulation stack (192.168.3.189), main-repo SIL-001~007 gates, L1~L4
  lidar/odom/SLAM/Nav2 offline verification, and isolated ROS 2 Jazzy builds.
  Use when running simulation API retests, diagnosing waypoint_controller stalls,
  building .venv, running SIL/L1~L4 regression suites, or verifying colcon builds.
---

# trans_robot 仿真测试与主仓 SIL 验证指南

用于 `trans_robot` 仓库的仿真环境远程 API 回归测试、控制器排障，以及主仓 `SIL-001` / `SIL-002` 验证。

## 1. 环境与网络前置规则

- **禁用失效代理**：本机若存在失效代理（如 `127.0.0.1:7890`），访问内网 `192.168.3.189`、PyPI 或执行 Docker 构建时必须取消代理：
  - `curl`：`curl --noproxy '*' ...`
  - Shell / `pip` / `make`：`env -u http_proxy -u https_proxy -u HTTP_PROXY -u HTTPS_PROXY -u all_proxy -u ALL_PROXY ...`
  - Python `urllib`：`urllib.request.build_opener(urllib.request.ProxyHandler({}))`
- **远程部署边界与热更新**：`192.168.3.189` SSH 凭据按 `06_simulation/仿真环境/rules.md` A5 脱敏，绝不写入仓库文件、日志或提交；无授权凭据时仅通过 HTTP/WS/MQTT 测试。获授权热部署 `sim/src/sim_core/` 补丁时：先备份原文件至 `/tmp/` 并核对远端与本地 `sha256sum` 一致，随后直接执行 `docker restart dc-sim-core`（不要仅依赖 `docker compose restart sim-core`，实测可能未实际重启容器），并通过 `docker logs --since 40s dc-sim-core` 核验 `entrypoint.sh` 自动完成 `colcon build --symlink-install` 与全节点上线。

## 2. 仿真环境 API 回归与排障（192.168.3.189:8000）

1. **任务前置清理（遵守 rules.md B5/B9）**：
   - 先查 `GET /api/v1/tasks`，若存在未结束任务先 `DELETE /api/v1/tasks/{task_id}`（控制器忽略并发 `task_start`）；
   - 下发 `POST /api/v1/debug` `{"action": "reset_params"}` 与 `{"action": "rescue"}`，清除调试台改参残留并使小车复位原点 `(0,0)`；
   - 若测试过 `{"action": "gui_start"}`，结束后务必发送 `{"action": "gui_stop"}`，避免常驻 `gzclient` 占用大量 CPU。
2. **协议字段与 WS 实时采样注意**：
   - 存在路由或字段疑问时先查 `GET /openapi.json`；现网已验证契约：
     - `GET /api/v1/health` 返回 `{"status":"ok","mqtt":true,"tasks":N}`（不含 `sim_online` 字段）；
     - `POST /api/v1/tasks` 使用 `{"points":["P01",...],"loop":false}`，查询 `GET /api/v1/tasks/{task_id}` 的完成终态为 `status == "done"`（兼容读取 `status or state`）；
     - 故障注入走 `POST /api/v1/sim/inject`（如 `{"type":"comm_loss","duration":10.0}`，验证 `risk.md R4` 时确认 `dc-sim-core` 日志同时出现 `dropped MQTT publish` 与 `dropped inbound MQTT cmd`，且 `/api/v1/debug` `{"action":"rescue"}` 仍畅通）；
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

## 5. 主仓 SIL-002~007、L1~L4 全量回归与四包编译

1. **全套 Python 自动化回归（25 项单测 + 11 项 Broker 回环）**：
   ```sh
   PYTHONPATH=04_robot_ws/src/bot_driver:04_robot_ws/src/bot_nav:05_edge_bridge \
     .venv/bin/python -m unittest -v \
     04_robot_ws/src/bot_driver/test/test_lidar.py \
     04_robot_ws/src/bot_driver/test/test_l1_calibration.py \
     04_robot_ws/src/bot_driver/test/test_l2_odom_sync.py \
     06_simulation/tests/test_l3_mobile_slam.py \
     06_simulation/tests/test_l4_nav2_and_sil006.py \
     06_simulation/tests/test_sil003_005_serial_safety.py \
     06_simulation/tests/test_sil007_mqtt_resilience.py \
     && .venv/bin/python 06_simulation/tests/test_sil002_mqtt_contract.py
   ```
2. **ROS 2 Jazzy 四包离线隔离编译验证（不污染宿主机）**：
   修改 `04_robot_ws/src/` 任意包的 `CMakeLists.txt`、`package.xml` 或 Python 模块后，使用已构建的 `diy-inspection-robot/sim:dev` 镜像只读挂载编译并验证模块导入：
   ```sh
   docker run --rm --network none -v "$PWD/04_robot_ws/src:/tmp/ws/src:ro" \
     diy-inspection-robot/sim:dev bash -c \
     "source /opt/ros/jazzy/setup.bash && cd /tmp/ws && colcon build --symlink-install \
      && source install/setup.bash && python3 -c 'import bot_driver, bot_driver.lidar, bot_driver.odometry, bot_driver.serial_protocol, bot_nav, bot_nav.route_planner; print(\"ROS2 Jazzy imports OK\")'"
   ```
3. **L1~L4 关键协议细节**：
   - `bot_driver.scan_stream` 导出的 ndjson 键名为 `start`（rad）、`step`（rad）、`mm`（毫米或 `null`），而非 `angle_min` / `ranges`；
   - 顺时针雷达（`lidar_node.py`）输出**负 `time_increment`**（`ranges[0]` 最晚、`ranges[-1]` 最早），检验 TF 覆盖必须同时检查 `min/max(stamp, stamp + (bins - 1) * time_increment)`。

## 6. 实机验收边界与 Git 协作规范

- **严守实机与离线边界**：离线/仿真验证通过仅代表软件与配置就绪（在 `00_docs/05_progress_board.md` 标为 `🚧`），**绝不可冒充现场物理标靶（L1）、底盘编码器实测（L2）、实车移动建图（L3）或实车导航授权（L4）通过**。
- **门禁如实口径**：`06_simulation/仿真环境/` 中仍有 25 项 `check_repository.py` 既有失败（`.png` / `logs/` / `deploy.ps1`），在清理或适配白名单前**仅声明“本次新增与修改文件 0 报错”，不得将全仓门禁标为通过**。
- **多端同步与提交**：开始接手任务前先 `git pull --ff-only origin main` 并核对 `00_docs/05_progress_board.md`；本机若遇 `systemd-resolved` 无法解析 `github.com`，使用 `GIT_SSH_COMMAND='ssh -o HostName=20.205.243.166'` 绕过 DNS（不修改 `/etc/resolv.conf`）；本机未设全局 git 作者时，通过 `git -c user.name=<author> -c user.email=<email> commit` 沿用仓库既有提交者，不改动全局配置。
