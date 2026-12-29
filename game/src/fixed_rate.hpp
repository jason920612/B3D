#pragma once

#include <chrono>
#include <cstdint>
#include <limits>
#include <stdexcept>
#include <thread>
#ifdef _WIN32
#include <windows.h>
#endif

namespace b3d::timing {

// 一條執行緒擁有一個排程器。index 從零開始，每一個期限都由相同的起點換算。
// 遲到時仍回傳原定時刻，由呼叫者量測延遲，排程器不重設起點或略過工作。
class FixedRate60 final {
public:
    using Clock = std::chrono::steady_clock;
    using TimePoint = Clock::time_point;

    explicit FixedRate60(TimePoint epoch = Clock::now()) noexcept : epoch_(epoch) {
#ifdef _WIN32
#ifdef CREATE_WAITABLE_TIMER_HIGH_RESOLUTION
        timer_ = CreateWaitableTimerExW(nullptr, nullptr, CREATE_WAITABLE_TIMER_HIGH_RESOLUTION,
                                        TIMER_MODIFY_STATE | SYNCHRONIZE);
#endif
#endif
    }

    FixedRate60(const FixedRate60&) = delete;
    FixedRate60& operator=(const FixedRate60&) = delete;
    ~FixedRate60() {
#ifdef _WIN32
        if(timer_) CloseHandle(timer_);
#endif
    }

    const char* backend() const noexcept {
#ifdef _WIN32
        if(timer_) return "win32.high_resolution_timer";
#endif
        return "steady_clock.sleep_until";
    }

    TimePoint deadline(std::uint64_t index) const {
        using namespace std::chrono;
        // 拆開整秒與餘數，避免連續執行數年後先乘十億而溢位。
        constexpr std::uint64_t billion = 1000000000;
        constexpr auto max_ns = (std::numeric_limits<nanoseconds::rep>::max)();
        const auto sec = index / 60;
        if(sec > (max_ns - billion) / billion) throw std::overflow_error("60 Hz tick out of range");
        const auto ns = nanoseconds(sec * billion + (index % 60) * billion / 60);
        const auto offset = duration_cast<Clock::duration>(ns);
        if(epoch_ > (TimePoint::max)() - offset) throw std::overflow_error("60 Hz deadline out of range");
        return epoch_ + offset;
    }

    TimePoint wait(std::uint64_t index) {
        return wait_until(deadline(index));
    }

    // 互動播放器會在讀檔與暫停時自行管理累積步數，沿用該輪已量得的時間。
    void wait_remaining(TimePoint measured, double remaining_ticks) {
        using Ticks = std::chrono::duration<double, std::ratio<1,60>>;
        wait_until(measured + std::chrono::ceil<Clock::duration>(Ticks(remaining_ticks)));
    }

private:
    TimePoint wait_until(TimePoint target) {
        for(;;) {
            const auto now = Clock::now();
            if(now >= target) return target;
#ifdef _WIN32
            if(timer_) {
                // Win32 的絕對時間會受系統校時影響。以單調期限計算剩餘時間，
                // 交給私有的一次性核心計時器阻塞。每次提早喚醒仍須重新阻塞。
                using Units = std::chrono::duration<LONGLONG, std::ratio<1,10000000>>;
                LARGE_INTEGER due;
                due.QuadPart = -std::chrono::ceil<Units>(target - now).count();
                if(SetWaitableTimer(timer_, &due, 0, nullptr, nullptr, FALSE) &&
                   WaitForSingleObject(timer_, INFINITE) == WAIT_OBJECT_0) continue;
                CloseHandle(timer_);
                timer_ = nullptr;
            }
#endif
            std::this_thread::sleep_until(target);
        }
    }

    const TimePoint epoch_;
#ifdef _WIN32
    HANDLE timer_ = nullptr;
#endif
};
}
