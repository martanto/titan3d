# Pitman–Le verification — 21 December 2026

> Commit hashes, branches and pull requests named here belong to the history before 24 December 2026, which is not in
> this repository.

**Status: experimental implementation complete; full-duration refined Colima
acceptance deferred.** The analytical, per-step operator, software, short
field-comparison and mesh-consistency checks pass. The original Titan2D
4.2.0 Colima reference and the corrected 10 m uniform and 10–20 m adaptive
candidates completed 150 simulated seconds. Both corrected candidates pass
five of six field criteria and their mesh comparison; maximum wet runout
exceeds the 10% limit. The refined 5 m uniform and 5–10 m adaptive candidates
pass every planned stage through 50 s and 35 s respectively, and read-only
comparisons pass at the final paused times of 58 s and 43 s. The final 150 s
refined comparisons were deferred on 21 December to complete the experimental
feature within the available time. The original acceptance limits remain in
the [plan](Roadmap-2-Two-Phase.md).

On 23 December 2026 a new uniform 5 m run was stopped at 49 s, because two-phase
flow can now run in the original Titan2D. It passed all six checks at 47 s. See
F1 in the [parity plan](PLAN-Titan2D-Parameters.md).

The [native operator audit](Pitman-Le-Operator-Audit.md) checks the original
per-step calculations and the [interface and terrain audit](Pitman-Le-Interface-Audit.md)
records the corrected results and native complex-characteristic regimes.
The earlier benchmark history below is retained for comparison.

## Latest Colima screening

All cases use the 0.1 m wet-depth threshold. For a dry 150 s reference endpoint,
the final relative runout error is undefined; the contract requires both
endpoints dry and compares maximum sampled runout over 0–150 s. For the
shorter wet endpoints, compare their final wet runout.

| Criterion | Limit | 10 m uniform, 150 s | 10–20 m adaptive, 150 s | 5 m uniform, 58 s | 5–10 m adaptive, 43 s |
|---|---:|---:|---:|---:|---:|
| Runout error | ≤ 10% | **27.01%** | **26.87%** | 2.19% | 2.01% |
| Solid peak speed error | ≤ 20% | 0.48% | 0.48% | 4.11% | 1.13% |
| Fluid peak speed error | ≤ 20% | 1.32% | 1.32% | 1.91% | 2.75% |
| Maximum-depth footprint IoU | ≥ 0.70 | 0.75991 | 0.75918 | 0.77365 | 0.79086 |
| Depth NRMSE | ≤ 20% | 8.49% | 8.49% | 6.89% | 6.63% |
| Solid-fraction MAE | ≤ 10 percentage points | 0.333 | 0.334 | 0.229 | 0.225 |
| Phase-volume budget (float64) | ≤ 1e-6 | 1.03e-15 | 1.20e-15 | 1.46e-15 | 1.03e-15 |

At 150 s both corrected coarse candidates are dry and their full mesh
comparison passes (IoU 0.99619, maximum runout difference 0.194%). At 43 s
the refined mesh comparison passes (IoU 0.997167, zero runout difference,
maximum-depth RMSE 0.002984 m).
Controlled 5 m and 2.5 m replays starting at the native 130 s state recover
the late downstream pool's maximum runout within 10%; their diagnostic
intervals do not establish full-history predictive agreement. The original
reference itself exhibits complex directional characteristic roots in the
audited late states. The dimensional model retains its hyperbolicity guard;
the explicit reference-scale experimental profile records the violations.

### Deferred verification and saved states

The long refined runs have been stopped at consistent, exact saved states.
The uniform candidate has 58 s and 42618 steps; the adaptive candidate has
43 s and 26702 steps. Maximum phase-volume errors are 1.46e-15 and 1.03e-15.
Both original histories, the numerical revision and the matching frame,
checkpoint, manifest and stage-journal SHA-256 hashes are preserved locally in
`backend/tests/out_pitman_le/paused-refined-colima-20261221-002007/`.
All prior reports remain available. The deferred release criteria are the
refined 150 s runout and field/mesh comparisons and the optional 300 s Semeru
case when its terrain is available. Full-duration runout and scientific
well-posedness remain unverified.

To allow future continuation with the finalized application integration,
both paused checkpoints were independently replayed for 11 consecutive
steps with the original and final numerical revision. All state arrays,
time steps, phase budgets, maxima and characteristic diagnostics are
identical. Separate migrated candidates preserve the original histories
and carry the final numerical revision. The original checkpoints and their
hash-verified backups remain available.

