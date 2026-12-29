#pragma once
#include "src/api.hpp"
#include <limits>

namespace b3d::animation {
void validate_motion_graph(const J& graph,size_t clip_count=std::numeric_limits<size_t>::max());
void motion_step(J& actor, const J& compiled, J& pose, Tick tick);
}
