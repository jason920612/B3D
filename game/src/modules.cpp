#include "modules.hpp"
#include "platform.hpp"
#include "../plugins/abi.hpp"
#include "plugin_hashes.hpp"
#ifdef __linux__
#include "../linux/platform_dll.hpp"
#else
#include "platform_dll.hpp"
#endif
#include <array>
#include <limits>

namespace b3d {
namespace {
// Only these implementations may be loaded in the privileged native worker.
// This tiny registry has one provider slot and a single fixed core dependency.
struct Definition {
    const char* id;
    const char* file;
    const char* digest;
    uint32_t variant;
};
#ifdef __linux__
constexpr auto module_target = "linux-x64";
#define B3D_MODULE_SUFFIX ".so"
#else
constexpr auto module_target = "windows-x64";
#define B3D_MODULE_SUFFIX ".dll"
#endif
constexpr std::array definitions{
    Definition{"counter.v1","b3d_counter_v1" B3D_MODULE_SUFFIX,B3D_COUNTER_V1_SHA256,1},
    Definition{"counter.v2","b3d_counter_v2" B3D_MODULE_SUFFIX,B3D_COUNTER_V2_SHA256,2},
    Definition{"counter.bad","b3d_counter_bad" B3D_MODULE_SUFFIX,B3D_COUNTER_BAD_SHA256,0}
};
#undef B3D_MODULE_SUFFIX

const Definition& find_definition(const std::string& id) {
    for (auto& d : definitions) if (d.id == id) return d;
    throw Error("CAPABILITY_UNAVAILABLE", "No approved counter implementation", {{"candidate",id}});
}

J make_lock(const Definition& d, Tick generation) {
    return J{{"candidate",d.id},{"module_id","counter"},{"generation",generation},
        {"version",d.variant},{"build_id",std::string(d.id)+"@"+d.digest},
        {"digest",d.digest},{"abi",1},{"state_schema",1},{"core","b3d.m6"},
        {"target",module_target},{"provides",J::array({"b3d.counter/1"})},
        {"requires",J::array({"b3d.core/1"})},{"conflicts",J::array()},
        {"permissions",J::array({"counter.write"})},{"reload","tick_boundary"},
        {"scope","instance"},{"determinism","exact.int64"},{"migrations",J::array({"1->1"})},
        {"provenance","game/plugins/counter.cpp"},{"licenses",J::array({"project"})}};
}

void require_status(int32_t status, const char* stage) {
    if (status == B3D_OK) return;
    throw Error(status == B3D_NO_MEMORY ? "RESOURCE_EXHAUSTED" : "EXECUTION_FAILED",
                "Native counter operation rejected", {{"stage",stage},{"native_status",status}});
}

thread_local ModuleLease worker_cache;

Tick generation_of(const J& lock) {
    if (!lock.contains("generation") || !lock.at("generation").is_number_integer() ||
        (!lock.at("generation").is_number_unsigned() && lock.at("generation").get<int64_t>() < 0))
        throw Error("EXECUTION_FAILED", "Invalid module generation");
    return lock.at("generation").get<Tick>();
}
}

struct ModuleImage {
    J lock;
    VerifiedDll dll;
    B3DGameApi api{};
    ModuleImage(const Definition& d, const J& requested) :
        lock(requested), dll(d.file,d.digest) {
        const B3DGameHost host{};
        auto query = dll.lookup<B3DGameQuery>("b3d_game_query_v1");
        const auto rc = query(&host,&api);
        if (rc || api.size < sizeof(api) || api.major != host.major ||
            api.variant != d.variant || api.state_schema != 1 ||
            !(api.features & host.features & B3D_COUNTER_FEATURE) ||
            !api.create || !api.register_system || !api.load || !api.activate ||
            !api.step || !api.stop || !api.drain || !api.save || !api.unregister_system ||
            !api.destroy)
            throw Error("CAPABILITY_UNAVAILABLE", "Incompatible counter ABI",
                        {{"candidate",d.id},{"expected_major",host.major},
                         {"actual_major",api.major},{"status",rc}});
    }
};

ModuleLease borrow_module(const J& lock) {
    if (!lock.is_object() || !lock.contains("candidate") || !lock.at("candidate").is_string())
        throw Error("EXECUTION_FAILED","Invalid native module lock");
    const auto& d = find_definition(lock.at("candidate").get<std::string>());
    const auto expected = make_lock(d,generation_of(lock));
    for (const auto& [key,value] : expected.items()) {
        if (lock.contains(key) && lock.at(key) == value) continue;
        throw Error(key == "permissions" ? "PERMISSION_DENIED" : "CAPABILITY_UNAVAILABLE",
                    "Module lock differs from approved registry",
                    {{"candidate",d.id},{"field",key},{"required",value}});
    }
    if (lock.size() != expected.size())
        throw Error("EXECUTION_FAILED","Unexpected field in module lock");
    return std::make_shared<ModuleImage>(d,expected);
}

void validate_module(const J& lock) { (void)borrow_module(lock); }

J module_lock(const std::string& candidate) {
    J lock=make_lock(find_definition(candidate),0);
    validate_module(lock);
    return lock;
}

namespace {
// No persistent state is hidden in a handle. Export after draining each
// synchronous transaction. If a call fails destroy the private copy only.
class Transaction {
    const B3DGameApi& api_;
    void* handle_{};
    Tick generation_;
public:
    explicit Transaction(const ModuleImage& image) :
        api_(image.api), generation_(generation_of(image.lock)) {
        require_status(api_.create(generation_, &handle_), "create");
    }
    Transaction(const Transaction&) = delete;
    Transaction& operator=(const Transaction&) = delete;
    ~Transaction() { if (handle_) api_.destroy(handle_); }
    void start(int64_t value, uint32_t schema=1) {
        require_status(api_.register_system(handle_), "register");
        require_status(api_.load(handle_,schema,value), "migrate");
        require_status(api_.activate(handle_), "activate");
    }
    int64_t step(int64_t add) {
        int64_t out{};
        require_status(api_.step(handle_, generation_, add, &out), "step");
        return out;
    }
    int64_t finish() {
        require_status(api_.stop(handle_), "stop");
        require_status(api_.drain(handle_), "drain");
        int64_t out{};
        uint32_t schema{};
        require_status(api_.save(handle_, &schema, &out), "save");
        if (schema != 1) throw Error("EXECUTION_FAILED","Unexpected exported counter schema");
        require_status(api_.unregister_system(handle_), "unregister");
        return out;
    }
};

void verify_transfer(const ModuleImage& source, const ModuleImage& dest, int64_t value, bool fail) {
    Transaction old(source);
    old.start(value);
    const auto exported = old.finish();
    Transaction next(dest);
    next.start(exported, fail ? 2u : 1u);
    if (next.finish() != value) throw Error("EXECUTION_FAILED", "Counter migration changed state");
}

J make_plan(const J& state, const std::string& candidate, const ModuleLease& old) {
    auto generation = generation_of(old->lock);
    if (generation == UINT64_MAX) throw Error("RESOURCE_EXHAUSTED", "Module generation exhausted");
    auto next = borrow_module(make_lock(find_definition(candidate),generation+1));
    const auto counter = state.at("counter").get<int64_t>();
    verify_transfer(*old,*next,counter,false);
    const auto probe = checked_step(next,next->lock,0,0);
    if (probe != next->api.variant)
        throw Error("EXECUTION_FAILED","Candidate behavior mismatch");
    return J{{"instance_id",state.at("instance_id")},{"generation",state.at("generation")},
        {"revision",state.at("revision")},{"tick",state.at("tick")},
        {"state_hash",sha256(state.dump())},{"before_lock",old->lock},{"after_lock",next->lock},
        {"input_boundary",state.at("input_cursor")},{"event_cursor",state.at("event_cursor")},
        {"reload","module"},{"pause","tick_boundary"},{"lossy",false},{"state_bytes",sizeof(counter)},
        {"shadow",{{"value_after_one_step_from_zero",probe},{"external_dispatches",0}}}};
}
}

int64_t checked_step(const ModuleLease& lease, const J& current, int64_t value, int64_t add) {
    if (!lease || lease->lock != current)
        throw Error("REVISION_CONFLICT","Expired native callback", {{"field","module_lock"}});
    Transaction tx(*lease);
    tx.start(value);
    const auto result=tx.step(add);
    if (tx.finish() != result) throw Error("EXECUTION_FAILED","Counter export mismatch");
    return result;
}

int64_t module_step(const J& lock, int64_t value, int64_t add) {
    // One cached read lease per worker thread. The DLL remains mapped while
    // active, but its private handle never outlives this call.
    if (!worker_cache || worker_cache->lock != lock) worker_cache=borrow_module(lock);
    return checked_step(worker_cache,lock,value,add);
}

J module_op(const Path& root, const J& request, J& state) {
    const auto& params=request.at("parameters");
    const auto& op=request.at("operation");
    const auto old=borrow_module(state.at("module_lock"));
    if (op=="game.module.inspect") {
        J providers=J::array();
        for (const auto& d : definitions) {
            providers.push_back({{"candidate",d.id},{"file",d.file},{"digest",d.digest},
                {"abi",d.variant ? 1 : 2},{"present",file_exists(exe_path().parent_path()/d.file)}});
        }
        return {{"module_lock",old->lock},{"available",providers},
                {"module_switches",state.value("module_switches",J::array())}};
    }
    const auto field = [&](const char* key) {
        if (!params.contains(key) || !params.at(key).is_string() || params.at(key).empty())
            throw Error("INVALID_ARGUMENT","Expected module string",{{"field",key}});
        return params.at(key).get<std::string>();
    };
    auto file = [&](const std::string& id) { return root/"plans"/(sha256(id)+".json"); };
    if (op=="game.module.plan") {
        auto plan = make_plan(state,field("candidate"),old);
        auto bytes=plan.dump();
        const auto id="module-"+sha256(bytes);
        atomic_write(file(id),bytes);
        plan["plan_id"]=id;
        return plan;
    }
    if (op!="game.module.apply") throw Error("INVALID_ARGUMENT","Unknown module operation");
    if (params.contains("fail_migration") && !params.at("fail_migration").is_boolean())
        throw Error("INVALID_ARGUMENT","Expected boolean fail_migration");
    const auto id=field("plan_id");
    if (!file_exists(file(id))) throw Error("NOT_FOUND","Module plan unavailable",{{"plan_id",id}});
    const auto bytes=read_file(file(id));
    if (id != "module-"+sha256(bytes)) throw Error("EXECUTION_FAILED","Module plan digest mismatch");
    const auto plan=J::parse(bytes);
    if (plan.at("instance_id")!=state.at("instance_id") || plan.at("state_hash")!=sha256(state.dump()) ||
        plan.at("before_lock")!=old->lock || plan.at("tick")!=state.at("tick"))
        throw Error("REVISION_CONFLICT","Module plan expired",{{"plan_id",id},{"tick",state.at("tick")}});
    const auto& after=plan.at("after_lock");
    if (generation_of(old->lock)==UINT64_MAX ||
        generation_of(after)!=generation_of(old->lock)+1)
        throw Error("REVISION_CONFLICT","Invalid next module generation");
    auto next=borrow_module(after);
    verify_transfer(*old,*next,state.at("counter").get<int64_t>(),params.value("fail_migration",false));
    J change={{"tick",state.at("tick")},{"input_boundary",state.at("input_cursor")},
        {"event_cursor",state.at("event_cursor")},{"generation",generation_of(after)},
        {"before_lock",old->lock},{"after_lock",after}};
    J updated=state;
    updated["module_switches"].push_back(change);
    updated["module_lock"]=after;
    worker_cache.reset();
    state.swap(updated);
    return {{"plan_id",id},{"before_lock",old->lock},{"after_lock",after},
            {"module_lock",after},{"change",change},{"pending_writers",0}};
}
}
