#pragma once
#include "src/api.hpp"
namespace b3d::animation {
J capture(const J& parameters);
J compile(const J& parameters);
J sample(const J& compiled, Tick elapsed, const J& inputs);
void refresh_skin(const J& compiled, J& pose);
}
