// Lahar view: terrain and area, starting points, volumes, method. It needs no simulation.
//
// The map shows the whole terrain with the area on it, or, once its streams are known, the
// area alone. Finding the streams can take a minute, so only a button starts it. After
// that, other settings update the map by themselves.
import { api, type Dem, type MeasuringPoint } from "../api/client";
import {
  MAX_POINTS, MAX_VOLUMES, MIN_DX, areaKey, cellCount, coefficients, lastLahar, loadDraft, newDraft, onTerrain, saveDraft,
  toPreview, toRequest, type FlowType, type LaharDraft,
} from "../app/lahar";
import { server } from "../app/server";
import { store } from "../app/store";
import { decodeLaharArea, type LaharArea, type LaharPoint, type Preview } from "../data/bundle";
import { toLonLat, toUtm } from "../geo/utm";
import { laharTexels } from "../scene/lahar";
import type { MapPoint, PickInfo } from "../scene/engine";
import { DemPicker, firstTerrain } from "./dem-picker";
import { debounce, h, icon, kids, toast } from "./dom";
import { Fields, hasInvalid, keepInput, seg } from "./fields";
import { lonLat, num } from "./format";
import { Folds } from "./section";
import type { MapKey, ProbeRows, Stage } from "./stage";
import { domainBox, ensurePreview, fitArea, surfaceNote, terrainCaption, terrainProbe, terrainReach } from "./terrain";

/** What the next click on the map places. */
type Target = { kind: "apex" } | { kind: "centre" } | { kind: "add" } | { kind: "move"; point: MeasuringPoint };

/** Streams and starting points on the map, and the settings they belong to. */
interface Shown {
  settings: string;
  area: string;
  data: LaharArea;
}

const FLOW_NAMES: Record<FlowType, string> = { lahar: "Lahar", debris: "Debris flow", pyroclastic: "Pyroclastic flow", custom: "Custom" };
const TABLE_ROWS = 10;
const SIDES = [["West", "west_km"], ["East", "east_km"], ["South", "south_km"], ["North", "north_km"]] as const;

const folds = new Folds(["start"]);
// Kept while the page is loaded, so that coming back to this view needs no new search.
let shown: Shown | null = null;

const million = (v: number) => `${num(v / 1e6, 1)} million`;
/** Volume as typed: 1e6, 2.5e5. */
const typed = (v: number) => (v >= 1e4 ? v.toExponential().replace("e+", "e") : String(v));

/** An area with enough decimals for small ones: 0.034, 2.35, 566.3 km². */
const km2Text = (v: number) => `${num(v, v < 0.1 ? 3 : v < 100 ? 2 : 1)} km²`;

const volumeText = (v: number) => (v >= 1e5 ? `${v / 1e6} million m³` : `${num(v)} m³`);

function volumesText(volumes: number[]): string {
  const sorted = [...volumes].sort((a, b) => a - b);
  if (sorted.length === 1) return volumeText(sorted[0]);
  if (sorted.length <= 3 && sorted[0] >= 1e5) return `${sorted.map((v) => v / 1e6).join(", ")} million m³`;
  return `${volumeText(sorted[0])} to ${volumeText(sorted[sorted.length - 1])}`;
}

