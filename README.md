# titan3d

**titan3d** is a Python re-implementation of the [Titan2D](https://github.com/titan2d/titan2d) depth-averaged granular-flow model. It comes with a web app, a versioned REST API and a headless CLI for setting up, running and analysing simulations of volcanic mass flows on real terrain.

```
 DEM tiles ──► stitch + reproject ──► Solver (NumPy/Numba) ──► frames, maxima ──► GeoTIFF · GeoJSON · KML
 (upload)      (rasterio, UTM)        background worker       DB progress      3D playback + figures
```

<table>
  <tr>
    <td width="25%" valign="top" align="center">
      <a href="assets/setup.png"><img src="assets/setup.png" alt="Setup view: Semeru DEM with natural-colour relief, a pile at the summit, the computational domain and the scenario form"></a>
      <br><sub><b>Setup</b></sub>
    </td>
    <td width="25%" valign="top" align="center">
      <a href="assets/results-plan.png"><img src="assets/results-plan.png" alt="Results in plan view: maximum flow depth envelope on a hillshade with UTM graticule, contours, colourbar, flow readouts and time series"></a>
      <br><sub><b>Results, plan</b></sub>
    </td>
    <td width="25%" valign="top" align="center">
      <a href="assets/results-3d.png"><img src="assets/results-3d.png" alt="Results in 3D: the maximum-depth envelope draped on the Semeru terrain in a perspective view"></a>
      <br><sub><b>Results, 3D</b></sub>
    </td>
    <td width="25%" valign="top" align="center">
      <a href="assets/system.png"><img src="assets/system.png" alt="System page: condition summary, disk, memory and CPU usage bars with limits, and the checklist of the original Titan2D engine"></a>
      <br><sub><b>System</b></sub>
    </td>
  </tr>
</table>

## Contents

- [Introduction](#introduction)
- [Requirements](#requirements)
- [Installation](#installation)
  - [From source](#from-source)
  - [Update titan3d](#update-titan3d)
  - [Original Titan2D engine (optional)](#install-the-original-titan2d-engine-optional)
- [Files to prepare](#files-to-prepare)
- [Running titan3d](#running-titan3d)
- [Deploying behind nginx](#deploying-behind-nginx)
- [Using the web app](#using-the-web-app)
  - [1. Setup](#1-setup)
  - [2. Run](#2-run)
  - [3. Results](#3-results)
  - [Runs, presenter mode and themes](#runs-presenter-mode-and-themes)
  - [Examples and model guide](#examples-and-model-guide)
  - [System](#system)
- [Parameters](#parameters)
- [Outputs](#outputs)
- [Command line](#command-line)
- [HTTP API](#http-api)
- [Model and numerics](#model-and-numerics)
- [Verification](#verification)
- [Troubleshooting](#troubleshooting)
- [Repository layout](#repository-layout)
- [Development](#development)
- [Roadmap](#roadmap)
- [References](#references)

## Introduction

Titan2D simulates dry granular mass flows, such as block-and-ash flows, debris avalanches and rock avalanches, over a digital elevation model (DEM). It solves the depth-averaged Savage–Hutter equations with Coulomb basal friction.

titan3d keeps the same governing equations and numerics family. It replaces the C++/AMR code with a compact, tested NumPy/Numba solver behind a FastAPI service:

- **For hazard analysts:**
  - place a collapse pile or a vent on a DEM, run a high-resolution scenario, and follow its progress;
  - brief on the result as a scientific figure (UTM grid, scale bar, colourbar, auto-written caption);
  - hand the maxima on as GeoTIFF, GeoJSON or KML.
- **For researchers:**
  - every parameter is explicit and reproducible: YAML configs, provenance (code version, DEM hash) on every run;
  - mass balance is reported;
  - the core is plain Python with verification tests.
- **For outreach:** 3D playback in real time, and a presenter mode with plain-language labels.

The [Titan2D method](#titan2d-method) runs Titan2D 4.2.0's calculation in
Python, without Docker. It passes the four Colima screening criteria at 10, 5 and 2.5 m. It is the default engine for single-phase scenarios.
The optional [original Titan2D engine](#original-titan2d-engine) executes the
official 4.2.0 binary with its native multilevel adaptive mesh. It also runs
two-phase flow, and needs
[Docker](#install-the-original-titan2d-engine-optional). Its integrated
Colima replay reproduces all 151 shared native states exactly.

Results are model output, not official hazard maps.

More documentation is in the [wiki](wiki/Home.md): [Titan2D model](wiki/Titan2D.md), [Architecture](wiki/Architecture.md), [Material map guide](wiki/Material-Map.md), [Backend](wiki/Backend.md), [Frontend](wiki/Frontend.md), [CLI Reference](wiki/CLI-Reference.md) and [API Reference](wiki/API-Reference.md).

The [terminology guide](wiki/Terminology.md) explains Adaptive Mesh Refinement
(AMR), grid spacing versus numerical order, solver acronyms, physical parameters
and comparison metrics such as runout, IoU and RMSE.

## Requirements

| What | Version | Notes |
|---|---|---|
| [uv](https://docs.astral.sh/uv/) | 0.11+ | Installs Python 3.12 and every backend dependency. No separate Python needed. |
| [Node.js](https://nodejs.org/) | 22+ (with npm) | Only for a git checkout, to build the web UI. The PyPI package includes it. |
| OS | Windows 10/11, Linux, macOS 15+ on Apple silicon | Rasterio and Numba ship binary wheels, so GDAL and a C compiler are not required. |
| CPU / RAM | 4+ cores, 8 GB+ | A run uses all CPUs but two, or [as many as you choose](wiki/CLI-Reference.md#titan3d-run). A 20 m domain of about 1 million cells needs about 150 MB of solver memory, and frames are written to disk. |
| Browser | Current Chrome, Edge, Firefox or Safari | WebGL 2 is required for the map and 3D view. |
| Disk | ~1 GB per large study | Stitched DEMs, plus per-run frames and outputs in `output/`. |
| Docker | Optional | Only for the [original Titan2D engine](#install-the-original-titan2d-engine-optional). |

## Installation

```bash
uv tool install --python 3.14 titan3d     # as an app
titan3d serve                             # http://127.0.0.1:8000
```

This needs only uv: the package includes the web UI. `--python 3.14` matters: Python 3.15 does not work yet, because h5py has no ready-made package for it. In your own Python project, use `uv add titan3d` and `uv run titan3d serve` instead; then `import titan3d` works too. Update with `uv tool upgrade titan3d` or `uv lock --upgrade-package titan3d`.

An installed copy keeps `.env` and `output/` in **the folder you start it in**. Choose another with `titan3d --home PATH serve` or `TITAN3D_HOME`. The rest of this guide shows `uv run titan3d` from `backend/` in a git checkout; with an installed copy, type `titan3d` in any folder.

### From source

For development, or to use the newest code:

```bash
git clone https://github.com/martanto/titan3d.git
cd titan3d

# 1. web UI (build once)
cd frontend
npm ci
npm run build

# 2. backend (creates backend/.venv with Python 3.12 and all dependencies)
cd ../backend
uv sync
```

Check the installation:

```bash
uv run titan3d --version
uv run pytest -q          # optional local regression tests
```

Then [start it](#running-titan3d).

### Update titan3d

For a git checkout. Stop the server, then run from the project root:

```bash
git pull
cd frontend
npm ci
npm run build
cd ../backend
uv sync
```

Start the server again. A local installation updates its database when it starts. With `APP_ENV=staging` or `production`, first make a [backup](wiki/CLI-Reference.md#titan3d-database-backup) and run `uv run titan3d database migrate`.

### Install the original Titan2D engine (optional)

Most simulations do not need this. Install it when you want:

| Feature | Original engine |
|---|---|
| Single-phase flow with Coulomb or Voellmy friction, discharge lines, measuring points | Not needed; only to compare results |
| Two-phase flow | Recommended |

Titan2D 4.2.0 is a Linux program, so it runs inside Docker on every platform. It needs two things:

- **Docker**, with its engine running. The Docker command-line client alone is not enough.
- **The Titan2D toolchain**: the official `titan` program with the libraries it needs, repackaged for titan3d. It is a 51 MB download and takes about 150 MB on disk.

**1. Run setup.** From `backend/`:

```bash
uv run titan3d titan2d setup
```

It checks what is there, handles only what is missing, and asks before it installs or starts Docker:

| | Windows | Linux | macOS |
|---|---|---|---|
| Installs Docker with | Docker Desktop, through `winget` | Docker's official script (needs `sudo`) | Colima and the Docker client, through Homebrew |
| Afterwards | Restart Windows if asked, open Docker Desktop once, then run setup again in a new terminal | If permission is denied, run `sudo usermod -aG docker $USER` and log in again | Keep the project in your home folder, the only one Colima shares |
| Tested | Yes | Not yet | Not yet; Apple Silicon is slower because it emulates x86-64 |

You can also [install Docker yourself](https://docs.docker.com/get-started/get-docker/), start it, and then run setup. Setup downloads the runtime image (Ubuntu 18.04, about 100 MB) and the toolchain, and verifies the toolchain's SHA-256.

**2. Check it.** Run this, or open **System** in the app, which shows the same checklist:

```bash
uv run titan3d titan2d setup --check
```

```
[ok] Docker: Installed
[ok] Docker engine: Running, version 29.10.2
[ok] Runtime image: Ubuntu 18.04, available
[ok] Titan2D 4.2.0 toolchain: .../output/titan2d-toolchain
```

**3. Use it.** **Original Titan2D 4.2.0** now appears in Setup, in the **Solver** section. Without the installation, Setup offers only Titan3D. On the command line, add `--engine titan2d` to `titan3d run`.

**Without internet on the server:** download [`titan2d-runtime-4.2.0-r1.tar.gz`](https://github.com/martanto/titan3d/releases/tag/titan2d-runtime-4.2.0-r1) on another computer and pass it with `--archive FILE`. The runtime image must then already be in Docker.

The toolchain goes to `output/titan2d-toolchain/`; `TITAN3D_NATIVE_TITAN2D_TOOLCHAIN` changes that. More detail: [original engine guide](wiki/Titan2D-Native-Engine.md). Problems: [Troubleshooting](#troubleshooting).

## Files to prepare

titan3d needs only a DEM. Everything else is set in the app or in a YAML file.

### DEM (required)

- **Format:** GeoTIFF, one band holding elevation in metres a.s.l. Integer or float types both work.
- **CRS:**
  - Tiles with an embedded CRS are used as-is. Tiles in different CRSs are warped to the first tile's CRS.
  - Tiles without a CRS are accepted only if their bounds are longitude/latitude; they are then read as WGS 84. Indonesian DEMNAS tiles ship this way.
- **Tiles:** any number of adjacent tiles. They are mosaicked on the server, and gaps stay as "no data".
- **No data:** declared nodata values, NaN, and sentinels below −1000 m (for example −9999 or −32767) are treated as missing.
- **Resolution:** anything from about 5 m to 90 m. The grid spacing you run at is chosen separately (minimum 2.5 m, or 10 m for two-phase flow).
- **Coverage:** the computational domain is cut around the release and must lie inside the DEM. More than 0.5 % missing data is rejected with a message naming the side.

titan3d ships without a DEM, and nothing is stitched at startup. Supply your own in one of two ways:

1. **Upload in the app:** Setup → **Terrain** → **Upload**, then choose or drop one or more GeoTIFF files. Upload each area as its own DEM: tiles that are far apart are rejected, because the mosaic must span the gap between them (the limit is 1 billion pixels).
2. **Command line:** pass a mosaic or a folder of tiles with `titan3d run --dem PATH`. The git-ignored `dem/` folder is a convenient place to keep tiles; the server does not read it. Semeru DEMNAS tiles come from Badan Informasi Geospasial (BIG).

### Scenario file (optional)

A YAML file with the same fields as the Setup form (see [Parameters](#parameters)). Create a commented template with `uv run titan3d init-config -o scenario.yaml`. You can load it in the app (**Load**, at the top of Setup) or run it from the command line.

## Running titan3d

```bash
cd backend
uv run titan3d serve                     # http://127.0.0.1:8000  (UI + API)
uv run titan3d serve --host 0.0.0.0      # reachable from other machines on the network
```

Open http://127.0.0.1:8000 in a browser. API documentation is at http://127.0.0.1:8000/api/v1/docs.

For an API-only installation, install the backend with `uv sync` and run:

```bash
uv run titan3d api serve --host 127.0.0.1 --port 8000
```

Both server commands accept `--host`, `--port` and `--reload`. Node.js and a frontend build are required only for the web UI. The direct YAML command `uv run titan3d run --config scenario.yaml --dem PATH` runs a simulation independently of the server.

- **Settings:** set them as environment variables or create the project-root `.env` from [.env.example](.env.example) with `uv run titan3d env init`, and run backend commands from `backend/`. The output folder, database selection, concurrency, upload limits and optional basic auth (`TITAN3D_BASIC_AUTH_USER` / `TITAN3D_BASIC_AUTH_PASSWORD`) are covered in [deploy/README.md](deploy/README.md). `APP_TRUSTED_HOSTS` and `APP_CORS_ORIGIN` default to `["*"]` and can be restricted to deployment hostnames and browser origins. [frontend/.env.example](frontend/.env.example) documents the optional `VITE_API_BASE_URL`: set it before `npm run build` when the page and the API have different addresses.
- **Server restarts:** runs execute in background worker processes. A run that is in progress when the server stops is marked *interrupted* and can be restarted with **Run again**.
- **Docker and services:** Docker is optional. Docker Compose and Windows/Linux service setups are also in [deploy/README.md](deploy/README.md).

## Deploying behind nginx

For a shared server, run titan3d on `127.0.0.1:8000` and put nginx in front for TLS, large uploads, static caching and (optionally) basic auth. A complete reference configuration is in [deploy/nginx.conf.example](deploy/nginx.conf.example).

1. **Build and run the app** on the server (Linux example, repository in `/opt/titan3d`):
   ```bash
   cd /opt/titan3d/frontend && npm ci && npm run build
   cd /opt/titan3d/backend && uv sync
   ```
   Keep `uv run titan3d serve` (bound to 127.0.0.1) running with the systemd unit from [deploy/README.md](deploy/README.md).
2. **Install the site:**
   ```bash
   sudo cp /opt/titan3d/deploy/nginx.conf.example /etc/nginx/sites-available/titan3d
   sudo ln -s /etc/nginx/sites-available/titan3d /etc/nginx/sites-enabled/
   # edit server_name, certificate paths and /opt/titan3d paths, then:
   sudo nginx -t && sudo systemctl reload nginx
   ```
3. **TLS:** `sudo certbot --nginx -d titan3d.example.org`. For an HTTP-only intranet, use the commented `listen 80` server at the end of the example instead.
4. **Authentication (pick one):**
   - nginx: `sudo htpasswd -c /etc/nginx/titan3d.htpasswd <user>`, then uncomment `auth_basic` in the example;
   - or the app: set `TITAN3D_BASIC_AUTH_USER` and `TITAN3D_BASIC_AUTH_PASSWORD`.

   `/api/v1/health` and `/api/v1/health/ready` stay open either way. Restrict detailed system diagnostics and cache administration to the administrator network. Configure trusted hostnames, browser origins and rate limits as described in [External API access](deploy/README.md#external-api-access).

What the example takes care of:

| Setting | Why |
|---|---|
| `client_max_body_size 4g`, `client_body_timeout 600s`, `proxy_request_buffering off` | Multi-file DEM uploads (up to 1 GB per file by default) stream straight to the app. |
| `proxy_read_timeout 600s` | The first request for a result or preview bundle builds it, which can take a while for large runs. |
| `location /assets/` with `immutable` caching; `location /` with `try_files … /index.html` and `no-cache` | nginx serves the built UI directly: hashed bundles are cached forever, while `index.html` always revalidates after a rebuild. This is optional, because the app can serve `frontend/dist` itself. |
| `location /api/` → `http://127.0.0.1:8000` | API, uploads and downloads go to the app. |
| `gzip on` for static types | API JSON is already gzipped by the app, and playback bundles are served pre-compressed; nginx does not re-compress them. |

titan3d must be served at the root of a domain or subdomain. A sub-path such as `/titan3d/` is not supported.

## Using the web app

The top bar provides **Setup**, **Runs**, **Results**, **System**, **Examples** and **Model guide**. Terrain and simulation views include a map figure with a UTM graticule, scale bar, north arrow and a descriptive caption.

Map tools are in the upper right:
- **Plan / 3D:** the map view or a perspective view.
- **Natural / Hillshade:** a natural-colour relief synthesised from the DEM (not imagery), or a greyscale hillshade.
- **Zoom in / out, Reset view.**

Interaction: drag to pan (plan) or orbit (3D), scroll to zoom, and hover or tap to read coordinates and elevation.

### 1. Setup

The panel lists folding sections; a closed section shows its current values. The button at the top right hides the panel, so the map fills the window. Work from top to bottom:

1. **Name, flow model and solver:** in **Solver**, choose **Titan3D (Titan2D method)** (default) or **Original Titan2D 4.2.0**. The second one appears only when the server has it: it needs [Docker and the toolchain](#install-the-original-titan2d-engine-optional). Choosing two-phase flow selects it when it is ready and the release allows, otherwise an experimental Python solver. Every choice shows the same sections; options it does not support are disabled with the reason. Setup remembers each engine’s numerical options and displays native runtime and terrain readiness before Run.
2. **Terrain:**
   - Choose a DEM. Each one shows its tile count, pixel size, extent and percentage of missing data.
   - Or press **Upload**: drop GeoTIFFs, name the DEM, then press *Upload*. A progress bar shows the upload, then the stitching. The new DEM is selected when ready, and stitching errors are shown in plain language.
3. **Release:**
   - **Pile:** a paraboloid or cylinder released at t = 0. Set its thickness and radius, or type a volume (`2e7`, `8 500 000`) and choose which of the two stays fixed. Shape conversion preserves volume by adjusting the other dimension. Piles appear as filled footprints on the terrain.
   - **Vent:** a flux source that adds material over time. Its rate falls linearly to zero, as in Titan2D, or stays constant.
   - Select a source, then click the map to place it. Sources can also be typed as longitude/latitude.
4. **Computational domain:**
   - Distances west/east/south/north of the first source, in km. The dashed box on the map shows the domain.
   - Keep the expected runout path inside it. Material that leaves is counted as outflow.
5. **Material:** rheology (Coulomb, Voellmy or Pouliquen–Forterre), friction angles, earth-pressure model and the curvature term. See [Parameters](#parameters).
6. **Measurements (optional):** add a discharge line or a point, then click the map to place it. The arrow on a line shows the direction that counts as positive. Single-phase flow only.
7. **Resolution and time:**
   - Grid spacing presets: **Quick 40 m**, **Standard 20 m**, **Fine 10 m**, or a custom value. Halving Δx costs about 8× the runtime.
   - Simulated time and output interval. **Solver** holds the kernels, the mesh and **CPUs**: how many a run may use, at most all but two of the server.
8. **Estimate:** grid size, cell count, solver memory, released volume and a runtime class (seconds, minutes, tens of minutes, hours). It updates as you edit and checks terrain eligibility. Run stays disabled until the visible fields and current scenario check are valid.
9. **Load / Save** (top of the panel): reload or save the scenario as YAML.
10. **Run simulation:**
   - The scenario is validated against the DEM before it is queued. For example, a domain outside the DEM's coverage is rejected with the reason.
   - The draft is kept in the browser between visits.

### 2. Run

After **Run simulation** the app switches to the progress view. This is the loading view for long runs:

- **Phases:** queued → cutting and reprojecting the domain → compiling solver kernels (first run only, about 10 s) → solving → writing outputs. Each phase is shown as it happens.
- **Progress:**
  - simulated time `t` of `t_end` with a progress bar;
  - elapsed time and an estimate of the time remaining;
  - number of time steps.
- **Flow so far:**
  - runout, maximum speed, maximum depth, inundated area;
  - mass in the domain and the fraction that left it;
  - live runout and speed curves.
- **Cancel run:** stops the solver within about a second.

You can close the page or start another setup. The run continues on the server and appears under **Runs**. By default one run executes at a time and further runs queue.

### 3. Results

A finished run opens on the **briefing figure**: the maximum flow depth over the whole run, in plan view on a hillshade.

- **Strip under the map:** quantity, playback and rate. It also works with the panel hidden.
  - *Maximum depth* (envelope, Crameri lajolla), *Depth* at time t (batlow) or *Speed* at time t (imola).
  - Every colourbar states its units, its scale (square-root for depth) and the colour-map citation.
  - The envelope includes the release area. Its colour scale is set by the flow outside that area; where the starting pile is deeper it takes the darkest colour, and the colourbar states its depth. Clear *Release area* to hide it.
  - The flow edge is outlined at the threshold (0.05 m for depth, 0.1 m for the envelope).
- **Playback:**
  - Play/pause, step and the time slider; rates from 1× (real time) to 40×. Playback holds on the final deposit.
  - Keyboard: **Space** plays/pauses, **← / →** step one frame.
- **Flow readouts:** runout from the first source; mobility **H/L** shown next to tan φ<sub>bed</sub>; peak depth and speed; inundated area (h > 0.1 m); mass in the domain and outflow.
- **Time series:** runout, maximum speed and inundated area against time, with axes. Click to seek.
- **Measurements:** for runs with discharge lines or points: volume crossed and peak rate per line; arrival, maximum depth and speed per point; and a chart over time. Discharge reads slightly low, by 1 to 5 % in the Colima tests at 10 m.
- **Figure and files:**
  - **Export figure** saves a PNG of the current view with furniture, colourbar and caption.
  - **Copy caption** copies the caption, which includes all parameters and provenance.
  - Downloads: see [Outputs](#outputs).
- **Display:**
  - Vertical exaggeration (3D, always stated on the map).
  - Thin-flow exaggeration (optional, always badged).
  - Contours (labelled index contours in m a.s.l.).
  - Playback detail (320/640/1024 cells per side, for the browser only; downloads keep full resolution).
- **Parameters, Provenance, Model notes:**
  - the exact inputs;
  - titan3d version and git commit, DEM SHA-256, NumPy/Numba versions, CPUs used;
  - the model's limits.
- **Run again** (same scenario) or **Edit as new** (copy to Setup).

### Runs, presenter mode and themes

- **Runs:**
  - Lists all runs with status, live progress, grid and solver time.
  - Actions: open, run again, delete (with a confirm step).
  - Failed or interrupted runs show the error and a link to the solver log.
- **Presenter mode** (in Results):
  - hides the panel and switches to the 3D view (vertical exaggeration 1.5×, badged);
  - plain-language legend ("Flow thickness", "Deepest flow reached");
  - real-time, 2× and 5× playback; **Esc** exits.
- **Theme:** the top-right button cycles system / light / dark.

### Examples and model guide

The **Examples** page provides the Colima reference DEM and scenario presets for Coulomb, Voellmy and Pitman–Le, plus the original Titan2D engine when its runtime is available. It can download the terrain for you (2 MB), and includes a Coulomb case with a made-up material map. See [the Colima example](wiki/Colima-Example.md). The **Model guide** explains simulation parameters and motion using interactive figures and equations.

### System

The **System** page shows server and application health. It is not realtime: one reading is reused for 5 minutes, and **Re-measure** reads again.

- **Summary:** overall condition (the worst status below), when it was measured, host, OS, Python and titan3d versions, app and server uptime, environment and serving mode.
- **Server:**
  - disk (the partition holding the output folder), memory (physical RAM, excluding reclaimable cache) and CPU (utilisation and load average where the OS reports it);
  - each has a usage bar with the warning and critical limits marked;
  - limits: disk and memory warn from 80 % and are critical from 90 %; CPU warns from 80 % and is critical from 95 %.
- **Services:**
  - SQLite or MySQL (probe time, backend and connection details);
  - the job queue (running, queued, worker processes, failed or interrupted in the last 24 h);
  - the Numba solver kernels (version, threads);
  - the DEM store (ready, stitching, failed).
- **Original Titan2D engine (optional):** a checklist of Docker, its engine, the runtime image and the toolchain, with what to do for each one that is not ready. It does not affect the overall condition.
- **Storage:** sizes of run outputs, DEMs, local database files (SQLite), logs, backups and regenerable caches. **Clear caches** removes only terrain previews and playback bundles, after a confirm step; they are rebuilt on request.

API consumers can use `GET /api/v1/health/ready` to check readiness and `GET /api/v1/queue` for fresh aggregate job counts and worker capacity. See [API health and queue monitoring](wiki/API-Reference.md#health).

## Parameters

The Setup form, YAML file and API share the `ScenarioRequest` validation schema. Defaults describe a single-phase summit collapse at Semeru. Set `model: pitman-le` for two-phase flow, with `numerics.engine: titan2d` for the original engine or `titan2d-method` for the experimental Python solver ([verification](wiki/Pitman-Le-Verification.md)).

### Release sources

| Field | Default | Range | Meaning |
|---|---|---|---|
| `piles[].lon`, `.lat` | 112.9225, −8.1080 | WGS 84 | Pile centre |
| `piles[].height` | 60 m | 0–1000 | Peak thickness H |
| `piles[].radius` | 300 m | 0–10 000 | Radius R. Paraboloid volume = π R² H / 2 (8.5 × 10⁶ m³ by default); cylinder volume = π R² H |
| `piles[].radius_minor`, `.orientation_deg` | `null`, 0° | 0–10 000 m, 0–360 | Makes the pile an ellipse: radius across the first one, and the azimuth of the first radius, clockwise from north. R² above becomes R₁R₂ |
| `piles[].speed`, `.direction_deg` | 0 m/s, 0° | 0–200, 0–360 | Initial velocity (azimuth clockwise from north) |
| `piles[].solid_fraction`, `flux_sources[].solid_fraction` | unset | [0, 1) | Solid volume fraction, required for each Pitman–Le source |
| `piles[].shape` | `paraboloid` | `paraboloid` / `cylinder` | Cells crossing a cylinder's edge are filled in proportion to the covered area |
| `flux_sources[].lon`, `.lat` | — | WGS 84 | Vent centre |
| `flux_sources[].radius` | 100 m | 0–5000 | Footprint radius (paraboloid profile) |
| `flux_sources[].radius_minor`, `.orientation_deg` | `null`, 0° | 0–5000 m, 0–360 | Elliptical vent, as for piles |
| `flux_sources[].influx` | 1 m/s | 0–50 | Extrusion rate at the centre when the vent opens (depth added per second) |
| `flux_sources[].profile` | `linear-decay` | `linear-decay` / `constant` | Rate over time: falls linearly to zero as in Titan2D, or stays constant |
| `flux_sources[].start`, `.duration` | 0 s, 60 s | ≥ 0, > 0 | Active interval. Volume = π R² · influx · duration / 4 (`linear-decay`) or / 2 (`constant`) |
| `flux_sources[].speed`, `.direction_deg` | 0 m/s, 0° | 0–200, 0–360 | Initial velocity of the added material (azimuth clockwise from north) |

At least one pile or vent is required, and at most 32 sources.

### Domain

| Field | Default | Meaning |
|---|---|---|
| `domain.west_km`, `east_km`, `south_km`, `north_km` | 6, 16, 14, 6 | Distances from the anchor (the first source, unless `center_lon`/`center_lat` are set) in km. The domain is reprojected to the anchor's UTM zone. |
| `domain.center_lon`, `center_lat` | unset | Optional explicit anchor |

### Material

| Field | Default | Range | Meaning and guidance |
|---|---|---|---|
| `material.rheology` | `coulomb` | `coulomb` / `voellmy` / `pouliquen-forterre` | Basal resistance law. The values of `pouliquen-forterre` are in `material.pouliquen_forterre` ([fields](wiki/API-Reference.md#materialpouliquen_forterre)) |
| `material.phi_bed_deg` | 24° | 0–60 | **Basal friction angle.** Controls runout: a Coulomb flow travels until its mobility H/L falls to about tan φ<sub>bed</sub>. Long-runout block-and-ash flows usually need much lower values than the default. Calibrate against mapped deposits. |
| `material.phi_int_deg` | 34° | 0–60 | Internal friction angle, used by the Savage–Hutter earth-pressure coefficient |
| `material.mu` | 0.12 | 0–1 | Voellmy dry-friction coefficient (Voellmy only) |
| `material.xi` | 1000 m/s² | 0–10 000 | Voellmy turbulence coefficient; lower values mean more velocity-dependent drag (Voellmy only) |
| `material.earth_pressure` | `savage-hutter` | `savage-hutter` / `hydrostatic` | Active/passive k from φ<sub>int</sub> and φ<sub>bed</sub>, or k = 1. Single-phase flow follows Titan2D: `savage-hutter` with Coulomb, `hydrostatic` with Voellmy and Pouliquen–Forterre |
| `material.curvature` | `true` | | Adds the centripetal bed-curvature term to the normal stress (more friction in concave bends) |
| `material.stopping` | `none` | `none` / `drag-based` / `static-friction` | `drag-based` stops motion where friction exceeds inertia; it slows late creep but does not hold a flow at rest, and Voellmy always uses it. `static-friction` (`titan2d-method` only, not part of Titan2D) also holds deposits at rest. Single-phase flow only |

For the Python two-phase solver, `material.two_phase` specifies solid/fluid densities, dynamic viscosity, particle diameter, gravity and optional paired reference scales. It requires Coulomb solid friction and valid Savage–Hutter angles. The original engine fixes these values, so leave `two_phase` out there; its piles must share one solid fraction and start at rest, and it has no two-phase vents. The full field list and constraints are in the [API schema reference](wiki/API-Reference.md#materialtwo_phase).

### Measurements

Single-phase runs can report the discharge across lines (`measurements.planes`) and depth and speed at points (`measurements.points`), with either engine. See the [fields](wiki/API-Reference.md#measurements). Results appear in the app and in `measurements.csv`.

### Resolution, time and numerics

| Field | Default | Range | Meaning |
|---|---|---|---|
| `numerics.engine` | `titan2d-method` | `titan2d-method` / `titan2d` | [Titan2D's calculation in Python](#titan2d-method), or the original Titan2D 4.2.0 in Docker. Recommended for two-phase flow |
| `numerics.dx` | 20 m | 2.5–500 (10–500 for two-phase flow) | Python grid spacing or original-engine raster spacing. Presets 40 / 20 / 10 m. |
| `t_end` | 300 s | up to 86 400 | Simulated duration |
| `output_every` | 2 s | > 0–3600 | Output interval must not exceed the duration, and `t_end / output_every ≤ 2000` |
| `numerics.cfl` | 0.4 | 0.05–0.9 | Two-phase flow only: Courant number of the adaptive time step |
| `numerics.precision` | `float64` | `float64` / `float32` | `float32` is for two-phase flow only |
| `numerics.backend` | `numba` | `numba` / `numpy` | Compiled parallel kernels, or the slower NumPy reference |
| `numerics.h_dry` | 0.001 m | | Two-phase flow only: depth below which velocity is set to zero |
| `numerics.amr` | `false` | boolean | Adaptive mesh with `dx` as the finest spacing: Titan2D's own multilevel mesh, or an experimental mesh with two cell sizes for two-phase flow |
| `numerics.length_scale_m` | 4000 m | > 0 | Titan2D's length scale (single-phase) |
| `numerics.height_scale_m` | `null` | > 0 or `null` | Titan2D's height scale (single-phase); `null` uses the cube root of the analytic release volume |
| `numerics.order` | `first` | `first` / `second` | Order of Titan2D's calculation (single-phase). `second` smears the flow less but needs Coulomb friction |
| `numerics.cells_across_axis` | 16 | 4–128 | Original Titan2D only: mesh cells across the smallest pile or vent |
| `name`, `dem_id` | | | Scenario name and DEM identifier (assigned on upload; not used by `titan3d run`) |

### Titan2D method

This is the default engine. In YAML it is `numerics.engine: titan2d-method`.
On the command line, use `--engine titan2d-method`. The engine supports piles and vents
with single-phase flow: Coulomb friction with Savage–Hutter pressure and bed friction ≤
internal friction, or Voellmy with hydrostatic pressure. It uses a uniform float64 grid
and calculates its own timestep and dry depth, so leave `cfl` and `h_dry` at their
defaults. Set `numerics.amr: true` or use `--amr` for Titan2D's own multilevel adaptive
mesh, with `dx` as the finest cell; it is closest to the original at 5 m or finer. See the [Colima example](wiki/Colima-Example.md), the
[comparison with Titan2D](wiki/Titan2D-Sources-Comparison.md) and the
[Coulomb verification](wiki/Titan2D-Coulomb-Parity.md).

**Material map:** with Coulomb friction, each surface type (lava, old deposits, a river channel) can have its own
bed friction. Upload a GeoTIFF with a whole number from 1 to 100 per surface type under Setup → Material, then set
an angle for each. On the command line, list them in `material.bed_classes` and add `--material map.tif`. The
original engine accepts it too. See [material maps](wiki/Material-Map-Design.md).

To reproduce the verified application run, download the original Colima DEM
as `dem/colimafinemini.tif`, then run from `backend/`:

```powershell
uv run titan3d run --config tests/colima_titan2d_method.yaml --dem ../dem/colimafinemini.tif --out tests/out_coulomb_parity/cli-5m-repeat
```

The Examples page also provides this configuration with the 30 m cylinder,
55 m radius, 27° basal/37° internal friction, 5 m grid, 150 s duration and
1 s output interval. This Python profile runs without Docker.

### Original Titan2D engine

Select **Original Titan2D 4.2.0** in Setup, or use
`numerics.engine: titan2d`.
This executes the pinned original Linux binary in Docker with the original
multilevel AMR. See [how to install it](#install-the-original-titan2d-engine-optional) and the
[original engine guide](wiki/Titan2D-Native-Engine.md).
It supports single-phase Coulomb, Voellmy and Pouliquen–Forterre with piles and vents,
and two-phase flow with piles, on a valid local UTM GeoTIFF. Native statistics are evaluated on its adaptive
cells. Playback and GIS output use a conservative regular raster of the
saved states, including explicitly labelled sampled maxima; the raw adaptive
states and runtime identifiers are retained with the job.

To reproduce the native Colima case, prepare the runtime and DEM, then run
from `backend/`:

```powershell
uv run titan3d run --config tests/colima_titan2d_native.yaml --dem ../dem/colimafinemini.tif --out tests/out_native_colima
```

## Outputs

Each run is stored in `output/runs/<run id>/`, in the project root of a git checkout or in the folder where an installed copy was started.
The default is independent of the working directory; `TITAN3D_OUTPUT_DIR` overrides it.
For existing installations, see [moving existing data](deploy/README.md#moving-existing-data).

Run artifacts:

| File | Content | Use |
|---|---|---|
| `max_depth.tif` | Maximum flow depth (m), full output resolution, local UTM. Python engines use every step; original Titan2D uses shared saved states. | GIS / QGIS |
| `max_speed.tif` | Maximum speed (m/s), using the same time sampling as maximum depth | GIS |
| `max_solid_depth.tif`, `max_fluid_depth.tif`, `max_solid_speed.tif`, `max_fluid_speed.tif` | Pitman–Le phase maxima | GIS |
| `final_solid_fraction.tif` | Final solid volume fraction (Pitman–Le) | GIS |
| `inundation.geojson` | Outline of cells with h<sub>max</sub> > 0.1 m, WGS 84, with area | GIS / web maps |
| `inundation.kml` | The same outline for Google Earth | Briefings |
| `scenario.yaml` | The exact configuration, reloadable | Reproducibility |
| `summary.json` | Frames, steps, wall time, peak values, runout, area, mass balance | Reports |
| `run.log` | Solver log | Diagnosis |
| `measurements.csv` | Discharge across lines, depth and speed at points, over time | Spreadsheet |
| `native.log`, `native-input.py`, `native-manifest.json` | Original Titan2D runtime log, generated input and manifest for native runs | Reproducibility and diagnosis |
| `frames/NNNN.npz` | Depth and speed per output time (float32) | Further analysis in Python |
| `bundle_<N>.json.gz` | Quantised playback bundle for the browser | Web app |

Standard and phase-specific GIS outputs, configuration, summary and `run.log` can be downloaded from Results or `GET /api/v1/simulations/{id}/files/{name}`. Runs of the original engine also offer `native.log`, `native-input.py` and `native-manifest.json`. See the [artifact names](wiki/API-Reference.md#download-a-file). A two-phase run in the original engine needs about 2 GB while it runs (150 s Colima example); the mesh files are deleted when it succeeds.

## Command line

The [CLI Reference](wiki/CLI-Reference.md) explains every command and option.

```bash
cd backend
uv run titan3d serve [--host 127.0.0.1] [--port 8000] [--reload]
uv run titan3d api serve [--host 127.0.0.1] [--port 8000] [--reload]
uv run titan3d env init [--force]
uv run titan3d --home PATH COMMAND            # other folder for .env and output/
uv run titan3d init-config -o scenario.yaml
uv run titan3d run --dem PATH [--config scenario.yaml] [--engine titan2d-method|titan2d] [--dx 20] [--amr|--no-amr] [--backend numba|numpy] [--precision float64|float32] [--n-jobs N] [--material MAP.tif] [-o OUT]
uv run titan3d titan2d setup [--check] [--yes] [--archive FILE]
uv run titan3d example colima [-o FOLDER] [--archive FILE]
uv run titan3d stitch-dem TILES_OR_DIRS... -o mosaic.tif
uv run titan3d openapi -o openapi.json
uv run titan3d database --help
uv run titan3d build                          # PyPI package (git checkout only)
```

`run` without `--config` runs the default Semeru scenario, so its DEM must cover Semeru. `--dem` is required and accepts a mosaic GeoTIFF or a folder of tiles. Output goes to `output/runs/cli-<timestamp>/` unless `-o` is given, and progress lines are printed while it runs. `--engine` overrides the engine set in the scenario; `titan2d` runs the original Titan2D 4.2.0 and requires Docker and a one-time [`titan2d setup`](#install-the-original-titan2d-engine-optional).

The `database` group provides migration, schema diagnostics, backup/restore, and offline transfer commands for SQLite and MySQL. See [database management](deploy/README.md#database-management) for the supported workflow.

## HTTP API

The web app and external clients use a JSON API under `/api/v1`. It is documented interactively at `/api/v1/docs`, and the schema at `/api/v1/openapi.json` is committed as [backend/openapi.json](backend/openapi.json). Retired unversioned URLs and unsupported versions return HTTP 404. The API version is separate from the application package version and YAML schema version.

| Endpoint | Purpose |
|---|---|
| `GET /api/v1/health` | Liveness and version |
| `GET /api/v1/health/ready` | Readiness (200 or 503) |
| `GET /api/v1/queue` | Current job counts, worker capacity and failures in the last 24 hours (503 if unavailable) |
| `GET/POST /api/v1/dems`, `GET/DELETE /api/v1/dems/{id}`, `GET /api/v1/dems/{id}/preview` | List, upload (multipart, several files), inspect, delete, terrain preview |
| `PUT/DELETE /api/v1/dems/{id}/material` | Set or remove the DEM's material map |
| `POST /api/v1/dems/examples/colima` | Download and register the Colima example terrain with its material map |
| `POST /api/v1/simulations`, `GET /api/v1/simulations[/{id}]` | Queue a scenario, list runs, progress and provenance |
| `GET /api/v1/simulations/{id}/frames` | Per-frame statistics |
| `POST /api/v1/simulations/{id}/cancel`, `/duplicate`, `DELETE /api/v1/simulations/{id}` | Run control |
| `GET /api/v1/simulations/{id}/result`, `/files/{name}` | Playback bundle, downloadable outputs |
| `GET /api/v1/scenarios/default`, `/presets`, `POST /estimate`, `/export`, `/import` | Defaults, presets, cost estimate (`?preflight=true` checks readiness and terrain), YAML |
| `GET /api/v1/capabilities` | Engines that can run now, and the CPU limit for one run |
| `GET /api/v1/system[?refresh=true]`, `POST /api/v1/system/caches/clear` | System health (cached 5 min), clear regenerable caches |

For request and response examples, the complete schema tables and API polling guidance, see [API Reference](wiki/API-Reference.md).

## Model and numerics

Single-phase flow uses the **Titan2D method**, which follows Titan2D 4.2.0's
calculation in Python: depth-averaged conservation of mass and momentum over a
bed `b(x, y)`.

- **Basal resistance:** Coulomb friction, or Voellmy with μ and ξ.
- **Internal friction:** Savage–Hutter earth pressure and the internal shear term, with Coulomb.
- **Gravity and pressure:** projected onto the bed slope, with slopes sampled from the DEM as Titan2D does.
- **Bed curvature:** adds to the normal stress in each flow direction.
- **Sources:** paraboloid and cylinder piles at t = 0, and vents.
- **Fluxes:** HLL, first order by default or Titan2D's second order, which also works with Voellmy and Pouliquen–Forterre here.
- **Time step and dry depth:** Titan2D's own rules, from the length and height scales.
- **Mesh:** a uniform UTM grid by default, or Titan2D's multilevel adaptive mesh.
- **Stopping:** none by default, as in Titan2D. Static friction can hold deposits at rest.
- **Active window:** on the uniform grid, only the area holding material is computed.
- **Outflow accounting:** in-domain volume plus outflow equals released volume.
- **Kernels:** Numba (parallel), with a NumPy reference for the uniform grid.

The [dimensional derivation](wiki/Titan2D-Coulomb-Parity.md#dimensional-translation-of-the-reference-corrector)
gives the equations. [Titan2D and the titan3d model](wiki/Titan2D.md) explains them in more detail.

**Two-phase flow** runs in the original Titan2D engine, or in an experimental Python [Pitman–Le solver](wiki/Pitman-Le-Design.md), with
an optional one-level [adaptive mesh](wiki/AMR-Design.md).

**Performance:** the default Semeru domain (22 × 20 km at 20 m, 1,100 × 1,000 cells) simulates 300 s in about two minutes on a 20-thread laptop CPU.

## Verification

The [historical Colima solver comparison](wiki/Colima-Comparison.md) runs
official Titan2D 4.2.0 in Docker against the earlier titan3d solver, since removed, at 10, 5
and 2.5 m. The 5 m run fails the maximum-footprint screening criterion. The
[subsequent compatibility investigation](wiki/Titan2D-Coulomb-Parity.md)
reproduced that baseline, verified source and flux operators using native
restart data, and passed all four original screening criteria with the
opt-in profile. The actual 5 m CLI run gives these results at 150 s:

| Metric | Original Titan2D AMR | Earlier solver 5 m (removed) | Titan2D method 5 m |
|---|---:|---:|---:|
| Final runout (m) | 2287.24 | 2267.54 | 2312.90 |
| Peak speed in shared states (m/s) | 53.18 | 60.61 | 54.83 |
| Maximum-depth footprint IoU | 100% | 68.09% | 91.33% |
| Final-depth footprint IoU | 100% | 39.01% | 82.05% |
| Maximum-depth RMSE (m) | 0 | 0.768 | 0.228 |
| Final-depth RMSE (m) | 0 | 0.915 | 0.189 |

[View the comparison maps](assets/colima-coulomb-comparison.png) and
[time series](assets/colima-coulomb-time-series.png) from the independent 5 m
quadrature run. These runs preserve the original release geometry and
friction angles. Refinement to 2.5 m increases some spatial errors relative
to native adaptive output. Neither engine reached the resting-state
criterion at 300 s, and the uniform profile retains excessive moving
volume. See the [next verification steps](wiki/Titan2D-Coulomb-Parity.md#next-steps-towards-closer-native-agreement)
for the matched-mesh experiments, adaptive refinement and native execution
option. Field validation requires independent observations.

The [native execution verification](wiki/Titan2D-Native-Engine.md#verification-against-the-frozen-colima-reference)
replays the same case through the application and achieves **100% maximum
and final footprint IoU**, with zero measured native-cell depth, momentum,
geometry and volume differences across all 151 shared states (5,611 steps).
The Python compatibility and native engines remain distinct implementations.

The suite also compares the Python engine with [saved results of the original Titan2D](backend/tests/titan2d_reference/README.md) on Colima and Semeru, without Docker. On 23 December 2026 the suite passed 417 tests with SQLite; 35 were skipped, mostly those that need the MySQL test database. The combined SQLite/MySQL suite last ran on 22 December 2026 (321 passed, 1 skipped). Run `uv run pytest` in `backend/`. Enable the disposable [MySQL test database](deploy/README.md#mysql-integration-tests) for both database backends and set `TITAN3D_REAL_DEM=1` for the real-DEM test. Native HDF5 import uses the installed `h5py` dependency.

| Test | Result |
|---|---|
| Pile on a gentle slope with static friction | does not move |
| Moving slab on a plane | matches the analytic acceleration |
| Ritter dam break | converges with resolution |
| Symmetric releases | stay symmetric |
| Mass balance with outflow | in-domain + outflow = released, 1e-9 |
| Numba vs NumPy | agree, both orders, piles and vents |
| Fully refined adaptive mesh vs uniform grid | same result |
| Curvature on a plane / channel | 0 / 1/R across the axis |
| Two-phase vent volume | exact to 1e-12 |
| DEM stitching, CRS handling, coverage checks | synthetic tiles |
| SQLite/MySQL jobs (lifecycle, concurrency, recovery) and YAML round trip | pass |
| API end to end (upload → run in a worker → downloads) | real worker processes on SQLite and MySQL |
| API v1 serving, readiness, queue, trusted hosts, CORS and authentication | pass |
| Reference Coulomb independent source/flux oracles, channel symmetry, Ritter convergence, native corrector audit and Colima screening | [Compatibility verification](wiki/Titan2D-Coulomb-Parity.md) |

## Troubleshooting

| Symptom | Cause and fix |
|---|---|
| "The titan3d server is not reachable" | Start `uv run titan3d serve` in `backend/`. |
| UI shows "frontend build not found" / API only | Run `npm ci && npm run build` in `frontend/`, then use `titan3d serve` for the combined service. |
| API request returns 404 after upgrading | Update the client base URL to `/api/v1` and rebuild the UI if using a previous build. |
| API returns "Invalid host header" | Use a hostname or IP permitted by `APP_TRUSTED_HOSTS`. |
| Browser reports a CORS error | Check the browser origin (scheme, hostname and port) against `APP_CORS_ORIGIN`. |
| Readiness probe returns 503 | Check database connectivity and dispatcher health, then retry. |
| "No terrain yet" | No DEM has been uploaded. Upload GeoTIFF tiles in Setup → Terrain. |
| "The tiles are probably too far apart" | The upload mixes distant areas. Upload each area as a separate DEM. |
| Upload fails: "CRS missing and bounds are not longitude/latitude" | Add a CRS to the GeoTIFF (for example `gdal_edit.py -a_srs EPSG:32749 tile.tif`). |
| "…% of the domain has no elevation data" | Shrink the domain extents on the named side, or use a DEM that covers the runout path. |
| The first run waits in "Compiling solver kernels" | Numba compiles once (about 10 s) and caches the result. |
| A run shows *interrupted* | The server stopped during the run. Press **Run again**. |
| Very short runout | φ<sub>bed</sub> is too high for the case. Lower it (H/L ≈ tan φ<sub>bed</sub>). |
| System shows "Docker engine: Not ready" | Docker is installed but not running. Start Docker Desktop (or `sudo systemctl start docker`, or `colima start`), then press **Re-measure**. |
| "Docker is in Windows container mode" | Run `docker desktop engine use linux`. |
| "This user may not access Docker" (Linux) | Run `sudo usermod -aG docker $USER`, then log in again. |
| Titan2D toolchain "is incomplete or from another version" | Move the named folder away and run `uv run titan3d titan2d setup` again. |
| "Original Titan2D crashed" | Read `native.log` in the run folder, then try **Run again**. |
| 3D view blank | The browser lacks WebGL 2. Use a current Chrome, Edge or Firefox. |

## Repository layout

```
backend/                FastAPI service and solver (uv project, package titan3d)
  src/titan3d/core/     solver, numerics, rheology, curvature, sources, DEM, scenario, export (no web deps)
  src/titan3d/api/      routes → controllers → core; schemas; background worker and dispatcher
  src/titan3d/db/       SQLAlchemy repositories and Alembic migrations
  tests/                pytest suite
  openapi.json          API schema (checked by tests)
frontend/               Vite + TypeScript + three.js + Tailwind CSS v4 web app
output/                 runtime database, uploaded DEMs, runs, logs and backups (local only, git-ignored)
dem/                    optional DEM tiles for the CLI and tests (local only, git-ignored)
deploy/                 how to run (uv, service, nginx example, optional Docker)
docs/                   handover for the Signals Setup page; PRODUCT.md and DESIGN.md hold product and design context
wiki/                   user guides, references, and design, verification and roadmap pages
```

## Development

```bash
# backend (from backend/)
uv run ruff check --fix src/ && uv run ruff format src/
uvx ty check src/
uv run pytest
uv run titan3d serve --reload

# frontend (from frontend/), with the backend running on :8000
npm run dev          # http://localhost:5173, proxies /api (VITE_API_BASE_URL: another address)
npm run gen:api      # regenerate API types after backend schema changes
npm run build
```

CI (`.github/workflows/ci.yml`) runs backend lint, formatting, type checks and tests on SQLite and a disposable MySQL 8.4 service. The frontend job regenerates API types, checks their committed contents, and builds the UI.

To publish a version on PyPI, see [Releasing](wiki/Releasing.md).

## Roadmap

Planned extensions, to be implemented one by one in the order below. Each
Markdown plan contains a scope, implementation checklist and completion criteria.
The plans track each implementation and its verification status.

| Order | Roadmap item | Plan | Implementation |
|---|---|---|---|
| 1 | Adaptive mesh refinement | [AMR plan](wiki/Roadmap-1-Adaptive-Mesh.md) · [Verification](wiki/AMR-Verification.md) | Complete: experimental one-level implementation |
| 2 | Two-phase (Pitman–Le) flows | [Two-phase plan](wiki/Roadmap-2-Two-Phase.md) · [Numerical design](wiki/Pitman-Le-Design.md) · [Verification](wiki/Pitman-Le-Verification.md) | Complete: experimental implementation; refined 150 s scientific acceptance deferred |
| 3 | Internal-friction shear term | [Internal-friction plan](wiki/Roadmap-3-Internal-Friction-Shear.md) | Verified for opt-in uniform Coulomb |
| 4 | Erosion and entrainment | [Entrainment plan](wiki/Roadmap-4-Erosion-Entrainment.md) | Pending |
| 5 | Probabilistic hazard maps from parameter sweeps | [Parameter-sweep plan](wiki/Roadmap-5-Probabilistic-Maps.md) | Pending |

The first AMR increment is complete. The experimental two-phase solver is available
through the model selector in Setup, with separate solid and fluid densities,
drag parameters, release fractions, phase maps, statistics and GeoTIFFs.
The [Colima example](wiki/Colima-Example.md#two-phase-pitmanle-example) reproduces the
upstream material and release settings using the native 20 m terrain.
The comparison profile reproduces upstream scaling and reports complex
characteristics. The refined uniform 58 s and adaptive 43 s field comparisons
pass the planned tolerances. Full-duration refined runout remains unverified;
consult the verification report before interpreting results.
The Titan2D method has passed the original
Colima screening gates. Further parity work is tracked in the
[comparison verification plan](wiki/Titan2D-Coulomb-Parity.md#next-steps-towards-closer-native-agreement).
Finish and validate each item before starting the next. Track implementation
progress in these checklists and record completed work in the daily changelog.

## References

- Patra, A. K., Bauer, A. C., Nichita, C. C., Pitman, E. B., Sheridan, M. F., Bursik, M., et al. (2005). Parallel adaptive numerical simulation of dry avalanches over natural terrain. *Journal of Volcanology and Geothermal Research*, 139, 1–21.
- Savage, S. B., & Hutter, K. (1989). The motion of a finite mass of granular material down a rough incline. *Journal of Fluid Mechanics*, 199, 177–215.
- Pitman, E. B., & Le, L. (2005). A two-fluid model for avalanche and debris flows. *Philosophical Transactions of the Royal Society A*, 363, 1573–1601. doi:10.1098/rsta.2005.1596.
- Audusse, E., Bouchut, F., Bristeau, M.-O., Klein, R., & Perthame, B. (2004). A fast and stable well-balanced scheme with hydrostatic reconstruction for shallow water flows. *SIAM Journal on Scientific Computing*, 25(6), 2050–2065.
- Delestre, O., Cordier, S., Darboux, F., & James, F. (2012). A limitation of the hydrostatic reconstruction technique for shallow water equations. *Comptes Rendus Mathématique*, 350, 677–681.
- Crameri, F. (2018). Scientific colour maps. Zenodo. doi:10.5281/zenodo.1243862
- Crameri, F., Shephard, G. E., & Heron, P. J. (2020). The misuse of colour in science communication. *Nature Communications*, 11, 5444.
- Titan2D: https://github.com/titan2d/titan2d
- DEMNAS: Badan Informasi Geospasial (BIG), Indonesia. https://tanahair.indonesia.go.id/demnas
