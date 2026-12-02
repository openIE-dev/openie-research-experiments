#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
set -euo pipefail

KIT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$KIT_DIR"

MODE="full"
if [[ "${1:-}" == "--quick" ]]; then
  MODE="quick"
fi

echo "[post-structuring-and-e1-crossing] Running unit tests..."
python3 -m unittest discover -s tests -p "test_*.py"

if [[ "$MODE" == "quick" ]]; then
  python3 -m post_struct_e1.suite_runner --quick --output /tmp/kit20_quick_receipt.json
  rm -f /tmp/kit20_quick_receipt.json
else
  python3 -m post_struct_e1.suite_runner --output /tmp/kit20_full_receipt.json
  rm -f /tmp/kit20_full_receipt.json
fi
echo "[post-structuring-and-e1-crossing] PASS ($MODE)"
