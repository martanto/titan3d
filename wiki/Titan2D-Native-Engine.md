# Original Titan2D engine

titan3d can run the official Titan2D 4.2.0 program, a Linux binary, in Docker. It uses its own first- or second-order solver and adaptive mesh. Choose it for two-phase flow, or as the reference for the [Titan2D method](Titan2D-Coulomb-Parity.md), the engine in Python.

- [What it supports](#what-it-supports)
- [Install Docker and the toolchain](#install-docker-and-the-toolchain)
- [Run Colima](#run-colima)
- [Output](#output)
- [Verification against the frozen Colima reference](#verification-against-the-frozen-colima-reference)
- [Two-phase replay](#two-phase-replay)

## What it supports

| | |
|---|---|
| Friction | Coulomb with Savage–Hutter pressure; Voellmy–Salm and Pouliquen–Forterre with hydrostatic pressure, as in Titan2D. Curvature is always on |
| Material map | With Coulomb friction |
| Sources | Paraboloid or cylinder piles, circular or elliptical, with an optional initial speed; vents; or both |
| Two-phase flow | Piles only, with one solid fraction and no initial speed |
| Order | First, or second for Coulomb. Second order with vents [can crash](Titan2D-Sources-Comparison.md#second-order) |
| Mesh | Titan2D's adaptive mesh. `cells_across_axis` sets its resolution; the default is 16 |
| Terrain | A north-up, single-band GeoTIFF with square pixels, no empty cells, in the local UTM projection of the release |

- **Vents** always decay linearly to zero, and Titan2D stops at once if nothing is released at 0 s. The app therefore rejects a scenario without a pile whose vents all start later.
- **Directions** in titan3d are clockwise from north. The app converts them to Titan2D's counter-clockwise from east.
- **`numerics.dx`** sets the spacing of the output raster, not of the calculation. Leave the numerics of the Python engine at their defaults: Titan2D sets its own pressure, time step, dry depth and curvature.
- **The edge of the domain is lost.** Titan2D's preprocessor (`createfunky.C`) trims 9.8% of the width from each side, and the same share of the height. The app checks that the sources and the output fit inside.

The [parameter plan](../plan/PLAN-Titan2D-Parameters.md) records how each option was added.

## Install Docker and the toolchain

[Installation](Installation.md#install-the-original-titan2d-engine-optional) has the short version. You need a Docker engine; the Docker command-line client alone is not enough. Run once, from `backend/`:

```powershell
uv run titan3d titan2d setup
```

The command lists what is present and installs only what is missing:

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

Before each run, titan3d checks the package and the binary against these hashes, and resolves the image to its local ID.

### Server settings

Set these in the environment or in `.env`:

| Setting | Default | Meaning |
|---|---|---|
| `TITAN3D_NATIVE_TITAN2D_TOOLCHAIN` | `output/titan2d-toolchain` | Directory with the installed `titan2d-v4.2.0/` |
| `TITAN3D_NATIVE_TITAN2D_IMAGE` | `ubuntu:18.04` at a pinned digest | Runtime image |
| `TITAN3D_NATIVE_TITAN2D_THREADS` | `4` | Native OpenMP threads, recorded with each run |

### How a run is isolated

Each run has its own output directory and its own labelled container, without network access. The container gets the terrain and the toolchain read-only, and an input script that titan3d writes from the validated scenario. Cancelling a run, or recovering after a restart, removes only that run's container. A failed run keeps its logs and raw output. titan3d rejects a run whose output times are incomplete.

## Run Colima

In Examples, choose **Coulomb** and **Original Titan2D 4.2.0**, then open Setup. Setup checks Docker, the image, the binary and the terrain before it enables Run. If a check fails, follow its message and retry in the Estimate section. The System page shows the same checks.

The scenario is also in [`backend/tests/colima_titan2d_native.yaml`](../backend/tests/colima_titan2d_native.yaml). From `backend/`:

```powershell
uv sync
uv run titan3d run --config tests/colima_titan2d_native.yaml --dem ../dem/colimafinemini.tif --out tests/out_native_colima
```

`--engine titan2d` runs any compatible scenario with this engine, without a change to its YAML. In YAML and in the API, set `numerics.engine`:

```yaml
numerics:
  dx: 5.0
  engine: titan2d
  length_scale_m: 4000.0
  height_scale_m: null
  cells_across_axis: 16
```

## Output

**Files.** The `native/` directory holds Titan2D's own output: XDMF/HDF states on the adaptive mesh, outlines and logs. Three records describe the run: `native-input.py`, `native.log` and `native-manifest.json`, with the hashes, scales, threads, cell widths and change in volume. You can [download them](API-Reference.md#download-a-file) from Results or the API. The usual configuration, playback and GIS files are there too.

**A successful two-phase run deletes its mesh files** (`native/vizout`), because they are very large; the manifest then has `mesh_files_deleted: true`. The run still needs the space while it works. Failed and cancelled runs keep the files, and so do all single-phase runs.

**Rasters.** titan3d transfers depth and momentum from the adaptive cells to the output grid by exact overlap of the cells, and checks that the totals agree. Speed on the raster is momentum divided by depth, above the scaled dry depth.

**Statistics** come from the adaptive cells themselves. Speed, area and runout count flow deeper than 0.1 m.

**Maxima** and the inundation outline come from the saved states, and the files say so. A peak between two saved states is missing.

**Volume.** Titan2D reports no outflow, so `vol_out` is `null`. titan3d reports the change in volume separately and does not call it outflow.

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

Git ignores the benchmark directories. The initial integrated CLI
run is preserved in `backend/tests/out_native_colima_cli/` with
`native-comparison.json`. The final implementation replay is preserved in
`backend/tests/out_native_colima_final/`, including native input, raw states,
manifest, application rasters, logs and comparison metrics. The actual browser-submitted 2 s Colima job
completed with 67 steps, three frames and matching native source statistics.
A subsequent live cancellation of an original-engine job returned
`cancelled` and the labelled container was removed. Browser captures and
cancellation results are in `backend/tests/out_native_ui_*`.

titan3d's tests cover the input, the import, the output times, incomplete runs, failure and cancellation.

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
- Titan2D's own mesh files took 1.9 GB. Without them, about 40 MB remain.
