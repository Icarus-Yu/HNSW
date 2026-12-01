# HGraph 图重排与预算约束下的邻居副本选择

更新：2026-11-30。

本项目为本科毕业论文研究仓库，主线已正式确定为**单机内存静态 HGraph 上的「主存储图重排 + 有限预算邻居副本选择」**：在保持图拓扑连接与邻居顺序不变的前提下，先重排主存储编码以改善局部性，再结合重排后的内存布局、采样查询轨迹与 L3 缓存特征，通过 **M1（静态布局）→ M2（轨迹启发式）→ M3（基于事件级轨迹回放的缓存风险—收益模型）** 在预算内挑选最值得建立整组邻居副本的节点。

## 从这里开始

| 入口 | 内容 |
| --- | --- |
| [定题研究方案](notes/HGraph重排与副本选择_定题研究方案.md) | **核心主线文档**：问题动机、M1–M3 递进算法（含 M3 缓存风险—收益模型）、执行层优化与实验设计。 |
| [继续工作（进度与路线）](CONTINUE_HERE.md) | **接续与执行清单**：当前完成进度、已确认边界以及接下来的详细分步实施路线。 |
| [论文与源码对照](notes/VSAG论文问题_源码对照与实验复现.md) | VSAG 机制、2022 图重排与 KBest 对照、固定版本与源码入口。 |
| [相关工作核查](notes/重排后副本选择_热度与布局相关工作核查_2026-11-23.md) | DiskANN、Starling、RED-ANNS、GoVector、AiSAQ、SymphonyQG 等贡献边界。 |
| [文档导航](notes/README.md) | 当前主线、论文精读与归档的分类入口。 |
| [项目结构与工程说明](notes/项目结构与工程说明.md) | **`research` 分支工程指南**：目录文件说明、后续重点改造文件及 `main` 安全同步规范。 |

## 当前进度摘要

- **已完成**：
  - 文献与源码调研、定题研究方案确定（见 [定题研究方案](notes/HGraph重排与副本选择_定题研究方案.md)）。
  - **VSAG v0.15.0** 已在原生 Ubuntu 24.04 构建并跑通原版 `HNSW`、`HGraph/SQ8` 功能示例（见 [VSAG 说明](experiments/vsag/README.md)）。
  - 早期 `hnswlib` 预取冒烟实验已整理归档至 [hnswlib_prefetch_2026-11-09](experiments/archive/hnswlib_prefetch_2026-11-09/)，并清理了对应生成缓存。
- **下一步重点**：
  - 在 `experiments/vendor/vsag`（v0.15.0）的 `HGraph/SQ8` 上搭建批量评测基线（SIFT1M / 100K 子集）；
  - **前置验证 PRS 负收益机理**：补齐最小前缀 PRS 开关，结合 `perf stat`、分桶展开耗时（命中副本 vs 回退主编码）与模拟 LRU 轨迹回放，实证 SIFT1M 上负收益由“副本抢占 L3 缓存”导致；
  - 接入主存储图重排，并依次实现与对比 **M1 → M2 → M3** 及执行层读序重排（C）。

## 项目结构

| 路径 | 用途 |
| --- | --- |
| [experiments/](experiments/README.md) | 实验入口：`vsag/`（主线构建与评测）、`vendor/`（上游源码）、`archive/`（已归档的早期 `hnswlib` 实验）。 |
| [环境与运行指南](experiments/环境与运行指南.md) | 原生 Ubuntu 依赖、VSAG 构建、运行与迁移步骤。 |
| [notes/](notes/README.md) | 定题方案、相关工作核查与论文精读。 |
| [notes/archive/](notes/archive/README.md) | 动态图等非主线选题、早期环境交接与学习记录。 |
| [papers/](papers/README.md) | 论文原文与版本目录。 |
| [thesis_documents/](thesis_documents/) | 任务书、开题报告等毕业论文文档。 |
| [notices/](notices/)、[templates/](templates/)、[reference_materials/](reference_materials/) | 学校要求与参考材料。 |
| `tmp/` | 论文文本、`vsag-prs-history` 等历史源码参考快照，不参与当前编译。 |

Windows 工作目录为 `G:/hnsw`；原生 Ubuntu 路径为 `/home/hualuck7/Desktop/HNSW`（以实际检出位置为准）。正式计时统一在原生 Ubuntu 上执行，WSL 仅用于开发与流程检查。

`experiments/vendor/` 及 `tmp/` 由 `.gitignore` 忽略，单纯检出仓库不会包含上游源码与依赖，新环境需按 [环境与运行指南](experiments/环境与运行指南.md) 准备。
