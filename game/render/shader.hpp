#pragma once
#include "api.hpp"

namespace b3d::render {
// 批次開始時解析一次。後續切換只影響新讀者。
Path shader_directory(const Path& root);
}
