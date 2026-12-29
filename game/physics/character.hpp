#pragma once
#include "world.hpp"

namespace b3d::physics {
struct CharacterContact {
    const char* phase;
    std::string body_id, entity_id;
    V point,normal;
    double time;
};
// 原生狀態跨 tick 保留接地旗標及上一步回饋。只有需要觀察或存檔時才序列化。
struct CharacterMotion {
    bool grounded=false, jumped=false, stepped=false;
    std::string support_id, blocked_by, pushed_body_id;
    V support_local_m,support_velocity_mps,departure_velocity_mps;
    V applied_delta,blocked_delta,external_impulse_ns,external_angular_impulse_nms;
    double push_work_j=0;
    std::vector<CharacterContact> contacts;
    void write(J& control) const;
};
void character_move(Body& b,Bodies& all,V move,V gravity,CharacterMotion& motion);
// p 為膠囊質心。輸入向量採世界座標，平台於該步起點提供路徑。
void character(Body& b, Bodies& all, const J& intent, V gravity, Tick tick);
}
