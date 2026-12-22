"""Headless static Gazebo scene, clock bridge and robot description."""

from pathlib import Path

from ament_index_python.packages import get_package_share_directory
from launch import LaunchDescription
from launch.actions import DeclareLaunchArgument, IncludeLaunchDescription
from launch.launch_description_sources import PythonLaunchDescriptionSource
from launch.substitutions import LaunchConfiguration
from launch_ros.actions import Node


def generate_launch_description():
    world = str(Path(__file__).resolve().parents[1] / "worlds" / "inspection_room.sdf")
    gazebo_launch = str(
        Path(get_package_share_directory("ros_gz_sim")) / "launch" / "gz_sim.launch.py"
    )
    robot_launch = str(
        Path(get_package_share_directory("bot_bringup")) / "launch" / "robot.launch.py"
    )
    return LaunchDescription([
        DeclareLaunchArgument("world", default_value=world),
        IncludeLaunchDescription(
            PythonLaunchDescriptionSource(gazebo_launch),
            launch_arguments={"gz_args": ["-r -s ", LaunchConfiguration("world")]}.items(),
        ),
        Node(
            package="ros_gz_bridge",
            executable="parameter_bridge",
            arguments=["/clock@rosgraph_msgs/msg/Clock[gz.msgs.Clock"],
            output="screen",
        ),
        IncludeLaunchDescription(
            PythonLaunchDescriptionSource(robot_launch),
            launch_arguments={"use_sim_time": "true"}.items(),
        ),
    ])