export function mountLaharSetup(stage: Stage, panel: HTMLElement): () => void {
  let disposed = false;
  let draft: LaharDraft | null = loadDraft();
  let demLoad: AbortController | null = null;
  let target: Target | null = null;
  let busy: { area: string; started: number } | null = null;
  let ticking = 0;
  /** The last preview that failed. Other settings may work, so its message goes with them. */
  let failure: { settings: string; message: string } | null = null;
  let runError: string | null = null;
  let submitting = false;
  let onMap: "terrain" | LaharArea | null = null;
  const d = (): LaharDraft => draft!;
  const pointIds = new WeakMap<MeasuringPoint, number>();
  let nextPointId = 0;

  const fields = new Fields(changed, refresh);
  const picker = new DemPicker({
    demId: () => draft?.dem_id,
    select: selectDem,
    render,
    uploadFailed: (message) => { runError = message; render(); },
    disposed: () => disposed,
  });

  const currentDem = () => store.dems.find((x) => x.id === draft?.dem_id && x.status === "ready");
  const terrain = (): Preview | null => (store.preview && store.previewFor === draft?.dem_id ? store.preview : null);
  const settingsKey = () => JSON.stringify(toPreview(d()));
  /** The streams of the current area, perhaps with starting points of earlier settings. */
  const area = (): LaharArea | null => (shown && draft && shown.area === areaKey(d()) ? shown.data : null);
  const upToDate = () => Boolean(area()) && shown!.settings === settingsKey();

  // ------------------------------------------------------------- changes
  /** Store a change, then show what follows from it. `structural` draws the form again. */
  function changed(structural = false): void {
    runError = null;
    saveDraft(d());
    if (structural) render();
    else refresh();
    drawMap();
    update();
  }

  /** Update the starting points after a pause, once the streams of the area are known. */
  const update = debounce(() => {
    if (!disposed && area() && !upToDate() && !failed()) void findStreams();
  }, 900);

  const failed = () => (failure?.settings === settingsKey() ? failure.message : null);

  /** Why the server cannot calculate these settings. */
  function blocked(): string | null {
    if (!server.up) return "Waiting for the server.";
    if (hasInvalid(panel)) return "Correct the highlighted fields.";
    if (!terrain()) return "Select a ready terrain.";
    return null;
  }

  function overLimit(): boolean {
    const grid = cellCount(d(), currentDem());
    const limit = server.capabilities?.limits.max_lahar_cells;
    return Boolean(grid && limit && grid.cells > limit);
  }

  // ------------------------------------------------------------- preview
  async function findStreams(): Promise<void> {
    if (busy || blocked() || overLimit()) return;
    const settings = settingsKey();
    const key = areaKey(d());
    busy = { area: key, started: Date.now() };
    failure = null;
    ticking = window.setInterval(showElapsed, 1000);
    refresh();
    drawMap();
    try {
      const data = await decodeLaharArea(await api.previewLahar(toPreview(d())));
      shown = { settings, area: key, data };
      if (!disposed && data.meta.problem) folds.expand("start");
    } catch (e) {
      failure = { settings, message: (e as Error).message };
    }
    clearInterval(ticking);
    busy = null;
    if (disposed) return;
    refresh();
    drawMap();
    update(); // settings may have changed meanwhile
  }

  function showElapsed(): void {
    const el = panel.querySelector("#streams-elapsed");
    if (el && busy) el.textContent = ` ${num((Date.now() - busy.started) / 1000)} s`;
  }

  // ----------------------------------------------------------------- map
  /** Starting points as the server placed them, or null while they are not known. */
  function placed(): LaharPoint[] | null {
    const data = area();
    if (!data) return null;
    // the points of an energy cone stay until the new ones arrive; own points move at once
    if (!upToDate() && (d().start === "points" || JSON.parse(shown!.settings).energy_cone === null)) return null;
    return data.meta.points;
  }

  function mapPoints(crs: string): MapPoint[] {
    const out: MapPoint[] = [];
    const known = placed();
    if (d().start === "cone") {
      const cone = area() && upToDate() ? area()!.meta.energy_cone : null;
      const [x, y] = toUtm(crs, cone?.apex_lon ?? d().cone.lon, cone?.apex_lat ?? d().cone.lat);
      out.push({ kind: "apex", x, y, label: "Apex", selected: target?.kind === "apex" });
      // only the points in the table get a name: there can be hundreds
      largestFirst(known ?? []).forEach((p, i) => out.push({ kind: "start", x: p.x, y: p.y, label: i < TABLE_ROWS ? p.name : undefined }));
      return out;
    }
    for (const p of d().points) {
      const at = known?.find((q) => q.name === p.name);
      const [x, y] = at ? [at.x, at.y] : toUtm(crs, p.lon, p.lat);
      out.push({ kind: "start", x, y, label: p.name, selected: target?.kind === "move" && target.point === p });
    }
    return out.sort((a, b) => Number(b.selected) - Number(a.selected));
  }

  function targetText(): string {
    switch (target?.kind) {
      case "apex": return "Click the map to place the apex";
      case "centre": return "Click the map to place the centre of the area";
      case "add": return "Click the map to add starting points";
      case "move": return `Click the map to move ${target.point.name}`;
      default: return "";
    }
  }

  function drawMap(): void {
    const whole = terrain();
    if (disposed || !draft || !whole) return;
    // the centre is placed on the whole terrain, because the new area can lie outside the old one
    const data = target?.kind === "centre" ? null : area();
    const scene = stage.scene;
    if (data) {
      if (onMap !== data) {
        const same = onMap && onMap !== "terrain" && JSON.stringify(onMap.meta.grid) === JSON.stringify(data.meta.grid);
        if (!same) {
          scene.setMarkers([]);
          scene.setTerrain(data);
          stage.setSurfaceContext("data"); // grey, so that streams and cone keep their colour
          stage.setProbe(areaProbe);
        }
        scene.setOverlay(laharTexels(data));
        onMap = data;
      }
    } else {
      const box = domainBox({ domain: d().area }, whole.meta.crs ?? "EPSG:32749");
      if (onMap !== "terrain") {
        void ensurePreview(stage, d().dem_id); // already loaded: draws it at once
        stage.setSurfaceContext("terrain");
        stage.setProbe(terrainProbe(whole));
        scene.focus(box);
        onMap = "terrain";
      }
      scene.setMarkers([], box);
    }
    scene.setPoints(mapPoints(scene.crs ?? "EPSG:32749"));
    stage.setMapKey(mapKey(data));
    const badges = [];
    if (busy) badges.push({ text: busy.area === shown?.area ? "Updating the starting points" : "Finding the streams" });
    if (target) badges.push({ text: targetText() });
    stage.setBadges(badges);
    drawCaption();
  }

  function mapKey(data: LaharArea | null): MapKey {
    const cone = d().start === "cone";
    const points = cone ? (placed()?.length ?? 0) : d().points.length;
    return [
      ...(data ? [{ symbol: "line", colour: "var(--stream)", text: `Stream, over ${thresholdText()} upstream` } as const] : []),
      ...(data?.proximal && cone ? [{ symbol: "area", colour: "var(--cone)", text: "Energy cone" } as const] : []),
      ...(cone ? [{ symbol: "apex", colour: "var(--start)", text: "Apex of the energy cone" } as const] : []),
      ...(points ? [{ symbol: "point", colour: "var(--start)", text: "Starting point" } as const] : []),
    ];
  }

  function drawCaption(): void {
    const whole = terrain();
    if (!whole) return;
    const data = onMap === "terrain" ? null : (onMap as LaharArea | null);
    if (!data) {
      stage.setCaption(`${terrainCaption(whole, stage.scene.surface)} Dashed box: area of the lahars.`, "Lahar setup.");
      return;
    }
    const { grid, energy_cone: cone, points } = data.meta;
    const start = d().start === "cone" && cone
      ? ` Energy cone with H/L ${cone.hl}: ${km2Text(cone.area_km2)}. ${points.length} starting points, where streams leave the cone.`
      : d().points.length ? ` ${d().points.length} starting point${d().points.length === 1 ? "" : "s"}.` : "";
    stage.setCaption(
      `Streams of ${whole.meta.name} (${data.meta.crs}) with more than ${thresholdText()} upstream, on a grid of ${num(grid.dx, 1)} m.${start} Terrain: ${surfaceNote(stage.scene.surface)}, with contours.`,
      "Lahar setup.",
    );
  }

  function areaProbe(p: PickInfo): ProbeRows | null {
    const data = area();
    const crs = data?.meta.crs;
    if (!data || !crs) return null;
    const near = 10 * (stage.scene.planMetresPerPixel() ?? data.meta.dx);
    const start = (placed() ?? []).find((q) => Math.hypot(q.x - p.x, q.y - p.y) < near);
    return [
      ["Position", lonLat(...toLonLat(crs, p.x, p.y))],
      ["Elevation", `${num(p.z)} m a.s.l.`],
      ...(data.streams[p.k] ? [["Stream", "yes"] as [string, string]] : []),
      ...(data.proximal && d().start === "cone" ? [["Energy cone", data.proximal[p.k] ? "inside" : "outside"] as [string, string]] : []),
      ...(start ? [["Starting point", start.name], ["Upstream area", `${km2Text(start.upstream_km2)}`]] as [string, string][] : []),
    ];
  }

  function pick(p: PickInfo): void {
    const crs = stage.scene.crs;
    if (!crs || !target || !draft) return;
    if (onMap === "terrain" && !terrain()?.valid[p.k]) return;
    const [lon, lat] = toLonLat(crs, p.x, p.y);
    const at = { lon: Number(lon.toFixed(6)), lat: Number(lat.toFixed(6)) };
    if (target.kind === "add") {
      addPoint(at);
      if (d().points.length >= MAX_POINTS) target = null;
    } else {
      if (target.kind === "apex") Object.assign(d().cone, at);
      else if (target.kind === "centre") Object.assign(d().area, { center_lon: at.lon, center_lat: at.lat });
      else Object.assign(target.point, at);
      target = null;
    }
    changed(true);
  }

  // ------------------------------------------------------------- terrain
  async function selectDem(dem: Dem): Promise<void> {
    demLoad?.abort();
    demLoad = new AbortController();
    const signal = demLoad.signal;
    try {
      const p = await ensurePreview(stage, dem.id, signal);
      if (disposed || signal.aborted) return;
      const s = p.meta.summit;
      if (!s) throw new Error("This terrain has no heights.");
      if (!draft || !onTerrain(p.meta, draft.area.center_lon, draft.area.center_lat)) {
        const old = draft;
        const fresh = newDraft(dem.id, s);
        draft = old ? { ...old, dem_id: dem.id, cone: { ...old.cone, lon: fresh.cone.lon, lat: fresh.cone.lat }, points: [], area: fresh.area } : fresh;
        fitArea(draft.area, reach(p));
        if (old) toast("The area and the apex moved to the highest point of this terrain.");
      }
      draft.dem_id = dem.id;
      target = null;
      failure = null;
      onMap = null;
      stage.setTerrainLabel(`Terrain: ${dem.name}`);
      changed(true);
      store.emit();
    } catch (e) {
      if (!disposed && !signal.aborted) {
        stage.showMessage("error", "Could not load the terrain", (e as Error).message);
        refresh();
      }
    }
  }

  const reach = (p: Preview) => terrainReach(p, d().area.center_lon, d().area.center_lat);

  // ---------------------------------------------------------------- area
  function thresholdText(): string {
    const dx = cellCount(d(), currentDem())?.dx;
    const km2 = dx ? (d().stream_threshold * dx * dx) / 1e6 : NaN;
    return km2Text(km2);
  }

  function areaFields(): (HTMLElement | null)[] {
    const a = d().area;
    const native = Math.max(currentDem()?.info?.res_m ?? MIN_DX, MIN_DX);
    const finer = (currentDem()?.info?.res_m ?? MIN_DX) < MIN_DX;
    return [
      h("div", { class: "grid grid-cols-2 gap-3" },
        fields.num("Centre longitude", "°E", () => a.center_lon, (v) => (a.center_lon = v), { min: -180, max: 180 }),
        fields.num("Centre latitude", "°N", () => a.center_lat, (v) => (a.center_lat = v), { min: -90, max: 90 }),
        ...SIDES.map(([label, side]) => fields.num(label, "km", () => a[side], (v) => (a[side] = v), { min: 0.5, max: 100 }))),
      h("div", { class: "flex flex-wrap gap-2" },
        placeButton("Place centre", { kind: "centre" }, "centre"),
        h("button", { type: "button", class: "btn small", id: "fit-area", disabled: !terrain(),
          onclick: () => {
            if (terrain() && fitArea(a, reach(terrain()!))) changed(true);
            else toast("The area is already inside the terrain.");
          } }, "Keep inside the terrain")),
      seg("Cell size", [["dem", finer ? "Finest" : "As the terrain", `${num(native, 1)} m`], ["custom", "Custom", `${MIN_DX}–500 m`]],
        d().dx === null ? "dem" : "custom", (v) => {
          d().dx = v === "dem" ? null : d().dx ?? Math.ceil(native);
          changed(true);
        }),
      d().dx === null ? null : fields.num("Cell size", "m", () => d().dx!, (v) => (d().dx = v), { min: MIN_DX, max: 500, hideLabel: true }),
      h("p", { class: "hint" }, finer
        ? `This terrain is finer than ${MIN_DX} m, the smallest cell size here. Larger cells lose channels.`
        : "Larger cells lose channels. Smaller cells than the terrain's own add no detail."),
    ];
  }

  function placeButton(text: string, next: Target, key: string, pressed = target?.kind === next.kind): HTMLElement {
    return h("button", { type: "button", class: "btn small", "data-focus-key": `place-${key}`, "aria-pressed": String(pressed),
      onclick: () => { target = pressed ? null : next; render(); drawMap(); } }, icon("target"), pressed ? "Done" : text);
  }

  // ----------------------------------------------------- starting points
  function addPoint(at: { lon: number; lat: number }): void {
    const names = new Set(d().points.map((p) => p.name));
    let n = d().points.length + 1;
    while (names.has(`Point ${n}`)) n++;
    d().points.push({ name: `Point ${n}`, ...at });
  }

  const largestFirst = (points: LaharPoint[]) => [...points].sort((a, b) => b.upstream_km2 - a.upstream_km2);

  function startFields(): (HTMLElement | null)[] {
    const c = d().cone;
    const cone = d().start === "cone";
    return [
      seg("Lahars start", [["cone", "At an energy cone"], ["points", "At my points"]], d().start, (v) => {
        d().start = v;
        target = v === "points" && !d().points.length ? { kind: "add" } : null;
        changed(true);
      }),
      h("p", { class: "hint" }, cone
        ? "One lahar starts wherever a stream leaves the cone."
        : "Each point moves to the nearest stream within the snap distance."),
      ...(cone ? [
        h("div", { class: "grid grid-cols-2 gap-3" },
          fields.num("Apex longitude", "°E", () => c.lon, (v) => (c.lon = v), { min: -180, max: 180 }),
          fields.num("Apex latitude", "°N", () => c.lat, (v) => (c.lat = v), { min: -90, max: 90 }),
          fields.num("Slope H/L", "", () => c.hl, (v) => (c.hl = v), { min: 0.01, max: 2, help: "Drop height over distance. A smaller value gives a wider cone." }),
          fields.num("Height above apex", "m", () => c.extra_height_m, (v) => (c.extra_height_m = v), { min: 0, max: 5000, help: "Starts the cone higher than the ground, for example at the top of an eruption column." }),
          fields.num("Summit search", "m", () => c.search_radius_m, (v) => (c.search_radius_m = v), { min: 0, max: 5000, help: "Moves the apex to the highest ground within this distance north, south, east and west. 0 keeps it in place." }),
          thresholdField()),
        h("div", {}, placeButton("Place apex", { kind: "apex" }, "apex")),
      ] : [
        ...d().points.map(pointCard),
        h("div", { class: "flex flex-wrap gap-2" },
          h("button", { type: "button", class: "btn small", id: "add-points", "aria-pressed": String(target?.kind === "add"), disabled: d().points.length >= MAX_POINTS,
            onclick: () => { target = target?.kind === "add" ? null : { kind: "add" }; render(); drawMap(); } },
          icon(target?.kind === "add" ? "target" : "plus"), target?.kind === "add" ? "Done adding" : "Add points on the map")),
        h("div", { class: "grid grid-cols-2 gap-3" },
          fields.num("Snap distance", "m", () => d().snap_distance_m, (v) => (d().snap_distance_m = v), { min: 0, max: 5000, help: "Without a stream in reach, the lahar starts at the point itself." }),
          thresholdField()),
      ]),
      h("div", { id: "start-result", class: "grid gap-3 empty:hidden" }),
    ];
  }

  function thresholdField(): HTMLElement {
    const field = fields.num("Stream threshold", "cells", () => d().stream_threshold, (v) => (d().stream_threshold = v), { min: 1, max: 1e7, step: 1 });
    field.append(h("span", { class: "help", "data-threshold": "" }));
    return field;
  }

  function pointCard(p: MeasuringPoint, i: number): HTMLElement {
    if (!pointIds.has(p)) pointIds.set(p, ++nextPointId);
    fields.scope = `point-${pointIds.get(p)}`;
    const id = `${fields.scope}-name`;
    const moving = target?.kind === "move" && target.point === p;
    const error = h("span", { class: "error-text", id: `${id}-err` });
    const name = h("input", { id, type: "text", value: p.name, maxlength: 60, required: true, "data-committed": p.name, "aria-label": `Name of ${p.name}`, "aria-describedby": `${id}-err`,
      oninput: () => {
        const text = name.value.trim();
        error.textContent = !text ? "Enter a name." : d().points.some((x) => x !== p && x.name === text) ? "Another point has this name." : "";
        name.setAttribute("aria-invalid", String(Boolean(error.textContent)));
        name.closest(".field")?.classList.toggle("invalid", Boolean(error.textContent));
        if (error.textContent) { refresh(); return; }
        p.name = text;
        name.dataset.committed = text;
        changed();
      } });
    const card = h("div", { class: "source", "aria-current": String(moving) },
      h("div", { class: "source-head" },
        h("span", { class: "swatch start", "aria-hidden": "true" }),
        h("div", { class: "field flex-1" }, name, error),
        placeButton("Move", { kind: "move", point: p }, fields.scope, moving),
        h("button", { type: "button", class: "btn small danger", "aria-label": `Remove ${p.name}`, title: `Remove ${p.name}`,
          onclick: () => {
            d().points.splice(i, 1);
            if (moving) target = null;
            changed(true);
            panel.querySelector<HTMLButtonElement>("#add-points")?.focus({ preventScroll: true });
          } }, icon("trash"))),
      // with many points, only the one being moved shows its coordinates
      moving ? h("div", { class: "grid grid-cols-2 gap-3" },
        fields.num("Longitude", "°E", () => p.lon, (v) => (p.lon = v), { min: -180, max: 180 }),
        fields.num("Latitude", "°N", () => p.lat, (v) => (p.lat = v), { min: -90, max: 90 })) : null,
      h("p", { class: "note empty:hidden", "data-placed": String(i) }));
    fields.scope = "scenario";
    return card;
  }

  /** What the preview found. Drawn apart from the form, so that it never disturbs typing. */
  function startResult(): (HTMLElement | null)[] {
    const data = area();
    if (!data || !upToDate()) return [];
    const { points, problem, warnings, energy_cone: cone } = data.meta;
    const list = largestFirst(points);
    const table = d().start === "cone" && list.length ? h("table", { class: "measure-table" },
      h("caption", { class: "sr-only" }, "Starting points with the largest upstream area"),
      h("thead", {}, h("tr", {}, h("th", { scope: "col" }, "Point"), h("th", { scope: "col", class: "text-right" }, "Upstream"), h("th", { scope: "col", class: "text-right" }, "Elevation"))),
      h("tbody", {}, list.slice(0, TABLE_ROWS).map((p) => h("tr", {},
        h("th", { scope: "row" }, p.name), h("td", { class: "text-right" }, `${km2Text(p.upstream_km2)}`), h("td", { class: "text-right" }, `${num(p.elevation_m)} m`))))) : null;
    return [
      problem ? h("div", { class: "alert", role: "alert" }, h("strong", {}, "No lahar can start: "), problem) : null,
      cone && d().start === "cone" ? h("p", { class: "note" },
        `The cone covers ${km2Text(cone.area_km2)}. ${problem ? "" : `${points.length} stream${points.length === 1 ? " leaves" : "s leave"} it${list.length > TABLE_ROWS ? `; these ${TABLE_ROWS} have the largest upstream area:` : ":"}`}`) : null,
      table,
      table ? h("div", {}, h("button", { type: "button", class: "btn small", id: "own-points",
        onclick: () => {
          d().points = list.slice(0, MAX_POINTS).map(({ name, lon, lat }) => ({ name, lon, lat }));
          d().start = "points";
          target = null;
          changed(true);
          panel.querySelector<HTMLButtonElement>("#add-points")?.focus({ preventScroll: true });
        } }, list.length > MAX_POINTS ? `Edit the ${MAX_POINTS} largest as my points` : "Edit them as my points")) : null,
      warnings.length ? h("ul", { class: "note list-disc pl-5 grid gap-1" }, warnings.map((w) => h("li", {}, w))) : null,
    ];
  }

  // ------------------------------------------------------------- volumes
  function volumeRow(i: number): HTMLElement {
    const id = `lahar-volume-${i}`;
    const error = h("span", { class: "error-text", id: `${id}-err` });
    const input = h("input", { id, type: "text", inputmode: "decimal", autocomplete: "off", class: "text-right", value: typed(d().volumes_m3[i]), "data-committed": typed(d().volumes_m3[i]),
      "aria-label": `Volume ${i + 1} in cubic metres`, "aria-describedby": `${id}-err`,
      oninput: () => {
        const v = Number(input.value.replace(/[\s,_]/g, ""));
        error.textContent = !input.value.trim() || !(v > 0) || v > 1e10 ? "Enter a volume up to 1e10 m³, such as 2.5e5."
          : d().volumes_m3.some((x, k) => k !== i && x === v) ? "This volume is already in the list." : "";
        input.setAttribute("aria-invalid", String(Boolean(error.textContent)));
        row.classList.toggle("invalid", Boolean(error.textContent));
        if (error.textContent) { refresh(); return; }
        d().volumes_m3[i] = v;
        input.dataset.committed = input.value;
        changed();
      } });
    const row = h("li", { class: "field volume-row" },
      h("div", { class: "input-unit" }, input, h("span", {}, "m³")),
      h("span", { class: "class-share", "data-section": String(i) }),
      h("span", { class: "class-share", "data-area": String(i) }),
      h("button", { type: "button", class: "btn small danger", "aria-label": `Remove volume ${i + 1}`, title: "Remove this volume", disabled: d().volumes_m3.length <= 1,
        onclick: () => {
          d().volumes_m3.splice(i, 1);
          changed(true);
          panel.querySelector<HTMLButtonElement>("#add-volume")?.focus({ preventScroll: true });
        } }, icon("trash")),
      error);
    return row;
  }

  function volumeFields(): (HTMLElement | null)[] {
    const custom = d().flow_type === "custom";
    return [
      h("div", { class: "field inline-field" },
        h("label", { for: "flow-type" }, "Flow type"),
        h("select", { id: "flow-type",
          onchange: (e: Event) => {
            const next = (e.target as HTMLSelectElement).value as FlowType;
            if (next === "custom") {
              const [c1, c2] = coefficients(d());
              d().c1 ??= c1;
              d().c2 ??= c2;
            }
            d().flow_type = next;
            changed(true);
          } },
          (Object.keys(FLOW_NAMES) as FlowType[]).map((k) => h("option", { value: k, selected: k === d().flow_type }, FLOW_NAMES[k])))),
      custom ? h("div", { class: "grid grid-cols-2 gap-3" },
        fields.num("Cross-section c1", "", () => d().c1!, (v) => (d().c1 = v), { min: 0.0001, max: 10 }),
        fields.num("Covered area c2", "", () => d().c2!, (v) => (d().c2 = v), { min: 0.01, max: 10000 })) : null,
      h("div", { class: "class-table" },
        h("div", { class: "volume-row class-head" }, h("span", {}, "Volume"), h("span", { class: "text-right" }, "Section"), h("span", { class: "text-right" }, "Area")),
        h("ul", {}, d().volumes_m3.map((_, i) => volumeRow(i)))),
      h("div", {}, h("button", { type: "button", class: "btn small", id: "add-volume", disabled: d().volumes_m3.length >= MAX_VOLUMES,
        onclick: () => {
          const next = Math.min(Math.max(...d().volumes_m3) * 2, 1e10);
          if (d().volumes_m3.includes(next)) { toast("Change one of the volumes first."); return; }
          d().volumes_m3.push(next);
          changed(true);
          panel.querySelector<HTMLInputElement>(`#lahar-volume-${d().volumes_m3.length - 1}`)?.select();
        } }, icon("plus"), "Add volume")),
      h("p", { class: "hint", "data-formula": "" }),
    ];
  }

  // -------------------------------------------------------------- method
  function methodFields(): (HTMLElement | null)[] {
    return [
      h("p", { class: "hint" }, "LaharZ (Schilling, 1998), after LaharZ 2.1.4 by Keith Blair. It gives the area that each volume covers, not its depth, speed or arrival time."),
      seg("Sections across diagonal channels", [["corrected", "Corrected"], ["laharz", "As in LaharZ 2.1.4"]], d().diagonal, (v) => { d().diagonal = v; changed(true); }),
      h("p", { class: "hint" }, d().diagonal === "corrected"
        ? "Sections cross the valley, with the true width of diagonal cells."
        : "Some sections run along the valley, and diagonal cells count as one cell wide. Use this to compare with LaharZ."),
      seg("Water runs to", [["laharz", "Lowest neighbour", "as in LaharZ"], ["steepest", "Steepest slope"]], d().flow_directions, (v) => { d().flow_directions = v; changed(true); }),
      h("div", { class: "grid grid-cols-2 gap-3" },
        fields.num("Sea level", "m", () => d().sea_level_m, (v) => (d().sea_level_m = v), { min: -500, max: 9000, help: "Lahars stop at ground of this height or lower." }),
        fields.num("Level step", "m", () => d().level_step_m, (v) => (d().level_step_m = v), { min: 0.01, max: 100, help: "How far the level rises at each step while a section fills." })),
    ];
  }

  // -------------------------------------------------------------- status
  /** Update everything that follows from the settings, without drawing the fields again. */
  function refresh(): void {
    if (disposed || !draft) return;
    const [c1, c2] = coefficients(d());
    d().volumes_m3.forEach((v, i) => {
      const a = (c2 * v ** (2 / 3)) / 1e6;
      const section = c1 * v ** (2 / 3);
      set(`[data-section="${i}"]`, `${num(section, section < 10 ? 1 : 0)} m²`);
      set(`[data-area="${i}"]`, `${num(a, a < 1 ? 3 : a < 100 ? 2 : 0)} km²`);
    });
    const power = () => h("sup", {}, "2/3");
    panel.querySelector("[data-formula]")?.replaceChildren(
      `Limits for a volume V: section ${c1} V`, power(), `, area ${c2} V`, power(), ". A lahar ends when it has covered its area.");
    set("[data-threshold]", `= ${thresholdText()} upstream`);
    const known = placed();
    d().points.forEach((p, i) => {
      const at = known?.find((q) => q.name === p.name);
      set(`[data-placed="${i}"]`, at ? `${!at.on_stream ? "No stream in reach. " : at.moved_m ? `Moved ${num(at.moved_m)} m to the stream. ` : "On a stream. "}${km2Text(at.upstream_km2)} upstream, ${num(at.elevation_m)} m a.s.l.` : "");
    });
    panel.querySelector("#start-result")?.replaceChildren(...kids(...startResult()));
    folds.refresh(panel);
    drawFoot();
  }

  function set(selector: string, text: string): void {
    const el = panel.querySelector(selector);
    if (el && el.textContent !== text) el.textContent = text;
  }

  function tooManyCells(): HTMLElement | null {
    const grid = cellCount(d(), currentDem());
    const limit = server.capabilities?.limits.max_lahar_cells;
    if (!grid || !limit || grid.cells <= limit) return null;
    const dx = Math.ceil(grid.dx * Math.sqrt(grid.cells / limit) * 10) / 10;
    const scale = Math.sqrt(limit / grid.cells);
    const a = d().area;
    const smaller = Object.fromEntries(SIDES.map(([, side]) => [side, Math.max(Math.floor(a[side] * scale * 10) / 10, 0.5)])) as Record<(typeof SIDES)[number][1], number>;
    return h("div", { class: "alert", role: "alert" },
      h("p", {}, h("strong", {}, "Too many cells: "), `this server allows ${million(limit)} for a lahar.`),
      h("div", { class: "flex flex-wrap gap-2 mt-2" },
        h("button", { type: "button", class: "btn small", id: "coarser", onclick: () => { d().dx = dx; changed(true); } }, `Use ${num(dx, 1)} m cells`),
        h("button", { type: "button", class: "btn small", id: "smaller", onclick: () => { Object.assign(a, smaller); changed(true); } },
          `Shrink to ${num(smaller.west_km + smaller.east_km, 1)} × ${num(smaller.south_km + smaller.north_km, 1)} km`)));
  }

  const foot = h("div", { class: "panel-foot" });
  const find = h("button", { type: "button", class: "btn", id: "find-streams", onclick: () => void findStreams() }, "Find streams");
  const run = h("button", { type: "button", class: "btn primary", id: "run-lahar", "aria-describedby": "lahar-check", onclick: () => void submit() }, "Run lahar");
  const hint = h("p", { class: "note empty:hidden", id: "lahar-check", role: "status" });
  const cellsLine = h("p", { class: "note empty:hidden" });
  const footBox = h("div", { class: "grid gap-2 empty:hidden" });
  foot.append(footBox, cellsLine, hint, find, run);

  function drawFoot(): void {
    const grid = draft ? cellCount(d(), currentDem()) : null;
    const many = draft && !hasInvalid(panel) ? tooManyCells() : null;
    const searching = busy && busy.area !== shown?.area;
    const problem = upToDate() ? area()!.meta.problem : null;
    const why = blocked()
      ?? (many ? "Solve this before running."
        : d().start === "points" && !d().points.length ? "Add at least one starting point."
        : problem ? "Solve the problem under Starting points before running." : null);
    footBox.replaceChildren(...kids(
      runError ? h("div", { class: "alert", role: "alert" }, h("strong", {}, "Cannot run: "), runError) : null,
      draft && failed() ? h("div", { class: "alert", role: "alert" }, h("strong", {}, "Cannot show the starting points: "), failed()) : null,
      many,
      searching ? h("div", { class: "progress" },
        h("span", { class: "note", role: "status" }, "Finding the streams…", h("span", { id: "streams-elapsed", "aria-hidden": "true" })),
        h("div", { class: "progress-track active indeterminate" }, h("div", { class: "progress-fill" }))) : null));
    showElapsed();
    cellsLine.textContent = grid && !hasInvalid(panel)
      ? `${grid.cells >= 1e6 ? million(grid.cells) : num(grid.cells)} cells of ${num(grid.dx, 1)} m.${area() || searching || many ? "" : ` Finding their streams ${grid.cells > 3e6 ? "can take up to a minute" : "takes a few seconds"}, once for each area.`}`
      : "";
    hint.textContent = why ?? (busy && !searching ? "Updating the starting points…" : "");
    // after an error, the same button tries again
    find.hidden = Boolean(area()) && !failed();
    find.disabled = Boolean(busy || blocked() || many);
    find.textContent = area() ? "Try again" : "Find streams";
    run.disabled = submitting || Boolean(why);
    run.textContent = submitting ? "Submitting…" : "Run lahar";
  }

  async function submit(): Promise<void> {
    if (run.disabled) return;
    submitting = true;
    runError = null;
    drawFoot();
    try {
      const created = await api.createLahar(toRequest(d()));
      lastLahar.set(created.id);
      location.hash = `#/lahar/${created.id}`;
    } catch (e) {
      submitting = false;
      runError = (e as Error).message;
      drawFoot();
    }
  }

  // -------------------------------------------------------------- render
  function render(): void {
    if (disposed) return;
    if (picker.uploadShown) folds.expand("terrain");
    const restore = keepInput(panel);
    fields.reset();
    const last = lastLahar.get();
    const head = h("div", { class: "panel-head" },
      h("div", { class: "flex items-center gap-2" }, h("h1", { class: "mr-auto" }, "New lahar"),
        last ? h("a", { class: "btn small", href: `#/lahar/${last}` }, "Last run") : null),
      h("p", { class: "sub" }, "Maps the area that lahars of given volumes cover. It needs only a terrain."));
    if (!draft) {
      panel.replaceChildren(head, h("div", { class: "panel-body" }, folds.section("terrain", "Terrain", () => picker.summary(), ...picker.nodes())));
      restore();
      return;
    }
    const name = h("input", { type: "text", id: "lahar-name", value: d().name, maxlength: 120, required: true, "data-committed": d().name, "aria-describedby": "lahar-name-err",
      oninput: () => {
        const bad = !name.value.trim();
        name.setAttribute("aria-invalid", String(bad));
        name.closest(".field")?.classList.toggle("invalid", bad);
        nameError.textContent = bad ? "Enter a name." : "";
        if (!bad) {
          d().name = name.value.trim();
          name.dataset.committed = d().name;
          saveDraft(d());
        }
        refresh();
      } });
    const nameError = h("span", { id: "lahar-name-err", class: "error-text col-span-full" });
    panel.replaceChildren(
      head,
      h("div", { class: "panel-body" },
        h("div", { class: "section" }, h("div", { class: "field inline-field" }, h("label", { for: "lahar-name" }, "Name"), name, nameError)),
        folds.section("terrain", "Terrain", () => picker.summary(), ...picker.nodes()),
        folds.section("area", "Area", () => {
          const a = d().area;
          const dx = cellCount(d(), currentDem())?.dx;
          return `${num(a.west_km + a.east_km, 1)} × ${num(a.south_km + a.north_km, 1)} km${dx ? `, ${num(dx, 1)} m` : ""}`;
        }, ...areaFields()),
        folds.section("start", "Starting points", () => {
          const found = upToDate() ? `, ${area()!.meta.points.length} points` : "";
          return d().start === "cone" ? `Energy cone, H/L ${d().cone.hl}${found}` : `${d().points.length} of my own`;
        }, ...startFields()),
        folds.section("volumes", "Volumes", () => `${FLOW_NAMES[d().flow_type]}, ${volumesText(d().volumes_m3)}`, ...volumeFields()),
        folds.section("method", "Method", () => `LaharZ${d().diagonal === "corrected" ? ", corrected diagonals" : ""}`, ...methodFields())),
      foot,
    );
    restore();
    refresh();
  }

  // ---------------------------------------------------------------- init
  void (async () => {
    try {
      store.dems = await api.listDems();
      if (disposed) return;
      render();
      const dem = await firstTerrain(stage, draft?.dem_id, { render, disposed: () => disposed });
      if (dem && !disposed) await selectDem(dem);
    } catch (e) {
      if (!disposed)
        stage.showMessage("error", "The lahar setup could not be loaded", `${(e as Error).message}. ${server.up ? "Reload the page to try again." : "This page continues by itself when the server is back."}`);
    }
  })();

  stage.scene.setVex(1);
  stage.setView("plan");
  stage.setColourbar(null);
  stage.setBadges([]);
  stage.onSurfaceChange = drawCaption;
  stage.onPick(pick);
  let wasUp = server.up;
  const offServer = server.on(() => {
    if (server.up && !wasUp) failure = null; // the lost connection was the reason
    wasUp = server.up;
    if (draft) { refresh(); update(); }
  });
  void server.readCapabilities();

  return () => {
    disposed = true;
    clearInterval(ticking);
    offServer();
    demLoad?.abort();
    stage.onSurfaceChange = undefined;
    stage.onPick(undefined);
    stage.setProbe(undefined);
    stage.setMapKey([]);
    stage.scene.setPoints([]);
    stage.scene.setOverlay(null);
    stage.setSurfaceContext("terrain");
  };
}
