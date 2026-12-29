#pragma once
#include "api.hpp"

namespace b3d {
// 在實例鎖內，且於每次發布前驗證宿主交付的工作租約。
void validate_lease(const J& request);
}
