#!/usr/bin/env python3
"""Step 4 consistency check across all baseline, M1, and M2 replica selection modes."""

from __future__ import annotations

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
DATA_DIR = ROOT / "experiments/data/sift1m"


def read_ids(path: Path) -> list[int]:
    raw = path.read_bytes()
    return list(struct.unpack(f"<{len(raw) // 8}q", raw))


def main() -> None:
    env = dict(os.environ, OMP_NUM_THREADS="1", OPENBLAS_NUM_THREADS="1")
    lib_dir = str(BUILD_VSAG / "src")
    env["LD_LIBRARY_PATH"] = f"{lib_dir}:{env['LD_LIBRARY_PATH']}" if env.get("LD_LIBRARY_PATH") else lib_dir

    out_dir = VSAG_DIR / "results/local_7735h/step4_consistency_sift100k_mst_dfs"
    out_dir.mkdir(parents=True, exist_ok=True)
    score_dir = DATA_DIR / "scores_sift100k_mst_dfs_ef100"
    budget_8m = 8 * 1024 * 1024

    cases = [
        ("none", ["--replica-mode", "none"]),
        ("prefix_8m", ["--replica-mode", "prefix", "--replica-budget-bytes", str(budget_8m)]),
        ("random_8m", ["--replica-mode", "random", "--replica-budget-bytes", str(budget_8m), "--replica-seed", "20261208"]),
        ("m1_T0_8m", ["--replica-mode", "m1", "--replica-threshold", "0", "--replica-budget-bytes", str(budget_8m)]),
        ("m1_T512_8m", ["--replica-mode", "m1", "--replica-threshold", "512", "--replica-budget-bytes", str(budget_8m)]),
        ("m1_T4096_8m", ["--replica-mode", "m1", "--replica-threshold", "4096", "--replica-budget-bytes", str(budget_8m)]),
        ("m1_low_8m", ["--replica-mode", "m1_low", "--replica-threshold", "4096", "--replica-budget-bytes", str(budget_8m)]),
        ("freq_8m", ["--replica-mode", "freq_file", "--replica-freq-file", str(score_dir / "sample_freq.bin"), "--replica-budget-bytes", str(budget_8m)]),
        ("m2_T0_8m", ["--replica-mode", "score_file", "--replica-score-file", str(score_dir / "m2_T0.bin"), "--replica-budget-bytes", str(budget_8m)]),
        ("m2_T512_8m", ["--replica-mode", "score_file", "--replica-score-file", str(score_dir / "m2_T512.bin"), "--replica-budget-bytes", str(budget_8m)]),
        ("m2_T4096_8m", ["--replica-mode", "score_file", "--replica-score-file", str(score_dir / "m2_T4096.bin"), "--replica-budget-bytes", str(budget_8m)]),
        ("rmatch_m2_8m", ["--replica-mode", "random_matched", "--replica-ref-mode", "score_file", "--replica-score-file", str(score_dir / "m2_T4096.bin"), "--replica-budget-bytes", str(budget_8m), "--replica-seed", "20261208"]),
        ("m3_greedy_8m", ["--replica-mode", "score_file", "--replica-score-file", str(score_dir / "m3_greedy.bin"), "--replica-budget-bytes", str(budget_8m)]),
        ("m3_iso_8m", ["--replica-mode", "score_file", "--replica-score-file", str(score_dir / "m3_iso_density.bin"), "--replica-budget-bytes", str(budget_8m)]),
        ("m3_8m", ["--replica-mode", "mask_file", "--replica-mask-file", str(score_dir / "m3_8m.mask"), "--replica-budget-bytes", str(budget_8m)]),
    ]

    results = []
    for label, extra in cases:
        cdir = out_dir / label
        cdir.mkdir(parents=True, exist_ok=True)
        csv_path = cdir / "bench.csv"
        sum_path = cdir / "summary.json"
        ids_dir = cdir / "ids"
        cmd = [
            "taskset", "-c", "2",
            str(BINARY),
            "--mode", "fvecs",
            "--dataset-name", "sift100k",
            "--variant", label,
            "--quantization", "sq8",
            "--n", "0", "--nq", "0",
            "--max-degree", "32", "--ef-construction", "200",
            "--ef-list", "100",
            "--repeats", "1", "--warmup", "1",
            "--base", str(DATA_DIR / "sift_100k_base.fvecs"),
            "--query", str(DATA_DIR / "sift_query_test_9000.fvecs"),
            "--gt", str(DATA_DIR / "sift_100k_gt_test_9000.ivecs"),
            "--load-index", str(DATA_DIR / "sift100k_sq8_m32_efc200_mst_dfs.vsag"),
            "--save-ids-dir", str(ids_dir),
            "--csv-out", str(csv_path),
            "--summary-json", str(sum_path),
        ] + extra
        proc = subprocess.run(cmd, env=env, text=True, capture_output=True, check=True)
        (cdir / "stderr.log").write_text(proc.stderr, encoding="utf-8")
        with csv_path.open("r", encoding="utf-8", newline="") as f:
            row = list(csv.DictReader(f))[0]
        summary = json.loads(sum_path.read_text(encoding="utf-8"))
        results.append({
            "label": label,
            "row": row,
            "stats": summary.get("replica_stats", {}),
            "ids": read_ids(ids_dir / f"{label}_ef100.ids"),
        })

    ref = results[0]
    ref_ids = ref["ids"]
    ref_dist = float(ref["row"]["mean_dist_cmp"])
    ref_hops = float(ref["row"]["mean_hops"])
    ref_rec = float(ref["row"]["recall_at_k"])

    all_ok = True
    for r in results:
        row = r["row"]
        st = r["stats"]
        id_eq = (r["ids"] == ref_ids)
        dist_eq = abs(float(row["mean_dist_cmp"]) - ref_dist) < 1e-9
        hops_eq = abs(float(row["mean_hops"]) - ref_hops) < 1e-9
        rec_eq = abs(float(row["recall_at_k"]) - ref_rec) < 1e-9
        all_ok = all_ok and id_eq and dist_eq and hops_eq and rec_eq
        print(
            f"{r['label']:15s} | sel={st.get('replica_num_selected', 0):>6} | "
            f"bytes={st.get('replica_bytes', 0):>9} | hits={float(row['mean_replica_hits']):5.1f} | "
            f"fall={float(row['mean_replica_fallbacks']):5.1f} | QPS={float(row['qps']):7.1f} | "
            f"ids_eq={id_eq} | dist_eq={dist_eq}"
        )

    if not all_ok:
        raise SystemExit("Step 4 consistency check FAILED!")
    print("\nALL STEP 4 MODES PASSED 100% CONSISTENCY!")


if __name__ == "__main__":
    main()
