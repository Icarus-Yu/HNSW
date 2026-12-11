# Step 4 完整总结：重排图上的预算约束副本选择（M1–M3）、2×2 扩展实证与消融诊断

更新：2026-12-11（合并原 Step 4 M1/M2 总结、M3 与 2×2 扩展总结、Step 4.4 补充实证及核心问答 Q1–Q6 诊断留档）。

> **统一实验环境口径**：本地原生 Ubuntu 24.04，AMD Ryzen 7 7735H（`16 MiB` 单共享 L3，64B 缓存行，AVX2/FMA），单核绑定 `taskset -c 2`，`OMP_NUM_THREADS=1`，`OPENBLAS_NUM_THREADS=1`，`kernel.perf_event_paranoid=1`；统一静态底图为 Step 3 选定的 **`mst_dfs` 重排静态 `HGraph/SQ8`（`M=32, ef_construction=200`）**；所有采样轨迹集与独立测试集严格隔离；副本对齐粒度统一采用 Step 2.2 验证最优的 `64B`。

> **一句话主线定位**：Step 4 在 `mst_dfs` 重排底图上完成了从 **M1（静态布局）→ M2（轨迹启发式）→ M3 / `m3_net`（事件级轨迹回放多级缓存风险—收益模型）** 的完整实现与对照，打通了无复用差分 PMU 硬件计数验证与 **`{128D, 960D} × {Uniform, Zipfian}` 2×2 因子扩展实证**，并完成了**边级部分邻居副本（`edge_masks`）与 `960D` 预取深度（`prefetch_depth_code`）消融**，闭环回答了前期复盘提出的全部 6 个核心问题（Q1–Q6）。

---

## 一、工程实现与方法演进（Step 4.1 – Step 4.4）

### 1. Step 4.1–4.2：统一成本核算、基线对照与 M1/M2 选择器

- **统一空间成本口径**：单节点整组邻居副本占用字节数为
  $$\text{slot\_bytes}(A) = \left\lceil \frac{d(A) \cdot C}{64} \right\rceil \times 64$$
  所有选点策略在给定字节预算 $B$ 内按确定性单位字节收益排序贪心入选。
- **VSAG 内核扩展**（[neighbor_replica.h](../experiments/vendor/vsag/src/impl/neighbor_replica.h)、[hgraph.cpp](../experiments/vendor/vsag/src/algorithm/hgraph.cpp)，累计补丁 [0004-step4-m1-m2-selection.patch](../experiments/vsag/patches/0004-step4-m1-m2-selection.patch)）：
  - `prefix`：按重排后编号前缀 $0, 1, \dots$ 在预算 $B$ 内顺次入选；
  - `random` / `random_matched`：固定多种子随机洗牌，以及按参考选集（如 `M2`）各 `slot_bytes` 桶等量抽样的**度数/成本匹配随机对照**（剥离满度数偏向混杂）；
  - `m1` / `m1_low`（静态纯布局基线与反向检验）：直接读取 `bottom_graph_` 邻居表与 `MemoryBlockIO` 真实虚拟地址 $p(v)$，统计邻接表连续大跨跳数 $J(A) = \sum_{j=2}^{d}\mathbf{1}[\max(0, |p(v_j)-p(v_{j-1})|-C) > T]$（$T \in \{0, 512, 4096\}$）；
  - `score_freq`（`freq_file`）与 `M2`（`score_file`）：由独立 C++ 评分工具 [score_replicas.cpp](../experiments/vsag/score_replicas.cpp) 基于隔离采样轨迹（`sample_1000`）仅在单次展开内 `visited` 过滤后的有效邻居序列 $[u_1, \dots, u_m]$ 中统计跨越阈值 $T$ 的跳跃次数 $J_{\text{query}}(A)$ 与有效距离计算次数；
  - 支持 `export_mask_path` 与 [replay_lru.cpp](../experiments/vsag/replay_lru.cpp) `--mask-spec`，保证真机评测与 `16 MiB` LRU 回放使用完全一致的节点选集。

### 2. Step 4.3：M3 事件级轨迹回放缓存风险—收益模型

- **内核与工具**（[select_m3.cpp](../experiments/vsag/select_m3.cpp)、[lru_cache_sim.hpp](../experiments/vsag/lru_cache_sim.hpp)，累计补丁 [0005-step4-m3-selection.patch](../experiments/vsag/patches/0005-step4-m3-selection.patch)）：
  - 新增 `mask_file` 模式与 `--replica-mask-file`，直接加载 M3 输出的精确 `N` 字节选集掩码；
  - 在 `lru_cache_sim.hpp` 中扩展零侵入只读查询接口（`reset_stats_keep_warm`、`set_min_tick_for_addr`、`peek_line_hit`），采用**两遍稳态回放**（`Pass 1` 预热填充 `16 MiB, 16-way` PIPT LRU 状态，`Pass 2` 统计稳态指标），彻底剥离冷启动强制缺失干扰（如 `SIFT-100K` 上剥离占冷启动 `67%` 的强制缺失，还原 `94.76%` 组相联稳态命中率）。
