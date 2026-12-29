#include "platform.hpp"

#ifndef NOMINMAX
#define NOMINMAX
#endif
#ifndef WIN32_LEAN_AND_MEAN
#define WIN32_LEAN_AND_MEAN
#endif
#include <windows.h>
#include <aclapi.h>
#include <bcrypt.h>

#include <algorithm>
#include <array>
#include <memory>

namespace b3d {
namespace {
constexpr DWORD chunk = 1024 * 1024;

bool missing(DWORD code) {
    return code == ERROR_FILE_NOT_FOUND || code == ERROR_PATH_NOT_FOUND;
}

[[noreturn]] void fail(const char* action, DWORD error = GetLastError()) {
    const char* code = "EXECUTION_FAILED";
    if (missing(error)) code = "NOT_FOUND";
    if (error == ERROR_ACCESS_DENIED || error == ERROR_PRIVILEGE_NOT_HELD)
        code = "PERMISSION_DENIED";
    if (error == ERROR_DISK_FULL || error == ERROR_HANDLE_DISK_FULL ||
        error == ERROR_NOT_ENOUGH_MEMORY || error == ERROR_DISK_QUOTA_EXCEEDED)
        code = "RESOURCE_EXHAUSTED";
    throw Error(code, action, {{"win32_error", error}});
}

struct Close {
    void operator()(HANDLE h) const noexcept { CloseHandle(h); }
};
using Handle = std::unique_ptr<void, Close>;

void ensure_parent(const Path& path) {
    const auto dir = path.parent_path();
    if (dir.empty()) return;
    std::error_code ec;
    std::filesystem::create_directories(dir, ec);
    if (ec) fail("create parent directory", static_cast<DWORD>(ec.value()));
}

// 僅讓目前程序的使用者存取新檔，不從共用父目錄繼承其他人的權限。
struct UserAccess {
    alignas(TOKEN_USER) BYTE token_user[sizeof(TOKEN_USER) + SECURITY_MAX_SID_SIZE]{};
    alignas(DWORD) BYTE acl_buffer[sizeof(ACL) + sizeof(ACCESS_ALLOWED_ACE) + SECURITY_MAX_SID_SIZE]{};
    SECURITY_DESCRIPTOR sd{};
    SECURITY_ATTRIBUTES attributes{sizeof(SECURITY_ATTRIBUTES), &sd, FALSE};

    PSID sid() { return reinterpret_cast<TOKEN_USER*>(token_user)->User.Sid; }

    UserAccess() {
        HANDLE raw{};
        if (!OpenProcessToken(GetCurrentProcess(), TOKEN_QUERY, &raw)) fail("open process token");
        Handle token(raw);
        DWORD bytes{};
        if (!GetTokenInformation(token.get(), TokenUser, token_user, sizeof(token_user), &bytes))
            fail("query process user");
        const auto acl = reinterpret_cast<PACL>(acl_buffer);
        if (!InitializeAcl(acl, sizeof(acl_buffer), ACL_REVISION) ||
            !AddAccessAllowedAce(acl, ACL_REVISION, FILE_ALL_ACCESS, sid()) ||
            !InitializeSecurityDescriptor(&sd, SECURITY_DESCRIPTOR_REVISION) ||
            !SetSecurityDescriptorOwner(&sd, sid(), FALSE) ||
            !SetSecurityDescriptorDacl(&sd, TRUE, acl, FALSE) ||
            !SetSecurityDescriptorControl(&sd, SE_DACL_PROTECTED, SE_DACL_PROTECTED))
            fail("initialize private file permissions");
    }

