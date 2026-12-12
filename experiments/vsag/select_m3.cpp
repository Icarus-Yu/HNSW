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
constexpr uint64_t kNoReplica = std::numeric_limits<uint64_t>::max();
constexpr uint64_t kGraphBaseAddr = 0x200000000000ULL;
constexpr uint64_t kMetaBaseAddr = 0x300000000000ULL;
constexpr uint64_t kReplicaBaseAddr = 0x400000000000ULL;
constexpr uint64_t kHypReplicaBaseAddr = 0x500000000000ULL;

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
    for (uint64_t i = 0; i < num_records; ++i) {
        TraceExpansionHeader hdr{};
        fin.read(reinterpret_cast<char*>(&hdr), sizeof(hdr));
        if (!fin) {
            throw std::runtime_error("Truncated trace header");
        }
        const uint32_t off = static_cast<uint32_t>(out.items.size());
        if (hdr.count > 0) {
            out.items.resize(off + hdr.count);
            fin.read(reinterpret_cast<char*>(out.items.data() + off),
                     static_cast<std::streamsize>(hdr.count * sizeof(TraceAccessItem)));
            if (!fin) {
                throw std::runtime_error("Truncated trace items");
            }
        }
        out.expansions.push_back(TraceData::ExpansionRef{hdr.query_id, hdr.node_a, off, hdr.count});
    }
    return out;
}

inline uint64_t
slot_bytes_of(uint32_t deg, uint32_t code_size, uint32_t align) {
    const uint64_t raw = static_cast<uint64_t>(deg) * static_cast<uint64_t>(code_size);
    return ((raw + align - 1) / align) * align;
}

