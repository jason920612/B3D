#pragma once
#include "src/api.hpp"

namespace b3d::animation {
bool handles(std::string_view operation);
J operation(const Path& root,const J& request);
void step(J& session,J& actions);
}
