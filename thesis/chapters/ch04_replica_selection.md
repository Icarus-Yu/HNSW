# 第 4 章 预算约束下的多级缓存风险—收益邻居副本选择

第 3 章提出的 MST-DFS 图重排在零额外空间代价下使全五套负载无插桩吞吐提升 9.52%～22.65%（每查询周期降低 8.33%～17.69%）。但受限于高维近邻拓扑向一维线性地址映射的局部性损失，重排后仍有超 94% 邻居访问跨越 4 KiB 虚页、75.20% 主编码缺失 16 MiB L3 缓存。本章在 MST-DFS 底图上提出从静态布局（M1）→ 采样轨迹启发式（M2）→ 事件级多级缓存风险—收益模型（M3，完整受保护净填充版本简称 M3-NG）的递进式副本选择体系，并在最后介绍用于粒度与预取消融的扩展设计。

---

## 4.1 预算约束下的副本选择问题与两级协同架构

### 4.1.1 统一空间成本核算与优化目标

在 MST-DFS 重排后的底层图 $G_0 = (V, E_0)$ 上，为入选节点 $A \in V$ 构建整组连续邻居副本时，将其有序邻接表 $\mathcal{N}_0(A)$ 对应的 $d(A)$ 条 SQ8 编码按 64 B 缓存行对齐紧邻拷贝至 `NeighborReplicaTable`。单节点精确空间开销为：

$$\text{cost}(A) = \text{slot\_bytes}(A) = \left\lceil \frac{d(A) \cdot C}{64} \right\rceil \times 64 \tag{4.1}$$

其中 $C$ 为单条编码字节数（128D 为 128 B，单副本均值约 3.5 KiB 即约 1 页；960D 为 960 B，单副本均值约 30 KiB 即跨 7.5 页）。给定额外副本区内存预算上限 $B$，预算约束邻居副本选择问题即离线求解子集 $S \subseteq V$，在满足

$$\sum_{A \in S} \text{slot\_bytes}(A) \le B \tag{4.2}$$

的前提下最小化在线检索的多级硬件访存与缓存代价，且在任意工况下避免缓存污染引发的性能退化。（注：下文明确区分“副本区预算 $B$”与“含偏移索引表 `node_offsets[N]` 的总额外内存”，启用副本时 100 万节点偏移表额外占 $8{,}000{,}000\text{ B} \approx 7.63\text{ MiB}$，10 万节点占 $800{,}000\text{ B} \approx 0.76\text{ MiB}$；触发回退 `cb = 1` 时跳过二者分配。）

### 4.1.2 离线选择与在线零损分流架构及工程模块汇总

图 4.1 展示了本文“主存储重排 + 缓存风险感知副本选择”两级协同系统的离线与在线解耦架构：离线阶段在 MST-DFS 重排后，使用与测试集严格隔离的少量采样查询（`sample_1000`，基于采样与近期在线查询分布平稳的假设）导出布局文件（`*.layout.bin`）与有效邻居访问轨迹（`*.trace.bin`），由离线选择器（源码配置名 `m3_net_guarded`，简称 M3-NG）输出 0/1 选集掩码（`*.mask`）并构建紧凑副本表与稠密偏移索引表 `uint64_t node_offsets[N]`（触发全局负收益回退时跳过二者分配）；在线阶段展开节点 $A$ 时，若命中副本（`node_offsets[A] != kInvalidOffset`）则走 `QueryByReplica` 连续扫描并沿用 `ComputeDistsBatch4` SIMD 内核，否则无缝回退至 `FlattenDataCell::Query`，严格保持 top-$k$、Recall@$k$、`dist_cmp` 与 `hops` 一致。全系统核心源码模块汇总见表 4.1。

![系统总体两级协同架构图](../figures/fig4_1_system_architecture.png)

> **图 4.1** 面向静态 HGraph/SQ8 的“主存储重排（MST-DFS）+ 预算约束多级缓存风险—收益副本选择（M3-NG）”两级协同系统架构图

