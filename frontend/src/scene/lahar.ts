// Streams, energy cone and zones of lahars, as colours over the terrain.
import { Color } from "three";
import type { LaharArea, LaharResult } from "../data/bundle";

const INSIDE = 42; // opacity of the energy cone, out of 255
const LINE = 240;

const ZONE = 235;
const INSIDE_BELOW = 22; // the energy cone is context too
const STREAM_BELOW = 190; // streams under zones are context
/** Opacity (0 to 1) that only zones exceed: `setOverlay` outlines them. */
export const ZONE_RIM = 0.86;
const ZONE_COLOURS = 6;

/** Colour token of each volume, smallest first. The files for Google Earth use the same steps. */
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

/** The smallest volume that reaches each cell: 0 for none, else 1 for the first of `volumes`. */
export function smallestVolume(result: LaharResult, volumes: number[], shown: (flow: number) => boolean): Uint8Array {
  const band = new Uint8Array(result.meta.nx * result.meta.ny);
  result.flows.forEach((cells, f) => {
    if (!shown(f)) return;
    const v = volumes.indexOf(result.meta.flows[f].volume_m3) + 1;
    for (const k of cells) if (!band[k] || v < band[k]) band[k] = v;
  });
  return band;
}

/** RGBA texels: zones over the energy cone and the streams, each of which can be left out. */
export function zoneTexels(result: LaharResult, band: Uint8Array, volumes: number, layers: { streams: boolean; cone: boolean }): Uint8Array {
  const { nx, ny } = result.meta;
  const none = new Uint8Array(nx * ny);
  const out = laharTexels({ meta: { nx, ny }, streams: layers.streams ? result.streams : none, proximal: layers.cone ? result.proximal : null }, STREAM_BELOW, INSIDE_BELOW);
  const colours = zoneTokens(volumes).map(rgb);
  for (let k = 0; k < band.length; k++) if (band[k]) out.set([...colours[band[k] - 1], ZONE], 4 * k);
  return out;
}
