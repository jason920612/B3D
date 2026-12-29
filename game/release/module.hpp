#pragma once
#include "src/api.hpp"
#include <algorithm>

namespace b3d::release {
// Native hosts may inspect a published index offline. The authoring CLI also
// returns channel history and owns packaging and channel writes.
inline bool handles(std::string_view op) { return op == "game.release.inspect"; }

inline J operation(const Path& root, const J& request) {
    auto id = request.at("parameters").at("release_id").get<std::string>();
    if (id.size() != 64 || id.find_first_not_of("0123456789abcdef") != id.npos)
        throw Error("INVALID_ARGUMENT", "Invalid release digest");
    auto index = decode(read_file(root / "release" / id / "index.json"));
    if (index.at("release_id").get<std::string>() != id)
        throw Error("EXECUTION_FAILED", "Wrong release id");
    index.erase("release_id");
    if (sha256(index.dump()) != id)
        throw Error("EXECUTION_FAILED", "Release index digest mismatch");
    auto worlds = request.at("targets").get<std::vector<std::string>>();
    std::sort(worlds.begin(), worlds.end());
    if (index.at("targets").get<std::vector<std::string>>() != worlds)
        throw Error("INVALID_ARGUMENT", "Release worlds differ");
    index["release_id"] = id;
    return J{{"index", index}};
}
}
