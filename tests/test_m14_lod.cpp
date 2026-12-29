#include "npc/lod.hpp"
#include "src/fixed_rate.hpp"
#include <windows.h>
#include <psapi.h>
#include <algorithm>
#include <chrono>
#include <cmath>
#include <fstream>
#include <iostream>
#include <thread>
using namespace b3d;
using namespace b3d::npc;
using Clock=std::chrono::steady_clock;

static void require(bool ok,const char* message) {
    if(!ok) throw std::runtime_error(message);
}
static J make_city(int n,int instance) {
    J state={{"instance_id","coast-"+std::to_string(instance)}};
    J p={{"tick",0},{"group_ids",{"coast"}},{"policy_digest","coast.v1"},
         {"policy",{{"min_stay_ticks",0}}},{"members",J::array()}};
    for(int i=0;i<n;++i) {
        auto id="npc-"+std::to_string(i);
        double x=2.*(i%50),y=2.*(i/50);
        auto level="near";
        if(n==10000) {
            x=0;
            y=i<100?0.:i<1000?50.:200.;
            level=i<100?"near":i<1000?"mid":"far";
        }
        p["members"].push_back({{"entity_id",id},{"level",level},{"position_m",{x,y,0}},
            {"destination_m",{x+10000,y,0}},{"segment_id","road"},{"speed_mps",1.},
            {"quest","mission-"+id},{"item","item-"+id},{"event_key",std::to_string(instance)+"-"+id},
            {"timer",i},{"rng_cursor",3*i},{"reservation",nullptr}});
    }
    auto result=configure(state,p);
    require(result.at("member_count")==n,"configure count");
    return state;
}

static void functional(std::ostream& log) {
    auto state=make_city(1000,1);
    auto saved=state["lod"]["members"];
    int steps=0;
    Tick now=0;
    for(int cycle=1;cycle<=100;++cycle) {
        J sources=J::array();
        for(int j=0;j<3;++j) {
            now+=j==1?60:1;
            J p={{"tick",now},{"trace",true},{"sources",sources}};
            if(j==2) {
                p["sources"]=J::array();
                for(int x=0;x<=100;x+=10)
                    p["sources"].push_back({{"position_m",{x+cycle,19,0}}});
                p["occupied"]=J::array({{{"position_m",{cycle,0,0}},{"radius_m",.4}}});
            }
            J before;
            if(cycle==50 && j==2) before=state;
            auto report=lod_step(state,p);
            if(!before.empty()) {
                auto replay=lod_step(before,p);
                require(replay==report && state==before,"rollback changed checkpoint");
                state=std::move(before);
            }
            if(j==2) {
                require(report["waiting"]==J::array({"npc-0"}),"blocked landing");
                require(report["population"]==J::array({999,0,1}),"failed activation");
            }
            if(j<2) require(report["population"]==J::array({0,0,1000}),"failed demotion");
            if(j==2) {
                auto checkpoint=state;
                auto retry=lod_step(state,{{"tick",++now},{"sources",p["sources"]},{"trace",true}});
                require(retry["population"]==J::array({1000,0,0}),"blocked landing retry");
                if(cycle==50) {
                    auto replay=lod_step(checkpoint,{{"tick",now},{"sources",p["sources"]},{"trace",true}});
                    require(checkpoint==state && replay==retry,"retry rollback");
                }
                report["retry"]=retry;
            }
            auto& current=state["lod"]["members"];
            require(current.size()==saved.size(),"member lost");
            J active=J::array(),abstract=J::array();
            for(auto& [id,m]:current.items()) {
                auto& old=saved.at(id);
                for(auto key:{"entity_id","quest","item","event_key","timer","rng_cursor","reservation"})
                    require(old.at(key)==m.at(key),"duplicate or altered transaction");
                require(m.at("progress_m")==cycle-(j==0?1:0),"coast progression");
                (m.at("level")=="far"?abstract:active).push_back(id);
            }
            report["active"]=active;
            report["abstract"]=abstract;
            report["cycle"]=cycle;
            report["transactions_verified"]=current.size();
            if(steps==0) report["initial_members"]=saved;
            log<<report.dump()<<'\n';
            ++steps;
        }
    }
    auto before=state;
    try {
        lod_step(state,{{"tick",now+1},{"urgent_ids",{"npc-1","npc-2"}},{"quota",1}});
        throw std::runtime_error("quota error missing");
    } catch(const Error& e) {
        require(e.code=="RESOURCE_EXHAUSTED" && e.details.at("instance_id")=="coast-1" && state==before,"quota rollback");
    }
    auto pending=lod_step(state,{{"tick",++now},{"sources",J::array({{{"kind","spectator"},{"position_m",{100,0,0}}}})}});
    require(pending["population"]==J::array({0,0,1000}),"spectator influenced LOD");
    pending=lod_step(state,{{"tick",++now},{"urgent_ids",{"npc-0"}},{"ready",false}});
    require(pending["waiting"]==J::array({"npc-0"}),"missing assets");
    auto blocked=lod_step(state,{{"tick",now+=60},{"blocked_segments",{"road"}}});
    require(blocked["flow"].empty(),"crossed closure");
    auto capped=lod_step(state,{{"tick",now+=60},{"capacity",{{"road",4}}}});
    require(capped["flow"]["road"]==4,"capacity ignored");
    std::cout<<J{{"case","M14-A04"},{"cycles",100},{"members",1000},{"rollback_cycle",50},
        {"status","passed"},{"verified_member_records",steps*1000}}.dump()<<'\n';
}

