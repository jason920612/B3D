#pragma once
#include "lanes.hpp"
#include "simulation.hpp"
#include "replication.hpp"
#include "streams.hpp"
#ifdef B3D_HAS_PHYSICS
#include "physics/solver.hpp"
#endif
#include <condition_variable>
#include <mutex>
#include <thread>
#include <array>
#include <atomic>
#include <span>
#include <algorithm>
#include <chrono>
#include <cmath>
#include <map>
#include <vector>
#ifdef _WIN32
#include <windows.h>
#include <psapi.h>
#else
#include <sys/resource.h>
#endif

namespace b3d::network::bench {
namespace {
using Samples=std::vector<double>;
constexpr Tick warmup=1800, measure=7200, period=warmup+measure;
struct Metrics {
    Samples ms;
    Tick bytes=0,packets=0,coalesced=0;
    void record(double elapsed) {ms.push_back(elapsed);}
    J describe() const {
        if(ms.empty()) return {{"ticks",0}};
        auto sorted=ms;
        std::sort(sorted.begin(),sorted.end());
        auto percentile=[&](double p) {
            return sorted[static_cast<size_t>(std::ceil(p*sorted.size()))-1];
        };
        return {{"ticks",ms.size()},{"p50_ms",percentile(.5)},{"p95_ms",percentile(.95)},
                {"p99_ms",percentile(.99)},{"max_ms",sorted.back()},
                {"timeouts",sorted.end()-std::upper_bound(sorted.begin(),sorted.end(),1000./60)},
                {"max_lag_ms",std::max(0.,sorted.back()-1000./60)},
                {"queued_bytes",bytes},{"packets",packets},{"coalesced",coalesced}};
    }
};
struct Round {
    std::map<std::string,Metrics> instances;
    Metrics combined,simulation,replication,dispatch,actors,bodies,encoding;
    std::array<std::vector<TraceRow>,4> lanes;
    std::array<std::vector<TraceRow>,2> encoders;
    std::vector<TraceRow> delivery;
    std::vector<Tick> joined_ns;
    J describe() const {
        J out={{"combined",combined.describe()},{"instances",J::object()},
               {"encoding",encoding.describe()},{"simulation",simulation.describe()},{"replication",replication.describe()},
               {"actors",actors.describe()},{"bodies",bodies.describe()},{"dispatch",dispatch.describe()}};
        for(const auto& [id,m]:instances) out["instances"][id]=m.describe();
        return out;
    }
    J samples() const {
        J out={{"combined_ms",combined.ms},{"dispatch_ms",dispatch.ms},{"simulation_ms",simulation.ms},
               {"encoding_ms",encoding.ms},{"actors_ms",actors.ms},{"bodies_ms",bodies.ms},{"replication_ms",replication.ms}};
        for(const auto& [id,m]:instances) out["instances_ms"][id]=m.ms;
        out["workers"]={{"counter_unit",counter_unit},{"lanes",lanes},
                        {"encoders",encoders},{"delivery_ns",delivery},{"joined_ns",joined_ns}};
        return out;
    }
};
// Fixed buoy membership. Keep authoritative bodies in native form between
// steps while retaining solver contacts, energy accounting and the full
// checkpoint projection. Controlled actors use their regular M10 path.
struct BodyBatch {
#ifdef B3D_HAS_PHYSICS
    physics::Bodies bodies,before;
    Tick last=0;
    bool compared=false;
    void advance(J& state) {
        if(bodies.empty()) {
            for(auto& row:state.at("bodies")) {
                bodies.push_back(physics::parse_body(row));
                if(!bodies.back().controller.empty())
                    throw Error("INVALID_ARGUMENT","Expected rigid bodies without controllers");
            }
            before=bodies;
            last=state.at("tick").get<Tick>();
        }
        auto& rows=state.at("bodies");
        if(rows.size()!=bodies.size() || state.at("tick")!=last)
            throw Error("REVISION_CONFLICT","Body set changed during benchmark");
        // Totals::add reads only pose, velocities, mass, inertia and energy.
        // The latter three are fixed for these controller-free bodies.
        for(size_t i=0;i<bodies.size();++i) {
            auto& dst=before[i];
            const auto& src=bodies[i];
            dst.p=src.p; dst.v=src.v; dst.w=src.w; dst.yaw=src.yaw;
        }
        const J intents=J::array();
        J reference;
        if(!compared) reference=state;
        physics::solve(bodies,state,intents,++last,before);
        for(size_t i=0;i<bodies.size();++i) {
            auto& row=rows.at(i);
            const auto& b=bodies[i];
            auto sync=[&](const char* name,physics::V v) {
                auto& target=row.at(name);
                for(int k=0;k<3;++k) {
                    if(!std::isfinite(v[k])) throw Error("EXECUTION_FAILED","Invalid rigid body vector");
                    target.at(k)=v[k];
                }
            };
            sync("position_m",b.p);
            sync("velocity_mps",b.v);
            sync("angular_velocity_radps",b.w);
            if(!std::isfinite(b.yaw)) throw Error("EXECUTION_FAILED","Invalid rigid body yaw");
            row.at("yaw_rad")=b.yaw;
            row.at("sleeping")=b.sleeping;
            if(row.at("control")!=b.control) row.at("control")=b.control;
        }
        state["tick"]=last;
        state["inputs"]=intents;
        if(!compared) {
            step_bodies(reference);
            if(reference!=state) throw Error("EXECUTION_FAILED","Native and generic rigid body states differ");
            compared=true;
        }
    }
#else
    bool compared=false;
    void advance(J& state) {step_bodies(state);}
#endif
};
struct Run {
    std::string id;
    Tick cycle=0;
    Tick target_ticks=0;
    std::string timer;
    Round rounds[3],startup;
    BodyBatch solvers[2];
    BodyScope body_scope[2];
    std::string error;
};
// 單一伺服器串行進入 pulse 和 inspect，採樣值不寫到每一個世界的交易檔。
Run run;
Tick peak_memory() {
#ifdef _WIN32
    PROCESS_MEMORY_COUNTERS counters{};
    if(GetProcessMemoryInfo(GetCurrentProcess(),&counters,sizeof(counters))) return counters.PeakWorkingSetSize;
#else
    rusage usage{};
    if(!getrusage(RUSAGE_SELF,&usage)) return static_cast<Tick>(usage.ru_maxrss)*1024;
#endif
    return 0;
}
double elapsed(Clock::time_point start) {
    return std::chrono::duration<double,std::milli>(Clock::now()-start).count();
}
void inject(J& w,std::span<const std::shared_ptr<Subscription>> streams) {
    Tick tick=w.at("tick").get<Tick>()+1;
    for(auto& stream:streams) {
        if(!stream->inputs) continue;
        auto& input=*stream->inputs;
        auto& a=w.at("accounts").at(input.player);
        if(w.at("instance_id")!=input.instance || a.at("high")!=tick-1 || a.at("closed")!=tick-1)
            throw Error("REVISION_CONFLICT","Unexpected benchmark account or input sequence");
        const double direction=input.take(tick);
        auto& entry=a.at("records")[std::to_string(tick)];
        entry["status"]="queued";
        entry["input_seq"]=tick;
        entry["received_tick"]=tick-1;
        auto& data=entry["input"];
        data["target_tick"]=tick;
        auto& action=data["actions"][0];
        action["action"]="move";
        action["value"]={direction,0.};
        a["high"]=tick;
    }
}
}

inline J poll(J& peer,const J& w,const J& p) {
    return replicate(peer.at("replica"),visible(w,peer.at("player").get<std::string>()),p);
}
inline J status(const J& w) {
    J rounds=J::array();
    const bool complete=run.cycle>0&&run.cycle==run.target_ticks;
    for(auto& r:run.rounds) if(!r.combined.ms.empty()) {
        auto row=r.describe();
        if(complete) row["samples"]=r.samples();
        rounds.push_back(std::move(row));
    }
    J report={{"cycle",run.cycle},{"error",run.error},{"warmup",run.startup.describe()},
            {"peak_process_bytes",peak_memory()},{"world_tick",w.at("tick")},
            {"first_step_checked",run.solvers[0].compared&&run.solvers[1].compared},
            {"complete",complete},{"scope","tcp_stream_ram_only"},
            {"watchers",subscriptions.size()},{"timer",run.timer},{"target_ticks",run.target_ticks}};
    if(complete) report["warmup"]["samples"]=run.startup.samples();
    report["inputs"]=input_reports();
    report["tick_priority"]=timing_policy::report();
    report["rounds"]=std::move(rounds);
    return report;
}
template<class Step> bool pulse(J& db,const J& request,Step step) {
    std::vector<J*> worlds;
    for(auto& w:db.at("worlds")) {
        if(w.at("active")!=true) continue;
        if(w.at("profile")!="benchmark"||w.at("realtime")==true) return false;
        if(w.at("paused")==true||w.at("dynamic_bodies")!=64||w.at("players").size()!=8||
           w.at("peers").size()!=8) return false;
        for(auto& peer:w.at("peers"))
            if(peer.at("ready")!=true||peer.at("role")!="player") return false;
        worlds.push_back(&w);
    }
    if(worlds.size()!=2) return false;
    auto id=worlds.front()->at("peers").begin().key();
    if(id!=run.id) {
        run=Run{};
        run.id=id;
    }
    if(!run.error.empty()||(run.cycle&&run.cycle>=run.target_ticks)) return true;
    std::array<std::shared_ptr<Subscription>,16> channels;
    size_t index=0;
    for(auto* w:worlds) for(const auto& [connection,peer]:w->at("peers").items()) {
        auto it=subscriptions.find(connection);
        if(it==subscriptions.end()||!(channels[index++]=it->second.lock())) {
            if(run.cycle) {
                run.error="Watch client disconnected";
                close_subscriptions();
            }
            return true;
        }
    }
    if(!run.cycle) for(auto& channel:channels) if(!channel->primed()) return true;
    run.target_ticks=channels[0]->target_ticks;
    run.timer=request.value("timer","");
    try {
        auto due=Clock::time_point(std::chrono::duration_cast<Clock::duration>(
            std::chrono::nanoseconds(request.at("due_ns").get<std::int64_t>())));
        auto& round=run.cycle%period<warmup?run.startup:run.rounds[run.cycle/period];
        const auto start=Clock::now();
        round.dispatch.record(elapsed(due));
        std::array<Clock::time_point,4> finished;
        std::array<J*,2> bodies{&worlds[0]->at("physics"),&worlds[1]->at("physics")};
        // The last of the two tasks in each world observes both sets of
        // writes before filtering visibility. No second pool or extra wave.
        static Lanes simulation;
        std::array<TraceRow,4> trace{};
        std::array<TraceRow,2> encode_trace{};
        std::array<std::atomic<bool>,2> arrived{};
        const bool replicate_now=run.cycle%3==2;
        std::array<std::string,16> frames;
        std::array<Clock::time_point,2> encoded{};
        simulation.each([&](size_t slot) {
            auto& data=trace[slot];
            data[0]=offset_ns(start);
            const auto cpu=counter();
            const auto world=slot%2;
            auto& w=*worlds[world];
            if(slot<2) {
                inject(w,std::span(channels).subspan(8*world,8));
                step(w,false);
            } else run.solvers[world].advance(*bodies[world]);
            finished[slot]=Clock::now();
            data[1]=offset_ns(start,finished[slot]);
            data[2]=counter()-cpu;
            if(!replicate_now || !arrived[world].exchange(true,std::memory_order_acq_rel)) return;
            auto& e=encode_trace[world];
            e[0]=offset_ns(start);
            const auto encoding_cpu=counter();
            auto shared=encode_bodies(w,&run.body_scope[world]);
            size_t index=world*8;
            for(auto& peer:w.at("peers")) {
                const auto& player=peer.at("player").template get_ref<const std::string&>();
                frames[index++]=stream_snapshot(peer.at("replica"),w,player,shared);
            }
            encoded[world]=Clock::now();
            e[1]=offset_ns(start,encoded[world]);
            e[2]=counter()-encoding_cpu;
        });
        const auto joined=offset_ns(start);
        round.joined_ns.push_back(joined);
        for(size_t i=0;i<4;++i) round.lanes[i].push_back(trace[i]);
        auto ms=[](auto end,auto begin) {
            return std::chrono::duration<double,std::milli>(end-begin).count();
        };
        round.actors.record(ms(std::max(finished[0],finished[1]),start));
        round.bodies.record(ms(std::max(finished[2],finished[3]),start));
        for(size_t i=0;i<2;++i) finished[i]=std::max(finished[i],finished[i+2]);
        round.simulation.record(ms(std::max(finished[0],finished[1]),start));
        std::array<Metrics*,2> measurements{};
        for(size_t i=0;i<2;++i)
            measurements[i]=&round.instances[worlds[i]->at("instance_id").get<std::string>()];
        if(replicate_now) {
            const auto first=std::min(finished[0],finished[1]);
            for(size_t i=0;i<2;++i) round.encoders[i].push_back(encode_trace[i]);
            round.encoding.record(std::max(ms(encoded[0],finished[0]),ms(encoded[1],finished[1])));
            for(size_t i=0;i<channels.size();++i) {
                const size_t bytes=frames[i].size();
                const bool replaced=channels[i]->publish(std::move(frames[i]),run.cycle+1);
                for(auto* m:{measurements[i/8],&round.combined}) {
                    if(replaced) ++m->coalesced;
                    m->bytes+=bytes;
                    ++m->packets;
                }
            }
            const auto queued=offset_ns(start);
            // Wake writers only once every actual payload is queued.
            for(size_t i=0;i<channels.size();++i) {
                channels[i]->notify();
                finished[i/8]=Clock::now();
            }
            round.replication.record(elapsed(first));
            round.delivery.push_back({joined,queued,offset_ns(start,finished[1])});
        }
        for(size_t i=0;i<2;++i) measurements[i]->record(ms(finished[i],start));
        round.combined.record(elapsed(due));
        ++run.cycle;
    } catch(const std::exception& e) {
        run.error=e.what();
        close_subscriptions();
    }
    return true;
}
}

