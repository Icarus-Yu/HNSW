# HGraph 图重排与预算约束下的邻居副本选择

更新：2026-12-11。

本项目为本科毕业论文研究仓库，主线已正式确定为**单机内存静态 HGraph 上的「主存储图重排 + 有限预算邻居副本选择」**：在保持图拓扑连接与邻居顺序不变的前提下，先重排主存储编码以改善局部性，再结合重排后的内存布局、采样查询轨迹与 L3 缓存特征，通过 **M1（静态布局）→ M2（轨迹启发式）→ M3（基于事件级轨迹回放的缓存风险—收益模型）** 在预算内挑选最值得建立整组邻居副本的节点，并可选叠加执行层读取顺序调整（C）。

## 从这里开始

| 入口 | 内容 |
| --- | --- |
| [定题研究方案](notes/HGraph重排与副本选择_定题研究方案.md) | **核心主线文档**：问题动机、M1–M3 递进算法（含 M3 缓存风险—收益模型）、执行层优化与实验设计。 |
| [继续工作（进度与路线）](CONTINUE_HERE.md) | **接续与执行清单**：Step 0–Step 5 当前完成进度、已确认边界以及接下来的详细分步实施路线。 |
| [阶段产出总结目录（reports/）](reports/README.md) | **阶段总结汇总**：含 [全项目实验总览与深度微架构分析](reports/实验总览与深度微架构分析总结.md)、[Step 2 总结](reports/Step2_PRS机理验证完整总结.md)、[Step 3 总结](reports/Step3_图重排底座与算法实证总结.md) 与 [Step 4 完整总结（M1–M3 及 2×2 扩展）](reports/Step4_副本选择与扩展实证完整总结.md)。 |
| [论文与源码对照](notes/VSAG论文问题_源码对照与实验复现.md) | VSAG 机制、2022 图重排与 KBest 对照、固定版本与源码入口。 |
| [相关工作核查](notes/重排后副本选择_热度与布局相关工作核查_2026-11-23.md) | DiskANN、Starling、RED-ANNS、GoVector、AiSAQ、SymphonyQG 等贡献边界。 |
| [文档导航](notes/README.md) | 当前主线、论文精读与归档的分类入口。 |
| [项目结构与工程说明](notes/项目结构与工程说明.md) | **工程指南**：目录文件说明、后续重点改造文件及 `research` → `main` 安全同步规范。 |

## 当前进度摘要

- **已完成（Step 0 – Step 4）**：
  - **调研与定题**：完成文献调研、相关工作边界核查与 M1–M3 定题研究方案确定。
  - **Step 0 & Step 1（环境、数据集与静态基线）**：在原生 Ubuntu 24.04（Ryzen 7 7735H，`16 MiB` L3）构建通过 **VSAG v0.15.0**，完成 `SIFT1M`、`SIFT-100K`（严格隔离 1,000 条采样集与 9,000 条测试集）的静态 `HGraph/SQ8` 批量评测基线与索引缓存；早期 `hnswlib` 实验已归档至 [hnswlib_prefetch_2026-11-09](experiments/archive/hnswlib_prefetch_2026-11-09/)。
  - **Step 2（PRS 机理验证与 LRU 归因闭环，2.1–2.3 全部完成）**：接入最小前缀 PRS 开关并验证 100% 一致性，完成真机多维差分 `perf` 与 `16-way` LRU 回放归因闭环。
  - **Step 3（主存储图重排底座）**：实现 `HGraph::ReorderGraph` 全结构重映射与 `mst`/`mst_dfs`/`rcm` 重排，实证 **`mst_dfs`** 最优（`SIFT1M` `+10.55%`、`HD960-100K` `+20.05%`）。
  - **Step 4（M1 → M2 → M3/`m3_net` 全组实证、真机 `perf` 与 2×2 扩展消融）**：完成 `none`/`prefix`/`random`/`random_matched`/`M1`/`M2`/`score_freq`/`M3`/`m3_net`/`partial_m3` 全组对照、无复用差分 `perf` 硬件归因与 `{128D, 960D} × {Uniform, Zipfian}` 2×2 因子扩展（详见 [Step 4 完整总结](reports/Step4_副本选择与扩展实证完整总结.md) 与 [全项目实验总览与深度微架构分析](reports/实验总览与深度微架构分析总结.md)）。
- **下一步重点（Step 5）**：
  - **Step 5**：执行层读序重排（C）独立消融、整理全套论文图表与实验章节素材。

## 分支设计说明（`main` 与 `research`）

仓库采用双分支分工，兼顾毕业论文资料归档与高频实验开发：

| 分支 | 定位 | 包含内容 | 同步方式 |
| --- | --- | --- | --- |
| `main` | **论文全量归档主分支** | 核心研究文档与 `experiments/vsag/`，加上学校通知（`notices/`）、模板（`templates/`）、参考材料（`reference_materials/`）、开题/任务书（`thesis_documents/`）及历史归档（`*/archive/`）。 | 作为接收方，通过 `cherry-pick` 或按路径检出吸收 `research` 的增量成果。 |
| `research` | **纯净科研开发分支** | 仅保留核心论文（3 篇）、主线文档与 `experiments/vsag/` 实验工程，移除无关归档与学校文档以保持开发轻量。 | 日常实验、补丁与结果优先在 `research` 提交并推送。 |

> **同步规范**：因 `research` 分支在建支时显式移除了归档与学校文档，**严禁在 `main` 上直接执行 `git merge research`**。向 `main` 同步增量工作时，请使用 `git cherry-pick <commit>` 或 `git checkout research -- <路径>`，详见 [项目结构与工程说明](notes/项目结构与工程说明.md)。

## 项目结构

| 路径 | 用途 |
| --- | --- |
| [experiments/](experiments/README.md) | 实验入口：`vsag/`（主线构建、评测、补丁与结果）、`vendor/`（上游源码）、`archive/`（已归档的早期 `hnswlib` 实验）。 |
| [环境与运行指南](experiments/环境与运行指南.md) | 原生 Ubuntu 依赖、VSAG 构建、运行与跨机迁移步骤。 |
| [notes/](notes/README.md) | 定题方案、Step 2 完整总结、相关工作核查与论文精读。 |
| [notes/archive/](notes/archive/README.md) | 动态图等非主线选题、早期环境交接与学习记录。 |
| [papers/](papers/README.md) | 论文原文与版本目录。 |
| [thesis_documents/](thesis_documents/) | 任务书、开题报告等毕业论文文档。 |
| [notices/](notices/)、[templates/](templates/)、[reference_materials/](reference_materials/) | 学校要求与参考材料。 |
| `tmp/` | 论文文本、`vsag-prs-history` 等历史源码参考快照，不参与当前编译。 |

Windows 工作目录为 `G:/hnsw`；原生 Ubuntu 路径为 `/home/hualuck7/Desktop/HNSW`（以实际检出位置为准）。正式计时统一在原生 Ubuntu 上执行，WSL 仅用于开发与流程检查。

`experiments/vendor/`、`experiments/build/`、`experiments/data/` 及 `tmp/` 均由 `.gitignore` 忽略，单纯检出仓库不会包含上游源码、构建产物与数据集，新环境需按 [环境与运行指南](experiments/环境与运行指南.md) 准备。
