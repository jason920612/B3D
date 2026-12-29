#pragma once
#include "src/api.hpp"
namespace b3d::lighting {
bool handles(std::string_view operation);
bool is_capture(const Path& root,const J& parameters);
J operation(const Path& root,const J& request);
}
