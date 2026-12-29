#include "trace.hpp"
#include "pages.hpp"
#include <algorithm>
#include <cmath>
#include <limits>
#include <map>
#include <numbers>
#include <numeric>
#include <set>
#include <tuple>
#include <vector>

namespace b3d::advanced {
namespace {
constexpr double pi = std::numbers::pi;
constexpr double eps = 32*std::numeric_limits<double>::epsilon();
constexpr double far_m = 1e100;
constexpr V white{1,1,1};
using UV = std::array<double,2>;
using U64 = std::uint64_t;

void check(bool ok, const char* msg) {
    if (!ok) throw Error("INVALID_ARGUMENT",msg);
}
V operator+(V a,V b){return {a[0]+b[0],a[1]+b[1],a[2]+b[2]};}
V operator-(V a,V b){return {a[0]-b[0],a[1]-b[1],a[2]-b[2]};}
V operator*(V a,V b){return {a[0]*b[0],a[1]*b[1],a[2]*b[2]};}
V operator*(V a,double k){return {a[0]*k,a[1]*k,a[2]*k};}
V abs3(V a){return {std::abs(a[0]),std::abs(a[1]),std::abs(a[2])};}
double max3(V a){return std::max({a[0],a[1],a[2]});}
double dot(V a,V b){return a[0]*b[0]+a[1]*b[1]+a[2]*b[2];}
V cross(V a,V b){return {a[1]*b[2]-a[2]*b[1],a[2]*b[0]-a[0]*b[2],a[0]*b[1]-a[1]*b[0]};}
double length(V a){return std::sqrt(dot(a,a));}
V unit(V v) {
    double m=max3(abs3(v));
    check(m>0 && std::isfinite(m),"方向或面積無效");
    for(auto& x:v) x/=m;
    return v*(1/length(v));
}
V tangent(V n) {return unit(cross(std::abs(n[2])<.9?V{0,0,1}:V{0,1,0},n));}
V polar(V n,double r,double phi,double z) {
    V t=tangent(n);
    return t*(r*std::cos(phi))+cross(n,t)*(r*std::sin(phi))+n*z;
}
V rgb(const J& j,const char* name,V fallback,bool reflectance=false) {
    V c=j.value(name,fallback);
    for(double x:c) check(std::isfinite(x)&&x>=0&&(!reflectance||x<=1),"材質或光源通道超出範圍");
    return c;
}
// Counter-based dimension addressing makes a resumed sample independent of traversal order.
U64 mix(U64 v) {
    v=(v^(v>>30))*0xbf58476d1ce4e5b9ull;
    v=(v^(v>>27))*0x94d049bb133111ebull;
    return v^(v>>31);
}
struct Random {
    U64 key,dim{};
    double next() { return static_cast<double>(mix(key+(++dim)*0x9e3779b97f4a7c15ull)>>11)*0x1p-53; }
};

struct Interface {
    double R,T,ct,eta;
    V reflect(V incident,V n,double ci) const { return incident+n*(2*ci); }
    V transmit(V incident,V n,double ci) const { return incident*eta+n*(eta*ci-ct); }
};
Interface dielectric(double ci,double n0,double n1) {
    check(n0>0&&n1>0&&std::isfinite(n0/n1),"折射率必須為正有限數");
    if(n0==n1) return {0,1,ci,1};
    double eta=n0/n1,s2=eta*eta*std::max(0.,1-ci*ci);
    if(s2>=1) return {1,0,0,eta};
    double ct=std::sqrt(1-s2);
    double rs=(eta*ci-ct)/(eta*ci+ct),rp=(ci-eta*ct)/(ci+eta*ct);
    double R=(rs*rs+rp*rp)*.5;
    return {R,1-R,ct,eta};
}
J inspect_interface(const J& j) {
    double a=j.at("angle_deg"),n0=j.at("n0"),n1=j.at("n1");
    check(a>=0&&a<90,"angle_deg 應位於 [0,90)");
    double ci=std::cos(a*pi/180);
    auto f=dielectric(ci,n0,n1);
    V incident{std::sin(a*pi/180),0,-ci},normal{0,0,1};
    V reflected=unit(f.reflect(incident,normal,ci));
    V transmitted=f.T?unit(f.transmit(incident,normal,ci)):V{};
    // First reflection, then alternate transmission out of the rear and front surfaces.
    double r=f.R,t=0,remaining=f.T;
    J exits=J::array();
    for(int k=0;k<128&&remaining>1e-15;k++) {
        double w=remaining*f.T;
        (k%2?r:t)+=w;
        exits.push_back(w);
        remaining*=f.R;
    }
    return {{"R",f.R},{"T",f.T},{"total_internal_reflection",f.T==0},
        {"reflected",reflected},{"transmitted",f.T?J(transmitted):J(nullptr)},
        {"reflection_deg",std::acos(std::clamp(reflected[2],0.,1.))*180/pi},
        {"transmission_deg",f.T?J(std::acos(std::clamp(-transmitted[2],0.,1.))*180/pi):J(nullptr)},
        {"radiance",f.T*f.eta*f.eta},{"importance",f.T},
        {"branches",{{"reflect",{{"probability",f.R},{"weight",1}}},
                     {"transmit",{{"probability",f.T},{"radiance_weight",f.eta*f.eta},{"importance_weight",1}}}}},
        {"slab",{{"R",r},{"T",t},{"residual",remaining},{"successive_exit_power",exits}}}};
}

struct Ray {V o,d;};
struct Bounds {
    V low=white*far_m, high=white*(-far_m);
    void grow(V a) {
        for(int i=0;i<3;i++) {
            low[i]=std::min(low[i],a[i]);
            high[i]=std::max(high[i],a[i]);
        }
    }
    bool intersects(Ray r,double hi) const {
        double lo=0;
        for(int i=0;i<3;i++) {
            double margin=eps*(1+std::max(std::abs(low[i]),std::abs(high[i])));
            double a=low[i]-margin-r.o[i],b=high[i]+margin-r.o[i];
            if(r.d[i]==0) {if(a>0||b<0) return false; continue;}
            a/=r.d[i]; b/=r.d[i];
            lo=std::max(lo,std::min(a,b));
            hi=std::min(hi,std::max(a,b));
            if(lo>hi) return false;
        }
        return true;
    }
};
struct Tree {
    struct Node { Bounds box; int start,count,left=-1,right=-1; };
    std::vector<int> order;
    std::vector<Node> nodes;
    template<class F> int build(int start,int count,const F& bounds) {
        Bounds box;
        for(int i=start;i<start+count;i++) {
            Bounds b=bounds(order[i]);
            box.grow(b.low); box.grow(b.high);
        }
        int id=static_cast<int>(nodes.size());
        nodes.push_back({box,start,count});
        if(count>4) {
            V d=box.high-box.low;
            int k=d[0]>=d[1]?0:1;
            if(d[2]>d[k]) k=2;
            auto center=[&](int i) {Bounds b=bounds(i);return b.low[k]+b.high[k];};
            int n=count/2;
            std::nth_element(order.begin()+start,order.begin()+start+n,order.begin()+start+count,
                [&](int a,int b){return center(a)<center(b);});
            int left=build(start,n,bounds),right=build(start+n,count-n,bounds);
            nodes[id].left=left; nodes[id].right=right;
        }
        return id;
    }
    template<class F> void visit(Ray ray,const double& limit,const F& fn,int index=0) const {
        if(nodes.empty()) return;
        auto& n=nodes[index];
        if(!n.box.intersects(ray,limit)) return;
        if(n.left<0) {
            for(int i=n.start;i<n.start+n.count;i++) fn(order[i]);
        } else {
            visit(ray,limit,fn,n.left); visit(ray,limit,fn,n.right);
        }
    }
};
struct Triangle {
    size_t source_index;
    V p[3],n,base,emission,sigma;
    std::array<UV,3> uv{};
    std::string entity,geometry,face;
    int primitive,texture;
    double area,metallic,roughness,opacity,cutoff,ior,transmission;
    bool two_sided;
    Bounds box;
};
struct Hit {
    const Triangle* tri{};
    double t=far_m,opacity=1,error{};
    V p{},weights{},base{},normal{};
    UV uv{};
    bool front{},covered{},ambiguous{};
};

// Shear onto the dominant ray plane. Both sides evaluate a shared edge with
// the same products and opposite sign. Keep the original segment in binary64.
bool intersect(Ray r,const Triangle& tri,double lower,double upper,Hit& h) {
    V ad=abs3(r.d);
    int z=ad[0]>ad[1]?0:1;
    if(ad[2]>ad[z]) z=2;
    int x=(z+1)%3,y=(z+2)%3;
    double sx=r.d[x]/r.d[z],sy=r.d[y]/r.d[z];
    auto shear=[&](V v){v=v-r.o;return V{v[x]-sx*v[z],v[y]-sy*v[z],v[z]/r.d[z]};};
    V a=shear(tri.p[0]),b=shear(tri.p[1]),c=shear(tri.p[2]);
    auto edge=[](V u,V v){return u[0]*v[1]-u[1]*v[0];};
    double u=edge(b,c),v=edge(c,a),w=edge(a,b);
    if((u<0||v<0||w<0)&&(u>0||v>0||w>0)) return false;
    double det=u+v+w;
    if(det==0) return false;
    double t=(u*a[2]+v*b[2]+w*c[2])/det;
    if(!(t>=lower&&t<=upper)) return false;
    h.t=t; h.tri=&tri; h.p=r.o+r.d*t; h.weights=V{u,v,w}*(1/det);
    h.front=dot(r.d,tri.n)<0;
    h.normal=h.front?tri.n:tri.n*(-1);
    h.base=tri.base; h.opacity=tri.opacity;
    for(int i=0;i<3;i++) for(int j=0;j<2;j++) h.uv[j]+=h.weights[i]*tri.uv[i][j];
    h.error=eps*(1+max3(abs3(r.o))+max3(abs3(h.p))+t)/std::max(1e-15,-dot(r.d,h.normal));
    return true;
}
struct Light {
    std::string kind;
    V p,d,L;
    double inner,outer,w,h;
};
double power_weight(double p,double q) {
    if(p==0) return 0;
    double ratio=q/p;
    return 1/(1+ratio*ratio);
}
struct Sample {
    V direct{},indirect{};
    int depth{};
    bool unresolved{},truncated{},terminated{};
};
} // namespace

struct Trace::Impl {
    std::vector<PageTexture> textures;
    std::vector<Triangle> triangles;
    std::vector<Light> lights;
    std::vector<int> emitters;
    std::vector<Tree> meshes;
    Tree scene;
    V sky{};
    bool missing{};
    explicit Impl(const J& s) {
        missing=s.contains("missing_cells")&&!s.at("missing_cells").empty();
        if(s.contains("textures")) for(auto& j:s.at("textures")) textures.emplace_back(j);
        std::map<std::string,int> ids;
        size_t source_index=0;
        if(s.contains("triangles")) for(auto& j:s.at("triangles")) {
            Triangle t{};
            t.source_index=source_index++;
            int i=static_cast<int>(triangles.size());
            t.entity=j.value("entity_id",std::string("mesh"));
            t.geometry=j.value("geometry_instance_id",t.entity);
            t.face=j.value("interface_id",t.geometry);
            t.primitive=j.value("primitive_id",static_cast<int>(t.source_index));
            t.p[0]=j.at("a"); t.p[1]=j.at("b"); t.p[2]=j.at("c");
            for(auto p:t.p) t.box.grow(p);
            V normal=cross(t.p[1]-t.p[0],t.p[2]-t.p[0]);
            t.area=length(normal)*.5;
            if(!t.area) continue;
            t.n=unit(normal);
            t.uv=j.value("uv",t.uv);
            auto m=j.value("material",J::object());
            t.base=rgb(m,"base_color",white*.8,true);
            t.emission=rgb(m,"emission",{});
            t.sigma=rgb(m,"sigma_a",{});
            t.texture=m.value("texture",-1);
            check(t.texture>=-1&&t.texture<static_cast<int>(textures.size()),"貼圖索引無效");
            t.roughness=m.value("roughness",.5);
            t.metallic=m.value("metallic",0.);
            t.transmission=m.value("transmission",0.);
            t.ior=m.value("ior",1.5);
            t.opacity=m.value("opacity",1.);
            t.cutoff=m.value("cutoff",.5);
            t.two_sided=m.value("double_sided",true)||t.transmission>0;
            check(t.ior>0,"折射率必須為正");
            for(double k:{t.opacity,t.cutoff,t.transmission,t.metallic,t.roughness})
                check(k>=0&&k<=1,"材質係數應介於 0 與 1");
            if(max3(t.emission)>0) emitters.push_back(i);
            auto [it,added]=ids.emplace(t.geometry,static_cast<int>(ids.size()));
            if(added) meshes.emplace_back();
            meshes[it->second].order.push_back(i);
            triangles.push_back(std::move(t));
        }
        for(auto& b:meshes) b.build(0,static_cast<int>(b.order.size()),[&](int i){return triangles[i].box;});
        scene.order.resize(meshes.size());
        std::iota(scene.order.begin(),scene.order.end(),0);
        if(!meshes.empty()) scene.build(0,static_cast<int>(meshes.size()),[&](int i){return meshes[i].nodes[0].box;});
        if(s.contains("lights")) for(auto& j:s.at("lights")) {
            Light l{};
            l.kind=j.at("kind");
            V c=rgb(j,"color",white);
            double y=dot(c,V{.212639,.715169,.072192}),power=j.value("intensity",0.);
            if(!power) continue;
            check(power>0&&y>0,"光源亮度或色度無效");
            l.L=c*(power/y);
            if(l.kind=="sky") {sky=sky+l.L; continue;}
            check(l.kind=="point"||l.kind=="spot"||l.kind=="directional"||l.kind=="rectangle"||l.kind=="disk","光源類別無效");
            l.p=j.value("position",V{});
            l.d=unit(j.value("direction",V{0,0,-1}));
            l.outer=std::cos(j.value("outer_deg",45.)*pi/180);
            l.inner=std::cos(j.value("inner_deg",0.)*pi/180);
            l.w=l.kind=="disk"?j.value("radius_m",1.):j.value("width_m",1.);
            l.h=j.value("height_m",1.);
            lights.push_back(l);
        }
    }
    void evaluate(Hit& h) const {
        auto& t=*h.tri;
        if(t.texture>=0) {
            auto c=textures[t.texture].sample(h.uv[0],h.uv[1]);
            h.opacity*=c[3];
            h.base=h.base*V{c[0],c[1],c[2]};
        }
        h.covered=(h.front||t.two_sided)&&h.opacity>=t.cutoff;
    }
    Hit closest(Ray r,double start=0,double end=far_m,std::vector<Hit>* all=nullptr,
                const Triangle* from=nullptr,const Triangle* to=nullptr,bool open=false) const {
        Hit best;
        double limit=end;
        scene.visit(r,limit,[&](int id) {
            meshes[id].visit(r,limit,[&](int i) {
                auto& t=triangles[i];
                if(&t==from||&t==to) return;
                Hit h;
                if(!intersect(r,t,start,limit,h)) return;
                if(open&&(h.t<=start||h.t>=end)) return;
                evaluate(h);
                if(all) all->push_back(h);
                if(!h.covered) return;
                if(best.tri&&h.t==best.t) {
                    h.ambiguous=best.ambiguous||((h.tri->transmission||best.tri->transmission)&&
                        (h.tri->face!=best.tri->face||dot(h.tri->n,best.tri->n)<1-1e-12));
                    best.ambiguous=h.ambiguous;
                    if(std::tie(t.geometry,t.primitive)>=std::tie(best.tri->geometry,best.tri->primitive)) return;
                }
                if(h.t<=best.t) {best=h; if(!all) limit=h.t;}
            });
        });
        return best;
    }

