// Stage: WebGL scene + map furniture + colourbar + caption + probe + messages.
// Every view is a figure: export composites map, furniture, colourbar and caption.
import { paintPlot } from "./section-plot";
import { FlowScene, type PickInfo, type SurfaceKind, type ViewKind } from "../scene/engine";
import { drawFurniture } from "../scene/furniture";
import { type FlowMode, RAMP_CITATION, RAMP_NAME, rampBytes, rampCss, depthMode } from "../scene/ramps";
import { download, h, svg } from "./dom";
import { num } from "./format";

const $ = <T extends HTMLElement>(id: string) => document.getElementById(id) as T;
const css = (n: string) => getComputedStyle(document.documentElement).getPropertyValue(n).trim();

export interface ColourbarSpec {
  mode: FlowMode;
  vmax: number; // m (depth/max) or m/s (speed)
  plain?: boolean; // presenter wording
  note?: string;
  title?: string;
  /** The field is drawn as texels: shallow flow is always left out, without an outline. */
  noOutline?: boolean;
}

/** A linear scale from 0 to 1 with colours of its own. `at` of a tick also marks a line on the map. */
export interface OwnScale {
  title: string;
  bytes: Uint8Array;
  ticks: { at: number; text: string }[];
  notes: string[];
}

export type ProbeRows = [string, string][];

/** Key to the surface classes of a material map. */
export type ClassLegend = { colour: string; text: string }[];
/** Symbols on the map and what they mean. */
export type MapKey = { symbol: "fill" | "line" | "area" | "point" | "apex"; colour: string; text: string }[];
const SHAPES: Partial<Record<MapKey[number]["symbol"], string>> = {
  point: '<circle cx="8" cy="8" r="5"/>',
  apex: '<path d="M8 2 14.5 13.5h-13z"/>',
};
function keySymbol(symbol: MapKey[number]["symbol"], colour: string): Element {
  const shape = SHAPES[symbol];
  const el = shape ? svg(`<svg viewBox="0 0 16 16" aria-hidden="true">${shape}</svg>`) : h("span", { "aria-hidden": "true" });
  el.setAttribute("class", `key-symbol ${symbol}`);
  el.setAttribute("style", `--key:${colour}`);
  return el;
}
const LEGEND_ROWS = 12; // in the exported figure

const TITLES: Record<FlowMode, [string, string]> = {
  depth: ["Flow depth h (m)", "Flow thickness (m)"],
  speed: ["Flow speed |u| (m/s)", "Flow speed (m/s)"],
  max: ["Maximum flow depth over the run (m)", "Deepest flow reached (m)"],
  solid_depth: ["Solid equivalent depth (m)", "Solid equivalent depth (m)"],
  fluid_depth: ["Fluid equivalent depth (m)", "Fluid equivalent depth (m)"],
  solid_speed: ["Solid speed (m/s)", "Solid speed (m/s)"],
  fluid_speed: ["Fluid speed (m/s)", "Fluid speed (m/s)"],
  solid_fraction: ["Solid volume fraction (%)", "Solid by volume (%)"],
};

