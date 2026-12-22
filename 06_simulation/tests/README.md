# SIL 用例入口

当前无自动化运动测试。先按 `08_verification/02_sil_test_report.md` 建立用例与证据，再按模块加入 pytest / launch_testing。

首轮烟测：`make sim-up` 后容器持续运行，Gazebo 无解析错误，`/clock` 持续更新；当前世界中的底盘为静态示意块，不能据此签署导航、避障或巡检通过。后续才增加可运动模型、雷达、地图和场景回归。
