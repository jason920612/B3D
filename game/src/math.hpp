#pragma once

#include <array>
#include <cstdint>
#include <nlohmann/json.hpp>

namespace b3d {

// 右手系、+Z 朝上，長度為公尺，角度用弧度。平移只影響點。
struct Point3 { double x{}, y{}, z{}; };
struct Vec3 { double x{}, y{}, z{}; };
struct Normal3 { double x{}, y{}, z{}; };
struct Aabb { Point3 lower, upper; };

Vec3 operator+(Vec3 a, Vec3 b);
Vec3 operator-(Vec3 a, Vec3 b);
Vec3 operator*(Vec3 a, double factor);
double dot(Vec3 a, Vec3 b);
Vec3 cross(Vec3 a, Vec3 b);
Vec3 unit(Vec3 v);

class Quaternion {
public:
    Quaternion() = default;
    Quaternion(double x, double y, double z, double w);
    static Quaternion axis_angle(Vec3 axis, double radians);
    std::array<double, 4> xyzw() const { return values_; }
    Quaternion operator*(const Quaternion& local) const;

private:
    std::array<double, 4> values_{0, 0, 0, 1};
};

// 矩陣按橫列存放，向量置右。仿射矩陣最後一列固定為 [0,0,0,1]。
class Affine {
public:
    using Rows = std::array<std::array<double, 4>, 4>;
    explicit Affine(const Rows& rows);
    static Affine trs(Vec3 translation = {}, Quaternion rotation = {}, Vec3 scale = {1,1,1});
    const Rows& rows() const { return rows_; }
    Affine operator*(const Affine& local) const;
    Point3 point(Point3 p) const;
    Vec3 direction(Vec3 d) const;
    Normal3 normal(Normal3 n) const;
    Aabb bounds(Aabb box) const;
    Affine inverse() const;

private:
    Rows rows_;
};

using Cell3 = std::array<std::int64_t, 3>;
struct WorldPoint {
    Cell3 cell{};
    std::array<double, 3> offset_m{};
    bool operator==(const WorldPoint&) const = default;
};

// 每一軸落在半開區間 [0, cell_size_m)。換原點只更新參照框架。
struct WorldOrigin {
    double cell_size_m = 256;
    WorldPoint position{};
    std::uint64_t generation = 0;
    WorldPoint canonical(WorldPoint point) const;
    WorldPoint moved(WorldPoint point, Vec3 displacement) const;
    Point3 relative(WorldPoint point) const;
    void rebase(WorldPoint new_origin);
};

nlohmann::json origin_snapshot(const WorldOrigin& origin = {});
WorldOrigin read_origin(const nlohmann::json& data);

} // namespace b3d
