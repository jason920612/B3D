#include "module.hpp"
#include "live.hpp"
#include "transport.hpp"
#include "simulation.hpp"
#include "replication.hpp"
#include "bench.hpp"
#include "player_link.hpp"

#include <algorithm>
#include <chrono>
#include <set>

namespace b3d::network {
namespace {
using namespace std::string_literals;
void require(bool ok, const char* field, const char* code="INVALID_ARGUMENT") {
    if (!ok) throw Error(code,field);
}
void permitted(bool ok) { require(ok,"Insufficient authority","PERMISSION_DENIED"); }
Tick integer(const J& object,const char* field,Tick fallback=0) {
    if (!object.contains(field)) return fallback;
    const auto& v=object.at(field);
    require(v.is_number_unsigned() || (v.is_number_integer() && v.get<std::int64_t>()>=0),field);
    return v.get<Tick>();
}
J lock_for(const J& world) {
    J config={{"world",world.at("world_id")},{"profile",world.at("profile")},{"seed",world.at("seed")},
              {"bodies",world.at("dynamic_bodies")},{"build",B3D_NET_BUILD},
              {"enable_npc",world.at("enable_npc")},{"dock_enabled",world.at("dock_enabled")}};
    return {{"network_version","1.0"},{"schema_digest",sha256("network.visible.1")},
            {"action_digest",sha256("move,look,jump,interact,ui,ability,drive,steer,brake:v1")},
            {"simulation_digest",sha256(config.dump())},{"physics_profile","island.si.v1"},{"tick_rate",60}};
}
J advertised(const J& w) {
    J config=J::object();
    for(auto k:{"world_id","profile","seed","dynamic_bodies","enable_npc","dock_enabled"})
        config[k]=w.at(k);
    return config;
}
J make_world(const std::string& id,const J& p) {
    const auto profile=p.value("profile","island"s);
    auto capacity=integer(p,"capacity",8), bodies=integer(p,"dynamic_bodies");
    require(capacity>0 && capacity<=64 && bodies<=64,"capacity or dynamic_bodies");
    J w={{"instance_id",id},{"world_id",p.value("world_id",profile)},{"profile",profile},
        {"tick",0},{"seed",integer(p,"seed",1)},{"key_owner",""},{"players",J::object()},
        {"accounts",J::object()},{"peers",J::object()},{"events",J::array()},{"reserved",J::object()},
        {"dormant",J::object()},
        {"capacity",capacity},{"dynamic_bodies",bodies},{"realtime",p.value("realtime",false)},
        {"paused",false},{"draining",false},{"active",true},
        {"enable_npc",p.value("enable_npc",true)},{"dock_enabled",p.value("dock_enabled",false)}};
    init_sim(w,p);
    w["handshake"]=lock_for(w);
    return w;
}
void advance_floor(J& account) {
    auto& records=account.at("records");
    Tick seq=integer(account,"closed");
    while (records.contains(std::to_string(seq+1)) && records.at(std::to_string(seq+1)).at("status")!="queued") {
        ++seq;
        if(seq>64) records.erase(std::to_string(seq-64));
    }
    account["closed"]=seq;
}
void settle(J& account,Tick tick,const std::string& reason) {
    auto& records=account.at("records");
    Tick end=integer(account,"high");
    for(Tick i=integer(account,"closed")+1;i<=end;++i) {
        auto& record=records[std::to_string(i)];
        if(record.is_null()||record.at("status")=="queued")
            record.update({{"input_seq",i},{"resolved_tick",tick},{"status","rejected"},{"reason",reason}});
    }
    advance_floor(account);
}
void detach(J& w,const std::string& player,const std::string& reason) {
    if(player.empty()) return;
    auto& account=w.at("accounts").at(player);
    w.at("peers").erase(account.value("connection_id",""s));
    account["connection_id"]="";
    account["disconnected_tick"]=w.at("tick");
    settle(account,integer(w,"tick"),reason);
}
J join(J& w,const J& p,const std::string& caller) {
    auto want=w.at("handshake");
    auto client=p.value("handshake",J::object());
    require(client.is_object(),"handshake");
    J diff=J::object();
    for(const auto& [k,v]:client.items())
        if(!want.contains(k)||v!=want.at(k)) diff[k]={{"expected",want.value(k,J(nullptr))},{"received",v}};
    if(!diff.empty()) throw Error(diff.contains("network_version")?"UNSUPPORTED_PROTOCOL":"REVISION_CONFLICT",
                                  "Incompatible simulation",{{"differences",diff}});
    auto role=p.at("role").get<std::string>();
    require(role=="player"||role=="spectator","role");
    auto player=role=="player"?p.value("player_id",caller):""s;
    require(role=="spectator"||(!player.empty()&&player.size()<=128),"player_id");
    if(!player.empty()&&w.contains("departed"))
        require(!w.at("departed").contains(player),"Player transferred away","REVISION_CONFLICT");
    if(w.contains("platform") && role=="player") require(player=="p1","Platform player must be p1");
    auto connection=uuid();
    Tick closed=0;
    if(!player.empty()) {
        auto& accounts=w.at("accounts");
        if(accounts.contains(player)) {
            permitted(accounts.at(player).at("caller")==caller && !w.at("players").at(player).value("frozen",false));
            detach(w,player,"reconnected");
        } else {
            require(accounts.size()+w.at("reserved").size()<integer(w,"capacity"),"Server full","RESOURCE_EXHAUSTED");
            add_player(w,player);
            auto& dormant=w.at("dormant");
            if(dormant.contains(player)) {
                auto& saved=dormant.at(player);
                permitted(saved.at("account").at("caller")==caller);
                accounts[player]=std::move(saved.at("account"));
                auto& actor=w.at("players").at(player);
                auto generation=actor.at("generation");
                actor=std::move(saved.at("actor"));
                actor["generation"]=generation;
                actor["driving"]=false;
                dormant.erase(player);
            } else {
                require(dormant.size()<256,"Offline player capacity","RESOURCE_EXHAUSTED");
                accounts[player]={{"caller",caller},{"closed",0},{"high",0},{"records",J::object()}};
            }
        }
        accounts.at(player)["connection_id"]=connection;
        closed=integer(accounts.at(player),"closed");
    }
    require(w.at("peers").size()<128,"Peer capacity","RESOURCE_EXHAUSTED");
    auto& peer=w.at("peers")[connection];
    peer={{"player",player},{"caller",caller},{"ready",false},{"role",role},
          {"replica",{{"role",role},{"player_id",player},{"authority_epoch",w.value("epoch",""s)}}}};
    J packet=replicate(peer.at("replica"),visible(w,player),{{"resync",true}});
    peer["sent"]=packet.at("baseline_id");
    return {{"role",role},{"player_id",player},{"connection_id",connection},{"closed_seq",closed},
            {"handshake",want},{"baseline_tick",w.at("tick")},{"packet",packet}};
}
J& peer_for(J& w,const J& p,const std::string& caller) {
    auto connection=p.at("connection_id").get<std::string>();
    auto& peers=w.at("peers");
    permitted(peers.contains(connection) && peers.at(connection).at("caller")==caller);
    return peers.at(connection);
}
J submit(J& w,const J& p,J& peer) {
    static const std::set<std::string> accepted={"caller","endpoint","authority_epoch","connection_id",
        "player_id","input_seq","target_tick","actions","schema_version"};
    for(auto& [field,v]:p.items()) require(accepted.contains(field),"Unexpected input field");
    require(integer(p,"schema_version",1)==1,"schema_version","UNSUPPORTED_PROTOCOL");
    auto player=peer.at("player").get<std::string>();
    permitted(peer.at("ready")==true && !player.empty() && p.at("player_id")==player &&
              !w.at("players").at(player).value("frozen",false));
    auto& account=w.at("accounts").at(player);
    Tick seq=integer(p,"input_seq"), target=integer(p,"target_tick"), tick=integer(w,"tick"), floor=integer(account,"closed");
    require(seq>0 && target>0,"input_seq or target_tick");
    auto& records=account.at("records");
    auto id=std::to_string(seq);
    J content={{"target_tick",target},{"actions",p.at("actions")}};
    if(records.contains(id)) {
        const auto& old=records.at(id);
        require(old.value("input",J(nullptr))==content,"Input sequence reused","IDEMPOTENCY_CONFLICT");
        return old;
    }
    require(seq>floor&&seq-floor<=64,"Input sequence outside window","REVISION_CONFLICT");
    validate_actions(p.at("actions"));
    if(w.contains("platform")) for(auto& action:p.at("actions"))
        require(action.at("action")=="move"||action.at("action")=="jump","Unsupported platform action");
    std::string reason;
    if(target<=tick) reason="expired";
    else if(target-tick>120) reason="too_early";
    else for(const auto& r:records)
        if(r.at("status")=="queued" && r.at("input").at("target_tick")==target) reason="rate_limited";
    J r={{"input_seq",seq},{"received_tick",tick},{"input",content},{"status","queued"}};
    if(!reason.empty()) r.update({{"status","rejected"},{"resolved_tick",tick},{"reason",reason}});
    records[id]=r;
    account["high"]=std::max(integer(account,"high"),seq);
    advance_floor(account);
    return r;
}
void step(J& w,bool bodies=true) {
    Tick tick=integer(w,"tick")+1;
    w["tick"]=tick;
    J actions=J::object();
    for(auto& [player,a]:w.at("accounts").items()) {
        auto& records=a.at("records");
        auto high=integer(a,"high");
        // Receipts at or below the closed sequence cannot be pending.
        // Walk the bounded open window once, including missing sequences.
        for(Tick i=integer(a,"closed")+1;i<=high;++i) {
            const auto key=std::to_string(i);
            auto found=records.find(key);
            if(found==records.end()) {
                if(i<high&&records.at(std::to_string(high)).at("received_tick").get<Tick>()+120<=tick)
                    records[key]={{"status","missing"},{"input_seq",i},{"resolved_tick",tick},{"reason","gap_expired"}};
                continue;
            }
            auto& record=*found;
            if(record.at("status")!="queued"||record.at("input").at("target_tick")!=tick) continue;
            actions[player]=record.at("input").at("actions");
            record["status"]="applied";
            record["resolved_tick"]=tick;
        }
        if(!actions.contains(player)) a["last_neutral_tick"]=tick;
        advance_floor(a);
    }
    // Retire only the live replica after five seconds. Keep inventory and input receipts.
    auto& accounts=w.at("accounts");
    for(auto it=accounts.begin();it!=accounts.end();) {
        const auto player=it.key();
        auto& actor=w.at("players").at(player);
        if(it->at("connection_id")=="" && !actor.value("frozen",false) &&
           tick>=integer(*it,"disconnected_tick")+300) {
            w.at("dormant")[player]={{"account",*it},{"actor",actor}};
            auto owner=w.at("key_owner");
            remove_player(w,player);
            w["key_owner"]=owner;
            it=accounts.erase(it);
        } else ++it;
    }
    J events=step_sim(w,actions,bodies);
    for(auto& event:events) {
        auto& log=w.at("events");
        if(std::none_of(log.begin(),log.end(),[&](auto& x){return x.at("event_id")==event.at("event_id");})) {
            auto player=event.value("player_id",""s);
            if(actions.contains(player)) {
                auto& records=w.at("accounts").at(player).at("records");
                for(auto& record:records)
                    if(record.at("status")=="applied" && record.at("resolved_tick")==tick)
                        record["event_ids"].push_back(event.at("event_id"));
            }
            if(event.value("target",""s)=="lighthouse_key" && event.at("result")=="success")
                w["key_transaction"]=event;
            log.push_back(std::move(event));
        }
        if(log.size()>256) log.erase(log.begin());
    }
}
J inspect(J& w,const J& p,const std::string& caller,bool admin) {
    J out={{"handshake",w.at("handshake")},{"paused",w.at("paused")},{"realtime",w.at("realtime")}};
    std::string player;
    if(p.contains("connection_id")) {
        auto& peer=peer_for(w,p,caller);
        player=peer.at("player").get<std::string>();
        if(p.contains("ack_baseline")) {
            require(p.at("ack_baseline")==peer.at("sent"),"Unrecognized baseline","REVISION_CONFLICT");
            peer["ready"]=true;
        }
        out["ready"]=peer.at("ready");
        J packet=bench::poll(peer,w,p);
        peer["sent"]=packet.at("baseline_id");
        out["packet"]=std::move(packet);
        out["replication_stats"]=peer.at("replica").at("replication_stats");
        if(!player.empty()) {
            auto& a=w.at("accounts").at(player);
            out["closed_seq"]=a.at("closed");
            out["verdicts"]=a.at("records");
            out["last_neutral_tick"]=integer(a,"last_neutral_tick");
        }
    } else {
        permitted(admin);
        out["state"]=visible(w,"");
        out["active_players"]=w.at("players").size();
        out["connections"]=w.at("peers").size();
        if(w.contains("key_transaction")) out["key_transaction"]=w.at("key_transaction");
        out["tick_priority"]=timing_policy::report();
        if(w.at("profile")=="benchmark") out["load"]=bench::status(w);
    }
    if(p.contains("connection_id")) out["streaming"]=live::streaming(p.at("connection_id"));
    if(p.contains("shot_tick")) {
        permitted(!player.empty()&&p.contains("authority_epoch")&&out.at("ready")==true);
        out["shot"]=live::shot(w,p.at("connection_id"),integer(p,"shot_tick"));
    }
    auto after=integer(p,"after_tick");
    out["events"]=J::array();
    for(auto& event:w.at("events")) {
        if(integer(event,"tick")<=after) continue;
        if(!p.contains("connection_id")||(!player.empty()&&event.value("player_id",""s)==player)||
           (event.at("type")=="interaction.resolved"&&event.value("target",""s)=="lighthouse_key"))
            out.at("events").push_back(event);
    }
    return out;
}
J transfer(J& db,J& source,const J& p,const std::string& key) {
    require(!key.empty(),"idempotency_key");
    auto player=p.at("player_id").get<std::string>();
    auto dest=p.at("destination_instance_id").get<std::string>();
    auto phase=p.value("phase","commit"s);
    require(phase=="prepare"||phase=="commit"||phase=="abort","phase");
    auto& index=db.at("transfers");
    auto id=sha256(key);
    if(index.contains(id)) {
        auto& old=index.at(id);
        require(old.at("source")==source.at("instance_id")&&old.at("destination")==dest&&old.at("player_id")==player,
                "Transfer key reused","IDEMPOTENCY_CONFLICT");
        if(old.at("status")!="prepared"||phase=="prepare") return old;
    }
    auto& worlds=db.at("worlds");
    require(source.at("instance_id")!=dest&&worlds.contains(dest)&&worlds.at(dest).at("active")==true,
            "Destination unavailable","CAPABILITY_UNAVAILABLE");
    auto& target=worlds.at(dest);
    require(!source.contains("platform")&&!target.contains("platform"),"Platform handoff unsupported","CAPABILITY_UNAVAILABLE");
    require(!target.at("draining").get<bool>(),"Destination draining","WAIT_TIMEOUT");
    require(source.at("players").contains(player),"Player not found","NOT_FOUND");
    auto& actor=source.at("players").at(player);
    if(!index.contains(id)) {
        require(phase!="abort","Transfer not prepared","NOT_FOUND");
        require(!actor.contains("active_from_tick"),"Destination not activated","WAIT_TIMEOUT");
        require(!actor.value("frozen",false)&&!target.at("players").contains(player)&&!target.at("dormant").contains(player)&&
                !target.at("reserved").contains(player),"Conflicting player","REVISION_CONFLICT");
        require(target.at("accounts").size()+target.at("reserved").size()<integer(target,"capacity"),
                "Destination capacity","RESOURCE_EXHAUSTED");
        bool key_item=source.at("key_owner")==player;
        if(target.contains("departed")&&target.at("departed").contains(player))
            permitted(target.at("departed").at(player)==source.at("accounts").at(player).at("caller"));
        if(key_item) {
            require(target.at("key_owner")==""&&!target.contains("key_reservation"),"Key conflict","REVISION_CONFLICT");
            target["key_reservation"]=id;
        }
        auto spawn=arrival(target,index,id,nullptr);
        J progress=J::object();
        for(auto field:{"stage","fuses","rewards","returned","reward_key","landmarks"})
            if(actor.contains(field)) progress[field]=actor.at(field);
        // Never carry a pending interaction, seat, platform or input prediction.
        if(progress.at("stage")=="repairing") progress["stage"]="equipped";
        actor["frozen"]=true;
        detach(source,player,"transfer");
        target.at("reserved")[player]=id;
        index[id]={{"source",source.at("instance_id")},{"destination",dest},{"player_id",player},
                   {"status","prepared"},{"transfer_id",id},{"source_tick",source.at("tick")},
                   {"destination_tick",target.at("tick")},{"key",key_item},{"progress",progress},
                   {"source_generation",actor.at("generation")},{"closed_seq",source.at("accounts").at(player).at("closed")},
                   {"prepared_epoch",source.at("epoch")}};
        if(!spawn.is_null()) index.at(id)["spawn"]=std::move(spawn);
        if(key_item && source.contains("key_transaction"))
            index.at(id)["key_event_id"]=source.at("key_transaction").at("event_id");
        if(actor.at("fuses")!=0)
            index.at(id)["fuse_id"]=actor.value("imported_fuse",source.at("instance_id").get<std::string>()+"/warehouse/fuse");
    }
    auto& record=index.at(id);
    if(phase=="prepare") return record;
    require(target.at("reserved").contains(player)&&target.at("reserved").at(player)==id&&
            actor.value("frozen",false)&&actor.at("generation")==record.at("source_generation"),
            "Reservation changed","REVISION_CONFLICT");
    if(record.at("key")==true) {
        require(target.value("key_reservation","")==id&&source.at("key_owner")==player,
                "Key reservation changed","REVISION_CONFLICT");
        target.erase("key_reservation");
    }
    target.at("reserved").erase(player);
    if(phase=="abort") {
        actor["frozen"]=false;
        source.at("accounts").at(player)["disconnected_tick"]=source.at("tick");
        record["status"]="aborted";
        return record;
    }
    if(record.contains("spawn")) arrival(target,index,id,record.at("spawn"));
    if(record.at("key")==true) {
        require(target.at("key_owner")=="","Key conflict","REVISION_CONFLICT");
        source["key_owner"]="";
        source["key_removed"]=true;
        target["key_owner"]=player;
        if(source.contains("key_transaction")) target["key_transaction"]=source.at("key_transaction");
        target["key_removed"]=false;
    }
    add_player(target,player);
    auto& next=target.at("players").at(player);
    next.update(record.at("progress"));
    if(record.contains("fuse_id")) {
        next["imported_fuse"]=record.at("fuse_id");
        if(source.at("shared").value("fuse_owner","")==player) source["shared"]["fuse_owner"]="";
    }
    if(record.contains("spawn")) {
        const auto& spawn=record.at("spawn");
        next["position_m"]=spawn.at("position_m");
        next["partition"]=spawn.at("partition");
        next["partition_id"]=spawn.at("cell_id");
        if(next.contains("checkpoint")) next["checkpoint"]=spawn.at("position_m");
    }
    next["active_from_tick"]=integer(target,"tick")+1;
    source["departed"][player]=source.at("accounts").at(player).at("caller");
    if(target.contains("departed")) target.at("departed").erase(player);
    target.at("accounts")[player]=source.at("accounts").at(player);
    target.at("accounts").at(player)["disconnected_tick"]=target.at("tick");
    source.at("accounts").erase(player);
    remove_player(source,player);
    record.update({{"status","committed"},{"source_tick",source.at("tick")},
                   {"destination_tick",target.at("tick")},{"activation_tick",integer(target,"tick")+1},
                   {"destination_generation",next.at("generation")},{"committed_epoch",source.at("epoch")},
                   {"mapping",{{"old",source.at("instance_id").get<std::string>()+"/"+player},{"new",dest+"/"+player}}}});
    for(auto* world:{&source,&target})
        world->at("events").push_back({{"event_id",id},{"player_id",player},{"tick",world->at("tick")},
                                      {"type","transfer.committed"},{"result","success"}});
    return record;
}
J command(J& db,const J& q,const std::string& instance,bool admin) {
    const auto& p=q.at("parameters");
    const auto op=q.at("operation").get<std::string>();
    const auto caller=p.value("caller","owner"s);
    auto& worlds=db.at("worlds");
    if(op=="game.net.start") {
        permitted(admin);
        if(!worlds.contains(instance)) {
            require(worlds.size()<32,"Instance limit","RESOURCE_EXHAUSTED");
            worlds[instance]=make_world(instance,p);
        } else {
            auto& w=worlds.at(instance);
            require(!w.at("active").get<bool>(),"Authority already running","REVISION_CONFLICT");
            require(lock_for(w)==w.at("handshake"),"Checkpoint build changed","REVISION_CONFLICT");
            for(auto field:{"world_id","seed","profile","capacity","dynamic_bodies","enable_npc","dock_enabled"})
                require(!p.contains(field)||p.at(field)==w.at(field),field,"REVISION_CONFLICT");
            w["active"]=true;
            w["draining"]=false;
            w["realtime"]=p.value("realtime",w.at("realtime").get<bool>());
        }
        return {{"ready",true},{"handshake",worlds.at(instance).at("handshake")}};
    }
    require(worlds.contains(instance)&&worlds.at(instance).at("active")==true,"No authority","NOT_FOUND");
    auto& w=worlds.at(instance);
    if(op=="game.net.invite") {
        permitted(admin);
        require(w.at("draining")==false,"Draining","WAIT_TIMEOUT");
        require(w.at("profile")!="benchmark","Unsupported player profile");
        return {{"handshake",w.at("handshake")},{"build",B3D_NET_BUILD}};
    }
    if(op=="game.net.hello") return {{"profile",advertised(w)}};
    if(op=="game.net.stream") {
        auto& peer=peer_for(w,p,caller);
        permitted(peer.at("ready")==true && p.contains("authority_epoch") && p.contains("caller"));
        require(w.at("profile")!="benchmark","Use watch for benchmark worlds");
        require(integer(p,"ticks")>0&&integer(p,"ticks")<=3600,"ticks");
        auto mode=p.value("delivery","direct"s);
        require(mode=="direct"||(mode=="loss"&&integer(p,"ticks")>=720),"delivery");
        require(integer(p,"bias_tick")<=integer(p,"ticks"),"bias_tick");
        return {{"subscribed",true},{"role",peer.at("role")},{"player_id",peer.at("player")},
                {"connection_id",p.at("connection_id")}};
    }
    if(op=="game.net.watch"||op=="game.net.benchmark") {
        auto& peer=peer_for(w,p,caller);
        permitted(w.at("profile")=="benchmark" && peer.at("ready")==true &&
                  peer.at("player")==p.at("player_id") && peer.at("role")=="player");
        auto ticks=integer(p,"ticks");
        require(ticks>0 && ticks<=27000 && ticks%3==0,"ticks");
        require(w.at("tick")==0,"Run already started","REVISION_CONFLICT");
        if(op=="game.net.benchmark") {
            const auto& player=peer.at("player").get_ref<const std::string&>();
            permitted(player.size()==2 && player[0]=='p' && player[1]>='0' && player[1]<='7');
        }
        return {{"subscribed",true},{"player_id",peer.at("player")}};
    }
    if(op=="game.net.inspect") {
        J item=inspect(w,p,caller,admin);
        if(p.contains("transfer_id")) {
            permitted(admin);
            auto id=p.at("transfer_id").get<std::string>();
            require(db.at("transfers").contains(id),"Transfer not found","NOT_FOUND");
            item["transfer"]=db.at("transfers").at(id);
        }
        if(p.contains("fields")) {
            const auto& fields=p.at("fields");
            require(fields.is_array(),"fields");
            J selected=J::object();
            for(auto& field:fields) {
                auto name=field.get<std::string>();
                if(item.contains(name)) selected[name]=item.at(name);
            }
            return selected;
        }
        return item;
    }
    if(op=="game.net.leave") {
        auto player=peer_for(w,p,caller).at("player").get<std::string>();
        detach(w,player,"disconnected");
        w.at("peers").erase(p.at("connection_id").get<std::string>());
        return {{"closed_seq",player.empty()?0:integer(w.at("accounts").at(player),"closed")}};
    }
    if(op=="game.net.stop") {
        permitted(admin);
        require(w.at("reserved").empty(),"Destination has pending transfers","WAIT_TIMEOUT");
        for(auto& player:w.at("players")) require(!player.value("frozen",false),"Transfer pending","WAIT_TIMEOUT");
        w["draining"]=true;
        Tick drain=std::min<Tick>(120,integer(p,"drain_ticks",120));
        auto pending=[&]() {
            for(auto& account:w.at("accounts")) for(auto& r:account.at("records"))
                if(r.at("status")=="queued") return true;
            return false;
        };
        while(pending() && drain>0) { step(w); --drain; }
        if(pending()) return {{"draining",true},{"error",{{"code","WAIT_TIMEOUT"},{"message","Inputs pending"}}}};
        for(auto& [player,a]:w.at("accounts").items()) detach(w,player,"shutdown");
        w["peers"]=J::object();
        w["active"]=false;
        return {{"draining",false},{"checkpoint",sha256(w.dump())}};
    }
    require(w.at("draining")==false,"Draining","WAIT_TIMEOUT");
    if(op=="game.net.join") {
        const bool watch=p.value("watch_grant",false),benchmark=p.value("benchmark_grant",false);
        require(!(watch&&benchmark),"Conflicting subscription grants");
        if(benchmark) {
            auto player=p.value("player_id",caller);
            permitted(w.at("tick")==0 && player.size()==2 && player[0]=='p' && player[1]>='0' && player[1]<='7');
        }
        if(watch||benchmark)
            permitted(w.at("profile")=="benchmark"&&caller!="owner"&&p.at("role")=="player");
        auto client=p.value("handshake",J::object());
        if(p.contains("_locks")&&p.at("_locks").contains(instance)) {
            client=p.at("_locks").at(instance);
            client.update(p.value("handshake",J::object()));
        }
        for(auto& [field,v]:w.at("handshake").items())
            require(client.contains(field),"Missing handshake field","UNSUPPORTED_PROTOCOL");
        if(p.at("role")=="player") require(!w.at("reserved").contains(p.value("player_id",caller)),
                                            "Player reserved","REVISION_CONFLICT");
        J checked=p;
        checked["handshake"]=client;
        return join(w,checked,caller);
    }
    if(op=="game.input.submit") return submit(w,p,peer_for(w,p,caller));
    permitted(admin);
    if(op=="game.net.step") {
        if(p.contains("paused")) w["paused"]=p.at("paused").get<bool>();
        Tick count=integer(p,"ticks",p.contains("paused")?0:1);
        require(count<=3600,"ticks");
        if(w.at("paused")==false) for(Tick i=0;i<count;++i) {step(w);live::capture(w);}
        return {{"paused",w.at("paused")},{"visible_digest",sha256(visible(w,"").dump())}};
    }
    if(op=="game.net.transfer")
        return transfer(db,w,p,q.value("options",J::object()).value("idempotency_key",""s));
    throw Error("INVALID_ARGUMENT","Unsupported network operation");
}
J restore(const Path& path) {
    if(!std::filesystem::exists(path)) return {{"worlds",J::object()},{"transfers",J::object()}};
    J snapshot=J::parse(read_file(path));
    auto db=std::move(snapshot.at("state"));
    require(snapshot.at("digest")==sha256(db.dump()),"Unverified checkpoint","REVISION_CONFLICT");
    for(auto& w:db.at("worlds")) {
        w["active"]=false;
        for(auto& [player,a]:w.at("accounts").items()) detach(w,player,"authority_lost");
        w["peers"]=J::object();
    }
    return db;
}
// Baselines are invalidated on restart. Keep the live connection caches out
// of transactional copies and restore the originals even on allocation failure.
J candidate_db(J& db) {
    std::vector<J*> caches;
    for(auto& world:db.at("worlds")) for(auto& peer:world.at("peers"))
        caches.push_back(&peer.at("replica"));
    std::vector<J> saved(caches.size());
    auto exchange=[&] {
        for(size_t i=0;i<caches.size();++i) saved[i].swap(*caches[i]);
    };
    exchange();
    try {
        J next=db;
        exchange();
        return next;
    } catch(...) {
        exchange();
        throw;
    }
}
void commit_db(const Path& path,J& db,J&& next) {
    std::vector<std::pair<J*,J*>> surviving;
    for(auto& [id,world]:next.at("worlds").items())
        for(auto& [connection,peer]:world.at("peers").items())
            if(peer.at("replica").is_null())
                surviving.emplace_back(&peer.at("replica"),&db.at("worlds").at(id).at("peers").at(connection).at("replica"));
    const auto payload=next.dump();
    atomic_write(path,"{\"digest\":\""+sha256(payload)+"\",\"state\":"+payload+"}");
    for(auto [dest,src]:surviving) dest->swap(*src);
    db=std::move(next);
    live::commit(db);
}
} // anonymous namespace

J serve(const Path& root,const J& request,const std::string& epoch,bool admin) {
    // The transport owns one serial event loop. Only publish after durable replacement.
    const Path path=root/"network"/"checkpoint.json";
    static J db=restore(path);
    if(request.at("operation")=="game.net.pulse") {
        permitted(admin);
        if(bench::pulse(db,request,step)) return J::object();
        live::begin();
        J next;
        for(auto& [id,w]:db.at("worlds").items()) {
            if(w.at("active")==true&&w.at("realtime")==true&&w.at("paused")==false) {
                if(next.is_null()) next=candidate_db(db);
                step(next.at("worlds").at(id));
                live::capture(next.at("worlds").at(id));
            }
        }
        if(!next.is_null()) commit_db(path,db,std::move(next));
        return J::object();
    }
    auto& p=request.at("parameters");
    if(p.contains("authority_epoch"))
        require(p.at("authority_epoch")==epoch,"Stale authority epoch","REVISION_CONFLICT");
    J items=J::array();
    for(auto& value:request.at("targets")) {
        auto id=value.get<std::string>();
        try {
            // An inspection changes the requesting peer's ephemeral baseline only.
            // Avoid cloning every world's history and all other peers' snapshots.
            const bool inspecting=request.at("operation")=="game.net.inspect" ||
                                  request.at("operation")=="game.net.invite" ||
                                  request.at("operation")=="game.net.stream" ||
                                  request.at("operation")=="game.net.watch" ||
                                  request.at("operation")=="game.net.benchmark" ||
                                  request.at("operation")=="game.net.hello";
            live::begin();
            J candidate;
            if(!inspecting) candidate=candidate_db(db);
            auto& next=inspecting?db:candidate;
            auto item=command(next,request,id,admin);
            auto& world=next.at("worlds").at(id);
            world["epoch"]=epoch;
            item.update({{"instance_id",id},{"world_id",world.at("world_id")},{"tick",world.at("tick")},{"authority_epoch",epoch}});
            if(!inspecting) commit_db(path,db,std::move(next));
            items.push_back(std::move(item));
        } catch(const Error& e) {
            if(request.at("targets").size()==1) throw;
            items.push_back({{"instance_id",id},{"error",{{"code",e.code},{"message",e.what()},{"details",e.details}}}});
        }
    }
    bool active=false;
    for(auto& world:db.at("worlds")) active|=world.at("active")==true;
    return {{"items",items},{"shutdown",!active}};
}
bool handles(std::string_view operation) { return operation.starts_with("game.net."); }
J operation(const Path& root,const J& request) {
    require(request.contains("targets")&&!request.at("targets").empty(),"Specify instances","EMPTY_TARGET");
    const auto& op=request.at("operation");
    if(op=="game.net.test"||op=="game.net.replay") {
        J results=J::array();
        for(const auto& instance:request.at("targets")) {
            J p=request.at("parameters");
            p["instance_id"]=instance;
            J result=op=="game.net.test"?network_test(root,p):network_replay(root,p);
            result["instance_id"]=instance;
            results.push_back(std::move(result));
        }
        return {{"items",results}};
    }
    require(op!="game.net.pulse"&&op!="game.net.hello","Internal operation");
    auto begin=std::chrono::steady_clock::now();
    auto q=request;
    if(op=="game.net.join" && player::delegated(q)) {
        auto& p=q.at("parameters");
        auto grant=player::load(root,p.at("grant_id"));
        require(grant.at("build")==B3D_NET_BUILD,"Player build mismatch","REVISION_CONFLICT");
        auto contract=grant.at("handshake");
        contract.update(p.value("handshake",J::object()));
        p["handshake"]=std::move(contract);
    } else if(op=="game.net.join") {
        q["operation"]="game.net.hello";
        auto answer=transport(root,q);
        q["operation"]=op;
        q["parameters"]["authority_epoch"]=answer.at("authority_epoch");
        q["parameters"]["_locks"]=J::object();
        for(auto& hello:answer.at("items")) if(!hello.contains("error"))
            q.at("parameters").at("_locks")[hello.at("instance_id").get<std::string>()]=lock_for(hello.at("profile"));
    }
    auto result=transport(root,q);
    auto elapsed=std::chrono::duration<double,std::milli>(std::chrono::steady_clock::now()-begin).count();
    result["round_trip_ms"]=elapsed;
    result["input_lead_ticks"]=std::clamp<int>(1+int(elapsed*0.03),1,120);
    std::size_t errors=0;
    for(auto& item:result.at("items")) {
        if(item.contains("error")) { ++errors; continue; }
        if(op=="game.net.join"&&request.at("parameters").value("auto_ack",true)) {
            J client=J::object();
            auto ack=apply_replica(client,item.at("packet"));
            require(ack.contains("ack_baseline"),"Baseline verification failed","REVISION_CONFLICT");
            J confirmation=request;
            confirmation["targets"]=J::array({item.at("instance_id")});
            confirmation["operation"]="game.net.inspect";
            if(player::delegated(confirmation))
                for(auto name:{"role","handshake","auto_ack"}) confirmation["parameters"].erase(name);
            confirmation["parameters"].update({{"connection_id",item.at("connection_id")},{"ack_baseline",ack.at("ack_baseline")},
                                   {"authority_epoch",item.at("authority_epoch")}});
            item["ready"]=transport(root,confirmation).at("items").at(0).at("ready");
        }
    }
    if(errors) {
        auto code=errors==result.at("items").size()?result.at("items").front().at("error").at("code").get<std::string>():"PARTIAL";
        throw Error(code,"Instance operation failed",result);
    }
    return result;
}
J contest(const std::string& instance_id,Tick seed) {
    auto w=make_world(instance_id,{{"seed",seed}});
    for(std::string player:{"alice","bob"}) {
        J p={{"role","player"},{"player_id",player},{"input_seq",1},{"target_tick",1},
             {"actions",J::array({{{"action","interact"},{"value",true}}})}};
        auto reply=join(w,p,player);
        p.erase("role");
        p["connection_id"]=reply.at("connection_id");
        auto& peer=peer_for(w,p,player);
        J client=J::object();
        auto ack=apply_replica(client,reply.at("packet"));
        peer["ready"]=ack.contains("ack_baseline");
        submit(w,p,peer);
        submit(w,p,peer);
    }
    step(w);
    auto winner=w.at("key_owner").get<std::string>();
    require(!winner.empty(),"No winner","EXECUTION_FAILED");
    detach(w,winner,"disconnected");
    auto rejoin=join(w,{{"role","player"},{"player_id",winner}},winner);
    J verdicts=J::object();
    for(auto& [player,account]:w.at("accounts").items()) verdicts[player]=account.at("records");
    J result={{"winner",winner},{"events",w.at("events")},{"verdicts",verdicts},
              {"reconnected",rejoin.at("closed_seq")==1},{"external_writes",0}};
    result["digest"]=sha256(result.dump());
    return result;
}
} // namespace b3d::network
