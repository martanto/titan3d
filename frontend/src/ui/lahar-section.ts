// Cross-section of the valley at a place on a lahar's channel, as LaharZ fills it.
import { api, type Lahar, type LaharSection, type SectionLine } from "../api/client";
import type { DomainBox, Gauge, MapPoint } from "../scene/engine";
import { sizeOf } from "../scene/lahar";
import { debounce, download, h, icon, kids } from "./dom";
import { keepInput, seg } from "./fields";
import { lonLat, num } from "./format";
import { runLaharAgain } from "./run-actions";
import { endsOf, sectionPlot, type PlotLevel, type SectionPlot } from "./section-plot";

type Level = SectionLine["levels"][number];
type Place = { point?: string; lon: number; lat: number } | { point: string; distance_km: number };

const PLOT = { width: 304, height: 200 };
const NOT_DEPTH = "The level only sets how wide the zone is. It is not a forecast of the flow depth.";
/** What the reader must know about a level that did not fill its section. */
const STATUS: Record<Level["status"], string> = {
  filled: "",
  edge: "cut off by the terrain edge, so too narrow",
  area: "the lahar ends here, because it has covered its whole area",
  before: "ended upstream",
};
const letters = (line: SectionLine) => endsOf(line).join("–");
const fileText = (text: string) => text.replace(/[^\p{L}\p{N}.]+/gu, "-");

export interface SectionHost {
  /** Names of the starting points in the order of the page's list. */
  points: string[];
  pointName: (name: string) => string;
  /** Starting point of the longest lahar: where the first section is. */
  longest: { point: string; length_km: number };
  sizes: number[];
  tokens: string[];
  sizeText: (size: number) => string;
  isHidden: (size: number) => boolean;
  /** The only starting point on the map, or null for all. */
  only: () => string | null;
  /** False when the run comes from a version that did not keep the channels. */
  available: boolean;
  /** The line on the map or its text changed. */
  changed: () => void;
  zoomTo: (box: DomainBox) => void;
}

export class LaharSectionView {
  readonly root = h("div", { class: "contents" });
  private job: Lahar;
  private host: SectionHost;
  private data: LaharSection | null = null;
  private line: string | null = null; // null: the one across the channel
  private plot: SectionPlot | null = null;
  private marked: number | null = null;
  private load: AbortController | null = null;
  private asked: Place | null = null;
  private on = false;

  private pointBox = h("div", { class: "contents" });
  private range = h("input", { type: "range", id: "section-distance", min: 0, step: 0.01, value: 0 });
  private rangeOut = h("output", { for: "section-distance" }, "");
  private about = h("p", { class: "note" });
  private lineBox = h("div", { class: "contents" });
  private lineNote = h("p", { class: "note", hidden: true }, "The channel runs diagonally here. This lahar uses the diagonal sections of the original LaharZ, which fill the line along the channel instead of the one across it.");
  private scaleText = h("span");
  private plotBox = h("div", { class: "plot-box", role: "slider", tabindex: 0, "aria-label": "Position on the cross-section", "aria-valuemin": 0, "aria-valuemax": 0, "aria-valuenow": 0 });
  private readout = h("p", { class: "note plot-readout" });
  private table = h("div", { class: "contents" });
  private problem = h("div", { class: "contents", role: "alert" });

  constructor(job: Lahar, host: SectionHost) {
    this.job = job;
    this.host = host;
    if (!host.available) {
      this.root.replaceChildren(
        h("p", { class: "note" }, "A version before 1.3.0 calculated this lahar and did not keep its channels. Run it again to see cross-sections; the zones stay the same."),
        h("div", {}, runLaharAgain(job.id)));
      return;
    }
    const later = debounce(() => this.ask({ point: this.point(), distance_km: Number(this.range.value) }), 60);
    this.range.addEventListener("input", () => {
      this.showDistance(Number(this.range.value));
      later();
    });
    this.installCursor();
    this.root.replaceChildren(
      h("p", { class: "note" }, "Click a channel on the map, or choose a place along it."),
      this.pointBox,
      h("div", { class: "field" }, h("label", { for: "section-distance" }, "Distance along the channel ", this.rangeOut), this.range),
      this.about,
      this.problem,
      this.lineBox,
      this.lineNote,
      h("div", { class: "chart" },
        h("div", { class: "chart-title" }, h("span", {}, "Elevation (m a.s.l.)"), this.scaleText),
        this.plotBox, this.readout),
      this.table,
      h("p", { class: "note" }, h("strong", {}, NOT_DEPTH)),
      h("p", { class: "hint" }, "At every cell of the channel LaharZ raises a level until the cross-section below it reaches the limit of the volume. It does so on three lines; the zone is all the ground that they cover."),
      h("div", { class: "flex flex-wrap gap-2" },
        h("button", { type: "button", class: "btn small", onclick: () => this.zoom() }, icon("target"), "Zoom to the line"),
        h("button", { type: "button", class: "btn small", onclick: () => this.saveCsv() }, icon("download"), "Save as CSV")),
    );
  }

