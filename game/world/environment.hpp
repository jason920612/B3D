#pragma once
#include "src/api.hpp"

namespace b3d::world {
J sample(const Path& root, const J& request);
// position 使用 normalize() 的結果。輸出可直接送給 M11 parameters.environment。
J weather(const J& position, Tick tick, const J& environment = J::object(),
          std::uint64_t seed = 0);
}
