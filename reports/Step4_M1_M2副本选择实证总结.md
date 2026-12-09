# Step 4（M1–M2 阶段）完整总结：重排图上的预算内副本选择与对照实证

更新：2026-12-08（测试环境：本地原生 Ubuntu 24.04，AMD Ryzen 7 7735H，`16 MiB` 单共享 L3，64B 缓存行，单核绑定 `taskset -c 2`，`OMP_NUM_THREADS=1`，`OPENBLAS_NUM_THREADS=1`，统一底图为 Step 3 选定的 **`mst_dfs` 重排静态图**，独立测试集 `nq = 9,000`，采样轨迹集严格隔离为 `sift_query_sample_1000.fvecs`）。

> **一句话主线定位**：Step 4（M1–M2 阶段，暂未接入 M3 与执行层 C）在 `mst_dfs` 已重排的 `HGraph/SQ8` 上实现了统一的预算约束副本选择框架（`none` / `prefix` / `random` / 成本匹配 `random_matched` / `M1` / `M1_low` / `score_freq` / `M2`），在 `SIFT-100K` 与 `SIFT1M` 上完成预算扫描、阈值与反向消融、`ef_search` 曲线及 `16 MiB` LRU 回放，**实证了 M2/热度相对静态与随机基线的命中倍增效应，同时也准确定位出“纯静态跳跃失效（M1）”“长尾覆盖率与共线性瓶颈（M2）”以及“热点副本逐出主编码（L3 冲突）”三大限制，为后续 M3 缓存风险—收益模型提供了直接实证依据。**

---

## 一、每一步分别做了什么？（代码与工程产出）

### Step 4.1：统一成本核算与多策略副本选择器

- **统一空间成本口径**：全部策略统一采用 Step 2.2 验证最优的 `64B` 对齐粒度，单节点副本成本为：
  $$
  \text{slot\_bytes}(A) = \left\lceil \frac{d(A) \cdot C}{64} \right\rceil \times 64
  $$

  在相同字节预算 $B$（`SIFT-100K`：`2/4/8/16 MiB`；`SIFT1M`：`8/16/32/64 MiB`）下做确定性单位字节收益排序与贪心入选。
- **VSAG 内核扩展**（[neighbor_replica.h](../experiments/vendor/vsag/src/impl/neighbor_replica.h)、[hgraph.cpp](../experiments/vendor/vsag/src/algorithm/hgraph.cpp)）：
  - 重构并统一 `SelectReplicaNodes` 与 `GreedySelectByScores`，支持：
    - **`prefix`**：按重排后编号前缀 $0, 1, \dots$ 在预算 $B$ 内顺次入选；
    - **`random`**：固定多种子随机洗牌并在预算 $B$ 内入选；
    - **`random_matched`（度数/组成本匹配随机对照）**：读取参考选集（如 `M2`）各 `slot_bytes` 桶的选中数量，在每个成本桶内等量随机抽样，严格剥离“节点度数/体积偏好”混杂因素；
    - **`m1` / `m1_low`（静态纯布局基线 & 反向检验）**：直接读取 `bottom_graph_` 邻居表与 `MemoryBlockIO` 真实虚拟地址 $p(v)$，统计每节点邻接表连续大跨跳数 $J(A) = \sum_{j=2}^{d}\mathbf{1}[\max(0, |p(v_j)-p(v_{j-1})|-C) > T]$（支持 $T \in \{0, 512, 4096\}$），并支持按得分升序选取的反向对照 `m1_low`；
    - **`freq_file`（`score_freq`）** 与 **`score_file`（`M2`）**：读取二进制频率/得分向量按 `score / slot_bytes` 贪心入选；
    - 新增 `export_mask_path` 选项将精确选集掩码导出，确保 `replay_lru` 与真机评测使用完全一致的节点集合。
  - 所有 VSAG 累计改动已导出为补丁：[0004-step4-m1-m2-selection.patch](../experiments/vsag/patches/0004-step4-m1-m2-selection.patch)。

### Step 4.2：严格隔离的采样轨迹评分（M2）与稳定性检验

