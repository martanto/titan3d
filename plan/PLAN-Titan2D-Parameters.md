# Plan: Titan2D parameters in Titan3D

> Commit hashes, branches and pull requests named here belong to the history before 24 December 2026, which is not in
> this repository.

Approved by Anto on 23 December 2026. Status: **done**, except two items that were dropped or put on hold; see the
[tracker](#progress-tracker). Later sections keep the wording of the time they were written.

## Overview

Titan3D reworks Titan2D so that it runs on any platform. **Titan3D's own Python solver should therefore offer
every Titan2D modelling parameter**, without Docker, WSL or a Linux binary.

**Direction (Anto, 23 December 2026): one Python engine.** The Titan2D method is now the default and the earlier
standard solver is gone. The original engine was to go too. It stays, because two-phase flow needs it (Anto,
24 December 2026).

When the plan started, some options worked only in the original engine, some only in Titan3D and some in neither,
and the original engine was hard to install.

Decisions made: Docker for the original engine on every platform; a smaller repackaged toolchain that Anto
uploads to GitHub; cylinder piles, vents and Voellmy first; two-phase, elliptical piles, pile velocity and
the rest as follow-ups; the Pitman–Le version on `main` is the two-phase line to continue; vents use Titan2D's
profile by default, with constant rate as an option. **Breaking changes are allowed**: no backward
compatibility for old YAML files or saved scenarios, but each break is listed in the changelog and docs.

**Results so far:** see the [progress table](../wiki/Titan2D-Sources-Comparison.md#progress-at-a-glance), which compares each
step with the original Titan2D, and the [second-order findings](../wiki/Titan2D-Sources-Comparison.md#second-order-findings-in-the-original).

## Goals

Each Titan2D parameter and where it works now. "The Titan2D engines" are the Titan2D method and the original.

| Titan2D parameter | Titan3D now | Target |
|---|---|---|
| DEM, region, paraboloid pile, φ_bed, φ_int, time, output interval | yes | done |
| Voellmy μ, ξ | yes, also in the original engine | done |
| Cylinder pile | yes | done |
| Vent with rate falling linearly to zero | yes, default | done |
| Two-phase Pitman–Le, solid fraction | yes, in the original engine; our own solver is experimental | done; F1 for our solver |
| Elliptical pile and vent (two radii, orientation) | yes | done |
| Initial pile speed and direction | yes | done |
| Drag-based stopping criterion | yes, in the Titan2D engines | done |
| Static friction (not in Titan2D) | yes, option of the Titan2D method | done |
| First order | yes, in the Titan2D method | done |
| Second order | yes; as in Titan2D for Coulomb, and extended to the other friction laws in Python | done |
| Internal friction force | yes, in the Titan2D engines | done |
| Multilevel adaptive mesh | yes, in the Titan2D method (opt-in) | done |
| Material map (φ_bed per surface class) | yes, in the Titan2D engines (Coulomb only) | done |
| Pouliquen–Forterre | yes, in both Titan2D engines | done |
| Discharge planes, local quantities (outputs) | yes, calculated by Titan3D for every single-phase engine | done; no forces at points |
| Length/height scales, cells across pile, `geoflow_tiny` | method-specific | stay engine settings |

## Progress tracker

**Part 0: Plan**
- [x] Worktree and branch from updated `main`
- [x] This plan, links and changelog
- [x] Carry over `--engine` and `titan2d setup`; tests pass

**Part 1: Original engine setup (PR 1)**
- [x] Build script and repackaged toolchain (51 MB); Colima 150 s matches the frozen reference exactly
- [x] Package uploaded to release `titan2d-runtime-4.2.0-r1`; URL and SHA-256 pinned
- [x] Pinned base image instead of a local image build
- [x] Setup checklist, `--check`, `--yes`, install help for Windows, macOS and Linux
- [x] Tests, real Windows setup, docs
- [x] Setup downloads the uploaded package from GitHub
- [x] PR 1 opened and merged (#23)

**Part 2: Main parameter gaps (PR 2)**
- [x] Cylinder pile in Titan3D
- [x] Titan2D vent profile as default in Titan3D, constant rate as option
- [x] Vents and Voellmy in the original engine
- [x] Setup form: same shared sections for every engine
- [x] [Comparison report](../wiki/Titan2D-Sources-Comparison.md); API types, README and wiki
- [x] PR 2 merged (#24)

**Stage A: adopt Titan2D's calculation (one PR each, in this order)**
- [x] A1 Titan2D method: add vents and Voellmy (first order, uniform grid)
- [x] F2 Elliptical sources and initial pile velocity
- [x] F3 Drag-based stopping criterion
- [x] A2 Titan2D method: second order, as in Titan2D (Coulomb only)
- [x] A3 Titan2D method: multilevel adaptive mesh
- [x] F4 Material map, with a Colima example to download
- [x] F4a Guide: how to build a material map
- [ ] F1 Two-phase in Python: dropped on 24 December 2026, see F1; two-phase uses the original engine
- [x] F5 Two-phase and Pouliquen–Forterre in the original engine; discharge lines and measuring points
- [x] F6 Pouliquen–Forterre in Python

**Stage B: one engine**
- [x] B1 Titan2D method becomes the default (after A1)
- [x] H1 Titan2D method: option that holds material at rest, as the standard solver does (before B2)
- [x] B2 Remove the standard solver (after A2 and H1)
- [x] B3 Save Titan2D reference results as test data: 13 short cases on Colima and Semeru, `backend/tests/titan2d_reference/`
- [ ] B4 Remove the original engine, Docker runtime and toolchain (not planned: two-phase needs them)

**Stage C: extend the single engine**
- C1 New approaches beyond Titan2D, as options; Titan2D's calculation stays the default
  - [x] C1a Pouliquen–Forterre with the depth gradient counted once
  - [x] C1b Second order for Voellmy and Pouliquen–Forterre

## Part 1: Original engine setup

The Docker CLI alone is not enough; it needs an engine. The minimum is a Docker engine plus one download.

**Package.** Add `backend/scripts/build_titan2d_runtime.py`: official archive in,
`titan2d-runtime-4.2.0-r1.tar.gz` and SHA-256 out. Keep `bin/titan` byte-identical. Drop Java (155 MB
unpacked), the GUI, examples and headers. Add `libgomp.so.1`, licences and a `SOURCE.txt`. Replace symlinks with
real files so Python can extract it on any OS. Upload to release tag `titan2d-runtime-4.2.0-r1`, not marked
"latest". PR 1 cannot merge before the upload.

**Image.** Pull `ubuntu:18.04` at the digest pinned in the current Dockerfile, with `--platform linux/amd64`.
No local build. The Dockerfile returns to `backend/tests/` for the historical comparison docs.

**`titan3d titan2d setup`** prints a checklist and acts only on what is missing:

| Check | If missing |
|---|---|
| Docker installed | Show the command, ask, run it. Windows: winget Docker Desktop. macOS: brew `colima` and `docker`. Linux: Docker's official script. Otherwise show the official link |
| Engine running | Ask, start it, wait with a timeout |
| Linux container mode | Explain how to switch |
| Runtime image | Pull by digest |
| Toolchain | Download, verify, extract to a temporary folder, move into place |

Nothing is installed or started without confirmation; `--yes` is for scripts. `--check` changes nothing.
`--archive FILE` works offline. A damaged install is reported, not deleted. Check the winget, brew and Docker
commands against current docs before writing them. macOS cannot be tested here, and the docs will say so.

Files: `api/workers/titan2d_setup.py`, `native_titan2d.py`, `cli.py`, `config.py`.

## Part 2: Main parameter gaps

- **Cylinder (Titan3D):** extend `pile_depth` in `core/sources.py` with partial-cell coverage, so volume stays
  close to πR²H on coarse grids. Piles still sum. Remove the guards in `core/scenario.py` and
  `schemas/scenario.py`, and the forced conversion dialog in `setup.ts`.
- **Vent profile (Titan3D):** Titan2D's rate falls linearly from its peak to zero (`flux_srcs.C`); ours is
  constant. Add `profile: linear-decay | constant`, **default `linear-decay`**, for every Titan3D model that
  has vents, integrated exactly per step in `FluxSources`. Released volume is ¼·πR²·peak·duration for
  `linear-decay` and ½·πR²·peak·duration for `constant`. Update volumes, estimates, the form readout and
  captions.
  - **Breaking:** scenarios without `profile` now release half the previous volume. No `schema_version` bump
    or migration.
  - Remaining differences, to document: Titan2D samples the rate once per time step, while we integrate it
    exactly; where vents overlap Titan2D appears to use only the strongest, while we add them.
- **Vents (original engine):** accept `linear-decay` only, which is now the default. If a vent uses `constant`,
  the form asks before switching and offers to double the peak to keep the volume. Convert direction to Titan2D's convention (its automatic
  height scale already includes vents), and report volume as a fraction of material released so far. Vent-only runs work
  (checked) and are allowed.
- **Voellmy (original engine):** `model="Voellmy-Salm"`, first order. The friction law matches ours. Titan2D
  uses hydrostatic earth pressure with it, so the app requires that.
- **Form:** same shared sections and order for every engine, then one "Engine settings" group. Unavailable
  options stay visible, disabled, with a short reason. Use the impeccable and playwright-cli skills.

## One engine: adopt first, then extend

Direction from Anto, 23 December 2026: Titan3D first reproduces Titan2D's calculation, then extends it. The
Titan2D method is the engine that stays; the Titan3D method was removed in B2.

| | Titan2D method | Titan3D method |
|---|---|---|
| Today | `--engine titan2d-method` (default) | "Standard" solver |
| Order | first (default) or second | second |
| Mesh | uniform 10 m, then adaptive (A3) | uniform 10 m, own one-level adaptive mesh |
| Internal friction | yes | no |
| Status | the only Python engine for single-phase flow | removed (B2) |

They cannot simply be merged: order alone does not make the standard solver behave like Titan2D: fluxes, bed
slope, friction and time step also differ.

**Evidence** (Colima cylinder, Coulomb, 60 s; overlap is of maximum depth > 0.1 m, on the 10 m raster):

| Run | Runout [m] | Peak speed [m/s] | Overlap with Titan2D |
|---|---|---|---|
| Original Titan2D, adaptive | 2,094 | 53.2 | |
| Titan2D method, 10 m | 2,048 (−2 %) | 50.2 | 0.88 |
| Titan2D method, 5 m | 2,132 (+2 %) | 54.8 | 0.92 |
| Titan3D method, 10 m | 2,508 (+20 %) | 76.1 | 0.58 |
| Titan3D method, 5 m | 2,113 (+1 %) | 60.6 | 0.70 |

- The Titan2D method already matches Titan2D closely on a uniform 10 m grid, without the adaptive mesh.
- The Titan3D method's longer runout comes mostly from its 10 m grid. Its different footprint does not.
- Internal friction has a small effect here: removing it from the Titan2D method lowers the overlap from 0.96
  to 0.93 over the first 20 s ([ablation](../wiki/Titan2D-Coulomb-Parity.md#factor-isolation-first-20-s-on-5-m-grid)).

### A1. Vents and Voellmy in the Titan2D method
- Rename the engine to "Titan2D method" (breaking: `coulomb_reference`, `--engine titan2d-reference`).
- Vents: Titan2D's rate, sampled once per step, and the strongest vent where they overlap. Voellmy: its
  hydrostatic pressure coefficient and friction law from `integrators.C`, without internal friction.
- Accept each against the original engine with the four cases in the comparison report.
- Keep constant-rate vents as an option. When all of this passes, make it the default (B1).
- **Result:** in all four cases the footprint overlap is 0.88–0.93 at 10 m and 0.91–0.95 at 5 m, runout is
  within 3 %, and volumes agree within 0.5 % ([report](../wiki/Titan2D-Sources-Comparison.md)).
- Two small additions to Titan2D's vents: a vent that opens during a time step counts only for the time it is
  open, and a very slow vent may take longer first steps. Without the first, an idle step on a dry grid
  released material early.
- Found on the way: near rest, the Coulomb method amplifies round-off, because it has no stopping rule. F3 adds
  Titan2D's.

### A2. Second order in the Titan2D method
- `numerics.order: first | second`, default `first` as in Titan2D. Second order adds a half-step predictor, then
  takes forces, pressure coefficient and limited face slopes from that half step. In Titan2D only Coulomb has
  it. Our Python engine extends it to Voellmy and Pouliquen–Forterre (C1b); two-phase requires first order.
- **Difference from Titan2D:** its predictor subtracts the vents' supply, while its corrector adds it. This looks
  like a sign error in `integrators.C`. Our engine adds it in both.
- Titan2D sets negative depths to zero, which adds volume. Ours does the same and reports it as
  `clipped_volume_m3`; it was zero in every Colima run.
- Without internal friction the error falls at second order. With it, Titan2D's jumps between active and passive
  pressure and in the shear direction reduce both orders, and amplify round-off.
- Results: [comparison report](../wiki/Titan2D-Sources-Comparison.md#second-order). An earlier study on the unmerged
  `origin/dev/titan2d-colima-comparison` compared both orders of the original engine over 150 s.

### H1. Holding material at rest: done
- Titan2D's friction is zero in a stopped cell, so deposits creep, and its drag-based rule only slows this.
  `material.stopping: static-friction` holds them. It is an addition to Titan2D, off by default, for Coulomb and
  Voellmy, both orders and both meshes of the Titan2D method. The original engine rejects it.
- **The rule:** a cell stops when bed friction can absorb all its momentum within the step. A resting cell moves only when the
  push exceeds friction, and friction then opposes that push.
- **Three more changes were needed, only with this option:**
  - Between two resting cells no volume passes. Titan2D's HLL flux levels their depths even without velocity.
  - Between two resting cells the pressure is `g h_a h_b / 2`, so thin edge cells are not pushed away by thicker neighbours.
  - Cells that friction can stop within one step use the pressure coefficient of rest, 1. Otherwise it jumps between
    active and passive in neighbouring slow cells and keeps a deposit moving.
- **Result:** a pile on a slope flatter than φ_bed does not move at all; a steep pile slumps, then stops completely. See
  [the Colima results](../wiki/Titan2D-Sources-Comparison.md#static-friction). Without the option, results are bit-identical to before.
- Limits: a step in the deposit of up to about 2 Δx tan φ_bed can stand between two cells, so steep fronts depend on the
  grid. The first merge of the adaptive mesh still averages depths.

### A3. Multilevel adaptive mesh in the Titan2D method
- **Done:** `numerics.amr: true` with engine `titan2d-method`; `dx` is the finest cell. It follows Titan2D's rules
  (`hadpt.C`, `unrefine.C`): every fifth step it refines where flux changes are large, at the flow edge and around
  vents, adds five buffer layers, and merges cells elsewhere. There is nothing to tune. Numba only.
- **It reproduces the original.** On the original's own mesh, first order overlaps it by 0.99 (Coulomb) and 1.00
  (Voellmy) after 60 s. See [the results](../wiki/Titan2D-Sources-Comparison.md#adaptive-mesh).
- **The mesh explained most of the remaining difference** in first order. At 5 m the adaptive mesh is closer to the
  original than the uniform grid in all five cases, and 1.3–2.0 times faster (three cases timed). At 10 m it is less close.
- The uniform 10 m grid stays the default.
- **Differences from Titan2D:** in second order Titan2D takes one face of each pair beside a larger cell from the
  wrong side of that cell. This is an error in `Element::calc_edge_states`; ours does not copy it. Titan2D also
  moves material between the children of partly wet cells when it splits them; ours copies the parent's depth.

### B1–B4. Moving to one engine
- **B1 Default (done):** one setting, `numerics.engine`, replaces the two nullable blocks. Two-phase defaults to
  `titan3d`. Breaking: old engine blocks are rejected, and scenarios without an engine choice give different
  results. Default Semeru scenario, 300 s at 20 m: runout 4,670 m, against 4,465 m with the Titan3D solver.
- **B2 Standard solver (done):** `solver.py`, `amr.py`, `kernels_numba.py`, the parts of other modules only they
  used, and the `titan3d` engine choice are gone. `b6f90bc` is the last commit that has them.
  - Two-phase flow keeps its own solver. `model: pitman-le` selects it, with engine `titan2d-method`. Only
    two-phase flow uses `cfl`, `h_dry`, `precision` and the `amr_*` controls; single-phase scenarios that change
    them are rejected.
  - Lost: exact lake at rest over uneven ground, hydrostatic pressure with Coulomb, `float32` for single-phase
    flow, and that solver's second order (hydrostatic reconstruction, SSP-RK2) and one-level mesh.
  - Finished runs still open. A single-phase run of the old solver cannot be repeated; *Edit as new* opens it in
    Setup with the Titan2D method.
  - Results of the remaining solvers are bit-identical to those before the removal.
- **B3 Reference data:** without the original engine nothing new can be checked against Titan2D. Before removing
  it, save its results for every supported option (piles, vents, Voellmy, ellipses, stopping, second order,
  two-phase) as small test files, with inputs and hashes, and test the Python engine against them.
  Add a second terrain, such as Semeru: every comparison so far uses Colima.
- **B4 Original engine:** on hold. Two-phase flow runs in it (F5) and will not be rebuilt in Python for now (F1),
  so it stays (Anto, 24 December 2026). If that changes, remove `native_titan2d.py`, `titan2d_setup.py`, `native_output.py`, the `titan2d setup`
  command and their settings, form options and docs. Keep the GitHub release and the build script's Git
  history, so a check can be repeated.

### C1. Extensions
- **C1a, done:** `material.pouliquen_forterre.depth_gradient: corrected` leaves out Titan2D's second push of the depth
  gradient (F6). Titan2D has no such option, so it is checked against exact cases: with equal angles it equals Voellmy
  without turbulence, and without friction it gives the exact dam break. Results are in
  [the comparison](../wiki/Titan2D-Sources-Comparison.md#pouliquenforterre-with-the-depth-gradient-counted-once).
- **C1b, done:** `numerics.order: second` also works with Voellmy and Pouliquen–Forterre in `titan2d-method`. The half-step
  predictor uses each law's own friction, and friction at least as large as the inertia stops a momentum component, as in
  their corrector. The original engine still rejects it. Results are in
  [the comparison](../wiki/Titan2D-Sources-Comparison.md#second-order-for-voellmy-and-pouliquenforterre).
- Not planned: comparison with a real event (Anto, 24 December 2026).
- Other candidates: the removed solver's second order (in `b6f90bc`) as an option, and other friction or mesh approaches. Each one
  is an option on the single engine, off by default.

## Follow-ups

Checked on 23 December 2026: `main`, every local and remote branch, `docs/`, `docs/roadmap/` and the wiki.

### F1. Two-phase: two separate implementations exist

| | `main` (`core/pitman_le.py`) | `dev/two-phase-spec` (worktree, 39 commits, last 17 Dec) |
|---|---|---|
| Equations | Titan2D's Pitman–Le operators, with optional Titan2D scaling | Different: Pelanti et al. 2008 variant, K = 1, no curvature. Its design says it is not a Titan2D clone |
| Inputs | densities, viscosity, grain diameter, solid fraction | densities, drag relaxation time, solid fraction, separate solid and fluid velocities |
| State | Experimental, merged. 10 m, 150 s: 5 of 6 criteria pass, runout error 27% against a 10% limit. 5 m passes all six up to 58 s, then paused | Release blocked: stiff drag (V8) fails its error budget; the improved limiter is not in production |
| Next step | Dropped, see below. Checkpoints are kept: uniform 5 m at 49 s, adaptive at 30 s | Fix V8, finish the test matrix, integrate |

- **Decided (Anto, 23 December 2026):** continue the `main` version. The other branch stays separate
  research: merging it now conflicts in 20 files, and its `model` names and inputs differ.
- Reusable from that branch: per-phase initial velocity inputs and its verification cases.
- Titan2D itself does not support vents with two-phase flow. Ours does, so that has no Titan2D reference.
- **Stopped (Anto, 23 December 2026):** two-phase now runs in the original engine, so the 5 m comparison was ended
  at 49 of 150 s. At 47 s all six checks passed: runout error 2.1%, peak solid and fluid speed 4.6% and 1.9%,
  footprint overlap 78.6% (limit 70%, falling slowly), depth error 6.7%, solid fraction 0.2 points. **This does not
  show that it passes at 150 s.**
- Titan2D's final runout, 9,966 m, rests on three cells (40 m², at most 0.12 m deep), so that check is fragile.
- **Dropped (Anto, 24 December 2026):** no further work, because each test takes too long. Two-phase flow uses the
  original engine, so Docker and the toolchain stay. The experimental solver stays available as it is.
- **Untested idea, if it is taken up again:** run Titan2D's two-phase equations on the multilevel mesh of the
  single-phase method (`titan2d_method_adaptive`). That mesh skips most dry ground and matches the original's cells.
- Speed: Titan2D took 65 min for 150 s; ours needs about a day at 5 m. It takes 2.6 times smaller steps and
  calculates 2.2 times more cells; the adaptive mesh does not skip dry cells.

### F2. Elliptical sources and initial pile velocity: done
- Piles and vents have `radius`, `radius_minor` (null: circular) and `orientation_deg`; piles also have `speed` and
  `direction_deg`. Every engine and two-phase support them. Angles are azimuths, clockwise from north; Titan2D's
  run counter-clockwise from east and are converted.
- **Difference from Titan2D:** with several piles, Titan2D scales the starting momentum by the last pile's depth, so
  all momentum outside that pile is lost. This looks like a bug in `properties.C`. Our engines keep each pile's
  velocity, and average it by depth where piles overlap. The original engine rejects several piles with speed.
- **Vent with speed on dry ground:** Titan2D's first time step can be several cells long, which shortens the runout by
  about 10 m. Ours is limited to half a cell. The shape of the vent does not matter. Evidence is in
  [the comparison](../wiki/Titan2D-Sources-Comparison.md#first-step-of-a-moving-vent).
- Both phases of a two-phase pile start with the same velocity. This was not compared with Titan2D's two-phase.

### F3. Stopping criterion: done
- `material.stopping: drag-based` is Titan2D's `DragBased` option for Coulomb: a momentum component becomes zero
  when friction is at least as large as its inertia. The default is `none`, as in Titan2D. Voellmy always uses it.
- **It does not hold a flow at rest.** Friction acts against the velocity, so it is zero in a stopped cell, which
  moves again in the next step. On a slope of 0.1 with φ_bed 25°, it reduced the drift of a pile over 40 s from
  2.9 m to 2.2 m. `static-friction` (H1) holds such a pile.
- Related open items: five unticked tasks in `wiki/Titan2D-Coulomb-Parity.md` (matched mesh, coarse/fine audit,
  native-compatible AMR, late-time motion, independent validation).

### F4. Material map: done
- Description: [`Material-Map-Design.md`](../wiki/Material-Map-Design.md). It replaces the older one on `origin/dev/gis-material-map-doc-v2`.
- The original engine runs a material map on Colima with GeoTIFF terrain, so there is a direct reference. On the
  original's own mesh our overlap is 0.994.
- Titan2D offers it for Coulomb only, not for two-phase or Voellmy.

### F4a. Guide: how to build a material map
- **Done:** [the guide](../wiki/Material-Map.md), linked from Setup → Material. Tested on Semeru: ESA WorldCover uploaded
  uncropped, and polygons converted with `rio rasterize`. Not tested: exports from QGIS or ArcGIS.
- Contents: choosing three to five classes by roughness; where to get data (geological and hazard maps, outlines of
  recent deposits, land cover such as ESA WorldCover); drawing the map with and without GIS software; codes, CRS
  and pixel size; checking it in the Classes view; choosing and calibrating φ_bed against past flows.

### F5. Two-phase, Pouliquen–Forterre and measurements: done
- **Decision (Anto, 23 December 2026):** these four use the original engine with Docker and the toolchain. Single-phase
  Coulomb and Voellmy stay in Python.
- **Two-phase** (`model: pitman-le`, `engine: titan2d`): solid and fluid states come from Titan2D's restart files, which are
  deleted after import. Titan2D fixes the densities, viscosity and grain size. Rejected, because Titan2D gets them wrong
  or lacks them: vents, piles with different solid fractions (all get the highest) and an initial speed.
- **Pouliquen–Forterre** (`material.rheology: pouliquen-forterre`): first order, hydrostatic pressure, vents allowed.
- **Measurements differ from the decision:** Titan3D calculates them from the saved states, so they also work in the Python
  engine, without Docker. Titan2D's own outputs are unusable:
  - Discharge planes: `stats.C` looks up cell corners in the element table with node numbers. A pile of 285,000 m³ gave a
    discharge of 877 million m³.
  - Local quantities: "Flow Velocity" is depth times speed in scaled units. The depth is right and equals ours.
- **Accuracy of discharge:** 1 to 5% too low on Colima (10 m). On a synthetic slope 10% at 10 m, 5% at 5 m and 2.6% at
  2.5 m. Output every 2 to 3 s in fast flow can add an error of 5 to 10%.
- **Restart files:** Titan2D writes the first one after its XDMF entry. Reading it too early made Titan2D crash, so a file is
  read only when a later one exists.
- **150 s two-phase run through the app:** matches the direct Titan2D run; see [the replay](../wiki/Titan2D-Native-Engine.md#two-phase-replay).
- Not done: forces at points, and measurements in two-phase flow.

**Order:** as in the tracker. F1 can run in parallel, because its next step is mostly long computation.

## Verification

- **Part 1:** mocked tests for each OS and failure; real setup on this PC; the 150 s Colima acceptance check
  (5,611 steps, states within 1e-8).
- **Part 2 and follow-ups:** unrelated results unchanged, and `constant` vents reproduce today's vent
  results; Numba ≡ NumPy; volume checks at several
  `dx`. App runs of the original engine match direct Titan2D runs based on the upstream
  `Coulomb_FluxSrc_DischPlane` and `Voellmy_Salm` inputs. Titan3D vs Titan2D differences are reported, not
  expected to be zero, since the schemes differ.
- **Every PR:** full tests in parallel parts, circular imports, ruff, ty, regenerated API types, frontend build
  and captures, changelog, and this tracker updated.

### F6. Pouliquen–Forterre in Python: done
- `material.rheology: pouliquen-forterre` runs in both Titan2D engines, on the uniform grid and the adaptive mesh. As in
  Titan2D: first order, hydrostatic pressure, and its own stopping rule per momentum component.
- **Titan2D counts the depth gradient twice:** its fluxes contain the pressure, and `integrators.C` adds
  `g h dh/dx` as another force. Voellmy has no such force. Ours repeats this, to give Titan2D's results. A version
  without it is an option (C1a).
- `static-friction` is not available with this law.
- Checked against two saved runs of the original (`wiki/Titan2D-Sources-Comparison.md`): the same number of steps
  and a footprint overlap of at least 0.999 after 20 s.
