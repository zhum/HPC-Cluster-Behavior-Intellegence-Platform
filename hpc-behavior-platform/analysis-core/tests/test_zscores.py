from __future__ import annotations

import numpy as np

from analysis_core.intra.zscores import compute_zscores


def _anomaly_fixture(rng):
    """20 nodes with a shared (phase-diverse) 70-sample oscillation ("2h" band
    at resolution_s=60) plus 2 nodes whose amplitude jumps 8x partway through
    the series -- the spec's required test scenario.
    """
    n_normal, n_anom = 20, 2
    N = n_normal + n_anom
    T = 480
    period_samples = 70
    t = np.arange(T)
    phases = rng.uniform(0, 2 * np.pi, N)

    S = np.zeros((N, T))
    for i in range(N):
        wave = np.sin(2 * np.pi * t / period_samples + phases[i])
        S[i, :240] = wave[:240]
        S[i, 240:] = wave[240:] * (8.0 if i >= n_normal else 1.0)
        S[i] += rng.normal(0, 0.05, T)
    return S, n_normal, n_anom


def test_zscores_flags_anomalous_nodes_in_right_band():
    rng = np.random.default_rng(0)
    S, n_normal, n_anom = _anomaly_fixture(rng)

    result = compute_zscores({"metric_x": S}, band="2h", resolution_s=60)
    z = result.z[:, 0]

    assert np.abs(z[:n_normal]).max() < 1.0
    assert np.all(np.abs(z[n_normal:]) > 3.0)
    assert result.degenerate_metrics == []


def test_zscores_silent_in_unrelated_bands():
    rng = np.random.default_rng(0)
    S, n_normal, n_anom = _anomaly_fixture(rng)

    for band in ["30m", "24h", "7d"]:
        result = compute_zscores({"metric_x": S}, band=band, resolution_s=60)
        # no injected signal in these bands -> a_B has zero spread -> flagged degenerate, z=0
        assert result.degenerate_metrics == ["metric_x"]
        assert np.all(result.z == 0)


def test_zscores_respects_user_supplied_baseline_window():
    rng = np.random.default_rng(0)
    S, n_normal, n_anom = _anomaly_fixture(rng)

    result = compute_zscores(
        {"metric_x": S}, band="2h", resolution_s=60, baseline_windows={"metric_x": (0, 200)}
    )
    assert result.baseline_windows["metric_x"] == slice(0, 200)
    z = result.z[:, 0]
    assert np.all(np.abs(z[n_normal:]) > 3.0)


def test_zresult_metrics_and_shape_multi_metric():
    rng = np.random.default_rng(1)
    S1, n_normal, n_anom = _anomaly_fixture(rng)
    S2 = rng.normal(size=S1.shape)  # unrelated second metric, no signal anywhere

    result = compute_zscores({"metric_a": S1, "metric_b": S2}, band="2h", resolution_s=60)
    assert result.metrics == ["metric_a", "metric_b"]
    assert result.z.shape == (S1.shape[0], 2)


def test_zscores_calibrated_on_homogeneous_no_fault_series():
    """Near-identical nodes, no fault: cross-node std(a_B) is tiny, so the
    window amplitude noise shared by all nodes used to shift every node to
    |z| ~ 4 on this seed. The common-mode term in the scale absorbs it.
    """
    rng = np.random.default_rng(7)
    N, T = 20, 480
    t = np.arange(T)
    phases = rng.uniform(0, 2 * np.pi, N)
    S = np.array([np.sin(2 * np.pi * t / 70 + phases[i]) + rng.normal(0, 0.05, T) for i in range(N)])

    result = compute_zscores({"metric_x": S}, band="2h", resolution_s=60, baseline_windows={"metric_x": (0, 240)})
    assert np.abs(result.z).max() < 3.0


def test_whole_series_baseline_fallback_is_reported():
    # 22 nodes: no timestep has every node inside the global IQR, so the default
    # baseline is the whole series (anomaly included). The caller must be told.
    S, _, _ = _anomaly_fixture(np.random.default_rng(0))
    result = compute_zscores({"metric_x": S}, band="2h", resolution_s=60)
    assert result.whole_series_baseline == ["metric_x"]
    brushed = compute_zscores(
        {"metric_x": S}, band="2h", resolution_s=60, baseline_windows={"metric_x": (0, 200)}
    )
    assert brushed.whole_series_baseline == []


def test_all_null_metric_is_degenerate():
    result = compute_zscores({"metric_x": np.full((5, 100), np.nan)}, band="2h", resolution_s=60)
    assert result.degenerate_metrics == ["metric_x"]
    assert np.all(result.z == 0)


def test_zscores_baseline_matches_series_segment_length(monkeypatch):
    from analysis_core.intra import zscores as zmod

    seen = []
    real = zmod.mrdmd_spectrum

    def spy(S, **kw):
        seen.append(S.shape[1])
        return real(S, **kw)

    monkeypatch.setattr(zmod, "mrdmd_spectrum", spy)
    S, _, _ = _anomaly_fixture(np.random.default_rng(0))
    S[3, 20:40] = np.nan  # gap > 3 samples: mrDMD runs on the common valid segment 40:480
    result = compute_zscores({"metric_x": S}, band="2h", resolution_s=60)
    seg = result.segment_used["metric_x"]
    assert seen[1] == seg.stop - seg.start  # baseline cut to the segment the series actually ran on


def test_zscores_excludes_down_node_instead_of_zeroing_the_cluster():
    S, n_normal, n_anom = _anomaly_fixture(np.random.default_rng(0))
    S = np.vstack([S, np.full((1, S.shape[1]), np.nan)])  # a node that was down all along
    result = compute_zscores({"metric_x": S}, band="2h", resolution_s=60)
    z = result.z[:, 0]
    assert result.degenerate_metrics == []
    assert result.excluded_nodes == {"metric_x": [S.shape[0] - 1]}
    assert z[-1] == 0
    assert np.all(np.abs(z[n_normal : n_normal + n_anom]) > 3.0)
