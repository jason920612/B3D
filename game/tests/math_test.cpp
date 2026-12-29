#include "math.hpp"

#include <cmath>
#include <iostream>
#include <limits>
#include <numbers>
#include <stdexcept>
#include <string_view>

namespace {
using namespace b3d;

void expect(bool ok, const char* message) {
    if (!ok) throw std::runtime_error(message);
}
void close(double a, double b) { expect(std::abs(a-b) <= 1e-12, "unexpected numerical error"); }
void reject(std::string_view field, auto operation) {
    try {
        operation();
    } catch (const std::exception& error) {
        expect(error.what() == field, error.what());
        return;
    }
    throw std::runtime_error("invalid data accepted");
}

void transforms() {
    close(cross({1,0,0},{0,1,0}).z, 1);
    const auto r = Quaternion::axis_angle({0,0,1}, std::numbers::pi/2);
    const auto t = Affine::trs({1,2,3},r) * Affine::trs({2,0,0},{},{2,3,4});
    const auto p = t.point({1,2,3});
    close(p.x,-5); close(p.y,6); close(p.z,15);
    close(t.rows()[1][3],4);
    const auto d = t.direction({1,1,0});
    close(d.x,-3); close(d.y,2); close(d.z,0);
    const auto n = t.normal({1,-1,0});
    close(dot(d,{n.x,n.y,n.z}),0);
    close(n.x*n.x + n.y*n.y + n.z*n.z,1);
    const auto back = t.inverse().point(p);
    close(back.x,1); close(back.y,2); close(back.z,3);
    const auto box = t.bounds({{-1,0,0},{2,3,1}});
    close(box.lower.x,-8); close(box.upper.x,1);
    close(box.lower.y,2); close(box.upper.y,8);
    close(Affine::trs({},r*r).direction({1,0,0}).x,-1);
    const auto q = Quaternion(0,-3,4,0).xyzw();
    expect(q == Quaternion(0,3,-4,0).xyzw() && q[1] > 0 && !std::signbit(q[0]), "canonical sign");
    close(Quaternion(0,0,0,-1e308).xyzw()[3],1);
    reject("rotation.length", []{ Quaternion(0,0,0,0); });
    reject("rotation.z", []{ Quaternion(1,0,std::numeric_limits<double>::infinity(),0); });
    reject("transform.singular", []{ Affine::trs({}, {}, {1,0,2}).inverse(); });
    reject("point", [&]{ t.point({std::numeric_limits<double>::quiet_NaN(),1,1}); });
    reject("bounds.order", [&]{ t.bounds({{1,1,1},{0,0,0}}); });
}

void origins() {
    WorldOrigin origin;
    origin.rebase({{INT64_MAX-1, INT64_MIN+1, -1}, {255.875,0.125,0}});
    const auto next = origin.moved(origin.position,{0.25,-0.25,256});
    expect(next.cell == Cell3{INT64_MAX,INT64_MIN,0}, "cell rollover");
    const auto delta = origin.relative(next);
    close(delta.x,0.25); close(delta.y,-0.25); close(delta.z,256);
    origin.rebase(next);
    origin.rebase(next);
    expect(origin.generation == 2, "origin generation");
    const auto snapshot = origin_snapshot(origin);
    expect(origin_snapshot(read_origin(nlohmann::json::parse(snapshot.dump()))) == snapshot, "roundtrip");
    reject("origin.cell", [&]{ origin.moved(next,{256,0,0}); });
    reject("origin.cell", [&]{ origin.moved(next,{0,-256,0}); });
    auto bad = snapshot;
    bad["cell"][0] = UINT64_MAX;
    reject("origin.cell[0]", [&]{ read_origin(bad); });
    bad = snapshot;
    bad["generation"] = -1;
    reject("origin.generation", [&]{ read_origin(bad); });
    bad = snapshot;
    bad["offset_m"][0] = 256;
    reject("origin.offset_m", [&]{ read_origin(bad); });
    bad = snapshot;
    bad["cell_size_m"] = 0;
    reject("origin.cell_size_m", [&]{ read_origin(bad); });
}
} // namespace

int main() {
    try {
        transforms();
        origins();
        std::cout << "math: transforms, normals, bounds, cell rollover and snapshots passed\n";
        return 0;
    } catch (const std::exception& e) {
        std::cerr << e.what() << '\n';
        return 1;
    }
}
