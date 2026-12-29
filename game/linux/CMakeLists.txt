cmake_minimum_required(VERSION 3.25)
project(B3DGameLinux LANGUAGES CXX)
if(NOT CMAKE_SYSTEM_NAME STREQUAL "Linux" OR NOT CMAKE_SYSTEM_PROCESSOR MATCHES "^(x86_64|amd64)$")
    message(FATAL_ERROR "Expected Linux x86_64")
endif()
set(CMAKE_CXX_STANDARD 23)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
set(CMAKE_CXX_EXTENSIONS OFF)
set(CMAKE_EXPORT_COMPILE_COMMANDS ON)
find_package(OpenSSL 3 REQUIRED COMPONENTS Crypto)
find_package(Threads REQUIRED)
include(../cmake/server.cmake)
include(CTest)
get_filename_component(game_root "${CMAKE_CURRENT_SOURCE_DIR}/.." ABSOLUTE)
file(SHA256 "${game_root}/vendor/nlohmann/json.hpp" json_digest)
if(NOT json_digest STREQUAL "9bea4c8066ef4a1c206b2be5a36302f8926f7fdc6087af5d20b417d0cf103ea6")
    message(FATAL_ERROR "Expected unmodified nlohmann/json v3.11.3 single header")
endif()
configure_file(../vendor/nlohmann/LICENSE.MIT nlohmann-json-LICENSE.MIT COPYONLY)
add_compile_options(-fno-fast-math -ffp-contract=off)
include_directories(. ../src ../plugins "${CMAKE_CURRENT_BINARY_DIR}/generated")
include_directories(SYSTEM ../vendor)

function(counter_plugin name variant)
    add_library(b3d_counter_${name} MODULE ../plugins/counter.cpp)
    set_target_properties(b3d_counter_${name} PROPERTIES PREFIX "")
    target_compile_definitions(b3d_counter_${name} PRIVATE B3D_COUNTER_VARIANT=${variant})
endfunction()
counter_plugin(v1 1)
counter_plugin(v2 2)
counter_plugin(bad 0)
set(hash_header "${CMAKE_CURRENT_BINARY_DIR}/generated/plugin_hashes.hpp")
file(MAKE_DIRECTORY "${CMAKE_CURRENT_BINARY_DIR}/generated")
add_custom_command(OUTPUT "${hash_header}"
    COMMAND "${CMAKE_COMMAND}"
        "-DV1=$<TARGET_FILE:b3d_counter_v1>"
        "-DV2=$<TARGET_FILE:b3d_counter_v2>"
        "-DBAD=$<TARGET_FILE:b3d_counter_bad>"
        "-DOUTPUT_FILE=${hash_header}"
        -P "${game_root}/cmake/plugin_hashes.cmake"
    DEPENDS b3d_counter_v1 b3d_counter_v2 b3d_counter_bad ../cmake/plugin_hashes.cmake
    VERBATIM)

file(GLOB core CONFIGURE_DEPENDS ../src/*.cpp)
list(FILTER core EXCLUDE REGEX "/(host|main|platform|process)\\.cpp$")
add_library(b3d_core STATIC ${core} "${hash_header}" host.cpp platform.cpp process.cpp)
target_link_libraries(b3d_core PUBLIC OpenSSL::Crypto Threads::Threads ${CMAKE_DL_LIBS})
target_precompile_headers(b3d_core PRIVATE <nlohmann/json.hpp>)
if(NOT B3D_SERVER_ONLY)
    add_executable(b3d-game main.cpp)
    target_link_libraries(b3d-game PRIVATE b3d_core)
    target_precompile_headers(b3d-game REUSE_FROM b3d_core)
endif()
include(../modules.cmake)

if(B3D_HAS_LIGHTING AND NOT B3D_SERVER_ONLY)
    find_package(PkgConfig REQUIRED)
    pkg_check_modules(PIXBUF REQUIRED IMPORTED_TARGET gdk-pixbuf-2.0)
    target_compile_definitions(b3d_core PRIVATE B3D_CPU_LIT=1)
    target_sources(b3d_core PRIVATE
        ../lighting/capture.cpp
        ../render/dispatch.cpp
        ../render/scene.cpp
        ../render/assets_scene.cpp)
    target_link_libraries(b3d_core PUBLIC PkgConfig::PIXBUF)
    if(TARGET b3d-island)
        # The player shares protocol error handling with the host. Give it a
        # dispatch table without the editor lighting commands so static linking
        # never pulls image codecs or CPU baking into the standalone player.
        add_library(b3d_player_dispatch OBJECT ../src/extensions.cpp)
        target_link_libraries(b3d_player_dispatch PRIVATE b3d_core)
        target_compile_options(b3d_player_dispatch PRIVATE -UB3D_HAS_LIGHTING)
        target_sources(b3d-island PRIVATE $<TARGET_OBJECTS:b3d_player_dispatch>)
        target_link_options(b3d-island PRIVATE "LINKER:--as-needed")
    endif()
endif()

if(BUILD_TESTING)
    add_test(NAME linux_cli COMMAND "${CMAKE_COMMAND}" "-DEXE=$<TARGET_FILE:b3d-game>"
        -P "${CMAKE_CURRENT_SOURCE_DIR}/tests/cli.cmake")
    file(GLOB shared_tests CONFIGURE_DEPENDS ../tests/*_test.cpp)
    list(FILTER shared_tests EXCLUDE REGEX "/(modules_restart|platform|process)_test\\.cpp$")
    file(GLOB linux_tests CONFIGURE_DEPENDS tests/*_test.cpp)
    if(B3D_HAS_LIGHTING)
        list(APPEND linux_tests "${game_root}/render/tests/assets_scene_test.cpp")
    endif()
    foreach(src IN LISTS shared_tests linux_tests)
        get_filename_component(name "${src}" NAME_WE)
        add_executable(${name} "${src}")
        target_link_libraries(${name} PRIVATE b3d_core)
        target_compile_options(${name} PRIVATE -UNDEBUG)
        add_test(NAME "${name}" COMMAND ${name})
    endforeach()
endif()
