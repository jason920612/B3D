#include "replication.hpp"
#include "simulation.hpp"
#include <algorithm>
#include <array>
#include <cmath>
#include <ctime>
#include <deque>
#include <map>
#include <set>
#include <vector>
#ifdef B3D_HAS_PHYSICS
#include "physics/character.hpp"
#include "physics/query.hpp"
#endif

namespace b3d::network {
namespace {
constexpr size_t window=16, chunk_bytes=16384, max_bytes=1024*1024;

// 位置及速度以毫米為單位捨入，摘要固定在同一可見集合。
J quantize(J view) {
    for(auto group:{"players","npcs","bodies"}) if(view.contains(group))
        for(auto& p:view.at(group))
            for(auto key:{"position_m","velocity_mps"})
                if(p.contains(key)) for(auto& x:p.at(key)) x=std::round(x.get<double>()*1000.)/1000.;
    return view;
}
J scope_header(const J& peer,const J& view) {
    return {peer.value("role",""),peer.value("player_id",J()),peer.value("authority_epoch",J()),
            view.at("instance_id"),view.at("world_id"),view.value("visibility_version",0ULL)};
}
J scope_item(const char* group,const std::string& id,const J& p) {
    J fields=J::array();
    for(const auto& [key,value]:p.items()) fields.push_back(key);
    J entry={group,id,p.value("generation",1ULL),p.value("geometry_version",J()),
             p.value("partition_id",J()),p.value("teleport_seq",0ULL)};
    entry.push_back(std::move(fields));
    return entry;
}
std::string visibility(const J& peer,const J& view) {
    J scope=scope_header(peer,view);
    for(auto group:{"players","npcs","bodies"}) if(view.contains(group))
        for(const auto& [id,p]:view.at(group).items()) scope.push_back(scope_item(group,id,p));
    return sha256(scope.dump());
}
void remember(J& frames,const std::string& id,const J& view){
    if(frames.is_null()) frames=J::array();
    if(!frames.empty()&&frames.back().at("id")==id) return;
    frames.push_back({{"id",id},{"view",view}});
    if(frames.size()>window) frames.erase(frames.begin());
}
const J* find_view(const J& frames,const std::string& id){
    for(auto it=frames.rbegin();it!=frames.rend();++it)
        if(it->at("id")==id) return &it->at("view");
    return nullptr;
}
J retry(const char* reason){ return {{"resync",true},{"reason",reason}}; }
}

// Only the fixed public rigid-body schema can reuse the scope digest. Position
// and velocity never participate in scope, but are always rechecked for range,
// quantized and signed in the full snapshot below.
static std::string body_scope(const J& batch,BodyScope* cache) {
    auto compute=[&] {return visibility(J::object(),batch);};
    if(!cache) return compute();
    const auto& bodies=batch.at("bodies");
    const auto& instance=batch.at("instance_id").get_ref<const std::string&>();
    const auto& world=batch.at("world_id").get_ref<const std::string&>();
    bool hit=cache->instance==instance && cache->world==world && !cache->digest.empty()
             && cache->ids.size()==bodies.size();
    size_t index=0;
    for(auto& [id,body]:bodies.items()) {
        if(body.size()!=5 || !body.contains("entity_id") || !body.contains("generation") ||
           !body.contains("position_m") || !body.contains("velocity_mps") || !body.contains("yaw_rad") ||
           !body.at("generation").is_number_integer() || body.at("generation")!=1) return compute();
        if(hit && cache->ids[index]!=id) hit=false;
        ++index;
    }
    if(hit) return cache->digest;
    BodyScope next{instance,world,compute(),{}};
    next.ids.reserve(bodies.size());
    for(auto it=bodies.begin();it!=bodies.end();++it) next.ids.push_back(it.key());
    *cache=std::move(next);
    return cache->digest;
}

SharedBodies encode_bodies(const J& world,BodyScope* cache) {
    auto bodies=common_bodies(world);
    if(bodies.empty()) return {};
    J batch={{"instance_id",world.at("instance_id")},{"world_id",world.at("world_id")}};
    batch["bodies"]=std::move(bodies);
    batch=quantize(std::move(batch));
    SharedBodies shared;
    shared.raw=batch.at("bodies").dump();
    shared.scope=body_scope(batch,cache);

    // Check ranges before rounding. A single distant item requires separate views.
    auto view=visible(world,"",false);
    if(!common_visibility(world,view)) return shared;
    shared.scope_view={{"instance_id",view.at("instance_id")},{"world_id",view.at("world_id")}};
    view=quantize(std::move(view));
    view["bodies"]=nullptr;
    auto& raw=shared.public_view;
    raw.reserve(shared.raw.size()+4096);
    raw.push_back('{');
    for(auto& [key,value]:view.items()) {
        if(raw.size()>1) raw.push_back(',');
        raw.append(J(key).dump()).push_back(':');
        if(key=="bodies") raw.append(shared.raw);
        else if(key=="players") {
            raw.push_back('{');
            for(auto& [id,item]:value.items()) {
                if(!shared.players.empty()) raw.push_back(',');
                raw.append(J(id).dump()).push_back(':');
                auto& part=shared.players[id];
                part.start=raw.size();
                raw.append(item.dump());
                part.length=raw.size()-part.start;
                part.scope=scope_item("players",id,item).dump();
                part.fields=std::move(item);
            }
            raw.push_back('}');
        } else raw.append(value.dump());
    }
    raw.push_back('}');
    if(view.contains("npcs")) for(const auto& [id,npc]:view.at("npcs").items())
        shared.npc_scope.append(",").append(scope_item("npcs",id,npc).dump());
    return shared;
}

std::string stream_snapshot(J& peer,const J& world,const std::string& player,const SharedBodies& shared) {
    std::string raw,scope;
    auto own=shared.players.find(player);
    if(own!=shared.players.end()&&!player.empty()) {
        // Only replace the caller's public JSON value at its encoded boundary.
        const auto& part=own->second;
        auto item=part.fields;
        add_private_fields(item,world,player);
        raw.reserve(shared.public_view.size()+256);
        raw.append(shared.public_view,0,part.start).append(item.dump())
           .append(shared.public_view,part.start+part.length);
        auto metadata=scope_header(peer,shared.scope_view).dump();
        metadata.pop_back();
        for(const auto& [id,other]:shared.players) {
            metadata.push_back(',');
            if(id==player) metadata.append(scope_item("players",id,item).dump());
            else metadata.append(other.scope);
        }
        metadata.append(shared.npc_scope).push_back(']');
        scope=sha256(sha256(metadata)+shared.scope);
    } else {
        auto next=quantize(visible(world,player,shared.raw.empty()));
        scope=sha256(visibility(peer,next)+shared.scope);
        if(!shared.raw.empty()) next["bodies"]=nullptr;
        raw=next.dump();
        if(!shared.raw.empty()) {
            constexpr std::string_view field="\"bodies\":null";
            const auto pos=raw.find(field);
            if(pos==std::string::npos) throw Error("EXECUTION_FAILED","Missing body projection");
            raw.replace(pos+field.size()-4,4,shared.raw);
        }
    }
    if(raw.size()>max_bytes) throw Error("RESOURCE_EXHAUSTED","Watch snapshot exceeds budget");
    auto& tx=peer.at("replication");
    if(tx.at("scope")!=scope) {
        tx["scope"]=scope;
        tx["revision"]=tx.at("revision").get<Tick>()+1;
    }
    auto digest=sha256(raw),id=sha256(scope+tx.at("revision").dump()+digest);
    J head={{"baseline_id",id},{"visible_digest",digest},{"tick",world.at("tick")},
            {"scope_digest",scope},{"visibility_version",tx.at("revision")},
            {"snapshot_id",id},{"reliable",true},{"chunk_count",1}};
    auto wire=head.dump();
    wire.reserve(wire.size()+raw.size()+16);
    wire.pop_back();
    wire.append(",\"snapshot\":").append(raw).push_back('}');
    return wire;
}

J replicate(J& peer,J view,const J& parameters){
    J next=quantize(std::move(view));
    auto raw=next.dump();
    if(raw.size()>max_bytes) throw Error("RESOURCE_EXHAUSTED","Visible state exceeds snapshot budget");
    auto scope=visibility(peer,next);
    auto& tx=peer["replication"];
    if(tx.is_null()) tx=J::object();
    if(tx.value("scope","")!=scope){
        tx={{"scope",scope},{"revision",tx.value("revision",0ULL)+1},{"frames",J::array()}};
    }
    auto& frames=tx["frames"];
    bool reset=parameters.value("resync",false);
    std::string ack=parameters.value("ack_baseline",tx.value("ack",""));
    auto* base=reset ? nullptr : find_view(frames,ack);
    const auto digest=sha256(raw);
    const auto id=sha256(scope+tx.at("revision").dump()+digest);
    J packet={{"baseline_id",id},{"visible_digest",digest},{"tick",next.at("tick")},
              {"scope_digest",scope},{"visibility_version",tx.at("revision")}};
    if(base){
        tx["ack"]=ack;
        packet["base_id"]=ack;
        packet["delta"]=J::diff(*base,next);
        packet["reliable"]=packet.dump().size()+32>1200;
    }else{
        tx.erase("ack");
        packet["snapshot_id"]=id;
        packet["reliable"]=true;
        if(raw.size()<=chunk_bytes){
            packet["snapshot"]=next;
            packet["chunk_count"]=1;
        }else{
            auto& chunks=packet["chunks"]=J::array();
            for(size_t offset=0;offset<raw.size();){
                size_t end=std::min(offset+chunk_bytes,raw.size());
                while(end<raw.size()&&(raw[end]&0xc0)==0x80) --end;
                chunks.push_back(raw.substr(offset,end-offset));
                offset=end;
            }
            packet["chunk_count"]=chunks.size();
        }
    }
    auto& stats=peer["replication_stats"];
    if(stats.is_null()) stats=J::object();
    // The snapshot has already been encoded for its digest. Count that payload
    // once and encode only the surrounding header when measuring downlink.
    size_t bytes;
    if(packet.contains("snapshot")) {
        J snapshot=std::move(packet.at("snapshot"));
        bytes=packet.dump().size()-4+raw.size(); // replace JSON null
        packet.at("snapshot")=std::move(snapshot);
    } else bytes=packet.dump().size();
    stats["down_bytes"]=stats.value("down_bytes",0ULL)+bytes;
    if(!base) stats["snapshots"]=stats.value("snapshots",0ULL)+1;
    if(reset) stats["resyncs"]=stats.value("resyncs",0ULL)+1;
    if(reset) frames.clear();
    remember(frames,id,next);
    return packet;
}

Tick apply_stream(J& client,J&& packet) {
    // Stream-only connections receive independent complete snapshots. Validate
    // the full canonical form but never retain a redundant delta history.
    auto& view=packet.at("snapshot");
    const auto digest=sha256(view.dump());
    const auto tick=view.at("tick").get<Tick>();
    const auto scope=packet.at("scope_digest").get<std::string>();
    const auto revision=packet.at("visibility_version").get<Tick>();
    if(packet.at("visible_digest")!=digest || packet.at("tick")!=tick ||
       packet.at("snapshot_id")!=packet.at("baseline_id") || packet.at("chunk_count")!=1 ||
       packet.at("baseline_id")!=sha256(scope+packet.at("visibility_version").dump()+digest) ||
       (!client.is_null() && (revision<client.at("revision").get<Tick>() || tick<=client.at("tick").get<Tick>())))
        throw Error("REVISION_CONFLICT","Invalid stream snapshot");
    client["revision"]=revision;
    client["view"]=std::move(view);
    client["tick"]=tick;
    client["baseline_id"]=packet.at("baseline_id");
    return tick;
}

J apply_replica(J& client,const J& packet){
    try{
        auto id=packet.at("baseline_id").get<std::string>();
        auto revision=packet.at("visibility_version").get<Tick>();
        auto tick=packet.at("tick").get<Tick>();
        if(client.is_null()) client=J::object();
        auto old=client.value("revision",0ULL);
        if(revision<old||(revision==old&&tick<client.value("tick",0ULL)))
            return {{"ignored",true},{"reason","stale"}};
        J next;
        if(packet.contains("delta")){
            if(old!=revision||!client.contains("frames")) return retry("missing_baseline");
            auto* base=find_view(client.at("frames"),packet.at("base_id").get<std::string>());
            if(!base) return retry("missing_baseline");
            next=base->patch(packet.at("delta"));
        }else{
            if(packet.at("snapshot_id")!=id) return retry("snapshot_id");
            if(packet.contains("chunks")){
                auto& chunks=packet.at("chunks");
                if(chunks.size()!=packet.at("chunk_count").get<size_t>()) return retry("missing_chunk");
                std::string raw;
                for(auto& chunk:chunks){
                    raw+=chunk.get_ref<const std::string&>();
                    if(raw.size()>max_bytes) return retry("size_limit");
                }
                next=J::parse(raw);
            }else{
                if(packet.at("chunk_count")!=1) return retry("missing_chunk");
                next=packet.at("snapshot");
            }
        }
        auto digest=sha256(next.dump());
        if(next.at("tick")!=tick||packet.at("visible_digest")!=digest||
           sha256(packet.at("scope_digest").get<std::string>()+packet.at("visibility_version").dump()+digest)!=id)
            return retry("digest_mismatch");
        if(old!=revision) client=J::object();
        remember(client["frames"],id,next);
        client["revision"]=revision;
        client["view"]=std::move(next);
        client["tick"]=tick;
        client["baseline_id"]=id;
        return {{"ack_baseline",id},{"tick",tick}};
    }catch(const J::exception&){return retry("invalid_packet");}
}

J interpolate_replica(const J& client,double render_tick){
    const auto& frames=client.at("frames");
    if(frames.empty()) throw Error("NOT_FOUND","No committed samples");
    const J* a=&frames.front().at("view");
    for(const auto& frame:frames){
        const J& b=frame.at("view");
        double from=a->at("tick"),to=b.at("tick");
        if(render_tick>=to){a=&b;continue;}
        J visual=*a;
        if(to>from&&to-from<=8&&render_tick>from){
            const auto blend=(render_tick-from)/(to-from);
            for(auto group:{"players","npcs","bodies"}) if(visual.contains(group))
            for(auto& [id,p]:visual.at(group).items()) if(p.contains("position_m")){
                auto& origin=p.at("position_m");
                const auto& dest=b.at(group).at(id).at("position_m");
                for(size_t i=0;i<origin.size();++i)
                    origin[i]=std::lerp(origin[i].get<double>(),dest.at(i).get<double>(),blend);
            }
        }
        return visual;
    }
    return *a;
}

namespace {
using Point=std::array<double,3>;
double correction_length(const Point& a,const Point& b){
    return std::hypot(a[0]-b[0],a[1]-b[1],a[2]-b[2]);
}

J delivery(J& log,const J* replay){
    const Tick seed=log.at("seed");
    J w={{"tick",0},{"instance_id",log.at("instance_id")},{"world_id","island"},{"seed",seed},
         {"players",J::object()},{"key_owner",""}};
    if(replay) w=replay->at("initial");
    else{
        init_sim(w,{{"enable_npc",false}});
        add_player(w,"p1");
    }
    log["initial"]=w;
    J peer=J::object(),client=J::object(),base=visible(w,"p1");
    auto ack=apply_replica(client,replicate(peer,base,J::object()));
    std::map<int,std::vector<J>> channel;
    std::set<std::string> event_ids;
    J& samples=log["samples"]=J::array();
    int survived=0,dropped=0,reordered=0,duplicates=0,recovered=0,bad=0,reset=0,delivered=0;
    size_t peak=0,up=0;
    bool waiting=false;
    double max_error=0.;
    auto predicted=base.at("players").at("p1").at("position_m").get<Point>();
    for(int t=1;t<=720;++t){
        J input=J::array();
        if(t==15) input.push_back({{"action","interact"},{"value",true}});
        if(t>20&&t<=600){
            auto sign=(((t-21)/60+seed)%2==0)?1.:-1.;
            input.push_back({{"action","move"},{"value",{.5*sign,0.}}});
        }
        int due=t;
        if(replay){
            auto& row=replay->at("samples").at(t-1);
            due=row.at("due_tick");
            input=row.at("actions");
        }else if(t<=600){
            if(t%10==0) due=-1;
            else due=t+3+(++survived%17==0?4:0);
        }
        w["tick"]=t;
        validate_actions(input);
        auto events=step_sim(w,{{"p1",input}});
        for(auto& e:events) if(!event_ids.insert(e.at("event_id").get<std::string>()).second) ++duplicates;
        auto view=visible(w,"p1");
        auto packet=replicate(peer,view,ack);
        up+=ack.dump().size()+input.dump().size();
        if(due<0) ++dropped;
        else channel[due].push_back(packet);
        if(t==300) client.erase("frames");
        auto prior=client.at("view").at("players").at("p1");
        if(prior.contains("velocity_mps")){
            auto velocity=prior.at("velocity_mps").get<Point>();
            for(size_t k=0;k<3;++k) predicted[k]+=velocity[k]/60.;
        }
        double error=0.;
        J receipts=J::array();
        for(const auto& datagram:channel[t]){
            auto response=apply_replica(client,datagram);
            ++delivered;
            receipts.push_back({{"sent_tick",datagram.at("tick")},{"status",response.value("reason","applied")}});
            if(response.contains("ignored")){++reordered;continue;}
            if(response.contains("resync")){
                if(!waiting) ++reset;
                waiting=true;
                ack=response;
                continue;
            }
            if(waiting&&datagram.contains("snapshot")) waiting=false;
            ack=response;
            const auto& p=client.at("view").at("players").at("p1");
            auto target=p.at("position_m").get<Point>();
            if(p.contains("velocity_mps")){
                auto v=p.at("velocity_mps").get<Point>();
                for(size_t k=0;k<3;++k) target[k]+=v[k]*(t-client.at("tick").get<int>())/60.;
            }
            error=std::max(error,correction_length(predicted,target));
            predicted=target;
        }
        channel.erase(t);
        size_t queued=0;
        for(auto& [when,batch]:channel) queued+=batch.size();
        peak=std::max(peak,queued);
        max_error=std::max(max_error,error);
        auto applied=sha256(client.at("view").dump());
        if(t>600&&client.at("tick")==t){
            if(packet.at("visible_digest")!=applied) ++bad;
            else if(!recovered) recovered=t;
        }
        samples.push_back({{"tick",t},{"actions",input},{"due_tick",due},{"receipts",receipts},{"events",events},
            {"server_digest",packet.at("visible_digest")},{"applied_tick",client.at("tick")},
            {"applied_digest",applied},{"correction_m",error},{"baseline_removed",t==300}});
    }
    auto metrics=peer.at("replication_stats");
    metrics.update({{"lost",dropped},{"received",delivered},{"reordered",reordered},{"up_bytes",up},
        {"queue_peak",peak},{"max_correction_m",max_error},{"resync_requests",reset},{"converged_tick",recovered},
        {"same_tick_mismatches",bad},{"events",event_ids.size()},{"duplicate_events",duplicates}});
    return {{"metrics",metrics},{"passed",dropped==60&&delivered==660&&reordered>0&&reset>0&&!waiting&&
        recovered>600&&recovered<=720&&bad==0&&client.at("tick")==720&&duplicates==0&&
        !event_ids.empty()&&w.at("key_owner")=="p1"}};
}

#ifdef B3D_HAS_PHYSICS
J platform_world(Tick seed){
    // 濱海碼頭局部座標。箱子位於跳躍軌跡的下降段。
    J bodies=J::array({
        {{"entity_id","p1"},{"controller","character"},{"position_m",{0.,0.,1.15}}},
        {{"entity_id","platform"},{"mode","kinematic"},{"position_m",{0.,0.,.125}},
         {"velocity_mps",{.5,0.,0.}},{"shape",{{"half_m",{1.,1.,.125}}}}},
        {{"entity_id","crate"},{"mode","dynamic"},{"position_m",{4.8,0.,.75}},
         {"shape",{{"half_m",{.5,.5,.75}}}},{"mass_kg",8.}},
        {{"entity_id","floor"},{"position_m",{0.,0.,-.5}},{"shape",{{"half_m",{30.,10.,.5}}}}},
        {{"entity_id","target"},{"generation",1},{"alive",true},{"position_m",{4.,6.,1.}}},
        {{"entity_id","door"},{"geometry_version",1},{"position_m",{4.,3.,4.}},
         {"shape",{{"half_m",{3.,.15,1.}}}}}
    });
    return physics::configure({{"bodies",bodies},{"seed",seed}});
}

// 門在固定步進邊界切換；權威、對照與預測副本共享相同輸入時間表。
void platform_step(J& world,const J& input){
    if(world.at("tick")==84){
        auto& door=world.at("bodies").at(5);
        door["position_m"]={4.,3.,1.};
        door["geometry_version"]=2;
    }
    physics::step(world,input);
}

J historical_shot(const std::map<int,J>& history,int now,int confirmed,int one_way,int max_age){
    const int selected=std::min(confirmed,now-one_way);
    J out={{"query_tick",selected},{"confirmed_tick",confirmed},{"one_way_ticks",one_way},
           {"now",now},{"max_age",max_age},{"hit",false},{"reason","expired"}};
    if(selected<now-max_age||!history.contains(selected)) return out;
    auto& sample=history.at(selected);
    auto& actor=sample.at("bodies").at(0);
    auto origin=actor.at("position_m").get<physics::V>();
    auto target=sample.at("bodies").at(4).at("position_m").get<physics::V>();
    J ray={{"query_id","instant"},{"kind","ray"},{"mode","closest"},{"origin_m",origin},
           {"direction",target-origin},{"t_min_m",0.},{"t_max_m",12.}};
    auto result=physics::query(sample,{{"tick",selected},{"exclude",{"p1"}},{"queries",J::array({ray})}});
    const auto& record=result.at("results").at(0);
    out["query"]=record;
    out["geometry_version"]=sample.at("bodies").at(5).at("geometry_version");
    out["platform"]=sample.at("bodies").at(1).at("position_m");
    if(record.at("status")!="complete") out["reason"]=record.at("status");
    else if(record.at("hit")==false) out["reason"]="miss";
    else if(record.at("hits").at(0).at("entity_id")!="target") out["reason"]="occluded";
    else if(!history.contains(now)||history.at(now).at("bodies").at(4).at("generation")!=
            sample.at("bodies").at(4).at("generation")||!history.at(now).at("bodies").at(4).at("alive").get<bool>())
        out["reason"]="invalid_target";
    else {out["hit"]=true;out["reason"]="visible";}
    return out;
}

J prediction(J& log,const J* replay){
    J world=replay?replay->at("initial"):platform_world(log.at("seed"));
    log["initial"]=world;
    J control=world,local=world;
    std::map<int,J> history;
    std::deque<J> pending;
    int jumps=0,recalculated=0,disabled=0;
    double impulse=0.,reference=0.,max_error=0.;
    bool exact=true,on_platform=false;
    J& samples=log["samples"]=J::array();
    for(int t=1;t<=90;++t){
        J input=J::array({{{"entity_id","p1"},{"kind","character"},{"sequence",t},
                            {"move",{t>=6?1.:0.,0.}},{"jump",t==6}}});
        if(replay) input=replay->at("samples").at(t-1).at("input");
        platform_step(control,input);
        platform_step(world,input);
        auto& body=world.at("bodies").at(0);
        auto& c=body.at("control");
        auto& ref=control.at("bodies").at(0).at("control");
        jumps+=c.at("jumped").get<bool>();
        if(c.at("support_id")=="platform") on_platform=true;
        impulse+=physics::norm(c.at("external_impulse_ns").get<physics::V>());
        reference+=physics::norm(ref.at("external_impulse_ns").get<physics::V>());
        exact=exact&&control.at("bodies")==world.at("bodies");
        // 只在暫存世界重算未確認動作；動態接觸後立即停用預測並套用基準。
        pending.push_back(input);
        if(pending.size()>3) pending.pop_front();
        if(t==20) local["bodies"][0]["position_m"][1]=.4;
        double error=0.;
        if(disabled) local=world;
        else{
            platform_step(local,input);
            if(t>3){
                auto restored=history.at(t-3);
                for(auto& p:pending){
                    platform_step(restored,p);
                    ++recalculated;
                    if(restored.at("bodies").at(0).at("control").at("pushed_body_id")!=""){
                        disabled=t;
                        restored=world;
                        break;
                    }
                }
                error=correction_length(restored.at("bodies").at(0).at("position_m"),local.at("bodies").at(0).at("position_m"));
                local=std::move(restored);
            }
        }
        history[t]=world;
        if(history.size()>18) history.erase(history.begin());
        max_error=std::max(error,max_error);
        samples.push_back({{"tick",t},{"input",input},{"position_m",body.at("position_m")},
            {"velocity_mps",body.at("velocity_mps")},{"platform_id",c.at("support_id")},
            {"jumped",c.at("jumped")},{"correction_m",error},{"impulse_ns",impulse},
            {"door_geometry",world.at("bodies").at(5).at("geometry_version")},
            {"reference_ns",reference},{"crate",world.at("bodies").at(2).at("position_m")}});
    }
    J shots=J::array();
    for(int tick:{84,85,72}) shots.push_back(historical_shot(history,90,tick,3,15));
    log["queries"]=shots;
    J metrics={{"jumps",jumps},{"platform_departure",on_platform},{"impulse_ns",impulse},
        {"reference_ns",reference},{"max_correction_m",max_error},{"recalculated_ticks",recalculated},
        {"prediction_disabled_tick",disabled},{"disabled_reason",disabled?"dynamic_contact":""},
        {"authority_unchanged",exact},{"open",shots[0].at("reason")},{"closed",shots[1].at("reason")},
        {"expired",shots[2].at("reason")}};
    return {{"metrics",metrics},{"passed",on_platform&&jumps==1&&exact&&impulse>0&&reference==impulse&&
        max_error>=.39&&disabled>0&&shots[0].at("hit")==true&&shots[1].at("reason")=="occluded"&&
        shots[2].at("reason")=="expired"&&shots[2].at("hit")==false}};
}
#endif


J execute_scenario(J& log,const J* replay=nullptr){
    if(log.at("scenario")=="A03") return delivery(log,replay);
    if(log.at("scenario")!="A04") throw Error("INVALID_ARGUMENT","Expected scenario A03 or A04");
#ifdef B3D_HAS_PHYSICS
    return prediction(log,replay);
#else
    throw Error("CAPABILITY_UNAVAILABLE","Scenario A04 requires physics");
#endif
}
J divergence(const J& expected,const J& actual){
    for(auto key:{"initial","samples","queries"}){
        if(!expected.contains(key)&&!actual.contains(key)) continue;
        const auto& a=expected.at(key);
        const auto& b=actual.at(key);
        if(a==b) continue;
        size_t i=0;
        bool rows=a.is_array()&&b.is_array();
        if(rows) while(i<a.size()&&i<b.size()&&a.at(i)==b.at(i)) ++i;
        const J& old=rows&&i<a.size()?a.at(i):a;
        const J& now=rows&&i<b.size()?b.at(i):b;
        auto diff=J::diff(old,now);
        auto path=diff.front().at("path").get<std::string>();
        J::json_pointer pointer(path);
        return {{"instance_id",expected.at("instance_id")},{"tick",old.value("tick",old.value("query_tick",0))},
                {"field",std::string(key)+path},{"expected",old.contains(pointer)?old.at(pointer):J()},
                {"actual",now.contains(pointer)?now.at(pointer):J()}};
    }
    return nullptr;
}

Path recording(const Path& root,const std::string& id){
    if(id.size()!=36||id.find_first_not_of("0123456789abcdef-")!=std::string::npos)
        throw Error("INVALID_ARGUMENT","Invalid network recording identifier");
    return root/"network"/"recordings"/(id+".json");
}
} // namespace

J network_test(const Path& root,const J& parameters){
    auto scenario=parameters.at("scenario").get<std::string>();
    if(scenario.starts_with("M15-")) scenario.erase(0,4);
    const auto id=uuid();
    J log={{"format","network.2"},{"instance_id",parameters.at("instance_id")},{"world_id","island"},
           {"scenario",scenario},{"seed",parameters.value("seed",1ULL)},{"tick_rate",60},
           {"profile",parameters.value("profile",J("island"))},{"authority_epoch",id}};
    const auto start=std::clock();
    J report=execute_scenario(log);
    J replay={{"scenario",scenario},{"seed",log.at("seed")},{"instance_id",log.at("instance_id")}};
    auto repeated=execute_scenario(replay,&log);
    report["first_divergence"]=divergence(log,replay);
    report["passed"]=report.at("passed")==true&&repeated.at("passed")==true&&report.at("first_divergence").is_null();
    report["artifact_id"]=id;
    report["scenario"]=scenario;
    report["elapsed_clock_ms"]=1000.*double(std::clock()-start)/CLOCKS_PER_SEC;
    log["report"]=report;
    atomic_write(recording(root,id),log.dump());
    return report;
}

J network_replay(const Path& root,const J& parameters){
    auto id=parameters.at("artifact_id").get<std::string>();
    auto path=recording(root,id);
    if(!std::filesystem::exists(path)) throw Error("NOT_FOUND","Network recording is missing");
    J log=J::parse(read_file(path));
    if(log.at("format")!="network.2"||log.at("instance_id")!=parameters.at("instance_id"))
        throw Error("REVISION_CONFLICT","Recording version or instance mismatch");
    J replay={{"scenario",log.at("scenario")},{"seed",log.at("seed")},{"instance_id",log.at("instance_id")}};
    J report=execute_scenario(replay,&log);
    report["first_divergence"]=divergence(log,replay);
    report["passed"]=report.at("passed")==true&&report.at("first_divergence").is_null();
    report["artifact_id"]=id;
    report["scenario"]=log.at("scenario");
    report["external_writes"]=0;
    return report;
}
} // namespace b3d::network

