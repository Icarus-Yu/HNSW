#!/usr/bin/env python3
"""Prepare SIFT1M and a 100K subset with verified SHA-256 and sample/test query splits."""

from __future__ import annotations

import argparse
import hashlib
from pathlib import Path
import struct
import urllib.request


ROOT = Path(__file__).resolve().parents[2]
DEFAULT_DATA_DIR = ROOT / "experiments/data/sift1m"
HF_BASE_URL = "https://huggingface.co/datasets/qbo-odp/sift1m/resolve/main"

RAW_FILES = {
    "sift_base.fvecs": (
        516_000_000,
        "21f66e2975057b5728ba56de1c825bac4f4d89d596609ae985741c6242631816",
    ),
    "sift_query.fvecs": (
        5_160_000,
        "f7fc9be140accdfd64116c2fa2365ecdb69b8f084970c6b0532db5ff79ac8fdc",
    ),
    "sift_groundtruth.ivecs": (
        4_040_000,
        "2b71de0a8d5a83e6a84eec3e23fb8b611d8801dd9b3a6cd62f070ab65ea65f4f",
    ),
}


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        while True:
            chunk = f.read(8 * 1024 * 1024)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def read_vecs_count_and_dim(path: Path) -> tuple[int, int]:
    with path.open("rb") as f:
        header = f.read(4)
        if len(header) < 4:
            raise RuntimeError(f"Empty vecs file: {path}")
        dim = struct.unpack("<i", header)[0]
    record_bytes = 4 + dim * 4
    total_bytes = path.stat().st_size
    if total_bytes % record_bytes != 0:
        raise RuntimeError(f"Corrupt vecs file size: {path}")
    return total_bytes // record_bytes, dim


def slice_vecs(src: Path, dst: Path, start: int, count: int) -> None:
    total, dim = read_vecs_count_and_dim(src)
    if start < 0 or start + count > total:
        raise ValueError(f"Slice [{start}, {start + count}) out of range [0, {total}) for {src}")
    record_bytes = 4 + dim * 4
    dst.parent.mkdir(parents=True, exist_ok=True)
    with src.open("rb") as fin, dst.open("wb") as fout:
        fin.seek(start * record_bytes)
        remaining = count * record_bytes
        chunk_size = 8 * 1024 * 1024
        while remaining > 0:
            buf = fin.read(min(chunk_size, remaining))
            if not buf:
                raise RuntimeError(f"Unexpected EOF reading {src}")
            fout.write(buf)
            remaining -= len(buf)


def download_raw_files(data_dir: Path, base_url: str) -> None:
    data_dir.mkdir(parents=True, exist_ok=True)
    for name, (expected_size, expected_sha) in RAW_FILES.items():
        dst = data_dir / name
        if dst.is_file() and dst.stat().st_size == expected_size:
            actual_sha = sha256_file(dst)
            if actual_sha == expected_sha:
                print(f"[ok] {name} already verified ({expected_size} bytes)")
                continue
        tmp = data_dir / f"{name}.part"
        url = f"{base_url.rstrip('/')}/{name}"
        print(f"[download] {url} -> {dst}", flush=True)
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=120) as resp, tmp.open("wb") as fout:
            while True:
                buf = resp.read(4 * 1024 * 1024)
                if not buf:
                    break
                fout.write(buf)
        if tmp.stat().st_size != expected_size:
            raise RuntimeError(
                f"Size mismatch for {name}: got {tmp.stat().st_size}, expected {expected_size}"
            )
        actual_sha = sha256_file(tmp)
        if actual_sha != expected_sha:
            raise RuntimeError(f"SHA256 mismatch for {name}: got {actual_sha}, expected {expected_sha}")
        tmp.replace(dst)
        print(f"[verified] {name} ({expected_size} bytes, sha256={actual_sha[:12]}...)", flush=True)


def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Prepare SIFT1M + 100K subset in experiments/data/sift1m")
    p.add_argument("--data-dir", type=Path, default=DEFAULT_DATA_DIR)
    p.add_argument("--base-url", default=HF_BASE_URL)
    p.add_argument("--subset-n", type=int, default=100000)
    p.add_argument("--sample-nq", type=int, default=1000)
    p.add_argument("--skip-download", action="store_true")
    return p.parse_args()


def main() -> None:
    args = parse_args()
    if not args.skip_download:
        download_raw_files(args.data_dir, args.base_url)

    base_path = args.data_dir / "sift_base.fvecs"
    query_path = args.data_dir / "sift_query.fvecs"
    gt_path = args.data_dir / "sift_groundtruth.ivecs"

    n_base, dim_base = read_vecs_count_and_dim(base_path)
    n_query, dim_query = read_vecs_count_and_dim(query_path)
    n_gt, k_gt = read_vecs_count_and_dim(gt_path)
    print(f"[verify] base={n_base}x{dim_base}, query={n_query}x{dim_query}, gt={n_gt}x{k_gt}")

    subset_base = args.data_dir / f"sift_{args.subset_n // 1000}k_base.fvecs"
    if not subset_base.is_file():
        slice_vecs(base_path, subset_base, 0, args.subset_n)
        print(f"[slice] Wrote {subset_base}")

    sample_q = args.data_dir / f"sift_query_sample_{args.sample_nq}.fvecs"
    sample_gt = args.data_dir / f"sift_gt_sample_{args.sample_nq}.ivecs"
    test_nq = n_query - args.sample_nq
    test_q = args.data_dir / f"sift_query_test_{test_nq}.fvecs"
    test_gt = args.data_dir / f"sift_gt_test_{test_nq}.ivecs"

    for dst, src, start, cnt in [
        (sample_q, query_path, 0, args.sample_nq),
        (sample_gt, gt_path, 0, args.sample_nq),
        (test_q, query_path, args.sample_nq, test_nq),
        (test_gt, gt_path, args.sample_nq, test_nq),
    ]:
        if not dst.is_file():
            slice_vecs(src, dst, start, cnt)
            print(f"[slice] Wrote {dst}")

    print("[done] SIFT1M and 100K subset ready (100K GT computed on first bench run).")


if __name__ == "__main__":
    main()
