# Frontend

`frontend/` is a Vite 8 + TypeScript 6 app with no UI framework. It uses three.js for WebGL 2, proj4 for UTM, and **Tailwind CSS v4** on top of the project's design tokens. In production the FastAPI server (or nginx) serves the build from `frontend/dist`.

```bash
cd frontend
npm ci
npm run dev        # http://localhost:5173 (proxies /api to :8000; run the backend too)
npm run build      # tsc + vite build → dist/
npm run gen:api    # regenerate src/api/schema.d.ts from backend/openapi.json
```

TypeScript is pinned to 6.0 because `openapi-typescript` needs the TS JS API, which TypeScript 7 (native) does not ship. `.npmrc` sets `legacy-peer-deps=true` for its peer range.

Setup's **Solver** section offers Titan3D (the Titan2D method, default) and, when the server has it,
Original Titan2D 4.2.0. Choosing two-phase flow switches to the original engine when it is
ready and the release allows it, else to the experimental two-phase solver. **CPUs** sets `numerics.n_jobs`. **Measurements** places discharge lines and points on the map.
Native runs display the original mesh controls, output raster spacing, runtime
provenance and saved-state maxima; the native Colima example is available
under Examples. See [how to install it](Installation.md#install-the-original-titan2d-engine-optional).

The adaptive mesh option uses Titan2D's own mesh for single-phase flow. Two-phase
flow has an experimental mesh with cells of `dx` and `2 dx`; Numerics then also
shows its gradient, buffer, regrid interval and coarsening delay. Runtime and
memory estimates describe the uniform grid. Results and captions state the mesh
and the conservative output raster.

Finished runs of the removed Titan3D solver still open. *Edit as new* loads their
settings with Titan3D instead.

## API connection

All Titan3D API requests use the shared `API_BASE = "/api/v1"` in `src/api/client.ts`, including health, DEM uploads, simulation downloads and system health. Vite forwards the entire `/api` namespace to port 8000 during development. In production, serve the built frontend with `titan3d serve` or nginx and proxy API requests to the backend. A separate API service can run with `titan3d api serve`.

The backend controls `APP_TRUSTED_HOSTS` and `APP_CORS_ORIGIN`. Combined serving keeps the UI and API on the same origin. Run `uv run titan3d openapi -o openapi.json` from `backend/` before regenerating TypeScript when API paths or response schemas change.

**Another API address.** Set `VITE_API_BASE_URL` before the build (see `frontend/.env.example`) when the API runs elsewhere, and allow the page's address with `APP_CORS_ORIGIN`. See [deployment](../deploy/README.md).

**Connection and engines** (`src/app/server.ts`)

- It checks `/api/v1/health` every 30 s, and every 3 s while the server does not answer. A failed request marks it down at once. A bar then offers Retry, Run is disabled, typed values stay, and the view loads again when the server returns.
- It reads `/api/v1/capabilities` on load, when Setup opens and when the window gets focus. Without the original Titan2D, Setup and Examples show only Titan3D. A scenario or old run that needs it is not changed silently: it says what is missing and offers Titan3D.

## Source map

```
src/
  main.ts              hash router (#/setup, #/runs, #/run/<id>, #/system, #/examples, #/visual-guideline), theme toggle, WebGL fallback
  api/client.ts        versioned typed client (schema.d.ts); XHR upload with progress
  app/store.ts         shared state: DEMs, preview, draft scenario (localStorage), last run
  app/server.ts        connection state, usable engines and CPU limit
  data/bundle.ts       decode terrain previews and playback bundles (native DecompressionStream)
  geo/utm.ts           lon/lat ↔ UTM (proj4), zone choice matching the backend
  scene/engine.ts      FlowScene: terrain + flow meshes, shaders, plan/3D cameras, picking, overlays
  scene/furniture.ts   graticule, scale bar, north arrow, labelled index contours (2D canvas)
  scene/ramps.ts       colour-map textures and CSS gradients; cmaps.ts = Crameri data (generated)
  ui/stage.ts          stage controller: furniture, colourbar, caption, probe, messages, PNG export
  ui/section.ts        folding sections with a summary line; help buttons
  ui/run-actions.ts    Run again, Edit as new
  ui/setup.ts          Setup view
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
| Running | `#/run/<id>` (queued or running) | Phases inferred from the job record; hatched and indeterminate progress (with reduced-motion variants); ETA; live readouts and charts; cancel |
| Results | `#/run/<id>` (completed) | Max-depth envelope (release masked and outlined) in plan view; depth/speed playback; H/L; charts; downloads; Export figure / Copy caption; display controls; presenter mode |
| Runs | `#/runs` | History with live progress; open, run again, delete with confirm; terrain on the stage |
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
- **Overlays:** draped `Line2` rings for piles and vents, and a dashed domain box.

## Figure furniture and export

- `furniture.ts` draws on a 2D canvas over the WebGL canvas:
  - a UTM graticule with edge labels that avoid the toolbar;
  - an alternating scale bar with the north arrow above it;
  - labelled index contours that avoid flow cells and other labels;
  - a projection, grid and contour note; in 3D, "perspective, not to scale, vertical exaggeration N×".
- `Stage.exportFigure()` composites the WebGL snapshot, the furniture canvas, a redrawn colourbar and the wrapped caption into a PNG.

## Colour maps

These are Crameri Scientific Colour Maps, exported from `cmcrameri` 1.8 into `scene/cmaps.ts`:

| Quantity | Map | Scale |
|---|---|---|
| Depth at t | batlow | square root; range = flow maximum outside the release area |
| Speed at t | imola | linear |
| Max-depth envelope | lajolla (reversed) | square root; range = flow maximum outside the release area, which takes the darkest colour where it is deeper |

Colourbars state the title with units, ticks, the scale type, the threshold behaviour and the citation.

## Styling: Tailwind v4 + design tokens

- **Tokens:** `styles/tokens.css` holds the light/dark tokens (paper ground, ink, one blue accent, terrain and contour colours). `DESIGN.md` and `.impeccable/design.json` document them.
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

The project rule is that frontend work uses the **impeccable** and **playwright-cli** skills:
1. Build.
2. Run `impeccable detect --json frontend/index.html frontend/src`.
3. Capture desktop (1440×900) and mobile (390×844), light and dark, with `playwright-cli --browser=msedge`.
4. Check the console is error-free.

The direction contract lives in `.impeccable/surfaces/frontend-index-html.md`.
