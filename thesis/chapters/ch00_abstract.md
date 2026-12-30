# 摘要

**论文题目**：面向静态图向量索引的主存储重排与缓存感知邻居副本选择研究

高维向量近似最近邻检索（ANNS）是检索增强生成、多模态推荐与语义搜索等系统的核心算子。在单机内存场景下，以层次可导航小世界图（HNSW）及工业级引擎 VSAG 的 HGraph/SQ8 为代表的图索引虽具备优异的召回—延迟权衡，但在线检索严重受限于随机访存瓶颈。现有主存储图重排（如 KBest 最小生成树重排）与连续邻居副本（如 VSAG 前缀副本机制 PRS）在实际硬件上频现局部性退化或三级缓存（L3）逐出引发的性能回退。

本文围绕静态内存图索引 HGraph/SQ8 开展微架构归因与两级协同优化研究。首先，结合无软件计时插桩的差分硬件性能计数、分桶计时与组相联 LRU 回放，定量证实原版 PRS 在 L3 边界因冗余副本逐出热点主编码，导致同步按需 DRAM 填充上升 27.5%、吞吐下降 5.2%，并验证 64 B 紧凑对齐优于 512 B 历史对齐。其次，诊断出 KBest 全局最大堆跨子树交替弹出导致局部簇离散化的缺陷，提出最大子树优先深度优先重排算法（MST-DFS）与六处内部状态零损重映射实现，在零额外空间开销下实现跨维度、跨分布负载稳定提速 9.52%～22.65%。再次，针对重排后残留的超 94% 跨页跳跃，构建演进至事件级多级缓存风险—收益模型（M3-NG）的预算约束副本选择框架，融合稳态 LRU 基于时间戳的只读驻留判定、净缓存填充增量修正与全局负收益回退机制。

在覆盖 128D/960D 与均匀/偏斜的五套负载上，本文方法严格保持检索结果一致：在低维偏斜负载 SIFT1M-Zipf 上叠加重排实现 36.40% 累计吞吐提升（未启用低频节点过滤的净缓存填充增量模型 M3-Net 在满 32 MiB 预算下单项副本提速达 19.79%）；在 L3 全驻留与高维缓存容量临界区工况下自动触发回退或有效抑制性能退化，有效规避了纯热度与简单规则启发式 9.0%～19.5% 的性能回退，并阐明了工作集膨胀引发的 L3 缓存溢出、高低维下 DTLB 访存收益的反向变化与 SIMD 批处理耦合等微架构规律。

**关键词**：近似最近邻检索；层次图索引；图重排；缓存感知副本选择；微架构性能分析

---

# ABSTRACT

**Title**: Main-Storage Graph Reordering and Cache-Aware Neighbor Replica Selection for Static Graph-Based Vector Indexes

Approximate Nearest Neighbor Search (ANNS) over high-dimensional vectors is a core operator for Retrieval-Augmented Generation, multimodal recommendation, and semantic search. For single-node in-memory retrieval, graph indexes such as HNSW and VSAG HGraph/SQ8 achieve strong recall–latency trade-offs, yet remain bottlenecked by random memory accesses. Existing minimum-spanning-tree (MST) reordering (e.g., KBest) and contiguous neighbor replication (e.g., VSAG Partial Redundant Storage, PRS) often suffer locality degradation or L3 cache thrashing on modern CPUs.

This thesis diagnoses these regressions and proposes a two-level co-optimization framework for static HGraph/SQ8. First, combining uninstrumented differential PMU profiling, bucketed timing, and 16-way set-associative LRU replay, we show that PRS slowdowns near the L3 boundary stem from replica-induced evictions of hot primary codes, raising demand DRAM fills by 27.5% and cutting throughput by 5.2%. Second, we identify cross-branch interleaving in KBest's global max-heap traversal and propose largest-subtree-first depth-first reordering (MST-DFS) with lossless six-component remapping, accelerating search by 9.52% to 22.65% with zero extra memory. Third, targeting the over 94% residual cross-page jumps, we design an event-level cache risk–reward selector (M3-NG) integrating timestamp-based read-only residency checks, net cache-fill increment correction, and global negative-benefit fallback.

Across five 128D/960D Uniform and Zipfian workloads with exact search equivalence, our framework achieves 36.40% cumulative speedup on skewed 128D workloads (19.79% standalone replica speedup for unfiltered M3-Net at 32 MiB) while avoiding the 9.0% to 19.5% regressions of frequency and rule baselines near L3/TLB boundaries, clarifying working-set L3 overflows, cross-dimensional DTLB benefit reversal, and SIMD batching coupling.

**Keywords**: Approximate Nearest Neighbor Search; Hierarchical Graph Index; Graph Reordering; Cache-Aware Replica Selection; Microarchitectural Performance Analysis
