#!/usr/bin/env python3
"""Step 4.5 aligned closure: guarded M3 (cold-tail + metadata-tax circuit breaker) & same-batch diff_perf.

Eliminates cross-batch baseline drift and multiplicative two-stage estimates by running
orig_none, mst_dfs_none_0m, prefix, score_freq, and guarded m3_net in a single uninterrupted
no-multiplexing differential perf batch per workload.
"""

from __future__ import annotations

import argparse
import csv
import json
from pathlib import Path
import subprocess

from run_diff_perf import (
    EVENT_GROUPS,
    ROOT,
    VSAG_DIR,
    check_perf_allowed,
    make_env,
    measure_group_diff,
)


BUILD_VSAG = ROOT / "experiments/build/vsag"
M3_BIN = BUILD_VSAG / "select_m3"
SIFT_DIR = ROOT / "experiments/data/sift1m"
HD_DIR = ROOT / "experiments/data/hd960"
OUT_ROOT = VSAG_DIR / "results/local_7735h/step4_5_aligned"


MIB = 1024 * 1024


def _freq(sdir: Path, fname: str, mb: int) -> list[str]:
    return ["--replica-mode", "freq_file", "--replica-freq-file", str(sdir / fname),
            "--replica-budget-bytes", str(mb * MIB)]


def _m2(sdir: Path, mb: int) -> list[str]:
    return ["--replica-mode", "score_file", "--replica-score-file", str(sdir / "m2_T4096.bin"),
            "--replica-budget-bytes", str(mb * MIB)]


def _m3(sdir: Path, tag: str, mb: int) -> list[str]:
    return ["--replica-mode", "mask_file", "--replica-mask-file", str(sdir / f"m3_{tag}_{mb}m.mask"),
            "--replica-budget-bytes", str(mb * MIB)]


def _standard_cases(orig_idx: Path, mst_idx: Path, sdir: Path, tag: str, budgets: list[int],
                    extra_tail: list[tuple] | None = None) -> list[tuple]:
    """Same-batch case list: orig / mst_dfs none / per-budget {score_freq, M2, R2, guarded M3}."""
    cases: list[tuple] = [
        ("orig_none", "orig", orig_idx, ["--replica-mode", "none"], None),
        ("mst_dfs_none_0m", "mst_dfs", mst_idx, ["--replica-mode", "none"], None),
    ]
    for mb in budgets:
        cases += [
            (f"score_freq_{mb}m", "mst_dfs", mst_idx, _freq(sdir, "sample_freq.bin", mb), None),
            (f"m2_T4096_{mb}m", "mst_dfs", mst_idx, _m2(sdir, mb), None),
            (f"r2_freq_mincnt2_{mb}m", "mst_dfs", mst_idx, _freq(sdir, "sample_freq_mincnt2.bin", mb), None),
            (f"m3_{tag}_{mb}m", "mst_dfs", mst_idx, _m3(sdir, tag, mb), mb),
        ]
    return cases + (extra_tail or [])


# Main-code footprint vs the 16 MiB L3, used by simple rule R1 (derived, not measured):
#   R1: main_code <= L3 -> none ; otherwise -> score_freq at the same budget.
MAIN_CODE_MIB = {"sift100k": 12.8, "sift1m": 128.0, "sift1m_zipf": 128.0,
                 "hd960_uniform": 96.0, "hd960_zipf": 96.0}
L3_MIB = 16.0


