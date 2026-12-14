#include <vsag/vsag.h>

#include <algorithm>
#include <chrono>
#include <cmath>
#include <cstdint>
#include <filesystem>
#include <fstream>
#include <iomanip>
#include <iostream>
#include <numeric>
#include <random>
#include <sstream>
#include <stdexcept>
#include <string>
#include <unordered_set>
#include <vector>

extern "C" {
void
vsag_exp_set_bucket_timing(bool enable);
void
vsag_exp_begin_freq_trace(uint64_t num_nodes);
void
vsag_exp_end_freq_trace(uint64_t* out_counts, uint64_t num_nodes);
void
vsag_exp_begin_access_trace(const char* trace_path);
void
vsag_exp_end_access_trace(uint64_t* out_num_records, uint64_t* out_num_queries);
void
vsag_exp_reset_search_stats();
void
vsag_exp_get_search_stats(uint64_t* dist_cmp, uint64_t* hops);
void
vsag_exp_get_search_stats_v2(uint64_t* dist_cmp,
                             uint64_t* hops,
                             uint64_t* replica_hits,
                             uint64_t* replica_fallbacks);
void
vsag_exp_get_search_stats_v3(uint64_t* dist_cmp,
                             uint64_t* hops,
                             uint64_t* replica_hits,
                             uint64_t* replica_fallbacks,
                             uint64_t* hit_ns,
                             uint64_t* fallback_ns,
                             uint64_t* hit_dist_cmp,
                             uint64_t* fallback_dist_cmp);
}

namespace {

using Clock = std::chrono::steady_clock;
constexpr uint32_t kSyntheticCacheMagic = 0x56534731U;

struct BenchConfig {
    std::string mode = "synthetic";
    std::string dataset_name = "synthetic_20k";
    std::string variant = "hgraph_sq8_baseline";
    std::string quantization = "sq8";

    int64_t n = 20000;
    int64_t nq = 300;
    int64_t query_offset = 0;
    int64_t dim = 128;
    int64_t topk = 10;
    uint64_t seed = 20261109ULL;

    int64_t max_degree = 26;
    int64_t ef_construction = 100;
    int64_t build_threads = 1;

    std::vector<int64_t> ef_list = {32, 64, 100, 128, 256};
    int repeats = 3;
    int warmup = 1;
    int64_t profile_ef = 0;

    std::string data_cache;
    std::string base_path;
    std::string query_path;
    std::string gt_path;
    std::string save_index_path;
    std::string load_index_path;
    std::string save_ids_dir;
    std::string csv_out;
    std::string summary_json;
    bool build_only = false;

