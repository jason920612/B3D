#pragma once
#include "module.hpp"
#ifdef B3D_HAS_WORLD
#include "world/module.hpp"
#endif
#include <cmath>

namespace b3d::advanced {
// Validate the whole per-view route before publishing its first frame. Sources
// and paging stay in the authored frame; only a transient draw copy is moved.
inline J rebase_path(const J& spec,size_t count) {
#ifdef B3D_HAS_WORLD
    if(!spec.is_object()||spec.size()!=3||!spec.contains("source_cell")||
       !spec.contains("cell_width_m")||!spec.at("cell_width_m").is_number_integer()||
       !spec.contains("origin_cells")||!spec.at("origin_cells").is_array()||
       spec.at("origin_cells").size()!=count)
        throw Error("INVALID_ARGUMENT","Expected a source cell, cell width and one origin cell per frame");
    auto width=spec.at("cell_width_m").get<double>();
    auto position=[](const J& cell) {
        if(!cell.is_array()||cell.size()!=3||!cell[0].is_string()||!cell[1].is_string()||!cell[2].is_string())
            throw Error("INVALID_ARGUMENT","Expected three decimal cell strings");
        return J{{"cell",cell},{"local",{0,0,0}}};
    };
    auto source=position(spec.at("source_cell"));
    J route=J::array();
    for(auto& cell:spec.at("origin_cells"))
        route.push_back({{"source_cell",spec.at("source_cell")},{"cell_width_m",width},
                         {"origin_cell",cell},{"shift_m",world::relative(source,position(cell),width)}});
    return route;
#else
    (void)spec; (void)count;
    throw Error("CAPABILITY_UNAVAILABLE","Camera rebasing requires the world module");
#endif
}

inline void rebase_frame(J& active,J& params,const J& origin) {
    const auto& shift=origin.at("shift_m");
    auto move_point=[&](J& point) {
        if(!point.is_array()||point.size()!=3) throw Error("INVALID_ARGUMENT","Expected a 3D position");
        for(size_t i=0;i<3;++i) {
            double v=point.at(i).get<double>();
            double result=v+shift.at(i).get<double>();
            if(!(std::abs(v)<0x1p42&&std::abs(result)<0x1p42))
                throw Error("INVALID_ARGUMENT","Rebased position outside 1 mm precision");
            point[i]=result;
        }
    };
    move_point(active.at("camera").at("position"));
    move_point(active.at("camera").at("target"));
    for(auto& tri:active.at("triangles"))
        for(auto key:{"a","b","c"}) move_point(tri.at(key));
    if(active.contains("lights")) for(auto& light:active.at("lights")) {
        auto& kind=light.at("kind");
        if(kind=="directional"||kind=="sky") continue;
        if(!light.contains("position")) light["position"]={0.,0.,0.};
        move_point(light.at("position"));
    }
    auto& cfg=params["temporal"];
    if(!cfg.contains("origin")) cfg["origin"]={0.,0.,0.};
    move_point(cfg.at("origin"));
    params["render_origin"]=origin;
}
}
