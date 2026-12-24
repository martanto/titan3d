# Pitman–Le error progression — Colima

This report shows when the 20 m two-phase run departs from Titan2D. It fails some checks within the
first second, and fails for good between 14 and 35 s. Finer grids improve the early agreement. The
results are a historical baseline: later corrections are in the audits linked below, and the final
results in the [verification report](Pitman-Le-Verification.md).

We screened the 20 m run at each of the 151 saved times from 0 to 150 s, and the 10 m uniform and
10–20 m AMR pilots in the same way, with an extra 5 m pilot of five seconds.
The follow-up [native operator audit](Pitman-Le-Operator-Audit.md) records
the corrected pressure, pile, shear and source operators and compares HLL
wave-envelope variants. The numerical results below retain the historical
baseline. In particular, the initial HDF5 friction deadband was 0.1, but
the native integrator switches it to 1e-9 after iteration 50.

## What is tracked

The reference and candidate integrate different adaptive time steps, so the
comparison uses identical physical times. The trace stores both iteration
counts where available and the mean time step over each saved interval. The
earlier 10 m/AMR display frames omitted iteration metadata; their available
comparison fields are retained. The benchmark runner now saves the iteration
number with every frame.

At each common time the original native Titan2D leaves and candidate phase
depths are conservatively projected onto the same 20 m raster. The 0.1 m wet
threshold and 0.001 m phase-speed mask remain fixed. The trace contains:

- Instantaneous runout, solid/fluid peak speed and relative errors; maximum
  sampled runout and phase peak errors through the current time.
- Instantaneous total, solid and fluid depth normalized RMSE on the total-depth
  wet union, signed depth bias and footprint IoU. The cumulative maximum-depth
  envelope has its own IoU, RMSE and normalized RMSE.
- Solid volume-fraction MAE when both rasters are wet, the cumulative mean
  across available times, and each model's phase inventory change since release.

The agreed screening budgets apply to final-time runout, peak speeds and
maximum-depth envelope across the simulated interval. Instantaneous depth and
maximum sampled runout are additional diagnostics; no acceptance thresholds
were changed. Relative errors with zero reference denominators remain undefined.
Depth normalized RMSE can be very large when the reference depth becomes thin,
even when the error in metres is modest.

## First error crossings at 20 m

| Metric | First defined breach | First frame of continuous final failure | Final result |
|---|---:|---:|---:|
| Final-time runout relative error (evaluated at each saved time) | 1 s | Undefined at 150 s | Undefined |
| Peak solid speed error | 32 s | 32 s | 23.87% |
| Peak fluid speed error | 1 s | 35 s | 21.54% |
| Maximum-depth footprint IoU | 1 s | 33 s | 0.365 |
| Maximum-depth normalized RMSE | 14 s | 14 s | 29.28% |
| Mean solid fraction MAE | None | None | 1.59 percentage points |

The 20 m runout error is above 10% at 1–12 s, 38–91 s, and 134–144 s.
The original reference has no cells above 0.1 m at 92–133 s and 145–150 s,
so the final-time relative runout error is undefined at those times.

The concentration MAE is evaluated only over mutually wet comparison cells.
These occur in 43 of 151 saved frames (0–42 s). From 43 s onward neither
wet footprint overlaps the other on the comparison raster. The cumulative
1.59 percentage-point result is therefore based entirely on earlier overlapping
cells, and there is no late-time concentration comparison. The error plot
shades this absent-coverage interval.

