#include "island.hpp"
#include "nav.hpp"
#include "steer.hpp"
#include "play/island.hpp"
#include "play/session.hpp"
#include "play/npc_intent.hpp"
#include "world/generate.hpp"
#include "world/module.hpp"
#include "src/platform.hpp"
#include <algorithm>
#include <future>
#include <map>
#include <set>

namespace b3d::npc {
namespace {
using namespace physics;
using std::string;
using play::NpcMotion;
void validate(bool ok,const char* reason) {
    if(!ok) throw Error("INVALID_ARGUMENT",reason);
}
void ensure(bool ok,const char* reason) {
    if(!ok) throw Error("VALIDATION_FAILED",reason);
}
struct Coast {
    Bodies scene;
    J tiles=J::array();
    double center=0, y=0;
    string bridge;
    Coast() {
        scene=play::island_bodies(play::create_session(J::object()),false);
        auto road=std::find_if(scene.begin(),scene.end(),[](auto& b){return b.entity_id=="road";});
        ensure(road!=scene.end() && road->half.x>=300 && road->half.y>=3,"M10 road unavailable");
        y=road->p.y;
        const auto source=world::default_source();
        for(int grid=0;grid<3;++grid) {
            auto cell=world::generate(source,std::to_string(grid)+",0");
            const double width=cell.at("bounds").at("size_m");
            ensure(width==256,"Unsupported coastal grid");
            bool found=false;
            for(auto& e:cell.at("entities")) if(e.at("kind")=="road") {
                ensure(e.at("width")==road->half.y*2 && e.at("centerline")[0][1]==y,
                       "M10 and M12 road mismatch");
                found=true;
                if(e.at("bridge")==true) {
                    center=grid*width+cell.at("terrain").at("river_x_m").get<double>();
                    bridge=e.at("entity_id");
                }
            }
            ensure(found,"Missing arterial");
            tiles.push_back({{"cell_id",cell.at("cell_id")},{"collision_digest",cell.at("collision_digest")},
                             {"cell_revision",sha256(cell.dump())},{"surfaces",J::array()}});
        }
        ensure(!bridge.empty()&&center>300&&center<480,"No M12 river bridge");
    }
};
NpcMotion person(const string& id,V pos) {
    NpcMotion a;
    a.body=play::npc_body({{"entity_id",id},{"position_m",pos},{"velocity_mps",V{}}});
    a.grounded=true;
    return a;
}
V toward(V from,V to) {
    V delta=to-from; delta.z=0;
    return delta*(1./std::max(dt,norm(delta)/4.));
}
void advance(NpcMotion& walker,V v,Bodies& all,Tick t) {
    auto before=walker.body.p;
    play::apply_npc_move(walker,v,all,t,t+1);
    ensure(walker.grounded && walker.support_id=="road","Lost road support");
    ensure(norm(walker.body.p-before-walker.applied_delta)<1e-8 && norm(walker.applied_delta)<=4*dt+1e-6,
           "M9 displacement exceeded");
}
string owner(V pos) {
    return world::cell_key(world::normalize(J(pos)));
}

J walk(Coast coast,const J& p,bool blocked) {
    const auto end=p.at("ticks").get<Tick>();
    const auto restore=p.value("restore_tick",Tick{90});
    const double x=coast.center, y=coast.y;
    auto surface=[&](int cell,string name,double a,double b,double low,double high) {
        coast.tiles.at(cell)["surfaces"].push_back({{"id",name},{"min_m",V{a,low,0}},{"max_m",V{b,high,0}}});
    };
    // The elevated deck is continuous. A temporary work zone can close its
    // main lane; the open adjacent lane still lies on the same M10 collider.
    surface(0,"west",252,256,y,y+1);
    surface(1,"approach",256,x-5,y,y+1);
    surface(1,"main",x-5,x+5,y,y+1);
    surface(1,"exit",x+5,512,y,y+1);
    surface(1,"bypass",x-7,x+7,y-1,y);
    surface(2,"east",512,516,y,y+1);
    J state=J::object();
    auto built=build_tiles(state,{{"cell_ids",{"0,0","1,0","2,0"}},{"profile_ref","island.walk"},
        {"profile",{{"radius",.3},{"speed_mps",4}}},{"build_settings",{{"cells",coast.tiles}}},
        {"world_revision",sha256(coast.tiles.dump())}});
    auto actor=person("walker",{252.5,y+.5,0});
    auto& pos=actor.body.p;
    const V goal{515.5,y+.5,0};
    J query={{"profile_digest",built.at("profile_digest")},{"tick",0},
        {"start",{{"position_m",pos},{"cell_id",owner(pos)}}},{"goal",{{"position_m",goal},{"cell_id",owner(goal)}}}};
    auto original=find_path(state,query);
    ensure(original.at("status")=="complete","Initial route unavailable");
    J plan=original, trace=J::array(),crossings=J::array();
    if(blocked) {
        query["block_revision"]=1;
        query["blocked_ids"]={"main"};
        query["ready_cells"]={"0,0","2,0"};
        plan=find_path(state,query);
        ensure(plan.at("status")=="partial","Missing safe corridor prefix");
        Body closure;
        closure.entity_id=closure.body_id="closed-lane";
        closure.p={x,y+.5,.7};closure.half={5,.47,.7};
        coast.scene.push_back(closure);
    }
    J initial={{"status",plan.at("status")},{"missing",plan.at("missing_cells")},
               {"rejected",J::array()},{"corners",plan.at("corners")}};
    size_t next=1;
    Tick tick=0, waiting=0;
    bool detour=false;
    string current=owner(pos);
    while(tick<end && norm(pos-goal)>.001) {
        ++tick;
        if(blocked && tick==std::min(Tick{20},restore)) {
            // A delayed plan arrives after the closure. Revalidate its original
            // snapshot ticket without replacing the live safe prefix.
            auto late=query;
            late["tick"]=tick;
            late["start"]={{"position_m",pos},{"cell_id",current}};
            late["previous_ticket"]=original.at("ticket");
            auto r=find_path(state,late);
            ensure(!r.at("rejected_previous").empty(),"Stale corridor accepted");
            initial["rejected"]=r.at("rejected_previous");
            initial["late_tick"]=tick;
        }
        if(blocked && tick==restore) {
            query.erase("ready_cells");
            query["tick"]=tick;
            query["start"]={{"position_m",pos},{"cell_id",current}};
            plan=find_path(state,query);
            ensure(plan.at("status")=="complete","No detour");
            next=1;
        }
        auto& points=plan.at("corners");
        while(next<points.size()&&norm(points.at(next).get<V>()-pos)<.001) ++next;
        const V v=next==points.size()?V{}:toward(pos,points.at(next).get<V>());
        if(next==points.size()) ++waiting;
        advance(actor,v,coast.scene,tick);
        auto cell=owner(pos);
        if(cell!=current) {
            crossings.push_back({{"tick",tick},{"from",current},{"to",cell}});
            current=cell;
        }
        if(blocked && tick<restore) ensure(pos.x+actor.body.radius<256,"Crossed unloaded boundary");
        if(std::abs(pos.x-x)<4.9&&pos.y<y) detour=true;
        trace.push_back(J::array({tick,pos,current,v,actor.applied_delta,actor.blocked_delta,actor.support_id}));
    }
    return {{"complete",norm(pos-goal)<.001},{"bridge",coast.bridge},{"blocked",blocked},{"detour",detour},
        {"tile_digests",built.at("tile_digests")},{"initial",initial},{"corners",plan.at("corners")},
        {"tick",tick},{"crossings",crossings},{"wait_ticks",waiting},{"trace",std::move(trace)}};
}

J bridge(Coast coast,const J& p) {
    const Tick fallen=p.value("fallen_tick",Tick{35}), clear=p.value("clear_tick",Tick{435});
    const auto end=p.at("ticks").get<Tick>();
    const auto amount=p.value("per_side",20);
    validate(amount>=1&&amount<=20&&fallen>0&&clear>fallen,"Invalid bridge configuration");
    const double x=coast.center,y=coast.y;
    const string key=coast.bridge;
    auto& scene=coast.scene;
    struct Walker { NpcMotion motion; int sign; size_t slot; bool aligned=false; bool done=false; };
    std::map<string,Walker> actors;
    for(int i=0;i<amount;++i) for(int sign:{1,-1}) {
        string id=(sign==1?"A":"B")+std::to_string(100+i);
        auto agent=person(id,{x-sign*(11.+i),y-sign*1.5,0});
        actors.emplace(id,Walker{agent,sign,scene.size()});
        scene.push_back(agent.body);
    }
    J grants=J::array(),state=J::object();
    Tick t=0,blocked=0,sweeps=0,expired=0;
    size_t exited=0;
    string held;
    while(t<end && exited!=actors.size()) {
        ++t;
        J inputs=J::array();
        if(t==fallen) {
            Body b;b.entity_id=b.body_id="fallen";b.p={x,y,.25};b.half={.35,.4,.25};
            scene.push_back(b);
        }
        if(t==clear) scene.pop_back();
        const bool obstructed=t>=fallen && t<clear;
        if(obstructed) {
            ++blocked;
            inputs.push_back({{"entity_id","fallen"},{"kind","fallen"},{"position_m",scene.back().p},
                {"half_extents_m",scene.back().half},{"passage",{{"id",key},{"inside",true}}}});
        }
        for(auto& [id,a]:actors) if(!a.done) {
            auto& b=a.motion.body;
            if(std::abs(b.p.y-y)<.001) a.aligned=true;
            const bool inside=std::abs(b.p.x-x)<=10+b.radius;
            const bool out=(b.p.x-x)*a.sign>10+b.radius;
            V v=a.aligned?V{a.sign*4.,0,0}:toward(b.p,{b.p.x,y,0});
            J input={{"entity_id",id},{"position_m",b.p},{"velocity_mps",b.v},{"desired_mps",v},
                {"radius_m",b.radius},{"turn_radps",190},{"acceleration_mps2",360},
                {"passage",{{"id",key},{"inside",inside},{"direction",a.sign},{"exited",out}}}};
            if(a.motion.grounded && held==id)
                input["feedback"]={{"applied_delta",a.motion.applied_delta},{"blocked_delta",a.motion.blocked_delta},
                    {"grounded",a.motion.grounded},{"support_id",a.motion.support_id}};
            inputs.push_back(std::move(input));
            if(out) {
                ensure(id==held && !grants.empty() && grants.back().contains("entry_tick"),"Exit without lease");
                grants.back()["exit_tick"]=t;
                grants.back()["end_m"]=b.p;
                a.done=true;
                scene[a.slot].response="ignore";
                held.clear();
                ++exited;
            }
        }
        auto result=steer(state,{{"agents",std::move(inputs)},{"tick",t},{"lease_ticks",360},
            {"steer_module",p.value("steer_module","sample.v1")}});
        int owners=0;
        for(auto& row:result.at("items")) {
            string id=row.at("entity_id");
            if(id=="fallen"||actors.at(id).done) continue;
            auto& a=actors.at(id);
            V v=row.at("velocity_mps");
            if(!row.at("granted").get<bool>()) {
                ensure(norm(v)<1e-8,"Unreserved bridge movement");
                continue;
            }
            auto& motion=a.motion;
            auto& body=motion.body;
            ensure(++owners==1&&(held.empty()||held==id),"Overlapping leases");
            if(held.empty()) {
                held=id;
                grants.push_back({{"entity",id},{"direction",a.sign},{"start_tick",t},
                    {"wait_ticks",row.at("wait_ticks")},{"start_m",body.p}});
            }
            if(obstructed) {
                ensure(norm(v)<1e-8,"Moving during obstruction");
                if(row.at("expired")==true) ++expired;
            }
            auto before=body.p;
            advance(motion,v,scene,t);
            ++sweeps;
            scene[a.slot].p=body.p;
            if(obstructed) ensure(norm(body.p-before)<1e-7,"Moved while blocked");
            if(std::abs(body.p.x-x)<=10+body.radius) {
                ensure(std::abs(body.p.y-y)<.25,"Left single lane");
                if(!grants.back().contains("entry_tick")) {
                    grants.back()["entry_tick"]=t;
                    grants.back()["support_id"]=motion.support_id;
                }
            }
        }
        if(owners==0 && !held.empty()) {
            ensure(!grants.back().contains("entry_tick"),"Lost occupied lease");
            grants.back()["revoked_tick"]=t;
            held.clear();
        }
    }
    return {{"complete",exited==actors.size()},{"tick",t},{"bridge",key},{"river_x_m",x},
        {"center_y_m",y},{"exited",exited},{"blocked_ticks",blocked},{"expired_held_ticks",expired},
        {"sweeps",sweeps},{"grants",std::move(grants)}};
}
}

J simulate_island(const J& request) {
    const auto& p=request.at("parameters");
    const auto ids=request.at("targets").get<std::vector<string>>();
    const auto scenario=p.at("scenario").get<string>();
    const size_t lanes=p.value("workers",size_t{2});
    validate(scenario=="island.walk"||scenario=="island.bridge"||scenario=="island.landing","Unknown island scenario");
    validate(lanes>=1&&lanes<=16&&p.at("ticks").is_number_integer()&&p.at("ticks")>0&&p.at("ticks")<=36000,
             "Island simulation budget");
    const std::set<string> unique(ids.begin(),ids.end());
    validate(unique.size()==ids.size()&&!unique.contains(""),"Expected unique world ids");
    const auto blocked=p.value("blocked_instances",std::set<string>{});
    for(auto& id:blocked) validate(unique.contains(id),"Unknown blocked world");
    validate(scenario=="island.walk" || (blocked.empty()&&!p.contains("restore_tick")),"Expected island.walk");
    validate(scenario=="island.bridge" || (!p.contains("per_side")&&!p.contains("fallen_tick")&&
        !p.contains("clear_tick")&&!p.contains("steer_module")),"Expected island.bridge");
    validate(!p.contains("seed")||p.at("seed")==42,"Island source seed is pinned to 42");
    for(auto field:{"restore_tick","fallen_tick","clear_tick","per_side","workers"})
        if(p.contains(field))
            validate(p.at(field).is_number_integer()&&p.at(field)>0&&p.at(field)<=36000,"Invalid count");
    const Coast source;
    J items=J::array();
    for(size_t offset=0;offset<ids.size();offset+=lanes) {
        std::vector<std::future<J>> jobs;
        for(size_t i=offset;i<std::min(ids.size(),offset+lanes);++i)
            jobs.emplace_back(std::async(std::launch::async,[&,i] {
                const auto& id=ids[i];
                try {
                    J item=scenario=="island.walk"?walk(source,p,blocked.contains(id)):
                        scenario=="island.bridge"?bridge(source,p):island_landing(id,p);
                    item["target"]=id;
                    item["scenario"]=scenario;
                    return item;
                } catch(const Error& e) {
                    if(ids.size()==1) throw;
                    return J{{"target",id},{"error",{{"code",e.code},{"message",e.what()},{"details",e.details}}}};
                }
            }));
        for(auto& job:jobs) items.push_back(job.get());
    }
    for(const auto& item:items) if(item.contains("error"))
        throw Error("PARTIAL","Island simulation failed",{{"items",items}});
    return {{"items",std::move(items)}};
}
}
