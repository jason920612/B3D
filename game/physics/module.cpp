#include "module.hpp"
#include "solver.hpp"
#if defined(_WIN32)
#include <windows.h>
#elif defined(__linux__)
#include <time.h>
#endif
#include "world.hpp"
#include "query.hpp"
#include "src/platform.hpp"
#include <chrono>
#include <set>
namespace b3d::physics {
namespace {
// Measured separately from the monotonic wall clock. Never put timing
// or cycle counters in the authoritative snapshot or replay digest.
std::uint64_t cpu_sample(){
#if defined(_WIN32)
    ULONG64 cycles=0;
    return QueryThreadCycleTime(GetCurrentThread(),&cycles)?cycles:0;
#elif defined(__linux__)
    timespec t{};
    if(clock_gettime(CLOCK_THREAD_CPUTIME_ID,&t)!=0) return 0;
    return std::uint64_t(t.tv_sec)*1000000000ULL+std::uint64_t(t.tv_nsec);
#else
    return 0;
#endif
}
J percentiles(std::vector<double>& values){
    std::sort(values.begin(),values.end());
    auto q=[&](double p){return values[size_t(std::ceil(p*values.size()))-1];};
    return {{"p50",q(.50)},{"p95",q(.95)},{"p99",q(.99)}};
}
void require(bool ok,const char* field){
    if(!ok) throw Error("INVALID_ARGUMENT","Invalid physics request",{{"field",field}});
}
Tick number(const J& obj,const char* key,Tick fallback){
    if(!obj.contains(key))return fallback;
    auto& v=obj.at(key);
    require(v.is_number_integer()&&v>=0&&v<=9007199254740991ULL,key);
    return v.get<Tick>();
}
Path path(const Path& root,const std::string& id){
    return root/"physics"/(sha256(id)+".json");
}
J read(const Path& file){
    if(!file_exists(file))throw Error("NOT_FOUND","Missing physics instance");
    return J::parse(read_file(file));
}
J commands(const J& log,Tick tick){
    J result=J::array();
    for(auto& i:log){
        auto start=i.at("tick").get<Tick>();
        if(start>tick)break;
        if(tick-start<i.value("duration_ticks",Tick{1})) result.push_back(i);
    }
    return result;
}
void cancelled(const Path& root,const J& request){
    if(cancellation_requested(root,request))throw Error("CANCELLED","Physics request cancelled");
}
J restore(const J& db,Tick tick){
    if(tick==db.at("world").at("tick"))return db.at("world");
    if(tick>db.at("world").at("tick")||tick<db.at("snapshots").front().at("tick"))
        throw Error("NOT_FOUND","Physics snapshot unavailable",{{"tick",tick}});
    const J* source=&db.at("snapshots").front();
    for(auto& entry:db.at("snapshots")){
        if(entry.at("tick")>tick)break;
        source=&entry;
    }
    J w=*source;
    for(Tick t=w.at("tick").get<Tick>();t<tick;++t)step(w,commands(db.at("log"),t+1));
    return w;
}
J inspect(const J& w,const J& p){
    J frame={{"tick",w.at("tick")},{"digest",sha256(w.dump())}};
    if(p.contains("fields")){
        require(p.at("fields").is_array(),"fields");
        for(auto& k:p.at("fields")){
            auto key=k.get<std::string>();
            if(w.contains(key))frame[key]=w.at(key);
        }
    }else frame.update(w);
    if(p.contains("entity_id")&&frame.contains("bodies")){
        auto& arr=frame.at("bodies");
        arr.erase(std::remove_if(arr.begin(),arr.end(),[&](auto& j){
            return j.at("entity_id")!=p.at("entity_id");
        }),arr.end());
    }
    return frame;
}
void accept(J& db,const J& p){
    auto& log=db.at("log");
    Tick current=db.at("world").at("tick");
    J inputs=p.contains("intents")?p.at("intents"):p.contains("kind")?J::array({p}):J::array();
    require(inputs.is_array(),"intents");
    for(auto i:inputs){
        require(i.is_object(),"intent");
        for(auto key:{"expected_tick","ticks","trace"}) i.erase(key);
        auto id=i.at("entity_id").get<std::string>();
        auto source=i.value("source","local");
        require(!id.empty()&&!source.empty(),"source");
        i["source"]=source;
        i["tick"]=number(i,"tick",current+1);
        i["sequence"]=number(i,"sequence",log.size()+1);
        i["duration_ticks"]=number(i,"duration_ticks",1);
        require(i.at("duration_ticks")>0&&i.at("duration_ticks")<=1000000,"duration_ticks");
        require(i.at("kind")!="impulse"||i.at("duration_ticks")==1,"duration_ticks");
        auto prior=std::find_if(log.begin(),log.end(),[&](auto& j){
            return j.at("source")==source&&j.at("sequence")==i.at("sequence");
        });
        if(prior!=log.end()){
            if(*prior!=i) throw Error("IDEMPOTENCY_CONFLICT","Input sequence reused with different data");
            continue;
        }
        if(i.at("tick")<=current) throw Error("REVISION_CONFLICT","Input tick already committed");
        log.push_back(std::move(i));
    }
    std::sort(log.begin(),log.end(),[](const J& a,const J& b){
        for(auto k:{"tick","source","sequence"}) if(a.at(k)!=b.at(k))return a.at(k)<b.at(k);
        return false;
    });
}
J run(const Path& root,const J& req,const std::string& id){
    auto op=req.at("operation").get<std::string>();
    auto& p=req.at("parameters");
    auto file=path(root,id);
    FileLock lock(Path(file).replace_extension(".lock"));
    J db;
    J backend_change;
    if(op=="game.physics.configure"){
        if(file_exists(file))throw Error("REVISION_CONFLICT","Configure a new instance or branch");
        J w;
        if(p.contains("restore_from")){
            auto old=read(path(root,p.at("restore_from").get<std::string>()));
            Tick t=number(p,"tick",old.at("world").at("tick"));
            w=restore(old,t);
            auto prior=w.at("backend").get<std::string>(),next=p.value("backend",prior);
            if(!supported_backend(next))
                throw Error("CAPABILITY_UNAVAILABLE","Unknown physics backend",{{"backend",next}});
            if(next!=prior){
                // Keep persistent-contact identities so a branch cannot
                // reapply restitution. Invalidate only solver-dependent data.
                w["backend"]=next;
                w.erase("stats");
                for(auto& e:w["contacts"]) if(e.contains("normal_impulse_ns")){
                    e["normal_impulse_ns"]=0.;
                    e["tangent_impulse_ns"]=V{};
                }
                backend_change={{"from",prior},{"to",next},{"tick",t},{"warm_start",false}};
            }
            db["log"]=J::array();
            for(auto& i:old.at("log")) if(i.at("tick")<=t)db["log"].push_back(i);
        }else{
            require(number(p,"tick",0)==0,"tick");
            w=configure(p);
            db["log"]=J::array();
        }
        db["snapshots"]=J::array({w});
        db["initial_tick"]=w.at("tick");
        db["world"]=std::move(w);
    }else db=read(file);
    auto& w=db.at("world");
    Tick now=w.at("tick");
    if((req.contains("base_revision")&&req.at("base_revision")!=db.value("revision",""))||
       now!=number(p,"expected_tick",now)) throw Error("REVISION_CONFLICT","Physics instance changed",{{"tick",now}});
    J result;
    if(op=="game.physics.query"){
        result=query(restore(db,number(p,"tick",now)),p);
    }else if(op=="game.physics.inspect"){
        if(p.contains("start_tick")||p.contains("end_tick")){
            auto a=number(p,"start_tick",0),b=number(p,"end_tick",now);
            require(a<=b&&b-a<=4096,"tick_range");
            if(b>now)throw Error("NOT_FOUND","Uncommitted tick");
            J frame=restore(db,a),frames=J::array();
            size_t bytes=0;
            for(auto t=a;t<=b;++t){
                cancelled(root,req);
                if(t>a)step(frame,commands(db.at("log"),t));
                auto output=inspect(frame,p);
                bytes+=output.dump().size();
                if(bytes>48*1024*1024)throw Error("RESOURCE_EXHAUSTED","Request a smaller tick range");
                frames.push_back(std::move(output));
            }
            result={{"frames",std::move(frames)},{"tick",now}};
        }else result=inspect(restore(db,number(p,"tick",now)),p);
    }else{
        if(op=="game.physics.configure"){
            result["capabilities"]={{"backend",w.at("backend")},{"dt",J::array({1,60})},
                {"precision","binary64"},{"orientation","yaw"},
                {"three_axis_spin","centered_isotropic_dynamic_sphere"},
                {"box3d",{{"field","orientation_xyzw"},{"modes",{"static","kinematic","dynamic"}},
                           {"inertia","principal_local"},{"free_rotation","implicit_midpoint_cayley"},
                           {"joints",false},{"controller_contact",false},{"max_segments",4096}}},
                {"energy_guard",{{"scope","island_impulse_and_projection"},{"absolute_j",1e-6},{"relative",1e-4}}},
                {"query_sweep",{{"probe","box"},{"axis","rotation_axis_world"},{"angle","angle_rad"},
                                {"targets",{"sphere","box","capsule","static_mesh"}}}},
                {"joints",{"ball","fixed","hinge"}},
                {"static_only",{"static_mesh","compound","convex"}},{"pairs",J::array()}};
            if(!backend_change.is_null()) result["backend_change"]=backend_change;
            const bool block=w.at("backend")=="block";
            result["capabilities"]["solver_id"]=block?"block.ldlt.1":"projected.sor.1";
            result["capabilities"]["broadphase"]=w.at("backend")=="reference"?"all_pairs":"sweep_x";
            result["capabilities"]["narrowphase"]="shared.ccd";
            result["capabilities"]["joint_solver"]="shared.projected";
            if(block){
                result["capabilities"]["max_contacts_per_island"]=block_row_limit;
                result["capabilities"]["warm_start"]=false;
                result["capabilities"]["fallback"]=false;
            }
            std::vector<std::string> kinds={"sphere","capsule","box","static_mesh"};
            for(size_t i=0;i<3;++i)for(size_t k=i;k<kinds.size();++k)
                result["capabilities"]["pairs"].push_back({{"a",kinds[i]},{"b",kinds[k]},
                    {"discrete",true},{"linear",true},{"trigger",true},
                    {"yaw",k==3&&i!=2?"centered_only":"segmented"}});
        }
        if(op=="game.physics.intent"){
            accept(db,p);
            auto n=number(p,"ticks",1);
            require(n<=100000,"ticks");
            std::vector<double> durations,cpu;
            durations.reserve(n); cpu.reserve(n);
            J trace=J::array();
            for(Tick t=now+1;t<=now+n;++t){
                cancelled(root,req);
                auto cpu_begin=cpu_sample();
                auto start=std::chrono::steady_clock::now();
                step(w,commands(db.at("log"),t));
                durations.push_back(std::chrono::duration<double,std::micro>(std::chrono::steady_clock::now()-start).count());
                auto cpu_end=cpu_sample();
                if(cpu_begin&&cpu_end>=cpu_begin){
                    double delta=static_cast<double>(cpu_end-cpu_begin);
#if defined(__linux__)
                    delta/=1000.;
#endif
                    cpu.push_back(delta);
                }
                if(t%240==0)db["snapshots"].push_back(w);
                if(p.value("trace",false))trace.push_back(sha256(w.dump()));
            }
            if(!durations.empty()){
                result["step_us"]=percentiles(durations);
                if(cpu.size()==durations.size()){
#if defined(_WIN32)
                    result["thread_cycles"]=percentiles(cpu);
#elif defined(__linux__)
                    result["cpu_step_us"]=percentiles(cpu);
#endif
                }
            }
            if(!trace.empty())result["trace"]=std::move(trace);
            result["accepted"]=db.at("log").size();
        }
        db["revision"]=sha256(w.dump()+db.at("log").dump());
        auto bytes=db.dump();
        if(bytes.size()>240*1024*1024)throw Error("RESOURCE_EXHAUSTED","Physics storage limit");
        cancelled(root,req);
        atomic_write(file,bytes);
        result.update(inspect(w,p));
    }
    result["revision"]=db.at("revision");
    result["instance_id"]=id;
    return result;
}
}
bool handles(std::string_view op){
    return op=="game.physics.configure"||op=="game.physics.intent"||op=="game.physics.query"||op=="game.physics.inspect";
}
J operation(const Path& root,const J& request){
    if(!request.contains("targets")||request.at("targets").empty())throw Error("EMPTY_TARGET","Specify physics instances");
    J items=J::array();
    size_t failed=0;
    for(auto& target:request.at("targets")){
        try {items.push_back(run(root,request,target.get<std::string>()));}
        catch(const Error& e){
            if(request.at("targets").size()==1)throw;
            ++failed;
            items.push_back({{"instance_id",target},{"error",{{"code",e.code},{"message",e.what()},{"details",e.details}}}});
        }
    }
    if(failed)throw Error(failed<items.size()?"PARTIAL":items[0].at("error").at("code").get<std::string>(),
                         "Physics target failed",{{"items",items}});
    return {{"items",std::move(items)}};
}
}