export class Stage {
  readonly scene: FlowScene;
  private furniture = $<HTMLCanvasElement>("furniture");
  private gl = $<HTMLCanvasElement>("gl");
  private colourbar = $<HTMLDivElement>("colourbar");
  private caption = $<HTMLDivElement>("caption");
  private probeEl = $<HTMLDivElement>("probe");
  private playback = $<HTMLDivElement>("playback");
  private message = $<HTMLDivElement>("stageMessage");
  private badges = $<HTMLDivElement>("badges");
  private pickHandler?: (p: PickInfo) => void;
  private probeProvider?: (p: PickInfo) => ProbeRows | null;
  private cb?: ColourbarSpec;
  private own?: OwnScale;
  private classLegend: ClassLegend = [];
  private mapKey: MapKey = [];
  private mapKeyTitle = "";
  private captionText = "";
  private captionLine = h("p", { id: "captionText" });
  private captionFixed = h("strong", { class: "caption-fixed" });
  private captionMore = h("button", { type: "button", class: "caption-more", "aria-controls": "captionText", "aria-expanded": "false", hidden: true }, "More");
  private captionActions = h("div", { class: "caption-actions" });
  // Terrain views default to the natural surface; under data layers the hillshade
  // keeps colour reserved for data (each context remembers the user's choice).
  private surfaceContext: "terrain" | "data" = "terrain";
  private surfacePref: Record<"terrain" | "data", SurfaceKind> = {
    terrain: (localStorage.getItem("titan3d.surface") as SurfaceKind) || "natural",
    data: (localStorage.getItem("titan3d.surface.data") as SurfaceKind) || "relief",
  };
  /** Called after the terrain surface changes (views refresh their caption). */
  onSurfaceChange?: () => void;
  /** Called after switching between plan and 3D (views refresh their caption). */
  onViewChange?: () => void;

  constructor() {
    this.scene = new FlowScene(this.gl);
    this.scene.onRender(() => this.drawFurniture());
    const plan = $<HTMLButtonElement>("viewPlan");
    const v3d = $<HTMLButtonElement>("view3d");
    const setView = (v: ViewKind) => {
      this.scene.setView(v);
      plan.setAttribute("aria-pressed", String(v === "plan"));
      v3d.setAttribute("aria-pressed", String(v === "oblique"));
      this.probeEl.hidden = true;
      this.onViewChange?.();
    };
    plan.onclick = () => setView("plan");
    v3d.onclick = () => setView("oblique");
    $<HTMLButtonElement>("surfNatural").onclick = () => this.chooseSurface("natural");
    $<HTMLButtonElement>("surfRelief").onclick = () => this.chooseSurface("relief");
    $<HTMLButtonElement>("surfClasses").onclick = () => this.chooseSurface("classes");
    this.applySurface();
    $<HTMLButtonElement>("zoomIn").onclick = () => this.scene.zoomBy(0.8);
    $<HTMLButtonElement>("zoomOut").onclick = () => this.scene.zoomBy(1.25);
    $<HTMLButtonElement>("zoomFit").onclick = () => this.scene.fit();
    this.caption.replaceChildren(this.captionLine, this.captionFixed, this.captionMore, this.captionActions);
    this.captionMore.onclick = () => {
      const open = this.caption.classList.toggle("open");
      this.captionMore.setAttribute("aria-expanded", String(open));
      this.captionMore.textContent = open ? "Less" : "More";
      this.fitCaption();
    };
    new ResizeObserver(() => this.fitCaption()).observe(this.captionLine);
    this.installPointer();
    this.gl.tabIndex = 0;
    this.gl.addEventListener("keydown", (e) => {
      if (e.key === "+" || e.key === "=") this.scene.zoomBy(0.8);
      else if (e.key === "-") this.scene.zoomBy(1.25);
      else if (e.key === "0") this.scene.fit();
      else return;
      e.preventDefault();
    });
  }

  chooseSurface(k: SurfaceKind): void {
    this.surfacePref[this.surfaceContext] = k;
    // Classes exist for some DEMs only, so this choice is not kept for the next visit.
    if (k !== "classes") localStorage.setItem(this.surfaceContext === "data" ? "titan3d.surface.data" : "titan3d.surface", k);
    this.applySurface();
  }

  /** Also call this after the terrain changes: only some DEMs have classes. */
  applySurface(): void {
    const classes = this.surfaceContext === "terrain" && this.scene.hasClasses;
    const pref = this.surfacePref[this.surfaceContext];
    const k = pref === "classes" && !classes ? "natural" : pref;
    $("surfClasses").hidden = !classes;
    $("surfClasses").setAttribute("aria-pressed", String(k === "classes"));
    this.scene.setSurface(k);
    this.scene.setTerrainMute(this.surfaceContext === "data" && k === "natural" ? 0.6 : 0);
    $("surfNatural").setAttribute("aria-pressed", String(k === "natural"));
    $("surfRelief").setAttribute("aria-pressed", String(k === "relief"));
    if (!this.cb && !this.own) this.drawClassLegend();
    this.onSurfaceChange?.();
  }

