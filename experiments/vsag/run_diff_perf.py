#!/usr/bin/env python3
"""Differential search-only perf attribution across compute, branch, TLB, L2, and DRAM."""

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
BINARY = ROOT / "experiments/build/vsag/bench_hgraph"
DATA_DIR = ROOT / "experiments/data/sift1m"

EVENT_GROUPS = {
    "compute_branch_tlb": [
        "task-clock",
        "cycles",
        "instructions",
        "branch-misses",
        "l1_dtlb_misses",
        "l2_dtlb_misses",
    ],
    "cache_mem": [
        "task-clock",
        "cycles",
        "cache-misses",
        "l2_cache_misses_from_dc_misses",
        "ls_dmnd_fills_from_sys.mem_io_local",
        "ls_any_fills_from_sys.mem_io_local",
    ],
}

DATASETS = {
    "sift100k": {
        "base": DATA_DIR / "sift_100k_base.fvecs",
        "gt": DATA_DIR / "sift_100k_gt_test_9000.ivecs",
        "index": DATA_DIR / "sift100k_sq8_m32_efc200.vsag",
        "default_out": VSAG_DIR / "results/local_7735h/step2_2_sift100k_l3_boundary",
        "nq": 9000,
        "cases": [
            ("none_d0.0", "none", 0.0, 64, 0),
            ("prefix_d0.1_a64", "prefix", 0.1, 64, 0),
            ("prefix_d0.2_a64", "prefix", 0.2, 64, 0),
            ("prefix_d0.5_a64", "prefix", 0.5, 64, 0),
            ("prefix_d1.0_a64", "prefix", 1.0, 64, 0),
        ],
    },
    "sift1m": {
        "base": DATA_DIR / "sift_base.fvecs",
        "gt": DATA_DIR / "sift_gt_test_9000.ivecs",
        "index": DATA_DIR / "sift1m_sq8_m32_efc200.vsag",
        "default_out": VSAG_DIR / "results/local_7735h/step2_2_sift1m_clean_ef100",
        "nq": 9000,
        "cases": [
            ("none_d0.0", "none", 0.0, 64, 0),
            ("freq_16MiB_a64", "freq_file", 0.0, 64, 16 * 1024 * 1024),
            ("prefix_d0.2_a64", "prefix", 0.2, 64, 0),
            ("prefix_d0.5_a64", "prefix", 0.5, 64, 0),
            ("prefix_d1.0_a64", "prefix", 1.0, 64, 0),
        ],
    },
}


def make_env() -> dict[str, str]:
    env = dict(os.environ, OMP_NUM_THREADS="1", OPENBLAS_NUM_THREADS="1")
    lib_dir = str(ROOT / "experiments/build/vsag/src")
    env["LD_LIBRARY_PATH"] = f"{lib_dir}:{env['LD_LIBRARY_PATH']}" if env.get("LD_LIBRARY_PATH") else lib_dir
    return env


def check_perf_allowed() -> None:
    level = int(Path("/proc/sys/kernel/perf_event_paranoid").read_text().strip())
    if level > 1:
        raise PermissionError(
            f"/proc/sys/kernel/perf_event_paranoid is {level} (> 1). "
            "Please run: sudo sysctl kernel.perf_event_paranoid=1"
        )


def run_perf_stat(base_args: list[str], events: list[str], repeats: int, env: dict[str, str]) -> dict[str, float]:
    cmd = (
        ["taskset", "-c", "2", "perf", "stat", "-x,", "-e", ",".join(events), "--", str(BINARY)]
        + base_args
        + ["--warmup", "0", "--repeats", str(repeats)]
    )
    proc = subprocess.run(cmd, env=env, text=True, capture_output=True, check=True)
    parsed: dict[str, float] = {}
    for line in proc.stderr.splitlines():
        parts = [p.strip() for p in line.split(",")]
        if len(parts) < 3:
            continue
        val_str, _, ev_name = parts[0], parts[1], parts[2]
        if ev_name not in events:
            continue
        if val_str in {"<not counted>", "<not supported>", ""}:
            raise RuntimeError(f"Perf event {ev_name} returned {val_str!r}: {line}")
        parsed[ev_name] = float(val_str)
    missing = [e for e in events if e not in parsed]
    if missing:
        raise RuntimeError(f"Missing perf events {missing} in stderr:\n{proc.stderr}")
    return parsed


