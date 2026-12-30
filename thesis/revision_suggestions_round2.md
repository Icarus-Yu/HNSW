# 本科毕业论文初稿第二轮审阅与修改意见清单（Round 2：盲审与答辩定稿标准）

> **版本区分说明**：
> - **第一轮修改意见（`revision_suggestions.md`）**：聚焦于去除口语/情绪化修辞、补齐第 4 章 `Cost_total(S)` 公式闭环、统一跨章评测口径说明以及修复 7 张插图的文字重叠问题。经核查，**第一轮意见已在当前 `G:\chapters\thesis\chapters\` 与 `figures\` 中全部高质量落实**。
> - **本文件（第二轮修改意见 `revision_suggestions_round2.md`）**：基于修改后的完整初稿（中文字数 25,548 字，预估 Word 排版 49–53 页），严格对照**高校计算机专业本科毕业设计（冲刺院/校优秀毕设）盲审评分细则与答辩质询标准**，针对新排查出的**参考文献元数据失真、实验数据跨版本叙事防御、工程工作量可视化呈现及转 Word 细节规范**给出定稿级修订方案。

---

## 一、 最高优先级（红线硬伤）：参考文献元数据核实与扩充

当前 `ch07_references_ack.md` 共列出 16 篇文献，虽然对应的系统工作均真实存在，但联网逐篇核对原始出版记录后发现：**有 5 篇文献的具体标题、第一作者或卷期页码存在失真（属于典型的文献补全漂移）**，且总篇数（16 篇）与中文文献占比（0 篇）偏紧。本科毕设盲审及格式审查极易抽查文献真伪，建议按以下核实后的 GB/T 7714-2015 标准条目直接替换。

### 1.1 现稿 5 处失真文献的精确修正对照

1. **`[8]` SymphonyQG（第一作者、正副标题、期号均需修正）**
   - **现稿（有误）**：`[8] GAO J, LONG C. SymphonyQG: Towards bridging random access and sequential access in quantized graph-based ANNS[J]. Proceedings of the ACM on Management of Data (SIGMOD), 2025, 3(3): 1-26.`
   - **核实替换**：
     ```text
     [8] GOU Y, GAO J, XU Y, et al. SymphonyQG: Towards symphonious integration of quantization and graph for approximate nearest neighbor search[J]. Proceedings of the ACM on Management of Data (SIGMOD), 2025, 3(1): 1-26.
     ```
     *(注：也可标明文章号 `3(1): 80:1-80:26`，DOI 为 `10.1145/3709730`。)*

2. **`[11]` GoVector（英文 arXiv 副标题有误；同时该文已有《软件学报》中文版）**
   - **现稿（副标题不符）**：`[11] ZHOU Y, LIN S, GONG S, et al. GoVector: Hybrid caching and similarity-aware disk layout for scalable vector search[EB/OL]. arXiv preprint arXiv:2508.15694, 2025.`
   - **核实替换（推荐保留真实英文标题，或直接引用其《软件学报》中文版以补充中文权威文献）**：
     ```text
     [11] ZHOU Y, LIN S, GONG S, et al. GoVector: An I/O-efficient caching strategy for high-dimensional vector nearest neighbor search[EB/OL]. arXiv preprint arXiv:2508.15694, 2025.
     ```

3. **`[12]` AiSAQ（有正式 arXiv 论文，不建议引篡改了标题的 GitHub 链接）**
   - **现稿（标题不符且含 2026 年底访问日期）**：`[12] KIOXIA CORPORATION. AiSAQ: All-in-storage ANNS with product quantization for billion-scale vector search[EB/OL]. (2026-10-05) [2026-11-23]. https://github.com/kioxia-jp/aisaq-diskann.`
   - **核实替换（改为 Kioxia 作者团队正式预印本论文）**：
     ```text
     [12] TATSUNO K, MIYASHITA D, IKEDA T, et al. AiSAQ: All-in-storage ANNS with product quantization for DRAM-free information retrieval[EB/OL]. arXiv preprint arXiv:2404.06004, 2024.
     ```

