#include "common.hpp"
#include <algorithm>
#include <array>
#include <chrono>
#include <cmath>
#include <numbers>

namespace b3d::effects {
namespace {
using V = std::array<double,3>;
using Clock = std::chrono::steady_clock;
constexpr Tick far_begin=45, far_end=75;

// 雨中碼頭的展示物都取同一個世界空間陣風。權威帆布有獨立的載荷紀錄。
J gust(Tick tick,bool rain) {
    const double t=double(tick)/60.;
    const double gain=rain?1.:.42;
    return V{gain*(.4+1.5*std::sin(t*5.)+.36*std::sin(t*12.)),
             gain*(2.8+.65*std::sin(t*3.)),gain*.24*std::cos(t*7.)};
}

J make_flag() {
    J flag={{"type","cloth"},{"system_id","keeper_flag"},{"cols",7},{"rows",5},
            {"width",.84},{"height",.56},{"anchors",{6,13,20,27,34}},
            {"areal_density",.30},{"substeps",4},{"iterations",3},
            {"stretch",550.},{"shear",140.},{"bend",3.},{"damping",2.6},{"wind_gain",3.2}};
    deform_init(flag);
    // 沿世界 -Y 排列布面，右邊五個錨點在 Y=32.47 的旗桿上。
    flag["origin"]={-12.32,32.89,1.73};
    for(auto& vertex:flag.at("vertices")) {
        const auto v=vertex.get<V>();
        vertex=V{-12.32+v[1],32.89-v[0],1.73+v[2]};
    }
    return flag;
}

J make_hair(Tick age) {
    J hair={{"type","hair"},{"system_id","keeper_hair"},{"head",{-12.51,32.,1.60}},
            {"head_radius",.252},{"length",.3},{"guides",32},{"segments",6},
            {"turns_deg",90.},{"turn_ticks",30},{"far_ticks",{far_begin,far_end}},
            {"shoulders",J::array({J{{"offset",{0.,-.22,-.30}},{"radius",.12}},
                                   J{{"offset",{0., .22,-.30}},{"radius",.12}}})}};
    J bindings=J::array();
    for(int i=0;i<32;++i) {
        const double a=(double(i)/31.-.5)*210.*std::numbers::pi/180.;
        bindings.push_back(V{.268*std::cos(a),.268*std::sin(a),.129});
    }
    hair["bindings"]=std::move(bindings);
    visual_init(hair);
    hair["age"]=age;
    hair["yaw_rad"]=age?std::numbers::pi/2:0.;
    if(age) {
        // 無展示層的舊存檔可在轉頭完畢後重建，根位置先對齊終點姿勢。
        for(auto& curve:hair.at("curves")) for(auto& p:curve.at("x")) {
            const auto x=p.get<V>();
            p=V{-12.51-(x[1]-32.),32.+(x[0]+12.51),x[2]};
        }
    }
    hair["root_error"]=hair["stretch"]=hair["tip_jump_m"]=0.;
    hair["fine"]=J::array();
    return hair;
}

double tip_gap(const J& a,const J& b) {
    double result=0.;
    for(size_t i=0;i<a.size();++i) {
        const auto x=a.at(i).at("x").back().get<V>();
        const auto y=b.at(i).at("x").back().get<V>();
        result=std::max(result,std::hypot(x[0]-y[0],x[1]-y[1],x[2]-y[2]));
    }
    return result;
}

void advance(J& state,Tick tick,bool rain,bool measure) {
    Frame f{tick,1./60,gust(tick,rain),0,J::array()};
    J& flag=state.at("flag");
    J& hair=state.at("hair");
    const auto start=Clock::now();
    deform_step(flag,J::array(),f);
    flag["sample_tick"]=tick;
    const auto split=Clock::now();
    // 切換幀從同一份上一幀資料另解「不切換」的曲線，避免把自然移動誤算為跳變。
    const bool change=tick==far_begin || tick==far_end;
    J control;
    if(change) {
        control=hair;
        control["far_ticks"]=tick==far_begin?J::array({0,0}):J::array({0,tick+1});
        visual_step(control,J::array(),f);
    }
    visual_step(hair,J::array(),f);
    // 綁定點只覆蓋後腦。去掉從末端繞過正臉連回另一耳的額外細絲。
    if(!hair.at("fine").empty()) hair.at("fine").erase(hair.at("fine").end()-1);
    hair["tip_jump_m"]=change?tip_gap(hair.at("curves"),control.at("curves")):0.;
    if(measure) {
        using Us=std::chrono::duration<double,std::micro>;
        state["duration_us"]={{"keeper_flag",Us(split-start).count()},
                              {"keeper_hair",Us(Clock::now()-split).count()}};
    } else state.erase("duration_us");
    state["tick"]=tick;
    state["wind"]=f.wind;
}
}

void dock_presentation(J& session) {
    if(!session.value("dock_showcase",false)||!session.value("dock_visuals",true)) {
        session.erase("dock_presentation");
        return;
    }
    const Tick tick=session.at("tick");
    const bool rain=session.value("weather","clear")=="rain";
    J& state=session["dock_presentation"];
    if(state.is_null()||state.at("tick")>tick) {
        // 讀取沒有裝飾資料的舊進度時，只暖機最近兩秒。若仍在轉頭附近，從起點開始。
        const Tick from=tick>150?tick-120:0;
        const J wind=gust(from,rain);
        state={{"tick",from},{"wind",wind},{"flag",make_flag()},{"hair",make_hair(from)}};
        for(auto key:{"flag","hair"}) {
            state[key]["sample_tick"]=from;
            state[key]["wind"]=wind;
        }
    }
    for(Tick i=state.at("tick");i<tick;++i)
        advance(state,i+1,rain,session.value("measure_effects",false));
}

J presentation_report(const J& session,bool detail) {
    J result={{"tick",session.at("tick")},{"dust",{{"live",0},{"culled_total",0}}}};
    result["audit"]=session.value("dock_audit",false);
    const bool measure=session.value("measure_effects",false);
    if(session.contains("effects")&&session.at("effects").contains("systems")) {
        const J& w=session.at("effects");
        const J& dust=w.at("systems").at("dust");
        result["dust"]={{"live",dust.at("live").size()},{"culled_total",dust.at("culled_total")}};
        result["stage"]=w.at("stage");
        result["digest"]=w.at("digest");
        if(measure&&w.contains("duration_us")) result["duration_us"]=w.at("duration_us");
    }
    if(!session.contains("dock_presentation")) return result;
    const J& state=session.at("dock_presentation");
    result["wind"]=state.at("wind");
    const J& flag=state.at("flag");
    const J& hair=state.at("hair");
    for(auto key:{"sample_tick","wind","anchors","cols","rows"}) result["flag"][key]=flag.at(key);
    for(auto key:{"sample_tick","wind","guides","segments","length","yaw_rad","lod",
                  "root_error","stretch","tip_jump_m"}) result["hair"][key]=hair.at(key);
    if(measure&&state.contains("duration_us")) result["duration_us"].update(state.at("duration_us"));
    if(detail) {
        result["flag"]["vertices"]=flag.at("vertices");
        auto& h=result["hair"];
        h["head"]=hair.at("head");
        h["bindings"]=hair.at("bindings");
        for(const auto& curve:hair.at("curves")) {
            const auto& x=curve.at("x");
            h["curves"].push_back(x);
            h["roots"].push_back(x.front());
            h["tips"].push_back(x.back());
        }
    }
    return result;
}
}
