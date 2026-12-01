#!/usr/bin/env python3
"""Compile and run the static HGraph/SQ8 benchmark with machine-profile isolation."""

from __future__ import annotations

import argparse
import csv
from datetime import datetime
import hashlib
import json
import os
from pathlib import Path
import platform
import socket
import statistics
import subprocess
from zoneinfo import ZoneInfo


ROOT = Path(__file__).resolve().parents[2]
VSAG_DIR = Path(__file__).resolve().parent
VENDOR_VSAG = ROOT / "experiments/vendor/vsag"
BUILD_VSAG = ROOT / "experiments/build/vsag"
BINARY = BUILD_VSAG / "bench_hgraph"
SOURCE = VSAG_DIR / "bench_hgraph.cpp"
PROFILES_DIR = VSAG_DIR / "profiles"


def compile_benchmark() -> None:
    lib_dir = BUILD_VSAG / "src"
    if not (lib_dir / "libvsag.so").is_file():
        raise RuntimeError("Missing libvsag.so; run bash experiments/vsag/build.sh first")
    if BINARY.is_file() and BINARY.stat().st_mtime >= SOURCE.stat().st_mtime:
        return
    cmd = [
        "g++",
        "-std=c++17",
        "-O3",
        "-DNDEBUG",
        str(SOURCE),
        f"-I{VENDOR_VSAG / 'include'}",
        f"-L{lib_dir}",
        f"-Wl,-rpath,{lib_dir}",
        "-lvsag",
        "-o",
        str(BINARY),
    ]
    print("[build]", " ".join(cmd), flush=True)
    subprocess.run(cmd, check=True)


def load_profile(name: str) -> dict:
    path = PROFILES_DIR / f"{name}.json"
    if not path.is_file():
        raise FileNotFoundError(f"Profile not found: {path}")
    return json.loads(path.read_text(encoding="utf-8"))


def cpu_bind_prefix(profile: dict) -> list[str]:
    bind = profile.get("cpu_bind", {})
    tool = bind.get("tool", "none")
    if tool == "taskset":
        return ["taskset", "-c", str(bind["cores"])]
    if tool == "numactl":
        prefix = ["numactl"]
        if "cpunodebind" in bind:
            prefix.append(f"--cpunodebind={bind['cpunodebind']}")
        if "membind" in bind:
            prefix.append(f"--membind={bind['membind']}")
        if "physcpubind" in bind:
            prefix.append(f"--physcpubind={bind['physcpubind']}")
        return prefix
    return []


def summarize_csv(csv_path: Path, summary_path: Path) -> list[dict]:
    with csv_path.open("r", encoding="utf-8", newline="") as f:
        rows = list(csv.DictReader(f))
    by_ef: dict[int, list[dict]] = {}
    for row in rows:
        by_ef.setdefault(int(row["ef_search"]), []).append(row)

    summary_rows = []
    for ef, group in sorted(by_ef.items()):
        summary_rows.append(
            {
                "dataset": group[0]["dataset"],
                "variant": group[0]["variant"],
                "quantization": group[0]["quantization"],
                "max_degree": int(group[0]["max_degree"]),
                "ef_construction": int(group[0]["ef_construction"]),
                "ef_search": ef,
                "n": int(group[0]["n"]),
                "nq": int(group[0]["nq"]),
                "dim": int(group[0]["dim"]),
                "recall_at_10": statistics.median(float(r["recall_at_k"]) for r in group),
                "median_qps": statistics.median(float(r["qps"]) for r in group),
                "median_mean_us": statistics.median(float(r["mean_us"]) for r in group),
                "median_p50_us": statistics.median(float(r["p50_us"]) for r in group),
                "median_p95_us": statistics.median(float(r["p95_us"]) for r in group),
                "mean_dist_cmp": statistics.median(float(r["mean_dist_cmp"]) for r in group),
                "mean_hops": statistics.median(float(r["mean_hops"]) for r in group),
                "mean_replica_hits": statistics.median(float(r.get("mean_replica_hits", 0.0)) for r in group),
                "mean_replica_fallbacks": statistics.median(float(r.get("mean_replica_fallbacks", 0.0)) for r in group),
                "index_mem_bytes": int(group[0]["index_mem_bytes"]),
            }
        )

    if summary_rows:
        with summary_path.open("w", encoding="utf-8", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=list(summary_rows[0].keys()))
            writer.writeheader()
            writer.writerows(summary_rows)
    return summary_rows


