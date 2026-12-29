#include "platform.hpp"
#include <chrono>
#include <cstdlib>
#include <iostream>
#include <limits>
#include <set>
#include <thread>
#ifdef _WIN32
#include <windows.h>
#include <tlhelp32.h>
#else
#include <fcntl.h>
#include <signal.h>
#include <sys/stat.h>
#include <sys/wait.h>
#include <unistd.h>
#endif

namespace {
using namespace b3d;
namespace fs = std::filesystem;
using S = std::string;

#ifdef _WIN32
constexpr auto platform = "windows-x64";
constexpr auto suffix = ".exe";
#else
constexpr auto platform = "linux-x64";
constexpr auto suffix = "";
#endif
const std::set<S> products{"player", "server", "editor", "sdk"};
const std::set<S> operations{"game.install.inspect", "game.install.update",
                             "game.install.rollback", "game.install.remove"};

void check(bool ok, const char* message, const char* code = "INVALID_ARGUMENT", J details = J::object()) {
    if (!ok) throw Error(code, message, std::move(details));
}

void fault(const char* point) {
#ifdef B3D_INSTALL_FAULT_TEST
    const auto value = std::getenv("B3D_INSTALL_CRASH");
    if (value && S(value) == point) std::_Exit(91);
#else
    (void)point;
#endif
}

S string(const J& j) {
    auto s = j.get<S>();
    check(!s.empty() && s.find('\0') == S::npos, "Expected nonempty string");
    return s;
}

S digest(const J& j) {
    auto s = string(j);
    check(s.size() == 64 && s.find_first_not_of("0123456789abcdef") == S::npos, "Invalid SHA-256");
    return s;
}

S utf8(const Path& path) {
    auto data = path.generic_u8string();
    return S(data.begin(), data.end());
}

void reject_link(const Path& path) {
#ifdef _WIN32
    const auto attributes = GetFileAttributesW(path.c_str());
    bool link = attributes != INVALID_FILE_ATTRIBUTES && (attributes & FILE_ATTRIBUTE_REPARSE_POINT);
#else
    bool link = fs::is_symlink(fs::symlink_status(path));
#endif
    check(!link, "Links are not allowed", "PERMISSION_DENIED", {{"path",utf8(path)}});
}

Path absolute_path(const J& j) {
    auto path = fs::u8path(string(j));
    check(path.is_absolute() && path != path.root_path(), "Absolute non-root path required");
    path = path.lexically_normal();
    check(path != path.root_path(), "Volume root is not an installation");
    Path parent = path.root_path();
    for (const auto& part : path.relative_path()) reject_link(parent /= part);
    return path;
}

Path member(Path base, const S& name) {
    check(name.find_first_of("\\:") == S::npos && !name.starts_with('/')
          && name.find("//") == S::npos, "Unsafe package path");
    for (const auto& part : fs::u8path(name)) {
        auto text = utf8(part);
        check(!text.empty() && text.back() != '.' && text.back() != ' ', "Invalid path component");
        reject_link(base /= part);
    }
    return base;
}

J parse(const S& bytes) {
    std::vector<std::set<S>> keys;
    return J::parse(bytes,[&](int depth, J::parse_event_t event, J& value) {
        using E = J::parse_event_t;
        check(depth <= 96, "JSON too deeply nested");
        if (event == E::object_start) keys.emplace_back();
        if (event == E::key) check(keys.back().insert(value.get<S>()).second, "Duplicate key");
        if (event == E::object_end) keys.pop_back();
        return true;
    });
}

Path executable(const Path& dir, const S& product) {
    check(products.contains(product), "Unknown product");
    return dir / ("b3d-" + product + suffix);
}

// 不經 shell，也不讓子程序讀取安裝請求或寫入回應。
void probe(const Path& dir, const S& product) {
    auto exe = executable(dir, product);
    bool ok = false;
    const bool flag = product == "player" || product == "server";
#ifdef _WIN32
    auto command = L"\"" + exe.wstring() + (flag ? L"\" --capabilities" : L"\" capabilities");
    STARTUPINFOW start{};
    start.cb = sizeof(start);
    start.dwFlags = STARTF_USESTDHANDLES;
    PROCESS_INFORMATION child{};
    if (CreateProcessW(exe.c_str(), command.data(), nullptr, nullptr, FALSE, CREATE_NO_WINDOW,
                       nullptr, dir.c_str(), &start, &child)) {
        DWORD code{};
        if (WaitForSingleObject(child.hProcess, 30000) != WAIT_OBJECT_0) {
            TerminateProcess(child.hProcess, 1);
            WaitForSingleObject(child.hProcess, 5000);
        } else ok = GetExitCodeProcess(child.hProcess, &code) && code == 0;
        CloseHandle(child.hThread);
        CloseHandle(child.hProcess);
    }
#else
    auto pid = fork();
    if (!pid) {
        int fd = open("/dev/null", O_RDWR);
        if (fd < 0 || chdir(dir.c_str())) _exit(126);
        for (int i = 0; i < 3; ++i) if (dup2(fd, i) < 0) _exit(126);
        if (fd > 2) close(fd);
        execl(exe.c_str(), exe.c_str(), flag ? "--capabilities" : "capabilities", static_cast<char*>(nullptr));
        _exit(127);
    }
    if (pid > 0) {
        int status{};
        auto end = std::chrono::steady_clock::now() + std::chrono::seconds(30);
        while (true) {
            auto r = waitpid(pid, &status, WNOHANG);
            if (r == pid) { ok = WIFEXITED(status) && WEXITSTATUS(status) == 0; break; }
            if (r < 0 && errno != EINTR) break;
            if (std::chrono::steady_clock::now() >= end) {
                kill(pid, SIGKILL);
                waitpid(pid, nullptr, 0);
                break;
            }
            std::this_thread::sleep_for(std::chrono::milliseconds(25));
        }
    }
#endif
    check(ok, "Product capabilities probe failed", "EXECUTION_FAILED", {{"path",utf8(exe)}});
}

bool in_use(const Path& dir) {
    auto under = [&](Path path) {
        while (path.has_relative_path()) {
            std::error_code ec;
            if (fs::equivalent(dir, path, ec)) return true;
            path = path.parent_path();
        }
        return false;
    };
#ifdef _WIN32
    HANDLE snap = CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0);
    if (snap == INVALID_HANDLE_VALUE) return true;
    PROCESSENTRY32W entry{};
    entry.dwSize = sizeof(entry);
    bool busy = false;
    for (BOOL more = Process32FirstW(snap, &entry); more; more = Process32NextW(snap, &entry)) {
        HANDLE h = OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, FALSE, entry.th32ProcessID);
        if (!h) continue;
        wchar_t image[32768];
        DWORD n = 32768;
        bool valid = QueryFullProcessImageNameW(h, 0, image, &n);
        CloseHandle(h);
        if (valid && under(image)) { busy = true; break; }
    }
    CloseHandle(snap);
    return busy;
