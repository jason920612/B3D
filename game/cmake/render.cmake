find_package(Vulkan 1.3 REQUIRED)
find_package(Python3 3.11 REQUIRED COMPONENTS Interpreter)
file(GLOB render_sources CONFIGURE_DEPENDS render/*.cpp)
target_sources(b3d_core PRIVATE ${render_sources})
target_include_directories(b3d_core PUBLIC "${CMAKE_CURRENT_SOURCE_DIR}/render" "${CMAKE_CURRENT_SOURCE_DIR}")
target_compile_definitions(b3d_core PUBLIC B3D_RENDER=1)
if(NOT B3D_PORTABLE_RELEASE)
    set_property(SOURCE render/shader.cpp APPEND PROPERTY
        COMPILE_DEFINITIONS B3D_SHADER_PYTHON="${Python3_EXECUTABLE}")
endif()
target_link_libraries(b3d_core PUBLIC Vulkan::Vulkan delayimp d3d12 dxgi user32 gdi32 windowscodecs ole32 crypt32)
# Keep simulation and D3D12 available if the Vulkan loader is absent.
target_link_options(b3d_core INTERFACE /DELAYLOAD:vulkan-1.dll)

set(shader_source "${CMAKE_CURRENT_SOURCE_DIR}/render/shaders")
if(CMAKE_CONFIGURATION_TYPES)
    set(shader_dir "${CMAKE_CURRENT_BINARY_DIR}/$<CONFIG>/shaders")
else()
    set(shader_dir "${CMAKE_CURRENT_BINARY_DIR}/shaders")
endif()
set(shader_outputs manifest.json vs.dxil ps.dxil vs.spv ps.spv build.py baseline.hlsl)
list(TRANSFORM shader_outputs PREPEND "${shader_dir}/")
add_custom_command(OUTPUT ${shader_outputs}
    COMMAND "${CMAKE_COMMAND}" -E make_directory "${shader_dir}"
    COMMAND "${Python3_EXECUTABLE}" -I "${shader_source}/build.py" --output "${shader_dir}"
    COMMAND "${CMAKE_COMMAND}" -E copy_if_different
        "${shader_source}/build.py" "${shader_source}/baseline.hlsl" "${shader_dir}"
    DEPENDS "${shader_source}/build.py" "${shader_source}/baseline.hlsl"
    VERBATIM)
add_custom_target(b3d_shaders DEPENDS ${shader_outputs})
add_dependencies(b3d_core b3d_shaders)

# 內嵌僅玩家使用的 SM 6.5 變體。M7 可替換的雙後端介面與資源配置不變。
set(sun_shader "${CMAKE_CURRENT_BINARY_DIR}/generated/player_sun_dxil.h")
set(sun_dxc "$ENV{VULKAN_SDK}/Bin/dxc.exe")
add_custom_command(OUTPUT "${sun_shader}"
    COMMAND "${CMAKE_COMMAND}" -E make_directory "${CMAKE_CURRENT_BINARY_DIR}/generated"
    COMMAND "${sun_dxc}" -T ps_6_5 -E PSMain -HV 2021 -WX -O3 -Zpr -D B3D_PLAYER_SUN_DXR=1
            -Vn player_sun_dxil -Fh "${sun_shader}" "${shader_source}/baseline.hlsl"
    DEPENDS "${shader_source}/baseline.hlsl" "${sun_dxc}"
    VERBATIM)
target_sources(b3d_core PRIVATE "${sun_shader}")
target_include_directories(b3d_core PRIVATE "${CMAKE_CURRENT_BINARY_DIR}/generated")
