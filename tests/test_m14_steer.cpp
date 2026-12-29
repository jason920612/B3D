#include "npc/steer.hpp"
#include "physics/character.hpp"
#include <algorithm>
#include <fstream>
#include <iostream>
#include <map>
#include <set>
#include <numeric>
#include <tuple>

using namespace b3d;
using namespace b3d::physics;
namespace {
void check(bool ok,const std::string& reason) {
    if(!ok) throw std::runtime_error(reason);
}
constexpr int per_side=20;
J bridge(const std::string& module,bool reverse,std::ostream* trace) {
    Bodies all;
    Body floor;
    floor.entity_id=floor.body_id="deck";
    floor.half={4,30,.5};
    floor.p.z=-.5;
    all.push_back(floor);
    std::map<std::string,size_t> index;
    for(int i=0;i<per_side;++i) for(int sign:{1,-1}) {
        Body b;
        b.entity_id=b.body_id=(sign==1?"A":"B")+std::to_string(100+i);
        b.p={-1.6*sign,(i+1)*.8*sign,.8};
        b.kind="capsule";
        b.radius=.2;
        b.half_height=.6;
        index[b.entity_id]=all.size();
        all.push_back(b);
    }
    J state=J::object(), grants=J::array();
    std::set<std::string> finished, approaching;
    std::string last;
    bool ever_expired=false;
    int closed=0, sweeps=0, release=0, last_sign=0, batch=0, max_batch=0;
    int west=per_side, east=per_side;
    for(int tick=1;tick<=15000;++tick) {
        J agents=J::array();
        if(tick==26) {
            Body fallen;
            fallen.entity_id=fallen.body_id="fallen";
            fallen.p={.8,0,.25};
            fallen.half={.3,.35,.25};
            all.push_back(fallen);
        } else if(tick==426) all.pop_back();
        const bool obstacle=tick>=26 && tick<426;
        if(obstacle) agents.push_back({{"entity_id","fallen"},{"kind","fallen"},
            {"position_m",all.back().p},{"half_extents_m",all.back().half},
            {"passage",{{"id","bridge"},{"inside",true}}}});
        for(const auto& [id,i]:index) {
            const auto& b=all[i];
            if(finished.contains(id)) continue;
            const int sign=id.front()=='A'?1:-1;
            const bool inside=std::abs(b.p.x)<=1.25;
            if(std::abs(b.p.y)<.05) approaching.insert(id);
            const V desired=approaching.contains(id)?V{sign*4.,0,0}:V{0,-sign*4.,0};
            J a={{"entity_id",id},{"position_m",b.p},{"radius_m",b.radius},
                {"acceleration_mps2",240},{"turn_radps",190},
                {"velocity_mps",b.v},{"desired_mps",desired},
                {"passage",{{"id","bridge"},{"inside",inside},{"direction",sign},{"exited",b.p.x*sign>1.25}}}};
            if(b.control.contains("applied_delta")) a["feedback"]=b.control;
            agents.push_back(std::move(a));
        }
        if(reverse) std::reverse(agents.begin(),agents.end());
        J r=npc::steer(state,{{"agents",agents},{"tick",tick},{"steer_module",module},{"lease_ticks",360}});
        int owners=0;
        for(auto& a:r.at("items")) {
            const std::string id=a.at("entity_id");
            if(id=="fallen") continue;
            auto& b=all[index.at(id)];
            const int sign=id.front()=='A'?1:-1;
            if(b.p.x*sign>1.25) {
                check(id==last && !finished.contains(id),"Missing reservation on exit");
                finished.insert(id);
                grants.back()["exit_tick"]=tick;
                b.response="ignore";
                ++release;
            }
        }
        for(const auto& a:r.at("items")) {
            const std::string id=a.at("entity_id");
            if(id=="fallen" || finished.contains(id)) continue;
            const V v=a.at("velocity_mps");
            if(!a.at("granted").get<bool>()) {
                check(norm(v)==0,"Non-owner attempted to move");
                continue;
            }
            check(++owners==1,"Duplicate reservation");
            auto& b=all[index.at(id)];
            if(id!=last) {
                const int sign=id.front()=='A'?1:-1;
                batch=sign==last_sign ? batch+1 : 1;
                last_sign=sign;
                if(west && east) max_batch=std::max(max_batch,batch);
                --(sign==1 ? west : east);
                grants.push_back({{"id",id},{"start_tick",tick},{"wait_ticks",a.at("wait_ticks")}});
                last=id;
            }
            if(obstacle) {
                check(id=="A100" && norm(v)<1e-9,"Unsafe entry while obstructed");
                ever_expired|=a.at("expired").get<bool>();
                ++closed;
            }
            const auto start=b.p;
            character(b,all,{{"kind","character"},{"move",{v.x/4,v.y/4}}},{0,0,-9.81},tick);
            ++sweeps;
            check(b.control.at("grounded") && b.control.at("support_id")=="deck","Lost support");
            check(norm(b.p-start-b.control.at("applied_delta").get<V>())<1e-9,"Invalid displacement");
            check(norm(b.p-start-v*dt+b.control.at("blocked_delta").get<V>())<1e-8,"Bypassed M9");
            check(std::abs(b.p.x)>1.25 || std::abs(b.p.y)<.25,"Left bridge corridor");
            if(trace) *trace<<J{{"tick",tick},{"id",id},{"v",v},{"position_m",b.p},
                {"applied_delta",b.control.at("applied_delta")},{"blocked_delta",b.control.at("blocked_delta")},
                {"support_id",b.control.at("support_id")},{"closed",obstacle},{"expired",a.at("expired")}}.dump()<<'\n';
        }
        if(finished.size()==2*per_side) {
            check(ever_expired && closed==400 && max_batch<=2 && release==40 && grants.size()==40,"Bridge invariants");
            return {{"module",module},{"registration",r.at("registration")},{"finished",finished.size()},
                {"tick",tick},{"grants",grants},{"state_sha256",sha256(state.dump())},
                {"sweeps",sweeps},{"closed_ticks",closed},{"max_batch",max_batch},{"expired_inside",ever_expired}};
        }
    }
    throw std::runtime_error("Bridge timeout "+last+" "+all[index.at(last)].body_id+" "+J(all[index.at(last)].p).dump());
}

void check_crowd_slices() {
    // 首尾兩人分屬不同片，單獨選速時對方尚在遠離，合併候選後才須同時制動。
    std::vector<npc::SteerActor> input(38);
    for(size_t i=0;i<input.size();++i) {
        auto& a=input[i];
        a.id="npc-"+std::to_string(i);
        a.pos={double(i%5),20.+double(i%7),i==7?3.:0.};
        a.desired={i%2?1.:-1.,.1,0};
        if(i==0 || i+1==input.size()) {
            double sign=i==0?1.:-1.;
            a.pos={-.3025*sign,0,0};
            a.desired={.2*sign,0,0};
            a.velocity=-a.desired;
            a.turn=190;
            a.acceleration=50;
        }
    }
    input[1].has_feedback=true;
    input[1].stalls=59;
    input[2].pos={0,33,0}; // 距離最遠一排恰好為 7 公尺。
    std::vector<size_t> order(input.size());
    std::iota(order.begin(),order.end(),size_t{});
    std::sort(order.begin(),order.end(),[&](size_t i,size_t j){
        return std::tie(input[i].pos.y,i)<std::tie(input[j].pos.y,j);
    });
    auto expected=input;
    npc::steer_crowd(expected);
    check(expected.front().action=="brake" && expected.back().action=="brake","Missing joint brake");
    check(expected[1].stalls==60 && expected[1].neighbors_truncated>0,"Missing crowd pressure");
    npc::SteerScratch scratch;
    for(size_t slices:{1,6,16}) {
        auto actors=input;
        npc::prepare_crowd(actors,order,scratch);
        for(size_t j=slices;j>0;--j)
            npc::choose_crowd(actors,order,scratch,(j-1)*actors.size()/slices,j*actors.size()/slices);
        check(actors.front().chosen.x>0 && actors.back().chosen.x<0,"Premature joint brake");
        check(scratch.rows[2].count==1,"Range boundary excluded");
        npc::finish_crowd(actors,scratch);
        for(size_t i=0;i<actors.size();++i) {
            const auto& a=actors[i];
            const auto& b=expected[i];
            check(a.chosen.x==b.chosen.x && a.chosen.y==b.chosen.y && a.chosen.z==b.chosen.z &&
                a.action==b.action && a.stalls==b.stalls && a.neighbors_truncated==b.neighbors_truncated,
                "Crowd slice mismatch at "+a.id);
        }
    }
}

void checks() {
    check_crowd_slices();
    std::vector<npc::SteerActor> edge(2);
    edge[0].id="south"; edge[1].id="north";
    edge[0].pos.y=-1e-16; edge[1].pos.y=7.;
    npc::SteerScratch scratch;
    npc::prepare_crowd(edge,{0,1},scratch);
    npc::choose_crowd(edge,{0,1},scratch,0,2);
    check(!scratch.rows[0].count && !scratch.rows[1].count,"Rounded pair across two grid cells");
    J s=J::object();
    J a={{"entity_id","a"},{"position_m",{0,0,0}},{"desired_mps",{4,0,0}},
        {"feedback",{{"applied_delta",{0,0,0}},{"blocked_delta",{.05,0,0}},{"grounded",true},{"support_id","deck"}}}};
    int tick=0;
    for(auto action:{"yield","retreat","replan","stuck"}) {
        J r=npc::steer(s,{{"agents",J::array({a})},{"stall_window",1},{"tick",++tick}});
        check(r.at("items")[0].at("status")==action,"Bad stall escalation");
    }
    const auto before=s;
    try {
        npc::steer(s,{{"steer_module","missing"},{"tick",++tick}});
        throw std::runtime_error("Invalid module accepted");
    } catch(const Error& e) {check(e.code=="CAPABILITY_UNAVAILABLE" && before==s,"Fallback mutated state");}
    a.erase("feedback");
    a["velocity_mps"]={2,0,0};
    J truck={{"entity_id","truck"},{"position_m",{1,0,0}},{"velocity_mps",{0,0,0}},
        {"kind","vehicle"},{"half_extents_m",{.2,.5,1}}};
    J r=npc::steer(s,{{"agents",J::array({truck,a})},{"tick",++tick}});
    const V v=r.at("items")[0].at("velocity_mps");
    check(std::abs(v.x-1.8)<1e-8 && r.at("items")[0].at("status")=="brake","Bad constrained braking");
}
}

int main(int argc,char** argv) {
    try {
        checks();
        J out=J::array();
        std::vector<std::string> modules={"sample.v1","cautious.v1"};
#ifdef B3D_NPC_CLEARANCE
        modules.emplace_back("clearance.v1");
#endif
        for(const auto& name:modules) {
            std::ofstream trace;
            if(argc>1) trace.open(std::string(argv[1])+"."+name+".jsonl");
            auto r=bridge(name,false,argc>1?&trace:nullptr);
            check(argc==1 || trace.good(),"Trace write failed");
            check(r==bridge(name,true,nullptr),"Replay diverged");
            out.push_back(std::move(r));
        }
        std::cout<<out.dump()<<'\n';
        return 0;
    } catch(const std::exception& e) {std::cerr<<e.what()<<'\n';return 1;}
}
