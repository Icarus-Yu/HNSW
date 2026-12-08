# Step 2 完整总结：PRS 副本机制接入、真机归因与 LRU 缓存模拟验证

更新：2026-12-03（测试环境：本地原生 Ubuntu 24.04，AMD Ryzen 7 7735H，`16 MiB` 单共享 L3，64B 缓存行，单核绑定 `taskset -c 2`，`performance` 调频策略，`ef_search = 100`，`nq = 9,000` 独立测试集）。

> **一句话主线定位**：Step 2 在**尚未做图重排**的静态 `HGraph/SQ8`（VSAG v0.15.0，`M=32, ef_construction=200`）上，完成了“最小前缀 PRS 开关实现（Step 2.1）→ 真机控制变量与多维硬件归因（Step 2.2）→ 访存轨迹导出与组相联 LRU 回放（Step 2.3）”的完整机制验证闭环。

---

## 一、每一步分别做了什么？（代码与工程产出）

### Step 2.1：接入最小前缀 PRS 开关并验证算法等价性

- **做了什么**：
  - 在 VSAG v0.15.0 中参考历史 PRS 逻辑实现连续邻居副本表 `NeighborReplicaTable`（支持 `none`、`prefix`、`ids`、`freq_file` 模式，支持 `64B` 紧凑对齐与 `512B` 历史对齐）、`FlattenDataCell::QueryByReplica` 连续读取路径、`BasicSearcher` 命中/回退分流以及 `HGraph::ConfigureReplicas` 接口。
  - 所有改动统一保存为补丁：[0002-prs-prefix-replica.patch](../experiments/vsag/patches/0002-prs-prefix-replica.patch)。
  - 编写 [verify_step2_1.py](../experiments/vsag/verify_step2_1.py)，在 `SIFT-100K` 和 `SIFT1M` 上分别测试 $\delta \in \{0.0, 0.1, 0.2, 0.5, 1.0\}$（及 `a=512`）。
- **结论**：所有配置的 `Recall@10`（100K 为 `0.983978`，1M 为 `0.973556`）、`mean_dist_cmp`（100K 为 `1425.52`，1M 为 `1853.62`）、`mean_hops` 与 `top-10` 精确 ID **100% 完全一致**，确认后续任何速度/硬件变化纯属内存布局与缓存效应，不含算法或召回偏差。

### Step 2.2：真机控制变量归因与多维硬件 `perf` 验证

- **为什么要拆成多层实验？**
  早期整进程 `perf` 会把“加载索引 + 分配并填充几百 MB 副本区”的启动开销混进查询统计里；同时 `SIFT1M` 原始 SQ8 向量已达 `128 MiB`（远超本机 `16 MiB` L3），本身就无法全量驻留 L3，容易被 `MemoryBlockIO` 对齐优化的软件红利掩盖掉缓存抢占信号。因此 Step 2.2 设计了“SIFT1M 16 组控制变量消融 + SIFT-100K L3 边界 + 无探针差分硬件归因”   三层递进验证：
- **1. 代码探针与采样机制（[bench_hgraph.cpp](../experiments/vsag/bench_hgraph.cpp) & [run_step2_2.py](../experiments/vsag/run_step2_2.py)）**：
  - **分桶展开计时（`--bucket-timing`）**：在底层图搜索循环内，将节点展开过程拆成“命中副本路径”和“回退主编码路径”两个独立计时桶，分别统计单次节点展开耗时（`hit_ns_per_exp` / `fallback_ns_per_exp`）与单次距离计算耗时（`hit_ns_per_cmp` / `fallback_ns_per_cmp`）。如果开启副本后**连“回退主编码组”自己也变慢**，就能直接证明副本区挤占了 L3 并逐出了热点主编码。*（注意：高精度时钟探针本身有额外开销，因此纯吞吐对比以不开 `--bucket-timing` 的差分 `perf` 为准。）*
  - **严格隔离的访问热度统计（`--sample-freq-out`）**：先在独立的 `1,000` 条采样查询集（`sift_query_sample_1000.fvecs`）上统计每个节点在底层图被展开的次数 `score_freq`，导出为 `sample1k_ef100_freq.bin`；随后在建副本时按单位字节热度收益密度 `score_freq / slot_bytes` 从高到低贪心选点，而正式评测全部使用完全隔离的 `9,000` 条独立测试集（`sift_query_test_9000.fvecs`），杜绝数据泄露。
