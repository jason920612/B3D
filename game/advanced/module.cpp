#include "module.hpp"
#include "snapshot.hpp"
#include "reference.hpp"
#include "temporal.hpp"
#include "pages.hpp"
#include "rebase.hpp"
#if defined(B3D_HAS_LIGHTING) && defined(B3D_RENDER)
#include "lighting/module.hpp"
#endif
#include <chrono>
#include <set>
namespace b3d::advanced {
bool handles(std::string_view op) {
    return op=="game.render.stream"||op=="game.render.reference"||op=="game.render.compare"||
        op=="game.render.pages"||op=="game.render.trace";
}
namespace {
J process_view(const Path& root,const J& q,J view,bool pages,bool offline) {
    const auto& p=q.at("parameters");
    auto w=p.at("width").get<int64_t>(),h=p.at("height").get<int64_t>();
    if(w<=0||h<=0||w>16384||h>16384||w*h>16777216) throw Error("INVALID_ARGUMENT","Invalid dimensions");
    J mask=p.value("mask",J::array());
    if(!mask.empty()&&(!mask.is_array()||mask.size()!=size_t(w*h))) throw Error("INVALID_ARGUMENT","Invalid region mask");
    J path=p.value("camera_path",J::array({J::object()}));
    if(!path.is_array()||path.empty()||(offline&&path.size()!=1)) throw Error("INVALID_ARGUMENT","Invalid camera path");
    J origins=J::array();
    if(p.contains("rebase")||view.contains("rebase")) {
        if(offline||pages||p.contains("rebase")!=p.contains("scene"))
            throw Error("INVALID_ARGUMENT","Supply rebase per stream view or alongside an inline scene");
        origins=rebase_path(p.contains("scene")?p.at("rebase"):view.at("rebase"),path.size());
        view.erase("rebase");
    }
    J source=p.contains("scene")?p.at("scene"):snapshot(root,view,p);
    if(p.contains("lighting")) source["lights"]=p.at("lighting").at("lights");
    const auto original_camera=source.at("camera");
    J frames=J::array(),cache=J::object();
    Temporal temporal;
    J params=p;
    for(auto key:{"scene","views","camera_path","materials","lighting","rebase","render_origin"}) params.erase(key);
    uint64_t device=p.value("dev_generation",1ull);
    for(auto& step:path) {
        if(cancellation_requested(root,q)) throw Error("CANCELLED","Frame interrupted");
        auto start=std::chrono::steady_clock::now();
        if(!step.is_object()) throw Error("INVALID_ARGUMENT","Invalid camera sample");
        if(step.contains("scene")) {
            if(!p.contains("scene")) throw Error("INVALID_ARGUMENT","Cannot replace committed geometry");
            source=step.at("scene");
        }
        J current=params;
        current["frame_index"]=frames.size();
        for(auto& [key,v]:step.items()) {
            if(key=="scene") continue;
            if(key=="temporal"||key=="budgets"||key=="cut"||key=="page_generation"||key=="dev_generation")
                current[key]=v;
            else if(key=="lights") source[key]=v;
            else source["camera"][key]=v;
        }
        uint64_t generation=current.value("dev_generation",device);
        if(generation!=device) {
            temporal=Temporal{};
            cache=J::object();
            device=generation;
        }
        current["dev_generation"]=device;
        J metadata={{"view",view},{"width",w},{"height",h},{"camera",source.at("camera")},
                    {"mask",mask},{"lights",source.value("lights",J::array())},{"source",sha256(source.dump())},{"scale","scene_linear_rgb"}};
        J frame,summary;
        if(offline) frame=reference(root,q,source,current,metadata);
        else {
            auto active=source;
            auto diagnostics=page_frame(active,current,cache);
            if(pages) { frames.push_back(std::move(diagnostics)); continue; }
            current["paging"]=diagnostics;
            if(!current.contains("page_generation")) current["page_generation"]=diagnostics.value("generation",0ull);
            if(!origins.empty()) {
                auto& origin=origins.at(frames.size());
                rebase_frame(active,current,origin);
                metadata["render_origin"]=origin;
                metadata["render_camera"]=active.at("camera");
                summary["render_origin"]=origin;
            }
            frame=temporal.update(active,current);
            if(!origins.empty()) summary["history_reset"]=frame.at("history_reset");
            if(diagnostics.at("level")==5) {
                diagnostics["actual_profile"]="direct_only";
#if defined(B3D_HAS_LIGHTING) && defined(B3D_RENDER)
                if(origins.empty()&&!p.contains("scene")&&!p.contains("materials")&&!view.contains("pose_bindings")&&
                   source.at("camera")==original_camera&&source.at("missing_cells").empty()) {
                    auto settings=p.value("lighting",J::object());
                    settings["lights"]=source.at("lights");
                    if(p.contains("manifest_digest")) settings["manifest_digest"]=p.at("manifest_digest");
                    settings["history_id"]="advanced."+sha256(view.dump());
                    J capture={{"request_id",uuid()},{"operation","game.render.capture"},
                               {"targets",J::array({view.at("world_id")})},
                               {"parameters",{{"views",J::array({view})},{"width",w},{"height",h},
                                 {"planes",{"scene_linear_f32"}},{"lighting",settings}}}};
                    auto result=lighting::operation(root,capture);
                    auto manifest=result.at("items").at(0).at("manifest_path").get<std::string>();
                    frame["rgb"]=lighting_image(root,Path(manifest),metadata).at("rgb");
                    frame["mode"]="m11";
                    diagnostics["actual_profile"]="m11";
                    diagnostics["manifest_path"]=manifest;
                }
#endif
            }
            summary["paging"]=std::move(diagnostics);
        }
        frame["metadata"]=std::move(metadata);
        frame["kind"]=offline?"reference":"stream";
        summary["status"]=frame.at("status");
        if(offline) summary["convergence"]=frame.at("convergence");
        summary["artifact"]=artifact_name(save_image(root,frame));
        summary["elapsed_ms"]=std::chrono::duration<double,std::milli>(std::chrono::steady_clock::now()-start).count();
        frames.push_back(std::move(summary));
    }
    return {{"view",view},{"frames",std::move(frames)},{"backend","cpu_bvh"},{"status","completed"}};
}
}
J operation(const Path& root,const J& q) {
    auto op=q.at("operation").get<std::string>();
    auto& p=q.at("parameters");
    if(op=="game.render.compare") return compare(root,p);
    if(op=="game.render.trace") {
        auto& scene=p.at("scene");
        return scene.contains("dxr")?hardware_query(scene,p):trace_query(scene,p);
    }
    if(p.contains("views")==p.contains("scene")) throw Error("INVALID_ARGUMENT","Supply views or an inline scene");
    if(op=="game.render.pages") return process_view(root,q,J::object(),true,false);
    auto views=p.value("views",J::array({J::object()}));
    if(!views.is_array()||views.empty()) throw Error("INVALID_ARGUMENT","Expected one or more views");
    J items=J::array();
    for(auto& view:views) {
        try {
            if(q.contains("targets")&&view.contains("world_id")&&
               std::find(q.at("targets").begin(),q.at("targets").end(),view.at("world_id"))==q.at("targets").end())
                throw Error("INVALID_ARGUMENT","View world absent from targets");
            items.push_back(process_view(root,q,view,false,op=="game.render.reference"));
        }
        catch(const Error& e) {
            if(views.size()==1||e.code=="CANCELLED") throw;
            items.push_back({{"view",view},{"status","failed"},{"error",{{"code",e.code},{"message",e.what()},{"details",e.details}}}});
        } catch(const J::exception&) {
            if(views.size()==1) throw;
            items.push_back({{"view",view},{"status","failed"},{"error",{{"code","INVALID_ARGUMENT"}}}});
        }
    }
    return {{"items",std::move(items)}};
}
}
