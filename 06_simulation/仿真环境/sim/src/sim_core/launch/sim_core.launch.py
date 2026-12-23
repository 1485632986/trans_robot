#!/usr/bin/env python3
# Copyright 2026 sim_core maintainers
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""Launch the whole simulation core.

Simulation side (use_sim_time=true): gzserver (headless Gazebo server with
the datacenter world), robot_state_publisher (URDF from the robot xacro) and
spawn_entity (spawns the robot from the robot_description topic).

Business side (use_sim_time=false): mqtt_bridge, waypoint_controller,
camera_streamer, env_injector. Their timers, watchdogs and the wall-clock
"ts" epoch-ms stamps in every business message must follow the host clock:
Gazebo sim time can be paused, reset or run faster/slower than real time,
which would corrupt MQTT timestamps, battery drain and jog/task durations.
"""

import os

from ament_index_python.packages import get_package_share_directory
from launch import LaunchDescription
from launch.actions import (DeclareLaunchArgument, ExecuteProcess,
                            IncludeLaunchDescription)
from launch.conditions import IfCondition
from launch.launch_description_sources import PythonLaunchDescriptionSource
from launch.substitutions import Command, LaunchConfiguration
from launch_ros.actions import Node
from launch_ros.parameter_descriptions import ParameterValue

DEFAULT_WORLD = '/ros_ws/sim/world/datacenter.world'
DEFAULT_ROBOT_XACRO = '/ros_ws/sim/models/robot/robot.xacro'


def generate_launch_description():
    gazebo_ros_share = get_package_share_directory('gazebo_ros')

    world = LaunchConfiguration('world')
    robot_xacro = LaunchConfiguration('robot_xacro')
    use_gazebo = LaunchConfiguration('use_gazebo')

    declare_args = [
        DeclareLaunchArgument(
            'world', default_value=DEFAULT_WORLD,
            description='Gazebo world file inside the /ros_ws/sim bind mount.'),
        DeclareLaunchArgument(
            'robot_xacro', default_value=DEFAULT_ROBOT_XACRO,
            description='Robot URDF/xacro inside the /ros_ws/sim bind mount.'),
        DeclareLaunchArgument(
            'use_gazebo', default_value='true',
            description='Set false to start only the business nodes (no Gazebo).'),
        DeclareLaunchArgument(
            'pose_source', default_value='ground_truth',
            description="Controller pose source: 'ground_truth' (simulation, "
                        '/gazebo/model_states, teleport-safe) or "odom" (real '
                        'robot, wheel-encoder /odom).'),
    ]

    gzserver = IncludeLaunchDescription(
        PythonLaunchDescriptionSource(
            os.path.join(gazebo_ros_share, 'launch', 'gzserver.launch.py')),
        launch_arguments={'world': world, 'verbose': 'true'}.items(),
        condition=IfCondition(use_gazebo),
    )

    robot_state_publisher = Node(
        package='robot_state_publisher',
        executable='robot_state_publisher',
        output='screen',
        parameters=[{
            'robot_description': ParameterValue(
                Command(['xacro ', robot_xacro]), value_type=str),
            'use_sim_time': True,
        }],
    )

    spawn_entity = Node(
        package='gazebo_ros',
        executable='spawn_entity.py',
        output='screen',
        # Spawn from the robot_description topic (runtime URDF->SDF):
        # these kinematics are the known-good ones (verified across every
        # UAT run). Spawning from a pre-converted `gz sdf -p` artifact was
        # tried and REJECTED 2026-12-22: the offline conversion mirrors
        # the wheel joint axis (a forward jog drove the body backward)
        # and its odometry_source value is still rejected at plugin load.
        # Spawn at the world origin so the wheel-encoder odom frame ==
        # the world/scene frame (odometry source is encoder either way).
        arguments=['-entity', 'inspection_robot',
                   '-topic', 'robot_description',
                   '-x', '0.0', '-y', '0.0', '-z', '0.05', '-Y', '0.0'],
        condition=IfCondition(use_gazebo),
    )

    # Business nodes: use_sim_time=false on purpose (see module docstring).
    business_nodes = [
        Node(package='sim_core', executable='mqtt_bridge', output='screen',
             parameters=[{'use_sim_time': False}]),
        Node(package='sim_core', executable='waypoint_controller', output='screen',
             parameters=[{'use_sim_time': False,
                          'pose_source': LaunchConfiguration('pose_source')}]),
        Node(package='sim_core', executable='camera_streamer', output='screen',
             parameters=[{'use_sim_time': False}]),
        Node(package='sim_core', executable='env_injector', output='screen',
             parameters=[{'use_sim_time': False}]),
        # sim_debug is launched via python3 -m instead of a ros2 run entry
        # point: the hot-update flow never re-runs the colcon entry-point
        # generation, and the dev (egg-link) install resolves the module
        # straight from the bind-mounted source tree.
        ExecuteProcess(
            cmd=['python3', '-m', 'sim_core.sim_debug'], output='screen'),
    ]

    # --- Native Gazebo GUI exposed over noVNC -----------------------------
    # x11vnc (shares the Xvfb display) and websockify (noVNC web transport,
    # port 6080) are supervised HERE by ros2 launch with respawn=True. Do
    # NOT move them back into a bash supervisor in the entrypoint: in that
    # context bash deadlocks in do_wait with a blocked SIGCHLD and its
    # x11vnc child stays a zombie (observed 2026-12-22). The sleep wrapper
    # delays the first start until Xvfb is ready; respawn_delay covers
    # later crashes.
    # gzclient is NOT launched here anymore: it renders ~19 CPU cores while
    # nobody is watching. sim_debug manages it on demand (rules.md B5):
    # console gui_start/gui_stop buttons, auto-start when a VNC viewer
    # connects (ESTABLISHED on :5900), auto-stop after 5 idle minutes.
    gazebo_gui = [
        ExecuteProcess(
            cmd=['bash', '-c',
                 'sleep 12; exec x11vnc -display :99 -forever -shared '
                 '-nopw -quiet -rfbport 5900'],
            output='screen', respawn=True, respawn_delay=2.0,
            condition=IfCondition(use_gazebo)),
        ExecuteProcess(
            cmd=['websockify', '--web=/usr/share/novnc',
                 '6080', 'localhost:5900'],
            output='screen', respawn=True, respawn_delay=2.0),
    ]

    return LaunchDescription(
        declare_args + [gzserver, robot_state_publisher, spawn_entity]
        + business_nodes + gazebo_gui)
