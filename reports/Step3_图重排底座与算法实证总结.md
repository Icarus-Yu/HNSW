# Step 3 完整总结：HGraph 主存储图重排底座、算法对比与缓存实证

更新：2026-12-08（测试环境：本地原生 Ubuntu 24.04，AMD Ryzen 7 7735H，`16 MiB` 单共享 L3，64B 缓存行，单核绑定 `taskset -c 2`，`OMP_NUM_THREADS=1`，`OPENBLAS_NUM_THREADS=1`，`nq = 9,000` 独立测试集）。

> **一句话主线定位**：Step 3 在静态 `HGraph/SQ8`（VSAG v0.15.0，`M=32, ef_construction=200`）上完成了“全结构重映射底座实现（Step 3.1）→ 三种静态重排算法对照（`mst` / `mst_dfs` / `rcm`，Step 3.2）→ 100% 算法等价性校验 + 5 轮 QPS 曲线 + `16 MiB` LRU 回放闭环（Step 3.3）”，不仅打通重排基础设施，还实证定位了 KBest 原版全局堆序的局部性退化问题，确立 **`mst_dfs`** 作为 Step 4 副本选择的统一已重排底座。

---

## 一、每一步分别做了什么？（代码与工程产出）

### Step 3.1：VSAG `HGraph` 全结构重映射底座

- **核心要求**：图重排只能改变节点在内存中的物理排列编号（双射 $\pi: \text{old\_id} \to \text{new\_id}$），**绝对不能改变图的拓扑连接、底层邻接表内部邻居顺序、量化距离计算与搜索轨迹**。
- **工程改造**：
  - 在 [flatten_interface.h](../experiments/vendor/vsag/src/data_cell/flatten_interface.h) 与 [flatten_datacell.h](../experiments/vendor/vsag/src/data_cell/flatten_datacell.h) 新增 `ReorderByPerm(inv_perm, count)`，直接按新编号重排原始量化字节（不经过二次编码，确保二进制完全等价）。
  - 在 [index.h](../experiments/vendor/vsag/include/vsag/index.h)、[index_impl.h](../experiments/vendor/vsag/src/index/index_impl.h)、[inner_index_interface.h](../experiments/vendor/vsag/src/algorithm/inner_index_interface.h)、[hgraph.h](../experiments/vendor/vsag/src/algorithm/hgraph.h) 与 [hgraph.cpp](../experiments/vendor/vsag/src/algorithm/hgraph.cpp) 暴露并实现 `HGraph::ReorderGraph(config_json)`，一次性同步重映射全部 6 处内部状态：
    1. `basic_flatten_codes_`（及开启重算时的 `high_precise_codes_`）；
    2. `bottom_graph_`（`GraphDataCell`）：先将全部底层邻接表快照进扁平 CSR，再按 `new_id` 写回映射后的邻居编号，**严格保持每个节点邻接表内原有顺序不变**；
    3. `route_graphs_`（各层 `SparseGraphDataCell`）：先预插所有映射后的节点键以确保 `node_version_` 完整，再写回映射后的上层邻接表并替换稀疏图指针；
    4. `entry_point_id_`：更新为 `perm[entry_point_id_]`；
    5. `label_table_`：同步置换 `label_table_` 数组与反向查表 `label_remap_`；
    6. 重排后自动重置 `replica_table_`，避免旧编号副本表残留失效。
  - 在 [bench_hgraph.cpp](../experiments/vsag/bench_hgraph.cpp) 增加 `--reorder-mode <none|mst|mst_dfs|rcm>` 参数，并支持 `--load-index` 加载已缓存原版静态图后执行离线重排再通过 `--save-index` 持久化落盘。
  - 所有 VSAG 源码累计补丁导出保存为：[0003-step3-graph-reorder.patch](../experiments/vsag/patches/0003-step3-graph-reorder.patch)。

### Step 3.2：三种静态重排算法实现与离线索引缓存

在新增头文件 [graph_reorder.h](../experiments/vendor/vsag/src/impl/graph_reorder.h) 中同时实现了三种**完全不依赖查询样本**的静态图重排算法，并内置了重排前后邻接表空间跨度统计（`ComputeBottomLayoutMetrics`）：

1. **`mst`（严格复现 KBest 论文 Algorithm 2）**：
   - 收集底层图去重后的无向边，调用 `ComputePairVectors` 计算 SQ8 边权，通过 Kruskal 并查集构建最小生成树（MST）；
   - 以 `entry_point_id_` 为根做后序拓扑遍历统计每个节点的子树规模 $\text{met}(v)$；
   - 从根出发维护全局最大堆（按 $\text{met}(v)$ 降序弹出）生成排列。
