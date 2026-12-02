#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
set -euo pipefail

KIT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$KIT_DIR"

MODE="full"
if [[ "${1:-}" == "--quick" ]]; then
  MODE="quick"
fi

echo "[formulaic-dreaming-mastery] Running unit tests..."
python3 -m unittest discover -s tests -p "test_*.py"

if [[ "$MODE" == "quick" ]]; then
  python3 -m dreaming_mastery.suite_runner --quick --output /tmp/kit21_quick_receipt.json
  rm -f /tmp/kit21_quick_receipt.json
else
  python3 -m dreaming_mastery.suite_runner --output /tmp/kit21_full_receipt.json
  rm -f /tmp/kit21_full_receipt.json
fi
echo "[formulaic-dreaming-mastery] PASS ($MODE)"
