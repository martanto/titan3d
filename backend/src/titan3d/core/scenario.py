"""Scenario runner: builds the solver, advances it, and writes frames to disk.

This module knows nothing about HTTP, databases or YAML; callers pass plain
dataclasses and receive progress through callbacks.
"""

import time
from pathlib import Path
from dataclasses import field, replace, dataclass
from collections.abc import Callable

import numpy as np

from titan3d.core.grid import Grid
from titan3d.core.stats import FrameStats, frame_stats
from titan3d.core.params import (
    State,
    Backend,
    FlowModel,
    FloatArray,
    FlowParams,
    FluxSource,
    PileSource,
    VentProfile,
    NativeTitan2DParams,
)
from titan3d.core.sources import reference_pile_state
from titan3d.core.numerics import velocity
from titan3d.core.pitman_le import PhaseState, PitmanLeSolver, phase_initial_state
from titan3d.core.measurements import Recorder, Measurements
from titan3d.core.titan2d_method import Titan2DScale
from titan3d.core.titan2d_method_solver import Titan2DMethodSolver
from titan3d.core.titan2d_method_adaptive import AdaptiveTitan2DMethodSolver


class RunCancelled(Exception):
    """Raised inside the run loop when cancellation is requested."""


@dataclass
class Scenario:
    """Everything needed to run one simulation on a prepared grid.

    Attributes:
        grid: Computational grid (bed, spacing, georeference).
        params: Material and numerical parameters.
        piles: Initial piles.
        flux_sources: Vent sources.
        t_end: Simulated duration [s].
        output_every: Output interval [s].
        native_titan2d: Optional original native-engine controls.
        native_region: Requested physical GIS region, independent of output spacing.
        measurements: Lines and points to measure in single-phase flow.
    """

    grid: Grid
    params: FlowParams
    piles: list[PileSource] = field(default_factory=list)
    flux_sources: list[FluxSource] = field(default_factory=list)
    t_end: float = 240.0
    output_every: float = 2.0
    native_titan2d: NativeTitan2DParams | None = None
    native_region: tuple[float, float, float, float] | None = None
    measurements: Measurements = field(default_factory=Measurements)

    def __post_init__(self) -> None:
        """Validate that the scenario releases material."""
        if not self.piles and not self.flux_sources:
            raise ValueError("A scenario needs at least one pile or flux source.")
        if self.t_end <= 0 or self.output_every <= 0:
            raise ValueError("t_end and output_every must be positive.")
        if self.native_titan2d is not None:
            p = self.params
            if (
                p.amr
                or any(f.profile != VentProfile.LINEAR_DECAY for f in self.flux_sources)
                or not p.curvature
            ):
                raise ValueError(
                    "Native Titan2D requires curvature and linearly decaying vents; it always uses its own adaptive mesh"
                )
            if p.model == FlowModel.PITMAN_LE:
                fractions = {s.solid_fraction for s in self.piles}
                if self.flux_sources or None in fractions or len(fractions) > 1:
                    raise ValueError(
                        "Two-phase flow in the original Titan2D needs piles with one common solid fraction, and no vents"
                    )
                if any(s.speed for s in self.piles):
                    raise ValueError(
                        "The original Titan2D cannot start a two-phase pile with a speed"
                    )
        if self.measurements and self.params.model != FlowModel.SINGLE_PHASE:
            raise ValueError("Measurements are for single-phase flow only")

    @property
    def reference_point(self) -> tuple[float, float]:
        """Point runout is measured from: the first pile, else the first vent."""
        src = self.piles[0] if self.piles else self.flux_sources[0]
        return src.x, src.y

    @property
    def n_frames(self) -> int:
        """Number of output frames including ``t = 0``."""
        ratio = self.t_end / self.output_every
        full = int(np.floor(ratio + 1e-9))
        return full + 1 + (0 if ratio - full < 1e-9 else 1)


@dataclass(frozen=True)
class Progress:
    """Snapshot reported to the progress callback.

    Attributes:
        sim_t: Simulated time [s].
        t_end: Target time [s].
        steps: Completed steps.
        elapsed_s: Wall-clock time so far [s].
        eta_s: Naive remaining-time estimate [s] (``None`` before any progress).
        frames: Frames written so far.
        latest: Statistics of the most recent frame.
    """

    sim_t: float
    t_end: float
    steps: int
    elapsed_s: float
    eta_s: float | None
    frames: int
    latest: FrameStats | None

    @property
    def fraction(self) -> float:
        """Completed fraction of simulated time."""
        return min(self.sim_t / self.t_end, 1.0) if self.t_end > 0 else 1.0


