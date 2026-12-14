#pragma once

#include <algorithm>
#include <array>
#include <cstdint>
#include <cstring>
#include <limits>
#include <stdexcept>
#include <unordered_map>
#include <vector>

namespace vsag_exp {

enum class MemRegion : uint8_t {
    MAIN_CODE = 0,
    REPLICA = 1,
    GRAPH = 2,
    META = 3,
};

constexpr size_t kNumRegions = 4;

inline uint64_t
mix64(uint64_t x) {
    x += 0x9e3779b97f4a7c15ULL;
    x = (x ^ (x >> 30)) * 0xbf58476d1ce4e5b9ULL;
    x = (x ^ (x >> 27)) * 0x94d049bb133111ebULL;
    return x ^ (x >> 31);
}

struct SimStats {
    std::array<uint64_t, kNumRegions> accesses{};
    std::array<uint64_t, kNumRegions> hits{};
    std::array<uint64_t, kNumRegions> misses{};
    std::array<uint64_t, kNumRegions> evictions_of_main_by{};
    uint64_t main_compulsory_misses = 0;
    uint64_t main_evicted_by_replica = 0;
    uint64_t main_evicted_by_other = 0;
    uint64_t total_accesses = 0;

    double
    region_hit_rate(MemRegion r) const {
        const size_t idx = static_cast<size_t>(r);
        return accesses[idx] > 0 ? static_cast<double>(hits[idx]) / static_cast<double>(accesses[idx])
                                 : 0.0;
    }

    double
    region_miss_rate(MemRegion r) const {
        const size_t idx = static_cast<size_t>(r);
        return accesses[idx] > 0
                   ? static_cast<double>(misses[idx]) / static_cast<double>(accesses[idx])
                   : 0.0;
    }
};

// Open-addressed hash map from cache line tag -> state byte for fast MAIN_CODE eviction attribution.
// State encoding: 0 = empty, 1 = seen (resident or compulsory recorded), 2 + r = last evicted by region r.
class LineStatusTable {
public:
    explicit LineStatusTable(size_t initial_pow2 = 1U << 20) {
        rehash(initial_pow2);
    }

    void
    clear() {
        std::fill(keys_.begin(), keys_.end(), kEmptyKey);
        std::fill(vals_.begin(), vals_.end(), 0);
        size_ = 0;
    }

    uint8_t
    get(uint64_t key) const {
        const uint64_t mask = keys_.size() - 1;
        uint64_t idx = mix64(key) & mask;
        while (true) {
            const uint64_t k = keys_[idx];
            if (k == kEmptyKey) {
                return 0;
            }
            if (k == key) {
                return vals_[idx];
            }
            idx = (idx + 1) & mask;
        }
    }

    void
    set(uint64_t key, uint8_t val) {
        if ((size_ + 1) * 10 >= keys_.size() * 7) {
            rehash(keys_.size() * 2);
        }
        const uint64_t mask = keys_.size() - 1;
        uint64_t idx = mix64(key) & mask;
        while (true) {
            const uint64_t k = keys_[idx];
            if (k == kEmptyKey) {
                keys_[idx] = key;
                vals_[idx] = val;
                size_++;
                return;
            }
            if (k == key) {
                vals_[idx] = val;
                return;
            }
            idx = (idx + 1) & mask;
        }
    }

private:
    static constexpr uint64_t kEmptyKey = std::numeric_limits<uint64_t>::max();
    std::vector<uint64_t> keys_;
    std::vector<uint8_t> vals_;
    size_t size_ = 0;

    void
    rehash(size_t cap) {
        std::vector<uint64_t> old_keys = std::move(keys_);
        std::vector<uint8_t> old_vals = std::move(vals_);
        keys_.assign(cap, kEmptyKey);
        vals_.assign(cap, 0);
        size_ = 0;
        const uint64_t mask = cap - 1;
        for (size_t i = 0; i < old_keys.size(); ++i) {
            if (old_keys[i] == kEmptyKey) {
                continue;
            }
            uint64_t idx = mix64(old_keys[i]) & mask;
            while (keys_[idx] != kEmptyKey) {
                idx = (idx + 1) & mask;
            }
            keys_[idx] = old_keys[i];
            vals_[idx] = old_vals[i];
            size_++;
        }
    }
};

// High-speed set-associative LRU cache simulator with PIPT-like 4KB page frame hashing
// and victim attribution (MAIN_CODE lines evicted by REPLICA vs other regions).
class SetAssociativeLRU {
public:
    struct WayEntry {
        uint64_t tag = 0;
        uint64_t last_tick = 0;
        uint8_t valid = 0;
        uint8_t region = 0;
    };

