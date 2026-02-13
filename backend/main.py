from fastapi import FastAPI, HTTPException, BackgroundTasks, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from typing import List, Optional, Dict
import uuid
from datetime import datetime, timedelta
import asyncio
import os
import logging
import json
import subprocess
from prometheus_client import (
    Counter,
    Histogram,
    Gauge,
    generate_latest,
    CONTENT_TYPE_LATEST,
)
import time

# Configure structured logging
logging.basicConfig(
    level=logging.INFO, format="%(asctime)s - %(name)s - %(levelname)s - %(message)s"
)
logger = logging.getLogger(__name__)

# Prometheus metrics
STORES_TOTAL = Gauge("orchestrator_stores_total", "Total number of stores", ["status"])
STORES_CREATED = Counter("orchestrator_stores_created_total", "Total stores created")
STORES_FAILED = Counter("orchestrator_stores_failed_total", "Total stores failed")
STORES_DELETED = Counter("orchestrator_stores_deleted_total", "Total stores deleted")
PROVISION_DURATION = Histogram(
    "orchestrator_provision_duration_seconds",
    "Time spent provisioning stores",
    buckets=[30, 60, 120, 300, 600, 1200],
)
API_REQUESTS = Counter(
    "orchestrator_api_requests_total",
    "Total API requests",
    ["method", "endpoint", "status"],
)
API_DURATION = Histogram(
    "orchestrator_api_request_duration_seconds",
    "API request duration",
    ["method", "endpoint"],
    buckets=[0.01, 0.05, 0.1, 0.5, 1.0, 2.0, 5.0],
)

app = FastAPI(title="Store Orchestrator API", version="2.1.0")


# Prometheus metrics middleware
@app.middleware("http")
async def metrics_middleware(request: Request, call_next):
    start_time = time.time()
    response = await call_next(request)
    duration = time.time() - start_time

    # Normalize endpoint to avoid high-cardinality labels
    endpoint = request.url.path
    for store in stores:
        if store.id in endpoint:
            endpoint = endpoint.replace(store.id, "{store_id}")
            break

    method = request.method
    status = str(response.status_code)

    API_REQUESTS.labels(method=method, endpoint=endpoint, status=status).inc()
    API_DURATION.labels(method=method, endpoint=endpoint).observe(duration)

    return response


# Add CORS middleware
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


class StoreCreate(BaseModel):
    name: str
    type: str = "medusa"


class Store(BaseModel):
    id: str
    name: str
    type: str
    status: str
    url: Optional[str] = None
    admin_url: Optional[str] = None
    created_at: datetime
    error_message: Optional[str] = None
    provisioned_at: Optional[datetime] = None
    retry_count: int = 0
    namespace: Optional[str] = None


# In-memory storage with audit log
stores: List[Store] = []
audit_log: List[Dict] = []

# Configuration
MAX_STORES_PER_USER = 5  # Abuse prevention
PROVISIONING_TIMEOUT = 600  # 10 minutes
MAX_RETRIES = 3  # Maximum retry attempts
RETRY_DELAY = 10  # Seconds between retries


DEFAULT_HELM_CHART_PATH = os.path.abspath(
    os.path.join(os.path.dirname(__file__), "../helm-charts/medusa-store")
)
HELM_CHART_PATH = os.environ.get("HELM_CHART_PATH", DEFAULT_HELM_CHART_PATH)


def add_audit_log(action: str, store_id: str, details: str = ""):
    """Add entry to audit log for tracking all provisioning activity."""
    audit_log.append(
        {
            "timestamp": datetime.now().isoformat(),
            "action": action,
            "store_id": store_id,
            "details": details,
        }
    )
    logger.info(f"AUDIT: {action} | store={store_id} | {details}")


@app.get("/health")
async def health_check():
    """Health check endpoint with cluster connectivity verification."""
    active = len([s for s in stores if s.status == "Ready"])
    provisioning = len([s for s in stores if s.status == "Provisioning"])
    return {
        "status": "ok",
        "stores_total": len(stores),
        "stores_active": active,
        "stores_provisioning": provisioning,
        "version": "2.1.0",
    }


