#include "simulation.hpp"
#include "live.hpp"
#include <algorithm>
#include <array>
#include <cmath>
#include <set>
#include <vector>
#ifdef B3D_HAS_PHYSICS
#include "physics/query.hpp"
#endif
#ifdef B3D_HAS_PLAY
#include "play/island.hpp"
#include "physics/ccd.hpp"
#endif
#ifdef B3D_HAS_WORLD
#include "world/module.hpp"
#include "world/generate.hpp"
#endif
#ifdef B3D_HAS_NPC
#include "npc/module.hpp"
#endif
#ifdef B3D_HAS_EFFECTS
#include "effects/module.hpp"
#endif

namespace b3d::network {
namespace {
using Point = std::array<double,3>;
constexpr Point key_position{-13.4,32,1.1};

double distance(const Point& a,const Point& b) {
    return std::hypot(a[0]-b[0],a[1]-b[1],a[2]-b[2]);
}
void copy_fields(J& dest,const J& src,std::initializer_list<const char*> fields) {
    for(auto field:fields) if(auto it=src.find(field);it!=src.end()) dest[field]=*it;
}
#ifdef B3D_HAS_PLAY
void share(J& dest,const J& src) {
    copy_fields(dest,src,{"warehouse_open","tower_open","fuse_claimed","fuse_owner",
        "car_position_m","car_yaw","car_velocity","car_angular","car_control","driver",
        "beacon","weather","weather_tick"});
}
#else
// 只建置 network 時保留本機移動和拾取，不能送出需 M10 的動作。
void move(J& s,const J& actions) {
    double yaw=s.at("yaw_rad");
    Point v{},p=s.at("position_m");
    for(const auto& a:actions) {
        const auto& value=a.at("value");
        if(a.at("action")=="look") {
            yaw+=value.at(0).get<double>();
            s["pitch_rad"]=std::clamp(s.at("pitch_rad").get<double>()+value.at(1).get<double>(),-1.5,1.5);
        } else if(a.at("action")=="move") {
            double x=value.at(1),y=-value.at(0).get<double>();
            v[0]=4*(x*std::cos(yaw)-y*std::sin(yaw));
            v[1]=4*(x*std::sin(yaw)+y*std::cos(yaw));
        } else if(a.at("action")=="jump"&&value==true&&s.at("grounded")==true) {
            s["grounded"]=false;
            s["velocity_mps"][2]=5.;
        }
    }
    if(!s.at("grounded").get<bool>()) v[2]=s.at("velocity_mps").at(2).get<double>()-9.81/60;
    for(int i=0;i<3;++i) p[i]+=v[i]/60;
    if(p[2]<=0) {p[2]=v[2]=0; s["grounded"]=true;}
    s["yaw_rad"]=yaw;
    s["position_m"]=p;
    s["velocity_mps"]=v;
}
#endif

std::string take_key(J& w,J& s) {
    if(w.at("key_owner")!=""||w.value("key_removed",false)||w.contains("key_reservation")) return "already_taken";
    if(s.value("driving",false)||s.value("dialogue",false)) return "invalid_mode";
    Tick now=w.at("tick");
    if(s.value("interact_after",Tick{})>now) return "cooldown";
    Point eye=s.at("position_m");
    eye[2]+=1.55;
    if(distance(eye,key_position)>2.) return "out_of_range";
#ifdef B3D_HAS_PLAY
    physics::V from{eye[0],eye[1],eye[2]};
    physics::V delta=physics::V{key_position[0],key_position[1],key_position[2]}-from;
    if(physics::raycast(play::island_bodies(s),from,physics::unit(delta),physics::norm(delta)))
        return "occluded";
#endif
    s["interact_after"]=now+12;
    w["key_owner"]=s.at("player_id");
    return "";
}
void partition(J& s) {
#ifdef B3D_HAS_WORLD
    s["partition"]=world::normalize(s.at("position_m"));
    s["partition_id"]=world::cell_key(s.at("partition"));
#else
    (void)s;
#endif
}
}

// Destination slots are the midpoints of actual M12 road fragments, in
// nearest-first order from the central cell. Check the world and gameplay
// collision data again before committing a reservation.
J arrival(const J& w,const J& index,const std::string& tx,const J& reserved) {
    if(w.at("profile")!="coast") return nullptr;
#ifdef B3D_HAS_WORLD
    auto source=world::default_source();
    source["world_id"]=w.at("world_id");
    source["seed"]=w.at("seed");
    const auto cell=world::generate(source,"1,0");
    if(!cell.at("conflicts").empty()) throw Error("REVISION_CONFLICT","Invalid coastal geometry");
    const double width=cell.at("bounds").at("size_m");
    const auto digest=sha256(cell.dump());
#ifdef B3D_HAS_PLAY
    auto scene=play::create_session({{"seed",w.at("seed")},{"world_id",w.at("world_id")}});
    share(scene,w.at("shared"));
    auto solids=play::island_bodies(scene);
#endif
    for(const auto& road:cell.at("entities")) {
        if(road.at("kind")!="road") continue;
        const auto center=road.at("centerline").at(0).get<Point>();
        auto spans=road.at("segments").get<std::vector<J>>();
        auto midpoint=[](const J& span) {
            const auto& ends=span.at("x_m");
            return (ends[0].get<double>()+ends[1].get<double>())*.5;
        };
        std::stable_sort(spans.begin(),spans.end(),[&](const J& a,const J& b){
            return std::abs(midpoint(a)-width*.5)<std::abs(midpoint(b)-width*.5);
        });
        for(const auto& span:spans) {
            if(!span.at("owns_start").get<bool>()) continue;
            Point local={midpoint(span),center[1],center[2]};
            J pos={{"cell",{"1","0","0"}},{"local",local}};
            Point absolute=world::relative(pos,{0.,0.,0.},width).get<Point>();
            J spawn={{"cell_id",cell.at("cell_id")},{"generation_key",span.at("source_key")},
                     {"entity_id",road.at("entity_id")},{"position_m",absolute},{"partition",pos},
                     {"collision_digest",cell.at("collision_digest")},{"cell_digest",digest}};
            if(!reserved.is_null() && reserved!=spawn) continue;
            bool occupied=false;
            for(auto& player:w.at("players"))
                if(distance(absolute,player.at("position_m"))<.7) occupied=true;
            for(auto& hold:w.at("reserved")) {
                auto id=hold.get<std::string>();
                if(id==tx) continue;
                const auto& record=index.at(id);
                if(record.contains("spawn")&&record.at("spawn")==spawn) occupied=true;
            }
            for(const auto& box:cell.at("collision")) {
                if(box.at("entity_id")==road.at("entity_id")) continue;
                const Point p=box.at("local"),half=box.at("half_extent");
                if(std::abs(p[0]-local[0])<half[0]+.3 && std::abs(p[1]-local[1])<half[1]+.3 &&
                   p[2]-half[2]<local[2]+1.8 && p[2]+half[2]>local[2]) occupied=true;
            }
            if(occupied) continue;
#ifdef B3D_HAS_PLAY
            physics::V foot{absolute[0],absolute[1],absolute[2]};
            physics::Body probe;
            probe.kind="capsule";probe.radius=.3;probe.half_height=.6;
            probe.mode="kinematic";probe.controller="character";
            probe.body_id=probe.entity_id="arrival";
            probe.p=foot+physics::V{0,0,.91};
            for(auto& body:solids) if(physics::sweep(probe,body,0,128,true)) occupied=true;
            auto ground=physics::raycast(solids,foot+physics::V{0,0,.15},{0,0,-1},.151);
            if(occupied||!ground||!ground->body->support||ground->normal.z<=.7) continue;
#endif
            return spawn;
        }
    }
    throw Error("REVISION_CONFLICT","No free coastal road arrival");
#else
    // Legacy, network-only builds expose generic transfers but cannot certify
    // M12 road geometry. Never synthesize an M12 partition in those builds.
    (void)index;(void)tx;(void)reserved;
    return nullptr;
#endif
}

void validate_actions(const J& actions) {
    auto invalid=[](std::string field) {
        throw Error("INVALID_ARGUMENT","Invalid multiplayer action",{{"field",field}});
    };
    if(!actions.is_array()||actions.size()>9) invalid("actions");
    std::set<std::string> seen;
    auto axis=[](const J& v,double lo,double hi) {
        return v.is_number()&&v.get<double>()>=lo&&v.get<double>()<=hi;
    };
    for(const auto& a:actions) {
        if(!a.is_object()||a.size()!=2||!a.contains("value")||!a.contains("action")||
           !a.at("action").is_string()) invalid("actions");
        const auto name=a.at("action").get<std::string>();
        const auto& v=a.at("value");
        if(!seen.insert(name).second) invalid("actions.duplicate");
        if(name=="move"||name=="look") {
            const double limit=name=="look"?.35:1.;
            if(!v.is_array()||v.size()!=2||!axis(v[0],-limit,limit)||!axis(v[1],-limit,limit)||
               (name=="move"&&std::hypot(v[0].get<double>(),v[1].get<double>())>1.)) invalid(name);
        } else if(name=="jump"||name=="interact") {
            if(!v.is_boolean()) invalid(name);
#ifdef B3D_HAS_PLAY
        } else if(name=="ui") {
            if(actions.size()!=1||(v!="accept"&&v!="decline"&&v!="retry"&&v!="cancel"&&v!="pickup"))
                invalid(name);
        } else if(name=="ability") {
            if(v!="repair") invalid(name);
        } else if(name=="drive"||name=="brake"||name=="steer") {
            if(!axis(v,name=="brake"?0.:-1.,1.)) invalid(name);
#endif
        } else invalid("actions.action");
    }
}

void init_sim(J& w,const J& parameters) {
    w["generation"]=0;
    w["shared"]=J::object();
    if(w.value("profile","")=="platform") {live::initialize(w); return;}
#ifdef B3D_HAS_PLAY
    share(w["shared"],play::create_session({{"seed",w.at("seed")},{"world_id",w.at("world_id")}}));
#endif
#if defined(B3D_HAS_NPC) && defined(B3D_HAS_PHYSICS)
    if(parameters.value("enable_npc",true)) {
        J agents=J::array({{{"entity_id","harbor_guard"},{"position_m",{-12.,35.,0.}}}});
        auto& scene=w["npc_session"];
        scene={{"tick",w.at("tick")},{"seed",w.at("seed")},{"events",J::array()}};
        npc::init_session(scene,{{"npc",{{"agents",agents}}}});
#ifndef B3D_HAS_PLAY
        scene["npc"]["bodies"]=J::array({{{"entity_id","harbor"},{"position_m",{-8,32,-.5}},
                                           {"shape",{{"half_m",{8.,9.,.5}}}}}});
#endif
    }
#endif
#ifdef B3D_HAS_EFFECTS
    if(parameters.value("dock_enabled",false))
        w["dock"]={{"tick",w.at("tick")},{"seed",w.at("seed")},{"dock_enabled",true},
                   {"events",J::array()},{"position_m",{-14.,32.,0.}}};
#endif
    int n=parameters.value("dynamic_bodies",0);
    if(n<0||n>64) throw Error("RESOURCE_EXHAUSTED","At most 64 dynamic bodies per instance");
    if(!n) return;
#ifdef B3D_HAS_PHYSICS
    // 壓測區的浮球有各自的剛體與碰撞歷史。兩側擋板讓整段暖機與量測都保持運動。
    J bodies=J::array();
    for(int i=0;i<n;++i) {
        bodies.push_back({{"entity_id","buoy-"+std::to_string(i)},{"mode","dynamic"},
            {"position_m",{-14.+i*1.25,43.+i%8,0.}},{"velocity_mps",{0.,1.+.125*(i%4),0.}},
            {"restitution",1.},{"friction",0.},{"shape",{{"kind","sphere"},{"radius_m",.25}}}});
    }
    for(int side:{-1,1}) {
        bodies.push_back({{"entity_id",side<0?"south":"north"},{"position_m",{27.,47.+side*7.,0.}},
            {"restitution",1.},{"friction",0.},{"shape",{{"half_m",{43.,.2,1.}}}}});
    }
    w["physics"]=physics::configure({{"bodies",bodies},{"seed",w.at("seed")},{"gravity_mps2",{0.,0.,0.}}});
#else
    throw Error("CAPABILITY_UNAVAILABLE","Dynamic bodies require physics");
#endif
}

void add_player(J& w,const std::string& player) {
    if(w.at("players").contains(player)) return;
    if(w.contains("platform")) {
        w["players"][player]={{"player_id",player},{"entity_id",player},{"generation",1},
          {"position_m",w.at("platform").at("bodies")[0].at("position_m")},{"fuses",0}};
        return;
    }
#ifdef B3D_HAS_PLAY
    J s=play::create_session({{"seed",w.at("seed")},{"world_id",w.at("world_id")}});
    s["instance_id"]=w.at("instance_id");
    s["tick"]=w.at("tick");
    s.erase("npc");
    share(s,w.at("shared"));
#else
    J s={{"position_m",{-14.,32.,0.}},{"velocity_mps",{0.,0.,0.}},{"yaw_rad",0.},{"pitch_rad",0.},
        {"grounded",true},{"driving",false},{"fuses",0},{"rewards",0},{"stage","available"}};
#endif
    s["generation"]=w["generation"]=w.at("generation").get<Tick>()+1;
    s["entity_id"]=player;
    s["player_id"]=player;
    partition(s);
    w["players"][player]=std::move(s);
}

void remove_player(J& w,const std::string& player) {
    w["players"].erase(player);
    if(w.at("shared").value("driver","")==player) w["shared"]["driver"]="";
    if(w.at("key_owner")==player) w["key_owner"]="";
}

void step_bodies(J& state) {
#ifdef B3D_HAS_PHYSICS
    physics::step(state,J::array());
#else
    (void)state;
    throw Error("CAPABILITY_UNAVAILABLE","Missing dynamic body solver");
#endif
}

J step_sim(J& w,const J& actions,bool bodies) {
    J events=J::array();
    if(w.contains("platform")) {live::advance(w,actions);return events;}
    const Tick tick=w.at("tick");
    const std::string prefix=w.at("instance_id").get<std::string>()+"/"+std::to_string(tick)+"/";
    const bool key_available=w.at("key_owner")==""&&!w.value("key_removed",false)&&!w.contains("key_reservation");
#ifdef B3D_HAS_PLAY
    // 同一世界用同一種天候，避免逐玩家觸發來回切換。
    std::string weather="clear";
    for(auto& actor:w.at("players")) {
        if(actor.at("position_m")[0]>=256) {weather="rain";break;}
        if(actor.at("stage")!="available") weather="dusk";
    }
    if(w.at("shared").at("beacon")==true) weather="night";
#endif
    // nlohmann::json 的 object 依玩家 ID 排序，與封包抵達順序無關。
    const J neutral=J::array();
    for(auto& [id,s]:w["players"].items()) {
        if(s.value("frozen",false)) continue;
        if(s.contains("active_from_tick")) {
            if(tick<s.at("active_from_tick").get<Tick>()) continue;
            s.erase("active_from_tick");
        }
        auto emit=[&](J e) {
            e["event_id"]=prefix+std::to_string(events.size());
            e["player_id"]=id;
            e["tick"]=tick;
            events.push_back(std::move(e));
        };
        const auto found=actions.find(id);
        const auto& input=found==actions.end()?neutral:*found;
        bool pickup=false;
        auto interact=std::find_if(input.begin(),input.end(),[](const J& a) {
            return a.at("action")=="interact"&&a.at("value")==true;
        });
        if(interact!=input.end()) {
            pickup=key_available;
#ifdef B3D_HAS_PLAY
            pickup=pickup&&distance(s.at("position_m"),key_position)<2.5;
#else
            pickup=true;
#endif
        }
        // Ordinary movement can pass the immutable action array directly.
        J filtered;
        if(pickup) {
            filtered=input;
            filtered.erase(static_cast<size_t>(interact-input.begin()));
        }
        const auto& applied=pickup?filtered:input;
#ifdef B3D_HAS_PLAY
        share(s,w.at("shared"));
        // A transferred fuse belongs to its actor, not the destination's
        // warehouse stock. Do not overwrite a teammate's local reservation.
        const bool imported=s.contains("imported_fuse");
        if(imported) {s["fuse_owner"]=id;s["fuse_claimed"]=true;}
        s["fixed_weather"]=weather;
        s["tick"]=tick-1;
        play::tick(s,applied);
        if(imported) {
            if(s.at("fuses")==0) s.erase("imported_fuse");
            copy_fields(s,w.at("shared"),{"fuse_owner","fuse_claimed"});
        }
        share(w["shared"],s);
        for(const auto& e:s.at("events")) emit(e);
        s["event_log"].clear();
#else
        move(s,applied);
#endif
        partition(s);
        if(pickup) {
            auto reason=take_key(w,s);
            emit({{"type","interaction.resolved"},{"target","lighthouse_key"},
                  {"result",reason.empty()?"success":"rejected"},{"reason",reason}});
        }
    }
    if(bodies && w.contains("physics")) step_bodies(w.at("physics"));
#if defined(B3D_HAS_NPC) && defined(B3D_HAS_PHYSICS)
    if(w.contains("npc_session")) {
        auto& scene=w.at("npc_session");
#ifdef B3D_HAS_PLAY
        share(scene,w.at("shared"));
#endif
        auto& targets=scene["npc"]["targets"];
        targets=J::array();
        for(const auto& [id,s]:w.at("players").items())
            targets.push_back({{"entity_id",id},{"position_m",s.at("position_m")},{"category","player"}});
        scene["tick"]=tick;
        scene["events"]=J::array();
        npc::step_session(scene);
        for(auto& e:scene["events"]) {
            e["event_id"]=prefix+std::to_string(events.size());
            e["player_id"]="";
            events.push_back(e);
        }
    }
#endif
#ifdef B3D_HAS_EFFECTS
    if(w.contains("dock")) {
        auto& dock=w.at("dock");
        dock["tick"]=tick;
        dock["events"]=J::array();
        dock["position_m"]={-14.,32.,0.};
        constexpr Point marks[]={{-8.,29.,0.},{-6.,32.,0.},{-4.,32.,0.},{-2.,32.,0.}};
        double nearest=1.3;
        for(const auto& s:w.at("players")) {
            if(s.value("frozen",false)) continue;
            auto pos=s.at("position_m").get<Point>();
            for(const auto& mark:marks) {
                double d=distance(pos,mark);
                if(d<nearest) {nearest=d;dock["position_m"]=pos;}
            }
        }
        effects::dock_tick(dock);
    }
#endif
    return events;
}

namespace {
J body_view(const J& b) {
    J item={{"generation",1}};
    copy_fields(item,b,{"entity_id","position_m","velocity_mps","yaw_rad"});
    return item;
}
}
J common_bodies(const J& w) {
    if(!w.contains("physics")) return nullptr;
    std::vector<Point> eyes;
    eyes.reserve(w.at("players").size());
    for(const auto& p:w.at("players")) eyes.push_back(p.at("position_m").get<Point>());
    J all=J::object();
    for(auto& b:w.at("physics").at("bodies")) {
        if(b.at("mode")!="dynamic") continue;
        const Point center=b.at("position_m").get<Point>();
        // Never include a shared body if a recipient would not see it.
        for(const auto& eye:eyes)
            if(!(distance(eye,center)<=128.)) return nullptr;
        all[b.at("entity_id").get<std::string>()]=body_view(b);
    }
    return all;
}
bool common_visibility(const J& w,const J& view) {
    for(const auto& p:w.at("players")) {
        const Point eye=p.at("position_m").get<Point>();
        if(view.contains("key_position_m")&&!(distance(eye,key_position)<=128.)) return false;
        for(auto group:{"players","npcs"}) if(view.contains(group))
            for(const auto& item:view.at(group))
                if(!(distance(eye,item.at("position_m"))<=128.)) return false;
    }
    return true;
}
void add_private_fields(J& item,const J& w,const std::string& id) {
    const auto& s=w.at("players").at(id);
    copy_fields(item,s,{"stage","rewards","dialogue","repair_ticks"});
    item["inventory"]={{"lighthouse_key",w.at("key_owner")==id},{"fuses",s.at("fuses")}};
}
J visible(const J& w,const std::string& player,bool include_bodies) {
    J view={{"players",J::object()}};
    copy_fields(view,w,{"tick","instance_id","world_id","key_owner","key_removed"});
    copy_fields(view,w.at("shared"),{"warehouse_open","tower_open","beacon","weather","car_position_m","car_yaw"});
    const bool local=!player.empty()&&w.at("players").contains(player);
    if(!player.empty()&&!local) throw Error("PERMISSION_DENIED","Unknown player");
    Point eye=local?w.at("players").at(player).at("position_m").get<Point>():Point{};
    auto near=[&](const J& s) {return !local||distance(eye,s.at("position_m"))<=128.;};
    if(w.at("key_owner")==""&&!w.value("key_removed",false)&&!w.contains("key_reservation")&&(!local||distance(eye,key_position)<=128.))
        view["key_position_m"]=key_position;
    for(const auto& [id,s]:w.at("players").items()) {
        if(!near(s)) continue;
        auto& p=view["players"][id];
        copy_fields(p,s,{"entity_id","generation","position_m","velocity_mps","yaw_rad","pitch_rad",
                         "grounded","driving","partition","partition_id","support_id","animation_phase","active_from_tick"});
        if(id==player&&local) add_private_fields(p,w,id);
    }
    if(include_bodies&&w.contains("physics")) for(const auto& b:w.at("physics").at("bodies")) {
        if(b.at("mode")!="dynamic"||!near(b)) continue;
        view["bodies"][b.at("entity_id").get<std::string>()]=body_view(b);
    }
    if(w.contains("npc_session")) for(const auto& [id,s]:w.at("npc_session").at("npc").at("actors").items()) {
        if(!near(s)) continue;
        auto& item=view["npcs"][id];
        copy_fields(item,s,{"entity_id","position_m","velocity_mps","generation"});
    }
    if(w.contains("dock")&&w.at("dock").contains("effects"))
        copy_fields(view["effects"],w.at("dock").at("effects"),{"digest","tick","stage","events"});
    if(w.contains("platform")) live::project(w,view);
    return view;
}
}
