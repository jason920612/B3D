#include "bot.hpp"
#include <algorithm>
#include <cmath>
#include <numbers>

namespace b3d::play {
namespace {
J action(const char* name, const J& value) {
    return {{"action", name}, {"value", value}};
}

J finish(J& bot, bool success, const char* reason) {
    bot["status"] = success ? "completed" : "failed";
    bot["reason"] = reason;
    bot["done"] = success;
    bot["failed"] = !success;
    return J::array();
}

// The dock route is inferred from observable progress, including after a save
// reload. All waypoints use ordinary look/move actions and the M9 walker.
bool dock_leg(const J& observation, std::string& goal, double& distance, double& bearing) {
    const int phase = observation.contains("effects") ? observation.at("effects").value("stage", 0) : 0;
    const auto& p = observation.at("position_m");
    const double x = p[0], y = p[1], yaw = observation.at("yaw_rad");
    constexpr double half_pi = std::numbers::pi / 2;
    auto aim = [&](const char* leg, double remaining, double heading) {
        goal = leg;
        distance = remaining;
        bearing = std::remainder(heading - yaw, 4 * half_pi);
        return true;
    };
    if (observation.at("stage") == "accepted" && phase <= 1 && goal == "warehouse_door") {
        // Pass south of the low barrier. The broken gate leaves a 1 m gap
        // centred at y=29. The aisle between gate and warehouse is 0.8 m wide.
        if (!phase && x < -10.5 && y > 29.001) return aim("dock/south", y - 29., -half_pi);
        if (x < -7.501) return aim("dock/gate", -7.5 - x, 0.);
        if (y < 31.999) return aim("dock/aisle", 32. - y, half_pi);
    }
    // The car becomes selectable before reaching the tank. Wait for the
    // actual buoy signal instead of completing the route by proximity alone.
    if (observation.at("stage") == "equipped" && phase >= 2 && phase < 5 && goal == "car")
        return aim("dock/tank", std::max(0., -3.05 - x), 0.);
    return false;
}

// The coastal road runs straight through both parking areas. Keep the same
// vehicle heading on the way back. Bearing is relative to the front axle.
J drive(double distance, double bearing, double speed) {
    const double direction = std::cos(bearing) < 0 ? -1.0 : 1.0;
    const double error = std::atan2(direction * std::sin(bearing), direction * std::cos(bearing));
    if (distance < 0.5 && std::abs(speed) < 0.1)
        return J::array({action("interact", true)});

    // Leave some headroom below wet-road braking performance. A small dead
    // band permits coasting at cruise speed without tapping both pedals.
    const double limit = std::min(18.0, std::sqrt(2 * 2.8 * std::max(0.0, distance - 0.3)));
    const double along = direction * speed;
    if (distance < 0.5 || along < -0.1 || along > limit)
        return J::array({action("brake", 1.0)});
    const double steering = std::clamp(direction * 1.5 * error, -1.0, 1.0);
    return J::array({action("steer", steering), action("drive", along < limit - 0.1 ? direction : 0.0)});
}
}

J bot_actions(J& bot, const J& observation) {
    if (bot.value("done", false) || bot.value("failed", false)) return J::array();
    const auto stage = observation.at("stage").get<std::string>();
    const bool driving = observation.at("driving");
    if (stage == "completed" && !driving && observation.value("returned", false)) {
        const bool valid = observation.at("beacon") && observation.at("rewards") == 1 &&
                           observation.at("fuses") == 0;
        return finish(bot, valid, valid ? "returned" : "invalid_reward_state");
    }
    const int steps = bot.value("steps", 0);
    if (steps >= bot.value("max_ticks", 36000)) return finish(bot, false, "tick_budget");
    bot["steps"] = steps + 1;
    bot["status"] = "running";
    const bool dock = observation.value("dock_showcase", false);
    if (dock && observation.at("tick") < 90 && stage == "available") return J::array();
    if (observation.value("dialogue", false)) return J::array({action("ui", "accept")});
    if (stage == "repairing") {
        // Interrupt t+119 exactly once. Wait for the second attempt to commit.
        if (!bot.value("cancelled", false) && observation.at("repair_ticks") == 118) {
            bot["cancelled"] = true;
            return J::array({action("ui", "cancel")});
        }
        return J::array();
    }
    const auto& marker = observation.at("marker");
    auto id = marker.at("id").get<std::string>();
    double distance = marker.at("distance");
    double bearing = marker.at("bearing");
    const bool detour = dock && !driving && dock_leg(observation, id, distance, bearing);
    const auto goal = stage + "/" + id;
    if (goal != bot.value("goal", "")) {
        bot["goal"] = goal;
        bot["retries"] = 0;
        bot["recover"] = 0;
        bot["best"] = distance;
        bot["progress"] = steps;
    }
    if (distance < bot.at("best").get<double>() - 0.05) {
        bot["best"] = distance;
        bot["progress"] = steps;
    }
    // Keep the best distance across retries. Retracing a failed approach
    // does not extend the deadline indefinitely.
    if (steps - bot.at("progress").get<int>() >= bot.value("stall_ticks", 150)) {
        const int attempts = bot.at("retries");
        if (attempts >= bot.value("max_retries", 3)) return finish(bot, false, "no_progress");
        bot["retries"] = attempts + 1;
        bot["progress"] = steps;
        bot["recover"] = 15;
    }
    if (const int remaining = bot.at("recover"); remaining > 0) {
        bot["recover"] = remaining - 1;
        return J::array({driving ? action("brake", 1.0) : action("move", {0.0, -1.0})});
    }
    if (driving) return drive(distance, bearing, observation.at("speed_mps"));
    const bool grounded = observation.at("grounded");
    const bool blocked = observation.value("blocked", false);
    if (std::abs(bearing) > (detour ? 1e-9 : 0.005))
        return J::array({action("look", {std::clamp(bearing, -0.06, 0.06), 0.0})});
    if (detour) {
        if (distance <= .001) return J::array();
        return J::array({action("move", {0., std::min(1., distance * 60. / 4.)})});
    }

    const bool facing = !id.empty() && observation.at("target") == id;
    // Release and press again after collecting the fuse, before heading to the car.
    if (id == "car" && stage == "equipped" && bot.value("probe_after_pickup", false)) {
        if (steps == bot.value("last_interact", -2) + 1) return J::array();
        bot["probe_after_pickup"] = false;
        bot["last_interact"] = steps;
        return J::array({action("interact", true)});
    }
    if (id == "warehouse_door" && !bot.value("pickup_probe", false)) {
        if (grounded && (distance <= 0.55 || (blocked && facing))) {
            bot["pickup_probe"] = true;
            return J::array({action("ui", "pickup")});
        }
    } else if (grounded && facing) {
        if (id == "panel") return J::array({action("ability", "repair")});
        // Interact is edge triggered. Leave a released sample between taps.
        if (steps == bot.value("last_interact", -2) + 1) return J::array();
        if (id == "fuse") bot["probe_after_pickup"] = true;
        bot["last_interact"] = steps;
        return J::array({action("interact", true)});
    }
    J actions = J::array({action("move", {0.0, 1.0})});
    if (id == "warehouse_door" && blocked && grounded && !facing)
        actions.push_back(action("jump", true));
    return actions;
}
}
