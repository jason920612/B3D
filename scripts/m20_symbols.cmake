# Opt-in via CMAKE_PROJECT_INCLUDE in a fresh Ninja Release build directory.
# Symbols never go into the install tree or the public static SDK library.
include_guard(GLOBAL)
if(NOT CMAKE_GENERATOR STREQUAL "Ninja" OR NOT CMAKE_BUILD_TYPE STREQUAL "Release")
    message(FATAL_ERROR "M20 private symbols require Ninja Release")
endif()

function(b3d_private_symbols)
    set(private "${CMAKE_BINARY_DIR}/private-symbols")
    file(MAKE_DIRECTORY "${private}")
    get_property(targets DIRECTORY PROPERTY BUILDSYSTEM_TARGETS)
    foreach(target IN LISTS targets)
        if(NOT target MATCHES "^(b3d-|b3d_)")
            continue()
        endif()
        get_target_property(kind "${target}" TYPE)
        if(target STREQUAL "b3d_sdk" OR NOT kind MATCHES "^(EXECUTABLE|MODULE_LIBRARY|SHARED_LIBRARY|STATIC_LIBRARY|OBJECT_LIBRARY)$")
            continue()
        endif()
        if(MSVC)
            target_compile_options("${target}" PRIVATE /Z7)
        elseif(CMAKE_SYSTEM_NAME STREQUAL "Linux" AND CMAKE_OBJCOPY)
            target_compile_options("${target}" PRIVATE -g1
                "-ffile-prefix-map=${CMAKE_BINARY_DIR}=build"
                "-ffile-prefix-map=${CMAKE_SOURCE_DIR}=source")
        else()
            message(FATAL_ERROR "Expected MSVC or Linux with objcopy")
        endif()
        if(kind MATCHES "^(STATIC_LIBRARY|OBJECT_LIBRARY)$")
            continue()
        endif()
        if(MSVC)
            set_target_properties("${target}" PROPERTIES PDB_OUTPUT_DIRECTORY "${private}" PDB_NAME "${target}")
            target_link_options("${target}" PRIVATE /DEBUG:FULL /INCREMENTAL:NO /OPT:REF /OPT:ICF
                "/PDBALTPATH:${target}.pdb")
        else()
            set(sym "${private}/${target}.debug")
            target_link_options("${target}" PRIVATE "LINKER:--build-id=sha1")
            add_custom_command(TARGET "${target}" POST_BUILD
                COMMAND "${CMAKE_OBJCOPY}" --only-keep-debug "$<TARGET_FILE:${target}>" "${sym}"
                COMMAND "${CMAKE_OBJCOPY}" --strip-debug "$<TARGET_FILE:${target}>"
                COMMAND "${CMAKE_OBJCOPY}" "--add-gnu-debuglink=${sym}" "$<TARGET_FILE:${target}>"
                BYPRODUCTS "${sym}" VERBATIM)
        endif()
    endforeach()
endfunction()
cmake_language(DEFER CALL b3d_private_symbols)
