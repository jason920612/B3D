#include "module.hpp"
#include "pipeline.hpp"
#include "material.hpp"
#include "shadow.hpp"
#include "src/platform.hpp"
#include <algorithm>
#include <cmath>
#include <set>
#include <map>

namespace b3d::lighting {
Exposure::Exposure(const J& p):manual(p.value("exposure_ev",0.)),dt(p.value("dt",1./60)),
    rise(p.value("tau_up",.5)),fall(p.value("tau_down",.25)),lo(p.value("min_ev",-20.)),
    hi(p.value("max_ev",20.)),automatic(p.value("auto_exposure",false)){
    if(!(dt>0&&rise>0&&fall>0&&lo<=hi&&lo>=-64&&hi<=64&&std::abs(manual)<=64))
        throw Error("INVALID_ARGUMENT","Invalid exposure bounds or time constants");
}
J Exposure::settings() const {
    return {{"auto_exposure",automatic},{"exposure_ev",manual},{"dt",dt},{"tau_up",rise},
            {"tau_down",fall},{"min_ev",lo},{"max_ev",hi},{"trim",.02}};
}
double Exposure::adapt(std::vector<double> samples,std::optional<double> previous) const {
    if(!automatic)return manual;
    // 保留原始 log2 值作稀疏直方圖的桶鍵，邊界桶按比例保留。
    std::map<double,size_t> histogram;
    size_t n=0;
    for(double y:samples)if(y>0){++histogram[std::log2(y)];++n;}
    if(!n)return previous.value_or(manual);
    double sum=0,offset=0;
    for(auto [x,count]:histogram){
        sum+=x*std::max(0.,std::min(.98*n,offset+count)-std::max(.02*n,offset));
        offset+=count;
    }
    double target=std::clamp(std::log2(.18)-sum/(.96*n),lo,hi);
    if(!previous)return target;
    return *previous+(target-*previous)*(-std::expm1(-dt/(target>*previous?rise:fall)));
}
static J exposure_test(){
    Exposure a({{"auto_exposure",true}}),manual({{"exposure_ev",1.}});
    double x=0,y=0;
    J curve=J::array();
    for(int i=1;i<=90;++i){
        x=a.adapt({.18/16},x);
        y=a.adapt({.18*16},y);
        curve.push_back({{"t",i*a.dt},{"dark_ev",x},{"bright_ev",y}});
    }
    double gain=std::exp2(manual.adapt({.18},{}));
    double accuracy=std::min(x,-curve[44]["bright_ev"].get<double>())/4;
    return {{"curve",curve},{"gain",gain},{"settled_fraction",accuracy},{"settings",a.settings()},
            {"passed",accuracy>=.94&&std::abs(gain-2)<=.01&&a.adapt({0},x)==x&&a.adapt({0},{})==0}};
}
J light_set(const J& p){
    auto options=p.value("lighting",J::object()),env=p.value("environment",J::object());
    RGB sun=env.value("sun_direction",RGB{-.4,-.6,.9});
    for(double& x:sun)x=-x;
    J lights=options.value("lights",J::array({
        {{"id","sun"},{"kind","directional"},{"direction",sun},{"unit","lx"},{"intensity",env.value("illuminance_lux",5.)}},
        {{"id","sky"},{"kind","sky"},{"color",{.56,.75,1.}},{"unit","cd/m2"},{"intensity",.15}}
    }));
    if(!lights.is_array()||lights.size()>4096)throw Error("INVALID_ARGUMENT","Invalid lights array");
    std::set<std::string> ids;
    for(auto& l:lights){
        auto id=l.at("id").get<std::string>(),kind=l.at("kind").get<std::string>();
        if(id.empty()||!ids.insert(id).second)throw Error("INVALID_ARGUMENT","Duplicate or empty light id");
        if(!l.contains("color"))l["color"]={1.,1.,1.};
        if(!l.contains("unit"))throw Error("INVALID_ARGUMENT","Photometric unit required",{{"id",id}});
        photometry(l.at("color").get<RGB>(),l.at("intensity").get<double>(),kind,l.at("unit").get<std::string>());
        if(kind!="sky"&&kind!="directional")l.at("position").get<RGB>();
        if(kind!="sky"&&kind!="point"){
            auto d=l.at("direction").get<RGB>();
            if(!(std::hypot(d[0],d[1],d[2])>0))throw Error("INVALID_ARGUMENT","Zero light direction");
        }
        if(kind=="spot")spot_factor(1,l.value("inner_deg",20.),l.value("outer_deg",45.));
        if((kind=="disk"&&l.value("radius_m",1.)<=0)||
           (kind=="rectangle"&&(l.value("width_m",1.)<=0||l.value("height_m",1.)<=0)))
            throw Error("INVALID_ARGUMENT","Invalid area light dimensions");
    }
    std::sort(lights.begin(),lights.end(),[](const J& a,const J& b){return a.at("id")<b.at("id");});
    return lights;
}
bool handles(std::string_view op){
#ifdef B3D_CPU_LIT
    if(op=="game.render.capture"||op=="game.render.inspect")return true;
#endif
    return op=="game.material.compile"||op=="game.lighting.validate";
}
bool is_capture(const Path& root,const J& p){
    return p.contains("task_id")&&file_exists(task_directory(root,p.at("task_id").get<std::string>())/"manifest.json");
}
J operation(const Path& root,const J& q){
    const auto& p=q.at("parameters");
    const auto& op=q.at("operation");
    if(op=="game.material.compile")return compile_materials(root,p);
#ifdef B3D_CPU_LIT
    if(op=="game.render.capture"){
        auto backend=p.value("backend","auto");
        if(p.value("shading","")!="lit"||(backend!="auto"&&backend!="cpu_reference"))
            throw Error("CAPABILITY_UNAVAILABLE","This build supports only lit CPU captures");
    }
    if(op=="game.render.inspect"&&!is_capture(root,p))
        throw Error("NOT_FOUND","Lit capture task not found");
#endif
#if defined(B3D_RENDER) || defined(B3D_CPU_LIT)
    if(op=="game.render.capture")return capture_lit(root,q,false);
    if(op=="game.render.inspect")return inspect_lit(root,q);
#endif
    if(op!="game.lighting.validate")throw Error("INVALID_ARGUMENT","Unknown lighting operation");
    J fixtures=p.value("fixtures",J::array({"photometry","furnace","shadow","exposure"}));
    const auto backend=p.value("optics_backend","cpu");
    const auto adapter=p.value("adapter_id","");
    const bool debug=p.value("debug",false),gpu=backend=="d3d12";
    if(!gpu && (backend!="cpu" || !adapter.empty() || debug))
        throw Error("INVALID_ARGUMENT","Select d3d12 for GPU optics calibration");
    bool gpu_tested=false;
    J m=J::object(),lights=light_set(p);
    for(const auto& f:fixtures){
        if(cancellation_requested(root,q))throw Error("CANCELLED","Calibration cancelled");
        if(f=="photometry"||f=="furnace"){
            if(!m.contains("A01")){
                m.update(calibrate_optics());
                if(gpu){
#if defined(B3D_RENDER) && defined(_WIN32)
                    validate_gpu_optics(m,adapter,debug);
                    gpu_tested=true;
#else
                    throw Error("CAPABILITY_UNAVAILABLE","D3D12 optics requires the Windows rendering module");
#endif
                }
            }
        }else if(f=="shadow"){
            m.update(calibrate_shadows(gpu,adapter,debug));
            gpu_tested=gpu;
        }
        else if(f=="exposure")m["A04"]=exposure_test();
        else throw Error("INVALID_ARGUMENT","Unknown fixture",{{"fixture",f}});
    }
    if(gpu && !gpu_tested)throw Error("INVALID_ARGUMENT","Select photometry, furnace or shadow for GPU calibration");
    J result={{"candidate",sha256(p.dump()+std::string(optics_version))},{"lights",lights},
              {"profile",p.value("profile","G1")},{"measurements",std::move(m)},{"bake",nullptr}};
    if(p.value("bake",false)){
#if defined(B3D_RENDER) || defined(B3D_CPU_LIT)
        result["bake"]=capture_lit(root,q,true);
#else
        throw Error("CAPABILITY_UNAVAILABLE","Bake requires rendering module");
#endif
    }
    return result;
}
}
