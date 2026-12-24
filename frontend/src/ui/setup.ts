import { notation } from "./notation";
// Setup view: DEM, sources (click to place), domain, material, resolution, run.
import { ApiError, api, type Dem, type DischargeLine, type Estimate, type FluxSource, type Material, type MeasuringPoint, type Pile, type Scenario } from "../api/client";
import { server } from "../app/server";
import { store, ENGINE_NAMES, TWO_PHASE_SOLVER, resetTwoPhaseNumerics, type Solver, type SolverEngine } from "../app/store";
import type { Preview } from "../data/bundle";
import { toLonLat, toUtm, utmCrsFor } from "../geo/utm";
import { debounce, download, h, icon, kids, toast } from "./dom";
import { num, sci } from "./format";
import { Folds, helpText, withInfo } from "./section";
import type { Stage } from "./stage";
import { anchorOf, domainBox, ensurePreview, mapColours, materialOf, showScenario, terrainCaption, terrainProbe } from "./terrain";

const PRESETS: [string, string, number][] = [
  ["quick", "Quick", 40],
  ["standard", "Standard", 20],
  ["fine", "Fine", 10],
];

/** Material values that are fixed in Titan2D's own two-phase code. */
const TITAN2D_PHASES = { rho_s: 2700, rho_f: 1200, viscosity: 0.1, diameter: 0.005, gravity: 9.8, reference_length_m: null, reference_height_m: null };

/** The measuring position that the next map click moves. */
type Placing = { kind: "line"; item: DischargeLine; end: "a" | "b" } | { kind: "point"; item: MeasuringPoint };

type BedClass = NonNullable<Material["bed_classes"]>[number];

interface NumOpts {
  min?: number;
  max?: number;
  step?: number;
  help?: string;
  /** A caveat: always visible, unlike `help`. */
  warning?: string;
  digits?: number;
  hideLabel?: boolean;
}

const folds = new Folds(["release"]);

