#include "../render/scene.hpp"
#include "../render/publish.hpp"
#include <windows.h>
#include <psapi.h>
#include <algorithm>
#include <chrono>
#include <cstring>
#include <fstream>
#include <iostream>
#include <optional>
#include <set>

namespace {
using namespace b3d;
using namespace b3d::render;
using std::chrono::duration_cast;
using std::chrono::nanoseconds;
using std::chrono::steady_clock;
constexpr uint32_t width = 1920, height = 1080;
constexpr int64_t second = 1'000'000'000;
int64_t now() {
    return duration_cast<nanoseconds>(steady_clock::now().time_since_epoch()).count();
}

struct Window {
    HWND handle{};
    Window() {
        // 使用獨立視窗和真實呈現鏈，置於虛擬桌面範圍外，保留使用者的焦點。
        SetThreadDpiAwarenessContext(DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2);
        const int x = GetSystemMetrics(SM_XVIRTUALSCREEN) - int(width) - 64;
        handle = CreateWindowExW(WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW, L"STATIC", L"B3D M07-A06",
            WS_POPUP, x, 0, width, height, nullptr, nullptr, GetModuleHandleW(nullptr), nullptr);
        if (!handle || !SetWindowPos(handle, HWND_BOTTOM, x, 0, width, height, SWP_NOACTIVATE | SWP_SHOWWINDOW))
            throw std::runtime_error("Cannot create non-activating benchmark window");
        RECT rect{};
        if (!GetClientRect(handle, &rect) || rect.right != width || rect.bottom != height)
            throw std::runtime_error("Unexpected output resolution");
    }
    ~Window() { DestroyWindow(handle); }
};

struct Sample {
    int64_t route_ns{}, cpu_wall_ns{}, present_ns{};
    uint64_t submission{}, bytes{};
    double wait_ms{};
    std::optional<double> gpu_ms;
    std::optional<std::array<double,3>> gpu_pass_ms;
    bool presented{};
};

void interactive(const Path& root, Config config, Scene& scene, J& report, int64_t started) {
    Window window;
    config.hwnd = window.handle;
    auto gpu = open_device(report.at("backend"), config);
    report["device"] = gpu->info();
    std::vector<Sample> samples;
    samples.reserve(150000);
    const int64_t begin = now();
    const int64_t warm = report.at("warmup_s").get<int64_t>() * second;
    const int64_t duration = report.at("measure_s").get<int64_t>() * second;
    int64_t anchor = 0, last = begin;
    // 以暖機後第一個成功返回作起點，最後一筆跨界間隔也必須納入。
    while (!anchor || last < anchor + duration) {
        Sample sample;
        const auto start = now();
        MSG msg{};
        while (PeekMessageW(&msg,nullptr,0,0,PM_REMOVE)) {
            TranslateMessage(&msg);
            DispatchMessageW(&msg);
        }
        if (!IsWindow(window.handle)) throw std::runtime_error("Window closed");
        sample.route_ns = start - begin;
        grid_frame(scene, double(sample.route_ns)/second);
        const auto frame = gpu->draw(scene,width,height,false);
        sample.cpu_wall_ns = now() - start;
        const auto& m = frame.metrics;
        if (!frame.scene_linear.empty() || !frame.depth_m.empty() || !frame.instance_id.empty() ||
            !frame.normal_world.empty() || m.value("vsync",false) || m.value("readback_bytes",0u))
            throw std::runtime_error("Unexpected readback or vsync");
        sample.presented = m.at("presented");
        sample.submission = m.value("submission",samples.empty() ? 0ull : samples.back().submission);
        sample.bytes = m.value("allocated_bytes",0ull);
        sample.wait_ms = m.at("present_wait_ms");
        if (m.contains("gpu_ms") && m.at("gpu_ms").is_number()) sample.gpu_ms = m.at("gpu_ms").get<double>();
        if (m.contains("gpu_pass_ms") && m.at("gpu_pass_ms").is_object()) {
            const auto& passes = m.at("gpu_pass_ms");
            sample.gpu_pass_ms = std::array<double,3>{passes.at("upload"),passes.at("opaque"),passes.at("transfer")};
        }
        if (sample.presented) {
            sample.present_ns = m.at("present_return_ns");
            if (sample.present_ns <= last || sample.present_ns > now())
                throw std::runtime_error("Nonmonotonic presentation timestamp");
            last = sample.present_ns;
            if (!report.contains("first_present_ms")) {
                report["first_present_ms"] = double(last-started)/1e6;
                report["first_metrics"] = m;
            }
            if (!anchor && last >= begin + warm) {
                anchor = last;
                report["anchor_frame"] = samples.size();
            }
        } else if (now() - last > 5 * second) {
            throw Error("WAIT_TIMEOUT","No successful presentation",m);
        }
        samples.push_back(sample);
    }
    PROCESS_MEMORY_COUNTERS mem{};
    if (!GetProcessMemoryInfo(GetCurrentProcess(), &mem, sizeof(mem))) throw std::runtime_error("Memory query");
    report["peak_working_set_bytes"] = mem.PeakWorkingSetSize;
    report["begin_ns"] = begin;
    report["end_ns"] = last;
    gpu.reset();
    // 延後寫檔，避免檔案系統延遲混入互動畫面。
    std::ofstream out;
    out.exceptions(std::ios::badbit | std::ios::failbit);
    out.open(root/"samples.jsonl", std::ios::binary);
    size_t index = 0;
    for (const auto& s : samples) {
        J row = {{"frame",index++},{"tick",0},{"route_ns",s.route_ns},{"cpu_wall_ns",s.cpu_wall_ns},
            {"gpu_ms",s.gpu_ms ? J(*s.gpu_ms) : J(nullptr)},{"present_wait_ms",s.wait_ms},
            {"presented",s.presented},{"present_return_ns",s.presented ? J(s.present_ns) : J(nullptr)},
            {"submission",s.submission},{"allocated_bytes",s.bytes}};
        if (s.gpu_pass_ms) row["gpu_pass_ms"] = *s.gpu_pass_ms;
        out << row.dump() << '\n';
    }
    out.close();
}

void capture_planes(const Path& root, Config config, Scene& scene, J& report, bool smoke) {
    config.adapter_id = report.at("device").at("adapter_id");
    auto gpu = open_device(report.at("backend"), config);
    J planes = {"scene_linear","color","depth_m","normal_world","instance_id"};
    int64_t elapsed = 0;
    for (int i=0; i<(smoke ? 1 : 5); ++i) {
        grid_frame(scene, i*2.4);
        const auto start = now();
        auto frame = gpu->draw(scene,width,height,true);
        const auto ready = now();
        J meta = report.at("view");
        meta.update({{"backend",report.at("backend")},{"shading","preview"},{"route_s",i*2.4}});
        auto manifest = publish(root,uuid(),scene,frame,width,height,planes,meta);
        const auto end = now();
        elapsed += end - start;
        if (manifest.at("planes").size()!=5) throw std::runtime_error("Incomplete five-plane image");
        std::array<bool,1025> visible{};
        for (size_t offset=0; offset<frame.instance_id.size(); offset+=4) {
            uint32_t id;
            std::memcpy(&id,frame.instance_id.data()+offset,sizeof(id));
            visible.at(id) = true;
        }
        const auto count = std::count(visible.begin()+1,visible.end(),true);
        if (count!=1024) throw std::runtime_error("Some cubes are not visible");
        report["captures"].push_back({{"manifest",manifest.at("manifest_path")},{"metrics",frame.metrics},
            {"visible_ids",count},{"draw_to_readable_ms",double(ready-start)/1e6},{"publish_ms",double(end-ready)/1e6}});
    }
    report["capture_elapsed_ns"] = elapsed;
}
}

