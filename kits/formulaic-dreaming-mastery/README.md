# Kit #21 — Six-Tier Formulaic Mastery & Physical-AI Dreaming (`Protocol FDM-6TIER-v1`)

**License:** Apache-2.0  
**Provenance Tier:** `Signed Provenance · Self-Checked` (`BLAKE3` + `RFC-8032 Ed25519`, never self-labeled `Verified`)  
**Energy Orthogonal Classes:** `measured_j ⊥ reported_j ⊥ est_j ⊥ unmetered` (never summed or cross-ratioed across classes)

## Purpose

Empirically tests and measures the six-tier ontological and thermodynamic mastery progression across Physical-AI **code** and **multi-physics simulation** dreaming (`cleanroom.openie.dev`, `flowrs.openie.dev`, `cad.openie.dev`, `mathground.ai`, and `pattern-lang.ai`):

$$\text{LLM} \;<\; \text{World Model} \;<\; \text{True Compressed Formulaic Representation} \;<\; \text{Compute} \;<\; \text{Searchable World} \;<\; \text{LUT}$$

### Why *"A World Model Is Still Not a Formula"*

- **Tier 1 (`LLM`)**: Predicts trajectories and control actions as surface text tokens (`Qwen3-8B-Q4_K_M`, `5.03 GB` weights). High joules per rollout, high Hamiltonian mechanical energy drift over `200` unactuated steps, and obstacle collisions.
- **Tier 2 (`World Model`)**: Action-conditioned dense FP32 neural transition predictor (`10 -> 256 -> 256 -> 4`, `278,544 B` weights, compiled ISO C99 `-O3`) trained on `2,400` exact transitions. Achieves low single-step MSE yet **drifts off the Hamiltonian manifold** over `200` steps and commits **false safety admissions** (imagined trajectories clear the obstacle while true physical replay collides).
- **Tier 3 (`True Compressed Formulaic Representation`)**: Compresses the `278,544 B` neural world model into a `374 B` canonical symbolic Euler–Lagrange + `CBF` safety formula (`744.8x` smaller than Tier 2, `1.34 × 10^7x` smaller than Tier 1), eliminating symplectic drift (`< 0.2%` vs `> 30%`) and yielding **`0` false safety admissions**.
- **Tier 4 (`Compute`)**: Lowers the `374 B` formula onto a zero-float `Q32.32` (`int64_t` / `__int128`, ISO C99 `-O3`) fixed-point minimal fabric with bit-exact cross-ISA trace parity (`Apple M5 Max` == `NVIDIA Jetson AGX Thor`).
- **Tier 5 (`Searchable World`)**: Couples Tier 4's minimal compute fabric with Tier 3's exact `CBF` barrier early-abort and `Simon-Kadane` action-cost bound to **dream simultaneously in code and simulation** across `64` symbolic controller AST laws × `2` robust payload envelopes per scenario — pruning unsafe/dominated branches early to exceed unpruned `Compute` in counterfactual worlds per joule while solving **`32 / 32` (`100.0%`)** obstacle-straddling scenarios with **`0` collisions**.
- **Tier 6 (`LUT`)**: Downward-crystallizes the verified `Searchable World` policy manifold into a `65,536`-cell (`256 KB`) `O(1)` content-addressed Lookup Table (`~1.5–3 ns` per lookup), preserving **`32 / 32` (`100.0%`)** safe completions with **`0` collisions** at the nanojoule floor.

## Quick Replication (`< 10 s`, Zero Third-Party Python Dependencies)

```bash
./run_kit.sh --quick
```

## Full Suite / Hardware-Metered Run (NVIDIA Jetson AGX Thor `TI INA238` + `TI INA3221`)

```bash
python3 -m dreaming_mastery.suite_runner \
  --live-llm-url http://127.0.0.1:18091 \
  --record-ledger data/recorded_thor_t1_ledger.json \
  --output receipts/kit21_jetson_thor_measured.json
```