#else
    for (auto& proc : fs::directory_iterator("/proc")) {
        std::error_code ec;
        auto path = fs::read_symlink(proc.path() / "exe", ec);
        if (!ec && under(path)) return true;
    }
    return false;
#endif
}

J manifest(const Path& dir, const J& info) {
    auto bytes = read_file(member(dir, "manifest.json"));
    check(sha256(bytes) == digest(info.at("manifest_digest")), "Manifest digest mismatch", "PERMISSION_DENIED");
    auto m = parse(bytes);
    check(m.at("platform") == platform && m.at("product") == info.at("product")
          && m.at("files").is_array() && !m.at("files").empty(), "Invalid manifest");
    return m;
}

std::uint64_t verify(const Path& dir, const J& m) {
    std::set<S> expected{"manifest.json"};
    auto total = fs::file_size(dir / "manifest.json");
    for (const auto& file : m.at("files")) {
        auto name = string(file.at("path"));
        auto path = member(dir, name);
        check(expected.insert(name).second, "Duplicate member");
        check(fs::is_regular_file(path) && fs::hard_link_count(path) == 1
              && fs::file_size(path) == file.at("size") && sha256(read_file(path)) == digest(file.at("sha256")),
              "Invalid package file", "PERMISSION_DENIED", {{"path",name}});
#ifndef _WIN32
        check((static_cast<unsigned>(fs::status(path).permissions()) & 07777)
              == file.at("mode").get<unsigned>(), "File mode mismatch", "PERMISSION_DENIED", {{"path",name}});
#endif
        total += fs::file_size(path);
    }
    check(expected.contains(utf8(executable({}, string(m.at("product"))))), "Missing product executable");
    for (auto& entry : fs::recursive_directory_iterator(dir)) {
        reject_link(entry.path());
        if (!entry.is_directory()) {
            auto name = utf8(entry.path().lexically_relative(dir));
            check(expected.erase(name) == 1, "Unlisted file", "PERMISSION_DENIED", {{"path",name}});
        }
    }
    check(expected.empty(), "Missing file", "PERMISSION_DENIED");
    return total;
}

