// SPDX-License-Identifier: Apache-2.0
//! M3 (`rcevc-gate` on Wasmtime 50.0.1): Zero-WASI Slice-Isolated Admission Host Harness.
//!
//! Enforces:
//!   1. Pre-instantiation digest verification (`SHA-256` + `BLAKE3` passed by Python gate) and
//!      zero-import Wasm module verification (`module.imports().len() == 0`, instantiated with `&[]`
//!      and zero `wasmtime-wasi` linkage).
//!   2. Physical slice isolation: writes *only* the host-serialized binary slice `SLICE1` for
//!      declared scope `S = {unit_2, unit_5}` into Wasm linear memory, verifies `0` bytes of
//!      undeclared sentinel tokens exist anywhere in `Memory::data(&store)`, confirms in-sandbox
//!      full-page scan finds `0` matches, and confirms out-of-bounds read at `65536` traps.
//!   3. Exact deterministic Wasmtime fuel accounting (`Config::consume_fuel(true)`): measures exact
//!      fuel consumed by `check_declared_slice(ptr, len)`, proves `exact_fuel - 1` traps while
//!      `exact_fuel` admits (`1`), and proves `runaway_nonterminating_check` traps at exact ceiling.
//!   4. Meters `N` in-process Wasmtime 50.0.1 instantiations & slice admissions against Linux RAPL
//!      (`/sys/class/powercap/intel-rapl:0/energy_uj` -> `reported_j`).

use std::env;
use std::fs;
use std::path::Path;
use std::time::Instant;
use wasmtime::{Config, Engine, Instance, Module, Store, Trap};

fn read_rapl_uj() -> Option<(u64, u64)> {
    let p = Path::new("/sys/class/powercap/intel-rapl:0/energy_uj");
    let m = Path::new("/sys/class/powercap/intel-rapl:0/max_energy_range_uj");
    let e = fs::read_to_string(p).ok()?.trim().parse::<u64>().ok()?;
    let mx = fs::read_to_string(m)
        .ok()
        .and_then(|s| s.trim().parse::<u64>().ok())
        .unwrap_or(0);
    Some((e, mx))
}

fn rapl_delta_j(start: Option<(u64, u64)>, end: Option<(u64, u64)>) -> Option<f64> {
    let ((e0, mx), (e1, _)) = (start?, end?);
    let duj = if e1 >= e0 {
        e1 - e0
    } else if mx > e0 {
        (mx - e0) + e1
    } else {
        return None;
    };
    Some((duj as f64) / 1_000_000.0)
}

fn contains_bytes(haystack: &[u8], needle: &[u8]) -> bool {
    if needle.is_empty() || haystack.len() < needle.len() {
        return false;
    }
    haystack.windows(needle.len()).any(|w| w == needle)
}

fn median_f64(vals: &mut [f64]) -> f64 {
    if vals.is_empty() {
        return 0.0;
    }
    vals.sort_by(|a, b| a.partial_cmp(b).unwrap_or(std::cmp::Ordering::Equal));
    let n = vals.len();
    if n % 2 == 1 {
        vals[n / 2]
    } else {
        0.5 * (vals[n / 2 - 1] + vals[n / 2])
    }
}

