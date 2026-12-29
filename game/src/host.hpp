#pragma once
#include "api.hpp"

namespace b3d {
// One local endpoint per user, integrity level, executable and storage root.
std::string client(const Path& root, const std::string& request);
int host(const Path& root);
}
