#include "../publish.hpp"
#include <windows.h>
#include <wincodec.h>
#include <wrl/client.h>
#include <iostream>

namespace {
using namespace b3d;
using namespace b3d::render;
using Microsoft::WRL::ComPtr;
namespace fs = std::filesystem;

void require(bool value) {
    if (!value) throw std::runtime_error("publish assertion failed");
}
void check(HRESULT hr) { require(SUCCEEDED(hr)); }

void inspect_png(const Path& png) {
    ComPtr<IWICImagingFactory> factory;
    check(CoCreateInstance(CLSID_WICImagingFactory,nullptr,CLSCTX_INPROC_SERVER,IID_PPV_ARGS(&factory)));
    ComPtr<IWICBitmapDecoder> decoder;
    check(factory->CreateDecoderFromFilename(png.c_str(),nullptr,GENERIC_READ,WICDecodeMetadataCacheOnLoad,&decoder));
    ComPtr<IWICBitmapFrameDecode> image;
    check(decoder->GetFrame(0,&image));
    ComPtr<IWICBitmapSource> rgba;
    check(WICConvertBitmapSource(GUID_WICPixelFormat32bppRGBA,image.Get(),&rgba));
    std::array<BYTE,16> actual{};
    check(rgba->CopyPixels(nullptr,8,16,actual.data()));
    require(actual==std::array<BYTE,16>{255,188,0,255, 0,0,0,0, 0,137,255,255, 0,0,0,0});
}

template<class T>
std::string raw(std::initializer_list<T> values) {
    return {reinterpret_cast<const char*>(values.begin()),values.size()*sizeof(T)};
}

void run(const Path& root) {
    const J planes = {"scene_linear","color","normal_world","depth_m","instance_id"};
    const J meta = {{"tick",17},{"world_id","w"},{"instance_id","i"}};
    Scene s;
    s.mapping = J::array({J{{"id",1}}});
    constexpr uint16_t one = 0x3c00;
    Frame f;
    f.instance_id = raw<uint32_t>({1,0,1,0});
    f.depth_m = raw<float>({4,0,5,0});
    f.normal_world = raw<uint16_t>({0,0,one,one,0,0,0,0, 0,0,one,one,0,0,0,0});
    f.scene_linear = raw<uint16_t>({0x4000,0x3800,0xbc00,one,0,0,0,0, 0,0x3400,one,one,0,0,0,0});
    const J result = publish(root,"first",s,f,2,2,planes,meta);
    require(J::parse(read_file(root/result.at("manifest_path").get<std::string>()))==result);
    require(result.at("planes").size()==5 && result.at("mapping")==s.mapping && result.at("tick")==17);
    for (const auto& [name,info] : result.at("planes").items()) {
        const Path path = root/info.at("path").get<std::string>();
        const auto bytes = read_file(path);
        require(info.at("digest")==sha256(bytes) && info.at("bytes")==bytes.size());
        if (name=="color") inspect_png(path);
        else require(info.at("row_bytes").get<size_t>()*2==bytes.size());
    }
    const J subset = publish(root,"subset",s,f,2,2,J::array({"depth_m"}),meta);
    const J& out = subset.at("planes");
    require(out.size()==2 && out.at("depth_m").at("validity_source")=="hit_mask");
    require(read_file(root/out.at("hit_mask").at("path").get<std::string>())==raw<BYTE>({1,0,1,0}));
    auto reject = [&](const std::string& id,const std::string& code) {
        try { publish(root,id,s,f,2,2,planes,J::object()); }
        catch (const Error& e) { require(e.code==code); return; }
        throw std::runtime_error("published invalid view");
    };
    reject("first","REVISION_CONFLICT");
    require(J::parse(read_file(root/"render/views/first/manifest.json"))==result);
    reject("../bad","INVALID_ARGUMENT");
    const std::string task = "game_0123456789abcdef0123456789abcdef";
    atomic_write(root/(task+".cancel"),"");
    try {
        publish(root,"cancel",s,f,2,2,planes,meta,{{"request_id",task}});
        throw std::runtime_error("published cancelled view");
    } catch (const Error& e) { require(e.code=="CANCELLED"); }
    f.scene_linear[1]=0x7c;
    reject("infinite","EXECUTION_FAILED");
    f.depth_m.pop_back();
    reject("truncated","EXECUTION_FAILED");
    const fs::directory_iterator entries(root/"render/views");
    require(std::distance(entries,fs::directory_iterator{})==2);
}
}

int main() try {
    check(CoInitializeEx(nullptr,COINIT_APARTMENTTHREADED));
    const auto root = std::filesystem::temp_directory_path()/("publish-"+b3d::uuid())/L"影格";
    run(root);
    std::filesystem::remove_all(root.parent_path());
    CoUninitialize();
    return 0;
} catch (const std::exception& e) {
    std::cerr<<e.what()<<'\n';
    return 1;
}
