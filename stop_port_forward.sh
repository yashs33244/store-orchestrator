#!/usr/bin/env bash
set -euo pipefail

LOG_DIR="/tmp/store-orchestrator"

stop_pid_file() {
  local f="$1"
  if [[ -f "$f" ]]; then
    local pid
    pid="$(cat "$f" || true)"
    if [[ -n "${pid}" ]] && kill -0 "${pid}" 2>/dev/null; then
      echo "Stopping PID ${pid} from ${f}"
      kill "${pid}" || true
    else
      echo "No running process for ${f}"
    fi
    rm -f "$f"
  else
    echo "No pid file: ${f}"
  fi
}

stop_pid_file "${LOG_DIR}/ingress-port-forward.pid"
stop_pid_file "${LOG_DIR}/backend-port-forward.pid"

echo "Done"
