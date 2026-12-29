#include "island.hpp"
#include "lod.hpp"
#include "physics/ccd.hpp"
#include "play/island.hpp"
#include "world/generate.hpp"
#include <cmath>

namespace b3d::npc {
namespace {
using physics::Body;
using physics::V;
using Vec=std::array<double,3>;
using std::string;
constexpr int population=1000;
void ensure(bool ok,const string& why) {
    if(!ok) throw Error("INTERNAL_ERROR",why);
}

// Derive the population and the exact supporting road fragments from M12.
// Keep the original stable source keys across cell boundaries.
struct Coast {
    struct Span {double x0,x1,y,half,top; int cell; string key;};
    std::vector<Span> spans;
    J homes=J::object();
    Coast() {
        auto source=world::default_source();
        const auto& nodes=play::island_content().at("nodes");
        for(int grid=0;grid<3;++grid) {
            auto tile=world::generate(source,std::to_string(grid)+",0");
            double offset=grid*tile.at("bounds").at("size_m").get<double>();
            for(const auto& e:tile.at("entities")) {
                if(e.at("kind")=="building") {
                    string id=e.at("entity_id");
                    ensure(nodes.contains(id)&&!homes.contains(id),"Invalid island residence");
                    homes[id]=e.at("residents");
                }
                if(e.at("kind")!="road") continue;
                V center=e.at("local"), half=e.at("half_extent");
                for(const auto& s:e.at("segments")) {
                    string key=s.at("source_key");
                    ensure(nodes.contains(key),"Missing island road span");
                    auto x=s.at("x_m").get<std::array<double,2>>();
                    spans.push_back({offset+x[0],offset+x[1],center.y,half.y,
                                     center.z+half.z,grid,key});
                }
            }
        }
        ensure(!spans.empty(),"Missing streamed road");
    }

    const Span& support(const Vec& p,double r) const {
        for(const auto& s:spans)
            if(s.x0<=p[0] && p[0]<s.x1 && std::abs(s.y-p[1])+r<s.half &&
               std::abs(s.top-p[2])<1e-7) return s;
        throw Error("NOT_FOUND","No loaded coast segment");
    }
};

struct Probes {
    const Coast& coast;
    const physics::Bodies& solids;
    int tested=0,supported=0;
    std::array<int,3> cells{};
    J blocked=J::array();

