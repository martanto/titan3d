# How to build a material map

A material map gives each surface type its own basal friction angle φ<sub>bed</sub>: for example, one for a river
channel and another for rough lava. It works with Coulomb friction in single-phase flow. This guide starts from
nothing and needs no GIS software.

**Do you need one?** Often not. A map adds detail, not accuracy, unless its angles are calibrated against past
flows. Start with one calibrated φ<sub>bed</sub>. Add a map when a single angle can't match, for example, both the
runout in a channel and the spread outside it.

To see a finished example first, open **Examples → Coulomb with a material map**. That map is made up.

## 1. Choose the classes

Use **two to five** classes, by how strongly the surface slows a flow, not by rock name or age. Every class adds an
angle that you must calibrate.

| Code | Example class | Where to find it |
|---|---|---|
| 1 | Vegetated or rough slope | Satellite image, land cover |
| 2 | Active channel | Satellite image, hillshade |
| 3 | Fresh, smooth deposit | Outline of the last eruption's deposits |
| 4 | Blocky lava | Geological map, satellite image |

Codes are whole numbers from 1 to 100. Places without a class use the normal φ<sub>bed</sub>, so you only need to map
the places that differ.

## 2. Make the GeoTIFF

### Option A: draw it in the browser

1. Open [geojson.io](https://geojson.io), search for the volcano, and choose **Standard Satellite** under Layers.
   This is a public website: don't use it for confidential outlines.
2. Draw a polygon for each area. If polygons overlap, the **last one in the list wins**. So draw the large areas first,
   then the channels on top.
3. In the **JSON** tab, give every polygon its code. Change `"properties": {}` to:

   ```json
   "properties": { "code": 2 }
   ```

   Write the number **without quotes**. The Table tab saves new values as text, which the next step can't read.
4. Choose **Export → GeoJSON** and save the file as `classes.geojson`.
5. Convert it. `rio` comes with the source code; run it from the `backend/` folder:

   ```bash
   uv run rio rasterize classes.geojson material.tif --property code --res 0.0001
   ```

`--res 0.0001` is the pixel size in degrees, about 11 m. For narrow channels use `0.00005`.

**Outlines from GIS software:** export them as GeoJSON in longitude/latitude (EPSG:4326), with a whole-number field
`code`, then run step 5. Exports from QGIS and ArcGIS are untested.

### Option B: use a land-cover map

[ESA WorldCover](https://esa-worldcover.org) is a free 10 m map of the whole world. Download the tile for your volcano and
upload it unchanged; you don't need to crop it. Semeru is in tile
[`S09E111`](https://esa-worldcover.s3.eu-central-1.amazonaws.com/v200/2021/map/ESA_WorldCover_10m_2021_v200_S09E111_Map.tif)
(60 MB). Its codes are:

| Code | Class | Code | Class |
|---|---|---|---|
| 10 | Trees | 70 | Snow and ice |
| 20 | Shrubs | 80 | Permanent water |
| 30 | Grass | 90 | Wetland |
| 40 | Crops | 95 | Mangroves |
| 50 | Built-up | 100 | Moss and lichen |
| 60 | Bare or sparse vegetation | | |

- Give classes that behave alike the same angle, such as grass and crops.
- It shows **what covers the ground in 2021**, not lava, deposits or channels. On our Semeru terrain, 80 % is trees
  and only 1 % is bare.
- Credit: © ESA WorldCover project / Contains modified Copernicus Sentinel data (2021) processed by ESA WorldCover
  consortium. Licence: CC BY 4.0.

## 3. Upload and check it

1. In **Setup**, choose the terrain, then **Material → Upload map**.
2. The **Classes** view opens. Check that channels lie in the valleys and that nothing is shifted or mirrored.
3. Check the area of each class in the table, then give each one a name and an angle.

On the command line, add `--material material.tif` to `titan3d run`, and list the classes in the scenario:

```yaml
material:
  phi_bed_deg: 20        # where the map has no class
  phi_int_deg: 30
  bed_classes:
    - {code: 1, name: Vegetated slope, phi_bed_deg: 25}
    - {code: 2, name: Active channel, phi_bed_deg: 13}
```

These angles only show the format. Don't use them for a real volcano.

**Size matters:** each calculation cell takes the class at its centre. A channel narrower than the cell size can be
broken up or missed, however detailed the map is.

## 4. Calibrate the angles

No reliable table of angles for surface types exists. The best angle depends on the flow and the terrain data as much
as on the surface. For the 2005 block-and-ash flow in Colima's La Arena ravine, Titan2D studies with one angle found:

| Terrain resolution | Best φ<sub>bed</sub> |
|---|---|
| 5 m | 12° |
| 10 m | 13° |
| 30 m | 16° |

In the 10 m case, 25° made the runout 49 % too short. So an angle from another volcano, or from another DEM, is only a
starting point.

1. Choose a past flow with a known volume, source and mapped deposit.
2. **Without the map**, run five or so values of φ<sub>bed</sub>. Keep the one that best matches the runout and the
   flooded area.
3. Switch the map on with that angle in every class. The result must not change.
4. Change **one class at a time**, starting with the one that covers most of the flow path. Keep a change only if it
   improves the match.
5. Test the result on a **second flow** that you did not use for calibration. If the map does no better than the single
   angle there, use the single angle.
6. Write down the DEM, the cell size and the flow volume with the angles. Calibrate again if any of them changes much.

Every class angle must be at most φ<sub>int</sub>.

## If something goes wrong

| Message or problem | What to do |
|---|---|
| `data type 'str…' not understood` from `rio` | A code is in quotes. Change `"2"` to `2` in the GeoJSON |
| "Material map codes must be whole numbers from 1 to 100" | The file is not a class map, or uses other codes. Colour images and elevation models don't work |
| "The material map has no CRS" | The GeoTIFF doesn't say where it is. Export it again with a CRS |
| "The material map has no classes inside the DEM" | The map covers another area. Check the location and the CRS |
| The map can't be replaced or removed | A saved run uses it. Delete that run, or upload the terrain again |

## Sources

- Neglia, F., Sulpizio, R., Dioguardi, F., Capra, L., Sarocchi, D.: *Shallow-water models for volcanic granular flows:
  a review of strengths and weaknesses of TITAN2D and FLO2D numerical codes*.
  [Manuscript](https://nora.nerc.ac.uk/id/eprint/529620/1/Manuscript_ND.pdf). The 12° value is from Sulpizio et al.
  (2010), as cited there.
- Charbonnier, S. J., Gertisser, R. (2009): Titan2D with varying bed friction for the 2006 Merapi flows.
  *Bulletin of Volcanology* 71, 953–959. [doi:10.1007/s00445-009-0299-1](https://doi.org/10.1007/s00445-009-0299-1)
- Zanaga, D., et al. (2022): ESA WorldCover 10 m 2021 v200.
  [doi:10.5281/zenodo.7254221](https://doi.org/10.5281/zenodo.7254221)

How the solver uses the map: [design and checks](Material-Map-Design.md).
