#pragma once
#include "src/api.hpp"

namespace b3d::world {
bool handles(std::string_view operation);
J operation(const Path& root,const J& request);
J manifest(const Path& root,const std::string& world_id,const std::string& revision="");
Path cell_path(const Path& root,const std::string& digest);
J read_cell(const Path& root,const J& manifest,const std::string& cell_id);
J normalize(const J& position,double width=256);
J relative(const J& normalized,const J& origin,double width=256);
std::string cell_key(const J& normalized);
}