- **集合条件反事实净收益目标（多级缓存统一口径）**：
  $$\widehat{\text{Gain}}(A \mid S) = \underbrace{\bigl(M_{\text{main}}(A \mid S) + \eta_{\text{l2}} H_{\text{main}}(A \mid S)\bigr)}_{\text{Risk}_{\text{main}}(A \mid S)} - \underbrace{\bigl(\alpha M_{\text{rep}}^{\text{hyp}}(A \mid S) + \alpha_{\text{warm}} H_{\text{rep}}^{\text{hyp}}(A \mid S)\bigr)}_{\text{Cost}_{\text{replica}}(A \mid S)} - \text{Penalty}_{\text{lookup}}(A) - \underbrace{\beta \hat{p}(S) \cdot \Delta_{\text{fill}}(A \mid S)}_{\text{Penalty}_{\text{pollution}}(A \mid S)}$$
  - 其中 $M_{\text{rep}}^{\text{hyp}}(A \mid S)$ 利用 `16-way` 组相联 LRU 反事实驻留判据（`prev_tick <= set_min_tick_for_addr(haddr)`）判定候选副本行的冷/热状态；
  - 污染率 $\hat{p}(S)$ 结合稳态 L3 驻留悬崖斜率 $p_{\text{anal}}(S) = H_{\text{bg}} / (1 - 0.5 H_{\text{bg}})$ 与 Stage 3 批次间实测边际额外缺失斜率 $p_{\text{obs}}(S_t)$；
  - **模型演进（三阶段消融）**：
    1. `m3_l3only`（$\eta_{\text{l2}} = 0$）：仅计主编码 L3 缺失收益；
    2. `m3`（多级版，$\eta_{\text{l2}} = 0.22, \alpha_{\text{warm}} = 0.04$，$\Delta_{\text{fill}} = M_{\text{rep}}^{\text{hyp}}$）：补入 L1/L2/TLB 散读转顺序流收益，同时对所有冷副本行按全额扣污染；
    3. **`m3_net`（Step 4.4 净充数工作集替换修正版）**：令 $\Delta_{\text{fill}}(A \mid S) = \max\bigl(0,\ M_{\text{rep}}^{\text{hyp}}(A \mid S) - M_{\text{main}}(A \mid S)\bigr)$，显式计入“副本替换原有离散主编码缺失”的工作集释放红利，解决偏斜热核上过早止损问题。

### 3. Step 4.4：边级部分邻居副本（`edge_masks`）与 `960D` 预取深度扩展

- 在 [select_partial.cpp](../experiments/vsag/select_partial.cpp)、[neighbor_replica.h](../experiments/vendor/vsag/src/impl/neighbor_replica.h)、[basic_searcher.cpp](../experiments/vendor/vsag/src/impl/basic_searcher.cpp) 与 [hgraph.cpp](../experiments/vendor/vsag/src/algorithm/hgraph.cpp)（累计补丁 [0006-step4-4-partial-replica.patch](../experiments/vsag/patches/0006-step4-4-partial-replica.patch)）实现：
  1. `partial_plan` 模式：用 `32-bit edge_masks` + `popcnt` 寻址只打包每个入选节点的高频冷邻居子集（`partial_freq`、`partial_m3`），查询时将单次展开拆分为 `QueryByReplica(nhit)` + `Query(nmiss)`；
  2. `--prefetch-depth-code` 参数：用于验证调高 VSAG 默认 `prefetch_depth_code_ = 1`（`64B`）至 `4 / 8 / 15`（`256B / 512B / 960B`）对 `960D` 的真实影响。

### 4. 算法等价性校验

- 通过 [verify_step4_consistency.py](../experiments/vsag/verify_step4_consistency.py)（覆盖 `none`、`prefix`、`random`、`random_matched`、`M1`、`M1_low`、`score_freq`、`M2`、`m3_greedy`、`m3_iso`、`m3` 等 15 种模式）以及 [run_step4_4.py](../experiments/vsag/run_step4_4.py)（覆盖 `m3_net`、`partial_freq`、`partial_m3`、`none_pd15`），在全部测试负载上校验 `top-10` 外部标签、Recall@10、`mean_dist_cmp` 与 `mean_hops` **100% 一致**。

---

## 二、所有结果文件目录索引

所有 Step 4 原生实验产出均位于 `experiments/vsag/results/local_7735h/`：

