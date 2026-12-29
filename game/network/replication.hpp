#pragma once
#include "src/api.hpp"
#include <map>
#include <vector>

namespace b3d::network {
// view 已由權威模擬篩掉私有欄位；每個連線各自持有 peer/client。
J replicate(J& peer, J view, const J& parameters);
struct SharedBodies {
    std::string raw,scope;
    struct Player {
        size_t start,length;
        J fields;
        std::string scope;
    };
    std::string public_view;
    J scope_view;
    std::map<std::string,Player> players;
    std::string npc_scope;
};
struct BodyScope {
    std::string instance,world,digest;
    std::vector<std::string> ids;
};
SharedBodies encode_bodies(const J& world,BodyScope* cache=nullptr);
std::string stream_snapshot(J& peer,const J& world,const std::string& player,const SharedBodies& shared);
J apply_replica(J& client, const J& packet);
Tick apply_stream(J& client, J&& packet);
J interpolate_replica(const J& client, double render_tick);
J network_test(const Path& root, const J& parameters);
J network_replay(const Path& root, const J& parameters);
}
