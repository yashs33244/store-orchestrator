# Design Principles & Patterns

This document categorises every design pattern and principle applied across the Store Orchestrator, using the standard Gang-of-Four (GoF) taxonomy plus modern cloud-native and distributed systems patterns.

---

## 1. SOLID Principles

### S - Single Responsibility Principle (SRP)
Every module has **one reason to change**.

| Module | Single Responsibility | What Would Cause It to Change |
|--------|----------------------|-------------------------------|
| `main.py` | API routing + orchestration | New endpoints or orchestration logic |
| `App.jsx` | UI state management + rendering | New UI features |
| `App.css` | Visual styling only | Design system changes |
| `backend.yaml` (Helm) | Backend Deployment + Service + Ingress | Backend pod spec changes |
| `db.yaml` (Helm) | Data layer (Postgres + Redis + PVC + Secret) | Database config changes |
| `serviceaccount.yaml` | RBAC permissions | Permission scope changes |

**Example in code**: The metrics middleware handles *only* metrics collection. It does not do authentication, logging, or business logic:
```python
@app.middleware("http")
async def metrics_middleware(request, call_next):
    # ONLY metrics - nothing else
    start_time = time.time()
    response = await call_next(request)
    API_REQUESTS.labels(...).inc()
    API_DURATION.labels(...).observe(time.time() - start_time)
    return response
```

### O - Open/Closed Principle (OCP)
Open for extension, closed for modification.

| Where | How It's Open | How It's Closed |
|-------|--------------|-----------------|
| Helm values files | Add new env-specific `values.*.yaml` without editing templates | Templates never change for config differences |
| Store type field | `type: "medusa"` / `type: "woocommerce"` enables new engines | Existing code doesn't break when adding types |
| Prometheus metrics | Add new `Counter`/`Gauge` without modifying existing ones | Existing metrics stay stable |
| Ingress annotations | Add TLS, rate-limiting via values | Template supports any annotation map |

### L - Liskov Substitution Principle (LSP)
Applied via Pydantic models - any valid `StoreCreate` input produces valid `Store` output:
```python
class StoreCreate(BaseModel):   # Input contract
    name: str
    type: str = "medusa"

class Store(BaseModel):          # Output contract - substitutable everywhere a store is expected
    id: str
    name: str
    type: str
    status: str
    ...
```

### I - Interface Segregation Principle (ISP)
Clients are not forced to depend on interfaces they don't use:

- **Frontend** only calls 4 endpoints (`GET /stores`, `POST /stores`, `DELETE /stores/{id}`, `POST /stores/{id}/retry`). It never touches `/metrics` or `/audit-log`.
- **Prometheus** only scrapes `/metrics`. It doesn't need `/stores`.
- **Helm** only needs `values.yaml` interface. It doesn't know about the API.

### D - Dependency Inversion Principle (DIP)
High-level modules don't depend on low-level details:

| High-Level Module | Abstraction | Low-Level Detail |
|-------------------|-------------|-----------------|
| Backend API | `run_helm_command()` function | Helm CLI binary, subprocess, async IO |
| Frontend | `fetch('/api/stores')` REST contract | FastAPI, Python, Kubernetes |
| Helm templates | `{{ .Values.* }}` interface | Actual values differ per environment |
| Provisioning logic | `provision_store()` returns bool | Namespace creation, Helm install, readiness probes |

---

## 2. Creational Patterns

Patterns concerned with **object creation mechanisms**.

### 2.1 Factory Method Pattern
**Where**: Store object creation in `POST /stores`.

The endpoint acts as a factory - it encapsulates the complex construction of a Store object (generating UUID, setting defaults, computing URLs) behind a simple interface:

```python
@app.post("/stores", response_model=Store)
async def create_store(store: StoreCreate, background_tasks: BackgroundTasks):
    store_id = str(uuid.uuid4())[:8]        # Generated ID
    namespace = f"store-{store_id}"           # Derived namespace
    
    new_store = Store(
        id=store_id,
        name=store.name,
        type=store.type,
        status="Provisioning",
        url=f"http://store.{store_id}.local",        # Computed URL
        admin_url=f"http://api.{store_id}.local",     # Computed URL
        namespace=namespace,                           # Derived field
        created_at=datetime.now(),
        retry_count=0,
    )
    ...
```

