#pragma once
#include "module.hpp"
// Linux CPU lighting links the same committed scene reader without a GPU device.
#if defined(B3D_RENDER) || defined(B3D_CPU_LIT)
#include "render/api.hpp"
#ifdef B3D_HAS_ASSETS
#include "assets/loader.hpp"
#endif
#ifdef B3D_HAS_WORLD
#include "world/module.hpp"
#endif
#if defined(B3D_HAS_PLAY) && defined(B3D_HAS_ANIMATION)
#include "play/session.hpp"
#endif
#endif
#include <numbers>

namespace b3d::advanced {
inline J snapshot(const Path& root,J& view,const J& p) {
#if defined(B3D_RENDER) || defined(B3D_CPU_LIT)
    J state=render::pinned(root,view);
    view["snapshot_digest"]=state.at("snapshot_digest");
    view["tick"]=state.at("tick");
    view["include_casters"]=true;
#ifdef B3D_HAS_ASSETS
    if(p.contains("manifest_digest")) {
        auto id=p.at("manifest_digest").get<std::string>();
        state["asset"]=assets::load(root,id);
        if(state.at("asset").at("world_id")!=view.at("world_id"))
            throw Error("REVISION_CONFLICT","Asset belongs to a different world");
        view["manifest_digest"]=id;
    }
#else
    if(p.contains("manifest_digest")) throw Error("CAPABILITY_UNAVAILABLE","Build with assets for custom geometry");
#endif
    if(view.contains("pose_bindings")) {
#if defined(B3D_HAS_PLAY) && defined(B3D_HAS_ANIMATION) && defined(B3D_HAS_ASSETS)
        if(!state.contains("asset")||!view.contains("play_instance")||!view.at("pose_bindings").is_object())
            throw Error("INVALID_ARGUMENT","Pose bindings require an asset and play_instance");
        auto session=play::read_session(root,view.at("play_instance").get<std::string>());
        if(session.at("world_id")!=view.at("world_id")||session.at("tick")!=view.at("tick"))
            throw Error("REVISION_CONFLICT","Animation and render snapshots differ");
        auto& asset=state.at("asset");
        auto& actors=session.at("animation").at("actors");
        for(auto& [entity,binding]:view.at("pose_bindings").items()) {
            auto& actor=actors.at(binding.get<std::string>());
            auto& node=asset.at("nodes").at(entity);
            auto& meshes=asset.at("meshes");
            auto mesh=meshes.at(node.at("mesh").get<std::string>());
            auto& vertices=actor.at("pose").at("vertices");
            auto& prior=actor.at("previous_pose").at("vertices");
            if(vertices.empty()||vertices.size()!=mesh.at("positions").size()||prior.size()!=vertices.size())
                throw Error("REVISION_CONFLICT","Pose and mesh vertex counts differ",{{"entity_id",entity}});
            mesh["positions"]=vertices;
            mesh.erase("normals"); // 以變形後的三角形重算法線。
            auto variant="m16-"+sha256(J::array({entity,mesh}).dump());
            meshes[variant]=std::move(mesh);
            node["mesh"]=variant;
            view["pose_history"][entity]={{"previous",sha256(prior.dump())},{"current",sha256(vertices.dump())},
                                           {"changed",vertices!=prior}};
        }
#else
        throw Error("CAPABILITY_UNAVAILABLE","Pose bindings require assets, play and animation");
#endif
    }
    auto s=render::make_scene(state,view,p.at("width"),p.at("height"),"unlit");
    auto& c=s.camera;
    view["asset_digest"]=s.asset_digest;
    view["camera_digest"]=sha256(c.dump());
    J camera={{"position",c.at("origin_m")},{"up",c.at("up")},{"projection",c.at("projection")},
              {"near_m",c.at("near_m")},{"far_m",c.at("far_m")}};
    if(c.contains("height_m")) camera["height_m"]=c.at("height_m");
    else camera["fov_y_deg"]=c.at("fov_y_rad").get<double>()*180/std::numbers::pi;
    for(int i=0;i<3;i++) camera["target"].push_back(c.at("origin_m")[i].get<double>()+c.at("forward")[i].get<double>());
    J scene={{"camera",camera},{"triangles",J::array()},{"textures",J::array()},{"missing_cells",J::array()},
             {"lights",J::array({J{{"id","sun"},{"kind","directional"},{"unit","lx"},{"intensity",100.},{"direction",J::array()}}})}};
    for(int i=0;i<3;i++) scene["lights"][0]["direction"].push_back(-s.constants.light[i]);
#ifdef B3D_HAS_WORLD
    if(view.contains("world_revision")) {
        auto manifest=world::manifest(root,view.at("world_id"),view.at("world_revision"));
        scene["missing_cells"]=manifest.value("missing_cells",J::array());
        for(auto& [cell,_]:manifest.at("cells").items()) {
            try { (void)world::read_cell(root,manifest,cell); }
            catch(const Error&) { scene["missing_cells"].push_back(cell); }
        }
    }
#else
    if(view.contains("world_revision")) throw Error("CAPABILITY_UNAVAILABLE","Build with world for cell validation");
#endif
    size_t stride=4ull*s.texture_size*s.texture_size;
    for(size_t i=0;i<s.texture_count;i++) {
        if((i+1)*stride>s.rgba.size()) throw Error("INVALID_ARGUMENT","Short scene texture");
        auto begin=s.rgba.begin()+i*stride;
        scene["textures"].push_back({{"size",s.texture_size},{"color_space","srgb"},
            {"rgba",std::vector<uint8_t>(begin,begin+stride)}});
    }
    auto materials=p.value("materials",J::object());
    for(auto& d:s.draws) for(size_t n=0;n<d.instance_count;n++) {
        auto& obj=s.instances.at(d.first_instance+n);
        auto& mapping=s.mapping.at(obj.id-1);
        std::string id=mapping.at("entity_id"), key=mapping.value("draw_key",id);
        J material={{"base_color",{obj.color[0],obj.color[1],obj.color[2]}},{"texture",obj.texture}};
        if(materials.contains(id)) material.update(materials.at(id));
        if(materials.contains(key)) material.update(materials.at(key));
        for(size_t i=0;i<d.index_count;i+=3) {
            J triangle={{"entity_id",id},{"geometry_instance_id",key},
                        {"primitive_id",scene["triangles"].size()},{"material",material}};
            for(int k=0;k<3;k++) {
                auto& v=s.vertices.at(s.indices.at(d.first_index+i+k));
                for(int r=0;r<3;r++) {
                    auto m=obj.model+4*r;
                    double x=c.at("origin_m")[r].get<double>()+m[3];
                    for(int j=0;j<3;j++) x+=double(m[j])*v.position[j];
                    triangle[std::string(1,char('a'+k))].push_back(x);
                }
                triangle["uv"].push_back({v.uv[0],v.uv[1]});
            }
            scene["triangles"].push_back(std::move(triangle));
        }
    }
    return scene;
#else
    throw Error("CAPABILITY_UNAVAILABLE","Committed views require the renderer or Linux CPU lighting");
#endif
}
}
