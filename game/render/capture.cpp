#include "api.hpp"
#include "capture.hpp"
#include "publish.hpp"
#include "shader.hpp"
#include "../src/platform.hpp"
#ifdef B3D_HAS_ASSETS
#include "../assets/loader.hpp"
#endif
#include <algorithm>
#include <chrono>
#include <deque>
#include <map>
#include <set>

namespace b3d::render {
namespace {
using Clock = std::chrono::steady_clock;
double elapsed(Clock::time_point start) {
    return std::chrono::duration<double,std::milli>(Clock::now()-start).count();
}

thread_local std::string_view fault;
struct Injection {
    explicit Injection(std::string_view phase) { fault=phase; }
    ~Injection() { fault={}; }
};

void check(bool condition,const char* field) {
    if(!condition) throw Error("INVALID_ARGUMENT","Invalid capture parameter",{{"field",field}});
}
uint64_t positive(const J& n,const char* name) {
    check(n.is_number_integer() && n>0,name);
    return n.get<uint64_t>();
}
void reserve(uint64_t required,uint64_t available,const char* resource) {
    if(required>available)
        throw Error("RESOURCE_EXHAUSTED","Capture exceeds limit",
                    {{"resource",resource},{"required",required},{"available",available}});
}
void fail(J& item,const Error& e) {
    item["error"]={{"code",e.code},{"message",e.what()},{"details",e.details}};
    item["status"]=e.code=="CANCELLED"?"cancelled":"failed";
}

struct Settings {
    uint32_t width, height;
    uint64_t budget;
    std::string shading, backend, phase;
    Config config;
    bool fail_rebuild;
    std::set<size_t> cancelled;

    explicit Settings(const J& q) {
        if(!q.contains("targets") || q.at("targets").empty())
            throw Error("EMPTY_TARGET","Specify capture worlds");
        const auto& p=q.at("parameters");
        static const std::set<std::string> fields={"views","width","height","planes","shading","backend",
            "adapter_id","allow_degraded","debug","inject_fault","fail_rebuild","budget_bytes","cancel_indices",
            "manifest_digest"};
        for(const auto& [k,v]:p.items()) check(fields.contains(k),k.c_str());
        if(p.contains("manifest_digest")) {
            check(p.at("manifest_digest").is_string() && p.at("manifest_digest")!="","manifest_digest");
#ifndef B3D_HAS_ASSETS
            throw Error("CAPABILITY_UNAVAILABLE","Asset loading is not enabled");
#endif
        }
        auto w=positive(p.at("width"),"width"),h=positive(p.at("height"),"height");
        reserve(std::max(w,h),16384,"dimension");
        width=static_cast<uint32_t>(w);
        height=static_cast<uint32_t>(h);
        budget=p.contains("budget_bytes")?positive(p.at("budget_bytes"),"budget_bytes"):(1ull<<30);
        backend=p.value("backend","auto");
        check(backend=="auto" || backend=="vulkan" || backend=="d3d12","backend");
        shading=p.value("shading","unlit");
        check(shading=="unlit" || shading=="preview","shading");
        config.adapter_id=p.value("adapter_id","");
        check(!p.contains("adapter_id") || !config.adapter_id.empty(),"adapter_id");
        config.debug=p.value("debug",false);
        check(!p.contains("allow_degraded") || p.at("allow_degraded").is_boolean(),"allow_degraded");
        phase=p.value("inject_fault","");
        check(!p.contains("inject_fault") || phase=="submit" || phase=="wait" || phase=="readback","inject_fault");
        fail_rebuild=p.value("fail_rebuild",false);
        check(!fail_rebuild || !phase.empty(),"fail_rebuild");
        std::set<std::string> valid={"scene_linear","color","instance_id","normal_world","depth_m"};
        check(p.at("planes").is_array() && !p.at("planes").empty(),"planes");
        for(const auto& plane:p.at("planes"))
            check(plane.is_string() && valid.erase(plane.get<std::string>())==1,"planes");
        const auto& views=p.at("views");
        check(views.is_array() && !views.empty(),"views");
        auto worlds=q.at("targets").get<std::set<std::string>>();
        for(const auto& v:views) {
            check(v.is_object() && v.size()==4u+v.contains("snapshot_digest"),"view");
            for(auto k:{"world_id","instance_id","camera_id"})
                check(v.at(k).is_string() && v.at(k)!="",k);
            check(v.at("tick").is_number_integer() && v.at("tick")>=0,"tick");
            if(v.contains("snapshot_digest")) check(v.at("snapshot_digest").is_string(),"snapshot_digest");
            check(worlds.contains(v.at("world_id").get<std::string>()),"targets");
        }
        if(p.contains("cancel_indices")) {
            check(p.at("cancel_indices").is_array(),"cancel_indices");
            for(const auto& n:p.at("cancel_indices"))
                check(n.is_number_integer() && n>=0 && n<views.size() &&
                      cancelled.insert(n.get<size_t>()).second,"cancel_indices");
        }
    }