2. **`mst_dfs`（子树重分支优先 DFS 修复版）**：
   - 使用与 `mst` **完全相同**的 MST 与子树规模 $\text{met}(v)$；
   - 将“全局最大堆跨分支弹出”改为**重分支优先 DFS**（每个节点先访问 $\text{met}(v)$ 最大的整棵子树，再进入下一个兄弟分支），保证每棵子树全部节点落在连续的内部 ID 区间。
3. **`rcm`（Reverse Cuthill–McKee，2022 论文基线对照）**：
   - 在去重无向图上用 George–Liu 算法（最多 5 轮 BFS）定位低度数伪外围节点作为起点，按邻居度数升序做 BFS 遍历后反转序列，最小化图带宽。

- **已落盘的重排索引缓存**（均基于静态原版索引离线生成并复用至 Step 4）：
  - `SIFT-100K`：`experiments/data/sift1m/sift100k_sq8_m32_efc200_{mst,mst_dfs,rcm}.vsag`
  - `SIFT1M`：`experiments/data/sift1m/sift1m_sq8_m32_efc200_{mst,mst_dfs,rcm}.vsag`

### Step 3.3：一致性校验、5 轮 Recall–QPS 扫描与 `16 MiB` LRU 回放

1. **一致性校验脚本（[verify_step3_reorder.py](../experiments/vsag/verify_step3_reorder.py)）**：
   - 对每个数据集与每种重排模式，分别对比：**原版索引（`orig_none`）**、**内存中即时重排（`*_mem`）** 与 **保存重排索引后重新 `Deserialize` 加载（`*_disk`）** 三者的检索输出。
2. **多 `ef_search` 5 轮评测与 `16 MiB` LRU 回放脚本（[run_step3_reorder_eval.py](../experiments/vsag/run_step3_reorder_eval.py)）**：
   - 绑定单核 `taskset -c 2` 扫描 `ef_search ∈ {32, 64, 100, 128, 256}`（每档 1 轮预热 + 5 轮正式计时取中位数）；
   - 在 `ef_search = 100` 下调用 `bench_hgraph --trace-out` 导出重排后真实 `MemoryBlockIO` 虚拟地址布局与访存轨迹，并用 [replay_lru](../experiments/vsag/replay_lru.cpp) 回放 `16 MiB / 16-way` L3（含图邻接表竞争 `--include-graph 1`）。

---

## 二、所有结果文件位置与字段说明

所有 Step 3 实验输出均保存在 `experiments/vsag/results/local_7735h/`：

### 1. 一致性校验与布局统计目录

- 路径：[step3_reorder_verify_sift100k](../experiments/vsag/results/local_7735h/step3_reorder_verify_sift100k) 与 [step3_reorder_verify_sift1m](../experiments/vsag/results/local_7735h/step3_reorder_verify_sift1m)（另含初期单模式 `mst` 多 `ef` 校验目录 `step3_mst_consistency_sift100k`、`step3_mst_consistency_sift1m`）。
- 子目录结构（`orig_none`、`mst_mem`、`mst_disk`、`mst_dfs_mem`、`mst_dfs_disk`、`rcm_mem`、`rcm_disk`）：
  - `bench.csv`：各 `ef_search` 的 `recall_at_k`、`mean_dist_cmp`、`mean_hops`、`qps` 等指标。
  - `build_summary.json`：包含 `reorder_mode` 与 `reorder_stats`（`mst_seconds`、`remap_seconds`、`num_unique_edges`、`num_components` 以及重排前后 `before`/`after` 邻接表连续对的平均 ID 跨度 `mean_id_gap`、平均字节间隙 `mean_byte_gap`、跨 `64B`/`512B`/`4096B` 跳跃占比 `frac_jump_gt_*`）。
  - `ids/*_ef*.ids`：9,000 条测试查询返回的前 10 个**外部标签**二进制序列，用于字节级一致性比对（`.gitignore` 忽略）。

### 2. 5 轮 Recall–QPS 与 `16 MiB` LRU 回放汇总目录

