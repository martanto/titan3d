# Original Titan2D engine in titan3d

The optional **Original Titan2D 4.2.0** engine executes the official Linux
portable binary with its first- or second-order solver and multilevel AMR.
It is the reference for checking the
[Titan2D method](Titan2D-Coulomb-Parity.md), the Python engine.

It is also the recommended engine for two-phase flow.

## Supported configuration

- Single-phase Coulomb with Savage–Hutter pressure and valid basal/internal
  angles, or Voellmy–Salm (μ, ξ) with hydrostatic pressure, which is what
  Titan2D uses for it. Directional curvature is always on.
- Cylinder or paraboloid piles, circular or elliptical, with an optional initial speed; vents, or both. Vents always decay
  linearly to zero. The app converts their direction from clockwise-from-north
  to Titan2D's counter-clockwise-from-east. Something must be released at 0 s: Titan2D stops at once otherwise, so
  the app rejects a scenario whose vents all start later and which has no pile.
- Native adaptive mesh, with the original `number_of_cells_across_axis`
  control. The default is 16; the original Colima case uses first order.
- `numerics.order: second` for Coulomb. Titan2D 4.2.0 can crash when it is combined with vents; see the
  [comparison](Titan2D-Sources-Comparison.md#second-order).
- North-up, square-pixel, single-band GeoTIFF with finite elevations in
  the release's local UTM CRS. Prepare geographic DEMs as projected rasters
  before selecting the native engine. The input DEM is supplied to Titan2D
  directly; the display raster is independently prepared.
- `numerics.dx` controls the output raster spacing, and the requested
  physical domain comes from the release anchor and extents. Native GIS
  `region_limits` selects a subdomain if necessary. The original
  `createfunky.C` preprocessor trims 9.8% of the GIS region width from each
  side, and analogously in y. The app validates that pile and vent footprints and
  output coverage fit this interior.
- Two-phase flow (piles only, one solid fraction, no initial speed) and
  Pouliquen–Forterre friction are supported; see F5 in [the plan](PLAN-Titan2D-Parameters.md). The native engine uses its own pressure, timestep, dry
  threshold, curvature and mesh; leave Python numerics at their defaults.

## Install Docker and the toolchain

The [README](Installation.md#install-the-original-titan2d-engine-optional) has the short version.

The standard Python application runs without Docker. The official Titan2D
binary is a Linux program, so native execution needs a Docker engine; the
Docker command-line client alone is not enough. Run once from `backend/`:

```powershell
uv run titan3d titan2d setup
```

It lists what is present and then handles only what is missing:

| Requirement | If missing |
|---|---|
| Docker | Asks, then installs it: Docker Desktop with winget on Windows, Colima and the Docker client with Homebrew on macOS, Docker's official script on Linux. Without a package manager it shows the download page |
| Docker running | Asks, then starts it |
| Runtime image | Downloads Ubuntu 18.04 at a pinned digest |
| Titan2D 4.2.0 | Downloads the runtime package (51 MB), checks its SHA-256 and extracts it to `output/titan2d-toolchain/` |

- `--check` only reports, and exits with 1 if something is missing. The **System** page shows the same checklist,
  with what to do for each item, and `GET /api/v1/system` returns it as `titan2d`.
- `--yes` installs and starts Docker without asking, for scripts. On Windows it
  also accepts the Docker Desktop licence terms.
- `--archive FILE` uses a runtime package you have already downloaded.
- On Windows, installing Docker Desktop may need a restart. Run setup again in a
  new terminal afterwards.
- On Linux, add yourself to the `docker` group if Docker reports that permission
  is denied: `sudo usermod -aG docker $USER`, then log in again.
- On macOS, Colima shares only your home folder with containers, so keep the
  project there. **Setup has not been tested on macOS**; Apple Silicon runs the
  x86-64 binary through emulation, which is slower.

The runtime package holds the unmodified `titan` binary and only the libraries
and Python files it loads, taken from the
[official release](https://github.com/TITAN2D/titan2d/releases/tag/v4.2.0),
plus the OpenMP library and licences. `SOURCE.txt` inside lists the origins.
Maintainers rebuild it with `backend/scripts/build_titan2d_runtime.py`.

| File | SHA-256 |
|---|---|
| Runtime package | `290d86222e2be7212605f516eb1dbfa56b312f8fd92f2adc6a62f24763a82e54` |
| Official archive it is built from | `4d173502994dc745eaa9392f1e914175fd4a7f0b8b01c3e3fa1ad677e167befc` |
| `bin/titan` | `d7c355954f03128b0e033a9a33b6ca9a3c5eaffb8d84bb82aa87bbdf75c79784` |

Before each run the worker checks the installed package and the binary, and
resolves the image to its immutable local ID. The application uses h5py to
import the native results; `uv sync` installs it automatically.

Server settings (process environment or project-root `.env`):

| Setting | Default | Meaning |
|---|---|---|
| `TITAN3D_NATIVE_TITAN2D_TOOLCHAIN` | `output/titan2d-toolchain` | Directory with the installed `titan2d-v4.2.0/` |
| `TITAN3D_NATIVE_TITAN2D_IMAGE` | `ubuntu:18.04` at a pinned digest | Runtime image |
| `TITAN3D_NATIVE_TITAN2D_THREADS` | `4` | Native OpenMP threads, recorded with each run |

Each job gets its own output directory and a labelled Docker container.
The native executable receives a generated input script made from the
validated scenario, the toolchain and DEM are mounted read-only, and
the container runs with network access disabled. Cancellation and dispatcher
recovery remove only the container associated with that run. Failed or
incomplete executions retain their logs and raw outputs. The initial
implementation uses the upstream 100,000 iteration cap and rejects incomplete
scheduled output sequences.

## Run Colima

Choose **Coulomb** as the material and **Original Titan2D 4.2.0** as the
solver engine in Examples. Reuse a registered `colimafinemini` terrain with
the matching grid or upload the original GeoTIFF, and review Setup.
Setup checks the pinned binary, Linux Docker engine, local image and native
DEM geometry before enabling Run. The System page reports native readiness;
a failed check can be retried in the Estimate section after addressing its
message. Submission validates the runtime again and checks the full output
raster. Engine-specific numerical settings are saved in the browser draft. The engine selector can also switch
between the two Python engines and the native engine. Use the native
`cells_across_axis` setting to control computation; output spacing is for
visualization and GIS products.

The exact scenario is available in
[`backend/tests/colima_titan2d_native.yaml`](../backend/tests/colima_titan2d_native.yaml).
From `backend/`:

```powershell
uv sync
uv run titan3d run --config tests/colima_titan2d_native.yaml --dem ../dem/colimafinemini.tif --out tests/out_native_colima
```

`--engine titan2d` selects this engine for any compatible scenario without
editing its YAML. `titan2d-method` and `titan3d` select the Python engines.
The scenario's own engine settings are kept, and the reference scales carry
over between the two Titan2D engines.

The REST API uses the same scenario via `numerics.engine`:

```yaml
numerics:
  dx: 5.0
  engine: titan2d
  length_scale_m: 4000.0
  height_scale_m: null
  cells_across_axis: 16
```

## Application workflow verification

The UI review follow-up verifies that the visible scenario controls and the
latest estimate must be valid before Run. Switching engines retains each
engine's numerical settings in the draft. Changing pile shape preserves the
analytic release volume using the chosen fixed dimension; switching to
the original engine requires a choice if constant vents need conversion.

A browser-driven 2 s native Colima rerun completed at 67 steps with three saved
frames. The maximum-depth and maximum-speed raster arrays were identical to the
previous 2 s native run (zero absolute difference at all 900 × 900 cells). This
verifies the application preflight and submission path; the 150 s frozen
reference replay below remains the full scientific comparison.

## Two-phase replay

On 23 December 2026 the 150 s two-phase Colima example ran through the app, started from Examples, and
was compared with the direct Titan2D run in [the verification report](Pitman-Le-Verification.md) at
all 151 saved seconds:

| | App | Direct Titan2D |
|---|---|---|
| Maximum runout | 9,967.2 m | 9,965.5 m |
| Peak solid / fluid speed | 137.1 / 134.0 m/s | 137.1 / 134.0 m/s |
| Time steps | 44,614 | 44,552 |
| Computing time | 54 min | 65 min |

- The solid and fluid depths on the 20 m raster are identical (float32) up to 118 s. The largest difference
  after that is 6 mm, at 134 s.
- The maximum-depth map over the whole run is identical, so its overlap is 100%.
- The cause of the late differences is not established. They start when almost all the flow is thinner than 0.1 m.
- Titan2D's volume grows by 6.8% during this run, in both cases.
- Titan2D's own mesh files took 1.9 GB. The app now deletes them after a successful two-phase run, which
  leaves about 40 MB.

## Output semantics

The raw `native/` directory holds the original XDMF/HDF adaptive states,
mesh geometry, outline data and ancillary output files. The server-side
`native-input.py`, `native.log` and `native-manifest.json` record the actual
invocation, binary, DEM, container and input hashes, scales, thread count,
native wet-cell widths and cell-integrated volume change. The standard
configuration, result bundle and GIS artifacts remain available. For
single-phase runs the native raw XDMF/HDF files stay on the server for scientific
replay. **A successful two-phase run deletes them** (`native/vizout`), because they are
much larger; the manifest then has `mesh_files_deleted: true`. Failed and cancelled
runs keep them. A run needs that space while it is running.
The three execution records can be downloaded from Results or the API
(see [artifact downloads](API-Reference.md#download-a-file)).

The importer conservatively transfers cell-averaged depth and both momenta
to the regular output grid by exact rectangular overlap, checking their
integrated budgets before saving float32 raster frames. Raster speed is
the magnitude of the transferred momentum divided by raster depth above
the scaled dry cutoff. The native statistics use the actual adaptive
cell depths, momenta, centres and areas. In particular, speed, inundation
area and runout use the 0.1 m wet threshold as in the frozen Colima report.
Output times are matched to the requested schedule, with additional native
iteration-triggered states retained in the raw directory.

The GeoTIFF maximum fields and inundation outline use the shared saved
states, and their metadata records this basis. The original binary also
retains its separate native outline diagnostics. Native XDMF provides
cell-integrated volume, but no independently measured boundary flux. The
app reports `vol_out: null` and native volume change separately, preserving
the original small mass drift without interpreting it as physical outflow.

## Verification against the frozen Colima reference

**Runtime package r1 (23 December 2026).** The full 150 s case was repeated with
the 51 MB package and the unmodified Ubuntu 18.04 image. All 151 saved states,
5,611 steps and mesh cells are identical to the reference (zero difference), and
the 5 m raster depth differs by at most 9.5e-7 m from float32 rounding. The
original verification below used the full official archive.

The integrated CLI run used the original DEM SHA-256
`fb5086ce180ad2715c78f6b4d746c9327946cd42ec5ad8961024e6d0e54bdb11`,
four threads, the pinned archive/binary, image ID
`sha256:000ad8a30678f91a59c8c8a3213bd1f5764ab1e2bb050e16fe0a786d5417212f`,
27° basal and 37° internal friction, 30 m × 55 m cylinder, 4000 m scale,
16 cells across the pile axis, 150 s duration and 1 s output. Both the
preserved direct run and app run used the full original GIS region.

The acceptance check compares every shared native state, sorted by physical
cell bounds, against the preserved independent reference, requiring the
same mesh and steps, absolute state discrepancies ≤1e-8 in SI units and
exported 5 m float32 depth discrepancies ≤1e-5 m. The run passed:

| Metric | Direct original Titan2D | Native engine via titan3d |
|---|---:|---:|
| Saved states | 151 | 151 |
| Steps | 5,611 | 5,611 |
| Final runout (m) | 2287.24 | 2287.24 |
| Peak shared-state speed (m/s) | 53.18 | 53.18 |
| Initial volume (m³) | 284647.7611595 | 284647.7611595 |
| Final volume (m³) | 284375.4467384 | 284375.4467384 |
| Maximum-depth footprint IoU | 1 | 1 |
| Final-depth footprint IoU | 1 | 1 |

Across all 151 states, physical cell bounds, projected cell areas, depth,
x momentum, y momentum and integrated volume were identical to the stored
reference (maximum absolute error zero). All 5,612 printed step records
(including step zero) also have identical logged times and step lengths.
The maximum 5 m raster depth
error was 9.537e-7 m from float32 storage; maximum-depth and final-depth
wet-union RMSE were 3.767e-8 m and 1.786e-8 m. Native relative volume change
was −0.095667%, matching the preserved reference. Raster maximum speed and
native peak speed use their respective documented dry/wet cutoffs and
representation. Native exact reproducibility is established for this tested
configuration, binary, input DEM and runtime; other thread counts, versions,
terrains and release combinations require their own checks.

Reproduce the comparison using the frozen independent reference from
[Colima-Comparison.md](Colima-Comparison.md#reproduce-on-windows-with-docker-desktop):

```powershell
uv run python tests/native_colima_report.py tests/out_colima_comparison/titan2d tests/out_native_colima
```

The benchmark output directories are git-ignored. The initial integrated CLI
run is preserved in `backend/tests/out_native_colima_cli/` with
`native-comparison.json`. The final implementation replay is preserved in
`backend/tests/out_native_colima_final/`, including native input, raw states,
manifest, application rasters, logs and comparison metrics. The actual browser-submitted 2 s Colima job
completed with 67 steps, three frames and matching native source statistics.
A subsequent live cancellation of an original-engine job returned
`cancelled` and the labelled container was removed. Browser captures and
cancellation results are in `backend/tests/out_native_ui_*`.

Software verification passed 253 backend tests (1 skipped), including the
native input/schema, conservative import, output scheduling, export-spacing
independence, incomplete execution, failure and cancellation tests. Circular
imports, lint, format, type checking, regenerated API types and frontend
build passed. Actual Edge desktop/mobile application checks had no console
errors; native output provenance is included in the map caption and downloads.

## Next independent Python milestones

Use the native engine as the reference oracle for matched mesh and timestep
tests, coarse/fine face audits, conservative reference AMR, and late-time
motion comparisons. The full scientific roadmap remains in
[Titan2D-Coulomb-Parity.md](Titan2D-Coulomb-Parity.md#next-steps-towards-closer-native-agreement).
