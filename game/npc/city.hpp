#pragma once
#include "src/api.hpp"
#include <array>
#include <memory>
#include <vector>

namespace b3d::npc {
using CityCounts=std::array<Tick,3>;
inline constexpr CityCounts coast_population{100,900,9000};
struct CityStep {
    Tick planning_ns{},steering_ns{},motion_ns{};
    CityCounts updated{},starved{},deferred{},max_wait{},tier_ns{},tier_cycles{},routes{};
    Tick quest_ns{},lod_ns{},quest_cycles{},lod_cycles{},near_cycles{},mid_cycles{},moves{},quest_events{};
    Tick quest_lod_cpu_ns{}; // Linux thread CPU time for the quest and LOD pass.
};

// 一次批次持有互相隔離的沿岸城市與一個共用工作池。僅在完整步驟之間觀察。
class CityBatch {
    struct Impl;
    std::unique_ptr<Impl> impl;
public:
    CityBatch(const std::vector<std::string>& ids,size_t workers,Tick seed=42);
    ~CityBatch();
    CityStep step();
    J tick_priority() const;
    J observe(size_t index) const;
    J lod_checkpoint(size_t index) const;
    J finish_lod(size_t index,const J& parameters);
};
J simulate_cities(const J& request);
}

