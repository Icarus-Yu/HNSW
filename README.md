# 图重排与邻居编码副本选择

更新：2026-11-24。

当前研究方向已确定：以本地 VSAG HGraph 为基础，先重排主编码，再在数量与字节预算内选择哪些节点拥有整组邻居编码副本。重点验证剩余读取成本能否在访问热度之外帮助分配副本预算。具体评分、收益和新颖性仍待验证。

## 从这里开始

| 入口 | 内容 |
| --- | --- |
| [当前研究方案](notes/HGraph重排与邻居副本_研究思路.md) | 副本选择、评分、实验对照、可选读取顺序与成本模型。 |
| [相关工作核查](notes/重排后副本选择_热度与布局相关工作核查_2026-11-23.md) | DiskANN、Starling、RED-ANNS、GoVector、AiSAQ 等证据与贡献边界。 |
| [文档导航](notes/README.md) | 当前主线、论文精读与归档的分类入口。 |
| [论文与源码对照](notes/VSAG论文问题_源码对照与实验复现.md) | VSAG 机制、固定版本、已有实验及结果位置。 |
| [继续工作](CONTINUE_HERE.md) | 已确认决定、当前状态和下一步。 |

## 已完成与尚未完成

- hnswlib：20,000 条合成向量、300 条查询、三个搜索参数档；两个预取实验版与原版 top-10 集合核对一致，已测小实验没有观察到加速。
- VSAG v0.15.0：原生 Ubuntu 已构建并运行原版 HNSW、HGraph/SQ8 示例；后者为 10,000 条向量、单条查询，是功能检查，未测正式 Recall–QPS 曲线。
- 当前的重排、HGraph 邻域副本选择及收益模型尚未实现或实测。热度缓存与复制已有先例，不能直接当成创新。

原生 Ubuntu 结果见 [既有 hnswlib 结果](experiments/results_ubuntu_2026-11-09/)，WSL 结果见 [独立归档](experiments/results_wsl_2026-11-09/)；VSAG 输出见 [运行与结果说明](experiments/vsag/README.md)。

## 项目结构

| 路径 | 用途 |
| --- | --- |
| [notes/](notes/README.md) | 当前研究、相关工作和必要的论文精读。 |
| [notes/archive/](notes/archive/README.md) | 动态图等其它方向、早期环境与完整学习历史。 |
| [papers/](papers/README.md) | 论文原文与版本目录。归档论文仍可作为相关工作证据。 |
| [experiments/](experiments/README.md) | 既有实验代码、运行入口与结果。 |
| [环境与运行指南](experiments/环境与运行指南.md) | 既有实验的 Ubuntu 依赖、运行和迁移步骤。 |
| [thesis_documents/](thesis_documents/) | 任务书、开题报告模板。 |
| [notices/](notices/)、[templates/](templates/)、[reference_materials/](reference_materials/) | 学校要求与参考材料。 |
| `tmp/` | 论文文本、源码快照等临时材料，不作为当前入口。 |

Windows 工作目录为 `G:/hnsw`；此前原生 Ubuntu 路径为 `/home/hualuck7/Desktop/HNSW`，以实际检出位置为准。正式计时优先原生 Ubuntu，WSL 用于开发和流程检查。

`experiments/vendor/`、`build/`、`data/` 及 `tmp/` 被 Git 忽略，单纯检出不会恢复全部依赖。迁移前检查工作区与结果是否完整。历史结果分目录保留，运行前注意脚本可能覆盖 `experiments/results/`。
