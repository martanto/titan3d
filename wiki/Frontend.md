# Frontend

`frontend/` is a Vite 8 and TypeScript 6 app. It uses three.js for WebGL 2, proj4 for UTM, and Tailwind CSS v4 on top of the project's design tokens. Only the Model guide uses React. In production the FastAPI server or nginx serves the build from `frontend/dist`.

```bash
cd frontend
npm ci
npm run dev        # http://localhost:5173 (proxies /api to :8000; run the backend too)
npm run build      # tsc + vite build → dist/
npm run gen:api    # regenerate src/api/schema.d.ts from backend/openapi.json
```

TypeScript is pinned to 6.0 because `openapi-typescript` needs TypeScript's JavaScript API, which the native TypeScript 7 lacks. `.npmrc` sets `legacy-peer-deps=true` for its peer range.

Setup's **Solver** section offers Titan3D (the Titan2D method, default) and, when the server has it,
Original Titan2D 4.2.0. Choosing two-phase flow switches to the original engine when it is
ready and the release allows it, else to the experimental two-phase solver. **CPUs** sets `numerics.n_jobs`. **Measurements** places discharge lines and points on the map.
Runs of the original engine show its mesh controls, output spacing, provenance and
saved-state maxima. Examples has one for Colima. See [how to install the engine](Installation.md#install-the-original-titan2d-engine-optional).

The adaptive mesh option uses Titan2D's own mesh for single-phase flow. Two-phase
flow has an experimental mesh with cells of `dx` and `2 dx`; Numerics then also
shows its gradient, buffer, regrid interval and coarsening delay. Estimates of time and
memory are for the uniform grid. Results and captions name the mesh and the output raster.

Finished runs of the removed Titan3D solver still open. *Edit as new* loads their
settings with Titan3D instead.

## API connection

Every request uses `API_BASE = "/api/v1"` from `src/api/client.ts`. During development, Vite forwards `/api` to port 8000. In production, `titan3d serve` puts the app and the API on one origin; nginx can do the same by proxying `/api`.

After a change to API paths or schemas, run `uv run titan3d openapi -o openapi.json` from `backend/`, then `npm run gen:api`.

**Another API address.** Set `VITE_API_BASE_URL` before the build (see `frontend/.env.example`) when the API runs elsewhere, and allow the page's address with `APP_CORS_ORIGIN`. See [deployment](../deploy/README.md).

**Connection and engines** (`src/app/server.ts`)

- It checks `/api/v1/health` every 30 s, and every 3 s while the server does not answer. A failed request marks it down at once. A bar then offers Retry, Run is disabled, typed values stay, and the view loads again when the server returns.
- It reads `/api/v1/capabilities` on load, when Setup opens and when the window gets focus. Without the original Titan2D, Setup and Examples show only Titan3D. A scenario or old run that needs it is not changed silently: it says what is missing and offers Titan3D.

## Source map

```
src/
  main.ts              hash router (#/setup, #/lahar, #/lahar/<id>, #/runs, #/runs/lahar, #/run/<id>, #/system, #/examples, #/visual-guideline), theme toggle, WebGL fallback
  api/client.ts        versioned typed client (schema.d.ts); XHR upload with progress
  app/store.ts         shared state: DEMs, preview, draft scenario (localStorage), last run
  app/lahar.ts         lahar draft (localStorage), request, coefficients, cell count
  app/server.ts        connection state, usable engines and CPU limit
  data/bundle.ts       decode terrain previews and playback bundles (native DecompressionStream)
  geo/utm.ts           lon/lat ↔ UTM (proj4), zone choice matching the backend
  scene/engine.ts      FlowScene: terrain + flow meshes, shaders, plan/3D cameras, picking, overlays
  scene/lahar.ts       streams, energy cone and lahar zones as an overlay texture
  scene/furniture.ts   graticule, scale bar, north arrow, labelled index contours, point names (2D canvas)
  scene/ramps.ts       colour-map textures and CSS gradients; cmaps.ts = Crameri data (generated)
  ui/stage.ts          stage controller: furniture, colourbar, caption, probe, messages, PNG export
  ui/section.ts        folding sections with a summary line; help buttons
  ui/run-actions.ts    Run again, Edit as new, Start a lahar from this run
  ui/fields.ts         number fields with units and checks, option buttons
  ui/dem-picker.ts     terrain list and upload
  ui/setup.ts          Setup view
  ui/lahar-setup.ts    Lahar view
  ui/lahar-run.ts      progress of one lahar
  ui/lahar-results.ts  zones, table and files of a completed lahar
  ui/lahar-section.ts  cross-section at one place on a channel
  ui/section-plot.ts   the plot of a cross-section, on the page and in a figure
  ui/point-import.ts   starting points from a file
  ui/running.ts        Running view (progress, phases, live charts)
  ui/results.ts        Results view (envelope masking, playback, readouts, downloads, presenter)
  ui/runs.ts           Runs list
  ui/system.ts         System health page
  ui/examples.ts       Colima scenario and DEM examples
  ui/visual-guideline.ts  Model guide and typeset equations
  ui/interactive-model.tsx  React Three Fiber interactive guide model
  ui/terrain.ts        DEM preview loading, scenario overlays, terrain captions
  ui/chart.ts          time-series charts with axes
  ui/dom.ts, format.ts DOM helper h(), icons, toasts; number and unit formatting
  styles/tokens.css    design tokens (light/dark)
  styles/app.css       Tailwind import, @theme mapping, base and component layers
```

## Views

| View | Route | Highlights |
|---|---|---|
| Setup | `#/setup` | DEM list and multi-file upload; click-to-place piles and vents; pile volume entry; domain, material, resolution presets; live estimate; YAML load/download; Run |
| Lahar | `#/lahar` | Terrain and area; starting points from an energy cone, clicks or the deposit of a Titan3D run; **Find streams** previews streams, cone and points; volumes, or shares of the deposit, with their limits and optional uncertainty; import of points; Load and Save as YAML; offers when there are too many cells; Run |
| Lahar run | `#/lahar/<id>` | Progress and cancel; once completed, nested zones with filters by volume and point, chance maps, cross-sections, a Titan3D run on the same map, a table of every lahar, probe, downloads, Export figure / Copy caption |
| Running | `#/run/<id>` (queued or running) | Phases inferred from the job record; hatched and indeterminate progress (with reduced-motion variants); ETA; live readouts and charts; cancel |
| Results | `#/run/<id>` (completed) | Max-depth envelope in plan view, including the release area unless you clear it; depth/speed playback; H/L; charts; downloads; Export figure / Copy caption; display controls; presenter mode |
| Runs | `#/runs`, `#/runs/lahar` | Titan3D runs or lahars; history with live progress, 50 runs at a time; open, run again, delete with confirm; terrain on the stage |
| System | `#/system` | Full-width health page (the map workspace is hidden and 3D rendering paused): summary strip, Server table with usage bars and limit marks, Services table, checklist of the original Titan2D engine (Docker, engine, image, toolchain, with fixes), Storage with Clear caches (two-step confirm). Not realtime: it loads the cached reading, and Re-measure forces a new one. |
| Examples | `#/examples` | Colima reference scenarios, DEM loading and engine-specific presets |
| Model guide | `#/visual-guideline` | Interactive model and equations for scenario parameters |

The router mounts one view at a time. Each view returns a cleanup function that stops polling, ticks and handlers.

The Examples and Model guide routes are lazy-loaded. The Model guide uses React Three Fiber for its interactive scene and KaTeX for equations. The main viewer uses the shared three.js engine.

## 3D engine (`scene/engine.ts`)

- **Geometry:** one grid mesh per layer, with vertices at cell centres and counter-clockwise winding seen from above. Heights are computed in the vertex shader from an R32F bed texture, so vertical exaggeration is just a uniform.
- **Terrain shader:**
  - *Hillshade:* a greyscale hypsometric ramp lit from the north-west.
  - *Natural:* colour synthesised from elevation (treeline at 78 % of relief), slope (bare above about 40°), two-scale curvature (dark gullies, light ridges) and value noise. It is muted under data layers.
  - Contours are drawn with `fwidth` (index every fifth line); fog is applied in 3D only.
- **Flow shader:**
  - Depth and speed for the frames around the current time arrive as two RG8 textures and are interpolated on the GPU.
  - The max-depth envelope uses an R8 texture and includes the release area, unless the *Release area* checkbox is cleared (remembered in the browser).
  - Colour comes from a 256-entry ramp texture. In plan view a threshold line (paper colour) outlines the flow; edges get soft alpha.
- **Cameras:** plan view is orthographic and north-up, with pan, wheel/pinch zoom and `focus()` on the domain. 3D uses a perspective camera with OrbitControls.
- **Picking:** the camera ray is marched over the CPU bed (heights live on the GPU) and refined by bisection.
- **Overlays:** draped `Line2` rings for piles and vents, and a dashed domain box. `setOverlay()` blends an RGBA texture over either surface (streams, energy cone, lahar zones). Cells more opaque than its `rim` get a 1 px outline, once a cell is large enough on screen, and labels avoid them. `setPoints()` draws starting points and the apex at a fixed size on screen.

## Lahar preview (`ui/lahar-setup.ts`)

- The first search of an area is slow, so it starts only with **Find streams**. Later changes to the cone, points or threshold request a new preview 900 ms after the last valid one. Only one request runs at a time.
- The area has its own centre: moving the apex or a point does not search the streams again.
- A changed area returns the map to the whole terrain, because the old streams no longer apply.
- **Deposit** (`start: "deposit"` in the draft) sends `source` in place of the cone, points and volumes. The preview returns the deposit upstream of each point; the view multiplies it by the shares and the bulking factor, so changing those needs no request. *Start a lahar from this run* in Results fills the draft (`startLahar()` in `ui/run-actions.ts`).

## Lahar results (`ui/lahar-results.ts`)

- The bundle lists the cells of every lahar, so the filters need no request. `smallestSize()` reduces the shown lahars to one size per cell, and `zoneTexels()` colours it.
- `zoneTokens()` spreads the volumes over `--zone-1…6`. A volume keeps its colour when others are hidden. `COLOURS` in `core/lahar_export.py` has the light steps for the KML file; keep both the same.
- `sizeOf()` gives what sets a lahar apart: its volume, or its share of the deposit when a Titan3D run feeds it. The volumes of a linked lahar differ from point to point, so the filters, table and key use the share.
- **Titan3D run** puts any completed run on the map (`loadCombined()`, on the cells of the result). *Depth, zones* draws the largest flow depth below the zones; its scale ends at the depth that 1% of the cells exceed. *Combined* draws `--only-flow`, `--only-lahar` and `--flow-and-lahar`. Both leave out the energy cone, whose colour is close to theirs. `CLASSES` in `core/lahar_combined.py` has the light steps for the KML file; keep both the same.
- **Chance** draws one grid of whole percentages per volume with `chanceTexels()`: one hue, with lines at `CHANCE_LEVELS`. It counts all starting points, so the point filter and the Titan3D run do not apply to it.
- **Cross-section** (`LaharSectionView`) takes map clicks only while its section is open. `sectionPlot()` returns an SVG, and `paintPlot()` draws the same SVG below an exported figure. The ground is drawn over the levels, and the line ends where the valley wall rises well above the highest level.
- When a colour scale and a map key are both set, `Stage` draws the key above the scale, on the page and in the exported figure.
- The texture holds colours, so the view draws it again after a theme change (`onThemeChange`).

## Figure furniture and export

- `furniture.ts` draws on a 2D canvas over the WebGL canvas:
  - a UTM graticule with edge labels that avoid the toolbar;
  - an alternating scale bar with the north arrow above it;
  - labelled index contours that avoid flow cells and other labels;
  - a projection, grid and contour note; in 3D, "perspective, not to scale, vertical exaggeration N×".
- `Stage.exportFigure()` composites the WebGL snapshot, the furniture canvas, a redrawn colourbar or map key and the wrapped caption into a PNG.

## Colour maps

These are Crameri Scientific Colour Maps, exported from `cmcrameri` 1.8 into `scene/cmaps.ts`:

| Quantity | Map | Scale |
|---|---|---|
| Depth at t | batlow | square root; range = flow maximum outside the release area |
| Speed at t | imola | linear |
| Max-depth envelope | lajolla (reversed) | square root; range = flow maximum outside the release area, which takes the darkest colour where it is deeper |

Colourbars state the title with units, ticks, the scale type, the threshold behaviour and the citation.

## Styling: Tailwind v4 + design tokens

- **Tokens:** `styles/tokens.css` holds the light/dark tokens (paper ground, ink, one blue accent, terrain and contour colours). `DESIGN.md` documents them.
- **Tailwind setup:** `styles/app.css` imports Tailwind (CSS-first, through the `@tailwindcss/vite` plugin) and maps the tokens in `@theme inline`.
  - The default palette is removed, so only system colours exist as utilities: `text-muted`, `bg-panel`, `border-control`, `text-accent`, `text-err`, …
  - The type scale is mapped to `text-xs … text-2xl`, and spacing follows Tailwind's 4 px scale (same as the tokens).
- **Layers:** preflight < `@layer base` (element rules) < `@layer components` (buttons, segmented controls, stage, colourbar, panels…) < utilities. Utility classes in `src/ui/*.ts` can therefore adjust components. Examples: `grid grid-cols-2 gap-3`, `flex flex-wrap gap-2`, `col-span-full`.
- **Rules:**
  - Use utilities for layout and one-offs, and component classes for repeated controls.
  - Keep data-driven values (progress fraction, gradient, tick position) inline.
  - Never add colours outside the tokens.
- **Map first:** the 336 px panel can be hidden (remembered as `titan3d.panel`), the caption is one line with More, and playback sits in a strip under the map. Exports keep the full caption.
- **Responsive:** at ≤ 760 px the panel stacks under the map, the legend becomes a strip below the map, and stage tools wrap.

## Accessibility

- **Structure:** semantic landmarks; labelled controls; `aria-pressed` on toggles; progress bars with `aria-valuetext`.
- **Keyboard:** visible focus rings; Space/←/→ for playback, ignored when a control has focus.
- **Readability:** contrast ≥ 4.5:1 for text and ≥ 3:1 for control borders.
- **Motion:** reduced motion stops the hatch and pulse animations, and playback never autostarts.

## Verifying UI changes

Frontend work uses the *impeccable* and *playwright-cli* skills:

1. Build.
2. Run `impeccable detect --json frontend/index.html frontend/src`.
3. Capture desktop (1440×900) and mobile (390×844), light and dark, with `playwright-cli --browser=msedge`.
4. Check that the console shows no errors.
