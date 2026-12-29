#pragma once
#include "api.hpp"

namespace b3d::queue {
using Worker = std::function<J(const Path&, const J&)>;

// 每個 Worker 接收單一目標。返回或拋錯前，工作程序必須已退出並釋放資源。
J run(const Path& root, const J& request, const Worker& worker);
}
