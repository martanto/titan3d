// Results of one lahar: nested zones over the terrain, the numbers of every lahar, files.
import { api, type Lahar, type LaharArtifact } from "../api/client";
import { FLOW_NAMES } from "../app/lahar";
import { loadLaharResult, type LaharFlow, type LaharPoint, type LaharResult } from "../data/bundle";
import { toLonLat } from "../geo/utm";
import type { MapPoint, PickInfo } from "../scene/engine";
import { ZONE_RIM, smallestVolume, zoneTexels, zoneTokens } from "../scene/lahar";
import { h, icon, kids, toast } from "./dom";
import { keepInput } from "./fields";
import { dateTime, duration, km2, lonLat, num, volumeList, volumeText, volumesText } from "./format";
import { editLaharAsNew, runLaharAgain } from "./run-actions";
import { Folds } from "./section";
import type { MapKey, ProbeRows, Stage } from "./stage";
import { surfaceNote } from "./terrain";

const FILES: [LaharArtifact, string, string][] = [
  ["zones.tif", "Zones", "GeoTIFF, full resolution"],
  ["zones.geojson", "Zones", "GeoJSON, WGS 84"],
  ["zones.kml", "Zones", "KML for Google Earth"],
  ["points.geojson", "Starting points", "GeoJSON, WGS 84"],
  ["proximal_zone.geojson", "Energy cone", "GeoJSON, WGS 84"],
  ["streams.tif", "Streams", "GeoTIFF, full resolution"],
  ["summary.json", "Summary", "JSON"],
  ["lahar.yaml", "Settings", "YAML"],
  ["run.log", "Log", "text"],
];
const NAMED_POINTS = 10; // on the map; there can be hundreds
const TABLE_ROWS = 10;
const folds = new Folds(["zones", "lahars"]);

const count = (n: number, one: string, many = `${one}s`) => `${num(n)} ${n === 1 ? one : many}`;
/** The points of an energy cone have a number as their name. */
const pointName = (name: string) => (/^\d+$/.test(name) ? `Point ${name}` : name);
const filesOf = (job: Lahar) => FILES.filter(([name]) => job.artifacts?.includes(name));

export function laharFiles(job: Lahar): HTMLElement {
  return h("ul", { class: "list" }, filesOf(job).map(([name, label, kind]) =>
    h("li", {}, h("a", { class: "option", href: api.laharFileUrl(job.id, name), download: `${job.id}_${name}` },
      icon("download"), h("span", { class: "name" }, label), h("span", { class: "text-muted text-xs" }, kind)))));
}

/** Why a lahar ends. */
function endOf(f: LaharFlow): string {
  if (f.stop === "edge") return "Terrain edge";
  if (f.cut_sections) return "Side cut off";
  return f.stop === "sea" ? "Sea" : "Full area";
}
const END_HELP: Record<string, string> = {
  "Full area": "it covered the area of its volume",
  "Sea": "it reached the sea level",
  "Terrain edge": "it left the terrain, so its zone is too short",
  "Side cut off": "part of its width lies outside the terrain",
};

