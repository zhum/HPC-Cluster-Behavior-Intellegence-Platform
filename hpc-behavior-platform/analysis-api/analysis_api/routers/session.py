from __future__ import annotations

import math

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException

from analysis_api.deps import get_clickhouse_client, get_session_store
from analysis_api.envelope import enforce_envelope
from analysis_api.schemas import SessionCreateResponse, SessionStatusResponse, TensorRequestModel
from analysis_api.session import SessionStore
from tensor_store.api import TensorRequest, get_tensor
from tensor_store.loader import list_metrics, list_nodes

router = APIRouter()


def _check_names_have_data(client, payload: TensorRequestModel) -> None:
    """Explicitly requested nodes/metrics with no rows in the window would become all-NaN rows."""
    missing_nodes = set(payload.nodes or []) - set(
        list_nodes(client, payload.start, payload.end, payload.nodes) if payload.nodes else []
    )
    missing_metrics = set(payload.metrics or []) - set(
        list_metrics(client, payload.start, payload.end, payload.metrics) if payload.metrics else []
    )
    if missing_nodes or missing_metrics:
        raise HTTPException(
            422, f"no data in window for nodes {sorted(missing_nodes)} / metrics {sorted(missing_metrics)}"
        )


def _materialize(session_store: SessionStore, session_id: str, payload: TensorRequestModel, client) -> None:
    """Runs via BackgroundTasks -- Starlette executes sync background
    callables in a threadpool, so this doesn't block the HTTP response;
    the client polls /session/{id}/status until it flips to ready/error.
    """
    try:
        # Refuse oversized requests before fetching: the tensor can be hundreds of GiB.
        n_timesteps = math.ceil((payload.end - payload.start).total_seconds() / payload.resolution_s)
        enforce_envelope(
            len(payload.nodes) if payload.nodes else 0,
            len(payload.metrics) if payload.metrics else 0,
            n_timesteps,
        )
        _check_names_have_data(client, payload)
        request = TensorRequest(
            start=payload.start,
            end=payload.end,
            resolution_s=payload.resolution_s,
            nodes=payload.nodes,
            metrics=payload.metrics,
        )
        bundle = get_tensor(request, client=client)
        enforce_envelope(len(bundle.nodes), len(bundle.metrics), bundle.X.shape[2])
        session_store.mark_ready(session_id, bundle)
        # "warms dr1": eagerly compute V so the first /inter/embedding call is warm too.
        session = session_store.get(session_id)
        if session is not None and session.pipeline is not None:
            session.pipeline.get_V()
    except HTTPException as e:
        session_store.mark_error(session_id, e.detail if isinstance(e.detail, str) else str(e.detail))
    except Exception as e:  # noqa: BLE001 -- surface any failure via session status, not a raised exception
        session_store.mark_error(session_id, str(e))


@router.post("/session/create", response_model=SessionCreateResponse)
def create_session(
    payload: TensorRequestModel,
    background_tasks: BackgroundTasks,
    session_store: SessionStore = Depends(get_session_store),
    client=Depends(get_clickhouse_client),
) -> SessionCreateResponse:
    session = session_store.create_pending()
    background_tasks.add_task(_materialize, session_store, session.session_id, payload, client)
    return SessionCreateResponse(session_id=session.session_id, status="pending")


@router.get("/session/{session_id}/status", response_model=SessionStatusResponse)
def session_status(
    session_id: str, session_store: SessionStore = Depends(get_session_store)
) -> SessionStatusResponse:
    session = session_store.get(session_id)
    if session is None:
        raise HTTPException(status_code=404, detail="session not found")

    resp = SessionStatusResponse(session_id=session_id, status=session.status, error=session.error)
    if session.bundle is not None:
        resp.n_nodes = len(session.bundle.nodes)
        resp.n_metrics = len(session.bundle.metrics)
        resp.n_timesteps = session.bundle.X.shape[2]
        resp.nodes = session.bundle.nodes
        resp.metrics = session.bundle.metrics
        resp.inactive_nodes = session.bundle.inactive_nodes
        resp.times = [str(t) for t in session.bundle.times]
    return resp