- 编写独立 C++ 评分工具 [score_replicas.cpp](../experiments/vsag/score_replicas.cpp)：
  - 先用独立 `1,000` 条采样查询（`sift_query_sample_1000.fvecs`，`ef_search=100`）在 **`mst_dfs` 重排底图** 上导出精确访问轨迹 `sample1k_*_mst_dfs_ef100.trace.bin` 与真实地址布局 `.layout.bin`；
  - 仅在**单次节点展开内部的 `visited` 过滤后有效邻居序列** $[u_1, \dots, u_m]$ 中统计跨越阈值 $T \in \{0, 512, 4096\}$ 的跳跃次数 $J_{\text{query}}(A)$（不跨查询或不同展开拼接），同时汇总 `sample_freq.bin`（已核对与 `bench_hgraph --sample-freq-out` 完全一致）；
  - **采样统计特征与稳定性校验**：
    - `SIFT-100K`（`sample1k`）：共 `100,569` 次展开、`1,393,920` 次过滤后距离计算，展开内跳跃 `>0B / >512B / >4096B` 分别占 `98.90% / 97.33% / 95.05%`；非零节点 `52,627` 个；前 500 条 vs 全量 1,000 条样本选集 Jaccard 稳定度 `0.39–0.44`；`score_freq` 与 `m2_T4096` 选集重叠度 `0.87–0.90`。
    - `SIFT1M`（`sample1k`）：共 `101,229` 次展开、`1,835,862` 次过滤后距离计算，展开内跳跃 `>0B / >512B / >4096B` 分别占 `99.27% / 97.98% / 96.49%`；非零节点 `91,848` 个（平均每节点仅被展开 `1.10` 次）；前 500 条 vs 全量 1,000 条选集 Jaccard 稳定度为 `0.24–0.35`（反映长尾平坦分布）；`score_freq` 与 `m2_T4096` 选集重叠度 `0.78–0.91`。

### Step 4.3：一致性校验、全组预算扫描与 `16 MiB` LRU 回放

- 在 [bench_hgraph.cpp](../experiments/vsag/bench_hgraph.cpp) 增加 `--replica-threshold`、`--replica-seed`、`--replica-score-file`、`--replica-ref-mode`、`--replica-export-mask`，并在 [replay_lru.cpp](../experiments/vsag/replay_lru.cpp) 新增 `--mask-spec` 支持任意选集精确回放。
- 编写 [verify_step4_consistency.py](../experiments/vsag/verify_step4_consistency.py) 校验全部 12 种选择模式在 `SIFT-100K`（`mst_dfs`）上的 `top-10` 外部标签与 `dist_cmp` 100% 一致性。
- 编写 [run_step4_m1_m2.py](../experiments/vsag/run_step4_m1_m2.py) 对 `SIFT-100K` 与 `SIFT1M` 依次跑完：
  1. `ef=100` 4 档预算扫描（`5` 轮中位数 QPS + `--bucket-timing` 分桶耗时）；
  2. `T ∈ {0, 512, 4096}`、反向 `m1_low` 与多随机种子消融；
  3. 独立测试集 `test_9000` 轨迹在 `16 MiB / 16-way` LRU 模拟器上的完整缓存回放；
  4. 代表预算（`100K@4 MiB`、`1M@16 MiB`）下的 `ef_search ∈ {32, 64, 100, 128, 256}` Recall@10–QPS 扫描。

---

## 二、所有结果文件位置与字段说明

所有 Step 4（M1–M2）原生实验产出位于 `experiments/vsag/results/local_7735h/`：

1. **一致性校验目录**：
   - [step4_consistency_sift100k_mst_dfs](../experiments/vsag/results/local_7735h/step4_consistency_sift100k_mst_dfs)：包含 `none`、`prefix_8m`、`random_8m`、`m1_T0/512/4096_8m`、`m1_low_8m`、`freq_8m`、`m2_T0/512/4096_8m`、`rmatch_m2_8m` 的 `bench.csv`、`summary.json` 与 `ids/`（`100%` 一致）。
