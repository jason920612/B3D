#include "window.hpp"
#include "shader.hpp"
#ifdef B3D_HAS_ASSETS
#include "../assets/loader.hpp"
#endif
#include <windows.h>
#include <atomic>
#include <chrono>
#include <condition_variable>
#include <map>
#include <mutex>
#include <set>
#include <thread>

namespace b3d::render {
namespace {
using Clock = std::chrono::steady_clock;
using namespace std::chrono_literals;

void require(bool ok, const char* field) {
    if (!ok) throw Error("INVALID_ARGUMENT","Invalid window parameter",{{"field",field}});
}
struct Size {
    int w, h;
    bool empty() const { return !w || !h; }
    bool operator==(const Size&) const = default;
};
Size dimensions(const J& p) {
    for (auto key : {"width","height"}) {
        const auto& n=p.at(key);
        require(n.is_number_integer() && n>=0 && n<=16384,key);
    }
    return {p.at("width"),p.at("height")};
}
uint64_t frame_budget(Size s, const Scene& scene, bool readback) {
    auto align=[](uint64_t n){return (n+65535)&~65535ull;};
    uint64_t pixels=uint64_t(s.w)*s.h;
    // D32, display attachment, three swap chain images and staging buffers.
    auto bytes=5*align(4*pixels)+65536;
    for (uint64_t bpp:{8,4,8,4}) {
        bytes+=align(pixels*bpp);
        if (readback) bytes+=align(((s.w*bpp+255)&~255ull)*s.h);
    }
    if (readback) bytes+=align(pixels*24)+align(pixels*36);
    return bytes+3*(align(scene.rgba.size())+align(scene.vertices.size()*sizeof(Vertex))+
        align(scene.indices.size()*sizeof(uint32_t))+align(scene.instances.size()*sizeof(Instance)));
}
void check(bool ok, const char* what) {
    if (!ok) throw Error("CAPABILITY_UNAVAILABLE",what,{{"win32",GetLastError()}});
}

// HWND and swap chain have the same owner. A native close is deferred until
// the renderer has released its surface, including any pending presents.
struct Native {
    HWND hwnd{};
    bool closing=false;
    bool background;
    explicit Native(bool bg) : background(bg) {}
    ~Native() { if (hwnd) DestroyWindow(hwnd); }

    static LRESULT CALLBACK proc(HWND h, UINT msg, WPARAM w, LPARAM l) {
        if (msg==WM_NCCREATE)
            SetWindowLongPtrW(h,GWLP_USERDATA,reinterpret_cast<LONG_PTR>(
                reinterpret_cast<CREATESTRUCTW*>(l)->lpCreateParams));
        if (msg==WM_CLOSE) {
            auto self=reinterpret_cast<Native*>(GetWindowLongPtrW(h,GWLP_USERDATA));
            if (self) self->closing=true;
            return 0;
        }
        if (msg==WM_GETMINMAXINFO) {
            reinterpret_cast<MINMAXINFO*>(l)->ptMinTrackSize={1,1};
            return 0;
        }
        return DefWindowProcW(h,msg,w,l);
    }
    void create(const std::string& id) {
        USEROBJECTFLAGS flags{};
        check(GetUserObjectInformationW(GetProcessWindowStation(),UOI_FLAGS,&flags,sizeof(flags),nullptr)
            && (flags.dwFlags&WSF_VISIBLE),"No visible window station");
        SetThreadDpiAwarenessContext(DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2);
        static const auto atom=[] {
            WNDCLASSW wc{};
            wc.hInstance=GetModuleHandleW(nullptr);
            wc.lpszClassName=L"B3D.Game.Render";
            wc.lpfnWndProc=proc;
            wc.hCursor=LoadCursorW(nullptr,IDC_ARROW);
            auto a=RegisterClassW(&wc);
            check(a!=0,"RegisterClassW");
            return a;
        }();
        auto title=L"B3D  |  "+std::wstring(id.begin(),id.end());
        hwnd=CreateWindowExW(background?WS_EX_NOACTIVATE|WS_EX_TOOLWINDOW:0,MAKEINTATOM(atom),
            title.c_str(),WS_OVERLAPPEDWINDOW,CW_USEDEFAULT,CW_USEDEFAULT,320,240,nullptr,nullptr,
            GetModuleHandleW(nullptr),this);
        check(hwnd!=nullptr,"CreateWindowExW");
    }
    void resize(Size s) const {
        if (s.empty()) {
            ShowWindow(hwnd,SW_SHOWMINNOACTIVE);
            return;
        }
        if (IsIconic(hwnd) || IsZoomed(hwnd)) ShowWindow(hwnd,SW_SHOWNOACTIVATE);
        RECT r{0,0,s.w,s.h};
        check(AdjustWindowRectExForDpi(&r,WS_OVERLAPPEDWINDOW,FALSE,
            static_cast<DWORD>(GetWindowLongPtrW(hwnd,GWL_EXSTYLE)),GetDpiForWindow(hwnd))!=0,
            "AdjustWindowRectExForDpi");
        int w=r.right-r.left, h=r.bottom-r.top;
        check(SetWindowPos(hwnd,background?HWND_BOTTOM:HWND_TOP,GetSystemMetrics(SM_XVIRTUALSCREEN)-w-64,
            0,w,h,SWP_NOACTIVATE|SWP_SHOWWINDOW|(background?0:SWP_NOMOVE))!=0,"SetWindowPos");
    }
    Size client() const {
        RECT r{};
        if (IsIconic(hwnd)) return {};
        check(GetClientRect(hwnd,&r)!=0,"GetClientRect");
        return {r.right,r.bottom};
    }
    void pump() {
        MSG msg{};
        while (PeekMessageW(&msg,nullptr,0,0,PM_REMOVE)) {
            TranslateMessage(&msg);
            DispatchMessageW(&msg);
        }
    }
};

struct Window {
    const Path root;
    const std::string id=uuid();
    const std::string workspace,branch;
    const J p,view;
    const Clock::time_point deadline;

