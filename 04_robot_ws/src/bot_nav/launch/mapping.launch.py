"""Consume an existing /scan. Never start hardware or publish cmd_vel."""

from launch import LaunchDescription
from launch.actions import DeclareLaunchArgument, IncludeLaunchDescription, LogInfo, OpaqueFunction
from launch.launch_description_sources import PythonLaunchDescriptionSource
from launch.substitutions import LaunchConfiguration, PathJoinSubstitution
from launch_ros.actions import Node
from launch_ros.substitutions import FindPackageShare


def mapping(context):
    bench = LaunchConfiguration("stationary_bench").perform(context) == "true"
    actions = []
    if bench:
        actions.append(LogInfo(msg="STATIONARY BENCH ONLY: fixed sensor, no wheel odometry"))
        actions.append(Node(
            package="tf2_ros", executable="static_transform_publisher",
            name="stationary_laser_tf",
            arguments=["--frame-id", "bench_odom", "--child-frame-id", "laser_link",
                       "--x", "0", "--y", "0", "--z", "0"],
        ))

    use_sim_time = LaunchConfiguration("use_sim_time").perform(context)
    params = PathJoinSubstitution([
        FindPackageShare("bot_nav"), "config", "stationary.yaml" if bench else "mapping.yaml",
    ])
    actions.append(IncludeLaunchDescription(
        PythonLaunchDescriptionSource(PathJoinSubstitution([
            FindPackageShare("slam_toolbox"), "launch", "online_async_launch.py",
        ])),
        launch_arguments={"use_sim_time": use_sim_time, "slam_params_file": params,
                          "autostart": "true", "use_lifecycle_manager": "false"}.items(),
    ))
    return actions


def generate_launch_description():
    return LaunchDescription([
        DeclareLaunchArgument(
            "stationary_bench", default_value="false", choices=["true", "false"],
            description="Fixed laser on an isolated ROS graph only. Never use during motion.",
        ),
        DeclareLaunchArgument(
            "use_sim_time", default_value="false", choices=["true", "false"],
            description="Set true only for rosbag replay or Gazebo simulation.",
        ),
        OpaqueFunction(function=mapping),
    ])
