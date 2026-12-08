#!/usr/bin/env python3
"""Step 3 evaluation: 5-repeat Recall@10-QPS curves + 16 MiB LRU replay across reorder modes."""

from __future__ import annotations

import argparse
import csv
import os
from pathlib import Path
import statistics
import subprocess


ROOT = Path(__file__).resolve().parents[2]
VSAG_DIR = Path(__file__).resolve().parent
BUILD_VSAG = ROOT / "experiments/build/vsag"
BENCH_BIN = BUILD_VSAG / "bench_hgraph"
REPLAY_BIN = BUILD_VSAG / "replay_lru"


def make_env() -> dict[str, str]:
    env = dict(os.environ, OMP_NUM_THREADS="1", OPENBLAS_NUM_THREADS="1")
    lib_dir = str(BUILD_VSAG / "src")
    env["LD_LIBRARY_PATH"] = f"{lib_dir}:{env['LD_LIBRARY_PATH']}" if env.get("LD_LIBRARY_PATH") else lib_dir
    return env


def run_bench_5rep(
    dataset_name: str,
    mode_label: str,
    base_path: Path,
    query_path: Path,
    gt_path: Path,
    index_path: Path,
    ef_list: str,
    repeats: int,
    out_dir: Path,
    env: dict[str, str],
) -> list[dict]:
    case_dir = out_dir / mode_label
    case_dir.mkdir(parents=True, exist_ok=True)
    csv_path = case_dir / "bench.csv"
    summary_path = case_dir / "summary.json"
    cmd = [
        "taskset", "-c", "2",
        str(BENCH_BIN),
        "--mode", "fvecs",
        "--dataset-name", dataset_name,
        "--variant", mode_label,
        "--quantization", "sq8",
        "--n", "0",
        "--nq", "0",
        "--max-degree", "32",
        "--ef-construction", "200",
        "--ef-list", ef_list,
        "--repeats", str(repeats),
        "--warmup", "1",
        "--reorder-mode", "none",
        "--base", str(base_path),
        "--query", str(query_path),
        "--gt", str(gt_path),
        "--load-index", str(index_path),
        "--csv-out", str(csv_path),
        "--summary-json", str(summary_path),
    ]
    proc = subprocess.run(cmd, env=env, text=True, capture_output=True, check=True)
    (case_dir / "bench.stderr.log").write_text(proc.stderr, encoding="utf-8")
    with csv_path.open("r", encoding="utf-8", newline="") as f:
        rows = list(csv.DictReader(f))
    by_ef: dict[int, list[dict]] = {}
    for r in rows:
        by_ef.setdefault(int(r["ef_search"]), []).append(r)
    summary_rows = []
    for ef, grp in sorted(by_ef.items()):
        summary_rows.append({
            "dataset": dataset_name,
            "mode": mode_label,
            "ef_search": ef,
            "recall_at_10": statistics.median(float(x["recall_at_k"]) for x in grp),
            "median_qps": statistics.median(float(x["qps"]) for x in grp),
            "median_mean_us": statistics.median(float(x["mean_us"]) for x in grp),
            "median_p95_us": statistics.median(float(x["p95_us"]) for x in grp),
            "mean_dist_cmp": statistics.median(float(x["mean_dist_cmp"]) for x in grp),
        })
    return summary_rows


def run_lru_replay(
    dataset_name: str,
    mode_label: str,
    base_path: Path,
    query_path: Path,
    gt_path: Path,
    index_path: Path,
    trace_ef: int,
    out_dir: Path,
    env: dict[str, str],
) -> dict:
    case_dir = out_dir / mode_label
    case_dir.mkdir(parents=True, exist_ok=True)
    trace_prefix = case_dir / f"trace_{dataset_name}_ef{trace_ef}"
    trace_cmd = [
        "taskset", "-c", "2",
        str(BENCH_BIN),
        "--mode", "fvecs",
        "--dataset-name", dataset_name,
        "--variant", mode_label,
        "--quantization", "sq8",
        "--n", "0",
        "--nq", "0",
        "--max-degree", "32",
        "--ef-construction", "200",
        "--ef-list", str(trace_ef),
        "--base", str(base_path),
        "--query", str(query_path),
        "--gt", str(gt_path),
        "--load-index", str(index_path),
        "--trace-out", str(trace_prefix),
    ]
    proc = subprocess.run(trace_cmd, env=env, text=True, capture_output=True, check=True)
    (case_dir / "trace.stderr.log").write_text(proc.stderr, encoding="utf-8")

    lru_csv = case_dir / "lru_16mib.csv"
    replay_cmd = [
        "taskset", "-c", "2",
        str(REPLAY_BIN),
        "--trace-prefix", str(trace_prefix),
        "--deltas", "0",
        "--cache-mibs", "16",
        "--ways", "16",
        "--include-graph", "1",
        "--csv-out", str(lru_csv),
    ]
    rproc = subprocess.run(replay_cmd, env=env, text=True, capture_output=True, check=True)
    (case_dir / "replay.stdout.log").write_text(rproc.stdout, encoding="utf-8")

    # Clean up large temporary trace files after replay to save disk space.
    for suffix in (".layout.bin", ".trace.bin"):
        p = Path(str(trace_prefix) + suffix)
        if p.exists():
            p.unlink()

    with lru_csv.open("r", encoding="utf-8", newline="") as f:
        row = list(csv.DictReader(f))[0]
    row["mode_label"] = mode_label
    return row