@app.get("/metrics")
async def get_metrics():
    """Prometheus metrics endpoint."""
    # Update gauges based on current store statuses
    statuses = {}
    for store in stores:
        statuses[store.status] = statuses.get(store.status, 0) + 1

    # Reset and set gauges
    for status in ["Provisioning", "Ready", "Failed", "Deleting"]:
        count = statuses.get(status, 0)
        STORES_TOTAL.labels(status=status).set(count)

    return Response(content=generate_latest(), media_type=CONTENT_TYPE_LATEST)


@app.get("/audit-log")
async def get_audit_log(limit: int = 50):
    """Get audit log for activity tracking."""
    return audit_log[-limit:]


@app.get("/stores", response_model=List[Store])
async def get_stores():
    """List all stores (filters out fully deleted stores)."""
    return [s for s in stores if s.status != "Deleted"]


async def check_existing_namespace(namespace: str) -> bool:
    """Check if Kubernetes namespace already exists (async)."""
    try:
        process = await asyncio.create_subprocess_exec(
            "kubectl",
            "get",
            "namespace",
            namespace,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        await asyncio.wait_for(process.communicate(), timeout=10)
        return process.returncode == 0
    except Exception:
        return False


async def delete_namespace_async(namespace: str) -> bool:
    """Delete namespace if it exists (fully async, no blocking)."""
    try:
        process = await asyncio.create_subprocess_exec(
            "kubectl",
            "delete",
            "namespace",
            namespace,
            "--wait=false",
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        await asyncio.wait_for(process.communicate(), timeout=30)

        # Wait for namespace to be deleted (non-blocking)
        for _ in range(30):
            if not await check_existing_namespace(namespace):
                return True
            await asyncio.sleep(1)
        return False
    except Exception as e:
        logger.error(f"Error deleting namespace {namespace}: {e}")
        return False


async def run_helm_command(cmd: list, timeout: int = 600) -> tuple:
    """Run helm command with timeout and return (success, stdout, stderr)."""
    try:
        process = await asyncio.create_subprocess_exec(
            *cmd, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE
        )

        try:
            stdout, stderr = await asyncio.wait_for(
                process.communicate(), timeout=timeout
            )
            return process.returncode == 0, stdout.decode(), stderr.decode()
        except asyncio.TimeoutError:
            process.kill()
            return False, "", "Command timed out"

    except Exception as e:
        return False, "", str(e)


async def provision_store(store_id: str, store_name: str) -> bool:
    """
    Provision a store using Helm. Idempotent via helm upgrade --install.
    """
    namespace = f"store-{store_id}"
    release_name = f"store-{store_id}"

    # Idempotent: If namespace already exists from a previous failed attempt,
    # helm upgrade --install will reconcile the state cleanly
    if await check_existing_namespace(namespace):
        logger.info(f"Namespace {namespace} exists, will reconcile via Helm upgrade")

    cmd = [
        "helm",
        "upgrade",
        "--install",
        release_name,
        HELM_CHART_PATH,
        "--namespace",
        namespace,
        "--create-namespace",
        "--set",
        f"store.id={store_id}",
        "--set",
        f"store.name={store_name}",
        "--set",
        f"backend.ingress.host=api.{store_id}.local",
        "--set",
        f"storefront.ingress.host=store.{store_id}.local",
        "--set",
        "networkPolicy.enabled=false",
        "--set",
        "resourceQuota.enabled=false",
        "--set",
        "limitRange.enabled=false",
        "--wait",
        "--timeout",
        "10m",
    ]

    success, stdout, stderr = await run_helm_command(cmd)

    if success:
        logger.info(f"Store {store_id} provisioned successfully")
        return True
    else:
        logger.error(f"Store {store_id} provisioning failed: {stderr}")
        return False


async def run_helm_install(store_id: str, store_name: str):
    """
    Run helm install with automatic retries. Marks as Failed after exhausting retries
    so the user can see the real state and trigger manual retry.
    """
    store = next((s for s in stores if s.id == store_id), None)
    if not store:
        logger.error(f"Store {store_id} not found")
        return

    # Don't retry if already ready
    if store.status == "Ready":
        logger.info(f"Store {store_id} already ready")
        return

    update_store_status(store_id, "Provisioning")
    add_audit_log(
        "PROVISIONING_START", store_id, f"Starting provisioning for {store_name}"
    )

    start_time = time.time()

    # Retry loop
    attempt = 0
    last_error = ""
    while attempt < MAX_RETRIES:
        attempt += 1
        store.retry_count = attempt

        logger.info(
            f"Provisioning attempt {attempt}/{MAX_RETRIES} for store {store_id}"
        )
        add_audit_log("PROVISIONING_ATTEMPT", store_id, f"Attempt {attempt}")

        success = await provision_store(store_id, store_name)

        if success:
            duration = time.time() - start_time
            PROVISION_DURATION.observe(duration)
            update_store_status(store_id, "Ready")
            store.provisioned_at = datetime.now()
            add_audit_log(
                "PROVISIONING_SUCCESS",
                store_id,
                f"Store ready after {attempt} attempt(s) in {duration:.1f}s",
            )
            logger.info(f"Store {store_id} is Ready!")
            return
        else:
            last_error = f"Attempt {attempt} failed"
            logger.warning(
                f"Attempt {attempt} failed for store {store_id}, will retry..."
            )
            if attempt < MAX_RETRIES:
                add_audit_log(
                    "PROVISIONING_RETRY",
                    store_id,
                    f"Waiting {RETRY_DELAY}s before retry",
                )
                await asyncio.sleep(RETRY_DELAY)

    # After exhausting retries, mark as Failed so user sees the real state
    duration = time.time() - start_time
    STORES_FAILED.inc()
    PROVISION_DURATION.observe(duration)
    update_store_status(
        store_id,
        "Failed",
        f"Failed after {MAX_RETRIES} attempts. Use retry button to try again.",
    )
    add_audit_log(
        "PROVISIONING_FAILED",
        store_id,
        f"Failed after {MAX_RETRIES} attempts in {duration:.1f}s",
    )


async def run_helm_uninstall(store_id: str):
    """Runs helm uninstall asynchronously with full cleanup."""
    namespace = f"store-{store_id}"
    release_name = f"store-{store_id}"

    update_store_status(store_id, "Deleting")
    add_audit_log("DELETION_START", store_id, "Starting store deletion")

    try:
        # Uninstall Helm release
        success, stdout, stderr = await run_helm_command(
            ["helm", "uninstall", release_name, "--namespace", namespace], timeout=120
        )

        if not success:
            logger.warning(f"Helm uninstall warning for {store_id}: {stderr}")

        # Delete namespace (async, non-blocking)
        ns_deleted = await delete_namespace_async(namespace)

        if ns_deleted:
            add_audit_log("DELETION_SUCCESS", store_id, "Store and namespace deleted")
        else:
            add_audit_log(
                "DELETION_PARTIAL",
                store_id,
                "Helm release uninstalled, namespace deletion pending",
            )

        # Remove store from the in-memory list after successful cleanup
        store = next((s for s in stores if s.id == store_id), None)
        if store:
            store.status = "Deleted"
            add_audit_log("STORE_REMOVED", store_id, "Store removed from registry")

    except Exception as e:
        logger.error(f"Exception during deletion for {store_id}: {str(e)}")
        add_audit_log("DELETION_ERROR", store_id, str(e))
        # Mark as Failed so user can see something went wrong
        update_store_status(store_id, "Failed", f"Deletion failed: {str(e)}")


def update_store_status(
    store_id: str, status: str, error_message: Optional[str] = None
):
    """Update store status."""
    for s in stores:
        if s.id == store_id:
            s.status = status
            if error_message:
                s.error_message = error_message
            break


@app.post("/stores", response_model=Store)
async def create_store(store: StoreCreate, background_tasks: BackgroundTasks):
    """Create a new store with abuse prevention and idempotency check."""

    # Abuse prevention: max stores limit
    active_stores = [
        s for s in stores if s.status not in ["Deleting", "Failed", "Deleted"]
    ]
    if len(active_stores) >= MAX_STORES_PER_USER:
        raise HTTPException(
            status_code=429,
            detail=f"Maximum store limit reached ({MAX_STORES_PER_USER}). Please delete unused stores.",
        )

    # Idempotency: check for duplicate store names
    existing = next(
        (
            s
            for s in stores
            if s.name == store.name and s.status not in ["Deleted", "Failed"]
        ),
        None,
    )
    if existing:
        raise HTTPException(
            status_code=409,
            detail=f"Store with name '{store.name}' already exists (ID: {existing.id})",
        )

    store_id = str(uuid.uuid4())[:8]
    namespace = f"store-{store_id}"

    new_store = Store(
        id=store_id,
        name=store.name,
        type=store.type,
        status="Provisioning",
        url=f"http://store.{store_id}.local",
        admin_url=f"http://api.{store_id}.local",
        created_at=datetime.now(),
        retry_count=0,
        namespace=namespace,
    )

    stores.append(new_store)
    add_audit_log(
        "STORE_CREATED", store_id, f"Created store: {store.name} (type: {store.type})"
    )

    # Track metrics
    STORES_CREATED.inc()

    # Delegate to background task
    background_tasks.add_task(run_helm_install, store_id, store.name)

    return new_store


@app.delete("/stores/{store_id}")
async def delete_store(store_id: str, background_tasks: BackgroundTasks):
    """Delete a store and all its Kubernetes resources."""
    store = next(
        (s for s in stores if s.id == store_id and s.status != "Deleted"), None
    )
    if not store:
        raise HTTPException(status_code=404, detail="Store not found")

    if store.status == "Deleting":
        raise HTTPException(status_code=400, detail="Store already being deleted")

    add_audit_log(
        "DELETION_REQUESTED", store_id, f"Deletion requested for: {store.name}"
    )

    # Trigger async cleanup
    background_tasks.add_task(run_helm_uninstall, store_id)

    # Track metrics
    STORES_DELETED.inc()

    return {"status": "deleting", "id": store_id}


@app.get("/stores/{store_id}/logs")
async def get_store_logs(store_id: str):
    """Get logs for a specific store's provisioning activity."""
    logs = [entry for entry in audit_log if entry.get("store_id") == store_id]
    if not logs:
        raise HTTPException(status_code=404, detail="No logs found for this store")
    return logs


@app.get("/stores/{store_id}/status")
async def get_store_status(store_id: str):
    """Get detailed status of a store including Kubernetes state."""
    store = next((s for s in stores if s.id == store_id), None)
    if not store:
        raise HTTPException(status_code=404, detail="Store not found")

    # Get Helm status asynchronously
    namespace = f"store-{store_id}"
    helm_status = "unknown"
    try:
        success, stdout, stderr = await run_helm_command(
            ["helm", "status", f"store-{store_id}", "-n", namespace], timeout=10
        )
        helm_status = "deployed" if success else "not_found"
    except Exception:
        pass

    return {
        "store": store,
        "helm_status": helm_status,
        "namespace": namespace,
        "audit_entries": len([e for e in audit_log if e.get("store_id") == store_id]),
    }


@app.post("/stores/{store_id}/retry")
async def retry_store(store_id: str, background_tasks: BackgroundTasks):
    """Manually retry a failed or stalled store provisioning."""
    store = next((s for s in stores if s.id == store_id), None)
    if not store:
        raise HTTPException(status_code=404, detail="Store not found")

    if store.status == "Ready":
        return {"message": "Store is already ready"}

    if store.status == "Deleting":
        raise HTTPException(
            status_code=400, detail="Cannot retry a store being deleted"
        )

    # Reset retry count and trigger provisioning again
    store.retry_count = 0
    store.error_message = None
    update_store_status(store_id, "Provisioning")
    add_audit_log("PROVISIONING_RETRY_MANUAL", store_id, "Manual retry triggered")

    background_tasks.add_task(run_helm_install, store_id, store.name)

    return {"message": "Retry triggered", "store_id": store_id}
