"""启动机器人侧巡检任务编排节点（默认 dry_run，绝不自动下发移动）。"""

from launch import LaunchDescription
from launch.actions import DeclareLaunchArgument
from launch.substitutions import LaunchConfiguration
from launch_ros.actions import Node


def generate_launch_description():
    return LaunchDescription([
        DeclareLaunchArgument("robot_id", default_value="r1"),
        DeclareLaunchArgument("backend_mode", default_value="dry_run"),
        Node(
            package="bot_mission",
            executable="mission_node",
            name="mission_node",
            output="screen",
            parameters=[{
                "robot_id": LaunchConfiguration("robot_id"),
                "backend_mode": LaunchConfiguration("backend_mode"),
            }],
        ),
    ])
