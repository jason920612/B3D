# Isolated builds keep experimental page sizes out of the runtime and tests.
add_library(m6_bench_support STATIC
    ../src/platform.cpp ../src/graph.cpp ../src/codec.cpp ../src/memory.cpp)
target_link_libraries(m6_bench_support PUBLIC bcrypt advapi32 psapi)
target_precompile_headers(m6_bench_support PRIVATE <nlohmann/json.hpp>)
add_custom_target(m6_bench)
foreach(size 32 64 128)
    add_executable(m6_bench_${size} bench.cpp ../src/ecs.cpp)
    target_compile_definitions(m6_bench_${size} PRIVATE B3D_BENCH_PAGE_SIZE=${size})
    target_link_libraries(m6_bench_${size} PRIVATE m6_bench_support)
    add_dependencies(m6_bench m6_bench_${size})
endforeach()

if(B3D_RENDER AND EXISTS "${CMAKE_CURRENT_SOURCE_DIR}/render_bench.cpp")
    add_executable(render_bench render_bench.cpp)
    target_link_libraries(render_bench PRIVATE b3d_core psapi)
    set_target_properties(render_bench PROPERTIES RUNTIME_OUTPUT_DIRECTORY "${CMAKE_BINARY_DIR}")
endif()