**表 4.1 本文系统核心源码改造与离线评测工具链模块一览表**

| 所属子系统 | 核心源文件 / 脚本 | 主要新增类、接口或功能模块 | 阶段与核心职责 |
| :--- | :--- | :--- | :--- |
| VSAG 内核：主存储图重排 | `graph_reorder.h`<br />`flatten_datacell.h`<br />`hgraph.cpp` | `HGraph::ReorderGraph`<br />`FlattenDataCell::ReorderByPerm`<br />`mst` / `mst_dfs` / `rcm` | 离线重排：距离加权 MST、最大子树优先 DFS 编号及六处内部状态原子重映射与序列化兼容 |
| VSAG 内核：在线副本分流 | `neighbor_replica.h`<br />`basic_searcher.cpp` | `NeighborReplicaTable`（64 B / 512 B）<br />`QueryByReplica` / `edge_masks`<br />`--prefetch-depth-code` | 在线检索：稠密偏移查表分流、连续 `Batch4` SIMD 距离计算、边级部分复制与预取深度控制 |
| 离线缓存模拟与选点引擎 | `lru_cache_sim.hpp`<br />`score_replicas.cpp`<br />`select_m3.cpp`<br />`select_partial.cpp` | 16-way 组相联 LRU 近似模拟器<br />`evaluate_under_S` 四区两遍回放<br />$O(1)$ 只读驻留判定与 `m3_net_guarded` | 离线决策：导出虚拟地址布局与展开轨迹，执行 M1/M2 打分及 M3-NG 四阶段风险—收益选点 |
| 微架构评测与校验工具链 | `bench_hgraph.cpp`<br />`run_diff_perf.py`<br />`run_step4_5_aligned.py` | `--trace-out` / `--bucket-timing`<br />无复用分组“5 轮 - 1 轮”差分 PMU<br />字节级检索等价性自动校验 | 真机实证：剥离冷启动与计时插桩开销，采集 `diff_qps_a`、`cyc/q`、DTLB、L2/L3 与 DRAM 事件 |

---

## 4.2 递进基线模型：静态布局（M1）与采样轨迹启发式（M2）

为层层剥离静态跨度、访问热度与多级缓存竞争的独立作用，本文先构建两类启发式基线：

1. M1（静态纯布局跳跃评分）：不依赖查询样本，直接统计重排后节点邻接表内超过阈值 $T \in \{0, 512, 4096\}\text{ B}$ 的相邻大跨跳数并按单位字节密度贪心选点：
   $$J_{\text{static}}(A; T) = \sum_{j=2}^{d(A)} \mathbf{1}\Bigl[\max\bigl(0,\ |p(v_j) - p(v_{j-1})| - C\bigr) > T\Bigr], \qquad \text{Score}_{\text{M1}}(A) = \frac{J_{\text{static}}(A; T)}{\text{slot\_bytes}(A)} \tag{4.3}$$
   M1 存在两项先天缺陷：一是盲于查询热度，易为极少被访问的冷节点分配副本；二是 $(d-1)/d$ 与 64 B 取整对齐效应引入了满度数偏向。
2. M2（采样轨迹跨页跳跃启发式）：在隔离采样轨迹 `sample_1000` 上，对每次展开经 `visited` 过滤后的有效邻居序列 $[u_1, \dots, u_{m_e}]$ 统计真实跨页跳跃（默认 $T = 4096\text{ B}$）：
   $$J_{\text{query}}(A; T) = \sum_{e \in \mathcal{E}_{\text{sample}}(A)} \sum_{j=2}^{m_e} \mathbf{1}\Bigl[\max\bigl(0,\ |p(u_j) - p(u_{j-1})| - C\bigr) > T\Bigr], \qquad \text{Score}_{\text{M2}}(A) = \frac{J_{\text{query}}(A; T)}{\text{slot\_bytes}(A)} \tag{4.4}$$
   然而 M2 仍存在两方面局限：（1）空间尺度失配导致与纯热度选点高度共线——4 KiB 虚页相对 16 MiB L3 过小，重排后展开内 `> 4096 B` 跨页跳跃仍占 95%–96.5%，使 M2 与纯热度基线选集重合度高达 78%–96%；（2）打分恒正、盲于缓存容量溢出边界——在 L3 全驻留或高维热点临界工况下无条件填满预算，按出边冗余复制破坏跨节点缓存共享，反而诱发严重缓存污染。

