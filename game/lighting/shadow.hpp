#pragma once
#include "render/api.hpp"

namespace b3d::lighting {
using ShadowMask = std::function<bool(uint32_t, double, double)>;

// 燈的索引沿用輸入順序，位置為絕對世界座標，depth_m 沿相機前向量。
class ShadowAtlas {
    friend class ShadowProbe;
    struct Data;
    std::shared_ptr<const Data> data;
public:
    ShadowAtlas(const render::Scene&, const J& lights, const J& options=J::object(), ShadowMask mask={});
    double visibility(size_t light_index, std::array<double,3> position,
                      std::array<double,3> normal, double depth_m, double* bias_m=nullptr) const;
    const J& report() const;
};
J calibrate_shadows(bool gpu=false, const std::string& adapter={}, bool debug=false);
}
