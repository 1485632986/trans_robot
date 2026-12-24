"""独立启动 MCU 串口桥节点（默认要求 bench 安全禁能模式，禁止猜测串口）。"""

from launch import LaunchDescription
from launch.actions import DeclareLaunchArgument
from launch.substitutions import LaunchConfiguration
from launch_ros.actions import Node
from launch_ros.parameter_descriptions import ParameterValue


def generate_launch_description():
    return LaunchDescription([
        DeclareLaunchArgument(
            "port",
            default_value="/dev/inspection_mcu",
            description="已核验的 MCU 持久化串口路径（如 /dev/inspection_mcu）。",
        ),
        DeclareLaunchArgument("baudrate", default_value="115200"),
        DeclareLaunchArgument("heartbeat_hz", default_value="10.0"),
        DeclareLaunchArgument("require_bench_mode", default_value="true"),
        DeclareLaunchArgument(
            "forward_cmd_vel",
            default_value="false",
            description="是否转发 /cmd_vel 至 MCU；无电机默认 false，预览测试时显式设 true。",
        ),
        Node(
            package="bot_driver",
            executable="mcu_bridge_node",
            name="mcu_bridge_node",
            output="screen",
            parameters=[{
                "port": LaunchConfiguration("port"),
                "baudrate": ParameterValue(LaunchConfiguration("baudrate"), value_type=int),
                "heartbeat_hz": ParameterValue(LaunchConfiguration("heartbeat_hz"), value_type=float),
                "require_bench_mode": ParameterValue(
                    LaunchConfiguration("require_bench_mode"), value_type=bool
                ),
                "forward_cmd_vel": ParameterValue(
                    LaunchConfiguration("forward_cmd_vel"), value_type=bool
                ),
            }],
        ),
    ])
