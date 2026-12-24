# titan3d wiki

titan3d simulates volcanic mass flows over real terrain. It re-implements the [Titan2D](https://github.com/titan2d/titan2d) depth-averaged granular-flow model in Python, with a web app, a REST API and a command line.

Results are model output, not official hazard maps.

## Getting started

```bash
uv tool install --python 3.14 titan3d
titan3d serve                             # http://127.0.0.1:8000
```

Open http://127.0.0.1:8000 and upload a GeoTIFF elevation model in Setup → **Terrain**. Then follow [Your first simulation](User-Guide.md#your-first-simulation).

## Use titan3d

| Page | Read it to |
|---|---|
| [Installation](Installation.md) | Install, update, add the original Titan2D engine |
| [User guide](User-Guide.md) | Prepare terrain, run simulations, read results and output files |
| [Titan2D model](Titan2D.md) | Understand the equations, engines, parameters, calibration and limits |
| [Material map](Material-Map.md) | Build a map with one friction angle per surface type, without GIS software |
| [Colima example](Colima-Example.md) | Try a complete case |
| [Troubleshooting](Troubleshooting.md) | Fix a problem, or find an answer to a common question |
| [Terminology](Terminology.md) | Look up a term |
| [CLI Reference](CLI-Reference.md) | Find a command, option or default |
| [API Reference](API-Reference.md) | Use titan3d from another program |
| [Deployment](../deploy/README.md) | Run titan3d on a shared server |

## Develop titan3d

| Page | Read it to |
|---|---|
| [Architecture](Architecture.md) | See how the parts fit: processes, data flow, storage, conventions |
| [Backend](Backend.md) | Work on the solver, API, database and workers |
| [Frontend](Frontend.md) | Work on the web app |
| [Releasing](Releasing.md) | Publish a version on PyPI |
| [Roadmap](Roadmap.md) | See what is planned |
| Plans | [README and wiki](../plan/PLAN-Readme-Slimming.md), [Titan2D parameters](../plan/PLAN-Titan2D-Parameters.md) |

## Check the science

| Page | Read it to |
|---|---|
| [Verification](Verification.md) | See how closely titan3d reproduces Titan2D, and what the tests check |
| [Coulomb verification](Titan2D-Coulomb-Parity.md) | Follow the derivation and checks of the default engine |
| [Comparison with Titan2D](Titan2D-Sources-Comparison.md) | Compare vents, Voellmy, second order and the adaptive mesh |
| [Original Titan2D engine](Titan2D-Native-Engine.md) | See how the original runs in Docker, and how it was checked |
| [Material map design](Material-Map-Design.md) | See how the solver uses a map |
| [Two-phase design](Pitman-Le-Design.md) | Follow the Pitman–Le solver, with its [verification](Pitman-Le-Verification.md), [operator audit](Pitman-Le-Operator-Audit.md), [interface audit](Pitman-Le-Interface-Audit.md) and [error progression](Pitman-Le-Error-Trace.md) |
| [Adaptive mesh design](AMR-Design.md) | Follow the one-level mesh of two-phase flow, with its [verification](AMR-Verification.md) |
| [Colima solver comparison](Colima-Comparison.md) | Read the historical comparison of the removed solver |
