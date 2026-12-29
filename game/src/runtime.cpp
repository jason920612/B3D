#include "api.hpp"
#include "graph.hpp"
#include "modules.hpp"
#include "platform.hpp"
#include "process.hpp"
#include "sim.hpp"
#include "store.hpp"

#include <algorithm>
#include <chrono>
#include <limits>
#include <optional>
#include <thread>

namespace b3d {
namespace {
using Names = std::initializer_list<std::string_view>;

[[noreturn]] void invalid(std::string_view field) {
    throw Error("INVALID_ARGUMENT", "Invalid or missing runtime field", {{"field", field}});
}

Tick number(const J& object, std::string_view field, bool positive = false) {
    const auto it = object.find(field);
    if (it == object.end() || !it->is_number_integer() ||
        (!it->is_number_unsigned() && it->get<std::int64_t>() < 0) ||
        (positive && it->get<Tick>() == 0)) invalid(field);
    return it->get<Tick>();
}

std::string identifier(const J& value, std::string_view field) {
    if (!value.is_string() || value.get_ref<const std::string&>().empty()) invalid(field);
    const auto& id = value.get_ref<const std::string&>();
    // 世界 ID 可為 UTF-8。所有外部 ID 都以摘要定位檔案，不拼接到路徑。
    if (id == "." || id == ".." || id.find_first_of("/\\") != std::string::npos ||
        id.find('\0') != std::string::npos)
        invalid(field);
    return id;
}

void check_fields(std::string_view op, const J& p) {
    auto allow = [&](Names fields, bool instance = true) {
        for (const auto& [key, value] : p.items()) {
            if (instance && (key == "expected_tick" || key == "expected_generation")) continue;
            if (std::find(fields.begin(), fields.end(), key) == fields.end())
                throw Error("INVALID_ARGUMENT", "Unknown parameter", {{"field",key},{"schema",op}});
        }
    };
    if (!p.is_object()) invalid("parameters");
    if (op == "game.runtime.create") {
        allow({"fixture","artifact_id","module","seed","step","history_limit"}, false);
        if (p.contains("artifact_id") == p.contains("fixture")) invalid("fixture");
        if (p.contains("artifact_id"))
            throw Error("CAPABILITY_UNAVAILABLE","Compiled game assets require M8");
        if (p.contains("history_limit")) number(p,"history_limit",true);
    } else if (op == "game.runtime.step") {
        allow({"ticks","inputs","fail_tick","workers","realtime","catchup_budget"});
        number(p,"ticks",true);
        number(p,"expected_tick");
        if (p.contains("workers") && number(p,"workers",true) > 64) invalid("workers");
        if (p.contains("realtime") && !p.at("realtime").is_boolean()) invalid("realtime");
        if (p.contains("catchup_budget")) {
            if (!p.value("realtime",false)) invalid("catchup_budget");
            number(p,"catchup_budget",true);
        }
    } else if (op == "game.runtime.inspect") {
        allow({"tick","include"});
        if (p.contains("include")) {
            if (!p.at("include").is_array()) invalid("include");
            for (const auto& item : p.at("include"))
                if (item != "state" && item != "events" && item != "inputs" && item != "metrics")
                    invalid("include");
        }
    } else if (op == "game.runtime.stop" || op == "game.module.inspect") allow({});
    else if (op == "game.snapshot.save") {
        allow({"tick","interrupt"});
        if (p.contains("interrupt") && !p.at("interrupt").is_boolean()) invalid("interrupt");
    } else if (op == "game.snapshot.restore") allow({},false);
    else if (op == "game.module.plan") allow({"candidate"});
    else if (op == "game.module.apply") allow({"plan_id","fail_migration"});
    else if (op == "game.replay.verify") {
        allow({"instance_id","end_tick","compare_instance_id","workers","mode","abs_tol","rel_tol"},false);
        if (!p.contains("instance_id")) invalid("instance_id");
        if (p.contains("compare_instance_id")) identifier(p.at("compare_instance_id"),"compare_instance_id");
    } else throw Error("INVALID_ARGUMENT","Unknown operation",{{"schema",op}});
}

void checkpoint(const Path& root, const J& request) {
    validate_lease(request);
    if (cancellation_requested(root,request)) throw Error("CANCELLED","Cancelled before commit");
}

void match_revision(const J& request, const J& state) {
    const auto& p = request.at("parameters");
    if ((request.contains("base_revision") && request.at("base_revision") != state.at("revision")) ||
        (p.contains("expected_tick") && number(p,"expected_tick") != state.at("tick")) ||
        (p.contains("expected_generation") && number(p,"expected_generation") != state.at("generation"))) {
        throw Error("REVISION_CONFLICT","Instance changed",{{"instance_id",state.at("instance_id")},
            {"tick",state.at("tick")},{"generation",state.at("generation")},{"revision",state.at("revision")}});
    }
}

J summary(const J& state) {
    J out = {{"digest",state_digest(state)}};
    for (const auto field : {"instance_id","world_id","generation","revision","tick","counter",
                            "event_cursor","status","module_lock","step","parent_instance_id",
                            "parent_generation","fork_tick"})
        if (state.contains(field)) out[field] = state.at(field);
    return out;
}

// 一個目標只有一個寫入者。先登記即將發布的實例，再把收據跟狀態一起提交。
// 工作者若在提交和回覆之間終止，下一位持鎖者先補發收據，避免重複建立或步進。
class Receipt {
    const Path& root;
    Path pending;
    std::string key, fingerprint;
    bool armed = false;

