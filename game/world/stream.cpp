#include "world/stream.hpp"
#include "world/module.hpp"
#include "world/generate.hpp"
#include "src/platform.hpp"
#include "src/math.hpp"
#ifdef B3D_HAS_PHYSICS
#include "physics/ccd.hpp"
#endif
#include <algorithm>
#include <chrono>
#include <cmath>
#include <future>
#include <map>
#include <memory>
#include <mutex>
#include <set>
#include <tuple>
#ifdef _WIN32
#include <windows.h>
#undef far
#endif

namespace b3d::world {
namespace {
using Clock=std::chrono::steady_clock;
using S=std::string;
using Keys=std::set<S>;
using V=std::array<double,3>;
using Chunk=std::shared_ptr<const J>;
using Cache=std::map<S,Chunk>;
using U=std::uint64_t;

double elapsed(Clock::time_point start) {
    return std::chrono::duration<double,std::milli>(Clock::now()-start).count();
}
void check(bool condition,const S& field) {
    if(!condition) throw Error("INVALID_ARGUMENT","Invalid stream input",{{"field",field}});
}
U amount(const J& j,const S& field,U fallback=0) {
    if(!j.contains(field)) return fallback;
    auto& n=j.at(field);
    check(n.is_number_unsigned() || (n.is_number_integer() && n.get<std::int64_t>()>=0),field);
    return n.get<U>();
}
V vector3(const J& a) {
    check(a.is_array()&&a.size()==3,"vector");
    V v=a.get<V>();
    for(double value:v) check(std::isfinite(value)&&std::abs(value)<1.e12,"vector");
    return v;
}
S key(std::int64_t x,std::int64_t y) { return std::to_string(x)+","+std::to_string(y); }
WorldPoint point(const J& j,double width) {
    auto n=normalize(j,width);
    WorldPoint p;
    for(int i=0;i<3;i++) p.cell[i]=std::stoll(n.at("cell").at(i).get<S>());
    p.offset_m=n.at("local").get<V>();
    return p;
}
J json_point(const WorldPoint& p) {
    return {{"cell",{std::to_string(p.cell[0]),std::to_string(p.cell[1]),std::to_string(p.cell[2])}},{"local",p.offset_m}};
}
WorldPoint anchor(const S& id) {
    auto pos=id.find(',');
    check(pos!=S::npos,"cell_id");
    auto x=std::stoll(id.substr(0,pos)),y=std::stoll(id.substr(pos+1));
    check(id==key(x,y),"cell_id");
    return {{x,y,0},{}};
}
V distance(WorldOrigin origin,WorldPoint p) {
    auto r=origin.relative(p);
    return {r.x,r.y,r.z};
}
V times(V v,double f){for(auto& a:v) a*=f; return v;}
double length(V v){return std::hypot(v[0],v[1],v[2]);}
WorldPoint moved(WorldOrigin o,WorldPoint p,V d) {return o.moved(p,{d[0],d[1],d[2]});}

// 掃掠以包住任意旋轉的球半徑向外擴張，所有計算均相對於起點。
template<class F> void cover(WorldOrigin o,WorldPoint p,V d,double r,F visit) {
    const auto lo=o.moved(p,{std::min(0.,d[0])-r,std::min(0.,d[1])-r,0});
    const auto hi=o.moved(p,{std::max(0.,d[0])+r,std::max(0.,d[1])+r,0});
    U sx=U(hi.cell[0])-U(lo.cell[0]),sy=U(hi.cell[1])-U(lo.cell[1]);
    check(sx<4096&&sy<4096&&(sx+1)*(sy+1)<=4096,"swept_cells");
    for(std::int64_t i=0;U(i)<=sx;++i)
        for(std::int64_t j=0;U(j)<=sy;++j) visit(key(lo.cell[0]+i,lo.cell[1]+j));
}
S instance(const J& q) {
    const auto& targets=q.at("targets");
    check(targets.size()==1,"targets");
    return targets.at(0).get<S>();
}
Path folder(const Path& root,const S& id){return root/"world-stream"/sha256(id);}
J old_state(const Path& dir) {
    if(!file_exists(dir/"state.json"))
        return {{"tick",0},{"sources",J::object()},{"active",J::array()},{"ready",J::object()},
                {"since",J::object()},{"generation",0},{"dynamic",J::object()},{"references",J::object()}};
    return J::parse(read_file(dir/"state.json"));
}

struct Demand {
    Keys sources,layers;
    bool required=false;
    int priority=-1000000;
    Tick deadline=UINT64_MAX;
};
using Demands=std::map<S,Demand>;
void require_cell(Demands& needs,const S& cell,const S& source,const Keys& layers,
                  bool mandatory,int priority,Tick deadline) {
    auto& n=needs[cell];
    n.sources.insert(source);
    n.layers.insert(layers.begin(),layers.end());
    n.priority=std::max(n.priority,priority);
    n.deadline=std::min(n.deadline,deadline);
    n.required|=mandatory;
    check(needs.size()<=4096,"cells");
}
void collect(Demands& needs,const S& id,const J& src,WorldOrigin o,double dt,
             double observed,const J& cells,Tick tick) {
    auto layers=src.value("layers",Keys{"collision","simulation","visual"});
    check(!layers.empty(),"layers");
    for(const auto& name:layers)
        check(Keys{"collision","simulation","visual","navigation","terrain","physics","render"}.contains(name),"layer");
    const int priority=src.value("priority",0);
    check(priority>=-1000000&&priority<=1000000,"priority");
    const Tick deadline=amount(src,"deadline_tick",tick);
    const bool mandatory=!src.value("prefetch_only",false);
    auto request=[&](const S& c,bool required){
        if(required||cells.contains(c)) require_cell(needs,c,id,layers,required,priority,deadline);
    };
    if(src.contains("cells")){
        for(auto& c:src.at("cells")) request(c.get<S>(),mandatory);
        check(src.at("cells").is_array()&&!src.at("cells").empty(),"cells");
    }
    if(src.contains("position")){
        auto center=point(src.at("position"),o.cell_size_m);
        const double radius=double(amount(src,"radius",0)),far=double(amount(src,"prefetch",0));
        check(radius<=31&&far<=31,"radius");
        cover(o,center,{},radius*o.cell_size_m,[&](const S& c){request(c,mandatory);});
        const auto v=vector3(src.value("velocity_mps",J::array({0,0,0})));
        auto speed=length(v);
        double brake=src.value("brake_mps2",6.);
        check(brake>0,"brake_mps2");
        double ahead=std::max(observed,src.value("load_p95_ms",0.))/1000.+speed/(2*brake)+dt;
        double sweep=src.value("sweep_radius_m",0.);
        check(sweep>=0,"sweep_radius_m");
        cover(o,center,times(v,dt),sweep,[&](const S& c){request(c,mandatory);});
        cover(o,center,times(v,ahead),radius*o.cell_size_m,[&](const S& c){request(c,false);});
        if(far>radius) cover(o,center,{},far*o.cell_size_m,[&](const S& c){request(c,false);});
    } else check(src.contains("cells"),"position");
}
J source_set(const J& prev,const J& input,Tick tick) {
    J sources=prev;
    for(auto it=sources.begin();it!=sources.end();)
        if(amount(it.value(),"release_tick",UINT64_MAX)<=tick) it=sources.erase(it); else ++it;
    check(input.is_array()&&input.size()<=1024,"sources");
    Keys ids;
    for(auto& s:input) {
        auto id=s.at("source_id").get<S>();
        check(!id.empty()&&id.size()<=256&&ids.insert(id).second,"source_id");
        auto action=s.value("action","update");
        if(action=="release") sources.erase(id);
        else {
            check(action=="update"||action=="add"||action=="teleport","action");
            if(action=="add") check(!sources.contains(id),"source_id");
            if(action=="update"&&sources.contains(id)){
                if(s.contains("position")) sources[id].erase("cells");
                if(s.contains("cells")) sources[id].erase("position");
                sources[id].update(s);
            } else sources[id]=s;
        }
    }
    check(sources.size()<=1024,"sources");
    return sources;
}

struct Usage {
    U ram=0,vram=0,io=0,cpu=0;
    J json() const {return {{"ram_bytes",ram},{"vram_bytes",vram},{"io_bytes",io},{"cpu_us",cpu}};}
    void add(const Usage& b){ram+=b.ram;vram+=b.vram;io+=b.io;cpu+=b.cpu;}
    J deficit(const Usage& quota) const {
        J d=J::object();
        if(ram>quota.ram) d["ram_bytes"]=ram-quota.ram;
        if(vram>quota.vram) d["vram_bytes"]=vram-quota.vram;
        if(io>quota.io) d["io_bytes"]=io-quota.io;
        if(cpu>quota.cpu) d["cpu_us"]=cpu-quota.cpu;
        return d;
    }
};
Usage limits(const J& b) {
    check(b.is_object(),"budget");
    return {amount(b,"ram_bytes",4ull<<30),amount(b,"vram_bytes",3ull<<30),
            amount(b,"io_bytes",512ull<<20),amount(b,"cpu_us",1000000)};
}
struct Resident {
    Cache pages;
    Usage usage;
    S revision;
};
std::mutex host_lock;
std::map<Path,Resident> resident;
struct Page {
    S id;
    Chunk chunk;
    double ms;
    S error;
};
Page fetch(const Path& root,const J& manifest_data,const S& id) {
    const auto start=Clock::now();
    try {
        auto data=read_cell(root,manifest_data,id);
        if(data.at("cell_id")!=id) return {id,{},elapsed(start),"CELL_MISMATCH"};
        return {id,std::make_shared<J>(std::move(data)),elapsed(start),""};
    } catch(const Error& e) {return {id,{},elapsed(start),e.code};}
      catch(const J::exception&) {return {id,{},elapsed(start),"CORRUPT_CELL"};}
}

// A timed-out worker owns its immutable input and can never write Session state.
// Keep it alive until the read completes, so destroying a future cannot block
// the publication thread. Bound outstanding work even across different worlds.
struct Flight {
    Path owner;
    S id;
    U generation,ram;
    std::future<std::pair<Clock::time_point,Page>> work;
    bool expired=false;
};
using Job=std::shared_ptr<Flight>;
std::mutex flight_lock;
std::vector<Job> flights;
std::vector<std::pair<Path,J>> notices;
void reap_locked() {
    std::erase_if(flights,[](const Job& job){
        if(job.use_count()!=1) return false;
        if(job->work.valid() && job->work.wait_for(std::chrono::milliseconds(0))!=std::future_status::ready)
            return false;
        if(job->expired) {
            S status="failed";
            try {
                auto page=job->work.get().second;
                status=page.error.empty()?"ready":page.error;
            } catch(const std::exception&) {}
            if(notices.size()==128) notices.erase(notices.begin());
            notices.emplace_back(job->owner,J{{"generation",job->generation},{"cell_id",job->id},{"status",status}});
        }
        return true;
    });
}
struct FlightUsage { U own=0,total=0,bytes=0,own_bytes=0; };
FlightUsage collect_reads(const Path& owner,J& discarded) {
    std::lock_guard guard(flight_lock);
    reap_locked();
    std::erase_if(notices,[&](auto& entry){
        if(entry.first!=owner) return false;
        discarded.push_back(entry.second);
        return true;
    });
    FlightUsage usage;
    for(const auto& job:flights) if(job->owner.parent_path()==owner.parent_path()) {
        usage.bytes+=job->ram;
        ++usage.total;
        if(owner==job->owner) {++usage.own;usage.own_bytes+=job->ram;}
    }
    return usage;
}
Job submit_read(const Path& owner,const Path& root,const J& cells,const S& id,U generation,
                U bytes,const ReadGate& gate,U host_slots) {
    std::lock_guard guard(flight_lock);
    reap_locked();
    auto group=std::count_if(flights.begin(),flights.end(),[&](const Job& job){
        return job->owner.parent_path()==owner.parent_path();
    });
    if(flights.size()>=32||U(group)>=host_slots) return {};
    auto job=std::make_shared<Flight>();
    job->owner=owner;job->id=id;job->generation=generation;job->ram=bytes;
    job->work=std::async(std::launch::async,[root,id,gate,digest=cells.at(id)] {
        if(gate) gate(id);
        auto page=fetch(root,{{"cells",{{id,digest}}}},id);
        return std::pair{Clock::now(),std::move(page)};
    });
    flights.push_back(job);
    return job;
}

// 用同一參考點處理一組剛體。遊戲層保留完整來源資料，物理層只看本地座標。
void sweep_set(Demands& demands,const J& bodies,WorldOrigin o,double dt,Tick tick) {
    check(bodies.is_array()&&bodies.size()<=512,"bodies");
    Keys unique;
    for(auto& b:bodies) {
        auto id=b.at("entity_id").get<S>();
        check(unique.insert(id).second&&!id.empty(),"entity_id");
        auto& s=b.at("shape");
        auto kind=s.at("kind").get<S>();
        check(kind=="box"||kind=="sphere"||kind=="capsule","shape");
        auto v=vector3(b.value("velocity_mps",J::array({0,0,0})));
        double radius=kind=="box"?length(vector3(s.at("half_m"))):s.at("radius_m").get<double>()+s.value("half_height_m",0.);
        if(s.contains("offset_m")) radius+=length(vector3(s.at("offset_m")));
        check(radius>0,"radius");
        cover(o,point(b.at("position"),o.cell_size_m),times(v,dt),radius,[&](const S& c){
            require_cell(demands,c,"body:"+id,{"collision"},true,1000000,tick);
        });
    }
}
void simulate(J& result,J bodies,WorldOrigin o,const Cache& chunks,const Demands& needs,
              double dt,Tick tick,const J& dynamic,const J& state) {
    if(bodies.empty()) return;
#ifndef B3D_HAS_PHYSICS
    (void)result;(void)o;(void)chunks;(void)needs;(void)dt;(void)tick;(void)dynamic;(void)state;
    throw Error("CAPABILITY_UNAVAILABLE","Rebuild with physics for rigid bodies");
#else
    check(dt==physics::dt,"step");
    o.position=point(bodies.front().at("position"),o.cell_size_m);
    J source=J::object(),items=J::array();
    for(auto& b:bodies){
        auto id=b.at("entity_id").get<S>();
        source[id]=b;
        b["position_m"]=relative(b.at("position"),json_point(o.position),o.cell_size_m);
        b.erase("position");
        items.push_back(b);
    }
    Keys static_ids;
    for(auto& [c,page]:chunks) {
        if(!needs.contains(c)||!needs.at(c).required||!needs.at(c).layers.contains("collision")) continue;
        for(auto& proxy:page->at("collision")){
            auto id=proxy.at("entity_id").get<S>();
            if(!static_ids.insert(id).second) continue;
            auto p=moved(o,anchor(c),vector3(proxy.at("local")));
            items.push_back({{"entity_id",id},{"position_m",distance(o,p)},
                {"shape",{{"kind","box"},{"half_m",proxy.at("half_extent")}}}});
        }
    }
    auto world=physics::configure({{"bodies",items},{"gravity_mps2",{0,0,0}},
                                  {"joints",dynamic.value("joints",J::array())}});
    Keys ids;
    for(auto& b:world.at("bodies")) ids.insert(b.at("body_id").get<S>());
    // 聯絡點跟著物理原點平移。跨格的持續接觸不能再次發送 begin。
    if(state.contains("physics_origin")){
        auto old=point(state.at("physics_origin"),o.cell_size_m);
        for(auto contact:state.at("contacts")){
            auto& pair=contact.at("pair");
            if(!ids.contains(pair.at(0).get<S>())||!ids.contains(pair.at(1).get<S>())) continue;
            auto witness=moved(o,old,vector3(contact.at("point_m")));
            contact["point_m"]=distance(o,witness);
            world["contacts"].push_back(std::move(contact));
        }
    }
    world["tick"]=tick-1;
    physics::step(world,J::array());
    J next=J::array();
    for(auto b:world.at("bodies")){
        auto id=b.at("entity_id").get<S>();
        if(!source.contains(id)) continue;
        J pos=json_point(moved(o,o.position,vector3(b.at("position_m"))));
        b["position"]=pos;b["owner_cell"]=cell_key(pos);
        b.erase("position_m");
        next.push_back(std::move(b));
    }
    result["physics_origin"]=json_point(o.position);
    result["bodies"]=std::move(next);
    result["contacts"]=world.at("contacts");
    result["events"]=world.at("events");
#endif
}

// 閉區間 AABB。缺格的最近可能命中若與已知命中同距，也不能宣告命中。
double entry(V d,V center,V half,double max_m) {
    double near_t=0,far_t=max_m;
    for(int axis=0;axis<3;axis++) {
        auto low=center[axis]-half[axis],high=center[axis]+half[axis];
        if(d[axis]==0){
            if(low>0||high<0) return INFINITY;
        } else {
            double a=low/d[axis],b=high/d[axis];
            near_t=std::max(near_t,std::min(a,b));
            far_t=std::min(far_t,std::max(a,b));
            if(near_t>far_t) return INFINITY;
        }
    }
    return near_t;
}
J ray(const J& q,WorldOrigin o,const Cache& chunks) {
    o.position=point(q.at("origin"),o.cell_size_m);
    auto d=vector3(q.at("direction"));
    const auto m=q.at("max_m").get<double>();
    check(length(d)>0&&m>0&&m<=1.e6,"ray");
    d=times(d,1/length(d));
    std::map<S,double> unknown;
    std::pair<double,S> best{INFINITY,""};
    cover(o,o.position,times(d,m),1.e-8,[&](const S& c){
        if(!chunks.contains(c)){
            const double h=o.cell_size_m/2;
            auto z=distance(o,anchor(c));
            auto t=entry(d,{z[0]+h,z[1]+h,0},{h,h,m},m);
            if(std::isfinite(t)) unknown[c]=t;
            return;
        }
        for(auto& proxy:chunks.at(c)->at("collision")) {
            auto p=moved(o,anchor(c),vector3(proxy.at("local")));
            auto t=entry(d,distance(o,p),vector3(proxy.at("half_extent")),m);
            best=std::min(best,std::pair{t,proxy.at("entity_id").get<S>()});
        }
    });
    Keys missing;
    for(auto& [cell,t]:unknown) if(t<=best.first) missing.insert(cell);
    J out={{"missing",missing},{"status",missing.empty()?"complete":"incomplete"},{"hit",nullptr}};
    if(missing.empty()){
        out["hit"]=std::isfinite(best.first);
        if(std::isfinite(best.first)){
            out["entity_id"]=best.second;
            out["t_m"]=best.first;
            out["position"]=json_point(moved(o,o.position,times(d,best.first)));
        }
    }
    return out;
}

struct Session {
    Path root,dir;
    S id;
    J state,world;
    Resident current;
    WorldOrigin o;
    double dt;
    Usage host_used;
    std::vector<double> latencies;
    bool changed=false;

