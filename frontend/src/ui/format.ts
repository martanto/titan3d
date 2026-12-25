// Number formatting for scientific readouts (SI units, tabular digits).

const nf = (d: number) =>
  new Intl.NumberFormat("en-GB", { minimumFractionDigits: d, maximumFractionDigits: d });

export function num(v: number | null | undefined, digits = 0): string {
  return v === null || v === undefined || !Number.isFinite(v) ? "—" : nf(digits).format(v);
}

/** Volume in m³ as "8.50 × 10⁶" (value part only). */
export function sci(v: number | null | undefined, digits = 2): string {
  if (v === null || v === undefined || !Number.isFinite(v) || v === 0) return v === 0 ? "0" : "—";
  const e = Math.floor(Math.log10(Math.abs(v)));
  const m = v / 10 ** e;
  const sup = String(e)
    .split("")
    .map((c) => "⁰¹²³⁴⁵⁶⁷⁸⁹"["0123456789".indexOf(c)] ?? (c === "-" ? "⁻" : c))
    .join("");
  return `${m.toFixed(digits)} × 10${sup}`;
}

/** An area with enough decimals for small ones: 0.034, 2.35, 566.3 km². */
export const km2 = (v: number): string => `${num(v, v === 0 ? 0 : v < 0.1 ? 3 : v < 100 ? 2 : 1)} km²`;

export const volumeText = (v: number): string => (v >= 1e5 ? `${v / 1e6} million m³` : `${num(v)} m³`);

/** Three digits are enough for a volume that was calculated. */
export const rounded = (v: number): number => Number(v.toPrecision(3));

/** Every volume: 0.1, 1 and 10 million m³. */
export function volumeList(volumes: number[]): string {
  const large = volumes.length > 1 && volumes.every((v) => v >= 1e5);
  const texts = volumes.map((v) => (large ? String(v / 1e6) : volumeText(v)));
  const last = texts.pop() ?? "";
  return `${texts.length ? `${texts.join(", ")} and ` : ""}${last}${large ? " million m³" : ""}`;
}

/** A few volumes, or the range of many. */
export function volumesText(volumes: number[]): string {
  const sorted = [...volumes].sort((a, b) => a - b);
  if (sorted.length === 1) return volumeText(sorted[0]);
  if (sorted.length <= 3 && sorted[0] >= 1e5) return `${sorted.map((v) => v / 1e6).join(", ")} million m³`;
  return `${volumeText(sorted[0])} to ${volumeText(sorted[sorted.length - 1])}`;
}

/** Shares of a deposit: 10, 25 and 50%. */
export function sharesText(fractions: number[]): string {
  const texts = fractions.map((f) => String(Number((100 * f).toFixed(2))));
  const last = texts.pop() ?? "";
  return `${texts.length ? `${texts.join(", ")} and ` : ""}${last}%`;
}

export function duration(s: number | null | undefined): string {
  if (s === null || s === undefined || !Number.isFinite(s)) return "—";
  if (s < 60) return `${Math.round(s)} s`;
  if (s < 3600) return `${Math.floor(s / 60)} min ${Math.round(s % 60)} s`;
  return `${Math.floor(s / 3600)} h ${Math.round((s % 3600) / 60)} min`;
}

export function dateTime(iso: string | null | undefined): string {
  if (!iso) return "—";
  const d = new Date(iso);
  return d.toLocaleString("en-GB", { dateStyle: "medium", timeStyle: "short" });
}

export function lonLat(lon: number, lat: number): string {
  const ew = lon >= 0 ? "E" : "W";
  const ns = lat >= 0 ? "N" : "S";
  return `${Math.abs(lat).toFixed(5)}° ${ns}, ${Math.abs(lon).toFixed(5)}° ${ew}`;
}
