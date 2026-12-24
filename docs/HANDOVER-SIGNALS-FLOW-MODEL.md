# Handover: Titan3D flow models in the Signals Setup page

Written 23 December 2026 for whoever builds `/dashboard/titan3d/setup` in Signals
(worktree `D:/Projects/signals/.worktrees/design-mockups`, branch `ft/titan3d-redesign`). No Signals file was changed.
Updated 24 December 2026: **everything below is in Titan3D `main`**, and the API and YAML accept it, including the
CPU number (`numerics.n_jobs`) and `GET /api/v1/capabilities`. Checked against the
prototype at `a201400b` and the Titan2D 4.2.0 source.

This document covers the Setup page. For the requests the Signals backend sends, with every field, default and
response, use the **[API Reference](../wiki/API-Reference.md)**.

## 1. The decision

Two programs run the calculations:

| Engine | API value | Used for | Needs |
|---|---|---|---|
| **Titan3D** | `titan2d-method` | Single-phase flow, by default | Nothing extra; runs on any platform |
| **Original Titan2D 4.2.0** | `titan2d` | Two-phase flow. Optional for other single-phase runs, to compare | Docker and the Titan2D runtime on the server |

The prototype mirrors Titan3D 0.2.1. Two of its four choices are out of date:

- **Titan2D-compatible is gone.** Its calculation is now the default single-phase engine, with vents, Voellmy, second order and
  an adaptive mesh. The solver that "Single-phase" used to mean was removed.
- **Original Titan2D is an engine, not a flow model.** It runs several flow models.

## 2. Proposed interface

Keep the current radio cards. Split the one list into two questions: what flows, and what calculates it.

```
Flow model
  (•) Single-phase
      Dry granular flow with Coulomb, Voellmy or Pouliquen–Forterre friction.
  ( ) Two-phase
      Solid grains and fluid moving together (Pitman–Le). Runs in the original Titan2D.

Calculated by
  (•) Titan3D
      Titan2D's method, rebuilt. No extra software.
  ( ) Original Titan2D 4.2.0
      Runs the original program.
```

