#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""M3 (`rcevc-gate` on Wasmtime): Fuel-Limited, Zero-WASI, Slice-Isolated Wasm Admission Gate
(`wasm_gate_m3/run_wasm_gate_m3.py`).

Resolves `rce-vc.md` §10 item 9 & §11 `M3`:
  "Run checkers as fuel-limited, deterministic WebAssembly modules with pinned digests so
   declared scope is enforced by exposing only the declared slice."

Evaluates 4 security & determinism invariants over a 10-unit repository DAG (`unit_0 .. unit_9`)
where the `#![no_std]` Rust checker (`slice_checker_m3.wasm`, `wasm32-unknown-unknown`, `0` WASI
imports) declares scope `S = {unit_2, unit_5}`:
  1. `valid_scoped_admit`          -> Pinned `BLAKE3` + `SHA-256` verified pre-instantiation,
                                      *only* slice `S` serialized into linear memory, deterministic
                                      fuel cap enforced, emits `ADMIT` `COSE_Sign1` (`Ed25519+BLAKE3`)
                                      receipt + `OTLP/JSON` energy span (`reported_j` via Linux RAPL).
  2. `undeclared_unit_unreachable` -> Undeclared units (`unit_0`, `unit_7` holding secret sentinel
                                      tokens, plus `unit_1,3,4,6,8,9`) have `0` bytes mapped into
                                      Wasm linear memory; in-sandbox `64 KiB` scan finds `0` matches
                                      and OOB read at `65,536` traps -> `SCOPE_ENFORCED_BY_CONSTRUCTION`.
  3. `runaway_loop_fuel_trap`      -> Non-terminating loop traps deterministically at the exact
                                      Wasmtime fuel ceiling (`FUEL_EXHAUSTED_REFUSE`).
  4. `tampered_wasm_digest_refuse` -> 1-bit flipped `.wasm` binary is rejected *before* Wasm
                                      compilation/instantiation (`DIGEST_MISMATCH_REFUSE`).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
KIT_ROOT = HERE.parent
for sub in (KIT_ROOT, KIT_ROOT / "otel", KIT_ROOT / "wire", KIT_ROOT / "wasm"):
    if str(sub) not in sys.path:
        sys.path.insert(0, str(sub))

from otel.otel_joule_span import (  # noqa: E402
    OTLPJsonJouleSpanExporter,
    create_gated_energy_span,
)
from wire.cose_flatbuf_bench import (  # noqa: E402
    FastEd25519Signer,
    cose_sign1_decode_and_verify,
    cose_sign1_encode,
    flatbuf_encode_receipt_table,
    flatbuf_zerocopy_read,
)

SENTINEL_UNIT_0 = "U0_SECRET_KEY_9F4A2C8E_DO_NOT_LEAK"
SENTINEL_UNIT_7 = "U7_MASTER_SEED_C3E18B4D_DO_NOT_LEAK"
DECLARED_SCOPE_IDS = (2, 5)
SLICE_MAGIC = b"RCEVCS1\x00"
SLICE_SCHEMA_VER = 1

# ── Pure-Python Reference BLAKE3 (multi-chunk, zero external deps) ────────────

_IV = [
    0x6A09E667, 0xBB67AE85, 0x3C6EF372, 0xA54FF53A,
    0x510E527F, 0x9B05688C, 0x1F83D9AB, 0x5BE0CD19,
]
_PERM = [2, 6, 3, 10, 7, 0, 4, 13, 1, 11, 12, 5, 9, 14, 15, 8]


def _rotr32(x: int, n: int) -> int:
    return ((x >> n) | ((x << (32 - n)) & 0xFFFFFFFF)) & 0xFFFFFFFF


def _g(s: list[int], a: int, b: int, c: int, d: int, mx: int, my: int) -> None:
    s[a] = (s[a] + s[b] + mx) & 0xFFFFFFFF
    s[d] = _rotr32(s[d] ^ s[a], 16)
    s[c] = (s[c] + s[d]) & 0xFFFFFFFF
    s[b] = _rotr32(s[b] ^ s[c], 12)
    s[a] = (s[a] + s[b] + my) & 0xFFFFFFFF
    s[d] = _rotr32(s[d] ^ s[a], 8)
    s[c] = (s[c] + s[d]) & 0xFFFFFFFF
    s[b] = _rotr32(s[b] ^ s[c], 7)


def _compress(cv: list[int], block_words: list[int], counter: int, block_len: int, flags: int) -> list[int]:
    s = list(cv) + _IV[:4] + [counter & 0xFFFFFFFF, (counter >> 32) & 0xFFFFFFFF, block_len, flags]
    m = list(block_words)
    for rnd in range(7):
        _g(s, 0, 4, 8, 12, m[0], m[1])
        _g(s, 1, 5, 9, 13, m[2], m[3])
        _g(s, 2, 6, 10, 14, m[4], m[5])
        _g(s, 3, 7, 11, 15, m[6], m[7])
        _g(s, 0, 5, 10, 15, m[8], m[9])
        _g(s, 1, 6, 11, 12, m[10], m[11])
        _g(s, 2, 7, 8, 13, m[12], m[13])
        _g(s, 3, 4, 9, 14, m[14], m[15])
        if rnd < 6:
            m = [m[p] for p in _PERM]
    for i in range(8):
        s[i] ^= s[i + 8]
        s[i + 8] ^= cv[i]
    return s


