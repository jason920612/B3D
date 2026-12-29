#pragma once
#include "src/api.hpp"

namespace b3d::animation {
J handoff(J& actor, const J& parameters, Tick tick);
void rag_step(J& actor, Tick tick);
}
