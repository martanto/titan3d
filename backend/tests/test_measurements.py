"""Discharge lines and measuring points, calculated from saved states."""

import csv
from dataclasses import replace

import numpy as np
import pytest

from titan3d.core.grid import Grid
from titan3d.core.params import FlowModel, FlowParams, PileSource
from titan3d.core.scenario import Scenario, run_scenario
from titan3d.core.measurements import (
    Recorder,
    Measurements,
    DischargePlane,
    MeasuringPoint,
    write_measurements_csv,
)


def test_weights_cover_exactly_the_part_of_the_line_inside_the_cells():
    cells = Grid(np.zeros((4, 6)), 1.0, 0.5, 0.5).cell_bounds()
    for ends, inside in (
        ((0, 2, 6, 2), 1.0),  # along a cell edge: counted once
        ((1.5, 0, 1.5, 4), 1.0),
        ((0.3, 0.2, 5.1, 3.7), 1.0),
        ((-6, 1.5, 6, 1.5), 0.5),
        ((0, 9, 6, 9), 0.0),
    ):
        weights = DischargePlane("line", *ends).weights(cells)
        assert weights.sum() == pytest.approx(inside)
        assert np.all(weights >= 0)


def test_uniform_flow_has_the_analytic_discharge_on_any_mesh(out_path):
    folder = out_path("discharge-csv")
    folder.mkdir(exist_ok=True)
    coarse = Grid(np.zeros((2, 2)), 2.0, 1.0, 1.0).cell_bounds()
    fine = Grid(np.zeros((4, 4)), 1.0, 0.5, 0.5).cell_bounds()
    setup = Measurements(
        (
            DischargePlane("south-flow", 0, 1.3, 4, 1.3),
            DischargePlane("reversed", 4, 1.3, 0, 1.3),
            DischargePlane("diagonal", 0, 0, 4, 4),
        ),
        (MeasuringPoint("wet", 1.2, 1.2), MeasuringPoint("outside", 9, 9)),
    )
    recorder = Recorder(setup)
    # Depth 2 m moving south at 3 m/s; the mesh changes between the states.
    for t, cells in ((0.0, coarse), (1.0, fine), (3.0, coarse)):
        h = np.full(len(cells), 2.0)
        recorder.record(t, cells, h, 0 * h, -6.0 * np.ones_like(h), 1e-3)
    result = recorder.result()
    assert result is not None
    south, reverse, diagonal = result["planes"]
    assert south["rate_m3_s"] == pytest.approx([24, 24, 24])
    assert south["volume_m3"] == pytest.approx([0, 24, 72])
    assert reverse["total_m3"] == pytest.approx(-72)
    assert diagonal["total_m3"] == pytest.approx(72)
    wet, outside = result["points"]
    assert (wet["max_depth_m"], wet["max_speed_m_s"], wet["arrival_s"]) == (2, 3, 0)
    assert (outside["max_depth_m"], outside["arrival_s"]) == (0, None)
    write_measurements_csv(folder / "m.csv", result)
    rows = list(csv.reader((folder / "m.csv").open(encoding="utf-8-sig")))
    assert rows[0][:3] == ["time_s", "rate_m3_s south-flow", "volume_m3 south-flow"]
    assert len(rows) == 4 and {len(r) for r in rows} == {11}


def test_python_engine_discharge_matches_the_volume_that_crossed(out_path):
    folder = out_path("discharge-python")
    dx = 5.0
    x = (np.arange(100) + 0.5) * dx
    grid = Grid(np.tile(-0.5 * x, (50, 1)), dx, x[0], x[0])
    s = Scenario(
        grid,
        FlowParams(phi_bed_deg=15, phi_int_deg=30),
        [PileSource(120, 125, 10, 40)],
        t_end=10,
        output_every=0.5,
        # East is to the right when walking north.
        measurements=Measurements((DischargePlane("east", 200, 0, 200, 250),)),
    )
    # The error falls in proportion to the cell size: 5 % here, 1 % with 1.25 m cells.
    for amr in (False, True):
        out = folder / str(amr)
        r = run_scenario(replace(s, params=replace(s.params, amr=amr)), out)
        h, _ = r.load_frame(len(r.stats) - 1)
        crossed = h[:, x > 200].sum() * dx**2
        assert crossed > 1000
        assert r.measurements is not None
        assert r.measurements["planes"][0]["total_m3"] == pytest.approx(
            crossed, rel=0.1
        )
    plain = run_scenario(replace(s, measurements=Measurements()), folder / "plain")
    assert plain.measurements is None
    with pytest.raises(ValueError, match="single-phase"):
        replace(s, params=FlowParams(model=FlowModel.PITMAN_LE))