    Session(const Path& root_,const S& id_,const J& p):root(root_),dir(folder(root,id_)),id(id_),state(old_state(dir)){
        auto runtime=load(root,id);
        check(runtime.at("status")=="running","instance");
        auto revision=state.value("revision",p.value("revision",""));
        const auto checkpoint=root/"world"/"environment"/sha256(id)/"checkpoint.json";
        if(file_exists(checkpoint)){
            auto locked=J::parse(read_file(checkpoint)).at("revision").get<S>();
            if(!revision.empty()&&revision!=locked)
                throw Error("REVISION_CONFLICT","Environment revision already pinned");
            revision=locked;
        }
        if(p.contains("revision")&&p.at("revision")!=revision)
            throw Error("REVISION_CONFLICT","Stream revision already pinned");
        world=manifest(root,runtime.at("world_id").get<S>(),revision);
        o.cell_size_m=world.at("source").value("cell_size",256.);
        dt=runtime.at("step").at("numerator").get<double>()/runtime.at("step").at("denominator").get<double>();
        std::scoped_lock guard(host_lock);
        if(resident.contains(dir)&&resident.at(dir).revision==world.at("revision").get<S>()) current=resident.at(dir);
        for(auto& [other,r]:resident) if(other!=dir&&other.parent_path()==dir.parent_path()){
            host_used.ram+=r.usage.ram;host_used.vram+=r.usage.vram;
        }
        latencies=state.value("load_samples_ms",std::vector<double>{});
    }
    double p95() const {
        if(latencies.empty()) return 0;
        auto sorted=latencies;
        std::sort(sorted.begin(),sorted.end());
        return sorted[size_t(std::ceil(.95*sorted.size()))-1];
    }
    void save(){
        if(!changed) return;
        std::scoped_lock guard(host_lock);
        Usage total=current.usage;
        for(auto& [other,r]:resident) if(other!=dir&&other.parent_path()==dir.parent_path()){
            total.ram+=r.usage.ram;total.vram+=r.usage.vram;
        }
        auto deficit=total.deficit(limits(state.value("budget",J::object()).value("host",J::object())));
        if(!deficit.empty()) throw Error("RESOURCE_EXHAUSTED","Host budget changed before commit",deficit);
        state["load_samples_ms"]=latencies;
        atomic_write(dir/"state.json",state.dump());
        resident[dir]=std::move(current);
    }
    J advance(const J& p,bool observing=false,const ReadGate& gate={}) {
        auto start=Clock::now();
        const Tick before=amount(state,"tick"),tick=amount(p,"tick",before+1);
        if(tick!=before+1||!tick) throw Error("REVISION_CONFLICT","Expected next stream tick",{{"tick",before}});
        const auto gen=amount(state,"generation")+1;
        const auto& cells=world.at("cells");
        J sources=source_set(state.at("sources"),p.value("sources",J::array()),tick);
        Demands needs;
        double observed=p.value("recorded_load_p95_ms",p95());
        for(auto& [name,src]:sources.items()) collect(needs,name,src,o,dt,observed,cells,tick);
        auto bodies=p.value("bodies",state.value("bodies",J::array()));
        auto dynamic=state.at("dynamic");
        if(p.contains("dynamic")) dynamic.update(p.at("dynamic"));
        sweep_set(needs,bodies,o,dt,tick);
        const auto refs=p.value("references",state.at("references"));
        const auto budget=p.value("budget",state.value("budget",J::object()));
        const U timeout_ms=amount(budget,"read_timeout_ms");
        check(timeout_ms<=60000,"budget.read_timeout_ms");
        J discarded=J::array();
        auto previous_reads=collect_reads(dir,discarded);
        auto quota=limits(budget);
        quota.ram-=std::min(quota.ram,previous_reads.own_bytes);
        auto host=limits(budget.value("host",J::object()));
        quota.ram=std::min(quota.ram,host.ram-std::min(host.ram,host_used.ram+previous_reads.bytes));
        quota.vram=std::min(quota.vram,host.vram-std::min(host.vram,host_used.vram));
        quota.cpu=std::min(quota.cpu,host.cpu);quota.io=std::min(quota.io,host.io);
        U own_slots=amount(budget,"concurrent",4),host_slots=amount(budget.value("host",J::object()),"concurrent",8);
        auto concurrent=std::min(own_slots-std::min(own_slots,previous_reads.own),
                                 host_slots-std::min(host_slots,previous_reads.total));
        check(concurrent<=32,"concurrent");
        const auto previous=state.at("active").get<Keys>();
        Keys draining;
        for(auto& c:previous) if(!needs.contains(c)){
            bool pinned=refs.contains(c)&&!refs.at(c).empty();
            if(pinned||tick-amount(state.at("since"),c)<amount(budget,"min_resident_ticks",2)){
                require_cell(needs,c,"drain",state.at("ready").at(c).get<Keys>(),true,-1000000,tick);
                draining.insert(c);
            }
        }
        J failures=J::object(),ready=J::object(),requests=J::object(),counts=J::object();
        J since=J::object(),waiting=J::object();
        Keys missing,unloaded,low;
        Cache staged;
        Usage used;
        std::vector<S> order;
        for(auto& [c,n]:needs){
            order.push_back(c);
            requests[c]=n.sources;
            counts[c]=n.sources.size();
        }
        auto wait_list=state.value("waiting",J::object());
        auto age=[&](const S& c){return amount(wait_list,c);};
        auto rank=[&](const S& c){
            auto& n=needs.at(c);
            return std::tuple{!n.required,n.deadline-std::min(n.deadline,age(c)),
                              -std::int64_t(n.priority)-std::int64_t(age(c)),c};
        };
        std::sort(order.begin(),order.end(),[&](auto& a,auto& b){return rank(a)<rank(b);});
        auto fail=[&](const S& c,const S& reason){
            failures[c]={{"state","failed"},{"reason",reason},{"layers",needs.at(c).layers},{"retry_tick",tick}};
            if(needs.at(c).required) missing.insert(c);
            waiting[c]=age(c)+1;
        };
        std::vector<S> pending;
        std::map<S,Usage> cost;
        for(auto& c:order) {
            if(!cells.contains(c)){fail(c,"UNPUBLISHED");continue;}
            bool cached=current.pages.contains(c);
            U bytes=0;
            if(!cached){
                std::error_code ec;
                bytes=std::filesystem::file_size(cell_path(root,cells.at(c).get<S>()),ec);
                if(ec){fail(c,"NOT_FOUND");continue;}
                if(!concurrent){fail(c,"LOAD_LIMIT");continue;}
            }
            auto& n=needs.at(c);
            bool visual=n.layers.contains("visual")||n.layers.contains("render");
            U ram=cached?amount(state.at("page_bytes"),c):bytes*8+4096;
            Usage charge{ram,visual?ram/2:0,bytes,cached?1:std::max<U>(1,bytes/32)};
            cost[c]=charge;
            if(!n.required) {
                auto test=used;
                test.add(charge);
                if(!test.deficit(quota).empty()){fail(c,"PREFETCH_CANCELLED");continue;}
            }
            used.add(charge);
            if(cached) staged[c]=current.pages.at(c);
            else pending.push_back(c);
        }
        if(used.vram>quota.vram) for(auto& [c,charge]:cost)
            if(charge.vram&&!failures.contains(c)&&used.vram>quota.vram){
                low.insert(c);
                used.vram-=charge.vram;
            }
        auto deficit=used.deficit(quota);
        if(!deficit.empty()){
            for(auto& c:order) if(needs.at(c).required) fail(c,"RESOURCE_EXHAUSTED");
            pending.clear();
        }
        auto accept=[&](Page page) {
            if(!page.error.empty()) fail(page.id,page.error);
            else {
                staged[page.id]=page.chunk;
                latencies.push_back(page.ms);
                if(latencies.size()>256) latencies.erase(latencies.begin());
            }
        };
        const auto deadline=Clock::now()+std::chrono::milliseconds(timeout_ms);
        for(size_t i=0;i<pending.size();){
            if(timeout_ms) {
                std::vector<Job> jobs;
                while(i<pending.size()&&jobs.size()<concurrent) {
                    const auto& c=pending[i++];
                    if(Clock::now()>=deadline) {fail(c,"READ_TIMEOUT");continue;}
                    auto job=submit_read(dir,root,cells,c,gen,cost.at(c).ram,gate,host_slots);
                    if(job) jobs.push_back(std::move(job));
                    else fail(c,"LOAD_LIMIT");
                }
                for(auto& job:jobs) {
                    if(job->work.wait_until(deadline)==std::future_status::ready) {
                        std::pair<Clock::time_point,Page> completed;
                        {
                            std::lock_guard guard(flight_lock);
                            completed=job->work.get();
                        }
                        if(completed.first<=deadline) accept(std::move(completed.second));
                        else {
                            fail(job->id,"READ_TIMEOUT");
                            auto& error=completed.second.error;
                            discarded.push_back({{"generation",gen},{"cell_id",job->id},
                                                 {"status",error.empty()?"ready":error}});
                        }
                    }
                    else {
                        std::lock_guard guard(flight_lock);
                        job->expired=true;
                        fail(job->id,"READ_TIMEOUT");
                    }
                }
            } else {
                std::vector<std::future<Page>> tasks;
                while(i<pending.size()&&tasks.size()<concurrent) {
                    auto c=pending[i++];
                    tasks.push_back(std::async(std::launch::async,[this,c]{return fetch(root,world,c);}));
                }
                for(auto& task:tasks) accept(task.get());
            }
        }
        for(auto& [c,page]:staged) {
            if(current.pages.contains(c)) continue;
            const auto base=anchor(c);
            for(auto axis:{0,1}) for(auto dir_sign:{-1,1}){
                auto v=base.cell;
                if((v[axis]==INT64_MAX&&dir_sign>0)||(v[axis]==INT64_MIN&&dir_sign<0)) continue;
                v[axis]+=dir_sign;
                const auto other=key(v[0],v[1]);
                if(staged.contains(other)&&!validate_edges(*page,*staged.at(other)).empty()){
                    fail(c,"EDGE_MISMATCH");
                    break;
                }
            }
        }
        J bytes=J::object();
        Keys active,new_cells;
        for(auto& [c,_]:failures.items()) staged.erase(c);
        for(auto& [c,page]:staged){
            active.insert(c);
            if(!previous.contains(c)) new_cells.insert(c);
            ready[c]=needs.at(c).layers;
        }
        for(auto& c:previous) if(!active.contains(c)) unloaded.insert(c);
        // A restored process can have the same logical active set but no loaded
        // pages. Only reuse the allocation ledger for the exact resident set.
        const bool retained=pending.empty()&&new_cells.empty()&&unloaded.empty()
                            &&state.contains("page_bytes");
        if(!retained) for(const auto& c:active) {
            bytes[c]=cost.at(c).ram;
            since[c]=amount(state.at("since"),c,tick);
        }
        J transitions=J::object();
        for(auto& c:pending){
            transitions[c]={"requested","loading"};
            if(staged.contains(c)) {
                transitions[c].push_back("staged");
                transitions[c].push_back("ready");
            }
        }
        for(auto& [c,_]:failures.items()) {
            if(!transitions.contains(c)) transitions[c]={"requested"};
            transitions[c].push_back("failed");
        }
        J result={{"instance_id",id},{"revision",world.at("revision")},{"generation",gen},{"requested_tick",tick},
                  {"transitions",std::move(transitions)},
                  {"committed",missing.empty()},{"tick",missing.empty()?tick:before},{"missing",missing},
                  {"failures",failures},{"deficit",deficit},{"sources",sources},{"requests",requests},
                  {"reference_counts",counts},{"draining",draining},{"fallback_lod",low},
                  {"estimated",used.json()},{"load_p95_ms",p95()},{"prediction_ms",observed},{"reads",pending.size()}};
        if(timeout_ms || !discarded.empty()) result["discarded_reads"]=std::move(discarded);
        if(observing) {
            Keys required,required_reads;
            for(const auto& [c,demand]:needs) if(demand.required) {
                required.insert(c);
                if(!current.pages.contains(c)) required_reads.insert(c);
            }
            result["required"]=required;
            result["required_reads"]=required_reads;
        }
        state["generation"]=gen;
        changed=true;
        if(!missing.empty()){
            result["active"]=state.at("active");result["ready"]=state.at("ready");
            result["retry_tick"]=tick;
            if(p.contains("query")) result["query"]=ray(p.at("query"),o,current.pages);
            state["blocked"]={{"missing",missing},{"failures",failures},{"deficit",deficit},{"retry_tick",tick}};
            result["step_ms"]=elapsed(start);
            return result;
        }
        if(p.contains("query")) result["query"]=ray(p.at("query"),o,staged);
        simulate(result,bodies,o,staged,needs,dt,tick,dynamic,state);
        Keys dirty;
        if(p.contains("dynamic")&&p.at("dynamic").contains("fractures")){
            for(auto& fracture:p.at("dynamic").at("fractures")) for(auto name:{"old_bounds","new_bounds"}){
                auto& bounds=fracture.at(name);
                auto a=vector3(bounds.at("min")),b=vector3(bounds.at("max"));
                V delta;
                for(int i=0;i<3;i++) {check(b[i]>=a[i],"bounds");delta[i]=b[i]-a[i];}
                cover(o,point(a,o.cell_size_m),delta,1.e-8,[&](const S& c){if(cells.contains(c)) dirty.insert(c);});
            }
        }
        auto cycles=[&]() -> U {
#ifdef _WIN32
            ULONG64 count=0;
            if(observing&&QueryThreadCycleTime(GetCurrentThread(),&count)) return count;
#endif
            return 0;
        };
        const auto cycles_before=cycles();
        const auto commit_start=Clock::now();
        for(auto& c:pending) if(staged.contains(c)) result["transitions"][c].push_back("active");
        for(auto& c:unloaded) result["transitions"][c]={"draining","unloaded"};
        // Move the newly staged layers into the response. A stable cell set
        // can still change its requested layers, so verify them independently.
        const bool same_layers=retained&&state.at("ready")==ready;
        result["active"]=active;
        result["ready"]=std::move(ready);
        result["activated"]=new_cells;
        result["unloaded"]=unloaded;
        result["dirty"]=dirty;
        const auto result_ready=observing?Clock::now():Clock::time_point{};
        J next=J::object();
        next["instance_id"]=id;
        next["revision"]=world.at("revision");
        next["generation"]=gen;
        next["tick"]=tick;
        next["sources"]=std::move(sources);
        if(same_layers) next["ready"]=std::move(state.at("ready"));
        else next["ready"]=result.at("ready");
        if(retained) {
            for(const auto key:{"active","since","page_bytes"}) next[key]=std::move(state.at(key));
        } else {
            next["active"]=result.at("active");
            next["since"]=std::move(since);
            next["page_bytes"]=std::move(bytes);
        }
        next["waiting"]=std::move(waiting);
        next["budget"]=budget;
        next["estimated"]=used.json();
        next["references"]=refs;
        next["reference_counts"]=std::move(counts);
        next["dynamic"]=std::move(dynamic);
        next["dirty"]=result.at("dirty");
        next["draining"]=result.at("draining");
        next["events"]=result.value("events",J::array());
        next["bodies"]=result.value("bodies",J::array());
        state=std::move(next);
        if(result.contains("physics_origin")) {
            state["physics_origin"]=result.at("physics_origin");
            state["contacts"]=result.at("contacts");
        }
        const auto state_ready=observing?Clock::now():Clock::time_point{};
        current={std::move(staged),used,world.at("revision").get<S>()};
        const auto commit_ms=elapsed(commit_start);
        if(observing) {
            const auto used_cycles=cycles()-cycles_before;
            auto between=[](auto a,auto b){return std::chrono::duration_cast<std::chrono::nanoseconds>(b-a).count();};
            result["profile"]={{"result_ns",between(commit_start,result_ready)},
                {"state_ns",between(result_ready,state_ready)},{"stream_cycles",used_cycles}};
        }
        result["commit_ms"]=commit_ms;
        result["step_ms"]=elapsed(start);
        return result;
    }
};
J run(const Path& root,const J& request,const StreamFrame* observer=nullptr,const ReadGate& gate={}) {
    auto id=instance(request);
    const auto& p=request.at("parameters");
    const auto dir=folder(root,id);
    FileLock lock(dir/"stream.lock");
    Session s(root,id,p);
    J result,events=J::array();
    auto process=[&](const J& frame){
        result=s.advance(frame,observer!=nullptr,gate);
        if(observer) (*observer)(result,s.current.pages);
        if(result.at("committed")==true){
            events.push_back({{"tick",result.at("tick")},{"revision",result.at("revision")},
                {"activated",result.at("activated")},{"unloaded",result.at("unloaded")},
                {"input",frame},{"prediction_ms",result.at("prediction_ms")},{"events",result.value("events",J::array())}});
        }
    };
    if(p.contains("route")||p.contains("replay")){
        const bool replay=p.contains("replay");
        auto route=p.value("route",J::object());
        const auto frames=replay?p.at("replay").size():amount(route,"frames");
        check(frames>0&&frames<=10000,"frames");
        J samples=J::array();
        for(size_t index=0;index<frames;++index){
            J frame;
            if(replay){
                auto& record=p.at("replay").at(index);
                if(record.at("revision")!=s.world.at("revision"))
                    throw Error("REVISION_CONFLICT","Replay manifest mismatch");
                frame=record.at("input");
                frame["recorded_load_p95_ms"]=record.at("prediction_ms");
            } else {
                frame={{"tick",p.contains("tick")?amount(p,"tick")+index:amount(s.state,"tick")+1},{"sources",p.at("sources")}};
                if(p.contains("budget")) frame["budget"]=p.at("budget");
                for(auto& source:frame.at("sources")){
                    auto v=vector3(source.at("velocity_mps"));
                    source["position"]=json_point(moved(s.o,point(source.at("position"),s.o.cell_size_m),
                                                        times(v,s.dt*double(index))));
                }
            }
            process(frame);
            J sample={{"tick",result.at("tick")},{"committed",result.at("committed")},
                      {"commit_ms",result.value("commit_ms",0.)},{"step_ms",result.at("step_ms")},
                      {"estimated",result.at("estimated")},{"reads",result.at("reads")},
                      {"missing",result.at("missing")},{"active_count",result.at("active").size()}};
            if(replay&&result.at("committed")==true) {
                auto& expected=p.at("replay").at(index);
                for(auto name:{"tick","activated","unloaded","events"})
                    if(events.back().at(name)!=expected.at(name))
                        throw Error("REPLAY_DIVERGED","Activation or contact differs",{{"index",index},{"field",name}});
            }
            samples.push_back(std::move(sample));
            if(result.at("committed")!=true) break;
        }
        result["samples"]=std::move(samples);
    } else process(p);
    if(!events.empty()){
        auto digest=sha256(events.dump());
        atomic_write(dir/"logs"/(digest+".json"),events.dump());
        s.state["log_id"]=digest;
        result["log_id"]=digest;
        if(events.size()<=256) result["records"]=events;
    }
    s.save();
    return result;
}
}
J gated_stream(const Path& root,const J& request,const ReadGate& before_read) {
    check(amount(request.at("parameters").at("budget"),"read_timeout_ms")>0,"budget.read_timeout_ms");
    return run(root,request,nullptr,before_read);
}
J observed_route(const Path& root,const J& request,const StreamFrame& observer) {
    check(request.at("parameters").contains("route")&&bool(observer),"route");
    return run(root,request,&observer);
}
J stream(const Path& root,const J& request) {
    try {return run(root,request);}
    catch(const std::overflow_error&) {throw Error("INVALID_ARGUMENT","Grid overflow");}
    catch(const std::invalid_argument&) {throw Error("INVALID_ARGUMENT","Invalid stream coordinates");}
    catch(const std::out_of_range&) {throw Error("INVALID_ARGUMENT","Stream value outside supported range");}
}
J residency(const Path& root,const J& request) {
    auto id=instance(request);
    auto dir=folder(root,id);
    if(!file_exists(dir/"state.json")) load(root,id);
    FileLock lock(dir/"stream.lock");
    auto state=old_state(dir);
    if(request.contains("parameters")&&request.at("parameters").contains("log_id")){
        auto digest=request.at("parameters").at("log_id").get<S>();
        check(digest.size()==64&&digest.find_first_not_of("0123456789abcdef")==S::npos,"log_id");
        auto data=read_file(dir/"logs"/(digest+".json"));
        if(sha256(data)!=digest) throw Error("DATA_CORRUPT","Stream log changed");
        state["records"]=J::parse(data);
    }
    return state;
}
void follow(const Path& root,const J& session) {
    const auto speed=session.value("speed_mps",0.),yaw=session.value("yaw_rad",0.);
    J source={{"position",session.at("position_m")},{"source_id","player:"+session.at("player_id").get<S>()},
              {"velocity_mps",{speed*std::cos(yaw),speed*std::sin(yaw),0}},{"sweep_radius_m",1.}};
    auto result=stream(root,{{"targets",{session.at("stream_instance_id")}},
        {"parameters",{{"tick",session.at("tick")},{"sources",J::array({source})}}}});
    if(result.at("committed")!=true) throw Error("STREAM_BLOCKED","Player destination unavailable",result);
}
}