    // Only the control mailbox and the last completed frame cross threads.
    std::mutex control,mu;
    std::condition_variable ready;
    Size requested;
    uint64_t sequence=1, completed=0;
    J last;
    std::exception_ptr fault;
    std::atomic<bool> done=false;
    std::jthread thread;

    Window(const Path& dir, const J& q, Size size, int lease)
        : root(dir),workspace(q.value("workspace","")),branch(q.value("branch","")),
          p(q.at("parameters")),view(p.at("view")),deadline(Clock::now()+std::chrono::milliseconds(lease)),
          requested(size) {}

    J wait(std::unique_lock<std::mutex>& lock) {
        if (!ready.wait_for(lock,30s,[&]{return completed==sequence || done;}))
            throw Error("WAIT_TIMEOUT","Window did not acknowledge command",{{"window_id",id}});
        if (fault) std::rethrow_exception(fault);
        if (done) throw Error("NOT_FOUND","Window closed before command completed");
        return last;
    }

    J manage(const J& q, const std::string& action) {
        std::lock_guard serial(control);
        if (workspace!=q.value("workspace","") || branch!=q.value("branch","") ||
            (q.contains("targets") && !q.at("targets").empty() && q.at("targets")!=J::array({view.at("world_id")})))
            throw Error("PERMISSION_DENIED","Window owner mismatch");
        if (Clock::now()>=deadline) throw Error("NOT_FOUND","Window lease expired");
        std::unique_lock lock(mu);
        if (action=="inspect") return last;
        if (action=="close") {
            thread.request_stop();
            if (!ready.wait_for(lock,30s,[&]{return done.load();}))
                throw Error("WAIT_TIMEOUT","Window is still releasing resources");
            return last;
        }
        require(action=="resize","action");
        requested=dimensions(q.at("parameters"));
        ++sequence;
        return wait(lock);
    }