export function mountLaharResults(stage: Stage, panel: HTMLElement, job: Lahar): () => void {
  const ctrl = new AbortController();
  let disposed = false;
  let result: LaharResult | null = null;
  let volumes: number[] = [];
  let hidden = new Set<number>(); // volumes left out of the map
  let point: string | null = null; // null: all points
  let tableVolume = 0;
  let allRows = false;
  let band: Uint8Array = new Uint8Array(0);
  let detail = 1024;
  let vex = 1;
  const layers = { streams: false, cone: true, points: true };

  const flows = (): LaharFlow[] => result!.meta.flows;
  const isShown = (f: LaharFlow) => (point === null || f.point === point) && !hidden.has(f.volume_m3);
  const largestFirst = (list: LaharPoint[]) => [...list].sort((a, b) => b.upstream_km2 - a.upstream_km2);
  const shownVolumes = () => volumes.filter((v) => !hidden.has(v));

  // ----------------------------------------------------------------- map
  /** Draw what the filters leave. */
  function draw(): void {
    if (!result) return;
    band = smallestVolume(result, volumes, (f) => isShown(flows()[f]));
    stage.scene.setOverlay(zoneTexels(result, band, volumes.length, layers), ZONE_RIM);
    stage.scene.setPoints(mapPoints());
    const tokens = zoneTokens(volumes.length);
    const key: MapKey = [
      ...volumes.flatMap((v, i) => (hidden.has(v) ? [] : [{ symbol: "fill", colour: `var(${tokens[i]})`, text: volumeText(v) } as const])),
      ...(layers.cone && result.proximal ? [{ symbol: "area", colour: "var(--cone)", text: "Energy cone" } as const] : []),
      ...(layers.streams ? [{ symbol: "line", colour: "var(--stream)", text: "Stream" } as const] : []),
      ...(layers.points ? [{ symbol: "point", colour: "var(--start)", text: "Starting point" } as const] : []),
    ];
    stage.setMapKey(key, !shownVolumes().length ? "" : volumes.length === 1 ? "Ground that lahars can cover" : "Smallest volume that covers the ground");
    drawText();
  }

  function mapPoints(): MapPoint[] {
    if (!layers.points) return [];
    const { points } = result!.meta;
    if (point !== null) return points.filter((p) => p.name === point).map((p) => ({ kind: "start", x: p.x, y: p.y, label: p.name, selected: true }));
    return largestFirst(points).map((p, i) => ({ kind: "start", x: p.x, y: p.y, label: i < NAMED_POINTS ? p.name : undefined }));
  }

  /** Frame the lahars of the chosen point, or the whole area. */
  function frame(): void {
    const { meta } = result!;
    if (point === null) { stage.scene.fit(); return; }
    const start = meta.points.find((p) => p.name === point)!;
    let [west, east, south, north] = [start.x, start.x, start.y, start.y];
    result!.flows.forEach((cells, f) => {
      if (flows()[f].point !== point) return;
      for (const k of cells) {
        const x = meta.x0 + (k % meta.nx) * meta.dx;
        const y = meta.y0 + Math.floor(k / meta.nx) * meta.dx;
        west = Math.min(west, x); east = Math.max(east, x);
        south = Math.min(south, y); north = Math.max(north, y);
      }
    });
    const room = 20 * meta.dx;
    stage.scene.focus({ west: west - room, east: east + room, south: south - room, north: north + room });
  }

  function drawText(): void {
    if (!result) return;
    const list = flows().filter(isShown);
    const cut = list.filter((f) => !f.complete).length;
    const badges: { text: string; warn?: boolean }[] = [];
    if (point !== null) badges.push({ text: `Only ${pointName(point)}` });
    if (hidden.size) badges.push({ text: `${hidden.size} of ${count(volumes.length, "volume")} hidden` });
    if (cut) badges.push({ text: `${num(cut)} of ${count(list.length, "zone")} cut off by the terrain edge`, warn: true });
    if (stage.scene.view === "oblique" && vex !== 1) badges.push({ text: `Vertical exaggeration ${vex.toFixed(1)}×`, warn: true });
    stage.setBadges(badges);
    stage.setCaption(caption(list, cut), "Figure.", "Areas only: no depth, speed or arrival time. Not an official hazard map.");
  }

  function caption(list: LaharFlow[], cut: number): string {
    const m = result!.meta;
    const prov = m.provenance;
    const from = point !== null ? pointName(point) : count(m.points.length, "starting point");
    const cone = m.energy_cone;
    const sha = typeof prov.dem_sha256 === "string" ? prov.dem_sha256.slice(0, 12) : "—";
    return [
      shownVolumes().length
        ? `Areas that lahars of ${volumeList(shownVolumes())} can cover from ${from}, for “${job.name}” on ${m.dem} (${m.crs}).${volumes.length > 1 ? " Colour: the smallest volume that covers the ground." : ""}`
        : `No volume is shown for “${job.name}” on ${m.dem} (${m.crs}).`,
      hidden.size ? `Not shown: ${volumeList(volumes.filter((v) => hidden.has(v)))}.` : "",
      point !== null && m.points.length > 1 ? `The other ${count(m.points.length - 1, "starting point")} are not shown.`.replace("point are", "point is") : "",
      cut ? `${num(cut)} of ${count(list.length, "zone")} ${cut === 1 ? "is" : "are"} cut off by the edge of the terrain.` : "",
      `LaharZ method (Schilling, 1998), rewritten after LaharZ 2.1.4 (Blair, 2024): ${FLOW_NAMES[m.flow_type].toLowerCase()}, c1 = ${m.c1}, c2 = ${m.c2}, ${m.diagonal === "corrected" ? "corrected diagonal sections" : "diagonal sections as in LaharZ"}, water to the ${m.flow_directions === "laharz" ? "lowest neighbour" : "steepest slope"}.`,
      cone ? `Starting points: where streams leave an energy cone with H/L ${cone.hl} from ${lonLat(cone.apex_lon, cone.apex_lat)}.` : "",
      `Grid ${num(m.grid.dx, 1)} m (${num(m.grid.nx)} × ${num(m.grid.ny)} cells)${m.stride > 1 ? `, drawn with ${num(m.dx, 1)} m cells, coloured when any part is covered` : ""}.`,
      `Terrain: ${surfaceNote(stage.scene.surface)}${stage.scene.contoursOn ? ", with contours" : ""}${stage.scene.view === "plan" ? "" : `; perspective view, vertical exaggeration ${vex.toFixed(1)}×`}.`,
      `titan3d ${prov.titan3d_version ?? ""} (${prov.git_commit ?? "—"}), DEM sha256 ${sha}…, lahar ${job.id}.`,
      "Areas only: no depth, speed or arrival time. Not an official hazard map.",
    ].filter(Boolean).join(" ");
  }

  /** Whether an ascending list of cells holds a cell. */
  function has(cells: Uint32Array, k: number): boolean {
    let [a, b] = [0, cells.length];
    while (a < b) {
      const mid = (a + b) >> 1;
      if (cells[mid] < k) a = mid + 1;
      else b = mid;
    }
    return cells[a] === k;
  }

  function probe(p: PickInfo): ProbeRows | null {
    const crs = result?.meta.crs;
    if (!result || !crs) return null;
    const v = band[p.k];
    const sources = v ? flows().filter((f, i) => f.volume_m3 === volumes[v - 1] && isShown(f) && has(result!.flows[i], p.k)).map((f) => pointName(f.point)) : [];
    const near = 10 * (stage.scene.planMetresPerPixel() ?? result.meta.dx);
    const start = layers.points ? result.meta.points.find((q) => (point === null || q.name === point) && Math.hypot(q.x - p.x, q.y - p.y) < near) : undefined;
    return [
      ["Position", lonLat(...toLonLat(crs, p.x, p.y))],
      ["Elevation", `${num(p.z)} m a.s.l.`],
      ["Smallest volume", v ? volumeText(volumes[v - 1]) : "not covered"],
      ...(v ? [["Starting at", `${sources.slice(0, 3).join(", ")}${sources.length > 3 ? ` and ${sources.length - 3} more` : ""}`] as [string, string]] : []),
      ...(result.proximal && layers.cone ? [["Energy cone", result.proximal[p.k] ? "inside" : "outside"] as [string, string]] : []),
      ...(start ? [["Starting point", pointName(start.name)], ["Upstream area", km2(start.upstream_km2)]] as [string, string][] : []),
    ];
  }

  // --------------------------------------------------------------- panel
  function choosePoint(name: string | null): void {
    point = name;
    draw();
    frame();
    refresh();
  }

  function zonesContent(): (HTMLElement | null)[] {
    const { points, volumes: totals, energy_cone: cone } = result!.meta;
    const tokens = zoneTokens(volumes.length);
    const areaOf = (v: number, i: number) => (point === null ? totals[i].area_km2 : flows().find((f) => f.point === point && f.volume_m3 === v)?.area_km2 ?? 0);
    const start = points.find((p) => p.name === point);
    return [
      points.length > 1 ? h("div", { class: "field inline-field" },
        h("label", { for: "lahar-point" }, "Starting at"),
        h("select", { id: "lahar-point", onchange: (e: Event) => choosePoint((e.target as HTMLSelectElement).value || null) },
          h("option", { value: "", selected: point === null }, `All ${points.length} points`),
          largestFirst(points).map((p) => h("option", { value: p.name, selected: p.name === point }, pointName(p.name))))) : null,
      start ? h("p", { class: "note" }, `${km2(start.upstream_km2)} upstream, ${num(start.elevation_m)} m a.s.l.${start.on_stream ? start.moved_m ? ` Moved ${num(start.moved_m)} m to the stream.` : "" : " Not on a stream."}`) : null,
      h("ul", { class: "zone-list", "aria-label": "Volumes" }, volumes.map((v, i) => h("li", {},
        h("label", { class: "check" },
          h("input", { type: "checkbox", id: `zone-${i}`, checked: !hidden.has(v),
            onchange: () => {
              if (!hidden.delete(v)) hidden.add(v);
              draw();
              refresh();
            } }),
          h("span", { class: "class-swatch", style: `background:var(${tokens[i]})`, "aria-hidden": "true" }),
          volumeText(v)),
        h("span", { class: "zone-area" }, km2(areaOf(v, i)))))),
      point === null && points.length > 1 ? h("p", { class: "hint" }, "Ground that several lahars cover counts once. This is not the area of a single event.") : null,
      cone && point === null ? h("p", { class: "hint" }, `The energy cone covers ${km2(cone.area_km2)} around its apex. Lahars start where streams leave it.`) : null,
    ];
  }

  function laharsContent(): (HTMLElement | null)[] {
    const { points } = result!.meta;
    const single = point !== null || points.length === 1;
    const list = flows().filter((f) => (single ? point === null || f.point === point : f.volume_m3 === tableVolume));
    if (single) list.sort((a, b) => a.volume_m3 - b.volume_m3);
    else list.sort((a, b) => b.length_km - a.length_km);
    const rows = single || allRows ? list : list.slice(0, TABLE_ROWS);
    const ends = [...new Set(list.map(endOf))];
    return [
      !single && volumes.length > 1 ? h("div", { class: "field inline-field" },
        h("label", { for: "table-volume" }, "Volume"),
        h("select", { id: "table-volume", onchange: (e: Event) => { tableVolume = Number((e.target as HTMLSelectElement).value); refresh(); } },
          volumes.map((v) => h("option", { value: v, selected: v === tableVolume }, volumeText(v))))) : null,
      h("table", { class: "measure-table lahar-table" },
        h("caption", { class: "sr-only" }, single ? "Lahars of each volume" : "Lahars from each starting point, longest first"),
        h("thead", {}, h("tr", {},
          h("th", { scope: "col" }, single ? "Volume" : "Point"),
          h("th", { scope: "col", class: "text-right" }, "Length"),
          h("th", { scope: "col", class: "text-right" }, "Area"),
          h("th", { scope: "col" }, "Ends at"))),
        h("tbody", {}, rows.map((f) => h("tr", {},
          h("th", { scope: "row" }, single ? volumeText(f.volume_m3)
            : h("button", { type: "button", class: "link", title: `Show only ${pointName(f.point)}`, onclick: () => {
                choosePoint(f.point);
                panel.querySelector<HTMLElement>("#lahar-point")?.focus({ preventScroll: true });
              } }, f.point)),
          h("td", { class: "text-right" }, `${num(f.length_km, 1)} km`),
          h("td", { class: "text-right" }, km2(f.area_km2)),
          h("td", { class: f.complete ? "" : "text-warn" }, endOf(f)))))),
      !single && list.length > TABLE_ROWS ? h("div", {}, h("button", { type: "button", class: "btn small", id: "all-rows", "aria-expanded": String(allRows),
        onclick: () => { allRows = !allRows; refresh(); } }, allRows ? `Show the ${TABLE_ROWS} longest` : `Show all ${list.length}`)) : null,
      h("p", { class: "hint" }, `${ends.map((e) => `${e}: ${END_HELP[e]}`).join(". ")}.`),
    ];
  }

  const zones = h("div", { class: "contents" });
  const lahars = h("div", { class: "contents" });
  /** Update the filters and numbers; the rest of the panel does not change. */
  function refresh(): void {
    const restore = keepInput(panel);
    zones.replaceChildren(...kids(...zonesContent()));
    lahars.replaceChildren(...kids(...laharsContent()));
    restore();
    folds.refresh(panel);
  }

  const dl = (rows: [string, string][]) => h("dl", { class: "params" }, rows.flatMap(([k, v]) => [h("dt", {}, k), h("dd", {}, v)]));
  const check = (text: string, on: boolean, set: (on: boolean) => void) =>
    h("label", { class: "check" }, h("input", { type: "checkbox", checked: on, onchange: (e: Event) => set((e.target as HTMLInputElement).checked) }), text);

  function renderPanel(): void {
    const m = result!.meta;
    const r = job.request;
    const prov = m.provenance;
    const vexOut = h("output", { for: "vex" }, `${vex.toFixed(1)}×`);
    panel.replaceChildren(
      h("div", { class: "panel-head" },
        h("h1", {}, job.name),
        h("span", { class: "sub" }, h("span", { class: "status completed" }, "completed"), ` ${dateTime(job.finished_at)}, calculated in ${duration(job.progress.elapsed_s)}`),
        h("div", { class: "flex flex-wrap gap-2 mt-2" }, runLaharAgain(job.id), editLaharAsNew(job), h("a", { class: "btn small", href: "#/runs/lahar" }, "All lahars"))),
      h("div", { class: "panel-body" },
        m.warnings.length ? h("section", { class: "section" }, h("div", { class: "alert warn", role: "note" },
          h("strong", {}, "Before you use these zones"),
          h("ul", { class: "list-disc pl-5 grid gap-1 mt-1" }, m.warnings.map((w) => h("li", {}, w))))) : null,
        folds.section("zones", "Zones", () => volumesText(volumes), zones),
        folds.section("lahars", "Length and end", () => count(flows().length, "lahar"), lahars),
        folds.section("files", "Files", () => count(filesOf(job).length, "download"), laharFiles(job)),
        folds.section("display", "Display", null,
          h("div", {}, m.energy_cone ? check("Energy cone", layers.cone, (on) => { layers.cone = on; draw(); }) : null,
          check("Starting points", layers.points, (on) => { layers.points = on; draw(); }),
          check("Streams", layers.streams, (on) => { layers.streams = on; draw(); }),
          check(`Contours every ${stage.scene.contourInterval} m`, stage.scene.contoursOn, (on) => { stage.scene.setContours(on); drawText(); })),
          h("div", { class: "field" }, h("label", { for: "vex" }, "Vertical exaggeration (3D view) ", vexOut),
            h("input", { type: "range", id: "vex", min: 1, max: 3, step: 0.1, value: vex, oninput: (e: Event) => {
              vex = Number((e.target as HTMLInputElement).value);
              vexOut.textContent = `${vex.toFixed(1)}×`;
              stage.scene.setVex(vex);
              drawText();
            } })),
          h("div", { class: "field" }, h("label", { for: "detail" }, "Map detail"),
            h("select", { id: "detail", onchange: (e: Event) => { detail = Number((e.target as HTMLSelectElement).value); void load(); } },
              [512, 1024, 1600].map((v) => h("option", { value: v, selected: v === detail }, `${v} cells per side${v === 1024 ? " (default)" : ""}`))),
            h("span", { class: "help" }, "Affects the map only. The numbers and files always use the full grid."))),
        folds.section("parameters", "Parameters", () => FLOW_NAMES[m.flow_type],
          dl([
            ["Terrain", m.dem],
            ["Flow type", FLOW_NAMES[m.flow_type]],
            ["Section and area", `c1 ${m.c1}, c2 ${m.c2}`],
            ["Starting points", m.energy_cone ? `Energy cone, H/L ${m.energy_cone.hl}` : `${count(m.points.length, "point")} set by the user`],
            ["Streams", `Over ${num(r.stream_threshold ?? 0)} cells upstream`],
            ["Diagonal sections", m.diagonal === "corrected" ? "Corrected" : "As in LaharZ 2.1.4"],
            ["Water runs to", m.flow_directions === "laharz" ? "Lowest neighbour" : "Steepest slope"],
            ["Sea level", `${num(r.sea_level_m ?? 0)} m`],
            ["Level step", `${r.level_step_m} m`],
            ["Grid", `${num(m.grid.nx)} × ${num(m.grid.ny)}, ${num(m.grid.dx, 1)} m`],
            ["CRS", m.crs ?? "—"],
          ])),
        folds.section("provenance", "Provenance", () => `titan3d ${prov.titan3d_version ?? "—"}`,
          dl([
            ["titan3d", `${prov.titan3d_version ?? "—"} (${prov.git_commit ?? "—"})`],
            ["Method", String(prov.method ?? "—")],
            ["DEM sha256", typeof prov.dem_sha256 === "string" ? `${prov.dem_sha256.slice(0, 16)}…` : "—"],
            ["NumPy / Numba", `${prov.numpy ?? "—"} / ${prov.numba ?? "—"}`],
            ["Python", String(prov.python ?? "—")],
            ["Lahar id", job.id],
            ["Parent lahar", job.parent_job_id ?? "—"],
          ])),
        folds.section("notes", "Method notes", null,
          h("p", { class: "note" }, "LaharZ follows the stream from each starting point. At each cell it fills cross-sections of the valley up to an area that depends on the volume, and it stops when the ground it has covered reaches the area of that volume. ",
            h("strong", {}, "It gives areas only: no depth, speed or arrival time. Not an official hazard map."))),
      ),
    );
    refresh();
  }

  async function load(): Promise<void> {
    stage.showMessage("loading", "Loading the zones…");
    try {
      const r = await loadLaharResult(api.laharResultUrl(job.id, detail), ctrl.signal);
      if (disposed) return;
      const first = !result;
      result = r;
      volumes = r.meta.volumes.map((v) => v.volume_m3);
      if (first) tableVolume = volumes[volumes.length - 1];
      stage.scene.setMarkers([]);
      stage.scene.setTerrain(r);
      stage.scene.setVex(vex);
      stage.applySurface();
      stage.setTerrainLabel(`Terrain: ${r.meta.dem}`);
      stage.setCaptionActions([
        h("button", { type: "button", class: "btn small", onclick: () => stage.exportFigure(`titan3d_lahar_${job.id}${point === null ? "" : `_${point.replace(/[^\p{L}\p{N}]+/gu, "-")}`}.png`) },
          icon("image"), "Export figure"),
        h("button", { type: "button", class: "btn small", onclick: async () => {
          await navigator.clipboard.writeText(stage.captionPlain);
          toast("Figure caption copied.");
        } }, icon("copy"), "Copy caption"),
      ]);
      stage.hideMessage();
      draw();
      frame();
      if (first) renderPanel();
      else refresh();
    } catch (e) {
      if (disposed) return;
      stage.showMessage("error", "Could not load the zones", (e as Error).message,
        h("button", { type: "button", class: "btn", onclick: () => void load() }, "Try again"));
    }
  }

  stage.onPick(undefined);
  stage.setColourbar(null);
  stage.setSurfaceContext("data"); // grey, so that colour belongs to the zones
  stage.setView("plan");
  stage.onViewChange = drawText;
  stage.onSurfaceChange = drawText;
  stage.scene.onThemeChange = draw;
  stage.setProbe(probe);
  panel.replaceChildren(h("div", { class: "panel-head" }, h("h1", {}, job.name), h("span", { class: "sub" }, "Loading the zones…")));
  void load();

  return () => {
    disposed = true;
    ctrl.abort();
    stage.hideMessage();
    stage.onViewChange = undefined;
    stage.onSurfaceChange = undefined;
    stage.scene.onThemeChange = undefined;
    stage.setProbe(undefined);
    stage.setCaptionActions([]);
    stage.setMapKey([]);
    stage.scene.setPoints([]);
    stage.scene.setOverlay(null);
    stage.setSurfaceContext("terrain");
  };
}
