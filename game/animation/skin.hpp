#pragma once
#include "src/api.hpp"

namespace b3d::animation {
J draw_skin(const Path& root,const J& compiled,const J& pose,const std::string& backend,bool debug,
            bool sun_dxr,const J* previous);
}
