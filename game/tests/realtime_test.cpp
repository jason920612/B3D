#include "api.hpp"

#include <cassert>
#include <chrono>
#include <iostream>
#include <thread>

using namespace b3d;
using namespace std::chrono_literals;

int main() {
    const auto root = std::filesystem::temp_directory_path()/("b3d-rt-"+uuid());
    auto run = [&](std::string op,std::string target,J params) {
        return execute_one(root,{{"operation","game.runtime."+op},{"targets",J::array({target})},
                                 {"parameters",params},{"request_id","test"}});
    };
    const auto create = [&](Tick frequency) {
        return run("create","clock",{{"fixture","counter"},
            {"step",{{"numerator",1},{"denominator",frequency}}}}).at("instance_id").get<std::string>();
    };
    const auto slow = create(20);
    const auto first = run("step",slow,{{"expected_tick",0},{"ticks",2},{"realtime",true}});
    const auto active_ns = first.at("realtime").at("active_ns").get<Tick>();
    assert(first.at("counter")==2 && active_ns>=100'000'000);
    assert(first.at("realtime").at("catchup_budget")==4);
    std::this_thread::sleep_for(100ms);
    const auto before = std::chrono::steady_clock::now();
    const auto second = run("step",slow,{{"expected_tick",2},{"ticks",1},{"realtime",true}});
    const auto dt = std::chrono::steady_clock::now()-before;
    const auto total = second.at("realtime").at("active_ns").get<Tick>();
    assert(total>=150'000'000);
    assert(total-active_ns<=static_cast<Tick>(std::chrono::duration_cast<std::chrono::nanoseconds>(dt).count()));

    const auto fast = create(1'000'000'000);
    auto overload = run("step",fast,{{"expected_tick",0},{"ticks",3},{"realtime",true},{"catchup_budget",1}});
    const auto& pacing = overload.at("realtime");
    assert(overload.at("tick")==3 && pacing.at("yields")>0 && pacing.at("lag_ticks")>0);
    const auto resume = run("step",fast,{{"expected_tick",3},{"ticks",1},{"realtime",true}});
    const auto& resumed = resume.at("realtime");
    assert(resumed.at("committed_ticks")==4);
    assert(resumed.at("lag_ticks").get<Tick>()+1>=pacing.at("lag_ticks").get<Tick>());
    assert(resumed.at("lag_ticks").get<Tick>()+4==resumed.at("active_ns").get<Tick>());
    const auto manual = create(1'000'000'000);
    assert(run("step",manual,{{"expected_tick",0},{"ticks",4}}).at("digest")==resume.at("digest"));
    for (auto bad : {J{{"catchup_budget",1}},J{{"realtime",true},{"catchup_budget",0}},J{{"realtime",1}}}) {
        bad.update({{"expected_tick",4},{"ticks",1}});
        try { run("step",fast,bad); assert(false); }
        catch (const Error& e) { assert(e.code=="INVALID_ARGUMENT"); }
    }
    std::filesystem::remove_all(root);
    std::cout<<"Realtime clock, pause, lag carryover, yield and deterministic state OK\n";
}