    void run(std::stop_token stop) {
        std::exception_ptr error;
        J diagnostic;
        try {
            render_loop(stop);
        } catch (const Error& e) {
            error=std::current_exception();
            diagnostic={{"code",e.code},{"message",e.what()},{"details",e.details}};
        } catch (...) {
            error=std::current_exception();
            diagnostic={{"code","EXECUTION_FAILED"},{"message","Window worker failed"}};
        }
        std::lock_guard lock(mu);
        fault=error;
        if (error) last["error"]=diagnostic;
        last["status"]=error?"failed":"closed";
        last["allocated_bytes"]=0;
        if (last.contains("metrics")) last["metrics"]["allocated_bytes"]=0;
        done=true;
        ready.notify_all();
    }
    void render_loop(std::stop_token stop);
};

void Window::render_loop(std::stop_token stop) {
    const bool follow=p.value("follow_latest",false);
    auto state=pinned(root,view);
    if(state.contains("asset")) state["allow_degraded"]=p.value("allow_degraded",false);
    J asset_state;
    if (p.contains("manifest_digest")) {
#ifdef B3D_HAS_ASSETS
        asset_state["asset"]=assets::load(root,p.at("manifest_digest").get<std::string>());
        if (asset_state.at("asset").at("world_id")!=view.at("world_id"))
            throw Error("REVISION_CONFLICT","Asset manifest does not belong to the requested world");
        asset_state["allow_degraded"]=p.value("allow_degraded",false);
#else
        throw Error("CAPABILITY_UNAVAILABLE","Asset loading is not enabled");
#endif
    }
    auto latest=view;
    latest.erase("tick");
    latest.erase("snapshot_digest");
    auto next_poll=Clock::now()+50ms;
    Native native(p.value("background",false));
    native.create(id);
    native.resize(requested);
    Config config;
    config.hwnd=native.hwnd;
    config.debug=p.value("debug",false);
    config.vsync=p.value("vsync",true);
    config.adapter_id=p.value("adapter_id","");
    config.shader_dir=shader_directory(root);
    const auto shader=J::parse(read_file(config.shader_dir/"manifest.json")).at("shader_digest");
    const auto shading=p.value("shading","unlit");
    auto gpu=open_device(p.value("backend","auto"),config);
    auto info=gpu->info();
    auto backend=info.at("backend").get<std::string>();
    config.adapter_id=info.at("adapter_id").get<std::string>();
    Scene scene;
    Size built{};
    uint64_t applied=1,frames=0,dropped=0,read_sequence=0;
    bool refresh=true;
    J out={{"window_id",id},{"backend",backend},{"adapter_id",config.adapter_id},
        {"device",info},{"attempts",J::array()},{"vsync",config.vsync},{"shading",shading},
        {"shader_digest",shader},{"follow_latest",follow},{"workspace",workspace},{"branch",branch},
        {"world_id",view.at("world_id")},{"instance_id",view.at("instance_id")},
        {"camera_id",view.at("camera_id")},{"degraded",J::array()}};
    while (!stop.stop_requested() && Clock::now()<deadline) {
        native.pump();
        if (native.closing) break;
        Size target{};
        bool resize=false;
        {
            std::lock_guard lock(mu);
            if (sequence!=applied) {
                applied=sequence;
                target=requested;
                resize=true;
            }
        }
        if (resize) {
            native.resize(target);
            refresh=true;
        }
        auto s=native.client();
        if (s.empty()) {
            if (refresh || !built.empty()) {
                built={};
                std::lock_guard lock(mu);
                last.update({{"status","minimized"},{"width",0},{"height",0}});
                completed=applied;
                ready.notify_all();
                refresh=false;
            }
            MsgWaitForMultipleObjectsEx(0,nullptr,25,QS_ALLINPUT,MWMO_INPUTAVAILABLE);
            continue;
        }
        const auto start=Clock::now();
        if (follow && start>=next_poll) {
            auto candidate=pinned(root,latest);
            if(candidate.contains("asset")) candidate["allow_degraded"]=p.value("allow_degraded",false);
            if (candidate.at("snapshot_digest")!=state.at("snapshot_digest")) {
                auto from=state.at("tick").get<Tick>(),to=candidate.at("tick").get<Tick>();
                if (to>from) dropped+=to-from-1;
                state=std::move(candidate);
                refresh=true;
            }
            next_poll=start+50ms;
        }
        if (s!=built || refresh) {
            scene=make_scene(asset_state.is_null()?state:asset_state,view,s.w,s.h,shading);
            const auto bytes=frame_budget(s,scene,p.value("readback",false));
            const auto budget=p.value("budget_bytes",1ull<<30);
            if (bytes>budget)
                throw Error("RESOURCE_EXHAUSTED","Window exceeds frame budget",{{"required",bytes},{"available",budget}});
            out["degraded"]=scene.camera.value("degraded",J::array());
            if (!asset_state.is_null()) out["manifest_digest"]=p.at("manifest_digest");
            built=s;
            refresh=true;
            out["tick"]=state.at("tick");
            out["snapshot_digest"]=state.at("snapshot_digest");
            out["asset_digest"]=scene.asset_digest;
            out["camera"]=scene.camera;
            out["revision"]=state.at("revision");
        }
        // A diagnostic read is requested once per open/resize. Following the
        // head must never turn frame presentation into an unbounded export.
        bool read=read_sequence!=applied && p.value("readback",false);
        Frame frame;
        try {
            frame=gpu->draw(scene,s.w,s.h,read);
        } catch (const Error& e) {
            if (e.details.value("reason","")!="device_lost") throw;
            out["attempts"].push_back({{"generation",config.generation},{"status","failed"},{"details",e.details}});
            gpu.reset();
            if (config.generation>1)
                throw Error("WORKER_LOST",e.what(),{{"reason","device_lost"},{"attempts",out.at("attempts")}});
            ++config.generation;
            try {
                gpu=open_device(backend,config);
                out["device"]=gpu->info();
            } catch (const Error& rebuild) {
                out["attempts"].push_back({{"generation",config.generation},{"status","failed"},
                    {"phase","rebuild"},{"details",rebuild.details}});
                throw Error("WORKER_LOST",rebuild.what(),{{"reason","device_lost"},{"attempts",out.at("attempts")}});
            }
            refresh=true;
            continue;
        }
        const auto end=Clock::now();
        if (!frame.metrics.at("presented").get<bool>()) {
            ++dropped;
            MsgWaitForMultipleObjectsEx(0,nullptr,10,QS_ALLINPUT,MWMO_INPUTAVAILABLE);
            continue;
        }
        ++frames;
        frame.metrics["cpu_frame_ms"]=std::chrono::duration<double,std::milli>(end-start).count();
        if (refresh) {
            if (out.at("attempts").size()==1)
                out["attempts"].push_back({{"generation",config.generation},{"status","recovered"}});
            out.update({{"generation",config.generation},{"width",s.w},{"height",s.h},{"status","running"},
                {"graph",graph(s.w,s.h,read,true)},{"readback_bytes",frame.scene_linear.size()+
                    frame.instance_id.size()+frame.depth_m.size()+frame.normal_world.size()}});
            out.erase("manifest");
            if (read) out["manifest"]=publish(root,uuid(),scene,frame,s.w,s.h,
                J::array({"color","instance_id"}),out);
            read_sequence=applied;
        }
        {
            std::lock_guard lock(mu);
            if (refresh) last=out;
            last["metrics"]=std::move(frame.metrics);
            last["allocated_bytes"]=last.at("metrics").at("allocated_bytes");
            last["presented_frames"]=frames;
            last["dropped_frames"]=dropped;
            if (completed!=applied) {
                completed=applied;
                ready.notify_all();
            }
        }
        refresh=false;
    }
}

std::mutex registry_lock;
std::map<std::string,std::shared_ptr<Window>> windows;
} // namespace

#ifdef B3D_HAS_ANIMATION
Frame present_pose(const Path& root,const Scene& scene,const std::string& backend,bool debug,int size,
                   bool sun_dxr,const Scene* previous) {
    Native native(true);
    native.create("Animation");
    native.resize({size,size});
    native.pump();
    Config cfg;
    cfg.hwnd=native.hwnd;
    cfg.debug=debug;
    cfg.display_only=true;
    cfg.sun_dxr=sun_dxr;
    cfg.shader_dir=shader_directory(root);
    // 內嵌的光追變體依賴同一組頂點定位與亮度定義，不能混用其他世代的自訂光柵著色器。
    const auto builtin=exe_path().parent_path()/"shaders";
    if(sun_dxr && cfg.shader_dir!=builtin) {
        for(const auto* shader:{"vs.dxil","ps.dxil"})
            if(read_file(cfg.shader_dir/shader)!=read_file(builtin/shader))
                throw Error("CAPABILITY_UNAVAILABLE","Active raster shader has no matching DXR variant",
                            {{"shader",shader}});
    }
    auto gpu=open_device(backend,cfg);
    J previous_sun;
    std::string previous_display;
    if(previous) {
        if(!sun_dxr || scene.asset_digest.empty() || scene.asset_digest!=previous->asset_digest)
            throw Error("REVISION_CONFLICT","Skin poses must share the same bind mesh");
        auto prior=gpu->draw(*previous,size,size,true);
        if(!prior.metrics.value("presented",false))
            throw Error("CAPABILITY_UNAVAILABLE","Previous animation frame was not presented",prior.metrics);
        previous_display=sha256(prior.display_rgba);
        previous_sun=gpu->info().at("sun_dxr");
        native.pump();
    }
    auto frame=gpu->draw(scene,size,size,true);
    if (!frame.metrics.value("presented",false))
        throw Error("CAPABILITY_UNAVAILABLE","Animation preview was not presented",frame.metrics);
    frame.metrics["device"]=gpu->info();
    if(sun_dxr) {
        frame.metrics["skin_mesh_digest"]=scene.asset_digest;
        frame.metrics["display_sha256"]=sha256(frame.display_rgba);
        if(previous) {
            frame.metrics["previous_sun_dxr"]=std::move(previous_sun);
            frame.metrics["previous_display_sha256"]=previous_display;
        }
    }
    frame.metrics["debug"]=debug;
    frame.metrics["shader_digest"]=J::parse(read_file(cfg.shader_dir/"manifest.json")).at("shader_digest");
    return frame;
}
#endif

bool windows_alive() {
    std::lock_guard lock(registry_lock);
    std::erase_if(windows,[](const auto& row){return row.second->done.load() && !row.second->fault;});
    for (const auto& [id,w]:windows) if (!w->done) return true;
    return false;
}

J window_op(const Path& root, const J& q) {
    const auto& p=q.at("parameters");
    const auto action=q.at("operation")=="game.render.inspect" ? "inspect" : p.at("action").get<std::string>();
    if (action=="open") {
        static const std::set<std::string> allowed={"action","view","width","height","backend","adapter_id",
            "shading","readback","debug","background","follow_latest","lease_ms","vsync","manifest_digest",
            "allow_degraded","budget_bytes"};
        for (const auto& [key,value]:p.items()) require(allowed.contains(key),key.c_str());
        for (const auto* flag:{"readback","debug","background","follow_latest","vsync","allow_degraded"})
            require(!p.contains(flag) || p.at(flag).is_boolean(),flag);
        if (p.contains("budget_bytes"))
            require(p.at("budget_bytes").is_number_integer() && p.at("budget_bytes")>0,"budget_bytes");
        auto shading=p.value("shading","unlit");
        require(shading=="unlit" || shading=="preview","shading");
        const auto& view=p.at("view");
        require(q.at("targets")==J::array({view.at("world_id")}),"targets");
        require(view.contains("tick") || p.value("follow_latest",false),"tick");
        auto size=dimensions(p);
        require(!size.empty(),"width,height");
        auto lease=p.value("lease_ms",J(3600000));
        require(lease.is_number_integer() && lease>0 && lease<=86400000,"lease_ms");
        auto w=std::make_shared<Window>(root,q,size,lease.get<int>());
        std::unique_lock lock(w->mu);
        w->thread=std::jthread([self=w.get()](std::stop_token stop){self->run(stop);});
        auto result=w->wait(lock);
        lock.unlock();
        std::lock_guard guard(registry_lock);
        windows.emplace(w->id,w);
        return result;
    }
    auto id=p.at("window_id").get<std::string>();
    std::shared_ptr<Window> w;
    {
        std::lock_guard guard(registry_lock);
        auto it=windows.find(id);
        if (it==windows.end() || it->second->root!=root) throw Error("NOT_FOUND","Unknown window");
        w=it->second;
    }
    auto result=w->manage(q,action);
    if (action=="close") {
        std::lock_guard guard(registry_lock);
        windows.erase(id);
    }
    return result;
}
}
