#include "rag.hpp"
#include "physics/ccd.hpp"
#include <map>

namespace b3d::animation {
namespace {
using physics::V;
using physics::dt;
using physics::Body;
using Quat=std::array<double,4>;
constexpr Quat identity{0,0,0,1};
void require(bool ok,const char* message) {
    if(!ok) throw Error("INVALID_ARGUMENT",message);
}
V xyz(Quat q) {return {q[0],q[1],q[2]};}
Quat product(Quat a,Quat b) {
    V v=xyz(a)*b[3]+xyz(b)*a[3]+cross(xyz(a),xyz(b));
    double w=a[3]*b[3]-dot(xyz(a),xyz(b));
    double s=std::sqrt(dot(v,v)+w*w);
    require(s>1e-10,"Invalid bone rotation");
    return {v.x/s,v.y/s,v.z/s,w/s};
}
V spin(Quat a,Quat b) {
    Quat d=product(b,{-a[0],-a[1],-a[2],a[3]});
    V axis=xyz(d);
    return unit(axis)*(2*std::atan2(norm(axis),std::abs(d[3]))/dt*(d[3]<0?-1:1));
}
struct Link {
    std::string id;
    int parent;
    double length,radius,mass,inertia;
    V p,v,w,stand;
    Quat q;
};
using Rig=std::vector<Link>;
J save(const Rig& rig) {
    J result=J::array();
    for(auto& b:rig) result.push_back({{"bone_id",b.id},{"parent",b.parent},{"length_m",b.length},
        {"radius_m",b.radius},{"mass_kg",b.mass},{"inertia_kg_m2",b.inertia},{"position_m",b.p},
        {"velocity_mps",b.v},{"angular_velocity_radps",b.w},{"stand_m",b.stand},{"rotation",b.q}});
    return result;
}
Rig load_rig(const J& bodies) {
    Rig rig;
    for(auto& b:bodies) rig.push_back({b.at("bone_id"),b.at("parent"),b.at("length_m"),b.at("radius_m"),
        b.at("mass_kg"),b.at("inertia_kg_m2"),b.at("position_m"),b.at("velocity_mps"),
        b.at("angular_velocity_radps"),b.at("stand_m"),b.at("rotation")});
    return rig;
}
Rig bind_rig(const J& actor,const J& config) {
    auto body_defs=config.value("bodies",J::array({J{{"bone_id","pelvis"},{"offset_m",V{0,0,.9}}}}));
    require(body_defs.is_array()&&!body_defs.empty()&&body_defs.size()<=128,"Expected 1..128 sphere bodies");
    Rig rig;
    std::map<std::string,int> indices;
    V root=actor.value("position_m",V{});
    V previous=actor.value("previous_position_m",root);
    J bones=actor.value("pose",J::object()).value("bones",J::object());
    J last=actor.value("previous_pose",J::object()).value("bones",J::object());
    for(auto& def:body_defs) {
        std::string id=def.at("bone_id");
        require(!id.empty()&&!indices.contains(id),"Duplicate or empty bone_id");
        require(def.contains("offset_m")||bones.contains(id),"Missing ragdoll bone");
        J pose=bones.value(id,J::object()),before=last.value(id,pose);
        V offset=def.value("offset_m",pose.value("translation",V{}));
        V old=def.value("offset_m",before.value("translation",offset));
        Quat q=product(identity,def.value("rotation",pose.value("rotation",identity)));
        V w=spin(def.value("rotation",before.value("rotation",q)),q);
        // 前後姿勢已在世界座標，支撐物速度僅在沒有前一幀時使用。
        V v=((root-previous)+(offset-old))/dt;
        if(!actor.contains("previous_position_m")) v+=config.value("support_velocity_mps",V{});
        double m=def.value("mass_kg",60.),r=def.value("radius_m",.18),i=def.value("inertia_kg_m2",.4*m*r*r);
        require(m>0&&i>0&&r>0&&std::isfinite(m*i*r),"Invalid sphere mass, inertia or radius");
        int parent=-1;
        double length=0;
        if(!rig.empty()) {
            std::string name=def.value("parent_id",rig.front().id);
            require(indices.contains(name),"Ragdoll parents must precede children");
            parent=indices.at(name);
            length=norm(root+offset-rig[parent].p);
            require(length>1e-6,"Zero length joint");
        }
        indices[id]=static_cast<int>(rig.size());
        rig.push_back({id,parent,length,r,m,i,root+offset,v,w,def.value("stand_m",offset),q});
    }
    return rig;
}
struct Balance {
    double mass=0,kinetic=0,potential=0;
    V linear,angular;
    double energy()const{return kinetic+potential;}
    J json()const{return {{"mass_kg",mass},{"linear_momentum",linear},{"angular_momentum",angular},
                          {"kinetic_j",kinetic},{"potential_j",potential},{"energy_j",energy()}};}
    Balance operator-(const Balance& b)const {
        return {mass-b.mass,kinetic-b.kinetic,potential-b.potential,linear-b.linear,angular-b.angular};
    }
};
Balance totals(const Rig& rig,V g) {
    Balance t;
    for(auto& b:rig) {
        t.mass+=b.mass;
        t.linear+=b.mass*b.v;
        t.angular+=cross(b.p,b.mass*b.v)+b.inertia*b.w;
        t.kinetic+=.5*(b.mass*dot(b.v,b.v)+b.inertia*dot(b.w,b.w));
        t.potential-=b.mass*dot(g,b.p);
    }
    require(std::isfinite(t.energy()),"Invalid ragdoll energy");
    return t;
}
void project(Rig& rig,bool positions) {
    // 距離約束的衝量沿兩質心連線，保持整體線動量與固定原點角動量。
    for(int pass=0;pass<12;++pass) for(auto& b:rig) if(b.parent>=0) {
        Link& a=rig[b.parent];
        V direction=unit(b.p-a.p);
        double inv=1/a.mass+1/b.mass;
        if(positions) {
            V shift=direction*((norm(b.p-a.p)-b.length)/inv);
            a.p+=shift/a.mass;
            b.p-=shift/b.mass;
        }
        V impulse=direction*(dot(b.v-a.v,direction)/inv);
        a.v+=impulse/a.mass;
        b.v-=impulse/b.mass;
    }
}
J blocked(std::string owner,std::string reason,J detail=J::object()) {
    return {{"owner",owner},{"status","blocked"},{"reason",reason},{"sweep",detail}};
}
physics::Bodies obstacles(const J& config,double time) {
    physics::Bodies result;
    for(auto& src:config.at("obstacles")) {
#ifdef B3D_HAS_PHYSICS
        Body b=physics::parse_body(src);
        b.p+=b.v*time;
        b.yaw+=b.w.z*time;
        if(b.response=="collision") result.push_back(b);
#else
        (void)src; (void)time;
        throw Error("CAPABILITY_UNAVAILABLE","Obstacle sweeps require physics");
#endif
    }
    return result;
}
J scan(const Rig& rig,const J& config,double time,double duration,bool rising) {
    auto scene=obstacles(config,time);
    J first;
    double earliest=duration+1;
    auto test=[&](Body shape) {
#ifdef B3D_HAS_PHYSICS
        for(auto& other:scene) {
            auto h=physics::sweep(shape,other,duration,128,true);
            if(h&&h->depth<=1e-8&&h->time==0) h=physics::sweep(shape,other,duration);
            if(h&&h->time<earliest) {
                earliest=h->time;
                first={{"body_id",other.body_id},{"bone_id",shape.body_id},
                       {"interval_s",{time+h->lo,time+h->hi}},{"point_m",h->point},{"normal",h->normal}};
            }
        }
#else
        (void)shape;
#endif
    };
    for(auto& b:rig) {
        Body sphere;
        sphere.kind="sphere"; sphere.body_id=b.id; sphere.p=b.p;
        sphere.radius=b.radius; sphere.v=b.v;
        if(b.p.z-b.radius<config.at("floor_z_m").get<double>()-1e-7) return J{{"body_id","floor"},{"bone_id",b.id}};
        test(sphere);
    }
    if(rising) {
        Body cap;
        cap.kind="capsule"; cap.body_id="controller";
        cap.radius=config.value("capsule_radius_m",.25);
        cap.half_height=config.value("capsule_half_height_m",.65);
        require(cap.radius>0&&cap.half_height>=0,"Invalid recovery capsule");
        cap.p=config.at("target_m").get<V>()+V{0,0,cap.half_height+cap.radius};
        test(cap);
    }
    return first;
}
void drive(Rig& rig,int remaining,const J& config) {
    V goal=config.at("target_m");
    double limit=config.value("drive_acceleration_mps2",80.);
    require(limit>0,"Invalid joint drive limit");
    for(auto& b:rig) {
        V delta=(goal+b.stand-b.p)/(remaining*dt)-b.v;
        b.v+=unit(delta)*std::min(norm(delta),dt*limit);
        b.w*=1.-1./remaining;
    }
    project(rig,false);
}
void integrate(Rig& rig,double floor) {
    for(auto& b:rig) {
        b.p+=b.v*dt;
        V axis=unit(b.w);
        double angle=.5*norm(b.w)*dt;
        V rot=axis*std::sin(angle);
        b.q=product({rot.x,rot.y,rot.z,std::cos(angle)},b.q);
    }
    project(rig,true);
    for(auto& b:rig) if(b.p.z<floor+b.radius) {
        b.p.z=floor+b.radius;
        b.v.z=std::max(0.,b.v.z);
    }
}
J recovery_trial(Rig rig,const J& config,int steps,double start) {
    if(!config.value("partition_ready",true)) return blocked("physics","partition_unavailable");
    if(!config.value("support",true)) return blocked("physics","support_missing");
    for(int i=0;i<steps;++i) {
        drive(rig,steps-i,config);
        J hit=scan(rig,config,start+i*dt,dt,true);
        if(!hit.is_null()) return blocked("physics","obstacle",hit);
        integrate(rig,config.at("floor_z_m"));
    }
    for(auto& b:rig)
        if(norm(config.at("target_m").get<V>()+b.stand-b.p)>.02) return blocked("physics","drive_limit");
    return J();
}
J attempt(J& a,const J& p,Tick tick) {
    std::string mode=p.at("mode");
    require(mode=="fall"||mode=="recover","Expected fall or recover");
    std::string owner=a.value("owner","animation");
    bool dynamic=owner=="physics";
    if(dynamic!=(mode=="recover")) return {{"status","unchanged"},{"owner",owner}};
    J config=dynamic?a.at("ragdoll").at("config"):a.value("physics_ref",J::object());
    if(!config.is_object()) config=J::object();
    for(auto key:{"partition_ready","obstacles","support","recovery_ticks","floor_z_m","gravity_mps2",
                  "support_velocity_mps","drive_acceleration_mps2"}) if(p.contains(key)) config[key]=p.at(key);
    if(!config.value("partition_ready",true)) return blocked(owner,"partition_unavailable");
    config["floor_z_m"]=config.value("floor_z_m",0.);
    config["obstacles"]=config.value("obstacles",J::array());
    require(config.at("obstacles").is_array(),"Expected obstacle array");
    V g=config.value("gravity_mps2",V{0,0,-9.81});
    if(dynamic) {
        J& r=a.at("ragdoll");
        Rig rig=load_rig(r.at("bodies"));
        int steps=config.value("recovery_ticks",30);
        require(steps>=1&&steps<=240,"Recovery requires 1..240 ticks");
        V target=rig.front().p-rig.front().stand;
        target.z=config.at("floor_z_m");
        config["target_m"]=target;
        if(p.contains("obstacles")) r["scene_tick"]=tick;
        double t=(tick-r.at("scene_tick").get<Tick>())*dt;
        J result=recovery_trial(rig,config,steps,t);
        if(!result.is_null()) return result;
        Quat q=rig.front().q;
        r["clip"]=2*(q[0]*q[2]-q[3]*q[1])>=0?"supine":"prone";
        r["remaining"]=steps;
        r["status"]="recovering"; r["config"]=config;
        return {{"status","recovering"},{"clip",r.at("clip")},{"owner","physics"},{"interval_s",{t,t+steps*dt}}};
    }
    Rig rig=bind_rig(a,config);
    J hit=scan(rig,config,0,0,false);
    if(!hit.is_null()) return blocked(owner,"initial_overlap",hit);
    auto before=totals(rig,g);
    project(rig,false);
    auto projected=totals(rig,g);
    Balance source;
    if(a.contains("dynamic_proxy")) source=totals(load_rig(a.at("dynamic_proxy")),g);
    Balance reference=a.contains("dynamic_proxy")?source:before;
    auto residual=projected-reference;
    double budget=1e-6+1e-4*std::abs(reference.energy());
    if(residual.energy()>budget) return blocked(owner,"energy_budget",residual.json());
    V impulse,torque;
    std::string event=p.value("event_id","");
    bool applied=false;
    if(p.contains("impulse_ns")) {
        require(!event.empty(),"An impulse requires event_id");
        auto& seen=a["rag_impulses"];
        if(!seen.contains(event)&&!p.value("already_sampled",false)) {
            auto id=p.value("bone_id",rig.front().id);
            auto body=std::find_if(rig.begin(),rig.end(),[&](auto& b){return b.id==id;});
            require(body!=rig.end(),"Unknown impulse bone");
            impulse=p.at("impulse_ns").get<V>();
            V point=p.value("point_m",body->p);
            torque=cross(point,impulse);
            body->v+=impulse/body->mass;
            body->w+=cross(point-body->p,impulse)/body->inertia;
            applied=true;
        }
        seen[event]=tick;
    }
    double work=totals(rig,g).energy()-projected.energy();
    project(rig,false);
    auto after=totals(rig,g);
    auto error=after-reference;
    error.linear-=impulse; error.angular-=torque;
    error.kinetic-=work;
    if(error.energy()>budget) return blocked(owner,"energy_budget",error.json());
    J ledger={{"tick",tick},{"source",a.contains("dynamic_proxy")?"dynamic_proxy":"kinematic"},
        {"origin_m",V{}},{"before",source.json()},{"sampled",before.json()},{"after",after.json()},
        {"projection_error",(projected-before).json()},{"delta",(after-source).json()},
        {"impulse_ns",impulse},{"angular_impulse_nms",torque},{"impulse_work_j",work},
        {"event_id",event},{"applied",applied},{"residual",error.json()},{"budget_j",budget}};
    a["ragdoll"]={{"config",config},{"scene_tick",tick},{"last_tick",tick},{"status","fallen"},
        {"bodies",save(rig)},{"ledger",ledger},{"self_collision",false},{"drive_work_j",0.},
        {"return_owner",owner},{"return_pose",a.value("pose",J::object())}};
    a.erase("dynamic_proxy");
    a["owner"]="physics"; a["controller_enabled"]=false;
    return {{"status","fallen"},{"owner","physics"},{"ledger",ledger}};
}
}
J handoff(J& actor,const J& parameters,Tick tick) {
    J next=actor;
    try {
        J result=attempt(next,parameters,tick);
        if(result.at("status")!="blocked") actor=std::move(next);
        return result;
    } catch(const Error& e) {
        if(e.code!="CAPABILITY_UNAVAILABLE"&&e.code!="EXECUTION_FAILED") throw;
        return blocked(actor.value("owner","animation"),e.code,e.details);
    } catch(const J::exception& e) {throw Error("INVALID_ARGUMENT",e.what());}
}
void rag_step(J& a,Tick tick) {
    if(a.value("owner","animation")!="physics"||!a.contains("ragdoll")) return;
    auto& r=a.at("ragdoll");
    if(tick<=r.at("last_tick").get<Tick>()) return;
    Rig rig=load_rig(r.at("bodies"));
    auto& config=r.at("config");
    double floor=config.at("floor_z_m");
    V g=config.value("gravity_mps2",V{0,0,-9.81});
    double time=(tick-1-r.at("scene_tick").get<Tick>())*dt;
    int remaining=r.value("remaining",0);
    r["last_tick"]=tick;
    auto before=totals(rig,g);
    if(remaining) drive(rig,remaining,config);
    else for(auto& b:rig) b.v+=g*dt;
    J hit;
    try {hit=scan(rig,config,time,dt,remaining>0);}
    catch(const Error& e) {
        if(e.code!="CAPABILITY_UNAVAILABLE"&&e.code!="EXECUTION_FAILED") throw;
        hit={{"reason",e.code},{"details",e.details}};
    }
    if(!hit.is_null()||!config.value("partition_ready",true)) {
        r["status"]="blocked"; r["remaining"]=0; r["sweep"]=hit; return;
    }
    integrate(rig,floor);
    auto after=totals(rig,g);
    r["bodies"]=save(rig);
    r["balance"]=after.json();
    V root=rig.front().p-rig.front().stand;
    root.z=floor;
    a["position_m"]=root;
    for(auto& b:rig) a["pose"]["bones"][b.id]={{"translation",b.p-root},{"rotation",b.q}};
    if(!remaining) return;
    r["drive_work_j"]=r.at("drive_work_j").get<double>()+after.energy()-before.energy();
    r["remaining"]=--remaining;
    if(remaining) return;
    if(!config.value("support",true)||!scan(rig,config,time+dt,0,true).is_null()) {
        r["status"]="blocked"; return;
    }
    r["exit_ledger"]={{"tick",tick},{"source","controller"},{"before",after.json()},
        {"after",Balance{}.json()},{"delta",(Balance{}-after).json()},{"drive_work_j",r.at("drive_work_j")}};
    r["status"]="recovered"; r["bodies"]=J::array();
    a["position_m"]=config.at("target_m");
    a["pose"]=r.at("return_pose");
    a["owner"]=r.at("return_owner");
    a["controller_enabled"]=true;
}
}