def measure_group_diff(
    base_args: list[str],
    events: list[str],
    low: int,
    high: int,
    nq: int,
    trials: int,
    env: dict[str, str],
) -> tuple[dict[str, float], list[dict[str, float]]]:
    denom = float((high - low) * nq)
    trial_rows: list[dict[str, float]] = []
    for _ in range(trials):
        p_low = run_perf_stat(base_args, events, low, env)
        p_high = run_perf_stat(base_args, events, high, env)
        trial_rows.append({e: (p_high[e] - p_low[e]) / denom for e in events})
    med = {e: statistics.median(r[e] for r in trial_rows) for e in events}
    return med, trial_rows


def read_case_bench(case_dir: Path) -> tuple[str, str, str]:
    qps_str = ""
    hit_cmp_str = ""
    fall_cmp_str = ""
    bench_csv = case_dir / "bench.csv"
    if bench_csv.is_file():
        with bench_csv.open("r", encoding="utf-8", newline="") as f:
            rows = list(csv.DictReader(f))
        if rows:
            qps_str = f"{statistics.median(float(r['qps']) for r in rows):.2f}"
    for sname in ("summary.json", "build_summary.json"):
        spath = case_dir / sname
        if spath.is_file():
            bt = json.loads(spath.read_text(encoding="utf-8")).get("bucket_timing", [{}])[0]
            hit_cmp_str = f"{float(bt.get('hit_ns_per_cmp', 0.0)):.2f}"
            fall_cmp_str = f"{float(bt.get('fallback_ns_per_cmp', 0.0)):.2f}"
            break
    return qps_str, hit_cmp_str, fall_cmp_str


