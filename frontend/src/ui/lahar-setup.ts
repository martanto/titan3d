// Lahar view: terrain and area, starting points, volumes, method. It needs no simulation,
// but the deposit of one can feed the lahars.
//
// The map shows the whole terrain with the area on it, or, once its streams are known, the
// area alone. Finding the streams can take a minute, so only a button starts it. After
// that, other settings update the map by themselves.
import { api, type Dem, type MeasuringPoint, type SimulationSummary } from "../api/client";
import {
  FLOW_NAMES, MAX_POINTS, MAX_SHARES, MAX_VOLUMES, MIN_DX, areaKey, cellCount, coefficients, lastLahar, loadDraft, newDraft, onTerrain, ownScatter, publishedScatter, saveDraft,
  toDraft, toPreview, toRequest, type FlowType, type LaharDraft,
} from "../app/lahar";
import { server } from "../app/server";
import { store } from "../app/store";
import { decodeLaharArea, type LaharArea, type LaharPoint, type Preview } from "../data/bundle";
import { toLonLat, toUtm } from "../geo/utm";
import { laharTexels } from "../scene/lahar";
import type { MapPoint, PickInfo } from "../scene/engine";
import { DemPicker, firstTerrain } from "./dem-picker";
import { debounce, download, h, icon, kids, toast } from "./dom";
import { Fields, hasInvalid, keepInput, seg } from "./fields";
import { dateTime, km2, lonLat, num, rounded, sharesText, volumeText, volumesText } from "./format";
import { PointImport } from "./point-import";
import { Folds } from "./section";
import type { MapKey, ProbeRows, Stage } from "./stage";
import { anchorOf, domainBox, ensurePreview, fitArea, surfaceNote, terrainCaption, terrainProbe, terrainReach } from "./terrain";

/** What the next click on the map places. */
type Target = { kind: "apex" } | { kind: "centre" } | { kind: "add" } | { kind: "move"; point: MeasuringPoint };

/** Streams and starting points on the map, and the settings they belong to. */
interface Shown {
  settings: string;
  area: string;
  data: LaharArea;
}

const TABLE_ROWS = 10;
const SIDES = [["West", "west_km"], ["East", "east_km"], ["South", "south_km"], ["North", "north_km"]] as const;

const folds = new Folds(["start"]);
// Kept while the page is loaded, so that coming back to this view needs no new search.
let shown: Shown | null = null;

