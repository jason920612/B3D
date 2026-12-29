#pragma once
#include "src/api.hpp"
namespace b3d::effects {
bool handles(std::string_view operation);
J operation(const Path& root,const J& request);
void dock_tick(J& session);
void dock_presentation(J& session);
J presentation_report(const J& session,bool detail=false);
}