def build_preset_spec(preset: str) -> dict:
    hd_dir = ROOT / "experiments/data/hd960"
    if preset == "step4_sift100k":
        sdir = DATA_DIR / "scores_sift100k_mst_dfs_ef100"
        b8, b16 = 8 * 1024 * 1024, 16 * 1024 * 1024
        return {
            "dataset": "sift100k",
            "base": DATA_DIR / "sift_100k_base.fvecs",
            "query": DATA_DIR / "sift_query_test_9000.fvecs",
            "gt": DATA_DIR / "sift_100k_gt_test_9000.ivecs",
            "index": DATA_DIR / "sift100k_sq8_m32_efc200_mst_dfs.vsag",
            "out_dir": VSAG_DIR / "results/local_7735h/step4_m3_sift100k_mst_dfs",
            "nq": 9000,
            "cases": [
                ("none_0m", ["--replica-mode", "none"]),
                ("prefix_16m", ["--replica-mode", "prefix", "--replica-budget-bytes", str(b16)]),
                ("m1_T4096_16m", ["--replica-mode", "m1", "--replica-threshold", "4096", "--replica-budget-bytes", str(b16)]),
                ("score_freq_8m", ["--replica-mode", "freq_file", "--replica-freq-file", str(sdir / "sample_freq.bin"), "--replica-budget-bytes", str(b8)]),
                ("score_freq_16m", ["--replica-mode", "freq_file", "--replica-freq-file", str(sdir / "sample_freq.bin"), "--replica-budget-bytes", str(b16)]),
                ("m2_T4096_16m", ["--replica-mode", "score_file", "--replica-score-file", str(sdir / "m2_T4096.bin"), "--replica-budget-bytes", str(b16)]),
                ("m3_iso_16m", ["--replica-mode", "score_file", "--replica-score-file", str(sdir / "m3_iso_density.bin"), "--replica-budget-bytes", str(b16)]),
                ("m3_8m", ["--replica-mode", "mask_file", "--replica-mask-file", str(sdir / "m3_8m.mask"), "--replica-budget-bytes", str(b8)]),
                ("m3_16m", ["--replica-mode", "mask_file", "--replica-mask-file", str(sdir / "m3_16m.mask"), "--replica-budget-bytes", str(b16)]),
            ],
        }
    if preset == "step4_sift1m":
        sdir = DATA_DIR / "scores_sift1m_mst_dfs_ef100"
        b16, b64 = 16 * 1024 * 1024, 64 * 1024 * 1024
        return {
            "dataset": "sift1m",
            "base": DATA_DIR / "sift_base.fvecs",
            "query": DATA_DIR / "sift_query_test_9000.fvecs",
            "gt": DATA_DIR / "sift_gt_test_9000.ivecs",
            "index": DATA_DIR / "sift1m_sq8_m32_efc200_mst_dfs.vsag",
            "out_dir": VSAG_DIR / "results/local_7735h/step4_m3_sift1m_mst_dfs",
            "nq": 9000,
            "cases": [
                ("none_0m", ["--replica-mode", "none"]),
                ("prefix_16m", ["--replica-mode", "prefix", "--replica-budget-bytes", str(b16)]),
                ("m1_T4096_16m", ["--replica-mode", "m1", "--replica-threshold", "4096", "--replica-budget-bytes", str(b16)]),
                ("score_freq_16m", ["--replica-mode", "freq_file", "--replica-freq-file", str(sdir / "sample_freq.bin"), "--replica-budget-bytes", str(b16)]),
                ("m2_T4096_16m", ["--replica-mode", "score_file", "--replica-score-file", str(sdir / "m2_T4096.bin"), "--replica-budget-bytes", str(b16)]),
                ("m3_16m", ["--replica-mode", "mask_file", "--replica-mask-file", str(sdir / "m3_16m.mask"), "--replica-budget-bytes", str(b16)]),
                ("prefix_64m", ["--replica-mode", "prefix", "--replica-budget-bytes", str(b64)]),
                ("m1_T4096_64m", ["--replica-mode", "m1", "--replica-threshold", "4096", "--replica-budget-bytes", str(b64)]),
                ("score_freq_64m", ["--replica-mode", "freq_file", "--replica-freq-file", str(sdir / "sample_freq.bin"), "--replica-budget-bytes", str(b64)]),
                ("m2_T4096_64m", ["--replica-mode", "score_file", "--replica-score-file", str(sdir / "m2_T4096.bin"), "--replica-budget-bytes", str(b64)]),
                ("m3_iso_64m", ["--replica-mode", "score_file", "--replica-score-file", str(sdir / "m3_iso_density.bin"), "--replica-budget-bytes", str(b64)]),
                ("m3_64m", ["--replica-mode", "mask_file", "--replica-mask-file", str(sdir / "m3_64m.mask"), "--replica-budget-bytes", str(b64)]),
            ],
        }
    if preset == "step4_sift1m_zipf":
        sdir = DATA_DIR / "scores_sift1m_zipf_mst_dfs_ef100"
        b16, b32 = 16 * 1024 * 1024, 32 * 1024 * 1024
        return {
            "dataset": "sift1m_zipf",
            "base": DATA_DIR / "sift_base.fvecs",
            "query": DATA_DIR / "sift_zipf_test_4000.fvecs",
            "gt": DATA_DIR / "sift_zipf_gt_test_4000.ivecs",
            "index": DATA_DIR / "sift1m_sq8_m32_efc200_mst_dfs.vsag",
            "out_dir": VSAG_DIR / "results/local_7735h/step4_ext_sift1m_zipf",
            "nq": 4000,
            "cases": [
                ("none_0m", ["--replica-mode", "none"]),
                ("prefix_16m", ["--replica-mode", "prefix", "--replica-budget-bytes", str(b16)]),
                ("m1_T4096_16m", ["--replica-mode", "m1", "--replica-threshold", "4096", "--replica-budget-bytes", str(b16)]),
                ("score_freq_16m", ["--replica-mode", "freq_file", "--replica-freq-file", str(sdir / "sample_freq.bin"), "--replica-budget-bytes", str(b16)]),
                ("m2_T4096_16m", ["--replica-mode", "score_file", "--replica-score-file", str(sdir / "m2_T4096.bin"), "--replica-budget-bytes", str(b16)]),
                ("m3_iso_16m", ["--replica-mode", "score_file", "--replica-score-file", str(sdir / "m3_iso_density.bin"), "--replica-budget-bytes", str(b16)]),
                ("m3_16m", ["--replica-mode", "mask_file", "--replica-mask-file", str(sdir / "m3_16m.mask"), "--replica-budget-bytes", str(b16)]),
                ("score_freq_32m", ["--replica-mode", "freq_file", "--replica-freq-file", str(sdir / "sample_freq.bin"), "--replica-budget-bytes", str(b32)]),
                ("m3_32m", ["--replica-mode", "mask_file", "--replica-mask-file", str(sdir / "m3_32m.mask"), "--replica-budget-bytes", str(b32)]),
            ],
        }
    if preset in {"step4_hd960_uniform", "step4_hd960_zipf"}:
        kind = "uniform" if preset.endswith("uniform") else "zipf"
        sdir = hd_dir / f"scores_hd960_{kind}_mst_dfs_ef100"
        b64, b128 = 64 * 1024 * 1024, 128 * 1024 * 1024
        return {
            "dataset": f"hd960_{kind}",
            "base": hd_dir / "hd960_100k_base.fvecs",
            "query": hd_dir / f"hd960_{kind}_test_3000.fvecs",
            "gt": hd_dir / f"hd960_{kind}_gt_test_3000.ivecs",
            "index": hd_dir / "hd960_100k_sq8_m32_efc200_mst_dfs.vsag",
            "out_dir": VSAG_DIR / f"results/local_7735h/step4_ext_hd960_{kind}",
            "nq": 3000,
            "cases": [
                ("none_0m", ["--replica-mode", "none"]),
                ("prefix_64m", ["--replica-mode", "prefix", "--replica-budget-bytes", str(b64)]),
                ("m1_T4096_64m", ["--replica-mode", "m1", "--replica-threshold", "4096", "--replica-budget-bytes", str(b64)]),
                ("score_freq_64m", ["--replica-mode", "freq_file", "--replica-freq-file", str(sdir / "sample_freq.bin"), "--replica-budget-bytes", str(b64)]),
                ("m2_T4096_64m", ["--replica-mode", "score_file", "--replica-score-file", str(sdir / "m2_T4096.bin"), "--replica-budget-bytes", str(b64)]),
                ("m3_iso_64m", ["--replica-mode", "score_file", "--replica-score-file", str(sdir / "m3_iso_density.bin"), "--replica-budget-bytes", str(b64)]),
                ("m3_64m", ["--replica-mode", "mask_file", "--replica-mask-file", str(sdir / "m3_64m.mask"), "--replica-budget-bytes", str(b64)]),
                ("score_freq_128m", ["--replica-mode", "freq_file", "--replica-freq-file", str(sdir / "sample_freq.bin"), "--replica-budget-bytes", str(b128)]),
                ("m3_128m", ["--replica-mode", "mask_file", "--replica-mask-file", str(sdir / "m3_128m.mask"), "--replica-budget-bytes", str(b128)]),
                ("full_prs_d1.0", ["--replica-mode", "prefix", "--replica-delta", "1.0"]),
            ],
        }
    raise ValueError(f"Unknown preset: {preset}")


