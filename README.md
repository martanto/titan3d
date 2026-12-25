# titan3d

[![PyPI](https://img.shields.io/pypi/v/titan3d)](https://pypi.org/project/titan3d/)
[![Licence: MIT](https://img.shields.io/badge/licence-MIT-blue.svg)](LICENSE)

**titan3d** simulates volcanic mass flows, such as block-and-ash flows and debris avalanches, over real terrain. It re-implements the [Titan2D](https://github.com/titan2d/titan2d) depth-averaged granular-flow model in Python and adds a web app, a REST API and a command line. It also maps the ground that lahars can cover, with the method of [LaharZ](https://github.com/Keith1815/laharz).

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

Upload a digital elevation model (DEM), place a collapse pile or a vent, and run. titan3d shows how far, how deep and how fast the flow goes, and exports the result as a captioned figure, GeoTIFF, GeoJSON or KML.

> Results are model output, not official hazard maps.

## Contents

- [Features](#features)
- [Requirements](#requirements)
- [Quick start](#quick-start)
- [Command line and API](#command-line-and-api)
- [How well it reproduces Titan2D](#how-well-it-reproduces-titan2d)
- [Documentation](#documentation)
- [Development](#development)
- [Citation](#citation)
- [Credits and licence](#credits-and-licence)

## Features

- **Titan2D's method in Python.** The default engine follows the calculation of Titan2D 4.2.0, first or second order, on a uniform or adaptive mesh. It needs no Docker.
- **The original Titan2D 4.2.0**, as an optional engine in Docker. Use it for two-phase flow, or to compare results.
- **Friction laws:** Coulomb, Voellmy and Pouliquen–Forterre, with one bed friction or a [material map](wiki/Material-Map.md) of surface types.
- **Sources:** paraboloid, cylinder and elliptical piles, and vents that release material over time.
- **Measurements:** discharge across a line, and depth and speed at a point.
- **Lahar zones:** the ground that lahars of given volumes can cover, on its own or fed by the deposit of a simulation, with both on one map. Optional [chance maps](wiki/Laharz.md#chance-maps) show the published scatter of the method, and cross-sections show the valley at any place on a channel. The zones have [no depth, speed or arrival time](wiki/Laharz.md).
- **Figures for briefings:** UTM grid, scale bar, colourbar and a caption with every parameter; 3D playback and a presenter mode with plain labels.
- **Reproducible runs:** YAML scenarios, and the code version and DEM hash stored with every result.

## Requirements

| What | Version | Notes |
|---|---|---|
| [uv](https://docs.astral.sh/uv/) | 0.11+ | Installs Python and every dependency |
| System | Windows 10/11, Linux, macOS 15+ on Apple silicon | GDAL and a compiler are not needed |
| CPU, memory | 4+ cores, 8 GB+ | A domain of 1 million cells needs about 150 MB of solver memory |
| Disk | About 1 GB per large study | DEMs and results, in `output/` |
| Browser | Current Chrome, Edge, Firefox or Safari | Needs WebGL 2 |
| Docker | Optional | Only for the [original Titan2D engine](wiki/Installation.md#install-the-original-titan2d-engine-optional) |

## Quick start

```bash
uv tool install --python 3.14 titan3d
titan3d serve
```

1. Open http://127.0.0.1:8000.
2. In Setup → **Terrain**, upload a GeoTIFF with elevation in metres. No terrain at hand? **Examples** downloads that of Colima volcano.
3. Place the pile on the map, choose **Quick 40 m**, and press **Run simulation**.

titan3d keeps its settings and results in the folder you start it in. Keep `--python 3.14`, because Python 3.15 does not work yet.

Next: [your first simulation](wiki/User-Guide.md#your-first-simulation), step by step. To install from source, update, or add the original Titan2D engine, see [Installation](wiki/Installation.md).

## Command line and API

Run a scenario without the server:

```bash
titan3d example colima -o colima                     # terrain, material map and scenario (2 MB)
titan3d init-config -o scenario.yaml                 # or start from a commented template
titan3d run --config scenario.yaml --dem dem.tif
titan3d lahar run --config lahar.yaml --dem dem.tif  # lahar zones; no simulation needed
```

`titan3d serve` also provides a versioned REST API, documented at http://127.0.0.1:8000/api/v1/docs. `titan3d api serve` starts the API alone. See the [CLI Reference](wiki/CLI-Reference.md) and the [API Reference](wiki/API-Reference.md).

## How well it reproduces Titan2D

On the Colima example at 150 s, with 5 m cells:

| Metric | Original Titan2D | titan3d |
|---|---:|---:|
| Final runout | 2287 m | 2313 m |
| Peak speed | 53.2 m/s | 54.8 m/s |
| Overlap of the maximum-depth footprint | 100 % | 91 % |
| Overlap of the final-depth footprint | 100 % | 82 % |

With Titan2D's adaptive mesh, a 60 s Colima flow overlaps the original by 99 %. These figures compare two solvers; they do not validate the model against real flows. With the original's settings, the lahar zones cover the same cells as LaharZ 2.1.4. [Verification](wiki/Verification.md) has the known differences, the test suite and the detailed reports.

## Documentation

The [wiki](wiki/Home.md) holds the full documentation.

| Page | Read it to |
|---|---|
| [Installation](wiki/Installation.md) | Install, update, add the original Titan2D engine |
| [User guide](wiki/User-Guide.md) | Prepare terrain, run simulations, read results and output files |
| [Titan2D model](wiki/Titan2D.md) | Understand the equations, parameters, calibration and limits |
| [Lahar zones](wiki/Laharz.md) | Understand the LaharZ method, its coefficients, chance maps and limits |
| [Material map](wiki/Material-Map.md) | Give each surface type its own friction |
| [Troubleshooting](wiki/Troubleshooting.md) | Fix a problem |
| [Deployment](deploy/README.md) | Run titan3d on a shared server, with nginx, MySQL or Docker |
| [Architecture](wiki/Architecture.md), [Backend](wiki/Backend.md), [Frontend](wiki/Frontend.md) | Work on the code |
| [Terminology](wiki/Terminology.md) | Look up a term |

## Development

You need uv and [Node.js](https://nodejs.org/) 22+. First [install from source](wiki/Installation.md#install-from-source).

```bash
# backend (from backend/)
uv run ruff check --fix src/ && uv run ruff format src/
uvx ty check src/
uv run pytest
uv run titan3d serve --reload

# frontend (from frontend/), with the backend running on port 8000
npm run dev          # http://localhost:5173
npm run gen:api      # regenerate API types after a schema change
npm run build
```

CI runs these checks on every pull request to `main`, with SQLite and MySQL. To publish a version, see [Releasing](wiki/Releasing.md).

## Citation

If you publish results from titan3d, name the titan3d version and cite the work behind the part you used.

**Simulations: Titan2D.** Its authors [ask for these papers](https://github.com/TITAN2D/titan2d#cite-titan2d):

- Patra, A. K., Bauer, A. C., Nichita, C. C., Pitman, E. B., Sheridan, M. F., Bursik, M., Rupp, B., Webber, A., Stinton, A. J., Namikawa, L. M., & Renschler, C. S. (2005). Parallel adaptive numerical simulation of dry avalanches over natural terrain. *Journal of Volcanology and Geothermal Research*, 139(1–2), 1–21. https://doi.org/10.1016/j.jvolgeores.2004.06.014
- Simakov, N. A., Jones-Ivey, R. L., Akhavan-Safaei, A., Aghakhani, H., Jones, M. D., & Patra, A. K. (2019). Modernizing Titan2D, a parallel AMR geophysical flow code to support multiple rheologies and extendability. In *High Performance Computing* (pp. 101–112). Springer. https://doi.org/10.1007/978-3-030-34356-9_10
- Patra, A., Bevilacqua, A., Akhavan-Safaei, A., Pitman, E. B., Bursik, M., & Hyman, D. (2020). Comparative analysis of the structures and outcomes of geophysical flow models and modeling assumptions using uncertainty quantification. *Frontiers in Earth Science*, 8, 275. https://doi.org/10.3389/feart.2020.00275

**Lahar zones: LaharZ.** Cite the program and the method it follows:

- Blair, K. (2024). *LaharZ* (version 2.1.4) [Computer software]. https://github.com/Keith1815/laharz
- Schilling, S. P. (1998). *LAHARZ: GIS programs for automated mapping of lahar-inundation hazard zones* (Open-File Report 98-638). U.S. Geological Survey. https://doi.org/10.3133/ofr98638

Cite the source of the [coefficients](wiki/Laharz.md#coefficients) for your flow type as well. For lahars, that is Iverson et al. (1998). For a chance map, also cite the source of its scatter, Griswold and Iverson (2008).

## Credits and licence

titan3d is released under the [MIT licence](LICENSE). Its calculation follows Titan2D, developed by the Geophysical Mass Flow Group at the University at Buffalo, whose [licence](backend/LICENSE-TITAN2D.txt) is included. Its lahar zones follow [LaharZ](https://github.com/Keith1815/laharz) by Keith Blair, under the [Apache License 2.0](backend/LICENSE-LAHARZ.txt). Colour maps are by [Fabio Crameri](https://doi.org/10.5281/zenodo.1243862). [Titan2D and the titan3d model](wiki/Titan2D.md#references) and [Lahar zones](wiki/Laharz.md#references) list the scientific references.
