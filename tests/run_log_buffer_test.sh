#!/usr/bin/env bash
# Teste unitário host do log_buffer do hub (sem PlatformIO / sem hardware).
set -euo pipefail
cd "$(dirname "$0")/.."

OUT="${TMPDIR:-/tmp}/hub_log_buffer_test"
g++ -std=c++17 -Wall -Wextra -I tests/log_buffer -I hub/include \
    tests/log_buffer/test_log_buffer.cpp -o "$OUT"
"$OUT"
