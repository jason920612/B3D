#include "steer.hpp"
#ifdef B3D_NPC_CLEARANCE
#include "steer_policy.h"
#include "npc_clearance.hpp"
#endif
#include "physics/world.hpp"
#include <map>
#include <set>
#include <tuple>
#include <unordered_map>

namespace b3d::npc {
namespace {
using namespace physics;
using Id = std::string;
struct Agent : SteerActor {
    Id passage;
    int direction=0;
    bool inside=false, exited=false;
    J result;
};

void require(bool ok,const char* reason) {
    if(!ok) throw Error("INVALID_ARGUMENT",reason);
}
V vector3(const J& j) {
    V v=j.get<V>();
    require(norm(v)<1e9,"NPC vector is out of range");
    return v;
}
V horizontal(V v) {return {v.x,v.y,0};}
V limit(V v,double maximum) {return norm(v)>maximum ? unit(v)*maximum : v;}

// 同一方向有人等待時也只核准一人。離橋必須來自權威位置回報。
void arbitrate(std::map<Id,Agent>& agents,J& gates,const J& p,Tick tick) {
    const int duration=p.value("lease_ticks",180);
    const int batch=p.value("batch_limit",2);
    require(duration>0 && batch>0,"Bad passage policy");
    std::set<Id> blocked;
    for(const auto& id:p.value("blocked_passages",J::array())) blocked.insert(id.get<Id>());
    std::map<Id,std::vector<Agent*>> queues;
    for(auto& [id,a]:agents) {
        if(a.passage.empty() || a.exited) continue;
        if(a.obstacle) {
            if(a.inside) blocked.insert(a.passage);
            continue;
        }
        queues[a.passage].push_back(&a);
        a.permitted=false;
        if(!gates.contains(a.passage)) gates[a.passage]=J::object();
    }
    for(auto& [key,g]:gates.items()) {
        auto& queue=queues[key];
        J old=g.value("since",J::object()), since=J::object();
        Id owner=g.value("owner","");
        for(auto* a:queue) {
            since[a->id]=old.value(a->id,tick);
            if(a->inside && a->id!=owner) blocked.insert(key);
        }
        if(!owner.empty()) {
            auto it=agents.find(owner);
            const bool matched=it!=agents.end() && it->second.passage==key;
            if(matched) {
                auto& a=it->second;
                if(a.inside) g["entered"]=true;
                require(a.exited || a.direction==g.at("direction"),"Cannot reverse a passage lease");
            }
            const bool expired=tick>=g.at("until").get<Tick>();
            if((matched && it->second.exited) || (!g.at("entered").get<bool>() &&
               (expired || !matched || it->second.obstacle))) {
                if(since.contains(owner)) since[owner]=tick;
                owner.clear();
            }
        }
        const int last=g.value("direction",0);
        const int count=g.value("batch",0);
        if(owner.empty() && !queue.empty() && !blocked.contains(key)) {
            auto priority=[&](const Agent* a) {
                return std::tuple{count>=batch && a->direction==last,since.at(a->id).get<Tick>(),a->id};
            };
            auto* first=*std::min_element(queue.begin(),queue.end(),[&](auto* a,auto* b){
                return priority(a)<priority(b);
            });
            owner=first->id;
            g["direction"]=first->direction;
            g["batch"]=last==first->direction ? std::min(batch,count+1) : 1;
            g["until"]=tick+duration;
            g["entered"]=false;
            g["start"]=tick;
        }
        g["owner"]=owner;
        g["since"]=since;
        g["blocked"]=blocked.contains(key);
        for(auto* a:queue) {
            const bool granted=owner==a->id;
            a->permitted=granted && !blocked.contains(key);
            a->result["granted"]=granted;
            a->result["wait_ticks"]=(granted ? g.at("start").get<Tick>() : tick)-since.at(a->id).get<Tick>();
            if(granted) a->result["expired"]=tick>=g.at("until").get<Tick>();
            if(!a->permitted) a->action=blocked.contains(key)?"closed":"queue";
        }
    }
}

void stall_response(SteerActor& a,int stage,const J* input) {
    switch(stage) {
        case 0: break;
        case 1: a.action="yield";a.desired={};break;
        case 2:
            a.action="retreat";
            a.desired=input && input->contains("waiting_m") ?
                limit(horizontal(vector3(input->at("waiting_m"))-a.pos)/dt,a.speed) : V{};
            break;
        case 3: a.action="replan";a.desired={};break;
        default: a.action="stuck";a.desired={};break;
    }
}

void progress(Agent& a,J& stalls,const J& input,int window) {
    if(!a.permitted || a.obstacle || norm(a.desired)<1e-6) {
        stalls.erase(a.id);
        if(!a.permitted) a.desired={};
        return;
    }
    if(!input.contains("feedback")) return;
    const auto& f=input.at("feedback");
    const V moved=vector3(f.at("applied_delta")), blocked=vector3(f.at("blocked_delta"));
    const double advance=dot(moved,unit(a.desired));
    a.result["progress_m"]=advance;
    a.result["blocked_m"]=norm(blocked);
    a.result["grounded"]=f.at("grounded");
    a.result["support_id"]=f.at("support_id");
    if(advance>1e-5) {
        stalls.erase(a.id);
        return;
    }
    const int rounds=std::min(window*4,1+stalls.value(a.id,0));
    stalls[a.id]=rounds;
    stall_response(a,rounds/window,&input);
}

V reachable(const SteerActor& a,V wanted) {
    wanted=limit(wanted,a.speed);
    if(norm(a.velocity)>1e-8 && norm(wanted)>1e-8) {
        const double yaw=std::atan2(cross(a.velocity,wanted).z,dot(a.velocity,wanted));
        const double turn=a.turn*dt;
        if(std::abs(yaw)>turn) {
            if(dot(a.velocity,wanted)<=0) wanted={};
            else wanted=rotate(unit(a.velocity),std::clamp(yaw,-turn,turn))*norm(wanted);
        }
    }
    return a.velocity+limit(wanted-a.velocity,a.acceleration*dt);
}

using Nearby=std::vector<std::pair<double,SteerActor*>>;
enum class Policy { sample, cautious, clearance };
void choose(SteerActor& a,const Nearby& near,Policy policy) {
    if(a.obstacle) {a.chosen=a.velocity;a.action="external";return;}
    const V brake=reachable(a,{});
    a.chosen=brake;
    if(!a.permitted || norm(a.desired)<1e-8) return;
    const bool cautious=policy==Policy::cautious;
    const double horizon=policy==Policy::sample?.5:.8;
    double best=1e20;
    // 只有可控制的行人參與同步仲裁。外部物體以實測速度及完整旋轉包圍半徑預測。
    for(double angle:{0.,-.45,.45,-.9,.9,-1.57,1.57,4.}) {
        const V v=angle==4 ? brake : reachable(a,rotate(a.desired,angle));
        double cost=norm(v-a.desired);
#ifdef B3D_NPC_CLEARANCE
        B3DSteerSample features{cost,1e20,0.,uint32_t(near.size()),0};
#endif
        for(const auto& [distance,b]:near) {
            const V offset=horizontal(b->pos-a.pos);
            const V rel=v-b->velocity;
            const double time=std::clamp(dot(offset,rel)/std::max(1e-12,dot(rel,rel)),0.,horizon);
            const double gap=norm(offset-rel*time)-a.radius-b->radius;
            if(gap<1e-5 && dot(offset,rel)>0) {cost=1e30;break;}
#ifdef B3D_NPC_CLEARANCE
            if(policy==Policy::clearance) {
                features.minimum_gap_m=std::min(features.minimum_gap_m,gap);
                features.inverse_gap_sum+=1./std::max(.01,gap);
                continue;
            }
#endif
            cost+=(cautious?.08:.02)/std::max(.01,gap);
        }
#ifdef B3D_NPC_CLEARANCE
        if(policy==Policy::clearance && cost<1e20) {
            if(!features.neighbors) features.minimum_gap_m=0.;
            cost=b3d_clearance_score(features);
            if(!(cost>=0 && cost<1e20))
                throw Error("EXECUTION_FAILED","Invalid external steering score");
        }
#endif
        if(cost<best) {best=cost;a.chosen=v;}
    }
    if(best==1e20) a.action="brake";
}

void prepare_actor(SteerActor& a) {
    require(norm(a.pos)<1e9 && norm(a.velocity)<1e9 && norm(a.desired)<1e9 &&
        a.radius>0 && a.radius<=1000 && a.speed>0 && a.speed<=1000 &&
        a.turn>0 && a.acceleration>0,"Invalid crowd snapshot");
    a.action.clear();
    a.velocity=horizontal(a.velocity);
    a.desired=horizontal(a.desired);
    if(!a.permitted || a.obstacle || norm(a.desired)<1e-6) {
        a.stalls=0;
        if(!a.permitted) a.desired={};
    } else if(a.has_feedback) {
        if(dot(a.applied_delta,unit(a.desired))>1e-5) a.stalls=0;
        else {
            a.stalls=std::min(240,a.stalls+1);
            stall_response(a,a.stalls/60,nullptr);
        }
    }
}

void select_velocity(SteerActor& a,Nearby& near,Policy policy,int cap) {
    auto less=[](const auto& u,const auto& v) {
        return std::tie(u.first,u.second->id)<std::tie(v.first,v.second->id);
    };
    const size_t count=std::min(size_t(cap),near.size());
    std::partial_sort(near.begin(),near.begin()+count,near.end(),less);
    a.neighbors_truncated=near.size()-count;
    near.resize(count);
    choose(a,near,policy);
    if(!a.obstacle && count && a.neighbors_truncated!=0 &&
       near.back().first<=2*(a.radius+norm(a.velocity)*dt)) {
        a.chosen=reachable(a,{});
        a.action="brake";
    }
}

template<class Mark>
void check_pair(SteerActor* a,SteerActor* b,Mark mark) {
    const V relative=a->chosen-b->chosen;
    const V offset=horizontal(b->pos-a->pos);
    const double approach=dot(offset,relative);
    if(approach<=0) return;
    const double time=std::min(approach/dot(relative,relative),dt*2);
    if(norm(offset-relative*time)<a->radius+b->radius) {
        if(!a->obstacle && dot(offset,a->chosen)>0) mark(a);
        if(!b->obstacle && dot(offset,b->chosen)<0) mark(b);
    }
}

double search_range(const SteerActor& a) {
    return 2*(a.radius+std::max(a.speed,norm(a.velocity))*.8);
}

void sample(const std::vector<SteerActor*>& agents,Policy policy,int cap) {
    // 每格一條索引鏈。只查詢周圍九格，選取順序由距離及 id 決定。
    std::unordered_map<uint64_t,size_t> heads;
    heads.reserve(agents.size());
    std::vector<size_t> next(agents.size());
    auto key=[](int x,int y){return (uint64_t(uint32_t(x))<<32)|uint32_t(y);};
    double range=2;
    for(const auto* a:agents)
        range=std::max(range,search_range(*a));
    auto bin=[&](V v){return std::pair{int(std::floor(v.x/range)),int(std::floor(v.y/range))};};
    for(size_t i=0;i<agents.size();++i) {
        auto [x,y]=bin(agents[i]->pos);
        auto& head=heads[key(x,y)];
        next[i]=head;
        head=i+1;
    }
    std::vector<std::pair<SteerActor*,SteerActor*>> pairs;
    pairs.reserve(agents.size()*4);
    Nearby near;
    for(auto* actor:agents) {
        auto& a=*actor;
        near.clear();
        auto [x,y]=bin(a.pos);
        for(int i=x-1;i<=x+1;++i) for(int j=y-1;j<=y+1;++j) {
            auto it=heads.find(key(i,j));
            if(it==heads.end()) continue;
            for(size_t k=it->second;k;k=next[k-1]) {
                auto* b=agents[k-1];
                if(b==&a || std::abs(b->pos.z-a.pos.z)>2) continue;
                const double d=norm(horizontal(a.pos-b->pos));
                if(d<=range) near.emplace_back(d,b);
            }
        }
        select_velocity(a,near,policy,cap);
        for(const auto& pair:near) pairs.emplace_back(&a,pair.second);
    }
    // 候選各自安全仍可能同時駛入同一空隙。只讀候選後一次套用制動。
    std::vector<SteerActor*> brake;
    for(const auto& [a,b]:pairs) {
        check_pair(a,b,[&](SteerActor* actor){brake.push_back(actor);});
    }
    for(auto* actor:brake) {
        auto& a=*actor;
        a.chosen=reachable(a,{});
        a.action="brake";
    }
}
}

void steer_crowd(std::vector<SteerActor>& actors) {
    std::vector<SteerActor*> frame;
    frame.reserve(actors.size());
    for(auto& a:actors) {
        prepare_actor(a);
        frame.push_back(&a);
    }
    sample(frame,Policy::sample,16);
}

void prepare_crowd(std::vector<SteerActor>& actors,const std::vector<size_t>& order,SteerScratch& scratch) {
    require(order.size()==actors.size(),"Incomplete crowd order");
    scratch.rows.resize(actors.size());
    scratch.range=2;
    for(auto& a:actors) {
        prepare_actor(a);
        scratch.range=std::max(scratch.range,search_range(a));
    }
    // 嚴格遞增且等長的有效索引保證每人恰好出現一次。
    for(size_t i=0;i<order.size();++i) {
        auto j=order[i];
        require(j<actors.size(),"Invalid crowd index");
        // 保留 sample.v1 的格網邊界。跨兩格的兩點相減可能恰好捨入為搜尋半徑。
        scratch.rows[j].bin_x=int(std::floor(actors[j].pos.x/scratch.range));
        scratch.rows[j].bin_y=int(std::floor(actors[j].pos.y/scratch.range));
        if(i) {
            auto k=order[i-1];
            require(std::tie(actors[k].pos.y,k)<std::tie(actors[j].pos.y,j),"Unsorted crowd order");
        }
    }
}

void choose_crowd(std::vector<SteerActor>& actors,const std::vector<size_t>& order,SteerScratch& scratch,
                  size_t first,size_t last) {
    require(first<=last && last<=actors.size(),"Invalid crowd slice");
    Nearby near;
    near.reserve(16);
    for(size_t i=first;i<last;++i) {
        auto& a=actors[i];
        auto& row=scratch.rows[i];
        near.clear();
        // 對差值作比較，避免先算 y ± range 時的捨入使邊界鄰居消失。
        auto it=std::lower_bound(order.begin(),order.end(),-scratch.range,
            [&](size_t j,double bound){return actors[j].pos.y-a.pos.y<bound;});
        for(;it!=order.end();++it) {
            auto& b=actors[*it];
            if(b.pos.y-a.pos.y>scratch.range) break;
            if(*it==i || std::abs(b.pos.z-a.pos.z)>2) continue;
            const auto& cell=scratch.rows[*it];
            if(std::abs(cell.bin_y-row.bin_y)>1 || std::abs(cell.bin_x-row.bin_x)>1) continue;
            const double d=norm(horizontal(a.pos-b.pos));
            if(d<=scratch.range) near.emplace_back(d,&b);
        }
        select_velocity(a,near,Policy::sample,16);
        row.brake=false;
        row.count=near.size();
        for(size_t j=0;j<row.count;++j) row.neighbors[j]=size_t(near[j].second-actors.data());
    }
}

void finish_crowd(std::vector<SteerActor>& actors,SteerScratch& scratch) {
    // 鄰居截斷後不保證對稱，逐條檢查有向邊，所有候選均維持原值至第二輪。
    auto mark=[&](SteerActor* actor){scratch.rows[size_t(actor-actors.data())].brake=true;};
    for(size_t i=0;i<actors.size();++i) {
        const auto& row=scratch.rows[i];
        for(size_t j=0;j<row.count;++j) check_pair(&actors[i],&actors[row.neighbors[j]],mark);
    }
    for(size_t i=0;i<actors.size();++i) if(scratch.rows[i].brake) {
        auto& a=actors[i];
        a.chosen=reachable(a,{});
        a.action="brake";
    }
}

namespace {
J steering_registration(const J& state,const J& p) {
#ifdef _WIN32
    constexpr auto platform="windows-x64";
#else
    constexpr auto platform="linux-x64";
#endif
    const J empty=J::object();
    const J& old=state.contains("steering")?state.at("steering"):empty;
    const auto previous=old.value("module","sample.v1");
    const auto module=p.value("steer_module",previous);
    auto reject=[&](const char* reason) {
        throw Error("CAPABILITY_UNAVAILABLE",reason,{{"candidate",module},{"previous",previous}});
    };
    if(!old.empty() && (!old.contains("module") || !old.contains("version") || old.at("version")!=1))
        reject("Unknown steering state schema");
    J registration={{"module_id",module},{"platform",platform},{"license","project"},
        {"replay","same-build"},{"state_version",1},{"implementation","builtin"}};
    bool available=module=="sample.v1" || module=="cautious.v1";
    bool restored=previous=="sample.v1" || previous=="cautious.v1";
    if(restored && (old.contains("module_sha256")||old.contains("binary_sha256")))
        reject("Unexpected steering state lock");
#ifdef B3D_NPC_CLEARANCE
    if(previous=="clearance.v1" || module=="clearance.v1") {
        const auto info=b3d_clearance_policy();
#ifdef _WIN32
        constexpr auto target=B3D_STEER_WINDOWS_X64;
#else
        constexpr auto target=B3D_STEER_LINUX_X64;
#endif
        if(info.abi!=1 || info.state_version!=1 || info.platform!=target ||
           info.license!=B3D_STEER_PROJECT || info.same_build_replay!=1)
            reject("Invalid steering registration");
        if(previous=="clearance.v1") {
            if(old.value("module_sha256","")!=B3D_CLEARANCE_DIGEST ||
               old.value("binary_sha256","")!=B3D_CLEARANCE_BINARY)
                reject("Steering build no longer matches checkpoint");
            restored=true;
        }
        if(module=="clearance.v1") {
            available=true;
            registration.update(J{{"implementation","linked"},{"abi",1},{"digest",B3D_CLEARANCE_DIGEST},
                {"binary_sha256",B3D_CLEARANCE_BINARY},{"provides",J::array({"b3d.npc.steer.score/1"})},
                {"scope","instance"},{"reload","tick_boundary"},{"provenance","game/npc/clearance/clearance.cpp"}});
        }
    }
#endif
    if(!available || !restored) reject("Steering module unavailable");
    if(p.contains("steer_module_sha256") &&
       (!registration.contains("digest") || p.at("steer_module_sha256")!=registration.at("digest")))
        reject("Unexpected steering module digest");
    return registration;
}

void write_binding(J& steering,const J& registration) {
    steering["module"]=registration.at("module_id");
    steering["version"]=registration.at("state_version");
    if(registration.contains("digest")) {
        steering["module_sha256"]=registration.at("digest");
        steering["binary_sha256"]=registration.at("binary_sha256");
    } else {
        steering.erase("module_sha256");
        steering.erase("binary_sha256");
    }
}
}

J bind_steering(J& state,const J& p) {
    auto registration=steering_registration(state,p);
    if(state.contains("steering") || registration.contains("digest"))
        write_binding(state["steering"],registration);
    return registration;
}

J steer(J& state,const J& p) {
    auto registration=steering_registration(state,p);
    const auto module=registration.at("module_id").get<std::string>();
    J next=state.value("steering",J::object());
    const Tick tick=p.at("tick").get<Tick>();
    require(p.at("tick").is_number_integer() && p.at("tick")>=0 && tick<(Tick(1)<<62) &&
        (!next.contains("tick") || tick>next.at("tick").get<Tick>()),"Expected increasing steering tick");
    const int window=p.value("stall_window",60), cap=p.value("neighbor_limit",16);
    require(window>=1 && window<=100000 && cap>=1 && cap<=128,"Invalid steering quota");
    std::map<Id,Agent> agents;
    const auto& inputs=p.at("agents");
    require(inputs.is_array(),"Expected agents array");
    for(const auto& j:inputs) {
        auto id=j.at("entity_id").get<Id>();
        require(!id.empty() && !agents.contains(id),"Expected unique entity_id");
        auto& a=agents[id];
        a.id=id;
        a.result={{"entity_id",id}};
        a.pos=vector3(j.at("position_m"));
        a.velocity=horizontal(vector3(j.value("velocity_mps",J::array({0,0,0}))));
        a.desired=horizontal(vector3(j.value("desired_mps",J::array({0,0,0}))));
        a.radius=j.value("radius_m",.3);
        a.speed=j.value("max_speed_mps",4.);
        a.turn=j.value("turn_radps",6.);
        a.acceleration=j.value("acceleration_mps2",12.);
        a.obstacle=j.value("kind","npc")!="npc";
        if(j.contains("half_extents_m")) a.radius=std::max(a.radius,norm(horizontal(vector3(j.at("half_extents_m")))));
        require(a.radius>0 && a.radius<=1000 && a.speed>0 && a.speed<=1000 &&
            a.turn>0 && a.acceleration>0,"Invalid NPC motion limits");
        if(j.contains("passage")) {
            const auto& gate=j.at("passage");
            a.passage=gate.at("id").get<Id>();
            a.direction=gate.value("direction",0);
            a.inside=gate.value("inside",false);
            a.exited=gate.value("exited",false);
            require(!a.passage.empty() && !(a.inside && a.exited) &&
                (a.obstacle || a.direction==1 || a.direction==-1),"Invalid passage");
        }
    }
    J gates=next.value("gates",J::object()),stalls=next.value("stalls",J::object());
    arbitrate(agents,gates,p,tick);
    for(const auto& input:inputs) progress(agents.at(input.at("entity_id").get<Id>()),stalls,input,window);
    std::vector<SteerActor*> frame;
    frame.reserve(agents.size());
    for(auto& [id,a]:agents) frame.push_back(&a);
    auto policy=module=="sample.v1"?Policy::sample:module=="cautious.v1"?Policy::cautious:Policy::clearance;
    sample(frame,policy,cap);
    J items=J::array();
    for(auto& [id,a]:agents) {
        a.result["neighbors_truncated"]=a.neighbors_truncated;
        a.result["velocity_mps"]=a.chosen;
        a.result["status"]=a.action.empty()?"move":a.action;
        items.push_back(std::move(a.result));
    }
    state["steering"]={{"tick",tick},{"gates",std::move(gates)},{"stalls",std::move(stalls)}};
    write_binding(state["steering"],registration);
    return {{"tick",tick},{"steer_module",module},{"version",1},
        {"registration",std::move(registration)},{"items",std::move(items)}};
}
}
