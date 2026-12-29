#pragma once
#include "controls.hpp"
#include <windows.h>
#include <array>
#include <map>

namespace b3d::play {
class Device {
public:
    Device();
    // Apply validated overrides to defaults. Keys use Win32 virtual key codes,
    // buttons use XInput masks. A rejected mapping leaves the previous one intact.
    void configure(const J& profile);
    void message(HWND window,UINT message,WPARAM wp,LPARAM lp);
    J sample(HWND window,const J& observation);
    void draw(HDC dc,int width,int height,const J& observation);
    std::string disconnect_reason;
private:
    std::map<std::string,int> keys_,buttons_;
    double sensitivity_=.0025, deadzone_=.18;
    int dx_=0,dy_=0;
    std::array<bool,256> held_{},pressed_{};
    bool focused_=true, connected_=false, mouse_=false;
    unsigned pad_=0;
    std::string context_;
    size_t focus_=0;
    void reset();
};
}
