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

struct ReplicaPlan {
    std::string label;
    std::string mode;
    double delta = 0.0;
    uint32_t align_bytes = 64;
    uint64_t budget_bytes = 0;
    uint64_t replica_bytes = 0;
    uint64_t num_selected = 0;
    std::vector<uint64_t> node_offsets;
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
    out.items.reserve(num_records * 12);
    for (uint64_t i = 0; i < num_records; ++i) {
        TraceExpansionHeader hdr{};
        fin.read(reinterpret_cast<char*>(&hdr), sizeof(hdr));
        if (!fin) {
            throw std::runtime_error("Unexpected EOF reading trace header");
        }
        const uint32_t off = static_cast<uint32_t>(out.items.size());
        if (hdr.count > 0) {
            out.items.resize(off + hdr.count);
            fin.read(reinterpret_cast<char*>(out.items.data() + off),
                     static_cast<std::streamsize>(hdr.count * sizeof(TraceAccessItem)));
            if (!fin) {
                throw std::runtime_error("Unexpected EOF reading trace items");
            }
        }
        out.expansions.push_back(TraceData::ExpansionRef{hdr.query_id, hdr.node_a, off, hdr.count});
    }
    return out;
}

std::vector<uint64_t>
load_freq_counts(const std::string& path, uint64_t n) {
    std::ifstream fin(path, std::ios::binary);
    if (!fin) {
        throw std::runtime_error("Cannot open freq file: " + path);
    }
    std::vector<uint64_t> counts(n, 0);
    fin.read(reinterpret_cast<char*>(counts.data()), static_cast<std::streamsize>(n * sizeof(uint64_t)));
    if (!fin) {
        throw std::runtime_error("Failed reading freq counts from: " + path);
    }
    return counts;
}

ReplicaPlan
build_plan(const LayoutData& layout,
           const std::string& label,
           const std::string& mode,
           double delta,
           uint32_t align_bytes,
           uint64_t budget_bytes,
           const std::vector<uint64_t>* freq_counts) {
    ReplicaPlan plan;
    plan.label = label;
    plan.mode = mode;
    plan.delta = delta;
    plan.align_bytes = align_bytes;
    plan.budget_bytes = budget_bytes;
    plan.node_offsets.assign(layout.total_nodes, kNoReplica);

    if (mode == "none" || (mode == "prefix" && delta <= 0.0)) {
        return plan;
    }

    std::vector<uint8_t> selected(layout.total_nodes, 0);
    if (mode == "prefix") {
        const uint64_t limit = std::min<uint64_t>(
            layout.total_nodes,
            static_cast<uint64_t>(std::floor(static_cast<double>(layout.total_nodes) * delta)));
        for (uint64_t i = 0; i < limit; ++i) {
            selected[i] = 1;
        }
    } else if (mode == "freq_file") {
        if (freq_counts == nullptr) {
            throw std::runtime_error("freq_file plan requires --freq-file");
        }
        struct Cand {
            double density;
            uint64_t freq;
            uint64_t cost;
            uint64_t id;
        };
        std::vector<Cand> cands;
        cands.reserve(layout.total_nodes);
        for (uint64_t id = 0; id < layout.total_nodes; ++id) {
            const uint64_t freq = (*freq_counts)[id];
            const uint32_t deg = layout.degree[id];
            if (freq == 0 || deg == 0) {
                continue;
            }
            const uint64_t raw_bytes = static_cast<uint64_t>(deg) * layout.code_size;
            const uint64_t slot_bytes =
                ((raw_bytes + align_bytes - 1) / align_bytes) * align_bytes;
            cands.push_back(Cand{static_cast<double>(freq) / static_cast<double>(slot_bytes),
                                 freq,
                                 slot_bytes,
                                 id});
        }
        std::sort(cands.begin(), cands.end(), [](const Cand& a, const Cand& b) {
            if (a.density != b.density) {
                return a.density > b.density;
            }
            if (a.freq != b.freq) {
                return a.freq > b.freq;
            }
            return a.id < b.id;
        });
        uint64_t used = 0;
        for (const auto& c : cands) {
            if (budget_bytes > 0 && used + c.cost > budget_bytes) {
                continue;
            }
            selected[c.id] = 1;
            used += c.cost;
        }
    } else if (mode == "mask_file") {
        // Expects freq_counts unused; mask loaded separately below.
        throw std::runtime_error("Use build_plan_from_mask for mask_file");
    } else {
        throw std::runtime_error("Unsupported plan mode: " + mode);
    }

    uint64_t offset = 0;
    for (uint64_t id = 0; id < layout.total_nodes; ++id) {
        if (!selected[id] || layout.degree[id] == 0) {
            continue;
        }
        const uint64_t raw_bytes = static_cast<uint64_t>(layout.degree[id]) * layout.code_size;
        const uint64_t slot_bytes = ((raw_bytes + align_bytes - 1) / align_bytes) * align_bytes;
        plan.node_offsets[id] = offset;
        offset += slot_bytes;
        plan.num_selected++;
    }
    plan.replica_bytes = offset;
    return plan;
}

