#include "lru_cache_sim.hpp"

#include <algorithm>
#include <chrono>
#include <cmath>
#include <cstdint>
#include <filesystem>
#include <fstream>
#include <iomanip>
#include <iostream>
#include <limits>
#include <numeric>
#include <sstream>
#include <stdexcept>
#include <string>
#include <vector>

namespace {

using namespace vsag_exp;

constexpr uint64_t kLayoutMagic = 0x484C41594F555431ULL;
constexpr uint64_t kTraceMagic = 0x4854524143453130ULL;
constexpr uint64_t kPartialPlanMagic = 0x504152544D534B31ULL;  // PARTMSK1
constexpr uint64_t kGraphBaseAddr = 0x200000000000ULL;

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
    if (!fin) throw std::runtime_error("Cannot open layout: " + path);
    uint64_t magic = 0;
    uint32_t reserved = 0;
    LayoutData out;
    fin.read(reinterpret_cast<char*>(&magic), sizeof(magic));
    fin.read(reinterpret_cast<char*>(&out.total_nodes), sizeof(out.total_nodes));
    fin.read(reinterpret_cast<char*>(&out.code_size), sizeof(out.code_size));
    fin.read(reinterpret_cast<char*>(&out.max_degree), sizeof(out.max_degree));
    fin.read(reinterpret_cast<char*>(&out.graph_stride), sizeof(out.graph_stride));
    fin.read(reinterpret_cast<char*>(&reserved), sizeof(reserved));
    if (!fin || magic != kLayoutMagic) throw std::runtime_error("Invalid layout header");
    out.main_vaddr.resize(out.total_nodes);
    out.degree.resize(out.total_nodes);
    fin.read(reinterpret_cast<char*>(out.main_vaddr.data()), out.total_nodes * sizeof(uint64_t));
    fin.read(reinterpret_cast<char*>(out.degree.data()), out.total_nodes * sizeof(uint32_t));
    return out;
}

TraceData
load_trace(const std::string& path) {
    std::ifstream fin(path, std::ios::binary);
    if (!fin) throw std::runtime_error("Cannot open trace: " + path);
    uint64_t magic = 0;
    uint64_t num_records = 0;
    fin.read(reinterpret_cast<char*>(&magic), sizeof(magic));
    fin.read(reinterpret_cast<char*>(&num_records), sizeof(num_records));
    if (!fin || magic != kTraceMagic) throw std::runtime_error("Invalid trace header");
    TraceData out;
    out.expansions.reserve(num_records);
    out.items.reserve(num_records * 16);
    for (uint64_t i = 0; i < num_records; ++i) {
        TraceExpansionHeader hdr{};
        fin.read(reinterpret_cast<char*>(&hdr), sizeof(hdr));
        const uint32_t off = static_cast<uint32_t>(out.items.size());
        if (hdr.count > 0) {
            out.items.resize(off + hdr.count);
            fin.read(reinterpret_cast<char*>(out.items.data() + off), hdr.count * sizeof(TraceAccessItem));
        }
        out.expansions.push_back(TraceData::ExpansionRef{hdr.query_id, hdr.node_a, off, hdr.count});
    }
    return out;
}

inline uint64_t
slot_bytes_of(uint32_t k, uint32_t code_size, uint32_t align) {
    if (k == 0) return 0;
    const uint64_t raw = static_cast<uint64_t>(k) * static_cast<uint64_t>(code_size);
    return ((raw + align - 1) / align) * align;
}

inline uint32_t
span_lines(uint64_t addr, uint64_t len) {
    if (len == 0) return 0;
    const uint64_t first = addr & ~63ULL;
    const uint64_t last = (addr + len - 1) & ~63ULL;
    return static_cast<uint32_t>(((last - first) >> 6) + 1ULL);
}

std::vector<uint64_t>
parse_u64_csv(const std::string& s) {
    std::vector<uint64_t> out;
    std::stringstream ss(s);
    std::string tok;
    while (std::getline(ss, tok, ',')) {
        if (!tok.empty()) out.push_back(std::stoull(tok));
    }
    return out;
}

void
write_partial_plan(const std::string& path,
                   uint64_t n,
                   const std::vector<uint32_t>& edge_masks) {
    std::ofstream fout(path, std::ios::binary | std::ios::trunc);
    if (!fout) throw std::runtime_error("Cannot open partial plan for write: " + path);
    fout.write(reinterpret_cast<const char*>(&kPartialPlanMagic), sizeof(kPartialPlanMagic));
    fout.write(reinterpret_cast<const char*>(&n), sizeof(n));
    fout.write(reinterpret_cast<const char*>(edge_masks.data()),
               static_cast<std::streamsize>(n * sizeof(uint32_t)));
    if (!fout) throw std::runtime_error("Failed writing partial plan: " + path);
}

}  // namespace

