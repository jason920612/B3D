#pragma once
#include "api.hpp"
#include <cmath>

namespace b3d::render {
// M07 與玩家只預覽有明示 cd 的點光。燈位置與頂點共用相機相對座標。
inline void preview_lights(Constants& out,const J& lights,std::array<double,3> eye) {
    if(!lights.is_array())throw Error("INVALID_ARGUMENT","Expected preview lights array");
    size_t slot=0;
    for(const auto& l:lights){
        if(l.value("kind","")!="point"||l.value("unit","")!="cd")continue;
        auto position=l.at("position").get<std::array<double,3>>();
        auto color=l.at("color").get<std::array<double,3>>();
        auto cd=l.at("intensity").get<double>();
        if(cd==0)continue;
        double y=.212639*color[0]+.715169*color[1]+.072192*color[2];
        if(!(cd>0&&y>0&&std::isfinite(y)))
            throw Error("INVALID_ARGUMENT","Invalid preview light photometry");
        if(slot>=4)throw Error("CAPABILITY_UNAVAILABLE","Preview supports up to four point lights");
        for(int j=0;j<3;++j){
            float p=float(position[j]-eye[j]), intensity=float((color[j]/y)*cd);
            if(color[j]<0||!std::isfinite(p)||!std::isfinite(intensity))
                throw Error("INVALID_ARGUMENT","Invalid preview point light");
            out.lampPosition[slot][j]=p;
            out.lampIntensity[slot][j]=intensity;
        }
        out.lampPosition[slot++][3]=1.f;
    }
}
}
