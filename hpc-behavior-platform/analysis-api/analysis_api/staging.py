"""Shared helper for the check-Redis / else-compute-and-store pattern used by
every endpoint that reports cache_key + timings_ms.
"""
from __future__ import annotations

import time
from typing import Any, Callable

import numpy as np
from fastapi import HTTPException

from analysis_api.cache import RedisStageCache, make_key
from analysis_api.session import Session, SessionStore


def require_ready_session(session_store: SessionStore, session_id: str) -> Session:
    session = session_store.get(session_id)
    if session is None:
        raise HTTPException(status_code=404, detail="session not found")
    if session.status == "pending":
        raise HTTPException(status_code=409, detail="session not ready yet; poll /session/{id}/status")
    if session.status == "error":
        raise HTTPException(status_code=409, detail=f"session failed: {session.error}")
    return session


def check_names(bundle, node_ids: list[str], metrics: list[str]) -> None:
    """422 on empty or unknown node/metric names instead of a 500 from list.index / KeyError."""
    if not node_ids or not metrics:
        raise HTTPException(422, "node_ids and metrics must not be empty")
    unknown_nodes = set(node_ids) - set(bundle.nodes)
    unknown_metrics = set(metrics) - set(bundle.metrics)
    if unknown_nodes or unknown_metrics:
        raise HTTPException(422, f"unknown nodes {sorted(unknown_nodes)} / metrics {sorted(unknown_metrics)}")


def run_staged(
    cache: RedisStageCache,
    stage: str,
    params: dict[str, Any],
    compute: Callable[[], tuple[dict[str, np.ndarray], dict[str, Any]]],
) -> tuple[dict[str, np.ndarray], dict[str, Any], str, float]:
    """compute() -> (arrays, meta). Returns (arrays, meta, cache_key, elapsed_ms)."""
    key = make_key(stage, params)
    t0 = time.perf_counter()

    cached = cache.get(key)
    if cached is not None:
        arrays, meta = cached
        return arrays, meta, key, (time.perf_counter() - t0) * 1000

    arrays, meta = compute()
    cache.put(key, arrays, meta)
    return arrays, meta, key, (time.perf_counter() - t0) * 1000
