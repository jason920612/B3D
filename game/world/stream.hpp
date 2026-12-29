#pragma once
#include "src/api.hpp"
#include <map>
#include <memory>
namespace b3d::world {
using StreamPages = std::map<std::string,std::shared_ptr<const J>>;
using StreamFrame = std::function<void(const J&, const StreamPages&)>;
// Optional in-process I/O barrier for deterministic deadline tests. Never supplied over JSON.
using ReadGate = std::function<void(const std::string&)>;
J gated_stream(const Path& root,const J& request,const ReadGate& before_read);
// Invoked on the committing thread. References expire on the next tick.
J observed_route(const Path& root,const J& request,const StreamFrame& observer);
J stream(const Path& root,const J& request);
J residency(const Path& root,const J& request);
void follow(const Path& root,const J& session);
}
