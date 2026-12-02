# Kit #19 (`kits/brownfield-pr-coverage/`) — Proposition E4 Brownfield Cheapest-Gear (`G0/G1`) Coverage Results

- **Protocol ID:** `E4-BROWNFIELD-G0G1-v1`
- **Provenance Tier:** `Signed Provenance · Self-Checked` (`Apache-2.0` — never self-labeled `"Verified"`)
- **Pre-Committed Sampling Frame (`data/pr_sampling_frame_manifest.json`):**
  - `SHA-256`: `a000a1ec6c31f75a4006aabf62a2fb6a323529c477d4d09ab7316865a76cdd54`
  - `BLAKE3`: `2fd0ede5ea53a92459a883a4c108b6b1700a072be077a36d962e97d8bc59b5ba`
- **Eligible 384-PR Bundle (`data/eligible_384_prs.jsonl`):**
  - `BLAKE3`: `cd701d982d9668be9bf741d72beae159cabaea196d8517553c1410f2252abcc7` (`N_elig = 384`, `32` public non-fork OSI-licensed brownfield GitHub repositories × `12` live-worktree-verified `FAIL_TO_PASS` merged PRs)
- **Unfiltered Intent-to-Treat Draw Ledger (`data/drawn_prs_itt_ledger.jsonl`):**
  - `BLAKE3`: `e97ba340a853c09310b16b7d1245cab7b02a321c3b1e21d6afe7ca37d2b85d69` (`N_raw = 4,432` uniformly sampled merged PRs; `0` `LIFT_UNSUPPORTED` exclusions)

---

## 1. Headline Empirical Coverage (`Proposition E4`)

| Denominator / Metric | Closed (`k`) | Sample (`N`) | Point Estimate | Two-Sided 95% Wilson CI | Half-Width |
|---|---:|---:|---:|---|---:|
| **Primary Eligible `FAIL_TO_PASS` (`G0 + G1`, `N_elig`)** | **`3`** | **`384`** | **`0.78%`** | **`[0.27%, 2.27%]`** | `±1.00%` |
| `G0` Exact De Bruijn / `N64` Crystal Lookup (`C_struct = 0`) | `0` | `384` | `0.00%` | `[0.00%, 0.99%]` | `±0.50%` |
| `G1` Guarded AST Rewrite Ladder (`P1..P9`, `0` LLM calls) | `3` | `384` | `0.78%` | `[0.27%, 2.27%]` | `±1.00%` |
| **Unfiltered Intent-to-Treat Draw (`G0 + G1`, `N_raw`)** | **`3`** | **`4,432`** | **`0.07%`** | **`[0.02%, 0.20%]`** | `±0.09%` |

### Live-Oracle-Verified & 100%-AST-Mutant-Killed `G1` Closures (`0` LLM Calls)

| Repository | Stratum | PR | Merged UTC | File & Line (`0`-idx) | Deterministic `G1` Rule | Live Upstream Test Suite | AST Mutants Killed |
|---|---|---:|---|---|---|---|---|
| `pallets/werkzeug` | `S2_python` | `#2971` | `2024-10-27T23:48:11Z` | `src/werkzeug/security.py:9` | `P8_num_600000_to_1000000` (`Spec` constant sync) | `PASS` (`2.58 ms`) | `100%` (`PASS`) |
| `spf13/cobra` | `S4_go_c` | `#1771` | `2022-08-13T21:31:46Z` | `doc/yaml_docs.go:130` | `P9_member_rename_Name_to_CommandPath` (`Rung e` rename) | `PASS` (`9.82 ms`) | `100%` (`PASS`) |
| `mochajs/mocha` | `S3_ts_js` | `#6367` | `2026-10-18T03:30:14Z` | `lib/nodejs/esm-utils.cjs:112` | `P3_or_to_and_sym` (`\|\|` $\to$ `&&` connective fix) | `PASS` (`11.76 ms`) | `100%` (`PASS`) |

---

## 2. Edit-Complexity Dissection (`LADDER.md` Rungs) & Why `C_struct(L)` Matters

| Edit-Complexity Rung | Eligible PRs (`n`) | Share of `N_elig = 384` | `G0 + G1` Hits (`k`) | Point Estimate | Two-Sided 95% Wilson CI |
|---|---:|---:|---:|---:|---|
| **`L0_L1_single_statement`** (`<= 2` non-blank changed LOC, `1` hunk, `1` file) | `37` | `9.64%` | **`3`** | **`8.11%`** | **`[2.80%, 21.30%]`** |
| **`L2_single_hunk_small`** (`3–8` non-blank changed LOC, `1` hunk, `1` file) | `51` | `13.28%` | `0` | `0.00%` | `[0.00%, 7.00%]` |
| **`L3_single_hunk_large`** (`>= 9` non-blank changed LOC, `1` hunk, `1` file) | `46` | `11.98%` | `0` | `0.00%` | `[0.00%, 7.71%]` |
| **`L3_multi_hunk_single_file`** (`>= 2` hunks, `1` file) | `120` | `31.25%` | `0` | `0.00%` | `[0.00%, 3.10%]` |
| **`L4_multi_file`** (`>= 2` modified code files) | `130` | `33.85%` | `0` | `0.00%` | `[0.00%, 2.87%]` |

