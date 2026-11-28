# Kit #9 (`standards-bridge`) — Empirical Results

- **Provenance Tier:** `Signed Provenance · Self-Checked` (`BLAKE3` + `Ed25519`; never self-labeled `"Verified"`)
- **Receipt Body `BLAKE3`:** `8e5a9a432c47b607e18ef8472cf029722d375873c9a3a39344bec6d521de40ee`
- **CPU / OS:** `AMD RYZEN AI MAX+ 395 w/ Radeon 8060S` (`32` logical CPUs, `Linux 7.0.0-43-generic x86_64`)
- **License & Lock-In:** `100% Apache-2.0` (`OpenTelemetry` + `IETF RFC 9052 COSE_Sign1` + `FlatBuffers` + `Wasmtime`/`WebAssembly` + `LLVM MLIR/CIRCT` + `IEEE 1364 Verilog`; zero `BSL-1.1` dependencies)

## 1. OpenTelemetry Orthogonal Energy Exporter (`otel/otel_joule_span.py`)

- Semantic convention schema: `otel/semconv_openie_energy.yaml` (`SHA-256 = 3732052aa2d9eb2a...`)
- Unit tests passed: `2 / 2`
- Automated `OrthogonalityViolationError` cross-class sum rejections verified: `3 / 3` (`measured_j + reported_j`, `measured_j + est_j`, `reported_j + est_j` all blocked)

## 2. Wire Codec Head-to-Head (`10,000` Signed `Ed25519` + `BLAKE3` Receipts)

| Receipt Wire Codec | Receipts | Wire Size (`B`) | Encode (`µs`) | Decode + Verify (`µs`) | Roundtrip (`µs`) | RAPL `reported_j` (`µJ / receipt`) | Mismatches |
|---|---|---|---|---|---|---|---|
| `utf8_json_signed` | `10000` | `371.6` | `39.92` | `88.515` | `128.435` | `16485.941 µJ` | `0` |
| `ietf_rfc9052_cose_sign1_cbor` | `10000` | `144.7` | `45.418` | `91.49` | `136.909` | `18175.195 µJ` | `0` |
| `cose_sign1_flatbuf_zerocopy` | `10000` | `161.0` | `34.133` | `83.338` | `117.471` | `15362.087 µJ` | `0` |
| `compact_wai1_64b_header_signed` | `10000` | `128.0` | `27.839` | `70.84` | `98.68` | `12255.772 µJ` | `0` |

## 3. WebAssembly Front-Door Fuel vs. Physical Joules (`10,000,000` Ops: L1 ALU vs. 64 MiB DRAM)

- **Bytecode Alliance `wasmtime 50.0.1 (c307ec81d 2026-10-29)` Deterministic Fuel Proof:** `l1_alu_register_10m` exact fuel = **`330000004`**, `dram_thrash_64mib_10m` exact fuel = **`330000004`** (**fuel ratio = `1.0x`**; both deterministically trap at `fuel = 330000003`!). End-to-end CLI RAPL `reported_j`: L1 = `0.91139 J` vs. 64 MiB DRAM = `10.472648 J` (**`11.491x` physical energy ratio at `1.0x` fuel**).
- **Steady-State Pre-Faulted In-Process `node v22.22.1 WebAssembly.Instance` (`16,384` 4 KiB pages pre-touched):** L1 ALU median = `8.33 ms` (`0.629815 J` `reported_j`) vs. 64 MiB DRAM thrash = `84.624 ms` (`5.817575 J` `reported_j`) -> **`10.159x` wall-time and `9.237x` physical `reported_j` divergence at `1.000000x` Wasm instruction fuel!**

## 4. `M3` Zero-WASI Slice-Isolated Wasmtime Gate (`wasm_gate_m3/run_wasm_gate_m3.py`)

- **Checker Binary (`wasm_gate_m3/slice_checker_m3.wasm`):** `1882 B` (`wasm32-unknown-unknown (#![no_std])`, WASI/host imports = **`0`**, `BLAKE3 = 9052890e0dba3a23...`, `SHA-256 = a0cad4dca131437d...`)
- **Engine & Security Invariants:** `wasmtime 50.0.1 (rust-sdk cranelift zero-wasi)` — **`4 / 4`** invariants passed across the `10`-unit repository DAG (declared scope `S = {unit_2, unit_5}`, `303 B` serialized slice):
  1. **`valid_scoped_admit` (`ADMIT`):** exact Wasmtime fuel consumed = **`20791`** / `50000` (`fuel - 1` trap verified = `True`), fresh instantiate + check median = **`10.641 µs`** (warm slice check = `1.035 µs`), RAPL energy = `777.792 µJ` (`reported_j`), `COSE_Sign1` (`161 B` `Ed25519+BLAKE3`) + `OTLP/JSON` span exported.
  2. **`undeclared_unit_unreachable` (`SCOPE_ENFORCED_BY_CONSTRUCTION`):** `0 B` of undeclared units (`unit_0`, `unit_7` sentinels + 6 sibling units) serialized; `65536 B` linear memory host + in-sandbox scan hits = **`0`** (`oob_read(65536)` trapped = `True`).
  3. **`runaway_loop_fuel_trap` (`FUEL_EXHAUSTED_REFUSE`):** non-terminating loop trapped deterministically at exact ceiling **`10000 / 10000`** fuel (`1.543 µs`).
  4. **`tampered_wasm_digest_refuse` (`DIGEST_MISMATCH_REFUSE`):** 1-bit flipped `.wasm` binary rejected *before* Wasm instantiation (`fuel_executed = 0`, `1337.881 µs`).

## 5. LLVM MLIR / CIRCT (`hw` + `comb`) & IEEE 1364 Verilog `2^N` Equivalence Proof

- **Exhaustive `2^6 = 64` LUT6 Minterms:** `0 / 64` mismatches (`High-Level Spec == CIRCT comb SSA IR == IEEE 1364 Verilog`)
- **Composed 2-Stage `2^10 = 1,024` Cone:** `0 / 1024` mismatches
- **Mutation Soundness (`Alive2`-style counterexample witness):** Caught injected `comb.and -> comb.or` fault at input vector `1`
- **Hardware EDA Toolchain Cross-Check:** `iverilog/vvp` 64-vec RTL sim = `True`, `yosys` UltraScale+ `xcup` LUT6 synthesis = `None` (`None` LUT cells)
