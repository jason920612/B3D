#pragma once

#include "src/api.hpp"

namespace b3d::world {
J default_source();
J dependencies(const J& source, const std::string& cell_id);
J generate(const J& source, const std::string& cell_id);
J validate_edges(const J& cell, const J& neighbor);
double terrain_height(const J& cell, double x, double y);
}
