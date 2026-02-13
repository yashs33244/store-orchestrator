# Testing Report & Bug Fix Log

## Testing Methodology

Testing was performed as a full **end-to-end audit** on a live Minikube cluster, covering:
1. Cluster health verification
2. All API endpoint testing via `curl`
3. Store lifecycle testing (create -> verify -> delete -> verify cleanup)
4. Kubernetes resource verification per store
5. Ingress routing verification
6. Grafana/monitoring verification
7. Code review for architectural flaws

## Test Results Summary

| Test | Result | Notes |
|------|--------|-------|
| Minikube status | PASS | Running, all components healthy |
| Backend /health | PASS | Returns 200 with store counts |
| Backend /metrics | PASS | Prometheus format, all gauges present |
| Backend /stores (GET) | PASS | Returns JSON array |
| Backend /stores (POST) | PASS | Creates store, returns Provisioning |
| Backend /stores/{id} (DELETE) | PASS | Deletes store + namespace |
| Backend /stores/{id}/status | PASS | Returns helm_status + store data |
| Backend /stores/{id}/logs | PASS | Returns audit entries for store |
| Backend /stores/{id}/retry | PASS | Resets retry count, re-triggers |
| Backend /audit-log | PASS | Returns global audit trail |
| Duplicate name prevention | PASS | Returns 409 with existing store ID |
| Ingress /api/health | PASS | 200 via orchestrator.local:18080 |
| Ingress / (frontend) | PASS | 200, serves React app |
| Store provisioning (22s) | PASS | All 4 pods + secret + PVC created |
| Store deletion + cleanup | PASS | Namespace fully removed |
| Grafana /api/health | PASS | 200 after fix |
| Helm chart lint | PASS | No errors on `helm lint` |

## Bugs Found & Fixed

### BUG-001: Deleted stores not removed from in-memory list (CRITICAL)
**Symptom**: After deleting a store, `GET /stores` still returned it with status "Deleting" forever.
**Root Cause**: `run_helm_uninstall()` uninstalled Helm release and deleted namespace, but never updated the store's status to "Deleted" or removed it from the list.
**Fix**: Added `store.status = "Deleted"` at end of `run_helm_uninstall()`. Changed `GET /stores` to filter out `status != "Deleted"`.
**Impact**: Users would see ghost stores that couldn't be re-created (duplicate name check) or deleted (already deleting).

### BUG-002: Blocking `time.sleep()` in async context (HIGH)
**Symptom**: `delete_namespace()` used `time.sleep(1)` in a loop, blocking the entire async event loop for up to 30 seconds.
**Root Cause**: `delete_namespace()` was a sync function using `subprocess.run()` and `time.sleep()`.
**Fix**: Rewrote as `delete_namespace_async()` using `asyncio.create_subprocess_exec()` and `asyncio.sleep()`. Also rewrote `check_existing_namespace()` as async.
**Impact**: During namespace deletion, no other API requests could be processed (including health checks and polling).

### BUG-003: `check_existing_namespace()` was blocking (MEDIUM)
**Symptom**: Sync `subprocess.run()` call inside async provisioning flow.
**Root Cause**: Originally written as synchronous function.
**Fix**: Converted to async using `asyncio.create_subprocess_exec()`.

### BUG-004: Grafana pod in CrashLoopBackOff (HIGH)
**Symptom**: `grafana-bc848cc87-d54l7` pod showing `Error` status, init container `init-chown-data` failing.
**Root Cause**: `chown: /var/lib/grafana/pdf: Permission denied` - PVC permissions issue on Minikube.
**Fix**: `helm upgrade grafana grafana/grafana --set persistence.enabled=false --set initChownData.enabled=false`
**Impact**: Grafana dashboard completely inaccessible.

### BUG-005: Orphaned store namespace with ImagePullBackOff (HIGH)
**Symptom**: `store-694f04ca` had backend and storefront pods stuck in `ImagePullBackOff`.
**Root Cause**: This store was created during an earlier session when images were different (before nginx:alpine switch). The Helm release was stuck in `pending-install`.
**Fix**: Manually cleaned up: `helm uninstall store-694f04ca -n store-694f04ca && kubectl delete namespace store-694f04ca`
**Impact**: Wasted cluster resources, confusing in the pod listing.

### BUG-006: Frontend missing Google Fonts import (MEDIUM)
**Symptom**: CSS referenced `Space Grotesk` and `Space Mono` fonts but they were never loaded. Browser fell back to system fonts.
**Root Cause**: No `<link>` tag for Google Fonts in `index.html`.
**Fix**: Added Google Fonts preconnect + stylesheet links in `<head>`.

### BUG-007: Frontend HTML title says "frontend" (LOW)
**Symptom**: Browser tab showed generic "frontend" title.
**Root Cause**: Vite scaffold default `<title>frontend</title>` was never updated.
**Fix**: Changed to `<title>Store Orchestrator</title>`.

### BUG-008: Postgres credentials hardcoded in pod env (HIGH)
**Symptom**: `kubectl describe pod` showed `POSTGRES_PASSWORD=password` in plain text environment variables.
**Root Cause**: `db.yaml` template used `value: {{ .Values.postgres.password }}` directly in the Deployment spec.
**Fix**: Created a Kubernetes Secret (`s-{id}-db-secret`) and used `envFrom.secretRef` instead. Credentials are now stored as Opaque secrets.

### BUG-009: No readiness/liveness probes on database pods (MEDIUM)
**Symptom**: Postgres and Redis pods reported Ready immediately, before they were actually accepting connections.
**Root Cause**: No probes defined in the Helm template.
**Fix**: Added `pg_isready` exec probe for Postgres and `redis-cli ping` for Redis.

### BUG-010: Postgres volume mount "lost+found" issue (LOW)
**Symptom**: Postgres could fail to start on certain storage backends due to `lost+found` directory in mount.
**Root Cause**: PVC mounted directly at `/var/lib/postgresql/data` which Postgres expects to be empty.
**Fix**: Added `subPath: pgdata` to volumeMount.

### BUG-011: Prometheus label cardinality explosion (MEDIUM)
**Symptom**: Metrics endpoint would create unique label combinations for every store ID in URL paths.
**Root Cause**: `endpoint` label used raw request path like `/stores/abc123/status`.
**Fix**: Normalized store IDs to `{store_id}` placeholder in metrics middleware.

### BUG-012: Missing retry button in frontend UI (MEDIUM)
**Symptom**: Failed stores showed "Failed" badge but user had no way to retry from the UI.
**Root Cause**: Frontend never implemented the retry button despite the API supporting it.
**Fix**: Added retry button (yellow, styled) that appears only on Failed stores, calls `POST /stores/{id}/retry`.

### BUG-013: Frontend audit log not exposed in UI (LOW)
**Symptom**: Backend had `/audit-log` endpoint but frontend never displayed it.
**Root Cause**: Feature was not implemented in the UI.
**Fix**: Added collapsible audit log section at bottom of page, polls every 5 seconds when visible, color-coded entries.

### BUG-014: Store model missing namespace and admin_url fields (LOW)
**Symptom**: UI couldn't show which namespace a store is in or link to the admin API.
**Root Cause**: Pydantic model didn't include these fields.
**Fix**: Added `namespace` and `admin_url` fields to Store model, populated during creation.

## Remaining Known Limitations

See `07-KNOWN-ISSUES.md` for items acknowledged but not fixed (by design or scope constraints).
