// SPDX-License-Identifier: Apache-2.0
//! M3 (`rcevc-gate` on Wasmtime): Zero-WASI `#![no_std]` Slice-Isolated Admission Checker.
//!
//! Compiled to `wasm32-unknown-unknown` with ZERO host/WASI imports (`import_count == 0`):
//!   - No filesystem, no network, no clock, no environment variables, no syscalls.
//!   - Receives *only* the host-serialized binary slice `SLICE1` for its declared scope
//!     `S = {unit_2, unit_5}` inside linear memory `[SLICE_ARENA_OFFSET .. +SLICE_ARENA_CAP]`.
//!
//! Exports:
//!   - `slice_arena_ptr() -> i32`
//!   - `slice_arena_cap() -> i32`
//!   - `check_declared_slice(ptr: i32, len: i32) -> i32` (`1` = ADMIT, `<= 0` = REFUSE)
//!   - `adversarial_scan_u64(needle: u64) -> i32` (scans all 64 KiB reachable linear memory)
//!   - `adversarial_oob_read(offset: i32) -> i32` (attempts out-of-bounds read -> deterministic trap)
//!   - `runaway_nonterminating_check(ptr: i32, len: i32) -> i32` (diverges -> fuel exhaustion trap)

#![no_std]

use core::panic::PanicInfo;

#[panic_handler]
fn panic(_info: &PanicInfo) -> ! {
    core::arch::wasm32::unreachable()
}

const SLICE_MAGIC: &[u8; 8] = b"RCEVCS1\0";
const EXPECTED_SCHEMA_VER: u16 = 1;
const DECLARED_UNIT_A: u16 = 2;
const DECLARED_UNIT_B: u16 = 5;
const FORBIDDEN_TOKEN: &[u8] = b"UNSAFE_POISON";
const REQUIRED_SIG_FRAGMENT: &[u8] = b"Result<u64, GateErr>";

/// Dedicated 32 KiB input slice arena inside the checker's isolated 64 KiB linear memory page.
#[repr(C, align(16))]
struct AlignedArena([u8; 32768]);

static mut SLICE_ARENA: AlignedArena = AlignedArena([0u8; 32768]);

#[no_mangle]
pub extern "C" fn slice_arena_ptr() -> i32 {
    unsafe { core::ptr::addr_of!(SLICE_ARENA.0) as *const u8 as usize as i32 }
}

#[no_mangle]
pub extern "C" fn slice_arena_cap() -> i32 {
    32768
}

#[inline]
fn fnv1a64(bytes: &[u8]) -> u64 {
    let mut h: u64 = 0xcbf29ce484222325;
    let mut i = 0;
    while i < bytes.len() {
        h ^= bytes[i] as u64;
        h = h.wrapping_mul(0x100000001b3);
        i += 1;
    }
    h
}

#[inline]
fn contains_subslice(haystack: &[u8], needle: &[u8]) -> bool {
    if needle.is_empty() || haystack.len() < needle.len() {
        return false;
    }
    let limit = haystack.len() - needle.len();
    let mut i = 0;
    while i <= limit {
        let mut j = 0;
        while j < needle.len() && haystack[i + j] == needle[j] {
            j += 1;
        }
        if j == needle.len() {
            return true;
        }
        i += 1;
    }
    false
}

#[inline]
fn balanced_braces_and_fn(body: &[u8]) -> bool {
    if !contains_subslice(body, b"pub fn ") || !contains_subslice(body, REQUIRED_SIG_FRAGMENT) {
        return false;
    }
    let mut depth: i32 = 0;
    let mut saw_brace = false;
    let mut i = 0;
    while i < body.len() {
        match body[i] {
            b'{' => {
                depth += 1;
                saw_brace = true;
            }
            b'}' => {
                depth -= 1;
                if depth < 0 {
                    return false;
                }
            }
            _ => {}
        }
        i += 1;
    }
    saw_brace && depth == 0
}

#[inline]
fn read_u16_le(buf: &[u8], pos: usize) -> Option<u16> {
    if pos + 2 > buf.len() {
        return None;
    }
    Some(u16::from_le_bytes([buf[pos], buf[pos + 1]]))
}

#[inline]
fn read_u32_le(buf: &[u8], pos: usize) -> Option<u32> {
    if pos + 4 > buf.len() {
        return None;
    }
    Some(u32::from_le_bytes([buf[pos], buf[pos + 1], buf[pos + 2], buf[pos + 3]]))
}

#[inline]
fn read_u64_le(buf: &[u8], pos: usize) -> Option<u64> {
    if pos + 8 > buf.len() {
        return None;
    }
    Some(u64::from_le_bytes([
        buf[pos],
        buf[pos + 1],
        buf[pos + 2],
        buf[pos + 3],
        buf[pos + 4],
        buf[pos + 5],
        buf[pos + 6],
        buf[pos + 7],
    ]))
}

