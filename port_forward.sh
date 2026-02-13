#!/usr/bin/env bash
set -euo pipefail

INGRESS_NS="ingress-nginx"
ORCH_NS="orchestrator"

INGRESS_SVC="ingress-nginx-controller"
BACKEND_SVC="orchestrator-backend"

INGRESS_LOCAL_PORT="18080"
BACKEND_LOCAL_PORT="18001"

LOG_DIR="/tmp/store-orchestrator"
mkdir -p "${LOG_DIR}"

echo "Starting port-forwards..."

# Ingress controller (for UI + /api via Host header)
nohup kubectl -n "${INGRESS_NS}" port-forward "svc/${INGRESS_SVC}" "${INGRESS_LOCAL_PORT}:80" \
  >"${LOG_DIR}/ingress-port-forward.log" 2>&1 &
INGRESS_PID=$!
echo "${INGRESS_PID}" > "${LOG_DIR}/ingress-port-forward.pid"

# Backend service (direct API, no ingress)
nohup kubectl -n "${ORCH_NS}" port-forward "svc/${BACKEND_SVC}" "${BACKEND_LOCAL_PORT}:8000" \
  >"${LOG_DIR}/backend-port-forward.log" 2>&1 &
BACKEND_PID=$!
echo "${BACKEND_PID}" > "${LOG_DIR}/backend-port-forward.pid"

sleep 2

echo
echo "Port-forwards running (PIDs: ingress=${INGRESS_PID}, backend=${BACKEND_PID})"
echo
echo "Working URLs (recommended):"
echo "- UI:         http://orchestrator.local:${INGRESS_LOCAL_PORT}/"
echo "- API health: http://orchestrator.local:${INGRESS_LOCAL_PORT}/api/health"
echo "- API stores: http://orchestrator.local:${INGRESS_LOCAL_PORT}/api/stores"
echo
echo "Direct backend (no hosts file needed):"
echo "- API health: http://127.0.0.1:${BACKEND_LOCAL_PORT}/health"
echo "- API stores: http://127.0.0.1:${BACKEND_LOCAL_PORT}/stores"
echo
echo "NOTE: Ensure /etc/hosts has: 127.0.0.1 orchestrator.local"
echo "Logs: ${LOG_DIR}/ingress-port-forward.log and ${LOG_DIR}/backend-port-forward.log"
