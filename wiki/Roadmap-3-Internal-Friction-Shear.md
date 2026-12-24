# 3. Internal-friction shear term

Status: **complete** for Coulomb friction. The Titan2D method, the default engine, includes the term on
the uniform and the [adaptive mesh](Titan2D-Sources-Comparison.md#adaptive-mesh). See the
[derivation and verification](Titan2D-Coulomb-Parity.md).

## Goal and scope

Add the missing internal shear term where the governing model supports it. Existing Savage–Hutter earth-pressure coefficients use
the internal friction angle; distinguish that contribution from the new term
to prevent double counting.

## Implementation plan

- [x] **1. Derivation:** review primary equations and upstream implementation;
  document tensor components, signs, coordinate conventions, strain-rate
  regularisation, energy behaviour and applicable single/two-phase models.
  Specify benchmark tolerances and unsupported combinations.
- [x] **2. NumPy implementation:** introduce an opt-in formulation with consistent
  reconstruction and wet/dry handling; determine its stability restriction.
- [x] **3. Coupling:** integrate the reference explicit old-state corrector with
  consistent pressure and basal friction. Reference shear on adaptive and
  two-phase meshes requires separate study.
- [x] **4. Numba and configuration:** add parity, validated API/YAML/CLI settings,
  provenance and clear Setup/model-note text. Regenerate schemas and types.
- [x] **5. Verification:** document quantitative benchmark results and differences
  from the existing solver; complete regression checks.

## Validation and completion criteria

Test zero-shear cases, rotated/symmetric cases, wet/dry interfaces, resting slopes
and a controlled shearing flow. Check the derived energy behaviour, convergence,
mass conservation and NumPy/Numba agreement. Compare against the benchmark
selected in step 1; confirm disabled behaviour preserves existing results.

Complete when the derivation is reviewable, supported model combinations pass
their error budgets, and the term works through configuration and outputs.

## Required checks

Run ruff, ty, circular-import tests after module changes, targeted numerical tests
and the full backend suite before release. Regenerate OpenAPI/types as needed.
Use impeccable and playwright-cli for frontend changes and build the frontend.
Store test artifacts in `backend/tests/`; log completed increments.
