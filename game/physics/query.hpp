#pragma once
#include "world.hpp"
#include <optional>

namespace b3d::physics {
// 固定在呼叫者指定的快照，查詢期間不推進物件。
J query(const J& world, const J& parameters);

// 常駐場景的最近實體碰撞面。結果只借用來源 Bodies 內的物件。
struct RayHit {
    const Body* body;
    double t_m;
    V point,normal;
};
std::optional<RayHit> raycast(const Bodies&, V origin, V direction, double max_m,
                              std::string_view exclude_entity="", unsigned mask=~0u);
}