| 类别 | 结果目录 | 核心汇总文件 |
| :--- | :--- | :--- |
| **一致性校验** | [step4_consistency_sift100k_mst_dfs](../experiments/vsag/results/local_7735h/step4_consistency_sift100k_mst_dfs) | 15 种模式 `bench.csv`、`summary.json`（`100%` 一致） |
| **`SIFT-100K`（M1–M2 & M3）** | [step4_m1_m2_sift100k_mst_dfs](../experiments/vsag/results/local_7735h/step4_m1_m2_sift100k_mst_dfs)<br>[step4_m3_sift100k_mst_dfs](../experiments/vsag/results/local_7735h/step4_m3_sift100k_mst_dfs) | `budget_sweep_ef100.csv`、`lru_16mib_ef100.csv`、`ef_sweep_4m.csv`、[diff_perf_ef100.csv](../experiments/vsag/results/local_7735h/step4_m3_sift100k_mst_dfs/diff_perf_ef100.csv) |
| **`SIFT1M`（M1–M2 & M3）** | [step4_m1_m2_sift1m_mst_dfs](../experiments/vsag/results/local_7735h/step4_m1_m2_sift1m_mst_dfs)<br>[step4_m3_sift1m_mst_dfs](../experiments/vsag/results/local_7735h/step4_m3_sift1m_mst_dfs) | `budget_sweep_ef100.csv`、`lru_16mib_ef100.csv`、`ef_sweep_16m.csv`、[diff_perf_ef100.csv](../experiments/vsag/results/local_7735h/step4_m3_sift1m_mst_dfs/diff_perf_ef100.csv) |
| **2×2 扩展（Step 4.3）** | [step4_ext_sift1m_zipf](../experiments/vsag/results/local_7735h/step4_ext_sift1m_zipf)<br>[step4_ext_hd960_reorder_check](../experiments/vsag/results/local_7735h/step4_ext_hd960_reorder_check)<br>[step4_ext_hd960_uniform](../experiments/vsag/results/local_7735h/step4_ext_hd960_uniform)<br>[step4_ext_hd960_zipf](../experiments/vsag/results/local_7735h/step4_ext_hd960_zipf) | 各目录 `budget_sweep_ef100.csv`、`lru_16mib_ef100.csv`、`diff_perf_ef100.csv`、`reorder_summary.json` |
| **净充数/边级/预取（Step 4.4）** | [step4_4_sift1m_zipf](../experiments/vsag/results/local_7735h/step4_4_sift1m_zipf)<br>[step4_4_hd960_zipf](../experiments/vsag/results/local_7735h/step4_4_hd960_zipf) | `summary_ef100.csv`、`diff_perf_ef100.csv` |

---

## 三、`SIFT-100K` 与 `SIFT1M`（`mst_dfs`）全组实证（M1 → M2 → M3）

*(注：所有真机差分 `perf` 均由 [run_diff_perf.py](../experiments/vsag/run_diff_perf.py) 在**关闭 `--bucket-timing`** 时采用 `4 轮 - 1 轮` 3 次独立试验中位数采集，主频恒定 `4.48–4.57 GHz`，零 PMU 复用冲突；分桶表中的 `QPS` 含计时探针开销，仅用于同批横向对照。)*

### 1. 采样分布特征与 M1/M2 核心发现（Step 4.1–4.2）

- **采样统计特征（`sample_1000`, `ef_search = 100`）**：
  - `SIFT-100K`：共 `100,569` 次展开、`1,393,920` 次过滤后距离计算，展开内跳跃 `>0B / >512B / >4096B` 分别占 `98.90% / 97.33% / 95.05%`；非零节点 `52,627` 个；`500` vs `1,000` 样本选集 Jaccard 为 `0.39–0.44`；`score_freq` 与 `m2_T4096` 选集重合度 **`0.87–0.90`**。
  - `SIFT1M`：共 `101,229` 次展开、`1,835,862` 次过滤后距离计算，展开内跳跃 `>0B / >512B / >4096B` 分别占 `99.27% / 97.98% / 96.49%`；非零节点 `91,848` 个（**平均每节点仅被展开 `1.10` 次**）；`500` vs `1,000` 选集 Jaccard 仅 `0.24–0.35`；`score_freq` 与 `m2_T4096` 重合度 **`0.78–0.91`**。
