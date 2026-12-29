#include "quest.hpp"
#include "island.hpp"
#include "walk.hpp"
#include "graph/graph.hpp"
#include "physics/character.hpp"
#include "physics/vehicle.hpp"
#include "physics/query.hpp"
#include "physics/ccd.hpp"
#ifdef B3D_HAS_WORLD
#include "world/module.hpp"
#include "world/environment.hpp"
#endif
#include <cmath>
#include <numbers>

namespace b3d::play {
using namespace physics;
namespace {
constexpr V gravity{0,0,-9.81};
constexpr V foot_to_center{0,0,.9};
constexpr V start{-14,32,0};
constexpr V hub{0,32,0};
constexpr double tau=2*std::numbers::pi;

// 海島的座標與速度有界。兩端均禁用浮點收縮，固定先各自平方、再相加開根號，
// 避免不同 C 執行庫的 hypot 在同一向量上產生不同的最後一位。
double planar_length(V v) {
    const double xx=v.x*v.x;
    const double yy=v.y*v.y;
    return std::sqrt(xx+yy);
}

void event(J& s,std::string type,std::string target,std::string result="success",std::string reason="") {
    auto& events=s.at("events");
    const auto now=s.at("tick").get<Tick>();
    std::string key=s.at("player_id").get<std::string>()+"/"+std::to_string(now)+"/"+std::to_string(events.size());
    J e={{"event_id",key},{"tick",now},{"player_id",s.at("player_id")},{"type",type},{"target",target},
         {"result",result},{"reason",reason},{"position_m",s.at("position_m")}};
    if(s.value("input_seq",Tick{})>0) e["input_seq"]=s.at("input_seq");
    events.push_back(std::move(e));
    if(!reason.empty()) {
        s["hint"]=reason;
        s["hint_until"]=now+100;
    }
}

void landmark(J& s,const std::string& id) {
    for(const auto& point:s.at("landmarks")) if(point.at("id")==id) return;
    s["landmarks"].push_back({{"id",id},{"tick",s.at("tick")},{"speed_mps",s.at("speed_mps")}});
    event(s,"landmark.reached",id);
}

void phase(J& s,const std::string& stage) {
    s["stage"]=stage;
    event(s,"quest.changed","island.relight",stage);
}

Body walker(V foot) {
    Body b;
    b.kind="capsule"; b.radius=.3; b.half_height=.6;
    b.mode="kinematic"; b.controller="character";
    b.body_id=b.entity_id="walker";
    b.p=foot+foot_to_center;
    return b;
}

// 使用和畫面同一份門片與牆體。互動代理只進入射線清單，不推擠角色。
std::string target(const J& s) {
    if(s.at("driving")) return "car";
    auto all=island_bodies(s);
    auto proxy=[&](const char* id,V center,V half) {
        auto& b=all.emplace_back();
        b.body_id=b.entity_id=id; b.p=center; b.half=half;
    };
    proxy("keeper",{-12.5,32,1.05},{.25,.4,.85});
    if(!s.at("fuse_claimed")) proxy("fuse",{-5.6,32,1.51},{.18,.23,.31});
    const double pitch=s.at("pitch_rad");
    const V eye=s.at("position_m").get<V>()+V{0,0,1.55};
    auto forward=rotate({std::cos(pitch),0,std::sin(pitch)},s.at("yaw_rad"));
    auto hit=raycast(all,eye,forward,2.);
    if(!hit) return {};
    auto id=hit->body->entity_id;
    if((id=="warehouse_door"&&s.at("warehouse_open")==true)||
       (id=="tower_door"&&s.at("tower_open")==true)) return {};
    if(id=="fuse" && hit->t_m>1.05) return {};
    for(auto valid:{"keeper","fuse","warehouse_door","tower_door","car","panel"})
        if(id==valid) return id;
    return {};
}

J guidance(const J& s) {
    const V p=s.at("position_m"), car=s.at("car_position_m");
    const auto& stage=s.at("stage");
    auto marker=[&](const char* id,V dest) {
        V d=dest-p;
        return J{{"id",id},{"distance",planar_length(d)},
                 {"bearing",std::remainder(std::atan2(d.y,d.x)-s.at("yaw_rad").get<double>(),tau)}};
    };
    if(s.at("driving")) return s.at("beacon")?marker("harbor",hub):marker("tower_parking",{600,32,0});
    if(stage=="available") return marker("keeper",{-12.5,32,0});
    if(stage=="accepted") {
        if(!s.at("warehouse_open")) return marker("warehouse_door",door_center(s,"warehouse_door"));
        return marker("fuse",{-5.6,32,0});
    }
    if(stage=="completed") return s.at("returned")?marker("harbor",hub):marker("car",car);
    if(p.x<585) return marker("car",car);
    if(!s.at("tower_open")) return marker("tower_door",door_center(s,"tower_door"));
    return marker("panel",{608,32,.6});
}

void nearby(Bodies& all,V p) {
    std::erase_if(all,[p](const Body& b){
        V d=b.center()-p;
        return std::abs(d.x)>b.half.x+5 || std::abs(d.y)>b.half.y+5;
    });
}

void walk(J& s,const J& input) {
    Body b=walker(s.at("position_m"));
    auto all=island_bodies(s);
    nearby(all,b.p);
    b.v=s.at("velocity_mps").get<V>();
    b.control=s.at("walk_control");
    if(input.contains("look")) {
        const auto& look=input.at("look");
        s["yaw_rad"]=std::remainder(s.at("yaw_rad").get<double>()+look[0].get<double>(),tau);
        s["pitch_rad"]=std::clamp(s.at("pitch_rad").get<double>()+look[1].get<double>(),-1.42,1.42);
    }
    constexpr double walk_speed=4.;
    b.settings["speed_mps"]=walk_speed;
    J intent={{"jump",input.value("jump",false)}};
    V drive{};
    double commanded_speed=0.;
    if(input.contains("move")) {
        const auto& move=input.at("move");
        V local={move[1],-move[0].get<double>(),0};
        const auto [c,sn]=walk_basis(s.at("yaw_rad"));
        V v={local.x*c-local.y*sn,local.x*sn+local.y*c,0};
        intent["move"]={v.x,v.y};
        drive=v*walk_speed;
        commanded_speed=planar_length(local)*walk_speed;
    }
    character(b,all,intent,gravity,s.at("tick"));
    s["walk_control"]=b.control;
    s["grounded"]=b.control.at("grounded");
    s["blocked"]=b.control.at("blocked_by")!="" && input.contains("move");
    s["position_m"]=b.p-foot_to_center;
    s["velocity_mps"]=b.v;
    // 未受碰撞或移動平台影響時，旋轉保留操作量的長度。其餘情況取解算後速度。
    s["speed_mps"]=(b.v.x==drive.x && b.v.y==drive.y)?commanded_speed:planar_length(b.v);
    if(b.control.at("jumped")) event(s,"character.jumped","walker");
    if(b.control.at("stepped")) event(s,"character.stepped",b.control.value("support_id",J()).is_string()?b.control.at("support_id").get<std::string>():"");
    if(s.at("tower_open") && b.p.x>605.12 && b.p.x<610 && std::abs(b.p.y-32)<2.35 && s.at("grounded"))
        landmark(s,"tower_entry");
}

void drive(J& s,const J& input) {
    Body b;
    b.controller="vehicle"; b.mode="dynamic"; b.mass=1200; b.inertia={310,1250,1550};
    b.body_id=b.entity_id="car"; b.half={1.75,.85,.25};
    const V prev=s.at("car_position_m");
    b.p=prev+V{0,0,.55};
    b.v=s.at("car_velocity").get<V>(); b.w=s.at("car_angular").get<V>();
    b.yaw=s.at("car_yaw"); b.control=s.at("car_control");
    auto all=island_bodies(s,false);
    nearby(all,b.p);
    vehicle(b,all,input,gravity,s.at("tick"));
    b.v+=gravity*dt;
    double elapsed=dt;
    for(const auto& obstacle:all)
        if(auto h=sweep(b,obstacle,dt)) elapsed=std::min(elapsed,h->time);
    b.p+=b.v*elapsed;
    b.yaw=std::remainder(b.yaw+b.w.z*elapsed,tau);
    s["blocked"]=elapsed<dt;
    if(elapsed<dt) {
        b.v={}; b.w={}; b.control.erase("wheels");
    }
    s["car_velocity"]=b.v; s["car_angular"]=b.w;
    s["car_control"]=std::move(b.control);
    s["grounded"]=s.at("car_control").at("grounded");
    s["braking"]=input.value("brake",0.)>.1;
    s["car_yaw"]=s["yaw_rad"]=b.yaw;
    s["car_position_m"]=s["position_m"]=b.p-V{0,0,.55};
    s["speed_mps"]=dot(b.v,rotate({1,0,0},b.yaw));
    s["velocity_mps"]=b.v;
    for(int boundary:{256,512}) {
        if((prev.x<boundary)!=(b.p.x<boundary)) event(s,"region.crossed",std::to_string(boundary),"ready");
    }
    if(prev.x<300 && b.p.x>=300) landmark(s,"city");
}

// 角色由座位移至車側，先檢查掃掠，再確認落腳高度及淨空。
bool safe(const Bodies& all,V origin,V dest) {
    Body probe=walker(origin+V{0,0,.01});
    probe.v=dest-origin;
    for(const auto& b:all) if(sweep(probe,b,1.)) return false;
    probe=walker(dest+V{0,0,.01});
    for(const auto& b:all) if(sweep(probe,b,0,128,true)) return false;
    auto ground=raycast(all,dest+V{0,0,.15},{0,0,-1},.151);
    return ground && ground->normal.z>.7 && ground->body->support;
}

void park(J& s,V foot) {
    // A walker can retry while another player drives the shared car.
    if(s.at("driver")==s.at("player_id")) {
        s["driver"]="";
        s["car_velocity"]=s["car_angular"]=V{};
        s["car_control"]=J::object();
    }
    s["driving"]=false;
    s["velocity_mps"]=V{};
    s["walk_control"]=J::object();
    s["position_m"]=foot; s["grounded"]=true;
    s["speed_mps"]=0.; s["pitch_rad"]=0.; s["braking"]=true;
}

void seat(J& s) {
    const V p=s.at("car_position_m");
    auto reject=[&](const char* why){event(s,"interaction.resolved","car","rejected",why);};
    if(!s.at("driving")) {
        if(s.at("driver")!="") return reject("seat_occupied");
        if(s.at("stage")!="equipped" && s.at("stage")!="completed") return reject("fuse_required");
        s["parking"]=p;
        s["driving"]=true; s["driver"]=s.at("player_id");
        s["position_m"]=p; s["yaw_rad"]=s.at("car_yaw"); s["pitch_rad"]=0.;
        s["speed_mps"]=0.; s["velocity_mps"]=V{};
        s["blocked"]=false;
        event(s,"interaction.resolved","car","success","entered");
        return;
    }
    if(norm(s.at("car_velocity").get<V>())>.5) return reject("vehicle_moving");
    auto all=island_bodies(s,false);
    for(double side:{1.,-1.}) {
        V exit=p+rotate({.5,side*1.6,0},s.at("car_yaw"));
        exit.z=0;
        if(s.at("blocked_exits") || !safe(all,p,exit)) continue;
        park(s,exit);
        s["checkpoint"]=exit;
        event(s,"interaction.resolved","car","success","exited");
        if(std::abs(p.x-600)<8) landmark(s,"tower_parking");
        if(std::abs(p.x)<5 && s.at("beacon")) {
            s["returned"]=true;
            landmark(s,"harbor");
        }
        return;
    }
    reject("unsafe_exit");
}

void interrupt(J& s,const char* reason) {
    if(s.at("stage")!="repairing") return;
    s["reserved"]=false; s["repair_ticks"]=0;
    phase(s,"equipped");
    event(s,"ability.resolved","panel","cancelled",reason);
}

void repair(J& s,const std::string& aim,bool start_repair,bool cancel) {
    const auto now=s.at("tick").get<Tick>();
    const bool has=s.at("fuses")==1 && s.at("fuse_owner")==s.at("player_id");
    const bool valid=aim=="panel" && s.at("grounded") && !s.at("driving") && has;
    if(s.at("stage")=="repairing") {
        if(cancel || !valid || !s.at("reserved")) return interrupt(s,cancel?"cancelled":"lost_target");
        const auto elapsed=now-s.at("repair_start").get<Tick>();
        s["repair_ticks"]=elapsed;
        if(elapsed<s.at("repair_duration").get<Tick>()) return;
        if(s.at("beacon") || s.at("reward_key")!="") return interrupt(s,"already_completed");
        s["reserved"]=false; s["fuses"]=0; s["fuse_owner"]="";
        s["beacon"]=true; s["cooldown_until"]=now+300;
        s["reward_key"]="island.relight/repair"; s["rewards"]=1;
        event(s,"ability.resolved","panel","success","beacon_on");
        phase(s,"completed");
        landmark(s,"completed");
        return;
    }
    if(!start_repair) return;
    auto fail=[&](std::string reason){event(s,"ability.resolved","panel","rejected",reason);};
    if(s.at("beacon") || s.at("stage")=="completed") return fail("already_completed");
    if(aim!="panel") return fail("no_target");
    if(!s.at("grounded")) return fail("ground_required");
    auto decision=graph::repair(has,s.value("graph",J()));
    if(!decision.at("allowed")) return fail(decision.value("hint","fuse_required"));
    if(!valid || s.at("stage")!="equipped") return fail("fuse_required");
    s["reserved"]=true; s["repair_ticks"]=0;
    s["repair_start"]=now; s["repair_duration"]=decision.at("duration_ticks");
    phase(s,"repairing");
    event(s,"ability.resolved","panel","started");
}

void interact(J& s,const J& input) {
    const auto ui=input.value("ui","");
    const bool tap=input.value("interact",false),cast=input.value("ability","")=="repair";
    if(!tap && !cast && ui.empty() && s.at("stage")!="repairing") return;
    auto aim=target(s);
    auto reject=[&](const char* why){event(s,"interaction.resolved",aim,"rejected",why);};
    if(s.at("stage")=="repairing" || cast || (tap && aim=="panel"))
        return repair(s,aim,cast||tap,ui=="cancel");
    if(s.at("dialogue")) {
        if(ui!="accept" && ui!="decline") return;
        s["dialogue"]=false;
        if(aim!="keeper") return reject("lost_target");
        if(ui=="accept" && s.at("stage")=="available") {
            phase(s,"accepted");
            landmark(s,"accepted");
        }
        event(s,"interaction.resolved",aim,"success",ui);
        return;
    }
    if(ui=="pickup" && aim!="fuse") {
        event(s,"interaction.resolved","fuse","rejected",aim=="warehouse_door"?"occluded":"no_target");
        return;
    }
    if(!tap && ui!="pickup") return;
    if(aim=="car") return seat(s);
    if(aim=="keeper" && s.at("stage")=="available") s["dialogue"]=true;
    else if(aim=="warehouse_door") {
        if(s.at("sealed_door")) return reject("door_sealed");
        s["warehouse_open"]=true;
    } else if(aim=="tower_door") s["tower_open"]=true;
    else if(aim=="fuse") {
        if(s.at("fuse_claimed")) return reject("already_claimed");
        if(s.at("stage")!="accepted") return reject("quest_required");
        s["fuse_owner"]=s.at("player_id"); s["fuse_claimed"]=true; s["fuses"]=1;
        s["checkpoint"]=s.at("position_m");
        phase(s,"equipped");
        landmark(s,"fuse");
    } else return reject("no_target");
    event(s,"interaction.resolved",aim);
}

void retry(J& s,bool submerged) {
    V dest=s.at("checkpoint");
    const auto all=island_bodies(s,true);
    if(!safe(all,dest,dest)) throw Error("REVISION_CONFLICT","No safe checkpoint",{{"reason","unsafe_checkpoint"},{"position_m",dest}});
    interrupt(s,"retry");
    if(s.at("driving")) {
        s["car_position_m"]=s.at("parking"); s["car_yaw"]=0.;
    }
    park(s,dest);
    s["dialogue"]=false; s["blocked"]=false; s["yaw_rad"]=0.;
    event(s,"checkpoint.restored","walker","success",submerged?"water":"retry");
}

void weather(J& s) {
    double x=s.at("position_m")[0];
    std::string next="clear";
    if(s.at("beacon")) next="night";
    else if(x>=256) next="rain";
    else if(s.at("stage")!="available") next="dusk";
#ifdef B3D_HAS_WORLD
    if(s.contains("stream_instance_id") || s.contains("environment")) {
        const auto config=s.value("environment",J{{"start_hour",12},{"time_scale",240}});
        auto sky=world::weather(world::normalize(s.at("position_m")),s.at("tick").get<Tick>(),
                                config,s.value("seed",Tick{42}));
        const auto sun=sky.at("sun_direction").at(2).get<double>();
        next=sky.at("rain_mm_h")>.1?"rain":sun<0.?"night":sun<.25?"dusk":"clear";
        s["climate"]=std::move(sky);
    }
#endif
    if(s.at("fixed_weather")!="") next=s.at("fixed_weather").get<std::string>();
    if(s.at("weather")!=next) {
        s["weather"]=next;
        event(s,"weather.changed",next);
    }
    auto level=s.at("daylight").get<double>();
    auto goal=next=="night"?.37:next=="rain"?.52:next=="dusk"?.77:1.;
#ifdef B3D_HAS_WORLD
    if(s.contains("climate") && s.at("fixed_weather")=="")
        goal=.37+.63*std::clamp(s.at("climate").at("illuminance_lux").get<double>()/80000.,0.,1.);
#endif
    s["daylight"]=level+std::clamp(goal-level,-.002,.002);
}
}

void quest_init(J& s,const J& p) {
    auto fixed=p.value("weather","");
    if(fixed!="" && fixed!="clear" && fixed!="rain" && fixed!="night" && fixed!="dusk")
        throw Error("INVALID_ARGUMENT","Unknown weather",{{"field","weather"}});
    s.update(J{{"position_m",start},{"velocity_mps",V{}},{"yaw_rad",0.},{"pitch_rad",0.},{"grounded",true},
               {"walk_control",J::object()},{"driving",false},{"driver",""},{"speed_mps",0.},{"stage","available"},
               {"car_position_m",hub},{"car_yaw",0.},{"car_control",J::object()},{"car_velocity",V{}},{"car_angular",V{}},
               {"landmarks",J::array()},{"checkpoint",start},{"parking",hub},{"blocked",false},{"returned",false},
               {"warehouse_open",false},{"tower_open",false},{"fuse_claimed",false},{"fuse_owner",""},{"fuses",0},
               {"rewards",0},{"reward_key",""},{"beacon",false},{"dialogue",false},{"reserved",false},
               {"repair_ticks",0},{"repair_duration",120},{"cooldown_until",0},{"hint",""},{"hint_until",0},
               {"sealed_door",p.value("sealed_door",false)},{"blocked_exits",p.value("blocked_exits",false)},
               {"fixed_weather",p.value("weather","")},{"weather","clear"},{"daylight",1.}});
    weather(s);
}

void quest_step(J& s,const J& actions) {
    J input=J::object();
    for(const auto& a:actions) input[a.at("action").get<std::string>()]=a.at("value");
    if(input.value("ui","")=="retry") return retry(s,false);
    if(s.at("driving")) drive(s,input);
    else walk(s,input);
    if(s.at("position_m")[2]<-1.) retry(s,true);
    else interact(s,input);
    weather(s);
}

J quest_observe(const J& s) {
    J o={{"marker",guidance(s)},{"target",target(s)},{"quest_id","island.relight"},{"ability_id","repair"},
         {"hint",s.at("tick")<s.at("hint_until")?s.at("hint"):J("")}};
    for(auto key:{"blocked","returned","warehouse_open","tower_open","repair_duration","reserved","cooldown_until",
                  "landmarks","position_m","yaw_rad","pitch_rad","grounded","driving","speed_mps","stage","fuses",
                  "rewards","beacon","weather","dialogue","repair_ticks","tick"})
        o[key]=s.at(key);
    return o;
}
}