def main() -> None:
    p = argparse.ArgumentParser(description="Evaluate Step 3 reordering modes (5-rep QPS + 16 MiB LRU)")
    p.add_argument("--dataset", choices=["sift100k", "sift1m"], default="sift100k")
    p.add_argument("--ef-list", default="32,64,100,128,256")
    p.add_argument("--trace-ef", type=int, default=100)
    p.add_argument("--repeats", type=int, default=5)
    p.add_argument("--modes", default="orig_none,mst,mst_dfs,rcm")
    args = p.parse_args()

    data_dir = ROOT / "experiments/data/sift1m"
    if args.dataset == "sift100k":
        base_path = data_dir / "sift_100k_base.fvecs"
        query_path = data_dir / "sift_query_test_9000.fvecs"
        gt_path = data_dir / "sift_100k_gt_test_9000.ivecs"
        stem = "sift100k_sq8_m32_efc200"
    else:
        base_path = data_dir / "sift_base.fvecs"
        query_path = data_dir / "sift_query_test_9000.fvecs"
        gt_path = data_dir / "sift_gt_test_9000.ivecs"
        stem = "sift1m_sq8_m32_efc200"

    index_map = {
        "orig_none": data_dir / f"{stem}.vsag",
        "mst": data_dir / f"{stem}_mst.vsag",
        "mst_dfs": data_dir / f"{stem}_mst_dfs.vsag",
        "rcm": data_dir / f"{stem}_rcm.vsag",
    }

    out_dir = VSAG_DIR / "results/local_7735h" / f"step3_reorder_eval_{args.dataset}"
    out_dir.mkdir(parents=True, exist_ok=True)
    env = make_env()

    modes = [m.strip() for m in args.modes.split(",") if m.strip()]
    all_qps_rows: list[dict] = []
    all_lru_rows: list[dict] = []

    for mode_label in modes:
        idx_path = index_map[mode_label]
        print(f"[eval] {args.dataset} mode={mode_label}: 5-rep QPS...", flush=True)
        all_qps_rows.extend(
            run_bench_5rep(
                args.dataset, mode_label, base_path, query_path, gt_path,
                idx_path, args.ef_list, args.repeats, out_dir, env,
            )
        )
        print(f"[eval] {args.dataset} mode={mode_label}: 16 MiB LRU replay (ef={args.trace_ef})...", flush=True)
        all_lru_rows.append(
            run_lru_replay(
                args.dataset, mode_label, base_path, query_path, gt_path,
                idx_path, args.trace_ef, out_dir, env,
            )
        )

    qps_summary_csv = out_dir / "qps_summary.csv"
    with qps_summary_csv.open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(all_qps_rows[0].keys()))
        w.writeheader()
        w.writerows(all_qps_rows)

    lru_summary_csv = out_dir / "lru_summary.csv"
    with lru_summary_csv.open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(all_lru_rows[0].keys()))
        w.writeheader()
        w.writerows(all_lru_rows)

    print(f"\n=== {args.dataset} 5-Repeat Median QPS ===")
    base_ef100 = next(r["median_qps"] for r in all_qps_rows if r["mode"] == "orig_none" and r["ef_search"] == 100)
    for r in all_qps_rows:
        delta_pct = (r["median_qps"] / base_ef100 - 1.0) * 100.0 if r["ef_search"] == 100 else 0.0
        extra = f" ({delta_pct:+.2f}% vs orig@ef100)" if r["ef_search"] == 100 else ""
        print(
            f"ef={r['ef_search']:>3} | {r['mode']:10s} | recall={r['recall_at_10']:.6f} | "
            f"QPS={r['median_qps']:8.1f} | mean_us={r['median_mean_us']:6.2f} | p95_us={r['median_p95_us']:6.2f}{extra}"
        )

    print(f"\n=== {args.dataset} 16 MiB LRU Replay (ef={args.trace_ef}) ===")
    for r in all_lru_rows:
        print(
            f"{r['mode_label']:10s} | main_hit_rate={float(r['main_hit_rate'])*100:6.2f}% | "
            f"main_acc={int(r['main_accesses']):>10} | main_miss={int(r['main_misses']):>9} | "
            f"graph_miss={int(r['graph_misses']):>9}"
        )


if __name__ == "__main__":
    main()
