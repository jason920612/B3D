#include "shader.hpp"
#include "../src/platform.hpp"
#include <windows.h>

namespace b3d::render {
namespace {
static_assert(sizeof(Constants)==224 && offsetof(Constants, forward)==64 && offsetof(Constants, light)==80 &&
              offsetof(Constants, lampPosition)==96 && offsetof(Constants, lampIntensity)==160);
static_assert(sizeof(Vertex)==32 && offsetof(Vertex, normal)==12 && offsetof(Vertex, uv)==24);
static_assert(sizeof(Instance)==160 && offsetof(Instance, normal)==64 && offsetof(Instance, color)==128 &&
              offsetof(Instance, id)==144 && offsetof(Instance, texture)==148);

struct Handle {
    HANDLE value;
    ~Handle() { if (value) CloseHandle(value); }
};
Path builtin() { return exe_path().parent_path() / "shaders"; }
Path store(const Path& root) { return root / "render" / "shaders"; }

void compile_candidate(const Path& dir) {
    // 先暫停啟動，將編譯器和驗證器放入同一工作物件，再開始執行。
    Handle job{CreateJobObjectW(nullptr,nullptr)};
    JOBOBJECT_EXTENDED_LIMIT_INFORMATION limits{};
    limits.BasicLimitInformation.LimitFlags = JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE |
        JOB_OBJECT_LIMIT_JOB_MEMORY | JOB_OBJECT_LIMIT_ACTIVE_PROCESS;
    limits.JobMemoryLimit = 512u * 1024 * 1024;
    limits.BasicLimitInformation.ActiveProcessLimit = 4;
    if (!job.value || !SetInformationJobObject(job.value, JobObjectExtendedLimitInformation, &limits, sizeof(limits)))
        throw Error("CAPABILITY_UNAVAILABLE","cannot isolate shader compiler");
#ifdef B3D_SHADER_PYTHON
    const Path python = u8"" B3D_SHADER_PYTHON;
#else
    // Portable editor layout: editor/.runtime/game/build/b3d-game.exe.
    const auto build = exe_path().parent_path();
    const auto game = build.parent_path();
    const auto runtime = game.parent_path();
    if (build.filename()!=L"build" || game.filename()!=L"game" || runtime.filename()!=L".runtime")
        throw Error("CAPABILITY_UNAVAILABLE","shader compilation requires the editor runtime");
    const Path python = runtime.parent_path() / "python" / "python.exe";
#endif
    const Path script = builtin() / "build.py";
    auto command = L"\"" + python.native() + L"\" -I \"" + script.native() + L"\" --output . --request request.json";
    PROCESS_INFORMATION info{};
    STARTUPINFOW startup{};
    startup.cb = sizeof(startup);
    if (!CreateProcessW(python.c_str(), command.data(), nullptr, nullptr, FALSE,
                        CREATE_NO_WINDOW | CREATE_SUSPENDED, nullptr, dir.c_str(), &startup, &info))
        throw Error("CAPABILITY_UNAVAILABLE","shader build runtime unavailable",{{"win32",GetLastError()}});
    Handle process{info.hProcess}, thread{info.hThread};
    if (!AssignProcessToJobObject(job.value, process.value) || ResumeThread(thread.value)==DWORD(-1)) {
        TerminateProcess(process.value,1);
        throw Error("CAPABILITY_UNAVAILABLE","cannot start isolated shader compiler");
    }
    DWORD status = WaitForSingleObject(process.value, 30000), code = 0;
    if (status==WAIT_TIMEOUT) throw Error("WAIT_TIMEOUT","shader build timeout");
    if (status!=WAIT_OBJECT_0 || !GetExitCodeProcess(process.value,&code))
        throw Error("WORKER_LOST","shader compiler exited unexpectedly");
    if (code) {
        const auto file = dir / "diagnostic.txt";
        if (!file_exists(file)) throw Error("WORKER_LOST","shader builder failed",{{"exit_code",code}});
        const auto message = read_file(file,65536);
        const bool unavailable = message.contains("VULKAN_SDK") || message.contains("tool digest mismatch") ||
                                 message.contains("WinError");
        throw Error(unavailable ? "CAPABILITY_UNAVAILABLE" : "INVALID_ARGUMENT","shader build failed",
                    {{"source","baseline.hlsl"},{"diagnostics",message},{"build_id",dir.filename().string()}});
    }
}

void validate(const Path& dir,const J& manifest) {
    for (const char* name: {"vs.dxil","ps.dxil","vs.spv","ps.spv"}) {
        if (sha256(read_file(dir/name,1048576))!=manifest.at("outputs").at(name).at("sha256").get<std::string>())
            throw Error("REVISION_CONFLICT","shader output mismatch",{{"output",name}});
    }
}
}

Path shader_directory(const Path& root) {
    const auto base = store(root);
    Path dir = builtin();
    const auto lock = base/"active";
    if (file_exists(lock)) {
        auto digest = read_file(lock,64);
        if (digest.size()!=64 || digest.find_first_not_of("0123456789abcdef")!=std::string::npos)
            throw Error("REVISION_CONFLICT","invalid shader lock");
        dir = base / digest;
    }
    if (!file_exists(dir/"manifest.json"))
        throw Error("CAPABILITY_UNAVAILABLE","shader manifest unavailable");
    const auto manifest = J::parse(read_file(dir/"manifest.json",65536));
    if (dir!=builtin() && manifest.at("shader_digest").get<std::string>()!=dir.filename().string())
        throw Error("REVISION_CONFLICT","shader lock mismatch");
    if (dir!=builtin() && manifest.at("interface")!=J::parse(read_file(builtin()/"manifest.json",65536)).at("interface"))
        throw Error("REVISION_CONFLICT","Shader layout changed. Rebuild the active shader for this runtime.");
    validate(dir,manifest);
    return dir;
}

J shader_build(const Path& root,const J& request) {
    auto p = request.at("parameters");
    if (!p.contains("entries") || !p["entries"].is_array() || !p.contains("defines") ||
        !p["defines"].is_object() || !p.contains("backends") || !p["backends"].is_array() ||
        !p.contains("source_digest") || !p["source_digest"].is_string() ||
        (p.contains("source") && !p["source"].is_string()) ||
        (p.contains("activate") && !p["activate"].is_boolean()) || p.dump().size()>262144)
        throw Error("INVALID_ARGUMENT","invalid shader parameters");
    std::string source_digest = p.at("source_digest");
    if (source_digest.starts_with("sha256:")) source_digest.erase(0,7);
    p["source_digest"] = source_digest;
    const auto base = store(root);
    const auto dir = base / uuid();
    atomic_write(dir/"request.json",p.dump());
    compile_candidate(dir);
    auto manifest = J::parse(read_file(dir/"manifest.json",65536));
    const auto digest = manifest.at("shader_digest").get<std::string>();
    const auto target = base/digest;
    const bool activate = p.value("activate",false);
    FileLock guard(base/"publish.lock");
    if (!file_exists(target/"manifest.json")) std::filesystem::rename(dir,target);
    else {
        // 清理本次已驗證、與既有候選相同的暫存輸出。
        for (const char* name: {"vs.dxil","ps.dxil","vs.spv","ps.spv","request.json","manifest.json"})
            remove_file(dir/name);
        std::filesystem::remove(dir);
    }
    if (activate) {
        validate(target,manifest);
        atomic_write(base/"active",digest);
    }
    return {{"shader_digest",digest},{"activated",activate},{"manifest",manifest},
            {"manifest_path","render/shaders/"+digest+"/manifest.json"}};
}
}