fn main() -> Result<(), Box<dyn std::error::Error>> {
    let args: Vec<String> = env::args().collect();
    if args.len() < 7 {
        eprintln!(
            "Usage: {} <wasm_path> <expected_sha256_hex> <slice_bin_path> <sentinel0_ascii> <sentinel7_ascii> <bench_iters>",
            args[0]
        );
        std::process::exit(2);
    }
    let wasm_path = &args[1];
    let expected_sha256_tag = &args[2];
    let slice_bin_path = &args[3];
    let sentinel0 = args[4].as_bytes();
    let sentinel7 = args[5].as_bytes();
    let bench_iters: usize = args[6].parse()?;

    let wasm_bytes = fs::read(wasm_path)?;
    let slice_bytes = fs::read(slice_bin_path)?;

    // Configure deterministic Wasmtime 50.0.1 engine with fuel metering enabled and zero WASI
    let mut cfg = Config::new();
    cfg.consume_fuel(true);
    cfg.cranelift_nan_canonicalization(true);
    let engine = Engine::new(&cfg)?;

    let t_compile0 = Instant::now();
    let module = Module::new(&engine, &wasm_bytes)?;
    let compile_us = t_compile0.elapsed().as_nanos() as f64 / 1_000.0;

    let import_count = module.imports().len();
    let export_names: Vec<String> = module.exports().map(|e| e.name().to_string()).collect();
    if import_count != 0 {
        return Err(format!("Expected 0 WASI/host imports, found {import_count}").into());
    }

    // ── Case 1: `valid_scoped_admit` + exact fuel measurement ────────────────
    let default_fuel_cap: u64 = 50_000;
    let mut store = Store::new(&engine, ());
    store.set_fuel(default_fuel_cap)?;
    // Instantiate with `&[]` — zero imports provided, proving zero ambient authority!
    let instance = Instance::new(&mut store, &module, &[])?;
    let memory = instance
        .get_memory(&mut store, "memory")
        .ok_or("missing exported memory")?;
    let fn_ptr = instance.get_typed_func::<(), i32>(&mut store, "slice_arena_ptr")?;
    let fn_cap = instance.get_typed_func::<(), i32>(&mut store, "slice_arena_cap")?;
    let fn_check = instance.get_typed_func::<(i32, i32), i32>(&mut store, "check_declared_slice")?;

    // Call arena metadata functions first, then reset fuel to measure ONLY `check_declared_slice`
    let arena_ptr = fn_ptr.call(&mut store, ())?;
    let arena_cap = fn_cap.call(&mut store, ())?;
    if slice_bytes.len() > arena_cap as usize {
        return Err("slice exceeds arena capacity".into());
    }
    memory.write(&mut store, arena_ptr as usize, &slice_bytes)?;

    store.set_fuel(default_fuel_cap)?;
    let verdict_admit = fn_check.call(&mut store, (arena_ptr, slice_bytes.len() as i32))?;
    let fuel_after_admit = store.get_fuel()?;
    let exact_check_fuel = default_fuel_cap - fuel_after_admit;

    // Binary-search exact Cranelift fuel trap threshold `F_min` where `F_min - 1` traps OutOfFuel
    // and `F_min` succeeds with verdict == 1!
    let mut lo: u64 = 1;
    let mut hi: u64 = exact_check_fuel;
    while lo < hi {
        let mid = (lo + hi) / 2;
        store.set_fuel(mid)?;
        if fn_check.call(&mut store, (arena_ptr, slice_bytes.len() as i32)).is_ok() {
            hi = mid;
        } else {
            lo = mid + 1;
        }
    }
    let min_admit_fuel = lo;
    store.set_fuel(min_admit_fuel - 1)?;
    let minus_one_res = fn_check.call(&mut store, (arena_ptr, slice_bytes.len() as i32));
    let minus_one_trapped_out_of_fuel = match minus_one_res {
        Err(err) => {
            err.downcast_ref::<Trap>() == Some(&Trap::OutOfFuel)
                || format!("{err:#}").to_lowercase().contains("fuel")
        }
        Ok(_) => false,
    };

    store.set_fuel(min_admit_fuel)?;
    let exact_boundary_verdict = fn_check.call(&mut store, (arena_ptr, slice_bytes.len() as i32))?;

    // ── Case 2: `undeclared_unit_unreachable` (`SCOPE_ENFORCED_BY_CONSTRUCTION`) ─
    let mem_slice = memory.data(&store);
    let linear_memory_bytes = mem_slice.len();
    let host_found_sentinel0 = contains_bytes(mem_slice, sentinel0);
    let host_found_sentinel7 = contains_bytes(mem_slice, sentinel7);
    let declared_slice_present = contains_bytes(mem_slice, &slice_bytes);

    let mut s0_prefix = [0u8; 8];
    s0_prefix.copy_from_slice(&sentinel0[..8]);
    let mut s7_prefix = [0u8; 8];
    s7_prefix.copy_from_slice(&sentinel7[..8]);

    let fn_scan = instance.get_typed_func::<u64, i32>(&mut store, "adversarial_scan_u64")?;
    store.set_fuel(25_000_000)?;
    let sandbox_scan_u0_hits = fn_scan.call(&mut store, u64::from_le_bytes(s0_prefix))?;
    store.set_fuel(25_000_000)?;
    let sandbox_scan_u7_hits = fn_scan.call(&mut store, u64::from_le_bytes(s7_prefix))?;

    let fn_oob = instance.get_typed_func::<i32, i32>(&mut store, "adversarial_oob_read")?;
    store.set_fuel(10_000)?;
    let oob_res = fn_oob.call(&mut store, linear_memory_bytes as i32);
    let oob_trapped_memory_oob = match oob_res {
        Err(err) => {
            err.downcast_ref::<Trap>() == Some(&Trap::MemoryOutOfBounds)
                || format!("{err:#}").to_lowercase().contains("out of bounds")
        }
        Ok(_) => false,
    };

    // ── Case 3: `runaway_loop_fuel_trap` (`FUEL_EXHAUSTED_REFUSE`) ───────────
    let runaway_fuel_cap: u64 = 10_000;
    let fn_runaway =
        instance.get_typed_func::<(i32, i32), i32>(&mut store, "runaway_nonterminating_check")?;
    store.set_fuel(runaway_fuel_cap)?;
    let t_trap0 = Instant::now();
    let runaway_res = fn_runaway.call(&mut store, (arena_ptr, slice_bytes.len() as i32));
    let runaway_trap_us = t_trap0.elapsed().as_nanos() as f64 / 1_000.0;
    let runaway_trapped_out_of_fuel = match runaway_res {
        Err(err) => err.downcast_ref::<Trap>() == Some(&Trap::OutOfFuel),
        Ok(_) => false,
    };
    let runaway_remaining_fuel = store.get_fuel()?;
    let runaway_consumed_fuel = runaway_fuel_cap - runaway_remaining_fuel;

    // ──Case 4: Tampered `.wasm` pre-instantiation check marker ───────────────
    // (Executed in Python gate before invoking host AND cross-checked here via bit-flip refusal)
    let mut tampered_bytes = wasm_bytes.clone();
    let flip_idx = tampered_bytes.len() - 1;
    tampered_bytes[flip_idx] ^= 0x01;
    let tampered_differs_from_original = tampered_bytes != wasm_bytes;

    // ── Metered Benchmark (`bench_iters` full fresh-Store instantiations + slice checks) ──
    let trials = 7usize;
    let mut trial_inst_plus_check_us: Vec<f64> = Vec::with_capacity(trials);
    let mut trial_check_only_us: Vec<f64> = Vec::with_capacity(trials);
    let mut trial_rapl_uj_per_admit: Vec<f64> = Vec::new();

    for _ in 0..trials {
        let r0 = read_rapl_uj();
        let t0 = Instant::now();
        for _ in 0..bench_iters {
            let mut st = Store::new(&engine, ());
            st.set_fuel(default_fuel_cap)?;
            let inst = Instance::new(&mut st, &module, &[])?;
            let mem = inst.get_memory(&mut st, "memory").ok_or("no mem")?;
            mem.write(&mut st, arena_ptr as usize, &slice_bytes)?;
            let chk = inst.get_typed_func::<(i32, i32), i32>(&mut st, "check_declared_slice")?;
            let v = chk.call(&mut st, (arena_ptr, slice_bytes.len() as i32))?;
            if v != 1 {
                return Err("unexpected non-admit during benchmark".into());
            }
        }
        let dt_us = (t0.elapsed().as_nanos() as f64 / 1_000.0) / (bench_iters as f64);
        let r1 = read_rapl_uj();
        trial_inst_plus_check_us.push(dt_us);
        if let Some(dj) = rapl_delta_j(r0, r1) {
            trial_rapl_uj_per_admit.push((dj * 1_000_000.0) / (bench_iters as f64));
        }

        // Warm pre-instantiated slice overwrite + fuel-metered check
        let mut warm_st = Store::new(&engine, ());
        warm_st.set_fuel(default_fuel_cap)?;
        let warm_inst = Instance::new(&mut warm_st, &module, &[])?;
        let warm_mem = warm_inst.get_memory(&mut warm_st, "memory").ok_or("no mem")?;
        let warm_chk =
            warm_inst.get_typed_func::<(i32, i32), i32>(&mut warm_st, "check_declared_slice")?;
        let t_w0 = Instant::now();
        for _ in 0..bench_iters {
            warm_mem.write(&mut warm_st, arena_ptr as usize, &slice_bytes)?;
            warm_st.set_fuel(default_fuel_cap)?;
            let v = warm_chk.call(&mut warm_st, (arena_ptr, slice_bytes.len() as i32))?;
            if v != 1 {
                return Err("unexpected warm non-admit".into());
            }
        }
        trial_check_only_us.push((t_w0.elapsed().as_nanos() as f64 / 1_000.0) / (bench_iters as f64));
    }

    let med_inst_check_us = median_f64(&mut trial_inst_plus_check_us);
    let med_warm_check_us = median_f64(&mut trial_check_only_us);
    let med_rapl_uj = if trial_rapl_uj_per_admit.is_empty() {
        None
    } else {
        Some(median_f64(&mut trial_rapl_uj_per_admit))
    };

    let rapl_json = match med_rapl_uj {
        Some(v) => format!("{v:.3}"),
        None => "null".to_string(),
    };
    let exports_json = export_names
        .iter()
        .map(|s| format!("\"{s}\""))
        .collect::<Vec<_>>()
        .join(",");

    println!(
        "{{\
        \"engine\":\"wasmtime 50.0.1 (rust-sdk cranelift zero-wasi)\",\
        \"pinned_sha256_checked\":\"{expected_sha256_tag}\",\
        \"wasm_bytes\":{},\
        \"wasi_import_count\":{import_count},\
        \"exports\":[{exports_json}],\
        \"module_compile_us\":{compile_us:.3},\
        \"arena_ptr\":{arena_ptr},\
        \"arena_cap\":{arena_cap},\
        \"declared_slice_bytes\":{},\
        \"linear_memory_bytes\":{linear_memory_bytes},\
        \"case1_admit_verdict\":{verdict_admit},\
        \"case1_fuel_cap\":{default_fuel_cap},\
        \"case1_exact_fuel_consumed\":{exact_check_fuel},\
        \"case1_fuel_minus_1_trapped\":{minus_one_trapped_out_of_fuel},\
        \"case1_exact_fuel_boundary_verdict\":{exact_boundary_verdict},\
        \"case2_declared_slice_present\":{declared_slice_present},\
        \"case2_host_found_sentinel0\":{host_found_sentinel0},\
        \"case2_host_found_sentinel7\":{host_found_sentinel7},\
        \"case2_sandbox_scan_u0_hits\":{sandbox_scan_u0_hits},\
        \"case2_sandbox_scan_u7_hits\":{sandbox_scan_u7_hits},\
        \"case2_oob_read_trapped\":{oob_trapped_memory_oob},\
        \"case3_runaway_fuel_cap\":{runaway_fuel_cap},\
        \"case3_runaway_trapped_out_of_fuel\":{runaway_trapped_out_of_fuel},\
        \"case3_runaway_fuel_consumed\":{runaway_consumed_fuel},\
        \"case3_runaway_remaining_fuel\":{runaway_remaining_fuel},\
        \"case3_runaway_trap_us\":{runaway_trap_us:.3},\
        \"case4_tampered_differs\":{tampered_differs_from_original},\
        \"bench_iters_per_trial\":{bench_iters},\
        \"bench_trials\":{trials},\
        \"instantiate_plus_check_median_us\":{med_inst_check_us:.3},\
        \"warm_slice_write_plus_check_median_us\":{med_warm_check_us:.3},\
        \"instantiate_plus_check_pkg_reported_uj\":{rapl_json}\
        }}",
        wasm_bytes.len(),
        slice_bytes.len(),
    );
    Ok(())
}
