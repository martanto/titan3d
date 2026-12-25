// The ground along one line across a channel, with the level of each volume.
import type { SectionLine } from "../api/client";
import { svgEl as el, niceStep } from "./chart";
import { num } from "./format";

/** One volume on the plot; the smallest first, as on the map. */
export interface PlotLevel {
  level: SectionLine["levels"][number];
  colour: string;
}

export interface PlotSize {
  width: number;
  height: number;
  /** Printed above the axes, for a figure that leaves the page. */
  title?: string;
}

export interface SectionPlot {
  svg: SVGSVGElement;
  /** How much steeper than in nature the ground looks. */
  exaggeration: number;
  /** Mark the value `i` of the line, or none. */
  mark(i: number | null): void;
  /** The value nearest to a horizontal position, as a share of the width. */
  at(share: number): number;
}

const SIDE: Record<string, string> = { north: "N", south: "S", west: "W", east: "E", southwest: "SW", northeast: "NE", northwest: "NW", southeast: "SE" };
/** Compass letters of the left and the right end of a line. */
export const endsOf = (line: SectionLine): [string, string] => {
  const [a, b] = line.name.split("-");
  return [SIDE[a], SIDE[b]];
};

/** Ground between two values of the line; the cells of a gap have none. */
function groundAt(line: SectionLine, x: number): number | null {
  const k = (x - line.distance_m[0]) / line.spacing_m;
  const [i, j] = [Math.max(Math.floor(k), 0), Math.min(Math.ceil(k), line.distance_m.length - 1)];
  const [a, b] = [line.elevation_m[i], line.elevation_m[j]];
  return a === null || b === null ? (a ?? b) : a + (k - i) * (b - a);
}

/** Corners of the ground that a level covers: along the level, then back over the ground. */
function covered(line: SectionLine, { level_m: top, from_m: from, to_m: to }: PlotLevel["level"]): [number, number][] {
  if (top === null || from === null || to === null) return [];
  const a = Math.max(from, line.distance_m[0]);
  const b = Math.min(to, line.distance_m[line.distance_m.length - 1]);
  const inside = line.distance_m.flatMap((x, i) => (x > a && x < b ? [[x, line.elevation_m[i] ?? top] as [number, number]] : []));
  const bed: [number, number][] = [[a, groundAt(line, a) ?? top], ...inside, [b, groundAt(line, b) ?? top]];
  return [[a, top], [b, top], ...bed.reverse().map(([x, z]): [number, number] => [x, Math.min(z, top)])];
}

