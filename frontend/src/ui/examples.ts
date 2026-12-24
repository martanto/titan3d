import { server } from "../app/server";
import { api, type Dem, type Scenario } from "../api/client";
import { store, ENGINE_NAMES, TWO_PHASE_SOLVER } from "../app/store";
import { h } from "./dom";

const REV = "b86f17412fe4dd180c2125eabd85bf6554328a79";
const ROOT = `https://github.com/TITAN2D/titan2d/blob/${REV}/share/titan2d_examples`;
const DEM = `https://raw.githubusercontent.com/TITAN2D/titan2d/${REV}/share/titan2d_examples/dem/colimafinemini.geotiff`;
const TWO_PHASE_ROOT = "https://github.com/TITAN2D/titan2d/blob/v4.2.0/share/titan2d_examples";
const TWO_PHASE_SOURCE = "https://github.com/TITAN2D/titan2d/archive/refs/tags/v4.2.0.zip";

/** The upstream cylindrical release, calculated with the Titan2D method. */
function colima(demId: string, voellmy: boolean): Scenario {
  return {
    schema_version: 1, model: "single-phase", name: `Colima · Titan2D method${voellmy ? " · Voellmy" : ""}`, dem_id: demId,
    piles: [{ lon: -103.61857604070536, lat: 19.511146722180904, height: 30, radius: 55, orientation_deg: 0, shape: "cylinder", speed: 0, direction_deg: 0 }],
    flux_sources: [],
    domain: { center_lon: null, center_lat: null, west_km: 3.456, east_km: 1.044, south_km: 3.470, north_km: 1.030 },
    material: { rheology: voellmy ? "voellmy" : "coulomb", phi_bed_deg: 27, phi_int_deg: 37,
      mu: 0.35, xi: 120, earth_pressure: voellmy ? "hydrostatic" : "savage-hutter", curvature: true, stopping: "none" },
    numerics: { engine: "titan2d-method", dx: 5, cfl: 0.4, backend: "numba", precision: "float64", h_dry: 0.001,
      amr: false, amr_gradient: 0.05, amr_buffer: 2, amr_regrid_every: 4, amr_coarsen_delay: 3,
      length_scale_m: 4000, height_scale_m: null, order: "first", cells_across_axis: 16 },
    t_end: 150, output_every: 1,
  };
}

/** Elevation bands with the angles of Titan2D's own material map example. */
function withMaterialMap(s: Scenario): Scenario {
  s.name = s.name!.replace("Colima", "Colima · material map");
  s.material!.bed_classes = [
    { code: 1, name: "Upper cone", phi_bed_deg: 27 },
    { code: 2, name: "Middle slope", phi_bed_deg: 35 },
    { code: 3, name: "Lower slope", phi_bed_deg: 20 },
  ];
  s.numerics!.dx = 10;
  s.t_end = 60;
  return s;
}

function colimaNative(demId: string, voellmy: boolean): Scenario {
  const s = colima(demId, voellmy);
  s.name = `Colima · Original Titan2D 4.2.0${voellmy ? " · Voellmy" : ""}`;
  s.numerics!.engine = "titan2d";
  return s;
}

function colimaPitman(demId: string, native: boolean): Scenario {
  const s = colima(demId, false);
  s.name = native ? "Colima · Two-phase · Original Titan2D 4.2.0" : "Colima · Pitman–Le example";
  s.model = "pitman-le";
  s.piles = [{ lon: -103.61857604070536, lat: 19.511146722180904, height: 30, radius: 55, orientation_deg: 0, shape: "paraboloid", speed: 0, direction_deg: 0, solid_fraction: 0.7 }];
  s.domain = { west_km: 15.636, east_km: 3.044, south_km: 15.690, north_km: 3.030 };
  s.material!.two_phase = { rho_s: 2700, rho_f: 1200, viscosity: 0.1, diameter: 0.005,
    gravity: 9.8, reference_length_m: 4000, reference_height_m: Math.cbrt(Math.PI*55**2*30/2) };
  s.numerics!.dx = 20;
  if (native) {
    s.material!.two_phase = { rho_s: 2700, rho_f: 1200, viscosity: 0.1, diameter: 0.005, gravity: 9.8, reference_length_m: null, reference_height_m: null };
    s.numerics!.engine = "titan2d";
  } else s.numerics!.amr = true;
  return s;
}