| Candidate for resuming | Time | Steps |
|---|---:|---:|
| `production-native-face-cfl-signed-5m-resume` | 58 s | 42618 |
| `production-native-face-cfl-signed-amr-5m-resume` | 43 s | 26702 |

When the full-duration research benchmark is resumed, from `backend/` use
the migrated candidate directories with the staged verifier:

```powershell
uv run --with h5py python tests/pitman_le_staged_verify.py tests/out_pitman_le/production-native-face-cfl-signed-5m-resume --stages 15 25 35 50 150
uv run --with h5py python tests/pitman_le_staged_verify.py tests/out_pitman_le/production-native-face-cfl-signed-amr-5m-resume --stages 15 25 35 50 150
```

The final same-grid mesh comparison uses the resumed candidates after both
histories reach 150 s:

```powershell
uv run python tests/pitman_le_mesh_parity.py tests/out_pitman_le/production-native-face-cfl-signed-5m-resume tests/out_pitman_le/production-native-face-cfl-signed-amr-5m-resume tests/out_pitman_le/production-signed-5m-mesh-150-report --until 150
```

## Equation and software checks

The [numerical design](Pitman-Le-Design.md) documents the direct audit of
Titan2D's `element2.C`, `integrators.C`, `integrators.h` and `properties.h`
at v4.2.0, including the full-depth fluid momentum convention and original
nondimensional drag and characteristic-speed calculation. The code tests
independently translate the source expressions to SI and compare both flux
directions, wave bounds, terrain source terms and drag. Reference scales
are explicit parameters. They select the upstream numerical convention,
including its dimensional discrepancy in the terminal-speed calculation.

| Check | Outcome |
|---|---|
| Source-expression, reference operator and application profile comparisons | Pass, 27 tests |
| Analytical drag, 5 s, dt = 0.1 / 0.05 / 0.025 s | Pass, relative slip error ≤ 1e-10 and momentum invariant within 1e-12 |
| Pure-fluid time convergence, 20 s, CFL 0.4 / 0.2 / 0.1 | Pass, L2 depth differences to CFL 0.05 of 0.004668 / 0.001977 / 0.000655 m across the same grid (65 / 130 / 259 steps, fine reference 518) |
| Mixed phase outflow, 5 s, float64 | Pass, maximum per-phase budget error 3.04e-16 |
| Mixed phase outflow, 5 s, float32 | Pass, maximum per-phase budget error 6.93e-8 |
| Hydrostatic rest, phase injection, discrete eigenvalue audit, dynamic AMR transfer | Pass |
| NumPy/Numba and fully refined AMR agreement | Pass within predeclared 1e-5 tolerance |
| Backend regression suite | 205 passed, 1 skipped (optional Semeru terrain) |
| Cached uniform and adaptive active windows | Full-domain parity tests pass on synthetic moving fronts, source injection, source and outflow budgets, and historical phase maxima |
| Exact benchmark restart | Pass, bitwise identical resumed uniform and AMR states, phase budget and historical phase maxima; real Colima CLI resume from 1 to 2 s |
| Ruff, ty, circular imports (52 tests), schema staleness | Pass |
| Frontend API generation, TypeScript and Vite build | Pass (existing chunk-size warning) |
| Browser workflow | Real 2 s Colima upload/setup/run/results in uniform and AMR modes, phase legend, phase export links, presenter mode and desktop/mobile light/dark captures; no console errors. Model guide has the existing Three.js Clock deprecation warning |
| Impeccable detector | Zero findings in modified UI modules |

The 1e-10 drag assertion checks the closed-form relaxation on tiny arrays
and takes fractions of a second. The agreed 1e-6 float64 and 1e-5 float32
phase volume budget tolerances apply to full simulations.

## Matched Colima configuration

The native `colimacoarse` terrain covers 18.68 × 18.72 km in EPSG:32613.
The 20 m raster has 934 × 936 cells. The 10 m candidate bilinearly resamples
that terrain on the same bounds. Both use the paraboloid specified by the
original example (30 m peak, 55 m radius, centre 644956 E / 2157970 N,
70% solid, zero release speed), 27°/37° basal/internal friction, density
2700/1200 kg/m³, viscosity 0.1 Pa s, diameter 5 mm, gravity 9.8 m/s²,
the original length scale 4000 m and automatic height scale about 52.24 m.
The analytic pile volume is about 142550 m³; different discretisations
give slightly different initial volumes. Phase budgets use each solver's
discrete initial volume. The reference uses original first-order AMR;
titan3d uses first-order HLL and conservative phase mass updates at CFL 0.4.

