#include "trace.hpp"
#include "controls.hpp"
#include "storage.hpp"
#ifndef B3D_SERVER_ONLY
#include "audio/island.hpp"
#endif
#ifdef B3D_HAS_WORLD
#include "world/stream.hpp"
#endif
#ifdef B3D_HAS_NPC
#include "npc/module.hpp"
#endif
#ifdef B3D_HAS_ANIMATION
#include "animation/module.hpp"
#endif
#ifdef B3D_HAS_EFFECTS
#include "effects/module.hpp"
#endif
namespace b3d::play {
Path session_file(const Path& root,const std::string& id) {return location(root,"play-",id);}
J read_session(const Path& root,const std::string& id) {return load_json(session_file(root,id));}
void write_session(const Path& root,const J& s) {atomic_write(session_file(root,s.at("instance_id")),s.dump());}
J create_session(const J& p) {
    auto mode=p.value("mode","headless");
    if((mode!="windowed"&&mode!="headless") || p.value("scenario_id","island.relight")!="island.relight")
        throw Error("INVALID_ARGUMENT","Unsupported mode or scenario");
    J s={{"schema_version",1},{"instance_id","play-"+uuid()},{"world_id",p.value("world_id","island")},
         {"scenario_id","island.relight"},{"manifest_digest",p.value("manifest_digest","builtin")},
         {"mode",mode},{"manual",p.value("manual",false)},{"seed",p.value("seed",42ULL)},
         {"tick",0},{"player_id","p1"},{"stopped",false},{"paused",false},{"graph",nullptr},
         {"events",J::array()},{"input_seq",0},{"event_log",J::array()}};
    if(p.contains("environment")) s["environment"]=p.at("environment");
    if(p.contains("stream_instance_id")) s["stream_instance_id"]=p.at("stream_instance_id");
    if(p.value("dock_enabled",false)) s["dock_enabled"]=true;
    quest_init(s,p);
#ifdef B3D_HAS_NPC
    npc::init_session(s,p);
#endif
    return s;
}
void prepare_dock(J& s,const J& options) {
    if(!s.value("dock_showcase",false)) {
        if(!options.empty()) throw Error("INVALID_ARGUMENT","Dock options require a dock session");
        return;
    }
#ifdef B3D_HAS_EFFECTS
    if(!s.value("dock_enabled",false))
        throw Error("INVALID_ARGUMENT","Dock scenario missing the simulation");
    for(auto key:{"particle_budget","dock_visuals","measure_effects","dock_slots","dock_audit"})
        if(options.contains(key)) s[key]=options.at(key);
    effects::dock_presentation(s);
#else
    throw Error("CAPABILITY_UNAVAILABLE","Dock requires the effects module");
#endif
}
J observe(const J& s) {
    J o=quest_observe(s);
    for(auto key:{"instance_id","world_id","manifest_digest","player_id","scenario_id","tick","mode","stopped",
                  "position_m","yaw_rad","pitch_rad","grounded","driving","speed_mps","stage","fuses","rewards",
                  "beacon","weather","climate","dialogue","repair_ticks","paused","menu","ui_options","events","input_seq"})
        if(s.contains(key)) o[key]=s.at(key);
    if(s.value("dock_enabled",false)) {
        o["dock_enabled"]=true;
        if(s.value("dock_showcase",false)) o["dock_showcase"]=true;
        if(s.contains("effects")) {
            const auto& effects=s.at("effects");
            for(auto k:{"stage","digest","events"})
                if(effects.contains(k)) o["effects"][k]=effects.at(k);
        }
    }
    o["ui"]=ui_tree(o);
    return o;
}
void tick(J& s,const J& actions) {
    if(s.at("stopped")==true) throw Error("REVISION_CONFLICT","Session has ended");
    s["events"]=J::array();
    if(handle_menu(s,actions)) return;
    auto now=s.at("tick").get<Tick>()+1;
    s["tick"]=now;
    if(s.contains("pending") && s.at("pending").at("target_tick")==now) {
        s["previous_digest"]=s.at("manifest_digest");
        s["manifest_digest"]=s.at("pending").at("manifest_digest");
        s.erase("pending");
        s["events"].push_back({{"event_id","manifest-"+std::to_string(now)},{"tick",now},
                               {"player_id","p1"},{"type","manifest.changed"},{"target",s.at("manifest_digest")},
                               {"result","applied"},{"reason","scheduled"}});
    }
#ifdef B3D_HAS_ANIMATION
    auto filtered=actions;
    animation::step(s,filtered);
    quest_step(s,filtered);
#else
    quest_step(s,actions);
#endif
#ifdef B3D_HAS_NPC
    npc::step_session(s);
#endif
#ifdef B3D_HAS_EFFECTS
    if(s.value("dock_enabled",false)) effects::dock_tick(s);
#endif
    auto& log=s["event_log"];
    for(const auto& event:s.at("events")) log.push_back(event);
    if(log.size()>512) log.erase(log.begin(),log.end()-512);
}
void scheduled_tick(J& s) {
    auto before=s.at("tick").get<Tick>();
    s["events"]=J::array();
    s["tick"]=before+1;
    auto actions=take_actions(s);
    auto rejected=std::move(s["events"]);
    s["tick"]=before;
    tick(s,actions);
    for(const auto& e:rejected) {
        s["events"].push_back(e);
        s["event_log"].push_back(e);
    }
}
std::string digest(const J& s) {
    // Only the gameplay projection participates. Process, presentation, pending transport and UI are external.
    J canon=J::object();
    for(const auto& [k,v]:s.items()) {
        if(k=="instance_id"||k=="mode"||k=="manual"||k=="controls"||k=="receipts"||k=="event_log"||
           k=="ui_options"||k=="policy"||k=="window_pid"||k=="trace"||k=="audio"||k=="input_seq") continue;
        if(k=="particle_budget"||k=="dock_visuals"||k=="dock_presentation"||
           k=="dock_slots"||k=="measure_effects"||k=="dock_audit") continue;
        // A multi-world package labels the same built-in coast as a standalone
        // session. Keep the label in saves and trace headers, not physics state.
        if(k=="package_world"&&v.is_object()&&v.size()==3&&!s.contains("content")&&
           s.at("manifest_digest")=="builtin"&&v.contains("source")&&v.at("source")=="embedded"&&
           v.contains("world_id")&&v.at("world_id")=="coast"&&v.contains("world_revision")&&
           v.at("world_revision").is_string()) {
            const auto& rev=v.at("world_revision").get_ref<const std::string&>();
            if(rev.size()==64&&rev.find_first_not_of("0123456789abcdef")==std::string::npos) continue;
        }
        if(k=="effects"&&v.contains("digest")) canon[k]=v.at("digest");
        else canon[k]=v;
    }
    return sha256(canon.dump());
}
Trace::Trace(J& s,const Path& trace,const Path& replay) {
    if(!trace.empty()&&!replay.empty()) throw Error("INVALID_ARGUMENT","Choose trace or replay");
    if(!trace.empty()) {
        if(std::filesystem::exists(trace)) throw Error("REVISION_CONFLICT","Trace already exists");
        out.open(trace,std::ios::binary);
        if(!out) throw Error("PERMISSION_DENIED","Cannot create trace");
        out<<J{{"format","island.trace.1"},{"initial",s}}.dump()<<'\n';
    }
    if(!replay.empty()) {
        input.open(replay,std::ios::binary);
        std::string line;
        if(!std::getline(input,line)) throw Error("NOT_FOUND","Missing trace header");
        auto header=J::parse(line);
        if(header.at("format")!="island.trace.1"||header.at("initial").at("schema_version")!=1)
            throw Error("INVALID_ARGUMENT","Unsupported replay version");
        auto id=s.at("instance_id"),mode=s.at("mode");
        auto options=s.value("dock_replay_options",J::object());
        s=header.at("initial");
        s["instance_id"]=id;
        s["mode"]=mode;
        prepare_dock(s,options);
    }
}
bool Trace::eof() { return input.is_open()&&input.peek()==std::char_traits<char>::eof(); }
bool Trace::advance(J& s,J actions) {
    J frame;
    if(input.is_open()) {
        std::string line;
        if(!std::getline(input,line)) return false;
        frame=J::parse(line);
        actions=frame.at("actions");
        if(frame.contains("pending")) s["pending"]=frame.at("pending");
    }
    J pending=s.value("pending",J());
    tick(s,actions);
    ++lines;
    if(input.is_open()) {
        auto actual=digest(s);
        if(frame.at("digest")!=actual || frame.at("tick")!=s.at("tick"))
            throw Error("REPLAY_DIVERGED","Island replay diverged",{{"tick",s.at("tick")},{"expected",frame.at("digest")},{"actual",actual}});
    }
    if(out.is_open()) {
        auto o=observe(s);
        o.erase("ui");
#ifdef B3D_HAS_EFFECTS
        if(s.value("dock_showcase",false)) o["dock"]=effects::presentation_report(s);
#endif
        J row={{"tick",s.at("tick")},{"actions",actions},{"events",s.at("events")},{"digest",digest(s)},{"observation",o}};
        if(!pending.is_null()) row["pending"]=pending;
        out<<row.dump()<<'\n';
        if(!out) throw Error("RESOURCE_EXHAUSTED","Cannot write replay");
    }
    return true;
}
void Trace::finish() {
    if(out.is_open()) {
        out.close();
        if(!out) throw Error("RESOURCE_EXHAUSTED","Cannot close trace");
    }
    if(input.is_open()&&(!lines||!eof())) throw Error("INVALID_ARGUMENT","Incomplete replay",{{"frames",lines}});
}
#ifndef B3D_SERVER_ONLY
J simulate(J& s,Tick budget,const Path& trace,const Path& replay,const Path& root) {
    Trace file(s,trace,replay);
    J policy=J::object();
    audio::Island sound(false);
    for(Tick step=0;step<budget&&!file.eof();++step) {
        J actions=J::array();
        if(replay.empty()) {
            actions=bot_actions(policy,observe(s));
            if(policy.value("done",false)||policy.value("failed",false)) break;
        }
        if(!file.advance(s,std::move(actions))) break;
#ifdef B3D_HAS_WORLD
        if(!root.empty() && replay.empty() && s.contains("stream_instance_id")) world::follow(root,s);
#else
        (void)root;
#endif
        sound.step(s,s.at("events"));
    }
    file.finish();
    if(replay.empty()&&s.value("returned",false)&&!policy.value("done",false))
        bot_actions(policy,observe(s));
    if(replay.empty()&&!policy.value("done",false)&&!policy.value("failed",false)) {
        policy["failed"]=true;
        policy["status"]="failed";
        policy["reason"]="tick_budget";
    }
    return {{"instance_id",s.at("instance_id")},{"tick",s.at("tick")},{"observation",observe(s)},
            {"policy",policy},{"replayed",!replay.empty()},{"digest",digest(s)},{"audio",sound.inspect()}};
}
J run_bot(J& s,Tick budget,bool trace) {
    if(trace) {
        auto path=std::filesystem::temp_directory_path()/("island-"+uuid()+".jsonl");
        auto result=simulate(s,budget,path,{});
        result["trace"]=path.string();
        return result;
    }
    return simulate(s,budget,{},{});
}
#endif
}
