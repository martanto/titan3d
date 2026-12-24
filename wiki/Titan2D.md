# Titan2D and the titan3d model

## About Titan2D

Definitions of AMR, numerical order, CFL, friction models and output metrics are
in [Terminology](Terminology.md).

[Titan2D](https://github.com/titan2d/titan2d) is an open-source simulation code for dry geophysical mass flows over natural terrain: block-and-ash flows, debris avalanches, rock avalanches and similar granular flows. It was developed by the Geophysical Mass Flow Group (University at Buffalo) and collaborators (Patra et al., 2005; Pitman et al., 2003).

Titan2D:
- solves the **depth-averaged Savage–Hutter equations** for a shallow layer of granular material moving over a DEM;
- uses a parallel adaptive-mesh finite-volume method;
- reads GIS elevation data and starts flows from **piles** (initial volumes) or **flux sources** (vents);
- has been used widely for volcanic hazard assessment.

titan3d re-implements the same model in Python, with the supported physics and
inputs listed below. Its default engine, the
[Titan2D method](../docs/TITAN2D-COULOMB-PARITY.md), follows Titan2D 4.2.0's own
calculation on a uniform grid. With the original Colima friction angles and
cylinder, the 5 m run passes all four original screening gates; its maximum and
final depth footprints overlap the original by 91 % and 82 % at 150 s. With
Titan2D's own adaptive mesh (`numerics.amr`) and the same finest cells, a 60 s
Colima flow overlaps the original by 99 %
([results](../docs/TITAN2D-SOURCES-COMPARISON.md#adaptive-mesh)). A web app and API
sit around the solver.

The [optional original Titan2D engine](../docs/TITAN2D-NATIVE-ENGINE.md) runs
the official 4.2.0 adaptive binary through the same application. Its frozen
Colima run reproduces all shared native adaptive states exactly. This gives
the independent Python implementation a reproducible reference for the
remaining late-time dynamics work.

## Governing equations

These are the equations in their usual form. The Titan2D method also projects gravity
and pressure onto the bed slope and adds the internal shear term; the
[derivation](../docs/TITAN2D-COULOMB-PARITY.md#dimensional-translation-of-the-reference-corrector) gives the exact discrete form.

The flow is a shallow layer of depth `h(x, y, t)` and depth-averaged velocity `(u, v)` over the bed `b(x, y)`:

$$
\begin{aligned}
\partial_t h + \partial_x(hu) + \partial_y(hv) &= S_h,\\
\partial_t(hu) + \partial_x\left(hu^2 + \tfrac12 kgh^2\right) + \partial_y(huv) &= -gh\,\partial_x b - F_x,\\
\partial_t(hv) + \partial_x(huv) + \partial_y\left(hv^2 + \tfrac12 kgh^2\right) &= -gh\,\partial_y b - F_y.
\end{aligned}
$$

- **Earth-pressure coefficient `k`** (Savage & Hutter, 1989): $k_{\mathrm{active/passive}} = 2(1 \mp r)/\cos^2(\varphi_{\mathrm{int}}) - 1$, where $r = \sqrt{\max\left(1-\frac{\cos^2(\varphi_{\mathrm{int}})}{\cos^2(\varphi_{\mathrm{bed}})},0\right)}$. The active value applies where the flow spreads and the passive value where it converges. As in Titan2D, Voellmy uses *hydrostatic* pressure, `k = 1`.
- **Basal resistance `F`**, directed against the velocity:
  - **Coulomb** (Titan2D's default): $\lvert\mathbf F\rvert = h g_{\mathrm{eff}}\tan(\varphi_{\mathrm{bed}})$.
  - **Voellmy (–Salm)**: $\lvert\mathbf F\rvert = h g_{\mathrm{eff}}\mu + g\lvert\mathbf u\rvert^2/\xi$.
- **Normal gravity with bed curvature** (centripetal term): $g_{\mathrm{eff}} = \cos\theta\,(g + u^2 b_{xx} + 2uv b_{xy} + v^2 b_{yy})$, clamped at ≥ 0. Flow is pressed into concave bends and lightened over convex breaks.
- **Sources $S_h$:** a paraboloid pile $h = H(1-r^2/R^2)$ or cylinder $h = H$ at t = 0, and flux sources adding $\mathrm{influx}\,(1-r^2/R^2)\,f(t)$ per second during `[start, start + duration]`. As in Titan2D, $f$ falls linearly from 1 to 0; `profile: constant` keeps it at 1. Vents can add an initial speed and direction.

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
| Initial speed and direction | — | Momentum of vent material | Launches material in a chosen direction |
| Curvature term | — | On/off | Usually on; matters in incised channels |
| Grid spacing | Δx | Numerical resolution | Finer grids resolve channels and margins. Halving Δx costs about 8× (4× cells, 2× time steps). |
| Length and height scales | L, H | Titan2D's scales | Numerical: they set the time step limits and the dry depth |
| Stopping rule | — | None, drag-based or static friction | Static friction holds deposits at rest; Titan2D has no such rule |

Ranges and defaults for every field are in the README's *Parameters* section and in [API Reference → Scenario fields](API-Reference.md#scenario-fields).

### Calibration

- **Energy-line reasoning:** for a Coulomb flow the apparent friction H/L ≈ tan φ<sub>bed</sub>. Compare the simulated **H/L** (shown next to tan φ<sub>bed</sub> in Results) with mapped deposits of past events. Adjust φ<sub>bed</sub> until runout and inundated area match, then check the deposit shape and the speeds.
- **Volume dependence:** larger collapses travel further. Field H/L values often fall with volume, so calibrate φ<sub>bed</sub> for a volume range rather than one number.
- **Resolution:** calibrate at the resolution you intend to use for hazard runs. Coarse grids smear channels and change effective mobility.
- **Report everything:** the Results caption and provenance list the parameters, grid, DEM hash and code version. Keep the YAML of every scenario you rely on.

The defaults (φ<sub>bed</sub> 24°, φ<sub>int</sub> 34°) come from the original demo and give short runouts at Semeru. Long-runout block-and-ash flows usually need much lower basal friction.

## Numerical method (titan3d)

Grid spacing and numerical order are separate: a uniform 5 m grid specifies cell
size, while second order describes the method's expected error scaling for smooth
solutions. Limiters and flow fronts can reduce the achieved order. See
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
| Speed | On the uniform grid, only the area holding material is computed; Numba parallel kernels; float64 |

Two-phase flow has [its own solver](../docs/PITMAN-LE-DESIGN.md).

## titan3d vs Titan2D

| Feature | Titan2D | titan3d |
|---|---|---|
| Governing equations | Depth-averaged Savage–Hutter | Same |
| Coulomb basal friction | ✔ | ✔ |
| Voellmy–Salm | ✔ | ✔ |
| Pouliquen–Forterre | ✔ | ✔, also with the depth gradient counted once |
| Discharge across a line, depth and speed at a point | Outputs exist, but discharge and point speed are wrong in 4.2.0 | ✔ Calculated from the saved states; single-phase flow, every engine |
| Two-phase Pitman–Le | ✔ | Through the original engine (recommended). Own solver: experimental implementation complete; [refined 150 s scientific acceptance deferred](../docs/PITMAN-LE-VERIFICATION.md) |
| Earth pressure (active/passive) | ✔ | ✔ (Savage–Hutter with Coulomb, hydrostatic with the other friction laws, as in Titan2D) |
| Bed-curvature term | ✔ | ✔ |
| Internal-friction shear term $\operatorname{sgn}(\partial_y u)\,k\,\partial_y(gh)\sin(\varphi_{\mathrm{int}})$ | ✔ | Titan2D method ([verification](../docs/TITAN2D-COULOMB-PARITY.md)) |
| Piles | Paraboloid and cylinder; circular or elliptical; initial velocity | Same; every pile keeps its velocity when there are several |
| Material map (φ<sub>bed</sub> per surface type) | ✔ (Coulomb only) | ✔ in the Titan2D method (Coulomb only) |
| Drag-based stopping | ✔ (option for Coulomb, always with Voellmy) | ✔ in the Titan2D method |
| Static friction (deposits stay at rest) | — | ✔ (option of the Titan2D method) |
| Flux (vent) sources | ✔ | ✔ (circular or elliptical; start, duration, initial velocity; linear decay as in Titan2D, or constant) |
| Mesh | Adaptive (AMR), parallel (MPI) | Uniform active window by default, Titan2D's multilevel mesh as an option, Numba kernels, and optional original Titan2D multilevel adaptive engine |
| DEM input | GIS rasters | GeoTIFF tiles; multi-tile stitching; automatic UTM reprojection |
| Outputs | Simulation files, max-height maps | GeoTIFF max depth/speed, GeoJSON/KML inundation, frames, browser playback, PNG figures |
| Interface | Command line / Python input scripts | Web app, REST API v1 (standalone server available), YAML configs, direct CLI |
| Provenance | — | Code version, git commit, DEM SHA-256 and numerics stored with every run |

## Verification cases

These are standard checks for shallow-flow solvers, all run in the test suite:

- **Pile on a slope flatter than φ<sub>bed</sub>:** with static friction, the pile must not slide.
- **Moving slab on a plane:** the acceleration matches the analytic value.
- **Dam break (Ritter):** the error falls as the grid is refined.
- **Symmetric releases:** the solution stays mirror-symmetric.
- **Mass balance with outflow:** in-domain plus outflow equals released volume.
- **Adaptive mesh:** refined everywhere, it gives the uniform grid's result.
- **Original Titan2D:** Colima runs with piles, vents, Coulomb and Voellmy ([comparison](../docs/TITAN2D-SOURCES-COMPARISON.md)).

## Limitations

- **Single-phase dry granular flow:** no pore fluid, dilute surges, ash-cloud or co-PDC phases, erosion or entrainment.
- **Constant material properties** for the whole run. Bed friction can vary between surface types, but not in time.
- **Uniform grid by default**, so very large domains at fine resolution are costly; the adaptive mesh lowers the cost.
- **Model output, not a hazard map:** hazard assessment needs calibration, scenario ranges and expert judgement.

## References

- Savage, S. B., & Hutter, K. (1989). The motion of a finite mass of granular material down a rough incline. *Journal of Fluid Mechanics*, 199, 177–215.
- Pitman, E. B., Nichita, C. C., Patra, A. K., Bauer, A. C., Sheridan, M. F., & Bursik, M. (2003). Computing granular avalanches and landslides. *Physics of Fluids*, 15(12), 3638–3646.
- Patra, A. K., Bauer, A. C., Nichita, C. C., Pitman, E. B., Sheridan, M. F., Bursik, M., et al. (2005). Parallel adaptive numerical simulation of dry avalanches over natural terrain. *Journal of Volcanology and Geothermal Research*, 139, 1–21.
- Pitman, E. B., & Le, L. (2005). A two-fluid model for avalanche and debris flows. *Philosophical Transactions of the Royal Society A*, 363, 1573–1601.
- Crameri, F., Shephard, G. E., & Heron, P. J. (2020). The misuse of colour in science communication. *Nature Communications*, 11, 5444.
- Titan2D source and documentation: https://github.com/titan2d/titan2d
