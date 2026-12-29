#include "common.hpp"
#include <algorithm>
#include <array>
#include <cmath>

namespace b3d::effects {
void column_init(J& s);
void volume_init(J& s);
void volume_step(J& s,const J& inputs,Frame& f);
void column_step(J& s, const J& inputs, Frame& f);
namespace {
// A cell is a vertical, constant-section control volume. Coordinates are tank-local.
constexpr double gravity = 9.81;
constexpr double min_volume = 1e-12;

void require_water(bool ok, std::string_view field) {
    if (!ok) throw Error("INVALID_ARGUMENT", "Invalid tank parameter", {{"field", field}});
}

double scalar(const J& j, const char* key, double fallback, double lo, double hi) {
    if (!j.contains(key)) return fallback;
    require_water(j.at(key).is_number(), key);
    double x = j.at(key).get<double>();
    require_water(lo <= x && x <= hi, key);
    return x;
}

int count(const J& j, const char* key, int fallback, int limit) {
    if (!j.contains(key)) return fallback;
    require_water(j.at(key).is_number_integer(), key);
    return static_cast<int>(scalar(j, key, fallback, 1, limit));
}

[[noreturn]] void reject(const J& s, const Frame& f, int i, double residual, const char* reason) {
    throw Error("EXECUTION_FAILED", reason, {{"system_id", s.at("system_id")}, {"tick", f.tick},
        {"cell", i}, {"component", s.at("connected").get<bool>() ? 0 : i},
        {"residual_m3", residual}, {"deficit_m3", std::abs(residual)}});
}

void emit_water(const J& s, Frame& f, const char* kind, J data) {
    data["kind"] = kind;
    data["system_id"] = s.at("system_id");
    data["tick"] = f.tick;
    f.events.push_back(std::move(data));
}

// Vertically guided prismatic float, immersed from its bottom up. The fluid
// drives the float externally. The guide absorbs the stop impulse at the floor.
void integrate_buoy(J& s, Frame& f) {
    const double mass = s.at("buoy_mass_kg"), area = s.at("buoy_area_m2");
    const double height = s.at("buoy_height_m"), rho = s.at("density_kg_m3");
    const double old = s.at("buoy_z_m"), old_v = s.at("buoy_v_m_s");
    const double depth = std::clamp(s.at("level_m").get<double>() - old, 0., height);
    const double lift = rho * gravity * area * depth;
    const double drag = 2 * std::sqrt(mass * rho * gravity * area);
    const double v = (mass * old_v + (lift - mass * gravity) * f.dt) / (mass + drag * f.dt);
    const double z = std::max(0., old + v * f.dt);
    s["buoy_z_m"] = z;
    s["buoy_v_m_s"] = z == 0 ? 0. : v;
    s["displaced_m3"] = area * depth;
    s["buoy_force_n"] = lift;
    s["external_work_j"] = s.at("external_work_j").get<double>() + lift * (z - old);
    s["drag_loss_j"] = s.at("drag_loss_j").get<double>() + drag * v * (z - old);
    s["stop_impulse_ns"] = z == 0 ? -mass * v : 0.;
    const double threshold = s.at("signal_z_m");
    if (old < threshold && z >= threshold)
        emit_water(s, f, "buoy.rise", {{"buoy_z_m", z}, {"level_m", s.at("level_m")},
                                       {"source_debit_m3", s.at("source_debit_m3")}});
}

struct Balance {
    double before{}, after{}, swept{}, capacity{}, inlet{}, outlet{}, transfer{}, overflow{};
};

void liquid_impl(J& s, const J& inputs, Frame& f) {
    auto& cells = s.at("cells");
    const int n = static_cast<int>(cells.size());
    const double area = s.at("area_m2"), rho = s.at("density_kg_m3");
    const bool sealed = s.at("sealed");
    std::array<Balance, 2> b{};
    for (int i = 0; i < n; ++i) {
        b[i].before = cells[i].at("volume_m3");
        b[i].capacity = cells[i].at("capacity_m3");
    }
    bool open = false;
    if (s.contains("partition_system_id")) {
        for (const auto& event : f.events)
            if (event.value("kind","") == "fracture.break" && event.contains("system_id") &&
                event.at("system_id") == s.at("partition_system_id")) open = true;
    }
    auto& flows = s.at("flows");
    for (const auto& input : inputs) {
        const auto& p = input.at("payload");
        require_water(p.is_object(), "payload");
        if (input.at("kind") == "release") {
            require_water(n == 2 && p.value("anchor", "") == "partition", "anchor");
            open = true;
            continue;
        }
        require_water(input.at("kind") == "flow", "kind");
        require_water(!p.contains("cell") || p.at("cell").is_number_integer(), "cell");
        const int i = static_cast<int>(scalar(p, "cell", 0, 0, n - 1));
        require_water(p.contains("rate_m3_s") || p.contains("pistons"), "flow");
        if (p.contains("pistons")) {
            const auto& pistons = p.at("pistons");
            require_water(sealed && pistons.is_array() && !pistons.empty() && pistons.size() <= 16, "pistons");
            for (const auto& piston : pistons) {
                require_water(piston.is_object() && piston.contains("stroke_m"), "stroke_m");
                b[i].swept += scalar(piston, "area_m2", area, 1e-6, area)
                            * scalar(piston, "stroke_m", 0, -100, 100);
            }
        }
        if (p.contains("rate_m3_s")) {
            if (flows.size() >= 256) throw Error("RESOURCE_EXHAUSTED", "Too many concurrent flows");
            flows.push_back({{"cell", i}, {"rate_m3_s", scalar(p, "rate_m3_s", 0, -1e5, 1e5)},
                             {"remaining", count(p, "duration_ticks", 1, 1000000)}});
        }
    }
    if (open && !s.at("connected").get<bool>()) {
        s["connected"] = true;
        s["components"] = J::array({J::array({0, 1})});
        s["opened_tick"] = f.tick;
        emit_water(s, f, "water.connected", {{"before_m3", {b[0].before, b[1].before}}});
    }
    const bool connected = s.at("connected");
    double source = s.at("source_m3");
    J active = J::array();
    for (auto& flow : flows) {
        const int i = flow.at("cell");
        const double dv = flow.at("rate_m3_s").get<double>() * f.dt;
        if (dv > 0) {
            const double supplied = std::min(source, dv);
            b[i].inlet += supplied;
            source -= supplied;
        } else b[i].outlet -= dv;
        const int left = flow.at("remaining").get<int>() - 1;
        if (left > 0) {
            flow["remaining"] = left;
            active.push_back(std::move(flow));
        }
    }
    flows = std::move(active);
    s["source_m3"] = source;
    double before_energy = 0;
    for (int i = 0; i < n; ++i) {
        auto& c = b[i];
        c.capacity -= c.swept;
        if (c.capacity < min_volume) reject(s, f, i, c.capacity, "Collapsed tank");
        c.outlet = std::min(c.outlet, c.before + c.inlet);
        c.after = c.before + c.inlet - c.outlet;
        before_energy += c.after * c.after;
    }
    if (connected) {
        // Backward Euler for Q = conductance * (h0 - h1); conserve both sides
        // using one signed flux. A saturated pair is constrained by both lids.
        const double k = s.at("conductance_m2_s").get<double>() * f.dt
                       * (.001 / s.at("viscosity_pa_s").get<double>());
        double dv = (b[0].after - b[1].after) * k / (area + 2 * k);
        if (sealed) {
            double lo = b[0].after - b[0].capacity, hi = b[1].capacity - b[1].after;
            if (lo > hi + min_volume) reject(s, f, 0, lo - hi, "Incompatible connected volume");
            dv = std::clamp(dv, lo, std::max(lo, hi));
        }
        b[0].transfer = -dv;
        b[1].transfer = dv;
        b[0].after -= dv;
        b[1].after += dv;
        double head = (b[0].after - b[1].after) / area;
        s["pressure_residual_pa"] = rho * gravity * std::abs(head - dv / k);
        s["head_pa"] = rho * gravity * head;
        double loss = .5 * rho * gravity / area *
            (before_energy - b[0].after*b[0].after - b[1].after*b[1].after);
        s["transfer_energy_change_j"] = -loss;
        if (std::abs(head) < 0.001 && !s.contains("settled_tick")) s["settled_tick"] = f.tick;
    }
    double total = 0, worst = 0, relative = 0, smallest = 0;
    int worst_cell = 0;
    const auto velocity = s.at("velocity_m_s").get<std::array<double, 3>>();
    auto origin = s.at("origin_m").get<std::array<double, 3>>();
    for (int j = 0; j < 3; ++j) origin[j] += velocity[j] * f.dt;
    s["origin_m"] = origin;
    for (int i = 0; i < n; ++i) {
        auto& c = b[i];
        if (c.after > c.capacity) {
            if (sealed && c.after - c.capacity > min_volume)
                reject(s, f, i, c.after - c.capacity, "Incompatible sealed volume");
            if (!sealed) c.overflow = c.after - c.capacity;
            c.after = c.capacity;
        }
        if (c.after != 0 && c.after < min_volume) reject(s, f, i, c.after, "Unresolved liquid volume");
        const double residual = c.after - c.before + c.outlet + c.overflow - c.inlet - c.transfer;
        const double effective = c.after > 0 ? c.after : c.before;
        double fraction = effective > 0 ? std::abs(residual) / effective : 0.;
        if (fraction > 1e-8 || !std::isfinite(residual)) reject(s, f, i, residual, "Tank imbalance");
        if (effective > 0 && (smallest == 0 || effective < smallest)) smallest = effective;
        if (std::abs(residual) > worst) { worst = std::abs(residual); worst_cell = i; }
        relative = std::max(relative, fraction);
        total += c.after;
        s["source_debit_m3"] = s.at("source_debit_m3").get<double>() + c.inlet;
        s["drained_m3"] = s.at("drained_m3").get<double>() + c.outlet;
        s["overflow_m3"] = s.at("overflow_m3").get<double>() + c.overflow;
        double level = c.after / area;
        const int layers = s.at("samples");
        J density = J::array();
        for (int j = 0; j < layers && level > 0; ++j) {
            double z = level * (j + .5) / layers;
            density.push_back({{"z_m", z}, {"rho_kg_m3", rho}, {"pressure_pa", rho * gravity * (level - z)}});
        }
        cells[i] = {{"capacity_m3", c.capacity}, {"volume_m3", c.after}, {"level_m", level},
            {"world_z_m", origin[2] + level}, {"mass_kg", rho * c.after}, {"samples", std::move(density)},
            {"before_m3", c.before}, {"inlet_m3", c.inlet}, {"outlet_m3", c.outlet}, {"overflow_m3", c.overflow},
            {"transfer_m3", c.transfer}, {"swept_m3", c.swept}, {"residual_m3", residual},
            {"surface_speed_m_s", velocity[2] + (c.after - c.before) / (area * f.dt)}};
    }
    s["mass_kg"] = total * rho;
    s["momentum_kg_m_s"] = {total * rho * velocity[0], total * rho * velocity[1], total * rho * velocity[2]};
    s["level_m"] = cells[0].at("level_m");
    s["max_absolute_residual_m3"] = worst;
    s["worst_cell_id"] = worst_cell;
    s["max_relative_residual"] = relative;
    s["min_wet_volume_m3"] = smallest;
    if (s.at("buoy").get<bool>()) integrate_buoy(s, f);
}
} // namespace

void liquid_init(J& s) {
    if(s.value("model","")=="volume3d") return volume_init(s);
    if (s.value("coupling", "one_way") == "two_way") return column_init(s);
    if (s.value("coupling", "one_way") != "one_way" || s.value("ocean", false))
        throw Error("CAPABILITY_UNAVAILABLE", "Unsupported liquid geometry or coupling");
    const double area = scalar(s, "area_m2", 1., 1e-6, 1e5);
    const double height = scalar(s, "height_m", 1., 1e-4, 1e4);
    const double level = scalar(s, "level_m", .2, 0., height);
    require_water(level <= height, "level_m");
    s["area_m2"] = area;
    s["height_m"] = height;
    s["level_m"] = level;
    s["density_kg_m3"] = scalar(s, "density_kg_m3", 1000., 1., 20000.);
    s["viscosity_pa_s"] = scalar(s, "viscosity_pa_s", .001, 1e-6, 1e3);
    s["conductance_m2_s"] = scalar(s, "conductance_m2_s", 1., 1e-5, 1e5);
    s["samples"] = count(s, "samples", 4, 32);
    s["sealed"] = s.value("sealed", false);
    s["connected"] = false;
    s["flows"] = J::array();
    s.erase("opened_tick");
    s.erase("settled_tick");
    s["source_m3"] = scalar(s, "source_m3", 1., 0., 1e8);
    for (const auto key : {"source_debit_m3", "drained_m3", "overflow_m3", "pressure_residual_pa",
                           "external_work_j", "drag_loss_j", "buoy_v_m_s"}) s[key] = 0.;
    s["wall_crossings"] = 0;
    for (const auto key : {"velocity_m_s", "origin_m"}) {
        if (!s.contains(key)) s[key] = {0., 0., 0.};
        require_water(s.at(key).is_array() && s.at(key).size() == 3, key);
        for (const auto& x : s.at(key)) require_water(x.is_number() && std::abs(x.get<double>()) <= 1e7, key);
    }
    s["cells"] = J::array();
    s["components"] = J::array();
    const int n = s.contains("second_level_m") ? 2 : 1;
    if (s.contains("partition_system_id"))
        require_water(n == 2 && s.at("partition_system_id").is_string(), "partition_system_id");
    for (int i = 0; i < n; ++i) {
        const double h = i == 0 ? level : scalar(s, "second_level_m", 0, 0, height);
        s["cells"].push_back({{"volume_m3", area * h}, {"capacity_m3", area * height}, {"level_m", h}});
        s["components"].push_back(J::array({i}));
    }
    s["buoy"] = s.value("buoy", false);
    if (s.at("buoy").get<bool>()) {
        const double a = scalar(s, "buoy_area_m2", std::min(.02, area), 1e-6, area);
        const double h = scalar(s, "buoy_height_m", .2, .001, 100.);
        const double rho = s.at("density_kg_m3");
        const double m = scalar(s, "buoy_mass_kg", rho * a * h / 2, .000001, rho * a * h);
        s["buoy_area_m2"] = a;
        s["buoy_height_m"] = h;
        s["buoy_mass_kg"] = m;
        s["buoy_z_m"] = std::max(0., level - m / (rho * a));
        s["signal_z_m"] = scalar(s, "signal_z_m", .35, 0., 1e4);
    }
}

void liquid_step(J& s, const J& inputs, Frame& f) {
    if(s.value("model","")=="volume3d") return volume_step(s, inputs, f);
    if (s.value("coupling", "one_way") == "two_way") return column_step(s, inputs, f);
    liquid_impl(s, inputs, f);
}
} // namespace b3d::effects
