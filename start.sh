#!/bin/bash
set -eu
processes=()
trap 'kill "${processes[@]}" 2>/dev/null || true' EXIT
trap 'exit 143' TERM INT
streamlit run main.py --server.address 127.0.0.1 --server.port 8501 --server.headless true &
processes+=("$!")
python -u push_app.py &
processes+=("$!")
if [[ "${ENABLE_BACKGROUND_MONITOR:-1}" == "1" ]]; then
    python -u monitor.py &
    processes+=("$!")
fi
sed "s/__PORT__/${PORT:-8080}/" proxy.conf >/tmp/monitor-nginx.conf
nginx -c /tmp/monitor-nginx.conf -g 'daemon off;' &
processes+=("$!")
wait -n "${processes[@]}"
