# Helm Chart Design

## Chart Structure

The project uses **two separate Helm charts** following the separation of control plane and data plane:

```
helm-charts/
+-- orchestrator/          # Control plane (platform itself)
|   +-- Chart.yaml
|   +-- values.development.yaml
|   +-- values.staging.yaml
|   +-- values.production-us.yaml
|   +-- secrets.development.yaml
|   +-- secrets.production-us.yaml
|   +-- templates/
|       +-- _helpers.tpl
|       +-- deployment.yaml     (Backend + Frontend deployments)
|       +-- service.yaml        (Backend + Frontend services)
|       +-- ingress.yaml        (Frontend + API ingress rules)
|       +-- serviceaccount.yaml (SA + ClusterRole + ClusterRoleBinding)
|       +-- servicemonitor.yaml (Prometheus ServiceMonitor)
|       +-- prometheusrule.yaml (Alert rules)
|       +-- NOTES.txt           (Post-install instructions)
|       +-- tests/
|           +-- test-connection.yaml
|
+-- medusa-store/          # Data plane (per-store resources)
    +-- Chart.yaml
    +-- values.yaml            (Default values)
    +-- values.production.yaml (Production overrides)
    +-- values-prod.yaml       (Alternative prod file)
    +-- templates/
        +-- _helpers.tpl
        +-- backend.yaml        (Backend Deployment + Service + Ingress)
        +-- storefront.yaml     (Storefront Deployment + Service + Ingress)
        +-- db.yaml             (Secret + Postgres Deployment + PVC + Service + Redis)
        +-- migration-job.yaml  (Post-install hook: DB migration)
        +-- resourcequota.yaml  (Namespace-level quotas)
        +-- limitrange.yaml     (Container default limits)
        +-- networkpolicy.yaml  (Deny-by-default + allow internal)
```

## Orchestrator Chart

### Resources Created
| Resource | Name | Purpose |
|----------|------|---------|
| Deployment | orchestrator-backend | FastAPI backend |
| Deployment | orchestrator-frontend | React frontend (nginx) |
| Service | orchestrator-backend | ClusterIP:8000 |
| Service | orchestrator-frontend | ClusterIP:80 |
| Ingress (x2) | frontend-ingress, backend-ingress | Host-based routing |
| ServiceAccount | orchestrator-backend | Pod identity |
| ClusterRole | orchestrator-provisioner | RBAC permissions |
| ClusterRoleBinding | orchestrator-provisioner-binding | Binds SA to role |

### RBAC Design
The backend needs a **ClusterRole** (not Role) because it creates resources in dynamic namespaces:

```yaml
rules:
  - apiGroups: [""]
    resources: ["namespaces"]
    verbs: ["get", "list", "watch", "create", "delete"]
  - apiGroups: [""]
    resources: ["configmaps", "endpoints", "events", "persistentvolumeclaims",
                "pods", "secrets", "services", "resourcequotas", "limitranges"]
    verbs: ["get", "list", "watch", "create", "update", "patch", "delete"]
  - apiGroups: ["apps"]
    resources: ["deployments", "replicasets", "statefulsets"]
    verbs: ["*"]
  - apiGroups: ["batch"]
    resources: ["jobs"]
    verbs: ["*"]
  - apiGroups: ["networking.k8s.io"]
    resources: ["ingresses", "networkpolicies"]
    verbs: ["*"]
```

**Trade-off**: ClusterRole is broader than namespace-scoped Role, but necessary for creating namespaces. In production, you could scope this down with additional constraints.

## Medusa Store Chart

### Resources Created Per Store
| Resource | Name Pattern | Purpose |
|----------|-------------|---------|
| Secret | s-{id}-db-secret | PostgreSQL credentials |
| Deployment | s-{id}-backend | MedusaJS backend (nginx placeholder) |
| Deployment | s-{id}-storefront | Next.js storefront (nginx placeholder) |
| Deployment | s-{id}-postgres | PostgreSQL 13 |
| Deployment | s-{id}-redis | Redis 6-alpine |
| Service (x4) | s-{id}-{component} | ClusterIP services |
| PVC | s-{id}-pg-pvc | Postgres persistent storage |
| Ingress (x2) | s-{id}-{backend,storefront}-ingress | Per-store domain routing |
| Job | s-{id}-migration | Post-install DB migration hook |
| ResourceQuota | (optional) | Namespace CPU/memory limits |
| LimitRange | (optional) | Default container limits |
| NetworkPolicy | (optional) | Deny-by-default network rules |

### Naming Convention: `s-{id}` Prefix
Kubernetes DNS names cannot start with a number. Since UUIDs can start with digits (e.g., `3abc...`), all resource names use the `s-` prefix:
```
s-29550c24-backend    (not 29550c24-backend)
s-29550c24-postgres   (not 29550c24-postgres)
```

### Security Features

#### Kubernetes Secrets for DB Credentials
```yaml
apiVersion: v1
kind: Secret
metadata:
  name: s-{{ .Values.store.id }}-db-secret
type: Opaque
stringData:
  POSTGRES_USER: {{ .Values.postgres.username | quote }}
  POSTGRES_PASSWORD: {{ .Values.postgres.password | quote }}
  POSTGRES_DB: {{ .Values.postgres.database | quote }}
```

#### Readiness & Liveness Probes
- **Backend/Storefront**: HTTP GET `/` on port 80
- **PostgreSQL**: `pg_isready` exec probe
- **Redis**: `redis-cli ping` exec probe

#### PVC with subPath
```yaml
volumeMounts:
  - name: pg-data
    mountPath: /var/lib/postgresql/data
    subPath: pgdata    # Prevents "lost+found" directory issues
```

### Helm Hooks
The migration job uses Helm hooks for ordered execution:
```yaml
annotations:
  "helm.sh/hook": post-install,post-upgrade
  "helm.sh/hook-delete-policy": before-hook-creation,hook-succeeded
```
- Runs **after** all resources are created
- Waits for PostgreSQL to be ready (initContainer with `pg_isready`)
- Cleaned up automatically after success

## Values Architecture

### Local vs Production Differences

| Setting | Local | Production |
|---------|-------|-----------|
| `backend.image.pullPolicy` | `Never` | `IfNotPresent` |
| `backend.replicaCount` | 1 | 3 |
| `ingress.frontend.host` | `orchestrator.local` | `orchestrator.yourdomain.com` |
| `monitoring.serviceMonitor.enabled` | `false` | `true` |
| `tls.enabled` | `false` | `true` |
| `postgres.storage.size` | `1Gi` | `20Gi` |
| `resourceQuota.enabled` | `true` | `true` (higher limits) |

### Deployment Commands
```bash
# Local (Minikube)
helm upgrade --install orchestrator ./helm-charts/orchestrator \
  --namespace orchestrator \
  -f values.development.yaml \
  --wait

# Production (k3s/VPS)
helm upgrade --install orchestrator ./helm-charts/orchestrator \
  --namespace orchestrator \
  -f values.production-us.yaml \
  -f secrets.production-us.yaml \
  --wait
```

### Upgrade & Rollback
```bash
# Upgrade: bump image tag in values, then:
helm upgrade orchestrator ./helm-charts/orchestrator -f values.production-us.yaml

# Rollback to previous revision:
helm rollback orchestrator 1

# View history:
helm history orchestrator -n orchestrator
```