- 路径：[step3_reorder_eval_sift100k](../experiments/vsag/results/local_7735h/step3_reorder_eval_sift100k) 与 [step3_reorder_eval_sift1m](../experiments/vsag/results/local_7735h/step3_reorder_eval_sift1m)
- 汇总文件：
  - `qps_summary.csv`：列为 `dataset, mode, ef_search, recall_at_10, median_qps, median_mean_us, median_p95_us, mean_dist_cmp`，记录 5 轮计时中位数。
  - `lru_summary.csv`：记录无副本时各布局在 `16 MiB` 16 路组相联 LRU 下的 `main_accesses`、`main_hits`、`main_misses`、`main_hit_rate`、`main_compulsory_misses`、`graph_accesses`、`graph_misses`。
  - 各子目录（`orig_none/`、`mst/`、`mst_dfs/`、`rcm/`）：保留完整 5 轮明细 `bench.csv`、单组 `lru_16mib.csv` 与运行日志（临时 `.trace.bin`/`.layout.bin` 在回放完成后已自动清理）。

---

## 三、如何读实验数据 & 核心实证结论汇总

### 结论 1（底座正确性）：全结构重映射与磁盘序列化 100% 算法等价

- 在 `SIFT-100K`（`ef ∈ {32, 100, 256}` / `100`）与 `SIFT1M`（`ef = 100`）上，`mst`、`mst_dfs`、`rcm` 的**即时重排版（`*_mem`）**与**重加载缓存版（`*_disk`）**，其全部 9,000 条查询的 `top-10` 外部标签序列、`Recall@10`（100K 为 `0.983978`，1M 为 `0.973556`）、`mean_dist_cmp`（100K 为 `1425.52`，1M 为 `1853.62`）与 `mean_hops`（100K 为 `110.53`，1M 为 `112.27`）均与原版 `orig_none` **完全一致（`ids_eq=True, dist_eq=True`）**。
- **意义**：后续 Step 4/5 测得的任何 Recall–QPS 差异与缓存命中变化，100% 来自内存地址布局与缓存行为，不含任何图连接或搜索轨迹偏差。

### 结论 2（算法对比核心发现）：KBest 原版全局堆序反而破坏局部性，改用 `mst_dfs` 才兑现稳定提速与 L3 命中提升

#### （1）`SIFT-100K`（10 万节点，SQ8 主编码 `12.8 MiB`，`ef_search = 100`）

| 布局模式              | 相邻邻居 ID 跨度<br />`mean_id_gap` | 大跨跳占比<br />`jump >4096B` | 5 轮中位数 `QPS`<br />（`ef=100`） |          `mean_us` / `p95_us` | `16 MiB` LRU 主编码命中率<br />`main_hit_rate` | LRU 主编码未命中<br />`main_misses` |
| :-------------------- | ------------------------------------: | ------------------------------: | -------------------------------------: | --------------------------------: | -------------------------------------------------: | ------------------------------------: |
| `orig_none`         |                          `16,600.7` |                      `98.85%` |                            `6,826.2` |               `146.49 / 188.41` |                                         `95.92%` |                         `1,510,795` |
| `mst`（KBest 原版） |                 `29,304.0` (+76.5%) |                      `99.37%` |                   `6,882.6` (+0.83%) |               `145.29 / 175.23` |                                         `95.83%` |                 `1,542,987` (+2.1%) |
| **`mst_dfs`** |        **`9,525.0`** (-42.6%) |            **`92.89%`** |        **`7,579.3` (+11.03%)** | **`131.94`** / `165.99` |                               **`96.29%`** |       **`1,371,784`** (-9.2%) |
| `rcm`               |                  `9,913.6` (-40.3%) |                      `97.31%` |                  `7,570.9` (+10.91%) | `132.09` / **`162.82`** |                                         `96.23%` |                 `1,393,183` (-7.8%) |

#### （2）`SIFT1M`（100 万节点，SQ8 主编码 `128 MiB`，`ef_search = 100`）

| 布局模式              | 相邻邻居 ID 跨度<br />`mean_id_gap` | 大跨跳占比<br />`jump >4096B` | 5 轮中位数 `QPS`<br />（`ef=100`） |      `mean_us` / `p95_us` | `16 MiB` LRU 主编码命中率<br />`main_hit_rate` | LRU 主编码未命中<br />`main_misses` | 离线重排耗时<br />`algo + remap` |
| :-------------------- | ------------------------------------: | ------------------------------: | -------------------------------------: | ----------------------------: | -------------------------------------------------: | ------------------------------------: | ---------------------------------: |
| `orig_none`         |                         `191,210.5` |                      `99.66%` |                            `4,545.4` |           `220.00 / 273.70` |                                         `18.90%` |                        `38,826,639` |                             `—` |
| `mst`（KBest 原版） |                `292,473.9` (+53.0%) |                      `99.89%` |                   `4,515.7` (-0.65%) |           `221.45 / 277.31` |                                         `18.41%` |                `39,064,278` (+0.6%) |                  `4.93s + 0.43s` |
| **`mst_dfs`** |                 `92,535.0` (-51.6%) |            **`94.78%`** |        **`5,024.9` (+10.55%)** | **`199.01 / 253.50`** |                               **`24.80%`** |      **`36,003,746`** (-7.3%) |                  `4.79s + 0.60s` |
| `rcm`               |       **`91,745.0`** (-52.0%) |                      `98.29%` |                   `4,841.0` (+6.50%) |           `206.57 / 259.39` |                                         `21.81%` |                `37,436,025` (-3.6%) |                  `3.16s + 0.65s` |

