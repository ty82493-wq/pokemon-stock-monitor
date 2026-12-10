#!/bin/bash
set -eu
streamlit run main.py --server.address 0.0.0.0 --server.port "${PORT:-8080}" --server.headless true &
dashboard=$!
if [[ "${ENABLE_BACKGROUND_MONITOR:-1}" == "1" ]]; then
    python -u monitor.py &
    worker=$!
    trap 'kill "$dashboard" "$worker" 2>/dev/null || true' EXIT
    trap 'exit 143' TERM INT
    wait -n "$dashboard" "$worker"
else
    trap 'kill "$dashboard" 2>/dev/null || true' EXIT
    trap 'exit 143' TERM INT
    wait "$dashboard"
fi
