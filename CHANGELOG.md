# Changelog

All notable changes to this project are recorded here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the project uses
[Semantic Versioning](https://semver.org/) (pre-1.0: minor versions may change behaviour).

The platform has a single version. It is set in every `pyproject.toml`
(`tensor-store`, `analysis-core`, `analysis-api`, `alerting`, `evaluation`) and in
`behavior-ui/package.json` + `package-lock.json`; bump them together. The API reports its
version in `/openapi.json`.

## 0.2.0 - 2026-12-01

### Added
- `ZResult.excluded_nodes` / API `excluded_nodes`: nodes that are mostly null for a metric
  (>= 50%) are left out of that metric's analysis and reported, instead of zeroing the whole cluster.
- `ZResult.whole_series_baseline` / API `whole_series_baseline`: metrics whose default baseline
  fell back to the whole series (no quiet window), so a dampened z-score is visible to the caller.
- `/openapi.json` now reports the package version.

### Changed
- **Stricter request validation (now 422 instead of a 500 or a silently wrong result):**
  - `/intra/zscores`, `/intra/baseline`, `/raw/series`: unknown or empty nodes/metrics; brushed
    baseline windows under 32 samples or outside the series; bad time ranges and `max_points < 1`.
  - `/inter/*`: `n_neighbors >= 2`, `0 <= min_dist <= 1`, `k >= 1` and `k <=` node count,
    `n_init >= 1`, `smoothing_w` between 1 and the series length, non-empty and known `metrics`
    on `/inter/cluster_means` (unknown metrics were silently skipped before).
  - `/session/create`: `resolution_s >= 1`, `end > start`, consistent timezones, no empty
    `nodes`/`metrics` list.
  - `/analyses`: bounded `user_id` (128), `name` (200), `analysis_id` (64) and `state` (256 KiB);
    empty `user_id` rejected on GET/DELETE.
- `/session/create` checks the analysis envelope from the request before fetching data; explicitly
  requested nodes/metrics with no data in the window now fail the session instead of becoming
  all-NaN rows. A node that is down for the whole window counts as having no data.
- The default baseline no longer accepts a quiet window shorter than mrDMD's finest window (32
  samples); tiling a shorter one injected a fake tone into the baseline spectrum. It falls back to
  the whole series, which is reported via `whole_series_baseline`.

### Fixed
- Baseline and series were compared over different lengths when a null gap shortened the mrDMD segment.
- `/session/create` tried to allocate the full tensor (hundreds of GiB for a long, fine-grained
  window) before checking the envelope.
- `save_analysis` relied on an `assert` that disappears under `python -O`.

### Known issues
- Saved analyses have no authentication: `user_id` is a plain identifier, so anyone who knows it can
  list, read and delete that user's analyses.
- The UI does not yet display `excluded_nodes` / `whole_series_baseline`.

## 0.1.0 - 2026-10-30

Reconstructed from git history; there were no tagged releases before 0.2.0.

### Added
- Phases 1-2: telemetry stack and `tensor-store` (ClickHouse loader, gridding, null segments, disk cache).
- Phase 3: inter-cluster analysis (MulTiDR: PCA over time + UMAP, k-means, ccPCA explanation).
- Phase 4: intra-cluster analysis (mrDMD with frequency isolation, IQR baselines, z-scores).
- Phase 5: analysis API with a Redis stage cache.
- Phase 6: UI with four coordinated views (time domain, node similarity, metric reading, node behavior).
- Phase 7: validation and evaluation (DR ablation, quality benchmark, fault injection).
- Phase 8 (beyond the paper): incremental refresh, alerting and webhooks, HA infrastructure and
  retention tiering, multi-user saved analyses, gated research-track contrastive embeddings.
- Redpanda -> ClickHouse sink and mapping of all platform metrics; `INSTALL.md`; real-hardware and
  OCI GPU cluster test plan.

### Fixed
- mrDMD `LinAlgError` on rank-deficient windows.
- Intra z-scores calibrated for common-mode window noise; fault-injection gate on seeds 0-9 with a
  false-positive bound.
- analysis-api builds its ClickHouse client at startup, not at import.
