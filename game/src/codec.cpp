#include "codec.hpp"

#include <algorithm>
#include <bit>
#include <charconv>
#include <cmath>
#include <limits>

namespace b3d {
namespace {
using U32 = std::uint32_t;
using U64 = std::uint64_t;

// B3DS + u32 格式版、型別 ID、型別版、負載位元組數 + 負載 + 64 字元 SHA-256。
// 負載為連續 (欄位 ID | 必要位元、位元組數、值)。0 號欄位保存具名擴充。
constexpr U32 format = 1, snapshot_type = 1, revision = 2;
constexpr U32 required = 0x80000000u;
constexpr std::size_t header_size = 20, digest_size = 64;
constexpr unsigned max_depth = 64;
constexpr U32 max_nodes = 1'000'000;
constexpr std::string_view opaque_prefix = "$b3d.raw.";

// 數值 ID 是儲存契約。型別版 1 用欄位 19 保存整數頻率，遷移後保留其 ID。
enum class Kind : unsigned char {
    null_value = 0, boolean = 1, u64 = 2, i64 = 3, f64 = 4,
    text = 5, object = 6, array = 7
};
struct Field {
    U32 id;
    const char* name;
    Kind kind;
    const char* unit = "";
    bool replay = true;
    bool replicate = false;
};
constexpr Field fields[] = {
    {1, "tick", Kind::u64, "tick", true, true},
    {2, "counter", Kind::i64, "count", true, true},
    {3, "seed", Kind::u64},
    {4, "rng", Kind::u64},
    {5, "step", Kind::object, "s/tick"},
    {6, "entity_id", Kind::text, "", true, true},
    {7, "event_cursor", Kind::u64},
    {8, "input_cursor", Kind::u64},
    {9, "seen", Kind::object},
    {10, "origin", Kind::object, "m", true, true},
    {11, "module_lock", Kind::object},
    {12, "inputs", Kind::array},
    {13, "events", Kind::array},
    {14, "instance_id", Kind::text, "", false},
    {15, "world_id", Kind::text, "", false},
    {16, "generation", Kind::u64, "", false},
    {17, "revision", Kind::text, "", false},
    {18, "status", Kind::text, "", false},
    {20, "module_switches", Kind::array}
};
constexpr U32 old_hz = 19;

[[noreturn]] void fail(std::string_view reason, std::size_t offset, U32 id = 0) {
    throw Error("EXECUTION_FAILED", "Invalid snapshot: " + std::string(reason),
                {{"reason",reason},{"offset",offset},{"field_id",id}});
}

void check_field(const Field& field, const J& value, std::size_t offset) {
    bool valid = false;
    switch (field.kind) {
    case Kind::u64:
        valid = value.is_number_unsigned() ||
            (value.is_number_integer() && value.get<std::int64_t>() >= 0);
        break;
    case Kind::i64:
        valid = value.is_number_integer() &&
            (!value.is_number_unsigned() || value.get<U64>() <= INT64_MAX);
        break;
    case Kind::object: valid = value.is_object(); break;
    case Kind::array: valid = value.is_array(); break;
    case Kind::text: valid = value.is_string() && !value.get_ref<const std::string&>().empty(); break;
    default: break;
    }
    if (!valid) fail("field_type_or_range", offset, field.id);
}

bool valid_utf8(std::string_view bytes) {
    if (std::all_of(bytes.begin(), bytes.end(), [](unsigned char c) { return c < 128; }))
        return true;
    // 使用與 CLI 同一份 UTF-8 驗證器，包含代理區與過長編碼。
    try {
        auto checked = J(bytes).dump();
        return !checked.empty();
    } catch (const J::type_error&) {
        return false;
    }
}

struct Budget {
    U32 nodes = max_nodes;
    void enter(unsigned depth, std::size_t at) {
        if (depth > max_depth || nodes == 0) fail("node_or_depth_limit", at);
        --nodes;
    }
};

struct Writer : Budget {
    std::string bytes;

