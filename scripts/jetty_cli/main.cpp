// Jetty entry point. Use the Windows CRT argv rules from release_launcher.cpp.
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <cstdio>
#include <string>
#include "entry.hpp"

namespace {
void append_arg(std::wstring &cmd, const wchar_t *arg) {
    cmd.push_back(L'"');
    size_t slash = 0;
    for (; *arg; ++arg) {
        if (*arg == L'\\') {
            ++slash;
            continue;
        }
        cmd.append(*arg == L'"' ? slash * 2 + 1 : slash, L'\\');
        slash = 0;
        cmd.push_back(*arg);
    }
    cmd.append(slash * 2, L'\\');
    cmd.push_back(L'"');
}

BOOL WINAPI cancel(DWORD event) {
    // The child on the same console processes cancellation.
    return event == CTRL_C_EVENT || event == CTRL_BREAK_EVENT;
}

int failed(const char *stage, DWORD error) {
    std::fprintf(stderr, "b3d: %s (Windows error %lu)\n", stage, error);
    return 1;
}
}

int wmain(int argc, wchar_t **argv) {
    constexpr DWORD capacity = 32768;
    std::wstring app(capacity, L'\0');
    DWORD length = GetModuleFileNameW(nullptr, app.data(), capacity);
    if (!length || length >= capacity) return failed("cannot locate launcher", GetLastError());
    app.resize(length);
    auto python = app.substr(0, app.find_last_of(L'\\') + 1) + L"editor\\python\\python.exe";
    std::wstring cmd;
    append_arg(cmd, python.c_str());
    cmd += L" -I -B -X utf8 -c ";
    append_arg(cmd, entry);
    cmd.push_back(L' ');
    append_arg(cmd, app.c_str());
    for (int i = 1; i < argc; ++i) {
        cmd.push_back(L' ');
        append_arg(cmd, argv[i]);
    }

    STARTUPINFOW startup{};
    startup.cb = sizeof(startup);
    PROCESS_INFORMATION child{};
    SetConsoleCtrlHandler(cancel, TRUE);
    DWORD flags = GetConsoleCP() ? 0 : CREATE_NO_WINDOW;
    if (!CreateProcessW(python.c_str(), cmd.data(), nullptr, nullptr, TRUE, flags,
                        nullptr, nullptr, &startup, &child))
        return failed("cannot start editor/python/python.exe", GetLastError());
    CloseHandle(child.hThread);
    DWORD code = 1;
    if (WaitForSingleObject(child.hProcess, INFINITE) != WAIT_OBJECT_0 ||
        !GetExitCodeProcess(child.hProcess, &code)) {
        DWORD error = GetLastError();
        CloseHandle(child.hProcess);
        return failed("cannot read CLI exit code", error);
    }
    CloseHandle(child.hProcess);
    return static_cast<int>(code);
}