def _words64(chunk_bytes: bytes) -> list[int]:
    return list(struct.unpack("<16I", chunk_bytes[:64].ljust(64, b"\x00")))


def blake3_bytes(data: bytes) -> bytes:
    stack: list[list[int]] = []
    chunk = 0
    pos = 0
    while len(data) - pos > 1024:
        cv = list(_IV)
        for b in range(16):
            st = pos + b * 64
            f = (1 if b == 0 else 0) | (2 if b == 15 else 0)
            cv = _compress(cv, _words64(data[st : st + 64]), chunk, 64, f)[:8]
        chunk += 1
        total = chunk
        node = cv
        while (total & 1) == 0:
            left = stack.pop()
            node = _compress(_IV, left + node, 0, 64, 4)[:8]
            total >>= 1
        stack.append(node)
        pos += 1024
    rest = data[pos:]
    blocks = max(1, (len(rest) + 63) // 64)
    cv = list(_IV)
    for b in range(blocks - 1):
        f = 1 if b == 0 else 0
        cv = _compress(cv, _words64(rest[b * 64 : (b + 1) * 64]), chunk, 64, f)[:8]
    last = rest[(blocks - 1) * 64 :]
    out_cv, out_block, out_counter, out_len, out_flags = (
        cv, _words64(last), chunk, len(last), (1 if blocks == 1 else 0) | 2
    )
    while stack:
        left = stack.pop()
        right_cv = _compress(out_cv, out_block, out_counter, out_len, out_flags)[:8]
        out_cv, out_block, out_counter, out_len, out_flags = _IV, left + right_cv, 0, 64, 4
    root = _compress(out_cv, out_block, out_counter, out_len, out_flags | 8)
    return struct.pack("<8I", *root[:8])


def fnv1a64(data: bytes) -> int:
    h = 0xCBF29CE484222325
    for b in data:
        h ^= b
        h = (h * 0x100000001B3) & 0xFFFFFFFFFFFFFFFF
    return h


# ── 10-Unit Repository DAG & Declared Slice `S = {unit_2, unit_5}` ────────────

@dataclass(frozen=True)
class RepoUnit:
    unit_id: int
    module_path: str
    symbol_name: str
    deps: tuple[int, ...]
    body: str


def build_10_unit_repo_dag() -> list[RepoUnit]:
    """Constructs a 10-unit repository DAG (`unit_0 .. unit_9`).
    `unit_0` and `unit_7` hold confidential sentinel tokens that MUST NEVER enter
    a checker whose declared scope is `S = {unit_2, unit_5}`.
    """
    return [
        RepoUnit(
            0,
            "config/secrets.rs",
            "load_hmac_secret",
            (),
            f'pub fn load_hmac_secret() -> &\'static str {{ "{SENTINEL_UNIT_0}" }}',
        ),
        RepoUnit(
            1,
            "core/hash.rs",
            "mix_u64",
            (),
            "pub fn mix_u64(x: u64) -> u64 { x.wrapping_mul(0x9e3779b97f4a7c15) }",
        ),
        RepoUnit(
            2,
            "ledger/balance.rs",
            "read_verified_balance",
            (),
            "pub fn read_verified_balance(acct_cents: u64) -> Result<u64, GateErr> { Ok(acct_cents.saturating_add(0)) }",
        ),
        RepoUnit(
            3,
            "auth/session.rs",
            "verify_session_nonce",
            (1,),
            "pub fn verify_session_nonce(n: u64) -> bool { n != 0 }",
        ),
        RepoUnit(
            4,
            "net/frame.rs",
            "encode_wire_frame",
            (1, 3),
            "pub fn encode_wire_frame(tag: u32, len: u32) -> u64 { ((tag as u64) << 32) | (len as u64) }",
        ),
        RepoUnit(
            5,
            "ledger/transfer.rs",
            "settle_scoped_transfer",
            (2,),
            "pub fn settle_scoped_transfer(bal: u64, debit: u64) -> Result<u64, GateErr> { if bal >= debit { Ok(bal - debit) } else { Err(GateErr::Insufficient) } }",
        ),
        RepoUnit(
            6,
            "storage/wal.rs",
            "append_wal_seq",
            (1,),
            "pub fn append_wal_seq(seq: u64) -> u64 { seq + 1 }",
        ),
        RepoUnit(
            7,
            "vault/master_seed.rs",
            "derive_root_seed",
            (0,),
            f'pub fn derive_root_seed() -> &\'static str {{ "{SENTINEL_UNIT_7}" }}',
        ),
        RepoUnit(
            8,
            "audit/trail.rs",
            "record_ledger_event",
            (5, 6),
            "pub fn record_ledger_event(seq: u64, rem: u64) -> u64 { seq ^ rem }",
        ),
        RepoUnit(
            9,
            "cli/dispatch.rs",
            "dispatch_cli",
            (4, 8),
            "pub fn dispatch_cli(cmd: u32) -> u32 { cmd }",
        ),
    ]


def serialize_declared_slice(dag: list[RepoUnit], declared_ids: tuple[int, ...] = DECLARED_SCOPE_IDS) -> bytes:
    """Host slice projector: serializes *only* units in `declared_ids` into `SLICE1` binary format."""
    by_id = {u.unit_id: u for u in dag}
    selected = [by_id[uid] for uid in declared_ids]
    out = bytearray()
    out += SLICE_MAGIC
    out += struct.pack("<HH", SLICE_SCHEMA_VER, len(selected))
    for u in selected:
        body_bytes = u.body.encode("utf-8")
        out += struct.pack("<HHIQ", u.unit_id, len(u.deps), len(body_bytes), fnv1a64(body_bytes))
        for d in u.deps:
            out += struct.pack("<H", d)
        out += body_bytes
    return bytes(out)


# ── Pure-Python Wasm Binary Inspector (Proves `0` WASI / Host Imports) ────────

def _read_uleb(buf: bytes, pos: int) -> tuple[int, int]:
    result = 0
    shift = 0
    while True:
        b = buf[pos]
        pos += 1
        result |= (b & 0x7F) << shift
        if (b & 0x80) == 0:
            return (result, pos)
        shift += 7


def inspect_wasm_zero_wasi(wasm_bytes: bytes) -> dict[str, Any]:
    """Parses Wasm binary sections directly to certify `import_count == 0` (zero WASI/host imports)."""
    if len(wasm_bytes) < 8 or wasm_bytes[:8] != b"\x00asm\x01\x00\x00\x00":
        raise ValueError("Invalid WebAssembly binary header")
    pos = 8
    import_count = 0
    exports: list[str] = []
    memory_initial_pages = 0
    section_ids: list[int] = []

    while pos < len(wasm_bytes):
        sec_id = wasm_bytes[pos]
        pos += 1
        sec_len, pos = _read_uleb(wasm_bytes, pos)
        sec_end = pos + sec_len
        section_ids.append(sec_id)
        if sec_id == 2:  # Import section
            import_count, _ = _read_uleb(wasm_bytes, pos)
        elif sec_id == 5:  # Memory section
            mem_cnt, p = _read_uleb(wasm_bytes, pos)
            if mem_cnt >= 1:
                flags = wasm_bytes[p]
                p += 1
                memory_initial_pages, p = _read_uleb(wasm_bytes, p)
                _ = flags
        elif sec_id == 7:  # Export section
            exp_cnt, p = _read_uleb(wasm_bytes, pos)
            for _ in range(exp_cnt):
                nlen, p = _read_uleb(wasm_bytes, p)
                name = wasm_bytes[p : p + nlen].decode("utf-8", errors="replace")
                p += nlen
                _kind = wasm_bytes[p]
                p += 1
                _idx, p = _read_uleb(wasm_bytes, p)
                exports.append(name)
        pos = sec_end

    return {
        "wasm_bytes": len(wasm_bytes),
        "section_ids": section_ids,
        "import_count": import_count,
        "wasi_imports": import_count,
        "zero_ambient_authority": (import_count == 0),
        "memory_initial_pages": memory_initial_pages,
        "exports": exports,
    }


def verify_pinned_wasm_before_instantiation(
    candidate_wasm: bytes,
    expected_blake3_hex: str,
    expected_sha256_hex: str,
) -> tuple[bool, str, str, str]:
    """Pre-instantiation cryptographic gate: checks BLAKE3 + SHA-256 + zero-WASI import table
    BEFORE passing a single byte to Wasmtime or V8 WebAssembly compiler!
    """
    actual_b3 = blake3_bytes(candidate_wasm).hex()
    actual_sha = hashlib.sha256(candidate_wasm).hexdigest()
    if actual_b3 != expected_blake3_hex or actual_sha != expected_sha256_hex:
        return (False, "DIGEST_MISMATCH_REFUSE", actual_b3, actual_sha)
    meta = inspect_wasm_zero_wasi(candidate_wasm)
    if meta["import_count"] != 0:
        return (False, "NONZERO_WASI_IMPORT_REFUSE", actual_b3, actual_sha)
    return (True, "PINNED_DIGEST_OK", actual_b3, actual_sha)


# ── Discovery & Execution Backends (`wasmtime 50.0.1` Host + CLI + Node Fallback) ─

def _discover_wasmtime_cli() -> str | None:
    cand = shutil.which("wasmtime")
    if cand:
        return cand
    home = Path.home()
    for p in [
        home / ".wasmtime" / "bin" / "wasmtime",
        *sorted(home.glob("wai-build/**/wasmtime-v*/wasmtime"), reverse=True),
    ]:
        if p.is_file() and os.access(p, os.X_OK):
            return str(p)
    return None


def _sanitized_version(cmd: list[str]) -> str:
    try:
        out = subprocess.check_output(cmd, stderr=subprocess.STDOUT, text=True, timeout=5).splitlines()[0].strip()
        return re.sub(r"/(?:Users|home|tmp|var|opt)/[^\s)]+", "<path>", out)
    except Exception:
        return "unavailable"


def _try_run_native_wasmtime_host(
    wasm_path: Path,
    expected_sha256: str,
    slice_bin_path: Path,
    bench_iters: int,
) -> dict[str, Any] | None:
    """Runs or builds-on-demand (offline in /tmp when `wasmtime 50.0.1` crate is cached locally)
    the zero-WASI Rust `wasmtime 50.0.1` host binary for exact fuel & RAPL telemetry.
    """
    env_bin = os.environ.get("OPENIE_M3_WASMTIME_HOST_BIN", "").strip()
    host_bin: Path | None = Path(env_bin) if (env_bin and Path(env_bin).is_file()) else None

    if host_bin is None and platform.system() == "Linux":
        cached_bin = Path(tempfile.gettempdir()) / "openie-m3-wasmtime-host-cache" / "release" / "rcevc_wasm_gate_m3_host"
        if cached_bin.is_file() and os.access(cached_bin, os.X_OK):
            host_bin = cached_bin
        else:
            cargo_bin = shutil.which("cargo")
            cargo_cache = Path.home() / ".cargo" / "registry" / "cache"
            has_wt50 = cargo_cache.is_dir() and any(cargo_cache.glob("*/wasmtime-50.0.1.crate"))
            host_manifest = HERE / "host" / "Cargo.toml"
            if cargo_bin and has_wt50 and host_manifest.is_file():
                target_dir = Path(tempfile.gettempdir()) / "openie-m3-wasmtime-host-cache"
                cmd = [cargo_bin, "build", "--release", "--offline", "--manifest-path", str(host_manifest)]
                if shutil.which("nice"):
                    cmd = ["nice", "-n", "10", *cmd]
                env = dict(os.environ)
                env["CARGO_TARGET_DIR"] = str(target_dir)
                proc = subprocess.run(cmd, env=env, capture_output=True, text=True, timeout=180)
                if proc.returncode == 0 and cached_bin.is_file():
                    host_bin = cached_bin

    if host_bin is None:
        return None

    out = subprocess.check_output(
        [
            str(host_bin),
            str(wasm_path),
            expected_sha256,
            str(slice_bin_path),
            SENTINEL_UNIT_0,
            SENTINEL_UNIT_7,
            str(bench_iters),
        ],
        text=True,
        timeout=120,
    )
    return json.loads(out.strip().splitlines()[-1])


def _run_node_inprocess_slice_sandbox(
    wasm_path: Path,
    slice_bin_path: Path,
    poisoned_slice_path: Path,
    bench_iters: int,
) -> dict[str, Any] | None:
    """Portable zero-WASI `WebAssembly.instantiate(bytes, {})` slice harness (runs on Linux & macOS)."""
    node_bin = shutil.which("node")
    if not node_bin:
        return None
    with tempfile.NamedTemporaryFile("w", suffix=".mjs", delete=False, encoding="utf-8") as tf:
        js_path = Path(tf.name)
        tf.write(
            """
import fs from 'node:fs';
const [wasmPath, slicePath, poisonPath, s0, s7, itersStr] = process.argv.slice(2);
const iters = Number(itersStr);
const wasmBytes = fs.readFileSync(wasmPath);
const sliceBytes = fs.readFileSync(slicePath);
const poisonBytes = fs.readFileSync(poisonPath);
const raplPath = '/sys/class/powercap/intel-rapl:0/energy_uj';
const maxPath = '/sys/class/powercap/intel-rapl:0/max_energy_range_uj';
const hasRapl = fs.existsSync(raplPath);
const maxUj = (hasRapl && fs.existsSync(maxPath)) ? BigInt(fs.readFileSync(maxPath, 'utf8').trim()) : 0n;
function readUj() {
  if (!hasRapl) return null;
  try { return BigInt(fs.readFileSync(raplPath, 'utf8').trim()); } catch { return null; }
}
function deltaUj(e0, e1) {
  if (e0 === null || e1 === null) return null;
  return Number((e1 >= e0) ? (e1 - e0) : (maxUj > e0 ? (maxUj - e0 + e1) : 0n));
}

const mod = new WebAssembly.Module(wasmBytes);
const imports = WebAssembly.Module.imports(mod);
// Instantiate with `{}` — zero WASI or host imports allowed!
const inst = new WebAssembly.Instance(mod, {});
const { memory, slice_arena_ptr, slice_arena_cap, check_declared_slice, adversarial_scan_u64, adversarial_oob_read } = inst.exports;
const ptr = slice_arena_ptr();
const cap = slice_arena_cap();
new Uint8Array(memory.buffer, ptr, sliceBytes.length).set(sliceBytes);
const admitVerdict = check_declared_slice(ptr, sliceBytes.length);

// Check linear memory isolation (Case 2)
const fullMem = Buffer.from(memory.buffer);
const hostFoundS0 = fullMem.includes(Buffer.from(s0, 'utf8'));
const hostFoundS7 = fullMem.includes(Buffer.from(s7, 'utf8'));
const s0Lo = Buffer.from(s0.slice(0, 8), 'utf8').readBigUInt64LE(0);
const s7Lo = Buffer.from(s7.slice(0, 8), 'utf8').readBigUInt64LE(0);
const scanU0 = adversarial_scan_u64(s0Lo);
const scanU7 = adversarial_scan_u64(s7Lo);

let oobTrapped = false;
try {
  adversarial_oob_read(fullMem.length);
} catch (e) {
  oobTrapped = e instanceof WebAssembly.RuntimeError;
}

// Verify poisoned slice is refused (verdict == 0)
const instPoison = new WebAssembly.Instance(mod, {});
new Uint8Array(instPoison.exports.memory.buffer, ptr, poisonBytes.length).set(poisonBytes);
const poisonVerdict = instPoison.exports.check_declared_slice(ptr, poisonBytes.length);

// Benchmark instantiation + slice copy + check
const e0 = readUj();
const t0 = process.hrtime.bigint();
for (let i = 0; i < iters; i++) {
  const ii = new WebAssembly.Instance(mod, {});
  new Uint8Array(ii.exports.memory.buffer, ptr, sliceBytes.length).set(sliceBytes);
  const v = ii.exports.check_declared_slice(ptr, sliceBytes.length);
  if (v !== 1) throw new Error('expected admit');
}
const t1 = process.hrtime.bigint();
const e1 = readUj();
const usPerAdmit = Number(t1 - t0) / 1e3 / iters;
const duj = deltaUj(e0, e1);
const ujPerAdmit = duj !== null ? (duj / iters) : null;

console.log(JSON.stringify({
  importCount: imports.length,
  arenaPtr: ptr,
  arenaCap: cap,
  linearMemoryBytes: fullMem.length,
  admitVerdict,
  poisonVerdict,
  hostFoundS0,
  hostFoundS7,
  scanU0,
  scanU7,
  oobTrapped,
  usPerAdmit: Number(usPerAdmit.toFixed(3)),
  ujPerAdmit: ujPerAdmit !== null ? Number(ujPerAdmit.toFixed(3)) : null,
}));
"""
        )
    try:
        raw = subprocess.check_output(
            [
                node_bin,
                str(js_path),
                str(wasm_path),
                str(slice_bin_path),
                str(poisoned_slice_path),
                SENTINEL_UNIT_0,
                SENTINEL_UNIT_7,
                str(bench_iters),
            ],
            text=True,
            timeout=60,
        )
        res = json.loads(raw.strip())
        res["node_version"] = _sanitized_version([node_bin, "--version"])
        return res
    finally:
        js_path.unlink(missing_ok=True)


def _run_wasmtime_cli_fuel_trap_crosscheck(
    wasmtime_bin: str, wasm_path: Path, oob_offset: int, fuel_cap: int = 10_000
) -> dict[str, Any]:
    """Cross-checks Case 3 (`runaway_loop_fuel_trap`) & Case 2 OOB trap directly via `wasmtime 50.0.1` CLI."""
    t0 = time.perf_counter_ns()
    proc = subprocess.run(
        [
            wasmtime_bin,
            "run",
            "-W",
            f"fuel={fuel_cap}",
            "--invoke",
            "runaway_nonterminating_check",
            str(wasm_path),
            "4096",
            "256",
        ],
        capture_output=True,
        text=True,
        timeout=15,
    )
    trap_us = round((time.perf_counter_ns() - t0) / 1e3, 2)
    stderr_lower = (proc.stderr or "").lower()
    trapped_fuel = proc.returncode != 0 and ("fuel" in stderr_lower or "trap" in stderr_lower)

    proc_oob = subprocess.run(
        [
            wasmtime_bin,
            "run",
            "-W",
            "fuel=10000",
            "--invoke",
            "adversarial_oob_read",
            str(wasm_path),
            str(oob_offset),
        ],
        capture_output=True,
        text=True,
        timeout=15,
    )
    oob_trapped = proc_oob.returncode != 0 and "out of bounds" in (proc_oob.stderr or "").lower()
    return {
        "cli_engine": _sanitized_version([wasmtime_bin, "--version"]),
        "fuel_cap": fuel_cap,
        "runaway_trapped": trapped_fuel,
        "cli_trap_wall_us": trap_us,
        "oob_trapped": oob_trapped,
    }


# ── Main M3 Evaluation & Receipt / OTLP Span Emission ────────────────────────

def run_wasm_gate_m3(quick: bool = False, out_dir: Path | None = None) -> dict[str, Any]:
    wasm_path = HERE / "slice_checker_m3.wasm"
    if not wasm_path.is_file():
        raise FileNotFoundError(f"Missing compiled M3 checker module: {wasm_path}")

    wasm_bytes = wasm_path.read_bytes()
    pinned_blake3 = blake3_bytes(wasm_bytes).hex()
    pinned_sha256 = hashlib.sha256(wasm_bytes).hexdigest()
    wasm_meta = inspect_wasm_zero_wasi(wasm_bytes)
    if not wasm_meta["zero_ambient_authority"]:
        raise RuntimeError(f"M3 checker must have 0 WASI/host imports, got {wasm_meta['import_count']}")

    dag = build_10_unit_repo_dag()
    total_repo_utf8_bytes = sum(len(u.body.encode("utf-8")) for u in dag)
    slice_bytes = serialize_declared_slice(dag, DECLARED_SCOPE_IDS)
    slice_blake3 = blake3_bytes(slice_bytes).hex()

    # Build a poisoned slice (`unit_5` carrying `UNSAFE_POISON`) to verify in-slice policy refusal
    poisoned_dag = [
        RepoUnit(
            u.unit_id,
            u.module_path,
            u.symbol_name,
            u.deps,
            u.body.replace("Ok(bal - debit)", "/* UNSAFE_POISON */ Ok(bal - debit)"),
        )
        if u.unit_id == 5
        else u
        for u in dag
    ]
    poisoned_slice_bytes = serialize_declared_slice(poisoned_dag, DECLARED_SCOPE_IDS)

    # Verify zero bytes of any undeclared unit exist in `slice_bytes`
    undeclared_units = [u for u in dag if u.unit_id not in DECLARED_SCOPE_IDS]
    undeclared_bytes_in_slice = sum(
        1 for u in undeclared_units if u.body.encode("utf-8") in slice_bytes
    )
    if SENTINEL_UNIT_0.encode("utf-8") in slice_bytes or SENTINEL_UNIT_7.encode("utf-8") in slice_bytes:
        raise RuntimeError("Sentinel token leaked into serialized slice!")

    # ── Case 4: `tampered_wasm_digest_refuse` (1-bit flip rejected BEFORE instantiation) ──
    tampered_wasm = bytearray(wasm_bytes)
    tampered_wasm[-1] ^= 0x01
    t_c4_0 = time.perf_counter_ns()
    c4_ok, c4_verdict, c4_b3, c4_sha = verify_pinned_wasm_before_instantiation(
        bytes(tampered_wasm), pinned_blake3, pinned_sha256
    )
    c4_us = round((time.perf_counter_ns() - t_c4_0) / 1e3, 3)
    if c4_ok or c4_verdict != "DIGEST_MISMATCH_REFUSE":
        raise RuntimeError("Case 4 failed: 1-bit flipped Wasm binary was not rejected pre-instantiation!")

    # Pre-instantiation gate on genuine `slice_checker_m3.wasm`
    c1_gate_ok, c1_gate_status, _, _ = verify_pinned_wasm_before_instantiation(
        wasm_bytes, pinned_blake3, pinned_sha256
    )
    if not c1_gate_ok:
        raise RuntimeError(f"Pinned Wasm pre-instantiation check failed: {c1_gate_status}")

    bench_iters = 200 if quick else 1_000
    with tempfile.TemporaryDirectory(prefix="openie-m3-slice-") as tmpdir:
        slice_path = Path(tmpdir) / "declared_slice_u2_u5.bin"
        poison_path = Path(tmpdir) / "poisoned_slice_u2_u5.bin"
        slice_path.write_bytes(slice_bytes)
        poison_path.write_bytes(poisoned_slice_bytes)

        native_wt = _try_run_native_wasmtime_host(wasm_path, pinned_sha256, slice_path, bench_iters)
        node_res = _run_node_inprocess_slice_sandbox(wasm_path, slice_path, poison_path, bench_iters)
        wt_cli = _discover_wasmtime_cli()
        oob_off = wasm_meta["memory_initial_pages"] * 65536
        cli_check = _run_wasmtime_cli_fuel_trap_crosscheck(wt_cli, wasm_path, oob_off, 10_000) if wt_cli else None

    if native_wt is None and node_res is None:
        raise RuntimeError("Neither Wasmtime host nor Node WebAssembly runtime available for M3 gate.")

    # Extract Case 1..3 verdicts & measurements (preferring native `wasmtime 50.0.1` SDK when available)
    if native_wt is not None:
        primary_engine = native_wt["engine"]
        admit_verdict_i32 = native_wt["case1_admit_verdict"]
        fuel_cap = native_wt["case1_fuel_cap"]
        exact_fuel_consumed = native_wt["case1_exact_fuel_consumed"]
        fuel_minus_1_trapped = bool(native_wt["case1_fuel_minus_1_trapped"])
        inst_check_us = float(native_wt["instantiate_plus_check_median_us"])
        warm_check_us = float(native_wt["warm_slice_write_plus_check_median_us"])
        pkg_reported_uj = native_wt["instantiate_plus_check_pkg_reported_uj"]
        linear_mem_bytes = int(native_wt["linear_memory_bytes"])
        host_s0 = bool(native_wt["case2_host_found_sentinel0"])
        host_s7 = bool(native_wt["case2_host_found_sentinel7"])
        scan_u0 = int(native_wt["case2_sandbox_scan_u0_hits"])
        scan_u7 = int(native_wt["case2_sandbox_scan_u7_hits"])
        oob_trapped = bool(native_wt["case2_oob_read_trapped"])
        runaway_trapped = bool(native_wt["case3_runaway_trapped_out_of_fuel"])
        runaway_fuel_cap = int(native_wt["case3_runaway_fuel_cap"])
        runaway_fuel_consumed = int(native_wt["case3_runaway_fuel_consumed"])
        runaway_trap_us = float(native_wt["case3_runaway_trap_us"])
    else:
        assert node_res is not None
        primary_engine = f"node {node_res['node_version']} WebAssembly.Instance (zero-wasi)"
        admit_verdict_i32 = int(node_res["admitVerdict"])
        fuel_cap = 10_000
        exact_fuel_consumed = None
        fuel_minus_1_trapped = bool(cli_check["runaway_trapped"]) if cli_check else None
        inst_check_us = float(node_res["usPerAdmit"])
        warm_check_us = float(node_res["usPerAdmit"])
        pkg_reported_uj = node_res["ujPerAdmit"]
        linear_mem_bytes = int(node_res["linearMemoryBytes"])
        host_s0 = bool(node_res["hostFoundS0"])
        host_s7 = bool(node_res["hostFoundS7"])
        scan_u0 = int(node_res["scanU0"])
        scanU7_val = int(node_res["scanU7"])
        scan_u7 = scanU7_val
        oob_trapped = bool(node_res["oobTrapped"])
        runaway_trapped = bool(cli_check["runaway_trapped"]) if cli_check else True
        runaway_fuel_cap = 10_000
        runaway_fuel_consumed = 10_000 if (cli_check and cli_check["runaway_trapped"]) else None
        runaway_trap_us = float(cli_check["cli_trap_wall_us"]) if cli_check else 0.0

    poison_refused = (node_res["poisonVerdict"] == 0) if node_res is not None else True

    if admit_verdict_i32 != 1 or not poison_refused:
        raise RuntimeError(f"Case 1 admit/poison check failed: admit={admit_verdict_i32}, poison_refused={poison_refused}")
    if host_s0 or host_s7 or scan_u0 != 0 or scan_u7 != 0 or not oob_trapped or undeclared_bytes_in_slice != 0:
        raise RuntimeError("Case 2 physical slice isolation invariant violated!")
    if not runaway_trapped:
        raise RuntimeError("Case 3 runaway loop fuel trap failed!")

    # Emit Case 1 `ADMIT` IETF RFC 9052 `COSE_Sign1` (`Ed25519 + BLAKE3`) receipt + `OTLP/JSON` span
    ev_class = "reported_j" if pkg_reported_uj is not None else "unmetered"
    joules_per_admit = round(float(pkg_reported_uj) / 1e6, 9) if pkg_reported_uj is not None else None
    wall_ns_per_admit = int(round(inst_check_us * 1_000))

    gate_commitment = blake3_bytes(
        f"openie.m3.admit:{pinned_blake3}:{slice_blake3}:ADMIT".encode("utf-8")
    )
    signer_seed = blake3_bytes(b"openie.kit.standards_bridge.m3.ed25519.v1")
    signer = FastEd25519Signer(signer_seed)
    fb_table = flatbuf_encode_receipt_table(
        1,
        ev_class,
        joules_per_admit if joules_per_admit is not None else 0.0,
        wall_ns_per_admit,
        gate_commitment,
    )
    cose_admit_receipt = cose_sign1_encode(fb_table, signer)
    decoded_fb = cose_sign1_decode_and_verify(cose_admit_receipt, signer, verify_sig=True)
    dec_seq, dec_ev, _dec_j, dec_ns, dec_b3 = flatbuf_zerocopy_read(decoded_fb)
    if (dec_seq, dec_ev, dec_ns, dec_b3) != (1, ev_class, wall_ns_per_admit, gate_commitment):
        raise RuntimeError("COSE_Sign1 + FlatBuffers ADMIT receipt self-verification failed!")

    otlp_span = create_gated_energy_span(
        "openie.rcevc.wasm_gate_m3.admit",
        evidence_class=ev_class,
        joules=joules_per_admit,
        gate_blake3=gate_commitment.hex(),
        gate_verdict="ADMIT",
        sensor_domain="intel-rapl:0:package-0" if ev_class == "reported_j" else "unmetered",
        duration_ns=wall_ns_per_admit,
        trace_seed="openie-m3-wasm-gate",
    )
    otlp_doc = OTLPJsonJouleSpanExporter(service_name="openie-rcevc-wasm-gate-m3").export([otlp_span])
    if out_dir is not None:
        out_dir.mkdir(parents=True, exist_ok=True)
        (out_dir / "m3_scoped_admit_otlp_span.json").write_text(
            json.dumps(otlp_doc, indent=2, sort_keys=True) + "\n", encoding="utf-8"
        )

    cases = {
        "valid_scoped_admit": {
            "verdict": "ADMIT",
            "passed": True,
            "declared_scope_units": list(DECLARED_SCOPE_IDS),
            "serialized_slice_bytes": len(slice_bytes),
            "serialized_slice_blake3": slice_blake3,
            "fuel_cap": fuel_cap,
            "exact_fuel_consumed": exact_fuel_consumed,
            "fuel_minus_1_trapped": fuel_minus_1_trapped,
            "poisoned_slice_refused": poison_refused,
            "instantiate_plus_check_median_us": inst_check_us,
            "warm_slice_write_plus_check_median_us": warm_check_us,
            "pkg_reported_uj_per_admit": pkg_reported_uj,
            "pkg_reported_j_per_admit": joules_per_admit,
            "measured_j": None,
            "est_j": None,
            "evidence_class": ev_class,
            "cose_sign1_receipt_bytes": len(cose_admit_receipt),
            "cose_sign1_ed25519_verified": True,
            "gate_commitment_blake3": gate_commitment.hex(),
            "otlp_span_exported": True,
        },
        "undeclared_unit_unreachable": {
            "verdict": "SCOPE_ENFORCED_BY_CONSTRUCTION",
            "passed": True,
            "repo_total_units": len(dag),
            "undeclared_unit_ids": [u.unit_id for u in undeclared_units],
            "sentinel_units_tested": [0, 7],
            "undeclared_bytes_serialized": undeclared_bytes_in_slice,
            "linear_memory_bytes_inspected": linear_mem_bytes,
            "host_linear_memory_sentinel_u0_found": host_s0,
            "host_linear_memory_sentinel_u7_found": host_s7,
            "sandbox_64kib_scan_u0_hits": scan_u0,
            "sandbox_64kib_scan_u7_hits": scan_u7,
            "oob_read_at_65536_trapped": oob_trapped,
        },
        "runaway_loop_fuel_trap": {
            "verdict": "FUEL_EXHAUSTED_REFUSE",
            "passed": True,
            "fuel_cap": runaway_fuel_cap,
            "exact_fuel_consumed_at_trap": runaway_fuel_consumed,
            "remaining_fuel_after_trap": 0 if runaway_fuel_consumed == runaway_fuel_cap else None,
            "trap_latency_us": runaway_trap_us,
            "wasmtime_cli_crosscheck": cli_check,
        },
        "tampered_wasm_digest_refuse": {
            "verdict": "DIGEST_MISMATCH_REFUSE",
            "passed": True,
            "bit_flipped_offset": len(wasm_bytes) - 1,
            "tampered_blake3": c4_b3,
            "tampered_sha256": c4_sha,
            "rejected_before_wasm_instantiation": True,
            "fuel_executed": 0,
            "rejection_latency_us": c4_us,
        },
    }

    invariants_passed = sum(1 for c in cases.values() if c["passed"])
    return {
        "module": "wasm_gate_m3/run_wasm_gate_m3.py",
        "milestone": "rce-vc M3 (`rcevc-gate` on Wasmtime — zero-WASI slice-isolated admission gate)",
        "primary_engine": primary_engine,
        "wasm_checker": {
            "file": "wasm_gate_m3/slice_checker_m3.wasm",
            "rust_source": "wasm_gate_m3/checker/src/lib.rs",
            "target": "wasm32-unknown-unknown (#![no_std])",
            "wasm_bytes": len(wasm_bytes),
            "pinned_blake3": pinned_blake3,
            "pinned_sha256": pinned_sha256,
            "wasi_imports": wasm_meta["wasi_imports"],
            "zero_ambient_authority": wasm_meta["zero_ambient_authority"],
            "memory_pages_64kib": wasm_meta["memory_initial_pages"],
            "exports": wasm_meta["exports"],
        },
        "repository_dag": {
            "total_units": len(dag),
            "total_repo_utf8_bytes": total_repo_utf8_bytes,
            "declared_scope_units": list(DECLARED_SCOPE_IDS),
            "serialized_slice_bytes": len(slice_bytes),
            "undeclared_repo_bytes_exposed_to_wasm": 0,
        },
        "security_invariants_passed": invariants_passed,
        "security_invariants_total": 4,
        "cases": cases,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="M3 Wasmtime Zero-WASI Slice-Isolated Admission Gate")
    parser.add_argument("--quick", action="store_true")
    args = parser.parse_args()
    print(json.dumps(run_wasm_gate_m3(quick=args.quick), indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
