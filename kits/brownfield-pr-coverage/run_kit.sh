#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
# 1-Command Runner for Kit #19 (`kits/brownfield-pr-coverage/`, Proposition E4 Brownfield PR Coverage)
# Usage: ./kits/brownfield-pr-coverage/run_kit.sh [--quick] [--out-receipt PATH]

set -euo pipefail
KIT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
export PATH="${HOME}/.local/bin:${HOME}/.cargo/bin:${PATH}"

echo "=== [Kit #19: brownfield-pr-coverage] Running unit, barrier & causality tests ==="
if command -v pytest >/dev/null 2>&1; then
    pytest -q "${KIT_DIR}/tests/test_brownfield_pr_coverage.py"
else
    PYTHONPATH="${KIT_DIR}:${PYTHONPATH:-}" python3 -m unittest discover -s "${KIT_DIR}/tests" -p "test_*.py"
fi

echo "=== [Kit #19: brownfield-pr-coverage] Running Proposition E4 N=384 brownfield PR benchmark ==="
PYTHONPATH="${KIT_DIR}:${PYTHONPATH:-}" python3 "${KIT_DIR}/brownfield_e4/suite_runner.py" "$@"
