# Kit #21 (`kits/formulaic-dreaming-mastery/`) — Six-Tier Formulaic Mastery & Physical-AI Code + Simulation Dreaming Results

- **Protocol ID:** `FDM-6TIER-v1`
- **Provenance Tier:** `Signed Provenance · Self-Checked` (`Apache-2.0` — never self-labeled `"Verified"`)
- **Pre-Committed Digests (`dreaming_mastery/plant_and_scenarios.py`):**
  - Canonical Formula (`374 B` symbolic Lagrangian/Euler-Lagrange AST): `BLAKE3 = 0fddca2125764b6df537eedfbc55d95b82ecc82a50178b83031c1e7d06d0777b`
  - Obstacle-Straddling 2-DOF Manipulator Reach Scenarios (`N = 32`) + Conservative Probes (`N = 8`, `200` steps):
    - `SHA-256 = 3febe574671b506547ee241dfed4dbe9b239125e05863a784997853500cd512c`
    - `BLAKE3 = d480e563421b9e8a401bf9f22a291a6a9cf702ef1b3beb5725c44a8ba8b76bd9`
- **Signed Receipts:**
  - `receipts/kit21_jetson_thor_measured.json` (`BLAKE3 = 751f39c1a73c21d16ba6c8c990f7c66f4dc78a7d788d75ebbaa9dedb081876f7`, NVIDIA Jetson AGX Thor 14-core `aarch64`, `GCC 13.3.0`, physical 3-rail DC shunts `measured_j`)
  - `receipts/kit21_apple_m5_max_unmetered.json` (`BLAKE3 = 96896fcd8d44ce32dc0f8e7be29a9fe5dcc726bd31b31e416cdb54bb13500047`, Apple M5 Max 18-core `arm64`, `Clang 21.0.0`, `unmetered`)

---

## 1. Six-Tier Mastery Hierarchy (`LLM < World Model < True Compressed Formulaic Representation < Compute < Searchable World < LUT`)

> *"A 'world model' is still not a formula."*

| Tier & Representation | Size (`Bytes`) | Jetson AGX Thor (`rps`) | Apple M5 Max (`rps`) | Thor `VIN` Gross `measured_j` | Thor `Rollouts / VIN J` (`measured_j`) | 200-Step Energy Drift | Safe Goal Completions (`0` Collisions) |
|---|---:|---:|---:|---:|---:|---:|---:|
| **Tier 1 · `LLM`** (`Qwen3-8B-Q4_K_M` CUDA token rollout) | `5,027,553,280` | `0.72` | `0.74` *(ledger)* | `2,873.05 J` (`24` rollouts) | **`0.008353`** | — (`0.419 m` EE err) | `0 / 16` (`0.0%`) |
| **Tier 2 · `World Model`** (`-O3` C99 FP32 MLP `[6 -> 256 -> 256 -> 4]`) | `278,544` | `204.16` | `307.62` | `1,078.96 J` (`8,192` rollouts) | **`7.5925`** | **`38.806%`** (`0.507 m` err) | `0 / 32` (`0.0%`) |
| **Tier 3 · `True Compressed Formulaic Representation`** (Symbolic AST) | **`374`** | `1,198.27` | `1,577.05` | `11.49 J` (`520` rollouts) | **`45.2476`** | **`0.189%`** (`205x` lower) | `0 / 32` *(1 fixed law, no search)* |
| **Tier 4 · `Compute`** (`-O3` C99 Zero-Float `Q32.32` Fixed-Point Kernel) | **`374`** | `18,145.54` | `20,850.12` | `409.50 J` (`262,144` rollouts) | **`640.1491`** | Exact `Q32.32` (`d8dd7d3813f887d4`) | `0 / 32` *(1 fixed PD law)* |
| **Tier 5 · `Searchable World`** (`-O3` C99 Code + Sim Counterfactual Dreaming) | `4,470` | `36,731.77` | `41,018.20` | `312.24 J` (`409,600` worlds) | **`1,311.7932`** | Exact `Q32.32` + `CBF` early-abort | **`32 / 32` (`100.0%`, `0` collisions)** |
| **Tier 6 · `LUT`** (`-O3` C99 `65,536`-Cell $O(1)$ Content-Addressed Policy Table) | `262,144` | **`12,730,602.94`** | **`9,536,081.55`** | `9.27 J` (`3.20 × 10^8` queries) | **`431,345.5815`** (`28.98 nJ`/query) | Settled from Tier 5 (`0.98 ns`/query) | **`32 / 32` (`100.0%`, `0` collisions)** |

