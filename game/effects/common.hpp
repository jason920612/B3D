#pragma once
#include "module.hpp"
namespace b3d::effects {
struct Frame {
    Tick tick;
    double dt;
    J wind;
    unsigned particle_budget;
    J events;
};
void fracture_init(J& s);
void fracture_step(J& s,const J& inputs,Frame& f);
void deform_init(J& s);
void deform_step(J& s,const J& inputs,Frame& f);
void liquid_init(J& s);
void liquid_step(J& s,const J& inputs,Frame& f);
void visual_init(J& s);
void visual_step(J& s,const J& inputs,Frame& f);
}
