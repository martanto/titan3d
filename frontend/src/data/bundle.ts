// Decoding of the quantised, zlib-compressed bundles produced by
// backend/src/titan3d/core/export.py (viewer_bundle / terrain_preview).
import { call, type DepositSource, type LaharRequest } from "../api/client";

export interface SourceMeta {
  kind: "pile" | "flux";
  x: number;
  y: number;
  lon: number;
  lat: number;
  radius: number;
  radius_minor?: number | null;
  orientation_deg?: number;
  speed?: number;
  direction_deg?: number;
  height?: number;
  shape?: "paraboloid" | "cylinder";
  influx?: number;
  start?: number;
  duration?: number;
  /** Absent in runs made before vent profiles existed; those were constant. */
  profile?: "linear-decay" | "constant";
  solid_fraction?: number | null;
}

export interface FrameStat {
  t: number;
  steps: number;
  vol: number;
  vol_out: number | null;
  released_m3: number;
  hmax: number;
  umax: number;
  area: number;
  runout: number;
  phase?: Record<string, number> | null;
}

export interface GridMeta {
  nx: number;
  ny: number;
  dx: number;
  x0: number;
  y0: number;
  crs: string | null;
  zmin: number;
  zmax: number;
}

export interface ResultMeta extends GridMeta {
  title: string;
  dem: string;
  rheology: string;
  phi_bed: number;
  phi_int: number;
  mu: number;
  xi: number;
  pressure: string;
  curvature: boolean;
  every: number;
  t_end: number;
  volume_m3: number;
  sources: SourceMeta[];
  ref: { x: number; y: number };
  grid_dx: number;
  grid_shape: [number, number];
  steps: number;
  wall_time_s: number;
  stride: number;
  nframes: number;
  hmax: number;
  vmax: number;
  provenance: Record<string, unknown>;
  model?: "single-phase" | "pitman-le";
  measurements?: MeasurementResults | null;
  phase_scales?: Partial<Record<PhaseQuantity, number>>;
  phase_diagnostics?: Record<string, number> | null;
  titan2d_method?: {
    profile: string;
    length_m: number;
    height_m: number;
    dry_depth_m: number;
    gravity_m_s2: number;
    dt_min_s: number;
    dt_max_s: number;
    max_step_mass_residual_m3: number;
    boundary_removed_m3: number;
    clipped_volume_m3?: number;
    /** Adaptive mesh only. */
    coarsest_cell_m?: number;
    max_cells?: number;
    mean_cells?: number;
    regrids?: number;
  } | null;
  native_titan2d?: {
    version: string;
    image_id: string;
    binary_sha256: string;
    cells_across_axis: number;
    threads: number;
    length_m: number;
    height_m: number;
    dry_depth_m: number;
    native_min_wet_cell_m: number | null;
    native_max_wet_cell_m: number;
    native_volume_relative_change: number;
  } | null;
}

/** Flow across lines and at points, calculated from the saved states. */
export interface MeasurementResults {
  t: number[];
  planes: { name: string; a: [number, number]; b: [number, number]; rate_m3_s: number[]; volume_m3: number[]; peak_rate_m3_s: number; total_m3: number }[];
  points: { name: string; x: number; y: number; depth_m: number[]; speed_m_s: number[]; max_depth_m: number; max_speed_m_s: number; arrival_s: number | null }[];
}

export type PhaseQuantity = "solid_depth" | "fluid_depth" | "solid_speed" | "fluid_speed" | "solid_fraction";

export interface PreviewMeta extends GridMeta {
  dem_id: string;
  name: string;
  bounds_lonlat: [number, number, number, number] | null;
  grid_bounds_lonlat: [number, number, number, number];
  res_m: number | null;
  summit: { lon: number; lat: number; z: number; x: number; y: number } | null;
}

/** Terrain heights in metres, row-major [j][i], j = 0 is the south edge. */
export interface Terrain {
  meta: GridMeta;
  bed: Float32Array;
}

export interface Preview extends Terrain {
  meta: PreviewMeta;
  valid: Uint8Array; // 1 where the DEM has data
  classes?: Uint8Array; // material map code per cell, 0 = no class
}

export interface Result extends Terrain {
  meta: ResultMeta;
  stats: FrameStat[];
  depthQ: Uint8Array; // nframes × N, sqrt-quantised depth
  speedQ: Uint8Array; // nframes × N, linear speed
  hmaxQ: Uint8Array; // N, sqrt-quantised max depth over every step
  phaseQ?: Partial<Record<PhaseQuantity, Uint8Array>>;
}

function b64(s: string): Uint8Array {
  const bin = atob(s);
  const out = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i++) out[i] = bin.charCodeAt(i);
  return out;
}