**Why not a full Abstract Factory?** We only have one store type currently (`medusa`). The `type` field is ready for extension to `woocommerce`, at which point an Abstract Factory would select different Helm charts and value sets per type. KISS applies - don't abstract before the third use case.

### 2.2 Builder Pattern (Implicit)
**Where**: Helm CLI command construction in `provision_store()`.

The Helm command is built incrementally with conditional `--set` flags:
```python
cmd = [
    "helm", "upgrade", "--install",
    release_name, HELM_CHART_PATH,
    "--namespace", namespace,
    "--create-namespace",
    "--set", f"store.id={store_id}",
    "--set", f"store.name={store_name}",
    "--set", f"backend.ingress.host=api.{store_id}.local",
    "--set", "networkPolicy.enabled=false",
    "--wait", "--timeout", "10m",
]
```

**Why**: The command varies per environment (production would add TLS flags, different storage classes). This list-based builder is the simplest form before a formal Builder class is needed.

### 2.3 Singleton Pattern
**Where**: In-memory stores list and audit log.

```python
stores: List[Store] = []     # Single global instance
audit_log: List[Dict] = []   # Single global instance
```

These are module-level singletons shared across all requests in the FastAPI process. Only one instance exists per backend pod.

**Trade-off**: Simple but means no horizontal scaling of the backend. In production, this would be replaced by a database (PostgreSQL) as the single source of truth.

### 2.4 Prototype Pattern (Helm)
**Where**: `helm upgrade --install` clones the chart template into a new namespace.

Each store is a "prototype" of the `medusa-store` Helm chart, instantiated with different values. Helm's templating system is essentially the Prototype pattern at the infrastructure level - one chart template produces N independent instances.

---

## 3. Structural Patterns

Patterns concerned with **object composition** and relationships.

### 3.1 Facade Pattern
**Where**: The FastAPI backend is a facade over Kubernetes complexity.

The frontend calls simple REST endpoints:
```
POST /stores {name: "MY-STORE"}
```
Behind this simple interface, the backend orchestrates:
1. UUID generation
2. Kubernetes namespace creation
3. Helm chart deployment (4 Deployments, 4 Services, PVC, Secret, Ingress, Job)
4. Readiness probe waiting
5. Audit logging
6. Prometheus metric updates

**The frontend never knows about Kubernetes, Helm, namespaces, or pods.**

### 3.2 Proxy Pattern
**Where**: NGINX Ingress Controller acts as a reverse proxy.

```
Client -> Ingress (proxy) -> Backend Service -> Backend Pod
Client -> Ingress (proxy) -> Frontend Service -> Frontend Pod
```

The Ingress also applies the **path rewriting** transform:
```yaml
nginx.ingress.kubernetes.io/rewrite-target: "/$2"
# /api/stores -> /stores (strips /api prefix)
```

### 3.3 Adapter Pattern
**Where**: Vite dev server proxy adapts frontend API calls for development.

In production, the frontend calls `/api/stores` and Ingress routes it. In development, Vite's proxy adapts the same call:
```javascript
// vite.config.js
proxy: {
  '/api': {
    target: 'http://localhost:8000',
    rewrite: (path) => path.replace(/^\/api/, ''),  // Adapts /api/stores -> /stores
  }
}
```

Same frontend code works in both environments - the adapter handles the translation.

### 3.4 Composite Pattern
**Where**: Helm chart templates compose multiple Kubernetes resources into one deployable unit.

The `medusa-store` chart is a composite of:
```
medusa-store (composite)
├── Secret (db credentials)
├── Deployment (backend)
├── Deployment (storefront)
├── Deployment (postgres)
├── Deployment (redis)
├── Service (x4)
├── PVC (postgres data)
├── Ingress (x2)
├── Job (migration hook)
├── ResourceQuota (optional)
├── LimitRange (optional)
└── NetworkPolicy (optional)
```

`helm install` treats this entire tree as a single atomic unit. `helm uninstall` removes the entire composite.

### 3.5 Decorator Pattern
**Where**: FastAPI middleware chain decorates every request with metrics.

```python
# The middleware "decorates" every handler with metrics collection
@app.middleware("http")
async def metrics_middleware(request, call_next):
    # Before: record start time
    start_time = time.time()
    
    response = await call_next(request)  # Call the actual handler
    
    # After: record metrics (decorating the response)
    API_REQUESTS.labels(...).inc()
    API_DURATION.labels(...).observe(time.time() - start_time)
    return response
```

