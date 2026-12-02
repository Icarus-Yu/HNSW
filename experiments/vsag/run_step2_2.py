#!/usr/bin/env python3
"""Step 2.2 controlled ablation on SIFT1M: 64B vs 512B align, bucket timing, score_freq, perf."""

from __future__ import annotations

import argparse
import csv
import json
import os
from pathlib import Path
import re
import statistics
import subprocess


ROOT = Path(__file__).resolve().parents[2]
VSAG_DIR = Path(__file__).resolve().parent
BUILD_VSAG = ROOT / "experiments/build/vsag"
BINARY = BUILD_VSAG / "bench_hgraph"
DATA_DIR = ROOT / "experiments/data/sift1m"
PROFILE_PATH = VSAG_DIR / "profiles/local_7735h.json"


def make_env() -> dict[str, str]:
    env = dict(os.environ, OMP_NUM_THREADS="1", OPENBLAS_NUM_THREADS="1")
    lib_dir = str(BUILD_VSAG / "src")
    env["LD_LIBRARY_PATH"] = f"{lib_dir}:{env['LD_LIBRARY_PATH']}" if env.get("LD_LIBRARY_PATH") else lib_dir
    return env


def can_perf() -> bool:
    try:
        return int(Path("/proc/sys/kernel/perf_event_paranoid").read_text().strip()) <= 1
    except Exception:
        return False


def parse_perf_stderr(text: str) -> dict[str, str]:
    out = {}
    for key in ["cycles", "instructions", "cache-misses", "ls_dmnd_fills_from_sys.mem_io_local"]:
        m = re.search(rf"^\s*([0-9,]+)\s+{re.escape(key)}\b", text, re.MULTILINE)
        out[key] = m.group(1).replace(",", "") if m else ""
    return out


def ensure_sample_freq(freq_path: Path, ef: int, env: dict[str, str]) -> None:
    if freq_path.is_file() and freq_path.stat().st_size == 1_000_000 * 8:
        print(f"[freq] Reusing existing sample freq file: {freq_path}", flush=True)
        return
    cmd = [
        "taskset", "-c", "2",
        str(BINARY),
        "--mode", "fvecs",
        "--dataset-name", "sift1m",
        "--n", "0",
        "--nq", "0",
        "--max-degree", "32",
        "--ef-construction", "200",
        "--ef-list", str(ef),
        "--base", str(DATA_DIR / "sift_base.fvecs"),
        "--query", str(DATA_DIR / "sift_query_sample_1000.fvecs"),
        "--gt", str(DATA_DIR / "sift_gt_sample_1000.ivecs"),
        "--load-index", str(DATA_DIR / "sift1m_sq8_m32_efc200.vsag"),
        "--sample-freq-out", str(freq_path),
    ]
    print("[freq] Sampling 1,000 queries for score_freq...", flush=True)
    proc = subprocess.run(cmd, env=env, text=True, capture_output=True, check=True)
    print(proc.stderr.strip(), flush=True)


