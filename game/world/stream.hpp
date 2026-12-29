#pragma once
#include "src/api.hpp"
namespace b3d::world {
// Optional in-process I/O barrier for deterministic deadline tests. Never supplied over JSON.
using ReadGate = std::function<void(const std::string&)>;
J gated_stream(const Path& root,const J& request,const ReadGate& before_read);
J stream(const Path& root,const J& request);
J residency(const Path& root,const J& request);
void follow(const Path& root,const J& session);
}