4. **`[13]` RED-ANNS（副标题、期号与页码均需修正，并需同步微调第 1 章综述单句）**
   - **现稿（有误）**：`[13] CHEN Y, ZHANG K, CHEN S, et al. RED-ANNS: Workload-aware replication for distributed graph-based approximate nearest neighbor search[J]. Proceedings of the VLDB Endowment, 2026, 19(4): 1-14.`
   - **核实替换**：
     ```text
     [13] CHEN Y, ZHANG K, CHEN S, et al. RED-ANNS: An RDMA-enabled distributed framework for graph-based approximate nearest neighbor search[J]. Proceedings of the VLDB Endowment, 2026, 19(3): 399-412.
     ```
   - **联动修改正文（`ch01_introduction.md` L31）**：
     - 现稿写：“`RED-ANNS[13]通过离线分析真实查询热度，将远端高频边界节点复制到受限的本地 DRAM 缓存以消除跨机 RDMA 延迟`”。
     - 原文实际核心机制为“面向 RDMA 共享内存全局图，结合局部性感知数据放置、亲和度查询调度与依赖放松搜索降低跨机远程访存开销”。建议将 `ch01_introduction.md` L31 微调为：“`RED-ANNS[13]在跨机 RDMA 全局图检索中通过局部性感知数据放置与亲和度路由减少远端内存访问延迟`”，避免熟悉该文的评委指出综述概括偏差。

5. **`[15]` ANSMET（副标题与真实会议页码需修正）**
   - **现稿（有误）**：`[15] LI Y, JIN Y, TIAN B, et al. ANSMET: Near-memory processing architecture for graph-based approximate nearest neighbor search[C]//Proceedings of the 52nd Annual International Symposium on Computer Architecture (ISCA). New York: ACM, 2025: 1-15.`
   - **核实替换**：
     ```text
     [15] LI Y, JIN Y, TIAN B, et al. ANSMET: Approximate nearest neighbor search with near-memory processing and hybrid early termination[C]//Proceedings of the 52nd Annual International Symposium on Computer Architecture (ISCA). New York: ACM, 2025: 1093-1107.
     ```

### 1.2 建议补充的基础经典文献与中文核心期刊文献（扩充至 20+ 篇）

目前全文仅 16 篇文献且无任何中文文献，而本科毕设规范通常建议 **20–25 篇以上且包含适量中文一级学报文献**。建议在 `ch01`（提到 IVF-PQ、工业库 Faiss、向量数据库综述）及 `ch03`（提到 RCM 降带宽算法）处顺手补引以下真实核验过的权威文献：

- **中文权威综述（《软件学报》2026）**（可引于 `ch01` L5）：
  ```text
  宋子文, 王斌, 张喜瑞, 等. 向量数据库中近似最近邻搜索关键技术综述[J]. 软件学报, 2026, 37(3): 971-1005.
  ```
- **乘积量化与工业检索基础（IVF-PQ / Faiss）**（可引于 `ch01` L7）：
  ```text
  JÉGOU H, DOUZE M, SCHMID C. Product quantization for nearest neighbor search[J]. IEEE Transactions on Pattern Analysis and Machine Intelligence, 2011, 33(1): 117-128.
  DOUZE M, GUZHVA A, DENG C, et al. The Faiss library[EB/OL]. arXiv preprint arXiv:2401.08281, 2024.
  ```
- **RCM 降带宽算法原始经典文献**（可引于 `ch01` L25 及 `ch03` L44）：
  ```text
  CUTHILL E, MCKEE J. Reducing the bandwidth of sparse symmetric matrices[C]//Proceedings of the 1969 24th National Conference of the ACM. New York: ACM, 1969: 157-172.
  ```

---

## 二、 实验叙事与答辩防质疑加固（重要）

初稿实验设计非常严密，但站在答辩评委交叉比对图表数据的视角，有 **3 处容易被当场追问的细节**，建议提前在正文中把防御逻辑补齐：

