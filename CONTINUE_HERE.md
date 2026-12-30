# 继续工作：HGraph 图重排与邻居副本选择

更新：2026-12-30，Asia/Shanghai（基于 v1.1 初稿审阅意见新增 Ubuntu 补实验与修订清单）。

---

## 🔥 2026-12-30 审阅意见响应：接下来要做的事（切换 Ubuntu 端优先执行）

> 目标：针对 v1.1 初稿审阅意见（`图向量索引毕设_审阅意见.md`），优先用最小成本补齐**决定答辩说服力**的控制变量实验与原始日志核对，再回 Windows 改文稿、重画图、出 v1.2。

### A. Ubuntu 端必做实验 / 核查（按优先级）

1. **[P0 / 强烈推荐] 补同一棵 MST 上的“普通先序 DFS”消融（拆解 `mst_dfs` 贡献）**
   - 目的：回应“式（3.2）的子树连续性对普通 DFS 也成立，提速到底靠‘换成 DFS’还是靠‘先走最大子树’？”。
   - 做法：在 [graph_reorder.h](experiments/vendor/vsag/src/algorithm/hgraph/graph_reorder.h) 中（先确认路径），固定**同一棵 MST、同一个树根、同一批查询和 `ef_search = 100`**，新增：
     - `mst_dfs_orig`（或 `mst_dfs_plain`）：按原始子节点顺序做先序 DFS；
     - 可选 `mst_dfs_min`：按最小子树优先做先序 DFS（进一步检验孩子顺序敏感性）。
   - 指标：先跑 **SIFT1M**（有余力再跑 SIFT-100K / SIFT1M-Zipf / HD960-Zipf），校验 `top-10` / `dist_cmp` 完全一致，采集无插桩差分 `diff_qps_a`、`cyc/q`、`l2_dtlb/q`、`dram_dmnd/q`、`mean_id_gap`、`jump >512B / >4096B`、`16 MiB LRU 命中率`，以及子节点排序耗时占比。
   - 结果判定：无论 `mst_dfs` 明显胜出还是与普通 DFS 接近，论文都稳赚——前者实锤两个改动都有效，后者把核心贡献更精准地收束为“发现全局堆交错退化并提出无损 DFS 重排”。

2. **[P0] 核对 v1.1 现有图表硬冲突与原始日志**
   - **图 5.2(a) vs 表 5.3**：[generate_figures.py](thesis/scripts/generate_figures.py) 第 482 行硬编码了 `dram_any/q = -18.5%`，但表 5.3 为 `4,100.2 → 3,061.1`（复算 **−25.34%**）。在 Ubuntu 原始 CSV/日志中核实批次与真值，统一源数据后重画。
   - **图 3.2 vs 正文/表 3.2**：图 3.2 在 `ef=100` 标 `+10.5%`，正文区间写 `10.6%～14.4%`，表 3.2 同档为 `+15.33%`。核实批次来源并在图注写明。
   - **算法 3.1 核对源码**：检查 `graph_reorder.h` 步骤 3 实际是**队列 BFS** 还是**栈 DFS**，论文中对齐实现。
   - **LRU 模拟器地址映射核对**：检查 `lru_cache_sim.hpp` 是否直接用虚拟地址计算组号（若无物理页映射表，论文改为“基于虚拟地址的组相联 LRU 近似模拟”）。
   - **预取与空间数据核对**：确认 `SIFT-100K`/`SIFT1M`/`HD960` 的实际分配容量（纯编码为 `12.21 / 122.07 / 91.55 MiB`，即 `12.8 / 128 / 96 MB`）；保存 `high-dim` 数据生成脚本的随机种子、簇生成参数与 Zipf 构造脚本，方便答辩溯源。

