# Store Orchestrator

A Kubernetes-native platform for provisioning and managing MedusaJS e-commerce stores. Deploy complete e-commerce stacks (Backend, Storefront, PostgreSQL, Redis) in isolated namespaces with a single click — each store provisioned in ~22 seconds via Helm.

## Architecture

```
┌─────────────────────────────────────────────────────────────────────┐
│  User Browser                                                       │
└────────────────────────────┬────────────────────────────────────────┘
                             │
┌────────────────────────────▼────────────────────────────────────────┐
│  NGINX Ingress Controller   (ingress-nginx namespace)               │
│  /api/* → Backend           /* → Frontend                           │
└──────┬─────────────────────────────────────────────┬────────────────┘
       │                                             │
┌──────▼──────────────┐  ┌───────────────────────────▼────────────────┐
│  Backend (FastAPI)   │  │  Frontend (React 19)                      │
│  REST API + Helm     │  │  SPA Dashboard + Nginx                    │
│  Port 8000 | Async   │  │  Port 80 | 3s Polling | Vite             │
└──────┬──────────────┘  └────────────────────────────────────────────┘
       │ helm upgrade --install
┌──────▼──────────────────────────────────────────────────────────────┐
│  Per-Store Namespace  (store-{uuid})                                │
│  ┌──────────┐ ┌────────────┐ ┌──────────────┐ ┌─────────────────┐  │
│  │ Backend  │ │ Storefront │ │ PostgreSQL 13│ │ Redis 6         │  │
│  │          │ │            │ │ + PVC (1Gi)  │ │ (alpine)        │  │
│  └──────────┘ └────────────┘ └──────────────┘ └─────────────────┘  │
│  4x ClusterIP Services │ K8s Secret (DB creds) │ NetworkPolicy    │
└─────────────────────────────────────────────────────────────────────┘
```

**Control Plane** (orchestrator namespace): FastAPI backend + React frontend, deployed via Helm.  
**Data Plane** (store-{uuid} namespaces): Each store gets its own namespace with 4 pods, services, PVC, Secret, and Ingress rules.  
**Monitoring** (monitoring namespace): Grafana + Prometheus for dashboards and metrics.

## Features

- **One-Click Provisioning** — Create a full e-commerce stack in ~22 seconds
- **Namespace-per-Tenant Isolation** — Each store in its own K8s namespace with dedicated resources
- **Async Architecture** — Non-blocking `asyncio` + `BackgroundTasks` keeps the API responsive during Helm operations
- **Retry & Recovery** — Auto-retry (3 attempts, 10s delay), manual retry button, idempotent `helm upgrade --install`
- **Observability** — 7 Prometheus metrics, 2 Grafana dashboards, structured audit log
- **Security** — K8s Secrets for credentials, RBAC with least-privilege ClusterRole, NetworkPolicy per namespace
- **Abuse Prevention** — Max 5 stores (HTTP 429), duplicate name check (HTTP 409), 600s provisioning timeout
- **Local → Production** — Same Helm charts, different values files (`development.yaml` / `staging.yaml` / `production-us.yaml`)
- **Clean Teardown** — Delete a store → `helm uninstall` + `kubectl delete namespace` removes everything

## Prerequisites

