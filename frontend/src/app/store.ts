// Application state shared between views (draft scenario persists locally).
import type { Dem, Scenario, Simulation } from "../api/client";
import type { Preview } from "../data/bundle";

const DRAFT_KEY = "titan3d.scenario.v3";
export type SolverEngine = NonNullable<NonNullable<Scenario["numerics"]>["engine"]>;
export const ENGINE_NAMES: Record<SolverEngine, string> = {
  "titan2d-method": "Titan3D (Titan2D method)",
  titan2d: "Original Titan2D 4.2.0",
};
export const TWO_PHASE_SOLVER = "Titan3D two-phase solver (experimental)";
/** What calculates a scenario: an engine and, for two-phase flow, its own settings. */
export type Solver = SolverEngine | "two-phase" | "two-phase-original";
/** Scenario of a saved run. It may name the Titan3D solver, which has been removed. */
export type SavedScenario = Simulation["scenario"];
/** Name of the solver that runs, or ran, a scenario. */
export function engineName(s: SavedScenario): string {
  return solverName(s.model, s.numerics?.engine);
}
export function solverName(model: SavedScenario["model"] | undefined, engine: NonNullable<SavedScenario["numerics"]>["engine"] = "titan2d-method"): string {
  if (model === "pitman-le" && engine !== "titan2d") return TWO_PHASE_SOLVER;
  return engine === "titan3d" ? "Earlier Titan3D solver (removed)" : ENGINE_NAMES[engine];
}
/** Put back the settings that only two-phase flow uses. */
export function resetTwoPhaseNumerics(n: NonNullable<Scenario["numerics"]>): void {
  Object.assign(n, { cfl: 0.4, h_dry: 0.001, precision: "float64", amr: false,
    amr_gradient: 0.05, amr_buffer: 2, amr_regrid_every: 4, amr_coarsen_delay: 3 });
}
export type EnginePreferences = Partial<Record<Solver, { numerics: NonNullable<Scenario["numerics"]>; curvature: boolean; twoPhase?: NonNullable<Scenario["material"]>["two_phase"] }>>;
const ENGINE_PREFS_KEY = "titan3d.enginePreferences.v3";
const LAST_RUN_KEY = "titan3d.lastRun";

type Listener = () => void;

class Store {
  dems: Dem[] = [];
  preview: Preview | null = null;
  previewFor: string | null = null;
  scenario: Scenario | null = null;
  selected = 0; // index into [...piles, ...flux_sources]
  private enginePrefs = new WeakMap<Scenario, EnginePreferences>();
  preferences(scenario: Scenario): EnginePreferences {
    let prefs = this.enginePrefs.get(scenario);
    if (!prefs) {
      prefs = {};
      this.enginePrefs.set(scenario, prefs);
    }
    return prefs;
  }
  private listeners = new Set<Listener>();

  loadDraft(fallback: Scenario): Scenario {
    try {
      const raw = localStorage.getItem(DRAFT_KEY);
      if (raw) {
        const draft = JSON.parse(raw) as Scenario;
        const prefs = localStorage.getItem(ENGINE_PREFS_KEY);
        if (prefs) this.enginePrefs.set(draft, JSON.parse(prefs) as EnginePreferences);
        return draft;
      }
    } catch {
      /* corrupted draft: start over */
    }
    return fallback;
  }

  /** Copy a saved run into the draft. Returns whether its solver no longer exists. */
  editAsNew(saved: SavedScenario): boolean {
    const removed = saved.numerics?.engine === "titan3d" && saved.model !== "pitman-le";
    const s = structuredClone(saved) as Scenario;
    if (saved.numerics?.engine === "titan3d") s.numerics!.engine = "titan2d-method";
    if (removed) {
      resetTwoPhaseNumerics(s.numerics!);
      s.material!.earth_pressure = s.material!.rheology === "voellmy" ? "hydrostatic" : "savage-hutter";
    }
    this.scenario = s;
    this.saveDraft();
    return removed;
  }

  saveDraft(): void {
    if (this.scenario) {
      localStorage.setItem(DRAFT_KEY, JSON.stringify(this.scenario));
      localStorage.setItem(ENGINE_PREFS_KEY, JSON.stringify(this.preferences(this.scenario)));
    }
  }

  get lastRun(): string | null {
    return localStorage.getItem(LAST_RUN_KEY);
  }

  set lastRun(id: string | null) {
    if (id) localStorage.setItem(LAST_RUN_KEY, id);
    else localStorage.removeItem(LAST_RUN_KEY);
    this.emit();
  }

  on(f: Listener): () => void {
    this.listeners.add(f);
    return () => this.listeners.delete(f);
  }

  emit(): void {
    for (const f of this.listeners) f();
  }
}

export const store = new Store();