---

## 4.3 核心方法 M3：事件级轨迹回放多级缓存风险—收益模型

针对 M1/M2 的局限，副本决策必须直接回答：在当前已选集合 $S$ 造成的真实 L3 缓存竞争下，为候选节点 $A$ 增建副本节省的多级访存代价，是否大于其自身访存开销、查表开销与新增缓存填充引发的连带逐出惩罚？据此本文构建事件级轨迹回放模型 M3，并演进为最终主方法 M3-NG（受保护净填充模型，源码配置名 `m3_net_guarded`）。

### 4.3.1 四区联合模拟与两遍稳态 LRU 回放引擎

给定当前已选集合 $S \subseteq V$，结合组相联缓存架构原理[35]与面向图计算的缓存竞争建模思路[23]，核心引擎 `evaluate_under_S` 在基于虚拟地址页号哈希（`mix64`）近似 PIPT 物理页散列的组相联 LRU 模拟器上（对齐本机 16 MiB / 16-way / 64 B 行，共 16,384 组），同步回放竞争同一块 L3 的 4 类区域：`MAIN_CODE`（主编码真实虚拟地址）、`GRAPH`（底层邻接表）、`REPLICA`（已选集合 $S$ 连续副本区）与 `META`（仅 $S \neq \emptyset$ 时启用的 `node_offsets[N]` 偏移索引表，如实核算百万节点 8 MiB 偏移索引表固定开销）。

为消除空白冷缓存单遍回放带来的大量冷启动强制缺失（如 SIFT-100K 的 `sample_1000` 上冷启动缺失占总缺失 67%，使冷回放命中率虚低至 84%，掩盖 94.76% 的稳态驻留特征），引擎采用两遍稳态回放：第一遍完整回放采样轨迹完成 L3 预热（不记账）；第二遍调用 `reset_stats_keep_warm()` 清零计数器但保留热缓存行与 LRU 时间戳，再回放一遍采样轨迹以精确还原在线稳态 L3 竞争态势。

### 4.3.2 基于时间戳的只读驻留判定

若为每个未入选候选节点 $A \notin S$ 单独重跑回放，计算复杂度不可接受。本文设计了 $O(1)$ 基于时间戳的只读驻留判定（Timestamp-Based Read-Only Residency Check）：第二遍回放展开 $A \notin S$ 时，模拟器正常执行 `GRAPH`、`META` 与 `MAIN_CODE` 的真实缓存访问，记录其主编码稳态 L3 缺失行数 $M_{\text{main}}(A \mid S)$ 与命中行数 $H_{\text{main}}(A \mid S)$；同时在不修改任何缓存状态的前提下，为 $A$ 分配不冲突的假想副本虚拟地址段，对每条假想副本 64 B 缓存行 `haddr`：
1. 查询 `haddr` 所映射 LRU 缓存组当前最老缓存行的访问逻辑时间戳 `min_t = cache.set_min_tick_for_addr(haddr)`；
2. 对比该行上次访问逻辑时间戳 `prev_t`：若 `prev_t == 0` 或 `prev_t <= min_t`，说明该组已被至少 16 条更新缓存行填满，判定为未命中 L3 的副本缓存行（简称 L3 缺失副本行，$M_{\text{rep}}^{\text{hyp}}(A \mid S) \leftarrow M_{\text{rep}}^{\text{hyp}}(A \mid S) + 1$）；否则判定为命中 L3 的副本缓存行（简称 L3 命中副本行，$H_{\text{rep}}^{\text{hyp}}(A \mid S) \leftarrow H_{\text{rep}}^{\text{hyp}}(A \mid S) + 1$）；
3. 更新该假想行的 `prev_t` 为当前全局逻辑时钟 `tick`。

