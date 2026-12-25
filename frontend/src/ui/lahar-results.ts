// Results of one lahar: nested zones over the terrain, the numbers of every lahar, files.
import { api, type CombinedFile, type Lahar, type LaharArtifact } from "../api/client";
import { FLOW_NAMES } from "../app/lahar";
import { loadCombined, loadLaharResult, type Combined, type CombinedAreas, type LaharFlow, type LaharPoint, type LaharResult } from "../data/bundle";
import { toLonLat } from "../geo/utm";
import type { MapPoint, PickInfo } from "../scene/engine";
import { CHANCE_LEVELS, COMBINED_TOKENS, ZONE_RIM, chanceRamp, chanceTexels, combinedClass, depthScale, sizeOf, smallestSize, zoneTexels, zoneTokens } from "../scene/lahar";
import { h, icon, kids, toast } from "./dom";
import { keepInput, seg } from "./fields";
import { dateTime, duration, km2, lonLat, num, rounded, sharesText, volumeList, volumeText, volumesText } from "./format";
import { LaharSectionView } from "./lahar-section";
import { editLaharAsNew, runLaharAgain } from "./run-actions";
import { Folds } from "./section";
import type { MapKey, ProbeRows, Stage } from "./stage";
import { surfaceNote } from "./terrain";

