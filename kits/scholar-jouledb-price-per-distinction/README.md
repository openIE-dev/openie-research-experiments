# Kit 10: `scholar-jouledb-price-per-distinction` — Morphic Claim Basins, 5-Axis VSA Separability & `scholar-jouledb-ppd/1` `COSE_Sign1` Receipts

- **License:** `Apache-2.0` (zero proprietary lock-in; Rust + `python3 >= 3.10` stdlib verifier)
- **Provenance Tier:** `Signed Provenance · Self-Checked` (`BLAKE3` + `Ed25519` RFC 9052 `COSE_Sign1` offline-checkable receipts)
- **Cross-Repository Wire Reference:** `openIE-dev/jouledb` `v0.28.0` @ commit `1790ec04` (`1790ec047b52793abe0d6e18a4b605cfee0476cd`)
- **Scope:** Quantifying **price-per-distinction** (`µJ / distinction`) across content-native timestamped spoken and written claims from `https://scholar.askdavidc.ai` and `https://research.openie.dev`, backed by `10,240`-bit (`160 × u64`) 5-axis Kanerva VSA holograms, a `37`-attractor router, an append-only Merkle Joule Ledger, and strict non-arbiter contradiction preservation (`non_arbiter = true`).

---

## 1. One-Command Reproduction

From the repository root (`rustc >= 1.85`, `cargo`, and `python3 >= 3.10` stdlib; optional system `libcrypto` auto-detected for secondary Ed25519 cross-checks):

```bash
nice -n 10 bash kits/scholar-jouledb-price-per-distinction/run_all.sh
```

Live network probe mode (queries `https://scholar.askdavidc.ai/api/ask` directly in addition to checking the `BLAKE3`-pinned snapshot):

```bash
nice -n 10 bash kits/scholar-jouledb-price-per-distinction/run_all.sh --live
```

Fast smoke mode (`--quick`):

```bash
nice -n 10 bash kits/scholar-jouledb-price-per-distinction/run_all.sh --quick
```

---

## 2. Epistemic & Energy Accounting Discipline

1. **Orthogonal Energy Channels (`measured_j ⊥ reported_j ⊥ est_j ⊥ unmetered`):**
   - On Linux x86_64 hosts exposing `/sys/class/powercap/intel-rapl:0/energy_uj` (`AMD Ryzen AI Max+ 395`, `package-0`), package counter deltas are recorded strictly as `reported_j` / `reported_pj` (`board_metered = false`, `measured_j = null`), alongside analytical op-count `est_j` / `est_pj`.
   - When hardware counters are unreadable by an unprivileged user, the runner records `unmetered = true` (`measured_j = null`, `reported_j = null`) and reports wall-clock latency plus analytical `est_j` without promoting any channel to `measured_j`.
2. **Strict Non-Arbiter Stance (`non_arbiter = true`):**
   - Opposing stances sharing a proposition or timestamp coordinate are routed into stance-orthogonal local sub-basins and surfaced side-by-side (`0` suppressed opposing claims). Both the Rust encoder/decoder and `verify_receipts.py` reject any `COSE_Sign1` envelope carrying `non_arbiter = false`.
3. **Retraction Screening (`truth.lock`):**
   - Retraction-flagged works from `scholar.askdavidc.ai/api/works` (`openalex_cc0_retraction_watch_screened`) remain addressable with explicit `retracted_count` accounting rather than silent erasure.

---

## 3. Cross-Repository Golden `COSE_Sign1` Conformance Vector (`v1`)

Pinned byte-identically against `openIE-dev/jouledb` (`v0.28.0` @ `1790ec04`) and independently checked in `verify_receipts.py` via pure-Python RFC 8032 Ed25519 and OpenSSL `libcrypto`:

| Parameter | Value |
|---|---|
| Schema Tag (`jc_receipt`) | `scholar-jouledb-ppd/1` (RFC 9052 `COSE_Sign1` Tag `18`, `alg = -8` EdDSA) |
| Key Seed & `kid` | `[0x07; 32]`, `kid = "scholar-jouledb-conformance-v1"` |
| Ed25519 Verifying Key | `ea4a6c63e29c520abef5507b132ec5f9954776aebebe7b92421eea691446d22c` |
| `claim_root` (`BLAKE3` Merkle) | `94765ab1447b127b9460d68879b4307e07b9c84cbbe4adbcf5ef57fe073c693d` |
| `ledger_root` (`BLAKE3`) | `bd14fca2bb230e891433f89b430d4cd830e065cb2b0bb06f58a2340cac05c04e` |
| `signed_core_cbor` (`BLAKE3`) | `abc09b0affc4631db414e3aa15d98af26ff6cbbede097dd86730c9f6a3ea71c7` |
| `COSE_Sign1` Wire Size & `BLAKE3` | `579 B` · `b362d29ac9b0a57f88f3b6e8dd49304e8d46feb6e0dc662a898ea12a2851f5c3` |

Canonical RFC 8949 §4.2.1 `signed_core` map key sequence (length-first bytewise deterministic CBOR):
`"query"`, `"est_pj"`, `"sensor"`, `"tx_time"`, `"basin_id"`, `"unmetered"`, `"claim_root"`, `"jc_receipt"`, `"ledger_root"`, `"measured_pj"` (omitted when `None`), `"non_arbiter"`, `"reported_pj"`, `"codebook_bytes"`, `"hologram_bytes"`, `"retracted_count"`, `"candidates_probed"`, `"states_distinguished"`, `"contradictions_surfaced"`.

---

## 4. Empirical Summary (`AMD Ryzen AI Max+ 395`, Linux `powercap` RAPL `package-0`)

Full artifacts and hex-encoded `COSE_Sign1` receipts live in [`results/ppd_benchmark_results.json`](./results/ppd_benchmark_results.json).

### Experiment E1 — Live Scholar + Podcast Claims (`N = 45`) & Scaled Basin (`N = 2,048`) Price-Per-Distinction

| Execution Path | Corpus `N` | Median Latency (`µs`) | `measured_j` | RAPL `reported_j` (`J`) | Analytical `est_j` (`J`) | Distinguished States | Contradictions Surfaced | `reported_j` (`µJ / distinction`) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| `MorphicClaimBasin` + `37`-Attractor Router (`non_arbiter = true`, `5` `truth.lock` flags) | `45` | `12.225` | `null` | `0.001573` | `1.228e-8` | `21` | `4` (`0` suppressed) | `74.90` |
| Materialized Inverted-BM25 + `384-d` FP32 Scan (L1-resident small-`N` baseline) | `45` | `8.394` | `null` | `0.001099` | `8.208e-8` | `20` | `0` (untracked) | `54.97` |
| Gatekeeper Refusal-to-Retrieve / Full-Silo Re-Fetch Counterfactual (`10 mJ`) | `45` | — | `null` | — | `0.010000` | `21` | — | `476.19` (`6.36x` above morphic `reported_j`) |
| `MorphicClaimBasin` Local `2`-Sub-Basin Probe (E2 Scaled Corpus) | `2,048` | `26.423` | `null` | `0.003700` | — | — | — | **`13.30x` faster / `12.89x` lower `reported_j` vs BM25+FP32** |
| Materialized Inverted-BM25 + `384-d` FP32 Full Scan (E2 Scaled Corpus) | `2,048` | `351.511` | `null` | `0.047705` | — | — | — | baseline (`1.00x`) |

### Experiment E2 — 5-Axis VSA Separability (`N = 2,048`, `32` Sub-Basins = `40,960 B` Hologram)

| Bound VSA Axis / Probe | Mean True Similarity | Mean Random Similarity | Random $\sigma$ | Separation $z$-Score ($\sigma$) |
|---|---:|---:|---:|---:|
| `Semantic` (shift `0`) | `0.687559` | `0.500220` | `0.005074` | **`+36.92σ`** |
| `Time` (shift `2053`) | `0.687418` | `0.500037` | `0.004994` | **`+37.52σ`** |
| `Frequency` (shift `4111`) | `0.687522` | `0.500010` | `0.004979` | **`+37.66σ`** |
| `Spatial` (shift `6163`) | `0.687465` | `0.500129` | `0.004883` | **`+38.37σ`** |
| `Stance` (shift `8219`) | `0.687414` | `0.499956` | `0.004780` | **`+39.21σ`** |
| **Joint Multi-Axis Probe** | **`0.812381`** | **`0.499655`** | **`0.005111`** | **`+61.18σ`** |

