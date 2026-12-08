#include <algorithm>
#include <chrono>
#include <cstdint>
#include <filesystem>
#include <fstream>
#include <iomanip>
#include <iostream>
#include <sstream>
#include <stdexcept>
#include <string>
#include <vector>

namespace {

constexpr uint64_t kLayoutMagic = 0x484C41594F555431ULL;
constexpr uint64_t kTraceMagic = 0x4854524143453130ULL;

struct TraceExpansionHeader {
    uint32_t query_id;
    uint32_t node_a;
    uint16_t count;
    uint16_t reserved;
};

struct TraceAccessItem {
    uint32_t neighbor_id;
    uint16_t replica_slot;
    uint16_t reserved;
};

struct LayoutData {
    uint64_t total_nodes = 0;
    uint32_t code_size = 0;
    uint32_t max_degree = 0;
    uint32_t graph_stride = 0;
    std::vector<uint64_t> main_vaddr;
    std::vector<uint32_t> degree;
};

struct TraceData {
    struct ExpansionRef {
        uint32_t query_id = 0;
        uint32_t node_a = 0;
        uint32_t offset = 0;
        uint16_t count = 0;
    };
    std::vector<ExpansionRef> expansions;
    std::vector<TraceAccessItem> items;
};

LayoutData
load_layout(const std::string& path) {
    std::ifstream fin(path, std::ios::binary);
    if (!fin) {
        throw std::runtime_error("Cannot open layout file: " + path);
    }
    uint64_t magic = 0;
    uint32_t reserved = 0;
    LayoutData out;
    fin.read(reinterpret_cast<char*>(&magic), sizeof(magic));
    fin.read(reinterpret_cast<char*>(&out.total_nodes), sizeof(out.total_nodes));
    fin.read(reinterpret_cast<char*>(&out.code_size), sizeof(out.code_size));
    fin.read(reinterpret_cast<char*>(&out.max_degree), sizeof(out.max_degree));
    fin.read(reinterpret_cast<char*>(&out.graph_stride), sizeof(out.graph_stride));
    fin.read(reinterpret_cast<char*>(&reserved), sizeof(reserved));
    if (!fin || magic != kLayoutMagic) {
        throw std::runtime_error("Invalid layout header in: " + path);
    }
    out.main_vaddr.resize(out.total_nodes);
    out.degree.resize(out.total_nodes);
    fin.read(reinterpret_cast<char*>(out.main_vaddr.data()),
             static_cast<std::streamsize>(out.total_nodes * sizeof(uint64_t)));
    fin.read(reinterpret_cast<char*>(out.degree.data()),
             static_cast<std::streamsize>(out.total_nodes * sizeof(uint32_t)));
    if (!fin) {
        throw std::runtime_error("Truncated layout file: " + path);
    }
    return out;
}

TraceData
load_trace(const std::string& path) {
    std::ifstream fin(path, std::ios::binary);
    if (!fin) {
        throw std::runtime_error("Cannot open trace file: " + path);
    }
    uint64_t magic = 0;
    uint64_t num_records = 0;
    fin.read(reinterpret_cast<char*>(&magic), sizeof(magic));
    fin.read(reinterpret_cast<char*>(&num_records), sizeof(num_records));
    if (!fin || magic != kTraceMagic) {
        throw std::runtime_error("Invalid trace header in: " + path);
    }
    TraceData out;
    out.expansions.reserve(num_records);
    out.items.reserve(num_records * 16);
    std::vector<TraceAccessItem> buf;
    for (uint64_t i = 0; i < num_records; ++i) {
        TraceExpansionHeader hdr{};
        fin.read(reinterpret_cast<char*>(&hdr), sizeof(hdr));
        if (!fin) {
            throw std::runtime_error("Truncated trace header record");
        }
        buf.resize(hdr.count);
        if (hdr.count > 0) {
            fin.read(reinterpret_cast<char*>(buf.data()),
                     static_cast<std::streamsize>(hdr.count * sizeof(TraceAccessItem)));
            if (!fin) {
                throw std::runtime_error("Truncated trace item payload");
            }
        }
        const auto off = static_cast<uint32_t>(out.items.size());
        out.items.insert(out.items.end(), buf.begin(), buf.end());
        out.expansions.push_back(TraceData::ExpansionRef{hdr.query_id, hdr.node_a, off, hdr.count});
    }
    return out;
}

inline uint64_t
slot_bytes_of(uint32_t deg, uint32_t code_size, uint32_t align) {
    const uint64_t raw = static_cast<uint64_t>(deg) * static_cast<uint64_t>(code_size);
    return ((raw + align - 1) / align) * align;
}

std::vector<uint8_t>
greedy_select(const LayoutData& layout,
              const std::vector<double>& numer,
              uint32_t align,
              uint64_t budget_bytes) {
    const uint64_t n = layout.total_nodes;
    struct Cand {
        double density;
        double raw;
        uint64_t cost;
        uint64_t id;
    };
    std::vector<Cand> cands;
    cands.reserve(n);
    for (uint64_t id = 0; id < n; ++id) {
        if (numer[id] <= 0.0 || layout.degree[id] == 0) {
            continue;
        }
        const uint64_t cost = slot_bytes_of(layout.degree[id], layout.code_size, align);
        if (cost == 0) {
            continue;
        }
        cands.push_back(Cand{numer[id] / static_cast<double>(cost), numer[id], cost, id});
    }
    std::sort(cands.begin(), cands.end(), [](const Cand& a, const Cand& b) {
        if (a.density != b.density) {
            return a.density > b.density;
        }
        if (a.raw != b.raw) {
            return a.raw > b.raw;
        }
        return a.id < b.id;
    });
    std::vector<uint8_t> sel(n, 0);
    uint64_t used = 0;
    for (const auto& c : cands) {
        if (budget_bytes > 0 && used + c.cost > budget_bytes) {
            continue;
        }
        sel[c.id] = 1;
        used += c.cost;
    }
    return sel;
}

double
jaccard_mask(const std::vector<uint8_t>& a, const std::vector<uint8_t>& b) {
    uint64_t inter = 0;
    uint64_t uni = 0;
    for (size_t i = 0; i < a.size(); ++i) {
        const bool va = a[i] != 0;
        const bool vb = b[i] != 0;
        if (va && vb) {
            inter++;
        }
        if (va || vb) {
            uni++;
        }
    }
    return uni > 0 ? static_cast<double>(inter) / static_cast<double>(uni) : 1.0;
}

struct TraceScoreBundle {
    std::vector<uint64_t> freq;
    std::vector<double> freq_d;
    std::vector<double> m2_t0;
    std::vector<double> m2_t512;
    std::vector<double> m2_t4096;
    uint64_t num_expansions = 0;
    uint64_t num_cmps = 0;
    uint64_t num_pairs = 0;
    uint64_t jumps_gt_0 = 0;
    uint64_t jumps_gt_512 = 0;
    uint64_t jumps_gt_4096 = 0;
};

TraceScoreBundle
score_trace(const LayoutData& layout, const TraceData& trace, uint32_t max_queries) {
    const uint64_t n = layout.total_nodes;
    const uint64_t cs = layout.code_size;
    TraceScoreBundle b;
    b.freq.assign(n, 0);
    b.freq_d.assign(n, 0.0);
    b.m2_t0.assign(n, 0.0);
    b.m2_t512.assign(n, 0.0);
    b.m2_t4096.assign(n, 0.0);

    for (const auto& exp : trace.expansions) {
        if (max_queries > 0 && exp.query_id >= max_queries) {
            continue;
        }
        if (exp.node_a >= n) {
            continue;  // skip entry-point bootstrap record (0xFFFFFFFFU)
        }
        b.num_expansions++;
        b.num_cmps += exp.count;
        b.freq[exp.node_a] += exp.count;
        b.freq_d[exp.node_a] += static_cast<double>(exp.count);

        for (uint16_t j = 1; j < exp.count; ++j) {
            const uint32_t u_prev = trace.items[exp.offset + j - 1].neighbor_id;
            const uint32_t u_cur = trace.items[exp.offset + j].neighbor_id;
            if (u_prev >= n || u_cur >= n) {
                continue;
            }
            const uint64_t p_prev = layout.main_vaddr[u_prev];
            const uint64_t p_cur = layout.main_vaddr[u_cur];
            const uint64_t dist = (p_cur > p_prev) ? (p_cur - p_prev) : (p_prev - p_cur);
            const uint64_t gap = (dist > cs) ? (dist - cs) : 0ULL;
            b.num_pairs++;
            if (gap > 0ULL) {
                b.jumps_gt_0++;
                b.m2_t0[exp.node_a] += 1.0;
            }
            if (gap > 512ULL) {
                b.jumps_gt_512++;
                b.m2_t512[exp.node_a] += 1.0;
            }
            if (gap > 4096ULL) {
                b.jumps_gt_4096++;
                b.m2_t4096[exp.node_a] += 1.0;
            }
        }
    }
    return b;
}

template <class T>
void
write_vec(const std::string& path, const std::vector<T>& v) {
    std::ofstream fout(path, std::ios::binary | std::ios::trunc);
    if (!fout) {
        throw std::runtime_error("Cannot open for write: " + path);
    }
    fout.write(reinterpret_cast<const char*>(v.data()),
               static_cast<std::streamsize>(v.size() * sizeof(T)));
    if (!fout) {
        throw std::runtime_error("Failed writing: " + path);
    }
}

}  // namespace