    void space(std::size_t size) const {
        if (size > max_block_bytes - bytes.size())
            throw Error("RESOURCE_EXHAUSTED", "Snapshot block too large", {{"limit",max_block_bytes}});
    }
    void append(std::string_view s) {
        space(s.size());
        bytes.append(s);
    }
    void byte(unsigned char n) {
        space(1);
        bytes.push_back(static_cast<char>(n));
    }
    void word(U64 n, unsigned size = 4) {
        for (unsigned i = 0; i < size; ++i)
            byte(static_cast<unsigned char>(n >> (8 * i)));
    }
    void finish_length(std::size_t at) {
        const auto n = bytes.size() - at - 4;
        for (unsigned i = 0; i < 4; ++i)
            bytes[at + i] = static_cast<char>((n >> (8 * i)) & 255);
    }
    void text(std::string_view s) {
        space(s.size());
        if (!valid_utf8(s)) fail("utf8", bytes.size());
        word(s.size());
        append(s);
    }
    void value(const J& v, unsigned depth = 0) {
        enter(depth, bytes.size());
        auto tag = [this](Kind kind) { byte(static_cast<unsigned char>(kind)); };
        if (v.is_null()) {
            tag(Kind::null_value);
        } else if (v.is_boolean()) {
            tag(Kind::boolean);
            byte(v.get<bool>() ? 1 : 0);
        } else if (v.is_number_unsigned()) {
            tag(Kind::u64);
            word(v.get<U64>(), 8);
        } else if (v.is_number_integer()) {
            tag(Kind::i64);
            word(std::bit_cast<U64>(v.get<std::int64_t>()), 8);
        } else if (v.is_number_float()) {
            const auto x = v.get<double>();
            if (!std::isfinite(x)) fail("nonfinite", bytes.size());
            tag(Kind::f64);
            word(std::bit_cast<U64>(x == 0 ? 0.0 : x), 8);
        } else if (v.is_string()) {
            tag(Kind::text);
            text(v.get_ref<const std::string&>());
        } else if (v.is_object() || v.is_array()) {
            if (v.size() > nodes) fail("count_limit", bytes.size());
            tag(v.is_array() ? Kind::array : Kind::object);
            word(v.size());
            for (auto i = v.begin(); i != v.end(); ++i) {
                if (v.is_object()) text(i.key());
                value(*i, depth + 1);
            }
        } else {
            fail("unsupported_kind", bytes.size());
        }
    }
    void field(U32 id, const J& v) {
        word(id);
        auto at = bytes.size();
        word(0);
        value(v);
        finish_length(at);
    }
};

struct Reader {
    std::string_view data;
    std::size_t offset;
    Budget& budget;