- **2. `SIFT1M` 16 组干净对照设计（`taskset -c 2` 绑定单核、单线程、`ef_search=100`）**：
  - **无副本基线（1 组）**：`none_d0.0`（`0 MiB` 副本）。
  - **剥离对齐膨胀（`64B` vs `512B`，7 组）**：固定按内部 ID 前缀选点（`prefix`），对比 `64B` 紧凑对齐（`d=0.1/0.2/0.5/1.0`）与历史 `512B` 对齐（`d=0.1/0.2/0.5`），检验“纯填充浪费”对空间和吞吐的影响。
  - **按热度选点穿过 L3 边界（5 组）**：`score_freq` 模式下将副本预算依次设为 `8 / 16 / 32 / 64 / 128 MiB`（`64B` 对齐），观察副本区从“小于 L3”一路跨过 `16 MiB` L3 边界时的性能拐点。
  - **同空间/同覆盖匹配对照（3 组）**：`freq_match_d0.1 / 0.2 / 0.5`，用于对比相同选点规模预算下按热度选点与盲选前缀的空间效率差异（实际 `SIFT1M` 采样集只有 `91,848` 个非零热度节点，故这三档均选满该 `91,848` 个节点、`275.5 MiB` 副本）。
- **3. `SIFT-100K` L3 边界实验与 `5 轮 - 1 轮` 无冲突差分 `perf`（[run_diff_perf.py](../experiments/vsag/run_diff_perf.py)）**：
  - **为什么补测 `SIFT-100K`**：`SIFT-100K` 原始 SQ8 向量仅 `12.8 MiB`，无副本时工作集恰好可以高命中驻留本机 `16 MiB` L3（LRU 命中率 `96.47%`），能最清晰地放大“加入副本后把主编码挤出 L3”的临界效应（测 `none_d0.0` 与 `prefix_d0.1/0.2/0.5/1.0`，均 `64B` 对齐）。
  - **`5 轮 - 1 轮` 3 次中位数差分法**：由于单次运行 `bench_hgraph` 必经“加载索引 + 初始化副本表 + 执行 $R$ 轮查询（每轮 `nq = 9,000`）”，脚本对每个配置分别在不开启 `--bucket-timing` 时运行 `repeats=5`（`warmup=0`）与 `repeats=1`（`warmup=0`），按 `(P_5 - P_1) / (4 × 9000)` 计算净值并取 3 次独立试验的中位数。这样**彻底抵消了建图、建副本与冷启动加载等固定开销**，同时用 `1000.0 / task-clock_per_q` 反算出无探针干扰的纯查询 `diff_qps_a`。
  - **两组无 PMU 复用冲突（No Multiplexing）硬件事件**：受限于 AMD Zen CPU 单核硬件 PMU 计数器数量，为避免内核时分复用导致的采样失真，将事件拆成两组分别测量：
    - `compute_branch_tlb` 组：`task-clock`、`cycles`、`instructions`、`branch-misses`、`l1_dtlb_misses`、`l2_dtlb_misses` —— 用来核算真实主频 `ghz_a`、流水线效率 `ipc`、并排除 CPU 降频、分支预测失误和页表走查（TLB Miss）等混杂因素；
    - `cache_mem` 组：`task-clock`、`cycles`、`cache-misses`、`l2_cache_misses_from_dc_misses`、`ls_dmnd_fills_from_sys.mem_io_local`、`ls_any_fills_from_sys.mem_io_local` —— 用来区分“到达 L3 的 D-Cache 缺失”、“卡死流水线的同步按需 DRAM 填充（`dram_dmnd`）”和“含硬件预取器的总 DRAM 填充（`dram_any`）”。