### Actual reference mesh resolution

The 20 m DEM spacing and Titan2D's computational leaf spacing differ. The
native HDF5 leaf areas reveal an area-equivalent finest cell width of
3.671 m for the official `number_of_cells_across_axis=16` AMR setting.
Many wet leaves use that spacing throughout the original simulation.
For example, at 25 s, 12,952 of 16,074 wet leaves (80.6% by count) have
width 3.671 m, representing about 37% of the native wet area. The 20 m
and 10 m candidates are therefore coarser than the finest original cells.

| Time (s) | Wet leaves | At 3.671 m | At 7.341 m | At ≥ 14.682 m |
|---:|---:|---:|---:|---:|
| 0 | 255 | 169 | 67 | 19 |
| 10 | 5,560 | 4,345 | 1,152 | 63 |
| 20 | 12,597 | 9,280 | 2,959 | 358 |
| 25 | 16,074 | 12,952 | 2,576 | 546 |
| 50 | 6,842 | 5,291 | 1,356 | 195 |
| 90 | 12 | 11 | 1 | 0 |
| 134 | 3 | 3 | 0 | 0 |
| 150 | 0 | 0 | 0 | 0 |

Wet cells use the agreed total-depth threshold of 0.1 m. This native
resolution difference is a possible contributor to numerical diffusion
and long-duration footprint discrepancies. The comparison still projects
both outputs onto the same 20 m raster and retains the original acceptance
criteria. The report helper saves the native leaf-width census separately
in `reference-native-resolution.json` for each shared output time.

Titan2D ran in Linux Docker (`titan3d-pitman-le-titan2d:4.2.0`) using the
official v4.2.0 portable binary and the GRASS dataset. It completed 150 s,
44,552 steps, in about 65 min 31 s. The run retained 195 HDF5 restart files,
including shared 1 s outputs and additional iteration checkpoints.
The comparison reads all six state components, excludes covered/inactive
parents, and conservatively projects both phase depths onto the native
20 m grid. Wet threshold is total thickness > 0.1 m, phase-speed masking
requires equivalent phase depth > 0.001 m, and maximum-depth maps sample
the shared 1 s outputs. Concentration error is the mean of per-time MAEs
on mutually wet comparison cells. Normalized RMSE divides the L2 depth
error on the wet union by the L2 reference depth there. Runout and speeds
are measured from the native solver states; phase volume is integrated
over the native cell areas. Reference output has no separate every-step
phase mass/outflow ledger, so the candidate's balance check uses its own
discrete releases and integrated outflow.

### Provenance

| Artifact | SHA-256 |
|---|---|
| Titan2D v4.2.0 source archive | `3cfd1c7891ac245a7cba336e4d6958529c2f548f0a18d3829c1ce39cf3097668` |
| Official Linux v4.2.0 binary archive | `4d173502994dc745eaa9392f1e914175fd4a7f0b8b01c3e3fa1ad677e167befc` |
| Executed `bin/titan` | `d7c355954f03128b0e033a9a33b6ca9a3c5eaffb8d84bb82aa87bbdf75c79784` |
| Executed reference input.py | `a82024a32aa8ac23781048ada320eb633b6c7d7a65dd0f39dc389df3fecf2197` |
| Converted native GeoTIFF | `d744075d3bd52ad7e2a3e6173c452a500aa8328c1416805535cc40d2df60ab8f` |

The executed input is preserved verbatim under the local output directory;
`tests/pitman_le_titan2d.py` contains the same settings with formatted Python.

## Comparison results

| Metric | Budget | 20 m 0–10 s | 10 m 0–10 s | Cropped AMR 0–10 s | 20 m 0–95 s |
|---|---:|---:|---:|---:|---:|
| Final runout relative error | ≤ 10% | **13.98%** | 9.41% | 9.41% | **Undefined** |
| Peak solid speed relative error | ≤ 20% | 13.68% | 9.41% | 9.41% | **23.87%** |
| Peak fluid speed relative error | ≤ 20% | 18.13% | 13.20% | 13.20% | **21.54%** |
| Sampled maximum-depth footprint IoU | ≥ 0.70 | **0.628** | 0.776 | 0.776 | **0.374** |
| Sampled maximum depth normalized RMSE | ≤ 20% | 17.26% | 9.43% | 9.43% | **28.66%** |
| Solid fraction MAE (percentage points) | ≤ 10 | 1.03 | 0.65 | 0.65 | 1.59 |

