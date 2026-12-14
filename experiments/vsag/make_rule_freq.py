#!/usr/bin/env python3
"""Step 4.5 simple-rule baseline R2: cold-tail filtered score_freq.

Reads the isolated sample trace (``<prefix>.trace.bin``) and the existing
``sample_freq.bin`` (uint64 per node), counts per-node expansions in the sample,
and writes ``sample_freq_mincnt<K>.bin`` where nodes expanded fewer than K times
get frequency 0. This mirrors the M3 ``--min-exp-cnt`` cold-tail gate but WITHOUT
any cache/LRU risk model, so it isolates the contribution of the M3 cache model.
"""

from __future__ import annotations

import argparse
from array import array
from pathlib import Path
import struct

TRACE_MAGIC = 0x4854524143453130
HDR = struct.Struct("<IIHH")   # query_id, node_a, count, reserved
ITEM_BYTES = 8                  # neighbor_id u32, replica_slot u16, reserved u16


def count_expansions(trace_path: Path, n: int) -> array:
    cnt = array("I", bytes(4 * n))
    with trace_path.open("rb") as f:
        magic, num = struct.unpack("<QQ", f.read(16))
        if magic != TRACE_MAGIC:
            raise ValueError(f"bad trace magic in {trace_path}")
        for _ in range(num):
            _, node_a, c, _ = HDR.unpack(f.read(HDR.size))
            if c:
                f.seek(c * ITEM_BYTES, 1)
            if node_a < n:
                cnt[node_a] += 1
    return cnt


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--trace-prefix", required=True)
    p.add_argument("--score-dir", required=True)
    p.add_argument("--min-exp-cnt", type=int, default=2)
    a = p.parse_args()

    sdir = Path(a.score_dir)
    freq = array("Q")
    freq.frombytes((sdir / "sample_freq.bin").read_bytes())
    n = len(freq)
    cnt = count_expansions(Path(a.trace_prefix + ".trace.bin"), n)

    out = array("Q", freq)
    kept = dropped = 0
    for i in range(n):
        if freq[i] == 0:
            continue
        if cnt[i] < a.min_exp_cnt:
            out[i] = 0
            dropped += 1
        else:
            kept += 1
    dst = sdir / f"sample_freq_mincnt{a.min_exp_cnt}.bin"
    dst.write_bytes(out.tobytes())
    print(f"[rule-r2] {dst.name}: n={n} nonzero_kept={kept} cold_dropped={dropped}")


if __name__ == "__main__":
    main()
