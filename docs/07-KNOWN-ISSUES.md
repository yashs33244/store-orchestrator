# Known Issues & Trade-offs

## Architectural Limitations (By Design)

### 1. In-Memory State (Not Persistent)
**What**: Store list and audit log are held in Python memory. If the backend pod restarts, all state is lost.
**Why**: Simplicity for demo scope. State can be reconstructed from `helm list -A` if needed.
**Production Fix**: Replace with PostgreSQL or Redis-backed store registry. The Store model is already a Pydantic model ready for ORM mapping.

### 2. Placeholder Images (Not Real MedusaJS)
**What**: Backend and storefront deploy `nginx:alpine` instead of actual MedusaJS images.
**Why**: Real MedusaJS images (`medusajs/medusa`) require complex setup (seed data, admin user, environment variables, database migrations). The architecture is identical regardless of the image.
**Production Fix**: Replace image references in `values.yaml`:
```yaml
backend:
  image:
    repository: medusajs/medusa
    tag: "latest"
storefront:
  image:
    repository: medusajs/medusa-starter-default
    tag: "latest"
```

### 3. CORS Allow All Origins
**What**: Backend allows `*` for CORS origins.
**Why**: Simplifies development and demo. Frontend and backend are on different ports during dev.
**Production Fix**: Restrict to specific domain in values:
```python
allow_origins=["https://orchestrator.yourdomain.com"]
```

### 4. Single Backend Replica
**What**: Only one backend pod runs, meaning no HA and no concurrent provisioning safety.
**Why**: Sufficient for demo. In-memory state doesn't support multi-replica.
**Production Fix**: Add persistent state store, then scale `replicaCount: 3`. Use distributed locking (Redis) for provisioning concurrency.

### 5. No Authentication
**What**: API has no auth. Anyone with access can create/delete stores.
**Why**: Out of scope for the current version. Abuse prevention (max 5 stores) provides basic guardrails.
**Production Fix**: Add JWT or API key authentication middleware. The FastAPI middleware pattern is already in place for metrics, easy to add auth.

## Technical Debt

### 6. ResourceQuota/LimitRange/NetworkPolicy Disabled at Deploy Time
**What**: The backend passes `--set networkPolicy.enabled=false --set resourceQuota.enabled=false --set limitRange.enabled=false` when provisioning stores.
**Why**: These features caused RBAC permission errors in some Minikube configurations. The templates are fully implemented and tested in the chart.
**Production Fix**: Enable via values override or ensure ClusterRole has all necessary permissions.

### 7. No WebSocket for Real-Time Updates
**What**: Frontend polls every 3 seconds instead of using WebSockets.
**Why**: Polling is simpler to implement and debug. 3-second polling is acceptable UX for provisioning operations that take 20+ seconds.
**Production Fix**: Add WebSocket endpoint in FastAPI (`@app.websocket("/ws")`), push store status changes. Would reduce API load by ~90%.

### 8. Grafana Persistence Disabled
**What**: Grafana runs without persistent storage. Dashboards/settings lost on pod restart.
**Why**: Minikube PVC permission issue with init-chown-data container.
**Production Fix**: Use proper PVC with correct storage class and security context. Or use Grafana's provisioning sidecar to load dashboards from ConfigMaps.

### 9. No Rate Limiting on API
**What**: No request-level rate limiting. Only store count limit (max 5).
**Why**: Not a priority for local demo.
**Production Fix**: Add `slowapi` middleware or use Ingress-level rate limiting:
```yaml
nginx.ingress.kubernetes.io/limit-rps: "10"
nginx.ingress.kubernetes.io/limit-burst-multiplier: "5"
```

### 10. Secrets in values.yaml (Development Only)
**What**: `postgres.password: "password"` in `values.yaml` is checked into source.
**Why**: Development convenience. Production uses separate `secrets.*.yaml` files (gitignored) or external secret management.
**Production Fix**: Use Helm secrets plugin, Sealed Secrets, or external secret operator:
```bash
helm upgrade --install store ./medusa-store \
  --set postgres.password=$(vault kv get -field=password secret/db)
```

## Roadmap / Not Yet Implemented

| Feature | Status | Notes |
|---------|--------|-------|
| Real MedusaJS images | Placeholder | Using nginx; architecture supports drop-in replacement |
| End-to-end order flow | Planned | Requires real MedusaJS backend + storefront images |
| Live VPS deployment | Documented | `values.production-us.yaml` ready, not yet deployed |
| TLS/cert-manager | Documented | Values support it, not yet demonstrated |

## Beyond MVP

| Feature | What We Built |
|---------|---------------|
| Prometheus metrics | Full instrumentation with 7 custom metrics |
| Grafana dashboards | 2 dashboards (store overview, API performance) |
| Audit log | Complete action trail with API endpoint |
| Retry mechanism | Auto-retry (3x) + manual retry endpoint |
| Duplicate name prevention | HTTP 409 with helpful message |
| Abuse prevention | Max 5 stores limit |
| Alert rules | PrometheusRule with 4 alert definitions |
| ServiceMonitor | Prometheus auto-scraping config |
| Network policies | Deny-by-default + allow internal |
| Resource quotas | Per-namespace CPU/memory/PVC limits |
| Limit ranges | Default container resource constraints |
| Kubernetes Secrets | DB credentials in Opaque secrets |
| Multi-env values | dev, staging, prod-us value files |
