target_sources(b3d_core PRIVATE
    ${CMAKE_CURRENT_LIST_DIR}/module.cpp
    ${CMAKE_CURRENT_LIST_DIR}/material.cpp
    ${CMAKE_CURRENT_LIST_DIR}/shadow.cpp
    ${CMAKE_CURRENT_LIST_DIR}/optics.cpp)
if(B3D_RENDER)
    target_sources(b3d_core PRIVATE
        "${CMAKE_CURRENT_LIST_DIR}/capture.cpp"
        "${CMAKE_CURRENT_LIST_DIR}/optics_gpu.cpp")
    foreach(shader cluster optics_gpu shadow_gpu)
        set(shader_header "${CMAKE_CURRENT_BINARY_DIR}/generated/${shader}_dxil.h")
        set(shader_input "${CMAKE_CURRENT_LIST_DIR}/${shader}.hlsl")
        add_custom_command(OUTPUT "${shader_header}"
            COMMAND "$ENV{VULKAN_SDK}/Bin/dxc.exe" -T cs_6_0 -E main -Vn ${shader}_dxil
                -Fh "${shader_header}" "${shader_input}"
            DEPENDS "${shader_input}" "${CMAKE_CURRENT_LIST_DIR}/optical_core.hlsl"
            VERBATIM)
        target_sources(b3d_core PRIVATE "${shader_header}")
    endforeach()
endif()