The handler functions remain clean - they don't know about metrics. The middleware decorates them transparently.

---

## 4. Behavioral Patterns

Patterns concerned with **communication between objects**.

### 4.1 Observer Pattern
**Where**: Audit logging system.

Every significant action emits an audit event, but the action itself doesn't depend on the logging:
```python
async def run_helm_install(store_id, store_name):
    add_audit_log("PROVISIONING_START", store_id, ...)   # Emit event
    success = await provision_store(store_id, store_name)
    if success:
        add_audit_log("PROVISIONING_SUCCESS", store_id, ...)  # Emit event
    else:
        add_audit_log("PROVISIONING_FAILED", store_id, ...)   # Emit event
```

The audit log is a passive observer - it records events but never affects provisioning logic. You can remove all `add_audit_log` calls and the system still works.

### 4.2 Strategy Pattern (Extensible)
**Where**: Store type field enables different provisioning strategies.

Currently only `medusa` is implemented, but the architecture supports:
```python
class StoreCreate(BaseModel):
    name: str
    type: str = "medusa"  # Could be "woocommerce", "shopify", etc.
```

Each type would map to a different Helm chart path:
```python
CHART_PATHS = {
    "medusa": "/app/helm-charts/medusa-store",
    "woocommerce": "/app/helm-charts/woocommerce-store",
}
```

**Why not implemented now?** Rule of Three - we only have one strategy. Adding the abstraction before the second concrete strategy would be premature.

### 4.3 State Pattern
**Where**: Store lifecycle state machine.

Each store follows a defined state machine:
```
                ┌──────────────┐
                │  Provisioning │◄─────── retry
                └──────┬───────┘          │
                       │                  │
              success  │  failure (3x)    │
                       │                  │
                ┌──────▼──┐    ┌─────▼───┐
                │  Ready   │    │  Failed  │
                └──────┬───┘    └─────┬───┘
                       │              │
                delete │       delete │
                       │              │
                ┌──────▼──────────────▼─┐
                │       Deleting         │
                └──────────┬────────────┘
                           │
                    ┌──────▼──────┐
                    │   Deleted    │ (filtered from API)
                    └─────────────┘
```

The status field drives UI rendering (`data-status` CSS selectors), API filtering, and which operations are valid.

### 4.4 Command Pattern
**Where**: Background task dispatching.

Store creation and deletion are dispatched as commands via FastAPI's `BackgroundTasks`:
```python
# Command dispatch - fire and forget
background_tasks.add_task(run_helm_install, store_id, store.name)  # Create command
background_tasks.add_task(run_helm_uninstall, store_id)             # Delete command
```

The API returns immediately (202-like semantics), and the command executes asynchronously. This decouples the HTTP request lifecycle from the long-running operation.

### 4.5 Template Method Pattern
**Where**: Helm chart templates define the skeleton, values fill in the specifics.

```yaml
# Template (skeleton) - never changes
image: "{{ .Values.backend.image.repository }}:{{ .Values.backend.image.tag }}"

# Values (concrete steps) - change per environment
# development: repository: nginx, tag: alpine
# production:  repository: medusajs/medusa, tag: 1.20
```

### 4.6 Iterator Pattern
**Where**: Store list filtering in API responses.

```python
# Filter iterator - returns only non-deleted stores
return [s for s in stores if s.status != "Deleted"]

# Audit log filter - returns entries for a specific store
logs = [entry for entry in audit_log if entry.get("store_id") == store_id]
```

---

## 5. Cloud-Native / Distributed Systems Patterns

### 5.1 Retry Pattern (Resilience)
**Where**: `run_helm_install()` retries up to 3 times with delay.

```python
attempt = 0
while attempt < MAX_RETRIES:
    attempt += 1
    success = await provision_store(store_id, store_name)
    if success:
        return  # Done
    await asyncio.sleep(RETRY_DELAY)  # Wait before retry
```

**Configuration**: `MAX_RETRIES=3`, `RETRY_DELAY=10s`

### 5.2 Circuit Breaker Pattern (Soft)
**Where**: Timeout on Helm/kubectl subprocess calls.

```python
stdout, stderr = await asyncio.wait_for(
    process.communicate(), timeout=timeout  # 600s default
)
# On timeout:
process.kill()
return False, "", "Command timed out"
```

This prevents a hung Helm process from blocking the system indefinitely.

