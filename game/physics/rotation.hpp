#pragma once
#include "world.hpp"

namespace b3d::physics::rotation {
// Body-to-world quaternion, diagonal inertia in principal body coordinates.
inline V divide(V m,V i) {return {m.x/i.x,m.y/i.y,m.z/i.z};}
inline V local_momentum(const Body& b) {
    V v=b.local_vector(b.w);
    return {v.x*b.inertia.x,v.y*b.inertia.y,v.z*b.inertia.z};
}
inline V momentum(const Body& b) {return b.world_vector(local_momentum(b));}
inline V inverse(const Body& b,V m) {
    return b.world_vector(divide(b.local_vector(m),b.inertia));
}

// For a free asymmetric top, W bounds |omega|. A principal-axis spin and
// prescribed kinematic drive use their exact constant world rate instead.
inline double precession_bound(const Body& b) {
    if(!b.spatial||!b.dynamic()) return 0;
    const double least=std::min({b.inertia.x,b.inertia.y,b.inertia.z});
    V velocity=b.local_vector(b.w),m=local_momentum(b);
    if(norm(cross(m,velocity))<=1e-13*least*dot(velocity,velocity)) return 0;
    return norm(m)/least;
}

[[noreturn]] inline void unresolved(const Body& b,double h) {
    throw Error("EXECUTION_FAILED","Free-top integration outside verified interval",
        {{"reason","PHYSICS_UNRESOLVED"},{"diagnostic","ROTATION_BUDGET"},
         {"body_id",b.body_id},{"interval_s",{0.,std::abs(h)}},{"events",J::array()},
         {"remaining_budget",0}});
}

// One time function is used by both collision detection and integration.
// The middle momentum m satisfies m=m0+t/2 (m x I^-1 m). The Cayley
// transform below maps 2m-m0 onto m0, so L stays fixed in world space.
inline Rotor at(const Body& b,double t) {
    t-=b.reverse_from;
    if(t==0) return b.orientation;
    const double bound=precession_bound(b);
    if(bound==0) {
        const double rate=norm(b.w);
        if(rate==0) return b.orientation;
        const double a=.5*t*rate;
        return (Rotor{b.w*(std::sin(a)/rate),std::cos(a)}*b.orientation).normalized();
    }
    if(!(std::abs(t)*bound<=.01)) unresolved(b,t);
    const V m0=local_momentum(b);
    V m=m0;
    for(int n=0;n<16;++n) {
        V next=m0+(.5*t)*cross(m,divide(m,b.inertia));
        if(norm(next-m)<=1e-15*norm(m0)) {
            const Rotor inc{(.5*t)*divide(next,b.inertia),1.};
            return (b.orientation*inc).normalized();
        }
        m=next;
    }
    unresolved(b,t);
}

inline void advance(Body& b,double t) {
    b.p+=b.v*t;
    if(!b.spatial) {b.yaw+=b.w.z*t;return;}
    const V L=momentum(b);
    const bool precess=precession_bound(b)!=0;
    b.orientation=at(b,t);
    if(precess) b.w=inverse(b,L);
}

inline V velocity_at(const Body& b,V point,double t) {
    V w=b.w;
    if(precession_bound(b)!=0) {
        auto q=at(b,t);
        w=q.transform(divide(q.local(momentum(b)),b.inertia));
    }
    return b.v+cross(w,point-(b.p+b.v*t));
}
}
