// Colours of the material map's surface classes.
import { Color } from "three";

const COLOURS = 9;

/** CSS colour of each code. They follow the order of the codes and repeat after nine. */
export function classColours(codes: number[]): Map<number, string> {
  const style = getComputedStyle(document.documentElement);
  return new Map([...codes].sort((a, b) => a - b).map((code, i) => [code, style.getPropertyValue(`--class-${(i % COLOURS) + 1}`).trim()]));
}

/** RGBA texels for the terrain shader; alpha 0 where there is no class. */
export function classTexels(cells: Uint8Array, colours: Map<number, string>): Uint8Array {
  const rgb = new Map([...colours].map(([code, css]) => {
    const hex = new Color(css).getHex(); // sRGB, like the legend
    return [code, [hex >> 16, (hex >> 8) & 255, hex & 255]];
  }));
  const out = new Uint8Array(cells.length * 4);
  cells.forEach((code, k) => {
    const c = rgb.get(code);
    if (c) out.set([...c, 255], 4 * k);
  });
  return out;
}