int wmain(int argc,wchar_t** argv) {
    using namespace b3d;
    using namespace b3d::render;
    const auto started = now();
    const bool smoke = argc==4 && std::wstring_view(argv[3])==L"--smoke";
    if ((argc!=3 && !smoke) || (std::wstring_view(argv[1])!=L"vulkan" && std::wstring_view(argv[1])!=L"d3d12")) {
        std::cerr << "Usage: render_bench vulkan|d3d12 <new-output-directory> [--smoke]\n";
        return 2;
    }
    try {
        const Path root = std::filesystem::absolute(argv[2]);
        if (!std::filesystem::create_directories(root)) throw std::runtime_error("Use a new output directory");
        Config config;
        config.vsync = false;
        config.shader_dir = exe_path().parent_path()/"shaders";
        J view = {{"world_id","bench"},{"instance_id","bench01"},{"camera_id","grid"},{"tick",0}};
        auto scene = make_scene({{"counter",0}},view,width,height,"preview");
        std::set<uint32_t> textures;
        for (const auto& i : scene.instances) textures.insert(i.texture);
        if (scene.instances.size()!=1024 || textures.size()!=16 || scene.texture_size!=512)
            throw std::runtime_error("Unexpected grid scene");
        J report = {{"case","M07-A06"},{"backend",Path(argv[1]).string()},{"view",view},
            {"width",width},{"height",height},{"warmup_s",smoke?1:30},{"measure_s",smoke?2:120},
            {"asset_digest",scene.asset_digest},{"visible_instances",scene.instances.size()},
            {"texture_layers_used",textures.size()},{"texture_size",scene.texture_size},{"shading","preview"},
            {"window","outside_virtual_screen_no_activate"},{"vsync",false},{"dynamic_resolution",false},
            {"max_frames_in_flight",1},{"gpu_pass_order",{"upload","opaque","transfer"}},
            {"shader_digest",J::parse(read_file(config.shader_dir/"manifest.json")).at("shader_digest")}};
        atomic_write(root/"manifest.json",report.dump(2));
        interactive(root,config,scene,report,started);
        atomic_write(root/"interactive.json",report.dump(2));
        capture_planes(root,config,scene,report,smoke);
        atomic_write(root/"result.json",report.dump(2));
        return 0;
    } catch (const Error& e) {
        std::cerr << e.code << ' ' << e.what() << ' ' << e.details.dump() << '\n';
    } catch (const std::exception& e) {
        std::cerr << e.what() << '\n';
    }
    return 1;
}

