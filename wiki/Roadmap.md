# Roadmap

Planned extensions, in order. Finish and verify each one before you start the next. Each plan has the scope, a checklist and the completion criteria.

| Order | Extension | Status | Documents |
|---|---|---|---|
| 1 | Adaptive mesh refinement | Complete: experimental, one level | [Plan](Roadmap-1-Adaptive-Mesh.md), [verification](AMR-Verification.md) |
| 2 | Two-phase (Pitman–Le) flow | Complete: experimental. The refined 150 s acceptance run is deferred | [Plan](Roadmap-2-Two-Phase.md), [design](Pitman-Le-Design.md), [verification](Pitman-Le-Verification.md) |
| 3 | Internal-friction shear | Verified for Coulomb friction on the uniform grid | [Plan](Roadmap-3-Internal-Friction-Shear.md) |
| 4 | Erosion and entrainment | Pending | [Plan](Roadmap-4-Erosion-Entrainment.md) |
| 5 | Probabilistic hazard maps from parameter sweeps | Pending | [Plan](Roadmap-5-Probabilistic-Maps.md) |

**Two-phase flow.** The Python solver agrees with the original within the planned limits up to 58 s on the uniform grid and 43 s on the adaptive mesh. Its runout over the full 150 s is unverified, so read the verification report before you interpret its results. The original engine is recommended for two-phase flow.

**Titan2D method.** The default engine passes the Colima screening criteria. The [next steps](Titan2D-Coulomb-Parity.md#next-steps-towards-closer-native-agreement) aim at closer agreement with the original, and the [parameter plan](../plan/PLAN-Titan2D-Parameters.md) tracks its parameters.
