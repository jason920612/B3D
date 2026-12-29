#include "host.hpp"
#ifdef B3D_RENDER
namespace b3d::render { bool windows_alive(); }
#endif
#include <windows.h>
#include <sddl.h>
#include <algorithm>
#include <chrono>
#include <future>
#include <memory>
#include <vector>

namespace b3d {
namespace {
using Clock = std::chrono::steady_clock;
using namespace std::chrono_literals;
constexpr auto idle = 5s;
constexpr DWORD transfer_timeout = 15000;
constexpr DWORD max_frame = 64 * 1024 * 1024;

struct Closer {
    void operator()(HANDLE h) const noexcept { if (h != INVALID_HANDLE_VALUE) CloseHandle(h); }
};
using Handle = std::unique_ptr<void, Closer>;
[[noreturn]] void fail(const char* message, DWORD err = GetLastError()) {
    throw Error(err == ERROR_ACCESS_DENIED ? "PERMISSION_DENIED" : "WORKER_LOST",
                message, {{"win32", err}});
}

// Refuse peers with a different identity or integrity even if a process has
// created a similarly named endpoint. Never impersonate a pipe client.
std::wstring identity(HANDLE process) {
    HANDLE raw{};
    if (!OpenProcessToken(process, TOKEN_QUERY, &raw)) fail("Cannot identify host peer");
    Handle token(raw);
    auto info = [&](TOKEN_INFORMATION_CLASS field) {
        DWORD size{};
        GetTokenInformation(raw, field, nullptr, 0, &size);
        std::vector<char> buffer(size);
        if (!GetTokenInformation(raw, field, buffer.data(), size, &size))
            fail("Cannot read host identity");
        return buffer;
    };
    auto user = info(TokenUser);
    LPWSTR sid{};
    if (!ConvertSidToStringSidW(reinterpret_cast<TOKEN_USER*>(user.data())->User.Sid, &sid))
        fail("Cannot read host SID");
    std::unique_ptr<wchar_t, decltype(&LocalFree)> guard(sid, LocalFree);
    auto label = info(TokenIntegrityLevel);
    auto integrity = reinterpret_cast<TOKEN_MANDATORY_LABEL*>(label.data())->Label.Sid;
    const DWORD level = *GetSidSubAuthority(integrity, *GetSidSubAuthorityCount(integrity) - 1);
    return std::wstring(sid) + L":" + std::to_wstring(level);
}

struct Endpoint {
    std::wstring user = identity(GetCurrentProcess());
    std::wstring name;
    explicit Endpoint(const Path& root) {
        auto key = user + L"|" + exe_path().wstring() + L"|" + root.wstring();
        auto hash = sha256({reinterpret_cast<const char*>(key.data()), key.size()*sizeof(wchar_t)});
        name = L"\\\\.\\pipe\\b3d-game-" + std::wstring(hash.begin(), hash.end());
    }

    void check(HANDLE pipe, bool server) const {
        ULONG pid{};
        if (!(server ? GetNamedPipeServerProcessId(pipe, &pid)
                     : GetNamedPipeClientProcessId(pipe, &pid)))
            fail("Cannot locate host peer");
        Handle peer(OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, FALSE, pid));
        if (!peer || identity(peer.get()) != user) fail("Host identity mismatch", ERROR_ACCESS_DENIED);
        if (server) {
            std::wstring path(32768, L'\0');
            auto size = static_cast<DWORD>(path.size());
            if (!QueryFullProcessImageNameW(peer.get(), 0, path.data(), &size))
                fail("Cannot verify host image");
            path.resize(size);
            if (!std::filesystem::equivalent(path, exe_path()))
                fail("Unexpected host binary", ERROR_ACCESS_DENIED);
        }
    }

