#include "sim.hpp"

#include <cassert>
#include <iostream>
#include <limits>

using namespace b3d;

namespace {
template<class Fn>
void rejected(const std::string& code, Fn operation) {
    try {
        operation();
    } catch (const Error& e) {
        assert(e.code == code);
        return;
    }
    assert(false);
}

J input(Tick tick, const char* source, Tick sequence, std::int64_t add) {
    return {{"tick", tick}, {"source", source}, {"sequence", sequence}, {"add", add}};
}
}

int main() {
    const J config = {{"fixture", "counter"}, {"seed", 19},
                      {"step", {{"numerator", 2}, {"denominator", 120}}}};
    auto original = initial_state(config);
    original["instance_id"] = "test-a";
    assert(original.at("step").at("denominator") == 60);
    assert(original.at("step").at("numerator") == 1);
    auto fork = original;
    fork["instance_id"] = "test-b";
    fork["generation"] = 2;
    fork["origin"]["offset_m"][1] = -0.0;
    assert(state_digest(fork) == state_digest(original));

    auto a = input(1, "a", 4, 9), b = input(1, "b", 1, 5), c = input(1, "a", 11, -1);
    auto batches = prepare_inputs(original, {{"inputs", {c, b, a, b, input(3, "b", 2, 7)}}}, 3);
    assert(batches.size() == 2 && batches.at(1).size() == 3);
    assert(batches.at(1).at(0).at("sequence") == 4);
    assert(batches.at(1).at(1).at("sequence") == 11);
    const auto digest = state_digest(original);
    rejected("EXECUTION_FAILED", [&] {
        b3d::advance(original, {{"inputs", batches.at(1)}, {"fail_tick", 1}});
    });
    assert(state_digest(original) == digest);
    const auto first = b3d::advance(original, {{"inputs", {a, b, c, c}}, {"workers", 1}});
    const auto second = b3d::advance(fork, {{"inputs", {c, b, a}}, {"workers", 3}});
    assert(first.at("counter") == 14 && first.at("input_cursor") == 3);
    assert(first.at("event_cursor") == 1 && first.at("events").at(0).at("instance_id") == "test-a");
    assert(state_digest(first) == state_digest(second));
    const auto& metrics = first.at("metrics");
    const auto& memory = metrics.at("memory");
    // Temporary storage is reserved on receipt. Only three of four records
    // survive deduplication, but peak input capacity must include the repeat.
    assert(memory.at("tick_bytes") == 4 * sizeof(std::int64_t));
    assert(second.at("metrics").at("memory").at("tick_bytes") == 3 * sizeof(std::int64_t));
    assert(memory.at("instance_bytes") > 0 && memory.at("used_bytes") > 0);
    assert(memory.at("peak_bytes") >= memory.at("used_bytes"));
    assert(memory.at("limit_bytes") >= memory.at("peak_bytes"));
    std::int64_t systems_ns = 0;
    for (auto key : {"input", "intent", "physics", "counter", "validate"}) {
        auto ns = metrics.at("system_ns").at(key).get<std::int64_t>();
        assert(ns >= 0);
        systems_ns += ns;
    }
    assert(metrics.at("tick_ns") >= systems_ns);
    auto retimed = first;
    retimed.erase("metrics");
    assert(state_digest(first) == state_digest(retimed));
    assert(b3d::advance(first, {{"inputs", {a}}}).at("counter") == 15);
    rejected("IDEMPOTENCY_CONFLICT", [&] {
        prepare_inputs(original, {{"inputs", {a, input(2, "a", 4, 7)}}}, 2);
    });
    rejected("IDEMPOTENCY_CONFLICT", [&] {
        b3d::advance(first, {{"inputs", {input(2, "a", 4, 9)}}});
    });
    rejected("INVALID_ARGUMENT", [&] {
        b3d::advance(first, {{"inputs", {input(1, "late", 1, 1)}}});
    });
    rejected("INVALID_ARGUMENT", [&] {
        auto bad = a;
        bad["add"] = 1.5;
        b3d::advance(original, {{"inputs", {bad}}});
    });
    rejected("EXECUTION_FAILED", [&] {
        b3d::advance(original, {{"inputs", {a, input(1, "z", 1, std::numeric_limits<std::int64_t>::max())}}});
    });
    rejected("INVALID_ARGUMENT", [&] {
        auto exhausted = original;
        exhausted["step"]["numerator"] = std::numeric_limits<Tick>::max();
        prepare_inputs(exhausted, J::object(), 2);
    });
    assert(state_digest(original) == digest);
    std::cout << "counter serial and parallel digest " << state_digest(first) << '\n';
}