inline uint32_t
span_lines(uint64_t addr, uint64_t len) {
    if (len == 0) {
        return 0;
    }
    const uint64_t first = addr & ~63ULL;
    const uint64_t last = (addr + len - 1) & ~63ULL;
    return static_cast<uint32_t>(((last - first) >> 6) + 1ULL);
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

template <class T>
std::vector<T>
read_vec(const std::string& path, size_t n) {
    std::ifstream fin(path, std::ios::binary);
    if (!fin) {
        throw std::runtime_error("Cannot open for read: " + path);
    }
    std::vector<T> v(n);
    fin.read(reinterpret_cast<char*>(v.data()), static_cast<std::streamsize>(n * sizeof(T)));
    if (!fin) {
        throw std::runtime_error("Failed reading: " + path);
    }
    return v;
}

std::vector<uint8_t>
greedy_mask_from_scores(const LayoutData& layout,
                        const std::vector<double>& scores,
                        uint32_t align,
                        uint64_t budget_bytes) {
    struct Cand {
        double density;
        double raw;
        uint64_t cost;
        uint64_t id;
    };
    const uint64_t n = layout.total_nodes;
    std::vector<Cand> cands;
    cands.reserve(n);
    for (uint64_t id = 0; id < n; ++id) {
        if (scores[id] <= 0.0 || layout.degree[id] == 0) {
            continue;
        }
        const uint64_t cost = slot_bytes_of(layout.degree[id], layout.code_size, align);
        cands.push_back(Cand{scores[id] / static_cast<double>(cost), scores[id], cost, id});
    }
    std::sort(cands.begin(), cands.end(), [](const Cand& a, const Cand& b) {
        if (a.density != b.density) return a.density > b.density;
        if (a.raw != b.raw) return a.raw > b.raw;
        return a.id < b.id;
    });
    std::vector<uint8_t> sel(n, 0);
    uint64_t used = 0;
    for (const auto& c : cands) {
        if (budget_bytes > 0 && used + c.cost > budget_bytes) continue;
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
        if (va && vb) inter++;
        if (va || vb) uni++;
    }
    return uni > 0 ? static_cast<double>(inter) / static_cast<double>(uni) : 1.0;
}

struct Stage1Stats {
    uint64_t total_main_lines = 0;
    uint64_t cold_main_lines = 0;
    uint64_t warm_main_lines = 0;
    double cold_frac = 0.0;
    double elapsed_sec = 0.0;
};

// Stage 1: Exact global LRU stack-distance (reuse-distance) cold-read profiling (S = empty).
// Runs 1 warmup pass + 1 steady-state measurement pass on the sample trace.
Stage1Stats
run_stage1_reuse_profile(const LayoutData& layout,
                         const TraceData& trace,
                         uint64_t cache_bytes,
                         bool include_graph) {
    const auto t0 = std::chrono::steady_clock::now();
    const uint64_t cap_lines = cache_bytes / 64ULL;
    const uint64_t code_size = layout.code_size;

    ReuseDistanceTracker tracker(1U << 21);
    Stage1Stats st;

    for (int pass = 0; pass < 2; ++pass) {
        const bool measure = (pass == 1);
        for (const auto& exp : trace.expansions) {
            if (exp.node_a == std::numeric_limits<uint32_t>::max()) {
                for (uint32_t i = 0; i < exp.count; ++i) {
                    const uint32_t uid = trace.items[exp.offset + i].neighbor_id;
                    const uint64_t first = layout.main_vaddr[uid] & ~63ULL;
                    const uint64_t last = (layout.main_vaddr[uid] + code_size - 1) & ~63ULL;
                    for (uint64_t p = first; p <= last; p += 64ULL) {
                        tracker.access(p >> 6);
                    }
                }
                continue;
            }
            const uint32_t a = exp.node_a;
            if (include_graph) {
                const uint64_t gbytes =
                    sizeof(uint32_t) + static_cast<uint64_t>(layout.degree[a]) * sizeof(uint32_t);
                const uint64_t gaddr = kGraphBaseAddr + static_cast<uint64_t>(a) * layout.graph_stride;
                const uint64_t first = gaddr & ~63ULL;
                const uint64_t last = (gaddr + gbytes - 1) & ~63ULL;
                for (uint64_t p = first; p <= last; p += 64ULL) {
                    tracker.access(p >> 6);
                }
            }
            for (uint32_t i = 0; i < exp.count; ++i) {
                const uint32_t uid = trace.items[exp.offset + i].neighbor_id;
                const uint64_t first = layout.main_vaddr[uid] & ~63ULL;
                const uint64_t last = (layout.main_vaddr[uid] + code_size - 1) & ~63ULL;
                for (uint64_t p = first; p <= last; p += 64ULL) {
                    const uint64_t rd = tracker.access(p >> 6);
                    if (measure) {
                        st.total_main_lines++;
                        if (rd >= cap_lines) {
                            st.cold_main_lines++;
                        } else {
                            st.warm_main_lines++;
                        }
                    }
                }
            }
        }
    }
    st.cold_frac = st.total_main_lines > 0
                       ? static_cast<double>(st.cold_main_lines) / static_cast<double>(st.total_main_lines)
                       : 0.0;
    st.elapsed_sec = std::chrono::duration<double>(std::chrono::steady_clock::now() - t0).count();
    return st;
}

struct ActiveIndex {
    std::vector<int32_t> node_to_active;
    std::vector<uint32_t> active_nodes;
    std::vector<uint64_t> hyp_byte_offset;
    std::vector<uint64_t> line_base_idx;
    std::vector<uint32_t> slot_lines;
    std::vector<uint64_t> slot_bytes;
    uint64_t total_hyp_lines = 0;
};

ActiveIndex
build_active_index(const LayoutData& layout, const TraceData& trace, uint32_t align) {
    const uint64_t n = layout.total_nodes;
    std::vector<uint8_t> seen(n, 0);
    for (const auto& exp : trace.expansions) {
        if (exp.node_a < n && layout.degree[exp.node_a] > 0) {
            seen[exp.node_a] = 1;
        }
    }
    ActiveIndex ai;
    ai.node_to_active.assign(n, -1);
    uint64_t byte_off = 0;
    uint64_t line_idx = 0;
    for (uint64_t id = 0; id < n; ++id) {
        if (!seen[id]) continue;
        const uint64_t sb = slot_bytes_of(layout.degree[id], layout.code_size, align);
        const uint32_t sl = static_cast<uint32_t>(sb / 64ULL);
        ai.node_to_active[id] = static_cast<int32_t>(ai.active_nodes.size());
        ai.active_nodes.push_back(static_cast<uint32_t>(id));
        ai.hyp_byte_offset.push_back(byte_off);
        ai.line_base_idx.push_back(line_idx);
        ai.slot_lines.push_back(sl);
        ai.slot_bytes.push_back(sb);
        byte_off += sb;
        line_idx += sl;
    }
    ai.total_hyp_lines = line_idx;
    return ai;
}

struct EvalResult {
    SimStats sim;
    double bg_hit_rate = 0.0;
    double p_anal = 0.0;
    double p_obs = 0.0;
    double p_eff = 0.0;
    std::vector<uint64_t> main_miss_lines;
    std::vector<uint64_t> main_hit_lines;
    std::vector<uint64_t> hyp_rep_cold_lines;
    std::vector<uint64_t> hyp_rep_warm_lines;
    std::vector<uint64_t> hyp_meta_misses;
    std::vector<uint32_t> exp_cnt;
    std::vector<double> gain;
    double elapsed_sec = 0.0;
};

EvalResult
evaluate_under_S(const LayoutData& layout,
                 const TraceData& trace,
                 const ActiveIndex& ai,
                 const std::vector<uint8_t>& sel_mask,
                 SetAssociativeLRU& cache,
                 uint32_t align,
                 bool include_graph,
                 bool include_meta,
                 double alpha,
                 double alpha_warm,
                 double eta_l2,
                 double beta,
                 double gamma,
                 uint32_t min_exp_cnt,
                 const EvalResult* prev_eval,
                 const std::vector<uint32_t>* newly_added_nodes) {
    const auto t0 = std::chrono::steady_clock::now();
    const uint64_t n = layout.total_nodes;
    const uint64_t code_size = layout.code_size;
    const size_t num_active = ai.active_nodes.size();

    std::vector<uint64_t> node_offsets(n, kNoReplica);
    uint64_t cur_off = 0;
    uint64_t num_sel = 0;
    for (uint64_t id = 0; id < n; ++id) {
        if (sel_mask[id] != 0 && layout.degree[id] > 0) {
            node_offsets[id] = cur_off;
            cur_off += slot_bytes_of(layout.degree[id], layout.code_size, align);
            num_sel++;
        }
    }
    const bool has_replicas = (num_sel > 0);

    std::vector<uint64_t> rep_last_tick(ai.total_hyp_lines, 0);
    std::vector<uint32_t> touched_lines_buf;
    touched_lines_buf.reserve(layout.max_degree * ((code_size + 63) / 64 + 1));

    EvalResult out;
    out.main_miss_lines.assign(num_active, 0);
    out.main_hit_lines.assign(num_active, 0);
    out.hyp_rep_cold_lines.assign(num_active, 0);
    out.hyp_rep_warm_lines.assign(num_active, 0);
    out.hyp_meta_misses.assign(num_active, 0);
    out.exp_cnt.assign(num_active, 0);
    out.gain.assign(num_active, 0.0);

    cache.reset();

    for (int pass = 0; pass < 2; ++pass) {
        const bool measure = (pass == 1);
        if (measure) {
            cache.reset_stats_keep_warm();
        }
        for (const auto& exp : trace.expansions) {
            if (exp.node_a == std::numeric_limits<uint32_t>::max()) {
                for (uint32_t i = 0; i < exp.count; ++i) {
                    const uint32_t uid = trace.items[exp.offset + i].neighbor_id;
                    cache.touch_range(layout.main_vaddr[uid], code_size, MemRegion::MAIN_CODE);
                }
                continue;
            }
            const uint32_t a = exp.node_a;
            if (include_graph) {
                const uint64_t gbytes =
                    sizeof(uint32_t) + static_cast<uint64_t>(layout.degree[a]) * sizeof(uint32_t);
                const uint64_t gaddr =
                    kGraphBaseAddr + static_cast<uint64_t>(a) * layout.graph_stride;
                cache.touch_range(gaddr, gbytes, MemRegion::GRAPH);
            }

            uint64_t rep_off = kNoReplica;
            if (has_replicas) {
                if (include_meta) {
                    cache.touch_range(kMetaBaseAddr + static_cast<uint64_t>(a) * sizeof(uint64_t),
                                      sizeof(uint64_t),
                                      MemRegion::META);
                }
                rep_off = node_offsets[a];
            }

            if (rep_off != kNoReplica) {
                const uint64_t slot_base = kReplicaBaseAddr + rep_off;
                for (uint32_t i = 0; i < exp.count; ++i) {
                    const uint64_t raddr =
                        slot_base +
                        static_cast<uint64_t>(trace.items[exp.offset + i].replica_slot) * code_size;
                    cache.touch_range(raddr, code_size, MemRegion::REPLICA);
                }
                continue;
            }

            const int32_t aidx = ai.node_to_active[a];
            if (measure && aidx >= 0) {
                out.exp_cnt[aidx]++;
                if (include_meta &&
                    !cache.peek_line_hit(kMetaBaseAddr + static_cast<uint64_t>(a) * sizeof(uint64_t))) {
                    out.hyp_meta_misses[aidx]++;
                }
            }

            uint64_t miss_l_sum = 0;
            uint64_t hit_l_sum = 0;
            for (uint32_t i = 0; i < exp.count; ++i) {
                const uint32_t uid = trace.items[exp.offset + i].neighbor_id;
                const uint64_t vaddr = layout.main_vaddr[uid];
                const uint32_t hit_l = cache.touch_range(vaddr, code_size, MemRegion::MAIN_CODE);
                if (measure) {
                    const uint32_t tot_l = span_lines(vaddr, code_size);
                    miss_l_sum += (tot_l - hit_l);
                    hit_l_sum += hit_l;
                }
            }

            if (aidx >= 0 && exp.count > 0) {
                if (measure) {
                    out.main_miss_lines[aidx] += miss_l_sum;
                    out.main_hit_lines[aidx] += hit_l_sum;
                }
                const uint64_t hyp_base = kHypReplicaBaseAddr + ai.hyp_byte_offset[aidx];
                const uint64_t lbase = ai.line_base_idx[aidx];
                const uint32_t slines = ai.slot_lines[aidx];
                const uint64_t cur_t = cache.current_tick();

                touched_lines_buf.clear();
                for (uint32_t i = 0; i < exp.count; ++i) {
                    const uint64_t rel_off =
                        static_cast<uint64_t>(trace.items[exp.offset + i].replica_slot) * code_size;
                    const uint32_t first_l = static_cast<uint32_t>(rel_off >> 6);
                    const uint32_t last_l = static_cast<uint32_t>((rel_off + code_size - 1) >> 6);
                    for (uint32_t l = first_l; l <= last_l && l < slines; ++l) {
                        touched_lines_buf.push_back(l);
                    }
                }
                if (touched_lines_buf.size() > 1) {
                    std::sort(touched_lines_buf.begin(), touched_lines_buf.end());
                    touched_lines_buf.erase(
                        std::unique(touched_lines_buf.begin(), touched_lines_buf.end()),
                        touched_lines_buf.end());
                }
                uint64_t cold_rep = 0;
                for (uint32_t l : touched_lines_buf) {
                    const uint64_t prev_t = rep_last_tick[lbase + l];
                    if (measure) {
                        const uint64_t haddr = hyp_base + static_cast<uint64_t>(l) * 64ULL;
                        const uint64_t min_t = cache.set_min_tick_for_addr(haddr);
                        if (prev_t == 0 || prev_t <= min_t) {
                            cold_rep++;
                        }
                    }
                    rep_last_tick[lbase + l] = cur_t;
                }
                if (measure) {
                    out.hyp_rep_cold_lines[aidx] += cold_rep;
                    out.hyp_rep_warm_lines[aidx] +=
                        (static_cast<uint64_t>(touched_lines_buf.size()) - cold_rep);
                }
            }
        }
    }

    out.sim = cache.stats();
    const size_t mr = static_cast<size_t>(MemRegion::MAIN_CODE);
    const size_t rr = static_cast<size_t>(MemRegion::REPLICA);
    const size_t gr = static_cast<size_t>(MemRegion::GRAPH);
    const uint64_t bg_acc = out.sim.accesses[mr] + out.sim.accesses[gr];
    const uint64_t bg_hits = out.sim.hits[mr] + out.sim.hits[gr];
    out.bg_hit_rate = bg_acc > 0 ? static_cast<double>(bg_hits) / static_cast<double>(bg_acc) : 0.0;
    out.p_anal = out.bg_hit_rate / std::max(0.1, 1.0 - 0.5 * out.bg_hit_rate);
    out.p_obs = out.p_anal;
    out.p_eff = out.p_anal;

    if (prev_eval != nullptr && newly_added_nodes != nullptr && !newly_added_nodes->empty()) {
        const double cur_bg_miss =
            static_cast<double>(out.sim.misses[mr] + out.sim.misses[gr]);
        const double prev_bg_miss =
            static_cast<double>(prev_eval->sim.misses[mr] + prev_eval->sim.misses[gr]);
        double removed_main_miss = 0.0;
        for (uint32_t nid : *newly_added_nodes) {
            const int32_t aidx = ai.node_to_active[nid];
            if (aidx >= 0) {
                removed_main_miss += static_cast<double>(prev_eval->main_miss_lines[aidx]);
            }
        }
        const double delta_rep_miss =
            static_cast<double>(out.sim.misses[rr]) - static_cast<double>(prev_eval->sim.misses[rr]);
        if (delta_rep_miss >= 64.0) {
            const double extra_polluted = std::max(0.0, (cur_bg_miss - prev_bg_miss) + removed_main_miss);
            out.p_obs = extra_polluted / delta_rep_miss;
            out.p_eff = std::clamp(0.5 * out.p_anal + 0.5 * out.p_obs, 0.5 * out.p_anal, 2.5);
        }
    }

    for (size_t i = 0; i < num_active; ++i) {
        const uint32_t nid = ai.active_nodes[i];
        if (sel_mask[nid] != 0 || out.exp_cnt[i] < min_exp_cnt) {
            out.gain[i] = 0.0;
            continue;
        }
        const double risk_main =
            static_cast<double>(out.main_miss_lines[i]) +
            eta_l2 * static_cast<double>(out.main_hit_lines[i]);
        const double rep_cold = static_cast<double>(out.hyp_rep_cold_lines[i]);
        const double rep_warm = static_cast<double>(out.hyp_rep_warm_lines[i]);
        const double cost_rep = alpha * rep_cold + alpha_warm * rep_warm;
        const double pen_lookup =
            gamma * static_cast<double>(out.exp_cnt[i]) +
            0.25 * static_cast<double>(out.hyp_meta_misses[i]);
        // Net additional L3 fills: replicating A replaces main_miss_lines[i] with rep_cold.
        const double net_fill_delta = std::max(0.0, rep_cold - static_cast<double>(out.main_miss_lines[i]));
        const double pen_pollute = beta * out.p_eff * net_fill_delta;
        out.gain[i] = risk_main - cost_rep - pen_lookup - pen_pollute;
    }

    out.elapsed_sec = std::chrono::duration<double>(std::chrono::steady_clock::now() - t0).count();
    return out;
}

std::vector<uint64_t>
parse_u64_csv(const std::string& s) {
    std::vector<uint64_t> out;
    std::stringstream ss(s);
    std::string tok;
    while (std::getline(ss, tok, ',')) {
        if (!tok.empty()) {
            out.push_back(std::stoull(tok));
        }
    }
    return out;
}

}  // namespace

