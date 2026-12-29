#pragma once
#include "trace.hpp"
#include "src/platform.hpp"
#include <cmath>
#include <algorithm>
#include <numeric>
#include <cstring>

namespace b3d::advanced {
inline double luminance(const J& v) {
    return .2126*v.at(0).get<double>()+.7152*v.at(1).get<double>()+.0722*v.at(2).get<double>();
}
inline double region_y(const J& image,const J& mask) {
    double sum=0;
    size_t count=0;
    for(size_t i=0;i<image.size();++i) if(mask.empty()||mask.at(i).get<bool>()) {
        sum+=luminance(image.at(i));
        ++count;
    }
    if(!count) throw Error("INVALID_ARGUMENT","Empty region");
    return sum/count;
}
inline J reference(const Path& root,const J& request,const J& scene,J p,const J& metadata) {
    const int spp=p.value("spp",4), depth=p.value("max_depth",6);
    const auto seed=p.value("seed",uint64_t(1));
    const bool validate=p.value("convergence",false);
    const double budget=p.value("error_budget",.01);
    if(spp<1||spp>1048576||depth<1||depth>128||!(budget>0))
        throw Error("INVALID_ARGUMENT","Invalid reference sampling limits");
    const auto job=sha256(J::array({"advanced.m16.v1",metadata,seed,p.value("jitter_px",J())}).dump());
    auto directory=root/"advanced"/"samples"/job;
    int reused=0;
    auto run=[&](int index,int samples,int bounces) {
        if(cancellation_requested(root,request)) throw Error("CANCELLED","Reference interrupted");
        p["seed"]=seed+index;
        p["spp"]=samples;
        p["max_depth"]=bounces;
        auto checkpoint=directory/(std::to_string(index)+"-"+std::to_string(samples)+"-"+std::to_string(bounces)+".json");
        if(file_exists(checkpoint)) {
            auto packet=J::parse(read_file(checkpoint,2ull<<30));
            if(packet.at("digest").get<std::string>()!=sha256(packet.at("data").dump()))
                throw Error("REVISION_CONFLICT","Invalid sample checksum");
            ++reused;
            return std::move(packet.at("data"));
        }
        auto image=trace_frame(scene,p);
        J packet={{"digest",sha256(image.dump())}};
        packet["data"]=std::move(image);
        atomic_write(checkpoint,packet.dump());
        return std::move(packet.at("data"));
    };
    J frame,series=J::array();
    bool resolved=true;
    double mean[3]{}, m2=0;
    const bool eligible=validate&&spp>=1024&&depth<=64&&!p.contains("jitter_px");
    int count=eligible?8:1;
    for(int i=0;i<count;i++) {
        J row={{"seed",seed+i}};
        for(int pass=0;pass<(eligible?3:1);pass++) {
            int samples=pass==0?spp:spp*2;
            auto image=run(i,samples,pass==2?depth*2:depth);
            resolved&=image.at("status")=="ok";
            auto& rgb=image.at("rgb");
            double y=region_y(rgb,metadata.at("mask"));
            double delta=y-mean[pass];
            mean[pass]+=delta/(i+1);
            if(pass==2) m2+=delta*(y-mean[pass]);
            row["mean_y"].push_back(y);
            if(!eligible||pass==2) {
                if(i==0) frame=std::move(image);
                else for(auto key:{"rgb","direct","indirect","variance"}) if(frame.contains(key)) {
                    auto& values=frame.at(key);
                    auto& incoming=image.at(key);
                    for(size_t j=0;j<values.size();j++) for(int k=0;k<3;k++) {
                        double old=values[j].at(k);
                        values[j][k]=old+(incoming.at(j).at(k).get<double>()-old)/(i+1);
                    }
                }
            }
        }
        series.push_back(std::move(row));
    }
    const double half=2.364624251*std::sqrt(m2/56), sample_diff=std::abs(mean[1]-mean[0]),
                 depth_diff=std::abs(mean[2]-mean[1]);
    bool converged=eligible&&resolved&&std::max({half,sample_diff,depth_diff})<budget*.1;
    frame["convergence"]={{"converged",converged},{"eligible",eligible},{"resolved",resolved},
        {"series",std::move(series)},{"base_spp",spp},{"base_depth",depth},{"error_budget",budget},
        {"checkpoint",job},{"reused",reused},{"criterion","region_mean_y"}};
    if(eligible) frame["convergence"].update(J{{"ci95_half",half},{"sample_delta",sample_diff},{"depth_delta",depth_diff}});
    if(!resolved&&frame.at("status")=="ok") frame["status"]="unresolved";
    return frame;
}

inline Path save_image(const Path& root,const J& image) {
    auto bytes=image.dump();
    auto path=root/"advanced"/"images"/(sha256(bytes)+".json");
    atomic_write(path,bytes);
    return path;
}
inline std::string artifact_name(const Path& path) {
    auto text=path.u8string();
    return {text.begin(),text.end()};
}
inline J lighting_image(const Path& root,const Path& path,const J& meta) {
    auto slot=path.parent_path(), task=slot.parent_path();
    auto hash=task.filename().string(),index=slot.filename().string();
    if(task.parent_path()!=Path("lighting")/"tasks"||hash.size()!=64||
       hash.find_first_not_of("0123456789abcdef")!=std::string::npos||
       index.empty()||index.find_first_not_of("0123456789")!=std::string::npos)
        throw Error("NOT_FOUND","Invalid lighting manifest");
    auto m=J::parse(read_file(root/path));
    auto& planes=m.at("planes");
    bool wide=planes.contains("scene_linear_f32");
    auto key=wide?"scene_linear_f32":"scene_linear";
    if(!planes.contains(key)) throw Error("INVALID_ARGUMENT","Missing linear plane");
    auto bytes=read_file(root/slot/(std::string(key)+".bin"));
    uint64_t w=m.at("width"),h=m.at("height");
    if(!w||!h||w>8192||h>8192||bytes.size()!=w*h*(wide?16:8)||sha256(bytes)!=planes.at(key).at("digest").get<std::string>())
        throw Error("REVISION_CONFLICT","Invalid lighting plane");
    J pixels=J::array();
    for(size_t i=0;i<w*h;i++) {
        J color=J::array();
        for(int k=0;k<3;k++) {
            auto j=i*4+k;
            double v;
            if(wide) {
                float f;
                std::memcpy(&f,bytes.data()+4*j,4);
                v=f;
            } else {
                uint16_t bits;
                std::memcpy(&bits,bytes.data()+2*j,2);
                int exponent=(bits>>10)&31;
                if(exponent==31) throw Error("INVALID_ARGUMENT","Invalid half float");
                v=std::ldexp(double((bits&1023)+(exponent?1024:0)),std::max(1,exponent)-25);
                v*=m.at("scene_linear_scale").get<double>()*((bits&32768)?-1.:1.);
            }
            if(!std::isfinite(v)) throw Error("INVALID_ARGUMENT","Non-finite lighting value");
            color.push_back(v);
        }
        pixels.push_back(std::move(color));
    }
    J candidate=meta;
    auto& view=candidate.at("view");
    for(auto key2:{"world_id","instance_id","camera_id","tick"}) view[key2]=m.at("view").at(key2);
    view["snapshot_digest"]=m.at("snapshot_digest");
    view["asset_digest"]=m.at("asset_digest");
    view["camera_digest"]=sha256(m.at("camera").dump());
    candidate["width"]=w;candidate["height"]=h;
    candidate["lights"]=m.at("lights");
    // M11 的材質程式與 M16 的常量材質沒有共同內容摘要，只允許診斷比較。
    candidate["source"]="m11_material_unverified";
    return {{"metadata",candidate},{"status","ok"},{"rgb",std::move(pixels)}};
}
inline J compare(const Path& root,const J& p) {
    auto as_path=[](const J& value){
        auto& str=value.get_ref<const std::string&>();
        return Path(std::u8string(str.begin(),str.end()));
    };
    auto get=[&](const std::string& field) {
        auto path=as_path(p.at(field));
        auto directory=root/"advanced"/"images";
        if(!path.has_parent_path()) path=directory/path;
        if(path.parent_path()!=directory||path.extension()!=".json"||!file_exists(path))
            throw Error("NOT_FOUND","Unknown image in this branch",{{"field",field}});
        auto bytes=read_file(path,2ull<<30);
        if(path.stem()!=sha256(bytes)) throw Error("REVISION_CONFLICT","Image content changed");
        return J::parse(bytes);
    };
    auto b=get("reference_artifact");
    auto& meta=b.at("metadata");
    auto candidate=as_path(p.at("candidate_artifact"));
    auto a=candidate.filename()=="manifest.json"?lighting_image(root,candidate,meta):get("candidate_artifact");
    J reasons=J::array();
    if(b.at("kind")!="reference"||!b.at("convergence").at("converged").get<bool>()) reasons.push_back("unconverged");
    for(auto& [key,value]:meta.items()) if(a.at("metadata").at(key)!=value) reasons.push_back(key);
    if(a.at("status")!="ok"||b.at("status")!="ok") reasons.push_back("unresolved");
    J out={{"status",reasons.empty()?"measured":"indeterminate"},{"reasons",reasons}};
    if(a.at("rgb").size()!=b.at("rgb").size()||a.at("metadata").at("width")!=meta.at("width")) return out;
    J diff=J::array();
    double total=0,base=0,worst=-1,abs_rgb=0,sum_sq=0;
    size_t peak=0,count=0,width=meta.at("width");
    auto& mask=meta.at("mask");
    for(size_t i=0;i<a.at("rgb").size();i++) {
        if(!mask.empty()&&!mask.at(i).get<bool>()) { diff.push_back(nullptr); continue; }
        auto& x=a.at("rgb").at(i);
        auto& y=b.at("rgb").at(i);
        double d=std::abs(luminance(x)-luminance(y));
        if(d>worst) { peak=i; worst=d; }
        total+=d; base+=std::abs(luminance(y));
        ++count;
        J channels=J::array();
        for(int k=0;k<3;k++) {
            double e=std::abs(x.at(k).get<double>()-y.at(k).get<double>());
            abs_rgb+=e; sum_sq+=e*e; channels.push_back(e);
        }
        diff.push_back(std::move(channels));
    }
    if(!count) throw Error("INVALID_ARGUMENT","Empty comparison mask");
    out["difference_artifact"]=artifact_name(save_image(root,J{{"kind","absolute_difference"},{"metadata",meta},{"rgb",std::move(diff)}}));
    out["worst"]={{"x",peak%width},{"y",peak/width},{"delta_y",worst},
                  {"entity_id",b.at("entity_id").at(peak)},{"primitive_id",b.at("primitive_id").at(peak)}};
    out["mae_rgb"]=abs_rgb/(3*count);
    out["rmse_rgb"]=std::sqrt(sum_sq/(3*count));
    out["relative_y"]=base>0?J(total/base):J(nullptr);
    if(reasons.empty()&&base>0&&p.contains("relative_limit")) out["pass"]=total/base<=p.at("relative_limit").get<double>();
    return out;
}
}
