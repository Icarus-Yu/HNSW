# 实验目录说明

当前研究主线为 **VSAG v0.15.0 HGraph 上的图重排与预算约束邻居副本选择**，研究方案见 [定题研究方案](../notes/HGraph重排与副本选择_定题研究方案.md)，环境配置见 [环境与运行指南](环境与运行指南.md)，接续说明见 [CONTINUE_HERE.md](../CONTINUE_HERE.md)。

## 目录结构

| 路径 | 内容 |
| --- | --- |
| [vsag/](vsag/) | **当前主线实验入口**：VSAG v0.15.0 构建脚本、示例与后续 HGraph 评测/消融代码 |
| `vendor/vsag/` | VSAG v0.15.0 上游源码（已通过 [vsag/build.sh](vsag/build.sh) 在原生 Ubuntu 编通） |
| `vendor/hnswlib/` | hnswlib v0.8.0 上游参考源码 |
| [archive/hnswlib_prefetch_2026-11-09/](archive/hnswlib_prefetch_2026-11-09/) | 已归档的早期 hnswlib 预取冒烟实验脚本与原始 CSV/环境记录（不含生成缓存） |

> 注：`vendor/`、`tmp/` 均在 `.gitignore` 中忽略；[vsag/README.md](vsag/README.md) 记录了 VSAG 的编译与原版示例运行方式。
