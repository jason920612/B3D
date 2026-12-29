cmake_minimum_required(VERSION 3.25)
project(B3DGame VERSION 0.6.0 LANGUAGES CXX)
option(B3D_RENDER "Build M7 Vulkan and D3D12 rendering" OFF)
include(cmake/server.cmake)

if(NOT WIN32 OR NOT MSVC OR NOT CMAKE_SIZEOF_VOID_P EQUAL 8)
    message(FATAL_ERROR "B3D Game requires the Windows x64 MSVC toolchain.")
endif()
set(CMAKE_CXX_STANDARD 23)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
set(CMAKE_CXX_EXTENSIONS OFF)
set(CMAKE_MSVC_RUNTIME_LIBRARY "MultiThreaded$<$<CONFIG:Debug>:Debug>")
set(CMAKE_EXPORT_COMPILE_COMMANDS ON)

include(CheckCXXSourceCompiles)
set(CMAKE_REQUIRED_FLAGS "/utf-8 /Zc:__cplusplus /permissive- /EHsc")
function(probe label header snippet)
    check_cxx_source_compiles("#include <${header}>
        int main() { ${snippet} }" B3D_HAS_${label})
    if(NOT B3D_HAS_${label})
        set(missing "${missing} ${label}" PARENT_SCOPE)
    endif()
endfunction()
probe(CXX23 version "static_assert(__cplusplus > 202002L);")
probe(SPAN span "int a[1]{}; std::span<int> s(a); return s[0];")
probe(BIT_CAST bit "static_assert(std::bit_cast<unsigned>(1.0f)==0x3f800000u);")
probe(EXPECTED expected "std::expected<int,int> x(1); return *x;")
probe(JTHREAD thread "std::jthread t([](std::stop_token){});")
probe(FILESYSTEM filesystem "return std::filesystem::path(L\"file\").empty();")
probe(X64 intrin.h "
    #ifndef _M_X64
    #error Unsupported target
    #endif
    return 0;")
if(missing)
    message(FATAL_ERROR "Unsupported toolchain. Missing capabilities:${missing}")
endif()

# Some localized MSVC installations emit UTF-8 even on a non-UTF-8
# console. Preserve the raw prefix so Ninja actually tracks headers.
if(CMAKE_GENERATOR MATCHES "Ninja")
    set(probe_dir "${CMAKE_CURRENT_BINARY_DIR}/CMakeFiles/b3d_probe")
    file(MAKE_DIRECTORY "${probe_dir}")
    file(WRITE "${probe_dir}/probe.hpp" "")
    file(WRITE "${probe_dir}/probe.cpp" "#include \"probe.hpp\"\n")
    execute_process(COMMAND "${CMAKE_CXX_COMPILER}" /nologo /Zs /showIncludes probe.cpp
        WORKING_DIRECTORY "${probe_dir}" OUTPUT_VARIABLE out ERROR_VARIABLE err
        ENCODING NONE COMMAND_ERROR_IS_FATAL ANY)
    if(NOT "${out}${err}" MATCHES "([^\r\n]+: +)[A-Za-z]:[^\r\n]*probe.hpp")
        message(FATAL_ERROR "Cannot determine MSVC header dependency prefix: ${out}${err}")
    endif()
    set(CMAKE_CL_SHOWINCLUDES_PREFIX "${CMAKE_MATCH_1}")
    set(CMAKE_CXX_CL_SHOWINCLUDES_PREFIX "${CMAKE_MATCH_1}")
endif()

file(SHA256 "${CMAKE_CURRENT_SOURCE_DIR}/vendor/nlohmann/json.hpp" json_digest)
if(NOT json_digest STREQUAL "9bea4c8066ef4a1c206b2be5a36302f8926f7fdc6087af5d20b417d0cf103ea6")
    message(FATAL_ERROR "Expected unmodified nlohmann/json v3.11.3 single header")
endif()
configure_file(vendor/nlohmann/LICENSE.MIT nlohmann-json-LICENSE.MIT COPYONLY)
add_compile_options(/utf-8 /EHsc /permissive- /Zc:__cplusplus /fp:strict /bigobj /W4)
add_compile_definitions(NOMINMAX WIN32_LEAN_AND_MEAN UNICODE _UNICODE)
add_link_options(/Brepro /INCREMENTAL:NO)
option(B3D_PORTABLE_RELEASE "Build relocatable Windows release products" OFF)
if(B3D_PORTABLE_RELEASE)
    # MSVC encodes the source path in anonymous namespace RTTI even without /Zi.
    cmake_path(NATIVE_PATH CMAKE_CURRENT_SOURCE_DIR NORMALIZE native_source)
    cmake_path(NATIVE_PATH CMAKE_BINARY_DIR NORMALIZE native_build)
    add_compile_options(/experimental:deterministic "/pathmap:${native_source}=game" "/pathmap:${native_build}=build")
endif()
include_directories(src plugins "${CMAKE_CURRENT_BINARY_DIR}/generated")
include_directories(SYSTEM vendor)

if(EXISTS "${CMAKE_CURRENT_SOURCE_DIR}/plugins/counter.cpp")
    function(counter_plugin name variant)
        add_library(b3d_counter_${name} MODULE plugins/counter.cpp)
        target_compile_definitions(b3d_counter_${name} PRIVATE B3D_COUNTER_VARIANT=${variant})
    endfunction()
    counter_plugin(v1 1)
    counter_plugin(v2 2)
    counter_plugin(bad 0)
    set(hash_header "${CMAKE_CURRENT_BINARY_DIR}/generated/plugin_hashes.hpp")
    add_custom_command(OUTPUT "${hash_header}"
        COMMAND "${CMAKE_COMMAND}"
            "-DV1=$<TARGET_FILE:b3d_counter_v1>"
            "-DV2=$<TARGET_FILE:b3d_counter_v2>"
            "-DBAD=$<TARGET_FILE:b3d_counter_bad>"
            "-DOUTPUT_FILE=${hash_header}"
            -P "${CMAKE_CURRENT_SOURCE_DIR}/cmake/plugin_hashes.cmake"
        DEPENDS b3d_counter_v1 b3d_counter_v2 b3d_counter_bad cmake/plugin_hashes.cmake
        VERBATIM)
endif()

file(GLOB core CONFIGURE_DEPENDS src/*.cpp)
list(REMOVE_ITEM core "${CMAKE_CURRENT_SOURCE_DIR}/src/main.cpp")
if(core)
    add_library(b3d_core STATIC ${core} ${hash_header})
    target_link_libraries(b3d_core PUBLIC bcrypt advapi32)
    if(B3D_RENDER)
        include(cmake/render.cmake)
    endif()
    target_precompile_headers(b3d_core PRIVATE <nlohmann/json.hpp>)
endif()
if(NOT B3D_SERVER_ONLY AND EXISTS "${CMAKE_CURRENT_SOURCE_DIR}/src/main.cpp")
    add_executable(b3d-game src/main.cpp)
    target_link_libraries(b3d-game PRIVATE b3d_core)
    target_precompile_headers(b3d-game REUSE_FROM b3d_core)
endif()

include(CTest)
if(NOT B3D_SERVER_ONLY AND EXISTS "${CMAKE_CURRENT_SOURCE_DIR}/bench/CMakeLists.txt")
    add_subdirectory(bench EXCLUDE_FROM_ALL)
endif()
if(BUILD_TESTING)
    file(GLOB test_sources CONFIGURE_DEPENDS tests/*_test.cpp)
    if(B3D_RENDER)
        file(GLOB render_tests CONFIGURE_DEPENDS render/tests/*_test.cpp)
        list(APPEND test_sources ${render_tests})
    endif()
    foreach(src IN LISTS test_sources)
        get_filename_component(name "${src}" NAME_WE)
        add_executable(${name} "${src}")
        target_link_libraries(${name} PRIVATE b3d_core)
        target_compile_options(${name} PRIVATE /UNDEBUG)
        add_test(NAME "${name}" COMMAND ${name})
        if(src IN_LIST render_tests)
            set_tests_properties("${name}" PROPERTIES LABELS "render")
        endif()
    endforeach()
endif()

include(modules.cmake OPTIONAL)