@dataclass
class RunResult:
    """Outcome of :func:`run_scenario`.

    Attributes:
        stats: Per-frame statistics.
        frames_dir: Directory of ``NNNN.npz`` frames (``h``, ``speed``; float32).
        h_max: Per-cell maximum depth [m]; native engine uses shared saved states.
        u_max: Per-cell maximum speed [m/s]; native engine uses shared saved states.
        initial_volume: Volume of the initial piles [m³].
        wall_time_s: Wall-clock duration [s].
        backend: Backend actually used.
    """

    stats: list[FrameStats]
    frames_dir: Path
    h_max: FloatArray
    u_max: FloatArray
    initial_volume: float
    wall_time_s: float
    backend: Backend | str
    phase_max: dict[str, FloatArray] = field(default_factory=dict)
    phase_mass_error: list[float] | None = None
    phase_diagnostics: dict[str, int | float] | None = None
    titan2d_method: dict[str, int | float | str] | None = None
    native_titan2d: dict[str, object] | None = None
    measurements: dict[str, object] | None = None

    def load_frame(self, k: int) -> tuple[FloatArray, FloatArray]:
        """Load frame ``k`` as ``(h, speed)``."""
        with np.load(self.frames_dir / f"{k:04d}.npz") as z:
            return z["h"], z["speed"]


