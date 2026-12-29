#pragma once
#include "session.hpp"
#include "controls.hpp"
#include "island.hpp"
#include "src/platform.hpp"
#include <cstdlib>
#include <cmath>

namespace b3d::play {
inline Path save_slot;
inline Path legacy_slot() {
#ifdef _WIN32
    if(auto home=_wgetenv(L"LOCALAPPDATA")) return Path(home)/"B3D"/"Island"/"quicksave.json";
#else
    if(auto home=std::getenv("XDG_DATA_HOME")) return Path(home)/"b3d"/"island"/"quicksave.json";
    if(auto home=std::getenv("HOME")) return Path(home)/".local"/"share"/"b3d"/"island"/"quicksave.json";
#endif
    throw Error("CAPABILITY_UNAVAILABLE","Set --save to a writable location");
}
inline Path default_slot() {
    return legacy_slot().parent_path()/"island.save.2"/"quicksave.json";
}

inline std::string package_slot(const J& s) {
    if(!s.contains("package_world")) return {};
    const auto& world=s.at("package_world");
    return world.at("source")=="embedded"?std::string{}:world.at("world_id").get<std::string>();
}
inline Path previous_slot(const J& s) {
    auto key=package_slot(s);
    if(key.empty()) return default_slot();
    return default_slot().parent_path()/"worlds"/(sha256(key)+".json");
}

// The simulation world is "island" even when two packaged scenes have different IDs.
// Compare the saved binding, never the currently installed release: --load pins old content.
inline J save_binding(const J& s) {
    J key=J::array({s.at("world_id"),s.at("manifest_digest")});
    if(s.contains("package_world")) {
        const auto& w=s.at("package_world");
        key.push_back(w.at("source"));
        key.push_back(w.at("world_id"));
        key.push_back(w.at("world_revision"));
    }
    return key;
}
inline Path current_slot(const J& s) {
    if(!save_slot.empty()) return save_slot;
    if(!s.contains("package_world")&&!s.contains("content")) return default_slot();
    return default_slot().parent_path()/"worlds"/"revisions"/(sha256(save_binding(s).dump())+".json");
}

namespace saves {
inline void require(bool ok, const char* message) {
    if(!ok) throw Error("INTEGRITY_ERROR",message);
}

// Preserve every simulation field, including those introduced by optional modules.
inline std::string_view section(std::string_view key) {
    for(auto k:{"world_id","scenario_id","schema_version","manifest_digest","seed","tick"})
        if(key==k) return "world";
    for(auto k:{"player_id","driver","fuse_owner","driving","position_m","car_position_m","checkpoint"})
        if(key==k) return "actors";
    for(auto k:{"stage","fuse_claimed","fuses","reserved","repair_ticks","repair_duration",
                "tower_open","warehouse_open","beacon","rewards","reward_key","returned","landmarks"})
        if(key==k) return "quest";
    if(key=="content"||key=="door_bindings"||key=="overrides") return "overrides";
    return "simulation";
}

inline void validate(const J& s) {
    require(s.at("schema_version")==1 && s.at("scenario_id")=="island.relight" &&
            !s.at("world_id").get<std::string>().empty() && s.at("tick").is_number_unsigned(),
            "Invalid save identity");
    for(auto key:{"position_m","velocity_mps","car_position_m","car_velocity","checkpoint"}) {
        const auto& v=s.at(key);
        require(v.is_array() && v.size()==3,"Invalid actor coordinates");
        for(const auto& x:v) require(x.is_number() && std::isfinite(x.get<double>()),"Invalid coordinate");
    }
    const auto& player=s.at("player_id");
    require(player=="p1" && (s.at("driving").get<bool>() ? s.at("driver")==player : s.at("driver")==""),
            "Unresolved driver");
    auto stage=s.at("stage").get<std::string>();
    bool repairing=stage=="repairing", done=stage=="completed", carrying=stage=="equipped"||repairing;
    require(carrying || done || stage=="available" || stage=="accepted","Unknown quest stage");
    require(s.at("fuse_claimed")==bool(carrying||done) && s.at("fuses")==int(carrying) &&
            (carrying ? s.at("fuse_owner")==player : s.at("fuse_owner")=="") &&
            s.at("reserved")==repairing,"Invalid quest inventory");
    require(s.at("beacon")==done && s.at("rewards")==int(done) &&
            (done ? s.at("reward_key")=="island.relight/repair" : s.at("reward_key")=="") &&
            (!s.at("returned").get<bool>() || done),"Invalid quest reward");
    if(s.contains("content")) {
        const auto& content=s.at("content");
        for(auto group:{"nodes","meshes","materials","textures"})
            require(content.at(group).is_object(),"Invalid authored content");
        J expected=J::object();
        bind_island_asset(expected,content);
        require(expected.value("door_bindings",J::object())==s.value("door_bindings",J::object()),
                "Door override and entity references differ");
    } else require(!s.contains("door_bindings"),"Missing door source");
    if(s.contains("package_world")) {
        const auto& world=s.at("package_world");
        require(world.at("world_revision").is_string()&&!world.at("world_revision").get<std::string>().empty(),
                "Missing package world revision");
        if(world.at("source")=="embedded") {
            require(world.at("world_id")=="coast"&&!s.contains("content")&&s.at("manifest_digest")=="builtin",
                    "Invalid embedded world");
        } else {
            require(world.at("source")=="game.asset.compile"&&!package_slot(s).empty()&&s.contains("content")
                    &&world.at("content_sha256")==s.at("manifest_digest"),"Invalid packaged world");
            if(s.at("content").contains("_b3d_world")) {
                const auto& binding=s.at("content").at("_b3d_world");
                require(binding.at("world_id")==world.at("world_id")&&binding.at("world_revision")==world.at("world_revision"),
                        "Saved content and world differ");
            }
        }
    }
    observe(s);
}

inline J encode_v2(const J& s) {
    J parts=J::object();
    for(auto group:{"world","quest","actors","simulation","overrides"}) parts[group]=J::object();
    for(const auto& [k,v]:s.items()) parts[std::string(section(k))][k]=v;
    return J{{"format","island.save.2"},{"sections",parts},{"sha256",sha256(parts.dump())}};
}

inline J decode_save(const J& envelope) {
    J s;
    if(envelope.at("format")=="island.save.1") {
        s=envelope.at("session");
        require(envelope.at("sha256")==sha256(s.dump()),"Invalid legacy save digest");
    } else if(envelope.at("format")=="island.save.2") {
        const auto& parts=envelope.at("sections");
        require(parts.is_object() && parts.size()==5 && envelope.at("sha256")==sha256(parts.dump()),
                "Invalid save sections or digest");
        s=J::object();
        for(auto group:{"world","quest","actors","simulation","overrides"}) {
            const auto& part=parts.at(group);
            require(part.is_object(),"Invalid section");
            for(const auto& [k,v]:part.items()) {
                require(section(k)==group,"Misplaced save field");
                s[k]=v;
            }
        }
    } else throw Error("REVISION_CONFLICT","Unknown island save version");
    validate(s);
    return s;
}

struct Record {
    std::string format;
    J session;
};
inline Record read_record(const Path& path) {
    if(!file_exists(path)) throw Error("NOT_FOUND","No island save found");
    try {
        auto envelope=J::parse(read_file(path));
        return {envelope.at("format").get<std::string>(),decode_save(envelope)};
    } catch(const J::exception&) {
        throw Error("INTEGRITY_ERROR","Malformed island save");
    }
}

inline void write_v2(const Path& path,const J& s,bool fresh) {
    auto data=encode_v2(s).dump();
    require(decode_save(J::parse(data)).dump()==s.dump(),"Save conversion changed simulation data");
    auto guard=path;
    guard+=".lock";
    FileLock lock(guard);
    if(file_exists(path)) {
        if(fresh)
            throw Error("REVISION_CONFLICT","Use a new destination to keep the old save available");
        auto existing=read_record(path);
        if(existing.format!="island.save.2" || save_binding(existing.session)!=save_binding(s))
            throw Error("REVISION_CONFLICT","Save format, world or revision differs. Choose a new --save filename.");
    }
    atomic_write(path,data);
}
}

inline J migrate_save(const Path& source,const Path& destination) {
    auto original=saves::read_record(source);
    if(original.format!="island.save.1")
        throw Error("REVISION_CONFLICT","Expected island.save.1");
    const auto& s=original.session;
    saves::write_v2(destination,s,true);
    return J{{"from","island.save.1"},{"to","island.save.2"},{"world_id",s.at("world_id")},
             {"tick",s.at("tick")},{"stage",s.at("stage")},{"session_digest",sha256(s.dump())},
             {"source_preserved",true}};
}
inline J read_game(const Path& path) {
    return saves::read_record(path).session;
}
inline void quick_save(const J& s) {
    auto path=current_slot(s);
    saves::write_v2(path,s,false);
}
inline void load_game(J& s,const Path& path,bool same_slot=false) {
    J candidate=read_game(path);
    if(same_slot&&save_binding(candidate)!=save_binding(s))
        throw Error("REVISION_CONFLICT","Quick save belongs to another world or revision. Use --load to open it.");
    release(candidate,"restore");
    candidate["mode"]=s.at("mode");
    candidate["instance_id"]="play-"+uuid();
    candidate["manual"]=false;
    candidate["stopped"]=false;
    candidate.erase("trace");
    observe(candidate);
    s=std::move(candidate);
}
inline void quick_load(J& s) {
    auto path=current_slot(s);
    if(save_slot.empty()&&!file_exists(path)) {
        path=previous_slot(s);
        if(package_slot(s).empty()&&!file_exists(path)) path=legacy_slot();
    }
    load_game(s,path,true);
}
}
