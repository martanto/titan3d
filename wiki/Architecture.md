# Architecture

titan3d runs one Python server process (FastAPI and uvicorn) and one worker process per running simulation or lahar. `titan3d serve` serves the API and the web app; `titan3d api serve` serves the same API alone. SQLite or MySQL holds the catalog, and the output directory holds the files. nginx and Docker are optional.

```mermaid
flowchart LR
  subgraph Browser
    UI[Vite + TypeScript app<br/>three.js WebGL2]
  end
  subgraph Server["titan3d serve / titan3d api serve"]
    API[FastAPI<br/>routes → controllers]
    DISP[Dispatcher<br/>asyncio loop]
    STITCH[DEM stitch thread]
  end
  subgraph Workers["spawned processes"]
    W1[worker_main<br/>core solver]
  end
  DB[(SQLite or MySQL<br/>SQLAlchemy + Alembic)]
  FS[(output/<br/>dems · runs · logs · backups)]
  UI -- "HTTP /api/v1 (JSON, multipart, gzip bundles)" --> API
  Client[External API client] -- HTTP /api/v1 --> API
  API <--> DB
  API --> STITCH --> FS
  DISP -- "spawn (max_concurrent_runs)" --> W1
  W1 -- "progress, frames, status" --> DB
  W1 -- "frames, GeoTIFF, GeoJSON, bundle" --> FS
  API -- "files, bundles" --> FS
```

## Repository layout

```
backend/                FastAPI service and solver (uv project, package titan3d)
  src/titan3d/core/     solver, numerics, rheology, curvature, sources, DEM, scenario, export (no web deps)
  src/titan3d/laharz/   streams, energy cone and lahar zones, after LaharZ (NumPy and Numba only)
  src/titan3d/api/      routes → controllers → core; schemas; background worker and dispatcher
  src/titan3d/db/       SQLAlchemy repositories and Alembic migrations
  tests/                pytest suite
  openapi.json          API schema (checked by tests)
frontend/               Vite + TypeScript + three.js + Tailwind CSS v4 web app
output/                 runtime database, uploaded DEMs, runs, logs and backups (local only, git-ignored)
dem/                    optional DEM tiles for the CLI and tests (local only, git-ignored)
deploy/                 how to run (uv, service, nginx example, optional Docker)
wiki/                   documentation
PRODUCT.md, DESIGN.md   product and design context
```

## Layers and rules

| Layer | Package | May import | Never imports |
|---|---|---|---|
| Core computation | `titan3d.core` | `titan3d.laharz`, NumPy, Numba, rasterio | FastAPI, pydantic, SQLite, YAML |
| Lahar zones | `titan3d.laharz` | NumPy, Numba | anything else of titan3d |
| Persistence | `titan3d.db` | SQLAlchemy, Alembic | FastAPI, core internals |
| API | `titan3d.api` (`routes` → `controllers` → `core` / `db`; `schemas`; `workers`) | everything | — |
| Entry points | `titan3d.cli`, `titan3d.api.main:create_app`, `create_api_app` | everything | — |
| Frontend | `frontend/src` | three.js, proj4, generated API types | backend code |

- **Routes** only translate HTTP. **Controllers** hold the logic and raise typed `AppError`s (400/404/409/413/422/502/503). The core works on plain dataclasses (`Scenario`, `Grid`, `FlowParams`).
- `ScenarioRequest` (pydantic) is the single validation source for the API, YAML files and the CLI; `LaharRequest` is the same for lahars.
- `tests/test_imports.py` imports every module in a fresh interpreter, which catches circular imports.

## A simulation, end to end

