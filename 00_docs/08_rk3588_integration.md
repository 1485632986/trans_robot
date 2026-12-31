# RK3588 底盘集成与离线回归

2026-12-31 · 基于 `1dc80b8` 的 J57 与 R3 资料。首轮按 [07 单机交接](07_motor57_rk3588_handoff.md) 完成 M0，记录仓库版本、摘要、设备枚举与占用。M1～M4 的接线、握手、单机复测和异常处理以该文档为准。本页补充机架、M5 双轮和 M6 实际里程的开发入口。

## 当前进度

| 日期与环境 | 已完成 | 尚不能据此判断 |
| --- | --- | --- |
| 12 月 23 日，Windows + ESP32 | [无电机报告](../08_verification/05_mcu_bench_report.md)记录 120 秒、1200 条目标、20 轮超时 | 实体电机停止或驱动输出 |
| 12 月 24 日，RK3588 + CH340 雷达 + CH343 | [H1～H4 追加复测](../08_verification/06_rk3588_usb_hub_concurrency_report.md)记录 600.12 秒、4205 帧、约 7.006 Hz、CRC 和丢圈均 0，8575 ACK 全接受，锁存与无反馈禁发里程计通过 | 同一板当前的固件、运动制动、带相机的供电余量 |
| 12 月 25 日，RK3588 + 仿真服务器 | [报告第 5 节](../08_verification/07_offline_and_sim_integration_report.md)记录 ARM64 37 项单测、实板控制链 3/3，另有仿真抓拍去重及 P01～P04 里程计路线 | 实板的速度值是预览目标。仿真机的 odom 巡检不计入实车验收 |
| 12 月 31 日，电脑 COM5 + J57 + 一台 ISS1-57 | [R3 原始记录](datasheets/57电机/R3/ISS1-57-R3-test-20261231.md)确认静止供电、开关通断、A400 顺时针、B400 逆时针，均从轴伸端看。结束时 OUTPUT 关、S1 锁、COM5 释放 | 第二台、实测角度、带轮传动、运动中急停、EN、报警、实测轮速 |
| R02 机架 | [采购进度与图例](datasheets/机械器材/outputs/01a2c65e-fd80-7db0-bc29-d4463013bbc2/R02-机架采购进度.xlsx)当前按报价计入 9 项。B3、C1、C2 未采购。B4、B5b、C3、C4、C5 待核对 | 采购登记不代表装车。72 套 M6×12 已分配给 B2a、B2b、B5a，第二次采购前查库存。R02 板孔、带槽和承载仍待试装 |

