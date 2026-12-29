#include "module.hpp"
#include "src/platform.hpp"
#include "lod.hpp"
#include "nav.hpp"
#include "steer.hpp"
#ifdef B3D_HAS_PLAY
#include "play/module.hpp"
#include "city.hpp"
#include "island.hpp"
#endif
#include <set>
namespace b3d::npc {
namespace {
Path path(const Path& root,const std::string& kind,const std::string& id) {
    return root/"npc"/kind/(sha256(id)+".json");
}
J read(const Path& file) {
    if(!file_exists(file)) throw Error("NOT_FOUND","Missing NPC record");
    return J::parse(read_file(file));
}
J control(J& state,const J& p) {
    auto action=p.at("action").get<std::string>();
    if(action!="start"&&action!="stop"&&action!="set_goal"&&action!="resume"&&action!="pause")
        throw Error("INVALID_ARGUMENT","Unknown NPC action");
    J statuses=J::array();
    for(auto& id:p.at("entity_ids")) {
        auto key=id.get<std::string>();
        if(!state.at("actors").contains(key)) {
            if(action!="start") throw Error("NOT_FOUND","Unknown NPC",{{"entity_id",key}});
            J temp;
            J config=p.value("actor",J::object());config["entity_id"]=id;
            temp=J::object();
            init_session(temp,{{"npc",{{"agents",J::array({config})}}}});
            state["actors"][key]=temp.at("npc").at("actors").at(key);
        }
        auto& a=state.at("actors").at(key);
        J released=J::array();
        if(action=="set_goal") {
            a["manual_goal"]=p.at("goal");
            a["goal"]=p.at("goal");
            a["generation"]=a.value("generation",0)+1;
        } else a["active"]=action=="start"||action=="resume";
        for(auto k:{"route","stack","intent","next"}) a.erase(k);
        if(action=="pause"||action=="stop") {
            if(state.contains("steering")) for(auto& [gate,g]:state["steering"]["gates"].items()) {
                if(g.value("owner","")==key&&!g.value("entered",false)) {g.erase("owner");released.push_back(gate);}
                if(g.contains("since")) g["since"].erase(key);
            }
            if(action=="stop") for(auto k:{"memory","manual_goal","goal"}) a.erase(k);
        }
        statuses.push_back({{"entity_id",key},{"action",action},{"effective_tick",p.at("tick")},{"released",released}});
    }
    return {{"receipts",statuses}};
}
J inspect(const J& state,const J& p) {
    J items=J::array();
    for(const auto& id:p.at("entity_ids")) {
        auto key=id.get<std::string>();
        const J* a=nullptr;
        if(state.at("actors").contains(key)) a=&state.at("actors").at(key);
        else if(state.contains("lod")&&state.at("lod").at("members").contains(key)) a=&state.at("lod").at("members").at(key);
        if(!a) throw Error("NOT_FOUND","Unknown NPC",{{"entity_id",id}});
        J item={{"entity_id",id}};
        for(auto& c:p.at("channels")) {
            auto name=c.get<std::string>();
            if(a->contains(name)) item[name]=a->at(name);
        }
        items.push_back(item);
    }
    return {{"actors",items},{"tick",p.at("tick")},{"graph_digest",state.at("plan").at("graph_digest")}};
}
J one(const Path& root,J req,const std::string& id) {
    req["targets"]=J::array({id});
    const auto op=req.at("operation").get<std::string>();
    auto& p=req.at("parameters");
    if(op=="game.nav.build"||op=="game.npc.compile") {
        auto file=path(root,"sources",id);
        FileLock lock(file.wstring()+L".lock");
        J data=file_exists(file)?read(file):J::object();
        J result;
        if(op=="game.nav.build") result=build_tiles(data,p);
        else {
            result=compile_graph(p);
            data["plan"]=result;
        }
        atomic_write(file,data.dump());
        return result;
    }
    if(op=="game.nav.path") {
        J data=read(path(root,"sources",p.value("source_id",id)));
        return p.contains("world_id")?world_path(root,req,data):find_path(data,p);
    }
    auto file=path(root,"instances",id);
#ifdef B3D_HAS_PLAY
    const bool play=id.starts_with("play-");
    if(play) {
        if(op=="game.npc.step"||op=="game.crowd.steer")
            throw Error("INVALID_ARGUMENT","Play owns this clock");
        file=play::session_file(root,id);
    }
#endif
    FileLock lock(file.wstring()+L".lock");
    J session={{"tick",0},{"events",J::array()},{"seed",p.value("seed",42ULL)}};
#ifdef B3D_HAS_PLAY
    if(play) session=play::read_session(root,id);
    else
#endif
    if(file_exists(file)) session=read(file);
    if(!session.contains("npc")) {
        if(op=="game.npc.inspect") throw Error("NOT_FOUND","No NPC session");
        init_session(session,{{"npc",p}});
    }
    auto& state=session.at("npc");
    if(p.contains("source_id")) {
        auto source=read(path(root,"sources",p.at("source_id").get<std::string>()));
        if(source.contains("plan")) {
            if(!state.at("actors").empty()&&state.contains("source_id")&&
                source.at("plan").at("graph_digest")!=state.at("plan").at("graph_digest"))
                throw Error("REVISION_CONFLICT","Graph migration required");
            state["plan"]=source.at("plan");
        }
        if(source.contains("nav")) state["nav"]=source.at("nav");
        state["source_id"]=p.at("source_id");
    }
    const auto now=session.at("tick").get<Tick>();
    auto tick=p.at("tick").get<Tick>();
    J result;
    if(op=="game.npc.step") {
        if(tick<=now||tick-now>3600) throw Error("INVALID_ARGUMENT","Expected next tick within 3600 steps");
        if(p.contains("agents")&&now!=0) throw Error("REVISION_CONFLICT","Agents already initialized");
        for(auto key:{"targets","bodies","partitions","workers","steer_module","stimuli","blocked_passages","ready_cells","blocked_ids","lod_input"})
            if(p.contains(key)) state[key]=p.at(key);
        J binding={{"steer_module",state.at("steer_module")}};
        if(p.contains("steer_module_sha256")) binding["steer_module_sha256"]=p.at("steer_module_sha256");
        auto registration=bind_steering(state,binding);
        J log=J::array();
        advance_session(session,tick,log);
        result={{"tick",tick},{"events",log},{"actors",state.at("actors")},{"lod",state.value("lod_result",J::object())},
            {"registration",std::move(registration)}};
    } else if(op=="game.crowd.steer") {
        result=steer(state,p);
        state["steer_module"]=result.at("steer_module");
    } else {
        if(tick!=now) throw Error("REVISION_CONFLICT","Only committed tick is available",{{"tick",now}});
        if(op=="game.npc.inspect") return inspect(state,p);
        if(op=="game.crowd.configure") {
            state["instance_id"]=id;
            result=configure(state,p);
        }
        else result=control(state,p);
    }
#ifdef B3D_HAS_PLAY
    if(play) play::write_session(root,session);
    else
#endif
        atomic_write(file,session.dump());
    return result;
}
}
bool handles(std::string_view op) {
    return op=="game.crowd.simulate"||op=="game.nav.build"||op=="game.nav.path"||op=="game.npc.compile"||op=="game.npc.control"||
        op=="game.npc.inspect"||op=="game.npc.step"||op=="game.crowd.steer"||op=="game.crowd.configure";
}
J operation(const Path& root,const J& request) {
    J items=J::array();
    if(!request.contains("targets")||request.at("targets").empty()) throw Error("EMPTY_TARGET","Specify NPC targets");
    if(request.at("operation")=="game.crowd.simulate") {
        if(request.at("parameters").value("scenario","city")!="city") {
#if defined(B3D_HAS_WORLD) && defined(B3D_HAS_PLAY) && defined(B3D_HAS_PHYSICS)
            return simulate_island(request);
#else
            throw Error("CAPABILITY_UNAVAILABLE","Island crowds require world, play, physics and NPC");
#endif
        }
#ifdef B3D_HAS_PLAY
        try {return simulate_cities(request);}
        catch(const J::exception&) {throw Error("INVALID_ARGUMENT","Invalid coastal city input");}
#else
        throw Error("CAPABILITY_UNAVAILABLE","Coastal cities require assets, physics, play and NPC");
#endif
    }
    for(auto& target:request.at("targets")) {
        try {
            auto item=one(root,request,target.get<std::string>());
            item["target"]=target;
            items.push_back(item);
        } catch(const Error& e) {
            if(request.at("targets").size()==1) throw;
            items.push_back({{"target",target},{"error",{{"code",e.code},{"message",e.what()},{"details",e.details}}}});
        } catch(const J::exception&) {
            if(request.at("targets").size()==1) throw;
            items.push_back({{"target",target},{"error",{{"code","INVALID_ARGUMENT"}}}});
        }
    }
    for(const auto& item:items) if(item.contains("error"))
        throw Error("PARTIAL","NPC target failures",{{"items",items}});
    return {{"items",items}};
}
}