```mermaid
sequenceDiagram
  participant UI as Web app
  participant API as FastAPI
  participant DB as Database
  participant D as Dispatcher
  participant W as Worker process
  UI->>API: POST /api/v1/simulations (ScenarioRequest)
  API->>API: validate schema, grid size, coarse coverage of the DEM
  API->>DB: INSERT job (queued)
  API-->>UI: 202 {id, grid_shape}
  D->>DB: claim queued job (atomic UPDATE)
  D->>W: spawn worker_main(job_id)
  W->>W: load_domain (reproject to local UTM) → Scenario
  W->>DB: provenance + grid
  loop every ~2 s and every frame
    W->>W: save the state (frames/NNNN.npz)
    W->>DB: progress (sim_t, steps, ETA, hmax, runout…), frame stats
    UI->>API: GET /api/v1/simulations/{id} (poll 1.5 s)
  end
  W->>W: write GeoTIFFs, GeoJSON/KML and YAML
  W->>DB: status = completed
  UI->>API: GET /api/v1/simulations/{id}/result?max_cells=640
  API->>API: build or reuse cached viewer bundle
  API-->>UI: gzipped bundle (quantised frames)
```

- **Cancel** sets `cancel_requested`. The worker polls it every second and stops with status `cancelled`.
- **Safe retries:** a client can send its own ID as `external_ref`. This works for simulations and lahars. A unique index makes sure that the same request starts one run, even when it arrives twice at once.
- **Time limit:** the dispatcher stops a run after `TITAN3D_MAX_RUN_HOURS` (default 6) and marks it `failed`, so a stuck run cannot block the queue.
- **Maps before the end:** the terrain is saved before the solver starts, and each state as soon as it is reached. `/api/v1/simulations/{id}/frames/{k}/map` can therefore draw any saved state, also of a run that stopped early.
- **Access:** outside `APP_ENV=local`, every request needs an [access token](API-Reference.md#token) or the Basic Auth password. Titan3D has no user accounts; a client such as Signals manages its own.
- **Restart safety:** workers are daemonic `spawn` processes. On startup, jobs still marked `running` become `interrupted`.
- **Concurrency:** `TITAN3D_MAX_CONCURRENT_RUNS` (default 1), because a run uses all CPUs but two, unless `numerics.n_jobs` says fewer. This limit is per run: several runs together can use more. The server holds an exclusive catalog and output-directory lock, and uses process-local database engines.
- **Monitoring:** liveness (`/api/v1/health`), readiness (`/api/v1/health/ready`) based on recent dispatcher polls, fresh queue statistics (`/api/v1/queue`), cached system health (`/api/v1/system`), and usable engines and limits (`/api/v1/capabilities`).

## A lahar, end to end

A [lahar](Laharz.md) uses the same queue, dispatcher, `jobs` table and `runs/` folder as a simulation. The column `jobs.kind` (`flow` or `lahar`) tells them apart, and an `id` of one kind gives 404 under the address of the other.

1. **Preview.** `POST /api/v1/lahars/preview` fills the DEM and finds the streams and starting points in the request itself, one preview at a time. The streams of the last three areas stay on disk, so the next preview takes seconds.
2. **Submit.** `POST /api/v1/lahars` checks the request and queues it. If a simulation feeds the lahar, titan3d copies its deposit to the lahar's folder first, so the lahar no longer depends on it.
3. **Run.** The worker finds the streams, fills the zone of each starting point and volume, and writes the GIS files. With `uncertainty`, it then runs each lahar many times in threads and counts how often it covers each cell. It also keeps the channel of each lahar. `sim_t` holds the finished share of the work.
4. **Combine.** `GET /api/v1/lahars/{id}/combined/{simulation_id}` puts the largest depth of any completed simulation on the grid of the lahar. The files are made on the first request and kept until the caches are cleared.
5. **Cross-section.** `GET /api/v1/lahars/{id}/section` reads the kept channel and fills the sections of one cell with the kernel of the zones. The server keeps the terrain of the last lahar in memory, so only its first section takes seconds.

The dependency goes one way: `titan3d.laharz` knows nothing of simulations. `core/lahar_link.py` and `core/lahar_combined.py` make the link.

## A DEM upload

1. `POST /api/v1/dems` streams the tiles to `output/dems/<id>/tiles/`, enforcing size and type limits, and creates a `processing` row.
2. A stitching thread runs `core.dem.stitch_tiles`: it validates and resolves the CRS, merges to float32 with NaN nodata, and writes a tiled, deflate-compressed GeoTIFF, in parts of 2048 × 2048 pixels to save memory. It also computes the metadata: bounds, resolution, NaN fraction, highest point and SHA-256.
3. The row becomes `ready`, or `failed` with a plain-language error. The UI polls until then.
4. `GET /api/v1/dems/{id}/preview` builds, once per detail level, a terrain preview in the DEM's central UTM zone. It is quantised uint16 elevation plus a valid-data mask.

## Storage

```
output/                       (project root, sibling to backend/; TITAN3D_OUTPUT_DIR)
  titan3d.db                  SQLite mode: dems, jobs, job_frames, titan3d_alembic_version (WAL)
  examples/                   downloaded Colima example
  dems/<dem id>/              tiles/, mosaic.tif, material.tif (optional), preview_<N>.json.gz, channels_*.npz
  runs/<run id>/              frames/NNNN.npz, grid.npz, maxima.npz, stats.json, meta.json,
                              summary.json, scenario.yaml, max_depth.tif, max_speed.tif,
                              inundation.geojson, inundation.kml, bundle_<N>.json.gz, run.log
  runs/<lahar id>/            zones.tif, zones.geojson, zones.kml, zones.npz, points.geojson,
                              proximal_zone.geojson (with a cone), streams.tif, summary.json, lahar.yaml,
                              channels.npz, probability.tif, .geojson and .npz (with uncertainty),
                              titan3d.npz (copy of a deposit), combined/<run id>/, run.log
  logs/titan3d.log            rotating server log
  backups/                    portable database and artifact archives
```

MySQL stores its catalog on the configured database server, while uploaded DEMs, artifacts, logs and backups continue to use the output directory. Managed file references are stored relative to the output root. See [database management](../deploy/README.md#database-management) for migrations, backup and offline transfers.

## Conventions

- **Grids:** arrays are `[j, i] = [y, x]`, with `j` increasing northward. Cell centres are in CRS metres (local UTM chosen from the anchor: EPSG:327zz south, 326zz north). `Grid.x0, y0` is the south-west cell centre.
- **three.js world (km):** `X = east`, `Z = −north`, `Y = (b − zmin)·vex`. Triangles are wound counter-clockwise seen from above (`a,b,c / b,d,c`).
- **Time:** frames at `t = 0, Δt_out, …, t_end`. Per-frame stats: `t, steps, vol, vol_out, released_m3, hmax, umax, area (km², h > 0.1 m), runout (m from the first source)`.
- **Bundles** (browser playback): depth is `uint8 = round(255·sqrt(h/hmax))` and speed is `uint8 = round(255·|u|/vmax)`, zlib-compressed and base64-encoded. Grids larger than the detail level are reduced by block maximum (depth, speed) and block mean (terrain).

## Key design decisions

| Decision | Why |
|---|---|
| Active-window solver | Flows cover a small part of the domain for most of a run; computing only the wet bounding box is exact and gives large speed-ups. |
| Numba kernels with a NumPy reference | Numba is much faster; tests compare it with the readable NumPy version. |
| Lahar zones rewritten, not wrapped | LaharZ is a desktop program whose calculation sits inside its window, and it needs GDAL, RichDEM and QGIS. The rewrite adds no dependency and marks the [same cells](Laharz.md#checks). |
| Spawned worker processes | A long run never blocks the API, and a crash stops only its own process. |
| SQLite (WAL) or MySQL | SQLite needs no setup; MySQL suits a shared server. The same repositories serve both. |
| Heights in the vertex shader; frames as RG8 textures | Vertical exaggeration is a uniform, and playback uploads two frames instead of rewriting vertex buffers. |
| Plan view is an orthographic, north-up figure | Map furniture (graticule, scale bar) is exact only in plan view; 3D is labelled "not to scale". |
| Combined and API-only serving | One command is enough for a single user, and other programs can use the API without the web app. |
| Versioned API and health probes | External clients can pin `/api/v1` and check readiness and queue capacity with lightweight requests. |
