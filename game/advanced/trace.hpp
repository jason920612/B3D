#pragma once
#include "src/api.hpp"
#include <array>
#include <memory>

namespace b3d::advanced {
using V = std::array<double,3>;
struct Surface {
    bool hit{};
    double distance{};
    V normal{}, direct{}, albedo{}, emission{};
    std::string entity;
    double metallic{}, roughness{};
    int primitive{-1};
};

class Trace {
    struct Impl;
    std::shared_ptr<const Impl> impl;
    friend J trace_frame(const J&, const J&);
    friend J trace_query(const J&, const J&);
    friend J compare_hardware(const J&, const J&, const J&);
public:
    explicit Trace(const J& scene);
    Surface surface(V origin, V direction, std::uint64_t seed=0) const;
    bool visible(V origin, V end) const;
};
J trace_query(const J& scene, const J& params);
J compare_hardware(const J& scene, const J& params, const J& raw);
J trace_frame(const J& scene, const J& params);
}
