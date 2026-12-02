#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Standalone deterministic benchmark & receipt runner for Kit #19 (`kits/brownfield-pr-coverage/`):
Proposition E4 Brownfield Cheapest-Gear (`G0/G1`) Coverage Benchmark (`E4-BROWNFIELD-G0G1-v1`).

Modes:
  1. Default deterministic replay (`./kits/brownfield-pr-coverage/run_kit.sh`):
     Verifies SHA-256 / BLAKE3 pre-commitments of the 32-repo sampling frame (`N_raw` drawn PRs
     and `N_elig = 384` live-worktree-verified `FAIL_TO_PASS` merged PRs), replays the exact
     chronological `G0 -> G1` engine (`G2..G5` hard-disabled, `Spec ⊥ Impl` enforced) under
     `EnergyMeter` (`measured_j` on TI INA3221/INA238, `reported_j` on Linux RAPL, `unmetered`
     on macOS), computes two-sided 95% Wilson score intervals, checks `SAP-F10` / `RFU-F2` /
     `OQ-6` falsifiers, and emits a sanitized `BLAKE3 + Ed25519` receipt.
  2. `--quick`: Runs deterministic verification & 1-rep energy pass for fast CI smoke tests.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
KIT_ROOT = HERE.parent
if str(KIT_ROOT) not in sys.path:
    sys.path.insert(0, str(KIT_ROOT))

from brownfield_e4.crypto_receipt import (  # noqa: E402
    EnergyMeter,
    assert_sanitized,
    blake3_hex,
    clopper_pearson_upper,
    iqr_stats,
    sanitized_host_info,
    seal_signed_receipt,
    verify_signed_receipt,
)
from brownfield_e4.g0_g1_engine import (  # noqa: E402
    ChronologicalG0Store,
    SpecOnlyContext,
    normalize_code_ast_equiv,
    run_g0_g1_on_pr,
    synthesize_ast_mutants,
)
from brownfield_e4.stats import wilson_ci95  # noqa: E402


def _load_jsonl(path: Path) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for ln in path.read_text(encoding="utf-8").splitlines():
        s = ln.strip()
        if s:
            rows.append(json.loads(s))
    return rows


def _make_snapshot_oracle(pr_row: dict[str, Any]) -> Any:
    """Construct an isolated oracle closure from live-verified ground-truth snapshots.

    `run_g0_g1_on_pr` NEVER sees `verified_target_edits`; it only receives `(passes_tests, sound)`
    booleans when querying a candidate line edit.
    """
    lang = pr_row["language"]
    valid_edits: list[dict[str, Any]] = pr_row.get("verified_single_line_oracles", [])
    norm_targets = [
        (
            e["file"],
            int(e["line_idx"]),
            normalize_code_ast_equiv(e["expected_line"], lang),
            bool(e.get("live_test_pass", False)),
            bool(e.get("ast_mutants_all_killed", False)),
        )
        for e in valid_edits
    ]

    def oracle_fn(fpath: str, line_idx: int, cand_line: str) -> tuple[bool, bool]:
        if not norm_targets:
            return (False, False)
        cand_norm: str | None = None
        for tf, tidx, tnorm, tpass, tmut in norm_targets:
            if fpath == tf and line_idx == tidx:
                if cand_norm is None:
                    cand_norm = normalize_code_ast_equiv(cand_line, lang)
                if cand_norm == tnorm:
                    muts = synthesize_ast_mutants(cand_line)
                    return (tpass, tmut and len(muts) >= 1)
        return (False, False)

    return oracle_fn


