#include "image.hpp"
#ifdef _WIN32
#include "cluster.hpp"
#endif
#include <cfloat>
#include <chrono>
#include <set>
#ifdef B3D_HAS_ASSETS
#include "assets/loader.hpp"
#endif
#ifdef B3D_HAS_PLAY
#include "play/session.hpp"
#endif

namespace b3d::lighting {
namespace {
using Clock=std::chrono::steady_clock;
struct Stages {
    Clock::time_point start=Clock::now();
    J log=J::array();
    void done(const char* stage,const char* reads,const char* writes){
        auto now=Clock::now();
        log.push_back({{"stage",stage},{"reads",reads},{"writes",writes},
                       {"ms",std::chrono::duration<double,std::milli>(now-start).count()}});
        start=now;
    }
};
void check_cancel(const Path& root,const J& q){
    if(cancellation_requested(root,q))throw Error("CANCELLED","Lighting cancelled before publication");
}
J read_json(const Path& path){return J::parse(read_file(path));}
render::Scene scene_for(const Path& root,const J& options,J view,int w,int h,J& state){
    state=render::pinned(root,view);
    view["include_casters"]=true;
    if(options.contains("manifest_digest")){
#ifdef B3D_HAS_ASSETS
        state["asset"]=assets::load(root,options.at("manifest_digest").get<std::string>());
        state["allow_degraded"]=options.value("allow_degraded",false);
#else
        throw Error("CAPABILITY_UNAVAILABLE","Enable assets module for custom scenes");
#endif
    }
    auto scene=render::make_scene(state,view,w,h,"unlit");
    // 在視圖副本套用已版本化的遮擋實驗，保留原始世界與其他視圖。
    auto offsets=options.value("offsets_m",J::object());
    for(auto& [key,value]:offsets.items()){
        auto delta=value.get<V>();
        bool found=false;
        for(auto& obj:scene.instances)if(scene.mapping.at(obj.id-1).at("draw_key")==key){
            for(int i=0;i<3;++i){
                if(std::abs(delta[i])>1e6)throw Error("INVALID_ARGUMENT","Offset exceeds local range");
                obj.model[4*i+3]+=float(delta[i]);
            }
            found=true;
        }
        if(!found)throw Error("NOT_FOUND","Unknown offset draw key",{{"draw_key",key}});
    }
    return scene;
}
void play_lights(const Path& root,const J& view,const J& options,J& lights){
    if(!options.contains("play_instance"))return;
#ifdef B3D_HAS_PLAY
    auto session=play::read_session(root,options.at("play_instance").get<std::string>());
    if(session.at("world_id")!=view.at("world_id")||session.at("tick")!=view.at("tick"))
        throw Error("REVISION_CONFLICT","Play and scene snapshots must match");
    double angle=session.at("tick").get<double>()*options.value("spin_rad_per_tick",.02);
    for(auto& light:lights)if(light.at("id")=="beacon"){
        if(!session.at("beacon").get<bool>())light["intensity"]=0.;
        light["direction"]={std::cos(angle),std::sin(angle),-.4};
    }
#else
    (void)root;(void)view;(void)lights;
    throw Error("CAPABILITY_UNAVAILABLE","Enable play module to follow beacon");
#endif
}
struct History {
    Path path;
    J data;
};
J draw(const Path& root,const Path& temp,const std::string& prefix,const J& q,const J& view,
       int w,int h,bool bake_only,History& next){
    Stages stages;
    const auto& p=q.at("parameters");
    J opt=p.value("lighting",J::object()),lights=light_set(p),state;
    double bloom=opt.value("bloom",0.);
    if(bloom<0||bloom>100)throw Error("INVALID_ARGUMENT","Invalid bloom intensity");
    opt["bloom_bytes"]=bloom>0?16ll*w*h:0;
    opt["batch_bytes"]=16ll*w*h;
    play_lights(root,view,opt,lights);
    auto scene=scene_for(root,opt,view,w,h,state);
    stages.done("snapshot","world, camera","triangles, light list");
    Pipeline pipe(root,scene,lights,opt);
    const auto& report=pipe.atlas->report();
    if(report.at("bloom_actual")==0)bloom=0;
    stages.done("visibility","triangles, mask","BVH, shadow atlas R32F");
    J dependencies={{"atlas",report.at("cache_key")},{"scene",scene.asset_digest},{"lights",lights},
                    {"sampler","cosine8.v1"},{"seed",opt.value("seed",0u)},{"model",optics_version},
                    {"size",{w,h}},{"material",opt.value("candidate","")}};
    std::string key=sha256(dependencies.dump()),bake_status="disabled";
    if(opt.contains("bake_id")){
        auto task=task_directory(root,opt.at("bake_id").get<std::string>());
        auto data=read_json(task/"manifest.json");
        if(!data.value("bake",false))throw Error("INVALID_ARGUMENT","Not a lighting bake");
        if(data.at("items").at(0).at("dependency_digest")==key){
            pipe.baked=read_json(task/"0"/"atlas.json").get<std::map<size_t,V>>();
            bake_status="applied";
        }else bake_status="invalidated";
    }
    pipe.bake=bake_only;
    J item={{"view",view},{"camera",scene.camera},{"mapping",scene.mapping},{"asset_digest",scene.asset_digest},
            {"snapshot_digest",state.at("snapshot_digest")},{"lights",lights},{"settings",opt},{"shadow",report},
            {"dependencies",dependencies},{"dependency_digest",key},{"bake_status",bake_status},{"status","succeeded"},
            {"width",w},{"height",h},{"manifest_path",prefix+"manifest.json"},{"origin","top_left"},{"byte_order","little"}};
    std::vector<Paint> frame;
    std::vector<double> values;
    frame.reserve(size_t(w)*h);values.reserve(size_t(w)*h);
    double peak=0;
#ifdef _WIN32
    if(!bake_only&&p.value("backend","auto")=="d3d12"){
        check_cancel(root,q);
        Clustered gpu(pipe,lights,p.value("adapter_id",""),p.value("debug",false));
        stages.done("cluster_setup","DXIL, lights, energy LUT","D3D12 pipeline");
        item["cluster"]=gpu.render_frame(w,h,frame,[&]{check_cancel(root,q);});
    }else
#endif
    for(int y=0;y<h;++y){
        if(y%8==0)check_cancel(root,q);
        for(int x=0;x<w;++x){
            frame.push_back(pipe.sample((x+.5)/w,(y+.5)/h));
        }
    }
    for(size_t k=0;k<frame.size();++k){
        for(double c:frame[k].value){
            if(std::isnan(c)&&item.contains("cluster"))throw Error("INVALID_ARGUMENT","Undefined GPU light distance or arithmetic",{{"pixel",{k%w,k/w}}});
            if(!(c>=0&&c<=FLT_MAX))throw Error("EXECUTION_FAILED","Invalid HDR pixel",{{"pixel",{k%w,k/w}}});
            peak=std::max(c,peak);
        }
        values.push_back(luminance(frame[k].value));
    }
    stages.done("shade","depth, lights, materials, shadows, indirect","linear RGB64F");
    std::filesystem::create_directories(temp);
    atomic_write(temp/"atlas.json",J(pipe.baked).dump());
    if(bake_only){
        item["texels"]=pipe.baked.size();item["bake_status"]="created";
    }else{
        Exposure exposure(opt);
        J scope=J::array({view.at("world_id"),view.at("instance_id"),view.at("camera_id"),opt.value("history_id","")});
        next.path=root/"lighting"/"history"/sha256(scope.dump());
        std::optional<double> previous;
        std::string ids;
        Motion motion(pipe,w,h);
        if(!opt.value("cut",false)&&file_exists(next.path)){
            auto old=read_json(next.path);
            if(old.at("tick")<=view.at("tick")){
                previous=old.at("ev").get<double>();
                if(old.at("geometry")==scene.asset_digest&&old.at("camera")==scene.camera&&old.contains("transforms")&&
                   old.at("size")==J::array({w,h})){
                    auto path=task_directory(root,old.at("task").get<std::string>())/old.at("slot").get<std::string>()/"ids.bin";
                    if(file_exists(path))motion.restore(old.at("transforms"),read_file(path));
                }
            }
        }
        double ev=exposure.adapt(std::move(values),previous);
        item["exposure"]=exposure.settings();item["ev"]=ev;
        item["scene_linear_scale"]=std::max(1.,peak/65000.);
        item["nonfinite_pixels"]=J::array();item["saturated_pixels"]=J::array();
        stages.done("exposure","Y histogram","EV");
        item["planes"]=write_images(temp,prefix,p.at("planes"),w,h,frame,ev,bloom,item.at("scene_linear_scale"),motion,ids,item.contains("cluster"));
        atomic_write(temp/"ids.bin",ids);
        next.data={{"ev",ev},{"tick",view.at("tick")},{"task",q.at("request_id")},{"slot",temp.filename().string()},
                   {"geometry",scene.asset_digest},{"camera",scene.camera},{"transforms",motion.save()},{"size",{w,h}}};
        stages.done("display","linear RGB64F, EV","HDR planes, sRGB");
    }
    item["stages"]=stages.log;
    atomic_write(temp/"manifest.json",item.dump());
    return item;
}
}
J capture_lit(const Path& root,const J& q,bool bake_only){
    auto& p=q.at("parameters");
    std::string id=q.at("request_id"),hash=sha256(id);
    Path dest=task_directory(root,id);
    FileLock lock(root/"lighting"/"publish.lock");
    auto digest=sha256(q.dump());
    if(file_exists(dest/"manifest.json")){
        J prior=read_json(dest/"manifest.json");
        if(prior.at("request_digest")!=digest)throw Error("REVISION_CONFLICT","Task already committed");
        return prior;
    }
    J views=bake_only?J::array({p.at("view")}):p.at("views");
    int w=p.value("width",256),h=p.value("height",144);
    if(!views.is_array()||views.empty()||views.size()>64||w<=0||h<=0||w>8192||h>8192||1ll*w*h>8388608)
        throw Error("INVALID_ARGUMENT","Invalid lighting dimensions or view count");
    if(uint64_t(w)*h*160>p.value("budget_bytes",UINT64_MAX))
        throw Error("RESOURCE_EXHAUSTED","Insufficient CPU image memory");
    J result={{"task_id",id},{"bake",bake_only},{"items",J::array()},{"request_digest",digest},
              {"metrics",{{"backend",!bake_only&&p.value("backend","auto")=="d3d12"?"d3d12_clustered":"cpu_reference"},
                          {"shading","lit"},{"profile",p.value("profile","G1")}}}};
    Path temp=dest.parent_path()/(".tmp-"+uuid());
    std::vector<History> pending(views.size());
    if(!std::filesystem::create_directories(temp))throw Error("EXECUTION_FAILED","Lighting staging failed");
    try{
        for(size_t i=0;i<views.size();++i){
            const auto& view=views[i];
            if(!bake_only&&std::find(q.at("targets").begin(),q.at("targets").end(),view.at("world_id"))==q.at("targets").end())
                throw Error("INVALID_ARGUMENT","World missing from targets");
            auto slot=std::to_string(i);
            try{
                auto item=draw(root,temp/slot,"lighting/tasks/"+hash+"/"+slot+"/",q,view,w,h,bake_only,pending[i]);
                item["index"]=i;
                result["items"].push_back(std::move(item));
            }catch(const Error& e){
                auto d=e.details;d["view"]=view;d["index"]=i;
                throw Error(e.code,e.what(),d);
            }
        }
        atomic_write(temp/"manifest.json",result.dump());
        check_cancel(root,q);
        std::filesystem::rename(temp,dest);
    }catch(...){
        std::error_code ec;std::filesystem::remove_all(temp,ec);throw;
    }
    for(auto& update:pending)if(!update.path.empty())atomic_write(update.path,update.data.dump());
    return result;
}
J inspect_lit(const Path& root,const J& q){
    auto& p=q.at("parameters");
    auto dir=task_directory(root,p.at("task_id").get<std::string>());
    auto result=read_json(dir/"manifest.json");
    if(!p.contains("pixel"))return result;
    size_t index=p.value("view_index",size_t(0));
    auto& item=result.at("items").at(index);
    int w=item.at("width"),h=item.at("height");
    auto xy=p.at("pixel").get<std::array<int,2>>();
    int x=xy[0],y=xy[1];
    if(x<0||y<0||x>=w||y>=h||result.at("bake")==true)throw Error("INVALID_ARGUMENT","Invalid capture pixel");
    J state,view=item.at("view"),opt=item.at("settings");
    view["snapshot_digest"]=item.at("snapshot_digest");
    auto scene=scene_for(root,opt,view,w,h,state);
    Pipeline pipe(root,scene,item.at("lights"),opt);
    auto slot=dir/std::to_string(index);
    pipe.baked=read_json(slot/"atlas.json").get<std::map<size_t,V>>();
    J layers=J::array();
    auto a=pipe.sample((x+.5)/w,(y+.5)/h,&layers);
    std::string bytes=read_file(slot/"display.rgb");
    size_t k=3*(size_t(y)*w+x);
    J display=J::array();
    for(int c=0;c<3;++c)display.push_back(uint8_t(bytes.at(k+c)));
    J info={{"task_id",p.at("task_id")},{"view",view},{"pixel",xy},{"layers",layers},{"sky",a.sky},{"scene_linear",a.value},
            {"depth_m",a.depth},{"instance_id",a.id},{"exposure_ev",item.at("ev")},{"display_srgb8",display}};
    if(item.contains("cluster")){
        info["layers_backend"]="cpu_reference";
        info["reference_scene_linear"]=a.value;
        auto raw=read_file(slot/"scene_linear_f32.bin",SIZE_MAX);
        if(raw.size()!=size_t(w)*h*16)throw Error("EXECUTION_FAILED","Invalid GPU HDR readback");
        std::array<float,3> rgb;
        std::memcpy(rgb.data(),raw.data()+16*(size_t(y)*w+x),sizeof(rgb));
        info["scene_linear"]=rgb;
    }
    return info;
}
}
