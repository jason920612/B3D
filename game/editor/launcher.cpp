#include <windows.h>
#include <filesystem>
#include <iostream>
#include <string>

namespace fs = std::filesystem;
static std::wstring quote(const std::wstring& arg) {
    std::wstring out=L"\"";
    size_t slashes=0;
    for (wchar_t c:arg) {
        if (c==L'\\') { ++slashes; continue; }
        out.append(c==L'"' ? 2*slashes+1 : slashes,L'\\');
        slashes=0;
        out+=c;
    }
    return out.append(2*slashes,L'\\')+L"\"";
}
int wmain(int argc,wchar_t** argv) {
    wchar_t filename[32768]{};
    if(!GetModuleFileNameW(nullptr,filename,32768)) return 1;
    auto root=fs::path(filename).parent_path();
    bool portable=fs::exists(root/L"game/editor/launcher.py");
#ifdef B3D_EDITOR_ROOT
    if (!portable) root=fs::path(B3D_EDITOR_ROOT).lexically_normal();
#else
    if (!portable) {
        std::cerr<<"CAPABILITY_UNAVAILABLE: missing game/editor/launcher.py\n";
        return 1;
    }
#endif
    auto python=portable ? root/L"python/python.exe" : fs::path(L"python.exe");
    auto args=quote(python.wstring())+L" -I -B "+quote((root/L"game/editor/launcher.py").wstring());
    for(int i=1;i<argc;++i) args+=L" "+quote(argv[i]);
    STARTUPINFOW si{};
    si.cb=sizeof(si);
    PROCESS_INFORMATION pi{};
    if(!CreateProcessW(portable ? python.c_str() : nullptr,args.data(),nullptr,nullptr,TRUE,0,nullptr,nullptr,&si,&pi)) {
        std::cerr<<"CAPABILITY_UNAVAILABLE: Python runtime "<<GetLastError()<<"\n";
        return 1;
    }
    CloseHandle(pi.hThread);
    WaitForSingleObject(pi.hProcess,INFINITE);
    DWORD code=1;
    GetExitCodeProcess(pi.hProcess,&code);
    CloseHandle(pi.hProcess);
    return static_cast<int>(code);
}
