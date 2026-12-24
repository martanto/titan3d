# Comparison with Titan2D: sources, friction, order and mesh

> Commit hashes, branches and pull requests named here belong to the history before 24 December 2026, which is not in
> this repository.

Compared on 23 December 2026 with `backend/tests/titan2d_sources_report.py`: Colima 5 m DEM, 60 s,
output every 1 s. Titan2D 4.2.0 used 16 cells across the source and its adaptive mesh. The Titan2D method
(`--engine titan2d-method`) ran on uniform 10 m and 5 m grids, the earlier Titan3D solver at 10 m. That
solver has since been removed (last commit: `b6f90bc`). Overlap is the
intersection over union of maximum depth > 0.1 m with Titan2D's, on the 10 m raster.

## Progress at a glance

This table shows how close the Python engine is to the original Titan2D 4.2.0, after each step of
[the plan](../plan/PLAN-Titan2D-Parameters.md): Colima, 60 s, overlap of the maximum flow extent; 1.00 is identical.

| Case | Old Titan3D solver, 10 m | Titan2D method, uniform 10 m (default) | Uniform 5 m | Adaptive 5 m | Original's own mesh, 3.53 m |
|---|---|---|---|---|---|
| Cylinder, Coulomb | 0.58 | 0.88 | 0.92 | 0.93 | **0.995** |
| Cylinder and vent, Coulomb | 0.58 | 0.88 | 0.92 | 0.93 | **0.993** |
| Vent only, Coulomb | 0.51 | 0.88 | 0.91 | 0.92 | **0.991** |
| Cylinder, Voellmy | 0.84 | 0.93 | 0.95 | 0.96 | **1.000** |
| Cylinder, Coulomb, material map | – | 0.90 | 0.93 | 0.94 | **0.994** |
| Cylinder, Coulomb, second order | 0.57 | 0.86 | 0.88 | 0.90 | 0.946 |

Runout and peak speed for the same runs:

| Case | Quantity | Original | Old solver, 10 m | Uniform 10 m | Uniform 5 m | Adaptive 5 m |
|---|---|---|---|---|---|---|
| Cylinder, Coulomb | Runout [m] | 2,094 | 2,508 | 2,048 | 2,132 | 2,070 |
| | Peak speed [m/s] | 53.2 | 76.1 | 50.2 | 54.8 | 51.8 |
| Cylinder and vent, Coulomb | Runout [m] | 2,105 | 2,508 | 2,048 | 2,132 | 2,075 |
| | Peak speed [m/s] | 53.8 | 76.1 | 50.2 | 54.8 | 51.8 |
| Vent only, Coulomb | Runout [m] | 2,073 | 2,490 | 2,035 | 2,075 | 2,070 |
| | Peak speed [m/s] | 55.6 | 74.1 | 49.9 | 55.7 | 52.3 |
| Cylinder, Voellmy | Runout [m] | 1,380 | 1,521 | 1,348 | 1,407 | 1,352 |
| | Peak speed [m/s] | 33.3 | 43.7 | 32.4 | 34.5 | 32.2 |
| Cylinder, Coulomb, material map | Runout [m] | 1,865 | – | 1,829 | 1,864 | 1,842 |
| | Peak speed [m/s] | 53.2 | – | 50.2 | 54.8 | 51.8 |
| Cylinder, Coulomb, second order | Runout [m] | 2,127 | 2,508 | 2,051 | 2,166 | 2,077 |
| | Peak speed [m/s] | 56.0 | 76.1 | 56.7 | 62.1 | 55.7 |

- **First order reproduces Titan2D.** On the same mesh the difference is at most 1 % of the maximum extent, so what
  remains on other grids comes from the grid.
