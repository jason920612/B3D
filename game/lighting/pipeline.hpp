#pragma once
#include "optics.hpp"
#include <optional>
#include <vector>
namespace b3d::lighting {
struct Exposure {
    double manual,dt,rise,fall,lo,hi;
    bool automatic;
    explicit Exposure(const J& options);
    double adapt(std::vector<double> samples,std::optional<double> previous) const;
    J settings() const;
};
J light_set(const J& parameters);
J capture_lit(const Path& root,const J& request,bool bake_only);
J inspect_lit(const Path& root,const J& request);
inline Path task_directory(const Path& root,const std::string& id) {
    return root/"lighting"/"tasks"/sha256(id);
}
}
