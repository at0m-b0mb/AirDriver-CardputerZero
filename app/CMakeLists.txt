#
# SPDX-FileCopyrightText: 2026 M5Stack Technology CO LTD (build skeleton)
# SPDX-FileCopyrightText: 2026 at0m-b0mb
#
# SPDX-License-Identifier: MIT
#

cmake_minimum_required(VERSION 3.25)

project(airdriver_cz VERSION 0.1.0 LANGUAGES C CXX)

set(CMAKE_CXX_STANDARD 17)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
set(CMAKE_CXX_EXTENSIONS OFF)
set(CMAKE_POLICY_VERSION_MINIMUM 3.5)
set(CMAKE_EXPORT_COMPILE_COMMANDS ON CACHE BOOL "" FORCE)

set(USE_DESKTOP ON CACHE BOOL "Build the desktop simulator (SDL2) instead of the device panel")
set(APP_NAME "airdriver-cz" CACHE STRING "Installed asset directory name under /usr/share")
set(APP_ASSETS_ROOT "" CACHE PATH "Optional runtime assets root (expects fonts/)")
set(APP_FRAMEBUFFER_DEVICE "/dev/fb0" CACHE STRING "Framebuffer used on the device")
set(APP_KEY_INPUT_DEVICE "" CACHE STRING "Optional evdev keyboard path")
set(APP_DRM_DEVICE "/dev/dri/card0" CACHE STRING "Unused; kept for the shared platform layer")
set(APP_DRM_CONNECTOR_ID "-1" CACHE STRING "Unused; kept for the shared platform layer")
set(CM0_ALLOW_FETCH_DEPS ON CACHE BOOL "Allow fetching missing dependencies on device builds")
option(AIRDRIVER_CZ_TESTS "Build the host test suite" ON)

# Where the panel finds the bridge. The installed path always wins at runtime
# (app.cpp); this is the fallback, which on the desktop is the source tree.
if(USE_DESKTOP)
    set(APP_BRIDGE_PATH "${CMAKE_CURRENT_SOURCE_DIR}/../bridge/run.py")
else()
    set(APP_BRIDGE_PATH "/usr/lib/airdriver-cz/run.py")
endif()

include(FetchContent)

FetchContent_Declare(
    nlohmann_json
    GIT_REPOSITORY https://github.com/nlohmann/json.git
    GIT_TAG v3.11.3
    GIT_SHALLOW TRUE
)
FetchContent_MakeAvailable(nlohmann_json)

set(CONFIG_LV_BUILD_EXAMPLES OFF CACHE BOOL "" FORCE)
set(CONFIG_LV_BUILD_DEMOS OFF CACHE BOOL "" FORCE)
set(LV_BUILD_CONF_PATH "${PROJECT_SOURCE_DIR}/src/config/lv_conf.h" CACHE PATH "" FORCE)
FetchContent_Declare(
    lvgl
    GIT_REPOSITORY https://github.com/lvgl/lvgl.git
    GIT_TAG v9.5.0
    GIT_SHALLOW TRUE
)
FetchContent_GetProperties(lvgl)
if(NOT lvgl_POPULATED)
    if(POLICY CMP0169)
        cmake_policy(PUSH)
        cmake_policy(SET CMP0169 OLD)
    endif()
    FetchContent_Populate(lvgl)
    if(POLICY CMP0169)
        cmake_policy(POP)
    endif()
endif()
add_subdirectory("${lvgl_SOURCE_DIR}" "${lvgl_BINARY_DIR}" EXCLUDE_FROM_ALL)

if(USE_DESKTOP)
    message(STATUS "Configuring the desktop simulator")
    find_package(PNG REQUIRED)
    find_package(JPEG REQUIRED)
    find_package(Freetype REQUIRED)
    find_package(SDL2 CONFIG REQUIRED)
    find_package(fmt CONFIG REQUIRED)
    find_package(ZLIB REQUIRED)
    foreach(dep ZLIB::ZLIB PNG::PNG JPEG::JPEG Freetype::Freetype SDL2::SDL2)
        if(TARGET ${dep})
            target_link_libraries(lvgl PUBLIC ${dep})
        endif()
    endforeach()
    target_compile_definitions(lvgl PUBLIC USE_DESKTOP=1)
    set(APP_PLATFORM_LIBS PNG::PNG)
    if(TARGET SDL2::SDL2)
        list(APPEND APP_PLATFORM_LIBS SDL2::SDL2)
    endif()
