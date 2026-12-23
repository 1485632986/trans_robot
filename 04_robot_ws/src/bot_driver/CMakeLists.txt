cmake_minimum_required(VERSION 3.20)
project(bot_driver)
find_package(ament_cmake REQUIRED)
find_package(ament_cmake_python REQUIRED)
ament_python_install_package(${PROJECT_NAME})
# A Windows checkout may lose the executable bit. With --symlink-install
# ament links the source as-is, so create an executable build-tree copy.
configure_file(scripts/lidar_node ${CMAKE_CURRENT_BINARY_DIR}/lidar_node
  COPYONLY FILE_PERMISSIONS OWNER_READ OWNER_WRITE OWNER_EXECUTE
  GROUP_READ GROUP_EXECUTE WORLD_READ WORLD_EXECUTE)
install(PROGRAMS ${CMAKE_CURRENT_BINARY_DIR}/lidar_node DESTINATION lib/${PROJECT_NAME})
install(DIRECTORY config launch DESTINATION share/${PROJECT_NAME})
if(BUILD_TESTING)
  find_package(ament_cmake_pytest REQUIRED)
  ament_add_pytest_test(test_lidar test/test_lidar.py)
  ament_add_pytest_test(test_lidar_ros test/test_lidar_ros.py TIMEOUT 30)
endif()
ament_package()
