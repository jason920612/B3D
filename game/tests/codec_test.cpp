#include "codec.hpp"

#include <iostream>
#include <limits>

namespace {
using namespace b3d;

void require(bool ok, const char* what) {
    if (!ok) throw std::runtime_error(what);
}

template<class Run>
J rejected(Run run, std::string_view reason) {
    try {
        run();
    } catch (const Error& e) {
        require(e.code == "EXECUTION_FAILED" && e.details.at("reason").get<std::string>() == reason &&
                e.details.contains("offset"), e.what());
        return e.details;
    }
    throw std::runtime_error("Invalid block accepted");
}

// 只改測試副本。重算摘要以直接驗證內容檢查分支。
void seal(std::string& block) {
    block.resize(block.size() - 64);
    block += sha256(block);
}

void check() {
    const J state = {
        {"tick", 60}, {"counter", INT64_MIN}, {"seed", UINT64_MAX},
        {"world_id", "燈塔"}, {"step", {{"numerator", 1}, {"denominator", 60}}},
        {"events", J::array({nullptr, false, true, -2, 1.25, std::string("a\0b", 3)})},
        {"$b3d.raw.1234", "ff0001a5"}, {"future", {{"欄位", "🚗"}}}
    };
    auto schema = registry();
    require(schema["properties"]["tick"]["id"] == 1, "Field ID");
    require(schema["properties"]["counter"]["minimum"] == INT64_MIN, "Counter range");
    const auto original = encode(state);
    auto decoded = decode(original);
    require(decoded == state && encode(decoded) == original, "Lossless round trip");
    require(decoded.at("seed").get<Tick>() == UINT64_MAX, "Unsigned range");
    require(encode({{"v", -0.0}}) == encode({{"v", 0.0}}), "Signed zero");

    J failures = J::array();
    failures.push_back(rejected([&] { decode(original.substr(0, 12)); }, "truncated"));
    failures.push_back(rejected([&] { decode(original.substr(0, original.size() - 1)); }, "length"));
    auto damaged = original;
    damaged[30] ^= 1;
    failures.push_back(rejected([&] { decode(damaged); }, "digest"));

    auto next = encode({{"$b3d.raw.1234", "ff0001a5"}});
    require(static_cast<unsigned char>(next[20]) == 0xd2 && next[21] == 4, "Little endian");
    next[23] = static_cast<char>(0x80);
    seal(next);
    auto err = rejected([&] { decode(next); }, "unknown_required");
    require(err.at("field_id") == 1234 && err.at("offset") == 20, "Unknown field location");
    failures.push_back(err);

    auto bad_count = encode({{"events", J::array()}});
    bad_count[32] = 0x7f;
    seal(bad_count);
    failures.push_back(rejected([&] { decode(bad_count); }, "count_limit"));
    auto overflow = encode({{"tick", 1}});
    overflow[27] = 0x7f;
    seal(overflow);
    failures.push_back(rejected([&] { decode(overflow); }, "truncated"));
    rejected([] { encode({{"tick", -1}}); }, "field_type_or_range");
    rejected([] { encode({{"counter", UINT64_MAX}}); }, "field_type_or_range");
    rejected([] { encode({{"v", std::numeric_limits<double>::infinity()}}); }, "nonfinite");
    rejected([] { encode({{"world_id", std::string("\xc0\xaf")}}); }, "utf8");
    rejected([] { encode({{"$b3d.raw.1", "aa"}}); }, "reserved_field");
    J deep = J::array();
    for (int i = 0; i < 65; ++i) deep = J::array({deep});
    rejected([&] { encode({{"events", deep}}); }, "node_or_depth_limit");

    // 舊版 19 號欄位的 60 Hz 轉為 1/60 秒，保留舊位元組。
    auto legacy = encode({{"$b3d.raw.21", "3c00000000000000"}});
    legacy[12] = 1;
    legacy[20] = 19;
    seal(legacy);
    const auto before = legacy;
    auto upgraded = decode(legacy);
    require(upgraded.at("step") == state.at("step") && legacy == before, "Migration");
    require(decode(original) == state, "Original intact");
    std::cout << J{{"case","M06-A06"},{"part","codec"},{"digest",sha256(original)},
                   {"bytes",original.size()},{"original_verified",true},
                   {"optional_payload",decoded.at("$b3d.raw.1234")},
                   {"migrated_step",upgraded.at("step")},{"rejections",failures}}.dump() << '\n';
}
} // namespace

int main() {
    try {
        check();
        return 0;
    } catch (const std::exception& e) {
        std::cerr << e.what() << '\n';
        return 1;
    }
}
