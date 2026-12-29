#include "city.hpp"
#include "city_nav.hpp"
#include "module.hpp"
#include "lod.hpp"
#include "nav.hpp"
#include "steer.hpp"
#include "play/session.hpp"
#include "play/npc_intent.hpp"
#include "play/npc_motion.hpp"
#include "city_workers.hpp"
#include "city_neighbors.hpp"
#include "city_priority.hpp"
#include <algorithm>
#include <chrono>
#include <numeric>
#include <optional>
#include <set>
#ifdef _WIN32
#include <windows.h>
#else
#include <time.h>
#endif

namespace b3d::npc {
namespace {
using physics::V;
using Clock=std::chrono::steady_clock;
Tick ns(Clock::time_point from) {
    return std::chrono::duration_cast<std::chrono::nanoseconds>(Clock::now()-from).count();
}
#ifndef _WIN32
Tick thread_cpu_ns() {
    timespec stamp{};
    if(clock_gettime(CLOCK_THREAD_CPUTIME_ID,&stamp)!=0)
        throw Error("CAPABILITY_UNAVAILABLE","Thread CPU time unavailable");
    return static_cast<Tick>(stamp.tv_sec)*1000000000ULL+stamp.tv_nsec;
}
#endif
Tick cycles() {
#ifdef _WIN32
    ULONG64 value{};
    if(!QueryThreadCycleTime(GetCurrentThread(),&value)) throw Error("CAPABILITY_UNAVAILABLE","Thread cycles");
    return value;
#else
    return 0;
#endif
}
void require(bool ok,const char* why) {
    if(!ok) throw Error("VALIDATION_FAILED",why);
}

// 沿岸方案只含當輪可完成的選擇、序列、距離條件及動作。依照 compile_graph
// 的實際子節點順序執行，包括子節點回傳後再次進入父節點所消耗的預算。
struct Decision {
    bool in_range{};
    std::string_view action;
    std::array<size_t,64> trace{};
    size_t count{};
};
struct CoastPlan {
    enum Kind { selector,sequence,condition,action };
    struct Node {
        Kind kind;
        std::string id,verb;
        bool equals{};
        std::vector<size_t> children;
    };
    std::vector<Node> nodes;
    Tick ttl{};
    size_t budget{};

    size_t compile(const J& graph,const std::string& id) {
        const auto& n=graph.at(id);
        auto index=nodes.size();
        Node node{};
        node.id=id;
        if(n.at("kind")=="selector") node.kind=selector;
        else if(n.at("kind")=="sequence") node.kind=sequence;
        else if(n.at("kind")=="condition" && n.at("field")=="world.in_range") {
            node.kind=condition;
            node.equals=n.at("equals");
        } else if(n.at("kind")=="action" && !n.contains("set")) {
            node.kind=action;
            node.verb=n.at("action");
            require(node.verb=="move" || node.verb=="attack" || node.verb=="idle","Unexpected coastal action");
        } else throw Error("CAPABILITY_UNAVAILABLE","Unsupported coastal graph node");
        nodes.emplace_back();
        for(const auto& child:n.at("children"))
            node.children.push_back(compile(graph,child.get<std::string>()));
        nodes[index]=std::move(node);
        return index;
    }
    CoastPlan() {
        auto plan=compile_graph({{"profile",{{"action_ttl",12}}}});
        ttl=plan.at("profile").at("action_ttl");
        budget=plan.at("profile").at("node_budget");
        compile(plan.at("nodes"),plan.at("root").get<std::string>());
    }
    bool visit(size_t index,Decision& d) const {
        const auto& node=nodes[index];
        auto enter=[&] {
            require(d.count<budget && d.count<d.trace.size(),"Coastal decision exceeded node budget");
            d.trace[d.count++]=index;
        };
        enter();
        if(node.kind==condition) return d.in_range==node.equals;
        if(node.kind==action) {
            if(node.verb=="attack" && !d.in_range) return false;
            d.action=node.verb;
            return true;
        }
        for(auto child:node.children) {
            bool ok=visit(child,d);
            enter();
            if(ok==(node.kind==selector)) return ok;
        }
        return node.kind==sequence;
    }
    J trace(const Decision& d) const {
        J result=J::array();
        for(size_t i=0;i<d.count;++i) result.push_back(nodes[d.trace[i]].id);
        return result;
    }
};

struct Resident {
    play::NpcMotion motion;
    Decision decision;
    V goal;
    Tick expires{};
    size_t feedback_slot{};
};
struct District {
    std::vector<Resident> actors;
    std::vector<SteerActor> steering;
    std::vector<size_t> order;
    physics::Bodies snapshot;
    SteerScratch scratch;
    CityNeighbors neighbors;
    Tick due{};
};
struct City {
    std::string name;
    J session,bot=J::object(),state,params;
    std::optional<LodPool> pool;
    std::optional<CityNav> nav;
    std::array<District,2> districts;
    physics::Body ground;
    std::vector<LodPool::Position> positions;
    CityStep frame;
    CoastPlan graph;
    CityCounts updates{},routes{};
    Tick moves{};

