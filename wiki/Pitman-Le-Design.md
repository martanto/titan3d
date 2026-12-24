# Pitman–Le two-phase numerical design

This page derives the equations and the numerical method of titan3d's experimental two-phase solver. The
[verification](Pitman-Le-Verification.md) reports how well it works; for two-phase flow we recommend the
[original engine](Titan2D-Native-Engine.md).

## Reference

The solver implements the full original depth-averaged model of
[Pitman and Le (2005), equations 3.25–3.28 and section 3(e)](https://doi.org/10.1098/rsta.2005.1596),
using the six-state formulation of [Titan2D 4.2.0](https://github.com/TITAN2D/titan2d/tree/v4.2.0).
In particular, its [fluxes](https://github.com/TITAN2D/titan2d/blob/v4.2.0/src/datstr/element2.C)
and [corrector and drag](https://github.com/TITAN2D/titan2d/blob/v4.2.0/src/geoflow/integrators.C)
represent the fluid velocity with total depth. The later symmetric model of
[Pelanti et al. (2008)](https://doi.org/10.1051/m2an:2008029) uses different
fluid momentum equations. It motivates care with nonconservative products
and wave speeds, without changing this model's equations.

## State, units and closures

Store `U = (hs, hf, qsx, qsy, qfx, qfy)` on horizontal UTM cells.
`h = hs + hf` is total depth [m], `phi = hs/h` is solid volume fraction,
and `hs, hf` are the equivalent phase depths [m]. Define
`qs = hs vs` and `qf = h vf` [m²/s]. The total/solid mass equations
of the original can be expressed as separate conserved partial depths.
The fluid state uses **total depth**, matching the original, and the actual
fluid mass equals `rho_f hf A`, where A is projected cell area.
The mixture display velocity is volume weighted,
`(hs vs + hf vf)/h`; this is independent of the fluid state normalization.

The densities are constant and positive, with rho_s > rho_f. Default
upstream material values from [MatPropsTwoPhases](https://github.com/TITAN2D/titan2d/blob/v4.2.0/src/header/properties.h)
are 2700 and 1200 kg/m³, viscosity 0.1 Pa s, particle diameter 0.005 m.
Viscosity enters the terminal-velocity closure, not a bulk viscosity stress.
The upstream exponent is 3. With r = rho_f/rho_s,
`vT = diameter² (rho_s - rho_f) g / (18 viscosity)` [m/s].
The depth-normalized drag term is
`D = g (1-r) hs (1-phi)^(-2) / vT` [m/s].

## Direct audit of the pinned upstream calculations

The official Colima example sets length L=4000 m, gravity 9.8 m/s²,
and automatic height H=analytic pile volume^(1/3) (52.238275855156 m
in its initial HDF5 snapshot).
Velocity scale V=sqrt(g L), approximately 197.99 m/s, and epsilon=H/L.
The [upstream integrator](https://github.com/TITAN2D/titan2d/blob/v4.2.0/src/header/integrators.h)
computes drag using its stored SI terminal speed inside the nondimensional
corrector, without a corresponding division by V. The literal SI conversion
therefore gives D/V, while the dimensionally restored Pitman–Le closure gives
D. Both are explicit, reproducible choices: by default use the dimensional
paper closure; specify both reference length and height to reproduce the
upstream convention, including its scaled terrain terms and wave estimates.
The Colima comparison uses the reference scales. They are recorded as material
parameters and must not be fitted to its results.

The upstream flow-type-zero sound speed becomes
`sqrt(g_normal (K hs + hf/epsilon))` after dimensionalization.
Its time-step estimate uses an absolute value of velocity plus this wave
speed. The reference profile uses the original HLL wave envelope, including
the doubled dry-neighbour wave increment. The candidate's stricter CFL
estimate still brackets the coupled directional Jacobian and both upstream
wave directions. The guarded face envelope remains a benchmark diagnostic.

The source terms of the scaled corrector, after conversion to SI, are
`-g_normal hs [grad(b) + epsilon ((1-r) K_bed grad(b) + r grad(b))]
- r hs (g_normal dh/dx, g dh/dy)` for solid momentum, and
`-g_normal h grad(b)` for fluid
momentum, in addition to friction and drag. Here the transverse components
of K_bed have the opposite sign from the upstream face-flux coefficients.
The different gravity factors in the final depth-gradient term reproduce
the literal x/y expressions in Titan2D 4.2.0. The dimensional paper profile
uses the symmetric projected equations.
The reference profile also uses the nine-node pile quadrature, gamma=1
limited gradients of the nondimensional conserved fields, the chain rule
for solid velocity gradients, and the upstream neutral pressure interval.
The scaled dry-depth cutoff is applied to local face states and gates the
terrain source after transport, preserving the cell mass budget. Face shear
uses a 1e-4 nondimensional threshold; corrector shear uses 0.1 for the first
50 iterations and 1e-9 thereafter, as implemented in `titan_simulation.C`.
The DEM-backed reference profile samples the original native-resolution
Horn slope and diagonal-curvature fields at computational cell centres.
The source DEM is projected into the local UTM CRS at native resolution
when necessary. The projected dimensional solver uses its existing
computational-raster derivatives. The reference source update is gated by
transported total depth and the negligible solid-depth threshold; inactive
momenta are retained, and the reference CFL considers wet face states.
The shared-face CFL used in reference-scale application runs retains the
Jacobian interval, uses the doubled sound increment at wet/dry interfaces
and respects the native time-step cap. The application also selects the
signed curvature-corrected normal stress from the upstream corrector.
The normal-stress floor and other face-wave variants remain for
diagnostics. The application uses the same operators as the refined Colima
stages that passed. The explicit reference-scale profile
records nonhyperbolic states while the dimensional profile rejects them.
The reference calculation uses those terms and the upstream componentwise
curvature correction on solid basal friction. It retains a conservative
draining limiter, analytical drag and a stricter CFL bound in place of the
original explicit corrector. The dimensional default uses the hydrostatic
projection described below.

`tests/test_pitman_le_reference.py` independently translates upstream
nondimensional fluxes in both directions, wave estimates, terrain source
terms and drag into SI and checks the corresponding Python calculations.
This finds errors in scaling and state layout before a full-domain comparison.
The [native operator audit](Pitman-Le-Operator-Audit.md) replays stored
Titan2D velocities, slopes, fluxes, corrector states and time-step estimates.

For a frozen depth in the source step, `dqs/dt = D(vf-vs)`,
`dqf/dt = -D(vf-vs)/r`. Therefore the original **model** momentum
`rho_s qs + rho_f qf` is invariant under drag alone, and the relative
velocity decays as `exp(-dt D (1/hs + 1/(r h)))`. This invariant uses
the original qf normalization; physical phase mass budgets are separate.
Evaluate the stiff relaxation directly, with the infinite-drag limit
giving equal velocities. Initial pure-solid sources are outside the
singular closure; pure dry granular scenarios use the single-phase model.
An absent solid phase gives pure shallow water and zero solid momentum.

For horizontal x/y faces, the physical fluxes are:

```
F_hs = hs * vs_n
F_hf = hf * vf_n
F_qs = qs * vs_n + (1-r) g hs h/2 * K_column(n)
F_qf = qf * vf_n + g h²/2 * e_n
```

Here K has diagonal Savage–Hutter coefficients (or hydrostatic 1), selected
using solid velocity divergence, and transverse shear coefficients from the
sign of the corresponding solid velocity derivative, scaled by sin(phi_int)
and the earth pressure coefficient. The shear sign opposes the strain.
At rest take K=1 and zero shear. On Cartesian UTM cells, use the small-slope
projection of the stresses and hydrostatic topography reconstruction:
solid bed contributions are `-(1-r) g hs K grad(b)` and fluid
`-g h grad(b)`. The solid nonconservative fluid-pressure contribution is
`-r g hs grad(h+b)`. The basal normal acceleration includes bed-slope
cosine and, when enabled, the solid-velocity curvature correction.
Apply buoyancy-reduced Coulomb friction to the solid momentum magnitude
without reversing it. The fluid has no separate basal friction law here.
This projected, dimensional formulation differs from the upstream
terrain-following scaled gravity, stopping treatment and slope evaluation;
the Colima comparison measures the resulting differences.

## Discretisation and time stepping

Use first-order HLL finite volumes. Reconstruct both partial depths by the
same nonnegative hydrostatic total-depth factor while preserving phi and
velocities. Add side-specific solid pressure tensor and fluid pressure
corrections; discretise the solid nonconservative term from differences of
the reconstructed free surface. This preserves a stationary, fully wet,
constant-concentration lake when the hydrostatic pressure model is used.
Fluxes shared by cells conserve phase masses. Apply a donor draining
limiter separately to each partial-depth flux; limit solid and fluid
momentum transport consistently. Treat dry cells safely; clip roundoff-sized
negative depths only, and fail on material negative depth or nonfinite state.

The dimensional profile uses an HLL bound from the coupled directional Jacobian, including the solid
nonconservative pressure term. For fixed K and a direction, let s=vs_n,
u=vf_n, f=hf/h, A=(1-r)gK/2, b=(A+rg)hs,
a=-s²+A(2hs+hf)+rg hs, c=gh-u². The longitudinal Jacobian for
(hs,hf,qs_n,qf_n) is

```
       0       0      1     0
     -f*u    phi*u    0     f
       a       b     2*s    0
       c       c      0    2*u
```

Use a scaled Gershgorin bound (scale the momentum columns by a local
velocity scale) to encompass the four longitudinal and two transverse
speeds. The unsplit CFL bound uses the sum of the x and y bounds. At most
CFL 0.4 by default, shortened for source events, output times and end time.
Verify the quartic characteristic polynomial against independently computed
eigenvalues; reject states outside the documented directional hyperbolic
regime, since [recent analysis](https://www.cambridge.org/core/journals/journal-of-fluid-mechanics/article/ill-posedness-in-shallow-multiphase-debrisflow-models/6147E53F3980DB7EF43DAD6030DCE4A2)
shows that phase coupling can produce complex characteristics. The
directional check is not a proof of multidimensional well-posedness.

```
  h, phi, phase velocities  -->  side states at a face
             |                          |
             |                        HLL
             |                          |
             +--> pressure correction --+--> phase volume/momentum update
                                           --> solid basal friction
                                           --> analytical drag relaxation
                                           --> exact-time phase source injection
                                           --> validation and phase budgets
                                           --> new CFL step
```

On adaptive leaves use shared face segments; sum each conserved field by
area on restriction. Prolong total h with existing waterfill and split its
children by parent phi, preserving the two phase volumes and the original
six state averages. Preserve velocities as part of this transfer. The
one-level mesh uses a common finest-cell-aware time step and raster outputs.
Both mesh modes use a wet/source bounding window with a dry halo. The adaptive
window aligns to the global 2×2 coarse blocks, and refinement hysteresis stays
on the global block grid. The inactive exterior is implicit until the wet
region approaches the halo. The window grows in blocks, conserving the state
averages when refinement changes. Synthetic full-domain parity tests exercise
both mesh modes, moving fronts, source injection and historical phase maxima.
Source material added over a step follows the exact overlap of the source
interval; update physical fluid momentum during injection and convert to the
original full-depth normalization.

## Verification

Use the predeclared budgets, time steps, Colima reference and runtime budget
in [the plan](Roadmap-2-Two-Phase.md). Test fluxes and
source updates independently, the analytical drag relaxation invariant,
constant-concentration hydrostatic rest, symmetry, wet/dry propagation,
phase volumes with sources/outflow, and actual directional eigenvalues.
Use controlled planar convergence before full-domain comparisons.
Report failed benchmarks and the exact model assumptions.