int
main(int argc, char** argv) try {
    std::string trace_prefix;
    std::string out_dir;
    std::string score_dir;
    std::string budgets_mib_str = "8,16,32,64";
    std::string tag;
    uint64_t cache_mib = 16;
    uint32_t ways = 16;
    uint32_t align = 64;
    bool include_graph = true;
    bool include_meta = true;
    double alpha = 0.20;
    double alpha_warm = 0.04;
    double eta_l2 = 0.22;
    double beta = 1.00;
    double gamma = 0.05;
    uint32_t min_exp_cnt = 2;
    double meta_tax_weight = 1.00;
    int num_batches = 10;
    int topk_mult = 5;
    bool skip_stage1 = false;

    for (int i = 1; i < argc; ++i) {
        const std::string arg = argv[i];
        auto next = [&](const char* name) -> std::string {
            if (i + 1 >= argc) throw std::runtime_error(std::string("Missing value for ") + name);
            return argv[++i];
        };
        if (arg == "--trace-prefix") trace_prefix = next("--trace-prefix");
        else if (arg == "--out-dir") out_dir = next("--out-dir");
        else if (arg == "--score-dir") score_dir = next("--score-dir");
        else if (arg == "--budgets-mib") budgets_mib_str = next("--budgets-mib");
        else if (arg == "--tag") tag = next("--tag");
        else if (arg == "--cache-mib") cache_mib = std::stoull(next("--cache-mib"));
        else if (arg == "--ways") ways = static_cast<uint32_t>(std::stoul(next("--ways")));
        else if (arg == "--align") align = static_cast<uint32_t>(std::stoul(next("--align")));
        else if (arg == "--include-graph") include_graph = (std::stoi(next("--include-graph")) != 0);
        else if (arg == "--include-meta") include_meta = (std::stoi(next("--include-meta")) != 0);
        else if (arg == "--alpha") alpha = std::stod(next("--alpha"));
        else if (arg == "--alpha-warm") alpha_warm = std::stod(next("--alpha-warm"));
        else if (arg == "--eta-l2") eta_l2 = std::stod(next("--eta-l2"));
        else if (arg == "--beta") beta = std::stod(next("--beta"));
        else if (arg == "--gamma") gamma = std::stod(next("--gamma"));
        else if (arg == "--min-exp-cnt") min_exp_cnt = static_cast<uint32_t>(std::stoul(next("--min-exp-cnt")));
        else if (arg == "--meta-tax-weight") meta_tax_weight = std::stod(next("--meta-tax-weight"));
        else if (arg == "--batches") num_batches = std::stoi(next("--batches"));
        else if (arg == "--topk-mult") topk_mult = std::stoi(next("--topk-mult"));
        else if (arg == "--skip-stage1") skip_stage1 = true;
        else throw std::runtime_error("Unknown argument: " + arg);
    }

    if (trace_prefix.empty() || out_dir.empty()) {
        throw std::runtime_error("Usage: select_m3 --trace-prefix PREFIX --out-dir DIR [options]");
    }
    if (score_dir.empty()) {
        score_dir = out_dir;
    }

    const std::string pfx = tag.empty() ? "m3" : ("m3_" + tag);
    std::filesystem::create_directories(out_dir);

    const LayoutData layout = load_layout(trace_prefix + ".layout.bin");
    const TraceData trace = load_trace(trace_prefix + ".trace.bin");
    const ActiveIndex ai = build_active_index(layout, trace, align);
    const uint64_t cache_bytes = cache_mib * 1024ULL * 1024ULL;
    const uint64_t n = layout.total_nodes;

    std::cout << std::fixed << std::setprecision(4);
    std::cout << "[m3] nodes=" << n << " code_size=" << layout.code_size
              << " active_nodes=" << ai.active_nodes.size()
              << " hyp_lines=" << ai.total_hyp_lines
              << " alpha=" << alpha << " alpha_warm=" << alpha_warm
              << " eta_l2=" << eta_l2 << " beta=" << beta << " gamma=" << gamma
              << " min_exp_cnt=" << min_exp_cnt
              << " meta_tax_weight=" << meta_tax_weight
              << " batches=" << num_batches << "\n";

    Stage1Stats st1;
    if (!skip_stage1) {
        st1 = run_stage1_reuse_profile(layout, trace, cache_bytes, include_graph);
        std::cout << "[stage1] global reuse-distance (C_L3=" << (cache_bytes / 64ULL)
                  << " lines): total_main_lines=" << st1.total_main_lines
                  << " cold=" << st1.cold_main_lines << " (" << (st1.cold_frac * 100.0) << "%)"
                  << " warm=" << st1.warm_main_lines << " (" << ((1.0 - st1.cold_frac) * 100.0) << "%)"
                  << " in " << st1.elapsed_sec << "s\n";
    }

    SetAssociativeLRU cache(cache_bytes, 64, ways, true);
    std::vector<uint8_t> empty_mask(n, 0);
    const EvalResult eval0 = evaluate_under_S(layout,
                                              trace,
                                              ai,
                                              empty_mask,
                                              cache,
                                              align,
                                              include_graph,
                                              include_meta,
                                              alpha,
                                              alpha_warm,
                                              eta_l2,
                                              beta,
                                              gamma,
                                              min_exp_cnt,
                                              nullptr,
                                              nullptr);

    uint64_t pos_nodes = 0;
    uint64_t pos_bytes = 0;
    double sum_risk0 = 0.0;
    double sum_rep_cold0 = 0.0;
    for (size_t i = 0; i < ai.active_nodes.size(); ++i) {
        sum_risk0 += static_cast<double>(eval0.main_miss_lines[i]);
        sum_rep_cold0 += static_cast<double>(eval0.hyp_rep_cold_lines[i]);
        if (eval0.gain[i] > 0.0) {
            pos_nodes++;
            pos_bytes += ai.slot_bytes[i];
        }
    }
    std::cout << "[stage2] S=empty: bg_hit=" << (eval0.bg_hit_rate * 100.0) << "%"
              << " p_eff=" << eval0.p_eff
              << " sum_risk_main=" << static_cast<uint64_t>(sum_risk0)
              << " sum_hyp_rep_cold=" << static_cast<uint64_t>(sum_rep_cold0)
              << " positive_nodes=" << pos_nodes << "/" << ai.active_nodes.size()
              << " (max_pos_MiB=" << (static_cast<double>(pos_bytes) / 1048576.0) << ")"
              << " in " << eval0.elapsed_sec << "s\n";

    // Write Stage 2 scores:
    // 1) m3_greedy.bin: max(0, Gain(A|0)), divided by slot_bytes inside GreedySelectByScores.
    // 2) m3_iso_density.bin: strict positive rank score for all active nodes so GreedySelectByScores
    //    fills 100% of any budget in exact M3 Stage-2 density order (isolating ranking from stop-loss).
    std::vector<double> m3_greedy_scores(n, 0.0);
    std::vector<double> m3_iso_scores(n, 0.0);
    struct RankItem {
        double density;
        double gain;
        size_t aidx;
    };
    std::vector<RankItem> all_active;
    all_active.reserve(ai.active_nodes.size());
    for (size_t i = 0; i < ai.active_nodes.size(); ++i) {
        const uint32_t nid = ai.active_nodes[i];
        if (eval0.gain[i] > 0.0) {
            m3_greedy_scores[nid] = eval0.gain[i];
        }
        all_active.push_back(
            RankItem{eval0.gain[i] / static_cast<double>(ai.slot_bytes[i]), eval0.gain[i], i});
    }
    std::sort(all_active.begin(), all_active.end(), [](const RankItem& a, const RankItem& b) {
        if (a.density != b.density) return a.density > b.density;
        if (a.gain != b.gain) return a.gain > b.gain;
        return a.aidx < b.aidx;
    });
    const size_t total_act = all_active.size();
    for (size_t r = 0; r < total_act; ++r) {
        const size_t aidx = all_active[r].aidx;
        const uint32_t nid = ai.active_nodes[aidx];
        // Multiply by slot_bytes so GreedySelectByScores (which divides by slot_bytes) recovers exact rank.
        const double rank_val = static_cast<double>(total_act - r);
        m3_iso_scores[nid] = rank_val * static_cast<double>(ai.slot_bytes[aidx]);
    }
    if (tag.empty()) {
        write_vec(out_dir + "/m3_greedy.bin", m3_greedy_scores);
        write_vec(out_dir + "/m3_iso_density.bin", m3_iso_scores);
    }

    // Optional baseline scores for Jaccard overlap logging.
    std::vector<double> freq_d;
    std::vector<double> m2_d;
    bool have_freq = false;
    bool have_m2 = false;
    const std::string freq_path = score_dir + "/sample_freq.bin";
    const std::string m2_path = score_dir + "/m2_T4096.bin";
    if (std::filesystem::exists(freq_path)) {
        auto fq = read_vec<uint64_t>(freq_path, n);
        freq_d.resize(n);
        for (uint64_t i = 0; i < n; ++i) freq_d[i] = static_cast<double>(fq[i]);
        have_freq = true;
    }
    if (std::filesystem::exists(m2_path)) {
        m2_d = read_vec<double>(m2_path, n);
        have_m2 = true;
    }

    // Average slot bytes among positive candidates for Top-K sizing.
    const double avg_slot_bytes =
        pos_nodes > 0 ? static_cast<double>(pos_bytes) / static_cast<double>(pos_nodes)
                      : static_cast<double>(slot_bytes_of(layout.max_degree, layout.code_size, align));

    std::ofstream csv(out_dir + "/" + pfx + "_budgets.csv", std::ios::trunc);
    csv << "tag,budget_mib,alpha,beta,gamma,min_exp_cnt,meta_tax_weight,batches_run,num_selected,"
           "used_bytes,used_mib,global_net_gain,circuit_breaker,"
           "final_p_eff,final_bg_hit_rate,final_main_misses,final_graph_misses,final_rep_misses,"
           "jaccard_vs_freq,jaccard_vs_m2,jaccard_vs_m3_greedy,elapsed_sec\n";

    std::ostringstream json_out;
    json_out << std::fixed << std::setprecision(6);
    json_out << "{\n"
             << "  \"tag\": \"" << pfx << "\",\n"
             << "  \"nodes\": " << n << ",\n"
             << "  \"code_size\": " << layout.code_size << ",\n"
             << "  \"cache_mib\": " << cache_mib << ",\n"
             << "  \"alpha\": " << alpha << ",\n"
             << "  \"alpha_warm\": " << alpha_warm << ",\n"
             << "  \"eta_l2\": " << eta_l2 << ",\n"
             << "  \"beta\": " << beta << ",\n"
             << "  \"gamma\": " << gamma << ",\n"
             << "  \"min_exp_cnt\": " << min_exp_cnt << ",\n"
             << "  \"meta_tax_weight\": " << meta_tax_weight << ",\n"
             << "  \"stage1_cold_frac\": " << st1.cold_frac << ",\n"
             << "  \"stage2_bg_hit_rate\": " << eval0.bg_hit_rate << ",\n"
             << "  \"stage2_p_eff\": " << eval0.p_eff << ",\n"
             << "  \"stage2_positive_nodes\": " << pos_nodes << ",\n"
             << "  \"budgets\": [\n";

    const auto budgets = parse_u64_csv(budgets_mib_str);
    for (size_t bi = 0; bi < budgets.size(); ++bi) {
        const uint64_t mb = budgets[bi];
        const uint64_t budget_bytes = mb * 1024ULL * 1024ULL;
        const auto tb0 = std::chrono::steady_clock::now();

        // Stage 2 -> Stage 3 coarse candidate pool (Top-K positive candidates).
        const uint64_t est_budget_nodes =
            std::max<uint64_t>(1, static_cast<uint64_t>(std::ceil(static_cast<double>(budget_bytes) / avg_slot_bytes)));
        const uint64_t topk_cap = static_cast<uint64_t>(std::max(1, topk_mult)) * est_budget_nodes;

        std::vector<size_t> pool;
        pool.reserve(std::min<uint64_t>(pos_nodes, topk_cap));
        for (const auto& item : all_active) {
            if (item.gain <= 0.0) break;
            pool.push_back(item.aidx);
            if (pool.size() >= topk_cap) break;
        }

        std::vector<uint8_t> sel_mask(n, 0);
        uint64_t used_bytes = 0;
        uint64_t num_selected = 0;
        EvalResult cur_eval = eval0;
        int batches_run = 0;
        const uint64_t batch_step = std::max<uint64_t>(1, budget_bytes / static_cast<uint64_t>(std::max(1, num_batches)));

        for (int b = 1; b <= std::max(1, num_batches); ++b) {
            if (pool.empty() || used_bytes >= budget_bytes) {
                break;
            }
            // Re-rank pool by current S-conditioned density.
            std::sort(pool.begin(), pool.end(), [&](size_t ia, size_t ib) {
                const double da = cur_eval.gain[ia] / static_cast<double>(ai.slot_bytes[ia]);
                const double db = cur_eval.gain[ib] / static_cast<double>(ai.slot_bytes[ib]);
                if (da != db) return da > db;
                if (cur_eval.gain[ia] != cur_eval.gain[ib]) return cur_eval.gain[ia] > cur_eval.gain[ib];
                return ai.active_nodes[ia] < ai.active_nodes[ib];
            });

            const uint64_t target_bytes =
                (b == num_batches) ? budget_bytes : std::min(budget_bytes, used_bytes + batch_step);

            std::vector<uint32_t> newly_added;
            std::vector<size_t> next_pool;
            next_pool.reserve(pool.size());
            for (size_t aidx : pool) {
                if (cur_eval.gain[aidx] <= 0.0) {
                    continue;  // Prune non-positive candidates
                }
                const uint32_t nid = ai.active_nodes[aidx];
                const uint64_t cost = ai.slot_bytes[aidx];
                if (used_bytes + cost <= target_bytes) {
                    sel_mask[nid] = 1;
                    used_bytes += cost;
                    num_selected++;
                    newly_added.push_back(nid);
                } else if (used_bytes + cost <= budget_bytes) {
                    next_pool.push_back(aidx);
                }
            }
            pool = std::move(next_pool);
            if (newly_added.empty()) {
                break;
            }
            batches_run++;

            // Re-evaluate under updated S_t.
            if (b < num_batches && !pool.empty() && used_bytes < budget_bytes) {
                EvalResult next_eval = evaluate_under_S(layout,
                                                        trace,
                                                        ai,
                                                        sel_mask,
                                                        cache,
                                                        align,
                                                        include_graph,
                                                        include_meta,
                                                        alpha,
                                                        alpha_warm,
                                                        eta_l2,
                                                        beta,
                                                        gamma,
                                                        min_exp_cnt,
                                                        &cur_eval,
                                                        &newly_added);
                cur_eval = std::move(next_eval);
                // Prune candidates whose marginal gain turned non-positive under S_t.
                std::vector<size_t> pruned;
                pruned.reserve(pool.size());
                for (size_t aidx : pool) {
                    if (cur_eval.gain[aidx] > 0.0) {
                        pruned.push_back(aidx);
                    }
                }
                pool = std::move(pruned);
            } else {
                // Final evaluation to log exact steady-state stats of the completed S.
                cur_eval = evaluate_under_S(layout,
                                            trace,
                                            ai,
                                            sel_mask,
                                            cache,
                                            align,
                                            include_graph,
                                            include_meta,
                                            alpha,
                                            alpha_warm,
                                            eta_l2,
                                            beta,
                                            gamma,
                                            min_exp_cnt,
                                            &cur_eval,
                                            &newly_added);
                break;
            }
        }

        // Global metadata-tax empty-set circuit breaker:
        // Compare total steady-state 4-region cache cost under S vs S=empty (no replica table, no META lookup).
        const size_t mr = static_cast<size_t>(MemRegion::MAIN_CODE);
        const size_t rr = static_cast<size_t>(MemRegion::REPLICA);
        const size_t gr = static_cast<size_t>(MemRegion::GRAPH);
        const size_t metar = static_cast<size_t>(MemRegion::META);

        const double cost_empty =
            static_cast<double>(eval0.sim.misses[mr] + eval0.sim.misses[gr]) +
            eta_l2 * static_cast<double>(eval0.sim.hits[mr]);
        const double cost_sel =
            static_cast<double>(cur_eval.sim.misses[mr] + cur_eval.sim.misses[gr]) +
            eta_l2 * static_cast<double>(cur_eval.sim.hits[mr]) +
            alpha * static_cast<double>(cur_eval.sim.misses[rr]) +
            alpha_warm * static_cast<double>(cur_eval.sim.hits[rr]) +
            meta_tax_weight * (static_cast<double>(cur_eval.sim.misses[metar]) +
                               eta_l2 * static_cast<double>(cur_eval.sim.hits[metar]));
        const double global_net_gain = (num_selected > 0) ? (cost_empty - cost_sel) : 0.0;
        bool circuit_breaker = false;
        if (meta_tax_weight > 0.0 && num_selected > 0 && global_net_gain <= 0.0) {
            circuit_breaker = true;
            std::fill(sel_mask.begin(), sel_mask.end(), static_cast<uint8_t>(0));
            num_selected = 0;
            used_bytes = 0;
            cur_eval = eval0;
        }

        const std::string mask_path = out_dir + "/" + pfx + "_" + std::to_string(mb) + "m.mask";
        write_vec(mask_path, sel_mask);

        const auto g_mask = greedy_mask_from_scores(layout, m3_greedy_scores, align, budget_bytes);
        const double j_g = jaccard_mask(sel_mask, g_mask);
        const double j_f = have_freq ? jaccard_mask(sel_mask, greedy_mask_from_scores(layout, freq_d, align, budget_bytes)) : -1.0;
        const double j_m2 = have_m2 ? jaccard_mask(sel_mask, greedy_mask_from_scores(layout, m2_d, align, budget_bytes)) : -1.0;
        const double elapsed_b = std::chrono::duration<double>(std::chrono::steady_clock::now() - tb0).count();

        std::cout << "[stage3] " << pfx << "_" << mb << "m | batches=" << batches_run
                  << " | sel=" << num_selected << " | used=" << (static_cast<double>(used_bytes) / 1048576.0)
                  << "/" << mb << " MiB | net_gain=" << global_net_gain
                  << " | cb=" << (circuit_breaker ? 1 : 0)
                  << " | p_eff=" << cur_eval.p_eff
                  << " | bg_hit=" << (cur_eval.bg_hit_rate * 100.0) << "%"
                  << " | J(freq)=" << j_f << " | J(m2)=" << j_m2 << " | J(m3_g)=" << j_g
                  << " (" << elapsed_b << "s)\n";

        csv << pfx << "," << mb << "," << alpha << "," << beta << "," << gamma << ","
            << min_exp_cnt << "," << meta_tax_weight << ","
            << batches_run << "," << num_selected << "," << used_bytes << ","
            << (static_cast<double>(used_bytes) / 1048576.0) << ","
            << global_net_gain << "," << (circuit_breaker ? 1 : 0) << ","
            << cur_eval.p_eff << "," << cur_eval.bg_hit_rate << ","
            << cur_eval.sim.misses[mr] << "," << cur_eval.sim.misses[gr] << ","
            << cur_eval.sim.misses[rr] << ","
            << j_f << "," << j_m2 << "," << j_g << "," << elapsed_b << "\n";

        json_out << "    {\"budget_mib\": " << mb
                 << ", \"batches_run\": " << batches_run
                 << ", \"num_selected\": " << num_selected
                 << ", \"used_bytes\": " << used_bytes
                 << ", \"global_net_gain\": " << global_net_gain
                 << ", \"circuit_breaker\": " << (circuit_breaker ? "true" : "false")
                 << ", \"p_eff\": " << cur_eval.p_eff
                 << ", \"bg_hit_rate\": " << cur_eval.bg_hit_rate
                 << ", \"jaccard_vs_freq\": " << j_f
                 << ", \"jaccard_vs_m2\": " << j_m2
                 << ", \"jaccard_vs_m3_greedy\": " << j_g
                 << ", \"mask_path\": \"" << mask_path << "\"}"
                 << (bi + 1 < budgets.size() ? "," : "") << "\n";
    }
    json_out << "  ]\n}\n";
    std::ofstream jout(out_dir + "/" + pfx + "_summary.json", std::ios::trunc);
    jout << json_out.str();
    return 0;
} catch (const std::exception& e) {
    std::cerr << "Error: " << e.what() << "\n";
    return 1;
}