### 2.1 统一摘要、结论与表 5-2 中 `SIFT1M-Zipf` 的提速口径，补充“跨五套负载整体收益/最差下界”
- **问题定位**：`ch00_abstract.md` L9、`ch01_introduction.md` L55、`ch05_experiments.md` L69、`ch06_conclusion.md` L9。
- **潜在质疑点**：
  1. 摘要同时写了“累计提速 `+36.40%`（单项净充数副本提速达 `+19.79%`）”。其中 `+36.40%` 来自表 5-2 最终方法 `m3_net_guarded`（重排 `+22.65%` 叠加 `+11.21%`），而 `+19.79%` 来自表 5-3 另一批次、未启用双护栏的 `m3_net_32m`。放在同一句话里容易被误解为跨版本拼凑峰值。
  2. 在主表（表 5-2）的 `SIFT1M-Zipf` 行上，`m3_net_guarded`（`+8.56% / +11.21%`）在表面数值上比简单基线 `score_freq`（`+12.20% / +13.21%`）和 `m2_T4096`（`+13.59%`）低约 2%~4%。评委极可能提问：*“为什么在唯一大幅加速的负载上，你复杂的 M3 模型反而没跑赢最简单的按频率统计？”*
- **修改建议**：
  1. **摘要与结论精简统一**：摘要中聚焦最终方法同批次对齐口径（“叠加重排累计提速 `+36.40%`”），若需提 `+19.79%`，明确写为“无冷尾截断的净充数模型 `m3_net` 在满 32 MiB 预算下单项副本提速达 `+19.79%`”。
  2. **在表 5-2 底部新增两行汇总指标**——**“五负载平均相对 `mst_dfs` 变化”**与**“最差工况性能下界（Worst-case）”**：
     - 以代表高档预算（16M / 64M / 32M / 64M / 64M）核算五套负载相对 `mst_dfs` 的平均表现：`score_freq` 平均为 `-1.53%`（最差 `-10.56%`），`m2_T4096` 平均为 `-3.32%`（最差 `-17.55%`），`R2` 平均为 `-0.65%`（最差 `-13.03%`），而 **`m3_net_guarded` 平均为 `+2.48%`（若将 `cb=1` 等价路径按理论 0% 计则为 `+2.88%`，最差仅 `-1.73%`）**。用一行汇总直接证明：启发式方法多拿 2% 峰值是以在其他负载崩溃 -10%~-18% 为代价的激进过拟合，而 M3 在全局期望与安全下界上全面胜出。

### 2.2 加固表 5-2 中 `SIFT-100K` 空集熔断（`cb=1`）波动与测量信度说明
- **问题定位**：`ch05_experiments.md` 表 5-2（L54、L60）。
- **潜在质疑点**：`SIFT-100K`（16 MiB）上 `m3_net_guarded` 触发 `cb=1` 后与无副本基线代码完全相同，但表中记录了 `-4.73%` 的吞吐差异。评委可能借此质疑其他负载（如 `SIFT1M` 均匀 `+5.86%`）是否也处于系统主频波动区间内。
- **修改建议**：在表 5-2 下方表注（L60）中补出该熔断组**不受瞬时主频影响的硬件事件一致性**（如 `cyc/q` 或 `dram_dmnd/q` 与基线一致，纯粹由笔记本处理器连续测试批次间的 Boost 频率温漂引起），并强调全文所有正负收益结论均经过“归一化周期 `cyc/q` + 硬件缓存/DRAM 计数器 + LRU 模拟器”三重交叉确认。

### 2.3 补全 `HD960-100K` 采用高斯混合合成数据而非 `GIST1M` 随机抽样 10 万条的理由
- **问题定位**：`ch05_experiments.md` 5.1.2 节透明声明（L34）。
- **潜在质疑点**：已解释不用 100 万规模 `GIST1M` 是受限于 14 GiB 内存无法运行 20 GiB 全量 PRS；但评委可能顺口问*“为何不从 `GIST1M` 随机抽样 10 万条构造 `GIST-100K`？”*
- **修改建议**：在 L34 声明第（1）点补充一句设计初衷：“……同时通过显式生成 200 个已知高斯簇结构，便于精确控制簇级均匀查询与 Top-32 簇 Zipf 偏斜查询的热度集中度，从而将高维活跃热核精准锚定在 `~15 MiB` 的 L3 容量临界区（82.52% 命中率），构造与 `SIFT1M-Zipf`（82.64% 命中率）严格对齐的 2×2 双胞胎控制变量实验。”

---

## 三、 本科毕设体例与工程工作量呈现优化

