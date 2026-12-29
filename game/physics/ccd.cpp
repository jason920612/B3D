#include "ccd.hpp"
#include <limits>

namespace b3d::physics {
namespace {
constexpr V up{0,0,1};
constexpr double inf=std::numeric_limits<double>::infinity();
constexpr double eps=std::numeric_limits<double>::epsilon()*64;
using Result=std::optional<Hit>;

bool rounded(const Body& b){return b.kind=="sphere"||b.kind=="capsule";}
double height(const Body& b){return b.kind=="capsule"?b.half_height:0;}
V center(const Body& b,double t){return b.p+b.v*t+rotate(b.offset,b.yaw+b.w.z*t);}
bool turns(const Body& b){
    return b.w.z!=0 && (!rounded(b)||b.offset.x!=0||b.offset.y!=0);
}

// gap > 0 表示分離。點和法向均在世界座標，法向由 A 指向 B。
struct Sample {V point,n; double gap;};
Hit witness(Sample s,double t,double duration,int iterations=1){
    double width=eps*std::max(1.,duration);
    return {t,s.point,s.n,std::max(0.,-s.gap),0,std::max(0.,t-width),
            std::min(duration,t+width),iterations};
}

[[noreturn]] void unresolved(const Body& a,const Body& b,double lo,double hi,
                             double lower,double upper,int iterations,int budget){
    throw Error("EXECUTION_FAILED","Cannot certify earliest contact",
        {{"reason","PHYSICS_UNRESOLVED"},{"pair",{a.body_id,b.body_id}},
         {"time_interval_s",{lo,hi}},{"lower_bound_m",lower},{"upper_bound_m",upper},
         {"iterations",iterations},{"remaining_budget",std::max(0,budget-iterations)},
         {"precision","float64"},{"events",J::array()}});
}

// 直立膠囊沿 Z 作 Minkowski 延伸，將兩圓頭物件視為膨脹的線段。
// 圓頭對箱同樣只須求球心至放大箱的最近點，半徑不併入箱的三軸。
V extent(const Body& a,const Body& b){
    return (rounded(b)?up*height(b):b.half)+up*height(a);
}
Sample radial(const Body& a,const Body& b,double t){
    const double yaw=b.yaw+b.w.z*t;
    const V ca=center(a,t),cb=center(b,t),p=rotate(ca-cb,-yaw),h=extent(a,b);
    V d;
    for(int k=0;k<3;++k) d[k]=std::clamp(p[k],-h[k],h[k])-p[k];
    double l=norm(d);
    if(l>0) d=d/l;
    else{
        int axis=0;
        for(int k=1;k<3;++k)
            if(h[k]-std::abs(p[k])<h[axis]-std::abs(p[axis])) axis=k;
        d[axis]=p[axis]>0?-1.:1.;
        l=std::abs(p[axis])-h[axis];
    }
    V n=rotate(d,yaw);
    const double z=std::clamp(cb.z-ca.z,-height(a),height(a));
    return {ca+up*z+n*a.radius,n,l-a.radius-(rounded(b)?b.radius:0)};
}

// 二次根只在特徵最近的時間區間有效。分段避免將有圓角的碰撞殼當成方角。
Result radial_path(const Body& a,const Body& b,double seconds){
    const V p=rotate(a.center()-b.center(),-b.yaw),v=rotate(a.v-b.v,-b.yaw);
    const V h=extent(a,b);
    const double r=a.radius+(rounded(b)?b.radius:0);
    std::array<double,8> time{0,seconds};
    size_t size=2;
    for(int k=0;k<3;++k){
        if(v[k]==0){
            // 沿相鄰地板滑移時，跨入第二片地板的頂稜不會阻擋。
            if(std::abs(p[k])>=h[k]+r) return {};
            continue;
        }
        for(double edge:{-h[k],h[k]}){
            double t=(edge-p[k])/v[k];
            if(t>0&&t<seconds) time[size++]=t;
        }
    }
    std::sort(time.begin(),time.begin()+size);
    for(size_t i=1;i<size;++i){
        double lo=time[i-1],hi=time[i];
        if(lo==hi) continue;
        V d,u;
        for(int k=0;k<3;++k){
            double mid=p[k]+v[k]*((lo+hi)*.5);
            if(mid>h[k]||mid< -h[k]){
                d[k]=p[k]+v[k]*lo-std::copysign(h[k],mid);
                u[k]=v[k];
            }
        }
        double aa=dot(u,u),bb=dot(u,d),cc=dot(d,d)-r*r;
        if(aa==0||bb>=0) continue;
        // 以線到球心的垂距判別擦空，避免長路徑的 b²-ac 相消。
        V closest=d-u*(bb/aa);
        double square=r*r-dot(closest,closest);
        if(square<0) continue;
        double t=lo+cc/(std::sqrt(aa*square)-bb);
        if(t<lo-eps||t>hi+eps) continue;
        t=std::clamp(t,lo,hi);
        Sample s=radial(a,b,t);
        if(s.gap<=eps*(1+norm(p)+norm(h)+norm(v)*t)) return witness(s,t,seconds);
    }
    return {};
}

struct Box {
    V c,x,y,h;
    Box(const Body& b,double t):c(center(b,t)),x(rotate({1,0,0},b.yaw+b.w.z*t)),
        y(cross(up,x)),h(b.half){}
    double reach(V n)const{
        return h.x*std::abs(dot(x,n))+h.y*std::abs(dot(y,n))+h.z*std::abs(n.z);
    }
    V support(V n)const{
        auto select=[](double d){return std::abs(d)<eps?0.:std::copysign(1.,d);};
        return c+x*(h.x*select(dot(n,x)))+y*(h.y*select(dot(n,y)))+up*(h.z*select(n.z));
    }
};

// 直立 OBB 的分離軸只有兩組平面基底和共用垂直軸。
Sample boxes(const Body& a,const Body& b,double t){
    Box l(a,t),r(b,t);
    double gap=-inf;
    V n;
    for(V axis:{up,l.x,l.y,r.x,r.y}){
        double dist=dot(r.c-l.c,axis);
        double g=std::abs(dist)-l.reach(axis)-r.reach(axis);
        if(g>gap){gap=g;n=dist<0?-axis:axis;}
    }
    V point=(l.support(n)+r.support(-n))*.5;
    // 相互平行的矩形面取重疊中心，避免對稱承重時引入角動量。
    if(std::abs(dot(l.x,r.x))<eps||std::abs(dot(l.x,r.y))<eps){
        for(V axis:{l.x,l.y,up}) if(std::abs(dot(axis,n))<eps){
            double d=dot(r.c-l.c,axis);
            double lo=std::max(-l.reach(axis),d-r.reach(axis));
            double hi=std::min(l.reach(axis),d+r.reach(axis));
            point+=axis*((lo+hi)*.5-dot(point-l.c,axis));
        }
    }else if(n.z==0){
        // 旋轉箱的角對面接觸以角點的切向座標為準。
        V tangent=cross(up,n);
        V corner=(std::abs(dot(n,l.x))<eps||std::abs(dot(n,l.y))<eps)?
            r.support(-n):l.support(n);
        point+=tangent*dot(corner-point,tangent);
        point.z=(std::max(l.c.z-l.h.z,r.c.z-r.h.z)+std::min(l.c.z+l.h.z,r.c.z+r.h.z))*.5;
    }
    return {point,n,gap};
}
Result boxes_path(const Body& a,const Body& b,double seconds){
    Box l(a,0),r(b,0);
    double begin=0,end=seconds;
    for(V axis:{up,l.x,l.y,r.x,r.y}){
        double d=dot(r.c-l.c,axis),v=dot(b.v-a.v,axis),h=l.reach(axis)+r.reach(axis);
        if(v==0){if(std::abs(d)>h) return {};continue;}
        double f=(-h-d)/v,g=(h-d)/v;
        begin=std::max(begin,std::min(f,g));
        end=std::min(end,std::max(f,g));
        if(begin>end) return {};
    }
    return witness(boxes(a,b,begin),begin,seconds);
}

// 膠囊中軸線段和雙面三角形的最近特徵。固定姿態時各特徵在其
// 有效區間內的兩個見證點都是時間的一次函數，可直接取最早二次根。
Result triangle_path(const Body& a,const Body& b,const Triangle& tri,double seconds,bool initial){
    V p=a.center()-b.center(),v=a.v-b.v;
    double h=height(a),radius=a.radius;
    Triangle q;
    for(int i=0;i<3;++i) q[i]=rotate(tri[i],b.yaw);
    V normal=unit(cross(q[1]-q[0],q[2]-q[0]));
    auto inside=[&](V r){
        for(int i=0;i<3;++i){
            V edge=q[(i+1)%3]-q[i];
            if(dot(cross(edge,r-q[i]),normal)<-eps*dot(edge,edge)) return false;
        }
        return true;
    };
    Sample start{{},{},inf};
    Result best;
    auto feature=[&](V x,V dx,V y,V dy,auto valid){
        V d=y-x,u=dy-dx;
        double l=norm(d);
        if(l-radius<start.gap&&valid(0)){
            V n=l>eps?d/l:(dot(p-q[0],normal)>0?-normal:normal);
            start={b.center()+y,n,l-radius};
        }
        double aa=dot(u,u),bb=dot(u,d);
        if(aa==0||bb>=0||seconds==0) return;
        V nearest=d-u*(bb/aa);
        double delta=radius*radius-dot(nearest,nearest);
        if(delta<0) return;
        double t=(dot(d,d)-radius*radius)/(std::sqrt(aa*delta)-bb);
        if(t<0||t>seconds||(best&&t>=best->time)||!valid(t)) return;
        best=witness({b.center()+b.v*t+y+dy*t,unit(d+u*t),0},t,seconds);
    };
    auto always=[](double){return true;};
    if(h>0&&normal.z!=0){
        double z=dot(q[0]-p,normal)/normal.z;
        if(std::abs(z)<=h&&inside(p+up*z))
            start={b.center()+p+up*z,dot(p-q[0],normal)>0?-normal:normal,-radius};
    }
    for(double z:{-h,h}){
        V x=p+up*z;
        V y=x-normal*dot(x-q[0],normal),dy=v-normal*dot(v,normal);
        feature(x,v,y,dy,[&](double t){return inside(y+dy*t);});
        for(int i=0;i<3;++i){
            V r=q[i],e=q[(i+1)%3]-r;
            feature(x,v,r,{},always);
            double k=dot(x-r,e)/dot(e,e),s=dot(v,e)/dot(e,e);
            feature(x,v,r+e*k,e*s,[&](double t){return k+s*t>=0&&k+s*t<=1;});
        }
        if(h==0) break;
    }
    if(h>0) for(int i=0;i<3;++i){
        V r=q[i],edge=q[(i+1)%3]-r;
        V flat{edge.x,edge.y,0};
        auto side=[&](double k,double s){
            V y=r+edge*k,dy=edge*s;
            feature({p.x,p.y,y.z},{v.x,v.y,dy.z},y,dy,[&](double t){
                return k+s*t>=0&&k+s*t<=1&&std::abs(y.z-p.z+(dy.z-v.z)*t)<=h;
            });
        };
        side(0,0);
        if(dot(flat,flat)>0) side(dot(p-r,flat)/dot(flat,flat),dot(v,flat)/dot(flat,flat));
    }
    if(start.gap<=eps*(1+norm(p))){
        if(initial||dot(v,start.n)>eps*norm(v)) return witness(start,0,seconds);
        return {};
    }
    if(std::abs(dot(v,normal))<=eps*norm(v)&&
       std::abs(dot(p-q[0],normal))>=radius+h*std::abs(normal.z)-eps*(1+norm(p)))
        return {};
    return best;
}

// 以接觸多邊形的頂點平均作支承點。相交的三角形裁切後至多有九個頂點。
V clipped_center(const Box& box,const Triangle& face){
    std::array<V,10> p{},out{};
    std::copy(face.begin(),face.end(),p.begin());
    int count=3;
    for(V n:{box.x,-box.x,box.y,-box.y,up,-up}){
        double h=box.reach(n);
        int size=0;
        for(int i=0;i<count;++i){
            V a=p[i],b=p[(i+1)%count];
            double x=dot(a-box.c,n)-h,y=dot(b-box.c,n)-h;
            if(x<=0) out.at(size++)=a;
            if((x<0&&y>0)||(x>0&&y<0)) out.at(size++)=a+(b-a)*(x/(x-y));
        }
        p=out;
        count=size;
    }
    V result{};
    for(int i=0;i<count;++i) result+=p[i];
    return count?result/count:box.c;
}

// 三角面、箱面及九個稜對稜軸。固定姿態時逐軸交集直接給出首觸時刻。
Sample box_face(const Body& a,const Triangle& face,double time,
                double* begin=nullptr,double* end=nullptr){
    Box box(a,time);
    Sample sample{{},{},-inf};
    auto constrain=[&](V n){
        if(norm(n)==0) return;
        n=unit(n);
        const double h=box.reach(n);
        double lo=inf,hi=-inf;
        for(V p:face){
            double d=dot(p-box.c,n);
            lo=std::min(lo,d-h);
            hi=std::max(hi,d+h);
        }
        if(lo>sample.gap){sample.gap=lo;sample.n=n;}
        if(-hi>sample.gap){sample.gap=-hi;sample.n=-n;}
        if(!begin) return;
        double speed=dot(a.v,n);
        if(speed==0){if(lo>0||hi<0) *end=-1;return;}
        double t=lo/speed,u=hi/speed;
        *begin=std::max(*begin,std::min(t,u));
        *end=std::min(*end,std::max(t,u));
    };
    constrain(cross(face[1]-face[0],face[2]-face[0]));
    for(V axis:{up,box.x,box.y}){
        constrain(axis);
        for(int i=0;i<3;++i) constrain(cross(axis,face[(i+1)%3]-face[i]));
    }
    sample.point=sample.gap<=eps?clipped_center(box,face):box.support(sample.n);
    return sample;
}

// 旋轉軌跡逐段以弦包住。任一局部點相對弦的最大偏差 ≤ |ω|²R Δt²/8。
// 投影下界若未證實整段分離，按時間順序二分，只有實測相交才可回報命中。
double radius_xy(const Body& a){
    V r{std::abs(a.offset.x),std::abs(a.offset.y),0};
    if(!rounded(a)){r.x+=a.half.x;r.y+=a.half.y;}
    return norm(r);
}
double reach(const Body& a,V n,double t){
    return rounded(a)?a.radius+height(a)*std::abs(n.z):Box(a,t).reach(n);
}
double projection(const Body& a,const Body& b,V n,double t,const Triangle* face){
    if(face){
        V c=center(a,t);
        return std::min({dot((*face)[0]-c,n),dot((*face)[1]-c,n),dot((*face)[2]-c,n)})-reach(a,n,t);
    }
    return dot(center(b,t)-center(a,t),n)-reach(a,n,t)-reach(b,n,t);
}

template<typename Evaluate>
Result angular_path(const Body& a,const Body& b,double seconds,int budget,
                    const Sample& first,Evaluate evaluate,const Triangle* face=nullptr){
    int count=0;
    double curvature=a.w.z*a.w.z*radius_xy(a)+b.w.z*b.w.z*radius_xy(b);
    double speed=norm(a.v-b.v)+std::abs(a.w.z)*radius_xy(a)+std::abs(b.w.z)*radius_xy(b);
    const double error=eps*(1+norm(a.p)+norm(b.p)+speed*seconds+radius_xy(a)+radius_xy(b));
    auto split=[&](auto&& self,double lo,double hi,Sample left,Sample right,int depth)->Result{
        auto bound=[&](V n){
            double k=curvature*std::hypot(n.x,n.y)*(hi-lo)*(hi-lo);
            double l=projection(a,b,n,lo,face),r=projection(a,b,n,hi,face);
            // 起點剛好接觸，弦差在 t→0 時亦趨於零，驗證區間內同軸分離。
            if(lo==0&&l>=-error&&((r>k*.5+error)||(k==0&&r>=l))) return inf;
            return std::min(l,r)-k*.125-error;
        };
        double lower=std::max(bound(left.n),bound(right.n));
        if(lower>0) return {};
        if(count>=budget||depth>=56)
            unresolved(a,b,lo,hi,lower,norm(center(a,lo)-(face?face->front():center(b,lo)))+error,count,budget);
        if(hi-lo<=1e-11&&right.gap<=0){
            // 保留已證明相交的上端點，在括區內插值減少極高速物件的初始穿入。
            double t=left.gap>0?lo+(hi-lo)*left.gap/(left.gap-right.gap):hi;
            auto h=witness(evaluate(t),t,seconds,count);
            h.lo=lo;
            h.hi=hi;
            return h;
        }
        double mid=(lo+hi)*.5;
        ++count;
        auto sample=evaluate(mid);
        if(bound(sample.n)>0) return {};
        if(auto h=self(self,lo,mid,left,sample,depth+1)) return h;
        return self(self,mid,hi,sample,right,depth+1);
    };
    return split(split,0,seconds,first,evaluate(seconds),0);
}

Result box_face_path(const Body& a,const Body& b,Triangle face,double seconds,int budget,bool initial){
    for(auto& p:face) p=b.center()+rotate(p,b.yaw);
    double begin=0,end=seconds;
    auto first=box_face(a,face,0,&begin,&end);
    bool touching=first.gap<=eps*(1+norm(a.half));
    if(touching&&(initial||dot(a.velocity(first.point),first.n)>eps*norm(a.v)))
        return witness(first,0,seconds);
    if(seconds==0) return {};
    auto evaluate=[&](double t){return box_face(a,face,t);};
    if(turns(a)) return angular_path(a,b,seconds,budget,first,evaluate,&face);
    if(touching||begin>end) return {};
    return witness(evaluate(begin),begin,seconds);
}
}

Result sweep(const Body& a,const Body& b,double seconds,int budget,bool initial){
    if(!std::isfinite(seconds)||seconds<0||budget<0) throw Error("INVALID_ARGUMENT","Invalid CCD duration or budget");
    if(seconds>0&&(!budget))
        unresolved(a,b,0,seconds,0,norm(a.center()-b.center()),0,budget);
    auto unsupported=[&](){
        return Error("CAPABILITY_UNAVAILABLE","Unsupported CCD pair or rotation",
            {{"pair",{a.body_id,b.body_id}},{"kinds",{a.kind,b.kind}}});
    };
    if(seconds>0){
        for(auto ptr:{&a,&b})
            if((ptr->kind!="sphere"||norm(ptr->offset)>0)&&(ptr->w.x!=0||ptr->w.y!=0))
                throw unsupported();
    }
    if((!rounded(a)&&rounded(b))||(!a.triangles.empty()&&b.kind=="box")){
        auto h=sweep(b,a,seconds,budget,initial);
        if(h) h->normal=-h->normal;
        return h;
    }
    if(!b.triangles.empty()){
        if(!rounded(a)&&a.kind!="box") throw unsupported();
        if(seconds>0&&((rounded(a)&&turns(a))||turns(b))) throw unsupported();
        Result best;
        for(size_t k=0;k<b.triangles.size();++k){
            auto h=rounded(a)?triangle_path(a,b,b.triangles[k],seconds,initial):
                              box_face_path(a,b,b.triangles[k],seconds,budget,initial);
            if(h&&(!best||h->time<best->time)){
                best=h;
                best->primitive_id=static_cast<int>(k);
            }
        }
        return best;
    }
    if((!rounded(a)&&a.kind!="box")||(!rounded(b)&&b.kind!="box")) throw unsupported();
    auto evaluate=[&](double t){return rounded(a)?radial(a,b,t):boxes(a,b,t);};
    Sample s=evaluate(0);
    const double tolerance=eps*(1+norm(a.center()-b.center())+norm(a.half)+norm(b.half));
    bool touching=s.gap<=tolerance;
    V relative=a.velocity(s.point)-b.velocity(s.point);
    if(touching&&(initial||dot(relative,s.n)>eps*norm(relative))) return witness(s,0,seconds);
    if(seconds==0) return {};
    if(turns(a)||turns(b)) return angular_path(a,b,seconds,budget,s,evaluate);
    if(touching) return {};
    return rounded(a)?radial_path(a,b,seconds):boxes_path(a,b,seconds);
}
}
