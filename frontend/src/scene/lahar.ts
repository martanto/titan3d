// Streams and energy cone of a lahar area, as colours over the terrain.
import { Color } from "three";
import type { LaharArea } from "../data/bundle";

const INSIDE = 42; // opacity of the energy cone, out of 255
const LINE = 240;

/** RGBA texels: the cone as a tint with an outline, and the streams on top. */
export function laharTexels(area: LaharArea): Uint8Array {
  const { nx, ny } = area.meta;
  const style = getComputedStyle(document.documentElement);
  const rgb = (token: string): number[] => {
    const hex = new Color(style.getPropertyValue(token).trim()).getHex(); // sRGB, like the key
    return [hex >> 16, (hex >> 8) & 255, hex & 255];
  };
  const [stream, cone] = [rgb("--stream"), rgb("--cone")];
  const out = new Uint8Array(nx * ny * 4);
  const zone = area.proximal;
  for (let j = 0; j < ny; j++) {
    for (let i = 0; i < nx; i++) {
      const k = j * nx + i;
      if (area.streams[k]) out.set([...stream, LINE], 4 * k);
      else if (zone?.[k]) {
        const edge = (i > 0 && !zone[k - 1]) || (i < nx - 1 && !zone[k + 1]) || (j > 0 && !zone[k - nx]) || (j < ny - 1 && !zone[k + nx]);
        out.set([...cone, edge ? LINE : INSIDE], 4 * k);
      }
    }
  }
  return out;
}