static double percentile(std::vector<double> v,double p) {
    std::sort(v.begin(),v.end());
    return v.at(size_t(std::ceil(v.size()*p))-1);
}
// 與每輪從已提交檢查點重建的執行路徑逐欄比對，亦可跨建置比較 JSONL。
static void differential(std::ostream& log) {
    auto state=make_city(72,5);
    auto& cp=state["lod"];
    cp["policy"]["min_stay_ticks"]=7;
    for(int i=0;i<72;++i) {
        auto& m=cp["members"]["npc-"+std::to_string(i)];
        m["due_tick"]=i%17;
        m["position_m"]={i*3,0,0};
        m["destination_m"]={0,0,0};
        m["speed_mps"]=5.;
    }
    LodPool resident(cp);
    Tick now=0;
    for(int step=1;step<=360;++step) {
        now+=step%31?1:7;
        int x=step<=110?0:step<=180?135:step<=240?300:20;
        J p={{"tick",now},{"trace",true},{"sources",J::array({{{"position_m",{x,0,0}}}})}};
        if(step==110 || step==111) p["ready"]=false;
        if(step==112) p["blocked_ids"]={"npc-43"};
        if(step%37==0) p["urgent_ids"]={"npc-14"};
        if(step%29==0) p["event_ids"]={"npc-9","npc-1"};
        if(step%43==0) p["positions"]={{"npc-7",{70,90,0}}};
        if(step%73==0) p["blocked_segments"]={"road"};
        if(step%33==0) p["capacity"]={{"road",3}};
        if(step>=180 && step<=210) p["quota"]=5;
        if(step==285) resident=LodPool(resident.checkpoint());
        auto r=resident.step(p);
        auto snapshot=resident.checkpoint();
        auto rebuilt=lod_step(state,p);
        require(rebuilt==r && cp==snapshot,"resident schedule diverged from reconstructed checkpoint");
        log<<J::array({r,snapshot}).dump()<<'\n';
    }
    std::cout<<J{{"case","schedule"},{"ticks",now},{"frames",360},{"status","passed"}}.dump()<<'\n';
}
static void bench(int worlds,int warm,int samples,bool paced,bool legacy,std::ostream& log) {
    std::vector<LodPool> pools;
    for(int i=0;i<worlds;++i) pools.emplace_back(make_city(10000,i).at("lod"));
    J p={{"sources",J::array({{{"position_m",{0,0,0}}}})}};
    std::vector<double> elapsed,waits,work_samples;
    std::array<Tick,3> totals{};
    int late=0,streak=0,max_streak=0;
    Tick starvation=0;
    log<<"tick,elapsed_ms,work_ms,wait_ms,near_ns,mid_ns,far_ns,starved,working_set_bytes\n";
    const auto start=Clock::now();
    timing::FixedRate60 timeline(start);
    require(timeline.deadline(0)==start && timeline.deadline(60)==start+std::chrono::seconds(1)
        && timeline.deadline(9000)==start+std::chrono::seconds(150),"60 Hz deadline drift");
    require(timeline.wait(0)==start,"overdue tick was rebased");
    for(int t=1;t<=warm+samples;++t) {
        const auto scheduled=paced && !legacy?timeline.wait(t-1):timeline.deadline(t-1);
        if(paced && legacy) std::this_thread::sleep_until(scheduled);
        auto begin=Clock::now();
        require(!paced || begin>=scheduled,"early tick");
        p["tick"]=t;
        std::array<Tick,3> ns{};
        Tick missed=0;
        for(auto& pool:pools) {
            std::array<Tick,3> detail{};
            J r=pool.step(p,&detail);
            require(r["population"]==J::array({100,900,9000}),"population drift");
            for(int k=0;k<3;++k) {
                ns[k]+=detail[k];
                missed+=r["starved"][k].get<Tick>();
            }
        }
        auto end=Clock::now();
        if(t<=warm) continue;
        PROCESS_MEMORY_COUNTERS mem{};
        require(GetProcessMemoryInfo(GetCurrentProcess(),&mem,sizeof(mem))!=0,"memory counter failed");
        double work=std::chrono::duration<double,std::milli>(end-begin).count();
        double wait=paced?std::chrono::duration<double,std::milli>(begin-scheduled).count():0.;
        double ms=work+wait;
        elapsed.push_back(ms);
        work_samples.push_back(work);
        waits.push_back(wait);
        if(ms>16.67) {++late;++streak;} else streak=0;
        max_streak=std::max(max_streak,streak);
        starvation+=missed;
        for(int i=0;i<3;++i) totals[i]+=ns[i];
        log<<t<<','<<ms<<','<<work<<','<<wait<<','<<ns[0]<<','<<ns[1]<<','<<ns[2]<<','<<missed<<','<<mem.WorkingSetSize<<'\n';
    }
    p["tick"]=warm+samples+1;
    p["quota"]=1;
    p["urgent_ids"]={"npc-0","npc-1"};
    for(int i=0;i<worlds;++i) {
        auto& pool=pools[i];
        try {pool.step(p);throw std::runtime_error("mandatory quota accepted");}
        catch(const Error& e) {
            require(e.code=="RESOURCE_EXHAUSTED" && e.details.at("instance_id")=="coast-"+std::to_string(i),"wrong instance");
        }
        auto reduced=p;
        reduced.erase("urgent_ids");
        reduced["event_ids"]={"npc-0","npc-1"};
        auto report=pool.step(reduced);
        require(report["deferred"][0]>=1,"quota did not defer");
        auto saved=pool.checkpoint();
        require(saved.at("members").size()==10000,"lost resident");
        for(auto& [id,m]:saved.at("members").items())
            require(m.at("event_key")==std::to_string(i)+"-"+id,"cross instance leak");
        require(saved["members"]["npc-9999"]["progress_m"]>0,"route did not advance");
    }
    std::cout<<J{{"case","M14-A06"},{"scope","LodPool"},{"paced",paced},{"worlds",worlds},
        {"wait_backend",!paced?"unpaced":legacy?"steady_clock.sleep_until":timeline.backend()},
        {"work_p95_ms",percentile(work_samples,.95)},{"work_p99_ms",percentile(work_samples,.99)},
        {"warm_ticks",warm},{"samples",samples},{"over_budget",late},{"max_streak",max_streak},
        {"p50_ms",percentile(elapsed,.50)},{"p95_ms",percentile(elapsed,.95)},
        {"p99_ms",percentile(elapsed,.99)},{"max_ms",percentile(elapsed,1.)},
        {"wait_p95_ms",percentile(waits,.95)},{"wait_p99_ms",percentile(waits,.99)},
        {"work_ns",totals},{"starved",starvation},{"reduced_quota","verified"},
        {"threshold_met",percentile(elapsed,.99)<=16.67}}.dump()<<'\n';
}

int main(int argc,char** argv) try {
    require(argc==2 || argc==6 || (argc==7 && std::string_view(argv[6])=="legacy") ||
        (argc==3 && std::string_view(argv[2])=="compare"),
        "output [compare | worlds warm samples paced [legacy]]");
    std::ofstream log(argv[1]);
    require(bool(log),"cannot create log");
    if(argc==3) differential(log);
    else if(argc==2) functional(log);
    else bench(std::stoi(argv[2]),std::stoi(argv[3]),std::stoi(argv[4]),std::stoi(argv[5])!=0,argc==7,log);
    log.flush();
    require(bool(log),"write error");
    return 0;
} catch(const std::exception& error) {
    std::cerr<<error.what()<<'\n';
    return 1;
}