int
main(int argc, char** argv) try {
    std::string trace_prefix;
    std::string out_dir;
    uint32_t align = 64;
    std::string check_budgets_mib = "8,16,32";
    for (int i = 1; i < argc; ++i) {
        const std::string arg = argv[i];
        auto next = [&](const char* name) -> std::string {
            if (i + 1 >= argc) {
                throw std::runtime_error(std::string("Missing value for ") + name);
            }
            return argv[++i];
        };
        if (arg == "--trace-prefix") trace_prefix = next("--trace-prefix");
        else if (arg == "--out-dir") out_dir = next("--out-dir");
        else if (arg == "--align") align = static_cast<uint32_t>(std::stoul(next("--align")));
        else if (arg == "--check-budgets-mib") check_budgets_mib = next("--check-budgets-mib");
        else throw std::runtime_error("Unknown argument: " + arg);
    }
    if (trace_prefix.empty() || out_dir.empty()) {
        throw std::runtime_error("Usage: score_replicas --trace-prefix PREFIX --out-dir DIR");
    }

    const LayoutData layout = load_layout(trace_prefix + ".layout.bin");
    const TraceData trace = load_trace(trace_prefix + ".trace.bin");
    const TraceScoreBundle full = score_trace(layout, trace, 0);
    const TraceScoreBundle half = score_trace(layout, trace, 500);

    std::filesystem::create_directories(out_dir);
    write_vec(out_dir + "/sample_freq.bin", full.freq);
    write_vec(out_dir + "/m2_T0.bin", full.m2_t0);
    write_vec(out_dir + "/m2_T512.bin", full.m2_t512);
    write_vec(out_dir + "/m2_T4096.bin", full.m2_t4096);

    auto count_nz = [](const auto& v) {
        uint64_t c = 0;
        for (const auto& x : v) {
            if (x > 0) {
                c++;
            }
        }
        return c;
    };

    std::cout << std::fixed << std::setprecision(4);
    std::cout << "[score] nodes=" << layout.total_nodes
              << " expansions=" << full.num_expansions
              << " filtered_cmps=" << full.num_cmps
              << " intra_exp_pairs=" << full.num_pairs << "\n";
    std::cout << "[score] trace jumps: >0B=" << (100.0 * full.jumps_gt_0 / std::max<uint64_t>(1, full.num_pairs)) << "%"
              << " | >512B=" << (100.0 * full.jumps_gt_512 / std::max<uint64_t>(1, full.num_pairs)) << "%"
              << " | >4096B=" << (100.0 * full.jumps_gt_4096 / std::max<uint64_t>(1, full.num_pairs)) << "%\n";
    std::cout << "[score] nonzero nodes: freq=" << count_nz(full.freq)
              << " | m2_T0=" << count_nz(full.m2_t0)
              << " | m2_T512=" << count_nz(full.m2_t512)
              << " | m2_T4096=" << count_nz(full.m2_t4096) << "\n";

    std::stringstream ss(check_budgets_mib);
    std::string tok;
    while (std::getline(ss, tok, ',')) {
        if (tok.empty()) {
            continue;
        }
        const uint64_t mb = std::stoull(tok);
        const uint64_t bytes = mb * 1024ULL * 1024ULL;
        const auto s_freq_full = greedy_select(layout, full.freq_d, align, bytes);
        const auto s_freq_half = greedy_select(layout, half.freq_d, align, bytes);
        const auto s_m2_t0 = greedy_select(layout, full.m2_t0, align, bytes);
        const auto s_m2_t512 = greedy_select(layout, full.m2_t512, align, bytes);
        const auto s_m2_t4096_full = greedy_select(layout, full.m2_t4096, align, bytes);
        const auto s_m2_t4096_half = greedy_select(layout, half.m2_t4096, align, bytes);
        std::cout << "[budget=" << mb << "MiB] "
                  << "stab_500v1000(freq)=" << jaccard_mask(s_freq_half, s_freq_full)
                  << " | stab_500v1000(m2_4096)=" << jaccard_mask(s_m2_t4096_half, s_m2_t4096_full)
                  << " | overlap(freq,m2_T0)=" << jaccard_mask(s_freq_full, s_m2_t0)
                  << " | overlap(freq,m2_T512)=" << jaccard_mask(s_freq_full, s_m2_t512)
                  << " | overlap(freq,m2_T4096)=" << jaccard_mask(s_freq_full, s_m2_t4096_full)
                  << "\n";
    }
    return 0;
} catch (const std::exception& e) {
    std::cerr << "Error: " << e.what() << "\n";
    return 1;
}
