#include "common.hpp"
#include <algorithm>
#include <array>
#include <cmath>
#include <numbers>
#include <set>
#include <vector>

namespace b3d::effects {
namespace {
using Pt = std::array<double,3>;
using Chain = std::vector<Pt>;
constexpr Pt zero{};

void require_visual(bool valid, const char* field) {
    if (!valid) throw Error("INVALID_ARGUMENT", "Invalid visual parameter", {{"field",field}});
}
double bounded(const J& v, double low, double high, const char* key) {
    require_visual(v.is_number() && v >= low && v <= high,key);
    return v.get<double>();
}
unsigned whole(const J& v,unsigned low,unsigned high,const char* key) {
    require_visual(v.is_number_integer(),key);
    return static_cast<unsigned>(bounded(v,low,high,key));
}
Pt point(const J& p) {
    require_visual(p.is_array() && p.size()==3,"vector");
    for (const auto& v:p) bounded(v,-1e7,1e7,"component");
    return p.get<Pt>();
}
Pt operator+(Pt a,Pt b) { return {a[0]+b[0],a[1]+b[1],a[2]+b[2]}; }
Pt operator-(Pt a,Pt b) { return {a[0]-b[0],a[1]-b[1],a[2]-b[2]}; }
Pt operator*(Pt a,double k) { return {a[0]*k,a[1]*k,a[2]*k}; }
double dot(Pt a,Pt b) { return a[0]*b[0]+a[1]*b[1]+a[2]*b[2]; }
double length(Pt a) { return std::sqrt(dot(a,a)); }
Pt unit(Pt a) { const double n=length(a); return n>1e-12?a*(1/n):Pt{0,0,-1}; }
Pt rotate(Pt a,double r) {
    const double x=std::cos(r),y=std::sin(r);
    return {x*a[0]-y*a[1],y*a[0]+x*a[1],a[2]};
}

void init_guides(J& s) {
    const unsigned count=whole(s.value("guides",J(32)),1,128,"guides");
    const unsigned n=whole(s.value("segments",J(6)),2,16,"segments");
    const double radius=bounded(s.value("head_radius",J(.105)),.01,.5,"head_radius");
    const double rest=bounded(s.value("length",J(.3)),.01,2,"length")/n;
    const Pt origin=point(s.value("head",J({0,0,1.65})));
    whole(s.value("turn_ticks",J(30)),1,100000,"turn_ticks");
    bounded(s.value("turns_deg",J(0)),-360,360,"turns_deg");
    bounded(s.value("bend",J(.08)),0,1,"bend");
    bounded(s.value("damping",J(8)),0,500,"damping");
    const J far=s.value("far_ticks",J({0,0}));
    require_visual(far.is_array() && far.size()==2 && far[0].is_number_integer()
        && far[1].is_number_integer() && far[0]>=0 && far[0]<=far[1],"far_ticks");
    s["rest"]=rest;
    s["head"]=origin;
    s["head_radius"]=radius;
    s["lod"]="near";
    s["age"]=0;
    s["curves"]=J::array();
    const J roots=s.value("bindings",J::array());
    require_visual(roots.is_array() && (roots.empty() || roots.size()==count),"bindings");
    for (unsigned i=0;i<count;i++) {
        const double angle=(i+.5)*2*std::numbers::pi/count;
        Pt binding=roots.empty()?rotate({radius,0,0},angle):point(roots[i]);
        require_visual(length(binding)>=radius-1e-9,"root inside head");
        Chain curve;
        for (unsigned j=0;j<=n;j++) curve.push_back(origin+binding+Pt{0,0,-rest*j});
        s["curves"].push_back({{"binding",binding},{"x",curve},{"v",Chain(n+1,zero)}});
    }
    s["shoulders"]=s.value("shoulders",J::array({
        J{{"offset",{-.15,0,-.28}},{"radius",.092}},J{{"offset",{.15,0,-.28}},{"radius",.092}}}));
    require_visual(s["shoulders"].is_array() && s["shoulders"].size()<=8,"shoulders");
    for (const J& c:s["shoulders"]) {
        point(c.at("offset"));
        bounded(c.at("radius"),.001,1,"radius");
    }
}

// 取同時滿足定長與球面限制的最近方向，保留切線分量。
Pt project(Pt prev,Pt dir,double rest,Pt center,double radius) {
    const Pt r=prev-center;
    const double d=length(r);
    if (d<1e-12) return dir;
    const Pt normal=r*(1/d);
    const double limit=(radius*radius-d*d-rest*rest)/(2*d*rest);
    const double cosine=dot(normal,dir);
    if (cosine>=limit) return dir;
    if (limit>=1) return normal;
    Pt tangent=dir-normal*cosine;
    if (length(tangent)<1e-10) {
        const Pt a=std::abs(normal[0])<.9?Pt{1,0,0}:Pt{0,1,0};
        tangent=a-normal*dot(normal,a);
    }
    return normal*limit+unit(tangent)*std::sqrt(1-limit*limit);
}

void guide_step(J& s,Frame& f) {
    const auto age=s.at("age").get<Tick>()+1;
    const double yaw=s.value("head_yaw_rad",s.value("turns_deg",0.)*std::numbers::pi/180*
        std::min(1.,double(age)/s.value("turn_ticks",30.)));
    const double dt=f.dt, rest=s.at("rest"), bend=s.value("bend",.08);
    const Pt origin=point(s.at("head")),wind=point(f.wind);
    const J far=s.value("far_ticks",J({0,0}));
    const std::string lod=(age>=far[0].get<Tick>() && age<far[1].get<Tick>())?"far":"near";
    J& curves=s["curves"];
    double root_error=0,stretch=0;
    for (auto& curve:curves) {
        const Chain old=curve.at("x").get<Chain>();
        Chain x=old,v=curve.at("v").get<Chain>();
        const Pt root=origin+rotate(point(curve.at("binding")),yaw);
        x[0]=root;
        v[0]=(root-old[0])*(1/dt);
        Pt prior={0,0,-1};
        for (size_t j=1;j<x.size();j++) {
            const Pt vel=v[j]*std::exp(-dt*s.value("damping",8.))
                +(wind-v[j])*(dt*1.7)+Pt{0,0,-9.81*dt};
            Pt dir=unit(unit(old[j]+vel*dt-x[j-1])*(1-bend)+prior*bend);
            dir=project(x[j-1],dir,rest,origin,s.at("head_radius"));
            for (const J& c:s.at("shoulders"))
                dir=project(x[j-1],dir,rest,origin+point(c.at("offset")),c.at("radius"));
            x[j]=x[j-1]+dir*rest;
            stretch=std::max(stretch,length(x[j]-x[j-1])/rest-1);
            v[j]=(x[j]-old[j])*(1/dt);
            prior=dir;
        }
        root_error=std::max(root_error,length(x.front()-root));
        curve["x"]=x;
        curve["v"]=v;
    }
    // 只更換繪製用細絲，保留全部導引點及速度。
    J fine=J::array();
    if (lod=="near" && curves.size()>1) {
        for (size_t i=0;i<curves.size();i++) {
            auto a=curves[i]["x"].get<Chain>();
            const auto b=curves[(i+1)%curves.size()]["x"].get<Chain>();
            for (size_t j=0;j<a.size();j++) a[j]=(a[j]+b[j])*.5;
            fine.push_back(a);
        }
    }
    s["fine"]=std::move(fine);
    s["lod"]=lod;
    s["age"]=age;
    s["yaw_rad"]=yaw;
    s["root_error"]=root_error;
    s["stretch"]=stretch;
}
// 單一來源到單一透明層的有界運算圖。節點可重排，不接受隱藏的分支或環。
void compile_graph(J& s) {
    const unsigned cap=whole(s.value("capacity",J(256)),1,8192,"capacity");
    J graph=J::array();
    for (const auto& op:{"emitter","wind","floor","curve","transparent"}) {
        const std::string input=graph.empty()?"":graph.back().at("id").get<std::string>();
        graph.push_back({{"id",op},{"input",input},{"op",op},{"max_output",cap}});
    }
    graph=s.value("graph",graph);
    require_visual(graph.is_array() && !graph.empty() && graph.size()<=5,"graph");
    J plan=J::array();
    std::set<std::string> seen,ops;
    std::string src;
    unsigned bound=cap,cost=0;
    for (size_t i=0;i<graph.size();i++) {
        const auto next=std::find_if(graph.begin(),graph.end(),
            [&](const J& node){return node.is_object() && node.value("input","")==src;});
        require_visual(next!=graph.end(),"graph.cycle_or_missing_input");
        J node=*next;
        const std::string id=node.value("id",""),op=node.value("op","");
        require_visual(!id.empty() && seen.insert(id).second && ops.insert(op).second,"graph.id");
        require_visual(i==0 ? op=="emitter" : i+1==graph.size() ? op=="transparent" :
            op=="wind" || op=="floor" || op=="curve","graph.op");
        const std::string input=i==0?"event":"particle";
        require_visual(node.value("input_type",input)==input && node.value("space","world")=="world",
            "graph.input_type");
        bound=std::min(bound,whole(node.value("max_output",J()),1,8192,"max_output"));
        node["input_type"]=input;
        node["space"]="world";
        node["step_cost"]=bound;
        cost+=bound;
        src=id;
        plan.push_back(std::move(node));
    }
    require_visual(ops.contains("transparent"),"graph.output");
    s["graph"]=std::move(plan);
    s["step_cost"]=cost;
    s["capacity"]=bound;
    s["layer"]="transparent";
}

void init_particles(J& s) {
    compile_graph(s);
    require_visual(s.value("version",J(1))==1,"version");
    s["version"]=1;
    s["seed"]=whole(s.value("seed",J(1)),0,0xffffffffu,"seed");
    s["position"]=point(s.value("position",J({0,0,1})));
    s["direction"]=point(s.value("direction",J({0,0,1})));
    s["extent"]=point(s.value("extent",J(zero)));
    for (auto& axis:s["extent"]) bounded(axis,0,1e5,"extent");
    s["views"]=s.value("views",J::array({J(zero)}));
    require_visual(s["views"].is_array() && !s["views"].empty() && s["views"].size()<=16,"views");
    for (const auto& view:s["views"]) point(view);
    s["material"]=s.value("material","dust");
    require_visual(s["material"]!="","material");
    bounded(s.value("rate",J(0)),0,1e5,"rate");
    bounded(s.value("lifetime",J(1)),.001,3600,"lifetime");
    bounded(s.value("gravity",J(-9.81)),-1e4,1e4,"gravity");
    bounded(s.value("spread",J(1)),0,1e4,"spread");
    bounded(s.value("drag",J(1)),0,100,"drag");
    bounded(s.value("floor_z",J(0)),-1e6,1e6,"floor_z");
    bounded(s.value("far_m",J(25)),0,1e7,"far_m");
    whole(s.value("break_count",J(12)),0,100000,"break_count");
    s["size"]=s.value("size",J({.02,.05}));
    s["rgba"]=s.value("rgba",J({{1.,.8,.6,.8},{1.,.8,.6,0.}}));
    require_visual(s["size"].is_array() && s["size"].size()==2 &&
        s["rgba"].is_array() && s["rgba"].size()==2,"curves");
    for (const auto& size:s["size"]) bounded(size,0,1e3,"size");
    for (const auto& color:s["rgba"]) {
        require_visual(color.is_array() && color.size()==4,"rgba");
        for (const auto& value:color) bounded(value,0,1,"rgba");
    }
    s["serial"]=0;
    s["fraction"]=0.;
    s["live"]=J::array();
    s["culled_total"]=0;
}

struct Burst { Pt x; unsigned count; bool secondary; };

void particle_step(J& s,const J& inputs,Frame& f) {
    const Pt wind=point(f.wind),direction=point(s.at("direction")),extent=point(s.at("extent"));
    const auto views=s.at("views").get<Chain>();
    const double dt=f.dt,life=s.value("lifetime",1.);
    const double far_m=s.value("far_m",25.);
    const bool minor=s.value("secondary",true);
    auto distant=[&](Pt x){
        return std::ranges::all_of(views,[&](Pt eye){return length(x-eye)>far_m;});
    };
    std::vector<Burst> bursts;
    const auto origin=point(s.at("position"));
    const double total=s.at("fraction").get<double>()+s.value("rate",0.)*dt;
    s["fraction"]=total-std::floor(total);
    if (total>=1) bursts.push_back({origin,static_cast<unsigned>(total),minor});
    for (const J& cmd:inputs) {
        require_visual(cmd.at("kind")=="emit","kind");
        const J& p=cmd.at("payload");
        bursts.push_back({point(p.value("position",J(origin))),whole(p.at("count"),1,100000,"count"),
            p.value("secondary",minor)});
    }
    std::set<std::string> consumed;
    for (const J& event:f.events) {
        if (event.at("kind")=="fracture.break" &&
            consumed.insert(event.at("event_id").get<std::string>()).second)
            bursts.push_back({point(event.at("position")),s.value("break_count",12u),minor});
    }
    const unsigned limit=std::min(f.particle_budget,s.at("capacity").get<unsigned>());
    uint64_t requested=0,far_drop=0,throttled=0,evicted=0,spawned=0;
    for (const auto& b:bursts) requested+=b.count;
    J live=J::array();
    for (auto& p:s["live"]) {
        const double t=p.at("age").get<double>()+dt;
        if (t>=life) continue;
        Pt x=p.at("x").get<Pt>(),v=p.at("v").get<Pt>();
        v[2]+=s.value("gravity",-9.81)*dt;
        x=x+v*dt;
        for (const J& node:s.at("graph")) {
            const auto op=node.at("op").get<std::string>();
            if (op=="wind") v=v+(wind-v)*(1-std::exp(-s.value("drag",1.)*dt));
            if (op=="curve") {
                const double a=t/life;
                p["size"]=std::lerp(s["size"][0].get<double>(),s["size"][1].get<double>(),a);
                for (size_t i=0;i<4;i++)
                    p["rgba"][i]=std::lerp(s["rgba"][0][i].get<double>(),s["rgba"][1][i].get<double>(),a);
            }
            if (op=="floor") {
                const double z=s.value("floor_z",0.)+.5*p.at("size").get<double>();
                if (x[2]<z) { x[2]=z; v[2]=std::abs(v[2])*.25; }
            }
        }
        p["age"]=t; p["x"]=x; p["v"]=v;
        live.push_back(std::move(p));
    }
    uint64_t excess=live.size()+requested>limit?live.size()+requested-limit:0;
    J result=J::array();
    for (auto& p:live) {
        if (excess && p.at("secondary").get<bool>() && distant(p.at("x").get<Pt>())) {
            --excess; ++far_drop;
        } else if (result.size()<limit) result.push_back(std::move(p));
        else { --excess; ++evicted; }
    }
    for (auto& b:bursts) if (excess && b.secondary && distant(b.x)) {
        const auto n=std::min<uint64_t>(excess,b.count);
        far_drop+=n;
        excess-=n;
        b.count-=static_cast<unsigned>(n);
    }
    unsigned seed=s.at("seed");
    auto rnd=[&](){seed=seed*1664525u+1013904223u;return double(seed)/2147483648.-1.;};
    Tick serial=s.at("serial");
    for (const auto& b:bursts) {
        const auto count=std::min<size_t>(limit-result.size(),b.count);
        throttled+=b.count-count;
        for (size_t i=0;i<count;i++) {
            Pt x=b.x,v=direction;
            for (size_t j=0;j<3;j++) {x[j]+=extent[j]*rnd(); v[j]+=s.value("spread",1.)*rnd();}
            result.push_back({{"id",++serial},{"x",x},{"v",v},{"age",0.},{"secondary",b.secondary},
                {"size",s["size"][0]},{"rgba",s["rgba"][0]}});
        }
        spawned+=count;
    }
    f.particle_budget-=static_cast<unsigned>(result.size());
    s["live"]=std::move(result);
    s["serial"]=serial;
    s["seed"]=seed;
    s["spawned"]=spawned;
    s["culled_total"]=s.at("culled_total").get<uint64_t>()+far_drop+throttled+evicted;
    s["culled"]={{"far_secondary",far_drop},{"rate_limit",throttled},{"budget_shrink",evicted}};
}
} // namespace

void visual_init(J& s) {
    if (s.at("type")=="hair") init_guides(s);
    else init_particles(s);
}
void visual_step(J& s,const J& inputs,Frame& f) {
    s["wind"]=f.wind;
    s["sample_tick"]=f.tick;
    if (s.at("type")=="hair") {
        require_visual(inputs.empty(),"hair.inputs");
        guide_step(s,f);
    } else particle_step(s,inputs,f);
}
} // namespace b3d::effects
