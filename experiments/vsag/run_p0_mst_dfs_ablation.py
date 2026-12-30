#!/usr/bin/env python3
"""P0 ablation: compare mst, mst_dfs (heavy-first), mst_dfs_orig (plain preorder),
and mst_dfs_min (light-first) on the exact same SIFT1M MST, root, and queries.
"""

from __future__ import annotations

import csv
import json
import os
from pathlib import Path
import statistics
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]
VSAG_DIR = Path(__file__).resolve().parent
BUILD_VSAG = ROOT / "experiments/build/vsag"
BENCH_BIN = BUILD_VSAG / "bench_hgraph"
REPLAY_BIN = BUILD_VSAG / "replay_lru"
DATA_DIR = ROOT / "experiments/data/sift1m"
OUT_DIR = VSAG_DIR / "results/local_7735h/p0_mst_dfs_ablation_sift1m"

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


def make_env() -> dict[str, str]:
    env = dict(os.environ, OMP_NUM_THREADS="1", OPENBLAS_NUM_THREADS="1")
    lib_dir = str(BUILD_VSAG / "src")
    env["LD_LIBRARY_PATH"] = (
        f"{lib_dir}:{env['LD_LIBRARY_PATH']}" if env.get("LD_LIBRARY_PATH") else lib_dir
    )
    return env


def run_reorder(base_idx: Path, out_idx: Path, mode: str, summary_json: Path, env: dict[str, str]) -> dict:
    cmd = [
        "taskset", "-c", "2",
        str(BENCH_BIN),
        "--mode", "fvecs",
        "--dataset-name", "sift1m",
        "--quantization", "sq8",
        "--n", "0", "--max-degree", "32", "--ef-construction", "200",
        "--build-only", "--reorder-mode", mode,
        "--base", str(DATA_DIR / "sift_base.fvecs"),
        "--load-index", str(base_idx),
        "--save-index", str(out_idx),
        "--summary-json", str(summary_json),
    ]
    print(f"[reorder] {mode} -> {out_idx.name}", flush=True)
    subprocess.run(cmd, env=env, text=True, capture_output=True, check=True)
    return json.loads(summary_json.read_text(encoding="utf-8"))


def run_bench(idx_path: Path, label: str, repeats: int, warmup: int, env: dict[str, str],
              save_ids: bool = False, trace_prefix: Path | None = None) -> tuple[list[dict], dict]:
    cdir = OUT_DIR / "bench" / label
    cdir.mkdir(parents=True, exist_ok=True)
    csv_path = cdir / "bench.csv"
    sum_path = cdir / "summary.json"
    cmd = [
        "taskset", "-c", "2",
        str(BENCH_BIN),
        "--mode", "fvecs",
        "--dataset-name", "sift1m",
        "--variant", label,
        "--quantization", "sq8",
        "--n", "0", "--nq", "0",
        "--max-degree", "32", "--ef-construction", "200",
        "--ef-list", "100",
        "--repeats", str(repeats),
        "--warmup", str(warmup),
        "--base", str(DATA_DIR / "sift_base.fvecs"),
        "--query", str(DATA_DIR / "sift_query_test_9000.fvecs"),
        "--gt", str(DATA_DIR / "sift_gt_test_9000.ivecs"),
        "--load-index", str(idx_path),
        "--csv-out", str(csv_path),
        "--summary-json", str(sum_path),
    ]
    if save_ids:
        cmd.extend(["--save-ids-dir", str(cdir / "ids")])
    if trace_prefix is not None:
        cmd.extend(["--trace-out", str(trace_prefix)])
    print(f"[bench] {label} (repeats={repeats}, warmup={warmup})", flush=True)
    subprocess.run(cmd, env=env, text=True, capture_output=True, check=True)
    if trace_prefix is not None:
        return [], {}
    with csv_path.open("r", encoding="utf-8", newline="") as f:
        rows = list(csv.DictReader(f))
    return rows, json.loads(sum_path.read_text(encoding="utf-8"))


