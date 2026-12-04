cmake_minimum_required(VERSION 3.21)
project(Spike2LCD LANGUAGES CXX)

if(NOT WIN32 OR NOT CMAKE_SIZEOF_VOID_P EQUAL 8)
    message(FATAL_ERROR "Spike2LCD requires a 64-bit Windows toolchain")
endif()

set(VPX_PLUGIN_SDK "" CACHE PATH "VPX 10.9.0.7092 plugins/plugins directory")
if(NOT EXISTS "${VPX_PLUGIN_SDK}/ControllerPlugin.h")
    message(FATAL_ERROR "Set VPX_PLUGIN_SDK to the headers from VPX commit 0001745d2")
endif()

add_library(plugin-spike2lcd64 SHARED spike2lcd.cpp)
target_compile_features(plugin-spike2lcd64 PRIVATE cxx_std_20)
target_include_directories(plugin-spike2lcd64 PRIVATE "${VPX_PLUGIN_SDK}" ../../tools/spike2_emu)
target_compile_definitions(plugin-spike2lcd64 PRIVATE WIN32_LEAN_AND_MEAN NOMINMAX)
target_link_libraries(plugin-spike2lcd64 PRIVATE ws2_32)
set_target_properties(plugin-spike2lcd64 PROPERTIES PREFIX "" MSVC_RUNTIME_LIBRARY "MultiThreaded$<$<CONFIG:Debug>:Debug>")
add_custom_command(TARGET plugin-spike2lcd64 POST_BUILD COMMAND ${CMAKE_COMMAND} -E copy_if_different
    "${CMAKE_CURRENT_SOURCE_DIR}/plugin.cfg" "$<TARGET_FILE_DIR:plugin-spike2lcd64>/plugin.cfg")
install(TARGETS plugin-spike2lcd64 RUNTIME DESTINATION spike2lcd)
install(FILES plugin.cfg DESTINATION spike2lcd)
