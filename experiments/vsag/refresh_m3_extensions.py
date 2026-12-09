#!/usr/bin/env python3
"""Refresh M3 (multi-level eta_l2=0.22) rows on SIFT1M-Zipf and HD960-100K-Zipf, preserving l3only backup."""

from __future__ import annotations

import csv
from pathlib import Path
import subprocess

from run_step4_extensions import (
    BENCH_BIN,
    HD_DIR,
    REPLAY_BIN,
    SIFT_DIR,
    VSAG_DIR,
    make_env,
    run_bench_case,
    summarize_rows,
)


def refresh_m3(
    name: str,
    base_path: Path,
    test_q: Path,
    test_gt: Path,
    index_path: Path,
    score_dir: Path,
    out_dir: Path,
    budgets_mib: list[int],
    sweep_budget_mib: int,
    repeats: int,
) -> None:
    env = make_env(multi_thread=False)
    masks_dir = out_dir / "masks"
    masks_dir.mkdir(parents=True, exist_ok=True)

    # Load existing baseline rows from l3only backup, dropping old m3_greedy/m3_iso/m3 rows
    l3_csv = out_dir / "budget_sweep_ef100_l3only.csv"
    with l3_csv.open("r", encoding="utf-8", newline="") as f:
        existing_rows = list(csv.DictReader(f))
    kept_rows = []
    for r in existing_rows:
        if r["method"] in {"m3_greedy", "m3_iso", "m3"}:
            # Keep old m3 (l3only) explicitly labeled as m3_l3only for ablation!
            if r["method"] == "m3":
                r_copy = dict(r)
                r_copy["case"] = r["case"].replace("m3_", "m3_l3only_")
                r_copy["method"] = "m3_l3only"
                kept_rows.append(r_copy)
        else:
            kept_rows.append(r)

    new_m3_rows: list[dict] = []
    mask_specs: list[tuple[str, Path]] = []
    for mb in budgets_mib:
        b_bytes = mb * 1024 * 1024
        cases = [
            (f"m3_greedy_{mb}m", "m3_greedy",
             ["--replica-mode", "score_file", "--replica-score-file", str(score_dir / "m3_greedy.bin"),
              "--replica-budget-bytes", str(b_bytes)]),
            (f"m3_iso_{mb}m", "m3_iso",
             ["--replica-mode", "score_file", "--replica-score-file", str(score_dir / "m3_iso_density.bin"),
              "--replica-budget-bytes", str(b_bytes)]),
            (f"m3_{mb}m", "m3",
             ["--replica-mode", "mask_file", "--replica-mask-file", str(score_dir / f"m3_{mb}m.mask"),
              "--replica-budget-bytes", str(b_bytes)]),
        ]
        for label, method, extra in cases:
            print(f"[m3-ml] {name} ef=100 case={label}...", flush=True)
            mask_path = masks_dir / f"{label}.mask"
            rows, summary = run_bench_case(
                name, label, base_path, test_q, test_gt, index_path,
                "100", repeats, extra, out_dir / "budget_sweep", env,
                bucket_timing=True, mask_out=mask_path,
            )
            new_m3_rows.extend(summarize_rows(label, method, mb, rows, summary))
            mask_specs.append((label, mask_path))

    merged = kept_rows + new_m3_rows
    budget_csv = out_dir / "budget_sweep_ef100.csv"
    with budget_csv.open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(new_m3_rows[0].keys()))
        w.writeheader()
        w.writerows(merged)

    base_qps = float(next(r["median_qps"] for r in kept_rows if r["case"] == "none_0m"))
    print(f"\n=== {name} Multi-Level M3 Update (base none_0m={base_qps:.1f} QPS) ===", flush=True)
    for r in new_m3_rows:
        dp = (float(r["median_qps"]) / base_qps - 1.0) * 100.0
        print(
            f"{r['case']:22s} | sel={r['num_selected']:>6} | MB={r['replica_bytes']/1048576:6.2f} | "
            f"hits={r['mean_replica_hits']:5.1f} | QPS={r['median_qps']:7.1f} ({dp:+6.2f}%) | "
            f"p95={r['median_p95_us']:7.1f} | hit={r['hit_ns_per_cmp']:5.1f}ns | fall={r['fallback_ns_per_cmp']:5.1f}ns",
            flush=True,
        )

    # Test-set 16 MiB LRU replay for new M3 cases
    test_trace_prefix = out_dir / f"tmp_test_{name}_m3ml_ef100"
    tcmd = [
        "taskset", "-c", "2", str(BENCH_BIN),
        "--mode", "fvecs", "--dataset-name", name,
        "--n", "0", "--nq", "0", "--max-degree", "32", "--ef-construction", "200",
        "--ef-list", "100",
        "--base", str(base_path), "--query", str(test_q), "--gt", str(test_gt),
        "--load-index", str(index_path),
        "--trace-out", str(test_trace_prefix),
    ]
    subprocess.run(tcmd, env=env, text=True, capture_output=True, check=True)
    lru_m3_csv = out_dir / "lru_16mib_ef100_m3ml.csv"
    rcmd = [
        "taskset", "-c", "2", str(REPLAY_BIN),
        "--trace-prefix", str(test_trace_prefix),
        "--deltas", "0", "--cache-mibs", "16", "--ways", "16", "--include-graph", "1",
        "--csv-out", str(lru_m3_csv),
    ]
    for lbl, mpath in mask_specs:
        rcmd.extend(["--mask-spec", f"{lbl}={mpath}"])
    subprocess.run(rcmd, env=env, text=True, capture_output=True, check=True)
    for suffix in (".layout.bin", ".trace.bin"):
        tp = Path(str(test_trace_prefix) + suffix)
        if tp.exists():
            tp.unlink()
    for mpath in masks_dir.glob("*.mask"):
        mpath.unlink()

    # Refresh ef_sweep for m3 at sweep_budget_mib
    if sweep_budget_mib > 0:
        sb = sweep_budget_mib * 1024 * 1024
        ef_csv = out_dir / f"ef_sweep_{sweep_budget_mib}m.csv"
        if ef_csv.is_file():
            with ef_csv.open("r", encoding="utf-8", newline="") as f:
                old_ef = [r for r in csv.DictReader(f) if r["method"] != "m3"]
            rows, summary = run_bench_case(
                name, f"m3_{sweep_budget_mib}m", base_path, test_q, test_gt, index_path,
                "32,64,100,128,256", repeats,
                ["--replica-mode", "mask_file", "--replica-mask-file", str(score_dir / f"m3_{sweep_budget_mib}m.mask"),
                 "--replica-budget-bytes", str(sb)],
                out_dir / "ef_sweep", env, bucket_timing=False,
            )
            new_ef = summarize_rows(f"m3_{sweep_budget_mib}m", "m3", sweep_budget_mib, rows, summary)
            with ef_csv.open("w", encoding="utf-8", newline="") as f:
                w = csv.DictWriter(f, fieldnames=list(new_ef[0].keys()))
                w.writeheader()
                w.writerows(old_ef + new_ef)


