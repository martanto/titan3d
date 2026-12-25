// Streams, energy cone and zones of lahars, as colours over the terrain.
import { Color } from "three";
import { depthTable, type Combined, type LaharArea, type LaharResult } from "../data/bundle";
import { rampBytes } from "./ramps";

const INSIDE = 42; // opacity of the energy cone, out of 255
const LINE = 240;

const ZONE = 235;
const INSIDE_BELOW = 22; // the energy cone is context too
const STREAM_BELOW = 190; // streams under zones are context
/** Opacity (0 to 1) that only zones exceed: `setOverlay` outlines them. */
export const ZONE_RIM = 0.86;
const ZONE_COLOURS = 6;

/** Colour token of each size, smallest first. The files for Google Earth use the same steps. */
export function zoneTokens(count: number): string[] {
  const step = count > 1 ? (ZONE_COLOURS - 1) / (count - 1) : 0;
  return Array.from({ length: count }, (_, i) => `--zone-${Math.ceil(i * step - 0.5) + 1}`);
}

function rgb(token: string): number[] {
  const hex = new Color(getComputedStyle(document.documentElement).getPropertyValue(token).trim()).getHex(); // sRGB, like the key
  return [hex >> 16, (hex >> 8) & 255, hex & 255];
}

/** RGBA texels: the cone as a tint with an outline, and the streams on top. */
export function laharTexels(area: Pick<LaharArea, "streams" | "proximal"> & { meta: { nx: number; ny: number } }, line = LINE, inside = INSIDE): Uint8Array {
  const { nx, ny } = area.meta;
  const [stream, cone] = [rgb("--stream"), rgb("--cone")];
  const out = new Uint8Array(nx * ny * 4);
  const zone = area.proximal;
  for (let j = 0; j < ny; j++) {
    for (let i = 0; i < nx; i++) {
      const k = j * nx + i;
      if (area.streams[k]) out.set([...stream, line], 4 * k);
      else if (zone?.[k]) {
        const edge = (i > 0 && !zone[k - 1]) || (i < nx - 1 && !zone[k + 1]) || (j > 0 && !zone[k - nx]) || (j < ny - 1 && !zone[k + nx]);
        out.set([...cone, edge ? line : inside], 4 * k);
      }
    }
  }
  return out;
}

/** What sets the size of a lahar: the share of the deposit that it takes along, or its volume. */
export const sizeOf = (f: { fraction?: number; volume_m3: number }): number => f.fraction ?? f.volume_m3;

/** The smallest size that reaches each cell: 0 for none, else 1 for the first of `sizes`. */
export function smallestSize(result: LaharResult, sizes: number[], shown: (flow: number) => boolean): Uint8Array {
  const band = new Uint8Array(result.meta.nx * result.meta.ny);
  result.flows.forEach((cells, f) => {
    if (!shown(f)) return;
    const v = sizes.indexOf(sizeOf(result.meta.flows[f])) + 1;
    for (const k of cells) if (!band[k] || v < band[k]) band[k] = v;
  });
  return band;
}

/** A Titan3D run under the zones, or in classes together with them. */
export interface FlowLayer {
  combined: Combined;
  mode: "depth" | "combined";
  /** Depth with the darkest colour [m]. */
  vmax: number;
}

/** Colour tokens of the classes 1, 2 and 3 of a combined map. */
export const COMBINED_TOKENS = ["--only-flow", "--only-lahar", "--flow-and-lahar"];

/** The depth that 1 % of the wet cells exceed: the steep release area would hide the rest. */
export function depthScale({ meta, depthQ }: Combined): number {
  const depth = depthTable(meta.hmax);
  const wet = depthQ.filter((q) => depth[q] > meta.threshold_m).sort();
  return wet.length ? depth[wet[Math.floor(wet.length * 0.99)]] : meta.hmax;
}

/** Class of a cell for the lahars on the map; `band` is 0 where none of them is. */
export function combinedClass({ meta, depthQ, classes }: Combined, band: Uint8Array, k: number): number {
  if (band[k]) return classes[k];
  return (depthQ[k] / 255) ** 2 * meta.hmax > meta.threshold_m ? 1 : 0;
}

/** RGBA texels: zones over the energy cone, the streams and a Titan3D run, each of which can be left out. */
export function zoneTexels(result: LaharResult, band: Uint8Array, sizes: number, layers: { streams: boolean; cone: boolean }, flow: FlowLayer | null = null): Uint8Array {
  const { nx, ny } = result.meta;
  const none = new Uint8Array(nx * ny);
  const out = laharTexels({ meta: { nx, ny }, streams: layers.streams ? result.streams : none, proximal: layers.cone ? result.proximal : null }, STREAM_BELOW, INSIDE_BELOW);
  if (flow?.mode === "combined") {
    const colours = COMBINED_TOKENS.map(rgb);
    for (let k = 0; k < band.length; k++) {
      const c = combinedClass(flow.combined, band, k);
      if (c) out.set([...colours[c - 1], ZONE], 4 * k);
    }
    return out;
  }
  if (flow) {
    const { meta, depthQ } = flow.combined;
    const ramp = rampBytes("max");
    const depth = depthTable(meta.hmax);
    for (let k = 0; k < band.length; k++) {
      const d = depth[depthQ[k]];
      if (band[k] || d <= meta.threshold_m) continue;
      const i = 4 * Math.round(255 * Math.sqrt(Math.min(d / flow.vmax, 1)));
      out.set([ramp[i], ramp[i + 1], ramp[i + 2], ZONE], 4 * k);
    }
  }
  const colours = zoneTokens(sizes).map(rgb);
  for (let k = 0; k < band.length; k++) if (band[k]) out.set([...colours[band[k] - 1], ZONE], 4 * k);
  return out;
}

/** Chances [%] with a line on the map, as in the files. */
export const CHANCE_LEVELS = [5, 50, 95];
const CHANCE_ALPHA = [150, 225, 232, 239]; // below the first level, then from each level: `setOverlay` draws lines between them

/** One hue, 256 steps: the darkest is a chance of 100 %. The colours of the zones, reversed. */
export function chanceRamp(): Uint8Array {
  const stops = zoneTokens(ZONE_COLOURS).map(rgb).reverse();
  const out = new Uint8Array(256 * 4);
  for (let i = 0; i < 256; i++) {
    const at = (i / 255) * (stops.length - 1);
    const n = Math.min(Math.floor(at), stops.length - 2);
    out.set([...stops[n].map((c, j) => Math.round(c + (at - n) * (stops[n + 1][j] - c))), 255], 4 * i);
  }
  return out;
}

/** RGBA texels: the chance of one size over the energy cone and the streams. */
export function chanceTexels(result: LaharResult, percent: Uint8Array, layers: { streams: boolean; cone: boolean }): Uint8Array {
  const { nx, ny } = result.meta;
  const streams = layers.streams ? result.streams : new Uint8Array(nx * ny);
  const out = laharTexels({ meta: { nx, ny }, streams, proximal: layers.cone ? result.proximal : null }, STREAM_BELOW, INSIDE_BELOW);
  const ramp = chanceRamp();
  for (let k = 0; k < percent.length; k++) {
    const p = percent[k];
    if (!p) continue;
    const i = 4 * Math.round(2.55 * p);
    out.set([ramp[i], ramp[i + 1], ramp[i + 2], CHANCE_ALPHA[CHANCE_LEVELS.filter((level) => p >= level).length]], 4 * k);
  }
  return out;
}
