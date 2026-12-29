#include "api.hpp"
#include "ecs.hpp"
#include "graph.hpp"
#include "memory.hpp"
#include <windows.h>
#include <psapi.h>
#include <chrono>
#include <iostream>
#include <numeric>

namespace {
using namespace b3d;
using namespace std::chrono;
using Clock = steady_clock;
using NS = std::int64_t;
constexpr unsigned entities = 1000, warmup = 60, count = 240, workers = 2;
NS elapsed(Clock::time_point start) {
    return duration_cast<nanoseconds>(Clock::now() - start).count();
}

// 穩定 ID 與索引同序，序列化與恢復時可驗證順序。
std::string key(unsigned index) { return "id-" + std::to_string(10000 + index); }

struct Scene {
    ecs::Registry registry;
    std::vector<ecs::Handle> handles;
    std::vector<NS> values, waits;
    Scene(MemoryBudget& budget, const J* saved = nullptr) : registry("batch", 1, budget),
        values(entities), waits(entities) {
        ecs::CommandBuffer commands;
        for (unsigned i=0; i<entities; ++i) {
            NS value = 0;
            if (saved) {
                const auto& row = saved->at("entities").at(i);
                if (row.at("entity_id") != key(i)) throw std::runtime_error("identity");
                value = row.at("components").at("counter").get<NS>();
            }
            commands.push_back(ecs::Create{key(i),"counter",{{"counter",value}}});
        }
        for (const auto& id : registry.commit(commands)) handles.push_back(registry.lookup(id));
    }

    // 只讀階段平行評估，寫入於階段邊界依固定順序提交。
    NS step(unsigned tick, unsigned stride, unsigned grain) {
        const unsigned shards = (entities + grain - 1) / grain;
        const auto queued = Clock::now();
        parallel_for(shards,workers,[&](std::size_t shard) {
            waits[shard] = elapsed(queued);
            auto end = std::min<std::size_t>(entities,(shard+1)*grain);
            for (auto i = shard*grain; i<end; ++i)
                values[i] = registry.read_counter(handles[i]) + 1;
        });
        for (unsigned i=(tick-1)%stride; i<entities; i+=stride)
            registry.set_counter(handles[i],values[i]);
        return *std::max_element(waits.begin(),waits.begin()+shards);
    }

    void check(unsigned tick, unsigned stride) const {
        for (unsigned i=0; i<entities; ++i)
            if (registry.read_counter(handles[i]) != (tick + stride - 1 - i%stride) / stride)
                throw std::runtime_error("counter mismatch at tick " + std::to_string(tick));
    }
};

J run(unsigned interval, unsigned stride, unsigned grain) {
    MemoryBudget budget(8U<<20);
    Scene live(budget);
    std::vector<NS> times, waits;
    times.reserve(count);
    waits.reserve(count);
    std::string checkpoint, prior;
    NS largest = 0;
    for (unsigned t=1; t<=warmup+count; ++t) {
        auto start = Clock::now();
        auto delay = live.step(t,stride,grain);
        if (t%interval == 0) {
            J state = live.registry.snapshot();
            state["tick"] = t;
            checkpoint = encode(state);
            largest = std::max(largest,static_cast<NS>(checkpoint.size()));
        }
        if (t>warmup) {
            times.push_back(elapsed(start));
            waits.push_back(delay);
        }
        if (t==warmup+count-1) prior = checkpoint;
    }
    live.check(warmup+count,stride);

    auto recover_start = Clock::now();
    auto stored = decode(prior);
    unsigned base_tick = stored.at("tick").get<unsigned>();
    if (base_tick != warmup+count-interval) throw std::runtime_error("snapshot tick");
    MemoryBudget restore_budget(8U<<20);
    Scene restored(restore_budget,&stored);
    for (unsigned t=base_tick+1; t<warmup+count; ++t) restored.step(t,stride,grain);
    NS recovery = elapsed(recover_start);
    restored.check(warmup+count-1,stride);
    restored.step(warmup+count,stride,grain);
    if (restored.registry.snapshot()!=live.registry.snapshot()) throw std::runtime_error("replay mismatch");

    PROCESS_MEMORY_COUNTERS info{};
    if (!GetProcessMemoryInfo(GetCurrentProcess(), &info, sizeof(info))) throw std::runtime_error("memory");
    const auto total = std::accumulate(times.begin(),times.end(),NS{0});
    auto ordered = times;
    std::sort(ordered.begin(),ordered.end());
    auto pct = [&](unsigned p) { return ordered[(p*count+99)/100-1]; };
    return {
        {"page",ecs::page_size},{"interval",interval},{"stride",stride},{"grain",grain},
        {"workers",workers},{"entities",entities},{"warmup",warmup},{"count",count},
        {"writes_per_second",static_cast<NS>(entities*count/stride)*1'000'000'000/total},
        {"p50_ns",pct(50)},{"p95_ns",pct(95)},{"p99_ns",pct(99)},{"max_ns",ordered.back()},
        {"max_wait_ns",*std::max_element(waits.begin(),waits.end())},
        {"recovery_ns",recovery},{"replayed",interval-1},{"max_snapshot_bytes",largest},
        {"page_peak_bytes",budget.stats().peak_bytes},{"working_set_peak_bytes",info.PeakWorkingSetSize},
        {"digest",sha256(checkpoint)},{"samples_ns",times},{"waits_ns",waits}};
}
}

int main(int argc,char** argv) {
    try {
        if (argc!=4) throw std::invalid_argument("expected interval, stride, grain");
        const int interval=std::stoi(argv[1]),stride=std::stoi(argv[2]),grain=std::stoi(argv[3]);
        if ((interval!=10 && interval!=30) || (stride!=1 && stride!=8) || (grain!=32 && grain!=256))
            throw std::invalid_argument("unknown case");
        std::cout << run(interval,stride,grain).dump() << '\n';
        return 0;
    } catch (const std::exception& e) {
        std::cerr << e.what() << '\n';
        return 1;
    }
}