def run_lru(trace_prefix: Path, label: str, env: dict[str, str]) -> dict:
    out_csv = OUT_DIR / "lru" / f"{label}_16mib.csv"
    out_csv.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        str(REPLAY_BIN),
        "--trace-prefix", str(trace_prefix),
        "--cache-mibs", "16",
        "--ways", "16",
        "--deltas", "0",
        "--include-graph", "1",
        "--include-meta", "1",
        "--pipt-hash", "1",
        "--csv-out", str(out_csv),
    ]
    print(f"[lru] {label} (16 MiB, 16-way)", flush=True)
    subprocess.run(cmd, env=env, text=True, capture_output=True, check=True)
    with out_csv.open("r", encoding="utf-8", newline="") as f:
        rows = list(csv.DictReader(f))
    return rows[0] if rows else {}


def run_perf_stat(idx_path: Path, events: list[str], repeats: int, env: dict[str, str]) -> dict[str, float]:
    base_args = [
        "--mode", "fvecs",
        "--dataset-name", "sift1m",
        "--quantization", "sq8",
        "--n", "0", "--nq", "0",
        "--max-degree", "32", "--ef-construction", "200",
        "--ef-list", "100",
        "--warmup", "0",
        "--repeats", str(repeats),
        "--base", str(DATA_DIR / "sift_base.fvecs"),
        "--query", str(DATA_DIR / "sift_query_test_9000.fvecs"),
        "--gt", str(DATA_DIR / "sift_gt_test_9000.ivecs"),
        "--load-index", str(idx_path),
    ]
    cmd = (
        ["taskset", "-c", "2", "perf", "stat", "-x,", "-e", ",".join(events), "--", str(BENCH_BIN)]
        + base_args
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
    return parsed


def measure_diff_perf(idx_path: Path, label: str, trials: int, env: dict[str, str]) -> dict[str, float]:
    nq = 9000
    low, high = 1, 5
    denom = float((high - low) * nq)
    out: dict[str, float] = {}
    for gname, events in EVENT_GROUPS.items():
        print(f"[perf] {label} / {gname} ({trials} trials)", flush=True)
        trows = []
        for _ in range(trials):
            p_low = run_perf_stat(idx_path, events, low, env)
            p_high = run_perf_stat(idx_path, events, high, env)
            trows.append({e: (p_high[e] - p_low[e]) / denom for e in events})
        for e in events:
            out[f"{gname}:{e}"] = statistics.median(r[e] for r in trows)
    tc_ms = out["compute_branch_tlb:task-clock"]
    out["diff_qps_a"] = 1000.0 / tc_ms if tc_ms > 0 else 0.0
    out["cyc_per_q"] = out["compute_branch_tlb:cycles"]
    out["ipc"] = out["compute_branch_tlb:instructions"] / out["cyc_per_q"] if out["cyc_per_q"] > 0 else 0.0
    out["l2_dtlb_per_q"] = out["compute_branch_tlb:l2_dtlb_misses"]
    out["dram_dmnd_per_q"] = out["cache_mem:ls_dmnd_fills_from_sys.mem_io_local"]
    out["dram_any_per_q"] = out["cache_mem:ls_any_fills_from_sys.mem_io_local"]
    out["cache_misses_per_q"] = out["cache_mem:cache-misses"]
    return out


def main() -> int:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    env = make_env()

    orig_idx = DATA_DIR / "sift1m_sq8_m32_efc200.vsag"
    mst_idx = DATA_DIR / "sift1m_sq8_m32_efc200_mst.vsag"
    mst_dfs_idx = DATA_DIR / "sift1m_sq8_m32_efc200_mst_dfs.vsag"
    mst_dfs_orig_idx = DATA_DIR / "sift1m_sq8_m32_efc200_mst_dfs_orig.vsag"
    mst_dfs_min_idx = DATA_DIR / "sift1m_sq8_m32_efc200_mst_dfs_min.vsag"

    # 1. Generate new reorder indices from the exact same orig_idx
    rdir = OUT_DIR / "reorder"
    rdir.mkdir(parents=True, exist_ok=True)
    reorder_stats = {}
    for mode, target in [
        ("mst_dfs", rdir / "tmp_mst_dfs.vsag"),
        ("mst_dfs_orig", mst_dfs_orig_idx),
        ("mst_dfs_min", mst_dfs_min_idx),
    ]:
        sjson = rdir / f"{mode}.json"
        if not sjson.is_file() or (mode != "mst_dfs" and not target.is_file()):
            info = run_reorder(orig_idx, target, mode, sjson, env)
        else:
            info = json.loads(sjson.read_text(encoding="utf-8"))
        reorder_stats[mode] = info.get("reorder", info)
        if mode == "mst_dfs" and target.exists():
            target.unlink()

    # 2. Check perf permission
    paranoid = int(Path("/proc/sys/kernel/perf_event_paranoid").read_text().strip())
    perf_ok = paranoid <= 1
    if not perf_ok:
        print(f"[warn] perf_event_paranoid={paranoid} (>1): skipping hardware perf counters.", flush=True)

    modes = [
        ("orig_none", orig_idx),
        ("mst", mst_idx),
        ("mst_dfs_orig", mst_dfs_orig_idx),
        ("mst_dfs_min", mst_dfs_min_idx),
        ("mst_dfs", mst_dfs_idx),
    ]

    summary_rows = []
    ref_ids = None
    ref_dist = None

    for label, idx_path in modes:
        rows, _ = run_bench(idx_path, label, repeats=5, warmup=1, env=env, save_ids=True)
        ids_bytes = (OUT_DIR / "bench" / label / "ids" / f"{label}_ef100.ids").read_bytes()
        med_qps = statistics.median(float(r["qps"]) for r in rows)
        med_dist = statistics.median(float(r["mean_dist_cmp"]) for r in rows)
        med_rec = statistics.median(float(r["recall_at_k"]) for r in rows)
        if ref_ids is None:
            ref_ids = ids_bytes
            ref_dist = med_dist
            ids_eq = True
            dist_eq = True
        else:
            ids_eq = (ids_bytes == ref_ids)
            dist_eq = abs(med_dist - ref_dist) < 1e-6

        trace_prefix = OUT_DIR / "traces" / label
        trace_prefix.parent.mkdir(parents=True, exist_ok=True)
        if not Path(f"{trace_prefix}.trace.bin").is_file():
            run_bench(idx_path, f"{label}_trace", repeats=1, warmup=0, env=env,
                      save_ids=False, trace_prefix=trace_prefix)
        lru_row = run_lru(trace_prefix, label, env)

        row = {
            "mode": label,
            "ids_eq": ids_eq,
            "dist_eq": dist_eq,
            "recall_at_10": med_rec,
            "mean_dist_cmp": med_dist,
            "median_qps_5r": round(med_qps, 2),
            "lru_main_hit_rate": lru_row.get("main_hit_rate", ""),
            "lru_main_misses": lru_row.get("main_misses", ""),
        }
        rs = reorder_stats.get(label, {})
        after = rs.get("after", {})
        if after:
            row["mean_id_gap"] = round(after.get("mean_id_gap", 0.0), 2)
            row["mean_byte_gap"] = round(after.get("mean_byte_gap", 0.0), 2)
            row["frac_jump_gt_512"] = round(after.get("frac_jump_gt_512", 0.0), 6)
            row["frac_jump_gt_4096"] = round(after.get("frac_jump_gt_4096", 0.0), 6)
            row["mst_seconds"] = round(rs.get("mst_seconds", 0.0), 4)
            row["child_sort_seconds"] = round(rs.get("child_sort_seconds", 0.0), 4)
            mst_s = rs.get("mst_seconds", 0.0)
            cs_s = rs.get("child_sort_seconds", 0.0)
            row["child_sort_ratio_pct"] = round(100.0 * cs_s / mst_s, 2) if mst_s > 0 else 0.0

        if perf_ok:
            perf = measure_diff_perf(idx_path, label, trials=3, env=env)
            row["diff_qps_a"] = round(perf["diff_qps_a"], 2)
            row["cyc_per_q"] = round(perf["cyc_per_q"], 1)
            row["ipc"] = round(perf["ipc"], 3)
            row["l2_dtlb_per_q"] = round(perf["l2_dtlb_per_q"], 2)
            row["dram_dmnd_per_q"] = round(perf["dram_dmnd_per_q"], 2)
            row["dram_any_per_q"] = round(perf["dram_any_per_q"], 2)
            row["cache_misses_per_q"] = round(perf["cache_misses_per_q"], 1)

        summary_rows.append(row)

    out_csv = OUT_DIR / "ablation_summary.csv"
    fieldnames = []
    for r in summary_rows:
        for k in r.keys():
            if k not in fieldnames:
                fieldnames.append(k)
    with out_csv.open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fieldnames)
        w.writeheader()
        w.writerows(summary_rows)
    print(f"\nWrote {out_csv}", flush=True)
    for r in summary_rows:
        print(json.dumps(r, ensure_ascii=False), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