def run_case(
    name: str,
    mode: str,
    delta: float,
    align: int,
    budget_bytes: int,
    freq_file: Path | None,
    ef: int,
    repeats: int,
    warmup: int,
    out_dir: Path,
    env: dict[str, str],
    perf_events: list[str] | None,
) -> dict:
    case_dir = out_dir / name
    case_dir.mkdir(parents=True, exist_ok=True)
    csv_path = case_dir / "bench.csv"
    summary_path = case_dir / "build_summary.json"

    base_args = [
        "--mode", "fvecs",
        "--dataset-name", "sift1m",
        "--variant", name,
        "--quantization", "sq8",
        "--n", "0",
        "--nq", "0",
        "--max-degree", "32",
        "--ef-construction", "200",
        "--warmup", str(warmup),
        "--replica-mode", mode,
        "--replica-delta", str(delta),
        "--replica-align", str(align),
        "--replica-budget-bytes", str(budget_bytes),
        "--base", str(DATA_DIR / "sift_base.fvecs"),
        "--query", str(DATA_DIR / "sift_query_test_9000.fvecs"),
        "--gt", str(DATA_DIR / "sift_gt_test_9000.ivecs"),
        "--load-index", str(DATA_DIR / "sift1m_sq8_m32_efc200.vsag"),
    ]
    if freq_file is not None:
        base_args.extend(["--replica-freq-file", str(freq_file)])

    timed_cmd = (
        ["taskset", "-c", "2", str(BINARY)]
        + base_args
        + [
            "--ef-list", str(ef),
            "--repeats", str(repeats),
            "--bucket-timing",
            "--csv-out", str(csv_path),
            "--summary-json", str(summary_path),
        ]
    )
    print(f"[run] {name} (mode={mode}, delta={delta}, align={align}, budget={budget_bytes})", flush=True)
    proc = subprocess.run(timed_cmd, env=env, text=True, capture_output=True, check=True)
    (case_dir / "stderr.log").write_text(proc.stderr, encoding="utf-8")

    with csv_path.open("r", encoding="utf-8", newline="") as f:
        rows = list(csv.DictReader(f))
    summary = json.loads(summary_path.read_text(encoding="utf-8"))
    rs = summary.get("replica_stats", {})
    bt = summary.get("bucket_timing", [{}])[0]

    perf_stats = {"cycles": "", "instructions": "", "cache-misses": "", "ls_dmnd_fills_from_sys.mem_io_local": ""}
    if perf_events:
        perf_csv = case_dir / "perf.csv"
        perf_cmd = (
            ["taskset", "-c", "2", "perf", "stat", "-e", ",".join(perf_events), "--", str(BINARY)]
            + base_args
            + ["--profile-ef", str(ef), "--csv-out", str(perf_csv)]
        )
        p_res = subprocess.run(perf_cmd, env=env, text=True, capture_output=True, check=True)
        (case_dir / "perf.txt").write_text(p_res.stderr, encoding="utf-8")
        perf_stats = parse_perf_stderr(p_res.stderr)

    return {
        "case": name,
        "mode": mode,
        "delta": delta,
        "align": align,
        "num_selected": rs.get("replica_num_selected", 0),
        "replica_bytes": rs.get("replica_bytes", 0),
        "recall_at_10": statistics.median(float(r["recall_at_k"]) for r in rows),
        "median_qps": statistics.median(float(r["qps"]) for r in rows),
        "median_mean_us": statistics.median(float(r["mean_us"]) for r in rows),
        "median_p95_us": statistics.median(float(r["p95_us"]) for r in rows),
        "mean_replica_hits": float(rows[0]["mean_replica_hits"]),
        "mean_replica_fallbacks": float(rows[0]["mean_replica_fallbacks"]),
        "hit_ns_per_exp": float(bt.get("hit_ns_per_exp", 0.0)),
        "fallback_ns_per_exp": float(bt.get("fallback_ns_per_exp", 0.0)),
        "hit_ns_per_cmp": float(bt.get("hit_ns_per_cmp", 0.0)),
        "fallback_ns_per_cmp": float(bt.get("fallback_ns_per_cmp", 0.0)),
        "perf_cycles": perf_stats["cycles"],
        "perf_instructions": perf_stats["instructions"],
        "perf_cache_misses": perf_stats["cache-misses"],
        "perf_dram_fills": perf_stats["ls_dmnd_fills_from_sys.mem_io_local"],
    }


