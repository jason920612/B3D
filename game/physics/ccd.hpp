#pragma once
#include "world.hpp"
#include <optional>
namespace b3d::physics {
struct Hit {
    double time=0; // seconds
    V point,normal; // A to B
    double depth=0;
    int primitive_id=0;
    double lo=0,hi=0; // enclosing times measured from segment start
    int iterations=0;
};
std::optional<Hit> sweep(const Body& a,const Body& b,double seconds,int budget=128,bool initial=false);
}