    std::string_view take(std::size_t n) {
        if (n > data.size()) fail("truncated", offset);
        const auto part = data.substr(0, n);
        data.remove_prefix(n);
        offset += n;
        return part;
    }
    U64 word(unsigned n) {
        U64 v = 0;
        for (unsigned i = 0; i < n; ++i)
            v |= static_cast<U64>(static_cast<unsigned char>(take(1)[0])) << (8 * i);
        return v;
    }
    U32 u32() { return static_cast<U32>(word(4)); }
    std::string text() {
        auto s = take(u32());
        if (!valid_utf8(s)) fail("utf8", offset - s.size());
        return std::string(s);
    }
    J value(unsigned depth = 0) {
        budget.enter(depth, offset);
        const auto tag = static_cast<Kind>(word(1));
        switch (tag) {
        case Kind::null_value: return nullptr;
        case Kind::boolean: {
            auto bit = word(1);
            if (bit > 1) fail("boolean", offset - 1);
            return bit == 1;
        }
        case Kind::u64: return word(8);
        case Kind::i64: return std::bit_cast<std::int64_t>(word(8));
        case Kind::f64: {
            auto x = std::bit_cast<double>(word(8));
            if (!std::isfinite(x)) fail("nonfinite", offset - 8);
            return x == 0 ? 0.0 : x;
        }
        case Kind::text: return text();
        case Kind::object:
        case Kind::array: {
            const auto n = u32();
            const bool map = tag == Kind::object;
            if (n > budget.nodes || n > data.size() / (map ? 5 : 1))
                fail("count_limit", offset - 4);
            auto result = map ? J::object() : J::array();
            for (U32 i = 0; i < n; ++i) {
                if (map) {
                    auto key = text();
                    if (result.contains(key)) fail("duplicate_key", offset - key.size());
                    result.emplace(std::move(key), value(depth + 1));
                } else {
                    result.push_back(value(depth + 1));
                }
            }
            return result;
        }
        default: fail("unsupported_kind", offset - 1);
        }
    }
};

const Field* by_id(U32 id) {
    for (const auto& f : fields) if (f.id == id) return &f;
    return nullptr;
}
bool known(std::string_view name) {
    for (const auto& f : fields) if (f.name == name) return true;
    return false;
}

// 未知可選欄位的負載不經解釋，側錄成十六進位，供 CLI 匯出再匯入。
std::string hex(std::string_view bytes) {
    constexpr char digits[] = "0123456789abcdef";
    std::string out;
    out.reserve(2 * bytes.size());
    for (unsigned char c : bytes) {
        out.push_back(digits[c >> 4]);
        out.push_back(digits[c & 15]);
    }
    return out;
}
void opaque(Writer& w, std::string_view key, const J& value) {
    key.remove_prefix(opaque_prefix.size());
    U32 id = 0;
    const auto [end, ec] = std::from_chars(key.data(), key.data() + key.size(), id);
    if (ec != std::errc{} || end != key.data() + key.size() || id == 0 ||
        id >= required || id == old_hz || by_id(id) || !value.is_string() || key.front() == '0')
        fail("reserved_field", w.bytes.size(), id);
    const auto& data = value.get_ref<const std::string&>();
    if (data.size() % 2) fail("opaque_hex", w.bytes.size(), id);
    w.enter(0, w.bytes.size());
    w.word(id);
    w.word(data.size() / 2);
    w.space(data.size() / 2);
    for (std::size_t i = 0; i < data.size(); i += 2) {
        unsigned char c = 0;
        auto p = data.data() + i;
        auto [last, status] = std::from_chars(p, p + 2, c, 16);
        if (status != std::errc{} || last != p + 2) fail("opaque_hex", w.bytes.size(), id);
        w.byte(c);
    }
}
} // namespace

std::string encode(const J& state) {
    if (!state.is_object()) fail("object_expected", 0);
    Writer w;
    w.append("B3DS");
    w.word(format);
    w.word(snapshot_type);
    w.word(revision);
    w.word(0);
    for (const auto& f : fields) {
        auto it = state.find(f.name);
        if (it == state.end()) continue;
        check_field(f, *it, w.bytes.size());
        w.field(required | f.id, *it);
    }
    // 先算欄位數，避免在檢查深度與長度之前複製整棵擴充資料。
    std::size_t ext = 0;
    for (const auto& [key, v] : state.items()) {
        if (known(key)) continue;
        if (key.starts_with(opaque_prefix)) opaque(w, key, v);
        else ++ext;
    }
    if (ext) {
        w.enter(0, w.bytes.size());
        if (ext > w.nodes) fail("count_limit", w.bytes.size());
        w.word(0);
        const auto length = w.bytes.size();
        w.word(0);
        w.byte(static_cast<unsigned char>(Kind::object));
        w.word(ext);
        for (const auto& [key, v] : state.items()) {
            if (known(key) || key.starts_with(opaque_prefix)) continue;
            w.text(key);
            w.value(v, 1);
        }
        w.finish_length(length);
    }
    w.finish_length(header_size - 4);
    w.append(sha256(w.bytes));
    return std::move(w.bytes);
}

J decode(std::string_view block) {
    if (block.size() > max_block_bytes)
        throw Error("RESOURCE_EXHAUSTED", "Snapshot block too large", {{"limit",max_block_bytes}});
    if (block.size() < header_size + digest_size) fail("truncated", block.size());
    Budget budget;
    Reader r{block.substr(0, block.size() - digest_size), 0, budget};
    if (r.take(4) != "B3DS") fail("magic", 0);
    if (r.u32() != format) fail("format", 4);
    if (r.u32() != snapshot_type) fail("type", 8);
    auto version = r.u32();
    if (version < 1 || version > revision) fail("revision", 12);
    auto size = r.u32();
    if (size != r.data.size()) fail("length", 16);
    if (sha256(block.substr(0, header_size + size)) != block.substr(header_size + size))
        fail("digest", header_size + size);

    J state = J::object();
    bool has_extensions = false;
    U64 rate = 0;
    while (!r.data.empty()) {
        const auto start = r.offset;
        const auto flags = r.u32(), id = flags & ~required;
        const auto len = r.u32();
        Reader field{r.take(len), start + 8, budget};
        const auto f = by_id(id);
        if (f) {
            if (state.contains(f->name)) fail("duplicate_field", start, id);
            auto v = field.value();
            check_field(*f, v, start);
            state.emplace(f->name, std::move(v));
        } else if (id == 0) {
            if (has_extensions || (flags & required)) fail("extensions", start);
            auto map = field.value();
            if (!map.is_object()) fail("extensions", start);
            for (auto& [name, v] : map.items()) {
                if (known(name) || name.starts_with(opaque_prefix)) fail("reserved_field", start);
                state.emplace(name, std::move(v));
            }
            has_extensions = true;
        } else if (id == old_hz && version == 1) {
            if (rate) fail("duplicate_field", start, id);
            rate = field.word(8);
            if (!rate) fail("invalid_rate", start, id);
        } else {
            if (flags & required) fail("unknown_required", start, id);
            if (id == old_hz) fail("retired_id", start, id);
            budget.enter(0, start);
            auto key = std::string(opaque_prefix) + std::to_string(id);
            if (state.contains(key)) fail("duplicate_field", start, id);
            state.emplace(key, hex(field.take(len)));
        }
        if (!field.data.empty()) fail("trailing_bytes", field.offset, id);
    }

    if (version == 1) {
        if (!rate || state.contains("step")) fail("invalid_rate", header_size, old_hz);
        state["step"] = {{"numerator", 1}, {"denominator", rate}};
        if (decode(encode(state)) != state) fail("migration_verify", header_size, old_hz);
    }
    return state;
}

J registry() {
    J properties = J::object();
    for (const auto& f : fields) {
        J entry = {{"id", f.id}, {"version", f.id == 5 ? 2 : 1}, {"name", f.name},
                   {"unit", f.unit}, {"access", "read"}, {"persistent", true},
                   {"replay", f.replay}, {"replicate", f.replicate}};
        switch (f.kind) {
        case Kind::u64: entry.update({{"type","integer"},{"minimum",0},{"maximum",UINT64_MAX},{"default",0}}); break;
        case Kind::i64: entry.update({{"type","integer"},{"minimum",INT64_MIN},{"maximum",INT64_MAX},{"default",0}}); break;
        case Kind::text: entry.update({{"type","string"},{"minLength",1}}); break;
        case Kind::object: entry.update({{"type","object"},{"default",J::object()}}); break;
        case Kind::array: entry.update({{"type","array"},{"default",J::array()}}); break;
        default: break;
        }
        properties[f.name] = std::move(entry);
    }
    properties["step"]["default"] = {{"numerator",1},{"denominator",60}};
    return {{"name","snapshot"},{"type","object"},{"id",snapshot_type},{"version",revision},
            {"format",format},{"properties",std::move(properties)},{"retired_ids",{old_hz}},
            {"max_bytes",max_block_bytes},{"max_depth",max_depth},{"max_nodes",max_nodes}};
}
} // namespace b3d
