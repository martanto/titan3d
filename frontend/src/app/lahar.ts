// The lahar being set up. It persists in this browser, separate from the scenario.
import type { Dem, DepositSource, LaharPreviewRequest, LaharRequest, MeasuringPoint } from "../api/client";
import type { PreviewMeta } from "../data/bundle";

const DRAFT_KEY = "titan3d.lahar.v1";
const LAST_KEY = "titan3d.lastLahar";
/** Finest cells when the spacing follows the DEM [m], as on the server. */
export const MIN_DX = 2.5;
export const MAX_POINTS = 50;
export const MAX_VOLUMES = 6;

type EnergyCone = NonNullable<LaharRequest["energy_cone"]>;
type Domain = NonNullable<LaharRequest["domain"]>;
export type FlowType = LaharRequest["flow_type"];

export const FLOW_NAMES: Record<FlowType, string> = { lahar: "Lahar", debris: "Debris flow", pyroclastic: "Pyroclastic flow", custom: "Custom" };

/** c1 (cross-section) and c2 (planimetric area) of each flow type, as on the server. */
export const COEFFICIENTS: Record<Exclude<FlowType, "custom">, [number, number]> = {
  lahar: [0.05, 200],
  debris: [0.1, 20],
  pyroclastic: [0.05, 35],
};

export const MAX_SHARES = 6;

/** Factors of error of c1 and c2, published for these flow types, as on the server. */
const SCATTER: Partial<Record<FlowType, [number, number]>> = { lahar: [2.21, 1.91], debris: [2.8, 2.1] };

/** How the chance that a lahar covers a place is calculated. */
export interface Scatter {
  on: boolean;
  samples: number;
  /** Use the factors below although published ones exist. */
  own: boolean;
  /** Null until the user enters a factor: there is no safe default. */
  section_factor: number | null;
  area_factor: number | null;
}
const newScatter = (): Scatter => ({ on: false, samples: 200, own: false, section_factor: null, area_factor: null });

/** The published factors of the flow type, unless the user sets their own or none exist. */
export const publishedScatter = (d: LaharDraft): [number, number] | null => SCATTER[d.flow_type] ?? null;
export const ownScatter = (d: LaharDraft): boolean => d.scatter.own || !publishedScatter(d);

/** The cone, the points and the deposit are all kept, so that switching between them loses nothing. */
export interface LaharDraft extends Omit<LaharRequest, "schema_version" | "energy_cone" | "source" | "points" | "domain" | "volumes_m3" | "dx" | "uncertainty"> {
  start: "cone" | "points" | "deposit";
  cone: EnergyCone;
  points: MeasuringPoint[];
  /** Deposit of a Titan3D run; its id is empty until the user chooses one. */
  deposit: Required<DepositSource>;
  /** Always has its own centre: moving the apex or a point then keeps the streams. */
  area: Domain & { center_lon: number; center_lat: number };
  volumes_m3: number[];
  scatter: Scatter;
  /** Null: the resolution of the DEM. */
  dx: number | null;
  /** The area may reach over the edge of the terrain, which is not loaded yet. */
  fit?: boolean;
}

export const newDeposit = (simulationId = ""): Required<DepositSource> =>
  ({ simulation_id: simulationId, fractions: [0.1, 0.25, 0.5], bulking_factor: 1, min_volume_m3: 10_000, add_deposit_to_terrain: false });

export function newDraft(demId: string, summit: { lon: number; lat: number }): LaharDraft {
  const [lon, lat] = [Number(summit.lon.toFixed(6)), Number(summit.lat.toFixed(6))];
  return {
    name: "Lahar",
    dem_id: demId,
    start: "cone",
    cone: { lon, lat, hl: 0.2, extra_height_m: 0, search_radius_m: 0 },
    points: [],
    deposit: newDeposit(),
    area: { center_lon: lon, center_lat: lat, west_km: 15, east_km: 15, south_km: 15, north_km: 15 },
    dx: null,
    snap_distance_m: 100,
    volumes_m3: [1e5, 1e6, 1e7],
    flow_type: "lahar",
    c1: null,
    c2: null,
    diagonal: "corrected",
    flow_directions: "laharz",
    stream_threshold: 1000,
    sea_level_m: 0,
    level_step_m: 1,
    scatter: newScatter(),
  };
}

export function loadDraft(): LaharDraft | null {
  try {
    const draft = JSON.parse(localStorage.getItem(DRAFT_KEY) ?? "null") as LaharDraft | null;
    if (draft) {
      draft.deposit ??= newDeposit(); // saved before lahars could start at a deposit
      draft.scatter ??= newScatter(); // saved before the chance could be calculated
    }
    return draft;
  } catch {
    return null; // damaged: start over
  }
}

