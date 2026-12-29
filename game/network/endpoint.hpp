#pragma once

#include "src/platform.hpp"
#include <charconv>
#include <chrono>
#include <map>
#include <mutex>

namespace b3d::network::endpoint {
inline std::int64_t now_seconds() {
    using namespace std::chrono;
    return duration_cast<seconds>(system_clock::now().time_since_epoch()).count();
}

inline void check(bool ok) {
    if (!ok) throw Error("PERMISSION_DENIED","Invalid or expired stream grant");
}

inline bool identifier(std::string_view id) {
    if (id.size()!=36) return false;
    for (size_t i=0; i<id.size(); ++i) {
        if (i==8 || i==13 || i==18 || i==23) {
            if (id[i]!='-') return false;
        } else if (!((id[i]>='0' && id[i]<='9') || (id[i]>='a' && id[i]<='f'))) return false;
    }
    return true;
}

inline void check_grant(const J& grant,const std::string& connection) {
    check(grant.is_object() && grant.size()==9 && identifier(connection));
    for (auto name:{"instance_id","authority_epoch","caller","player_id","connection_id","key"}) {
        check(grant.contains(name) && grant.at(name).is_string());
        auto& s=grant.at(name).get_ref<const std::string&>();
        check(!s.empty() && s.size()<=128 && s.find('\0')==std::string::npos);
    }
    check(grant.value("version",0)==1 && (grant.value("operation","")=="game.net.watch" ||
          grant.value("operation","")=="game.net.benchmark") &&
          grant.at("connection_id")==connection && grant.at("caller")!="owner" &&
          grant.at("key").get_ref<const std::string&>().size()==72 &&
          grant.contains("expires_at") && grant.at("expires_at").is_number_integer() &&
          grant.at("expires_at").get<std::int64_t>()>now_seconds());
}

// 僅讀取指定連線的授權檔，絕不以伺服器的 endpoint.json 代替。
inline J load(const Path& dir,const std::string& connection) {
    check(identifier(connection));
    auto grant=parse_request(read_file(dir/(connection+".json"),4096));
    check_grant(grant,connection);
    return grant;
}

inline void validate(const J& grant,const J& request) {
    check_grant(grant,grant.at("connection_id").get<std::string>());
    check(request.is_object() && request.size()==5 && request.value("protocol","")=="1.0" &&
          grant.at("operation")==request.value("operation","") &&
          request.contains("request_id") && request.at("request_id").is_string() &&
          !request.at("request_id").get_ref<const std::string&>().empty() &&
          request.contains("targets") && request.at("targets")==J::array({grant.at("instance_id")}) &&
          request.contains("parameters"));
    const auto& p=request.at("parameters");
    check(p.is_object() && p.size()==6);
    for (auto field:{"authority_epoch","caller","player_id","connection_id"})
        check(p.contains(field) && p.at(field)==grant.at(field));
    check(p.contains("ticks") && p.at("ticks").is_number_integer() &&
          p.at("ticks")>=1 && p.at("ticks")<=27000);
    check(p.contains("endpoint") && p.at("endpoint").is_string());
    const auto& address=p.at("endpoint").get_ref<const std::string&>();
    constexpr std::string_view host="127.0.0.1:";
    check(address.starts_with(host));
    unsigned port{};
    auto end=address.data()+address.size();
    auto parsed=std::from_chars(address.data()+host.size(),end,port);
    check(parsed.ec==std::errc{} && parsed.ptr==end && port>0 && port<=65535);
}

// 權威僅信任本任期在記憶體中核發的授權。複製或修改檔案不會增加權限。
class Grants {
    struct Entry { J fields; Path path; };
    std::map<std::string,Entry> issued;
    std::mutex mutex;
public:
    void issue(const Path& root,const std::string& epoch,const std::string& instance,
               const std::string& caller,const std::string& player,const std::string& connection,
               bool benchmark) {
        J grant={{"version",1},{"operation",benchmark?"game.net.benchmark":"game.net.watch"},{"authority_epoch",epoch},
                 {"instance_id",instance},{"caller",caller},{"player_id",player},
                 {"connection_id",connection},{"key",uuid()+uuid()},{"expires_at",now_seconds()+1800}};
        check_grant(grant,connection);
        auto path=root/"network"/"grants"/(connection+".json");
        std::lock_guard lock(mutex);
        check(!issued.contains(connection));
        atomic_write(path,grant.dump());
        issued.emplace(connection,Entry{std::move(grant),std::move(path)});
    }
    J lookup(const std::string& selector) {
        std::lock_guard lock(mutex);
        auto i=issued.find(selector);
        check(i!=issued.end());
        check_grant(i->second.fields,selector);
        return i->second.fields;
    }
    void revoke(const std::string& connection) {
        std::lock_guard lock(mutex);
        auto item=issued.extract(connection);
        if (!item.empty()) remove_file(item.mapped().path);
    }
    void clear() {
        std::lock_guard lock(mutex);
        std::map<std::string,Entry> old;
        issued.swap(old);
        for (auto& entry:old) remove_file(entry.second.path);
    }
};
}
