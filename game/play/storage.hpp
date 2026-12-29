#pragma once
#include "src/platform.hpp"

namespace b3d::play {
inline Path location(const Path& root,std::string_view type,const std::string& id) {
    if(!id.starts_with(type) || id.size()>64 || id.find_first_not_of("abcdefghijklmnopqrstuvwxyz0123456789-")!=std::string::npos)
        throw Error("INVALID_ARGUMENT","Invalid island identifier");
    return root/"play"/(id+".json");
}
inline J load_json(const Path& p) {
    if(!file_exists(p)) throw Error("NOT_FOUND","Island record missing");
    auto s=J::parse(read_file(p));
    if(s.at("schema_version")!=1) throw Error("REVISION_CONFLICT","Unsupported island version");
    return s;
}
}
