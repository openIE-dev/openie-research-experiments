# Kit #20 (`kits/post-structuring-and-e1-crossing/`) — Paired Canonical Structuring (`SAP-F10`) & Multi-Gear `Proposition E1 / E3` Crossing Results

- **Protocol ID:** `E1-E3-SAP-F10-v1`
- **Provenance Tier:** `Signed Provenance · Self-Checked` (`Apache-2.0` — never self-labeled `"Verified"`)
- **Pre-Committed Manifest (`data/kit20_preregistered_manifest.json`):**
  - `SHA-256 = 1ea6e600ed532b7c006b5468a101115347fadc5079f5c4e2fa63fa5b2f7c028b`
  - `BLAKE3 = f1118cf1f37198aa0490393de35a58c86c2da295a814def12d8721e7a6aeb167`
- **Signed Receipts:**
  - `receipts/kit20_jetson_thor_measured.json` (`BLAKE3 = ff08b9daafc52f6704cbe754efa54d7155a97ad61be3369885622da96a49ffaf`, NVIDIA Jetson AGX Thor 14-core `aarch64`, physical 3-rail DC shunts `measured_j`)
  - `receipts/kit20_apple_m5_max_unmetered.json` (`Apple M5 Max`, `unmetered`)

---

## 1. Track A — Paired External Brownfield Structuring Experiment (`SAP-F10`, `N = 70` PRs across `8` Public Repositories)

Evaluating the exact same `70` live-oracle-verified `FAIL_TO_PASS` merged pull requests across `8` public repositories (`stretchr/testify`, `expressjs/express`, `tj/commander.js`, `spf13/cobra`, `pallets/werkzeug`, `pallets/click`, `BurntSushi/ripgrep`, `rust-lang/regex`) before (`C_struct = 0`) and after (`C_struct > 0`, logged separately) upfront canonical repository hypergraph indexing (`44,157` hypernodes, `1,299` clone equivalence groups, `321` entry-guard/signature slots; `0` test/patch/git-log access during structuring; `Spec ⊥ Impl` + `100%` AST mutant kill; `G2..G5` hard-disabled):

| Evaluation Arm | Closed (`k / N`) | Point Estimate | Two-Sided 95% Wilson CI | Scoped `<= 15 LOC` (`k / 25`) | Thor Gross `VIN` `measured_j` |
|---|---:|---:|---|---:|---:|
| **`Arm 0` · Cold Unstructured (`C_struct = 0`)** | `1 / 70` | `1.43%` | `[0.25%, 7.66%]` | `1 / 25` (`4.00%`, `[0.71%, 19.54%]`) | `5.793 J` (`1.960 J` `VDD_CPU_SOC`) |
| **`Arm 1` · Post-Structuring (`C_struct > 0`)** | **`8 / 70`** | **`11.43%`** | **`[5.91%, 20.96%]`** | **`8 / 25` (`32.00%`, `[17.21%, 51.59%]`)** | `3.822 J` (`1.348 J` `VDD_CPU_SOC`) |
| **Separate Upfront Structuring Outlay (`C_struct`)** | — | `44,157` hypernodes | `1,299` clone groups | `321` guard/type slots | **`0.266 J`** (`0.090 J` `VDD_CPU_SOC`, `143.5 ms`) |

- **Paired Statistical Lift:** **`8.0x` coverage lift (`+10.00` percentage points)**, `7` discordant gains (`fail_0 -> pass_1`) vs. `0` regressions (`pass_0 -> fail_1`), **exact two-sided McNemar `p = 0.015625`**.
- **Newly Closed Multi-Statement & Multi-File Brownfield PRs (`0` LLM Calls):** `stretchr/testify` `#1337` (`PanicAssertionFunc` signature family), `#1362` (`%#v` clone invariant), `#1485` (`%v` clone invariant), `#1681` (`nil`-error entry guard), `expressjs/express` `#4893` (`7 LOC` header-absence guard), `#6525` (`L4` multi-file `node:buffer` import alignment), alongside `#5555` (`L0_L1`), and `tj/commander.js` `#2630` (`8 LOC` multi-hunk regex clone family).

---

## 2. Track B — Multi-Gear `Proposition E1` Crossing (`N*`) & `Proposition E3` Token-Share Trajectory (`M = 125` `Zipf(0.85)` Arrivals, `5` Rounds)

Running **Arm Gen** (generation-only `Qwen3-8B-Q4_K_M` CUDA behind `Spec ⊥ Impl` + `100%` AST mutant kill) against **Arm Cascade** (`C_struct` + `G0` crystal lookup + `G1` canonical rewrite + `G2/G3` bounded template CEGIS + `G4` `Qwen3-8B-Q4_K_M` fallback with immediate `G0` downward crystallization) on the identical `125`-arrival `Zipf(0.85)` stream (`5` rounds × `25` arrivals):

| Arm (`M = 125` Arrivals) | Verified Closures | Total LLM Tokens | Tokens / Closed Task | Thor Gross `VIN` `measured_j` | Thor Gross `VDD_GPU` `measured_j` | Controlled `\$1/MJ` Shunt Outlay |
|---|---:|---:|---:|---:|---:|---:|
| **Arm Gen (`G4` Only, No Reuse)** | `7 / 125` (`5.6%`) | `266,171` | `38,024.4` | `25,601.91 J` (`3,657.42 J/closed`) | `10,724.06 J` | `\$0.025602` |
| **Arm Cascade (`C_struct + G0..G4` + Crystallize)** | **`30 / 125` (`24.0%`)** | **`221,712`** | **`7,390.4`** | **`19,862.67 J` (`662.09 J/closed`)** | **`8,043.71 J`** | **`\$0.019863`** |

- **`Proposition E1` Crossing Index (`N*`):** Cumulative cost per verified resolved task (in tokens, gross `VIN_CARRIER` `measured_j`, and controlled shunt dollars, including upfront `C_struct = 0.266 J`) crosses permanently below generation-only at **`N* = 4` arrivals** (`5.52x` lower cumulative `VIN` `measured_j` per closed task by arrival `125`: `662.09 J` vs. `3,657.42 J`, while closing **`4.29x` more tasks**: `30` vs. `7`).
- **`Proposition E3` Recurring-Task Collapse:** On recurring `Zipf(0.85)` tasks once solved and crystallized (`13` `G0` hits across Rounds `2–5`), token share on covered arrivals drops from `100%` (`67.90 J` mean `G4` `VIN` `measured_j`) to **`0` tokens (`0.0%` token share)**, while uncovered hard brownfield arrivals (`95 / 125` requiring `G5` frontier / human architectural design) continue invoking `G4` before refusal—explaining why repository-wide token share reflects $1 - f_{\text{covered}}$ (`Proposition E0`).