/** zlib (RFC 1950) inflate with the browser's native DecompressionStream. */
async function inflate(s: string): Promise<Uint8Array> {
  const stream = new Blob([b64(s) as BlobPart]).stream().pipeThrough(new DecompressionStream("deflate"));
  return new Uint8Array(await new Response(stream).arrayBuffer());
}

async function decodeTerrain(s: string, meta: GridMeta): Promise<Float32Array> {
  const raw = await inflate(s);
  const q = new Uint16Array(raw.buffer, raw.byteOffset, raw.byteLength / 2);
  const bed = new Float32Array(q.length);
  const span = meta.zmax - meta.zmin;
  for (let k = 0; k < q.length; k++) bed[k] = meta.zmin + (q[k] / 65535) * span;
  return bed;
}

export async function fetchJson<T>(url: string, signal?: AbortSignal): Promise<T> {
  const res = await call(url, { signal });
  if (!res.ok) {
    let detail = `${res.status} ${res.statusText}`;
    try {
      detail = (await res.json()).detail ?? detail;
    } catch {
      /* ignore */
    }
    throw new Error(detail);
  }
  return (await res.json()) as T;
}

interface RawPreview {
  meta: PreviewMeta;
  terrain: string;
  valid: string;
  classes?: string;
}

export async function loadPreview(url: string, signal?: AbortSignal): Promise<Preview> {
  const raw = await fetchJson<RawPreview>(url, signal);
  const bed = await decodeTerrain(raw.terrain, raw.meta);
  const bits = await inflate(raw.valid);
  const n = raw.meta.nx * raw.meta.ny;
  const valid = new Uint8Array(n);
  for (let k = 0; k < n; k++) valid[k] = (bits[k >> 3] >> (7 - (k & 7))) & 1;
  return { meta: raw.meta, bed, valid, classes: raw.classes ? await inflate(raw.classes) : undefined };
}

/** A starting point of a lahar, as the server places it. */
export interface LaharPoint {
  name: string;
  lon: number;
  lat: number;
  x: number;
  y: number;
  elevation_m: number;
  upstream_km2: number;
  on_stream: boolean;
  moved_m: number;
  /** Deposit of the Titan3D run that drains through this point. */
  deposit_m3?: number;
}

/** The Titan3D run whose deposit feeds a lahar. */
export interface LaharSource extends Required<DepositSource> {
  title: string;
  dem: string;
  time_s: number;
  deposit_m3: number;
  deposit_in_area_m3: number;
  /** What drains through the starting points. */
  deposit_upstream_m3: number;
}

export interface LaharPreviewMeta extends GridMeta {
  dem_id: string;
  /** The grid of the calculation; the map shows it with larger cells. */
  grid: { nx: number; ny: number; dx: number };
  stream_threshold_km2: number;
  energy_cone: { hl: number; area_km2: number; apex_lon: number; apex_lat: number } | null;
  source: LaharSource | null;
  points: LaharPoint[];
  /** Why lahars cannot start with these settings. */
  problem: string | null;
  warnings: string[];
}

/** Terrain, streams and energy cone of a lahar area. */
export interface LaharArea extends Terrain {
  meta: LaharPreviewMeta;
  streams: Uint8Array; // 1 where a stream crosses the cell
  proximal: Uint8Array | null; // 1 inside the energy cone
}

export interface RawLaharArea {
  meta: LaharPreviewMeta;
  terrain: string;
  streams: string;
  proximal: string | null;
}

export async function decodeLaharArea(raw: RawLaharArea): Promise<LaharArea> {
  const [bed, streams, proximal] = await Promise.all([
    decodeTerrain(raw.terrain, raw.meta), inflate(raw.streams), raw.proximal ? inflate(raw.proximal) : null,
  ]);
  return { meta: raw.meta, bed, streams, proximal };
}

/** The zone of one volume from one starting point. */
export interface LaharFlow {
  point: string;
  /** Share of the deposit, when a Titan3D run feeds the lahar. */
  fraction?: number;
  volume_m3: number;
  area_km2: number;
  area_limit_km2: number;
  section_limit_m2: number;
  length_km: number;
  stop: "area" | "sea" | "edge";
  /** Cross-sections that met the edge of the terrain. */
  cut_sections: number;
  complete: boolean;
}

/** What the chance of a lahar is based on. */
export interface LaharChance {
  /** Lahars for each starting point and size. */
  samples: number;
  /** Factors of error of the two LaharZ equations, for one standard deviation. */
  section_factor: number;
  area_factor: number;
  /** False when the user set the factors. */
  published: boolean;
  levels_percent: number[];
  /** Area with at least each of `levels_percent`, in the order of `volumes`. */
  sizes: { fraction?: number; volume_m3?: number; area_km2: number[] }[];
  /** Share of the samples that the terrain edge cut off, for each of `flows`. */
  cut_off: number[];
}

