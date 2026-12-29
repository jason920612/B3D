#include "queue.hpp"
#include <atomic>
#include <cassert>
#include <chrono>
#include <condition_variable>
#include <iostream>
#include <mutex>
#include <set>

using namespace b3d;

int main() {
    // 驗證排程層。端到端 M06-A02 另由實際工作程序執行。
    J request = R"({
        "request_id":"queue-test","operation":"game.runtime.step","targets":[],
        "parameters":{"ticks":120,"expected_tick":0,
          "scheduler":{"slots":2,"page_size":7,"cancel":["w40"],
                       "demands":{"w73":{"memory_bytes":268435457}}}}
    })"_json;
    for (int i = 0; i < 101; ++i)
        request["targets"].push_back("w"+std::to_string(i));
    std::mutex mutex;
    std::condition_variable parallel;
    std::set<std::string> leases;
    int running = 0;
    bool concurrent = false;
    const auto response = queue::run({}, request, [&](const Path&, const J& q) {
        assert(!q.at("parameters").contains("scheduler") && q.at("targets").size() == 1);
        std::unique_lock lock(mutex);
        const auto id = q.at("_lease_id").get<std::string>();
        assert(leases.insert(id).second);
        ++running;
        assert(running <= 2);
        if (running == 2) {
            concurrent = true;
            parallel.notify_all();
        }
        if (!parallel.wait_for(lock, std::chrono::seconds(5), [&]{return concurrent;}))
            throw std::runtime_error("No second worker");
        --running;
        return J{{"tick",q.at("parameters").at("ticks")},{"lease_id",id}};
    });
    const auto& m = response.at("metrics");
    assert(concurrent && leases.size() == 99 && m.at("pages") == 15 && m.at("peak_pending") == 7);
    assert(m.at("peak_slots") == 2 && m.at("reserved_bytes") == 0 && m.at("peak_memory_bytes") == 33554432);
    assert(m.at("succeeded") == 99 && m.at("failed") == 1 && m.at("cancelled") == 1);
    for (int i = 0; i < 101; ++i) {
        const auto& item = response.at("items").at(i);
        const auto& trace = m.at("timeline").at(i);
        assert(item.at("target") == request["targets"].at(i) && trace.at("page") == i/7);
        if (i == 73 || i == 40) {
            assert(trace.at("start_us").is_null() && !trace.contains("lease_id"));
            if (i == 73) assert(item.at("error").at("details").at("shortage").at("memory_bytes") == 1);
            else assert(item.at("error").at("code") == "CANCELLED");
        } else {
            assert(item.at("tick") == 120 && trace.at("lease_id") == item.at("lease_id"));
            assert(trace.at("start_us") <= trace.at("end_us"));
        }
    }
    // 總量不足的工作先排隊，工作者失聯時資源必須釋放。
    request["targets"] = {"a","b","c"};
    auto& settings = request["parameters"]["scheduler"];
    settings = R"({"slots":2,"memory_bytes":16777216,
                   "demands":{"c":{"weight":5},"b":{"cpu_slots":3}}})"_json;
    std::atomic_int calls = 0;
    const auto mixed = queue::run({}, request, [&](const Path&, const J& q) {
        if (++calls == 1) {
            assert(q.at("targets").front() == "c");
            throw Error("WORKER_LOST", "controlled failure");
        }
        return J{{"tick",120}};
    });
    assert(calls == 2 && mixed.at("metrics").at("peak_slots") == 1);
    assert(mixed.at("items").at(0).at("tick") == 120);
    assert(mixed.at("items").at(1).at("error").at("code") == "RESOURCE_EXHAUSTED");
    assert(mixed.at("items").at(2).at("error").at("code") == "WORKER_LOST");
    settings["page_size"] = 1;
    settings["demands"]["c"]["weight"] = -1;
    try {
        queue::run({}, request, [&](const Path&, const J&) { ++calls; return J::object(); });
        assert(false);
    } catch (const Error& e) {
        assert(e.code == "INVALID_ARGUMENT" && calls == 2);
    }
    std::cout << "queue: paging, leases, reservation, cancellation, late-page validation OK\n";
}