**Architectural Interpretation (`OQ-6`, `SAP-F10`, `RFU-F2`):**
- **Structured Domain Simulation vs. Unstructured Cold Brownfield (`OQ-6` Disproved for Cold Unstructured Repos):** The `81.7%` (`245 / 300`) `G0/G1` rate in `Kit #18` (`RFU-F2`) models a **post-structuring** stream after paying the upfront canonical lifting outlay $C_{\text{struct}}(L)$ (`RFU` §4.1). Across **unstructured cold public brownfield GitHub PRs ($C_{\text{struct}} = 0$)**, `90.36%` (`347 / 384`) of real `FAIL_TO_PASS` merged PRs span multiple statements, multiple hunks (`31.25%`), or multiple files (`33.85%`). Without canonical `Form` decomposition, `G0/G1` closes **`0.78%` (`3 / 384`, 95% Wilson `[0.27%, 2.27%]`; `8.11%` = `3 / 37` on single-statement PRs)** and legitimately escalates the remaining `99.22%` (`381 / 384`) to `G2`–`G5` (`CEGIS`, `FormJEPA`, frontier synthesis, and human intent settlement).
- **Zero Silent Exclusions & Zero False Admissions:** `0` PRs were excluded for parser or lifter limitations (`lift_unsupported_prs_excluded == 0`), and `0` broken or mutant-vacuous candidates were admitted (`false_positive_broken_commits_admitted == 0`).

---

## 3. Stratum Breakdown (`4 × 96 = 384`) & Unfiltered `ITT` Exclusions (`N_raw = 4,432`)

| Stratum | Repositories (`8` per stratum) | `G0` Hits | `G1` Hits | `G0 + G1` / `n_s` | 95% Wilson CI |
|---|---|---:|---:|---:|---|
| **`S1_rust`** | `ripgrep`, `chrono`, `clap`, `crossbeam`, `http`, `rayon`, `itertools`, `regex` | `0` | `0` | `0 / 96` (`0.00%`) | `[0.00%, 3.85%]` |
| **`S2_python`** | `click`, `flask`, `jinja`, `werkzeug`, `requests`, `packaging`, `attrs`, `rich` | `0` | `1` | `1 / 96` (`1.04%`) | `[0.18%, 5.67%]` |
| **`S3_ts_js`** | `cheerio`, `express`, `fastify`, `dayjs`, `immer`, `marked`, `mocha`, `commander.js` | `0` | `1` | `1 / 96` (`1.04%`) | `[0.18%, 5.67%]` |
| **`S4_go_c`** | `cJSON`, `hcl`, `lz4`, `go-toml`, `cobra`, `testify`, `zap`, `urfave/cli` | `0` | `1` | `1 / 96` (`1.04%`) | `[0.18%, 5.67%]` |

**Unfiltered `N_raw = 4,432` Pre-Flight Ledger:**
- `ELIGIBLE` (`FAIL_TO_PASS` verified in live isolated worktree): **`384`** (`8.66%`)
- `EX-1_non_code_only` (docs, CI YAML, lockfile bumps, comments): **`2,111`** (`47.63%`)
- `EX-3` (`zero_executable_spec` `1,281` + `non_failing_or_env_skip` `328` + `non_failing_oracle` `66`): **`1,675`** (`37.79%`)
- `EX-2_broken_base_or_env` (historical commit does not build or pass post-merge in clean local toolchain): **`225`** (`5.08%`)
- `EX-5_mega_vendor_dump` (`> 5,000` changed lines or `> 40` files): **`37`** (`0.83%`)

---

## 4. Orthogonal Multi-Substrate Receipts (`measured_j ⊥ unmetered`)

Energy classes are strictly separated and **never summed or compared across sensor classes**:

| Substrate | Evidence Class | Hardware Sensor & Rail | `Falsifier 6` Idle Drift | Sweep Wall Time (`384` PRs, Median / IQR) | Gross `measured_j` (`384` PRs, Median / IQR) | Net Dynamic `measured_j` (`384` PRs / Per PR) | Determinism (`0` Divergences) | Signed Receipt (`BLAKE3`) |
|---|---|---|---|---|---|---|---|---|
| **NVIDIA Jetson AGX Thor** (`14-core aarch64`, `Linux 6.8.12-tegra`) | **`measured_j`** | `TI INA3221` (`VDD_CPU_SOC_MSS`, `~188 Hz`) + `TI INA238` (`VIN_CARRIER`) | **`4.1% <= 5.0%` (`PASS`)** (`29.52 W` idle) | `6,133.80 ms` (`IQR 80.09 ms`, `n = 7`) | `187.73 J` `VDD_CPU_SOC_MSS` (`IQR 3.92 J`); `331.79 J` `VIN_CARRIER` (`IQR 4.58 J`) | **`6.671 J` total** (**`17.37 mJ / PR`**) | `0 / 7` (95% CP `<= 0.3482`) | `7ce368cf50229b70...` (`results/receipt_jetson_agx_thor_ina3221.json`) |
| **Apple M5 Max** (`18-core arm64`, `Darwin 27.2.0`) | **`unmetered`** | None attached (`measured_j = null`, `reported_j = null`) | `n/a` | `7,968.91 ms` (`IQR 88.73 ms`, `n = 5`) | `null` (`unmetered`) | `null` (`unmetered`) | `0 / 5` (95% CP `<= 0.4507`) | `751d3203c88c6dcc...` (`results/receipt_unmetered_host.json`) |
