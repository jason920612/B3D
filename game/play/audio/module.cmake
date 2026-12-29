target_sources(b3d_core PRIVATE ${CMAKE_CURRENT_LIST_DIR}/bank.cpp ${CMAKE_CURRENT_LIST_DIR}/mixer.cpp
    ${CMAKE_CURRENT_LIST_DIR}/island.cpp
    ${CMAKE_CURRENT_LIST_DIR}/commands.cpp)
if(BUILD_TESTING)
    add_executable(m10_audio_test ${CMAKE_CURRENT_LIST_DIR}/test.cpp)
    target_link_libraries(m10_audio_test PRIVATE b3d_core)
    target_compile_definitions(m10_audio_test PRIVATE B3D_AUDIO_INTEGRATED)
    if(MSVC)
        target_compile_options(m10_audio_test PRIVATE /UNDEBUG)
    else()
        target_compile_options(m10_audio_test PRIVATE -UNDEBUG)
    endif()
    add_test(NAME m10_audio_test COMMAND m10_audio_test)
endif()
