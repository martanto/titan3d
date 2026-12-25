// Starting points from a file: choose it, answer what it leaves open, then add or replace.
import { api, type LaharPoints, type MeasuringPoint } from "../api/client";
import { MAX_POINTS } from "../app/lahar";
import { h, icon } from "./dom";

export interface PointImportHost {
  /** How many points the user has now. */
  count: () => number;
  accept: (points: MeasuringPoint[], replace: boolean) => void;
  /** Draw the panel again. */
  render: () => void;
}

const points = (n: number) => `${n} point${n === 1 ? "" : "s"}`;

export class PointImport {
  private file: File | null = null;
  private read: LaharPoints | null = null;
  private error = "";
  private busy = false;
  private epsg = "";
  private layer = "";
  private host: PointImportHost;

  constructor(host: PointImportHost) {
    this.host = host;
  }

  close(): void {
    this.file = this.read = null;
    this.error = this.epsg = this.layer = "";
    this.busy = false;
  }

  /** The button that opens a file. */
  button(): HTMLElement[] {
    return [
      h("input", {
        type: "file", id: "point-file", class: "sr-only", accept: ".gpkg,.geojson,.json,.csv,.txt", disabled: this.busy,
        onchange: (e: Event) => {
          const file = (e.target as HTMLInputElement).files?.[0];
          if (!file) return;
          this.close();
          this.file = file;
          void this.send();
        },
      }),
      h("label", { for: "point-file", class: "btn small", title: "GeoPackage, GeoJSON or CSV" }, icon("upload"), "Import points"),
    ];
  }

  private async send(): Promise<void> {
    const { file } = this;
    if (!file) return;
    this.busy = true;
    this.error = "";
    this.host.render();
    let read: LaharPoints | null = null;
    let error = "";
    try {
      read = await api.readLaharPoints(file, this.epsg, this.layer);
    } catch (e) {
      error = (e as Error).message;
    }
    if (this.file !== file) return; // another file, or cancelled
    this.busy = false;
    this.error = error;
    // after an error, the question stays so that another answer can be tried
    if (read) {
      this.read = read.needs === "epsg" && this.read ? { ...read, layers: this.read.layers } : read;
      if (!read.needs && !this.host.count() && !read.skipped) return this.accept(true);
    }
    this.host.render();
    document.querySelector<HTMLElement>("#point-import select, #point-import input, #point-import button")?.focus({ preventScroll: true });
  }

  private accept(replace: boolean): void {
    const found = this.read!.points;
    this.close();
    this.host.accept(found, replace);
  }

  /** What the file needs before its points are used, or null without a file. */
  card(): HTMLElement | null {
    const { file, read } = this;
    if (!file) return null;
    const cancel = h("button", { type: "button", class: "btn small", "data-focus-key": "points-cancel", onclick: () => { this.close(); this.host.render(); } }, this.error && !read ? "Close" : "Cancel");
    return h("div", { class: "source", id: "point-import", role: "group", "aria-label": `Import ${file.name}` },
      h("p", { class: "text-sm break-words" }, h("strong", {}, file.name)),
      this.error ? h("p", { class: "text-sm text-err", role: "alert" }, this.error) : null,
      this.busy ? h("p", { class: "note", role: "status" }, "Reading the points…") : null,
      ...(this.busy ? [] : read?.needs === "layer" ? this.askLayer(read, cancel) : read?.needs === "epsg" ? this.askEpsg(cancel) : read ? this.offer(read, cancel) : [h("div", {}, cancel)]));
  }

  private askLayer(read: LaharPoints, cancel: HTMLElement): HTMLElement[] {
    this.layer ||= read.layers[0].name;
    return [
      h("div", { class: "field" },
        h("label", { for: "point-layer" }, "Layer"),
        h("select", { id: "point-layer", onchange: (e: Event) => { this.layer = (e.target as HTMLSelectElement).value; } },
          read.layers.map((l) => h("option", { value: l.name, selected: l.name === this.layer }, `${l.name}, ${l.features} feature${l.features === 1 ? "" : "s"}`)))),
      h("div", { class: "flex flex-wrap gap-2" }, h("button", { type: "button", class: "btn small", id: "read-layer", onclick: () => void this.send() }, "Read this layer"), cancel),
    ];
  }

  private askEpsg(cancel: HTMLElement): HTMLElement[] {
    const valid = () => /^\d{4,6}$/.test(this.epsg);
    const go = h("button", { type: "submit", class: "btn small", id: "read-epsg", disabled: !valid() }, "Read the points");
    return [h("form", { class: "grid gap-2", onsubmit: (e: Event) => { e.preventDefault(); if (valid()) void this.send(); } },
      h("div", { class: "field" },
        h("label", { for: "point-epsg" }, "EPSG code"),
        h("input", { type: "text", id: "point-epsg", inputmode: "numeric", autocomplete: "off", value: this.epsg, "aria-describedby": "point-epsg-help",
          oninput: (e: Event) => { this.epsg = (e.target as HTMLInputElement).value.trim(); go.disabled = !valid(); } }),
        h("span", { class: "help", id: "point-epsg-help" }, "These coordinates are not longitude and latitude, and the file does not say what they are. UTM zone 49S is 32749.")),
      h("div", { class: "flex flex-wrap gap-2" }, go, cancel))];
  }

  private offer(read: LaharPoints, cancel: HTMLElement): HTMLElement[] {
    const now = this.host.count();
    const together = now + read.points.length;
    const skipped = read.skipped ? ` ${read.skipped} other feature${read.skipped === 1 ? " is" : "s are"} not a point and will be left out.` : "";
    if (!now)
      return [
        h("p", { class: "note" }, `${points(read.points.length)}.${skipped}`),
        h("div", { class: "flex flex-wrap gap-2" }, h("button", { type: "button", class: "btn small", id: "points-use", onclick: () => this.accept(true) }, `Use ${points(read.points.length)}`), cancel),
      ];
    return [
      h("p", { class: "note" }, `${points(read.points.length)}; you already have ${now}.${skipped}${together > MAX_POINTS ? ` Together they are more than the limit of ${MAX_POINTS}.` : ""}`),
      h("div", { class: "flex flex-wrap gap-2" },
        h("button", { type: "button", class: "btn small", id: "points-add", disabled: together > MAX_POINTS, onclick: () => this.accept(false) }, "Add to mine"),
        h("button", { type: "button", class: "btn small", id: "points-replace", onclick: () => this.accept(true) }, "Replace mine"),
        cancel),
    ];
  }
}
