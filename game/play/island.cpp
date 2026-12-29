#include "island.hpp"
#include "island_cooked.hpp"
#include "physics/ccd.hpp"
#include <numbers>
#include <map>
#include <set>

namespace b3d::play {
using namespace physics;
static bool raised(const J& s,const char* id) {
    return s.value("lift_door","")==id &&
        s.at(std::string_view(id)=="tower_door"?"tower_open":"warehouse_open")==true;
}
V door_center(const J& s,const char* id) {
    if(s.contains("door_bindings")&&s.at("door_bindings").contains(id)) {
        const auto& binding=s.at("door_bindings").at(id);
        V center=binding.at("center_m");
        if(raised(s,id)) center.z+=binding.at("lift_m").get<double>();
        return center;
    }
    return std::string_view(id)=="tower_door"?V{605,32,1.8}:V{-7,32,1.3};
}

const J& island_content() {
    // A single immutable package is shared by local, network and headless sessions.
    static const J data=[] {
        std::string bytes;
        for(const auto* chunk:cooked::chunks) bytes+=chunk;
        if(sha256(bytes)!=cooked::digest) throw Error("INVALID_ARGUMENT","Island package digest mismatch");
        auto asset=J::parse(bytes);
        asset.at("metadata")["content_sha256"]=cooked::digest;
        return asset;
    }();
    return data;
}

namespace {
std::array<double,16> asset_matrix(const J& nodes,const std::string& id) {
    const auto& node=nodes.at(id);
    std::array<double,16> m=node.at("matrix");
    std::set<std::string> visited{id};
    auto parent=node.at("parent");
    while(!parent.is_null()) {
        auto key=parent.get<std::string>();
        if(!visited.insert(key).second) throw Error("INVALID_ARGUMENT","Scene hierarchy contains a cycle");
        const auto& n=nodes.at(key);
        const auto matrix=n.at("matrix").get<std::array<double,16>>();
        std::array<double,16> product{};
        for(int r=0;r<4;++r) for(int c=0;c<4;++c) for(int k=0;k<4;++k)
            product[4*r+c]+=matrix[4*r+k]*m[4*k+c];
        m=product;
        parent=n.at("parent");
    }
    return m;
}

// Inverse of the parent's linear transform applied to a world-space +Z lift.
V local_lift(const J& nodes,const J& parent,double lift) {
    if(parent.is_null()) return {0,0,lift};
    const auto m=asset_matrix(nodes,parent.get<std::string>());
    const V column{m[1]*m[6]-m[2]*m[5], m[2]*m[4]-m[0]*m[6], m[0]*m[5]-m[1]*m[4]};
    const double det=m[8]*column.x+m[9]*column.y+m[10]*column.z;
    if(!std::isfinite(det)||std::abs(det)<1.e-12)
        throw Error("INVALID_ARGUMENT","Lift door requires an invertible parent");
    return column*(lift/det);
}
}

J island_lights(const J& asset) {
    J lights=J::array();
    const auto& nodes=asset.at("nodes");
    for(const auto& [id,node]:nodes.items()) {
        if(!node.contains("light")||!node.at("light").is_object()||!node.value("visible",true)) continue;
        const auto& source=node.at("light");
        // Never reinterpret Blender energy (W) as candela.
        if(source.value("unit","")!="cd"||source.value("kind","")!="point") continue;
        auto invalid=[&]{throw Error("INVALID_ARGUMENT","Invalid point light",{{"entity_id",id}});};
        if(!source.contains("intensity")||!source.at("intensity").is_number()||
           !source.contains("color")||!source.at("color").is_array()||source.at("color").size()!=3) invalid();
        const double intensity=source.at("intensity");
        const auto& color=source.at("color");
        if(!std::isfinite(intensity)||intensity<0.) invalid();
        for(const auto& c:color)
            if(!c.is_number()||!(c>=0.&&c<=1.)) invalid();
        const auto m=asset_matrix(nodes,id);
        for(int i:{3,7,11}) if(!std::isfinite(m[i])) invalid();
        if(!intensity) continue;
        if(color==J::array({0,0,0})) invalid();
        if(lights.size()>=4) throw Error("CAPABILITY_UNAVAILABLE","Island preview supports up to four point lights");
        const double z=m[11];
        lights.push_back({{"id",id},{"kind","point"},{"unit","cd"},{"position",{m[3],m[7],z}},
                          {"intensity",intensity},{"color",color},
                          {"ground_lux",z>0.?intensity/std::max(.01,z*z):0.}});
    }
    return lights;
}

// Freeze the authored door geometry in the session. Replay and collision queries
// do not depend on a later edit to a project or on the editor remaining open.
void bind_island_asset(J& s,const J& asset) {
    const auto& nodes=asset.at("nodes");
    island_lights(asset); // Validate before publishing a session or switching a manifest.
    J bindings=J::object();
    for(auto id:{"tower_door","warehouse_door"}) {
        if(!nodes.contains(id)) continue;
        const auto& node=nodes.at(id);
        const auto m=asset_matrix(nodes,id);
        V lo{},hi{};
        bool first=true;
        if(!node.at("mesh").is_null()) {
            const auto& mesh=asset.at("meshes").at(node.at("mesh").get<std::string>());
            for(const auto& point:mesh.at("positions")) {
                const V p=point;
                for(int r=0;r<3;++r) {
                    auto x=m[4*r]*p.x+m[4*r+1]*p.y+m[4*r+2]*p.z+m[4*r+3];
                    if(!std::isfinite(x)) throw Error("INVALID_ARGUMENT","Invalid door bounds",{{"entity_id",id}});
                    lo[r]=first?x:std::min(lo[r],x);
                    hi[r]=first?x:std::max(hi[r],x);
                }
                first=false;
            }
        }
        if(first) throw Error("INVALID_ARGUMENT","Interactive door requires a mesh",{{"entity_id",id}});
        V size=hi-lo;
        // A flat authored panel still needs a thin collision surface.
        for(int axis=0;axis<3;++axis) size[axis]=std::max(size[axis],.01);
        bindings[id]={{"center_m",(lo+hi)*.5},{"size_m",size}};
        if(s.value("lift_door","")==id) {
            const double roof=std::string_view(id)=="tower_door"?3.8:3.2;
            const double lift=std::max(size.z,roof-(lo.z+hi.z-size.z)*.5)+.05;
            bindings[id]["lift_m"]=lift;
            bindings[id]["local_delta_m"]=local_lift(nodes,node.at("parent"),lift);
        }
    }
    if(s.contains("lift_door")&&!bindings.contains(s.at("lift_door").get<std::string>()))
        throw Error("INVALID_ARGUMENT","Lift door requires an authored door mesh");
    if(!bindings.empty()) s["door_bindings"]=std::move(bindings);
    else s.erase("door_bindings");
}

void merge_island_asset(J& scene,const J& s,const J& asset) {
    const auto lamp_materials=scene.at("nodes").at("Beacon_Lamp").at("materials");
    for(auto group:{"nodes","materials","meshes","textures"}) scene[group].update(asset.at(group));
    if(asset.contains("metadata") && asset.at("metadata").is_object() &&
       asset.at("metadata").value("format","")=="island.relight.v1")
        scene.at("nodes").at("Beacon_Lamp").at("materials")=lamp_materials;
    // A door that has already opened must not be reintroduced by the source overlay.
    auto& nodes=scene.at("nodes");
    for(auto id:{"tower_door","warehouse_door"}) {
        auto key=std::string_view(id)=="tower_door"?"tower_open":"warehouse_open";
        if(s.at(key)!=true||!nodes.contains(id)) continue;
        if(!raised(s,id)) {nodes[id]["visible"]=false; continue;}
        const V delta=s.at("door_bindings").at(id).at("local_delta_m");
        auto& m=nodes.at(id).at("matrix");
        for(int i=0;i<3;++i) m[4*i+3]=m.at(4*i+3).get<double>()+delta[i];
    }
    scene["lights"]=island_lights(scene);
}

namespace {
constexpr double pi = std::numbers::pi;
using Color = unsigned;
constexpr Color cream=0xfff3cb, ink=0x173144, vermilion=0xdf392b, gold=0xffb51b, cyan=0x32d4db;
constexpr Color slate=0x405663, timber=0x995439, copper=0xab4126, blue=0x287fcb;
struct Part {
    std::string id;
    V center,size;
    Color color;
    double yaw=0;
    std::string mesh="box";
    double roll=0;
};
using Parts=std::vector<Part>;
bool showing_dock(const J& s) {
    return s.value("dock_showcase",false)&&s.contains("dock_presentation");
}
void dock_parts(Parts& parts,const J& s,const char* key) {
    if(!s.value("dock_enabled",false) || !s.contains("effects") || !s.at("effects").contains(key)) return;
    for(const auto& part:s.at("effects").at(key)) {
        const auto& id=part.at("id").get_ref<const std::string&>();
        if(showing_dock(s)&&id.starts_with("dock/sail/")) continue;
        parts.push_back({id,part.at("center").get<V>(),
                         part.at("size").get<V>(),part.at("color").get<Color>()});
    }
}
const Parts& cooked_solids() {
    static const Parts parts=[] {
        const auto& map=island_content();
        const auto& road=map.at("metadata").at("road_collider");
        // The 60 source spans form a single plane. A fused collider avoids
        // internal edges beneath the wheels at the two streaming boundaries.
        Parts out{{"road",road.at("center_m").get<V>(),road.at("size_m").get<V>(),slate}};
        for(const auto& [id,node]:map.at("nodes").items()) {
            if(!id.starts_with("city/")) continue;
            const auto& m=node.at("matrix");
            out.push_back({id,{m.at(3),m.at(7),m.at(11)},{m.at(0),m.at(5),m.at(10)},0});
        }
        return out;
    }();
    return parts;
}

Parts terrain(const J& s) {
    Parts parts{
        {"harbor",{-8,32,-.53},{16,18,1.06},0xb88967},
        {"quayside",{399,42.8,-.5},{222,15.6,1},0xbf926f},
        {"tower_parking",{609,32,-.5},{18,20,1},0x977565},
        {"barrier",{-10,32,.15},{.25,4.0,.3},gold},
        {"warehouse/north",{-5,34,1.5},{4,.2,3},0x397787},
        {"warehouse/south",{-5,30,1.5},{4,.2,3},0x397787},
        {"warehouse/roof",{-5,32,3.1},{4.6,4.6,.2},copper},
        {"tower/floor",{607.5,32,.30},{5.2,5,.60},0x948c84},
        {"tower/north",{607.5,34.4,2.10},{5,.2,3},cream},
        {"tower/south",{607.5,29.6,2.10},{5,.2,3},cream},
        {"tower/east",{610,32,2.1},{.2,5,3},cream},
        {"tower/roof",{607.5,32,3.7},{5.4,5.4,.2},ink},
        {"panel",{608,32,1.65},{.4,1.6,2.1},ink},
        {"step/1",{603.3,32,.1},{.6,3.2,.2},0xb4a683},
        {"step/2",{603.9,32,.2},{.6,3.2,.4},0xd0bb93},
        {"step/3",{604.55,32,.3},{.7,3.2,.6},0xe5d3ab}
    };
    for (int side:{-1,1}) {
        const std::string face=side<0?"/right":"/left";
        parts.push_back({"warehouse"+face,{-7,32+side*1.55,1.5},{.2,.9,3},0x397787});
        parts.push_back({"tower"+face,{605,32+side*1.8,2.1},{.2,1.4,3},cream});
        parts.push_back({"rail"+face,{300,32+side*2.96,.36},{592,.08,.72},0x8c999b});
    }
    const auto& solids=cooked_solids();
    parts.insert(parts.end(),solids.begin(),solids.end());
    parts.push_back({"warehouse/lintel",{-7,32,2.8},{.2,2.2,.4},timber});
    parts.push_back({"tower/lintel",{605,32,3.3},{.2,2.2,.6},ink});
    auto door=[&](const char* id,V size,Color color) {
        if(s.contains("door_bindings")&&s.at("door_bindings").contains(id))
            size=s.at("door_bindings").at(id).at("size_m").get<V>();
        parts.push_back({id,door_center(s,id),size,color});
    };
    if(!s.at("warehouse_open")||raised(s,"warehouse_door")) door("warehouse_door",{.16,2.2,2.6},timber);
    if(!s.at("tower_open")||raised(s,"tower_door")) door("tower_door",{.16,2.2,2.4},copper);
    dock_parts(parts,s,"solids");
    return parts;
}

Body solid(const Part& part) {
    Body b;
    b.entity_id=b.shape_id=b.body_id=part.id;
    b.p=part.center;
    b.half=part.size*.5;
    b.yaw=part.yaw;
    return b;
}

J primitive(int sides,double top=1,double bevel=0,double rake=0) {
    J p=J::array(),indices=J::array(),normals=J::array(),uv=J::array();
    auto triangle=[&](V a,V b,V c) {
        V n=unit(cross(b-a,c-a));
        for(auto v:{a,b,c}) {
            indices.push_back(p.size()); p.push_back(v); normals.push_back(n); uv.push_back({0.,0.});
        }
    };
    auto edge=[&](int i,double z,double scale) {
        double a=2*pi*i/sides+(sides==4?pi/4:0);
        double radius=scale*(sides==4?std::sqrt(.5):.5);
        return V{std::cos(a)*radius,std::sin(a)*radius+rake*(z+.5),z};
    };
    for(int i=0;i<sides;++i) {
        double rim=bevel>0?.65:1.;
        auto a=edge(i,-.5,rim),b=edge(i+1,-.5,rim);
        triangle({0,0,-.5},b,a);
        auto ring=[&](double z,double scale) {
            auto c=edge(i+1,z,scale),d=edge(i,z,scale);
            triangle(a,b,c); triangle(a,c,d);
            a=d; b=c;
        };
        if(bevel>0) ring(-.5+bevel,1.);
        ring(.5-bevel,top);
        if(bevel>0) ring(.5,top*rim);
        triangle({0,0,.5},a,b);
    }
    return {{"positions",std::move(p)},{"indices",std::move(indices)},{"normals",std::move(normals)},{"uv",std::move(uv)}};
}

void vehicle_parts(Parts& out,const J& s) {
    const V origin=s.at("car_position_m");
    const double yaw=s.at("car_yaw");
    auto add=[&](std::string id,V center,V size,Color color) {
        out.push_back({"car/"+id,origin+rotate(center,yaw),size,color,yaw});
    };
    add("body",{0,0,.65},{3.50,1.70,.66},0xeb5d2b);
    add("cabin",{-.25,0,1.24},{1.95,1.48,.6},0x24596f);
    add("roof",{-.25,0,1.6},{2.1,1.64,.14},cream);
    add("grille",{1.76,0,.63},{.05,1.45,.21},ink);
    add("bumper",{-1.76,0,.43},{.08,1.77,.16},cream);
    add("plate",{-1.76,0,.71},{.04,.55,.23},gold);
    for(int side:{-1,1}) {
        std::string suffix=std::to_string(side);
        add("lamp/"+suffix,{1.77,.59*side,.83},{.05,.36,.2},cream);
        add("stop/"+suffix,{-1.77,.6*side,.78},{.05,.35,.21},s.value("braking",false)?0xff7150:0xa9271b);
        add("trim/"+suffix,{-.1,.75*side,1.26},{.12,.07,.55},ink);
        for(int axle:{-1,1}) {
            std::string id=suffix+"/"+std::to_string(axle);
            add("wheel/"+id,{axle*1.13,.8*side,.335},{.68,.26,.67},0x142633);
            add("hub/"+id,{axle*1.13,.94*side,.335},{.38,.035,.38},0xb4c5c5);
        }
    }
}

// Local axes of the keeper: -X faces the pier entrance, +Y is screen left.
void keeper_parts(Parts& out,double time,const J* hair) {
    const V pivot=hair?hair->at("head").get<V>():V{};
    const double yaw=hair?hair->at("yaw_rad").get<double>():0.;
    bool head=false;
    auto add=[&](std::string name,V p,V size,Color color,const char* mesh="round",double roll=0.) {
        V center=V{-12.5,32,0}+p;
        if(head&&hair) center=pivot+rotate(center-pivot,yaw);
        out.push_back({"keeper/"+name,center,size,color,head?yaw:0.,mesh,roll});
    };
    constexpr Color oilskin=0xffb125, skin=0xf4af7c, wool=0xfff6df;
    add("coat",{0,0,.98},{.49,.73,.77},oilskin,"slope");
    add("placket",{-.211,0,.96},{.056,.072,.63},0xc37119,"box");
    for(int i=0;i<3;i++) add("button/"+std::to_string(i),{-.241,0,.78+.17*i},{.04,.049,.049},ink);
    add("scarf",{-.012,0,1.32},{.47,.593,.156},vermilion,"flare");
    add("tail",{-.237,.154,1.105},{.066,.137,.38},vermilion,"box",.21);
    head=true;
    add("face",{-.01,0,1.584},{.453,.507,.47},skin);
    add("beard",{-.078,0,1.402},{.34,.386,.222},0xf4e6cb,"flare");
    add("chin",{-.169,0,1.367},{.245,.326,.12},wool);
    add("smile",{-.286,0,1.46},{.024,.114,.043},0x773e34);
    add("nose",{-.258,0,1.556},{.144,.103,.093},0xeb906a);
    add("cap",{-.005,0,1.858},{.49,.556,.164},0x213f56,"flare");
    add("band",{-.017,0,1.778},{.52,.57,.078},ink,"drum");
    add("braid",{-.02,0,1.802},{.532,.58,.018},gold,"drum");
    add("brim",{-.163,0,1.742},{.39,.581,.05},ink);
    add("badge",{-.296,0,1.854},{.033,.099,.091},gold);
    add("star",{-.315,0,1.854},{.012,.039,.042},ink,"box",pi/4);
    for(int side:{-1,1}) {
        auto key="/"+std::to_string(side);
        head=true;
        add("ear"+key,{0,.244*side,1.568},{.101,.072,.116},skin);
        add("eye"+key,{-.215,.086*side,1.612},{.037,.041,.061},ink);
        add("spark"+key,{-.233,.086*side+.004,1.626},{.008,.012,.014},cream,"box");
        add("brow"+key,{-.213,.098*side,1.677},{.045,.102,.026},wool,"box",-.16*side);
        add("moustache"+key,{-.28,.068*side,1.502},{.105,.167,.063},wool,"round",-.29*side);
        head=false;
        add("leg"+key,{0,.147*side,.52},{.226,.212,.42},slate,"slope");
        add("boot"+key,{0,.147*side,.218},{.244,.227,.32},ink,"flare");
        add("toe"+key,{-.07,.147*side,.093},{.398,.255,.18},ink);
    }
    add("arm/1",{0,.341,1.012},{.216,.195,.603},oilskin,"round",.205);
    add("cuff/1",{0,.396,.802},{.203,.185,.084},ink,"drum",.205);
    add("hand/1",{-.021,.411,.711},{.158,.155,.171},skin);
    add("arm/-1",{0,-.387,1.174},{.221,.206,.444},oilskin,"round",-.79);
    // Rotate the sleeve and mitten together about the elbow.
    double angle=.245+.17*std::sin(time*3.);
    auto wave=[&](double d) {return V{-.046,-.515-d*std::sin(angle),1.046+d*std::cos(angle)};};
    add("sleeve",wave(.138),{.203,.197,.387},oilskin,"round",angle);
    add("cuff/-1",wave(.295),{.206,.206,.081},ink,"drum",angle);
    add("hand/-1",wave(.411),{.107,.149,.192},skin,"round",angle);
    add("thumb",wave(.383)+V{-.023,.082,.01},{.082,.075,.112},skin,"round",-.45);
}

void harbor_parts(Parts& out,V eye,double time) {
    for(int side:{-1,1}) {
        std::string key="coast/"+std::to_string(side)+"/";
        // Overlap low rock shelves and distant peaks with a broken horizon.
        for(int i=0;i<5;i++) {
            auto id=key+std::to_string(i);
            double x=82.+i*19.,y=32+side*(x+14)*(.43+.172*i+.079*side);
            double h=6.+((i*17+side*7+9)%21);
            out.push_back({id+"/peak",{x,y,h*.47-1},{x*.42,x*.34,h},0x416f84,i*.7,"peak"});
            out.push_back({id+"/cliff",{x-12,y,-.25},{x*.32,x*.28,h*.29},0x2e5262,i*.4,"slope"});
            out.push_back({id+"/grass",{x-12,y,h*.145-.39},{x*.235,x*.211,1.4},0x609477,i*.4,"slope"});
        }
        if(eye.x>95) continue;
        const double y=32+side*8.85;
        for(int i=0;i<5;i++) {
            auto id=key+"post/"+std::to_string(i);
            double x=-13.+i*3.;
            out.push_back({id,{x,y,.01},{.36,.36,2.27},0x74442f,0,"drum"});
            out.push_back({id+"/cap",{x,y,1.16},{.4,.4,.109},ink,0,"drum"});
            out.push_back({id+"/coil",{x,y,.906},{.397,.397,.158},0xe9c58c,0,"drum"});
            if(i>0) for(int j=0;j<4;j++) {
                double dz=.141*(2*j-3)/2.;
                out.push_back({id+"/line/"+std::to_string(j),{x-2.625+j*.75,y,.912-.282+.0705*((j-2)*(j-2)+(j-1)*(j-1))*.5},
                               {.053,.053,std::hypot(.75,dz)+.012},0xd1a276,pi/2,"box",std::atan2(.75,dz)});
            }
        }
        const V boat=side>0?V{10,49,-.81}:V{24,1,-.81};
        auto add=[&](std::string id,V offset,V size,Color color,const char* mesh="box",double angle=0.) {
            out.push_back({key+id,boat+V{0,0,.078*std::sin(time*1.7+side)}+rotate(offset,.65*side),size,color,.65*side+angle,mesh});
        };
        add("hull",{0,0,0},{1.67,5.76,1.41},side>0?vermilion:ink,"flare");
        add("gunwale",{0,0,.706},{2.31,7.84,.239},cream,"drum");
        add("mast",{0,0,4.68},{.142,.142,8.18},timber);
        add("canvas",{0,1.58,4.59},{.124,2.97,6.92},cream,"sail");
        add("boom",{0,1.6,1.079},{.163,3.31,.125},timber);
        add("jib",{0,-1.17,3.78},{.112,2.05,4.99},side>0?gold:vermilion,"sail",pi);
        add("pennant",{0,.749,8.47},{.096,1.56,.607},vermilion);
    }
    if(eye.x>40) return;
    constexpr Color stone[]={0xb5a28b,0xbca892,0xaf9f8d,0xb7a793,0xbba38c};
    for(int row=0;row<10;row++) {
        double left=23.;
        for(int i=0;left<41.;i++) {
            double width=std::min(41.-left,(i==0&&row%2)?1.5:3.);
            out.push_back({"quay/"+std::to_string(row)+"/"+std::to_string(i),{-15.2+row*1.6,left+width*.5,.001},
                           {1.573,width-.029,.017},stone[(i*3+row*7+row/2)%5]});
            left+=width;
        }
    }
}

void details(Parts& out,const J& s,V eye) {
    const double t=s.at("tick").get<double>()/60;
    bool lit=s.at("beacon");
    keeper_parts(out,t,showing_dock(s)?&s.at("dock_presentation").at("hair"):nullptr);
    if(showing_dock(s)) {
        out.push_back({"dock/mast",{-12.32,32.47,1.025},{.038,.038,2.05},timber,0,"drum"});
        out.push_back({"dock/finial",{-12.32,32.47,2.065},{.075,.075,.078},gold,0,"round"});
    }
    harbor_parts(out,eye,t);
    out.insert(out.end(),{
        {"ocean",{300,32,-1.14},{2000,2000,.12},0x087486},
        {"panel/face",{607.77,32,2.1},{.08,1.34,.86},slate},
        {"panel/light",{607.72,32,2.30},{.04,.89,.15},lit?cyan:vermilion},
        {"panel/socket",{607.72,32,1.92},{.06,.6,.25},lit?gold:ink},
        {"warehouse/canopy",{-7.41,32,2.78},{.83,3,.15},gold},
        {"warehouse/sign",{-7.16,32,3.24},{.12,2,.45},0x245467},
        {"warehouse/badge",{-7.23,32,3.24},{.05,.83,.17},gold},
        {"tower/awning",{604.73,32,3.35},{.78,3,.11},vermilion},
    });
    if(!s.at("fuse_claimed")) {
        out.push_back({"fuse",{-5.6,32,1.51},{.22,.22,.52},cyan,0,"drum"});
        for(int sign:{-1,1}) out.push_back({"fuse/end/"+std::to_string(sign),{-5.6,32,1.51+sign*.24},{.28,.28,.12},gold,0,"drum"});
    }
    for(int side:{-1,1}) {
        std::string key=std::to_string(side);
        out.push_back({"road/edge/"+key,{300,32+side*2.61,.012},{600,.09,.02},cream});
    }
    for(const auto& home:cooked_solids()) {
        if(!home.id.starts_with("city/")) continue;
        const auto [x,y,z]=home.center;
        const auto [w,d,h]=home.size;
        out.push_back({home.id+"/roof",{x,y,z+h/2+.16},{w+.7,d+.6,.34},ink});
        if(z>h/2) out.push_back({home.id+"/base",{x,y,(z-h/2)/2},{w,d,z-h/2},slate});
        for(int j=0;j<3;j++) out.push_back({home.id+"/window/"+std::to_string(j),
            {x+(j-1)*2.5,y-d/2-.05,z+h*.15},{1.6,.12,1.4},lit?gold:ink});
    }
    for(int i=0;i<6;i++) out.push_back({"barrier/stripe/"+std::to_string(i),{-10.13,30.28+i*.67,.15},{.03,.28,.3},ink});
    for(int i=0;i<60;i++) {
        std::string id="road/"+std::to_string(i);
        out.push_back({id+"/dash",{5+i*10.,32,.016},{4,.11,.02},gold});
        if(i%2==0) out.push_back({id+"/pier",{5+i*10.,32,-1.55},{1,5,1.2},slate});
        if(i%6==0) {
            out.push_back({id+"/post",{5+i*10.,29.2,1.1},{.1,.1,2.2},ink});
            out.push_back({id+"/marker",{5+i*10.,29.2,2.13},{.1,.94,.56},cyan});
            out.push_back({id+"/bar",{4.94+i*10.,29.2,2.13},{.03,.62,.13},ink});
        }
    }
    if(lit) {
        double a=t*.7;
        out.push_back({"tower/beam",{607.5+7*std::cos(a),32+7*std::sin(a),16.03},{14.,.48,.26},gold,a});
    }
    if(s.at("weather")=="rain") {
        for(int i=0;i<70;i++) {
            V offset={std::sin(i*18.1)*9,std::cos(i*81.7)*9,8.-std::fmod(t*13+i*3.3,10.)};
            out.push_back({"rain/"+std::to_string(i),eye+offset,{.018,.018,.31},0xc5edff});
        }
    }
    vehicle_parts(out,s);
    dock_parts(out,s,"decor");
    if(s.contains("npc") && s.at("npc").contains("actors")) {
        for(const auto& [id,actor]:s.at("npc").at("actors").items()) {
            if(actor.value("level","near")=="far" || !actor.contains("position_m")) continue;
            const auto p=actor.at("position_m").get<V>();
            const auto v=actor.value("velocity_mps",V{});
            const double yaw=std::atan2(v.y,v.x);
            auto add=[&](std::string name,V offset,V size,Color color) {
                out.push_back({"npc/"+id+"/"+name,p+rotate(offset,yaw),size,color,yaw});
            };
            add("coat",{0,0,.99},{.39,.52,.88},blue);
            add("face",{0,0,1.56},{.34,.38,.35},0xdf9969);
            add("cap",{.04,0,1.79},{.46,.45,.13},ink);
            add("band",{0,0,1.17},{.42,.56,.06},gold);
            double swing=.17*std::min(1.,norm(v))*std::sin(t*9);
            for(int side:{-1,1}) {
                add("foot/"+std::to_string(side),{side*swing,.15*side,.29},{.29,.22,.58},ink);
                add("arm/"+std::to_string(side),{-side*swing,.35*side,1},{.16,.16,.67},blue);
            }
        }
    }
}
} // namespace

Bodies island_bodies(const J& s,bool include_car) {
    Bodies all;
    for(auto& part:terrain(s)) {
        Body b=solid(part);
        if(s.at("weather")=="rain") b.friction=.4;
        all.push_back(std::move(b));
    }
    if(include_car) {
        V p=s.at("car_position_m");
        all.push_back(solid({"car",p+V{0,0,.86},{3.5,1.7,1.72},0,s.at("car_yaw")}));
    }
    return all;
}

J island_walls(const J& s) {
    J walls=J::array();
    for(auto& b:island_bodies(s,false))
        if(b.p.z+b.half.z>.5) walls.push_back({{"id",b.entity_id},{"min",b.p-b.half},{"max",b.p+b.half}});
    return walls;
}

// A second camera consumes the same committed tick. It never advances the
// solver, changes player aim, or requests a new visibility-dependent LOD.
J dock_camera(const J& s) {
    auto shot=[](V eye,V target,double fov) {
        return J{{"origin_m",eye},{"forward",unit(target-eye)},{"up",{0,0,1}},
                 {"fov_y_rad",fov},{"near_m",.045},{"far_m",1400}};
    };
    const V p=s.at("position_m");
    const int stage=s.contains("effects")&&s.at("effects").is_object()?s.at("effects").value("stage",0):0;
    if(s.at("tick").get<Tick>()<=120)
        return shot({-13.15,30.06,1.95},{-12.5,32,1.54},.89);
    if(stage==0 || (stage==1 && p.y<30.7))
        return shot({-10.65,27.99,1.75},{-8,29,1},1.03);
    if(stage<5 || (p.x>=-4.5 && p.x<0 && !s.at("driving").get<bool>())) {
        // Stay inside the warehouse walls. The tank is outside its open east end.
        const double x=std::clamp(p.x,-6.1,-3.2);
        return shot({x-.62,30.34,2.14},{x+.4,32,.84},1.13);
    }
    if(s.at("driving").get<bool>())
        return shot(p+rotate({5,1.75,2.2},s.at("yaw_rad")),p+V{0,0,.87},1.);
    return shot({-13.15,30.06,1.95},{-12.5,32,1.54},.89);
}

namespace {
// Fixed meshes allow the GPU to reuse the same geometry and acceleration
// structures. Only the instance bases change as the solver moves each point.
template<typename Emit>
void dock_geometry(J& meshes,const J& s,Emit emit) {
    const auto& presentation=s.at("dock_presentation");
    const auto& hair=presentation.at("hair");
    static const J lock=primitive(5,.78);
    static const J patch={{"positions",{{0,0,0},{1,0,0},{0,1,0},{0,0,0},{0,1,0},{1,0,0}}},
                          {"indices",{0,1,2,3,4,5}},
                          {"normals",{{0,0,1},{0,0,1},{0,0,1},{0,0,-1},{0,0,-1},{0,0,-1}}},
                          {"uv",{{0,0},{1,0},{0,1},{0,0},{0,1},{1,0}}}};
    meshes["dock/lock"]=lock;
    meshes["dock/patch"]=patch;
    auto strand=[&](const J& line,size_t index,bool fine) {
        const std::string id=(fine?"keeper/wisp/":"keeper/hair/")+std::to_string(index)+"/";
        const Color color=fine?0xd6c5ef:(index%3?0xb5a0cf:0x967fb5);
        const double width=fine?.012:(hair.at("fine").empty()?.031:.023);
        for(size_t i=1;i<line.size();++i) {
            const V a=line.at(i-1),b=line.at(i),z=b-a;
            if(norm(z)<1e-8) continue;
            const V axis=std::abs(unit(z).x)<.9?V{1,0,0}:V{0,1,0};
            const double d=width*(1.-.37*double(i-1)/(line.size()-1));
            const V x=unit(cross(axis,z))*d, y=unit(cross(z,x))*d;
            emit(id+std::to_string(i),"dock/lock",color,(a+b)*.5,x,y,z);
        }
    };
    for(size_t i=0;i<hair.at("curves").size();++i)
        strand(hair.at("curves").at(i).at("x"),i,false);
    for(size_t i=0;i<hair.at("fine").size();++i) strand(hair.at("fine").at(i),i,true);
    auto cloth=[&](const J& state,bool flag) {
        const auto& points=state.at("vertices");
        const size_t cols=state.at("cols"),rows=state.at("rows");
        auto point=[&](size_t i) {
            const V v=points.at(i);
            return flag?v:V{-6+v.y,32+v.x,1.2+v.z};
        };
        for(size_t r=1;r<rows;++r) for(size_t c=1;c<cols;++c) {
            const size_t i=(r-1)*cols+c-1;
            const auto id=(flag?"dock/flag/":"dock/sail/")+std::to_string(i);
            const Color color=flag?(r==1||r==4?0x0ed5a5:(c==3||c==4?0xfc623b:cream)):0xf5dc91;
            auto face=[&](V a,V b,V d,const char* suffix) {
                const V n=cross(b-a,d-a);
                if(norm(n)>1e-10) emit(id+suffix,"dock/patch",color,a,b-a,d-a,unit(n));
            };
            face(point(i),point(i+1),point(i+cols),"/a");
            face(point(i+1),point(i+cols+1),point(i+cols),"/b");
        }
    };
    cloth(presentation.at("flag"),true);
    if(s.contains("effects")&&s.at("effects").is_object())
        cloth(s.at("effects").at("systems").at("sail"),false);
}
}

J island_scene(const J& s) {
    V base=s.at("position_m");
    V eye=base+V{0,0,1.55};
    double yaw=s.at("yaw_rad"),pitch=s.at("pitch_rad");
    if(s.at("driving")) {
        Body probe;
        probe.kind="sphere"; probe.radius=.18;
        probe.p=base+V{0,0,1.8};
        probe.v=rotate({-5,0,1.35},yaw);
        double distance=1.;
        for(auto& b:island_bodies(s,false))
            if(auto hit=sweep(probe,b,1.)) distance=std::min(distance,hit->time);
        eye=probe.p+probe.v*distance;
        pitch-=.21;
    }
    V forward=rotate({std::cos(pitch),0,std::sin(pitch)},yaw);
    J camera={{"origin_m",eye},{"forward",forward},{"up",{0,0,1}},{"fov_y_rad",1.17},{"near_m",.045},{"far_m",1400}};
    static const J mesh={{"box",primitive(4)},{"drum",primitive(20)},{"cap",primitive(20,.06)},
                         {"round",primitive(8,1,.24)},{"flare",primitive(8,1.35)},
                         {"slope",primitive(8,.72)},{"peak",primitive(7,.21)},
                         {"sail",primitive(4,.043,0,-.475)}};
    J asset={{"nodes",J::object()},{"materials",J::object()},{"meshes",mesh},{"textures",J::object()},{"camera",camera}};
    // Geometry from M5 is drawn directly. The collision prisms for roads
    // and homes must not be drawn again over their own source surfaces.
    const auto& map=island_content();
    asset["metadata"]=map.at("metadata");
    for(auto key:{"meshes","nodes","materials"}) asset.at(key).update(map.at(key));
    auto parts=terrain(s);
    std::erase_if(parts,[&](const Part& p){return p.id=="road" || map.at("nodes").contains(p.id);});
    parts.push_back({"road/support",{300,32,-.505},{600,6,.99},slate});
    details(parts,s,eye);
    const double light=s.value("daylight",1.);
    auto channel=[](Color value){ return std::pow((value&255)/255.,2.2); };
    auto& materials=asset["materials"];
    auto& nodes=asset["nodes"];
    auto emit=[&](const std::string& id,const std::string& shape,Color rgb,J transform) {
        const bool bright=s.at("beacon") && (id=="Beacon_Lamp" || id=="tower/beam" || rgb==gold);
        const auto material=(bright?"glow/":"paint/")+std::to_string(rgb);
        if(!materials.contains(material)) {
            double exposure=bright?1.:light;
            materials[material]={{"base_color",{channel(rgb>>16)*exposure,channel(rgb>>8)*exposure,channel(rgb)*exposure,1.}},
                                 {"texture",nullptr},{"metallic",0.},{"roughness",.78}};
        }
        nodes[id]={{"name",id},{"parent",nullptr},
                   {"matrix",std::move(transform)},
                   {"mesh",shape},{"materials",{material}},{"visible",true},{"source",{{"generation_key",id}}},
                   {"components",J::object()}};
    };
    for(auto& [_,material]:materials.items()) {
        auto& color=material.at("base_color");
        for(int i=0;i<3;++i) color[i]=color.at(i).get<double>()*light;
    }
    auto& lamp=nodes.at("Beacon_Lamp");
    if(!s.at("beacon")) {
        materials["paint/beacon_off"]={{"base_color",{channel(0x37)*light,channel(0x50)*light,channel(0x69)*light,1.}},
                                      {"texture",nullptr},{"metallic",0.},{"roughness",.75}};
        lamp.at("materials")={"paint/beacon_off"};
    } else {
        const auto original=lamp.at("materials").at(0).get<std::string>();
        materials["glow/beacon"]=map.at("materials").at(original);
        lamp.at("materials")={"glow/beacon"};
    }
    for(const auto& part:parts) {
        auto [x,y,z]=part.size;
        auto [a,b,c]=part.center;
        double cs=std::cos(part.yaw),sn=std::sin(part.yaw);
        double cr=std::cos(part.roll),sr=std::sin(part.roll);
        emit(part.id,part.mesh,part.color,{cs*x,-sn*cr*y,sn*sr*z,a,sn*x,cs*cr*y,-cs*sr*z,b,0,sr*y,cr*z,c,0,0,0,1});
    }
    if(showing_dock(s)) dock_geometry(asset.at("meshes"),s,[&](const std::string& id,const std::string& shape,
                                                             Color rgb,V origin,V x,V y,V z) {
        emit(id,shape,rgb,{x.x,y.x,z.x,origin.x,x.y,y.y,z.y,origin.y,x.z,y.z,z.z,origin.z,0,0,0,1});
    });
    return asset;
}
}
