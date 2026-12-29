file(GLOB advanced_sources CONFIGURE_DEPENDS "${CMAKE_CURRENT_LIST_DIR}/*.cpp")
target_sources(b3d_core PRIVATE ${advanced_sources})

option(B3D_ADVANCED_DXR "Enable the M16 DXR 1.1 candidate comparison" OFF)
if(B3D_ADVANCED_DXR)
    if(NOT B3D_RENDER)
        message(FATAL_ERROR "B3D_ADVANCED_DXR requires B3D_RENDER")
    endif()
    find_program(M16_DXC NAMES dxc.exe HINTS "$ENV{VULKAN_SDK}/Bin" REQUIRED)
    set(m16_shader "${CMAKE_CURRENT_BINARY_DIR}/generated/m16_trace_dxil.h")
    add_custom_command(OUTPUT "${m16_shader}"
        COMMAND "${CMAKE_COMMAND}" -E make_directory "${CMAKE_CURRENT_BINARY_DIR}/generated"
        COMMAND "${M16_DXC}" -T cs_6_5 -E main -Ges -Vn m16_trace_dxil -Fh "${m16_shader}"
                "${CMAKE_CURRENT_LIST_DIR}/dxr.hlsl"
        DEPENDS "${CMAKE_CURRENT_LIST_DIR}/dxr.hlsl" "${M16_DXC}"
        VERBATIM)
    target_sources(b3d_core PRIVATE "${m16_shader}")
    set_source_files_properties("${CMAKE_CURRENT_LIST_DIR}/dxr.cpp"
        PROPERTIES COMPILE_DEFINITIONS B3D_ADVANCED_DXR=1)
endif()
