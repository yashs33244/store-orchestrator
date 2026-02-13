# System Architecture

## Overview

The Store Orchestrator is a **Kubernetes-native store provisioning platform** that deploys isolated MedusaJS e-commerce stores on demand. The system follows a **microservices-inspired architecture** with clear separation between the control plane (orchestrator) and the data plane (individual stores).

## Architecture Diagram

```
                        +-------------------+
                        |   User Browser    |
                        +--------+----------+
                                 |
                    HTTP (orchestrator.local:18080)
                                 |
                   +-------------v--------------+
                   |    NGINX Ingress Controller |
                   |    (ingress-nginx namespace)|
                   +----+------------------+----+
                        |                  |
                   /api/*             /* (frontend)
                   (rewrite)
                        |                  |
            +-----------v---+    +---------v--------+
            |   Backend     |    |    Frontend       |
            |   (FastAPI)   |    |    (React+Nginx)  |
            |   Port 8000   |    |    Port 80        |
            +-------+-------+    +------------------+
                    |
          helm upgrade --install
          kubectl create namespace
                    |
      +-------------v--------------+
      |   Per-Store Namespace      |
      |   (store-{uuid})           |
      |                            |
      |  +--------+ +----------+  |
      |  |Backend | |Storefront|  |
      |  |(nginx) | |(nginx)   |  |
      |  +--------+ +----------+  |
      |  +--------+ +--------+   |
      |  |Postgres| | Redis  |   |
      |  |  +PVC  | |        |   |
      |  +--------+ +--------+   |
      |  +--------+              |
      |  |Secret  | (DB creds)   |
      |  +--------+              |
      +----------------------------+
```

## Component Responsibilities

### 1. Frontend (React SPA)
- **Role**: User-facing dashboard for store management
- **Technology**: React 19 + Vite 7 + custom CSS
- **Deployment**: Static build served via nginx:alpine
- **Communication**: Polls `/api/stores` every 3 seconds for real-time updates

### 2. Backend (FastAPI)
- **Role**: REST API + Kubernetes orchestration engine
- **Technology**: Python 3.9 + FastAPI + asyncio + helm CLI + kubectl
- **Deployment**: Uvicorn server on port 8000
- **Key Responsibilities**:
  - Store lifecycle management (create, read, delete, retry)
  - Helm chart orchestration via subprocess
  - Prometheus metrics collection
  - Audit logging for all actions
  - Abuse prevention (max 5 stores)

### 3. NGINX Ingress Controller
- **Role**: Single entry point for all traffic
- **Routing**:
  - `orchestrator.local/` -> Frontend service
  - `orchestrator.local/api/*` -> Backend service (with path rewrite)
- **Features**: Regex-based path matching, host-based routing

### 4. Per-Store Namespace
- **Isolation**: Each store gets its own Kubernetes namespace
- **Resources**: Backend, Storefront, PostgreSQL (with PVC), Redis, Kubernetes Secret
- **Lifecycle**: Created by Helm, cleaned up on delete (namespace deletion)

## Data Flow

### Store Creation Flow
```
1. User clicks "DEPLOY" in UI
2. Frontend POST /api/stores {name, type}
3. Backend creates Store object (status: Provisioning)
4. Backend kicks off background task (run_helm_install)
5. Background task runs: helm upgrade --install store-{id} ./medusa-store --namespace store-{id} --create-namespace
6. Helm creates namespace, deploys all resources
7. --wait flag ensures Helm waits for readiness probes
8. On success: status -> Ready, audit log updated
9. On failure: retries up to 3 times, then status -> Failed
10. Frontend polls /api/stores every 3s, sees status change
```

### Store Deletion Flow
```
1. User clicks "TERMINATE INSTANCE"
2. Frontend DELETE /api/stores/{id}
3. Backend sets status to "Deleting"
4. Background task: helm uninstall store-{id} -n store-{id}
5. Background task: kubectl delete namespace store-{id}
6. Store removed from registry (status: Deleted, filtered from GET /stores)
7. Audit log records the deletion
```

## Namespace Isolation Strategy

Each store operates in complete namespace isolation:

| Resource | Per Store | Shared |
|----------|-----------|--------|
| Namespace | Yes (store-{id}) | - |
| Pods (4) | Backend, Storefront, Postgres, Redis | - |
| Services (4) | One per pod | - |
| PVC | Postgres data (1Gi) | - |
| Secret | DB credentials | - |
| Ingress | Backend + Storefront | Ingress Controller |

## Local vs Production Topology

The same Helm charts work in both environments. The only differences are in `values.yaml`:

| Aspect | Local (Minikube) | Production (k3s/VPS) |
|--------|-----------------|---------------------|
| Image pull | `Never` (local build) | `IfNotPresent` (registry) |
| Ingress class | `nginx` (minikube addon) | `nginx` (k3s ingress) |
| Storage class | `standard` (minikube) | Cloud provider class |
| Replicas | 1 | 3 (backend), 3 (frontend) |
| TLS | Disabled | cert-manager + Let's Encrypt |
| Domain | `orchestrator.local` | `orchestrator.yourdomain.com` |
| Resources | No limits | CPU/memory limits set |
