#pragma once
#include "api.hpp"

namespace b3d::render {
bool windows_alive();
#if defined(B3D_HAS_ANIMATION)
Frame present_pose(const Path& root,const Scene&,const std::string& backend,bool debug,int size,
                   bool sun_dxr,const Scene* previous);
#endif
}