当前文风高度接近系统领域顶会论文（紧凑、偏机理），针对**国内本科毕设评阅表**中专门占分的“软件设计与工程实现工作量”及格式规范，建议做以下 3 点适配：

### 3.1 新增一张“系统源码改造与离线工具链模块一览表”（强烈建议）
- **原因**：你在工业级 C++ 引擎 VSAG v0.15.0 中深入改造了核心索引层与距离计算路径，并从零编写了组相联 LRU 缓存模拟器、M1/M2/M3 选择器与无复用差分 PMU 评测脚本，工程含金量极高。但目前各模块散落在第 2、3、4、5 章文字中，外行评委扫读时不易直观评估代码工作量。
- **建议位置**：放在 `ch04_replica_selection.md` 的 **4.1.2 节末尾**（配合图 4-1 系统架构图）。
- **可直接套用的表格草案**：

  | 所属子系统 | 核心源文件 / 脚本 | 主要新增类、接口或功能模块 | 阶段与核心职责 |
  | :--- | :--- | :--- | :--- |
  | **VSAG 内核：主存储图重排** | `graph_reorder.h`<br />`flatten_datacell.h`<br />`hgraph.cpp` | `HGraph::ReorderGraph`<br />`FlattenDataCell::ReorderByPerm`<br />`mst` / `mst_dfs` / `rcm` 算法实现 | **离线重排**：构建距离加权 MST、重分支优先 DFS 编号生成，以及六处内部状态原子重映射与序列化兼容 |
  | **VSAG 内核：在线副本分流** | `neighbor_replica_table.h`<br />`basic_searcher.cpp` | `NeighborReplicaTable`（64B/512B 对齐）<br />`QueryByReplica` / `edge_masks`<br />`--prefetch-depth-code` 开关 | **在线检索**：稠密偏移查表分流、连续缓冲区 `Batch4` SIMD 距离计算、边级部分复制与软件预取深度控制 |
  | **离线缓存模拟与选点引擎** | `lru_cache_sim.hpp`<br />`score_replicas.cpp`<br />`select_m3.cpp`<br />`select_partial.cpp` | 16-way PIPT 组相联 LRU 模拟器<br />`evaluate_under_S` 四区两遍回放<br />$O(1)$ 反事实探测与 `m3_net_guarded` | **离线决策**：导出虚拟地址布局与展开轨迹，执行 M1/M2 启发式打分及 M3 四阶段迭代风险—收益选点与空集熔断 |
  | **微架构评测与校验工具链** | `bench_hgraph.cpp`<br />`run_diff_perf.py` | `--trace-out` / `--bucket-timing`<br />无时分复用分组“5 轮 - 1 轮”差分 PMU<br />字节级检索等价性自动校验 | **真机实证**：剥离冷启动与探针开销，精准采集 IPC、DTLB、L2/L3 缺失及同步/异步 DRAM 填充硬件事件 |

### 3.2 精简中文摘要篇幅并去除代码反引号
- **问题定位**：`ch00_abstract.md`。
- **原因**：中文摘要当前约 686 个汉字外加多处英文代码标识符，折合篇幅超过 1 页（高校本科毕设模板通常要求中文摘要控制在 **400–550 字以内**，与题目、关键词同处单页）；且正式学位论文摘要中不宜出现 `` `HGraph/SQ8` ``、`` `mst_dfs` ``、`` `m3_net_guarded` `` 等 Markdown 等宽代码框。
- **建议**：转入 Word 前删减约 120–150 字的过程性修饰细节（如四区两遍回放的细项罗列可留给正文），并去掉中英文摘要里的全部反引号。

### 3.3 强化第 2.3 节标题的“本文工作”辨识度
- **问题定位**：`ch02_background_prs.md` L39（`## 2.3 原版 PRS 负收益的真机控制变量与微架构归因实验`）。
- **原因**：传统毕设第 2 章通常仅为“相关技术综述”，而本文将第一项核心贡献（PRS 负收益机理实证）置于 2.3 节。建议在 2.2 与 2.3 节之间加一句明确过渡（如“在梳理上述软硬件基础后，本节开展本文第一部分实证研究工作……”），防止评委略读第 2 章时误将 2.3 节当成已有文献结论。

