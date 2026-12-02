from __future__ import annotations

import json
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator, model_validator


class TensorRequestModel(BaseModel):
    start: datetime
    end: datetime
    resolution_s: int = Field(ge=1)
    nodes: list[str] | None = Field(None, min_length=1)  # None = all; [] would collide with None in the cache key
    metrics: list[str] | None = Field(None, min_length=1)

    @model_validator(mode="after")
    def _check_window(self):
        if (self.start.tzinfo is None) != (self.end.tzinfo is None):
            raise ValueError("start and end must both be tz-aware or both naive")
        if self.start.tzinfo is not None and self.start.utcoffset() != self.end.utcoffset():
            raise ValueError("start and end must use the same UTC offset")
        if self.end <= self.start:
            raise ValueError("end must be after start")
        return self


class SessionCreateResponse(BaseModel):
    session_id: str
    status: Literal["pending", "ready", "error"]


class SessionStatusResponse(BaseModel):
    session_id: str
    status: Literal["pending", "ready", "error"]
    error: str | None = None
    n_nodes: int | None = None
    n_metrics: int | None = None
    n_timesteps: int | None = None
    nodes: list[str] | None = None
    metrics: list[str] | None = None
    inactive_nodes: list[str] | None = None
    times: list[str] | None = None


class UmapParams(BaseModel):
    n_neighbors: int = Field(15, ge=2)  # UMAP needs > 1; dr2_umap clamps to N-1
    min_dist: float = Field(0.1, ge=0.0, le=1.0)  # UMAP rejects min_dist > spread (1.0)
    random_state: int = Field(42, ge=0, lt=2**32)


class EmbeddingRequest(UmapParams):
    session_id: str


class EmbeddingResponse(BaseModel):
    E: list[list[float]]
    inactive_flags: list[bool]
    cache_key: str
    timings_ms: dict[str, float]


class ClustersRequest(UmapParams):
    session_id: str
    k: int = Field(4, ge=1)
    n_init: int = Field(10, ge=1)


class ClustersResponse(BaseModel):
    labels: list[int]
    centroids: list[list[float]]
    quality_metrics: dict[str, float]
    cache_key: str
    timings_ms: dict[str, float]


class ExplainRequest(UmapParams):
    session_id: str
    k: int = Field(4, ge=1)
    n_init: int = Field(10, ge=1)


class ExplainResult(BaseModel):
    cluster: int
    weights: list[float]
    ranked_metrics: list[str]
    alpha: float


class ExplainResponse(BaseModel):
    results: list[ExplainResult]
    cache_key: str
    timings_ms: dict[str, float]


class TimeDomainRequest(UmapParams):
    session_id: str
    k: int = Field(4, ge=1)
    n_init: int = Field(10, ge=1)


class NullSegment(BaseModel):
    node_id: str
    seg_start: str
    seg_end: str


class TimeDomainResponse(BaseModel):
    clusters: dict[str, list[NullSegment]]
    cache_key: str
    timings_ms: dict[str, float]


class ClusterMeansRequest(UmapParams):
    session_id: str
    k: int = Field(4, ge=1)
    n_init: int = Field(10, ge=1)
    metrics: list[str] = Field(min_length=1)
    smoothing_w: int = Field(1, ge=1)


class ClusterMeansResponse(BaseModel):
    times: list[str]
    polylines: dict[str, dict[str, list[float]]]  # cluster_id(str) -> metric -> values
    cache_key: str
    timings_ms: dict[str, float]


class ZScoresRequest(BaseModel):
    session_id: str
    node_ids: list[str]
    metrics: list[str]
    band: Literal["5m", "30m", "2h", "24h", "7d"]
    baseline: dict[str, tuple[int, int]] | None = None


class ZScoresResponse(BaseModel):
    z: list[list[float]]
    metrics: list[str]
    node_ids: list[str]
    baseline_windows: dict[str, tuple[int, int]]
    band: str
    segment_used: dict[str, tuple[int, int]]
    degenerate_metrics: list[str]
    whole_series_baseline: list[str] = []  # default baseline fell back to the whole series
    excluded_nodes: dict[str, list[str]] = {}  # metric -> node ids too null to analyse (z=0)
    cache_key: str
    timings_ms: dict[str, float]


class BaselineRequest(BaseModel):
    session_id: str
    metric: str
    node_ids: list[str]


class BaselineResponse(BaseModel):
    window: tuple[int, int]
    iqr: tuple[float, float]
    cache_key: str
    timings_ms: dict[str, float]


class RawSeriesRequest(BaseModel):
    session_id: str
    node_ids: list[str]
    metrics: list[str]
    t0: int
    t1: int
    max_points: int = 2000


class RawSeriesResponse(BaseModel):
    times: list[str]
    series: dict[str, dict[str, list[float]]]  # node_id -> metric -> values
    cache_key: str
    timings_ms: dict[str, float]


class JobsOverlayRequest(BaseModel):
    session_id: str
    node_ids: list[str]


class JobInterval(BaseModel):
    job_id: str
    user: str
    partition: str
    node_id: str
    state: str
    start: str
    end: str | None


class JobsOverlayResponse(BaseModel):
    intervals: list[JobInterval]
    unmapped_nodes: list[str]
    cache_key: str
    timings_ms: dict[str, float]


MAX_STATE_BYTES = 256 * 1024  # saved as one string column, re-written in full on every update/delete


class SaveAnalysisRequest(BaseModel):
    user_id: str = Field(min_length=1, max_length=128)
    name: str = Field(min_length=1, max_length=200)
    state: dict[str, Any]  # opaque: behavior-ui's Zustand store shape
    analysis_id: str | None = Field(None, max_length=64)  # None = create new; else update (must be owned by user_id)

    @field_validator("state")
    @classmethod
    def _state_size(cls, v: dict[str, Any]) -> dict[str, Any]:
        if len(json.dumps(v)) > MAX_STATE_BYTES:
            raise ValueError(f"state exceeds {MAX_STATE_BYTES} bytes")
        return v


class SavedAnalysisSummary(BaseModel):
    id: str
    user_id: str
    name: str
    updated_at: str


class SavedAnalysisDetail(SavedAnalysisSummary):
    state: dict[str, Any]


class ListAnalysesResponse(BaseModel):
    analyses: list[SavedAnalysisSummary]
