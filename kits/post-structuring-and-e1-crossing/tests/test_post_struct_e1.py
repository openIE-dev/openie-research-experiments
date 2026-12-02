# SPDX-License-Identifier: Apache-2.0
from __future__ import annotations

import sys
import unittest
from pathlib import Path

_KIT_ROOT = Path(__file__).resolve().parents[1]
if str(_KIT_ROOT) not in sys.path:
    sys.path.insert(0, str(_KIT_ROOT))

from post_struct_e1.shunt_receipt import mcnemar_exact_two_sided_p  # noqa: E402
from post_struct_e1.suite_runner import run_kit20_suite  # noqa: E402


class TestPostStructuringAndE1Crossing(unittest.TestCase):
    def test_mcnemar_exact(self) -> None:
        self.assertAlmostEqual(mcnemar_exact_two_sided_p(6, 0), 0.03125, places=6)
        self.assertEqual(mcnemar_exact_two_sided_p(0, 0), 1.0)

    def test_quick_suite_invariants(self) -> None:
        sealed = run_kit20_suite(quick=True)
        bp = sealed["body"]["payload"]
        ta = bp["track_a_paired_structuring"]
        self.assertEqual(ta["n_prs_evaluated"], 70)
        self.assertEqual(ta["n_repos"], 8)
        self.assertTrue(ta["upfront_structuring_ledger_c_struct"]["logged_separately_from_runtime_g0_g1"])
        k0 = ta["arm0_cold_unstructured_c_struct_0"]["resolved_k"]
        k1 = ta["arm1_post_structuring_c_struct_pos"]["resolved_k"]
        self.assertGreater(k1, k0)
        self.assertEqual(ta["paired_comparison"]["discordant_c_pass0_fail1"], 0)


if __name__ == "__main__":
    unittest.main()
