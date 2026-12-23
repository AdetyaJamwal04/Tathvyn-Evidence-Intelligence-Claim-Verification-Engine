"""Runtime Model Registry, Single-Flight Loader Locks, and Concurrency Guard."""

from __future__ import annotations

import asyncio
import threading
import time
from enum import StrEnum
from typing import Any
from weakref import WeakKeyDictionary

from pydantic import BaseModel, Field


class ModelStatus(StrEnum):
    """Lifecycle status of an ML model adapter."""

    UNINITIALIZED = "UNINITIALIZED"
    LOADING = "LOADING"
    READY = "READY"
    DEGRADED = "DEGRADED"
    UNAVAILABLE = "UNAVAILABLE"


class ModelRuntimeEntry(BaseModel):
    """Manifest metadata describing an active or attempted local ML model."""

    key: str
    role: str
    adapter_name: str
    model_id: str
    device: str
    max_length: int | None = None
    activation: str = "softmax"
    label_map: dict[int, str] = Field(default_factory=dict)
    status: ModelStatus = ModelStatus.UNINITIALIZED
    last_error: str | None = None
    retry_after_ts: float = 0.0


_REGISTRY_LOCK = threading.Lock()
_KEY_LOCKS: dict[str, threading.Lock] = {}
_INSTANCE_CACHE: dict[str, Any] = {}
_MANIFEST: dict[str, ModelRuntimeEntry] = {}
_CPU_SEMAPHORES: WeakKeyDictionary[asyncio.AbstractEventLoop, asyncio.Semaphore] = (
    WeakKeyDictionary()
)

DEFAULT_RETRY_BACKOFF_SECONDS = 30.0


def build_model_key(role: str, model_id: str, device: str) -> str:
    """Return canonical cache/registry key isolating distinct model IDs and devices."""
    return f"{role}:{model_id}:{device}"


def get_key_lock(key: str) -> threading.Lock:
    """Return a per-model-key single-flight threading lock."""
    with _REGISTRY_LOCK:
        lock = _KEY_LOCKS.get(key)
        if lock is None:
            lock = threading.Lock()
            _KEY_LOCKS[key] = lock
        return lock


def get_cached_instance(key: str) -> Any | None:
    """Return cached loaded model object for key if present."""
    with _REGISTRY_LOCK:
        return _INSTANCE_CACHE.get(key)


def set_cached_instance(key: str, instance: Any, entry: ModelRuntimeEntry) -> None:
    """Register loaded model instance and READY manifest entry."""
    with _REGISTRY_LOCK:
        _INSTANCE_CACHE[key] = instance
        _MANIFEST[key] = entry


def record_model_entry(entry: ModelRuntimeEntry) -> None:
    """Record or update manifest status entry."""
    with _REGISTRY_LOCK:
        _MANIFEST[entry.key] = entry


def can_attempt_load(key: str) -> bool:
    """Return True if key is not within a transient retry backoff window."""
    with _REGISTRY_LOCK:
        entry = _MANIFEST.get(key)
        if entry is None:
            return True
        if entry.status in (ModelStatus.DEGRADED, ModelStatus.UNAVAILABLE):
            return time.time() >= entry.retry_after_ts
        return True


def expire_retry_backoff(key: str) -> None:
    """Clear retry backoff timer for a model key (primarily for testing recovery)."""
    with _REGISTRY_LOCK:
        entry = _MANIFEST.get(key)
        if entry is not None:
            entry.retry_after_ts = 0.0


def get_model_runtime_manifest() -> dict[str, ModelRuntimeEntry]:
    """Return snapshot of all registered runtime model manifest entries."""
    with _REGISTRY_LOCK:
        return {k: v.model_copy(deep=True) for k, v in _MANIFEST.items()}


def get_cpu_inference_semaphore() -> asyncio.Semaphore:
    """Return event-loop-bound semaphore capping concurrent CPU transformer forward passes."""
    loop = asyncio.get_running_loop()
    sem = _CPU_SEMAPHORES.get(loop)
    if sem is None:
        sem = asyncio.Semaphore(1)
        _CPU_SEMAPHORES[loop] = sem
    return sem


def reset_model_runtime_state() -> None:
    """Reset in-memory model instances and manifest state (used in isolated unit tests)."""
    with _REGISTRY_LOCK:
        _INSTANCE_CACHE.clear()
        _MANIFEST.clear()
        _KEY_LOCKS.clear()