[共享任务板](05_progress_board.md#motor57-handoff) · [R3 电路与测点](../01_hardware/electrical/r3_motor_bench.md) · [R02 机械评审](../01_hardware/mechanical/frame_r02/README.md) · [整车台架表](../08_verification/03_bench_bringup_checklist.md)

## 无设备回归

M0 之后可独立推进。主机检查不打开串口。容器回归不传入 USB 设备，使用虚拟串口，不依赖现场上电。若 RK3588 尚未接线，继续做本节和下一节的离线工作。

```sh
git status -sb
git rev-parse HEAD
uname -m
python3 08_verification/check_motor57_offline.py
python3 -X utf8 08_verification/check_repository.py
```

- 离线脚本只在临时目录编译并运行 J57、运动核心、底盘运行时三组主机 C 测试，再跑雷达、标定、里程计同步、速度仲裁和安全监督的纯 Python 测试。需要宿主 C11 编译器。静态检查依赖 [requirements.txt](../08_verification/requirements.txt)，记录具体 WARN、跳过项和失败。
- 先核对 `docker image inspect trans-robot-lidar:slam-20261223`。镜像属于历史环境。若仍可用，在没有映射任何设备的容器内构建五包并执行 ROS 虚拟串口测试。保留仓库层级，测试会按相对路径查找 `08_verification`、URDF 和协议。不要挂载主机 Docker 套接字。

```sh
docker run --pull=never --rm --network none -v "$PWD:/repo:ro" \
  trans-robot-lidar:slam-20261223 bash -ec '
    source /opt/ros/jazzy/setup.bash
    mkdir -p /tmp/rk-work
    cd /tmp/rk-work
    colcon build --base-paths /repo/04_robot_ws/src --packages-select \
      bot_description bot_driver bot_nav bot_bringup bot_mission
    source install/setup.bash
    cd /repo
    PYTHONDONTWRITEBYTECODE=1 python3 -m pytest -q -rs -p no:cacheprovider \
      04_robot_ws/src/bot_driver/test 04_robot_ws/src/bot_mission/test
  '
```

本轮在 Windows 已通过三组主机 C 测试、23 项 Python 离线测试和 J57 的 ESP-IDF 5.5.7 目标编译。未重刷板卡，未在 RK3588 重新运行容器。镜像缺包、测试跳过或缺设备要单独记录，不能沿用历史的通过数。

## M5、M6 开发与验收

| 编号 | 工作与入口 | 何时算完成 |
| --- | --- | --- |
| M5 离线换算 | [motion_core.c](../03_firmware/mcu_base/main/motion_core.c) 的 `motion_rpm_to_step_hz` 目前只乘满步与细分。区分电机每圈脉冲、减速比、轮端 RPM 和左右方向，先在 [host_test](../03_firmware/mcu_base/host_test/) 补边界测试 | 保留旧 bench 与默认配置的回归。另加 R02 候选参数用例，覆盖正反向、零速、换向过零、比例只乘一次及上限拒绝。不得把候选值直接写成现场默认 |
| M5 离线控制 | [app_main.c](../03_firmware/mcu_base/main/app_main.c) 当前只驱动 bench 会话。[chassis_runtime.c](../03_firmware/mcu_base/main/chassis_runtime.c) 与 [HAL](../03_firmware/mcu_base/main/stepper_hal.h) 已有主机测试。设计独立实车模式、故障输入与协议协商 | 用假 HAL 和虚拟串口验证启动禁能、超时、报警、急停锁存、显式清故障后零目标、断线重连不复动。保留 bench 默认禁能和 [桥接识别约束](../04_robot_ws/src/bot_driver/bot_driver/mcu_bridge.py) |
| C0、M3～M4 现场确认 | [R3](../01_hardware/electrical/r3_motor_bench.md) 核对第二台铭牌、拨码和方向。确认 5 V 与 12 V 分路、保险、硬切动力与防重启、EN 默认态、独立 AM 回传、急停反馈、两侧 GPIO 和真实测速方案 | 每台留照片、测点、示波器波形、条件与结果。回填 [引脚表](../01_hardware/electrical/pinout_map.csv)、[供电表](../01_hardware/electrical/power_budget.csv) 和 [台架检查表](../08_verification/03_bench_bringup_checklist.md)。R3 的 11/12 仅验证单机静态通断 |
| M5～M6 实物联调 | 现场评审后才接真实 HAL。在有旁站、固定与独立硬切能力的台架，先单侧后双侧，实测换向、失联、复位、驱动报警、运动急停、停止时间和距离 | 无自起动、故障后不恢复旧指令，按已冻结指标验收。实测两轮反馈附方向、时戳、单位、有效标志。任一反馈失效时保持 `feedback_valid=false`，不发 `/odom` 和动态 `odom → base_link` |
| L1 可并行，L2～L4 依序 | [雷达接手表](05_progress_board.md#lidar-handoff)。L1 用 0.50 m 标靶和装车外参。L2 接入实测双轮 RPM 并检查扫描时间覆盖。L3 低速移动建图。L4 实车定位、导航、避障和任务 | [标定](../08_verification/check_lidar_calibration.py)、[同步](../08_verification/check_odom_and_sync.py)、[移动地图](../08_verification/check_mobile_slam.py) 分别留证。静止建图的固定 TF 不可用于行驶。更新实际轮廓及雷达姿态后再做 [现场验收](../08_verification/04_field_acceptance_report.md) |

### R02 与 R3 的换算基准

- 旧资料曾按 1600 脉冲/电机圈估算。运动核心默认 `200 × 16 = 3200`。R3 [被测电机拨码](datasheets/57电机/R3/iss1-57-7200.jpg) 为 7200，第二台需单独确认。
- R02 已购 20 齿主动轮、60 齿从动轮和 5M420-15 同步带各两件。按 3∶1 传动，若电机确为 7200，则轮端一圈需要 `7200 × 60 / 20 = 21600` 脉冲。**离线算例**为轮端 1 rpm 对应 360 Hz，轮端 0 rpm 对应 0 Hz。裸轴 400 脉冲约 20°，装上传动后轮端理论约 6.67°。这些数值不能作为传感器读数。
- [bench_protocol.c](../03_firmware/mcu_base/main/bench_protocol.c)、运动核心和 [odom_node.py](../04_robot_ws/src/bot_driver/bot_driver/odom_node.py) 现用半径 0.065 m、轮距 0.350 m。R02 名义半径 0.0625 m、轮距约 0.409 m，含胎宽约 0.450 m。需测带载滚动周长、有效轮距和含外伸件轮廓，统一 [URDF](../04_robot_ws/src/bot_description/urdf/inspection_robot.urdf) 和 [Nav2 配置](../04_robot_ws/src/bot_nav/config/nav2_params.yaml)。机械图与出厂设置变化时重算。

## 记录方式

新增实测记录时沿用 [单机交接第 5 节](07_motor57_rk3588_handoff.md) 的格式，在 [共享任务板](05_progress_board.md) 顶部追加提交号、测试环境、结果和阻塞项。容器测试单列通过、失败和跳过数。固件编译成功、现场观察和实测反馈各有独立的验收范围。
