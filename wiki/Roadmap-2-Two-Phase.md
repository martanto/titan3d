# 2. Two-phase (Pitman–Le) flows

> Commit hashes, branches and pull requests named here belong to the history before 24 December 2026, which is not in
> this repository.

Status: experimental implementation complete; refined 150 s scientific
acceptance deferred by the owner on 21 December 2026.
Root checkout: `dev/pitman-le-plan`. Implementation:
`ft/pitman-le-two-phase` in `.worktrees/pitman-le-two-phase`, retained until completion.

## Goal and scope

Add an explicit solid/fluid model alongside the existing single-phase solver.
The governing equations, closures and numerical method require a documented
review of primary sources before coding. A rheology switch alone is insufficient.

## Implementation plan and progress tracker

Resume from the same worktree and latest checkpoint commit. Update this checklist
with test outcomes, remaining issues and the next action after each increment.
Commit tested increments and record completed work in the daily changelog.

- [x] **0. Planning:** record scope, time-step strategy and acceptance budgets
  in the root checkout.
- [x] **0a. Worktree:** create the feature branch and carry over the planning
  checkpoint; establish the development environment.

- [x] **1. Model specification:** review Pitman–Le equations and upstream code;
  document state variables, units, densities, phase fractions, pressure closures,
  drag, boundary conditions and supported physical limits. Choose benchmarks
  and error budgets before implementation.
- [x] **2. State and inputs:** define separate phase mass and momentum, validated
  material/source inputs and an explicit model selector. Preserve single-phase
  configuration compatibility and include model identity in provenance.
- [x] **3. Reference solver:** implement NumPy fluxes, sources, wave-speed bounds
  and stable drag coupling. Handle dry cells and vanishing phase fractions;
  verify on a uniform grid before integrating with AMR.
- [x] **4. Integration:** extend workers, phase-specific statistics and exports.
  Define conservative transfer for each phase on the adaptive mesh and test it.
- [x] **5. Acceleration and UI:** add Numba parity, regenerate API types, and
  expose phase-specific parameters, legends, units and model notes.
