#include "lighting/material.hpp"
#include "src/platform.hpp"
#include <cmath>
#include <iostream>
using namespace b3d;
using namespace b3d::lighting;
namespace {
void require(bool ok) {
    if(!ok) throw std::runtime_error("unexpected M11 material result");
}
template<class F> void fails(F test,std::string code="MATERIAL_INVALID") {
    try{test();}
    catch(const Error& e){require(e.code==code);return;}
    throw std::runtime_error("accepted invalid material");
}
}
int main() {
    const auto root=std::filesystem::temp_directory_path()/("b3d-m11-"+uuid());
    auto graph=J::parse(R"({
      "coverage":"mask","cutoff":0.5,"nodes":[
      {"id":"out","op":"surface","base_color":"paint","opacity":"alpha","roughness":"wet","normal":"bump"},
      {"id":"alpha","op":"texture","type":"scalar","color_space":"data","uv":"uv",
       "pixels":[[0.5,0.5,0,0],[0,0,1,1]]},
      {"id":"uv","op":"uv","set":"UV0"},
      {"id":"tile","op":"uv_transform","uv":"uv","scale":[2,1]},
      {"id":"paint","op":"texture","type":"color","color_space":"srgb","uv":"tile",
       "pixels":[[[0.5,0,0],[0,1,0]]]},
      {"id":"wet","op":"parameter","type":"scalar","value":0.6},
      {"id":"bump","op":"tangent_normal","data":"tex","y":"-Y"},
      {"id":"tex","op":"constant","type":"data","value":[0.5,1,1]}]})");
    auto sample=make_material(graph);
    require(std::abs(sample.sample().base_color[0]-.21404114)<1e-7);
    require(std::abs(sample.sample().normal[1]+std::sqrt(.5))<1e-8);
    require(sample.sample(.3,0).base_color[1]==1);
    require(sample.sample().covered && !sample.sample(.6,.3).covered);
    require(sample.sample(.25,.25,1).covered!=sample.sample(.75,.25,1).covered);
    J args={{"material_ids",{"rail"}},{"profiles",{"G1","G2"}},{"materials",{{"rail",graph}}}};
    auto day=compile_materials(root,args);
    require(!day["materials"][0]["cache_hit"].get<bool>());
    args["overrides"]["rail"]["wet"]=.2;
    auto night=compile_materials(root,args);
    require(night["materials"][0]["cache_hit"].get<bool>());
    require(day["candidate"]!=night["candidate"]);
    require(load_material(root,day["candidate"],"rail").sample().roughness==.6);
    require(load_material(root,night["candidate"],"rail").sample().roughness==.2);
    args["overrides"]["rail"]["wet"]=1.2;
    fails([&]{compile_materials(root,args);});
    require(load_material(root,day["candidate"],"rail").sample().roughness==.6);
    fails([&]{load_material(root,"../invalid","rail");});
    auto bad=graph;
    bad["nodes"][3]["uv"]="tile";
    fails([&]{make_material(bad);});
    bad=graph;
    bad["nodes"][1]["color_space"]="srgb";
    fails([&]{make_material(bad);});
    bad=graph;
    bad["nodes"][0]["normal"]="paint";
    fails([&]{make_material(bad);});
    bad=graph;
    bad["nodes"][2]["op"]="camera";
    fails([&]{make_material(bad);},"MATERIAL_UNSUPPORTED");
    fails([&]{make_material({{"roughness",std::numeric_limits<double>::infinity()}});});
    auto blend=make_material({{"opacity",.4},{"coverage","blend"}}).sample();
    require(blend.blend && blend.opacity==.4 && blend.covered);
    std::cout<<"M11 material checks passed at "<<root<<"\n";
}