ReplicaPlan
build_plan_from_mask_file(const LayoutData& layout,
                          const std::string& label,
                          const std::string& mask_path,
                          uint32_t align_bytes) {
    std::ifstream fin(mask_path, std::ios::binary);
    if (!fin) {
        throw std::runtime_error("Cannot open mask file: " + mask_path);
    }
    std::vector<uint8_t> selected(layout.total_nodes, 0);
    fin.read(reinterpret_cast<char*>(selected.data()),
             static_cast<std::streamsize>(layout.total_nodes));
    if (!fin) {
        throw std::runtime_error("Failed reading mask file: " + mask_path);
    }
    ReplicaPlan plan;
    plan.label = label;
    plan.mode = "mask_file";
    plan.delta = 0.0;
    plan.align_bytes = align_bytes;
    plan.node_offsets.assign(layout.total_nodes, kNoReplica);
    uint64_t offset = 0;
    for (uint64_t id = 0; id < layout.total_nodes; ++id) {
        if (!selected[id] || layout.degree[id] == 0) {
            continue;
        }
        const uint64_t raw_bytes = static_cast<uint64_t>(layout.degree[id]) * layout.code_size;
        const uint64_t slot_bytes = ((raw_bytes + align_bytes - 1) / align_bytes) * align_bytes;
        plan.node_offsets[id] = offset;
        offset += slot_bytes;
        plan.num_selected++;
    }
    plan.replica_bytes = offset;
    return plan;
}

SimStats
replay_plan(const LayoutData& layout,
            const TraceData& trace,
            const ReplicaPlan& plan,
            SetAssociativeLRU& cache,
            bool include_graph,
            bool include_meta,
            uint32_t max_queries) {
    cache.reset();
    const bool has_replicas = plan.num_selected > 0;
    const uint64_t code_size = layout.code_size;

    for (const auto& exp : trace.expansions) {
        if (max_queries > 0 && exp.query_id >= max_queries) {
            break;
        }
        if (exp.node_a == std::numeric_limits<uint32_t>::max()) {
            for (uint32_t i = 0; i < exp.count; ++i) {
                const uint32_t uid = trace.items[exp.offset + i].neighbor_id;
                cache.touch_range(layout.main_vaddr[uid], code_size, MemRegion::MAIN_CODE);
            }
            continue;
        }

        const uint32_t a = exp.node_a;
        if (include_graph) {
            const uint64_t graph_bytes =
                sizeof(uint32_t) + static_cast<uint64_t>(layout.degree[a]) * sizeof(uint32_t);
            const uint64_t graph_addr =
                kGraphBaseAddr + static_cast<uint64_t>(a) * layout.graph_stride;
            cache.touch_range(graph_addr, graph_bytes, MemRegion::GRAPH);
        }

        uint64_t rep_off = kNoReplica;
        if (has_replicas) {
            if (include_meta) {
                cache.touch_range(kMetaBaseAddr + static_cast<uint64_t>(a) * sizeof(uint64_t),
                                  sizeof(uint64_t),
                                  MemRegion::META);
            }
            rep_off = plan.node_offsets[a];
        }

        if (rep_off != kNoReplica) {
            const uint64_t slot_base = kReplicaBaseAddr + rep_off;
            for (uint32_t i = 0; i < exp.count; ++i) {
                const uint64_t raddr =
                    slot_base + static_cast<uint64_t>(trace.items[exp.offset + i].replica_slot) * code_size;
                cache.touch_range(raddr, code_size, MemRegion::REPLICA);
            }
        } else {
            for (uint32_t i = 0; i < exp.count; ++i) {
                const uint32_t uid = trace.items[exp.offset + i].neighbor_id;
                cache.touch_range(layout.main_vaddr[uid], code_size, MemRegion::MAIN_CODE);
            }
        }
    }
    return cache.stats();
}

