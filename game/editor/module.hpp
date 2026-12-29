#pragma once
#include "src/api.hpp"
namespace b3d::editor {
// Sessions and edits share the M8 Python workspace service, never a game instance.
inline bool handles(std::string_view) { return false; }
inline J operation(const Path&,const J&) {
    throw Error("CAPABILITY_UNAVAILABLE","Use the workspace editor service");
}
}