def main() -> None:
    p = argparse.ArgumentParser(description="Run Step 2.2 SIFT1M controlled ablation")
    p.add_argument("--ef", type=int, default=100)
    p.add_argument("--repeats", type=int, default=5)
    p.add_argument("--warmup", type=int, default=2)
    p.add_argument("--skip-perf", action="store_true")
    p.add_argument("--only-perf", action="store_true")
    p.add_argument("--run-name", default="step2_2_sift1m_ablation_ef100")
    args = p.parse_args()

    env = make_env()
    profile = json.loads(PROFILE_PATH.read_text(encoding="utf-8"))
    perf_events = None
    if not args.skip_perf and can_perf():
        perf_events = profile.get("perf_events")
    elif not args.skip_perf:
        print("[warn] perf_event_paranoid > 1; skipping perf stat in this run.", flush=True)

    freq_path = DATA_DIR / f"sample1k_ef{args.ef}_freq.bin"
    ensure_sample_freq(freq_path, args.ef, env)

    out_dir = VSAG_DIR / "results/local_7735h" / args.run_name
    out_dir.mkdir(parents=True, exist_ok=True)
    summary_csv = out_dir / "ablation_summary.csv"

    if args.only_perf:
        if not perf_events:
            raise RuntimeError("perf_event_paranoid > 1; run sudo sysctl kernel.perf_event_paranoid=1 first")
        with summary_csv.open("r", encoding="utf-8", newline="") as f:
            existing = list(csv.DictReader(f))
        for row in existing:
            name = row["case"]
            mode = row["mode"]
            delta = float(row["delta"])
            align = int(row["align"])
            budget = int(row["replica_bytes"]) if mode == "freq_file" else 0
            case_dir = out_dir / name
            base_args = [
                "--mode", "fvecs",
                "--dataset-name", "sift1m",
                "--variant", name,
                "--quantization", "sq8",
                "--n", "0",
                "--nq", "0",
                "--max-degree", "32",
                "--ef-construction", "200",
                "--warmup", str(args.warmup),
                "--replica-mode", mode,
                "--replica-delta", str(delta),
                "--replica-align", str(align),
                "--replica-budget-bytes", str(budget),
                "--base", str(DATA_DIR / "sift_base.fvecs"),
                "--query", str(DATA_DIR / "sift_query_test_9000.fvecs"),
                "--gt", str(DATA_DIR / "sift_gt_test_9000.ivecs"),
                "--load-index", str(DATA_DIR / "sift1m_sq8_m32_efc200.vsag"),
            ]
            if mode == "freq_file":
                base_args.extend(["--replica-freq-file", str(freq_path)])
            perf_csv = case_dir / "perf.csv"
            perf_cmd = (
                ["taskset", "-c", "2", "perf", "stat", "-e", ",".join(perf_events), "--", str(BINARY)]
                + base_args
                + ["--profile-ef", str(args.ef), "--csv-out", str(perf_csv)]
            )
            print(f"[perf] {name}", flush=True)
            p_res = subprocess.run(perf_cmd, env=env, text=True, capture_output=True, check=True)
            (case_dir / "perf.txt").write_text(p_res.stderr, encoding="utf-8")
            ps = parse_perf_stderr(p_res.stderr)
            row["perf_cycles"] = ps["cycles"]
            row["perf_instructions"] = ps["instructions"]
            row["perf_cache_misses"] = ps["cache-misses"]
            row["perf_dram_fills"] = ps["ls_dmnd_fills_from_sys.mem_io_local"]
        with summary_csv.open("w", encoding="utf-8", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=list(existing[0].keys()))
            writer.writeheader()
            writer.writerows(existing)
        print(f"[done] Updated perf stats in {summary_csv}")
        return

    # First run baseline and prefix cases to capture exact replica byte sizes
    cases = [
        ("none_d0.0", "none", 0.0, 64, 0, None),
        ("prefix_d0.1_a64", "prefix", 0.1, 64, 0, None),
        ("prefix_d0.2_a64", "prefix", 0.2, 64, 0, None),
        ("prefix_d0.5_a64", "prefix", 0.5, 64, 0, None),
        ("prefix_d1.0_a64", "prefix", 1.0, 64, 0, None),
        ("prefix_d0.1_a512", "prefix", 0.1, 512, 0, None),
        ("prefix_d0.2_a512", "prefix", 0.2, 512, 0, None),
        ("prefix_d0.5_a512", "prefix", 0.5, 512, 0, None),
        # score_freq sweep across L3 boundary (16 MiB) and matched prefix budgets
        ("freq_8MiB_a64", "freq_file", 0.0, 64, 8 * 1024 * 1024, freq_path),
        ("freq_16MiB_a64", "freq_file", 0.0, 64, 16 * 1024 * 1024, freq_path),
        ("freq_32MiB_a64", "freq_file", 0.0, 64, 32 * 1024 * 1024, freq_path),
        ("freq_64MiB_a64", "freq_file", 0.0, 64, 64 * 1024 * 1024, freq_path),
        ("freq_128MiB_a64", "freq_file", 0.0, 64, 128 * 1024 * 1024, freq_path),
    ]

    results = []
    prefix_bytes: dict[str, int] = {}
    for name, mode, delta, align, budget, fp in cases:
        res = run_case(name, mode, delta, align, budget, fp, args.ef, args.repeats, args.warmup, out_dir, env, perf_events)
        results.append(res)
        if name in {"prefix_d0.1_a64", "prefix_d0.2_a64", "prefix_d0.5_a64"}:
            prefix_bytes[name] = int(res["replica_bytes"])

    for pname, tag in [("prefix_d0.1_a64", "match_d0.1"), ("prefix_d0.2_a64", "match_d0.2"), ("prefix_d0.5_a64", "match_d0.5")]:
        b = prefix_bytes[pname]
        res = run_case(f"freq_{tag}_a64", "freq_file", 0.0, 64, b, freq_path, args.ef, args.repeats, args.warmup, out_dir, env, perf_events)
        results.append(res)

    with summary_csv.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(results[0].keys()))
        writer.writeheader()
        writer.writerows(results)

    print("\n=== Step 2.2 SIFT1M Ablation Summary ===")
    for r in results:
        mib = r["replica_bytes"] / (1024 * 1024)
        print(
            f"{r['case']:18s} | {mib:7.1f} MiB | sel={r['num_selected']:>7} | "
            f"QPS={r['median_qps']:7.1f} | hits={r['mean_replica_hits']:5.1f} | "
            f"hit_ns/exp={r['hit_ns_per_exp']:6.1f} | fall_ns/exp={r['fallback_ns_per_exp']:6.1f} | "
            f"dram_fills={r['perf_dram_fills'] or 'N/A'}"
        )
    print(f"\nSaved ablation summary to: {summary_csv}")


if __name__ == "__main__":
    main()
