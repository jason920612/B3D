#include "module.hpp"
#include "generate.hpp"
#include "environment.hpp"
#include "stream.hpp"
#include "src/platform.hpp"
#include <atomic>
#include <charconv>
#include <set>
#include <thread>

namespace b3d::world {
namespace {
using std::string;
using std::to_string;
using Keys=std::set<string>;
using Index=std::int64_t;
void require(bool ok,const string& message) {
    if(!ok) throw Error("INVALID_ARGUMENT",message);
}
bool digest_id(const string& id) {
    return id.size()==64 && id.find_first_not_of("0123456789abcdef")==string::npos;
}
// 只有以分支雜湊分流的工作空間共享不可變分區。
Path store(const Path& root) {
    const auto leaf=root.filename().wstring();
    if(leaf.size()==64 && leaf.find_first_not_of(L"0123456789abcdef")==std::wstring::npos)
        return root.parent_path()/"world-shared";
    return root/"world-shared";
}
Path head_path(const Path& root,const string& id) {
    return root/"world"/"heads"/sha256(id);
}
string head(const Path& root,const string& id) {
    auto file=head_path(root,id);
    return file_exists(file)?read_file(file):"";
}
J fetch(const Path& dir,const string& digest) {
    require(digest_id(digest),"Invalid content digest");
    const auto file=dir/digest;
    if(!file_exists(file)) throw Error("NOT_FOUND","Missing world content",{{"digest",digest}});
    string bytes=read_file(file);
    if(sha256(bytes)!=digest) throw Error("INTEGRITY_ERROR","World content digest mismatch",{{"digest",digest}});
    return J::parse(bytes);
}
string put(const Path& dir,const J& value) {
    string bytes=value.dump(),digest=sha256(bytes);
    auto path=dir/digest;
    if(!file_exists(path) || sha256(read_file(path))!=digest) atomic_write(path,bytes);
    return digest;
}
std::pair<Index,Index> parse_key(const string& id) {
    auto comma=id.find(',');
    require(comma!=string::npos,"Expected x,y cell key");
    auto number=[](const string& s) {
        Index v{};
        auto [end,ec]=std::from_chars(s.data(),s.data()+s.size(),v);
        require(ec==std::errc{} && end==s.data()+s.size() && to_string(v)==s &&
                v>-0x100000000000LL && v<0x100000000000LL,"Invalid grid index or terrain precision");
        return v;
    };
    return {number(id.substr(0,comma)),number(id.substr(comma+1))};
}
string key(Index x,Index y) {return to_string(x)+","+to_string(y);}
Keys keys(const J& p) {
    Keys ids;
    if(p.contains("region")) {
        const auto& r=p.at("region");
        require(r.is_array() && r.size()==4 && !p.contains("cells"),"Expected [xmin,ymin,xmax,ymax] or cells");
        for(auto& v:r) require(v.is_number_integer(),"Integer grid bounds required");
        auto [x,y]=parse_key(r[0].dump()+","+r[1].dump());
        auto [u,v]=parse_key(r[2].dump()+","+r[3].dump());
        require(u>=x && v>=y && u-x<65536 && v-y<65536 && (u-x+1)*(v-y+1)<=65536,"Region too large or inverted");
        for(auto i=x;i<=u;++i) for(auto j=y;j<=v;++j) ids.insert(key(i,j));
    } else if(p.contains("cells")) {
        const auto& list=p.at("cells");
        require(list.is_array() && !list.empty() && list.size()<=65536,"Expected nonempty cell list");
        for(const auto& item:list) {
            string id=item.get<string>();
            parse_key(id);
            require(ids.insert(id).second,"Duplicate grid key");
        }
    }
    return ids;
}
J three_way(const J& base,const J& ours,const J& theirs,const string& path,J& conflicts) {
    if(ours==theirs || theirs==base) return ours;
    if(ours==base) return theirs;
    if(base.is_object() && ours.is_object() && theirs.is_object()) {
        Keys fields;
        for(auto object:{&base,&ours,&theirs}) for(auto& [name,_]:object->items()) fields.insert(name);
        J out=J::object();
        for(auto& name:fields) {
            auto merged=three_way(base.value(name,J(nullptr)),ours.value(name,J(nullptr)),
                                  theirs.value(name,J(nullptr)),path+"/"+name,conflicts);
            if(!merged.is_null()) out[name]=merged;
        }
        return out;
    }
    conflicts.push_back({{"reason","field_conflict"},{"path",path},{"base",base},{"ours",ours},{"theirs",theirs}});
    return ours;
}
bool ancestor(const Path& root,const string& id,const string& rev,const string& target) {
    Keys seen,pending{rev};
    while(!pending.empty()) {
        auto current=*pending.begin();
        pending.erase(current);
        if(current==target) return true;
        if(current.empty() || !seen.insert(current).second) continue;
        auto m=manifest(root,id,current);
        for(auto& parent:m.at("parents")) pending.insert(parent.get<string>());
    }
    return false;
}
void apply(J& s,const J& p) {
    require(p.value("graph_ref","island.relight")=="island.relight","Unknown graph_ref");
    if(p.contains("legacy")) {
        auto& legacy=p.at("legacy");
        s["space"]=legacy.at("space");
        s["cell_size"]=legacy.at("space").at("tile_size");
        s["seed"]=legacy.at("seed");
        s["timeline"]=legacy.at("timeline");
        s["nodes"]=legacy.at("nodes");
        s["population"]=legacy.at("parameters").at("population").at("value");
        s["overrides"]=J::object();
        for(auto item:legacy.at("overrides")) {
            string target=item.at("target");
            require(!s["overrides"].contains(target),"Duplicate override");
            for(auto name:{"base","value"}) if(item.at(name).is_object()) item[name]=item.at(name).at("asset").get<string>();
            item["actor"]="legacy";
            item["fixed"]=true;
            s["overrides"][target]=item;
        }
    }
    if(p.contains("parameters")) {
        static const Keys allowed={"population","seed","road_width","camera","graph","cell_size","climate"};
        for(auto& [field,value]:p.at("parameters").items()) {
            require(allowed.contains(field) && !value.is_null(),"Unknown or null generation parameter "+field);
            if(field=="graph") s[field].merge_patch(value);
            else s[field]=value;
        }
    }
    if(p.contains("asset_lock")) s["asset_lock"].update(p.at("asset_lock"));
    if(p.contains("overrides")) for(auto& [id,edit]:p.at("overrides").items()) {
        if(edit.is_null()) s["overrides"].erase(id);
        else {
            require(edit.is_object() && !edit.value("actor","").empty(),"Override requires actor");
            string stable=id;
            if(id=="@new") {
                require(edit.contains("add"),"@new requires add");
                stable="manual/"+uuid();
            }
            s["overrides"][stable]=edit;
        }
    }
}
struct Generated {
    J cell;
    string digest;
    string input;
    bool hit=false;
    std::exception_ptr error;
};
J stage(const Path& root,const J& request,const string& id) {
    const auto& p=request.at("parameters");
    string current=head(root,id),base=p.value("fork_revision",current);
    if(request.contains("base_revision") && request.at("base_revision").get<string>()!=current)
        throw Error("REVISION_CONFLICT","World head changed",{{"revision",current}});
    if(p.contains("fork_revision")) require(current.empty() && !base.empty(),"Fork requires a new branch");
    J previous=base.empty()?J::object():manifest(root,id,base);
    J source=previous.value("source",default_source());
    source["world_id"]=id;
    source["origin"]=J::array({0,0,0});
    source["step"]={{"numerator",1},{"denominator",60}};
    source["layers"]=J::array({"terrain","simulation","collision","visual","navigation"});
    J conflicts=J::array(),parents=J::array(),merge=J::object();
    if(!base.empty()) parents.push_back(base);
    Keys selected=keys(p);
    Keys desired=previous.value("publish_cells",Keys{});
    if(request.at("operation")=="game.world.merge") {
        string branch=p.at("source_branch"),from=p.at("ancestor_revision");
        require(!branch.empty() && branch!=request.value("branch","main"),"Select another branch");
        auto other_root=root.parent_path()/sha256(branch);
        require(store(root)==store(other_root),"Branch merge requires a scoped workspace");
        string other=head(other_root,id);
        require(!base.empty() && !other.empty(),"Both branch heads must exist");
        if(!ancestor(root,id,base,from) || !ancestor(root,id,other,from))
            throw Error("REVISION_CONFLICT","Revision is not a common ancestor");
        auto theirs=manifest(root,id,other),common=manifest(root,id,from);
        source=three_way(common.at("source"),source,theirs.at("source"),"",conflicts);
        for(const auto& k:theirs.at("publish_cells")) desired.insert(k.get<string>());
        parents.push_back(other);
        merge={{"source_branch",branch},{"source_revision",other},{"ancestor_revision",from}};
    } else apply(source,p);
    if(source.contains("space")) {
        desired.clear();
        for(const auto& tile:source.at("space").at("tiles")) {
            auto& xy=tile.at("xy");
            require(desired.insert(key(xy[0].get<Index>(),xy[1].get<Index>())).second,"Duplicate legacy tile");
        }
    } else if(p.contains("publish_cells")) desired=keys({{"cells",p.at("publish_cells")}});
    else desired.insert(selected.begin(),selected.end());
    if(desired.empty()) desired={"0,0","1,0","2,0"};
    require(desired.size()<=65536,"Too many grid cells");
    for(auto& k:selected) require(desired.contains(k),"Cell outside publication boundary");
    for(auto& layer:p.value("layers",J::array()))
        require(std::find(source["layers"].begin(),source["layers"].end(),layer)!=source["layers"].end(),"Unknown layer");
    const auto old=previous.value("cells",J::object());
    const auto inputs=previous.value("inputs",J::object());
    std::vector<string> order;
    J missing=J::array();
    for(auto& k:desired) {
        if(!selected.empty() && !selected.contains(k) && !old.contains(k)) missing.push_back(k);
        else order.push_back(k);
    }
    if(p.value("reverse",false)) std::reverse(order.begin(),order.end());
    auto workers=p.value("workers",1);
    require(workers>=1 && workers<=64,"workers outside 1..64");
    std::vector<Generated> data(order.size());
    std::atomic_size_t next=0;
    auto evaluate=[&] {
        for(size_t i;(i=next.fetch_add(1))<order.size();) {
            auto& out=data[i];
            const auto& k=order[i];
            try {
                out.input=sha256(dependencies(source,k).dump());
                out.hit=old.contains(k) && inputs.value(k,"")==out.input;
                if(out.hit) {
                    out.digest=old.at(k).get<string>();
                    out.cell=read_cell(root,previous,k);
                } else {
                    out.cell=generate(source,k);
                    out.digest=put(store(root)/"cells",out.cell);
                }
            } catch(...) {out.error=std::current_exception();}
        }
    };
    {
        std::vector<std::jthread> pool;
        for(int n=1;n<workers;++n) pool.emplace_back(evaluate);
        evaluate();
    }
    J cells=J::object(),digests=J::object(),changes=J::object(),owners=J::object();
    std::map<string,size_t> lookup;
    for(size_t i=0;i<data.size();++i) {
        auto& out=data[i];
        if(out.error) std::rethrow_exception(out.error);
        auto& k=order[i];
        lookup[k]=i;
        cells[k]=out.digest;
        digests[k]=out.input;
        if(!out.hit) changes[k]=old.contains(k)?"dependency_changed":"new_cell";
        for(auto& conflict:out.cell.at("conflicts")) conflicts.push_back(conflict);
        for(auto& entity:out.cell.at("entities")) {
            auto eid=entity.at("entity_id").get<string>();
            if(owners.contains(eid)) conflicts.push_back({{"reason","duplicate_key"},{"entity_id",eid},{"cells",{owners.at(eid),k}}});
            owners[eid]=k;
        }
    }
    size_t edges=0;
    for(auto& [k,i]:lookup) {
        const auto [x,y]=parse_key(k);
        for(auto& adjacent:{key(x+1,y),key(x,y+1)}) if(lookup.contains(adjacent)) {
            ++edges;
            for(auto& issue:validate_edges(data[i].cell,data[lookup.at(adjacent)].cell)) conflicts.push_back(issue);
        }
    }
    for(auto& [eid,edit]:source.at("overrides").items()) {
        if(edit.value("delete",false) && (edit.contains("field") || edit.contains("owner_cell") || edit.contains("add"))) {
            conflicts.push_back({{"reason","delete_and_edit"},{"entity_id",eid},{"proposal",edit}});
            continue;
        }
        if(owners.contains(eid) || edit.value("delete",false)) continue;
        bool relevant=previous.contains("owners") && previous.at("owners").contains(eid);
        for(auto& k:order) {
            if(relevant || dependencies(source,k).at("overrides").contains(eid)) {relevant=true;break;}
        }
        if(relevant || p.value("overrides",J::object()).contains(eid))
            conflicts.push_back({{"reason","orphan_override"},{"entity_id",eid},{"proposal",edit},
                                 {"choices",{"rebind","pin","withdraw"}}});
    }
    J candidate={{"world_id",id},{"source",source},{"parents",parents},{"cells",cells},{"owners",owners},
                 {"inputs",digests},{"publish_cells",desired},{"missing_cells",missing},
                 {"boundary_edges",edges},{"content_digest",sha256(cells.dump())}};
    if(previous.contains("source") && previous.at("source").at("cell_size")!=source.at("cell_size")) {
        // 按永久來源鍵交接，無法明確對應的鍵留給操作者重綁。
        auto& migration=candidate["migration"];
        migration={{"from",base},{"mapped",J::object()},{"unresolved",J::array()},{"added",J::array()}};
        const auto& prior=previous.at("owners");
        for(auto& [eid,owner]:prior.items()) {
            if(owners.contains(eid))
                migration["mapped"][eid]={{"old_cell",owner},{"new_cell",owners.at(eid)}};
            else migration["unresolved"].push_back(eid);
        }
        for(auto& [eid,owner]:owners.items()) if(!prior.contains(eid)) migration["added"].push_back(eid);
    }
    return {{"world_id",id},{"base_revision",current},{"merge",merge},{"candidate",std::move(candidate)},
            {"conflicts",conflicts},{"write_set",changes},{"cache_hits",order.size()-changes.size()},
            {"workers",workers},{"layers",source.at("layers")}};
}
J summarize(const J& plan) {
    const auto& c=plan.at("candidate");
    return {{"world_id",plan.at("world_id")},{"base_revision",plan.at("base_revision")},{"merge",plan.at("merge")},
            {"conflicts",plan.at("conflicts")},{"cache_hits",plan.at("cache_hits")},{"write_set",plan.at("write_set")},
            {"read_set",c.at("publish_cells")},{"layers",plan.at("layers")},{"content_digest",c.at("content_digest")},
            {"missing_cells",c.at("missing_cells")},{"boundary_edges",c.at("boundary_edges")},
            {"entity_digest",sha256(c.at("owners").dump())},{"entity_count",c.at("owners").size()},
            {"cost",{{"generated_cells",plan.at("write_set").size()},{"workers",plan.at("workers")}}}};
}
J publish(const Path& root,const J& request,const J& plan) {
    const auto& p=request.at("parameters");
    const auto& proposal=plan.at("candidate");
    const auto& merge=plan.at("merge");
    string id=plan.at("world_id");
    if(!plan.at("conflicts").empty())
        throw Error("REVISION_CONFLICT","Resolve world conflicts before publication",{{"conflicts",plan.at("conflicts")}});
    if(!merge.empty()) {
        require(merge.at("source_branch")==p.at("source_branch") && merge.at("ancestor_revision")==p.at("ancestor_revision"),
                "Merge parameters differ from plan");
    }
    for(auto& [k,_]:proposal.at("cells").items()) read_cell(root,proposal,k);
    // 鎖定同一世界的所有分支，避免雙向合併以相反順序取鎖。
    FileLock guard(store(root)/"locks"/sha256(id));
    auto current=head(root,id);
    if(current!=plan.at("base_revision").get<string>() || (request.contains("base_revision") && request.at("base_revision").get<string>()!=current))
        throw Error("PLAN_EXPIRED","World head changed",{{"revision",current}});
    if(!merge.empty()) {
        auto other=root.parent_path()/sha256(merge.at("source_branch").get<string>());
        if(head(other,id)!=merge.at("source_revision").get<string>())
            throw Error("PLAN_EXPIRED","Source branch moved");
        manifest(root,id,merge.at("ancestor_revision").get<string>());
    }
    auto revision=put(store(root)/"versions",proposal);
    atomic_write(head_path(root,id),revision);
    J result=summarize(plan);
    result["revision"]=revision;
    result["cell_count"]=proposal.at("cells").size();
    result["published"]=true;
    return result;
}
J inspect(const Path& root,const string& id,const J& p) {
    auto m=manifest(root,id,p.value("revision",""));
    auto selection=keys(p);
    J result={{"source",m.at("source")},{"revision",m.at("revision")},{"content_digest",m.at("content_digest")},
              {"world_id",id},{"cells",J::array()},{"missing_cells",m.at("missing_cells")},
              {"cell_count",m.at("cells").size()},{"entity_count",m.at("owners").size()},
              {"boundary_edges",m.at("boundary_edges")},{"parents",m.at("parents")}};
    if(m.contains("migration")) result["migration"]=m.at("migration");
    const int limit=p.value("page_size",16);
    require(limit>0 && limit<=256,"page_size must be 1..256");
    const string after=p.value("after","");
    for(auto& [k,digest]:m.at("cells").items()) {
        if(k<=after || (!selection.empty() && !selection.contains(k))) continue;
        if(result.at("cells").size()>=size_t(limit)) {
            result["next"]=result.at("cells").back().at("cell_id");
            break;
        }
        J cell={{"cell_id",k},{"cell_revision",digest}};
        if(!p.value("summary",false)) {
            auto data=read_cell(root,m,k);
            if(p.contains("layers")) {
                for(const auto& layer:p.at("layers")) {
                    string name=layer;
                    if(name=="collision") name="collision_digest";
                    if(name=="visual") name="visual_lods";
                    if(name=="navigation") name="portals";
                    require(data.contains(name),"Unknown inspection layer");
                    cell[name]=data.at(name);
                }
            } else cell=std::move(data);
        }
        result["cells"].push_back(std::move(cell));
    }
    if(p.contains("positions")) {
        double size=m.at("source").at("cell_size");
        auto origin=normalize(p.value("origin",J::array({0,0,0})),size);
        result["positions"]=J::array();
        for(auto& item:p.at("positions")) {
            auto position=normalize(item,size);
            auto k=cell_key(position);
            result["positions"].push_back({{"position",position},{"relative",relative(position,origin,size)},
                                          {"cell_id",k},{"published",m.at("cells").contains(k)}});
        }
    }
    return result;
}
} // namespace

Path cell_path(const Path& root,const std::string& digest) {
    require(digest_id(digest),"Invalid cell digest");
    return store(root)/"cells"/digest;
}
J manifest(const Path& root,const std::string& world_id,const std::string& revision) {
    auto digest=revision.empty()?head(root,world_id):revision;
    if(digest.empty()) throw Error("NOT_FOUND","Build the world first",{{"world_id",world_id}});
    auto m=fetch(store(root)/"versions",digest);
    if(m.at("world_id").get<string>()!=world_id) throw Error("REVISION_CONFLICT","Incompatible world revision");
    m["revision"]=digest;
    return m;
}
J read_cell(const Path& root,const J& m,const std::string& cell_id) {
    auto& cells=m.at("cells");
    if(!cells.contains(cell_id)) throw Error("NOT_FOUND","Unpublished grid cell",{{"cell_id",cell_id}});
    auto digest=cells.at(cell_id).get<string>();
    auto cell=fetch(store(root)/"cells",digest);
    if(cell.at("cell_id").get<string>()!=cell_id) throw Error("INTEGRITY_ERROR","Wrong grid cell");
    cell["cell_revision"]=digest;
    return cell;
}
bool handles(std::string_view op) {
    return op=="game.world.plan" || op=="game.world.build" || op=="game.world.merge" ||
           op=="game.world.inspect" || op=="game.world.stream" || op=="game.world.sample";
}
J operation(const Path& root,const J& request) {
    const auto& p=request.at("parameters");
    const auto& targets=request.at("targets");
    require(targets.is_array() && !targets.empty(),"World or instance targets required");
    string op=request.at("operation");
    const bool merge=op=="game.world.merge";
    if(merge) require(p.at("mode")=="plan" || p.at("mode")=="commit","Invalid merge mode");
    const bool planning=op=="game.world.plan" || (merge && p.at("mode")=="plan");
    const bool building=op=="game.world.build" || (merge && !planning);
    auto plans=root/"world"/"plans";
    J batch={{"targets",targets},{"merge",merge},{"plans",J::array()}};
    if(building) {
        auto recorded=fetch(plans,p.at("plan_id").get<string>());
        require(batch.at("targets")==recorded.at("targets") && recorded.at("merge")==merge,
                "Plan bound to another target set or operation");
        batch=std::move(recorded);
    }
    J items=J::array();
    size_t failures=0;
    for(size_t i=0;i<targets.size();++i) {
        auto id=targets.at(i).get<string>();
        auto single=request;
        single["targets"]=J::array({id});
        try {
            if(planning) {
                auto plan=stage(root,single,id);
                items.push_back(summarize(plan));
                batch["plans"].push_back(std::move(plan));
            } else if(building) items.push_back(publish(root,single,batch.at("plans").at(i)));
            else if(op=="game.world.inspect")
                items.push_back(p.value("residency",false)?residency(root,single):inspect(root,id,p));
            else if(op=="game.world.stream") items.push_back(stream(root,single));
            else if(op=="game.world.sample") items.push_back(sample(root,single));
            else throw Error("INVALID_ARGUMENT","Unknown world operation");
        } catch(const Error& e) {
            if(targets.size()==1) throw;
            ++failures;
            items.push_back({{"target",id},{"error",{{"code",e.code},{"message",e.what()},{"details",e.details}}}});
        }
    }
    if(failures) throw Error("PARTIAL","World operation failed for one or more targets",{{"items",items}});
    J out=items.size()==1?std::move(items.front()):J{{"items",std::move(items)}};
    if(planning) out["plan_id"]=put(plans,batch);
    return out;
}
}
