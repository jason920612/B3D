#include "queue.hpp"
#include "memory.hpp"
#include "platform.hpp"
#include <algorithm>
#include <chrono>
#include <condition_variable>
#include <limits>
#include <mutex>
#include <set>
#include <thread>

namespace b3d::queue {
namespace {
using Clock = std::chrono::steady_clock;
using Size = std::uint64_t;
constexpr auto max_size = std::numeric_limits<Size>::max();

[[noreturn]] void invalid(const std::string& field) {
    throw Error("INVALID_ARGUMENT", "Invalid scheduling field", {{"field", field}});
}

void check_keys(const J& object, std::initializer_list<std::string_view> keys, const std::string& field) {
    if (!object.is_object()) invalid(field);
    for (const auto& [key, value] : object.items())
        if (std::find(keys.begin(), keys.end(), key) == keys.end()) invalid(field + "." + key);
}

Size number(const J& obj, const char* key, Size fallback, Size upper = max_size) {
    if (!obj.contains(key)) return fallback;
    const auto& n = obj.at(key);
    if (!n.is_number_integer() || n <= 0 || n.get<Size>() > upper)
        invalid(std::string("scheduler.") + key);
    return n.get<Size>();
}

struct Resources {
    Size cpu, ram, disk;
    bool fits(const Resources& available) const {
        return cpu <= available.cpu && ram <= available.ram && disk <= available.disk;
    }
    J shortage(const Resources& capacity) const {
        return {{"cpu_slots", cpu - std::min(cpu, capacity.cpu)},
                {"memory_bytes", ram - std::min(ram, capacity.ram)},
                {"storage_bytes", disk - std::min(disk, capacity.disk)}};
    }
};

struct Job {
    Size index;
    std::string target;
    Resources demand;
    Size weight;
    Size skipped = 0;
};

Resources estimate(const J& req) {
    // M6 counter 的每個工作程序預留基本工作集及歷史寫入空間。
    // 這是派送時的估算，與工作程序內部實測的配置峰值分開記錄。
    Size ticks = 0;
    const auto& params = req.at("parameters");
    if (req.at("operation") == "game.runtime.step" && params.contains("ticks")) {
        const auto& value = params.at("ticks");
        if (!value.is_number_integer() || value <= 0) invalid("parameters.ticks");
        ticks = value.get<Size>();
    }
    const auto storage = ticks > (max_size - 65536) / 8192 ? max_size : 65536 + 8192 * ticks;
    return {1, 16 * 1024 * 1024, storage};
}

J failure(std::string code, std::string message, J details) {
    const bool retryable = code == "RESOURCE_EXHAUSTED" || code == "WORKER_LOST";
    return {{"error", {{"code", std::move(code)}, {"message", std::move(message)},
                       {"retryable", retryable}, {"details", std::move(details)}}}};
}
} // namespace

J run(const Path& root, const J& request, const Worker& worker) {
    const auto epoch = Clock::now();
    auto now = [&] { return std::chrono::duration_cast<std::chrono::microseconds>(Clock::now() - epoch).count(); };
    const auto& targets = request.at("targets");
    if (!targets.is_array() || targets.empty()) throw Error("EMPTY_TARGET", "No targets");
    std::set<std::string> ids, cancelled;
    for (const auto& item : targets) {
        if (!item.is_string() || item.get_ref<const std::string&>().empty() ||
            !ids.insert(item.get_ref<const std::string&>()).second) invalid("targets");
    }
    auto single = request;
    single.erase("targets");
    const J policy = single.at("parameters").value("scheduler", J::object());
    single.at("parameters").erase("scheduler");
    check_keys(policy, {"slots","page_size","memory_bytes","storage_bytes","timeout_ms",
                        "cancel","demands"}, "scheduler");
    const Resources capacity{number(policy, "slots", 2), number(policy, "memory_bytes", 268435456),
                             number(policy, "storage_bytes", 1073741824)};
    const Size page_size = number(policy, "page_size", 64);
    const Size timeout_ms = number(policy, "timeout_ms", 120000, 4294967294);
    if (policy.contains("cancel")) {
        if (!policy.at("cancel").is_array()) invalid("scheduler.cancel");
        for (const auto& key : policy.at("cancel")) {
            if (!key.is_string() || !ids.contains(key.get_ref<const std::string&>()) ||
                !cancelled.insert(key.get_ref<const std::string&>()).second) invalid("scheduler.cancel");
        }
    }
    // 全批檢查結構後才准許第一筆寫入，避免晚頁的錯字造成部分提交。
    const auto base = estimate(single);
    const J demands = policy.value("demands", J::object());
    if (!demands.is_object()) invalid("scheduler.demands");
    auto make_job = [&](Size i) {
        const auto id = targets.at(i).get<std::string>();
        const auto obj = demands.value(id, J::object());
        return Job{i, id, {number(obj, "cpu_slots", base.cpu), number(obj, "memory_bytes", base.ram),
                           number(obj, "storage_bytes", base.disk)}, number(obj, "weight", 1, 64)};
    };
    for (const auto& [id, obj] : demands.items()) {
        if (!ids.contains(id)) invalid("scheduler.demands." + id);
        check_keys(obj, {"cpu_slots","memory_bytes","storage_bytes","weight"}, "scheduler.demands." + id);
    }
    for (Size i = 0; i < targets.size(); ++i) if (demands.contains(targets.at(i).get<std::string>())) make_job(i);

    std::mutex mutex;
    std::condition_variable changed;
    std::exception_ptr fatal;
    MemoryBudget memory(capacity.ram);
    Resources free = capacity;
    Size cursor = 0, pages = 0, peak_pending = 0, peak_cpu = 0, peak_disk = 0;
    Size completed = 0, failed = 0, aborted = 0, waited = 0;
    std::vector<Job> ready;
    std::vector<J> results(targets.size()), timeline(targets.size());
    auto finish = [&](const Job& job, J result, J entry) {
        const auto index = job.index;
        const bool error = result.contains("error");
        const auto code = error ? result.at("error").at("code").get<std::string>() : "succeeded";
        if (!error) ++completed;
        else if (code == "CANCELLED") ++aborted;
        else ++failed;
        entry["status"] = code;
        entry["end_us"] = now();
        entry["target"] = job.target;
        entry["page"] = index / page_size;
        const auto& info = error ? result.at("error").at("details") : result;
        if (info.contains("worker_pid")) entry["worker_pid"] = info.at("worker_pid");
        timeline[index] = std::move(entry);
        result["target"] = job.target;
        results[index] = std::move(result);
    };
    auto expand = [&] {
        while (ready.empty() && cursor < targets.size()) {
            ++pages;
            const Size end = cursor + std::min<Size>(page_size, targets.size() - cursor);
            for (; cursor < end; ++cursor) {
                auto job = make_job(cursor);
                if (cancelled.contains(job.target)) {
                    finish(job, failure("CANCELLED", "Cancelled before dispatch", {{"phase","queued"}}),
                           {{"start_us",nullptr}});
                } else if (!job.demand.fits(capacity)) {
                    finish(job, failure("RESOURCE_EXHAUSTED", "Demand exceeds scheduling budget",
                                        {{"shortage",job.demand.shortage(capacity)}}), {{"start_us",nullptr}});
                } else ready.push_back(std::move(job));
            }
            peak_pending = std::max<Size>(peak_pending, ready.size());
        }
    };
    auto consume = [&] {
        try {
            std::unique_lock lock(mutex);
            while (!fatal) {
                expand();
                if (ready.empty()) break;
                if (cancellation_requested(root, single)) {
                    for (const auto& job : ready)
                        finish(job, failure("CANCELLED", "Cancelled before dispatch", {{"phase","queued"}}),
                               {{"start_us",nullptr}});
                    ready.clear();
                    continue;
                }
                // 依權重與被略過的次數排優先序；久候大工作優先保留下一輪資源。
                auto best = ready.end();
                for (auto it = ready.begin(); it != ready.end(); ++it) {
                    if (!it->demand.fits(free) && it->skipped < 8) continue;
                    if (best == ready.end() || it->weight + it->skipped > best->weight + best->skipped)
                        best = it;
                }
                if (best == ready.end() || !best->demand.fits(free)) {
                    ++waited;
                    const auto begin = Clock::now();
                    changed.wait(lock);
                    auto ns = std::chrono::duration_cast<std::chrono::nanoseconds>(Clock::now() - begin).count();
                    memory.record_wait(ns);
                    continue;
                }
                Job job = std::move(*best);
                ready.erase(best);
                for (auto& p : ready) ++p.skipped;
                auto lease = memory.reserve(MemoryKind::Task, job.target, job.demand.ram);
                free.cpu -= job.demand.cpu;
                free.ram -= job.demand.ram;
                free.disk -= job.demand.disk;
                peak_cpu = std::max(peak_cpu, capacity.cpu - free.cpu);
                peak_disk = std::max(peak_disk, capacity.disk - free.disk);
                const auto lease_id = uuid();
                J trace{{"lease_id",lease_id},{"start_us",now()},{"timeout_ms",timeout_ms},
                        {"cpu_slots",job.demand.cpu},{"memory_bytes",job.demand.ram},
                        {"storage_bytes",job.demand.disk},{"skipped",job.skipped}};
                lock.unlock();
                J item;
                try {
                    auto req = single;
                    req["targets"] = J::array({job.target});
                    req["_lease_id"] = lease_id;
                    req["_timeout_ms"] = timeout_ms;
                    item = worker(root, req);
                } catch (const Error& e) {
                    item = failure(e.code, e.what(), e.details);
                } catch (const std::exception&) {
                    item = failure("EXECUTION_FAILED", "Worker failed", J::object());
                }
                lock.lock();
                lease.reset();
                free.cpu += job.demand.cpu;
                free.ram += job.demand.ram;
                free.disk += job.demand.disk;
                finish(job, std::move(item), std::move(trace));
                changed.notify_all();
            }
        } catch (...) {
            std::lock_guard guard(mutex);
            if (!fatal) fatal = std::current_exception();
            changed.notify_all();
        }
    };
    // 宿主也參與派送。額外執行緒建立失敗時以已建立的執行緒繼續。
    const Size thread_count = std::min<Size>({capacity.cpu, targets.size(),
                                             std::max(2u, std::thread::hardware_concurrency())});
    {
        std::vector<std::jthread> threads;
        for (Size i = 1; i < thread_count; ++i) {
            try { threads.emplace_back(consume); }
            catch (const std::system_error&) { break; }
        }
        consume();
    }
    if (fatal) std::rethrow_exception(fatal);
    const auto stats = memory.stats();
    J metrics{{"slots",capacity.cpu},{"page_size",page_size},{"pages",pages},{"peak_pending",peak_pending},
              {"memory_bytes",capacity.ram},{"storage_bytes",capacity.disk},{"peak_slots",peak_cpu},
              {"peak_memory_bytes",stats.peak_bytes},{"peak_storage_bytes",peak_disk},
              {"reserved_bytes",stats.used_bytes},{"waits",waited},{"wait_ns",stats.wait_ns},
              {"succeeded",completed},{"failed",failed},{"cancelled",aborted},{"elapsed_us",now()}};
    metrics["timeline"] = std::move(timeline);
    J result;
    result["metrics"] = std::move(metrics);
    result["items"] = std::move(results);
    return result;
}
} // namespace b3d::queue

b3d::J b3d::schedule(const Path& root, const J& request) {
    return queue::run(root, request, supervise);
}