std::vector<std::string>
split_csv_arg(const std::string& s) {
    std::vector<std::string> out;
    std::stringstream ss(s);
    std::string item;
    while (std::getline(ss, item, ',')) {
        if (!item.empty()) {
            out.push_back(item);
        }
    }
    return out;
}

}  // namespace

int
main(int argc, char** argv) {
    std::string trace_prefix;
    std::string freq_file;
    std::string deltas_str = "0.0,0.1,0.2,0.5,1.0";
    std::string align_str = "64";
    std::string cache_mib_str = "16";
    std::string budgets_mib_str;
    std::vector<std::pair<std::string, std::string>> mask_specs;
    std::string csv_out;
    uint32_t ways = 16;
    uint32_t max_queries = 0;
    bool include_graph = false;
    bool include_meta = true;
    bool pipt_page_hash = true;

    for (int i = 1; i < argc; ++i) {
        std::string arg = argv[i];
        auto next = [&](const char* name) -> std::string {
            if (i + 1 >= argc) {
                throw std::runtime_error(std::string("Missing value for ") + name);
            }
            return argv[++i];
        };
        if (arg == "--trace-prefix") trace_prefix = next("--trace-prefix");
        else if (arg == "--freq-file") freq_file = next("--freq-file");
        else if (arg == "--deltas") deltas_str = next("--deltas");
        else if (arg == "--aligns") align_str = next("--aligns");
        else if (arg == "--cache-mibs") cache_mib_str = next("--cache-mibs");
        else if (arg == "--budgets-mib") budgets_mib_str = next("--budgets-mib");
        else if (arg == "--mask-spec") {
            const std::string spec = next("--mask-spec");
            const auto pos = spec.find('=');
            if (pos == std::string::npos || pos == 0 || pos + 1 >= spec.size()) {
                throw std::runtime_error("--mask-spec requires label=path");
            }
            mask_specs.emplace_back(spec.substr(0, pos), spec.substr(pos + 1));
        }
        else if (arg == "--ways") ways = static_cast<uint32_t>(std::stoul(next("--ways")));
        else if (arg == "--max-queries") max_queries = static_cast<uint32_t>(std::stoul(next("--max-queries")));
        else if (arg == "--include-graph") include_graph = (std::stoi(next("--include-graph")) != 0);
        else if (arg == "--include-meta") include_meta = (std::stoi(next("--include-meta")) != 0);
        else if (arg == "--pipt-hash") pipt_page_hash = (std::stoi(next("--pipt-hash")) != 0);
        else if (arg == "--csv-out") csv_out = next("--csv-out");
        else if (arg == "--help" || arg == "-h") {
            std::cout << "Usage: replay_lru --trace-prefix PREFIX [--deltas 0,0.1,0.2,0.5,1.0] "
                      << "[--aligns 64] [--cache-mibs 16] [--ways 16] [--include-graph 0|1] "
                      << "[--freq-file FILE --budgets-mib 8,16] [--max-queries N] [--csv-out PATH]\n";
            return 0;
        } else {
            throw std::runtime_error("Unknown argument: " + arg);
        }
    }

    if (trace_prefix.empty()) {
        throw std::runtime_error("--trace-prefix is required");
    }

    const auto t0 = std::chrono::steady_clock::now();
    LayoutData layout = load_layout(trace_prefix + ".layout.bin");
    TraceData trace = load_trace(trace_prefix + ".trace.bin");
    const double load_sec = std::chrono::duration<double>(std::chrono::steady_clock::now() - t0).count();
    std::cout << "[load] nodes=" << layout.total_nodes << " code_size=" << layout.code_size
              << " max_degree=" << layout.max_degree << " expansions=" << trace.expansions.size()
              << " accesses=" << trace.items.size() << " in " << std::fixed << std::setprecision(2)
              << load_sec << "s\n";

    std::vector<uint64_t> freq_counts;
    const std::vector<uint64_t>* freq_ptr = nullptr;
    if (!freq_file.empty()) {
        freq_counts = load_freq_counts(freq_file, layout.total_nodes);
        freq_ptr = &freq_counts;
    }

    std::vector<ReplicaPlan> plans;
    plans.push_back(build_plan(layout, "none_d0.0", "none", 0.0, 64, 0, nullptr));
    for (const auto& a_s : split_csv_arg(align_str)) {
        const uint32_t align = static_cast<uint32_t>(std::stoul(a_s));
        for (const auto& d_s : split_csv_arg(deltas_str)) {
            const double delta = std::stod(d_s);
            if (delta <= 0.0) {
                continue;
            }
            std::ostringstream lbl;
            lbl << "prefix_d" << d_s << "_a" << align;
            plans.push_back(build_plan(layout, lbl.str(), "prefix", delta, align, 0, nullptr));
        }
    }
    if (freq_ptr != nullptr && !budgets_mib_str.empty()) {
        for (const auto& b_s : split_csv_arg(budgets_mib_str)) {
            const uint64_t b_mib = std::stoull(b_s);
            plans.push_back(build_plan(layout,
                                       "freq_" + b_s + "MiB_a64",
                                       "freq_file",
                                       0.0,
                                       64,
                                       b_mib * 1024ULL * 1024ULL,
                                       freq_ptr));
        }
    }
    for (const auto& ms : mask_specs) {
        plans.push_back(build_plan_from_mask_file(layout, ms.first, ms.second, 64));
    }

    std::ofstream csv;
    if (!csv_out.empty()) {
        std::filesystem::create_directories(std::filesystem::path(csv_out).parent_path());
        csv.open(csv_out, std::ios::trunc);
        if (!csv) {
            throw std::runtime_error("Cannot open csv-out: " + csv_out);
        }
        csv << "cache_mib,ways,include_graph,case,mode,delta,align,num_selected,replica_bytes,"
               "total_accesses,main_accesses,main_hits,main_misses,main_hit_rate,"
               "main_compulsory_misses,main_evicted_by_replica,main_evicted_by_other,"
               "evictions_of_main_by_replica,replica_accesses,replica_hits,replica_misses,"
               "graph_accesses,graph_hits,graph_misses\n";
    }

    for (const auto& c_s : split_csv_arg(cache_mib_str)) {
        const uint64_t cache_mib = std::stoull(c_s);
        SetAssociativeLRU cache(cache_mib * 1024ULL * 1024ULL, 64, ways, pipt_page_hash);
        std::cout << "\n=== LRU Replay (L3=" << cache_mib << " MiB, " << ways
                  << "-way, include_graph=" << (include_graph ? 1 : 0) << ") ===\n";
        for (const auto& plan : plans) {
            const auto tr0 = std::chrono::steady_clock::now();
            SimStats st = replay_plan(layout, trace, plan, cache, include_graph, include_meta, max_queries);
            const double rep_sec =
                std::chrono::duration<double>(std::chrono::steady_clock::now() - tr0).count();
            const size_t mr = static_cast<size_t>(MemRegion::MAIN_CODE);
            const size_t rr = static_cast<size_t>(MemRegion::REPLICA);
            const size_t gr = static_cast<size_t>(MemRegion::GRAPH);
            const double rep_mib = static_cast<double>(plan.replica_bytes) / (1024.0 * 1024.0);
            const double main_hr = st.region_hit_rate(MemRegion::MAIN_CODE) * 100.0;

            std::cout << std::left << std::setw(18) << plan.label << std::right
                      << " | rep=" << std::setw(6) << std::fixed << std::setprecision(1) << rep_mib << " MiB"
                      << " | main_acc=" << std::setw(9) << st.accesses[mr]
                      << " | main_hit=" << std::setw(5) << std::setprecision(2) << main_hr << "%"
                      << " | main_miss=" << std::setw(8) << st.misses[mr]
                      << " | ev_by_rep=" << std::setw(8) << st.main_evicted_by_replica
                      << " | ev_by_oth=" << std::setw(8) << st.main_evicted_by_other
                      << " | rep_miss=" << std::setw(8) << st.misses[rr]
                      << " (" << std::setprecision(2) << rep_sec << "s)\n";

            if (csv.is_open()) {
                csv << cache_mib << "," << ways << "," << (include_graph ? 1 : 0) << ","
                    << plan.label << "," << plan.mode << "," << plan.delta << ","
                    << plan.align_bytes << "," << plan.num_selected << "," << plan.replica_bytes << ","
                    << st.total_accesses << "," << st.accesses[mr] << "," << st.hits[mr] << ","
                    << st.misses[mr] << "," << std::setprecision(6) << st.region_hit_rate(MemRegion::MAIN_CODE) << ","
                    << st.main_compulsory_misses << "," << st.main_evicted_by_replica << ","
                    << st.main_evicted_by_other << "," << st.evictions_of_main_by[rr] << ","
                    << st.accesses[rr] << "," << st.hits[rr] << "," << st.misses[rr] << ","
                    << st.accesses[gr] << "," << st.hits[gr] << "," << st.misses[gr] << "\n";
            }
        }
    }
    return 0;
}
