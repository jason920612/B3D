target_sources(b3d_core PRIVATE
    ${CMAKE_CURRENT_LIST_DIR}/module.cpp
    ${CMAKE_CURRENT_LIST_DIR}/coordinates.cpp
    ${CMAKE_CURRENT_LIST_DIR}/generate.cpp
    ${CMAKE_CURRENT_LIST_DIR}/stream.cpp
    ${CMAKE_CURRENT_LIST_DIR}/environment.cpp)

if(NOT B3D_SERVER_ONLY AND EXISTS "${CMAKE_CURRENT_LIST_DIR}/../tests/m12_late.cpp")
    add_executable(b3d-stream-late EXCLUDE_FROM_ALL "${CMAKE_CURRENT_LIST_DIR}/../tests/m12_late.cpp")
    target_link_libraries(b3d-stream-late PRIVATE b3d_core)
endif()
