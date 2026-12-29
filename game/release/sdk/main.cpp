#include "host.hpp"
#include <nlohmann/json.hpp>
#include <array>
#include <cstring>
#include <filesystem>
#include <iostream>
#include <memory>
#include <vector>
#ifdef _WIN32
#include <windows.h>
#include <bcrypt.h>
#include <process.h>
#include <io.h>
#else
#include <dlfcn.h>
#include <fcntl.h>
#include <openssl/sha.h>
#include <sys/mman.h>
#include <sys/wait.h>
#include <unistd.h>
#endif

namespace {
using J = nlohmann::json;
using Path = std::filesystem::path;
std::string utf8(const Path& path) {
    const auto value = path.u8string();
    return {reinterpret_cast<const char*>(value.data()), value.size()};
}
[[noreturn]] void fail(const char* code, const char* stage, J details = J::object()) {
    throw J{{"code",code},{"stage",stage},{"details",details}};
}
Path sdk_root() {
#ifdef _WIN32
    wchar_t buf[32768];
    auto n = GetModuleFileNameW(nullptr, buf, 32768);
    if (!n || n >= 32768) fail("EXECUTION_FAILED","sdk_path");
    return Path(std::wstring(buf,n)).parent_path();
#else
    return std::filesystem::canonical("/proc/self/exe").parent_path();
#endif
}

// Run installed toolchain programs directly. Keep diagnostics off the JSON stream.
bool tool(const std::vector<Path>& args) {
#ifdef _WIN32
    std::vector<std::wstring> quoted;
    for (const auto& arg : args) {
        auto s = arg.native();
        if (s.find(L'"') != s.npos) fail("INVALID_ARGUMENT","path");
        if (s.ends_with(L'\\')) s += L'\\';
        quoted.push_back(L"\"" + s + L"\"");
    }
    std::vector<const wchar_t*> argv;
    for (auto& s : quoted) argv.push_back(s.c_str());
    argv.push_back(nullptr);
    int out = _dup(1);
    if (out < 0 || _dup2(2,1)) fail("EXECUTION_FAILED","redirect");
    auto rc = _wspawnvp(_P_WAIT, args.front().c_str(), argv.data());
    _dup2(out,1);
    _close(out);
    return rc == 0;
#else
    std::vector<char*> argv;
    for (auto& arg : args) argv.push_back(const_cast<char*>(arg.c_str()));
    argv.push_back(nullptr);
    auto pid = fork();
    if (pid < 0) fail("EXECUTION_FAILED","fork");
    if (!pid) {
        if (dup2(2,1) == -1) _exit(126);
        execvp(argv[0],argv.data());
        _exit(127);
    }
    int status{};
    while (waitpid(pid,&status,0) < 0)
        if (errno != EINTR) fail("EXECUTION_FAILED","waitpid");
    return WIFEXITED(status) && WEXITSTATUS(status) == 0;
#endif
}
std::string sha256(std::vector<unsigned char>& bytes) {
    unsigned char digest[32]{};
#ifdef _WIN32
    if (BCryptHash(BCRYPT_SHA256_ALG_HANDLE, nullptr, 0, bytes.data(),
                   static_cast<ULONG>(bytes.size()), digest, sizeof(digest)))
        fail("EXECUTION_FAILED","sha256");
#else
    if (!SHA256(bytes.data(),bytes.size(),digest)) fail("EXECUTION_FAILED","sha256");
#endif
    std::string hex;
    for (auto v : digest) {
        constexpr auto alphabet = "0123456789abcdef";
        hex += alphabet[v>>4];
        hex += alphabet[v&15];
    }
    return hex;
}

// Digest is supplied by the developer. No implicit trust in sidecars or discovery scans.
struct Image {
#ifdef _WIN32
    HMODULE image{};
    ~Image() { if (image) FreeLibrary(image); }
#else
    void* image{};
    int fd = -1;
    ~Image() { if (image) dlclose(image); if (fd >= 0) close(fd); }
#endif
    B3DGameApi api{};
    J inspect(const Path& file, const std::string& expected) {
        const auto path = std::filesystem::canonical(file);
        auto size = std::filesystem::file_size(path);
        if (!size || size > 64*1024*1024) fail("INVALID_ARGUMENT","size");
        std::vector<unsigned char> bytes(static_cast<size_t>(size));
#ifdef _WIN32
        auto raw = CreateFileW(path.c_str(), GENERIC_READ, FILE_SHARE_READ, nullptr,
                               OPEN_EXISTING, FILE_FLAG_OPEN_REPARSE_POINT, nullptr);
        if (raw == INVALID_HANDLE_VALUE) fail("CAPABILITY_UNAVAILABLE","open");
        std::unique_ptr<void,decltype(&CloseHandle)> guard(raw,CloseHandle);
        BY_HANDLE_FILE_INFORMATION info{};
        DWORD n{};
        if (!GetFileInformationByHandle(raw,&info) || info.nFileSizeHigh ||
            info.nFileSizeLow != size || (info.dwFileAttributes & FILE_ATTRIBUTE_REPARSE_POINT) ||
            !ReadFile(raw,bytes.data(),info.nFileSizeLow,&n,nullptr) || n != size)
            fail("EXECUTION_FAILED","read");
#else
        auto in = open(path.c_str(),O_RDONLY|O_NOFOLLOW|O_CLOEXEC);
        if (in < 0) fail("CAPABILITY_UNAVAILABLE","open");
        auto n = read(in,bytes.data(),bytes.size());
        close(in);
        if (n != static_cast<ssize_t>(size)) fail("EXECUTION_FAILED","read");
#endif
        if (sha256(bytes) != expected) fail("EXECUTION_FAILED","sha256",{{"file",utf8(path)}});
#ifdef _WIN32
        image = LoadLibraryExW(path.c_str(),nullptr,LOAD_LIBRARY_SEARCH_SYSTEM32);
        auto symbol = image ? GetProcAddress(image,"b3d_game_query_v1") : nullptr;
#else
        fd = memfd_create("b3d-sdk", MFD_CLOEXEC|MFD_ALLOW_SEALING);
        if (fd < 0 || write(fd,bytes.data(),bytes.size()) != n ||
            fcntl(fd,F_ADD_SEALS,F_SEAL_WRITE|F_SEAL_GROW|F_SEAL_SHRINK|F_SEAL_SEAL))
            fail("EXECUTION_FAILED","snapshot");
        image = dlopen(("/proc/self/fd/"+std::to_string(fd)).c_str(),RTLD_NOW|RTLD_LOCAL);
        auto symbol = image ? dlsym(image,"b3d_game_query_v1") : nullptr;
#endif
        if (!symbol) fail("CAPABILITY_UNAVAILABLE","b3d_game_query_v1");
        B3DGameQuery query{};
        static_assert(sizeof(query) == sizeof(symbol));
        std::memcpy(&query,&symbol,sizeof(query));
        auto status = b3d::sdk::query_counter(query,api);
        J info_json{{"file",utf8(path)},{"sha256",expected},{"expected_major",B3D_GAME_MAJOR},
                    {"actual_major",api.major},{"minor",api.minor},{"variant",api.variant},
                    {"state_schema",api.state_schema},{"status",status}};
        if (status) fail("CAPABILITY_UNAVAILABLE","abi",info_json);
        return info_json;
    }
};
void check(int32_t status, const char* stage) {
    if (status) fail("EXECUTION_FAILED",stage,{{"native_status",status}});
}

J execute(std::vector<Path> args) {
    if (!args.empty() && args.back()=="--json") args.pop_back();
    auto cmd = args.empty() ? "capabilities" : utf8(args[0]);
    if (cmd=="schema" || cmd=="capabilities" || cmd=="--help") {
        return {{"product","sdk"},{"role","sdk"},{"abi",B3D_GAME_MAJOR},{"protocol","1.0"},
                {"platform",B3D_GAME_PLATFORM==1 ? "windows-x64" : "linux-x64"},
                {"commands",{"capabilities","schema","doctor","build","inspect","run"}},
                {"arguments",{{"build",{"output_directory","[example_source]"}},
                              {"inspect",{"trusted_module","sha256"}},
                              {"run",{"trusted_module","sha256","[candidate sha256]"}}}},
                {"provides",{"b3d.counter/1"}},{"native_code",true}};
    }
    if (cmd=="doctor" && args.size()==1) {
        J tools{{"cmake",tool({"cmake","--version"})},{"ninja",tool({"ninja","--version"})},
                {"ctest",tool({"ctest","--version"})},
#ifdef _WIN32
                {"cl",tool({"where.exe","cl.exe"})},{"link",tool({"where.exe","link.exe"})},
                {"rc",tool({"where.exe","rc.exe"})}
#else
                {"clang++",tool({"clang++","--version"})}
#endif
        };
        for (const auto& value : tools)
            if (!value.get<bool>()) fail("CAPABILITY_UNAVAILABLE","tools",tools);
        return {{"tools",tools}};
    }
    if (cmd=="build" && (args.size()==2 || args.size()==3)) {
        auto root = sdk_root();
        auto source = args.size()==3 ? std::filesystem::canonical(args[2]) : root/"example";
        auto out = std::filesystem::absolute(args[1]);
        if (std::filesystem::exists(out) && !std::filesystem::is_empty(out))
            fail("INVALID_ARGUMENT","output_not_empty");
        Path sdk("-DB3D_SDK:PATH=");
        sdk += root;
        if (!tool({"cmake","-S",source,"-B",out,"-G","Ninja",sdk,"-DCMAKE_BUILD_TYPE=Release",
#ifdef _WIN32
                   "-DCMAKE_CXX_COMPILER=cl"
#else
                   "-DCMAKE_CXX_COMPILER=clang++"
#endif
            })) fail("CAPABILITY_UNAVAILABLE","configure");
        if (!tool({"cmake","--build",out,"--parallel","2"})) fail("EXECUTION_FAILED","compile");
        if (!tool({"ctest","--test-dir",out,"--output-on-failure"})) fail("EXECUTION_FAILED","test");
        return {{"source",utf8(source)},{"output",utf8(out)}};
    }
    if ((cmd=="inspect" && args.size()==3) || (cmd=="run" && (args.size()==3 || args.size()==5))) {
        Image active;
        J result{{"active",active.inspect(args[1],utf8(args[2]))}};
        if (cmd=="inspect") return result;
        b3d::sdk::CounterSession session(active.api,1);
        int64_t before{},after{},saved{};
        check(session.start(40),"start");
        check(session.step(1,before),"step");
        if (args.size()==5) {
            Image candidate;
            try { result["candidate"] = candidate.inspect(args[3],utf8(args[4])); }
            catch (const J& error) { result["candidate_error"] = error; }
        }
        check(session.step(1,after),"continue");
        check(session.finish(saved),"finish");
        if (saved != after) fail("EXECUTION_FAILED","save");
        result.update({{"before",before},{"after",after},{"saved",saved}});
        if (result.contains("candidate_error")) fail("CAPABILITY_UNAVAILABLE","candidate",result);
        return result;
    }
    fail("INVALID_ARGUMENT","schema");
}
}
#ifdef _WIN32
int wmain(int argc, wchar_t** argv) {
#else
int main(int argc, char** argv) {
#endif
    try {
        auto result = execute(std::vector<Path>(argv+1,argv+argc));
        result["ok"]=true;
        std::cout << result.dump() << '\n';
        return 0;
    } catch (const J& error) {
        std::cout << J{{"ok",false},{"error",error}}.dump() << '\n';
    } catch (const std::exception&) {
        std::cout << R"({"ok":false,"error":{"code":"EXECUTION_FAILED","stage":"input"}})" << '\n';
    }
    return 1;
}