### Step 2.3：访存轨迹导出与组相联 LRU 模拟器回放

- **做了什么**：
  - 在 VSAG `BasicSearcher` 与 `HGraph` 内新增离线 `AccessTrace` 钩子与 `export_layout` 模式，并在 [bench_hgraph.cpp](../experiments/vsag/bench_hgraph.cpp) 增加 `--trace-out` 参数，导出实际运行时的 `MemoryBlockIO` 编码地址/度数布局（`*.layout.bin`）与去重后的精确访存序列（`*.trace.bin`）。
  - 编写独立的高速 C++ 组相联 LRU 模拟器 [lru_cache_sim.hpp](../experiments/vsag/lru_cache_sim.hpp)（含确定性 4KB PIPT 页哈希、区域标签、**有效污染追踪 `main_evicted_by_replica`** 以及供 Step 4 M3 复用的树状数组 `ReuseDistanceTracker`）与回放驱动 [replay_lru.cpp](../experiments/vsag/replay_lru.cpp)。
  - 对 `SIFT-100K`（`8/16 MiB` L3，含图邻接表与纯向量对照）和 `SIFT1M`（`16 MiB` L3，`64B`/`512B` 及 `freq_file` `8–128 MiB`）完成全量回放。

---

## 二、所有结果文件位置与字段说明

所有原生实验输出位于 `experiments/vsag/results/local_7735h/`（所有文件均为标准 CSV / JSON / 文本）：

### 1. Step 2.1 一致性验证目录

- 路径：[step2_1_consistency_sift100k_ef100](../experiments/vsag/results/local_7735h/step2_1_consistency_sift100k_ef100) 与 [step2_1_consistency_sift1m_ef100](../experiments/vsag/results/local_7735h/step2_1_consistency_sift1m_ef100)
- 子目录结构（`none_d0.0_a64`、`prefix_d0.1_a64` 等各一组）：
  - `bench.csv`：每行 1 轮评测指标（`recall_at_k`、`qps`、`mean_us`、`p95_us`、`mean_dist_cmp`、`mean_hops`、`mean_replica_hits`、`mean_replica_fallbacks`）。
  - `build_summary.json`：构建耗时与 `replica_stats`（选中节点数 `replica_num_selected`、总字节数 `replica_bytes`、对齐粒度 `replica_align_bytes`）。
  - `ids/*_ef100.ids`：二进制 `int64` 精排结果序列（用于字节级校验 100% 一致）。

### 2. Step 2.2 `SIFT1M` 16 组消融目录

- 路径：[step2_2_sift1m_clean_ef100/ablation_summary.csv](../experiments/vsag/results/local_7735h/step2_2_sift1m_clean_ef100/ablation_summary.csv)（及 16 个子目录各自的 `bench.csv`、`build_summary.json`、`perf.txt`）
- **核心列怎么看**：
  - `replica_bytes` / `num_selected`：额外副本占用的内存字节数与选中的节点数。
  - `median_qps` / `median_mean_us` / `median_p95_us`：5 轮重复的中位数吞吐、平均延迟和 95 分位尾延迟。
  - `mean_replica_hits` / `mean_replica_fallbacks`：平均每条查询在底层图展开节点时命中副本 vs 回退主编码的次数（二者之和固定为 101.2 次/query）。
  - `hit_ns_per_cmp` / `fallback_ns_per_cmp`：分桶探针测出的单次距离计算耗时（纳秒）。*注：开启 `--bucket-timing` 时因包含高精度时钟采样开销，只看各组间横向趋势，纯吞吐以不开探针的 `diff_perf` 时间为准。*
  - `perf_cycles` / `perf_dram_fills` 等最后 4 列：**整进程**计数（混入了加载索引与复制副本区），仅作过程留档，机制分析以差分计数为准。

### 3. Step 2.2 `SIFT-100K` L3 边界与多维差分归因目录

