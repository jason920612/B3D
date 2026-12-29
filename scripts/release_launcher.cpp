// Windows x64 console entry point for the portable B3D runtime.
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <cstdio>
#include <string>

namespace {
// Match the Windows CRT's argv rules, including backslashes before quotes.
void append_arg(std::wstring &cmd, const wchar_t *arg) {
    cmd.push_back(L'"');
    size_t pending = 0;
    for (; *arg; ++arg) {
        if (*arg == L'\\') {
            ++pending;
            continue;
        }
        cmd.append(*arg == L'"' ? 2 * pending + 1 : pending, L'\\');
        pending = 0;
        cmd.push_back(*arg);
    }
    cmd.append(pending * 2, L'\\');
    cmd.push_back(L'"');
}

BOOL WINAPI ctrl_handler(DWORD event) {
    // The Python process receives the same console event and owns cancellation.
    return event == CTRL_C_EVENT || event == CTRL_BREAK_EVENT;
}

int failure(const char *stage, DWORD code) {
    std::fprintf(stderr, "b3d launcher: %s (Windows error %lu)\n", stage, code);
    return 1;
}
}  // namespace

int wmain(int argc, wchar_t **argv) {
    constexpr DWORD capacity = 32768;
    std::wstring python(capacity, L'\0');
    const DWORD size = GetModuleFileNameW(nullptr, python.data(), capacity);
    if (!size || size >= capacity) return failure("cannot locate b3d.exe", GetLastError());
    python.resize(size);
    python.resize(python.find_last_of(L'\\') + 1);
    python += L".runtime\\python\\python.exe";
    std::wstring cmd;
    append_arg(cmd, python.c_str());
    cmd += L" -B -X utf8 -m b3d";
    for (int i = 1; i < argc; ++i) {
        cmd.push_back(L' ');
        append_arg(cmd, argv[i]);
    }

    STARTUPINFOW startup{};
    startup.cb = sizeof(startup);
    PROCESS_INFORMATION child{};
    const DWORD flags = GetConsoleCP() ? 0 : CREATE_NO_WINDOW;
    SetConsoleCtrlHandler(ctrl_handler, TRUE);
    if (!CreateProcessW(python.c_str(), cmd.data(), nullptr, nullptr, TRUE, flags,
                        nullptr, nullptr, &startup, &child)) {
        return failure("cannot start .runtime\\python\\python.exe", GetLastError());
    }
    CloseHandle(child.hThread);
    DWORD code = 1;
    if (WaitForSingleObject(child.hProcess, INFINITE) != WAIT_OBJECT_0 ||
        !GetExitCodeProcess(child.hProcess, &code)) {
        const DWORD error = GetLastError();
        CloseHandle(child.hProcess);
        return failure("cannot read Python exit code", error);
    }
    CloseHandle(child.hProcess);
    return static_cast<int>(code);
}
