#!/usr/bin/env python3
"""Step 4.4 evaluation: net-fill M3 fix + partial-neighbor (edge-level) replicas + 960D prefetch depth."""

from __future__ import annotations

import csv
import json
from pathlib import Path
import statistics
import subprocess

from run_step4_extensions import (
    BENCH_BIN,
    HD_DIR,
    SIFT_DIR,
    VSAG_DIR,
    make_env,
    run_bench_case,
    summarize_rows,
)


def check_consistency(
    name: str,
    base_path: Path,
    query_path: Path,
    gt_path: Path,
    index_path: Path,
    cases: list[tuple[str, list[str]]],
    out_dir: Path,
    env: dict[str, str],
) -> None:
    cdir = out_dir / "consistency"
    cdir.mkdir(parents=True, exist_ok=True)
    ref_ids = None
    ref_dist = None
    for label, extra in cases:
        ids_dir = cdir / label / "ids"
        rows, _ = run_bench_case(
            name, label, base_path, query_path, gt_path, index_path,
            "100", 1, extra, cdir, env, bucket_timing=False, save_ids_dir=ids_dir,
        )
        ids_bytes = (ids_dir / f"{label}_ef100.ids").read_bytes()
        dist = float(rows[0]["mean_dist_cmp"])
        rec = float(rows[0]["recall_at_k"])
        if ref_ids is None:
            ref_ids = ids_bytes
            ref_dist = dist
        ids_eq = (ids_bytes == ref_ids)
        dist_eq = abs(dist - ref_dist) < 1e-9
        print(f"[consist:{name}] {label:22s} | recall={rec:.6f} | dist_cmp={dist:.3f} | ids_eq={ids_eq} | dist_eq={dist_eq}", flush=True)
        # Clean ids file immediately to save disk
        (ids_dir / f"{label}_ef100.ids").unlink()
        if not ids_eq or not dist_eq:
            raise RuntimeError(f"Consistency mismatch on {name}/{label}: ids_eq={ids_eq}, {dist} vs {ref_dist}")


def run_suite(
    name: str,
    base_path: Path,
    query_path: Path,
    gt_path: Path,
    index_path: Path,
    cases: list[tuple[str, str, int, list[str]]],
    out_dir: Path,
    repeats: int,
    env: dict[str, str],
) -> list[dict]:
    out_dir.mkdir(parents=True, exist_ok=True)
    all_rows: list[dict] = []
    for label, method, mb, extra in cases:
        print(f"[step4.4] {name} ef=100 case={label}...", flush=True)
        rows, summary = run_bench_case(
            name, label, base_path, query_path, gt_path, index_path,
            "100", repeats, extra, out_dir / "runs", env, bucket_timing=True,
        )
        all_rows.extend(summarize_rows(label, method, mb, rows, summary))

    csv_path = out_dir / "summary_ef100.csv"
    with csv_path.open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(all_rows[0].keys()))
        w.writeheader()
        w.writerows(all_rows)

    base_qps = next(r["median_qps"] for r in all_rows if r["case"] == "none_0m")
    print(f"\n=== {name} Step 4.4 Summary (base none_0m={base_qps:.1f} QPS) ===", flush=True)
    for r in all_rows:
        dp = (r["median_qps"] / base_qps - 1.0) * 100.0
        print(
            f"{r['case']:24s} | sel={r['num_selected']:>6} | MB={r['replica_bytes']/1048576:6.2f} | "
            f"hits={r['mean_replica_hits']:5.1f} | fall={r['mean_replica_fallbacks']:5.1f} | "
            f"QPS={r['median_qps']:7.1f} ({dp:+6.2f}%) | hit={r['hit_ns_per_cmp']:5.1f}ns | fall={r['fallback_ns_per_cmp']:5.1f}ns",
            flush=True,
        )
    return all_rows


