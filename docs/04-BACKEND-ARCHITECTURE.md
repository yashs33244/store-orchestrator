# Backend Architecture

## Technology Stack

| Technology | Version | Purpose |
|-----------|---------|---------|
| Python | 3.9 | Runtime |
| FastAPI | Latest | Async web framework |
| Uvicorn | Latest | ASGI server |
| prometheus-client | Latest | Metrics instrumentation |
| Helm CLI | Latest | Kubernetes package manager |
| kubectl | Latest | Kubernetes CLI |

## API Endpoints

| Method | Path | Description | Status Codes |
|--------|------|-------------|-------------|
| GET | `/health` | Health check with store counts | 200 |
| GET | `/metrics` | Prometheus-format metrics | 200 |
| GET | `/stores` | List all active stores | 200 |
| POST | `/stores` | Create new store | 200, 409, 429 |
| DELETE | `/stores/{id}` | Delete store | 200, 400, 404 |
| GET | `/stores/{id}/status` | Detailed store + Helm status | 200, 404 |
| GET | `/stores/{id}/logs` | Store audit log entries | 200, 404 |
| POST | `/stores/{id}/retry` | Manual retry for failed stores | 200, 400, 404 |
| GET | `/audit-log` | Global audit log (limit param) | 200 |

## Async Architecture

### Why Async Matters
Store provisioning takes 20-60 seconds. Without async:
- API would block during provisioning
- Frontend would time out
- Only one store could be provisioned at a time

### How It Works
```
POST /stores
  |
  +-> Create Store object (instant)
  +-> Add to BackgroundTasks (instant)
  +-> Return 200 with store data (instant)
  
  Background (non-blocking):
    run_helm_install()
      +-> asyncio.create_subprocess_exec("helm", ...)
      +-> asyncio.wait_for(process.communicate(), timeout=600)
      +-> Update store status on completion
```

### Key Async Patterns
1. **`asyncio.create_subprocess_exec`**: Non-blocking subprocess for Helm/kubectl
2. **`BackgroundTasks`**: FastAPI's built-in background task queue
3. **`asyncio.sleep`**: Non-blocking delays between retries
4. **`asyncio.wait_for`**: Timeout wrapper on subprocess communication

## Prometheus Instrumentation

### Metrics Collected

| Metric | Type | Labels | Description |
|--------|------|--------|-------------|
| `orchestrator_stores_total` | Gauge | status | Current store count by status |
| `orchestrator_stores_created_total` | Counter | - | Total stores ever created |
| `orchestrator_stores_failed_total` | Counter | - | Total provisioning failures |
| `orchestrator_stores_deleted_total` | Counter | - | Total stores deleted |
| `orchestrator_provision_duration_seconds` | Histogram | - | Provisioning time distribution |
| `orchestrator_api_requests_total` | Counter | method, endpoint, status | API request count |
| `orchestrator_api_request_duration_seconds` | Histogram | method, endpoint | API latency |

### Label Cardinality Control
Endpoint labels are normalized to avoid high-cardinality explosion:
```python
# Store IDs in paths are replaced with {store_id}
for store in stores:
    if store.id in endpoint:
        endpoint = endpoint.replace(store.id, "{store_id}")
```

### Metrics Middleware
Every HTTP request is instrumented via FastAPI middleware:
```python
@app.middleware("http")
async def metrics_middleware(request, call_next):
    start_time = time.time()
    response = await call_next(request)
    duration = time.time() - start_time
    API_REQUESTS.labels(...).inc()
    API_DURATION.labels(...).observe(duration)
    return response
```

## Audit Logging

Every significant action creates an audit log entry:

| Action | Trigger |
|--------|---------|
| `STORE_CREATED` | POST /stores |
| `PROVISIONING_START` | Background task begins |
| `PROVISIONING_ATTEMPT` | Each Helm install attempt |
| `PROVISIONING_RETRY` | Before retry delay |
| `PROVISIONING_SUCCESS` | Helm install succeeds |
| `PROVISIONING_FAILED` | All retries exhausted |
| `PROVISIONING_RETRY_MANUAL` | POST /stores/{id}/retry |
| `DELETION_REQUESTED` | DELETE /stores/{id} |
| `DELETION_START` | Background task begins |
| `DELETION_SUCCESS` | Helm uninstall + namespace deleted |
| `STORE_REMOVED` | Store removed from registry |
| `DELETION_ERROR` | Exception during deletion |

Each entry contains: `timestamp`, `action`, `store_id`, `details`.

## Abuse Prevention

### Store Limits
- **Max 5 active stores** per instance
- Active = not in `Deleting`, `Failed`, or `Deleted` status
- Returns HTTP 429 when limit reached

### Duplicate Prevention
- **Duplicate name check**: Cannot create two stores with the same name
- Returns HTTP 409 with the existing store ID

### Timeout Protection
- Helm commands timeout after 600 seconds (10 minutes)
- Subprocess killed on timeout via `process.kill()`

## Error Handling Strategy

```
Provisioning Attempt
  |
  +-> Success: status = "Ready"
  |
  +-> Failure: retry (up to 3 times)
        |
        +-> Retry Success: status = "Ready"
        |
        +-> All Retries Exhausted: status = "Failed"
              |
              +-> User clicks Retry: reset count, start over
```

## Helm Integration

### Command Pattern
All Helm operations use `helm upgrade --install` for idempotency:
```python
cmd = [
    "helm", "upgrade", "--install",
    f"store-{store_id}",           # Release name
    HELM_CHART_PATH,                # Chart path (bundled in Docker image)
    "--namespace", f"store-{store_id}",
    "--create-namespace",           # Create namespace if not exists
    "--set", f"store.id={store_id}",
    "--set", f"store.name={store_name}",
    "--wait",                       # Wait for readiness probes
    "--timeout", "10m",             # Max wait time
]
```

### Why Subprocess Instead of Kubernetes Python SDK?
1. **Helm templating**: Helm handles Go template rendering; the SDK can't
2. **Upgrade --install**: Atomic idempotent operation
3. **--wait flag**: Built-in readiness waiting
4. **Chart bundling**: Helm charts are co-located in the Docker image
5. **Simplicity**: One command vs. creating 10+ Kubernetes objects via SDK

## Docker Image

The backend Dockerfile builds from project root to include Helm charts:
```dockerfile
FROM python:3.9-slim
RUN # Install Helm + kubectl
COPY helm-charts /app/helm-charts    # Charts bundled inside container
COPY backend/ .                       # Backend code
CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8000"]
```

Build context is the project root:
```bash
docker build -t orchestrator-backend:latest -f ./backend/Dockerfile .
```
