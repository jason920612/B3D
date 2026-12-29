#pragma once
#include "world.hpp"

namespace b3d::physics {
inline constexpr std::size_t block_row_limit=128;
// before 保留控制器推箱、輪胎施力前的動態狀態。
void solve(Bodies& all, J& world, const J& intents, Tick tick, const Bodies& before);
}