- [x] **6. Experimental release:** document benchmark results, valid parameter
  ranges and limitations; complete numerical and application regression checks.
  - [x] Original Titan2D 4.2.0 150 s Colima reference run and HDF5 extraction.
  - [x] Fixed-step drag, CFL convergence in the pure-fluid limit, synthetic phase
    budgets, fully refined AMR and NumPy/Numba parity, API and browser smoke tests.
  - [x] First comparison report with 20 m and 10 m pilots and preserved 95 s
    uniform prefix. See [verification](Pitman-Le-Verification.md).
  - [x] 20 s full-domain 10 m uniform and 10–20 m adaptive pilots pass all
    comparison screening criteria and adaptive/uniform budgets. Optimised the
    active windows and added exact restart checkpoints for long comparisons.
  - [x] Optimised 10 m uniform pilot extends to 25 s, passing all six screening
    criteria. The two-phase uniform and AMR Colima UI workflows both complete.
  - [x] Float32/float64 mixed phase outflow budgets and restart parity checks.
  - [x] Complete and compare uniform 20 m over the full 150 s Colima case.
    All 151 saved frames passed integrity checks and phase budget error was
    at most 5.06e-16. The field comparison failed five of six criteria.
  - [x] Track errors at every shared output time, preserve first-breach and
    continuous-failure intervals, and audit a short 5 m pilot and same-state
    HLL/dry-cutoff/corrector operators. See [error trace](Pitman-Le-Error-Trace.md).
  - [x] Verify actual Colima parameters and replay individual native steps,
    including limited slopes, pressure, HLL flux, terrain, friction, drag
    and dt. Correct reference-scale operators and compare the two HLL
    variants on identical inputs through 15 s. See the
    [native operator audit](Pitman-Le-Operator-Audit.md).
  - [x] Replay the native wet/dry and coarse/fine HLL interfaces with the
    original velocity division, quantify the phase-velocity guard and
    reproduce the GIS slope and curvature operators from the source DEM.
    Compare the native-terrain benchmark variant through 15 s. See the
    [interface and terrain audit](Pitman-Le-Interface-Audit.md).
  - [x] Extend the corrected 10 m reference-scale pilot through the 14–35 s
    divergence interval, including phase budgets, wet/dry front diagnostics
    and complex characteristics. The 35 s standard raster case meets four
    of six field budgets. Peak solid/fluid speed errors are 22.14%/20.38%.
  - [x] Accelerate the reference-specific gradient, HLL and CFL operators
    with Numba. Verify exact 60-step regular/adaptive parity and 31 steps
    from the saved 35 s checkpoint.
  - [x] Complete the controlled native GIS terrain and signed normal-stress
    35 s variants and use the results to resolve both failed peak-speed
    criteria. Keep the acceptance budgets fixed.
    - [x] Native GIS geometry alone passes all six criteria at 35 s.
    - [x] Correct the reference source eligibility and CFL wet-cell mask
      after identifying inactive-cell acceleration in the signed variant.
    - [x] Verify both normal-stress choices with the corrected source gate
      and evaluate the shared-face CFL diagnostic.
    - [x] Native terrain, gated sources and shared-face CFL with the normal
      floor pass all six criteria at 35 s. The combined signed-normal
      production profile passes 25 s, and its adaptive counterpart passes
      15 s with exact sampled depth envelope and runout against uniform.
    - [x] Integrate native GIS derivatives into DEM-backed reference-scale
      runs, provenance and the production benchmark path. The full Colima
      geometry arrays and first six comparison frames match the diagnostics
      exactly. Both API model-profile workflows pass.
  - [x] Complete and assess the corrected coarse 150 s comparisons and
    investigate the excess runout and nonhyperbolic regimes. The reference
    is below the 0.1 m wet threshold at 150 s; retain the undefined final
    relative error, require the candidate endpoint to be dry and apply the
    same 10% budget to maximum sampled runout.
    - [x] Complete both corrected 150 s coarse-mesh comparisons. All
      field criteria except maximum sampled wet runout pass; the
      uniform/adaptive comparison passes both mesh criteria.
    - [x] Verify actual late native corrector, flux and slope operators,
      audit the original directional complex characteristics, and
      locate the missing downstream wet pool.
    - [x] Complete 10, 5 and 2.5 m common-native-state late-pool replays.
      The 5 m and 2.5 m cases reproduce the maximum wet runout within
      tolerance over the diagnostic intervals.
    - [x] Complete the refined full-history 5 m 15/25/35 s stages and
      verify arithmetic-equivalent sparse transport from its 35 s checkpoint.
    - [x] Complete refined 5–10 m adaptive 15/25/35 s field and mesh gates.
    - [x] Pass the refined 5 m uniform 50 s comparison and integrate
      the selected signed-normal/shared-face CFL reference profile into
      the normal application entry point. Uniform and adaptive integration
      tests pass with phase fields matching direct calls.
  - [x] Final software regression: 205 passed, one optional terrain skip;
    52 imports, ruff, ty and frontend build pass.

### Deferred scientific acceptance

The owner deferred the full refined 150 s comparison after the measured
runtime exceeded the original budget. Preserve the original tolerances
and the failed coarse runout results. The experimental implementation is
complete with this limitation documented.

- [ ] Resume the refined 5 m uniform and 5–10 m adaptive histories to
  150 s; pass reference field and mesh acceptance with the original budgets.
- [ ] Semeru benchmark when terrain is available.

## Scientific reference and model contract

