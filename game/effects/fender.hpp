#pragma once
#include "common.hpp"

namespace b3d::effects::fender {
void init(J& system);
void step(J& system, const J& inputs, double dt);
}