- **Opposing-Stance Contradiction Survival (`128` pairs at identical `(Semantic, Time)` coordinates):** **`128 / 128` (`100.0%`)** recovered distinctly without destructive interference via stance-aware local sub-basin splitting.
- **Byte-for-Byte Storage Audit (`N = 2,048` atoms):**
  - `hologram_bytes`: **`40,960 B`** (`32 × 1,280 B` = `20.0 B / atom` for existence check and attractor routing; **`93.15x`** smaller than the `3,815,557 B` traditional multi-index).
  - `codebook_bytes`: **`61,374 B`** (`hologram + codebook` = **`102,334 B`**; **`37.29x`** smaller than the traditional `BM25 + 384-d FP32/HNSW + 4 B-tree` index).
  - `materialized_leaf_bytes`: **`450,692 B`** (`morphic_total_with_leaves_bytes` = **`553,026 B`** — explicitly accounting for full payload decoding).

### Experiment E3 — Zero-DDL Gravity-Well Seam Mapping (`WAI1` Podcasting 2.0 + OpenIE TV + Bilibili Danmaku/PBP)

- **Ingested Zero-DDL Content-Addressed Objects (`107` total):**
  - `19` OpenIE Research Radio Podcasting 2.0 episodes (`6,237 s` = `103.95 min` audio) + `26` spoken WebVTT roundtable cues (`ep18-form-jepa-constellation-270` & `ep19-ltcb-cm7-standards-sel4-h56`).
  - `31` OpenIE Research TV studies (`155` plain-language research films across `15s`, `45s`, `90s`, `180s`, and `9:16` vertical slots).
  - `12` Bilibili `<i/d>` XML crowd danmaku overlays coupled with `120`-bin (`5s` step) PBP high-energy saliency curves (`9` peaks at `pbp >= 0.85`).
- **Single-Receipt Cross-Seam Resolution:** One query (`28.069 µs`, `0.003722 J` RAPL `reported_j` = **`109.46 µJ / distinction`**, `0.000996 µJ / distinction` `est_j`) resolves **`34` states** simultaneously across spoken podcast WebVTT (`6`), Podcasting 2.0 `WAI1` episodes (`2`), OpenIE TV 5-slot studies (`20`), Bilibili danmaku + PBP peaks (`5`), and Scholar Commons (`1`), preserving `2` opposing-stance contradiction groups under a single `COSE_Sign1` `scholar-jouledb-ppd/1` receipt.

---

## 5. Layout

- [`Cargo.toml`](./Cargo.toml) & [`src/main.rs`](./src/main.rs) — Standalone Apache-2.0 Rust implementation of `Hologram10K`, 64-lane SWAR 4-bit vertical majority bundling, `AttractorRouter37`, `MorphicClaimBasin`, `MerkleJouleLedger`, RFC 8949 / RFC 9052 `COSE_Sign1` `PricePerDistinctionReceipt`, and Linux `powercap` RAPL telemetry.
- [`verify_receipts.py`](./verify_receipts.py) — Zero-pip-dependency (`python3 >= 3.10` stdlib + optional `libcrypto`) independent `BLAKE3` + RFC 8032 `Ed25519` + strict canonical CBOR `COSE_Sign1` verifier and sanitization gate.
- [`fixtures/`](./fixtures/) — Deterministic `BLAKE3`-pinned snapshots (`live_scholar_claims_snapshot.json`, `openie_radio_tv_seam.json`, `bilibili_wild_danmaku.xml`, `bilibili_pbp_curve.json`).
- [`results/ppd_benchmark_results.json`](./results/ppd_benchmark_results.json) — Sanitized E1/E2/E3 benchmark metrics, golden `579 B` conformance vector, and minted `COSE_Sign1` receipts.
- [`run_all.sh`](./run_all.sh) — One-command test, benchmark, and independent verification runner (`--live`, `--quick`).
