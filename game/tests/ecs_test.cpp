#include "api.hpp"
#include "ecs.hpp"
#include "graph.hpp"
#include "memory.hpp"

#include <iostream>
#include <stdexcept>
#include <string_view>

using namespace b3d::ecs;

namespace {
void check(bool ok, const char* message) {
    if (!ok) throw std::runtime_error(message);
}

template<class F>
std::string reject(std::string_view prefix, F operation) {
    try {
        operation();
    } catch (const std::invalid_argument& err) {
        if (std::string_view(err.what()).starts_with(prefix)) return err.what();
        throw;
    }
    throw std::runtime_error("unexpected success: " + std::string(prefix));
}

void pages_and_quota() {
    Registry world("paged");
    CommandBuffer create;
    const auto n = 2 * page_size + 1;
    for (std::size_t i = 0; i < n; ++i)
        create.push_back(Create{std::to_string(i), "lamp", {{"counter", static_cast<std::int64_t>(i)}}});
    world.commit(create);
    const auto last = world.lookup(std::to_string(n - 1));
    const auto first = world.lookup("0");
    const auto middle = world.lookup("1");
    world.commit({Attach{first, "lit", 1}, Destroy{middle}});
    check(world.read_counter(last) == n - 1, "cross-page swap");
    check(world.query({{"counter"}, {"lit"}}).rows().size() == n - 2, "excluded component");
    world.commit({Detach{first, "lit"}});
    for (const auto& row : world.query({{"counter"}}).rows())
        check(row.values.at("counter") == std::stoll(row.entity_id), "column misalignment");

    // 第一個實體用一頁槽位及一頁數值。第二次提交須先複製暫存頁。
    b3d::MemoryBudget budget(page_size * (sizeof(std::size_t) + sizeof(std::int64_t)));
    Registry small("small", 1, budget);
    auto handle = small.counter("a", 9);
    const auto before = small.snapshot();
    try {
        small.counter("b", 12);
        throw std::runtime_error("over quota accepted");
    } catch (const b3d::MemoryLimit&) {
        check(small.snapshot() == before && small.read_counter(handle) == 9, "quota rollback");
    }
}

b3d::J acceptance() {
    Registry world("harbor", 7);
    world.commit({Create{"tower", "tower", {{"counter", 0}}, {"source", "district/tower", "manual"}},
                  Create{"", "lamp", {{"counter", 8}}, {}, "tower"}});
    auto tower = world.lookup("tower");
    auto lamp = world.lookup("spawn/1");
    auto previous = world.query({{"counter"}});
    world.commit({Attach{tower, "lit", 1}});
    reject("ecs.expired_view", [&] { previous.rows(); });
    check(world.id(tower) == "tower" && world.read_counter(lamp) == 8, "archetype move");
    world.set_counter(tower, 10);
    const auto rows = world.query({{"counter"}, {}, {"lit"}}).rows();
    check(rows.size() == 2 && !rows[0].values.contains("lit") &&
          rows[1].values.at("lit") == 1 && rows[1].values.at("counter") == 10, "optional projection");

    auto ids = world.commit({Destroy{lamp}, Create{"", "lamp", {{"counter", 5}}, {}, "tower"}});
    auto replacement = world.lookup(ids.at(0));
    check(replacement.slot == lamp.slot && replacement.slot_generation > lamp.slot_generation &&
          world.id(replacement) == "spawn/2", "slot reuse");
    auto digest = b3d::sha256(world.snapshot().dump());
    auto stale = reject("ecs.stale_handle", [&] { world.set_counter(lamp, 99); });
    auto cycle = reject("ecs.parent_cycle", [&] {
        world.commit({Detach{tower, "lit"}, Reparent{tower, ids[0]}});
    });
    auto conflict = reject("unordered access", [&] {
        b3d::Schedule graph({
            {"left", b3d::Phase::intent, {}, {{"counter", "", ""}}, {}, {}},
            {"right", b3d::Phase::intent, {}, {{"counter", "", ""}}, {}, {}}
        });
    });
    reject("ecs.dangling_parent", [&] { world.commit({Destroy{tower}}); });
    reject("ecs.dangling_reference", [&] {
        world.commit({Create{"", "test", {}, {}, "", {"spawn/1"}}});
    });
    reject("ecs.duplicate_id", [&] { world.commit({Create{"spawn/1", "lamp", {}}}); });
    Registry other("harbor", 7);
    other.counter("tower", 20);
    reject("ecs.stale_handle", [&] { other.read_counter(tower); });
    auto after = b3d::sha256(world.snapshot().dump());
    check(after == digest && world.id(tower) == "tower", "failed batch mutated state");
    b3d::J projections = b3d::J::array();
    for (const auto& row : rows)
        projections.push_back({{"entity_id", row.entity_id}, {"values", row.values}});
    return {{"case", "M06-A05"}, {"query_before_reuse", projections}, {"after_reuse", world.snapshot()},
            {"slot_reused", true}, {"stale_handle", stale}, {"cycle", cycle}, {"conflict", conflict},
            {"digest_before_rejections", digest}, {"digest_after_rejections", after}};
}
} // namespace

int main() try {
    pages_and_quota();
    std::cout << acceptance().dump() << '\n';
} catch (const std::exception& error) {
    std::cerr << error.what() << '\n';
    return 1;
}
