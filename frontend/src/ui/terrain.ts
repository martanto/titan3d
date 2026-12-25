// Shows a DEM preview with a scenario's sources and domain on the stage.
import { api, type DischargeLine, type MeasuringPoint, type Scenario } from "../api/client";
import { store, type SavedScenario } from "../app/store";
import { classColours, classTexels } from "../scene/classes";
import { loadPreview, type Preview } from "../data/bundle";
import { toLonLat, toUtm, utmCrsFor } from "../geo/utm";
import type { DomainBox, Gauge, Marker, PickInfo, SurfaceKind } from "../scene/engine";
import { lonLat, num } from "./format";
import type { ProbeRows, Stage } from "./stage";

/** The DEM's material map, as last read from the server. */
export function materialOf(demId: string | null | undefined) {
  return store.dems.find((d) => d.id === demId)?.info?.material ?? null;
}

/** Codes of the material map and their colours, in ascending order. */
export function mapColours(p: Preview): Map<number, string> {
  const shares = materialOf(p.meta.dem_id)?.shares;
  return classColours(shares ? Object.keys(shares).map(Number) : [...new Set(p.classes)].filter((c) => c > 0));
}

function drawTerrain(stage: Stage, p: Preview): void {
  stage.scene.setTerrain(p, p.valid);
  if (p.classes) stage.scene.setClasses(classTexels(p.classes, mapColours(p)));
  showClassLegend(stage, p);
  stage.applySurface();
}

function showClassLegend(stage: Stage, p: Preview, s?: SavedScenario): void {
  const used = new Map((s?.material?.bed_classes ?? []).map((c) => [c.code, c]));
  stage.setClassLegend(p.classes ? [...mapColours(p)].map(([code, colour]) => {
    const c = used.get(code);
    return { colour, text: `${c?.name || `Class ${code}`}${c ? ` · ${c.phi_bed_deg}°` : ""}` };
  }) : []);
}

export async function ensurePreview(stage: Stage, demId: string, signal?: AbortSignal): Promise<Preview> {
  signal?.throwIfAborted();
  if (store.preview && store.previewFor === demId) {
    if (stage.scene.gridMeta !== store.preview.meta) drawTerrain(stage, store.preview);
    return store.preview;
  }
  stage.showMessage("loading", "Loading terrain…", "Reprojecting the DEM preview to its local UTM zone.");
  const p = await loadPreview(`${api.demPreviewUrl(demId, 1024)}&map=${materialOf(demId)?.sha256.slice(0, 12) ?? ""}`, signal);
  signal?.throwIfAborted();
  store.preview = p;
  store.previewFor = demId;
  drawTerrain(stage, p);
  stage.hideMessage();
  return p;
}

/** What places the domain of a scenario or a lahar. */
type Anchored = Pick<SavedScenario, "domain" | "piles" | "flux_sources">;

export function anchorOf(s: Anchored): [number, number] {
  const d: Partial<NonNullable<Scenario["domain"]>> = s.domain ?? {};
  if (d.center_lon != null && d.center_lat != null) return [d.center_lon, d.center_lat];
  const src = s.piles?.[0] ?? s.flux_sources?.[0];
  return src ? [src.lon ?? 0, src.lat ?? 0] : [0, 0];
}

/** Distances [km] from the anchor of an area to its sides. */
export type Extents = Record<"west_km" | "east_km" | "south_km" | "north_km", number>;

/** Distances [km] from a place to the terrain's edges, or null when unknown. */
export function terrainReach(p: Preview, lon: number, lat: number): Extents | null {
  const b = p.meta.bounds_lonlat;
  if (!b) return null;
  const crs = utmCrsFor(lon, lat);
  const [x, y] = toUtm(crs, lon, lat);
  // The rectangle inside the DEM's four corners, which can be tilted in UTM.
  const [sw, se, nw, ne] = [[b[0], b[1]], [b[2], b[1]], [b[0], b[3]], [b[2], b[3]]].map(([a, c]) => toUtm(crs, a, c));
  let [west, east, south, north] = [Math.max(sw[0], nw[0]), Math.min(se[0], ne[0]), Math.max(sw[1], se[1]), Math.min(nw[1], ne[1])];
  if (crs === p.meta.crs) {
    const { x0, y0, dx, nx, ny } = p.meta;
    west = Math.max(west, x0 - dx / 2);
    south = Math.max(south, y0 - dx / 2);
    east = Math.min(east, x0 + (nx - 0.5) * dx);
    north = Math.min(north, y0 + (ny - 0.5) * dx);
  }
  const km = (d: number) => Math.floor((d - 50) / 100) / 10; // a little inside, in steps of 0.1 km
  return { west_km: km(x - west), east_km: km(east - x), south_km: km(y - south), north_km: km(north - y) };
}

/** Pull the sides of an area inside the terrain. Returns whether a side moved. */
export function fitArea(area: Partial<Extents>, reach: Extents | null): boolean {
  if (!reach) return false;
  let moved = false;
  for (const side of ["west_km", "east_km", "south_km", "north_km"] as const) {
    const limit = Math.max(reach[side], 0.5);
    if ((area[side] ?? Infinity) <= limit) continue;
    area[side] = limit;
    moved = true;
  }
  return moved;
}

