#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
# Kit #10: Scholar x JouleDB Price-Per-Distinction (`scholar-jouledb-ppd/1`)
# Usage: bash kits/scholar-jouledb-price-per-distinction/run_all.sh [--live] [--quick]

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "${SCRIPT_DIR}"

echo "========================================================================"
echo " Kit #10: Scholar x JouleDB Price-Per-Distinction (Apache-2.0)"
echo " Provenance Tier: Signed Provenance · Self-Checked"
echo "========================================================================"

nice -n 10 cargo test --release
nice -n 10 cargo run --release -- "$@"
python3 "${SCRIPT_DIR}/verify_receipts.py"
