#include "publish.hpp"
#include "../src/platform.hpp"
#include <windows.h>
#include <wincodec.h>
#include <wrl/client.h>
#include <DirectXPackedVector.h>
#include <algorithm>
#include <cmath>
#include <cstring>
#include <set>

namespace b3d::render {
namespace {
using Microsoft::WRL::ComPtr;
namespace fs = std::filesystem;
using Pixel = std::array<uint16_t,4>;

template<class T>
T load_pixel(const std::string& bytes, size_t index) {
    T value;
    std::memcpy(&value, bytes.data()+index*sizeof(T), sizeof(T));
    return value;
}

void check(HRESULT hr) {
    if (FAILED(hr)) throw Error("EXECUTION_FAILED", "PNG encoding failed", {{"hresult",hr}});
}

struct Apartment {
    HRESULT hr = CoInitializeEx(nullptr, COINIT_MULTITHREADED);
    Apartment() { if (hr != RPC_E_CHANGED_MODE) check(hr); }
    ~Apartment() { if (SUCCEEDED(hr)) CoUninitialize(); }
};

// 半精度輸入的值域固定。預先計算 0..1 的 sRGB 轉換，避免逐像素冪次運算。
BYTE srgb(uint16_t half) {
    static const auto table = [] {
        std::array<BYTE,0x3c01> result{};
        for (uint16_t i=0; i<=0x3c00; ++i) {
            const double x = DirectX::PackedVector::XMConvertHalfToFloat(i);
            const double y = x<=0.0031308 ? 12.92*x : 1.055*std::pow(x,1.0/2.4)-0.055;
            result[i] = static_cast<BYTE>(std::lround(255*y));
        }
        return result;
    }();
    return half & 0x8000 ? 0 : table[std::min<uint16_t>(half,0x3c00)];
}

void write_png(const Path& path, const Frame& frame, UINT width, UINT height, bool display=false) {
    Apartment com;
    ComPtr<IWICImagingFactory> factory;
    check(CoCreateInstance(CLSID_WICImagingFactory,nullptr,CLSCTX_INPROC_SERVER,IID_PPV_ARGS(&factory)));
    ComPtr<IWICStream> stream;
    check(factory->CreateStream(&stream));
    check(stream->InitializeFromFilename(path.c_str(), GENERIC_WRITE));
    ComPtr<IWICBitmapEncoder> encoder;
    check(factory->CreateEncoder(GUID_ContainerFormatPng,nullptr,&encoder));
    check(encoder->Initialize(stream.Get(), WICBitmapEncoderNoCache));
    ComPtr<IWICBitmapFrameEncode> image;
    check(encoder->CreateNewFrame(&image,nullptr));
    check(image->Initialize(nullptr));
    check(image->SetSize(width,height));
    auto format = GUID_WICPixelFormat32bppBGRA;
    check(image->SetPixelFormat(&format));
    if (format!=GUID_WICPixelFormat32bppBGRA)
        throw Error("CAPABILITY_UNAVAILABLE","PNG encoder lacks straight alpha BGRA input");
    std::vector<BYTE> row(width*4);
    for (size_t y=0; y<height; ++y) {
        for (size_t x=0; x<width; ++x) {
            if (display) {
                const auto rgba=load_pixel<std::array<BYTE,4>>(frame.display_rgba,y*width+x);
                for (int c=0; c<3; ++c) row[4*x+c] = rgba[2-c];
                row[4*x+3] = rgba[3];
                continue;
            }
            const Pixel rgba = load_pixel<Pixel>(frame.scene_linear,y*width+x);
            for (int c=0; c<3; ++c) row[4*x+c] = srgb(rgba[2-c]);
            row[4*x+3] = rgba[3] ? 255 : 0;
        }
        check(image->WritePixels(1,width*4,width*4,row.data()));
    }
    check(image->Commit());
    check(encoder->Commit());
}

std::string validate(const Frame& f, size_t count, size_t instances, bool mask) {
    if (f.scene_linear.size()!=8*count || f.normal_world.size()!=8*count ||
        f.depth_m.size()!=4*count || f.instance_id.size()!=4*count)
        throw Error("EXECUTION_FAILED","invalid GPU readback length");
    std::string hits(mask ? count : 0,0);
    for (size_t i=0; i<count; ++i) {
        const auto id = load_pixel<uint32_t>(f.instance_id,i);
        const auto depth = load_pixel<float>(f.depth_m,i);
        const auto normal = load_pixel<Pixel>(f.normal_world,i);
        const auto color = load_pixel<Pixel>(f.scene_linear,i);
        const auto finite = [](uint16_t h){ return (h&0x7c00)!=0x7c00; };
        if (id>instances || !std::isfinite(depth) ||
            (id && (depth<=0 || normal[3]!=0x3c00 || color[3]!=0x3c00 ||
                    !std::ranges::all_of(normal,finite) || !std::ranges::all_of(color,finite))) ||
            (!id && (depth!=0 || normal!=Pixel{} || color!=Pixel{})))
            throw Error("EXECUTION_FAILED","invalid GPU pixel",{{"pixel_index",i},{"id",id}});
        if (mask) hits[i] = id ? 1 : 0;
    }
    return hits;
}
} // namespace

void write_display_png(const Path& path,const Frame& frame,uint32_t width,uint32_t height) {
    if (!width || !height || width>16384 || height>16384 || frame.display_rgba.size()!=size_t(width)*height*4)
        throw Error("EXECUTION_FAILED","Invalid display readback length");
    write_png(path,frame,width,height,true);
}

J publish(const Path& root, const std::string& id, const Scene& scene, const Frame& frame,
          uint32_t width, uint32_t height, const J& planes, const J& metadata) {
    return publish(root,id,scene,frame,width,height,planes,metadata,J::object());
}

J publish(const Path& root, const std::string& id, const Scene& scene, const Frame& frame,
          uint32_t width, uint32_t height, const J& planes, const J& metadata, const J& request) try {
    if (!width || !height || id.empty() ||
        id.find_first_not_of("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_-")!=std::string::npos ||
        !planes.is_array() || planes.empty() || !metadata.is_object())
        throw Error("INVALID_ARGUMENT","invalid view publication");
    const size_t count = size_t(width)*height;
    if (count>SIZE_MAX/8 || width>UINT_MAX/8)
        throw Error("RESOURCE_EXHAUSTED","readback dimensions overflow");
    static const std::set<std::string> allowed{"scene_linear","color","normal_world","depth_m","instance_id"};
    std::set<std::string> requested;
    for (const auto& plane : planes)
        if (!plane.is_string() || !allowed.contains(plane.get<std::string>()) ||
            !requested.insert(plane.get<std::string>()).second)
            throw Error("INVALID_ARGUMENT","invalid or duplicate plane",{{"plane",plane}});
    const bool mask = !requested.contains("instance_id");
    const auto hits = validate(frame,count,scene.mapping.size(),mask);
    const std::string prefix = "render/views/"+id+"/";
    const Path base = native_path(root/"render"/"views");
    const Path temp = base/(".tmp-"+uuid());
    const Path dest = base/id;
    J manifest = metadata;
    manifest.update({{"view_id",id},{"manifest_path",prefix+"manifest.json"},{"width",width},{"height",height},
                     {"camera",scene.camera},{"mapping",scene.mapping},{"asset_digest",scene.asset_digest},
                     {"scene_linear_scale",1},{"byte_order","little"},{"origin","top_left"},
                     {"planes",J::object()},{"status","succeeded"}});
    if (!fs::create_directories(temp)) throw Error("EXECUTION_FAILED","staging directory exists");
    try {
        auto put = [&](const std::string& name, const char* format, const char* unit, uint32_t bpp,
                       std::string_view data) {
            if (name!="hit_mask" && !requested.contains(name)) return;
            const bool png = name=="color";
            const std::string file = name+(png ? ".png" : ".bin");
            std::string encoded;
            if (png) {
                write_png(temp/file,frame,width,height);
                encoded = read_file(temp/file,SIZE_MAX);
                data = encoded;
            } else atomic_write(temp/file,data);
            manifest["planes"][name] = {{"path",prefix+file},{"format",format},{"unit",unit},
                {"row_bytes",width*bpp},{"bytes",data.size()},{"digest",sha256(data)},
                {"encoding",png ? "png" : "raw"},{"validity_source",mask ? "hit_mask" : "instance_id"}};
        };
        put("scene_linear","RGBA16F","linear_srgb",8,frame.scene_linear);
        put("color","RGBA8","srgb",4,{});
        put("depth_m","R32F","m",4,frame.depth_m);
        put("normal_world","RGBA16F","unit_vector",8,frame.normal_world);
        put("instance_id","R32_UINT","index",4,frame.instance_id);
        if (mask) put("hit_mask","R8_UINT","boolean",1,hits);
        atomic_write(temp/"manifest.json",manifest.dump());
        if (cancellation_requested(root,request))
            throw Error("CANCELLED","Capture cancelled during publication");
        // 同磁碟目錄單步改名，不允許覆蓋先完成的視角。
        if (!MoveFileExW(temp.c_str(),dest.c_str(),MOVEFILE_WRITE_THROUGH)) {
            const DWORD e = GetLastError();
            throw Error(e==ERROR_ALREADY_EXISTS || e==ERROR_FILE_EXISTS ? "REVISION_CONFLICT" : "EXECUTION_FAILED",
                        "cannot publish view",{{"win32_error",e}});
        }
    } catch (...) {
        std::error_code ignored;
        fs::remove_all(temp,ignored);
        throw;
    }
    return manifest;
} catch (const fs::filesystem_error& e) {
    throw Error("EXECUTION_FAILED","cannot stage view",{{"error",e.code().value()}});
} catch (const std::bad_alloc&) {
    throw Error("RESOURCE_EXHAUSTED","insufficient memory for view publication");
}
} // namespace b3d::render
