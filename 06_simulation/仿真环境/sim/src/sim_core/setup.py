#!/usr/bin/env python3
"""setup.py for the sim_core ament_python package."""

import os
from glob import glob

from setuptools import setup

package_name = 'sim_core'

setup(
    name=package_name,
    version='0.1.0',
    packages=[package_name],
    data_files=[
        ('share/ament_index/resource_index/packages',
            ['resource/' + package_name]),
        ('share/' + package_name, ['package.xml']),
        (os.path.join('share', package_name, 'launch'),
            glob('launch/*.launch.py')),
        (os.path.join('share', package_name, 'config'),
            ['config/scene.yaml']),
    ],
    install_requires=['setuptools'],
    zip_safe=True,
    maintainer='sim-nodes',
    maintainer_email='sim@todo.todo',
    description=('Business nodes for the inspection-robot simulation: '
                 'MQTT bridge, waypoint controller, camera streamer, '
                 'environment injector.'),
    license='Apache-2.0',
    tests_require=['pytest'],
    entry_points={
        'console_scripts': [
            'mqtt_bridge = sim_core.mqtt_bridge:main',
            'waypoint_controller = sim_core.waypoint_controller:main',
            'camera_streamer = sim_core.camera_streamer:main',
            'env_injector = sim_core.env_injector:main',
            'sim_debug = sim_core.sim_debug:main',
        ],
    },
)
