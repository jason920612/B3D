#include "optics.hpp"
#include <algorithm>
#include <cmath>
#include <mutex>
#include <numbers>
#include <vector>

namespace b3d::lighting {
namespace {
constexpr double pi = std::numbers::pi;
constexpr double sq(double x) { return x*x; }
constexpr double fifth(double x) { return x*sq(sq(x)); }
void require(bool ok, const char* msg) {
    if (!ok) throw Error("LIGHTING_INVALID", msg);
}
bool nonnegative(double x) { return std::isfinite(x) && x >= 0; }
bool normalized(double x) { return x >= 0 && x <= 1; }
}

double luminance(RGB c) { return .212639*c[0]+.715169*c[1]+.072192*c[2]; }

RGB photometry(RGB color, double intensity, std::string_view kind, std::string_view unit) {
    std::string_view expected;
    if (kind == "point" || kind == "spot") expected = "cd";
    else if (kind == "directional") expected = "lx";
    else if (kind == "disk" || kind == "rectangle" || kind == "sky") expected = "cd/m2";
    if (expected.empty() || unit != expected)
        throw Error("LIGHT_UNIT_INVALID", "光源類型或光度單位缺漏或不相容",
                    {{"kind",kind},{"unit",unit},{"expected",expected}});
    require(nonnegative(intensity), "光度值須為非負有限數");
    for (double x : color) require(nonnegative(x), "光源色度須為非負有限數");
    if (intensity == 0) return {};
    double y = luminance(color);
    require(y > 0 && std::isfinite(y), "正光度值需要有效且非零的 Y");
    for (double& x : color) {
        x = x / y * intensity;
        require(nonnegative(x), "光源通道溢位");
    }
    return color;
}

double irradiance_factor(double ndotl, double distance_m) {
    require(std::isfinite(ndotl) && distance_m > 0 && std::isfinite(distance_m),
            "入射餘弦須為有限數且光源距離必須大於零");
    double e = std::clamp(ndotl,0.,1.) / sq(distance_m);
    require(nonnegative(e), "近場照度溢位");
    return e;
}

double area_factor(double ndotl, double emitter_cos, double distance_m, double area_m2) {
    require(nonnegative(area_m2) && std::isfinite(emitter_cos), "面積及發射餘弦無效");
    return area_m2 * std::clamp(emitter_cos,0.,1.) * irradiance_factor(ndotl,distance_m);
}

double spot_factor(double cosine, double inner_deg, double outer_deg) {
    require(std::isfinite(cosine) && inner_deg >= 0 && inner_deg <= outer_deg && outer_deg <= 180,
            "聚光半角需符合 0 ≤ inner ≤ outer ≤ 180");
    double hi = std::cos(inner_deg*pi/180), lo = std::cos(outer_deg*pi/180);
    if (cosine >= hi) return 1;
    if (cosine <= lo) return 0;
    double t = (cosine-lo)/(hi-lo);
    return t*t*(3-2*t);
}

InterfacePower fresnel(double incident_cos, double from_ior, double to_ior) {
    require(normalized(incident_cos) && from_ior > 0 && to_ior > 0 &&
            std::isfinite(from_ior) && std::isfinite(to_ior), "界面折射率或入射餘弦無效");
    if (from_ior == to_ior) return {false,0,1,incident_cos};
    double s2 = sq(from_ior/to_ior)*(1-sq(incident_cos));
    if (s2 >= 1) return {true,1,0,0};
    double ct = std::sqrt(1-s2);
    double a = from_ior*incident_cos, b = to_ior*ct;
    double c = to_ior*incident_cos, d = from_ior*ct;
    double r = .5*(sq((a-b)/(a+b))+sq((c-d)/(c+d)));
    return {false,r,1-r,ct};
}

namespace {
struct Sample { double x,w; };
// 在 [0,1] 上產生 Gauss-Legendre 權重。
std::vector<Sample> quadrature(int n) {
    std::vector<Sample> q;
    for (int k=0; k<n; ++k) {
        double x = std::cos(pi*(k+.75)/(n+.5)), slope=0;
        for (int step=0; step<20; ++step) {
            double p=1, prev=0;
            for (int j=1; j<=n; ++j) {
                double next=((2*j-1)*x*p-(j-1)*prev)/j;
                prev=p;
                p=next;
            }
            slope=n*(prev-x*p)/(1-x*x);
            double delta=p/slope;
            x-=delta;
            if (std::abs(delta)<2e-15) break;
        }
        q.push_back({(x+1)/2,1/((1-x*x)*sq(slope))});
    }
    return q;
}

struct Basis {
    double white=0, grazing=0;
    double at(double f0) const { return f0*white+(1-f0)*grazing; }
};

// 以半向量的可見半球截距為上限。斜率 r = α tan(t)，D(h) n·h dω = sin(2t) dt dφ/(2π)。
Basis half_integral(double alpha, double v, const std::vector<Sample>& q) {
    Basis result;
    double sv=std::sqrt(1-v*v);
    double view=2/(v+std::hypot(v,alpha*sv));
    for (auto [p,pw] : q) {
        double k=sv*std::cos(p*pi);
        double limit=k>=0 ? (std::hypot(k,v)+k)/v : v/(std::hypot(k,v)-k);
        double span=std::atan(limit/alpha);
        for (auto [t,tw] : q) {
            double angle=t*span;
            double r=alpha*std::tan(angle);
            double dot=v+k*r;
            double l=2*dot/(1+r*r)-v;
            double mask=2*l/(l+std::sqrt(l*l+sq(alpha)*(1-l*l)));
            double w=pw*tw*span*std::sin(2*angle)*view*dot*mask;
            result.white+=w;
            result.grazing+=w*fifth(1-dot/std::sqrt(1+r*r));
        }
    }
    return result;
}

// 固定版號的分離 Fresnel 表。僅計算查詢到的粗糙度列，每列由全部執行緒共用。
double energy(double alpha, double mu, double f0) {
    constexpr int rows=100, cols=96;
    static std::array<std::array<Basis,cols+1>,rows+1> table;
    static std::array<std::once_flag,rows+1> ready;
    static const auto nodes=quadrature(32);
    double u=std::sqrt(mu)*cols;
    int index=std::min(cols-1,int(u));
    auto row=[&](int i) {
        auto& line=table[i];
        std::call_once(ready[i],[&]{
            for (int j=0; j<=cols; ++j)
                line[j]=half_integral(std::max(.002,double(i)/rows),
                                     std::max(1e-7,sq(double(j)/cols)),nodes);
        });
        return std::lerp(line[index].at(f0),line[index+1].at(f0),u-index);
    };
    double y=alpha*rows;
    int i=std::min(rows-1,int(y));
    double fraction=i ? y-i : (alpha-.002)/.008;
    return std::clamp(std::lerp(row(i),row(i+1),fraction),0.,1.);
}

double smith_over_cos(double a, double u) {
    return 2/(u+std::sqrt(a*a+(1-a*a)*u*u));
}
}

const EnergyTable& energy_table() {
    static const auto lut=[]{
        EnergyTable result{};
        for(int i=0;i<=100;++i)for(int j=0;j<=96;++j) {
            double a=std::max(.002,i/100.), mu=sq(j/96.);
            result[i*97+j]={float(energy(a,mu,1)),float(energy(a,mu,0))};
        }
        return result;
    }();
    return lut;
}

RGB brdf(RGB base, double metallic, double roughness, double ndotl,
         double ndotv, double ldotv, double ior) {
    for (double c : base) require(normalized(c),"反照率必須在 [0,1]");
    require(normalized(metallic) && normalized(roughness) && ior>0 && std::isfinite(ior) &&
            std::isfinite(ndotl) && std::isfinite(ndotv) && std::isfinite(ldotv),
            "無效的表面參數或方向");
    if (ndotl<=0 || ndotv<=0 || ldotv<=-1) return {};
    double l=std::min(1.,ndotl), v=std::min(1.,ndotv);
    double a=std::max(.002,sq(roughness));
    double vh=std::sqrt(.5*(1+std::min(1.,ldotv)));
    double nh=std::min(1.,(l+v)/(2*vh));
    double d=sq(a/(1+(a*a-1)*nh*nh))/pi;
    double spec=d*smith_over_cos(a,l)*smith_over_cos(a,v)*.25;
    double f0=sq((ior-1)/(ior+1));
    double falloff=fifth(1-vh);
    double diffuse=metallic==1 ? 0 : (1-energy(a,l,f0))*(1-energy(a,v,f0))/pi;
    for (double& c : base) {
        double dielectric=c*diffuse+spec*(f0+(1-f0)*falloff);
        double metal=spec*(c+(1-c)*falloff);
        c=std::lerp(dielectric,metal,metallic);
    }
    return base;
}

namespace {
J measure_photometry() {
    J rows=J::array();
    double worst=0;
    auto record=[&](std::string_view kind, std::string_view unit, RGB color,
                    double distance, int degrees, double geometry, double target) {
        auto light=photometry(color,100,kind,unit);
        for (double& x : light) x*=geometry;
        double e=luminance(light);
        for (double albedo : {.18,.5}) {
            RGB card=light;
            for (double& x : card) x*=albedo/pi;
            double y=luminance(card);
            double error=std::max(std::abs(e/target-1),std::abs(y/(target*albedo/pi)-1));
            worst=std::max(worst,error);
            rows.push_back({{"kind",kind},{"unit",unit},{"intensity",100},{"color",color},
                {"distance_m",distance},{"incidence_deg",degrees},{"illuminance_rgb",light},
                {"illuminance_lx",e},{"expected_lx",target},{"albedo",albedo},
                {"luminance_cd_m2",y},{"expected_cd_m2",target*albedo/pi},{"relative_error",error}});
        }
    };
    for (RGB color : {RGB{1,1,1},RGB{1,0,0}}) {
        for (int d : {1,2,4}) for (int deg : {0,60}) {
            double geometry=irradiance_factor(std::cos(deg*pi/180),d);
            record("point","cd",color,d,deg,geometry,(deg==0 ? 100. : 50.)/(d*d));
        }
        for (int d : {1,2}) {
            record("directional","lx",color,d,0,1,100);
            double disk=0;
            constexpr int rings=1024;
            for (int i=0; i<rings; ++i) {
                double r=d*std::sqrt((i+.5)/rings);
                double distance=std::hypot(d,r);
                disk+=area_factor(d/distance,d/distance,distance,pi*d*d/rings);
            }
            record("disk","cd/m2",color,d,0,disk,50*pi);
        }
    }
    J rejected=J::object();
    auto rejection=[&](const char* name,auto f) {
        try { f(); } catch(const Error& e) { rejected[name]=e.code; }
    };
    rejection("missing_unit",[]{photometry({1,1,1},100,"point","");});
    rejection("black",[]{photometry({0,0,0},100,"point","cd");});
    rejection("watts",[]{photometry({1,1,1},100,"point","W");});
    rejection("zero_distance",[]{irradiance_factor(1,0);});
    return {{"rows",rows},{"rejected",rejected},{"max_relative_error",worst},
            {"passed",worst<=.01 && rejected.size()==4}};
}

// 直接在入射方向積分正式的 RGB BRDF。半球兩側對稱，方位取 [0,π]。
RGB furnace(double alpha, double v, double metallic, const std::vector<Sample>& q) {
    RGB sum{};
    for (auto [l,lw] : q) {
        double sine=std::sqrt((1-v*v)*(1-l*l));
        for (auto [p,pw] : q) {
            double lv=l*v+sine*std::cos(pi*p);
            auto value=brdf({0,.5,1},metallic,std::sqrt(alpha),l,v,lv);
            for (int c=0; c<3; ++c) sum[c]+=2*pi*pw*lw*l*value[c];
        }
    }
    return sum;
}

J measure_furnace() {
    J rows=J::array(), interfaces=J::array(), controls=J::array();
    const auto normal=quadrature(64), refined=quadrature(128), incident=quadrature(128);
    double max_error=0, max_change=0, max_value=0;
    bool pass=true;
    for (double alpha : {.1,.5,1.}) {
        // 獨立參考不使用正式 BRDF 或 E 表。漫反射的入射部分與出射角無關。
        auto diffuse_mean=[&](const std::vector<Sample>& q) {
            double mean=0;
            for (auto [u,w] : q)
                mean+=2*w*u*(1-half_integral(alpha,u,q).at(.04));
            return mean;
        };
        double mean=diffuse_mean(normal), fine_mean=diffuse_mean(refined);
        for (int deg : {0,60,85}) {
            double v=std::cos(deg*pi/180);
            auto coarse=half_integral(alpha,v,normal), fine=half_integral(alpha,v,refined);
            for (double m : {0.,.5,1.}) {
                RGB measured=furnace(alpha,v,m,incident), spec{}, diff{}, reference{}, previous{};
                double delta=0,error=0;
                for (int c=0; c<3; ++c) {
                    double base=c*.5;
                    spec[c]=(1-m)*fine.at(.04)+m*fine.at(base);
                    diff[c]=(1-m)*base*(1-fine.at(.04))*fine_mean;
                    reference[c]=spec[c]+diff[c];
                    previous[c]=(1-m)*(coarse.at(.04)+base*(1-coarse.at(.04))*mean)+m*coarse.at(base);
                    delta=std::max(delta,std::abs(reference[c]-previous[c]));
                    error=std::max(error,std::abs(measured[c]-reference[c]));
                    max_value=std::max(max_value,measured[c]);
                    pass=pass && nonnegative(measured[c]) && nonnegative(reference[c]);
                }
                max_change=std::max(max_change,delta);
                max_error=std::max(max_error,error);
                rows.push_back({{"alpha",alpha},{"angle_deg",deg},{"metallic",m},{"rgb",measured},
                    {"reference_specular",spec},{"reference_diffuse",diff},{"reference_rgb",reference},
                    {"coarse_rgb",previous},{"refinement_delta",delta},{"error",error}});
            }
        }
    }
    for (double rho : {0.,.5,1.}) {
        double measured=0;
        for (auto [u,w] : incident) measured+=2*pi*u*w*(rho/pi);
        controls.push_back({{"model","lambert"},{"rho",rho},{"measured",measured}});
        pass=pass && std::abs(measured-rho)<=.005;
    }
    for (int deg : {0,60,85}) {
        double angle=deg*pi/180;
        RGB ray{-std::sin(angle),0,-std::cos(angle)};
        ray[2]-=2*ray[2];
        double mirror=ray[2]>0 && std::abs(std::hypot(ray[0],ray[2])-1)<1e-12 ? 1. : 0.;
        controls.push_back({{"model","mirror"},{"angle_deg",deg},{"reflected",ray},{"measured",mirror}});
        pass=pass && std::abs(mirror-1)<=.005;
    }
    for (double from : {1.,1.5}) for (int deg : {0,40,43}) {
        double to=from==1 ? 1.5 : 1.;
        double angle=deg*pi/180;
        InterfacePower power=fresnel(std::cos(angle),from,to);
        double sin_t=from*std::sin(angle)/to;
        bool tir=sin_t>=1;
        J row={{"from",from},{"to",to},{"angle_deg",deg},{"tir",power.tir},
               {"R",power.reflection},{"T",power.transmission}};
        pass=pass && power.tir==tir && std::abs(power.reflection+power.transmission-1)<=.0001;
        if (deg==0)
            pass=pass && std::abs(power.reflection-.04)<=.0001 && std::abs(power.transmission-.96)<=.0001;
        if (tir) pass=pass && power.transmission==0;
        else {
            double actual=std::acos(power.transmitted_cos)*180/pi;
            double expected=std::asin(sin_t)*180/pi;
            row["transmitted_deg"]=actual;
            row["direction_error_deg"]=std::abs(actual-expected);
            pass=pass && power.transmission>0 && std::abs(actual-expected)<=.01;
        }
        interfaces.push_back(row);
    }
    bool converged=max_change<=.0005;
    return {{"rows",rows},{"interfaces",interfaces},{"controls",controls},{"base_color",{0.,.5,1.}},
            {"reference_orders",{normal.size(),refined.size()}},{"incident_order",incident.size()},
            {"max_reflection",max_value},{"max_refinement_delta",max_change},{"max_error",max_error},
            {"converged",converged},{"passed",pass && converged && max_value<=1.005 && max_error<=.005}};
}
}

#if defined(B3D_RENDER) && defined(_WIN32)
std::array<std::array<float,2>,128> incident_rule() {
    std::array<std::array<float,2>,128> rule;
    size_t i=0;
    for(auto [x,w]:quadrature(int(rule.size())))rule[i++]={float(x),float(w)};
    return rule;
}
#endif

J calibrate_optics() {
    static const J result={{"model",optics_version},{"A01",measure_photometry()},{"A02",measure_furnace()}};
    return result;
}
}
