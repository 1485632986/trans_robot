# 初始化仓库自检记录

本记录随初始化结构提交，记录的是仓库静态检查，不是 SIL、台架或现场验收报告。

| 检查 | 结果 | 证据 / 范围 |
| --- | --- | --- |
| MQTT JSON 语法 | 通过 | python -m json.tool |
| JSON Schema 合法性 | 通过 | Draft 2020-12 元 Schema 校验 |
| MQTT 消息契约 | 通过 | 四类合法消息与七个非法消息用例；含日期格式负例 |
| Makefile | 静态检查通过 | 必需目标完整，配方为 Tab，无 CRLF；本机无 make，未运行 make help |
| 新建文本编码与换行 | 通过 | UTF-8、无 BOM、LF、文件尾换行；.gitkeep 允许空文件 |
| 原始资料完整性 | 通过 | 70/70 个本地原文件 SHA-256 与迁移前相同 |
| Git 原资料收录策略 | 通过 | 43 个纳入 Git，27 个仅本地保留；逐项见迁移清单 |
| 大文件和生成物 | 通过 | 候选单文件最大 944237 字节；无超过 50 MB 文件或禁止产物 |
| 敏感信息扫描 | 未检出候选命中 | 扫描敏感文件名、私钥头、常见令牌、硬编码密码和网络登录字面量；匹配值不输出 |
| Compose | 静态检查通过 | YAML 语法、官方 Compose specification JSON Schema、构建上下文与 Dockerfile 路径 |
| ROS 骨架 | 静态检查通过 | 四个 package.xml、ament_cmake 类型与包名、Python 启动文件语法 |
| 硬件与仿真文件 | 静态检查通过 | 三份 CSV 列数一致，URDF/SDF XML 可解析 |
| 清理入口 | 通过只读预演 | clean_build.py --dry-run；不实际删除构建目录 |

27 个本地保留文件包括：安装包、压缩包、预编译固件、刷机缓存/日志、Thumbs.db，以及含硬编码网络凭据的两个 ESP32 供应商示例 network.py、socket.py。全部原文件仍在迁移后的本地资料目录中；不为通过门禁而修改其内容。

质量检查使用仓库内受忽略的 `.venv`，依赖见 `requirements.txt`。原厂资料保留原编码与换行，`.gitattributes` 对该目录使用 `-text`，防止 Git 改写原始字节；新建受控文本使用 LF。

本机未安装 GNU Make、Docker、colcon、ESP-IDF，因此未执行 make help、镜像构建/启动、ROS 编译、固件编译/烧录、udev/systemd 安装或实机测试。四阶段检查表保持“未执行”。后续在相应 Linux/ROS/ESP-IDF 环境运行并附实测证据。
