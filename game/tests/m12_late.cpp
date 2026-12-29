// Native M12-A03 fixture: keep one real cell read pending until its consumer has moved.
#include "world/stream.hpp"
#include "src/platform.hpp"
#include <chrono>
#include <condition_variable>
#include <iostream>
#include <memory>
#include <mutex>
#include <thread>

using namespace b3d;
using namespace std::chrono_literals;

namespace {
void check(bool ok, const char* message) {
    if (!ok) throw std::runtime_error(message);
}
struct Gate {
    std::mutex mutex;
    std::condition_variable cv;
    bool entered=false, open=false, expired=false;

    void wait(const std::string& cell) {
        if (cell!="1,0") return;
        std::unique_lock lock(mutex);
        entered=true;
        if(!cv.wait_for(lock, 30s, [this]{return open;})) expired=true;
    }
    void release() {
        std::lock_guard lock(mutex);
        open=true;
        cv.notify_all();
    }
};
struct Release {
    std::shared_ptr<Gate> gate;
    ~Release() { gate->release(); }
};

J source(const std::string& name, const std::string& cell, const std::string& action="update") {
    return {{"source_id",name},{"cells",J::array({cell})},{"action",action}};
}
J car(double x, double speed=30., const std::string& action="update") {
    return {{"source_id","car"},{"position",{x,32.,2.}},{"velocity_mps",{speed,0.,0.}},{"action",action}};
}
J request(const std::string& id, Tick tick, J sources) {
    return {{"targets",J::array({id})},{"parameters",{{"tick",tick},{"sources",std::move(sources)},
            {"budget",{{"min_resident_ticks",0},{"read_timeout_ms",0}}}}}};
}
J query() {
    return {{"origin",{256.5,32,2}},{"direction",{1,0,0}},{"max_m",10}};
}

void run(const Path& root, const std::string& a, const std::string& b,
         const std::string& reference, const Path& out) {
    check(a!=b&&a!=reference&&b!=reference,"need three different instances");
    check(std::filesystem::create_directory(out),"choose fresh output");
    J log=J::array(), inputs=J::array();
    auto gate=std::make_shared<Gate>();
    Release release{gate};
    auto stream=[&](const J& req, bool delay=false) {
        auto response=delay ? world::gated_stream(root,req,[gate](const std::string& c){gate->wait(c);})
                            : world::stream(root,req);
        log.push_back({{"request",req},{"response",response}});
        if(req.at("targets").at(0)==a && response.at("committed")==true) inputs.push_back(req.at("parameters"));
        return response;
    };
    // At 0.125 m/s the first stop-distance envelope ends just before the seam.
    // The second swept step requires 1,0. The other car continues at 30 m/s.
    constexpr double edge=256.-1./256., crawl=.125;
    auto first=stream(request(a,1,J::array({car(edge,crawl)})));
    auto other=stream(request(b,1,J::array({car(80.)})));
    check(first.at("committed")==true&&other.at("committed")==true,"first step");
    auto blocked=request(a,2,J::array({car(edge+crawl/60.,crawl)}));
    blocked["parameters"]["budget"]["read_timeout_ms"]=100;
    blocked["parameters"]["query"]=query();
    auto started=std::chrono::steady_clock::now();
    auto late=stream(blocked,true);
    auto latency=std::chrono::duration_cast<std::chrono::microseconds>(
        std::chrono::steady_clock::now()-started).count();
    check(late.at("committed")==false&&late.at("tick")==1&&late.at("retry_tick")==2,
          "pending step committed");
    check(late.at("failures").at("1,0").at("reason")=="READ_TIMEOUT"
          &&late.at("query").at("status")=="incomplete"&&late.at("query").at("hit").is_null(),
          "timeout and incomplete query");
    auto state=world::residency(root,blocked);
    check(state.at("tick")==1&&state.at("active")==first.at("active"),"partial activation");
    auto ahead=source("ahead","2,0");
    ahead["prefetch_only"]=true;
    auto advance=stream(request(b,2,J::array({car(80.5),ahead})));
    check(advance.at("committed")==true&&advance.at("tick")==2&&advance.at("failures").contains("2,0"),
          "other instance or corrupt speculative page");
    auto cancel=stream(request(b,3,J::array({car(81.),source("ahead","2,0","release")})));
    check(cancel.at("committed")==true&&!cancel.at("sources").contains("ahead"),"prefetch cancellation");
    auto arrived=stream(request(a,2,J::array({car(800.,30.,"teleport")})));
    check(arrived.at("committed")==true&&arrived.at("active")==J::array({"3,0"})
          &&arrived.at("generation")>late.at("generation"),"teleport did not replace blocked request");
    {
        std::lock_guard lock(gate->mutex);
        check(gate->entered&&!gate->expired&&!gate->open,"worker did not remain blocked");
    }
    gate->release();
    Tick tick=2;
    bool discarded=false;
    for(unsigned i=0;i<200&&!discarded;i++){
        std::this_thread::sleep_for(10ms);
        ++tick;
        auto waiting=stream(request(a,tick,J::array({car(800.+.5*(tick-2))})));
        check(waiting.at("committed")==true&&waiting.at("active")==J::array({"3,0"}),
              "old read entered current generation");
        for(const auto& row:waiting.value("discarded_reads",J::array())) {
            check(!discarded&&row.at("cell_id")=="1,0"&&row.at("status")=="ready"
                  &&row.at("generation")==late.at("generation"),"discard mismatch");
            discarded=true;
        }
    }
    check(discarded,"missing late read evidence");
    auto back=request(a,++tick,J::array({car(256.5,30.,"teleport")}));
    back["parameters"]["query"]=query();
    auto resumed=stream(back);
    check(resumed.at("committed")==true&&resumed.at("reads")==1&&resumed.at("query").at("status")=="complete",
          "fresh read did not recover");
    for(auto& params:inputs) {
        J req={{"targets",J::array({reference})},{"parameters",params}};
        auto base=stream(req);
        check(base.at("committed")==true,"baseline");
    }
    atomic_write(out/"late.json",J{{"requests",log},{"timeout_us",latency},{"discarded",discarded},
        {"generation",late.at("generation")},{"gate_held_until_teleport",true},{"tick",tick}}.dump());
}
}

#ifdef _WIN32
int wmain(int argc,wchar_t** argv) {
#else
int main(int argc,char** argv) {
#endif
    try {
        check(argc==6,"usage: b3d-stream-late ROOT TARGET OTHER BASELINE NEW_OUT");
        run(native_path(argv[1]),Path(argv[2]).string(),Path(argv[3]).string(),
            Path(argv[4]).string(),native_path(argv[5]));
        return 0;
    } catch(const std::exception& e) {
        std::cerr<<e.what()<<'\n';
        return 1;
    }
}
