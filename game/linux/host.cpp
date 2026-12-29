#include "host.hpp"
#include <algorithm>
#include <cerrno>
#include <chrono>
#include <cstddef>
#include <fcntl.h>
#include <future>
#include <memory>
#include <poll.h>
#include <spawn.h>
#include <sys/socket.h>
#include <sys/un.h>
#include <thread>
#include <type_traits>
#include <unistd.h>
#include <utility>
#include <vector>

namespace b3d {
namespace {
using Clock = std::chrono::steady_clock;
using namespace std::chrono_literals;
constexpr int timeout_ms = 15000;
constexpr std::uint32_t max_frame = 64 * 1024 * 1024;

[[noreturn]] void fail(const char* message, int err = errno) {
    throw Error(err == EPERM || err == EACCES ? "PERMISSION_DENIED" : "WORKER_LOST",
                message, {{"errno", err}});
}

struct Socket {
    int fd;
    explicit Socket(int raw = socket(AF_UNIX, SOCK_STREAM | SOCK_CLOEXEC | SOCK_NONBLOCK, 0))
        : fd(raw) {
        if (fd < 0) fail("Cannot create host socket");
    }
    Socket(Socket&& other) noexcept : fd(std::exchange(other.fd, -1)) {}
    ~Socket() { if (fd >= 0) close(fd); }
};

// Linux 抽象 socket 隨最後一個描述符關閉而消失，無需刪除可能屬於另一宿主的檔案。
struct Endpoint {
    sockaddr_un address{};
    socklen_t size{};
    explicit Endpoint(const Path& dir) {
        auto name = "b3d-game-" + sha256(J::array({geteuid(), getegid(), exe_path().native(),
                                                 dir.native()}).dump());
        address.sun_family = AF_UNIX;
        if (name.size() >= sizeof(address.sun_path)) fail("Invalid host endpoint", ENAMETOOLONG);
        std::copy(name.begin(), name.end(), address.sun_path + 1);
        size = static_cast<socklen_t>(offsetof(sockaddr_un, sun_path) + 1 + name.size());
    }
    const sockaddr* addr() const { return reinterpret_cast<const sockaddr*>(&address); }
};

void check_peer(int fd, bool server) {
    ucred peer{};
    socklen_t len = sizeof(peer);
    if (getsockopt(fd, SOL_SOCKET, SO_PEERCRED, &peer, &len)) fail("Cannot identify host peer");
    if (peer.uid != geteuid() || peer.gid != getegid()) fail("Host identity mismatch", EACCES);
    if (server) {
        std::error_code ec;
        if (!std::filesystem::equivalent("/proc/" + std::to_string(peer.pid) + "/exe",
                                         "/proc/self/exe", ec))
            fail("Unexpected host binary", EACCES);
    }
}

bool ready(int fd, short events, int timeout) {
    pollfd p{fd, events, 0};
    int result;
    do { result = poll(&p, 1, timeout); } while (result < 0 && errno == EINTR);
    if (result < 0) fail("Cannot poll host connection");
    return result != 0;
}

template<class Byte>
void transfer(int fd, Byte* data, std::size_t size, int timeout = timeout_ms) {
    constexpr bool write = std::is_const_v<Byte>;
    while (size) {
        if (!ready(fd, write ? POLLOUT : POLLIN, timeout)) fail("Host transfer timeout", ETIMEDOUT);
        ssize_t done;
        if constexpr (write) done = send(fd, data, size, MSG_NOSIGNAL);
        else done = recv(fd, data, size, 0);
        if (done < 0 && (errno == EINTR || errno == EAGAIN)) continue;
        if (done <= 0) fail("Host connection lost", done ? errno : EPIPE);
        data += done;
        size -= done;
        timeout = timeout_ms;
    }
}

void send_frame(int fd, const std::string& frame) {
    if (frame.size() > max_frame)
        throw Error("RESOURCE_EXHAUSTED", "Reduce batch size", {{"max_frame_bytes", max_frame}});
    const auto length = static_cast<std::uint32_t>(frame.size());
    transfer(fd, reinterpret_cast<const char*>(&length), sizeof(length));
    transfer(fd, frame.data(), length);
}
std::string receive(int fd, int timeout) {
    std::uint32_t length{};
    transfer(fd, reinterpret_cast<char*>(&length), sizeof(length), timeout);
    if (length > max_frame) throw Error("RESOURCE_EXHAUSTED", "Oversize host frame");
    std::string data(length, '\0');
    transfer(fd, data.data(), length);
    return data;
}

void launch(const Path& root) {
    posix_spawn_file_actions_t actions;
    posix_spawnattr_t attrs;
    if (int err = posix_spawn_file_actions_init(&actions)) fail("Cannot set host descriptors", err);
    auto free_actions = std::unique_ptr<posix_spawn_file_actions_t, decltype(&posix_spawn_file_actions_destroy)>(
        &actions, posix_spawn_file_actions_destroy);
    if (int err = posix_spawnattr_init(&attrs)) fail("Cannot set host attributes", err);
    auto free_attrs = std::unique_ptr<posix_spawnattr_t, decltype(&posix_spawnattr_destroy)>(
        &attrs, posix_spawnattr_destroy);
    if (int err = posix_spawnattr_setflags(&attrs, POSIX_SPAWN_SETSID)) fail("Cannot detach host", err);
    for (int i = 0; i < 3; ++i)
        if (int err = posix_spawn_file_actions_addopen(&actions, i, "/dev/null", O_RDWR, 0))
            fail("Cannot detach host I/O", err);
    if (int err = posix_spawn_file_actions_addclosefrom_np(&actions, 3)) fail("Cannot isolate host", err);
    auto exe = exe_path().native(), dir = root.native();
    char mode[] = "--host", flag[] = "--root";
    char* argv[]{exe.data(), mode, flag, dir.data(), nullptr};
    pid_t pid{};
    if (int err = posix_spawn(&pid, "/proc/self/exe", &actions, &attrs, argv, environ))
        fail("Unable to launch native host", err);
}

void serve(Socket peer, const Path& dir) {
    try {
        check_peer(peer.fd, false);
        auto request = parse_request(receive(peer.fd, timeout_ms));
        auto frame = dispatch(dir, request).dump();
        if (frame.size() > max_frame)
            frame = failure(request.at("request_id"), Error("RESOURCE_EXHAUSTED", "Reduce batch size",
                            {{"max_frame_bytes", max_frame}, {"dispatch_completed", true}})).dump();
        send_frame(peer.fd, frame);
    } catch (const std::exception&) {
        // 單一連線中斷不影響其他工作，也不自動重播已派送的請求。
    }
}
} // namespace

std::string client(const Path& root, const std::string& request) {
    const auto dir = std::filesystem::canonical(root);
    Endpoint endpoint(dir);
    const auto deadline = Clock::now() + 15s;
    bool started = false;
    do {
        Socket peer;
        if (!connect(peer.fd, endpoint.addr(), endpoint.size)) {
            check_peer(peer.fd, true);
            send_frame(peer.fd, request);
            return receive(peer.fd, -1); // 模擬時間不限，收到第一個回應位元組後才計時。
        }
        int err = errno;
        if (err != ECONNREFUSED && err != EAGAIN && err != EINTR) fail("Host not accessible", err);
        if (err == ECONNREFUSED && !started) {
            launch(dir);
            started = true;
        }
        std::this_thread::sleep_for(10ms);
    } while (Clock::now() < deadline);
    throw Error("WAIT_TIMEOUT", "Native host did not accept request");
}

int host(const Path& root) {
    const auto dir = std::filesystem::canonical(root);
    Endpoint endpoint(dir);
    Socket listener;
    if (bind(listener.fd, endpoint.addr(), endpoint.size)) {
        if (errno == EADDRINUSE) return 0;
        fail("Cannot bind host endpoint");
    }
    if (listen(listener.fd, 64)) fail("Cannot listen on host endpoint");
    std::vector<std::future<void>> jobs;
    auto deadline = Clock::now() + 5s;
    for (;;) {
        if (!jobs.empty()) deadline = Clock::now() + 5s;
        std::erase_if(jobs, [](auto& job) { return job.wait_for(0ms) == std::future_status::ready; });
        if (jobs.size() >= 64) {
            std::this_thread::sleep_for(10ms);
            continue;
        }
        if (!ready(listener.fd, POLLIN, 250)) {
            if (Clock::now() >= deadline) return 0;
            continue;
        }
        int fd = accept4(listener.fd, nullptr, nullptr, SOCK_CLOEXEC | SOCK_NONBLOCK);
        if (fd < 0 && (errno == EINTR || errno == EAGAIN || errno == ECONNABORTED)) continue;
        jobs.push_back(std::async(std::launch::async, serve, Socket(fd), std::cref(dir)));
    }
}
} // namespace b3d
