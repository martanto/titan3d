# Verification

How closely titan3d reproduces Titan2D and LaharZ, and what its test suite checks. These tests compare programs with each other and with exact solutions. They do not validate the models against real flows; that needs independent field observations.

- [Comparison with the original Titan2D](#comparison-with-the-original-titan2d)
- [Comparison with LaharZ](#comparison-with-laharz)
- [Automated tests](#automated-tests)
- [Run the tests](#run-the-tests)
- [Detailed reports](#detailed-reports)

## Comparison with the original Titan2D

### Titan2D method

The default engine passes four screening criteria on the Colima example at 10, 5 and 2.5 m. The 5 m run from the command line gives these results at 150 s:

| Metric | Original Titan2D | Titan2D method, 5 m | Earlier solver, 5 m (removed) |
|---|---:|---:|---:|
| Final runout (m) | 2287.24 | 2312.90 | 2267.54 |
| Peak speed in shared states (m/s) | 53.18 | 54.83 | 60.61 |
| Maximum-depth footprint IoU | 100% | 91.33% | 68.09% |
| Final-depth footprint IoU | 100% | 82.05% | 39.01% |
| Maximum-depth RMSE (m) | 0 | 0.228 | 0.768 |
| Final-depth RMSE (m) | 0 | 0.189 | 0.915 |

The [comparison maps](../assets/colima-coulomb-comparison.png) and [time series](../assets/colima-coulomb-time-series.png) come from a separate 5 m run with the same release and friction angles.

Known differences:

- Refining from 5 m to 2.5 m increases some spatial errors relative to the original's adaptive output.
- Neither engine comes to rest within 300 s, and the uniform grid keeps too much volume moving.

The [next steps](Titan2D-Coulomb-Parity.md#next-steps-towards-closer-native-agreement) address both.

To repeat the run, save the original Colima DEM as `dem/colimafinemini.tif`, then run from `backend/`:

```powershell
uv run titan3d run --config tests/colima_titan2d_method.yaml --dem ../dem/colimafinemini.tif --out tests/out_coulomb_parity/cli-5m-repeat
```

The scenario has a cylinder 30 m high with a radius of 55 m, 27° basal and 37° internal friction, a 5 m grid, 150 s and output every 1 s. The Examples page has it too.

### Original Titan2D engine

Run through titan3d, the original engine reproduces the reference Colima run exactly: footprint IoU is 100 %, and depth, momentum, geometry and volume do not differ in any cell of the 151 shared states (5,611 steps). See the [full check](Titan2D-Native-Engine.md#verification-against-the-frozen-colima-reference).

To repeat it, [install the engine](Installation.md#install-the-original-titan2d-engine-optional), then run from `backend/`:

```powershell
uv run titan3d run --config tests/colima_titan2d_native.yaml --dem ../dem/colimafinemini.tif --out tests/out_native_colima
```

### Experimental two-phase solver

titan3d's own two-phase (Pitman–Le) solver has **not** passed its comparison over the full 150 s of the Colima example, and work on it has stopped. Use the original engine for two-phase flow.

- With 10 m cells, five of six field criteria pass at 150 s. Maximum runout is 27 % off, against a limit of 10 %.
- With 5 m cells, all six pass up to 58 s on the uniform grid and 43 s on the adaptive mesh, where the runs were stopped.
- The equations lose hyperbolicity in some states, in the original as well.

## Comparison with LaharZ

With the settings of LaharZ 2.1.4, titan3d marks the same cells as the original program in all 368 lahars of 9 cases: 203 on small DEMs of Colima and Semeru, and 165 on DEMNAS tiles of Semeru. The energy cones, starting points, flow directions and streams are also the same.

By default, titan3d corrects how LaharZ fills the sections of diagonal channels, so its zones differ: on Semeru, the two share 78 to 91% of their ground. [Lahar zones](Laharz.md#differences-from-laharz-214) explains why, and lists the [other checks](Laharz.md#checks). No zone and no chance map has been compared with an observed lahar.

## Automated tests

| Test | Result |
|---|---|
| Pile on a gentle slope with static friction | Does not move |
| Moving slab on a plane | Matches the exact acceleration |
| Ritter dam break | Error falls as the grid is refined |
| Symmetric releases | Stay symmetric |
| Mass balance with outflow | In-domain plus outflow equals released volume, to 1e-9 |
| Numba against NumPy | Agree, in both orders, with piles and vents |
| Adaptive mesh, refined everywhere | Same result as the uniform grid |
| Curvature on a plane and in a channel | 0, and 1/R across the axis |
| Two-phase vent volume | Exact to 1e-12 |
| Titan2D method against [saved Titan2D results](../backend/tests/titan2d_reference/README.md) | Colima and Semeru, without Docker |
| Lahar streams, cones, starting points and zones against [saved LaharZ results](../backend/tests/laharz_reference/README.md) | The same cells on Colima and Semeru |
| Corrected lahar sections in a V-shaped valley | Within 5% of the exact width in every direction |
| Deposit of a run on the grid of a lahar | Volume within 1%, and no deposit counts twice |
| Scatter of the lahar equations | Gives the published factors of error, and the 95% and 99% ranges of a debris flow |
| Chance maps | 100% inside the zone and 0 outside without scatter; the same map on one or several threads |
| Lahar cross-sections | Match the exact V-shaped valley and the cells of the zone |
| Starting points from GeoPackage, GeoJSON and CSV | Correct positions; damaged and hostile files are refused |
| Titan2D's source and flux operators | Match independent calculations and the original's restart data |
| DEM stitching, CRS handling, coverage checks | Pass on synthetic tiles |
| Runs in the database (lifecycle, concurrency, recovery), YAML round trip | Pass on SQLite and MySQL |
| API from upload to download, with real worker processes | Pass on SQLite and MySQL |
| API versions, readiness, queue, trusted hosts, CORS, authentication | Pass |

## Run the tests

```bash
cd backend
uv run pytest
```

- **MySQL tests** need a disposable [test database](../deploy/README.md#mysql-integration-tests).
- **The real-terrain test** needs Semeru tiles in `dem/` and `TITAN3D_REAL_DEM=1`.
- **The LaharZ comparison on full Semeru tiles** also needs `TITAN3D_REAL_DEM=1`, and the results of the original program: set `TITAN3D_DEMNAS_DIR` to the folder of the tiles and run `uv run python tests/build_laharz_reference.py --demnas` once.

CI runs the suite with SQLite and MySQL 8.4 on every pull request to `main`. It also checks lint, formatting and types, checks that the committed API types are current, and builds the web app. For version 1.3.0, on 25 December 2026, 932 tests passed in CI and 8 were skipped, because they need the real Semeru tiles.

## Detailed reports

- [Titan2D method: Coulomb](Titan2D-Coulomb-Parity.md)
- [Titan2D method: vents, Voellmy, second order, adaptive mesh](Titan2D-Sources-Comparison.md)
- [Colima comparison of the earlier solver](Colima-Comparison.md) and [its adaptive mesh](AMR-Verification.md), both historical
