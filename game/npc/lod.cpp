#include "lod.hpp"
#include <algorithm>
#include <chrono>
#include <cmath>
#include <map>
#include <limits>
#include <set>
#include <tuple>
#ifdef _WIN32
#include <windows.h>
#endif

namespace b3d::npc {
namespace {
using Vec = std::array<double,3>;
constexpr const char* levels[]{"near","mid","far"};
Tick thread_cycles() {
#ifdef _WIN32
    ULONG64 cycles=0;
    if(QueryThreadCycleTime(GetCurrentThread(),&cycles)) return cycles;
#endif
    throw Error("CAPABILITY_UNAVAILABLE","Thread cycle measurement unavailable");
}
void check(bool valid, const std::string& message) {
    if (!valid) throw Error("INVALID_ARGUMENT",message);
}
Tick count(const J& p,const char* key,Tick fallback=0) {
    if (!p.contains(key)) return fallback;
    auto& v=p.at(key);
    check(v.is_number_integer() && v>=0 && v<=(1LL<<60),key);
    return v.get<Tick>();
}
Vec xyz(const J& v) {
    check(v.is_array() && v.size()==3,"Expected [x,y,z]");
    for (auto& n:v) check(n.is_number() && std::abs(n.get<double>())<=1e10,"Invalid coordinate");
    return v.get<Vec>();
}
double distance(const Vec& a,const Vec& b) {
    double x=a[0]-b[0], y=a[1]-b[1], z=a[2]-b[2];
    return std::sqrt(x*x+y*y+z*z);
}
bool urgent(const J& m) {
    for (auto k:{"combat","hit","quest_interaction","ragdoll","cutscene","occupant","interaction"})
        if (m.value(k,false)) return true;
    return false;
}
std::set<std::string> strings(const J& p,const char* k) {
    auto values=p.value(k,J::array());
    check(values.is_array(),k);
    std::set<std::string> result;
    for (auto& v:values) {
        check(v.is_string() && !v.get_ref<const std::string&>().empty(),k);
        check(result.insert(v.get<std::string>()).second,"Duplicate ID");
    }
    return result;
}
}

LodPool::LodPool(const J& cp) : base(cp) {
    auto& policy=base.at("policy");
    check(policy.is_object(),"Invalid crowd policy");
    nearIn=policy.value("near_enter_m",15.);
    nearOut=policy.value("near_exit_m",20.);
    midIn=policy.value("mid_enter_m",75.);
    midOut=policy.value("mid_exit_m",90.);
    dwell=count(policy,"min_stay_ticks",30);
    quota=count(policy,"quota",10000);
    double speed=policy.value("max_relative_mps",20.), brake=policy.value("brake_m",3.);
    margin=speed*((count(policy,"load_ticks",6)+count(policy,"wake_ticks",6))/60.)+brake;
    check(nearIn>=0 && nearOut>=nearIn && midIn>=nearOut && midOut>=midIn &&
          speed>=0 && brake>=0 && std::isfinite(margin),"Invalid LOD distances");
    period={count(policy,"near_period",3),count(policy,"mid_period",12),count(policy,"far_period",60)};
    check(period[0]>0 && period[0]<=period[1] && period[1]<=period[2],"Invalid LOD periods");
    last=count(base,"tick");
    auto groups=strings(base,"group_ids");
    for (auto& [id,m]:base.at("members").items()) {
        Member a;
        a.id=id;
        a.group=m.at("group_id");
        check(groups.contains(a.group),"Unknown group");
        a.segment=m.value("segment_id","");
        a.pos=xyz(m.at("position_m"));
        a.end=m.contains("destination_m")?xyz(m.at("destination_m")):a.pos;
        a.speed=m.value("speed_mps",0.);
        a.radius=m.value("radius_m",.35);
        a.progress=m.value("progress_m",0.);
        check(a.speed>=0 && a.speed<=speed && a.radius>0 && a.progress>=0,"Invalid member");
        a.level=0;
        auto level=m.value("level","near");
        while (a.level<3 && levels[a.level]!=level) ++a.level;
        check(a.level<3,"Unknown level");
        a.since=count(m,"since_tick",last);
        a.due=count(m,"due_tick",last);
        a.advanced=count(m,"advanced_tick",last);
        a.updates=count(m,"updates");
        a.forced=urgent(m);
        a.waiting=m.value("waiting",false);
        a.reason=m.value("reason","configured");
        check(a.since<=last && a.advanced<=last,"Future member state");
        members.push_back(std::move(a));
    }
    base["wake_margin_m"]=margin;
    base["periods"]=period;
    base["quota"]=quota;
    base["thresholds_m"]={nearIn,nearOut,midIn,midOut};
}

size_t LodPool::slot(std::string_view id) const {
    auto it=std::lower_bound(members.begin(),members.end(),id,[](const Member& m,auto key){return m.id<key;});
    check(it!=members.end() && it->id==id,"Unknown resident");
    return size_t(it-members.begin());
}

J LodPool::step(const J& p,std::array<Tick,3>* work_ns,std::array<Tick,3>* cpu_cycles,
                std::span<const Position> positions,const LandingCheck& landing) {
    using Clock=std::chrono::steady_clock;
    const Tick tick=count(p,"tick");
    check(tick>last,"Tick must advance");
    auto denied=strings(p,"blocked_ids"),closed=strings(p,"blocked_segments");
    auto immediate=strings(p,"urgent_ids"),events=strings(p,"event_ids");
    auto caps=p.value("capacity",J::object());
    check(caps.is_object(),"Invalid segment capacity");
    std::map<std::string,Tick> capacity,flow;
    for (auto& [name,v]:caps.items()) capacity[name]=count(caps,name.c_str());
    auto applied=p.value("positions",J::object());
    auto sources=p.value("sources",J::array());
    check(sources.is_array() && applied.is_object(),"Invalid frame");
    std::vector<Vec> points;
    for (auto& s:sources) {
        auto kind=s.value("kind","player");
        if (kind=="spectator" || kind=="camera" || !s.value("authoritative",true)) continue;
        points.push_back(xyz(s.at("position_m")));
    }
    struct Sphere {Vec pos; double radius;};
    std::vector<Sphere> occupied;
    auto obstacles=p.value("occupied",J::array());
    check(obstacles.is_array(),"Invalid blockers");
    for(auto& o:obstacles) {
        double radius=o.at("radius_m");
        check(radius>=0,"Invalid blocker radius");
        occupied.push_back({xyz(o.at("position_m")),radius});
    }
    bool ready=p.value("ready",true), trace=p.value("trace",false);
    auto budget=count(p,"quota",quota);
    for(auto& queue:work) queue.clear();
    std::array<size_t,3> population{},processed{},deferred{},starved{};
    std::array<Tick,3> wait{},ns{};
    J waiting=J::array(),changes=J::array();
    size_t used=0;
    const Tick never=std::numeric_limits<Tick>::max();
    // 無外部位移、事件和限流時，保持原分級直到來源變動或抽象成員移動。
    // 每級最早期限以前沒有工作，無需逐人走訪。到期仍依原穩定 ID 順序執行。
    bool stable=budget>=members.size() && immediate.empty() && events.empty() &&
        applied.empty() && closed.empty() && capacity.empty();
    // 固定來源時先檢查外部實現位置是否跨級。只有全部仍在原級才沿用期限佇列。
    bool reuse=stable && schedule.valid && schedule.sources==points;
    if(!positions.empty()) {
        check(applied.empty(),"Conflicting position sources");
        size_t lower=0;
        for(const auto& [index,pos]:positions) {
            check(index>=lower && index<members.size(),"Invalid or unsorted resident slot");
            lower=index+1;
            for(double v:pos) check(std::abs(v)<=1e10,"Invalid coordinate");
            if(!reuse || members[index].level==2) continue;
            auto level=members[index].level;
            double d=1e100;
            for(const auto& src:points) d=std::min(d,distance(pos,src));
            if(level==0 ? d>margin+nearOut : d<=margin+nearIn || d>margin+midOut) reuse=false;
        }
        if(reuse) for(const auto& [index,pos]:positions) {
            if(members[index].level!=2) members[index].pos=pos;
        }
    }
    if(reuse) {
        for(size_t i=0;i<3;++i) {
            population[i]=schedule.tier[i].size();
            if(schedule.earliest[i]>tick) continue;
            schedule.earliest[i]=never;
            for(auto index:schedule.tier[i]) {
                auto due=members[index].due;
                if(due<=tick) work[i].push_back(index);
                else schedule.earliest[i]=std::min(schedule.earliest[i],due);
            }
        }
    } else {
        schedule.valid=false;
        scratch.clear();
        scratch.reserve(members.size());
        bool promote=false;
        size_t essential=0;
        size_t cursor=0;
        for(auto& a:members) {
            auto pos=a.pos;
            if(cursor<positions.size() && positions[cursor].slot==scratch.size()) {
                if(a.level!=2) pos=positions[cursor].value;
                ++cursor;
            }
            if(a.level!=2 && !applied.empty() && applied.contains(a.id)) pos=xyz(applied.at(a.id));
            double d=1e100;
            for (auto& source:points) d=std::min(d,distance(pos,source));
            bool required=a.forced || immediate.contains(a.id);
            int next=required || d<=margin+(a.level==0?nearOut:nearIn)?0:
                d<=margin+(a.level<=1?midOut:midIn)?1:2;
            if (next>a.level && tick-a.since<dwell) { next=a.level; stable=false; }
            if (required) { ++essential; stable=false; }
            if (a.level==2 && next!=2) promote=true;
            scratch.push_back({pos,next,required,required || tick>=a.due || events.contains(a.id) || next<a.level});
        }
        if(essential>budget) throw Error("RESOURCE_EXHAUSTED","Mandatory crowd updates exceed quota",
            {{"instance_id",base.value("instance_id","")},{"required",essential},{"quota",budget}});
        // Evaluate against the same committed geometry before changing any resident.
        // If the geometry provider throws, the authoritative checkpoint stays intact.
        std::vector<unsigned char> pass;
        if(promote && ready && landing) pass.resize(members.size(),1);
        if(promote) for(size_t n=0;n<members.size();++n) {
            if(members[n].level!=2 && scratch[n].next!=2)
                occupied.push_back({scratch[n].pos,members[n].radius});
            if(!pass.empty() && members[n].level==2 && scratch[n].next!=2 &&
               !denied.contains(members[n].id))
                pass[n]=landing(members[n].id,scratch[n].pos,members[n].radius);
        }
        if(stable) {
            schedule.sources=points;
            schedule.earliest.fill(never);
            for(auto& tier:schedule.tier) tier.clear();
        }
        // 成員按穩定 ID 排序，同一步升級時，前一名通過的落點也要納入淨空測試。
        for(size_t n=0;n<members.size();++n) {
            auto& j=scratch[n];
            Member& a=members[n];
            a.pos=j.pos;
            int prior=a.level;
            a.waiting=false;
            if(prior==2 && j.next!=2) {
                bool clear=ready && !denied.contains(a.id) && (pass.empty() || pass[n]);
                if(clear) for(auto& o:occupied) if(distance(o.pos,a.pos)<a.radius+o.radius) {clear=false;break;}
                if(!clear) {
                    stable=false;
                    a.waiting=true;
                    a.reason=ready?"landing_blocked":"load_pending";
                    waiting.push_back(a.id);
                    a.advanced=tick;
                } else occupied.push_back({a.pos,a.radius});
            }
            if (!a.waiting) {
                if (prior!=j.next) {
                    a.level=j.next;
                    a.since=a.advanced=tick;
                    a.due=tick;
                    if (trace) changes.push_back({{"entity_id",a.id},{"from",levels[prior]},
                        {"to",levels[a.level]},{"position_m",a.pos},{"tick",tick}});
                }
                a.reason=j.required?"interaction":points.empty()?"no_source":"distance";
                if(j.required) ++used;
                if(j.due || tick>=a.due) work[a.level].push_back(n);
                else if(stable) schedule.earliest[a.level]=std::min(schedule.earliest[a.level],a.due);
                if(stable) schedule.tier[a.level].push_back(n);
                if(a.level==2 && closed.contains(a.segment)) {
                    a.advanced=tick;
                    a.reason="segment_closed";
                }
            }
            ++population[a.level];
        }
        schedule.valid=stable;
    }
    // 配額緊縮時以最早到期工作優先，避免近距離工作長期霸佔額度。
    std::vector<bool> selected;
    bool limited=work[0].size()+work[1].size()+work[2].size()>budget;
    if(limited) {
        std::vector<size_t> candidates;
        selected.resize(members.size());
        for(auto& queue:work) for(auto a:queue)
            if(!scratch[a].required) candidates.push_back(a);
        auto keep=std::min<size_t>(budget-used,candidates.size());
        // 成員索引與 ID 同序。只選取保留集合，實際執行仍按各級原順序。
        if(keep && keep<candidates.size())
            std::nth_element(candidates.begin(),candidates.begin()+keep,candidates.end(),[&](auto a,auto b) {
                return std::tie(members[a].due,a)<std::tie(members[b].due,b);
            });
        for(size_t i=0;i<keep;++i) selected[candidates[i]]=true;
    }
    for(int i=0;i<3;++i) {
        const auto cycles=cpu_cycles?thread_cycles():0;
        auto start=work_ns?Clock::now():Clock::time_point{};
        auto& queue=work[i];
        if(schedule.valid && !queue.empty()) schedule.earliest[i]=std::min(schedule.earliest[i],tick+period[i]);
        for(auto index:queue) {
            auto& a=members[index];
            Tick delay=tick>a.due?tick-a.due:0;
            wait[i]=std::max(wait[i],delay);
            if(delay>=period[i]) ++starved[i];
            if(limited && !scratch[index].required && !selected[index]) {
                ++deferred[i];
                continue;
            }
            ++processed[i];
            ++a.updates;
            a.due=tick+period[i];
            if(i==2 && !closed.contains(a.segment)) {
                if(!capacity.contains(a.segment) || flow[a.segment]<capacity.at(a.segment)) {
                    double length=distance(a.pos,a.end);
                    double advance=std::min(length,a.speed*((tick-a.advanced)/60.));
                    if(advance>0) {
                        Vec end=a.pos;
                        for(int k=0;k<3;++k) end[k]+=(a.end[k]-a.pos[k])*advance/length;
                        // 遠距離路段不可越過互動來源的喚醒圈。
                        double fraction=1.;
                        for(auto& src:points) {
                            double reach=distance(src,a.pos)-midIn-margin;
                            fraction=std::min(fraction,std::max(0.,reach/advance));
                        }
                        for(int k=0;k<3;++k) a.pos[k]+=(end[k]-a.pos[k])*fraction;
                        schedule.valid=false;
                        a.progress+=advance*fraction;
                        ++flow[a.segment];
                    }
                } else a.reason="capacity";
            }
            a.advanced=tick;
        }
        if(work_ns) ns[i]=std::chrono::duration_cast<std::chrono::nanoseconds>(Clock::now()-start).count();
        if(cpu_cycles) (*cpu_cycles)[i]=thread_cycles()-cycles;
    }
    if(work_ns) *work_ns=ns;
    last=tick;
    base["source_version"]=p.value("source_version",base.value("source_version",""));
    return {{"tick",tick},{"population",population},{"updated",processed},{"deferred",deferred},
            {"starved",starved},{"max_wait_ticks",wait},{"waiting",waiting},{"changes",changes},
            {"flow",flow},{"policy_digest",base.at("policy_digest")}};
}

J LodPool::checkpoint() const {
    J out=base;
    out["tick"]=last;
    for(auto& a:members) {
        auto& m=out["members"][a.id];
        m["level"]=levels[a.level];
        m["position_m"]=a.pos;
        m["progress_m"]=a.progress;
        m["since_tick"]=a.since;
        m["due_tick"]=a.due;
        m["advanced_tick"]=a.advanced;
        m["updates"]=a.updates;
        m["waiting"]=a.waiting;
        m["reason"]=a.reason;
    }
    return out;
}

J configure(J& state,const J& p) {
    J c=state.value("lod",J::object());
    auto groups=strings(p,"group_ids");
    auto digest=p.value("policy_digest","");
    auto tick=count(p,"tick");
    check(!groups.empty() && !digest.empty() && tick>=count(c,"tick"),"Invalid crowd configuration");
    J policy=p.value("policy",J::object());
    if(c.contains("policy_digest") && c["policy_digest"]==digest) {
        if(!p.contains("policy")) policy=c.at("policy");
        check(policy==c.at("policy"),"Policy digest conflict");
    }
    c["policy_digest"]=digest;
    c["policy"]=policy;
    c["group_ids"]=groups;
    c["instance_id"]=state.value("instance_id",p.value("instance_id",""));
    c["tick"]=tick;
    if (!c.contains("members")) c["members"]=J::object();
    auto incoming=p.value("members",J::array());
    check(incoming.is_array(),"Invalid member list");
    for(auto m:incoming) {
        auto id=m.value("entity_id","");
        check(!id.empty() && !c["members"].contains(id),"Duplicate or missing entity_id");
        if(groups.size()==1 && !m.contains("group_id")) m["group_id"]=*groups.begin();
        c["members"][id]=std::move(m);
    }
    LodPool pool(c);
    auto next=pool.checkpoint();
    J result={{"tick",tick},{"policy_digest",digest},{"group_count",groups.size()},
        {"member_count",next.at("members").size()},{"quota",next.at("quota")},
        {"thresholds_m",next.at("thresholds_m")},{"periods",next.at("periods")},
        {"wake_margin_m",next.at("wake_margin_m")}};
    state["lod"]=std::move(next);
    return result;
}
J lod_step(J& state,const J& p) {
    check(state.contains("lod"),"Crowd is not configured");
    LodPool pool(state.at("lod"));
    auto report=pool.step(p);
    state["lod"]=pool.checkpoint();
    return report;
}
}
