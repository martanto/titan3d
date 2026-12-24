# Backend

`backend/` is a [uv](https://docs.astral.sh/uv/) project (Python 3.12) with the package `titan3d` in a src layout.

For definitions of solver acronyms and data fields, see
[Terminology](Terminology.md).

```bash
cd backend
uv sync                      # install
uv run titan3d serve         # API + UI
uv run titan3d api serve     # API only
uv run pytest                # tests
uv run ruff check --fix src/ && uv run ruff format src/
uvx ty check src/            # type check
```

## Package map

```
src/titan3d/
  core/            pure computation (no web, DB or YAML imports)
  api/             FastAPI app: routes → controllers → core/db, schemas, workers
  db/              SQLAlchemy schemas, repositories and Alembic migrations
  cli.py           Click CLI
  config.py        pydantic-settings (APP_*, DB_* and TITAN3D_* environment)
  logging.py       loguru setup, stdlib/uvicorn interception
  version.py       package version + git commit (provenance)
```

### `core/`: the model

| Module | Contents |
|---|---|
| `params.py` | `FlowParams` (rheology, φ<sub>bed</sub>, φ<sub>int</sub>, μ, ξ, earth pressure, curvature, CFL, h_dry, precision, backend), `State` (h, hu, hv, t, step, vol_out, vol_source, wet box), `PileSource`, `FluxSource`, enums |
| `grid.py` | `Grid` (bed, dx, south-west cell centre, CRS) with `x`, `y`, `bounds`, `index_of`, `contains` |
| `numerics.py` | Shared helpers: minmod limiter, velocity with dry cells |
| `measurements.py` | Discharge across lines, depth and speed at points, from the saved states |
| `rheology.py` | Savage–Hutter `k_act/k_pas` for two-phase flow |
| `curvature.py` | Slope cosine and second derivatives of the bed, from the grid or as Titan2D samples them from the DEM |
| `sources.py` | Paraboloid and cylinder piles, reference nine-node paraboloid/cylinder integration; `SampledVents` (Titan2D's rules) and, for two-phase flow, `FluxSources`, which integrates influx exactly over any time step |
| `titan2d_method.py`, `titan2d_method_numba.py`, `titan2d_method_solver.py` | Titan2D method: Coulomb or Voellmy, vents, first- or second-order HLL, projected gravity, reference pressure, cross-shear, directional curvature, explicit corrector and scaled timestep/dry cutoff; NumPy and Numba, uniform float64 |
| `titan2d_method_mesh.py`, `titan2d_method_adaptive.py` | Titan2D's multilevel adaptive mesh for the Titan2D method: quadtree with upstream's refinement, buffer and merging rules; conservative fluxes between cell sizes; output on the regular grid. Numba only |
| `native_output.py` | Read complete native adaptive XDMF/HDF cell states, integrate native statistics, map conserved depth and momentum to the output raster |
| `amr_mesh.py` | Mesh of two-phase flow: one-level parent/child leaf ownership, shared face segments, conservative restriction and equilibrium-aware water-fill prolongation |
| `terrain.py` | Synthetic volcano and inclined plane (tests, demos) |
| `dem.py` | `inspect_tiles`, `stitch_tiles` → `MosaicInfo`, `load_domain` (local UTM, coverage check, gap fill), `preview_grid`, `utm_crs_for`, coordinate transforms |
| `scenario.py` | `Scenario` dataclass, `run_scenario` (frames to disk, progress and cancel callbacks), `Progress`, `RunResult`, `RunCancelled` |
| `stats.py` | `FrameStats` and `frame_stats` (volume fractions, hmax, umax, area, runout) |
| `export.py` | Viewer bundle and terrain preview (quantised, zlib + base64), GeoTIFF writer, inundation GeoJSON and KML |

Use the core directly:

`run_scenario` uses the Titan2D method unless `FlowParams(model=FlowModel.PITMAN_LE)`
selects two-phase flow. `titan2d_method=Titan2DMethodParams(...)` sets its scales and order. Use `load_domain(...,
reference_terrain=True)` for a georeferenced grid, `PileSource` with the desired
`PileShape`, and `FluxSource` for vents. Add `amr=True`, and `adaptive=True` in `load_domain`, for
Titan2D's adaptive mesh. It accepts float64 single-phase
flow, Coulomb with Savage–Hutter or Voellmy with hydrostatic pressure, and reports its resolved scales, actual
timestep extrema and mass residual. See the
[Colima verification](../docs/TITAN2D-COULOMB-PARITY.md) for the matched native
operator audit, results and adaptive-mesh limitations.

```python
from pathlib import Path
from titan3d.config import Settings
from titan3d.core.dem import load_domain, lonlat_to_xy
from titan3d.core.params import FlowParams, PileSource
from titan3d.core.scenario import Scenario, run_scenario

grid = load_domain(Settings().dems_dir / "<dem_id>/mosaic.tif", (112.9225, -8.108), (6, 16, 14, 6), dx=40)
x, y = lonlat_to_xy(grid.crs, 112.9225, -8.108)
sc = Scenario(grid=grid, params=FlowParams(phi_bed_deg=16), piles=[PileSource(x, y, 60, 300)], t_end=120)
res = run_scenario(sc, Path("out"))
print(res.stats[-1], res.h_max.max())
```

### `api/`: the web layer

| Part | Files | Role |
|---|---|---|
| App | `main.py` | `create_app()` and `create_api_app()`: versioned routes, database ownership and migration checks, orphan recovery, DEM registration, dispatcher, trusted hosts, CORS, gzip, optional basic auth, frontend cache headers and `AppError` handler |
| Routes | `routes/health.py`, `queue.py`, `dems.py`, `simulations.py`, `scenarios.py`, `system.py` | HTTP only, under `/api/v1`: parse, call a controller, return a model or file |
| Controllers | `controllers/dem_controller.py`, `simulation_controller.py`, `scenario_controller.py`, `system_controller.py` | Upload streaming, stitching thread, previews; submit with coverage check, list, cancel, duplicate, delete, artifacts; estimate; YAML; system health (psutil disk/memory/CPU, SQLite/MySQL probe, queue, Numba, DEM store, storage sizes; cached 5 min; clear regenerable caches) |
| Schemas | `schemas/scenario.py`, `scenario_yaml.py`, `simulation.py`, `dem.py`, `system.py` | `ScenarioRequest` and sub-models, YAML import/export, response models, system health and typed queue snapshot |
| Workers | `workers/runner.py`, `dispatcher.py` | `execute_run` (shared with the CLI), `worker_main` (child process), `build_bundle`; `Dispatcher` (launch, reap, recover, report readiness from recent successful polls) |
| Native worker | `workers/native_titan2d.py` | Validate pinned official binary/runtime, generate input, execute labelled isolated Docker container, stream native states, handle cancellation and preserve provenance |
| Titan2D setup | `workers/titan2d_setup.py` | Checklist shared by `titan2d setup --check` and the System page; installs Docker, the image and the toolchain |
| Errors | `errors.py` | `BadRequest` 400, `NotFound` 404, `Conflict` 409, `PayloadTooLarge` 413, `Unprocessable` 422, `ServiceUnavailable` 503 |
| DI | `deps.py` | Controllers from `app.state` via `Annotated[..., Depends]` |

### `db/`: persistence

SQLAlchemy Core provides process-local engines for SQLite and MySQL. SQLite retains WAL, a 30 s busy timeout and foreign keys. Alembic tracks revisions in `titan3d_alembic_version`.

| Table | Key columns |
|---|---|
| `dems` | id, name, source (`upload`; `builtin` only in older databases), status (`processing`/`ready`/`failed`), mosaic_path, files_json, info_json (MosaicInfo), error |
| `jobs` | id, name, dem_id, status (`queued`/`running`/`completed`/`failed`/`cancelled`/`interrupted`), scenario_json, provenance_json, grid_json, parent_job_id, pid, timestamps, heartbeat_at, progress columns (sim_t, steps, frames, elapsed_s, eta_s, hmax, umax, runout, area, vol_in_domain, vol_out, released_m3), error, cancel_requested |
| `job_frames` | job_id, k, stats_json |

`repositories.py` owns application CRUD and job status transitions. Alembic and offline database commands manage schema and catalog copies. Job claims are atomic (`UPDATE … WHERE status = 'queued'`). Each server holds an exclusive ownership lock for its output directory and catalog for its lifetime. Local startups apply pending Alembic revisions automatically; staging and production require an explicit `database migrate`.

## Run artifacts

`output/runs/<id>/` in the [project folder](#configuration) (override with `TITAN3D_OUTPUT_DIR`):

| File | Content |
|---|---|
| `frames/NNNN.npz` | `h`, `speed` (float32) per output time |
| `grid.npz`, `maxima.npz` | Bed and georeference; per-step maximum depth and speed |
| `stats.json`, `meta.json`, `summary.json` | Frame stats; bundle metadata (sources, parameters, provenance); run summary |
| `max_depth.tif`, `max_speed.tif` | Full-resolution GeoTIFFs in the run's UTM zone |
| `max_solid_depth.tif`, `max_fluid_depth.tif`, `max_solid_speed.tif`, `max_fluid_speed.tif`, `final_solid_fraction.tif` | Pitman–Le phase outputs |
| `native.log`, `native-input.py`, `native-manifest.json` | Optional original Titan2D execution records |
| `inundation.geojson`, `.kml` | h<sub>max</sub> > 0.1 m outline (WGS 84), with area |
| `scenario.yaml`, `run.log` | Reloadable config; solver log |
| `bundle_<N>.json.gz` | Browser playback bundle per detail level, built on demand |

## Configuration

Create `.env` from the [configuration example](../.env.example) with `uv run titan3d env init`. `config.py` reads process environment values first, then `.env` in the project folder and, in a git checkout, legacy `backend/.env`.

The **project folder** is `TITAN3D_HOME` (or `titan3d --home`) if set, else the repository root in a git checkout, else the folder an installed copy is started in.

| Setting | Default | Meaning |
|---|---|---|
| `TITAN3D_HOME` | see above | Project folder. Environment only, not read from `.env` |
| `TITAN3D_OUTPUT_DIR` | `<project folder>/output` | DB (SQLite), DEMs, runs, logs and backups |
| `APP_ENV` / `APP_DEBUG` | local / True | Application environment and FastAPI debug mode |
| `DB_CONNECTION` | sqlite | sqlite or mysql; MySQL uses DB_HOST, DB_PORT, DB_DATABASE, DB_USERNAME and DB_PASSWORD |
| `TITAN3D_MAX_CONCURRENT_RUNS` | 1 | Parallel worker processes |
| `TITAN3D_MAX_UPLOAD_FILE_MB` / `TITAN3D_MAX_UPLOAD_FILES` | 1024 / 64 | Upload limits |
| `APP_CORS_ORIGIN` | `["*"]` | Browser origins as a JSON list (scheme, host, port); credential sharing disabled |
| `APP_TRUSTED_HOSTS` | `["*"]` | Trusted request hostnames or IP addresses as a JSON list |
| `TITAN3D_FRONTEND_DIST` | `<repo>/frontend/dist`, or the UI inside the installed package | Built UI served at `/` in combined mode |
| `TITAN3D_BASIC_AUTH_USER` / `TITAN3D_BASIC_AUTH_PASSWORD` | unset | Both set → HTTP Basic Auth (liveness and readiness remain open) |
| `TITAN3D_LOG_LEVEL`, `TITAN3D_HOST`, `TITAN3D_PORT` | INFO, 127.0.0.1, 8000 | Logging and server defaults |
| `TITAN3D_NATIVE_TITAN2D_TOOLCHAIN`, `TITAN3D_NATIVE_TITAN2D_IMAGE`, `TITAN3D_NATIVE_TITAN2D_THREADS` | `<output>/titan2d-toolchain`, pinned `ubuntu:18.04`, 4 | Optional native engine runtime and threads |

## CLI

The [CLI Reference](CLI-Reference.md) explains every command and option. `tests/test_cli_docs.py` fails when it misses one.

Database administration uses `uv run titan3d database --help`. See [deployment and migration instructions](../deploy/README.md#database-management).

| Command | Purpose |
|---|---|
| `titan3d serve [--host] [--port] [--reload]` | Run the API and UI with uvicorn (`create_app` factory) |
| `titan3d api serve [--host] [--port] [--reload]` | Run the versioned API only (`create_api_app` factory) |
| `titan3d run --dem PATH [-c scenario.yaml] [--engine titan2d-method\|titan2d] [--dx] [--amr / --no-amr] [--backend] [--precision] [--n-jobs N] [--material MAP.tif] [-o OUT]` | Headless run through `execute_run`, with progress lines |
| `titan3d example colima [-o FOLDER] [--archive FILE]` | Download the Colima terrain, made-up material map and scenario (2 MB) |
| `titan3d titan2d setup [--check] [--yes] [--archive FILE]` | Check for Docker and the original Titan2D engine, and install what is missing |
| `titan3d env init [--force]` | Create `.env` in the project folder; keeps an existing file unless `--force` |
| `titan3d init-config [-o scenario.yaml]` | Commented default scenario |
| `titan3d stitch-dem INPUTS... -o mosaic.tif` | Stitch tiles or folders |
| `titan3d openapi [-o openapi.json]` | Regenerate the committed API schema |
| `titan3d build` | Make and check the PyPI package with the UI (git checkout only); see [Releasing](../docs/RELEASING.md) |
| `titan3d database <command>` | Migrate, status, check, history, revision, backup, restore, transfer and maintenance |

## Tests

Run `uv run pytest` in `backend/`. After API v1 and database integration, the combined SQLite/MySQL suite passed 321 tests with one optional real-DEM test skipped on 22 December 2026. [MySQL testing](../deploy/README.md#mysql-integration-tests) requires a disposable catalog. Saved Titan2D results for comparison are in `backend/tests/titan2d_reference/`. Outputs are written next to tests as `tests/out_*`, which is git-ignored.

| File | Covers |
|---|---|
| `test_imports.py` | Every module imports in a fresh interpreter (circular imports) |
| `test_curvature.py`, `test_sources.py` | Curvature on a plane and a channel; vent volume, timing, direction |
| `test_titan2d_method_order.py` | Second order of the Titan2D method: predictor, face slopes, convergence, symmetry, vents |
| `test_material_map.py` | Reading and reprojecting a map, friction per cell, both orders and meshes, Titan2D's GRASS files, command line |
| `test_example_data.py` | The Colima example: package checks, scenario file and command |
| `test_static_friction.py` | Piles held on gentle slopes, slumps that stop, both orders and meshes, vents, Voellmy |
| `test_elliptical_sources.py`, `test_drag_based_stopping.py` | Ellipse volume and orientation, initial pile velocity; Titan2D's stopping rule |
| `test_dem.py` | CRS assumption and rejection, stitching, mosaic size limit, sentinel nodata, UTM zones, domains, coverage, preview; real Semeru opt-in (`TITAN3D_REAL_DEM=1`) |
| `test_db.py`, `test_database_infrastructure.py`, `test_scenario_yaml.py` | SQLite/MySQL lifecycle, cancel, recovery, concurrency, migration, backup/restore and transfer; YAML round trip and validation |
| `test_api.py`, `test_api_service.py`, `test_openapi.py` | End to end with real worker processes, both serving modes, version routing, readiness and queue recovery, host/CORS/auth rules, schema freshness |
| `test_system.py` | System snapshot shape, 5-minute reuse, cache clearing preserves run outputs and DEMs |
| `test_amr_mesh.py`, `test_pitman_le.py`, `test_titan2d_method.py`, `test_native_titan2d.py` and related tests | Two-phase solver and its mesh, Titan2D method, original engine |

## Working rules

- Lint with ruff, type-check with ty.
- Run `tests/test_imports.py` after any module change.
- Log every finished task in `changelogs/YYYY-mm-dd.md` (local only).
- Branch before changes (`ft/`, `fix/`, `dev/`).
- Use the latest packages.
- Regenerate `openapi.json` (and `npm run gen:api` in the frontend) after schema changes.