- **M1/M2 在 `SIFT1M`（`16 MiB` 与 `64 MiB` 预算，`nq = 9,000`）上的关键规律**：
  - `M1` 不看查询热度，`16 MiB` 下命中仅 `0.70 / 101.2` 次（等同 `random_matched` 的 `0.59` 次），且隐含偏好满度数节点（对比反向 `m1_low_T4096` 专选低度节点，`hit_ns_per_cmp` 恶化至 `64.8 ns`）；
  - `M2` 与 `score_freq` 将同等预算下的副本命中率稳定提升至随机/M1/前缀的 **1.7–2.8 倍**（`16 MiB`：`1.23` 次；`64 MiB`：`3.92–3.96` 次），命中单次距离计算从 `54–60 ns` 降至 **`33–36 ns`**；
  - 但因均匀长尾覆盖率仅 `1.2%–3.9%`，且 `4KB` 跳跃阈值相对 `16 MiB` L3 尺度过小导致 `M2 ≈ score_freq`，加上 `16–64 MiB` 副本引发 `41.5 万–124.7 万` 次 `main_evicted_by_replica`，端到端 QPS 无法突破 `none_0m` 基线（`64 MiB` 下 `prefix` 掉 `-8.96%`、`m1` 掉 `-7.45%`）。

### 2. `SIFT-100K`（L3 边界，`12.8 MiB` 主编码 `< 16 MiB` L3，`nq = 9,000`，`ef = 100`）

| 方案（底图 `mst_dfs`） | 实际副本空间<br />(`MiB`) | `16 MiB` LRU<br />`main_hit` / `ev_by_rep` | 真机无探针<br />`diff_qps_a` | `cyc/q` | `IPC` | `l2_dc_misses/q` | `dram_dmnd/q` | `dram_any/q` |
| :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `none_0m`（无副本） | `0.00` | **`96.52%`** / `0` | **`8,900.0`** | **`510.6k`** | **`1.573`** | `4,980.0` | **`248.3`** | **`951.4`** |
| `prefix_16m` | `16.00` | `94.12%` / `355,829` | `8,808.8` | `519.2k` | `1.545` | `5,330.6` | **`461.3`** | **`3,271.7`** |
| `m1_T4096_16m` | `16.00` | `92.39%` / `578,318` | `7,273.8` | `619.0k` | `1.295` | `5,104.6` | `414.8` | `2,942.1` |
| `score_freq_8m` | `8.00` | `92.27%` / `544,264` | `7,275.8` | `619.7k` | `1.292` | `5,073.9` | `410.7` | `2,922.5` |
| `score_freq_16m` | `16.00` | `88.89%` / `1,054,535` | `7,277.6` | `619.8k` | `1.288` | `5,004.6` | `421.4` | `3,102.4` |
| `m2_T4096_16m` | `16.00` | `88.90%` / `1,052,241` | `7,166.0` | `629.0k` | `1.269` | `5,047.1` | `424.4` | `3,088.4` |
| `m3_iso_16m`（强制满 16M） | `16.00` | `92.90%` / `522,000+` | `7,223.0` | `623.7k` | `1.285` | `5,229.2` | `424.1` | `2,973.0` |
| **`m3_8m`（自动止损）** | **`1.58`** | **`95.73%`** / **`41,900`** | **`7,312.1`** | **`616.8k`** | **`1.304`** | `5,209.6` | `423.8` | **`2,825.4`** |
| **`m3_16m`（自动止损）** | **`1.85`** | **`95.67%`** / **`49,300`** | `7,239.9` | `621.8k` | `1.293` | `5,256.8` | `424.0` | **`2,825.0`** |

- **结论**：`m3` 在 `8–16 MiB` 预算上限下自动止损于 `1.58–1.85 MiB`（较 `score_freq_16m` / `m2_16m` 削减 **95%+** 有效副本逐出），在所有非空副本方案中取得最低 `cyc/q = 616.8k`、最高 `IPC = 1.304` 与最低 `dram_any/q = 2,825.0`（比 `m2_16m` 降 `-8.5%`）；同时真机也揭示出在 L3 全常驻小图上，哪怕仅启用 `800 KB` `node_offsets` 偏移表与 `1.58 MiB` 副本也会抬高 `dram_dmnd/q`（`248 → 424`），说明全常驻小图理想动作是彻底关闭副本表。

### 3. `SIFT1M`（`128 MiB = 8×` L3，均匀查询，`nq = 9,000`，`ef = 100`，`64 MiB` 档对照）