    Path path(const std::string& hash) const { return root/"receipts"/(hash+".json"); }

    void reconcile() {
        if (!file_exists(pending)) return;
        const auto prior = J::parse(read_file(pending));
        const auto instance = identifier(prior.at("instance_id"),"instance_id");
        J state;
        try { state = load(root,instance); }
        catch (const Error& e) { if (e.code != "NOT_FOUND") throw; }
        if (state.contains("_request") && state.at("_request").at("token") == prior.at("token")) {
            const auto& record = state.at("_request");
            const auto hash = identifier(record.at("key"),"key");
            if (hash.size()!=64 || hash.find_first_not_of("0123456789abcdef")!=std::string::npos)
                throw Error("EXECUTION_FAILED","Invalid receipt key");
            const auto file = path(hash);
            if (!file_exists(file)) atomic_write(file,record.dump());
        }
        remove_file(pending);
    }

public:
    Receipt(const Path& dir, const J& r, const std::string& id)
        : root(dir), pending(dir/"pending"/(sha256(id)+".json")) {
        reconcile();
        const auto options = r.value("options",J::object());
        if (options.contains("idempotency_key")) {
            const auto& token = options.at("idempotency_key");
            if (!token.is_string() || token == "") invalid("idempotency_key");
            key = sha256(J::array({id,token}).dump());
            fingerprint = sha256(J::array({r.at("operation"),r.at("parameters"),
                                           r.value("base_revision",J(nullptr))}).dump());
        }
    }

    J cached() const {
        if (key.empty() || !file_exists(path(key))) return nullptr;
        const auto record = J::parse(read_file(path(key)));
        if (record.at("fingerprint") != fingerprint)
            throw Error("IDEMPOTENCY_CONFLICT","Key already used with different parameters");
        if (record.contains("error")) {
            const auto& e = record.at("error");
            throw Error(e.at("code").get<std::string>(),e.at("message").get<std::string>(),e.at("details"));
        }
        return record.at("item");
    }

    void publish(const J& request, J& state, const J& payload) {
        state.erase("_request");
        if (!key.empty()) {
            if (!armed) {
                atomic_write(pending,J({{"instance_id",state.at("instance_id")},{"token",key}}).dump());
                armed = true;
            }
            state["_request"] = payload;
            state["_request"].update({{"key",key},{"token",key},{"fingerprint",fingerprint}});
        }
        checkpoint(root,request);
        commit(root,state);
    }

    void finish(J record) const {
        if (key.empty()) return;
        record["fingerprint"] = fingerprint;
        atomic_write(path(key),record.dump());
        if (armed) remove_file(pending);
    }

    bool enabled() const { return !key.empty(); }
};

J progress(const J& state, Tick start, Tick end) {
    const Tick last = state.at("tick").get<Tick>();
    return {{"instance_id",state.at("instance_id")},{"from_tick",start},{"to_tick",last},
            {"last_tick",last},{"committed",last-start},{"remaining",end-last}};
}

// 只保存啟用期間的累積時間和已扣步數。從同一有理步長重算時，
// 整步欠額及不足一步的餘數都能還原，兩次請求之間不會累計時間。
class Pacer {
    using Clock = std::chrono::steady_clock;
    RealtimeClock clock;
    Clock::time_point start;
    Tick previous_ns = 0, completed = 0, budget, burst = 0, peak = 0, yields = 0;

