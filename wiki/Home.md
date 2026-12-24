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

```bash
uv tool install --python 3.14 titan3d
titan3d serve                             # http://127.0.0.1:8000
```

See [Installation](Installation.md) for the source code, updates, and the original Titan2D engine, which two-phase flow needs.

### 2. Run a simulation

Open http://127.0.0.1:8000 and upload a GeoTIFF elevation model in Setup → **Terrain**. Then follow [Your first simulation](User-Guide.md#your-first-simulation).

## FAQ

**How long does a run take?** It depends on cells × simulated time. The Semeru default (1,100 × 1,000 cells at 20 m, 300 s) takes about two minutes on a 20-thread CPU. Halving Δx multiplies the cost by about 8. The Setup estimate gives a runtime class before you run.

**Can I close the browser during a run?** Yes. Runs execute in a background process; open **Runs** later. A server restart marks running jobs *interrupted*, and **Run again** restarts them.

**Why does my flow stop so early?** The basal friction angle is too high. A Coulomb flow stops when its mobility H/L reaches about tan φ<sub>bed</sub>. See [Titan2D → Calibration](Titan2D.md#calibration).

**Is the natural-colour terrain a satellite image?** No. It is synthesised from the DEM (elevation, slope, curvature) and labelled as such in every caption. Results default to a greyscale hillshade so colour stays reserved for data.

**Where are my outputs?** In `output/runs/<run id>/`, in the repository root of a git checkout or in the folder where you started an installed copy, and downloadable from the Results panel. Choose another folder with `titan3d --home PATH` or `TITAN3D_OUTPUT_DIR`. See [Output files](User-Guide.md#output-files) and [moving existing data](../deploy/README.md#moving-existing-data).
