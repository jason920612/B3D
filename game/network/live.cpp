#include "live.hpp"
#include "simulation.hpp"
#include "replication.hpp"
#include <algorithm>
#include <chrono>
#include <cmath>
#include <condition_variable>
#include <deque>
#include <mutex>
#include <set>
#include <vector>
#ifdef B3D_HAS_PHYSICS
#include "physics/query.hpp"
#endif

namespace b3d::network::live {
namespace {
constexpr Tick lookahead=3, max_age=15;
constexpr std::size_t max_queue=256;
void check(bool ok,const char* message) {
    if(!ok) throw Error("REVISION_CONFLICT",message);
}
J command(Tick tick,const J& actions) {
    J move={0.,0.};
    bool jump=false;
    for(auto& a:actions) {
        if(a.at("action")=="move") move={a.at("value")[1],-a.at("value")[0].get<double>()};
        if(a.at("action")=="jump") jump=a.at("value");
    }
    return J::array({{{"entity_id","p1"},{"kind","character"},{"sequence",tick},{"move",move},{"jump",jump}}});
}
}
void initialize(J& w) {
#ifdef B3D_HAS_PHYSICS
    if(w.at("capacity")!=1 || w.at("dynamic_bodies")!=0 || w.at("dock_enabled")==true)
        throw Error("INVALID_ARGUMENT","Platform requires one player slot and its own body set");
    w["platform"]=platform_world(w.at("seed"));
    w["impulse_ns"]=0.;
    w["enable_npc"]=false;
#else
    (void)w;
    throw Error("CAPABILITY_UNAVAILABLE","Platform requires physics");
#endif
}
void advance(J& w,const J& actions) {
#ifdef B3D_HAS_PHYSICS
    auto& state=w.at("platform");
    platform_step(state,command(w.at("tick"),actions.value("p1",J::array())));
    const auto& actor=state.at("bodies")[0];
    const auto& c=actor.at("control");
    w["impulse_ns"]=w.at("impulse_ns").get<double>()+physics::norm(c.at("external_impulse_ns").get<physics::V>());
    if(!w.at("players").contains("p1")) return;
    auto& p=w.at("players").at("p1");
    p["position_m"]=actor.at("position_m");
    p["velocity_mps"]=actor.at("velocity_mps");
    p["support_id"]=c.at("support_id");
#else
    (void)w;(void)actions;
#endif
}
void project(const J& w,J& view) {
    view.erase("key_position_m");
    auto& bodies=w.at("platform").at("bodies");
    for(auto& b:bodies) {
        auto id=b.at("entity_id").get<std::string>();
        if(id=="p1") continue;
        auto& item=view["bodies"][id];
        for(auto field:{"entity_id","position_m","velocity_mps","geometry_version","generation"})
            if(b.contains(field)) item[field]=b.at(field);
    }
    view["impulse_ns"]=w.at("impulse_ns");
    if(view.at("players").contains("p1")) {
        auto& a=bodies.at(0);
        view["players"]["p1"]["jumped"]=a.contains("control")&&a.at("control").value("jumped",false);
    }
}

struct Channel {
    std::mutex mutex;
    std::condition_variable cv;
    std::string instance,player;
    Tick first=0,last=0;
    bool active=true,overflow=false;
    J peer;
    std::deque<J> pending;
    std::map<Tick,J> confirmed;
    void cancel() {
        std::lock_guard lock(mutex);
        active=false;
        pending.clear();
        cv.notify_all();
    }
};
namespace {
// A connection owns a bounded ring of applied views. On disconnect or authority
// change no replacement stream can inherit it. Registry access is serialized.
std::map<std::string,Handle> channels;
struct Stage {std::deque<J> frames;bool overflow=false;};
std::map<std::string,Stage> staged;
bool running(const Handle& h) {
    std::lock_guard lock(h->mutex);
    return h->active;
}
}
void begin() {staged.clear();}
bool streaming(const std::string& id) {
    return channels.contains(id)&&running(channels.at(id));
}
Handle open(const J& p,const J& item) {
    auto id=p.at("connection_id").get<std::string>();
    check(!streaming(id),"Already streaming");
    auto h=std::make_shared<Channel>();
    h->instance=item.at("instance_id");
    h->player=item.at("player_id");
    h->first=item.at("tick");
    h->last=h->first+p.at("ticks").get<Tick>();
    h->peer={{"role",item.at("role")},{"player_id",h->player},{"authority_epoch",item.at("authority_epoch")}};
    channels[id]=h;
    return h;
}
void capture(const J& w) {
    const Tick t=w.at("tick");
    for(auto& [id,h]:channels) {
        if(w.at("instance_id")!=h->instance||t>h->last||!w.at("peers").contains(id)||!running(h)) continue;
        auto& batch=staged[id];
        if(batch.frames.size()>=max_queue) {batch.overflow=true;continue;}
        J frame={{"view",visible(w,h->player)},{"events",J::array()}};
        for(auto it=w.at("events").rbegin();it!=w.at("events").rend()&&it->at("tick")==t;++it)
            if((!h->player.empty()&&it->value("player_id","")==h->player)||
               (it->at("type")=="interaction.resolved"&&it->value("target","")=="lighthouse_key"))
                frame.at("events").push_back(*it);
        std::reverse(frame.at("events").begin(),frame.at("events").end());
        if(w.contains("platform")&&!h->player.empty()) {
            // This profile contains only the controlled actor and public physics
            // bodies. Never send the world, account records or a teammate's inputs.
            frame["physics"]=w.at("platform");
            auto& pending=frame["pending"]=J::array();
            for(Tick k=1;k<=lookahead;++k) {
                J actions=J::array();
                for(auto& receipt:w.at("accounts").at(h->player).at("records"))
                    if(receipt.at("status")=="queued"&&receipt.at("input").at("target_tick")==t+k)
                        actions=receipt.at("input").at("actions");
                pending.push_back(command(t+k,actions));
            }
        }
        batch.frames.push_back(std::move(frame));
    }
}
void commit(const J& db) {
    for(auto it=channels.begin();it!=channels.end();) {
        auto& [id,h]=*it;
        const auto& w=db.at("worlds").at(h->instance);
        if(!w.at("peers").contains(id)||!w.at("active").get<bool>()) {
            h->cancel();
            it=channels.erase(it);
            continue;
        }
        ++it;
        if(!staged.contains(id)) continue;
        auto& batch=staged.at(id);
        std::lock_guard lock(h->mutex);
        if(!h->active) continue;
        if(batch.overflow||batch.frames.size()+h->pending.size()>max_queue) {
            h->overflow=true;
            h->active=false;
            h->pending.clear();
        } else while(!batch.frames.empty()) {
            h->pending.push_back(std::move(batch.frames.front()));
            batch.frames.pop_front();
        }
        h->cv.notify_one();
    }
    staged.clear();
}
J shot(const J& w,const std::string& id,Tick tick) {
#ifdef B3D_HAS_PHYSICS
    if(!w.contains("platform")) throw Error("CAPABILITY_UNAVAILABLE","No instantaneous ray on this map");
    Tick now=w.at("tick");
    J failed={{"query_tick",tick},{"now",now},{"hit",false},{"reason","unconfirmed"}};
    if(tick>now||!channels.contains(id)) return failed;
    if(now-tick>max_age) {failed["reason"]="expired";return failed;}
    auto h=channels.at(id);
    std::lock_guard lock(h->mutex);
    if(!h->confirmed.contains(tick)) return failed;
    auto history=h->confirmed;
    history[now]=w.at("platform");
    // Loopback has no configured artificial delay on direct delivery.
    return historical_shot(history,now,tick,0,max_age);
#else
    (void)w;(void)id;(void)tick;
    throw Error("CAPABILITY_UNAVAILABLE","History requires physics");
#endif
}
void send(Handle h,const Transmit& write,const Receive& read) {
    struct Close { Channel& ch; ~Close(){ch.cancel();} } close{*h};
    J ack=J::object();
    std::map<Tick,std::pair<std::string,J>> sent;
    for(Tick t=h->first+1;t<=h->last;++t) {
        J frame;
        {
            std::unique_lock lock(h->mutex);
            if(!h->cv.wait_for(lock,std::chrono::seconds(60),[&]{return !h->active||!h->pending.empty();}))
                throw Error("WAIT_TIMEOUT","Timed out waiting for world tick");
            if(h->overflow) throw Error("RESOURCE_EXHAUSTED","Stream backlog exceeded");
            if(!h->active) throw Error("PERMISSION_DENIED","Stream revoked");
            frame=std::move(h->pending.front());
            h->pending.pop_front();
        }
        check(frame.at("view").at("tick")==t,"Missing committed tick");
        frame["packet"]=replicate(h->peer,std::move(frame.at("view")),ack);
        frame.erase("view");
        sent[t]={frame.at("packet").at("baseline_id").get<std::string>(),frame.value("physics",J())};
        if(sent.size()>max_age+1) sent.erase(sent.begin());
        write(t,frame.dump());
        auto receipt=J::parse(read(t));
        if(receipt.contains("ack_baseline")) {
            Tick applied=receipt.at("tick");
            check(sent.contains(applied)&&receipt.at("ack_baseline")==sent.at(applied).first,"Unsent snapshot receipt");
            if(!sent.at(applied).second.is_null()) {
                std::lock_guard lock(h->mutex);
                h->confirmed[applied]=sent.at(applied).second;
                if(h->confirmed.size()>max_age+1) h->confirmed.erase(h->confirmed.begin());
            }
            ack=std::move(receipt);
        } else if(receipt.value("resync",false)) ack={{"resync",true}};
    }
    h->cancel();
    write(h->last+1,"complete");
}

void receive(J& item,const J& p,const Receive& read,const Transmit& write) {
    const Tick start=item.at("tick"),end=start+p.at("ticks").get<Tick>();
    const bool loss=p.value("delivery","")=="loss";
    Tick lost=0,reordered=0,resyncs=0,replayed=0,disabled=0;
    double max_error=0;
    J client,events=J::array(),samples=J::array();
    std::set<std::string> ids;
    std::map<Tick,std::vector<J>> deliveries;
#ifdef B3D_HAS_PHYSICS
    std::map<Tick,physics::V> forecast;
#endif
    bool reset=false;
#ifdef B3D_HAS_PHYSICS
    J previous;
    Tick previous_tick=0;
#endif
    for(Tick t=start+1;t<=end;++t) {
        const Tick n=t-start;
        auto envelope=J::parse(read(t));
        if(envelope.contains("error")) throw Error(envelope.at("error"),"Stream ended before requested duration");
        for(auto& event:envelope.at("events"))
            if(ids.insert(event.at("event_id")).second) events.push_back(event);
        auto& packet=envelope.at("packet");
        check(packet.at("tick")==t,"Invalid stream tick");
        const bool impaired=loss&&n<=600;
        const bool dropped=impaired&&n%10==0;
        const Tick due=t+(impaired?(3+((n-n/10)%17==0?4:0)):0);
        J row={{"tick",t},{"due_tick",dropped?J(-1):J(due)},{"server_digest",packet.at("visible_digest")},
               {"applied_tick",0},{"applied_digest",""},{"correction_m",0.}};
        if(dropped) ++lost;
        else deliveries[due].push_back(std::move(envelope));
        if(loss&&n==300) client.erase("frames");
        J ack=J::object();
        for(auto& frame:deliveries[t]) {
            const auto& original=frame.at("packet");
            auto result=apply_replica(client,original);
            if(result.value("ignored",false)) {++reordered;continue;}
            if(result.value("resync",false)) {
                if(!reset) ++resyncs;
                reset=true;
                ack=std::move(result);
                continue;
            }
            check(client.at("view").at("instance_id")==item.at("instance_id")&&
                  client.at("view").at("world_id")==item.at("world_id"),"Replica identity mismatch");
            reset=false;
            ack=std::move(result);
            row["applied_tick"]=client.at("tick");
            row["applied_digest"]=original.at("visible_digest");
#ifdef B3D_HAS_PHYSICS
            if(!frame.contains("physics")) {
                auto player=item.at("player_id").get<std::string>();
                if(!player.empty()&&p.value("prediction",true)) {
                    const auto& actor=client.at("view").at("players").at(player);
                    Tick current=client.at("tick");
                    if(!previous.is_null()&&actor.at("generation")==previous.at("generation")) {
                        auto expected=previous.at("position_m").get<physics::V>()+
                            previous.at("velocity_mps").get<physics::V>()*(double(current-previous_tick)/60.);
                        double error=physics::norm(expected-actor.at("position_m").get<physics::V>());
                        row["correction_m"]=error;
                        max_error=std::max(max_error,error);
                    }
                    previous=actor;
                    previous_tick=current;
                }
                continue;
            }
            const Tick applied=client.at("tick");
            const auto& view=client.at("view");
            const auto& actor=view.at("players").at("p1");
            for(auto key:{"position_m","velocity_mps","jumped","support_id"}) row[key]=actor.at(key);
            row["impulse_ns"]=view.at("impulse_ns");
            row["geometry_version"]=view.at("bodies").at("door").at("geometry_version");
            if(!p.value("prediction",true)||disabled) continue;
            auto local=frame.at("physics");
            if(forecast.contains(applied)) {
                auto predicted=forecast.at(applied);
                auto actual=local.at("bodies")[0].at("position_m").get<physics::V>();
                auto error=physics::norm(predicted-actual);
                row["correction_m"]=error;
                max_error=std::max(max_error,error);
            }
            forecast.clear();
            for(const auto& input:frame.at("pending")) {
                platform_step(local,input);
                ++replayed;
                const auto& b=local.at("bodies")[0];
                if(b.at("control").at("pushed_body_id")!="") {
                    disabled=applied;
                    forecast.clear();
                    break;
                }
                Tick projected=local.at("tick");
                if(p.value("bias_tick",Tick{})==projected-start&&projected==applied+1)
                    local.at("bodies")[0].at("position_m")[1]=b.at("position_m")[1].get<double>()+.4;
                forecast[projected]=b.at("position_m").get<physics::V>();
                if(projected==applied+1) row["next_position_m"]=b.at("position_m");
                row["predicted_position_m"]=b.at("position_m");
                row["predicted_tick"]=local.at("tick");
            }
#endif
        }
        deliveries.erase(t);
        write(t,ack.dump());
        samples.push_back(std::move(row));
    }
    check(read(end+1)=="complete"&&client.at("tick")==end,"Stream did not converge");
    item.update({{"frames",samples.size()},{"last_tick",end},{"lost",lost},{"reordered",reordered},
        {"resyncs",resyncs},{"max_correction_m",max_error},{"replayed_ticks",replayed},
        {"disabled_tick",disabled},{"view",client.at("view")}});
    item["samples"]=std::move(samples);
    item["events"]=std::move(events);
}
} // namespace b3d::network::live
