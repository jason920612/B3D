#include "nav.hpp"
#ifdef B3D_HAS_WORLD
#include "world/stream.hpp"
#endif
#include <algorithm>
#include <array>
#include <cmath>
#include <map>
#include <numbers>
#include <queue>
#include <set>
#include <tuple>
#include <vector>

namespace b3d::npc {
namespace {
using Id = std::string;
using IDs = std::set<Id>;
using Point = std::array<double,3>;
using Column = std::pair<long long,long long>;
using Cost = std::int64_t;

void require(bool ok, const Id& field) {
    if (!ok) throw Error("INVALID_ARGUMENT","Invalid navigation input",{{"field",field}});
}
IDs strings(const J& list) {
    require(list.is_array(),"array");
    IDs ids;
    for (const auto& v : list)
        require(v.is_string() && v!="" && ids.insert(v.get<Id>()).second,"unique IDs");
    return ids;
}
Point point(const J& v) {
    require(v.is_array() && v.size()==3,"position_m");
    auto p = v.get<Point>();
    for (double d : p) require(std::abs(d)<=1e10,"coordinate range");
    return p;
}
double distance(Point a,Point b) {
    return std::hypot(a[0]-b[0],a[1]-b[1],a[2]-b[2]);
}
Cost cost(const J& item,const Id& field,Cost fallback) {
    if (!item.contains(field)) return fallback;
    auto value=item.at(field).get<Cost>();
    require(item.at(field).is_number_integer() && value>=0 && value<=1000000000,field);
    return value;
}
Id project(const J& nodes,double limit,const J& endpoint) {
    const auto& cell=endpoint.at("cell_id");
    auto p=point(endpoint.at("position_m"));
    double best=limit;
    Id key;
    for (const auto& [id,node] : nodes.items()) {
        if (node.at("cell_id")!=cell) continue;
        auto d=distance(point(node.at("position_m")),p);
        if (d<best || (key.empty() && d==best)) {
            best=d;
            key=id;
        }
    }
    require(!key.empty(),"endpoint projection");
    return key;
}

// Each span is one sloped top face of a collision slab in a grid column.
// Coordinates are sampled in one shared, metre-based frame across all cells.
struct Span {
    Id id, surface, cell;
    double z, rise, thickness;
    Cost penalty;
    bool allowed;
    double top(int edge) const { return z + rise*edge*0.5; }
};
using Grid = std::map<Column,std::vector<Span>>;
constexpr std::array<Column,4> offsets{{{1,0},{0,1},{-1,0},{0,-1}}};

bool free_headroom(const Span& floor,const std::vector<Span>& column,double height) {
    for (auto& s : column) {
        if (&s==&floor) continue;
        for (int edge : {-1,1})
            if (s.top(edge)>floor.top(edge) && s.top(edge)-s.thickness<floor.top(edge)+height) return false;
    }
    return true;
}

J compile(const J& p,const J& settings,const J& cells,const J& profile) {
    const auto pitch=settings.value("resolution_m",1.0), radius=profile.at("radius").get<double>(),
        height=profile.at("height").get<double>(), step=profile.at("step_height").get<double>(),
        slope=profile.at("max_slope").get<double>(), speed=profile.value("speed_mps",1.5);
    require(pitch>=0.05 && pitch<=256 && radius>0 && radius<=pitch*8 && height>0 && step>=0
        && step<height && slope>=0 && slope<90 && speed>=0.01 && speed<1000,"walk profile");
    if (profile.value("mode","walk")!="walk")
        throw Error("CAPABILITY_UNAVAILABLE","Only layered ground navigation is available");
    auto gridline=[&](double x) {
        auto index=std::llround(x/pitch);
        require(std::abs(x-index*pitch)<1e-5,"collision edge off grid");
        return index;
    };
    auto overrides=settings.value("overrides",J::object());
    require(overrides.is_object(),"overrides");
    J nodes=J::object(), rejected=J::object(), neighbors=J::object(), portals=J::array();
    Grid grid;
    IDs surfaces;
    size_t count=0;
    for (const auto& [cell,data] : cells.items()) {
        require(data.contains("cell_revision") && data.contains("collision_digest") &&
                data.at("surfaces").is_array(),"collision metadata");
        neighbors[cell]=J::object();
        for (const auto& s : data.at("surfaces")) {
            Id key=s.at("id");
            require(!key.empty() && surfaces.insert(key).second,"surface id");
            auto a=point(s.at("min_m")), b=point(s.at("max_m"));
            auto x0=gridline(a[0]), x1=gridline(b[0]), y0=gridline(a[1]), y1=gridline(b[1]);
            require(x0<x1 && y0<y1,"surface bounds");
            auto rise=(b[2]-a[2])/(x1-x0), thickness=s.value("thickness_m",0.1);
            require(thickness>=0,"thickness_m");
            auto manual=overrides.value(key,J::object());
            auto penalty=cost(manual,"cost_ms",cost(s,"cost_ms",0));
            bool allowed=s.value("walkable",true) && !manual.value("forbidden",false)
                && std::atan2(std::abs(rise),pitch)*180/std::numbers::pi<=slope;
            for (auto x=x0;x<x1;++x) for (auto y=y0;y<y1;++y) {
                auto& column=grid[{x,y}];
                if (++count>250000 || column.size()>=64)
                    throw Error("RESOURCE_EXHAUSTED","Navigation raster limit exceeded");
                Id id=key+"@"+std::to_string(x)+","+std::to_string(y);
                auto z=a[2]+(x-x0+0.5)*rise;
                for (auto& other:column) require(std::abs(other.z-z)>1e-6,"overlapping floors");
                column.push_back({id,key,cell,z,rise,thickness,penalty,allowed});
            }
        }
    }
    for (const auto& [id,v] : overrides.items()) require(surfaces.contains(id),"override surface");

    // Erode against the entire padded height field. Keep edges shared by two
    // walkable cells, including edges with a legal change in floor height.
    auto pad=static_cast<int>(std::ceil(radius/pitch-0.5));
    for (const auto& [xy,column] : grid) for (auto& s : column) {
        auto [x,y]=xy;
        bool valid=s.allowed && free_headroom(s,column,height);
        for (int dx=-pad;valid && dx<=pad;++dx) for (int dy=-pad;valid && dy<=pad;++dy) {
            auto nearby=grid.find({x+dx,y+dy});
            if (nearby!=grid.end()) for (const auto& other:nearby->second) {
                // A rejected border still depends on its neighbor's headroom.
                if (s.cell!=other.cell) neighbors[s.cell][other.cell]=true;
            }
            valid=nearby!=grid.end() && std::ranges::any_of(nearby->second,[&](auto& other) {
                return other.allowed && std::abs(other.z-(s.z+s.rise*dx))<=step+1e-6
                    && free_headroom(other,nearby->second,height);
            });
        }
        if (!valid) {
            rejected[s.surface]=rejected.value(s.surface,0)+1;
            continue;
        }
        nodes[s.id]={{"cell_id",s.cell},{"surface_id",s.surface},
            {"position_m",Point{(x+0.5)*pitch,(y+0.5)*pitch,s.z}},{"edges",J::array()}};
    }
    auto edge=[&](const Id& a,const Id& b,Cost ms,const J& link) {
        auto& from=nodes.at(a);
        auto& to=nodes.at(b);
        Id u=from.at("cell_id"), v=to.at("cell_id");
        if (u!=v) {
            neighbors[u][v]=true;
            neighbors[v][u]=true;
            portals.push_back({a,b});
        }
        from["edges"].push_back({{"to",b},{"cost",ms},{"link",link}});
    };
    for (const auto& [xy,column] : grid) for (auto& s : column) if (nodes.contains(s.id)) {
        for (auto [dx,dy]:offsets) {
            auto next=grid.find({xy.first+dx,xy.second+dy});
            if (next==grid.end()) continue;
            for (auto& t:next->second) {
                if (!nodes.contains(t.id) || std::abs(s.top(int(dx))-t.top(-int(dx)))>step+1e-6) continue;
                auto ms=std::llround(1000*std::hypot(pitch,t.z-s.z)/speed);
                edge(s.id,t.id,std::max<Cost>(1,ms)+t.penalty,nullptr);
            }
        }
    }
    // Optional authored seams assert reciprocal, aligned access. One-way
    // crossings are expressed separately as explicit links.
    for (const auto& [id,c] : cells.items()) {
        auto expected=c.value("portals",J::array());
        require(expected.is_array(),"portals");
        for (const auto& seam:expected) {
            Id other=seam.at("to");
            const auto& boundary=seam.at("boundary_digest");
            require(id!=other && cells.contains(other) && boundary.is_string() && boundary!="","portal");
            auto back=cells.at(other).value("portals",J::array());
            require(std::ranges::any_of(back,[&](const J& v) {
                return v.at("to")==id && v.at("boundary_digest")==boundary;
            }),"portal boundary mismatch");
            require(std::ranges::any_of(portals,[&](const J& pair) {
                return nodes.at(pair.at(0).get<Id>()).at("cell_id")==id &&
                       nodes.at(pair.at(1).get<Id>()).at("cell_id")==other;
            }),"portal clearance");
        }
    }
    J nav={{"profile",profile},{"profile_digest",sha256(profile.dump())},
           {"projection_m",settings.value("projection_m",pitch)},{"resolution_m",pitch}};
    require(nav.at("projection_m").get<double>()>=0,"projection_m");
    const double limit=nav.at("projection_m");
    const IDs kinds{"jump","ladder","ferry","door","bridge","lift"};
    IDs links;
    auto explicit_links=settings.value("links",J::array());
    require(explicit_links.is_array(),"links");
    for (const auto& link : explicit_links) {
        Id id=link.at("id");
        require(!id.empty() && !surfaces.contains(id) && links.insert(id).second &&
            kinds.contains(link.at("kind").get<Id>()) && cost(link,"capacity",0)>0 &&
            link.at("condition").is_string() && link.at("bidirectional").is_boolean(),"link");
        auto a=project(nodes,limit,link.at("from")), b=project(nodes,limit,link.at("to"));
        project(nodes,limit,link.at("failure"));
        auto ms=cost(link,"cost_ms",1000);
        edge(a,b,ms,link);
        if (link.at("bidirectional")) edge(b,a,ms,link);
    }
    nav["nodes"]=std::move(nodes);
    J tiles=J::object(), raw=J::object();
    auto build=settings;
    build.erase("cells");
    for (const auto& [id,c] : cells.items()) raw[id]=sha256(c.dump());
    for (const auto& [id,c] : cells.items()) {
        J adjacent=J::object();
        for (const auto& [other,ignored] : neighbors.at(id).items()) adjacent[other]=raw.at(other);
        tiles[id]=sha256(J::array({"walk.v1",raw.at(id),profile,build,adjacent}).dump());
    }
    nav["tile_digests"]=tiles;
    nav["manifest_digest"]=sha256(tiles.dump());
    nav["world_revision"]=p.value("world_revision","");
    nav["portals"]=std::move(portals);
    nav["unwalkable"]=std::move(rejected);
    return nav;
}

J compact_corners(const J& path) {
    J corners=J::array();
    for (size_t i=0;i<path.size();++i) {
        auto pos=point(path[i].at("position_m"));
        if (i>0 && i+1<path.size() && !path[i].contains("link") && !path[i+1].contains("link")) {
            auto a=point(path[i-1].at("position_m")), b=point(path[i+1].at("position_m"));
            if (std::abs(distance(a,pos)+distance(pos,b)-distance(a,b))<1e-8) continue;
        }
        corners.push_back(pos);
    }
    return corners;
}
} // namespace

J build_tiles(J& state,const J& p) {
    try {
        const auto& settings=p.at("build_settings");
        auto ids=strings(p.at("cell_ids"));
        require(!ids.empty() && settings.at("cells").is_array(),"cell_ids");
        const auto& ref=p.at("profile_ref");
        require((ref.is_string() && ref!="") || ref.is_object(),"profile_ref");
        J profile={{"radius",0.35},{"height",1.8},{"max_slope",40},{"step_height",0.3}};
        if (ref.is_object()) profile.update(ref);
        if (p.contains("profile")) profile.update(p.at("profile"));
        profile["profile_ref"]=ref;
        J cells=J::object();
        for (const auto& cell : settings.at("cells")) {
            Id key=cell.at("cell_id");
            require(ids.erase(key)==1,"cell_ids");
            cells[key]=cell;
        }
        require(ids.empty(),"missing collision cell");
        auto nav=compile(p,settings,cells,profile);
        auto old=state.contains("nav")?state.at("nav").at("tile_digests"):J::object();
        J rebuilt=J::array(),removed=J::array();
        for (const auto& [id,d] : nav.at("tile_digests").items())
            if (!old.contains(id) || old.at(id)!=d) rebuilt.push_back(id);
        for (const auto& [id,d] : old.items())
            if (!cells.contains(id)) removed.push_back(id);
        nav["blocked_ids"]=strings(p.value("blocked_ids",J::array()));
        nav["block_revision"]=cost(p,"block_revision",0);
        J result={{"profile_digest",nav.at("profile_digest")},{"tile_digests",nav.at("tile_digests")},
            {"manifest_digest",nav.at("manifest_digest")},{"rebuilt_cells",rebuilt},{"removed_cells",removed},
            {"unwalkable",nav.at("unwalkable")},{"polygons",nav.at("nodes").size()},
            {"validated_portals",nav.at("portals").size()},{"compiler","walk.v1"}};
        state["nav"]=std::move(nav);
        return result;
    } catch (const J::exception&) {
        throw Error("INVALID_ARGUMENT","Malformed collision or navigation settings");
    }
}

J find_path(const J& state,const J& p) {
    if (!state.contains("nav")) throw Error("NOT_FOUND","No navigation manifest");
    try {
        const auto& nav=state.at("nav");
        const auto& nodes=nav.at("nodes");
        const auto& tiles=nav.at("tile_digests");
        if (p.at("profile_digest")!=nav.at("profile_digest"))
            throw Error("REVISION_CONFLICT","Navigation profile changed");
        auto blocks=strings(nav.at("blocked_ids"));
        auto extra=strings(p.value("blocked_ids",J::array()));
        blocks.insert(extra.begin(),extra.end());
        auto conditions=strings(p.value("conditions",J::array()));
        IDs ready;
        for (const auto& [id,d] : tiles.items()) ready.insert(id);
        if (p.contains("ready_cells")) ready=strings(p.at("ready_cells"));
        auto block_revision=cost(p,"block_revision",nav.at("block_revision"));
        if (block_revision<nav.at("block_revision").get<Cost>())
            throw Error("REVISION_CONFLICT","Outdated navigation blocker layer");
        require(p.at("tick").is_number_integer() && p.at("tick")>=0,"tick");
        J ticket={{"goal_generation",cost(p,"goal_generation",0)},{"goal",p.at("goal")},
            {"manifest_digest",nav.at("manifest_digest")},{"world_revision",nav.at("world_revision")},
            {"block_revision",block_revision},
            {"block_digest",sha256(J::array({blocks,conditions}).dump())}};
        J rejected=J::array();
        if (p.contains("previous_ticket")) {
            const auto& previous=p.at("previous_ticket");
            for (const auto& [id,value] : ticket.items())
                if (!previous.contains(id) || previous.at(id)!=value) rejected.push_back(id);
        }
        J result={{"status","pending"},{"ticket",ticket},{"rejected_previous",rejected},
            {"tick",p.at("tick")},{"corridor",J::array()},{"corners",J::array()},
            {"cost",0},{"tile_digests",tiles},{"missing_cells",J::array()},
            {"expanded",0},{"regions",0},{"ownership","world"}};
        const auto& start=p.at("start");
        const auto& goal=p.at("goal");
        Id first=start.at("cell_id"), last=goal.at("cell_id");
        IDs missing;
        if (!tiles.contains(first) || !ready.contains(first)) missing.insert(first);
        if (!tiles.contains(last)) missing.insert(last);
        if (!missing.empty()) {
            result["missing_cells"]=missing;
            return result;
        }
        auto src=project(nodes,nav.at("projection_m"),start);
        auto dst=project(nodes,nav.at("projection_m"),goal);
        auto cell=[&](const Id& id) { return nodes.at(id).at("cell_id").get<Id>(); };
        auto open=[&](const Id& id) { return !blocks.contains(nodes.at(id).at("surface_id").get<Id>()); };
        auto allowed=[&](const J& e) {
            const auto& link=e.at("link");
            if (link.is_null()) return true;
            Id condition=link.at("condition");
            return !blocks.contains(link.at("id").get<Id>()) && (condition.empty() || conditions.contains(condition));
        };

        // Reverse portal reachability eliminates regions with no route to the goal.
        // Fine search uses a zero lower bound since explicit links may be free.
        std::map<Id,IDs> incoming;
        for (const auto& pair : nav.at("portals")) incoming[cell(pair.at(1))].insert(cell(pair.at(0)));
        IDs region{last};
        std::queue<Id> frontier;
        frontier.push(last);
        while (!frontier.empty()) {
            auto id=frontier.front();
            frontier.pop();
            for (const auto& next : incoming[id]) if (region.insert(next).second) frontier.push(next);
        }
        result["regions"]=region.size();
        auto budget=cost(p,"expansion_budget",250000);
        using Entry=std::pair<Cost,Id>;
        std::priority_queue<Entry,std::vector<Entry>,std::greater<>> queue;
        std::map<Id,Cost> dist;
        std::map<Id,std::pair<Id,J>> prev;
        if (region.contains(first) && open(src) && open(dst)) {
            queue.emplace(0,src);
            dist[src]=0;
        }
        Id end;
        auto goalPos=point(nodes.at(dst).at("position_m"));
        auto best=std::make_tuple(1e30,Cost(0),Id{});
        Cost expanded=0;
        while (!queue.empty() && expanded<budget) {
            auto [g,id]=queue.top();
            queue.pop();
            if (dist.at(id)!=g) continue;
            ++expanded;
            if (id==dst) {end=id; break;}
            for (const auto& e : nodes.at(id).at("edges")) {
                Id next=e.at("to"), other=cell(next);
                if (!region.contains(other) || !open(next) || !allowed(e)) continue;
                if (!ready.contains(other)) {
                    missing.insert(other);
                    auto candidate=std::make_tuple(distance(point(nodes.at(id).at("position_m")),goalPos),g,id);
                    if (candidate<best) { best=candidate; end=id; }
                    continue;
                }
                auto total=g+e.at("cost").get<Cost>();
                if (dist.contains(next) && dist.at(next)<=total) continue;
                dist[next]=total;
                prev[next]={id,e.at("link")};
                queue.emplace(total,next);
            }
        }
        result["expanded"]=expanded;
        // A complete corridor does not depend on unexplored side streets.
        if (end!=dst) result["missing_cells"]=missing;
        if (end!=dst && !queue.empty()) {
            result["reason"]="expansion_budget";
            return result;
        }
        if (end.empty()) {
            result["status"]="unreachable";
            return result;
        }
        J path=J::array();
        for (Id id=end;;) {
            const auto& n=nodes.at(id);
            J step={{"id",id},{"cell_id",n.at("cell_id")},{"surface_id",n.at("surface_id")},
                    {"position_m",n.at("position_m")}};
            if (id==src) {path.push_back(step); break;}
            const auto& [parent,link]=prev.at(id);
            if (!link.is_null()) step["link"]=link;
            path.push_back(std::move(step));
            id=parent;
        }
        std::reverse(path.begin(),path.end());
        result["cost"]=dist.at(end);
        result["corners"]=compact_corners(path);
        result["corridor"]=std::move(path);
        result["status"]=end==dst?"complete":"partial";
        return result;
    } catch (const J::exception&) {
        throw Error("INVALID_ARGUMENT","Malformed navigation query");
    }
}

J world_path(const Path& root,const J& request,const J& state) {
#ifdef B3D_HAS_WORLD
    auto p=request.at("parameters");
    auto instance=request.at("targets").at(0).get<Id>();
    auto revision=p.at("world_revision").get<Id>();
    if (!state.contains("nav")) throw Error("NOT_FOUND","No navigation manifest");
    if (revision.empty() || state.at("nav").at("world_revision")!=revision ||
        load(root,instance).at("world_id")!=p.at("world_id"))
        throw Error("REVISION_CONFLICT","Navigation manifest requires the same world revision");
    p.erase("ready_cells");
    auto planned=find_path(state,p);
    IDs cells;
    for (const auto& n : planned.at("corridor")) cells.insert(n.at("cell_id").get<Id>());
    if (cells.empty()) return planned;
    J source={{"source_id",p.value("stream_source_id","nav")},{"cells",cells},{"layers",{"navigation"}}};
    J params={{"sources",J::array({source})},{"tick",p.value("stream_tick",p.at("tick"))},
              {"revision",revision},{"budget",p.value("stream_budget",J::object())}};
    J response=world::stream(root,{{"targets",{instance}},{"parameters",params}});
    if (response.at("revision")!=revision) throw Error("REVISION_CONFLICT","Navigation stream changed");
    J ready=J::array();
    for (const auto& [id,layers] : response.at("ready").items())
        if (strings(layers).contains("navigation")) ready.push_back(id);
    p["ready_cells"]=ready;
    auto result=find_path(state,p);
    result["stream"]={{"sources",params.at("sources")},{"ready_cells",ready},
        {"committed",response.at("committed")},{"revision",revision}};
    return result;
#else
    (void)root;
    (void)request;
    (void)state;
    throw Error("CAPABILITY_UNAVAILABLE","Navigation streaming requires the world module");
#endif
}
} // namespace b3d::npc