    City(const std::string& instance,Tick seed):name(instance) {
        session=play::create_session({{"world_id",name},{"seed",seed}});
        session["instance_id"]=name;
        state={{"instance_id",name}};
        ground=physics::parse_body({{"entity_id","ground"},{"position_m",{0,0,-.5}},
            {"shape",{{"half_m",{10000,10000,.5}}}}});
        J cells=J::array();
        for(std::string side:{"west","east"}) {
            int x=side=="west"?-256:0;
            J floor={{"id",side},{"min_m",{x,-256,0}},{"max_m",{x+256,2560,0}}};
            cells.push_back({{"cell_id",side},{"cell_revision",1},{"collision_digest","flat-"+side},
                {"surfaces",J::array({floor})}});
        }
        npc::build_tiles(state,{{"cell_ids",{"west","east"}},{"profile_ref","walk"},
            {"build_settings",{{"resolution_m",256},{"cells",cells}}}});
        nav.emplace(state);
        J config={{"group_ids",{"coast"}},{"policy_digest","city.v1"},
            {"policy",{{"near_enter_m",200},{"near_exit_m",220},{"mid_enter_m",2600},{"mid_exit_m",2700}}}};
        for(int i=0;i<10000;++i) {
            const auto id="npc-"+std::to_string(i);
            int tier=i<100?0:i<1000?1:2;
            double y=tier==0?(i-49.5)*2.5:tier==1?300.+(i-100)*2.5:3000.+(i-1000);
            V p{-100,y,0},goal{tier==2?10000.:190.,y,0};
            config["members"].push_back({{"entity_id",id},{"position_m",p},{"destination_m",goal},
                {"level",tier==0?"near":tier==1?"mid":"far"},{"speed_mps",1.},{"segment_id","road"},
                {"event_key",name+"/"+id},{"quest",name+"/delivery"},{"item",id+"/bag"},{"due_tick",1}});
        }
        configure(state,config);
        pool.emplace(state.at("lod"));
        // 只在初始化按 ID 綁定一次，跨步不需要組裝位置物件或複製角色控制器。
        for(const auto& [key,m]:state.at("lod").at("members").items()) {
            if(m.at("level")=="far") continue;
            auto& d=districts[m.at("level")=="near"?0:1];
            auto& a=d.actors.emplace_back();
            a.goal=m.at("destination_m").get<V>();
            a.motion.body=play::npc_body({{"entity_id",key},{"position_m",m.at("position_m")},{"velocity_mps",V{}}});
            a.feedback_slot=positions.size();
            positions.push_back({pool->slot(key),m.at("position_m").get<std::array<double,3>>()});
            d.steering.emplace_back().id=key;
            d.order.push_back(d.snapshot.size());
            d.snapshot.push_back(a.motion.body);
        }
        state.erase("lod");
        params={{"sources",J::array({{{"position_m",{0,0,0}}}})}};
    }

