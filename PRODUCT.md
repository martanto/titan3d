# Product

<!-- impeccable:product-schema 1 -->

## Platform

web

## Stack

Vite + TypeScript in `frontend/`, three.js for the map and playback scene, with React Three Fiber for the interactive model guide. The FastAPI backend serves the built frontend with `uv run titan3d serve` and supports a standalone versioned service with `uv run titan3d api serve`. Backend: Python 3.12, FastAPI, pydantic, SQLite or MySQL job tracking, NumPy/Numba solver (`backend/`). The standard application runs without Docker.

## Users

All three groups are primary (confirmed by the owner):

- **Hazard analysts at PVMBG** (Indonesia's Centre for Volcanology and Geological Hazard Mitigation; the owner is a PVMBG volcanologist). They set up block-and-ash-flow and debris-avalanche scenarios on real DEMs (Semeru first), run them at high resolution, and use the results in hazard assessments and briefings.
- **Researchers and modellers.** They compare parameters (friction angles, rheology, grid spacing, sources), check mass balance and convergence, and validate against Titan2D or field observations.
- **Public and outreach audiences.** They watch the 3D playback to understand where and how fast a flow travels. In practice this mostly happens when an analyst presents the playback (inferred).

## Product Purpose

titan3d re-implements the Titan2D depth-averaged granular-flow model in Python, with a browser app around it. A user picks or uploads a DEM, places collapse piles or vent sources, chooses material and grid parameters, and starts a run. They can follow its progress, which may take minutes to hours, then play the flow back in 3D and download GIS products. In the Lahar tab, they map the ground that lahars of given volumes can cover, from a DEM alone or from the deposit of a run. Success means a correct, reproducible simulation whose results an analyst can interpret and hand on.

## Positioning

The same physics as Titan2D: Savage–Hutter depth averaging, Coulomb or Voellmy basal friction, the bed-curvature term, flux sources. It is readable, testable Python that runs on a laptop without an HPC build, and it handles Indonesian DEMNAS tiles natively, including stitching and a missing CRS. Every run records provenance: code version, DEM hash and numerics.

## Operating Context

- Runs are long: 20 m grids over tens of square kilometres take minutes to hours. Users leave and come back, so progress must be visible and runs must survive navigation.
- Outputs move on to QGIS and Google Earth (GeoTIFF maximum depth/speed, GeoJSON/KML inundation outline). Colleagues share scenario YAML files.
- It runs on an analyst's workstation or an internal server, alone, behind a password, or as a service for Signals with an access token.
- No DEM is built in: users upload their own. The owner's reference dataset is Semeru DEMNAS 0.27″ (≈ 8.3 m); the south-east tile of that block is missing.

## Capabilities and Constraints

- DEMs: multi-file GeoTIFF upload with server-side stitching and CRS and size checks; domains reprojected to local UTM.
- Sources: paraboloid piles and Titan2D-style flux (vent) sources with start, duration and initial velocity; cylinders in both Titan2D Coulomb engines.
- Material: Coulomb or Voellmy, Savage–Hutter or hydrostatic earth pressure, curvature on/off.
- Resolution: 10–500 m (presets 40 / 20 / 10 m). A separate viewer-detail setting affects only playback.
- Outputs: 3D playback bundle, per-frame statistics (runout, H/L, area, max depth and speed, mass in domain and outflow), GeoTIFFs, GeoJSON/KML, YAML config, run log.
- Lahar zones after LaharZ 2.1.4 (Blair, after Schilling, 1998): starting points from an energy cone, clicks or a Titan3D deposit; up to 6 volumes or shares; any overlapping Titan3D run on the same map; the chance that a lahar covers a place, from the published scatter; cross-sections of the valley; GeoTIFF, GeoJSON and KML. They are areas only, without depth, speed or arrival time, and have not been compared with an observed lahar; see `wiki/Laharz.md`.
- Run control: queue, cancel, duplicate, delete; one run at a time by default. External clients can submit through the versioned API, check job status and query dispatcher readiness and worker capacity.
- Titan2D's multilevel adaptive mesh is available as an option; see `wiki/Titan2D-Sources-Comparison.md` for its accuracy.
- Experimental Pitman–Le two-phase flow includes solid/fluid material inputs, per-source volume fractions, phase-specific playback and GIS exports. Software, short Colima and mesh checks pass; refined 150 s scientific acceptance remains deferred.
- The default engine, shown as "Titan3D (Titan2D method)", runs Titan2D 4.2.0's first-order calculation in Python, with Coulomb or Voellmy friction, piles and vents, on a uniform 2.5–500 m float64 grid; see `wiki/Titan2D-Coulomb-Parity.md` for scientific verification.
- Optional Original Titan2D 4.2.0 engine executes the official adaptive binary in Docker, including two-phase flow and Pouliquen–Forterre friction. The Colima native replay matches every shared native cell state; see `wiki/Titan2D-Native-Engine.md` for setup, export semantics and scope.
- Open extensions include Python multilevel mesh refinement, probabilistic hazard maps and reference Coulomb shear on the Python adaptive mesh.
- Results are model outputs, not official hazard maps (inferred; wording to confirm).

## Brand Commitments

- Name: **titan3d**. It credits Titan2D (Patra et al., 2005) as the model it follows, and LaharZ (Schilling, 1998; Blair, 2024) for its lahar zones.
- The Vite application supersedes the original single-file viewer. The visual identity is defined in `DESIGN.md`.

## Evidence on Hand

- Semeru DEMNAS tiles (`dem/`).
- Verification test suite (lake at rest, slope at rest, symmetry, mass balance, Numba parity) and benchmark figures in the changelog.
- Saved results of LaharZ 2.1.4 on Colima and Semeru, which titan3d reproduces cell by cell.
- No field-validation data, case studies, testimonials or institutional endorsements are on hand. Do not fabricate them.

## Product Principles

1. **Numbers you can trust.** Units on everything, visible mass balance, provenance on every run.
2. **Long runs are first-class.** Progress is honest and specific, and leaving and returning is normal.
3. **Interpretation over spectacle.** The 3D view serves reading the flow (depth, speed, reach), not decoration.
4. **GIS-native hand-off.** Every result leaves the app in formats analysts already use.
5. **Say what the model does not do.** State its limits plainly.

## Accessibility & Inclusion

WCAG 2.2 AA (inferred default). Respect reduced motion during playback and loading. English UI first; Indonesian localisation is undecided.