else()
    # Built natively on aarch64 Debian (build-deb.sh runs it in a trixie
    # container), so the system's own libraries are the target's libraries.
    message(STATUS "Configuring the Cardputer Zero panel")
    find_package(PkgConfig REQUIRED)
    find_package(PNG REQUIRED)
    find_package(JPEG REQUIRED)
    find_package(Freetype REQUIRED)
    find_package(ZLIB REQUIRED)
    find_package(Threads REQUIRED)
    find_package(fmt CONFIG QUIET)
    if(NOT fmt_FOUND)
        if(NOT CM0_ALLOW_FETCH_DEPS)
            message(FATAL_ERROR "libfmt-dev is missing")
        endif()
        FetchContent_Declare(fmt GIT_REPOSITORY https://github.com/fmtlib/fmt.git GIT_TAG 10.1.1 GIT_SHALLOW TRUE)
        set(FMT_INSTALL OFF CACHE BOOL "" FORCE)
        FetchContent_MakeAvailable(fmt)
    endif()
    target_link_libraries(lvgl PUBLIC Freetype::Freetype PNG::PNG JPEG::JPEG ZLIB::ZLIB Threads::Threads m)
    target_compile_definitions(lvgl PUBLIC USE_DESKTOP=0 APP_USE_DRM=0)
    if(CMAKE_C_COMPILER_ID STREQUAL "GNU" AND CMAKE_C_COMPILER_VERSION VERSION_GREATER_EQUAL 15.0)
        target_compile_options(lvgl PRIVATE -Wno-stringop-overflow)
    endif()
    set(APP_PLATFORM_LIBS PNG::PNG)
endif()

# ---------------------------------------------------------------- core
# Pure C++: the bridge's JSON, the child process, keys and words. No LVGL, so
# the host tests link it on any machine.
add_library(airdriver_cz_core STATIC
    src/core/model.cpp
    src/core/proc.cpp
)
target_include_directories(airdriver_cz_core PUBLIC src/core)
target_link_libraries(airdriver_cz_core PUBLIC nlohmann_json::nlohmann_json)

# ---------------------------------------------------------------- logger
add_library(airdriver_cz_logger STATIC src/logger/logger.cpp)
target_include_directories(airdriver_cz_logger PUBLIC src/logger)
target_link_libraries(airdriver_cz_logger PUBLIC fmt::fmt)

# ---------------------------------------------------------------- panel
file(GLOB PLATFORM_SOURCES CONFIGURE_DEPENDS src/platform/*.cpp)
file(GLOB APP_SOURCES CONFIGURE_DEPENDS src/app/*.cpp src/ui/*.cpp src/ui/*.c)

add_executable(airdriver_cz src/main.cpp ${PLATFORM_SOURCES} ${APP_SOURCES})
set_target_properties(airdriver_cz PROPERTIES OUTPUT_NAME airdriver-cz)
target_include_directories(airdriver_cz PRIVATE src/app src/ui src/platform src/core)
target_compile_definitions(airdriver_cz PRIVATE
    AIRDRIVER_CZ_VERSION="${PROJECT_VERSION}"
    APP_NAME="${APP_NAME}"
    APP_CMAKE_ASSETS_ROOT="${APP_ASSETS_ROOT}"
    APP_SOURCE_ASSETS_ROOT="${CMAKE_CURRENT_SOURCE_DIR}/assets"
    APP_BRIDGE_PATH="${APP_BRIDGE_PATH}"
    APP_FRAMEBUFFER_DEVICE="${APP_FRAMEBUFFER_DEVICE}"
    APP_KEY_INPUT_DEVICE="${APP_KEY_INPUT_DEVICE}"
    APP_DRM_DEVICE="${APP_DRM_DEVICE}"
    APP_DRM_CONNECTOR_ID=${APP_DRM_CONNECTOR_ID}
)
target_link_libraries(airdriver_cz PRIVATE lvgl airdriver_cz_core airdriver_cz_logger ${APP_PLATFORM_LIBS})

# ---------------------------------------------------------------- tests
if(AIRDRIVER_CZ_TESTS)
    enable_testing()
    foreach(t keymap text model contrast proc)
        add_executable(test_${t} tests/test_${t}.cpp)
        target_include_directories(test_${t} PRIVATE src/core src/platform src/ui tests)
        target_link_libraries(test_${t} PRIVATE airdriver_cz_core)
        add_test(NAME ${t} COMMAND test_${t})
    endforeach()
    target_compile_definitions(test_model PRIVATE
        FIXTURES_DIR="${CMAKE_CURRENT_SOURCE_DIR}/tests/fixtures")
    target_compile_definitions(test_proc PRIVATE
        TESTS_DIR="${CMAKE_CURRENT_SOURCE_DIR}/tests")
endif()

if(NOT USE_DESKTOP)
    include(cmake/cm0-package.cmake)
endif()
