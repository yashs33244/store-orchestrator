# Contributing to Store Orchestrator

This guide covers everything you need to get a local development environment running, make changes, test them on a live cluster, and submit clean pull requests.

## Prerequisites

| Tool | Version | Purpose |
|------|---------|---------|
| Docker Desktop | latest | Container runtime |
| Minikube | 1.32+ | Local Kubernetes cluster |
| Helm | 3.14+ | Chart deployment |
| kubectl | 1.28+ | Cluster interaction |
| Python | 3.9+ | Backend development |
| Node.js | 18+ | Frontend development |
| pre-commit | 3.0+ | Git hooks |

## Initial Setup

### 1. Start Minikube

```bash
minikube start --driver=docker --cpus=4 --memory=8g
minikube addons enable ingress
minikube addons enable metrics-server
```

### 2. Point Docker to Minikube

All images must be built inside Minikube's Docker daemon:

```bash
eval $(minikube docker-env)
```

> **Important**: Run this in every new terminal session before building images.

### 3. Install Pre-commit Hooks

```bash
pip install pre-commit
pre-commit install
```

This installs hooks for:
- **Ruff** (Python lint + format)
- **Gitleaks** (secret detection)
- **Helm lint** (chart validation)
- **Hadolint** (Dockerfile lint)
- Trailing whitespace, EOF fixer, YAML check

### 4. Install Backend Dependencies (for local IDE support)

```bash
cd backend
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
pip install ruff mypy pytest pytest-asyncio httpx
```

### 5. Install Frontend Dependencies

```bash
cd frontend
npm install
```

## Building & Deploying

### Build Docker Images

Always inside Minikube's Docker context:

```bash
# Backend (context = project root because it copies helm-charts/)
eval $(minikube docker-env)
docker build -t orchestrator-backend:latest -f ./backend/Dockerfile .

# Frontend (context = frontend/)
docker build -t orchestrator-frontend:latest ./frontend
```

### Deploy to Minikube

```bash
helm upgrade --install orchestrator ./helm-charts/orchestrator \
  --namespace orchestrator \
  --create-namespace \
  --reset-values \
  -f ./helm-charts/orchestrator/values.development.yaml \
  --wait
```

### Restart After Image Rebuild

```bash
kubectl rollout restart deployment orchestrator-backend orchestrator-frontend \
  -n orchestrator
```

### Port Forwarding (macOS + Docker driver)

```bash
# Ingress
kubectl -n ingress-nginx port-forward svc/ingress-nginx-controller 18080:80 &

# Direct backend access
kubectl -n orchestrator port-forward svc/orchestrator-backend 18001:8000 &

# Grafana
kubectl -n monitoring port-forward svc/grafana 13000:80 &
```

**Access points:**
- UI: http://orchestrator.local:18080/
- API: http://127.0.0.1:18001/health
- Grafana: http://127.0.0.1:13000/

## Development Workflow

### Making Backend Changes

1. Edit `backend/main.py`
2. Rebuild: `docker build -t orchestrator-backend:latest -f ./backend/Dockerfile .`
3. Restart: `kubectl rollout restart deployment orchestrator-backend -n orchestrator`
4. Verify: `curl -s http://127.0.0.1:18001/health`

### Making Frontend Changes

1. Edit files in `frontend/src/`
2. Rebuild: `docker build -t orchestrator-frontend:latest ./frontend`
3. Restart: `kubectl rollout restart deployment orchestrator-frontend -n orchestrator`
4. Verify: Open http://orchestrator.local:18080/

### Making Helm Chart Changes

1. Edit charts in `helm-charts/`
2. Lint: `helm lint ./helm-charts/orchestrator -f ./helm-charts/orchestrator/values.development.yaml`
3. Redeploy: `helm upgrade --install orchestrator ./helm-charts/orchestrator ...`

## Running Checks Locally

### Python

```bash
cd backend

# Lint
ruff check .

# Format check
ruff format --check .

# Format (apply fixes)
ruff format .

# Type check (advisory)
mypy main.py --ignore-missing-imports --no-strict-optional

# Tests
python -m pytest tests/ -v
```

### Frontend

```bash
cd frontend
npm run lint
npm run build
```

### Helm

```bash
# Lint both charts
helm lint ./helm-charts/orchestrator -f ./helm-charts/orchestrator/values.development.yaml
helm lint ./helm-charts/medusa-store

# Template dry-run
helm template test ./helm-charts/medusa-store \
  --set store.id=test123 --set store.name=TEST > /dev/null
```

### All Pre-commit Hooks

```bash
pre-commit run --all-files
```

## Testing End-to-End

```bash
# 1. Health check
curl -s http://127.0.0.1:18001/health | python -m json.tool

# 2. Create a store
curl -s -X POST http://127.0.0.1:18001/stores \
  -H "Content-Type: application/json" \
  -d '{"name":"DEV-TEST"}' | python -m json.tool

# 3. Wait ~30s, then check stores
curl -s http://127.0.0.1:18001/stores | python -m json.tool

# 4. Check Kubernetes resources
kubectl get pods -n store-<store-id>

# 5. Delete the store
curl -s -X DELETE http://127.0.0.1:18001/stores/<store-id> | python -m json.tool

# 6. Verify namespace is cleaned up
kubectl get namespaces | grep store-
```

## Project Structure

```
store-orchestrator/
  backend/
    main.py             # FastAPI application (single-file)
    requirements.txt    # Python dependencies
    Dockerfile          # Multi-stage build (uses project root context)
    pyproject.toml      # Ruff, mypy, pytest configuration
  frontend/
    src/App.jsx         # React SPA (single component)
    src/App.css         # All styles
    index.html          # Entry point with Google Fonts
    Dockerfile          # Multi-stage: npm build -> nginx serve
  helm-charts/
    orchestrator/       # Chart for the platform itself
    medusa-store/       # Chart for each tenant store (namespace-per-tenant)
  docs/                 # Architecture documentation (7 docs)
  dashboards/           # Grafana dashboard JSON
  .github/workflows/    # CI + Release pipelines
```

## Common Issues

| Issue | Solution |
|-------|----------|
| LSP errors on `main.py` imports | Activate venv: `source backend/.venv/bin/activate` |
| LSP errors on Helm templates | False positives - YAML LSP can't parse Go templates |
| `ImagePullBackOff` after build | Forgot `eval $(minikube docker-env)` before `docker build` |
| Port-forward died | Re-run the `kubectl port-forward` commands |
| `ErrImageNeverPull` | Image was built in host Docker, not Minikube's. Rebuild with `eval $(minikube docker-env)` |
| Store stuck in "Provisioning" | Check backend logs: `kubectl logs -n orchestrator deployment/orchestrator-backend` |

## Commit Guidelines

- Write descriptive commit messages: `fix: remove blocking sleep from delete flow`
- Keep commits atomic (one logical change per commit)
- Run `pre-commit run --all-files` before committing
- Don't commit `.env`, `secrets.*.yaml` (production/staging), or `kubeconfig` files