    SetAssociativeLRU(uint64_t cache_bytes = 16ULL * 1024 * 1024,
                      uint64_t line_bytes = 64,
                      uint32_t ways = 16,
                      bool pipt_page_hash = true)
        : cache_bytes_(cache_bytes),
          line_bytes_(line_bytes),
          ways_(ways),
          pipt_page_hash_(pipt_page_hash) {
        if (line_bytes_ != 64) {
            throw std::invalid_argument("Only 64B cache lines are supported");
        }
        if (ways_ == 0) {
            throw std::invalid_argument("ways must be > 0");
        }
        const uint64_t total_lines = cache_bytes_ / line_bytes_;
        num_sets_ = total_lines / ways_;
        if (num_sets_ == 0 || (num_sets_ & (num_sets_ - 1)) != 0) {
            throw std::invalid_argument("num_sets (cache_bytes / 64 / ways) must be a power of 2");
        }
        set_mask_ = num_sets_ - 1;
        entries_.resize(num_sets_ * ways_);
    }

    void
    reset() {
        std::fill(entries_.begin(), entries_.end(), WayEntry{});
        main_status_.clear();
        stats_ = SimStats{};
        tick_ = 0;
    }

    // Keep warmed cache tags/ticks intact while resetting statistics for steady-state measurement.
    void
    reset_stats_keep_warm() {
        stats_ = SimStats{};
    }

    inline uint64_t
    current_tick() const {
        return tick_;
    }

    inline uint64_t
    compute_set_idx(uint64_t line_addr) const {
        if (pipt_page_hash_) {
            const uint64_t page_hash = mix64(line_addr >> 12);
            const uint64_t in_page_line = (line_addr >> 6) & 0x3FULL;
            return ((page_hash << 6) | in_page_line) & set_mask_;
        }
        return (line_addr >> 6) & set_mask_;
    }

    // Exact W-way LRU counterfactual residency threshold for the set mapped to [line_addr]:
    // returns 0 if any way is invalid, otherwise min(last_tick) across all ways in the set.
    inline uint64_t
    set_min_tick_for_addr(uint64_t line_addr) const {
        const uint64_t set_idx = compute_set_idx(line_addr);
        const WayEntry* set_ptr = &entries_[set_idx * ways_];
        uint64_t min_tick = std::numeric_limits<uint64_t>::max();
        for (uint32_t w = 0; w < ways_; ++w) {
            if (!set_ptr[w].valid) {
                return 0;
            }
            if (set_ptr[w].last_tick < min_tick) {
                min_tick = set_ptr[w].last_tick;
            }
        }
        return min_tick;
    }

    // Read-only lookup: returns true if [line_addr]'s 64B line is currently valid in its set.
    inline bool
    peek_line_hit(uint64_t line_addr) const {
        const uint64_t tag = line_addr >> 6;
        const uint64_t set_idx = compute_set_idx(line_addr);
        const WayEntry* set_ptr = &entries_[set_idx * ways_];
        for (uint32_t w = 0; w < ways_; ++w) {
            if (set_ptr[w].valid && set_ptr[w].tag == tag) {
                return true;
            }
        }
        return false;
    }

    // Touch a single 64B cache line containing [addr]. Returns true on hit, false on miss.
    inline bool
    touch_line(uint64_t line_addr, MemRegion region) {
        const uint64_t tag = line_addr >> 6;
        const uint64_t set_idx = compute_set_idx(line_addr);

        const size_t ridx = static_cast<size_t>(region);
        stats_.total_accesses++;
        stats_.accesses[ridx]++;
        tick_++;

        WayEntry* set_ptr = &entries_[set_idx * ways_];
        uint32_t empty_way = ways_;
        uint32_t lru_way = 0;
        uint64_t min_tick = std::numeric_limits<uint64_t>::max();

        for (uint32_t w = 0; w < ways_; ++w) {
            WayEntry& e = set_ptr[w];
            if (e.valid) {
                if (e.tag == tag) {
                    e.last_tick = tick_;
                    e.region = static_cast<uint8_t>(region);
                    stats_.hits[ridx]++;
                    return true;
                }
                if (e.last_tick < min_tick) {
                    min_tick = e.last_tick;
                    lru_way = w;
                }
            } else if (empty_way == ways_) {
                empty_way = w;
            }
        }

        // Miss
        stats_.misses[ridx]++;
        if (region == MemRegion::MAIN_CODE) {
            const uint8_t st = main_status_.get(tag);
            if (st == 0) {
                stats_.main_compulsory_misses++;
            } else if (st >= 2) {
                const uint8_t evictor = static_cast<uint8_t>(st - 2);
                if (evictor == static_cast<uint8_t>(MemRegion::REPLICA)) {
                    stats_.main_evicted_by_replica++;
                } else {
                    stats_.main_evicted_by_other++;
                }
            }
            main_status_.set(tag, 1);
        }

        uint32_t victim_way = (empty_way < ways_) ? empty_way : lru_way;
        WayEntry& victim = set_ptr[victim_way];
        if (victim.valid && victim.region == static_cast<uint8_t>(MemRegion::MAIN_CODE)) {
            stats_.evictions_of_main_by[ridx]++;
            main_status_.set(victim.tag, static_cast<uint8_t>(2U + static_cast<uint8_t>(region)));
        }

        victim.tag = tag;
        victim.last_tick = tick_;
        victim.valid = 1;
        victim.region = static_cast<uint8_t>(region);
        return false;
    }