def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Run static HGraph/SQ8 baseline benchmark")
    p.add_argument("--profile", default="local_7735h")
    p.add_argument("--run-name", default="")
    p.add_argument("--mode", choices=["synthetic", "fvecs"], default="synthetic")
    p.add_argument("--dataset-name", default="synthetic_20k")
    p.add_argument("--variant", default="hgraph_sq8_baseline")
    p.add_argument("--quantization", default="sq8")
    p.add_argument("--n", type=int, default=None, help="Base count (default: 20000 for synthetic, all for fvecs)")
    p.add_argument("--nq", type=int, default=None, help="Query count (default: 300 for synthetic, all for fvecs)")
    p.add_argument("--query-offset", type=int, default=0)
    p.add_argument("--dim", type=int, default=128)
    p.add_argument("--seed", type=int, default=20261109)
    p.add_argument("--max-degree", type=int, default=26)
    p.add_argument("--ef-construction", type=int, default=100)
    p.add_argument("--build-threads", type=int, default=0)
    p.add_argument("--ef-list", default="32,64,100,128,256")
    p.add_argument("--repeats", type=int, default=3)
    p.add_argument("--warmup", type=int, default=1)
    p.add_argument("--data-cache", default="")
    p.add_argument("--base", default="")
    p.add_argument("--query", default="")
    p.add_argument("--gt", default="")
    p.add_argument("--save-index", default="")
    p.add_argument("--load-index", default="")
    p.add_argument("--save-ids", action="store_true")
    p.add_argument("--perf-ef", type=int, default=0, help="Optional single ef for separate perf stat pass")
    p.add_argument("--replica-mode", default="none")
    p.add_argument("--replica-delta", type=float, default=0.0)
    p.add_argument("--replica-align", type=int, default=64)
    return p.parse_args()


