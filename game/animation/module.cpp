#include "module.hpp"
#include "motion.hpp"
#include "pose.hpp"
#include "rag.hpp"
#include "src/platform.hpp"
#ifdef B3D_HAS_PLAY
#include "play/module.hpp"
#endif
#include <algorithm>
#include <set>
#ifndef NOMINMAX
#define NOMINMAX
#endif
#include "graphics.inl"
#if defined(_WIN32) && defined(B3D_RENDER) && !defined(B3D_SERVER_ONLY)
#include "skin.hpp"
#endif

namespace b3d::animation {
namespace {
void require(bool ok,const std::string& message) {
    if(!ok) throw Error("INVALID_ARGUMENT",message);
}
std::string store(const Path& base,const J& data) {
    auto bytes=data.dump();
    auto digest=sha256(bytes);
    atomic_write(base/"objects"/digest,bytes);
    return digest;
}
J resolve(const Path& base,const J& ref) {
    if(ref.is_object()) return ref;
    auto d=ref.get<std::string>();
    require(d.size()==64 && d.find_first_not_of("0123456789abcdef")==std::string::npos,"Expected animation digest");
    Path path=base/"objects"/d;
    if(!file_exists(path)) throw Error("NOT_FOUND","Missing animation object",{{"digest",d}});
    auto bytes=read_file(path);
    if(sha256(bytes)!=d) throw Error("REVISION_CONFLICT","Animation object changed");
    return J::parse(bytes);
}
J build(const Path& base,const std::string& op,J p) {
    for(auto key:{"calibration_ref","source_ref","skeleton_ref","binding_ref","graph_ref","face_ref","sequence_ref","physics_ref"})
        if(p.contains(key)) p[key]=resolve(base,p.at(key));
    if(op=="game.animation.capture") {
        if(p.contains("previous_take")) {
            auto overrides=resolve(base,p.at("previous_take")).value("overrides",J::object());
            overrides.merge_patch(p.value("overrides",J::object()));
            p["overrides"]=overrides;
        }
        J data=capture(p);
        data["take_digest"]=store(base,data);
        return data;
    }
    for(auto& clip:p.at("clip_refs")) {
        auto take=resolve(base,clip);
        require(!take.value("incomplete",false) && take.value("publishable",true),"Incomplete capture");
        clip=take.value("clean_take",take);
        require(clip.value("complete",true),"Incomplete capture");
    }
    const auto& g=p.at("graph_ref");

    auto result=compile(p);
    result["physics_ref"]=p.value("physics_ref",J::object());
    std::set<std::string> ids;
    for(const auto& marker:g.value("markers",J::array())) {
        require(marker.at("tick").is_number_unsigned() && ids.insert(marker.at("id").get<std::string>()).second,
                "Expected unique markers with integer tick");
    }
    J out={{"compiled",result},{"graph_digest",store(base,result)}};
    if(p.contains("sequence_ref")) {
        const auto& seq=p.at("sequence_ref");
        require(seq.at("duration_ticks").is_number_unsigned() && seq.at("duration_ticks")>0,"Expected positive sequence duration");
        for(const auto& track:seq.value("tracks",J::array())) {
            require(track.at("channel").is_string() && track.at("keys").is_array(),"Invalid track");
            Tick last=0;
            for(const auto& k:track.at("keys")) {
                require(k.at("tick").is_number_unsigned() && k.at("tick")>=last && k.at("tick")<=seq.at("duration_ticks") && k.contains("value"),"Invalid key");
                last=k.at("tick");
            }
        }
        out["sequence_digest"]=store(base,seq);
    }
    return out;
}
void evaluate(J& session) {
    auto& c=session["animation"]["cinematic"];
    const auto& seq=c.at("sequence");
    c["channels"]=J::object();
    for(const auto& track:seq.value("tracks",J::array())) {
        auto name=track.at("channel").get<std::string>();
        for(const auto& key:track.at("keys")) {
            if(key.at("tick")>c.at("time")) break;
            if(track.contains("slot")) {
                auto id=c.at("bindings").at(track.at("slot").get<std::string>()).get<std::string>();
                c["channels"][id][name]=key.at("value");
            } else c["channels"][name]=key.at("value");
        }
    }
    if(c.at("channels").contains("camera")) session["camera"]=c.at("channels").at("camera");
}
void release(J& session,bool complete) {
    auto& a=session["animation"];
    auto& c=a.at("cinematic");
    if(!c.at("active").get<bool>()) return;
    if(complete) {
        auto tx=c.at("transaction_id").get<std::string>();
        if(!a.at("transactions").contains(tx)) {
            a["transactions"][tx]=session.at("tick");
            session["events"].push_back({{"event_id",tx},{"tick",session.at("tick")},{"player_id",session.value("player_id","p1")},
                {"type","cinematic.complete"},{"target",c.at("sequence_digest")},{"result","committed"},{"reason","end"}});
        }
    }
    c["released"]=c.at("bindings");
    c["owners"]=J::object();
    c["active"]=false;
    for(auto key:{"camera","input_owner"}) {
        if(c.at("previous").contains(key)) session[key]=c.at("previous").at(key);
        else session.erase(key);
    }
}
J control(J& session,const J& p) {
    auto& a=session["animation"];
    auto& c=a["cinematic"];
    auto action=p.at("action").get<std::string>();
    if(action=="play") {
        if(!p.value("partition_ready",true)||!p.value("assets_ready",true)) throw Error("NOT_FOUND","Sequence dependencies unavailable");
        if(c.value("active",false)) {
            if(c.at("sequence_digest")==p.at("sequence_digest") && c.at("paused")==true && c.at("bindings")==p.at("bindings")) {
                c["paused"]=false;
                return c;
            }
            throw Error("REVISION_CONFLICT","Cinematic already owns tracks");
        }
        const auto& seq=p.at("sequence");
        require(seq.contains("duration_ticks") && seq.at("duration_ticks")>0,"Unknown sequence");
        auto owners=J::object();
        for(const auto& track:seq.value("tracks",J::array())) {
            if(track.contains("slot")) require(p.at("bindings").contains(track.at("slot").get<std::string>()),"Unbound track");
        }
        for(const auto& [slot,id]:p.at("bindings").items()) {
            auto name=id.get<std::string>();
            if(owners.contains(name)) throw Error("REVISION_CONFLICT","Duplicate track owner");
            require(a.at("actors").contains(name)||name==session.value("player_id","p1"),"Missing actor binding");
            owners[name]=slot;
        }
        J prev=J::object();
        for(auto key:{"camera","input_owner"}) if(session.contains(key)) prev[key]=session.at(key);
        c={{"active",true},{"paused",false},{"time",0},{"bindings",p.at("bindings")},{"owners",owners},
           {"previous",prev},{"sequence",seq},{"sequence_digest",p.at("sequence_digest")},{"transaction_id",p.at("command_id")}};
        session["input_owner"]="cinematic";
        evaluate(session);
    } else {
        if(!c.contains("sequence_digest") || c.at("sequence_digest")!=p.at("sequence_digest")) throw Error("NOT_FOUND","Unknown active sequence");
        if(action=="skip" || action=="stop") {
            if(action=="skip" && c.at("active")==true) c["time"]=c.at("sequence").at("duration_ticks");
            release(session,action=="skip");
        } else if(c.at("active")==false) throw Error("REVISION_CONFLICT","Sequence ended");
        else if(action=="pause") c["paused"]=true;
        else if(action=="seek") {
            require(session.value("preview",false) && p.at("time").is_number_unsigned() && p.at("time")<=c.at("sequence").at("duration_ticks"),"Seek requires isolated preview and valid tick");
            c["time"]=p.at("time");
            evaluate(session);
        } else throw Error("INVALID_ARGUMENT","Unknown cinematic action");
    }
    return c;
}

void sample_actor(J& session,J& actor,bool advance) {
    auto& a=session.at("animation");
    auto tick=session.at("tick").get<Tick>();
    const auto& data=a.at("graphs").at(actor.at("graph_digest").get<std::string>());
    auto id=actor.at("entity_id").get<std::string>();
    if(advance) {
        actor["previous_pose"]=actor.at("pose");
        actor["previous_position_m"]=actor.at("position_m");
        if(actor.at("owner")=="physics") {
            rag_step(actor,tick);
            refresh_skin(data,actor.at("pose"));
            if(id==session.value("player_id","p1")) session["position_m"]=actor.at("position_m");
            if(session.contains("npc") && session.at("npc").contains("actors") && session.at("npc").at("actors").contains(id))
                session["npc"]["actors"][id]["position_m"]=actor.at("position_m");
            return;
        }
    }
    if(actor.at("owner")=="physics" || actor.at("playing")==false) return;
    if(actor.at("movement_owner")!="animation") {
        if(id==session.value("player_id","p1") && session.contains("position_m")) actor["position_m"]=session.at("position_m");
        else if(session.contains("npc") && session.at("npc").contains("actors") && session.at("npc").at("actors").contains(id))
            actor["position_m"]=session.at("npc").at("actors").at(id).at("position_m");
    }
    const auto& graph=data.at("graph");
    Tick duration=std::max<Tick>(1,graph.value("duration_ticks",data.value("duration_ticks",Tick(1))));
    Tick elapsed=actor.value("elapsed",Tick(0));
    if(advance) ++elapsed;
    actor["elapsed"]=elapsed;
    auto pose=sample(data,elapsed,actor.at("inputs"));
    motion_step(actor,data,pose,tick);
    Tick cursor=elapsed;
    if(pose.contains("phase") && pose.at("phase").is_array())
        cursor=pose.at("phase").at(0).get<Tick>()/pose.at("phase").at(1).get<Tick>();
    const Tick previous=actor.value("event_cursor",Tick(0));
    actor["event_cursor"]=cursor;
    actor["loop_index"]=cursor/duration;
    actor["phase"]=cursor%duration;
    const auto& cinematic=a.at("cinematic");
    if(cinematic.value("active",false) && cinematic.at("channels").contains(id)) {
        const auto& channels=cinematic.at("channels").at(id);
        if(channels.contains("face")) {
            pose["curves"].merge_patch(channels.at("face"));
            refresh_skin(data,pose);
        }
        if(channels.contains("sockets")) pose["sockets"].merge_patch(channels.at("sockets"));
    }
    actor["pose"]=std::move(pose);
    if(actor.at("movement_owner")=="animation" && id==session.value("player_id","p1")) session["position_m"]=actor.at("position_m");
    actor["notifications"]=J::array();
    const auto markers=graph.value("markers",J::array());
    if(advance) for(Tick crossed=previous;crossed<cursor;) {
      ++crossed;
      if(!actor.at("inputs").value("loop",true) && crossed>=duration) break;
      for(const auto& m:markers) {
        if(m.at("tick").get<Tick>()%duration!=crossed%duration) continue;
        J key=J::array({id,actor.at("playback_id"),crossed/duration,m.at("id"),0});
        auto hash=sha256(key.dump());
        if(a.at("seen").contains(hash)) continue;
        J event={{"type","animation.notify"},{"key",key},{"tick",tick},{"event_id",hash},{"target",id},
                 {"player_id",session.value("player_id","p1")},{"result","presented"},{"reason","marker"}};
        a["seen"][hash]=tick;
        actor["notifications"].push_back(event);
        session["events"].push_back(event);
      }
    }
}
J apply_command(J& session,const J& cmd) {
    const auto& p=cmd.at("parameters");
    auto& a=session.at("animation");
    if(cmd.at("operation")=="game.cinematic.control") return control(session,p);
    auto& actors=a.at("actors");
    J out=J::object();
    for(const auto& name:p.at("entity_ids")) {
        auto id=name.get<std::string>();
        auto action=p.value("action","");
        if(cmd.at("operation")=="game.animation.ragdoll") {
            if(!actors.contains(id)) throw Error("NOT_FOUND","Missing ragdoll actor");
            out[id]=handoff(actors.at(id),p,session.at("tick").get<Tick>());
            continue;
        }
        if(action=="start") {
            auto graph=p.at("graph_digest").get<std::string>();
            if(actors.contains(id) && actors.at(id).at("owner")=="physics") throw Error("REVISION_CONFLICT","Physics owns actor");
            if(actors.contains(id) && actors.at(id).at("playing")==true && actors.at(id).at("graph_digest")!=graph)
                throw Error("REVISION_CONFLICT","Stop previous graph before changing skeleton or graph");
            auto pos=p.value("position_m",session.value("position_m",J::array({0,0,0})));
            actors[id]={{"entity_id",id},{"playing",true},{"controller_enabled",true},{"playback_id",p.at("command_id").get<std::string>()+"-"+id},
                        {"graph_digest",graph},{"inputs",p.value("inputs",J::object())},{"owner","animation"},
                        {"movement_owner",p.value("movement_owner","gameplay")},{"position_m",pos},{"previous_position_m",p.value("previous_position_m",pos)},
                        {"physics_ref",p.value("physics_ref",a.at("graphs").at(graph).value("physics_ref",J::object()))}};
            sample_actor(session,actors.at(id),false);
            actors[id]["previous_pose"]=actors.at(id).at("pose");
        } else {
            if(!actors.contains(id)) throw Error("NOT_FOUND","Missing actor");
            auto& actor=actors.at(id);
            if(actor.at("graph_digest")!=p.at("graph_digest")) throw Error("REVISION_CONFLICT","Graph changed");
            if(action=="stop") {
                actor["playing"]=false;
                actor["movement_owner"]="gameplay";
                if(a.at("cinematic").value("active",false) && a.at("cinematic").at("owners").contains(id)) release(session,false);
            } else if(action=="set") {
                const auto& inputs=p.at("inputs");
                require(inputs.is_object(),"Expected typed inputs");
                for(const auto& [key,v]:inputs.items()) {
                    if(actor.at("inputs").contains(key)) {
                        const auto& old=actor.at("inputs").at(key);
                        require(old.type()==v.type() || (old.is_number()&&v.is_number()),"Input type changed");
                    }
                    actor["inputs"][key]=v;
                }
                if(p.contains("movement_owner")) actor["movement_owner"]=p.at("movement_owner");
            } else throw Error("INVALID_ARGUMENT","Unknown playback action");
        }
        out[id]={{"playback_id",actors.at(id).at("playback_id")},{"tick",session.at("tick")},{"action",action}};
    }
    return {{"actors",out}};
}
void checkpoint(J& s) {
    auto& a=s.at("animation");
    auto tick=s.at("tick").get<Tick>();
    J snap={{"tick",tick},{"actors",a.at("actors")},{"cinematic",a.at("cinematic")},{"events",s.at("events")}};
    for(auto k:{"camera","input_owner","position_m"}) if(s.contains(k)) snap[k]=s.at(k);
    a["history"][std::to_string(tick)]=std::move(snap);
    if(tick>=120) a["history"].erase(std::to_string(tick-120));
    auto& seen=a.at("seen");
    for(auto it=seen.begin();it!=seen.end();) {
        if(tick>=120 && *it<=tick-120) it=seen.erase(it);
        else ++it;
    }
}
} // namespace

void step(J& s,J& actions) {
    if(!s.contains("animation")) return;
    auto& a=s.at("animation");
    auto now=s.at("tick").get<Tick>();
    auto& c=a.at("cinematic");
    if(c.value("active",false) && c.at("paused")==false) {
        c["time"]=c.at("time").get<Tick>()+1;
        evaluate(s);
        if(c.at("time")>=c.at("sequence").at("duration_ticks")) release(s,true);
    }
    std::set<std::string> started;
    auto key=std::to_string(now);
    if(a.at("queue").contains(key)) {
        auto pending=a.at("queue").at(key);
        a["queue"].erase(key);
        for(const auto& cmd:pending) {
            J before=s;
            try {
                apply_command(s,cmd);
                if(cmd.at("parameters").value("action","")=="start")
                    for(const auto& id:cmd.at("parameters").at("entity_ids")) started.insert(id.get<std::string>());
            }
            catch(const std::exception& e) {
                s=std::move(before);
                s["animation"]["last_error"]={{"tick",now},{"message",e.what()}};
            }
        }
    }
    auto& current=s.at("animation");
    for(auto& [id,actor]:current.at("actors").items()) if(!started.contains(id)) sample_actor(s,actor,true);
    if(current.at("cinematic").value("active",false)) {
        bool skip=std::any_of(actions.begin(),actions.end(),[](const J& action){return action.value("action","")=="skip";});
        if(skip) release(s,true);
        actions=J::array();
    }
    auto player=s.value("player_id","p1");
    if(current.at("actors").contains(player)) {
        auto& actor=current.at("actors").at(player);
        if(actor.at("owner")=="physics" || actor.at("movement_owner")=="animation")
            std::erase_if(actions.get_ref<J::array_t&>(),[](const J& action){return action.value("action","")=="move";});
    }
    checkpoint(s);
}

namespace {
J run(const Path& root,const std::string& id,const std::string& op,J p) {
    auto base=root/"animation";
    if(op=="game.animation.capture" || op=="game.animation.compile") return build(base,op,p);
    bool live=id.starts_with("play-");
    Path path=base/"previews"/sha256(id);
#ifdef B3D_HAS_PLAY
    if(live) path=play::session_file(root,id);
#else
    if(live) throw Error("CAPABILITY_UNAVAILABLE","Play module required");
#endif
    FileLock lock(path.wstring()+L".lock");
    J s;
    if(!file_exists(path)) {
        if(live || (p.value("action","")!="start" && p.value("action","")!="play"))
            throw Error("NOT_FOUND","Unknown animation instance");
        s={{"instance_id",id},{"tick",0},{"events",J::array()},{"preview",true}};
    } else s=J::parse(read_file(path));
    if(!s.contains("animation")) {
        s["animation"]=J::object();
        for(auto k:{"actors","graphs","queue","history","seen","cinematic","transactions"}) s["animation"][k]=J::object();
        checkpoint(s);
    }
    require(p.at("tick").is_number_unsigned(),"Expected unsigned tick");
    Tick now=s.at("tick"),tick=p.at("tick");
    J preset;
    if(!live && tick>now) {
        require(tick-now<=36000,"Preview in increments of at most 36000 ticks");
        while(now<tick) {
            s["tick"]=++now;
            J actions=J::array();
            s["events"]=J::array();
            if(now==tick && op=="game.animation.play" && p.at("action")=="set")
                preset=apply_command(s,{{"operation",op},{"parameters",p}});
            step(s,actions);
        }
    }
    auto& a=s.at("animation");
    auto key=std::to_string(tick);
    J out;
    if(op=="game.animation.inspect") {
        if(!a.at("history").contains(key)) throw Error("NOT_FOUND","Expired or unavailable animation snapshot");
        out=a.at("history").at(key);
        if(p.value("rollback",false)) {
            require(!live,"Rollback requires isolated preview");
            for(auto k:{"actors","cinematic"}) a[k]=out.at(k);
            for(auto k:{"tick","events","camera","input_owner","position_m"}) {
                if(out.contains(k)) s[k]=out.at(k);
                else s.erase(k);
            }
            for(Tick t=now;t>tick;--t) a["history"].erase(std::to_string(t));
        }
        J selected=J::object();
        for(const auto& name:p.at("entity_ids")) {
            auto actor=name.get<std::string>();
            if(!out.at("actors").contains(actor)) throw Error("NOT_FOUND","Unknown animation actor",{{"entity_id",actor}});
            selected[actor]=out.at("actors").at(actor);
            if(p.contains("channels")) {
                J channels=J::object();
                for(const auto& channel:p.at("channels")) {
                    auto k=channel.get<std::string>();
                    if(k=="graphics") {
                        auto digest=selected[actor].at("graph_digest").get<std::string>();
                        channels[k]=compare_graphics(a.at("graphs").at(digest),selected[actor].at("pose"));
                    }
                    if(k=="graphics_d3d12" || k=="graphics_vulkan" || k=="graphics_d3d12_dxr") {
#if defined(_WIN32) && defined(B3D_RENDER) && !defined(B3D_SERVER_ONLY)
                        const auto& current=selected.at(actor);
                        auto digest=current.at("graph_digest").get<std::string>();
                        bool dxr=k=="graphics_d3d12_dxr";
                        const J* previous=nullptr;
                        if(dxr && tick>0) {
                            const auto& history=a.at("history");
                            auto before=history.find(std::to_string(tick-1));
                            if(before!=history.end() && before->at("actors").contains(actor)) {
                                const auto& prior=before->at("actors").at(actor);
                                if(prior.at("graph_digest")==digest && prior.at("playback_id")==current.at("playback_id"))
                                    previous=&prior.at("pose");
                            }
                        }
                        channels[k]=draw_skin(root,a.at("graphs").at(digest),current.at("pose"),
                                              dxr?"d3d12":k.substr(9),p.value("graphics_debug",false),dxr,previous);
#else
                        throw Error("CAPABILITY_UNAVAILABLE","M7 skin rendering requires a Windows graphics build");
#endif
                    }
                    if(selected[actor].at("pose").contains(k)) channels[k]=selected[actor].at("pose").at(k);
                }
                selected[actor]["pose"]=channels;
                selected[actor].erase("previous_pose");
            }
        }
        out["actors"]=std::move(selected);
        out["transactions"]=a.at("transactions");
        if(a.contains("last_error")) out["last_error"]=a.at("last_error");
    } else {
        if(tick<now) throw Error("REVISION_CONFLICT","Animation tick passed",{{"tick",now}});
        p["command_id"]=uuid();
        if(op=="game.animation.play" && p.at("action")=="start") {
            auto d=p.at("graph_digest").get<std::string>();
            auto data=resolve(base,d);
            require(data.contains("skeleton") && data.contains("graph"),"Expected compiled graph");
            a["graphs"][d]=std::move(data);
        }
        if(op=="game.cinematic.control" && p.at("action")=="play") p["sequence"]=resolve(base,p.at("sequence_digest"));
        if(live && p.value("action","")=="seek") throw Error("INVALID_ARGUMENT","Cannot seek a live game");
        J cmd={{"operation",op},{"parameters",p}};
        if(now<tick) {
            a["queue"][key].push_back(cmd);
            out={{"status","scheduled"},{"command_id",p.at("command_id")}};
            if(p.value("action","")=="start") for(const auto& name:p.at("entity_ids")) {
                auto actor=name.get<std::string>();
                out["actors"][actor]["playback_id"]=p.at("command_id").get<std::string>()+"-"+actor;
            }
        } else {
            out=preset.is_null()? apply_command(s,cmd) : std::move(preset);
            checkpoint(s);
        }
        out["tick"]=tick;
    }
    if(!live || op!="game.animation.inspect") atomic_write(path,s.dump());
    return out;
}
}
bool handles(std::string_view op) {
    return op=="game.animation.capture"||op=="game.animation.compile"||op=="game.animation.play"||
           op=="game.animation.inspect"||op=="game.animation.ragdoll"||op=="game.cinematic.control";
}
J operation(const Path& root,const J& request) {
    J result=J::array();
    if(!request.contains("targets") || request.at("targets").empty()) throw Error("EMPTY_TARGET","Specify targets");
    for(const auto& target:request.at("targets")) {
        J item;
        try {
            item=run(root,target,request.at("operation"),request.at("parameters"));
            if(!item.contains("status")) item["status"]="ok";
        } catch(const Error& e) {
            if(request.at("targets").size()==1) throw;
            item={{"status","failed"},{"error",{{"code",e.code},{"message",e.what()},{"details",e.details}}}};
        } catch(const J::exception& e) {
            if(request.at("targets").size()==1) throw Error("INVALID_ARGUMENT",e.what());
            item={{"status","failed"},{"error",{{"code","INVALID_ARGUMENT"},{"message",e.what()}}}};
        }
        item["target"]=target;
        result.push_back(std::move(item));
    }
    return {{"items",result}};
}
}