    void begin(Tick t) {
        frame={};
#ifndef _WIN32
        auto cpu_start=thread_cpu_ns();
#endif
        auto start=Clock::now();
        auto cpu=cycles();
        play::tick(session,play::bot_actions(bot,play::observe(session)));
        require(session.at("tick")==t && !bot.value("failed",false),"Quest failed");
        frame.quest_events=session.at("events").size();
        frame.quest_cycles=cycles()-cpu;
        frame.quest_ns=ns(start);
        start=Clock::now();
        cpu=cycles();
        params["tick"]=t;
        // QueryThreadCycleTime is optional. Keep the per-tier clock on Linux.
#ifdef _WIN32
        auto* tier_cycles=&frame.tier_cycles;
#else
        CityCounts* tier_cycles=nullptr;
#endif
        auto report=pool->step(params,&frame.tier_ns,tier_cycles,positions);
        frame.lod_ns=ns(start);
        frame.lod_cycles=cycles()-cpu;
#ifndef _WIN32
        frame.quest_lod_cpu_ns=thread_cpu_ns()-cpu_start;
#endif
        require(report.at("population")==coast_population,"Population changed");
        frame.updated=report.at("updated").get<CityCounts>();
        frame.starved=report.at("starved").get<CityCounts>();
        frame.deferred=report.at("deferred").get<CityCounts>();
        frame.max_wait=report.at("max_wait_ticks").get<CityCounts>();
        for(int k=0;k<3;++k) {
            auto expected=(t-1)%(k==0?3:k==1?12:60)==0?coast_population[k]:0;
            require(frame.updated[k]==expected,"Missed crowd update");
            updates[k]+=frame.updated[k];
            if(k<2) districts[k].due=frame.updated[k];
        }
    }

    void plan(District& d,size_t i,Tick t) {
        auto& actor=d.actors[i];
        auto& steer=d.steering[i];
        const auto& m=actor.motion;
        const auto p=m.body.p;
        if(d.due) {
            auto& a=actor.decision;
            a.in_range=physics::norm(actor.goal-p)<.1;
            a.count=0;
            a.action={};
            require(graph.visit(0,a) && a.action=="move","Invalid movement intent");
            actor.expires=t+graph.ttl;
            require(nav->complete(p.x<0?"west":"east",p,"east",actor.goal),"Incomplete coastal route");
        }
        steer.pos=p;
        steer.velocity=m.body.v;
        steer.desired=physics::unit(actor.goal-p);
        steer.desired.z=0;
        steer.has_feedback=t>1;
        steer.applied_delta=m.applied_delta;
        d.snapshot[i].p=p;
        d.snapshot[i].v=m.body.v;
    }

    static void prepare_district(District& d) {

        auto less=[&](size_t i,size_t j) {
            return std::tie(d.snapshot[i].p.y,i)<std::tie(d.snapshot[j].p.y,j);
        };
        if(!std::is_sorted(d.order.begin(),d.order.end(),less))
            std::sort(d.order.begin(),d.order.end(),less);
        d.neighbors.prepare(d.snapshot,d.order);
        prepare_crowd(d.steering,d.order,d.scratch);
    }

    void move(District& d,size_t i,Tick now,physics::Bodies& scene) {
        auto& a=d.actors[i];
        auto& m=a.motion;
        const auto p=m.body.p;
        d.neighbors.scene_for(i,d.snapshot,d.order,scene);
        require(play::apply_npc_move(m,d.steering[i].chosen,scene,now,a.expires)
            && m.grounded && m.body.p.x>p.x,"Character stalled");
        positions[a.feedback_slot].value={m.body.p.x,m.body.p.y,m.body.p.z};
    }
};
}

struct CityBatch::Impl {
    struct Job {
        City& city;
        District& district;
        size_t tier,first,last;
        physics::Bodies scene;
        Tick cycles{},elapsed{};
    };
    CityWorkers workers;
    CityPriority priority;
    std::vector<std::unique_ptr<City>> cities;
    std::vector<Job> jobs;
    Tick tick{};
    bool closed{};

