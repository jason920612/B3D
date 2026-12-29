#include "api.hpp"
#include "modules.hpp"
#include "platform.hpp"
#include "process.hpp"
#include "sim.hpp"

#include <cmath>

namespace b3d {
namespace {
[[noreturn]] void invalid(const char* field) {
    throw Error("INVALID_ARGUMENT", "Invalid replay parameter", {{"field", field}});
}

std::string id(const J& p, const char* key) {
    if (!p.contains(key) || !p.at(key).is_string()) invalid(key);
    auto value = p.at(key).get<std::string>();
    if (value.empty()) invalid(key);
    return value;
}

Tick integer(const J& p, const char* key) {
    if (!p.contains(key) || !p.at(key).is_number_integer() ||
        (!p.at(key).is_number_unsigned() && p.at(key).get<std::int64_t>() < 0))
        invalid(key);
    return p.at(key).get<Tick>();
}

std::string comparison_mode(const J& p) {
    if (p.contains("mode") && !p.at("mode").is_string()) invalid("mode");
    const auto mode = p.value("mode", "exact");
    if (mode != "exact" && mode != "tolerance") invalid("mode");
    for (auto key : {"abs_tol", "rel_tol"}) {
        if (mode == "exact" && !p.contains(key)) continue;
        if (!p.contains(key) || !p.at(key).is_number() ||
            !std::isfinite(p.at(key).get<double>()) || p.at(key) < 0)
            invalid(key);
    }
    // counter 的數值是整數。原點和格長即使以浮點表示也屬設定，
    // 不可套用數值容差，故此版本兩種模式皆逐步精確比較。
    return mode;
}

// 切換發生在已提交的邊界，不能將下一步結束時的鎖預先套到該步。
// 同一 tick 可有多筆切換，快照已收錄的前綴不可重播第二次。
void apply_switches(J& current, const J& recorded) {
    if (!recorded.contains("module_switches")) return;
    const auto& log = recorded.at("module_switches");
    const auto tick = current.at("tick").get<Tick>();
    const auto begin = current.contains("module_switches")
        ? current.at("module_switches").size() : 0;
    if (!log.is_array() || begin > log.size())
        throw Error("EXECUTION_FAILED", "Invalid module history", {{"tick", tick}});
    for (auto i = begin; i < log.size(); ++i) {
        const auto& change = log.at(i);
        if (change.at("tick") != tick ||
            change.at("before_lock") != current.at("module_lock") ||
            change.at("input_boundary") != current.at("input_cursor") ||
            change.at("event_cursor") != current.at("event_cursor"))
            throw Error("EXECUTION_FAILED", "Module history does not match replay boundary",
                        {{"tick", tick}, {"switch_index", i}});
        validate_module(change.at("after_lock"));
        current["module_lock"] = change.at("after_lock");
        current["module_switches"].push_back(change);
    }
}

J divergence(const J& expected, const J& actual) {
    const auto left = authoritative(expected);
    const auto right = authoritative(actual);
    const auto diff = J::diff(left, right);
    // 先指明玩家能觀察到的結果，再考慮游標、紀錄或其他差異。
    std::string field;
    if (expected.at("counter") != actual.at("counter")) field = "/counter";
    else if (!diff.empty()) field = diff.front().at("path").get<std::string>();
    else throw Error("EXECUTION_FAILED", "Digest mismatch without field difference",
                     {{"tick", expected.at("tick")}});
    const J::json_pointer path(field);
    return {{"tick", expected.at("tick")}, {"system", "counter"},
            {"entity_id", expected.at("entity_id")}, {"field", field.substr(1)},
            {"expected", left.contains(path) ? left.at(path) : J(nullptr)},
            {"actual", right.contains(path) ? right.at(path) : J(nullptr)}};
}
} // namespace

J replay(const Path& root, const J& request) {
    const auto& p = request.at("parameters");
    const auto snapshot = request.at("targets").at(0).get<std::string>();
    const auto source = id(p, "instance_id");
    const auto log_id = p.contains("compare_instance_id") ? id(p, "compare_instance_id") : source;
    const auto end = integer(p, "end_tick");
    const auto workers = p.contains("workers") ? integer(p, "workers") : 1;
    if (workers == 0 || workers > 64) invalid("workers");
    const auto mode = comparison_mode(p);
    auto current = read_snapshot(root, snapshot);
    const auto start = current.at("tick").get<Tick>();
    if (end < start) invalid("end_tick");
    validate_module(current.at("module_lock"));

    J digests = J::array();
    J first = nullptr;
    // 僅從日誌讀出輸入及切換決策。每步都由相同的原生系統重新求值，
    // 保留在私有副本，不提交狀態、派發效果或修改任何一條時間線。
    for (Tick tick = start; ; ++tick) {
        validate_lease(request);
        if (cancellation_requested(root, request))
            throw Error("CANCELLED", "Replay cancelled", {{"tick", tick}});
        const auto reference = history(root, source, tick);
        const auto branch = log_id != source ? history(root, log_id, tick) : J(nullptr);
        const auto& recorded = log_id != source ? branch : reference;
        for (auto key : {"world_id", "revision", "step", "seed", "entity_id"}) {
            if (reference.at(key) != current.at(key) || recorded.at(key) != current.at(key))
                throw Error("REVISION_CONFLICT", "Incompatible replay inputs",
                            {{"field", key}, {"tick", tick}});
        }
        if (tick != start)
            current = b3d::advance(current, {{"inputs", recorded.at("inputs")}, {"workers", workers}});
        apply_switches(current, recorded);
        auto expected = state_digest(reference);
        auto actual = state_digest(current);
        if (log_id != source && state_digest(recorded) != actual)
            throw Error("EXECUTION_FAILED", "Comparison log diverges from its own replay",
                        divergence(recorded, current));
        const bool match = expected == actual;
        if (!match && first.is_null()) first = divergence(reference, current);
        digests.push_back({{"tick", tick}, {"expected", expected},
                           {"actual", actual}, {"match", match}});
        if (tick == end) break;
    }
    return {{"instance_id", source}, {"snapshot_id", snapshot}, {"log_instance_id", log_id},
            {"start_tick", start}, {"end_tick", end}, {"tick", end}, {"mode", mode},
            {"workers", workers}, {"counter", current.at("counter")},
            {"digest", digests.back().at("actual")}, {"passed", first.is_null()},
            {"first_divergence", std::move(first)}, {"digests", std::move(digests)},
            {"external_dispatches", 0}};
}
} // namespace b3d
