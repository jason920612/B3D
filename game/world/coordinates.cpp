#include "module.hpp"
#include <charconv>
#include <cmath>
#include <limits>

namespace b3d::world {
namespace {
using Index = std::int64_t;
void check(bool ok) {
    if (!ok) throw Error("INVALID_ARGUMENT","Position outside signed grid or 1 mm precision");
}
Index integer(const J& value) {
    auto& s=value.get_ref<const std::string&>();
    Index n{};
    auto [ptr,ec]=std::from_chars(s.data(),s.data()+s.size(),n);
    check(ec==std::errc{} && ptr==s.data()+s.size() && s==std::to_string(n));
    return n;
}
}
J normalize(const J& position,double width) {
    const auto& local=position.is_array()?position:position.at("local");
    const J grid=position.is_array()?J::array({"0","0","0"}):position.at("cell");
    check(local.is_array() && grid.is_array() && local.size()==3 && grid.size()==3 &&
          width>=1 && width<=65536 && std::floor(width)==width);
    J result={{"cell",J::array()},{"local",J::array()}};
    for (size_t axis=0;axis<3;++axis) {
        const Index base=integer(grid.at(axis));
        double meters=local.at(axis).get<double>();
        check(std::abs(meters)<0x1p42);
        const auto carry=(meters<0 && meters>-width) ? Index{-1} : static_cast<Index>(std::floor(meters/width));
        check((carry>=0 && base<=std::numeric_limits<Index>::max()-carry) ||
              (carry<0 && base>=std::numeric_limits<Index>::min()-carry));
        double offset=meters-static_cast<double>(carry)*width;
        // 著地時微小負高度加上格寬可能捨入到上界，保留 floor 的格歸屬。
        if(offset==width && meters<0) offset=std::nextafter(width,0.);
        check(offset>=0 && offset<width);
        result["cell"].push_back(std::to_string(base+carry));
        result["local"].push_back(offset);
    }
    return result;
}
J relative(const J& normalized,const J& origin,double width) {
    auto a=normalize(normalized,width),b=normalize(origin,width);
    J result=J::array();
    for (size_t axis=0;axis<3;++axis) {
        auto x=integer(a["cell"][axis]),y=integer(b["cell"][axis]);
        // 先以無號差取得距離，避免兩端異號時有號減法溢位。
        auto d=x>=y?std::uint64_t(x)-std::uint64_t(y):std::uint64_t(y)-std::uint64_t(x);
        double delta=double(d)*(x>=y?width:-width)+
            (a["local"][axis].get<double>()-b["local"][axis].get<double>());
        check(std::abs(delta)<0x1p42);
        result.push_back(delta);
    }
    return result;
}
std::string cell_key(const J& normalized) {
    const auto& cells=normalized.at("cell");
    return std::to_string(integer(cells.at(0)))+","+std::to_string(integer(cells.at(1)));
}
}