2. **`SIFT-100K` 全组评测目录**：
   - [step4_m1_m2_sift100k_mst_dfs](../experiments/vsag/results/local_7735h/step4_m1_m2_sift100k_mst_dfs)：
     - [budget_sweep_ef100.csv](../experiments/vsag/results/local_7735h/step4_m1_m2_sift100k_mst_dfs/budget_sweep_ef100.csv)：`2/4/8/16 MiB` 全组 `median_qps`、`median_p95_us`、`mean_replica_hits`、`hit_ns_per_cmp`、`fallback_ns_per_cmp`。
     - [lru_16mib_ef100.csv](../experiments/vsag/results/local_7735h/step4_m1_m2_sift100k_mst_dfs/lru_16mib_ef100.csv)：`16 MiB` LRU 回放明细（`main_hit_rate`、`main_misses`、`main_evicted_by_replica`、`replica_accesses`）。
     - [ef_sweep_4m.csv](../experiments/vsag/results/local_7735h/step4_m1_m2_sift100k_mst_dfs/ef_sweep_4m.csv)：`4 MiB` 预算下 `ef=32..256` Recall@10–QPS 汇总。
3. **`SIFT1M` 全组评测目录**：
   - [step4_m1_m2_sift1m_mst_dfs](../experiments/vsag/results/local_7735h/step4_m1_m2_sift1m_mst_dfs)：
     - [budget_sweep_ef100.csv](../experiments/vsag/results/local_7735h/step4_m1_m2_sift1m_mst_dfs/budget_sweep_ef100.csv)：`8/16/32/64 MiB` 全组（含 `16 MiB` 阈值/反向/多种子消融）`ef=100` 汇总。
     - [lru_16mib_ef100.csv](../experiments/vsag/results/local_7735h/step4_m1_m2_sift1m_mst_dfs/lru_16mib_ef100.csv)：`test_9000` 轨迹 `16 MiB` LRU 回放明细。
     - [ef_sweep_16m.csv](../experiments/vsag/results/local_7735h/step4_m1_m2_sift1m_mst_dfs/ef_sweep_16m.csv)：`16 MiB` 预算下 `ef=32..256` Recall@10–QPS 汇总。

---

## 三、核心实证结果与深度分析

### 1. `SIFT1M`（`mst_dfs` 底图，`128 MiB >> 16 MiB` L3，`ef_search = 100`）核心对照表

*(无副本基线 `none_0m`：`Recall@10 = 0.973556`，`QPS = 5,186.6`，`P95 = 243.9 us`，`16 MiB` LRU `main_hit = 24.80%`，`main_miss = 36,002,999`。)*

