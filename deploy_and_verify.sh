#!/usr/bin/env bash
set -euo pipefail

echo "Starting deployment check..."

# 1. Check Minikube status
if ! minikube status | grep -q "Running"; then
    echo "ERROR: Minikube is not running. Please run: minikube start"
    exit 1
fi
echo "Minikube is running"

MINIKUBE_DRIVER="$(minikube profile list -o json | python3 -c 'import sys,json; print(json.load(sys.stdin)["valid"][0]["Config"]["Driver"])')"
MINIKUBE_IP="$(minikube ip)"
echo "Minikube driver: ${MINIKUBE_DRIVER}"
echo "Minikube IP: ${MINIKUBE_IP}"

# 2. Ensure ingress addon is enabled
echo "Ensuring ingress addon is enabled..."
minikube addons enable ingress >/dev/null

# 3. Build Docker Images
echo "Building Docker images inside Minikube environment..."
eval "$(minikube docker-env)"

echo "   - Building Backend..."
docker build -t orchestrator-backend:latest -f ./backend/Dockerfile .

echo "   - Building Frontend..."
docker build -t orchestrator-frontend:latest ./frontend

echo "Images built successfully"

# 4. Deploy Orchestrator
echo "Deploying Orchestrator Helm Chart..."
helm upgrade --install orchestrator ./helm-charts/orchestrator \
    --namespace orchestrator \
    --create-namespace \
    --reset-values \
    -f ./helm-charts/orchestrator/values.development.yaml \
    -f ./helm-charts/orchestrator/secrets.development.yaml \
    --wait

echo "Orchestrator deployed"

# 5. Check Pods
echo "Checking Pod status..."
kubectl get pods -n orchestrator

# 6. Test Backend Health (Port-forward)
echo "Testing Backend Health..."
# Start port forward in background
kubectl port-forward svc/orchestrator-backend -n orchestrator 8000:8000 > /dev/null 2>&1 &
PF_PID=$!
sleep 5

HTTP_STATUS=$(curl -s -o /dev/null -w "%{http_code}" http://localhost:8000/health)
kill $PF_PID

if [ "$HTTP_STATUS" -eq 200 ]; then
    echo "Backend health check: OK (200)"
else
    echo "Backend health check: FAIL (${HTTP_STATUS})"
fi

# 7. Test Ingress routing (port-forward ingress controller)
echo "Testing Ingress routing via port-forward (no tunnel required)..."
kubectl -n ingress-nginx port-forward svc/ingress-nginx-controller 18080:80 > /dev/null 2>&1 &
INGRESS_PF_PID=$!
sleep 2

INGRESS_API_STATUS=$(curl -s -o /dev/null -w "%{http_code}" -H "Host: orchestrator.local" http://127.0.0.1:18080/api/health || true)
INGRESS_UI_STATUS=$(curl -s -o /dev/null -w "%{http_code}" -H "Host: orchestrator.local" http://127.0.0.1:18080/ || true)
kill $INGRESS_PF_PID

echo "Ingress route (orchestrator.local /api/health): ${INGRESS_API_STATUS:-ERR}"
echo "Ingress route (orchestrator.local /): ${INGRESS_UI_STATUS:-ERR}"

echo "Deployment script completed."

echo
echo "Access options (Minikube driver: ${MINIKUBE_DRIVER}):"
echo "1) No sudo (uses port-forward to ingress controller):"
echo "   - Run: kubectl -n ingress-nginx port-forward svc/ingress-nginx-controller 8080:80"
echo "   - Add to /etc/hosts: 127.0.0.1 orchestrator.local"
echo "   - Open: http://orchestrator.local:8080"
echo
echo "2) Production-like (port 80/443, requires sudo):"
echo "   - Run: minikube tunnel  (keep running)"
echo "   - Add to /etc/hosts: 127.0.0.1 orchestrator.local"
echo "   - Open: http://orchestrator.local"

if [ "${MINIKUBE_DRIVER}" != "docker" ]; then
  echo
  echo "If you are NOT using the Docker driver, you can usually use Minikube IP directly:"
  echo "   - Add to /etc/hosts: ${MINIKUBE_IP} orchestrator.local"
  echo "   - Open: http://orchestrator.local"
fi
