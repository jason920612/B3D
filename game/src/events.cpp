#include "events.hpp"
#include "platform.hpp"
#include "store.hpp"

namespace b3d {
J read_events(const Path& root, const std::string& instance, Tick after, Tick limit) {
    if (!limit) throw Error("INVALID_ARGUMENT","Event limit must be positive");
    const auto head = load(root, instance);
    const auto end = head.at("tick").get<Tick>();
    const auto last = head.at("event_cursor").get<Tick>();
    const auto first = earliest_tick(head);
    const auto base = history(root, instance, first);
    const auto count = first == base.value("start_tick",Tick{}) ? 0 : base.at("events").size();
    const auto cursor = base.at("event_cursor").get<Tick>();
    if (count > cursor || cursor > last) throw Error("EXECUTION_FAILED","Invalid event window");
    if (after < cursor-count || after > last)
        throw Error("NOT_FOUND","Cursor outside retained event window",
                    {{"instance_id",instance},{"earliest_tick",first},{"earliest_cursor",cursor-count},
                     {"latest_cursor",last},{"snapshot",base}});

    J events = J::array();
    Tick lo = first, hi = end;
    while (lo < hi) {
        const auto mid = lo + (hi-lo)/2;
        if (history(root, instance, mid).at("event_cursor").get<Tick>() <= after) lo = mid+1;
        else hi = mid;
    }
    while (after < last && events.size() < limit) {
        const auto frame = history(root, instance, lo);
        for (const auto& event : frame.at("events")) {
            const auto sequence = event.at("sequence").get<Tick>();
            if (sequence <= after) continue;
            if (event.at("instance_id") != instance || event.at("tick") != lo || sequence != after+1)
                throw Error("EXECUTION_FAILED","Inconsistent event sequence");
            events.push_back(event);
            after = sequence;
            if (events.size() == limit) break;
        }
        if (lo == end) {
            if (after != last && events.size() < limit) throw Error("EXECUTION_FAILED","Missing event");
            break;
        }
        ++lo;
    }
    return {{"events",std::move(events)},{"cursor",after},{"latest_cursor",last}};
}

EventOutbox::EventOutbox(Path root, std::string instance, std::string receiver, Tick capacity, EffectMode mode)
    : root_(std::move(root)), instance_(std::move(instance)), capacity_(capacity), mode_(mode) {
    if (!capacity || receiver.empty() || instance_.empty())
        throw Error("INVALID_ARGUMENT","Missing effect receiver, instance or capacity");
    stream_ = sha256(J::array({instance_,receiver}).dump());
    data_ = root_/"effects"/(stream_+".json");
    lock_ = root_/"effects"/(stream_+".lock");
}
void EventOutbox::require_live() const {
    if (mode_ != EffectMode::live) throw Error("PERMISSION_DENIED","Effects disabled during replay");
}
J EventOutbox::read(Tick initial) const {
    if (!file_exists(data_))
        return {{"stream",stream_},{"cursor",initial},{"pending",J::array()},{"unconfirmed",nullptr}};
    const auto packet = J::parse(read_file(data_));
    const auto& data = packet.at("data");
    if (data.at("stream") != stream_ || packet.at("digest") != sha256(data.dump()))
        throw Error("EXECUTION_FAILED","Invalid effect ledger");
    return data;
}
void EventOutbox::write(const J& data) const {
    const auto bytes = J({{"data",data},{"digest",sha256(data.dump())}}).dump();
    if (bytes.size() > 256u*1024*1024) throw Error("RESOURCE_EXHAUSTED","Effect ledger full");
    atomic_write(data_,bytes);
}
J EventOutbox::inspect() const {
    FileLock guard(lock_);
    return read();
}
J EventOutbox::collect(Tick initial) const {
    require_live();
    FileLock guard(lock_);
    auto data = read(initial);
    auto& pending = data.at("pending");
    if (pending.size() >= capacity_)
        throw Error("RESOURCE_EXHAUSTED","Receiver must drain before collecting",{{"cursor",data.at("cursor")}});
    auto page = read_events(root_,instance_,data.at("cursor").get<Tick>(),capacity_-pending.size());
    for (auto& event : page.at("events")) {
        auto key = sha256(J::array({stream_,event.at("generation"),event.at("sequence")}).dump());
        pending.push_back({{"key",key},{"event",std::move(event)}});
    }
    data.at("cursor") = page.at("cursor");
    write(data);
    return data;
}
bool EventOutbox::send_one(const std::function<bool(const std::string&, const J&)>& receive) const {
    require_live();
    J item;
    {
        FileLock guard(lock_);
        auto data = read();
        if (!data.at("unconfirmed").is_null())
            throw Error("REVISION_CONFLICT","Verify delivery before retry",{{"key",data.at("unconfirmed")}});
        if (data.at("pending").empty()) return false;
        item = data.at("pending").front();
        data.at("unconfirmed") = item.at("key");
        write(data);
    }
    // 接收端可查詢目前狀態。例外或未收到確認時禁止自動重送。
    const auto key = item.at("key").get<std::string>();
    if (!receive(key,item.at("event")))
        throw Error("EXECUTION_FAILED","Delivery unconfirmed",{{"key",key}});
    reconcile(key,true);
    return true;
}
void EventOutbox::reconcile(const std::string& key, bool delivered) const {
    require_live();
    FileLock guard(lock_);
    auto data = read();
    auto& queue = data.at("pending");
    if (data.at("unconfirmed") != key || queue.empty() || queue.front().at("key") != key)
        throw Error("REVISION_CONFLICT","Stale effect receipt");
    if (delivered) queue.erase(queue.begin());
    data.at("unconfirmed") = nullptr;
    write(data);
}
}