/** The summary of a finished lahar, on the grid of the map. */
export interface LaharResultMeta extends GridMeta {
  title: string;
  dem: string;
  /** The grid of the calculation; the map shows it with cells `stride` times larger. */
  grid: { nx: number; ny: number; dx: number };
  stride: number;
  flow_type: LaharRequest["flow_type"];
  c1: number;
  c2: number;
  diagonal: LaharRequest["diagonal"];
  flow_directions: LaharRequest["flow_directions"];
  /** Smallest first. Ground that several lahars cover counts once. */
  volumes: { fraction?: number; volume_m3: number; area_km2: number }[];
  source: LaharSource | null;
  energy_cone: { hl: number; area_km2: number; apex_lon: number; apex_lat: number } | null;
  points: LaharPoint[];
  flows: LaharFlow[];
  complete: number;
  /** Null when the lahar ran without uncertainty. */
  uncertainty: LaharChance | null;
  /** Whether the run kept its channels, which cross-sections need. Not before 1.3.0. */
  sections?: boolean;
  warnings: string[];
  provenance: Record<string, unknown>;
}

/** Terrain, streams, energy cone and zones of a finished lahar. */
export interface LaharResult extends Terrain {
  meta: LaharResultMeta;
  streams: Uint8Array;
  proximal: Uint8Array | null;
  /** Cells of each of `meta.flows`, in ascending order. A cell counts when any part of it is covered. */
  flows: Uint32Array[];
  /** Whole percent for each of `meta.volumes`: rounded down, but at least 1 where any sample came. */
  chance: Uint8Array[] | null;
}

export async function loadLaharResult(url: string, signal?: AbortSignal): Promise<LaharResult> {
  const raw = await fetchJson<Omit<RawLaharArea, "meta"> & { meta: LaharResultMeta; flows: string[]; chance: string[] | null }>(url, signal);
  const [bed, streams, proximal, flows, chance] = await Promise.all([
    decodeTerrain(raw.terrain, raw.meta), inflate(raw.streams), raw.proximal ? inflate(raw.proximal) : null,
    Promise.all(raw.flows.map(async (f) => {
      const bytes = await inflate(f);
      return new Uint32Array(bytes.buffer, bytes.byteOffset, bytes.byteLength / 4);
    })),
    raw.chance ? Promise.all(raw.chance.map(inflate)) : null,
  ]);
  return { meta: raw.meta, bed, streams, proximal, flows, chance };
}

/** Areas [km²] that only the flow, only the lahars and both cover. */
export interface CombinedAreas {
  flow_only_km2: number;
  lahar_only_km2: number;
  both_km2: number;
}

/** A Titan3D run on the grid of a lahar's result. */
export interface Combined {
  meta: {
    simulation: { id: string; title: string; dem: string; time_s: number };
    feeds_lahar: boolean;
    threshold_m: number;
    areas: CombinedAreas;
    areas_by_size: (CombinedAreas & { fraction?: number; volume_m3?: number })[];
    warnings: string[];
    hmax: number;
  };
  /** Largest depth of the flow, sqrt-quantised to `meta.hmax`. */
  depthQ: Uint8Array;
  /** 0 none, 1 flow only, 2 lahar only, 3 both. */
  classes: Uint8Array;
}

export async function loadCombined(url: string, signal?: AbortSignal): Promise<Combined> {
  const raw = await fetchJson<{ meta: Combined["meta"]; depth: string; classes: string }>(url, signal);
  const [depthQ, classes] = await Promise.all([inflate(raw.depth), inflate(raw.classes)]);
  return { meta: raw.meta, depthQ, classes };
}

interface RawResult {
  meta: ResultMeta;
  stats: FrameStat[];
  terrain: string;
  depth: string;
  speed: string;
  hmaxField: string;
  phase_fields?: Partial<Record<PhaseQuantity, string>>;
}

export async function loadResult(url: string, signal?: AbortSignal): Promise<Result> {
  const raw = await fetchJson<RawResult>(url, signal);
  const [bed, depthQ, speedQ, hmaxQ] = await Promise.all([
    decodeTerrain(raw.terrain, raw.meta),
    inflate(raw.depth),
    inflate(raw.speed),
    inflate(raw.hmaxField),
  ]);
  const phaseQ = raw.phase_fields
    ? Object.fromEntries(await Promise.all(Object.entries(raw.phase_fields).map(async ([name, data]) => [name, await inflate(data)])))
    : undefined;
  return { meta: raw.meta, stats: raw.stats, bed, depthQ, speedQ, hmaxQ, phaseQ };
}

/** Lookup tables from quantised bytes to physical values. */
export function depthTable(hmax: number): Float32Array {
  const t = new Float32Array(256);
  for (let q = 0; q < 256; q++) t[q] = (q / 255) ** 2 * hmax;
  return t;
}

export function speedTable(vmax: number): Float32Array {
  const t = new Float32Array(256);
  for (let q = 0; q < 256; q++) t[q] = (q / 255) * vmax;
  return t;
}
