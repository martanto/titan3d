// Choosing or uploading a terrain, shared by the views that set up a run.
import { api, type Dem } from "../api/client";
import { store } from "../app/store";
import { h, icon, kids, toast } from "./dom";
import { num } from "./format";
import type { Stage } from "./stage";

/** The view that shows the picker. */
export interface PickerHost {
  demId: () => string | null | undefined;
  select: (dem: Dem) => Promise<void>;
  /** Draw the panel again. */
  render: () => void;
  uploadFailed: (message: string) => void;
  disposed: () => boolean;
}

export class DemPicker {
  private files: File[] = [];
  private open = false;
  private upload: { loaded: number; total: number; stage: string } | null = null;
  private box: HTMLElement | null = null;

  private host: PickerHost;

  constructor(host: PickerHost) {
    this.host = host;
  }

  get uploadShown(): boolean {
    return this.open || !store.dems.length || this.files.length > 0 || this.upload !== null;
  }

  /** One line about the chosen terrain, for a closed section. */
  summary(): string {
    const dem = store.dems.find((x) => x.id === this.host.demId() && x.status === "ready");
    return dem ? `${dem.name}, ${num(dem.info?.res_m, 1)} m` : "None";
  }

  nodes(): (HTMLElement | null)[] {
    const dem = store.dems.find((d) => d.id === this.host.demId() && d.status === "ready");
    const info = dem?.info;
    const busy = store.dems.filter((d) => d.status !== "ready");
    return [
      h("div", { class: "field" },
        h("label", { for: "dem", class: "sr-only" }, "Terrain"),
        h("div", { class: "flex gap-2" },
          h("select", {
            id: "dem",
            "aria-describedby": "dem-info",
            disabled: !store.dems.some((d) => d.status === "ready"),
            onchange: (e: Event) => {
              const next = store.dems.find((d) => d.id === (e.target as HTMLSelectElement).value);
              if (next) void this.host.select(next);
            },
          },
            dem ? null : h("option", { value: "", selected: true, disabled: true }, store.dems.length ? "Choose a terrain" : "No terrain yet"),
            store.dems.map((d) => h("option", { value: d.id, selected: d === dem, disabled: d.status !== "ready" },
              d.status === "ready" ? d.name : `${d.name} (${d.status})`))),
          h("button", {
            type: "button", class: "btn", id: "upload-dem", "aria-expanded": String(this.uploadShown), "aria-controls": "upload-box",
            onclick: () => { this.open = !this.open; this.host.render(); },
          }, icon("upload"), "Upload")),
        h("span", { class: "help", id: "dem-info" }, info
          ? `${info.tiles} tile${info.tiles === 1 ? "" : "s"} · ${num(info.res_m, 1)} m pixels · ${num(info.shape[1])} × ${num(info.shape[0])} px${info.nan_fraction >= 0.0005 ? ` · ${num(info.nan_fraction * 100, 1)} % no data` : ""}`
          : "")),
      ...busy.map((d) => h("p", { class: d.status === "failed" ? "help text-err" : "help" }, `${d.name}: ${d.status === "failed" ? d.error ?? "Stitching failed" : "Stitching tiles…"}`)),
      this.uploadShown ? this.dropzone() : null,
    ];
  }

  private dropzone(): HTMLElement {
    const box = h("div", { class: "dropzone" });
    this.box = box;
    box.addEventListener("dragover", (e) => {
      e.preventDefault();
      box.classList.add("over");
    });
    box.addEventListener("dragleave", () => box.classList.remove("over"));
    box.addEventListener("drop", (e) => {
      e.preventDefault();
      box.classList.remove("over");
      this.files = [...(e.dataTransfer?.files ?? [])].filter((f) => /\.(tif|tiff)$/i.test(f.name));
      if (!this.files.length) toast("Only .tif / .tiff files can be uploaded.");
      this.draw();
    });
    this.draw();
    return box;
  }