  /** "data" when a flow layer is drawn over the terrain (Results), else "terrain". */
  setSurfaceContext(c: "terrain" | "data"): void {
    this.surfaceContext = c;
    this.applySurface();
  }

  /** Terrain name shown in the top bar. */
  setTerrainLabel(text: string): void {
    const el = document.getElementById("demIndicator");
    if (el) el.textContent = text;
  }

  /** Controls between the map and its caption, or none. */
  setPlayback(...nodes: HTMLElement[]): void {
    this.playback.replaceChildren(...nodes);
    this.playback.hidden = !nodes.length;
  }

  /** Buttons shown beside the figure caption (export, copy). */
  setCaptionActions(nodes: HTMLElement[]): void {
    this.captionActions.replaceChildren(...nodes);
  }

  setView(v: ViewKind): void {
    (v === "plan" ? $("viewPlan") : $("view3d")).click();
  }

  private installPointer(): void {
    let down: { x: number; y: number; t: number } | null = null;
    let raf = 0;
    let last: PointerEvent | null = null;
    this.gl.addEventListener("pointerdown", (e) => {
      down = { x: e.clientX, y: e.clientY, t: performance.now() };
    });
    this.gl.addEventListener("pointerup", (e) => {
      if (!down) return;
      const moved = Math.hypot(e.clientX - down.x, e.clientY - down.y);
      const quick = performance.now() - down.t < 600;
      down = null;
      if (moved > 5 || !quick) return;
      const p = this.scene.pick(e.clientX, e.clientY);
      if (!p) return;
      if (this.pickHandler) this.pickHandler(p);
      else if (e.pointerType !== "mouse") this.showProbe(p, e.clientX, e.clientY);
    });
    this.gl.addEventListener("pointermove", (e) => {
      if (e.pointerType !== "mouse" || down) return;
      last = e;
      if (!raf)
        raf = requestAnimationFrame(() => {
          raf = 0;
          if (!last) return;
          const p = this.scene.pick(last.clientX, last.clientY);
          if (p) this.showProbe(p, last.clientX, last.clientY);
          else this.probeEl.hidden = true;
        });
    });
    this.gl.addEventListener("pointerleave", () => {
      this.probeEl.hidden = true;
    });
  }

  private showProbe(p: PickInfo, cx: number, cy: number): void {
    const rows = this.probeProvider?.(p);
    if (!rows) {
      this.probeEl.hidden = true;
      return;
    }
    this.probeEl.replaceChildren(h("dl", {}, rows.flatMap(([k, v]) => [h("dt", {}, k), h("dd", {}, v)])));
    const r = this.gl.getBoundingClientRect();
    const x = cx - r.left;
    const y = cy - r.top;
    this.probeEl.hidden = false;
    const w = this.probeEl.offsetWidth;
    const hh = this.probeEl.offsetHeight;
    this.probeEl.style.left = `${Math.min(x + 16, r.width - w - 8)}px`;
    this.probeEl.style.top = `${Math.max(8, Math.min(y + 16, r.height - hh - 8))}px`;
  }

  onPick(f: ((p: PickInfo) => void) | undefined): void {
    this.pickHandler = f;
  }

  setProbe(f: ((p: PickInfo) => ProbeRows | null) | undefined): void {
    this.probeProvider = f;
    if (!f) this.probeEl.hidden = true;
  }

  private furnitureStyle() {
    const tools = document.querySelector<HTMLElement>(".stage-tools");
    return {
      ink: css("--fg") || "#15181c",
      paper: css("--panel") || "#fff",
      grid: css("--grid-line") || "rgba(0,0,0,.35)",
      font: css("--font") || "sans-serif",
      reserveTopRight: tools && tools.offsetTop < 40 ? tools.offsetWidth + 24 : 0,
    };
  }