    // Touch all 64B cache lines spanned by [addr, addr + len). Returns number of line hits.
    inline uint32_t
    touch_range(uint64_t addr, uint64_t len, MemRegion region) {
        if (len == 0) {
            return 0;
        }
        const uint64_t first_line = addr & ~63ULL;
        const uint64_t last_line = (addr + len - 1) & ~63ULL;
        uint32_t hit_cnt = 0;
        for (uint64_t p = first_line; p <= last_line; p += 64ULL) {
            if (touch_line(p, region)) {
                hit_cnt++;
            }
        }
        return hit_cnt;
    }

    const SimStats&
    stats() const {
        return stats_;
    }

    uint64_t
    capacity_lines() const {
        return cache_bytes_ / line_bytes_;
    }

    uint64_t
    num_sets() const {
        return num_sets_;
    }

    uint32_t
    ways() const {
        return ways_;
    }

private:
    uint64_t cache_bytes_;
    uint64_t line_bytes_;
    uint32_t ways_;
    bool pipt_page_hash_;
    uint64_t num_sets_ = 0;
    uint64_t set_mask_ = 0;
    std::vector<WayEntry> entries_;
    LineStatusTable main_status_;
    SimStats stats_;
    uint64_t tick_ = 0;
};

// Olken-style exact global LRU stack distance / reuse distance tracker using a Fenwick tree.
// Shared component ready for Step 4 (M3 cold-read tagging).
class ReuseDistanceTracker {
public:
    explicit ReuseDistanceTracker(size_t expected_events = 1U << 20) {
        bit_.assign(expected_events + 2, 0);
        last_pos_.reserve(1U << 18);
    }

    // Returns exact number of distinct lines accessed since the previous access of [line_id],
    // or UINT64_MAX if this is the first access to [line_id].
    uint64_t
    access(uint64_t line_id) {
        cur_pos_++;
        if (cur_pos_ >= bit_.size()) {
            grow(bit_.size() * 2);
        }
        auto it = last_pos_.find(line_id);
        uint64_t reuse_dist = std::numeric_limits<uint64_t>::max();
        if (it != last_pos_.end()) {
            const uint32_t prev = it->second;
            reuse_dist = static_cast<uint64_t>(prefix_sum(cur_pos_ - 1) - prefix_sum(prev));
            add(prev, -1);
            it->second = cur_pos_;
        } else {
            last_pos_.emplace(line_id, cur_pos_);
        }
        add(cur_pos_, 1);
        return reuse_dist;
    }

private:
    std::vector<int32_t> bit_;
    std::unordered_map<uint64_t, uint32_t> last_pos_;
    uint32_t cur_pos_ = 0;

    void
    grow(size_t new_size) {
        const size_t old_n = bit_.size() - 1;
        const size_t new_n = new_size - 1;
        std::vector<int32_t> new_bit(new_size, 0);
        // Copy point values and rebuild BIT cleanly in O(N)
        std::vector<int32_t> point(old_n + 1, 0);
        for (size_t i = 1; i <= old_n; ++i) {
            point[i] = prefix_sum(static_cast<uint32_t>(i)) - prefix_sum(static_cast<uint32_t>(i - 1));
        }
        for (size_t i = 1; i <= old_n; ++i) {
            new_bit[i] += point[i];
            const size_t p = i + (i & (~i + 1));
            if (p <= new_n) {
                new_bit[p] += new_bit[i];
            }
        }
        bit_ = std::move(new_bit);
    }

    void
    add(uint32_t idx, int32_t delta) {
        const uint32_t n = static_cast<uint32_t>(bit_.size() - 1);
        for (; idx <= n; idx += (idx & (~idx + 1))) {
            bit_[idx] += delta;
        }
    }

    int32_t
    prefix_sum(uint32_t idx) const {
        int32_t sum = 0;
        for (; idx > 0; idx -= (idx & (~idx + 1))) {
            sum += bit_[idx];
        }
        return sum;
    }
};

}  // namespace vsag_exp
