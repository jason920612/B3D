#include "api.hpp"
#ifdef B3D_RENDER
#include "../render/api.hpp"
#endif
#ifdef B3D_MODULES
namespace b3d { J extension_operation(const Path&,const J&); }
#endif
#include <set>
#include <vector>
namespace b3d {
namespace {
void require(bool ok, const std::string& field) {
    if (!ok) throw Error("INVALID_ARGUMENT","Invalid or missing field",{{"field",field}});
}
void fields(const J& obj, const std::set<std::string>& allowed) {
    require(obj.is_object(),"object");
    for (auto& [key,value]:obj.items()) require(allowed.contains(key),key);
}
bool valid_string(const J& v) {
    return v.is_string() && !v.empty() && !v.get_ref<const std::string&>().empty()
        && v.get_ref<const std::string&>().find('\0')==std::string::npos;
}
J diagnostic(const Error& e) {
    return {{"code",e.code},{"message",e.what()},{"details",e.details.is_object()?e.details:J::object()},
        {"retryable",e.code=="RESOURCE_EXHAUSTED"||e.code=="WORKER_LOST"||e.code=="WAIT_TIMEOUT"}};
}
}
J parse_request(const std::string& input) {
    std::vector<std::set<std::string>> keys;
    return J::parse(input,[&](int depth,J::parse_event_t kind,J& value){
        require(depth<=128,"depth");
        using E=J::parse_event_t;
        if(kind==E::object_start) keys.emplace_back();
        if(kind==E::key) require(keys.back().insert(value.get<std::string>()).second,"duplicate key");
        if(kind==E::object_end) keys.pop_back();
        return true;
    });
}
J failure(const std::string& id,const Error& e) {
    return {{"protocol","1.0"},{"request_id",id},{"success",false},{"error",diagnostic(e)}};
}
int exit_code(const J& r) {
    if(r.at("success").get<bool>()) return 0;
    auto c=r.at("error").at("code").get<std::string>();
    if(c=="INVALID_ARGUMENT"||c=="UNSUPPORTED_PROTOCOL"||c=="EMPTY_TARGET") return 2;
    if(c=="CAPABILITY_UNAVAILABLE"||c=="NOT_FOUND") return 3;
    if(c=="PERMISSION_DENIED") return 4;
    if(c=="REVISION_CONFLICT"||c=="PLAN_EXPIRED"||c=="IDEMPOTENCY_CONFLICT") return 5;
    if(c=="RESOURCE_EXHAUSTED"||c=="WORKER_LOST"||c=="WAIT_TIMEOUT") return 6;
    if(c=="PARTIAL") return 8;
    return 7;
}
J worker_reply(const Path& root,const J& q) {
    J response;
    try {
        require(q.contains("_lease") && q.at("_lease").contains("id"),"lease");
        response["lease_id"]=q.at("_lease").at("id");
        response["item"]=execute_one(root,q);
        response["ok"]=true;
        return response;
    } catch(const Error& e) { response["error"]=diagnostic(e); }
      catch(const J::exception&) { response["error"]=diagnostic(Error("INVALID_ARGUMENT","Invalid parameter type")); }
      catch(const std::bad_alloc&) { response["error"]=diagnostic(Error("RESOURCE_EXHAUSTED","Worker memory exhausted")); }
      catch(const std::exception&) { response["error"]=diagnostic(Error("EXECUTION_FAILED","Native worker failed")); }
    response["ok"]=false;
    return response;
}
J dispatch(const Path& root,const J& q) {
    std::string id="invalid";
    try {
        if(q.contains("request_id") && valid_string(q.at("request_id"))) id=q.at("request_id");
        fields(q,{"protocol","request_id","workspace","branch","operation","targets","parameters","base_revision","options"});
        require(q.contains("request_id")&&valid_string(q.at("request_id")),"request_id");
        require(q.contains("protocol"),"protocol");
        if(q.at("protocol")!="1.0") throw Error("UNSUPPORTED_PROTOCOL","Expected 1.0");
        for(auto k:{"workspace","branch","base_revision"}) if(q.contains(k)) require(valid_string(q.at(k)),k);
        static const std::set<std::string> operations={"game.runtime.create","game.runtime.step","game.runtime.inspect",
            "game.runtime.stop","game.snapshot.save","game.snapshot.restore","game.replay.verify",
            "game.module.inspect","game.module.plan","game.module.apply"};
        require(q.contains("operation")&&valid_string(q.at("operation")),"operation");
        const auto op=q.at("operation").get<std::string>();
        const bool core=operations.contains(op);
        require(q.contains("parameters")&&q.at("parameters").is_object(),"parameters");
        std::set<std::string> seen;
        if(q.contains("targets")) {
            require(q.at("targets").is_array(),"targets");
            for(auto& t:q.at("targets")) require(valid_string(t)&&seen.insert(t.get<std::string>()).second,"targets");
        }
        if((core||q.contains("targets")) && seen.empty()) throw Error("EMPTY_TARGET","Specify targets");
        if(q.contains("options")) {
            auto& opts=q.at("options");
            fields(opts,{"idempotency_key","async","atomic"});
            for(auto k:{"async","atomic"}) if(opts.contains(k)) require(opts.at(k)==false,k);
            if(opts.contains("idempotency_key")) require(valid_string(opts.at("idempotency_key")),"idempotency_key");
        }
        if(!core) {
            J payload;
#ifdef B3D_RENDER
            if(op=="game.render.capture"||op=="game.render.probe"||op=="game.render.window"||
               op=="game.render.inspect"||op=="game.shader.build")
                payload=render::operation(root,q);
            else
#endif
#ifdef B3D_MODULES
                payload=extension_operation(root,q);
#else
                throw Error("INVALID_ARGUMENT","Unknown operation",{{"operation",op}});
#endif
            return {{"protocol","1.0"},{"request_id",id},{"success",true},{"result",std::move(payload)}};
        }
        auto result=schedule(root,q);
        auto& items=result.at("items");
        if(items.size()!=seen.size()) throw Error("EXECUTION_FAILED","Incomplete schedule");
        const J* first=nullptr;
        size_t failed=0;
        for(auto& i:items) if(i.contains("error")) {
            ++failed;
            if(!first) first=&i.at("error");
        }
        if(failed) {
            if(failed!=items.size()) throw Error("PARTIAL","Some targets failed",std::move(result));
            auto details=first->value("details",J::object());
            auto code=first->at("code").get<std::string>();
            auto message=first->at("message").get<std::string>();
            details.update(result);
            throw Error(code,message,std::move(details));
        }
        return {{"protocol","1.0"},{"request_id",id},{"success",true},{"result",std::move(result)}};
    } catch(const Error& e) {return failure(id,e);}
      catch(const J::exception&) {return failure(id,Error("INVALID_ARGUMENT","Invalid request type"));}
      catch(const std::bad_alloc&) {return failure(id,Error("RESOURCE_EXHAUSTED","Host memory exhausted"));}
      catch(const std::exception&) {return failure(id,Error("EXECUTION_FAILED","Host operation failed"));}
}
}