---

## 2. Verified Invariants & Cross-Silicon Bit-Exactness

1. **Strict Monotone 6-Tier Ordering (`PASS` on both hosts):**
   - Throughput (`rollouts_per_sec`): `0.72 < 204.16 < 1,198.27 < 18,145.54 < 36,731.77 < 12,730,602.94` on Jetson AGX Thor (`PASS`) and `0.74 < 307.62 < 1,577.05 < 20,850.12 < 41,018.20 < 9,536,081.55` on Apple M5 Max (`PASS`).
   - Physical DC-Shunt Efficiency (`rollouts_per_vin_measured_j` on TI INA238 `VIN_CARRIER`): `0.008353 < 7.5925 < 45.2476 < 640.1491 < 1,311.7932 < 431,345.5815` (`PASS`).
2. **Why a Neural World Model Is Still Not a Formula:**
   - Despite `1-step MSE = 0.01034`, the `278,544 B` dense FP32 neural World Model accumulates **`38.806%` Hamiltonian energy drift** (`0.5069 m` end-effector error) across `200` unforced conservative ticks, whereas the **`374 B` symbolic formula (`744.77x` smaller than Tier 2, `1.344 × 10^7x` smaller than Tier 1)** holds `200`-step drift to **`0.189%`** (`205.0x` lower drift) with `0` false safety admissions.
3. **Bit-Exact `Q32.32` Cross-Compiler Replay (`GCC 13.3.0` Linux `aarch64` == `Clang 21.0.0` macOS `arm64`):**
   - Across `262,144` 80-step `Q32.32` trajectories, both compilers and operating systems produce the identical 64-bit FNV-1a state-trace digest **`d8dd7d3813f887d4`** (`0` floating-point drift) and identical Tier 5 pruned tick count **`15,947,040`** (`307,200` counterfactual branches aborted early at mean tick `38.93 / 80`).
4. **Exponential Dreaming & Crystallization Multipliers (`TI INA238 VIN_CARRIER measured_j`):**
   - **Tier 5 (`Searchable World`) vs. Tier 2 (`World Model`):** **`172.77x`** more dreamed counterfactual worlds per physical joule (`1,311.79` vs. `7.59` worlds/J) and **`157,044.6x`** more than Tier 1 `LLM`, solving **`32 / 32` (`100.0%`)** obstacle-avoiding reach tasks under `±18%` payload uncertainty with `0` collisions.
   - **Tier 6 (`LUT`) vs. Tier 1 (`LLM`):** **`51,639,600.3x` (`5.16 × 10^7x`)** higher 80-step policy horizons per physical joule (`28.98 nJ` `VIN_CARRIER` / `10.70 nJ` `VDD_CPU_SOC` per `0.982 ns` $O(1)$ lookup), preserving **`32 / 32` (`100.0%`)** collision-free completion.
5. **Falsifier 6 Multi-Rail Drift Audit (`Orthogonal Telemetry`):**
   - On Jetson AGX Thor (`TI INA238` + `TI INA3221`), `VDD_GPU` quiescent pre/post drift is **`0.17% <= 5.0%` (`PASS`: `2.375 W` -> `2.371 W`)**, while `VDD_CPU_SOC` (`25.80 W` -> `8.93 W`) and `VIN_CARRIER` (`45.08 W` -> `24.58 W`) reflect CPU governor ramp-down following the initial `5.03 GB` `llama-server` mmap load; therefore all energy figures above report unsubtracted gross physical `measured_j` per rail (`A2` idle subtraction withheld on non-passing rails per SATB Falsifier 6).
