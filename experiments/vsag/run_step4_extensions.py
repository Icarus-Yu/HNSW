#!/usr/bin/env python3
"""Step 4.3 2x2 factorial extensions: SIFT1M-Zipf (128D skewed) and HD960-100K (960D uniform & skewed)."""

from __future__ import annotations

import argparse
import csv
import json
import os
from pathlib import Path
import statistics
import struct
import subprocess


ROOT = Path(__file__).resolve().parents[2]
VSAG_DIR = Path(__file__).resolve().parent
BUILD_VSAG = ROOT / "experiments/build/vsag"
BENCH_BIN = BUILD_VSAG / "bench_hgraph"
SCORE_BIN = BUILD_VSAG / "score_replicas"
M3_BIN = BUILD_VSAG / "select_m3"
REPLAY_BIN = BUILD_VSAG / "replay_lru"
SIFT_DIR = ROOT / "experiments/data/sift1m"
HD_DIR = ROOT / "experiments/data/hd960"


def make_env(multi_thread: bool = False) -> dict[str, str]:
    env = dict(os.environ)
    if not multi_thread:
        env["OMP_NUM_THREADS"] = "1"
        env["OPENBLAS_NUM_THREADS"] = "1"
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
    save_ids_dir: Path | None = None,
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
        "--n", "0", "--nq", "0",
        "--max-degree", "32", "--ef-construction", "200",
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
    if save_ids_dir is not None:
        cmd.extend(["--save-ids-dir", str(save_ids_dir)])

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


def ensure_hd960_index(env_mt: dict[str, str], env_st: dict[str, str], repeats: int) -> None:
    orig_idx = HD_DIR / "hd960_100k_sq8_m32_efc200_orig.vsag"
    mst_idx = HD_DIR / "hd960_100k_sq8_m32_efc200_mst_dfs.vsag"
    reord_dir = VSAG_DIR / "results/local_7735h/step4_ext_hd960_reorder_check"
    reord_dir.mkdir(parents=True, exist_ok=True)
    if mst_idx.is_file() and (reord_dir / "reorder_summary.json").is_file():
        print("[hd960] mst_dfs index and reorder check already exist.", flush=True)
        return

    base_path = HD_DIR / "hd960_100k_base.fvecs"
    if not orig_idx.is_file():
        print("[hd960] Building original 100K x 960D HGraph/SQ8 index (8 threads)...", flush=True)
        bcmd = [
            str(BENCH_BIN), "--mode", "fvecs", "--dataset-name", "hd960_100k",
            "--quantization", "sq8", "--n", "0", "--max-degree", "32", "--ef-construction", "200",
            "--build-threads", "8", "--build-only",
            "--base", str(base_path),
            "--save-index", str(orig_idx),
            "--summary-json", str(reord_dir / "build_orig.json"),
        ]
        subprocess.run(bcmd, env=env_mt, text=True, capture_output=True, check=True)

    if not mst_idx.is_file():
        print("[hd960] Applying mst_dfs graph reordering to 960D index...", flush=True)
        rcmd = [
            str(BENCH_BIN), "--mode", "fvecs", "--dataset-name", "hd960_100k",
            "--quantization", "sq8", "--n", "0", "--max-degree", "32", "--ef-construction", "200",
            "--build-only", "--reorder-mode", "mst_dfs",
            "--base", str(base_path),
            "--load-index", str(orig_idx),
            "--save-index", str(mst_idx),
            "--summary-json", str(reord_dir / "build_mst_dfs.json"),
        ]
        subprocess.run(rcmd, env=env_st, text=True, capture_output=True, check=True)

    # Verify orig vs mst_dfs 100% top-10 & dist_cmp consistency + QPS speedup on uniform test_3000
    q_path = HD_DIR / "hd960_uniform_test_3000.fvecs"
    gt_path = HD_DIR / "hd960_uniform_gt_test_3000.ivecs"
    orig_ids = reord_dir / "orig_ids"
    mst_ids = reord_dir / "mst_ids"
    r_orig, _ = run_bench_case(
        "hd960_uniform", "orig_none", base_path, q_path, gt_path, orig_idx,
        "100", repeats, ["--replica-mode", "none"], reord_dir, env_st,
        bucket_timing=False, save_ids_dir=orig_ids,
    )
    r_mst, _ = run_bench_case(
        "hd960_uniform", "mst_dfs_none", base_path, q_path, gt_path, mst_idx,
        "100", repeats, ["--replica-mode", "none"], reord_dir, env_st,
        bucket_timing=False, save_ids_dir=mst_ids,
    )
    id_a = (orig_ids / "orig_none_ef100.ids").read_bytes()
    id_b = (mst_ids / "mst_dfs_none_ef100.ids").read_bytes()
    dist_a = float(r_orig[0]["mean_dist_cmp"])
    dist_b = float(r_mst[0]["mean_dist_cmp"])
    if id_a != id_b or abs(dist_a - dist_b) > 1e-9:
        raise RuntimeError(f"HD960 reorder consistency FAILED! ids_eq={id_a == id_b}, dist={dist_a} vs {dist_b}")
    qps_orig = statistics.median(float(x["qps"]) for x in r_orig)
    qps_mst = statistics.median(float(x["qps"]) for x in r_mst)
    rec = statistics.median(float(x["recall_at_k"]) for x in r_mst)
    info = {
        "ids_100pct_equal": True,
        "recall_at_10": rec,
        "mean_dist_cmp": dist_b,
        "orig_qps": qps_orig,
        "mst_dfs_qps": qps_mst,
        "speedup_pct": (qps_mst / qps_orig - 1.0) * 100.0,
    }
    (reord_dir / "reorder_summary.json").write_text(json.dumps(info, indent=2), encoding="utf-8")
    print(f"[hd960] Reorder check PASSED 100%: Recall@10={rec:.4f}, dist_cmp={dist_b:.1f}, "
          f"orig={qps_orig:.1f} -> mst_dfs={qps_mst:.1f} QPS ({info['speedup_pct']:+.2f}%)", flush=True)
    # Remove orig_idx & id files to save disk space
    for p in [orig_idx, orig_ids / "orig_none_ef100.ids", mst_ids / "mst_dfs_none_ef100.ids"]:
        if p.exists():
            p.unlink()