| 预算 $B$ | 方法                          |          选中节点数 | 每查询副本命中<br />`hits / 101.2` |    5 轮中位数 `QPS` | `hit_ns_per_cmp`<br />/ `fall_ns_per_cmp` | LRU 主编码命中率<br />`main_hit` | LRU 副本逐出主编码<br />`ev_by_rep` |
| :--------- | :---------------------------- | ------------------: | -----------------------------------: | --------------------: | --------------------------------------------: | ---------------------------------: | ------------------------------------: |
| `8 MiB`  | `prefix`                    |           `3,249` |                             `0.41` |           `5,114.2` |                            `42.5 / 52.7 ns` |                         `24.55%` |                            `69,994` |
| `8 MiB`  | `random_matched`            |           `2,315` |                             `0.30` |           `5,028.3` |                            `35.6 / 54.9 ns` |                         `24.51%` |                           `103,998` |
| `8 MiB`  | `m1_T4096`                  |           `2,048` |                             `0.32` |           `5,230.4` |                            `36.1 / 56.5 ns` |                         `24.52%` |                           `123,868` |
| `8 MiB`  | `score_freq`                |           `2,345` |                             `0.65` |           `5,141.4` |                            `34.6 / 56.8 ns` |                         `24.38%` |                           `227,050` |
| `8 MiB`  | `m2_T4096`                  |           `2,315` |                   **`0.66`** |           `5,094.3` |                            `36.5 / 60.4 ns` |                         `24.38%` |                           `230,815` |
| `16 MiB` | `prefix`                    |           `6,487` |                             `0.65` |           `5,248.5` |                            `42.0 / 54.4 ns` |                         `24.55%` |                           `118,389` |
| `16 MiB` | `random`                    |           `5,856` |                             `0.59` |           `5,190.0` |                            `39.8 / 55.9 ns` |                         `24.48%` |                           `158,836` |
| `16 MiB` | `random_matched`            |           `4,734` |                             `0.59` |           `5,136.4` |                            `36.0 / 56.3 ns` |                         `24.46%` |                           `196,973` |
| `16 MiB` | `m1_T4096`                  |           `4,096` |                             `0.70` |           `5,076.1` |                            `32.9 / 53.8 ns` |                         `24.43%` |                           `274,937` |
| `16 MiB` | `m1_low_T4096`（反向）      |          `12,293` |                             `0.87` |           `5,189.5` |              **`64.8`** `/ 55.8 ns` |                         `24.52%` |                            `69,569` |
| `16 MiB` | `score_freq`                |           `4,780` |                             `1.23` |           `5,111.8` |                            `34.0 / 55.8 ns` |                         `24.23%` |                           `411,115` |
| `16 MiB` | `m2_T4096`                  |           `4,734` |                   **`1.23`** |           `5,215.6` |                            `34.3 / 56.2 ns` |                         `24.22%` |                           `415,219` |
| `32 MiB` | `random_matched`            |           `9,790` |                             `1.22` |           `5,190.2` |                            `35.6 / 54.5 ns` |                         `24.33%` |                           `391,423` |
| `32 MiB` | `m1_T4096`                  |           `8,192` |                             `1.46` |           `5,239.5` |                            `32.9 / 54.8 ns` |                         `24.23%` |                           `573,885` |
| `32 MiB` | `score_freq` / `m2_T4096` |   `9,854 / 9,790` |            **`2.36 / 2.28`** |  `5,046.8 / 5033.6` |                            `35.1 / 34.1 ns` |                 `23.95 / 23.97%` |                 `739,512 / 722,183` |
| `64 MiB` | `prefix`                    |          `25,799` |                             `2.20` |  `4,721.7` (-8.96%) |                            `40.7 / 59.4 ns` |                         `24.46%` |                           `455,318` |
| `64 MiB` | `random_matched`            |          `19,386` |                             `2.36` |           `5,141.8` |                            `35.4 / 55.8 ns` |                         `24.11%` |                           `750,620` |
| `64 MiB` | `m1_T4096`                  |          `16,384` |                             `2.79` |  `4,800.2` (-7.45%) |                            `32.8 / 55.2 ns` |                         `23.93%` |                         `1,059,497` |
| `64 MiB` | `score_freq` / `m2_T4096` | `19,846 / 19,386` |            **`3.96 / 3.92`** | `5,138.2 / 5,114.8` |                            `34.5 / 34.0 ns` |                 `23.60 / 23.59%` |             `1,228,878 / 1,247,450` |

### 2. `SIFT-100K`（`mst_dfs` 底图，`12.8 MiB < 16 MiB` L3，`ef_search = 100`）核心对照摘要

- **副本命中数对比（同预算效率）**：在 `2 / 4 / 8 / 16 MiB` 下，`m2_T4096` 与 `score_freq` 的每查询命中次数分别为 `2.20 / 4.01 / 7.21 / 12.89` 与 `2.23 / 4.10 / 7.31 / 13.23`（占 `100.6` 次展开的 `2.2%–13.1%`），持续达到同预算 `random_matched`（`0.81 / 1.55 / 3.12 / 6.21`）与 `m1_T4096`（`0.80 / 1.58 / 3.01 / 6.04`）的 **2.1–2.8 倍**。
- **小工作集 L3 反噬效应**：由于 `SIFT-100K` 主编码仅 `12.8 MiB`，无副本时 `16 MiB` L3 命中率高达 **`96.52%`**；加入 `8–16 MiB` 高热副本后，副本访问本身占据大量 L3 缓存行（`16 MiB` 下 `rep_acc = 400 万`），导致 `main_evicted_by_replica` 飙升至 `54.2 万–105.2 万`，主编码命中率跌至 **`88.90%`**、回退单次耗时从 `43.3 ns` 升至 `46.6–52.1 ns`，完全抵消了 `hit_ns_per_cmp = 34.7 ns` 的本地加速。

