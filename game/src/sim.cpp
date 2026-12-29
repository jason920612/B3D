#include "sim.hpp"

#include "ecs.hpp"
#include "graph.hpp"
#include "math.hpp"
#include "memory.hpp"

#include <algorithm>
#include <chrono>
#include <limits>
#include <numeric>
#include <utility>

namespace b3d {
namespace {
using Value = std::int64_t;
constexpr auto last_tick = std::numeric_limits<Tick>::max();

[[noreturn]] void invalid(const std::string& field, const std::string& reason) {
    throw Error("INVALID_ARGUMENT", reason, {{"field", field}});
}

Tick integer(const J& value, const std::string& field, bool positive = false) {
    if (!value.is_number_integer() ||
        (!value.is_number_unsigned() && value.get<Value>() < 0) ||
        (positive && value == 0))
        invalid(field, positive ? "Expected positive integer" : "Expected unsigned integer");
    return value.get<Tick>();
}

Value signed_integer(const J& value, const std::string& field) {
    if (!value.is_number_integer() ||
        (value.is_number_unsigned() && value.get<Tick>() > static_cast<Tick>(std::numeric_limits<Value>::max())))
        invalid(field, "Expected signed 64-bit integer");
    return value.get<Value>();
}

Value merge_delta(Value a, Value b) {
    if ((b > 0 && a > std::numeric_limits<Value>::max() - b) ||
        (b < 0 && a < std::numeric_limits<Value>::min() - b))
        throw Error("EXECUTION_FAILED", "Input sum overflow", {{"system", "intent"}});
    return a + b;
}

std::size_t worker_count(const J& p) {
    if (!p.contains("workers")) return 1;
    auto count = integer(p.at("workers"), "workers", true);
    if (count > 64) invalid("workers", "At most 64 workers per simulation");
    return static_cast<std::size_t>(count);
}

J normalize_input(const J& raw, std::size_t index, const J& entity) {
    const auto prefix = "inputs[" + std::to_string(index) + "]";
    if (!raw.is_object()) invalid(prefix, "Expected object");
    for (const auto& [key, value] : raw.items())
        if (key != "tick" && key != "source" && key != "sequence" &&
            key != "target" && key != "version" && key != "add")
            invalid(prefix + "." + key, "Unknown input field");
    for (auto key : {"tick", "source", "sequence", "add"})
        if (!raw.contains(key)) invalid(prefix + "." + key, "Missing input field");
    const auto& source = raw.at("source");
    if (!source.is_string() || source.get_ref<const std::string&>().empty())
        invalid(prefix + ".source", "Expected non-empty source ID");
    if (raw.contains("target") && raw.at("target") != entity)
        invalid(prefix + ".target", "Unknown entity");
    if (raw.contains("version") && integer(raw.at("version"), prefix + ".version") != 1)
        invalid(prefix + ".version", "Unsupported input version");
    return {{"tick", integer(raw.at("tick"), prefix + ".tick", true)},
            {"source", source}, {"sequence", integer(raw.at("sequence"), prefix + ".sequence")},
            {"target", entity}, {"version", 1},
            {"add", signed_integer(raw.at("add"), prefix + ".add")}};
}

std::string sequence_key(const J& input) {
    return std::to_string(input.at("sequence").get<Tick>());
}

void canonicalize_zero(J& value) {
    if (value.is_number_float() && value.get<double>() == 0.0) value = 0.0;
    if (value.is_structured()) for (auto& item : value) canonicalize_zero(item);
}
} // namespace

J initial_state(const J& p) {
    if (!p.is_object()) invalid("parameters", "Expected object");
    if (!p.contains("fixture") || p.contains("artifact_id"))
        invalid("fixture", "Expected counter fixture");
    if (p.at("fixture") != "counter")
        throw Error("CAPABILITY_UNAVAILABLE", "Unknown simulation fixture", {{"fixture", p.at("fixture")}});
    if (p.contains("module") && !p.at("module").is_string()) invalid("module", "Expected module ID");
    const auto seed = p.contains("seed") ? integer(p.at("seed"), "seed") : Tick{0};
    Tick num = 1, den = 60;
    if (p.contains("step")) {
        const auto& step = p.at("step");
        if (!step.is_object() || step.size() != 2 ||
            !step.contains("numerator") || !step.contains("denominator"))
            invalid("step", "Expected numerator and denominator");
        num = integer(step.at("numerator"), "step.numerator", true);
        den = integer(step.at("denominator"), "step.denominator", true);
        const auto divisor = std::gcd(num, den);
        num /= divisor;
        den /= divisor;
    }
    return {{"tick", 0}, {"counter", 0}, {"seed", seed},
            {"rng", stream_seed(seed, "counter", 0)}, {"entity_id", "counter"},
            {"step", {{"numerator", num}, {"denominator", den}}},
            {"origin", origin_snapshot()}, {"seen", J::object()}, {"input_cursor", 0},
            {"event_cursor", 0}, {"inputs", J::array()}, {"events", J::array()},
            {"module_lock", module_lock(p.value("module", "counter.v1"))},
            {"module_switches", J::array()}};
}

std::map<Tick, J> prepare_inputs(const J& state, const J& p, Tick ticks) {
    const auto start = integer(state.at("tick"), "tick");
    if (!ticks || ticks > last_tick - start) invalid("ticks", "Invalid tick interval");
    const auto stop = start + ticks;
    if (stop > last_tick / integer(state.at("step").at("numerator"), "step.numerator", true))
        invalid("ticks", "Simulation time overflow");
    if (p.contains("fail_tick")) {
        const auto failure = integer(p.at("fail_tick"), "fail_tick", true);
        if (failure <= start || failure > stop) invalid("fail_tick", "Outside step interval");
    }
    worker_count(p);
    if (!p.contains("inputs")) return {};
    const auto& inputs = p.at("inputs");
    if (!inputs.is_array()) invalid("inputs", "Expected array");
    const auto& accepted = state.at("seen");
    // 依來源與整數序號排序，同時偵測跨步重用。第二次分組保留步內順序。
    std::map<std::pair<std::string, Tick>, J> unique;
    for (std::size_t i = 0; i < inputs.size(); ++i) {
        auto input = normalize_input(inputs.at(i), i, state.at("entity_id"));
        auto source = input.at("source").get<std::string>();
        auto sequence = input.at("sequence").get<Tick>();
        const auto key = sequence_key(input);
        const auto conflict = [&] {
            throw Error("IDEMPOTENCY_CONFLICT", "Conflicting input sequence",
                        {{"source", source}, {"sequence", sequence}, {"index", i}});
        };
        if (accepted.contains(source) && accepted.at(source).contains(key)) {
            if (accepted.at(source).at(key) != input) conflict();
            continue;
        }
        const auto tick = input.at("tick").get<Tick>();
        if (tick <= start || tick > stop)
            invalid("inputs[" + std::to_string(i) + "].tick", "Outside step interval");
        auto [prior, inserted] = unique.try_emplace(std::pair{source, sequence}, std::move(input));
        if (!inserted && prior->second != input) conflict();
    }
    std::map<Tick, J> batches;
    for (auto& [key, input] : unique) {
        auto tick = input.at("tick").get<Tick>();
        batches[tick].push_back(std::move(input));
    }
    return batches;
}

J advance(const J& state, const J& p) try {
    using Clock = std::chrono::steady_clock;
    const auto started = Clock::now();
    const auto elapsed_ns = [](Clock::time_point begin) {
        return std::chrono::duration_cast<std::chrono::nanoseconds>(Clock::now() - begin).count();
    };
    const auto workers = worker_count(p);
    const auto current = integer(state.at("tick"), "tick");
    if (current == last_tick) invalid("tick", "Tick overflow");
    const auto tick = current + 1;
    if (tick > last_tick / integer(state.at("step").at("numerator"), "step.numerator", true))
        invalid("tick", "Simulation time overflow");
    const auto instance = state.value("instance_id", "local");
    const auto generation = state.value("generation", Tick{1});
    const auto entity = state.at("entity_id").get<std::string>();
    read_origin(state.at("origin"));
    // 暫存資料與 ECS 頁共用此步預算。工作者的整體配額由外層調度器管理。
    MemoryBudget budget(64 * 1024 * 1024);
    const auto count = p.contains("inputs") ? p.at("inputs").size() : 0;
    if (count > std::numeric_limits<std::size_t>::max() / sizeof(Value))
        throw Error("RESOURCE_EXHAUSTED", "Input allocation overflow");
    const auto scratch = budget.reserve(MemoryKind::Tick, instance, std::max<std::size_t>(1, count) * sizeof(Value));
    ecs::Registry registry(instance, generation, budget);
    auto handle = registry.counter(entity, signed_integer(state.at("counter"), "counter"));
    // 完整驗證後才把此副本交回提交者。失敗時只銷毀副本，原快照不變。
    J next = state;
    J system_ns = J::object();
    Value delta = 0;
    counter_schedule().run(workers, [&](std::string_view system, std::size_t) {
        const auto entered = Clock::now();
        if (system == "input") {
            J batch = J::array();
            if (count) {
                auto by_tick = prepare_inputs(state, {{"inputs", p.at("inputs")}}, 1);
                if (auto found = by_tick.find(tick); found != by_tick.end())
                    batch = std::move(found->second);
            } else if (p.contains("inputs") && !p.at("inputs").is_array()) {
                invalid("inputs", "Expected array");
            }
            auto cursor = integer(state.at("input_cursor"), "input_cursor");
            if (batch.size() > last_tick - cursor)
                throw Error("EXECUTION_FAILED", "Input cursor overflow");
            for (const auto& input : batch)
                next["seen"][input.at("source").get<std::string>()][sequence_key(input)] = input;
            next["input_cursor"] = cursor + batch.size();
            next["inputs"] = std::move(batch);
        } else if (system == "intent") {
            const auto& batch = next.at("inputs");
            delta = fixed_map_reduce<Value>(batch.size(), workers, [&](std::size_t i) {
                return batch.at(i).at("add").get<Value>();
            }, merge_delta, 0);
        } else if (system == "physics") {
            // counter 不含物理元件，保留階段邊界。
        } else if (system == "counter") {
            const auto value = module_step(state.at("module_lock"), registry.read_counter(handle), delta);
            registry.set_counter(handle, value);
            next["counter"] = registry.read_counter(handle);
            next["tick"] = tick;
            // 無號整數依 2^64 取模，亂數流只由已提交位置推進。
            next["rng"] = integer(state.at("rng"), "rng") * 6364136223846793005ULL + 1442695040888963407ULL;
            const auto cursor = integer(state.at("event_cursor"), "event_cursor");
            if (cursor == last_tick) throw Error("EXECUTION_FAILED", "Event cursor overflow");
            next["event_cursor"] = cursor + 1;
            next["events"] = J::array({{{"instance_id", instance}, {"generation", generation},
                {"tick", tick}, {"system", "counter"}, {"target", entity},
                {"type", "counter.changed"}, {"version", 1}, {"sequence", cursor + 1},
                {"counter", value}, {"add", delta}}});
        } else if (system == "validate") {
            if (registry.id(handle) != entity || next.at("counter") != registry.read_counter(handle))
                throw Error("EXECUTION_FAILED", "Counter component mismatch", {{"tick", tick}});
            if (p.contains("fail_tick") && integer(p.at("fail_tick"), "fail_tick", true) == tick)
                throw Error("EXECUTION_FAILED", "Injected counter failure",
                            {{"tick", tick}, {"system", "counter"}, {"phase", "validate"}});
        } else {
            throw Error("EXECUTION_FAILED", "Unexpected counter system", {{"system", system}});
        }
        system_ns[std::string(system)] = elapsed_ns(entered);
    });
    // 取樣點為完成驗證、尚未歸還 ECS 與暫存頁。只記本步帳本，不含宿主與磁碟提交。
    const auto duration = elapsed_ns(started);
    const auto memory = budget.stats();
    next["metrics"] = {
        {"tick_ns", duration}, {"system_ns", std::move(system_ns)},
        {"memory", {{"limit_bytes", memory.limit_bytes}, {"used_bytes", memory.used_bytes},
                    {"peak_bytes", memory.peak_bytes}, {"wait_ns", memory.wait_ns},
                    {"rejections", memory.rejections},
                    {"instance_bytes", memory.by_kind[static_cast<std::size_t>(MemoryKind::Instance)]},
                    {"tick_bytes", memory.by_kind[static_cast<std::size_t>(MemoryKind::Tick)]}}}};
    return next;
} catch (const MemoryLimit& e) {
    throw Error("RESOURCE_EXHAUSTED", e.what(),
                {{"requested_bytes", e.requested_bytes}, {"available_bytes", e.available_bytes}});
}

J authoritative(const J& state) {
    // nlohmann::json 的物件按鍵排序。陣列保留提交順序，包含輸入和事件。
    J result = J::object();
    for (auto key : {"tick", "counter", "seed", "rng", "entity_id", "step", "origin",
                     "seen", "input_cursor", "event_cursor", "inputs", "events",
                     "module_lock", "module_switches"})
        result[key] = state.at(key);
    for (auto& event : result.at("events")) {
        event.erase("instance_id");
        event.erase("generation");
    }
    canonicalize_zero(result);
    return result;
}

std::string state_digest(const J& state) {
    return sha256(authoritative(state).dump());
}

} // namespace b3d
