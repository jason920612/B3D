#pragma once
#include "loader.hpp"

namespace b3d::assets {
bool handles(std::string_view operation);
J operation(const Path& root, const J& request);
}