def run_scenario(
    scenario: Scenario,
    out_dir: Path,
    on_progress: Callable[[Progress], None] | None = None,
    should_cancel: Callable[[], bool] | None = None,
    progress_interval_s: float = 2.0,
) -> RunResult:
    """Run a scenario, writing one compressed frame per output time.

    Args:
        scenario: The scenario to run.
        out_dir: Run directory; frames go to ``out_dir / "frames"``.
        on_progress: Called at most every ``progress_interval_s`` and at each frame.
        should_cancel: Polled every step; returning ``True`` raises :class:`RunCancelled`.
        progress_interval_s: Minimum wall-clock spacing of progress callbacks.

    Returns:
        The run result with statistics and per-cell maxima.
    """
    if scenario.native_titan2d is not None:
        raise ValueError(
            "Native Titan2D scenarios must run through the native engine worker"
        )
    frames_dir = out_dir / "frames"
    frames_dir.mkdir(parents=True, exist_ok=True)
    grid, p = scenario.grid, scenario.params
    x, y = grid.x, grid.y
    stats: list[FrameStats] = []
    t_start = time.perf_counter()
    last_report = -np.inf
    recorder = Recorder(scenario.measurements)
    cells = grid.cell_bounds() if scenario.measurements else np.empty((0, 4))
    dry_depth = p.h_dry

    def report(s: State | PhaseState, force: bool = False) -> None:
        nonlocal last_report
        now = time.perf_counter()
        if on_progress is None or (
            not force and now - last_report < progress_interval_s
        ):
            return
        last_report = now
        elapsed = now - t_start
        eta = elapsed / s.t * (scenario.t_end - s.t) if s.t > 0 else None
        on_progress(
            Progress(
                sim_t=s.t,
                t_end=scenario.t_end,
                steps=s.step,
                elapsed_s=elapsed,
                eta_s=eta,
                frames=len(stats),
                latest=stats[-1] if stats else None,
            )
        )

    def on_step(s: State | PhaseState) -> None:
        if should_cancel is not None and should_cancel():
            raise RunCancelled
        report(s)

    if p.model == FlowModel.PITMAN_LE:
        reference_profile = p.two_phase.reference_epsilon is not None
        phase_solver = PitmanLeSolver(
            grid,
            p,
            scenario.flux_sources,
            reference_normal_floor=not reference_profile,
            reference_face_cfl=reference_profile,
        )
        phase_state = phase_solver.initial_state(
            *phase_initial_state(
                grid,
                scenario.piles,
                p.precision.dtype,
                reference_quadrature=reference_profile,
            )
        )
        frames = phase_solver.run(
            phase_state,
            scenario.t_end,
            scenario.output_every,
            on_step,
            cache_reference_diagnostics=True,
        )
        v0 = float(phase_solver.initial_volume.sum())
        solver = phase_solver
    else:
        settings = p.titan2d_method
        scale = Titan2DScale.from_release(
            settings.length_m,
            settings.height_m,
            sum(s.volume for s in [*scenario.piles, *scenario.flux_sources]),
        )
        dry_depth = scale.dry_depth
        if p.amr:
            reference_solver = AdaptiveTitan2DMethodSolver(
                grid, p, scale, scenario.flux_sources, scenario.piles
            )
            first = reference_solver.start()
            v0 = reference_solver.cell_volume()
        else:
            reference_solver = Titan2DMethodSolver(
                grid, p, scale, scenario.flux_sources
            )
            h0, *momentum = reference_pile_state(grid, scenario.piles)
            v0 = reference_solver.volume(h0)
            first = reference_solver.initial_state(h0, np.stack(momentum))
        frames = reference_solver.run(
            first,
            scenario.t_end,
            scenario.output_every,
            on_step,
        )
        solver = reference_solver

    for s in frames:
        mixture = s.mixture(p.h_dry) if isinstance(s, PhaseState) else s
        speed = velocity(mixture.h, np.hypot(mixture.hu, mixture.hv), dry_depth)
        phase_fields = s.fields(p.h_dry) if isinstance(s, PhaseState) else {}
        if scenario.measurements:
            recorder.record(
                s.t,
                cells,
                mixture.h.ravel(),
                mixture.hu.ravel(),
                mixture.hv.ravel(),
                dry_depth,
            )
        np.savez_compressed(
            frames_dir / f"{len(stats):04d}.npz",
            allow_pickle=False,
            h=mixture.h.astype(np.float32),
            speed=speed.astype(np.float32),
            **{
                name: values.astype(np.float32) for name, values in phase_fields.items()
            },
        )
        st = frame_stats(
            mixture, grid.dx, x, y, scenario.reference_point, v0, dry_depth
        )
        if isinstance(s, PhaseState):
            assert isinstance(solver, PitmanLeSolver)
            phase_volume = solver.volume(s)
            released = solver.initial_volume + s.source
            phase_stats = {}
            for phase, name, density in (
                (0, "solid", p.two_phase.rho_s),
                (1, "fluid", p.two_phase.rho_f),
            ):
                phase_stats[f"{name}_volume_m3"] = float(phase_volume[phase])
                phase_stats[f"{name}_released_m3"] = float(released[phase])
                phase_stats[f"{name}_out_m3"] = float(s.out[phase])
                phase_stats[f"{name}_mass_kg"] = float(phase_volume[phase] * density)
                phase_stats[f"{name}_speed_max"] = float(
                    np.max(phase_fields[f"{name}_speed"])
                )
            st = replace(st, phase=phase_stats)
        stats.append(st)
        report(s, force=True)

    return RunResult(
        stats=stats,
        frames_dir=frames_dir,
        h_max=solver.h_max,
        u_max=solver.u_max,
        initial_volume=v0,
        wall_time_s=time.perf_counter() - t_start,
        backend=solver.backend,
        phase_max=solver.phase_max if isinstance(solver, PitmanLeSolver) else {},
        phase_mass_error=solver.mass_error.tolist()
        if isinstance(solver, PitmanLeSolver)
        else None,
        phase_diagnostics={
            "nonhyperbolic_steps": solver.nonhyperbolic_steps,
            "nonhyperbolic_max_depth_m": solver.nonhyperbolic_max_depth,
            "nonhyperbolic_max_cells": solver.nonhyperbolic_max_cells,
        }
        if isinstance(solver, PitmanLeSolver)
        else None,
        titan2d_method={
            "profile": f"titan2d-4.2.0-{'adaptive' if p.amr else 'uniform'}-{p.rheology}",
            "length_m": solver.scale.length,
            "height_m": solver.scale.height,
            "dry_depth_m": solver.scale.dry_depth,
            "gravity_m_s2": 9.8,
            "dt_min_s": min(solver.dt_history, default=0),
            "dt_max_s": max(solver.dt_history, default=0),
            "max_step_mass_residual_m3": solver.max_mass_residual,
            "boundary_removed_m3": solver.boundary_removed,
            "order": "second" if solver.second_order else "first",
            "clipped_volume_m3": solver.clipped_volume,
        }
        | (
            solver.mesh_summary()
            if isinstance(solver, AdaptiveTitan2DMethodSolver)
            else {}
        )
        if isinstance(solver, Titan2DMethodSolver)
        else None,
        measurements=recorder.result(),
    )