    // 同步讀回一次只持有一幀。像素上限已驗證，所有長度使用 64 位元。
    // 附件與暫存以 64 KiB 分配、讀回以 256 位元組列距保守預留。
    uint64_t cost(const Scene& scene) const {
        const auto aligned=[](uint64_t bytes){return (bytes+65535)&~65535ull;};
        const uint64_t pixels=uint64_t(width)*height;
        uint64_t bytes=aligned(pixels*4); // D32
        for(uint64_t bpp:{8,4,8,4}) {
            bytes+=aligned(pixels*bpp);
            bytes+=aligned(((width*bpp+255)&~255ull)*height);
        }
        const uint64_t assets=aligned(scene.rgba.size())+aligned(scene.vertices.size()*sizeof(Vertex))
            +aligned(scene.indices.size()*sizeof(uint32_t))+aligned(scene.instances.size()*sizeof(Instance));
        return bytes+3*assets+aligned(pixels*24)+aligned(pixels*36)+65536;
    }
};

// 每筆租約只准同裝置重建一次，成功發布的視角不會重新排入。
struct Session {
    Settings& s;
    J& metrics;
    GPU gpu;
    J info;
    uint64_t submissions=0;

    void open() {
        gpu=open_device(s.backend,s.config);
        info=gpu->info();
        s.backend=info.at("backend").get<std::string>();
        s.config.adapter_id=info.at("adapter_id").get<std::string>();
        reserve(std::max(s.width,s.height),info.value("max_dimension",16384u),"dimension");
        if(info.contains("memory_budget_bytes") && info.at("memory_budget_bytes").is_number_integer())
            s.budget=std::min(s.budget,info.at("memory_budget_bytes").get<uint64_t>());
        metrics["budget_bytes"]=s.budget;
    }

