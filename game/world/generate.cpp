#include "generate.hpp"
#include <algorithm>
#include <array>
#include <charconv>
#include <cmath>
#include <limits>
#include <map>
#include <set>

namespace b3d::world {
namespace {
using Index = std::int64_t;
using std::string;
using std::to_string;
using Vec = std::array<double,3>;
constexpr auto invalid = "INVALID_ARGUMENT";
constexpr auto blue_wall = "city/west/homes/lot-01";

struct Grid {
    Index x,y;
    string id() const { return to_string(x)+","+to_string(y); }
    static Index parse(std::string_view s) {
        Index i{};
        const auto [end,error] = std::from_chars(s.data(),s.data()+s.size(),i);
        // Neighbour samples and the 2x regrid must also be representable.
        if (error != std::errc{} || end != s.data()+s.size() || to_string(i)!=s ||
            i < std::numeric_limits<Index>::min()/2+4 || i > std::numeric_limits<Index>::max()/2-4)
            throw Error(invalid,"cell outside generator neighbourhood",{{"axis",s}});
        return i;
    }
    static Grid read(std::string_view key) {
        auto comma=key.find(',');
        if(comma==key.npos) throw Error(invalid,"cell_id requires x,y");
        return {parse(key.substr(0,comma)),parse(key.substr(comma+1))};
    }
};

J recipe() {
    auto node=[](string id,J ports,J writes,int radius,int limit,J random) -> J {
        return {{"op",id+"@1.0.0"},{"inputs",ports},{"writes",writes},{"radius",radius},
                {"max_items",limit},{"random",random},{"deterministic",true}};
    };
    return {
        {"terrain",node("island.terrain",{{"seed","uint32"}},{"height_m","basin"},1,16,{"relief"})},
        {"roads",node("island.arterial",{{"height","terrain.height_m"},{"water","terrain.basin"},
              {"width","m [1,48]"}},{"road","bridge","portal"},1,128,J::array())},
        {"homes",node("city.homes",{{"population","person [0,2000]"},{"access","roads.road"}},
                        {"building","residents"},0,20,J::array())},
        {"vegetation",node("island.pines",{{"ground","terrain.height_m"},{"access","roads.road"},
                            {"occupied","homes.building"}},{"tree"},1,64,{"x","y","priority"})},
        {"compile",node("island.compile",{{"trees","vegetation.tree"},{"lanes","roads.road"},
                        {"lots","homes.building"}},{"visual","collision","navigation"},0,512,J::array())}
    };
}
const J& graph() { static const J value=recipe(); return value; }
bool legacy(const J& s) { return s.contains("space") && s.at("space").contains("tiles"); }

struct Context {
    const J& source;
    Grid grid;
    string id,world;
    double size;
    bool old;
    std::uint32_t seed;
    int population;
    double width;
    std::map<string,Grid> districts;
    explicit Context(const J& s,const string& key):source(s),grid(Grid::read(key)),id(key),
        world(s.at("world_id")),size(s.at("cell_size")),old(legacy(s)),seed(s.at("seed")),
        population(s.at("population")),width(s.at("road_width")) {
        if(!s.at("seed").is_number_integer() || s.at("seed")<0 || s.at("seed")>4294967295ULL ||
            !s.at("population").is_number_integer() || s.at("population")<0 || s.at("population")>2000 ||
            !std::isfinite(width) || width<1 || width>48 ||
            (!old && size!=128 && size!=256 && size!=512) ||
            (old && (!std::isfinite(size) || size<64 || size>1000000)))
            throw Error(invalid,"invalid world generation parameters");
        if(s.at("graph")!=graph()) {
            auto variant=graph();
            variant["terrain"]["op"]="island.lowlands@1.0.0";
            if(s.at("graph")!=variant) throw Error(invalid,"unsupported generator graph or version");
        }
        if(old) for(const auto& tile:s.at("space").at("tiles")){
            const auto& xy=tile.at("xy");
            Grid at{xy.at(0),xy.at(1)};
            if(!districts.emplace(tile.at("id").get<string>(),at).second)
                throw Error(invalid,"duplicate source tile");
        }
    }
    bool road()const {return grid.y==0;}
    bool tower()const {return !old && grid.y==0 && grid.x==Index(600/size);}
    bool city()const {
        if(old) return std::any_of(districts.begin(),districts.end(),
            [&](auto& d){ return d.second.id()==id; });
        return grid.y==0 && grid.x>=Index(300/size) && grid.x<=Index(498/size);
    }
    string house_cell(const string& lot) const {
        if(old) {
            const auto it=districts.find(lot.substr(5,lot.find('/',5)-5));
            return it==districts.end() ? "" : it->second.id();
        }
        auto pos=lot.rfind("lot-");
        if(pos==string::npos) return "";
        int k{};
        auto [p,e]=std::from_chars(lot.data()+pos+4,lot.data()+lot.size(),k);
        if(e!=std::errc{} || p!=lot.data()+lot.size() || k<1 || k>10) return "";
        return Grid{Index((300+22*(k-1))/size),0}.id();
    }
    string anchor(const string& key) const {
        if(key.starts_with("city/")) return house_cell(key);
        if(key=="lighthouse/Beacon_Lamp") return Grid{Index(600/size),0}.id();
        auto a=key.find('/'),b=key.find('/',a+1);
        if(a==string::npos || b==string::npos) return "";
        return key.substr(a+1,b-a-1);
    }
};

// Static fields sample the same four corners on either side of a seam.
double random_unit(std::uint32_t seed,const string& stream) {
    auto hex=sha256("island.rng@1/"+to_string(seed)+"/"+stream);
    std::uint32_t word{};
    std::from_chars(hex.data(),hex.data()+8,word,16);
    return word/4294967296.0;
}
J terrain(const Context& c) {
    J heights=J::array();
    const double relief=c.source.at("graph").at("terrain").at("op")=="island.terrain@1.0.0" ? 12. : 2.;
    for(int y=0;y<=1;++y) for(int x=0;x<=1;++x) {
        Grid point{c.grid.x+x,c.grid.y+y};
        const double noise=random_unit(c.seed,"terrain/"+point.id()+"/relief");
        heights.push_back(point.y==0 ? -1. : point.y<0 ? -4.-4.*noise : 2.+noise*relief);
    }
    J t={{"heights_m",heights},{"size_m",c.size},{"coast",c.grid.y==0},
         {"outlet",Grid{c.grid.x,c.grid.y-1}.id()}};
    if(c.grid.x==Index(400/c.size) && c.grid.y>=0 && !c.old)
        t["river_x_m"]=400-c.grid.x*c.size;
    return t;
}
// These binary64 values become part of the cell digest. std::lerp may use
// either a fused or a separately rounded multiply/add across libraries.
double terrain_lerp(double a,double b,double t) {
    if(t==0.) return a;
    if(t==1.) return b;
    if((a<=0. && b>=0.) || (a>=0. && b<=0.)) return t*b+(1.-t)*a;
    return std::fma(t,b-a,a);
}
double sample(const J& t,double x,double y) {
    const double size=t.at("size_m");
    if(!std::isfinite(x) || !std::isfinite(y) || x<0 || y<0 || x>size || y>size)
        throw Error(invalid,"terrain sample outside cell");
    const auto& h=t.at("heights_m");
    double z=terrain_lerp(terrain_lerp(h[0].get<double>(),h[1].get<double>(),x/size),
                          terrain_lerp(h[2].get<double>(),h[3].get<double>(),x/size),y/size);
    if(t.at("coast").get<bool>() && y<=64)
        z=y<32 ? y/32.-1 : z*((y-32)/32.);
    if(t.contains("river_x_m")) {
        const double distance=std::abs(t.at("river_x_m").get<double>()-x);
        double taper=t.at("coast").get<bool>() ? std::min(1.,y/16.) : 1.;
        z-=4.*taper*std::max(0.,1.-distance/10.);
    }
    return z;
}
} // namespace

double terrain_height(const J& cell,double x,double y) {return sample(cell.at("terrain"),x,y);}

J default_source() {
    return {{"world_id","island.relight"},{"seed",42},{"population",1000},{"road_width",6},
        {"cell_size",256},{"graph",graph()},
        {"overrides",{{blue_wall,{{"field","facade"},{"base","brick"},{"value","blue"},
                                {"fixed",true},{"actor","creator"}}}}},
        {"asset_lock",{{"city",sha256("city.homes@1.0.0")},{"road",sha256("island.arterial@1.0.0")},
                       {"lighthouse",sha256("island.lighthouse@1.0.0")}}}};
}

J dependencies(const J& source,const string& cell_id) {
    Context c(source,cell_id);
    static const auto standard=sha256(graph().dump());
    J d={{"world_id",c.world},{"seed",c.seed},{"cell_id",cell_id},{"cell_size",c.size},
         {"graph_digest",source.at("graph")==graph() ? standard : sha256(source.at("graph").dump())},
         {"terrain_interpolation","bilinear.fma@1"},
         {"rng","island.rng@1"},{"asset_lock",J::object()},{"overrides",J::object()}};
    const auto& lock=source.at("asset_lock");
    auto asset=[&](const string& name) {
        if(!lock.contains(name) || !lock.at(name).is_string())
            throw Error(invalid,"asset lock missing",{{"asset_id",name}});
        auto rev=lock.at(name).get<string>();
        if(rev.size()!=64 || rev.find_first_not_of("0123456789abcdef")!=string::npos)
            throw Error(invalid,"invalid asset revision",{{"asset_id",name}});
        d["asset_lock"][name]=rev;
    };
    if(c.city()) { asset("city"); d["population"]=c.population; }
    if(c.road()) { asset("road"); d["road_width"]=c.width; }
    if(c.tower()) asset("lighthouse");
    if(c.old) d["tiles"]=source.at("space").at("tiles");
    for(auto& [key,edit]:source.at("overrides").items()) {
        string owner=edit.value("owner_cell","");
        string origin=edit.value("source_cell",c.anchor(key));
        if(owner==cell_id || origin==cell_id || (!c.old && c.size!=256 && key.find("/vegetation/")!=string::npos))
            d["overrides"][key]=edit;
    }
    return d;
}

namespace {
using Catalog=std::map<string,J>;
J entity(const Context& c,const string& id,const string& kind,Vec local,Vec half) {
    return {{"entity_id",id},{"source_cell",c.id},{"owner_cell",c.id},
            {"kind",kind},{"local",local},{"half_extent",half}};
}
void place(Catalog& out,J e) {
    string id=e.at("entity_id");
    if(!out.emplace(id,std::move(e)).second)
        throw Error(invalid,"duplicate entity_id",{{"entity_id",id}});
}
struct Candidate { string key; double x,y,priority; };

// Generate in a permanent source grid. A one-anchor halo provides a strict
// total order for pairs that straddle the ownership boundary.
void trees(const Context& c,const J& t,Catalog& out) {
    if(c.grid.y<0) return;
    const double span=c.old ? c.size : 256.;
    auto anchors=[&](Index i) -> std::pair<Index,int> {
        if(c.size==span) return {i,1};
        if(c.size>span) return {i*2,2};
        return {i/2-Index(i<0 && i%2!=0),1};
    };
    auto [ax,nx]=anchors(c.grid.x);
    auto [ay,ny]=anchors(c.grid.y);
    auto offset=[&](Index a,Index i){
        if(c.size==span) return double(a-i)*span;
        if(c.size>span) return double(a-i*2)*span;
        return double(a*2-i)*c.size;
    };
    std::vector<Candidate> all;
    for(Index j=ay-1;j<ay+ny+1;++j) for(Index i=ax-1;i<ax+nx+1;++i) {
        if(j<0) continue;
        const string path=c.world+"/"+Grid{i,j}.id()+"/vegetation/pine-";
        // A protected interior candidate for gameplay and two edge candidates.
        for(int k=0;k<3;++k) {
            string key=path+to_string(k);
            const auto rng=[&](const char* purpose){return random_unit(c.seed,key+purpose);};
            double x=k==0 ? span*(.14+.18*rng("/x")) : k==1 ? 4*rng("/x") : span-4*rng("/x");
            double y=k==0 ? span*(.65+.2*rng("/y")) : span*(.45+.45*rng("/y"));
            if(span<128) y=span-3;
            all.push_back({key,x+offset(i,c.grid.x),y+offset(j,c.grid.y),rng("/priority")});
        }
    }
    for(const auto& a:all) {
        if(a.x<0 || a.x>=c.size || a.y<0 || a.y>=c.size) continue;
        bool reject=false;
        for(const auto& b:all) {
            if(std::tie(b.priority,b.key)>=std::tie(a.priority,a.key)) continue;
            double dx=b.x-a.x,dy=b.y-a.y;
            if(dx*dx+dy*dy<25) {reject=true;break;}
        }
        if(!reject && (!t.contains("river_x_m") || std::abs(t.at("river_x_m").get<double>()-a.x)>11))
            place(out,entity(c,a.key,"tree",{a.x,a.y,3+sample(t,a.x,a.y)},{.35,.35,3}));
    }
}
Catalog raw(const Context& c,const J& t) {
    Catalog out;
    if(c.road()) {
        auto road=entity(c,c.world+"/"+c.id+"/arterial/coast","road",{c.size/2,32,-.1},
                         {c.size/2,c.width/2,.1});
        road["width"]=c.width;
        road["direction"]={1,0,0};
        road["bridge"]=t.contains("river_x_m");
        road["centerline"]={{0,32,0},{c.size,32,0}};
        road["segments"]=J::array();
        // The sixty 10 m source pieces are independently addressable, even
        // when the execution partition clips the same piece in two cells.
        if(!c.old && c.grid.x>=0 && c.grid.x<=Index(600/c.size)) {
            double start=c.grid.x*c.size;
            for(int i=0;i<60;++i) {
                double lo=std::max(0.,10*i-start),hi=std::min(c.size,10*i+10-start);
                if(lo<hi) road["segments"].push_back({{"source_key","road/span-"+to_string(i)},
                                                       {"x_m",{lo,hi}},{"owns_start",10*i>=start}});
            }
        }
        place(out,std::move(road));
    }
    if(c.city()) {
        std::vector<std::pair<string,Grid>> districts(c.districts.begin(),c.districts.end());
        if(c.old) std::sort(districts.begin(),districts.end(),[](auto& a,auto& b){
            return std::tie(a.second.x,a.second.y)<std::tie(b.second.x,b.second.y);
        });
        else districts={{"west",c.grid},{"east",c.grid}};
        int remaining=c.population;
        for(const auto& [name,at]:districts) {
            const auto people=std::clamp(remaining,0,1000);
            remaining-=people;
            if(at.id()!=c.id) continue;
            for(int i=0;i*100<people;++i) {
                double x=c.old ? c.size*(.05+.09*i) : 300+22*i-c.grid.x*c.size;
                if(x<0 || x>=c.size) continue;
                double y=c.old || name=="west" ? 46 : 72;
                auto suffix="lot-"+string(i<9?"0":"")+to_string(i+1);
                auto id="city/"+name+"/homes/"+suffix;
                auto home=entity(c,id,"building",{x,y,4+sample(t,x,y)},{4,4,4});
                home["facade"]="brick";
                home["residents"]=std::min(100,people-i*100);
                home["lot"]="city/"+name+"/lots/"+suffix;
                home["access"]={{"road","city/"+name+"/roads/"+suffix},{"junction",{x,32,0}}};
                place(out,std::move(home));
            }
        }
    }
    if(c.tower()){
        auto tower=entity(c,"lighthouse/Beacon_Lamp","lighthouse",{600-c.grid.x*c.size,50,9},{5,5,9});
        tower["source_name"]="Beacon_Lamp";
        tower["lamp"]=false;
        place(out,std::move(tower));
    }
    trees(c,t,out);
    return out;
}

void override_entities(const Context& c,Catalog& out,J& conflicts,const J& edits) {
    for(const auto& [id,edit]:edits.items()) {
        auto owner=edit.value("owner_cell",c.id);
        auto origin=edit.value("source_cell",c.anchor(id));
        if(edit.contains("add")) {
            if(owner!=c.id) continue;
            const auto& a=edit.at("add");
            auto e=entity(c,id,a.at("kind").get<string>(),a.at("local").get<Vec>(),
                          a.value("half_extent",Vec{.5,.5,.5}));
            e["manual"]=true;
            place(out,std::move(e));
        } else if(owner!=c.id) {
            out.erase(id);
            continue;
        } else if(!out.contains(id) && origin!=c.id && !origin.empty() && edit.contains("owner_cell")) {
            Context other(c.source,origin);
            auto from=raw(other,terrain(other));
            if(from.contains(id)) place(out,std::move(from.at(id)));
        }
        if(!out.contains(id)) continue; // global orphan detection at the world index
        J& e=out.at(id);
        if(edit.value("delete",false)) {
            if(e.at("kind")=="road") throw Error(invalid,"cannot delete a shared road locally");
            out.erase(id);
            continue;
        }
        e["owner_cell"]=owner;
        e["fixed"]=edit.value("fixed",false);
        J record={{"actor",edit.value("actor","editor")},{"source_key",id}};
        if(edit.contains("field")) {
            string field=edit.at("field");
            if(field!="local" && field!="facade" && field!="asset" && field!="lamp")
                throw Error(invalid,"unknown override field",{{"field",field}});
            if(field=="local" && e.at("kind")=="road") throw Error(invalid,"shared road alignment is global");
            J prior=e.contains(field)?e.at(field):J(nullptr);
            const auto &v=edit.at("value");
            if((field=="facade" && !v.is_string()) || (field=="lamp" && !v.is_boolean()) ||
               (field=="asset" && (!v.is_object() || !v.contains("revision") || !v.contains("asset_id"))))
                throw Error(invalid,"invalid field value",{{"field",field}});
            J base=edit.value("base",prior);
            if(base!=prior && prior!=v)
                conflicts.push_back({{"code","OVERRIDE_CONFLICT"},{"target",id},{"field",field},
                                     {"base",base},{"generated",prior},{"value",v}});
            e[field]=v;
            record.update({{"field",field},{"base",base},{"generated",prior},{"value",v}});
        }
        e["override"]=std::move(record);
    }
}

void boundaries(const Context& c,const J& t,J& edges,J& portals) {
    for(const string side:{"west","east","north","south"}) {
        const bool vertical=side=="west" || side=="east";
        Grid start{c.grid.x+(side=="east"),c.grid.y+(side=="north")};
        double axis=(side=="north" || side=="east")?c.size:0;
        J edge={{"start",start.id()},{"axis",vertical?"y":"x"},{"length_m",c.size},
                {"height_m",J::array()},{"world_id",c.world}};
        for(int i=0;i<=4;++i) {
            double along=c.size*i/4;
            edge["height_m"].push_back(sample(t,vertical?axis:along,vertical?along:axis));
        }
        if(!vertical && t.contains("river_x_m") && start.y>0)
            edge["water"]={{"river_x_m",t.at("river_x_m")},{"depth_m",4},{"flow","south"}};
        if(vertical && c.road()) {
            J port={{"portal_id","road/"+start.id()},{"origin",start.id()},{"local",{0,32,0}},
                    {"direction",{1,0,0}},{"width",c.width},
                    {"revision",c.source.at("asset_lock").at("road")}};
            portals.push_back(port);
            edge["road"]=port;
        }
        edges[side]={{"digest",sha256(edge.dump())},{"content",std::move(edge)}};
    }
}
} // namespace

J generate(const J& source,const string& cell_id) {
    Context c(source,cell_id);
    auto deps=dependencies(source,cell_id);
    J t=terrain(c),conflicts=J::array();
    auto catalog=raw(c,t);
    override_entities(c,catalog,conflicts,deps.at("overrides"));
    J portals=J::array(),edges=J::object(),entities=J::array(),collision=J::array(),references=J::array();
    boundaries(c,t,edges,portals);
    int residents=0,count=0;
    for(auto& [id,e]:catalog) {
        const auto& local=e.at("local");
        const auto& half=e.at("half_extent");
        if(!local.is_array() || local.size()!=3 || half.size()!=3)
            throw Error(invalid,"expected local xyz and half_extent");
        auto p=local.get<Vec>(),h=half.get<Vec>();
        for(int i=0;i<3;++i)
            if(!std::isfinite(p[i]) || !std::isfinite(h[i]) || h[i]<=0 || h[i]>c.size ||
               (i<2 && (p[i]<0 || p[i]>=c.size))) throw Error(invalid,"entity outside owner cell",{{"entity_id",id}});
        if(e.at("kind")=="tree") ++count;
        residents+=e.value("residents",0);
        if(c.road() && e.at("kind")=="building" && std::abs(p[1]-32)<h[1]+c.width/2) {
            conflicts.push_back({{"code","ROAD_OVERLAP"},{"target",id},{"fixed",e.value("fixed",false)},
                {"road",c.world+"/"+cell_id+"/arterial/coast"},{"cell_id",cell_id},
                {"region",{{p[0]-h[0],std::max(p[1]-h[1],32-c.width/2)},
                           {p[0]+h[0],std::min(p[1]+h[1],32+c.width/2)}}},
                {"options",{"narrow_road","move_house","reroute"}}});
        }
        if(e.at("source_cell")!=cell_id) references.push_back({{"entity_id",id},{"source_cell",e.at("source_cell")}});
        for(int dx=-1;dx<=1;++dx) for(int dy=-1;dy<=1;++dy) {
            if((!dx&&!dy) || (dx<0 && p[0]>=h[0]) || (dy<0 && p[1]>=h[1]) ||
               (dx>0 && p[0]+h[0]<=c.size) || (dy>0 && p[1]+h[1]<=c.size)) continue;
            references.push_back({{"entity_id",id},{"overlaps",Grid{c.grid.x+dx,c.grid.y+dy}.id()}});
        }
        collision.push_back({{"entity_id",id},{"local",local},{"half_extent",half}});
        entities.push_back(std::move(e));
    }
    auto digest=sha256(t.dump()+collision.dump());
    J sim={{"trees",count},{"residents",residents},{"road",c.road()},{"river",t.contains("river_x_m")},
           {"land_use",residents?"city":c.grid.y<0?"ocean":c.road()?"coast":"forest"}};
    J bounds={{"min",{to_string(c.grid.x),to_string(c.grid.y)}},
              {"max_exclusive",{to_string(c.grid.x+1),to_string(c.grid.y+1)}},{"size_m",c.size}};
    const auto n=entities.size();
    return {{"cell_id",cell_id},{"bounds",std::move(bounds)},
        {"layers",{"terrain","simulation","visual","collision","navigation"}},
        {"entities",std::move(entities)},{"references",std::move(references)},{"edges",std::move(edges)},
        {"terrain",std::move(t)},{"portals",std::move(portals)},{"visual_lods",{"full","bounds","terrain"}},
        {"collision",std::move(collision)},{"collision_digest",digest},{"simulation",std::move(sim)},
        {"resources",{{"ram_bytes",16384+4096*n},{"vram_bytes",1024+1024*n}}},
        {"dependencies",std::move(deps)},{"conflicts",std::move(conflicts)}};
}

J validate_edges(const J& cell,const J& neighbor) {
    Grid a=Grid::read(cell.at("cell_id").get<string>()),b=Grid::read(neighbor.at("cell_id").get<string>());
    string side,other;
    if(a.x+1==b.x && a.y==b.y) {side="east";other="west";}
    else if(a.x-1==b.x && a.y==b.y) {side="west";other="east";}
    else if(a.y+1==b.y && a.x==b.x) {side="north";other="south";}
    else if(a.y-1==b.y && a.x==b.x) {side="south";other="north";}
    else throw Error(invalid,"cells are not adjacent");
    const auto& left=cell.at("edges").at(side);
    const auto& right=neighbor.at("edges").at(other);
    auto valid=[](const J& value,const J& edge){
        if(!edge.contains("content") || !edge.contains("digest") || edge.at("digest")!=sha256(edge.at("content").dump())) return false;
        const auto& profile=edge.at("content");
        if(!profile.contains("road")) return true;
        if(!value.contains("portals")) return false;
        const auto& ports=value.at("portals");
        return std::count(ports.begin(),ports.end(),profile.at("road"))==1;
    };
    J out=J::array();
    if(left!=right || !valid(cell,left) || !valid(neighbor,right))
        out.push_back({{"code","SEAM_MISMATCH"},{"cell_id",a.id()},{"neighbor",b.id()},{"side",side}});
    return out;
}
}
