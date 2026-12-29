#include "module.hpp"
#include "src/platform.hpp"
#include <set>

namespace b3d::assets {
namespace {
void require(bool ok, const char* message) {
    if (!ok) throw Error("INTEGRITY_ERROR", message);
}
void check_digest(const std::string& id) {
    if (id.size()!=64 || id.find_first_not_of("0123456789abcdef")!=std::string::npos)
        throw Error("INVALID_ARGUMENT","expected lowercase SHA-256");
}
J checked(const Path& directory, const std::string& id, size_t& budget) {
    check_digest(id);
    if (!file_exists(directory/id))
        throw Error("MISSING_DEPENDENCY","missing asset block",{{"chain",J::array({id})}});
    const auto bytes=read_file(directory/id,budget);
    budget-=bytes.size();
    require(sha256(bytes)==id,"asset digest mismatch");
    return J::parse(bytes);
}
void verify_scene(const J& scene) {
    const auto& meshes=scene.at("meshes");
    for (auto& mesh : meshes) {
        const auto& indices=mesh.at("indices");
        const auto& positions=mesh.at("positions");
        require(indices.is_array() && positions.is_array() && indices.size()%3==0,"malformed triangles");
        for (auto& p:positions)
            require(p.is_array() && p.size()==3 && p[0].is_number() && p[1].is_number() && p[2].is_number(),
                    "malformed vertex");
        for (auto& i:indices) require(i.is_number_unsigned() && i.get<size_t>()<positions.size(),"invalid vertex index");
    }
    const auto& nodes=scene.at("nodes");
    std::set<std::string> visited;
    for (auto& [id,node]:nodes.items()) {
        require(node.at("matrix").is_array() && node.at("matrix").size()==16,"bad transform");
        for (auto& x: node.at("matrix")) require(x.is_number(),"invalid transform element");
        if (!node.at("mesh").is_null()) require(meshes.contains(node.at("mesh").get<std::string>()),"missing mesh");
        for (auto& mat:node.at("materials"))
            if (!mat.is_null()) require(scene.at("materials").contains(mat.get<std::string>()),"missing material");
        std::set<std::string> chain;
        for (auto p=id; !visited.contains(p);) {
            require(chain.insert(p).second,"hierarchy cycle");
            const auto& parent=nodes.at(p).at("parent");
            if (parent.is_null()) break;
            p=parent.get<std::string>();
        }
        visited.insert(chain.begin(),chain.end());
    }
    for (const auto& m:scene.at("materials"))
        if (m.contains("texture") && !m.at("texture").is_null())
            require(scene.at("textures").contains(m.at("texture").get<std::string>()),"missing texture");
}
}

J load(const Path& root, const std::string& id) {
    const auto dir=root/"assets";
    size_t budget=256u*1024*1024;
    try {
        const auto manifest=checked(dir/"manifests",id,budget);
        if (manifest.at("format")!="b3d.assets/1" || manifest.at("platform")!="windows-x64"
            || manifest.at("requires")!=J::array({"static.triangles/1"}))
            throw Error("CAPABILITY_UNAVAILABLE","unsupported asset capability or package format");
        J out={{"manifest_digest",id},{"world_id",manifest.at("world_id")},{"sources",manifest.at("sources")}};
        const auto& blocks=manifest.at("blocks");
        for (auto kind: {"meshes","materials","textures","nodes","proxies"}) {
            out[kind]=J::object();
            const auto& refs=blocks.at(kind);
            require(refs.is_object(),"invalid block table");
            for (auto& [key,hash]:refs.items()) {
                auto block=checked(dir/"blocks",hash.get<std::string>(),budget);
                require(block.at("kind")==kind && block.at("value").is_object(),"mismatched block kind");
                out[kind][key]=std::move(block.at("value"));
            }
        }
        verify_scene(out);
        return out;
    } catch (const J::exception&) {
        throw Error("INTEGRITY_ERROR","invalid asset manifest or block",{{"manifest_digest",id}});
    }
}

std::string latest(const Path& root,const std::string& world) {
    auto id=read_file(root/"assets"/"worlds"/sha256(world),64);
    check_digest(id);
    return id;
}

bool compatible(const J& previous, const J& next) {
    for (const auto key: {"world_id","meshes","proxies"})
        if (previous.at(key)!=next.at(key)) return false;
    if (previous.at("nodes").size()!=next.at("nodes").size()) return false;
    for (const auto& [id,node]:previous.at("nodes").items()) {
        if (!next.at("nodes").contains(id)) return false;
        auto a=node,b=next.at("nodes").at(id);
        for (const auto key: {"materials","visible","light"}) { a.erase(key); b.erase(key); }
        if (a!=b) return false;
    }
    return true;
}

bool handles(std::string_view op) { return op=="game.asset.verify"; }
J operation(const Path& root,const J& request) {
    J items=J::array();
    size_t failed=0;
    for (const auto& target:request.at("targets")) {
        try {
            const auto id=request.at("parameters").at("manifest_digest").get<std::string>();
            auto scene=load(root,id);
            if (target!=scene.at("world_id")) throw Error("REVISION_CONFLICT","manifest belongs to another world");
            items.push_back({{"target",target},{"manifest_digest",id},{"nodes",scene["nodes"].size()},
                             {"meshes",scene["meshes"].size()},{"verified",true}});
        } catch (const Error& e) {
            ++failed;
            items.push_back({{"target",target},{"error",{{"code",e.code},{"message",e.what()},{"details",e.details}}}});
        }
    }
    if (failed) throw Error(failed==items.size()?items[0]["error"]["code"].get<std::string>():"PARTIAL",
                            "asset verification failed",{{"items",items}});
    return {{"items",items}};
}
}