export function saveDraft(d: LaharDraft): void {
  localStorage.setItem(DRAFT_KEY, JSON.stringify(d));
}

export const lastLahar = {
  get: () => localStorage.getItem(LAST_KEY),
  set: (id: string) => localStorage.setItem(LAST_KEY, id),
  forget: (id: string) => { if (localStorage.getItem(LAST_KEY) === id) localStorage.removeItem(LAST_KEY); },
};

/** Whether a place lies on the terrain. */
export function onTerrain(p: PreviewMeta, lon: number, lat: number): boolean {
  const b = p.bounds_lonlat;
  return !b || (lon >= b[0] && lon <= b[2] && lat >= b[1] && lat <= b[3]);
}

/** Settings as the API reads them. */
export function toRequest(d: LaharDraft): LaharRequest {
  const { start, cone, points, deposit, area, volumes_m3, scatter, fit: _, ...rest } = d;
  // without a run, a preview still shows the streams
  const source = start === "deposit" && deposit.simulation_id ? deposit : null;
  const custom = d.flow_type === "custom";
  return {
    ...rest,
    schema_version: 1,
    domain: area,
    energy_cone: start === "cone" ? cone : null,
    points: start === "points" ? points : [],
    source,
    volumes_m3: source ? [] : volumes_m3,
    uncertainty: scatter.on
      ? { samples: scatter.samples, section_factor: ownScatter(d) ? scatter.section_factor : null, area_factor: ownScatter(d) ? scatter.area_factor : null }
      : null,
    c1: custom ? d.c1 : null,
    c2: custom ? d.c2 : null,
  };
}

/** The settings of a saved lahar as a draft, or null when they name no place. */
export function toDraft(r: LaharRequest): LaharDraft | null {
  const { schema_version: _, energy_cone: cone, source, points, volumes_m3: volumes, domain, dx, uncertainty, ...rest } = r;
  const at = cone ?? points?.[0];
  const lon = domain?.center_lon ?? at?.lon;
  const lat = domain?.center_lat ?? at?.lat;
  if (lon == null || lat == null) return null;
  const fresh = newDraft(r.dem_id, { lon, lat });
  return {
    ...fresh, ...rest,
    start: source ? "deposit" : points?.length ? "points" : "cone",
    cone: cone ?? fresh.cone,
    points: points ?? [],
    deposit: source ? { ...fresh.deposit, ...source } : fresh.deposit,
    volumes_m3: volumes?.length ? volumes : fresh.volumes_m3,
    area: { ...fresh.area, ...domain, center_lon: lon, center_lat: lat },
    dx: dx ?? null,
    scatter: uncertainty
      ? { on: true, samples: uncertainty.samples, own: uncertainty.section_factor != null, section_factor: uncertainty.section_factor ?? null, area_factor: uncertainty.area_factor ?? null }
      : fresh.scatter,
  };
}

/** Settings of a preview; the name and the uncertainty change nothing in it. */
export function toPreview(d: LaharDraft): LaharPreviewRequest {
  return { ...toRequest(d), name: "Preview", uncertainty: null };
}

/** What the streams depend on. A preview of the same area answers in seconds. */
export function areaKey(d: LaharDraft): string {
  const onTop = d.start === "deposit" && d.deposit.add_deposit_to_terrain ? d.deposit.simulation_id : "";
  return JSON.stringify([d.dem_id, d.area, d.dx, d.flow_directions, onTop]);
}

export function coefficients(d: LaharDraft): [number, number] {
  return d.flow_type === "custom" ? [d.c1 ?? 0, d.c2 ?? 0] : COEFFICIENTS[d.flow_type];
}

export interface CellCount {
  dx: number;
  nx: number;
  ny: number;
  cells: number;
}

/** Cells of the area, counted as the server does. */
export function cellCount(d: LaharDraft, dem: Dem | undefined): CellCount | null {
  const dx = d.dx ?? (dem?.info ? Math.max(Math.round(dem.info.res_m * 100) / 100, MIN_DX) : null);
  if (!dx) return null;
  const side = (a: number, b: number) => Math.max(Math.round(((a + b) * 1000) / dx), 8);
  const nx = side(d.area.west_km, d.area.east_km);
  const ny = side(d.area.south_km, d.area.north_km);
  return { dx, nx, ny, cells: nx * ny };
}