const million = (v: number) => `${num(v / 1e6, 1)} million`;
/** Volume as typed: 1e6, 2.5e5. */
const typed = (v: number) => (v >= 1e4 ? v.toExponential().replace("e+", "e") : String(v));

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
  /** Why the last settings file could not be used. */
  let loadErrors: string[] = [];
  /** What a settings file names but this server does not have, until the user chooses another. */
  let missing: { dem?: string; run?: string } = {};
  /** Completed Titan3D runs, or null until they are loaded. */
  let runs: SimulationSummary[] | null = null;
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

  const importer = new PointImport({ count: () => d().points.length, accept: takePoints, render });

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
    const { terrain: off, area: out } = outside();
    if (off.length + out.length) return "Move or remove the points outside the area.";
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
    const { energy_cone: cone, source } = JSON.parse(shown!.settings);
    if (!upToDate() && (d().start === "points" || d().start !== (source ? "deposit" : cone ? "cone" : "points"))) return null;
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
    if (d().start === "deposit")
      return largestFirst(known ?? []).map((p, i) => ({ kind: "start", x: p.x, y: p.y, label: i < TABLE_ROWS ? p.name : undefined }));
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
    const points = d().start === "points" ? d().points.length : (placed()?.length ?? 0);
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
      ? ` Energy cone with H/L ${cone.hl}: ${km2(cone.area_km2)}. ${points.length} starting points, where streams leave the cone.`
      : d().start === "deposit" ? (data.meta.source && upToDate() ? ` ${points.length} starting points, where streams leave the flow of “${data.meta.source.title}”.` : "")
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
      ...(start ? [["Starting point", start.name], ["Upstream area", `${km2(start.upstream_km2)}`]] as [string, string][] : []),
      ...(start?.deposit_m3 ? [["Deposit upstream", volumeText(rounded(start.deposit_m3))] as [string, string]] : []),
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

  // ------------------------------------------------------ settings files
  /** What is still missing before these settings can run or be saved. */
  function incomplete(): string | null {
    const { start, scatter } = d();
    return start === "points" && !d().points.length ? "Add at least one starting point."
      : start === "deposit" && !d().deposit.simulation_id ? "Choose a Titan3D run under Starting points."
      : scatter.on && ownScatter(d()) && (scatter.section_factor === null || scatter.area_factor === null) ? "Enter both factors of error under Volumes."
      : null;
  }

  async function saveSettings(): Promise<void> {
    const why = hasInvalid(panel) ? "Correct the highlighted fields." : !d().dem_id ? "Select a terrain." : incomplete();
    if (why) return toast(`Not saved. ${why}`);
    try {
      download(await api.exportLahar(toRequest(d())), `${d().name.replace(/[^\w-]+/g, "_")}.yaml`);
    } catch (e) {
      toast((e as Error).message);
    }
  }

  async function loadSettings(file: File): Promise<void> {
    loadErrors = [];
    try {
      const { lahar, errors } = await api.importLahar(file);
      const loaded = lahar && toDraft(lahar);
      if (disposed) return;
      if (!loaded) {
        loadErrors = (errors ?? []).map((e) => `${e.loc.startsWith("(") ? "" : `${e.loc}: `}${e.msg.replace(/^Value error, /, "")}`);
        return render();
      }
      const run = loaded.deposit.simulation_id;
      const [dems, runKnown] = await Promise.all([api.listDems(), !run || completed(run)]);
      if (disposed) return;
      store.dems = dems;
      const dem = dems.find((x) => x.id === loaded.dem_id && x.status === "ready");
      missing = { dem: dem ? undefined : loaded.dem_id, run: runKnown ? undefined : run };
      if (!runKnown) loaded.deposit.simulation_id = "";
      if (!dem) loaded.dem_id = "";
      draft = loaded;
      target = null;
      failure = null;
      importer.close();
      toast(`Loaded “${loaded.name}”.`);
      if (dem) return await selectDem(dem);
      demLoad?.abort();
      askTerrain();
      changed(true);
    } catch (e) {
      if (disposed) return;
      loadErrors = [(e as Error).message];
      render();
    }
  }

  /** Whether this server has the result of a Titan3D run. */
  async function completed(id: string): Promise<boolean> {
    try {
      return (await api.getSimulation(id)).status === "completed";
    } catch (e) {
      if ((e as { status?: number }).status === 404) return false;
      throw e;
    }
  }

  /** The settings name no terrain of this server: show none until the user chooses. */
  function askTerrain(): void {
    onMap = null;
    folds.expand("terrain");
    stage.setTerrainLabel("");
    stage.scene.setPoints([]);
    stage.scene.setMarkers([]);
    stage.scene.setOverlay(null);
    stage.setMapKey([]);
    stage.setBadges([]);
    stage.setCaption("");
    stage.setProbe(undefined);
    stage.showMessage("empty", "Choose a terrain", "The other settings are ready. Select or upload their terrain under Terrain.");
  }

  function loadNotes(): (HTMLElement | null)[] {
    return [
      loadErrors.length ? h("div", { class: "alert mt-2", role: "alert" }, h("strong", {}, "This file could not be loaded. "), "Your settings are unchanged.",
        h("ul", { class: "list-disc pl-5 mt-1 break-words" }, loadErrors.slice(0, 8).map((e) => h("li", {}, e)), loadErrors.length > 8 ? h("li", {}, `and ${loadErrors.length - 8} more`) : null)) : null,
      missing.dem && !d().dem_id ? h("div", { class: "alert mt-2", role: "alert" }, h("strong", {}, "Choose a terrain: "), `this server does not have ${missing.dem}, which the file names. The other settings are kept.`) : null,
      missing.run && !d().deposit.simulation_id && d().start === "deposit" ? h("div", { class: "alert mt-2", role: "alert" }, h("strong", {}, "Choose a Titan3D run: "), `this server has no completed run ${missing.run}, which the file names. The other settings are kept.`) : null,
    ];
  }

  // ------------------------------------------------------------- terrain
  async function selectDem(dem: Dem): Promise<void> {
    demLoad?.abort();
    demLoad = new AbortController();
    const signal = demLoad.signal;
    try {
      const p = await ensurePreview(stage, dem.id, signal);
      if (disposed || signal.aborted) return;
      stage.hideMessage(); // of settings without a terrain
      const s = p.meta.summit;
      if (!s) throw new Error("This terrain has no heights.");
      if (!draft || !onTerrain(p.meta, draft.area.center_lon, draft.area.center_lat)) {
        const old = draft;
        const fresh = newDraft(dem.id, s);
        draft = old ? { ...old, dem_id: dem.id, cone: { ...old.cone, lon: fresh.cone.lon, lat: fresh.cone.lat }, points: [], area: fresh.area } : fresh;
        fitArea(draft.area, reach(p));
        if (old) toast(`The area and the apex moved to the highest point of this terrain.${old.points.length ? " Your points lie elsewhere and were removed." : ""}`, old.points.length ? 6000 : undefined);
      } else if (draft.fit) fitArea(draft.area, reach(p));
      delete draft.fit;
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
    return km2(dx ? (d().stream_threshold * dx * dx) / 1e6 : NaN);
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

  /** Use the points of a file; a name that is already taken gets a number. */
  function takePoints(found: MeasuringPoint[], replace: boolean): void {
    if (replace) d().points = [];
    const names = new Set(d().points.map((p) => p.name));
    for (const p of found) {
      let { name } = p;
      for (let n = 2; names.has(name); n++) name = `${p.name.slice(0, 55)} ${n}`;
      names.add(name);
      d().points.push({ ...p, name });
    }
    target = null;
    toast(`${found.length} point${found.length === 1 ? "" : "s"} imported.`);
    changed(true);
    panel.querySelector<HTMLButtonElement>("#add-points")?.focus({ preventScroll: true });
  }

  /** The user's points that the server would refuse. */
  function outside(): { terrain: MeasuringPoint[]; area: MeasuringPoint[] } {
    const out = { terrain: [] as MeasuringPoint[], area: [] as MeasuringPoint[] };
    const p = terrain();
    if (!p || !draft || d().start !== "points") return out;
    const crs = p.meta.crs ?? "EPSG:32749";
    const { x0, y0, dx, nx, ny } = p.meta;
    const box = domainBox({ domain: d().area }, crs);
    for (const q of d().points) {
      const [x, y] = toUtm(crs, q.lon, q.lat);
      const [i, j] = [Math.round((x - x0) / dx), Math.round((y - y0) / dx)];
      if (i < 0 || j < 0 || i >= nx || j >= ny || !p.valid[j * nx + i]) out.terrain.push(q);
      else if (x < box.west || x > box.east || y < box.south || y > box.north) out.area.push(q);
    }
    return out;
  }

  function outsideNotes(): (HTMLElement | null)[] {
    const { terrain: off, area: out } = outside();
    const names = (list: MeasuringPoint[]) => `${list.slice(0, 10).map((q) => q.name).join(", ")}${list.length > 10 ? ` and ${list.length - 10} more` : ""}`;
    const remove = (list: MeasuringPoint[], id: string) => h("button", { type: "button", class: "btn small", id,
      onclick: () => {
        d().points = d().points.filter((q) => !list.includes(q));
        target = null;
        changed(true);
        panel.querySelector<HTMLButtonElement>("#add-points")?.focus({ preventScroll: true });
      } }, `Remove ${list.length === 1 ? "it" : "them"}`);
    return [
      off.length ? h("div", { class: "alert break-words" }, h("p", {}, h("strong", {}, "Outside the terrain: "), `${names(off)}.`), h("div", { class: "mt-2" }, remove(off, "remove-off"))) : null,
      out.length ? h("div", { class: "alert break-words" }, h("p", {}, h("strong", {}, "Outside the area: "), `${names(out)}.`),
        h("div", { class: "flex flex-wrap gap-2 mt-2" }, h("button", { type: "button", class: "btn small", id: "area-to-points", onclick: areaToPoints }, "Move the area to the points"), remove(out, "remove-out"))) : null,
    ];
  }

  /** Centre the area on the points, and widen it where they need more room. */
  function areaToPoints(): void {
    const p = terrain();
    if (!p) return;
    const off = outside().terrain;
    const inside = d().points.filter((q) => !off.includes(q));
    const lons = inside.map((q) => q.lon);
    const lats = inside.map((q) => q.lat);
    const a = d().area;
    a.center_lon = Number(((Math.min(...lons) + Math.max(...lons)) / 2).toFixed(6));
    a.center_lat = Number(((Math.min(...lats) + Math.max(...lats)) / 2).toFixed(6));
    const crs = p.meta.crs ?? "EPSG:32749";
    const [cx, cy] = toUtm(crs, a.center_lon, a.center_lat);
    for (const q of inside) {
      const [x, y] = toUtm(crs, q.lon, q.lat);
      const need = (metres: number) => Math.ceil(metres / 100) / 10 + 1; // a margin of 1 km
      if (x < cx) a.west_km = Math.max(a.west_km, need(cx - x));
      else a.east_km = Math.max(a.east_km, need(x - cx));
      if (y < cy) a.south_km = Math.max(a.south_km, need(cy - y));
      else a.north_km = Math.max(a.north_km, need(y - cy));
    }
    fitArea(a, reach(p));
    onMap = null; // the map follows
    changed(true);
  }

  /** By deposit, or by upstream area when no deposit feeds the points. */
  const largestFirst = (points: LaharPoint[]) => [...points].sort((a, b) => (b.deposit_m3 ?? b.upstream_km2) - (a.deposit_m3 ?? a.upstream_km2));

  function startFields(): (HTMLElement | null)[] {
    const c = d().cone;
    const { start } = d();
    const cone = start === "cone";
    return [
      seg("Lahars start at", [["cone", "Energy cone"], ["points", "My points"], ["deposit", "Deposit"]], start, (v) => {
        d().start = v;
        target = v === "points" && !d().points.length ? { kind: "add" } : null;
        changed(true);
      }),
      h("p", { class: "hint" }, cone
        ? "One lahar starts wherever a stream leaves the cone."
        : start === "points" ? "Each point moves to the nearest stream within the snap distance."
        : "One lahar starts wherever a stream leaves the flow for the last time, with a share of the deposit upstream."),
      ...(cone ? [
        h("div", { class: "grid grid-cols-2 gap-3" },
          fields.num("Apex longitude", "°E", () => c.lon, (v) => (c.lon = v), { min: -180, max: 180 }),
          fields.num("Apex latitude", "°N", () => c.lat, (v) => (c.lat = v), { min: -90, max: 90 }),
          fields.num("Slope H/L", "", () => c.hl, (v) => (c.hl = v), { min: 0.01, max: 2, help: "Drop height over distance. A smaller value gives a wider cone." }),
          fields.num("Height above apex", "m", () => c.extra_height_m, (v) => (c.extra_height_m = v), { min: 0, max: 5000, help: "Starts the cone higher than the ground, for example at the top of an eruption column." }),
          fields.num("Summit search", "m", () => c.search_radius_m, (v) => (c.search_radius_m = v), { min: 0, max: 5000, help: "Moves the apex to the highest ground within this distance north, south, east and west. 0 keeps it in place." }),
          thresholdField()),
        h("div", {}, placeButton("Place apex", { kind: "apex" }, "apex")),
      ] : start === "deposit" ? depositFields() : [
        ...d().points.map(pointCard),
        h("div", { class: "flex flex-wrap gap-2" },
          h("button", { type: "button", class: "btn small", id: "add-points", "aria-pressed": String(target?.kind === "add"), disabled: d().points.length >= MAX_POINTS,
            onclick: () => { target = target?.kind === "add" ? null : { kind: "add" }; render(); drawMap(); } },
          icon(target?.kind === "add" ? "target" : "plus"), target?.kind === "add" ? "Done adding" : "Add on the map"),
          ...importer.button()),
        importer.card(),
        h("div", { id: "points-outside", class: "grid gap-2 empty:hidden" }),
        h("div", { class: "grid grid-cols-2 gap-3" },
          fields.num("Snap distance", "m", () => d().snap_distance_m, (v) => (d().snap_distance_m = v), { min: 0, max: 5000, help: "Without a stream in reach, the lahar starts at the point itself." }),
          thresholdField()),
      ]),
      h("div", { id: "start-result", class: "grid gap-3 empty:hidden" }),
    ];
  }

  function depositFields(): (HTMLElement | null)[] {
    const s = d().deposit;
    if (!runs) return [h("p", { class: "note", role: "status" }, "Loading the Titan3D runs…")];
    const known = runs.some((r) => r.id === s.simulation_id);
    if (!runs.length && !s.simulation_id)
      return [h("p", { class: "note" }, "This server has no completed Titan3D run yet."), h("div", {}, h("a", { class: "btn small", href: "#/setup" }, "Set up a run"))];
    return [
      h("div", { class: "field" },
        h("label", { for: "deposit-run" }, "Titan3D run"),
        h("select", { id: "deposit-run", onchange: (e: Event) => void chooseRun((e.target as HTMLSelectElement).value) },
          s.simulation_id ? null : h("option", { value: "", selected: true }, "Choose a completed run"),
          s.simulation_id && !known ? h("option", { value: s.simulation_id, selected: true }, `Run ${s.simulation_id}`) : null,
          runs.map((r) => h("option", { value: r.id, selected: r.id === s.simulation_id }, `${r.name}, ${dateTime(r.finished_at)}`)))),
      h("label", { class: "check" },
        h("input", { type: "checkbox", id: "deposit-on-top", checked: s.add_deposit_to_terrain,
          onchange: (e: Event) => { s.add_deposit_to_terrain = (e.target as HTMLInputElement).checked; changed(true); } }),
        "Lay the deposit on the terrain"),
      h("p", { class: "hint" }, "It can then block a stream or turn it into another valley. The streams are searched again."),
      h("div", { class: "grid grid-cols-2 gap-3" },
        fields.num("Smallest lahar", "m³", () => s.min_volume_m3, (v) => (s.min_volume_m3 = v), { min: 0, max: 1e10, help: "Smaller lahars are left out." }),
        thresholdField()),
    ];
  }

  /** Take the deposit of a run, and move the area there if it lies elsewhere on this terrain. */
  async function chooseRun(id: string): Promise<void> {
    d().deposit.simulation_id = id;
    changed(true);
    try {
      const [lon, lat] = anchorOf((await api.getSimulation(id)).scenario);
      const p = terrain();
      if (disposed || d().deposit.simulation_id !== id || !p || !onTerrain(p.meta, lon, lat)) return;
      const box = domainBox({ domain: d().area }, p.meta.crs ?? "EPSG:32749");
      const [x, y] = toUtm(p.meta.crs ?? "EPSG:32749", lon, lat);
      if (x > box.west && x < box.east && y > box.south && y < box.north) return;
      Object.assign(d().area, { center_lon: lon, center_lat: lat });
      fitArea(d().area, reach(p));
      toast("The area moved to this run.");
      changed(true);
    } catch {
      /* the preview says what is wrong with the run */
    }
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
    const { points, problem, warnings, energy_cone: cone, source } = data.meta;
    const list = largestFirst(points);
    const table = d().start === "cone" && list.length ? h("table", { class: "measure-table" },
      h("caption", { class: "sr-only" }, "Starting points with the largest upstream area"),
      h("thead", {}, h("tr", {}, h("th", { scope: "col" }, "Point"), h("th", { scope: "col", class: "text-right" }, "Upstream"), h("th", { scope: "col", class: "text-right" }, "Elevation"))),
      h("tbody", {}, list.slice(0, TABLE_ROWS).map((p) => h("tr", {},
        h("th", { scope: "row" }, p.name), h("td", { class: "text-right" }, `${km2(p.upstream_km2)}`), h("td", { class: "text-right" }, `${num(p.elevation_m)} m`))))) : null;
    const { bulking_factor: bulking, min_volume_m3: least } = d().deposit;
    const deposits = source && list.length ? h("table", { class: "measure-table lahar-table" },
      h("caption", { class: "sr-only" }, "Starting points with the largest deposit upstream"),
      h("thead", {}, h("tr", {}, h("th", { scope: "col" }, "Point"), h("th", { scope: "col", class: "text-right" }, "Deposit upstream"), h("th", { scope: "col", class: "text-right" }, "Lahar volumes"))),
      h("tbody", {}, list.slice(0, TABLE_ROWS).map((p) => {
        const volumes = d().deposit.fractions.map((f) => (p.deposit_m3 ?? 0) * f * bulking).filter((v) => v >= least * (1 - 1e-9));
        return h("tr", {}, h("th", { scope: "row" }, p.name), h("td", { class: "text-right" }, volumeText(rounded(p.deposit_m3 ?? 0))),
          h("td", { class: "text-right" }, volumesText(volumes.map(rounded))));
      }))) : null;
    return [
      source && !problem ? h("p", { class: "note" },
        `“${source.title}” left ${volumeText(rounded(source.deposit_in_area_m3))} here${source.dem === currentDem()?.name ? "" : `, on the terrain ${source.dem}`}. ${num((100 * source.deposit_upstream_m3) / source.deposit_in_area_m3)}% of it drains through ${points.length} point${points.length === 1 ? "" : "s"}${list.length > TABLE_ROWS ? `; these ${TABLE_ROWS} have the most` : ""}.`) : null,
      deposits,
      problem ? h("div", { class: "alert", role: "alert" }, h("strong", {}, "No lahar can start: "), problem) : null,
      cone && d().start === "cone" ? h("p", { class: "note" },
        `The cone covers ${km2(cone.area_km2)}. ${problem ? "" : `${points.length} stream${points.length === 1 ? " leaves" : "s leave"} it${list.length > TABLE_ROWS ? `; these ${TABLE_ROWS} have the largest upstream area:` : ":"}`}`) : null,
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

  function shareRow(i: number): HTMLElement {
    const id = `lahar-share-${i}`;
    const s = d().deposit;
    const percent = (f: number) => String(Number((100 * f).toFixed(4)));
    const error = h("span", { class: "error-text", id: `${id}-err` });
    const input = h("input", { id, type: "text", inputmode: "decimal", autocomplete: "off", class: "text-right", value: percent(s.fractions[i]), "data-committed": percent(s.fractions[i]),
      "aria-label": `Share ${i + 1} of the deposit in per cent`, "aria-describedby": `${id}-err`,
      oninput: () => {
        const v = Number((Number(input.value) / 100).toPrecision(10));
        error.textContent = !input.value.trim() || !(v > 0) || v > 1 ? "Enter a share above 0 and up to 100%."
          : s.fractions.some((x, k) => k !== i && x === v) ? "This share is already in the list." : "";
        input.setAttribute("aria-invalid", String(Boolean(error.textContent)));
        row.classList.toggle("invalid", Boolean(error.textContent));
        if (error.textContent) { refresh(); return; }
        s.fractions[i] = v;
        input.dataset.committed = input.value;
        changed();
      } });
    const row = h("li", { class: "field share-row" },
      h("div", { class: "input-unit" }, input, h("span", {}, "%")),
      h("span", { class: "class-share", "data-total": String(i) }),
      h("button", { type: "button", class: "btn small danger", "aria-label": `Remove share ${i + 1}`, title: "Remove this share", disabled: s.fractions.length <= 1,
        onclick: () => {
          s.fractions.splice(i, 1);
          changed(true);
          panel.querySelector<HTMLButtonElement>("#add-share")?.focus({ preventScroll: true });
        } }, icon("trash")),
      error);
    return row;
  }

  function shareFields(): HTMLElement[] {
    const s = d().deposit;
    return [
      h("div", { class: "class-table" },
        h("div", { class: "share-row class-head" }, h("span", {}, "Share of the deposit"), h("span", { class: "text-right" }, "All lahars")),
        h("ul", {}, s.fractions.map((_, i) => shareRow(i)))),
      h("div", {}, h("button", { type: "button", class: "btn small", id: "add-share", disabled: s.fractions.length >= MAX_SHARES,
        onclick: () => {
          const next = [1, 0.75, 0.5, 0.25, 0.1, 0.05, 0.02].find((f) => !s.fractions.includes(f))!;
          s.fractions.push(next);
          changed(true);
          panel.querySelector<HTMLInputElement>(`#lahar-share-${s.fractions.length - 1}`)?.select();
        } }, icon("plus"), "Add share")),
      fields.num("Bulking factor", "×", () => s.bulking_factor, (v) => (s.bulking_factor = v), { min: 1, max: 10, help: "Lahar volume divided by the volume of deposit in it. Water and eroded ground make it larger." }),
      h("p", { class: "hint" }, h("strong", {}, "The default shares and factor are examples, not measured values."), " Set them for your volcano."),
    ];
  }

  function volumeFields(): (HTMLElement | null)[] {
    const custom = d().flow_type === "custom";
    const deposit = d().start === "deposit";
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
      ...(deposit ? shareFields() : [h("div", { class: "class-table" },
        h("div", { class: "volume-row class-head" }, h("span", {}, "Volume"), h("span", { class: "text-right" }, "Section"), h("span", { class: "text-right" }, "Area")),
        h("ul", {}, d().volumes_m3.map((_, i) => volumeRow(i)))),
      h("div", {}, h("button", { type: "button", class: "btn small", id: "add-volume", disabled: d().volumes_m3.length >= MAX_VOLUMES,
        onclick: () => {
          const next = Math.min(Math.max(...d().volumes_m3) * 2, 1e10);
          if (d().volumes_m3.includes(next)) { toast("Change one of the volumes first."); return; }
          d().volumes_m3.push(next);
          changed(true);
          panel.querySelector<HTMLInputElement>(`#lahar-volume-${d().volumes_m3.length - 1}`)?.select();
        } }, icon("plus"), "Add volume"))]),
      h("p", { class: "hint", "data-formula": "" }),
      ...scatterFields(),
    ];
  }

  function scatterFields(): (HTMLElement | null)[] {
    const s = d().scatter;
    const published = publishedScatter(d());
    const own = ownScatter(d());
    return [
      h("label", { class: "check" },
        h("input", { type: "checkbox", id: "show-uncertainty", checked: s.on,
          onchange: (e: Event) => { s.on = (e.target as HTMLInputElement).checked; changed(true); } }),
        "Show uncertainty"),
      h("p", { class: "hint" }, "Also maps the chance that a lahar of each volume covers a place, from many lahars whose section and area limits scatter as those of observed flows do."),
      ...(s.on ? [
        fields.num("Lahars per point and volume", "", () => s.samples, (v) => (s.samples = v), { min: 50, max: 1000, step: 1, help: "More give a smoother map and take longer." }),
        published ? seg("Factors of error", [["published", "Published"], ["own", "My own"]], s.own ? "own" : "published", (v) => { s.own = v === "own"; changed(true); }) : null,
        own ? h("div", { class: "grid grid-cols-2 gap-3" },
          fields.num("Section factor", "×", () => s.section_factor, (v) => (s.section_factor = v), { min: 1, max: 10, help: "About two of three observed sections lie between the expected one divided by this factor and multiplied by it." }),
          fields.num("Area factor", "×", () => s.area_factor, (v) => (s.area_factor = v), { min: 1, max: 10, help: "The same for the covered area." })) : null,
        h("p", { class: "hint" }, published
          ? own ? `Published for this flow type: section ${published[0]}, area ${published[1]} (Griswold and Iverson, 2008).`
            : `Section ${published[0]}, area ${published[1]}: about two of three observed flows lie within these factors (Griswold and Iverson, 2008).`
          : "No scatter is published for this flow type, so enter both factors."),
        h("p", { class: "note", "data-samples": "" }),
      ] : []),
    ];
  }

  /** How many lahars the uncertainty needs, as far as the starting points are known. */
  function samplesText(): string {
    const { samples } = d().scatter;
    const at = placed();
    const [points, sizes] = d().start === "points" ? [d().points.length, d().volumes_m3.length] : [at?.length ?? 0, d().volumes_m3.length];
    if (d().start === "deposit") {
      const { fractions, bulking_factor: bulking, min_volume_m3: least } = d().deposit;
      const flows = (at ?? []).reduce((n, p) => n + fractions.filter((f) => (p.deposit_m3 ?? 0) * f * bulking >= least * (1 - 1e-9)).length, 0);
      return flows ? `${num(flows * samples)} lahars: ${num(samples)} for each of ${num(flows)}.` : `Up to ${num(fractions.length * samples)} lahars for each starting point.`;
    }
    if (!points) return `${num(sizes * samples)} lahars for each starting point.`;
    return `${num(points * sizes * samples)} lahars: ${num(points)} starting point${points === 1 ? "" : "s"} × ${sizes} volume${sizes === 1 ? "" : "s"} × ${num(samples)}.`;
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
    if (d().start === "deposit") {
      const at = placed();
      const { fractions, bulking_factor: bulking, min_volume_m3: least } = d().deposit;
      fractions.forEach((f, i) => {
        const volumes = (at ?? []).map((p) => (p.deposit_m3 ?? 0) * f * bulking).filter((v) => v >= least * (1 - 1e-9));
        set(`[data-total="${i}"]`, at?.length ? `${volumes.length} lahar${volumes.length === 1 ? "" : "s"}, ${volumeText(rounded(volumes.reduce((a, b) => a + b, 0)))}` : "");
      });
    }
    set("[data-samples]", samplesText());
    set("[data-threshold]", `= ${thresholdText()} upstream`);
    const known = placed();
    d().points.forEach((p, i) => {
      const at = known?.find((q) => q.name === p.name);
      set(`[data-placed="${i}"]`, at ? `${!at.on_stream ? "No stream in reach. " : at.moved_m ? `Moved ${num(at.moved_m)} m to the stream. ` : "On a stream. "}${km2(at.upstream_km2)} upstream, ${num(at.elevation_m)} m a.s.l.` : "");
    });
    panel.querySelector("#points-outside")?.replaceChildren(...kids(...outsideNotes()));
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
        : incomplete() ?? (problem ? "Solve the problem under Starting points before running." : null));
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
        last ? h("a", { class: "btn small", href: `#/lahar/${last}` }, "Last run") : null,
        ...(draft ? [
          h("input", { type: "file", id: "lahar-file", class: "sr-only", accept: ".yaml,.yml,text/yaml,application/x-yaml",
            onchange: (e: Event) => {
              const file = (e.target as HTMLInputElement).files?.[0];
              if (file) void loadSettings(file);
            } }),
          h("label", { for: "lahar-file", class: "btn small", title: "Load the settings of a lahar (YAML)" }, icon("upload"), "Load", h("span", { class: "sr-only" }, " settings")),
          h("button", { type: "button", class: "btn small", id: "save-settings", title: "Save these settings as a file (YAML)", onclick: () => void saveSettings() },
            icon("download"), "Save", h("span", { class: "sr-only" }, " settings")),
        ] : [])),
      h("p", { class: "sub" }, "Maps the area that lahars of given volumes cover. It needs only a terrain; a Titan3D run can feed it."),
      ...(draft ? kids(...loadNotes()) : []));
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
          if (d().start === "deposit") return d().deposit.simulation_id ? `Titan3D deposit${found}` : "Choose a run";
          return d().start === "cone" ? `Energy cone, H/L ${d().cone.hl}${found}` : `${d().points.length} of my own`;
        }, ...startFields()),
        folds.section("volumes", "Volumes", () => `${FLOW_NAMES[d().flow_type]}, ${d().start === "deposit" ? sharesText(d().deposit.fractions) : volumesText(d().volumes_m3)}${d().scatter.on ? ", uncertainty" : ""}`, ...volumeFields()),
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
      void loadRuns();
      if (draft && !draft.dem_id) return askTerrain(); // loaded from a file, without its terrain
      const dem = await firstTerrain(stage, draft?.dem_id, { render, disposed: () => disposed });
      if (dem && !disposed) await selectDem(dem);
    } catch (e) {
      if (!disposed)
        stage.showMessage("error", "The lahar setup could not be loaded", `${(e as Error).message}. ${server.up ? "Reload the page to try again." : "This page continues by itself when the server is back."}`);
    }
  })();

  async function loadRuns(): Promise<void> {
    try {
      runs = (await api.listSimulations(200)).items.filter((r) => r.status === "completed");
    } catch {
      return; // the connection notice says why; the view loads them when the server is back
    }
    if (!disposed && draft?.start === "deposit") render();
  }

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
    if (server.up && !runs) void loadRuns();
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