3. **[P1 / 很值] 小差异（1%～2%）的配对重复试验与 R1 实测对称**
   - 目的：回应“表 5.2 中 `+2.48%` 均值及 `−1.97%` / `−1.73%` / `−0.96%` 是否超过测量波动？”。
   - 做法：对 **SIFT-100K（基线 vs `cb=1` 回退路径）**、**HD960-Uniform**、**HD960-Zipf**，交替运行配对差分试验（建议至少 5 轮交替），记录每次差值、中位数与离散范围（min/max 或 IQR）；把 SIFT-100K 上 R1 也单独实测（不要直接复用基线数字）。
   - 同时整理出已有 3 次独立试验的原始明细与表 5.2 **代表预算点的选择依据**（最好附已有预算档位的完整曲线数据）。

4. **[P2 / 可选加分] 时间戳只读驻留判定误差抽样验证**
   - 在 `SIFT1M-Zipf` / `HD960-Zipf` 上随机抽取 20～50 个候选节点，对比 `select_m3` 的“只读时间戳估算值”与“真正加入 `S` 后完整重回放的真实值”，报告相对误差/排序一致性。

5. **[P2 / 可选加分] 真实偏斜热点测试补强（如时间允许）**
   - 现状：`SIFT1M-Zipf` 是**真实 SIFT1M 底库 + 人工 Zipf 选锚点查询**（底库本身是真实的）；`HD960-Zipf` / `HD960-Uniform` 是 **200 簇合成高斯混合**（为控制变量 + 避开 GIST1M 全量 PRS `~20 GiB` OOM）。
   - 建议：不需要推翻重做 GIST1M 全量 PRS；若还有余力，可补一小规模 **真实高维数据集（如 `GIST1M` 取 100K 子集，或 `Deep1M` / `GloVe`）** 的 `MST-DFS` + `M3-NG vs score_freq`（**不跑 full_prs**，只跑 64 MiB 预算内对比），用来说明现象在真实高维分布上同样成立，并非高斯簇人工产物。

### B. 不建议重做（避坑）

- **不重跑“总预算含 `node_offsets[N]` ≤ 32 MiB”全套选点实验**：改论文口径即可——明确区分“副本区预算”与“含偏移表总额外内存”（100 万节点偏移表 `8,000,000 B ≈ 7.63 MiB`），在表 5.2 另列或注明总额外内存。
- **不去租 Xeon 服务器复现 GIST1M**：把第 41 页跨平台对比降调为“外部参照”，注明无法仅凭两组结果分离指令集、缓存容量与数据分布。
- **不新增 LFB 硬件探针实验**：文稿中把“锁定根因”“排他性证据”“定律”改成“可能解释”“在本实验中观察到”。

### C. 回 Windows 端改文稿清单（v1.1 → v1.2）

- [ ] **摘要（中/英）**：替换为审阅意见推荐的稳健结果段；`19.79%` 留到消融章节讲；同步更新 PRS 全称。
- [ ] **PRS 全称与定义（p.7–8）**：`Prefix Replica Storage` → `Partial Redundant Storage`；说明本文为复现的前缀式 PRS 基线。
- [ ] **MB vs MiB 统一（p.33–34）**：`12.21 / 122.07 / 91.55 MiB`（或说明分配容量依据），同步更新表 5.1 的 L3 倍数。
- [ ] **术语严谨化**：`94.78%` 更名为“大间隙相邻对占比（> 4096 B）”；修正“64 B 对齐保证 4096 B 落在一页内”；“零额外空间”限定为“不增加重排后常驻索引空间”；`305 万次逐出`标明为模拟计数。
- [ ] **表 5.2 与结论范围（p.35–37）**：删“修正 +2.88%”，保留实测 `+2.48%`；“最差工况下界”改为“表列五组配置的最小观测值”；统一 `MST-DFS` 列均值行参照；补上代表预算选择依据及偏移表字节数列。
- [ ] **第 40 页预取表述**：拆开写无副本 `+14.00%`、部分副本 `+2.14%`。
- [ ] **图 5.2(a) & 图 3.2 重绘**：更新 [generate_figures.py](thesis/scripts/generate_figures.py) 后重新导出图片。
- [ ] **绝对化措辞降调 & 定稿缺项**：全文排查“不可替代性”“排他性证据”“锁定根因”“定律”“无负收益场景”；补齐封面占位符与致谢。
- [ ] **导出 v1.2**：运行 [build_whu_docx.py](thesis/scripts/build_whu_docx.py) 并检查表 5.2 拆分及 p.28/p.32 留白。

