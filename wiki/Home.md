# titan3d wiki

titan3d is a Python re-implementation of the [Titan2D](https://github.com/titan2d/titan2d) depth-averaged granular-flow model. It has a versioned FastAPI service, a Numba solver, a headless CLI and a Vite/three.js web app for setting up, running and analysing simulations of volcanic mass flows on real terrain.

| Page | Read it for |
|---|---|
| **Home** (this page) | Getting started: install, prepare a DEM, first simulation |
| [Titan2D](Titan2D.md) | The model: physics, parameters, calibration, comparison with Titan2D, references |
| [Material map guide](Material-Map.md) | How to build a map with one friction angle per surface type, without GIS software |
| [Terminology](Terminology.md) | AMR, grid spacing, numerical order, solver methods, physical parameters and comparison metrics |
| [Architecture](Architecture.md) | How the pieces fit: processes, data flow, storage, conventions |
| [Backend](Backend.md) | Python package: core solver, API layers, database, worker, CLI, configuration, tests |
| [Frontend](Frontend.md) | Web app: views, 3D engine, map furniture, colour maps, styling (Tailwind v4), build |
| [CLI Reference](CLI-Reference.md) | Every command, with its options, defaults and examples |
| [API Reference](API-Reference.md) | Every HTTP endpoint with request and response examples, for programs that use Titan3D |
| [Original Titan2D engine](Titan2D-Native-Engine.md) | How the original program runs in Docker, and how it was checked |
| [Comparison with Titan2D](Titan2D-Sources-Comparison.md) | Results against Titan2D 4.2.0; see also the [Coulomb verification](Titan2D-Coulomb-Parity.md) and [parameter plan](Titan2D-Parameter-Plan.md) |
| [Material map design](Material-Map-Design.md) | How the solver uses a material map |
| [Colima example](Colima-Example.md) | The example case, and the historical [solver comparison](Colima-Comparison.md) |
| [Adaptive mesh design](AMR-Design.md) | The one-level mesh, and its [verification](AMR-Verification.md) |
| [Two-phase design](Pitman-Le-Design.md) | The Pitman–Le solver, and its [verification](Pitman-Le-Verification.md) |
| Roadmap | [Adaptive mesh](Roadmap-1-Adaptive-Mesh.md), [two-phase flow](Roadmap-2-Two-Phase.md), [internal-friction shear](Roadmap-3-Internal-Friction-Shear.md), [erosion](Roadmap-4-Erosion-Entrainment.md), [probabilistic maps](Roadmap-5-Probabilistic-Maps.md) |
| Plans | [README and wiki](PLAN-Readme-Slimming.md) |
| [Releasing](Releasing.md) | How to publish a version on PyPI |

Results are model output, not official hazard maps.

---

## Getting started

### 1. Install

The short way needs only [uv](https://docs.astral.sh/uv/): `uv tool install --python 3.14 titan3d`, then `titan3d serve` in the folder where you want your results. The web UI is included. See [Installation](../README.md#installation).

To work from the source code instead, you need:
- [uv](https://docs.astral.sh/uv/), which installs Python 3.12 and every backend dependency;
- [Node.js](https://nodejs.org/) 22+ to build the UI;
- a browser with WebGL 2.

It runs on Windows, Linux and macOS without GDAL or a compiler.

```bash
git clone https://github.com/martanto/titan3d.git
cd titan3d
cd frontend && npm ci && npm run build      # web UI
cd ../backend && uv sync                    # backend + Python 3.12
uv run pytest -q                           # optional local regression tests
```

For two-phase flow, also install Docker and the Titan2D toolchain with `uv run titan3d titan2d setup`. See [the steps](../README.md#install-the-original-titan2d-engine-optional).

### 2. Prepare a DEM

You need one or more **GeoTIFF** tiles with elevation in metres.
- Tiles without a CRS are accepted when their bounds are longitude/latitude, as with Indonesian DEMNAS tiles.
- Tiles in different CRSs are warped to the first tile's CRS.
- Nodata, NaN and sentinels below −1000 m count as missing.

You can supply them in either way:
- upload them in the app (Setup → **Terrain** → **Upload**). Several adjacent files at once are fine; upload distant areas as separate DEMs; or
- pass a file or folder to the command line with `--dem PATH`.

There is no built-in DEM, so a new installation starts empty.

### 3. Start the server

From the repository root:

```bash
cd backend
uv run titan3d serve            # http://127.0.0.1:8000  (UI + API; API docs at /api/v1/docs)
```

For the API service alone, use `uv run titan3d api serve` from `backend/`. For an API-only installation, a frontend build and Node.js are optional. Copy the project-root [configuration example](../.env.example) to `.env` to configure storage, SQLite/MySQL and API access. For a shared server, see [deployment](../deploy/README.md) and the [nginx example](../deploy/nginx.conf.example).

### 4. Your first simulation (about 1 minute)

1. **Setup:** the map shows your DEM, and a pile sits at the highest point.
   - Press **Place** on *Pile 1* and click the summit or crater on the map.
   - Leave the volume at 8.5 × 10⁶ m³, or type a new one.
   - Under *Resolution and time*, choose **Quick 40 m** and set *Simulated time* to 120 s.
   - Check the **Estimate**: grid size, memory and a runtime class (it should say *seconds*).
   - Press **Run simulation**.
2. **Run:** watch the phases (domain, kernels, solving, outputs), the progress bar and the live runout and speed curves. The first run compiles the Numba kernels, which takes about 10 s.
3. **Results:** the run opens on the maximum-depth envelope in plan view.
   - Press play to watch depth or speed, and switch to **3D**.
   - Read **runout** and **H/L**, and compare H/L with tan φ<sub>bed</sub>.
   - **Export figure** saves a PNG with its caption. The download list has the GeoTIFF, GeoJSON and KML files.

Then refine:
- lower φ<sub>bed</sub> for longer runout;
- use **Standard 20 m** or **Fine 10 m** for detail;
- add vents;
- download the YAML config to rerun or share it.

### 5. Headless runs

From the repository root:

```bash
cd backend
uv run titan3d init-config -o scenario.yaml     # commented template
uv run titan3d run --config scenario.yaml --dem PATH --dx 20 --n-jobs 4
```

See the [CLI Reference](CLI-Reference.md#titan3d-run) for every option.

### 6. Use the API

For an API-only deployment, choose this mode instead of the combined server in step 3. From `backend/`:

```bash
uv run titan3d api serve --host 127.0.0.1 --port 8000
```

Open Swagger at http://127.0.0.1:8000/api/v1/docs. Liveness is at `/api/v1/health`, readiness at `/api/v1/health/ready`, and queue capacity at `/api/v1/queue`. See [API Reference](API-Reference.md#typical-workflow) for uploading DEMs and submitting scenarios programmatically.

## FAQ

**How long does a run take?** It depends on cells × simulated time. The Semeru default (1,100 × 1,000 cells at 20 m, 300 s) takes about two minutes on a 20-thread CPU. Halving Δx multiplies the cost by about 8. The Setup estimate gives a runtime class before you run.

**Can I close the browser during a run?** Yes. Runs execute in a background process; open **Runs** later. A server restart marks running jobs *interrupted*, and **Run again** restarts them.

**Why does my flow stop so early?** The basal friction angle is too high. A Coulomb flow stops when its mobility H/L reaches about tan φ<sub>bed</sub>. See [Titan2D → Calibration](Titan2D.md#calibration).

**Is the natural-colour terrain a satellite image?** No. It is synthesised from the DEM (elevation, slope, curvature) and labelled as such in every caption. Results default to a greyscale hillshade so colour stays reserved for data.

**Where are my outputs?** In `output/runs/<run id>/`, in the repository root of a git checkout or in the folder where you started an installed copy, and downloadable from the Results panel. Choose another folder with `titan3d --home PATH` or `TITAN3D_OUTPUT_DIR`. See [Backend → Run artifacts](Backend.md#run-artifacts) and [moving existing data](../deploy/README.md#moving-existing-data).