The 95 s reference has zero cells deeper than 0.1 m, while the candidate
still has 577 such comparison cells, with runout 6588 m. A relative error
with zero reference runout is undefined and fails the screening. Maximum
runout over the shared 0–95 s prefix differs by 17.35%. Peak-depth bias is
−0.070 m and RMSE 0.233 m on the wet union. At 95 s reference solid/fluid
volumes are 102231/44470 m³, and candidate volumes are 100567/43100 m³.
The saved candidate prefix contains 96 shared states, but its process
stopped before 150 s and it lacks the final manifest. Its completed-time
and every-step phase budget therefore remain unverified. The subsequent
full 150 s run updated its exact checkpoint and manifest after each saved frame
and reproduces all 96 saved prefix states bitwise. At the full 150 s
Titan2D reference endpoint maximum depth is
0.07880 m, so its wet area and runout at threshold 0.1 m are both zero.
Its final solid/fluid volumes are 105284/46143 m³. The planned relative
final-runout metric has an undefined denominator at this endpoint;
maximum sampled runout is also reported to quantify travel over time.
Across the 151 integer output times, reference maximum sampled runout is
9966 m at 134 s and peak solid/fluid speeds are 137.13/133.95 m/s under
the stated wet-depth masks. Initial reference solid/fluid volumes were
99223/42524 m³. `reference/reference-summary.json` and
`reference/reference-time-series.csv` preserve these measurements.

### Completed 150 s uniform 20 m benchmark

The extended benchmark started at 13:40 ICT and completed at 15:58 ICT
on 18 December, in 8217.22 s (about 2 h 17 min). It ran the numerical
code at checkpoint `4f0bb2e` and the comparison used all 151 common integer
output times. The final saved float32 raster matches the corresponding
exact float64 checkpoint after conversion, all saved phase depths are
nonnegative, and all saved states are finite. Peak process RSS was
514 MiB. The per-step phase volume budget errors were 4.34e-16 (solid)
and 5.06e-16 (fluid), with zero outflow. The final manifest records
17,213 steps with complex characteristics out of 17,215 total.

| Screening metric | 20 m, 0–150 s | Budget |
|---|---:|---:|
| Final runout relative error | **Undefined** | ≤ 10% |
| Peak solid speed relative error | **23.87%** | ≤ 20% |
| Peak fluid speed relative error | **21.54%** | ≤ 20% |
| Sampled maximum-depth footprint IoU | **0.365** | ≥ 0.70 |
| Sampled maximum-depth normalized RMSE | **29.28%** | ≤ 20% |
| Solid fraction MAE (percentage points) | 1.59 | ≤ 10 |

| Quantity | Titan2D 4.2.0 | titan3d uniform 20 m |
|---|---:|---:|
| Maximum sampled runout | 9965.5 m (134 s) | 7928.5 m (147 s) |
| Peak sampled solid speed | 137.13 m/s | 104.39 m/s |
| Peak sampled fluid speed | 133.95 m/s | 105.10 m/s |
| Maximum-depth footprint area on common raster | 4.672 km² | 4.199 km² |
| Final wet area | 0 km² | 0.2412 km² |
| Final runout (wet threshold 0.1 m) | 0 m | 7912.2 m |
| Final maximum depth | 0.07880 m | 0.81084 m |
| Final solid volume | 105284 m³ | 100567 m³ |
| Final fluid volume | 46143 m³ | 43100 m³ |

The maximum sampled runout error is 20.44%, a supplementary measure because
the approved final-time relative runout criterion remains undefined. The
sampled maximum-depth RMSE is 0.234 m, MAE 0.142 m and bias −0.059 m.
The final wet-union depth RMSE is 0.241 m. The common-raster footprint IoU
of 0.365 indicates significant differences in the downstream inundation
pattern. The reference phase inventories grow by roughly 6.1% (solid)
and 8.5% (fluid) from their initial HDF5 states. The reference lacks an
independent per-step phase ledger. The candidate preserves its discrete
release volumes to roundoff.