    Handle listener(bool first) const {
        auto acl = L"D:P(A;;GA;;;" + user.substr(0, user.find(L':')) + L")";
        PSECURITY_DESCRIPTOR desc{};
        if (!ConvertStringSecurityDescriptorToSecurityDescriptorW(acl.c_str(), SDDL_REVISION_1,
                                                                  &desc, nullptr))
            fail("Cannot protect host endpoint");
        SECURITY_ATTRIBUTES attrs{sizeof(attrs), desc, FALSE};
        Handle pipe(CreateNamedPipeW(name.c_str(), PIPE_ACCESS_DUPLEX | FILE_FLAG_OVERLAPPED |
            (first ? FILE_FLAG_FIRST_PIPE_INSTANCE : 0), PIPE_REJECT_REMOTE_CLIENTS |
            PIPE_TYPE_BYTE | PIPE_WAIT, PIPE_UNLIMITED_INSTANCES, 65536, 65536, 0, &attrs));
        auto error = GetLastError();
        LocalFree(desc);
        if (pipe.get() == INVALID_HANDLE_VALUE) fail("Cannot open host endpoint", error);
        return pipe;
    }
};

struct Pending {
    Handle event{CreateEventW(nullptr, TRUE, FALSE, nullptr)};
    OVERLAPPED io{};
    Pending() {
        if (!event) fail("Cannot allocate pipe event");
        io.hEvent = event.get();
    }
    bool finish(HANDLE pipe, DWORD timeout, DWORD& bytes) {
        // Drain the completion even on timeout: Windows may still own io.
        if (WaitForSingleObject(io.hEvent, timeout) != WAIT_OBJECT_0) CancelIoEx(pipe, &io);
        if (GetOverlappedResult(pipe, &io, &bytes, TRUE)) return true;
        if (GetLastError() == ERROR_OPERATION_ABORTED) return false;
        fail("Host connection lost");
    }
};

// Frames are little-endian byte counts followed by UTF-8. Time out stalled
// transfers on the host, never the simulation between request and response.
void transfer(HANDLE pipe, void* data, DWORD size, bool write, DWORD timeout) {
    auto* pos = static_cast<char*>(data);
    while (size) {
        Pending op;
        DWORD done{};
        BOOL ok = write ? WriteFile(pipe, pos, size, &done, &op.io)
                        : ReadFile(pipe, pos, size, &done, &op.io);
        if (!ok && (GetLastError() != ERROR_IO_PENDING || !op.finish(pipe, timeout, done)))
            fail("Host transfer interrupted");
        if (!done) fail("Unexpected end of host frame", ERROR_BROKEN_PIPE);
        pos += done;
        size -= done;
    }
}
void send_frame(HANDLE pipe, const std::string& frame) {
    if (frame.size() > max_frame)
        throw Error("RESOURCE_EXHAUSTED", "Reduce batch size", {{"max_frame_bytes", max_frame}});
    auto n = static_cast<DWORD>(frame.size());
    transfer(pipe, &n, sizeof(n), true, transfer_timeout);
    transfer(pipe, const_cast<char*>(frame.data()), n, true, transfer_timeout);
}
std::string receive(HANDLE pipe, DWORD timeout) {
    DWORD n{};
    transfer(pipe, &n, sizeof(n), false, timeout);
    if (n > max_frame) throw Error("RESOURCE_EXHAUSTED", "Oversize host frame");
    std::string data(n, '\0');
    transfer(pipe, data.data(), n, false, transfer_timeout);
    return data;
}

void launch(const Path& root) {
    const auto exe = exe_path().wstring();
    // The appended dot prevents a trailing separator escaping the closing quote.
    std::wstring cmd = L"\"" + exe + L"\" --host --root \"" + (root / L".").wstring() + L"\"";
    STARTUPINFOW si{};
    si.cb = sizeof(si);
    PROCESS_INFORMATION pi{};
    if (!CreateProcessW(exe.c_str(), cmd.data(), nullptr, nullptr, FALSE,
                        DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP, nullptr, nullptr, &si, &pi))
        fail("Unable to launch native host");
    CloseHandle(pi.hThread);
    CloseHandle(pi.hProcess);
}

void serve(Handle pipe, const Path& root, const Endpoint& endpoint) {
    try {
        endpoint.check(pipe.get(), false);
        auto raw = receive(pipe.get(), transfer_timeout);
        auto request = parse_request(raw);
        auto reply = dispatch(root, request);
        auto frame = reply.dump();
        if (frame.size() > max_frame) {
            frame = J{{"protocol", "1.0"}, {"request_id", request.at("request_id")}, {"success", false},
                      {"error", {{"code", "RESOURCE_EXHAUSTED"}, {"message", "Reduce batch size"},
                                 {"retryable", false}, {"details", {{"max_frame_bytes", max_frame},
                                  {"dispatch_completed", true}}}}}}.dump();
        }
        send_frame(pipe.get(), frame);
        // Explicit acknowledgement avoids FlushFileBuffers waiting indefinitely.
        char ack{};
        transfer(pipe.get(), &ack, 1, false, transfer_timeout);
    } catch (const std::exception&) {
        // A disconnected client must not terminate other sessions. Never
        // silently replay a dispatched request whose reply failed to arrive.
    }
}
} // namespace

