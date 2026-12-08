#!/usr/bin/env python3
"""Step 3 verification: KBest MST graph reordering consistency & serialized cache round-trip."""

from __future__ import annotations

import argparse
import csv
import json
import os
from pathlib import Path
import struct
import subprocess


ROOT = Path(__file__).resolve().parents[2]
VSAG_DIR = Path(__file__).resolve().parent
BUILD_VSAG = ROOT / "experiments/build/vsag"
BINARY = BUILD_VSAG / "bench_hgraph"


def read_ids(path: Path) -> list[int]:
    raw = path.read_bytes()
    count = len(raw) // 8
    return list(struct.unpack(f"<{count}q", raw))


def run_case(
    dataset_name: str,
    label: str,
    base_path: Path,
    query_path: Path,
    gt_path: Path,
    load_index_path: Path,
    save_index_path: Path | None,
    reorder_mode: str,
    ef_list: str,
    out_dir: Path,
) -> dict:
    case_dir = out_dir / label
    case_dir.mkdir(parents=True, exist_ok=True)
    csv_path = case_dir / "bench.csv"
    summary_path = case_dir / "build_summary.json"
    ids_dir = case_dir / "ids"

    env = dict(os.environ, OMP_NUM_THREADS="1", OPENBLAS_NUM_THREADS="1")
    lib_dir = str(BUILD_VSAG / "src")
    env["LD_LIBRARY_PATH"] = f"{lib_dir}:{env['LD_LIBRARY_PATH']}" if env.get("LD_LIBRARY_PATH") else lib_dir

    cmd = [
        "taskset", "-c", "2",
        str(BINARY),
        "--mode", "fvecs",
        "--dataset-name", dataset_name,
        "--variant", label,
        "--quantization", "sq8",
        "--n", "0",
        "--nq", "0",
        "--max-degree", "32",
        "--ef-construction", "200",
        "--ef-list", ef_list,
        "--repeats", "1",
        "--warmup", "1",
        "--reorder-mode", reorder_mode,
        "--base", str(base_path),
        "--query", str(query_path),
        "--gt", str(gt_path),
        "--load-index", str(load_index_path),
        "--save-ids-dir", str(ids_dir),
        "--csv-out", str(csv_path),
        "--summary-json", str(summary_path),
    ]
    if save_index_path is not None:
        cmd.extend(["--save-index", str(save_index_path)])

    proc = subprocess.run(cmd, env=env, text=True, capture_output=True, check=True)
    (case_dir / "stderr.log").write_text(proc.stderr, encoding="utf-8")

    with csv_path.open("r", encoding="utf-8", newline="") as f:
        rows = list(csv.DictReader(f))
    summary = json.loads(summary_path.read_text(encoding="utf-8"))
    ids_by_ef = {}
    for row in rows:
        ef = int(row["ef_search"])
        ids_by_ef[ef] = read_ids(ids_dir / f"{label}_ef{ef}.ids")
    return {
        "label": label,
        "rows": {int(r["ef_search"]): r for r in rows},
        "summary": summary,
        "ids_by_ef": ids_by_ef,
    }