同理，当 $S = \emptyset$ 时对 `node_offsets[A]` 同步执行该判定，统计假想偏移表缺失 $M_{\text{meta}}^{\text{hyp}}(A \mid \emptyset)$（$S \neq \emptyset$ 时 `META` 已全局激活，置 0）。单次第二遍扫描即可同步求得全部活跃候选节点的集合条件缺失/命中预估值。

### 4.3.3 集合条件多级净收益模型与净缓存填充增量修正

以“等效随机主存 L3 缺失行数”为统一无量纲代价单位，定义候选节点 $A$ 在当前集合 $S$ 下的边际净收益函数（各固定物理权重定义见表 4.2）：

$$\widehat{\text{Gain}}(A \mid S) = \underbrace{\Bigl(M_{\text{main}}(A \mid S) + \eta_{\text{l2}} H_{\text{main}}(A \mid S)\Bigr)}_{\text{主编码访存风险 } \text{Risk}_{\text{main}}} - \underbrace{\Bigl(\alpha M_{\text{rep}}^{\text{hyp}}(A \mid S) + \alpha_{\text{warm}} H_{\text{rep}}^{\text{hyp}}(A \mid S)\Bigr)}_{\text{副本自身访存代价 } \text{Cost}_{\text{rep}}} - \underbrace{\Bigl(\gamma \cdot \text{exp\_cnt}(A) + \omega_{\text{m}} M_{\text{meta}}^{\text{hyp}}(A \mid S)\Bigr)}_{\text{查表与元数据惩罚 } \text{Pen}_{\text{lookup}}} - \underbrace{\Bigl(\beta \cdot \hat{p}(S) \cdot \Delta_{\text{fill}}(A \mid S)\Bigr)}_{\text{缓存污染惩罚 } \text{Pen}_{\text{pollute}}} \tag{4.5}$$

公式（4.5）的四项构成完整的多级访存成本与收益权衡：
1. 主编码多级访存风险（$\text{Risk}_{\text{main}}$）：既计入消除主编码 L3 缺失的直接收益 $M_{\text{main}}$，也通过 $\eta_{\text{l2}} H_{\text{main}}$ 捕获多级缓存局部性收益——即便主编码命中 L3，离散随机读取仍承受 L1/L2 缺失、跨页 DTLB 缺失与未对齐跨行开销，转为紧凑顺序副本可消除这部分中层开销。
2. 副本自身访存代价（$\text{Cost}_{\text{rep}}$）：L3 缺失副本行因严格顺序访问可被硬件流预取掩盖 70%–90% 随机延迟，以折减系数 $\alpha \in (0, 1)$ 计价；L3 命中副本行以极小系数 $\alpha_{\text{warm}}$ 计价。
3. 查表与元数据惩罚（$\text{Pen}_{\text{lookup}}$）：核算每次展开的分支偏移检查微开销 $\gamma \cdot \text{exp\_cnt}(A)$ 及 $S = \emptyset$ 粗选阶段引入偏移表的折减缺失代价 $\omega_{\text{m}} M_{\text{meta}}^{\text{hyp}}(A \mid S)$（取 $\omega_{\text{m}} = 0.25$ 反映与邻接表访存的延迟重叠）。
4. 自适应缓存污染惩罚（$\text{Pen}_{\text{pollute}}$）：包含两项核心机制：
   （1）解析—实测融合的动态污染斜率 $\hat{p}(S)$：记第二遍回放背景区（`MAIN_CODE` + `GRAPH`）稳态 L3 命中率为 $H_{\text{bg}}(S)$，定义高驻留区级联逐出的解析污染斜率 $p_{\text{anal}}(S)$，并在阶段 3 逐批加入副本时结合相邻批次背景缺失实测增量 $p_{\text{obs}}(S_t) = \max(0,\ \Delta M_{\text{bg}} + M_{\text{removed}}) / \Delta M_{\text{rep}}$（$M_{\text{removed}}$ 为本批转移出主编码区的原缺失量）融合得到稳健污染率：
     $$p_{\text{anal}}(S) = \frac{H_{\text{bg}}(S)}{\max\bigl(0.1,\ 1 - 0.5 H_{\text{bg}}(S)\bigr)} \tag{4.6}$$
     $$\hat{p}(S) = \text{clamp}\Bigl(0.5\,p_{\text{anal}}(S) + 0.5\,p_{\text{obs}}(S),\ 0.5\,p_{\text{anal}}(S),\ 2.5\Bigr) \tag{4.7}$$
   （2）净缓存填充增量修正（基础版 M3 → 净填充模型 M3-Net）：早期基础版 M3 按全额 $M_{\text{rep}}^{\text{hyp}}$ 扣污染，导致在 SIFT1M-Zipf 上过早停止选点（仅用 5.48 MiB）。实际上为 $A$ 建副本虽向 L3 填充 $M_{\text{rep}}^{\text{hyp}}$ 条副本行，同时也免除了其原主编码区的 $M_{\text{main}}$ 条随机缺失填充，仅有净多出的缓存行填充才会额外挤占他人 L3 容量，故修正为：
     $$\Delta_{\text{fill}}(A \mid S) = \max\Bigl(0,\ M_{\text{rep}}^{\text{hyp}}(A \mid S) - M_{\text{main}}(A \mid S)\Bigr) \tag{4.8}$$
     该式具备清晰物理对称性：主编码高驻留（$M_{\text{main}} \approx 0$）而副本庞大（如 960D 的 30 KiB 副本）时 $\Delta_{\text{fill}} \approx M_{\text{rep}}^{\text{hyp}}$，有效抑制缓存污染；低维偏斜热点副本以更少对齐缓存行替代原有离散缺失时，$\Delta_{\text{fill}}$ 收缩，充分释放加速收益。