export function mountExamples(root: HTMLElement): () => void {
  let disposed = false;
  const status = h("p", { class: "note example-status", id: "colimaStatus", role: "status", "aria-live": "polite", "aria-atomic": "true" }, "Choose the Colima DEM, then open the example in Setup.");
  const file = h("input", { type: "file", accept: ".tif,.tiff,.geotiff", id: "colimaFile", "aria-describedby": "colimaStatus" });
  const model = h("select", { id: "colimaModel" }, h("option", { value: "coulomb" }, "Coulomb"), h("option", { value: "map" }, "Coulomb with a material map"), h("option", { value: "voellmy" }, "Voellmy–Salm"), h("option", { value: "pitman-le" }, "Pitman–Le"));
  const engine = h("select", { id: "colimaEngine" }, Object.entries(ENGINE_NAMES).map(([value, text]) => h("option", { value }, text)));
  const engineHint = h("p", { class: "note" });
  const engineText = h("p", { id: "colimaEngineName" });
  const engineField = h("div", { class: "field" });
  const terrainLink = h("a", { class: "btn example-download", href: DEM, target: "_blank", rel: "noopener" }, "Download upstream GeoTIFF");
  const terrainHelp = h("p", { class: "note" }, "Save the linked GeoTIFF locally, then select it below.");
  const terrain = h("select", { id: "colimaTerrain" });
  const fileField = h("div", { class: "field" }, h("label", { for: "colimaFile" }, "Colima GeoTIFF"), file);
  const downloadBox = h("div", { class: "grid gap-2" }, terrainHelp, terrainLink, fileField);
  const terrainNote = h("p", { class: "note" }, "Registered terrains are matched by CRS, extent and pixel size. Confirm that the elevations are from the upstream dataset.");
  const mapNote = h("p", { class: "hint", hidden: true }, h("strong", {}, "Made-up material map. "), "Its classes are elevation bands, not geology, and the angles are not calibrated. Use it to learn the feature, not to assess hazard.");
  const isMap = () => model.value === "map";
  const downloads = () => terrain.value === "example";
  const isPitman = () => model.value === "pitman-le";
  const isNative = () => engine.value === "titan2d";
  const open = h("button", { type: "button", class: "btn primary" }, "Upload DEM and open in Setup");
  function matches(dem: Dem): boolean {
    const info = dem.info;
    const bounds = isPitman() ? [629320, 2142280, 648000, 2161000] : [641500, 2154500, 646000, 2159000];
    const codes = Object.keys(info?.material?.shares ?? {}).join();
    return dem.status === "ready" && (!isMap() || codes === "1,2,3") && Boolean(info && info.crs === "EPSG:32613" &&
      info.shape[0] === (isPitman() ? 936 : 900) && info.shape[1] === (isPitman() ? 934 : 900) &&
      info.res_m === (isPitman() ? 20 : 5) && info.bounds.every((value, i) => Math.abs(value - bounds[i]) < 0.001));
  }
  function openLabel(): string {
    return downloads() ? "Download and open in Setup" : terrain.value === "upload" ? "Upload DEM and open in Setup" : "Open in Setup";
  }
  function updateTerrainControls(): void {
    const existing = terrain.value !== "upload";
    downloadBox.hidden = existing;
    terrainNote.hidden = !existing || downloads();
    open.textContent = openLabel();
    delete status.dataset.state;
    status.textContent = downloads() ? "The server downloads the Colima terrain and material map from GitHub (2 MB)." : existing ? "Ready to use the registered terrain." : file.files?.length ? "Terrain selected. Open the example in Setup." : isPitman() ? "Choose the converted colimacoarse DEM." : "Choose the Colima GeoTIFF.";
  }
  function updateTerrainOptions(preferred?: string): void {
    const eligible = store.dems.filter(matches);
    terrain.replaceChildren(...eligible.map(dem => h("option", { value: dem.id }, dem.name)), ...(isPitman() || eligible.some(dem => dem.info?.material?.filename === "colima-material.tif") ? [] : [h("option", { value: "example" }, "Download the Colima example")]),
      ...(isMap() ? [] : [h("option", { value: "upload" }, "Upload a GeoTIFF")]));
    if (preferred && [...terrain.options].some(option => option.value === preferred)) terrain.value = preferred;
    else terrain.value = eligible[0]?.id ?? (isPitman() ? "upload" : "example");
    updateTerrainControls();
  }
  terrain.addEventListener("change", updateTerrainControls);
  open.addEventListener("click", async () => {
    const existing = store.dems.find(dem => dem.id === terrain.value && matches(dem));
    const selected = file.files?.[0];
    if (!existing && !selected && !downloads()) { status.dataset.state = "error"; file.setAttribute("aria-invalid", "true"); status.textContent = isPitman() ? "Select the converted colimacoarse GeoTIFF first." : "Select the downloaded colimafinemini GeoTIFF first."; file.focus(); return; }
    const voellmy = model.value === "voellmy";
    const pitman = isPitman();
    const native = isNative();
    status.dataset.state = "loading";
    file.removeAttribute("aria-invalid");
    open.disabled = true;
    file.disabled = true;
    model.disabled = true;
    engine.disabled = true;
    terrain.disabled = true;
    open.textContent = "Preparing example…";
    try {
      let dem = existing;
      if (!dem && downloads()) {
        status.textContent = "Downloading and preparing the Colima terrain…";
        dem = await api.addColima();
        store.dems = await api.listDems();
      } else if (!dem && selected) {
        status.textContent = "Uploading Colima terrain…";
        dem = await api.uploadDem([selected], pitman ? "Colima coarse · Titan2D two-phase" : "Colima · Titan2D example", (loaded, total) => {
          if (!disposed) status.textContent = `Uploading Colima terrain… ${Math.round(100 * loaded / total)} %`;
        });
        while (!disposed && dem.status === "processing") {
          status.textContent = "Preparing Colima terrain…";
          await new Promise((resolve) => setTimeout(resolve, 1000));
          if (!disposed) dem = await api.getDem(dem.id);
        }
      }
      if (disposed) return;
      if (!dem || dem.status !== "ready") throw new Error(dem?.error || "DEM preparation failed. Check the GeoTIFF and retry.");
      if (!matches(dem)) throw new Error(pitman ? "Select the original 934 × 936 colimacoarse grid in EPSG:32613, with 20 m pixels." : "Select the original 900 × 900 colimafinemini grid in EPSG:32613, with 5 m pixels.");
      store.scenario = pitman ? colimaPitman(dem.id, native) : native ? colimaNative(dem.id, voellmy) : colima(dem.id, voellmy);
      if (isMap()) withMaterialMap(store.scenario);
      store.selected = 0;
      store.saveDraft();
      location.hash = "#/setup";
    } catch (error) {
      if (!disposed) { status.dataset.state = "error"; status.textContent = `Could not load the example: ${(error as Error).message}`; }
    } finally {
      if (!disposed) { open.disabled = false; file.disabled = false; model.disabled = false; engine.disabled = false; terrain.disabled = false; open.textContent = openLabel(); }
    }
  });
  file.addEventListener("change", () => {
    file.removeAttribute("aria-invalid");
    updateTerrainControls();
  });
  const link = (text: string, href: string) => h("a", { href, target: "_blank", rel: "noopener" }, text);
  const rows = [
    ["Terrain", "colimafinemini · 900 × 900 cells · 5 m pixels"],
    ["Coordinates", "WGS 84 / UTM zone 13N (EPSG:32613)"],
    ["Release centre", "644 956 m E, 2 157 970 m N"],
    ["Release", "Cylinder · 30 m high · 55 m radius · initially at rest"],
    ["Coulomb friction", "Basal 27° · internal 37°"],
    ["Voellmy–Salm", "μ = 0.35 · ξ = 120 m/s²"],
    ["Reference length", "4,000 m · automatic height scale"],
    ["Titan3D grid / time", "5 m uniform · 150 s · output every 1 s"],
  ];
  const twoPhaseRows = [
    ["Terrain", "colimacoarse · 934 × 936 cells · 20 m pixels"],
    ["Coordinates", "WGS 84 / UTM zone 13N (EPSG:32613)"],
    ["Release centre", "644 956 m E, 2 157 970 m N"],
    ["Release", "Paraboloid · 30 m peak · 55 m radius"],
    ["Composition", "70% solid · 30% fluid"],
    ["Friction", "Basal 27° · internal 37°"],
    ["Titan3D grid / time", "20 m finest · 150 s · output every 1 s"],
  ];
  const nativeRows = [...rows.slice(0, -1), ["Native mesh", "Multilevel AMR · 16 cells across pile axis"], ["Output raster / time", "5 m · 150 s · output every 1 s"]];
  const nativeTwoPhaseRows = [...twoPhaseRows.slice(0, -1), ["Native mesh", "Multilevel AMR · 16 cells across pile axis"], ["Output raster / time", "20 m · 150 s · output every 1 s"]];
  const mapRows = [...rows.slice(0, 4),
    ["Material map", "Made up: 1 above 2,900 m, 2 from 2,500 to 2,900 m, 3 below"],
    ["Basal friction", "27° · 35° · 20° for classes 1, 2 and 3"],
    ["Internal friction", "37°"],
    ["Grid / time", "10 m · 60 s · output every 1 s"]];
  const paramRows = h("dl", { class: "example-parameters" }, rows.map(([label, value]) => h("div", {}, h("dt", {}, label), h("dd", {}, value))));
  const adaptation = h("div", {});
  let lastModel = model.value;
  let singlePhaseEngine = "titan2d-method";
  let twoPhaseEngine = "titan2d";
  function updateModel(): void {
    const wet = isPitman();
    const ready = server.originalReady;
    const label = wet ? TWO_PHASE_SOLVER : ENGINE_NAMES["titan2d-method"];
    const choice = engine.parentElement === engineField;
    if (ready && !choice) engineField.replaceChildren(h("label", { for: "colimaEngine" }, "Solver engine"), engine, engineHint);
    else if (!ready && (choice || !engineField.childElementCount)) engineField.replaceChildren(h("span", { class: "label" }, "Solver engine"), engineText, engineHint);
    engineText.textContent = label;
    engine.options[0].textContent = label;
    engine.value = ready ? (wet ? twoPhaseEngine : singlePhaseEngine) : "titan2d-method";
    engineHint.textContent = wet && !isNative() ? "This solver has not passed its comparison with Titan2D over the full 150 s test." : "";
    const native = isNative();
    if (model.value !== lastModel) {
      const switched = wet !== (lastModel === "pitman-le");
      if (switched) {
        file.value = "";
        file.removeAttribute("aria-invalid");
      }
      lastModel = model.value;
      updateTerrainOptions(switched ? undefined : terrain.value);
    }
    mapNote.hidden = !isMap();
    terrainLink.href = wet ? TWO_PHASE_SOURCE : DEM;
    terrainLink.textContent = wet ? "Download original Titan2D source and GRASS terrain" : "Download upstream GeoTIFF";
    terrainHelp.replaceChildren(wet ? "Convert the colimacoarse GRASS dataset using the project’s tests/pitman_le_terrain.py converter. Select the resulting GeoTIFF." : "Save the linked GeoTIFF locally, then select it below.");
    paramRows.replaceChildren(...(wet ? (native ? nativeTwoPhaseRows : twoPhaseRows) : isMap() ? mapRows : native ? nativeRows : rows).map(([label,value]) => h("div", {}, h("dt", {}, label), h("dd", {}, value))));
    if (wet && native) adaptation.replaceChildren(h("p", {}, "Runs the official Titan2D 4.2.0 binary with its own two-phase model and adaptive mesh. Saved states are mapped to a 20 m output raster."));
    else if (wet) adaptation.replaceChildren(h("p", {}, "Uses the original two-phase pile geometry, concentration, friction, terrain and Titan2D reference scales. The shared 150 s interval supports numerical comparison. The original model can enter a regime with complex characteristics, which is recorded in diagnostics."));
    else if (isMap()) adaptation.replaceChildren(h("p", {}, "Adds a material map to the Colima case, so each surface class has its own bed friction. The angles come from Titan2D's own material map example, a small laboratory ramp. In tests, both engines gave similar results: runout 1,829 m with the Titan2D method and 1,865 m with the original."));
    else if (native) adaptation.replaceChildren(h("p", {}, "Runs the official Titan2D 4.2.0 binary with the original Colima material, cylinder and adaptive mesh settings. Saved adaptive states are mapped to a 5 m output raster."));
    else adaptation.replaceChildren(h("p", {}, "Uses the 30 m cylinder, full Colima DEM, original friction angles and reference scales. Titan2D's first-order method runs on a uniform 5 m grid for 150 s. Original Titan2D uses multilevel AMR; the comparison measures the remaining discretization differences."));
  }
  model.addEventListener("change", updateModel);
  engine.addEventListener("change", () => { if (isPitman()) twoPhaseEngine = engine.value; else singlePhaseEngine = engine.value; updateModel(); });
  root.replaceChildren(
    h("div", { class: "sys-head" }, h("div", {}, h("h1", {}, "Examples"), h("p", { class: "text-muted" }, "Explore a published Titan2D setup using real terrain and traceable parameters."))),
    h("article", { class: "colima-example" },
      h("header", { class: "example-intro" }, h("h2", {}, "Colima volcano"),
      h("p", {}, "Choose a published Colima model, prepare its matching terrain, and review the scenario before running."),
      ),
      h("section", { class: "example-load", "aria-labelledby": "colimaLoadHeading" }, h("h3", { id: "colimaLoadHeading" }, "Load the example"),
        h("div", { class: "field" }, h("label", { for: "colimaModel" }, "Material model"), model),
        engineField,
        mapNote,
        h("div", { class: "field" }, h("label", { for: "colimaTerrain" }, "Terrain"), terrain),
        terrainNote, downloadBox,
        h("p", { class: "example-consequence" }, "Opening the example replaces your current Setup draft. A terrain entry is created only for a new upload or download. No simulation starts automatically."), open, status),
      h("div", { class: "example-reference" },
      h("section", { class: "section" }, h("h3", {}, "Terrain and parameters"),
        paramRows),
      h("section", { class: "section" }, h("h3", {}, "How this example is adapted"),
        adaptation),
      h("section", { class: "section example-sources" }, h("h3", {}, "Upstream sources"),
        h("div", {}, link("Titan2D on GitHub", "https://github.com/TITAN2D/titan2d/"), link("View Coulomb input.py", `${ROOT}/colimafinemini/Coulomb_GeoTIFF/input.py`), link("View Voellmy input.py", `${ROOT}/colimafinemini/Voellmy_Salm/input.py`), link("View Pitman–Le input.py", `${TWO_PHASE_ROOT}/colimafinemini/TwoPhases_Pitman_Le/input.py`)),
        h("p", { class: "note" }, `Source: TITAN2D/titan2d, revision ${REV.slice(0, 12)} and v4.2.0. Terrain remains a local dataset.`)))),
  );
  updateModel();
  updateTerrainOptions();
  const offServer = server.on(() => { if (!open.disabled) updateModel(); });
  void server.readCapabilities();
  void api.listDems().then(dems => {
    if (disposed) return;
    store.dems = dems;
    updateTerrainOptions(file.files?.length ? "upload" : undefined);
  }).catch(error => { if (!disposed) status.textContent = `Could not list saved terrain: ${(error as Error).message}`; });
  return () => { disposed = true; offServer(); };
}
