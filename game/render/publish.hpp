#pragma once
#include "api.hpp"

namespace b3d::render {
void write_display_png(const Path& path, const Frame&, uint32_t width, uint32_t height);
// 回傳值與磁碟上的 manifest.json 一致。所有 path 皆相對於授權的 root。
// 同一 id 僅能發布一次，重送由擷取端依任務鍵重用既有清單。
J publish(const Path& root, const std::string& id, const Scene& scene, const Frame& frame,
          uint32_t width, uint32_t height, const J& planes, const J& metadata, const J& request);
}