- 路径：[step2_2_sift100k_l3_boundary](../experiments/vsag/results/local_7735h/step2_2_sift100k_l3_boundary)
  - 各子目录 `bench.csv`、`summary.json`：5 轮评测吞吐与分桶展开耗时。
  - **[diff_perf_ef100.csv](../experiments/vsag/results/local_7735h/step2_2_sift100k_l3_boundary/diff_perf_ef100.csv)**（与原始明细 `diff_perf_ef100_raw.json`）：**最关键的纯查询真机硬件表**，由 `run_diff_perf.py` 采集。各列含义：
    - `diff_qps_a`：去掉 `--bucket-timing` 计时探针、用 CPU 纯运行时间反算的无探针纯查询 QPS。
    - `ghz_a` / `ghz_b`：`cycles / task-clock` 算出的真实运行主频（确认是否受降频波动干扰）。
    - `cyc_per_q` / `insn_per_q` / `ipc`：单查询净周期数、净指令数及每周期指令数（`IPC` 越低代表 CPU 流水线停顿越严重）。
    - `branch_misses_per_q`：单查询分支预测失误次数。
    - `l1_dtlb_misses_per_q` / `l2_dtlb_misses_per_q`：一级 / 二级数据 TLB 缺失（`l2_dtlb_misses` 代表真实页表走查）。
    - `l2_dc_misses_per_q`：D-Cache Miss 导致请求到达 L3 的次数。
    - `dram_dmnd_fills_per_q`（`ls_dmnd_fills_from_sys.mem_io_local`）：**卡死 CPU 的同步按需读取穿透 L3 落到本机内存 DRAM 的次数**。
    - `dram_any_fills_per_q`（`ls_any_fills_from_sys.mem_io_local`）：含硬件流预取在内的总本机 DRAM 填充次数。

### 4. Step 2.3 LRU 模拟器回放目录

- 路径：[step2_3_lru_replay](../experiments/vsag/results/local_7735h/step2_3_lru_replay)
  - [sift100k_with_graph_ef100.csv](../experiments/vsag/results/local_7735h/step2_3_lru_replay/sift100k_with_graph_ef100.csv)：`SIFT-100K`（`8/16 MiB` L3，图邻接表 + 偏移表 + 向量共享竞争）。
  - [sift100k_vec_only_ef100.csv](../experiments/vsag/results/local_7735h/step2_3_lru_replay/sift100k_vec_only_ef100.csv)：`SIFT-100K` 纯向量对照（验证不带图邻接表时的基础行为）。
  - [sift1m_with_graph_ef100.csv](../experiments/vsag/results/local_7735h/step2_3_lru_replay/sift1m_with_graph_ef100.csv)：`SIFT1M`（`16 MiB` L3，含图邻接表，对比 `64B`/`512B` 与 `freq_8–128MiB`）。
- **核心列怎么看**：
  - `main_accesses` / `main_hits` / `main_misses` / `main_hit_rate`：回退主编码路径触及 64B 缓存行的总次数、命中数、缺失数及 L3 命中率。
  - `main_compulsory_misses`：主编码首次冷启动加载的强制 Miss（与副本无关）。
  - **`main_evicted_by_replica`**：**最核心的机制指标**——主编码行先被 `REPLICA` 区域的行挤出 L3，且**之后再次被查询读取并产生 Miss** 的有效污染次数（剔除了死行被踢的无害情况）。
  - `main_evicted_by_other`：主编码被其他主编码行或图邻接表自身挤出的容量/冲突 Miss。
  - `replica_accesses` / `replica_misses`：连续副本路径触发的缓存行访问与缺失（真机上该部分大多可被预取器覆盖）。

---

## 三、如何读实验数据 & 核心实证结论汇总

### 结论 1（`SIFT-100K` 边界机制闭环）：盲目 PRS 的负收益确由“L3 容量抢占 → 同步 DRAM 填充暴涨”主导

当工作集接近或可驻留 `16 MiB` L3（`SIFT-100K` SQ8 主编码 `12.8 MiB`）时，真机无探针纯查询、真机硬件计数与纯粹 `16 MiB` LRU 模拟三条曲线**完美吻合为同一条 U 型规律**：