### 4.3.4 四阶段选点流程与全局负收益回退机制

最终主方法 M3-NG（算法 4.1）在净填充模型基础上内置两道统计与系统级防退化约束：
1. 低频长尾节点过滤约束（`min_exp_cnt = 2`）：均匀 SIFT1M 采样中 90.9% 的活跃节点仅出现 1 次，缺乏向独立测试集的统计泛化能力，设置最小访问频次阈值 2 可有效滤除单次低频采样噪声。
2. 全局负收益回退机制（`meta_tax_weight = 1.0`）：在 SIFT-100K 等全库驻留 L3 的小图上，哪怕仅选少量节点，启用稠密偏移索引表 `node_offsets[N]`（800 KiB）的固定访存开销也会波及全部回退路径。因此在阶段 3 结束后，利用第二遍回放稳态统计量显式对比空集与选集的全局代价：
   $$\text{Cost}_{\text{total}}(\emptyset) = M_{\text{main}}(\emptyset) + M_{\text{graph}}(\emptyset) + \eta_{\text{l2}} H_{\text{main}}(\emptyset) \tag{4.9}$$
   $$\text{Cost}_{\text{total}}(S) = M_{\text{main}}(S) + M_{\text{graph}}(S) + \eta_{\text{l2}} H_{\text{main}}(S) + \alpha M_{\text{rep}}(S) + \alpha_{\text{warm}} H_{\text{rep}}(S) + w_{\text{meta}}\Bigl(M_{\text{meta}}(S) + \eta_{\text{l2}} H_{\text{meta}}(S)\Bigr) \tag{4.10}$$
   $$\text{global\_net\_gain} = \text{Cost}_{\text{total}}(\emptyset) - \text{Cost}_{\text{total}}(S) \tag{4.11}$$
   其中 $M_{\text{region}}, H_{\text{region}}$ 为各区域第二遍稳态总缺失与命中数，$w_{\text{meta}}$ 为偏移索引表开销权重（默认 1.00）。若 $\text{global\_net\_gain} \le 0$，立即触发全局负收益回退机制（`circuit_breaker = 1`），输出全 0 掩码，在线零开销跳过副本表与偏移表分配。

