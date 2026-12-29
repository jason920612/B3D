#pragma once
#include "src/api.hpp"
namespace b3d::graph {
J run_script(const std::string& ref, bool has_fuse, Tick seed, const std::string& node);
std::string script_digest(const std::string& ref);
}
