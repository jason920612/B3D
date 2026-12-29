#include "process.hpp"

#include <algorithm>
#include <array>
#include <cerrno>
#include <chrono>
#include <climits>
#include <fcntl.h>
#include <poll.h>
#include <signal.h>
#include <sys/syscall.h>
#include <sys/prctl.h>
#include <sys/socket.h>
#include <sys/wait.h>
#include <unistd.h>

namespace b3d {
namespace {
Tick now_ms() {
    using namespace std::chrono;
    return duration_cast<milliseconds>(steady_clock::now().time_since_epoch()).count();
}

[[noreturn]] void lost(const char* operation) {
    throw Error("WORKER_LOST", operation, {{"errno", errno}});
}

struct Descriptor {
    int fd;
    explicit Descriptor(int fd) : fd(fd) {}
    Descriptor(const Descriptor&) = delete;
    Descriptor& operator=(const Descriptor&) = delete;
    ~Descriptor() { reset(); }
    void reset() {
        if (fd >= 0) close(fd);
        fd = -1;
    }
};

// 未完成的工作一律先終止、回收，再讓呼叫端讀取最後提交的狀態。
struct Worker {
    pid_t pid;
    ~Worker() {
        if (pid > 0) {
            kill(pid, SIGKILL);
            while (waitpid(pid, nullptr, 0) < 0 && errno == EINTR) {}
        }
    }
    void finish() {
        int status;
        while (waitpid(pid, &status, 0) < 0) {
            if (errno != EINTR) lost("worker exit");
        }
        pid = -1;
        if (!WIFEXITED(status) || WEXITSTATUS(status) != 0)
            throw Error("WORKER_LOST", "worker exited unexpectedly",
                        {{"exit_code", WIFEXITED(status) ? WEXITSTATUS(status) : 128 + WTERMSIG(status)}});
    }
};

void await_ready(int fd, short events, Tick deadline) {
    pollfd p{fd, events, 0};
    for (;;) {
        const auto now = now_ms();
        if (now >= deadline)
            throw Error("WORKER_LOST", "worker lease expired", {{"reason", "expired"}});
        const int timeout = static_cast<int>(std::min<Tick>(deadline - now, INT_MAX));
        const int ready = poll(&p, 1, timeout);
        if (ready > 0) return;
        if (ready < 0 && errno != EINTR) lost("poll worker");
    }
}

J exchange(const Path& root, J& request, pid_t& pid, Tick deadline) {
    int sockets[2];
    if (socketpair(AF_UNIX, SOCK_STREAM | SOCK_CLOEXEC, 0, sockets)) lost("worker socket");
    Descriptor channel(sockets[0]), child(sockets[1]);
    const auto exe = exe_path();
    const auto* binary = exe.c_str();
    const auto* directory = root.c_str();
    const auto parent = getpid();
    pid = fork();
    if (pid < 0) lost("start worker");
    if (!pid) {
        // 宿主可能有其他執行緒，exec 前不碰配置器，也不繼承其他工作的檔案。
        if (prctl(PR_SET_PDEATHSIG, SIGKILL) || getppid() != parent) _exit(126);
        const int io = fcntl(child.fd, F_DUPFD_CLOEXEC, 3);
        const int null = open("/dev/null", O_WRONLY);
        if (io < 0 || null < 0 || dup2(null, STDERR_FILENO) < 0 ||
            dup2(io, STDIN_FILENO) < 0 || dup2(io, STDOUT_FILENO) < 0 ||
            close_range(3, UINT_MAX, 0) != 0) _exit(126);
        execl(binary, binary, "--worker", "--root", directory, static_cast<char*>(nullptr));
        _exit(127);
    }
    Worker worker{pid};
    child.reset();
    Descriptor process(static_cast<int>(syscall(SYS_pidfd_open, pid, 0)));
    if (process.fd < 0) lost("open worker pidfd");

    request["_lease"]["pid"] = pid;
    request["_lease"]["parent"] = parent;
    const auto data = request.dump(-1, ' ', true) + "\n";
    for (std::size_t pos = 0; pos < data.size();) {
        await_ready(channel.fd, POLLOUT, deadline);
        const auto n = send(channel.fd, data.data() + pos, data.size() - pos, MSG_DONTWAIT | MSG_NOSIGNAL);
        if (n < 0 && (errno == EAGAIN || errno == EINTR)) continue;
        if (n <= 0) lost("worker send");
        pos += n;
    }
    shutdown(channel.fd, SHUT_WR);
    std::string line;
    std::array<char, 16384> buffer;
    for (;;) {
        await_ready(channel.fd, POLLIN, deadline);
        const auto n = recv(channel.fd, buffer.data(), buffer.size(), MSG_DONTWAIT);
        if (n < 0 && (errno == EAGAIN || errno == EINTR)) continue;
        if (n < 0) lost("worker receive");
        if (!n) break;
        if (line.size() + n > 64 * 1024 * 1024)
            throw Error("RESOURCE_EXHAUSTED", "worker reply exceeds 64 MiB");
        line.append(buffer.data(), n);
    }
    await_ready(process.fd, POLLIN, deadline);
    worker.finish();
    if (now_ms() >= deadline)
        throw Error("WORKER_LOST", "worker lease expired", {{"reason", "expired"}});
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
    if (!request.contains("_lease")) return;
    const auto& lease = request.at("_lease");
    if (lease.at("pid") != getpid() || lease.at("parent") != getppid() ||
        lease.at("deadline_ms").get<Tick>() <= now_ms())
        throw Error("WORKER_LOST", "worker lease revoked", {{"reason", "stale_lease"}});
}

J supervise(const Path& root, const J& request) {
    const auto lease = request.contains("_lease_id") ?
        request.at("_lease_id").get<std::string>() : uuid();
    Tick timeout = request.value("_timeout_ms", Tick(120000));
    if (!timeout || timeout >= UINT32_MAX || lease.empty())
        throw Error("INVALID_ARGUMENT", "invalid worker lease duration or id");
    auto deadline = now_ms() + timeout;
    J outgoing = request;
    outgoing.erase("_timeout_ms");
    outgoing.erase("_lease_id");
    outgoing["_lease"] = {{"id", lease}, {"deadline_ms", deadline}};
    pid_t pid = 0;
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