---

**算法 4.1 多级缓存风险—收益邻居副本选择算法（M3-NG）**
- 输入：重排布局 `*.layout.bin`，隔离采样轨迹 `*.trace.bin`，预算 $B$，批次数 `num_batches`（默认 10），粗选倍数 `topk_mult`（默认 5），最小访问频次阈值 `min_exp_cnt`（默认 2）
- 输出：选集掩码 `sel_mask[0..N-1]` $\in \{0, 1\}^N$ 及回退标志 `cb`

1. 活跃节点建表：扫描采样轨迹提取活跃节点集 $V_{\text{act}}$，预计算 `slot_bytes[A]` 与 `exp_cnt[A]`。
2. 阶段 1（全局重用距离诊断）：用树状数组统计无副本主编码全局重用距离超 L3 容量的 L3 缺失读取比例。
3. 阶段 2（空集初始粗选）：调用 `evaluate_under_S(∅)` 执行两遍稳态回放与基于时间戳的只读驻留判定，按公式（4.9）与（4.5）计算 $\text{Cost}_{\text{total}}(\emptyset)$ 及初始 $\widehat{\text{Gain}}(A \mid \emptyset)$；滤除 `exp_cnt[A] < min_exp_cnt` 或 $\widehat{\text{Gain}} \le 0$ 节点；按单位字节收益密度降序截取前 $K = \text{topk\_mult} \times \lfloor B / \overline{\text{slot\_bytes}} \rfloor$ 个候选构成 `pool`。
4. 阶段 3（逐批重回放迭代精选）：令 $S \leftarrow \emptyset$，`used_bytes ← 0`，$\Delta B = B / \text{num\_batches}$；对 $t = 1 \dots \text{num\_batches}$：若 `pool` 空或预算用尽则终止；按最新条件收益密度重排 `pool` 并贪心加入正收益节点至 $t \cdot \Delta B$；调用 `evaluate_under_S(S)` 更新 $H_{\text{bg}}(S)$、$p_{\text{obs}}(S)$、$\hat{p}(S)$ 与剩余候选 $\widehat{\text{Gain}}(A \mid S)$，即时剔除 $\widehat{\text{Gain}} \le 0$ 节点。
5. 阶段 4（全局负收益回退校验）：若 $S \neq \emptyset$，按公式（4.10）与（4.11）计算 `global_net_gain`；若 $\le 0$，令 $S \leftarrow \emptyset, \text{cb} \leftarrow 1$，否则 $\text{cb} \leftarrow 0$。
6. 返回 `sel_mask` 与 `cb`。

---

在离线选点时间开销方面，单核 Ryzen 7 7735H 上，基于 `sample_1000` 运行完整 10 批 `select_m3` 总耗时极低：SIFT-100K 约 2.3–3.2 s，SIFT1M-Zipf 约 6.1–7.7 s，均匀 SIFT1M 约 10.5–21.0 s，高维 HD960 约 11–28 s，均远低于建图耗时。

---

## 4.4 模型参数体系分类与物理获取依据

为避免沦为依赖逐数据集调参的经验组合，表 4.2 将 M3-NG 全部参数划分为四类。其中第 3 类全局物理权重均由目标平台的微架构延迟比离线确定，在第 5 章全五套跨维度、跨分布负载上保持完全固定、零数据集特调。

**表 4.2 M3-NG（`m3_net_guarded`）完整参数体系分类与物理获取依据**

