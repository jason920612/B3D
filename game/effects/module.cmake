file(GLOB effects_sources CONFIGURE_DEPENDS "${CMAKE_CURRENT_LIST_DIR}/*.cpp")
target_sources(b3d_core PRIVATE ${effects_sources})