def main() -> None:
    p = argparse.ArgumentParser(description="Verify Step 3 graph reordering consistency")
    p.add_argument("--dataset", choices=["sift100k", "sift1m"], default="sift100k")
    p.add_argument("--ef-list", default="32,100,256")
    p.add_argument("--modes", default="mst,mst_dfs,rcm")
    p.add_argument("--repeats", type=int, default=3)
    args = p.parse_args()

    data_dir = ROOT / "experiments/data/sift1m"
    if args.dataset == "sift100k":
        base_path = data_dir / "sift_100k_base.fvecs"
        query_path = data_dir / "sift_query_test_9000.fvecs"
        gt_path = data_dir / "sift_100k_gt_test_9000.ivecs"
        orig_index_path = data_dir / "sift100k_sq8_m32_efc200.vsag"
        stem = "sift100k_sq8_m32_efc200"
    else:
        base_path = data_dir / "sift_base.fvecs"
        query_path = data_dir / "sift_query_test_9000.fvecs"
        gt_path = data_dir / "sift_gt_test_9000.ivecs"
        orig_index_path = data_dir / "sift1m_sq8_m32_efc200.vsag"
        stem = "sift1m_sq8_m32_efc200"

    out_dir = VSAG_DIR / "results/local_7735h" / f"step3_reorder_verify_{args.dataset}"
    efs = [int(x) for x in args.ef_list.split(",") if x.strip()]
    modes = [m.strip() for m in args.modes.split(",") if m.strip()]

    print(f"[verify] Running {args.dataset} baseline (none)...", flush=True)
    ref = run_case(
        args.dataset, "orig_none", base_path, query_path, gt_path,
        orig_index_path, None, "none", args.ef_list, out_dir,
    )

    all_runs = [ref]
    for mode in modes:
        cache_path = data_dir / f"{stem}_{mode}.vsag"
        print(f"[verify] Running {args.dataset} reorder={mode} + saving {cache_path.name}...", flush=True)
        mem_run = run_case(
            args.dataset, f"{mode}_mem", base_path, query_path, gt_path,
            orig_index_path, cache_path, mode, args.ef_list, out_dir,
        )
        print(f"[verify] Reloading {cache_path.name}...", flush=True)
        disk_run = run_case(
            args.dataset, f"{mode}_disk", base_path, query_path, gt_path,
            cache_path, None, "none", args.ef_list, out_dir,
        )
        all_runs.extend([mem_run, disk_run])

        rstats = mem_run["summary"].get("reorder_stats", {})
        if rstats:
            before = rstats.get("before", {})
            after = rstats.get("after", {})
            print(
                f"\n=== Layout Summary ({mode}) ===\n"
                f"nodes={rstats.get('num_nodes')} | unique_edges={rstats.get('num_unique_edges')} | "
                f"components={rstats.get('num_components')} | "
                f"algo_s={rstats.get('mst_seconds', 0):.3f} | remap_s={rstats.get('remap_seconds', 0):.3f}\n"
                f"mean_id_gap:   {before.get('mean_id_gap', 0):.1f} -> {after.get('mean_id_gap', 0):.1f}\n"
                f"mean_byte_gap: {before.get('mean_byte_gap', 0):.1f} -> {after.get('mean_byte_gap', 0):.1f}\n"
                f"jump >64B:     {before.get('frac_jump_gt_64', 0)*100:.2f}% -> {after.get('frac_jump_gt_64', 0)*100:.2f}%\n"
                f"jump >512B:    {before.get('frac_jump_gt_512', 0)*100:.2f}% -> {after.get('frac_jump_gt_512', 0)*100:.2f}%\n"
                f"jump >4096B:   {before.get('frac_jump_gt_4096', 0)*100:.2f}% -> {after.get('frac_jump_gt_4096', 0)*100:.2f}%"
            )

    print("\n=== Step 3 Consistency & QPS Report ===")
    all_ok = True
    for ef in efs:
        r_ref = ref["rows"][ef]
        ids_ref = ref["ids_by_ef"][ef]
        dist_ref = float(r_ref["mean_dist_cmp"])
        hops_ref = float(r_ref["mean_hops"])
        rec_ref = float(r_ref["recall_at_k"])
        for cand in all_runs:
            row = cand["rows"][ef]
            ids = cand["ids_by_ef"][ef]
            id_eq = (ids == ids_ref)
            dist_eq = abs(float(row["mean_dist_cmp"]) - dist_ref) < 1e-9
            hops_eq = abs(float(row["mean_hops"]) - hops_ref) < 1e-9
            rec_eq = abs(float(row["recall_at_k"]) - rec_ref) < 1e-9
            ok = id_eq and dist_eq and hops_eq and rec_eq
            all_ok = all_ok and ok
            print(
                f"ef={ef:>3} | {cand['label']:14s} | recall={float(row['recall_at_k']):.6f} | "
                f"dist_cmp={float(row['mean_dist_cmp']):7.2f} | hops={float(row['mean_hops']):6.2f} | "
                f"QPS={float(row['qps']):7.1f} | ids_eq={id_eq} | dist_eq={dist_eq}"
            )

    if not all_ok:
        raise SystemExit("Step 3 Consistency check FAILED!")
    print(f"\nALL CHECKS PASSED (100% identical top-10 IDs, Recall@10, dist_cmp, hops). Output: {out_dir}")


if __name__ == "__main__":
    main()
