#pragma once
#include "src/api.hpp"
namespace b3d::trial {
bool handles(std::string_view operation);
J operation(const Path& root,const J& request);
J island(const Path& root,const J& request);
}
