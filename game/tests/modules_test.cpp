#include "api.hpp"
#include "modules.hpp"

#include <iostream>
#include <limits>
#include <memory>
#include <utility>

namespace {
using namespace b3d;

void require(bool ok, const char* message) {
    if (!ok) throw std::runtime_error(message);
}

struct PlanDirectory {
    const Path root = std::filesystem::temp_directory_path() / ("b3d-modules-" + uuid());
    PlanDirectory() {
        require(std::filesystem::create_directory(root), "Could not isolate test plans");
    }
    ~PlanDirectory() {
        std::error_code ec;
        std::filesystem::remove_all(root, ec);
    }
};

template<class Op>
void rejected(J& report, const char* name, Op action, std::string_view code) {
    try {
        action();
    } catch (const Error& e) {
        report["rejections"][name] = {
            {"code", e.code}, {"message", e.what()}, {"details", e.details}
        };
        require(code == e.code, "Wrong rejection reason");
        return;
    }
    throw std::runtime_error(std::string("Expected rejection for ") + name);
}

J instance(const char* id, const J& lock) {
    return {{"instance_id", id}, {"world_id", "coast"}, {"generation", 1u},
            {"tick", 60u}, {"counter", 60}, {"revision", "counter-v1"}, {"status", "running"},
            {"input_cursor", 4u}, {"event_cursor", 60u}, {"module_lock", lock}};
}

void run(J& report) {
    PlanDirectory directory;
    const auto v1 = module_lock();
    const auto v2 = module_lock("counter.v2");
    auto first = instance("alpha", v1);
    auto second = instance("beta", v2);
    const auto original = first;
    const auto other = second;
    const auto call = [&](J& state, const char* verb, J params) {
        J request = {{"protocol", "1.0"}, {"request_id", uuid()},
                     {"workspace", "coast"}, {"branch", "main"},
                     {"operation", std::string("game.module.") + verb},
                     {"targets", J::array({state.at("instance_id")})},
                     {"parameters", std::move(params)}};
        return module_op(directory.root, request, state);
    };

    require(v1 != v2 && module_step(v1, 60) == 61 && module_step(v2, 60) == 62,
            "Native implementations must produce distinct results");
    report["before_lock"] = v1;
    report["before_digest"] = sha256(first.dump());
    report["instance_id"] = first.at("instance_id");
    report["tick"] = first.at("tick");
    report["other_instance"] = second.at("instance_id");
    report["other_digest"] = sha256(second.dump());
    report["inspection"] = call(first, "inspect", J::object());

    rejected(report, "abi", [] { validate_module(module_lock("counter.bad")); },
             "CAPABILITY_UNAVAILABLE");
    rejected(report, "unknown", [] { (void)module_lock("counter.unknown"); },
             "CAPABILITY_UNAVAILABLE");
    rejected(report, "overflow", [&] {
        (void)module_step(v1, std::numeric_limits<std::int64_t>::max());
    }, "EXECUTION_FAILED");
    for (const auto& [name, replacement] : J::object_t{
             {"state_schema", 99u}, {"permissions", J::array({"filesystem.write"})},
             {"requires", J::array({"unavailable"})}, {"digest", std::string(64, '0')}}) {
        auto incompatible = v1;
        incompatible[name] = replacement;
        rejected(report, name.c_str(), [&] { validate_module(incompatible); },
                 name == "permissions" ? "PERMISSION_DENIED" : "CAPABILITY_UNAVAILABLE");
    }

    const auto plan = [&] { return call(first, "plan", {{"candidate", "counter.v2"}}); };
    const auto failed_plan = plan();
    rejected(report, "migration", [&] {
        call(first, "apply", {{"plan_id", failed_plan.at("plan_id")}, {"fail_migration", true}});
    }, "EXECUTION_FAILED");
    require(report.at("rejections").at("migration").at("details").at("stage") == "migrate",
            "Migration failure did not reach the native candidate");
    require(first == original && second == other, "Failed preparation mutated live state");

    auto lease = borrow_module(v1);
    std::weak_ptr<const ModuleImage> old_image = lease;
    require(checked_step(lease, v1, 60, 7) == 68, "Original lease is not callable");
    const auto pending = plan();
    require(first == original, "Planning changed live state");
    report["shadow"] = pending.at("shadow");
    require(pending.at("shadow").at("external_dispatches") == 0 &&
            pending.at("shadow").at("value_after_one_step_from_zero") == 2,
            "Unexpected candidate probe");
    rejected(report, "wrong_instance", [&] {
        call(second, "apply", {{"plan_id", pending.at("plan_id")}});
    }, "REVISION_CONFLICT");
    require(second == other, "Foreign plan changed another world");
    const auto applied = call(first, "apply", {{"plan_id", pending.at("plan_id")}});
    rejected(report, "superseded_plan", [&] {
        call(first, "apply", {{"plan_id", pending.at("plan_id")}});
    }, "REVISION_CONFLICT");
    const auto& active = first.at("module_lock");
    require(applied.at("before_lock") == v1 && applied.at("after_lock") == active &&
            active.at("candidate") == "counter.v2" && active.at("generation") == 1u,
            "Switch did not publish one complete lock");
    require(first.at("counter") == 60 && first.at("tick") == 60 &&
            first.at("input_cursor") == original.at("input_cursor") &&
            first.at("event_cursor") == original.at("event_cursor") &&
            module_step(active, 60, 7) == 69, "Migration dropped or duplicated an input");
    const auto& log = first.at("module_switches");
    require(log.size() == 1 && log.front().at("input_boundary") == first.at("input_cursor") &&
            log.front().at("event_cursor") == first.at("event_cursor") &&
            log.front().at("after_lock") == active && log.front().at("before_lock") == v1,
            "Unreplayable switch record");
    require(!old_image.expired(), "Image released with outstanding reader");
    rejected(report, "stale_callback", [&] {
        (void)checked_step(lease, active, 60, 7);
    }, "REVISION_CONFLICT");
    lease.reset();
    require(old_image.expired(), "Retired image leaked after last reader");
    require(second == other && module_step(second.at("module_lock"), 60) == 62,
            "Peer instance no longer usable");
    require(module_step(original.at("module_lock"), 60) == 61, "Rollback image unavailable");
    report["after_lock"] = active;
    report["after_digest"] = sha256(first.dump());
    report["event_cursor"] = first.at("event_cursor");
    report["input_cursor"] = first.at("input_cursor");
    report["outstanding_leases"] = old_image.use_count();
    report["switches"] = log;
}
} // namespace

int main() {
    b3d::J report = {{"case", "M06-A07"}, {"ok", false}};
    try {
        run(report);
        report["ok"] = true;
    } catch (const std::exception& e) {
        report["error"] = e.what();
    }
    std::cout << report.dump() << '\n';
    return report.at("ok").get<bool>() ? 0 : 1;
}
