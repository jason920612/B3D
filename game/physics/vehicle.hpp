#pragma once
#include "world.hpp"

namespace b3d::physics {
void initialize_vehicle(Body& b, Bodies& all);
// 只更新底盤和支撐的速度。共同求解器負責重力、位姿積分及底盤碰撞。
void vehicle(Body& b, Bodies& all, const J& intent, V gravity, Tick tick);
}
