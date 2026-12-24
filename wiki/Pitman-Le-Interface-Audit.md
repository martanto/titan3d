# Pitman–Le dry-front, split-interface and terrain audit

> Commit hashes, branches and pull requests named here belong to the history before 24 December 2026, which is not in
> this repository.

18 December 2026. Follow-up to the [native operator audit](Pitman-Le-Operator-Audit.md)
at checkpoint `6550597`. The 10 m default full-domain Colima pilot uses the
same reference-scale profile and preserves a one-second exact checkpoint
through each saved output. Its first 16 float32 frames, t = 0–15 s, match
the previous cropped 10 m literal-wave diagnostic bit for bit.

## Actual upstream interface calculations

The pinned [`element2.C`](https://github.com/TITAN2D/titan2d/blob/v4.2.0/src/datstr/element2.C)
defines `DISABLE_DRY_FLUX_ZEROING` at line 19. Consequently
`calc_elem_edge_wetness_factor` returns one, including at partially wet
faces, for this source version. The native `Awet_` and dryline bookkeeping
are still present in the saved element state. The HLL interface operator
does not multiply flux-side quantities by a fractional wetness factor in
this build. The native face check confirms this behavior directly.

On the eight native snapshots at 1, 5, 14, 20, 25, 32, 35 and 50 s, compare
all eligible interfaces with at least one wet side. Visit each same-width
interface once and each coarse/fine segment at its fine-side node. Use the
stored previous state, gravity, pressure and limited slopes. The `Awet_`
classification is from the saved element, whereas wet/dry selection uses
the previous total depth at which the flux was computed.

- All 530,379 nonsingular native interfaces match the literal HLL operator
  with positive-solid-depth velocity division within 1e-10 relative and
  absolute tolerance. All 62,678 paired coarse-face fluxes match the mean
  of their two fine-side fluxes. This independently checks the split-face
  first-order arithmetic.
- The current production phase-velocity safeguard (0.001 m) gives 488,980
  matching interfaces. The remaining 41,399 involve a wet total-depth
  cell with positive solid depth below or equal to the safeguard. The
  native face divides by the actual positive solid depth; the candidate
  sets that phase velocity to zero. This is a numerical safeguard already
  present in the candidate.
- The difference is concentrated in small-solid-depth front cells. Over
  all eligible interface fluxes its L1 relative error is below 0.018% for
  solid mass, 0.004% for fluid mass and 0.025% for any momentum component
  across all eight selected snapshots. These values use unweighted sums
  over the native interface samples.

| Time (s) | Same-width wet/dry interfaces | Solid mass flux L1 error (%) | Fluid mass flux L1 error (%) | All-interface solid mass L1 error (%) |
|---:|---:|---:|---:|---:|
| 1 | 176 | 0.00 | 0.00 | 0.0000 |
| 5 | 664 | 13.54 | 1.11 | 0.0014 |
| 14 | 3225 | 11.99 | 0.37 | 0.0033 |
| 20 | 5188 | 9.88 | 0.23 | 0.0051 |
| 25 | 7045 | 8.45 | 0.17 | 0.0049 |
| 32 | 10854 | 3.88 | 0.12 | 0.0087 |
| 35 | 11753 | 4.01 | 0.11 | 0.0112 |
| 50 | 23824 | 1.50 | 0.06 | 0.0175 |

The unit wetness factor is verified for the pinned run. The interface audit
also quantifies the deliberate solid-phase
velocity floor independently of resampled terrain and different mesh evolution.

## Native GIS terrain calculations

[`GisApi.C`](https://github.com/TITAN2D/titan2d/blob/v4.2.0/src/gisapi/GisApi.C)
calculates the original 3×3 Horn slopes on the **20 m DEM**, then bilinearly
interpolates them at the adaptive element centres. Diagonal curvature is the
same Horn derivative applied to the corresponding slope field. The native
interpolation indices use the north/west raster-edge origin. The normal
gravity fraction is evaluated from the interpolated slopes. Replaying these
operations directly on the original DEM matches elevation, slopes, normal
gravity and diagonal curvatures for 238,528 eligible native wet leaf centres.
The maximum absolute differences are 1.37e-12 m for elevation, 4.45e-16 for
slopes, 3.34e-16 for normal-gravity fraction and 2.34e-15 m⁻¹ for curvature.

The production candidate uses finite differences of the bilinearly resampled
10 m DEM, then the candidate geometry is interpolated to the native leaf
centres for comparison. Area-weighted normalized RMSE illustrates the
geometric difference:

| Native time (s) | x/y slope NRMSE (%) | Normal-gravity NRMSE (%) | x/y curvature NRMSE (%) |
|---:|---:|---:|---:|
| 5 | 24.1 / 21.6 | 3.2 | 135.0 / 173.6 |
| 14 | 17.1 / 13.5 | 2.1 | 134.4 / 155.8 |
| 20 | 22.5 / 14.7 | 2.2 | 110.8 / 135.2 |
| 35 | 44.4 / 48.7 | 4.1 | 160.2 / 166.1 |
| 50 | 55.1 / 46.4 | 7.2 | 180.5 / 157.6 |

The denominator is the native area-weighted RMS of each corresponding field.
This is a same-location terrain comparison, independent of the candidate
flow state or velocity.

## Curvature and basal normal-stress safeguard

The original `integrators.C` uses each diagonal normal acceleration
`g_normal + vs_component² * curvature_component` directly in its basal
friction expression. The candidate floors each acceleration at zero before
the nonreversing friction update. On identical native wet states (total depth
above 0.1 m and solid depth above the reference negligible height), the
following area-weighted diagnostic measures this difference in the
instantaneous basal friction force.

| Time (s) | Wet area with a negative normal component (%) | Relative x/y friction L1 difference (%) |
|---:|---:|---:|
| 5 | 0.00 | 0.00 / 0.00 |
| 14 | 10.96 | 0.74 / 2.47 |
| 20 | 23.07 | 5.48 / 11.41 |
| 25 | 35.72 | 26.61 / 20.75 |
| 32 | 44.70 | 23.07 / 21.24 |
| 35 | 51.65 | 26.56 / 28.49 |
| 50 | 50.10 | 27.48 / 35.19 |

At 35 s the smallest original normal acceleration is −135.57 m/s². The
unclamped upstream expression can accelerate the corresponding component
on convex terrain. The candidate floor preserves nonnegative normal stress.
This is a substantial force-level difference during the later flow interval,
even though the previous native single-step split-source momentum comparison
had small changes because each native step is short. A separate controlled
experiment would be required to measure the time-integrated field effect.

## Controlled geometry variant

Run the same 10 m, 15 s, 1500 m crop, initial conditions, literal HLL and CFL
settings as the previous default pilot. The only changed operators are the
bed slope, normal gravity and diagonal curvature, sampled from the verified
native GIS derivative fields at the candidate centres. This is a benchmark
variant with its own numerical-source digest; production geometry continues
to use the standard raster derivatives during the running 35 s baseline.

| Field | Standard 10 m / 15 s | Native GIS geometry / 15 s |
|---|---:|---:|
| Final runout error | 1.12% | 0.49% |
| Peak solid speed error | 7.74% | 6.36% |
| Peak fluid speed error | 7.01% | 6.20% |
| Maximum-depth footprint IoU | 0.875 | 0.948 |
| Maximum-depth NRMSE | 9.05% | 5.62% |
| Solid fraction MAE | 0.39 pp | 0.37 pp |
| Maximum phase budget error | 3.41e-16 | 4.38e-16 |
| Steps | 1850 | 1832 |

Both variants meet all six screening budgets. The controlled terrain change
improves every field comparison at this endpoint without tuning any material
parameter. This provides an evidence-based option for later reference-scale
terrain integration if the long-duration standard profile fails.

## Completed standard 10 m 35 s comparison

The full-domain 10 m reference-scale run resumed its exact saved 34 s state
and completed on 19 December 2026. The original 35 s benchmark retains the
numerical-source digest of checkpoint `6550597`. The 36 saved states are
valid, with zero phase outflow and phase budget error at most 4.38e-16.
The run took 1890.7 s (31 min 31 s) for 9677 steps. The standard raster
terrain path passes four of the six field-screening budgets.

| Criterion | 35 s result | Acceptance | Outcome |
|---|---:|---:|---|
| Final runout relative error | 7.42% | ≤ 10% | Pass |
| Peak solid speed relative error | 22.14% | ≤ 20% | Fail |
| Peak fluid speed relative error | 20.38% | ≤ 20% | Fail |
| Sampled maximum-depth IoU | 0.782 | ≥ 0.70 | Pass |
| Sampled maximum-depth normalized RMSE | 11.43% | ≤ 20% | Pass |
| Solid fraction MAE | 0.96 pp | ≤ 10 pp | Pass |

The peak solid-speed comparison first fails at 32 s, and the fluid-speed
comparison first fails at 35 s. The phase inventory remains conserved.
The original full-domain result and its 36-frame report are preserved in
`corrected-10m-full` and `corrected-10m-full-35-report`. The native GIS
geometry and signed normal-stress variants are separate controlled cases
to investigate the remaining peak-speed discrepancy.

## Native GIS terrain at 35 seconds

The full-domain native-geometry variant with the normal-stress floor
completed 35 s in 919.2 s (8215 steps). The same six budgets all pass.
The only physical-operator change from the earlier standard raster path
is the audited native terrain derivative sampling. Compiled arithmetic is
exactly equivalent to the independent reference kernels.

| Criterion | Standard 10 m | Native GIS geometry | Acceptance |
|---|---:|---:|---:|
| Final runout error | 7.42% | 4.17% | ≤ 10% |
| Peak solid speed error | 22.14% | 13.38% | ≤ 20% |
| Peak fluid speed error | 20.38% | 11.57% | ≤ 20% |
| Maximum-depth IoU | 0.782 | 0.873 | ≥ 0.70 |
| Maximum-depth NRMSE | 11.43% | 7.36% | ≤ 20% |
| Solid fraction MAE | 0.96 pp | 0.52 pp | ≤ 10 pp |

The maximum phase budget error is 5.84e-16, with zero outflow. Retain
`native-geometry-10m-full` and its 35 s report as the first corrected
profile passing the complete 35 s field-screening interval.

## Native source cutoff and CFL follow-up

The initial signed-normal diagnostic was stopped at its exact 24 s
checkpoint after identifying an inactive source cell with 0.005135 m
total depth, below the 0.0052238 m reference cutoff. The previous split
update still applied curvature-dependent friction and drag to this cell,
which had zero face state. Its raw solid/fluid speeds rose to 461.97/380.29
m/s. The native corrector gates the source update on transported total
depth; the native velocity and drag also gate on negligible solid depth.

The reference profile now applies that source eligibility explicitly and
retains momenta in inactive cells. The conservative CFL considers the
reference-wet cells, including the exact face-cutoff boundary. Tests
verify a subcutoff convex-bed state retains all six variables and has no
finite transport time-step constraint, and that the negligible-solid
source gate preserves both phase momenta. Both clamped and signed
normal-stress variants are re-evaluated with the corrected source gates.
The corrected source gate reconciles the split source update with the saved
native corrector. The material parameters retain their pinned values.

An additional benchmark diagnostic computes the conservative CFL from
the maximum shared-face intervals in each direction. It doubles the native
sound increment only at an actual wet/dry interface, retains the coupled
Jacobian guard and limits the step by the original native time-step cap.
This tests the cost/accuracy of a more precise CFL without reducing the
declared stability coefficient.

The first shared-face CFL pilot passed all six criteria at 15 s with 1602
steps, phase budget error at most 3.41e-16, runout error 0.12%, solid/fluid
peak errors 5.39%/4.99%, IoU 0.949, depth NRMSE 5.49% and fraction MAE
0.37 pp. The exact 15 s checkpoint was resumed to 35 s.

## Production integration and 25 s follow-up

The DEM-backed reference-scale worker now prepares native-resolution GIS
derivatives through `load_reference_terrain`. The full projected 20 m
Colima raster sampled onto all 1872 × 1868 candidate 10 m centres is
bitwise identical to the independent diagnostic geometry arrays in both
slope components, both curvature components and normal-gravity cosine.
Compared with the diagnostic run, the first six production benchmark
frames also match exactly. The worker records the geometry method and
source resolution in run provenance; the reference-scale API workflow and
the dimensional workflow pass their end-to-end tests. DEM mosaics that
must be reprojected are sampled at their projected native resolution.
Geometries without a usable native raster use computational-raster
derivatives, and provenance records the method selected.

The corrected source-gate and shared-face CFL prefixes all pass the six
25 s criteria. The signed-stress choice is a literal upstream diagnostic.

| Variant | Runout error | Solid/fluid peak error | IoU | Depth NRMSE | Fraction MAE |
|---|---:|---:|---:|---:|---:|
| Native geometry, floor, gated | 1.30% | 8.21% / 6.19% | 0.939 | 6.80% | 0.37 pp |
| Native geometry, signed, gated | 0.95% | 1.22% / 0.92% | 0.942 | 6.76% | 0.36 pp |
| Native geometry, floor, shared-face CFL | 1.60% | 8.43% / 6.37% | 0.937 | 6.58% | 0.36 pp |

The optional shared-face CFL has also been integrated into the solver and
its first six production frames match the independent diagnostic exactly.
The benchmark runner's `--native-terrain`, `--face-cfl` and `--signed-normal`
switches explicitly identify the selected operators in the checkpoint
signature. The combined signed-normal/face-CFL production diagnostic is
being checked through 35 s before a long-duration extension.

The full backend regression suite passed 198 tests, with two optional
skips. The HDF5 extraction test also passed separately with `h5py` enabled;
the remaining optional Semeru terrain test requires the local DEM tiles.

## 35 s shared-face CFL and adaptive checkpoints

The native terrain, corrected source gates, clamped stress and shared-face
CFL run completed 35 s in 1208.6 s (8614 steps). All six field limits
pass (runout 4.34%, peak solid/fluid speed 13.34%/11.51%, IoU 0.877,
depth NRMSE 7.26%, fraction MAE 0.46 pp). The extra timestep work corrects
the original overbroad dry-neighbor speed restriction while retaining
the guarded wave intervals and native step cap.

The combined production signed-normal and shared-face CFL case passes
25 s with runout error 1.23%, solid/fluid peak error 1.13%/0.83%, IoU
0.940, NRMSE 6.53% and fraction MAE 0.35 pp. Its 10–20 m AMR counterpart
passes all six reference criteria at 15 s. The sampled maximum-depth
envelope and final runout match the uniform result exactly (IoU 1,
zero depth error and zero relative runout error). All saved time-step
counts match, and the six-state frames match through t=13 s; small
momentum/state differences appear at 14–15 s without changing the
sampled depth envelope. The adaptive case resumes its own exact 15 s
checkpoint for the 35 s verification.

The staged verification tool preserves every prior checkpoint, creates
per-stage screening reports, checks phase conservation, and advances only
after the requested stage passes. The mesh report separately screens the
two agreed adaptive/uniform budgets on the same output raster.

```powershell
uv run --with h5py python tests/pitman_le_staged_verify.py tests/out_pitman_le/production-native-face-cfl-signed-10m-full --stages 35 50 150
uv run python tests/pitman_le_mesh_parity.py tests/out_pitman_le/production-native-face-cfl-signed-10m-full tests/out_pitman_le/production-native-face-cfl-signed-amr-10m-full tests/out_pitman_le/production-signed-mesh-15-report --until 15
```

## Dry endpoint runout acceptance

The original Colima reference has no cells exceeding 0.1 m total depth at
150 s. The final relative runout error therefore remains undefined and
is reported as such. Before the new 150 s runs, define the explicit dry
endpoint gate: the candidate must also have no cells exceeding 0.1 m at
that time, and its maximum sampled runout through the common outputs must
agree within the existing 10% limit. A candidate with a wet endpoint
fails the runout criterion even if the maximum sampled runout agrees.
The usual final relative runout error applies when the native endpoint
is wet. No numerical field tolerance is relaxed.

## Reference kernel acceleration

The Numba reference-scale path now compiles the regular and split-face
limited-gradient accumulation, literal HLL flux and guarded CFL wave
bounds. Dry/dry reference faces have identically zero flux and are omitted
from the accelerated scatter. The original NumPy arithmetic remains an
independent comparison path, using the same Numba scatter when the
reference acceleration is explicitly disabled for a diagnostic.

Randomized regular/adaptive gradients, mixed wet/dry face states, both
directional wave bounds and 60 consecutive synthetic regular/adaptive
steps reproduce the original calculations exactly. The preserved 35 s
checkpoint was also replayed for 31 steps using both implementations;
every time step, full six-state array, phase ledger, historical maxima
and complex-characteristic diagnostic matched exactly. On this workstation,
30 timed steps took 14.73 s with the original path and 7.73 s with the
compiled path (1.90× faster). The full backend suite passed 188 tests,
with two skips, including 51 circular-import checks. The original checkpoint
and all prior phases of the numerical benchmark are retained.

```powershell
uv run python tests/pitman_le_performance_check.py tests/out_pitman_le/corrected-10m-full --output tests/out_pitman_le/performance-check-35s-new.json --steps 30
```

## Reproduce

From `backend/`, using the retained native HDF5 and DEM:

```powershell
uv run --with h5py python tests/pitman_le_interface_audit.py
uv run --with h5py python tests/pitman_le_geometry_variant.py --duration 15 --output tests/out_pitman_le/native-geometry-10m-15s-new
uv run --with h5py python tests/pitman_le_report.py tests/out_pitman_le/native-geometry-10m-15s-new tests/out_pitman_le/native-geometry-10m-15s-new-report --until 15
```

The native arithmetic gates are asserted by the interface audit. The local
`native-interface-audit.json` contains the full per-time flux groups, errors,
native and candidate terrain comparisons. The existing
`native-geometry-10m-15s` and `native-geometry-10m-15s-report` folders preserve
the actual diagnostic states, geometry provenance and comparison report.

## Combined production profile at 35 seconds

All corrected full-domain 10 m variants now satisfy the six field budgets
through the previous divergence interval.

| Source stress and timestep | Runout error | Peak solid/fluid speed error | Footprint IoU | Depth NRMSE | Fraction MAE |
| --- | ---: | ---: | ---: | ---: | ---: |
| Floor, legacy CFL | 4.00% | 13.33% / 11.51% | 0.881 | 7.46% | 0.46 pp |
| Signed, legacy CFL | 1.38% | 0.95% / 0.20% | 0.911 | 7.21% | 0.35 pp |
| Floor, shared-face CFL | 4.34% | 13.34% / 11.51% | 0.877 | 7.26% | 0.46 pp |
| Signed, shared-face CFL | 1.55% | 0.93% / 0.14% | 0.904 | 6.98% | 0.34 pp |

The combined signed, shared-face production run completed 8647 steps in
1219.7 s. Its phase-volume relative errors are 2.92e-16 and 3.40e-16.
The shared-face CFL approximately halves the step count of the corresponding
legacy CFL variant (17304 steps). Stress retains the signed native
formulation, and source eligibility follows native cutoffs. The comparison
uses the predeclared total-depth threshold of 0.1 m and phase-depth threshold
of 0.001 m for the sampled speed metrics on both models. Raw shallow-cell
diagnostics are also retained in the solver logs. Complex characteristics
occurred during 8645 steps and remain a scientific limitation.

The complete report is preserved in
`backend/tests/out_pitman_le/production-native-face-cfl-signed-10m-full-35-report/`.
The exact uniform checkpoint passed all staged gates and is extending to
50 s. The 10–20 m adaptive checkpoint is extending to 35 s, with the
agreed uniform/adaptive comparison applied after the adaptive stage completes.
The original 150 s reference and all earlier failed cases remain preserved.

The complete backend suite with HDF5 enabled passed 199 tests and skipped
only the optional local Semeru DEM test. The 35 s time-resolved error
trace also records three early instantaneous runout relative-error
breaches (first at 1 s). Runout acceptance is evaluated at the endpoint,
as specified; all other time-resolved screening curves remain within
their respective limits after the initial undefined zero-speed ratios.

## Adaptive production comparison at 35 seconds

The exact 10–20 m adaptive continuation completed 8648 steps in 1234.4 s.
All native comparison gates pass: runout error 1.55%, peak solid/fluid
speed errors 0.94%/0.14%, maximum-depth IoU 0.904, normalized RMSE 6.98%
and concentration MAE 0.34 pp. The adaptive and uniform 10 m maximum
depth envelopes have IoU 0.999964, RMSE 0.000198 m and maximum absolute
difference 0.00791 m. Final and maximum sampled runout are identical.
The maximum phase budget error is 5.11e-16. The adaptive journal and mesh
comparison both pass. The next adaptive stage begins after the uniform
50 s screening completes.

## Uniform and adaptive production comparison at 50 seconds

The exact uniform and adaptive continuations each pass every native
comparison gate at 50 s. All tolerances remain unchanged.

| Criterion | Uniform 10 m | Adaptive 10–20 m | Budget |
| --- | ---: | ---: | ---: |
| Final runout error | 0.78% | 0.78% | <= 10% |
| Peak solid speed error | 0.48% | 0.48% | <= 20% |
| Peak fluid speed error | 1.32% | 1.32% | <= 20% |
| Maximum-depth footprint IoU | 0.8273 | 0.8272 | >= 0.70 |
| Depth normalized RMSE | 7.64% | 7.64% | <= 20% |
| Solid fraction MAE | 0.350 pp | 0.350 pp | <= 10 pp |
| Maximum phase budget error | 6.81e-16 | 8.51e-16 | <= 1e-6 |

The uniform run completed 16076 steps in 5037.6 s. Adaptive completed
16079 steps in 5241.2 s. The meshes also pass their two comparison
budgets (maximum-depth IoU 0.998738 and zero runout difference).
Both exact checkpoint extensions toward 150 s are active.

By 06:51 ICT, uniform has reached 67 s and adaptive 63 s. The computational
cost increases with the active-window area and decreasing CFL time step.
The four-hour target for the full suite has been exceeded. The saved
checkpoints and staged verification remain active. Both trajectories
continue to record complex directional characteristics.

## Post-50 s depth diagnostic

The uniform 65 s prefix still passes all six field gates. Runout error
is 1.31%, peak solid/fluid errors 0.48%/1.32%, depth-envelope IoU 0.79472,
normalized RMSE 8.12% and solid-fraction MAE 0.341 pp. Instantaneous
wet area falls to 4400 m², versus 31043 m² in the native solution. The
candidate has no cells deeper than 0.1 m at 66–67 s, then re-wets at
68 s (3200 m²) with runout 6261 m versus 6186 m in the native solution.
The depth envelope still preserves the earlier inundation. The
full-run endpoint and maximum-runout gates must be evaluated at 150 s.

At 65 s, 972 of the 1185 reference wet leaves have width 3.671 m and
173 have width 7.341 m. Conservative 10 m rasterization of the native
65 s state retains 30700 m² of wet area and runout 6080 m, demonstrating
that the reduced candidate wet area arises during numerical evolution.
The 5 m raster retains 30900 m². The native phase inventories at 65 s
are 99922 and 43054 m³, close to the candidate 99749 and 42750 m³.
Late native inventories increase further; candidate conservation
remains separately measured. A same-state front replay at 10 m, 5 m
and 2.5 m and conservative raster-resolution audit through 150 s
are underway to quantify spatial discretization effects.

## Resolution-controlled front replay

The original native 50–150 s snapshots were conservatively rasterized on
10 m and 5 m grids. The raw native maximum wet runout is 9965.51 m at
134 s. The 10 m raster reaches 9961.64 m at 135 s (0.0389% error), and
the 5 m raster reaches 9965.01 m at 134 s (0.0050% error). All three
representations are dry at 150 s. The 10 m raster retains the isolated
late wet patch at only one output (135 s), whereas 5 m retains it
throughout 134–144 s. A 2.5 m direct local-area projection also retains
it. This quantifies resolution sensitivity without changing the
runout threshold or accepting different field budgets.

The same-state front replay initializes all six conserved fields from
the actual 65 s native leaf snapshot, on a 1620 m square crop with
an 820 m square comparison interior. It uses the native GIS terrain,
signed normal stress, source gates and shared-face CFL. After two
simulated seconds:

| Grid | Wet area in comparison interior | Peak depth | Runout |
| --- | ---: | ---: | ---: |
| Native leaves | 24400 m² | 0.24450 m | 6160.94 m |
| 10 m | 21900 m² | 0.19270 m | 6157.47 m |
| 5 m | 23725 m² | 0.23568 m | 6172.65 m |

The 10 m and 5 m wet-area errors are 10.25% and 2.77%; peak-depth
errors are 21.18% and 3.61%. Phase budgets are below 4e-16, including
the recorded crop outflow. The independent 2.5 m two-second replay
remains in progress. These short, common-initial-state tests measure
local numerical diffusion and support the need for a resolution
assessment without replacing the original full-history comparison.

```powershell
uv run --with h5py python tests/pitman_le_resolution_audit.py --output tests/out_pitman_le/native-raster-resolution-audit --start 50 --until 150
uv run --with h5py python tests/pitman_le_front_replay.py --output tests/out_pitman_le/native-front-replay-65-67 --dx 10 5 2.5
```

## Arithmetic-equivalent acceleration and continuation

The independent 69 s uniform prefix passes all six reference budgets
(runout 5.18%, solid/fluid peak speed 0.48%/1.32%, maximum-depth IoU
0.784, NRMSE 8.26%, fraction MAE 0.341 pp). The adaptive 65 s prefix
also passes (runout 1.41%, peak speeds 0.48%/1.32%, IoU 0.795,
NRMSE 8.12%, fraction MAE 0.341 pp). The common 65 s mesh gates pass:
maximum-depth IoU 0.997771 and runout error 0.102%.

Profiled the exact saved 35 s and 68 s uniform states. Compiled
reference pressure, terrain source, regular-grid gradients, shared-face
CFL accumulation and quartic diagnostics reduce array allocation and
loop overhead. The characteristic check falls back to the original
NumPy test near classification boundaries and repeated roots.
Serial and parallel operators use the same arithmetic; use four Numba
threads for the concurrent long benchmarks. The strict dimensional
profile retains its existing guard.

The two 150 s runs were paused at exact 69 s uniform (26763 steps)
and 65 s adaptive (24447 steps) checkpoints. Independent old/new
processes each reproduced the next 21 time steps, full six-field
states, phase ledgers, maxima, mesh refinement, and nonhyperbolicity
diagnostics exactly. The measured speedups were 1.95× for uniform
and 1.53× for adaptive. Both migrations preserve the initial
configuration, all prior comparison frames and checkpoint arrays.
Only the numerical-source signature is updated following exact parity.
The original benchmark directories remain preserved, including their
original numerical digest. The migration records contain both digests,
checkpoint SHA-256 values and parity traces.

The current production continuations are
`production-native-face-cfl-signed-10m-full-accelerated` and
`production-native-face-cfl-signed-amr-10m-full-accelerated`, both
under `backend/tests/out_pitman_le/`. Their restart frames at 69 s
and 65 s match the originals exactly. The detached stage supervisor
continues both to 150 s and compares the two meshes after completion.
All field and phase-volume acceptance budgets are unchanged.

```powershell
uv run python tests/pitman_le_acceleration_parity.py <checkpoint> --baseline-package <original-package-root> --output <proof.json>
uv run python tests/pitman_le_migrate_checkpoint.py <checkpoint> <new-candidate> <proof.json>
```

The full HDF5-enabled backend regression after the acceleration passes
200 tests, with the local Semeru DEM test skipped. All 51 fresh-interpreter
module import checks, ruff and ty checks pass.

The first full output interval after migration completed in 488.3 s
for uniform (69–70 s) and 561.2 s for adaptive (65–66 s), consistent
with the independent performance comparison. At 70 s the uniform
wet runout is 6952 m versus native 6630 m (4.86% error). A detached
read-only intermediate reporter generates complete reference and
mesh comparison traces at common saved times 75, 90, 105, 120 and
135 s while the original 150 s acceptance supervisor continues.

The 2.5 m front replay completed at 07:46 ICT. At 67 s, it retains
24156.25 m² of wet area (1.00% error), peak depth 0.27979 m (14.43%
error), and wet runout 6178.90 m (0.29% error). Its 2680 steps take
2768.7 s on the independently replayed original numerical source,
compared with 1014 steps and 216.3 s at 5 m. Phase budgets remain
below 4e-16. Wet-area error decreases with refinement; local peak
depth agreement is closest at 5 m for this sample. The replay
results remain diagnostic because the start state is the native
65 s restart projected conservatively onto the candidate crop.

The accelerated uniform 75 s prefix passes all six native budgets:
runout error 2.05%, peak solid/fluid speed error 0.48%/1.32%,
maximum-depth footprint IoU 0.76958, NRMSE 8.39%, and fraction
MAE 0.333 pp. The cumulative phase budget is <= 1.03e-15.
The candidate wet extent at 75 s is smaller than the reference
(9100 versus 34613 m²), while the interval depth-envelope and
runout criteria pass. The adaptive calculation reached 70 s at
08:06 ICT. Common 75 s reference and mesh screening is queued.

The accelerated adaptive 75 s prefix also passes every native criterion:
runout error 2.25%, peak solid/fluid 0.48%/1.32%, IoU 0.76924, depth
NRMSE 8.39%, fraction MAE 0.334 pp. The common 75 s mesh comparison
passes all gates (sampled maximum-depth IoU 0.996835, final and maximum
runout error 0.196%, phase budget <= 1.20e-15). The detached intermediate
reporting monitor completed the first stage successfully at 08:58 ICT.
Uniform 80 s and adaptive 75 s remain active toward 150 s.

## Completed 150 s uniform comparison and late runout diagnosis

The accelerated uniform 10 m benchmark completed all 151 outputs in
49570 steps and 41401.0 s cumulative wall time. Five of six field gates
pass; the original runout budget remains open.

| Criterion | Result | Acceptance | Outcome |
| --- | ---: | ---: | --- |
| Maximum sampled wet runout error | 27.01% | <= 10% | Fail |
| Peak solid speed error | 0.48% | <= 20% | Pass |
| Peak fluid speed error | 1.32% | <= 20% | Pass |
| Maximum-depth footprint IoU | 0.75991 | >= 0.70 | Pass |
| Depth normalized RMSE | 8.49% | <= 20% | Pass |
| Solid fraction MAE | 0.333 pp | <= 10 pp | Pass |
| Phase-volume budget | 1.03e-15 | <= 1e-6 | Pass |

Both solutions are below the 0.1 m reporting threshold at 150 s.
The candidate's longest wet runout is 7273.54 m at 77 s; the native
maximum is 9965.51 m at 134 s. The candidate's final wet output is
78 s. Both mesh modes passed five field gates at the common 90 s
comparison, with dry candidates and a wet native endpoint. Their
depth-envelope IoU is 0.99619 and their maximum sampled runout
difference is 0.194%. The adaptive full calculation reached 102 s
at 14:16 ICT and remains active.

The downstream native maximum lies at (640330.17, 2149143.16) m.
An exact 410 m square audit around this location finds that the
candidate reaches the region by 100 s but retains only dormant
material thereafter. At 100 s, its maximum depth is 0.00522348 m,
just below the native numerical cutoff of 0.00522383 m. Its local
inventory remains 535.86 m³ through 150 s. The native inventory is
633.80 m³ at 100 s, with maximum depth 0.01463 m and 104399 m²
above the numerical cutoff. The native peak deepens to 0.11531 m
at 134 s; its local inventory is 892.48 m³. The native wet patch
occupies 40.42 m² at that instant. The native leaf adaptation also
changes rapidly during ponding: the active area in this region
increases from 6798 m² at 133 s to 47622 m² at 134 s, and drops
to 6043 m² at 135 s. The original reference's phase inventory
continues to change across its adaptation steps. Candidate phase
conservation and the dry cutoff are retained.

Replayed native corrector steps at 100, 130, 134, 135 and 150 s using
the preserved HDF5 current and previous states. All 5095 selected
mixed interior cells, 8132 wet equal-width interface fluxes and
60231 limited-slope cells pass their established arithmetic gates.
The terrain term maximum absolute SI discrepancy is 1.11e-16.
The native timestep caps and characteristic estimates pass the
same independent checks. This isolates the remaining discrepancy
to the propagated spatial solution and adaptation, beyond the
verified same-state operators.

The targeted 130–135 s late-pool replay starts from the common
native state with an interior comparison around the native maximum.
The 10 m and 5 m runs yield peak depths 0.04780 and 0.08748 m at
135 s, versus 0.14172 m in the reference. Both remain below 0.1 m
through 135 s. The 2.5 m replay and extended 5 m replay investigate
the wetting threshold and its timing. No physical parameters or
benchmark acceptance thresholds have been altered.

Reproduce these diagnostics from `backend/`:

```powershell
uv run --with h5py python tests/pitman_le_native_audit.py --times 100 130 134 135 150 --output tests/out_pitman_le/native-late-operator-audit.json
uv run --with h5py python tests/pitman_le_late_lobe_audit.py tests/out_pitman_le/production-native-face-cfl-signed-10m-full-accelerated tests/out_pitman_le/late-lobe-audit-10m
uv run --with h5py python tests/pitman_le_front_replay.py --output tests/out_pitman_le/native-late-pool-replay-130-135 --dx 10 5 2.5 --start 130 --until 135 --radius 400 --center 640330.17259766 2149143.15601563
```

The completed 2.5 m late-pool replay re-wets at 132 s. At 134 s it
matches the native runout to 0.029 m (9965.54 m versus 9965.51 m),
with wet area 43.75 m² versus 40.42 m². At 135 s its maximum depth is
0.14597 m versus 0.14172 m. Its 2639 steps take 338.2 s, and phase
budget is below 4e-16. The extended 5 m replay re-wets at 138–139 s,
reaching 9947.09 m with a 0.185% maximum sampled runout error relative
to the native 9965.51 m. It is dry at 145 s, as is the native local
solution. All these replays start from the native 130 s state, so
they demonstrate feasibility of spatial resolution without establishing
full-history acceptance. A new full-domain 5 m uniform candidate
began at 14:28 ICT, using the same production numerical digest, original
pile, material, geometry and timestep policy. Its 15, 25 and 35 s
stages will advance only when each reference and phase gate passes.
The 10–20 m adaptive 150 s calculation continues independently.

The full-domain 5 m pilot passes all six 15 s reference criteria:
runout error 2.34%, peak solid/fluid speed error 2.58%/2.66%,
maximum-depth IoU 0.97272, NRMSE 5.18%, fraction MAE 0.203 pp.
It completes 3969 steps in 393.5 s and phase budget remains
below 4.38e-16. The exact continuation to 25 s has started.
The HDF5-enabled full backend regression in the normal workstation
context passes all 200 tests with one optional Semeru DEM skip.
All 51 module-import checks pass. The managed sandbox's Windows
performance-counter access limitation was resolved by running the
system-health checks in the normal workstation context.

## Directional characteristics of the original Colima states

An independent direct-eigenvalue audit evaluates the frozen longitudinal
pressure-flux and depth-source Jacobian on the original HDF5 previous
corrector states. It uses the stored native earth-pressure coefficient,
normal gravity and phase velocities, including the literal reference
gravity in the y-direction depth-source term. Mixed interior leaves have
both partial depths above the native cutoff. A relative imaginary-root
threshold of 1e-8 distinguishes material complex roots from roundoff.

| Native time | Mixed interior cells | Complex x cells | Complex y cells |
| --- | ---: | ---: | ---: |
| 1 s | 830 | 59 | 50 |
| 35 s | 32959 | 1303 | 979 |
| 65 s | 20182 | 616 | 744 |
| 90 s | 7754 | 723 | 527 |
| 130 s | 132 | 39 | 35 |
| 134 s | 142 | 28 | 20 |
| 135 s | 134 | 21 | 26 |
| 150 s | 105 | 18 | 20 |

The maximum imaginary speed is 0.667 m/s across the 22 sampled
time-direction pairs. At 134 s an x-direction complex state has depth
0.102 m; at 135 s the maximum affected x-direction depth is 0.142 m.
The original reference-scale experiment therefore evolves through
nonhyperbolic frozen directional states, including during the late
runout-defining ponding. Numerical agreement with it assesses the
compatibility experiment. The strict dimensional solver retains the
directional guard. These findings complete the direct native regime
assessment while full-history runout validation remains open.

```powershell
uv run --with h5py python tests/pitman_le_native_characteristics.py --output tests/out_pitman_le/native-characteristics-audit.json
```

The common 105 s intermediate comparison passes all six gates for
both 10 m mesh modes during the native dry interval. Maximum sampled
runout errors to that time are 8.75% (uniform) and 8.57% (adaptive),
and mesh IoU is 0.99619 with maximum-runout difference 0.194%.
This transient screening pass does not supersede the completed
uniform 150 s runout failure. The late native re-wetting controls
the final comparison.

The full-domain 5 m pilot passed the 25 s screening gate with runout
error 1.46%, peak solid/fluid speed errors 1.59%/0.16%, footprint IoU
0.89657, depth NRMSE 5.98%, and fraction MAE 0.206 pp. The phase
budget remains below 5.84e-16. Its cumulative 10447 steps took 1813.0 s;
the exact checkpoint has resumed to 35 s. Both the 5 m and 10 m
profiles meet the early interval tolerances, with different local
depth and footprint errors.

## Completed coarse-mesh suite and refined 35 s checkpoint

The 10–20 m adaptive Colima comparison completed the full 150 s
interval on 19 December in 50618 steps and 44668.4 s cumulative wall.
Both coarse-mesh candidates pass five field budgets and conserve
both phases. Both fail maximum sampled wet runout because the late
native pond is absent in their propagated solutions.

| Criterion | 10 m uniform | 10–20 m adaptive | Budget |
| --- | ---: | ---: | ---: |
| Maximum sampled runout error | 27.01% | 26.87% | <= 10% |
| Peak solid speed error | 0.48% | 0.48% | <= 20% |
| Peak fluid speed error | 1.32% | 1.32% | <= 20% |
| Maximum-depth footprint IoU | 0.75991 | 0.75918 | >= 0.70 |
| Depth NRMSE | 8.49% | 8.49% | <= 20% |
| Solid-fraction MAE | 0.333 pp | 0.334 pp | <= 10 pp |
| Phase-volume budget | 1.03e-15 | 1.20e-15 | <= 1e-6 |

Both endpoints are dry. The complete uniform/adaptive mesh comparison
passes its footprint and maximum-runout criteria (IoU 0.99619 and
0.194% relative runout difference). The refined 5 m uniform candidate
completed the 35 s stage in 19065 steps and 6667.8 s cumulative wall.
All six reference gates pass: runout 1.20%, solid/fluid peak-speed
errors 1.97%/1.98%, maximum-depth IoU 0.84477, NRMSE 6.26%, fraction
MAE 0.202 pp, phase budget below 8.75e-16. The exact 35 s checkpoint
is retained for the accelerated continuation. Coarse results remain
preserved, including the failed full-duration runout gates.

## Sparse regular reference transport

Late reference-scale runs contain a large rectangular wet-history box
and a much smaller set of cells above the native numerical cutoff. A
regular active-tile transport mesh retains every above-cutoff cell and
its dry tile halo. The unselected cells retain their exact dense-raster
state and inventory. The sparse regular limiter preserves the original
face ordering, distances and arithmetic. Characteristic diagnostics
still account for every mixed state, including dormant cells. Within
an observational run, only cells whose state or neighbouring limited
gradient could have changed require reevaluation; the cache resets at
each yielded output. Standalone steps and arbitrary callbacks use the
full diagnostic population. The source-free float64 Numba uniform
reference shared-face profile uses this path; other existing profiles
retain their established transport path.

The current 5 m 35 s checkpoint was replayed independently for 21
consecutive steps with the previous accelerated and the new sparse
implementation. Time steps, all six conserved fields, phase budgets,
historical maxima, and nonhyperbolicity diagnostics are numerically
identical. With four Numba threads, the measured step-time speedup is
1.76× (14.94 versus 8.50 s for 20 timed steps). Earlier late and refined
checkpoint prototypes also compare the complete invalid-characteristic
masks exactly. The original and migrated checkpoint directories and
both numerical revisions are preserved in the migration record:

- Previous candidate: `production-native-face-cfl-signed-5m-pilot`.
- Continued candidate: `production-native-face-cfl-signed-5m-full-sparse`.
- Proof: `5m-35-sparse-migration-proof.json` in the local benchmark output.

The full HDF5 regression passes 203 tests, with one optional Semeru
terrain skip. The 52 circular-import checks, 41 focused solver checks,
ruff and ty all pass. The actual continuation starts from the exact
35 s comparison frame and automatically evaluates 50 and 150 s gates.
An initial Windows output-file lock during the frame check was resolved
by restarting from the intact 35 s checkpoint. The resumed output
matches the preserved original frame exactly.

The 5–10 m adaptive pilot completes the 15 s stage in 3969 steps and
408.0 s. All reference gates pass, with runout error 2.34%, footprint
IoU 0.97272, depth NRMSE 5.18%, peak speed errors 2.58%/2.66% and
phase budget below 4.38e-16. Its same-grid 5 m mesh comparison
against the migrated uniform prefix passes all gates: identical
wet-area footprint (IoU 1.0), zero runout difference, and maximum
depth RMSE 0.000609 m. The initial comparison used the preserved
old-revision uniform directory and was correctly rejected by the
provenance check. The migrated uniform directory carries the same
numerical revision and the exact preserved frames. The 25 s
adaptive continuation is active.

The refined adaptive 25 s stage also passes all six native field gates
and all three same-grid mesh gates. The 10449-step history takes 1982.2 s
cumulative wall. Runout error is 1.46%, solid/fluid peak-speed errors
1.59%/0.16%, maximum-depth footprint IoU 0.89657, depth NRMSE 5.98%,
solid-fraction MAE 0.206 pp and phase budget <= 5.84e-16. The migrated
uniform comparison has IoU 0.999941, zero final and maximum sampled
runout difference and maximum-depth RMSE 0.000590 m. The reports are
`production-native-face-cfl-signed-amr-5m-pilot-25-report/metrics.json`
and `production-signed-5m-mesh-25-report/mesh-metrics.json`. The exact
25 s adaptive checkpoint resumes toward 35 s with unchanged gates.

The read-only 40 s report of the sparse uniform continuation passes
all six reference field gates. Runout error is 1.30%, solid/fluid
peak-speed errors 0.75%/1.91%, maximum-depth footprint IoU 0.80607,
depth NRMSE 6.53% and solid-fraction MAE 0.218 pp. The phase-budget
bound through 42 s is <= 1.03e-15. The report is
`production-native-face-cfl-signed-5m-full-sparse-40-report/metrics.json`;
the formal 50 s stage continues without changes to the solver or gates.

A read-only thread-scaling check from the frozen 5 m 35 s state
compares four and eight Numba threads for 21 steps. The state, time
steps, phase budgets, historical maxima and characteristic diagnostics
are identical. Twenty timed steps with both long runs active take
11.64 s with four threads and 12.55 s with eight. Keep four threads;
see local `5m-35-thread-check.json` and the two detailed captures.

The refined adaptive 35 s stage passes all six native reference
criteria: 1.20% runout error, 1.95%/1.93% solid/fluid peak-speed errors,
maximum-depth footprint IoU 0.84506, depth NRMSE 6.26%, solid-fraction
MAE 0.202 pp and phase budget <= 7.30e-16. It takes 19065 steps and
8668.1 s cumulative wall. The same-grid mesh comparison passes all
three gates, with footprint IoU 0.999525, zero final and maximum sampled
runout difference and maximum-depth RMSE 0.002345 m. Reports:
`production-native-face-cfl-signed-amr-5m-pilot-35-report/metrics.json`
and `production-signed-5m-mesh-35-report/mesh-metrics.json`.
The full adaptive supervisor confirms the passing stage and waits for
the uniform 50 s reference gate before continuing from its exact 35 s
checkpoint.

The refined uniform 50 s gate passes all six reference field criteria
and the phase budget. The full-domain 33828-step run takes 16667.2 s
cumulative wall. Runout error is 3.30%, solid/fluid peak-speed errors
3.82%/1.91%, maximum-depth footprint IoU 0.78225, depth NRMSE 6.75%,
solid-fraction MAE 0.235 pp and phase budget <= 1.20e-15. Report:
`production-native-face-cfl-signed-5m-full-sparse-50-report/metrics.json`.
The uniform 150 s continuation and adaptive 50 s continuation both
start from their exact verified checkpoints. Full-duration dry-endpoint
runout acceptance remains the outstanding gate.

A further profile of twenty cached reference steps from the frozen
35 s state separates transport (2.64 s), shared-face time-step work
(1.43 s), characteristic diagnostics (1.55 s) and maxima (1.36 s).
An isolated changed-cell maxima prototype retains exact state and
historical maxima over 21 steps. Timed step work is 9.01 s versus
9.34 s with the current solver (1.04x). The modest improvement does
not warrant a new numerical revision during the ongoing full-duration
runs. The local proof is `5m-35-sparse-maxima-prototype.json`.

## Experimental completion and deferred full-history screening

On 21 December the owner deferred the costly refined 150 s benchmark and
approved completion of the experimental implementation. The two live jobs
and report supervisor were stopped after confirming their exact checkpoint
signatures, step counters, phase budgets and matching float32 output frames.
The uniform paused at 58 s (42618 steps); the adaptive paused at 43 s
(26702 steps). Separate hash-verified backups, the original numerical source
snapshot and the pause record are retained under
`paused-refined-colima-20261221-002007/` in the local benchmark output.

The final read-only field reports pass every gate:

| Criterion | Uniform 58 s | Adaptive 43 s | Limit |
|---|---:|---:|---:|
| Runout error | 2.19% | 2.01% | <= 10% |
| Solid/fluid peak errors | 4.11% / 1.91% | 1.13% / 2.75% | <= 20% each |
| Maximum-depth IoU | 0.77365 | 0.79086 | >= 0.70 |
| Depth NRMSE | 6.89% | 6.63% | <= 20% |
| Solid-fraction MAE | 0.229 pp | 0.225 pp | <= 10 pp |
| Phase budget | 1.46e-15 | 1.03e-15 | <= 1e-6 |

The 43 s same-grid mesh comparison also passes all gates: IoU 0.997167,
zero runout difference and maximum-depth RMSE 0.002984 m. Reports are
`production-native-face-cfl-signed-5m-full-sparse-58-report/metrics.json`,
`production-native-face-cfl-signed-amr-5m-pilot-43-report/metrics.json` and
`production-signed-5m-mesh-43-report/mesh-metrics.json`.

The normal application path now uses signed normal stress and the shared-face
CFL for explicit reference-scale materials. Two direct-versus-scenario
regressions pass, alongside the full backend suite (205 passed, one optional
terrain skip), 52 circular-import checks, ruff, ty and the frontend build.
The source digest changes from `8413d4d6bf3e8166015f442fbf1dc1db218c0fc24d7de2ed13c151344e6b2531`
to `087efd3cea14a75d334989f047ab19c6e486094e997a76e7a8124cc93aec9baa`.
Independent 11-step replays from both frozen checkpoints verify exact state,
time-step, phase budget, maxima, AMR refinement and characteristic equality.
The original candidates are retained; the derived `production-native-face-cfl-signed-5m-resume`
and `production-native-face-cfl-signed-amr-5m-resume` directories carry the
new digest. Resume commands and deferred scientific limits are documented
in [verification](Pitman-Le-Verification.md).
