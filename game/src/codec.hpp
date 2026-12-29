#pragma once

#include "api.hpp"

namespace b3d {
// 一次只解碼一個獨立的快照區塊。檔案層也應在配置讀取緩衝前套用此上限。
inline constexpr std::size_t max_block_bytes = 64 * 1024 * 1024;
std::string encode(const J& state);
J decode(std::string_view block);
J registry();
} // namespace b3d