/// Pure memory-slice admission gate:
///   Returns `1` (`ADMIT`) iff `[ptr .. ptr+len]` is a valid `SLICE1` capsule containing
///   EXACTLY declared scope `S = {unit_2, unit_5}`, with intact `fnv1a64` digests, closed
///   intra-slice dependency `unit_5 -> unit_2`, balanced Rust `pub fn` items with
///   `Result<u64, GateErr>`, and zero `UNSAFE_POISON` tokens.
///   Returns `<= 0` on any scope, integrity, or policy violation.
#[no_mangle]
pub extern "C" fn check_declared_slice(ptr: i32, len: i32) -> i32 {
    if ptr < 0 || len < 12 {
        return -1;
    }
    let start = ptr as usize;
    let slice_len = len as usize;
    let mem_bytes = core::arch::wasm32::memory_size(0) * 65536;
    if start.saturating_add(slice_len) > mem_bytes {
        return -1;
    }

    let buf = unsafe { core::slice::from_raw_parts(start as *const u8, slice_len) };
    let mut m = 0;
    while m < 8 {
        if buf[m] != SLICE_MAGIC[m] {
            return -2;
        }
        m += 1;
    }

    let schema_ver = match read_u16_le(buf, 8) {
        Some(v) => v,
        None => return -2,
    };
    let unit_count = match read_u16_le(buf, 10) {
        Some(c) => c,
        None => return -2,
    };
    if schema_ver != EXPECTED_SCHEMA_VER || unit_count != 2 {
        return -3;
    }

    let mut pos: usize = 12;
    let mut saw_unit_2 = false;
    let mut saw_unit_5 = false;
    let mut unit_5_depends_on_2 = false;

    let mut idx = 0;
    while idx < unit_count {
        let unit_id = match read_u16_le(buf, pos) {
            Some(v) => v,
            None => return -4,
        };
        let dep_count = match read_u16_le(buf, pos + 2) {
            Some(v) => v,
            None => return -4,
        };
        let body_len = match read_u32_le(buf, pos + 4) {
            Some(v) => v as usize,
            None => return -4,
        };
        let expected_fnv = match read_u64_le(buf, pos + 8) {
            Some(v) => v,
            None => return -4,
        };
        pos += 16;

        // Enforce declared scope S = {unit_2, unit_5} strictly inside checker too
        if unit_id != DECLARED_UNIT_A && unit_id != DECLARED_UNIT_B {
            return -5;
        }

        let deps_bytes = (dep_count as usize).saturating_mul(2);
        if pos.saturating_add(deps_bytes).saturating_add(body_len) > buf.len() {
            return -6;
        }

        let mut d = 0;
        while d < dep_count as usize {
            let dep_id = match read_u16_le(buf, pos + d * 2) {
                Some(v) => v,
                None => return -6,
            };
            if dep_id != DECLARED_UNIT_A && dep_id != DECLARED_UNIT_B {
                return -7; // Dependency escapes declared slice S
            }
            if unit_id == DECLARED_UNIT_B && dep_id == DECLARED_UNIT_A {
                unit_5_depends_on_2 = true;
            }
            d += 1;
        }
        pos += deps_bytes;

        let body = &buf[pos..pos + body_len];
        pos += body_len;

        if fnv1a64(body) != expected_fnv {
            return -8;
        }
        if contains_subslice(body, FORBIDDEN_TOKEN) {
            return 0; // Policy refusal: forbidden token present
        }
        if !balanced_braces_and_fn(body) {
            return 0; // Structural/signature refusal
        }

        if unit_id == DECLARED_UNIT_A {
            saw_unit_2 = true;
        } else if unit_id == DECLARED_UNIT_B {
            saw_unit_5 = true;
        }
        idx += 1;
    }

    if pos != buf.len() || !saw_unit_2 || !saw_unit_5 || !unit_5_depends_on_2 {
        return -9;
    }
    1
}

/// Adversarial in-sandbox scanner for Case 2 (`undeclared_unit_unreachable`):
/// Scans EVERY reachable byte across the entire Wasm linear memory (`0 .. pages * 65536`)
/// searching for an 8-byte sentinel prefix from undeclared units (`unit_0`, `unit_7`).
#[no_mangle]
pub extern "C" fn adversarial_scan_u64(needle_le: u64) -> i32 {
    let total_bytes = core::arch::wasm32::memory_size(0) * 65536;
    if total_bytes < 16 {
        return 0;
    }
    // Keep needle strictly in Wasm i64 local registers (never spill needle onto shadow stack!)
    let b_expect0 = (needle_le & 0xff) as u8;
    let limit = total_bytes - 8;
    let mut matches: i32 = 0;
    // Start at address 1 (address 0 is Rust's non-null guard in `read_volatile`)
    let mut i: usize = 1;
    while i <= limit {
        let b0 = unsafe { core::ptr::read_volatile(i as *const u8) };
        if b0 == b_expect0 {
            let mut ok = true;
            let mut k: usize = 1;
            while k < 8 {
                let bk = unsafe { core::ptr::read_volatile((i + k) as *const u8) };
                let exp_k = ((needle_le >> (k * 8)) & 0xff) as u8;
                if bk != exp_k {
                    ok = false;
                    break;
                }
                k += 1;
            }
            if ok {
                matches += 1;
            }
        }
        i += 1;
    }
    matches
}

/// Adversarial out-of-bounds probe (`offset >= memory_size * 65536`): must trap in Wasmtime!
#[no_mangle]
pub extern "C" fn adversarial_oob_read(offset: i32) -> i32 {
    let ptr = (offset as usize) as *const u8;
    unsafe { core::ptr::read_volatile(ptr) as i32 }
}

/// Malicious/buggy non-terminating checker for Case 3 (`runaway_loop_fuel_trap`):
/// Deterministic infinite state-mixing loop that must trap at the exact Wasmtime fuel ceiling.
#[no_mangle]
pub extern "C" fn runaway_nonterminating_check(ptr: i32, len: i32) -> i32 {
    let mut acc: u32 = (ptr as u32) ^ (len as u32) ^ 0x9e37_79b9;
    loop {
        acc = acc.wrapping_mul(1664525).wrapping_add(1013904223);
        core::hint::black_box(acc);
    }
}