    // OPEN_ALWAYS 不會改寫既有檔案權限，取得鎖之前先確認同一身分。
    void verify_lock(HANDLE h) {
        PACL acl{};
        PSID owner{};
        PSECURITY_DESCRIPTOR desc{};
        const DWORD rc = GetSecurityInfo(h, SE_FILE_OBJECT,
            OWNER_SECURITY_INFORMATION | DACL_SECURITY_INFORMATION,
            &owner, nullptr, &acl, nullptr, &desc);
        if (rc != ERROR_SUCCESS) fail("read lock permissions", rc);
        std::unique_ptr<void, decltype(&LocalFree)> guard(desc, LocalFree);
        void* ace{};
        if (!owner || !EqualSid(owner, sid()) || !acl || acl->AceCount != 1 ||
            !GetAce(acl, 0, &ace) ||
            static_cast<ACE_HEADER*>(ace)->AceType != ACCESS_ALLOWED_ACE_TYPE ||
            !EqualSid(&static_cast<ACCESS_ALLOWED_ACE*>(ace)->SidStart, sid()))
            fail("lock must be private to the current user", ERROR_ACCESS_DENIED);
    }
};

UserAccess& access() {
    // 物件內部有指向自身的指標，建立後不可移動。
    static UserAccess user;
    return user;
}

void check_file(HANDLE h) {
    BY_HANDLE_FILE_INFORMATION info{};
    if (!GetFileInformationByHandle(h, &info)) fail("inspect opened file");
    if (info.dwFileAttributes & (FILE_ATTRIBUTE_DIRECTORY | FILE_ATTRIBUTE_REPARSE_POINT))
        fail("expected regular file", ERROR_ACCESS_DENIED);
}

void check_crypto(NTSTATUS status) {
    if (!BCRYPT_SUCCESS(status))
        throw Error("EXECUTION_FAILED", "Windows CNG failed", {{"ntstatus", status}});
}

struct Provider {
    BCRYPT_ALG_HANDLE h{};
    Provider() { check_crypto(BCryptOpenAlgorithmProvider(&h, BCRYPT_SHA256_ALGORITHM, nullptr, 0)); }
    ~Provider() { BCryptCloseAlgorithmProvider(h, 0); }
};

template<std::size_t N>
std::string hex(const BYTE (&data)[N]) {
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
    static const Provider provider;
    BCRYPT_HASH_HANDLE raw{};
    check_crypto(BCryptCreateHash(provider.h, &raw, nullptr, 0, nullptr, 0, 0));
    std::unique_ptr<void, decltype(&BCryptDestroyHash)> hash(raw, BCryptDestroyHash);
    while (!bytes.empty()) {
        const auto count = static_cast<DWORD>(std::min<std::size_t>(bytes.size(), chunk));
        const auto data = reinterpret_cast<PUCHAR>(const_cast<char*>(bytes.data()));
        check_crypto(BCryptHashData(raw, data, count, 0));
        bytes.remove_prefix(count);
    }
    BYTE digest[32];
    check_crypto(BCryptFinishHash(raw, digest, sizeof(digest), 0));
    return hex(digest);
}

std::string uuid() {
    BYTE id[16];
    check_crypto(BCryptGenRandom(nullptr, id, sizeof(id), BCRYPT_USE_SYSTEM_PREFERRED_RNG));
    id[6] = (id[6] & 0x0f) | 0x40;
    id[8] = (id[8] & 0x3f) | 0x80;
    auto text = hex(id);
    for (auto pos : {20, 16, 12, 8}) text.insert(pos, "-");
    return text;
}

Path exe_path() {
    std::wstring name(260, L'\0');
    for (;;) {
        DWORD n = GetModuleFileNameW(nullptr, name.data(), static_cast<DWORD>(name.size()));
        if (!n) fail("resolve executable path");
        if (n < name.size()) return Path(name.substr(0, n));
        name.resize(name.size() * 2);
    }
}

Path native_path(const Path& input) {
    // 長路徑模式不解析相對段或正斜線。先正規化，再加本機或 UNC 前綴。
    // 即使目標很短，同一目錄下的 .tmp-UUID 也可能超過 MAX_PATH。
    std::error_code ec;
    auto path = input.is_absolute() ? input : std::filesystem::absolute(input, ec);
    if (ec) fail("resolve file path", static_cast<DWORD>(ec.value()));
    path = path.lexically_normal();
    const auto& value = path.native();
    if (value.starts_with(L"\\\\?\\") || value.starts_with(L"\\\\.\\")) return path;
    if (value.starts_with(L"\\\\")) return Path(L"\\\\?\\UNC\\" + value.substr(2));
    return Path(L"\\\\?\\" + value);
}

bool file_exists(const Path& input) {
    const auto path = native_path(input);
    const DWORD flags = GetFileAttributesW(path.c_str());
    if (flags == INVALID_FILE_ATTRIBUTES) {
        const auto err = GetLastError();
        if (missing(err)) return false;
        fail("query file", err);
    }
    return !(flags & FILE_ATTRIBUTE_DIRECTORY);
}

bool remove_file(const Path& input) {
    const auto path = native_path(input);
    if (DeleteFileW(path.c_str())) return true;
    const auto err = GetLastError();
    if (missing(err)) return false;
    fail("remove file", err);
}

bool cancellation_requested(const Path& root, const J& request) {
    // 常駐宿主可能同時處理多個呼叫者，只接受排程器格式的任務 ID。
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
    HANDLE raw = CreateFileW(path.c_str(), GENERIC_READ, FILE_SHARE_READ | FILE_SHARE_DELETE,
        nullptr, OPEN_EXISTING, FILE_FLAG_OPEN_REPARSE_POINT | FILE_FLAG_SEQUENTIAL_SCAN, nullptr);
    if (raw == INVALID_HANDLE_VALUE) fail("open file for reading");
    Handle h(raw);
    check_file(raw);
    LARGE_INTEGER size{};
    if (!GetFileSizeEx(raw, &size)) fail("query file size");
    if (size.QuadPart < 0 || static_cast<std::size_t>(size.QuadPart) > max_bytes)
        throw Error("RESOURCE_EXHAUSTED", "file exceeds read budget",
                    {{"bytes", size.QuadPart}, {"max_bytes", max_bytes}});
    std::string bytes(static_cast<std::size_t>(size.QuadPart), '\0');
    std::size_t offset = 0;
    while (offset < bytes.size()) {
        const auto count = static_cast<DWORD>(std::min<std::size_t>(bytes.size() - offset, chunk));
        DWORD n{};
        if (!ReadFile(raw, bytes.data() + offset, count, &n, nullptr)) fail("read file");
        if (!n) fail("unexpected end of file", ERROR_HANDLE_EOF);
        offset += n;
    }
    return bytes;
}

void atomic_write(const Path& input, std::string_view bytes) {
    const auto path = native_path(input);
    ensure_parent(path);
    const Path temp = path.parent_path() / (".tmp-" + uuid());
    HANDLE raw = CreateFileW(temp.c_str(), GENERIC_WRITE, 0, &access().attributes,
        CREATE_NEW, FILE_ATTRIBUTE_NORMAL, nullptr);
    if (raw == INVALID_HANDLE_VALUE) fail("create staging file");
    try {
        Handle h(raw);
        while (!bytes.empty()) {
            const auto count = static_cast<DWORD>(std::min<std::size_t>(bytes.size(), chunk));
            DWORD n{};
            if (!WriteFile(raw, bytes.data(), count, &n, nullptr)) fail("write staging file");
            if (!n) fail("empty write", ERROR_WRITE_FAULT);
            bytes.remove_prefix(n);
        }
        if (!FlushFileBuffers(raw)) fail("flush staging file");
        h.reset();
        // 同一目錄與磁碟區，禁止跨磁碟複製降級。失敗保留上一份資料。
        if (!MoveFileExW(temp.c_str(), path.c_str(), MOVEFILE_REPLACE_EXISTING | MOVEFILE_WRITE_THROUGH))
            fail("publish staged file");
    } catch (...) {
        DeleteFileW(temp.c_str());
        throw;
    }
}

FileLock::FileLock(const Path& input) {
    const auto path = native_path(input);
    ensure_parent(path);
    HANDLE raw = CreateFileW(path.c_str(), GENERIC_READ | GENERIC_WRITE,
        FILE_SHARE_READ | FILE_SHARE_WRITE, &access().attributes,
        OPEN_ALWAYS, FILE_FLAG_OPEN_REPARSE_POINT, nullptr);
    if (raw == INVALID_HANDLE_VALUE) fail("open lock file");
    Handle h(raw);
    check_file(raw);
    access().verify_lock(raw);
    OVERLAPPED start{};
    if (!LockFileEx(raw, LOCKFILE_EXCLUSIVE_LOCK, 0, 1, 0, &start)) fail("lock file");
    handle_ = h.release();
}

FileLock::~FileLock() {
    OVERLAPPED start{};
    UnlockFileEx(handle_, 0, 1, 0, &start);
    CloseHandle(handle_);
}
} // namespace b3d
