#include "environment.hpp"
#include "module.hpp"
#include "generate.hpp"
#include "stream.hpp"
#include "src/platform.hpp"
#include <algorithm>
#include <charconv>
#include <chrono>
#include <cmath>
#include <deque>
#include <map>
#include <numbers>
#include <set>
#include <tuple>
#include <vector>

namespace b3d::world {
namespace {
constexpr double tau = 2 * std::numbers::pi;
using Index = std::int64_t;

void check(bool ok, const std::string& name) {
    if (!ok) throw Error("INVALID_ARGUMENT", "Invalid environment parameter", {{"field", name}});
}
Tick natural(const J& n, const char* name, Tick maximum) {
    check(n.is_number_integer() && n >= 0 && n.get<Tick>() <= maximum, name);
    return n.get<Tick>();
}
Index parse_index(std::string_view s) {
    Index n{};
    auto result = std::from_chars(s.data(), s.data() + s.size(), n);
    check(result.ec == std::errc{} && result.ptr == s.data() + s.size(), "coordinate");
    return n;
}
struct Climate {
    double latitude, start_day, start_seconds, phase;
    Tick scale, hz;
    bool dry;
    int demand;
    double water;
    Climate(const J& p, Tick seed) {
        using namespace std::chrono;
        check(p.is_object(), "environment");
        const std::set<std::string> keys{"latitude","start_date","start_hour","time_scale","tick_hz","weather",
                                         "basin_cells","water_m3","traffic_demand"};
        for (auto& [k,v] : p.items()) check(keys.contains(k), k);
        const auto date = p.value("start_date","2026-06-21");
        check(date.size()==10 && date[4]=='-' && date[7]=='-', "start_date");
        const int y = static_cast<int>(parse_index(date.substr(0,4)));
        auto m = static_cast<unsigned>(parse_index(date.substr(5,2)));
        auto d = static_cast<unsigned>(parse_index(date.substr(8,2)));
        year_month_day start{year(y),month(m),day(d)};
        check(y>0 && m<=12 && d<=31 && start.ok(), "start_date");
        start_day = static_cast<double>((sys_days(start)-sys_days(year(y)/January/1)).count());
        start_seconds = 3600.*static_cast<double>(natural(
            p.contains("start_hour") ? p.at("start_hour") : J(0),"start_hour",23));
        latitude = p.value("latitude",24.0);
        check(std::abs(latitude)<=90,"latitude");
        latitude *= tau/360;
        scale = natural(p.contains("time_scale") ? p.at("time_scale") : J(60),"time_scale",86400);
        hz = natural(p.contains("tick_hz") ? p.at("tick_hz") : J(60),"tick_hz",10000);
        check(scale && hz, "time_scale/tick_hz");
        const auto mode = p.value("weather","seasonal");
        check(mode=="seasonal" || mode=="dry","weather");
        dry = mode=="dry";
        water = p.value("water_m3",8000.0);
        check(water>=0 && water<=1.e9,"water_m3");
        demand = static_cast<int>(natural(p.contains("traffic_demand")?p.at("traffic_demand"):J(6),
                                         "traffic_demand",30));
        phase = tau * static_cast<double>(seed%65521)/65521;
    }
    double seconds(Tick t) const { return static_cast<double>(t*scale)/static_cast<double>(hz); }
    Tick minute(Tick t) const { return t*scale/(60*hz); }
    Tick first_tick(Tick minute_id) const { return (minute_id*60*hz+scale-1)/scale; }
};

// 以同一空間函數計算鄰域，格索引先縮到整個波長內，避免遠處失去小數精度。
struct Sky {
    double hour, east, north, up, season, phase;
    Sky(const Climate& c, double seconds) {
        seconds+=c.start_seconds;
        hour = std::fmod(seconds,86400.)/3600.;
        double a = tau*(hour/24-.5);
        season = std::sin(tau*(c.start_day+seconds/86400.-80.)/365.2425);
        double declination = tau*23.44/360*season;
        east = -std::cos(declination)*std::sin(a);
        north = std::cos(c.latitude)*std::sin(declination)
              - std::sin(c.latitude)*std::cos(declination)*std::cos(a);
        up = std::sin(c.latitude)*std::sin(declination)
           + std::cos(c.latitude)*std::cos(declination)*std::cos(a);
        phase = c.phase + tau*seconds/43200.;
    }
};
struct Conditions {
    double cloud, rain, temperature, wind;
    Conditions(const Climate& c, const Sky& sky, Index x, Index y, double u, double v) {
        auto zone = tau*((static_cast<double>(x%32)+u)/32. + (static_cast<double>(y%64)+v)/64.);
        wind = sky.phase + zone;
        cloud = c.dry ? 0. : std::clamp(.49+.45*std::sin(wind)+.05*std::cos(zone),0.,1.);
        rain = 20.*std::max(0.,cloud-.68);
        temperature = 22.-12.*std::abs(std::sin(c.latitude)) + 10.*sky.season*std::sin(c.latitude)
                    + 7.*sky.up - 3.*cloud + 2.*std::cos(zone);
    }
    J json(const Sky& sky) const {
        return {{"model","seasonal.v1"},{"hour",sky.hour},{"temperature_c",temperature},
            {"sun_direction",{sky.east,sky.north,sky.up}},
            {"illuminance_lux",105000.*std::max(0.,sky.up)*(1.-.8*cloud)},
            {"visibility_m",25000./(1.+rain)},{"cloud_cover",cloud},{"rain_mm_h",rain},
            {"wind_m_s",{4.*std::cos(wind),4.*std::sin(wind),0.}}};
    }
};

struct Vehicle {
    std::string id;
    Tick arrival_minute{};
    NLOHMANN_DEFINE_TYPE_INTRUSIVE(Vehicle,id,arrival_minute)
};
struct Region {
    double volume{}, flow_x{}, flow_y{};
    int population{};
    bool closed{};
    std::deque<Vehicle> lane;
    std::set<std::string> felled;
    NLOHMANN_DEFINE_TYPE_INTRUSIVE(Region,volume,flow_x,flow_y,population,closed,lane,felled)
};
struct Ledger {
    double initial_m3{}, rain_m3{}, evaporation_m3{}, exchange_m3{}, peak_error_m3{};
    Tick departures{}, exits{}, transfers{}, initial_population{}, births{}, deaths{},
         migrations_in{}, migrations_out{}, harvests{};
    NLOHMANN_DEFINE_TYPE_INTRUSIVE(Ledger,initial_m3,rain_m3,evaporation_m3,exchange_m3,peak_error_m3,
        departures,exits,transfers,initial_population,births,deaths,migrations_in,migrations_out,harvests)
};
struct Cell {
    std::string id;
    Index x{}, y{};
    bool sea{}, road{}, river{};
    int capacity{};
    double bed{}, area{};
    std::set<std::string> trees;
    int east{-1},north{-1};
    J terrain;
};
struct Basin {
    std::vector<Cell> cells;
    std::map<std::string,int> lookup;
    std::vector<Region> state;
    Ledger ledger;
    Basin(const Path& root,const J& map,const J& config,const Climate& climate,
          const std::set<std::string>& requested) {
        std::set<std::string> ids;
        if(config.contains("basin_cells")) {
            const auto& list=config.at("basin_cells");
            check(list.is_array()&&!list.empty(),"basin_cells");
            for(auto& key:list) check(ids.insert(key.get<std::string>()).second,"basin_cells");
        } else for(auto& [key,v]:map.at("cells").items()) ids.insert(key);
        if(ids.size()>4096) throw Error("RESOURCE_EXHAUSTED","Select a basin of at most 4096 cells");
        for(auto& key:ids) {
            if(!map.at("cells").contains(key))
                throw Error("WAIT_TIMEOUT","Missing environment boundary",{{"missing_cells",{key}}});
            auto raw=read_cell(root,map,key);
            const auto& sim=raw.at("simulation");
            auto split=key.find(',');
            Cell cell;
            cell.id=key;
            cell.x=parse_index(key.substr(0,split));
            cell.y=parse_index(key.substr(split+1));
            cell.river=sim.at("river").get<bool>();
            cell.road=sim.at("road").get<bool>();
            cell.sea=sim.at("land_use")=="ocean";
            for(auto& e:raw.at("entities"))
                if(e.at("kind")=="tree") cell.trees.insert(e.at("entity_id").get<std::string>());
            const double width=map.at("source").at("cell_size").get<double>();
            const double midline=raw.at("terrain").value("river_x_m",width/2.);
            cell.bed=terrain_height(raw,midline,width/2.);
            cell.area=(cell.river?std::min(20.,width):width)*width;
            cell.capacity=cell.sea?0:std::max(2,60+static_cast<int>(cell.trees.size())*2
                -(sim.at("land_use")=="city"?36:0)-static_cast<int>(std::min(20.,std::abs(cell.bed))));
            if(requested.contains(key)) cell.terrain=std::move(raw);
            lookup[key]=static_cast<int>(cells.size());
            Region r;
            r.volume=cell.sea?0.:climate.water;
            r.population=cell.capacity/2;
            ledger.initial_m3+=r.volume;
            ledger.initial_population+=r.population;
            state.push_back(std::move(r));
            cells.push_back(std::move(cell));
        }
        auto find=[&](Index x,Index y) {
            auto it=lookup.find(std::to_string(x)+","+std::to_string(y));
            return it==lookup.end()?-1:it->second;
        };
        for(auto& cell:cells) {
            if(cell.x<INT64_MAX) cell.east=find(cell.x+1,cell.y);
            if(cell.y<INT64_MAX) cell.north=find(cell.x,cell.y+1);
        }
    }
    void event(const J& e) {
        auto id=e.at("cell_id").get<std::string>();
        check(lookup.contains(id),"events.cell_id");
        auto i=lookup.at(id);
        auto& r=state[i];
        if(e.at("action")=="harvest") {
            auto tree=e.at("entity_id").get<std::string>();
            check(cells[i].trees.contains(tree),"events.entity_id");
            if(!r.felled.insert(tree).second)
                throw Error("REVISION_CONFLICT","Tree already harvested",{{"entity_id",tree}});
            ++ledger.harvests;
        } else {
            check(cells[i].road && (e.at("action")=="close"||e.at("action")=="open"),"events.action");
            r.closed=e.at("action")=="close";
        }
    }
    double volume() const {
        double total=0;
        for(auto& r:state) total+=r.volume;
        return total;
    }
    double error() const {
        return volume()-(ledger.initial_m3+ledger.rain_m3-ledger.evaporation_m3+ledger.exchange_m3);
    }
    // 每條共享邊只讀上一步的水頭，分離可用量與待入帳量，避免同一步串流至第三格。
    void advance(Tick minute,const Climate& c) {
        Sky sky(c,static_cast<double>(minute)*60.);
        std::vector<double> available, incoming(cells.size());
        std::vector<int> migration(cells.size());
        for(auto& r:state) {
            available.push_back(r.volume);
            r.flow_x=r.flow_y=0;
        }
        for(size_t i=0;i<cells.size();++i) {
            const auto& a=cells[i];
            auto edge=[&](int j,bool horizontal) {
                if(j<0 || a.sea || cells[j].sea) return;
                const auto& b=cells[j];
                double diff=(a.bed+state[i].volume/a.area)-(b.bed+state[j].volume/b.area);
                auto from=diff>0?i:static_cast<size_t>(j);
                auto to=diff>0?static_cast<size_t>(j):i;
                double moved=std::min(available[from],std::abs(diff)*20.);
                available[from]-=moved;
                incoming[to]+=moved;
                double velocity=std::copysign(moved/60./20.,diff);
                for(auto k:{from,to}) (horizontal?state[k].flow_x:state[k].flow_y)+=velocity;
                if(minute%60==0 && state[i].population>state[j].population+5) {
                    --migration[i]; ++migration[j];
                    ++ledger.migrations_in; ++ledger.migrations_out;
                }
            };
            edge(a.east,true);
            edge(a.north,false);
        }
        for(size_t i=0;i<cells.size();++i) {
            auto& r=state[i];
            const auto& a=cells[i];
            if(!a.sea) {
                Conditions met(c,sky,a.x,a.y,.5,.5);
                double rain=met.rain*a.area/60000.;
                r.volume=available[i]+incoming[i]+rain;
                double evaporation=std::min(r.volume,std::max(0.,met.temperature)*a.area/12000000.);
                r.volume-=evaporation;
                ledger.rain_m3+=rain;
                ledger.evaporation_m3+=evaporation;
                if(minute%60==0) {
                    r.population+=migration[i];
                    int carrying=a.capacity+static_cast<int>(std::min(12.,r.volume/1000.)+met.rain)
                                 -2*static_cast<int>(r.felled.size());
                    if(r.population>0 && r.population<carrying && minute%180==0) {
                        ++r.population; ++ledger.births;
                    } else if(r.population>std::max(0,carrying) || (r.population>0 && minute%420==0)) {
                        --r.population; ++ledger.deaths;
                    }
                }
            }
            if(!a.road || r.closed) continue;
            if((minute*c.demand)/60!=((minute-1)*c.demand)/60 && r.lane.size()<8) {
                r.lane.push_back({a.id+"/car/"+std::to_string(minute),minute+2});
                ++ledger.departures;
            }
            if(r.lane.empty() || r.lane.front().arrival_minute>minute || minute%3==0) continue;
            // 每個路口每分鐘最多放行一輛。新車抵達時間至少晚兩步。
            int j=a.east;
            if(j>=0 && cells[j].road) {
                if(state[j].closed || state[j].lane.size()>=8) continue;
                state[j].lane.push_back({r.lane.front().id,minute+2});
                ++ledger.transfers;
            } else ++ledger.exits;
            r.lane.pop_front();
        }
        ledger.peak_error_m3=std::max(ledger.peak_error_m3,std::abs(error()));
    }
    J totals() const {
        Tick count=0, population=0;
        for(auto& r:state) { count+=r.lane.size(); population+=r.population; }
        J out=ledger;
        out["stored_m3"]=volume();
        out["water_error_m3"]=error();
        out["vehicles"]=count;
        out["population"]=population;
        out["traffic_error"]=static_cast<Index>(ledger.departures)-static_cast<Index>(count+ledger.exits);
        out["ecology_error"]=static_cast<Index>(ledger.initial_population+ledger.births+ledger.migrations_in)
                          -static_cast<Index>(population+ledger.deaths+ledger.migrations_out);
        return out;
    }
};
J point(const Basin& basin, const J& position, Tick tick,const Climate& climate,
        const std::set<std::string>& fields,const std::set<std::string>& near,double width) {
    const auto id=cell_key(position);
    J out={{"position",position},{"cell_id",id},{"status","ok"}};
    if(!basin.lookup.contains(id)) {
        out["status"]="incomplete";
        out["missing_cells"]={id};
        return out;
    }
    auto i=basin.lookup.at(id);
    auto& cell=basin.cells[i];
    auto& r=basin.state[i];
    auto& local=position.at("local");
    const auto x=local.at(0).get<double>(), y=local.at(1).get<double>();
    auto z=static_cast<double>(parse_index(position.at("cell").at(2).get<std::string>()))*width+
           local.at(2).get<double>();
    const double ground=terrain_height(cell.terrain,x,y);
    double seconds=climate.seconds(tick);
    if(fields.contains("terrain")) out["terrain"]={{"height_m",ground}};
    if(fields.contains("water")) {
        double level=cell.sea?.7*std::sin(tau*(seconds+climate.start_seconds)/44712.):cell.bed+r.volume/cell.area;
        bool wet=(cell.sea||r.volume>0) && level>=ground;
        out["water"]={{"kind",cell.sea?"sea":cell.river?"river":"lake"},
            {"height_m",level},{"depth_m",wet?level-ground:0.},{"submerged",wet && z<level && z>=ground},
            {"shoreline",std::abs(level-ground)<.25 && (cell.sea||r.volume>0)},
            {"velocity_m_s",{r.flow_x,r.flow_y,0.}},{"storage_m3",r.volume}};
    }
    if(fields.contains("climate") || fields.contains("environment") || fields.contains("weather")) {
        Sky sky(climate,seconds);
        auto value=Conditions(climate,sky,cell.x,cell.y,x/width,y/width).json(sky);
        if(fields.contains("climate")) out["climate"]=value;
        if(fields.contains("environment")) out["environment"]=value;
        if(fields.contains("weather")) out["weather"]=value;
    }
    const bool detailed=near.contains(id);
    if(fields.contains("traffic")) {
        J traffic={{"road",cell.road},{"closed",r.closed},{"count",r.lane.size()},
            {"signal",climate.minute(tick)%3?"green":"red"},{"mode",detailed?"near":"far"}};
        if(detailed) {
            J list=J::array();
            for(auto& v:r.lane) {
                auto progress=std::clamp(1.-(static_cast<double>(v.arrival_minute)-seconds/60.)/2.,0.,1.);
                J next=nullptr;
                if(&v==&r.lane.front() && cell.east>=0 && basin.cells[cell.east].road &&
                   !r.closed && !basin.state[cell.east].closed && basin.state[cell.east].lane.size()<8)
                    next=basin.cells[cell.east].id;
                list.push_back({{"entity_id",v.id},{"progress",progress},{"reservation",next},
                                {"arrival_tick",climate.first_tick(v.arrival_minute)}});
            }
            traffic["vehicles"]=std::move(list);
        } else traffic["queue"]=r.lane;
        out["traffic"]=std::move(traffic);
    }
    if(fields.contains("ecology")) {
        std::set<std::string> trees=cell.trees;
        for(auto& tree:r.felled) trees.erase(tree);
        auto expanded=detailed?std::min(8,r.population):0;
        J animals=J::array();
        for(int n=0;n<expanded;++n) animals.push_back(id+"/wildlife/"+std::to_string(n));
        out["ecology"]={{"population",r.population},{"aggregate",r.population-expanded},
            {"individuals",animals},{"trees",trees},{"harvested",r.felled}};
    }
    return out;
}
}

J weather(const J& position,Tick tick,const J& environment,Tick seed) {
    check(tick<=100000000000ULL,"tick");
    Climate c(environment,seed);
    Sky sky(c,c.seconds(tick));
    const auto& grid=position.at("cell");
    const auto& local=position.at("local");
    return Conditions(c,sky,parse_index(grid.at(0).get<std::string>()),
        parse_index(grid.at(1).get<std::string>()),local.at(0).get<double>()/256.,
        local.at(1).get<double>()/256.).json(sky);
}

J sample(const Path& root,const J& request) {
    const auto& p=request.at("parameters");
    auto id=request.at("targets").at(0).get<std::string>();
    auto runtime=load(root,id);
    auto world=runtime.at("world_id").get<std::string>();
    const auto tick=natural(p.at("tick"),"tick",100000000000ULL);
    const auto dir=root/"world"/"environment"/sha256(id);
    FileLock lock(dir/"write.lock");
    const auto path=dir/"checkpoint.json";
    const bool existing=file_exists(path);
    J previous=existing?J::parse(read_file(path)):J::object();
    if(existing && previous.at("version")!="environment.v1")
        throw Error("REVISION_CONFLICT","Unsupported environment version");
    const auto config=p.value("environment",previous.value("environment",J::object()));
    const auto pinned=residency(root,request).value("revision","");
    const auto revision=p.value("revision",previous.value("revision",pinned));
    if(!pinned.empty() && revision!=pinned)
        throw Error("REVISION_CONFLICT","Environment and stream must use the same revision");
    if(existing && (previous.at("environment")!=config || previous.at("revision")!=revision))
        throw Error("REVISION_CONFLICT","Environment and world revision are pinned per instance");
    const auto map=manifest(root,world,revision);
    const auto width=map.at("source").at("cell_size").get<double>();
    const Climate c(config,map.at("source").at("seed").get<Tick>());
    const auto& points=p.at("positions");
    check(points.is_array() && !points.empty() && points.size()<=4096,"positions");
    std::vector<J> positions;
    std::set<std::string> requested;
    for(auto& pos:points) {
        positions.push_back(normalize(pos,width));
        requested.insert(cell_key(positions.back()));
    }
    const std::set<std::string> all{"terrain","climate","water","traffic","ecology"};
    auto fields=p.value("fields",all);
    check(!fields.empty(),"fields");
    for(auto& field:fields) check(all.contains(field)||field=="environment"||field=="weather","fields");
    auto near=p.value("near_cells",requested);
    auto cursor=previous.value("tick",Tick{});
    auto events=previous.value("events",J::object());
    auto additions=p.value("events",J::array());
    check(additions.is_array() && additions.size()<=4096,"events");
    for(auto& e:additions) {
        auto key=e.at("event_id").get<std::string>();
        check(!key.empty(),"event_id");
        auto at=natural(e.at("tick"),"events.tick",tick);
        if(events.contains(key)) {
            if(events.at(key)!=e) throw Error("IDEMPOTENCY_CONFLICT","Event changed",{{"event_id",key}});
            continue;
        }
        if(existing && at<=cursor) throw Error("REVISION_CONFLICT","Event precedes checkpoint");
        events[key]=e;
    }
    const bool resume=existing && tick>=cursor;
    Basin basin(root,map,config,c,requested);
    if(resume) {
        basin.state=previous.at("state").get<std::vector<Region>>();
        basin.ledger=previous.at("ledger").get<Ledger>();
        if(basin.state.size()!=basin.cells.size()) throw Error("EXECUTION_FAILED","Lost basin state");
    }
    std::vector<std::pair<Tick,std::string>> ordered;
    for(auto& [key,e]:events.items()) {
        auto at=e.at("tick").get<Tick>();
        if(at<=tick && (!resume||at>cursor)) ordered.emplace_back(at,key);
    }
    std::sort(ordered.begin(),ordered.end());
    auto next=ordered.begin();
    auto deliver=[&](Tick up_to) {
        while(next!=ordered.end() && next->first<=up_to) {
            basin.event(events.at(next->second));
            ++next;
        }
    };
    Tick minute=resume?c.minute(cursor):0;
    if((c.minute(tick)-minute)>50000000/std::max<size_t>(1,basin.cells.size()))
        throw Error("RESOURCE_EXHAUSTED","Advance environment in shorter intervals");
    while(minute<c.minute(tick)) {
        ++minute;
        deliver(c.first_tick(minute));
        basin.advance(minute,c);
    }
    deliver(tick);
    J samples=J::array();
    for(auto& pos:positions) samples.push_back(point(basin,pos,tick,c,fields,near,width));
    if(!existing || tick>cursor) {
        J state={{"version","environment.v1"},{"environment",config},{"revision",map.at("revision")},
                 {"tick",tick},{"events",events},{"ledger",basin.ledger},{"state",basin.state}};
        atomic_write(path,state.dump());
    }
    return {{"instance_id",id},{"world_id",world},{"tick",tick},{"revision",map.at("revision")},
        {"model","environment.v1"},{"precision","binary64"},{"samples",samples},{"ledger",basin.totals()},
        {"event_cursor",resume?events.size():ordered.size()},{"minute",minute}};
}
}
