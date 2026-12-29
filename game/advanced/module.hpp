#pragma once
#include "src/api.hpp"
namespace b3d::advanced {
bool handles(std::string_view);
J hardware_query(const J& scene,const J& params);
J operation(const Path&,const J&);
}
