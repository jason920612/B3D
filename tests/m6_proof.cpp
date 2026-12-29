#include "ecs.hpp"
#include "graph.hpp"
#include "store.hpp"

#include <iostream>
#include <string_view>

using namespace b3d;
using namespace b3d::ecs;

namespace {
void check(bool valid, const char* message) {
    if (!valid) throw std::runtime_error(message);
}

J reject(auto fn) {
    try {
        fn();
    } catch (const Error& e) {
        return {{"code", e.code}, {"reason", e.what()}, {"details", e.details}};
    } catch (const std::invalid_argument& e) {
        return {{"reason", e.what()}};
    }
    throw std::runtime_error("expected rejection");
}

J graph_and_ecs() {
    Registry world("harbor", 7);
    world.commit({Create{"tower", "tower", {{"counter", 0}}},
                  Create{"", "lamp", {{"counter", 8}}, {}, "tower"}});
    const auto tower = world.lookup("tower"), lamp = world.lookup("spawn/1");
    const auto slot = [](Handle h) {
        return J{{"slot", h.slot}, {"generation", h.slot_generation}};
    };
    const auto query = [&] {
        J rows = J::array();
        for (const auto& row : world.query({{"counter"}, {}, {"lit"}}).rows())
            rows.push_back({{"id", row.entity_id}, {"values", row.values}});
        return J{{"query", rows}, {"tower_id", world.id(tower)}, {"tower", slot(world.lookup("tower"))},
                 {"snapshot_sha256", sha256(world.snapshot().dump())}};
    };
    auto old_view = world.query({{"counter"}});
    J out{{"initial", query()}, {"old_lamp", slot(lamp)}};
    world.commit({Attach{tower, "lit", 1}});
    out["after_attach"] = query();
    out["expired_view"] = reject([&] { old_view.rows(); });
    world.commit({Destroy{lamp}});
    out["after_delete"] = query();
    const auto name = world.commit({Create{"", "lamp", {{"counter", 5}}, {}, "tower"}}).at(0);
    out["new_lamp"] = slot(world.lookup(name));
    out["after_reuse"] = query();
    auto guarded = [&](auto operation) {
        const auto before = query();
        const auto failure = reject(operation);
        const auto after = query();
        check(before == after, "rejection changed ECS");
        return J{{"error", failure}, {"before", before.at("snapshot_sha256")},
                 {"after", after.at("snapshot_sha256")}};
    };
    out["stale_handle"] = guarded([&] { world.set_counter(lamp, 99); });
    out["parent_cycle"] = guarded([&] {
        world.commit({Detach{tower, "lit"}, Reparent{tower, name}});
    });
    SystemSpec a{"A", Phase::post, {}, {{"counter.value"}}};
    SystemSpec b{"B", Phase::post, {}, {{"counter.value"}}};
    SystemSpec view{"view", Phase::post, {{"counter.value"}}, {}};
    out["write_write"] = guarded([&] { Schedule schedule({b, a}); });
    out["write_read"] = guarded([&] { Schedule schedule({view, a}); });
    a.after = {"B"};
    b.after = {"A"};
    out["graph_cycle"] = guarded([&] { Schedule schedule({a, b}); });
    b.after.clear();
    b.before = {"view"};
    a.after = {"view"};
    J order = J::array();
    Schedule({a, b, view}).run(3, [&](auto id, auto) { order.push_back(std::string(id)); });
    out["ordered"] = order;
    out["state"] = world.snapshot();
    return out;
}

J publish() {
    const Path root = "data";
    check(std::filesystem::create_directory(root), "new directory required");
    J state{{"instance_id", "test-harbor"}, {"world_id", "harbor"}, {"generation", 1},
            {"tick", 60}, {"counter", 60}, {"start_tick", 60}, {"history_limit", 3},
            {"$b3d.raw.900", "00f0ff02"}, {"future", {{"note", "燈塔"}}}};
    commit(root, state);
    const auto original = save_snapshot(root, state);
    const auto before = load(root, "test-harbor");
    state["tick"] = state["counter"] = 61;
    const auto failure = reject([&] { save_snapshot(root, state, true); });
    const auto absent = reject([&] { read_snapshot(root, failure.at("details").at("snapshot_id").get<std::string>()); });
    const auto after = load(root, "test-harbor");
    check(before == after, "head changed across interrupted publication");
    return {{"manifest", original}, {"interrupted", failure}, {"unpublished_read", absent},
            {"head_before", before}, {"head_after", after}};
}

J inspect(std::string id, bool bad) {
    const Path root = "data";
    if (bad) return reject([&] { read_snapshot(root, id); });
    const auto state = read_snapshot(root, id);
    check(load(root, "test-harbor") == state, "head differs from checked snapshot");
    return {{"read_back", state}, {"encoded_sha256", sha256(encode(state))}};
}
} // namespace

int main(int argc, char** argv) try {
    J result;
    if (argc == 1) result = {{"M06-A05", graph_and_ecs()}, {"M06-A06", publish()}};
    else if (argc == 3 && std::string_view(argv[1]) == "reject") result = inspect(argv[2], true);
    else if (argc == 3 && std::string_view(argv[1]) == "read") result = inspect(argv[2], false);
    else throw std::runtime_error("unsupported arguments");
    std::cout << result.dump() << '\n';
} catch (const std::exception& e) {
    std::cerr << e.what() << '\n';
    return 1;
}
