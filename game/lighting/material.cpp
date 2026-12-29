#include "material.hpp"
#include "optics.hpp"
#include "src/platform.hpp"
#include <algorithm>
#include <cmath>
#include <map>
#include <set>
#include <vector>

namespace b3d::lighting {
namespace {
constexpr size_t limit=256;
constexpr auto compiler="m11-cpu-graph-v1";
using V=std::array<double,3>;
enum class Type { scalar, color, uv, data, normal, surface };
enum class Op { constant, uv, transform, texture, add, multiply, mix, normal, surface };
const std::map<std::string,Type> slots{
    {"base_color",Type::color},{"emission",Type::color},{"normal",Type::normal},
    {"roughness",Type::scalar},{"metallic",Type::scalar},{"opacity",Type::scalar},
    {"ior",Type::scalar}
};
[[noreturn]] void reject(const std::string& msg,const std::string& id="",const std::string& link="") {
    throw Error("MATERIAL_INVALID",msg,{{"stage","material"},{"node",id},{"link",link}});
}
void check(bool valid,const std::string& msg,const std::string& id="",const std::string& link="") {
    if(!valid) reject(msg,id,link);
}
bool finite3(const V& a){return std::ranges::all_of(a,[](double x){return std::isfinite(x);});}
V value(const J& j,Type type,const std::string& id) {
    V out{};
    if(type==Type::scalar){
        check(j.is_number(),"expected scalar",id);
        out.fill(j.get<double>());
    } else {
        check(j.is_array() && j.size()==(type==Type::uv?2:3),"wrong vector size",id);
        for(size_t i=0;i<j.size();++i) {
            check(j[i].is_number(),"expected numeric component",id);
            out[i]=j[i].get<double>();
        }
    }
    check(finite3(out),"non-finite value",id);
    return out;
}
Type type_name(const std::string& name,const std::string& id) {
    if(name=="scalar") return Type::scalar;
    if(name=="color") return Type::color;
    if(name=="uv") return Type::uv;
    if(name=="data") return Type::data;
    reject("expected scalar, color, uv or data",id);
}
double decode(double x){return x<=.04045?x/12.92:std::pow((x+.055)/1.055,2.4);}
struct Level { int width,height; std::vector<V> values; };
struct Step {
    std::string id;
    Op op=Op::constant;
    Type type=Type::scalar;
    V x{}, y{};
    int a=-1,b=-1,t=-1;
    std::vector<Level> levels;
    bool repeat=true;
};
void texture(Step& step,const J& node,bool mask,double cutoff) {
    const auto& id=step.id;
    const std::string space=node.value("color_space","");
    check(step.type==Type::color ? space=="srgb" || space=="linear_srgb"
          : (step.type==Type::scalar || step.type==Type::data) && space=="data",
          "explicit texture color_space required for type",id);
    auto sampler=node.value("sampler","repeat");
    check(sampler=="clamp"||sampler=="repeat","unknown sampler",id);
    step.repeat=sampler=="repeat";
    const auto& pixels=node.at("pixels");
    check(pixels.is_array() && !pixels.empty() && pixels.size()<=4096 &&
          pixels[0].is_array() && !pixels[0].empty() && pixels[0].size()<=4096 &&
          pixels.size()*pixels[0].size()<=1048576,"texture dimensions invalid",id);
    Level base{int(pixels[0].size()),int(pixels.size()),{}};
    size_t above=0;
    for(const auto& row:pixels) {
        check(row.is_array() && row.size()==size_t(base.width),"unequal row lengths",id);
        for(const auto& pix:row){
            V v=value(pix,step.type,id);
            if(space=="srgb") for(auto& channel:v) channel=decode(channel);
            check(finite3(v),"non-finite decoded color",id);
            if(mask) {
                check(v[0]>=0 && v[0]<=1,"invalid alpha",id);
                above+=v[0]>=cutoff;
            }
            base.values.push_back(v);
        }
    }
    const double fraction=double(above)/double(base.values.size());
    step.levels.push_back(std::move(base));
    while(step.levels.back().width>1 || step.levels.back().height>1) {
        const auto& prev=step.levels.back();
        Level next{(prev.width+1)/2,(prev.height+1)/2,{}};
        for(int y=0;y<prev.height;y+=2) for(int x=0;x<prev.width;x+=2){
            V avg{};
            int n=0;
            for(int j=y;j<std::min(y+2,prev.height);++j) for(int i=x;i<std::min(x+2,prev.width);++i) {
                ++n;
                for(int c=0;c<3;++c) avg[c]+=prev.values[j*prev.width+i][c];
            }
            for(auto& channel:avg) channel/=n;
            check(finite3(avg),"mip overflow",id);
            next.values.push_back(avg);
        }
        // 最粗層受整數 texel 限制，保留最接近原始覆蓋率的 N 個樣本。
        if(mask && cutoff>0) {
            std::vector<size_t> order;
            for(size_t i=0;i<next.values.size();++i) order.push_back(i);
            std::stable_sort(order.begin(),order.end(),[&](size_t a,size_t b){
                return next.values[a][0]>next.values[b][0];
            });
            const auto target=size_t(std::round(fraction*double(order.size())));
            for(size_t i=0;i<order.size();++i) {
                auto& v=next.values[order[i]];
                v.fill(i<target?std::max(cutoff,v[0]):std::min(std::nextafter(cutoff,0.),v[0]));
            }
        }
        step.levels.push_back(std::move(next));
    }
}
J normalize(const J& def){
    check(def.is_object(),"material must be an object");
    if(def.contains("nodes")) return def;
    J graph=def, output={{"op","surface"},{"id","out"}};
    J list=J::array();
    for(const auto& [k,t]:slots) {
        if(t==Type::normal) continue;
        double fallback=k=="roughness"?.5:k=="opacity"?1:k=="ior"?1.5:0;
        J v=t==Type::color?J(k=="base_color"?V{.8,.8,.8}:V{}):J(fallback);
        list.push_back({{"id",k},{"op","parameter"},{"type",t==Type::color?"color":"scalar"},
                        {"value",def.value(k,v)}});
        output[k]=k;
        graph.erase(k);
    }
    list.push_back(output);
    graph["nodes"]=std::move(list);
    return graph;
}
J schedule_graph(const J& nodes) {
    check(nodes.is_array() && nodes.size()<=limit,"expected at most 256 nodes");
    std::map<std::string,int> index;
    int surfaces=0;
    for(int i=0;i<int(nodes.size());++i){
        const auto& n=nodes[i];
        auto id=n.value("id","");
        check(!id.empty() && index.emplace(id,i).second,"missing or duplicate node id",id);
        surfaces+=n.at("op")=="surface";
    }
    check(surfaces==1,"expected exactly one surface");
    J order=J::array();
    std::set<std::string> active,done;
    auto visit=[&](auto&& self,const std::string& id,const std::string& edge)->void {
        if(done.contains(id)) return;
        check(index.contains(id),"missing input",id,edge);
        check(active.insert(id).second,"cycle",id,edge);
        int i=index.at(id);
        const auto& n=nodes[i];
        auto link=[&](const std::string& key){
            check(n.contains(key) && n[key].is_string(),"expected node link",id,key);
            self(self,n[key].get<std::string>(),id+"."+key);
        };
        const auto op=n.at("op").get<std::string>();
        if(op=="surface") {
            for(const auto& [key,val]:n.items()) {
                if(key=="id"||key=="op"||key=="source") continue;
                check(slots.contains(key),"unknown surface slot",id,key);
                link(key);
            }
        } else if(op=="mix"||op=="add"||op=="multiply"){
            link("a");link("b");if(op=="mix") link("factor");
        } else if(op=="texture"||op=="uv_transform") link("uv");
        else if(op=="tangent_normal") link("data");
        else if(op!="uv" && op!="constant" && op!="parameter"){
            bool view=n.value("view_dependent",false);
            throw Error("MATERIAL_UNSUPPORTED","unsupported material node",
                {{"node",id},{"op",op},{"view_dependent",view},{"fixed_tick_required",true},
                 {"bake_channels",view?J::array():J::array({"base_color","emission","roughness","metallic","opacity","normal"})},
                 {"requires_explicit_copy_bake",true}});
        }
        active.erase(id);
        done.insert(id);
        order.push_back(i);
    };
    for(const auto& [id,i]:index) visit(visit,id,"");
    return order;
}
}

struct MaterialProgram {
    std::vector<Step> steps;
    std::map<std::string,int> outputs;
    std::string coverage;
    double cutoff=.5;
};
namespace {
Material link_graph(const J& g,const J& overrides,const J& order) {
    auto p=std::make_shared<MaterialProgram>();
    p->coverage=g.value("coverage","opaque");
    p->cutoff=g.value("cutoff",.5);
    check(p->coverage=="opaque"||p->coverage=="mask"||p->coverage=="blend","unknown coverage");
    check(p->cutoff>=0 && p->cutoff<=1,"invalid cutoff");
    check(overrides.is_object(),"expected parameter object");
    const auto& nodes=g.at("nodes");
    std::string mask_id;
    for(const auto& n:nodes)
        if(p->coverage=="mask" && n.at("op")=="surface") mask_id=n.value("opacity","");
    std::map<std::string,int> reg;
    std::set<std::string> params;
    for(int i:order){
        const auto& n=nodes.at(i);
        auto id=n.at("id").get<std::string>();
        const auto op=n.at("op").get<std::string>();
        Step s;
        s.id=id;
        auto ref=[&](const std::string& port){
            const auto name=n.at(port).get<std::string>();
            check(reg.contains(name),"invalid cached order",id,port);
            return reg.at(name);
        };
        auto input=[&](const std::string& port,Type type){
            int r=ref(port);
            check(p->steps[r].type==type,"input type mismatch",id,port+" <- "+p->steps[r].id);
            return r;
        };
        if(op=="constant"||op=="parameter") {
            s.type=type_name(n.at("type"),id);
            s.x=value(n.at("value"),s.type,id);
            if(op=="parameter") {
                params.insert(id);
                if(overrides.contains(id)) s.x=value(overrides.at(id),s.type,id);
            }
        } else if(op=="uv"){
            check(n.value("set","UV0")=="UV0","only UV0 available",id);
            s.op=Op::uv;s.type=Type::uv;
        } else if(op=="uv_transform"){
            s.op=Op::transform;s.type=Type::uv;s.a=input("uv",Type::uv);
            s.x=value(n.value("scale",J::array({1,1})),Type::uv,id);
            s.y=value(n.value("offset",J::array({0,0})),Type::uv,id);
        } else if(op=="texture"){
            s.op=Op::texture;s.type=type_name(n.at("type"),id);s.a=input("uv",Type::uv);
            texture(s,n,id==mask_id,p->cutoff);
        } else if(op=="tangent_normal"){
            s.op=Op::normal;s.type=Type::normal;s.a=input("data",Type::data);
            auto direction=n.value("y","+Y");
            check(direction=="+Y"||direction=="-Y","invalid tangent normal Y",id);
            s.x[1]=direction=="+Y"?1:-1;
        } else if(op=="surface"){
            s.op=Op::surface;s.type=Type::surface;
            for(const auto& [port,type]:slots)
                if(n.contains(port)) p->outputs[port]=input(port,type);
        } else {
            s.a=ref("a");s.b=ref("b");
            Type a=p->steps[s.a].type,b=p->steps[s.b].type;
            s.op=op=="mix"?Op::mix:op=="multiply"?Op::multiply:Op::add;
            check(a==b || (s.op==Op::multiply && (a==Type::scalar||b==Type::scalar)),
                  "arithmetic type mismatch",id,"a,b");
            s.type=a==Type::scalar?b:a;
            check(s.type!=Type::normal && s.type!=Type::surface,"invalid arithmetic operand",id,"a,b");
            if(s.op==Op::mix) s.t=input("factor",Type::scalar);
        }
        reg[id]=int(p->steps.size());
        p->steps.push_back(std::move(s));
    }
    for(const auto& [k,v]:overrides.items()) check(params.contains(k),"unknown parameter",k);
    Material result{p};
    for(int y=0;y<4;++y) for(int x=0;x<4;++x) result.sample((x+.5)/4,(y+.5)/4);
    return result;
}
}
Surface Material::sample(double u,double v,unsigned mip) const {
    if(!program) return {};
    std::array<V,limit> r;
    int i=0;
    for(const auto& s:program->steps) {
        auto& x=r[i++];
        switch(s.op){
        case Op::constant: x=s.x; break;
        case Op::uv:x={u,v,0};break;
        case Op::transform:
            x={r[s.a][0]*s.x[0]+s.y[0],r[s.a][1]*s.x[1]+s.y[1],0};
            break;
        case Op::texture:{
            const auto& l=s.levels[std::min(size_t(mip),s.levels.size()-1)];
            auto coord=[&](double t,int size){
                double f=s.repeat?t-std::floor(t):std::clamp(t,0.,1.);
                return std::min(int(f*size),size-1);
            };
            x=l.values[coord(r[s.a][1],l.height)*l.width+coord(r[s.a][0],l.width)];
            break;
        }
        case Op::normal:{
            for(int c=0;c<3;++c) x[c]=2*r[s.a][c]-1;
            x[1]*=s.x[1];
            double len=std::hypot(x[0],x[1],x[2]);
            if(!(len>0 && std::isfinite(len))) reject("invalid tangent normal",s.id);
            for(auto& channel:x) channel/=len;
            break;
        }
        case Op::surface:continue;
        default:
            for(int c=0;c<3;++c){
                auto a=r[s.a][c],b=r[s.b][c];
                x[c]=s.op==Op::add?a+b:s.op==Op::multiply?a*b:std::lerp(a,b,r[s.t][0]);
            }
        }
        if(!finite3(x)) reject("non-finite result",s.id);
    }
    Surface out;
    out.cutoff=program->cutoff;
    out.blend=program->coverage=="blend";
    for(const auto& [k,index]:program->outputs){
        const auto& x=r[index];
        bool valid=true;
        if(k=="base_color"){
            out.base_color=x;
            for(double c:x) valid&=c>=0 && c<=1;
        } else if(k=="emission"){
            out.emission=x;
            for(double c:x) valid&=c>=0;
        } else if(k=="normal") out.normal=x;
        else if(k=="ior"){out.ior=x[0];valid=x[0]>0;}
        else {
            valid=x[0]>=0 && x[0]<=1;
            if(k=="roughness") out.roughness=x[0];
            if(k=="metallic") out.metallic=x[0];
            if(k=="opacity") out.opacity=x[0];
        }
        if(!valid) reject("surface value out of range",program->steps[index].id,k);
    }
    out.covered=program->coverage!="mask" || out.opacity>=out.cutoff;
    if(!out.blend) out.opacity=out.covered?1.:0.;
    return out;
}

Material make_material(const J& definition,const J& overrides) try {
    auto graph=normalize(definition);
    return link_graph(graph,overrides,schedule_graph(graph.at("nodes")));
} catch(const J::exception& e) { reject(e.what()); }

namespace {
Path folder(const Path& root){return root/"lighting"/"materials";}
J read_candidate(const Path& root,const std::string& digest){
    check(digest.size()==64 && digest.find_first_not_of("0123456789abcdef")==std::string::npos,
          "invalid candidate digest");
    auto bytes=read_file(folder(root)/("candidate-"+digest+".json"));
    check(sha256(bytes)==digest,"candidate digest mismatch");
    J candidate=J::parse(bytes);
    check(candidate.at("compiler")==compiler &&
          candidate.at("model").get<std::string>()==optics_version,"stale material");
    return candidate;
}
}
Material load_material(const Path& root,const std::string& candidate,const std::string& id) try {
    auto saved=read_candidate(root,candidate);
    check(saved.at("entries").contains(id),"material absent from candidate",id);
    const auto& e=saved.at("entries").at(id);
    return link_graph(e.at("graph"),e.at("overrides"),e.at("order"));
} catch(const J::exception& e) { reject(e.what()); }
J compile_materials(const Path& root,const J& parameters) try {
    const auto& ids=parameters.at("material_ids");
    const auto& profiles=parameters.at("profiles");
    const auto& definitions=parameters.at("materials");
    auto overrides=parameters.value("overrides",J::object());
    check(ids.is_array() && !ids.empty() && profiles.is_array() && !profiles.empty() &&
          definitions.is_object() && overrides.is_object(),"expected material_ids, profiles and materials");
    std::set<std::string> unique;
    for(const auto& v:profiles)
        check(v.is_string() && !v.get_ref<const std::string&>().empty() && unique.emplace(v.get<std::string>()).second,
              "invalid or duplicate profile");
    J saved={{"compiler",compiler},{"model",optics_version},{"profiles",profiles},{"entries",J::object()}};
    J result=J::array();
    std::vector<std::pair<Path,std::string>> pending;
    for(const auto& entry:ids){
        auto id=entry.get<std::string>();
        check(!id.empty() && definitions.contains(id) && !saved.at("entries").contains(id),
              "missing or duplicate material",id);
        try {
            auto graph=normalize(definitions.at(id));
            auto delta=overrides.value(id,J::object());
            auto graph_digest=sha256(graph.dump());
            J source={{"material",graph.value("source",J(id))},{"nodes",J::object()}};
            J variants=J::array(),order;
            bool hit=true;
            for(const auto& profile:profiles){
                J pipeline={{"compiler",compiler},{"graph",graph_digest},{"backend","cpu"},
                    {"profile",profile},{"vertex_format","position-normal-uv0"},
                    {"color_space","linear_srgb_d65"},{"model",optics_version}};
                auto key=sha256(pipeline.dump());
                auto path=folder(root)/("pipeline-"+key+".json");
                bool cached=file_exists(path);
                if(cached){
                    auto data=J::parse(read_file(path));
                    auto cached_order=data.at("order");
                    check(data.at("key")==key && data.at("checksum")==sha256(key+cached_order.dump()) &&
                          cached_order.is_array() && cached_order.size()==graph.at("nodes").size() &&
                          cached_order.size()<=limit,"invalid cached graph",id);
                    order=std::move(cached_order);
                } else {
                    if(order.is_null()) order=schedule_graph(graph.at("nodes"));
                    J record={{"key",key},{"order",order},{"checksum",sha256(key+order.dump())}};
                    pending.emplace_back(path,record.dump());
                    hit=false;
                }
                variants.push_back({{"profile",profile},{"pipeline_key",key},{"cache_hit",cached},
                                    {"backend","cpu"},{"entry","Material::sample"}});
            }
            auto material=link_graph(graph,delta,order);
            for(const auto& n:graph.at("nodes")){
                auto descriptor=n;
                if(n.at("op")=="texture"){
                    descriptor["texture_digest"]=sha256(descriptor.at("pixels").dump());
                    descriptor.erase("pixels");
                }
                source["nodes"][n.at("id").get<std::string>()]=std::move(descriptor);
            }
            auto center=material.sample(.5,.5);
            J preview={{"base_color",center.base_color},{"emission",center.emission},
                {"roughness",center.roughness},{"metallic",center.metallic},{"normal",center.normal},
                {"opacity",center.opacity},{"covered",center.covered},{"ior",center.ior}};
            result.push_back({{"id",id},{"graph_digest",graph_digest},{"instance_digest",sha256(delta.dump())},
                 {"source_map",source},{"variants",variants},{"cache_hit",hit},{"preview",preview}});
            saved["entries"][id]={{"graph",std::move(graph)},{"order",order},{"overrides",std::move(delta)}};
        } catch(Error& e) {
            e.details["material_id"]=id;
            throw;
        } catch(const J::exception& e) { reject(e.what(),id); }
    }
    for(const auto& [id,val]:overrides.items())
        check(saved.at("entries").contains(id),"override without material",id);
    const auto bytes=saved.dump(),digest=sha256(bytes);
    for(const auto& [path,content]:pending) atomic_write(path,content);
    atomic_write(folder(root)/("candidate-"+digest+".json"),bytes);
    return {{"candidate",digest},{"materials",result}};
} catch(const J::exception& e) { reject(e.what()); }
}
