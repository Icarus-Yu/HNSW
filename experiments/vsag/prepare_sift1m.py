#!/usr/bin/env python3
"""Prepare SIFT1M and a 100K subset with sample/test query split metadata."""

from __future__ import annotations

import argparse
from pathlib import Path
import struct
import tarfile
import urllib.request


ROOT = Path(__file__).resolve().parents[2]
DEFAULT_DATA_DIR = ROOT / "experiments/data/sift1m"
SIFT_URL = "ftp://ftp.irisa.fr/local/texmex/corpus/sift.tar.gz"


def read_fvecs_count_and_dim(path: Path) -> tuple[int, int]:
    with path.open("rb") as f:
        header = f.read(4)
        if len(header) < 4:
            raise RuntimeError(f"Empty fvecs file: {path}")
        dim = struct.unpack("<i", header)[0]
    record_bytes = 4 + dim * 4
    total_bytes = path.stat().st_size
    if total_bytes % record_bytes != 0:
        raise RuntimeError(f"Corrupt fvecs file size: {path}")
    return total_bytes // record_bytes, dim


def slice_fvecs(src: Path, dst: Path, start: int, count: int) -> None:
    total, dim = read_fvecs_count_and_dim(src)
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


def download_and_extract(data_dir: Path, url: str) -> None:
    data_dir.mkdir(parents=True, exist_ok=True)
    tar_path = data_dir / "sift.tar.gz"
    base_file = data_dir / "sift_base.fvecs"
    query_file = data_dir / "sift_query.fvecs"
    gt_file = data_dir / "sift_groundtruth.ivecs"
    if base_file.is_file() and query_file.is_file() and gt_file.is_file():
        print(f"[skip] Raw SIFT1M files already present in {data_dir}")
        return

    if not tar_path.is_file():
        print(f"[download] Fetching {url} -> {tar_path}")
        urllib.request.urlretrieve(url, tar_path)

    print(f"[extract] Extracting {tar_path}")
    with tarfile.open(tar_path, "r:gz") as tf:
        for member in tf.getmembers():
            if not member.isfile():
                continue
            name = Path(member.name).name
            if name in {"sift_base.fvecs", "sift_query.fvecs", "sift_groundtruth.ivecs"}:
                extracted = tf.extractfile(member)
                assert extracted is not None
                (data_dir / name).write_bytes(extracted.read())
                print(f"  extracted {name}")


def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Prepare SIFT1M + 100K subset in experiments/data")
    p.add_argument("--data-dir", type=Path, default=DEFAULT_DATA_DIR)
    p.add_argument("--url", default=SIFT_URL)
    p.add_argument("--subset-n", type=int, default=100000)
    p.add_argument("--sample-nq", type=int, default=1000)
    p.add_argument("--skip-download", action="store_true")
    return p.parse_args()


def main() -> None:
    args = parse_args()
    if not args.skip_download:
        download_and_extract(args.data_dir, args.url)

    base_path = args.data_dir / "sift_base.fvecs"
    query_path = args.data_dir / "sift_query.fvecs"
    gt_path = args.data_dir / "sift_groundtruth.ivecs"

    n_base, dim_base = read_fvecs_count_and_dim(base_path)
    n_query, dim_query = read_fvecs_count_and_dim(query_path)
    print(f"[verify] sift_base: {n_base} x {dim_base}, sift_query: {n_query} x {dim_query}")

    subset_base = args.data_dir / f"sift_{args.subset_n // 1000}k_base.fvecs"
    if not subset_base.is_file():
        slice_fvecs(base_path, subset_base, 0, args.subset_n)
        print(f"[slice] Wrote {subset_base}")

    sample_q = args.data_dir / f"sift_query_sample_{args.sample_nq}.fvecs"
    test_nq = n_query - args.sample_nq
    test_q = args.data_dir / f"sift_query_test_{test_nq}.fvecs"
    if not sample_q.is_file():
        slice_fvecs(query_path, sample_q, 0, args.sample_nq)
        print(f"[slice] Wrote {sample_q}")
    if not test_q.is_file():
        slice_fvecs(query_path, test_q, args.sample_nq, test_nq)
        print(f"[slice] Wrote {test_q}")

    print("[done] SIFT1M and 100K subset ready (100K GT will be computed and cached on first bench run).")


if __name__ == "__main__":
    main()
