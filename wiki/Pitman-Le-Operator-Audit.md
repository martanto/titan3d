# Pitman–Le native parameter and operator audit

18 December 2026. This audit replays single time steps of the official Titan2D 4.2.0 Colima
two-phase run and compares each operator with the Python version. **All selected cells and faces
match.** The audit also led to the corrections listed in [section 2](#2-numerical-step). It does not
show agreement over a full run; for that, see the [verification](Pitman-Le-Verification.md).

The calculations below replay the last integration
step at the saved physical times 1, 5, 14, 32 and 50 s, using the native
HDF5 previous state, derivatives, gravity, curvature, flux and time-step
arrays. Each is an individual native step, not an average over an output
interval.

## 1. Input parameters

| Quantity | Native input and benchmark value |
|---|---:|
| Solid / fluid density | 2700 / 1200 kg/m³ |
| Fluid viscosity | 0.1 Pa·s |
| Particle diameter (from the Stokes closure) | 0.005 m |
| Terminal velocity | 0.2041666667 m/s |
| Bed / internal friction | 27° / 37° (exact stored radians in the benchmark) |
| Reference length, height | 4000 m, 52.238275855156 m |
| Gravity | 9.8 m/s² |
| Velocity / time scales | 197.9898987322 m/s / 20.2030508910 s |
| Height-to-length ratio | 0.013059568963789 |
| Pile easting, northing | 644956 m, 2157970 m |
| Pile height, radius, solid fraction | 30 m, 55 m, 0.7 |
| Pile type, initial velocity | Paraboloid, zero |
| Limiter gamma, integrator order, flow type | 1, 1, 0 |
| Native total-depth dry cutoff | 0.0052238275855 m |
| Native no-yield solid velocity | 0.0197989898732 m/s per component |
| Face shear threshold | 1e-4 nondimensional (4.9497474683e-6 s⁻¹) |
| Corrector shear threshold | 0.1 for first 50 steps, 1e-9 thereafter |

The initial HDF5 stores the material, scale, pile, and integrator inputs.
The automated parameter check compares the candidate inputs against those
attributes to relative/absolute tolerance 1e-12. The inferred particle
diameter reproduces the actual terminal velocity. The candidate retains its
independent 0.001 m phase-velocity safeguard and 0.4 conservative CFL number.

## 2. Numerical step

```text
Previous h, hs, qs, qf
   |
   +-- non-dimensionalise and limit the conserved-state slopes (gamma=1)
   |       |
   |       +-- chain rule -> solid divergence -> K (active/neutral/passive)
   |       +-- cross-velocity derivatives -> face and corrector shear
   |
   +-- gravity / terrain / both phase velocities
   |       |
   |       +-- wave estimates -> guarded CFL -> actual dt after clipping
   |
   +-- local face dry cutoff -> physical flux -> original HLL face flux
           |
           +-- phase draining limiter -> shared flux divergence
                    |
                    +-- terrain corrector t1-t4 (updated depth gate)
                    +-- nonreversing basal friction
                    +-- analytical drag relaxation
                    +-- source injection / phase budget / validation
                    |
                  New state
```

Verified changes in the reference-scale profile:

- The initial pile uses the native nine-node area quadrature of corners,
  edges and centre (weights 1, 2 and 4 divided by 16). On the actual native
  initial mesh, 274 of 278 wet or predicted-wet cells match within 1e-9 m.
  Four generation-7 cells retain a local initial-depth difference up to
  2.5712 m. The total volume is 141745.33 m³ from the quadrature and
  141746.95 m³ in the saved initial adaptive state (0.00114% difference).
  The phase split matches within 3.56e-15 m of solid depth.
  The candidate retains its additive independent-source convention when piles overlap.
- Use nondimensional conserved-state slopes for pressure, including the
  neutral divergence interval and the two-component no-yield threshold.
  Compute the face and corrector shear with their distinct deadbands.
  The source changes the latter after iteration 50; the initial HDF5 value
  alone was insufficient to diagnose the calculation.
- Use the exact scaled total-depth cutoff on face states and the corrector's
  post-transport depth gate for terrain forces. Cell phase volumes are retained.
- Reproduce the original y-direction depth-gradient source term, which omits
  normal gravity in `integrators.C` line 2843. The x expression includes it.
  The reference-scale profile therefore reproduces the upstream asymmetry.
  The default dimensional paper equations continue to use symmetric pressure.
- Use the literal HLL wave envelope in the reference profile. Keep the
  coupled-Jacobian wave bound for the conservative time-step estimate,
  mass draining limiter, phase checks, nonnegative effective normal stress,
  nonreversing friction and analytical drag relaxation.
- Correct the easting/northing origin of the adaptive active window, with
  a regression check on a rectangular projected grid.

The pinned source files are [properties.C](https://github.com/TITAN2D/titan2d/blob/v4.2.0/src/main/properties.C),
[elements_properties.C](https://github.com/TITAN2D/titan2d/blob/v4.2.0/src/datstr/elements_properties.C),
[integrators.h](https://github.com/TITAN2D/titan2d/blob/v4.2.0/src/header/integrators.h),
[element2.C](https://github.com/TITAN2D/titan2d/blob/v4.2.0/src/datstr/element2.C),
[get_coef_and_eigen.C](https://github.com/TITAN2D/titan2d/blob/v4.2.0/src/geoflow/get_coef_and_eigen.C),
[integrators.C](https://github.com/TITAN2D/titan2d/blob/v4.2.0/src/geoflow/integrators.C), and
[titan_simulation.C](https://github.com/TITAN2D/titan2d/blob/v4.2.0/src/main/titan_simulation.C).

## 3. Actual native replay

The original stored fluxes and an independent nondimensional explicit
corrector reproduce all six saved state variables on the eligible mixed-phase
interior cells. The Python reference coefficients and SI terrain operator
are evaluated on identical native inputs. Same-width wet interfaces permit
direct comparison of the Python literal HLL fluxes with original nodal fluxes.

| Saved time | Native iteration | Native dt (s) | Computed cap before output clipping (s) | Replay cells | Wet same-width faces | Limited-slope cells |
|---:|---:|---:|---:|---:|---:|---:|
| 1 | 73 | 0.010491 | 0.015584 | 830 | 1035 | 350 |
| 5 | 293 | 0.002881 | 0.015050 | 3080 | 4833 | 2197 |
| 14 | 1352 | 0.001019 | 0.005704 | 13416 | 23321 | 11181 |
| 32 | 6165 | 0.002806 | 0.002903 | 35712 | 59572 | 27281 |
| 50 | 13070 | 0.001827 | 0.002415 | 31688 | 52808 | 36488 |
| Total | | | | 84726 | 141569 | 77497 |

All selected cells and faces match the respective audited operators.
Maximum absolute errors in their respective units are 0 for K and the
limited slopes, 2.22e-16 for the original nondimensional eigenvalue estimate,
2.78e-17 for the six-state nondimensional explicit corrector, 3.64e-12 for
the SI HLL fluxes, and 4.27e-14 for the SI terrain source. The five native
time steps are below the reconstructed original cap. These tolerances apply
to identical-input arithmetic and do not replace the field-scale budgets.

The stable split friction and drag update is also evaluated from the same
post-transport states and native geometry. The maximum component-relative L2
momentum difference from the native explicit update across these samples is
1.95e-4 (0.0195%). It retains the analytic drag invariant and the source
derivative convergence check. The follow-up
[interface and terrain audit](Pitman-Le-Interface-Audit.md) checks the dry
fronts, coarse/fine fluxes and the original GIS terrain derivatives against
the stored native arrays.

## 4. Corrected Colima diagnostics

The same initial quadrature, pile and material inputs, pressure and source
corrections, cutoff, crop and CFL are used in each paired wave experiment.
Only the face HLL wave envelope changes. The literal variant was selected
for the reference-scale profile after these experiments. The guarded
variant can still be run with `--guarded-waves`.

| Grid / end | Wave envelope | Runout error | Solid peak error | Fluid peak error | Max depth IoU | Max depth NRMSE | Fraction MAE (pp) |
|---|---|---:|---:|---:|---:|---:|---:|
| 20 m / 5 s | Guarded | 25.85% | 17.60% | 25.76% | 0.574 | 13.11% | 0.75 |
| 20 m / 5 s | Literal | 15.88% | 16.72% | 24.70% | 0.655 | 12.29% | 0.72 |
| 5 m / 5 s | Guarded | 8.25% | 2.26% | 5.58% | 0.870 | 6.08% | 0.28 |
| 5 m / 5 s | Literal | 2.43% | 5.95% | 4.43% | 0.924 | 6.36% | 0.32 |
| 10 m / 15 s | Guarded | 4.44% | 10.28% | 9.97% | 0.829 | 12.05% | 0.69 |
| 10 m / 15 s | Literal | 1.12% | 7.74% | 7.01% | 0.875 | 9.05% | 0.39 |

Both 5 m and 10 m pairs meet all six endpoint/interval screening criteria.
The comparison peak speeds use the existing 0.1 m total-depth wet threshold.
At 5 s the raw thin-cell native fluid peak (phase depth >0.001 m) is
71.93 m/s. The guarded 5 m candidate is 35.85 m/s and literal candidate
63.40 m/s. Using the same 0.1 m wet mask gives the native peak 36.26 m/s
and the literal 5 m peak 37.87 m/s. The two peak masks must be compared
independently.

| Grid / end / envelope | Steps | Min dt (s) | Max dt (s) | Wall (s) |
|---|---:|---:|---:|---:|
| 20 m / 5 s / literal | 143 | 0.007291 | 0.043016 | 3.20 |
| 5 m / 5 s / literal | 929 | 0.000402 | 0.008544 | 31.16 |
| 10 m / 15 s / literal | 1850 | 0.000883 | 0.019025 | 53.40 |

All six paired runs completed with zero outflow, nonnegative finite phase
depths and maximum phase budget error 3.41e-16. The default production
20 m run reproduced every saved frame of the 20 m literal diagnostic exactly.
The default 10 m AMR 5 s run reproduced the first six saved 10 m uniform
literal frames exactly; both have zero outflow. Complex characteristic
diagnostics still occur (e.g. 1848 of 1850 steps in the 10 m literal run).
The full scientific acceptance remains open, including the long-duration
error interval and the original model's hyperbolicity limitation.

## 5. Reproduce

From `backend/` with the preserved original HDF5 and Colima DEM:

```powershell
uv run --with h5py python tests/pitman_le_native_audit.py
uv run python tests/pitman_le_colima.py --dx 10 --duration 15 --window-radius 1500 --output tests/out_pitman_le/native-audit-next
uv run --with h5py python tests/pitman_le_report.py tests/out_pitman_le/native-audit-next tests/out_pitman_le/native-audit-next-report --until 15
```

`native-operator-audit.json` records the parameter values, initial pile
discrepancy, five replay rows and the matching cell/face counts; the script
asserts its arithmetic gates. The `native-audit-*-report` folders preserve
the paired screening tables. The new manifest includes step duration range,
exact input parameters and numerical-source SHA-256 for safe checkpoint
resume. Old checkpoints retain their original numerical provenance.
