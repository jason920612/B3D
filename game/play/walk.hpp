#pragma once
#include <cmath>
#include <numbers>
#include <utility>

namespace b3d::play {
// 權威步行方向不可依賴不同平台的三角函數尾數。將偏航縮至 ±π/4，
// 用固定順序評估 sin 的 21 次與 cos 的 20 次泰勒多項式。
// MSVC /fp:strict 與 Linux -ffp-contract=off 禁用乘加收縮。
inline std::pair<double,double> walk_basis(double yaw) {
    constexpr double quarter=std::numbers::pi/2;
    constexpr double tail=6.123233995736766e-17; // π/2 減去最接近的 binary64。
    yaw=std::remainder(yaw,2*std::numbers::pi);
    const auto quadrant=static_cast<int>(std::round(yaw/quarter));
    const double x=(yaw-quadrant*quarter)-quadrant*tail;
    const double z=x*x;
    double sine=1.,cosine=1.;
    for(int i=20;i>=2;i-=2) {
        sine=1.-z*sine/(i*(i+1));
        cosine=1.-z*cosine/(i*(i-1));
    }
    sine*=x;
    switch(quadrant) {
    case 1: return {-sine,cosine};
    case -1: return {sine,-cosine};
    case 2: case -2: return {-cosine,-sine};
    default:return {cosine,sine};
    }
}
}
