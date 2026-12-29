#pragma once
#include "src/api.hpp"
#include <memory>

namespace b3d::advanced {
// 一個串流視圖持有一份。未完成的幀不會發布探針與歷史。
class Temporal {
    struct History;
    std::unique_ptr<History> previous;
public:
    Temporal();
    ~Temporal();
    Temporal(Temporal&&) noexcept;
    Temporal& operator=(Temporal&&) noexcept;
    J update(const J& scene, const J& params);
};
}
