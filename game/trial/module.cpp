#include "module.hpp"
namespace b3d::trial {
bool handles(std::string_view operation) { return operation == "game.trial.island"; }
J operation(const Path& root,const J& request) {
    if (handles(request.at("operation").get<std::string>())) return island(root,request);
    throw Error("INVALID_ARGUMENT","Unknown trial operation");
}
}
