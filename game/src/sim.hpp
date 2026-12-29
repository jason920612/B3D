#pragma once

#include "api.hpp"
#include <map>

namespace b3d {

// 先檢查完整批次，再依 tick 交付各步，避免錯誤輸入造成部分提交。
std::map<Tick, J> prepare_inputs(const J& state, const J& parameters, Tick ticks);

// 重播的逐欄差異與摘要使用相同投影，排除外殼身分與計時。
J authoritative(const J& state);

} // namespace b3d
