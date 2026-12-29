#include "platform.hpp"
#include <fcntl.h>
#include <sys/file.h>
#include <sys/stat.h>
#include <sys/wait.h>
#include <unistd.h>
#include <iostream>

using namespace b3d;

static void check(bool ok, const char* what) {
    if (!ok) throw std::runtime_error(what);
}

template<class F>
static void expect_error(F fn, std::string_view code) {
    try {
        fn();
    } catch (const Error& e) {
        if (e.code == code) return;
        throw;
    }
    throw std::runtime_error("expected platform exception");
}

int main() try {
    check(sha256("abc") == "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad",
          "SHA-256");
    const auto id = uuid();
    check(id != uuid() && id.size() == 36 && id[14] == '4' &&
          std::string_view("89ab").find(id[19]) != std::string_view::npos, "UUID");
    const Path dir = std::filesystem::temp_directory_path() / ("B3D 測試-" + id);
    const Path path = dir / "state";
    const Path lock = dir / "state.lock";
    check(std::filesystem::create_directory(dir), "temporary directory");
    check(!file_exists(path) && !remove_file(path), "absent file");
    expect_error([&]{ read_file(path); }, "NOT_FOUND");
    const std::string task = "game_0123456789abcdef0123456789abcdef";
    atomic_write(dir / (task + ".cancel"), "");
    check(cancellation_requested(dir, {{"request_id", task}}) &&
          !cancellation_requested(dir, {{"request_id", "./" + task}}), "task-local cancellation");
    check(remove_file(dir / (task + ".cancel")), "remove cancellation marker");

    std::string binary(1024 * 1024 + 5, 'x');
    binary.front() = '\0';
    atomic_write(path, binary);
    check(read_file(path, binary.size()) == binary, "bounded binary read");
    expect_error([&]{ read_file(path, binary.size() - 1); }, "RESOURCE_EXHAUSTED");
    std::filesystem::create_symlink(path, dir / "link");
    expect_error([&]{ read_file(dir / "link"); }, "PERMISSION_DENIED");
    check(remove_file(dir / "link"), "unlink");
    const int old = ::open(path.c_str(), O_RDONLY);
    check(old >= 0, "open previous state");
    atomic_write(path, "new");
    char byte{};
    check(::read(old, &byte, 1) == 1 && byte == '\0' && read_file(path) == "new", "atomic replace");
    ::close(old);
    {
        FileLock held(lock);
        const auto pid = ::fork();
        check(pid >= 0, "fork");
        if (pid == 0) {
            const int fd = ::open(lock.c_str(), O_RDWR);
            ::_exit(fd >= 0 && ::flock(fd, LOCK_EX | LOCK_NB) < 0 && errno == EWOULDBLOCK ? 0 : 1);
        }
        int status{};
        check(::waitpid(pid, &status, 0) == pid && WIFEXITED(status) && WEXITSTATUS(status) == 0,
              "lock excludes another process");
    }
    { FileLock reacquired(lock); }
    check(::chmod(lock.c_str(), 0644) == 0, "change permissions");
    expect_error([&]{ FileLock rejected(lock); }, "PERMISSION_DENIED");
    check(remove_file(lock) && remove_file(path) && std::filesystem::remove(dir), "cleanup");
    return 0;
} catch (const std::exception& error) {
    std::cerr << error.what() << '\n';
    return 1;
}
