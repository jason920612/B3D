#pragma once
#include "shading.hpp"
#include "src/platform.hpp"
#include <cstring>
#ifdef _WIN32
#include <windows.h>
#include <wincodec.h>
#include <wrl/client.h>
#include <DirectXPackedVector.h>
#else
#include "linux/lighting_image.hpp"
#endif

namespace b3d::lighting {
template<class T> void pack(std::string& s,T x){
    s.append(reinterpret_cast<const char*>(&x),sizeof(x));
}
#ifdef _WIN32
inline auto half(double x){return DirectX::PackedVector::XMConvertFloatToHalf(float(x));}
inline std::string png(const Path& path,UINT width,UINT height,std::string& rgba){
    using Microsoft::WRL::ComPtr;
    auto check=[](HRESULT r){if(FAILED(r))throw Error("EXECUTION_FAILED","Lighting PNG conversion failed",{{"hresult",r}});};
    struct Com {
        HRESULT hr=CoInitializeEx(nullptr,COINIT_MULTITHREADED);
        ~Com(){if(SUCCEEDED(hr))CoUninitialize();}
    } com;
    if(com.hr!=RPC_E_CHANGED_MODE)check(com.hr);
    {
        ComPtr<IWICImagingFactory> factory;
        check(CoCreateInstance(CLSID_WICImagingFactory,nullptr,CLSCTX_INPROC_SERVER,IID_PPV_ARGS(&factory)));
        ComPtr<IWICStream> stream;
        check(factory->CreateStream(&stream));
        check(stream->InitializeFromFilename(native_path(path).c_str(),GENERIC_WRITE));
        ComPtr<IWICBitmapEncoder> encoder;
        check(factory->CreateEncoder(GUID_ContainerFormatPng,nullptr,&encoder));
        check(encoder->Initialize(stream.Get(),WICBitmapEncoderNoCache));
        ComPtr<IWICBitmapFrameEncode> image;
        check(encoder->CreateNewFrame(&image,nullptr));
        check(image->Initialize(nullptr));
        check(image->SetSize(width,height));
        auto format=GUID_WICPixelFormat32bppBGRA;
        check(image->SetPixelFormat(&format));
        if(format!=GUID_WICPixelFormat32bppBGRA)throw Error("CAPABILITY_UNAVAILABLE","PNG format");
        check(image->WritePixels(height,4*width,UINT(rgba.size()),reinterpret_cast<BYTE*>(rgba.data())));
        check(image->Commit());
        check(encoder->Commit());
    }
    return read_file(path,SIZE_MAX);
}
#endif
inline uint8_t srgb(double x){
    double z=x/(1+x);
    return uint8_t(std::lround(255*(z<=.0031308?z*12.92:1.055*std::pow(z,1./2.4)-.055)));
}
inline V exposed(const std::vector<Paint>& frame,size_t index,int width,int height,double gain,double bloom){
    V out=frame[index].value*gain;
    if(bloom>0){
        int px=int(index%width),py=int(index/width);
        for(int y=std::max(0,py-2);y<=std::min(height-1,py+2);++y)
            for(int x=std::max(0,px-2);x<=std::min(width-1,px+2);++x){
                V c=frame[y*width+x].value*gain;
                for(int i=0;i<3;++i)out[i]+=std::max(c[i]-1.,0.)*(bloom/25.);
            }
    }
    return out;
}
struct Plane {const char* format;const char* unit;unsigned stride;std::string data{};};
struct Motion {
    using Matrix=std::array<float,16>;
    const Pipeline& pipe;
    int w,h;
    std::map<uint32_t,Matrix> old;
    std::string ids;
    Motion(const Pipeline& p,int width,int height):pipe(p),w(width),h(height){}
    J save() const{
        J transforms=J::array();
        for(auto& obj:pipe.scene.instances)
            transforms.push_back({{"id",obj.id},{"model",obj.model}});
        return transforms;
    }
    void restore(const J& transforms,std::string previous){
        ids=std::move(previous);
        for(const auto& entry:transforms)
            old.emplace(entry.at("id").get<uint32_t>(),entry.at("model").get<Matrix>());
    }
    bool reproject(size_t k,const Paint& p,std::array<float,2>& delta) const{
        if(!p.id||!old.contains(p.id)||ids.size()!=4ull*w*h)return false;
        auto& g=pipe.geo;
        double x=k%w+.5,y=k/w+.5;
        Ray ray=g.camera_ray(x/w,y/h);
        V point=ray.o-g.eye+ray.d*p.depth;
        auto& obj=*pipe.objects.at(p.id);
        V rel=point-V{obj.model[3],obj.model[7],obj.model[11]};
        // normal = transpose(inverse(model))，將本幀表面點還原至局部座標。
        float local[3];
        for(int i=0;i<3;++i)
            local[i]=float(obj.normal[i]*rel[0]+obj.normal[i+4]*rel[1]+obj.normal[i+8]*rel[2]);
        V prev=transform(old.at(p.id).data(),local,1);
        double z=dot(prev,g.front);
        if(z<g.near_m||z>g.far_m)return false;
        double d=g.perspective?z:1;
        double u=(1+dot(prev,g.right)/(d*g.sx))*.5*w;
        double v=(1-dot(prev,g.up)/(d*g.sy))*.5*h;
        if(!(u>=0&&v>=0&&u<w&&v<h))return false;
        size_t pixel=size_t(v)*w+size_t(u);
        if(std::memcmp(ids.data()+4*pixel,&p.id,4)!=0)return false;
        delta={float(u-x),float(v-y)};
        return true;
    }
};
inline J write_images(const Path& temp,const std::string& prefix,const J& requested,
                      int w,int h,const std::vector<Paint>& frame,double ev,double bloom,double scale,
                      const Motion& motion,std::string& ids,bool keep_hdr){
    std::map<std::string,Plane> planes{
        {"scene_linear",{"RGBA16F","linear_srgb",8}},{"color",{"RGBA8","srgb",4}},
        {"scene_linear_f32",{"RGBA32F","linear_srgb",16}},{"sky",{"R8_UINT","boolean",1}},
        {"normal_world",{"RGBA16F","unit_vector",8}},{"depth_m",{"R32F","m",4}},
        {"instance_id",{"R32_UINT","index",4}},{"motion_px",{"RG32F","px",8}},{"motion_valid",{"R8_UINT","boolean",1}}
    };
    if(!requested.is_array()||requested.empty())throw Error("INVALID_ARGUMENT","Specify output planes");
    for(auto& name:requested)if(!planes.contains(name.get<std::string>()))throw Error("INVALID_ARGUMENT","Unknown plane");
    double gain=std::exp2(ev);
    std::string preview;
    for(size_t k=0;k<frame.size();++k){
        auto& p=frame[k];
        V color=exposed(frame,k,w,h,gain,bloom);
        for(int i=0;i<3;++i){
            pack(planes.at("scene_linear").data,half(p.value[i]/scale));
            pack(planes.at("scene_linear_f32").data,float(p.value[i]));
            pack(planes.at("normal_world").data,half(p.normal[i]));
            pack(preview,srgb(color[i]));
            pack(planes.at("color").data,srgb(color[2-i]));
        }
        pack(planes.at("color").data,uint8_t(255));
        pack(planes.at("scene_linear").data,half(1));
        pack(planes.at("scene_linear_f32").data,1.f);
        pack(planes.at("normal_world").data,half(p.id?1.:0.));
        pack(planes.at("depth_m").data,float(p.depth));
        pack(planes.at("sky").data,uint8_t(p.sky));
        pack(planes.at("instance_id").data,p.id);
        std::array<float,2> delta{};
        bool valid=motion.reproject(k,p,delta);
        pack(planes.at("motion_px").data,delta);
        pack(planes.at("motion_valid").data,uint8_t(valid));
    }
    J result=J::object();
    ids=planes.at("instance_id").data;
    atomic_write(temp/"display.rgb",preview);
    if(keep_hdr&&std::find(requested.begin(),requested.end(),"scene_linear_f32")==requested.end())
        atomic_write(temp/"scene_linear_f32.bin",planes.at("scene_linear_f32").data);
    for(auto& name:requested){
        std::string key=name.get<std::string>();
        auto& plane=planes.at(key);
        bool image=key=="color";
        std::string file=key+(image?".png":".bin");
        if(result.contains(key))throw Error("INVALID_ARGUMENT","Duplicate plane");
        if(image)plane.data=png(temp/file,w,h,plane.data);
        else atomic_write(temp/file,plane.data);
        result[key]={{"path",prefix+file},{"format",plane.format},{"unit",plane.unit},{"row_bytes",w*plane.stride},
            {"encoding",image?"png":"raw"},{"bytes",plane.data.size()},{"digest",sha256(plane.data)}};
    }
    return result;
}
}
