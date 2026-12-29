#pragma once
#include "src/api.hpp"
#include <array>
#include <memory>

namespace b3d::advanced {
// Immutable, worker-safe sampler. UVs refer to virtual mip 0.
class PageTexture {
    struct Data;
    std::shared_ptr<const Data> data;
public:
    explicit PageTexture(const J& texture);
    std::array<double,4> sample(double u,double v,double mip=0) const;
};
J page_frame(J& scene,const J& params,J& cache);
}
