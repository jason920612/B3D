#pragma once
#include "physics/character.hpp"
#include <span>

namespace b3d::play {
struct NpcMotion : physics::CharacterMotion {
    physics::Body body;
    bool active=true,authorized=true,alive=true,scripted=false;
};

inline physics::V npc_move_input(physics::V velocity) {
    const auto scale=std::max(4.,norm(velocity));
    return {velocity.x/scale,velocity.y/scale,0};
}

// 單一移動來源。即使拒絕意圖仍執行 M9，以維持重力與移動平台的影響。
inline bool apply_npc_move(NpcMotion& actor,physics::V velocity,physics::Bodies& scene,Tick now,Tick expires) {
    const bool allowed=actor.active && actor.authorized && actor.alive && !actor.scripted && now<expires;
    physics::character_move(actor.body,scene,allowed?npc_move_input(velocity):physics::V{},
                            {0,0,-9.81},actor);
    return allowed;
}

struct NpcMove {
    NpcMotion& actor;
    physics::V velocity;
    Tick expires;
    bool applied=false;
};

// 共同的可推動剛體按呼叫者的穩定順序接收衝量。分區平行時僅供互不相依的場景使用。
inline void apply_npc_moves(std::span<NpcMove> intents,physics::Bodies& scene,Tick now) {
    for(auto& intent:intents)
        intent.applied=apply_npc_move(intent.actor,intent.velocity,scene,now,intent.expires);
}
}