    Tick elapsed() const {
        const auto ns = std::chrono::duration_cast<std::chrono::nanoseconds>(Clock::now()-start).count();
        if (std::numeric_limits<Tick>::max()-previous_ns < static_cast<Tick>(ns))
            throw Error("RESOURCE_EXHAUSTED","Realtime duration overflow");
        return previous_ns + static_cast<Tick>(ns);
    }
public:
    Pacer(const J& state,const J& p)
        : clock(number(state.at("step"),"numerator",true),number(state.at("step"),"denominator",true),0),
          budget(p.value("catchup_budget",Tick{4})) {
        if (state.contains("realtime")) {
            previous_ns = number(state.at("realtime"),"active_ns");
            completed = number(state.at("realtime"),"committed_ticks");
            if (clock.poll(previous_ns,completed).ready != completed)
                throw Error("EXECUTION_FAILED","Inconsistent realtime history");
            clock.commit(completed);
        }
        start = Clock::now();
    }

    void await_tick(const Path& root, const J& request) {
        while (!clock.poll(elapsed(),1).ready) {
            burst = 0;
            std::this_thread::sleep_for(std::chrono::milliseconds(1));
            checkpoint(root,request);
        }
    }

    void stage(J& candidate) {
        const Tick ns = elapsed();
        const Tick lag = clock.poll(ns,1).debt;
        peak = std::max(peak,lag);
        if (++burst == budget) {
            if (lag) {
                std::this_thread::yield();
                ++yields;
            }
            burst = 0;
        }
        candidate["realtime"] = {{"catchup_budget",budget},{"active_ns",ns},
            {"committed_ticks",completed+1},{"lag_ticks",lag},{"peak_lag_ticks",peak},{"yields",yields}};
        candidate["metrics"]["realtime"] = candidate.at("realtime");
    }

