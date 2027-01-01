cmake_minimum_required(VERSION 3.25)
project(spike2_vpmu LANGUAGES C CXX)
include(FetchContent)
FetchContent_Declare(vpmu
  GIT_REPOSITORY https://github.com/VPMUnleashed/vpmu.git
  GIT_TAG c668fe0e01a5ded1b4e5fc6c0bed905d8353f700
  SOURCE_SUBDIR no-subproject)
FetchContent_MakeAvailable(vpmu)
set(app "${vpmu_SOURCE_DIR}/src/vpmu-app")
set(ext "${vpmu_SOURCE_DIR}/ext")
set(sources "${app}/common.cpp" "${app}/sha256.cpp")
foreach(unit engine machines sets sets_data source inflate64 unity aes msi package pyinstaller partclone choices)
  list(APPEND sources "${app}/rombuild/${unit}.cpp")
endforeach()
foreach(unit adler32 crc32 inffast inflate inftrees zutil)
  list(APPEND sources "${ext}/zlib/${unit}.c")
endforeach()
foreach(unit 7zArcIn 7zBuf 7zCrc 7zCrcOpt 7zDec 7zStream Alloc Bcj2 Bra Bra86 BraIA64 CpuArch Delta Lzma2Dec LzmaDec)
  list(APPEND sources "${ext}/lzma/${unit}.c")
endforeach()
# zstd's decoder, as upstream builds it. It reads the partition backups of the installer images.
foreach(unit common/debug common/entropy_common common/error_private common/fse_decompress common/xxhash common/zstd_common
             decompress/huf_decompress decompress/zstd_ddict decompress/zstd_decompress decompress/zstd_decompress_block)
  list(APPEND sources "${ext}/zstd/${unit}.c")
endforeach()
add_library(rombuild STATIC ${sources} "${ext}/infback9/infback9.c" "${ext}/infback9/inftree9.c")
target_include_directories(rombuild PUBLIC "${app}" PRIVATE "${ext}/zlib" "${ext}/infback9" "${ext}/lzma" "${ext}/zstd")
target_compile_definitions(rombuild PRIVATE ZSTD_DISABLE_ASM ZSTD_LEGACY_SUPPORT=0)
target_compile_features(rombuild PUBLIC cxx_std_20)
# VPMU 1.4.7 gates Predator and its FAST/MPF helpers behind VPMU_FAST; the released plugin ships them.
target_compile_definitions(rombuild PUBLIC NOMINMAX WIN32_LEAN_AND_MEAN _CRT_SECURE_NO_WARNINGS VPMU_FAST=1)
if(MSVC)
  target_compile_options(rombuild PUBLIC /utf-8)
  target_compile_definitions(rombuild PUBLIC UNICODE _UNICODE)
endif()
add_executable(vpmu-rombuilder main.cpp)
target_link_libraries(vpmu-rombuilder PRIVATE rombuild)
file(STRINGS "${app}/rombuild/sets.h" pedretti_api REGEX "extern const PedrettiKit\\* const pedretti_kits")
if(pedretti_api)
  target_compile_definitions(vpmu-rombuilder PRIVATE SPIKE2_VPMU_PEDRETTI_KITS)
endif()
if(MINGW)
  target_link_options(vpmu-rombuilder PRIVATE -municode)
endif()
install(TARGETS vpmu-rombuilder DESTINATION .)

install(FILES "${vpmu_SOURCE_DIR}/LICENSE" "${vpmu_SOURCE_DIR}/THIRD_PARTY_NOTICES.md"
        DESTINATION licenses/vpmu)

# The cabinet strip plugin. It builds against the VPX plugin headers of the pinned VPMU source.
if(WIN32)
  add_library(spike2lights MODULE lights/lights.cpp)
  target_include_directories(spike2lights PRIVATE
    "${vpmu_SOURCE_DIR}/src/vpx-plugin/third-party" "${vpmu_SOURCE_DIR}/src/libpinmame")
  target_compile_features(spike2lights PRIVATE cxx_std_20)
  target_compile_definitions(spike2lights PRIVATE NOMINMAX WIN32_LEAN_AND_MEAN)
  set_target_properties(spike2lights PROPERTIES PREFIX "" OUTPUT_NAME plugin-spike2lights64
    MSVC_RUNTIME_LIBRARY "MultiThreaded$<$<CONFIG:Debug>:Debug>")
  if(MINGW)
    target_link_options(spike2lights PRIVATE -static)
  endif()
  install(TARGETS spike2lights DESTINATION plugins/spike2lights)
  install(FILES lights/plugin.cfg DESTINATION plugins/spike2lights)
endif()
