#pragma once
#include "src/api.hpp"
#include <array>

namespace b3d::lighting {
using RGB = std::array<double, 3>;
inline constexpr std::string_view optics_version = "ggx-smith-separable-schlick-e100x96-v1";
double luminance(RGB c);
RGB photometry(RGB color, double intensity, std::string_view kind, std::string_view unit);
double irradiance_factor(double ndotl, double distance_m);
double spot_factor(double cosine, double inner_deg, double outer_deg);
double area_factor(double ndotl, double emitter_cos, double distance_m, double area_m2);
RGB brdf(RGB base, double metallic, double roughness, double ndotl,
         double ndotv, double ldotv, double ior = 1.5);
using EnergyTable = std::array<std::array<float,2>,101*97>;
const EnergyTable& energy_table();

struct InterfacePower {
    bool tir;
    double reflection, transmission, transmitted_cos;
};
InterfacePower fresnel(double incident_cos, double from_ior, double to_ior);
J calibrate_optics();
#if defined(B3D_RENDER) && defined(_WIN32)
std::array<std::array<float,2>,128> incident_rule();
void validate_gpu_optics(J& measurements,const std::string& adapter,bool debug);
#endif
}
