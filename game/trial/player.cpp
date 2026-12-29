#include "module.hpp"
#ifdef B3D_HAS_PLAY
#include "play/trace.hpp"
#include "play/island.hpp"
#include <cmath>
#endif
#ifdef B3D_HAS_NETWORK
#include "network/module.hpp"
#endif

namespace b3d::trial {
namespace {
#ifdef B3D_HAS_PLAY
J snapshot(J s) {
    // Receipts and controller identity belong to the submitting process.
    s.erase("controls");
    s.erase("receipts");
    return s;
}

// Seed an authored-size warehouse panel through the same binding used by the editor.
J layout_session(const J& p) {
    const auto world=p.at("world_id").get<std::string>();
    const auto seed=p.at("seed").get<Tick>();
    const auto key=sha256(world+":"+std::to_string(seed));
    const auto bin=std::stoi(key.substr(0,4),nullptr,16)%11;
    J config={{"world_id",world},{"seed",seed},{"weather",sha256(world)[0]<'8'?"rain":"clear"}};
    auto s=play::create_session(config);
    auto center=play::door_center(s,"warehouse_door");
    center.x+=(bin-5)*.1;
    J asset;
    asset["nodes"]["warehouse_door"]={{"mesh","panel"},{"parent",nullptr},
        {"matrix",{1,0,0,center.x,0,1,0,center.y,0,0,1,center.z,0,0,0,1}}};
    asset["meshes"]["panel"]["positions"]={{-.08,-1.1,-1.3},{.08,1.1,1.3}};
    play::bind_island_asset(s,asset);
    return s;
}

J route(const J& p) {
    const Tick limit=p.value("max_ticks",36000ULL);
    if(!limit || limit>36000) throw Error("INVALID_ARGUMENT","Expected 1..36000 ticks");
    const auto external=p.contains("external_frames");
    const J empty=J::array();
    const auto& frames=external?p.at("external_frames"):empty;
    if(!frames.is_array() || frames.size()>limit) throw Error("INVALID_ARGUMENT","Invalid frame count");
    const std::string caller=external?"external":"rules";
    auto s=p.value("suite_id","")=="lighthouse_layout_v1"?layout_session(p):play::create_session(p);
    J log={{"initial",s},{"instance_id",s.at("instance_id")},{"inputs",J::array()},
           {"authority",J::array()},{"observations",J::array()},{"states",J::array()},
           {"state_fields",{"tick","digest","position_m","stage","yaw_rad","speed_mps","fuses",
                            "rewards","beacon","driving","repair_ticks","warehouse_open","tower_open"}}};
    log["binding"]=play::bind_player(s,{{"player_id","p1"},{"controller",external?"cli":"bot"},
        {"until_tick",limit}},caller);
    J denied={{"player_id","p2"},{"input_seq",1},{"target_tick",1},{"actions",J::array()}};
    try {
        play::submit_input(s,denied,caller);
        throw Error("EXECUTION_FAILED","Player ownership violation");
    } catch(const Error& e) {
        if(e.code!="PERMISSION_DENIED") throw;
        log["rejected"]={{{"input",denied},{"code",e.code}}};
    }
    J policy={{"max_ticks",limit},{"stall_ticks",150},{"max_retries",1}};
    std::string reason="tick_budget";
    J observation=play::observe(s);
    log["observations"].push_back(observation);
    for(Tick step=0; step<limit; ++step) {
        if(external && step>=frames.size()) {reason="frames_exhausted"; break;}
        auto actions=external?frames[step]:play::bot_actions(policy,observation);
        if(policy.value("done",false)||policy.value("failed",false)) {
            reason=policy.at("reason").get<std::string>();
            break;
        }
        const auto seq=step+1;
        J input={{"player_id","p1"},{"input_seq",seq},{"target_tick",seq},{"actions",actions}};
        try {
            auto receipt=play::submit_input(s,input,caller);
            input["accepted"]=receipt.at("accepted");
        } catch(const Error& e) {
            // Do not retain arbitrary unvalidated strings supplied by an external operator.
            log["rejected"].push_back({{"input_seq",seq},{"code",e.code}});
            reason="input_rejected";
            break;
        }
        log["inputs"].push_back(std::move(input));
        play::scheduled_tick(s);
        s.at("receipts").erase(std::to_string(seq));
        if(s.at("tick")!=seq) throw Error("INVALID_ARGUMENT","Paused menus require interactive play");
        observation=play::observe(s);
        if(seq%120==0 || !s.at("events").empty()) log["observations"].push_back(observation);
        for(const auto& event:s.at("events")) log["authority"].push_back(event);
        J row=J::array({seq,play::digest(s)});
        for(size_t i=2;i<log.at("state_fields").size();++i)
            row.push_back(s.at(log.at("state_fields")[i].get<std::string>()));
        log["states"].push_back(std::move(row));
        if(s.at("returned")==true) { reason="returned"; break; }
    }
    if(log.at("observations").back().at("tick")!=s.at("tick"))
        log["observations"].push_back(observation);
    log["ticks"]=s.at("tick");
    log["last"]=snapshot(std::move(s));
    log["stop_reason"]=reason;
    return log;
}
#endif
}

J island(const Path&,const J& q) {
    const auto& p=q.at("parameters");
    if(p.value("suite_id","")=="key_contest_v1") {
#ifdef B3D_HAS_NETWORK
        const auto id=p.at("world_id").get<std::string>();
        const auto seed=p.at("seed").get<Tick>();
        return {{"original",network::contest(id,seed)},{"replay",network::contest(id,seed)}};
#else
        throw Error("CAPABILITY_UNAVAILABLE","Build the network module for this suite");
#endif
    }
#ifdef B3D_HAS_PLAY
    return route(p);
#else
    throw Error("CAPABILITY_UNAVAILABLE","Build the play module for this suite");
#endif
}
}