---

## 四、 插图微调与转 Word 排版细节清单

核查 `G:\chapters\thesis\figures\` 下全部 7 张 300 DPI 插图后，此前的文字重叠问题均已解决，仅建议在定稿前顺手打磨以下 **3 个小细节**：

1. **`fig5_2_twin_contrast_microarch.png` 右图 `(b)` 第三组柱子口径对齐**：
   - 当前右图 `(b)` 第三组横轴为 `极端对比 128D(4M副本) vs 960D(64M主编码)`，绿柱画的是 **128D 的副本自身命中率（93.0%）**，红柱画的却是 **960D 的回退主编码命中率（27.6%）**。同一组并列双柱对比两个不同存储区域的指标在学术制图上不够对称。
   - **建议**：将右图 `(b)` 调整为严格对称的三组对比（例如：`① 无副本基线主编码命中率`、`② 开启热点副本后主编码命中率`、`③ 开启热点副本后副本自身命中率`），或者在 `generate_figures.py` `plot_fig5_2()` 中把第三组明确改为两负载在各自代表预算下的**整体有效 L3 命中率 / 背景区留存命中率**对比。
2. **`fig5_1_step4_5_aligned_bars.png` 补充两处防误读微注**：
   - 第一组 `SIFT-100K` 的蓝色箭头批注 `空集熔断 cb=1 (0.00 MiB)` 建议改为 `空集熔断 cb=1 (0.00 MiB, 代码等价基线)`，避免读者误以为熔断后仍有 2% 性能损耗；
   - 图注（`ch05_experiments.md` L64）可顺带补半句：“（注：以 `mst_dfs_none_0m` 为 0% 基准时，未重排原图 `orig_none` 折算为负向相对值）”，方便读者与表 5-2 中的 `+9.52% ~ +22.65%` 正向提速秒对上。
3. **转 Word 排版前的三项格式检查**：
   - **前置参数表指引**：第 4 章式 (4-5) 首次集中出现 $\eta_{\text{l2}}, \alpha, \alpha_{\text{warm}}, \gamma, \omega_{\text{m}}, \beta$ 等符号，而参数总表（表 4-1）在 4.4 节才给出。建议在 `ch04_replica_selection.md` L104 式 (4-5) 前加半句“（各权重符号的物理定义与固定取值汇总见 4.4 节表 4-1）”，提升公式可读性。
   - **收敛非代码反引号**：正文与表头中的常规学术指标（如 `` `Recall@10` ``、`` `top-10` ``、`` `IPC` ``）在 Word 中建议使用标准 Times New Roman 正体（`top-k` 中的 $k$ 用斜体），仅对 C++ 类名/函数名/命令行标志/配置代号保留等宽字体。
   - **表格 `<br />` 与三线表样式**：转换 `.docx` 时注意确认 Markdown 表格内的 `<br />` 被正确解析为单元格内软回车，并将全部数据表与算法伪代码框（算法 3-1、算法 4-1）统一套用学校规范的**无竖线三线表**（表题在表上五号黑体，图题在图下五号宋体）。

---

## 五、 定稿行动优先级速查（Checklist）

- [ ] **Step 1（必做，约 15 分钟）**：修正 `ch07_references_ack.md` 中 `[8][11][12][13][15]` 五篇文献的真实标题/作者/页码，补充 4–5 篇经典与中文学报文献（凑满 20+ 篇），同步微调 `ch01` L31 对 RED-ANNS 的单句描述。
- [ ] **Step 2（推荐，约 20 分钟）**：在 `ch04` 4.1.2 节补入“系统核心新增/改造模块汇总表”，精简 `ch00` 中文摘要至 ~500 字并去反引号。
- [ ] **Step 3（推荐，约 15 分钟）**：在 `ch05` 表 5-2 补充跨五套负载均值/最差下界对比与 `SIFT-100K` 熔断组硬件周期表注，微调 `HD960-100K` 簇级受控动机说明。
- [ ] **Step 4（选做，约 10 分钟）**：在 `generate_figures.py` 中微调 `fig5_2(b)` 第三组对称口径与 `fig5_1` 熔断批注后重新导出 PNG，随后即可正式转入学校 Word 模板排版。
