#!/usr/bin/env python3
"""Step 2.1 verification: prefix PRS toggle correctness & 100% top-10 / dist_cmp consistency."""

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
    base_path: Path,
    query_path: Path,
    gt_path: Path,
    index_path: Path,
    ef: int,
    mode: str,
    delta: float,
    align: int,
    out_dir: Path,
) -> dict:
    label = f"{mode}_d{delta}_a{align}"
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
        "--ef-list", str(ef),
        "--repeats", "1",
        "--warmup", "1",
        "--replica-mode", mode,
        "--replica-delta", str(delta),
        "--replica-align", str(align),
        "--base", str(base_path),
        "--query", str(query_path),
        "--gt", str(gt_path),
        "--load-index", str(index_path),
        "--save-ids-dir", str(ids_dir),
        "--csv-out", str(csv_path),
        "--summary-json", str(summary_path),
    ]
    proc = subprocess.run(cmd, env=env, text=True, capture_output=True, check=True)
    (case_dir / "stderr.log").write_text(proc.stderr, encoding="utf-8")

    with csv_path.open("r", encoding="utf-8", newline="") as f:
        row = list(csv.DictReader(f))[0]
    summary = json.loads(summary_path.read_text(encoding="utf-8"))
    ids = read_ids(ids_dir / f"{label}_ef{ef}.ids")
    return {
        "label": label,
        "mode": mode,
        "delta": delta,
        "align": align,
        "row": row,
        "replica_stats": summary.get("replica_stats", {}),
        "ids": ids,
    }


def main() -> None:
    p = argparse.ArgumentParser(description="Verify Step 2.1 prefix PRS consistency")
    p.add_argument("--dataset", choices=["sift100k", "sift1m"], default="sift100k")
    p.add_argument("--ef", type=int, default=100)
    args = p.parse_args()

    data_dir = ROOT / "experiments/data/sift1m"
    if args.dataset == "sift100k":
        base_path = data_dir / "sift_100k_base.fvecs"
        query_path = data_dir / "sift_query_test_9000.fvecs"
        gt_path = data_dir / "sift_100k_gt_test_9000.ivecs"
        index_path = data_dir / "sift100k_sq8_m32_efc200.vsag"
    else:
        base_path = data_dir / "sift_base.fvecs"
        query_path = data_dir / "sift_query_test_9000.fvecs"
        gt_path = data_dir / "sift_gt_test_9000.ivecs"
        index_path = data_dir / "sift1m_sq8_m32_efc200.vsag"

    out_dir = VSAG_DIR / "results/local_7735h" / f"step2_1_consistency_{args.dataset}_ef{args.ef}"
    cases = [
        ("none", 0.0, 64),
        ("prefix", 0.1, 64),
        ("prefix", 0.2, 64),
        ("prefix", 0.5, 64),
        ("prefix", 1.0, 64),
        ("prefix", 0.2, 512),
    ]

    results = []
    for mode, delta, align in cases:
        print(f"[verify] Running {args.dataset} ef={args.ef} mode={mode} delta={delta} align={align}", flush=True)
        results.append(run_case(args.dataset, base_path, query_path, gt_path, index_path, args.ef, mode, delta, align, out_dir))

    ref = results[0]
    ref_ids = ref["ids"]
    ref_dist_cmp = float(ref["row"]["mean_dist_cmp"])
    ref_hops = float(ref["row"]["mean_hops"])
    ref_recall = float(ref["row"]["recall_at_k"])

    print("\n=== Step 2.1 Consistency Report ===")
    all_ok = True
    for r in results:
        row = r["row"]
        rs = r["replica_stats"]
        id_match = (r["ids"] == ref_ids)
        dist_match = abs(float(row["mean_dist_cmp"]) - ref_dist_cmp) < 1e-9
        hops_match = abs(float(row["mean_hops"]) - ref_hops) < 1e-9
        recall_match = abs(float(row["recall_at_k"]) - ref_recall) < 1e-9
        ok = id_match and dist_match and hops_match and recall_match
        all_ok = all_ok and ok
        print(
            f"{r['label']:18s} | sel={rs.get('replica_num_selected', 0):>7} | "
            f"bytes={rs.get('replica_bytes', 0):>10} | "
            f"hits={float(row['mean_replica_hits']):6.1f} | "
            f"fall={float(row['mean_replica_fallbacks']):6.1f} | "
            f"QPS={float(row['qps']):7.1f} | "
            f"ids_eq={id_match} | dist_cmp_eq={dist_match}"
        )

    if not all_ok:
        raise SystemExit("Consistency check FAILED!")
    print(f"\nALL CHECKS PASSED (100% identical top-10 IDs, Recall@10, dist_cmp, hops). Output: {out_dir}")


if __name__ == "__main__":
    main()