def build_workload_spec(name: str, tag: str) -> dict:
    sift_orig = SIFT_DIR / "sift1m_sq8_m32_efc200.vsag"
    sift_mst = SIFT_DIR / "sift1m_sq8_m32_efc200_mst_dfs.vsag"
    hd_orig = HD_DIR / "hd960_100k_sq8_m32_efc200_orig.vsag"
    hd_mst = HD_DIR / "hd960_100k_sq8_m32_efc200_mst_dfs.vsag"
    full_prs = ("full_prs_d1.0", "mst_dfs", hd_mst, ["--replica-mode", "prefix", "--replica-delta", "1.0"], None)

    if name == "sift1m_zipf":
        sdir = SIFT_DIR / "scores_sift1m_zipf_mst_dfs_ef100"
        budgets = [16, 32]
        return {
            "dataset": "sift1m_zipf", "base": SIFT_DIR / "sift_base.fvecs",
            "query": SIFT_DIR / "sift_zipf_test_4000.fvecs", "gt": SIFT_DIR / "sift_zipf_gt_test_4000.ivecs",
            "nq": 4000, "trace_sample_prefix": SIFT_DIR / "sample1k_sift1m_zipf_mst_dfs_ef100",
            "score_dir": sdir, "m3_budgets_mib": budgets,
            "cases": _standard_cases(sift_orig, sift_mst, sdir, tag, budgets),
        }
    if name == "sift1m":
        sdir = SIFT_DIR / "scores_sift1m_mst_dfs_ef100"
        budgets = [16, 64]
        return {
            "dataset": "sift1m", "base": SIFT_DIR / "sift_base.fvecs",
            "query": SIFT_DIR / "sift_query_test_9000.fvecs", "gt": SIFT_DIR / "sift_gt_test_9000.ivecs",
            "nq": 9000, "trace_sample_prefix": SIFT_DIR / "sample1k_sift1m_mst_dfs_ef100",
            "score_dir": sdir, "m3_budgets_mib": budgets,
            "cases": _standard_cases(sift_orig, sift_mst, sdir, tag, budgets),
        }
    if name == "hd960_zipf":
        sdir = HD_DIR / "scores_hd960_zipf_mst_dfs_ef100"
        budgets = [64, 128]
        return {
            "dataset": "hd960_zipf", "base": HD_DIR / "hd960_100k_base.fvecs",
            "query": HD_DIR / "hd960_zipf_test_3000.fvecs", "gt": HD_DIR / "hd960_zipf_gt_test_3000.ivecs",
            "nq": 3000, "trace_sample_prefix": HD_DIR / "sample1k_hd960_zipf_mst_dfs_ef100",
            "score_dir": sdir, "m3_budgets_mib": budgets,
            "cases": _standard_cases(hd_orig, hd_mst, sdir, tag, budgets, [full_prs]),
        }
    if name == "hd960_uniform":
        sdir = HD_DIR / "scores_hd960_uniform_mst_dfs_ef100"
        budgets = [64, 128]
        return {
            "dataset": "hd960_uniform", "base": HD_DIR / "hd960_100k_base.fvecs",
            "query": HD_DIR / "hd960_uniform_test_3000.fvecs", "gt": HD_DIR / "hd960_uniform_gt_test_3000.ivecs",
            "nq": 3000, "trace_sample_prefix": HD_DIR / "sample1k_hd960_uniform_mst_dfs_ef100",
            "score_dir": sdir, "m3_budgets_mib": budgets,
            "cases": _standard_cases(hd_orig, hd_mst, sdir, tag, budgets, [full_prs]),
        }
    if name == "sift100k":
        sdir = SIFT_DIR / "scores_sift100k_mst_dfs_ef100"
        budgets = [8, 16]
        return {
            "dataset": "sift100k", "base": SIFT_DIR / "sift_100k_base.fvecs",
            "query": SIFT_DIR / "sift_query_test_9000.fvecs", "gt": SIFT_DIR / "sift_100k_gt_test_9000.ivecs",
            "nq": 9000, "trace_sample_prefix": SIFT_DIR / "sample1k_sift100k_mst_dfs_ef100",
            "score_dir": sdir, "m3_budgets_mib": budgets,
            "cases": _standard_cases(SIFT_DIR / "sift100k_sq8_m32_efc200.vsag",
                                     SIFT_DIR / "sift100k_sq8_m32_efc200_mst_dfs.vsag", sdir, tag, budgets),
        }
    raise ValueError(f"Unsupported workload: {name}")


def ensure_hd960_orig_index(env: dict[str, str]) -> None:
    """The original (un-reordered) HD960 index was cleaned up after Step 4.3; rebuild it if missing.

    NOTE: this is an independent 8-thread rebuild, NOT the exact graph mst_dfs was derived from,
    so for HD960 `vs_orig` is an independent-build reference (recall/dist_cmp are logged to check).
    """
    idx = HD_DIR / "hd960_100k_sq8_m32_efc200_orig.vsag"
    if idx.is_file():
        return
    out_dir = OUT_ROOT / "hd960_orig_rebuild"
    out_dir.mkdir(parents=True, exist_ok=True)
    cmd = [str(BUILD_VSAG / "bench_hgraph"), "--mode", "fvecs", "--dataset-name", "hd960_100k",
           "--quantization", "sq8", "--n", "0", "--max-degree", "32", "--ef-construction", "200",
           "--build-threads", "8", "--build-only",
           "--base", str(HD_DIR / "hd960_100k_base.fvecs"),
           "--save-index", str(idx), "--summary-json", str(out_dir / "build_orig.json")]
    print("[hd960] Rebuilding original HD960 index:", " ".join(cmd), flush=True)
    subprocess.run(cmd, env=dict(env, OMP_NUM_THREADS="8"), check=True)