J package(const J& p, const S& release, const S& product) {
    auto bytes = read_file(absolute_path(p.at("index_path")));
    check(sha256(bytes) == digest(p.at("trusted_index_sha256")), "Index digest mismatch", "PERMISSION_DENIED");
    auto index = parse(bytes);
    check(index.at("release_id") == release, "Wrong release_id");
    index.erase("release_id");
    check(sha256(index.dump()) == release, "Release ID mismatch", "PERMISSION_DENIED");
    J result;
    for (auto& row : index.at("packages")) {
        if (row.at("product") == product && row.at("platform") == platform) {
            check(result.is_null(), "Ambiguous package");
            result = {{"product",product},{"platform",platform},{"manifest_digest",digest(row.at("manifest_digest"))},
                      {"trusted_index_sha256",p.at("trusted_index_sha256")}};
        }
    }
    check(!result.is_null(), "Package unavailable", "CAPABILITY_UNAVAILABLE");
    return result;
}

Path version_dir(const Path& root, const J& info) {
    auto name = string(info.at("directory"));
    check(name.starts_with("version-") && name.size() == 44 &&
          name.find_first_not_of("0123456789abcdef-",8) == S::npos, "Invalid version directory");
    return member(root, name);
}

J describe(const Path& root, const J& state) {
    auto current = state.at("current");
    J result{{"target",utf8(root.parent_path())},{"current",current},{"versions",J::object()},
             {"bytes",0},{"path",nullptr},{"journal",J::array()},{"retained",J::array()}};
    std::uint64_t bytes = 0;
    std::set<S> owned;
    for (auto& [id, value] : state.at("versions").items()) {
        auto dir = version_dir(root, value);
        auto& row = result["versions"][id];
        row = value;
        row["path"] = utf8(dir);
        owned.insert(string(value.at("directory")));
        if (J(id) == current) result["path"] = row.at("path");
        try {
            auto count = verify(dir, manifest(dir, value));
            row["verified"] = true;
            bytes += count;
        } catch (const std::exception&) { row["verified"] = false; }
    }
    result["bytes"] = bytes;
    if (fs::exists(root)) for (auto& entry : fs::directory_iterator(root)) {
        auto name = utf8(entry.path().filename());
        if (name.starts_with("version-") && !owned.contains(name))
            result["retained"].push_back(name);
    }
    auto log = member(root,"journal.json");
    if (file_exists(log)) result["journal"] = parse(read_file(log));
    auto& events = result.at("journal");
    result["recovery"] = "clean";
    if (!events.empty() && events.back().at("stage") != "confirmed") {
        result["recovery"] = events.back().at("transaction") == state.at("transaction")
            ? "committed" : "previous_preserved";
    }
    return result;
}

#include "remove.inc"