    // Lambert + conductor GGX mixture. Smooth metal and glass are delta events.
    struct BSDF { V f{}; double pdf{}; };
    BSDF bsdf(const Hit& h,V wo,V wi) const {
        auto& t=*h.tri;
        double ci=dot(h.normal,wi),co=dot(h.normal,wo);
        if(ci<=0||co<=0) return {};
        double diffuse=(1-t.metallic)*(1-t.transmission)/pi;
        BSDF b{h.base*diffuse,diffuse*ci};
        if(t.metallic>0&&t.roughness>0) {
            V half=unit(wo+wi);
            double ch=dot(h.normal,half),vh=dot(wo,half);
            double a=std::max(.001,t.roughness*t.roughness),a2=a*a;
            double d=1+(a2-1)*ch*ch;
            double D=a2/(pi*d*d);
            auto smith=[&](double c){return 2*c/(c+std::sqrt(a2+(1-a2)*c*c));};
            V F=h.base+(white-h.base)*std::pow(std::max(0.,1-vh),5.);
            double w=t.metallic*(1-t.transmission);
            b.f=b.f+F*(w*D*smith(ci)*smith(co)/(4*ci*co));
            b.pdf+=w*D*ch/(4*vh);
        }
        return b;
    }
    V direct(const Hit& h,V wo,Random& rng,bool mis) const {
        V result{};
        // A rounded ray origin + t * direction can leave a hit just behind
        // its own plane after a grid change. Reconstruct on the triangle,
        // preserving constant axes exactly without skipping nearby blockers.
        const auto& verts=h.tri->p;
        const V surface=verts[0]+((verts[1]-verts[0])*h.weights[1]+(verts[2]-verts[0])*h.weights[2]);
        auto add=[&](V wi,double d,V L,double density,const Triangle* target=nullptr) {
            double c=dot(h.normal,wi);
            if(!(c>0&&density>0)) return;
            auto b=bsdf(h,wo,wi);
            if(b.pdf<=0||closest({surface,wi},0,d,nullptr,h.tri,target,true).tri) return;
            double weight=mis&&target?power_weight(density,b.pdf):1;
            result=result+b.f*L*(weight*c/density);
        };
        for(auto& l:lights) {
            if(l.kind=="directional") {add(l.d*(-1),far_m,l.L,1); continue;}
            V point=l.p;
            double area=0;
            if(l.kind=="disk") {
                double r=l.w*std::sqrt(rng.next());
                point=point+polar(l.d,r,2*pi*rng.next(),0);
                area=pi*l.w*l.w;
            } else if(l.kind=="rectangle") {
                V u=tangent(l.d);
                double x=l.w*(rng.next()-.5),y=l.h*(rng.next()-.5);
                point=point+u*x+cross(l.d,u)*y;
                area=l.w*l.h;
            }
            V delta=point-surface;
            double d=length(delta);
            if(!d) continue;
            V wi=delta*(1/d);
            double c=-dot(l.d,wi),scale=1;
            if(l.kind=="spot") {
                double f=c>=l.inner?1:c<=l.outer?0:(c-l.outer)/(l.inner-l.outer);
                scale=f*f*(3-2*f);
            }
            if(area) scale=area*std::max(0.,c);
            add(wi,d,l.L*(scale/(d*d)),1);
        }
        if(!emitters.empty()) {
            auto& t=triangles[emitters[static_cast<size_t>(rng.next()*emitters.size())]];
            double u=std::sqrt(rng.next()),v=rng.next();
            V weights{1-u,u*(1-v),u*v};
            V p=t.p[0]*weights[0]+t.p[1]*weights[1]+t.p[2]*weights[2];
            double d=length(p-surface);
            if(&t!=h.tri&&d>0) {
                V wi=(p-surface)*(1/d);
                double c=std::abs(dot(t.n,wi));
                Hit sample;
                sample.tri=&t; sample.opacity=t.opacity; sample.front=dot(t.n,wi)<0;
                for(int i=0;i<3;i++) for(int k=0;k<2;k++) sample.uv[k]+=weights[i]*t.uv[i][k];
                evaluate(sample);
                if(c&&sample.covered) add(wi,d,t.emission,d*d/(c*t.area*emitters.size()),&t);
            }
        }
        return result;
    }
    Sample path(Ray r,Random& rng,int depth,double near_t,double far_t) const {
        Sample s;
        V throughput=white;
        std::vector<const Triangle*> media;
        const Triangle* previous=nullptr;
        double pdf=0;
        for(int k=0;k<depth;k++) {
            rng.dim=16+static_cast<U64>(k)*(16+2*lights.size());
            Hit h=closest(r,k?0:near_t,k?far_m:far_t,nullptr,previous,nullptr,k>0);
            if(!h.tri) {
                if(!media.empty()) s.unresolved=true;
                auto& layer=k<=1?s.direct:s.indirect;
                layer=layer+throughput*sky;
                return s;
            }
            auto& t=*h.tri;
            s.depth=k+1;
            if(h.ambiguous) {s.unresolved=true; return s;}
            if(!media.empty()) for(int i=0;i<3;i++) throughput[i]*=std::exp(-media.back()->sigma[i]*h.t);
            double mis=1;
            if(pdf&&max3(t.emission)>0) {
                double density=h.t*h.t/(-dot(h.normal,r.d)*t.area*emitters.size());
                mis=power_weight(pdf,density);
            }
            auto& emitted=k<=1?s.direct:s.indirect;
            emitted=emitted+throughput*t.emission*mis;
            V wo=r.d*(-1);
            auto& layer=k?s.indirect:s.direct;
            if(t.transmission<1) layer=layer+throughput*direct(h,wo,rng,k+1<depth);
            if(k+1==depth) {s.truncated=true;return s;}
            previous=&t;
            pdf=0;
            double ci=std::clamp(dot(wo,h.normal),0.,1.);
            V wi;
            if(rng.next()<t.transmission) {
                auto match=[&](const Triangle* m){return m->face==t.face;};
                if(h.front?std::any_of(media.begin(),media.end(),match):media.empty()||!match(media.back())) {
                    s.unresolved=true;return s;
                }
                double n0=media.empty()?1:media.back()->ior;
                double n1=h.front?t.ior:media.size()<2?1:media[media.size()-2]->ior;
                auto f=dielectric(ci,n0,n1);
                if(rng.next()<f.R) wi=f.reflect(r.d,h.normal,ci);
                else {
                    wi=f.transmit(r.d,h.normal,ci);
                    throughput=throughput*(f.eta*f.eta);
                    if(h.front) media.push_back(&t); else media.pop_back();
                }
            } else {
                bool metal=rng.next()<t.metallic;
                if(metal&&!t.roughness) {
                    wi=r.d+h.normal*(2*ci);
                    throughput=throughput*h.base;
                } else {
                    double u=rng.next(),phi=2*pi*rng.next();
                    if(metal) {
                        double a=std::max(.001,t.roughness*t.roughness);
                        double c=std::sqrt((1-u)/(1-u+a*a*u));
                        V m=polar(h.normal,std::sqrt(std::max(0.,1-c*c)),phi,c);
                        if(dot(wo,m)<=0) return s;
                        wi=r.d+m*(2*dot(wo,m));
                    } else wi=polar(h.normal,std::sqrt(u),phi,std::sqrt(1-u));
                    auto b=bsdf(h,wo,wi);
                    if(!b.pdf) return s;
                    pdf=b.pdf;
                    throughput=throughput*b.f*(dot(h.normal,wi)/pdf);
                }
            }
            if(max3(throughput)==0) return s;
            if(k>=3) {
                double survive=std::clamp(max3(throughput),.05,.95);
                if(rng.next()>=survive) {s.terminated=true; return s;}
                throughput=throughput*(1/survive);
            }
            r={h.p,unit(wi)};
        }
        return s;
    }
};

Trace::Trace(const J& scene):impl(std::make_shared<Impl>(scene)) {}
Surface Trace::surface(V origin,V direction,U64 seed) const {
    Ray r{origin,unit(direction)};
    auto h=impl->closest(r);
    if(!h.tri) return {};
    Random rng{mix(seed)};
    auto& t=*h.tri;
    return {true,h.t,h.normal,impl->direct(h,r.d*(-1),rng,false),h.base,t.emission,t.entity,t.metallic,t.roughness,t.primitive};
}
bool Trace::visible(V origin,V end) const {
    double d=length(end-origin);
    return !impl->missing&&(!d||!impl->closest({origin,unit(end-origin)},0,d,nullptr,nullptr,nullptr,true).tri);
}

namespace {
J classify(const J& j,size_t index,std::vector<Hit>& hits,bool missing) {
    std::sort(hits.begin(),hits.end(),[](auto& a,auto& b){
        return std::tie(a.t,a.tri->geometry,a.tri->primitive,a.tri->source_index)<std::tie(b.t,b.tri->geometry,b.tri->primitive,b.tri->source_index);
    });
    bool unresolved=!j.value("medium_known",true),blocked=false;
    const Hit* last=nullptr;
    std::vector<std::string> media;
    J events=J::array(),id=j.value("ray_id",J(index));
    for(auto& h:hits) {
        auto& t=*h.tri;
        bool crossing=false;
        if(h.covered) {
            if(t.transmission==0) blocked=true;
            else if(last&&h.t==last->t) {
                if(last->tri->face!=t.face||dot(last->tri->n,t.n)<1-1e-12) unresolved=true;
            } else {
                crossing=true;
                if(h.front&&std::find(media.begin(),media.end(),t.face)==media.end()) media.push_back(t.face);
                else if(!h.front&&!media.empty()&&media.back()==t.face) media.pop_back();
                else unresolved=true;
            }
            last=&h;
        }
        std::string feature=std::count(h.weights.begin(),h.weights.end(),0.)==0?"face":
            std::count(h.weights.begin(),h.weights.end(),0.)==1?"edge":"vertex";
        events.push_back({{"ray_id",id},{"entity_id",t.entity},{"geometry_instance_id",t.geometry},
            {"triangle_index",t.source_index},{"primitive_id",t.primitive},{"feature_id",feature},{"interface_id",t.face},{"t_m",h.t},
            {"t_interval_m",{h.t-h.error,h.t+h.error}},{"position_m",h.p},{"position_error_m",white*h.error},
            {"geometric_normal",t.n},{"front_face",h.front},{"uv",h.uv},{"opacity",h.opacity},
            {"covered",h.covered},{"barycentric",h.weights},{"crossing",crossing},{"medium_stack",media}});
    }
    const char* status=missing?"incomplete":unresolved?"unresolved":"ok";
    return J({{"ray_id",id},{"events",events},{"status",status},{"coverage",!missing},
        {"unresolved",unresolved},{"blocked",blocked?J(true):missing||unresolved?J(nullptr):J(false)}});
}
} // namespace

J trace_query(const J& scene,const J& params) {
    Trace trace(scene);
    auto& data=*trace.impl;
    J rays=J::array(),interfaces=J::array();
    if(params.contains("interfaces")) for(auto& j:params.at("interfaces")) interfaces.push_back(inspect_interface(j));
    if(params.contains("rays")) for(auto& j:params.at("rays")) {
        Ray ray{j.at("origin").get<V>(),unit(j.at("direction").get<V>())};
        double start=j.value("t_min_m",0.),end=j.at("t_max_m");
        check(start>=0&&end>start&&end<far_m,"射線距離區間無效");
        std::vector<Hit> hits;
        data.closest(ray,start,end,&hits,nullptr,nullptr,j.value("open",false));
        rays.push_back(classify(j,rays.size(),hits,data.missing));
    }
    return {{"rays",rays},{"interfaces",interfaces},{"backend","cpu_bvh_f64"},
            {"mesh_count",data.meshes.size()},{"triangle_count",data.triangles.size()}};
}

namespace {
// Keep the hardware interval distinct from the interval of the binary64
// reconstruction. Unknown or ill-conditioned input cannot certify a hit.
struct CandidateCheck {
    bool distance=false, bary=false, front=false;
    double weight_error=0;
    J report=J::object();
    bool valid() const {return distance&&bary&&front;}
};
CandidateCheck inspect_candidate(const J& c,const Hit& h,Ray r,V base) {
    CandidateCheck result;
    auto& t=*h.tri;
    double scale=std::max(h.t,max3(abs3(r.o-base))), longest=0;
    for(int i=0;i<3;i++) {
        scale=std::max(scale,max3(abs3(t.p[i]-base)));
        longest=std::max(longest,length(t.p[i]-t.p[(i+1)%3]));
    }
    // Position error from localized float input, direction at distance t,
    // and triangle intersection. Project onto distance using incidence;
    // convert to a barycentric bound using the smallest triangle altitude.
    constexpr double fp32=std::numeric_limits<float>::epsilon();
    double cosine=std::abs(dot(t.n,r.d));
    double positional=32*fp32*scale;
    double dt=h.error+positional/std::max(cosine,fp32);
    double dw=(dt+positional)*longest/(2*t.area)+8*fp32;
    bool stable=scale<std::numeric_limits<float>::max()&&cosine>fp32&&
                std::isfinite(dw)&&dw<=.001&&dt<=.001*std::max(1.,h.t);
    result.weight_error=dw;
    result.report={{"triangle_index",t.source_index},{"refined_t_m",h.t},
                   {"conditioned",stable},{"barycentric_tolerance",dw}};
    if(c.contains("t_m")&&c.at("t_m").is_number()) {
        double raw_t=c.at("t_m");
        double lo=std::nextafter(raw_t-dt,-std::numeric_limits<double>::infinity());
        double hi=std::nextafter(raw_t+dt,std::numeric_limits<double>::infinity());
        result.report["raw_t_interval_m"]={lo,hi};
        result.report["distance_error_m"]=std::abs(raw_t-h.t);
        result.distance=stable&&std::isfinite(raw_t)&&raw_t>=0&&lo<=h.t&&h.t<=hi;
    }
    if(c.contains("barycentric")) {
        auto& b=c.at("barycentric");
        if(b.is_array()&&b.size()==3&&std::all_of(b.begin(),b.end(),[](const J& x){return x.is_number();})) {
            auto w=b.get<V>();
            result.bary=stable&&std::abs(w[0]+w[1]+w[2]-1)<=dw;
            for(int i=0;i<3;++i) result.bary&=std::abs(w[i]-h.weights[i])<=dw;
        }
    }
    result.front=c.contains("front_face")&&c.at("front_face")==h.front;
    result.report.update(J{{"distance_match",result.distance},{"barycentric_match",result.bary},
                           {"front_face_match",result.front}});
    return result;
}

// Only the exact feature touched by the original ray may supply neighbors.
// Never expand a second time from a supplemental triangle.
using Adjacency=std::map<V,std::vector<const Triangle*>>;
void gather_neighbors(const Adjacency& adjacent,const Hit& h,const V& gpu_weights,double tolerance,
                      std::set<size_t>& neighbors) {
    auto& t=*h.tri;
    std::vector<V> feature;
    for(int i=0;i<3;i++) {
        if(h.weights[i]!=0) feature.push_back(t.p[i]);
        else if(std::abs(gpu_weights[i])>tolerance) return;
    }
    if(feature.empty()||feature.size()==3) return;
    for(auto* other:adjacent.at(feature.front())) {
        if(other==&t||other->geometry!=t.geometry||other->entity!=t.entity||other->face!=t.face) continue;
        auto has_vertex=[&](V p){return p==other->p[0]||p==other->p[1]||p==other->p[2];};
        if(feature.size()==2&&!has_vertex(feature.back())) continue;
        // Coincident triangles are separate surfaces, not edge neighbors.
        if(has_vertex(t.p[0])&&has_vertex(t.p[1])&&has_vertex(t.p[2])) continue;
        neighbors.insert(other->source_index);
    }
}
J crossing_signature(const J& events) {
    J out=J::array();
    for(auto& e:events) out.push_back(J::array({e.at("triangle_index"),e.at("interface_id"),
                                               e.at("crossing"),e.at("medium_stack")}));
    return out;
}
} // namespace

J compare_hardware(const J& scene,const J& params,const J& raw) {
    const auto& queries=params.at("rays");
    check(queries.is_array()&&raw.is_array()&&queries.size()==raw.size(),"硬體射線與查詢數量不符");
    J reference=trace_query(scene,params);
    Trace trace(scene);
    const auto& data=*trace.impl;
    std::map<size_t,const Triangle*> triangles;
    Adjacency adjacent;
    for(auto& t:data.triangles) {
        triangles.emplace(t.source_index,&t);
        for(auto p:t.p) adjacent[p].push_back(&t);
    }
    J rays=J::array(),comparisons=J::array();
    bool matched=!queries.empty();
    for(size_t i=0;i<queries.size();++i) {
        auto& j=queries.at(i);
        Ray ray{j.at("origin").get<V>(),unit(j.at("direction").get<V>())};
        double start=j.value("t_min_m",0.),end=j.at("t_max_m");
        bool open=j.value("open",false);
        auto& packet=raw.at(i);
        auto& candidates=packet.at("candidates");
        check(candidates.is_array(),"硬體候選必須為陣列");
        bool overflow=packet.at("overflow").get<bool>();
        V base=packet.value("origin_m",ray.o);
        std::vector<Hit> hits;
        std::set<size_t> seen,neighbors,accepted;
        J checks=J::array(),supplemental=J::array(),missing=J::array(),unverified=J::array();
        bool distance_ok=true,attributes_ok=true;
        if(overflow) unverified.push_back("candidate_overflow");
        for(auto& c:candidates) {
            check(c.at("triangle_index").is_number_integer(),"硬體圖元索引無效");
            size_t index=c.at("triangle_index");
            if(!seen.insert(index).second) continue;
            auto source=triangles.find(index);
            Hit h;
            if(source==triangles.end()||!intersect(ray,*source->second,start,end,h)) {
                const char* cause=source==triangles.end()?"invalid_or_degenerate_triangle":"no_refined_hit";
                checks.push_back({{"triangle_index",index},{"reason",cause}});
                unverified.push_back(cause);
                distance_ok=false;
                continue;
            }
            auto validation=inspect_candidate(c,h,ray,base);
            distance_ok&=validation.distance;
            attributes_ok&=validation.bary&&validation.front;
            if(!validation.valid()) unverified.push_back({{"triangle_index",index},{"reason","raw_candidate_mismatch"}});
            bool excluded=open&&(h.t<=start||h.t>=end);
            validation.report["excluded_endpoint"]=excluded;
            checks.push_back(std::move(validation.report));
            if(excluded) continue;
            data.evaluate(h);
            accepted.insert(index);
            hits.push_back(h);
            if(validation.valid()) gather_neighbors(adjacent,h,c.at("barycentric").get<V>(),validation.weight_error,neighbors);
        }
        auto original=classify(j,i,hits,data.missing);
        for(size_t index:neighbors) {
            if(seen.contains(index)) continue;
            Hit h;
            if(!intersect(ray,*triangles.at(index),start,end,h)||(open&&(h.t<=start||h.t>=end))) continue;
            // A rounded interior intersection must not justify an extra face.
            if(std::count(h.weights.begin(),h.weights.end(),0.)==0) continue;
            data.evaluate(h);
            hits.push_back(h);
            supplemental.push_back(index);
            accepted.insert(index);
        }
        auto refined=classify(j,i,hits,data.missing);
        auto& expected=reference.at("rays").at(i);
        for(auto& event:expected.at("events")) {
            size_t index=event.at("triangle_index");
            if(!accepted.contains(index)) missing.push_back(index);
        }
        if(!missing.empty()) unverified.push_back("missing_candidates");
        bool classification=true;
        for(auto key:{"status","coverage","unresolved","blocked"}) classification&=refined.at(key)==expected.at(key);
        bool events=refined.at("events")==expected.at("events");
        bool interfaces=crossing_signature(refined.at("events"))==crossing_signature(expected.at("events"));
        bool raw_blocked=original.at("blocked")==expected.at("blocked");
        bool match=!overflow&&distance_ok&&attributes_ok&&events&&classification&&interfaces&&missing.empty()&&raw_blocked;
        matched&=match;
        comparisons.push_back({{"ray_id",refined.at("ray_id")},{"match",match},{"overflow",overflow},
            {"raw_count",candidates.size()},{"unique_count",seen.size()},{"duplicate_count",candidates.size()-seen.size()},
            {"supplemental_count",supplemental.size()},{"supplemental_indices",supplemental},
            {"missing_count",missing.size()},{"missing_indices",missing},{"raw_checks",checks},
            {"raw_blocked",original.at("blocked")},{"raw_status",original.at("status")},
            {"raw_blocked_match",raw_blocked},
            {"distance_match",distance_ok},{"attributes_match",attributes_ok},{"classification_match",classification},
            {"interfaces_match",interfaces},{"events_match",events},{"unverified",unverified}});
        rays.push_back(std::move(refined));
    }
    return {{"rays",std::move(rays)},{"reference_rays",std::move(reference.at("rays"))},
            {"comparison",std::move(comparisons)},{"match",matched},{"interfaces",std::move(reference.at("interfaces"))}};
}

J trace_frame(const J& scene,const J& params) {
    Trace trace(scene);
    auto& data=*trace.impl;
    int width=params.at("width"),height=params.at("height"),spp=params.value("spp",1),depth=params.value("max_depth",8);
    check(width>0&&height>0&&spp>0&&depth>0&&depth<=1024,"尺寸、樣本數與路徑長度無效");
    U64 seed=params.value("seed",U64{}),start=params.value("sample_start",U64{});
    check(start<=std::numeric_limits<U64>::max()-spp,"樣本編號溢位");
    auto& cam=scene.at("camera");
    V pos=cam.at("position"),forward=unit(cam.at("target").get<V>()-pos);
    V right=unit(cross(forward,cam.value("up",V{0,0,1}))),up=cross(right,forward);
    bool ortho=cam.value("projection","perspective")=="orthographic";
    double scale=(ortho?cam.value("height_m",2.):2*std::tan(cam.value("fov_y_deg",60.)*pi/360))/height;
    double near_m=cam.value("near_m",0.),far=cam.value("far_m",far_m);
    check(near_m>=0&&near_m<far&&scale>0,"相機裁切或投影無效");
    bool fixed=params.contains("jitter_px");
    UV jitter=params.value("jitter_px",UV{});
    J result={{"width",width},{"height",height},{"spp",spp},{"seed",seed},{"sample_start",start},{"max_depth",depth}};
    for(auto key:{"rgb","direct","indirect","variance","depth","normal","entity_id","primitive_id","path_depth"}) result[key]=J::array();
    U64 unresolved=0,truncated=0,terminated=0;
    for(int y=0;y<height;y++) for(int x=0;x<width;x++) {
        auto camera_ray=[&](double dx,double dy) {
            V offset=right*((x+.5+dx-width*.5)*scale)+up*((height*.5-y-.5-dy)*scale);
            return ortho?Ray{pos+offset,forward}:Ray{pos,unit(forward+offset)};
        };
        Ray primary=camera_ray(0,0);
        double axial=dot(primary.d,forward);
        Hit hit=data.closest(primary,near_m/axial,far/axial);
        result["depth"].push_back(hit.tri?hit.t*axial:0.);
        result["normal"].push_back(hit.normal);
        result["entity_id"].push_back(hit.tri?hit.tri->entity:"");
        result["primitive_id"].push_back(hit.tri?hit.tri->primitive:-1);
        V mean{},m2{},direct{},indirect{};
        double average=0;
        U64 pixel=static_cast<U64>(y)*width+x;
        U64 key=mix(mix(seed)^pixel);
        for(int i=0;i<spp;i++) {
            Random rng{mix(key^(start+i))};
            double dx=fixed?jitter[0]:rng.next()-.5,dy=fixed?jitter[1]:rng.next()-.5;
            Ray ray=camera_ray(dx,dy);
            double z=dot(ray.d,forward);
            auto sample=data.path(ray,rng,depth,near_m/z,far/z);
            unresolved+=sample.unresolved;
            truncated+=sample.truncated;
            terminated+=sample.terminated;
            V value=sample.direct+sample.indirect;
            check(std::isfinite(max3(abs3(value))),"光路數值溢位");
            V delta=value-mean;
            mean=mean+delta*(1./(i+1));
            m2=m2+delta*(value-mean);
            direct=direct+sample.direct;
            indirect=indirect+sample.indirect;
            average+=sample.depth;
        }
        result["rgb"].push_back(mean);
        result["variance"].push_back(spp>1?J(m2*(1./(spp-1))):J(nullptr));
        result["direct"].push_back(direct*(1./spp));
        result["indirect"].push_back(indirect*(1./spp));
        result["path_depth"].push_back(average/spp);
    }
    result["status"]=data.missing?"incomplete":unresolved?"unresolved":"ok";
    result["unresolved_paths"]=unresolved;
    result["truncated_paths"]=truncated;
    result["rr_terminations"]=terminated;
    result["diagnostics"]={{"backend","cpu_bvh_f64"},{"integrator","path_mis_v1"},
        {"area_pdf_sr","distance^2 / (abs(cos_emitter) * area * emitter_count)"},
        {"weight","power_heuristic_beta_2"},{"delta_events",{"smooth_dielectric","ideal_metal"}},
        {"rr_survival","after bounce 4 clamp(max(throughput),0.05,0.95); surviving throughput /= survival"},
        {"variance_defined",spp>1},{"filtered",false},{"clamped",false}};
    return result;
}
}
