# SPDX-License-Identifier: Apache-2.0
"""Unit and architectural-invariant tests for Kit #19 (`kits/brownfield-pr-coverage/`)."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

KIT_ROOT = Path(__file__).resolve().parent.parent
if str(KIT_ROOT) not in sys.path:
    sys.path.insert(0, str(KIT_ROOT))

from brownfield_e4.crypto_receipt import (  # noqa: E402
    assert_sanitized,
    seal_signed_receipt,
    verify_signed_receipt,
)
from brownfield_e4.g0_g1_engine import (  # noqa: E402
    ChronologicalG0Store,
    ChronologicalLeakageError,
    SpecImplBarrierViolation,
    SpecOnlyContext,
    debruijn_canonicalize,
    debruijn_hash,
    run_g0_g1_on_pr,
    synthesize_ast_mutants,
)
from brownfield_e4.stats import SplitMix64, classify_ladder_rung, wilson_ci95  # noqa: E402


class TestBrownfieldPrCoverage(unittest.TestCase):
    def test_wilson_ci95_bounds_and_precision(self) -> None:
        w0 = wilson_ci95(0, 384)
        self.assertEqual(w0["point"], 0.0)
        self.assertEqual(w0["lo95"], 0.0)
        self.assertLessEqual(w0["hi95"], 0.01)

        w_mid = wilson_ci95(192, 384)
        self.assertAlmostEqual(w_mid["point"], 0.5, places=6)
        self.assertLessEqual(w_mid["half_width95"], 0.0498)

        w_struct = wilson_ci95(245, 300)
        self.assertAlmostEqual(w_struct["point"], 0.816667, places=5)
        self.assertGreater(w_struct["lo95"], 0.768)
        self.assertLess(w_struct["hi95"], 0.857)

    def test_splitmix64_determinism(self) -> None:
        a = SplitMix64.from_sha256_hex("0" * 64, "S1_rust")
        b = SplitMix64.from_sha256_hex("0" * 64, "S1_rust")
        c = SplitMix64.from_sha256_hex("0" * 64, "S2_python")
        items = list(range(50))
        self.assertEqual(a.shuffle(items), b.shuffle(items))
        self.assertNotEqual(a.shuffle(items), c.shuffle(items))

    def test_debruijn_alpha_invariance_and_swap_soundness(self) -> None:
        # Identical structure under alpha-renaming collapses to the exact same hash
        h1 = debruijn_hash("fn diff(alpha: i64, beta: i64) -> i64 { alpha - beta }", "rust")
        h2 = debruijn_hash("fn sub_vals(lhs: i64, rhs: i64) -> i64 { lhs - rhs }", "rust")
        self.assertEqual(h1, h2)

        # Variable-binding swap (`rhs - lhs`) MUST NOT collide (`0%` swap false hits)
        h_swap = debruijn_hash("fn sub_vals(lhs: i64, rhs: i64) -> i64 { rhs - lhs }", "rust")
        self.assertNotEqual(h1, h_swap)

        c_py1, _ = debruijn_canonicalize("if count < limit: return False", "python")
        c_py2, _ = debruijn_canonicalize("if idx < max_n: return False", "python")
        self.assertEqual(c_py1, c_py2)

    def test_spec_impl_barrier_blocks_non_test_paths(self) -> None:
        bad_patch = (
            "diff --git a/src/router.py b/src/router.py\n"
            "--- a/src/router.py\n"
            "+++ b/src/router.py\n"
            "@@ -1,2 +1,2 @@\n"
            "-return False\n"
            "+return True\n"
        )
        with self.assertRaises(SpecImplBarrierViolation):
            SpecOnlyContext(
                repo="example/repo",
                stratum="S2_python",
                language="python",
                pr_number=42,
                merged_at="2026-03-01T12:00:00Z",
                pr_title="Fix boundary check",
                test_patch=bad_patch,
                base_sources={"src/router.py": "def check(x, y):\n    if x < y:\n        return False\n"},
            )

    def test_chronological_g0_causality_guard(self) -> None:
        store = ChronologicalG0Store()
        store.admit_verified_delta(
            "python",
            "    if items == None:",
            "    if items is None:",
            admitted_utc="2026-06-15T00:00:00Z",
            source_tag="test_future",
        )
        # Querying from an EARLIER PR must raise ChronologicalLeakageError
        with self.assertRaises(ChronologicalLeakageError):
            store.lookup_line_rewrites("python", "    if buf == None:", "2026-05-01T00:00:00Z")
        # Querying from a LATER PR succeeds and rehydrates local identifier `buf`
        hits = store.lookup_line_rewrites("python", "    if buf == None:", "2026-07-01T00:00:00Z")
        self.assertEqual(len(hits), 1)
        self.assertIn("buf is None", hits[0][0])

    def test_g0_and_g1_end_to_end_and_crystallization(self) -> None:
        store = ChronologicalG0Store()
        test_diff = (
            "diff --git a/tests/test_bounds.py b/tests/test_bounds.py\n"
            "--- a/tests/test_bounds.py\n"
            "+++ b/tests/test_bounds.py\n"
            "@@ -1,2 +1,4 @@\n"
            "+def test_exact_limit():\n"
            "+    assert allow_request(10, 10) is False\n"
        )
        spec = SpecOnlyContext(
            repo="example/limiter",
            stratum="S2_python",
            language="python",
            pr_number=101,
            merged_at="2026-02-10T00:00:00Z",
            pr_title="Reject when current reaches max_quota",
            test_patch=test_diff,
            base_sources={
                "src/limiter.py": "def allow_request(current, max_quota):\n    if current > max_quota:\n        return False\n    return True\n"
            },
            failure_log="src/limiter.py:2: in allow_request",
        )
        res = run_g0_g1_on_pr(
            spec,
            store,
            oracle_fn=lambda fp, idx, cand: (
                fp == "src/limiter.py" and idx == 1 and "current >= max_quota" in cand,
                True,
            ),
        )
        self.assertTrue(res["resolved"])
        self.assertIn(res["gear"], ("G0", "G1"))
        self.assertEqual(res["llm_calls"], 0)
        muts = synthesize_ast_mutants("    if current >= max_quota:")
        self.assertGreaterEqual(len(muts), 1)

    def test_ladder_dissection_and_receipt_signing(self) -> None:
        rung = classify_ladder_rung(
            "@@ -10,3 +10,3 @@\n-    if a < b:\n+    if a <= b:\n",
            code_files_count=1,
        )
        self.assertEqual(rung["rung"], "L0_L1_single_statement")
        rcpt = seal_signed_receipt(
            kit_id="kits/brownfield-pr-coverage",
            domain_context="openie.kit.brownfield_pr_coverage.receipt.v1",
            payload={"n_elig": 384, "k_g0_g1": 0, "energy_evidence_class": "unmetered"},
        )
        self.assertTrue(verify_signed_receipt(rcpt))
        assert_sanitized(str(rcpt))


if __name__ == "__main__":
    unittest.main()