def run_guarded_m3(
    spec: dict,
    tag: str,
    min_exp_cnt: int,
    meta_tax_weight: float,
    out_dir: Path,
    env: dict[str, str],
) -> dict[int, dict[str, str]]:
    budgets_csv = ",".join(str(b) for b in spec["m3_budgets_mib"])
    cmd = [
        str(M3_BIN),
        "--trace-prefix", str(spec["trace_sample_prefix"]),
        "--out-dir", str(spec["score_dir"]),
        "--score-dir", str(spec["score_dir"]),
        "--budgets-mib", budgets_csv,
        "--tag", tag,
        "--min-exp-cnt", str(min_exp_cnt),
        "--meta-tax-weight", str(meta_tax_weight),
        "--skip-stage1",
    ]
    print(f"[m3-select] {spec['dataset']} (tag={tag}, min_exp={min_exp_cnt}, meta_tax={meta_tax_weight})...", flush=True)
    proc = subprocess.run(cmd, env=env, text=True, capture_output=True, check=True)
    (out_dir / f"select_m3_{tag}.log").write_text(proc.stdout, encoding="utf-8")
    print(proc.stdout.strip(), flush=True)

    meta_by_mb: dict[int, dict[str, str]] = {}
    bcsv = spec["score_dir"] / f"m3_{tag}_budgets.csv"
    if bcsv.is_file():
        with bcsv.open("r", encoding="utf-8", newline="") as f:
            for row in csv.DictReader(f):
                meta_by_mb[int(row["budget_mib"])] = row
    return meta_by_mb


