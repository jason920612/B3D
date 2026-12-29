#pragma once
#include <string_view>

namespace b3d::render {
// 只在呼叫執行緒的受控測試中生效。安全回收由後端完成。
void inject_device_loss(std::string_view phase);
}
