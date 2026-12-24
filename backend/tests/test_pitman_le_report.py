"""Checks for common-time benchmark screening and undefined relative errors."""

from pathlib import Path

import numpy as np
import pytest


@pytest.fixture
def report(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).parent))
    import pitman_le_report

    return pitman_le_report


def test_screening_history_tracks_breaches_and_undefined_frames(report):
    rows = []
    for t, runout, iou, speed in (
        (0, 0.05, 0.9, None),
        (1, 0.12, 0.65, 0.25),
        (2, 0.08, 0.8, 0.15),
        (3, None, 0.6, 0.3),
        (4, None, 0.5, 0.21),
    ):
        rows.append(
            {
                "t": t,
                "runout_relative_error": runout,
                "peak_solid_speed_relative_error": speed,
                "peak_fluid_speed_relative_error": speed,
                "sampled_maximum_footprint_iou": iou,
                "sampled_maximum_depth_normalized_rmse": 0.15,
                "mean_solid_fraction_mae": 0.02,
                "solid_fraction_mae": 0.02 if t < 3 else None,
            }
        )
    history = report.screening_history(rows)
    assert history["runout"]["first_breach_s"] == 1
    assert history["runout"]["first_undefined_s"] == 3
    assert history["runout"]["final_status"] == "undefined"
    assert history["runout"]["final_breach_start_s"] is None
    assert history["footprint"]["first_breach_s"] == 1
    assert history["footprint"]["final_breach_start_s"] == 3
    assert history["solid_speed"]["first_undefined_s"] == 0
    assert history["solid_speed"]["final_breach_start_s"] == 3
    assert history["depth"]["failed_frames"] == 0
    assert history["concentration"]["instantaneous_valid_frames"] == 3
    assert history["concentration"]["instantaneous_unavailable_frames"] == 2
    assert history["concentration"]["last_instantaneous_valid_s"] == 2


def test_normalized_depth_error_uses_reference_energy(report):
    ref = np.array([[2.0, 0.0]])
    cand = np.array([[1.0, 1.0]])
    result = report.depth_comparison(ref, cand, 20)
    assert result["footprint_iou"] == 0.5
    assert result["normalized_rmse"] == pytest.approx(np.sqrt(2) / 2)
    assert (
        report.depth_comparison(np.zeros_like(ref), cand, 20)["normalized_rmse"] is None
    )
    assert report.relative_error(0, 0) is None
    assert report.relative_error(12, 10) == pytest.approx(0.2)


def test_runout_budget_for_dry_reference_endpoint(report):
    dry = {"runout_m": 0.0, "area_m2": 0.0}
    wet = {"runout_m": 400.0, "area_m2": 100.0}
    assert report.runout_acceptance(dry, dry, 0.10)["pass"]
    assert not report.runout_acceptance(dry, dry, 0.11)["pass"]
    assert not report.runout_acceptance(dry, wet, 0.01)["pass"]
    assert not report.runout_acceptance(dry, dry, None)["pass"]
    assert report.runout_acceptance(wet, {"runout_m": 420.0, "area_m2": 200.0}, 0.25)[
        "pass"
    ]


def test_literal_hll_dry_neighbor_doubles_wave_increment(report):
    from pitman_le_face_audit import literal_wave_hll

    state = np.array([[1.4], [0.6], [0.0], [0.0], [0.0], [0.0]])
    zero = np.zeros_like(state)
    k = np.ones(1)
    cross = np.zeros(1)
    axis_m = np.zeros(1, dtype=int)
    gravity = np.full(1, 9.8)
    epsilon = 0.013
    sound = np.sqrt(gravity[0] * (1.4 + 0.6 / epsilon))
    args = (k, k, cross, cross, axis_m, gravity, gravity, epsilon, 1200 / 2700, 1e-3)
    forward = literal_wave_hll(state, zero, *args)
    backward = literal_wave_hll(zero, state, *args)
    np.testing.assert_allclose(forward[:2, 0], sound * state[:2, 0])
    np.testing.assert_allclose(backward[:2, 0], -sound * state[:2, 0])