def main() -> None:
    args = parse_args()
    profile = load_profile(args.profile)
    compile_benchmark()

    stamp = datetime.now(ZoneInfo("Asia/Shanghai")).strftime("%Y%m%d_%H%M%S")
    run_name = args.run_name or f"{args.dataset_name}_{stamp}"
    out_dir = VSAG_DIR / "results" / args.profile / run_name
    out_dir.mkdir(parents=True, exist_ok=True)

    csv_path = out_dir / "bench.csv"
    summary_csv_path = out_dir / "summary.csv"
    build_summary_path = out_dir / "build_summary.json"
    ids_dir = out_dir / "ids"

    n_arg = args.n if args.n is not None else (20000 if args.mode == "synthetic" else 0)
    nq_arg = args.nq if args.nq is not None else (300 if args.mode == "synthetic" else 0)

    build_threads = args.build_threads or int(profile.get("default_build_threads", 1))
    data_cache = args.data_cache
    if args.mode == "synthetic" and not data_cache:
        data_cache = str(ROOT / "experiments/data" / f"{args.dataset_name}_{n_arg}_{nq_arg}_{args.dim}.bin")

    env = dict(os.environ, OMP_NUM_THREADS="1", OPENBLAS_NUM_THREADS="1")
    lib_dir = str(BUILD_VSAG / "src")
    env["LD_LIBRARY_PATH"] = f"{lib_dir}:{env['LD_LIBRARY_PATH']}" if env.get("LD_LIBRARY_PATH") else lib_dir

    effective_load_index = args.load_index
    if args.save_index and not args.load_index and not Path(args.save_index).is_file():
        build_env = dict(os.environ)
        build_env["LD_LIBRARY_PATH"] = env["LD_LIBRARY_PATH"]
        build_cmd = [
            str(BINARY),
            "--mode", args.mode,
            "--dataset-name", args.dataset_name,
            "--variant", args.variant,
            "--quantization", args.quantization,
            "--n", str(n_arg),
            "--dim", str(args.dim),
            "--seed", str(args.seed),
            "--max-degree", str(args.max_degree),
            "--ef-construction", str(args.ef_construction),
            "--build-threads", str(build_threads),
            "--build-only",
            "--save-index", args.save_index,
            "--summary-json", str(out_dir / "build_only_summary.json"),
        ]
        if data_cache:
            build_cmd.extend(["--data-cache", data_cache])
        if args.base:
            build_cmd.extend(["--base", args.base])
        print("[prebuild]", " ".join(build_cmd), flush=True)
        b_proc = subprocess.run(build_cmd, env=build_env, text=True, capture_output=True, check=True)
        (out_dir / "prebuild.stderr.log").write_text(b_proc.stderr, encoding="utf-8")
        effective_load_index = args.save_index
    elif args.save_index and not args.load_index and Path(args.save_index).is_file():
        effective_load_index = args.save_index

    cmd = cpu_bind_prefix(profile) + [
        str(BINARY),
        "--mode", args.mode,
        "--dataset-name", args.dataset_name,
        "--variant", args.variant,
        "--quantization", args.quantization,
        "--n", str(n_arg),
        "--nq", str(nq_arg),
        "--query-offset", str(args.query_offset),
        "--dim", str(args.dim),
        "--seed", str(args.seed),
        "--max-degree", str(args.max_degree),
        "--ef-construction", str(args.ef_construction),
        "--build-threads", str(build_threads),
        "--ef-list", args.ef_list,
        "--repeats", str(args.repeats),
        "--warmup", str(args.warmup),
        "--replica-mode", args.replica_mode,
        "--replica-delta", str(args.replica_delta),
        "--replica-align", str(args.replica_align),
        "--csv-out", str(csv_path),
        "--summary-json", str(build_summary_path),
    ]
    if data_cache:
        cmd.extend(["--data-cache", data_cache])
    if args.base:
        cmd.extend(["--base", args.base])
    if args.query:
        cmd.extend(["--query", args.query])
    if args.gt:
        cmd.extend(["--gt", args.gt])
    if effective_load_index:
        cmd.extend(["--load-index", effective_load_index])
    elif args.save_index:
        cmd.extend(["--save-index", args.save_index])
    if args.save_ids:
        cmd.extend(["--save-ids-dir", str(ids_dir)])

    print("[run]", " ".join(cmd), flush=True)
    proc = subprocess.run(cmd, env=env, text=True, capture_output=True, check=True)
    (out_dir / "bench.stderr.log").write_text(proc.stderr, encoding="utf-8")

    summary_rows = summarize_csv(csv_path, summary_csv_path)

    perf_output = None
    if args.perf_ef > 0:
        events = ",".join(profile.get("perf_events", ["cycles", "instructions", "cache-misses"]))
        perf_csv = out_dir / f"perf_ef{args.perf_ef}.csv"
        perf_cmd = (
            cpu_bind_prefix(profile)
            + ["perf", "stat", "-e", events, "--", str(BINARY)]
            + [
                "--mode", args.mode,
                "--dataset-name", args.dataset_name,
                "--variant", args.variant,
                "--quantization", args.quantization,
                "--n", str(n_arg),
                "--nq", str(nq_arg),
                "--query-offset", str(args.query_offset),
                "--dim", str(args.dim),
                "--seed", str(args.seed),
                "--max-degree", str(args.max_degree),
                "--ef-construction", str(args.ef_construction),
                "--build-threads", str(build_threads),
                "--profile-ef", str(args.perf_ef),
                "--warmup", str(args.warmup),
                "--replica-mode", args.replica_mode,
                "--replica-delta", str(args.replica_delta),
                "--replica-align", str(args.replica_align),
                "--csv-out", str(perf_csv),
            ]
        )
        if data_cache:
            perf_cmd.extend(["--data-cache", data_cache])
        if args.base:
            perf_cmd.extend(["--base", args.base])
        if args.query:
            perf_cmd.extend(["--query", args.query])
        if args.gt:
            perf_cmd.extend(["--gt", args.gt])
        if effective_load_index:
            perf_cmd.extend(["--load-index", effective_load_index])
        print("[perf]", " ".join(perf_cmd), flush=True)
        p_res = subprocess.run(perf_cmd, env=env, text=True, capture_output=True)
        perf_output = p_res.stderr
        (out_dir / f"perf_ef{args.perf_ef}.txt").write_text(p_res.stderr, encoding="utf-8")

    vendor_diff = subprocess.check_output(["git", "-C", str(VENDOR_VSAG), "diff"], text=True)
    metadata = {
        "timestamp": stamp,
        "hostname": socket.gethostname(),
        "platform": platform.platform(),
        "profile": profile,
        "vsag_commit": subprocess.check_output(["git", "-C", str(VENDOR_VSAG), "rev-parse", "HEAD"], text=True).strip(),
        "vsag_vendor_diff_sha256": hashlib.sha256(vendor_diff.encode("utf-8")).hexdigest(),
        "repo_commit": subprocess.check_output(["git", "-C", str(ROOT), "rev-parse", "HEAD"], text=True).strip(),
        "command": cmd,
        "build_summary": json.loads(build_summary_path.read_text(encoding="utf-8")),
    }
    (out_dir / "metadata.json").write_text(json.dumps(metadata, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    print("\n=== Summary (median across repeats) ===")
    for row in summary_rows:
        print(
            f"ef={row['ef_search']:>3} | Recall@10={row['recall_at_10']:.4f} | "
            f"QPS={row['median_qps']:8.1f} | mean={row['median_mean_us']:7.1f} us | "
            f"p95={row['median_p95_us']:7.1f} us | dist_cmp={row['mean_dist_cmp']:6.1f} | "
            f"hops={row['mean_hops']:5.1f}"
        )
    print(f"\nSaved results to: {out_dir}")
    if perf_output:
        print("\n=== Perf Output (includes index load/build + search) ===")
        print(perf_output.strip())


if __name__ == "__main__":
    main()