/** Domain rectangle in the preview CRS (the run uses the anchor's UTM zone). */
export function domainBox(s: Anchored, crs: string): DomainBox {
  const [lon, lat] = anchorOf(s);
  const runCrs = utmCrsFor(lon, lat);
  const d: Partial<NonNullable<Scenario["domain"]>> = s.domain ?? {};
  const [x, y] = toUtm(runCrs, lon, lat);
  const corners = [
    [x - (d.west_km ?? 6) * 1000, y - (d.south_km ?? 14) * 1000],
    [x + (d.east_km ?? 16) * 1000, y + (d.north_km ?? 6) * 1000],
  ];
  if (runCrs === crs) return { west: corners[0][0], south: corners[0][1], east: corners[1][0], north: corners[1][1] };
  const [sw, ne] = corners.map(([cx, cy]) => toUtm(crs, ...toLonLat(runCrs, cx, cy)));
  return { west: sw[0], south: sw[1], east: ne[0], north: ne[1] };
}

/** Whether an offset from a source's centre [m] lies inside its footprint. */
export function inFootprint(s: { radius: number; radius_minor?: number | null; orientation_deg?: number }, dx: number, dy: number): boolean {
  const az = ((s.orientation_deg ?? 0) * Math.PI) / 180;
  const along = dx * Math.sin(az) + dy * Math.cos(az);
  const across = dx * Math.cos(az) - dy * Math.sin(az);
  return Math.hypot(along / s.radius, across / (s.radius_minor ?? s.radius)) <= 1;
}

export function markersOf(s: SavedScenario, crs: string, selected: number): Marker[] {
  const out: Marker[] = [];
  (s.piles ?? []).forEach((p, i) => {
    const [x, y] = toUtm(crs, p.lon ?? 0, p.lat ?? 0);
    out.push({ kind: "pile", x, y, radius: p.radius ?? 300, radiusMinor: p.radius_minor, orientation: p.orientation_deg, selected: i === selected });
  });
  const np = s.piles?.length ?? 0;
  (s.flux_sources ?? []).forEach((f, i) => {
    const [x, y] = toUtm(crs, f.lon ?? 0, f.lat ?? 0);
    out.push({ kind: "flux", x, y, radius: f.radius ?? 100, radiusMinor: f.radius_minor, orientation: f.orientation_deg, selected: np + i === selected });
  });
  return out;
}

export function gaugesOf(s: SavedScenario, crs: string, selected?: DischargeLine | MeasuringPoint): Gauge[] {
  const m = s.measurements;
  return [
    ...(m?.planes ?? []).map((l) => ({ points: [toUtm(crs, l.a.lon, l.a.lat), toUtm(crs, l.b.lon, l.b.lat)], selected: l === selected })),
    ...(m?.points ?? []).map((p) => ({ points: [toUtm(crs, p.lon, p.lat)], selected: p === selected })),
  ];
}

export function showScenario(stage: Stage, s: SavedScenario, preview: Preview, selected = -1, gauge?: DischargeLine | MeasuringPoint): void {
  const crs = preview.meta.crs ?? "EPSG:32749";
  stage.scene.setMarkers(markersOf(s, crs, selected), domainBox(s, crs), gaugesOf(s, crs, gauge));
  showClassLegend(stage, preview, s);
}

export function terrainProbe(preview: Preview): (p: PickInfo) => ProbeRows | null {
  return (p) => {
    const crs = preview.meta.crs;
    if (!crs || !preview.valid[p.k]) return null;
    const [lon, lat] = toLonLat(crs, p.x, p.y);
    return [
      ["Easting", `${num(p.x)} m`],
      ["Northing", `${num(p.y)} m`],
      ["Position", lonLat(lon, lat)],
      ["Elevation", `${num(p.z)} m a.s.l.`],
      ...(preview.classes ? [["Surface class", preview.classes[p.k] ? String(preview.classes[p.k]) : "none"] as [string, string]] : []),
    ];
  };
}

export function surfaceNote(kind: SurfaceKind): string {
  if (kind === "classes") return "coloured by the surface classes of the material map, grey where there is no class, lit from the north-west";
  return kind === "natural"
    ? "natural-colour relief synthesised from the DEM (elevation, slope and curvature; not imagery), lit from the north-west"
    : "greyscale hillshade lit from the north-west";
}

/** Bed friction as text: one angle, or one for each surface class. */
export function bedFriction(mat: Partial<NonNullable<SavedScenario["material"]>>): string {
  const all = mat.bed_classes ?? [];
  const other = `${mat.phi_bed_deg ?? 24}°`;
  if (!all.length) return other;
  const angles = all.map((c) => c.phi_bed_deg);
  const list = all.length > 6
    ? `${all.length} surface classes from ${Math.min(...angles)}° to ${Math.max(...angles)}°`
    : all.map((c) => `${c.name || `class ${c.code}`} ${c.phi_bed_deg}°`).join(", ");
  return `${list}; ${other} elsewhere`;
}

export function terrainCaption(preview: Preview, kind: SurfaceKind): string {
  const m = preview.meta;
  const res = m.res_m ? `${num(m.res_m, 1)} m source resolution, ` : "";
  return `Terrain: ${m.name} (${m.crs}), ${res}preview at ${num(m.dx)} m. Elevation ${num(m.zmin)}–${num(m.zmax)} m a.s.l.; ${surfaceNote(kind)}, with contours.`;
}