    void committed() {
        clock.commit(1);
        ++completed;
    }
};

J step(const Path& root, const J& request, J& state, Receipt& receipt) {
    const auto& p = request.at("parameters");
    const auto start = number(state,"tick");
    const auto ticks = number(p,"ticks",true);
    if (ticks > std::numeric_limits<Tick>::max() - start) invalid("ticks");
    const Tick end = start + ticks;
    auto batches = prepare_inputs(state,p,ticks);
    std::optional<Pacer> pacing;
    if (p.value("realtime",false)) {
        try { pacing.emplace(state,p); }
        catch (const std::overflow_error&) { invalid("step"); }
    }
    J frame = J::object();
    for (const auto field : {"workers","fail_tick"})
        if (p.contains(field)) frame[field] = p.at(field);
    J result;
    for (Tick done = 0; done < ticks; ++done) {
        const auto next = start + done + 1;
        try {
            checkpoint(root,request);
            frame["inputs"] = batches.contains(next) ? std::move(batches.at(next)) : J::array();
            try { if (pacing) pacing->await_tick(root,request); }
            catch (const std::overflow_error&) { throw Error("RESOURCE_EXHAUSTED","Realtime debt overflow"); }
            auto candidate = b3d::advance(state,frame);
            try { if (pacing) pacing->stage(candidate); }
            catch (const std::overflow_error&) { throw Error("RESOURCE_EXHAUSTED","Realtime debt overflow"); }
            J marker;
            if (next == end) {
                result = summary(candidate);
                result.update(progress(candidate,start,end));
                if (pacing) result["realtime"] = candidate.at("realtime");
                marker = {{"item",result}};
            } else if (receipt.enabled()) {
                marker = {{"error",{{"code","WORKER_LOST"},{"message","Interrupted after commit"},
                                    {"details",progress(candidate,start,end)}}}};
            }
            receipt.publish(request,candidate,marker);
            if (pacing) pacing->committed();
            state = std::move(candidate);
        } catch (Error& e) {
            e.details.update(progress(state,start,end));
            e.details["failed_tick"] = next;
            if (done) receipt.finish({{"error",{{"code",e.code},{"message",e.what()},{"details",e.details}}}});
            throw;
        }
        if ((done+1)%64 == 0) std::this_thread::yield();
    }
    return result;
}

J inspect(const J& state, const J& params, Tick first, Tick last) {
    auto out = summary(state);
    out["earliest_tick"] = first;
    out["latest_tick"] = last;
    for (const auto& key : params.value("include",J::array({"state"}))) {
        const auto name = key.get<std::string>();
        if (name == "state") {
            out["state"] = state;
            out["state"].erase("_request");
        } else if (name == "metrics") out["metrics"] = state.value("metrics",J::object());
        else out[name] = state.value(name,J::array());
    }
    return out;
}

J run(const Path& root, const J& request, const std::string& target, Receipt& receipt) {
    const auto op = request.at("operation").get<std::string>();
    const auto& p = request.at("parameters");
    if (op == "game.runtime.create" || op == "game.snapshot.restore") {
        J state;
        if (op == "game.runtime.create") {
            state = initial_state(p);
            state["world_id"] = target;
            state["generation"] = 1;
            state["revision"] = "counter-v1";
            state["history_limit"] = p.value("history_limit",default_history_limit);
        } else {
            state = read_snapshot(root,target);
            validate_module(state.at("module_lock"));
            state["parent_instance_id"] = state.at("instance_id");
            state["parent_generation"] = state.at("generation");
            state["fork_tick"] = state.at("tick");
            const auto generation = number(state,"generation",true);
            if (generation == std::numeric_limits<Tick>::max())
                throw Error("RESOURCE_EXHAUSTED","Generation exhausted");
            state["generation"] = generation+1;
        }
        state["instance_id"] = "run-"+uuid();
        state["workspace"] = request.value("workspace","");
        state["branch"] = request.value("branch","main");
        state["status"] = "running";
        state["start_tick"] = state.at("tick");
        match_revision(request,state);
        auto result = summary(state);
        receipt.publish(request,state,{{"item",result}});
        return result;
    }
    if (op == "game.replay.verify") {
        if (request.contains("base_revision")) match_revision(request,read_snapshot(root,target));
        return replay(root,request);
    }
    auto state = load(root,target);
    match_revision(request,state);
    if (op == "game.runtime.inspect" || op == "game.snapshot.save") {
        const Tick last = number(state,"tick");
        const auto first = earliest_tick(state);
        if (p.contains("tick") && number(p,"tick") != last)
            state = history(root,target,number(p,"tick"));
        if (op == "game.runtime.inspect") return inspect(state,p,first,last);
        checkpoint(root,request);
        return save_snapshot(root,state,p.value("interrupt",false));
    }
    if (op == "game.runtime.stop") {
        state["status"] = "stopped";
        auto result = summary(state);
        result["earliest_tick"] = earliest_tick(state);
        result["latest_tick"] = state.at("tick");
        result["pending_reclaims"] = 0;
        receipt.publish(request,state,{{"item",result}});
        return result;
    }
    if (state.at("status") != "running" && op != "game.module.inspect")
        throw Error("REVISION_CONFLICT","Instance is stopped",{{"instance_id",target},{"tick",state.at("tick")}});
    if (op == "game.runtime.step") return step(root,request,state,receipt);
    if (op == "game.module.apply") {
        checkpoint(root,request);
        const auto saved = save_snapshot(root,state);
        auto result = module_op(root,request,state);
        result["rollback_snapshot_id"] = saved.at("snapshot_id");
        result.update(summary(state));
        receipt.publish(request,state,{{"item",result}});
        return result;
    }
    return module_op(root,request,state);
}
} // namespace

J execute_one(const Path& root,const J& request) {
    checkpoint(root,request);
    const auto& targets = request.at("targets");
    if (!targets.is_array() || targets.size()!=1) invalid("targets");
    const auto target = identifier(targets.front(),"target");
    const auto op = request.at("operation").get<std::string>();
    const auto& p = request.at("parameters");
    check_fields(op,p);
    // 重播同時固定來源日誌及快照目標的冪等收據。固定順序可防止交叉等待。
    auto first = sha256(target);
    auto second = op == "game.replay.verify" ? sha256(identifier(p.at("instance_id"),"instance_id")) : first;
    if (second < first) std::swap(first,second);
    FileLock guard(root/"locks"/(first+".lock"));
    std::optional<FileLock> extra;
    if (second != first) extra.emplace(root/"locks"/(second+".lock"));
    checkpoint(root,request);
    Receipt receipt(root,request,target);
    if (auto cached = receipt.cached(); !cached.is_null()) return cached;
    auto item = run(root,request,target,receipt);
    receipt.finish({{"item",item}});
    return item;
}
} // namespace b3d