J run(const J& request, const J& target, const S& op) {
    auto root = member(absolute_path(target), ".b3d-install");
    bool inspect = op == "game.install.inspect";
    std::unique_ptr<FileLock> lock;
    if (!inspect) lock = std::make_unique<FileLock>(member(root,"writer.lock"));
    auto pointer = member(root,"state.json");
    J state{{"format","b3d.install.1"},{"current",nullptr},{"transaction",nullptr},
            {"versions",J::object()},{"requests",J::object()}};
    if (file_exists(pointer)) state = parse(read_file(pointer));
    check(state.at("format") == "b3d.install.1", "Unknown installation format");
    if (inspect) return describe(root, state);
    auto& p = request.at("parameters");
    auto key = string(request.at("options").at("idempotency_key"));
    auto fingerprint = sha256(J::array({op,p}).dump());
    auto& receipts = state.at("requests");
    if (receipts.contains(key)) {
        check(receipts.at(key).at("digest") == fingerprint, "Key reused", "IDEMPOTENCY_CONFLICT");
        J cleanup;
        if (op == "game.install.remove")
            cleanup = finish_remove(root, state, receipts.at(key), digest(p.at("release_id")));
        auto result = describe(root,state);
        result["replayed"] = true;
        result["receipt"] = receipts.at(key);
        if (!cleanup.is_null()) result["cleanup"] = cleanup;
        return result;
    }
    auto current = state.at("current");
    auto& versions = state.at("versions");
    check(current == p.at("expected_release_id"), "Stale release", "REVISION_CONFLICT", {{"current",current}});
    auto id = digest(p.at("release_id"));
    auto transaction = uuid();
    auto log = member(root,"journal.json");
    J journal = J::array();
    auto record = [&](const S& stage) {
        auto now = std::chrono::system_clock::now().time_since_epoch();
        journal.push_back({{"stage",stage},{"operation",op},{"transaction",transaction},
                           {"previous",current},{"release_id",id},
                           {"time_ms",std::chrono::duration_cast<std::chrono::milliseconds>(now).count()}});
        atomic_write(log,journal.dump());
    };
    const bool remove = op == "game.install.remove";
    Path dir;
    J m;
    if (op == "game.install.update") {
        auto product = string(p.at("product"));
        check(products.contains(product) && p.at("platform") == platform,
              "Unsupported product or platform", "CAPABILITY_UNAVAILABLE");
        check(!versions.contains(id), "Already installed. Use rollback.", "REVISION_CONFLICT");
        if (!current.is_null()) check(versions.at(string(current)).at("product") == product,
                                     "Different installed product", "REVISION_CONFLICT");
        auto info = package(p,id,product);
        auto source = absolute_path(p.at("source"));
        m = manifest(source, info);
        auto bytes = verify(source,m);
        auto required = bytes + state.dump().size() + 1024 * 1024;
        auto available = fs::space(root).available;
        if (p.contains("max_bytes")) {
            check(p.at("max_bytes").is_number_unsigned(), "Invalid max_bytes");
            available = std::min(available, p.at("max_bytes").get<std::uintmax_t>());
        }
        check(required <= available, "Insufficient installation budget", "RESOURCE_EXHAUSTED",
              {{"required_bytes",required},{"available_bytes",available}});
        info["directory"] = "version-" + transaction;
        info["bytes"] = bytes;
        dir = version_dir(root, info);
        check(fs::create_directory(dir), "Cannot create private version directory", "EXECUTION_FAILED");
        record("copying");
        fs::copy_file(source / "manifest.json",dir / "manifest.json");
        fault("copying");
        for (auto& file : m.at("files")) {
            auto name = string(file.at("path"));
            auto path = member(dir,name);
            fs::create_directories(path.parent_path());
            fs::copy_file(member(source,name),path);
#ifndef _WIN32
            fs::permissions(path, static_cast<fs::perms>(file.at("mode").get<unsigned>()));
#endif
        }
        record("downloaded");
        versions[id] = info;
    } else {
        check(versions.contains(id), "Version not installed", "NOT_FOUND");
        dir = version_dir(root,versions.at(id));
    }
    auto& info = versions.at(id);
    m = manifest(dir,info);
    verify(dir,m);
    record("verified");
    if (remove) {
        check(J(id) != current || versions.size() == 1, "Switch before removing current version", "REVISION_CONFLICT");
        check(!in_use(dir), "Version is running", "REVISION_CONFLICT");
        receipts[key]["removal"] = {{"release_id",id},{"info",info},{"root",root_proof(root)},
                                    {"identity",sha256(inventory(dir,m).dump())}};
        versions.erase(id);
        if (J(id) == current) state["current"] = nullptr;
    } else {
        probe(dir,string(info.at("product")));
        verify(dir,manifest(dir,info));
        record("probed");
        state["current"] = id;
    }
    state["transaction"] = transaction;
    receipts[key].update({{"digest",fingerprint},{"transaction",transaction},{"current",state.at("current")}});
    fault("before_switch");
    atomic_write(pointer,state.dump());
    fault("after_switch");
    record("switched");
    J cleanup;
    if (remove) cleanup = finish_remove(root,state,receipts.at(key),id);
    else record("confirmed");
    auto result = describe(root,state);
    result["receipt"] = receipts.at(key);
    if (remove) result["cleanup"] = cleanup;
    return result;
}

