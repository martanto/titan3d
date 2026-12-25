// The lahar being set up. It persists in this browser, separate from the scenario.
import type { Dem, LaharPreviewRequest, LaharRequest, MeasuringPoint } from "../api/client";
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

/** The cone and the points are both kept, so that switching between them loses nothing. */
export interface LaharDraft extends Omit<LaharRequest, "schema_version" | "energy_cone" | "points" | "domain" | "volumes_m3" | "dx"> {
  start: "cone" | "points";
  cone: EnergyCone;
  points: MeasuringPoint[];
  /** Always has its own centre: moving the apex or a point then keeps the streams. */
  area: Domain & { center_lon: number; center_lat: number };
  volumes_m3: number[];
  /** Null: the resolution of the DEM. */
  dx: number | null;
}

export function newDraft(demId: string, summit: { lon: number; lat: number }): LaharDraft {
  const [lon, lat] = [Number(summit.lon.toFixed(6)), Number(summit.lat.toFixed(6))];
  return {
    name: "Lahar",
    dem_id: demId,
    start: "cone",
    cone: { lon, lat, hl: 0.2, extra_height_m: 0, search_radius_m: 0 },
    points: [],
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
  };
}

export function loadDraft(): LaharDraft | null {
  try {
    return JSON.parse(localStorage.getItem(DRAFT_KEY) ?? "null") as LaharDraft | null;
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
  const { start, cone, points, area, ...rest } = d;
  const custom = d.flow_type === "custom";
  return {
    ...rest,
    schema_version: 1,
    domain: area,
    energy_cone: start === "cone" ? cone : null,
    points: start === "points" ? points : [],
    c1: custom ? d.c1 : null,
    c2: custom ? d.c2 : null,
  };
}

/** The settings of a saved lahar as a draft, or null when they name no place. */
export function toDraft(r: LaharRequest): LaharDraft | null {
  const { schema_version: _, energy_cone: cone, points, domain, dx, ...rest } = r;
  const at = cone ?? points?.[0];
  const lon = domain?.center_lon ?? at?.lon;
  const lat = domain?.center_lat ?? at?.lat;
  if (lon == null || lat == null) return null;
  const fresh = newDraft(r.dem_id, { lon, lat });
  return {
    ...fresh, ...rest,
    start: points?.length ? "points" : "cone",
    cone: cone ?? fresh.cone,
    points: points ?? [],
    area: { ...fresh.area, ...domain, center_lon: lon, center_lat: lat },
    dx: dx ?? null,
  };
}

/** Settings of a preview; the name changes nothing in it. */
export function toPreview(d: LaharDraft): LaharPreviewRequest {
  return { ...toRequest(d), name: "Preview" };
}

/** What the streams depend on. A preview of the same area answers in seconds. */
export function areaKey(d: LaharDraft): string {
  return JSON.stringify([d.dem_id, d.area, d.dx, d.flow_directions]);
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
