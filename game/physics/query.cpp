#include "query.hpp"
#include "ccd.hpp"
#include <limits>
#include <set>
#include <tuple>

namespace b3d::physics {
namespace {
constexpr double inf = std::numeric_limits<double>::infinity();
void require(bool ok, std::string_view field) {
    if (!ok) throw Error("INVALID_ARGUMENT","Invalid physics query",{{"field",field}});
}
double magnitude(V a) {
    return std::max({std::abs(a.x),std::abs(a.y),std::abs(a.z)});
}
V vector3(const J& j) {
    auto a=j.get<V>();
    require(std::isfinite(a.x)&&std::isfinite(a.y)&&std::isfinite(a.z),"vector");
    return a;
}
V direction(V d) {
    const double s=magnitude(d);
    require(s>0&&std::isfinite(s),"direction");
    // 先逐軸除，避免極小輸入取倒數時溢位。
    return unit({d.x/s,d.y/s,d.z/s});
}
struct Line {
    V o,d;
    double lo,hi;
    V point(double t) const {return o+d*t;}
};
struct Range {
    double begin=-inf,end=inf;
    V in,out,along;
};
// 盒面與缺區皆為閉區間。平行軸保留面上共線的情形。
bool slab(const Line& l,V low,V high,Range& r) {
    for(int i=0;i<3;++i) {
        V axis; axis[i]=1;
        const double a=low[i]-l.o[i], b=high[i]-l.o[i];
        if(l.d[i]==0) {
            if(a>0||b<0) return false;
            if(a==0||b==0) r.along=a==0?-axis:axis;
            continue;
        }
        double t0=a/l.d[i],t1=b/l.d[i];
        if(t0>t1) {std::swap(t0,t1);axis=-axis;}
        if(t0>r.begin) {r.begin=t0;r.in=-axis;}
        if(t1<r.end) {r.end=t1;r.out=axis;}
        if(r.begin>r.end) return false;
    }
    return r.begin<=l.hi&&r.end>=l.lo;
}

struct Surface {
    double t,end;
    V normal;
    size_t primitive=0;
    bool tangent=false;
};
using Surfaces=std::vector<Surface>;

void box(const Line& l,V half,Surfaces& hits,bool& inside) {
    Range r;
    if(!slab(l,-half,half,r)) return;
    if(dot(r.along,r.along)>0) {
        hits.push_back({std::max(l.lo,r.begin),std::min(l.hi,r.end),r.along,0,true});
        return;
    }
    inside=r.begin<l.lo&&l.lo<r.end;
    hits.push_back({r.begin,r.begin,r.in,0,r.begin==r.end});
    if(r.begin!=r.end) hits.push_back({r.end,r.end,r.out});
}

// 膠囊以圓柱及兩個半球表示。接縫歸圓柱，球直接走完整二次曲面。
void rounded(const Line& l,double radius,double h,Surfaces& hits,bool& inside) {
    const V p=l.point(l.lo);
    const V near=p-V{0,0,std::clamp(p.z,-h,h)};
    inside=dot(near,near)<radius*radius;
    auto part=[&](int cap) {
        const bool side=cap==0&&h>0;
        V a=l.o-V{0,0,h*cap},d=l.d;
        if(side) {a.z=0;d.z=0;}
        const double dd=dot(d,d);
        if(dd==0) {
            if(dot(a,a)==radius*radius&&l.d.z!=0) {
                double t0=(-h-l.o.z)/l.d.z,t1=(h-l.o.z)/l.d.z;
                if(t0>t1) std::swap(t0,t1);
                t0=std::max(t0,l.lo); t1=std::min(t1,l.hi);
                if(t0<=t1) hits.push_back({t0,t1,unit(a),0,true});
            }
            return;
        }
        const V c=cross(a,d);
        const double disc=radius*radius*dd-dot(c,c);
        if(disc<0) return;
        const double b=-dot(a,d),s=std::sqrt(disc);
        auto root=[&](double t) {
            const double z=l.o.z+t*l.d.z;
            if((side&&std::abs(z)>h)||(cap!=0&&cap*z<=h)) return;
            hits.push_back({t,t,unit(a+d*t),0,disc==0});
        };
        // 近根用兩根乘積回推，避免從表面附近起射時相減損失精度。
        if(s==0) root(b/dd);
        else {
            const double q=b+std::copysign(s,b);
            root(q/dd);
            root((dot(a,a)-radius*radius)/q);
        }
    };
    part(0);
    if(h>0) {part(-1);part(1);}
    std::sort(hits.begin(),hits.end(),[](auto& a,auto& b){return a.t<b.t;});
}

void triangle(const Line& l,const Triangle& f,size_t index,Surfaces& hits) {
    const V n=cross(f[1]-f[0],f[2]-f[0]);
    if(dot(n,l.d)==0) {
        if(dot(n,f[0]-l.o)!=0) return;
        double lo=l.lo,hi=l.hi;
        for(size_t k=0;k<3;++k) {
            const V inward=cross(n,f[(k+1)%3]-f[k]);
            const double a=dot(inward,f[k]-l.o),b=dot(inward,l.d);
            if(b==0) {if(a>0) return;}
            else if(b>0) lo=std::max(lo,a/b);
            else hi=std::min(hi,a/b);
        }
        if(lo<=hi) hits.push_back({lo,hi,unit(n),index,true});
        return;
    }
    // 射線對齊後用同一對頂點的乘積差測共邊，零值讓兩側圖元各自保留。
    int z=0;
    for(int i=1;i<3;++i) if(std::abs(l.d[i])>std::abs(l.d[z])) z=i;
    const int x=(z+1)%3,y=(z+2)%3;
    auto shear=[&](V p) {
        p-=l.o;
        return V{p[x]-l.d[x]/l.d[z]*p[z],p[y]-l.d[y]/l.d[z]*p[z],p[z]/l.d[z]};
    };
    const V a=shear(f[0]),b=shear(f[1]),c=shear(f[2]);
    const double u=b.x*c.y-b.y*c.x,v=c.x*a.y-c.y*a.x,w=a.x*b.y-a.y*b.x;
    if(std::min({u,v,w})<0&&std::max({u,v,w})>0) return;
    const double sum=u+v+w;
    if(sum==0) throw Error("EXECUTION_FAILED","Cannot resolve projected triangle",
                           {{"reason","PHYSICS_UNRESOLVED"},{"primitive_id",index}});
    const double t=(u*a.z+v*b.z+w*c.z)/sum;
    hits.push_back({t,t,unit(n),index});
}

struct Entry {
    double order,lower,upper;
    J data;
};
using Entries=std::vector<Entry>;
J key(const Body& b,const J& source) {
    return {{"entity_id",b.entity_id},{"body_id",b.body_id},{"shape_id",b.shape_id},
            {"geometry_instance_id",source.value("geometry_instance_id",b.body_id)},
            {"geometry_version",source.value("geometry_version",J(1))},
            {"material_id",b.material_id},{"response",b.response},{"blocking",b.response=="collision"}};
}
void intersect(const Body& b,const Line& line,Surfaces& surfaces,bool& interior) {
    const Line local{b.local_vector(line.o-b.center()),b.local_vector(line.d),line.lo,line.hi};
    if(b.kind=="box") box(local,b.half,surfaces,interior);
    else if(b.kind=="sphere"||b.kind=="capsule")
        rounded(local,b.radius,b.kind=="sphere"?0:b.half_height,surfaces,interior);
    else if(!b.triangles.empty()) {
        for(size_t i=0;i<b.triangles.size();++i) triangle(local,b.triangles[i],i,surfaces);
    } else throw Error("CAPABILITY_UNAVAILABLE","Unsupported ray geometry",{{"kind",b.kind}});
}
void ray(const Body& b,const J& id,const Line& line,Entries& hits,Entries& touch,J& inside) {
    Surfaces surfaces;
    bool interior=false;
    intersect(b,line,surfaces,interior);
    if(interior) inside.push_back(id);
    for(size_t k=0;k<surfaces.size();++k) {
        const auto& s=surfaces[k];
        if(!std::isfinite(s.t)||s.t<line.lo||s.t>line.hi) continue;
        const V point=line.point(s.t),normal=b.world_vector(s.normal);
        const double e=32*std::numeric_limits<double>::epsilon()*
                       std::max({1.,magnitude(line.o),magnitude(b.center()),std::abs(s.t)});
        J data=id;
        data.update({{"t_m",s.t},{"point_m",point},{"normal",normal},{"geometric_normal",normal},
                     {"front_face",dot(line.d,normal)<0},{"tangent",s.tangent},
                     {"primitive_id",s.primitive},{"root",b.triangles.empty()?k:0},
                     {"t_interval_m",{s.t-e,s.t+e}},{"position_error_m",V{e,e,e}}});
        if(s.end>s.t) data["coplanar_interval_m"]={s.t,s.end};
        hits.push_back({s.t,s.t-e,s.t+e,std::move(data)});
        if(s.t==line.lo) touch.push_back(hits.back());
    }
}

void volume(const Body& a,const Body& b,const J& id,double duration,int budget,
            Entries& hits,Entries& touch) {
    Body target=b;
    target.v={}; target.w={};
    const size_t count=b.triangles.size();
    if(count) target.triangles.resize(1);
    for(size_t k=0;k<std::max<size_t>(1,count);++k) {
        if(count) target.triangles[0]=b.triangles[k];
        auto record=[&](const Hit& h) {
            J data=id;
            data.update({{"primitive_id",k},{"root",0},{"point_m",h.point},{"normal",-h.normal},
                         {"depth_m",h.depth},{"time_s",h.time},{"time_interval_s",{h.lo,h.hi}},
                         {"iterations",h.iterations},{"fraction",duration==0?0:h.time/duration}});
            return Entry{h.time,h.lo,h.hi,std::move(data)};
        };
        if(auto initial=sweep(a,target,0,budget,true)) {
            touch.push_back(record(*initial));
            if(duration==0) hits.push_back(touch.back());
        }
        if(duration>0)
            if(auto h=sweep(a,target,duration,budget,false)) hits.push_back(record(*h));
    }
}

auto identity(const J& j) {
    return std::tie(j.at("entity_id"),j.at("shape_id"),j.at("geometry_instance_id"),
                    j.at("primitive_id"),j.at("root"),j.at("geometry_version"));
}
void ordered(Entries& entries) {
    std::sort(entries.begin(),entries.end(),[](const auto& a,const auto& b) {
        if(a.order!=b.order) return a.order<b.order;
        if(identity(a.data)==identity(b.data)) return a.data.at("body_id")<b.data.at("body_id");
        return identity(a.data)<identity(b.data);
    });
    entries.erase(std::unique(entries.begin(),entries.end(),[](const auto& a,const auto& b) {
        return a.order==b.order&&identity(a.data)==identity(b.data);
    }),entries.end());
}

J collect(Entries& entries) {
    J out=J::array();
    for(auto& entry:entries) out.push_back(std::move(entry.data));
    return out;
}

// 直線以公尺作排序參數，掃掠則用秒。旋轉時將整條轉軸路徑外擴，
// 只能拿來排除更遠的缺區，絕不當作幾何命中。
J trace(const J& q,const J& partitions,const std::vector<std::pair<Body,J>>& bodies,
        unsigned layer,unsigned mask) {
    const auto kind=q.at("kind").get<std::string>();
    const auto mode=q.at("mode").get<std::string>();
    const bool isRay=kind=="ray";
    require(isRay||kind=="sweep"||kind=="overlap","kind");
    require(mode=="any"||mode=="all"||(mode=="closest"&&kind!="overlap"),"mode");
    const auto origin=vector3(q.at("origin_m"));
    double radius=0;
    Body probe;
    Line path{origin,{},0,0};
    int budget=128;
    const bool axis_given=q.contains("rotation_axis_world");
    V axis{0,0,1};
    double angle=0;
    require(!axis_given||kind=="sweep","rotation_axis_world");
    require(!q.contains("orientation_xyzw")||(!isRay&&!q.contains("yaw_rad")),"orientation_xyzw");
    if(isRay) {
        path.d=direction(vector3(q.at("direction")));
        path.lo=q.at("t_min_m").get<double>();
        path.hi=q.at("t_max_m").get<double>();
        require(path.lo>=0&&path.lo<path.hi&&std::isfinite(path.hi),"t_max_m");
    } else {
        J params={{"entity_id","probe"},{"shape",q.at("shape")},{"position_m",origin}};
        if(q.contains("orientation_xyzw")) params["orientation_xyzw"]=q.at("orientation_xyzw");
        else params["yaw_rad"]=q.value("yaw_rad",0.);
        probe=parse_body(params);
        if(probe.kind!="box"&&probe.kind!="capsule"&&probe.kind!="sphere")
            throw Error("CAPABILITY_UNAVAILABLE","Unsupported query volume",{{"kind",probe.kind}});
        radius=norm(probe.offset)+(probe.kind=="box"?norm(probe.half):probe.radius+probe.half_height);
        if(kind=="sweep") {
            path.hi=q.value("duration_s",dt);
            require(path.hi>0&&std::isfinite(path.hi),"duration_s");
            const auto delta=vector3(q.at("delta_m"));
            path.d=probe.v=delta/path.hi;
            if(axis_given){
                if(probe.kind!="box")
                    throw Error("CAPABILITY_UNAVAILABLE","Only box probes support an explicit rotation axis",
                                {{"kind",probe.kind},{"field","rotation_axis_world"}});
                require(q.contains("angle_rad")&&q.at("angle_rad").is_number(),"angle_rad");
                auto& components=q.at("rotation_axis_world");
                require(components.is_array()&&components.size()==3&&
                        std::all_of(components.begin(),components.end(),[](auto& v){return v.is_number();}),
                        "rotation_axis_world");
                V input=vector3(components);
                require(magnitude(input)>0,"rotation_axis_world");
                axis=direction(input);
            }
            angle=q.value("angle_rad",0.);
            probe.w=axis*(angle/path.hi);
            require(std::isfinite(norm(probe.v))&&std::isfinite(norm(probe.w))&&
                    (angle==0||norm(probe.w)>0),"duration_s");
            budget=q.value("budget",128);
            require(budget>=0&&budget<=1000000,"budget");
        }
    }
    probe.layer=layer;
    probe.mask=mask;
    double bound=inf;
    J missing=J::array();
    for(auto& part:partitions) {
        if(part.value("loaded",true)) continue;
        const V pad{radius,radius,radius};
        const V low=vector3(part.at("min_m")),high=vector3(part.at("max_m"));
        require(low.x<=high.x&&low.y<=high.y&&low.z<=high.z,"partitions");
        Range range;
        if(!slab(path,low-pad,high+pad,range)) continue;
        const double dist=std::max(path.lo,std::nextafter(range.begin,-inf));
        bound=std::min(bound,dist);
        missing.push_back({{"partition_id",part.at("partition_id")},
                           {isRay?"lower_bound_m":"lower_bound_s",dist}});
    }
    Entries hits,touch;
    J inside=J::array();
    for(auto& [b,id]:bodies) {
        if(filtered(probe,b)) continue;
        if(isRay) ray(b,id,path,hits,touch,inside);
        else volume(probe,b,id,path.hi,budget,hits,touch);
        if(hits.size()>65536||touch.size()>65536)
            throw Error("RESOURCE_EXHAUSTED","Too many query intersections",{{"query_id",q.at("query_id")}});
    }
    ordered(hits);
    ordered(touch);
    auto interior_key=[](const J& j) {
        return std::tie(j.at("entity_id"),j.at("shape_id"),j.at("geometry_instance_id"),
                        j.at("geometry_version"));
    };
    std::sort(inside.begin(),inside.end(),[&](const J& a,const J& b) {
        if(interior_key(a)==interior_key(b)) return a.at("body_id")<b.at("body_id");
        return interior_key(a)<interior_key(b);
    });
    inside.erase(std::unique(inside.begin(),inside.end(),[&](const J& a,const J& b) {
        return interior_key(a)==interior_key(b);
    }),inside.end());
    bool unresolved=false;
    if(mode!="any") {
        for(size_t i=1;i<hits.size();++i) {
            if(hits[i].order!=hits[i-1].order&&hits[i].lower<=hits[i-1].upper)
                unresolved=true;
            if(mode=="closest"&&hits[i].order!=hits.front().order) break;
        }
    }
    const bool covered=missing.empty();
    const bool known=covered||(!hits.empty()&&
        (mode=="any"||(mode=="closest"&&bound>hits.front().upper)));
    const bool complete=known&&!unresolved;
    const bool found=!hits.empty();
    if(mode=="closest"&&!complete) hits.clear();
    if(mode!="all"&&hits.size()>1) hits.resize(1);
    J result={{"query_id",q.at("query_id")},{"kind",kind},{"mode",mode},
              {"status",unresolved?"unresolved":known?"complete":"unknown"},
              {"hit",complete?J(found):J(nullptr)},{"complete",complete},
              {"coverage",{{"complete",covered},{"missing",std::move(missing)}}},
              {"hits",collect(hits)},{"initial_touch",collect(touch)},{"initial_inside",std::move(inside)}};
    if(axis_given) result["motion"]={{"rotation_axis_world",axis},{"angle_rad",angle},
        {"duration_s",path.hi},{"angular_velocity_radps",probe.w},{"turns",angle/(2*std::acos(-1.))},
        {"origin_m",origin},{"delta_m",q.at("delta_m")},{"yaw_rad",probe.yaw}};
    if(axis_given&&probe.spatial){
        result["motion"].erase("yaw_rad");
        result["motion"]["orientation_xyzw"]=q.at("orientation_xyzw");
    }
    if(isRay) {result["ray_id"]=q.at("query_id");result["direction"]=path.d;}
    return result;
}
}

std::optional<RayHit> raycast(const Bodies& bodies,V origin,V d,double max_m,
                              std::string_view exclude_entity,unsigned mask) {
    require(max_m>0&&std::isfinite(max_m),"max_m");
    Line line{origin,direction(d),0,max_m};
    std::optional<RayHit> result;
    Surfaces surfaces;
    for(auto& body:bodies) {
        if(body.entity_id==exclude_entity||body.response!="collision"||!(body.layer&mask)) continue;
        bool interior=false;
        surfaces.clear();
        intersect(body,line,surfaces,interior);
        for(auto& s:surfaces) {
            if(!std::isfinite(s.t)||s.t<0||s.t>line.hi) continue;
            if(result&&s.t==line.hi&&
                std::tie(body.entity_id,body.shape_id,body.body_id)>=
                std::tie(result->body->entity_id,result->body->shape_id,result->body->body_id)) continue;
            result=RayHit{&body,s.t,line.point(s.t),body.world_vector(s.normal)};
            line.hi=s.t;
        }
    }
    return result;
}

J query(const J& world,const J& parameters) {
    const auto& queries=parameters.at("queries");
    require(queries.is_array()&&!queries.empty()&&queries.size()<=1024,"queries");
    const auto tick=world.at("tick").get<Tick>();
    if(parameters.value("tick",tick)!=tick)
        throw Error("NOT_FOUND","Physics snapshot not available",{{"tick",parameters.at("tick")}});
    const auto channel=parameters.value("channel","collision");
    const auto channels=world.value("channels",J::object());
    if(channel!="collision"&&!channels.contains(channel))
        throw Error("CAPABILITY_UNAVAILABLE","Unknown query channel",{{"channel",channel}});
    const auto config=channels.value(channel,J::object());
    const auto layer=config.value("layer",1u),mask=config.value("mask",~0u);
    if(parameters.contains("exclude")) require(parameters.at("exclude").is_array(),"exclude");
    const auto exclude=parameters.value("exclude",std::set<std::string>{});
    const auto partitions=world.value("partitions",J::array());
    std::set<std::string> unloaded;
    for(auto& part:partitions)
        if(!part.value("loaded",true)) unloaded.insert(part.at("partition_id").get<std::string>());
    std::vector<std::pair<Body,J>> bodies;
    for(auto& source:world.at("bodies")) {
        if(unloaded.contains(source.value("partition_id",""))) continue;
        auto b=parse_body(source);
        if(exclude.contains(b.entity_id)) continue;
        auto id=key(b,source);
        bodies.emplace_back(std::move(b),std::move(id));
    }
    J results=J::array();
    std::set<std::string> ids;
    size_t bytes=0;
    for(auto& q:queries) {
        auto id=q.at("query_id").get<std::string>();
        require(!id.empty()&&ids.insert(id).second,"query_id");
        auto row=trace(q,partitions,bodies,layer,mask);
        bytes+=row.dump().size();
        if(bytes>48*1024*1024)
            throw Error("RESOURCE_EXHAUSTED","Request a smaller physics query batch",{{"query_id",id}});
        results.push_back(std::move(row));
    }
    return {{"tick",tick},{"channel",channel},{"results",std::move(results)}};
}
}
