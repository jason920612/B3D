#include "graph.hpp"

#include <cassert>
#include <iostream>
#include <limits>
#include <thread>

using namespace b3d;

template<class Error = std::invalid_argument>
void rejected(auto attempt, std::string_view expected) {
    try {
        attempt();
    } catch (const Error& error) {
        if (std::string_view(error.what()).contains(expected)) return;
        throw;
    }
    throw std::runtime_error("expected rejection: " + std::string(expected));
}

static void check_graph() {
    SystemSpec a{"A", Phase::post, {}, {{"counter.value"}}};
    SystemSpec b{"B", Phase::post, {}, {{"counter.value"}}};
    rejected([&] { Schedule graph({b, a}); }, "unordered access: A -> B field=counter.value");
    std::cout << "M06-A05 rejected unordered access: A -> B field=counter.value\n";
    SystemSpec view{"view", Phase::post, {{"counter.value"}}, {}};
    rejected([&] { Schedule graph({view, a}); }, "A -> view field=counter.value");
    a.after = {"missing"};
    rejected([&] { Schedule graph({a}); }, "unknown system: missing");
    a.after = {"B"};
    b.after = {"A"};
    rejected([&] { Schedule graph({a, b}); }, "dependency cycle");
    b.after = {};
    b.before = {"view"};
    a.after = {"view"};
    std::string order;
    Schedule({a, b, view}).run(3, [&](auto id, auto) { order += id; });
    assert(order == "BviewA");

    a.after = b.before = {};
    a.writes.front().partition = "page1";
    b.writes.front().partition = "page2";
    a.shards = b.shards = 4;
    std::vector<std::thread::id> lanes(8);
    const auto work = [&](auto id, auto shard) {
        lanes[shard + (id == "B" ? 4 : 0)] = std::this_thread::get_id();
    };
    Schedule({a, b}).run(2, work);
    assert(lanes[0] != lanes[1]);
    b.caller_only = true;
    Schedule({a, b}).run(4, work);
    for (auto lane : lanes) assert(lane == std::this_thread::get_id());
    b.writes.front().partition.clear();
    rejected([&] { Schedule graph({a, b}); }, "counter.value");
    a.writes.front().merger = b.writes.front().merger = "add";
    Schedule({a, b}).run(2, work);

    std::vector<std::string> phases;
    int merged = 0;
    counter_schedule().run(4, [&](std::string_view id, auto shard) {
        assert(!shard);
        phases.emplace_back(id);
    }, [&](auto) { ++merged; });
    assert(merged == 5);
    assert((phases == std::vector<std::string>{"input", "intent", "physics", "counter", "validate"}));
}

static void check_parallel() {
    auto trace = [](std::size_t workers) {
        return fixed_map_reduce<std::string>(5, workers, [](auto i) { return std::to_string(i); },
            [](auto a, auto b) { return "(" + a + b + ")"; }, "");
    };
    assert(trace(1) == "(((01)(23))4)");
    assert(trace(4) == trace(1));
    rejected([] { parallel_for(8, 3, [](auto i) {
        if (i == 1 || i == 3) throw std::invalid_argument(std::to_string(i));
    }); }, "1");
    rejected([] { parallel_for(0, 0, [](auto) {}); }, "workers");
    std::vector<std::pair<OutputKey, int>> entries{
        {{"z", 0, "a", 0}, 5}, {{"a", 3, "x", 0}, 4}, {{"a", 2, "x", 1}, 2},
        {{"a", 2, "x", 0}, 1}, {{"a", 2, "y", 0}, 3}};
    order_outputs(entries);
    for (int i = 0; i != 5; ++i) assert(entries[i].second == i + 1);
    entries.push_back(entries.front());
    rejected([&] { order_outputs(entries); }, "duplicate output");
    std::vector<std::uint64_t> streams(7);
    parallel_for(7, 3, [&](auto i) { streams[i] = stream_seed(23, "input", i); });
    for (std::size_t i = 0; i < streams.size(); ++i) {
        assert(streams[i] == stream_seed(23, "input", i));
        assert(streams[i] != stream_seed(23, "intent", i));
        assert(streams[i] != stream_seed(23, "input", i + 1));
    }
}

static void check_clock() {
    RealtimeClock clock(2, 120, 0);
    assert(clock.poll(16'666'666, 1).ready == 0);
    assert(clock.poll(16'666'667, 1).ready == 1);
    clock.commit(1);
    auto [ready, debt] = clock.poll(1'000'000'000, 4);
    assert(ready == 4 && debt == 55);
    clock.commit(2);
    clock.set_paused(true, 1'000'000'000);
    auto paused = clock.poll(2'000'000'000, 100);
    assert(!paused.ready && paused.debt == 57);
    clock.set_paused(false, 2'000'000'000);
    assert(clock.poll(3'000'000'000, 200).ready == 117);
    rejected([&] { clock.commit(118); }, "more ticks");
    clock.commit(117);
    rejected([&] { clock.poll(0, 0); }, "non-monotonic");
    constexpr auto max = (std::numeric_limits<std::uint64_t>::max)();
    RealtimeClock wide(1, max, 0);
    rejected<std::overflow_error>([&] { wide.poll(1'000'000'001, max); }, "tick count");
    assert(wide.poll(1'000'000'000, max).ready == max);
}

int main() {
    check_graph();
    check_parallel();
    check_clock();
    std::cout << "graph: phases, partition barriers, stable reduction, streams, clock OK\n";
}
