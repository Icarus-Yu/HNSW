# 核心论文目录（`research` 分支精简版）

更新：2026-12-01。本分支仅保留核心主线论文与直接相关的 2022 图重排论文；其余相关论文与归档 PDF 保留在 `main` 分支。

| 目录 | 数量 | 定位 |
| --- | --- | --- |
| [core](core/) | 2 | VSAG 主线与 KBest 方法参考 |
| [related](related/) | 1 | 2022 图重排基础文献 |

## 保留论文清单

| 编号 | 本地论文 | 本地版本 | 用途 |
| --- | --- | --- | --- |
| C5 | [VSAG: An Optimized Search Framework for Graph-based Approximate Nearest Neighbor Search](core/2025_VSAG_Optimized_Search_Framework_for_Graph_Based_ANNS_PVLDB.pdf) | PVLDB 18(12), 2025 正式版，14 页 | 主线：§3、算法 1、§4.2、§6.4；对应实际搜索和存储代码 |
| C2 | [KBest: Efficient Vector Search on Kunpeng CPU](core/2026_KBest_Efficient_Vector_Search_on_Kunpeng_CPU_arxiv2508.03016v2.pdf) | arXiv:2508.03016v2，2025-08-07，10 页 | 方法来源：§3.1 硬件适配、§3.2 通用方法（MST 重排） |
| C1 | [Graph Reordering for Cache-Efficient Near Neighbor Search](related/2022_Graph_Reordering_for_Cache_Efficient_Near_Neighbor_Search.pdf) | NeurIPS 2022 正式版，13 页 | 布局基础：图重排算法（Gorder/Corder/Porder/RCM）与缓存局部性依据 |

> 注：完整文献元数据见 [catalog.json](catalog.json)，核心讨论与方案设计见 [定题研究方案](../notes/HGraph重排与副本选择_定题研究方案.md) 及 [源码对照与实验复现](../notes/VSAG论文问题_源码对照与实验复现.md)。
