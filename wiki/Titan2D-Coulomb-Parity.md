# Titan2D method: Coulomb verification

> Commit hashes, branches and pull requests named here belong to the history before 24 December 2026, which is not in
> this repository.

> The "standard" solver mentioned here was removed after commit `b6f90bc`. The compatibility candidate became the
> default engine, the Titan2D method.

This report derives the Titan2D method for Coulomb friction and compares it with the original Titan2D 4.2.0 on Colima.

- **Single operators match.** Pressure, gravity, curvature, fluxes and forces agree with the original's restart files to
  round-off.
- **The full run passes the four screening criteria.** At 5 m and 150 s, runout is 1.12% higher, peak speed 3.08% higher,
  and the maximum-depth footprint overlaps by 92%.
- **The deposit differs.** Neither program comes to rest within 300 s, and the uniform grid keeps more material moving.
- **It is not a field validation.** It compares two programs on one volcano.

[Comparison with Titan2D](Titan2D-Sources-Comparison.md) continues with vents, Voellmy, second order and the adaptive mesh.

## Frozen reference and scope

Start from `c03daada39116dc7dabae86afe04520128867bb7` (main after the
Pitman–Le merge). The default single-phase solver and the two-phase solver are
independent controls. The compatibility candidate is a separate, opt-in
first-order uniform Coulomb formulation. Its Colima benchmark and screening
criteria are those in [Colima-Comparison.md](Colima-Comparison.md). Friction
angles are 27°/37°, with a 30 m by 55 m cylinder. The 150 s state is a clock-time
snapshot; stationarity requires a separate motion check.

