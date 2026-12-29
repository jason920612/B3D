#pragma once
#include "npc_motion.hpp"

namespace b3d::play {
// NPC 採用同一站立膠囊。由 M9 建立不可變的形狀及慣量範本，
// 每次僅載入此人的運動狀態，控制器另由 apply_npc_intent 接手。
inline physics::Body npc_body(const J& actor) {
    static const auto prototype=physics::parse_body({
        {"entity_id","npc"},{"controller","character"},{"shape",{{"offset_m",{0,0,.9}}}}});
    auto body=prototype;
    const auto& id=actor.at("entity_id").get_ref<const std::string&>();
    if(id.empty()) throw Error("INVALID_ARGUMENT","Missing NPC entity_id");
    body.entity_id=body.shape_id=body.body_id=id;
    body.p=actor.at("position_m").get<physics::V>();
    body.v=actor.at("velocity_mps").get<physics::V>();
    return body;
}

inline J npc_feedback(const J& control) {
    J feedback=J::object();
    for(auto field:{"applied_delta","blocked_delta","grounded","support_id"})
        feedback[field]=control.at(field);
    return feedback;
}

inline void apply_npc_intent(J& session,J& actor,const J& steering,physics::Bodies& scene) {
    using namespace physics;
    const auto& id=actor.at("entity_id").get_ref<const std::string&>();
    const Tick tick=session.at("tick");
    static const J empty=J::object();
    const auto& intent=actor.contains("intent")?actor.at("intent"):empty;
    const bool allowed=actor.at("active")==true&&actor.value("authorized",true)&&
        actor.value("alive",true)&&!actor.value("scripted",false)&&tick<intent.value("expires",Tick{});
    const auto action=allowed?intent.value("action","idle"):"idle";
    auto& result=actor["feedback"];
    if(!result.is_object() || result.size()!=4) result=J::object();
    result["action"]=action;
    result["tick"]=tick;
    result["status"]=allowed?"applied":"inactive";
    if(action=="attack"||action=="interact") {
        const auto key=id+"/"+std::to_string(intent.value("tick",tick))+"/"+action;
        const auto& seen=actor.at("sample");
        if(seen.value("status","")!="visible"||seen.at("tick")!=tick||
            norm(seen.at("position_m").get<V>()-actor.at("position_m").get<V>())>actor.value("reach_m",1.5))
            result["status"]="out_of_range";
        else if(actor.value("event_key","")==key) result["status"]="duplicate";
        else if(actor.value("cooldown_until",Tick{})>tick) result["status"]="cooldown";
        else if(actor.value("energy",100)<1) result["status"]="resource";
        else {
            actor["energy"]=actor.value("energy",100)-1;
            actor["cooldown_until"]=tick+actor.value("cooldown_ticks",30);
            actor["event_key"]=key;
            session["events"].push_back({{"event_id",key},{"tick",tick},{"player_id",id},
                {"type","npc."+action},{"target",seen.at("entity_id")},{"result","applied"},{"reason","in_range"}});
        }
    }
    if(session.contains("animation")&&session.at("animation").contains("actors")&&
       session.at("animation").at("actors").contains(id)) {
        const auto& anim=session.at("animation").at("actors").at(id);
        if(anim.value("movement_owner","")=="animation") {
            actor["velocity_mps"]=(anim.at("position_m").get<V>()-actor.at("position_m").get<V>())/dt;
            actor["position_m"]=anim.at("position_m");
            result["motion"]="root_delta";
            actor.erase("control");
            return;
        }
    }
    NpcMotion motion;
    auto& body=motion.body;
    body=npc_body(actor);
    if(!actor.contains("control")) actor["control"]=J::object();
    auto& control=actor.at("control");
    if(!control.is_object()) throw Error("INVALID_ARGUMENT","Invalid NPC controller state");
    motion.grounded=control.value("grounded",false);
    motion.active=allowed;
    const auto velocity=action=="move"?steering.at("velocity_mps").get<V>():V{};
    apply_npc_move(motion,velocity,scene,tick,intent.value("expires",Tick{}));
    control["look"]=control.value("look",V{})+V{};
    motion.write(control);
    actor["position_m"]=body.p;
    actor["velocity_mps"]=body.v;
    result["motion"]="character";
}
}
