#include "module.hpp"
#include "trace.hpp"
#include "controls.hpp"
#include "island.hpp"
#include "audio/island.hpp"
#include "graph/graph.hpp"
#include "assets/loader.hpp"
#include "storage.hpp"
#ifdef _WIN32
#include <windows.h>
#else
#include <spawn.h>
#include <sys/wait.h>
#include <thread>
extern char** environ;
#endif
#ifdef B3D_HAS_WORLD
#include "world/stream.hpp"
#endif

namespace b3d::play {
namespace {
std::string utf8(const Path& p) {
    auto u=p.u8string();
    return {reinterpret_cast<const char*>(u.data()),u.size()};
}
J describe(const J& s) {
#ifdef _WIN32
    auto window_backend="win32";
#else
    auto window_backend="sdl2";
#endif
    return {{"instance_id",s.at("instance_id")},{"world_id",s.at("world_id")},{"manifest_digest",s.at("manifest_digest")},
            {"player_id","p1"},{"tick",s.at("tick")},{"mode",s.at("mode")},{"stopped",s.at("stopped")},
            {"backend",s.at("mode")=="windowed"?window_backend:"headless"}};
}
J resolve(const Path& root,const std::string& world,const std::string& digest) {
    auto loaded=assets::load(root,digest);
    if(loaded.at("world_id")!=world) throw Error("REVISION_CONFLICT","Manifest belongs to another world");
    return loaded;
}
J start(const Path& root,const std::string& id,J p,bool restore) {
    const auto backend=p.value("backend","auto");
    if(backend!="auto"&&backend!="software"&&backend!="vulkan"&&backend!="d3d12")
        throw Error("INVALID_ARGUMENT","Unknown window backend");
    if(backend!="auto"&&p.value("mode","headless")!="windowed")
        throw Error("INVALID_ARGUMENT","Window rendering options require windowed mode");
    J s;
    if(restore) {
        s=load_json(location(root,"save-",id));
        release(s,"restore");
        s["instance_id"]="play-"+uuid();
        s["mode"]=p.value("mode","headless");
        s["manual"]=p.value("manual",false);
        s["stopped"]=false;
        s.erase("trace");
    } else {
        p["world_id"]=id;
        s=create_session(p);
        if(p.contains("lift_door")) {
            if(!p.at("lift_door").is_string()||s.at("manifest_digest")=="builtin")
                throw Error("INVALID_ARGUMENT","Lift door requires a compiled world");
            s["lift_door"]=p.at("lift_door");
        }
        s["workspace"]=p.value("workspace","");
        s["branch"]=p.value("branch","main");
        s["graph"]=graph::read_source(root);
    }
    if(s.at("manifest_digest")!="builtin")
        bind_island_asset(s,resolve(root,s.at("world_id"),s.at("manifest_digest")));
    auto instance=s.at("instance_id").get<std::string>();
    if(s.at("mode")=="windowed") {
        s["trace"]=instance+".jsonl";
        if(!s.at("manual").get<bool>())
            bind_player(s,{{"player_id","p1"},{"controller","device"},{"until_tick",1ULL<<60}},"local");
    }
    write_session(root,s);
    if(s.at("mode")=="windowed") {
        try {window_launch(root,instance,backend);}
        catch(...) {s["stopped"]=true;write_session(root,s);throw;}
    }
    return describe(s);
}
J one(const Path& root,const std::string& id,const std::string& op,const J& p) {
    if(op=="game.play.start"||op=="game.play.restore") return start(root,id,p,op=="game.play.restore");
    auto guard=session_file(root,id);
    guard+=".lock";
    FileLock lock(guard);
    auto s=read_session(root,id);
    if(p.contains("expected_tick") && p.at("expected_tick")!=s.at("tick"))
        throw Error("REVISION_CONFLICT","Stale tick",describe(s));
    if(op=="game.play.entities") {
        const auto& ids=p.at("entity_ids");
        if(!ids.is_array()||ids.empty()||ids.size()>256)
            throw Error("INVALID_ARGUMENT","Expected 1..256 explicit entity IDs");
        // Authoring reads are separate from the player observation and its policy.
        auto result=describe(s);
        auto scene=island_scene(s);
        if(s.at("manifest_digest")!="builtin")
            merge_island_asset(scene,s,resolve(root,s.at("world_id"),s.at("manifest_digest")));
        result["island"]=scene.at("metadata");
        const auto& nodes=scene.at("nodes");
        result["entities"]=J::object();
        const auto colliders=island_bodies(s,false);
        for(const auto& name:ids) {
            auto key=name.get<std::string>();
            if(!nodes.contains(key)) throw Error("NOT_FOUND","Missing play entity",{{"entity_id",key}});
            const auto& node=nodes.at(key);
            const auto& m=node.at("matrix");
            result["entities"][key]={{"position_m",{m.at(3),m.at(7),m.at(11)}},{"matrix",m},
                                       {"parent",node.at("parent")},{"visible",node.at("visible")}};
            if(node.contains("source")) result["entities"][key]["source"]=node.at("source");
            if(s.value("lift_door","")==key || key.starts_with("city/") || key.starts_with("road/span-")) {
                const std::string collision_id=key.starts_with("road/span-")?"road":key;
                for(const auto& b:colliders) if(b.entity_id==collision_id)
                    result["entities"][key]["collision"]={{"center_m",b.p},{"size_m",b.half*2.}};
            }
            if(node.contains("light")) {
                auto& entity=result["entities"][key];
                entity["light"]=node.at("light");
                entity["lighting"]=nullptr;
                if(scene.contains("lights")) for(const auto& light:scene.at("lights"))
                    if(light.at("id")==key) entity["lighting"]=light;
            }
        }
        return result;
    }
    if(op=="game.player.observe") {
        if(p.at("player_id")!="p1") throw Error("PERMISSION_DENIED","Unknown player");
        auto o=observe(s);
        if(p.contains("input_seq")) {
            auto key=std::to_string(p.at("input_seq").get<Tick>());
            if(!s.contains("receipts")||!s.at("receipts").contains(key)) throw Error("NOT_FOUND","Input receipt missing");
            o["receipt"]=s.at("receipts").at(key);
        }
        if(p.contains("fields")) {
            auto subset=describe(s);
            for(const auto& key:p.at("fields")) {
                auto k=key.get<std::string>();
                if(!o.contains(k)) throw Error("INVALID_ARGUMENT","Unknown observation field",{{"field",k}});
                subset[k]=o.at(k);
            }
            return subset;
        }
        return o;
    }
    if(op=="game.play.save") {
        auto save="save-"+uuid();
        atomic_write(location(root,"save-",save),s.dump());
        auto result=describe(s);
        result["snapshot_id"]=save;
        result["digest"]=digest(s);
        return result;
    }
    if(s.at("stopped")==true&&op!="game.play.stop") throw Error("REVISION_CONFLICT","Session has ended");
    auto now=s.at("tick").get<Tick>();
    auto n=p.value("ticks",36000ULL);
    if(n<1||n>36000) throw Error("INVALID_ARGUMENT","Expected 1..36000 ticks");
    J result=J::object();
    if(op=="game.player.bind") result=bind_player(s,p,"local");
    else if(op=="game.input.submit") {
        if(s.value("controls",J::object()).value("controller","")!="cli")
            throw Error("PERMISSION_DENIED","CLI control required");
        result=submit_input(s,p,"local");
    }
    else if(op=="game.play.update") {
        if(p.at("target_tick")<=now || s.contains("pending")) throw Error("REVISION_CONFLICT","Invalid update boundary");
        auto next=resolve(root,s.at("world_id"),p.at("manifest_digest"));
        J bindings=J::object();
        if(s.contains("lift_door")) bindings["lift_door"]=s.at("lift_door");
        bind_island_asset(bindings,next);
        if(bindings.value("door_bindings",J::object())!=s.value("door_bindings",J::object()))
            throw Error("REVISION_CONFLICT","Door collision changes require a new play session");
        if(s.at("manifest_digest")!="builtin"&&!assets::compatible(resolve(root,s.at("world_id"),s.at("manifest_digest")),next))
            throw Error("REVISION_CONFLICT","Incompatible manifest");
        s["pending"]={{"manifest_digest",p.at("manifest_digest")},{"target_tick",p.at("target_tick")}};
        result["pending"]=s.at("pending");
    } else if(op=="game.play.step") {
        if(!p.contains("ticks")) throw Error("INVALID_ARGUMENT","Missing tick count");
        audio::Island sound(false);
        for(Tick i=0;i<n;++i) {
            scheduled_tick(s);
            sound.step(s,s.at("events"));
#ifdef B3D_HAS_WORLD
            if(s.contains("stream_instance_id")) world::follow(root,s);
#endif
        }
        s["audio"]["inspect"]=sound.inspect();
        result["observation"]=observe(s);
    } else if(op=="game.play.run") {
        auto c=s.value("controls",J::object());
        if(c.contains("caller")&&(c.at("controller")!="bot"||c.at("until_tick")<now+n))
            throw Error("PERMISSION_DENIED","Bind bot control for the run");
        Path trace;
        if(p.value("trace",true)) {
            s["trace"]="trace-"+uuid()+".jsonl";
            trace=root/"play"/s.at("trace").get<std::string>();
        }
        result=simulate(s,n,trace,{},root);
        s["audio"]["inspect"]=result.at("audio");
        if(!trace.empty()) result["trace"]=utf8(trace);
    } else if(op=="game.play.stop") {
        release(s,"stop");
        s["stopped"]=true;
        result["events"]=s.at("event_log");
        result["source_updated"]=false;
        if(s.contains("trace")) result["trace"]=utf8(root/"play"/s.at("trace").get<std::string>());
    } else throw Error("INVALID_ARGUMENT","Unknown play operation");
    write_session(root,s);
    result.update(describe(s));
    return result;
}
}
bool handles(std::string_view op) {
    return (op.starts_with("game.play.")&&op!="game.play.capture")||op.starts_with("game.player.")||
        op=="game.input.submit"||op.starts_with("game.graph.")||op.starts_with("game.audio.");
}
J operation(const Path& root,const J& q) {
    auto op=q.at("operation").get<std::string>();
    if(op.starts_with("game.graph.")) return graph::operation(root,q);
    if(op.starts_with("game.audio.")) return audio::operation(root,q);
    if(!q.contains("targets")||q.at("targets").empty()) throw Error("EMPTY_TARGET","Specify island targets");
    J items=J::array();
    size_t errors=0;
    auto params=q.at("parameters");
    if(op=="game.play.start") {
        params["workspace"]=q.value("workspace","");
        params["branch"]=q.value("branch","main");
    }
    for(auto& t:q.at("targets")) {
        try {items.push_back(one(root,t,op,params));}
        catch(const Error& e) {
            if(q.at("targets").size()==1) throw;
            ++errors;
            items.push_back({{"target",t},{"error",{{"code",e.code},{"message",e.what()},{"details",e.details}}}});
        }
    }
    if(errors) throw Error("PARTIAL","Island target failures",{{"items",items}});
    J result=items.size()==1?items.front():J::object();
    result["items"]=std::move(items);
    return result;
}
void window_launch(const Path& root,const std::string& id,const std::string& backend) {
#ifdef _WIN32
    auto exe=exe_path().parent_path()/L"b3d-island.exe";
    std::wstring cmd=L"\""+exe.wstring()+L"\" --root \""+root.wstring()+L"\" --instance "+std::wstring(id.begin(),id.end());
    cmd+=L" --backend "+std::wstring(backend.begin(),backend.end());
    STARTUPINFOW si{};
    si.cb=sizeof(si);
    PROCESS_INFORMATION pi{};
    if(!CreateProcessW(exe.c_str(),cmd.data(),nullptr,nullptr,FALSE,CREATE_NO_WINDOW,nullptr,nullptr,&si,&pi))
        throw Error("CAPABILITY_UNAVAILABLE","Cannot launch b3d-island.exe",{{"win32",GetLastError()}});
    CloseHandle(pi.hThread);
    CloseHandle(pi.hProcess);
#else
    auto path=(exe_path().parent_path()/"b3d-island").string();
    std::string location=root.string(),instance=id;
    char root_key[]="--root",id_key[]="--instance",backend_key[]="--backend";
    auto selected=backend;
    char* args[]={path.data(),root_key,location.data(),id_key,instance.data(),backend_key,selected.data(),nullptr};
    pid_t pid{};
    if(auto rc=posix_spawn(&pid,path.c_str(),nullptr,nullptr,args,environ))
        throw Error("CAPABILITY_UNAVAILABLE","Cannot launch SDL player",{{"errno",rc}});
    std::thread([pid]{int status=0;while(waitpid(pid,&status,0)<0&&errno==EINTR) {}}).detach();
#endif
}
}
