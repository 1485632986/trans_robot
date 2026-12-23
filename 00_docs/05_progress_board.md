# 00_docs/05_progress_board.md · 共享进度板

> 主仓级集成进度看板：记录跨目录、跨子项目的集成里程碑与待办。
> 各子项目自身的详细进度仍以目录内的单一事实源为准（如 `06_simulation/仿真环境/status.md`）。
> 约定：完成阶段性工作后在表格顶部追加一行；状态 ✅ 完成 / 🚧 进行中 / ⏸ 待启动 / ❌ 受阻；负责人署名或写 lead。

| 日期 | 事项 | 负责人 | 状态 | 产出 / 备注 |
| --- | --- | --- | --- | --- |
| 2026-12-23 | 仿真子项目「仿真环境」整体并入 `06_simulation/`（Gazebo11+ROS2Humble+网关+MQTT+视频完整栈） | lead | ✅ | 新增 `06_simulation/README.md`；主仓 README 目录职责表同步更新 |
| 2026-12-23 | 服务器凭据脱敏（rules.md A5：agent.md / rules.md / deploy/deploy.ps1） | lead | ✅ | 真实凭据仅内网渠道分发，不入公网仓库 |
| 2026-12-23 | 建立本共享进度板（00_docs/05_progress_board.md） | lead | ✅ | 后续集成事项在此登记 |
| — | 骨架（worlds/launch/tests）与「仿真环境」完整栈的 launch/包结构统一评估 | 待认领 | ⏸ | 建议先完成平台↔仿真端到端对接 |
| — | `07_deploy/docker-compose.sim.yml` 与 `仿真环境/deploy/docker-compose.yml` 编排边界梳理 | 待认领 | ⏸ | 两套 compose 并存，先明确使用场景 |