  private drawFurniture(): void {
    const c = this.furniture;
    const dpr = Math.min(devicePixelRatio, 2);
    const w = Math.round(c.clientWidth * dpr);
    const hh = Math.round(c.clientHeight * dpr);
    if (c.width !== w || c.height !== hh) {
      c.width = w;
      c.height = hh;
    }
    const ctx = c.getContext("2d");
    if (ctx) drawFurniture(ctx, this.scene, this.furnitureStyle());
  }

  // ---------------------------------------------------------------- chrome
  showMessage(kind: "loading" | "error" | "empty", title: string, body?: string, action?: HTMLElement): void {
    this.message.className = kind === "error" ? "stage-message error" : "stage-message";
    this.message.replaceChildren(
      h(
        "div",
        { class: "box", role: kind === "error" ? "alert" : "status" },
        h("h2", {}, title),
        body ? h("p", { class: "text-muted" }, body) : null,
        action ?? null,
      ),
    );
    this.message.hidden = false;
  }

  hideMessage(): void {
    this.message.hidden = true;
  }

  setBadges(items: { text: string; warn?: boolean }[]): void {
    this.badges.replaceChildren(...items.map((b) => h("span", { class: `badge${b.warn ? " warn" : ""}` }, b.text)));
  }

  setClassLegend(items: ClassLegend): void {
    this.classLegend = items;
    if (!this.cb && !this.own) this.drawClassLegend();
  }

  /** Explain the symbols of a view that draws no data field; an empty key removes it. */
  setMapKey(items: MapKey, title = ""): void {
    this.mapKey = items;
    this.mapKeyTitle = title;
    this.setColourbar(this.cb ?? null);
  }

  /** The legend takes the colourbar's place, because classes are never drawn under data. */
  private drawClassLegend(): void {
    const shown = this.scene.surface === "classes" && this.classLegend.length > 0;
    this.colourbar.hidden = !shown && !this.mapKey.length;
    this.colourbar.classList.toggle("map-key", !shown);
    if (!shown) {
      if (this.mapKey.length)
        this.colourbar.replaceChildren(...this.keyNodes());
      return;
    }
    this.colourbar.replaceChildren(
      h("div", { class: "cb-title" }, "Surface class"),
      h("ul", { class: "class-legend", tabindex: this.classLegend.length > 8 ? 0 : undefined, "aria-label": "Surface classes" },
        this.classLegend.map((c) => h("li", {}, h("span", { class: "class-swatch", style: `background:${c.colour}`, "aria-hidden": "true" }), c.text))),
    );
  }

  private keyNodes(): HTMLElement[] {
    return [
      ...(this.mapKeyTitle ? [h("div", { class: "cb-title" }, this.mapKeyTitle)] : []),
      h("ul", { class: "class-legend", "aria-label": this.mapKeyTitle || "Map key" },
        this.mapKey.map((k) => h("li", {}, keySymbol(k.symbol, k.colour), k.text))),
    ];
  }

  /** Scale of a field that has no ramp of its own. A map key stays above it. */
  setScale(scale: OwnScale): void {
    this.cb = undefined;
    this.own = scale;
    this.colourbar.classList.remove("map-key");
    this.colourbar.replaceChildren(
      ...(this.mapKey.length ? [h("div", { class: "key-above" }, ...this.keyNodes())] : []),
      h("div", { class: "cb-title" }, scale.title),
      h("div", { class: "cb-bar", style: `background:${bytesCss(scale.bytes)}` }),
      h("div", { class: "cb-ticks own" }, scale.ticks.map((t) => h("span", { style: `left:${t.at * 100}%` }, t.text))),
      h("div", { class: "cb-note" }, scale.notes.join(" ")),
    );
    this.colourbar.hidden = false;
  }

