#include "graph7.hpp"
#include <atomic>
#include <map>
#include <set>
#include <tuple>
#include <mutex>
#include <optional>
#include <string_view>

namespace b3d::render {
namespace {
[[noreturn]] void invalid(const std::string& reason,const std::string& item) {
    throw Error("INVALID_ARGUMENT","Invalid render graph or resource",{{"reason",reason},{"item",item}});
}

struct State {
    const char *name,*stage,*access,*layout,*d3d;
    bool write=false;
};
State state(Use use) {
    switch (use) {
    case Use::cull: return {"cull","HOST","HOST_WRITE",nullptr,"GENERIC_READ",true};
    case Use::upload_src: return {"upload_src","TRANSFER","TRANSFER_READ",nullptr,"COPY_SOURCE"};
    case Use::upload_dst: return {"upload_dst","TRANSFER","TRANSFER_WRITE",nullptr,"COPY_DEST",true};
    case Use::vertex: return {"vertex","VERTEX_INPUT","VERTEX_ATTRIBUTE_READ",nullptr,"VERTEX_AND_CONSTANT_BUFFER"};
    case Use::color: return {"color","COLOR_ATTACHMENT_OUTPUT","COLOR_ATTACHMENT_WRITE","COLOR_ATTACHMENT_OPTIMAL","RENDER_TARGET",true};
    case Use::depth: return {"depth","EARLY_FRAGMENT_TESTS|LATE_FRAGMENT_TESTS","DEPTH_STENCIL_ATTACHMENT_WRITE","DEPTH_STENCIL_ATTACHMENT_OPTIMAL","DEPTH_WRITE",true};
    case Use::copy_src: return {"copy_src","TRANSFER","TRANSFER_READ","TRANSFER_SRC_OPTIMAL","COPY_SOURCE"};
    case Use::copy_dst: return {"copy_dst","TRANSFER","TRANSFER_WRITE",nullptr,"COPY_DEST",true};
    case Use::present: return {"present","TRANSFER","TRANSFER_WRITE","TRANSFER_DST_OPTIMAL","COPY_DEST",true};
    }
    invalid("unknown_usage","use");
}
using Version=std::pair<std::string,uint32_t>;
using Part=std::tuple<std::string,uint32_t,uint32_t>;

J barrier(const std::string& name,uint32_t version,uint32_t sub,const std::string& before,
          const std::string& after,State src,State dst) {
    return {{"resource",name},{"version",version},{"subresource",sub},{"from",before},{"to",after},
            {"vulkan",{{"src_stage",src.stage},{"src_access",src.access},{"old_layout",src.layout?J(src.layout):J(nullptr)},
                       {"dst_stage",dst.stage},{"dst_access",dst.access},{"new_layout",dst.layout?J(dst.layout):J(nullptr)}}},
            {"d3d12",{{"before",src.d3d},{"after",dst.d3d}}}};
}
}

J RenderGraph::compile() const {
    if (outputs.empty()) invalid("missing_output","outputs");
    std::map<std::string,const Pass*> nodes;
    std::map<Version,const Access*> descriptors;
    std::map<Part,std::string> producer;
    for (const auto& pass:passes) {
        if (pass.name.empty() || pass.accesses.empty() || !nodes.emplace(pass.name,&pass).second)
            invalid("invalid_pass",pass.name);
        std::optional<std::pair<uint32_t,uint32_t>> extent;
        for (const auto& a:pass.accesses) {
            if (!a.width || !a.height || a.resource.empty() || !a.version || !a.count ||
                a.count>30720 || a.first>30720-a.count || a.format.empty())
                invalid("invalid_descriptor",a.resource);
            auto [it,first]=descriptors.emplace(Version{a.resource,a.version},&a);
            const auto& d=*it->second;
            if (!first && (a.format!=d.format || a.width!=d.width || a.height!=d.height))
                invalid("descriptor_conflict",a.resource);
            if (a.use==Use::color || a.use==Use::depth) {
                if ((a.use==Use::depth)!=(a.format=="D32_FLOAT")) invalid("format_conflict",a.resource);
                auto size=std::pair{a.width,a.height};
                if (extent && size!=*extent) invalid("attachment_extent",pass.name);
                extent=size;
            }
            if (state(a.use).write) {
                for (uint32_t s=a.first;s<a.first+a.count;++s)
                    if (!producer.emplace(Part{a.resource,a.version,s},pass.name).second)
                        invalid("duplicate_write",a.resource);
            }
        }
    }

    // 只解析要求輸出的上游，使用有序集合打破可並行節點的同順位。
    std::map<std::string,std::set<std::string>> deps,users;
    auto pending=outputs;
    std::set<std::string> ready;
    while (!pending.empty()) {
        auto name=pending.back();
        pending.pop_back();
        if (!nodes.contains(name)) invalid("unknown_output",name);
        if (deps.contains(name)) continue;
        auto& inputs=deps[name];
        for (const auto& a:nodes.at(name)->accesses) {
            if (state(a.use).write) continue;
            for (uint32_t s=a.first;s<a.first+a.count;++s) {
                auto it=producer.find({a.resource,a.version,s});
                if (it==producer.end()) invalid("uninitialized_read",a.resource);
                if (inputs.insert(it->second).second) {
                    users[it->second].insert(name);
                    pending.push_back(it->second);
                }
            }
        }
        if (inputs.empty()) ready.insert(name);
    }
    std::vector<std::string> order,culled;
    for (auto& [name,node]:nodes) if (!deps.contains(name)) culled.push_back(name);
    while (!ready.empty()) {
        auto name=*ready.begin();
        ready.erase(ready.begin());
        order.push_back(name);
        for (const auto& user:users[name]) {
            deps[user].erase(name);
            if (deps[user].empty()) ready.insert(user);
        }
    }
    if (order.size()!=deps.size()) invalid("cycle","passes");

    J barriers=J::array(), plan=J::array(), resources=J::array();
    std::map<Version,J> lives;
    std::map<Part,std::pair<std::string,State>> last;
    for (size_t i=0;i<order.size();++i) {
        const auto& name=order[i];
        J accesses=J::array();
        for (const auto& a:nodes.at(name)->accesses) {
            const auto next=state(a.use);
            auto& life=lives[{a.resource,a.version}];
            if (life.is_null()) life={{"name",a.resource},{"version",a.version},{"format",a.format},
                {"width",a.width},{"height",a.height},{"first",i},{"exported",false}};
            life["last"]=i;
            if (a.use==Use::copy_dst || a.use==Use::present) life["exported"]=true;
            accesses.push_back({{"resource",a.resource},{"version",a.version},{"first",a.first},{"count",a.count},
                {"usage",next.name},{"write",next.write},{"load",!next.write?"load":
                (a.use==Use::color || a.use==Use::depth)?"clear":"discard"},{"store","store"}});
            for (uint32_t s=a.first;s<a.first+a.count;++s) {
                auto& [from,prev]=last[{a.resource,a.version,s}];
                if (from.empty()) prev={"initial","NONE","NONE",next.layout?"UNDEFINED":nullptr,
                                       a.use==Use::present?"PRESENT":"COMMON"};
                if (next.write || prev.write || std::string_view(prev.name)!=next.name)
                    barriers.push_back(barrier(a.resource,a.version,s,from,name,prev,next));
                if (a.use==Use::present)
                    barriers.push_back(barrier(a.resource,a.version,s,name,"present_engine",next,
                        {"present_engine","NONE","NONE","PRESENT_SRC_KHR","PRESENT"}));
                from=name;
                prev=next;
            }
        }
        plan.push_back({{"name",name},{"queue",nodes.at(name)->accesses.front().use==Use::cull?"host":"graphics"},
                        {"accesses",std::move(accesses)}});
    }
    for (auto& [id,life]:lives) resources.push_back(std::move(life));
    return {{"kind","logical_plan"},{"order",order},{"culled",culled},{"passes",plan},{"resources",resources},
            {"barriers",barriers},{"aliasing",false}};
}

RenderGraph baseline_graph(uint32_t w,uint32_t h,bool readback,bool present) {
    // PSMain 在同一次繪製產生含顯示轉換的五個附件。
    RenderGraph g;
    g.passes={
        {"cull",{{"visible","instances",1,1,Use::cull}}},
        {"upload",{{"visible","instances",1,1,Use::upload_src},{"geometry","vertices",1,1,Use::upload_dst}}},
        {"opaque",{{"geometry","vertices",1,1,Use::vertex},{"z","D32_FLOAT",w,h,Use::depth},
            {"scene_linear","RGBA16F",w,h,Use::color},{"depth_m","R32F",w,h,Use::color},
            {"normal_world","RGBA16F",w,h,Use::color},{"instance_id","R32_UINT",w,h,Use::color},
            {"display","RGBA8",w,h,Use::color}}},
        {"present",{{"display","RGBA8",w,h,Use::copy_src},{"swapchain","RGBA8",w,h,Use::present}}}
    };
    Pass copy{"readback",{}};
    for (auto a:g.passes[2].accesses) {
        if (a.use!=Use::color || a.resource=="display") continue;
        a.use=Use::copy_src;
        copy.accesses.push_back(a);
        a.resource+="_host";
        a.use=Use::copy_dst;
        copy.accesses.push_back(a);
    }
    g.passes.push_back(std::move(copy));
    if (readback) g.outputs.push_back("readback");
    if (present) g.outputs.push_back("present");
    if (g.outputs.empty()) g.outputs.push_back("opaque");
    return g;
}
J graph(uint32_t w,uint32_t h,bool readback,bool present) {
    return baseline_graph(w,h,readback,present).compile();
}

Resources::Resources(uint64_t generation):generation_(generation) {
    static std::atomic_uint64_t next{1};
    owner_=next.fetch_add(1);
    if (!generation) invalid("invalid_generation","device");
}
Handle Resources::acquire(Kind kind) {
    if (!generation_) invalid("stale_handle","device");
    size_t i=0;
    while (i<slots_.size() && (slots_[i].live || slots_[i].fence>completed_ || slots_[i].serial==UINT64_MAX)) ++i;
    if (i==slots_.size()) slots_.emplace_back();
    auto& slot=slots_[i];
    slot.kind=kind;
    slot.live=true;
    return {owner_,generation_,i,++slot.serial,kind};
}
void Resources::check(Handle h,Kind expected) const {
    if (h.owner!=owner_ || !generation_ || h.generation!=generation_ || h.slot>=slots_.size())
        invalid("stale_handle","owner_or_generation");
    auto& slot=slots_[h.slot];
    if (!slot.live || slot.serial!=h.serial || slot.kind!=h.kind || h.kind!=expected)
        invalid("stale_handle","kind_or_slot");
}
void Resources::retire(Handle h,uint64_t fence) {
    check(h,h.kind);
    auto& slot=slots_[h.slot];
    slot.live=false;
    slot.fence=fence;
}
void Resources::complete(uint64_t generation,uint64_t fence) {
    if (!generation_ || generation!=generation_) invalid("stale_handle","fence");
    if (fence>completed_) completed_=fence;
}
void Resources::invalidate() {
    generation_=0;
    slots_.clear();
}

namespace {
class Guarded final : public Device {
    GPU gpu;
    GraphBuilder build;
    Resources resources;
    Handle device;
    bool present;
    std::mutex lock;
    std::optional<std::tuple<uint32_t,uint32_t,bool>> layout;
    uint64_t submit=0;
public:
    Guarded(GPU g,const Config& cfg,GraphBuilder builder):gpu(std::move(g)),build(std::move(builder)),resources(cfg.generation),
        device(resources.acquire(Kind::device)),present(cfg.hwnd!=nullptr) {
        if (!gpu || gpu->info().at("generation")!=cfg.generation) invalid("stale_handle","device");
    }
    J info() const override { return gpu->info(); }
    Frame draw(const Scene& scene,uint32_t w,uint32_t h,bool readback) override {
        std::lock_guard guard(lock);
        resources.check(device,Kind::device);
        if (layout!=std::tuple{w,h,readback}) {
            build(w,h,readback,present).compile();
            layout=std::tuple{w,h,readback};
        }
        const auto frame=resources.acquire(Kind::frame);
        try {
            ++submit;
            auto result=gpu->draw(scene,w,h,readback);
            // 基線後端在 draw 返回前已等候同一幀的 fence。
            resources.check(frame,Kind::frame);
            resources.retire(frame,submit);
            resources.complete(device.generation,submit);
            result.metrics["frame_handle"]={{"generation",frame.generation},{"owner",frame.owner},
                {"slot",frame.slot},{"serial",frame.serial},{"submission",submit}};
            return result;
        } catch (const Error& ex) {
            if (ex.code=="WORKER_LOST" || ex.code=="WAIT_TIMEOUT" || ex.details.value("reason","")=="device_lost")
                resources.invalidate();
            else resources.retire(frame,submit);
            throw;
        } catch (...) {
            resources.invalidate();
            throw;
        }
    }
};
}
GPU guard_device(GPU gpu,const Config& cfg,GraphBuilder build) {
    return std::make_unique<Guarded>(std::move(gpu),cfg,std::move(build));
}
}
