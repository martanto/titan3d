# Titan2D and the titan3d model

This page explains what the model calculates, what its parameters do and how titan3d differs from Titan2D. For definitions of AMR, numerical order, CFL and the output metrics, see [Terminology](Terminology.md).

## About Titan2D

[Titan2D](https://github.com/titan2d/titan2d) is an open-source code for dry geophysical mass flows over natural terrain, such as block-and-ash flows, debris avalanches and rock avalanches. The Geophysical Mass Flow Group at the University at Buffalo developed it with collaborators (Patra et al., 2005; Pitman et al., 2003).

Titan2D:
- solves the **depth-averaged Savage–Hutter equations** for a shallow granular layer moving over a DEM;
- uses a parallel adaptive-mesh finite-volume method;
- starts flows from **piles** (initial volumes) or **flux sources** (vents);
- is widely used in volcanic hazard assessment.

## Engines

titan3d has two engines behind the same web app, API and command line.

| | Titan2D method (default) | Original Titan2D 4.2.0 |
|---|---|---|
| Selected with | `numerics.engine: titan2d-method` | `numerics.engine: titan2d` |
| Runs | titan3d's own Python code | The official Linux binary, in [Docker](Installation.md#install-the-original-titan2d-engine-optional) |
| Single-phase flow | Coulomb, Voellmy, Pouliquen–Forterre; piles and vents | The same |
| Two-phase flow | [Experimental solver](Verification.md#experimental-two-phase-solver) | Recommended; piles only |
| Mesh | Uniform, or Titan2D's multilevel adaptive mesh with `numerics.amr` | Always its own adaptive mesh |
| Agreement | At 5 m, passes the four Colima screening criteria; on the adaptive mesh, a 60 s Colima flow overlaps the original by [99 %](Titan2D-Sources-Comparison.md#adaptive-mesh) | Reproduces the frozen Colima run exactly |

**The Titan2D method** follows Titan2D 4.2.0's own calculation. It sets its own time step and dry depth, so leave `cfl` and `h_dry` at their defaults. Its adaptive mesh uses `dx` as the finest cell and comes closest to the original at 5 m or finer. See the [Coulomb verification](Titan2D-Coulomb-Parity.md).

**The original engine** needs a north-up GeoTIFF in the local UTM projection. titan3d calculates its statistics on the adaptive cells. Playback and GIS files use a regular raster that conserves the volume of the saved states, so their maxima are maxima of the saved states and are labelled so. See the [engine guide](Titan2D-Native-Engine.md).

[Verification](Verification.md) has the results of both, and the [Colima example](Colima-Example.md) has scenarios to try.

## Governing equations

These are the equations in their usual form. The Titan2D method also projects gravity
and pressure onto the bed slope and adds the internal shear term. The
[derivation](Titan2D-Coulomb-Parity.md#dimensional-translation-of-the-reference-corrector) gives the exact discrete form.

The flow is a shallow layer of depth `h(x, y, t)` and depth-averaged velocity `(u, v)` over the bed `b(x, y)`:

$$
\begin{aligned}
\partial_t h + \partial_x(hu) + \partial_y(hv) &= S_h,\\
\partial_t(hu) + \partial_x\left(hu^2 + \tfrac12 kgh^2\right) + \partial_y(huv) &= -gh\,\partial_x b - F_x,\\
\partial_t(hv) + \partial_x(huv) + \partial_y\left(hv^2 + \tfrac12 kgh^2\right) &= -gh\,\partial_y b - F_y.
\end{aligned}
$$

- **Earth-pressure coefficient `k`** (Savage & Hutter, 1989): $k_{\mathrm{active/passive}} = 2(1 \mp r)/\cos^2(\varphi_{\mathrm{int}}) - 1$, where $r = \sqrt{\max\left(1-\frac{\cos^2(\varphi_{\mathrm{int}})}{\cos^2(\varphi_{\mathrm{bed}})},0\right)}$. The active value applies where the flow spreads and the passive value where it converges. As in Titan2D, Voellmy and Pouliquen–Forterre use *hydrostatic* pressure, `k = 1`.
- **Basal resistance `F`**, directed against the velocity:
  - **Coulomb** (Titan2D's default): $\lvert\mathbf F\rvert = h g_{\mathrm{eff}}\tan(\varphi_{\mathrm{bed}})$.
  - **Voellmy (–Salm)**: $\lvert\mathbf F\rvert = h g_{\mathrm{eff}}\mu + g\lvert\mathbf u\rvert^2/\xi$.
  - **Pouliquen–Forterre**: a friction coefficient that depends on speed and depth, between the angles φ<sub>1</sub> and φ<sub>2</sub>, with its own rule for stopping. See the [fields](API-Reference.md#materialpouliquen_forterre).
- **Normal gravity with bed curvature** (centripetal term): $g_{\mathrm{eff}} = \cos\theta\,(g + u^2 b_{xx} + 2uv b_{xy} + v^2 b_{yy})$, clamped at ≥ 0. Flow is pressed into concave bends and lightened over convex breaks.
- **Sources $S_h$:** a paraboloid pile $h = H(1-r^2/R^2)$ or cylinder $h = H$ at t = 0, and flux sources adding $\mathrm{influx}\,(1-r^2/R^2)\,f(t)$ per second during `[start, start + duration]`. As in Titan2D, $f$ falls linearly from 1 to 0; `profile: constant` keeps it at 1. Piles and vents can have an initial speed and direction. Cells that cross the edge of a cylinder are filled in proportion to the area it covers.

**Assumptions:**
- dry, incompressible, cohesionless material of constant density;
- a shallow layer (depth ≪ length);
- no erosion or deposition other than stopping, and no air or fluid phase (single phase).

## Parameters

| Parameter | Symbol | Physical meaning | Effect on the result |
|---|---|---|---|
| Basal friction angle | φ<sub>bed</sub> | Friction between the flow and the bed (Coulomb) | **The main control on runout.** A Coulomb flow slows near where its mobility H/L (drop over horizontal travel) reaches tan φ<sub>bed</sub>. Lower φ<sub>bed</sub> means longer, thinner flows. |
| Internal friction angle | φ<sub>int</sub> | Friction inside the granular mass | Through k it sets lateral spreading: a higher φ<sub>int</sub> gives larger passive pressure in converging zones and narrower deposits. Must be ≥ φ<sub>bed</sub> for the Savage–Hutter formula to differ between active and passive. |
| Voellmy μ | μ | Dry-friction coefficient (Voellmy) | Like tan φ<sub>bed</sub>; controls where the flow stops |
| Voellmy ξ | ξ | Turbulence coefficient (m/s²) | Velocity-squared drag; lower ξ means more drag and lower peak speeds |
| Pile thickness and radius | H, R | Initial collapse geometry, volume π R² H / 2 | Volume and initial potential energy |
| Vent influx, duration, radius | — | Extrusion rate and footprint | Sustained supply (dome or lava-front collapse) |
| Initial speed and direction | — | Momentum of the released material | Launches material in a chosen direction |
| Curvature term | — | On/off | Usually on; adds friction in concave bends, so it matters in incised channels |
| Grid spacing | Δx | Numerical resolution | Finer grids resolve channels and margins. Halving Δx costs about 8× (4× cells, 2× time steps). |
| Length and height scales | L, H | Titan2D's scales | Numerical: they set the time step limits and the dry depth |
| Stopping rule | — | None, drag-based or static friction | Drag-based stops motion where friction exceeds inertia: it slows late creep but does not hold a flow at rest. Voellmy always uses it. Static friction also holds deposits at rest; Titan2D has no such rule |
| Bed classes | — | φ<sub>bed</sub> per surface type, from a [material map](Material-Map.md) | Lets lava, old deposits and channels resist differently (Coulomb only) |

The [API Reference](API-Reference.md#scenario-fields) lists every field with its default and limits. It also applies to YAML files and the Setup form.

### Calibration

- **Energy-line reasoning:** for a Coulomb flow the apparent friction H/L ≈ tan φ<sub>bed</sub>. Compare the simulated **H/L**, which Results shows beside tan φ<sub>bed</sub>, with mapped deposits of past events. Adjust φ<sub>bed</sub> until runout and inundated area match, then check the deposit shape and the speeds.
- **Volume dependence:** larger collapses travel further. Field H/L often falls with volume, so calibrate φ<sub>bed</sub> for a range of volumes.
- **Resolution:** calibrate at the resolution of your hazard runs. Coarse grids smear channels and change the mobility.
- **Records:** the caption and provenance in Results list the parameters, grid, DEM hash and code version. Keep the YAML of every scenario you rely on.

The defaults (φ<sub>bed</sub> 24°, φ<sub>int</sub> 34°) come from the original demo and give short runouts at Semeru. Long block-and-ash flows usually need a much lower φ<sub>bed</sub>.

## Numerical method (titan3d)

Grid spacing and numerical order are separate choices: spacing sets the cell size, and
order describes how fast the error falls on smooth solutions as cells shrink. See
[mesh and resolution](Terminology.md#mesh-and-resolution) and
[numerical method and time](Terminology.md#numerical-method-and-time).

| Aspect | Titan2D method |
|---|---|
| Grid | Uniform square cells in the local UTM zone of the release (EPSG:326zz/327zz), or Titan2D's multilevel adaptive mesh |
| Order | First by default; second order as an option, with Titan2D's half-step predictor and limited face slopes. Titan2D has it for Coulomb only; titan3d also for Voellmy and Pouliquen–Forterre |
| Flux | HLL, with pressure and wave speeds from bed-normal gravity |
| Bed slope and curvature | Sampled from the DEM as Titan2D does |
| Friction | Explicit: basal friction (or Voellmy drag) and internal shear. Optional drag-based stopping or static friction |
| Time step and dry depth | Titan2D's rules, from the length and height scales |
| Boundaries | Material leaving the domain is counted as outflow, and in-domain plus outflow equals released volume |
| Speed | On the uniform grid, only the area holding material is computed; Numba parallel kernels, with a NumPy reference; float64 |

titan3d simulates 300 s of the default Semeru domain (22 × 20 km at 20 m, 1,100 × 1,000 cells) in about two minutes on a 20-thread laptop CPU.

Two-phase flow has [its own solver](Verification.md#experimental-two-phase-solver).

## titan3d vs Titan2D

| Feature | Titan2D | titan3d |
|---|---|---|
| Governing equations | Depth-averaged Savage–Hutter | Same |
| Coulomb basal friction | ✔ | ✔ |
| Voellmy–Salm | ✔ | ✔ |
| Pouliquen–Forterre | ✔ | ✔, also with the depth gradient counted once |
| Discharge across a line, depth and speed at a point | Outputs exist, but discharge and point speed are wrong in 4.2.0 | ✔ Calculated from the saved states; single-phase flow, every engine |
| Two-phase Pitman–Le | ✔ | Through the original engine (recommended). titan3d's own solver is experimental and [unverified over the full 150 s](Verification.md#experimental-two-phase-solver) |
| Earth pressure (active/passive) | ✔ | ✔ (Savage–Hutter with Coulomb, hydrostatic with the other friction laws, as in Titan2D) |
| Bed-curvature term | ✔ | ✔ |
| Internal-friction shear term $\operatorname{sgn}(\partial_y u)\,k\,\partial_y(gh)\sin(\varphi_{\mathrm{int}})$ | ✔ | Titan2D method ([verification](Titan2D-Coulomb-Parity.md)) |
| Piles | Paraboloid and cylinder; circular or elliptical; initial velocity | Same; every pile keeps its velocity when there are several |
| Material map (φ<sub>bed</sub> per surface type) | ✔ (Coulomb only) | ✔ in the Titan2D method (Coulomb only) |
| Drag-based stopping | ✔ (option for Coulomb, always with Voellmy) | ✔ in the Titan2D method |
| Static friction (deposits stay at rest) | — | ✔ (option of the Titan2D method) |
| Flux (vent) sources | ✔ | ✔ (circular or elliptical; start, duration, initial velocity; linear decay as in Titan2D, or constant) |
| Mesh | Adaptive (AMR), parallel (MPI) | Uniform by default, Titan2D's multilevel mesh as an option; parallel on one computer (Numba) |
| DEM input | GIS rasters | GeoTIFF tiles; multi-tile stitching; automatic UTM reprojection |
| Outputs | Simulation files, max-height maps | GeoTIFF max depth/speed, GeoJSON/KML inundation, frames, browser playback, PNG figures |
| Interface | Command line / Python input scripts | Web app, REST API v1, YAML files, command line |
| Provenance | — | Code version, git commit, DEM SHA-256 and numerics stored with every run |

## Limitations

- **Single-phase flow is dry and granular.** It leaves out pore fluid, dilute surges, ash clouds, erosion and entrainment.
- **Material properties stay constant** during a run. Bed friction can vary between surface types.
- **Large domains at fine resolution are slow** on the default uniform grid. The adaptive mesh lowers the cost.
- **Model output, not an official hazard map:** hazard assessment needs calibration, a range of scenarios and expert judgement.

## References

- Savage, S. B., & Hutter, K. (1989). The motion of a finite mass of granular material down a rough incline. *Journal of Fluid Mechanics*, 199, 177–215.
- Pitman, E. B., Nichita, C. C., Patra, A. K., Bauer, A. C., Sheridan, M. F., & Bursik, M. (2003). Computing granular avalanches and landslides. *Physics of Fluids*, 15(12), 3638–3646.
- Patra, A. K., Bauer, A. C., Nichita, C. C., Pitman, E. B., Sheridan, M. F., Bursik, M., et al. (2005). Parallel adaptive numerical simulation of dry avalanches over natural terrain. *Journal of Volcanology and Geothermal Research*, 139, 1–21.
- Pitman, E. B., & Le, L. (2005). A two-fluid model for avalanche and debris flows. *Philosophical Transactions of the Royal Society A*, 363, 1573–1601. doi:10.1098/rsta.2005.1596
- Audusse, E., Bouchut, F., Bristeau, M.-O., Klein, R., & Perthame, B. (2004). A fast and stable well-balanced scheme with hydrostatic reconstruction for shallow water flows. *SIAM Journal on Scientific Computing*, 25(6), 2050–2065.
- Delestre, O., Cordier, S., Darboux, F., & James, F. (2012). A limitation of the hydrostatic reconstruction technique for shallow water equations. *Comptes Rendus Mathématique*, 350, 677–681.
- Crameri, F. (2018). Scientific colour maps. Zenodo. doi:10.5281/zenodo.1243862
- Crameri, F., Shephard, G. E., & Heron, P. J. (2020). The misuse of colour in science communication. *Nature Communications*, 11, 5444.
- Titan2D source and documentation: https://github.com/titan2d/titan2d