int
main(int argc, char** argv) try {
    std::string trace_prefix;
    std::string out_dir;
    std::string budgets_mib_str = "16,32,64";
    uint64_t cache_mib = 16;
    uint32_t ways = 16;
    uint32_t align = 64;
    double alpha = 0.20;
    double alpha_warm = 0.04;
    double eta_l2 = 0.22;
    double beta = 1.00;
    double min_edge_ratio = 0.15;  // Prune tail edges with <15% of node's mean active edge hits
    uint32_t max_k = 0;

    for (int i = 1; i < argc; ++i) {
        const std::string arg = argv[i];
        auto next = [&](const char* name) -> std::string {
            if (i + 1 >= argc) throw std::runtime_error(std::string("Missing value for ") + name);
            return argv[++i];
        };
        if (arg == "--trace-prefix") trace_prefix = next("--trace-prefix");
        else if (arg == "--out-dir") out_dir = next("--out-dir");
        else if (arg == "--budgets-mib") budgets_mib_str = next("--budgets-mib");
        else if (arg == "--cache-mib") cache_mib = std::stoull(next("--cache-mib"));
        else if (arg == "--ways") ways = static_cast<uint32_t>(std::stoul(next("--ways")));
        else if (arg == "--align") align = static_cast<uint32_t>(std::stoul(next("--align")));
        else if (arg == "--alpha") alpha = std::stod(next("--alpha"));
        else if (arg == "--alpha-warm") alpha_warm = std::stod(next("--alpha-warm"));
        else if (arg == "--eta-l2") eta_l2 = std::stod(next("--eta-l2"));
        else if (arg == "--beta") beta = std::stod(next("--beta"));
        else if (arg == "--min-edge-ratio") min_edge_ratio = std::stod(next("--min-edge-ratio"));
        else if (arg == "--max-k") max_k = static_cast<uint32_t>(std::stoul(next("--max-k")));
        else throw std::runtime_error("Unknown argument: " + arg);
    }

    if (trace_prefix.empty() || out_dir.empty()) {
        throw std::runtime_error("Usage: select_partial --trace-prefix PREFIX --out-dir DIR [options]");
    }
    std::filesystem::create_directories(out_dir);

    const LayoutData layout = load_layout(trace_prefix + ".layout.bin");
    const TraceData trace = load_trace(trace_prefix + ".trace.bin");
    const uint64_t n = layout.total_nodes;
    const uint32_t max_d = layout.max_degree;
    const uint64_t code_size = layout.code_size;
    const uint64_t cache_bytes = cache_mib * 1024ULL * 1024ULL;

    // Collect active nodes & per-edge hit/miss statistics via steady-state LRU warmup+measure.
    std::vector<int32_t> node_to_active(n, -1);
    std::vector<uint32_t> active_nodes;
    for (const auto& exp : trace.expansions) {
        if (exp.node_a < n && layout.degree[exp.node_a] > 0 && node_to_active[exp.node_a] < 0) {
            node_to_active[exp.node_a] = static_cast<int32_t>(active_nodes.size());
            active_nodes.push_back(exp.node_a);
        }
    }
    const size_t num_active = active_nodes.size();
    std::vector<uint32_t> edge_hits(num_active * max_d, 0);
    std::vector<uint32_t> edge_miss_lines(num_active * max_d, 0);
    std::vector<uint32_t> edge_hit_lines(num_active * max_d, 0);
    std::vector<uint32_t> exp_cnt(num_active, 0);

    SetAssociativeLRU cache(cache_bytes, 64, ways, true);
    for (int pass = 0; pass < 2; ++pass) {
        const bool measure = (pass == 1);
        if (measure) cache.reset_stats_keep_warm();
        for (const auto& exp : trace.expansions) {
            if (exp.node_a >= n) {
                for (uint32_t i = 0; i < exp.count; ++i) {
                    const uint32_t uid = trace.items[exp.offset + i].neighbor_id;
                    cache.touch_range(layout.main_vaddr[uid], code_size, MemRegion::MAIN_CODE);
                }
                continue;
            }
            const uint32_t a = exp.node_a;
            const uint64_t gbytes = sizeof(uint32_t) + static_cast<uint64_t>(layout.degree[a]) * sizeof(uint32_t);
            cache.touch_range(kGraphBaseAddr + static_cast<uint64_t>(a) * layout.graph_stride,
                              gbytes,
                              MemRegion::GRAPH);
            const int32_t aidx = node_to_active[a];
            if (measure && aidx >= 0) exp_cnt[aidx]++;
            for (uint32_t i = 0; i < exp.count; ++i) {
                const uint32_t uid = trace.items[exp.offset + i].neighbor_id;
                const uint16_t slot = trace.items[exp.offset + i].replica_slot;
                const uint64_t vaddr = layout.main_vaddr[uid];
                const uint32_t hit_l = cache.touch_range(vaddr, code_size, MemRegion::MAIN_CODE);
                if (measure && aidx >= 0 && slot < max_d) {
                    const uint32_t tot_l = span_lines(vaddr, code_size);
                    const size_t eidx = static_cast<size_t>(aidx) * max_d + slot;
                    edge_hits[eidx]++;
                    edge_miss_lines[eidx] += (tot_l - hit_l);
                    edge_hit_lines[eidx] += hit_l;
                }
            }
        }
    }

    const SimStats& st = cache.stats();
    const uint64_t bg_acc = st.accesses[static_cast<size_t>(MemRegion::MAIN_CODE)] +
                            st.accesses[static_cast<size_t>(MemRegion::GRAPH)];
    const uint64_t bg_hits = st.hits[static_cast<size_t>(MemRegion::MAIN_CODE)] +
                             st.hits[static_cast<size_t>(MemRegion::GRAPH)];
    const double bg_hr = bg_acc > 0 ? static_cast<double>(bg_hits) / static_cast<double>(bg_acc) : 0.0;
    const double p_anal = bg_hr / std::max(0.1, 1.0 - 0.5 * bg_hr);

    // Precompute sorted edge permutations per active node + optimal partial prefix k_opt.
    std::vector<std::vector<uint8_t>> active_perms(num_active);
    struct Cand {
        double density;
        double score;
        uint64_t cost;
        uint32_t nid;
        size_t aidx;
        uint8_t k;
    };
    std::vector<Cand> freq_cands;
    std::vector<Cand> m3_cands;
    freq_cands.reserve(num_active);
    m3_cands.reserve(num_active);

    uint64_t total_edges_orig = 0;
    uint64_t total_edges_active = 0;
    uint64_t total_edges_m3 = 0;

    for (size_t aidx = 0; aidx < num_active; ++aidx) {
        const uint32_t nid = active_nodes[aidx];
        const uint32_t deg = layout.degree[nid];
        total_edges_orig += deg;

        std::vector<uint8_t> perm(deg);
        std::iota(perm.begin(), perm.end(), 0);
        std::sort(perm.begin(), perm.end(), [&](uint8_t sa, uint8_t sb) {
            const uint32_t ha = edge_hits[aidx * max_d + sa];
            const uint32_t hb = edge_hits[aidx * max_d + sb];
            if (ha != hb) return ha > hb;
            const uint32_t ma = edge_miss_lines[aidx * max_d + sa];
            const uint32_t mb = edge_miss_lines[aidx * max_d + sb];
            if (ma != mb) return ma > mb;
            return sa < sb;
        });
        active_perms[aidx] = perm;

        // 1) partial_freq: keep edges with hits >= max(1, min_edge_ratio * max_edge_hit)
        uint32_t nz_edges = 0;
        double sum_hits = 0.0;
        const uint32_t top_hit = deg > 0 ? edge_hits[aidx * max_d + perm[0]] : 0;
        const uint32_t freq_thresh =
            std::max<uint32_t>(1, static_cast<uint32_t>(std::floor(min_edge_ratio * top_hit)));
        const uint32_t deg_cap = (max_k > 0) ? std::min(deg, max_k) : deg;
        for (uint32_t pos = 0; pos < deg_cap; ++pos) {
            const uint32_t h = edge_hits[aidx * max_d + perm[pos]];
            if (h >= freq_thresh) {
                nz_edges++;
                sum_hits += static_cast<double>(h);
            } else {
                break;
            }
        }
        total_edges_active += nz_edges;
        if (nz_edges > 0 && sum_hits > 0.0) {
            const uint64_t cost = slot_bytes_of(nz_edges, static_cast<uint32_t>(code_size), align);
            freq_cands.push_back(Cand{sum_hits / static_cast<double>(cost), sum_hits, cost, nid, aidx, static_cast<uint8_t>(nz_edges)});
        }

        // 2) partial_m3: find k in 1..deg_cap maximizing Gain(A, k) with net-fill pollution model.
        const uint32_t lines_per_vec = span_lines(0, code_size);
        const double est_warm_frac = (exp_cnt[aidx] >= 2) ? std::min(0.95, 1.0 - 1.0 / exp_cnt[aidx]) : 0.0;
        double best_gain = 0.0;
        uint8_t best_k = 0;
        double cum_miss = 0.0;
        double cum_hit = 0.0;
        for (uint32_t pos = 0; pos < deg_cap; ++pos) {
            const size_t eidx = aidx * max_d + perm[pos];
            const uint32_t h = edge_hits[eidx];
            if (h == 0) break;
            cum_miss += static_cast<double>(edge_miss_lines[eidx]);
            cum_hit += static_cast<double>(edge_hit_lines[eidx]);

            const uint32_t k = pos + 1;
            const double risk_main = cum_miss + eta_l2 * cum_hit;
            // Approximate cold vs warm replica lines for k vectors accessed h times:
            const double rep_lines_k = static_cast<double>(k) * static_cast<double>(lines_per_vec);
            const double rep_cold = rep_lines_k * (1.0 - est_warm_frac * bg_hr) +
                                    static_cast<double>(h) * (1.0 - bg_hr) * 0.15;
            const double rep_warm = std::max(0.0, cum_miss + cum_hit - rep_cold);
            const double cost_rep = alpha * rep_cold + alpha_warm * rep_warm;
            const double net_fill = std::max(0.0, rep_cold - cum_miss);
            const double pen_pollute = beta * p_anal * net_fill;
            const double gain = risk_main - cost_rep - pen_pollute;
            if (gain > best_gain) {
                best_gain = gain;
                best_k = static_cast<uint8_t>(k);
            }
        }
        total_edges_m3 += best_k;
        if (best_k > 0 && best_gain > 0.0) {
            const uint64_t cost = slot_bytes_of(best_k, static_cast<uint32_t>(code_size), align);
            m3_cands.push_back(Cand{best_gain / static_cast<double>(cost), best_gain, cost, nid, aidx, best_k});
        }
    }

    auto sort_cands = [](std::vector<Cand>& v) {
        std::sort(v.begin(), v.end(), [](const Cand& a, const Cand& b) {
            if (a.density != b.density) return a.density > b.density;
            if (a.score != b.score) return a.score > b.score;
            return a.nid < b.nid;
        });
    };
    sort_cands(freq_cands);
    sort_cands(m3_cands);

    std::cout << std::fixed << std::setprecision(2);
    std::cout << "[partial] active_nodes=" << num_active
              << " avg_deg=" << (num_active > 0 ? static_cast<double>(total_edges_orig) / num_active : 0.0)
              << " avg_k(freq)=" << (num_active > 0 ? static_cast<double>(total_edges_active) / num_active : 0.0)
              << " avg_k(m3)=" << (num_active > 0 ? static_cast<double>(total_edges_m3) / num_active : 0.0)
              << " bg_hr=" << (bg_hr * 100.0) << "% p_anal=" << p_anal << "\n";

    auto emit_for_mode = [&](const std::string& mode_name, const std::vector<Cand>& cands) {
        for (uint64_t mb : parse_u64_csv(budgets_mib_str)) {
            const uint64_t budget_bytes = mb * 1024ULL * 1024ULL;
            std::vector<uint32_t> edge_masks(n, 0);
            uint64_t used = 0;
            uint64_t sel = 0;
            uint64_t sum_k = 0;
            for (const auto& c : cands) {
                if (budget_bytes > 0 && used + c.cost > budget_bytes) continue;
                uint32_t m = 0;
                const auto& perm = active_perms[c.aidx];
                for (uint8_t pos = 0; pos < c.k && pos < perm.size(); ++pos) {
                    if (perm[pos] < 32) m |= (1U << perm[pos]);
                }
                edge_masks[c.nid] = m;
                used += c.cost;
                sel++;
                sum_k += c.k;
            }
            const std::string out_path = out_dir + "/" + mode_name + "_" + std::to_string(mb) + "m.plan";
            write_partial_plan(out_path, n, edge_masks);
            std::cout << "  [" << mode_name << "_" << mb << "m] sel=" << sel
                      << " avg_k=" << (sel > 0 ? static_cast<double>(sum_k) / sel : 0.0)
                      << " used=" << (static_cast<double>(used) / 1048576.0) << "/" << mb << " MiB\n";
        }
    };

    emit_for_mode("partial_freq", freq_cands);
    emit_for_mode("partial_m3", m3_cands);
    return 0;
} catch (const std::exception& e) {
    std::cerr << "Error: " << e.what() << "\n";
    return 1;
}
