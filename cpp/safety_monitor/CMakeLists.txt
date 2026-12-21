cmake_minimum_required(VERSION 3.16)
project(safety_monitor VERSION 1.0.0 LANGUAGES CXX)

set(CMAKE_CXX_STANDARD 17)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
set(CMAKE_CXX_EXTENSIONS OFF)

option(SAFETY_MONITOR_BUILD_TESTS "Build the GoogleTest suite" ON)
option(SAFETY_MONITOR_FETCH_GTEST "Download GoogleTest with FetchContent when it is not installed" ON)

add_library(safety_monitor STATIC src/safety_monitor.cpp)
add_library(safety_monitor::safety_monitor ALIAS safety_monitor)
target_include_directories(safety_monitor PUBLIC ${CMAKE_CURRENT_SOURCE_DIR}/include)
target_compile_features(safety_monitor PUBLIC cxx_std_17)

if(MSVC)
  target_compile_options(safety_monitor PRIVATE /W4)
else()
  target_compile_options(safety_monitor PRIVATE -Wall -Wextra -Wpedantic)
endif()

if(SAFETY_MONITOR_BUILD_TESTS)
  include(CTest)

  # 1) Use an installed GoogleTest (libgtest-dev / vcpkg / brew) when present.
  find_package(GTest QUIET)

  if(GTest_FOUND)
    set(SAFETY_MONITOR_GTEST_TARGETS GTest::gtest GTest::gtest_main)
  elseif(SAFETY_MONITOR_FETCH_GTEST)
    # 2) Otherwise fetch a pinned GoogleTest release (needs network access).
    include(FetchContent)
    FetchContent_Declare(googletest
      URL https://github.com/google/googletest/archive/refs/tags/v1.15.2.tar.gz
      DOWNLOAD_EXTRACT_TIMESTAMP TRUE)
    set(gtest_force_shared_crt ON CACHE BOOL "" FORCE)
    set(INSTALL_GTEST OFF CACHE BOOL "" FORCE)
    set(BUILD_GMOCK OFF CACHE BOOL "" FORCE)
    FetchContent_MakeAvailable(googletest)
    set(SAFETY_MONITOR_GTEST_TARGETS GTest::gtest GTest::gtest_main)
  else()
    message(FATAL_ERROR
      "GoogleTest was not found. Install it (e.g. `apt-get install libgtest-dev`), "
      "or configure with -DSAFETY_MONITOR_FETCH_GTEST=ON so CMake downloads it.")
  endif()

  add_executable(test_safety_monitor tests/test_safety_monitor.cpp)
  target_link_libraries(test_safety_monitor PRIVATE safety_monitor ${SAFETY_MONITOR_GTEST_TARGETS})
  target_compile_features(test_safety_monitor PRIVATE cxx_std_17)

  include(GoogleTest)
  gtest_discover_tests(test_safety_monitor)
endif()
