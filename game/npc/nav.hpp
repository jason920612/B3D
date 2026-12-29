#pragma once
#include "src/api.hpp"

namespace b3d::npc {
J build_tiles(J& state, const J& parameters);
J find_path(const J& state, const J& parameters);
J world_path(const Path& root, const J& request, const J& state);
}
