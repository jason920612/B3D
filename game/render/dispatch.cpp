#include "api.hpp"
#include "graph7.hpp"
#include "shader.hpp"
#if defined(B3D_HAS_PLAY) && defined(B3D_HAS_ASSETS)
#include "play/module.hpp"
#include "play/island.hpp"
#include "assets/loader.hpp"
#endif
#ifdef B3D_HAS_LIGHTING
#include "lighting/module.hpp"
#endif
#include <set>
namespace b3d::render {
J pinned(const Path& root,const J& view) {
    for(auto k:{"world_id","instance_id","camera_id"})
        if(!view.contains(k)||!view.at(k).is_string()||view.at(k)=="")
            throw Error("INVALID_ARGUMENT","Missing view field",{{"field",k}});
    auto instance=view.at("instance_id").get<std::string>();
    if(view.contains("tick") && (!view.at("tick").is_number_integer()||view.at("tick")<0))
        throw Error("INVALID_ARGUMENT","Invalid view tick");
    J state;
    std::string digest;
#if defined(B3D_HAS_PLAY) && defined(B3D_HAS_ASSETS)
    if(instance.starts_with("play-")) {
        state=play::read_session(root,instance);
        if(view.contains("tick")&&view.at("tick")!=state.at("tick"))
            throw Error("NOT_FOUND","Play session only retains its committed tick",{{"tick",state.at("tick")}});
        digest=sha256(state.dump());
        auto manifest=state.at("manifest_digest").get<std::string>();
        auto scene=play::island_scene(state);
        if(manifest!="builtin") {
            auto imported=assets::load(root,manifest);
            if(imported.at("world_id")!=state.at("world_id"))
                throw Error("REVISION_CONFLICT","Compiled asset belongs to a different world");
            play::merge_island_asset(scene,state,imported);
        }
        state["asset"]=std::move(scene);
        state["revision"]=manifest;
        state["generation"]=state.value("generation",1u);
        state["module_lock"]={{"module_id","play"},{"manifest_digest",manifest}};
    } else
#endif
    {
        state=view.contains("tick") ? history(root,instance,view.at("tick").get<Tick>()) : load(root,instance);
        digest=state_digest(state);
    }
    if(state.at("world_id")!=view.at("world_id")) throw Error("REVISION_CONFLICT","Instance does not belong to world");
    if(view.contains("snapshot_digest")&&view.at("snapshot_digest")!=digest)
        throw Error("REVISION_CONFLICT","Snapshot changed",{{"actual",digest}});
    state["snapshot_digest"]=digest;
    return state;
}

#ifndef B3D_CPU_LIT
J probe(const J& p) {
    auto backend=p.value("backend","auto"), adapter=p.value("adapter_id","");
    if(backend!="auto"&&backend!="vulkan"&&backend!="d3d12")
        throw Error("INVALID_ARGUMENT","Unknown GPU backend");
    J out={{"adapters",J::array()},{"available",false},{"backend",nullptr},{"adapter_id",nullptr}};
    for(std::string name:{"vulkan","d3d12"}) {
        if(backend!="auto"&&backend!=name)continue;
        try {
            auto devices=name=="vulkan"?probe_vulkan():probe_d3d12();
            for(auto& d:devices){
                d["backend"]=name;
                if(!adapter.empty()&&d.value("adapter_id","")!=adapter) continue;
                if(d.value("available",false)&&out.at("available")==false){
                    out["available"]=true;
                    out["backend"]=name;
                    out["adapter_id"]=d.at("adapter_id");
                }
                out["adapters"].push_back(d);
            }
        }catch(const std::exception& e){
            out["adapters"].push_back({{"backend",name},{"available",false},{"reason",e.what()}});
        }
    }
    return out;
}

GPU open_device(const std::string& backend,const Config& config) {
    if(backend=="auto"){
        auto options=probe({{"adapter_id",config.adapter_id}});
        if(options.at("available")==false)throw Error("CAPABILITY_UNAVAILABLE","No compatible GPU",options);
        Config chosen=config;
        chosen.adapter_id=options.at("adapter_id").get<std::string>();
        return open_device(options.at("backend").get<std::string>(),chosen);
    }
    if(backend!="vulkan"&&backend!="d3d12")throw Error("INVALID_ARGUMENT","Unknown GPU backend");
    return guard_device(backend=="vulkan"?make_vulkan(config):make_d3d12(config),config);
}

J operation(const Path& root,const J& q) {
    const auto& op=q.at("operation");
    const auto& p=q.at("parameters");
#ifdef B3D_HAS_LIGHTING
    if((op=="game.render.capture"&&p.value("shading","")=="lit")||
       (op=="game.render.inspect"&&lighting::is_capture(root,p)))
        return lighting::operation(root,q);
#endif
    if(op=="game.render.probe")return probe(p);
    if(op=="game.render.capture")return capture(root,q);
    if(op=="game.shader.build")return shader_build(root,q);
    if(op=="game.render.inspect"){
        if(p.contains("task_id")==p.contains("window_id"))
            throw Error("INVALID_ARGUMENT","Specify task_id or window_id");
        if(p.contains("task_id"))return inspect_capture(root,q);
    }
    if(op=="game.render.inspect"||op=="game.render.window")return window_op(root,q);
    throw Error("INVALID_ARGUMENT","Unknown render operation");
}
#endif
}