def main() -> None:
    p = argparse.ArgumentParser(description="Multi-counter differential perf attribution")
    p.add_argument("--dataset", choices=sorted(DATASETS), default="sift100k")
    p.add_argument(
        "--preset",
        choices=[
            "",
            "step4_sift100k",
            "step4_sift1m",
            "step4_sift1m_zipf",
            "step4_hd960_uniform",
            "step4_hd960_zipf",
        ],
        default="",
    )
    p.add_argument("--ef", type=int, default=100)
    p.add_argument("--low", type=int, default=1)
    p.add_argument("--high", type=int, default=5)
    p.add_argument("--trials", type=int, default=3)
    p.add_argument("--out-dir", type=Path, default=None)
    args = p.parse_args()

    check_perf_allowed()
    env = make_env()

    if args.preset:
        spec = build_preset_spec(args.preset)
        ds_name = spec["dataset"]
        base_path = spec["base"]
        query_path = spec["query"]
        gt_path = spec["gt"]
        index_path = spec["index"]
        out_dir: Path = args.out_dir or spec["out_dir"]
        nq = spec["nq"]
        case_list: list[tuple[str, list[str]]] = spec["cases"]
    else:
        ds = DATASETS[args.dataset]
        ds_name = args.dataset
        base_path = ds["base"]
        query_path = DATA_DIR / "sift_query_test_9000.fvecs"
        gt_path = ds["gt"]
        index_path = ds["index"]
        out_dir = args.out_dir or ds["default_out"]
        nq = ds["nq"]
        freq_path = DATA_DIR / f"sample1k_ef{args.ef}_freq.bin"
        case_list = []
        for name, mode, delta, align, budget in ds["cases"]:
            extra = [
                "--replica-mode", mode,
                "--replica-delta", str(delta),
                "--replica-align", str(align),
                "--replica-budget-bytes", str(budget),
            ]
            if mode == "freq_file":
                extra.extend(["--replica-freq-file", str(freq_path)])
            case_list.append((name, extra))

    out_dir.mkdir(parents=True, exist_ok=True)
    rows_out = []
    raw_trials = {}
    for name, extra in case_list:
        case_dir = out_dir / "budget_sweep" / name if (out_dir / "budget_sweep" / name).is_dir() else (out_dir / name)
        base_args = [
            "--mode", "fvecs",
            "--dataset-name", ds_name,
            "--variant", name,
            "--quantization", "sq8",
            "--n", "0",
            "--nq", "0",
            "--max-degree", "32",
            "--ef-construction", "200",
            "--ef-list", str(args.ef),
            "--base", str(base_path),
            "--query", str(query_path),
            "--gt", str(gt_path),
            "--load-index", str(index_path),
        ] + extra

        print(f"[diff-perf] {ds_name}/{name} (trials={args.trials}, {args.high}-{args.low} repeats)", flush=True)
        ga, ta = measure_group_diff(base_args, EVENT_GROUPS["compute_branch_tlb"], args.low, args.high, nq, args.trials, env)
        gb, tb = measure_group_diff(base_args, EVENT_GROUPS["cache_mem"], args.low, args.high, nq, args.trials, env)

        qps_str, hit_cmp_str, fall_cmp_str = read_case_bench(case_dir)
        ghz_a = ga["cycles"] / (ga["task-clock"] * 1e6) if ga["task-clock"] > 0 else 0.0
        ghz_b = gb["cycles"] / (gb["task-clock"] * 1e6) if gb["task-clock"] > 0 else 0.0
        ipc = ga["instructions"] / ga["cycles"] if ga["cycles"] > 0 else 0.0

        row = {
            "dataset": ds_name,
            "case": name,
            "ef": args.ef,
            "trials": args.trials,
            "bench_median_qps": qps_str,
            "hit_ns_per_cmp": hit_cmp_str,
            "fallback_ns_per_cmp": fall_cmp_str,
            "diff_qps_a": f"{1000.0 / ga['task-clock']:.2f}" if ga["task-clock"] > 0 else "0.00",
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
        }
        rows_out.append(row)
        raw_trials[name] = {"compute_branch_tlb": ta, "cache_mem": tb}

    csv_out = out_dir / f"diff_perf_ef{args.ef}.csv"
    with csv_out.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows_out[0].keys()))
        writer.writeheader()
        writer.writerows(rows_out)
    (out_dir / f"diff_perf_ef{args.ef}_raw.json").write_text(json.dumps(raw_trials, indent=2), encoding="utf-8")

    print("\n=== Differential Perf Summary ===")
    for r in rows_out:
        print(
            f"{r['case']:16s} | GHz={r['ghz_a']}/{r['ghz_b']} | cyc/q={r['cyc_per_q']:>8} | "
            f"IPC={r['ipc']} | br_m={r['branch_misses_per_q']:>6} | "
            f"l1dtlb={r['l1_dtlb_misses_per_q']:>7} | l2dtlb={r['l2_dtlb_misses_per_q']:>6} | "
            f"l2m={r['l2_dc_misses_per_q']:>7} | dram_d={r['dram_dmnd_fills_per_q']:>6} | "
            f"dram_all={r['dram_any_fills_per_q']:>6}"
        )
    print(f"Saved CSV: {csv_out}")


if __name__ == "__main__":
    main()