| 配置            | 副本区大小<br />`[真机统计]` | 真机纯查询 `diff_qps_a` `[真机 perf]`<br />（纯粹查询吞吐量，每秒能处理的查询） | `IPC` `[真机 perf]`<br />（每秒执行的指令） | `l2_dtlb/q` `[真机 perf]`<br />（**平均每条查询发生二级数据 TLB 缺失的次数，排除页表地址翻译变慢的干扰项**） | 到达 L3 前缺失 `l2_dc_misses/q` `[真机 perf]`<br />（**L2 缺失一路下降却伴随 dram_d/q 暴涨**） | 真机按需 `dram_d/q` `[真机 perf]`<br />（**平均每条查询触发“同步按需 DRAM 填充”的次数**） | 回退耗时 `fallback_ns_per_cmp` `[真机代码计时]`<br />（**分桶测得回退主编码路径的单次比较耗时，**） | LRU 主编码命中率<br />`[LRU 模拟]` | LRU 主编码 `main_miss`<br />`[LRU 模拟]` | 其中 `ev_by_rep（被副本挤出的部分）`<br />`[LRU 模拟]` |
| --------------- | -----------------------------: | ----------------------------------------------------------------------------------: | ----------------------------------------------: | ---------------------------------------------------------------------------------------------------------------------: | -------------------------------------------------------------------------------------------------------: | ----------------------------------------------------------------------------------------------------: | ------------------------------------------------------------------------------------------------------------: | -----------------------------------: | -------------------------------------------: | ---------------------------------------------------------: |
| `none_d0.0`   |                    `0.0 MiB` |                                                                    **7958.4** |                                       `1.397` |                                                                                                              `958.7` |                                                                                              `6,840.6` |                                                                                   **`353.8`** |                                                                                                  `58.50 ns` |                     **96.47%** |             **`1,307,156`** (1.00×) |                                                      `0` |
| `prefix_d0.1` |                   `27.2 MiB` |                                                            **7681.9** (-3.5%) |                                       `1.343` |                                                                                                            `1,005.9` |                                                                                      `6,812.7` (-0.4%) |                                                                          **`427.4`** (+20.8%) |                                                                                          `61.32 ns` (+4.8%) |                     **91.33%** |   **`2,859,507`** (**2.19×**) |                                                `743,166` |
| `prefix_d0.2` |                   `56.0 MiB` |                                                            **7568.9** (-4.9%) |                                       `1.312` |                                                                                                              `984.5` |                                                                                      `6,450.9` (-5.7%) |                                                                          **`441.7`** (+24.8%) |                                                                               **`68.11 ns`** (+16.4%) |                     **83.54%** |   **`4,520,270`** (**3.46×**) |                                              `1,859,478` |
| `prefix_d0.5` |                  `130.5 MiB` |                                                            **7548.3** (-5.2%) |                             **`1.295`** |                                                                                                    **`840.8`** |                                                                           **`5,752.9`** (-15.9%) |                                                                          **`451.1`** (+27.5%) |                                                                                         `64.53 ns` (+10.3%) |                     **69.91%** |   **`5,367,652`** (**4.11×**) |                                              `3,049,161` |
| `prefix_d1.0` |                  `248.3 MiB` |                                                            **8128.8** (+2.1%) |                                       `1.361` |                                                                                                              `439.5` |                                                                                     `3,774.4` (-44.8%) |                                                                           **`355.3`** (+0.4%) |                                                                                         `0.00 ns`（无回退） |                           `10.46%` |                **`24,176`** (0.02×) |                                                 `16,010` |