    std::string replica_mode = "none";
    double replica_delta = 0.0;
    uint32_t replica_align = 64;
    std::string replica_freq_file;
    std::string replica_score_file;
    std::string replica_mask_file;
    std::string replica_plan_file;
    uint32_t prefetch_depth_code = 0;
    uint64_t replica_budget_bytes = 0;
    uint64_t replica_threshold_bytes = 4096;
    uint64_t replica_seed = 20261208ULL;
    std::string replica_ref_mode;
    std::string replica_export_mask;
    std::string reorder_mode = "none";
    std::string sample_freq_out;
    std::string trace_out;
    bool bucket_timing = false;
};

struct DatasetBundle {
    int64_t n = 0;
    int64_t nq = 0;
    int64_t dim = 0;
    int64_t k = 10;
    std::vector<float> base;
    std::vector<float> queries;
    std::vector<int64_t> truth;
};

float
l2_sqr(const float* a, const float* b, int64_t dim) {
    float acc = 0.0F;
    for (int64_t i = 0; i < dim; ++i) {
        const float d = a[i] - b[i];
        acc += d * d;
    }
    return acc;
}

std::vector<int64_t>
parse_ef_list(const std::string& raw) {
    std::vector<int64_t> out;
    std::stringstream ss(raw);
    std::string item;
    while (std::getline(ss, item, ',')) {
        if (!item.empty()) {
            out.push_back(std::stoll(item));
        }
    }
    if (out.empty()) {
        throw std::runtime_error("ef-list cannot be empty");
    }
    return out;
}

template <class T>
void
read_exact(std::istream& in, T* ptr, size_t count) {
    in.read(reinterpret_cast<char*>(ptr), static_cast<std::streamsize>(count * sizeof(T)));
    if (!in) {
        throw std::runtime_error("Failed reading binary stream");
    }
}

template <class T>
void
write_exact(std::ostream& out, const T* ptr, size_t count) {
    out.write(reinterpret_cast<const char*>(ptr), static_cast<std::streamsize>(count * sizeof(T)));
    if (!out) {
        throw std::runtime_error("Failed writing binary stream");
    }
}

void
compute_exact_gt(DatasetBundle& data) {
    data.truth.resize(static_cast<size_t>(data.nq) * static_cast<size_t>(data.k));
    std::vector<std::pair<float, int64_t>> dists(static_cast<size_t>(data.n));
    for (int64_t q = 0; q < data.nq; ++q) {
        const float* qvec = data.queries.data() + q * data.dim;
        for (int64_t i = 0; i < data.n; ++i) {
            dists[static_cast<size_t>(i)] = {l2_sqr(qvec, data.base.data() + i * data.dim, data.dim), i};
        }
        std::partial_sort(dists.begin(), dists.begin() + data.k, dists.end());
        for (int64_t j = 0; j < data.k; ++j) {
            data.truth[static_cast<size_t>(q * data.k + j)] = dists[static_cast<size_t>(j)].second;
        }
    }
}

bool
try_load_synthetic_cache(const std::string& path,
                         int64_t expected_n,
                         int64_t expected_nq,
                         int64_t expected_dim,
                         int64_t expected_k,
                         uint64_t expected_seed,
                         DatasetBundle& out) {
    if (path.empty() || !std::filesystem::exists(path)) {
        return false;
    }
    std::ifstream in(path, std::ios::binary);
    if (!in) {
        return false;
    }
    uint32_t magic = 0;
    uint64_t seed = 0;
    int64_t n = 0;
    int64_t nq = 0;
    int64_t dim = 0;
    int64_t k = 0;
    read_exact(in, &magic, 1);
    read_exact(in, &seed, 1);
    read_exact(in, &n, 1);
    read_exact(in, &nq, 1);
    read_exact(in, &dim, 1);
    read_exact(in, &k, 1);
    if (magic != kSyntheticCacheMagic || seed != expected_seed || n != expected_n ||
        nq != expected_nq || dim != expected_dim || k != expected_k) {
        return false;
    }
    out.n = n;
    out.nq = nq;
    out.dim = dim;
    out.k = k;
    out.base.resize(static_cast<size_t>(n) * static_cast<size_t>(dim));
    out.queries.resize(static_cast<size_t>(nq) * static_cast<size_t>(dim));
    out.truth.resize(static_cast<size_t>(nq) * static_cast<size_t>(k));
    read_exact(in, out.base.data(), out.base.size());
    read_exact(in, out.queries.data(), out.queries.size());
    read_exact(in, out.truth.data(), out.truth.size());
    return true;
}

void
save_synthetic_cache(const std::string& path, uint64_t seed, const DatasetBundle& data) {
    if (path.empty()) {
        return;
    }
    std::filesystem::create_directories(std::filesystem::path(path).parent_path());
    std::ofstream out(path, std::ios::binary);
    if (!out) {
        throw std::runtime_error("Cannot open cache file for write: " + path);
    }
    const uint32_t magic = kSyntheticCacheMagic;
    write_exact(out, &magic, 1);
    write_exact(out, &seed, 1);
    write_exact(out, &data.n, 1);
    write_exact(out, &data.nq, 1);
    write_exact(out, &data.dim, 1);
    write_exact(out, &data.k, 1);
    write_exact(out, data.base.data(), data.base.size());
    write_exact(out, data.queries.data(), data.queries.size());
    write_exact(out, data.truth.data(), data.truth.size());
}

std::vector<float>
load_fvecs(const std::string& path, int64_t offset, int64_t max_count, int64_t& dim_out, int64_t& count_out) {
    std::ifstream in(path, std::ios::binary);
    if (!in) {
        throw std::runtime_error("Cannot open fvecs file: " + path);
    }
    int32_t dim32 = 0;
    read_exact(in, &dim32, 1);
    if (dim32 <= 0) {
        throw std::runtime_error("Invalid dim in fvecs: " + path);
    }
    dim_out = dim32;
    in.seekg(0, std::ios::end);
    const auto file_bytes = static_cast<int64_t>(in.tellg());
    const int64_t record_bytes = 4 + dim_out * 4;
    if (file_bytes % record_bytes != 0) {
        throw std::runtime_error("Corrupt fvecs file length: " + path);
    }
    const int64_t total_count = file_bytes / record_bytes;
    if (offset < 0 || offset >= total_count) {
        throw std::runtime_error("fvecs offset out of range: " + path);
    }
    count_out = (max_count > 0) ? std::min(max_count, total_count - offset) : (total_count - offset);
    std::vector<float> out(static_cast<size_t>(count_out) * static_cast<size_t>(dim_out));
    in.seekg(offset * record_bytes, std::ios::beg);
    for (int64_t i = 0; i < count_out; ++i) {
        int32_t d = 0;
        read_exact(in, &d, 1);
        if (d != dim32) {
            throw std::runtime_error("Inconsistent dim inside fvecs: " + path);
        }
        read_exact(in, out.data() + static_cast<size_t>(i) * static_cast<size_t>(dim_out), static_cast<size_t>(dim_out));
    }
    return out;
}

std::vector<int64_t>
load_ivecs_gt(const std::string& path, int64_t offset, int64_t expected_nq, int64_t topk) {
    std::ifstream in(path, std::ios::binary);
    if (!in) {
        throw std::runtime_error("Cannot open ivecs file: " + path);
    }
    int32_t gt_k = 0;
    read_exact(in, &gt_k, 1);
    if (gt_k < topk) {
        throw std::runtime_error("ivecs groundtruth width smaller than topk");
    }
    in.seekg(0, std::ios::end);
    const auto file_bytes = static_cast<int64_t>(in.tellg());
    const int64_t record_bytes = 4 + static_cast<int64_t>(gt_k) * 4;
    if (file_bytes % record_bytes != 0) {
        throw std::runtime_error("Corrupt ivecs file length: " + path);
    }
    const int64_t total_count = file_bytes / record_bytes;
    if (offset + expected_nq > total_count) {
        throw std::runtime_error("ivecs count smaller than requested query range");
    }
    std::vector<int64_t> out(static_cast<size_t>(expected_nq) * static_cast<size_t>(topk));
    std::vector<int32_t> row(static_cast<size_t>(gt_k));
    in.seekg(offset * record_bytes, std::ios::beg);
    for (int64_t q = 0; q < expected_nq; ++q) {
        int32_t k = 0;
        read_exact(in, &k, 1);
        if (k != gt_k) {
            throw std::runtime_error("Inconsistent k inside ivecs: " + path);
        }
        read_exact(in, row.data(), static_cast<size_t>(gt_k));
        for (int64_t j = 0; j < topk; ++j) {
            out[static_cast<size_t>(q * topk + j)] = static_cast<int64_t>(row[static_cast<size_t>(j)]);
        }
    }
    return out;
}

void
write_ivecs_gt(const std::string& path, const std::vector<int64_t>& truth, int64_t nq, int64_t k) {
    std::filesystem::create_directories(std::filesystem::path(path).parent_path());
    std::ofstream out(path, std::ios::binary);
    if (!out) {
        throw std::runtime_error("Cannot open ivecs for write: " + path);
    }
    const auto k32 = static_cast<int32_t>(k);
    std::vector<int32_t> row(static_cast<size_t>(k));
    for (int64_t q = 0; q < nq; ++q) {
        write_exact(out, &k32, 1);
        for (int64_t j = 0; j < k; ++j) {
            row[static_cast<size_t>(j)] = static_cast<int32_t>(truth[static_cast<size_t>(q * k + j)]);
        }
        write_exact(out, row.data(), static_cast<size_t>(k));
    }
}

DatasetBundle
load_dataset(const BenchConfig& cfg) {
    DatasetBundle data;
    data.k = cfg.topk;
    if (cfg.mode == "synthetic") {
        if (try_load_synthetic_cache(
                cfg.data_cache, cfg.n, cfg.nq, cfg.dim, cfg.topk, cfg.seed, data)) {
            std::cerr << "[data] Loaded synthetic cache: " << cfg.data_cache << "\n";
            return data;
        }
        data.n = cfg.n;
        data.nq = cfg.nq;
        data.dim = cfg.dim;
        data.base.resize(static_cast<size_t>(data.n) * static_cast<size_t>(data.dim));
        data.queries.resize(static_cast<size_t>(data.nq) * static_cast<size_t>(data.dim));
        std::mt19937_64 rng(cfg.seed);
        std::uniform_real_distribution<float> dist(0.0F, 1.0F);
        for (float& v : data.base) {
            v = dist(rng);
        }
        for (float& v : data.queries) {
            v = dist(rng);
        }
        std::cerr << "[data] Computing exact top-" << data.k << " GT for synthetic " << data.n
                  << "x" << data.dim << " (" << data.nq << " queries)...\n";
        compute_exact_gt(data);
        save_synthetic_cache(cfg.data_cache, cfg.seed, data);
        return data;
    }
    if (cfg.mode == "fvecs") {
        if (cfg.base_path.empty()) {
            throw std::runtime_error("fvecs mode requires --base");
        }
        int64_t base_dim = 0;
        data.base = load_fvecs(cfg.base_path, 0, cfg.n, base_dim, data.n);
        data.dim = base_dim;
        if (cfg.build_only) {
            return data;
        }
        if (cfg.query_path.empty()) {
            throw std::runtime_error("fvecs mode requires --query unless --build-only");
        }
        int64_t query_dim = 0;
        data.queries = load_fvecs(cfg.query_path, cfg.query_offset, cfg.nq, query_dim, data.nq);
        if (base_dim != query_dim) {
            throw std::runtime_error("Base and query dimensions mismatch");
        }
        if (!cfg.gt_path.empty() && std::filesystem::exists(cfg.gt_path)) {
            data.truth = load_ivecs_gt(cfg.gt_path, cfg.query_offset, data.nq, data.k);
            std::cerr << "[data] Loaded GT from " << cfg.gt_path << "\n";
        } else {
            std::cerr << "[data] Computing exact top-" << data.k << " GT for " << data.n << "x"
                      << data.dim << " (" << data.nq << " queries)...\n";
            compute_exact_gt(data);
            if (!cfg.gt_path.empty() && cfg.query_offset == 0) {
                write_ivecs_gt(cfg.gt_path, data.truth, data.nq, data.k);
                std::cerr << "[data] Saved computed GT to " << cfg.gt_path << "\n";
            }
        }
        return data;
    }
    throw std::runtime_error("Unsupported --mode: " + cfg.mode);
}

std::string
build_index_params_json(const BenchConfig& cfg, int64_t dim) {
    std::ostringstream oss;
    oss << "{\n"
        << "  \"dtype\": \"float32\",\n"
        << "  \"metric_type\": \"l2\",\n"
        << "  \"dim\": " << dim << ",\n"
        << "  \"index_param\": {\n"
        << "    \"base_quantization_type\": \"" << cfg.quantization << "\",\n"
        << "    \"max_degree\": " << cfg.max_degree << ",\n"
        << "    \"ef_construction\": " << cfg.ef_construction << ",\n"
        << "    \"build_thread_count\": " << cfg.build_threads << ",\n"
        << "    \"use_reorder\": false,\n"
        << "    \"use_elp_optimizer\": false,\n"
        << "    \"ignore_reorder\": true\n"
        << "  }\n"
        << "}";
    return oss.str();
}

BenchConfig
parse_args(int argc, char** argv) {
    BenchConfig cfg;
    for (int i = 1; i < argc; ++i) {
        const std::string arg = argv[i];
        auto next = [&]() -> std::string {
            if (i + 1 >= argc) {
                throw std::runtime_error("Missing value for argument: " + arg);
            }
            return argv[++i];
        };
        if (arg == "--mode") cfg.mode = next();
        else if (arg == "--dataset-name") cfg.dataset_name = next();
        else if (arg == "--variant") cfg.variant = next();
        else if (arg == "--quantization") cfg.quantization = next();
        else if (arg == "--n") cfg.n = std::stoll(next());
        else if (arg == "--nq") cfg.nq = std::stoll(next());
        else if (arg == "--query-offset") cfg.query_offset = std::stoll(next());
        else if (arg == "--dim") cfg.dim = std::stoll(next());
        else if (arg == "--topk") cfg.topk = std::stoll(next());
        else if (arg == "--seed") cfg.seed = std::stoull(next());
        else if (arg == "--max-degree") cfg.max_degree = std::stoll(next());
        else if (arg == "--ef-construction") cfg.ef_construction = std::stoll(next());
        else if (arg == "--build-threads") cfg.build_threads = std::stoll(next());
        else if (arg == "--ef-list") cfg.ef_list = parse_ef_list(next());
        else if (arg == "--repeats") cfg.repeats = std::stoi(next());
        else if (arg == "--warmup") cfg.warmup = std::stoi(next());
        else if (arg == "--profile-ef") cfg.profile_ef = std::stoll(next());
        else if (arg == "--data-cache") cfg.data_cache = next();
        else if (arg == "--base") cfg.base_path = next();
        else if (arg == "--query") cfg.query_path = next();
        else if (arg == "--gt") cfg.gt_path = next();
        else if (arg == "--save-index") cfg.save_index_path = next();
        else if (arg == "--load-index") cfg.load_index_path = next();
        else if (arg == "--save-ids-dir") cfg.save_ids_dir = next();
        else if (arg == "--csv-out") cfg.csv_out = next();
        else if (arg == "--summary-json") cfg.summary_json = next();
        else if (arg == "--build-only") cfg.build_only = true;
        else if (arg == "--replica-mode") cfg.replica_mode = next();
        else if (arg == "--replica-delta") cfg.replica_delta = std::stod(next());
        else if (arg == "--replica-align") cfg.replica_align = static_cast<uint32_t>(std::stoul(next()));
        else if (arg == "--replica-freq-file") cfg.replica_freq_file = next();
        else if (arg == "--replica-score-file") cfg.replica_score_file = next();
        else if (arg == "--replica-mask-file") cfg.replica_mask_file = next();
        else if (arg == "--replica-plan-file") cfg.replica_plan_file = next();
        else if (arg == "--prefetch-depth-code") cfg.prefetch_depth_code = static_cast<uint32_t>(std::stoul(next()));
        else if (arg == "--replica-budget-bytes") cfg.replica_budget_bytes = std::stoull(next());
        else if (arg == "--replica-threshold") cfg.replica_threshold_bytes = std::stoull(next());
        else if (arg == "--replica-seed") cfg.replica_seed = std::stoull(next());
        else if (arg == "--replica-ref-mode") cfg.replica_ref_mode = next();
        else if (arg == "--replica-export-mask") cfg.replica_export_mask = next();
        else if (arg == "--reorder-mode") cfg.reorder_mode = next();
        else if (arg == "--sample-freq-out") cfg.sample_freq_out = next();
        else if (arg == "--trace-out") cfg.trace_out = next();
        else if (arg == "--bucket-timing") cfg.bucket_timing = true;
        else throw std::runtime_error("Unknown argument: " + arg);
    }
    return cfg;
}

}  // namespace

