#pragma once
#include "src/api.hpp"
namespace b3d::graph {
J read_source(const Path& root, const std::string& graph_id = "island.repair");
J repair(bool has_fuse, const J& source = J());
J operation(const Path& root, const J& request);
}

