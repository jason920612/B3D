#pragma once
#include "render/api.hpp"
#include <algorithm>
#include <cstring>
#include <gdk-pixbuf/gdk-pixbuf.h>
#include <memory>

namespace b3d::render {
inline std::vector<uint8_t> linux_texture(const std::string& encoded,uint32_t& width,
                                         uint32_t& height,uint32_t& side,uint32_t layers,
                                         uint64_t limit) {
    // GLib base64 decoding tolerates stray characters. Reject them before decoding.
    std::string data;
    data.reserve(encoded.size());
    for(auto c:encoded) if(c!=' '&&c!='\r'&&c!='\n'&&c!='\t') data+=c;
    constexpr auto alphabet="ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/";
    const size_t padding=data.ends_with("==")?2:data.ends_with("=")?1:0;
    if(data.empty() || data.size()%4 || data.find_first_not_of(alphabet)<data.size()-padding)
        throw Error("INVALID_ARGUMENT","Invalid base64 texture");
    gsize count=0;
    std::unique_ptr<guchar,decltype(&g_free)> raw(g_base64_decode(data.c_str(),&count),g_free);
    auto bytes=raw.get();
    const char* codec=nullptr;
    if(count>=8 && std::memcmp(bytes,"\x89PNG\r\n\x1a\n",8)==0) codec="png";
    else if(count>=3 && bytes[0]==255 && bytes[1]==216 && bytes[2]==255) codec="jpeg";
    else if(count>=2 && bytes[0]=='B' && bytes[1]=='M') codec="bmp";
    constexpr auto invalid="Expected a valid PNG, JPEG or BMP texture";
    if(!codec) throw Error("INVALID_ARGUMENT",invalid);
    std::unique_ptr<GdkPixbufLoader,decltype(&g_object_unref)> loader(
        gdk_pixbuf_loader_new_with_type(codec,nullptr),g_object_unref);
    if(!loader) throw Error("CAPABILITY_UNAVAILABLE","Texture decoder unavailable",{{"codec",codec}});

    // Never request a full-sized intermediate buffer for an over-budget layer.
    struct Dimensions { uint32_t largest,layers; uint64_t budget; } dims{side,layers,limit};
    auto resize=[](GdkPixbufLoader* handle,int w,int h,gpointer user) {
        auto& d=*static_cast<Dimensions*>(user);
        d.largest=std::max(d.largest,uint32_t(std::max(w,h)));
        if(d.largest>16384 || uint64_t(d.largest)*d.largest*4*d.layers>d.budget)
            gdk_pixbuf_loader_set_size(handle,1,1);
    };
    g_signal_connect(loader.get(),"size-prepared",G_CALLBACK(+resize),&dims);
    const bool read=gdk_pixbuf_loader_write(loader.get(),bytes,count,nullptr);
    const bool done=gdk_pixbuf_loader_close(loader.get(),nullptr);
    if(dims.largest>16384) throw Error("INVALID_ARGUMENT","Texture too large");
    auto required=uint64_t(dims.largest)*dims.largest*4*layers;
    if(required>limit) throw Error("RESOURCE_EXHAUSTED","Texture array exceeds budget",
                                  {{"required",required},{"available",limit}});
    auto* image=gdk_pixbuf_loader_get_pixbuf(loader.get());
    if(!read || !done || !image || gdk_pixbuf_get_bits_per_sample(image)!=8)
        throw Error("INVALID_ARGUMENT",invalid);
    width=gdk_pixbuf_get_width(image);
    height=gdk_pixbuf_get_height(image);
    int channels=gdk_pixbuf_get_n_channels(image);
    if(!width || !height || width>dims.largest || height>dims.largest || (channels!=3 && channels!=4))
        throw Error("INVALID_ARGUMENT","Texture conversion failed");
    side=dims.largest;
    auto* input=gdk_pixbuf_read_pixels(image);
    auto stride=gdk_pixbuf_get_rowstride(image);
    std::vector<uint8_t> rgba(size_t(width)*height*4,255);
    for(size_t y=0;y<height;++y)
        for(size_t x=0;x<width;++x)
            std::memcpy(&rgba[(y*width+x)*4],input+y*stride+x*channels,channels);
    return rgba;
}
}
