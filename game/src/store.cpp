#include "store.hpp"
#include "codec.hpp"
#include "platform.hpp"

#include <algorithm>
#include <optional>

namespace b3d {
namespace {
Tick natural(const J& value, const char* field) {
    if (!(value.is_number_unsigned() ||
          (value.is_number_integer() && value.get<std::int64_t>() >= 0))) {
        throw Error("EXECUTION_FAILED", "Invalid snapshot integer", {{"field", field}});
    }
    return value.get<Tick>();
}

Tick limit_of(const J& state) {
    if (!state.contains("history_limit")) return default_history_limit;
    auto n = natural(state.at("history_limit"), "history_limit");
    if (!n) throw Error("INVALID_ARGUMENT", "history_limit must be positive");
    return n;
}

Tick start_of(const J& state) {
    return state.contains("start_tick") ? natural(state.at("start_tick"), "start_tick") : 0;
}

void check_state(const J& state, const std::string& id, std::optional<Tick> tick = {}) {
    if (!state.is_object() || id.empty() || !state.contains("instance_id") ||
        state.at("instance_id") != id || !state.contains("world_id") ||
        !state.at("world_id").is_string() || state.at("world_id") == "" ||
        !state.contains("generation") || !state.contains("tick")) {
        throw Error("EXECUTION_FAILED", "Incomplete or mismatched stored identity",
                    {{"instance_id", id}});
    }
    natural(state.at("generation"), "generation");
    auto at = natural(state.at("tick"), "tick");
    if ((tick && *tick != at) || start_of(state) > at)
        throw Error("EXECUTION_FAILED", "Stored tick is inconsistent",
                    {{"instance_id", id}, {"tick", at}});
    limit_of(state);
}

Path instance_dir(const Path& root, const std::string& id) {
    if (id.empty()) throw Error("INVALID_ARGUMENT", "Empty instance ID");
    // Do not let case folding, reserved device names, or separators alias instances.
    return root / "instances" / sha256(id);
}

Path slot(const Path& dir, Tick tick, Tick limit) {
    return dir / "history" / (std::to_string(tick % limit) + ".bin");
}

J fetch_head(const Path& dir, const std::string& id) {
    auto path = dir / "head.bin";
    if (!file_exists(path))
        throw Error("NOT_FOUND", "Unknown runtime instance", {{"instance_id", id}});
    auto state = decode(read_file(path, max_block_bytes));
    check_state(state, id);
    return state;
}

// A manifest is small, deterministic and fully derivable from the verified data.
J manifest(const J& state, const std::string& digest, std::size_t length) {
    return {{"format", 1}, {"snapshot_id", "snap-" + digest}, {"digest", digest},
            {"bytes", length}, {"world_id", state.at("world_id")},
            {"instance_id", state.at("instance_id")}, {"generation", state.at("generation")},
            {"tick", state.at("tick")}};
}

std::string snapshot_digest(const std::string& id) {
    if (id.size() != 69 || !id.starts_with("snap-") ||
        id.find_first_not_of("0123456789abcdef", 5) != std::string::npos)
        throw Error("INVALID_ARGUMENT", "Malformed snapshot ID");
    return id.substr(5);
}

J verified_block(const Path& block, const std::string& digest, const std::string& expected_manifest) {
    if (!file_exists(block))
        throw Error("EXECUTION_FAILED", "Missing snapshot block", {{"digest", digest}});
    auto bytes = read_file(block, max_block_bytes);
    if (sha256(bytes) != digest)
        throw Error("EXECUTION_FAILED", "Corrupt snapshot block", {{"digest", digest}});
    auto state = decode(bytes);
    check_state(state, state.value("instance_id", ""));
    if (manifest(state, digest, bytes.size()).dump() != expected_manifest)
        throw Error("EXECUTION_FAILED", "Snapshot manifest mismatch",
                    {{"snapshot_id", "snap-" + digest}});
    return state;
}
} // namespace

Tick earliest_tick(const J& state) {
    const auto tick = natural(state.at("tick"), "tick");
    const auto back = limit_of(state) - 1;
    return std::max(start_of(state), tick > back ? tick - back : Tick{0});
}

void commit(const Path& root, const J& state) {
    const auto id = state.value("instance_id", "");
    check_state(state, id);
    const auto dir = instance_dir(root, id);
    const auto path = dir / "head.bin";
    const auto bytes = encode(state);
    // The caller owns the logical writer lease. This shorter lock protects
    // readers (including replay in another process) from ring slot reuse.
    FileLock lock(dir / "history.lock");
    if (file_exists(path)) {
        auto previous = read_file(path, max_block_bytes);
        auto old = decode(previous);
        check_state(old, id);
        const auto before = old.at("tick").get<Tick>();
        const auto after = state.at("tick").get<Tick>();
        const auto limit = limit_of(state);
        if (after < before || after - before > 1 || limit != limit_of(old) ||
            start_of(state) != start_of(old) || state.at("world_id") != old.at("world_id") ||
            state.at("generation").get<Tick>() < old.at("generation").get<Tick>()) {
            throw Error("REVISION_CONFLICT", "Inconsistent instance transition",
                        {{"instance_id", id}, {"tick", before}, {"requested_tick", after}});
        }
        // N % limit may only replace N - limit, already outside the *old*
        // readable window. A crash here leaves the previous head fully usable.
        // Same-tick module changes and stops replace only the current head.
        if (after > before && limit > 1) atomic_write(slot(dir, before, limit), previous);
    } else if (state.at("tick").get<Tick>() != start_of(state)) {
        throw Error("REVISION_CONFLICT", "First commit must match start_tick");
    }
    atomic_write(path, bytes);
}

J load(const Path& root, const std::string& instance) {
    const auto dir = instance_dir(root, instance);
    if (!file_exists(dir / "head.bin"))
        throw Error("NOT_FOUND", "Unknown runtime instance", {{"instance_id", instance}});
    FileLock lock(dir / "history.lock");
    return fetch_head(dir, instance);
}

J history(const Path& root, const std::string& instance, Tick tick) {
    const auto dir = instance_dir(root, instance);
    if (!file_exists(dir / "head.bin"))
        throw Error("NOT_FOUND", "Unknown runtime instance", {{"instance_id", instance}});
    FileLock lock(dir / "history.lock");
    auto head = fetch_head(dir, instance);
    const auto end = head.at("tick").get<Tick>();
    const auto first = earliest_tick(head);
    if (tick == end) return head;
    if (tick < first || tick > end)
        throw Error("NOT_FOUND", "Tick outside retained history",
                    {{"instance_id", instance}, {"tick", tick},
                     {"earliest_tick", first}, {"latest_tick", end}});
    const auto path = slot(dir, tick, limit_of(head));
    if (!file_exists(path))
        throw Error("EXECUTION_FAILED", "Committed history block missing",
                    {{"instance_id", instance}, {"tick", tick}});
    auto prior = decode(read_file(path, max_block_bytes));
    check_state(prior, instance, tick);
    return prior;
}

J save_snapshot(const Path& root, const J& state) {
    return save_snapshot(root, state, false);
}

J save_snapshot(const Path& root, const J& state, bool interrupt_before_publish) {
    check_state(state, state.value("instance_id", ""));
    const auto bytes = encode(state);
    const auto digest = sha256(bytes);
    const auto info = manifest(state, digest, bytes.size());
    const auto text = info.dump();
    if (text.size() > 64 * 1024)
        throw Error("RESOURCE_EXHAUSTED", "Snapshot manifest too large");
    const auto dir = root / "snapshots";
    const auto block = dir / (digest + ".bin");
    const auto index = dir / (digest + ".json");
    FileLock lock(dir / (digest + ".lock"));
    if (file_exists(index)) {
        // A repeated save can reuse only a previously verified publication.
        read_snapshot(root, info.at("snapshot_id").get<std::string>());
        return info;
    }
    // An orphan block after a process crash has no readers. It is safe to
    // rewrite from the known state before attempting publication again.
    atomic_write(block, bytes);
    verified_block(block, digest, text);
    if (interrupt_before_publish) {
        remove_file(block);
        throw Error("EXECUTION_FAILED", "Snapshot interrupted before publication",
                    {{"snapshot_id", info.at("snapshot_id")}, {"stage", "before_publish"}});
    }
    atomic_write(index, text);
    return info;
}

J read_snapshot(const Path& root, const std::string& snapshot) {
    const auto digest = snapshot_digest(snapshot);
    const auto dir = root / "snapshots";
    const auto index = dir / (digest + ".json");
    if (!file_exists(index))
        throw Error("NOT_FOUND", "Snapshot not published", {{"snapshot_id", snapshot}});
    const auto text = read_file(index, 64 * 1024);
    return verified_block(dir / (digest + ".bin"), digest, text);
}
} // namespace b3d