  /** Whether a section is on the map now. */
  get active(): boolean {
    return this.on && this.data !== null;
  }

  /** Whether a click on the map moves the section. */
  get picking(): boolean {
    return this.on && this.host.available;
  }

  setActive(on: boolean): void {
    this.on = on;
    if (!on) this.load?.abort();
    else if (this.host.available && !this.data) this.start();
    this.host.changed();
  }

  /** The map shows other starting points. */
  followPoint(): void {
    if (!this.host.available) return;
    const only = this.host.only();
    if (this.data && (!only || this.data.points.includes(only))) this.drawPoints();
    else if (this.on) this.start();
    else this.data = null;
  }

  pick(lon: number, lat: number): void {
    this.ask({ point: this.host.only() ?? undefined, lon, lat });
  }

  dispose(): void {
    this.load?.abort();
  }

  // ------------------------------------------------------------------ data
  private point(): string {
    return this.host.only() ?? this.data?.point ?? this.host.longest.point;
  }

  /** Not at the starting point: channels are more telling further down. */
  private start(): void {
    const { point, length_km } = this.host.longest;
    const own = this.point();
    this.ask({ point: own, distance_km: own === point ? length_km / 4 : 1 });
  }

  private ask(place: Place): void {
    this.load?.abort();
    const load = (this.load = new AbortController());
    this.asked = place;
    this.plotBox.setAttribute("aria-busy", "true");
    if (!this.data) this.about.textContent = "Reading the valley…";
    api.laharSection(this.job.id, place, load.signal).then((data) => {
      if (load.signal.aborted) return;
      this.data = data;
      this.problem.replaceChildren();
      this.draw();
      this.host.changed();
    }, (e: Error) => {
      if (load.signal.aborted) return;
      this.about.textContent = "";
      this.problem.replaceChildren(h("div", { class: "alert" }, h("strong", {}, "Cannot show the cross-section: "), e.message,
        h("div", { class: "mt-2" }, h("button", { type: "button", class: "btn small", onclick: () => this.ask(this.asked!) }, "Try again"))));
    }).finally(() => {
      if (!load.signal.aborted) this.plotBox.removeAttribute("aria-busy");
    });
  }

  private current(): SectionLine | null {
    const lines = this.data?.lines;
    return lines?.find((l) => l.name === this.line) ?? lines?.[0] ?? null;
  }

  private levels(line: SectionLine): PlotLevel[] {
    return line.levels.flatMap((level) => {
      const size = sizeOf({ fraction: level.fraction ?? undefined, volume_m3: level.volume_m3 });
      return this.host.isHidden(size) ? [] : [{ level, colour: this.host.tokens[this.host.sizes.indexOf(size)] }];
    });
  }

  private nameOf(level: Level): string {
    return this.host.sizeText(level.fraction ?? level.volume_m3);
  }

  /** The map shows the lahars of all points, so its colour here can come from another one. */
  private statusOf(level: Level): string {
    const { point, points } = this.data!;
    if (level.status !== "before" || points.length < 2 || this.host.only()) return STATUS[level.status];
    return `the lahar from ${this.host.pointName(point)} ended upstream; one from another point can still come this far`;
  }

  // --------------------------------------------------------------- drawing
  private showDistance(km: number): void {
    const of = this.data ? ` of ${num(this.data.length_km, 2)}` : "";
    this.rangeOut.textContent = `${num(km, 2)}${of} km`;
    this.range.setAttribute("aria-valuetext", `${num(km, 2)} km`);
  }

  private drawPoints(): void {
    const { points, pointName, only } = this.host;
    if (points.length < 2) return;
    const restore = keepInput(this.pointBox);
    this.pointBox.replaceChildren(h("div", { class: "field inline-field" },
      h("label", { for: "section-point" }, "Lahars from"),
      h("select", { id: "section-point", disabled: only() !== null, onchange: (e: Event) => {
        const point = (e.target as HTMLSelectElement).value;
        this.ask({ point, distance_km: Number(this.range.value) });
      } }, points.map((p) => h("option", { value: p, selected: p === this.point() }, pointName(p))))));
    restore();
  }

