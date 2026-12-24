import { h } from "./dom";

/** Compact subscripts for authored labels and prose outside display equations. */
export function notation(text: string): HTMLSpanElement {
  const parts = text.split(/(φ_bed|φ_int|g_eff)/g);
  return h("span", {}, parts.map((part, index) => index % 2
    ? h("span", { class: "whitespace-nowrap" }, part[0], h("sub", {}, part.slice(2)))
    : part));
}