  /** Scale of a data field. A map key, if there is one, stays above it. */
  setColourbar(spec: ColourbarSpec | null): void {
    this.cb = spec ?? undefined;
    this.own = undefined;
    if (!spec) {
      this.drawClassLegend();
      return;
    }
    const sqrtScale = depthMode(spec.mode);
    const value = (q: number) => (sqrtScale ? q * q : q) * spec.vmax;
    const qs = [0, 0.25, 0.5, 0.75, 1];
    const digits = spec.vmax < 10 ? 1 : 0;
    this.colourbar.classList.remove("map-key");
    this.colourbar.replaceChildren(
      ...(this.mapKey.length ? [h("div", { class: "key-above" }, ...this.keyNodes())] : []),
      h("div", { class: "cb-title" }, spec.title ?? TITLES[spec.mode][spec.plain ? 1 : 0]),
      h("div", { class: "cb-bar", style: `background:${rampCss(spec.mode)}` }),
      h(
        "div",
        { class: "cb-ticks" },
        qs.map((q) => h("span", { style: `left:${q * 100}%` }, num(value(q), q === 0 ? 0 : digits))),
      ),
      h(
        "div",
        { class: "cb-note" },
        spec.plain
          ? "Left of the scale: little; right: a lot."
          : `${sqrtScale ? "Square-root scale" : "Linear scale"} · ${RAMP_NAME[spec.mode]} (Crameri 2018)${spec.mode === "speed" ? "" : (this.scene.view === "plan" && !spec.noOutline ? " · outlined" : " · hidden") + " below " + (spec.mode === "max" ? "0.1" : "0.05") + " m"}${spec.note ? " · " + spec.note : ""}`,
      ),
    );
    this.colourbar.hidden = false;
  }

  /** One line on the page, with More. `fixed` is part of `text` that must stay visible. */
  setCaption(text: string, strongLead?: string, fixed = ""): void {
    const full = (strongLead ? `${strongLead} ` : "") + text;
    if (full === this.captionText && this.captionFixed.textContent === fixed) return;
    this.captionText = full;
    this.captionLine.replaceChildren(...(strongLead ? [h("strong", {}, strongLead + " ")] : []), text);
    this.captionFixed.textContent = fixed;
    this.captionFixed.hidden = !fixed;
    this.fitCaption();
  }

  /** Offer More only when the line is cut. */
  private fitCaption(): void {
    this.captionMore.hidden = !this.caption.classList.contains("open") && this.captionLine.scrollWidth <= this.captionLine.clientWidth;
  }

  get captionPlain(): string {
    return this.captionText;
  }

  // ---------------------------------------------------------------- export
  /** Export the current view as a PNG figure (map + furniture + colourbar + caption). */
  /** `below` draws a plot of the given width [CSS px] between the map and the caption. */
  async exportFigure(filename: string, below?: (width: number) => SVGSVGElement | null): Promise<void> {
    const src = this.scene.snapshot();
    this.drawFurniture();
    const W = src.width;
    const H = src.height;
    const s = W / (src.clientWidth || W);
    const pad = 16 * s;
    const font = this.furnitureStyle().font;
    const ink = css("--fg");
    const paper = css("--panel");
    const muted = css("--muted");
    const meas = document.createElement("canvas").getContext("2d")!;
    meas.font = `${13 * s}px ${font}`;
    const lines = wrap(meas, this.captionText, W - 2 * pad);
    const plot = below?.(W / s - 32) ?? null;
    const plotH = plot ? plot.viewBox.baseVal.height * s + pad : 0;
    const capH = plotH + pad + lines.length * 18 * s + pad;
    const out = document.createElement("canvas");
    out.width = W;
    out.height = H + capH;
    const ctx = out.getContext("2d")!;
    ctx.fillStyle = paper;
    ctx.fillRect(0, 0, out.width, out.height);
    ctx.drawImage(src, 0, 0);
    ctx.drawImage(this.furniture, 0, 0, W, H);
    const scale = this.cb ?? this.own;
    if (scale) this.drawColourbar(ctx, W - 290 * s, H - 98 * s, 270 * s, s, ink, paper, muted, font);
    if (scale ? this.mapKey.length : !this.colourbar.hidden) this.exportLegend(ctx, W, scale ? H - 122 * s : H, s, ink, paper, font);
    if (plot) paintPlot(ctx, plot, pad, H + pad, s);
    ctx.fillStyle = ink;
    ctx.font = `${13 * s}px ${font}`;
    ctx.textBaseline = "top";
    lines.forEach((l, i) => ctx.fillText(l, pad, H + plotH + pad + i * 18 * s));
    const blob = await new Promise<Blob | null>((r) => out.toBlob(r, "image/png"));
    if (blob) download(blob, filename);
  }

