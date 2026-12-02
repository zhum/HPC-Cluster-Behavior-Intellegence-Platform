from __future__ import annotations

import time

import pytest


def _wait_ready(client, session_id, timeout=10.0):
    t0 = time.perf_counter()
    while time.perf_counter() - t0 < timeout:
        resp = client.get(f"/session/{session_id}/status")
        assert resp.status_code == 200
        if resp.json()["status"] != "pending":
            return resp.json()
        time.sleep(0.05)
    raise TimeoutError("session never left pending")


def test_session_create_and_status_flow(app_client, synthetic_client):
    _, start, end, resolution_s = synthetic_client
    resp = app_client.post(
        "/session/create",
        json={"start": start.isoformat(), "end": end.isoformat(), "resolution_s": resolution_s},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "pending"
    session_id = body["session_id"]

    status = _wait_ready(app_client, session_id)
    assert status["status"] == "ready"
    assert status["n_nodes"] == 12
    assert status["n_metrics"] == 6
    assert status["n_timesteps"] == 40


def test_session_status_404_for_unknown_id(app_client):
    resp = app_client.get("/session/does-not-exist/status")
    assert resp.status_code == 404


def test_session_create_rejects_oversized_envelope(app_client, synthetic_client):
    _, start, end, resolution_s = synthetic_client
    resp = app_client.post(
        "/session/create",
        json={
            "start": start.isoformat(),
            "end": end.isoformat(),
            "resolution_s": resolution_s,
            "nodes": [f"node-{i:04d}" for i in range(2001)],  # exceeds envelope N<=2000
        },
    )
    session_id = resp.json()["session_id"]
    status = _wait_ready(app_client, session_id)
    assert status["status"] == "error"
    assert "exceeds envelope" in status["error"]


def _body(synthetic_client, **override):
    _, start, end, resolution_s = synthetic_client
    return {"start": start.isoformat(), "end": end.isoformat(), "resolution_s": resolution_s, **override}


@pytest.mark.parametrize(
    "override",
    [
        {"resolution_s": 0},
        {"resolution_s": -60},
        {"end": "2025-01-01T00:00:00"},  # before start
        {"end": "2026-01-01T00:00:00"},  # equal to start
        {"end": "2026-01-01T00:40:00Z"},  # tz-aware end with a naive start
        {"nodes": []},
        {"metrics": []},
    ],
)
def test_session_create_rejects_invalid_request(app_client, synthetic_client, override):
    resp = app_client.post("/session/create", json=_body(synthetic_client, **override))
    assert resp.status_code == 422


def test_session_envelope_checked_before_fetching_data(app_client, synthetic_client):
    # 10 years at 1s would be ~3e8 timesteps: must be refused up front, not after allocating the tensor
    body = _body(synthetic_client, end="2036-01-01T00:00:00", resolution_s=1)
    status = _wait_ready(app_client, app_client.post("/session/create", json=body).json()["session_id"])
    assert status["status"] == "error"
    assert "exceeds envelope" in status["error"]


def test_session_unknown_node_is_an_error_not_an_all_nan_row(app_client, synthetic_client):
    body = _body(synthetic_client, nodes=["node-000", "no-such-node"])
    status = _wait_ready(app_client, app_client.post("/session/create", json=body).json()["session_id"])
    assert status["status"] == "error"
    assert "no-such-node" in status["error"]


def test_openapi_reports_package_version(app_client):
    from importlib.metadata import version

    assert app_client.get("/openapi.json").json()["info"]["version"] == version("analysis-api")
