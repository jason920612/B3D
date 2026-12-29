#pragma once
#include "src/api.hpp"

namespace b3d::network {
J transport(const Path& root, const J& request);
int run_server(const Path& root, const std::string& launch_id, int port);
}