The complete report, maps, CSV and native resolution histogram are saved in
`backend/tests/out_pitman_le/uniform-20m-full-report/`. The candidate manifest,
final exact checkpoint, all frame arrays and integrity check are in
`uniform-20m-full/` under the same test-output directory. The 20 m
long-duration result fails scientific screening. At this checkpoint the
10 m and AMR 150 s comparisons and investigation of model behaviour were
still open; the latest corrected results are given above.

The subsequent [stepwise error trace](Pitman-Le-Error-Trace.md) evaluates
all 151 matched output times, separating instantaneous errors from the
cumulative screening metrics. It also identifies an important limitation
of the reported concentration MAE. Only 43 frames (0–42 s) have mutually
wet raster cells; after 42 s no new concentration comparison is defined.
The short 5 m pilot and same-state face-operator audit help identify the
resolution and numerical components to investigate next.

| Candidate | Steps | Wall time | Max per-phase budget error | Complex-characteristic steps |
|---|---:|---:|---:|---:|
| 20 m, 10 s | 414 | 12.07 s | 3.38e-16 | 412 |
| 10 m, 10 s | 901 | 55.78 s | 4.39e-16 | 899 |
| 10–20 m AMR, 10 s, cropped | 901 | 50.65 s | 5.12e-16 | 899 |
| 10 m, 20 s | 2943 | 326.01 s | 5.12e-16 | 2941 |
| 10–20 m AMR, 20 s, full domain | 2943 | 359.31 s | 5.12e-16 | 2941 |
| 10 m, 25 s, optimised | 4461 | 644.09 s | 5.12e-16 | 4459 |
| 20 m, 150 s, optimised | 17215 | 8217.22 s | 5.06e-16 | 17213 |

The longer 10 m uniform pilot also meets all six screening thresholds.

| Metric | 10 m uniform, 0–20 s | 10–20 m AMR, 0–20 s | 10 m uniform, 0–25 s | Budget |
|---|---:|---:|---:|---:|
| Final runout relative error | 1.55% | 1.55% | 1.09% | ≤ 10% |
| Peak solid speed error | 10.78% | 10.78% | 13.84% | ≤ 20% |
| Peak fluid speed error | 9.62% | 9.62% | 11.92% | ≤ 20% |
| Sampled maximum-depth footprint IoU | 0.858 | 0.858 | 0.857 | ≥ 0.70 |
| Sampled maximum-depth normalized RMSE | 14.16% | 14.16% | 15.38% | ≤ 20% |
| Solid fraction MAE (percentage points) | 0.69 | 0.69 | 0.72 | ≤ 10 |

Runout at 20 s was 1225 m in Titan2D and 1244 m in titan3d. Sampled
maximum-depth RMSE was 0.288 m with bias −0.075 m. Peak process RSS was
about 1.36 GiB including raster outputs; no phase outflow was recorded.
At 25 s the optimised candidate runout was 1693 m versus 1712 m in
Titan2D, with maximum-depth RMSE 0.248 m and bias −0.069 m. The calculation
needed 644 s (10 min 44 s); peak process RSS was about 1.40 GiB and no
phase outflow was recorded. The 25 s run predates the exact checkpoint
file support, so it retains comparison states and its final manifest.
The 10 m result demonstrates substantial improvement in early-time
footprint similarity as resolution increases. Long-duration behaviour
remains unresolved, and the 20 m candidate diverges after about
30–40 s. Reference solid/fluid inventories increase across the later
restart snapshots; the report retains the unmodified reference states.

The cropped AMR pilot uses a 142 × 142 finest-cell window centred on the
release and aligned with the original coarse grid, with no phase outflow
through the crop boundary. Peak observed RSS was about 257 MiB. Its 11
saved float32 states are identical to the matching full-domain 10 m
uniform states (maximum absolute difference zero); footprint IoU is 1,
and runout difference is zero. The initial full-domain AMR attempt was
interrupted after its initial frame because of the high cost of evolving
dry leaves. An active-window implementation subsequently completed the
full-domain 20 s pilot. Its maximum-depth footprint matches the uniform
candidate (IoU 1.0, normalized RMSE 4.74e-8, maximum depth difference
0.000151 m); final runout difference is zero. Both are within the agreed
AMR-versus-uniform budgets. Peak process RSS was about 1.38 GiB. Timings
include concurrent test workloads, and longer-duration AMR accuracy and
cost remain open. The improved uniform active-window approach reproduced
every saved state of the original full-domain 10 m pilot through 20 s
exactly, taking about 304 s for that prefix.

