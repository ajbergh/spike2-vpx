cmake_minimum_required(VERSION 3.21)
project(Spike2Plugin LANGUAGES CXX)

# The headers from the commit the VPX you run was built from (fetch-sdk.sh).
set(VPX_PLUGIN_SDK "" CACHE PATH "VPX plugins/plugins directory, from fetch-sdk.sh")
if(NOT EXISTS "${VPX_PLUGIN_SDK}/ScriptablePlugin.h")
    message(FATAL_ERROR "Set VPX_PLUGIN_SDK to the output of fetch-sdk.sh <vpinball> <commit>")
endif()

add_library(plugin-spike2 MODULE spike2plugin.cpp)
target_compile_features(plugin-spike2 PRIVATE cxx_std_20)
target_include_directories(plugin-spike2 SYSTEM PRIVATE "${VPX_PLUGIN_SDK}")
# padlcdframe.h: the LCD frames padglhost publishes
target_include_directories(plugin-spike2 PRIVATE "${CMAKE_CURRENT_SOURCE_DIR}/../../tools/spike2_emu")
find_package(Threads REQUIRED)
target_link_libraries(plugin-spike2 PRIVATE Threads::Threads)
set_target_properties(plugin-spike2 PROPERTIES
    PREFIX ""
    CXX_VISIBILITY_PRESET hidden
    VISIBILITY_INLINES_HIDDEN ON)
if(CMAKE_CXX_COMPILER_ID MATCHES "GNU|Clang")
    target_compile_options(plugin-spike2 PRIVATE -Wall -Wextra -Wno-unused-parameter
        -Wno-missing-field-initializers) # the SDK's PSC_* macros
endif()

# A plugin folder is the library beside its plugin.cfg; build/spike2 is one,
# ready to copy or link into VPX's plugins folder.
set_target_properties(plugin-spike2 PROPERTIES LIBRARY_OUTPUT_DIRECTORY "${CMAKE_BINARY_DIR}/spike2")
add_custom_command(TARGET plugin-spike2 POST_BUILD
    COMMAND "${CMAKE_COMMAND}" -E copy_if_different
        "${CMAKE_CURRENT_SOURCE_DIR}/plugin.cfg" "${CMAKE_BINARY_DIR}/spike2/plugin.cfg")