export function sectionPlot(line: SectionLine, levels: PlotLevel[], { width: W, height: H, title }: PlotSize): SectionPlot {
  const pad = { l: 44, r: 10, t: title ? 40 : 18, b: 36 };
  const svg = el("svg", { viewBox: `0 0 ${W} ${H}`, class: "section-plot", "aria-hidden": "true" }) as SVGSVGElement;
  const x = line.distance_m;
  const [x0, x1] = [x[0], x[x.length - 1]];
  const ground = line.elevation_m.filter((z): z is number => z !== null);
  const tops = levels.flatMap(({ level }) => (level.level_m === null ? [] : [level.level_m]));
  const [low, high] = [Math.min(...ground), Math.max(...ground, ...tops)];
  const step = niceStep(Math.max(high - low, 1) / 4);
  const [z0, z1] = [Math.floor(low / step) * step, Math.ceil(high / step) * step];
  const X = (v: number) => pad.l + ((v - x0) / (x1 - x0)) * (W - pad.l - pad.r);
  const Y = (v: number) => H - pad.b - ((v - z0) / (z1 - z0)) * (H - pad.t - pad.b);
  const path = (points: [number, number][]) => points.map(([a, b], i) => `${i ? "L" : "M"}${X(a).toFixed(1)},${Y(b).toFixed(1)}`).join("");
  const text = (cls: string, at: Record<string, string | number>, content: string) => {
    const t = el("text", { class: cls, ...at });
    t.textContent = content;
    svg.append(t);
  };
  const base = H - pad.b;

  if (title) text("plot-title", { x: 0, y: 14 }, title);
  for (let z = z0; z <= z1 + step / 1e3; z += step) {
    svg.append(el("path", { class: "gridline", d: `M${pad.l},${Y(z).toFixed(1)}H${W - pad.r}` }));
    text("tick", { x: pad.l - 6, y: Y(z) + 3.5, "text-anchor": "end" }, num(z, step < 1 ? 1 : 0));
  }
  // the ground, in parts where the terrain has gaps
  let part: [number, number][] = [];
  const parts = [part];
  x.forEach((v, i) => {
    const z = line.elevation_m[i];
    if (z !== null) part.push([v, z]);
    else if (part.length) parts.push((part = []));
  });
  const shown = parts.filter((p) => p.length > 1);
  // the largest first, so that the smaller ones lie on top, as on the map
  for (const { level, colour } of [...levels].reverse()) {
    const area = covered(line, level);
    if (area.length) svg.append(el("path", { class: "level", style: `fill:var(${colour})`, d: `${path(area)}Z` }));
  }
  // over the levels, which end between two cells and not where they meet the slope
  for (const p of shown) svg.append(el("path", { class: "ground", d: `${path(p)}V${base}H${X(p[0][0]).toFixed(1)}Z` }));
  for (const p of shown) svg.append(el("path", { class: "bed", d: path(p) }));

  svg.append(el("path", { class: "axis", d: `M${pad.l},${base}H${W - pad.r}` }));
  const across = niceStep((x1 - x0) / Math.max(3, W / 90));
  for (let v = Math.ceil(x0 / across) * across; v <= x1; v += across) {
    svg.append(el("path", { class: "axis", d: `M${X(v).toFixed(1)},${base}v4` }));
    text("tick", { x: X(v), y: base + 15, "text-anchor": "middle" }, num(Math.abs(v)));
  }
  text("tick", { x: (pad.l + W - pad.r) / 2, y: H - 5, "text-anchor": "middle" }, "Distance from the channel (m)");
  const [left, right] = endsOf(line);
  text("side", { x: pad.l, y: pad.t - 6 }, left);
  text("side", { x: W - pad.r, y: pad.t - 6, "text-anchor": "end" }, right);

  const cursor = el("path", { class: "cursor", visibility: "hidden" });
  svg.append(cursor);
  const scale = (W - pad.l - pad.r) / (x1 - x0);
  return {
    svg,
    exaggeration: (H - pad.t - pad.b) / (z1 - z0) / scale,
    mark(i) {
      cursor.setAttribute("visibility", i === null ? "hidden" : "visible");
      if (i !== null) cursor.setAttribute("d", `M${X(x[i]).toFixed(1)},${pad.t}V${base}`);
    },
    at(share) {
      const v = x0 + (share * W - pad.l) / scale;
      return Math.min(Math.max(Math.round((v - x0) / line.spacing_m), 0), x.length - 1);
    },
  };
}

/** Draw a plot on a canvas with the fonts and colours of the page. An SVG image cannot use the page's fonts. */
export function paintPlot(ctx: CanvasRenderingContext2D, svg: SVGSVGElement, x: number, y: number, scale: number): void {
  const holder = document.createElement("div");
  holder.className = "sr-only";
  holder.append(svg); // styles need the document
  document.body.append(holder);
  ctx.save();
  ctx.translate(x, y);
  ctx.scale(scale, scale);
  for (const node of svg.children) {
    const style = getComputedStyle(node);
    if (style.visibility === "hidden") continue;
    if (node.tagName === "text") {
      ctx.fillStyle = style.fill;
      ctx.font = `${style.fontWeight} ${style.fontSize} ${style.fontFamily}`;
      ctx.textAlign = ({ middle: "center", end: "right" } as Record<string, CanvasTextAlign>)[node.getAttribute("text-anchor") ?? ""] ?? "left";
      ctx.textBaseline = "alphabetic";
      ctx.fillText(node.textContent ?? "", Number(node.getAttribute("x")), Number(node.getAttribute("y")));
      continue;
    }
    const shape = new Path2D(node.getAttribute("d") ?? "");
    if (style.fill !== "none") {
      ctx.fillStyle = style.fill;
      ctx.fill(shape);
    }
    if (style.stroke !== "none") {
      ctx.strokeStyle = style.stroke;
      ctx.lineWidth = parseFloat(style.strokeWidth);
      ctx.lineJoin = "round";
      ctx.stroke(shape);
    }
  }
  ctx.restore();
  holder.remove();
}
