"""启动多源速度仲裁（cmd_vel_mux_node）与运行期激光安全监督（safety_supervisor_node）。"""

from launch import LaunchDescription
from launch.actions import DeclareLaunchArgument
from launch.substitutions import LaunchConfiguration, PathJoinSubstitution
from launch_ros.actions import Node
from launch_ros.substitutions import FindPackageShare


def generate_launch_description():
    default_params = PathJoinSubstitution([
        FindPackageShare("bot_driver"), "config", "safety_mux.yaml",
    ])
    return LaunchDescription([
        DeclareLaunchArgument("params_file", default_value=default_params),
        Node(
            package="bot_driver",
            executable="cmd_vel_mux_node",
            name="cmd_vel_mux_node",
            output="screen",
            parameters=[LaunchConfiguration("params_file")],
        ),
        Node(
            package="bot_driver",
            executable="safety_supervisor_node",
            name="safety_supervisor_node",
            output="screen",
            parameters=[LaunchConfiguration("params_file")],
        ),
    ])
