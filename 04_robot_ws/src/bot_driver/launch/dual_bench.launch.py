"""同 ROS 2 域下以独立进程并发启动雷达驱动节点与 MCU 串口桥节点。"""

from launch import LaunchDescription
from launch.actions import DeclareLaunchArgument, IncludeLaunchDescription
from launch.launch_description_sources import PythonLaunchDescriptionSource
from launch.substitutions import LaunchConfiguration, PathJoinSubstitution
from launch_ros.substitutions import FindPackageShare


def generate_launch_description():
    driver_share = FindPackageShare("bot_driver")
    return LaunchDescription([
        DeclareLaunchArgument("lidar_port", default_value="/dev/inspection_lidar"),
        DeclareLaunchArgument("mcu_port", default_value="/dev/inspection_mcu"),
        DeclareLaunchArgument("send_start", default_value="false"),
        DeclareLaunchArgument("forward_cmd_vel", default_value="false"),
        DeclareLaunchArgument("require_bench_mode", default_value="true"),
        IncludeLaunchDescription(
            PythonLaunchDescriptionSource(
                PathJoinSubstitution([driver_share, "launch", "lidar.launch.py"])
            ),
            launch_arguments={
                "port": LaunchConfiguration("lidar_port"),
                "send_start": LaunchConfiguration("send_start"),
            }.items(),
        ),
        IncludeLaunchDescription(
            PythonLaunchDescriptionSource(
                PathJoinSubstitution([driver_share, "launch", "mcu_bridge.launch.py"])
            ),
            launch_arguments={
                "port": LaunchConfiguration("mcu_port"),
                "forward_cmd_vel": LaunchConfiguration("forward_cmd_vel"),
                "require_bench_mode": LaunchConfiguration("require_bench_mode"),
            }.items(),
        ),
    ])
