#pragma once
#include "src/api.hpp"
#include "tick_priority.hpp"
#include <array>
#include <chrono>
#include <exception>
#include <optional>
#include <semaphore>
#include <thread>
#ifdef _WIN32
#include <windows.h>
#else
#include <time.h>
#endif

namespace b3d::network::bench {
// Slot zero runs on the scheduler. Each of the other three slots has a
// permanent owner, so startup and completion require no shared work mutex.
class Lanes {
    struct Lane {
        std::binary_semaphore ready{0},finished{0};
        void* context=nullptr;
        void (*invoke)(void*,size_t)=nullptr;
        size_t index=0;
        std::exception_ptr error;
        std::jthread worker{[this] {
            for(;;) {
                ready.acquire();
                if(!invoke) return;
                try {invoke(context,index);}
                catch(...) {error=std::current_exception();}
                finished.release();
            }
        }};
        ~Lane() {
            invoke=nullptr;
            ready.release();
        }
    };
    std::array<Lane,3> helpers;
public:
    template<class F> void each(F fn) {
#ifdef _WIN32
        // Set priority before wakeup. The guards outlive all readers, even
        // when a task throws. No socket or caller thread is reclassified.
        std::array<std::optional<timing_policy::Scope>,3> priority;
#endif
        size_t slot=1;
        for(auto& lane:helpers) {
#ifdef _WIN32
            priority[slot-1].emplace(slot,lane.worker.native_handle());
#endif
            lane.context=&fn;
            lane.index=slot++;
            lane.error=nullptr;
            lane.invoke=[](void* ptr,size_t index){(*static_cast<F*>(ptr))(index);};
            lane.ready.release();
        }
        std::exception_ptr error;
        try {fn(0);}
        catch(...) {error=std::current_exception();}
        // Always join every reader of fn, even if another task failed.
        for(auto& lane:helpers) {
            lane.finished.acquire();
            if(!error) error=lane.error;
        }
        if(error) std::rethrow_exception(error);
    }
};

using Clock=std::chrono::steady_clock;
inline Tick offset_ns(Clock::time_point start,Clock::time_point now=Clock::now()) {
    return std::chrono::duration_cast<std::chrono::nanoseconds>(now-start).count();
}
// Windows reports cycles, not elapsed nanoseconds. Never infer wall time
// from a nominal processor frequency or conflate the two platforms' units.
#ifdef _WIN32
constexpr auto counter_unit="thread_cycles";
inline Tick counter() {
    ULONG64 value{};
    if(!QueryThreadCycleTime(GetCurrentThread(),&value))
        throw Error("CAPABILITY_UNAVAILABLE","Thread cycles unavailable");
    return value;
}
#else
constexpr auto counter_unit="thread_cpu_ns";
inline Tick counter() {
    timespec now{};
    if(clock_gettime(CLOCK_THREAD_CPUTIME_ID,&now)!=0)
        throw Error("CAPABILITY_UNAVAILABLE","Thread CPU time unavailable");
    return static_cast<Tick>(now.tv_sec)*1000000000ULL+now.tv_nsec;
}
#endif
using TraceRow=std::array<Tick,3>;
}