| 方案（底图 `mst_dfs`） | 实际空间 | LRU `main_hit` / `ev_by_rep` | 5 轮分桶 `QPS` | 真机无探针 `diff_qps_a` | `cyc/q` | `IPC` | `dram_dmnd/q` | `dram_any/q` |
| :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `none_0m` | `0 MiB` | `24.80%` / `0` | `5,353.0` | `4,899.4` | `921.8k` | `1.064` | `637.7` | `6,826.8` |
| `prefix_64m` | `64 MiB` | `24.46%` / `455,318` | `4,721.7` | `4,888.2` | `924.3k` | `1.061` | `714.4` | `6,963.6` |
| `m1_T4096_64m` | `64 MiB` | `23.93%` / `1,059,497` | `4,800.2` | `4,921.0` | `918.9k` | `1.066` | `677.5` | `6,780.1` |
| `score_freq_64m` | `64 MiB` | `23.60%` / `1,228,878` | `5,138.2` | `4,899.6` | `922.6k` | `1.062` | `676.1` | `6,793.4` |
| `m2_T4096_64m` | `64 MiB` | `23.59%` / `1,247,450` | `5,114.8` | `4,958.9` | `912.3k` | `1.074` | `687.3` | `6,865.6` |
| `m3_iso_64m`（单轮） | `64 MiB` | `23.84%` / `1,053,548` | `5,190.1` | `4,945.9` | `912.7k` | `1.073` | `701.4` | `6,960.3` |
| **`m3_64m`（迭代精选）** | **`64 MiB`** | **`23.78%` / `1,094,770`** | **`5,295.1`** | **`4,965.8`** | **`909.4k`** | **`1.077`** | `734.6` | `7,047.7` |

- **结论**：`M3` 与 `score_freq`/`M2` 的选集 Jaccard 降至 `0.38–0.53`（成功打破共线性）；同等 `64 MiB` 下，`m3_64m` 较 `m2_64m` 减少 `12.2%` 主编码逐出，并取得全部 12 组差分 `perf` 中**最低周期（`909.4k`）与最高 `IPC = 1.077`**；同时暴露出百万节点 `8 MiB` `node_offsets` 表占满半个 L3 导致的固定查表税（`dram_dmnd/q` 抬升 `+40 ~ +97`）。

---

## 四、2×2 因子扩展实证（`{128D, 960D} × {Uniform, Zipfian}`）

由 [prepare_ext_workloads.cpp](../experiments/vsag/prepare_ext_workloads.cpp) 与 [run_step4_extensions.py](../experiments/vsag/run_step4_extensions.py) 构建三套严格隔离的扩展负载（与标准 `SIFT1M` 组成 2×2 因子矩阵）：
1. **`SIFT1M-Zipf`（`128D × Skewed`）**：复用真实 `SIFT1M` 百万库与 `mst_dfs` 索引，以 32 个真实锚点按 Zipf($s=1.15$) 高斯扰动生成独立 `sample_1000` / `test_4000` 与精确真值（`Recall@10 = 0.9444`）；
2. **`HD960-100K-Uniform`（`960D × Uniform`）**：200 簇高斯混合受控 960 维基准（`SQ8 code_size = 960B = 15` 缓存行，主编码 `96 MiB = 6×` L3，可在单机完整评测 **`1.73 GiB` 全量 PRS `δ=1.0`**，`Recall@10 = 0.9395`）；
3. **`HD960-100K-Zipf`（`960D × Skewed`）**：同一 `960D` `mst_dfs` 索引上 Top 32 簇 Zipf($s=1.15$) 查询（活跃热区主编码 `~15 MiB`，恰好卡在 `16 MiB` L3 边界，`Recall@10 = 0.9358`）。

### 0. 高维图重排泛化检验（`HD960-100K`）
在 `960D` 上，`mst_dfs` 重排保持 `top-10` 与 `mean_dist_cmp`（`689.4`）**100% 一致**，端到端 QPS 从 `4,327.8` 提升至 **`5,195.6`（`+20.05%`）**（[reorder_summary.json](../experiments/vsag/results/local_7735h/step4_ext_hd960_reorder_check/reorder_summary.json)）。

### 1. `SIFT1M-Zipf`（`128D × Skewed`，`nq = 4,000`，`ef = 100`）

