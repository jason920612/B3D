#include "process.hpp"

#include <windows.h>
#include <algorithm>
#include <array>
#include <thread>
#include <vector>

namespace b3d {
namespace {
// 工作程序平台層。每份租約只啟動一個程序，管道與撤銷事件只交給該程序。
struct Handle {
    HANDLE h = nullptr;
    Handle() = default;
    Handle(const Handle&) = delete;
    Handle& operator=(const Handle&) = delete;
    ~Handle() { reset(); }
    void reset() {
        if (h && h != INVALID_HANDLE_VALUE) CloseHandle(h);
        h = nullptr;
    }
};

void checked(BOOL ok, const char* operation) {
    if (!ok) {
        auto code = GetLastError();
        throw Error("WORKER_LOST", operation, {{"win32", code}});
    }
}

struct Attributes {
    std::vector<unsigned char> storage;
    LPPROC_THREAD_ATTRIBUTE_LIST list;
    Attributes() {
        SIZE_T bytes = 0;
        InitializeProcThreadAttributeList(nullptr, 2, 0, &bytes);
        storage.resize(bytes);
        list = reinterpret_cast<LPPROC_THREAD_ATTRIBUTE_LIST>(storage.data());
        checked(InitializeProcThreadAttributeList(list, 2, 0, &bytes), "attribute list");
    }
    ~Attributes() { DeleteProcThreadAttributeList(list); }
    void set(DWORD_PTR id, void* value, SIZE_T size) {
        checked(UpdateProcThreadAttribute(list, 0, id, value, size, nullptr, nullptr),
                "worker attributes");
    }
};

J exchange(const Path& root, J& request, DWORD& pid, Tick deadline) {
    SECURITY_ATTRIBUTES inherit{sizeof(SECURITY_ATTRIBUTES), nullptr, TRUE};
    Handle child_in, input, child_out, output, errors, revoked, job, process, thread;
    checked(CreatePipe(&child_in.h, &input.h, &inherit, 0), "worker stdin");
    checked(CreatePipe(&output.h, &child_out.h, &inherit, 0), "worker stdout");
    checked(SetHandleInformation(input.h, HANDLE_FLAG_INHERIT, 0), "parent stdin");
    checked(SetHandleInformation(output.h, HANDLE_FLAG_INHERIT, 0), "parent stdout");
    errors.h = CreateFileW(L"NUL", GENERIC_WRITE, FILE_SHARE_READ | FILE_SHARE_WRITE,
                           &inherit, OPEN_EXISTING, 0, nullptr);
    checked(errors.h != INVALID_HANDLE_VALUE, "worker stderr");
    revoked.h = CreateEventW(&inherit, TRUE, FALSE, nullptr);
    checked(revoked.h != nullptr, "lease event");

    // 以啟動屬性直接加入 job，避免程序已建立、但監督者還來不及綁定就失聯的空窗。
    job.h = CreateJobObjectW(nullptr, nullptr);
    checked(job.h != nullptr, "worker job");
    JOBOBJECT_EXTENDED_LIMIT_INFORMATION limits{};
    limits.BasicLimitInformation.LimitFlags =
        JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE | JOB_OBJECT_LIMIT_ACTIVE_PROCESS;
    limits.BasicLimitInformation.ActiveProcessLimit = 1;
    checked(SetInformationJobObject(job.h, JobObjectExtendedLimitInformation,
                                    &limits, sizeof(limits)), "worker isolation");

    HANDLE allowed[]{child_in.h, child_out.h, errors.h, revoked.h};
    Attributes attrs;
    attrs.set(PROC_THREAD_ATTRIBUTE_HANDLE_LIST, allowed, sizeof(allowed));
    attrs.set(PROC_THREAD_ATTRIBUTE_JOB_LIST, &job.h, sizeof(HANDLE));
    STARTUPINFOEXW start{};
    start.StartupInfo.cb = sizeof(start);
    start.StartupInfo.dwFlags = STARTF_USESTDHANDLES;
    start.StartupInfo.hStdInput = child_in.h;
    start.StartupInfo.hStdOutput = child_out.h;
    start.StartupInfo.hStdError = errors.h;
    start.lpAttributeList = attrs.list;
    PROCESS_INFORMATION info{};
    const auto exe = exe_path();
    std::wstring cmd = L"\"" + exe.native() + L"\" --worker --root \"" +
                       (root / L".").native() + L"\"";
    checked(CreateProcessW(exe.c_str(), cmd.data(), nullptr, nullptr, TRUE,
                           EXTENDED_STARTUPINFO_PRESENT | CREATE_NO_WINDOW,
                           nullptr, nullptr, &start.StartupInfo, &info), "start worker");
    process.h = info.hProcess;
    thread.h = info.hThread;
    pid = info.dwProcessId;
    child_in.reset();
    child_out.reset();
    errors.reset();
    request["_lease"]["event"] = reinterpret_cast<std::uintptr_t>(revoked.h);
    request["_lease"]["pid"] = pid;
    auto data = request.dump(-1, ' ', true) + "\n";

    // 逾時包含鎖等待與雙向管道阻塞。撤銷後等待作業結束，才回報可恢復範圍。
    std::jthread watchdog([&] {
        const auto now = GetTickCount64();
        const auto remaining = now < deadline ? DWORD(deadline - now) : 0;
        HANDLE waits[]{process.h, revoked.h};
        if (WaitForMultipleObjects(2, waits, FALSE, remaining) != WAIT_OBJECT_0) {
            SetEvent(revoked.h);
            TerminateJobObject(job.h, ERROR_TIMEOUT);
        }
    });
    try {
        for (std::size_t offset = 0; offset < data.size();) {
            DWORD n = 0;
            DWORD chunk = static_cast<DWORD>(std::min<std::size_t>(65536, data.size() - offset));
            checked(WriteFile(input.h, data.data() + offset, chunk, &n, nullptr), "worker send");
            if (!n) throw Error("WORKER_LOST", "empty worker write");
            offset += n;
        }
        input.reset();
        std::string line;
        std::array<char, 16384> buffer{};
        for (;;) {
            DWORD n = 0;
            if (!ReadFile(output.h, buffer.data(), DWORD(buffer.size()), &n, nullptr)) {
                if (GetLastError() == ERROR_BROKEN_PIPE) break;
                checked(FALSE, "worker receive");
            }
            if (!n) break;
            if (line.size() + n > 64 * 1024 * 1024)
                throw Error("RESOURCE_EXHAUSTED", "worker reply exceeds 64 MiB");
            line.append(buffer.data(), n);
        }
        watchdog.join();
        DWORD code = 0;
        checked(GetExitCodeProcess(process.h, &code), "worker exit");
        if (GetTickCount64() >= deadline)
            throw Error("WORKER_LOST", "worker lease expired", {{"reason", "expired"}});
        if (code != 0)
            throw Error("WORKER_LOST", "worker exited unexpectedly", {{"exit_code", code}});
        auto reply = J::parse(line, nullptr, false);
        if (!reply.is_object() || !reply.contains("ok") || !reply["ok"].is_boolean())
            throw Error("WORKER_LOST", "invalid worker reply");
        if (!reply.contains("lease_id") || reply["lease_id"] != request["_lease"]["id"]) {
            J details{{"reason", "stale_lease"}};
            if (reply["lease_id"].is_string() && reply["lease_id"].get_ref<const std::string&>().size() <= 128)
                details["rejected_lease_id"] = reply["lease_id"];
            throw Error("WORKER_LOST", "late worker result", details);
        }
        if (reply["ok"].get<bool>() ? !reply["item"].is_object() :
            (!reply["error"].is_object() || !reply["error"]["code"].is_string() ||
             !reply["error"]["message"].is_string()))
            throw Error("WORKER_LOST", "incomplete worker reply");
        return reply;
    } catch (...) {
        SetEvent(revoked.h);
        if (watchdog.joinable()) watchdog.join();
        WaitForSingleObject(process.h, INFINITE);
        throw;
    }
}

J recovery(const Path& root, const J& request) {
    auto report = J{{"status", "unavailable"}};
    try {
        auto target = request.at("targets").at(0).get<std::string>();
        const auto op = request.at("operation").get<std::string>();
        if (op == "game.runtime.create" || op == "game.snapshot.restore" ||
            op == "game.replay.verify") return report;
        if (target.empty() || target == "." || target == ".." ||
            target.find_first_not_of("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ"
                                     "0123456789._-") != std::string::npos) return report;
        const auto state = load(root, target);
        Tick last = state.at("tick").get<Tick>();
        report = {{"status", "committed"}, {"instance_id", target},
                  {"last_tick", last}, {"digest", state_digest(state)}};
        if (op == "game.runtime.step") {
            const auto& params = request.at("parameters");
            Tick start = params.at("expected_tick").get<Tick>(), ticks = params.at("ticks").get<Tick>();
            if (start <= UINT64_MAX - ticks && last < start + ticks)
                report["unconfirmed_range"] = J::array({std::max(start, last) + 1, start + ticks});
        }
    } catch (const std::exception&) {
        // 保留失聯主因。未確認的狀態不得推測為已回復。
    }
    return report;
}
} // namespace

void validate_lease(const J& request) {
    if (!request.contains("_lease")) return; // 程序內的獨立測試沒有監護者
    const auto& lease = request.at("_lease");
    const auto event = reinterpret_cast<HANDLE>(lease.at("event").get<std::uintptr_t>());
    if (lease.at("pid") != GetCurrentProcessId() ||
        lease.at("deadline_ms").get<Tick>() <= GetTickCount64() ||
        WaitForSingleObject(event, 0) != WAIT_TIMEOUT)
        throw Error("WORKER_LOST", "worker lease revoked", {{"reason", "stale_lease"}});
}

J supervise(const Path& root, const J& request) {
    const auto lease = request.contains("_lease_id") ?
        request.at("_lease_id").get<std::string>() : uuid();
    Tick timeout = request.value("_timeout_ms", Tick(120000));
    if (!timeout || timeout >= INFINITE || lease.empty())
        throw Error("INVALID_ARGUMENT", "invalid worker lease duration or id");
    auto deadline = GetTickCount64() + timeout;
    J outgoing = request;
    outgoing.erase("_timeout_ms");
    outgoing.erase("_lease_id");
    outgoing["_lease"] = {{"id", lease}, {"deadline_ms", deadline}};
    DWORD pid = 0;
    try {
        auto reply = exchange(root, outgoing, pid, deadline);
        if (!reply.at("ok").get<bool>()) {
            const auto& err = reply.at("error");
            throw Error(err.at("code").get<std::string>(), err.at("message").get<std::string>(),
                        err.value("details", J::object()));
        }
        J item = std::move(reply.at("item"));
        item["worker_pid"] = pid;
        item["lease_id"] = lease;
        return item;
    } catch (Error& e) {
        if (!e.details.is_object()) e.details = J::object();
        e.details["worker_pid"] = pid;
        e.details["lease_id"] = lease;
        if (e.code == "WORKER_LOST") {
            e.details["lease_revoked"] = true;
            e.details["recovery"] = recovery(root, request);
        }
        throw;
    }
}
} // namespace b3d
