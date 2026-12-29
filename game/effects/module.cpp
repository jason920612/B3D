#include "common.hpp"
#include "src/platform.hpp"
#include <algorithm>
#include <array>
#include <chrono>
#include <cmath>
#include <map>
#include <tuple>
#ifdef _WIN32
#include <windows.h>
#include <psapi.h>
#endif

namespace b3d::effects {
namespace {
using Clock=std::chrono::steady_clock;
struct Domain {
    int phase;
    bool cosmetic;
    void (*init)(J&);
    void (*step)(J&,const J&,Frame&);
};
const std::map<std::string,Domain> domains{
    {"fracture",{0,false,fracture_init,fracture_step}},
    {"cloth",{1,false,deform_init,deform_step}},
    {"soft",{1,false,deform_init,deform_step}},
    {"ccd",{1,false,deform_init,deform_step}},
    {"liquid",{2,false,liquid_init,liquid_step}},
    {"hair",{3,true,visual_init,visual_step}},
    {"particles",{4,true,visual_init,visual_step}}
};
void require(bool ok,std::string field) {
    if(!ok) throw Error("INVALID_ARGUMENT","Invalid effects input",{{"field",field}});
}
Tick count(const J& n,const std::string& key,Tick max=9007199254740991ULL) {
    require(n.is_number_integer() && n>=0 && n.get<Tick>()<=max,key);
    return n.get<Tick>();
}
std::string name(const J& p,const std::string& key) {
    require(p.contains(key)&&p.at(key).is_string(),key);
    auto x=p.at(key).get<std::string>();
    require(!x.empty() && x.size()<=256 && x.find('\0')==std::string::npos,key);
    return x;
}
void finite(const J& data) {
    if(data.is_structured()) for(auto& v:data) finite(v);
    else if(data.is_number_float()&&!std::isfinite(data.get<double>()))
        throw Error("EXECUTION_FAILED","Non-finite result");
}
J dock_systems() {
    return J::array({
        {{"type","fracture"},{"system_id","gate"}},
        {{"type","cloth"},{"system_id","sail"}},
        {{"type","soft"},{"system_id","fender"}},
        {{"type","liquid"},{"system_id","tank"},{"buoy",true}},
        {{"type","particles"},{"system_id","dust"}}
    });
}
std::string digest(const J& w) {
    J a={{"tick",w.at("tick")},{"events",w.at("events")},{"stage",w.at("stage")},{"wind",w.at("wind")}};
    for(auto& [id,s]:w.at("systems").items())
        if(s.at("authority")=="authoritative") a["systems"][id]=s;
    return sha256(a.dump());
}
J compile(const J& p) {
    auto profile=p.value("profile","custom");
    require(profile=="custom"||profile=="dock","profile");
    auto systems=p.value("systems",profile=="dock"?dock_systems():J::array());
    auto budget=p.value("budget",J::object());
    require(budget.is_object(),"budget");
    auto slots=count(budget.value("authoritative",J(64)),"authoritative",64);
    auto particles=count(budget.value("particles",J(512)),"particles",65536);
    auto bytes=count(budget.value("snapshot_bytes",J(16*1024*1024)),"snapshot_bytes",48*1024*1024);
    require(systems.is_array()&&!systems.empty()&&systems.size()<=64,"systems");
    auto wind=p.value("wind",J::array({1.,0.,0.}));
    require(wind.is_array()&&wind.size()==3,"wind");
    for(auto& v:wind) require(v.is_number()&&std::abs(v.get<double>())<=1000,"wind");
    J w={{"profile",profile},{"tick",count(p.at("tick"),"tick")},{"systems",J::object()},
        {"wind",wind},{"stage",0},{"events",J::array()},{"order",J::array()},
        {"budget",{{"particles",particles},{"authoritative",slots},{"snapshot_bytes",bytes}}}};
    size_t used=0;
    for(auto s:systems) {
        auto id=name(s,"system_id"), type=name(s,"type");
        require(!w.at("systems").contains(id),"system_id");
        auto backend=s.value("backend",p.value("backend","cpu"));
        if(!domains.contains(type)||(backend!="cpu"&&backend!="audit"))
            throw Error("CAPABILITY_UNAVAILABLE","Unsupported effects domain or backend",{{"system_id",id}});
        auto d=domains.at(type);
        std::string authority=d.cosmetic?"cosmetic":"authoritative";
        if(s.value("authority",authority)!=authority || s.value("precision","f64")!="f64" ||
           (s.value("coupling","one_way")!="one_way" &&
            !(type=="liquid" && s.value("coupling","one_way")=="two_way")))
            throw Error("CAPABILITY_UNAVAILABLE","Unsupported authority, precision or coupling",{{"system_id",id}});
        if(!d.cosmetic && ++used>slots)
            throw Error("RESOURCE_EXHAUSTED","Authority system budget exceeded",{{"system_id",id},{"required",used}});
        s["authority"]=authority;
        s["entity_id"]=s.contains("entity_id")?name(s,"entity_id"):id;
        s["group"]=s.contains("group")?name(s,"group"):"dock";
        s["backend"]=backend;
        s["backend_version"]=1;
        d.init(s);
        finite(s);
        w["systems"][id]=std::move(s);
    }
    for(int phase=0;phase<=4;++phase)
        for(auto& [id,s]:w.at("systems").items()) {
            if(s.contains("partition_system_id")) {
                auto key=name(s,"partition_system_id");
                require(w.at("systems").contains(key)&&w.at("systems").at(key).at("type")=="fracture","partition_system_id");
            }
            if(domains.at(s.at("type").get<std::string>()).phase==phase) w["order"].push_back(id);
        }
    w["authority_cost"]=used;
    w["digest"]=digest(w);
    if(w.dump().size()>bytes) throw Error("RESOURCE_EXHAUSTED","Initial effects snapshot exceeds budget");
    return w;
}
void step(J& w,const J& inputs,bool measure,bool audit=false) {
    Tick tick=w.at("tick").get<Tick>()+1;
    Frame f{tick,1./60,w.at("wind"),w.at("budget").at("particles").get<unsigned>(),J::array()};
    J metrics=J::object();
    for(auto& key:w.at("order")) {
        auto id=key.get<std::string>();
        auto& s=w.at("systems").at(id);
        auto d=domains.at(s.at("type").get<std::string>());
        J local=J::array();
        for(auto& input:inputs) if(input.at("system_id")==key) local.push_back(input);
        auto start=Clock::now();
        try {
            auto n=f.events.size();
            if(audit||s.at("backend")=="audit") {
                J reference=s;
                Frame copy=f;
                d.step(reference,local,copy);
                d.step(s,local,f);
                if(s!=reference||f.events!=copy.events||f.particle_budget!=copy.particle_budget)
                    throw Error("EXECUTION_FAILED","Replay mismatch");
            } else d.step(s,local,f);
            if(d.cosmetic&&f.events.size()!=n) throw Error("EXECUTION_FAILED","Cosmetic event escaped");
            for(auto i=n;i<f.events.size();++i) {
                auto& e=f.events[i];
                e["system_id"]=id;
                e["tick"]=tick;
                if(!e.contains("event_id")) e["event_id"]=id+"/"+std::to_string(tick)+"/"+std::to_string(i);
                if(e.at("kind")=="fracture.break") {
                    e["invalidate"]={"navigation","collision","contact_cache","shadow","lighting","acceleration","history"};
                    e["route_status"]="pending";
                }
            }
            finite(s);
        } catch(const Error& er) {
            auto details=er.details;
            details.update({{"system_id",id},{"group",s.at("group")},{"tick",tick}});
            throw Error(er.code,er.what(),details);
        }
        if(measure) metrics[id]=std::chrono::duration<double,std::micro>(Clock::now()-start).count();
    }
    w["events"]=std::move(f.events);
    w["tick"]=tick;
    for(auto& e:w.at("events")) if(e.at("kind")=="buoy.rise"&&w.at("stage")==4) w["stage"]=5;
    w["digest"]=digest(w);
    if(measure) w["duration_us"]=std::move(metrics);
}
J select(const J& state,const J& p) {
    J out=state;
    auto& systems=out.at("systems");
    auto fields=p.value("fields",J::array());
    require(fields.is_array(),"fields");
    auto skip=count(p.value("offset",J(0)),"offset");
    auto limit=count(p.value("limit",J(64)),"limit",64);
    std::size_t matched=0;
    for(auto it=systems.begin();it!=systems.end();) {
        auto& s=it.value();
        if((p.contains("system_id")&&p.at("system_id")!=it.key()) ||
           (p.contains("group")&&s.at("group")!=p.at("group")) ||
           (p.contains("entity_id")&&s.at("entity_id")!=p.at("entity_id")) ||
           ++matched<=skip||matched>skip+limit) { it=systems.erase(it);continue; }
        if(!fields.empty()) {
            J obj=J::object();
            for(auto& field:fields) {
                auto k=field.get<std::string>();
                if(s.contains(k)) obj[k]=s.at(k);
            }
            s=std::move(obj);
        }
        ++it;
    }
    out["total_systems"]=matched;
    return out;
}
void check_cancel(const Path& root,const J& q) {
    if(cancellation_requested(root,q)) throw Error("CANCELLED","Effects operation cancelled");
}
J execute(const Path& root,const J& q,const std::string& id) {
    auto op=q.at("operation").get<std::string>();
    auto& p=q.at("parameters");
    Path dir=root/"effects"/sha256(id);
    FileLock lock(dir/"write.lock");
    auto current=dir/"head";
    auto base=file_exists(current)?read_file(current):"";
    bool inspect=op=="game.effects.inspect";
    if(!inspect&&q.contains("base_revision")&&q.at("base_revision")!=base)
        throw Error("REVISION_CONFLICT","Stale effects revision",{{"current",base}});
    auto rev=inspect?p.value("revision",base):base;
    if(!rev.empty()) require(rev.size()==64&&rev.find_first_not_of("0123456789abcdef")==std::string::npos,"revision");
    Path path=dir/(rev+".json");
    if(!rev.empty()&&!file_exists(path)) throw Error("NOT_FOUND","Unknown effects revision");
    J state=rev.empty()?J::object():J::parse(read_file(path));
    J out={{"instance_id",id},{"revision",rev}};
    check_cancel(root,q);
    if(op=="game.effects.configure") {
        auto runtime=load(root,id);
        if(!base.empty()&&!q.contains("base_revision"))
            throw Error("REVISION_CONFLICT","Reconfiguration requires base_revision",{{"current",base}});
        J initial=compile(p);
        state={{"world",initial},{"source",p},{"initial",initial},{"pending",J::object()},
               {"accepted",J::object()},{"world_id",runtime.at("world_id")},{"chunks",J::array()}};
        out["state"]=initial;
    } else if(rev.empty()) throw Error("NOT_FOUND","No configured effects for instance");
    else {
        J& w=state.at("world");
        auto now=w.at("tick").get<Tick>();
        if(op=="game.effects.trigger") {
            auto sid=name(p,"system_id"),source=name(p,"source");
            auto seq=count(p.at("sequence"),"sequence"),tick=count(p.at("tick"),"tick");
            auto key=J::array({source,seq}).dump();
            out["accepted_key"]=key;
            out["scheduled_tick"]=tick;
            if(state.at("accepted").contains(key)) {
                if(state.at("accepted").at(key)!=p) throw Error("IDEMPOTENCY_CONFLICT","Trigger key reused");
                out["duplicate"]=true;
                return out;
            }
            require(tick>now&&tick-now<=1000000,"tick");
            require(w.at("systems").contains(sid),"system_id");
            require(w.at("systems").at(sid).at("entity_id")==name(p,"entity_id"),"entity_id");
            auto kind=name(p,"kind");
            require(kind=="load"||kind=="release"||kind=="flow"||kind=="emit","kind");
            require(p.at("payload").is_object(),"payload");
            // 在隔離副本拒絕不支援的輸入，實際提交仍重驗同一步的所有載荷。
            auto s=w.at("systems").at(sid);
            Frame preview{tick,1./60,w.at("wind"),w.at("budget").at("particles").get<unsigned>(),J::array()};
            try { domains.at(s.at("type").get<std::string>()).step(s,J::array({p}),preview); }
            catch(const Error& e) { if(e.code!="EXECUTION_FAILED") throw; }
            state["accepted"][key]=p;
            state["pending"][std::to_string(tick)].push_back(p);
        } else if(op=="game.effects.step") {
            auto steps=count(p.at("steps"),"steps",3600);
            require(steps>0,"steps");
            auto slots=count(p.value("authoritative",J(64)),"authoritative",64);
            if(slots<w.at("authority_cost").get<Tick>()) throw Error("RESOURCE_EXHAUSTED","Insufficient authority budget");
            bool route=p.contains("positions_m");
            if(route) {
                require(w.at("profile")=="dock"&&!state.at("source").contains("systems")&&
                    p.at("positions_m").is_array()&&p.at("positions_m").size()==steps,"positions_m");
            }
            std::string chunk;
            for(Tick i=0;i<steps;++i) {
                check_cancel(root,q);
                auto key=std::to_string(now+i+1);
                auto inputs=state.at("pending").value(key,J::array());
                std::sort(inputs.begin(),inputs.end(),[](const J& a,const J& b){
                    return std::tie(a.at("source"),a.at("sequence"))<std::tie(b.at("source"),b.at("sequence"));
                });
                state.at("pending").erase(key);
                if(route) {
                    require(inputs.empty(),"route_with_pending_trigger");
                    J position=p.at("positions_m").at(i);
                    require(position.is_array()&&position.size()==3,"position_m");
                    for(auto& v:position) require(v.is_number(),"position_m");
                    state["positions"][key]=position;
                }
                if(state.contains("positions")&&state.at("positions").contains(key)) {
                    require(inputs.empty(),"route_with_pending_trigger");
                    J session={{"tick",now+i+1},{"position_m",state.at("positions").at(key)},
                               {"dock_enabled",true},{"measure_effects",true},{"effects",w}};
                    dock_tick(session);
                    w=std::move(session.at("effects"));
                } else step(w,inputs,true);
                auto raw=w.dump();
                if(raw.size()>w.at("budget").at("snapshot_bytes").get<Tick>())
                    throw Error("RESOURCE_EXHAUSTED","Snapshot budget exceeded",{{"tick",now+i+1},{"bytes",raw.size()}});
                chunk+=raw+"\n";
                if(chunk.size()>48*1024*1024) throw Error("RESOURCE_EXHAUSTED","Reduce effects batch length");
                if(p.value("trace",false)) out["frames"].push_back(w);
            }
            auto hash=sha256(chunk);
            atomic_write(dir/(hash+".frames"),chunk);
            state["chunks"].push_back({{"first",now+1},{"last",now+steps},{"hash",hash}});
#ifdef _WIN32
            PROCESS_MEMORY_COUNTERS counters{};
            if(K32GetProcessMemoryInfo(GetCurrentProcess(),&counters,sizeof(counters)))
                out["host_peak_working_set_bytes"]=counters.PeakWorkingSetSize;
#endif
        } else {
            auto target=count(p.value("tick",J(now)),"tick");
            auto first=state.at("initial").at("tick").get<Tick>();
            if(target>now||target<first) throw Error("NOT_FOUND","No effects snapshot at tick");
            J frame=target==first?state.at("initial"):w;
            for(auto& c:state.at("chunks")) if(target>=c.at("first").get<Tick>()&&target<=c.at("last").get<Tick>()) {
                auto hash=c.at("hash").get<std::string>();
                auto chunk=read_file(dir/(hash+".frames"));
                if(sha256(chunk)!=hash) throw Error("EXECUTION_FAILED","Corrupt effects snapshot");
                size_t pos=0;
                for(auto t=c.at("first").get<Tick>();t<target;++t) pos=chunk.find('\n',pos)+1;
                frame=J::parse(chunk.substr(pos,chunk.find('\n',pos)-pos));
                break;
            }
            if(inspect) {
                out["state"]=select(frame,p);
                out["snapshot"]=rev+"/"+std::to_string(target);
                if(p.value("inputs",false)) out["inputs"]=state.at("accepted");
                if(p.value("inputs",false)&&state.contains("positions")) out["positions_m"]=state.at("positions");
                return out;
            }
            w=std::move(frame);
            auto& chunks=state.at("chunks");
            while(!chunks.empty()&&chunks.back().at("first")>target) chunks.erase(chunks.end()-1);
            if(!chunks.empty()) chunks.back()["last"]=target;
            state["pending"]=J::object();
            for(auto& input:state.at("accepted")) if(input.at("tick")>target)
                state["pending"][std::to_string(input.at("tick").get<Tick>())].push_back(input);
        }
    }
    state["parent"]=base;
    auto bytes=state.dump();
    if(bytes.size()>48*1024*1024) throw Error("RESOURCE_EXHAUSTED","Effects state exceeds limit");
    auto version=sha256(bytes);
    atomic_write(dir/(version+".json"),bytes);
    check_cancel(root,q);
    atomic_write(current,version);
    out.update({{"revision",version},{"tick",state.at("world").at("tick")},{"digest",state.at("world").at("digest")}});
    return out;
}
}
bool handles(std::string_view op) {
    return op=="game.effects.configure"||op=="game.effects.trigger"||op=="game.effects.inspect"||
           op=="game.effects.step"||op=="game.effects.restore";
}
J operation(const Path& root,const J& q) {
    require(handles(q.at("operation").get<std::string>()),"operation");
    require(q.contains("targets")&&!q.at("targets").empty(),"targets");
    J items=J::array();
    size_t failures=0;
    for(auto& id:q.at("targets")) {
        try { items.push_back(execute(root,q,id.get<std::string>())); }
        catch(const Error& e) {
            if(q.at("targets").size()==1) throw;
            items.push_back({{"instance_id",id},{"error",failure("",e).at("error")}});
            ++failures;
        } catch(const J::exception& e) {
            Error err("INVALID_ARGUMENT","Invalid effects parameter",{{"reason",e.what()}});
            if(q.at("targets").size()==1) throw err;
            items.push_back({{"instance_id",id},{"error",failure("",err).at("error")}});
            ++failures;
        }
    }
    if(failures) throw Error("PARTIAL","Some effects instances failed",{{"items",items}});
    return {{"items",std::move(items)}};
}

namespace {
void bind_head(J& w,const J& session) {
    if(!session.contains("animation")||!session.at("animation").contains("actors")) return;
    auto& actors=session.at("animation").at("actors");
    auto id=session.value("player_id","p1");
    if(!actors.contains(id)) return;
    auto& actor=actors.at(id);
    if(!actor.contains("pose")||!actor.at("pose").contains("bones")) return;
    auto& bones=actor.at("pose").at("bones");
    auto key=bones.contains("head")?"head":"Head";
    if(!bones.contains(key)) return;
    auto& bone=bones.at(key);
    auto p=actor.value("position_m",session.at("position_m")).get<std::array<double,3>>();
    auto offset=bone.at("translation").get<std::array<double,3>>();
    auto q=bone.at("rotation").get<std::array<double,4>>();
    for(int i=0;i<3;++i) p[i]+=offset[i];
    auto& systems=w.at("systems");
    if(!systems.contains("hair")) {
        J hair={{"type","hair"},{"system_id","hair"},{"entity_id",id},{"group","dock"},
                {"backend","cpu"},{"authority","cosmetic"},{"head",p}};
        visual_init(hair);
        systems["hair"]=std::move(hair);
        w["order"].push_back("hair");
    }
    systems["hair"]["head"]=p;
    systems["hair"]["head_yaw_rad"]=std::atan2(2*(q[3]*q[2]+q[0]*q[1]),1-2*(q[1]*q[1]+q[2]*q[2]));
}
// 木柵使用同一組形狀供 M9 角色掃掠與 M10 畫面。其餘表面取已提交的形變與水位。
void dock_parts(J& w) {
    J solids=J::array(),decor=J::array();
    auto part=[](J& list,std::string id,J center,J size,int color) {
        list.push_back({{"id","dock/"+id},{"center",center},{"size",size},{"color",color}});
    };
    auto& systems=w.at("systems");
    for(auto& shell:systems.at("gate").at("shells")) {
        auto lo=shell.at("min").get<std::array<double,3>>(),hi=shell.at("max").get<std::array<double,3>>();
        part(solids,shell.at("id").get<std::string>(),
             {-8+(lo[1]+hi[1])/2,29+(lo[0]+hi[0])/2,1+(lo[2]+hi[2])/2},
             {hi[1]-lo[1],hi[0]-lo[0],hi[2]-lo[2]},0x975026);
    }
    int i=0;
    for(auto& v:systems.at("sail").at("vertices")) {
        auto p=v.get<std::array<double,3>>();
        part(decor,"sail/"+std::to_string(i++),{-6+p[1],32+p[0],1.2+p[2]},{.04,.48,.48},0xf5dc91);
    }
    double h=systems.at("fender").at("height"),width=1/std::sqrt(h);
    part(decor,"fender",{-4,32,h/2},{width,width,h},0xc35a29);
    auto& tank=systems.at("tank");
    double level=tank.at("level_m"),z=tank.at("buoy_z_m");
    part(decor,"tank",{-2,32,level/2},{1,1,level},0x267eaa);
    part(decor,"buoy",{-2,32,z+.2},{.23,.23,.4},w.at("stage")==5?0x32f070:0xff4622);
    for(auto& p:systems.at("dust").at("live")) {
        auto x=p.at("x").get<std::array<double,3>>();
        double size=p.at("size");
        if(size>0) part(decor,"dust/"+std::to_string(p.at("id").get<Tick>()),
            {-8+x[1],29+x[0],1+x[2]},{size,size,size},0xd2bf95);
    }
    w["solids"]=std::move(solids);
    w["decor"]=std::move(decor);
}
}
void dock_tick(J& session) {
    if(!session.value("dock_enabled",false)) return;
    auto tick=session.at("tick").get<Tick>();
    if(!tick) return;
    const auto cap=count(session.value("particle_budget",J(512)),"particle_budget",65536);
    const auto slots=count(session.value("dock_slots",J(64)),"dock_slots",64);
    if(slots<4) throw Error("RESOURCE_EXHAUSTED","Dock requires four authoritative systems",
        {{"tick",tick},{"required",4},{"available",slots}});
    auto& saved=session["effects"];
    if(!saved.is_null()&&saved.at("tick")==tick) return;
    J w=saved.is_null()?compile({{"profile","dock"},{"tick",tick-1},{"budget",{{"particles",cap},{"authoritative",slots}}}}):saved;
    require(w.at("tick").get<Tick>()+1==tick,"dock_tick");
    if(session.contains("particle_budget")) w["budget"]["particles"]=cap;
    if(session.contains("dock_slots")) w["budget"]["authoritative"]=slots;
    auto& pos=session.at("position_m");
    auto at_point=[&](double x,double y){return std::hypot(pos.at(0).get<double>()-x,pos.at(1).get<double>()-y)<=1.3;};
    J inputs=J::array();
    auto fire=[&](std::string id,std::string kind,J payload) {
        inputs.push_back({{"tick",tick},{"source","player"},{"sequence",tick*2+inputs.size()},{"entity_id",id},
            {"system_id",id},{"kind",kind},{"payload",payload}});
    };
    int stage=w.at("stage");
    if(stage==0&&at_point(-8,29)) {
        fire("gate","load",{{"work_j",10},{"point",{0,0,0}}});
    } else if(stage==1&&at_point(-6,32)) {
        fire("sail","load",{{"point",{0,0,0}},{"force",{0,2,0}},{"duration",5}});
        w["stage"]=2;
    } else if(stage==2&&at_point(-4,32)) {
        fire("fender","load",{{"height",.8},{"duration",15}});
        w["stage"]=3;
    } else if(stage==3&&at_point(-2,32)) {
        fire("fender","release",J::object());
        fire("tank","flow",{{"rate_m3_s",.3},{"duration_ticks",60}});
        w["stage"]=4;
    }
    bind_head(w,session);
    step(w,inputs,session.value("measure_effects",false),
         session.value("dock_showcase",false)&&session.value("dock_audit",false));
    for(auto& e:w.at("events")) if(e.at("kind")=="fracture.break") {
        w["stage"]=1;
        for(J* point:{&e.at("position"),&e.at("old_bounds").at("min"),&e.at("old_bounds").at("max"),
                      &e.at("new_bounds").at("min"),&e.at("new_bounds").at("max")}) {
            auto p=point->get<std::array<double,3>>();
            *point={p[1]-8,p[0]+29,p[2]+1};
        }
    }
    w["position_m"]=pos;
    dock_parts(w);
    w["digest"]=digest(w);
    saved=std::move(w);
    if(session.value("dock_showcase",false)) dock_presentation(session);
}
}
