#pragma once
#include "src/api.hpp"

namespace b3d::network {
J contest(const std::string& instance_id, Tick seed);
bool handles(std::string_view operation);
J operation(const Path& root,const J& request);
J serve(const Path& root,const J& request,const std::string& epoch,bool admin);
}