std::string client(const Path& root, const std::string& request) {
    const auto dir = std::filesystem::canonical(root);
    const Endpoint endpoint(dir);
    const auto deadline = Clock::now() + 15s;
    bool started = false;
    for (;;) {
        Handle pipe(CreateFileW(endpoint.name.c_str(), GENERIC_READ | GENERIC_WRITE, 0,
            nullptr, OPEN_EXISTING, FILE_FLAG_OVERLAPPED | SECURITY_SQOS_PRESENT | SECURITY_IDENTIFICATION, nullptr));
        if (pipe.get() != INVALID_HANDLE_VALUE) {
            endpoint.check(pipe.get(), true);
            send_frame(pipe.get(), request);
            auto response = receive(pipe.get(), INFINITE);
            char ack = 1;
            transfer(pipe.get(), &ack, 1, true, transfer_timeout);
            return response;
        }
        auto err = GetLastError();
        if (err != ERROR_PIPE_BUSY && err != ERROR_FILE_NOT_FOUND) fail("Host not accessible", err);
        if (Clock::now() >= deadline) throw Error("WAIT_TIMEOUT", "Native host did not accept request");
        if (err == ERROR_FILE_NOT_FOUND && !started) {
            launch(dir);
            started = true;
        }
        if (err == ERROR_PIPE_BUSY) WaitNamedPipeW(endpoint.name.c_str(), 100);
        else Sleep(10);
    }
}

int host(const Path& root) {
    const auto dir = std::filesystem::canonical(root);
    const Endpoint endpoint(dir);
    std::vector<std::future<void>> jobs;
    auto pipe = endpoint.listener(true);
    auto deadline = Clock::now() + idle;
    for (;;) {
        std::erase_if(jobs, [](auto& job) { return job.wait_for(0ms) == std::future_status::ready; });
        if (!jobs.empty()) deadline = Clock::now() + idle;
#ifdef B3D_RENDER
        if (render::windows_alive()) deadline = Clock::now() + idle;
#endif
        if (Clock::now() >= deadline) return 0;
        if (jobs.size() >= 64) {
            Sleep(10);
            continue;
        }
        Pending op;
        DWORD done{};
        if (!ConnectNamedPipe(pipe.get(), &op.io)) {
            auto err = GetLastError();
            if (err == ERROR_IO_PENDING) {
                if (!op.finish(pipe.get(), 500, done)) continue;
            } else if (err == ERROR_NO_DATA) {
                pipe = endpoint.listener(false);
                continue;
            } else if (err != ERROR_PIPE_CONNECTED) fail("Cannot accept host client", err);
        }
        auto next = endpoint.listener(false);
        jobs.push_back(std::async(std::launch::async, serve, std::move(pipe), std::cref(dir), std::cref(endpoint)));
        pipe = std::move(next);
        deadline = Clock::now() + idle;
    }
}
}