---

## 四、四个核心科学结论与对 Step 4（M3）的直接指导

1. **结论 A（M1 静态纯布局基线失效原因）**：
   - 在重排后的图上，**M1 无法捕捉热点**——`m1_T4096` 的副本命中率在 `SIFT-100K` 上与 `random_matched` 几乎完全相等（`8 MiB` 下 `3.01` vs `3.12`），在 `SIFT1M` 上也仅略高一点（`16 MiB` 下 `0.70` vs `0.59`）。原因是 `M1` 只看邻接表结构跨度，而结构跨度本身与查询热度无关；同时因 `J(A) / slot_bytes` 隐含偏好满度数节点（`deg=32`，`slot=4096B`），使 `m1` 实际在挑选“满度数节点”，对比 `m1_low_T4096`（专挑低度节点，`hit_ns_per_cmp = 64.8 ns`）证实了做**成本匹配随机对照（`random_matched`）**的必要性。
2. **结论 B（M2 / 热度选点的结构性优势与端到端局限）**：
   - 借助独立采样轨迹，`M2` 与 `score_freq` 在同等空间预算下的副本命中次数稳定达到 `random_matched` / `M1` / `prefix` 的 **1.7–2.8 倍**，且命中副本路径单次距离计算从回退路径的 `54–60 ns` 稳定降至 **`33–36 ns`**。
   - **但 M2 与 `score_freq` 在当前设置下端到端 QPS 未明显拉开、且未能显著突破 `none` 基线**，原因有三重客观机理：
     1. **工作负载长尾平坦（覆盖率瓶颈）**：`SIFT1M` 查询分布近似均匀覆盖，`1,000` 条采样查询就触及 `91,848` 个节点（平均仅展开 `1.10` 次）。`16 MiB` 预算只能装下 `4,734` 个节点，在测试集上每条查询仅命中 **`1.23 / 101.2`（1.2%）** 次展开，即便 `64 MiB` 也仅命中 **`3.9%`**，绝大部分展开仍走回退路径；
     2. **重排后跳跃率依然极高（M2 与 `score_freq` 共线）**：`mst_dfs` 重排后仍有 **`96.49%`** 的真实邻居访问跨越 `> 4096B`，导致几乎所有展开的 $J_{\text{query}}(A) \approx 0.965(m-1)$ 与 $\text{freq}(A)$ 高度线性相关（两者的选集重叠度达 `78%–91%`）；
     3. **缓存逐出代价抵消局部收益**：在 `16 MiB` L3 下，`16–64 MiB` 副本区在测试集回放中产生 `41.5 万–124.7 万` 次 `main_evicted_by_replica`（主编码命中率从 `24.80%` 滑落至 `23.59%`），与 `1.2%–3.9%` 的命中加速相互抵消。
3. **结论 C（对下一步 M3 与补充实验的明确要求）**：
   - **M3（缓存风险—收益模型）的切入点更加明确**：M1/M2 只统计“跳跃次数/命中次数”，既不区分被命中的邻居是否已经因时间复用留在 L3（特别是 `SIFT-100K` 等高驻留区间），也不扣除 `Penalty_pollution`（副本逐出热主编码的代价）。M3 需要通过 LRU 重用距离与逐出代价，识别出“真正高冷读取比例 + 低污染风险”的高净收益集合，并验证能否避免在 L3 边界上做负收益复制。
   - **关于数据集/查询偏斜度（后续评估建议）**：标准 `SIFT1M` 随机测试集呈现近均匀长尾热度，小预算（`8–64 MiB`）命中率天花板仅 `0.6%–3.9%`；后续若评估副本选择在典型生产负载上的真实吞吐潜力，除了在标准 `SIFT1M` 上做 `M3` 消融外，建议按 [定题研究方案 §7.3](../notes/HGraph重排与副本选择_定题研究方案.md#L237-L239) 补充**高维数据集（如 `GIST1M` 960 维，单次随机访存跨越 15+ 缓存行、副本收益杠杆更大）**或**带偏斜（Zipfian / 热点簇）的 RAG 真实查询分布**。
