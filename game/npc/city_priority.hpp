#pragma once
#include "city_workers.hpp"
#include "src/api.hpp"
#include <array>
#ifdef _WIN32
#include <windows.h>
#endif

namespace b3d::npc {
struct CityPriority {
    bool enabled=false;
    Tick raised{},restored{},skipped{},failed{};
    CityPriority() noexcept {
#ifdef _WIN32
        wchar_t value[2]{};
        enabled=GetEnvironmentVariableW(L"B3D_CITY_TICK_BOOST",value,2)==1 && value[0]==L'1';
#endif
    }
    J report() const {
        return {{"enabled",enabled},{"raised",raised},{"restored",restored},
                {"skipped",skipped},{"failed",failed}};
    }
    // Only the dispatcher writes diagnostics. The pool outlives each step.
    class Step {
        CityPriority& report;
#ifdef _WIN32
        std::array<HANDLE,16> changed;
        size_t count=0;
        void raise(HANDLE thread) noexcept {
            auto level=GetThreadPriority(thread);
            if(level==THREAD_PRIORITY_ERROR_RETURN || count==changed.size()) { ++report.failed; return; }
            if(level!=THREAD_PRIORITY_NORMAL) { ++report.skipped; return; }
            if(!SetThreadPriority(thread,THREAD_PRIORITY_ABOVE_NORMAL)) { ++report.failed; return; }
            changed[count++]=thread;
            if(GetThreadPriority(thread)==THREAD_PRIORITY_ABOVE_NORMAL) ++report.raised;
            else ++report.failed;
        }
#endif
    public:
        Step(CityPriority& counters,[[maybe_unused]] CityWorkers& pool) noexcept : report(counters) {
#ifdef _WIN32
            if(!report.enabled) return;
            raise(GetCurrentThread());
            pool.visit_helpers([this](HANDLE thread){ raise(thread); });
#endif
        }
        Step(const Step&)=delete;
        Step& operator=(const Step&)=delete;
        ~Step() {
#ifdef _WIN32
            while(count) {
                auto thread=changed[--count];
                if(SetThreadPriority(thread,THREAD_PRIORITY_NORMAL) &&
                   GetThreadPriority(thread)==THREAD_PRIORITY_NORMAL) ++report.restored;
                else ++report.failed;
            }
#endif
        }
    };
};
}