  private async start(name: string): Promise<void> {
    if (!this.files.length) return;
    const { host } = this;
    this.upload = { loaded: 0, total: this.files.reduce((a, f) => a + f.size, 0), stage: "Uploading" };
    host.render();
    try {
      const dem = await api.uploadDem(this.files, name, (loaded, total) => {
        this.upload = { loaded, total, stage: "Uploading" };
        this.draw();
      });
      this.files = [];
      this.upload = { loaded: 1, total: 1, stage: "Stitching tiles on the server" };
      store.dems = await api.listDems();
      host.render();
      let d = dem;
      while (!host.disposed() && d.status === "processing") {
        await new Promise((r) => setTimeout(r, 1500));
        d = await api.getDem(dem.id);
      }
      this.upload = null;
      this.open = false;
      store.dems = await api.listDems();
      if (d.status === "ready") {
        toast(`DEM "${d.name}" is ready.`);
        await host.select(d);
      } else {
        host.render();
      }
    } catch (e) {
      this.upload = null;
      host.uploadFailed(`Upload failed: ${(e as Error).message}`);
    }
  }

  private draw(): void {
    if (!this.box) return;
    const { files, upload } = this;
    const list = h(
      "ul",
      { class: "filelist" },
      files.map((f) => h("li", {}, h("span", {}, f.name), h("span", { class: "text-muted" }, `${num(f.size / 1e6, 1)} MB`))),
    );
    const nameInput = h("input", {
      type: "text",
      "aria-label": "Name for the uploaded DEM",
      placeholder: "DEM name, e.g. Merapi DEMNAS",
      value: files[0]?.name.replace(/\.(tif|tiff)$/i, "") ?? "",
    });
    const fileInput = h("input", {
      type: "file",
      accept: ".tif,.tiff,image/tiff",
      multiple: true,
      class: "sr-only",
      id: "demFiles",
      onchange: (e: Event) => {
        this.files = [...((e.target as HTMLInputElement).files ?? [])];
        this.draw();
      },
    });
    const progress = upload
      ? h(
          "div",
          { class: "progress w-full" },
          h("span", { class: "note" }, `${upload.stage}${upload.stage === "Uploading" ? ` · ${num((100 * upload.loaded) / Math.max(upload.total, 1))} %` : "…"}`),
          h(
            "div",
            { class: `progress-track active${upload.stage === "Uploading" ? "" : " indeterminate"}` },
            h("div", { class: "progress-fill", style: `--p:${upload.loaded / Math.max(upload.total, 1)}` }),
          ),
        )
      : null;
    this.box.replaceChildren(...kids(
      h("span", { class: "help" }, "Drop GeoTIFF tiles here. The server joins them. Tiles without a CRS are read as WGS 84 longitude and latitude."),
      fileInput,
      h("label", { for: "demFiles", class: "btn small" }, icon("upload"), "Choose GeoTIFF files"),
      files.length ? list : null,
      files.length && !upload
        ? h(
            "div",
            { class: "field w-full" },
            nameInput,
            h(
              "button",
              { type: "button", class: "btn small", onclick: () => this.start(nameInput.value) },
              `Upload ${files.length} file${files.length === 1 ? "" : "s"}`,
            ),
          )
        : null,
      progress,
    ));
  }
}

/**
 * The terrain to open first: `wanted`, else any that is ready. It waits for tiles that are
 * being stitched, and says on the map when there is no terrain.
 */
export async function firstTerrain(stage: Stage, wanted: string | null | undefined, host: Pick<PickerHost, "render" | "disposed">): Promise<Dem | undefined> {
  const ready = () => store.dems.find((x) => x.status === "ready");
  let dem = store.dems.find((x) => x.id === wanted && x.status === "ready") ?? ready();
  if (dem) return dem;
  const stitching = () => store.dems.some((x) => x.status === "processing");
  if (stitching())
    stage.showMessage("loading", "Stitching terrain…", "Your uploaded tiles are being stitched. The terrain appears here when it is ready.");
  while (!host.disposed() && !dem && stitching()) {
    await new Promise((r) => setTimeout(r, 2000));
    store.dems = await api.listDems();
    dem = ready();
  }
  if (!dem && !host.disposed()) {
    host.render();
    stage.showMessage("empty", "No terrain yet", "Upload GeoTIFF tiles under Terrain to begin.");
  }
  return dem;
}
