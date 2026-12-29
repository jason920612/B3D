#include "pages.hpp"
#include <algorithm>
#include <cmath>
#include <map>
#include <numeric>
#include <optional>
#include <set>
#include <tuple>

namespace b3d::advanced {
namespace {
using Bytes=std::vector<uint8_t>;
using Count=uint64_t;
using V=std::array<double,3>;
using UV=std::array<double,2>;
using Color=std::array<double,4>;
constexpr int side=128, border=4;
constexpr Count GiB=1024ull*1024*1024;
void require(bool ok,const char* what) {
    if(!ok) throw Error("INVALID_ARGUMENT",what);
}
V operator-(V a,V b){for(int i=0;i<3;++i)a[i]-=b[i];return a;}
V operator+(V a,V b){for(int i=0;i<3;++i)a[i]+=b[i];return a;}
V operator*(V a,double s){for(auto& x:a)x*=s;return a;}
double dot(V a,V b){return std::inner_product(a.begin(),a.end(),b.begin(),0.);}
V cross(V a,V b){return {a[1]*b[2]-a[2]*b[1],a[2]*b[0]-a[0]*b[2],a[0]*b[1]-a[1]*b[0]};}
double length(V a){return std::sqrt(dot(a,a));}
V unit(V a){double d=length(a);require(std::isfinite(d)&&d>0,"Invalid camera axes");return a*(1/d);}
int address(int x,int n,bool clamp){return clamp?std::clamp(x,0,n-1):(x%n+n)%n;}
int stride(int n){return std::min(n,side)+2*border;}
int columns(int n){return (n+side-1)/side;}
Count tileCost(int n){return Count(stride(n))*stride(n)*4;}
int sizeOf(const J& tex){
    int n=tex.at("size");
    require(n>0 && n<=8192,"Invalid texture dimensions");
    return n;
}
Bytes pixels(const J& tex){
    const auto& src=tex.at("rgba");
    int n=sizeOf(tex);
    require(src.size()==size_t(n)*n*4,"Invalid texture byte count");
    Bytes bytes;bytes.reserve(src.size());
    for(const auto& b:src){
        require(b.is_number_integer()&&b>=0&&b<=255,"Invalid texture byte");
        bytes.push_back(b.get<uint8_t>());
    }
    return bytes;
}
double decodeChannel(double x,bool srgb){
    return !srgb?x:x<=.04045?x/12.92:std::pow((x+.055)/1.055,2.4);
}
uint8_t pack(double x,bool srgb){
    if(srgb)x=x<=.0031308?12.92*x:1.055*std::pow(x,1/2.4)-.055;
    return uint8_t(std::lround(255*std::clamp(x,0.,1.)));
}
void normalize(Color& c){
    V v{2*c[0]-1,2*c[1]-1,2*c[2]-1};
    v=length(v)>1.e-10?unit(v):V{0,0,1};
    for(int k=0;k<3;++k)c[k]=.5+.5*v[k];
}
struct Image {
    int n;
    Bytes raw;
    bool clamp,srgb,normal;
    Image(const J& t):n(sizeOf(t)),raw(pixels(t)),clamp(t.value("wrap","repeat")=="clamp"),
        srgb(t.value("color_space","linear")=="srgb"),normal(t.value("normal_map",false)){}
    const uint8_t* texel(int x,int y)const{
        return raw.data()+4*(address(y,n,clamp)*n+address(x,n,clamp));
    }
    void shrink(){
        int m=(n+1)/2;
        Bytes out(size_t(m)*m*4);
        for(int y=0;y<m;++y)for(int x=0;x<m;++x){
            Color c{};
            for(int j=0;j<2;++j)for(int i=0;i<2;++i){
                auto p=texel(2*x+i,2*y+j);
                for(int k=0;k<4;++k)c[k]+=.25*decodeChannel(p[k]/255.,srgb&&k<3);
            }
            if(normal)normalize(c);
            for(int k=0;k<4;++k)out[(y*m+x)*4+k]=pack(c[k],srgb&&k<3);
        }
        raw.swap(out);n=m;
    }
    Bytes page(int tx,int ty)const{
        int w=stride(n);
        Bytes out(size_t(w)*w*4);
        for(int j=0;j<w;++j)for(int i=0;i<w;++i)
            std::copy_n(texel(tx*side+i-border,ty*side+j-border),4,out.data()+4*(j*w+i));
        return out;
    }
};
std::string digest(const Bytes& bytes){
    return sha256(std::string_view(reinterpret_cast<const char*>(bytes.data()),bytes.size()));
}
}
struct PageTexture::Data {
    struct Level { int n;std::vector<Bytes> tiles; };
    int first=0;
    bool clamp,srgb,normal,paged;
    std::vector<Level> levels;
    explicit Data(const J& t):clamp(t.value("wrap","repeat")=="clamp"),
        srgb(t.value("color_space","linear")=="srgb"),normal(t.value("normal_map",false)),
        paged(t.contains("atlas")){
        if(!paged){
            Image im(t);
            for(;;){
                levels.push_back({im.n,{im.raw}});
                if(im.n==1)break;
                im.shrink();
            }
        }else{
            first=t.at("atlas").at("mip");
            for(const auto& m:t.at("atlas").at("levels")){
                int n=sizeOf(m);
                auto& level=levels.emplace_back(Level{n,{}});
                for(const auto& tile:m.at("tiles")){
                    require(tile.is_binary()&&tile.get_binary().size()==tileCost(n),"Invalid atlas tile");
                    level.tiles.push_back(tile.get_binary());
                }
                require(level.tiles.size()==size_t(columns(n))*columns(n),"Incomplete mip");
            }
            require(!levels.empty()&&levels.back().n==1,"Missing texture root");
        }
    }
    Color bilinear(int level,double u,double v)const{
        const auto& l=levels[level];
        int n=l.n;
        double x=u*n-.5,y=v*n-.5;
        int x0=int(std::floor(x)),y0=int(std::floor(y));
        int tx=std::max(0,x0)/side,ty=std::max(0,y0)/side;
        Color out{};
        for(int j=0;j<2;++j)for(int i=0;i<2;++i){
            const auto& page=l.tiles[paged?ty*columns(n)+tx:0];
            int offset=paged?((y0-ty*side+border+j)*stride(n)+x0-tx*side+border+i):
                address(y0+j,n,clamp)*n+address(x0+i,n,clamp);
            double weight=(i?x-x0:1-x+x0)*(j?y-y0:1-y+y0);
            for(int k=0;k<4;++k)out[k]+=weight*decodeChannel(page[4*offset+k]/255.,srgb&&k<3);
        }
        return out;
    }
};
PageTexture::PageTexture(const J& t):data(std::make_shared<Data>(t)){}
std::array<double,4> PageTexture::sample(double u,double v,double mip)const{
    require(std::isfinite(u)&&std::isfinite(v)&&std::isfinite(mip),"Invalid UV/mip");
    auto wrap=[&](double x){return data->clamp?std::clamp(x,0.,1.):x-std::floor(x);};
    double lod=std::clamp(mip-data->first,0.,double(data->levels.size()-1));
    int base=int(lod);
    auto c=data->bilinear(base,wrap(u),wrap(v));
    if(lod>base){
        auto next=data->bilinear(base+1,wrap(u),wrap(v));
        for(int k=0;k<4;++k)c[k]=std::lerp(c[k],next[k],lod-base);
    }
    if(data->normal)normalize(c);
    return c;
}
namespace {
struct Camera {
    V eye,f,r,u;
    double focus,nearZ;
    bool ortho;
    Camera(const J& c,int h){
        eye=c.at("position").get<V>();f=unit(c.at("target").get<V>()-eye);
        r=unit(cross(f,c.value("up",V{0,0,1})));u=cross(r,f);
        double height=c.value("height_m",c.value("ortho_height_m",0.));
        ortho=height>0;
        double fov=c.value("fov_y_deg",60.);
        require(ortho||(fov>0&&fov<180),"Invalid fov");
        focus=ortho?h/height:.5*h/std::tan(fov*std::acos(-1.)/360.);
        nearZ=c.value("near_m",.001);
        require(nearZ>0,"Invalid near plane");
    }
};
struct Vertex {V p;UV uv;auto operator<=>(const Vertex&) const=default;};
using Face=std::array<int,3>;
using Edge=std::pair<int,int>;
Edge edge(int a,int b){return std::minmax(a,b);}
struct Triangle { Face v;size_t src; };
struct Group {
    std::vector<Triangle> leaf,root;
    V lo{},hi{},axis{};
    double cosMin=-1,error=0,px=0;
    bool fine=false;
};
struct Mesh {
    std::vector<Vertex> verts;
    std::vector<Group> groups;
    V normal(Face t)const{return cross(verts[t[1]].p-verts[t[0]].p,verts[t[2]].p-verts[t[0]].p);}
    // Only contract closed one-rings. Perimeter, hard boundaries, seams and UV discontinuities stay locked.
    void simplify(Group& g,bool locked){
        g.root=g.leaf;
        if(locked||g.leaf.size()<4)return;
        // Use a lossless plane test for flat grids. Every other contraction
        // contributes its entire edge length to the conservative error sum.
        V plane=normal(g.leaf.front().v),origin=verts[g.leaf.front().v[0]].p;
        bool planar=true;
        std::map<Edge,int> counts;
        std::set<int> ids;
        for(auto& t:g.leaf)for(int i=0;i<3;++i){
            ++counts[edge(t.v[i],t.v[(i+1)%3])];ids.insert(t.v[i]);
            planar&=dot(plane,verts[t.v[i]].p-origin)==0;
        }
        for(auto [e,n]:counts)if(n!=2){ids.erase(e.first);ids.erase(e.second);}
        for(int id:ids){
            std::map<int,int> ring;
            bool ok=true;
            for(const auto& t:g.root)for(int i=0;i<3;++i)if(t.v[i]==id)
                ok&=ring.emplace(t.v[(i+1)%3],t.v[(i+2)%3]).second;
            if(!ok||ring.size()<3)continue;
            int current=ring.begin()->first;
            size_t n=0;
            do{
                auto it=ring.find(current);if(it==ring.end())break;
                current=it->second;++n;
            }while(current!=ring.begin()->first&&n<ring.size());
            if(current!=ring.begin()->first||n!=ring.size())continue;
            for(const auto& [to,unused]:ring){
                std::vector<Triangle> candidate;
                bool valid=true;
                double error=0;
                for(auto t:g.root){
                    auto it=std::find(t.v.begin(),t.v.end(),id);
                    if(it!=t.v.end()){
                        V before=normal(t.v);
                        if(std::find(t.v.begin(),t.v.end(),to)!=t.v.end())continue;
                        *it=to;
                        V after=normal(t.v);
                        if(dot(before,after)<=0){valid=false;break;}
                        // Conservative edge contraction bound. Coplanar rings have unchanged coverage.
                        if(!planar)error=length(verts[id].p-verts[to].p);
                    }
                    candidate.push_back(t);
                }
                if(valid&&candidate.size()+2==g.root.size()){
                    g.root.swap(candidate);g.error+=error;break;
                }
            }
        }
    }
    explicit Mesh(const J& triangles,const Camera& cam){
        std::map<Vertex,int> vmap;
        std::map<std::string,std::vector<Triangle>> batches;
        for(size_t i=0;i<triangles.size();++i){
            const auto& src=triangles[i];
            const auto& mat=src.at("material");
            auto& batch=batches[J::array({src.at("entity_id"),src.value("geometry_instance_id",J()),
                mat,src.value("interface_id",J()),src.value("deformed",false),src.value("animated",false)}).dump()];
            auto uv=src.value("uv",std::array<UV,3>{});
            Face f;
            for(int k=0;k<3;++k){
                Vertex v{src.at(k==0?"a":k==1?"b":"c").get<V>(),uv[k]};
                auto [it,fresh]=vmap.emplace(v,int(verts.size()));
                if(fresh)verts.push_back(v);
                f[k]=it->second;
            }
            batch.push_back({f,i});
        }
        for(const auto& [key,batch]:batches){
            std::map<Edge,std::vector<size_t>> adjacency;
            for(size_t i=0;i<batch.size();++i)for(int k=0;k<3;++k)
                adjacency[edge(batch[i].v[k],batch[i].v[(k+1)%3])].push_back(i);
            std::vector<bool> used(batch.size());
            for(size_t i=0;i<batch.size();++i)if(!used[i]){
                auto& g=groups.emplace_back();
                std::set<int> points;
                std::vector<size_t> queue{i};
                for(size_t j=0;j<queue.size()&&g.leaf.size()<124;++j){
                    size_t id=queue[j];
                    if(used[id])continue;
                    auto t=batch[id];
                    size_t total=points.size();
                    for(int v:t.v)total+=!points.contains(v);
                    if(total>64)continue;
                    used[id]=true;
                    points.insert(t.v.begin(),t.v.end());
                    g.leaf.push_back(t);
                    for(int k=0;k<3;++k){
                        auto& a=adjacency[edge(t.v[k],t.v[(k+1)%3])];
                        if(a.size()==2)queue.push_back(a[0]==id?a[1]:a[0]);
                    }
                }
                auto& src=triangles[batch[i].src];
                auto& m=src.at("material");
                bool locked=src.value("deformed",false)||src.value("animated",false)||
                    m.value("texture",-1)>=0||m.value("transmission",0.)>0||m.contains("alpha_cutoff");
                V sum{};
                for(const auto& t:g.leaf){
                    V a=normal(t.v);
                    if(length(a)==0){locked=true;continue;}
                    sum=sum+unit(a);
                }
                if(length(sum)>0){
                    g.axis=unit(sum);g.cosMin=1;
                    for(const auto& t:g.leaf){
                        const auto n=normal(t.v);
                        if(length(n)>0)g.cosMin=std::min(g.cosMin,dot(g.axis,unit(n)));
                    }
                    if(g.cosMin<.995)locked=true;
                }else locked=true;
                simplify(g,locked);
                double close=1e300,off=0;
                g.lo=g.hi=verts[*points.begin()].p;
                for(int v:points){
                    V p=verts[v].p,d=p-cam.eye;
                    for(int k=0;k<3;++k){g.lo[k]=std::min(g.lo[k],p[k]);g.hi[k]=std::max(g.hi[k],p[k]);}
                    close=std::min(close,dot(d,cam.f));
                    off=std::max(off,std::hypot(dot(d,cam.r),dot(d,cam.u)));
                }
                if(g.error>0)g.px=cam.ortho?g.error*cam.focus:close<=cam.nearZ+g.error?
                    1.e30:cam.focus*g.error*(1+off/close)/(close-g.error);
            }
        }
    }
};
Count geometryCost(const std::vector<Triangle>& list){
    std::set<int> ids;
    for(auto t:list)ids.insert(t.v.begin(),t.v.end());
    return ids.size()*sizeof(Vertex)+list.size()*sizeof(Triangle);
}
Count textureCost(const J& textures,int skip){
    Count bytes=0;
    for(const auto& t:textures){
        int left=skip;
        for(int n=sizeOf(t);;n=(n+1)/2){
            if(left--<=0||n==1)bytes+=tileCost(n)*columns(n)*columns(n);
            if(n==1)break;
        }
    }
    return bytes;
}
Count limit(const J& b,const char* key,Count fallback){
    if(!b.contains(key))return fallback;
    require(b.at(key).is_number_integer()&&b.at(key)>=0,"Invalid page budget");
    return b.at(key).get<Count>();
}
struct Budget {
    Count geo,tex,acc,hist,device;
    explicit Budget(const J& b):
        geo(limit(b,"geometry_bytes",2*GiB)),tex(limit(b,"texture_bytes",2*GiB)),
        acc(limit(b,"acceleration_bytes",2*GiB)),hist(limit(b,"history_bytes",GiB)),
        device(limit(b,"available_bytes",7*GiB)){
        Count reserved=limit(b,"reserved_bytes",0);
        device-=std::min(reserved,device);
    }
    bool fits(Count g,Count t,Count a,Count h)const{
        return g<=geo&&t<=tex&&a<=acc&&h<=hist&&g+t+a+h<=device;
    }
};
struct Coverage {
    int w,h;
    std::vector<int> counts;
    Coverage(int x,int y):w(x),h(y),counts(size_t(x)*y){}
    void add(const J& t,const Camera& c){
        UV v[3];
        for(int i=0;i<3;++i){
            V p=t.at(i==0?"a":i==1?"b":"c").get<V>()-c.eye;
            double d=dot(c.f,p);
            require(d>c.nearZ,"Coverage audit requires geometry beyond near plane");
            double s=c.focus/(c.ortho?1:d);
            v[i]={w*.5+s*dot(c.r,p),h*.5-s*dot(c.u,p)};
        }
        auto area=[](UV a,UV b,UV p){return (a[1]-b[1])*p[0]+(b[0]-a[0])*p[1]+(a[0]*b[1]-a[1]*b[0]);};
        if(area(v[0],v[1],v[2])<0)std::swap(v[0],v[1]);
        auto bound=[&](int axis,bool upper){
            int maxValue=axis?h:w;
            double x=v[0][axis];
            for(int k=1;k<3;++k)x=upper?std::max(x,v[k][axis]):std::min(x,v[k][axis]);
            return int(std::clamp(upper?std::ceil(x):std::floor(x),0.,double(maxValue)));
        };
        int xmax=bound(0,true),ymax=bound(1,true);
        for(int y=bound(1,false);y<ymax;++y)for(int x=bound(0,false);x<xmax;++x){
            bool inside=true;
            for(int i=0;i<3;++i){
                UV a=v[i],b=v[(i+1)%3];
                double z=area(a,b,{x+.5,y+.5});
                if(z<0||(z==0&&a>=b))inside=false;
            }
            if(inside)++counts[y*w+x];
        }
    }
};
J atlas(J& textures,int skip,Count generation,bool audit,bool bad,bool stale){
    J pages=J::array(),mips=J::array();
    double maxDiff=0;
    Count rejected=0,wrong=0,samples=0,mask=0;
    for(size_t index=0;index<textures.size();++index){
        auto& tex=textures[index];
        Image image(tex);
        std::optional<PageTexture> reference;
        if(audit)reference.emplace(tex);
        int m=0;
        for(;m<skip&&image.n>1;++m)image.shrink();
        J levels=J::array();
        int first=m;
        for(;;++m){
            int n=image.n;
            J tiles=J::array();
            bool publish=true;
            for(int y=0;y<columns(n);++y)for(int x=0;x<columns(n);++x){
                Bytes bytes=image.page(x,y);
                std::string hash=digest(bytes);
                Count ticket=generation;
                if(n>1&&m==first&&x==0&&y==0){
                    if(bad)bytes.front()^=1;
                    if(stale)--ticket;
                }
                bool ok=ticket==generation&&hash==digest(bytes);
                if(!ok){publish=false;++rejected;}
                pages.push_back({{"texture",index},{"mip",m},{"x",x},{"y",y},{"digest",hash},
                    {"generation",ticket},{"valid",ok}});
                if(ok){
                    wrong+=ticket!=generation;
                    tiles.push_back(J::binary(std::move(bytes)));
                }
            }
            if(!publish){levels.clear();first=m+1;bad=stale=false;}
            else levels.push_back({{"size",n},{"tiles",std::move(tiles)}});
            if(n==1)break;
            image.shrink();
        }
        tex.erase("rgba");
        tex["atlas"]={{"mip",first},{"levels",std::move(levels)}};
        mips.push_back(first);
        if(audit){
            PageTexture paged(tex);
            int steps=std::min(512,2*sizeOf(tex)+3);
            for(int y=-1;y<=steps;++y)for(int x=-1;x<=steps;++x){
                double u=(x+.25)/steps,v=(y+.75)/steps;
                double lod=first+((x+y)%2==0?.5:0.);
                auto a=reference->sample(u,v,lod),b=paged.sample(u,v,lod);
                for(int i=0;i<4;++i)maxDiff=std::max(maxDiff,std::abs(a[i]-b[i]));
                ++samples;
                mask+=(a[3]>=.5)!=(b[3]>=.5);
            }
        }
    }
    return {{"texture_pages",std::move(pages)},{"mips",mips},{"rejected_pages",rejected},
        {"stale_samples",wrong},{"max_channel_delta",maxDiff},{"samples",samples},{"mask_errors",mask}};
}
}
J page_frame(J& scene,const J& params,J& cache){
    auto& triangles=scene.at("triangles");
    if(!scene.contains("textures"))scene["textures"]=J::array();
    auto& textures=scene.at("textures");
    int w=params.at("width"),h=params.at("height");
    require(w>0&&h>0&&w<=16384&&h<=16384,"Invalid output dimensions");
    Camera camera(scene.at("camera"),h);
    Mesh mesh(triangles,camera);
    J budgets=params.value("budgets",J::object());
    Budget b(budgets);
    bool audit=params.value("audit",false),strict=budgets.value("strict",false)||params.value("profile","")=="strict";
    std::string content=sha256(triangles.dump()+textures.dump());
    bool changed=cache.value("content","")!=content||budgets.value("device_reset",false);
    Count generation=cache.value("generation",Count(0))+changed;
    Count roots=0,children=0;
    for(const auto& g:mesh.groups){
        roots+=geometryCost(g.root);
        if(g.root.size()!=g.leaf.size())children+=geometryCost(g.leaf);
    }
    Count texFull=textureCost(textures,0),acc=triangles.size()*160;
    auto history=[&](int level){return Count(w)*h*(level<3?64:level<4?56:48);};
    int level=0;
    if(!b.fits(roots+children,texFull,acc,history(0)))level=1;
    int skip=0;
    if(!b.fits(roots,texFull,acc,history(1))){
        level=2;
        while(skip<14&&!b.fits(roots,textureCost(textures,skip),acc,history(2))&&
              textureCost(textures,skip+1)<textureCost(textures,skip))++skip;
        while(level<5&&!b.fits(roots,textureCost(textures,skip),acc,history(level)))++level;
    }
    if(strict&&level)throw Error("RESOURCE_EXHAUSTED","Strict paging budget exceeded",
        {{"geometry_bytes",roots+children},{"texture_bytes",texFull},{"acceleration_bytes",acc},{"history_bytes",history(0)}});
    int previous=cache.value("level",0),healthy=0;
    if(level<previous&&!strict){
        healthy=cache.value("healthy",0)+1;
        if(healthy>=120){level=previous-1;healthy=0;}else level=previous;
        if(level>=2)skip=std::max(skip,cache.value("skip",0));
    }
    J transitions=J::array();
    for(int i=previous;i!=level;){i+=i<level?1:-1;transitions.push_back(i);}
    J report={{"profile",level==5?"m11":"advanced"},{"backend","cpu_atlas"},{"level",level},
        {"generation",generation},{"content_digest",content},{"compiler","page.cpu.x64.1"},
        {"reflection_scale",level==5?0.:level>=3?.5:1.},{"probe_scale",level==5?0.:level>=4?.5:1.},
        {"transitions",transitions},{"healthy_frames",healthy},{"requested_geometry_bytes",roots+children},
        {"root_bytes",roots},{"requested_texture_bytes",texFull},{"budgets",budgets}};
    J selected=J::array();
    Count used=roots;
    if(level!=5){
        Count tex=textureCost(textures,skip);
        std::vector<size_t> order(mesh.groups.size());
        std::iota(order.begin(),order.end(),0);
        std::stable_sort(order.begin(),order.end(),[&](size_t a,size_t c){return mesh.groups[a].px>mesh.groups[c].px;});
        for(auto i:order){
            auto& g=mesh.groups[i];
            if(g.root.size()==g.leaf.size())continue;
            Count cost=geometryCost(g.leaf);
            bool refined=!changed&&cache.contains("selection")&&cache.at("selection").size()>i&&cache.at("selection")[i]==true;
            if(g.px>(refined?.7:1.)&&b.fits(used+cost,tex,acc,history(level))){used+=cost;g.fine=true;}
        }
        J output=J::array(),pages=J::array();
        double worst=0;
        for(auto& g:mesh.groups){
            const auto& active=g.fine?g.leaf:g.root;
            selected.push_back(g.fine);
            J ids=J::array();
            for(auto t:g.leaf)ids.push_back(triangles[t.src].at("primitive_id"));
            double px=g.fine?0:g.px;
            worst=std::max(worst,px);
            pages.push_back({{"page",pages.size()},{"generation",generation},{"bounds",{g.lo,g.hi}},
                {"cone_axis",g.axis},{"cone_cos",g.cosMin},{"quantization_m",0},{"source_primitives",ids},
                {"root_error_m",g.error},{"error_px",px},{"leaf",g.fine},{"triangles",active.size()}});
            for(auto t:active){
                auto tri=triangles[t.src];
                for(int k=0;k<3;++k){
                    auto& v=mesh.verts[t.v[k]];
                    tri[k==0?"a":k==1?"b":"c"]=v.p;tri["uv"][k]=v.uv;
                }
                output.push_back(std::move(tri));
            }
        }
        if(audit){
            require(Count(w)*h<=4194304,"Coverage audit maximum 4 MP");
            Coverage source(w,h),rendered(w,h);
            for(const auto& t:triangles)source.add(t,camera);
            for(const auto& t:output)rendered.add(t,camera);
            Count holes=0,extra=0,covered=0;
            for(size_t i=0;i<source.counts.size();++i){
                int delta=source.counts[i]-rendered.counts[i];
                covered+=source.counts[i]>0;holes+=std::max(0,delta);extra+=std::max(0,-delta);
            }
            report.update({{"holes",holes},{"duplicate_coverage",extra},{"covered_pixels",covered}});
        }
        triangles.swap(output);
        report.update(atlas(textures,skip,generation,audit,budgets.value("inject_bad_page",false),
                            budgets.value("inject_stale_page",false)));
        report.update({{"geometry_pages",std::move(pages)},{"max_error_px",worst},{"geometry_bytes",used},
            {"texture_bytes",tex},{"acceleration_estimate_bytes",acc},{"history_estimate_bytes",history(level)}});
    }
    report["page_digest"]=sha256(content+selected.dump()+report.value("mips",J::array()).dump()+std::to_string(generation));
    cache={{"content",content},{"level",level},{"generation",generation},{"healthy",healthy},{"skip",skip},{"selection",selected}};
    return report;
}
}