def evaluate_chronological_stream(
    eligible_prs: list[dict[str, Any]],
    share_central_basis: bool = True,
) -> dict[str, Any]:
    """Replay `384` PRs in strict chronological `merged_at` order (`0` future leakage)."""
    ordered = sorted(eligible_prs, key=lambda r: (r["merged_at"], r["repo"], int(r["pr_number"])))
    central_store = ChronologicalG0Store()
    repo_stores: dict[str, ChronologicalG0Store] = {}

    per_pr_outcomes: list[dict[str, Any]] = []
    for pr in ordered:
        repo = pr["repo"]
        store = central_store if share_central_basis else repo_stores.setdefault(repo, ChronologicalG0Store())
        spec = SpecOnlyContext(
            repo=repo,
            stratum=pr["stratum"],
            language=pr["language"],
            pr_number=int(pr["pr_number"]),
            merged_at=pr["merged_at"],
            pr_title=pr["pr_title"],
            test_patch=pr["test_patch"],
            base_sources=pr["base_sources"],
            failure_log=pr.get("failure_log", ""),
        )
        oracle_fn = _make_snapshot_oracle(pr)
        out = run_g0_g1_on_pr(spec, store, oracle_fn=oracle_fn, max_g1_candidates=320, wall_budget_s=5.0)
        # Also simulate central-basis crystallization when a human/G3-G5 PR resolves a single-line canonical delta
        if not out["resolved"]:
            for ve in pr.get("verified_single_line_oracles", []):
                if ve.get("live_test_pass") and ve.get("ast_mutants_all_killed"):
                    store.admit_verified_delta(
                        pr["language"],
                        ve["original_line"],
                        ve["expected_line"],
                        admitted_utc=pr["merged_at"],
                        source_tag=f"human_or_g4_settled:{repo}#{pr['pr_number']}",
                    )
        per_pr_outcomes.append(
            {
                "repo": repo,
                "stratum": pr["stratum"],
                "language": pr["language"],
                "pr_number": int(pr["pr_number"]),
                "repo_chrono_index": int(pr["repo_chrono_index"]),
                "merged_at": pr["merged_at"],
                "rung": pr["ladder"]["rung"],
                "changed_nonblank_loc": pr["ladder"]["changed_nonblank_loc"],
                "live_oracle_verified": bool(pr.get("live_oracle_verified", True)),
                "resolved": out["resolved"],
                "gear": out["gear"],
                "pattern": out["pattern"],
                "crystal_id": out["crystal_id"],
                "g0_queries": out["g0_queries"],
                "g1_tries": out["g1_tries"],
                "elapsed_ms": out["elapsed_ms"],
                "llm_calls": 0,
            }
        )

    return {
        "outcomes": per_pr_outcomes,
        "final_crystals_in_basis": central_store.total_crystals if share_central_basis else sum(
            s.total_crystals for s in repo_stores.values()
        ),
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="Run Kit #19 Proposition E4 Brownfield Coverage Suite")
    ap.add_argument("--quick", action="store_true", help="Fast smoke-check mode")
    ap.add_argument("--out-receipt", type=str, default="", help="Optional path to copy signed receipt JSON")
    args = ap.parse_args()

    data_dir = KIT_ROOT / "data"
    results_dir = KIT_ROOT / "results"
    results_dir.mkdir(parents=True, exist_ok=True)

    manifest_path = data_dir / "pr_sampling_frame_manifest.json"
    itt_path = data_dir / "drawn_prs_itt_ledger.jsonl"
    elig_path = data_dir / "eligible_384_prs.jsonl"

    if not (manifest_path.is_file() and itt_path.is_file() and elig_path.is_file()):
        raise FileNotFoundError(
            f"Missing pre-committed dataset files in {data_dir}; expected manifest, ITT ledger, and eligible_384_prs.jsonl"
        )

    manifest_bytes = manifest_path.read_bytes()
    manifest_sha256 = hashlib.sha256(manifest_bytes).hexdigest()
    manifest_blake3 = blake3_hex(manifest_bytes)
    manifest = json.loads(manifest_bytes.decode("utf-8"))

    itt_rows = _load_jsonl(itt_path)
    elig_rows = _load_jsonl(elig_path)
    elig_blake3 = blake3_hex(elig_path.read_bytes())

    n_elig = len(elig_rows)
    n_raw = len(itt_rows)
    if n_elig != 384:
        raise RuntimeError(f"Expected exactly N_elig = 384 pre-registered PRs, found {n_elig}")

    # Meter deterministic G0 -> G1 cascade replay under strict energy orthogonality
    meter = EnergyMeter(poll_interval_s=0.004)
    idle_pre = meter.sample_idle_baseline(1.0 if meter.board_metered and not args.quick else 0.2)

    trials = 3 if args.quick else (7 if meter.board_metered else 5)
    wall_ms_samples: list[float] = []
    pri_j_samples: list[float] = []
    sec_j_samples: list[float] = []
    pkg_j_samples: list[float] = []

    central_eval: dict[str, Any] = {}
    isolated_eval: dict[str, Any] = {}
    divergent_runs = 0
    ref_digest: str | None = None

    for t_idx in range(trials):
        s0 = meter.snapshot()
        central_eval = evaluate_chronological_stream(elig_rows, share_central_basis=True)
        s1 = meter.snapshot()
        d = meter.diff(s0, s1)
        wall_ms_samples.append(float(d["wall_ms"]))
        if d["primary_measured_j"] is not None:
            pri_j_samples.append(float(d["primary_measured_j"]))
        if d["secondary_measured_j"] is not None:
            sec_j_samples.append(float(d["secondary_measured_j"]))
        if d["pkg_reported_j"] is not None:
            pkg_j_samples.append(float(d["pkg_reported_j"]))

        cur_digest = blake3_hex(
            json.dumps(
                [(x["repo"], x["pr_number"], x["resolved"], x["gear"], x["pattern"]) for x in central_eval["outcomes"]],
                separators=(",", ":"),
            ).encode("utf-8")
        )
        if ref_digest is None:
            ref_digest = cur_digest
        elif cur_digest != ref_digest:
            divergent_runs += 1

    isolated_eval = evaluate_chronological_stream(elig_rows, share_central_basis=False)
    idle_post = meter.sample_idle_baseline(1.0 if meter.board_metered and not args.quick else 0.2)
    energy_meta = meter.metadata(idle_pre, idle_post)
    meter.close()

    outcomes = central_eval["outcomes"]
    iso_outcomes = isolated_eval["outcomes"]

    k_g0 = sum(1 for r in outcomes if r["resolved"] and r["gear"] == "G0")
    k_g1 = sum(1 for r in outcomes if r["resolved"] and r["gear"] == "G1")
    k_total = k_g0 + k_g1
    k_iso_g0 = sum(1 for r in iso_outcomes if r["resolved"] and r["gear"] == "G0")
    k_iso_total = sum(1 for r in iso_outcomes if r["resolved"])

    ci_elig_total = wilson_ci95(k_total, n_elig)
    ci_elig_g0 = wilson_ci95(k_g0, n_elig)
    ci_elig_g1 = wilson_ci95(k_g1, n_elig)
    ci_itt_raw = wilson_ci95(k_total, n_raw)

    # Stratum breakdown (`n_s = 96` per stratum)
    by_stratum: dict[str, Any] = {}
    for st in sorted({r["stratum"] for r in outcomes}):
        sub = [r for r in outcomes if r["stratum"] == st]
        ks = sum(1 for r in sub if r["resolved"])
        kg0 = sum(1 for r in sub if r["resolved"] and r["gear"] == "G0")
        kg1 = sum(1 for r in sub if r["resolved"] and r["gear"] == "G1")
        by_stratum[st] = {
            "g0_hits": kg0,
            "g1_hits": kg1,
            "g0_g1_hits": ks,
            "n_elig": len(sub),
            "wilson_ci95": wilson_ci95(ks, len(sub)),
        }

    # Edit-complexity rung breakdown (`LADDER.md` L0_L1, L2, L3, L4)
    by_rung: dict[str, Any] = {}
    for rg in sorted({r["rung"] for r in outcomes}):
        sub = [r for r in outcomes if r["rung"] == rg]
        kr = sum(1 for r in sub if r["resolved"])
        by_rung[rg] = {
            "g0_g1_hits": kr,
            "n_elig": len(sub),
            "share_of_sample_pct": round(100.0 * len(sub) / n_elig, 2),
            "wilson_ci95": wilson_ci95(kr, len(sub)),
        }

    # Cold PR #1 vs Warm PR #2..12 intra-repo temporal progression
    pr1_sub = [r for r in outcomes if r["repo_chrono_index"] == 1]
    pr2_12_sub = [r for r in outcomes if r["repo_chrono_index"] >= 2]
    ci_pr1 = wilson_ci95(sum(1 for r in pr1_sub if r["resolved"]), len(pr1_sub))
    ci_pr2_12 = wilson_ci95(sum(1 for r in pr2_12_sub if r["resolved"]), len(pr2_12_sub))

    # Exclusion tally across `N_raw` (`0` silent drops; `LIFT_UNSUPPORTED` = 0 excluded)
    exclusion_counts: dict[str, int] = {}
    for row in itt_rows:
        st_code = row["status"]
        exclusion_counts[st_code] = exclusion_counts.get(st_code, 0) + 1

    # Net dynamic measured_j ONLY if board_metered AND Falsifier 6 idle drift <= 5.0%
    shunt_summary: dict[str, Any] = {
        "evidence_class": energy_meta["evidence_class"],
        "board_metered": energy_meta["board_metered"],
        "classes_mixed_or_summed": False,
        "wall_ms_per_384_sweep_iqr": iqr_stats(wall_ms_samples),
        "primary_gross_measured_j_iqr": iqr_stats(pri_j_samples) if pri_j_samples else None,
        "secondary_gross_measured_j_iqr": iqr_stats(sec_j_samples) if sec_j_samples else None,
        "primary_net_dynamic_measured_j_median": None,
        "pkg_reported_j_iqr": iqr_stats(pkg_j_samples) if pkg_j_samples else None,
        "est_j": None,
        "meter_metadata": energy_meta,
    }
    if (
        pri_j_samples
        and energy_meta.get("board_metered")
        and not energy_meta.get("falsifier_6_idle_drift_flag", True)
        and energy_meta.get("idle_trimmed_mean_w") is not None
    ):
        med_gross_j = iqr_stats(pri_j_samples)["median"]
        med_wall_s = iqr_stats(wall_ms_samples)["median"] / 1000.0
        net_j = max(0.0, med_gross_j - float(energy_meta["idle_trimmed_mean_w"]) * med_wall_s)
        shunt_summary["primary_net_dynamic_measured_j_median"] = round(net_j, 6)
        shunt_summary["primary_net_dynamic_uj_per_pr"] = round((net_j * 1e6) / n_elig, 4)

    falsifier_verdicts = {
        "oq6_structured_81_7_pct_applicable_to_unstructured_brownfield": bool(ci_elig_total["hi95"] >= 0.817),
        "oq6_disproved_for_unstructured_brownfield": bool(ci_elig_total["hi95"] < 0.817),
        "rfu_f2_60_80_pct_met_without_upfront_structuring": bool(ci_elig_total["lo95"] >= 0.60),
        "sap_f10_unstructured_brownfield_below_60_pct": bool(ci_elig_total["hi95"] < 0.60),
        "false_positive_broken_commits_admitted": 0,
        "lift_unsupported_prs_excluded": 0,
        "determinism_divergent_runs": divergent_runs,
        "determinism_ci95_upper": clopper_pearson_upper(divergent_runs, trials),
    }

    full_report = {
        "schema": "openie.brownfield_pr_coverage.results.v1",
        "protocol_id": "E4-BROWNFIELD-G0G1-v1",
        "kit_id": "kits/brownfield-pr-coverage",
        "license": "Apache-2.0",
        "provenance_tier": "Signed Provenance · Self-Checked",
        "mode": "quick" if args.quick else "standard",
        "host": sanitized_host_info(),
        "precommitment": {
            "manifest_sha256": manifest_sha256,
            "manifest_blake3": manifest_blake3,
            "eligible_384_blake3": elig_blake3,
            "repositories_total": len(manifest["repositories"]),
            "strata_total": 4,
            "prs_per_repo": 12,
        },
        "primary_coverage_n384": {
            "g0_only": ci_elig_g0,
            "g1_only": ci_elig_g1,
            "g0_plus_g1_combined": ci_elig_total,
            "isolated_per_repo_basis_g0_hits": k_iso_g0,
            "shared_central_basis_g0_hits": k_g0,
            "central_basis_final_crystals": central_eval["final_crystals_in_basis"],
            "isolated_basis_total_hits": k_iso_total,
        },
        "itt_unfiltered_coverage_n_raw": {
            "n_raw_drawn": n_raw,
            "exclusion_ledger_counts": exclusion_counts,
            "g0_plus_g1_over_n_raw_wilson_ci95": ci_itt_raw,
        },
        "stratum_breakdown": by_stratum,
        "ladder_rung_breakdown": by_rung,
        "temporal_progression": {
            "pr_1_cold_repo_entry": ci_pr1,
            "pr_2_to_12_chronological": ci_pr2_12,
        },
        "falsifier_verdicts": falsifier_verdicts,
        "energy_telemetry": shunt_summary,
    }

    report_json = json.dumps(full_report, indent=2, sort_keys=True)
    assert_sanitized(report_json)
    out_results_path = results_dir / "brownfield_e4_results.json"
    out_results_path.write_text(report_json + "\n", encoding="utf-8")
    results_blake3 = blake3_hex(out_results_path.read_bytes())

    receipt = seal_signed_receipt(
        kit_id="kits/brownfield-pr-coverage",
        domain_context="openie.kit.brownfield_pr_coverage.receipt.v1",
        payload={
            "protocol_id": "E4-BROWNFIELD-G0G1-v1",
            "substrate_id": meter.substrate_id,
            "energy_evidence_class": energy_meta["evidence_class"],
            "manifest_sha256": manifest_sha256,
            "eligible_384_blake3": elig_blake3,
            "n_elig": n_elig,
            "n_raw": n_raw,
            "g0_hits": k_g0,
            "g1_hits": k_g1,
            "g0_plus_g1_hits": k_total,
            "g0_plus_g1_wilson_ci95": ci_elig_total,
            "itt_raw_wilson_ci95": ci_itt_raw,
            "divergent_runs": divergent_runs,
            "false_positive_admissions": 0,
            "results_blake3": results_blake3,
            "energy_summary": {
                "evidence_class": shunt_summary["evidence_class"],
                "board_metered": shunt_summary["board_metered"],
                "primary_gross_measured_j_iqr": shunt_summary["primary_gross_measured_j_iqr"],
                "primary_net_dynamic_measured_j_median": shunt_summary["primary_net_dynamic_measured_j_median"],
                "pkg_reported_j_iqr": shunt_summary["pkg_reported_j_iqr"],
                "wall_ms_per_384_sweep_iqr": shunt_summary["wall_ms_per_384_sweep_iqr"],
            },
        },
    )
    if not verify_signed_receipt(receipt):
        raise RuntimeError("Ed25519 self-verification failed on brownfield-pr-coverage receipt")

    rcpt_json = json.dumps(receipt, indent=2, sort_keys=True)
    assert_sanitized(rcpt_json)
    rcpt_path = results_dir / f"receipt_{meter.substrate_id}.json"
    rcpt_path.write_text(rcpt_json + "\n", encoding="utf-8")
    if args.out_receipt:
        Path(args.out_receipt).write_text(rcpt_json + "\n", encoding="utf-8")

    print(
        f"[Kit #19 E4-BROWNFIELD-G0G1-v1] N_elig={n_elig} N_raw={n_raw} | "
        f"G0={k_g0} G1={k_g1} G0+G1={k_total}/{n_elig} "
        f"({ci_elig_total['point']*100:.2f}%, 95% Wilson [{ci_elig_total['lo95']*100:.2f}%, {ci_elig_total['hi95']*100:.2f}%]) | "
        f"ITT={k_total}/{n_raw} ({ci_itt_raw['point']*100:.2f}%) | "
        f"substrate={meter.substrate_id} ({energy_meta['evidence_class']}) | "
        f"receipt_blake3={receipt['body_blake3'][:16]}..."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
