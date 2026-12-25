# Backend

`backend/` is a [uv](https://docs.astral.sh/uv/) project with the package `titan3d` in a src layout. It needs Python 3.11 or later; a checkout uses 3.12. [Terminology](Terminology.md) defines the solver terms and data fields.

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
  laharz/          streams and lahar zones after LaharZ (imports nothing else of titan3d)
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
| `cpu.py` | Number of CPUs for a run: all but two, or fewer with `numerics.n_jobs` |
| `curvature.py` | Slope cosine and second derivatives of the bed, from the grid or as Titan2D samples them from the DEM |
| `sources.py` | Paraboloid and cylinder piles, reference nine-node paraboloid/cylinder integration; `SampledVents` (Titan2D's rules) and, for two-phase flow, `FluxSources`, which integrates influx exactly over any time step |
| `titan2d_method.py`, `titan2d_method_numba.py`, `titan2d_method_solver.py` | Titan2D method: Coulomb, Voellmy or Pouliquen–Forterre; piles and vents; first- or second-order HLL; projected gravity, reference pressure, cross-shear and directional curvature; explicit corrector; scaled time step and dry depth. NumPy and Numba, uniform grid, float64 |
| `titan2d_method_mesh.py`, `titan2d_method_adaptive.py` | Titan2D's multilevel adaptive mesh for the Titan2D method: quadtree with upstream's refinement, buffer and merging rules; conservative fluxes between cell sizes; output on the regular grid. Numba only |
| `native_output.py` | Read complete native adaptive XDMF/HDF cell states, integrate native statistics, map conserved depth and momentum to the output raster |
| `pitman_le.py`, `pitman_le_kernels.py`, `pitman_le_numerics.py`, `pitman_le_sparse.py` | Experimental two-phase solver; see its [limits](Verification.md#experimental-two-phase-solver) |
| `amr_mesh.py` | Mesh of two-phase flow: one-level parent/child leaf ownership, shared face segments, conservative restriction and equilibrium-aware water-fill prolongation |
| `terrain.py` | Synthetic volcano and inclined plane (tests, demos) |
| `dem.py` | `inspect_tiles`, `stitch_tiles` → `MosaicInfo`, `load_domain` (local UTM, coverage check, gap fill), `preview_grid`, `utm_crs_for`, coordinate transforms |
| `scenario.py` | `Scenario` dataclass, `run_scenario` (frames to disk, progress and cancel callbacks), `Progress`, `RunResult`, `RunCancelled` |
| `stats.py` | `FrameStats` and `frame_stats` (volume fractions, hmax, umax, area, runout) |
| `lahar.py` | Lahars on a `Grid`: `find_channels`, `cone_starts`, `place_start`, `run_flows`. Turns the rows around, because `laharz` has row 0 in the north |
| `lahar_link.py` | Deposit of a Titan3D run on the lahar grid: `read_flow`, `link_flow`, `deposit_starts`, `deposit_releases`, `raise_terrain`, `link_warnings` |
| `lahar_combined.py`, `lahar_export.py` | Both results on one map; GeoTIFF, GeoJSON, KML and viewer bundle of the zones |
| `lahar_chance.py` | `chance_maps`: runs every release many times in threads and counts how often it covers each cell |
| `lahar_section.py` | `save_channels`, `load_channels`, `nearest_place`, `cross_section`: the valley at one cell of a channel |
| `lahar_points.py` | Starting points from GeoPackage, GeoJSON and CSV. Reads a GeoPackage with `sqlite3`, in memory and read-only |
| `export.py` | Viewer bundle and terrain preview (quantised, zlib + base64), GeoTIFF writer, inundation GeoJSON and KML |

To call the core directly:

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

- `run_scenario` uses the Titan2D method. `FlowParams(model=FlowModel.PITMAN_LE)` selects two-phase flow.
- `titan2d_method=Titan2DMethodParams(...)` sets the scales and the order.
- `load_domain(..., reference_terrain=True)` samples slopes and curvature as Titan2D does.
- `PileSource` takes a `PileShape`; `FluxSource` describes a vent.
- For Titan2D's adaptive mesh, pass `adaptive=True` to `load_domain` and `amr=True` to the scenario.

Single-phase flow needs float64. A run reports its resolved scales, its shortest and longest time steps, and its mass residual. The [Coulomb verification](Titan2D-Coulomb-Parity.md) compares its operators with the original's.

### `laharz/`: lahar zones

A package of its own: `tests/test_laharz_hydrology.py` fails when it imports anything else of titan3d. It takes arrays with **row 0 in the north**; NaN marks gaps. [Lahar zones](Laharz.md) explains the method.

| Module | Contents |
|---|---|
| `hydrology.py` | `drainage` (fills pits, D8 directions, upstream cells), `streams`, `nearest_stream`, `last_exits`, `accumulate` with optional weights |
| `zones.py` | `COEFFICIENTS`, `energy_cone`, `starting_points`, `inundate` → `Inundation` (cells, area, length, reason to stop, sections cut off by the edge), `follow` (the channel of a lahar) |
| `uncertainty.py` | `SCATTER`, the published scatter of the two equations, and `coefficient_factors`, the samples drawn from it |

```python
from titan3d.laharz.hydrology import drainage, streams
from titan3d.laharz.zones import COEFFICIENTS, energy_cone, inundate, starting_points

water = drainage(dem)                                     # dem: 2-D array [m], north first
cone = energy_cone(water.filled, apex, dx=10, hl=0.3)     # apex: (row, column)
for start in starting_points(water.filled, cone.edge, streams(water.upstream)):
    zone = inundate(dem, water.flow, start, 1e6, COEFFICIENTS["lahar"], dx=10)
    print(start, zone.area, zone.length, zone.stop, zone.complete)
```

### `api/`: the web layer

| Part | Files | Role |
|---|---|---|
| App | `main.py` | `create_app()` and `create_api_app()`: versioned routes, database ownership and migration checks, orphan recovery, DEM registration, dispatcher, trusted hosts, CORS, gzip, access rule, frontend cache headers and `AppError` handler |
| Access | `auth.py` | `AuthMiddleware`: a valid token or the Basic Auth password for every path but the two health paths |
| Routes | `routes/health.py`, `queue.py`, `token.py`, `capabilities.py`, `dems.py`, `simulations.py`, `lahars.py`, `scenarios.py`, `system.py` | HTTP only, under `/api/v1`: parse, call a controller, return a model or file |
| Controllers | `controllers/dem_controller.py`, `job_controller.py`, `simulation_controller.py`, `lahar_controller.py`, `scenario_controller.py`, `system_controller.py` | Upload streaming, stitching thread, previews; what simulations and lahars share (records of one kind, cancel, delete, artifacts); lahar preview, one at a time, points from a file and cross-sections; submit with size and coverage check and `external_ref`, paged list, map of one saved state, cancel, duplicate, delete, artifacts; estimate; YAML; system health (psutil disk/memory/CPU, SQLite/MySQL probe, queue, Numba, DEM store, storage sizes; cached 5 min; clear regenerable caches) |
| Schemas | `schemas/scenario.py`, `lahar.py`, `scenario_yaml.py`, `simulation.py`, `dem.py`, `system.py`, `token.py` | `ScenarioRequest` and sub-models, YAML import/export, response models, system health and typed queue snapshot |
| YAML files | `config_files.py` | Reads an uploaded configuration of at most 256 KB, and names a downloaded one after its title |
| Workers | `workers/runner.py`, `lahar_runner.py`, `lahar_preview.py`, `lahar_section.py`, `lahar_combined.py`, `worker.py`, `dispatcher.py` | `execute_run` (shared with the CLI), `build_bundle`, `frame_map`; `execute_lahar`, `build_lahar_bundle`; `lahar_section`, the cross-section at one place; `preview_lahar`, which keeps the streams of the last three areas in `dems/<id>/channels_*.npz`; `build_combined`, the map of a lahar with a Titan3D run in `runs/<lahar id>/combined/<simulation id>/`; `worker_main` (child process, runs a job of either kind); `Dispatcher` (launch, reap, stop runs over the time limit, recover, report readiness from recent successful polls) |
| Original engine | `workers/native_titan2d.py` | Checks the pinned binary and runtime, writes the input, runs a labelled container without network access, reads the states as they arrive, cancels, and records provenance |
| Titan2D setup | `workers/titan2d_setup.py` | Checklist shared by `titan2d setup --check` and the System page; installs Docker, the image and the toolchain |
| Example data | `workers/example_data.py` | Downloads and checks the Colima example |
| Errors | `errors.py` | `BadRequest` 400, `Unauthorized` 401, `NotFound` 404, `Conflict` 409, `PayloadTooLarge` 413, `Unprocessable` 422, `BadGateway` 502, `ServiceUnavailable` 503 |
| DI | `deps.py` | Controllers from `app.state` via `Annotated[..., Depends]` |

### `db/`: persistence

Each process has its own SQLAlchemy Core engine, for SQLite or MySQL. SQLite uses WAL, a 30 s busy timeout and foreign keys. Alembic records revisions in `titan3d_alembic_version`.

| Table | Key columns |
|---|---|
| `dems` | id, name, source (`upload`; `builtin` only in older databases), status (`processing`/`ready`/`failed`), mosaic_path, files_json, info_json (MosaicInfo), error |
| `jobs` | id, name, dem_id, status (`queued`/`running`/`completed`/`failed`/`cancelled`/`interrupted`), scenario_json, provenance_json, grid_json, parent_job_id, pid, timestamps, heartbeat_at, progress columns (sim_t, steps, frames, elapsed_s, eta_s, hmax, umax, runout, area, vol_in_domain, vol_out, released_m3), error, cancel_requested, external_ref (the client's own ID, unique), kind (`flow` or `lahar`) |
| `job_frames` | job_id, k, stats_json |
| `tokens` | id, name, token_hash (SHA-256), ttl_days, created_at, expires_at, last_used_at, replaces (id of the token it renews) |

`schema_v1.py` is the schema of revision `0001` and never changes. `schema.py` adds what later revisions brought: `0002` `external_ref`, `0003` `tokens`, `0004` `kind`.

`tokens.py` creates, checks, renews and revokes [access tokens](API-Reference.md#token). It reads the table on every request, so `titan3d token revoke` works at once. The first use of a renewed token ends the old one 24 hours later. Backups and transfers leave tokens out.

`repositories.py` holds the queries for terrain and jobs and job status changes; Alembic and the offline `database` commands handle the schema and copies. A worker claims a job atomically (`UPDATE … WHERE status = 'queued'`). While it runs, a server locks its output directory and catalog for itself. With `APP_ENV=local` it applies pending Alembic revisions at startup; staging and production need an explicit `database migrate`.

## Run artifacts

Each run writes to `output/runs/<id>/` in the [project folder](#configuration). The user guide lists [every file](User-Guide.md#output-files).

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
| `TITAN3D_MAX_CELLS` | 5000000 | Largest grid the API accepts, in cells |
| `TITAN3D_MAX_LAHAR_CELLS` | 25000000 | Largest lahar grid the API accepts; it needs about 1.6 GB of memory |
| `TITAN3D_MAX_RUN_HOURS` | 6 | Time limit of a run from its start; 0 for none |
| `TITAN3D_MAX_UPLOAD_FILE_MB` / `TITAN3D_MAX_UPLOAD_FILES` | 1024 / 64 | Upload limits |
| `APP_CORS_ORIGIN` | `["*"]` | Browser origins as a JSON list (scheme, host, port); credential sharing disabled |
| `APP_TRUSTED_HOSTS` | `["*"]` | Trusted request hostnames or IP addresses as a JSON list |
| `TITAN3D_FRONTEND_DIST` | `<repo>/frontend/dist`, or the UI inside the installed package | Built UI served at `/` in combined mode |
| `TITAN3D_API_AUTH` | `none` with `APP_ENV=local`, else `token` | `token`: every request needs an access token (liveness and readiness remain open) |
| `TITAN3D_BASIC_AUTH_USER` / `TITAN3D_BASIC_AUTH_PASSWORD` | unset | Both set → HTTP Basic Auth, accepted next to a token (liveness and readiness remain open) |
| `TITAN3D_LOG_LEVEL`, `TITAN3D_HOST`, `TITAN3D_PORT` | INFO, 127.0.0.1, 8000 | Logging and server defaults |
| `TITAN3D_NATIVE_TITAN2D_TOOLCHAIN`, `TITAN3D_NATIVE_TITAN2D_IMAGE`, `TITAN3D_NATIVE_TITAN2D_THREADS` | `<output>/titan2d-toolchain`, pinned `ubuntu:18.04`, 4 | Optional native engine runtime and threads |

## CLI

The [CLI Reference](CLI-Reference.md) explains every command and option; `tests/test_cli_docs.py` fails when it misses one. For `titan3d database`, see also [database management](../deploy/README.md#database-management).

## Tests

Run `uv run pytest` in `backend/`. [Verification](Verification.md#run-the-tests) has the latest totals and the options for MySQL and real terrain. Tests write to `tests/out_*`, which git ignores. Saved results are in `backend/tests/titan2d_reference/` and `backend/tests/laharz_reference/`.

| File | Covers |
|---|---|
| `test_imports.py` | Every module imports in a fresh interpreter (circular imports) |
| `test_curvature.py`, `test_sources.py` | Curvature on a plane and a channel; vent volume, timing, direction |
| `test_titan2d_method_order.py` | Second order of the Titan2D method: predictor, face slopes, convergence, symmetry, vents |
| `test_material_map.py` | Reading and reprojecting a map, friction per cell, both orders and meshes, Titan2D's GRASS files, command line |
| `test_example_data.py` | The Colima example: package checks, scenario file and command |
| `test_static_friction.py` | Piles held on gentle slopes, slumps that stop, both orders and meshes, vents, Voellmy |
| `test_elliptical_sources.py`, `test_drag_based_stopping.py` | Ellipse volume and orientation, initial pile velocity; Titan2D's stopping rule |
| `test_dem.py` | CRS assumption and rejection, refused files (other formats, bands, rotation), stitching, mosaic size limit, undeclared nodata, UTM zones, domains, coverage, preview; real Semeru opt-in (`TITAN3D_REAL_DEM=1`) |
| `test_db.py`, `test_database_infrastructure.py`, `test_scenario_yaml.py` | SQLite/MySQL lifecycle, cancel, recovery, concurrency, migration, backup/restore and transfer; YAML round trip and validation |
| `test_api.py`, `test_api_service.py`, `test_openapi.py` | End to end with real worker processes, both serving modes, version routing, readiness and queue recovery, host/CORS/auth rules, schema freshness |
| `test_lahar_api.py`, `test_lahar_run.py`, `test_lahar_link.py`, `test_lahar_deposit.py`, `test_lahar_combined.py`, `test_lahar_chance.py`, `test_lahar_points.py`, `test_lahar_section.py`, `test_laharz_*.py` | Lahars: endpoints, preview and its cache, command; files and worker; deposit of a Titan3D run on the lahar grid, its starting points and volumes; both results on one map; chance maps; points from files; cross-sections; streams and zones against LaharZ 2.1.4, and the published scatter |
| `test_tokens.py` | Tokens: hashing, expiry, renewal after a lost answer, revoking, access rule, commands |
| `test_system.py` | System snapshot shape, 5-minute reuse, cache clearing preserves run outputs and DEMs |
| `test_amr_mesh.py`, `test_pitman_le.py`, `test_titan2d_method.py`, `test_native_titan2d.py` and related tests | Two-phase solver and its mesh, Titan2D method, original engine |

## Working rules

- Lint with ruff, type-check with ty.
- Run `tests/test_imports.py` after any module change.
- Log every finished task in `changelogs/YYYY-mm-dd.md` (local only).
- Branch before changes (`ft/`, `fix/`, `dev/`).
- Use the latest packages.
- Regenerate `openapi.json` (and `npm run gen:api` in the frontend) after schema changes.