  /** Draw the section again, for example when the filters of the map changed. */
  draw(): void {
    const { data } = this;
    const line = this.current();
    if (!data || !line) return;
    this.drawPoints();
    this.range.max = String(data.length_km);
    this.range.value = String(data.distance_km);
    this.showDistance(data.distance_km);
    const others = data.points.length - 1;
    const moved = data.moved_m ?? 0;
    this.about.textContent = [
      `${lonLat(data.lon, data.lat)}, ${num(data.elevation_m)} m a.s.l.`,
      moved > 3 * this.data!.lines[0].spacing_m ? `The nearest channel is ${num(moved)} m from where you clicked.` : "",
      others ? `Lahars from ${num(others)} other ${others === 1 ? "point" : "points"} pass here too.` : "",
    ].filter(Boolean).join(" ");
    const restore = keepInput(this.root);
    this.lineBox.replaceChildren(seg("Line", data.lines.map((l): [string, string, string] => [l.name, letters(l), l.across ? "across" : ""]), line.name, (name) => {
      this.line = data.lines.find((l) => l.name === name)!.across ? null : name;
      this.draw();
      this.host.changed();
    }));
    restore();
    this.lineNote.hidden = data.lines.some((l) => l.across);
    const levels = this.levels(line);
    this.plot = sectionPlot(line, levels, PLOT);
    this.plotBox.replaceChildren(this.plot.svg);
    this.scaleText.textContent = `Vertical exaggeration ${num(this.plot.exaggeration, 1)}×`;
    this.plotBox.setAttribute("aria-valuemax", String(line.distance_m.length - 1));
    this.mark(null);
    this.drawTable(levels);
  }

  private drawTable(levels: PlotLevel[]): void {
    const notes = levels.filter(({ level }) => STATUS[level.status]);
    const share = levels[0]?.level.fraction ? "Share" : "Volume";
    const cell = (v: number | null, digits = 0) => h("td", { class: "text-right" }, v === null ? "—" : num(v, digits));
    this.table.replaceChildren(...kids(
      levels.length ? h("table", { class: "measure-table lahar-table section-table" },
        h("caption", { class: "sr-only" }, "Level, width and cross-section of each lahar on this line"),
        h("thead", {}, h("tr", {}, h("th", { scope: "col" }, share),
          ["Level (m)", "Width (m)", "Section (m²)"].map((t) => h("th", { scope: "col", class: "text-right" }, t)))),
        h("tbody", {}, levels.map(({ level, colour }) => h("tr", {},
          h("th", { scope: "row" }, h("span", { class: "class-swatch", style: `background:var(${colour})`, "aria-hidden": "true" }), this.nameOf(level)),
          cell(level.level_m, 1), cell(level.width_m), cell(level.area_m2))))) : h("p", { class: "note" }, "All volumes are hidden. Show one under Zones."),
      notes.length ? h("ul", { class: "note list-disc pl-5 grid gap-1" }, notes.map(({ level }) =>
        h("li", { class: level.status === "edge" ? "text-warn" : "" }, `${this.nameOf(level)}: ${this.statusOf(level)}.`))) : null,
    ));
  }

  // ---------------------------------------------------------------- cursor
  private installCursor(): void {
    let box: DOMRect | null = null;
    const move = (e: PointerEvent) => {
      box ??= this.plotBox.getBoundingClientRect();
      if (this.plot) this.mark(this.plot.at((e.clientX - box.left) / box.width));
    };
    this.plotBox.addEventListener("pointerenter", () => (box = null));
    this.plotBox.addEventListener("pointermove", move);
    this.plotBox.addEventListener("pointerdown", (e) => { box = null; move(e); });
    this.plotBox.addEventListener("pointerleave", (e) => { if (e.pointerType === "mouse") this.mark(null); });
    this.plotBox.addEventListener("blur", () => this.mark(null));
    this.plotBox.addEventListener("keydown", (e) => {
      const line = this.current();
      if (!line) return;
      const last = line.distance_m.length - 1;
      const now = this.marked ?? line.distance_m.indexOf(0);
      const to = ({ ArrowLeft: now - 1, ArrowDown: now - 1, ArrowRight: now + 1, ArrowUp: now + 1, PageDown: now - 10, PageUp: now + 10, Home: 0, End: last } as Record<string, number>)[e.key];
      if (to === undefined) return;
      e.preventDefault();
      this.mark(Math.min(Math.max(to, 0), last));
    });
  }

