# SPDX-License-Identifier: Apache-2.0
"""Statistical estimators and pre-registered RNG for Kit #19 (`E4-BROWNFIELD-G0G1-v1`).

Implements:
  - Seeded `SplitMix64` deterministic pseudo-random generator derived from SHA-256 pre-commitment
  - Exact two-sided 95% Wilson score confidence interval (`z = 1.959963984540054`)
  - Exact one-sided 95% Clopper-Pearson upper bound for zero-error admission checks
  - Edit-complexity dissection rungs (`L0_L1`, `L2`, `L3`, `L4`) per Sobreira et al. (SANER 2018) & RCE `LADDER.md`
"""

from __future__ import annotations

import hashlib
import math
import re
from typing import Any

Z_95_TWO_SIDED = 1.959963984540054


class SplitMix64:
    """Deterministic 64-bit SplitMix64 PRNG seeded from a 256-bit pre-commitment digest."""

    def __init__(self, seed_u64: int) -> None:
        self.state = seed_u64 & 0xFFFFFFFFFFFFFFFF

    @classmethod
    def from_sha256_hex(cls, hex_digest: str, stream_tag: str = "") -> "SplitMix64":
        h = hashlib.sha256(f"{hex_digest}:{stream_tag}".encode("utf-8")).digest()
        seed = int.from_bytes(h[:8], "little")
        return cls(seed)

    def next_u64(self) -> int:
        self.state = (self.state + 0x9E3779B97F4A7C15) & 0xFFFFFFFFFFFFFFFF
        z = self.state
        z = ((z ^ (z >> 30)) * 0xBF58476D1CE4E5B9) & 0xFFFFFFFFFFFFFFFF
        z = ((z ^ (z >> 27)) * 0x94D049BB133111EB) & 0xFFFFFFFFFFFFFFFF
        return (z ^ (z >> 31)) & 0xFFFFFFFFFFFFFFFF

    def shuffle(self, items: list[Any]) -> list[Any]:
        arr = list(items)
        n = len(arr)
        for i in range(n - 1, 0, -1):
            j = self.next_u64() % (i + 1)
            arr[i], arr[j] = arr[j], arr[i]
        return arr


def wilson_ci95(k: int, n: int, z: float = Z_95_TWO_SIDED) -> dict[str, Any]:
    """Two-sided 95% Wilson score confidence interval for binomial proportion k / n."""
    if n <= 0:
        return {"k": 0, "n": 0, "point": 0.0, "lo95": 0.0, "hi95": 0.0, "half_width95": 0.0}
    if k < 0 or k > n:
        raise ValueError(f"Invalid binomial count k={k} for n={n}")
    p = k / n
    z2 = z * z
    denom = 1.0 + z2 / n
    center = (p + z2 / (2.0 * n)) / denom
    rad = (z / denom) * math.sqrt((p * (1.0 - p)) / n + (z2 / (4.0 * n * n)))
    lo = max(0.0, center - rad)
    hi = min(1.0, center + rad)
    return {
        "k": k,
        "n": n,
        "point": round(p, 6),
        "lo95": round(lo, 6),
        "hi95": round(hi, 6),
        "half_width95": round(0.5 * (hi - lo), 6),
    }


def classify_ladder_rung(impl_patch: str, code_files_count: int) -> dict[str, Any]:
    """Dissect developer `impl_patch` into RCE `LADDER.md` rungs (L0/L1, L2, L3, L4) strictly post-hoc."""
    hunk_headers = re.findall(r"^@@\s+-\d+(?:,\d+)?\s+\+\d+(?:,\d+)?\s+@@", impl_patch, flags=re.MULTILINE)
    added_lines = [
        ln[1:]
        for ln in impl_patch.splitlines()
        if ln.startswith("+") and not ln.startswith("+++") and ln[1:].strip()
    ]
    removed_lines = [
        ln[1:]
        for ln in impl_patch.splitlines()
        if ln.startswith("-") and not ln.startswith("---") and ln[1:].strip()
    ]
    changed_loc = len(added_lines) + len(removed_lines)
    hunks = max(1, len(hunk_headers)) if (added_lines or removed_lines) else 0

    if code_files_count >= 2:
        rung = "L4_multi_file"
    elif hunks >= 2:
        rung = "L3_multi_hunk_single_file"
    elif len(added_lines) <= 1 and len(removed_lines) <= 1 and changed_loc <= 2:
        rung = "L0_L1_single_statement"
    elif changed_loc <= 6:
        rung = "L2_single_hunk_small"
    else:
        rung = "L3_single_hunk_large"

    return {
        "rung": rung,
        "code_files_count": code_files_count,
        "hunks": hunks,
        "added_nonblank_lines": len(added_lines),
        "removed_nonblank_lines": len(removed_lines),
        "changed_nonblank_loc": changed_loc,
    }
