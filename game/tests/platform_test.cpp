#include "platform.hpp"

#ifndef NOMINMAX
#define NOMINMAX
#endif
#include <windows.h>
#include <iostream>

using namespace b3d;

static void check(bool success, const char* description) {
    if (!success) throw std::runtime_error(description);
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

int wmain(int argc, wchar_t** argv) try {
    if (argc == 3) {
        const Path dir(argv[1]);
        HANDLE ready = OpenEventW(EVENT_MODIFY_STATE, FALSE, argv[2]);
        check(ready && SetEvent(ready), "signal parent");
        CloseHandle(ready);
        FileLock lock(dir / "state.lock");
        check(read_file(dir / "state") == "parent", "parent commit visible to child");
        atomic_write(dir / "state", "child");
        return 0;
    }

    check(sha256("") == "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855", "empty SHA-256");
    check(sha256("abc") == "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad", "SHA-256");
    const auto id = uuid();
    check(id != uuid() && id.size() == 36 && id[14] == '4' &&
          std::string_view("89ab").find(id[19]) != std::string_view::npos, "UUID version / variant");
    const Path dir = std::filesystem::temp_directory_path() / (L"B3D 測試-" + Path(id).wstring());
    const Path path = dir / "state";
    const Path deep = dir / std::wstring(120, L'a') / std::wstring(120, L'b');
    check(deep.native().size() > MAX_PATH, "exercise extended path");
    const auto deep_file = deep / "head.bin";
    {
        FileLock deep_lock(deep / "history.lock");
        atomic_write(deep_file, "first");
        atomic_write(deep_file, "second");
        check(file_exists(deep_file) && read_file(native_path(deep_file)) == "second",
              "long-path atomic replacement");
    }
    check(remove_file(deep_file) && remove_file(deep / "history.lock") &&
          std::filesystem::remove(native_path(deep)) &&
          std::filesystem::remove(native_path(deep.parent_path())), "long-path cleanup");
    check(!file_exists(path) && !remove_file(path), "new file missing");
    const std::string task = "game_0123456789abcdef0123456789abcdef";
    const J request{{"request_id", task}};
    check(!cancellation_requested(dir, request), "no cancellation marker");
    atomic_write(dir / (task + ".cancel"), "");
    check(cancellation_requested(dir, request) &&
          !cancellation_requested(dir, {{"request_id", task + "b"}}) &&
          !cancellation_requested(dir, {{"request_id", "./" + task}}), "task-local cancellation");
    check(remove_file(dir / (task + ".cancel")), "remove cancellation marker");
    expect_error([&]{ read_file(path); }, "NOT_FOUND");
    std::string binary(1024 * 1024 + 5, 'x');
    binary.front() = '\0';
    binary.back() = '\n';
    atomic_write(path, binary);
    check(read_file(path, binary.size()) == binary, "binary multi-chunk roundtrip");
    expect_error([&]{ read_file(path, binary.size() - 1); }, "RESOURCE_EXHAUSTED");

    // 以未分享刪除權的舊讀者，強制發布失敗。
    HANDLE reader = CreateFileW(path.c_str(), GENERIC_READ, FILE_SHARE_READ,
                                 nullptr, OPEN_EXISTING, FILE_ATTRIBUTE_NORMAL, nullptr);
    check(reader != INVALID_HANDLE_VALUE, "open old file");
    bool rejected = false;
    try { atomic_write(path, "must not publish"); }
    catch (const Error&) { rejected = true; }
    CloseHandle(reader);
    check(rejected && read_file(path) == binary, "failed publication preserves data");
    atomic_write(path, "");
    check(read_file(path, 0).empty(), "empty file");

    const auto name = L"Local\\b3d-test-" + Path(id).wstring();
    HANDLE ready = CreateEventW(nullptr, TRUE, FALSE, name.c_str());
    check(ready != nullptr, "create child event");
    PROCESS_INFORMATION proc{};
    {
        FileLock lock(dir / "state.lock");
        const auto exe = exe_path();
        auto cmd = L"\"" + exe.native() + L"\" \"" + dir.native() + L"\" " + name;
        STARTUPINFOW startup{};
        startup.cb = sizeof(startup);
        check(CreateProcessW(exe.c_str(), cmd.data(), nullptr, nullptr, FALSE, CREATE_NO_WINDOW,
                             nullptr, nullptr, &startup, &proc) != FALSE, "start child");
        CloseHandle(proc.hThread);
        check(WaitForSingleObject(ready, 15000) == WAIT_OBJECT_0, "child startup");
        CloseHandle(ready);
        check(WaitForSingleObject(proc.hProcess, 100) == WAIT_TIMEOUT, "child waits for file lock");
        atomic_write(path, "parent");
    }
    DWORD status{};
    check(WaitForSingleObject(proc.hProcess, 15000) == WAIT_OBJECT_0 &&
          GetExitCodeProcess(proc.hProcess, &status) && status == 0, "child acquired lock");
    CloseHandle(proc.hProcess);
    check(read_file(path) == "child", "child commit visible to parent");
    check(remove_file(path) && remove_file(dir / "state.lock"), "release all handles");
    check(std::filesystem::remove(dir), "no leftover temporary files");
    std::cout << "platform: SHA-256, UUID, private lock, bounded reads, atomic publication passed\n";
    return 0;
} catch (const Error& e) {
    std::cerr << e.code << " " << e.what() << " " << e.details << "\n";
    return 1;
} catch (const std::exception& e) {
    std::cerr << e.what() << "\n";
    return 1;
}