def main() -> None:
    refresh_m3(
        name="sift1m_zipf",
        base_path=SIFT_DIR / "sift_base.fvecs",
        test_q=SIFT_DIR / "sift_zipf_test_4000.fvecs",
        test_gt=SIFT_DIR / "sift_zipf_gt_test_4000.ivecs",
        index_path=SIFT_DIR / "sift1m_sq8_m32_efc200_mst_dfs.vsag",
        score_dir=SIFT_DIR / "scores_sift1m_zipf_mst_dfs_ef100",
        out_dir=VSAG_DIR / "results/local_7735h/step4_ext_sift1m_zipf",
        budgets_mib=[4, 8, 16, 32],
        sweep_budget_mib=16,
        repeats=5,
    )
    refresh_m3(
        name="hd960_zipf",
        base_path=HD_DIR / "hd960_100k_base.fvecs",
        test_q=HD_DIR / "hd960_zipf_test_3000.fvecs",
        test_gt=HD_DIR / "hd960_zipf_gt_test_3000.ivecs",
        index_path=HD_DIR / "hd960_100k_sq8_m32_efc200_mst_dfs.vsag",
        score_dir=HD_DIR / "scores_hd960_zipf_mst_dfs_ef100",
        out_dir=VSAG_DIR / "results/local_7735h/step4_ext_hd960_zipf",
        budgets_mib=[16, 32, 64, 128],
        sweep_budget_mib=64,
        repeats=5,
    )


if __name__ == "__main__":
    main()