| Tool | Version | Purpose |
|------|---------|---------|
| [Minikube](https://minikube.sigs.k8s.io/) | 1.32+ | Local Kubernetes cluster |
| [Helm](https://helm.sh/) | 3.x | Chart-based deployment |
| [Docker](https://www.docker.com/) | 24+ | Container runtime |
| [kubectl](https://kubernetes.io/docs/tasks/tools/) | 1.28+ | Cluster CLI |

## Quick Start (Local)

### 1. Start the cluster

```bash
minikube start --driver=docker
minikube addons enable ingress
```

### 2. Build images into Minikube

```bash
eval $(minikube docker-env)

docker build -t orchestrator-backend:latest -f ./backend/Dockerfile .
docker build -t orchestrator-frontend:latest ./frontend
```

### 3. Deploy with Helm

```bash
helm upgrade --install orchestrator ./helm-charts/orchestrator \
  --namespace orchestrator --create-namespace \
  -f ./helm-charts/orchestrator/values.development.yaml --wait
```

### 4. Access the dashboard

```bash
# Set up port-forwards
kubectl -n ingress-nginx port-forward svc/ingress-nginx-controller 18080:80 &
kubectl -n monitoring port-forward svc/grafana 13000:80 &
```

Add to `/etc/hosts`:

```
127.0.0.1 orchestrator.local
```

Open:
- **Dashboard**: http://orchestrator.local:18080/
- **API Health**: http://orchestrator.local:18080/api/health
- **Grafana**: http://localhost:13000/ (admin/admin)

## API Endpoints

| Method | Path | Description | Status Codes |
|--------|------|-------------|-------------|
| `GET` | `/health` | Health check + store counts | 200 |
| `GET` | `/metrics` | Prometheus-format metrics | 200 |
| `GET` | `/stores` | List active stores | 200 |
| `POST` | `/stores` | Create new store | 200, 409, 429 |
| `DELETE` | `/stores/{id}` | Delete store + full cleanup | 200, 404 |
| `GET` | `/stores/{id}/status` | Detailed Helm status | 200, 404 |
| `GET` | `/stores/{id}/logs` | Store audit trail | 200, 404 |
| `POST` | `/stores/{id}/retry` | Retry failed provision | 200, 400 |
| `GET` | `/audit-log` | Global audit log | 200 |

## Production Deployment (k3s / VPS)

The same Helm charts work in production — only values change:

```bash
helm upgrade --install orchestrator ./helm-charts/orchestrator \
  --namespace orchestrator --create-namespace \
  -f ./helm-charts/orchestrator/values.production-us.yaml \
  -f ./helm-charts/orchestrator/secrets.production-us.yaml --wait
```

Key differences in production values:

| Setting | Local | Production |
|---------|-------|------------|
| Image Pull Policy | `Never` | `IfNotPresent` |
| Replicas | 1 | 3 |
| TLS | Disabled | cert-manager + Let's Encrypt |
| Storage Class | `standard` | Cloud provider |
| Domain | `orchestrator.local` | Your domain |
| Resources | No limits | CPU/memory limits set |
| Secrets | `secrets.development.yaml` | External secret operator |

## Observability

### Prometheus Metrics

| Metric | Type | Labels |
|--------|------|--------|
| `orchestrator_stores_total` | Gauge | status |
| `orchestrator_stores_created_total` | Counter | — |
| `orchestrator_stores_failed_total` | Counter | — |
| `orchestrator_stores_deleted_total` | Counter | — |
| `orchestrator_provision_duration_seconds` | Histogram | buckets |
| `orchestrator_api_requests_total` | Counter | method, endpoint, status |
| `orchestrator_api_request_duration_seconds` | Histogram | method, endpoint |

### Grafana Dashboards

Two dashboards ship in `dashboards/`:
- **api-performance.json** — Request rate, latency P50/P95/P99, error rate
- **store-overview.json** — Active stores, provisioning duration, failure rate

### Audit Log

Every store action is recorded with timestamps:

```json
{"timestamp": "T+0.0s",  "action": "STORE_CREATED",       "store_id": "6916c95d", "details": "Created store: MY-STORE"}
{"timestamp": "T+22.0s", "action": "PROVISIONING_SUCCESS", "store_id": "6916c95d", "details": "Store ready after 1 attempt(s) in 22.0s"}
```

## Project Structure

```
store-orchestrator/
├── backend/
│   ├── main.py                          # FastAPI app (async provisioning, metrics, audit)
│   ├── requirements.txt
│   ├── pyproject.toml                   # Ruff, MyPy, Pytest config
│   └── Dockerfile
├── frontend/
│   ├── src/App.jsx                      # React 19 SPA dashboard
│   ├── src/App.css                      # Cyberpunk/industrial theme
│   ├── index.html
│   ├── vite.config.js
│   └── Dockerfile
├── helm-charts/
│   ├── orchestrator/                    # Control plane chart
│   │   ├── templates/                   # Deployments, Ingress, RBAC, ServiceMonitor
│   │   ├── values.development.yaml
│   │   ├── values.staging.yaml
│   │   └── values.production-us.yaml
│   └── medusa-store/                    # Data plane chart (per-store)
│       ├── templates/                   # Backend, Storefront, DB, Redis, NetworkPolicy
│       ├── values.yaml
│       └── values.production.yaml
├── dashboards/                          # Grafana dashboard JSON
├── docs/                                # Architecture documentation
│   ├── 01-ARCHITECTURE.md
│   ├── 02-DESIGN-PRINCIPLES.md
│   ├── 03-FRONTEND-ARCHITECTURE.md
│   ├── 04-BACKEND-ARCHITECTURE.md
│   ├── 05-HELM-CHART-DESIGN.md
│   ├── 06-TESTING-REPORT.md
│   └── 07-KNOWN-ISSUES.md
├── .github/workflows/                   # CI/CD pipelines
│   ├── ci.yml                           # 5-stage CI (lint, test, build, helm, security)
│   └── release.yml                      # Tag-triggered release pipeline
├── .editorconfig
├── .pre-commit-config.yaml
├── CONTRIBUTING.md
└── Store-Orchestrator-Presentation.pptx
```

## Design & Trade-offs

See `docs/` for deep dives. Key decisions:

- **Helm subprocess over K8s SDK** — `helm upgrade --install` is a single atomic, idempotent command that handles Go template rendering, readiness waiting (`--wait`), and creates 12+ resources. An SDK approach would require 10+ sequential API calls with manual rollback logic.
- **In-memory state** — Simplicity for the current scope. Store state can be reconstructed from `helm list -A`. Production: swap with PostgreSQL-backed registry (Pydantic models are ORM-ready).
- **Namespace-per-tenant** — Provides blast radius isolation, clean teardown (`kubectl delete ns`), and namespace-scoped quotas/policies out of the box.
- **Placeholder images** — Using `nginx:alpine` as store pod images. Architecture supports drop-in replacement with real MedusaJS images.

## Upgrades & Rollback

```bash
# View revision history
helm history orchestrator -n orchestrator

# Rollback to a previous revision
helm rollback orchestrator 1 -n orchestrator

# Upgrade with new values
helm upgrade orchestrator ./helm-charts/orchestrator \
  -f values.production-us.yaml --wait
```

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md) for the developer setup guide, build process, and testing workflow.

## License

MIT
