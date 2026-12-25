# User guide

How to prepare a terrain model, run a simulation in the web app, and read its results. To install and start titan3d, see [Installation](Installation.md).

Results are model output, not official hazard maps.

- [Your first simulation](#your-first-simulation)
- [Prepare the terrain](#prepare-the-terrain)
- [The map](#the-map)
- [Setup](#setup)
- [Run](#run)
- [Results](#results)
- [Runs, presenter mode and themes](#runs-presenter-mode-and-themes)
- [Examples and model guide](#examples-and-model-guide)
- [System](#system)
- [Output files](#output-files)
- [Without the web app](#without-the-web-app)

## Your first simulation

This takes about a minute once you have [uploaded a DEM](#prepare-the-terrain).

1. **Setup** shows your DEM, with a pile at its highest point.
   - Press **Place** on *Pile 1* and click the summit or crater on the map.
   - Keep the volume of 8.5 × 10⁶ m³, or type another.
   - Under *Resolution and time*, choose **Quick 40 m** and set *Simulated time* to 120 s.
   - Check the **Estimate**. The runtime class should say *seconds*.
   - Press **Run simulation**.
2. **Run** shows the phases, the progress and live curves. The first run also compiles the solver, which takes about 10 s.
3. **Results** opens on the maximum depth in plan view.
   - Press play to watch depth or speed, and switch to **3D**.
   - Compare **H/L** with tan φ<sub>bed</sub>.
   - **Export figure** saves a PNG with its caption. The download list has the GeoTIFF, GeoJSON and KML files.

Then refine: lower φ<sub>bed</sub> for a longer runout, use **Standard 20 m** or **Fine 10 m** for more detail, or add vents.

## Prepare the terrain

titan3d needs a digital elevation model (DEM) and ships without one.

- **Format:** GeoTIFF with exactly one band, elevation in metres above sea level, integer or float, and north at the top.
- **Coordinate system (CRS):** titan3d uses the CRS in the file. It accepts a file without a CRS only if its bounds are longitude and latitude, and reads it as WGS 84. Indonesian DEMNAS tiles come this way. Tiles in different CRSs are warped to the CRS of the first.
- **Tiles:** any number of adjacent tiles, which the server joins. Gaps stay "no data".
- **No data:** declared nodata values, NaN, and values below −1000 m or above 9000 m (such as −9999, −32767 or 32767) count as missing.
- **Resolution:** about 5 m to 90 m. You choose the grid spacing of a run separately: at least 2.5 m, or 10 m for two-phase flow.
- **Coverage:** the computational domain must lie inside the DEM. titan3d rejects a domain with more than 0.5 % missing data and names the side.

Supply the DEM in one of two ways:

- **In the app:** Setup → **Terrain** → **Upload**, then choose or drop the files. Upload distant areas as separate DEMs, because one mosaic must span the gap between its tiles. The limit is 1 billion pixels.
- **On the command line:** `titan3d run --dem PATH`, with one GeoTIFF or a folder of tiles. The git-ignored `dem/` folder is a convenient place for tiles; the server does not read it.

DEMNAS tiles, including those of Semeru, come from [Badan Informasi Geospasial](https://tanahair.indonesia.go.id/demnas).

### Scenario file (optional)

A scenario can also be a YAML file with the same fields as the Setup form. `uv run titan3d init-config -o scenario.yaml` writes a template with a comment for every field. Load it with **Load** at the top of Setup, or pass it to `titan3d run`, which ignores `dem_id`. The [API Reference](API-Reference.md#scenario-fields) lists every field with its default and limits; [Titan2D](Titan2D.md#parameters) explains what the main ones do.

## The map

The top bar opens **Setup**, **Lahar**, **Runs**, **Results**, **System**, **Examples** and **Model guide**. Terrain and simulation views show a map figure with a UTM graticule, scale bar, north arrow and caption.

The tools at the upper right are:

- **Plan / 3D:** map view or perspective view.
- **Natural / Hillshade:** colour relief synthesised from the DEM (not imagery), or a grey hillshade.
- **Zoom in / out** and **Reset view**.

Drag to pan (plan) or orbit (3D), scroll to zoom, and hover or tap to read coordinates and elevation.

## Setup

The panel has folding sections; a closed section shows its current values. The button at the top right hides the panel, so the map fills the window. Work from top to bottom:

1. **Name, flow model and solver.** **Solver** offers **Titan3D (Titan2D method)**, the default, and **Original Titan2D 4.2.0** when the server [has it](Installation.md#install-the-original-titan2d-engine-optional). Two-phase flow selects the original when it is ready and supports the release; otherwise it selects an experimental Python solver. Options that a choice does not support are disabled, with the reason. Setup remembers the numerical options of each engine.
2. **Terrain.** Choose a DEM; each shows its tile count, pixel size, extent and share of missing data. To add one, press **Upload**, drop GeoTIFFs, name the DEM and press *Upload*. Setup selects the new DEM when it is ready.
3. **Release.** Select a source and click the map to place it, or type its longitude and latitude.
   - **Pile:** a paraboloid or cylinder released at t = 0. Set its thickness and radius, or type a volume (`2e7`, `8 500 000`) and choose which of the two stays fixed. Changing the shape keeps the volume.
   - **Vent:** a source that adds material over time. Its rate falls linearly to zero, as in Titan2D, or stays constant.
4. **Computational domain.** Set the distances west, east, south and north of the first source, in km. The map shows the domain as a dashed box. Keep the expected runout inside it: material that leaves counts as outflow.
5. **Material.** Choose the friction law (Coulomb, Voellmy or Pouliquen–Forterre), the friction values, the curvature term and an optional [material map](Material-Map.md).
6. **Measurements (optional).** Add a discharge line or a point, then click the map to place it. The arrow on a line shows the positive direction. Single-phase flow only.
7. **Resolution and time.** Choose **Quick 40 m**, **Standard 20 m**, **Fine 10 m** or your own grid spacing. Halving the spacing takes about 8 times as long. Then set the simulated time and the output interval. **Solver** holds the kernels, the mesh and the **CPUs** of a run: at most all but two of the server's.
8. **Estimate.** Shows grid size, cell count, solver memory, released volume and a runtime class (seconds, minutes, tens of minutes, hours). It updates as you edit and checks the terrain.
9. **Run simulation.** titan3d checks the scenario against the DEM before it queues the run. The button stays disabled until all fields are valid.

**Load** and **Save** at the top of the panel read and write the scenario as YAML. The browser keeps your draft between visits.

## Run

The progress view shows:

- **Phases:** queued → cutting and reprojecting the domain → compiling the solver (first run only, about 10 s) → solving → writing outputs.
- **Progress:** simulated time, time steps, elapsed time and an estimate of the time left.
- **Flow so far:** runout, maximum speed and depth, inundated area, mass in the domain and the share that left it, with live curves of runout and speed.

**Cancel run** stops the solver within about a second.

You can close the page: the run continues on the server and appears under **Runs**. By default the server runs one simulation at a time and queues the others.

## Results

A finished run opens on the maximum flow depth of the whole run, in plan view on a hillshade.

**The strip under the map** selects the quantity and controls playback, also when the panel is hidden.

- *Maximum depth*, *Depth* at time t or *Speed* at time t. Each colourbar states its units, its scale (square root for depth) and the source of its colours.
- Maximum depth includes the release area. The flow outside that area sets the colour scale; where the starting pile is deeper, it takes the darkest colour, and the colourbar states its depth. Clear *Release area* to hide it.
- An outline marks the flow edge: 0.05 m for depth, 0.1 m for maximum depth.
- Playback runs from 1× (real time) to 40× and stops on the final deposit. **Space** plays and pauses; **←** and **→** step one frame.

**The panel** shows:

- **Flow readouts:** runout from the first source, **H/L** beside tan φ<sub>bed</sub>, peak depth and speed, inundated area (h > 0.1 m), mass in the domain and outflow.
- **Time series:** runout, maximum speed and inundated area. Click a curve to go to that time.
- **Measurements:** the volume and peak rate of each line; the arrival time, maximum depth and maximum speed of each point; and a chart. Discharge reads slightly low, by 1 to 5 % in the Colima tests at 10 m.
- **Figure and files:** **Export figure** saves the current view as a PNG with its caption. **Copy caption** copies the caption, with all parameters and provenance. The [output files](#output-files) are below.
- **Display:** vertical exaggeration (3D) and thin-flow exaggeration, both always stated on the map; contours in metres above sea level; and playback detail of 320, 640 or 1024 cells per side. Downloads keep the full resolution.
- **Parameters, Provenance, Model notes:** the exact inputs; the titan3d version and git commit, DEM SHA-256, NumPy and Numba versions and CPUs used; and the limits of the model.

**Run again** repeats the scenario. **Edit as new** copies it to Setup. **Start a lahar from this run** opens the [Lahar tab](#lahar) with the deposit of this run.

## Lahar

The **Lahar** tab maps the area that lahars of given volumes can cover, after [LaharZ](https://github.com/Keith1815/laharz). It needs only a terrain; the deposit of a Titan3D run can feed it. **The result is an area: it has no depth, speed or arrival time.** [Lahar zones](Laharz.md) explains the method, its coefficients and its limits; read the limits before you use a zone.

1. **Terrain.** Choose or upload a DEM, as in Setup. The area and the apex start at its highest point.
2. **Area.** Set the centre, the distances west, east, south and north, and the cell size. Cells start at the DEM's own resolution, because larger cells lose channels. Make the area large enough for the longest lahar. If it has more cells than the server allows, choose one of the two offers: larger cells or a smaller area.
3. **Starting points.** Choose where lahars start:
   - **Energy cone:** one lahar starts wherever a stream leaves the cone. Set the apex and **Slope H/L**, the drop height over the distance; a smaller value gives a wider cone.
   - **My points:** press **Add points on the map** and click. Each point moves to the nearest stream within the snap distance, and the panel says how far. **Import points** reads them from a [file](#starting-points-from-a-file). **Edit as my points** copies the points of a cone, at most the 50 with the largest upstream area.
   - **Deposit:** one lahar starts wherever a stream leaves the flow of a completed Titan3D run for the last time. Choose the run and the smallest lahar to keep. **Lay the deposit on the terrain** lets it block or turn streams.
4. **Find streams.** Shows the streams, the cone and the starting points before you run. The first search of an area can take up to a minute. After that, the map follows changes of the cone, the points and the stream threshold within seconds.
5. **Volumes.** Choose the flow type and 1 to 6 volumes (`1e6`, `500 000`). The table shows the limits of each volume: the cross-section that it fills and the area that it covers. With a deposit, enter 1 to 6 shares of it and a bulking factor instead; the table shows the volumes at each point. **The default shares and factor are examples, not measured values.** **Show uncertainty** also maps the [chance](Laharz.md#chance-maps) that a lahar of each volume covers a place. More lahars per point and volume give a smoother map and take longer; the panel shows how many will run. Pyroclastic and custom flows need your own factors of error.
6. **Method.** Choose how sections cross diagonal channels and where water runs, and set the sea level and the level step. The defaults suit most cases; **As in LaharZ 2.1.4** is for comparison with the original program.
7. **Run lahar.** The page shows the progress, then the [results](#lahar-results). You can close it: **Last run** at the top of the Lahar tab opens it again, and **Runs** lists every lahar. **Cancel lahar** takes effect when the current step ends.

Read the warnings under the starting points. The most common one says that the cone reaches the edge of the area, so starting points may be missing. Use a larger area or a higher H/L.

**Load** and **Save** at the top of the panel read and write these settings as YAML, also the `lahar.yaml` of an earlier lahar. If this server does not have the terrain or Titan3D run that the file names, choose another one; the other settings stay.

The browser keeps your draft between visits.

#### Starting points from a file

**Import points** reads a file of at most 10 MB and 50 points:

| File | Coordinates |
|---|---|
| GeoPackage | Any coordinate system. If it has several point layers, choose one |
| GeoJSON | Longitude and latitude, or the coordinate system that the file names |
| CSV | Columns `lon` and `lat`, or `x` and `y` with an EPSG code that you enter (UTM zone 49S is 32749) |

A column called `name` or `nama` names the points. If you already have points, add the new ones or replace yours. The panel names points that lie outside the terrain or the area, and offers a way to solve it. The [API Reference](API-Reference.md#read-starting-points-from-a-file) has all column names.

### Lahar results

The map shows the zones of all volumes at once. **The colour gives the smallest volume that covers the ground**, darkest for the smallest. When a deposit feeds the lahars, it gives the smallest share of the deposit. Point at the map to read that volume and the starting points that reach the place.

- **Before you use these zones** lists the warnings of this lahar. A zone that is cut off by the edge of the terrain is too small: use a larger area or DEM.
- **Zones** gives the area of each volume. Clear a volume to hide it. **Starting at** shows the lahars of one point and frames them on the map.
- **Zones / Chance**, in a lahar with uncertainty, switches the map to the [chance](Laharz.md#chance-maps) that a lahar of the chosen volume covers a place. Lines mark 5, 50 and 95%, and a table gives the area within each. **It is the chance if such a lahar starts, not the chance that one happens.** The chance counts all starting points and does not show a Titan3D run.
- **Cross-section** shows the [valley at one place](Laharz.md#cross-sections). Open it, then click a channel on the map or move the distance slider. Choose one of three lines; the one across the channel comes first. The plot and table give the level, width and section of each volume. **The level only sets how wide the zone is; it is not a forecast of the flow depth.** **Save as CSV** writes the profile, and **Export figure** puts the plot below the map. A lahar from before 1.3.0 offers **Run again** instead.
- **Length and end** lists the lahars, longest first. Select a point to show only its lahars. **Ends at** says why a lahar stopped:

  | Ends at | Meaning |
  |---|---|
  | Full area | It covered the area of its volume |
  | Sea | It reached the sea level |
  | Terrain edge | It left the terrain, so its zone is too short |
  | Side cut off | Part of its width lies outside the terrain |

- **Titan3D run** puts any completed run whose flow reaches this area on the same map. Choose **Zones**, **Depth, zones** (the largest flow depth below the zones) or **Combined** (ground that only the flow, only the lahar or both cover). A table gives the areas, and four files hold the combined map. The two areas come from different methods, and [ground that only the flow covers is not safe from lahars](Laharz.md#one-map).
- **Files** has the zones as GeoTIFF, GeoJSON and KML, the chance maps as GeoTIFF and GeoJSON, the starting points, cone, streams, summary, settings and log.
- **Display** adds the streams, hides the cone or the points, and sets the vertical exaggeration and the map detail. The map uses larger cells than the calculation, and colours a cell when any part of it is covered. The numbers and files use the full grid.
- **Export figure** saves the map with its key and caption. Hidden volumes and the chosen point apply to the figure, and its caption says so.

With several starting points, the area of a volume counts shared ground once. It is not the area of a single event.

## Runs, presenter mode and themes

- **Runs** shows **Titan3D runs** or **Lahars**. It lists the newest 50 with their status, progress, grid and solver time; **Load more runs** adds older ones. Open, repeat or delete a run there. A failed or interrupted run shows the error and a link to the solver log.
- **Presenter mode**, in Results, hides the panel and switches to 3D with a vertical exaggeration of 1.5×, stated on the map. It uses plain labels ("Flow thickness", "Deepest flow reached") and plays at real time, 2× or 5×. **Esc** leaves it.
- **Theme:** the top-right button switches between system, light and dark.

## Examples and model guide

**Examples** has the Colima DEM and scenarios for Coulomb, Voellmy and Pitman–Le, one of them with a made-up material map, plus the original Titan2D when the server has it. It downloads the terrain for you (2 MB). See [the Colima example](Colima-Example.md).

**Model guide** explains the parameters and the motion with interactive figures and equations.

## System

**System** shows the health of the server. It reuses one reading for 5 minutes; **Re-measure** takes a new one.

- **Summary:** the overall condition (the worst status below), time of measurement, host, operating system, versions, uptime, environment and serving mode.
- **Server:** disk (the partition of the output folder), memory (without reclaimable cache) and CPU. Disk and memory warn from 80 % and are critical from 90 %; CPU warns from 80 % and is critical from 95 %.
- **Services:** the database, the queue (running, queued, worker processes, failed or interrupted in the last 24 h), the Numba kernels and the DEM store.
- **Original Titan2D engine (optional):** a checklist of Docker, its engine, the runtime image and the toolchain, with a fix for each missing item. It does not change the overall condition.
- **Storage:** the size of runs, DEMs, SQLite files, logs, backups and caches. **Clear caches** removes only terrain previews, streams, combined maps and playback bundles, which titan3d rebuilds when needed.

Programs can read [readiness and the queue](API-Reference.md#health) from the API.

## Output files

Each run has a folder `output/runs/<run id>/` in the [project folder](Backend.md#configuration). `TITAN3D_OUTPUT_DIR` changes the output folder; see [moving existing data](../deploy/README.md#moving-existing-data).

| File | Content | Use |
|---|---|---|
| `max_depth.tif` | Maximum flow depth (m), full resolution, local UTM. Titan3D uses every time step; the original Titan2D uses the saved states | GIS |
| `max_speed.tif` | Maximum speed (m/s), from the same times | GIS |
| `max_solid_depth.tif`, `max_fluid_depth.tif`, `max_solid_speed.tif`, `max_fluid_speed.tif` | Maxima of each phase (Pitman–Le) | GIS |
| `final_solid_fraction.tif` | Final solid volume fraction (Pitman–Le) | GIS |
| `inundation.geojson` | Outline of h<sub>max</sub> > 0.1 m, WGS 84, with its area | GIS, web maps |
| `inundation.kml` | The same outline | Google Earth |
| `measurements.csv` | Discharge across lines, depth and speed at points, over time | Spreadsheet |
| `scenario.yaml` | The exact scenario, which you can load again | Repeat a run |
| `summary.json` | Frames, steps, run time, peak values, runout, area, mass balance | Reports |
| `run.log` | Solver log | Diagnosis |
| `native.log`, `native-input.py`, `native-manifest.json` | Log, generated input and manifest of the original Titan2D | Diagnosis, repeat a run |
| `frames/NNNN.npz` | `h` and `speed` (float32) for each output time | Python |
| `grid.npz`, `maxima.npz` | Terrain and georeference; maximum depth and speed | Python |
| `stats.json`, `meta.json` | Statistics of each frame; sources, parameters and provenance | Python, web app |
| `bundle_<N>.json.gz` | Playback data for the browser, built on demand | Web app |

The folder of a lahar has [other files](API-Reference.md#download-a-lahar-file), and [those of the combined maps](API-Reference.md#download-a-combined-map) in `combined/<simulation id>/`.

Download the GIS files, scenario, summary and logs from Results or [through the API](API-Reference.md#download-a-file). A two-phase run in the original engine needs about 2 GB while it runs (150 s Colima example); titan3d deletes the mesh files when it succeeds.

## Without the web app

From `backend/`:

```bash
uv run titan3d init-config -o scenario.yaml     # commented template
uv run titan3d run --config scenario.yaml --dem PATH --dx 20 --n-jobs 4
uv run titan3d lahar run --config lahar.yaml --dem PATH
```

The [CLI Reference](CLI-Reference.md#titan3d-run) explains every option and has a small [`lahar.yaml`](CLI-Reference.md#titan3d-lahar-run). To upload DEMs and submit scenarios from another program, follow the API's [typical workflow](API-Reference.md#typical-workflow).
