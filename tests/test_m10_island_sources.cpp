#include "play/island.hpp"
#include "world/generate.hpp"
#include <algorithm>
#include <array>
#include <cmath>
#include <iostream>
#include <map>
#include <set>
#include <stdexcept>

using namespace b3d;
using namespace b3d::play;
using physics::V;
using std::string;

namespace {
void require(bool ok,const string& reason) {
    if(!ok) throw std::runtime_error(reason);
}
void same(double a,double b,const string& label) {
    require(std::abs(a-b)<=1e-6,label+": "+std::to_string(a)+" vs "+std::to_string(b));
}
struct Bounds { V lo,hi; };

// Measure the actual indexed surface in world metres, independent of the cooker's bounds.
Bounds measure(const J& scene,const string& key,const string& source) {
    const auto& node=scene.at("nodes").at(key);
    require(node.at("visible")==true && node.at("parent").is_null(),key+" not a visible root");
    require(node.at("source").at("generation_key")==source,key+" wrong source");
    const auto& mesh=scene.at("meshes").at(node.at("mesh").get<string>());
    const auto matrix=node.at("matrix").get<std::array<double,16>>();
    const auto& indices=mesh.at("indices");
    require(!indices.empty() && indices.size()%3==0,key+" invalid triangle count");
    Bounds out{};
    bool first=true;
    for(const auto& index:indices) {
        const V p=mesh.at("positions").at(index.get<size_t>());
        for(int i=0;i<3;++i) {
            auto row=matrix.data()+4*i;
            double x=row[0]*p.x+row[1]*p.y+row[2]*p.z+row[3];
            require(std::isfinite(x),key+" non-finite vertex");
            if(first || x<out.lo[i]) out.lo[i]=x;
            if(first || x>out.hi[i]) out.hi[i]=x;
        }
        first=false;
    }
    return out;
}

void check() {
    auto session=create_session(J::object());
    const auto scene=island_scene(session);
    const auto& nodes=scene.at("nodes");
    const auto& metadata=scene.at("metadata");
    const auto& bindings=metadata.at("bindings");
    require(bindings.at("character")==session.at("player_id") &&
            bindings.at("quest")==session.at("scenario_id"),"identity bindings");
    for(auto role:{"keeper","warehouse_door","tower_door","parking","vehicle","fuse","panel","Beacon_Lamp","city","road"})
        require(nodes.at(bindings.at(role).get<string>()).at("visible")==true,string("missing binding ")+role);
    std::map<string,physics::Body> solids;
    for(const auto& body:island_bodies(session,false))
        require(solids.emplace(body.entity_id,body).second,"duplicate collision "+body.entity_id);
    const auto& road=solids.at("road");
    const auto source=world::default_source();
    std::set<string> homes;
    std::map<string,int> owners;
    int spans=0,pieces=0,towers=0,residents=0;
    double cursor=0;
    for(int grid=0;grid<3;++grid) {
        const auto cell=world::generate(source,std::to_string(grid)+",0");
        const auto offset=cell.at("bounds").at("size_m").get<double>()*grid;
        for(const auto& e:cell.at("entities")) {
            const auto id=e.at("entity_id").get<string>();
            auto pos=e.at("local").get<V>();
            pos.x+=offset;
            const V half=e.at("half_extent");
            if(e.at("kind")=="building") {
                require(homes.insert(id).second,"duplicated streamed home "+id);
                const auto geom=measure(scene,id,id);
                const auto& body=solids.at(id);
                for(int i=0;i<3;++i) {
                    same(geom.lo[i],pos[i]-half[i],id+" streamed minimum");
                    same(geom.hi[i],pos[i]+half[i],id+" streamed maximum");
                    same(body.p[i],pos[i],id+" collision center");
                    same(body.half[i],half[i],id+" collision extent");
                }
                require(geom.lo.y>road.p.y+road.half.y,id+" overlaps route");
                residents+=e.at("residents").get<int>();
            } else if(e.at("kind")=="road") {
                for(const auto& seg:e.at("segments")) {
                    const auto key=seg.at("source_key").get<string>();
                    const auto geom=measure(scene,key,key);
                    const auto lo=offset+seg.at("x_m").at(0).get<double>();
                    const auto hi=offset+seg.at("x_m").at(1).get<double>();
                    same(lo,cursor,key+" streamed gap");
                    same(lo,std::max(offset,geom.lo.x),key+" clipped start");
                    same(hi,std::min(offset+2*half.x,geom.hi.x),key+" clipped end");
                    same(geom.lo.y,pos.y-half.y,key+" left edge");
                    same(geom.hi.y,pos.y+half.y,key+" right edge");
                    same(geom.lo.z,pos.z+half.z,key+" surface");
                    same(geom.hi.z,road.p.z+road.half.z,key+" collision surface");
                    same(geom.lo.y,road.p.y-road.half.y,key+" collision minimum");
                    same(geom.hi.y,road.p.y+road.half.y,key+" collision maximum");
                    if(seg.at("owns_start")==true) {
                        require(++owners[key]==1,key+" duplicate owner");
                        same(geom.lo.x,10.*spans,key+" start");
                        same(geom.hi.x,10.*++spans,key+" end");
                    } else require(owners.contains(key),key+" orphan fragment");
                    ++pieces;
                    cursor=hi;
                }
            } else if(e.at("kind")=="lighthouse") {
                ++towers;
                const auto lamp=measure(scene,"Beacon_Lamp",id);
                const V center=(lamp.lo+lamp.hi)*.5;
                same(center.x,607.5,"lamp x");
                same(center.y,32,"lamp y");
                same(center.z,16.03,"lamp z");
                require(std::floor(center.x/cell.at("bounds").at("size_m").get<double>())==grid,
                        "lamp outside streaming owner");
            }
        }
    }
    require(towers==1 && homes.size()==10 && residents==1000,"missing landmarks");
    require(spans==60 && pieces==62,"expected splits at x=256 and x=512");
    same(road.p.x-road.half.x,0,"road begins at harbor");
    same(road.p.x+road.half.x,cursor,"road meets parking");
    for(const auto& [key,body]:solids)
        if(key.find("/homes/")!=string::npos) require(homes.contains(key),"stale collision "+key);
    for(const auto& [key,node]:nodes.items()) {
        if(key.find("/homes/")!=string::npos && node.at("visible")==true)
            require(homes.contains(key.substr(0,key.find('/',key.find("/homes/")+7))),"stale building "+key);
    }
    session["beacon"]=true;
    const auto lit=island_scene(session);
    auto paint=[](const J& image) {
        const auto key=image.at("nodes").at("Beacon_Lamp").at("materials").at(0).get<string>();
        return image.at("materials").at(key).at("base_color");
    };
    require(lit.at("nodes").at("tower/beam").at("visible")==true && paint(scene)!=paint(lit),
            "lamp does not respond to quest");
    std::cout<<J{{"homes",homes.size()},{"residents",residents},{"source_spans",spans},
                 {"stream_fragments",pieces},{"road_m",cursor},{"beacons",towers}}.dump()<<'\n';
}
}

int main() {
    try { check(); }
    catch(const std::exception& e) { std::cerr<<e.what()<<'\n'; return 1; }
}
