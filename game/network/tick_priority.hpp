#pragma once
#include "src/api.hpp"
#include <array>
#include <atomic>
#ifdef _WIN32
#include <windows.h>
#endif

namespace b3d::network::timing_policy {
// Local process opt-in only. Never alter affinity, the process class, the
// machine timer or socket workers. A nonstandard caller priority wins.
inline bool enabled() {
#ifdef _WIN32
    static const bool on=[] {
        wchar_t value[2]{};
        return GetEnvironmentVariableW(L"B3D_NET_TICK_BOOST",value,2)==1 && value[0]==L'1';
    }();
    return on;
#else
    return false;
#endif
}

struct Counts {
    std::atomic_uint64_t raised{},restored{},skipped{},failed{};
};
inline std::array<Counts,4> slots{};

class Scope {
public:
    Scope(const Scope&)=delete;
    Scope& operator=(const Scope&)=delete;
#ifdef _WIN32
    explicit Scope(size_t slot,HANDLE target=GetCurrentThread()) noexcept : thread(target) {
        if(!enabled()) return;
        auto& stats=slots[slot];
        const auto value=GetThreadPriority(thread);
        if(value==THREAD_PRIORITY_ERROR_RETURN) { ++stats.failed; return; }
        if(value!=THREAD_PRIORITY_NORMAL) { ++stats.skipped; return; }
        if(!SetThreadPriority(thread,THREAD_PRIORITY_ABOVE_NORMAL)) { ++stats.failed; return; }
        changed=&stats;
        if(GetThreadPriority(thread)==THREAD_PRIORITY_ABOVE_NORMAL) ++stats.raised;
        else ++stats.failed;
    }
#else
    explicit Scope(size_t) noexcept {}
#endif
    ~Scope() {
#ifdef _WIN32
        if(!changed) return;
        if(SetThreadPriority(thread,THREAD_PRIORITY_NORMAL) &&
           GetThreadPriority(thread)==THREAD_PRIORITY_NORMAL) ++changed->restored;
        else ++changed->failed;
#endif
    }
private:
#ifdef _WIN32
    HANDLE thread;
    Counts* changed=nullptr;
#endif
};

inline J report() {
    J workers=J::array();
    for(const auto& item:slots)
        workers.push_back({{"raised",item.raised.load()},{"restored",item.restored.load()},
                           {"skipped",item.skipped.load()},{"failed",item.failed.load()}});
    return {{"enabled",enabled()},{"slots",std::move(workers)}};
}
}
