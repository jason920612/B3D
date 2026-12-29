target_sources(b3d_core PRIVATE
    ${CMAKE_CURRENT_LIST_DIR}/module.cpp
    ${CMAKE_CURRENT_LIST_DIR}/coordinates.cpp
    ${CMAKE_CURRENT_LIST_DIR}/generate.cpp
    ${CMAKE_CURRENT_LIST_DIR}/stream.cpp
    ${CMAKE_CURRENT_LIST_DIR}/environment.cpp)

# Standalone offline diagnostic. Do not link D3D12 into the server or host.
if(WIN32 AND NOT B3D_SERVER_ONLY AND EXISTS "${CMAKE_CURRENT_LIST_DIR}/../tests/m12_views.cpp")
    add_executable(b3d-stream-views EXCLUDE_FROM_ALL "${CMAKE_CURRENT_LIST_DIR}/../tests/m12_views.cpp")
    target_link_libraries(b3d-stream-views PRIVATE b3d_core d3d12 d3dcompiler dxgi psapi)
endif()

if(NOT B3D_SERVER_ONLY AND EXISTS "${CMAKE_CURRENT_LIST_DIR}/../tests/m12_late.cpp")
    add_executable(b3d-stream-late EXCLUDE_FROM_ALL "${CMAKE_CURRENT_LIST_DIR}/../tests/m12_late.cpp")
    target_link_libraries(b3d-stream-late PRIVATE b3d_core)
endif()
