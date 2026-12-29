#include "module.hpp"
#include "hud.hpp"
#include "island.hpp"
#include "frame.hpp"
#include "trace.hpp"
#include "save.hpp"
#include "audio/island.hpp"
#include "assets/loader.hpp"
#include "src/platform.hpp"
#include "src/fixed_rate.hpp"
#ifdef B3D_HAS_WORLD
#include "world/stream.hpp"
#endif
#include <chrono>

namespace b3d::play {
namespace {
LRESULT CALLBACK dispatch_window(HWND window,UINT msg,WPARAM wp,LPARAM lp) {
    if(msg==WM_NCCREATE) {
        auto c=reinterpret_cast<CREATESTRUCTW*>(lp);
        SetWindowLongPtrW(window,GWLP_USERDATA,reinterpret_cast<LONG_PTR>(c->lpCreateParams));
    }
    auto input=reinterpret_cast<Device*>(GetWindowLongPtrW(window,GWLP_USERDATA));
    if(input) input->message(window,msg,wp,lp);
    if(msg==WM_ERASEBKGND) return 1;
    if(msg==WM_DESTROY) {PostQuitMessage(0);return 0;}
    return DefWindowProcW(window,msg,wp,lp);
}
struct Canvas {
    static constexpr int w=960,h=540;
    HDC memory=CreateCompatibleDC(nullptr);
    HBITMAP bmp{};
    HGDIOBJ prior{};
    void* pixels{};
    Canvas() {
        BITMAPINFO bi{};
        auto& b=bi.bmiHeader;
        b.biSize=sizeof(b);
        b.biWidth=w;b.biHeight=-h;b.biPlanes=1;b.biBitCount=32;
        bmp=CreateDIBSection(memory,&bi,DIB_RGB_COLORS,&pixels,nullptr,0);
        if(!bmp) throw Error("CAPABILITY_UNAVAILABLE","Cannot allocate island framebuffer");
        prior=SelectObject(memory,bmp);
    }
    ~Canvas() {SelectObject(memory,prior);DeleteObject(bmp);DeleteDC(memory);}
    void show(HWND window,Device& input,PlayerFrame& painter,const J& s,const J& content) {
        auto scene=island_scene(s);
        if(!content.empty()) merge_island_asset(scene,s,content);
        GdiFlush();
        painter.draw(static_cast<uint32_t*>(pixels),w,h,scene,s);
        input.draw(memory,w,h,observe(s));
        if(painter.wants_capture()) {
            GdiFlush();
            painter.capture(static_cast<const uint32_t*>(pixels),w,h,s);
        }
        RECT rect{};
        GetClientRect(window,&rect);
        HDC screen=GetDC(window);
        StretchBlt(screen,0,0,rect.right,rect.bottom,memory,0,0,w,h,SRCCOPY);
        ReleaseDC(window,screen);
    }
};
}
J play_window(J& s,const Path& root,const Path& trace,const Path& replay,const PlayerOptions& options) {
    Device input;
    PlayerFrame painter(options);
    Trace file(s,trace,replay);
    auto id=s.at("instance_id").get<std::string>();
    auto title=L"B3D Island | "+std::wstring(id.begin(),id.end());
    WNDCLASSW wc{};
    wc.hInstance=GetModuleHandleW(nullptr);
    wc.lpfnWndProc=dispatch_window;
    wc.lpszClassName=L"B3DIsland";
    wc.hCursor=LoadCursorW(nullptr,IDC_ARROW);
    RegisterClassW(&wc);
    RECT rect{0,0,1280,720};
    AdjustWindowRect(&rect,WS_OVERLAPPEDWINDOW,FALSE);
    auto hwnd=CreateWindowW(wc.lpszClassName,title.c_str(),WS_OVERLAPPEDWINDOW,CW_USEDEFAULT,CW_USEDEFAULT,
                rect.right-rect.left,rect.bottom-rect.top,nullptr,nullptr,wc.hInstance,&input);
    if(!hwnd) throw Error("CAPABILITY_UNAVAILABLE","Cannot open island player");
    Canvas canvas;
    auto sound=std::make_unique<audio::Island>(replay.empty()&&!options.frame_limit);
    ShowWindow(hwnd,SW_SHOW);
    using Clock=std::chrono::steady_clock;
    auto then=Clock::now();
    timing::FixedRate60 pacing(then);
    double due=1;
    bool quit=false;
    J content=s.value("content",J::object());
    std::string loaded;
    Clock::time_point notice{};
    while(!quit&&!file.eof()) {
        MSG msg{};
        while(PeekMessageW(&msg,nullptr,0,0,PM_REMOVE)) {
            if(msg.message==WM_QUIT) {quit=true;break;}
            if(msg.message==WM_KEYDOWN&&!(msg.lParam&(1L<<30))&&root.empty()&&replay.empty()
               &&(msg.wParam==VK_F5||msg.wParam==VK_F9)) {
                const wchar_t* text=L"已儲存";
                try {
                    if(msg.wParam==VK_F5) quick_save(s);
                    else if(!trace.empty()) text=L"記錄回放時無法讀檔";
                    else {
                        quick_load(s);
                        input.message(hwnd,WM_KILLFOCUS,0,0);
                        input.message(hwnd,WM_SETFOCUS,0,0);
                        content=s.value("content",J::object());
                        sound=std::make_unique<audio::Island>(true);
                        text=L"已讀取存檔";
                    }
                } catch(const std::exception&) {text=L"無法存取存檔，請確認位置與版本";}
                SetWindowTextW(hwnd,(title+L" | "+text).c_str());
                notice=Clock::now()+std::chrono::seconds(3);
                continue;
            }
            TranslateMessage(&msg);
            DispatchMessageW(&msg);
        }
        if(quit) break;
        auto now=Clock::now();
        if(notice!=Clock::time_point{}&&now>notice) {
            SetWindowTextW(hwnd,title.c_str());
            notice={};
        }
        due=std::min(6.,due+std::chrono::duration<double>(now-then).count()*60);
        then=now;
        if(due<1) { pacing.wait_remaining(now,1-due); continue; }
        {
            std::unique_ptr<FileLock> lock;
            if(!root.empty()) {
                lock=std::make_unique<FileLock>(session_file(root,id).wstring()+L".lock");
                s=read_session(root,id);
                if(s.at("stopped")==true) break;
            }
            bool dirty=false;
            while(due>=1&&!file.eof()) {
                due-=1;
                if(s.at("manual")==true&&replay.empty()) continue;
                auto controller=s.value("controls",J::object()).value("controller","device");
                if(controller=="cli"&&replay.empty()) scheduled_tick(s);
                else if(controller=="device"||!replay.empty()) {
                    J actions=replay.empty()?input.sample(hwnd,observe(s)):J::array();
                    if(!input.disconnect_reason.empty()) {
                        release(s,input.disconnect_reason);
                        input.disconnect_reason.clear();
                    }
                    if(!file.advance(s,std::move(actions))) break;
                } else continue;
#ifdef B3D_HAS_WORLD
                if(s.contains("stream_instance_id")) world::follow(root,s);
#endif
                sound->step(s,s.at("events"));
                dirty=true;
            }
            if(!root.empty()&&dirty) {
                s["audio"]["inspect"]=sound->inspect();
                write_session(root,s);
            }
        }
        if(!root.empty() && s.at("manifest_digest")!=loaded) {
            loaded=s.at("manifest_digest").get<std::string>();
            if(loaded!="builtin") content=assets::load(root,loaded);
        }
        if(!IsIconic(hwnd)||options.frame_limit) canvas.show(hwnd,input,painter,s,content);
        if(painter.complete()) break;
    }
    file.finish();
    if(IsWindow(hwnd)) DestroyWindow(hwnd);
    if(!root.empty()) {
        FileLock lock(session_file(root,id).wstring()+L".lock");
        s=read_session(root,id);
        release(s,"closed");
        s["stopped"]=true;
        write_session(root,s);
    }
    auto renderer=painter.report();
    return {{"tick",s.at("tick")},{"observation",observe(s)},{"digest",digest(s)},{"replayed",!replay.empty()},
            {"backend",renderer.at("backend")},{"renderer",std::move(renderer)}};
}
}
