#pragma once
#include "src/api.hpp"

namespace b3d::assets {
J load(const Path& root, const std::string& manifest_digest);
std::string latest(const Path& root, const std::string& world_id);
bool compatible(const J& previous, const J& next);
}