### Hyperbolicity and scientific interpretation

The strictly dimensional profile rejects a Colima state with complex
directional characteristics at about 0.056 s. An independent NumPy
eigenvalue calculation confirmed the complex roots. The explicit reference
scaling profile permits the original numerical experiment and records the
violations. Maximum affected depths reach 4.86 m on the 20 m pilot and
6.36 m on the 10 m pilot. Passing an early-time footprint or mass-volume
criterion cannot establish well-posedness. Full scientific verification
requires resolving and assessing the regime and the longer-run discrepancy.

The initial four-hour benchmark suite included the original reference,
a partial 20 m candidate and 10–25 s refinement/AMR pilots. The extended
run supplied the 150 s uniform 20 m comparison. Subsequent corrected
10 m uniform and 10–20 m adaptive 150 s comparisons isolated the late
runout failure. The refined full-history acceptance and Semeru 300 s case
are deferred as described above. Semeru terrain was unavailable in this
worktree.

## Reproduce and inspect

Follow [Colima terrain conversion](Colima-Example.md#two-phase-pitmanle-example).
The retained original reference and candidate results are in
`backend/tests/out_pitman_le/` (ignored local test artifacts). The existing
[Docker setup](Colima-Comparison.md#reproduce-on-windows-with-docker-desktop)
can be used with the two-phase input and the native GRASS DEM mount.
From the repository root on Windows, with the previously extracted
portable distribution and source archive:

```powershell
$root = Join-Path $PWD 'backend/tests/out_pitman_le'
$dem = Join-Path $root 'toolchain/titan2d-4.2.0/share/titan2d_examples/dem'
docker build -t titan3d-pitman-le-titan2d:4.2.0 -f backend/tests/colima_runtime.Dockerfile backend/tests
New-Item -ItemType Directory "$root/reference-new" | Out-Null
Copy-Item backend/tests/pitman_le_titan2d.py "$root/reference-new/input.py"
docker run --rm --mount "type=bind,source=$root,target=/work" --mount "type=bind,source=$dem,target=/dem,readonly" -w /work/reference-new titan3d-pitman-le-titan2d:4.2.0 bash -c '/work/toolchain/titan2d-v4.2.0/bin/titan -nt 4 input.py > run.log 2>&1'
```

The report helper reads the preserved `reference/restart/` directory.
From `backend/`:

```powershell
uv run python tests/pitman_le_colima.py --dx 20 --duration 150 --output tests/out_pitman_le/uniform-20m-new
uv run python tests/pitman_le_colima.py --dx 10 --duration 10 --output tests/out_pitman_le/pilot-10m-new
uv run python tests/pitman_le_colima.py --dx 10 --duration 10 --amr --window-radius 700 --output tests/out_pitman_le/pilot-amr-new
uv run --with h5py --with matplotlib python tests/pitman_le_report.py tests/out_pitman_le/pilot-10m-new tests/out_pitman_le/pilot-10m-new-report --until 10 --figures
```

New runs write an exact `checkpoint.npz` beside the display frames. Resume
the same case with the same settings and numerical version, for example:

```powershell
uv run python tests/pitman_le_colima.py --dx 10 --duration 150 --resume --output tests/out_pitman_le/pilot-10m-new
```

The checkpoint preserves phase state, time, step, volume ledger, diagnostic
counts, historical maxima and adaptive mesh ownership. The earlier 95 s
prefix consists of float32 comparison frames; use a newly checkpointed
run for exact long-duration verification. New manifests and restart signatures
include the numerical-source SHA-256, full material and solver parameters,
the pile definition and HLL variant. Older numerical checkpoints cannot be
resumed under the corrected operators.

The `pilot-report`, `pilot-10m-report`, `pilot-amr-window-10m-report`,
`pilot-10m-20s-report`, `pilot-amr-full-20s-report`, `pilot-10m-25s-report`,
`prefix-95-report` and `uniform-20m-full-report` directories
contain metrics JSON, time-series CSV,
maximum-depth comparison NumPy arrays, depth/difference maps and time
curves. Retain the original reference for subsequent comparisons.
