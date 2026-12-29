#include "store.hpp"
#include "platform.hpp"
#include <iostream>

using namespace b3d;

namespace {
void require(bool result, const char* message) {
    if (!result) throw std::runtime_error(message);
}

template<class Fn>
J reject(const std::string& code, Fn action) {
    try {
        action();
    } catch (const Error& e) {
        if (e.code != code) throw;
        return e.details;
    }
    throw std::runtime_error("Expected " + code);
}

J exercise(const Path& root) {
    const std::string id = "run-" + uuid();
    J state = {{"instance_id", id}, {"world_id", "coast"}, {"generation", 1},
               {"tick", 60}, {"start_tick", 60}, {"counter", 60}, {"history_limit", 3},
               {"$b3d.raw.900", "00f0ff02"}, {"future", {{"note", "燈塔"}}}};
    commit(root, state);
    const auto original = load(root, id);
    require(original == state, "Optional field lost");
    const auto info = save_snapshot(root, state);
    const auto snapshot = info.at("snapshot_id").get<std::string>();
    require(save_snapshot(root, state) == info, "Snapshot not repeatable");
    const auto stable = read_snapshot(root, snapshot);
    require(stable == state, "Saved optional field lost");

    // Simulate an interruption *after* checking the new block on disk.
    state["tick"] = 61;
    state["counter"] = 61;
    commit(root, state);
    auto interruption = reject("EXECUTION_FAILED", [&] { save_snapshot(root, state, true); });
    auto unpublished = interruption.at("snapshot_id").get<std::string>();
    reject("NOT_FOUND", [&] { read_snapshot(root, unpublished); });
    require(read_snapshot(root, snapshot) == stable, "Unpublished block affected prior snapshot");

    // Corrupt a distinct copy, never the tested original.
    const auto copy = save_snapshot(root, state);
    const auto dir = root / "snapshots";
    const auto base = copy.at("digest").get<std::string>();
    const auto block = dir / (base + ".bin");
    const auto manifest = dir / (base + ".json");
    const auto bytes = read_file(block);
    atomic_write(block, bytes.substr(0, bytes.size() / 2));
    auto truncated = reject("EXECUTION_FAILED", [&] { read_snapshot(root, unpublished); });
    atomic_write(block, bytes);
    auto changed = copy;
    changed["tick"] = 999;
    atomic_write(manifest, changed.dump());
    auto changed_manifest = reject("EXECUTION_FAILED", [&] { read_snapshot(root, unpublished); });
    require(read_snapshot(root, snapshot) == stable, "Bad copy affected original");
    reject("INVALID_ARGUMENT", [&] { read_snapshot(root, "../bad"); });

    // A module change can replace a head at the same tick, never the past.
    state["generation"] = 2;
    commit(root, state);
    for (int n = 62; n <= 64; ++n) {
        state["tick"] = n;
        state["counter"] = n;
        commit(root, state);
        if (n == 63)
            require(history(root, id, 61).at("generation") == 2, "Wrong module boundary");
    }
    auto evicted = reject("NOT_FOUND", [&] { history(root, id, 61); });
    require(evicted.at("earliest_tick") == 62 && evicted.at("latest_tick") == 64,
            "Invalid history range");
    for (int n = 62; n <= 64; ++n)
        require(history(root, id, n).at("counter") == n, "Wrong ring slot");
    reject("REVISION_CONFLICT", [&] { commit(root, stable); });
    require(load(root, id) == state, "Stale writer changed head");
    auto fork = read_snapshot(root, snapshot);
    require(fork == stable, "Pinned snapshot evicted");
    fork["instance_id"] = "run-" + uuid();
    commit(root, fork);
    require(load(root, fork.at("instance_id").get<std::string>()) == fork, "Fork not independent");
    require(load(root, id) == state, "Fork changed parent");

    return {{"case", "M06-A06"}, {"manifest", info}, {"history", evicted},
            {"interrupted", interruption}, {"truncated", truncated},
            {"changed_manifest", changed_manifest}, {"read_back", read_snapshot(root, snapshot)}};
}
} // namespace

int main() {
    const auto root = std::filesystem::temp_directory_path() / ("b3d-store-" + uuid());
    try {
        require(std::filesystem::create_directory(root), "Temporary directory already exists");
        auto result = exercise(root);
        std::filesystem::remove_all(root);
        std::cout << result.dump() << '\n';
        return 0;
    } catch (const std::exception& e) {
        std::cerr << e.what() << " (evidence " << root << ")\n";
        return 1;
    }
}