  /** The surface classes or the map key, whichever the page shows. */
  private exportLegend(ctx: CanvasRenderingContext2D, W: number, H: number, s: number, ink: string, paper: string, font: string): void {
    const classes = !this.cb && !this.own && !this.colourbar.classList.contains("map-key");
    const all: MapKey = classes ? this.classLegend.map((c) => ({ ...c, symbol: "fill" })) : this.mapKey;
    const title = classes ? "Surface class" : this.mapKeyTitle;
    const rows = all.slice(0, LEGEND_ROWS);
    const more = all.length - rows.length;
    const texts = [...rows.map((r) => r.text), ...(more ? [`and ${more} more`] : [])];
    const head = title ? 22 : 0;
    ctx.font = `600 ${12 * s}px ${font}`;
    const titleWidth = ctx.measureText(title).width;
    ctx.font = `${12 * s}px ${font}`;
    const w = Math.max(90 * s, titleWidth, ...texts.map((t) => ctx.measureText(t).width + 22 * s));
    const hh = (head + 18 * texts.length) * s;
    const x = W - w - 24 * s;
    const y = H - hh - 24 * s;
    ctx.fillStyle = paper;
    ctx.fillRect(x - 10 * s, y - 8 * s, w + 20 * s, hh + 16 * s);
    ctx.textBaseline = "top";
    ctx.fillStyle = ink;
    ctx.font = `600 ${12 * s}px ${font}`;
    ctx.fillText(title, x, y);
    ctx.font = `${12 * s}px ${font}`;
    texts.forEach((text, i) => {
      const top = y + (head + 18 * i) * s;
      if (i < rows.length) exportSymbol(ctx, rows[i].symbol, rows[i].colour, x, top, s);
      ctx.fillStyle = ink;
      ctx.fillText(text, x + 22 * s, top);
    });
  }

