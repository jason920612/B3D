#pragma once
#include "src/api.hpp"
namespace b3d::world {
J stream(const Path& root,const J& request);
J residency(const Path& root,const J& request);
void follow(const Path& root,const J& session);
}
