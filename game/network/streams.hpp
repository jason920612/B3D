#pragma once
#include "src/api.hpp"
#include <chrono>
#include <condition_variable>
#include <memory>
#include <array>
#include <span>
#include <algorithm>
#include <mutex>
#include <unordered_map>

namespace b3d::network {
// Each signed batch encodes first_seq:directions. The sequence and target
// tick are identical. Only a continuous, bounded prefix can enter the queue.
constexpr Tick lead=60, refill=30;
struct InputStats {
    Tick count=0,batches=0,bytes=0;
    std::array<Tick,3> warm{},measured{};
    void record(Tick n,size_t size) {
        ++batches;
        bytes+=size;
        for(Tick i=0;i<n;++i,++count)
            ++(count%9000<1800?warm:measured).at(count/9000);
    }
    J report() const {
        J rounds=J::array();
        for(Tick i=0;i*9000<count;++i)
            rounds.push_back({{"first_seq",i*9000+1},{"last_seq",std::min(count,(i+1)*9000)},
                              {"warmup",warm[i]},{"measured",measured[i]}});
        return {{"count",count},{"first_seq",count?1:0},{"last_seq",count},
                {"up_bytes",bytes},{"batches",batches},{"rounds",rounds}};
    }
};
struct Receipt {
    std::mutex mutex;
    std::string instance,player;
    InputStats received;
    Tick consumed=0;
    std::array<char,lead> pending{};
    void accept(const std::string& wire,Tick n) {
        std::lock_guard lock(mutex);
        auto prefix=std::to_string(received.count+1)+":";
        if(!n || !wire.starts_with(prefix) || wire.size()!=prefix.size()+n ||
           received.count+n>consumed+lead)
            throw Error("REVISION_CONFLICT","Out-of-sequence benchmark input");
        for(Tick i=0;i<n;++i) {
            const char direction=wire[prefix.size()+i];
            // The grant allows only the prescribed route. Apply the actual
            // received byte below, never substitute a locally generated input.
            if((direction!='+' && direction!='-') ||
               (direction=='-')!=(((received.count+i)/45+(player.at(1)-'0'))%2==1))
                throw Error("INVALID_ARGUMENT","Unexpected benchmark direction");
            pending[(received.count+i)%lead]=direction;
        }
        received.record(n,wire.size());
    }
    double take(Tick tick) {
        std::lock_guard lock(mutex);
        if(consumed+1!=tick || tick>received.count)
            throw Error("REVISION_CONFLICT","Missing benchmark input for "+instance+"/"+player+" at tick "+std::to_string(tick));
        return pending[consumed++%lead]=='+'?.5:-.5;
    }
};
inline std::unordered_map<std::string,std::shared_ptr<Receipt>> input_history;
inline J input_reports() {
    J result=J::array();
    for(auto& [_,r]:input_history) {
        std::lock_guard lock(r->mutex);
        result.push_back({{"instance_id",r->instance},{"player_id",r->player},
                          {"consumed",r->consumed},{"inputs",r->received.report()}});
    }
    return result;
}
// A transport worker drains this single-slot queue outside the simulation lock.
// Only full, independently verifiable snapshots can replace an older frame.
struct Subscription {
    std::mutex mutex;
    std::condition_variable ready;
    std::string frame;
    bool closed=false;
    Tick target_ticks=0,frame_tick=0;
    std::shared_ptr<Receipt> inputs;
    bool primed() {
        if(!inputs) return true;
        std::lock_guard lock(inputs->mutex);
        return inputs->received.count>=std::min(target_ticks,lead);
    }
    void notify() {ready.notify_one();}
    bool publish(std::string bytes,Tick tick) {
        std::lock_guard lock(mutex);
        if(closed) throw Error("WORKER_LOST","Watch client disconnected");
        const bool replaced=!frame.empty();
        frame=std::move(bytes);
        frame_tick=tick;
        return replaced;
    }
    std::string next(Tick& tick) {
        std::unique_lock lock(mutex);
        if(!ready.wait_for(lock,std::chrono::seconds(60),[&]{return closed || !frame.empty();}))
            throw Error("WAIT_TIMEOUT","Timed out waiting for state");
        std::string result;
        tick=frame_tick;
        result.swap(frame);
        return result;
    }
    void stop() {
        std::lock_guard lock(mutex);
        closed=true;
        ready.notify_one();
    }
};

// Registry operations run under the server's simulation lock.
inline std::unordered_map<std::string,std::weak_ptr<Subscription>> subscriptions;
inline std::shared_ptr<Subscription> subscribe(const std::string& id,Tick ticks,const std::string& instance,
                                              const std::string& player,bool benchmark) {
    std::erase_if(subscriptions,[](const auto& item){return item.second.expired();});
    if(subscriptions.empty()) input_history.clear();
    if(subscriptions.contains(id)) throw Error("REVISION_CONFLICT","Connection already subscribed");
    for(auto& [_,p]:subscriptions) if(auto other=p.lock();other&&(other->target_ticks!=ticks || bool(other->inputs)!=benchmark))
        throw Error("REVISION_CONFLICT","All peers must request the same mode and duration");
    auto stream=std::make_shared<Subscription>();
    stream->target_ticks=ticks;
    if(benchmark) {
        auto r=std::make_shared<Receipt>();
        r->instance=instance;
        r->player=player;
        input_history[id]=stream->inputs=r;
    }
    subscriptions[id]=stream;
    return stream;
}
inline void close_subscriptions() {
    for(auto& [_,p]:subscriptions) if(auto s=p.lock()) s->stop();
    subscriptions.clear();
}
}
