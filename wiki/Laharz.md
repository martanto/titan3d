# Lahar zones

titan3d maps the ground that lahars of given volumes can cover. It uses the method of LAHARZ (Schilling, 1998 [[2](#references)]), rewritten from the program [LaharZ 2.1.4](https://github.com/Keith1815/laharz) by Keith Blair [[1](#references)]. It needs only a DEM. A Titan3D run is optional: its deposit can feed the lahars, and both results can share one map.

> **The result is an area.** It has no depth, speed or arrival time, and it is not an official hazard map. The zones have not been compared with a real lahar.

- [Use it](#use-it)
- [Method](#method)
- [Coefficients](#coefficients)
- [Settings](#settings)
- [Chance maps](#chance-maps)
- [Cross-sections](#cross-sections)
- [Differences from LaharZ 2.1.4](#differences-from-laharz-214)
- [Combine with Titan3D](#combine-with-titan3d)
- [Limits](#limits)
- [Checks](#checks)
- [References](#references)

## Use it

| From | See |
|---|---|
| The web app | [Lahar tab](User-Guide.md#lahar) and [lahar results](User-Guide.md#lahar-results) |
| The command line | [`titan3d lahar run`](CLI-Reference.md#titan3d-lahar-run) |
| Another program | [Lahars](API-Reference.md#lahars) in the API |
| Python | `titan3d.laharz`, which takes arrays and needs only NumPy and Numba; see [Backend](Backend.md#laharz-lahar-zones) |

## Method

1. **Streams.** titan3d fills the pits of the DEM, finds where the water of each cell goes, and counts the cells upstream. A cell with more than 1,000 cells upstream is a stream.
2. **Starting points.** Lahars start in one of three places:
   - where a stream leaves an **energy cone**. The cone falls from the summit with the slope H/L, the drop height over the distance. Ground below the cone is the proximal hazard zone, and lahars start at its edge;
   - at **your own points**, each moved to the nearest stream;
   - where a stream leaves the **deposit** of a [Titan3D run](#combine-with-titan3d).
3. **Zones.** For a volume *V*, the lahar follows the stream from its starting point. At each cell it fills cross-sections of the valley until the section reaches the area *A*. It stops when the ground it has covered reaches the area *B*, or earlier at the sea or the edge of the DEM:

   - section *A* = c1 · *V*<sup>2/3</sup>
   - covered area *B* = c2 · *V*<sup>2/3</sup>

At each cell, titan3d fills three of the four lines through it (north–south, west–east and the two diagonals) and leaves out the line along the stream. Each covered cell counts once.

## Coefficients

The two coefficients come from regressions of observed flows. The flow type sets them:

| Flow type | c1 | c2 | Source |
|---|---:|---:|---|
| Lahar | 0.05 | 200 | Iverson et al., 1998 [[3](#references)] |
| Debris flow | 0.1 | 20 | Griswold and Iverson, 2008 [[4](#references)]: debris flows that are not volcanic |
| Pyroclastic flow | 0.05 | 35 | Widiwijayanti et al., 2009 [[5](#references)]: block-and-ash flows |

They give these limits:

| Volume | Lahar: section, area | Debris flow | Pyroclastic flow |
|---|---|---|---|
| 100,000 m³ | 108 m², 0.43 km² | 215 m², 0.043 km² | 108 m², 0.075 km² |
| 1 million m³ | 500 m², 2.0 km² | 1,000 m², 0.20 km² | 500 m², 0.35 km² |
| 10 million m³ | 2,321 m², 9.3 km² | 4,642 m², 0.93 km² | 2,321 m², 1.6 km² |

**The pyroclastic values give the smallest zones of their source.** Its authors give a range, c1 = 0.05 to 0.1 and c2 = 35 to 40, and LaharZ uses the lower end of both. For the upper end, choose the custom flow type with 0.1 and 40.

**Stay within the volumes behind each regression.** The lahars had about 10<sup>5</sup> to 10<sup>10</sup> m³ and the debris flows 10<sup>1</sup> to 10<sup>7</sup> m³ [[4](#references)]. A lahar smaller than 100,000 m³ lies outside its range, and titan3d warns about it.

**The scatter is large.** For a debris flow of 100,000 m³, the equation gives 43,000 m², but the 99% prediction interval runs from 6,000 to 300,000 m² [[4](#references)]. For block-and-ash flows, the uncertainty is a factor of two or more [[5](#references)]. Run several volumes and read the nested zones as a range, not as exact limits. For lahars and debris flows, a [chance map](#chance-maps) shows this scatter.

## Settings

| Setting | Default | What it does |
|---|---|---|
| Cell size | That of the DEM, at least 2.5 m | Larger cells lose channels |
| Slope H/L | 0.2 | A smaller value gives a wider cone. Proximal zones usually have 0.1 to 0.3 [[2](#references)] |
| Stream threshold | 1,000 cells | A lower threshold gives more streams and starting points. It counts cells, so the same number is a smaller area on a finer grid: 0.23 km² with 15 m cells, 0.07 km² with 8.27 m cells |
| Snap distance | 100 m | How far your own points may move to a stream |
| Volumes | 0.1, 1 and 10 million m³ | One to six |
| Diagonal sections | `corrected` | See [below](#differences-from-laharz-214) |
| Water runs to | `laharz`: lowest neighbour | See [below](#differences-from-laharz-214) |
| Sea level | 0 m | Lahars stop at ground of this height or lower |
| Level step | 1 m | How far the level rises at each step while a section fills |
| Uncertainty | Off | Also makes [chance maps](#chance-maps), from 200 lahars per point and volume |

The [API Reference](API-Reference.md#lahar-fields) has every field with its limits.

## Chance maps

A zone is one outline for each volume, but observed lahars of one volume differ widely. A chance map shows how that scatter spreads over the ground. The option is off by default; LaharZ 2.1.4 does not have it.

**The map gives the chance that a lahar of this volume covers a place, if one starts at the point.** It does not say how likely a lahar is.

titan3d runs each lahar 200 times (50 to 1,000), each time with other limits for the section and the covered area. The chance of a cell is the share of these lahars that cover it. Each volume has its own map. Where lahars from several points reach the same ground, the map shows the largest chance of any one point. The same settings always give the same map, and the zones stay as they are without the option.

The scatter comes from the regressions of Griswold and Iverson [[4](#references)]. About two of three observed flows lie between the expected value divided by the factor of error and the expected value multiplied by it:

| Flow type | Section | Covered area |
|---|---:|---:|
| Lahar | × 2.2 | × 1.9 |
| Debris flow | × 2.8 | × 2.1 |
| Pyroclastic flow, custom | your own | your own |

We found no published factors for the pyroclastic coefficients, so titan3d asks for yours.

- **Section and covered area scatter independently.** This is an assumption. The 24 debris flows in the report's appendix that have both areas show no clear link (r = −0.26, 95% range −0.60 to 0.16). We found no such data for lahars.
- **Only the scatter of the two equations counts.** The volume, the DEM, the starting points and the path of the lahar stay fixed, so the real uncertainty is larger.
- **The edge of the terrain lowers the chance near it.** Large samples run further than the zone, so they need a larger area. titan3d warns when the edge cuts samples off; beyond it, the chance is unknown.

For 270 starting points and 3 volumes on Semeru, titan3d runs 162,000 lahars in 94 s on 18 threads. Chance maps need up to 1 GB of memory on top of that for the zones.

## Cross-sections

A cross-section shows the valley at one place on a lahar's channel: the ground along the three lines that LaharZ fills there, and the level, width and section area of each volume. It uses the same calculation as the zones.

**The level only sets the width of the zone. It is not a forecast of the flow depth.** titan3d raises it in steps until the section below it reaches the limit *A*.

With `diagonal: laharz`, there is no line across a channel that runs diagonally, because the original fills the one along it. Lahars calculated before 1.3.0 did not keep their channels; run them again to see their cross-sections.

## Differences from LaharZ 2.1.4

titan3d contains no part of the LaharZ window, and needs neither QGIS nor ParaView. With the settings *As in LaharZ 2.1.4* (`diagonal: laharz`, `flow_directions: laharz`), it marks [the same cells](#checks) as the original. The differences are:

- **Diagonal sections are corrected by default.** Where a channel runs diagonally, LaharZ fills the section along the valley and leaves out the one across it. It also counts a diagonal cell as one cell wide instead of √2. `corrected` fixes both. In a V-shaped test valley with an exact flow width of 96 m, LaharZ gives 103 m on a straight channel and 85 m on a diagonal one; `corrected` gives 97 to 98 m on both. On Semeru, the zones of the two settings share 78 to 91% of their ground.
- **The steepest slope is an option.** LaharZ sends water to the lowest neighbour. `steepest` divides the drop to a diagonal neighbour by √2, as standard D8 does [[8](#references)]. On Semeru, lahars from the same points overlap by 72 to 96% between the two.
- **titan3d finds the streams itself.** LaharZ uses RichDEM [[6](#references)]. titan3d has its own code for the same methods [[7](#references), [8](#references)] and gives the same streams.
- **Incomplete lahars are marked.** Each lahar says why it stopped, and whether the edge of the DEM cut off part of its width. A gap in the DEM counts as an edge.
- **Chance maps and cross-sections are new.** LaharZ gives neither.

## Combine with Titan3D

### The deposit feeds the lahar

Rain can turn a fresh deposit into lahars. titan3d takes the last saved state of a completed run as the deposit.

- **Starting points** lie where streams leave the ground that the flow covered (deeper than 0.1 m). A stream that meets the flow again further down starts a lahar only at its last exit, so no deposit counts twice.
- **Volume** = deposit upstream of the point × share × bulking factor. The share is the part of the deposit that the lahar takes along. The bulking factor adds water and eroded ground.
- **Terrain.** The deposit can be laid on the DEM before the search for streams, which it can then block or turn into another valley.

**The default shares (10, 25 and 50%), the bulking factor (1.0) and the smallest lahar (10,000 m³) are examples, not measured values.** Replace them with values for your volcano. The default smallest lahar is also below the [range of the regression](#coefficients).

The run can use another DEM of the same area. titan3d refuses a deposit whose volume changes by more than 1% on the grid of the lahar. The lahar keeps a copy of the deposit, so you can delete the run later.

**Check that the flow has stopped.** titan3d warns when more than 1% of the volume still moves faster than 0.1 m/s, because the last state is then not yet a deposit. Use a longer run, or a [stopping rule](Titan2D.md#parameters).

### One map

A lahar can be shown with any completed Titan3D run whose flow reaches its area, also one that does not feed it. The map separates ground that only the flow, only the lahar or both cover.

- **The two areas come from different methods.** Titan3D simulates the flow; LaharZ gives only the ground that a volume can cover. Read them side by side, not as one hazard zone.
- **A small overlap is normal.** Lahars start where streams leave the flow or the cone. Ground that only the flow covers is therefore not safe from lahars.

### Example: Semeru

A collapse of 8.48 million m³ from the summit, simulated for 600 s with 20 m cells, feeds lahars on an area of 30 × 30 km with 8.27 m cells. It gives 8 starting points and 22 lahars; 98% of the deposit drains through the points.

| Share of the deposit | All lahars together | Flow only | Lahar only | Both |
|---|---:|---:|---:|---:|
| 10% | 0.82 million m³ | 12.80 km² | 3.03 km² | 0.007 km² |
| 25% | 2.06 million m³ | 12.80 km² | 5.44 km² | 0.012 km² |
| 50% | 4.14 million m³ | 12.79 km² | 7.93 km² | 0.018 km² |

This example shows how the link works. It is not a scenario for Semeru: the collapse and the shares are not calibrated, 19% of the volume was still faster than 0.1 m/s at 600 s, and one lahar reaches the edge of the terrain.

## Limits

- **Areas only.** For depth, speed or arrival time, use a flow model.
- **Not validated.** titan3d reproduces LaharZ, but no zone has been compared with an observed lahar. Before you use the zones of a volcano, compare them with a mapped lahar there. The same holds for the chance maps.
- **The volume is your assumption.** The method does not say how large a lahar will be, or how likely.
- **The ground inside the cone or the flow is not safe.** Lahars pass through it too, but the zones start at its edge.
- **The DEM decides.** The lahar follows the channels of the DEM. A bridge, a new deposit or a deeper channel since the survey changes its path. A lahar does not split, and it does not erode.
- **Small volumes need small cells.** titan3d warns when a section fills fewer than 3 cells, because the grid then sets the width. For a lahar with 1 m level steps, this happens below about 11,000 m³ with 8.27 m cells, 27,000 m³ with 15 m and 76,000 m³ with 30 m.
- **Flat ground gives spikes.** Beyond the mouth of a valley, sections reach far along the grid directions. Griswold and Iverson [[4](#references)] report the same in LAHARZ.
- **The edge of the DEM cuts zones off.** Use a larger area when titan3d warns about it.

A run can have at most 500 starting points. The server accepts 25 million cells by default (`TITAN3D_MAX_LAHAR_CELLS`), which need about 1.6 GB of memory without chance maps; the command line has no limit.

## Checks

The test suite compares titan3d with saved results of the original program, which `backend/tests/run_original_laharz.py` runs without its window. [The saved files](../backend/tests/laharz_reference/README.md) are part of the repository, except those of the full Semeru tiles.

| Check | Result |
|---|---|
| Zones, cones and starting points, 9 cases on Colima and Semeru | The same cells in all 368 lahars: 203 on small DEMs, 165 on full DEMNAS tiles |
| Flow directions and streams against RichDEM, on Colima, Semeru and the DEMNAS tiles | The same cells |
| Corrected sections in a V-shaped valley | Within 5% of the exact width in every direction |
| Water on a filled DEM | Reaches the border from every cell, without loops |
| Scatter of a debris flow of 100,000 m³ | The published 95% and 99% ranges |
| Chance map without scatter | 100% inside the zone, 0 outside |
| Deposit on another grid | Volume within 1%; 0.0002% for Semeru, from 20 m to 8.27 m cells |

These checks compare one program with another. On Semeru, the author of titan3d judged by eye that the streams follow the rivers and that the widths and lengths are plausible. No outline or volume of a real Semeru lahar was available.

## References

**Software**

1. Blair, K. (2024). *LaharZ*, version 2.1.4 [software]. Apache License 2.0. https://github.com/Keith1815/laharz, commit [`d98533e`](https://github.com/Keith1815/laharz/tree/d98533e64f12e36d0d2c9871f371c7fb24316a58). titan3d changed the code; its [notice and licence](../backend/LICENSE-LAHARZ.txt) are included.

**Method and coefficients**

2. Schilling, S. P. (1998). *LAHARZ: GIS programs for automated mapping of lahar-inundation hazard zones*. U.S. Geological Survey Open-File Report 98-638. https://doi.org/10.3133/ofr98638
3. Iverson, R. M., Schilling, S. P., & Vallance, J. W. (1998). Objective delineation of lahar-inundation hazard zones. *Geological Society of America Bulletin*, 110(8), 972–984. [doi:10.1130/0016-7606(1998)110<0972:ODOLIH>2.3.CO;2](https://doi.org/10.1130/0016-7606%281998%29110%3C0972:ODOLIH%3E2.3.CO;2)
4. Griswold, J. P., & Iverson, R. M. (2008). *Mobility statistics and automated hazard mapping for debris flows and rock avalanches* (ver. 1.1, April 2014). U.S. Geological Survey Scientific Investigations Report 2007-5276. https://doi.org/10.3133/sir20075276
5. Widiwijayanti, C., Voight, B., Hidayat, D., & Schilling, S. P. (2009). Objective rapid delineation of areas at risk from block-and-ash pyroclastic flows and surges. *Bulletin of Volcanology*, 71, 687–703. https://doi.org/10.1007/s00445-008-0254-6

**Terrain**

6. Barnes, R. (2016). *RichDEM: Terrain Analysis Software* [software]. https://github.com/r-barnes/richdem
7. Barnes, R., Lehman, C., & Mulla, D. (2014). Priority-flood: An optimal depression-filling and watershed-labeling algorithm for digital elevation models. *Computers & Geosciences*, 62, 117–127. https://doi.org/10.1016/j.cageo.2013.04.024
8. O'Callaghan, J. F., & Mark, D. M. (1984). The extraction of drainage networks from digital elevation data. *Computer Vision, Graphics, and Image Processing*, 28(3), 323–344. https://doi.org/10.1016/S0734-189X(84)80011-0