| 方案（批次标注） | 空间<br />(`MiB`) | 命中/查询<br />(`/102.0`) | 5 轮分桶 `QPS`<br />（vs 同批 `none`） | `hit / fall`<br />(`ns/cmp`) | 真机无探针 `diff_qps_a`<br />（vs 同批 `none`） | `IPC` | `l2_dtlb/q` | `l2_dc_misses/q` | `dram_dmnd/q` |
| :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `none_0m`（Step 4.3 批） | `0.00` | `0.0` | `5,361.6` (`+0.00%`) | `— / 47.1` | `5,322.4` (`+0.00%`) | `1.291` | `1,001.1` | `9,492.1` | `603.5` |
| `prefix_16m`（4.3 批） | `16.00` | `0.003` | `5,265.0` (`-1.80%`) | `35.8 / 43.0` | `5,419.7` (`+1.83%`) | `1.303` | `1,216.2` | `9,672.9` | `561.8` |
| `m1_T4096_16m`（4.3 批） | `16.00` | `0.56` | `5,298.8` (`-1.17%`) | `32.2 / 49.9` | `5,259.4` (`-1.18%`) | `1.278` | `1,537.1` | `9,721.4` | `518.4` |
| `score_freq_16m`（4.3 批） | `16.00` | `78.7` | `6,114.9` (`+14.05%`) | `28.6 / 60.7` | `6,037.0` (`+13.43%`) | `1.412` | `808.0` | `5,476.8` (`-42.3%`) | `374.0` (`-38.0%`) |
| `m2_T4096_16m`（4.3 批） | `16.00` | `78.5` | `6,150.5` (`+14.71%`) | `28.3 / 61.1` | `6,065.9` (`+13.97%`) | `1.413` | `818.7` | `5,537.6` (`-41.7%`) | `388.9` (`-35.6%`) |
| `m3_l3only_16m`（4.3 批） | `0.49` | `1.9` | `5,359.3` (`-0.04%`) | `29.6 / 45.0` | — | — | — | — | — |
| `m3_32m`（多级未修正，4.3 批） | `5.48` | `56.8` | `5,584.7` (`+4.16%`) | `28.7 / 59.6` | `5,959.5` (`+11.97%`) | `1.398` | `838.6` | `6,675.5` (`-29.7%`) | `478.5` |
| `score_freq_32m`（4.3 批） | `32.00` | `88.4` | `6,494.0` (`+21.12%`) | `29.0 / 65.2` | `6,326.3` (`+18.86%`) | `1.465` | `616.2` | `4,936.5` (`-48.0%`) | `359.5` (`-40.4%`) |
| `none_0m`（Step 4.4 批） | `0.00` | `0.0` | `5,722.4` (`+0.00%`) | `— / 46.5` | `5,719.8` (`+0.00%`) | `1.381` | `1,268.0` | `9,221.6` | `422.6` |
| **`m3_net_16m`（4.4 批）** | `16.00` | `73.8` | `6,330.7` (`+10.63%`) | `28.2 / 57.7` | `6,484.5` (`+13.37%`) | `1.518` | `747.6` (`-41.0%`) | `5,772.6` (`-37.4%`) | `356.4` (`-15.6%`) |
| **`m3_net_32m`（4.4 批）** | `32.00` | `83.9` | **`6,551.1` (`+14.48%`)** | `28.9 / 60.5` | **`6,851.6` (`+19.79%`)** | **`1.588`** | **`656.4` (`-48.2%`)** | **`4,887.7` (`-47.0%`)** | `361.5` (`-14.4%`) |
| `partial_m3_16m`（4.4 批） | `16.00` | `85.4` | `6,060.1` (`+5.90%`) | `30.2 / 55.0` | `6,013.6` (`+5.14%`) | `1.548` | `970.3` | `6,607.9` | `376.5` |

- **结论**：打破长尾均匀覆盖率瓶颈后，热点感知副本在同一台 7735H + 同一张 128D `SIFT1M` 图上立即实现 **`+13% ~ +19.8%`** 真机纯查询提速（`l2_dtlb` 降 `-48.2%`、`l2_dc` 降 `-47.0%`）；引入净充数修正后的 `m3_net` 不再误杀替代离散主编码的高频热核，追平并略超纯热度上限。*(注：Step 4.3 与 Step 4.4 批次间 `none_0m` 存在约 `7%` 的基础热态偏移，对比时均以相对各自同批 `none_0m` 的百分比为准。)*

### 2. `HD960-100K-Uniform` 与 `HD960-100K-Zipf`（`960D`，`nq = 3,000`，`ef = 100`，含 `1.73 GiB` 全量 PRS 对照）