| Time | Iteration Titan2D / titan3d | Runout error | Solid / fluid peak errors | Envelope IoU | Envelope NRMSE | Instantaneous depth NRMSE |
|---:|---:|---:|---:|---:|---:|---:|
| 0 s | 0 / 0 | 4.17% | Undefined / undefined | 0.750 | 7.28% | 7.28% |
| 1 s | 73 / 31 | 37.66% | 18.38% / 23.88% | 0.600 | 12.32% | 25.73% |
| 5 s | 293 / 144 | 25.85% | 17.01% / 25.32% | 0.574 | 13.57% | 30.95% |
| 14 s | 1352 / 737 | 6.87% | 12.41% / 14.84% | 0.694 | 20.07% | 53.36% |
| 25 s | 3893 / 2113 | 2.15% | 12.17% / 10.15% | 0.783 | 24.43% | 61.44% |
| 32 s | 6165 / 3346 | 7.79% | 22.18% / 19.64% | 0.707 | 25.50% | 67.21% |
| 35 s | 7232 / 3887 | 8.63% | 22.37% / 20.45% | 0.647 | 25.95% | 74.91% |
| 50 s | 13070 / 6570 | 100% | 23.87% / 21.54% | 0.490 | 27.64% | 94.13% |
| 150 s | 44552 / 17215 | Undefined | 23.87% / 21.54% | 0.365 | 29.28% | 8154.54% |

The last instantaneous NRMSE is large because the final reference depth
is near zero. Its absolute wet-union RMSE is 0.241 m. The first second has
measurable differences immediately after the release and the 14–35 s
interval marks the onset of persistent failures in the cumulative metrics.

## Short resolution experiment

The native Titan2D mesh refines some wet cells to an area-equivalent 3.671 m
width although the original terrain raster is 20 m. The 5 m diagnostic uses
the same terrain interpolation, material, source, CFL and comparison profile
on a 204 × 204 cell crop aligned to the native 20 m raster. It ran to 5 s
in 43.22 wall seconds, with 717 steps, zero phase outflow and a maximum
relative phase budget error of 3.40e-16. The comparison states are embedded
in the full raster using the existing crop mechanism.

| Metric through 5 s | 20 m | 10 m | 5 m crop |
|---|---:|---:|---:|
| Runout error | 25.85% | 15.58% | 9.08% |
| Solid peak speed error | 17.01% | 8.01% | 1.96% |
| Fluid peak speed error | 25.32% | 17.06% | 5.40% |
| Maximum-depth footprint IoU | 0.574 | 0.753 | 0.869 |
| Maximum-depth normalized RMSE | 13.57% | 6.53% | 6.26% |
| Instantaneous depth normalized RMSE | 30.95% | 14.59% | 12.02% |

The 5 m pilot meets all six screening criteria at every common time from
0 through 5 s where each criterion is defined. The 10 m uniform and AMR
pilots exceed 10% runout error in each of the first nine seconds; by 10 s
the error passes, and the 25 s uniform endpoint passes all six criteria.
The 10 m instantaneous depth NRMSE nevertheless reaches 47.0% at 25 s.
Finer grids improve much of the early-time agreement. The 5 m diagnostic
still records 714 of 717 complex-characteristic steps, so the original
model's hyperbolicity issue remains open.

## Same-state numerical operator audit

Two concrete implementation differences are exposed by the original HDF5
metadata and the source in `element2.C`, `integrators.C`, and `geoflow.h`:

- Titan2D's `GEOFLOW_TINY` is 1e-4 in nondimensional depth, corresponding to
  0.005224 m at the Colima height scale. The original face state is zeroed
  below this total-depth threshold. The candidate uses 0.001 m for velocity
  evaluation and activates face updates whenever total depth is positive.
  The upstream partially wet cell factor also affects its face states.
- The original corrector `sgn_tiny` shear threshold is 0.1 in nondimensional
  velocity gradient, corresponding to approximately 0.00495 s⁻¹ at the
  reference scales. The candidate uses a velocity gradient threshold of
  1e-10 s⁻¹ for shear in its momentum flux and terrain correction. The
  original uses different sign rules in the face flux and corrector.

The same-state HLL audit holds candidate phase depths, velocities, pressure
coefficients, terrain and unit wetness factors fixed. It evaluates the existing
wave bounds including the conservative Jacobian guard, then the literal
Titan2D `riemannflux` wave envelope in `element2.C`, and finally adds the
scaled total-depth cutoff. The source term is also evaluated before and
after applying the original corrector shear threshold to the candidate's
velocity-gradient estimate. Each percentage below is the face-length- or
cell-area-weighted relative L1 difference for the isolated operator.