def run_workload(
    name: str,
    base_path: Path,
    sample_q: Path,
    test_q: Path,
    test_gt: Path,
    index_path: Path,
    trace_sample_prefix: Path,
    score_dir: Path,
    out_dir: Path,
    budgets_mib: list[int],
    sweep_budget_mib: int,
    include_full_prs: bool,
    repeats: int,
    env: dict[str, str],
) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    masks_dir = out_dir / "masks"
    masks_dir.mkdir(parents=True, exist_ok=True)
    score_dir.mkdir(parents=True, exist_ok=True)

    # 1. Export sample_1000 trace on mst_dfs index
    if not Path(str(trace_sample_prefix) + ".trace.bin").is_file():
        print(f"[{name}] Exporting sample_1000 trace...", flush=True)
        # Note: pass dummy --gt? bench_hgraph computes GT if missing; pass sample_q with --gt to avoid slow GT calc?
        # Wait: compute_exact_gt runs when gt_path missing! Create dummy 1000x10 ivecs for trace-only export.
        dummy_gt = score_dir / "dummy_sample_gt.ivecs"
        if not dummy_gt.is_file():
            with dummy_gt.open("wb") as f:
                row = struct.pack("<i10i", 10, *([0] * 10))
                f.write(row * 1000)
        tcmd = [
            "taskset", "-c", "2", str(BENCH_BIN),
            "--mode", "fvecs", "--dataset-name", name,
            "--n", "0", "--nq", "0", "--max-degree", "32", "--ef-construction", "200",
            "--ef-list", "100",
            "--base", str(base_path), "--query", str(sample_q), "--gt", str(dummy_gt),
            "--load-index", str(index_path),
            "--trace-out", str(trace_sample_prefix),
        ]
        subprocess.run(tcmd, env=env, text=True, capture_output=True, check=True)

    # 2. Run score_replicas (freq & M2)
    b_csv = ",".join(str(b) for b in budgets_mib)
    print(f"[{name}] Running score_replicas...", flush=True)
    sp = subprocess.run(
        [str(SCORE_BIN), "--trace-prefix", str(trace_sample_prefix), "--out-dir", str(score_dir),
         "--check-budgets-mib", b_csv],
        env=env, text=True, capture_output=True, check=True,
    )
    (out_dir / "score_replicas.log").write_text(sp.stdout, encoding="utf-8")
    print(sp.stdout.strip(), flush=True)

    # 3. Run select_m3
    print(f"[{name}] Running select_m3...", flush=True)
    mp = subprocess.run(
        [str(M3_BIN), "--trace-prefix", str(trace_sample_prefix), "--out-dir", str(score_dir),
         "--score-dir", str(score_dir), "--budgets-mib", b_csv],
        env=env, text=True, capture_output=True, check=True,
    )
    (out_dir / "select_m3.log").write_text(mp.stdout, encoding="utf-8")
    print(mp.stdout.strip(), flush=True)

    # 4. Budget sweep at ef=100
    def method_args(method: str, b_bytes: int) -> list[str]:
        if method == "prefix":
            return ["--replica-mode", "prefix", "--replica-budget-bytes", str(b_bytes)]
        if method == "random_matched":
            return [
                "--replica-mode", "random_matched", "--replica-ref-mode", "score_file",
                "--replica-score-file", str(score_dir / "m2_T4096.bin"),
                "--replica-budget-bytes", str(b_bytes), "--replica-seed", "20261209",
            ]
        if method == "m1_T4096":
            return ["--replica-mode", "m1", "--replica-threshold", "4096", "--replica-budget-bytes", str(b_bytes)]
        if method == "score_freq":
            return ["--replica-mode", "freq_file", "--replica-freq-file", str(score_dir / "sample_freq.bin"),
                    "--replica-budget-bytes", str(b_bytes)]
        if method == "m2_T4096":
            return ["--replica-mode", "score_file", "--replica-score-file", str(score_dir / "m2_T4096.bin"),
                    "--replica-budget-bytes", str(b_bytes)]
        if method == "m3_greedy":
            return ["--replica-mode", "score_file", "--replica-score-file", str(score_dir / "m3_greedy.bin"),
                    "--replica-budget-bytes", str(b_bytes)]
        if method == "m3_iso":
            return ["--replica-mode", "score_file", "--replica-score-file", str(score_dir / "m3_iso_density.bin"),
                    "--replica-budget-bytes", str(b_bytes)]
        if method == "m3":
            mb = b_bytes // (1024 * 1024)
            return ["--replica-mode", "mask_file", "--replica-mask-file", str(score_dir / f"m3_{mb}m.mask"),
                    "--replica-budget-bytes", str(b_bytes)]
        raise ValueError(method)

    plan: list[tuple[str, str, int, list[str]]] = [
        ("none_0m", "none", 0, ["--replica-mode", "none"]),
    ]
    core_methods = ["prefix", "random_matched", "m1_T4096", "score_freq", "m2_T4096", "m3_greedy", "m3_iso", "m3"]
    for mb in budgets_mib:
        b_bytes = mb * 1024 * 1024
        for m in core_methods:
            plan.append((f"{m}_{mb}m", m, mb, method_args(m, b_bytes)))
    if include_full_prs:
        plan.append(("full_prs_d1.0", "full_prs", 0, ["--replica-mode", "prefix", "--replica-delta", "1.0"]))

    budget_rows: list[dict] = []
    mask_specs: list[tuple[str, Path]] = []
    for label, method, mb, extra in plan:
        print(f"[{name}] ef=100 case={label}...", flush=True)
        mask_path = (masks_dir / f"{label}.mask") if method != "none" else None
        rows, summary = run_bench_case(
            name, label, base_path, test_q, test_gt, index_path,
            "100", repeats, extra, out_dir / "budget_sweep", env,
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

    base_qps = next(r["median_qps"] for r in budget_rows if r["case"] == "none_0m")
    print(f"\n=== {name} Budget Sweep (ef=100, mst_dfs) ===", flush=True)
    for r in budget_rows:
        dp = (r["median_qps"] / base_qps - 1.0) * 100.0
        print(
            f"{r['case']:22s} | sel={r['num_selected']:>6} | MB={r['replica_bytes']/1048576:6.1f} | "
            f"hits={r['mean_replica_hits']:5.1f} | QPS={r['median_qps']:7.1f} ({dp:+6.2f}%) | "
            f"p95={r['median_p95_us']:7.1f} | hit={r['hit_ns_per_cmp']:5.1f}ns | fall={r['fallback_ns_per_cmp']:5.1f}ns",
            flush=True,
        )

    # 5. Test-set 16 MiB LRU replay
    print(f"[{name}] Exporting test trace for 16 MiB LRU replay...", flush=True)
    test_trace_prefix = out_dir / f"tmp_test_{name}_ef100"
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
    lru_csv = out_dir / "lru_16mib_ef100.csv"
    rcmd = [
        "taskset", "-c", "2", str(REPLAY_BIN),
        "--trace-prefix", str(test_trace_prefix),
        "--deltas", "0", "--cache-mibs", "16", "--ways", "16", "--include-graph", "1",
        "--csv-out", str(lru_csv),
    ]
    for lbl, mpath in mask_specs:
        rcmd.extend(["--mask-spec", f"{lbl}={mpath}"])
    rproc = subprocess.run(rcmd, env=env, text=True, capture_output=True, check=True)
    (out_dir / "replay_lru.stdout.log").write_text(rproc.stdout, encoding="utf-8")
    for suffix in (".layout.bin", ".trace.bin"):
        tp = Path(str(test_trace_prefix) + suffix)
        if tp.exists():
            tp.unlink()
    for mpath in masks_dir.glob("*.mask"):
        mpath.unlink()

    # 6. ef_search sweep at representative budget
    if sweep_budget_mib > 0:
        print(f"[{name}] Running ef_sweep (32,64,100,128,256) at {sweep_budget_mib} MiB...", flush=True)
        sb = sweep_budget_mib * 1024 * 1024
        scases = [
            ("none_0m", "none", 0, ["--replica-mode", "none"]),
            (f"prefix_{sweep_budget_mib}m", "prefix", sweep_budget_mib, method_args("prefix", sb)),
            (f"m1_T4096_{sweep_budget_mib}m", "m1_T4096", sweep_budget_mib, method_args("m1_T4096", sb)),
            (f"score_freq_{sweep_budget_mib}m", "score_freq", sweep_budget_mib, method_args("score_freq", sb)),
            (f"m2_T4096_{sweep_budget_mib}m", "m2_T4096", sweep_budget_mib, method_args("m2_T4096", sb)),
            (f"m3_{sweep_budget_mib}m", "m3", sweep_budget_mib, method_args("m3", sb)),
        ]
        if include_full_prs:
            scases.append(("full_prs_d1.0", "full_prs", 0, ["--replica-mode", "prefix", "--replica-delta", "1.0"]))
        srows: list[dict] = []
        for label, method, mb, extra in scases:
            rows, summary = run_bench_case(
                name, label, base_path, test_q, test_gt, index_path,
                "32,64,100,128,256", repeats, extra, out_dir / "ef_sweep", env,
                bucket_timing=False,
            )
            srows.extend(summarize_rows(label, method, mb, rows, summary))
        with (out_dir / f"ef_sweep_{sweep_budget_mib}m.csv").open("w", encoding="utf-8", newline="") as f:
            w = csv.DictWriter(f, fieldnames=list(srows[0].keys()))
            w.writeheader()
            w.writerows(srows)


def main() -> None:
    p = argparse.ArgumentParser(description="Run Step 4.3 2x2 factorial extensions")
    p.add_argument("--workload", choices=["sift1m_zipf", "hd960_uniform", "hd960_zipf", "all"], default="all")
    p.add_argument("--repeats", type=int, default=5)
    args = p.parse_args()

    env_st = make_env(multi_thread=False)
    env_mt = make_env(multi_thread=True)

    if args.workload in {"sift1m_zipf", "all"}:
        run_workload(
            name="sift1m_zipf",
            base_path=SIFT_DIR / "sift_base.fvecs",
            sample_q=SIFT_DIR / "sift_zipf_sample_1000.fvecs",
            test_q=SIFT_DIR / "sift_zipf_test_4000.fvecs",
            test_gt=SIFT_DIR / "sift_zipf_gt_test_4000.ivecs",
            index_path=SIFT_DIR / "sift1m_sq8_m32_efc200_mst_dfs.vsag",
            trace_sample_prefix=SIFT_DIR / "sample1k_sift1m_zipf_mst_dfs_ef100",
            score_dir=SIFT_DIR / "scores_sift1m_zipf_mst_dfs_ef100",
            out_dir=VSAG_DIR / "results/local_7735h/step4_ext_sift1m_zipf",
            budgets_mib=[4, 8, 16, 32],
            sweep_budget_mib=16,
            include_full_prs=False,
            repeats=args.repeats,
            env=env_st,
        )

    if args.workload in {"hd960_uniform", "hd960_zipf", "all"}:
        ensure_hd960_index(env_mt, env_st, args.repeats)

    if args.workload in {"hd960_uniform", "all"}:
        run_workload(
            name="hd960_uniform",
            base_path=HD_DIR / "hd960_100k_base.fvecs",
            sample_q=HD_DIR / "hd960_uniform_sample_1000.fvecs",
            test_q=HD_DIR / "hd960_uniform_test_3000.fvecs",
            test_gt=HD_DIR / "hd960_uniform_gt_test_3000.ivecs",
            index_path=HD_DIR / "hd960_100k_sq8_m32_efc200_mst_dfs.vsag",
            trace_sample_prefix=HD_DIR / "sample1k_hd960_uniform_mst_dfs_ef100",
            score_dir=HD_DIR / "scores_hd960_uniform_mst_dfs_ef100",
            out_dir=VSAG_DIR / "results/local_7735h/step4_ext_hd960_uniform",
            budgets_mib=[16, 32, 64, 128],
            sweep_budget_mib=0,
            include_full_prs=True,
            repeats=args.repeats,
            env=env_st,
        )

    if args.workload in {"hd960_zipf", "all"}:
        run_workload(
            name="hd960_zipf",
            base_path=HD_DIR / "hd960_100k_base.fvecs",
            sample_q=HD_DIR / "hd960_zipf_sample_1000.fvecs",
            test_q=HD_DIR / "hd960_zipf_test_3000.fvecs",
            test_gt=HD_DIR / "hd960_zipf_gt_test_3000.ivecs",
            index_path=HD_DIR / "hd960_100k_sq8_m32_efc200_mst_dfs.vsag",
            trace_sample_prefix=HD_DIR / "sample1k_hd960_zipf_mst_dfs_ef100",
            score_dir=HD_DIR / "scores_hd960_zipf_mst_dfs_ef100",
            out_dir=VSAG_DIR / "results/local_7735h/step4_ext_hd960_zipf",
            budgets_mib=[16, 32, 64, 128],
            sweep_budget_mib=64,
            include_full_prs=True,
            repeats=args.repeats,
            env=env_st,
        )


if __name__ == "__main__":
    main()
