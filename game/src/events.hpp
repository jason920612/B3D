#pragma once
#include "api.hpp"

namespace b3d {
// after 是上次已讀取的序號。分岔從存檔的游標起算，不重送父實例的事件。
J read_events(const Path& root, const std::string& instance, Tick after, Tick limit);

enum class EffectMode { replay, live };
class EventOutbox {
public:
    EventOutbox(Path root, std::string instance, std::string receiver, Tick capacity,
                EffectMode mode = EffectMode::replay);
    // 首次接手時指定已確認的游標，後續呼叫自動從持久游標接續。
    J collect(Tick initial_cursor = 0) const;
    J inspect() const;
    // 送出前先持久保存待核對狀態。收件方應依 key 去重。
    bool send_one(const std::function<bool(const std::string&, const J&)>& receive) const;
    void reconcile(const std::string& key, bool delivered) const;
private:
    void require_live() const;
    J read(Tick initial = 0) const;
    void write(const J& data) const;
    Path root_, data_, lock_;
    std::string instance_, stream_;
    Tick capacity_;
    EffectMode mode_;
};
}
