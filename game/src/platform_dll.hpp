#pragma once

#include "api.hpp"
#ifndef NOMINMAX
#define NOMINMAX
#endif
#include <windows.h>
#include <cstring>
#include <memory>

namespace b3d {

// The caller supplies a filename from the compiled-in allowlist only. Keep
// the exact file open without write/delete sharing across verification/load.
class VerifiedDll {
    HMODULE image_{};
public:
    VerifiedDll(const char* file, const char* digest) {
        const auto path = exe_path().parent_path() / file;
        const auto raw = CreateFileW(path.c_str(), GENERIC_READ, FILE_SHARE_READ,
            nullptr, OPEN_EXISTING, FILE_FLAG_OPEN_REPARSE_POINT, nullptr);
        if (raw == INVALID_HANDLE_VALUE) {
            throw Error("CAPABILITY_UNAVAILABLE", "Required module unavailable",
                        {{"file",file},{"required_digest",digest},{"win32",GetLastError()}});
        }
        std::unique_ptr<void, decltype(&CloseHandle)> guard(raw, CloseHandle);
        BY_HANDLE_FILE_INFORMATION info{};
        if (!GetFileInformationByHandle(raw, &info) ||
            (info.dwFileAttributes & (FILE_ATTRIBUTE_DIRECTORY | FILE_ATTRIBUTE_REPARSE_POINT)) ||
            info.nFileSizeHigh || !info.nFileSizeLow || info.nFileSizeLow > 64u * 1024 * 1024) {
            throw Error("PERMISSION_DENIED", "Invalid native module file", {{"file",file}});
        }
        std::string bytes(info.nFileSizeLow, char{});
        DWORD n{};
        if (!ReadFile(raw, bytes.data(), info.nFileSizeLow, &n, nullptr) ||
            n != info.nFileSizeLow || sha256(bytes) != digest) {
            throw Error("EXECUTION_FAILED", "Native module digest mismatch",
                        {{"file",file},{"required_digest",digest}});
        }
        image_ = LoadLibraryExW(path.c_str(), nullptr, LOAD_LIBRARY_SEARCH_SYSTEM32);
        if (!image_) {
            throw Error("CAPABILITY_UNAVAILABLE", "Failed to load native module",
                        {{"file",file},{"win32",GetLastError()}});
        }
    }
    ~VerifiedDll() { FreeLibrary(image_); }
    VerifiedDll(const VerifiedDll&) = delete;
    VerifiedDll& operator=(const VerifiedDll&) = delete;

    template<typename T>
    T lookup(const char* name) const {
        const auto entry = GetProcAddress(image_, name);
        if (!entry) throw Error("CAPABILITY_UNAVAILABLE", "Native module entry missing", {{"symbol",name}});
        static_assert(sizeof(entry) == sizeof(T));
        T function;
        std::memcpy(&function, &entry, sizeof(function));
        return function;
    }
};
}
