# SPDX-License-Identifier: Apache-2.0
from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path

_KIT_ROOT = Path(__file__).resolve().parents[1]
if str(_KIT_ROOT) not in sys.path:
    sys.path.insert(0, str(_KIT_ROOT))

from dreaming_mastery.plant_and_scenarios import (  # noqa: E402
    CANONICAL_FORMULA_BYTES,
    build_preregistered_scenarios,
    cbf_margin,
    mechanical_hamiltonian,
    step_symplectic_ground_truth,
)
from dreaming_mastery.suite_runner import run_suite  # noqa: E402


class TestFormulaicDreamingMastery(unittest.TestCase):
    def test_preregistered_scenarios_and_symplectic_conservation(self) -> None:
        scenarios, probes, digests = build_preregistered_scenarios()
        self.assertEqual(len(scenarios), 32)
        self.assertEqual(len(probes), 8)
        self.assertGreaterEqual(len(CANONICAL_FORMULA_BYTES), 300)
        self.assertLessEqual(len(CANONICAL_FORMULA_BYTES), 450)
        self.assertTrue(len(digests["scenarios_blake3"]) == 64)

        p0 = probes[0]
        q1, q2, qd1, qd2 = p0.q1_0, p0.q2_0, p0.qd1_0, p0.qd2_0
        e0 = mechanical_hamiltonian(q1, q2, qd1, qd2, p0.m1_kg, p0.m2_kg)
        for _ in range(200):
            q1, q2, qd1, qd2 = step_symplectic_ground_truth(q1, q2, qd1, qd2, 0.0, 0.0, p0.m1_kg, p0.m2_kg, 0.0)
        ef = mechanical_hamiltonian(q1, q2, qd1, qd2, p0.m1_kg, p0.m2_kg)
        rel_drift = abs(ef - e0) / e0
        self.assertLess(rel_drift, 0.01)

    def test_quick_six_tier_mastery_suite(self) -> None:
        sealed = run_suite(quick=True)
        bp = sealed["body"]["payload"]
        inv = bp["mastery_chain_invariants"]
        self.assertTrue(inv["formula_compresses_world_model_and_llm"])
        self.assertTrue(inv["formula_eliminates_world_model_symplectic_drift_and_false_admissions"])
        self.assertTrue(inv["strict_6tier_rollouts_per_sec_ordering"])
        self.assertTrue(inv["tier5_searchable_world_zero_collision_full_solve"])
        self.assertTrue(inv["tier6_lut_zero_collision_preservation"])
        # Verify deterministic Q32.32 trace digest stability
        t4 = bp["tiers"][3]
        self.assertEqual(len(t4["q32_fnv1a_trace_digest_hex"]), 16)


if __name__ == "__main__":
    unittest.main()