def run_workload(
    name: str,
    args: argparse.Namespace,
    env: dict[str, str],
) -> None:
    spec = build_workload_spec(name, args.tag)
    out_dir = OUT_ROOT / name
    out_dir.mkdir(parents=True, exist_ok=True)

    m3_meta: dict[int, dict[str, str]] = {}
    if not args.skip_m3_select:
        m3_meta = run_guarded_m3(spec, args.tag, args.min_exp_cnt, args.meta_tax_weight, out_dir, env)
    else:
        bcsv = spec["score_dir"] / f"m3_{args.tag}_budgets.csv"
        if bcsv.is_file():
            with bcsv.open("r", encoding="utf-8", newline="") as f:
                for row in csv.DictReader(f):
                    m3_meta[int(row["budget_mib"])] = row

    rows_out: list[dict[str, object]] = []
    raw_trials: dict[str, dict] = {}
    for case_name, idx_type, idx_path, extra, m3_mb in spec["cases"]:
        if not idx_path.is_file():
            raise FileNotFoundError(f"Missing index file for {name}/{case_name}: {idx_path}")
        base_args = [
            "--mode", "fvecs",
            "--dataset-name", spec["dataset"],
            "--variant", case_name,
            "--quantization", "sq8",
            "--n", "0",
            "--nq", "0",
            "--max-degree", "32",
            "--ef-construction", "200",
            "--ef-list", str(args.ef),
            "--base", str(spec["base"]),
            "--query", str(spec["query"]),
            "--gt", str(spec["gt"]),
            "--load-index", str(idx_path),
        ] + extra

        print(f"[diff-perf-aligned] {name}/{case_name} (trials={args.trials}, {args.high}-{args.low} repeats)", flush=True)
        ga, ta = measure_group_diff(base_args, EVENT_GROUPS["compute_branch_tlb"], args.low, args.high, spec["nq"], args.trials, env)
        gb, tb = measure_group_diff(base_args, EVENT_GROUPS["cache_mem"], args.low, args.high, spec["nq"], args.trials, env)

        diff_qps_a = (1000.0 / ga["task-clock"]) if ga["task-clock"] > 0 else 0.0
        ghz_a = ga["cycles"] / (ga["task-clock"] * 1e6) if ga["task-clock"] > 0 else 0.0
        ghz_b = gb["cycles"] / (gb["task-clock"] * 1e6) if gb["task-clock"] > 0 else 0.0
        ipc = ga["instructions"] / ga["cycles"] if ga["cycles"] > 0 else 0.0

        meta = m3_meta.get(m3_mb, {}) if m3_mb is not None else {}
        rows_out.append({
            "dataset": spec["dataset"],
            "case": case_name,
            "index_type": idx_type,
            "ef": args.ef,
            "trials": args.trials,
            "m3_num_selected": meta.get("num_selected", ""),
            "m3_used_mib": f"{float(meta['used_mib']):.2f}" if "used_mib" in meta else "",
            "m3_circuit_breaker": meta.get("circuit_breaker", ""),
            "diff_qps_a": diff_qps_a,
            "vs_orig_pct": 0.0,
            "vs_mst_dfs_pct": 0.0,
            "ghz_a": f"{ghz_a:.3f}",
            "ghz_b": f"{ghz_b:.3f}",
            "cyc_per_q": f"{ga['cycles']:.1f}",
            "cyc_b_per_q": f"{gb['cycles']:.1f}",
            "insn_per_q": f"{ga['instructions']:.1f}",
            "ipc": f"{ipc:.3f}",
            "branch_misses_per_q": f"{ga['branch-misses']:.2f}",
            "l1_dtlb_misses_per_q": f"{ga['l1_dtlb_misses']:.2f}",
            "l2_dtlb_misses_per_q": f"{ga['l2_dtlb_misses']:.2f}",
            "cache_misses_per_q": f"{gb['cache-misses']:.1f}",
            "l2_dc_misses_per_q": f"{gb['l2_cache_misses_from_dc_misses']:.1f}",
            "dram_dmnd_fills_per_q": f"{gb['ls_dmnd_fills_from_sys.mem_io_local']:.2f}",
            "dram_any_fills_per_q": f"{gb['ls_any_fills_from_sys.mem_io_local']:.2f}",
        })
        raw_trials[case_name] = {"compute_branch_tlb": ta, "cache_mem": tb}

    orig_qps = next(float(r["diff_qps_a"]) for r in rows_out if r["case"] == "orig_none")
    mst_qps = next(float(r["diff_qps_a"]) for r in rows_out if r["case"] == "mst_dfs_none_0m")
    for r in rows_out:
        q = float(r["diff_qps_a"])
        r["vs_orig_pct"] = f"{(q / orig_qps - 1.0) * 100.0:+.2f}%" if orig_qps > 0 else "0.00%"
        r["vs_mst_dfs_pct"] = f"{(q / mst_qps - 1.0) * 100.0:+.2f}%" if mst_qps > 0 else "0.00%"
        r["diff_qps_a"] = f"{q:.2f}"

    # Simple rule R1 (derived): main_code <= L3 -> none, else score_freq at the same budget.
    for mb in spec["m3_budgets_mib"]:
        src = "mst_dfs_none_0m" if MAIN_CODE_MIB[name] <= L3_MIB else f"score_freq_{mb}m"
        ref = next(r for r in rows_out if r["case"] == src)
        derived = dict(ref)
        derived["case"] = f"r1_rule_{mb}m(={src})"
        rows_out.append(derived)

    csv_out = out_dir / f"diff_perf_aligned_ef{args.ef}.csv"
    with csv_out.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows_out[0].keys()))
        writer.writeheader()
        writer.writerows(rows_out)
    (out_dir / f"diff_perf_aligned_ef{args.ef}_raw.json").write_text(json.dumps(raw_trials, indent=2), encoding="utf-8")

    print(f"\n=== Aligned Same-Batch Diff Perf Summary: {name} ===", flush=True)
    for r in rows_out:
        print(
            f"{str(r['case']):22s} | QPS={str(r['diff_qps_a']):>7} | vs_orig={str(r['vs_orig_pct']):>7} | "
            f"vs_mst={str(r['vs_mst_dfs_pct']):>7} | cyc/q={str(r['cyc_per_q']):>9} | IPC={r['ipc']} | "
            f"l2dtlb={str(r['l2_dtlb_misses_per_q']):>6} | l2m={str(r['l2_dc_misses_per_q']):>7} | "
            f"dram_d={str(r['dram_dmnd_fills_per_q']):>6} | dram_all={str(r['dram_any_fills_per_q']):>7} | "
            f"cb={r['m3_circuit_breaker']} ({r['m3_used_mib']}M)",
            flush=True,
        )
    print(f"Saved CSV: {csv_out}\n", flush=True)


def main() -> None:
    p = argparse.ArgumentParser(description="Step 4.5 aligned same-batch diff_perf & guarded M3 evaluation")
    p.add_argument("--datasets", default="sift1m_zipf,hd960_zipf,sift100k,sift1m,hd960_uniform",
                   help="Comma-separated subset of: sift1m_zipf, hd960_zipf, sift100k, sift1m, hd960_uniform")
    p.add_argument("--tag", default="net_guarded")
    p.add_argument("--min-exp-cnt", type=int, default=2)
    p.add_argument("--meta-tax-weight", type=float, default=1.0)
    p.add_argument("--ef", type=int, default=100)
    p.add_argument("--low", type=int, default=1)
    p.add_argument("--high", type=int, default=5)
    p.add_argument("--trials", type=int, default=3)
    p.add_argument("--skip-m3-select", action="store_true")
    args = p.parse_args()

    check_perf_allowed()
    env = make_env()
    ensure_hd960_orig_index(env)
    for ds in [x.strip() for x in args.datasets.split(",") if x.strip()]:
        run_workload(ds, args, env)


if __name__ == "__main__":
    main()