    Impl(const std::vector<std::string>& ids,size_t lanes,Tick seed):workers(lanes),cities(ids.size()) {
        workers.each(ids.size(),[&](size_t n){cities[n]=std::make_unique<City>(ids[n],seed+n);});
        // 以 64 人為一個連續區間，街區邊界只用於選擇快照，不截斷鄰居。
        constexpr size_t width=64;
        for(auto& c:cities) for(size_t k=0;k<2;++k) {
            auto& d=c->districts[k];
            for(size_t i=0;i<d.actors.size();i+=width)
                jobs.push_back({*c,d,k,i,std::min(i+width,d.actors.size()),{c->ground}});
        }
    }
    CityStep advance() {
        if(closed || tick>=9000) throw Error("REVISION_CONFLICT","City batch ended");
        closed=true; // 發生例外時不得繼續使用未完成的批次。
        ++tick;
        workers.each(cities.size(),[&](size_t index){cities[index]->begin(tick);});
        CityStep out;
        for(const auto& c:cities) {
            const auto& f=c->frame;
            out.quest_ns+=f.quest_ns;
            out.lod_ns+=f.lod_ns;
            out.quest_events+=f.quest_events;
            out.quest_cycles+=f.quest_cycles;
            out.lod_cycles+=f.lod_cycles;
            out.quest_lod_cpu_ns+=f.quest_lod_cpu_ns;
            for(size_t k=0;k<3;++k) {
                out.updated[k]+=f.updated[k];
                out.starved[k]+=f.starved[k];
                out.deferred[k]+=f.deferred[k];
                out.max_wait[k]=std::max(out.max_wait[k],f.max_wait[k]);
                out.tier_ns[k]+=f.tier_ns[k];
                out.tier_cycles[k]+=f.tier_cycles[k];
            }
        }
        enum class Pass { plan,choose,move };
        auto run=[&](Pass pass) {
            workers.each(jobs.size(),[&](size_t index) {
                auto& j=jobs[index];
                auto begin=Clock::now();
                auto before=cycles();
                auto& d=j.district;
                switch(pass) {
                case Pass::plan:
                    for(auto i=j.first;i<j.last;++i) j.city.plan(d,i,tick);
                    break;
                case Pass::choose:
                    choose_crowd(d.steering,d.order,d.scratch,j.first,j.last);
                    break;
                case Pass::move:
                    for(auto i=j.first;i<j.last;++i) j.city.move(d,i,tick,j.scene);
                    break;
                }
                j.cycles=cycles()-before;
                j.elapsed=ns(begin);
            });
            for(const auto& j:jobs) {
                (j.tier?out.mid_cycles:out.near_cycles)+=j.cycles;
                out.tier_ns[j.tier]+=j.elapsed;
                if(pass==Pass::move) {
                    out.moves+=j.last-j.first;
                    j.city.moves+=j.last-j.first;
                } else if(pass==Pass::plan && j.district.due) {
                    out.routes[j.tier]+=j.last-j.first;
                    j.city.routes[j.tier]+=j.last-j.first;
                }
            }
        };
        auto districts=[&](bool prepare) {
            workers.each(cities.size()*2,[&](size_t index) {
                // 先提交較大的中級街區，讓近級工作填補其他空閒執行者。
                auto& c=*cities[index%cities.size()];
                auto k=index<cities.size()?1u:0u;
                auto& d=c.districts[k];
                auto begin=Clock::now();
                auto before=cycles();
                if(prepare) City::prepare_district(d);
                else finish_crowd(d.steering,d.scratch);
                (k?c.frame.mid_cycles:c.frame.near_cycles)=cycles()-before;
                c.frame.tier_ns[k]=ns(begin);
            });
            for(const auto& c:cities) {
                out.near_cycles+=c->frame.near_cycles;
                out.mid_cycles+=c->frame.mid_cycles;
                for(int k=0;k<2;++k) out.tier_ns[k]+=c->frame.tier_ns[k];
            }
        };
        auto start=Clock::now();
        run(Pass::plan);
        out.planning_ns=ns(start);
        start=Clock::now();
        districts(true);
        run(Pass::choose);
        districts(false);
        out.steering_ns=ns(start);
        start=Clock::now();
        run(Pass::move);
        out.motion_ns=ns(start);
        closed=false;
        return out;
    }
};

CityBatch::CityBatch(const std::vector<std::string>& ids,size_t workers,Tick seed) {
    if(ids.empty() || ids.size()>16 || workers<1 || workers>16 ||
       std::set<std::string>(ids.begin(),ids.end()).size()!=ids.size() ||
       std::any_of(ids.begin(),ids.end(),[](const auto& id){return id.empty();}))
        throw Error("INVALID_ARGUMENT","Expected 1-16 unique city IDs and 1-16 workers");
    impl=std::make_unique<Impl>(ids,workers,seed);
}
CityBatch::~CityBatch()=default;
CityStep CityBatch::step() {
    CityPriority::Step boost(impl->priority,impl->workers);
    return impl->advance();
}
J CityBatch::tick_priority() const {return impl->priority.report();}
J CityBatch::observe(size_t index) const {
    const auto& c=*impl->cities.at(index);
    J actors=J::array();
    for(auto& d:c.districts) for(auto& a:d.actors) {
        const auto& m=a.motion;
        actors.push_back(J::array({m.body.entity_id,m.body.p,m.body.v,m.grounded,m.support_id,
            m.applied_delta,m.blocked_delta,a.expires,c.graph.trace(a.decision)}));
    }
    return {{"target",c.name},{"instance_id",c.name},{"tick",c.session.at("tick")},
        {"population",coast_population},{"quest",c.session.at("stage")},{"rewards",c.session.at("rewards")},
        {"updated",c.updates},{"routes",c.routes},{"moves",c.moves},
        {"beacon",c.session.at("beacon")},{"actor_digest",sha256(actors.dump())},
        {"events_digest",sha256(c.session.at("event_log").dump())},
        {"near_position_m",c.districts[0].actors.front().motion.body.p},
        {"mid_position_m",c.districts[1].actors.front().motion.body.p}};
}
J CityBatch::lod_checkpoint(size_t index) const {
    return impl->cities.at(index)->pool->checkpoint();
}
J CityBatch::finish_lod(size_t index,const J& parameters) {
    auto& c=*impl->cities.at(index);
    auto p=c.params;
    p.update(parameters);
    p["tick"]=impl->tick+1;
    auto result=c.pool->step(p,nullptr,nullptr,c.positions);
    impl->closed=true;
    return result;
}

J simulate_cities(const J& request) {
    const auto& p=request.at("parameters");
    auto ids=request.at("targets").get<std::vector<std::string>>();
    auto ticks=p.at("ticks").get<Tick>();
    if(!p.at("ticks").is_number_integer() || ticks<1 || ticks>9000 ||
        (p.contains("workers") && !p.at("workers").is_number_integer()) ||
        (p.contains("seed") && (!p.at("seed").is_number_integer() || p.at("seed")<0)))
        throw Error("INVALID_ARGUMENT","Expected 1-9000 steps and an unsigned seed");
    const auto lanes=p.value("workers",size_t{6});
    if(ids.empty() || std::set<std::string>(ids.begin(),ids.end()).size()!=ids.size() ||
       std::any_of(ids.begin(),ids.end(),[](const auto& id){return id.empty();}))
        throw Error("INVALID_ARGUMENT","Expected unique coastal city IDs");
    const auto seed=p.value("seed",Tick{42});
    J items=J::array();
    Tick quest_lod_cpu_ns=0;
    J priorities=J::array();
    for(size_t offset=0;offset<ids.size();offset+=16) {
        const auto count=std::min<size_t>(16,ids.size()-offset);
        std::vector<std::string> page(ids.begin()+offset,ids.begin()+offset+count);
        CityBatch batch(page,lanes,seed+offset);
        for(Tick t=0;t<ticks;++t) quest_lod_cpu_ns+=batch.step().quest_lod_cpu_ns;
        auto report=batch.tick_priority();
        if(report.at("enabled")==true) priorities.push_back(std::move(report));
        for(size_t i=0;i<count;++i) {
            auto item=batch.observe(i);
            item["workers"]=lanes;
            item["seed"]=seed+offset+i;
            items.push_back(std::move(item));
        }
    }
    J result={{"items",std::move(items)}};
    if(!priorities.empty()) result["tick_priority"]=std::move(priorities);
#ifndef _WIN32
    // Diagnostics are never part of the replayable per-city observations.
    result["quest_lod_cpu_ns"]=quest_lod_cpu_ns;
#endif
    return result;
}
}
