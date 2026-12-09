#include <algorithm>
#include <chrono>
#include <cmath>
#include <cstdint>
#include <filesystem>
#include <fstream>
#include <iostream>
#include <omp.h>
#include <random>
#include <stdexcept>
#include <string>
#include <vector>

namespace {

template <class T>
void
read_exact(std::istream& in, T* ptr, size_t count) {
    in.read(reinterpret_cast<char*>(ptr), static_cast<std::streamsize>(count * sizeof(T)));
    if (!in) throw std::runtime_error("Failed reading binary stream");
}

template <class T>
void
write_exact(std::ostream& out, const T* ptr, size_t count) {
    out.write(reinterpret_cast<const char*>(ptr), static_cast<std::streamsize>(count * sizeof(T)));
    if (!out) throw std::runtime_error("Failed writing binary stream");
}

std::vector<float>
load_fvecs(const std::string& path, int64_t max_n, int64_t& n_out, int64_t& dim_out) {
    std::ifstream in(path, std::ios::binary);
    if (!in) throw std::runtime_error("Cannot open fvecs: " + path);
    int32_t d = 0;
    read_exact(in, &d, 1);
    dim_out = d;
    in.seekg(0, std::ios::end);
    const int64_t bytes = static_cast<int64_t>(in.tellg());
    const int64_t rec = 4 + dim_out * 4;
    const int64_t total = bytes / rec;
    n_out = (max_n > 0) ? std::min(max_n, total) : total;
    std::vector<float> out(static_cast<size_t>(n_out) * static_cast<size_t>(dim_out));
    in.seekg(0, std::ios::beg);
    for (int64_t i = 0; i < n_out; ++i) {
        int32_t di = 0;
        read_exact(in, &di, 1);
        read_exact(in, out.data() + static_cast<size_t>(i) * static_cast<size_t>(dim_out), static_cast<size_t>(dim_out));
    }
    return out;
}

void
write_fvecs(const std::string& path, const std::vector<float>& data, int64_t n, int64_t dim) {
    std::filesystem::create_directories(std::filesystem::path(path).parent_path());
    std::ofstream out(path, std::ios::binary | std::ios::trunc);
    if (!out) throw std::runtime_error("Cannot open fvecs for write: " + path);
    const int32_t d32 = static_cast<int32_t>(dim);
    for (int64_t i = 0; i < n; ++i) {
        write_exact(out, &d32, 1);
        write_exact(out, data.data() + static_cast<size_t>(i) * static_cast<size_t>(dim), static_cast<size_t>(dim));
    }
}

void
write_ivecs(const std::string& path, const std::vector<int32_t>& gt, int64_t nq, int64_t k) {
    std::filesystem::create_directories(std::filesystem::path(path).parent_path());
    std::ofstream out(path, std::ios::binary | std::ios::trunc);
    if (!out) throw std::runtime_error("Cannot open ivecs for write: " + path);
    const int32_t k32 = static_cast<int32_t>(k);
    for (int64_t q = 0; q < nq; ++q) {
        write_exact(out, &k32, 1);
        write_exact(out, gt.data() + static_cast<size_t>(q) * static_cast<size_t>(k), static_cast<size_t>(k));
    }
}

std::vector<int32_t>
compute_exact_gt_omp(const std::vector<float>& base,
                     int64_t n,
                     const std::vector<float>& queries,
                     int64_t nq,
                     int64_t dim,
                     int64_t topk) {
    const auto t0 = std::chrono::steady_clock::now();
    std::vector<int32_t> gt(static_cast<size_t>(nq) * static_cast<size_t>(topk), 0);
    #pragma omp parallel for schedule(dynamic, 4)
    for (int64_t q = 0; q < nq; ++q) {
        const float* qv = queries.data() + static_cast<size_t>(q) * static_cast<size_t>(dim);
        std::vector<std::pair<float, int32_t>> dists(static_cast<size_t>(n));
        for (int64_t i = 0; i < n; ++i) {
            const float* bv = base.data() + static_cast<size_t>(i) * static_cast<size_t>(dim);
            float acc = 0.0f;
            for (int64_t d = 0; d < dim; ++d) {
                const float diff = qv[d] - bv[d];
                acc += diff * diff;
            }
            dists[static_cast<size_t>(i)] = {acc, static_cast<int32_t>(i)};
        }
        std::partial_sort(dists.begin(), dists.begin() + topk, dists.end());
        for (int64_t j = 0; j < topk; ++j) {
            gt[static_cast<size_t>(q) * static_cast<size_t>(topk) + static_cast<size_t>(j)] =
                dists[static_cast<size_t>(j)].second;
        }
    }
    const double sec = std::chrono::duration<double>(std::chrono::steady_clock::now() - t0).count();
    std::cout << "[gt] Computed exact top-" << topk << " for " << nq << " queries against "
              << n << "x" << dim << " in " << sec << "s\n" << std::flush;
    return gt;
}

void
prepare_sift1m_zipf(const std::string& sift_dir) {
    const std::string base_path = sift_dir + "/sift_base.fvecs";
    const std::string sample_src = sift_dir + "/sift_query_sample_1000.fvecs";
    const std::string out_sample = sift_dir + "/sift_zipf_sample_1000.fvecs";
    const std::string out_test = sift_dir + "/sift_zipf_test_4000.fvecs";
    const std::string out_gt = sift_dir + "/sift_zipf_gt_test_4000.ivecs";

    if (std::filesystem::exists(out_sample) && std::filesystem::exists(out_test) &&
        std::filesystem::exists(out_gt)) {
        std::cout << "[sift1m_zipf] Already exists, skipping.\n";
        return;
    }

    int64_t n_base = 0, dim = 0;
    const auto base = load_fvecs(base_path, 0, n_base, dim);
    int64_t n_src = 0, dim_q = 0;
    const auto anchors = load_fvecs(sample_src, 32, n_src, dim_q);
    if (dim != 128 || dim_q != 128 || n_src < 32) {
        throw std::runtime_error("Unexpected SIFT1M dims/anchors");
    }

    const int H = 32;
    std::vector<double> weights(H);
    for (int h = 0; h < H; ++h) {
        weights[h] = 1.0 / std::pow(static_cast<double>(h + 1), 1.15);
    }
    const float sigma = 18.0f;

    auto gen_queries = [&](int64_t nq, uint64_t seed) {
        std::mt19937_64 rng(seed);
        std::discrete_distribution<int> topic_dist(weights.begin(), weights.end());
        std::normal_distribution<float> noise(0.0f, sigma);
        std::vector<float> q(static_cast<size_t>(nq) * static_cast<size_t>(dim));
        for (int64_t i = 0; i < nq; ++i) {
            const int h = topic_dist(rng);
            const float* c = anchors.data() + static_cast<size_t>(h) * static_cast<size_t>(dim);
            float* dst = q.data() + static_cast<size_t>(i) * static_cast<size_t>(dim);
            for (int64_t d = 0; d < dim; ++d) {
                dst[d] = std::max(0.0f, c[d] + noise(rng));
            }
        }
        return q;
    };

    const auto q_sample = gen_queries(1000, 2026120901ULL);
    const auto q_test = gen_queries(4000, 2026120902ULL);
    write_fvecs(out_sample, q_sample, 1000, dim);
    write_fvecs(out_test, q_test, 4000, dim);
    const auto gt_test = compute_exact_gt_omp(base, n_base, q_test, 4000, dim, 10);
    write_ivecs(out_gt, gt_test, 4000, 10);
    std::cout << "[sift1m_zipf] Generated sample(1000) + test(4000) + exact GT.\n";
}

void
prepare_hd960_100k(const std::string& hd_dir) {
    const std::string base_path = hd_dir + "/hd960_100k_base.fvecs";
    const std::string u_sample = hd_dir + "/hd960_uniform_sample_1000.fvecs";
    const std::string u_test = hd_dir + "/hd960_uniform_test_3000.fvecs";
    const std::string u_gt = hd_dir + "/hd960_uniform_gt_test_3000.ivecs";
    const std::string z_sample = hd_dir + "/hd960_zipf_sample_1000.fvecs";
    const std::string z_test = hd_dir + "/hd960_zipf_test_3000.fvecs";
    const std::string z_gt = hd_dir + "/hd960_zipf_gt_test_3000.ivecs";

    if (std::filesystem::exists(base_path) && std::filesystem::exists(u_gt) &&
        std::filesystem::exists(z_gt)) {
        std::cout << "[hd960_100k] Already exists, skipping.\n";
        return;
    }

    const int64_t N = 100000;
    const int64_t D = 960;
    const int C = 200;
    std::mt19937_64 rng(2026120910ULL);
    std::normal_distribution<float> norm01(0.0f, 1.0f);

    std::vector<float> centers(static_cast<size_t>(C) * static_cast<size_t>(D));
    for (float& v : centers) v = norm01(rng);

    std::vector<double> c_weights(C);
    std::vector<float> c_sigma(C);
    std::uniform_real_distribution<float> sig_dist(0.42f, 0.58f);
    for (int c = 0; c < C; ++c) {
        c_weights[c] = 1.0 / std::pow(static_cast<double>(c + 10), 0.35);
        c_sigma[c] = sig_dist(rng);
    }
    std::discrete_distribution<int> base_cluster_dist(c_weights.begin(), c_weights.end());

    std::vector<float> base(static_cast<size_t>(N) * static_cast<size_t>(D));
    for (int64_t i = 0; i < N; ++i) {
        const int c = base_cluster_dist(rng);
        const float* mu = centers.data() + static_cast<size_t>(c) * static_cast<size_t>(D);
        float* dst = base.data() + static_cast<size_t>(i) * static_cast<size_t>(D);
        const float s = c_sigma[c];
        for (int64_t d = 0; d < D; ++d) {
            dst[d] = mu[d] + s * norm01(rng);
        }
    }
    write_fvecs(base_path, base, N, D);
    std::cout << "[hd960_100k] Wrote base 100000x960 to " << base_path << "\n" << std::flush;

    // Uniform queries across all 200 clusters
    auto gen_uniform_q = [&](int64_t nq, uint64_t seed) {
        std::mt19937_64 qrng(seed);
        std::uniform_int_distribution<int> cdist(0, C - 1);
        std::normal_distribution<float> n01(0.0f, 1.0f);
        std::vector<float> q(static_cast<size_t>(nq) * static_cast<size_t>(D));
        for (int64_t i = 0; i < nq; ++i) {
            const int c = cdist(qrng);
            const float* mu = centers.data() + static_cast<size_t>(c) * static_cast<size_t>(D);
            float* dst = q.data() + static_cast<size_t>(i) * static_cast<size_t>(D);
            for (int64_t d = 0; d < D; ++d) {
                dst[d] = mu[d] + 0.48f * n01(qrng);
            }
        }
        return q;
    };

    // Zipfian hotspot queries over top 32 clusters
    std::vector<double> z_weights(32);
    for (int h = 0; h < 32; ++h) {
        z_weights[h] = 1.0 / std::pow(static_cast<double>(h + 1), 1.15);
    }
    auto gen_zipf_q = [&](int64_t nq, uint64_t seed) {
        std::mt19937_64 qrng(seed);
        std::discrete_distribution<int> cdist(z_weights.begin(), z_weights.end());
        std::normal_distribution<float> n01(0.0f, 1.0f);
        std::vector<float> q(static_cast<size_t>(nq) * static_cast<size_t>(D));
        for (int64_t i = 0; i < nq; ++i) {
            const int c = cdist(qrng);
            const float* mu = centers.data() + static_cast<size_t>(c) * static_cast<size_t>(D);
            float* dst = q.data() + static_cast<size_t>(i) * static_cast<size_t>(D);
            for (int64_t d = 0; d < D; ++d) {
                dst[d] = mu[d] + 0.48f * n01(qrng);
            }
        }
        return q;
    };

    const auto uq_s = gen_uniform_q(1000, 2026120911ULL);
    const auto uq_t = gen_uniform_q(3000, 2026120912ULL);
    write_fvecs(u_sample, uq_s, 1000, D);
    write_fvecs(u_test, uq_t, 3000, D);
    const auto ugt = compute_exact_gt_omp(base, N, uq_t, 3000, D, 10);
    write_ivecs(u_gt, ugt, 3000, 10);

    const auto zq_s = gen_zipf_q(1000, 2026120913ULL);
    const auto zq_t = gen_zipf_q(3000, 2026120914ULL);
    write_fvecs(z_sample, zq_s, 1000, D);
    write_fvecs(z_test, zq_t, 3000, D);
    const auto zgt = compute_exact_gt_omp(base, N, zq_t, 3000, D, 10);
    write_ivecs(z_gt, zgt, 3000, 10);
    std::cout << "[hd960_100k] Generated uniform & zipf sample(1000)/test(3000) + exact GT.\n";
}

}  // namespace

int
main(int argc, char** argv) try {
    std::string data_root = "experiments/data";
    for (int i = 1; i < argc; ++i) {
        std::string arg = argv[i];
        if (arg == "--data-root" && i + 1 < argc) data_root = argv[++i];
    }
    prepare_sift1m_zipf(data_root + "/sift1m");
    prepare_hd960_100k(data_root + "/hd960");
    return 0;
} catch (const std::exception& e) {
    std::cerr << "Error: " << e.what() << "\n";
    return 1;
}