| 参数类别 | 参数/变量符号 | 默认取值 | 物理含义 | 获取方式与确定依据 |
| :--- | :--- | :---: | :--- | :--- |
| 1. 硬件与布局参数（直接读取） | `cache_mib` / `ways` | 16 MiB / 16 | 目标 CPU L3 容量与组相联度 | 由 `lscpu` 直接读取（Xeon 8163 填 36 MiB）。 |
| | `align` | 64 B | 副本字节对齐粒度 | 对齐 x86 缓存行且第 2 章实证优于 512 B。 |
| | `include_graph` / `include_meta` | 1 / 1 | 邻接表与偏移表 L3 竞争开关 | 固定开启，真实还原四区共享 L3 竞争。 |
| 2. 内生动态变量（自动算出） | $H_{\text{bg}}(S)$ / $p_{\text{anal}}(S)$ | 自动计算 | 背景区稳态命中率与解析污染斜率 | 由第二遍回放统计按公式（4.6）自动算出。 |
| | $p_{\text{obs}}(S)$ / $\hat{p}(S)$ | 自动计算 | 实测额外缺失斜率与融合污染率 | 由阶段 3 批次反馈按公式（4.7）自动更新。 |
| | $\Delta_{\text{fill}}(A \mid S)$ / `global_net_gain` | 自动计算 | 净缓存填充增量与全局净收益 | 按公式（4.8）与（4.11）自动判定。 |
| 3. 全局物理权重（机器级常量，全负载固定） | $\alpha$（`alpha`） | 0.20 | L3 缺失副本行顺序流折减比 | 硬件流预取掩盖 70%–90% 延迟，取中值 0.20。 |
| | $\alpha_{\text{warm}}$（`alpha_warm`） | 0.04 | L3 命中副本行顺序读取代价 | 热 L3 顺序读均摊延迟（~10–15 cyc）与随机 DRAM 缺失（~250–300 cyc）之比。 |
| | $\eta_{\text{l2}}$（`eta_l2`） | 0.22 | 原 L3 命中主编码离散随机访存权重 | L3 命中随机读（~40 cyc + 跨页/未对齐）相对 DRAM 缺失之比。 |
| | $\beta$（`beta`） | 1.00 | 缓存污染惩罚缩放系数 | 取自然单位 1.00，交由 $\hat{p}(S)$ 自适应调控。 |
| | $\gamma$ / $\omega_{\text{m}}$ | 0.05 / 0.25 | 展开查表开销与初始偏移缺失折减 | 分别对应分支检查（~10/200 cyc）与粗选阶段偏移访存延迟重叠。 |
| 4. 预算与防退化约束参数 | `budgets_mib` / `batches` | 8–128 MiB / 10 | 额外预算上限与迭代批次数 | 10 批兼顾离线速度与 L3 临界反馈粒度。 |
| | `topk_mult` | 5 | 阶段 2 粗选候选池倍数 | 保证剪枝后仍有充足替补候选。 |
| | `min_exp_cnt` / `meta_tax_weight` | 2 / 1.00 | 低频过滤阈值与偏移表开销权重 | 滤除单次低频采样噪声并按自然单位核算全局偏移表开销。 |

---

## 4.5 细粒度复制与软件预取扩展设计（消融对照）

为在第 5 章中检验复制粒度与软件预取深度的微架构边界，本文同时在 VSAG 内核中实现了两项消融扩展：
1. 边级部分邻居副本（`partial_m3`）：为每个入选节点维护 32-bit 掩码 `edge_masks`（覆盖前 32 条邻居边），离线工具 `select_partial.cpp` 仅打包高频但易发生 L3 缺失的邻居子集；在线展开时利用 `popcnt` 将单次展开拆分为 `QueryByReplica(nhit)` 与 `Query(nmiss)` 两段小批量调用，用以检验缩小粒度对 `Batch4` SIMD 流水线的影响。
2. 可配置软件预取深度（`--prefetch-depth-code`）：将 VSAG 默认每向量 1 行（64 B）`prefetcht0` 开放为 `prefetch_depth_code_ ∈ {1, 4, 8, 15}`（64 B–960 B），用以排他性检验深软件预取在 960D 场景下的 LFB 拥塞效应。

---

## 4.6 本章小结

本章在 MST-DFS 底图上构建了 M1 → M2 → M3-NG 预算约束副本选择体系，将四区两遍稳态 LRU 模拟、$O(1)$ 基于时间戳的只读驻留判定、净缓存填充增量修正与双重防退化约束融为一体，在全负载固定物理权重下兼具热点加速与容量临界防退化能力。
