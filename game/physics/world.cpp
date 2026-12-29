#include "world.hpp"
#include "character.hpp"
#include "solver.hpp"
#include "vehicle.hpp"
#include <set>

namespace b3d::physics {
namespace {
void check(bool ok,const std::string& field,const std::string& id="") {
    if(!ok) throw Error("INVALID_ARGUMENT","Invalid physics field",{{"field",field},{"entity_id",id}});
}
bool positive(V v){return v.x>0&&v.y>0&&v.z>0;}
void finite(const J& j){
    if(j.is_number_float()&&!std::isfinite(j.get<double>()))
        throw Error("EXECUTION_FAILED","Non-finite physics value",{{"reason","PHYSICS_UNRESOLVED"}});
    if(j.is_structured()) for(auto& o:j) finite(o);
}
void sync_body(J& j,const Body& b){
    j["position_m"]=b.p;
    j["velocity_mps"]=b.v;
    j["angular_velocity_radps"]=b.w;
    if(b.spatial) {
        auto q=b.orientation;
        j["orientation_xyzw"]={q.xyz.x,q.xyz.y,q.xyz.z,q.w};
    } else j["yaw_rad"]=b.yaw;
    j["sleeping"]=b.sleeping;
    j["control"]=b.control;
}
}
Body parse_body(const J& j){
    Body b;
    const auto id=j.at("entity_id").get<std::string>();
    b.entity_id=id;
    b.body_id=j.value("body_id",id);
    b.shape_id=j.value("shape_id",b.body_id);
    b.material_id=j.value("material_id","default");
    check(!id.empty()&&!b.body_id.empty()&&!b.shape_id.empty(),"entity_id",id);
    b.controller=j.value("controller","");
    bool car=b.controller=="vehicle",person=b.controller=="character";
    check(car||person||b.controller.empty(),"controller",id);
    b.mode=j.value("mode",car?"dynamic":person?"kinematic":"static");
    check(car?b.dynamic():person?b.mode=="kinematic":b.dynamic()||b.mode=="static"||b.mode=="kinematic","mode",id);
    b.response=j.value("response","collision");
    check(b.response=="sensor"||b.response=="query"||b.response=="collision","response",id);
    b.p=j.value("position_m",V{});
    b.v=j.value("velocity_mps",V{});
    b.w=j.value("angular_velocity_radps",V{});
    b.yaw=j.value("yaw_rad",0.);
    check(b.mode!="static"||(norm(b.v)==0&&norm(b.w)==0),"static_velocity",id);
    b.mass=j.value("mass_kg",car?1200.:1.);
    b.friction=j.value("friction",.8);
    b.restitution=j.value("restitution",0.);
    check(b.friction>=0&&b.restitution>=0&&b.restitution<=1,"material",id);
    b.support=j.value("support",true);
    b.sleeping=j.value("sleeping",false);
    b.layer=j.value("layer",1u);
    b.mask=j.value("mask",~0u);
    b.control=j.value("control",J::object());
    b.settings=j.value("settings",J::object());
    check(b.settings.is_object()&&b.control.is_object(),"settings",id);
    const J s=j.value("shape",J::object());
    b.kind=s.value("kind",person?"capsule":"box");
    b.half=s.value("half_m",car?V{1.75,.85,.22}:V{.5,.5,.5});
    b.offset=s.value("offset_m",V{});
    b.radius=s.value("radius_m",person?.3:.5);
    b.half_height=s.value("half_height_m",person?.6:0.);
    check(positive(b.half)&&b.radius>0&&b.half_height>=0,"shape",id);
    check((!person||b.kind=="capsule")&&(!car||b.kind=="box"),"controller_shape",id);
    if(s.contains("scale")) check(norm(s.at("scale").get<V>()-V{1,1,1})==0,"unbaked_scale",id);
    if(b.kind=="static_mesh"||b.kind=="convex"){
        check(b.mode=="static","static_mesh",id);
        for(const auto& t:s.at("triangles")){
            check(t.size()==3,"triangles",id);
            auto f=t.get<Triangle>();
            check(norm(cross(f[1]-f[0],f[2]-f[0]))>1e-14,"degenerate_face",id);
            b.triangles.push_back(f);
        }
        check(!b.triangles.empty(),"triangles",id);
        if(b.kind=="convex"){
            for(auto& f:b.triangles){
                V n=unit(cross(f[1]-f[0],f[2]-f[0]));
                bool pos=false,neg=false;
                for(auto& face:b.triangles)for(auto& v:face){
                    double d=dot(v-f[0],n);
                    pos|=d>1e-9;neg|=d< -1e-9;
                }
                check(pos!=neg,"convex",id);
            }
            b.kind="static_mesh";
        }
    } else if(b.kind!="sphere"&&b.kind!="capsule"&&b.kind!="box")
        throw Error("CAPABILITY_UNAVAILABLE","Unknown collider",{{"entity_id",id},{"kind",b.kind}});
    if(j.contains("orientation_xyzw")){
        const auto& q=j.at("orientation_xyzw");
        check(!j.contains("yaw_rad")&&q.is_array()&&q.size()==4&&
              std::all_of(q.begin(),q.end(),[](auto& v){return v.is_number();}),"orientation_xyzw",id);
        if(b.kind!="box"||!b.controller.empty())
            throw Error("CAPABILITY_UNAVAILABLE","Quaternion pose requires an uncontrolled box",{{"entity_id",id}});
        Rotor orientation{{q[0].get<double>(),q[1].get<double>(),q[2].get<double>()},q[3].get<double>()};
        check(std::abs(orientation.length()-1)<=1e-6,"orientation_xyzw",id);
        b.orientation=orientation.normalized();
        b.spatial=true;
    }
    if(!b.spatial&&b.kind!="sphere"&&(b.w.x||b.w.y))
        throw Error("CAPABILITY_UNAVAILABLE","Only yaw rotation supported",{{"entity_id",id}});
    V h=b.half;
    V inertia=V{h.y*h.y+h.z*h.z,h.x*h.x+h.z*h.z,h.x*h.x+h.y*h.y}*(b.mass/3.);
    if(car) inertia={310,1250,1550};
    if(b.kind=="capsule"||b.kind=="sphere"){
        double r=b.radius,l=b.kind=="capsule"?b.half_height:0;
        double cylinder=b.mass*(2*l)/(2*l+4*r/3),caps=b.mass-cylinder;
        double side=cylinder*(r*r/4+l*l/3)+caps*(.4*r*r+l*l+.75*l*r);
        inertia={side,side,b.kind=="sphere"?side:(.5*cylinder+.4*caps)*r*r};
    }
    b.inertia=j.value("inertia_kg_m2",inertia);
    if(b.dynamic()){
        auto i=b.inertia;
        check(b.mass>0&&positive(i)&&i.x<=i.y+i.z&&i.y<=i.z+i.x&&i.z<=i.x+i.y,"mass_inertia",id);
    }
    require_spin(b);
    return b;
}

J configure(const J& p){
    check(p.is_object()&&p.at("bodies").is_array(),"bodies");
    if(p.value("override_conflict",false)) throw Error("REVISION_CONFLICT","Resolve collider overrides before rebuilding");
    if(p.value("backend","sweep")!="sweep"&&p.value("backend","sweep")!="reference")
        throw Error("CAPABILITY_UNAVAILABLE","Unknown physics backend");
    J world={{"version","physics.1"},{"tick",0},{"backend",p.value("backend","sweep")},
        {"profile",p.value("profile","fixed")},{"gravity_mps2",p.value("gravity_mps2",V{0,0,-9.81})},
        {"iterations",p.value("iterations",128)},{"substeps",p.value("substeps",16)},
        {"budget",p.value("budget",128)},{"seed",p.value("seed",Tick{42})},
        {"bodies",J::array()},{"contacts",J::array()},{"events",J::array()}};
    world["channels"]=p.value("channels",J::object());
    world["bounce_threshold_mps"]=p.value("bounce_threshold_mps",.2);
    check(world.at("bounce_threshold_mps")>=0,"bounce_threshold_mps");
    if(world.at("profile")!="fixed")
        throw Error("CAPABILITY_UNAVAILABLE","Only fixed 60 Hz binary64 simulation is available");
    if(p.contains("require_ccd")) {
        const auto& required=p.at("require_ccd");
        check(required.is_array(),"require_ccd");
        for(const auto& demand:required)
            if(demand!="linear"&&demand!="yaw"&&demand!="box3d")
                throw Error("CAPABILITY_UNAVAILABLE","CCD capability unavailable",{{"requested",demand}});
    }
    for(auto key:{"iterations","substeps","budget"}){
        int value=world.at(key);
        check(value>=(std::string_view(key)=="budget"?0:1)&&value<=4096,key);
    }
    for(auto key:{"partitions","joints","material_pairs"}){
        world[key]=p.value(key,J::array());check(world.at(key).is_array(),key);
    }
    for(auto& m:world.at("material_pairs"))
        check(m.value("friction",0.)>=0&&m.value("restitution",0.)>=0&&m.value("restitution",0.)<=1,"material_pairs");
    std::set<std::string> ids,spatial;
    auto add=[&](J j){
        Body b=parse_body(j);
        check(ids.insert(b.body_id).second,"body_id",b.entity_id);
        if(b.spatial) spatial.insert(b.body_id);
        sync_body(j,b);
        j["body_id"]=b.body_id;j["shape_id"]=b.shape_id;j["material_id"]=b.material_id;
        j["mode"]=b.mode;j["mass_kg"]=b.mass;j["inertia_kg_m2"]=b.inertia;
        j["friction"]=b.friction;j["restitution"]=b.restitution;
        j["shape"]["kind"]=b.kind;
        if(b.kind=="box") j["shape"]["half_m"]=b.half;
        if(b.kind=="sphere"||b.kind=="capsule") j["shape"]["radius_m"]=b.radius;
        if(b.kind=="capsule") j["shape"]["half_height_m"]=b.half_height;
        if(!j.contains("geometry_version")) j["geometry_version"]=sha256(j.at("shape").dump());
        world["bodies"].push_back(std::move(j));
    };
    for(auto& j:p.at("bodies")){
        J s=j.value("shape",J::object());
        if(s.value("kind","")!="compound"){add(j);continue;}
        if(j.contains("orientation_xyzw"))
            throw Error("CAPABILITY_UNAVAILABLE","Quaternion compounds unsupported");
        if(j.value("mode","static")!="static")throw Error("CAPABILITY_UNAVAILABLE","Moving compound needs a certified decomposition");
        check(s.at("children").is_array()&&!s.at("children").empty(),"children");
        for(auto& child:s.at("children")){
            J part=j;
            part["shape"]=child;
            part["shape_id"]=child.at("shape_id");
            part["body_id"]=j.value("body_id",j.at("entity_id").get<std::string>())+"/"+child.at("shape_id").get<std::string>();
            add(std::move(part));
        }
    }
    for(auto& joint:world.at("joints")){
        for(auto name:{"a","b"})check(ids.contains(joint.at(name).get<std::string>()),"joint_body");
        for(auto name:{"a","b"})if(spatial.contains(joint.at(name).get<std::string>()))
            throw Error("CAPABILITY_UNAVAILABLE","Joints require yaw bodies");
        auto kind=joint.at("kind").get<std::string>();
        check((kind=="ball"||kind=="fixed"||kind=="hinge")&&joint.at("a")!=joint.at("b")
            &&joint.value("min_rad",-1e30)<=joint.value("max_rad",1e30)
            &&joint.value("max_torque_nm",0.)>=0,"joint");
    }
    Bodies all;
    for(auto& j:world.at("bodies")) all.push_back(parse_body(j));
    if(!spatial.empty()) for(const auto& actor:all) if(!actor.controller.empty())
        for(const auto& box:all) if(box.spatial&&box.response=="collision"&&!filtered(actor,box))
            throw Error("CAPABILITY_UNAVAILABLE","Controller contacts require yaw bodies",
                        {{"pair",{actor.body_id,box.body_id}}});
    for(size_t i=0;i<all.size();++i) if(all[i].controller=="vehicle"){
        initialize_vehicle(all[i],all);
        sync_body(world["bodies"][i],all[i]);
    }
    finite(world);
    return world;
}

void step(J& world,const J& intents){
    check(intents.is_array(),"intents");
    Bodies bodies;
    for(auto& item:world.at("bodies")) bodies.push_back(parse_body(item));
    const Bodies before=bodies;
    const auto tick=world.at("tick").get<Tick>()+1;
    const V gravity=world.at("gravity_mps2").get<V>();
    for(auto& i:intents){
        auto id=i.at("entity_id").get<std::string>();
        auto kind=i.at("kind").get<std::string>();
        auto match=std::find_if(bodies.begin(),bodies.end(),[&](const auto& b){return b.entity_id==id;});
        check(match!=bodies.end(),"entity_id",id);
        if(kind=="kinematic"){
            check(match->mode=="kinematic"&&match->controller.empty(),"kinematic",id);
            match->v=i.value("velocity_mps",match->v);
            match->w=i.value("angular_velocity_radps",match->w);
            check(match->spatial||(match->w.x==0&&match->w.y==0),"angular_velocity_radps",id);
        }else if(kind=="force"||kind=="impulse") check(match->dynamic(),"mode",id);
        else check(!kind.empty()&&kind==match->controller,"kind",id);
    }
    for(auto& b:bodies)if(!b.controller.empty()){
        J intent=J::object();
        for(auto& i:intents)if(i.at("entity_id")==b.entity_id&&i.at("kind")==b.controller)intent=i;
        if(b.controller=="character") character(b,bodies,intent,gravity,tick);
        else vehicle(b,bodies,intent,gravity,tick);
    }
    J next=world;
    solve(bodies,next,intents,tick,before);
    for(size_t i=0;i<bodies.size();++i) sync_body(next["bodies"][i],bodies[i]);
    next["tick"]=tick;
    next["inputs"]=intents;
    finite(next);
    world=std::move(next);
}
}