int
main(int argc, char** argv) try {
    const BenchConfig cfg = parse_args(argc, argv);
    const DatasetBundle data = load_dataset(cfg);

    vsag::init();
    vsag::Resource resource(vsag::Engine::CreateDefaultAllocator(), nullptr);
    vsag::Engine engine(&resource);

    const std::string build_json = build_index_params_json(cfg, data.dim);
    auto index_expected = engine.CreateIndex("hgraph", build_json);
    if (!index_expected.has_value()) {
        throw std::runtime_error("CreateIndex failed: " + index_expected.error().message);
    }
    auto index = index_expected.value();

    double build_seconds = 0.0;
    bool loaded_from_disk = false;
    if (!cfg.load_index_path.empty() && std::filesystem::exists(cfg.load_index_path)) {
        const auto t0 = Clock::now();
        std::ifstream in(cfg.load_index_path, std::ios::binary);
        auto res = index->Deserialize(in);
        if (!res.has_value()) {
            throw std::runtime_error("Deserialize failed: " + res.error().message);
        }
        build_seconds = std::chrono::duration<double>(Clock::now() - t0).count();
        loaded_from_disk = true;
        std::cerr << "[index] Loaded serialized index from " << cfg.load_index_path << " in "
                  << build_seconds << "s\n";
    } else {
        std::vector<int64_t> ids(static_cast<size_t>(data.n));
        std::iota(ids.begin(), ids.end(), 0);
        auto base_ds = vsag::Dataset::Make();
        base_ds->NumElements(data.n)
            ->Dim(data.dim)
            ->Ids(ids.data())
            ->Float32Vectors(data.base.data())
            ->Owner(false);

        const auto t0 = Clock::now();
        auto build_res = index->Build(base_ds);
        build_seconds = std::chrono::duration<double>(Clock::now() - t0).count();
        if (!build_res.has_value()) {
            throw std::runtime_error("Build failed: " + build_res.error().message);
        }
        std::cerr << "[index] Built HGraph (" << index->GetNumElements() << " elements) in "
                  << build_seconds << "s, memory=" << index->GetMemoryUsage() << " bytes\n";
    }

    std::string reorder_stats_json = "{}";
    if (cfg.reorder_mode != "none") {
        reorder_stats_json = index->ReorderGraph("{\"mode\": \"" + cfg.reorder_mode + "\"}");
        std::cerr << "[reorder] Applied " << cfg.reorder_mode << ": " << reorder_stats_json << "\n";
    }

    if (!cfg.save_index_path.empty() &&
        (!loaded_from_disk || cfg.reorder_mode != "none" ||
         cfg.save_index_path != cfg.load_index_path)) {
        std::filesystem::create_directories(std::filesystem::path(cfg.save_index_path).parent_path());
        std::ofstream out(cfg.save_index_path, std::ios::binary);
        auto ser_res = index->Serialize(out);
        if (!ser_res.has_value()) {
            throw std::runtime_error("Serialize failed: " + ser_res.error().message);
        }
        std::cerr << "[index] Saved serialized index to " << cfg.save_index_path << "\n";
    }

    const int64_t index_mem_bytes = index->GetMemoryUsage();
    if (index->GetNumElements() != data.n) {
        throw std::runtime_error("Index element count mismatch");
    }
    if (cfg.build_only) {
        if (!cfg.summary_json.empty()) {
            std::filesystem::create_directories(std::filesystem::path(cfg.summary_json).parent_path());
            std::ofstream s_out(cfg.summary_json);
            s_out << "{\n"
                  << "  \"dataset\": \"" << cfg.dataset_name << "\",\n"
                  << "  \"variant\": \"" << cfg.variant << "\",\n"
                  << "  \"quantization\": \"" << cfg.quantization << "\",\n"
                  << "  \"n\": " << data.n << ",\n"
                  << "  \"dim\": " << data.dim << ",\n"
                  << "  \"max_degree\": " << cfg.max_degree << ",\n"
                  << "  \"ef_construction\": " << cfg.ef_construction << ",\n"
                  << "  \"build_threads\": " << cfg.build_threads << ",\n"
                  << "  \"build_seconds\": " << std::setprecision(9) << build_seconds << ",\n"
                  << "  \"index_mem_bytes\": " << index_mem_bytes << ",\n"
                  << "  \"reorder_mode\": \"" << cfg.reorder_mode << "\",\n"
                  << "  \"reorder_stats\": " << reorder_stats_json << "\n"
                  << "}\n";
        }
        engine.Shutdown();
        return 0;
    }

    std::string replica_stats_json = "{}";
    if (!cfg.sample_freq_out.empty()) {
        std::vector<vsag::DatasetPtr> sample_qds(static_cast<size_t>(data.nq));
        for (int64_t q = 0; q < data.nq; ++q) {
            auto qds = vsag::Dataset::Make();
            qds->NumElements(1)
                ->Dim(data.dim)
                ->Float32Vectors(data.queries.data() + q * data.dim)
                ->Owner(false);
            sample_qds[static_cast<size_t>(q)] = qds;
        }
        const int64_t sample_ef = cfg.ef_list.at(0);
        const std::string search_params =
            "{\"hgraph\": {\"ef_search\": " + std::to_string(sample_ef) + "}}";
        vsag_exp_set_bucket_timing(false);
        vsag_exp_begin_freq_trace(static_cast<uint64_t>(data.n));
        for (int64_t q = 0; q < data.nq; ++q) {
            auto res = index->KnnSearch(sample_qds[static_cast<size_t>(q)], cfg.topk, search_params);
            if (!res.has_value()) {
                throw std::runtime_error("Freq sample search failed: " + res.error().message);
            }
        }
        std::vector<uint64_t> counts(static_cast<size_t>(data.n), 0);
        vsag_exp_end_freq_trace(counts.data(), counts.size());
        std::filesystem::create_directories(std::filesystem::path(cfg.sample_freq_out).parent_path());
        std::ofstream fout(cfg.sample_freq_out, std::ios::binary);
        write_exact(fout, counts.data(), counts.size());
        uint64_t nonzero = 0;
        uint64_t sum_cmp = 0;
        for (uint64_t c : counts) {
            if (c > 0) {
                nonzero++;
                sum_cmp += c;
            }
        }
        std::cerr << "[sample_freq] Wrote " << counts.size() << " node counts (nonzero=" << nonzero
                  << ", total_dist_cmp=" << sum_cmp << ") to " << cfg.sample_freq_out << "\n";
        engine.Shutdown();
        return 0;
    }

    if (!cfg.trace_out.empty()) {
        const std::filesystem::path layout_path(cfg.trace_out + ".layout.bin");
        const std::filesystem::path trace_path(cfg.trace_out + ".trace.bin");
        if (layout_path.has_parent_path()) {
            std::filesystem::create_directories(layout_path.parent_path());
        }
        const std::string layout_cfg =
            "{\"mode\": \"export_layout\", \"out_path\": \"" + layout_path.string() + "\"}";
        index->ConfigureReplicas(layout_cfg);

        std::vector<vsag::DatasetPtr> trace_qds(static_cast<size_t>(data.nq));
        for (int64_t q = 0; q < data.nq; ++q) {
            auto qds = vsag::Dataset::Make();
            qds->NumElements(1)
                ->Dim(data.dim)
                ->Float32Vectors(data.queries.data() + q * data.dim)
                ->Owner(false);
            trace_qds[static_cast<size_t>(q)] = qds;
        }
        const int64_t trace_ef = cfg.ef_list.at(0);
        const std::string search_params =
            "{\"hgraph\": {\"ef_search\": " + std::to_string(trace_ef) + "}}";
        vsag_exp_set_bucket_timing(false);
        vsag_exp_begin_access_trace(trace_path.c_str());
        for (int64_t q = 0; q < data.nq; ++q) {
            auto res = index->KnnSearch(trace_qds[static_cast<size_t>(q)], cfg.topk, search_params);
            if (!res.has_value()) {
                throw std::runtime_error("Trace search failed: " + res.error().message);
            }
        }
        uint64_t num_records = 0;
        uint64_t num_queries = 0;
        vsag_exp_end_access_trace(&num_records, &num_queries);
        std::cerr << "[trace] Exported layout=" << layout_path << " trace=" << trace_path
                  << " (queries=" << num_queries << ", records=" << num_records << ", ef=" << trace_ef
                  << ")\n";
        engine.Shutdown();
        return 0;
    }

    std::string effective_replica_mode = cfg.replica_mode;
    if (effective_replica_mode == "mask_file" && !cfg.replica_mask_file.empty()) {
        std::ifstream mfin(cfg.replica_mask_file, std::ios::binary);
        if (!mfin) {
            throw std::runtime_error("Cannot open replica_mask_file: " + cfg.replica_mask_file);
        }
        bool any_selected = false;
        char buf[65536];
        while (mfin.read(buf, sizeof(buf)) || mfin.gcount() > 0) {
            const std::streamsize got = mfin.gcount();
            for (std::streamsize i = 0; i < got; ++i) {
                if (buf[i] != 0) {
                    any_selected = true;
                    break;
                }
            }
            if (any_selected) {
                break;
            }
        }
        if (!any_selected) {
            std::cerr << "[replica] Empty mask_file (circuit breaker); disabling replica_table "
                         "(mode=none) to avoid node_offsets metadata tax.\n";
            if (!cfg.replica_export_mask.empty()) {
                std::filesystem::copy_file(cfg.replica_mask_file,
                                           cfg.replica_export_mask,
                                           std::filesystem::copy_options::overwrite_existing);
            }
            effective_replica_mode = "none";
        }
    }

    if (effective_replica_mode != "none" || cfg.prefetch_depth_code > 0) {
        std::ostringstream rcfg;
        rcfg << "{\"mode\": \"" << effective_replica_mode << "\", \"delta\": " << cfg.replica_delta
             << ", \"align_bytes\": " << cfg.replica_align
             << ", \"budget_bytes\": " << cfg.replica_budget_bytes
             << ", \"threshold_bytes\": " << cfg.replica_threshold_bytes
             << ", \"seed\": " << cfg.replica_seed;
        if (cfg.prefetch_depth_code > 0) {
            rcfg << ", \"prefetch_depth_code\": " << cfg.prefetch_depth_code;
        }
        if (!cfg.replica_freq_file.empty()) {
            rcfg << ", \"freq_path\": \"" << cfg.replica_freq_file << "\"";
        }
        if (!cfg.replica_score_file.empty()) {
            rcfg << ", \"score_path\": \"" << cfg.replica_score_file << "\"";
        }
        if (!cfg.replica_mask_file.empty()) {
            rcfg << ", \"mask_path\": \"" << cfg.replica_mask_file << "\"";
        }
        if (!cfg.replica_plan_file.empty()) {
            rcfg << ", \"plan_path\": \"" << cfg.replica_plan_file << "\"";
        }
        if (!cfg.replica_export_mask.empty()) {
            rcfg << ", \"export_mask_path\": \"" << cfg.replica_export_mask << "\"";
        }
        if (cfg.replica_mode == "random_matched") {
            const std::string ref_m = cfg.replica_ref_mode.empty() ? "m1" : cfg.replica_ref_mode;
            rcfg << ", \"ref_config\": {\"mode\": \"" << ref_m << "\""
                 << ", \"delta\": " << cfg.replica_delta
                 << ", \"align_bytes\": " << cfg.replica_align
                 << ", \"budget_bytes\": " << cfg.replica_budget_bytes
                 << ", \"threshold_bytes\": " << cfg.replica_threshold_bytes;
            if (!cfg.replica_freq_file.empty()) {
                rcfg << ", \"freq_path\": \"" << cfg.replica_freq_file << "\"";
            }
            if (!cfg.replica_score_file.empty()) {
                rcfg << ", \"score_path\": \"" << cfg.replica_score_file << "\"";
            }
            if (!cfg.replica_mask_file.empty()) {
                rcfg << ", \"mask_path\": \"" << cfg.replica_mask_file << "\"";
            }
            rcfg << "}";
        }
        rcfg << "}";
        replica_stats_json = index->ConfigureReplicas(rcfg.str());
        std::cerr << "[replica] Configured: " << replica_stats_json << "\n";
    } else {
        replica_stats_json = index->GetStats();
    }

    std::vector<int64_t> ef_schedule = cfg.ef_list;
    int repeats = cfg.repeats;
    if (cfg.profile_ef > 0) {
        ef_schedule = {cfg.profile_ef};
        repeats = 1;
    }

    std::ostringstream csv;
    csv << "dataset,variant,quantization,max_degree,ef_construction,ef_search,repeat,n,nq,dim,topk,"
           "recall_at_k,qps,mean_us,p50_us,p95_us,mean_dist_cmp,mean_hops,"
           "mean_replica_hits,mean_replica_fallbacks,index_mem_bytes\n";

    std::vector<std::string> bucket_entries;

    std::vector<vsag::DatasetPtr> query_datasets(static_cast<size_t>(data.nq));
    for (int64_t q = 0; q < data.nq; ++q) {
        auto qds = vsag::Dataset::Make();
        qds->NumElements(1)
            ->Dim(data.dim)
            ->Float32Vectors(data.queries.data() + q * data.dim)
            ->Owner(false);
        query_datasets[static_cast<size_t>(q)] = qds;
    }

    for (int64_t ef : ef_schedule) {
        const std::string search_params =
            "{\"hgraph\": {\"ef_search\": " + std::to_string(ef) + "}}";

        for (int w = 0; w < cfg.warmup; ++w) {
            for (int64_t q = 0; q < data.nq; ++q) {
                auto res = index->KnnSearch(query_datasets[static_cast<size_t>(q)], cfg.topk, search_params);
                if (!res.has_value()) {
                    throw std::runtime_error("Warmup search failed: " + res.error().message);
                }
            }
        }

        std::vector<int64_t> first_ids;
        if (!cfg.save_ids_dir.empty()) {
            first_ids.reserve(static_cast<size_t>(data.nq) * static_cast<size_t>(cfg.topk));
        }

        for (int rep = 0; rep < repeats; ++rep) {
            std::vector<double> us(static_cast<size_t>(data.nq));
            uint64_t total_hits = 0;
            uint64_t total_dist_cmp = 0;
            uint64_t total_hops = 0;
            uint64_t total_rep_hits = 0;
            uint64_t total_rep_fallbacks = 0;

            for (int64_t q = 0; q < data.nq; ++q) {
                vsag_exp_reset_search_stats();
                const auto begin = Clock::now();
                auto res = index->KnnSearch(query_datasets[static_cast<size_t>(q)], cfg.topk, search_params);
                const auto end = Clock::now();

                uint64_t q_dist = 0;
                uint64_t q_hops = 0;
                uint64_t q_rhits = 0;
                uint64_t q_rfall = 0;
                vsag_exp_get_search_stats_v2(&q_dist, &q_hops, &q_rhits, &q_rfall);
                total_dist_cmp += q_dist;
                total_hops += q_hops;
                total_rep_hits += q_rhits;
                total_rep_fallbacks += q_rfall;

                if (!res.has_value()) {
                    throw std::runtime_error("KnnSearch failed: " + res.error().message);
                }
                const auto& rds = res.value();
                if (rds->GetDim() != cfg.topk) {
                    throw std::runtime_error("Unexpected returned top-k count");
                }
                us[static_cast<size_t>(q)] =
                    std::chrono::duration<double, std::micro>(end - begin).count();

                const int64_t* ret_ids = rds->GetIds();
                const int64_t* gt_begin = data.truth.data() + q * cfg.topk;
                const int64_t* gt_end = gt_begin + cfg.topk;
                for (int64_t j = 0; j < cfg.topk; ++j) {
                    if (std::find(gt_begin, gt_end, ret_ids[j]) != gt_end) {
                        total_hits++;
                    }
                    if (rep == 0 && !cfg.save_ids_dir.empty()) {
                        first_ids.push_back(ret_ids[j]);
                    }
                }
            }

            const double total_us = std::accumulate(us.begin(), us.end(), 0.0);
            std::sort(us.begin(), us.end());
            const double recall = static_cast<double>(total_hits) /
                                  static_cast<double>(data.nq * cfg.topk);
            const double qps = static_cast<double>(data.nq) * 1e6 / total_us;
            const double mean_us = total_us / static_cast<double>(data.nq);
            const double p50_us = us[static_cast<size_t>(data.nq / 2)];
            const double p95_us =
                us[std::min(static_cast<size_t>(data.nq - 1), static_cast<size_t>(data.nq * 0.95))];
            const double mean_dist_cmp =
                static_cast<double>(total_dist_cmp) / static_cast<double>(data.nq);
            const double mean_hops = static_cast<double>(total_hops) / static_cast<double>(data.nq);
            const double mean_rep_hits =
                static_cast<double>(total_rep_hits) / static_cast<double>(data.nq);
            const double mean_rep_fallbacks =
                static_cast<double>(total_rep_fallbacks) / static_cast<double>(data.nq);

            csv << cfg.dataset_name << ',' << cfg.variant << ',' << cfg.quantization << ','
                << cfg.max_degree << ',' << cfg.ef_construction << ',' << ef << ',' << rep << ','
                << data.n << ',' << data.nq << ',' << data.dim << ',' << cfg.topk << ','
                << std::setprecision(9) << recall << ',' << qps << ',' << mean_us << ',' << p50_us
                << ',' << p95_us << ',' << mean_dist_cmp << ',' << mean_hops << ','
                << mean_rep_hits << ',' << mean_rep_fallbacks << ',' << index_mem_bytes << '\n';
        }

        if (!cfg.save_ids_dir.empty()) {
            std::filesystem::create_directories(cfg.save_ids_dir);
            const std::string id_path =
                cfg.save_ids_dir + "/" + cfg.variant + "_ef" + std::to_string(ef) + ".ids";
            std::ofstream id_out(id_path, std::ios::binary);
            write_exact(id_out, first_ids.data(), first_ids.size());
        }

        if (cfg.bucket_timing) {
            vsag_exp_set_bucket_timing(true);
            uint64_t b_hits = 0;
            uint64_t b_fall = 0;
            uint64_t b_hit_ns = 0;
            uint64_t b_fall_ns = 0;
            uint64_t b_hit_cmp = 0;
            uint64_t b_fall_cmp = 0;
            for (int64_t q = 0; q < data.nq; ++q) {
                vsag_exp_reset_search_stats();
                auto res = index->KnnSearch(query_datasets[static_cast<size_t>(q)], cfg.topk, search_params);
                if (!res.has_value()) {
                    throw std::runtime_error("Bucket timing search failed: " + res.error().message);
                }
                uint64_t qd = 0, qh = 0, qrh = 0, qrf = 0, qhn = 0, qfn = 0, qhc = 0, qfc = 0;
                vsag_exp_get_search_stats_v3(&qd, &qh, &qrh, &qrf, &qhn, &qfn, &qhc, &qfc);
                b_hits += qrh;
                b_fall += qrf;
                b_hit_ns += qhn;
                b_fall_ns += qfn;
                b_hit_cmp += qhc;
                b_fall_cmp += qfc;
            }
            vsag_exp_set_bucket_timing(false);
            const double hit_ns_per_exp =
                b_hits > 0 ? static_cast<double>(b_hit_ns) / static_cast<double>(b_hits) : 0.0;
            const double fall_ns_per_exp =
                b_fall > 0 ? static_cast<double>(b_fall_ns) / static_cast<double>(b_fall) : 0.0;
            const double hit_ns_per_cmp =
                b_hit_cmp > 0 ? static_cast<double>(b_hit_ns) / static_cast<double>(b_hit_cmp) : 0.0;
            const double fall_ns_per_cmp =
                b_fall_cmp > 0 ? static_cast<double>(b_fall_ns) / static_cast<double>(b_fall_cmp) : 0.0;
            std::ostringstream bj;
            bj << std::setprecision(6) << "{\"ef_search\": " << ef
               << ", \"hits\": " << b_hits << ", \"fallbacks\": " << b_fall
               << ", \"hit_ns\": " << b_hit_ns << ", \"fallback_ns\": " << b_fall_ns
               << ", \"hit_dist_cmp\": " << b_hit_cmp << ", \"fallback_dist_cmp\": " << b_fall_cmp
               << ", \"hit_ns_per_exp\": " << hit_ns_per_exp
               << ", \"fallback_ns_per_exp\": " << fall_ns_per_exp
               << ", \"hit_ns_per_cmp\": " << hit_ns_per_cmp
               << ", \"fallback_ns_per_cmp\": " << fall_ns_per_cmp << "}";
            bucket_entries.push_back(bj.str());
        }
    }

    if (!cfg.csv_out.empty()) {
        std::filesystem::create_directories(std::filesystem::path(cfg.csv_out).parent_path());
        std::ofstream out(cfg.csv_out);
        if (!out) {
            throw std::runtime_error("Cannot open --csv-out: " + cfg.csv_out);
        }
        out << csv.str();
    } else {
        std::cout << csv.str();
    }

    if (!cfg.summary_json.empty()) {
        std::filesystem::create_directories(std::filesystem::path(cfg.summary_json).parent_path());
        std::ofstream s_out(cfg.summary_json);
        s_out << "{\n"
              << "  \"dataset\": \"" << cfg.dataset_name << "\",\n"
              << "  \"variant\": \"" << cfg.variant << "\",\n"
              << "  \"quantization\": \"" << cfg.quantization << "\",\n"
              << "  \"n\": " << data.n << ",\n"
              << "  \"nq\": " << data.nq << ",\n"
              << "  \"dim\": " << data.dim << ",\n"
              << "  \"topk\": " << cfg.topk << ",\n"
              << "  \"max_degree\": " << cfg.max_degree << ",\n"
              << "  \"ef_construction\": " << cfg.ef_construction << ",\n"
              << "  \"build_threads\": " << cfg.build_threads << ",\n"
              << "  \"build_seconds\": " << std::setprecision(9) << build_seconds << ",\n"
              << "  \"index_mem_bytes\": " << index_mem_bytes << ",\n"
              << "  \"reorder_mode\": \"" << cfg.reorder_mode << "\",\n"
              << "  \"reorder_stats\": " << reorder_stats_json << ",\n"
              << "  \"replica_mode\": \"" << cfg.replica_mode << "\",\n"
              << "  \"replica_delta\": " << cfg.replica_delta << ",\n"
              << "  \"replica_align\": " << cfg.replica_align << ",\n"
              << "  \"replica_budget_bytes\": " << cfg.replica_budget_bytes << ",\n"
              << "  \"replica_stats\": " << replica_stats_json << ",\n"
              << "  \"bucket_timing\": [";
        for (size_t idx_b = 0; idx_b < bucket_entries.size(); ++idx_b) {
            if (idx_b > 0) {
                s_out << ", ";
            }
            s_out << bucket_entries[idx_b];
        }
        s_out << "]\n}\n";
    }

    engine.Shutdown();
    return 0;
} catch (const std::exception& e) {
    std::cerr << "Error: " << e.what() << '\n';
    return 1;
}