export function mountSetup(stage: Stage, panel: HTMLElement): () => void {
  let demLoad: AbortController | null = null;
  let disposed = false;
  let estimate: Estimate | null = null;
  let estimateError: string | null = null;
  let runError: string | null = null;
  let runBtn: HTMLButtonElement | null = null;
  let runHint: HTMLElement | null = null;
  let estimateVersion = 0;
  let submitting = false;
  let ventsPending = false;
  let engineNotice = "";
  let materialBusy = "";
  let materialError = "";
  // Class angles set aside while Voellmy or two-phase flow is chosen.
  let keptClasses: BedClass[] = [];
  // Lines and points set aside while two-phase flow is chosen.
  let keptMeasurements: Scenario["measurements"] | null = null;
  let placing: Placing | null = null;
  const fieldCounts = new Map<string, number>();
  let pendingFiles: File[] = [];
  let uploadOpen = false;
  let uploadState: { loaded: number; total: number; stage: string } | null = null;
  const sc = (): Scenario => store.scenario!;
  const keepFixed = new WeakMap<Pile, "radius" | "height">();
  const sourceIds = new WeakMap<object, number>();
  let nextSourceId = 0;
  let fieldScope = "scenario";

  /** Why this setup cannot run: it uses the original Titan2D and the server has none. */
  function originalMissing(): string | null {
    return currentEngine() === "titan2d" ? server.originalProblem : null;
  }

  function hasInvalidFields(): boolean {
    return Boolean(panel.querySelector('[aria-invalid="true"]'));
  }

  function updateRunControl(): void {
    if (!runBtn || !runHint) return;
    const problem = !server.up ? "Waiting for the server."
      : originalMissing() ? "Switch to Titan3D before running."
      : ventsPending ? "Choose how to convert the vents, or keep the current engine."
      : hasInvalidFields() ? "Correct the highlighted fields before running."
      : !store.preview || store.previewFor !== sc().dem_id ? "Select a ready terrain."
      : estimateError ? "Solve this before running."
      : !estimate ? "Checking the current scenario…" : "";
    runBtn.disabled = submitting || Boolean(problem);
    runHint.textContent = problem;
    folds.refresh(panel);
  }

  const requestEstimate = debounce(async (version: number) => {
    if (disposed || version !== estimateVersion || hasInvalidFields() || originalMissing()) return;
    try {
      const result = await api.estimate(structuredClone(sc()));
      if (disposed || version !== estimateVersion) return;
      estimate = result;
      estimateError = null;
    } catch (e) {
      if (disposed || version !== estimateVersion) return;
      estimate = null;
      estimateError = (e as Error).message;
    }
    renderEstimate();
  }, 350);

  function refreshEstimate(): void {
    estimate = null;
    estimateError = null;
    const version = ++estimateVersion;
    renderEstimate();
    if (!hasInvalidFields() && store.previewFor === sc().dem_id) requestEstimate(version);
  }

  function changed(structural = false): void {
    runError = null;
    panel.querySelector("#run-error")?.remove();
    store.saveDraft();
    if (structural) render();
    updateEligibility();
    refreshEstimate();
    refreshStage();
  }

  function refreshStage(): void {
    for (const [kind, sources] of [["pile", sc().piles ?? []], ["flux", sc().flux_sources ?? []]] as const) {
      sources.forEach((source, i) => {
        const element = panel.querySelector(`[data-source-volume="${kind}-${i}"]`);
        const volume = kind === "pile" ? pileVolume(source as Pile) : ventVolume(source as FluxSource);
        if (element) element.textContent = ` · ${sci(volume)} m³`;
      });
    }
    if (store.preview && store.previewFor === sc().dem_id) {
      showScenario(stage, sc(), store.preview, placing ? -1 : store.selected, placing?.item);
      const target = clickTarget();
      stage.setBadges(target ? [{ text: `Click the map to place ${target}` }] : []);
      const piles = sc().piles ?? [];
      const vents = sc().flux_sources ?? [];
      const vol = estimate?.released_m3;
      stage.setCaption(
        `${terrainCaption(store.preview, stage.scene.surface)} Sources: ${piles.length} pile${piles.length === 1 ? "" : "s"}, ${vents.length} vent${vents.length === 1 ? "" : "s"}${vol ? ` (${sci(vol)} m³ released)` : ""}. Filled areas: pile footprints. Dashed box: computational domain.${measuringCaption()}`,
        "Setup.",
      );
    }
  }

  /** What the next click on the map moves. */
  function clickTarget(): string {
    if (placing) return placing.kind === "line" ? `end ${placing.end.toUpperCase()} of ${placing.item.name}` : placing.item.name;
    const np = sc().piles?.length ?? 0;
    if (store.selected < 0) return "";
    return store.selected < np ? `Pile ${store.selected + 1}` : `Vent ${store.selected - np + 1}`;
  }

  // --------------------------------------------------------------- fields
  function numField(label: string, unit: string, get: () => number, set: (v: number) => void, o: NumOpts = {}): HTMLElement {
    const slug = label.replace(/\W+/g, "-").toLowerCase();
    const fieldKey = `${fieldScope}-${slug}`;
    const ordinal = fieldCounts.get(fieldKey) ?? 0;
    fieldCounts.set(fieldKey, ordinal + 1);
    const id = `f-${fieldScope}-${slug}-${ordinal}`;
    const err = h("span", { class: "error-text", id: `${id}-err` });
    const input = h("input", {
      id,
      type: "number",
      inputmode: o.step === 1 ? "numeric" : "decimal",
      value: String(get()),
      "data-committed": String(get()),
      required: true,
      min: o.min,
      max: o.max,
      step: o.step ?? "any",
      "aria-describedby": o.help || o.warning ? `${id}-help ${id}-err` : `${id}-err`,
    });
    const labelEl = h("label", { for: id, class: o.hideLabel ? "sr-only" : undefined }, notation(label));
    const wrapEl = h(
      "div",
      { class: "field" },
      o.help && !o.warning ? withInfo(labelEl, `${id}-help`, label) : labelEl,
      h("div", { class: "input-unit" }, input, unit ? h("span", {}, unit) : null),
      o.warning ? h("span", { class: "help", id: `${id}-help` }, o.warning) : o.help ? helpText(`${id}-help`, o.help) : null,
      err,
    );
    input.addEventListener("input", () => {
      const v = Number(input.value);
      const bad =
        input.value === "" || !Number.isFinite(v) || !input.validity.valid;
      wrapEl.classList.toggle("invalid", bad);
      input.setAttribute("aria-invalid", String(bad));
      err.textContent = bad ? `Enter ${input.validity.stepMismatch && o.step === 1 ? "a whole number" : "a value"}${o.min !== undefined ? ` from ${o.min}` : ""}${o.max !== undefined ? ` to ${o.max}` : ""}${unit ? ` ${unit}` : ""}.` : "";
      if (!bad) {
        set(v);
        input.dataset.committed = String(v);
        changed(false);
      } else refreshEstimate();
    });
    return wrapEl;
  }

  function seg<T extends string>(label: string, options: [T, string, string?][], value: T, onPick: (v: T) => void, unavailable: Partial<Record<T, string>> = {}, inline = false): HTMLElement {
    // aria-labelledby takes space-separated ids, so the label text must be slugged
    const lblId = `seg-${label.toLowerCase().replace(/[^a-z0-9]+/g, "-")}`;
    const reasons = [...new Set(Object.values(unavailable) as string[])];
    return h(
      "div",
      { class: `field${inline ? " inline-field" : ""}` },
      h("span", { class: "label", id: lblId }, label),
      h(
        "div",
        { class: "seg", role: "group", "aria-labelledby": lblId, "aria-describedby": reasons.length ? `${lblId}-why` : undefined },
        options.map(([v, text, small]) =>
          h(
            "button",
            { type: "button", "data-focus-key": `${lblId}-${v}`, "aria-pressed": String(v === value), disabled: unavailable[v] !== undefined, onclick: () => onPick(v) },
            text,
            small ? h("small", {}, small) : null,
          ),
        ),
      ),
      reasons.length ? h("span", { class: "help", id: `${lblId}-why` }, reasons.join(" ")) : null,
    );
  }

  // ------------------------------------------------------------------ DEM
  function terrainPicker(): (HTMLElement | null)[] {
    const dem = store.dems.find((d) => d.id === sc().dem_id && d.status === "ready");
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
              if (next) void selectDem(next);
            },
          },
            dem ? null : h("option", { value: "", selected: true, disabled: true }, store.dems.length ? "Choose a terrain" : "No terrain yet"),
            store.dems.map((d) => h("option", { value: d.id, selected: d === dem, disabled: d.status !== "ready" },
              d.status === "ready" ? d.name : `${d.name} (${d.status})`))),
          h("button", {
            type: "button", class: "btn", id: "upload-dem", "aria-expanded": String(uploadShown()), "aria-controls": "upload-box",
            onclick: () => { uploadOpen = !uploadOpen; render(); },
          }, icon("upload"), "Upload")),
        h("span", { class: "help", id: "dem-info" }, info
          ? `${info.tiles} tile${info.tiles === 1 ? "" : "s"} · ${num(info.res_m, 1)} m pixels · ${num(info.shape[1])} × ${num(info.shape[0])} px${info.nan_fraction >= 0.0005 ? ` · ${num(info.nan_fraction * 100, 1)} % no data` : ""}`
          : "")),
      ...busy.map((d) => h("p", { class: d.status === "failed" ? "help text-err" : "help" }, `${d.name}: ${d.status === "failed" ? d.error ?? "Stitching failed" : "Stitching tiles…"}`)),
      uploadShown() ? uploadBox : null,
    ];
  }

  const uploadShown = () => uploadOpen || !store.dems.length || pendingFiles.length > 0 || uploadState !== null;

  async function selectDem(d: Dem): Promise<void> {
    demLoad?.abort();
    materialError = "";
    demLoad = new AbortController();
    const signal = demLoad.signal;
    sc().dem_id = d.id;
    store.saveDraft();
    refreshEstimate();
    try {
      const p = await ensurePreview(stage, d.id, signal);
      if (disposed || signal.aborted || sc().dem_id !== d.id) return;
      fitSourcesToDem(p);
      stage.setProbe(terrainProbe(p));
      stage.setTerrainLabel(`Terrain: ${d.name}`);
      changed(true);
      stage.scene.focus(domainBox(sc(), p.meta.crs ?? "EPSG:32749"));
      store.emit();
    } catch (e) {
      if (!disposed && !signal.aborted) { stage.showMessage("error", "Could not load the terrain", (e as Error).message); updateRunControl(); }
    }
  }

  function fitSourcesToDem(p: Preview): void {
    const b = p.meta.bounds_lonlat;
    const s = p.meta.summit;
    if (!b || !s) return;
    const inside = (lon?: number, lat?: number) =>
      lon !== undefined && lat !== undefined && lon >= b[0] && lon <= b[2] && lat >= b[1] && lat <= b[3];
    const all = [...(sc().piles ?? []), ...(sc().flux_sources ?? [])];
    if (all.length && all.every((x) => inside(x.lon, x.lat))) return;
    // sources outside this DEM: start from a pile at the highest point
    sc().piles = [{ lon: Number(s.lon.toFixed(6)), lat: Number(s.lat.toFixed(6)), height: 60, radius: 300, orientation_deg: 0, shape: "paraboloid", speed: 0, direction_deg: 0,
      ...(sc().model === "pitman-le" ? {solid_fraction: 0.7} : {}) }];
    sc().flux_sources = [];
    sc().measurements = { planes: [], points: [] };
    keptMeasurements = null;
    placing = null;
    sc().domain = { ...(sc().domain ?? {}), center_lon: null, center_lat: null } as Scenario["domain"];
    shrinkDomain(p);
    store.selected = 0;
    toast("Sources moved to the highest point of this DEM.");
  }

  /** Distances [km] from the domain's anchor to the terrain's edges, or null when unknown. */
  function terrainReach(p: Preview): Record<"west_km" | "east_km" | "south_km" | "north_km", number> | null {
    const b = p.meta.bounds_lonlat;
    if (!b) return null;
    const [lon, lat] = anchorOf(sc());
    const crs = utmCrsFor(lon, lat);
    const [x, y] = toUtm(crs, lon, lat);
    // The rectangle inside the DEM's four corners, which can be tilted in UTM.
    const [sw, se, nw, ne] = [[b[0], b[1]], [b[2], b[1]], [b[0], b[3]], [b[2], b[3]]].map(([a, c]) => toUtm(crs, a, c));
    let [west, east, south, north] = [Math.max(sw[0], nw[0]), Math.min(se[0], ne[0]), Math.max(sw[1], se[1]), Math.min(nw[1], ne[1])];
    if (crs === p.meta.crs) {
      const { x0, y0, dx, nx, ny } = p.meta;
      west = Math.max(west, x0 - dx / 2);
      south = Math.max(south, y0 - dx / 2);
      east = Math.min(east, x0 + (nx - 0.5) * dx);
      north = Math.min(north, y0 + (ny - 0.5) * dx);
    }
    const km = (d: number) => Math.floor((d - 50) / 100) / 10; // a little inside, in steps of 0.1 km
    return { west_km: km(x - west), east_km: km(east - x), south_km: km(y - south), north_km: km(north - y) };
  }

  /** Pull the domain's sides inside the terrain. Returns whether a side moved. */
  function shrinkDomain(p: Preview): boolean {
    const reach = terrainReach(p);
    const d = sc().domain;
    if (!reach || !d) return false;
    let moved = false;
    for (const side of ["west_km", "east_km", "south_km", "north_km"] as const) {
      const limit = Math.max(reach[side], 0.5);
      if ((d[side] ?? Infinity) <= limit) continue;
      d[side] = limit;
      moved = true;
    }
    return moved;
  }

  async function startUpload(name: string): Promise<void> {
    if (!pendingFiles.length) return;
    uploadState = { loaded: 0, total: pendingFiles.reduce((a, f) => a + f.size, 0), stage: "Uploading" };
    render();
    try {
      const dem = await api.uploadDem(pendingFiles, name, (loaded, total) => {
        uploadState = { loaded, total, stage: "Uploading" };
        renderUpload();
      });
      pendingFiles = [];
      uploadState = { loaded: 1, total: 1, stage: "Stitching tiles on the server" };
      store.dems = await api.listDems();
      render();
      let d = dem;
      while (!disposed && d.status === "processing") {
        await new Promise((r) => setTimeout(r, 1500));
        d = await api.getDem(dem.id);
      }
      uploadState = null;
      uploadOpen = false;
      store.dems = await api.listDems();
      if (d.status === "ready") {
        toast(`DEM "${d.name}" is ready.`);
        await selectDem(d);
      } else {
        render();
      }
    } catch (e) {
      uploadState = null;
      runError = `Upload failed: ${(e as Error).message}`;
      render();
    }
  }

  let uploadBox: HTMLElement | null = null;
  function renderUpload(): void {
    if (!uploadBox) return;
    const list = h(
      "ul",
      { class: "filelist" },
      pendingFiles.map((f) => h("li", {}, h("span", {}, f.name), h("span", { class: "text-muted" }, `${num(f.size / 1e6, 1)} MB`))),
    );
    const nameInput = h("input", {
      type: "text",
      "aria-label": "Name for the uploaded DEM",
      placeholder: "DEM name, e.g. Merapi DEMNAS",
      value: pendingFiles[0]?.name.replace(/\.(tif|tiff)$/i, "") ?? "",
    });
    const fileInput = h("input", {
      type: "file",
      accept: ".tif,.tiff,image/tiff",
      multiple: true,
      class: "sr-only",
      id: "demFiles",
      onchange: (e: Event) => {
        pendingFiles = [...((e.target as HTMLInputElement).files ?? [])];
        renderUpload();
      },
    });
    const progress = uploadState
      ? h(
          "div",
          { class: "progress w-full" },
          h("span", { class: "note" }, `${uploadState.stage}${uploadState.stage === "Uploading" ? ` · ${num((100 * uploadState.loaded) / Math.max(uploadState.total, 1))} %` : "…"}`),
          h(
            "div",
            { class: `progress-track active${uploadState.stage === "Uploading" ? "" : " indeterminate"}` },
            h("div", { class: "progress-fill", style: `--p:${uploadState.loaded / Math.max(uploadState.total, 1)}` }),
          ),
        )
      : null;
    uploadBox.replaceChildren(...kids(
      h("span", { class: "help" }, "Drop GeoTIFF tiles here. The server joins them. Tiles without a CRS are read as WGS 84 longitude and latitude."),
      fileInput,
      h("label", { for: "demFiles", class: "btn small" }, icon("upload"), "Choose GeoTIFF files"),
      pendingFiles.length ? list : null,
      pendingFiles.length && !uploadState
        ? h(
            "div",
            { class: "field w-full" },
            nameInput,
            h(
              "button",
              { type: "button", class: "btn small", onclick: () => startUpload(nameInput.value) },
              `Upload ${pendingFiles.length} file${pendingFiles.length === 1 ? "" : "s"}`,
            ),
          )
        : null,
      progress,
    ));
  }

  // -------------------------------------------------------------- sources
  function sourceCard(kind: "pile" | "flux", i: number): HTMLElement {
    const np = sc().piles?.length ?? 0;
    const idx = kind === "pile" ? i : np + i;
    const isSel = !placing && store.selected === idx;
    const src = (kind === "pile" ? sc().piles![i] : sc().flux_sources![i]) as Pile & FluxSource;
    if (!sourceIds.has(src)) sourceIds.set(src, ++nextSourceId);
    fieldScope = `source-${sourceIds.get(src)}`;
    const vol = kind === "pile" ? pileVolume(src) : ventVolume(src);
    const set = (k: keyof (Pile & FluxSource)) => (v: number) => {
      (src as Record<string, unknown>)[k] = v;
    };
    const get = (k: keyof (Pile & FluxSource), d: number) => () => (src[k] as number | undefined) ?? d;
    const fields =
      kind === "pile"
        ? pileFields(i, src)
        : [
            h("div", { class: "col-span-full" }, seg("Rate over time",
              [["linear-decay", "Falls to zero", "as in Titan2D"], ["constant", "Constant", "steady supply"]],
              src.profile ?? "linear-decay", profile => { src.profile = profile; changed(true); },
              sc().numerics?.engine === "titan2d" ? { constant: "Original Titan2D vents always fall to zero." } : {})),
            ...kids(...footprintFields(src, 5000, numField(src.radius_minor == null ? "Footprint radius" : "First radius", "m", get("radius", 100), set("radius"), { min: 1, max: 5000 }), () => {})),
            numField("Peak influx", "m/s", get("influx", 1), set("influx"), { min: 0.001, max: 50, help: src.profile === "constant" ? "Depth added per second at the centre." : "At the centre, when the vent opens." }),
            numField("Start", "s", get("start", 0), set("start"), { min: 0 }),
            numField("Duration", "s", get("duration", 60), set("duration"), { min: 0.1 }),
            numField("Initial speed", "m/s", get("speed", 0), set("speed"), { min: 0, max: 200 }),
            numField("Direction", "°", get("direction_deg", 0), set("direction_deg"), { min: 0, max: 359.9, help: "Azimuth, clockwise from north." }),
          ];
    const name = `${kind === "pile" ? "Pile" : "Vent"} ${i + 1}`;
    const card = h(
      "div",
      { class: "source", "aria-current": String(isSel) },
      h(
        "div",
        { class: "source-head" },
        h("button", {
          type: "button",
          class: "source-pick",
          "data-focus-key": `${fieldScope}-pick`,
          "aria-expanded": String(isSel),
          title: isSel ? "Close" : "Select, then click the map to move this source",
          onclick: () => {
            store.selected = isSel ? -1 : idx;
            placing = null;
            changed(true);
          },
        },
          h("span", { class: `swatch${kind === "flux" ? " vent" : ""}`, "aria-hidden": "true" }),
          h("span", { class: "title" }, name, h("span", { class: "text-muted", "data-source-volume": `${kind}-${i}` }, ` · ${sci(vol)} m³`))),
        h(
          "button",
          {
            type: "button",
            class: "btn small danger",
            "data-focus-key": `${fieldScope}-remove`,
            "aria-label": `Remove ${name.toLowerCase()}`,
            title: `Remove ${name.toLowerCase()}`,
            disabled: np + (sc().flux_sources?.length ?? 0) <= 1,
            onclick: () => {
              if (kind === "pile") sc().piles!.splice(i, 1);
              else sc().flux_sources!.splice(i, 1);
              store.selected = 0;
              changed(true);
              panel.querySelector<HTMLButtonElement>(kind === "pile" ? "#add-pile" : "#add-vent")?.focus({ preventScroll: true });
            },
          },
          icon("trash"),
        ),
      ),
      !isSel ? null :
      h(
        "div",
        { class: "grid grid-cols-2 gap-3" },
        numField("Longitude", "°E", get("lon", 0), set("lon"), { min: -180, max: 180, digits: 5 }),
        numField("Latitude", "°N", get("lat", 0), set("lat"), { min: -90, max: 90, digits: 5 }),
        ...fields,
        currentSolver() === "two-phase-original" && i > 0
          ? h("p", { class: "hint col-span-full" }, `Solid volume fraction: ${num(100 * (src.solid_fraction ?? 0.7), 1)} %, the same for every pile in Titan2D.`)
          : sc().model === "pitman-le" ? h("div", { class: "col-span-full" },
          numField("Solid volume fraction", "%", () => 100 * (src.solid_fraction ?? 0.7),
            (v) => {
              src.solid_fraction = v / 100;
              if (currentSolver() === "two-phase-original") for (const p of sc().piles ?? []) p.solid_fraction = v / 100;
            }, { min: 0, max: 99.999, digits: 2,
              help: currentSolver() === "two-phase-original" && (sc().piles?.length ?? 0) > 1 ? "Applies to every pile. The remaining volume is fluid." : "The remaining volume is fluid." })) : null,
      ),
    );
    fieldScope = "scenario";
    return card;
  }

  // ------------------------------------------------------- pile volume
  // Volume, H and R stay consistent for each pile shape; editing the
  // volume rescales H (radius fixed) or R (thickness fixed).
  const pileFactor = (p: Pile) => p.shape === "cylinder" ? 1 : 0.5;
  // A linearly decaying vent releases half as much as a constant one.
  const ventVolume = (f: FluxSource) =>
    Math.PI * (f.radius ?? 100) * (f.radius_minor ?? f.radius ?? 100) * (f.influx ?? 1) * (f.duration ?? 60) * (f.profile === "constant" ? 0.5 : 0.25);
  const pileArea = (p: Pile) => Math.PI * (p.radius ?? 300) * (p.radius_minor ?? p.radius ?? 300);
  const pileVolume = (p: Pile) => pileArea(p) * (p.height ?? 60) * pileFactor(p);

  function volText(v: number): string {
    return Number(v.toPrecision(4)).toExponential().replace("e+", "e");
  }

  // Scales both radii, so an ellipse keeps its proportions.
  function scaleRadii(p: Pile, factor: number): void {
    const tidy = (v: number) => Number(v.toPrecision(12));
    p.radius = tidy((p.radius ?? 300) * factor);
    if (p.radius_minor != null) p.radius_minor = tidy(p.radius_minor * factor);
  }

  // Shape of the footprint, shared by piles and vents.
  function footprintFields(src: Pile | FluxSource, max: number, radiusField: HTMLElement, onChange: () => void): (HTMLElement | null)[] {
    const elliptical = src.radius_minor != null;
    return [
      h("div", { class: "col-span-full" }, seg("Footprint", [["circle", "Circle"], ["ellipse", "Ellipse"]], elliptical ? "ellipse" : "circle", shape => {
        if ((shape === "ellipse") === elliptical) return;
        src.radius_minor = shape === "ellipse" ? src.radius ?? 100 : null;
        if (shape === "circle") src.orientation_deg = 0;
        changed(true);
      }, {}, true)),
      radiusField,
      elliptical ? numField("Second radius", "m", () => src.radius_minor!, v => { src.radius_minor = v; onChange(); }, { min: 1, max }) : null,
      elliptical ? numField("Orientation", "°", () => src.orientation_deg ?? 0, v => { src.orientation_deg = v; }, { min: 0, max: 359.9, help: "Azimuth of the first radius, clockwise from north." }) : null,
    ];
  }

  function convertedPile(src: Pile, shape: NonNullable<Pile["shape"]>, keep: "radius" | "height"): Pile | null {
    const next = { ...src, shape };
    const tidy = (v: number) => Number(v.toPrecision(12)); // hide rounding noise such as 30.000000000000004
    if (keep === "radius") next.height = tidy(pileVolume(src) / (pileArea(next) * pileFactor(next)));
    else scaleRadii(next, Math.sqrt(pileFactor(src) / pileFactor(next)));
    const minor = next.radius_minor ?? 300;
    if (minor < 1 || minor > 10000) return null;
    return (next.height ?? 60) >= 0.1 && (next.height ?? 60) <= 1000 && (next.radius ?? 300) >= 1 && (next.radius ?? 300) <= 10000 ? next : null;
  }

  function pileFields(i: number, src: Pile): HTMLElement[] {
    const keep = keepFixed.get(src) ?? "radius";
    const id = `vol-${fieldScope}`;
    const volInput = h("input", {
      id,
      type: "text",
      inputmode: "decimal",
      autocomplete: "off",
      value: volText(pileVolume(src)),
      "data-committed": volText(pileVolume(src)),
      "aria-describedby": `${id}-help ${id}-err`,
    });
    const volumeLabel = () => `= ${sci(pileVolume(src))} m³ · V = π ${src.radius_minor == null ? "R²" : "R₁ R₂"} H${src.shape === "cylinder" ? "" : " / 2"}`;
    const help = h("span", { class: "help", id: `${id}-help` }, volumeLabel());
    const err = h("span", { class: "error-text", id: `${id}-err` });
    const volField = h(
      "div",
      { class: "field col-span-full" },
      h("label", { for: id }, "Volume"),
      h("div", { class: "input-unit" }, volInput, h("span", {}, "m³")),
      help,
      err,
    );
    const refreshVolume = () => {
      if (document.activeElement !== volInput) {
        volInput.value = volText(pileVolume(src));
        volInput.dataset.committed = volInput.value;
        volInput.setAttribute("aria-invalid", "false");
        volField.classList.remove("invalid");
        err.textContent = "";
      }
      help.textContent = volumeLabel();

    };
    const applyVolume = () => {
      const v = Number(volInput.value.replace(/[\s,_]/g, ""));
      let msg = "";
      if (!Number.isFinite(v) || v <= 0) msg = "Enter a volume in m³, e.g. 8.5e6.";
      else if (keep === "radius") {
        const hgt = v / (pileFactor(src) * pileArea(src));
        if (hgt < 0.1 || hgt > 1000) msg = `That needs H = ${num(hgt, 1)} m (allowed 0.1–1,000 m); change the radius or keep thickness fixed.`;
        else src.height = hgt;
      } else {
        const factor = Math.sqrt(v / pileVolume(src));
        const r = (src.radius ?? 300) * factor;
        const minor = (src.radius_minor ?? src.radius ?? 300) * factor;
        if (Math.min(r, minor) < 1 || Math.max(r, minor) > 10000) msg = `That needs R = ${num(r)} m (allowed 1–10,000 m); change the thickness or keep radius fixed.`;
        else scaleRadii(src, factor);
      }
      volField.classList.toggle("invalid", Boolean(msg));
      volInput.setAttribute("aria-invalid", String(Boolean(msg)));
      err.textContent = msg;
      if (!msg) {
        volInput.dataset.committed = volInput.value;
        for (const [field, value] of [[heightField, src.height ?? 60], [radiusField, src.radius ?? 300], [minorField, src.radius_minor ?? 0]] as const) {
          if (!field) continue;
          const element = field.querySelector("input")!;
          element.value = String(value);
          element.dataset.committed = element.value;
          element.setAttribute("aria-invalid", "false");
          field.classList.remove("invalid");
          field.querySelector(".error-text")!.textContent = "";
        }
        refreshVolume();
        changed(false);
      } else refreshEstimate();
    };
    volInput.addEventListener("input", applyVolume);
    volInput.addEventListener("change", () => { if (volInput.getAttribute("aria-invalid") !== "true") refreshVolume(); });
    volInput.addEventListener("keydown", (e) => {
      if (e.key === "Enter") applyVolume();
    });
    const onDim = (k: "height" | "radius") => (v: number) => {
      src[k] = v;
      refreshVolume();
    };
    const heightField = numField(src.shape === "cylinder" ? "Thickness H" : "Peak thickness H", "m", () => src.height ?? 60, onDim("height"), { min: 0.1, max: 1000 });
    const radiusField = numField(src.radius_minor == null ? "Radius R" : "First radius", "m", () => src.radius ?? 300, onDim("radius"), { min: 1, max: 10000 });
    const [footprintSeg, , minorField, orientationField] = footprintFields(src, 10000, radiusField, refreshVolume);
    return [
      h("div", { class: "col-span-full" },
        seg("Shape", [["paraboloid", "Paraboloid"], ["cylinder", "Cylinder"]],
          src.shape ?? "paraboloid", shape => {
            if (shape === (src.shape ?? "paraboloid")) return;
            const next = convertedPile(src, shape, keep);
            if (!next) { toast("Volume-preserving conversion exceeds the allowed dimensions. Change the fixed dimension first."); return; }
            Object.assign(src, next);
            toast(`Pile ${i + 1}: volume preserved, ${keep === "radius" ? "thickness" : "radius"} adjusted.`);
            changed(true);
          }, {}, true)),
      footprintSeg!,
      volField,
      h(
        "div",
        { class: "col-span-full" },
        seg(
          "Volume changes keep",
          [
            ["radius", src.radius_minor == null ? "Radius" : "Radii"],
            ["height", "Thickness"],
          ],
          keep,
          (k) => {
            keepFixed.set(src, k);
            changed(true);
          },
          {},
          true,
        ),
      ),
      heightField, radiusField,
      ...(minorField ? [minorField, orientationField!] : []),
      numField("Initial speed", "m/s", () => src.speed ?? 0, v => { src.speed = v; }, { min: 0, max: 200, warning: currentSolver() === "two-phase-original" ? "Must be 0. Titan2D starts two-phase piles at a wrong speed." : undefined }),
      numField("Direction", "°", () => src.direction_deg ?? 0, v => { src.direction_deg = v; }, { min: 0, max: 359.9, help: "Azimuth, clockwise from north." }),
    ];
  }

  // -------------------------------------------------------- material map
  function setAsideClasses(allowed: boolean): void {
    const m = sc().material!;
    if (!allowed) {
      if (m.bed_classes?.length) keptClasses = m.bed_classes;
      m.bed_classes = [];
    } else if (keptClasses.length) {
      m.bed_classes = keptClasses;
      keptClasses = [];
    }
  }

  /** One entry per class of the map, keeping the names and angles already set. */
  function matchClasses(): void {
    const m = sc().material!;
    const known = new Map((m.bed_classes ?? []).map((c) => [c.code, c]));
    m.bed_classes = Object.keys(materialOf(sc().dem_id)?.shares ?? {}).map(Number).sort((a, b) => a - b)
      .map((code) => known.get(code) ?? { code, name: "", phi_bed_deg: m.phi_bed_deg ?? 24 });
  }

  async function changeMaterial(busy: string, action: (demId: string) => Promise<Dem>): Promise<void> {
    const demId = sc().dem_id;
    if (!demId || materialBusy) return;
    materialBusy = busy;
    materialError = "";
    render();
    try {
      const dem = await action(demId);
      store.dems = store.dems.map((d) => (d.id === dem.id ? dem : d));
      if (store.previewFor === dem.id) store.previewFor = null;
      materialBusy = "";
      if (disposed || sc().dem_id !== dem.id) return;
      matchClasses(); // empty after removing the map
      if (dem.info?.material) stage.chooseSurface("classes");
      await selectDem(dem);
    } catch (e) {
      materialError = (e as Error).message;
    } finally {
      materialBusy = "";
      if (!disposed) render();
    }
  }

  function classRow(c: BedClass, colour: string | undefined, share: number | undefined): HTMLElement {
    const name = h("input", {
      type: "text",
      id: `class-name-${c.code}`,
      value: c.name ?? "",
      maxlength: 60,
      placeholder: `Class ${c.code}`,
      "aria-label": `Name of class ${c.code}`,
      oninput: (e: Event) => { c.name = (e.target as HTMLInputElement).value; changed(); },
    });
    return h("li", { class: "class-row" },
      h("span", { class: "class-code" }, h("span", { class: "class-swatch", style: colour ? `background:${colour}` : undefined, "aria-hidden": "true" }), String(c.code)),
      name,
      numField(`Basal friction φ_bed of class ${c.code}`, "°", () => c.phi_bed_deg, (v) => { c.phi_bed_deg = v; }, { min: 1, max: 59, hideLabel: true }),
      h("span", { class: "class-share" }, share === undefined ? "–" : `${num(share * 100, share < 0.0995 ? 1 : 0)} %`));
  }

  function materialMap(blocked: string): HTMLElement {
    const dem = store.dems.find((d) => d.id === sc().dem_id);
    const map = materialOf(sc().dem_id);
    const classes = sc().material!.bed_classes ?? [];
    const locked = (dem?.material_jobs ?? 0) > 0;
    const shares = map?.shares ?? {};
    const missing = classes.filter((c) => shares[c.code] === undefined).map((c) => c.code);
    const unset = Object.keys(shares).map(Number).filter((code) => !classes.some((c) => c.code === code));
    const other = unset.reduce((sum, code) => sum + shares[code], map?.unclassified ?? 0);
    const colours = store.preview && store.previewFor === sc().dem_id ? mapColours(store.preview) : new Map<number, string>();
    const file = h("input", {
      type: "file",
      accept: ".tif,.tiff,image/tiff",
      class: "sr-only",
      id: "materialFile",
      disabled: Boolean(materialBusy) || locked || dem?.status !== "ready",
      onchange: (e: Event) => {
        const f = (e.target as HTMLInputElement).files?.[0];
        if (f) void changeMaterial("Reading the material map…", (id) => api.setMaterial(id, f));
      },
    });
    const off = Boolean(materialBusy) || locked || dem?.status !== "ready";
    return h("div", { class: "field", role: "group", "aria-labelledby": "material-map-title" },
      withInfo(h("span", { class: "label", id: "material-map-title" }, "Material map"), "material-map-help", "Material map"),
      helpText("material-map-help", notation("Optional. Gives each surface type, such as lava or a river channel, its own φ_bed. Upload one GeoTIFF with a whole number from 1 to 100 per surface type. "),
        h("a", { href: "https://github.com/martanto/titan3d/blob/main/wiki/Material-Map.md", target: "_blank", rel: "noopener" }, "How to build a material map")),
      map
        ? h("span", { class: "note" }, `${map.filename} · ${Object.keys(shares).length} surface class${Object.keys(shares).length === 1 ? "" : "es"}`)
        : null,
      map?.filename === "colima-material.tif" ? h("span", { class: "help" }, "Made-up example map: elevation bands, not geology. The angles are not calibrated.") : null,
      blocked ? h("span", { class: "help" }, blocked) : null,
      map && !blocked ? h("label", { class: "check" },
        h("input", {
          id: "use-classes",
          type: "checkbox",
          checked: classes.length > 0,
          onchange: (e: Event) => {
            if ((e.target as HTMLInputElement).checked) {
              setAsideClasses(true);
              matchClasses();
            } else setAsideClasses(false);
            changed(true);
          },
        }),
        h("span", {}, notation("Use one φ_bed per surface class"))) : null,
      classes.length ? h("div", { class: "class-table" },
        h("div", { class: "class-row class-head", "aria-hidden": "true" }, h("span", {}, "Class"), h("span", {}, "Name"), notation("φ_bed"), h("span", { class: "class-share" }, "Area")),
        h("ul", {}, classes.map((c) => classRow(c, colours.get(c.code), shares[c.code]))),
        map && other >= 0.0005 ? h("p", { class: "help" }, notation(`Elsewhere (${num(other * 100, 1)} % of the DEM) uses the basal friction φ_bed above.`)) : null) : null,
      classes.length && (missing.length || unset.length) ? h("div", { class: "alert" },
        h("p", {}, !map ? "This DEM has no material map. Upload one, or use a single angle."
          : [missing.length ? `The map has no class ${missing.join(", ")}.` : "", unset.length ? `Class ${unset.join(", ")} has no angle of its own yet.` : ""].filter(Boolean).join(" ")),
        h("button", { type: "button", class: "btn small mt-2", id: "match-classes", onclick: () => { matchClasses(); changed(true); } }, map ? "Use the map's classes" : "Use a single angle")) : null,
      materialError ? h("div", { class: "alert", role: "alert" }, h("strong", {}, "Material map: "), materialError) : null,
      materialBusy ? h("span", { class: "note", role: "status" }, materialBusy) : null,
      h("div", { class: "flex flex-wrap gap-2" },
        file,
        h("label", { for: "materialFile", class: "btn small", "aria-disabled": off ? "true" : undefined }, icon("upload"), map ? "Replace map" : "Upload map"),
        map ? h("button", { type: "button", class: "btn small danger", id: "remove-map", disabled: off,
          onclick: () => void changeMaterial("Removing the material map…", api.removeMaterial) }, icon("trash"), "Remove map") : null),
      locked ? h("span", { class: "help" }, "Saved runs use this map, so it can't be changed. Delete those runs first, or upload the DEM again.") : null,
    );
  }

  function addSource(kind: "pile" | "flux"): void {
    const s = store.preview?.meta.summit;
    const base = { lon: Number((s?.lon ?? 112.9225).toFixed(6)), lat: Number((s?.lat ?? -8.108).toFixed(6)),
      ...(sc().model === "pitman-le" ? {solid_fraction: sc().piles?.[0]?.solid_fraction ?? 0.7} : {}) };
    placing = null;
    if (kind === "pile") {
      sc().piles = [...(sc().piles ?? []), { ...base, height: 60, radius: 300, orientation_deg: 0, shape: "paraboloid", speed: 0, direction_deg: 0 }];
      store.selected = sc().piles!.length - 1;
    } else {
      sc().flux_sources = [...(sc().flux_sources ?? []), { ...base, radius: 100, orientation_deg: 0, influx: 1, start: 0, duration: 60, profile: "linear-decay", speed: 0, direction_deg: 0 }];
      store.selected = (sc().piles?.length ?? 0) + sc().flux_sources!.length - 1;
    }
    changed(true);
  }

  // -------------------------------------------------------- measurements
  function measurements(): { planes: DischargeLine[]; points: MeasuringPoint[] } {
    const m = (sc().measurements ??= { planes: [], points: [] });
    m.planes ??= [];
    m.points ??= [];
    return m as { planes: DischargeLine[]; points: MeasuringPoint[] };
  }

  /** Two-phase flow has no measurements: keep them aside until single-phase returns. */
  function setAsideMeasurements(allowed: boolean): void {
    const { planes, points } = measurements();
    if (!allowed) {
      if (planes.length || points.length) keptMeasurements = { planes, points };
      sc().measurements = { planes: [], points: [] };
      placing = null;
    } else if (keptMeasurements) {
      sc().measurements = keptMeasurements;
      keptMeasurements = null;
    }
  }

  function measuringCaption(): string {
    const { planes, points } = measurements();
    return `${planes.length ? " Lines with an arrow: discharge lines and their positive direction." : ""}${points.length ? " Crosses: measuring points." : ""}`;
  }

  function addMeasurement(kind: "line" | "point"): void {
    const { planes, points } = measurements();
    const src = sc().piles?.[0] ?? sc().flux_sources?.[0];
    const [lon, lat] = [src?.lon ?? 0, src?.lat ?? 0];
    const names = new Set([...planes, ...points].map((x) => x.name));
    const label = kind === "line" ? "Line" : "Point";
    let n = 1;
    while (names.has(`${label} ${n}`)) n++;
    const name = `${label} ${n}`;
    if (kind === "line") {
      const at = (d: number) => ({ lon: Number((lon + d).toFixed(6)), lat });
      const item: DischargeLine = { name, a: at(-0.002), b: at(0.002) };
      planes.push(item);
      placing = { kind, item: planes[planes.length - 1], end: "a" };
    } else {
      points.push({ name, lon, lat });
      placing = { kind, item: points[points.length - 1] };
    }
    changed(true);
  }

  function measurementCard(kind: "line" | "point", item: DischargeLine | MeasuringPoint, i: number): HTMLElement {
    if (!sourceIds.has(item)) sourceIds.set(item, ++nextSourceId);
    fieldScope = `measure-${sourceIds.get(item)}`;
    const scope = fieldScope;
    const active = placing?.item === item;
    const nameId = `${scope}-name`;
    const error = h("span", { class: "error-text", id: `${nameId}-err` });
    const name = h("input", { id: nameId, type: "text", value: item.name, maxlength: 60, required: true, "data-committed": item.name, "aria-describedby": `${nameId}-err`,
      oninput: (e: Event) => {
        const text = (e.target as HTMLInputElement).value.trim();
        const { planes, points } = measurements();
        const taken = [...planes, ...points].some((x) => x !== item && x.name === text);
        error.textContent = !text ? "Enter a name." : taken ? "Another line or point has this name." : "";
        name.setAttribute("aria-invalid", String(Boolean(error.textContent)));
        name.closest(".field")?.classList.toggle("invalid", Boolean(error.textContent));
        if (error.textContent) { refreshEstimate(); return; }
        item.name = text;
        name.dataset.committed = text;
        changed(false);
      } });
    const place = (text: string, next: Placing, pressed: boolean, key: string) =>
      h("button", { type: "button", class: "btn small", "data-focus-key": `${scope}-${key}`, "aria-pressed": String(pressed),
        onclick: () => { placing = pressed ? null : next; changed(true); } }, icon("target"), text);
    const coordinates = (at: { lon: number; lat: number }, prefix: string) => [
      numField(`${prefix}ongitude`.replace(/^o/, "Lo"), "°E", () => at.lon, (v) => (at.lon = v), { min: -180, max: 180 }),
      numField(`${prefix}atitude`.replace(/^a/, "La"), "°N", () => at.lat, (v) => (at.lat = v), { min: -90, max: 90 }),
    ];
    const line = kind === "line" ? (item as DischargeLine) : null;
    const end = active && placing?.kind === "line" ? placing.end : null;
    const card = h("div", { class: "source", "aria-current": String(active) },
      h("div", { class: "source-head" },
        h("span", { class: "swatch gauge", "aria-hidden": "true" }),
        h("span", { class: "title" }, kind === "line" ? "Discharge line" : "Measuring point"),
        line ? null : place(active ? "Placing" : "Place", { kind: "point", item: item as MeasuringPoint }, active, "place"),
        h("button", { type: "button", class: "btn small danger", "aria-label": `Remove ${item.name}`,
          onclick: () => {
            const m = measurements();
            (kind === "line" ? m.planes : m.points).splice(i, 1);
            if (active) placing = null;
            changed(true);
            panel.querySelector<HTMLButtonElement>(kind === "line" ? "#add-line" : "#add-point")?.focus({ preventScroll: true });
          } }, icon("trash"))),
      h("div", { class: "field" }, h("label", { for: nameId }, "Name"), name, error),
      line ? h("div", { class: "flex flex-wrap gap-2" },
        place(end === "a" ? "Placing A" : "Place A", { kind: "line", item: line, end: "a" }, end === "a", "a"),
        place(end === "b" ? "Placing B" : "Place B", { kind: "line", item: line, end: "b" }, end === "b", "b"),
        h("button", { type: "button", class: "btn small", "data-focus-key": `${scope}-swap`, onclick: () => { [line.a, line.b] = [line.b, line.a]; changed(true); } }, "Reverse direction")) : null,
      h("div", { class: "grid grid-cols-2 gap-3" }, line
        ? [...coordinates(line.a, "A l"), ...coordinates(line.b, "B l")]
        : coordinates(item as MeasuringPoint, "")));
    fieldScope = "scenario";
    return card;
  }

  function measurementSection(): HTMLElement {
    const off = sc().model === "pitman-le";
    const { planes, points } = measurements();
    return folds.section("measurements", "Measurements", () => {
      const m = measurements();
      const count = (n: number, one: string) => (n ? `${n} ${one}${n === 1 ? "" : "s"}` : "");
      return sc().model === "pitman-le" ? "Single-phase only" : [count(m.planes.length, "line"), count(m.points.length, "point")].filter(Boolean).join(", ") || "None";
    },
      h("p", { class: "hint" }, off ? `Available for single-phase flow.${keptMeasurements ? " Your lines and points return when you choose it again." : ""}`
        : "A line reports the flow that crosses it, a point the depth and speed there. A shorter output interval gives finer results."),
      planes.map((item, i) => measurementCard("line", item, i)),
      points.map((item, i) => measurementCard("point", item, i)),
      placing ? h("p", { class: "hint", role: "status" }, `Click the map to place ${clickTarget()}.`) : null,
      h("div", { class: "flex flex-wrap gap-2" },
        h("button", { type: "button", class: "btn small", id: "add-line", disabled: off || planes.length >= 20, onclick: () => addMeasurement("line") }, icon("plus"), "Add discharge line"),
        h("button", { type: "button", class: "btn small", id: "add-point", disabled: off || points.length >= 50, onclick: () => addMeasurement("point") }, icon("plus"), "Add point")));
  }

  // ------------------------------------------------------------- estimate
  let estimateBox: HTMLElement | null = null;
  let estimateOpen = false;
  function renderEstimate(): void {
    updateRunControl();
    if (!estimateBox) return;
    if (hasInvalidFields()) {
      estimateBox.replaceChildren("");
      return;
    }
    if (originalMissing()) {
      estimateBox.replaceChildren("");
      return;
    }
    if (estimateError) {
      estimateBox.replaceChildren(h("div", { class: "alert", role: "alert" }, h("strong", {}, "Check the scenario: "), estimateError, sc().numerics?.engine === "titan2d" ? h("div", { class: "mt-2 flex flex-wrap gap-2" }, h("a", { href: "#/system" }, "System readiness"), h("button", { type: "button", class: "btn small", onclick: () => { refreshEstimate(); estimateBox?.focus({ preventScroll: true }); } }, "Retry check")) : null));
      return;
    }
    if (!estimate) {
      estimateBox.replaceChildren("");
      return;
    }
    const e = estimate;
    const r = (k: string, v: string, n?: string) =>
      h("div", { class: "readout" }, h("span", { class: "k" }, k), h("span", { class: "v" }, v), n ? h("span", { class: "n" }, n) : null);
    const cells = e.cells >= 1e6 ? `${num(e.cells / 1e6, 1)} M` : num(e.cells);
    estimateBox.replaceChildren(h("details", {
      class: "more",
      open: estimateOpen,
      ontoggle: (event: Event) => { estimateOpen = (event.target as HTMLDetailsElement).open; },
    },
      h("summary", { "data-focus-key": "estimate-line" }, h("span", {}, "Estimate"), h("span", { class: "fold-summary" }, `${cells} cells · ${e.runtime_class}`)),
      h(
        "div",
        { class: "estimate" },
        r(store.scenario?.numerics?.engine === "titan2d" ? "Output grid" : "Grid", `${num(e.grid_shape[1])} × ${num(e.grid_shape[0])}`, `${num(e.cells)} cells`),
        r("Released volume", `${sci(e.released_m3)} m³`),
        e.phase_released_m3 ? r("Solid volume", `${sci(e.phase_released_m3.solid ?? 0)} m³`) : null,
        e.phase_released_m3 ? r("Fluid volume", `${sci(e.phase_released_m3.fluid ?? 0)} m³`) : null,
        r(store.scenario?.numerics?.engine === "titan2d" ? "Raster import memory" : store.scenario?.numerics?.amr ? "Uniform memory reference" : "Solver memory", `≈ ${num(e.memory_mb)} MB`),
        r(store.scenario?.numerics?.amr ? "Uniform runtime reference" : "Runtime", e.runtime_class, `${num(e.frames)} output frames`),
      )),
    );
    refreshStage();
  }

  function engineProblems(engine: SolverEngine, model = sc().model): string[] {
    const s = sc();
    if (engine !== "titan2d") return [];
    if (model === "pitman-le")
      return [
        s.flux_sources?.length ? "Release: use piles only. Titan2D has no vents with two-phase flow." : "",
        s.piles?.some(p => p.speed) ? "Release: set every initial speed to 0. Titan2D starts two-phase piles at a wrong speed." : "",
        new Set(s.piles?.map(p => p.solid_fraction ?? 0.7)).size > 1 ? "Release: use the same solid volume fraction for every pile. Titan2D gives all of them the highest one." : "",
      ].filter(Boolean);
    return [
      !s.piles?.length && s.flux_sources?.length && s.flux_sources.every(v => (v.start ?? 0) > 0) ? "Release: add a pile, or start a vent at 0 s. Titan2D stops at once when nothing is released at the start." : "",
      (s.piles?.length ?? 0) > 1 && s.piles!.some(p => p.speed) ? "Release: use one pile, or set every initial speed to 0. Titan2D loses initial speed when there are several piles." : "",
    ].filter(Boolean);
  }

  function engineRequirements(): HTMLElement[] {
    if (!server.originalReady) return [];
    const other: SolverEngine = currentEngine() === "titan2d" ? "titan2d-method" : "titan2d";
    const problems = engineProblems(other);
    return problems.length ? [h("p", {}, `${engineLabel(other)} needs ${problems.length === 1 ? "this change" : "these changes"}:`), h("ul", { class: "list-disc pl-5" }, problems.map(problem => h("li", {}, problem)))] : [];
  }

  function updateEligibility(): void {
    const current = currentEngine();
    panel.querySelectorAll<HTMLOptionElement>("#solver-engine option").forEach(option => {
      option.disabled = option.value !== current && engineProblems(option.value as SolverEngine).length > 0;
    });
    panel.querySelector<HTMLElement>("#engine-eligibility")?.replaceChildren(...engineRequirements());
  }

  function currentEngine(): SolverEngine {
    return sc().numerics?.engine ?? "titan2d-method";
  }

  function engineLabel(engine: SolverEngine): string {
    return sc().model === "pitman-le" && engine === "titan2d-method" ? TWO_PHASE_SOLVER : ENGINE_NAMES[engine];
  }

  function solverFor(model: Scenario["model"], engine: SolverEngine): Solver {
    if (model !== "pitman-le") return engine;
    return engine === "titan2d" ? "two-phase-original" : "two-phase";
  }

  function currentSolver(): Solver {
    return solverFor(sc().model, currentEngine());
  }

  function switchSolver(solver: Solver): void {
    const s = sc(), m = s.material!;
    const previous = currentSolver();
    if (solver === previous) { ventsPending = false; render(); return; }
    const prefs = store.preferences(s);
    prefs[previous] = { numerics: structuredClone(s.numerics!), curvature: m.curvature ?? true, twoPhase: structuredClone(m.two_phase) };
    const saved = prefs[solver];
    const n = structuredClone(saved?.numerics ?? s.numerics!);
    const oldSpacing = s.numerics!.dx ?? 20;
    const twoPhase = solver === "two-phase" || solver === "two-phase-original";
    const original = solver === "titan2d" || solver === "two-phase-original";
    setAsideClasses(!twoPhase && m.rheology === "coulomb");
    setAsideMeasurements(!twoPhase);
    if (solver === "two-phase-original") m.two_phase = { ...TITAN2D_PHASES };
    else if (solver === "two-phase" && saved?.twoPhase) m.two_phase = structuredClone(saved.twoPhase);
    s.model = twoPhase ? "pitman-le" : "single-phase";
    n.engine = original ? "titan2d" : "titan2d-method";
    if (!saved) resetTwoPhaseNumerics(n);
    if (solver === "two-phase") n.dx = Math.max(n.dx ?? 20, 10);
    const lowered = solver === "titan2d" && m.rheology !== "coulomb" && n.order === "second";
    if (twoPhase || lowered) n.order = "first";
    n.n_jobs = s.numerics!.n_jobs;
    s.numerics = n;
    if (solver !== "two-phase") m.earth_pressure = m.rheology === "coulomb" ? "savage-hutter" : "hydrostatic";
    if (twoPhase || (solver === "titan2d" && m.stopping === "static-friction")) m.stopping = "none";
    const uncorrected = solver === "titan2d" && m.rheology === "pouliquen-forterre" && m.pouliquen_forterre?.depth_gradient === "corrected";
    if (solver === "titan2d" && m.pouliquen_forterre) m.pouliquen_forterre.depth_gradient = "titan2d";
    m.curvature = original ? true : saved?.curvature ?? m.curvature;
    ventsPending = false;
    engineNotice = `${saved ? "Restored saved settings for this solver." : solver === "two-phase" ? "Applied the two-phase solver's default numerics." : "Applied Titan2D's settings: float64, its own time step and dry depth."}${oldSpacing !== n.dx ? ` Spacing changed from ${oldSpacing} m to ${n.dx} m.` : ""}${original ? " Original curvature force is enabled." : ""}${uncorrected ? " The depth gradient counts twice again, as in Titan2D." : ""}${lowered ? " Order changed to first: the original has second order for Coulomb friction only." : ""}`;
    changed(true);
    toast(engineNotice, 7000);
  }

  /** CPUs for the run: automatic, or a number up to the server's limit. */
  function cpuField(native: boolean, twoPhase: boolean): HTMLElement {
    const n = sc().numerics!;
    const cpu = server.capabilities?.cpu;
    const limit = cpu?.limit ?? n.n_jobs ?? 0;
    const options = Array.from({ length: limit }, (_, i) => i + 1);
    if (n.n_jobs && n.n_jobs > limit) options.push(n.n_jobs);
    const label = h("label", { for: "n-jobs" }, "CPUs");
    return h("div", { class: "field" },
      withInfo(label, "n-jobs-help", "CPUs"),
      h("select", {
        id: "n-jobs",
        "aria-describedby": "n-jobs-help",
        onchange: (e: Event) => {
          const v = (e.target as HTMLSelectElement).value;
          n.n_jobs = v ? Number(v) : null;
          changed();
        },
      },
        h("option", { value: "", selected: !n.n_jobs }, native || !cpu ? "Automatic" : `Automatic (${cpu.default})`),
        options.map((v) => h("option", { value: v, selected: v === n.n_jobs }, v > limit ? `${v} (more than this server allows)` : String(v)))),
      helpText("n-jobs-help", [
        cpu ? `The server has ${cpu.total}; two stay free for other work, when there are enough.` : "",
        native ? "Automatic uses the server's setting for the original Titan2D, normally 4." : "",
        twoPhase ? "This solver runs on several CPUs only when you choose 2 to 8." : "",
      ].filter(Boolean).join(" ")));
  }

  function convertVents(factor: number): void {
    const vents = (sc().flux_sources ?? []).filter(f => f.profile === "constant");
    if (vents.some(f => (f.influx ?? 1) * factor > 50)) { toast("Doubling exceeds the 50 m/s limit. Lower the influx or lengthen the vent first."); return; }
    vents.forEach(f => { f.influx = (f.influx ?? 1) * factor; f.profile = "linear-decay"; });
    switchSolver("titan2d");
    panel.querySelector<HTMLSelectElement>("#solver-engine")?.focus();
  }

  // ---------------------------------------------------------------- render
  function render(): void {
    if (disposed || !store.scenario) return;
    if (uploadShown()) folds.expand("terrain");
    if (ventsPending) folds.expand("solver");
    const focused = document.activeElement as HTMLElement | null;
    const focusKey = panel.contains(focused) ? focused?.id || focused?.dataset.focusKey : undefined;
    const openDetails = Boolean(panel.querySelector("details.numerics[open]"));
    const invalid = [...panel.querySelectorAll<HTMLInputElement>('input[aria-invalid="true"][id]')].map(el => ({id: el.id, value: el.value, committed: el.dataset.committed, error: el.closest(".field")?.querySelector(".error-text")?.textContent ?? ""}));
    fieldCounts.clear();
    fieldScope = "scenario";
    const s = sc();
    // the scenario always comes from the API defaults, so every section exists
    const m = s.material!;
    const pitman = s.model === "pitman-le";
    m.pouliquen_forterre ??= { phi1_deg: 32.9, phi2_deg: 42, phi3_deg: 33.9, beta: 0.65, length_m: 0.001, depth_gradient: "titan2d" };
    const pf = m.pouliquen_forterre;
    const phase: NonNullable<NonNullable<Scenario["material"]>["two_phase"]> = m.two_phase ?? {rho_s: 2700, rho_f: 1200, viscosity: 0.1, diameter: 0.005, gravity: 9.8};
    if (pitman) m.two_phase = phase;
    const n = s.numerics!;
    const engine = currentEngine();
    const native = engine === "titan2d";
    const reference = !pitman || native; // Titan2D's own calculation, in Python or the original
    const d = s.domain!;
    const orderCaveat = pitman || (native && m.rheology !== "coulomb") ? "Titan2D has second order for single-phase Coulomb friction only."
      : m.rheology !== "coulomb" ? "Titan2D has second order for Coulomb friction only, so there is no original run to compare with."
      : native && n.order === "second" && s.flux_sources?.length ? "The original Titan2D can crash with vents in second order. Titan3D does not have this problem."
      : "";
    const dx = n.dx ?? 20;
    const preset = PRESETS.find((p) => p[2] === dx)?.[0] ?? "custom";

    const nameInput = h("input", {
      type: "text",
      id: "scName",
      value: s.name ?? "",
      maxlength: 120,
      required: true,
      "data-committed": s.name ?? "",
      "aria-describedby": "scNameError",
      oninput: (e: Event) => {
        s.name = (e.target as HTMLInputElement).value;
        nameInput.setAttribute("aria-invalid", String(!s.name?.trim()));
        nameInput.closest(".field")?.classList.toggle("invalid", !s.name?.trim());
        const error = panel.querySelector("#scNameError");
        if (error) error.textContent = s.name?.trim() ? "" : "Enter a scenario name.";
        store.saveDraft();
        refreshEstimate();
      },
    });
    if (!s.name?.trim()) nameInput.setAttribute("aria-invalid", "true");

    uploadBox = h("div", { class: "dropzone" });
    uploadBox.addEventListener("dragover", (e) => {
      e.preventDefault();
      uploadBox!.classList.add("over");
    });
    uploadBox.addEventListener("dragleave", () => uploadBox!.classList.remove("over"));
    uploadBox.addEventListener("drop", (e) => {
      e.preventDefault();
      uploadBox!.classList.remove("over");
      pendingFiles = [...(e.dataTransfer?.files ?? [])].filter((f) => /\.(tif|tiff)$/i.test(f.name));
      if (!pendingFiles.length) toast("Only .tif / .tiff files can be uploaded.");
      renderUpload();
    });
    renderUpload();

    estimateBox = h("div", { class: "foot-check", "aria-live": "polite", tabindex: -1 });

    const yamlInput = h("input", {
      type: "file",
      accept: ".yaml,.yml,text/yaml,application/x-yaml",
      class: "sr-only",
      id: "yamlFile",
      onchange: async (e: Event) => {
        const f = (e.target as HTMLInputElement).files?.[0];
        if (!f) return;
        const res = await api.importYaml(f);
        if (res.ok && res.scenario) {
          store.scenario = res.scenario;
          ventsPending = false;
          placing = null;
          keptMeasurements = null;
          engineNotice = "";
          store.selected = 0;
          runError = null;
          toast(`Loaded "${res.scenario.name}".`);
          const dem = store.dems.find((x) => x.id === res.scenario!.dem_id);
          if (dem?.status === "ready") await selectDem(dem);
          else changed(true);
        } else {
          runError = `The config has problems: ${res.errors?.map((x) => `${x.loc}: ${x.msg}`).join("; ")}`;
          render();
        }
      },
    });

    runHint = h("p", { class: "note empty:hidden", id: "run-check", role: "status" });
    runBtn = h(
      "button",
      {
        type: "button",
        class: "btn primary",
        disabled: true,
        "aria-describedby": "run-check",
        onclick: async () => {
          if (!runBtn || runBtn.disabled || submitting) return;
          submitting = true;
          runBtn.disabled = true;
          runBtn.textContent = "Submitting…";
          try {
            const created = await api.createSimulation(s);
            store.lastRun = created.id;
            location.hash = `#/run/${created.id}`;
          } catch (e) {
            submitting = false;
            runError = e instanceof ApiError ? e.message : String(e);
            render();
            refreshEstimate();
          }
        },
      },
      "Run simulation",
    );

    panel.replaceChildren(
      h(
        "div",
        { class: "panel-head" },
        h("div", { class: "flex items-center gap-2" },
          h("h1", { class: "mr-auto" }, "New simulation"),
          yamlInput,
          h("label", { for: "yamlFile", class: "btn small", title: "Load a scenario file (YAML)" }, icon("upload"), "Load", h("span", { class: "sr-only" }, " config")),
          h("button", {
            type: "button",
            class: "btn small",
            "data-focus-key": "save-config",
            title: "Save this scenario as a file (YAML)",
            onclick: async () => {
              try {
                download(await api.exportYaml(s), `${(s.name ?? "scenario").replace(/[^\w-]+/g, "_")}.yaml`);
              } catch (e) {
                toast((e as Error).message);
              }
            },
          }, icon("download"), "Save", h("span", { class: "sr-only" }, " config"))),
      ),
      h(
        "div",
        { class: "panel-body" },
        h("div", { class: "section" }, h("div", { class: "field inline-field" }, h("label", { for: "scName" }, "Name"), nameInput, h("span", { id: "scNameError", class: "error-text col-span-full" }, s.name?.trim() ? "" : "Enter a scenario name.")),
          seg("Flow model", [["single-phase", "Single-phase"], ["pitman-le", "Two-phase"]],
            s.model ?? "single-phase", (model) => {
              if (model === "pitman-le") {
                m.rheology = "coulomb";
                m.two_phase ??= phase;
                for (const src of [...(s.piles ?? []), ...(s.flux_sources ?? [])]) src.solid_fraction ??= 0.7;
                // The original engine is the tested choice for two-phase flow.
                switchSolver(!server.originalReady || engineProblems("titan2d", model).length ? "two-phase" : "two-phase-original");
                return;
              }
              switchSolver("titan2d-method");
            }, {}, true),
          originalMissing() ? h("div", { class: "alert", id: "engine-missing" },
              h("p", {}, h("strong", {}, "Not available on this server. "), `This setup uses the original Titan2D. ${originalMissing()}.`),
              h("div", { class: "flex flex-wrap items-center gap-2 mt-2" },
                h("button", { type: "button", class: "btn small", id: "use-titan3d", onclick: () => switchSolver(solverFor(s.model, "titan2d-method")) }, "Switch to Titan3D"),
                h("a", { href: "#/system" }, "How to install it"))) : null,
          pitman ? h("p", { class: "hint" }, native
            ? "Solid grains and fluid moving at their own speeds, calculated by Titan2D itself."
            : `This solver has not passed its comparison with Titan2D over the full 150 s test.${server.originalReady ? " Use the original engine when you can." : ""}`) : null,
        ),
        folds.section("terrain", "Terrain", () => {
          const dem = store.dems.find((x) => x.id === sc().dem_id && x.status === "ready");
          return dem ? `${dem.name}, ${num(dem.info?.res_m, 1)} m` : "None";
        }, ...terrainPicker()),
        folds.section("release", "Release", () => {
          const piles = sc().piles ?? [], vents = sc().flux_sources ?? [];
          const count = (n: number, one: string) => (n ? `${n} ${one}${n === 1 ? "" : "s"}` : "");
          const volume = piles.reduce((a, p) => a + pileVolume(p), 0) + vents.reduce((a, f) => a + ventVolume(f), 0);
          return `${[count(piles.length, "pile"), count(vents.length, "vent")].filter(Boolean).join(", ")}, ${sci(volume)} m³`;
        },
          (s.piles ?? []).map((_, i) => sourceCard("pile", i)),
          (s.flux_sources ?? []).map((_, i) => sourceCard("flux", i)),
          h(
            "div",
            { class: "flex flex-wrap gap-2" },
            h("button", { type: "button", class: "btn small", id: "add-pile", title: "Material released at t = 0", onclick: () => addSource("pile") }, icon("plus"), "Add pile"),
            h("button", { type: "button", class: "btn small", id: "add-vent", title: "Material added over time", disabled: pitman && native, "aria-describedby": pitman && native ? "add-vent-why" : undefined, onclick: () => addSource("flux") }, icon("plus"), "Add vent"),
          ),
          pitman && native ? h("p", { class: "hint", id: "add-vent-why" }, "Titan2D has no vents with two-phase flow.") : null,
        ),
        folds.section("domain", "Domain", () => {
          const x = sc().domain!;
          return `${num((x.west_km ?? 6) + (x.east_km ?? 16), 1)} × ${num((x.south_km ?? 14) + (x.north_km ?? 6), 1)} km`;
        },
          h("p", { class: "hint" }, "Distances from the first source. Keep the runout path inside the terrain."),
          h(
            "div",
            { class: "grid grid-cols-2 gap-3" },
            numField("West", "km", () => d.west_km ?? 6, (v) => (d.west_km = v), { min: 0.5, max: 100 }),
            numField("East", "km", () => d.east_km ?? 16, (v) => (d.east_km = v), { min: 0.5, max: 100 }),
            numField("South", "km", () => d.south_km ?? 14, (v) => (d.south_km = v), { min: 0.5, max: 100 }),
            numField("North", "km", () => d.north_km ?? 6, (v) => (d.north_km = v), { min: 0.5, max: 100 }),
          ),
          h("div", {}, h("button", { type: "button", class: "btn small", id: "fit-domain", disabled: !store.preview || store.previewFor !== s.dem_id,
            onclick: () => {
              if (store.preview && shrinkDomain(store.preview)) changed(true);
              else toast("The domain is already inside the terrain.");
            } }, "Keep inside the terrain")),
        ),
        folds.section("material", "Material", () => {
          const x = sc().material!;
          if (x.rheology === "voellmy") return `Voellmy, μ ${num(x.mu ?? 0.12, 2)}, ξ ${num(x.xi ?? 1000)}`;
          if (x.rheology === "pouliquen-forterre") return "Pouliquen–Forterre";
          const classes = x.bed_classes?.length ?? 0;
          return `Coulomb, ${classes ? `${classes} classes` : `${Number((x.phi_bed_deg ?? 24).toFixed(1))}°`} / ${Number((x.phi_int_deg ?? 34).toFixed(1))}°`;
        },
          seg(
            "Basal rheology",
            [
              ["coulomb", "Coulomb"],
              ["voellmy", "Voellmy"],
              ["pouliquen-forterre", "Pouliquen–Forterre"],
            ],
            m.rheology ?? "coulomb",
            (v) => {
              m.rheology = v;
              setAsideClasses(v === "coulomb");
              if (native && v !== "coulomb") n.order = "first";
              if (v === "pouliquen-forterre") m.stopping = "none";
              if (reference) m.earth_pressure = v === "coulomb" ? "savage-hutter" : "hydrostatic";
              changed(true);
            },
            pitman
              ? { voellmy: "Two-phase flow uses Coulomb friction with interphase drag.", "pouliquen-forterre": "Two-phase flow uses Coulomb friction with interphase drag." }
              : {},
          ),
          h(
            "div",
            { class: "grid grid-cols-2 gap-3" },
            ...(m.rheology === "pouliquen-forterre" ? [
              numField("Friction angle φ₁", "°", () => pf.phi1_deg, (v) => (pf.phi1_deg = v), { min: 1, max: 59, help: "Slow or thick flow." }),
              numField("Friction angle φ₂", "°", () => pf.phi2_deg, (v) => (pf.phi2_deg = v), { min: 1, max: 59, help: "Fast or thin flow. Larger than φ₁." }),
              numField("Friction angle φ₃", "°", () => pf.phi3_deg, (v) => (pf.phi3_deg = v), { min: 1, max: 59, help: "At rest. Between φ₁ and φ₂." }),
              numField("Froude limit β", "", () => pf.beta, (v) => (pf.beta = v), { min: 0.001, max: 10, help: "Below it, friction moves towards the value at rest." }),
              numField("Length scale L", "mm", () => Number((1000 * pf.length_m).toPrecision(12)), (v) => (pf.length_m = v / 1000), { min: 0.001, help: "About the grain size." }),
              h("div", { class: "field col-span-full" },
                h("label", { for: "depth-gradient" }, "Push of the depth gradient"),
                h("select", {
                  id: "depth-gradient",
                  "aria-describedby": "depth-gradient-help",
                  onchange: (e: Event) => {
                    pf.depth_gradient = (e.target as HTMLSelectElement).value as "titan2d" | "corrected";
                    changed(true);
                  },
                },
                  h("option", { value: "titan2d", selected: pf.depth_gradient !== "corrected" }, "Counted twice (as in Titan2D)"),
                  h("option", { value: "corrected", selected: pf.depth_gradient === "corrected", disabled: Boolean(native) },
                    native ? "Counted once (Titan3D only)" : "Counted once (corrected)"),
                ),
                h("span", { class: "help", id: "depth-gradient-help" }, pf.depth_gradient === "corrected"
                  ? "Thick flow pushes towards thinner flow once, as with the other friction laws. This differs from Titan2D."
                  : "Titan2D adds this push a second time with this friction law, so the flow spreads more."),
              ),
            ] : [
            numField("Basal friction φ_bed", "°", () => m.phi_bed_deg ?? 24, (v) => (m.phi_bed_deg = v), { min: 1, max: 59 }),
            numField("Internal friction φ_int", "°", () => m.phi_int_deg ?? 34, (v) => (m.phi_int_deg = v), { min: 1, max: 59 }),
            m.rheology === "voellmy"
              ? numField("Friction μ", "", () => m.mu ?? 0.12, (v) => (m.mu = v), { min: 0.001, max: 0.999 })
              : null,
            m.rheology === "voellmy"
              ? numField("Turbulence ξ", "m/s²", () => m.xi ?? 1000, (v) => (m.xi = v), { min: 1, max: 10000 })
              : null,
            ]),
          ),
          materialMap(pitman ? "Available for single-phase flow with Coulomb friction." : m.rheology !== "coulomb" ? "Available with Coulomb friction, as in Titan2D." : ""),
          h(
            "div",
            { class: "field" },
            h("label", { for: "ep" }, "Earth pressure"),
            h(
              "select",
              {
                id: "ep",
                disabled: Boolean(reference),
                onchange: (e: Event) => {
                  m.earth_pressure = (e.target as HTMLSelectElement).value as "hydrostatic" | "savage-hutter";
                  changed(true);
                },
              },
              h("option", { value: "savage-hutter", selected: (m.earth_pressure ?? "savage-hutter") === "savage-hutter" }, "Savage–Hutter active/passive"),
              h("option", { value: "hydrostatic", selected: m.earth_pressure === "hydrostatic" }, "Hydrostatic (k = 1)"),
            ),
            reference ? h("span", { class: "help" }, "Set by Titan2D: Savage–Hutter with Coulomb friction, hydrostatic with the others.") : null,
          ),
          h(
            "div",
            { class: "field" },
            h("label", { for: "stopping" }, "Stopping rule"),
            h(
              "select",
              {
                id: "stopping",
                "aria-describedby": "stopping-help",
                disabled: pitman || (native && m.rheology !== "coulomb"),
                onchange: (e: Event) => {
                  m.stopping = (e.target as HTMLSelectElement).value as "none" | "drag-based" | "static-friction";
                  changed(true);
                },
              },
              pitman
                ? h("option", { value: "own" }, native ? "None (single-phase flow only)" : "Built into this solver")
                : m.rheology === "pouliquen-forterre"
                ? h("option", { value: "none" }, "Drag-based (always on in Titan2D)")
                : [
                    ...(m.rheology === "voellmy"
                      ? [h("option", { value: "none", selected: m.stopping !== "static-friction" }, "Drag-based (Titan2D, always on with Voellmy)")]
                      : [h("option", { value: "none", selected: (m.stopping ?? "none") === "none" }, "None (Titan2D default)"),
                        h("option", { value: "drag-based", selected: m.stopping === "drag-based" }, "Drag-based (Titan2D option)")]),
                    h("option", { value: "static-friction", selected: m.stopping === "static-friction", disabled: Boolean(native) },
                      native ? "Static friction (Titan3D only)" : "Static friction (holds deposits at rest)"),
                  ],
            ),
            h("span", { class: "help", id: "stopping-help" }, pitman
              ? native ? "Titan2D's stopping rules do not apply to two-phase flow." : "Friction can hold the flow at rest."
              : m.rheology === "pouliquen-forterre" ? "Titan2D builds this rule into Pouliquen–Forterre friction."
              : m.stopping === "static-friction"
                ? "Material that friction can hold stays at rest, so deposits stop. This is an addition to Titan2D."
                : "Titan2D's friction is zero at rest, so deposits keep creeping. Drag-based only slows this."),
          ),
          h(
            "label",
            { class: "check" },
            h("input", {
              type: "checkbox",
              checked: m.curvature ?? true,
              disabled: Boolean(native),
              onchange: (e: Event) => {
                m.curvature = (e.target as HTMLInputElement).checked;
                changed();
              },
            }),
            "Bed-curvature term (centripetal normal stress)",
          ),
          pitman && native ? h("p", { class: "hint" }, "Fixed in Titan2D's code: solid density 2,700 kg/m³, fluid density 1,200 kg/m³, fluid viscosity 0.1 Pa s, particle diameter 5 mm.") : null,
          pitman && !native ? h("div", { class: "grid grid-cols-2 gap-3" },
            numField("Solid density", "kg/m³", () => phase.rho_s ?? 2700, v => phase.rho_s = v, { min: 1 }),
            numField("Fluid density", "kg/m³", () => phase.rho_f ?? 1200, v => phase.rho_f = v, { min: 1 }),
            numField("Fluid viscosity", "Pa s", () => phase.viscosity ?? 0.1, v => phase.viscosity = v, { min: 0.000001, digits: 4 }),
            numField("Particle diameter", "mm", () => 1000*(phase.diameter ?? 0.005), v => phase.diameter = v/1000, { min: 0.001, digits: 3 }),
            h("p", { class: "hint col-span-full" }, "Viscosity and particle size determine the drag closure."),
            h("label", { class: "check col-span-full" },
              h("input", { type: "checkbox", checked: phase.reference_length_m != null,
                onchange: (e: Event) => {
                  if ((e.target as HTMLInputElement).checked) {
                    phase.reference_length_m = 4000;
                    const pileV = (s.piles ?? []).reduce((sum, p) => sum + pileVolume(p), 0);
                    const ventV = (s.flux_sources ?? []).reduce((sum, f) => sum + ventVolume(f), 0);
                    phase.reference_height_m = Math.cbrt(pileV + ventV);
                  } else {
                    phase.reference_length_m = null;
                    phase.reference_height_m = null;
                  }
                  changed(true);
                } }),
              "Titan2D 4.2.0 comparison scaling"),
            phase.reference_length_m != null ? numField("Reference length", "m", () => phase.reference_length_m ?? 4000, v => phase.reference_length_m = v, { min: 1 }) : null,
            phase.reference_height_m != null ? numField("Reference height", "m", () => phase.reference_height_m ?? 52.238, v => phase.reference_height_m = v, { min: 0.001, digits: 4 }) : null,
            phase.reference_length_m != null ? h("p", { class: "hint col-span-full" }, "Reference diagnostics retain and report states with complex characteristics. Intended for numerical comparisons.") : null,
          ) : null,
        ),
        measurementSection(),
        folds.section("time", "Time and resolution", () => `${num(sc().t_end ?? 300)} s at ${num(sc().numerics!.dx ?? 20, 1)} m`,
          seg(
            native ? "Output raster spacing" : "Grid spacing",
            [...PRESETS.map(([k, t, v]) => [k, t, `${v} m`] as [string, string, string]), ["custom", "Custom", `${preset === "custom" ? dx + " m" : reference ? "2.5–500 m" : "10–500 m"}`]],
            preset,
            (v) => {
              const p = PRESETS.find((x) => x[0] === v);
              if (p) n.dx = p[2];
              changed(true);
            },
          ),
          numField(native ? "Output spacing Δx" : n.amr ? "Finest grid spacing Δx" : "Grid spacing Δx", "m", () => n.dx ?? 20, (v) => (n.dx = v), {
            min: reference ? 2.5 : 10,
            max: 500,
            help: native ? "Controls playback and GIS rasters. Native mesh resolution follows the cells across the smallest source, under Engine settings." : "DEMNAS pixels are ≈ 8.3 m; halving Δx costs about 8× the runtime.",
          }),
          h(
            "div",
            { class: "grid grid-cols-2 gap-3" },
            numField("Simulated time", "s", () => s.t_end ?? 300, (v) => (s.t_end = v), { min: 1, max: 86400 }),
            numField("Output every", "s", () => s.output_every ?? 2, (v) => (s.output_every = v), { min: 0.5, max: 3600 }),
          ),
        ),
        folds.section("solver", "Solver", () => {
          const jobs = sc().numerics!.n_jobs ?? (currentEngine() === "titan2d" ? undefined : server.capabilities?.cpu.default);
          return `${currentEngine() === "titan2d" ? "Original Titan2D" : "Titan3D"}${jobs ? `, ${jobs} CPU${jobs === 1 ? "" : "s"}` : ""}`;
        },
          !server.originalReady ? h("div", { class: "field" }, h("span", { class: "label" }, "Solver engine"), h("p", {}, engineLabel(engine)))
            : h("div", { class: "field" }, h("label", { for: "solver-engine" }, "Solver engine"), h("select", {
            id: "solver-engine",
            onchange: (event: Event) => {
              const selected = event.target as HTMLSelectElement;
              const engine = selected.value as SolverEngine;
              if (hasInvalidFields()) { selected.value = currentEngine(); toast("Correct invalid fields before switching engines."); return; }
              if (engine === "titan2d" && !pitman && s.flux_sources?.some(f => f.profile === "constant")) {
                ventsPending = true;
                render();
                panel.querySelector<HTMLButtonElement>("#convert-vents")?.focus();
                return;
              }
              switchSolver(solverFor(s.model, engine));
            },
          }, (Object.entries(ENGINE_NAMES) as [SolverEngine, string][])
            .map(([value, text]) => h("option", { value, selected: value === engine, disabled: value !== engine && engineProblems(value).length > 0 }, pitman && value === "titan2d-method" ? TWO_PHASE_SOLVER : text)))),
          h("div", { class: "hint empty:hidden", id: "engine-eligibility" }, engineRequirements()),
          engineNotice ? h("p", { class: "hint", role: "status" }, engineNotice) : null,
          ventsPending ? h("div", { class: "alert" },
            h("p", {}, "Original Titan2D vents always fall to zero, which halves the volume of a constant vent. Doubling the peak influx keeps the volume."),
            h("div", { class: "flex flex-wrap gap-2 mt-2" },
              h("button", { type: "button", id: "convert-vents", class: "btn small", onclick: () => convertVents(2) }, "Double influx and switch"),
              h("button", { type: "button", class: "btn small", onclick: () => convertVents(1) }, "Keep influx and switch"),
              h("button", { type: "button", class: "btn small", onclick: () => { ventsPending = false; render(); panel.querySelector<HTMLSelectElement>("#solver-engine")?.focus(); } }, "Keep current engine"))) : null,
          cpuField(Boolean(native), pitman && !native),
          reference ? h("div", { class: "grid grid-cols-2 gap-3" },
            h("div", { class: "field col-span-full" },
              orderCaveat ? h("label", { for: "order" }, "Order of accuracy") : withInfo(h("label", { for: "order" }, "Order of accuracy"), "order-help", "Order of accuracy"),
              h("select", {
                id: "order",
                "aria-describedby": "order-help",
                disabled: pitman || (native && m.rheology !== "coulomb"),
                onchange: (e: Event) => {
                  n.order = (e.target as HTMLSelectElement).value as "first" | "second";
                  changed(true);
                },
              },
                h("option", { value: "first", selected: n.order !== "second" }, "First (Titan2D default)"),
                h("option", { value: "second", selected: n.order === "second" }, "Second"),
              ),
              orderCaveat ? h("span", { class: "help", id: "order-help" }, orderCaveat) : helpText("order-help", "Second order smears the flow less. Each step takes longer."),
            ),
            numField("Length scale", "m", () => n.length_scale_m ?? 4000, v => n.length_scale_m = v, { min: 1, help: n.height_scale_m == null ? "The height scale follows from the released volume." : undefined }),
            n.height_scale_m != null ? numField("Height scale", "m", () => n.height_scale_m!, v => n.height_scale_m = v, { min: 0.001 }) : null,
            native ? numField("Cells across the smallest source", "cells", () => n.cells_across_axis ?? 16, v => n.cells_across_axis = v, { min: 4, max: 128, step: 1 }) : null,
            
          ) : null,
          native ? h("p", { class: "hint" }, "Uses Titan2D's own adaptive mesh. Titan2D trims the outer region; keep sources inside it.") : h("label", { class: "check" },
            h("input", {
              id: "amr-enabled",
              type: "checkbox",
              checked: n.amr ?? false,
              onchange: (e: Event) => {
                n.amr = (e.target as HTMLInputElement).checked;
                if (n.amr && reference) n.backend = "numba";
                changed(true);
                panel.querySelector<HTMLInputElement>("#amr-enabled")?.focus({ preventScroll: true });
              },
            }),
            reference ? "Titan2D's adaptive mesh" : "Adaptive mesh refinement (experimental)",
          ),
          n.amr ? h("p", { class: "sub" },
            reference
              ? `Uses ${dx} m cells at the flow's edges and much larger cells away from the flow, as the original does. In the Colima tests this was closer to the original than a uniform grid at 5 m, but not at 10 m. Outputs use a ${dx} m raster. Runtime and memory estimates describe the uniform grid.`
              : `Cells adapt between ${dx} and ${2 * dx} m. Outputs use a ${dx} m raster; coarse cells contain less flow detail. Runtime and memory estimates describe the uniform solver.`,
          ) : null,
          h(
            "details",
            { class: "more numerics" },
            h("summary", { "data-focus-key": "numerics" }, "Numerics"),
            h(
              "div",
              {},
              reference ? h("p", { class: "hint" }, "Precision: float64. The length and height scales set the dry threshold.") : seg(
                "Precision",
                [
                  ["float64", "float64", "reference"],
                  ["float32", "float32", "≈ 2× faster"],
                ],
                (n.precision ?? "float64") as "float64" | "float32",
                (v) => {
                  n.precision = v;
                  changed(true);
                },
              ),
              native ? null : reference && n.amr ? h("p", { class: "hint" }, "Kernels: Numba. The adaptive mesh has no NumPy version.") : seg(
                "Kernels",
                [
                  ["numba", "Numba", "compiled"],
                  ["numpy", "NumPy", "reference"],
                ],
                (n.backend ?? "numba") as "numba" | "numpy",
                (v) => {
                  n.backend = v;
                  changed(true);
                },
              ),
              reference ? null : numField("Courant number", "", () => n.cfl ?? 0.4, (v) => (n.cfl = v), { min: 0.05, max: 0.9 }),
              n.amr && !reference ? h("div", {},
                numField("Relative gradient trigger", "", () => n.amr_gradient ?? 0.05, (v) => (n.amr_gradient = v), {
                  min: 0.001, max: 1, help: "Smaller values refine more regions; fronts and vent footprints also trigger refinement.",
                }),
                numField("Refinement buffer", "parent cells", () => n.amr_buffer ?? 2, (v) => (n.amr_buffer = v), { min: 1, max: 8, step: 1 }),
                numField("Regrid every", "steps", () => n.amr_regrid_every ?? 4, (v) => (n.amr_regrid_every = v), { min: 1, max: 32, step: 1 }),
                numField("Coarsen after", "quiet updates", () => n.amr_coarsen_delay ?? 3, (v) => (n.amr_coarsen_delay = v), { min: 1, max: 16, step: 1 }),
              ) : null,
            ),
          ),
        ),
      ),
      h(
        "div",
        { class: "panel-foot" },
        runError ? h("div", { class: "alert", role: "alert", id: "run-error" }, h("strong", {}, "Cannot run: "), runError) : null,
        estimateBox,
        runHint, runBtn,
      ),
    );
    if (openDetails) panel.querySelector("details.numerics")?.setAttribute("open", "");
    for (const item of invalid) {
      const input = panel.querySelector<HTMLInputElement>(`#${CSS.escape(item.id)}`);
      if (!input || input.dataset.committed !== item.committed) continue;
      input.value = item.value;
      input.setAttribute("aria-invalid", "true");
      const field = input.closest(".field");
      field?.classList.add("invalid");
      const error = field?.querySelector(".error-text");
      if (error) error.textContent = item.error;
    }
    if (focusKey) {
      const element = panel.querySelector<HTMLElement>(`#${CSS.escape(focusKey)}, [data-focus-key="${CSS.escape(focusKey)}"]`);
      element?.focus({ preventScroll: true });
    }
    for (const input of panel.querySelectorAll('[aria-invalid="true"]')) input.closest("details")?.setAttribute("open", "");
    renderEstimate();
  }

  // ----------------------------------------------------------------- init
  (async () => {
    try {
      const [dems, def] = await Promise.all([api.listDems(), api.defaultScenario()]);
      if (disposed) return;
      store.dems = dems;
      store.scenario ??= store.loadDraft(def);
      let dem = dems.find((x) => x.id === sc().dem_id && x.status === "ready") ?? dems.find((x) => x.status === "ready");
      render();
      if (!dem) {
        const stitching = () => store.dems.some((x) => x.status === "processing");
        if (stitching())
          stage.showMessage("loading", "Stitching terrain…", "Your uploaded tiles are being stitched. The terrain appears here when it is ready.");
        while (!disposed && !dem && stitching()) {
          await new Promise((r) => setTimeout(r, 2000));
          store.dems = await api.listDems();
          dem = store.dems.find((x) => x.status === "ready");
        }
        if (disposed) return;
        if (!dem) {
          render();
          stage.showMessage("empty", "No terrain yet", "Upload GeoTIFF tiles under Terrain to begin.");
          return;
        }
      }
      await selectDem(dem);
    } catch (e) {
      if (!disposed)
        stage.showMessage("error", "Setup could not be loaded", `${(e as Error).message}. ${server.up ? "Reload the page to try again." : `Start it with "titan3d serve". This page continues by itself.`}`);
    }
  })();

  stage.scene.setVex(1);
  stage.setView("plan");
  stage.setColourbar(null);
  stage.setBadges([]);
  stage.onSurfaceChange = () => refreshStage();
  stage.onPick((p) => {
    const crs = store.preview?.meta.crs;
    if (!crs || !store.scenario || !store.preview?.valid[p.k]) return;
    const [lon, lat] = toLonLat(crs, p.x, p.y);
    const at = { lon: Number(lon.toFixed(6)), lat: Number(lat.toFixed(6)) };
    if (placing) {
      if (placing.kind === "point") Object.assign(placing.item, at);
      else {
        placing.item[placing.end] = at;
        if (placing.end === "a") placing.end = "b";
      }
      changed(true);
      return;
    }
    const np = sc().piles?.length ?? 0;
    const target = store.selected < np ? sc().piles![store.selected] : sc().flux_sources?.[store.selected - np];
    if (!target) return;
    Object.assign(target, at);
    changed(true);
  });

  let wasUp = server.up;
  let known = server.capabilities;
  const offServer = server.on(() => {
    if (!store.scenario) return;
    if (server.capabilities !== known) {
      known = server.capabilities;
      render();
      refreshEstimate();
    }
    if (server.up === wasUp) return;
    wasUp = server.up;
    if (server.up) refreshEstimate();
    else updateRunControl();
  });
  void server.readCapabilities();

  return () => {
    disposed = true;
    offServer();
    demLoad?.abort();
    stage.onPick(undefined);
    stage.setProbe(undefined);
  };
}