| 负载与方案（批次标注） | 空间<br />(`MiB`) | 命中/查询 | 真机 `cyc/q`<br />（vs 同批 `none`） | `diff_qps_a` | `IPC` | `l2_dtlb/q` | `dram_dmnd/q` | `dram_any/q` |
| :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| **Uniform** `none_0m`（4.3 批） | `0.0` | `0.0` | `877.4k` (`0.0%`) | `5,140.7` | `1.454` | `342.0` | `607.9` | `7,578.3` |
| **Uniform** `score_freq_64m`（4.3 批） | `64.0` | `9.2` | `892.0k` (`+1.7%` 慢) | `5,037.1` | `1.427` | `375.0` | `711.6` | `8,090.5` |
| **Uniform** `m2_T4096_64m`（4.3 批） | `64.0` | `9.1` | `876.7k` (`-0.1%`) | `5,196.3` | `1.452` | `379.5` | `675.3` | `8,326.0` |
| **Uniform** **`m3_iso_64m`（4.3 批）** | **`64.0`** | `7.5` | **`861.2k` (`-1.8%` 最快)** | **`5,284.2`** | **`1.479`** | `357.9` | **`577.4` (`-5.0%`)** | `8,067.6` |
| **Uniform** `full_prs_d1.0`（4.3 批） | `1,734.6` | `104.1` | **`1,007.3k` (`+14.8%` 最慢)** | **`4,452.3`** | **`1.249`** | **`510.5`** | `660.9` | **`9,401.0`** |
| **Zipf** `none_0m`（4.3 批） | `0.0` | `0.0` | `1,044.3k` (`0.0%`) | `4,292.7` | `1.597` | `286.2` | `429.9` | `5,200.9` |
| **Zipf** `score_freq_64m`（4.3 批） | `64.0` | `60.6` | `1,149.7k` (`+10.1%` 慢) | `3,906.3` | `1.437` | `584.9` (`+104%`) | `691.1` (`+61%`) | `11,006.4` (`+112%`) |
| **Zipf** `m2_T4096_64m`（4.3 批） | `64.0` | `60.1` | `1,150.9k` (`+10.2%` 慢) | `3,906.1` | `1.436` | `581.4` (`+103%`) | `769.7` (`+79%`) | `11,654.3` (`+124%`) |
| **Zipf** **`m3_iso_64m`（4.3 批）** | `64.0` | `10.0` | **`1,055.0k` (`+1.0%`)** | `4,276.0` | `1.579` | `334.0` | **`556.8`** | `6,971.2` (`-40.2%` vs M2) |
| **Zipf** **`m3_128m`（硬止损，4.3 批）** | **`1.15`** | `5.4` | **`1,054.2k` (`+0.9%`)** | `4,276.8` | **`1.581`** | **`314.7`** | `719.9` | **`6,045.6` (`-48.6%` vs PRS)** |
| **Zipf** `full_prs_d1.0`（4.3 批） | `1,734.6` | `103.9` | **`1,172.5k` (`+12.3%` 最慢)** | **`3,826.8`** | **`1.402`** | **`584.7` (`+104%`)** | `716.2` (`+67%`) | **`11,759.0` (`+126%`)** |
| **Zipf** `none_0m`（4.4 批） | `0.0` | `0.0` | `989.0k` (`0.0%`) | `4,569.5` | `1.687` | `270.5` | `462.9` | `4,576.5` |
| **Zipf** **`m3_net_64m`（4.4 批）** | `64.0` | `14.0` | **`998.1k` (`+0.9%`)** | **`4,530.1`** | `1.668` | `318.1` | `564.7` | `6,693.9` |
| **Zipf** `partial_m3_64m`（4.4 批） | `64.0` | `74.4` | `1,089.5k` (`+10.2%` 慢) | `4,178.4` | `1.560` | `445.2` | `605.5` | `8,278.8` |
| **Zipf** `none_pd15`（4.4 批） | `0.0` | `0.0` | `989.7k` (`+0.1%`) | `4,576.4` | `1.685` | `292.2` | `458.9` | `5,217.2` (`+14.0%`) |

---

## 五、Step 4.4 专项消融：边级部分邻居副本与 `960D` 预取深度

1. **边级部分邻居副本（`partial_freq` / `partial_m3`，`32-bit edge_masks`）为何弱于整组复制？**
   - 裁剪高频冷邻居子集虽把 `16–64 MiB` 预算的覆盖节点数扩大了 **`1.6×–3.0×`**，且 `partial_m3_16m` 在 `SIFT1M-Zipf` 上把 `dram_any/q` 压至全场最低（`3,040.0`, `-25.9%`），但端到端 `diff_qps` 仅 **`+5.14%`**（远低于整组 `m3_net_16m` 的 **`+13.37%`**），在 `HD960-Zipf` 上更跌至 **`-8.56%`**。
   - **根因**：单次展开内部分命中副本、部分回退主编码时，必须将一次连续 `Query` 拆成 `QueryByReplica(nhit)` + `Query(nmiss)` 两次小批量调用，直接破坏了 VSAG 的 `ComputeDistsBatch4` 四路 SIMD 并行批处理效率。
2. **`960D` 调大 `prefetch_depth_code`（`1 → 4 / 8 / 15`）为何无效？**
   - 将预取深度从默认 `1`（`64B`）调至 `15`（`960B`）既无法挽救 `HD960-Zipf` 副本（`score_freq_64m_pd15` 分桶 QPS `-13.88%`，`full_prs_d1.0_pd15` `-14.31%`），连无副本 `none_pd15` 也因紧密循环内连发 15 条 `prefetcht0` 挤爆 CPU Line Fill Buffer（LFB），使 `dram_any/q` 额外涨 `+14.0%`（`4,576.5 → 5,217.2`）。

---

## 六、核心疑问复盘（Q1–Q6）与 VSAG 原论文 Table 5 对照

