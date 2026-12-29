#pragma once
#include "src/api.hpp"
namespace b3d::physics {
bool handles(std::string_view operation);
J operation(const Path& root,const J& request);
}
