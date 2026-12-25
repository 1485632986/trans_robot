cmake_minimum_required(VERSION 3.20)
project(bot_driver)
find_package(ament_cmake REQUIRED)
find_package(ament_cmake_python REQUIRED)
ament_python_install_package(${PROJECT_NAME})
# A Windows checkout may lose the executable bit. With --symlink-install
# ament links the source as-is, so create executable build-tree copies.
foreach(script_name IN ITEMS lidar_node mcu_bridge_node odom_node cmd_vel_mux_node safety_supervisor_node)
  configure_file(scripts/${script_name} ${CMAKE_CURRENT_BINARY_DIR}/${script_name}
    COPYONLY FILE_PERMISSIONS OWNER_READ OWNER_WRITE OWNER_EXECUTE
    GROUP_READ GROUP_EXECUTE WORLD_READ WORLD_EXECUTE)
  install(PROGRAMS ${CMAKE_CURRENT_BINARY_DIR}/${script_name} DESTINATION lib/${PROJECT_NAME})
endforeach()
install(DIRECTORY config launch DESTINATION share/${PROJECT_NAME})
if(BUILD_TESTING)
  find_package(ament_cmake_pytest REQUIRED)
  ament_add_pytest_test(test_lidar test/test_lidar.py)
  ament_add_pytest_test(test_lidar_ros test/test_lidar_ros.py TIMEOUT 30)
  ament_add_pytest_test(test_mcu_bridge test/test_mcu_bridge.py TIMEOUT 30)
  ament_add_pytest_test(test_cmd_vel_mux test/test_cmd_vel_mux.py TIMEOUT 30)
  ament_add_pytest_test(test_safety_supervisor test/test_safety_supervisor.py TIMEOUT 30)
  ament_add_pytest_test(test_safety_chain_ros test/test_safety_chain_ros.py TIMEOUT 45)
endif()
ament_package()
