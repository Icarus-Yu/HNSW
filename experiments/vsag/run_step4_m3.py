#!/usr/bin/env python3
"""Step 4.3 evaluation: M3 (iterative, greedy, iso-budget, param sensitivity) on mst_dfs HGraph/SQ8."""

from __future__ import annotations

import argparse
import csv
import json
import os
from pathlib import Path
import statistics
import subprocess


ROOT = Path(__file__).resolve().parents[2]
VSAG_DIR = Path(__file__).resolve().parent
BUILD_VSAG = ROOT / "experiments/build/vsag"
BENCH_BIN = BUILD_VSAG / "bench_hgraph"
REPLAY_BIN = BUILD_VSAG / "replay_lru"
M3_BIN = BUILD_VSAG / "select_m3"
DATA_DIR = ROOT / "experiments/data/sift1m"


def make_env() -> dict[str, str]:
    env = dict(os.environ, OMP_NUM_THREADS="1", OPENBLAS_NUM_THREADS="1")
    lib_dir = str(BUILD_VSAG / "src")
    env["LD_LIBRARY_PATH"] = f"{lib_dir}:{env['LD_LIBRARY_PATH']}" if env.get("LD_LIBRARY_PATH") else lib_dir
    return env


def run_bench_case(
    dataset: str,
    label: str,
    base_path: Path,
    query_path: Path,
    gt_path: Path,
    index_path: Path,
    ef_list: str,
    repeats: int,
    extra_args: list[str],
    out_dir: Path,
    env: dict[str, str],
    bucket_timing: bool = True,
    mask_out: Path | None = None,
) -> tuple[list[dict], dict]:
    cdir = out_dir / label
    cdir.mkdir(parents=True, exist_ok=True)
    csv_path = cdir / "bench.csv"
    sum_path = cdir / "summary.json"
    cmd = [
        "taskset", "-c", "2",
        str(BENCH_BIN),
        "--mode", "fvecs",
        "--dataset-name", dataset,
        "--variant", label,
        "--quantization", "sq8",
        "--n", "0",
        "--nq", "0",
        "--max-degree", "32",
        "--ef-construction", "200",
        "--ef-list", ef_list,
        "--repeats", str(repeats),
        "--warmup", "1",
        "--base", str(base_path),
        "--query", str(query_path),
        "--gt", str(gt_path),
        "--load-index", str(index_path),
        "--csv-out", str(csv_path),
        "--summary-json", str(sum_path),
    ] + extra_args
    if bucket_timing:
        cmd.append("--bucket-timing")
    if mask_out is not None:
        cmd.extend(["--replica-export-mask", str(mask_out)])

    proc = subprocess.run(cmd, env=env, text=True, capture_output=True, check=True)
    (cdir / "stderr.log").write_text(proc.stderr, encoding="utf-8")
    with csv_path.open("r", encoding="utf-8", newline="") as f:
        rows = list(csv.DictReader(f))
    summary = json.loads(sum_path.read_text(encoding="utf-8"))
    return rows, summary


def summarize_rows(label: str, method: str, budget_mib: int, rows: list[dict], summary: dict) -> list[dict]:
    rs = summary.get("replica_stats", {})
    bt_map = {int(b["ef_search"]): b for b in summary.get("bucket_timing", [])}
    by_ef: dict[int, list[dict]] = {}
    for r in rows:
        by_ef.setdefault(int(r["ef_search"]), []).append(r)
    out = []
    for ef, grp in sorted(by_ef.items()):
        bt = bt_map.get(ef, {})
        out.append({
            "case": label,
            "method": method,
            "budget_mib": budget_mib,
            "ef_search": ef,
            "num_selected": int(rs.get("replica_num_selected", 0)),
            "replica_bytes": int(rs.get("replica_bytes", 0)),
            "recall_at_10": statistics.median(float(x["recall_at_k"]) for x in grp),
            "median_qps": statistics.median(float(x["qps"]) for x in grp),
            "median_mean_us": statistics.median(float(x["mean_us"]) for x in grp),
            "median_p95_us": statistics.median(float(x["p95_us"]) for x in grp),
            "mean_dist_cmp": statistics.median(float(x["mean_dist_cmp"]) for x in grp),
            "mean_replica_hits": statistics.median(float(x["mean_replica_hits"]) for x in grp),
            "mean_replica_fallbacks": statistics.median(float(x["mean_replica_fallbacks"]) for x in grp),
            "hit_ns_per_cmp": float(bt.get("hit_ns_per_cmp", 0.0)),
            "fallback_ns_per_cmp": float(bt.get("fallback_ns_per_cmp", 0.0)),
        })
    return out