*(全 `ef_search` 扫描区间表现一致：`SIFT1M` 上 `mst_dfs` 在 `ef=32/64/100/128/256` 相对 `orig_none` 分别提升 `+10.6%` / `+13.4%` / `+10.55%` / `+10.7%` / `+14.4%`，而原版 `mst` 在高召回段 `ef=128/256` 反而下降 `-10.8%` 与 `-2.3%`。)*

- **机制拆解（为什么原版 `mst` 会失效而 `mst_dfs` 有效？）**：
  1. **原版 `mst`（KBest Algorithm 2）的缺陷**：KBest 原文第 17–23 行用单个全局优先队列 `Q` 按子树大小 $\text{met}(v)$ 弹出节点。由于近邻图 MST 在根节点与高连接枢纽附近存在多条同量级大分支，全局堆会在不同子树之间按“相似子树体积”交替横跳（例如先弹分支 A 顶层、再弹分支 B 顶层、再回到分支 A 次层），**把原本同一局部簇的节点拆散交错**。实测其相邻 ID 跨度在 `SIFT1M` 上退化至 `0.292N`（接近随机均匀分布的理论值 `0.333N`），反而破坏了 `SIFT` 数据集原本隐含的顺序相关性（`0.191N`）。
  2. **`mst_dfs` 为何能稳定领先 `rcm`**：改用重分支优先 DFS 后，既保留了 KBest 的核心优势（用几何距离最短的 MST 避开 HNSW 长程捷径边干扰、并以入口为根优先排列主干重分支），又强制将每棵子树的节点收紧在一段连续地址内。`SIFT1M` 上 `mst_dfs` 的 `jump >512B` 降至 `96.72%`、`jump >4096B` 降至 `94.78%`（均优于 `rcm` 的 `98.97%` 与 `98.29%`），从而把更多同一展开邻域的邻居落入相邻缓存行与同一 4KB 内存页，使 `16 MiB` L3 命中率提升近 **6 个百分点**（`18.90% → 24.80%`）、图邻接表 Miss 同步下降 `4.3%`（`2,230,299 → 2,134,851`）。

### 结论 3（对 Step 4 的直接指导与衔接条件）

1. **统一采用 `mst_dfs` 作为 Step 4 基准底图**：
   - `mst_dfs` 在静态无查询先验条件下达到了 `SIFT1M` `+10.55%~+14.4%` 的净加速，是更干净、更强的已重排基线；后续 Step 4 所有副本选择方法（`none`、`prefix`、`random`、`score_freq`、`M1`、`M2`、`M3`）统一直接加载 `sift1m_sq8_m32_efc200_mst_dfs.vsag`（及 `sift100k_..._mst_dfs.vsag`）开展对比，确保零重排变量混杂。
2. **重排后的残余离散访存仍非常可观，直接支撑 Step 4 的立论**：
   - 即使在最优重排 `mst_dfs` 之后，`SIFT1M` 仍有 **`94.78%`** 的邻居访问跳跃超过 `4096B`（一维线性排列无法同时满足高维近邻图全部邻接关系），`16 MiB` L3 中主编码仍有 **`75.20%`** 缺失（`3,600 万` 次 Miss）。这些“重排无法消除的残余跨区随机读取”，正是 Step 4 预算内邻居副本选择（M1–M3）要精准打击的目标。
3. **Step 4 硬件 `perf` 前置提醒**：
   - 本轮检查当前系统 `/proc/sys/kernel/perf_event_paranoid` 值为 `4`（未跑硬件计数采集）；在 Step 4 执行全组 `perf stat`（`run_diff_perf.py`）硬件归因前，需先执行 `sudo sysctl kernel.perf_event_paranoid=1`。