  private drawColourbar(
    ctx: CanvasRenderingContext2D,
    x: number,
    y: number,
    w: number,
    s: number,
    ink: string,
    paper: string,
    muted: string,
    font: string,
  ): void {
    const spec = this.cb;
    const own = this.own;
    ctx.fillStyle = paper;
    ctx.fillRect(x - 10 * s, y - 24 * s, w + 20 * s, 92 * s);
    ctx.fillStyle = ink;
    ctx.font = `600 ${12 * s}px ${font}`;
    ctx.textBaseline = "alphabetic";
    ctx.fillText(spec ? (spec.title ?? TITLES[spec.mode][spec.plain ? 1 : 0]) : own!.title, x, y - 8 * s);
    const bytes = spec ? rampBytes(spec.mode) : own!.bytes;
    for (let i = 0; i < w; i++) {
      const q = Math.round((i / (w - 1)) * 255) * 4;
      ctx.fillStyle = `rgb(${bytes[q]},${bytes[q + 1]},${bytes[q + 2]})`;
      ctx.fillRect(x + i, y, 1.5, 12 * s);
    }
    ctx.strokeStyle = ink;
    ctx.lineWidth = s;
    ctx.strokeRect(x, y, w, 12 * s);
    ctx.font = `${11 * s}px ${font}`;
    ctx.textBaseline = "top";
    if (!spec) {
      ctx.textAlign = "center";
      for (const t of own!.ticks) {
        ctx.fillRect(x + t.at * w - s / 2, y + 12 * s, s, 4 * s);
        ctx.fillText(t.text, x + t.at * w, y + 18 * s);
      }
      ctx.textAlign = "left";
      ctx.fillStyle = muted;
      own!.notes.slice(0, 2).forEach((note, i) => ctx.fillText(note, x, y + (34 + 15 * i) * s));
      return;
    }
    const sqrtScale = depthMode(spec.mode);
    [0, 0.25, 0.5, 0.75, 1].forEach((q, i) => {
      const v = (sqrtScale ? q * q : q) * spec.vmax;
      ctx.textAlign = i === 0 ? "left" : i === 4 ? "right" : "center";
      ctx.fillStyle = ink;
      ctx.fillRect(x + q * w - (i === 4 ? s : 0), y + 12 * s, s, 4 * s);
      ctx.fillText(num(v, q === 0 ? 0 : spec.vmax < 10 ? 1 : 0), x + q * w, y + 18 * s);
    });
    ctx.textAlign = "left";
    ctx.fillStyle = muted;
    ctx.fillText(`${sqrtScale ? "Square-root scale" : "Linear scale"} · ${RAMP_NAME[spec.mode]}`, x, y + 34 * s);
    ctx.fillText(RAMP_CITATION.replace("Colour maps: ", "").replace(" Scientific colour maps,", ""), x, y + 49 * s);
  }
}

/** CSS gradient of 256 RGBA samples. */
function bytesCss(bytes: Uint8Array): string {
  const stops = Array.from({ length: 17 }, (_, k) => 4 * Math.round((k / 16) * 255));
  return `linear-gradient(90deg, ${stops.map((i) => `rgb(${bytes[i]} ${bytes[i + 1]} ${bytes[i + 2]})`).join(", ")})`;
}

/** Draw a key symbol in a 12 px box, as `keySymbol` shows it on the page. */
function exportSymbol(ctx: CanvasRenderingContext2D, symbol: MapKey[number]["symbol"], colour: string, x: number, y: number, s: number): void {
  const c = colour.startsWith("var(") ? css(colour.slice(4, -1)) : colour;
  ctx.fillStyle = ctx.strokeStyle = c;
  ctx.lineWidth = 1.5 * s;
  if (symbol === "fill") ctx.fillRect(x, y, 12 * s, 12 * s);
  else if (symbol === "line") ctx.fillRect(x, y + 4.5 * s, 12 * s, 3 * s);
  else if (symbol === "area") {
    ctx.globalAlpha = 0.24;
    ctx.fillRect(x, y, 12 * s, 12 * s);
    ctx.globalAlpha = 1;
    ctx.strokeRect(x + 0.75 * s, y + 0.75 * s, 10.5 * s, 10.5 * s);
  } else {
    ctx.beginPath();
    if (symbol === "point") ctx.arc(x + 6 * s, y + 6 * s, 4 * s, 0, 2 * Math.PI);
    else {
      ctx.moveTo(x + 6 * s, y + 0.5 * s);
      ctx.lineTo(x + 11.5 * s, y + 11 * s);
      ctx.lineTo(x + 0.5 * s, y + 11 * s);
      ctx.closePath();
    }
    ctx.fill();
  }
}

function wrap(ctx: CanvasRenderingContext2D, text: string, width: number): string[] {
  const words = text.split(/\s+/);
  const lines: string[] = [];
  let line = "";
  for (const w of words) {
    const t = line ? `${line} ${w}` : w;
    if (ctx.measureText(t).width > width && line) {
      lines.push(line);
      line = w;
    } else line = t;
  }
  if (line) lines.push(line);
  return lines;
}
