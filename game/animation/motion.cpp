#include "motion.hpp"
#include "pose.hpp"
#include "physics/world.hpp"
#include <limits>
#include <map>
#include <numbers>
#include <set>

namespace b3d::animation {
namespace {
using physics::V;
using Chain = std::vector<V>;
using Names = std::vector<std::string>;
constexpr double pi = std::numbers::pi;
constexpr double eps = 1e-10;

void require(bool ok, const char* msg) {
    if (!ok) throw Error("INVALID_ARGUMENT",msg);
}

V direction(V v,V fallback) { return norm(v)>eps ? unit(v) : fallback; }
V perpendicular(V axis,V pole) {
    const V other = std::abs(axis.z)<.8 ? V{0,0,1} : V{0,1,0};
    return direction(pole-axis*dot(axis,pole),unit(cross(axis,other)));
}

struct Rotation {
    V v;
    double w;
    explicit Rotation(const J& q): v{q.at(0),q.at(1),q.at(2)}, w(q.at(3)) {}
    Rotation(V vec={},double scalar=1):v(vec),w(scalar){}
    Rotation operator*(Rotation q) const {
        return {v*q.w+q.v*w+cross(v,q.v),w*q.w-dot(v,q.v)};
    }
    Rotation inverse() const {return {-v,w};}
    V rotate_point(V p) const {return p+2*cross(v,cross(v,p)+p*w);}
    Rotation normal() const {
        const auto n=std::sqrt(dot(v,v)+w*w);
        require(n>eps,"Invalid rotation");
        return {v/n,w/n};
    }
    J json() const {return J::array({v.x,v.y,v.z,w});}
};

Rotation swing(V a,V b) {
    a=unit(a); b=unit(b);
    if (dot(a,b)<-1+eps) return {perpendicular(a,{0,1,0}),0};
    return Rotation(cross(a,b),1+dot(a,b)).normal();
}

Rotation blend(Rotation a,Rotation b,double w) {
    if (dot(a.v,b.v)+a.w*b.w<0) b={-b.v,-b.w};
    return Rotation(a.v*(1-w)+b.v*w,a.w*(1-w)+b.w*w).normal();
}

bool allows(const J& inputs,const J& edge) {
    if (!edge.contains("input")) return true;
    const auto key=edge.at("input").get<std::string>();
    if (!inputs.contains(key)) return false;
    const auto& v=inputs.at(key);
    const J rhs=edge.value("value",J(true));
    const auto op=edge.value("op","eq");
    if (op=="eq") return v==rhs;
    require(v.is_number() && rhs.is_number(),"Numeric transition expected");
    return op=="gt" ? v>rhs : v<rhs;
}

void combine(const J& compiled,J& output,const J& layer,const J& other,double weight) {
    const auto mask=layer.value("mask",Names{});
    const bool additive=layer.value("additive",false);
    J reference;
    if (additive) reference=sample(compiled,0,{{"clip_index",layer.value("clip_index",0)}});
    // 先還原局部旋轉，依父子順序重建全域姿勢。遮罩外的子骨仍跟隨父骨。
    const auto base=output.at("bones");
    for (const auto& joint:compiled.at("skeleton").at("bones")) {
        const auto id=joint.at("id").get<std::string>();
        const auto parent=joint.at("parent").get<std::string>();
        auto& bone=output.at("bones").at(id);
        auto local=[&](const J& bones) {
            Rotation q(bones.at(id).at("rotation"));
            return parent.empty() ? q : Rotation(bones.at(parent).at("rotation")).inverse()*q;
        };
        Rotation a=local(base);
        if (mask.empty() || std::find(mask.begin(),mask.end(),id)!=mask.end()) {
            Rotation b=local(other.at("bones"));
            if (additive) b=b*local(reference.at("bones")).inverse()*a;
            a=blend(a,b,weight);
        }
        if (!parent.empty()) {
            const auto& updated=output.at("bones").at(parent);
            Rotation q(updated.at("rotation"));
            bone["translation"]=updated.at("translation").get<V>()+q.rotate_point(joint.at("translation").get<V>());
            a=q*a;
        }
        bone["rotation"]=a.normal().json();
    }
    if (mask.empty() && !additive)
        output["root_delta"]=output.value("root_delta",V{})*(1-weight)+other.value("root_delta",V{})*weight;
}

bool evaluate(J& actor,const J& compiled,J& pose,const J& inputs) {
    const J graph=compiled.value("graph",J::object());
    if (!graph.contains("states") && !graph.contains("layers")) return false;
    const J states=graph.value("states",J::object());
    const auto edges=graph.value("transitions",J::array());
    Tick elapsed=actor.value("elapsed",Tick{});
    if (!states.empty()) {
        auto current=actor.value("node",graph.value("entry",states.begin().key()));
        const auto limit=graph.value("max_transitions",1);
        for (int n=0;n<limit;++n) {
            const auto it=std::find_if(edges.begin(),edges.end(),[&](const J& edge) {
                return edge.at("from")==current && allows(inputs,edge);
            });
            if (it==edges.end()) break;
            current=it->at("to").get<std::string>();
            if (!it->value("sync",false)) actor["entered"]=elapsed;
        }
        actor["node"]=current;
        const auto& state=states.at(current);
        const auto rate=state.value("rate",J::array({1,1}));
        Tick local=elapsed-std::min(elapsed,actor.value("entered",Tick{}));
        const Tick num=rate.at(0),den=rate.at(1);
        require(!num || local<=std::numeric_limits<Tick>::max()/num,"Animation phase overflow");
        elapsed=(local*num)/den;
        const Tick previous=local ? ((local-1)*num)/den : 0;
        auto resample=[&](const J& params) {
            J result=sample(compiled,elapsed,params);
            V delta=elapsed>previous ? result.value("root_delta",V{}) : V{};
            for (Tick at=previous;elapsed-at>1;++at)
                delta+=sample(compiled,at+1,params).value("root_delta",V{});
            result["root_delta"]=delta;
            return result;
        };
        J args=inputs;
        args["clip_index"]=state.value("clip_index",0);
        pose=resample(args);
        pose["node"]=current;
        pose["phase"]=J::array({local*num,den});
        const auto speed=inputs.value("speed",0.);
        if (state.contains("speed_clip")) {
            double w=std::clamp(speed/state.value("full_speed",1.),0.,1.);
            args["clip_index"]=state.at("speed_clip");
            combine(compiled,pose,J::object(),resample(args),w);
            pose["speed_weight"]=w;
        }
    }
    for (const auto& layer:graph.value("layers",J::array())) {
        J args=inputs;
        args["clip_index"]=layer.value("clip_index",0);
        auto w=layer.value("weight",1.);
        if (layer.contains("input")) w=inputs.value(layer.at("input").get<std::string>(),w);
        combine(compiled,pose,layer,sample(compiled,elapsed,args),std::clamp(w,0.,1.));
    }
    return true;
}

V limit_turn(V previous,V proposed,double limit) {
    if (dot(previous,proposed)>=std::cos(limit)) return proposed;
    return previous*std::cos(limit)+perpendicular(previous,proposed)*std::sin(limit);
}

int solve(Chain& p,const std::vector<double>& lengths,V target,V pole,double angle,int budget) {
    const auto origin=p.front();
    const V offset=target-origin;
    if (p.size()==3) {
        const auto a=lengths[0],b=lengths[1];
        const auto min_len=std::sqrt(std::max(0.,a*a+b*b+2*a*b*std::cos(angle)));
        const double d=std::clamp(norm(offset),min_len,a+b);
        V axis=direction(offset,direction(p.back()-origin,{1,0,0}));
        V bend=perpendicular(axis,pole);
        const double along=d>eps ? (d*d+a*a-b*b)/(2*d) : 0;
        p[1]=origin+axis*along+bend*std::sqrt(std::max(0.,a*a-along*along));
        p[2]=origin+axis*d;
        return 1;
    }
    // FABRIK，前向每段重投影至關節角範圍，保留殘差最小的姿勢。
    Chain best;
    double error=std::numeric_limits<double>::infinity();
    int iteration=0;
    while (iteration<budget) {
        ++iteration;
        p.back()=target;
        for (size_t i=p.size()-1;i>0;--i)
            p[i-1]=p[i]+direction(p[i-1]-p[i],{-1,0,0})*lengths[i-1];
        p.front()=origin;
        V previous{1,0,0};
        for (size_t i=1;i<p.size();++i) {
            V axis=direction(p[i]-p[i-1],previous);
            if (i>1) axis=limit_turn(previous,axis,angle);
            p[i]=p[i-1]+axis*lengths[i-1];
            previous=axis;
        }
        const double now=norm(p.back()-target);
        if (now<error) {best=p;error=now;}
        if (error<1e-6) break;
    }
    p=best;
    return iteration;
}

J* body(J& world,const std::string& id) {
    if (!world.contains("bodies")) return nullptr;
    for (auto& b:world.at("bodies")) if (b.at("entity_id")==id) return &b;
    return nullptr;
}

void move_character(J& actor,const J& inputs,J& pose,Tick tick) {
    const bool owns=actor.value("movement_owner","")=="animation";
    const double yaw=actor.value("yaw_rad",0.);
    const V desired=rotate(inputs.value("root_delta",pose.value("root_delta",V{})),yaw);
    require(!owns || !inputs.contains("move"),"move and animation control are exclusive");
    if (!owns && !inputs.contains("physics") && !actor.contains("physics_world")) return;
#ifdef B3D_HAS_PHYSICS
    const auto id=actor.at("entity_id").get<std::string>();
    if (!actor.contains("physics_world")) {
        J config=inputs.value("physics",J{{"bodies",J::array()},{"gravity_mps2",V{}}});
        if (!body(config,id))
            config["bodies"].push_back({{"entity_id",id},{"controller","character"},
                {"position_m",actor.value("position_m",V{})+V{0,0,.9}}});
        actor["physics_world"]=physics::configure(config);
    }
    auto& world=actor.at("physics_world");
    const J updates=inputs.value("body_updates",J::object());
    for (const auto& [name,position]:updates.items()) {
        J* b=body(world,name);
        require(b && name!=id,"Missing external body");
        b->at("position_m")=position.get<V>();
    }
    J intent={{"kind","character"},{"entity_id",id},{"tick",tick},{"source","animation"},{"sequence",tick}};
    if (owns) intent["root_delta"]=desired;
    else intent["move"]=inputs.value("move",J::array({0,0}));
    physics::step(world,J::array({intent}));
    const auto& character=*body(world,id);
    auto parsed=physics::parse_body(character);
    actor["position_m"]=parsed.center()-V{0,0,parsed.radius+parsed.half_height};
    J control=character.at("control");
    control["intent"]=intent;
    control["position_m"]=actor.at("position_m");
    const V applied=control.at("applied_delta").get<V>()-control.value("departure_velocity_mps",V{})*physics::dt;
    control["stride_scale"]=owns && norm(desired)>eps ? std::clamp(dot(desired,applied)/dot(desired,desired),0.,1.) : 1.;
    pose["motion"]=std::move(control);
    pose["root_delta"]=owns ? desired : V{};
#else
    (void)tick;
    (void)desired;
    throw Error("CAPABILITY_UNAVAILABLE","Root motion requires M9 physics");
#endif
}

void constrain(J& actor,J& pose,const J& spec) {
    const auto names=spec.at("chain").get<Names>();
    require(names.size()>=3 && names.size()<=128 && std::set<std::string>(names.begin(),names.end()).size()==names.size(),"Invalid IK chain");
    Chain p;
    std::vector<double> lengths;
    auto& bones=pose.at("bones");
    for (const auto& name:names) {
        if (!bones.contains(name)) throw Error("INVALID_ARGUMENT","Missing IK bone",{{"bone_id",name}});
        const auto point=bones.at(name).at("translation").get<V>();
        if (!p.empty()) {
            lengths.push_back(norm(point-p.back()));
            require(lengths.back()>eps,"Zero length IK segment");
        }
        p.push_back(point);
    }
    const auto key=spec.value("id",names.back());
    V target=spec.at("target_m").get<V>();
    auto weight=spec.value("weight",1.);
    require(weight>=0 && weight<=1,"Invalid IK weight");
    auto& lock=actor["contact_locks"][key];
    const auto support=spec.value("support_id","");
    const double yaw=actor.value("yaw_rad",0.);
    const V foot=actor.value("position_m",V{});
    auto* b=actor.contains("physics_world") ? body(actor.at("physics_world"),support) : nullptr;
    if (b) {
        const V origin=b->at("position_m").get<V>();
        const double heading=b->value("yaw_rad",0.);
        if (lock.is_null() || lock.value("support_id","")!=support || !lock.contains("local_m"))
            lock={{"support_id",support},{"local_m",rotate(foot+rotate(target,yaw)-origin,-heading)}};
        const V contact=origin+rotate(lock.at("local_m").get<V>(),heading);
        lock["world_m"]=contact;
        target=rotate(contact-foot,-yaw);
    } else if (!support.empty()) {
        if (lock.contains("world_m")) {
            target=rotate(lock.at("world_m").get<V>()-foot,-yaw);
            weight=std::max(0.,lock.value("weight",weight)-.25);
        } else weight=0;
    } else if (lock.contains("support_id")) lock=J::object();

    const Chain fk=p;
    const V fk_pole=p[1]-p[0];
    const V pole=fk_pole*(1-weight)+spec.value("pole",fk_pole)*weight;
    const double limit=spec.value("max_angle_rad",pi);
    require(limit>=0 && limit<=pi,"Invalid IK angle");
    const auto budget=std::clamp(spec.value("iterations",12),1,64);
    const auto iterations=weight>0 ? solve(p,lengths,fk.back()*(1-weight)+target*weight,pole,limit,budget) : 0;
    lock["weight"]=weight;
    J measured=J::array();
    for (size_t i=0;i<names.size();++i) {
        auto& bone=bones.at(names[i]);
        bone["translation"]=p[i];
        if (i+1<names.size()) {
            measured.push_back(norm(p[i+1]-p[i]));
            const auto q=swing(fk[i+1]-fk[i],p[i+1]-p[i]);
            bone["rotation"]=(q*Rotation(bone.at("rotation"))).normal().json();
        }
    }
    pose["ik"][key]={{"target_m",target},{"end_m",p.back()},{"weight",weight},
        {"residual_m",norm(p.back()-target)},{"lengths_m",measured},{"iterations",iterations},
        {"solver",names.size()==3?"analytic":"fabrik"},{"support_id",support}};
}
}

void validate_motion_graph(const J& graph,size_t clip_count) {
    require(graph.is_object(),"Graph must be an object");
    const auto states=graph.value("states",J::object());
    const auto edges=graph.value("transitions",J::array());
    const auto limit=graph.value("max_transitions",1);
    require(limit>=1 && limit<=32 && states.is_object() && edges.is_array(),"Invalid animation graph");
    if (graph.contains("entry")) require(states.contains(graph.at("entry").get<std::string>()),"Unknown entry state");
    auto clip=[&](const J& source,const std::string& key) {
        if (!source.contains(key)) return;
        const auto& index=source.at(key);
        require(index.is_number_integer() && index>=0 && index.get<size_t>()<clip_count,"Missing graph clip");
    };
    for (const auto& state:states) {
        clip(state,"clip_index");
        clip(state,"speed_clip");
        const auto rate=state.value("rate",J::array({1,1}));
        require(rate.is_array() && rate.size()==2 && rate[0].is_number_integer() && rate[1].is_number_integer()
            && rate[0]>=0 && rate[1]>0 && rate[0].get<double>()<=16*rate[1].get<double>()
            && state.value("full_speed",1.)>0,"Invalid state timebase");
    }
    const auto layers=graph.value("layers",J::array());
    require(layers.is_array(),"Expected a list of layers");
    for (const auto& layer:layers) {
        clip(layer,"clip_index");
        const auto weight=layer.value("weight",1.);
        require(weight>=0 && weight<=1 && layer.value("mask",J::array()).is_array(),"Invalid layer");
        for (const auto& id:layer.value("mask",J::array())) require(id.is_string(),"Invalid bone mask");
    }
    for (const auto& edge:edges) {
        const auto op=edge.value("op","eq");
        require(states.contains(edge.at("from").get<std::string>()) && states.contains(edge.at("to").get<std::string>())
            && (op=="eq" || op=="gt" || op=="lt"),"Invalid animation transition");
    }
    const auto nodes=graph.value("nodes",J::array());
    require(nodes.is_array(),"Expected a list of nodes");
    std::map<std::string,Names> deps;
    for (const auto& node:nodes) {
        const auto id=node.at("id").get<std::string>();
        require(node.value("delay_ticks",0)>=0,"Invalid graph delay");
        require(deps.emplace(id,node.value("delay_ticks",0)>0 ? Names{} : node.value("inputs",Names{})).second,"Duplicate graph node");
    }
    for (const auto& node:nodes)
        for (const auto& input:node.value("inputs",Names{})) require(deps.contains(input),"Unknown graph input");
    std::set<std::string> stack,done;
    auto visit=[&](auto& self,const std::string& id)->void {
        if (done.contains(id)) return;
        require(stack.size()<256 && stack.insert(id).second,"Undelayed graph cycle or excessive depth");
        require(deps.contains(id),"Unknown graph input");
        for (const auto& dep:deps.at(id)) self(self,dep);
        done.insert(id);
        stack.erase(id);
    };
    for (const auto& item:deps) visit(visit,item.first);
}

void motion_step(J& actor,const J& compiled,J& pose,Tick tick) {
    const auto inputs=actor.value("inputs",J::object());
    bool changed=evaluate(actor,compiled,pose,inputs);
    move_character(actor,inputs,pose,tick);
    const auto chains=inputs.value("ik",J::array());
    for (const auto& spec:chains) constrain(actor,pose,spec);
    if (changed || !chains.empty()) refresh_skin(compiled,pose);
}
}