def main() -> None:
    env = make_env(multi_thread=False)

    # 1. SIFT1M-Zipf
    s_base = SIFT_DIR / "sift_base.fvecs"
    s_q = SIFT_DIR / "sift_zipf_test_4000.fvecs"
    s_gt = SIFT_DIR / "sift_zipf_gt_test_4000.ivecs"
    s_idx = SIFT_DIR / "sift1m_sq8_m32_efc200_mst_dfs.vsag"
    s_sdir = SIFT_DIR / "scores_sift1m_zipf_mst_dfs_ef100"
    s_out = VSAG_DIR / "results/local_7735h/step4_4_sift1m_zipf"

    check_consistency(
        "sift1m_zipf", s_base, s_q, s_gt, s_idx,
        [
            ("none_0m", ["--replica-mode", "none"]),
            ("m3_net_16m", ["--replica-mode", "mask_file", "--replica-mask-file", str(s_sdir / "m3_16m.mask"), "--replica-budget-bytes", str(16 * 1048576)]),
            ("partial_freq_16m", ["--replica-mode", "partial_plan", "--replica-plan-file", str(s_sdir / "partial_freq_16m.plan")]),
            ("partial_m3_16m", ["--replica-mode", "partial_plan", "--replica-plan-file", str(s_sdir / "partial_m3_16m.plan")]),
        ],
        s_out, env,
    )

    s_cases: list[tuple[str, str, int, list[str]]] = [
        ("none_0m", "none", 0, ["--replica-mode", "none"]),
    ]
    for mb in [4, 8, 16, 32]:
        bb = mb * 1048576
        s_cases.append((f"m3_net_{mb}m", "m3_net", mb, ["--replica-mode", "mask_file", "--replica-mask-file", str(s_sdir / f"m3_{mb}m.mask"), "--replica-budget-bytes", str(bb)]))
        s_cases.append((f"partial_freq_{mb}m", "partial_freq", mb, ["--replica-mode", "partial_plan", "--replica-plan-file", str(s_sdir / f"partial_freq_{mb}m.plan")]))
        s_cases.append((f"partial_m3_{mb}m", "partial_m3", mb, ["--replica-mode", "partial_plan", "--replica-plan-file", str(s_sdir / f"partial_m3_{mb}m.plan")]))
    run_suite("sift1m_zipf", s_base, s_q, s_gt, s_idx, s_cases, s_out, 5, env)

    # 2. HD960-100K-Zipf
    h_base = HD_DIR / "hd960_100k_base.fvecs"
    h_q = HD_DIR / "hd960_zipf_test_3000.fvecs"
    h_gt = HD_DIR / "hd960_zipf_gt_test_3000.ivecs"
    h_idx = HD_DIR / "hd960_100k_sq8_m32_efc200_mst_dfs.vsag"
    h_sdir = HD_DIR / "scores_hd960_zipf_mst_dfs_ef100"
    h_out = VSAG_DIR / "results/local_7735h/step4_4_hd960_zipf"

    check_consistency(
        "hd960_zipf", h_base, h_q, h_gt, h_idx,
        [
            ("none_0m", ["--replica-mode", "none"]),
            ("none_pd15", ["--replica-mode", "none", "--prefetch-depth-code", "15"]),
            ("m3_net_64m", ["--replica-mode", "mask_file", "--replica-mask-file", str(h_sdir / "m3_64m.mask"), "--replica-budget-bytes", str(64 * 1048576)]),
            ("partial_freq_64m", ["--replica-mode", "partial_plan", "--replica-plan-file", str(h_sdir / "partial_freq_64m.plan")]),
            ("partial_m3_64m", ["--replica-mode", "partial_plan", "--replica-plan-file", str(h_sdir / "partial_m3_64m.plan")]),
        ],
        h_out, env,
    )

    h_cases: list[tuple[str, str, int, list[str]]] = [
        ("none_0m", "none", 0, ["--replica-mode", "none"]),
        ("none_pd4", "none_pd4", 0, ["--replica-mode", "none", "--prefetch-depth-code", "4"]),
        ("none_pd8", "none_pd8", 0, ["--replica-mode", "none", "--prefetch-depth-code", "8"]),
        ("none_pd15", "none_pd15", 0, ["--replica-mode", "none", "--prefetch-depth-code", "15"]),
    ]
    for mb in [16, 32, 64, 128]:
        bb = mb * 1048576
        h_cases.append((f"m3_net_{mb}m", "m3_net", mb, ["--replica-mode", "mask_file", "--replica-mask-file", str(h_sdir / f"m3_{mb}m.mask"), "--replica-budget-bytes", str(bb)]))
        h_cases.append((f"partial_freq_{mb}m", "partial_freq", mb, ["--replica-mode", "partial_plan", "--replica-plan-file", str(h_sdir / f"partial_freq_{mb}m.plan")]))
        h_cases.append((f"partial_m3_{mb}m", "partial_m3", mb, ["--replica-mode", "partial_plan", "--replica-plan-file", str(h_sdir / f"partial_m3_{mb}m.plan")]))
    h_cases.extend([
        ("partial_freq_64m_pd15", "partial_freq_pd15", 64, ["--replica-mode", "partial_plan", "--replica-plan-file", str(h_sdir / "partial_freq_64m.plan"), "--prefetch-depth-code", "15"]),
        ("partial_m3_64m_pd15", "partial_m3_pd15", 64, ["--replica-mode", "partial_plan", "--replica-plan-file", str(h_sdir / "partial_m3_64m.plan"), "--prefetch-depth-code", "15"]),
        ("score_freq_64m_pd15", "score_freq_pd15", 64, ["--replica-mode", "freq_file", "--replica-freq-file", str(h_sdir / "sample_freq.bin"), "--replica-budget-bytes", str(64 * 1048576), "--prefetch-depth-code", "15"]),
        ("full_prs_d1.0_pd15", "full_prs_pd15", 0, ["--replica-mode", "prefix", "--replica-delta", "1.0", "--prefetch-depth-code", "15"]),
    ])
    run_suite("hd960_zipf", h_base, h_q, h_gt, h_idx, h_cases, h_out, 5, env)


if __name__ == "__main__":
    main()
