#include "memory.hpp"

#include <barrier>
#include <chrono>
#include <functional>
#include <iostream>
#include <thread>

#ifdef _WIN32
#ifndef NOMINMAX
#define NOMINMAX
#endif
#include <windows.h>
#include <psapi.h>
#else
#include <sys/resource.h>
#endif

namespace {
using namespace b3d;
using Clock = std::chrono::steady_clock;
using namespace std::chrono;
using U64 = std::uint64_t;

U64 peak_bytes() {
#ifdef _WIN32
    PROCESS_MEMORY_COUNTERS pmc{};
    return GetProcessMemoryInfo(GetCurrentProcess(), &pmc, sizeof(pmc)) ? pmc.PeakWorkingSetSize : 0;
#else
    rusage usage{};
    if (getrusage(RUSAGE_SELF, &usage) != 0) return 0;
#ifdef __APPLE__
    return usage.ru_maxrss;
#else
    return usage.ru_maxrss * 1024ULL;
#endif
#endif
}

// 依序摘要每次查詢的完整欄位，供外部核對。摘要成本不計入 stats() 耗時。
struct Observation {
    U64 value{14695981039346656037ULL};
    void add(U64 x) { value = (value ^ x) * 1099511628211ULL; }
    void add(const std::string& s) {
        add(s.size());
        for (unsigned char c : s) add(c);
    }
    explicit Observation(const MemoryStats& s) {
        for (const auto& h : s.holders) {
            add(h.allocation_id);
            add(static_cast<U64>(h.kind));
            add(h.owner);
            add(h.bytes);
            add(h.references);
        }
        add(s.holders.size());
        add(s.limit_bytes);
        add(s.used_bytes);
        add(s.peak_bytes);
        for (auto bytes : s.by_kind) add(bytes);
        add(s.borrowed_bytes);
        add(s.peak_borrowed_bytes);
        add(s.waits);
        add(s.wait_ns);
        add(s.rejections);
        add(s.last_rejection);
    }
};

struct Run {
    std::vector<std::pair<U64, U64>> queries;
    Clock::time_point start, end;
};

void world(unsigned seed, unsigned warmup, unsigned ticks, std::barrier<>& ready, Run& run) {
    MemoryBudget book(16 << 20);
    std::vector<MemoryLease> leases;
    std::vector<MemoryPage<int>> pages;
    std::vector<MemoryView<int>> readers;
    const unsigned count = 1536 + seed % 256;
    for (unsigned i = 0; i < count; ++i) {
        const auto key = seed + i;
        const auto bytes = 64 * (1 + key % 64);
        const auto owner = (key % 8 == 0 ? "world/asset/stream/" : "w") + std::to_string(key);
        if (key % 16 == 1) {
            pages.push_back(book.make_page_sized<int>(owner, bytes));
            readers.push_back(pages.back().borrow("snapshot"));
            readers.push_back(pages.back().borrow("snapshot"));
        } else {
            leases.push_back(book.reserve(static_cast<MemoryKind>(key % 5), owner, bytes));
        }
    }
    run.queries.reserve(ticks);
    for (unsigned t = 0; t < ticks; ++t) {
        if (t == warmup) {
            ready.arrive_and_wait();
            run.start = Clock::now();
        }
        const auto scratch = book.reserve(MemoryKind::Tick, "scratch", 32 + t % 128);
        const auto begin = Clock::now();
        const auto result = book.stats();
        const auto duration = duration_cast<nanoseconds>(Clock::now() - begin).count();
        run.queries.emplace_back(duration, Observation(result).value);
    }
    run.end = Clock::now();
}
}

int main() {
    const auto launch = duration_cast<nanoseconds>(system_clock::now().time_since_epoch()).count();
    const auto origin = Clock::now();
    unsigned seed{}, concurrency{}, warmup{}, ticks{};
    if (!(std::cin >> seed >> concurrency >> warmup >> ticks) || concurrency < 1 ||
        concurrency > 2 || warmup >= ticks || ticks > 1000) return 2;
    std::vector<Run> runs(concurrency);
    std::barrier<> ready(concurrency);
    std::vector<std::jthread> threads;
    for (unsigned w = 0; w < concurrency; ++w) {
        threads.emplace_back(world, seed + w * 10007, warmup, ticks,
                             std::ref(ready), std::ref(runs[w]));
    }
    threads.clear();
    std::cout << launch << ' ' << peak_bytes() << '\n';
    for (const auto& run : runs) {
        std::cout << duration_cast<nanoseconds>(run.start - origin).count() << ' '
                  << duration_cast<nanoseconds>(run.end - origin).count() << '\n';
        for (const auto& [ns, value] : run.queries) std::cout << ns << ' ' << value << '\n';
    }
}
