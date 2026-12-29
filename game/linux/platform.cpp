#include "platform.hpp"

#include <openssl/evp.h>
#include <openssl/rand.h>
#include <fcntl.h>
#include <sys/file.h>
#include <sys/stat.h>
#include <unistd.h>

#include <algorithm>
#include <cerrno>
#include <memory>

namespace b3d {
namespace {
constexpr std::size_t chunk = 1024 * 1024;

bool missing(int err) { return err == ENOENT || err == ENOTDIR; }

[[noreturn]] void fail(const char* message, int err = errno) {
    const char* code = "EXECUTION_FAILED";
    if (missing(err)) code = "NOT_FOUND";
    if (err == EACCES || err == EPERM || err == ELOOP || err == EROFS)
        code = "PERMISSION_DENIED";
    if (err == ENOSPC || err == EDQUOT || err == EMFILE || err == ENFILE ||
        err == ENOMEM || err == EFBIG)
        code = "RESOURCE_EXHAUSTED";
    throw Error(code, message, {{"errno", err}});
}

struct Descriptor {
    int fd;
    Descriptor(int raw, const char* action) : fd(raw) {
        if (fd == -1) fail(action);
    }
    ~Descriptor() { ::close(fd); }
    Descriptor(const Descriptor&) = delete;
    Descriptor& operator=(const Descriptor&) = delete;

    struct stat inspect() const {
        struct stat info{};
        if (::fstat(fd, &info)) fail("inspect opened file");
        if (!S_ISREG(info.st_mode)) fail("expected regular file", EACCES);
        return info;
    }
    void sync() const {
        while (::fsync(fd)) {
            if (errno != EINTR) fail("sync file or directory");
        }
    }
};

void ensure_parent(const Path& path) {
    std::error_code ec;
    std::filesystem::create_directories(path.parent_path(), ec);
    if (ec) fail("create parent directory", ec.value());
}

template<std::size_t N>
std::string hex(const unsigned char (&data)[N]) {
    constexpr char digits[] = "0123456789abcdef";
    std::string result;
    result.reserve(N * 2);
    for (auto byte : data) {
        result.push_back(digits[byte >> 4]);
        result.push_back(digits[byte & 15]);
    }
    return result;
}
} // namespace

std::string sha256(std::string_view bytes) {
    unsigned char digest[32];
    if (EVP_Digest(bytes.data(), bytes.size(), digest, nullptr, EVP_sha256(), nullptr) != 1)
        throw Error("EXECUTION_FAILED", "OpenSSL SHA-256 failed");
    return hex(digest);
}

std::string uuid() {
    unsigned char id[16];
    if (RAND_bytes(id, sizeof(id)) != 1)
        throw Error("EXECUTION_FAILED", "OpenSSL random generation failed");
    id[6] = (id[6] & 0x0f) | 0x40;
    id[8] = (id[8] & 0x3f) | 0x80;
    auto text = hex(id);
    for (auto pos : {20, 16, 12, 8}) text.insert(pos, "-");
    return text;
}

Path exe_path() {
    std::error_code ec;
    auto path = std::filesystem::read_symlink("/proc/self/exe", ec);
    if (ec) fail("resolve executable path", ec.value());
    return path;
}

Path native_path(const Path& input) {
    if (input.empty() || input.native().find('\0') != std::string::npos)
        throw Error("INVALID_ARGUMENT", "Invalid file path");
    std::error_code ec;
    auto path = std::filesystem::absolute(input, ec);
    if (ec) fail("resolve file path", ec.value());
    return path.lexically_normal();
}

bool file_exists(const Path& input) {
    const auto path = native_path(input);
    struct stat info{};
    if (::lstat(path.c_str(), &info) == 0) return S_ISREG(info.st_mode);
    if (missing(errno)) return false;
    fail("query file");
}

bool remove_file(const Path& input) {
    const auto path = native_path(input);
    if (::unlink(path.c_str()) == 0) return true;
    if (missing(errno)) return false;
    fail("remove file");
}

bool cancellation_requested(const Path& root, const J& request) {
    const auto id = request.find("request_id");
    if (id == request.end() || !id->is_string()) return false;
    const auto& value = id->get_ref<const std::string&>();
    if (value.size() != 37 || !value.starts_with("game_") ||
        value.find_first_not_of("0123456789abcdef", 5) != std::string::npos)
        return false;
    return file_exists(root / (value + ".cancel"));
}

std::string read_file(const Path& path) {
    return read_file(path, 256u * 1024 * 1024);
}

std::string read_file(const Path& input, std::size_t max_bytes) {
    const auto path = native_path(input);
    Descriptor file(::open(path.c_str(), O_RDONLY | O_NOFOLLOW | O_NONBLOCK | O_CLOEXEC),
                    "open file for reading");
    const auto size = file.inspect().st_size;
    if (size < 0 || static_cast<std::size_t>(size) > max_bytes)
        throw Error("RESOURCE_EXHAUSTED", "file exceeds read budget",
                    {{"bytes", size}, {"max_bytes", max_bytes}});
    std::string bytes(static_cast<std::size_t>(size), '\0');
    std::size_t offset{};
    while (offset < bytes.size()) {
        const auto n = ::read(file.fd, bytes.data() + offset, std::min(bytes.size() - offset, chunk));
        if (n < 0 && errno == EINTR) continue;
        if (n < 0) fail("read file");
        if (n == 0) fail("unexpected end of file", EIO);
        offset += static_cast<std::size_t>(n);
    }
    return bytes;
}

void atomic_write(const Path& input, std::string_view bytes) {
    const auto path = native_path(input);
    ensure_parent(path);
    // 同一個目錄描述元貫穿暫存、發布和清理，避免各步驟重新解析父路徑。
    Descriptor dir(::open(path.parent_path().c_str(), O_DIRECTORY | O_RDONLY | O_CLOEXEC),
                   "open staging directory");
    const auto temp = ".tmp-" + uuid();
    Descriptor file(::openat(dir.fd, temp.c_str(), O_CREAT | O_EXCL | O_WRONLY | O_CLOEXEC, 0600),
                    "create staging file");
    try {
        while (!bytes.empty()) {
            const auto n = ::write(file.fd, bytes.data(), std::min(bytes.size(), chunk));
            if (n < 0 && errno == EINTR) continue;
            if (n < 0) fail("write staging file");
            if (n == 0) fail("empty write", EIO);
            bytes.remove_prefix(static_cast<std::size_t>(n));
        }
        file.sync();
        if (::renameat(dir.fd, temp.c_str(), dir.fd, path.filename().c_str()))
            fail("publish staged file");
    } catch (...) {
        ::unlinkat(dir.fd, temp.c_str(), 0);
        throw;
    }
    dir.sync();
}

FileLock::FileLock(const Path& input) {
    const auto path = native_path(input);
    ensure_parent(path);
    auto file = std::make_unique<Descriptor>(
        ::open(path.c_str(), O_CREAT | O_RDWR | O_NOFOLLOW | O_CLOEXEC, 0600), "open lock file");
    const auto info = file->inspect();
    if (info.st_uid != ::geteuid() || (info.st_mode & 0077) || info.st_nlink != 1)
        fail("lock must be private to the current user", EACCES);
    // 每次 open 取得獨立鎖，讓同一宿主的不同執行緒也能互斥。
    while (::flock(file->fd, LOCK_EX)) {
        if (errno != EINTR) fail("lock file");
    }
    handle_ = file.release();
}

FileLock::~FileLock() {
    delete static_cast<Descriptor*>(handle_);
}
} // namespace b3d
