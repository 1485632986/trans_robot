"""独立进程的 ROS 2 MCU 串口桥节点。

职责：
- 独占打开已核验的 ESP32-S3 串口（默认不猜测端口，必须显式传入 port）；
- 维护 hello 握手、10 Hz 心跳、ACK/序号校验、状态解包与失联复位；
- 发布 /mcu/status（原始状态与桥接统计 JSON）及 /mcu/connected（Bool）；
- 仅在 forward_cmd_vel:=true 时转发 /cmd_vel；
- 严禁在 feedback_valid=false 或缺少真实轮速时伪造 /odom 或 TF。
"""

import json
import os
import time

from geometry_msgs.msg import Twist
import rclpy
from rclpy.executors import ExternalShutdownException
from rclpy.node import Node
import serial
from std_msgs.msg import Bool, String

from .mcu_bridge import McuSerialClient


class McuBridgeNode(Node):
    """ESP32-S3 独立 ROS 2 串口桥节点。"""

    def __init__(self) -> None:
        super().__init__("mcu_bridge_node")
        self.port = None
        self.client = None
        self.forward_cmd_vel = False
        self.last_log_mono = 0.0
        self.last_conn_pub_mono = 0.0
        self._last_conn_val = None

    def start(self) -> None:
        def param(name, default):
            return self.declare_parameter(name, default).value

        device = str(param("port", ""))
        baudrate = int(param("baudrate", 115200))
        heartbeat_hz = float(param("heartbeat_hz", 10.0))
        require_bench = bool(param("require_bench_mode", True))
        expected_fw_prefix = str(param("expected_firmware_prefix", "0."))
        self.forward_cmd_vel = bool(param("forward_cmd_vel", False))
        status_timeout_s = float(param("status_timeout_s", 1.0))

        if not device:
            raise ValueError("必须显式指定 MCU 串口路径参数 port（如 /dev/inspection_mcu）")
        if self.get_parameter("use_sim_time").value:
            raise ValueError("硬件 MCU 串口桥禁止启用 use_sim_time=true")
        if heartbeat_hz <= 0.0:
            raise ValueError("heartbeat_hz 必须大于 0")

        self.pub_status = self.create_publisher(String, "/mcu/status", 20)
        self.pub_connected = self.create_publisher(Bool, "/mcu/connected", 10)
        self.create_subscription(Twist, "/cmd_vel", self._on_cmd_vel, 10)
        self.create_subscription(String, "/mcu/stop", self._on_stop, 10)
        self.create_subscription(String, "/mcu/resume", self._on_resume, 10)

        self.port = serial.Serial(
            port=None,
            baudrate=baudrate,
            timeout=0,
            write_timeout=0.5,
            exclusive=True if os.name == "posix" else None,
        )
        # 禁止打开串口时拉低 DTR/RTS 意外触发 ESP32 复位
        self.port.dtr = False
        self.port.rts = False
        self.port.port = device
        self.port.open()

        self.client = McuSerialClient(
            self.port,
            require_bench_mode=require_bench,
            expected_firmware_prefix=expected_fw_prefix,
            heartbeat_period_s=1.0 / heartbeat_hz,
            status_timeout_s=status_timeout_s,
            on_status=self._publish_status,
            on_log=self._bridge_log,
        )
        self.get_logger().info(
            f"mcu_bridge_node started: {device} @ {baudrate} "
            f"hb={heartbeat_hz:.1f}Hz bench_only={require_bench} forward_cmd={self.forward_cmd_vel}"
        )
        self.create_timer(0.01, self._on_poll)

    def _bridge_log(self, level: str, msg: str) -> None:
        if level == "error":
            self.get_logger().error(msg)
        elif level == "warn":
            self.get_logger().warning(msg)
        else:
            self.get_logger().info(msg)

    def _publish_status(self, payload: dict) -> None:
        # 严格保留 MCU 原始字段（不伪造 left_rpm/right_rpm），附带 bridge 统计元数据
        out = dict(payload)
        out["bridge"] = self.client.stats_dict()
        msg = String()
        msg.data = json.dumps(out, separators=(",", ":"), ensure_ascii=False)
        self.pub_status.publish(msg)

    def _on_cmd_vel(self, msg: Twist) -> None:
        if not self.forward_cmd_vel or self.client is None:
            return
        self.client.send_cmd_vel(msg.linear.x, msg.angular.z)

    def _on_stop(self, msg: String) -> None:
        if self.client is None:
            return
        reason = msg.data.strip() if msg.data else "ros_stop"
        self.client.send_stop(reason)

    def _on_resume(self, msg: String) -> None:
        if self.client is None:
            return
        reason = msg.data.strip() if msg.data else "ros_resume"
        self.get_logger().info(f"收到 /mcu/resume({reason})，解除急停锁存")
        self.client.resume_session()

    def _on_poll(self) -> None:
        if self.client is None:
            return
        self.client.poll()
        now = time.monotonic()
        conn_val = bool(self.client.identified and self.client.session_active)
        if conn_val != self._last_conn_val or (now - self.last_conn_pub_mono) >= 0.10:
            self._last_conn_val = conn_val
            self.last_conn_pub_mono = now
            conn = Bool()
            conn.data = conn_val
            self.pub_connected.publish(conn)

        if now - self.last_log_mono >= 10.0:
            self.last_log_mono = now
            st = self.client.stats_dict()
            self.get_logger().info(
                f"mcu stats: active={st['session_active']} status_rx={st['status_rx']} "
                f"ack_ok={st['ack_accepted']} ack_rej={st['ack_rejected']} "
                f"ack_to={st['ack_timeouts']} rtt_max={st['max_ack_rtt_ms']}ms"
            )

    def destroy_node(self):
        if self.client is not None:
            try:
                self.client.send_stop("node_shutdown")
                time.sleep(0.05)
                self.client.poll()
            except Exception:
                pass
        if self.port is not None:
            try:
                self.port.close()
            except Exception:
                pass
        return super().destroy_node()


def main(args=None) -> int:
    rclpy.init(args=args)
    node = McuBridgeNode()
    try:
        node.start()
        rclpy.spin(node)
    except (KeyboardInterrupt, ExternalShutdownException):
        pass
    except (OSError, ValueError, serial.SerialException) as exc:
        node.get_logger().error(str(exc))
        return 1
    finally:
        node.destroy_node()
        rclpy.try_shutdown()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
