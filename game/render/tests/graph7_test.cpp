#include "../graph7.hpp"
#include <algorithm>
#include <cassert>
#include <iostream>
using namespace b3d;
using namespace b3d::render;

static void rejects(std::string reason,auto f) {
    try { f(); }
    catch (const Error& ex) {
        assert(ex.code=="INVALID_ARGUMENT" && ex.details.at("reason")==reason);
        return;
    }
    assert(false);
}
struct Fake final:Device {
    int submitted=0;
    bool lost=false;
    J info() const override { return {{"generation",1}}; }
    Frame draw(const Scene&,uint32_t,uint32_t,bool) override {
        ++submitted;
        if (lost) throw Error("WORKER_LOST","lost",{{"reason","device_lost"}});
        return {};
    }
};

int main() {
    auto raw=std::make_unique<Fake>();
    auto* backend=raw.get();
    auto base=baseline_graph(8,8,true,false);
    auto g=base;
    auto gpu=guard_device(std::move(raw),Config{},[&](auto w,auto h,bool read,bool present){
        return w && h ? g : baseline_graph(w,h,read,present);
    });
    auto dispatch=[&]() {
        gpu->draw({},8,8,true);
    };
    g.passes.at(0).accesses.push_back({"geometry","vertices",1,1,Use::vertex});
    rejects("cycle",[&]{ dispatch(); });
    g=base;
    g.passes.at(1).accesses.front().version=2;
    rejects("uninitialized_read",[&]{ dispatch(); });
    g=base;
    g.passes.at(1).accesses.front().count=2;
    rejects("uninitialized_read",[&]{ dispatch(); });
    g=base;
    g.passes.at(1).accesses.push_back(g.passes.at(0).accesses.front());
    rejects("duplicate_write",[&]{ dispatch(); });
    g=base;
    g.passes.back().accesses.front().format="R32F";
    rejects("descriptor_conflict",[&]{ dispatch(); });
    g=base;
    g.passes.at(2).accesses.at(1).width++;
    rejects("attachment_extent",[&]{ dispatch(); });
    rejects("invalid_descriptor",[&]{ gpu->draw({},0,8,true); });
    assert(backend->submitted==0);
    std::cout<<"A04 invalid graph submissions="<<backend->submitted<<"\n";
    auto plan=base.compile();
    assert(plan.at("order")==J::array({"cull","upload","opaque","readback"}));
    assert(plan.at("culled")==J::array({"present"}));
    assert(graph(8,8,false,true).at("culled")==J::array({"readback"}));
    assert(graph(8,8,false,false).at("order").back()=="opaque");
    auto both=baseline_graph(8,8,true,true);
    std::reverse(both.passes.begin(),both.passes.end());
    assert(both.compile().at("order")==J::array({"cull","upload","opaque","present","readback"}));
    bool sync=false,life=false;
    for (auto& b:plan.at("barriers"))
        if (b.at("resource")=="instance_id" && b.at("to")=="readback")
            sync=b.at("vulkan").at("old_layout")=="COLOR_ATTACHMENT_OPTIMAL" &&
                 b.at("vulkan").at("new_layout")=="TRANSFER_SRC_OPTIMAL" &&
                 b.at("d3d12").at("before")=="RENDER_TARGET" && b.at("d3d12").at("after")=="COPY_SOURCE";
    for (auto& r:plan.at("resources"))
        if (r.at("name")=="instance_id") life=r.at("first")==2 && r.at("last")==3;
    assert(sync && life);
    g=base;
    dispatch();
    assert(backend->submitted==1);

    Resources r(1),other(1),rebuilt(2);
    auto a=r.acquire(Kind::image);
    rejects("stale_handle",[&]{ other.check(a,Kind::image); });
    rejects("stale_handle",[&]{ r.check(a,Kind::buffer); });
    r.retire(a,5);
    r.complete(1,4);
    assert(r.acquire(Kind::image).slot!=a.slot);
    r.complete(1,5);
    auto b=r.acquire(Kind::image);
    assert(a.slot==b.slot && a.serial!=b.serial);
    rejects("stale_handle",[&]{ r.check(a,Kind::image); });
    r.invalidate();
    rejects("stale_handle",[&]{ r.check(b,Kind::image); });
    rejects("stale_handle",[&]{ rebuilt.check(b,Kind::image); });
    rejects("stale_handle",[&]{ rebuilt.complete(1,999); });
    backend->lost=true;
    try { dispatch(); assert(false); }
    catch (const Error& ex) { assert(ex.code=="WORKER_LOST"); }
    rejects("stale_handle",[&]{ dispatch(); });
    assert(backend->submitted==2);
    std::cout<<"A05 stale owner, kind, slot, device and fence rejected\n";
}

