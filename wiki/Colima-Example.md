# Colima example

See [Terminology](Terminology.md) for AMR, numerical order, cylinder versus
paraboloid releases and the distinction between DEM and solver resolution.

Open **Examples** in the application (`#/examples`). Choose a material model
and solver engine separately, then select a registered terrain with the matching
Colima grid or upload the linked upstream GeoTIFF. Open Setup.
The server can also download the terrain itself: choose **Download the Colima example**.
Review the terrain and parameters there before running. Setup's **Save** button
exports the full scenario YAML with the registered local DEM identifier.

Source revision: `b86f17412fe4dd180c2125eabd85bf6554328a79` in
[TITAN2D/titan2d](https://github.com/TITAN2D/titan2d/tree/b86f17412fe4dd180c2125eabd85bf6554328a79/share/titan2d_examples).
Parameters come from `colimafinemini/Coulomb_GeoTIFF/input.py` and
`colimafinemini/Voellmy_Salm/input.py`; terrain is `dem/colimafinemini.geotiff`.
Downloads and terrain uploads remain local; DEM files are not committed.

**Coulomb with a material map** adds a [material map](Material-Map-Design.md#example) to the Coulomb case, on a 10 m grid for
60 s. The map is made up: elevation bands, not geology. `titan3d example colima` saves the same files for the
command line. Maintainers build the package with `backend/scripts/build_colima_example.py`.

The raster is EPSG:32613, 900 × 900 cells, with 5 m pixels and bounds
(641500, 2154500, 646000, 2159000) m. The release centre (644956, 2157970) m
converts to (-103.61857604070536, 19.511146722180904) degrees using rasterio.

The release is the upstream cylinder: height 30 m, radius 55 m, volume
π × 55² × 30 m³. Edge cells are filled in proportion to the covered area.
Coulomb uses basal/internal friction 27°/37°; Voellmy uses μ=0.35, ξ=120 m/s².
The adaptation uses the full DEM domain, a 5 m uniform grid, 150 s duration and
1 s output. These replace upstream AMR, first-order
numerics and iteration limits (5000 Coulomb / 30000 Voellmy). Upstream Voellmy
outputs every 100 s. Curvature is on. Earth pressure is
Savage–Hutter with Coulomb and hydrostatic with Voellmy, as in Titan2D.

This example is an adaptation; matching parameters does not establish numerical
equivalence to Titan2D or field validation.

An executed [Titan2D/titan3d comparison](Colima-Comparison.md) of the earlier,
since removed solver uses matched
cylinder geometry, shared 0–150 s outputs, and three titan3d resolutions. It
includes depth/difference maps and speed/runout/volume curves, and reports the
failed footprint similarity criterion rather than claiming solver equivalence.

## Titan2D method example

Select **Coulomb** and the **Titan2D method** solver engine for the original 30 m cylinder, full
4.5 × 4.5 km DEM domain, 5 m uniform grid, 150 s duration and 1 s outputs.
It uses the documented Titan2D 4.2.0 first-order Coulomb
corrector, including projected gravity, reference pressure, internal shear,
directional curvature, HLL and scaled wet/dry thresholds. The
Voellmy example can use the same engine.

The same scenario is available in
[`backend/tests/colima_titan2d_method.yaml`](../backend/tests/colima_titan2d_method.yaml).
With the original GeoTIFF at `dem/colimafinemini.tif`, run from `backend/`:

```powershell
uv run titan3d run --config tests/colima_titan2d_method.yaml --dem ../dem/colimafinemini.tif --out tests/out_coulomb_parity/cli-5m-repeat
```

The [verification report](Titan2D-Coulomb-Parity.md) gives numerical results,
reference source traceability, and remaining uniform-mesh and late-time
motion differences. The native Titan2D adaptive mesh is a separate discretization.

## Original Titan2D engine example

Select **Coulomb** and the **Original Titan2D 4.2.0** solver engine to execute the original binary on
the original adaptive mesh, using the same full DEM region, 30 m cylinder,
27°/37° material angles, 16 cells across the pile axis and 150 s duration.
The 5 m setting is the output raster spacing. Follow the
[native runtime installation and verification](Titan2D-Native-Engine.md).
The integrated Colima replay reproduced all 151 shared native cell states
and all 5,611 steps, with 100% maximum and final footprint IoU.

## Two-phase Pitman–Le example

Select **Pitman–Le** in Examples. The **Original Titan2D 4.2.0** engine is preselected
([installation](Installation.md#install-the-original-titan2d-engine-optional)); it took about an hour for 150 s
on our laptop. The experimental Python solver is the other choice. This uses the native GRASS `colimacoarse`
dataset, which covers 18.68 × 18.72 km at 20 m spacing (EPSG:32613). The
official [Titan2D 4.2.0 input](https://github.com/TITAN2D/titan2d/blob/v4.2.0/share/titan2d_examples/colimafinemini/TwoPhases_Pitman_Le/input.py)
specifies a paraboloid with peak thickness 30 m and radius 55 m, centre
(644956, 2157970) m, 70% solid, and friction angles 27° basal/37° internal.
The material densities are 2700/1200 kg/m³, viscosity 0.1 Pa s, diameter
5 mm, gravity 9.8 m/s², length scale 4000 m and height scale about 52.24 m.
The preset uses 150 s simulation time and 1 s outputs. With the Python solver it
uses experimental AMR with a 20 m finest spacing. For a short experimental trial, edit the
duration in Setup to 15 s. The original 150 s duration is retained for
full Colima comparisons.

Download the pinned [source archive](https://github.com/TITAN2D/titan2d/archive/refs/tags/v4.2.0.zip)
and extract it locally. From `backend/`, convert the original raster using
the helper (replace the archive extraction path as appropriate):

```powershell
uv run python tests/pitman_le_terrain.py 'tests/out_pitman_le/toolchain/titan2d-4.2.0/share/titan2d_examples/dem/colimacoarse/PERMANENT' tests/out_pitman_le/colimacoarse.tif
```

Upload the resulting `colimacoarse.tif` in Examples. The same DEM and source
configuration are used in the [numerical verification](Pitman-Le-Verification.md).
The reference scaling reproduces Titan2D's code convention, using native
terrain geometry, signed normal stress and the shared-face CFL. The app
displays complex-characteristic diagnostics. The experimental feature has
passed software and short Colima comparisons. Full-duration refined runout
and mesh acceptance remain deferred; see the numerical verification report.
