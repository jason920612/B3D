#include "api.hpp"
#include <cassert>
#include <iostream>
using namespace b3d;

int main() {
    // Reject invalid requests before scheduling any worker.
    J q={{"protocol","1.0"},{"request_id","invalid-form"},{"operation","game.runtime.create"},
         {"targets",{"island"}},{"parameters",{{"fixture","counter"}}}};
    auto rejects=[&](const J& changes,int code){
        auto request=q;
        request.update(changes);
        auto result=dispatch({},request);
        assert(!result.at("success").get<bool>() && exit_code(result)==code);
        assert(result.at("error").at("details").is_object());
    };
    rejects({{"targets",{"island","island"}}},2);
    rejects({{"targets",J::array()}},2);
    rejects({{"_lease",{{"id","bad"}}}},2);
    rejects({{"options",{{"atomic",true}}}},2);
    rejects({{"options",{{"async",1}}}},2);
    rejects({{"operation","game.unknown.op"}},2);
    rejects({{"branch",""}},2);
    rejects({{"protocol","2.0"}},2);
    auto roundtrip=parse_request(q.dump());
    assert(roundtrip==q);
    bool duplicate=false;
    try { (void)parse_request(R"({"parameters":{"seed":1,"seed":2}})"); }
    catch(const Error& e) { duplicate=e.code=="INVALID_ARGUMENT"; }
    assert(duplicate);
    assert(parse_request(R"([{"x":1},{"x":2}])").size()==2);
    for(auto [name,code] : {std::pair{"NOT_FOUND",3},{"PERMISSION_DENIED",4},
         {"REVISION_CONFLICT",5},{"WORKER_LOST",6},{"EXECUTION_FAILED",7},{"PARTIAL",8}})
        assert(exit_code(failure("check",Error(name,"failure")))==code);
    std::cout<<"M6 native protocol validation passed\n";
}