    bool operator()(const string& id,const Vec& p,double radius) {
        const auto& span=coast.support(p,radius);
        ++tested;
        ++cells[span.cell];
        Body shape;
        shape.entity_id=shape.body_id=id;
        shape.kind="capsule";
        shape.radius=radius;
        shape.half_height=.9-radius;
        shape.p={p[0],p[1],p[2]+.9};
        bool floor=false, clear=true;
        for(const auto& b:solids) {
            if(b.response!="collision" || physics::filtered(shape,b)) continue;
            // Conservative horizontal bound, including yawed box corners.
            const auto d=shape.p-b.center();
            const double reach=std::hypot(b.half.x,b.half.y)+radius+1e-6;
            if(b.kind=="box" && d.x*d.x+d.y*d.y>reach*reach) continue;
            auto hit=physics::sweep(shape,b,0,128,true);
            if(!hit) continue;
            if(b.entity_id=="road" && hit->normal.z<-.99 && hit->depth<=1e-6) {
                floor=true;
            } else {
                clear=false;
                blocked.push_back({{"id",id},{"position_m",p},{"body",b.entity_id},
                    {"depth_m",hit->depth},{"center_m",b.p},{"half_m",b.half},
                    {"span",span.key},{"cell",span.cell}});
            }
        }
        if(floor) ++supported;
        return floor && clear;
    }
    J result() const {
        return {{"tested",tested},{"supported",supported},{"cells",cells},{"blocked",blocked}};
    }
};

J initial(const string& instance,const Coast& coast) {
    J state={{"instance_id",instance}};
    J config={{"tick",0},{"group_ids",{"coast"}},{"policy_digest","island.landing.v1"},
              {"policy",{{"min_stay_ticks",0}}},{"members",J::array()}};
    int n=0;
    for(const auto& [home,count]:coast.homes.items()) {
        for(int i=0;i<count.get<int>();++i,++n) {
            string id="resident-"+std::to_string(1000+n);
            double x=32+1.8*(n%250), y=30+1.3*(n/250);
            config["members"].push_back({{"entity_id",id},{"home",home},{"level","near"},
                {"position_m",{x,y,0}},{"destination_m",{590,y,0}},{"segment_id","coast"},
                {"radius_m",.3},{"speed_mps",1.},{"quest","quest/"+id},{"item","item/"+id},
                {"event_key",instance+"/"+id},{"timer",n},{"rng_cursor",3*n},{"reservation",nullptr}});
        }
    }
    ensure(n==population,"Invalid streamed population");
    configure(state,config);
    return state.at("lod");
}

// The two bitmaps use independent writes. Absence or duplication cannot be
// disguised by deriving the abstract set as a complement of the active set.
J audit(const LodPool& pool,const J& saved,int metres) {
    auto snapshot=pool.checkpoint();
    const auto& members=snapshot.at("members");
    ensure(members.size()==population,"Lost resident");
    string active(population,'0'),abstract(population,'0');
    int slot=0;
    for(const auto& [id,m]:members.items()) {
        const auto& old=saved.at(id);
        for(auto k:{"entity_id","home","quest","item","event_key","timer","rng_cursor","reservation"})
            ensure(m.at(k)==old.at(k),"Transaction changed");
        auto p=m.at("position_m").get<Vec>(), p0=old.at("position_m").get<Vec>();
        ensure(std::abs(p[0]-p0[0]-metres)<1e-7 && p[1]==p0[1] && p[2]==p0[2] &&
               std::abs(m.at("progress_m").get<double>()-metres)<1e-7,"Bad trip progress");
        (m.at("level")=="far"?abstract:active)[slot++]='1';
    }
    return {{"active",active},{"abstract",abstract},{"progress_m",metres},{"tick",snapshot.at("tick")},
            {"transactions_verified",slot}};
}
} // namespace

J island_landing(const string& instance,const J& params) {
    const auto& requested=params.at("ticks");
    if(!requested.is_number_integer() || requested<1 || requested>100)
        throw Error("INVALID_ARGUMENT","Expected 1 through 100 coastal cycles");
    const int cycles=requested.get<int>();
    const Coast coast;
    const auto seed=initial(instance,coast);
    const auto& saved=seed.at("members");
    LodPool pool(seed);
    auto scene=play::create_session(J::object());
    auto clear=play::island_bodies(scene,false);
    // This parked car occupies one candidate capsule, independent of crowd policy.
    const int interrupt=std::min(50,cycles);
    scene["car_position_m"]={32.+249*1.8+interrupt+1.5,30.,0.};
    scene["car_yaw"]=0.;
    auto parked=play::island_bodies(scene,true);
    Tick now=0;
    J rounds=J::array(), ids=J::array();
    for(const auto& [id,m]:saved.items())
        ids.push_back({id,m.at("home"),m.at("quest"),m.at("item"),m.at("event_key")});
    for(int n=1;n<=cycles;++n) {
        J row={{"cycle",n}};
        pool.step({{"tick",++now}});
        row["depart"]=audit(pool,saved,n-1);
        J previous;
        if(n==interrupt) previous=pool.checkpoint().at("members");
        pool.step({{"tick",now+=60}});
        row["travel"]=audit(pool,saved,n);
        J sources=J::array();
        for(int x=32;x<=492;x+=20) sources.push_back({{"position_m",{x+n,32,0}}});
        J request={{"tick",++now},{"sources",sources}};
        J checkpoint;
        if(n==interrupt) {
            checkpoint=pool.checkpoint();
            // Simulate cancellation after half of the landing candidates
            // were queried, before publishing any level or event change.
            struct Interrupted {};
            Probes partial{coast,parked};
            try {
                pool.step(request,nullptr,nullptr,{},[&](const string& id,const Vec& point,double r) {
                    bool ok=partial(id,point,r);
                    if(partial.tested==population/2) throw Interrupted{};
                    return ok;
                });
                ensure(false,"Interrupted promotion completed");
            } catch(const Interrupted&) {
                auto aborted=pool.checkpoint();
                ensure(aborted==checkpoint,"Partial promotion escaped");
                row["cancelled"]={{"tested",partial.tested},{"checkpoint",sha256(aborted.dump())}};
            }
        }
        Probes checks{coast,n==interrupt?parked:clear};
        auto result=pool.step(request,nullptr,nullptr,{},std::ref(checks));
        row["arrival"]=audit(pool,saved,n);
        row["waiting"]=result.at("waiting");
        row["probes"]=checks.result();
        if(n==interrupt) {
            // Far members keep their logical route progress. An obstructed
            // promotion cannot materialize at the candidate coordinate.
            // Keep the previous clear stop available for the waiting queue.
            Probes queue{coast,parked};
            row["queue"]=J::object();
            for(const auto& key:result.at("waiting")) {
                const auto id=key.get<string>();
                const auto& m=previous.at(id);
                const auto point=m.at("position_m").get<Vec>();
                ensure(queue(id,point,m.at("radius_m").get<double>()),"No safe waiting point");
                row["queue"][id]=point;
            }
            row["queue_probes"]=queue.result();
            LodPool restored(checkpoint);
            Probes again{coast,parked};
            auto retry=restored.step(request,nullptr,nullptr,{},std::ref(again));
            auto first=pool.checkpoint(), second=restored.checkpoint();
            ensure(first==second && retry==result && checks.result()==again.result(),"Restore diverged");
            row["rollback"]={{"before",sha256(checkpoint.dump())},{"after",sha256(first.dump())},
                             {"replayed",sha256(second.dump())}};
            pool=std::move(restored);
            Probes reopened{coast,clear};
            request["tick"]=++now;
            auto resumed=pool.step(request,nullptr,nullptr,{},std::ref(reopened));
            row["retry"]=audit(pool,saved,n);
            row["retry_probes"]=reopened.result();
            row["retry_waiting"]=resumed.at("waiting");
        }
        rounds.push_back(std::move(row));
    }
    return {{"scenario","island.landing"},{"instance_id",instance},{"homes",coast.homes},
            {"residents",std::move(ids)},{"rounds",std::move(rounds)},{"tick",now}};
}
} // namespace b3d::npc
