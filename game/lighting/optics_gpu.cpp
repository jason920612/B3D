#include "optics.hpp"
#include "calibration_gpu.hpp"
#include "optics_gpu_dxil.h"
#include <cmath>
#include <numbers>

namespace b3d::lighting {
namespace {
using V4=std::array<float,4>;
constexpr double pi=std::numbers::pi;
float angle(const J& row) { return float(row.at("angle_deg").get<double>()*pi/180); }
RGB rgb(const V4& v) {return {v[0],v[1],v[2]};}
double difference(RGB a,RGB b) {
    double result=0;
    for(int i=0;i<3;i++)result=std::max(result,std::abs(a[i]-b[i]));
    return result;
}
}

void validate_gpu_optics(J& measurements,const std::string& adapter,bool debug) {
    auto& light=measurements.at("A01");
    auto& furnace=measurements.at("A02");
    std::vector<V4> input;
    const auto quadrature=incident_rule();
    for(auto sample:quadrature)input.push_back({sample[0],sample[1],0,0});
    for(const auto& row:light.at("rows")) {
        const auto kind=row.at("kind").get<std::string>();
        auto color=photometry(row.at("color").get<RGB>(),row.at("intensity").get<double>(),
                              kind,row.at("unit").get<std::string>());
        float mode=kind=="point" ? 0.f : kind=="directional" ? 1.f : 2.f;
        input.push_back({mode,row.at("distance_m").get<float>(),
                         float(row.at("incidence_deg").get<double>()*pi/180),row.at("albedo").get<float>()});
        input.push_back({float(color[0]),float(color[1]),float(color[2]),0});
    }
    const auto base=furnace.at("base_color").get<std::array<float,3>>();
    for(const auto& row:furnace.at("rows")) {
        input.push_back({3,row.at("alpha").get<float>(),angle(row),row.at("metallic").get<float>()});
        input.push_back({base[0],base[1],base[2],0});
    }
    for(const auto& row:furnace.at("controls")) {
        if(row.at("model")=="lambert") {
            float rho=row.at("rho").get<float>();
            input.push_back({4,0,0,0});
            input.push_back({rho,rho,rho,0});
        } else {
            input.push_back({5,0,angle(row),0});
            input.push_back({});
        }
    }
    for(const auto& row:furnace.at("interfaces")) {
        input.push_back({6,row.at("from").get<float>(),angle(row),row.at("to").get<float>()});
        input.push_back({});
    }

    CalibrationGpu gpu(optics_gpu_dxil,sizeof(optics_gpu_dxil),adapter,debug);
    const auto& table=energy_table();
    std::vector<V4> output((input.size()-quadrature.size())/2*3);
    gpu.dispatch(input.data(),sizeof(V4)*input.size(),table.data(),sizeof(table),
                 output.data(),sizeof(V4)*output.size(),UINT(output.size()/3),{UINT(quadrature.size())});
    size_t i=0;
    auto read=[&](){
        auto v=output.at(i++);
        for(auto c:v)if(!std::isfinite(c))throw Error("EXECUTION_FAILED","Non-finite optics readback");
        return v;
    };
    double photo_error=0;
    for(auto& row:light.at("rows")) {
        auto radiance=rgb(read()),card=rgb(read()); ++i;
        auto target=row.at("expected_lx").get<double>(),expected=row.at("expected_cd_m2").get<double>();
        auto e=luminance(radiance),y=luminance(card);
        auto error=std::max(std::abs(e/target-1),std::abs(y/expected-1));
        photo_error=std::max(photo_error,error);
        row["gpu"]={{"illuminance_rgb",radiance},{"illuminance_lx",e},{"card_rgb",card},
                    {"luminance_cd_m2",y},{"relative_error",error}};
    }
    light["gpu"]={{"max_relative_error",photo_error},{"passed",photo_error<=.01}};
    light["passed"]=light.at("passed").get<bool>() && photo_error<=.01;
    bool pass=furnace.at("converged").get<bool>();
    double worst=0,max_reflection=0;
    for(auto& row:furnace.at("rows")) {
        auto spec=rgb(read()),diff=rgb(read());
        auto total=rgb(read());
        for(int j=0;j<3;j++) {
            pass=pass && std::abs(total[j]-(spec[j]+diff[j]))<=.00001;
            pass=pass && spec[j]>=0 && diff[j]>=0 && total[j]<=1.005;
            max_reflection=std::max(max_reflection,total[j]);
        }
        double se=difference(spec,row.at("reference_specular").get<RGB>());
        double de=difference(diff,row.at("reference_diffuse").get<RGB>());
        double error=difference(total,row.at("reference_rgb").get<RGB>());
        worst=std::max({worst,se,de,error});
        row["gpu"]={{"specular",spec},{"diffuse",diff},{"rgb",total},{"error",error},
                    {"specular_error",se},{"diffuse_error",de}};
    }
    for(auto& row:furnace.at("controls")) {
        auto v=read(); i+=2;
        if(row.at("model")=="lambert") {
            double rho=row.at("rho").get<double>();
            row["gpu"]={{"rgb",rgb(v)}};
            pass=pass && difference(rgb(v),{rho,rho,rho})<=.005;
        } else {
            row["gpu"]={{"reflected",rgb(v)},{"measured",v[3]}};
            pass=pass && difference(rgb(v),row.at("reflected").get<RGB>())<=.0001 && std::abs(v[3]-1)<=.005;
        }
    }
    for(auto& row:furnace.at("interfaces")) {
        auto p=read(),ray=read(); ++i;
        bool tir=p[2]>0;
        auto& out=row["gpu"];
        out={{"R",p[0]},{"T",p[1]},{"tir",tir},{"direction",rgb(ray)}};
        pass=pass && tir==row.at("tir").get<bool>() && std::abs(p[0]-row.at("R").get<double>())<=.0001
                  && std::abs(p[1]-row.at("T").get<double>())<=.0001;
        if(tir)pass=pass && p[1]==0 && rgb(ray)==RGB{};
        else {
            double actual=std::atan2(double(ray[0]),-double(ray[2]))*180/pi;
            double error=std::abs(actual-row.value("transmitted_deg",0.));
            out["transmitted_deg"]=actual;
            out["direction_error_deg"]=error;
            pass=pass && p[1]>0 && error<=.01;
        }
    }
    pass=pass && i==output.size() && worst<=.005;
    furnace["gpu"]={{"max_lobe_or_total_error",worst},{"max_reflection",max_reflection},{"passed",pass}};
    furnace["passed"]=furnace.at("passed").get<bool>() && pass;
    measurements["optics_gpu"]=gpu.diagnostics_json();
}
}
