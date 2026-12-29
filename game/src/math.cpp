#include "math.hpp"

#include <algorithm>
#include <cmath>
#include <limits>
#include <stdexcept>
#include <string>

namespace b3d {
namespace {
double checked(double n, const char* field) {
    if (!std::isfinite(n)) throw std::invalid_argument(field);
    return n == 0 ? 0 : n;
}

Vec3 checked(Vec3 v, const char* field) {
    return {checked(v.x, field), checked(v.y, field), checked(v.z, field)};
}

Vec3 normalized(Vec3 v, const char* field) {
    v = checked(v, field);
    const auto m = std::max({std::abs(v.x), std::abs(v.y), std::abs(v.z)});
    if (m == 0) throw std::invalid_argument(field);
    const Vec3 scaled{v.x/m, v.y/m, v.z/m};
    return scaled * (1/std::sqrt(dot(scaled, scaled)));
}
} // namespace

Vec3 operator+(Vec3 a, Vec3 b) {
    return checked({a.x+b.x, a.y+b.y, a.z+b.z}, "vector.sum");
}
Vec3 operator-(Vec3 a, Vec3 b) {
    return checked({a.x-b.x, a.y-b.y, a.z-b.z}, "vector.difference");
}
Vec3 operator*(Vec3 a, double s) {
    return checked({a.x*s, a.y*s, a.z*s}, "vector.scale");
}
double dot(Vec3 a, Vec3 b) {
    return checked(a.x*b.x + a.y*b.y + a.z*b.z, "vector.dot");
}
Vec3 cross(Vec3 a, Vec3 b) {
    return checked({a.y*b.z-a.z*b.y, a.z*b.x-a.x*b.z, a.x*b.y-a.y*b.x}, "vector.cross");
}
Vec3 unit(Vec3 v) { return normalized(v, "vector.length"); }

Quaternion::Quaternion(double x, double y, double z, double w)
    : values_{checked(x, "rotation.x"), checked(y, "rotation.y"),
              checked(z, "rotation.z"), checked(w, "rotation.w")} {
    // 先縮到 [-1,1]，避免平方造成上下溢。
    const auto m = std::max({std::abs(x), std::abs(y), std::abs(z), std::abs(w)});
    if (m == 0) throw std::invalid_argument("rotation.length");
    double length2 = 0;
    for (double& v : values_) {
        v /= m;
        length2 += v*v;
    }
    double length = std::sqrt(length2);
    for (int i : {3,0,1,2}) {
        if (values_[i] == 0) continue;
        if (values_[i] < 0) length = -length;
        break;
    }
    for (double& v : values_) v = checked(v/length, "rotation");
}

Quaternion Quaternion::axis_angle(Vec3 axis, double radians) {
    const auto half = checked(radians, "rotation.radians") / 2;
    const auto v = normalized(axis, "rotation.axis") * std::sin(half);
    return {v.x, v.y, v.z, std::cos(half)};
}

Quaternion Quaternion::operator*(const Quaternion& local) const {
    const auto [x,y,z,w] = values_;
    const auto [a,b,c,d] = local.values_;
    return {w*a+x*d+y*c-z*b, w*b-x*c+y*d+z*a, w*c+x*b-y*a+z*d, w*d-x*a-y*b-z*c};
}

Affine::Affine(const Rows& rows) : rows_(rows) {
    for (int i = 0; i < 4; ++i)
        for (int j = 0; j < 4; ++j) {
            auto& n = rows_[i][j];
            if (!std::isfinite(n) || (i == 3 && n != (j == 3 ? 1 : 0)))
                throw std::invalid_argument("transform[" + std::to_string(i) + "][" + std::to_string(j) + "]");
            if (n == 0) n = 0;
        }
}

Affine Affine::trs(Vec3 t, Quaternion r, Vec3 s) {
    const auto [x,y,z,w] = r.xyzw();
    t = checked(t, "transform.translation");
    s = checked(s, "transform.scale");
    return Affine(Rows{{
        {(1-2*(y*y+z*z))*s.x, 2*(x*y-w*z)*s.y, 2*(x*z+w*y)*s.z, t.x},
        {2*(x*y+w*z)*s.x, (1-2*(x*x+z*z))*s.y, 2*(y*z-w*x)*s.z, t.y},
        {2*(x*z-w*y)*s.x, 2*(y*z+w*x)*s.y, (1-2*(x*x+y*y))*s.z, t.z},
        {0,0,0,1}
    }});
}

Affine Affine::operator*(const Affine& local) const {
    Rows out{};
    for (int i = 0; i < 4; ++i)
        for (int j = 0; j < 4; ++j)
            for (int k = 0; k < 4; ++k)
                out[i][j] += rows_[i][k] * local.rows_[k][j];
    return Affine(out);
}

Vec3 Affine::direction(Vec3 d) const {
    d = checked(d, "direction");
    const auto apply = [&](const auto& row) { return dot({row[0],row[1],row[2]}, d); };
    return {apply(rows_[0]), apply(rows_[1]), apply(rows_[2])};
}

Point3 Affine::point(Point3 p) const {
    const auto v = direction(checked({p.x,p.y,p.z}, "point")) +
                   Vec3{rows_[0][3],rows_[1][3],rows_[2][3]};
    return {v.x,v.y,v.z};
}

Normal3 Affine::normal(Normal3 n) const {
    const auto inv = inverse();
    const auto v = checked({n.x,n.y,n.z}, "normal");
    const auto column = [&](int i) {
        return dot({inv.rows_[0][i], inv.rows_[1][i], inv.rows_[2][i]}, v);
    };
    const auto u = normalized({column(0),column(1),column(2)}, "normal.length");
    return {u.x,u.y,u.z};
}

Affine Affine::inverse() const {
    Rows a = rows_, inv = trs().rows_;
    for (int k = 0; k < 3; ++k) {
        int pivot = k;
        for (int i = k+1; i < 3; ++i)
            if (std::abs(a[i][k]) > std::abs(a[pivot][k])) pivot = i;
        if (a[pivot][k] == 0) throw std::invalid_argument("transform.singular");
        std::swap(a[pivot], a[k]);
        std::swap(inv[pivot], inv[k]);
        const double d = a[k][k];
        for (int j = 0; j < 4; ++j) {
            a[k][j] /= d;
            inv[k][j] /= d;
        }
        for (int i = 0; i < 3; ++i) {
            if (i == k) continue;
            const double s = a[i][k];
            for (int j = 0; j < 4; ++j) {
                a[i][j] -= s*a[k][j];
                inv[i][j] -= s*inv[k][j];
            }
        }
    }
    for (int i = 0; i < 3; ++i) inv[i][3] = -a[i][3];
    return Affine(inv);
}

Aabb Affine::bounds(Aabb box) const {
    const auto [lo, hi] = box;
    if (lo.x > hi.x || lo.y > hi.y || lo.z > hi.z) throw std::invalid_argument("bounds.order");
    Aabb out{point(lo), point(lo)};
    for (int i = 1; i < 8; ++i) {
        const auto p = point({i&1 ? hi.x : lo.x, i&2 ? hi.y : lo.y, i&4 ? hi.z : lo.z});
        auto& a = out.lower;
        auto& b = out.upper;
        a = {std::min(a.x,p.x), std::min(a.y,p.y), std::min(a.z,p.z)};
        b = {std::max(b.x,p.x), std::max(b.y,p.y), std::max(b.z,p.z)};
    }
    return out;
}

WorldPoint WorldOrigin::canonical(WorldPoint point) const {
    if (checked(cell_size_m, "origin.cell_size_m") <= 0)
        throw std::invalid_argument("origin.cell_size_m");
    for (int i = 0; i < 3; ++i) {
        auto& offset = point.offset_m[i];
        offset = checked(offset, "origin.offset_m");
        if (offset >= 0 && offset < cell_size_m) continue;
        auto& index = point.cell[i];
        auto remainder = std::fmod(offset, cell_size_m);
        auto cells = std::round((offset - remainder) / cell_size_m);
        if (remainder < 0) {
            remainder += cell_size_m;
            --cells;
            // 由格外負方向靠近邊界時保持半開區間。
            if (remainder == cell_size_m) remainder = std::nextafter(cell_size_m, 0.);
        }
        if (cells < -0x1p63 || cells >= 0x1p63) throw std::overflow_error("origin.cell");
        const auto shift = static_cast<std::int64_t>(cells);
        if ((shift > 0 && index > INT64_MAX - shift) ||
            (shift < 0 && index < INT64_MIN - shift)) throw std::overflow_error("origin.cell");
        index += shift;
        offset = remainder == 0 ? 0 : remainder;
    }
    return point;
}

WorldPoint WorldOrigin::moved(WorldPoint point, Vec3 d) const {
    point.offset_m[0] += d.x;
    point.offset_m[1] += d.y;
    point.offset_m[2] += d.z;
    return canonical(point);
}

Point3 WorldOrigin::relative(WorldPoint point) const {
    const auto from = canonical(position);
    const auto to = canonical(point);
    const auto distance = [&](int i) {
        // 無號相減可表達從 INT64_MIN 到 INT64_MAX 的跨格距離，並保留遠方相鄰格的低位。
        const auto a = static_cast<std::uint64_t>(from.cell[i]);
        const auto b = static_cast<std::uint64_t>(to.cell[i]);
        const auto delta = to.cell[i] >= from.cell[i] ? double(b-a) : -double(a-b);
        return checked(std::fma(delta, cell_size_m, to.offset_m[i]-from.offset_m[i]), "origin.relative");
    };
    return {distance(0),distance(1),distance(2)};
}

void WorldOrigin::rebase(WorldPoint new_origin) {
    const auto next = canonical(new_origin);
    if (next == position) return;
    if (generation == UINT64_MAX) throw std::overflow_error("origin.generation");
    position = next;
    ++generation;
}

nlohmann::json origin_snapshot(const WorldOrigin& origin) {
    const auto point = origin.canonical(origin.position);
    return {{"cell_size_m", origin.cell_size_m}, {"cell", point.cell},
            {"offset_m", point.offset_m}, {"generation", origin.generation}};
}

WorldOrigin read_origin(const nlohmann::json& data) {
    using J = nlohmann::json;
    const auto field = [&](const char* name) -> const J& {
        if (!data.contains(name)) throw std::invalid_argument(std::string("origin.") + name);
        return data.at(name);
    };
    const auto& length = field("cell_size_m");
    const auto& cell = field("cell");
    const auto& offset = field("offset_m");
    const auto& generation = field("generation");
    if (!length.is_number()) throw std::invalid_argument("origin.cell_size_m");
    if (!cell.is_array() || cell.size() != 3) throw std::invalid_argument("origin.cell");
    if (!offset.is_array() || offset.size() != 3) throw std::invalid_argument("origin.offset_m");
    if (!generation.is_number_integer() ||
        (!generation.is_number_unsigned() && generation.get<std::int64_t>() < 0))
        throw std::invalid_argument("origin.generation");
    WorldOrigin origin;
    origin.cell_size_m = checked(length.get<double>(), "origin.cell_size_m");
    if (origin.cell_size_m <= 0) throw std::invalid_argument("origin.cell_size_m");
    origin.generation = generation.get<std::uint64_t>();
    for (int i = 0; i < 3; ++i) {
        if (!cell[i].is_number_integer() ||
            (cell[i].is_number_unsigned() && cell[i].get<std::uint64_t>() > std::uint64_t(INT64_MAX)))
            throw std::invalid_argument("origin.cell[" + std::to_string(i) + "]");
        if (!offset[i].is_number())
            throw std::invalid_argument("origin.offset_m[" + std::to_string(i) + "]");
        origin.position.cell[i] = cell[i].get<std::int64_t>();
        const auto metres = checked(offset[i].get<double>(), "origin.offset_m");
        if (metres < 0 || metres >= origin.cell_size_m)
            throw std::invalid_argument("origin.offset_m");
        origin.position.offset_m[i] = metres;
    }
    return origin;
}

} // namespace b3d
