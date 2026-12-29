#pragma once
#include "endpoint.hpp"
#include "module.hpp"
#include <set>

namespace b3d::network::player {
inline void permit(bool ok) {
    if(!ok) throw Error("PERMISSION_DENIED","Player invitation not valid for this request");
}
inline bool delegated(const J& q) {
    return q.at("parameters").contains("grant_id") &&
           q.at("operation")!="game.net.revoke" && q.at("operation")!="game.net.invite_status";
}
inline void check(const J& grant,const std::string& id) {
    permit(endpoint::identifier(id) && grant.at("grant_id")==id &&
           grant.at("kind")=="player.v1" && grant.at("caller")!="owner" &&
           grant.at("key").get_ref<const std::string&>().size()==72 &&
           grant.at("expires_at").get<std::int64_t>()>endpoint::now_seconds());
}
inline J load(const Path& root,const std::string& id) {
    permit(endpoint::identifier(id));
    auto file=root/(id+".json");
    permit(!file_exists(root/"network"/"endpoint.json") &&
           std::filesystem::is_regular_file(std::filesystem::symlink_status(file)));
#ifndef _WIN32
    namespace fs=std::filesystem;
    auto shared=fs::perms::group_all|fs::perms::others_all;
    permit((fs::status(file).permissions()&shared)==fs::perms::none);
#endif
    auto grant=parse_request(read_file(file,8192));
    check(grant,id);
    return grant;
}
inline void validate(const J& grant,const J& q) {
    permit(q.is_object() && q.size()==5 && q.at("protocol")=="1.0" &&
           q.at("request_id").is_string() && !q.at("request_id").empty() &&
           q.at("targets")==J::array({grant.at("instance_id")}));
    const auto& p=q.at("parameters");
    const auto& op=q.at("operation");
    permit(p.is_object() && p.at("endpoint").is_string());
    std::set<std::string> allowed={"grant_id","authority_epoch","caller","player_id","endpoint"};
    for(auto name:{"grant_id","authority_epoch","caller","player_id"})
        permit(p.contains(name) && p.at(name)==grant.at(name));
    if(op=="game.net.join") {
        allowed.insert({"role","handshake","auto_ack"});
        permit(p.at("role")=="player" && p.at("handshake").is_object());
    } else {
        allowed.insert("connection_id");
        permit(p.contains("connection_id") && p.at("connection_id").is_string());
        if(op=="game.input.submit") allowed.insert({"input_seq","target_tick","actions","schema_version"});
        else if(op=="game.net.inspect") allowed.insert({"ack_baseline","resync","after_tick","shot_tick"});
        else permit(op=="game.net.leave");
    }
    for(auto& [k,v]:p.items()) permit(allowed.contains(k));
}

// The authority guard serializes admission, changes of connection and revocation.
// A client file alone can never establish a new grant in the authority.
struct Invitation {
    J grant;
    Path file;
    std::string connection;
    Tick last_input_seq=0;
    unsigned rejected=0;
    bool left=false;

    J status() const {
        return {{"grant_id",grant.at("grant_id")},{"instance_id",grant.at("instance_id")},
                {"player_id",grant.at("player_id")},{"caller",grant.at("caller")},
                {"authority_epoch",grant.at("authority_epoch")},{"expires_at",grant.at("expires_at")},
                {"connection_id",connection},{"left",left},{"last_input_seq",last_input_seq},
                {"accepted_joins",connection.empty()?0:1},{"rejected_handshakes",rejected}};
    }
    void retire() {
        left=true;
        grant.erase("key");
        if(file_exists(file)) remove_file(file);
    }
    void disconnect(const Path& root,const std::string& epoch) {
        if(!left && !connection.empty()) {
            J q={{"operation","game.net.leave"},{"targets",J::array({grant.at("instance_id")})},
                 {"parameters",{{"caller",grant.at("caller")},{"connection_id",connection}}}};
            try { serve(root,q,epoch,false); }
            catch(const Error& e) {
                if(e.code!="NOT_FOUND" && e.code!="PERMISSION_DENIED") throw;
            }
        }
        retire();
    }
    J run(const Path& root,const std::string& epoch,J q) {
        validate(grant,q);
        const auto& op=q.at("operation");
        auto& p=q.at("parameters");
        if(op=="game.net.join") {
            permit(connection.empty());
            const auto& handshake=p.at("handshake");
            if(handshake!=grant.at("handshake")) {
                ++rejected;
                J diff=J::object();
                for(const auto& [field,want]:grant.at("handshake").items()) {
                    auto got=handshake.value(field,J(nullptr));
                    if(got!=want) diff[field]={{"expected",want},{"received",got}};
                }
                throw Error(handshake.value("network_version","")=="1.0"?"REVISION_CONFLICT":"UNSUPPORTED_PROTOCOL",
                            "Incompatible player simulation",{{"differences",std::move(diff)}});
            }
        } else permit(!connection.empty() && p.at("connection_id")==connection);
        p.erase("grant_id");
        auto result=serve(root,q,epoch,false);
        auto& item=result.at("items").at(0);
        if(op=="game.net.join") connection=item.at("connection_id").get<std::string>();
        if(op=="game.net.leave") retire();
        if(op=="game.input.submit" && item.at("status")!="rejected")
            last_input_seq=std::max(last_input_seq,p.at("input_seq").get<Tick>());
        // Never forward generic authority metadata or administrative inspection fields.
        J view=J::object();
        for(auto field:{"instance_id","world_id","authority_epoch","tick","role","player_id","connection_id",
                        "baseline_tick","packet","handshake","ready","closed_seq","verdicts","last_neutral_tick",
                        "input_seq","received_tick","resolved_tick","status","reason","input","shot"})
            if(item.contains(field)) view[field]=std::move(item.at(field));
        return {{"items",J::array({std::move(view)})}};
    }
};
}
