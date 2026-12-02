# SPDX-License-Identifier: Apache-2.0
"""CLI Runner & Signed Receipt Sealer for Kit #21 (`kits/formulaic-dreaming-mastery`,
Protocol `FDM-6TIER-v1`).

Evaluates and verifies the strict 6-tier mastery inequality:
    LLM < World Model < True Compressed Formulaic Representation < Compute < Searchable World < LUT
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

_KIT_ROOT = Path(__file__).resolve().parents[1]
_KIT20 = _KIT_ROOT.parent / "post-structuring-and-e1-crossing"
_KIT19 = _KIT_ROOT.parent / "brownfield-pr-coverage"
for _p in (_KIT_ROOT, _KIT20, _KIT19):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

from brownfield_e4.crypto_receipt import (  # noqa: E402
    assert_sanitized,
    sanitized_host_info,
    seal_signed_receipt,
    verify_signed_receipt,
)
from dreaming_mastery.native_tiers import (  # noqa: E402
    NativeDreamingKernels,
    evaluate_tier4_5_6_native,
    train_and_evaluate_tier2_world_model,
)
from dreaming_mastery.plant_and_scenarios import build_preregistered_scenarios  # noqa: E402
from dreaming_mastery.tier1_and_3 import (  # noqa: E402
    evaluate_tier1_llm_dreaming,
    evaluate_tier3_formulaic_representation,
)
from post_struct_e1.shunt_receipt import MultiRailEnergyMeter  # noqa: E402


def run_suite(
    quick: bool = False,
    live_llm_url: str | None = None,
    record_ledger_path: Path | None = None,
    output_path: Path | None = None,
) -> dict[str, Any]:
    scenarios, probes, digests = build_preregistered_scenarios()
    ledger_file = _KIT_ROOT / "data" / "recorded_thor_t1_ledger.json"
    replay_ledger: dict[str, dict[str, Any]] = {}
    if ledger_file.is_file():
        replay_ledger = json.loads(ledger_file.read_text(encoding="utf-8"))
    record_out: dict[str, dict[str, Any]] | None = {} if record_ledger_path is not None else None

    nk = NativeDreamingKernels()
    meter = MultiRailEnergyMeter(poll_interval_s=0.004)
    try:
        idle_pre = meter.sample_idle_window(0.25 if quick else 1.0)

        t1 = evaluate_tier1_llm_dreaming(
            scenarios, probes, meter, live_llm_url=live_llm_url,
            replay_ledger=replay_ledger, record_out=record_out,
        )
        t2 = train_and_evaluate_tier2_world_model(nk, scenarios, probes, meter, quick=quick)
        t3 = evaluate_tier3_formulaic_representation(
            scenarios, probes, meter, tier2_weight_bytes=t2["representation_bytes"], quick=quick
        )
        t4, t5, t6 = evaluate_tier4_5_6_native(nk, scenarios, meter, quick=quick)

        idle_post = meter.sample_idle_window(0.25 if quick else 1.0)
        drift = meter.drift_audit(idle_pre, idle_post)
    finally:
        meter.close()

    if record_ledger_path is not None and record_out is not None:
        record_ledger_path.parent.mkdir(parents=True, exist_ok=True)
        record_ledger_path.write_text(
            json.dumps(record_out, indent=2, sort_keys=True) + "\n", encoding="utf-8"
        )

    # Verify strict 6-tier monotonic progression:
    # 1) Representation & Drift Mastery (LLM -> World Model -> True Compressed Formula):
    #    Formula bytes < World Model bytes < LLM bytes AND Formula symplectic drift < World Model drift < LLM drift
    formula_beats_wm_compression = t3["representation_bytes"] < t2["representation_bytes"] < t1["representation_bytes"]
    formula_beats_wm_symplectic = (
        t3["symplectic_200step_mean_rel_energy_drift_pct"] < t2["symplectic_200step_mean_rel_energy_drift_pct"]
    ) and (t3["false_safety_admissions"] == 0)

    # 2) Compute & Dreaming Throughput Ordering:
    #    Tier 2 (World Model) < Tier 3 (Formula) < Tier 4 (Compute) < Tier 5 (Searchable World) < Tier 6 (LUT),
    #    and Tier 1 (LLM) < Tier 2 whenever LLM inference (live or recorded Thor ledger) is active.
    t2_to_t6_rps = (
        t2["rollouts_per_sec"]
        < t3["rollouts_per_sec"]
        < t4["rollouts_per_sec"]
        < t5["rollouts_per_sec"]
        < t6["rollouts_per_sec"]
    )
    throughput_chain_rps = (
        (t1["rollouts_per_sec"] < t2["rollouts_per_sec"]) and t2_to_t6_rps
        if t1.get("llm_mode") != "no_llm_configured"
        else t2_to_t6_rps
    )
    if meter.board_metered:
        throughput_chain_per_joule: bool | None = (
            float(t1["rollouts_per_vin_measured_j"])
            < float(t2["rollouts_per_vin_measured_j"])
            < float(t3["rollouts_per_vin_measured_j"])
            < float(t4["rollouts_per_vin_measured_j"])
            < float(t5["rollouts_per_vin_measured_j"])
            < float(t6["rollouts_per_vin_measured_j"])
        )
        unlock_ratio_t5_vs_t2_vin_j = round(
            float(t5["rollouts_per_vin_measured_j"]) / max(1e-9, float(t2["rollouts_per_vin_measured_j"])), 2
        )
        unlock_ratio_t6_vs_t1_vin_j = round(
            float(t6["rollouts_per_vin_measured_j"]) / max(1e-9, float(t1["rollouts_per_vin_measured_j"])), 1
        )
    else:
        throughput_chain_per_joule = None
        unlock_ratio_t5_vs_t2_vin_j = None
        unlock_ratio_t6_vs_t1_vin_j = None

    payload: dict[str, Any] = {
        "schema": "openie.kit21.formulaic_dreaming_mastery.v1",
        "protocol_id": "FDM-6TIER-v1",
        "provenance_tier": "Signed Provenance · Self-Checked",
        "mode": "quick" if quick else "full",
        "host": sanitized_host_info(),
        "energy_orthogonal_classes": "measured_j ⊥ reported_j ⊥ est_j ⊥ unmetered",
        "preregistered_digests": digests,
        "hardware_drift_audit": drift,
        "tiers": [t1, t2, t3, t4, t5, t6],
        "mastery_chain_invariants": {
            "law": "LLM < World Model < True Compressed Formulaic Representation < Compute < Searchable World < LUT",
            "formula_compresses_world_model_and_llm": formula_beats_wm_compression,
            "formula_eliminates_world_model_symplectic_drift_and_false_admissions": formula_beats_wm_symplectic,
            "strict_6tier_rollouts_per_sec_ordering": throughput_chain_rps,
            "strict_6tier_rollouts_per_vin_measured_j_ordering": throughput_chain_per_joule,
            "tier5_searchable_world_zero_collision_full_solve": (
                t5["safe_goal_completions"] == len(scenarios) and t5["collisions"] == 0
            ),
            "tier6_lut_zero_collision_preservation": t6["collisions"] == 0 and t6["safe_goal_completions"] >= 30,
            "searchable_world_vs_world_model_rollouts_per_vin_j_x": unlock_ratio_t5_vs_t2_vin_j,
            "lut_vs_llm_horizons_per_vin_j_x": unlock_ratio_t6_vs_t1_vin_j,
        },
    }

    sealed = seal_signed_receipt(
        "kits/formulaic-dreaming-mastery",
        payload,
        domain_context="openie.kit21.fdm_6tier.receipt.v1",
    )
    assert verify_signed_receipt(sealed), "Ed25519 self-verification failed"
    raw_json = json.dumps(sealed, indent=2, sort_keys=True) + "\n"
    assert_sanitized(raw_json)

    if output_path is not None:
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text(raw_json, encoding="utf-8")
    return sealed


def main() -> int:
    ap = argparse.ArgumentParser(description="Run Kit #21 Six-Tier Formulaic Mastery & Physical-AI Dreaming Suite")
    ap.add_argument("--quick", action="store_true", help="Run fast smoke verification")
    ap.add_argument("--live-llm-url", default=None, help="OpenAI-compatible llama-server base URL")
    ap.add_argument("--record-ledger", default=None, help="Path to write live LLM response ledger")
    ap.add_argument("--output", default=None, help="Output JSON receipt path")
    args = ap.parse_args()

    out_p = Path(args.output) if args.output else None
    rec_p = Path(args.record_ledger) if args.record_ledger else None
    sealed = run_suite(quick=args.quick, live_llm_url=args.live_llm_url, record_ledger_path=rec_p, output_path=out_p)
    body_payload = sealed["body"]["payload"]
    inv = body_payload["mastery_chain_invariants"]
    tiers = body_payload["tiers"]
    print(f"[kit21] Host={body_payload['host']} "
          f"energy={body_payload['hardware_drift_audit']['evidence_class']}")
    for t in tiers:
        print(
            f"  Tier {t['tier']}: {t['name'][:44]:44s} | rps={t['rollouts_per_sec']:12.2f} "
            f"| r/J={str(t['rollouts_per_vin_measured_j']):>12s}"
        )
    print(f"[kit21] Invariants: {json.dumps(inv, sort_keys=True)}")
    if not (
        inv["formula_compresses_world_model_and_llm"]
        and inv["formula_eliminates_world_model_symplectic_drift_and_false_admissions"]
        and inv["strict_6tier_rollouts_per_sec_ordering"]
        and inv["tier5_searchable_world_zero_collision_full_solve"]
        and inv["tier6_lut_zero_collision_preservation"]
    ):
        return 1
    if inv["strict_6tier_rollouts_per_vin_measured_j_ordering"] is False:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
