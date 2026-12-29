#include "module.hpp"
#include "steer.hpp"
#include "nav.hpp"
#include "lod.hpp"
#include "physics/query.hpp"
#include <future>
#include <numbers>
#include <optional>
#include <set>
#ifdef B3D_HAS_PHYSICS
#include "play/npc_intent.hpp"
#ifdef B3D_HAS_PLAY
#include "play/island.hpp"
#endif
#endif

namespace b3d::npc {
using physics::V;
void init_session(J& session,const J& p) {
    if(!p.contains("npc")) return;
    auto config=p.at("npc");
    J state={{"plan",compile_graph(config)},{"actors",J::object()},{"groups",J::object()},
        {"seed",session.value("seed",42ULL)},{"steer_module",config.value("steer_module","sample.v1")}};
    for(auto k:{"targets","bodies","partitions","workers","blocked_passages","ready_cells","blocked_ids"})
        if(config.contains(k)) state[k]=config.at(k);
    for(auto a:config.value("agents",J::array())) {
        auto id=a.at("entity_id").get<std::string>();
        if(id.empty()||state.at("actors").contains(id)) throw Error("INVALID_ARGUMENT","Duplicate NPC");
        a["position_m"]=a.value("position_m",V{});
        a["velocity_mps"]=V{};
        a["active"]=true;
        a["blackboard"]=J::object();
        a["group_id"]=a.value("group_id","default");
        if(a.contains("goal")) a["manual_goal"]=a.at("goal");
        state["actors"][id]=std::move(a);
    }
    session["npc"]=std::move(state);
}
#ifdef B3D_HAS_PHYSICS
namespace {
void perceive(const J& state,const J& world,const J& targets,J& a,Tick tick) {
    auto& profile=state.at("plan").at("profile");
    auto& board=a.at("blackboard");
    const auto id=a.at("entity_id").get<std::string>();
    const V pos=a.at("position_m"),eye=pos+V{0,0,1.4};
    const auto facing=physics::rotate({1,0,0},a.value("yaw_rad",0.));
    const auto cone=std::cos(profile.value("fov_deg",180.)*std::numbers::pi/360.);
    auto rays=profile.at("ray_budget").get<int>();
    J best={{"status","none"},{"tick",tick}},samples=J::array();
    int bestScore=-1;
    const auto last=a.value("memory",J::object());
    for(const auto& [target,t]:targets.items()) {
        if(t.value("category","player")!=profile.value("category","player")||target==id) continue;
        V aim=t.at("position_m"),d=aim-pos;
        double distance=norm(d);
        if(distance>profile.value("range_m",30.)||dot(facing,unit(d))<cone-1e-9) continue;
        J sample={{"entity_id",target},{"origin_m",eye},{"tick",tick},{"status","unknown"}};
        if(rays-->0&&distance>1e-9) {
            J q={{"query_id",id},{"kind","ray"},{"mode","closest"},{"origin_m",eye},
                {"direction",unit(d)},{"t_min_m",0},{"t_max_m",distance}};
            auto hit=physics::query(world,{{"channel","sight"},{"tick",tick},{"exclude",{id,target}},
                {"queries",J::array({q})}}).at("results").at(0);
            if(hit.at("complete")==true) {
                if(hit.at("hit")==true||!hit.at("initial_inside").empty()) {
                    sample["status"]="blocked";
                    sample["blocker"]=hit.at("initial_inside").empty()?hit.at("hits").at(0).at("entity_id"):
                        hit.at("initial_inside").at(0).at("entity_id");
                } else {
                    sample["status"]="visible";
                    sample["position_m"]=aim;
                    sample["end_m"]=eye+d;
                    sample["expires"]=tick+profile.at("memory_ticks").get<Tick>();
                    auto score=std::max(0,100000-static_cast<int>(std::min(100000.,distance*1000)))+
                        (last.value("entity_id","")==target?profile.at("switch_margin").get<int>():0);
                    sample["score"]=score;
                    if(score>bestScore) {bestScore=score;best=sample;}
                }
            }
        }
        samples.push_back(sample);
    }
    if(bestScore<0&&!samples.empty()) best=samples.front();
    a["samples"]=samples;
    a["sample"]=best;
    board["world.visible"]=bestScore>=0;
    board["world.in_range"]=bestScore>=0&&norm(best.at("position_m").get<V>()-pos)<=a.value("reach_m",1.5);
    board["world.heard"]=false;
    if(bestScore>=0) a["memory"]=best;
    else {
        if(last.value("expires",Tick{})<=tick) a.erase("memory");
        for(const auto& e:state.value("stimuli",J::array())) {
            if(e.value("tick",tick)!=tick||norm(e.at("position_m").get<V>()-pos)>e.at("range_m").get<double>()) continue;
            board["world.heard"]=true;
            if(!a.contains("memory")) a["memory"]={{"position_m",e.at("position_m")},{"status","heard"},
                {"expires",tick+profile.at("memory_ticks").get<Tick>()}};
        }
    }
    if(a.contains("manual_goal")) a["goal"]=a.at("manual_goal");
    else if(a.contains("memory")) a["goal"]=a.at("memory").at("position_m");
    else a.erase("goal");
}
V desired(const J& s,J& a,Tick tick) {
    const auto i=a.value("intent",J::object());
    if(i.value("action","")!="move"||tick>=i.value("expires",Tick{})||!a.contains("goal")) return {};
    if(!a.contains("manual_goal")&&a.contains("sample")&&a.at("sample").at("status")=="unknown") return {};
    auto pos=a.at("position_m").get<V>();
    auto goal=a.at("goal");
    V dest=goal.is_object()?goal.at("position_m").get<V>():goal.get<V>();
    if(s.contains("nav")&&a.contains("cell_id")&&goal.is_object()) {
        J path={{"tick",tick},{"start",{{"cell_id",a.at("cell_id")},{"position_m",pos}}},
            {"goal",goal},{"profile_digest",s.at("nav").at("profile_digest")},
            {"expansion_budget",s.at("plan").at("profile").at("expansion_budget")}};
        for(auto k:{"ready_cells","blocked_ids"}) if(s.contains(k)) path[k]=s.at(k);
        auto route=find_path(s,path);
        a["route"]=route;
        if(route.at("status")!="complete"&&route.at("status")!="partial") return {};
        dest=pos;
        const auto& corners=route.at("corners");
        if(route.at("status")=="complete") dest=goal.at("position_m");
        for(size_t j=1;j<corners.size();++j) {
            if(j+1==corners.size()&&route.at("status")=="complete") break;
            auto point=corners.at(j).get<V>();
            if(norm(point-pos)>.1) {dest=point;break;}
        }
    }
    V delta=dest-pos; delta.z=0;
    return unit(delta)*std::min(a.value("speed_mps",2.),norm(delta)*60);
}
}
#endif
static void step_frame(J& s,LodPool* resident) {
    if(!s.contains("npc")) return;
#ifndef B3D_HAS_PHYSICS
    throw Error("CAPABILITY_UNAVAILABLE","NPC motion requires physics");
#else
    const Tick now=s.at("tick");
    auto& state=s.at("npc");
    J targets=J::object();
    if(state.contains("targets")) {
        for(auto& t:state.at("targets")) targets[t.at("entity_id").get<std::string>()]=t;
    } else if(s.contains("position_m")) targets[s.value("player_id","p1")]={{"position_m",s.at("position_m")}};
    if(state.contains("lod")) {
        J params=state.value("lod_input",J::object());
        params["tick"]=now;
        if(!params.contains("sources")) {
            params["sources"]=J::array();
            for(auto& t:targets) params["sources"].push_back(t);
        }
        for(auto& [id,a]:state.at("actors").items()) {
            if(!state.at("lod").at("members").contains(id)) continue;
            if(a.value("level","near")!="far") params["positions"][id]=a.at("position_m");
            if(a.contains("passage")&&a.at("passage").value("inside",false)) params["urgent_ids"].push_back(id);
        }
        state["lod_result"]=resident?resident->step(params):lod_step(state,params);
        for(auto& [id,a]:state.at("actors").items()) {
            auto& pool=state.at("lod").at("members");
            if(!pool.contains(id)) continue;
            const auto& m=pool.at(id);
            if(m.at("level")=="far"||a.value("level","near")=="far") {
                a["position_m"]=m.at("position_m");
                a["velocity_mps"]=V{};
                for(auto k:{"next","stack","intent","control"}) a.erase(k);
            }
            a["level"]=m.at("level");
            a["reason"]=m.at("reason");
        }
    }
    if(state.at("actors").empty()) return;
    auto solids=state.value("bodies",J::array());
#ifdef B3D_HAS_PLAY
    if(s.contains("warehouse_open")&&s.contains("tower_open"))
        for(auto& b:play::island_bodies(s)) solids.push_back({{"entity_id",b.entity_id},{"position_m",b.p},
            {"yaw_rad",b.yaw},{"shape",{{"half_m",b.half}}}});
    else
#endif
        solids.push_back({{"entity_id","terrain"},{"position_m",{0,0,-.5}},{"shape",{{"half_m",{10000,10000,.5}}}}});
    physics::Bodies scene;
    for(auto& b:solids) scene.push_back(physics::parse_body(b));
    J world={{"tick",now},{"bodies",solids},{"partitions",state.value("partitions",J::array())},
             {"channels",{{"sight",J::object()}}}};
    std::vector<J> actors;
    for(const auto& a:state.at("actors")) {
        if(a.value("level","near")=="far") continue;
        actors.push_back(a);
        auto obstacle=play::npc_body(a);
        obstacle.v={}; // 同一輪的角色快照是固定障礙，實際速度留給仲裁參考。
        scene.push_back(std::move(obstacle));
    }
    if(actors.empty()) return;
    const auto& snap=std::as_const(state);
    const auto workers=std::min(actors.size(),std::clamp(state.value("workers",1u),1u,16u)*size_t(1));
    std::vector<std::future<void>> tasks;
    auto run=[&](size_t k) {
        for(size_t j=k;j<actors.size();j+=workers) {
            auto& a=actors[j];
            if(!a.at("active").get<bool>()||!a.value("alive",true)||a.value("scripted",false)||!a.value("authorized",true)) {
                for(auto key:{"stack","intent","route"}) a.erase(key);
                continue;
            }
            auto group=a.at("group_id").get<std::string>();
            if(snap.at("groups").contains(group)) a.at("blackboard").update(snap.at("groups").at(group));
            const bool expired=a.contains("memory")&&a.at("memory").at("expires").get<Tick>()<=now;
            if(expired||a.value("next",Tick{})<=now||a.value("hit",false)||snap.contains("stimuli")) {
                if(a.value("hit",false)) {
                    a.erase("stack"); a.erase("intent"); a.erase("hit");
                }
                perceive(snap,world,targets,a,now);
                auto seq=a.value("sequence",Tick{})+1;
                a["sequence"]=seq;
                a["random_stream"]=sha256(J::array({snap.at("seed"),a.at("entity_id"),"decide",seq}).dump());
                decide(snap,a,now);
                a["next"]=now+(a.contains("level")&&snap.contains("lod")?
                    snap.at("lod").at("periods").at(a.at("level")=="near"?0:1).get<Tick>():
                    snap.at("plan").at("profile").at("period").get<Tick>());
            }
        }
    };
    for(size_t i=1;i<workers;++i) tasks.emplace_back(std::async(std::launch::async,run,i));
    run(0);
    for(auto& task:tasks) task.get();
    state.erase("stimuli");
    J inputs=J::array();
    for(auto& a:actors) {
        auto id=a.at("entity_id").get<std::string>();
        if(a.contains("group_pending")) {
            auto group=a.at("group_id").get<std::string>();
            for(auto& [k,v]:a.at("group_pending").items()) state["groups"][group][k]=v;
            a.erase("group_pending");
        }
        J input={{"entity_id",id},{"position_m",a.at("position_m")},{"velocity_mps",a.at("velocity_mps")},
            {"desired_mps",desired(state,a,now)}};
        if(a.contains("control")&&a.at("control").contains("applied_delta"))
            input["feedback"]=play::npc_feedback(a.at("control"));
        for(auto k:{"max_speed_mps","turn_radps","acceleration_mps2","waiting_m"})
            if(a.contains(k)) input[k]=a.at(k);
        if(a.contains("passage")&&a.at("passage").contains("min_m")&&a.at("passage").contains("max_m")) {
            auto& gate=a.at("passage");
            const V lo=gate.at("min_m"),hi=gate.at("max_m"),point=a.at("position_m");
            const bool inside=point.x>=lo.x&&point.x<=hi.x&&point.y>=lo.y&&point.y<=hi.y;
            if(gate.value("inside",false)&&!inside) gate["exited"]=true;
            gate["inside"]=inside;
        }
        if(a.contains("passage")&&(a.contains("intent")||a.at("passage").value("inside",false))) input["passage"]=a.at("passage");
        inputs.push_back(input);
        state["actors"][id]=std::move(a);
    }
    auto velocities=steer(state,{{"tick",now},{"agents",inputs},{"steer_module",state.at("steer_module")},
        {"blocked_passages",state.value("blocked_passages",J::array())}});
    for(auto& velocity:velocities.at("items")) {
        auto& a=state["actors"].at(velocity.at("entity_id").get<std::string>());
        a["steering"]=velocity;
        play::apply_npc_intent(s,a,velocity,scene);
    }
#endif
}
void step_session(J& session) {
    step_frame(session,nullptr);
}
void advance_session(J& session,Tick end,J& event_log) {
    auto& state=session.at("npc");
    std::optional<LodPool> resident;
    // 純群體實例的多步交易只在提交點寫回。逐角色情境仍讀取每一步的物理落點。
    if(state.contains("lod") && state.at("actors").empty()) resident.emplace(state.at("lod"));
    while(session.at("tick").get<Tick>()<end) {
        session["events"]=J::array();
        session["tick"]=session.at("tick").get<Tick>()+1;
        step_frame(session,resident?&*resident:nullptr);
        for(auto& event:session.at("events")) event_log.push_back(event);
    }
    if(resident) state["lod"]=resident->checkpoint();
}
}