Show the second engine card only when the server can run it; see [Runtime status](#5-runtime-status).

Friction law stays in **Material**, as a third option next to Coulomb and Voellmy. Discharge lines and points go in a
new optional section, **Measurements**, after Time.

### One rule for the engine

The original engine is **required** when the flow model is two-phase. Every friction law runs in both engines
(changed on 24 December 2026: Titan3D now has Pouliquen–Forterre too).

Discharge lines and measuring points do **not** need it. Titan3D calculates them itself, because Titan2D's own discharge
output is wrong. (This changes the first version of this document.)

While it is required, disable the Titan3D card and say why, for example "Two-phase flow runs only in the original Titan2D."
When the reason goes, enable the card but keep the engine the user has.

Selecting something that forces a change must ask first, with the existing pattern: list the changes, then
**Use compatible settings** or **Keep …**. Do not switch engines silently.

### What each combination allows

| Setting | Titan3D, single-phase | Original, Coulomb | Original, Voellmy | Original, Pouliquen–Forterre | Original, two-phase |
|---|---|---|---|---|---|
| Piles: paraboloid, cylinder, elliptical | yes | yes | yes | yes | yes |
| Vents | yes | falling rate only | falling rate only | falling rate only | **no** |
| Vents only, none starting at 0 s | yes | **no** | **no** | **no** | |
| Initial speed with several piles | yes | **no** | **no** | **no** | **no**, not even with one pile |
| Different solid fraction per pile | | | | | **no** |
| Second order | yes | yes | no | no | no |
| Adaptive mesh | optional | always on | always on | always on | always on |
| Material map | Coulomb only | yes | no | no | no |
| Stopping rule | none, drag-based, static friction | none, drag-based | always drag-based | not offered | not offered |
| Pouliquen–Forterre, corrected depth gradient | yes | | | **no** | |
| Curvature | on or off | always on | always on | always on | always on |
| Discharge lines, points | yes | yes | yes | yes | **no** |

Two-phase together with lines or points is refused, so it needs its own conflict message; changing engine does not solve it.

## 3. Changes to the prototype

### `scenario.ts`

Replace `Solver` with two fields:

```ts
export type FlowModel = 'single-phase' | 'two-phase';
export type Engine = 'titan3d' | 'titan2d';
```

| Now | Change |
|---|---|
| `SOLVERS`, `isTitan2D`, `CONFLICTS` by solver | Rules by flow model, friction law and engine, following the table above |
| `rheology: 'coulomb' \| 'voellmy'` | Add `'pouliquen-forterre'` |
| `earthPressure` | Remove the control. Derive it on export: Coulomb and two-phase `savage-hutter`, Voellmy and Pouliquen–Forterre `hydrostatic`. **The current initial draft, Voellmy with Savage–Hutter, is rejected by the API** |
| `numerics.cfl`, `h_dry`, `precision`, `amr_gradient`, `amr_buffer`, `amr_regrid_every`, `amr_coarsen_delay` | Remove. They belong only to Titan3D's own two-phase solver, which this page does not offer. Single-phase runs are rejected when they differ from the defaults |
| — | Add `n_jobs: number \| null`, for both engines; see [CPUs](#cpus) |
| `numerics.backend` | Titan3D engine only. The adaptive mesh needs `numba` |
| `reference.length`, `height`, `cellsAcross` | Keep. The scales apply to both engines, cells across only to the original |
| — | Add `order: 'first' \| 'second'` and `stopping: 'none' \| 'drag-based' \| 'static-friction'` |
| `twoPhase.*` fields | Show as fixed values, not inputs; see below |
| `LIMITS.dx` from 10 m | From 2.5 m to 500 m for every choice |
| Vents hold half of the enclosing cylinder | Vents now fall linearly to zero by default, so the volume is **¼ · π R² · influx · duration**; ½ only with `profile: constant` |
| Vents removed for the Titan2D engines (`vents` conflict) | Remove the conflict for single-phase; keep it for two-phase |
| Cylinder only for the Titan2D engines (`paraboloid` conflict) | Remove; every choice has cylinders |

New source fields:

| Field | On | Range | Meaning |
|---|---|---|---|
| `radius_minor` | piles, vents | above 0, up to 10,000 m (vents 5,000 m), or null | Second radius of an ellipse; null means circular |
| `orientation_deg` | piles, vents | 0 to below 360° | Direction of the first radius, clockwise from north |
| `speed`, `direction_deg` | piles, as on vents | 0 to 200 m/s, 0 to below 360° | Initial velocity |
| `profile` | vents | `linear-decay` (default), `constant` | `constant` is Titan3D only |

For an ellipse, use `π · radius · radius_minor` in every volume.

When a `constant` vent moves to the original engine its volume halves. Ask, and offer to double the influx (limit 50 m/s) or keep it.

### `config.ts`

`numerics.coulomb_reference` and `numerics.native_titan2d` no longer exist, and unknown fields are rejected. The new form:

```yaml
schema_version: 1
model: single-phase          # or pitman-le
name: Semeru Coulomb
dem_id: semeru
piles:
  - {lon: 112.926271, lat: -8.111302, height: 60, radius: 300, shape: paraboloid}
flux_sources: []
domain: {west_km: 6, east_km: 16, south_km: 14, north_km: 6}
material:
  rheology: coulomb          # or voellmy, pouliquen-forterre
  phi_bed_deg: 24
  phi_int_deg: 34
  earth_pressure: savage-hutter
  curvature: true
  stopping: none
numerics:
  engine: titan2d-method     # or titan2d
  dx: 20
  order: first
  amr: false                 # must stay false with engine titan2d
  length_scale_m: 4000
  height_scale_m: null       # null: from the released volume
  cells_across_axis: 16      # original engine only
  n_jobs: null               # CPUs; null: automatic
t_end: 300
output_every: 2
```

Compatibility with old drafts is not needed on the Titan3D side. In the browser, `restoreDraft` can map
`standard` and `titan2d-compatible` to single-phase with Titan3D, `titan2d-original` to single-phase with the original engine, and
`pitman-le` to two-phase with the original engine. Two-phase drafts with vents then need the conflict notice.

### Components and copy

| File | Change |
|---|---|
| `SolverChoice.tsx` | Two radio groups, engine reasons, runtime status, fixed two-phase values |
| `SetupPhysics.tsx` | Third friction law, stopping rule, order, CPUs; no earth pressure, Courant number, dry threshold or precision. The Numerics section stays for Titan3D (kernels, adaptive mesh) and holds the scales |
| `SetupRelease.tsx` | Vents allowed except with two-phase; second radius, orientation, pile speed, vent profile; one solid fraction for all piles |
| New `SetupMeasurements.tsx` | Discharge lines and points |
| `setup-summary.ts` | Section order and summaries, including Measurements |
| `ResultParameters.tsx`, `sample-runs.ts` | Engine, order, stopping rule; remove settings that no longer exist |
| `en.json` | Text below. Remove `solvers.titan2d-compatible`, `setup.pilesOnly`, `setup.coulombOnly` |
| `model.test.ts`, `services.test.ts` | The four-solver tests become engine-rule tests |
| `docs/Frontend.md` | "Flow model offers the solver's four valid combinations" |

Suggested copy:

| Where | Text |
|---|---|
| Two-phase, engine reason | Two-phase flow runs only in the original Titan2D. |
| Conflict, two-phase and vents | Two-phase flow releases from piles only. Vents are removed. |
| Conflict, two-phase and measurements | Lines and points are for single-phase flow only. They are removed. |
| Conflict, two-phase and initial speed | Titan2D starts two-phase piles at a wrong speed. Speeds are set to 0. |
| Conflict, two-phase and solid fractions | Titan2D uses one solid fraction for every pile. Choose one value. |
| Conflict, several moving piles | The original Titan2D ignores initial speed when there are several piles. Speeds are set to 0. |
| Conflict, late vents only | The original Titan2D stops at once when nothing is released at 0 s. Add a pile, or start a vent at 0 s. |
| Runtime missing, scenario needs it | The original Titan2D is not ready on this server. Use Titan3D instead, or ask an administrator to run `titan3d titan2d setup`. |
| CPUs, help | The server has 20; two stay free for other work. |

## 4. New inputs

### Two-phase

Send `model: pitman-le` with `engine: titan2d`, and leave `material.two_phase` out.

- Bed friction and internal friction, as for Coulomb. Bed must not exceed internal.
- **Solid fraction**: `solid_fraction` on every pile, the same value for all, 0 to 1; default 0.7.
- `speed` must be 0.
- **Titan2D 4.2.0 fixes the other material values in its code**, so the page must not offer them as inputs. Show them read-only:
  solid density 2,700 kg/m³, fluid density 1,200 kg/m³, viscosity 0.1 Pa s, grain diameter 5 mm.
- Results have separate solid and fluid depth and speed.
- Expect about an hour for a run like our Colima reference (150 s simulated, 65 min). `estimate()` should keep showing "Unknown" for the original engine.

Titan3D's own Python two-phase solver still exists in the API (`model: pitman-le` with engine `titan2d-method`). It is slow and experimental, so this page leaves it out.

### Pouliquen–Forterre friction

Send `material.rheology: pouliquen-forterre`, `earth_pressure: hydrostatic`, `order: first`, `stopping: none`, and the values under
`material.pouliquen_forterre`. The API requires φ₁ ≤ φ₃ ≤ φ₂.

| Field | Titan2D name | Default | Range | Label |
|---|---|---|---|---|
| `phi1_deg` | `phi1` | 32.9° | 0 to 60° | Friction angle φ₁ |
| `phi2_deg` | `phi2` | 42.0° | above φ₁, below 60° | Friction angle φ₂ |
| `phi3_deg` | `phi3` | 33.9° | φ₁ to φ₂ | Friction angle φ₃ (at rest) |
| `beta` | `Beta` | 0.65 | above 0 | Froude threshold β |
| `length_m` | `L_material` | 0.001 m | above 0 | Length scale L |
| `depth_gradient` | none | `titan2d` | `titan2d` / `corrected` | Push of the depth gradient: counted twice (as in Titan2D) / counted once (corrected). `corrected` runs only in Titan3D's engine |

Help text: "Friction grows with speed and falls with depth." It replaces bed and internal friction, so hide those two fields.

### Measurements (single-phase, both engines)

**Discharge lines**: the flow that crosses a line.

- Input: a name and ends A and B. Draw it on the map, with an arrow for the positive direction. Up to 20 lines.
- **The sign depends on the order of the points.** Looking from A to B, flow to the **right** is positive. Offer a "Reverse direction" action.
- Result: rate (m³/s) and cumulative net volume (m³) against time. Flow both ways cancels.
- The volume reads slightly low: 1 to 5% in our Colima tests at 10 m, more on coarser grids. Say so near the result.

**Points**: depth and speed at a place through time.

- Input: a name and a position. Up to 50 points. There is no threshold setting.
- Result: depth and speed against time, their maxima and the arrival time (null: not reached).

Names must be unique across lines and points, 1 to 60 characters. Every position must lie inside the domain. Values come from the saved
states, so a shorter output interval gives finer results.

```yaml
measurements:
  planes:
    - {name: Bridge, a: {lon: 112.95, lat: -8.17}, b: {lon: 112.96, lat: -8.17}}
  points:
    - {name: Station 1, lon: 112.94, lat: -8.15}
```

Results: `measurements` in the result metadata, and `/api/v1/simulations/{id}/files/measurements.csv`.

```ts
{ t: number[],
  planes: { name, a: [x, y], b: [x, y], rate_m3_s: number[], volume_m3: number[], peak_rate_m3_s, total_m3 }[],
  points: { name, x, y, depth_m: number[], speed_m_s: number[], max_depth_m, max_speed_m_s, arrival_s: number | null }[] }
```

Titan3D's own Setup page has all of this working; `frontend/src/ui/setup.ts` shows the rules and texts.

### CPUs

`numerics.n_jobs` is the number of CPUs for one run, a whole number from 1 to `cpu.limit`, or null.

- **Limit:** all CPUs of the server but two, so it differs per server. Read `cpu.limit` from [capabilities](#5-runtime-status); do not store it.
- **Null** means automatic: `cpu.default` with Titan3D; with the original engine the server's own setting, 4 by default.
- **Input:** a menu with "Automatic (18)" and 1 to the limit. Keep the choice when the engine changes.
- Above the limit, `POST /api/v1/simulations` and `POST /api/v1/scenarios/estimate?preflight=true` answer `422`. The estimate without `preflight` does not check it:

  ```json
  {"detail": "n_jobs must be from 1 to 18 on this computer, which has 20 CPUs"}
  ```

  This can happen to a draft or YAML file from a larger server. Show the message at the field and offer Automatic.
- The number changes only the time, not the result. `provenance.n_jobs` of a run records what it used; older runs do not have it.

## 5. Runtime status

Read `GET /api/v1/capabilities` when Setup opens and when the window gets focus. It is quick, so do not use `/api/v1/system` for this.

```json
{
  "cpu": {"total": 20, "limit": 18, "default": 18},
  "engines": [
    {"key": "titan2d-method", "name": "Titan3D", "available": true, "reason": null},
    {"key": "titan2d", "name": "Original Titan2D 4.2.0", "available": false, "reason": "Docker is not running; …"}
  ]
}
```

When `titan2d` is not available:

- **Hide its card.** With one engine left, show "Titan3D" as text instead of a choice.
- **Two-phase cannot run** on this page, because it needs the original. Disable its card and show `reason`.
- **A draft that already uses the original stays as it is.** Say what is missing, block **Run**, and offer Titan3D for single-phase drafts. Do not switch silently.
- **Finished runs of the original still open.** Disable "Run again" and show the reason.

`/api/v1/system` still has `titan2d`, a list of four requirements (Docker, engine, image, toolchain) with `ok`,
`detail` and `fix`, for an administrator page.

## 6. Also ready, not in the prototype

- **Material map**: bed friction per surface class, Coulomb only. One GeoTIFF per DEM, uploaded to `/api/v1/dems/{dem_id}/material`; scenario field `material.bed_classes`. See `wiki/Material-Map-Design.md`.
- **Estimate**: `/api/v1/scenarios/estimate` returns grid, memory, volume and frames; the copy in `estimate()` uses old constants.
- **Defaults**: `/api/v1/scenarios/default`. The API default is Coulomb 24°/34°.

## 7. Done when

- [ ] Flow model shows two cards. Engine shows two cards, or only Titan3D when the original is not available. Titan2D-compatible is gone.
- [ ] Two-phase forces the original engine, asks first, and is named on the page.
- [ ] Two-phase refuses vents, lines, points, initial speed and different solid fractions, and shows the four fixed material values.
- [ ] A new draft exports YAML that Titan3D `main` imports, in Coulomb and Voellmy, with both engines.
- [ ] Vent volumes use ¼ for a falling rate and ½ for a constant one.
- [ ] CPUs offers Automatic and 1 to the server's limit, and a `422` shows at the field.
- [ ] Runtime ready and runtime missing are both designed, in light and dark, desktop and phone.

## 8. Still open

1. Whether Titan3D's own two-phase solver ever appears on this page. For now it does not.