| Time | Wave envelope difference, solid / fluid mass flux | Dry cutoff difference, solid / fluid mass flux | Corrector shear difference, solid x / y terrain source |
|---:|---:|---:|---:|
| 1 s | 0.27% / 0.27% | 0.05% / 0.05% | 0.13% / 0.06% |
| 5 s | 11.29% / 10.95% | 0.03% / 0.04% | 0.06% / 0.04% |
| 14 s | 6.25% / 6.12% | 0.11% / 0.15% | 0.07% / 0.12% |
| 32 s | 3.45% / 3.27% | 0.46% / 1.55% | 0.13% / 0.06% |
| 50 s | 3.41% / 3.18% | 0.70% / 3.74% | 0.11% / 0.07% |
| 150 s | 36.33% / 34.98% | 7.98% / 10.83% | 0.07% / 0.06% |

These measurements isolate numerical operator differences on identical
candidate states, so their magnitudes cannot be interpreted as independent
contributions to the full Colima field error. They identify which calculations
to examine next. In particular, the additional wave-speed guard creates a
measurable mass-flux difference by 5 s, and the different dry treatment
becomes increasingly relevant as the flow thins. The original's wetness factor,
old-state explicit corrector, terrain slope resolution and AMR treatment
remain additional differences. No governing equation or safeguard was changed
in this diagnostic increment.

The selected-time inventory audit uses the total-volume fraction in cells
below the scaled reference dry cutoff and at or below the agreed 0.1 m wet
threshold. At 50 s all of the 20 m candidate inventory is below the wet
threshold, compared with 74.99% in Titan2D. At 150 s nearly all reference
inventory (99.88%) is below the reference dry cutoff, compared with 20.13% of
the candidate. Both the spatial resolution and the original dry-front
treatment warrant controlled tests before another long benchmark.

## Next steps at the time

The [operator audit](Pitman-Le-Operator-Audit.md) and the
[interface audit](Pitman-Le-Interface-Audit.md) carried these out.

- Inspect initial pile depth mapping and native-grid slope/pressure terms.
- Compare the literal HLL bounds and original wet/dry face handling against
  the existing guarded reference profile, changing one numerical component at
  a time. Retain separate phase conservation and complex-characteristic checks.
- Check the corrector shear deadband, basal friction and drag on the same
  initial state and time step. Re-screen short cases through at least the
  14–35 s divergence interval before investing in the remaining long cases.

## Reproduce and inspect

Run from `backend/`. The report helper generates `error-trace.csv`,
`error-trace-summary.json`, and `error-trace.png` in the report directory.

```powershell
uv run --with h5py --with matplotlib python tests/pitman_le_report.py tests/out_pitman_le/uniform-20m-full tests/out_pitman_le/uniform-20m-full-stepwise --until 150 --figures
uv run --with h5py python tests/pitman_le_face_audit.py
uv run python tests/pitman_le_colima.py --dx 5 --duration 5 --window-radius 500 --output tests/out_pitman_le/diagnostic-5m-new
uv run --with h5py --with matplotlib python tests/pitman_le_report.py tests/out_pitman_le/diagnostic-5m-new tests/out_pitman_le/diagnostic-5m-new-stepwise --until 5 --figures
```

The preserved local test artifacts are under `backend/tests/out_pitman_le/`:

- `uniform-20m-full-stepwise/` contains the 151-row trace, first-breach summary,
  six-panel error chart, five-second resolution comparison plot, face-operator
  audit CSV, wet/dry inventory audit CSV and source thresholds JSON.
- `pilot-10m-25s-stepwise/`, `pilot-amr-full-20s-stepwise/` and
  `diagnostic-5m-5s-stepwise/` contain the corresponding progressions.
- `uniform-20m-full-report/` preserves the original completed 150 s report;
  its final screening results were reproduced exactly by the stepwise report.

The trace and literal HLL dry-neighbour calculation have three dedicated
regression tests. The backend suite passed 175 tests with two skips;
ruff and the 50 circular-import checks also passed.
