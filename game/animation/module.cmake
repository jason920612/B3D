target_sources(b3d_core PRIVATE
    ${CMAKE_CURRENT_LIST_DIR}/module.cpp
    ${CMAKE_CURRENT_LIST_DIR}/pose.cpp
    ${CMAKE_CURRENT_LIST_DIR}/rag.cpp
    ${CMAKE_CURRENT_LIST_DIR}/motion.cpp)

if(WIN32 AND B3D_RENDER AND NOT B3D_SERVER_ONLY)
    set(skin_source "${CMAKE_CURRENT_LIST_DIR}/skin.hlsl")
    set(skin_dxc "$ENV{VULKAN_SDK}/Bin/dxc.exe")
    foreach(format IN ITEMS dxil spv)
        set(skin_header "${CMAKE_CURRENT_BINARY_DIR}/generated/m13_skin_${format}.h")
        set(skin_flags "")
        if(format STREQUAL "spv")
            set(skin_flags -spirv -fspv-target-env=vulkan1.3 -fvk-u-shift 1 0)
        endif()
        add_custom_command(OUTPUT "${skin_header}"
            COMMAND "${CMAKE_COMMAND}" -E make_directory "${CMAKE_CURRENT_BINARY_DIR}/generated"
            COMMAND "${skin_dxc}" -T cs_6_0 -E CSMain -HV 2021 -WX -O3 -Zpr ${skin_flags}
                    -Vn m13_skin_${format} -Fh "${skin_header}" "${skin_source}"
            DEPENDS "${skin_source}" "${skin_dxc}"
            VERBATIM)
        target_sources(b3d_core PRIVATE "${skin_header}")
    endforeach()
    target_sources(b3d_core PRIVATE ${CMAKE_CURRENT_LIST_DIR}/skin.cpp)
endif()