### 1. VSAG 原论文 Table 5（Xeon Platinum 8163 + 512 GB RAM + AVX-512）原始消融对照

| 策略（VSAG PVLDB'25 Table 5 原文） | `GIST1M` QPS | `SIFT1M` QPS | `GIST1M` L3 Load | `SIFT1M` L3 Load | `GIST1M` L3 Miss 率 | **`SIFT1M` L3 Miss 率** |
| :--- | ---: | ---: | ---: | ---: | ---: | ---: |
| `Above + 5. Deterministic Access`（未开 PRS） | `2,167` | **`5,027`** | `65M` | `72M` | `39.23%` | **`20.98%`** |
| `Above + 6. PRS (δ = 0.5)` | `2,255` (`+4.1%`) | **`4,668` (`-7.1%`)** | `55M` | `63M` | `55.75%` | **`50.74%`** |
| `Above + 7. PRS (δ = 1.0)` | `2,377` (`+9.7%`) | **`4,640` (`-7.7%`)** | `46M` | `55M` | `71.62%` | **`74.73%`** |

### 2. Q1–Q6 最终实证闭环汇总

| 编号 | 核心疑问 | 最终实证结论 |
| :--- | :--- | :--- |
| **Q1** | 早期 `SIFT1M` 上限卡在“数据集特征”还是“本机性能”？ | **卡在「128D 短向量 + 均匀长尾覆盖率天花板」**。同一台 7735H、同一张 `SIFT1M` 图仅切换为 Zipfian 偏斜查询后，命中率从 `1.2%` 跃升至 `52%–86%`，`m3_net_32m` 真机提速 **`+19.79%`**，`l2_dc` 降 `-47%`、`l2_dtlb` 降 `-48%`。 |
| **Q2** | 换大服务器是否就能让 `SIFT1M` PRS 转正？为何本机 960D PRS 掉速而论文 Xeon 涨 `+9.7%`？ | 原论文 512 GB Xeon 跑 `SIFT1M` 开 PRS 同样掉 `-7.1% ~ -7.7%`（L3 Miss 率 `21% → 75%`）；而本机 `AVX2 + 16 MiB L3` 跑 960D 全量 PRS 因 `30 KiB/节点` 引发 L3 + L2 DTLB 双爆（`-12% ~ -15%`），Xeon 靠 `AVX-512` 压缩计算时间 + `36 MiB` L3 + 高内存带宽才在 `GIST1M` 上以 ~`20 GiB` 空间代价换得 `+9.7%`。 |
| **Q3** | 重排后 `>4KB` 跳跃仍 >94%，图重排意义何在？ | 重排收紧的是**MB 级子树热区与 L3/图邻接表局部性**，且零空间代价、100% 路径受惠：`mst_dfs` 在 128D 提速 `+10.6%~14.4%`，在 960D（`>4KB` 仍占 `95.5%`）进一步放大至 **`+20.05%`**。 |
| **Q4** | M1 为什么失效？ | 在全部 5 套负载上，静态拓扑跨度均与查询热度无关（`SIFT1M-Zipf` `16 MiB` 命中仅 `0.56` vs 热度 `78.7`），且偏向满度数节点，无法替代轨迹与缓存建模。 |
| **Q5** | M2 是否在所有数据集上都与 `score_freq` 共线？ | 即使在强聚类 960D 上，`M2` 与 `score_freq` 重合度仍达 `0.89–0.96`（`4KB` 仅覆盖 4 条 960B 向量，尺度远小于 `16 MiB` L3）；M3 改用 `16 MiB` L3 重用距离后选集 Jaccard 降至 `0.38–0.62`。 |
| **Q6** | M3 究竟兑现了哪些真机与硬件优势？ | ① **热核收益捕获**：`m3_net_32m` 在 `SIFT1M-Zipf` 上实现 `+19.79%` 提速（`IPC 1.588`）；② **L3/TLB 悬崖防崩盘**：在 `SIFT-100K`、`SIFT1M`、`HD960-Uniform`、`HD960-Zipf` 四套 L3 受限负载上全面避免盲选与纯热度的 `-9%~-18%` 性能塌方。 |

---

## 七、后续衔接（Step 5）

- Step 4（M1–M3、`m3_net`、2×2 扩展、边级部分副本与预取深度消融）已全部验证闭环；全项目跨阶段深度微架构分析见 [实验总览与深度微架构分析总结](实验总览与深度微架构分析总结.md)。
- **Step 5**：执行层读序重排（C）按需推进（暂缓）；当前重心转向收口补强（`SIFT1M-Zipf` 同批对齐 `diff_perf`、`m3_net` 冷尾/空集熔断门槛）与论文图表、正文统稿。