Match [Pitman and Le (2005)](https://doi.org/10.1098/rsta.2005.1596) and
[Titan2D 4.2.0](https://github.com/TITAN2D/titan2d/tree/v4.2.0/src). Review
[Pelanti et al. (2008)](https://doi.org/10.1051/m2an:2008029) for numerical
methods and [ill-posedness in shallow multiphase debris-flow models](https://www.cambridge.org/core/journals/journal-of-fluid-mechanics/article/ill-posedness-in-shallow-multiphase-debrisflow-models/6147E53F3980DB7EF43DAD6030DCE4A2)
for stability limits. The later symmetric fluid-momentum model is a distinct
formulation. Use the original six-component state, first-order HLL finite-volume
fluxes and stable analytical drag integration. Document equations, coordinate
convention, numerical method and limitations in `wiki/Pitman-Le-Design.md`
before coding the solver.

## Time-step and benchmark contract

Adaptive time stepping uses CFL 0.4, subject to the verified two-direction
stability bound. Use fixed steps on small cases satisfying that bound.

| Test | Time step | Simulated time |
|---|---|---:|
| Analytical cases | 0.1, 0.05, 0.025 s | 5 s |
| Temporal convergence | CFL 0.4, 0.2, 0.1 | 20 s |
| Colima | Adaptive CFL 0.4 | 150 s |
| Semeru (when DEM is available) | Adaptive CFL 0.4 | 300 s |

Primary benchmark and application example: [official two-phase Colima case](https://github.com/TITAN2D/titan2d/blob/v4.2.0/share/titan2d_examples/colimafinemini/TwoPhases_Pitman_Le/input.py).
Convert its `colimacoarse` GRASS terrain (20 m, UTM 13N) to GeoTIFF. Match the
paraboloid (30 m peak, 55 m radius), 70% solid volume fraction, zero initial
velocity and friction angles 27° basal/37° internal. Match upstream densities,
drag, gravity and terrain; compare uniform 20/10 m and AMR 10–20 m with shared
saved times. Extract full state from HDF5 restart files; XDMF lacks all six
components. Record DEM/binary/input hashes and model differences.

Target up to four hours for the final benchmark suite. Use small synthetic
cases for routine tests, profile a short run before expensive benchmarks,
reuse a completed upstream reference with matching provenance and preserve
earlier outputs. Semeru requires the local DEM, which was absent at planning.

The Examples page offers Pitman–Le alongside existing Coulomb and Voellmy
examples, with the original Colima terrain and parameters and conversion
instructions. Review the loaded scenario before starting a simulation.

## Validation and completion criteria

| Verification metric | Acceptance |
|---|---:|
| Analytical benchmark error | ≤ 1% |
| Float64 mass budget per phase | ≤ 1e-6 relative (0.0001%) |
| Float32 mass budget per phase | ≤ 1e-5 relative |
| NumPy/Numba agreement | ≤ 1e-5 relative with scaled absolute floor |
| Final runout vs Titan2D | ≤ 10% |
| Peak solid/fluid speed vs Titan2D | ≤ 20% each |
| Sampled maximum-depth footprint IoU | ≥ 0.70 |
| Depth normalized RMSE on wet union | ≤ 20% |
| Solid fraction MAE on mutually wet cells | ≤ 10 percentage points |
| AMR vs uniform footprint IoU | ≥ 0.90 |
| AMR vs uniform final runout | ≤ 5% |
| Negative depths, invalid fractions, nonfinite states | Zero occurrences |

Compute comparisons with stated wet thresholds, conservative transfer to a
common grid and matched output times. Check each phase budget at every step
against its discrete initial and injected volumes. Record depth bias/MAE/RMSE,
final footprint, time curves, runtime and peak memory. Keep the predeclared
budgets fixed and report failed criteria. Williams et al. (2008),
[Vazcún Valley Lahar](https://doi.org/10.1016/j.jvolgeores.2008.01.045), is
supplementary field-validation literature (abstract accessible at planning).

Check separate phase mass balances including sources/outflow, bounded fractions,
nonnegative depths, drag momentum exchange and time-step convergence. Verify
analytical or published benchmark cases and only those single-phase limits
supported by the chosen equations. Test uniform/adaptive and NumPy/Numba parity.

Scientific acceptance requires the documented model to pass the benchmark
error budgets. The owner approved experimental completion with the phase
outputs working end to end, existing single-phase scenarios passing regression,
and the deferred scientific criteria recorded above.

## Required checks

Run ruff, ty, circular-import tests after module changes, targeted physics tests
and the full backend suite before release. Regenerate OpenAPI/types for API
changes. Use impeccable and playwright-cli for UI changes and run the frontend
build. Store test output under `backend/tests/out_pitman_le/`. Publish
`wiki/Pitman-Le-Verification.md`, update README, wiki, product/design records
and the tracker, and log completed increments.

## Checkpoint log

- 2026-12-18 — Plan and acceptance criteria recorded in root checkout. Next:
  create feature worktree and establish development environment.
- 2026-12-18 — Experimental implementation, direct upstream formula checks,
  application integration and short Colima comparisons completed. The 10 m
  10 s pilot passes the comparison thresholds; 20 m 95 s prefix fails several.
  Scientific verification remains open. Preserve reference and candidate
  outputs in `backend/tests/out_pitman_le/` and continue from this branch.
- 2026-12-18 — Checkpoint `632c0c0` contains the first experimental solver and
  integration. Checkpoint `9a48fce` improves active-window and AMR performance,
  adds exact benchmark restart support, and records full-domain 20 s tests.
- 2026-12-18 — The optimised 10 m 25 s pilot passed all six numerical comparison
  budgets (runout error 1.09%, IoU 0.857, depth normalized RMSE 15.38%, phase
  volume budget ≤ 5.12e-16). The scientific acceptance step remains open.
- 2026-12-18 13:40 ICT — Started the complete 150 s uniform 20 m Colima
  comparison at numerical checkpoint `4f0bb2e`, using the preserved Titan2D
  reference and exact per-output checkpoints. Candidate outputs, checkpoint
  and manifest are in `backend/tests/out_pitman_le/uniform-20m-full/`;
  the accompanying stdout, stderr and job metadata files are in its parent
  directory. Estimated runtime is several hours. A one-time local postprocess
  waits for the candidate to complete and generates the 151-frame comparison
  under `backend/tests/out_pitman_le/uniform-20m-full-report/`.
- 2026-12-18 — Audited the actual native Titan2D leaf spacing from its HDF5
  restarts. The official adaptive reference reaches 3.671 m, finer than
  the 20 m DEM or either planned candidate grid. Retain the original
  reference and use the measured resolution distribution when interpreting
  later discrepancies. The benchmark report now records that distribution.
- 2026-12-18 15:58 ICT — Full 150 s uniform 20 m benchmark completed in
  8217 s (17,215 steps); comparison and figures completed at 16:00 ICT.
  All 151 frames are valid and the earlier 95 s prefix is bitwise identical.
  Phase budget error ≤ 5.06e-16. Field criteria failed (maximum sampled runout
  error 20.44%, footprint IoU 0.365, depth normalized RMSE 29.28%, peak
  solid/fluid speed errors 23.87%/21.54%; final runout undefined). Solid fraction
  MAE of 1.59 percentage points passes. Scientific acceptance remains open.
  See the updated verification report and saved full comparison.
- 2026-12-18 — Stepwise screening of the 151 common saved times finds initial
  runout, footprint and fluid speed breaches at 1 s, persistent maximum-depth
  NRMSE failure from 14 s, solid peak speed from 32 s, footprint from 33 s,
  and fluid peak speed from 35 s. Concentration overlap ends after 42 s.
  A 5 m cropped 5 s resolution diagnostic meets all six early-time criteria;
  same-state operator checks quantify differences in HLL wave envelopes,
  dry cutoff and corrector shear deadband. Retain the full baseline; investigate
  these numerical components individually before the next long benchmark.
- 2026-12-18 — Compared exact HDF5 Colima parameters and five individual
  native steps (84,726 corrector cells, 141,569 wet same-size faces, 77,497
  limited-slope cells). Corrected pressure gradients, scaled thresholds,
  shear switching, pile quadrature, y-direction terrain source and adaptive
  window origin. Selected literal HLL in the reference profile with the
  conservative CFL and positivity safeguards retained. The corrected 10 m
  15 s run passes the six endpoint/interval criteria (runout 1.12%, IoU
  0.875, depth NRMSE 9.05%, phase budget ≤ 3.41e-16). Complex roots remain.
  The 5 m 5 s and default AMR pilots also complete. New exact checkpoints
  bind the parameter set to the numerical-source digest; the old 150 s
  run is preserved. Backend 182 passed, two skipped. Continue at 35 s.
- 2026-12-18 — Started the corrected standard 10 m full-domain 35 s
  comparison from `6550597`. The t=0–15 s frames match the previous cropped
  diagnostic exactly. The 20 s prefix meets all six field-screening budgets
  (runout 0.27%, footprint IoU 0.869, maximum-depth NRMSE 9.82%).
  The separate interface audit matches 530,379 nonsingular native HLL
  interfaces with original velocity division and 62,678 paired coarse-face
  means. A controlled native-GIS geometry variant at 15 s improves IoU to
  0.948 and depth NRMSE to 5.62%, while preserving the phase budget. The
  standard baseline still runs through the 35 s checkpoint.
- 2026-12-19 — Resumed the exact 34 s state and completed the standard 35 s
  uniform 10 m comparison (9677 steps, 1890.7 s wall). Runout error 7.42%,
  footprint IoU 0.782, depth NRMSE 11.43% and fraction MAE 0.96 pp pass.
  Peak solid/fluid speed errors 22.14%/20.38% fail their 20% limits.
  Accelerated reference arithmetic reproduces the original state and
  diagnostics exactly over 31 additional steps (1.90× faster). Full backend
  suite 188 passed, 2 skipped. The native GIS geometry and signed normal-
  stress 35 s diagnostics are underway to resolve speed discrepancies.
- 2026-12-19 — Native GIS terrain at 35 s meets all six field criteria
  (runout 4.17%, solid/fluid speed 13.38%/11.57%, IoU 0.873, depth NRMSE
  7.36%, fraction MAE 0.52 pp). The initial signed-stress diagnostic stopped
  at its exact 24 s checkpoint when a below-cutoff cell accelerated under
  the source update. Corrected transported-depth/solid-depth source gates
  and reference-wet CFL selection; both normal-stress variants restarted
  and a shared-face CFL diagnostic initiated. Backend 190 passed, two
  skipped, plus the dry-endpoint runout reporting regression.
  - 2026-12-19 — The gated clamped shared-face CFL 35 s case passes every
    field budget (peak speeds 13.34%/11.51%, IoU 0.877, depth NRMSE 7.26%).
    The combined signed-normal production variant passes every 25 s budget
    (peak speeds 1.13%/0.83%), and its adaptive 15 s case passes the reference
    and both mesh comparison budgets. Staged uniform/adaptive verification
    tools preserve checkpoint provenance and continue through 35, 50, 150 s
    after each completed passing stage.

- 2026-12-19 — All four corrected native-GIS, normal-stress and CFL
  variants pass the 35 s field budgets. The combined production signed
  shared-face profile passes with runout error 1.55%, peak solid/fluid
  errors 0.93%/0.14%, footprint IoU 0.904, depth NRMSE 6.98% and
  fraction MAE 0.34 pp. Phase budget error <= 3.41e-16, 8647 steps,
  1219.7 s wall. Complex roots remain recorded. The exact uniform
  checkpoint has resumed to 50 s; the adaptive case is extending to
  35 s.

- 2026-12-19 — The 10–20 m adaptive production profile passes all
  six reference gates at 35 s (runout 1.55%, peak solid/fluid
  0.94%/0.14%, IoU 0.904, NRMSE 6.98%, fraction MAE 0.34 pp).
  Adaptive/uniform comparisons also pass (depth-envelope IoU 0.999964,
  zero final and maximum sampled runout error), phase budget <= 5.11e-16.
  8648 steps, 1234.4 s wall. Uniform 50 s is underway and the adaptive
  extension will follow the uniform stage pass.

- 2026-12-19 06:51 ICT — Both mesh modes pass all six Colima reference
  gates at 50 s (runout 0.78%, solid/fluid peak errors 0.48%/1.32%,
  IoU 0.827, NRMSE 7.64%, concentration 0.35 pp). Mesh IoU 0.998738,
  final and maximum sampled runout difference zero, phase budget
  <= 8.51e-16. Exact 150 s extensions active (uniform 67 s, adaptive
  63 s at this time). The four-hour runtime target has been exceeded;
  numerical limits remain fixed.

- 2026-12-19 07:18 ICT — The uniform 69 s and adaptive 65 s prefixes
  pass all reference gates, and common 65 s mesh comparison passes
  (IoU 0.997771, runout error 0.102%). Native conservative rasterization
  retains maximum sampled runout at 10 m (0.039% error) and 5 m (0.005%);
  the late wet patch is much more persistent at 5 m. Controlled
  65–67 s front replay reduces wet-area error from 10.25% at 10 m to
  2.77% at 5 m. Added exact reference-pressure, terrain, gradient,
  CFL and characteristic-diagnostic acceleration. Original/new
  21-step parity at both actual restart checkpoints proves identical
  states/diagnostics, speedups 1.95x/1.53x. Preserved original outputs
  and resumed both exact checkpoint states in accelerated directories
  toward 150 s. All numerical budgets remain fixed.

- 2026-12-19 08:10 ICT — Accelerated uniform 75 s prefix passes
  all six bounds (runout 2.05%, peak solid/fluid 0.48%/1.32%,
  IoU 0.770, NRMSE 8.39%, fraction 0.333 pp). Phase budget <= 1.03e-15.
  Adaptive reaches 70 s; shared 75 s mesh comparison queued.

- 2026-12-19 08:58 ICT — Adaptive 75 s passes all six field budgets
  (runout 2.25%, IoU 0.769, NRMSE 8.39%). Common mesh gates pass
  (IoU 0.996835, runout 0.196%, phase budget <= 1.20e-15).
  Uniform 80 s/adaptive 75 s saved. Next common 90 s report queued.

- 2026-12-19 14:16 ICT — Uniform 150 s completed all 151 outputs,
  49570 steps, 41401 s cumulative wall. Five field gates pass; maximum
  sampled runout error 27.01% exceeds 10%. Both endpoints are dry.
  Solid/fluid speed errors 0.48%/1.32%, IoU 0.760, NRMSE 8.49%,
  fraction MAE 0.333 pp, phase budget <= 1.03e-15. Adaptive is at
  102 s; common 90 s mesh budgets pass, both native runout gates fail.
  Trace the native late downstream pond at 134 s, where the candidate
  has become dormant below the native numerical depth cutoff.
  All 5095 late native corrector cells, 8132 wet equal-width faces
  and 60231 slope calculations pass the independent arithmetic
  checks. Controlled late-pool resolution replays are underway.

- 2026-12-19 14:28 ICT — Completed the controlled late-pool replays.
  The 2.5 m grid reaches native 134 s runout within 0.029 m; the 5 m
  grid reaches the same region at 138 s (maximum runout error 0.185%).
  These same-state replays preserve the phase budget. Started a
  full-history 5 m uniform pilot with staged 15, 25 and 35 s gates.
  The original 10–20 m adaptive comparison continues.

- 2026-12-19 — Full-domain 5 m uniform 15 s passes all six field
  budgets (runout 2.34%, peak solid/fluid 2.58%/2.66%, IoU 0.973,
  NRMSE 5.18%, fraction MAE 0.203 pp). 3969 steps, 393.5 s,
  phase budget <= 4.38e-16. Exact 25 s continuation active.
  Backend with HDF5 enabled 200 passed, one optional Semeru skip.

- 2026-12-19 — Independent direct native characteristic audit at
  11 output times confirms material complex directional roots in
  the original Colima solution, including x-direction mixed states
  deeper than 0.1 m at 134–135 s. The reference compatibility profile
  retains diagnostics and the strict dimensional profile retains its
  hyperbolicity guard. Native regime assessment recorded; corrected
  full-history runout verification remains open.

- 2026-12-19 — Full-domain 5 m uniform 25 s passes all six criteria
  (runout 1.46%, peak solid/fluid 1.59%/0.16%, IoU 0.897,
  NRMSE 5.98%, fraction 0.206 pp). Phase budget <= 5.84e-16,
  10447 steps, 1813.0 s cumulative wall. Exact 35 s extension active.

- 2026-12-20 — Completed the original 10–20 m adaptive 150 s suite:
  five field criteria and all mesh criteria pass. Maximum sampled
  runout error 26.87% exceeds 10%; both coarse endpoints are dry.
  The 5 m uniform 35 s stage passes all six budgets (runout 1.20%,
  IoU 0.845, NRMSE 6.26%, peak errors 1.97%/1.98%). Phase budget
  <= 8.75e-16, 19065 steps, 6667.8 s wall. Both checkpoints are safe;
  verify arithmetic-equivalent sparse transport before the longer
  refined continuation.

- 2026-12-20 — Integrated the sparse regular reference transport.
  Exact independent 21-step replay at the 5 m, 35 s checkpoint
  verifies all state and diagnostics; measured speedup 1.76x.
  Retained the original candidate and migrated the exact state to
  the `production-native-face-cfl-signed-5m-full-sparse` continuation.
  Stages 50 and 150 run with unchanged gates. Backend HDF5-enabled
  regression 203 passed/1 optional Semeru skip, 52 imports, ruff
  and ty all pass.

- 2026-12-20 — Started the full-domain 5–10 m adaptive pilot with
  15, 25 and 35 s reference and same-grid mesh gates. The sparse
  5 m uniform 50/150 s continuation remains active; read-only
  intermediate screening is scheduled for 75, 100, 125, 135 and
  145 s. Preserve the full-duration dry-endpoint runout contract.

- 2026-12-20 — Refined 5–10 m adaptive 15 s passes all six native
  gates and the uniform mesh comparison (IoU 1.0, runout difference
  zero, phase budget <= 4.38e-16). 3969 steps, 408.0 s wall.
  Exact 25 s continuation active.

- 2026-12-20 19:38 ICT — Refined 5–10 m adaptive 25 s passes all six native
  field gates and all three same-grid mesh gates. Runout error 1.46%,
  solid/fluid peak-speed errors 1.59%/0.16%, footprint IoU 0.89657,
  depth NRMSE 5.98%, phase-fraction MAE 0.206 pp, phase budget
  <= 5.84e-16. 10449 steps, 1982.2 s cumulative wall. Mesh IoU
  0.999941, zero runout difference and maximum-depth RMSE 0.000590 m.
  Exact 35 s adaptive continuation active; uniform continuation at 40 s.

- 2026-12-20 — Started a durable adaptive continuation supervisor. It
  waits for the 35 s adaptive field/mesh gates and the 50 s uniform
  field gate, then runs adaptive 50 s and checks mesh parity before
  continuing to 150 s. Final mesh parity requires both 150 s field
  gates. Any failed gate stops the automatic continuation for review.

- 2026-12-20 — Read-only refined uniform 40 s comparison passes all
  six field gates (runout 1.30%, peak solid/fluid errors 0.75%/1.91%,
  maximum-depth footprint IoU 0.80607, NRMSE 6.53%, fraction MAE
  0.218 pp). Phase-budget bound through 42 s <= 1.03e-15. The formal
  50 s continuation remains active with unchanged tolerances.

- 2026-12-20 — Independent 4- versus 8-Numba-thread replay at the
  frozen 5 m 35 s checkpoint verifies 21 exactly equal steps and
  diagnostics. Four threads take 11.64 s versus 12.55 s for eight
  (20 timed steps with both long runs active). Retain four threads.

- 2026-12-20 21:32 ICT — Refined adaptive 35 s passes all six native
  field gates and all three same-grid mesh gates. Runout 1.20%, solid/fluid
  peak-speed errors 1.95%/1.93%, footprint IoU 0.84506, depth NRMSE
  6.26%, fraction MAE 0.202 pp, phase budget <= 7.30e-16. 19065 steps,
  8668.1 s cumulative wall. Mesh IoU 0.999525, zero final and maximum
  runout difference, maximum-depth RMSE 0.002345 m. The full adaptive
  supervisor awaits the uniform 50 s gate.

- 2026-12-20 21:45 ICT — Refined 5 m uniform 50 s passes all six
  Titan2D field gates and its phase budget. Runout error 3.30%, solid/fluid
  peak-speed errors 3.82%/1.91%, maximum-depth footprint IoU 0.78225,
  depth NRMSE 6.75%, solid-fraction MAE 0.235 pp, phase budget
  <= 1.20e-15. 33828 steps, 16667.2 s cumulative wall. The uniform
  supervisor resumes toward 150 s; the adaptive supervisor has
  begun the exact 35 to 50 s continuation. Tolerances are unchanged.

- 2026-12-21 — The owner deferred the expensive refined 150 s acceptance
  and approved completion of the experimental feature. Both long jobs and
  their supervisors were stopped after verifying and backing up exact saved
  states: uniform 58 s / 42618 steps and adaptive 43 s / 26702 steps. The
  final read-only field reports pass all six gates (runout 2.19%/2.01%,
  depth NRMSE 6.89%/6.63%, IoU 0.77365/0.79086, phase budget <= 1.46e-15).
  The 43 s mesh parity also passes (IoU 0.997167, zero runout difference).
  Finalized the application reference profile, 205 backend tests pass with
  one optional Semeru skip; 52 imports, ruff, ty and frontend build pass.
  Independent 11-step replays verify exact equality for both paused states
  under the final numerical revision. Preserved the original candidates and
  hash-verified backups and created `production-native-face-cfl-signed-5m-resume`
  and `production-native-face-cfl-signed-amr-5m-resume` for future continuation.
  The experimental implementation is complete; the original full-duration
  scientific acceptance criteria remain explicitly deferred.