    Frame draw(const Scene& scene,J& attempts) {
        if(!gpu) throw Error("WORKER_LOST","Device retired",{{"reason","device_lost"}});
        for(;;) {
            J attempt={{"generation",s.config.generation},{"adapter_id",s.config.adapter_id},
                {"backend",s.backend},{"driver",info.value("driver",J(nullptr))},{"submission",++submissions}};
            try {
                Injection injection(submissions==1?std::string_view(s.phase):std::string_view{});
                auto frame=gpu->draw(scene,s.width,s.height,true);
                attempt["status"]="succeeded";
                attempts.push_back(std::move(attempt));
                return frame;
            } catch(const Error& e) {
                const bool lost=e.details.value("reason","")=="device_lost";
                attempt.update(e.details);
                attempt.update({{"status","failed"},{"retired",lost},{"code",e.code},
                                {"injected",e.details.value("injected",false)},{"message",e.what()}});
                attempts.push_back(std::move(attempt));
                if(!lost) throw;
                gpu.reset();
                if(s.config.generation!=1) throw Error("WORKER_LOST",e.what(),e.details);
                ++s.config.generation;
                metrics["rebuilds"]=1;
                try {
                    if(s.fail_rebuild && e.details.value("injected",false))
                        throw Error("WORKER_LOST","Injected rebuild failure",{{"injected",true}});
                    open();
                } catch(const Error& rebuild) {
                    gpu.reset();
                    attempts.push_back({{"generation",s.config.generation},{"status","failed"},
                        {"phase","rebuild"},{"reason","device_lost"},{"message",rebuild.what()},
                        {"injected",rebuild.details.value("injected",false)},{"details",rebuild.details}});
                    throw Error("WORKER_LOST","Device rebuild failed",{{"reason","device_lost"}});
                }
            }
        }
    }
};

Path report(const Path& root,const std::string& id) {
    return root/"render"/"tasks"/(sha256(id)+".json");
}

J response(J result) {
    const auto& items=result.at("items");
    const auto first=std::find_if(items.begin(),items.end(),[](const J& i){return i.contains("error");});
    if(first==items.end()) return result;
    if(result.at("status")=="partial")
        throw Error("PARTIAL","Some views failed",std::move(result));
    const auto error=first->at("error");
    auto details=error.at("details");
    details.update(result);
    throw Error(error.at("code"),error.at("message"),std::move(details));
}
} // namespace

void inject_device_loss(std::string_view phase) {
    if(!fault.empty() && phase==fault)
        throw Error("WORKER_LOST","Injected device loss",
                    {{"reason","device_lost"},{"phase",phase},{"last_pass",phase},{"injected",true}});
}

J inspect_capture(const Path& root,const J& q) {
    const auto& p=q.at("parameters");
    check(p.size()==1 && p.at("task_id").is_string() && p.at("task_id")!="","task_id");
    const auto path=report(root,p.at("task_id").get<std::string>());
    if(!file_exists(path)) throw Error("NOT_FOUND","Capture task not found");
    auto result=J::parse(read_file(path));
    if((q.contains("workspace") && q.at("workspace")!=result.at("workspace")) ||
       (q.contains("branch") && q.at("branch")!=result.at("branch")))
        throw Error("NOT_FOUND","Capture task not found");
    if(result.at("status")=="running") {
        const auto journal=path.parent_path()/path.stem();
        for(auto& item:result.at("items")) {
            const auto entry=journal/(item.at("view_id").get<std::string>()+".json");
            if(file_exists(entry)) item=J::parse(read_file(entry));
        }
    }
    return result;
}

J capture(const Path& root,const J& q) {
    const auto start=Clock::now();
    Settings s(q);
    const auto& p=q.at("parameters");
    const auto& views=p.at("views");
    const auto workspace=q.value("workspace",""), branch=q.value("branch","main");
    const auto fingerprint=sha256(J::array({workspace,branch,q.at("targets"),q.value("base_revision",""),p}).dump());
    auto id=q.at("request_id").get<std::string>();
    if(id.size()!=37 || !id.starts_with("game_") || id.find_first_not_of("0123456789abcdef",5)!=std::string::npos)
        id="capture-"+uuid();

    // 先鎖冪等鍵再鎖任務。執行中斷也不會重取已改變的快照。
    const auto key=q.value("options",J::object()).value("idempotency_key","");
    const auto receipt=root/"render"/"keys"/sha256(J::array({workspace,branch,key}).dump());
    std::unique_ptr<FileLock> key_lock;
    if(!key.empty()) {
        key_lock=std::make_unique<FileLock>(receipt/"key.lock");
        if(file_exists(receipt/"id")) id=read_file(receipt/"id");
        else atomic_write(receipt/"id",id);
    }
    const auto path=report(root,id);
    const auto journal=path.parent_path()/path.stem();
    FileLock lease(journal/"task.lock");
    if(file_exists(path)) {
        auto prior=J::parse(read_file(path));
        if(prior.at("fingerprint")!=fingerprint)
            throw Error("IDEMPOTENCY_CONFLICT","Capture key already used with different inputs");
        if(prior.at("status")!="running") return response(std::move(prior));
        // 已取得排他鎖但沒有終態，沿用原發布清單，未發布項標記失聯。
        size_t succeeded=0;
        for(auto& item:prior.at("items")) {
            auto checkpoint=journal/(item.at("view_id").get<std::string>()+".json");
            auto manifest=root/"render"/"views"/item.at("view_id").get<std::string>()/"manifest.json";
            if(file_exists(checkpoint)) item=J::parse(read_file(checkpoint));
            else if(file_exists(manifest)) {
                item["manifest"]=J::parse(read_file(manifest));
                item["status"]="succeeded";
            } else if(!item.contains("error")) fail(item,Error("WORKER_LOST","Capture interrupted"));
            if(item.at("status")=="succeeded") ++succeeded;
        }
        prior["status"]=succeeded==views.size()?"succeeded":succeeded?"partial":"failed";
        atomic_write(path,prior.dump());
        return response(std::move(prior));
    }

    J result={{"task_id",id},{"workspace",workspace},{"branch",branch},{"fingerprint",fingerprint},
              {"status","running"},{"items",J::array()},{"metrics",{{"order",J::array()},
              {"rebuilds",0},{"peak_in_flight",0},{"peak_bytes",0},{"budget_bytes",s.budget},
              {"dropped_frames",0},{"readback_bytes",0}}}};
    auto& items=result.at("items");
    auto& metrics=result.at("metrics");
    for(size_t i=0;i<views.size();++i)
        items.push_back({{"index",i},{"view",views.at(i)},{"view_id",uuid()},{"status","queued"},
                         {"attempts",J::array()},{"metrics",J::object()}});
    atomic_write(path,result.dump());

    auto checkpoint=[&](const J& item) {
        atomic_write(journal/(item.at("view_id").get<std::string>()+".json"),item.dump());
    };
    auto cancelled=[&](size_t i) {
        if(s.cancelled.contains(i) || cancellation_requested(root,q))
            throw Error("CANCELLED","Capture cancelled");
    };
    std::map<std::string,std::deque<size_t>> queues;
    std::deque<std::string> worlds;
    std::map<std::pair<std::string,Tick>,J> snapshots;
    std::vector<const J*> states(views.size());
    for(size_t i=0;i<views.size();++i) {
        auto& item=items.at(i);
        const auto& view=views.at(i);
        try {
            cancelled(i);
            const auto selector=std::pair{view.at("instance_id").get<std::string>(),view.at("tick").get<Tick>()};
            auto it=snapshots.find(selector);
            if(it==snapshots.end()) {
                auto requested=view;
                requested.erase("snapshot_digest");
                auto state=pinned(root,requested);
                if(state.contains("asset")) state["allow_degraded"]=p.value("allow_degraded",false);
                it=snapshots.emplace(selector,std::move(state)).first;
            }
            const auto& state=it->second;
            if(state.at("world_id")!=view.at("world_id") ||
               (view.contains("snapshot_digest") && view.at("snapshot_digest")!=state.at("snapshot_digest")) ||
               (q.contains("base_revision") && q.at("base_revision")!=state.at("revision")) ||
               (q.contains("workspace") && state.at("workspace")!=workspace) ||
               (q.contains("branch") && state.at("branch")!=branch))
                throw Error("REVISION_CONFLICT","View does not match pinned state",{{"actual",state.at("snapshot_digest")}});
            states[i]=&state;
            item["snapshot_digest"]=state.at("snapshot_digest");
            auto world=view.at("world_id").get<std::string>();
            auto& queue=queues[world];
            if(queue.empty()) worlds.push_back(world);
            queue.push_back(i);
        } catch(const Error& e) { fail(item,e); checkpoint(item); }
    }
    Session device{s,metrics,{},{}};
    J asset_state;
    uint64_t peak=0,readback=0;
    if(!worlds.empty()) try {
#ifdef B3D_HAS_ASSETS
        if(p.contains("manifest_digest")) {
            asset_state["asset"]=assets::load(root,p.at("manifest_digest").get<std::string>());
            asset_state["allow_degraded"]=p.value("allow_degraded",false);
            result["manifest_digest"]=p.at("manifest_digest");
        }
#endif
        result["engine_digest"]=sha256(read_file(exe_path()));
        result["graph"]=graph(s.width,s.height,true,false);
        s.config.shader_dir=shader_directory(root);
        result["shader_digest"]=J::parse(read_file(s.config.shader_dir/"manifest.json")).at("shader_digest");
        device.open();
        result["device"]=device.info;
        result["backend"]=s.backend;
        result["adapter_id"]=s.config.adapter_id;
        atomic_write(path,result.dump());
    } catch(const Error& e) {
        for(auto& item:items) if(!item.contains("error")) fail(item,e);
        worlds.clear();
    }
    while(!worlds.empty()) {
        auto world=std::move(worlds.front());
        worlds.pop_front();
        auto& queue=queues.at(world);
        const auto i=queue.front();
        queue.pop_front();
        if(!queue.empty()) worlds.push_back(world);
        auto& item=items.at(i);
        const auto& state=*states[i];
        const auto& view=views.at(i);
        auto& timing=item.at("metrics");
        try {
            cancelled(i);
            const auto prepare=Clock::now();
            if(!asset_state.is_null() && asset_state.at("asset").at("world_id")!=view.at("world_id"))
                throw Error("REVISION_CONFLICT","Asset manifest does not belong to the requested world");
            auto scene=make_scene(asset_state.is_null()?state:asset_state,view,s.width,s.height,s.shading);
            timing["scene_ms"]=elapsed(prepare);
            const auto bytes=s.cost(scene);
            reserve(bytes,s.budget,"frame_bytes");
            const auto disk=std::filesystem::space(native_path(root));
            reserve(65536ull+uint64_t(s.width)*s.height*32+scene.mapping.dump().size(),disk.available,"storage_bytes");
            timing["reserved_bytes"]=bytes;
            Frame frame;
            {
                // 跨終端僅在同裝置提交與讀回時互斥。其餘世界仍可準備及發布。
                FileLock slot(root/"render"/"devices"/(sha256(s.config.adapter_id)+".lock"));
                cancelled(i);
                timing["queue_ms"]=elapsed(start)-timing.at("scene_ms").get<double>();
                peak=std::max(peak,bytes);
                metrics["order"].push_back(i);
                metrics["peak_in_flight"]=1;
                const auto draw_start=Clock::now();
                frame=device.draw(scene,item.at("attempts"));
                timing["draw_ms"]=elapsed(draw_start);
            }
            timing.update(frame.metrics);
            readback+=frame.scene_linear.size()+frame.depth_m.size()+frame.normal_world.size()+frame.instance_id.size();
            J metadata=view;
            for(auto k:{"world_id","instance_id","tick","workspace","branch","revision","snapshot_digest","module_lock"})
                metadata[k]=state.at(k);
            metadata.update({{"task_id",id},{"index",i},{"status","succeeded"},{"backend",s.backend},
                {"adapter_id",s.config.adapter_id},{"generation",s.config.generation},{"device",device.info},
                {"instance_generation",state.at("generation")},{"engine_digest",result.at("engine_digest")},
                {"shader_digest",result.at("shader_digest")},{"shading",s.shading},
                {"degraded",scene.camera.value("degraded",J::array())}});
            if(p.contains("manifest_digest")) metadata["manifest_digest"]=p.at("manifest_digest");
            else if(state.contains("manifest_digest")) metadata["manifest_digest"]=state.at("manifest_digest");
            cancelled(i);
            const auto publish_start=Clock::now();
            item["manifest"]=publish(root,item.at("view_id").get<std::string>(),scene,frame,
                                     s.width,s.height,p.at("planes"),metadata,q);
            timing["publish_ms"]=elapsed(publish_start);
            item["status"]="succeeded";
        } catch(const Error& e) { fail(item,e); }
          catch(const std::bad_alloc&) { fail(item,Error("RESOURCE_EXHAUSTED","Capture memory exhausted")); }
          catch(const std::filesystem::filesystem_error&) { fail(item,Error("EXECUTION_FAILED","Storage query failed")); }
        checkpoint(item);
    }

    size_t succeeded=0,aborted=0;
    for(const auto& item:items) {
        if(item.at("status")=="succeeded") ++succeeded;
        if(item.at("status")=="cancelled") ++aborted;
    }
    result["status"]=succeeded==items.size()?"succeeded":succeeded?"partial":aborted==items.size()?"cancelled":"failed";
    result["generation"]=s.config.generation;
    if(device.gpu) result["device"]=device.gpu->info();
    metrics.update({{"succeeded",succeeded},{"cancelled",aborted},{"failed",items.size()-succeeded-aborted},
                    {"elapsed_ms",elapsed(start)},{"peak_bytes",peak},{"readback_bytes",readback},
                    {"draw_attempts",device.submissions}});
    atomic_write(path,result.dump());
    return response(std::move(result));
}
} // namespace b3d::render

