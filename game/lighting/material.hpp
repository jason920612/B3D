#pragma once
#include "src/api.hpp"
#include <array>
#include <memory>

namespace b3d::lighting {
struct Surface {
    std::array<double,3> base_color{.8,.8,.8}, emission{}, normal{0,0,1};
    double metallic=0, roughness=.5, opacity=1, cutoff=.5, ior=1.5;
    bool covered=true, blend=false;
};
struct MaterialProgram;
struct Material {
    std::shared_ptr<const MaterialProgram> program;
    Surface sample(double u=0, double v=0, unsigned mip=0) const;
};
Material make_material(const J& definition, const J& overrides=J::object());
Material load_material(const Path& root, const std::string& candidate, const std::string& id);
J compile_materials(const Path& root, const J& parameters);
}