### 5.3 Ambassador / API Gateway Pattern
**Where**: NGINX Ingress Controller.

Single entry point that routes traffic based on path:
```
orchestrator.local/         -> Frontend service (port 80)
orchestrator.local/api/*    -> Backend service (port 8000, path rewritten)
```

### 5.4 Sidecar Pattern (Conceptual)
**Where**: Prometheus metrics endpoint co-located with the backend.

The `/metrics` endpoint is served by the same pod as the API. Prometheus scrapes it as if it were a sidecar metrics exporter. In a more complex setup, this would be a separate container in the same pod.

### 5.5 Namespace-per-Tenant Isolation Pattern
**Where**: Each store gets `store-{uuid}` namespace.

This is a standard multi-tenancy pattern in Kubernetes:
- **Blast radius**: A crashed store can't affect other stores
- **Resource isolation**: Quotas and limits are namespace-scoped
- **Clean teardown**: `kubectl delete namespace` removes everything
- **RBAC scoping**: NetworkPolicies are namespace-scoped

### 5.6 Idempotent Receiver Pattern
**Where**: `helm upgrade --install` for store provisioning.

If the same store is provisioned twice (e.g., retry after partial failure), Helm reconciles to the desired state rather than creating duplicate resources. This is idempotency at the infrastructure level.

### 5.7 Event Sourcing (Lightweight)
**Where**: Audit log.

The audit log captures every state transition as an immutable event:
```json
{"timestamp": "...", "action": "STORE_CREATED",       "store_id": "abc123", "details": "..."}
{"timestamp": "...", "action": "PROVISIONING_START",   "store_id": "abc123", "details": "..."}
{"timestamp": "...", "action": "PROVISIONING_ATTEMPT", "store_id": "abc123", "details": "Attempt 1"}
{"timestamp": "...", "action": "PROVISIONING_SUCCESS", "store_id": "abc123", "details": "22.1s"}
```

This provides a complete audit trail that could theoretically reconstruct store state.

---

## 6. Frontend-Specific Patterns

### 6.1 Polling Pattern
Periodic data fetching instead of push-based updates:
```javascript
useEffect(() => {
    fetchStores()
    const interval = setInterval(fetchStores, 3000)  // Poll every 3s
    return () => clearInterval(interval)              // Cleanup on unmount
}, [fetchStores])
```

### 6.2 Optimistic Update Pattern
UI updates immediately before server confirms:
```javascript
// Immediately show "Deleting" status
setStores(stores.map(s => s.id === id ? { ...s, status: 'Deleting' } : s))
// Then make the API call
await fetch(`/api/stores/${id}`, { method: 'DELETE' })
```

### 6.3 Lifting State Up Pattern
All state lives in the top-level `App` component and is passed down:
```javascript
const [stores, setStores] = useState([])
const [error, setError] = useState(null)
const [loading, setLoading] = useState(false)
```

### 6.4 Conditional Rendering Pattern
UI adapts based on store state:
```jsx
{store.status === 'Failed' && <button className="retry-btn">RETRY</button>}
{store.status === 'Ready' && <a href={store.url}>OPEN LINK</a>}
{store.status === 'Provisioning' && <span>PENDING...</span>}
```

---

## 7. Trade-offs & Why We Chose This Architecture

| Decision | Pattern Applied | Alternative | Why This Choice |
|----------|----------------|-------------|-----------------|
| In-memory state | Singleton | Database (Repository + ORM) | KISS - demo scope; avoids DB dependency for the orchestrator itself |
| Polling (3s) | Polling Pattern | WebSockets (Observer) | Simpler; 3s latency acceptable for 20s+ provisioning |
| Subprocess for Helm | Facade + Command | Kubernetes Python SDK | Helm handles templating; `upgrade --install` is atomic and idempotent |
| Single CSS file | Component-scoped styles | CSS Modules / Tailwind | KISS - 316 lines total; no build complexity |
| Background tasks | Command Pattern | Celery / Redis queue | No extra infrastructure; FastAPI built-in is sufficient |
| nginx:alpine placeholder | Prototype Pattern | Real MedusaJS images | Architecture identical; real images add setup complexity |
| Max 5 stores | Circuit Breaker (soft) | Per-user auth + quotas | No auth system; global limit is simplest guardrail |
| Flat audit log | Event Sourcing (light) | Structured event store | In-memory list is simplest; upgradeable to DB later |
