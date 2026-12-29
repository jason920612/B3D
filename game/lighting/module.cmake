target_sources(b3d_core PRIVATE
    ${CMAKE_CURRENT_LIST_DIR}/module.cpp
    ${CMAKE_CURRENT_LIST_DIR}/material.cpp
    ${CMAKE_CURRENT_LIST_DIR}/shadow.cpp
    ${CMAKE_CURRENT_LIST_DIR}/optics.cpp)
if(B3D_RENDER)
    set(cluster_shader "${CMAKE_CURRENT_BINARY_DIR}/generated/cluster_dxil.h")
    add_custom_command(OUTPUT "${cluster_shader}"
        COMMAND "$ENV{VULKAN_SDK}/Bin/dxc.exe" -T cs_6_0 -E main -Vn cluster_dxil
            -Fh "${cluster_shader}" "${CMAKE_CURRENT_LIST_DIR}/cluster.hlsl"
        DEPENDS "${CMAKE_CURRENT_LIST_DIR}/cluster.hlsl"
        VERBATIM)
    target_sources(b3d_core PRIVATE ${CMAKE_CURRENT_LIST_DIR}/capture.cpp "${cluster_shader}")
endif()
