#include "play/bot.hpp"
#include <cassert>
#include <cmath>
#include <numbers>

using b3d::J;
using b3d::play::bot_actions;

namespace {
J observed() {
    // No position, global entity list or mutable session is available to this policy.
    return {{"stage", "accepted"}, {"driving", false}, {"grounded", true},
            {"target", ""}, {"marker", {{"id", "warehouse_door"}, {"distance", 3.0}, {"bearing", 0.0}}}};
}
bool has(const J& actions, const char* id, const J& expected) {
    for (const auto& a : actions)
        if (a.at("action") == id && a.at("value") == expected) return true;
    return false;
}
void failed_approach() {
    auto observation = observed();
    J policy = {{"stall_ticks", 25}, {"max_retries", 2}};
    int reversals = 0;
    for (int step = 0; step <= 75; ++step) {
        const auto actions = bot_actions(policy, observation);
        if (has(actions, "move", {0., -1.})) ++reversals;
    }
    assert(reversals == 30 && policy.at("failed") && policy.at("reason") == "no_progress");
    assert(policy.at("steps") == 76 && bot_actions(policy, observation).empty());
    policy = {{"max_ticks", 1}};
    assert(!bot_actions(policy, observation).empty());
    assert(bot_actions(policy, observation).empty() && policy.at("reason") == "tick_budget");
}
void interaction() {
    auto o = observed();
    J policy = J::object();
    o["blocked"] = true;
    assert(has(bot_actions(policy, o), "jump", true));
    o["blocked"] = false;
    o["marker"]["distance"] = 0.5;
    o["target"] = "warehouse_door";
    assert(has(bot_actions(policy, o), "ui", "pickup"));
    assert(has(bot_actions(policy, o), "interact", true));
    o["marker"]["id"] = "fuse";
    o["target"] = "fuse";
    assert(bot_actions(policy, o).empty()); // Release between two key presses.
    assert(has(bot_actions(policy, o), "interact", true));
    o["stage"] = "repairing";
    o["repair_ticks"] = 118;
    assert(has(bot_actions(policy, o), "ui", "cancel"));
    auto resumed = J::parse(policy.dump());
    assert(bot_actions(resumed, o).empty());
}
void vehicle() {
    auto o = observed();
    J policy = J::object();
    o["driving"] = true;
    o["stage"] = "completed";
    o["speed_mps"] = 0.0;
    o["marker"] = {{"id", "harbor"}, {"distance", 600.0}, {"bearing", std::numbers::pi}};
    assert(has(bot_actions(policy, o), "drive", -1.0));
    o["speed_mps"] = -14.0;
    o["marker"]["distance"] = 30.0;
    assert(has(bot_actions(policy, o), "brake", 1.0));
    o["speed_mps"] = 0.0;
    o["marker"]["distance"] = 0.4;
    assert(has(bot_actions(policy, o), "interact", true));
    o.update({{"driving", false}, {"returned", true}, {"beacon", true}, {"rewards", 1}, {"fuses", 0}});
    auto invalid = policy;
    assert(bot_actions(policy, o).empty() && policy.at("done"));
    o["rewards"] = 2;
    assert(bot_actions(invalid, o).empty() && invalid.at("reason") == "invalid_reward_state");
}
}
int main() {
    failed_approach();
    interaction();
    vehicle();
}