const FILES: [LaharArtifact, string, string][] = [
  ["zones.tif", "Zones", "GeoTIFF, full resolution"],
  ["zones.geojson", "Zones", "GeoJSON, WGS 84"],
  ["zones.kml", "Zones", "KML for Google Earth"],
  ["probability.tif", "Chance", "GeoTIFF, a band per volume"],
  ["probability.geojson", "Chance", "GeoJSON, 5, 50 and 95% lines"],
  ["points.geojson", "Starting points", "GeoJSON, WGS 84"],
  ["proximal_zone.geojson", "Energy cone", "GeoJSON, WGS 84"],
  ["streams.tif", "Streams", "GeoTIFF, full resolution"],
  ["summary.json", "Summary", "JSON"],
  ["lahar.yaml", "Settings", "YAML"],
  ["run.log", "Log", "text"],
];
const COMBINED_FILES: [CombinedFile, string, string][] = [
  ["combined.tif", "Combined map", "GeoTIFF, full resolution"],
  ["combined.geojson", "Combined map", "GeoJSON, WGS 84"],
  ["combined.kml", "Combined map", "KML for Google Earth"],
  ["combined.json", "Areas", "JSON"],
];
const CLASS_NAMES = ["Titan3D flow only", "Lahar only", "Titan3D flow and lahar"];
/** What the map shows of a Titan3D run. */
type FlowMode = "zones" | "depth" | "combined";
const CHANCE_LIMITS = "Chance if a lahar starts, not how likely one is. Scatter of the equations only. Not an official hazard map.";
const NAMED_POINTS = 10; // on the map; there can be hundreds
const TABLE_ROWS = 10;
const folds = new Folds(["zones", "lahars", "flow"]);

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
  let sizes: number[] = []; // volumes, or shares of the deposit when a Titan3D run feeds the lahar
  let hidden = new Set<number>(); // sizes left out of the map
  let point: string | null = null; // null: all points
  let chanceOn = false; // the chance of one size, for all points, instead of the zones
  let chanceSize = 0;
  let tableSize = 0;
  let allRows = false;
  let band: Uint8Array = new Uint8Array(0);
  let detail = 1024;
  let vex = 1;
  // a Titan3D run on the same map
  let runs: { id: string; text: string }[] = [];
  let runId = "";
  let mode: FlowMode = "zones";
  let combined: Combined | null = null;
  let flowScale = 1;
  let flowError: string | null = null;
  let flowLoad: AbortController | null = null;
  let section: LaharSectionView | null = null;
  const layers = { streams: false, cone: true, points: true };

  const flows = (): LaharFlow[] => result!.meta.flows;
  const isShown = (f: LaharFlow) => (point === null || f.point === point) && !hidden.has(sizeOf(f));
  const linked = () => Boolean(result?.meta.source);
  const sizeText = (v: number) => (linked() ? sharesText([v]) : volumeText(v));
  const sizeList = (list: number[]) => (linked() ? `${sharesText(list)} of the deposit` : volumeList(list));
  /** The Titan3D run on the map now. */
  const flow = () => (combined && mode !== "zones" && !chanceOn ? { combined, mode, vmax: flowScale } : null);
  const largestFirst = (list: LaharPoint[]) => [...list].sort((a, b) => (b.deposit_m3 ?? b.upstream_km2) - (a.deposit_m3 ?? a.upstream_km2));
  const shownSizes = () => sizes.filter((v) => !hidden.has(v));

  const chanceIndex = () => sizes.indexOf(chanceSize);
  /** Share of the lahars behind the chance of this size that the terrain edge cut off. */
  function cutShare(): number {
    const cut = result!.meta.uncertainty!.cut_off.filter((_, f) => sizeOf(flows()[f]) === chanceSize);
    return cut.length ? cut.reduce((a, b) => a + b, 0) / cut.length : 0;
  }
  /** A share as whole per cent that never turns some into none, or part into all. */
  const percentOf = (share: number) => (share > 0 && share < 0.01 ? "under 1%" : share > 0.99 && share < 1 ? "over 99%" : `${num(100 * share)}%`);
  /** "a lahar of 1 million m³" */
  const oneLahar = () => (linked() ? `a lahar with ${sizeText(chanceSize)} of the deposit upstream` : `a lahar of ${sizeText(chanceSize)}`);

  // ----------------------------------------------------------------- map
  /** Draw what the filters leave. */
  function draw(): void {
    if (!result) return;
    stage.scene.setMarkers([], undefined, section?.gauges() ?? []);
    if (chanceOn) { drawChance(); return; }
    band = smallestSize(result, sizes, (f) => isShown(flows()[f]));
    const over = flow();
    // the cone is too close to the colours of the flow to show both
    const cone = layers.cone && !over;
    stage.scene.setOverlay(zoneTexels(result, band, sizes.length, { ...layers, cone }, over), ZONE_RIM);
    stage.scene.setPoints(mapPoints());
    const tokens = zoneTokens(sizes.length);
    const key: MapKey = [
      ...(over?.mode === "combined"
        ? CLASS_NAMES.map((text, i) => ({ symbol: "fill", colour: `var(${COMBINED_TOKENS[i]})`, text }) as const)
        : sizes.flatMap((v, i) => (hidden.has(v) ? [] : [{ symbol: "fill", colour: `var(${tokens[i]})`, text: sizeText(v) } as const]))),
      ...(cone && result.proximal ? [{ symbol: "area", colour: "var(--cone)", text: "Energy cone" } as const] : []),
      ...(layers.streams ? [{ symbol: "line", colour: "var(--stream)", text: "Stream" } as const] : []),
      ...(layers.points ? [{ symbol: "point", colour: "var(--start)", text: "Starting point" } as const] : []),
      ...(section?.active ? [{ symbol: "line", colour: "var(--accent)", text: "Cross-section" } as const] : []),
    ];
    stage.setColourbar(over?.mode === "depth" ? { mode: "max", vmax: flowScale, title: "Titan3D: maximum flow depth (m)", note: "deeper flow has the darkest colour", noOutline: true } : null);
    stage.setMapKey(key, over?.mode === "combined" ? "Ground covered by" : !shownSizes().length ? "" : sizes.length === 1 ? "Ground that lahars can cover"
      : linked() ? "Smallest share of the deposit that covers the ground" : "Smallest volume that covers the ground");
    drawText();
  }

  function drawChance(): void {
    stage.scene.setOverlay(chanceTexels(result!, result!.chance![chanceIndex()], layers), ZONE_RIM);
    stage.scene.setPoints(mapPoints());
    stage.setMapKey([
      ...(layers.cone && result!.proximal ? [{ symbol: "area", colour: "var(--cone)", text: "Energy cone" } as const] : []),
      ...(layers.streams ? [{ symbol: "line", colour: "var(--stream)", text: "Stream" } as const] : []),
      ...(layers.points ? [{ symbol: "point", colour: "var(--start)", text: "Starting point" } as const] : []),
      ...(section?.active ? [{ symbol: "line", colour: "var(--accent)", text: "Cross-section" } as const] : []),
    ]);
    stage.setScale({
      title: `Chance of being covered, ${sizeText(chanceSize)}${linked() ? " of the deposit" : ""}`,
      bytes: chanceRamp(),
      ticks: CHANCE_LEVELS.map((p) => ({ at: p / 100, text: `${p}%` })),
      notes: ["If a lahar starts, not how likely one is.", "Lines at 5, 50 and 95% appear as you zoom in."],
    });
    drawText();
  }

  function mapPoints(): MapPoint[] {
    return [...(section?.places() ?? []), ...startPoints()];
  }

  function startPoints(): MapPoint[] {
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
    if (chanceOn) { drawChanceText(); return; }
    const list = flows().filter(isShown);
    const cut = list.filter((f) => !f.complete).length;
    const badges: { text: string; warn?: boolean }[] = [];
    if (point !== null) badges.push({ text: `Only ${pointName(point)}` });
    if (hidden.size) badges.push({ text: `${hidden.size} of ${count(sizes.length, linked() ? "share" : "volume")} hidden` });
    if (flow()) badges.push({ text: `With Titan3D run “${combined!.meta.simulation.title}”` });
    if (cut) badges.push({ text: `${num(cut)} of ${count(list.length, "zone")} cut off by the terrain edge`, warn: true });
    if (stage.scene.view === "oblique" && vex !== 1) badges.push({ text: `Vertical exaggeration ${vex.toFixed(1)}×`, warn: true });
    stage.setBadges(badges);
    stage.setCaption(caption(list, cut), "Figure.", limits());
  }

  function drawChanceText(): void {
    const cut = cutShare();
    stage.setBadges([
      { text: `Chance for ${oneLahar()}` },
      ...(cut ? [{ text: `${percentOf(cut)} of these lahars cut off by the terrain edge`, warn: true }] : []),
      ...(stage.scene.view === "oblique" && vex !== 1 ? [{ text: `Vertical exaggeration ${vex.toFixed(1)}×`, warn: true }] : []),
    ]);
    stage.setCaption(chanceCaption(cut), "Figure.", CHANCE_LIMITS);
  }

  function chanceCaption(cut: number): string {
    const m = result!.meta;
    const u = m.uncertainty!;
    const areas = u.sizes[chanceIndex()].area_km2;
    return [
      `Chance that ${oneLahar()} covers the ground if it starts at ${m.points.length === 1 ? "the starting point" : `one of ${num(m.points.length)} starting points; where several reach the ground, the largest chance of any one`}, for “${job.name}” on ${m.dem} (${m.crs}).`,
      `At least ${u.levels_percent.map((p, i) => `${p}%: ${km2(areas[i])}`).join("; ")}.`,
      `Share of ${num(u.samples)} lahars per starting point, with section and area limits that scatter independently (an assumption) by factors of error of ${u.section_factor} and ${u.area_factor} (${u.published ? "Griswold and Iverson, 2008" : "set by the user"}).`,
      cut ? `${percentOf(cut)} of these lahars are cut off by the edge of the terrain: the chance beyond it is unknown, and near it the chance can be too low.` : "",
      section?.caption() ?? "",
      ...methodText(),
      CHANCE_LIMITS,
    ].filter(Boolean).join(" ");
  }

  /** What the reader must know: it stays visible when the caption is folded. */
  const limits = () => (flow()
    ? "The flow and the lahars come from different methods. Not an official hazard map."
    : "Areas only: no depth, speed or arrival time. Not an official hazard map.");

  function caption(list: LaharFlow[], cut: number): string {
    const m = result!.meta;
    const from = point !== null ? pointName(point) : count(m.points.length, "starting point");
    const cone = m.energy_cone;
    const over = flow();
    const sim = over?.combined.meta;
    const all = point === null && !hidden.size;
    return [
      sim && mode === "combined"
        ? `Ground that the Titan3D flow of “${sim.simulation.title}” (deeper than ${sim.threshold_m} m) and the lahars of “${job.name}” cover, on ${m.dem} (${m.crs}).${all ? ` Only the flow: ${km2(sim.areas.flow_only_km2)}. Only lahars: ${km2(sim.areas.lahar_only_km2)}. Both: ${km2(sim.areas.both_km2)}.` : ""}`
        : "",
      shownSizes().length
        ? `Areas that lahars of ${sizeList(shownSizes())} can cover from ${from}, for “${job.name}” on ${m.dem} (${m.crs}).${sizes.length > 1 && mode !== "combined" ? ` Colour: the smallest ${linked() ? "share" : "volume"} that covers the ground.` : ""}`
        : `No lahar is shown for “${job.name}” on ${m.dem} (${m.crs}).`,
      sim && mode === "depth" ? `Below the zones: maximum depth of the Titan3D flow of “${sim.simulation.title}”, where it exceeds ${sim.threshold_m} m.` : "",
      sim ? `Titan3D run ${sim.simulation.id}, ${num(sim.simulation.time_s)} s, terrain ${sim.simulation.dem}. Titan3D simulates the flow; LaharZ gives only the ground that a lahar of each volume can cover, without depth, speed or arrival time. ${sim.feeds_lahar || cone ? `Lahars start where streams leave the ${sim.feeds_lahar ? "flow" : "energy cone"}, so ground that only the flow covers is not safe from lahars.` : ""}`.trim() : "",
      hidden.size ? `Not shown: ${sizeList(sizes.filter((v) => hidden.has(v)))}.` : "",
      point !== null && m.points.length > 1 ? `The other ${count(m.points.length - 1, "starting point")} are not shown.`.replace("point are", "point is") : "",
      cut ? `${num(cut)} of ${count(list.length, "zone")} ${cut === 1 ? "is" : "are"} cut off by the edge of the terrain.` : "",
      section?.caption() ?? "",
      ...methodText(),
      limits(),
    ].filter(Boolean).join(" ");
  }

  /** Method, starting points, grid and origin: the same for zones and chance. */
  function methodText(): string[] {
    const m = result!.meta;
    const prov = m.provenance;
    const cone = m.energy_cone;
    const sha = typeof prov.dem_sha256 === "string" ? prov.dem_sha256.slice(0, 12) : "—";
    return [
      `LaharZ method (Schilling, 1998), rewritten after LaharZ 2.1.4 (Blair, 2024): ${FLOW_NAMES[m.flow_type].toLowerCase()}, c1 = ${m.c1}, c2 = ${m.c2}, ${m.diagonal === "corrected" ? "corrected diagonal sections" : "diagonal sections as in LaharZ"}, water to the ${m.flow_directions === "laharz" ? "lowest neighbour" : "steepest slope"}.`,
      m.source ? `Starting points: where streams leave the flow of the Titan3D run “${m.source.title}” (${m.source.simulation_id}) for the last time. Volume: deposit upstream × share${m.source.bulking_factor === 1 ? "" : ` × bulking factor ${m.source.bulking_factor}`}${m.source.add_deposit_to_terrain ? ", with the deposit on the terrain" : ""}.` : "",
      cone ? `Starting points: where streams leave an energy cone with H/L ${cone.hl} from ${lonLat(cone.apex_lon, cone.apex_lat)}.` : "",
      `Grid ${num(m.grid.dx, 1)} m (${num(m.grid.nx)} × ${num(m.grid.ny)} cells)${m.stride > 1 ? `, drawn with ${num(m.dx, 1)} m cells, coloured when any part is covered` : ""}.`,
      `Terrain: ${surfaceNote(stage.scene.surface)}${stage.scene.contoursOn ? ", with contours" : ""}${stage.scene.view === "plan" ? "" : `; perspective view, vertical exaggeration ${vex.toFixed(1)}×`}.`,
      `titan3d ${prov.titan3d_version ?? ""} (${prov.git_commit ?? "—"}), DEM sha256 ${sha}…, lahar ${job.id}.`,
    ];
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
    if (chanceOn) return chanceProbe(p, crs);
    const v = band[p.k];
    const over = flow();
    const depth = over ? (over.combined.depthQ[p.k] / 255) ** 2 * over.combined.meta.hmax : 0;
    const sources = v ? flows().filter((f, i) => sizeOf(f) === sizes[v - 1] && isShown(f) && has(result!.flows[i], p.k)).map((f) => pointName(f.point)) : [];
    const near = 10 * (stage.scene.planMetresPerPixel() ?? result.meta.dx);
    const start = layers.points ? result.meta.points.find((q) => (point === null || q.name === point) && Math.hypot(q.x - p.x, q.y - p.y) < near) : undefined;
    return [
      ["Position", lonLat(...toLonLat(crs, p.x, p.y))],
      ["Elevation", `${num(p.z)} m a.s.l.`],
      [linked() ? "Smallest share" : "Smallest volume", v ? sizeText(sizes[v - 1]) : "no lahar"],
      ...(v ? [["Starting at", `${sources.slice(0, 3).join(", ")}${sources.length > 3 ? ` and ${sources.length - 3} more` : ""}`] as [string, string]] : []),
      ...(over ? [["Flow depth", depth > over.combined.meta.threshold_m ? `${num(depth, 1)} m at most` : "no flow"] as [string, string]] : []),
      ...(over?.mode === "combined" ? [["Covered by", CLASS_NAMES[combinedClass(over.combined, band, p.k) - 1] ?? "neither"] as [string, string]] : []),
      ...(result.proximal && layers.cone && !over ? [["Energy cone", result.proximal[p.k] ? "inside" : "outside"] as [string, string]] : []),
      ...(start ? [["Starting point", pointName(start.name)], ["Upstream area", km2(start.upstream_km2)], ...(start.deposit_m3 ? [["Deposit upstream", volumeText(rounded(start.deposit_m3))]] : [])] as [string, string][] : []),
    ];
  }

  function chanceProbe(p: PickInfo, crs: string): ProbeRows {
    const v = result!.chance![chanceIndex()][p.k];
    const { samples } = result!.meta.uncertainty!;
    return [
      ["Position", lonLat(...toLonLat(crs, p.x, p.y))],
      ["Elevation", `${num(p.z)} m a.s.l.`],
      [linked() ? "Share" : "Volume", sizeText(chanceSize)],
      ["Chance", !v ? `none of ${num(samples)} lahars` : v === 100 ? `all ${num(samples)} lahars` : v === 1 ? "under 2%" : `${v}%`],
      ...(result!.proximal && layers.cone ? [["Energy cone", result!.proximal[p.k] ? "inside" : "outside"] as [string, string]] : []),
    ];
  }

  // --------------------------------------------------------------- panel
  /** The chance is for all points together, so choosing one goes back to the zones. */
  function showChance(on: boolean): void {
    const reframe = on && point !== null;
    chanceOn = on;
    if (on) point = null;
    draw();
    if (reframe) frame();
    refresh();
    if (reframe) section?.followPoint();
  }

  function choosePoint(name: string | null): void {
    chanceOn = false;
    point = name;
    draw();
    frame();
    refresh();
    section?.followPoint();
  }

  function zonesContent(): (HTMLElement | null)[] {
    if (!result!.chance) return zoneList();
    return [
      seg("Map", [["zones", "Zones"], ["chance", "Chance"]], chanceOn ? "chance" : "zones", (v) => showChance(v === "chance")),
      ...(chanceOn ? chanceContent() : zoneList()),
    ];
  }

  function chanceContent(): (HTMLElement | null)[] {
    const { points, uncertainty } = result!.meta;
    const u = uncertainty!;
    const cut = cutShare();
    return [
      sizes.length > 1 ? h("div", { class: "field inline-field" },
        h("label", { for: "chance-size" }, linked() ? "Share" : "Volume"),
        h("select", { id: "chance-size", onchange: (e: Event) => { chanceSize = Number((e.target as HTMLSelectElement).value); draw(); refresh(); } },
          sizes.map((v) => h("option", { value: v, selected: v === chanceSize }, sizeText(v))))) : null,
      h("table", { class: "measure-table lahar-table" },
        h("caption", { class: "sr-only" }, `Area with at least each chance, for each ${linked() ? "share" : "volume"}`),
        h("thead", {}, h("tr", {}, h("th", { scope: "col" }, linked() ? "Share" : "Volume"),
          u.levels_percent.map((p) => h("th", { scope: "col", class: "text-right" }, `≥ ${p}%`)))),
        h("tbody", {}, u.sizes.map((row, i) => h("tr", { "aria-current": sizes[i] === chanceSize ? "true" : undefined },
          h("th", { scope: "row" }, sizeText(sizes[i])), row.area_km2.map((a) => h("td", { class: "text-right" }, km2(a))))))),
      cut ? h("p", { class: "note text-warn" }, `${percentOf(cut)} of the lahars for ${sizeText(chanceSize)} reach the edge of the terrain. The chance beyond it is unknown, and near it the chance can be too low.`) : null,
      h("p", { class: "note" }, h("strong", {}, `This is the chance if ${oneLahar()} starts, not the chance that one happens.`),
        points.length > 1 ? " Where lahars from several points reach the ground, it is the largest chance of any one of them." : ""),
      h("p", { class: "hint" }, `It covers the scatter of the two LaharZ equations only, not the volume or the terrain. Section and area scatter independently, which is an assumption. Factors of error: ${u.section_factor} and ${u.area_factor}, ${u.published ? "from Griswold and Iverson (2008)" : "set by the user"}, with ${num(u.samples)} lahars per point and ${linked() ? "share" : "volume"}.`),
    ];
  }

  function zoneList(): (HTMLElement | null)[] {
    const { points, volumes: totals, energy_cone: cone, source } = result!.meta;
    const tokens = zoneTokens(sizes.length);
    const areaOf = (v: number, i: number) => (point === null ? totals[i].area_km2 : flows().find((f) => f.point === point && sizeOf(f) === v)?.area_km2 ?? 0);
    const volumeOf = (v: number, i: number) => (point === null ? totals[i].volume_m3 : flows().find((f) => f.point === point && sizeOf(f) === v)?.volume_m3 ?? 0);
    const start = points.find((p) => p.name === point);
    return [
      points.length > 1 ? h("div", { class: "field inline-field" },
        h("label", { for: "lahar-point" }, "Starting at"),
        h("select", { id: "lahar-point", onchange: (e: Event) => choosePoint((e.target as HTMLSelectElement).value || null) },
          h("option", { value: "", selected: point === null }, `All ${points.length} points`),
          largestFirst(points).map((p) => h("option", { value: p.name, selected: p.name === point }, pointName(p.name))))) : null,
      start ? h("p", { class: "note" }, `${start.deposit_m3 ? `${volumeText(rounded(start.deposit_m3))} of deposit and ` : ""}${km2(start.upstream_km2)} upstream, ${num(start.elevation_m)} m a.s.l.${start.on_stream ? start.moved_m ? ` Moved ${num(start.moved_m)} m to the stream.` : "" : " Not on a stream."}`) : null,
      h("ul", { class: "zone-list", "aria-label": source ? "Shares of the deposit" : "Volumes" }, sizes.map((v, i) => h("li", {},
        h("label", { class: "check" },
          h("input", { type: "checkbox", id: `zone-${i}`, checked: !hidden.has(v),
            onchange: () => {
              if (!hidden.delete(v)) hidden.add(v);
              section?.draw();
              draw();
              refresh();
            } }),
          h("span", { class: "class-swatch", style: `background:var(${tokens[i]})`, "aria-hidden": "true" }),
          source ? `${sizeText(v)}, ${volumeText(rounded(volumeOf(v, i)))}` : sizeText(v)),
        h("span", { class: "zone-area" }, km2(areaOf(v, i)))))),
      point === null && points.length > 1 ? h("p", { class: "hint" }, "Ground that several lahars cover counts once. This is not the area of a single event.") : null,
      source ? h("p", { class: "hint" }, `Shares of the deposit of “${source.title}”, ${point === null ? "with the volume of all lahars together" : "with the volume from this point"}.`) : null,
      cone && point === null ? h("p", { class: "hint" }, `The energy cone covers ${km2(cone.area_km2)} around its apex. Lahars start where streams leave it.`) : null,
    ];
  }

  function laharsContent(): (HTMLElement | null)[] {
    const { points } = result!.meta;
    const single = point !== null || points.length === 1;
    const list = flows().filter((f) => (single ? point === null || f.point === point : sizeOf(f) === tableSize));
    if (single) list.sort((a, b) => sizeOf(a) - sizeOf(b));
    else list.sort((a, b) => b.length_km - a.length_km);
    const rows = single || allRows ? list : list.slice(0, TABLE_ROWS);
    const ends = [...new Set(list.map(endOf))];
    return [
      !single && sizes.length > 1 ? h("div", { class: "field inline-field" },
        h("label", { for: "table-volume" }, linked() ? "Share" : "Volume"),
        h("select", { id: "table-volume", onchange: (e: Event) => { tableSize = Number((e.target as HTMLSelectElement).value); refresh(); } },
          sizes.map((v) => h("option", { value: v, selected: v === tableSize }, sizeText(v))))) : null,
      h("table", { class: "measure-table lahar-table" },
        h("caption", { class: "sr-only" }, single ? `Lahars of each ${linked() ? "share" : "volume"}` : "Lahars from each starting point, longest first"),
        h("thead", {}, h("tr", {},
          h("th", { scope: "col" }, single ? (linked() ? "Share" : "Volume") : "Point"),
          linked() ? h("th", { scope: "col", class: "text-right" }, "Volume") : null,
          h("th", { scope: "col", class: "text-right" }, "Length"),
          h("th", { scope: "col", class: "text-right" }, "Area"),
          h("th", { scope: "col" }, "Ends at"))),
        h("tbody", {}, rows.map((f) => h("tr", {},
          h("th", { scope: "row" }, single ? sizeText(sizeOf(f))
            : h("button", { type: "button", class: "link", title: `Show only ${pointName(f.point)}`, onclick: () => {
                choosePoint(f.point);
                panel.querySelector<HTMLElement>("#lahar-point")?.focus({ preventScroll: true });
              } }, f.point)),
          linked() ? h("td", { class: "text-right" }, volumeText(rounded(f.volume_m3))) : null,
          h("td", { class: "text-right" }, `${num(f.length_km, 1)} km`),
          h("td", { class: "text-right" }, km2(f.area_km2)),
          h("td", { class: f.complete ? "" : "text-warn" }, endOf(f)))))),
      !single && list.length > TABLE_ROWS ? h("div", {}, h("button", { type: "button", class: "btn small", id: "all-rows", "aria-expanded": String(allRows),
        onclick: () => { allRows = !allRows; refresh(); } }, allRows ? `Show the ${TABLE_ROWS} longest` : `Show all ${list.length}`)) : null,
      h("p", { class: "hint" }, `${ends.map((e) => `${e}: ${END_HELP[e]}`).join(". ")}.`),
    ];
  }

  // -------------------------------------------------------- Titan3D run
  async function loadRuns(): Promise<void> {
    const source = result!.meta.source;
    // the lahar keeps its own copy of the run that feeds it
    runs = source ? [{ id: source.simulation_id, text: `${source.title} (feeds this lahar)` }] : [];
    try {
      const { items } = await api.listSimulations(200);
      runs.push(...items.filter((r) => r.status === "completed" && r.id !== source?.simulation_id).map((r) => ({ id: r.id, text: `${r.name}, ${dateTime(r.finished_at)}` })));
    } catch {
      /* the run that feeds the lahar still works */
    }
    if (!disposed) refresh();
  }

  async function showRun(id: string, next: FlowMode = mode === "zones" ? "depth" : mode): Promise<void> {
    flowLoad?.abort();
    flowLoad = id ? new AbortController() : null;
    const signal = flowLoad?.signal;
    runId = id;
    combined = null;
    flowError = null;
    if (id) chanceOn = false; // the chance map shows no flow
    mode = id ? next : "zones";
    refresh();
    draw();
    if (!id) return;
    try {
      const data = await loadCombined(api.combinedUrl(job.id, id, detail), signal);
      if (disposed || signal!.aborted) return;
      combined = data;
      flowScale = depthScale(data);
    } catch (e) {
      if (disposed || signal!.aborted) return;
      flowError = (e as Error).message;
    }
    draw();
    refresh();
  }

  function flowContent(): (HTMLElement | null)[] {
    if (!runs.length) return [h("p", { class: "note" }, "This server has no completed Titan3D run to show with the zones.")];
    const meta = combined?.meta;
    const row = (name: string, a: CombinedAreas) => h("tr", {}, h("th", { scope: "row" }, name),
      ...[a.flow_only_km2, a.lahar_only_km2, a.both_km2].map((v) => h("td", { class: "text-right" }, km2(v))));
    const swatch = (i: number) => h("span", { class: "class-swatch", style: `background:var(${COMBINED_TOKENS[i]})`, "aria-hidden": "true" });
    return [
      h("div", { class: "field" },
        h("label", { for: "flow-run" }, "Show with"),
        h("select", { id: "flow-run", onchange: (e: Event) => void showRun((e.target as HTMLSelectElement).value) },
          h("option", { value: "", selected: !runId }, "No Titan3D run"),
          runs.map((r) => h("option", { value: r.id, selected: r.id === runId }, r.text)))),
      runId && !meta && !flowError ? h("div", { class: "progress" },
        h("span", { class: "note", role: "status" }, "Putting the run on this map…"),
        h("div", { class: "progress-track active indeterminate" }, h("div", { class: "progress-fill" }))) : null,
      flowError ? h("div", { class: "alert", role: "alert" }, h("strong", {}, "Cannot show this run: "), flowError,
        h("div", { class: "mt-2" }, h("button", { type: "button", class: "btn small", onclick: () => void showRun(runId, "depth") }, "Try again"))) : null,
      ...(meta ? [
        seg<FlowMode | "">("Map with this run", [["zones", "Zones"], ["depth", "Depth, zones"], ["combined", "Combined"]], chanceOn ? "" : mode, (v) => { mode = v || "zones"; chanceOn = false; draw(); refresh(); }),
        chanceOn ? h("p", { class: "note" }, "The chance map does not show this run. Choose a map here to return to it.") : null,
        h("table", { class: "measure-table lahar-table combined-table" },
          h("caption", { class: "sr-only" }, "Areas that the flow and the lahars cover"),
          h("thead", {}, h("tr", {}, h("th", { scope: "col" }, linked() ? "Share" : "Volume"),
            ...["Flow only", "Lahar only", "Both"].map((text, i) => h("th", { scope: "col", class: "text-right" }, mode === "combined" ? swatch(i) : null, text)))),
          h("tbody", {}, meta.areas_by_size.map((a) => row(sizeText(a.fraction ?? a.volume_m3 ?? 0), a)), row("All", meta.areas))),
        h("p", { class: "hint" }, `Areas for all starting points and ${linked() ? "shares" : "volumes"}; the flow counts where it was deeper than ${meta.threshold_m} m.`),
        h("p", { class: "note" }, h("strong", {}, "The two areas come from different methods. "),
          meta.feeds_lahar || result!.meta.energy_cone
            ? `Lahars start where streams leave the ${meta.feeds_lahar ? "flow" : "energy cone"}, so ground that only the flow covers is not safe from lahars.`
            : "Read them side by side, not as one hazard zone."),
        meta.warnings.length ? h("ul", { class: "note list-disc pl-5 grid gap-1" }, meta.warnings.map((w) => h("li", {}, w))) : null,
        h("ul", { class: "list" }, COMBINED_FILES.map(([name, label, kind]) => h("li", {},
          h("a", { class: "option", href: api.combinedFileUrl(job.id, runId, name), download: `${job.id}_${runId}_${name}` },
            icon("download"), h("span", { class: "name" }, label), h("span", { class: "text-muted text-xs" }, kind))))),
      ] : []),
    ];
  }

  const zones = h("div", { class: "contents" });
  const flowBox = h("div", { class: "contents" });
  const lahars = h("div", { class: "contents" });
  /** Update the filters and numbers; the rest of the panel does not change. */
  function refresh(): void {
    const restore = keepInput(panel);
    zones.replaceChildren(...kids(...zonesContent()));
    lahars.replaceChildren(...kids(...laharsContent()));
    flowBox.replaceChildren(...kids(...flowContent()));
    restore();
    folds.refresh(panel);
  }

  const dl = (rows: [string, string][]) => h("dl", { class: "params" }, rows.flatMap(([k, v]) => [h("dt", {}, k), h("dd", {}, v)]));
  const check = (text: string, on: boolean, set: (on: boolean) => void) =>
    h("label", { class: "check" }, h("input", { type: "checkbox", checked: on, onchange: (e: Event) => set((e.target as HTMLInputElement).checked) }), text);

  /** The section follows the map while its part of the panel is open. */
  function sectionFold(): HTMLElement {
    const { points, sections } = result!.meta;
    const longest = flows().reduce((a, b) => (b.length_km > a.length_km ? b : a));
    section = new LaharSectionView(job, {
      points: largestFirst(points).map((p) => p.name),
      pointName,
      longest,
      sizes,
      tokens: zoneTokens(sizes.length),
      sizeText,
      isHidden: (v) => hidden.has(v),
      only: () => (point === null && points.length === 1 ? points[0].name : point),
      available: Boolean(sections),
      changed: draw,
      zoomTo: (box) => stage.scene.focus(box),
    });
    const view = section;
    const fold = folds.section("section", "Cross-section", null, view.root);
    const follow = () => {
      view.setActive(fold.open);
      stage.onPick(view.picking ? (p) => view.pick(...toLonLat(result!.meta.crs!, p.x, p.y)) : undefined);
    };
    fold.addEventListener("toggle", follow);
    return fold;
  }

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
          h("strong", {}, m.uncertainty ? "Before you use these maps" : "Before you use these zones"),
          h("ul", { class: "list-disc pl-5 grid gap-1 mt-1" }, m.warnings.map((w) => h("li", {}, w))))) : null,
        folds.section("zones", m.uncertainty ? "Zones and chance" : "Zones", () => (linked() ? `${sharesText(sizes)} of the deposit` : volumesText(sizes)), zones),
        folds.section("lahars", "Length and end", () => count(flows().length, "lahar"), lahars),
        sectionFold(),
        folds.section("flow", "Titan3D run", () => (runId ? runs.find((x) => x.id === runId)?.text ?? runId : "None shown"), flowBox),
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
            ["Starting points", m.source ? "Streams that leave the Titan3D flow" : m.energy_cone ? `Energy cone, H/L ${m.energy_cone.hl}` : `${count(m.points.length, "point")} set by the user`],
            ...(m.source ? [
              ["Titan3D run", `${m.source.title} (${m.source.simulation_id})`],
              ["Its terrain", m.source.dem],
              ["Deposit", `${volumeText(rounded(m.source.deposit_in_area_m3))}, ${num((100 * m.source.deposit_upstream_m3) / m.source.deposit_in_area_m3)}% of it upstream of the points`],
              ["Deposit on the terrain", m.source.add_deposit_to_terrain ? "Yes" : "No"],
              ["Bulking factor", String(m.source.bulking_factor)],
              ["Smallest lahar", volumeText(m.source.min_volume_m3)],
            ] as [string, string][] : []),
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
      sizes = r.meta.volumes.map(sizeOf);
      if (first) tableSize = chanceSize = sizes[sizes.length - 1];
      combined = null; // on the cells of the old detail
      stage.scene.setMarkers([]);
      stage.scene.setTerrain(r);
      stage.scene.setVex(vex);
      stage.applySurface();
      stage.setTerrainLabel(`Terrain: ${r.meta.dem}`);
      stage.setCaptionActions([
        h("button", { type: "button", class: "btn small", onclick: () => stage.exportFigure(`titan3d_lahar_${job.id}${chanceOn ? `_chance_${chanceSize}` : ""}${flow() ? `_with_${runId}` : ""}${point === null ? "" : `_${point.replace(/[^\p{L}\p{N}]+/gu, "-")}`}${section?.active ? "_section" : ""}.png`, (width) => section?.figure(width) ?? null) },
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
      if (first) void loadRuns();
      else if (runId) void showRun(runId, mode);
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
    flowLoad?.abort();
    section?.dispose();
    stage.onPick(undefined);
    stage.scene.setMarkers([]);
    stage.hideMessage();
    stage.onViewChange = undefined;
    stage.onSurfaceChange = undefined;
    stage.scene.onThemeChange = undefined;
    stage.setProbe(undefined);
    stage.setCaptionActions([]);
    stage.setColourbar(null);
    stage.setMapKey([]);
    stage.scene.setPoints([]);
    stage.scene.setOverlay(null);
    stage.setSurfaceContext("terrain");
  };
}