Reference is the official Linux 4.2.0 binary. Its archive and the full 5 m
GeoTIFF have SHA-256 hashes `4d173502994dc745eaa9392f1e914175fd4a7f0b8b01c3e3fa1ad677e167befc`
and `fb5086ce180ad2715c78f6b4d746c9327946cd42ec5ad8961024e6d0e54bdb11`.
Both were checked before launching the fresh reference and baseline runs.
The source tag is [v4.2.0](https://github.com/TITAN2D/titan2d/tree/v4.2.0).
The binary log confirms the single-phase Coulomb integrator, first order,
16 cells across the release axis, epsilon 0.016454 and refinement level 6.
Artifacts remain in `backend/tests/out_colima_comparison/` and separate
candidate directories under `backend/tests/`.

## Dimensional translation of the reference corrector

Let `L` be length (4000 m), `H` height, `g0=9.8 m/s²`, `V=sqrt(g0 L)`,
`T=L/V` and `epsilon=H/L`. The default height is the cube root of the analytic
release volume (65.816103 m for Colima, using the upstream rounded PI in its
volume calculation). The binary integrates volume as depth times rectangular
projected area, and reports momentum divided by depth as velocity. Preserve
the literal discrete reference convention: horizontal map coordinates and
projected cell areas, `U=(h, hu, hv)` in m and m²/s. No slope-cosine area or
depth conversion is introduced. The continuum interpretation of the projected
coordinates is approximate on steep terrain; this is a reference equation
comparison. The scaled conserved state is `(h/H, hu/(HV), hv/(HV))`, the
coordinates are divided by L, and time by T.

For the native GIS bed slope `s=(b_x,b_y)`, let `c=1/sqrt(1+s·s)`. Reference
gravity is `gx=-g0 c b_x`, `gy=-g0 c b_y`, `gz=g0 c`. The aligned physical
flux for direction n is

```
F_h = h u_n
F_q = h u_n (u,v) + (K gz h²/2) e_n
```

The source uses `K* = epsilon K` in the dimensionless flux. Multiplying
momentum flux by `H V²` cancels the epsilon against the height and length
scales. The SI pressure coefficient is K. Sound speed is `sqrt(K gz h)`.
Gravity source is `(h gx,h gy)` in m²/s². Use the explicit reference
gravity source and pressure flux together, without hydrostatic bed-jump
corrections from the default scheme. A lake at rest on arbitrary terrain is
not a derived equilibrium of this explicit formulation. The flat fully wet
uniform state is an equilibrium.

The limited derivatives of all three conserved components use gamma=1
minmod of the forward/backward differences on a uniform mesh. The reference
calculates velocity derivatives by the quotient rule, e.g.
`u_y=(q_x,y-u h_y)/h`. Near zero strain its sign function returns zero.
For `h/H > 1e-4`, evaluate

```
K = 2/cos²(phi_int) * (1-sign_eps(T*(u_x+v_y))
    * sqrt(1-cos²(phi_int)/cos²(phi_bed))) - 1
```

The sign deadband is 1e-4 nondimensional, so the SI strain threshold is
`1e-4/T`; if both speed components are smaller than `1e-4 V` in magnitude,
use K=1. For dry cells use K=1. At 27°/37° active, neutral, and passive
coefficients are 0.745359996, 2.135687413, and 3.526014830. Restrict the
compatibility constitutive model to bed friction <= internal friction,
where the physical square root is defined.

Use `h_dry=1e-4 H` (approximately 0.00658161 m in Colima). Fluxes treat
cells below that depth as zero states; the source corrector acts when
old h exceeds the threshold. No mass is removed at the cutoff. Internal
shear is the explicit source `-I` with

```
I_x = sign_eps(T*u_y) h K sin(phi_int) (gz*h_y + h*gz_y)
I_y = sign_eps(T*v_x) h K sin(phi_int) (gz*h_x + h*gz_x)
```

The source uses limited depth/momentum derivatives and centred gravity
derivatives (one-sided at domain edges). The shear sign threshold is 0.1
for old step counters 0 through 49 and 1e-9 afterwards. Its SI equivalent
is threshold/T. The sign of `u I_x+v I_y` is state-dependent, so do not
enforce a pointwise energy-dissipation assumption or treat shear as basal drag.

With speed `w=hypot(u,v)`, and native directional curvature `c_x,c_y` [1/m],
the basal resistance of each momentum component is

```
B_i = (u_i/w) h tan(phi_bed) max(gz + u_i² c_i, 0)
```

Use zero unit vector at rest. The two normal-stress terms are checked
independently, and there is no mixed-derivative curvature force. The
corrector subtracts B and I after flux divergence using old-state h and
velocity (the optional drag-based stopping criterion is disabled by default).
For a 30° planar slab moving downslope, the upstream acceleration is
`9.8 (sin(30°)-cos(30°)*tan(27°))` ≈ 0.576 m/s².

Source traceability: [gravity and terrain](https://github.com/TITAN2D/titan2d/blob/v4.2.0/src/datstr/element2.C#L3531-L3696),
[pressure and wave speeds](https://github.com/TITAN2D/titan2d/blob/v4.2.0/src/header/integrators.h#L247-L315),
[limited derivatives](https://github.com/TITAN2D/titan2d/blob/v4.2.0/src/datstr/elements_properties.C#L327-L423),
[Coulomb corrector](https://github.com/TITAN2D/titan2d/blob/v4.2.0/src/geoflow/integrators.C#L682-L1027),
[scale and height](https://github.com/TITAN2D/titan2d/blob/v4.2.0/src/header/properties.h#L1654-L1696)
and [shear threshold schedule](https://github.com/TITAN2D/titan2d/blob/v4.2.0/src/main/titan_simulation.C#L1019-L1032).

## Reference numerical contract

- First-order face states, explicit source corrector, HLL with one-sided
  dry-neighbour signal speeds `u±2c`, wet/wet signals `u±c`, and zero included
  in the signal interval. Dry/dry flux is zero. Check both orientations and
  supersonic upwinding. Conservatively share each face flux.
- Native local timestep is `min(0.25 min(dx/(max(|u|,|v|)+sqrt(K gz h))),
  0.45 sqrt(hmax/9.8))` in SI, then truncated to output times. Record real
  dt and any extra positivity or stability bounds separately.
- Upstream tag `src/datstr/element2.C` line 19 defines
  `DISABLE_DRY_FLUX_ZEROING`; the dryline positions exist but edge wetness
  factor immediately returns one in that source. The `STOPCRIT_CHANGE_FLUX`,
  `STOPCRIT_CHANGE_BED`, and `STOPCRIT_CHANGE_SOURCE` definitions in
  `src/header/geoflow.h` are commented out. Treat binary macro equivalence
  as a hypothesis to verify using matched operators; do not implement
  active dryline flux reduction as an assumed reference requirement.
- The source zeros domain-boundary states. Any such loss is counted in
  outflow bookkeeping. Colima wet flow remains well inside the DEM.
- Native terrain slopes and curvatures use the existing independently
  tested `ReferenceTerrain` from the Pitman–Le implementation. Recheck it
  with the Coulomb case, including the explicit edge-origin interpolation
  and comparison at matched coordinates. If native geometry is unavailable,
  do not silently claim native GIS parity.
- The nine-point cylinder integration and shared rasterized t=0 reference
  state are distinct, recorded initialization variants. Friction and
  release geometry are fixed. The uniform profile cannot duplicate upstream
  six-level AMR mesh ownership. Same-mesh local tests isolate operators.

Sources: [HLL](https://github.com/TITAN2D/titan2d/blob/v4.2.0/src/datstr/element2.C#L2703-L2768),
[timestep](https://github.com/TITAN2D/titan2d/blob/v4.2.0/src/geoflow/get_coef_and_eigen.C#L28-L140),
[GIS slopes and curvature](https://github.com/TITAN2D/titan2d/blob/v4.2.0/src/gisapi/GisApi.C#L848-L978),
[pile integration](https://github.com/TITAN2D/titan2d/blob/v4.2.0/src/main/properties.C#L235-L329).

## Verification criteria declared before candidate runs

- Dimensional scale and source/flux scalar oracles: float64 relative and
  absolute tolerance 1e-11 (use independent nondimensional evaluation for
  source terms, and absolute tolerances for zero). NumPy/Numba float64
  operator and step agreement within 1e-10 relative/absolute.
- Controlled flat/sloped interior slabs: the momentum increment from the
  frozen source equals the analytic explicit increment within 1e-10.
  Verify slope 0°, 10°, 26°, 27°, 28°, 30°, 45°; zero initial velocity,
  expanding/compressive/neutral strain, shear and curvature signs,
  dry threshold, and zero normal force. Use 3×3 or larger synthetic grids.
- Dry dam-break and moving pile: no invalid or negative depths; every-step
  in-domain plus counted outflow error <= 1e-8 relative in float64. Flat
  symmetric case depth symmetry <= 1e-10 absolute on mirrored cells.
  For frictionless dam break report L1 depth error at three resolutions,
  with decreasing error as the grid is refined. Exclude boundaries outside
  the analytic regime. No claim of high-order convergence for shocks.
- Colima retain existing four gates: runout relative error <=10%, peak
  saved speed <=20%, maximum-depth IoU >=0.70, candidate mass residual
  <=0.001 at every step; report final-depth and temporal metrics without
  inventing new acceptance thresholds. Study initial state and native terrain
  effects before claiming any source of mismatch.
- Deposition extension: retain identical release and 1 s outputs to 300 s.
  Define a resting-state diagnostic as a volume-weighted speed <=0.1 m/s
  and moving volume (h>0.1 m, speed>0.1 m/s) <=1% of initial volume at every
  saved time in the last 10 s. These are motion diagnostics, independent of
  the original four screening gates. Report ongoing motion if the criterion
  is not reached; do not modify friction to manufacture a deposit.

## Executed baseline and implementation

The original binary and all three unchanged uniform resolutions were rerun.
The 5 m baseline reproduces the published comparison to its displayed
precision, including the failed maximum-footprint screening check. The
baseline unit suite passed (204 passed, 2 skipped). The original Docker
runtime used image ID
`sha256:000ad8a30678f91a59c8c8a3213bd1f5764ab1e2bb050e16fe0a786d5417212f`,
four threads and the pinned archive above. The native initial and 150 s
integrated volumes were 99.84154% of analytic and 99.90433% of initial,
respectively. Baseline and candidate conservation use their own integrated
initial volume, with outflow counted.

The opt-in implementation is in `core/titan2d_method.py`,
`core/titan2d_method_numba.py` and `core/titan2d_method_solver.py`. The standard
solver retains its existing hydrostatic Rusanov/MUSCL, SSP-RK2, basal
projection and pressure policy. The compatibility solver is selected via
`numerics.engine: titan2d-method` (the default), in the API, YAML, CLI, or Setup. It requires
float64, a fixed uniform mesh, Savage–Hutter single-phase Coulomb, valid
friction angles and piles. It uses the native GIS derivatives on real DEMs;
other synthetic discretizations are exercised in tests. Reference geometry
is sampled at solver cell centres and retained in the initial terrain
artifact. Each reference step checks finite state and depth positivity and
accounts for boundary loss. Resolved scales, actual timestep extrema and
mass residual are saved with run provenance. Standard settings for `cfl`
and `h_dry` are validated at their defaults because the reference scheme
calculates both from its own contract. Float32 integration, flux vents,
Voellmy, Pitman–Le and AMR are rejected for this profile.

### Matched native operators (V00, V05, V06, V09, V10)

The original binary was restarted with output at each iteration through 55,
including redundant HDF state and face data. `coulomb_native_audit.py`
evaluates the dimensional formulas using native stored old-state depth,
momentum, derivatives, terrain, time step and fluxes. It separately evaluates
HLL on equal-size neighbouring faces. Old-state corrector checks use the
actual stored native flux divergence, including coarse/fine junctions. This
isolates the implementation of the source from mesh ownership. The audit
at steps 1, 2, 10, 20, 40, 49, 50, 51 and 55 spans 0–1.69 s, including the
shear deadband transition. There were 243–1603 wet cells and 406–2788
equal-width faces per audited step.

| Native audit quantity | Largest absolute discrepancy |
|---|---:|
| Pressure K | 0 |
| Timestep (s) | 6.94 × 10⁻¹⁸ |
| Gravity (m/s²) | 3.55 × 10⁻¹⁵ |
| Bed slope (dimensionless) | 4.44 × 10⁻¹⁶ |
| Directional curvature (1/m) | 4.68 × 10⁻¹⁵ |
| Corrected depth or momentum (m or m²/s) | 5.68 × 10⁻¹⁴ |
| Face flux (m²/s or m³/s²) | 5.46 × 10⁻¹² |

This verifies the dimensional mapping and native HLL/wet-edge behaviour,
including the disabled dryline flux reduction, to roundoff on the sampled
cells. The audit uses the binary's exact converted angles (with its rounded
PI), while the uniform profile uses the nominal angles in SI radians. The
small angle-conversion difference is about 1e-8 radians. Full adaptive face
assembly, refinement/coarsening and the native mesh trajectory are outside
this local test. The first native time increment is 0.05535954 s.

### Independent verification (V01–V09)

The numerical tests cover uniform static interior equilibrium, independent
nondimensional pressure/shear/directional-resistance oracles, the seven
slab slopes, inactive/active/passive/neutral pressure, two dry HLL orientations,
supersonic flux, timestep caps, shear threshold transition, zero internal
angle, directional zero normal contact, axis swap, NumPy/Numba source and
step agreement and the native terrain Horn/interpolation tests. The radial
release retains reflection symmetry and mass; the wet/dry channel and
symmetric bifurcation tests check every-step finiteness/positivity and mass,
downstream wetting, mirrored momenta and equal branch volume. Symmetry and
conservation use the tolerances declared above. The actual nine-node
cylinder integration and overlap rule are checked separately, along with
YAML round-trip, rejected control combinations, scenario and spawned API
worker output.

For the independent frictionless Ritter dam break, the depth step is 1 m
on a flat plane with an initially dry right side. At 0.7 s, in the central
row and |x| < 6 m before boundary effects arrive, the depth MAE is:

| Uniform spacing (m) | Mean absolute error (m) |
|---:|---:|
| 0.5 | 0.0266944 |
| 0.25 | 0.0177516 |
| 0.125 | 0.0117746 |

Observed error reduction is monotonic (order about 0.59 across these
spacings). This is a front-containing first-order problem. The compatibility
scheme does not impose lake-at-rest well-balancing on arbitrary topography
or the standard solver's static-friction projection. Its explicit update
can move a near-rest cell on a slope below the basal friction angle, as can
the selected native corrector.

### Factor isolation, first 20 s on 5 m grid

All variants use the same friction angles and quadrature cylinder. B1–B3
are sequential changes from the legacy operator. B5/B6 variants remove one
term or replace terrain sampling from the full, coherent reference
formulation. Every number is based on shared 1 s outputs and the common
5 m raster. The RMSE definitions follow the original comparison.

| Variant | Runout (m) | Peak speed (m/s) | Max footprint IoU | Max depth RMSE (m) | Speed series RMSE (m/s) |
|---|---:|---:|---:|---:|---:|
| B0 unchanged | 1017.06 | 60.607 | 0.7412 | 1.0800 | 9.998 |
| B1 gravity constant 9.8 | 1016.40 | 60.552 | 0.7411 | 1.0799 | 9.973 |
| B2 + scaled dry threshold | 1000.90 | 60.426 | 0.7447 | 1.0780 | 9.695 |
| B3 + reference K | 1003.39 | 60.086 | 0.7436 | 1.0182 | 9.672 |
| Reference without shear | 825.15 | 50.838 | 0.9300 | 0.3177 | 1.272 |
| Reference with computational terrain | 803.16 | 47.905 | 0.8908 | 0.3995 | 2.456 |
| Reference without curvature | 892.54 | 56.527 | 0.9031 | 0.4009 | 2.543 |
| B9 full reference formulation | 838.68 | 51.746 | 0.9573 | 0.3332 | 1.322 |

Changing the gravity constant alone has little effect, and the combined
projection, pressure, HLL, first-order explicit corrector and native
geometry changes have a large effect. Their mathematical dependencies
prevent attributing the entire improvement separately to B4 or B7. Shear
increases overlap and changes channel transport, while some scalar errors
increase in this interval. The terrain and curvature ablations show
substantial sensitivity to the native DEM derivative procedure. B8 is
isolated below by conservative native-state initialization. The disabled
upstream dryline flux reduction does not warrant an active wet-fraction
factor in these experiments. A complete crossed-factor matrix and AMR
comparison are deferred. No material coefficient or release geometry was
adjusted to improve the scores.

## Full 150 s Colima comparison (V11, B8–B10)

All experimental rows use 27°/37° and the original cylinder. `quadrature`
integrates a cylinder with subcell sampling. `native t=0` conservatively
rasterizes the original release, including initial coarse/fine geometry.
CLI uses the actual nine-node cylinder and the same full domain as the
original reference. Maximum depth is the maximum **of the saved 1 s states
on the shared 5 m grid**, and peak speed is the maximum **of the saved**
state speeds, consistent with the historical benchmark. A production run's
separate every-step extrema can be higher. Depth RMSE is on the wet union
with threshold 0.1 m.

| Case | 150 s runout (m) | Peak saved speed (m/s) | Max IoU | Final IoU | Max RMSE (m) | Final RMSE (m) |
|---|---:|---:|---:|---:|---:|---:|
| Original Titan2D adaptive | 2287.24 | 53.184 | 1 | 1 | 0 | 0 |
| Baseline 10 m | 2690.29 | 76.151 | 0.5772 | 0.0630 | 0.8895 | 1.0192 |
| Baseline 5 m | 2267.54 | 60.607 | 0.6809 | 0.3901 | 0.7681 | 0.9148 |
| Baseline 2.5 m | 2150.22 | 57.819 | 0.6445 | 0.3268 | 0.7271 | 0.8794 |
| Compatibility 10 m quadrature | 2232.37 | 50.269 | 0.8829 | 0.7951 | 0.2797 | 0.1307 |
| Compatibility 5 m quadrature | 2312.88 | 54.823 | 0.9157 | 0.8207 | 0.2264 | 0.1881 |
| Compatibility 2.5 m quadrature | 2304.86 | 55.048 | 0.8760 | 0.7755 | 0.2891 | 0.3048 |
| Compatibility 5 m native t=0 | 2312.88 | 54.832 | 0.9152 | 0.8190 | 0.2213 | 0.1899 |
| Compatibility 5 m CLI nine-node | 2312.90 | 54.830 | 0.9133 | 0.8205 | 0.2277 | 0.1889 |

![Original Titan2D and uniform 5 m quadrature compatibility profile, maximum depth, 150 s depth and arrival time with difference maps on the common UTM grid](../assets/colima-coulomb-comparison.png)

All five compatibility cases pass the original four gates. For the primary
5 m quadrature case runout is 1.12% higher and peak speed 3.08% higher than
the reference. The original 5 m baseline runout and speed series RMSEs
are 80.16 m and 5.553 m/s; these decrease to 24.76 m and 1.283 m/s.
The 5 m CLI produced a 2.33e-10 m³ maximum single-step volume residual;
even bounding the cumulative error by this maximum times all 4019 steps
gives 3.29e-12 of initial release. Every-step harness mass residuals were
4.44e-16, 6.66e-16 and 1.44e-15 at 10, 5 and 2.5 m, respectively.
Minimum depth was zero, finite state checks passed and boundary loss was
zero. These calculations preserve mass instead of forcing the small native
drift. The CLI run's nine-node release volume was 284625 m³, close to
the native initial 284648 m³. The 5 m quadrature initial footprint IoU was
0.9143 and depth RMSE 1.2631 m. Using native t=0 gives IoU 1 and RMSE
2.19e-7 m (saved float32 rounding), with almost identical full-run metrics.
The global discrepancy therefore persists after matching the initial raster.

The 5 m quadrature run's maximum inundation area is 2.08465 km² vs
2.11545 km² native; final areas are 0.473225 vs 0.468175 km². Arrival-time
RMSE is 7.23 s on the 80,306 shared inundated cells. At 150 s the native
west/south/other directional sectors contain 144057/140109/210 m³ and the
candidate 148290/136670/143 m³, respectively. These are geographic sectors
relative to the release and do not define field-mapped channel boundaries.
The native and candidate mass-weighted speeds at 150 s are 0.270 and
0.336 m/s; moving volumes are 146920 and 222078 m³. Their kinetic energy
divided by density is 76285 and 89587 m⁵/s². The two solutions remain dynamic.

| Shared threshold (m) | 5 m quadrature maximum IoU | Final IoU |
|---:|---:|---:|
| 0.05 | 0.9290 | 0.8316 |
| 0.10 | 0.9157 | 0.8207 |
| 0.50 | 0.8282 | 0.7566 |
| 1.00 | 0.8041 | 0.5772 |

![Titan2D and uniform 5 m quadrature compatibility run, shared-state runout, peak speed, volume, kinetic energy, moving volume and centroid](../assets/colima-coulomb-time-series.png)

The threshold table shows remaining disagreement in thicker deposits. The
resolution sweep is nonmonotonic in spatial errors against the adaptive
reference. The smallest saved native cell is ~3.533 m. At 150 s the native
wet-cell counts (h > 0.1 m) are 17,395 at 3.5332 m, 3,647 at 7.0664 m,
303 at 14.1328 m and 9 at 28.2656 m. A 2.5 m uniform solver changes both spatial diffusion and the
explicit time increment throughout the domain. A synthetic convergence
test supports the numerical implementation; agreement with a single
finite-resolution native AMR result need not improve monotonically. The
5 m candidate is primary because it was selected in the original comparison.

The measured wall times of these candidate harness runs were 32.9, 164.6 and
1096.2 s at 10, 5 and 2.5 m. The CLI run completed in 139.2 s. Timings include
different output/diagnostic work, concurrent processes and eight Numba
threads in the harness; they are observations rather than isolated speed
benchmarks. Actual 5 m quadrature time steps ranged from 0.0001394 to
0.0784262 s, including output-time truncations. At 2.5 m the 8498 steps
ranged from 0.0001050 to 0.0391550 s. The native evolution uses an adaptive
cell size distribution; its full XDMF geometry and step log are retained.

## The 300 s motion check (V12)

Both the native binary and the 5 m quadrature profile reached 300 s with
identical release, material angles and shared 1 s output. The preregistered
rest diagnostic requires volume-weighted speed ≤0.1 m/s and ≤1% moving
volume throughout 290–300 s. Motion uses speed above the scaled dry cutoff;
moving volume requires h>0.1 m and speed>0.1 m/s. Whole-volume integrals
are evaluated on each solution's native cells.

| Diagnostic | Original Titan2D | Compatibility 5 m |
|---|---:|---:|
| Peak volume-weighted speed in last 10 s (m/s) | 0.2727 | 0.3577 |
| Peak moving fraction of initial volume in last 10 s | 52.96% | 77.90% |
| Rest criterion | Fail | Fail |
| Volume-weighted speed at 300 s (m/s) | 0.2388 | 0.3577 |
| Moving volume at 300 s (m³) | 87681 | 217500 |
| Depth IoU at 300 s | 1 | 0.8057 |
| Depth RMSE at 300 s (m) | 0 | 0.1340 |

![Volume-weighted speed and moving-volume fractions during the 300 s extension, including the 290–300 s rest assessment](../assets/colima-coulomb-late-motion.png)

The native volume integrated on the 300 s XDMF cells is 284414 m³,
and the candidate retains 285103 m³. The native binary's log volume has
its own reporting convention; the table uses cell area × depth.
The 300 s snapshots remain useful spatial comparisons. Neither simulation
reached the declared resting state. The explicit old-state resistance and
absence of a stopping projection permit sustained small and oscillatory
motion. The magnitude of the mesh and timestep influence on these late
velocities is unresolved. Comparisons of truly stationary deposit states
are blocked by the reference's own nonstationarity within the declared
extension. In particular, the candidate has excessive moving volume. No
friction change or artificial stopping rule has been introduced.

## Acceptance and remaining scientific risks

| Gate | Outcome | Evidence |
|---|---|---|
| G1 Existing defaults and regressions | Pass | Same baseline at three resolutions and full backend regression |
| G2 Independent operators and conservation | Pass | Manufactured tests, positivity, symmetry, precision/parity, native local audit |
| G3 Initialization and terrain | Pass | Exact initial-state raster test, native terrain audit, real CLI and API execution |
| G4 Original Colima screening | Pass | All five compatibility runs pass runout, speed, maximum-footprint and mass gates |
| G5 Final depth and temporal errors | Pass | 5 m CLI max/final IoU 0.9133/0.8205 and RMSE 0.2277/0.1889 m; residuals documented |
| G6 Independent non-Colima verification | Pass | Ritter convergence, slab, wet/dry channel and branching tests |
| V12 Resting deposit comparison | Unresolved | Both native and candidate fail the independent motion diagnostic |

This establishes Colima screening parity and local discrete equation parity
for the sampled operators under the selected binary configuration. Identical
full-field output and final stationary-deposit equivalence remain open.
The major remaining differences are native multilevel adaptive cell
geometry, coarse/fine flux and derivative assembly, cell birth/removal and
wet-front evolution, the step schedule, and the near-rest dynamics. Exact
native output requires execution of the original binary or replication of
the multilevel mesh and integrator as a distinct verified capability. The
opt-in uniform profile is useful where the reproduced screening tolerances
are acceptable. It is experimental and field validation would require
observations and independent validation cases.

## Next steps towards closer native agreement

> **Since this report,** the Titan2D method has gained [Titan2D's multilevel mesh](Titan2D-Sources-Comparison.md#adaptive-mesh). On
> the original's own mesh a 60 s Colima flow overlaps it by 0.995. The list below shows the plan as written.

The priority is to isolate discretization errors before changing the
constitutive equations. The direct native audit agrees to roundoff on the
sampled cells, the matched initial raster gives almost the same final scores,
and the 2.5 m result is spatially less similar than the 5 m result. At 150 s
Titan2D has four wet-cell widths, approximately 3.533, 7.066, 14.133 and
28.266 m. Refining the whole uniform grid changes the numerical transport
and the explicit timestep everywhere, including the slowly moving deposit.

### Improve the Python profile

- [ ] **Matched mesh and time schedule.** Inspect fixed-mesh settings in
  Titan2D, extract its actual cell centres, sizes and native timesteps, and
  compare the same states on a shared regular mesh wherever possible. Match
  the initial nine-node geometry and the binary's rounded angular conversion
  for this controlled test. Compare equal-dt and independently chosen-dt
  advances first for one step, then for a short release. Check mass, momentum,
  front arrival, CFL and operator errors before testing full Colima. This
  isolates grid alignment and time-integration effects without choosing a
  spacing by the observed Colima score.
- [ ] **Coarse/fine native audit.** Extend the existing restart audit to
  hanging-node faces, neighbour-weighted limited gradients, gravity
  derivatives at level transitions, face-flux distribution and state
  updates through refinement/coarsening. Record depth and momentum budgets
  for individual faces and mesh changes. The current audit uses native
  stored mixed-level fluxes in the source corrector and explicitly
  reconstructs only equal-size neighbours.
- [ ] **Native-compatible adaptive solver.** Implement the verified shared-face
  first-order HLL and old-state sources on a fixed, fully refined mesh first,
  then a 2:1 coarse/fine interface, then one level of dynamic refinement.
  Reuse the existing AMR ownership and transfer code where its behaviour
  matches the documented source. Verify restriction/prolongation, the native
  refine/coarsen criteria, release integration, local timestep selection and
  boundary clearing. Extend to multilevel AMR only after each conservative
  transfer and uniform-versus-refined operator check passes. The current
  standard AMR solver uses different reconstruction and transfer rules.
- [ ] **Late-time motion.** Replay native and candidate states through the
  explicit corrector at matched timesteps. Compare the distributions of
  local momentum reversals, speed, depth, earth-pressure transitions and
  density-normalized basal/curvature/shear work in deposits. Measure how
  timestep changes interact with the reference dry cutoff and the absence
  of a stopping projection. At 300 s native moving volume is 87,681 m³ and
  the 5 m candidate retains 217,500 m³ above the stated threshold. If the
  discrepancy is explained by mesh and timestep, verify the correction in
  the short controlled cases before repeating the extension.
- [ ] **Independent validation matrix.** Repeat both the reference and Python
  solvers on an inclined dry-front release and a split-channel synthetic
  terrain using matched release and mesh controls, then a second real DEM.
  Retain the existing four screening gates; compare final and maximum-depth
  RMSE, IoU across the same four thresholds, arrival, channel volumes, speed,
  mass residual and the declared late-time motion diagnostics. Preserve the
  current 5 m benchmark as the control. Declare any further acceptance
  tolerances before running the candidate. Keep the friction angles fixed
  and retain volume conservation.

### Optional execution of the original Titan2D engine

titan3d can also run the original binary. Its [page](Titan2D-Native-Engine.md) shows a replay of the
Colima reference with identical cell states. The steps above concern the Python solver. A new
stopping model or other material parameters would be a separate physical experiment and would
need its own validation.

## Artifacts and reproduction

Git ignores the benchmark directories; they are kept locally.
They include the pinned DEM, original raw XDMF/HDF, input scripts, logs,
candidate per-second depth/momentum, initial terrain, dt arrays, extrema,
manifests, and reports. Early candidate manifests record core source hashes;
the 2.5 m replay and extended run also hash the compiled operator source
and parameter module at launch. The early incomplete 2.5 m trial remains
in its own directory. Derived figures from the first 5 m report remain
alongside the improved `-report-v2` figures.

| Artifact under `backend/tests/` | Contents |
|---|---|
| `out_colima_comparison/` | Fresh original 150 s binary, 10/5/2.5 m baseline, original maps, metrics and time series |
| `out_coulomb_parity/native-audit/` | Native restart states and `operator-audit.json` |
| `out_coulomb_parity/ablation-20s/` | Controlled variants, manifests, states and `metrics.json` |
| `out_coulomb_parity/reference-5m-quadrature-report-v2/` | `comparison-maps.png`, `time-series.png`, `forces.png`, `fields.npz`, `metrics.json` |
| `out_coulomb_parity/reference-5m-quadrature-force-split/` | `components.png`, `force-split.json`, force maps separating pressure from advection and HLL diffusion |
| `out_coulomb_parity/reference-5m-spatial-diagnostics-v2/` | West/south radial depth and volume profiles by 100 m distance bin, native wet-leaf size distributions |
| `out_coulomb_parity/reference-10m-quadrature-report/`, `reference-2.5m-quadrature-replay-report/`, `reference-5m-native-initial-report/` | Resolution and matched initialization reports |
| `out_coulomb_parity/cli-5m-nine-node/` | Real CLI outputs, GIS exports, provenance and `colima-screening.json` |
| `out_coulomb_parity/native-300s/`, `reference-5m-extended-300s/`, `deposition-300s-report/` | Extended states and native leaf geometry, rest metrics and `late-motion.png` |
| `out_coulomb_parity/ui-*.png` | Setup, running and results captures on desktop/mobile |

The shared-raster fields include initial, maximum and final depth, arrival
time and time of maximum, with corresponding differences. Force curves
use signed and absolute area integrals in m⁴/s² (momentum rate per bulk
density), and the maps retain gravity, basal, curvature and shear terms.
For the pressure/advective-HLL split, the observational replay uses saved
float32 states, while source contributions were acquired from live float64
states. Use the native restart audit for local direct operator equality.
Full native force curves would require instrumentation to make their
definitions and mesh integration consistent. The time series include volume,
speed, runout, energy, moving volume and centroid. Native reference mass is
integrated from actual adaptive-cell area and depth.

From a fresh worktree, obtain the upstream DEM and portable archive and
follow [the baseline reproduction instructions](Colima-Comparison.md#reproduce-on-windows-with-docker-desktop)
to build/run the pinned Linux image and extract the native reference. In
`backend/`, the following commands reproduce the additional experiments
using fresh output directories. Substitute the extracted toolchain path
and actual image tag as required.

```powershell
uv run --no-sync python tests/coulomb_titan2d_runner.py --name native-audit --toolchain ./tests/out_colima_comparison/toolchain --audit
uv run --no-sync --with h5py python tests/coulomb_native_audit.py
uv run --no-sync python tests/coulomb_colima.py --name reference-10m-quadrature --dx 10 --backend numba
uv run --no-sync python tests/coulomb_colima.py --name reference-5m-quadrature --dx 5 --backend numba
uv run --no-sync python tests/coulomb_colima.py --name reference-2.5m-quadrature-replay --dx 2.5 --backend numba
uv run --no-sync --with h5py python tests/coulomb_colima.py --name reference-5m-native-initial --dx 5 --initial native --backend numba
uv run --no-sync --with h5py --with matplotlib python tests/coulomb_report.py reference-5m-quadrature --output-name reference-5m-quadrature-report-v2
uv run --no-sync --with h5py --with matplotlib python tests/coulomb_report.py reference-10m-quadrature
uv run --no-sync --with h5py --with matplotlib python tests/coulomb_report.py reference-2.5m-quadrature-replay
uv run --no-sync --with h5py --with matplotlib python tests/coulomb_report.py reference-5m-native-initial
# at commit b6f90bc: uv run --no-sync python tests/coulomb_ablation.py
uv run --no-sync --with matplotlib python tests/coulomb_force_audit.py
uv run --no-sync --with h5py --with matplotlib python tests/coulomb_spatial_diagnostics.py
uv run --no-sync titan3d run --config tests/colima_titan2d_method.yaml --dem ../dem/colimafinemini.tif --out tests/out_coulomb_parity/cli-5m-nine-node
uv run --no-sync --with h5py --with matplotlib python tests/coulomb_cli_report.py
uv run --no-sync python tests/coulomb_titan2d_runner.py --name native-300s --toolchain ./tests/out_colima_comparison/toolchain --duration 300
uv run --no-sync python tests/coulomb_colima.py --name reference-5m-extended-300s --dx 5 --duration 300 --backend numba
uv run --no-sync --with h5py --with matplotlib python tests/coulomb_deposition_report.py
```

The preserved candidate manifests include the Python numerical package
versions (NumPy 2.5.3, Numba 0.68.0) and source hashes. Regenerated API schema
and frontend types, ruff, ty, numerical tests, import checks, full backend
regression (243 passed, 2 skipped), optional HDF extraction tests (10 passed),
frontend build and Edge desktop and mobile application through the running
state and results were checked. The final frontend build retains the existing
bundle-size warning.
