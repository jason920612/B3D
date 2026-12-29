set(B3D_SDL_PREFIX "" CACHE PATH "Optional local SDL2 development prefix")
find_path(B3D_SDL_INCLUDE SDL2/SDL.h HINTS "${B3D_SDL_PREFIX}/include" REQUIRED)
find_library(B3D_SDL_LIBRARY NAMES SDL2 libSDL2-2.0.so.0
    HINTS "${B3D_SDL_PREFIX}/lib" REQUIRED)
target_sources(b3d-island PRIVATE "${CMAKE_CURRENT_LIST_DIR}/sdl.cpp")
target_include_directories(b3d-island SYSTEM PRIVATE
    "${B3D_SDL_INCLUDE}" "${B3D_SDL_INCLUDE}/${CMAKE_LIBRARY_ARCHITECTURE}")
target_link_libraries(b3d-island PRIVATE "${B3D_SDL_LIBRARY}")

# Vulkan renders the scene into an offscreen display attachment. Only the
# player needs the loader, SDL and compiled shaders, never the server or CLI.
option(B3D_PLAYER_VULKAN "Build Linux island player with Vulkan 1.3" OFF)
if(B3D_PLAYER_VULKAN)
    find_path(B3D_VULKAN_INCLUDE vulkan/vulkan.h HINTS "${B3D_SDL_PREFIX}/include" REQUIRED)
    find_library(B3D_VULKAN_LIBRARY NAMES vulkan libvulkan.so.1
        HINTS "${B3D_SDL_PREFIX}/lib" REQUIRED)
    find_program(B3D_GLSLANG NAMES glslangValidator glslang HINTS "${B3D_SDL_PREFIX}/bin" REQUIRED)
    find_program(B3D_SPIRV_VAL spirv-val HINTS "${B3D_SDL_PREFIX}/bin" REQUIRED)
    set(render_dir "${CMAKE_CURRENT_LIST_DIR}/../render")
    target_sources(b3d-island PRIVATE "${render_dir}/vulkan.cpp" "${render_dir}/player.cpp")
    target_compile_definitions(b3d-island PRIVATE B3D_PLAYER_GPU=1 B3D_PLAYER_VULKAN=1)
    target_include_directories(b3d-island SYSTEM PRIVATE "${B3D_VULKAN_INCLUDE}")
    target_link_libraries(b3d-island PRIVATE "${B3D_VULKAN_LIBRARY}")

    set(shader_dir "${CMAKE_CURRENT_BINARY_DIR}/shaders")
    set(shader_input "${render_dir}/shaders/baseline.hlsl")
    function(b3d_island_shader output stage entry)
        set(module "${shader_dir}/${output}.spv")
        add_custom_command(OUTPUT "${module}"
            COMMAND "${CMAKE_COMMAND}" -E make_directory "${shader_dir}"
            COMMAND "${B3D_GLSLANG}" -D -S "${stage}" -e "${entry}" -V --target-env vulkan1.3
                    --shift-texture-binding 1 --shift-sampler-binding 2 "${shader_input}" -o "${module}.tmp"
            COMMAND "${B3D_SPIRV_VAL}" --target-env vulkan1.3 "${module}.tmp"
            COMMAND "${CMAKE_COMMAND}" -E rename "${module}.tmp" "${module}"
            DEPENDS "${shader_input}" "${B3D_GLSLANG}" "${B3D_SPIRV_VAL}" VERBATIM)
    endfunction()
    b3d_island_shader(vs vert VSMain)
    b3d_island_shader(ps frag PSMain)
    add_custom_target(b3d_island_shaders DEPENDS "${shader_dir}/vs.spv" "${shader_dir}/ps.spv")
    add_dependencies(b3d-island b3d_island_shaders)
endif()
