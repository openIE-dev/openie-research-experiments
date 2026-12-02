# Kit #19 — Proposition E4 Brownfield Cheapest-Gear (`G0/G1`) Coverage (`kits/brownfield-pr-coverage/`)

**Protocol ID:** `E4-BROWNFIELD-G0G1-v1`  
**Primary Papers:** [*The AI Coding Market*](https://research.openie.dev/papers/ai-coding-market/) (`Proposition E4`), [*Software Automation Pipelines*](https://research.openie.dev/papers/software-automation-pipelines/) (`SAP-F10`), and [*Residual Fabric Utilization*](https://research.openie.dev/papers/residual-fabric-utilization/) (`RFU-F2`)  
**License:** `Apache-2.0` (`Signed Provenance · Self-Checked` — never self-labeled `"Verified"`)

## What This Kit Tests

Measures the empirical cheapest-gear coverage fraction $\theta_{G_0 \cup G_1} \in [0, 1]$ across **32 public, OSI-licensed, non-fork brownfield GitHub repositories** (`4` strata × `8` repositories × `12` uniformly sampled `FAIL_TO_PASS` merged pull requests = **`N_elig = 384` eligible PRs**, alongside the complete unfiltered Intent-to-Treat draw ledger `N_raw`):

- **S1 (`S1_rust`)**: 8 Rust systems/CLI/library repositories (`10 KLOC <= tokei SLOC <= 500 KLOC`, created `< 2024-01-01`)
- **S2 (`S2_python`)**: 8 Python web/backend/data repositories
- **S3 (`S3_ts_js`)**: 8 TypeScript / JavaScript Node.js repositories
- **S4 (`S4_go_c`)**: 8 Go & ANSI C infrastructure/serialization/CLI repositories

### Hard Architectural & Statistical Guards

1. **Pre-Committed Sampling Frame (`SHA-256` & `BLAKE3`)**: Candidate merged PR metadata is hashed in `data/pr_sampling_frame_manifest.json` prior to `SplitMix64` sampling or diff inspection.
2. **Zero Silent Drops & Dual Denominators**: Pre-flight exclusions (`EX-1` non-code-only, `EX-2` broken base commit, `EX-3` zero executable/failing test oracle, `EX-4` external secret/network daemon dependency, `EX-5` `>5,000` LOC vendor dump) are logged verbatim in `data/drawn_prs_itt_ledger.jsonl` (`N_raw`). Parser or lifter limitations (`LIFT_UNSUPPORTED`), multi-hunk edits, and multi-file changes are **never** excluded — they remain in `N_elig = 384` and count as `G0/G1` misses.
3. **`Spec ⊥ Impl` Barrier**: `SpecOnlyContext` verifies that `test_patch` touches only test paths and raises `SpecImplBarrierViolation` if any non-test path enters `SpecOnlyContext`.
4. **Strict Chronological Causality**: `ChronologicalG0Store` orders all PRs by `merged_at` UTC and raises `ChronologicalLeakageError` if any crystal with `admitted_utc >= current_pr.merged_at` is queried.
5. **`G2..G5` Hard-Disabled**: Zero SMT `>10 ms` search, zero neural/EBM weights, zero LLM calls (`llm_calls == 0`), and `<= 5.0 s` CPU wall-clock cap per PR.
6. **Orthogonal Energy Ledger (`measured_j ⊥ reported_j ⊥ est_j ⊥ unmetered`)**: Physical inline DC rail shunts (`TI INA3221` + `TI INA238` on NVIDIA Jetson AGX Thor, `TI INA260` on AMD Kria KV260), Linux `powercap/intel-rapl` counters, and unmetered wall-clock runs are never summed or compared across classes.

## 1-Command Reproduction

```bash
./kits/brownfield-pr-coverage/run_kit.sh
```

Fast smoke test (`3` trials + unit/barrier/causality suite):

```bash
./kits/brownfield-pr-coverage/run_kit.sh --quick
```

## Summary of Recorded Reference Receipts (`RESULTS.md`)

- **Primary Eligible Coverage (`N_elig = 384`, `32` repos × `12` `FAIL_TO_PASS` merged PRs):** **`3 / 384 = 0.78%`**, two-sided **95% Wilson CI `[0.27%, 2.27%]`** (`3 / 37 = 8.11%`, 95% Wilson `[2.80%, 21.30%]` on single-statement `L0_L1` PRs; `0 / 347` on multi-statement/multi-hunk/multi-file `L2..L4` PRs without upfront `Form` structuring).
- **Unfiltered Intent-to-Treat (`N_raw = 4,432` drawn PRs):** **`3 / 4,432 = 0.07%`**, 95% Wilson CI **`[0.02%, 0.20%]`**.
- **Physical DC Shunt Telemetry (`NVIDIA Jetson AGX Thor`, `TI INA3221` `VDD_CPU_SOC_MSS` + `TI INA238` `VIN_CARRIER`, `measured_j`):** `187.73 J` gross (`IQR 3.92 J`), **`6.671 J` net dynamic (`17.37 mJ / PR`, `Falsifier 6` `4.1% <= 5.0%` PASS)** across `7` bit-identical sweeps (`6,133.80 ms` median; `BLAKE3` receipt `7ce368cf50229b70...`).
- **Unmetered Host Telemetry (`Apple M5 Max`, `unmetered`):** `7,968.91 ms` median across `5` bit-identical sweeps (`measured_j = null`; `BLAKE3` receipt `751d3203c88c6dcc...`).

See [`RESULTS.md`](RESULTS.md) and [`results/multi_substrate_receipts.json`](results/multi_substrate_receipts.json) for full stratum, rung, and shunt breakdowns.
