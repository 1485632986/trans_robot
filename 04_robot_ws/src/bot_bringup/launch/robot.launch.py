"""Publish robot description and optionally launch verified hardware drivers."""

from pathlib import Path

from ament_index_python.packages import get_package_share_directory
from launch import LaunchDescription
from launch.actions import DeclareLaunchArgument, IncludeLaunchDescription
from launch.conditions import IfCondition
from launch.launch_description_sources import PythonLaunchDescriptionSource
from launch.substitutions import LaunchConfiguration, PathJoinSubstitution
from launch_ros.actions import Node
from launch_ros.parameter_descriptions import ParameterValue
from launch_ros.substitutions import FindPackageShare


def generate_launch_description():
    description_file = (
        Path(get_package_share_directory("bot_description"))
        / "urdf"
        / "inspection_robot.urdf"
    )
    driver_share = FindPackageShare("bot_driver")
    return LaunchDescription([
        DeclareLaunchArgument("use_sim_time", default_value="false"),
        DeclareLaunchArgument("enable_lidar", default_value="false"),
        DeclareLaunchArgument("enable_mcu", default_value="false"),
        DeclareLaunchArgument("enable_safety_control", default_value="false"),
        DeclareLaunchArgument("lidar_port", default_value="/dev/inspection_lidar"),
        DeclareLaunchArgument("mcu_port", default_value="/dev/inspection_mcu"),
        DeclareLaunchArgument("lidar_send_start", default_value="false"),
        DeclareLaunchArgument("mcu_forward_cmd_vel", default_value="false"),
        Node(
            package="robot_state_publisher",
            executable="robot_state_publisher",
            output="screen",
            parameters=[{
                "robot_description": description_file.read_text(encoding="utf-8"),
                "use_sim_time": ParameterValue(
                    LaunchConfiguration("use_sim_time"), value_type=bool
                ),
            }],
        ),
        IncludeLaunchDescription(
            PythonLaunchDescriptionSource(
                PathJoinSubstitution([driver_share, "launch", "lidar.launch.py"])
            ),
            condition=IfCondition(LaunchConfiguration("enable_lidar")),
            launch_arguments={
                "port": LaunchConfiguration("lidar_port"),
                "send_start": LaunchConfiguration("lidar_send_start"),
            }.items(),
        ),
        IncludeLaunchDescription(
            PythonLaunchDescriptionSource(
                PathJoinSubstitution([driver_share, "launch", "mcu_bridge.launch.py"])
            ),
            condition=IfCondition(LaunchConfiguration("enable_mcu")),
            launch_arguments={
                "port": LaunchConfiguration("mcu_port"),
                "forward_cmd_vel": LaunchConfiguration("mcu_forward_cmd_vel"),
            }.items(),
        ),
        IncludeLaunchDescription(
            PythonLaunchDescriptionSource(
                PathJoinSubstitution([driver_share, "launch", "safety_control.launch.py"])
            ),
            condition=IfCondition(LaunchConfiguration("enable_safety_control")),
        ),
    ])