---

## 当前决定与工程起点

1. **论文主线已定题**：以 [HGraph重排与副本选择_定题研究方案.md](notes/HGraph重排与副本选择_定题研究方案.md) 为准，研究静态 HGraph 上的**「主存储重排 + 预算约束邻居副本选择（M1–M3 递进）」**，可选叠加执行层读取顺序调整（C）。归档文件与学校文档保留在 `main` 分支，本分支（`research`）仅维护核心论文、关键讨论与实验代码。
2. **唯一工程起点**：[experiments/vendor/vsag](experiments/vendor/vsag)（**VSAG v0.15.0**，`HGraph/SQ8` 路径），实验脚本入口为 [experiments/vsag/](experiments/vsag/)。
   - 当前本地 VSAG v0.15.0 已通过 [0001-expose-search-stats.patch](experiments/vsag/patches/0001-expose-search-stats.patch) 导出 `dist_cmp` 与 `hops`；**不包含 PRS 代码**，[tmp/vsag-prs-history](tmp/vsag-prs-history/src/algorithm/hnswlib/hnswalg.h#L373-L465) 仅作旧版逻辑参考，不作为可编译起点。

## 阅读顺序

1. [定题研究方案](notes/HGraph重排与副本选择_定题研究方案.md)（核心算法、M1–M3 设计、实验对照组与里程碑）。
2. [论文与源码对照](notes/VSAG论文问题_源码对照与实验复现.md)（VSAG 源码定位、2022 图重排与 KBest 算法对照）。
3. [热度与布局相关工作核查](notes/重排后副本选择_热度与布局相关工作核查_2026-11-23.md)（相关工作边界）。
4. [实验目录说明](experiments/README.md) 与 [VSAG 入口](experiments/vsag/README.md)。

---

## 当前完成进度

- [X] **文献调研与相关工作核查**：完成 2022 Graph Reordering、VSAG（PVLDB'25）、KBest、SymphonyQG、AiSAQ 等对比与定位。
- [X] **定题方案落地**：确定 M1（静态布局）/ M2（轨迹启发式）/ M3（事件级轨迹回放缓存风险—收益模型）递进框架。
- [X] **基础环境与项目清理**：VSAG v0.15.0 在原生 Ubuntu 24.04 编译通过并跑通原版 `101_index_hnsw`、`103_index_hgraph` 功能示例；完成 `hnswlib` 冒烟实验归档与缓存清理。
- [X] **Step 0：环境摸底与数据集准备**：确认 Ryzen 7 7735H（单共享 `16 MiB` L3、AVX2/FMA）与 AMD `perf` 事件（`cycles`、`instructions`、`cache-misses`、`ls_dmnd_fills_from_sys.mem_io_local`）；已下载校验 `SIFT1M` 并切分 `100K` 子集、采样集（1,000 条）与独立测试集（9,000 条）。
- [X] **Step 1：HGraph/SQ8 批量评测基线**：完成 [bench_hgraph.cpp](experiments/vsag/bench_hgraph.cpp) 与 [run_bench.py](experiments/vsag/run_bench.py)，跑通 `20K` 冒烟、`SIFT-100K` 及 `SIFT1M`（`max_degree=32, ef_construction=200`）原版基线曲线并缓存静态索引。
- [X] **Step 2（前置核心验证）：PRS 负收益与“副本抢占”归因实证**（完整总结见 [Step 2 总结](reports/Step2_PRS机理验证完整总结.md)）
  - [X] Step 2.1：接入最小前缀 PRS 开关（`64B`/`512B`），在 `SIFT-100K` 与 `SIFT1M` 上验证 `top-10` 与 `dist_cmp` 100% 一致；
  - [X] Step 2.2：完成 `SIFT1M`（16 组：`64B` vs `512B`、分桶耗时、`score_freq`、差分 `perf`）与 `SIFT-100K`（分桶 + 多维无复用差分 `perf` 归因 `diff_perf_ef100.csv`）真机归因；
  - [X] Step 2.3：完成 VSAG 访存事件流/布局导出（`bench_hgraph --trace-out`）与独立 `16-way` LRU 模拟器回放（[lru_cache_sim.hpp](experiments/vsag/lru_cache_sim.hpp)、[replay_lru.cpp](experiments/vsag/replay_lru.cpp)）。
- [X] **Step 3：主存储图重排底座 + 一致性校验**（完整总结见 [Step 3 总结](reports/Step3_图重排底座与算法实证总结.md)，补丁 [0003-step3-graph-reorder.patch](experiments/vsag/patches/0003-step3-graph-reorder.patch)）：实现 `HGraph::ReorderGraph` 全结构重映射与 `mst`（KBest 算法 2）/ `mst_dfs`（子树重分支优先 DFS）/ `rcm` 三种静态重排，校验 `SIFT-100K` 与 `SIFT1M` 重排及序列化重加载后 `top-10` 与 `dist_cmp` 100% 一致；5 轮评测与 `16 MiB` LRU 回放确认 **`mst_dfs`** 最优（`SIFT1M` QPS `+10.55%`、L3 命中率 `18.90% → 24.80%`），并已缓存 `_mst_dfs.vsag` / `_rcm.vsag` / `_mst.vsag` 静态重排索引。
- [X] **Step 4：M1 → M2 → M3 副本选择实现与全组硬件验证**（合并完整总结见 [Step 4 完整总结](reports/Step4_副本选择与扩展实证完整总结.md)，全项目综合分析见 [实验总览与深度微架构分析总结](reports/实验总览与深度微架构分析总结.md)）
  - [X] Step 4.1–4.2（M1 & M2 阶段，补丁 [0004-step4-m1-m2-selection.patch](experiments/vsag/patches/0004-step4-m1-m2-selection.patch)）：在 `mst_dfs` 底图上完成 `none`/`prefix`/`random`/`random_matched`/`M1`/`M1_low`/`score_freq`/`M2` 全部对照、预算扫描、`16 MiB` LRU 回放与 `ef_search` 曲线；
  - [X] Step 4.3（M3、真机差分 `perf` 与 2×2 因子扩展验证，补丁 [0005-step4-m3-selection.patch](experiments/vsag/patches/0005-step4-m3-selection.patch)）：实现多级缓存 M3 风险—收益模型（[select_m3.cpp](experiments/vsag/select_m3.cpp)），通过 15 模式 100% 一致性校验，开启 `perf_event_paranoid=1` 完成 `SIFT-100K`/`SIFT1M` 与 `{128D, 960D} × {Uniform, Zipfian}` 2×2 扩展负载（含 `HD960` `mst_dfs` `+20.05%` 重排验证与 `1.73 GiB` 全量 PRS 对照）的无复用差分 `perf` 归因，实证闭环回答 Q1–Q6。
- [X] **Step 4.4（已完成）：M3 模型修正与“部分邻居副本 + 960D 预取深度”验证**（详见 [Step 4 完整总结 §四–§五](reports/Step4_副本选择与扩展实证完整总结.md)，补丁 [0006-step4-4-partial-replica.patch](experiments/vsag/patches/0006-step4-4-partial-replica.patch)）：
  1. **M3 净充数工作集替换修正**：`net_fill = max(0, rep_cold - main_miss)` 使 `SIFT1M-Zipf` `m3_net_32m` 达到 `6,551.1 QPS (+14.48%)` / `diff_qps = 6,851.6 (+19.79%)`（`IPC 1.588`，`l2_dtlb -48.2%`），同时保留 `SIFT-100K` 与 `HD960-Zipf` 防污染止损；
  2. **部分邻居副本（`32-bit edge_masks`）+ 960D `prefetch_depth_code` 检查**：实证单次展开拆分为 `QueryByReplica + Query` 会破坏 `Batch4` SIMD 吞吐（`partial_m3_16m` `+5.14%` 低于整组 `m3_net_16m` `+13.37%`），且 `prefetch_depth=15` 挤占 CPU LFB 无法挽救 960D L3/TLB 悬崖。
- [X] **Step 4.5（已完成）：全 5 套负载同批次对齐差分 `perf` + M2 与简单规则 R1/R2 消融**（详见 [Step 4 完整总结 §七](reports/Step4_副本选择与扩展实证完整总结.md#七step-45-同批次对齐收口实证含-m2-与简单规则-r1r2-消融)，结果目录 [step4_5_aligned](experiments/vsag/results/local_7735h/step4_5_aligned)）：
  1. 在 [run_step4_5_aligned.py](experiments/vsag/run_step4_5_aligned.py) 与 [make_rule_freq.py](experiments/vsag/make_rule_freq.py) 中统一评测 `SIFT-100K`、`SIFT1M`、`SIFT1M-Zipf`、`HD960-Uniform`、`HD960-Zipf`，消除跨批基线漂移；
  2. 证实简单规则 **R1**（静态容量规则）与 **R2**（冷尾过滤热度规则）在 `HD960-Zipf` 上均崩盘（`-10.6%~-17.7%` 与 `-13.0%~-14.4%`），只有带 LRU 缓存竞争模型的 `m3_net_guarded` 守住 `-0.96%~-3.13%`；
  3. 验证 `SIFT-100K` 全局元数据税熔断（`cb=1`, `0.00 MiB`）生效；冷尾过滤同时让 `SIFT1M` 均匀负载 `m3_net_guarded_64m`（仅用 `26.05 MiB`）转正 `+5.86%`（`cyc/q` 快 `+4.66%`）。
- [ ] **Step 5：论文图表整理（可选多 `ef` Recall–QPS 曲线）与正文撰写（执行层读序重排 C 降级为可选消融）**

---

## 论文写作要求与 Windows 端续写指南（Step 5 核心规范）

> 后续切换到 Windows 端撰写毕业论文时，请统一以 `main` 分支为工作基线（同时包含学校模板 `templates/`、`notices/`、`thesis_documents/` 与最新实验报告 `reports/`）。

### 1. 论文定位与核心主线（切忌跑偏）
- **总定位**：面向静态内存图索引（VSAG `HGraph/SQ8`）的**「主存储图重排（`mst_dfs`）+ 预算约束多级缓存风险—收益邻居副本选择（M1–M3）」**协同优化与微架构实证研究。
- **两级架构叙事**：
  1. **底层（`mst_dfs` 图重排）**：诊断并修复 KBest 全局堆跨分支交错退化缺陷，**零额外内存开销**全场景稳定提速 `+10.55% ~ +22.65%`；
  2. **上层（M3 / `m3_net_guarded` 副本选择）**：针对重排后残留的 ~95% 跨区跳跃，用两遍稳态 LRU 轨迹回放与集合条件风险—收益模型自适应决策——在低维偏斜热核（`SIFT1M-Zipf`）叠加打出 `+11.2% ~ +19.8%` 额外提速（累计 `+36.4%`），在 L3/TLB 悬崖（`SIFT-100K` / `HD960-Zipf`）自动止损/空集熔断，避免盲选与纯热度的 `-9% ~ -19.5%` 性能塌方。

### 2. 模板规范与章节页数规划（武汉大学本科毕设，目标 45–55 页）
- **格式基准**：严格遵循 `main` 分支 `templates/武汉大学本科生毕业论文（设计）书写印制规范（2024315）.pdf` 与参考模板排版（含封面、声明、中英文摘要、目录、正文、参考文献、致谢）。
- **建议 6 章结构与素材映射**：
  1. **第 1 章 绪论（4–5 页）**：研究背景、相关工作综述（引用 [热度与布局相关工作核查](notes/重排后副本选择_热度与布局相关工作核查_2026-11-23.md) 与 [论文与源码对照](notes/VSAG论文问题_源码对照与实验复现.md)）、研究问题与四点贡献；
  2. **第 2 章 相关技术基础与 PRS 负收益机理实证（7–8 页）**：HGraph/SQ8 与 CPU 缓存/TLB/SIMD 基础 + [Step 2 总结](reports/Step2_PRS机理验证完整总结.md)（`SIFT-100K` L3 边界 U 型逐出闭环、`64B` vs `512B` 对齐、盲选 1/37 空间效率）；
  3. **第 3 章 静态 HGraph 主存储图重排优化（7–8 页）**：KBest 原版 `mst` 退化分析、本文 `mst_dfs` 伪代码与 6 处全结构零损重映射 + [Step 3 总结](reports/Step3_图重排底座与算法实证总结.md)；
  4. **第 4 章 预算约束下的多级缓存风险—收益副本选择（M1–M3）（9–10 页）**：M1 → M2 → M3 / `m3_net_guarded` 演进、四区两遍稳态 LRU、零侵入反事实判据、净收益公式与全部参数获取依据（直接对照 [M3算法实现与参数详解](reports/M3算法实现与参数详解.md)）；
  5. **第 5 章 全维度实验评估与深度微架构分析（11–13 页）**：同批次对齐主表（[Step 4 完整总结](reports/Step4_副本选择与扩展实证完整总结.md) & [实验总览与深度微架构分析总结](reports/实验总览与深度微架构分析总结.md)）、2×2 双胞胎反差归因（128D vs 960D）、三项关键消融（`R1/R2`、`partial_m3` 破坏 `Batch4` SIMD、`prefetch_depth=15` 挤爆 LFB）、参数敏感性与原论文 Xeon 跨平台机理对比；
  6. **第 6 章 总结与展望（2–3 页）**：全文总结 + 坦诚局限性（显式 L2 DTLB 建模、机器级权重自动校准、动态插入图定期重排与漂移重采样）。

### 3. 数据口径与学术严谨性铁律（写作必查）
1. **三类性能口径绝不混用**：最终吞吐与周期对比一律以**无探针差分 `diff_perf`**（`diff_qps_a`、`cyc/q`、`IPC`、`l2_dtlb/q`、`dram_dmnd/q`、`dram_any/q`）为准；带 `--bucket-timing` 探针的分桶 QPS 仅用于拆解 `hit_ns_per_cmp` / `fallback_ns_per_cmp`；Step 2.2 中 `freq_8MiB` 仅强调相对 `prefix_d0.1` 的 1/37 空间效率，不夸大为绝对 `+8.6%` 提速。
2. **禁止跨平台误写**：`VSAG 原论文（Xeon 8163 + AVX-512 + GIST1M）` 仅作为机理对照，严禁将本机 `7735H + HD960-100K` 的数值混标为 Xeon/`GIST1M` 实测结果。
3. **均匀长尾与受控合成负载透明声明**：
   - 如实说明均匀 `SIFT1M` 受限于阿姆达尔覆盖率天花板，副本真实净增益微弱（`~1%–2%` 量级，Step 4.5 `+5.86%` 含主频/物理页噪声），M3 价值在于去冷尾防负收益；
   - 如实说明 `HD960-100K`（200 簇合成）是为了在 `14 GiB` 本机内存内完整跑通 `1.73 GiB` 全量 PRS（$\delta=1.0$，而 `GIST1M` 需 `~20 GiB` 会 OOM）并严格控制维度/偏斜变量。
4. **必配核心图表清单（建议 Python `matplotlib` 导出 300 DPI / 矢量图）**：
   - 系统总体架构图（`mst_dfs` 重排 + M3 离线选择 + 在线分流）；
   - `mst` 全局堆跨分支交错 vs `mst_dfs` 连续子树区间示意图；
   - Step 2 `SIFT-100K` U 型曲线（`diff_qps` / `dram_dmnd` / `ev_by_rep` 联动）；
   - Step 3 `SIFT1M` 多 `ef_search` Recall–QPS 曲线（`orig` / `mst` / `rcm` / `mst_dfs`）；
   - Step 4.5 全 5 套负载同批次对齐柱状图（`orig` / `mst_dfs` / `score_freq` / `M2` / `R1` / `R2` / `m3_net_guarded`）；
   - 2×2 双胞胎反差微架构分解图（`SIFT1M-Zipf` vs `HD960-Zipf` 的 `L3 命中率 / l2_dtlb / dram_any` 对比）；
   - Step 4.4 消融对比图（`partial_m3` vs 整组 `m3_net`、`prefetch_depth=1/4/8/15`）。

---

## 接下来要做的事（详细执行路线）

### Step 0：环境摸底与数据集准备（原生 Ubuntu）

1. **硬件与权限检查**：
   - 运行 `lscpu` 确认本机（Ryzen 7 7735H）或目标服务器的 L3 缓存容量与拓扑（单共享 L3 或 CCX/NUMA 切片）；若后续上多路服务器，确认 `numactl` 绑核方案。
   - 检查 `perf stat` 硬件事件采样权限（`LLC-load-misses`、`LLC-loads`、`instructions`、`cycles`）。
2. **数据与真值准备**：
   - 保留 `20K` 合成数据仅用于快速功能冒烟（~12.4 MiB，可驻留 16 MiB L3，不作性能结论）。
   - 准备 `SIFT1M`（128 维，及 `100K` 子集用于快速迭代），严格划分**采样查询集（500–2,000 条）**与**独立测试查询集**，并预计算精确 top-10 真值。

### Step 1：搭建静态 HGraph/SQ8 批量评测基线

1. 基于 [103_index_hgraph.cpp](experiments/vendor/vsag/examples/cpp/103_index_hgraph.cpp) 编写独立 C++ 评测入口（关闭 ELP 自动调参、高精度重排等混杂开关，固定 `Build` 后的静态图）。
2. 支持批量查询与 `ef_search` 扫描，输出标准 CSV：**Recall@10、QPS、平均/P95 延迟、距离计算次数（`dist_cmp`）**。
3. 先用 `20K` 跑通流程，再在 `SIFT1M`（及 `100K`）上跑出原版 HGraph/SQ8 基线曲线。

### Step 2：前置验证——实证 VSAG PRS 负收益确由“副本抢占”导致

> 本步安排在图重排之前，先在未重排的 HGraph 上直接复现并拆解 PRS 的负收益机理。

1. **接入最小前缀 PRS 开关**：参考 [hnswalg.h](tmp/vsag-prs-history/src/algorithm/hnswlib/hnswalg.h#L373-L465)，在 HGraph 的 [basic_searcher.cpp](experiments/vendor/vsag/src/impl/basic_searcher.cpp) 与 [flatten_datacell.h](experiments/vendor/vsag/src/data_cell/flatten_datacell.h) 上实现按内部 ID 前缀（`id < floor(N * δ)`）打包连续邻居副本及回退主编码路径，校验 `top-10` 与 `dist_cmp` 与无副本 100% 一致。
2. **真机控制变量归因**（在 SIFT1M 上测 `δ = 0, 0.1, 0.2, 0.5, 1.0`）：
   - **剥离对齐膨胀**：对比 `512B 对齐`（历史实现方式）与 `64B 紧凑对齐` 两种副本打包，排除“纯填充浪费”干扰；
   - **分桶展开计时**：在搜索循环内分别统计`命中副本节点的展开耗时`与`回退主编码节点的展开耗时`——若开启 PRS 后**回退组也明显变慢**，则直接坐实副本区挤占 L3 逐出热点主编码；
   - **硬件事件验证**：用 `perf stat` 采集 `LLC-load-misses`，核对缓存未命中是否随 $\delta$ 增大而恶化；
   - **剥离盲选冷节点**：补充按 `score_freq` 选点对照，观察高热度下工作集越过 L3 边界时是否仍出现抢占拐点。
3. **模拟 LRU 机制回放（与 M3 复用同一套引擎）**：
   - 从上述查询导出访存事件流 `(节点A, 邻居u, cache_line, t)`，编写 C++ 简化组相联 LRU 模拟器（容量对齐本机 `16 MiB` L3，64B 行）；
   - 回放对比 `δ = 0` 与 `δ > 0` 时主编码区的 L3 命中率下降幅度与重用距离拉长情况，形成**“真机硬件实测（果）+ LRU 模拟回放（因）”**的完整闭环。

### Step 3：补全“图重排”底座

1. 在 `HGraph::Build()` 之后实现主存储图重排（第一版优先 **KBest MST-based** 或 **RCM**），同步重映射：
   - `FlattenDataCell` 主编码存储（注意 `BlockManager` 分块地址映射）；
   - `GraphDataCell` 底层邻接表位置与邻居 ID（保持表内邻居顺序不变）；
   - `SparseGraphDataCell` 上层表、`entry_point_` 与 `label_table_`。
2. 校验重排前后同一批查询的 `top-10` 外部标签与 `dist_cmp` 100% 一致。

### Step 4：M1 → M2 → M3 副本选择实现与全组对比

1. 统一核算每个节点的副本空间开销 $\text{cost}(A)$（含编码、邻居 ID/偏移、对齐补齐），严格控制比例上限 $\rho$ 与字节预算 $B$。
2. 在同一已重排图上依次跑通并对比：
   - **基线组**：`无副本`、`按编号前缀`、`随机（含度数/组成本匹配随机）`、`纯访问频率（score_freq）`；
   - **M1**：静态纯布局跳跃评分（测试阈值 $T \in \{0, 512, 4096\}$）；
   - **M2**：采样查询轨迹 + 布局结合评分（严格隔离采样集与测试集）；
   - **M3（主方法）**：直接复用 Step 2 的组相联 LRU 回放器，完成“重用距离冷读取标记 → 单节点粗选 Top-$K$ → 逐批注入 $S$ 迭代精选”。
3. 在独立测试集上输出 Recall@10–QPS、P95 延迟，并用 `perf stat` 验证 M3 选集在 `LLC-load-misses` 上的改善方向与模型预测一致。

### Step 5：论文收尾

1. 整理全套消融图表（重排 vs 部分邻居副本 vs M3 止损与硬件归因数据），撰写论文。

---

## 实现与证据边界

- **版本口径**：VSAG 基线为 v0.15.0（提交 `295acf3c5e1b202bd414ef42f11b9d741aefdd6a`）；`hnswlib` 归档实验为 v0.8.0（提交 `3f3429661187e4c24a490a0f148fc6bc89042b3d`），仅作历史记录，不归为本方案结果。
- **硬件口径**：本地开发机为 Ryzen 7 7735H（AVX2/FMA，无 AVX-512，L3 16 MiB）；优先原生 Ubuntu 计时，不承诺复现论文在 Xeon + AVX-512 上的绝对 QPS，所有结论以同平台 Recall–QPS 与硬件事件对比为准。
- **模拟边界**：M3 与 Step 2 中的组相联 LRU 模拟器仅作缓存竞争机理验证与候选相对排序代理，不声称精确预测 CPU 绝对 LLC miss 数或纳秒延迟。