  private mark(i: number | null): void {
    const line = this.current()!;
    this.marked = i;
    this.plot!.mark(i);
    const k = i ?? line.distance_m.indexOf(0);
    const [x, z] = [line.distance_m[k], line.elevation_m[k]];
    const under = this.levels(line).filter(({ level }) => level.level_m !== null && x > level.from_m! && x < level.to_m!);
    const side = endsOf(line)[x < 0 ? 0 : 1];
    const text = [
      x ? `${num(Math.abs(x))} m ${side} of the channel` : "In the channel",
      z === null ? "no terrain" : `ground at ${num(z, 1)} m`,
      under.length ? `reached by ${under.map(({ level }) => this.nameOf(level)).join(", ")}` : "reached by no lahar",
    ].join(", ");
    this.readout.textContent = `${text}.`;
    this.plotBox.setAttribute("aria-valuenow", String(k));
    this.plotBox.setAttribute("aria-valuetext", text);
  }

  // ---------------------------------------------------- map, text and files
  gauges(): Gauge[] {
    const line = this.current();
    if (!this.active || !line) return [];
    return [{ points: line.ends as [number, number][], selected: true, plain: true }];
  }

  places(): MapPoint[] {
    return this.active ? [{ kind: "place", x: this.data!.x, y: this.data!.y, label: "Section" }] : [];
  }

  /** Two sentences for the caption of the figure. */
  caption(): string {
    const line = this.current();
    if (!this.active || !line) return "";
    const d = this.data!;
    const parts = this.levels(line).map(({ level }) => (level.level_m === null ? `${this.nameOf(level)}: ${STATUS.before}`
      : `${this.nameOf(level)}: ${num(level.level_m, 1)} m a.s.l., ${num(level.width_m)} m wide${STATUS[level.status] ? ` (${STATUS[level.status]})` : ""}`));
    return `Blue line: cross-section ${letters(line)} at ${num(d.distance_km, 2)} km along the channel from ${this.host.pointName(d.point)} (${lonLat(d.lon, d.lat)}). ${parts.length ? `Levels: ${parts.join("; ")}. ` : ""}${NOT_DEPTH}`;
  }

  /** The plot for a figure, `width` CSS pixels wide. */
  figure(width: number): SVGSVGElement | null {
    const line = this.current();
    if (!this.active || !line) return null;
    const levels = this.levels(line);
    const size = { width, height: 260 };
    const { exaggeration } = sectionPlot(line, levels, { ...size, title: " " });
    return sectionPlot(line, levels, { ...size, title: `Cross-section at ${num(this.data!.distance_km, 2)} km. Elevation (m a.s.l.), vertical exaggeration ${num(exaggeration, 1)}×` }).svg;
  }

  private zoom(): void {
    const line = this.current();
    if (!line) return;
    const [[ax, ay], [bx, by]] = line.ends;
    const half = Math.max(Math.abs(bx - ax), Math.abs(by - ay));
    const [x, y] = [(ax + bx) / 2, (ay + by) / 2];
    this.host.zoomTo({ west: x - half, east: x + half, south: y - half, north: y + half });
  }

  private saveCsv(): void {
    const line = this.current();
    if (!line) return;
    const last = line.distance_m.length - 1;
    const [[ax, ay], [bx, by]] = line.ends;
    const levels = this.levels(line);
    const unit = (level: Level) => (level.fraction ? `${Number((level.fraction * 100).toFixed(2))}pct` : `${level.volume_m3}m3`);
    const head = ["distance_m", "x", "y", "elevation_m", ...levels.map(({ level }) => `level_m_${unit(level)}`)];
    const rows = line.distance_m.map((x, i) => [
      x, (ax + ((bx - ax) * i) / last).toFixed(2), (ay + ((by - ay) * i) / last).toFixed(2), line.elevation_m[i] ?? "",
      ...levels.map(({ level }) => (level.level_m !== null && x > level.from_m! && x < level.to_m! ? level.level_m : "")),
    ]);
    const d = this.data!;
    download(new Blob([[head, ...rows].map((r) => r.join(",")).join("\r\n"), "\r\n"], { type: "text/csv" }),
      `${this.job.id}_section_${fileText(d.point)}_${d.distance_km.toFixed(2)}km_${letters(line).replace("–", "-")}.csv`);
  }
}
