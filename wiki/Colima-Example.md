# Colima example

Colima volcano, Mexico, is the test case of Titan2D and of titan3d. The Examples page offers it with four choices: Coulomb friction, Coulomb with a material map, Voellmy, and two-phase flow.

1. Open **Examples** (`#/examples`).
2. Choose the material model and the engine.
3. Choose **Download the Colima example**, or select a terrain that you uploaded earlier and that has the same grid.
4. Open Setup, check the terrain and the parameters, then run. **Save** exports the scenario as YAML.

On the command line, `titan3d example colima` saves the terrain, a material map and a scenario in a new folder.

The example adapts Titan2D's own input. It shows how to use titan3d; it does not prove that the two programs agree, and it does not validate either against a real flow. For the comparison, see [Verification](Verification.md).

## Terrain and release

| | |
|---|---|
| Raster | EPSG:32613, 900 × 900 cells of 5 m, bounds (641500, 2154500, 646000, 2159000) m |
| Release centre | (644956, 2157970) m, or (-103.61857604070536, 19.511146722180904)° |
| Release | Cylinder 30 m high, radius 55 m: π × 55² × 30 m³. Edge cells are filled in proportion to the area covered |

Source: revision `b86f17412fe4dd180c2125eabd85bf6554328a79` of [TITAN2D/titan2d](https://github.com/TITAN2D/titan2d/tree/b86f17412fe4dd180c2125eabd85bf6554328a79/share/titan2d_examples). The parameters come from `colimafinemini/Coulomb_GeoTIFF/input.py` and `colimafinemini/Voellmy_Salm/input.py`, the terrain from `dem/colimafinemini.geotiff`. Git ignores downloaded and uploaded terrain.

## Single-phase scenarios

| | Coulomb | Voellmy |
|---|---|---|
| Friction | φ<sub>bed</sub> 27°, φ<sub>int</sub> 37° | μ = 0.35, ξ = 120 m/s² |
| Earth pressure | Savage–Hutter | Hydrostatic |
| Curvature | On | On |

Both use the whole DEM, a uniform 5 m grid, 150 s and output every 1 s. The original inputs use an adaptive mesh, first order and a limit on iterations (5000 for Coulomb, 30000 for Voellmy); the Voellmy input writes output every 100 s.

**Coulomb with a material map** adds a [material map](Material-Map-Design.md#example), on a 10 m grid for 60 s. The map is made up: it shows elevation bands, not geology. Maintainers build the package with `backend/scripts/build_colima_example.py`.

### With the Titan2D method

This is the default engine. The Coulomb scenario is also in [`backend/tests/colima_titan2d_method.yaml`](../backend/tests/colima_titan2d_method.yaml). With the original GeoTIFF at `dem/colimafinemini.tif`, run from `backend/`:

```powershell
uv run titan3d run --config tests/colima_titan2d_method.yaml --dem ../dem/colimafinemini.tif --out tests/out_coulomb_parity/cli-5m-repeat
```

The [Coulomb verification](Titan2D-Coulomb-Parity.md) reports the results and the remaining differences.

### With the original Titan2D engine

Select **Coulomb** and **Original Titan2D 4.2.0**. The run uses the same terrain, release and friction, on the original adaptive mesh with 16 cells across the pile. Here 5 m is the spacing of the output raster.

First [install the engine](Installation.md#install-the-original-titan2d-engine-optional). The [engine page](Titan2D-Native-Engine.md) shows that titan3d reproduces all 151 states of a direct Titan2D run.

## Two-phase Pitman–Le example

Select **Pitman–Le**. Examples preselects the original engine, which took about an hour for 150 s on our laptop. The other choice is the experimental Python solver, on an adaptive mesh with 20 m finest cells. For a short trial, set the duration to 15 s in Setup.

| | |
|---|---|
| Terrain | GRASS dataset `colimacoarse`: 18.68 × 18.72 km, 20 m, EPSG:32613 |
| Release | Paraboloid 30 m high, radius 55 m, centre (644956, 2157970) m, 70% solid |
| Friction | 27° basal, 37° internal |
| Densities | 2700 kg/m³ solid, 1200 kg/m³ fluid |
| Viscosity, grain diameter | 0.1 Pa s, 5 mm |
| Gravity | 9.8 m/s² |
| Scales | Length 4000 m, height about 52.24 m |
| Time | 150 s, output every 1 s |

The values come from the official [Titan2D 4.2.0 input](https://github.com/TITAN2D/titan2d/blob/v4.2.0/share/titan2d_examples/colimafinemini/TwoPhases_Pitman_Le/input.py).

To make the terrain, download and extract the [source archive](https://github.com/TITAN2D/titan2d/archive/refs/tags/v4.2.0.zip). Then convert the raster from `backend/`, with the path of your copy:

```powershell
uv run python tests/pitman_le_terrain.py 'tests/out_pitman_le/toolchain/titan2d-4.2.0/share/titan2d_examples/dem/colimacoarse/PERMANENT' tests/out_pitman_le/colimacoarse.tif
```

Upload `colimacoarse.tif` in Examples.

The Python solver follows Titan2D's scaling, terrain geometry and signed normal stress, and the app reports where its equations lose hyperbolicity. It passes the software checks and the short Colima comparisons. Its runout and adaptive mesh are unverified over the full 150 s; read the [verification](Verification.md#experimental-two-phase-solver) before you use its results.
