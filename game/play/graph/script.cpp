#include "script.hpp"
#include "lua/lua.h"
#include <cstdlib>
#include <memory>
#include <utility>

namespace b3d::graph {
namespace {
// Only immutable, reviewed text is executable. No user-supplied code or bytecode.
std::string_view program(const std::string& ref) {
    if (ref=="repair.lua") return
        "if snapshot() then\n"
        "  propose('repair')\n"
        "end\n";
    if (ref=="test.instructions.lua") return "while true do end";
    if (ref=="test.memory.lua") return "local t={} for i=1,10000 do t[i]={} end";
    if (ref=="test.events.lua") return "for i=1,10 do propose('repair') end";
    if (ref=="test.host.lua") return "for i=1,100 do random('weather') end";
    throw Error("PERMISSION_DENIED","Script is outside compiled allowlist",{{"ref",ref}});
}
struct Limits {
    size_t bytes=0, peak=0;
    int instructions=0, calls=0, events=0, line=1;
    Tick seed;
    bool has_fuse;
    const char* fault=nullptr;
};
void* allocate(void* u,void* ptr,size_t old,size_t size) {
    auto& s=*static_cast<Limits*>(u);
    const auto remaining=s.bytes-(ptr?old:0);
    if (!size) { std::free(ptr); s.bytes=remaining; return nullptr; }
    if (size>65536-remaining) { s.fault="memory"; return nullptr; }
    auto* p=std::realloc(ptr,size);
    if (p) { s.bytes=remaining+size; s.peak=std::max(s.peak,s.bytes); }
    return p;
}
Limits& context(lua_State* L) {
    void* p=nullptr;
    lua_getallocf(L,&p);
    return *static_cast<Limits*>(p);
}
int abort_call(lua_State* L,const char* fault) {
    context(L).fault=fault;
    lua_pushnil(L);
    return lua_error(L);
}
void check(lua_State* L,lua_Debug* ar) {
    auto& s=context(L);
    if (ar->event==LUA_HOOKLINE) s.line=ar->currentline;
    else if ((s.instructions+=10)>10000) abort_call(L,"instructions");
}
Limits& enter(lua_State* L) {
    auto& s=context(L);
    if (++s.calls>32) abort_call(L,"host_calls");
    return s;
}
int snapshot(lua_State* L) {
    lua_pushboolean(L,enter(L).has_fuse);
    return 1;
}
int propose(lua_State* L) {
    auto& s=enter(L);
    if (lua_type(L,1)!=LUA_TSTRING || std::string_view(lua_tostring(L,1))!="repair")
        return abort_call(L,"proposal");
    if (++s.events>4) return abort_call(L,"events");
    return 0;
}
int random_sample(lua_State* L) {
    auto& s=enter(L);
    if (lua_type(L,1)!=LUA_TSTRING) return abort_call(L,"stream");
    Tick x=s.seed;
    for (char c:std::string_view(lua_tostring(L,1))) x=(x^static_cast<unsigned char>(c))*1099511628211ull;
    lua_pushinteger(L,static_cast<lua_Integer>((x^(x>>32))&0x7fffffff));
    return 1;
}
const char* reader(lua_State*,void* data,size_t* n) {
    auto source=std::exchange(*static_cast<std::string_view*>(data),std::string_view{});
    *n=source.size();
    return source.data();
}
}
std::string script_digest(const std::string& ref) { return sha256(program(ref)); }
J run_script(const std::string& ref,bool has_fuse,Tick seed,const std::string& node) {
    auto text=program(ref);
    Limits s{};
    s.seed=seed;
    s.has_fuse=has_fuse;
    std::unique_ptr<lua_State,decltype(&lua_close)> vm(lua_newstate(allocate,&s),lua_close);
    auto* L=vm.get();
    if (!L) throw Error("RESOURCE_EXHAUSTED","Unable to create Lua VM");
    lua_register(L,"snapshot",snapshot);
    lua_register(L,"propose",propose);
    lua_register(L,"random",random_sample);
    lua_sethook(L,check,LUA_MASKCOUNT|LUA_MASKLINE,10);
    if (lua_load(L,reader,&text,ref.c_str(),"t")!=LUA_OK || lua_pcall(L,0,0,0)!=LUA_OK || s.fault)
        throw Error("RESOURCE_EXHAUSTED","Discarded Lua transaction",
             {{"ref",ref},{"line",s.line},{"node_id",node},{"limit",s.fault?s.fault:"vm"}});
    return {{"allowed",s.events==1},{"events",s.events},{"host_calls",s.calls},
            {"instructions_lower_bound",s.instructions},{"peak_bytes",s.peak}};
}
}
