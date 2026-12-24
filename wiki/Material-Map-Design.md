# Material map (F4)

> Commit hashes, branches and pull requests named here belong to the history before 24 December 2026, which is not in
> this repository.

Status: **done.** 23 December 2026.
Replaces `docs/gis-dem-material-map.md` on the unmerged branch `origin/dev/gis-material-map-doc-v2`.

## What it is

A second raster beside the DEM. Each cell holds a whole number for the ground surface (lava, old PDC deposit,
river channel), and each number has its own bed friction angle φ_bed. Today one φ_bed applies everywhere.

## What the original Titan2D does

Read from the 4.2.0 source and checked with three 60 s runs of the Colima cylinder.

- **The cell's φ_bed is used twice:** in basal friction, and in the earth-pressure coefficient.
- **Each mesh cell takes the class at its centre,** from the raster pixel that contains it. Nothing is
  interpolated. Cells are sampled again when the mesh refines or coarsens.
- **Coulomb only.** Its two-phase and Voellmy models do not accept a map.
- **φ_int is one value for the whole run.**
- Classes run from 1 to N, all need an angle, and class 0 (no data) stops the program.
- The map must be a GRASS raster, even when the terrain is a GeoTIFF. Mounting the three GRASS files where the
  program looks for them works, so **our Docker engine can run it with our normal GeoTIFF terrain**.

| Run | φ_bed | Runout | Area deeper than 0.1 m |
|---|---|---|---|
| No map | 27° | 2,094 m | 1.96 km² |
| Map, all classes equal | 27° / 27° / 27° | 2,094 m, identical maximum depth and statistics | 1.96 km² |
| Map, three elevation bands | 27° above 2,900 m, 35° to 2,500 m, 20° below | 1,865 m | 1.71 km² |

The third run is the reference for our own calculation; the results are under [Checks](#checks).

## Design

### Scenario

```yaml
material:
  phi_bed_deg: 27          # where the map has no class, or a class not listed below
  bed_classes:
    - {code: 1, name: Lava, phi_bed_deg: 27}
    - {code: 2, name: Block field, phi_bed_deg: 35}
    - {code: 3, name: Old PDC deposit, phi_bed_deg: 20}
```

- `bed_classes` is empty by default: no map is used and results stay bit-identical.
- Codes are 1–100 and unique. Every φ_bed must be at most φ_int, as for the single value.
- Rejected with a clear message for Voellmy, two-phase, or a DEM without a map.

### Uploading

- One map per DEM: `PUT /api/v1/dems/{id}/material`, one GeoTIFF with whole numbers, and `DELETE` to remove it.
- It may have another CRS or pixel size. It is resampled once, with nearest neighbour, onto the DEM's own pixels
  and stored beside the mosaic. Every engine then reads the same raster.
- The reply lists the codes, how much of the DEM each covers, and how much has no class.
- Details are kept in the DEM's existing `info` record, so the database needs no migration.
- A map cannot be replaced or deleted while a saved run uses it, the same rule as for DEMs. Runs record its SHA-256.
- Command line: `titan3d run scenario.yaml --dem dem.tif --material map.tif`.

### Calculation

- `Grid` gains the class of each cell; the solver turns it into φ_bed per cell.
- Titan2D method, uniform and adaptive: friction and pressure use the cell's angle, in both orders, and in all
  three stopping rules. The adaptive mesh samples the map at the centre of each cell size.
- NumPy and Numba versions both change. A run without a map keeps a single value and should not become slower.
- Original engine: `native_titan2d.py` writes the GRASS files and mounts them read-only. Pixels without a class
  become one extra class with `phi_bed_deg`, because the original stops on class 0.

### App

- **Setup, Material:** upload or remove the map. A table shows each code, a name, its φ_bed and its share of the DEM.
- **Terrain view:** a "Classes" button colours the ground by class, with a legend.
- **Results:** the caption and run details list the classes, so a map is never hidden behind a single φ_bed.

## Checks

1. Colima bands: 99.4 % overlap with the original on its own saved mesh, as for the other first-order Coulomb
   cases. On our own grids 90 % (10 m), 93 % (5 m) and 94 % (adaptive 5 m); see
   [the comparison](Titan2D-Sources-Comparison.md).
2. All classes equal to `phi_bed_deg` gives exactly the result without a map.
3. A slope split into two classes: material stays on the rough half and slides on the smooth half (with
   static friction).
4. Codes survive reprojection unchanged; north stays up; no-data becomes "no class".
5. NumPy equals Numba; runs without a map are bit-identical to those before this change, and
   take the same time.

## Not included

- **Two-phase and Voellmy with a map.** Titan2D has neither, so there is no reference. Possible later under C1.
- **φ_int per class,** for the same reason.
- **Polygon uploads** (GeoPackage, shapefile, GeoJSON). Decided on 23 December 2026: GeoTIFF only.

## Example

**Examples → Coulomb with a material map** downloads the Colima terrain, a map and a scenario, and opens them in Setup.
On the command line, `titan3d example colima` saves the same files in a new folder and prints the command to run them.

**The example map is made up.** Its classes are elevation bands, not geology, and the angles come from Titan2D's own
laboratory-ramp example. Use it to learn the feature, not to assess hazard.

## Making a map

See the guide: [How to build a material map](Material-Map.md).