- **Second order does not match fully**, because the original has an error there. See
  [the findings](#second-order-findings-in-the-original).
- The old Titan3D solver has its own second-order scheme, so its last row repeats the first.
- **Not covered yet:** a second volcano, flows longer than 60 s with vents or Voellmy, and field data.

## Setup

- **Pile:** cylinder, 30 m high, 55 m radius.
- **Vent:** 55 m radius, 5 m/s peak falling to zero over 15 s.
- **Ellipse:** radii 90 m and 34 m, first radius towards 20°. The pile is a 30 m cylinder released at 30 m/s
  towards 315°; the vent is as above, from t = 0.
- **Material map:** φ_bed 27° above 2,900 m elevation, 35° down to 2,500 m and 20° below. These bands are made up for
  the test, not geology. The old Titan3D solver had no material map.
- **Friction:** Coulomb 27°/37° with Savage–Hutter pressure, or Voellmy μ = 0.2, ξ = 500 m/s² with
  hydrostatic pressure.

| Case | Engine | Volume at 60 s [m³] | Runout [m] | Peak speed [m/s] | Area, h > 0.1 m [km²] | Overlap |
|---|---|---|---|---|---|---|
| Cylinder, Coulomb | Original Titan2D | 284,368 | 2,094 | 53.2 | 1.962 | |
| | Titan2D method, 10 m | 283,500 | 2,048 | 50.2 | 1.984 | 0.88 |
| | Titan2D method, 5 m | 284,625 | 2,132 | 54.8 | 1.914 | 0.92 |
| | Titan3D solver, 10 m | 285,103 | 2,508 | 76.1 | 2.231 | 0.58 |
| Cylinder and vent, Coulomb | Original Titan2D | 462,381 | 2,105 | 53.8 | 2.002 | |
| | Titan2D method, 10 m | 460,884 | 2,048 | 50.2 | 2.033 | 0.88 |
| | Titan2D method, 5 m | 462,467 | 2,132 | 54.8 | 1.955 | 0.92 |
| | Titan3D solver, 10 m | 463,003 | 2,508 | 76.1 | 2.225 | 0.58 |
| Vent only, 20 m/s to the south-west | Original Titan2D | 177,116 | 2,073 | 55.6 | 1.252 | |
| | Titan2D method, 10 m | 177,252 | 2,035 | 49.9 | 1.320 | 0.88 |
| | Titan2D method, 5 m | 177,779 | 2,075 | 55.7 | 1.212 | 0.91 |
| | Titan3D solver, 10 m | 177,900 | 2,490 | 74.1 | 1.275 | 0.51 |
| Cylinder, Voellmy | Original Titan2D | 284,648 | 1,380 | 33.3 | 0.884 | |
| | Titan2D method, 10 m | 283,500 | 1,348 | 32.4 | 0.926 | 0.93 |
| | Titan2D method, 5 m | 284,625 | 1,407 | 34.5 | 0.901 | 0.95 |
| | Titan3D solver, 10 m | 285,103 | 1,521 | 43.7 | 0.977 | 0.84 |
| Elliptical pile, 30 m/s across the slope | Original Titan2D | 271,134 | 2,063 | 54.2 | 1.934 | |
| | Titan2D method, 10 m | 288,000 | 2,042 | 51.2 | 2.084 | 0.87 |
| | Titan2D method, 5 m | 289,500 | 2,122 | 55.2 | 2.026 | 0.90 |
| | Titan3D solver, 10 m | 288,380 | 2,499 | 75.5 | 2.557 | 0.61 |
| Elliptical vent | Original Titan2D | 179,529 | 1,946 | 52.6 | 1.371 | |
| | Titan2D method, 10 m | 178,939 | 1,917 | 48.6 | 1.504 | 0.85 |
| | Titan2D method, 5 m | 179,603 | 2,006 | 52.8 | 1.334 | 0.91 |
| | Titan3D solver, 10 m | 180,384 | 2,446 | 73.0 | 1.369 | 0.47 |
| Cylinder, Coulomb, drag-based stopping | Original Titan2D | 284,365 | 2,098 | 53.0 | 1.968 | |
| | Titan2D method, 10 m | 283,500 | 2,048 | 50.3 | 1.981 | 0.88 |
| | Titan2D method, 5 m | 284,625 | 2,132 | 54.8 | 1.908 | 0.91 |
| | Titan3D solver, 10 m | 285,103 | 2,508 | 76.1 | 2.231 | 0.58 |
| Cylinder, Coulomb, material map | Original Titan2D | 284,371 | 1,865 | 53.2 | 1.708 | |
| | Titan2D method, 10 m | 283,500 | 1,829 | 50.2 | 1.750 | 0.90 |
| | Titan2D method, 5 m | 284,625 | 1,864 | 54.8 | 1.660 | 0.93 |

## Reading the results

- **The Titan2D method follows Titan2D in every case:** runout within 4 %, and volumes within 0.5 % while the flow stays inside
  Titan2D's smaller domain. Peak speed is
  3–10 % lower at 10 m and at most 4 % higher at 5 m.
- **Ellipses and pile velocity are placed as in Titan2D:** over the first 2 s the pile's centre agrees within 0.5 m,
  and the long axis is within 2°. Runout is within 4 % afterwards.
- **Drag-based stopping changes little in 60 s** in any engine, because the flow is still moving.
- **The original loses 6 % of the elliptical pile's volume** between 20 and 40 s. It removes 9.8 % of the domain's width
  on each side, and part of this flow crosses that northern edge. The Python engines use the whole domain.
- **The mesh explains most of the rest:** Titan2D refines its grid adaptively. See [Adaptive mesh](#adaptive-mesh).
- **The Titan3D solver runs 10–20 % further at 10 m.** For the cylinder with Coulomb friction, that comes mostly
  from the 10 m grid: at 5 m its runout is 1 % from Titan2D, but the overlap is still only 0.70. See
  [the evidence](../plan/PLAN-Titan2D-Parameters.md#one-engine-adopt-first-then-extend). The other cases were not run at 5 m.
- One DEM, one source position and 60 s were tested. This is not field validation.

## Saved reference data

`backend/tests/titan2d_reference/` holds short results of the original on Colima and Semeru, 1.2 MB in
total. The test suite runs the Python engine on the original's own mesh and compares them, without Docker.
Measured on 24 December 2026 after 20 s (overlap: flow deeper than 0.1 m at the end; depth difference:
relative L2 norm):

| Case | Overlap | Depth difference | Runout difference |
|---|---:|---:|---:|
| Colima, cylinder | 0.997 | 1.4 % | < 0.01 % |
| Colima, cylinder and vent | 0.995 | 1.7 % | 0.2 % |
| Colima, elliptical pile with initial speed | 0.996 | 1.1 % | < 0.01 % |
| Colima, elliptical vent with speed, same first step | 0.997 | 0.7 % | < 0.01 % |
| Colima, Voellmy | 0.999 | 0.02 % | < 0.01 % |
| Colima, Pouliquen–Forterre (L = 0.5 m) | 0.999 | 0.1 % | < 0.01 % |
| Colima, drag-based stopping | 0.997 | 1.3 % | 0.04 % |
| Colima, material map | 0.998 | 0.9 % | < 0.01 % |
| Colima, second order | 0.950 | 7.9 % | 1.5 % |
| Semeru, paraboloid | 0.995 | 1.1 % | 0.3 % |
| Semeru, vent with Voellmy | 0.999 | 0.01 % | < 0.01 % |
| Semeru, pile and vent with Pouliquen–Forterre (Titan2D's values) | 1.000 | 0.01 % | < 0.01 % |

Second order differs because of an error in the original (see below). The moving vent needs the original's first
time step to match; [this section](#first-step-of-a-moving-vent) explains why. The experimental two-phase solver, on its uniform 10 m grid,
overlaps the original's greatest depth by 0.92 after 8 s, with runout 1.5 % longer.

These cases are short and small. They show that the calculation matches Titan2D, not that either model
matches a real event.

## Static friction

`material.stopping: static-friction` is an addition to Titan2D that holds deposits at rest
([the rule](../plan/PLAN-Titan2D-Parameters.md#h1-holding-material-at-rest-done)). Colima cylinder, Coulomb, 10 m, run for 300 s:

| | Greatest depth, 100 / 300 s | Area deeper than 0.1 m, 100 / 300 s | Volume relocated, 200–300 s | Volume moving at 300 s |
|---|---|---|---|---|
| Titan2D method | 3.3 / 2.4 m | 0.46 / 0.65 km² | 13 % | 93 % |
| With static friction | 4.6 / 4.9 m | 0.35 / 0.36 km² | 5 % | 26 % |
| With static friction, adaptive mesh | 3.7 / 3.2 m | 0.36 / 0.38 km² | 5 % | 26 % |
| Titan3D solver | 8.7 / 7.1 m | 0.31 / 0.35 km² | 20 % | 12 % |

- **The deposit stops spreading.** What still moves is on ground steeper than φ_bed or, for 91 % of the rest, within
  30 m of it, where material still arrives. "Moving" means faster than 0.05 m/s.
- **The flow itself hardly changes:** after 60 s the maximum extent overlaps the original by 0.881 instead of 0.883
  (Coulomb), and by 0.926 in both cases with Voellmy.
- **With Voellmy it changes little here,** because μ = 0.2 (11°) holds little material on these slopes.
- These late deposits were not compared with the original, which has no such rule, or with field data.

## Adaptive mesh

`numerics.amr: true` gives the Titan2D method Titan2D's own multilevel mesh. Two checks were made.

**On the original's own mesh** (3.53 m finest cells, same domain), against its saved states
(`tests/titan2d_adaptive_audit.py`):

| Case | Steps at 60 s, original / ours | Cells at 60 s | Identical cells at 1 s | Overlap at 60 s | Overlap of maxima |
|---|---|---|---|---|---|
| Cylinder, Coulomb | 3,045 / 3,045 | 56,902 / 57,262 | 2,302 of 2,302 | 0.990 | 0.995 |
| Cylinder and vent, Coulomb | 3,116 / 3,107 | 82,330 / 83,011 | 2,275 of 2,275 | 0.991 | 0.993 |
| Vent only, Coulomb | 2,924 / 2,949 | – | – | 0.983 | 0.991 |
| Cylinder, Voellmy | 1,872 / 1,872 | 59,773 / 59,884 | 2,143 of 2,143 | 1.000 | 1.000 |
| Cylinder, Coulomb, second order | 3,265 / 3,351 | 58,987 / 61,867 | 1,713 of 2,056 | 0.878 | 0.946 |

- In first order the two programs give nearly the same flow. **This is the strongest evidence that the
  calculation is right**, for one DEM and one source position.
- Second order differs from the first step, because of
  [an error in Titan2D](#second-order-findings-in-the-original).

**In the app**, on the 4.5 km domain, against the original. Overlap of the maxima, with the deposit at 60 s in
brackets:

| Case | Uniform 10 m | Adaptive 10 m | Uniform 5 m | Adaptive 5 m |
|---|---|---|---|---|
| Cylinder, Coulomb | 0.88 (0.73) | 0.84 (0.68) | 0.92 (0.79) | 0.93 (0.83) |
| Cylinder and vent, Coulomb | 0.88 (0.75) | 0.85 (0.68) | 0.92 (0.83) | 0.93 (0.85) |
| Vent only, Coulomb | 0.88 (0.73) | 0.84 (0.63) | 0.91 (0.81) | 0.92 (0.82) |
| Cylinder, Voellmy | 0.93 (0.86) | 0.86 (0.77) | 0.95 (0.92) | 0.96 (0.93) |
| Cylinder, second order | 0.86 (0.64) | 0.83 (0.62) | 0.88 (0.73) | 0.90 (0.80) |

- **Use the adaptive mesh at 5 m or finer.** At 10 m its larger cells smear the flow more than they save.
- With 3.53 m finest cells the cylinder case reaches 0.96 (0.90), runout 2,108 m against 2,094 m.
- The flow used at most about 63,000 cells at 5 m, against 810,000 in the uniform grid. The runs were 1.3–2.0
  times faster (three cases, timed back to back). The gain is smaller than the cell count suggests, because the uniform solver only computes the area around the flow.
- In second order the peak speed at 5 m is within 1 % of the original's (55.7 against 56.0 m/s); it was 11 %
  above it on the uniform grid.
- Semeru, 10 m, 120 s: 131,000 cells at most instead of 4.4 million, 106 s instead of 172 s. The two meshes
  overlap by 0.89. There is no original run to compare with.

## Second order

`numerics.order: second` with Coulomb friction. Other laws are [below](#second-order-for-voellmy-and-pouliquenforterre). Cylinder, 60 s, same setup as above:

| Engine | Volume at 60 s [m³] | Runout [m] | Peak speed [m/s] | Area, h > 0.1 m [km²] | Overlap |
|---|---|---|---|---|---|
| Original Titan2D | 284,703 | 2,127 | 56.0 | 1.798 | |
| Titan2D method, 10 m | 283,500 | 2,051 | 56.7 | 1.692 | 0.86 |
| Titan2D method, 5 m | 284,625 | 2,166 | 62.1 | 1.721 | 0.88 |

- **The change from first to second order goes the same way:** the area shrinks by 8 % in the original, and by 15 %
  (10 m) and 10 % (5 m) in the Titan2D method, because less material is smeared into thin margins.
- Overlap is slightly lower than in first order (0.88 and 0.92). Peak speed at 5 m is 11 % higher than the
  original's.

### First step of a moving vent

A vent that starts on dry ground **with a speed** gives a slightly different flow in the original. The cause is
its first time step, not the shape of the vent. Colima, 20 s, on the original's mesh (4.6 m cells), 24 December 2026:

| Vent | Overlap | Depth difference | Runout, original / ours | Steps in the first second, original / ours |
|---|---:|---:|---:|---:|
| Round, no speed | 0.998 | 1.6 % | 609 / 609 m | 8 / 8 |
| Elliptical, no speed | 0.996 | 1.3 % | 603 / 603 m | 8 / 8 |
| Round, 20 m/s | 0.983 | 2.3 % | 844 / 852 m | 5 / 18 |
| Elliptical, 20 m/s | 0.973 | 2.5 % | 842 / 852 m | 5 / 18 |
| Round, 20 m/s, ours with the original's first step | 0.997 | 0.6 % | 844 / 844 m | 5 / 5 |
| Elliptical, 20 m/s, ours with the original's first step | 0.997 | 0.7 % | 842 / 842 m | 5 / 5 |

- **In the original:** the first step should be short enough for the material to cross at most half a cell. The code
  (`get_coef_and_eigen.C`) can take the size of a coarse cell without scaling it to the finest one. The step was then
  0.85 s, in which the material moves 17 m, almost four cells.
- **In ours:** the finest cell always sets this limit. First steps 16 times shorter change our depths by 1 %, and
  differ from the original's by 2.3–2.6 %, so our result is the more accurate one and stays as it is.
- **Effect:** 8–13 m of runout over these 20 s. A vent without speed, or one that opens
  onto material that is already flowing, is not affected.

### Second-order findings in the original

Three problems in Titan2D 4.2.0 affect second order only. First order is not affected.

| Finding | Where | Effect | What our engine does |
|---|---|---|---|
| **1. Wrong side of a larger cell.** Where two small cells meet a larger one to the east or north, one of the two faces uses the larger cell's value from its far side (`side` instead of `side + 2`) | `Element::calc_edge_states`, `src/datstr/element2.C` | The main reason second order cannot match: overlap 0.946 on the same mesh, against 0.991–1.000 in first order | Uses the near side for both faces |
| **2. Vent supply with the wrong sign.** The half-step predictor subtracts what a vent adds; the full step adds it | predictor in `src/main/integrators.C` | Small: runout unchanged, 0.98–0.99 overlap between both signs | Adds it in both |
| **3. Crashes with vents.** The original stops on its own check for invalid velocities | seen in four of eight 60 s runs, between 10 s and 35 s | No result from that run | Finished every case |

- **Evidence for 1:** after a single time step, exactly one face was wrong in each of the 37 places where this
  occurs. Correcting for it lowers the largest depth difference from 0.099 m to 0.010 m. Four of the 74 faces
  had in-between values that we cannot explain. Which face is wrong depends on the order of processing, so
  results may also change with the number of threads.
- **About 3:** changing the number of threads or the mesh can avoid it, so it looks like a numerical instability.
  Finding 1 may be the cause, but that was not tested. It is not the edge of the domain: the flow was over
  400 m from it when the first two runs stopped, and the DEM has no empty cells.
- **What this means:** first order is the reference for checking our calculation. In second order, a difference
  from the original is expected and does not by itself point to an error in ours.

### Second order with vents

The runs that finished give the reference for vents, 60 s:

| Case | Engine | Volume at 60 s [m³] | Runout [m] | Peak speed [m/s] | Area, h > 0.1 m [km²] | Overlap |
|---|---|---|---|---|---|---|
| Cylinder and vent | Original, 12 cells across the source | 461,008 | 2,082 | 55.3 | 1.987 | |
| | Titan2D method, 10 m | 460,951 | 2,051 | 56.6 | 1.761 | 0.85 |
| | Titan2D method, 5 m | 462,503 | 2,166 | 62.1 | 1.748 | 0.82 |
| Vent only, 20 m/s | Original, 16 cells, one thread | 177,173 | 2,067 | 56.6 | 1.164 | |
| | Titan2D method, 10 m | 177,319 | 2,007 | 58.7 | 1.080 | 0.86 |
| | Titan2D method, 5 m | 177,819 | 2,065 | 62.5 | 1.063 | 0.84 |

- For the vent alone, the original's own runs overlap each other by 0.98 (16 and 20 cells) and 0.89 (12 and 16
  cells). No 16-cell run of the cylinder and vent finished, so its reference uses a coarser mesh.
- **The sign of the vents' supply in the predictor hardly matters.** Copying Titan2D's subtraction into the Python
  engine at 10 m leaves the runout unchanged, and the two versions overlap by 0.98–0.99.
- **Finer is not closer in second order:** at 5 m the peak speed is 10–12 % above the original's, in all three cases,
  and the vent cases overlap less than at 10 m. The [adaptive mesh](#adaptive-mesh) removes this for the cylinder.
- **The deposit at 60 s agrees less well than the maximum extent.** Overlap of the final depth > 0.1 m with the original:

| Titan2D method | Cylinder | Cylinder and vent | Vent only |
|---|---|---|---|
| First order, 10 m / 5 m | 0.73 / 0.79 | 0.75 / 0.83 | 0.73 / 0.81 |
| Second order, 10 m / 5 m | 0.64 / 0.73 | 0.69 / 0.69 | 0.65 / 0.72 |

- The Titan2D method finished every case, without clipping any volume. It took about 35–50 % longer than in first
  order.

## Vents: how each engine adds material

| | Original Titan2D | Titan2D method | Titan3D solver |
|---|---|---|---|
| Rate in a time step | sampled at its end | same, only for the time the vent is open | integrated exactly |
| Overlapping vents | strongest one, from its source code | same | added |
| Constant rate | not available | option | option |

- Sampling makes the released volume depend slightly on the time step. With a coarse mesh (8 cells across the
  source, 12 s) Titan2D released 2–4 % less than the analytic volume.
- Titan2D does not record how much its vents supply. For its runs, the app divides the volume by the analytic
  release, so "volume in domain" can differ slightly from 100 %. The Python engines record the actual release.

## Pouliquen–Forterre with the depth gradient counted once

Titan2D's fluxes contain the push of the depth gradient, and its Pouliquen–Forterre source adds it again.
`depth_gradient: corrected` counts it once. Titan2D cannot run this, so there is no reference run.

**Exact cases** (`tests/test_titan2d_method_sources.py`):
- With equal friction angles, the corrected law equals Voellmy friction without turbulence to 1e-9 m. Titan2D's version does not.
- Dam break without friction, 10 m deep, after 4 s: the corrected law matches the exact solution, with a mean depth error of
  1.0 % at 2 m cells and 0.6 % at 1 m. Titan2D's version matches the solution for **twice** the gravity equally well.

**Real terrain**, after 60 s on a uniform grid. Area and overlap use the maximum depth above 0.1 m.

| Case | Cells | Runout [m], Titan2D / corrected | Area [km²], Titan2D / corrected | Overlap of the two |
|---|---|---|---|---|
| Colima, pile, L = 0.5 m | 10 m | 676 / 634 | 0.414 / 0.339 | 0.82 |
| | 5 m | 751 / 662 | 0.437 / 0.332 | 0.76 |
| Semeru, pile and vent, Titan2D's values | 10 m | 212 / 142 | 0.069 / 0.054 | 0.77 |
| | 5 m | 246 / 135 | 0.062 / 0.039 | 0.61 |

The corrected flow spreads less and leaves a thicker deposit. Runout still changes with the grid spacing in both versions.
These runs do not show which version is closer to a real flow.

## Second order for Voellmy and Pouliquen–Forterre

Titan2D has second order for Coulomb friction only. Ours extends Titan2D's half-step predictor to the other laws, so there
is no reference run. First order stays the default.

**Exact and convergence checks** (`tests/test_titan2d_method_order.py`):
- A uniform 2 m layer on a slope reaches the exact speed after 2 s. With Voellmy and steps of 0.05 s the error is 0.015 m/s in
  first order and 0.00001 m/s in second order, and halving the step divides it by four.
- A smooth moving blob converges at a rate of 0.8–0.9 in first order and 1.8–1.9 in second order, for every law.

**Real terrain**, after 60 s on a uniform grid of 5 m cells. Area and overlap use the maximum depth above 0.1 m.

| Case | Runout [m], first / second | Area [km²], first / second | Peak speed [m/s], first / second | Overlap of the two |
|---|---|---|---|---|
| Colima, Voellmy | 647 / 677 | 0.313 / 0.304 | 34.5 / 37.5 | 0.93 |
| Colima, Pouliquen–Forterre | 751 / 797 | 0.437 / 0.430 | 44.8 / 51.8 | 0.90 |
| Colima, corrected | 662 / 698 | 0.332 / 0.320 | 41.2 / 48.3 | 0.91 |
| Semeru, Voellmy, with vent | 316 / 322 | 0.071 / 0.065 | 19.5 / 20.5 | 0.90 |
| Semeru, Pouliquen–Forterre, with vent | 246 / 279 | 0.062 / 0.059 | 14.0 / 17.2 | 0.84 |
| Semeru, corrected, with vent | 135 / 135 | 0.039 / 0.027 | 6.4 / 8.2 | 0.71 |

- Second order covers a smaller area, and is faster and deeper, as with Coulomb. It takes 4–17 % more time steps, and two
  stages per step.
- **It is not always less sensitive to the grid.** Between 10 m and 5 m cells the footprint changes less than in first order on
  Semeru, but on Colima it changes about as much, or more with Pouliquen–Forterre (overlap 0.85 against 0.90).
- These runs do not show which order is closer to a real flow.
- With Titan2D's double depth gradient, second order amplifies round-off: a change of 1e-14 grew to 0.00002 m in a 3 s test.
  The volume is conserved and no grid noise appears, but do not expect identical digits between computers.
