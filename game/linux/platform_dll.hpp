#pragma once

#include "platform.hpp"
#include <cerrno>
#include <dlfcn.h>
#include <fcntl.h>
#include <sys/mman.h>
#include <unistd.h>

namespace b3d {

class VerifiedDll {
    // 保持描述元到 dlclose 之後，避免載入器重用同名 /proc/self/fd 路徑。
    struct Snapshot {
        int fd = -1;
        ~Snapshot() { if (fd >= 0) ::close(fd); }
    } snapshot_;
    void* image_{};
public:
    VerifiedDll(const char* file, const char* digest) {
        std::string bytes;
        try {
            bytes = read_file(exe_path().parent_path() / file, 64u * 1024 * 1024);
        } catch (const Error& e) {
            if (e.code != "NOT_FOUND") throw;
            throw Error("CAPABILITY_UNAVAILABLE", "Required module unavailable",
                        {{"file",file},{"required_digest",digest}});
        }
        if (bytes.empty() || sha256(bytes) != digest)
            throw Error("EXECUTION_FAILED", "Native module digest mismatch",
                        {{"file",file},{"required_digest",digest}});

        // 只載入已核對摘要的內容，不再從來源路徑開檔。
        const int fd = snapshot_.fd = ::memfd_create(file, MFD_CLOEXEC | MFD_ALLOW_SEALING);
        if (fd < 0)
            throw Error("CAPABILITY_UNAVAILABLE", "Cannot create module snapshot", {{"errno",errno}});
        std::string_view remaining(bytes);
        while (!remaining.empty()) {
            const auto n = ::write(fd, remaining.data(), remaining.size());
            if (n < 0 && errno == EINTR) continue;
            if (n <= 0)
                throw Error("EXECUTION_FAILED", "Cannot write module snapshot", {{"errno",errno}});
            remaining.remove_prefix(static_cast<std::size_t>(n));
        }
        if (::fcntl(fd, F_ADD_SEALS, F_SEAL_WRITE | F_SEAL_SHRINK | F_SEAL_GROW | F_SEAL_SEAL) < 0)
            throw Error("CAPABILITY_UNAVAILABLE", "Cannot seal module snapshot", {{"errno",errno}});
        auto path = "/proc/self/fd/" + std::to_string(fd);
        image_ = ::dlopen(path.c_str(), RTLD_NOW | RTLD_LOCAL);
        if (!image_)
            throw Error("CAPABILITY_UNAVAILABLE", "Failed to load native module", {{"file",file}});
    }
    ~VerifiedDll() { ::dlclose(image_); }
    VerifiedDll(const VerifiedDll&) = delete;
    VerifiedDll& operator=(const VerifiedDll&) = delete;

    template<typename T>
    T lookup(const char* name) const {
        const auto entry = ::dlsym(image_, name);
        if (!entry)
            throw Error("CAPABILITY_UNAVAILABLE", "Native module entry missing", {{"symbol",name}});
        return reinterpret_cast<T>(entry);
    }
};
}
