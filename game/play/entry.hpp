#pragma once
#include "src/platform.hpp"
#include <map>
#include <set>

namespace b3d::play::entry {
namespace fs=std::filesystem;

// Package world names are opaque UTF-8 identifiers, never relative paths.
inline std::string utf8(const Path& value) {
    auto bytes=value.u8string();
    return std::string(reinterpret_cast<const char*>(bytes.data()),bytes.size());
}

inline void check(bool ok,const char* message) {
    if(!ok) throw Error("INTEGRITY_ERROR",message);
}

inline bool valid_hash(const std::string& text) {
    return text.size()==64&&text.find_first_not_of("0123456789abcdef")==std::string::npos;
}

struct Selection {
    J listing;
    J world;
    J scene;
};

inline std::string verified(const Path& root,const std::string& name,const J& file) {
    auto path=root/name;
    check(fs::is_regular_file(fs::symlink_status(path))&&fs::canonical(path)==path,
          "Missing or redirected package file");
    auto data=read_file(path);
    check(file.at("size").is_number_unsigned()&&file.at("size")==data.size()
          &&file.at("sha256")==sha256(data),"Package file size or digest mismatch");
    return data;
}

inline Selection resolve(const std::string& requested,bool list) {
    Selection out;
    out.listing={{"entry_world_id",nullptr},{"worlds",J::object()},{"gameplay_world_id","island"}};
    try {
        const auto exe=fs::canonical(exe_path());
        const auto directory=exe.parent_path();
        const auto path=directory/"manifest.json";
        auto status=fs::symlink_status(path);
        if(!fs::exists(status)) {
            check(!fs::exists(directory/"QUICKSTART.txt")&&!fs::exists(directory/"worlds"),
                  "Player package is missing manifest.json");
            if(!requested.empty()) throw Error("NOT_FOUND","No packaged worlds");
            return out;
        }
        check(fs::is_regular_file(status),"Invalid player manifest");
        auto manifest=J::parse(read_file(path));
#ifdef _WIN32
        constexpr auto platform="windows-x64";
        constexpr auto binary="b3d-player.exe";
#else
        constexpr auto platform="linux-x64";
        constexpr auto binary="b3d-player";
#endif
        check(manifest.at("product")=="player"&&manifest.at("platform")==platform
              &&manifest.at("manifest_version")==1,"Not a compatible player manifest");
        const auto& worlds=manifest.at("worlds");
        auto first=manifest.at("entry_world_id").get<std::string>();
        check(worlds.is_object()&&worlds.contains(first)&&!first.empty(),"Invalid package entry world");
        std::map<std::string,const J*> records;
        const auto& files=manifest.at("files");
        check(files.is_array(),"Missing package file list");
        for(const auto& file:files) {
            auto key=file.at("path").get<std::string>();
            check(records.emplace(key,&file).second,"Duplicate package file");
        }
        check(records.contains(binary)&&exe.filename()==binary,"Wrong package executable");
        verified(directory,binary,*records.at(binary));
        const auto& assets=manifest.at("asset_sources");
        check(assets.is_array(),"Invalid package content list");
        std::set<std::string> declared;
        for(const auto& source:assets)
            check(declared.insert(source.get<std::string>()).second,"Duplicate package content");
        std::size_t authored=0;
        for(const auto& [id,spec]:worlds.items()) {
            check(!id.empty()&&valid_hash(spec.at("world_revision").get<std::string>()),"Invalid world revision");
            if(spec.at("source")=="embedded") {
                check(id=="coast"&&!spec.contains("content_sha256"),"Unknown embedded world");
                continue;
            }
            check(spec.at("source")=="game.asset.compile","Unknown package world source");
            const auto name="worlds/"+sha256(id)+".json";
            check(declared.contains(name)&&records.contains(name),"Missing package content record");
            ++authored;
            if(spec.contains("content_sha256"))
                check(spec.at("content_sha256")==records.at(name)->at("sha256"),"World and package digests differ");
        }
        check(authored==declared.size(),"Unexpected package content record");
        for(const auto& [name,file]:records)
            check(!name.starts_with("worlds/")||declared.contains(name),"Unregistered package world");
        out.listing["worlds"]=worlds;
        out.listing["entry_world_id"]=first;
        if(list) return out;
        auto selected=requested.empty()?first:requested;
        if(!worlds.contains(selected))
            throw Error("NOT_FOUND","Unknown package world",{{"world_id",selected}});
        const auto& spec=worlds.at(selected);
        out.world=spec;
        out.world["world_id"]=selected;
        if(spec.at("source")=="embedded") return out;
        const auto name="worlds/"+sha256(selected)+".json";
        auto bytes=verified(directory,name,*records.at(name));
        auto data=J::parse(bytes);
        // Older M20 packages only carry the path and the file digest. New
        // assets bind both world identity and compiler revision into the bytes.
        if(data.contains("_b3d_world")||spec.contains("content_sha256")) {
            check(data.at("_b3d_world")==J{{"world_id",selected},{"world_revision",spec.at("world_revision")}}
                  &&spec.contains("content_sha256"),"World identity or revision mismatch");
        }
        out.world["content_sha256"]=records.at(name)->at("sha256");
        out.scene=std::move(data);
        check(out.scene.is_object(),"Invalid package world");
        return out;
    } catch(const J::exception&) {
        throw Error("INTEGRITY_ERROR","Malformed package manifest or world");
    } catch(const fs::filesystem_error&) {
        throw Error("INTEGRITY_ERROR","Cannot resolve package files");
    }
}

inline void report(J& result,const J& state,const Selection& selection,bool external) {
    result["gameplay_world_id"]="island";
    result["content_world_id"]=nullptr;
    result["world_revision"]=nullptr;
    if(state.contains("package_world")) {
        const auto& info=state.at("package_world");
        result["content_world_id"]=info.at("world_id");
        result["world_revision"]=info.at("world_revision");
        result["content_source"]=info.at("source");
    } else if(state.contains("content")) {
        result["content_source"]=external?"external":"session";
    } else if(!selection.world.is_null()&&selection.world.at("source")=="embedded") {
        result["content_world_id"]=selection.world.at("world_id");
        result["world_revision"]=selection.world.at("world_revision");
        result["content_source"]="embedded";
    } else {
        result["content_source"]="builtin";
    }
}
}