J schema() {
    return {{"role","installer"},{"platform",platform},{"protocol","1.0"},{"products",products},
            {"operations",operations},{"request","--json stdin"},{"targets","absolute installation roots"},
            {"writes",{"options.idempotency_key","parameters.expected_release_id","parameters.release_id"}},
            {"update",{"product","platform","index_path","trusted_index_sha256","source"}},
            {"optional_update",{"max_bytes"}},{"trust","local pinned index SHA-256 only"},
            {"remove_recovery","replay the identical remove key while its committed journal is current"},
#ifdef B3D_INSTALL_FAULT_TEST
            {"test_build",true}
#else
            {"test_build",false}
#endif
    };
}

J dispatch_local(const J& q) {
    check(q.at("protocol") == "1.0", "Expected protocol 1.0", "UNSUPPORTED_PROTOCOL");
    auto op = string(q.at("operation"));
    check(operations.contains(op) && q.at("parameters").is_object(), "Unknown operation or bad parameters");
    auto& targets = q.at("targets");
    check(targets.is_array() && !targets.empty(), "Installation roots required", "EMPTY_TARGET");
    std::set<Path> roots;
    for (auto& target : targets) check(roots.insert(absolute_path(target)).second, "Duplicate installation root");
    J items = J::array();
    size_t failures = 0;
    S code;
    for (auto& target : targets) {
        try { items.push_back(run(q,target,op)); continue; }
        catch (const Error& e) {
            code = e.code;
            items.push_back({{"target",target},{"error",{{"code",code},{"message",e.what()},{"details",e.details}}}});
        } catch (const J::exception&) {
            code = "INVALID_ARGUMENT";
            items.push_back({{"target",target},{"error",{{"code",code},{"message","Invalid parameters or metadata"}}}});
        } catch (const std::exception&) {
            code = "EXECUTION_FAILED";
            items.push_back({{"target",target},{"error",{{"code",code},{"message","Installation I/O failed"}}}});
        }
        ++failures;
    }
    J result{{"items",items}};
    if (failures) throw Error(failures == items.size() ? code : "PARTIAL", "Installation operation failed",result);
    return result;
}
} // namespace

int main(int argc, char** argv) {
    using namespace b3d;
    J response{{"protocol","1.0"},{"request_id","invalid"},{"success",false}};
    try {
        check(argc == 2, "Expected capabilities, schema or --json");
        S arg = argv[1];
        if (arg == "schema" || arg == "capabilities" || arg == "--capabilities") {
            std::cout << schema().dump() << '\n';
            return 0;
        }
        check(arg == "--json", "Expected --json");
        auto q = parse(S(std::istreambuf_iterator<char>(std::cin),{}));
        response["request_id"] = string(q.at("request_id"));
        response["result"] = dispatch_local(q);
        response["success"] = true;
    } catch (const Error& e) {
        response["error"] = {{"code",e.code},{"message",e.what()},{"details",e.details}};
    } catch (const std::exception&) {
        response["error"] = {{"code","INVALID_ARGUMENT"},{"message","Invalid request"}};
    }
    std::cout << response.dump() << '\n';
    if (response.at("success") == true) return 0;
    const auto& code = response.at("error").at("code");
    if (code == "INVALID_ARGUMENT" || code == "EMPTY_TARGET" || code == "UNSUPPORTED_PROTOCOL") return 2;
    if (code == "CAPABILITY_UNAVAILABLE" || code == "NOT_FOUND") return 3;
    if (code == "PERMISSION_DENIED") return 4;
    if (code == "REVISION_CONFLICT" || code == "IDEMPOTENCY_CONFLICT") return 5;
    if (code == "RESOURCE_EXHAUSTED") return 6;
    return code == "PARTIAL" ? 8 : 7;
}