def main() -> None:
    p = argparse.ArgumentParser(description="Run Step 4.3 M3 evaluation on mst_dfs graph")
    p.add_argument("--dataset", choices=["sift100k", "sift1m"], default="sift100k")
    p.add_argument("--repeats", type=int, default=5)
    p.add_argument("--skip-param-sweep", action="store_true")
    p.add_argument("--skip-ef-sweep", action="store_true")
    p.add_argument("--skip-lru", action="store_true")
    args = p.parse_args()

    env = make_env()
    if args.dataset == "sift100k":
        base_path = DATA_DIR / "sift_100k_base.fvecs"
        query_path = DATA_DIR / "sift_query_test_9000.fvecs"
        gt_path = DATA_DIR / "sift_100k_gt_test_9000.ivecs"
        index_path = DATA_DIR / "sift100k_sq8_m32_efc200_mst_dfs.vsag"
        trace_sample = DATA_DIR / "sample1k_sift100k_mst_dfs_ef100"
        score_dir = DATA_DIR / "scores_sift100k_mst_dfs_ef100"
        budgets_mib = [2, 4, 8, 16]
        sens_budgets = [8]
        sweep_budget_mib = 4
    else:
        base_path = DATA_DIR / "sift_base.fvecs"
        query_path = DATA_DIR / "sift_query_test_9000.fvecs"
        gt_path = DATA_DIR / "sift_gt_test_9000.ivecs"
        index_path = DATA_DIR / "sift1m_sq8_m32_efc200_mst_dfs.vsag"
        trace_sample = DATA_DIR / "sample1k_sift1m_mst_dfs_ef100"
        score_dir = DATA_DIR / "scores_sift1m_mst_dfs_ef100"
        budgets_mib = [8, 16, 32, 64]
        sens_budgets = [16, 64]
        sweep_budget_mib = 16

    out_dir = VSAG_DIR / "results/local_7735h" / f"step4_m3_{args.dataset}_mst_dfs"
    masks_dir = out_dir / "masks"
    out_dir.mkdir(parents=True, exist_ok=True)
    masks_dir.mkdir(parents=True, exist_ok=True)

    # Parameter sensitivity selection generation (alpha, beta)
    sens_specs: list[tuple[str, float, float, int]] = []
    if not args.skip_param_sweep:
        param_grid = [
            ("a010_b100", 0.10, 1.00),
            ("a035_b100", 0.35, 1.00),
            ("a020_b000", 0.20, 0.00),
            ("a020_b050", 0.20, 0.50),
            ("a020_b150", 0.20, 1.50),
        ]
        b_csv = ",".join(str(b) for b in sens_budgets)
        for tag, alpha, beta in param_grid:
            scmd = [
                str(M3_BIN),
                "--trace-prefix", str(trace_sample),
                "--out-dir", str(score_dir),
                "--score-dir", str(score_dir),
                "--budgets-mib", b_csv,
                "--tag", tag,
                "--alpha", f"{alpha:.2f}",
                "--beta", f"{beta:.2f}",
                "--skip-stage1",
            ]
            print(f"[m3-sens] {args.dataset} tag={tag} alpha={alpha} beta={beta}...", flush=True)
            subprocess.run(scmd, env=env, text=True, capture_output=True, check=True)
            for sb in sens_budgets:
                sens_specs.append((tag, alpha, beta, sb))

    plan: list[tuple[str, str, int, list[str]]] = [
        ("none_0m", "none", 0, ["--replica-mode", "none"]),
    ]
    for mb in budgets_mib:
        b_bytes = mb * 1024 * 1024
        plan.append((
            f"m3_greedy_{mb}m", "m3_greedy", mb,
            ["--replica-mode", "score_file", "--replica-score-file", str(score_dir / "m3_greedy.bin"),
             "--replica-budget-bytes", str(b_bytes)],
        ))
        plan.append((
            f"m3_iso_{mb}m", "m3_iso", mb,
            ["--replica-mode", "score_file", "--replica-score-file", str(score_dir / "m3_iso_density.bin"),
             "--replica-budget-bytes", str(b_bytes)],
        ))
        plan.append((
            f"m3_{mb}m", "m3", mb,
            ["--replica-mode", "mask_file", "--replica-mask-file", str(score_dir / f"m3_{mb}m.mask"),
             "--replica-budget-bytes", str(b_bytes)],
        ))

    for tag, alpha, beta, sb in sens_specs:
        b_bytes = sb * 1024 * 1024
        plan.append((
            f"m3_{tag}_{sb}m", f"m3_{tag}", sb,
            ["--replica-mode", "mask_file", "--replica-mask-file", str(score_dir / f"m3_{tag}_{sb}m.mask"),
             "--replica-budget-bytes", str(b_bytes)],
        ))

    budget_rows: list[dict] = []
    mask_specs: list[tuple[str, Path]] = []
    for label, method, mb, extra in plan:
        print(f"[step4.3] {args.dataset} ef=100 case={label}...", flush=True)
        mask_path = (masks_dir / f"{label}.mask") if method != "none" else None
        rows, summary = run_bench_case(
            args.dataset, label, base_path, query_path, gt_path, index_path,
            "100", args.repeats, extra, out_dir / "budget_sweep", env,
            bucket_timing=True, mask_out=mask_path,
        )
        budget_rows.extend(summarize_rows(label, method, mb, rows, summary))
        if mask_path is not None:
            mask_specs.append((label, mask_path))

    budget_csv = out_dir / "budget_sweep_ef100.csv"
    with budget_csv.open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(budget_rows[0].keys()))
        w.writeheader()
        w.writerows(budget_rows)

    print(f"\n=== {args.dataset} Step 4.3 M3 Budget Sweep (ef=100, mst_dfs) ===")
    base_qps = next(r["median_qps"] for r in budget_rows if r["case"] == "none_0m")
    for r in budget_rows:
        dp = (r["median_qps"] / base_qps - 1.0) * 100.0
        print(
            f"{r['case']:24s} | sel={r['num_selected']:>6} | MB={r['replica_bytes']/1048576:5.2f} | "
            f"hits={r['mean_replica_hits']:5.2f} | QPS={r['median_qps']:7.1f} ({dp:+5.2f}%) | "
            f"p95={r['median_p95_us']:6.1f} | hit_cmp={r['hit_ns_per_cmp']:5.1f}ns | fall_cmp={r['fallback_ns_per_cmp']:5.1f}ns"
        )

    if not args.skip_lru:
        print(f"\n[step4.3] Exporting test_9000 trace on {args.dataset} mst_dfs for 16 MiB LRU replay...", flush=True)
        trace_prefix = out_dir / f"test9k_{args.dataset}_mst_dfs_ef100"
        tcmd = [
            "taskset", "-c", "2", str(BENCH_BIN),
            "--mode", "fvecs", "--dataset-name", args.dataset,
            "--n", "0", "--nq", "0", "--max-degree", "32", "--ef-construction", "200",
            "--ef-list", "100",
            "--base", str(base_path), "--query", str(query_path), "--gt", str(gt_path),
            "--load-index", str(index_path),
            "--trace-out", str(trace_prefix),
        ]
        subprocess.run(tcmd, env=env, text=True, capture_output=True, check=True)
        lru_csv = out_dir / "lru_16mib_ef100.csv"
        rcmd = [
            "taskset", "-c", "2", str(REPLAY_BIN),
            "--trace-prefix", str(trace_prefix),
            "--deltas", "0",
            "--cache-mibs", "16",
            "--ways", "16",
            "--include-graph", "1",
            "--csv-out", str(lru_csv),
        ]
        for lbl, mpath in mask_specs:
            rcmd.extend(["--mask-spec", f"{lbl}={mpath}"])
        rproc = subprocess.run(rcmd, env=env, text=True, capture_output=True, check=True)
        (out_dir / "replay_lru.stdout.log").write_text(rproc.stdout, encoding="utf-8")
        for suffix in (".layout.bin", ".trace.bin"):
            tp = Path(str(trace_prefix) + suffix)
            if tp.exists():
                tp.unlink()
        for mpath in masks_dir.glob("*.mask"):
            mpath.unlink()

        with lru_csv.open("r", encoding="utf-8", newline="") as f:
            lrows = list(csv.DictReader(f))
        print(f"\n=== {args.dataset} Step 4.3 16 MiB LRU Replay (test_9000, ef=100) ===")
        for lr in lrows:
            print(
                f"{lr['case']:24s} | MB={int(lr['replica_bytes'])/1048576:5.2f} | "
                f"main_hit={float(lr['main_hit_rate'])*100:6.2f}% | "
                f"main_miss={int(lr['main_misses']):>9} | "
                f"ev_by_rep={int(lr['main_evicted_by_replica']):>8} | "
                f"rep_miss={int(lr['replica_misses']):>8}"
            )

    if not args.skip_ef_sweep:
        print(f"\n[step4.3] Running Recall@10-QPS ef_sweep (32,64,100,128,256) at {sweep_budget_mib} MiB...", flush=True)
        sb_bytes = sweep_budget_mib * 1024 * 1024
        sweep_cases = [
            ("none_0m", "none", 0, ["--replica-mode", "none"]),
            (f"m3_greedy_{sweep_budget_mib}m", "m3_greedy", sweep_budget_mib,
             ["--replica-mode", "score_file", "--replica-score-file", str(score_dir / "m3_greedy.bin"),
              "--replica-budget-bytes", str(sb_bytes)]),
            (f"m3_iso_{sweep_budget_mib}m", "m3_iso", sweep_budget_mib,
             ["--replica-mode", "score_file", "--replica-score-file", str(score_dir / "m3_iso_density.bin"),
              "--replica-budget-bytes", str(sb_bytes)]),
            (f"m3_{sweep_budget_mib}m", "m3", sweep_budget_mib,
             ["--replica-mode", "mask_file", "--replica-mask-file", str(score_dir / f"m3_{sweep_budget_mib}m.mask"),
              "--replica-budget-bytes", str(sb_bytes)]),
        ]
        sweep_rows: list[dict] = []
        for label, method, mb, extra in sweep_cases:
            print(f"[step4.3] ef_sweep case={label}...", flush=True)
            rows, summary = run_bench_case(
                args.dataset, label, base_path, query_path, gt_path, index_path,
                "32,64,100,128,256", args.repeats, extra, out_dir / "ef_sweep", env,
                bucket_timing=False,
            )
            sweep_rows.extend(summarize_rows(label, method, mb, rows, summary))
        sweep_csv = out_dir / f"ef_sweep_{sweep_budget_mib}m.csv"
        with sweep_csv.open("w", encoding="utf-8", newline="") as f:
            w = csv.DictWriter(f, fieldnames=list(sweep_rows[0].keys()))
            w.writeheader()
            w.writerows(sweep_rows)


if __name__ == "__main__":
    main()
