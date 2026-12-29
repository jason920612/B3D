#include "npc/city.hpp"
#include "src/fixed_rate.hpp"
#include <psapi.h>
#include <algorithm>
#include <fstream>
#include <iostream>

using namespace b3d;
using Clock=timing::FixedRate60::Clock;
using Counts=npc::CityCounts;
constexpr auto population=npc::coast_population;
constexpr size_t lanes=6;

static void check(bool ok,const char* error) {
    if(!ok) throw std::runtime_error(error);
}
static Tick ns(Clock::time_point from,Clock::time_point to) {
    return std::chrono::duration_cast<std::chrono::nanoseconds>(to-from).count();
}
static J verify(npc::CityBatch& cities,size_t i,Tick last) {
    auto info=cities.observe(i);
    auto name=info.at("instance_id").get<std::string>();
    check(info.at("quest")!="available","quest never accepted");
    if(last>=9000) check(info.at("rewards")==1 && info.at("beacon")==true,"quest not completed");
    auto previous=cities.lod_checkpoint(i);
    try {
        cities.finish_lod(i,{{"quota",1},{"urgent_ids",{"npc-0","npc-1"}}});
        throw std::runtime_error("quota accepted");
    } catch(const Error& e) {
        check(e.code=="RESOURCE_EXHAUSTED" && e.details.at("instance_id")==name &&
            previous==cities.lod_checkpoint(i),"quota rejection changed instance");
    }
    auto reduced=cities.finish_lod(i,{{"quota",1},{"event_ids",{"npc-0","npc-1"}}});
    check(reduced.at("deferred").at(0)>=1,"expected deferral");
    auto saved=cities.lod_checkpoint(i);
    check(saved.at("members").size()==10000,"lost resident");
    for(int j=0;j<10000;++j) {
        auto id="npc-"+std::to_string(j);
        auto& m=saved.at("members").at(id);
        check(m.at("event_key")==name+"/"+id && m.at("quest")==name+"/delivery" &&
            m.at("item")==id+"/bag","identity or inventory changed");
        if(j>=1000) check(m.at("progress_m")>0,"far route stalled");
    }
    info["far_progress_m"]=previous.at("members").at("npc-9999").at("progress_m");
    info["deferred"]=reduced.at("deferred");
    return info;
}
static J loaded_modules() {
    HMODULE modules[1024];
    DWORD bytes{};
    check(EnumProcessModules(GetCurrentProcess(),modules,sizeof(modules),&bytes) && bytes<=sizeof(modules),"module list");
    J result=J::array();
    for(size_t i=0;i<bytes/sizeof(HMODULE);++i) {
        wchar_t name[MAX_PATH]{};
        check(GetModuleBaseNameW(GetCurrentProcess(),modules[i],name,MAX_PATH)!=0,"module name");
        auto u8=Path(name).u8string(); result.push_back(std::string(u8.begin(),u8.end()));
    }
    return result;
}
static double quantile(const std::vector<Tick>& sorted,int percent) {
    return sorted.at((sorted.size()*percent+99)/100-1)/1.e6;
}
int main(int argc,char** argv) try {
    check(argc==6,"csv worlds warm samples paced");
    int worlds=std::stoi(argv[2]),warm=std::stoi(argv[3]),samples=std::stoi(argv[4]);
    bool paced=std::stoi(argv[5])!=0;
    check((worlds==1 || worlds==4) && warm>=0 && samples>=2 && samples<=9000 && warm<=9000-samples,"invalid run");
    std::ofstream log(argv[1]);
    log.exceptions(std::ios::failbit|std::ios::badbit);
    log<<"tick,warm,scheduled_ns,begin_ns,end_ns,elapsed_ns,wait_ns,work_ns,working_set_bytes,quest_ns,lod_ns,"
          "quest_cycles,lod_cycles,near_actor_cycles,mid_actor_cycles,moves,quest_events,planning_ns,steering_ns,motion_ns";
    for(auto tier:{"near","mid","far"})
        for(auto field:{"ns","lod_cycles","updated","routes","deferred","starved","max_wait_ticks"}) log<<','<<tier<<'_'<<field;
    log<<std::endl;
    auto init=Clock::now();
    std::vector<std::string> ids;
    for(int i=0;i<worlds;++i) ids.push_back("city-"+std::to_string(i));
    npc::CityBatch cities(ids,lanes);
    std::vector<Tick> elapsed,waits,works;
    Counts totals{},starved{},deferred{},updates{};
    Tick peak=0,first=0;
    int late=0,streak=0,longest=0;
    const auto epoch=Clock::now();
    timing::FixedRate60 timeline(epoch);
    for(int t=1;t<=warm+samples;++t) {

        auto scheduled=paced?timeline.wait(t-1):Clock::now();
        auto begin=paced?Clock::now():scheduled;
        auto s=cities.step();
        auto end=Clock::now();
        Tick all=ns(scheduled,end),wait=ns(scheduled,begin),work=ns(begin,end);
        if(t==1) first=work;
        PROCESS_MEMORY_COUNTERS mem{};
        check(GetProcessMemoryInfo(GetCurrentProcess(),&mem,sizeof(mem))!=0,"memory counter");
        log<<t<<','<<(t<=warm)<<','<<ns(epoch,scheduled)<<','<<ns(epoch,begin)<<','<<ns(epoch,end)<<','
            <<all<<','<<wait<<','<<work<<','<<mem.WorkingSetSize<<','<<s.quest_ns<<','<<s.lod_ns<<','
            <<s.quest_cycles<<','<<s.lod_cycles<<','<<s.near_cycles<<','<<s.mid_cycles<<','<<s.moves<<','<<s.quest_events<<','<<s.planning_ns<<','<<s.steering_ns<<','<<s.motion_ns;
        for(int k=0;k<3;++k)
            log<<','<<s.tier_ns[k]<<','<<s.tier_cycles[k]<<','<<s.updated[k]<<','<<s.routes[k]<<','<<s.deferred[k]<<','<<s.starved[k]<<','<<s.max_wait[k];
        log<<std::endl;
        if(t<=warm) continue;
        peak=std::max<Tick>(peak,mem.WorkingSetSize);
        for(int k=0;k<3;++k) {
            totals[k]+=s.tier_ns[k];
            starved[k]+=s.starved[k];
            deferred[k]+=s.deferred[k];
            updates[k]+=s.updated[k];
        }
        elapsed.push_back(all);
        waits.push_back(wait);
        works.push_back(work);
        if(all>16670000) {++late;++streak;} else streak=0;
        longest=std::max(streak,longest);
    }
    log.close();
    J verified=J::array();
    for(int i=0;i<worlds;++i) verified.push_back(verify(cities,i,warm+samples));
    for(auto values:{&elapsed,&waits,&works}) std::sort(values->begin(),values->end());
    auto p99=quantile(elapsed,99);
    std::cout<<J{{"case","M14-A06"},{"scope","city"},{"worlds",worlds},{"worker_threads",lanes},
        {"tick_priority",cities.tick_priority()},
        {"loaded_modules",loaded_modules()},{"compiled_modules",{"assets","npc","physics","play"}},
        {"graphics_device_count",0},{"graphics_device_source","headless_no_device_creation"},
        {"population_per_world",population},{"init_ns",ns(init,epoch)},{"first_work_ns",first},
        {"paced",paced},{"wait_backend",paced?timeline.backend():"unpaced"},{"samples",samples},{"warm_ticks",warm},
        {"p50_ms",quantile(elapsed,50)},{"p95_ms",quantile(elapsed,95)},{"p99_ms",p99},{"max_ms",quantile(elapsed,100)},
        {"wait_p95_ms",quantile(waits,95)},{"wait_p99_ms",quantile(waits,99)},
        {"work_p95_ms",quantile(works,95)},{"work_p99_ms",quantile(works,99)},
        {"over_budget",late},{"max_streak",longest},{"peak_sampled_bytes",peak},{"tier_ns",totals},
        {"starved",starved},{"deferred",deferred},{"updates",updates},{"reduced_quota",verified},
        {"threshold_met",paced && warm==1800 && samples==7200 && p99<=16.67}}.dump()<<'\n';
    return 0;
} catch(const std::exception& e) {
    std::cerr<<e.what()<<'\n';
    return 1;
}
