"""Nav2 定位（AMCL）与路线规划启动入口。

安全约束：
- 必须显式指定经 L3 验收的可复现地图文件路径（map:=...）；
- 本启动文件仅用于离线/仿真验证或已获明确授权且完成急停/底盘台架验收的实车，
  切勿基于静止台架地图直接驱动实车运动。
"""

from launch import LaunchDescription
from launch.actions import DeclareLaunchArgument, IncludeLaunchDescription
from launch.launch_description_sources import PythonLaunchDescriptionSource
from launch.substitutions import LaunchConfiguration, PathJoinSubstitution
from launch_ros.substitutions import FindPackageShare


def generate_launch_description():
    default_params = PathJoinSubstitution([
        FindPackageShare("bot_nav"), "config", "nav2_params.yaml",
    ])
    nav2_launch = PathJoinSubstitution([
        FindPackageShare("nav2_bringup"), "launch", "bringup_launch.py",
    ])

    return LaunchDescription([
        DeclareLaunchArgument(
            "map",
            description="经 L3 验收的可复现地图 yaml 绝对路径（必填）。",
        ),
        DeclareLaunchArgument(
            "use_sim_time",
            default_value="false",
            choices=["true", "false"],
            description="仿真或录包回放时设为 true，实车为 false。",
        ),
        DeclareLaunchArgument(
            "params_file",
            default_value=default_params,
            description="Nav2 参数文件路径。",
        ),
        DeclareLaunchArgument(
            "autostart",
            default_value="true",
            choices=["true", "false"],
            description="是否自动激活 Nav2 生命周期节点。",
        ),
        IncludeLaunchDescription(
            PythonLaunchDescriptionSource(nav2_launch),
            launch_arguments={
                "map": LaunchConfiguration("map"),
                "use_sim_time": LaunchConfiguration("use_sim_time"),
                "params_file": LaunchConfiguration("params_file"),
                "autostart": LaunchConfiguration("autostart"),
            }.items(),
        ),
    ])
