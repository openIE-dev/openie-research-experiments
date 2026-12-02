# SPDX-License-Identifier: Apache-2.0
"""CLI Runner & Signed Receipt Sealer for Kit #20 (`kits/post-structuring-and-e1-crossing`,
Protocol `E1-E3-SAP-F10-v1`).

Runs:
  - Track A (`SAP-F10` / `RFU-F2`): Paired pre-structuring (`C_struct = 0`) vs. post-structuring
    (`C_struct > 0`) brownfield evaluation across `70` pre-registered merged GitHub PRs in `8`
    external public repositories, logging upfront `C_struct` separately from runtime `G0/G1`.
  - Track B (`Proposition E1` & `E3`): Multi-gear (`G0 -> G1 -> G2 -> G3 -> G4`) residual escalation
    vs. stateless `G4` across `25` live-verified brownfield PRs (`M = 125` `Zipf(0.85)` arrivals
    over `5` rounds), computing the cumulative crossing index `N*` and per-round token cost share.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path
from typing import Any

_KIT_ROOT = Path(__file__).resolve().parents[1]
_KIT19 = _KIT_ROOT.parent / "brownfield-pr-coverage"
for _p in (_KIT_ROOT, _KIT19):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

from brownfield_e4.crypto_receipt import (  # noqa: E402
    assert_sanitized,
    blake3_hex,
    sanitized_host_info,
    seal_signed_receipt,
    verify_signed_receipt,
)
from post_struct_e1.canonical_structurer import (  # noqa: E402
    evaluate_paired_structuring_track_a,
    load_track_a_70_prs,
)
from post_struct_e1.multi_gear_e1_e3 import evaluate_e1_e3_stream  # noqa: E402
from post_struct_e1.shunt_receipt import MultiRailEnergyMeter  # noqa: E402


def _load_track_b_25_prs(manifest: dict[str, Any]) -> list[dict[str, Any]]:
    elig_path = _KIT19 / "data" / "eligible_384_prs.jsonl"
    by_key: dict[tuple[str, int], dict[str, Any]] = {}
    with elig_path.open("r", encoding="utf-8") as fh:
        for ln in fh:
            if not ln.strip():
                continue
            r = json.loads(ln)
            by_key[(r["repo"], int(r["pr_number"]))] = r
    out: list[dict[str, Any]] = []
    for t in manifest["track_b_multi_gear_e1_e3"]["tasks"]:
        key = (t["repo"], int(t["pr_number"]))
        if key not in by_key:
            raise KeyError(f"Missing pre-registered Track B task {key} in eligible_384_prs.jsonl")
        out.append(by_key[key])
    return out


def run_kit20_suite(
    quick: bool = False,
    live_llm_url: str | None = None,
    record_ledger_path: Path | None = None,
    output_path: Path | None = None,
) -> dict[str, Any]:
    manifest_path = _KIT_ROOT / "data" / "kit20_preregistered_manifest.json"
    manifest_bytes = manifest_path.read_bytes()
    manifest = json.loads(manifest_bytes.decode("utf-8"))

    prs_70 = load_track_a_70_prs(_KIT_ROOT / "data" / "track_a_70_prs.jsonl.gz")
    tasks_25 = _load_track_b_25_prs(manifest)
    schedule_125 = manifest["track_b_multi_gear_e1_e3"]["arrival_schedule"]

    ledger_file = _KIT_ROOT / "data" / "recorded_thor_g4_ledger.json"
    replay_ledger: dict[str, dict[str, Any]] = {}
    if ledger_file.is_file():
        replay_ledger = json.loads(ledger_file.read_text(encoding="utf-8"))
    record_out: dict[str, dict[str, Any]] | None = {} if record_ledger_path is not None else None

    meter = MultiRailEnergyMeter(poll_interval_s=0.004)
    try:
        idle_pre = meter.sample_idle_window(0.25 if quick else 1.0)
        track_a = evaluate_paired_structuring_track_a(prs_70, meter)
        track_b = evaluate_e1_e3_stream(
            tasks_25,
            schedule_125,
            meter,
            live_llm_url=live_llm_url,
            replay_ledger=replay_ledger,
            record_out=record_out,
            max_arrivals=35 if quick else None,
        )
        idle_post = meter.sample_idle_window(0.25 if quick else 1.0)
        drift = meter.drift_audit(idle_pre, idle_post)
    finally:
        meter.close()

    if record_ledger_path is not None and record_out is not None:
        record_ledger_path.parent.mkdir(parents=True, exist_ok=True)
        record_ledger_path.write_text(
            json.dumps(record_out, indent=2, sort_keys=True) + "\n", encoding="utf-8"
        )

    payload: dict[str, Any] = {
        "schema": "openie.kit20.post_structuring_and_e1_crossing.v1",
        "protocol_id": "E1-E3-SAP-F10-v1",
        "provenance_tier": "Signed Provenance · Self-Checked",
        "mode": "quick" if quick else "full",
        "host": sanitized_host_info(),
        "energy_orthogonal_classes": "measured_j ⊥ reported_j ⊥ est_j ⊥ unmetered",
        "preregistered_manifest_sha256": hashlib.sha256(manifest_bytes).hexdigest(),
        "preregistered_manifest_blake3": blake3_hex(manifest_bytes),
        "hardware_drift_audit": drift,
        "track_a_paired_structuring": track_a,
        "track_b_multi_gear_e1_e3": track_b,
    }

    sealed = seal_signed_receipt(
        "kits/post-structuring-and-e1-crossing",
        payload,
        domain_context="openie.kit20.e1_e3_sap_f10.receipt.v1",
    )
    assert verify_signed_receipt(sealed), "Ed25519 self-verification failed"
    raw_json = json.dumps(sealed, indent=2, sort_keys=True) + "\n"
    assert_sanitized(raw_json)

    if output_path is not None:
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text(raw_json, encoding="utf-8")
    return sealed


def main() -> int:
    ap = argparse.ArgumentParser(description="Run Kit #20 Paired Structuring + Proposition E1/E3 Suite")
    ap.add_argument("--quick", action="store_true", help="Fast smoke verification (`35` Track B arrivals)")
    ap.add_argument("--live-llm-url", default=None, help="OpenAI-compatible CUDA llama-server URL")
    ap.add_argument("--record-ledger", default=None, help="Path to write live G4 response ledger")
    ap.add_argument("--output", default=None, help="Output JSON receipt path")
    args = ap.parse_args()

    out_p = Path(args.output) if args.output else None
    rec_p = Path(args.record_ledger) if args.record_ledger else None
    sealed = run_kit20_suite(
        quick=args.quick, live_llm_url=args.live_llm_url,
        record_ledger_path=rec_p, output_path=out_p,
    )
    bp = sealed["body"]["payload"]
    ta = bp["track_a_paired_structuring"]
    tb = bp["track_b_multi_gear_e1_e3"]
    print(
        f"[kit20] Track A (N={ta['n_prs_evaluated']}): "
        f"Arm0(C_struct=0)={ta['arm0_cold_unstructured_c_struct_0']['resolved_k']}/{ta['n_prs_evaluated']} -> "
        f"Arm1(C_struct>0)={ta['arm1_post_structuring_c_struct_pos']['resolved_k']}/{ta['n_prs_evaluated']} "
        f"(McNemar p={ta['paired_comparison']['mcnemar_exact_two_sided_p']})"
    )
    print(
        f"[kit20] Track B (M={tb['arrivals_evaluated']}): "
        f"N*_tokens={tb['crossing_index_n_star_tokens']} "
        f"N*_vin_j={tb['crossing_index_n_star_vin_measured_j']} "
        f"totals={tb['cumulative_totals']}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
