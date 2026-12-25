# Handover: Titan3D flow models in the Signals Setup page

For whoever builds `/dashboard/titan3d/setup` in Signals (worktree `D:/Projects/signals/.worktrees/design-mockups`,
branch `ft/titan3d-redesign`). Written 23 December 2026, updated 25 December 2026.

**This needs [Titan3D 1.1.0](https://github.com/martanto/titan3d/releases/tag/v1.1.0) or later**, released on 25 December 2026 (`uv tool install --python 3.14 titan3d`). It accepts everything below, in
the API and in YAML. This document was checked against that code and the Signals prototype at `d7fcccb2` (R7), which has none of these changes yet.

**Install [1.3.0](https://github.com/martanto/titan3d/releases/tag/v1.3.0).** [Lahars](#8-lahars) need at least 1.2.1, because 1.2.0 has them without safe retries.
Versions before 1.2.0 also have a security bug: a crafted DEM upload can read other raster files on the server.

**Corrected in this update**

- Second order runs with every friction law in Titan3D, not only Coulomb.
- Two-phase flow needs Coulomb friction, so choosing it can change the friction law too.
- The Numerics section stays for both engines.
- New: [saved scenarios and sample data](#saved-scenarios-and-sample-data). Without these steps, old vents lose half their volume and the demo stops loading.
- New in 1.3.0: [chance maps, cross-sections and starting points from a file](#new-in-130) for lahars. All are optional, and a client for 1.2.1 keeps working.
- New in 1.2.1: `external_ref` for lahars, so a lost answer never starts a second one.
- New in 1.2.0: [Lahars](#8-lahars). Titan3D and Laharz run separately, or one after the other.
- New in 1.1.0, for the Signals backend: [Connecting to Titan3D](#6-connecting-to-titan3d) with access tokens, safe retries, limits and maps during a run.

This document covers the Setup page, the connection to Titan3D, and lahars. For the requests the Signals backend sends, with every field, default and
response, use the **[API Reference](../wiki/API-Reference.md)**.

## 1. The decision

Two programs run the calculations:

| Engine | API value | Used for | Needs |
|---|---|---|---|
| **Titan3D** | `titan2d-method` | Single-phase flow, by default | Nothing extra; runs on any platform |
| **Original Titan2D 4.2.0** | `titan2d` | Two-phase flow. Optional for other single-phase runs, to compare | Docker and the Titan2D runtime on the server |

The prototype still mirrors Titan3D 0.2.1. Two of its four choices are out of date:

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

Two-phase flow **requires** the original engine. Single-phase flow runs in both, with every friction law.

Discharge lines and measuring points do **not** need the original. Titan3D calculates them for both engines, because
Titan2D's own discharge output is wrong.

While it is required, disable the Titan3D card and say why, for example "Two-phase flow runs only in the original Titan2D."
When the reason goes, enable the card but keep the engine the user has.

Selecting something that forces a change must ask first, with the existing pattern: list the changes, then
**Use compatible settings** or **Keep …**. Do not switch engines silently.

### What each combination allows

Two-phase flow always uses Coulomb friction.

| Setting | Titan3D, single-phase | Original, Coulomb | Original, Voellmy | Original, Pouliquen–Forterre | Original, two-phase |
|---|---|---|---|---|---|
| Piles: paraboloid, cylinder, elliptical | yes | yes | yes | yes | yes |
| Vents | yes | falling rate only | falling rate only | falling rate only | **no** |
| Vents only, none starting at 0 s | yes | **no** | **no** | **no** | |
| Initial speed with several piles | yes | **no** | **no** | **no** | **no**, not even with one pile |
| Different solid fraction per pile | | | | | **no** |
| Second order | yes, every friction law | yes, but see below | **no** | **no** | **no** |
| Adaptive mesh | optional | always on | always on | always on | always on |
| Material map | Coulomb only | yes | no | no | no |
| Stopping rule | Coulomb: none, drag-based, static friction. Voellmy: drag-based (always on), static friction. Pouliquen–Forterre: its own | none, drag-based | always drag-based | its own | none |
| Pouliquen–Forterre, corrected depth gradient | yes | | | **no** | |
| Curvature | on or off | always on | always on | always on | always on |
| Discharge lines, points | yes | yes | yes | yes | **no** |

- **Two-phase with lines or points** is refused in both engines, so it needs its own conflict message.
- **Second order with vents** can crash the original Titan2D. The API accepts it, so show a warning. Titan3D does not have this problem.
- **Rules the friction law fixes itself** are sent as `stopping: none`. Pouliquen–Forterre rejects any other value.

## 3. Changes to the prototype

### `scenario.ts`

Replace `Solver` with two fields:

```ts
export type FlowModel = 'single-phase' | 'two-phase';
export type Engine = 'titan3d' | 'titan2d';
```

| Now | Change |
|---|---|
| `SOLVERS`, `isTitan2D`, `CONFLICTS`, `solverConflicts`, `withSolver` | Rules by flow model, friction law and engine, following the table above |
| `rheology: 'coulomb' \| 'voellmy'` | Add `'pouliquen-forterre'` |
| `earthPressure` | Remove the control. Derive it on export: Coulomb and two-phase `savage-hutter`, Voellmy and Pouliquen–Forterre `hydrostatic`. **The current initial draft, Voellmy with Savage–Hutter, is rejected by the API** |
| `numerics.cfl`, `h_dry`, `precision`, `amr_gradient`, `amr_buffer`, `amr_regrid_every`, `amr_coarsen_delay` | Remove. They belong only to Titan3D's own two-phase solver, which this page does not offer. Single-phase runs are rejected when they differ from the defaults |
| — | Add `n_jobs: number \| null`, for both engines; see [CPUs](#cpus) |
| — | Add `measurements` to `Draft` and to `Section`, so that `validateDraft` can point to its fields |
| `numerics.backend` | Titan3D engine only. The adaptive mesh needs `numba` |
| `reference.length`, `height`, `cellsAcross` | Keep. The scales apply to both engines, cells across only to the original |
| — | Add `order: 'first' \| 'second'` and `stopping: 'none' \| 'drag-based' \| 'static-friction'` |
| `twoPhase.*` fields | Show as fixed values, not inputs; see below |
| `LIMITS.dx` from 10 m, `titan2dDx` | One limit, 2.5 m to 500 m, for every choice. Offer the 5 m preset always and remove the `spacing` conflict |
| `estimate()` | Remove `n.cfl`: Titan3D now uses a fixed Courant number of 0.25. Remove the two-phase and `float32` branches |
| Vents hold half of the enclosing cylinder | Vents now fall linearly to zero by default, so the volume is **¼ · π R² · influx · duration**; ½ only with `profile: constant` |
| Vents removed for the Titan2D engines (`vents` conflict) | Remove the conflict for single-phase; keep it for two-phase |
| `savageHutter`, `float64`, `defaultStep` conflicts | Remove; their settings are gone |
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

`numerics.coulomb_reference` and `numerics.native_titan2d` no longer exist, and Titan3D rejects unknown fields. The new form:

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

`importScenario` does the opposite of Titan3D: its zod schema **drops** unknown fields without a message. Make every object
strict. Otherwise a file with a field this page does not know, such as `material.bed_classes`, loads and then runs a different scenario.

### Saved scenarios and sample data

Titan3D does not read the old YAML form, and does not need to. The browser does need to convert drafts: since R7 it keeps two,
the saved one (`STORAGE_KEY`) and the working one (`WORK_KEY`). Both go through `restoreDraft`, so convert there.

| Old `solver` | Flow model | Engine |
|---|---|---|
| `standard`, `titan2d-compatible` | Single-phase | Titan3D |
| `titan2d-original` | Single-phase | Original |
| `pitman-le` | Two-phase | Original |

- **Vents:** give each old vent `profile: constant`. Without it, it becomes a falling vent with half the volume the user saw.
- **Two-phase with vents:** keep the draft and show the conflict; do not remove the vents silently.
- **Remove the old fields** (`solver`, `twoPhase`, `earthPressure`, the unused `numerics`). `restoreDraft` now copies everything it finds.

The recorded Semeru run is Voellmy with Savage–Hutter, which Titan3D no longer accepts. `createDemoServices` loads it through
`importScenario`, so stricter rules would break Overview, Runs and Results. Load `recorded-configuration.json` through a separate
converter for old runs. Leave the downloadable `scenario.yaml` as it is: it records what was run.
`sample-runs.ts` also needs the new fields in place of `solver: 'pitman-le'`.

### Components and copy

| File | Change |
|---|---|
| `SolverChoice.tsx` | Two radio groups, engine reasons, runtime status, fixed two-phase values |
| `SetupPhysics.tsx` | Material: third friction law, stopping rule; no earth pressure. Numerics, for both engines: order, CPUs, reference scales. Titan3D adds kernels and adaptive mesh; the original adds cells across. No Courant number, dry threshold or precision |
| `SetupRelease.tsx` | Vents allowed except with two-phase; second radius, orientation, pile speed, vent profile; one solid fraction for all piles, also for a pile added later |
| New `SetupMeasurements.tsx` | Discharge lines and points |
| `SetupTab.tsx`, `SetupInspector.tsx` | Map tools for a line and a point, next to `source` and `extent` |
| `use-scenario.ts` | Changing the terrain also clears lines and points. Removing one offers **Undo**, as for a source |
| `setup-summary.ts` | Section order and summaries, including Measurements; `setupSections` no longer hides Numerics |
| `services.ts` | Add `getCapabilities()` to `TitanServices`, with demo answers for runtime ready and missing |
| `RunInspector.tsx` | **Run again** disabled, with the reason, when the run needs an engine that is not available |
| `ResultParameters.tsx`, `sample-runs.ts` | Engine, order, stopping rule; remove settings that no longer exist |
| `en.json` | Text below. Remove `solvers.titan2d-compatible`, `setup.pilesOnly`, and the texts of removed conflicts. Keep `setup.coulombOnly` for two-phase |
| `en.json`, `guide.ts` (Guide) | Cylinder piles no longer need "the two Titan2D models". Resistance names two laws; add Pouliquen–Forterre |
| `model.test.ts`, `services.test.ts` | The four-solver tests become engine-rule tests |
| `docs/Frontend.md` | "**Flow model** offers the solver's four valid combinations", "Numerics (hidden for the Titan2D engines…)", and the version 0.2.1 |

Suggested copy:

| Where | Text |
|---|---|
| Two-phase, engine reason | Two-phase flow runs only in the original Titan2D. |
| Conflict, two-phase and another friction law | Two-phase flow uses Coulomb friction. |
| Conflict, two-phase and vents | Two-phase flow releases from piles only. Vents are set aside until you choose single-phase again. |
| Conflict, two-phase and measurements | Lines and points are for single-phase flow only. They are set aside until you choose single-phase again. |
| Conflict, two-phase and initial speed | Titan2D starts two-phase piles at a wrong speed. Speeds are set to 0. |
| Conflict, two-phase and solid fractions | Titan2D uses one solid fraction for every pile. Choose one value. |
| Conflict, several moving piles | The original Titan2D ignores initial speed when there are several piles. Speeds are set to 0. |
| Conflict, late vents only | The original Titan2D stops at once when nothing is released at 0 s. Add a pile, or start a vent at 0 s. |
| Conflict, original and second order (not Coulomb) | The original Titan2D has second order for Coulomb friction only. First order is used. |
| Conflict, two-phase and second order | Two-phase flow is first order. |
| Conflict, two-phase and stopping rule | Stopping rules are for single-phase flow only. The rule is turned off. |
| Conflict, original and static friction | The original Titan2D has no static friction. The stopping rule is turned off. |
| Conflict, original and corrected depth gradient | The original Titan2D counts the depth gradient twice. |
| Conflict, original and adaptive mesh | The original Titan2D always uses its own mesh. This setting is turned off. |
| Conflict, original and curvature off | The original Titan2D always uses bed curvature. It is turned on. |
| Conflict, original and constant vents | Vents in the original Titan2D fall to zero, which halves the volume. Double the influx, or keep it? |
| Warning, original, second order and vents | The original Titan2D can crash with vents in second order. |
| Runtime missing, scenario needs it | The original Titan2D is not ready on this server. Use Titan3D instead, or ask an administrator to run `titan3d titan2d setup`. |
| CPUs, help | The server has {total}; two stay free for other work. |

## 4. New inputs

### Two-phase

Send `model: pitman-le` with `engine: titan2d`, `rheology: coulomb`, `earth_pressure: savage-hutter`, `order: first` and
`stopping: none`. Leave `material.two_phase` out.

- Bed friction and internal friction, as for Coulomb. Bed must not exceed internal.
- **Solid fraction**: `solid_fraction` on every pile, the same value for all, from 0 to below 1. The API has no default; keep the prototype's 0.7.
- `speed` must be 0.
- **Titan2D 4.2.0 fixes the other material values in its code**, so the page must not offer them as inputs. Show them read-only:
  solid density 2,700 kg/m³, fluid density 1,200 kg/m³, viscosity 0.1 Pa s, grain diameter 5 mm.
- Results have separate solid and fluid depth and speed.
- Expect about an hour for a run like our Colima reference (150 s simulated, 65 min). `estimate()` should keep showing "Unknown" for the original engine.

Titan3D's own Python two-phase solver still exists in the API (`model: pitman-le` with engine `titan2d-method`). It is slow and experimental, so this page leaves it out.

### Pouliquen–Forterre friction

Send `material.rheology: pouliquen-forterre`, `earth_pressure: hydrostatic`, `stopping: none`, and the values under
`material.pouliquen_forterre`. `order: second` runs only in Titan3D. The API requires φ₁ ≤ φ₃ ≤ φ₂ and φ₁ below φ₂.

| Field | Titan2D name | Default | Range | Label |
|---|---|---|---|---|
| `phi1_deg` | `phi1` | 32.9° | above 0, below 60° | Friction angle φ₁ |
| `phi2_deg` | `phi2` | 42.0° | above φ₁, below 60° | Friction angle φ₂ |
| `phi3_deg` | `phi3` | 33.9° | φ₁ to φ₂ | Friction angle φ₃ (at rest) |
| `beta` | `Beta` | 0.65 | above 0, up to 10 | Froude threshold β |
| `length_m` | `L_material` | 0.001 m | above 0, up to 10 m | Length scale L |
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

Names have 1 to 60 characters. No two lines may share a name, and no two points. Every position must lie inside the domain. Values come from the saved
states, so a shorter output interval gives finer results.

```yaml
measurements:
  planes:
    - {name: Bridge, a: {lon: 112.95, lat: -8.17}, b: {lon: 112.96, lat: -8.17}}
  points:
    - {name: Station 1, lon: 112.94, lat: -8.15}
```

Results: `meta.measurements` of `GET /api/v1/simulations/{id}/result`, and `/api/v1/simulations/{id}/files/measurements.csv`.

```ts
{ basis: 'saved states', t: number[],
  planes: { name, a: [x, y], b: [x, y], rate_m3_s: number[], volume_m3: number[], peak_rate_m3_s, total_m3 }[],
  points: { name, x, y, depth_m: number[], speed_m_s: number[], max_depth_m, max_speed_m_s, arrival_s: number | null }[] }
```

Titan3D's own Setup page has all of this; see `frontend/src/ui/setup.ts` for the rules and texts.

### CPUs

`numerics.n_jobs` is the number of CPUs for one run, a whole number from 1 to `cpu.limit`, or null.

- **Limit:** all CPUs of the server but two, at least 1, so it differs per server. Read `cpu.limit` from [capabilities](#5-runtime-status); do not store it.
- **Null** means automatic: `cpu.default` with Titan3D; with the original engine the server's own setting, 4 by default.
- **Input:** a menu with Automatic and 1 to the limit. Show the number, "Automatic (18)", only with Titan3D: capabilities does not give the original's setting. Keep the choice when the engine changes.
- **Kernels:** `numpy` ignores the number, so disable the menu then.
- Above the limit, `POST /api/v1/simulations` and `POST /api/v1/scenarios/estimate?preflight=true` answer `422`. The estimate without `preflight` does not check it:

  ```json
  {"detail": "n_jobs must be from 1 to 18 on this computer, which has 20 CPUs"}
  ```

  This can happen to a draft or YAML file from a larger server. Show the message at the field and offer Automatic.
- The number changes only the time, not the result. `provenance.n_jobs` of a run records what it used; older runs do not have it.

## 5. Runtime status

Read `GET /api/v1/capabilities` when Setup opens and when the window gets focus. It is quick; `/api/v1/system` is not.

```json
{
  "cpu": {"total": 20, "limit": 18, "default": 18},
  "engines": [
    {"key": "titan2d-method", "name": "Titan3D", "available": true, "reason": null},
    {"key": "titan2d", "name": "Original Titan2D 4.2.0", "available": false, "reason": "Docker is not running; …"}
  ],
  "limits": {"max_cells": 5000000, "max_lahar_cells": 25000000, "max_run_hours": 6.0}
}
```

`limits` belongs to the server and an administrator can change it, so do not copy the numbers into Signals. Use `max_cells` for the warning about
the grid size, in place of the fixed limit in the prototype.

When `titan2d` is not available:

- **Hide its card.** With one engine left, show "Titan3D" as text instead of a choice.
- **Two-phase cannot run** on this page, because it needs the original. Disable its card and show `reason`.
- **A draft that already uses the original stays as it is.** Say what is missing, block **Run**, and offer Titan3D for single-phase drafts. Do not switch silently.
- **Finished runs of the original still open.** Disable **Run again** and show the reason.

A run can also become impossible to repeat after an update. `POST /api/v1/simulations/{id}/duplicate` then answers `422`: show the
message and offer **Edit as new**.

`/api/v1/system` still has `titan2d`, a list of four requirements (Docker, engine, image, toolchain) with `ok`,
`detail` and `fix`, for an administrator page.

## 6. Connecting to Titan3D

Only the Signals **backend** talks to Titan3D; the browser never does. Signals signs users in and decides who may see, cancel or delete a run.
Titan3D knows only one client: Signals. By default both run on the same server; make the address of Titan3D a setting in Signals.
[Titan3D for Signals](../deploy/README.md#titan3d-for-signals) describes the server side.

### Access token

An administrator creates the token once, with `titan3d token create --name signals`. It is valid for 90 days. Send it with every request, as `Authorization: Bearer <token>`.

**For development on one computer, no token is needed.** With `APP_ENV=local`, Titan3D accepts every request, unless `TITAN3D_API_AUTH=token` is set.
So make the token optional in Signals: when none is set, send no `Authorization` header and skip the renewal, because `/token` and `/token/refresh`
always answer `401` without a valid token. A real server uses `APP_ENV=production` and a token, also when Signals and Titan3D share it.

- **Store it as a secret,** encrypted, never in the browser, in logs or in the repository. It must be replaceable while Signals runs, so an environment variable alone is not enough.
- **Renew it automatically.** Once a day read `expires_at` from `GET /api/v1/token`. When less than 30 days are left, call `POST /api/v1/token/refresh`, save the new token, then use it.
- **Renewal is safe to repeat.** The old token works until the new one is first used, and 24 hours longer. If the answer is lost, ask again with the old token. Let only one process renew at a time.
- **Warn an administrator** when less than 14 days are left, because then renewal has been failing for two weeks.
- **`401` means the token is wrong, expired or revoked.** Do not retry: tell the administrator to create a new one. Users should see "Titan3D is not available", not a sign-in form.

### Submitting

1. Save the run in Signals, with its owner, scenario and its own ID.
2. In a background job, send `POST /api/v1/simulations?external_ref=<Signals ID>`. The ID may have 1 to 128 letters, digits, `.`, `_` and `-`; a UUID fits.
3. Save the `id` from the answer.

| Answer | Meaning | Do |
|---|---|---|
| `202` | New run | Save its `id` |
| `200` | This `external_ref` was already submitted: the existing run | The same; nothing started twice |
| Timeout, no connection, `502`, `503` | Unknown | Send the **same** request with the **same** `external_ref` again, waiting longer each time |
| `409` | The DEM is not ready, or the `external_ref` belongs to another request | Show `detail`. In doubt, look the run up with `GET /api/v1/simulations?external_ref=…` |
| `422` | The scenario is not accepted | Show `detail` in the form. Do not retry |

**Run again** is a new run: give it a new ID, also with `/duplicate`. `/duplicate` repeats the scenario unchanged, with the same engine. To change the
engine or anything else, offer **Edit as new** and submit the scenario as a new run.

### Following a run

- **Poll from the backend,** every 2 seconds or slower, and save the status in Signals. A closed browser then changes nothing.
- **"Titan3D unreachable" is not "failed".** Keep the last known status, say when it was read, and go on asking.
- **`interrupted` runs do not continue.** The Titan3D server stopped during the run. Offer **Run again**.
- **The 6-hour limit** ends a run as `failed`, with the reason in `error`: "Stopped after 6 h, the time limit of this server". Waiting in the queue does not count. A two-phase run takes about an hour, but a larger or longer one may need a higher limit.
- **After downtime,** compare the two lists: `GET /api/v1/simulations?status=queued&status=running`, page by page with `limit` and `offset`. Match runs by `external_ref`. Each entry also has the run's `engine`.

### Maps while a run is going

`GET /api/v1/simulations/{id}/frames/{k}/map` returns one saved state in the format of `/result`, so one decoder serves both. The newest state is
`progress.frames` − 1. It also works for failed, cancelled and interrupted runs: label those maps "Stopped at … s".

- **Keep one colour scale.** `meta.hmax` and `meta.vmax` belong to that state only. Decode with them, then colour with a scale that stays the same during the run and grows only in steps. Otherwise the same colour means another depth in every map.
- **There is no greatest depth yet.** `hmaxField` is the depth of this state. The greatest depth, the inundated area and the files come with `/result`, after completion.
- **A saved state never changes.** Load it once.

### Results

When a run is `completed`, copy the files listed in `artifacts` and the `/result` answer to Signals. Then a deletion or an update of Titan3D cannot take a result away.
Delete a run in Titan3D only after copying it, and only when Signals has checked the user's permission.

### Contract test

Signals depends on this API, so test it automatically:

- Generate the types from [`backend/openapi.json`](../backend/openapi.json) of the version you run, and fail the build when they no longer fit.
- Import the YAML that Signals exports into Titan3D 1.1.0, with `POST /api/v1/scenarios/import`: each friction law in both engines, and two-phase.
- Test the answers in the table above, and a renewal whose answer is lost.

## 7. Edge cases

### Backend

- **Large grids are refused.** Above `limits.max_cells`, submitting and the estimate with `preflight=true` answer `422`: "The grid has … cells; this server
  allows 5,000,000. Use a larger grid spacing or a smaller area." The default Semeru area (22 × 20 km) passes at 10 m (4.4 million), but not at 5 m (17.6 million).
- **The CPU limit is per run.** When the server allows several runs at once, each automatic Titan3D run takes all the allowed CPUs.

### Setup

- **The original engine can become unavailable after Setup opens.** Submitting then answers `422`. Show the message in the form and keep the draft.
- **A passed `preflight` does not guarantee submission.** For the original engine, only submitting checks the terrain in full. Handle a `422` from both.
- **The original engine is stricter about terrain.** The DEM must be north-up, with square pixels, in the local UTM projection and
  without gaps. Sources must lie well inside the area. A DEM that works in Titan3D can fail here, and two-phase flow has no other engine on this page.
- **Switching to two-phase and back must not lose work.** Set vents, lines and points aside, and restore them when the user returns to
  single-phase. Titan3D's page does this for lines and points. Do not export or submit what is set aside.

### Results

- **An unfinished run has no `/result`.** It answers `409` until the run is completed. Use the [map of one state](#maps-while-a-run-is-going), and the numbers and timeline from `/frames`.
- **Arrival can be null.** Show "Not reached", not 0 s.
- **Discharge can be negative or near zero.** Flow to the left of A to B is negative, and flow both ways cancels. Keep the sign, and call the total "net volume".

## 8. Lahars

New in **Titan3D 1.2.0**; optional for Signals. Titan3D maps the ground that lahars of given volumes can cover, after LaharZ. Read [Lahar zones](../wiki/Laharz.md)
for the method and its limits, and [Lahars](../wiki/API-Reference.md#lahars) for every request, field and answer. Everything in [Connecting to Titan3D](#6-connecting-to-titan3d) applies, except where this section says otherwise.

**Say on every map, table and file view:** the zones are areas, without depth, speed or arrival time; they are not an official hazard map; and they have not been compared with a real lahar.
Show all `warnings` of a preview and a result next to the map.

### Separate, or one after the other

Titan3D and Laharz are **independent**: each runs without the other, with its own settings, status and results. Signals must offer all three ways:

| Way | What runs | How |
|---|---|---|
| Titan3D only | A flow simulation | `POST /api/v1/simulations`, as in the rest of this document |
| Laharz only | Lahar zones from a terrain | `POST /api/v1/lahars` with `energy_cone` or `points`. No simulation is needed |
| **Titan3D, then Laharz** | A simulation, then lahars from its deposit | Submit the simulation, wait until it is `completed`, then submit a lahar with its `id` in `source.simulation_id` |

- **The order is fixed:** the deposit of Titan3D feeds Laharz, never the reverse.
- **They are always two jobs.** Titan3D does not start the lahar by itself. Offer **Start a lahar from this run** on a completed simulation. To run both in one go, let the Signals backend submit the lahar when the simulation is completed; before that, the API answers `409`.
- **A failed or cancelled simulation has no deposit to use,** so do not submit its lahar. A failed lahar does not affect the simulation.
- **Check the preview between the two.** It warns when the flow had not stopped, because its last state is then not yet a deposit.
- **Results made separately can still share a map:** the combined map takes any completed pair whose areas meet.

To run both in one go, the Signals backend does this:

1. Save **two IDs** before sending anything: one for the simulation, one for the lahar.
2. `POST /api/v1/simulations?external_ref=<simulation ID>`, and follow it until it ends.
3. Only when it is `completed`: `POST /api/v1/lahars?external_ref=<lahar ID>`, with its Titan3D `id` in `source.simulation_id`.
4. After a lost answer or a restart of Signals, repeat the step that was not confirmed, with the same ID and the same request. Nothing starts twice.

### What the user chooses

| Step | API field | Notes |
|---|---|---|
| Terrain and area | `dem_id`, `domain`, `dx` | `dx: null` uses the resolution of the DEM. Larger cells lose channels |
| Where lahars start | `energy_cone`, `points` or `source` | A cone from the summit, up to 50 clicked points, or the deposit of a completed Titan3D run. `source` excludes the other two and `volumes_m3`, and needs `domain.center_lon` and `center_lat` |
| How large they are | `volumes_m3`, or `source.fractions` and `bulking_factor` | 1 to 6. The default fractions (10, 25, 50%) and factor (1.0) are **examples, not measured values**: say so beside the fields |
| Flow type | `flow_type` | `lahar`, `debris`, `pyroclastic` or `custom` with `c1` and `c2` |
| Advanced | `diagonal`, `flow_directions`, `stream_threshold`, `sea_level_m`, `level_step_m` | Keep the defaults, folded away |

Titan3D's own page has all of this; see `frontend/src/ui/lahar-setup.ts` and `lahar-results.ts` for the rules and texts.

### Requests

| Step | Request | Note |
|---|---|---|
| Preview | `POST /api/v1/lahars/preview` | Streams and starting points before a run. The first one of an area can take a minute, and may wait another minute for a different preview: give it a timeout of at least 3 minutes. `503` means busy, so try again. Start the first one with a button, not while the user types; later ones take seconds |
| Submit | `POST /api/v1/lahars?external_ref=<Signals ID>` | `202` with `id`: queued. `200`: submitted before, the existing lahar. `409`: the DEM or simulation is not ready, or the ID belongs to another request |
| Follow | `GET /api/v1/lahars/{id}` | `progress.fraction` runs from 0 to 1. There is no simulated time, and there are no maps during the run |
| Show | `GET /api/v1/lahars/{id}/result` | `409` until completed. `meta.flows` describes each lahar; `flows` has its cells |
| Combine | `GET /api/v1/lahars/{id}/combined/{simulation_id}` | A lahar and any completed run whose flow reaches its area on one map: flow only, lahar only, both |

- **Settings that cannot run** still give a preview, with the reason in `meta.problem`. Show it and block **Run**.
- **`stop: edge` or `complete: false`** means that the edge of the terrain cut the zone off. Mark these lahars.
- **The limit is separate:** `limits.max_lahar_cells` in `/capabilities`, 25 million by default. A `422` above it says how large the grid is.
- **Lahars share the queue with simulations.** Behind a long run, a lahar waits. `/simulations` never lists lahars, and an `id` of one kind gives `404` under the other, so save the kind with the ID.
- **Combined map:** the two areas come from different methods. Say so, and say that ground that only the flow covers is not safe from lahars, because lahars start where streams leave the flow or the cone.

### What differs from simulations

- **Safe retries need Titan3D 1.2.1.** Send `external_ref` with a lahar and act on the answers as in [Connecting to Titan3D](#6-connecting-to-titan3d): after a lost answer, send the same request with the same `external_ref` again. Simulations and lahars share these IDs, so a lahar needs its own, never the one of its simulation. To compare lists after downtime, use `GET /api/v1/lahars`. **1.2.0 ignores `external_ref` on lahars** and starts a second one, so require 1.2.1 (`version` in `GET /api/v1/health`).
- **Check permission for the simulation too.** `source.simulation_id` and the combined map read another run. Titan3D does not know the users, so Signals must check that this user may see that run as well as the lahar.
- **Keep a simulation in Titan3D while someone may still start a lahar from it,** or combine it with one. Copying its files to Signals is not enough. Once submitted, a lahar has its own copy of the deposit, so deleting the simulation then does no harm. For that pair the combined map keeps working too.
- **Cancelling can take up to a minute,** because a running lahar finishes its search for streams first.
- **A DEM with lahars cannot be deleted** (`409`), as with simulations.
- **Copy the results** when a lahar is completed: `artifacts`, `/result`, and the combined map with its four files if the user made one.

### New in 1.3.0

| Feature | Request | Note |
|---|---|---|
| Chance maps | `uncertainty: {"samples": 200}` in `POST /api/v1/lahars` | Maps the chance that a lahar of each volume covers a place. `/result` then has `meta.uncertainty` and `chance`, one grid per volume; the files are `probability.tif` and `probability.geojson`. `pyroclastic` and `custom` also need `section_factor` and `area_factor` |
| Cross-section | `GET /api/v1/lahars/{id}/section` with `lon` and `lat`, or `point` and `distance_km` | The valley at one place on a channel, with the level, width and section of each volume. `409` for a lahar calculated before 1.3.0: offer to run it again |
| Points from a file | `POST /api/v1/lahars/points` | Reads GeoPackage, GeoJSON or CSV and returns longitude and latitude for `points`. If the answer has `needs: "layer"` or `"epsg"`, ask the user and send the file again |
| Settings as YAML | `POST /api/v1/lahars/import` and `/export` | An import with mistakes answers `200` with `ok: false` and a list of `errors` |

- **Label the chance:** it is the chance that the ground is covered **if** a lahar of that volume starts, not the chance that a lahar happens. It covers the scatter of the LaharZ equations only.
- **Label the level:** it only sets the width of the zone. It is not a forecast of the flow depth.
- **A chance map takes longer:** 270 starting points and 3 volumes on Semeru took about 3 minutes. Send the option only when the user asks for it.
- **Old retries stay safe:** a lahar submitted to 1.2.1 and sent again to 1.3.0 with the same `external_ref` gives `200` and the existing lahar.

### Other changes in 1.2.0

- **DEM files are checked more strictly.** Titan3D now refuses files with more than one band, a rotation, no map position or another format than GeoTIFF. Values below -1000 m or above 9000 m count as missing. This follows the rules that Signals already uses.
- DEMs that are already stored keep their joined file. Upload the tiles again to apply the new rules.
- The scenario format and the answers of `/simulations` stay the same, so a client for 1.1.0 keeps working. `/capabilities` has one new field, `limits.max_lahar_cells`.
- Before updating the server, read [Upgrade to 1.2](../deploy/README.md#upgrade-to-12).

## 9. Also ready, not in the prototype

- **Material map**: bed friction per surface class, Coulomb only. One GeoTIFF per DEM, uploaded to `/api/v1/dems/{dem_id}/material`; scenario field `material.bed_classes`. See the [Material Map](../wiki/Material-Map.md) page.
- **Estimate**: `/api/v1/scenarios/estimate` returns grid, memory, volume, frames and a rough run time. Prefer it to the copy in `estimate()`, whose time step is out of date. With `preflight=true` it also checks the terrain, the engine and the CPUs.
- **Defaults**: `/api/v1/scenarios/default`. The API default is Coulomb 24°/34°.

## 10. Done when

- [ ] Flow model shows two cards. Engine shows two cards, or only Titan3D when the original is not available. Titan2D-compatible is gone.
- [ ] Two-phase forces the original engine, asks first, and is named on the page.
- [ ] Two-phase refuses other friction laws, vents, lines, points, initial speed and different solid fractions, and shows the four fixed material values.
- [ ] A new draft exports YAML that Titan3D 1.1.0 imports, with each friction law in both engines, and in two-phase.
- [ ] Vent volumes use ¼ for a falling rate and ½ for a constant one.
- [ ] A draft saved by the current prototype opens with the same released volume, from both storage keys.
- [ ] Importing a YAML file with an unknown field fails with a message.
- [ ] Overview, Runs and Results still show the recorded run.
- [ ] CPUs offers Automatic and 1 to the server's limit, and a `422` shows at the field.
- [ ] The Signals backend checks who owns a run, and the browser never receives the token or the address of Titan3D.
- [ ] A submission whose answer is lost is sent again with the same `external_ref` and starts one run.
- [ ] The grid limit comes from `/capabilities`, and a larger grid shows a message before submitting.
- [ ] Without a token, Signals works with a local Titan3D and shows no token warning.
- [ ] The token renews itself, also after a lost answer, and an administrator is warned 14 days before it ends.
- [ ] While Titan3D is stopped, runs keep their last status and are not shown as failed. They continue to update when it is back.
- [ ] A running, a failed and a cancelled run show the map of their newest state, with a steady colour scale.
- [ ] Results of a completed run still open in Signals after the run is deleted in Titan3D.
- [ ] The contract test runs automatically.
- [ ] Vents, lines and points return after switching to two-phase and back.
- [ ] A `422` from submitting shows in the form, and the draft stays.
- [ ] Results show "Not reached" and negative discharge correctly.
- [ ] Runtime ready and runtime missing are both designed, in light and dark, desktop and phone.

With lahars:

- [ ] Every lahar view says: areas only, not an official hazard map, not compared with a real lahar.
- [ ] A simulation runs without a lahar, a lahar without a simulation, and a lahar after a simulation, from its deposit.
- [ ] When both run in one go, the lahar is submitted only after the simulation is completed, and not at all if it fails.
- [ ] A lahar whose answer is lost is sent again with the same `external_ref` and starts one lahar.
- [ ] A user cannot use or combine a simulation that they may not see.
- [ ] Warnings, `meta.problem` and lahars cut off at the edge are visible.
- [ ] If Signals shows them: a chance map says "if a lahar starts", and a cross-section says that the level is not a flow depth.

## 11. Still open

1. Whether Titan3D's own two-phase solver ever appears on this page. For now it does not.
2. Where lahars go in Signals: a page of their own, or part of the Titan3D pages.
