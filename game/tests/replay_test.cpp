#include "api.hpp"

#include <cassert>
#include <iostream>

using namespace b3d;

int main() {
    const auto root = std::filesystem::temp_directory_path() / ("b3d-replay-" + uuid());
    if (!std::filesystem::create_directory(root)) return 1;
    try {
        auto state = initial_state({{"fixture", "counter"}, {"seed", 17}});
        state.update({{"instance_id", "run-a"}, {"world_id", "coast"},
                      {"generation", 1}, {"revision", "rev-1"}, {"status", "running"}});
        commit(root, state);
        const auto snapshot = save_snapshot(root, state).at("snapshot_id");
        const auto transition = [&](const char* candidate) {
            auto plan = module_op(root, {{"operation", "game.module.plan"},
                                         {"parameters", {{"candidate", candidate}}}}, state);
            module_op(root, {{"operation", "game.module.apply"},
                             {"parameters", {{"plan_id", plan.at("plan_id")}}}}, state);
            commit(root, state);
        };
        // 同一 tick 保存的前綴長度不同，且下次套用鎖恰在有輸入的步之後。
        transition("counter.v2");
        const auto next_snapshot = save_snapshot(root, state).at("snapshot_id");
        J inputs = J::array();
        for (int i = 4; i >= 1; --i)
            inputs.push_back({{"tick", 1}, {"source", "player"}, {"sequence", i}, {"add", i}});
        state = b3d::advance(state, {{"inputs", inputs}, {"workers", 1}});
        commit(root, state);
        transition("counter.v1");
        state = b3d::advance(state, J::object());
        commit(root, state);
        J request = {{"targets", J::array({snapshot})},
                     {"parameters", {{"instance_id", "run-a"}, {"end_tick", 2}, {"workers", 4}}}};
        const auto result = replay(root, request);
        assert(result.at("passed") == true);
        assert(result.at("digest") == state_digest(state));
        assert(result.at("digests").size() == 3);
        request["targets"][0] = next_snapshot;
        request["parameters"]["workers"] = 1;
        assert(replay(root, request).at("digests") == result.at("digests"));
        assert(load(root, "run-a") == state);

        request["parameters"]["mode"] = "tolerance";
        try {
            (void)replay(root, request);
            assert(false);
        } catch (const Error& error) {
            assert(error.code == "INVALID_ARGUMENT");
        }
        request["parameters"]["abs_tol"] = 1e6;
        request["parameters"]["rel_tol"] = 1e6;
        // 即使容差很大，離散計數器差異也不能當作通過。
        state["counter"] = state.at("counter").get<std::int64_t>() + 1;
        commit(root, state);
        const auto changed = replay(root, request);
        assert(changed.at("passed") == false);
        assert(changed.at("first_divergence").at("tick") == 2);
        assert(changed.at("first_divergence").at("field") == "counter");
        assert(changed.at("external_dispatches") == 0);
        std::cout << result.dump() << '\n';
    } catch (const std::exception& e) {
        std::cerr << e.what() << '\n';
        std::filesystem::remove_all(root);
        return 1;
    }
    std::filesystem::remove_all(root);
}