- **排除了混杂因素**：5 组主频恒定在 `4.574–4.584 GHz`（非降频）；`branch_misses/q` 仅增 `+1.3%`（贡献 `< 3%` 周期增幅）；`l2_dtlb_misses/q` 在最慢的 `d=0.5` 反而低于基线 `-12.3%`（排除了 TLB 主导）。
- **证明了因果链条**：虽然 `d=0.1~0.5` 执行的总指令数一路下降（`803k -> 785k`），且回退主编码的访问量减半，但由于 `27–131 MiB` 副本把原本 `96.47%` 驻留 L3 的主编码压低到 `69.91%`，触发多达 `305 万`次 `ev_by_rep` 有效逐出，使同步阻塞流水线的 `dram_dmnd_fills_per_q` 飙升 `+20.8% ~ +27.5%`，直接拉低`IPC` 与纯查询 QPS。直到 `d=1.0` 完全消灭回退路径，连续副本靠硬件预取掩盖延迟（`dram_all=3231` 但 `dram_d` 回落到 `355.3`），性能才反超。

实验结果的验证方法：

* **真机 `perf` 只能看到“结果（果）”**：它能测出 `IPC` 降了、`dram_dmnd` 涨了 27.5%、QPS 慢了 5.2%，但硬件计数器**分辨不出**这些内存缺失到底是“主编码被副本踢出去”，还是“副本自己 Miss”，还是“图邻接表之间互相挤兑”。

  * **LRU 模拟专门用来解释“过程（因）”**：它在完全相同的访存轨迹下，把不同区域的 L3 争抢过程透明化，直接量化出主编码命中率暴跌（`96.47% -> 69.91%`）以及高达 `305 万`次的 `main_evicted_by_replica` 有效逐出。

### 结论 2（`SIFT1M` 与笔记本环境对照）：未重排大数据上收益来自绕开 `MemoryBlockIO` 与顺序连续布局，且盲选空间效率极低

- 在未重排的 `SIFT1M` 上，SQ8 原始主编码已达 `128 MiB`（为 `16 MiB` L3 的 8 倍），无副本时 LRU 主编码命中率本就只有 **`18.90%`**，且本地 VSAG 的 `MemoryBlockIO` 未按 64B 对齐（LRU 回放实测平均每条 128B 主编码向量跨 **3 条** 64B 缓存行，而副本仅占 **2 条**，且绕开块指针查表后单次比较从 `63.4 ns` 降至 `36.1–37.7 ns`）。
- 因此在本地笔记本未重排 `SIFT1M` 上，`prefix` 的软件/对齐红利盖住了局部缓存驱逐（`d=0.1~1.0` QPS 从 `4439.4` 升至 `4835.8 ~ 5691.1`），但**局部抢占信号与盲选低效依然存在**：
  1. `prefix_d0.1~0.5` 仍把主编码 LRU 命中率从 `18.90%` 压低到 `12.34%`（产生 `282万~727万` 次 `ev_by_rep`），当副本膨胀溢出 L3 时，命中组单次计算也从 `freq_8MiB` 的 `33.64 ns` 爬升至 `37.18–37.71 ns`（慢 10–12%）；
  2. 全库 100 万节点在 1,000 条采样查询中只有 `91,848` 个（`9.2%`）被展开过：`prefix_d0.1` 花 `298.9 MiB` 才拿到 `4835.8 QPS`，而只挑热点的 `freq_8MiB` 仅用 **`8.0 MiB`（1/37 空间）** 就达到 `4822.6 QPS`；
  3. `512B` 对齐比 `64B` 紧凑对齐多占 ~`5.7%` 空间，吞吐反而低 `1.7%–3.1%`（后续统一采用 `64B` 对齐）。
  4. l2 命中提升和l3miss 之间的关系有什么用

### 结论 3（对 Step 3 与 Step 4 的直接指导）

1. **为什么后面一定要先做 Step 3（图重排）**：图重排将主存储热点向量聚拢后，热点工作集将从 `SIFT1M` 式的“全局离散溢出”收紧为类似 `SIFT-100K` 的“局部高度驻留 L3”；若在重排图上继续盲目建大副本，便会重演 `SIFT-100K` 的 L3 抢占与回退恶化。
2. **为什么 M3 必须结合 `ReuseDistance` + `Evicted-by-Replica`**：模拟器明确不能把可预取的 `replica_misses` 与卡死流水线的随机 `main_misses` 等价看待；Step 4 M3 应重点避免为了覆盖微弱冷节点而扩大副本区去逐出原本高复用的主编码缓存行。
