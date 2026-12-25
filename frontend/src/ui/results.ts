import { notation } from "./notation";
// Results view: opens on the briefing figure (plan view, maximum-depth envelope)
// with playback, readouts, charts, downloads, provenance and presenter mode.
import { api, type Artifact, type Material, type Simulation } from "../api/client";
import { engineName } from "../app/store";
import { depthTable, loadResult, type Result } from "../data/bundle";
import { toLonLat } from "../geo/utm";
import type { FlowMode } from "../scene/ramps";
import { RAMP_CITATION, RAMP_NAME, phaseMode, depthMode } from "../scene/ramps";
import { TimeChart } from "./chart";
import { Folds } from "./section";
import { h, icon, svg, ICON, toast } from "./dom";
import { dateTime, duration, lonLat, num, sci } from "./format";
import { editAsNew, runAgain, startLahar } from "./run-actions";
import type { Stage } from "./stage";
import { bedFriction, surfaceNote, inFootprint } from "./terrain";

const WET = 0.1;
const folds = new Folds(["flow", "series", "gauges"]);

const ARTIFACTS: [Artifact, string, string][] = [
  ["max_depth.tif", "Maximum depth", "GeoTIFF, full resolution"],
  ["max_speed.tif", "Maximum speed", "GeoTIFF, full resolution"],
  ["max_solid_depth.tif", "Maximum solid equivalent depth", "GeoTIFF, full resolution"],
  ["max_fluid_depth.tif", "Maximum fluid equivalent depth", "GeoTIFF, full resolution"],
  ["max_solid_speed.tif", "Maximum solid speed", "GeoTIFF, full resolution"],
  ["max_fluid_speed.tif", "Maximum fluid speed", "GeoTIFF, full resolution"],
  ["final_solid_fraction.tif", "Final solid concentration", "GeoTIFF, percent"],
  ["inundation.geojson", "Inundation outline", "GeoJSON, WGS 84"],
  ["inundation.kml", "Inundation outline", "KML for Google Earth"],
  ["measurements.csv", "Measurements over time", "CSV"],
  ["scenario.yaml", "Scenario configuration", "YAML, reloadable"],
  ["summary.json", "Run summary", "JSON"],
  ["run.log", "Solver log", "text"],
  ["native.log", "Original Titan2D log", "text"],
  ["native-input.py", "Original Titan2D input", "Python 2 script"],
  ["native-manifest.json", "Native runtime provenance", "JSON"],
];
const QUANTITY: Record<FlowMode, string> = {
  max: "Maximum total depth", depth: "Total depth", speed: "Mixture speed",
  solid_depth: "Solid equivalent depth", fluid_depth: "Fluid equivalent depth",
  solid_speed: "Solid speed", fluid_speed: "Fluid speed", solid_fraction: "Solid volume fraction",
};

export function mountResults(stage: Stage, panel: HTMLElement, job: Simulation): () => void {
  let disposed = false;
  let result: Result | null = null;
  const pitman = job.scenario.model === "pitman-le";
  const original = job.scenario.numerics?.engine === "titan2d";
  const pf = !pitman && job.scenario.material?.rheology === "pouliquen-forterre" ? job.scenario.material.pouliquen_forterre : null;
  const method = !pitman && job.scenario.numerics?.engine === "titan2d-method";
  let mode: FlowMode = "max";
  let t = 0;
  let playing = false;
  let rate = 10;
  let boost = 1;
  let vex = 1;
  let detail = 640;
  let presenter = false;
  const app = document.getElementById("app")!;
  const ctrl = new AbortController();
  const frontCache = new Map<number, { L: number; z: number }>();
  // envelope without the release area, for the scale and readouts: the t = 0 pile is
  // not flow depth. The map shows it unless the user hides the release area.
  let envQ: Uint8Array = new Uint8Array(0);
  let envMax = 0;
  let releaseMax = 0; // maximum depth inside the release area
  let showRelease = localStorage.getItem("titan3d.release") !== "hidden";
  const releaseToggle = h("label", { class: "check", hidden: true },
    h("input", {
      type: "checkbox",
      checked: showRelease,
      onchange: (e: Event) => {
        showRelease = (e.target as HTMLInputElement).checked;
        localStorage.setItem("titan3d.release", showRelease ? "shown" : "hidden");
        if (result) stage.scene.setEnvelope(showRelease ? result.hmaxQ : envQ, envMax);
        update();
      },
    }),
    "Release area",
  );
  let depthMax = 0; // colour scale for depth playback: flow outside the release area

  function maskRelease(r: Result): void {
    const m = r.meta;
    const tab = depthTable(m.hmax);
    envQ = r.hmaxQ.slice();
    envMax = 0;
    releaseMax = 0;
    const piles = m.sources.filter((s) => s.kind === "pile");
    for (let j = 0; j < m.ny; j++) {
      const y = m.y0 + j * m.dx;
      for (let i = 0; i < m.nx; i++) {
        const x = m.x0 + i * m.dx;
        const k = j * m.nx + i;
        if (piles.some((p) => inFootprint(p, x - p.x, y - p.y))) {
          releaseMax = Math.max(releaseMax, tab[envQ[k]]);
          envQ[k] = 0;
        } else if (tab[envQ[k]] > envMax) envMax = tab[envQ[k]];
      }
    }
    // largest depth outside the release footprint over all frames (one pass over the bytes)
    const n = m.nx * m.ny;
    const outside = new Uint8Array(n);
    for (let k = 0; k < n; k++) outside[k] = envQ[k] > 0 || r.hmaxQ[k] === 0 ? 1 : 0;
    let qmax = 0;
    for (let f = 0; f < m.nframes; f++) {
      const o = f * n;
      for (let k = 0; k < n; k++) if (outside[k] && r.depthQ[o + k] > qmax) qmax = r.depthQ[o + k];
    }
    depthMax = Math.max(tab[qmax], 0.1);
  }

  const charts = {
    runout: new TimeChart({ title: "Runout", unit: "m", onSeek: (v) => seek(v) }),
    umax: new TimeChart({ title: "Maximum speed", unit: "m/s", digits: 1, onSeek: (v) => seek(v) }),
    area: new TimeChart({ title: "Inundated area", unit: "km²", digits: 2, onSeek: (v) => seek(v) }),
    rate: new TimeChart({ title: "Discharge", unit: "m³/s", onSeek: (v) => seek(v) }),
    pointDepth: new TimeChart({ title: "Depth at the point", unit: "m", digits: 2, onSeek: (v) => seek(v) }),
    pointSpeed: new TimeChart({ title: "Speed at the point", unit: "m/s", digits: 1, onSeek: (v) => seek(v) }),
  };
  let shown = 0; // measurement in the charts: index into [...planes, ...points]

  function chartMeasurement(): void {
    const m = result?.meta.measurements;
    if (!m) return;
    const line = m.planes[shown];
    const point = m.points[shown - m.planes.length];
    charts.rate.root.hidden = !line;
    charts.pointDepth.root.hidden = charts.pointSpeed.root.hidden = !point;
    if (line) charts.rate.setData(m.t, line.rate_m3_s, tEnd());
    if (point) {
      charts.pointDepth.setData(m.t, point.depth_m, tEnd());
      charts.pointSpeed.setData(m.t, point.speed_m_s, tEnd());
    }
    for (const c of [charts.rate, charts.pointDepth, charts.pointSpeed]) c.setCursor(mode === "max" ? null : t);
    stage.scene.setMarkers(sourceMarkers(result!), undefined, resultGauges(result!));
  }

  const sourceMarkers = (r: Result) => r.meta.sources.map((s) => ({ kind: s.kind, x: s.x, y: s.y, radius: s.radius, radiusMinor: s.radius_minor, orientation: s.orientation_deg, pin: false }));
  const resultGauges = (r: Result) => {
    const m = r.meta.measurements;
    return [...(m?.planes ?? []).map((l) => [l.a, l.b]), ...(m?.points ?? []).map((p) => [[p.x, p.y] as [number, number]])]
      .map((points, i) => ({ points, selected: i === shown }));
  };

  function measurementSection(): HTMLElement | null {
    const m = result?.meta.measurements;
    if (!m || !(m.planes.length + m.points.length)) return null;
    const names = [...m.planes, ...m.points].map((x) => x.name);
    return folds.section("gauges", "Measurements", null,
      m.planes.length ? h("div", { class: "overflow-x-auto" }, h("table", { class: "measure-table" },
        h("thead", {}, h("tr", {}, h("th", { scope: "col" }, "Discharge line"), h("th", { scope: "col" }, "Volume crossed"), h("th", { scope: "col" }, "Peak rate"))),
        h("tbody", {}, m.planes.map((l) => h("tr", {}, h("th", { scope: "row" }, l.name), h("td", {}, `${sci(l.total_m3)} m³`), h("td", {}, `${num(l.peak_rate_m3_s)} m³/s`)))))) : null,
      m.points.length ? h("div", { class: "overflow-x-auto" }, h("table", { class: "measure-table" },
        h("thead", {}, h("tr", {}, h("th", { scope: "col" }, "Point"), h("th", { scope: "col" }, "Arrival"), h("th", { scope: "col" }, "Max. depth"), h("th", { scope: "col" }, "Max. speed"))),
        h("tbody", {}, m.points.map((p) => h("tr", {}, h("th", { scope: "row" }, p.name), h("td", {}, p.arrival_s == null ? "not reached" : `${num(p.arrival_s, 1)} s`), h("td", {}, `${num(p.max_depth_m, 2)} m`), h("td", {}, `${num(p.max_speed_m_s, 1)} m/s`)))))) : null,
      names.length > 1 ? h("div", { class: "field" }, h("label", { for: "measurement" }, "Chart"),
        h("select", { id: "measurement", onchange: (e: Event) => { shown = Number((e.target as HTMLSelectElement).value); chartMeasurement(); } },
          names.map((name, i) => h("option", { value: i, selected: i === shown }, name)))) : null,
      charts.rate.root, charts.pointDepth.root, charts.pointSpeed.root,
      h("p", { class: "note" }, `Calculated from the saved states, every ${num(job.scenario.output_every ?? 0, 1)} s.${m.planes.length ? " In tests, the volume crossing a line read 1 to 5% too low. Flow against the arrow is negative." : ""}`));
  }

  // ------------------------------------------------------------ analysis
  function zSource(r: Result): number {
    const m = r.meta;
    const src = m.sources[0];
    const i = Math.round((m.ref.x - m.x0) / m.dx);
    const j = Math.round((m.ref.y - m.y0) / m.dx);
    const k = Math.min(Math.max(j, 0), m.ny - 1) * m.nx + Math.min(Math.max(i, 0), m.nx - 1);
    return r.bed[k] + (src?.kind === "pile" ? (src.height ?? 0) : 0);
  }

  /** Farthest inundated cell from the source in frame f (-1 = envelope). */
  function front(r: Result, f: number): { L: number; z: number } {
    const hit = frontCache.get(f);
    if (hit) return hit;
    const m = r.meta;
    const n = m.nx * m.ny;
    const tab = depthTable(m.hmax);
    const q = f < 0 ? envQ : r.depthQ.subarray(f * n, (f + 1) * n);
    let best = 0;
    let z = zSource(r);
    for (let j = 0; j < m.ny; j++) {
      const dy = m.y0 + j * m.dx - m.ref.y;
      for (let i = 0; i < m.nx; i++) {
        const k = j * m.nx + i;
        if (tab[q[k]] < WET) continue;
        const dx = m.x0 + i * m.dx - m.ref.x;
        const d2 = dx * dx + dy * dy;
        if (d2 > best) {
          best = d2;
          z = r.bed[k];
        }
      }
    }
    const out = { L: Math.sqrt(best), z };
    frontCache.set(f, out);
    return out;
  }

  const tEnd = () => result?.stats[result.stats.length - 1]?.t ?? job.scenario.t_end ?? 1;
  const frameIndex = () => (result ? Math.min(Math.round(t / result.meta.every), result.stats.length - 1) : 0);

  // ------------------------------------------------------------- caption
  function caption(): string {
    if (!result) return "";
    const m = result.meta;
    const s = job.scenario;
    const mat: Partial<Material> = s.material ?? {};
    const radii = (x: (typeof m.sources)[number]) => x.radius_minor == null ? `R = ${num(x.radius)} m`
      : `R = ${num(x.radius)} × ${num(x.radius_minor)} m, first radius towards ${num(x.orientation_deg ?? 0)}°`;
    const motion = (x: (typeof m.sources)[number]) => x.speed ? `, released at ${num(x.speed, 1)} m/s towards ${num(x.direction_deg ?? 0)}°` : "";
    const src = m.sources
      .map((x) =>
        x.kind === "pile"
          ? `${x.shape ?? "paraboloid"} pile H = ${num(x.height ?? 0)} m, ${radii(x)}${motion(x)} at ${lonLat(x.lon, x.lat)}`
          : `vent ${radii(x)}${motion(x)}, influx ${num(x.influx ?? 0, 2)} m/s ${x.profile === "linear-decay" ? "falling linearly to zero over" : "constant for"} ${num(x.duration ?? 0)} s from t = ${num(x.start ?? 0)} s at ${lonLat(x.lon, x.lat)}`,
      )
      .map((text, i) => m.sources[i].solid_fraction != null ? `${text}, ${num(m.sources[i].solid_fraction! * 100, 1)}% solid` : text)
      .join("; ");
    const last = result.stats[result.stats.length - 1];
    const env = front(result, -1);
    const what = phaseMode(mode) ? `${QUANTITY[mode]} at t = ${num(t, 1)} s` :
      mode === "max"
        ? `Maximum flow depth ${m.native_titan2d ? "over saved states " : "over "}0–${num(tEnd())} s${releaseMax === 0 ? "" : showRelease ? `, including the starting pile (up to ${num(releaseMax, releaseMax >= 10 ? 0 : 1)} m)` : " outside the release area (not coloured)"}`
        : mode === "depth"
          ? `Flow depth at t = ${num(t, 1)} s`
          : `Flow speed at t = ${num(t, 1)} s`;
    const rheo = pf
      ? `Pouliquen–Forterre friction (φ₁ = ${pf.phi1_deg}°, φ₂ = ${pf.phi2_deg}°, φ₃ = ${pf.phi3_deg}°, β = ${pf.beta}, L = ${Number((1000 * pf.length_m).toPrecision(6))} mm${pf.depth_gradient === "corrected" ? "; depth gradient counted once, unlike Titan2D" : ""})`
      : pitman
      ? `Pitman–Le (2005), Coulomb solid friction angle = ${mat.phi_bed_deg ?? 24}°, solid density ${mat.two_phase?.rho_s ?? 2700} kg/m³, fluid density ${mat.two_phase?.rho_f ?? 1200} kg/m³, viscosity ${mat.two_phase?.viscosity ?? 0.1} Pa·s, diameter ${(mat.two_phase?.diameter ?? 0.005) * 1000} mm, gravity ${mat.two_phase?.gravity ?? 9.8} m/s²${mat.two_phase?.reference_length_m ? `, Titan2D 4.2.0 reference scaling (L = ${num(mat.two_phase.reference_length_m)} m, H = ${num(mat.two_phase.reference_height_m ?? 0, 2)} m)` : ""}`
      :
      mat.rheology === "voellmy"
        ? `Voellmy basal friction (μ = ${mat.mu}, ξ = ${mat.xi} m/s²)`
        : mat.bed_classes?.length
          ? `Coulomb basal friction angle by surface class (${bedFriction(mat)})`
          : `Coulomb basal friction angle = ${mat.phi_bed_deg ?? 24}°`;
    const extended = s.numerics?.order === "second" && mat.rheology !== "coulomb";
    const prov = job.provenance ?? {};
    const sha = typeof prov.dem_sha256 === "string" ? prov.dem_sha256.slice(0, 12) : "—";
    return (
      `${what} for “${m.title}” on ${m.dem} (${m.crs}). ${rheo}, ${pf ? "" : `internal friction angle = ${mat.phi_int_deg ?? 34}°, `}` +
      `${m.titan2d_method ? `Titan2D 4.2.0 method on ${s.numerics?.amr ? "its adaptive mesh" : "a uniform grid"}, ${s.numerics?.order === "second" ? "second" : "first"}-order HLL${extended ? " (Titan2D has only first order for this friction law)" : ""}, L = ${num(m.titan2d_method.length_m)} m, H = ${num(m.titan2d_method.height_m, 2)} m, dry depth ${num(m.titan2d_method.dry_depth_m, 4)} m; ` : ""}` +
      `${m.native_titan2d ? `Original Titan2D ${m.native_titan2d.version}, ${s.numerics?.order === "second" ? "second" : "first"}-order multilevel AMR, ${num(m.native_titan2d.cells_across_axis)} cells across pile axis; ` : ""}` +
      `${m.pressure === "hydrostatic" ? "hydrostatic" : "Savage–Hutter"} earth pressure, curvature ${m.curvature ? "on" : "off"}${mat.stopping === "static-friction" ? ", static friction" : mat.stopping === "drag-based" && mat.rheology !== "voellmy" ? ", drag-based stopping" : ""}; ` +
      `${src}; released ${sci(m.volume_m3)} m³. ${m.native_titan2d ? "Conservative output raster" : m.titan2d_method?.max_cells != null ? `Cells of ${num(m.grid_dx)} m or larger, at most ${num(m.titan2d_method.max_cells)}; conservative output raster` : s.numerics?.amr ? `Experimental AMR ${num(m.grid_dx)}–${num(2 * m.grid_dx)} m; conservative output raster` : "Grid"} ${num(m.grid_dx)} m (${num(m.grid_shape[1])} × ${num(m.grid_shape[0])} cells), ` +
      `${num(m.steps)} steps. Largest inundated area at one saved time (h > ${WET} m) ${num(Math.max(...result.stats.map((x) => x.area)), 2)} km², ` +
      `${m.native_titan2d ? `maximum saved native runout ${num(Math.max(...result.stats.map(x => x.runout)))} m, raster envelope reach ${num(env.L)} m` : `runout ${num(env.L)} m`}, ${pitman || m.native_titan2d ? "volume" : "mass"} in domain ${num(last.vol * 100, 2)} %. Display: ${RAMP_NAME[mode]} colour map, ` +
      `${stage.scene.view === "plan" ? "plan view" : `perspective view, vertical exaggeration ${vex.toFixed(1)}×`}; terrain ${surfaceNote(stage.scene.surface)}` +
      `${boost > 1 ? `, flow depth exaggerated ${boost}× in the first 10 m` : ""}. ` +
      `${m.phase_diagnostics?.nonhyperbolic_steps ? `Reference diagnostics: ${num(m.phase_diagnostics.nonhyperbolic_steps)} steps with complex characteristics. Scientific verification pending. ` : ""}` +
      `titan3d ${prov.titan3d_version ?? ""} (${prov.git_commit ?? "—"}), DEM sha256 ${sha}…, run ${job.id}. Model output, not an official hazard map.`
    );
  }

  // --------------------------------------------------------------- stage
  function applyStage(): void {
    if (!result) return;
    stage.scene.setMode(mode);
    stage.scene.setTime(mode === "max" ? 0 : t);
    stage.scene.setThinBoost(boost);
    stage.setColourbar({
      mode,
      vmax: phaseMode(mode) ? (mode === "solid_fraction" ? 100 : result.meta.phase_scales?.[mode] ?? 1) : mode === "speed" ? result.meta.vmax : mode === "max" ? envMax : depthMax,
      plain: presenter,
      title: result.meta.native_titan2d && mode === "max" ? "Maximum saved flow depth (m)" : undefined,
      note: phaseMode(mode) ? "shown within the total flow thickness" : mode === "speed" || releaseMax === 0 ? undefined
        : mode === "max" && !showRelease ? "release area hidden"
        : mode === "max" && releaseMax > envMax ? `release area reaches ${num(releaseMax, releaseMax >= 10 ? 0 : 1)} m, shown in the darkest colour`
        : "scale set by the flow outside the release area",
    });
    const badges: { text: string; warn?: boolean }[] = [];
    if (stage.scene.view === "oblique" && vex !== 1) badges.push({ text: `Vertical exaggeration ${vex.toFixed(1)}×`, warn: true });
    if (boost > 1) badges.push({ text: `Flow depth ×${boost} (first 10 m)`, warn: true });
    if (mode === "max") badges.push({ text: `${result.meta.native_titan2d ? "Saved envelope" : "Envelope"}, 0–${num(tEnd())} s` });
    stage.setBadges(badges);
    stage.setCaption(caption(), "Figure.", "Model output, not an official hazard map.");
  }

  function seek(v: number): void {
    playing = false;
    t = Math.min(Math.max(v, 0), tEnd());
    if (mode === "max") mode = "depth";
    update();
  }

  // --------------------------------------------------------------- panel
  const clock = h("span", { class: "clock" });
  const slider = h("input", { type: "range", min: 0, max: 1000, step: 1, value: 0, "aria-label": "Simulation time" });
  const playBtn = h("button", { type: "button", class: "iconbtn primary", "aria-label": "Play" });
  const readouts = h("div", { class: "readouts", "aria-live": "off" });
  const transport = h(
    "div",
    { class: "transport" },
    h(
      "button",
      { type: "button", class: "iconbtn", "aria-label": "Previous frame", onclick: () => seek(t - (result?.meta.every ?? 1)) },
      svg(ICON.back),
    ),
    playBtn,
    slider,
    clock,
  );
  const rateSel = h(
    "select",
    {
      "aria-label": "Playback rate",
      onchange: (e: Event) => {
        rate = Number((e.target as HTMLSelectElement).value);
      },
    },
    [1, 2, 5, 10, 20, 40].map((r) => h("option", { value: r, selected: r === rate }, r === 1 ? "1× (real time)" : `${r}×`)),
  );
  const modeSeg = h("div", { class: "seg", role: "group", "aria-label": "Quantity shown" });
  const quantity = h("select", { id: "phaseQuantity", "aria-label": "Quantity shown", onchange: (e: Event) => {
    mode = (e.target as HTMLSelectElement).value as FlowMode;
    if (mode === "max") playing = false;
    update();
  }}, (Object.keys(QUANTITY) as FlowMode[]).map(k => h("option", {value:k}, QUANTITY[k])));

  function setPlaying(p: boolean): void {
    playing = p;
    if (p && mode === "max") mode = "depth";
    if (p && t >= tEnd() - 1e-6) t = 0;
    update();
  }
  playBtn.onclick = () => setPlaying(!playing);
  slider.oninput = () => seek((Number(slider.value) / 1000) * tEnd());

  function renderModes(): void {
    quantity.value = mode;
    releaseToggle.hidden = mode !== "max" || releaseMax === 0;
    if (modeSeg.childElementCount === 0) modeSeg.replaceChildren(
      ...([
        ["max", "Maximum depth"],
        ["depth", "Depth"],
        ["speed", "Speed"],
      ] as [FlowMode, string][]).map(([k, label]) =>
        h(
          "button",
          {
            type: "button",
            "aria-pressed": String(mode === k),
            "data-mode": k,
            onclick: () => {
              mode = k;
              if (k === "max") playing = false;
              update();
            },
          },
          label,
        ),
      ),
    );
    for (const button of modeSeg.querySelectorAll<HTMLButtonElement>("button")) button.setAttribute("aria-pressed", String(button.dataset.mode === mode));
  }

  function renderReadouts(): void {
    if (!result) return;
    const m = result.meta;
    const tanBed = Math.tan(((job.scenario.material?.phi_bed_deg ?? 24) * Math.PI) / 180);
    const r = (k: string, v: string, n?: string) =>
      h("div", { class: "readout" }, h("span", { class: "k" }, k), h("span", { class: "v" }, v), n ? h("span", { class: "n" }, notation(n)) : null);
    const phaseRows = (st: Result["stats"][number], peaks?: Result["stats"]) => st.phase ? (["solid", "fluid"] as const).flatMap(name => {
      const phase = st.phase!;
      const label = name === "solid" ? "Solid" : "Fluid";
      return [
        r(`${label} in domain`, `${num(100 * phase[`${name}_volume_m3`] / Math.max(phase[`${name}_released_m3`], 1e-12), 2)} %`, `${sci(phase[`${name}_mass_kg`])} kg`),
        r(peaks ? `${label} peak speed` : `${label} maximum speed`, `${num(peaks ? Math.max(...peaks.map(x => x.phase?.[`${name}_speed_max`] ?? 0)) : phase[`${name}_speed_max`], 1)} m/s`),
      ];
    }) : [];
    if (mode === "max") {
      const env = front(result, -1);
      const H = zSource(result) - env.z;
      const st = result.stats;
      readouts.replaceChildren(
        r("Maximum runout", `${num(m.native_titan2d ? Math.max(...st.map(x => x.runout)) : env.L)} m`, m.native_titan2d ? "native saved cells" : "from the first source"),
        r(m.native_titan2d ? "Raster mobility H/L" : "Mobility H/L", env.L > 2 * m.dx ? num(H / env.L, 2) : "—", pitman || pf || job.scenario.material?.bed_classes?.length ? undefined : `tan φ_bed = ${num(tanBed, 2)}`),
        r("Peak flow depth", `${num(envMax, 1)} m`, "outside the release area"),
        r("Peak speed", `${num(Math.max(...st.map((x) => x.umax)), 1)} m/s`, "h > 0.1 m"),
        r("Inundated area", `${num(Math.max(...st.map((x) => x.area)), 2)} km²`, "largest at one time"),
        r(pitman || result.meta.native_titan2d ? "Volume in domain" : "Mass in domain", `${num(st[st.length - 1].vol * 100, 2)} %`, st[st.length - 1].vol_out == null ? "Native outflow unavailable" : `${num((st[st.length - 1].vol_out ?? 0) * 100, 2)} % left the domain`),
        ...phaseRows(st[st.length - 1], st),
      );
      return;
    }
    const f = frameIndex();
    const s = result.stats[f];
    const fr = front(result, f);
    const H = zSource(result) - fr.z;
    readouts.replaceChildren(
      r("Runout", `${num(m.native_titan2d ? s.runout : fr.L)} m`, m.native_titan2d ? `native cells at ${num(s.t, 1)} s` : `frame at ${num(s.t, 1)} s`),
      r(m.native_titan2d ? "Raster mobility H/L" : "Mobility H/L", fr.L > 2 * m.dx ? num(H / fr.L, 2) : "—", pitman || pf || job.scenario.material?.bed_classes?.length ? undefined : `tan φ_bed = ${num(tanBed, 2)}`),
      r("Maximum depth", `${num(s.hmax, 1)} m`),
      r("Maximum speed", `${num(s.umax, 1)} m/s`, "h > 0.1 m"),
      r("Inundated area", `${num(s.area, 2)} km²`, "h > 0.1 m"),
      r(pitman || result.meta.native_titan2d ? "Volume in domain" : "Mass in domain", `${num(s.vol * 100, 2)} %`, s.vol_out == null ? "Native outflow unavailable" : s.vol_out ? `${num(s.vol_out * 100, 2)} % left the domain` : "of released volume"),
      ...phaseRows(s),
    );
  }

  let lastReadout = -2;
  let lastKey = "";
  function update(): void {
    if (!result) return;
    const env = mode === "max";
    clock.textContent = env ? "envelope" : `${num(t, 1)} s`;
    slider.value = String(Math.round((t / tEnd()) * 1000));
    slider.setAttribute("aria-valuetext", env ? "Envelope over the whole run" : `${num(t, 1)} seconds of ${num(tEnd())}`);
    stage.scene.setTime(env ? 0 : t);
    for (const c of Object.values(charts)) c.setCursor(env ? null : t);
    const f = env ? -1 : frameIndex();
    // heavier DOM work only when something visible changed (not every animation frame)
    const key = `${mode}|${playing}|${f}|${boost}|${vex}|${presenter}|${stage.scene.view}|${rate}|${showRelease}`;
    if (key === lastKey) return;
    lastKey = key;
    playBtn.replaceChildren(svg(playing ? ICON.pause : ICON.play));
    playBtn.setAttribute("aria-label", playing ? "Pause" : "Play");
    renderModes();
    if (f !== lastReadout) {
      renderReadouts();
      lastReadout = f;
    }
    applyStage();
    if (presenterBar) renderPresenter();
  }

  // ------------------------------------------------------------ presenter
  let presenterBar: HTMLElement | null = null;
  let beforePresenter: { view: typeof stage.scene.view; vex: number; rate: number } | null = null;
  function renderPresenter(): void {
    if (!presenterBar) return;
    const focused = presenterBar.contains(document.activeElement) ? (document.activeElement as HTMLElement).dataset.focusKey : undefined;
    presenterBar.replaceChildren(
      h("button", { type: "button", class: "iconbtn primary", "data-focus-key": "play", "aria-label": playing ? "Pause" : "Play", onclick: () => setPlaying(!playing) }, svg(playing ? ICON.pause : ICON.play)),
      h("span", { class: "big" }, mode === "max" ? "whole run" : `${num(t, 0)} s`),
      pitman ? h("select", {
        "aria-label": "Quantity shown",
        "data-focus-key": "quantity",
        onchange: (e: Event) => {
          mode = (e.target as HTMLSelectElement).value as FlowMode;
          if (mode === "max") playing = false;
          update();
        },
      }, (Object.keys(QUANTITY) as FlowMode[]).map(k => h("option", { value: k, selected: k === mode }, QUANTITY[k]))) : h(
        "div",
        { class: "seg", role: "group", "aria-label": "Quantity shown" },
        ([
          ["depth", "Thickness"],
          ["speed", "Speed"],
          ["max", "Deepest"],
        ] as [FlowMode, string][]).map(([k, l]) =>
          h("button", { type: "button", "data-focus-key": k, "aria-pressed": String(mode === k), onclick: () => ((mode = k), k === "max" && (playing = false), update()) }, l),
        ),
      ),
      h(
        "div",
        { class: "seg", role: "group", "aria-label": "Playback speed" },
        [1, 2, 5].map((r) => h("button", { type: "button", "data-focus-key": `rate-${r}`, "aria-pressed": String(rate === r), onclick: () => ((rate = r), renderPresenter()) }, r === 1 ? "Real time" : `${r}×`)),
      ),
      h("button", { type: "button", class: "btn small", "data-focus-key": "exit", onclick: () => setPresenter(false) }, "Exit"),
    );
    if (focused) presenterBar.querySelector<HTMLElement>(`[data-focus-key="${CSS.escape(focused)}"]`)?.focus({ preventScroll: true });
  }

  function setPresenter(on: boolean): void {
    presenter = on;
    app.classList.toggle("presenter", on);
    presenterBar?.remove();
    presenterBar = null;
    if (on) {
      beforePresenter = { view: stage.scene.view, vex, rate };
      rate = 1;
      presenterBar = h("div", { class: "presenter-bar", role: "toolbar", "aria-label": "Presenter controls" });
      document.getElementById("stageView")!.append(presenterBar);
      stage.setView("oblique");
      stage.scene.setVex(1.5);
      vex = 1.5;
      renderPresenter();
      presenterBar.querySelector<HTMLElement>("button")?.focus({ preventScroll: true });
    } else if (beforePresenter) {
      rate = beforePresenter.rate;
      rateSel.value = String(rate);
      vex = beforePresenter.vex;
      stage.scene.setVex(vex);
      stage.setView(beforePresenter.view);
      beforePresenter = null;
    }
    update();
    if (!on) panel.querySelector<HTMLElement>("#presenter-mode")?.focus({ preventScroll: true });
  }

  const onKey = (e: KeyboardEvent) => {
    if (e.key === "Escape" && presenter) { e.preventDefault(); setPresenter(false); return; }
    const tag = (e.target as HTMLElement).tagName;
    if (["INPUT", "SELECT", "TEXTAREA", "BUTTON", "A"].includes(tag)) return;
    if (e.key === " ") {
      e.preventDefault();
      setPlaying(!playing);
    } else if (e.key === "ArrowRight") seek(t + (result?.meta.every ?? 1));
    else if (e.key === "ArrowLeft") seek(t - (result?.meta.every ?? 1));
  };
  addEventListener("keydown", onKey);

  // --------------------------------------------------------------- render
  function renderPanel(): void {
    const s = job.scenario;
    const prov = job.provenance ?? {};
    const m = result?.meta;
    const vexInput = h("input", {
      type: "range",
      id: "vex",
      min: 1,
      max: 3,
      step: 0.1,
      value: vex,
      oninput: (e: Event) => {
        vex = Number((e.target as HTMLInputElement).value);
        vexOut.textContent = `${vex.toFixed(1)}×`;
        stage.scene.setVex(vex);
        update();
      },
    });
    const vexOut = h("output", { for: "vex" }, `${vex.toFixed(1)}×`);
    const boostInput = h("input", {
      type: "range",
      id: "boost",
      min: 1,
      max: 8,
      step: 1,
      value: boost,
      oninput: (e: Event) => {
        boost = Number((e.target as HTMLInputElement).value);
        boostOut.textContent = boost === 1 ? "true depth" : `${boost}×`;
        update();
      },
    });
    const boostOut = h("output", { for: "boost" }, boost === 1 ? "true depth" : `${boost}×`);
    const dl = (rows: [string, string][]) => h("dl", { class: "params" }, rows.flatMap(([k, v]) => [h("dt", {}, notation(k)), h("dd", {}, v)]));
    const mat: Partial<Material> = s.material ?? {};
    panel.replaceChildren(
      h(
        "div",
        { class: "panel-head" },
        h("h1", {}, job.name),
        h("span", { class: "sub" }, engineName(s)),
        h(
          "span",
          { class: "sub" },
          h("span", { class: "status completed" }, "completed"),
          ` ${dateTime(job.finished_at)} · ${duration(job.progress.elapsed_s)} solver time`,
        ),
        h(
          "div",
          { class: "flex flex-wrap gap-2 mt-2" },
          h("button", { type: "button", id: "presenter-mode", class: "btn small", onclick: () => setPresenter(true) }, "Presenter mode"),
          runAgain(job.id, job.scenario.numerics?.engine),
          editAsNew(job),
          startLahar(job),
        ),
      ),
      h(
        "div",
        { class: "panel-body" },
        folds.section("flow", "Flow", null, readouts),
        folds.section("series", "Time series", null, charts.runout.root, charts.umax.root, charts.area.root),
        measurementSection(),
        folds.section("files", "Files", () => {
          const count = ARTIFACTS.filter(([name]) => job.artifacts?.includes(name)).length;
          return `${count} download${count === 1 ? "" : "s"}`;
        },
          h(
            "ul",
            { class: "list" },
            ARTIFACTS.filter(([name]) => job.artifacts?.includes(name)).map(([name, label, kind]) =>
              h(
                "li",
                {},
                h(
                  "a",
                  { class: "option", href: api.fileUrl(job.id, name), download: `${job.id}_${name}` },
                  icon("download"),
                  h("span", { class: "name" }, label),
                  h("span", { class: "text-muted text-xs" }, kind),
                ),
              ),
            ),
          ),
        ),
        folds.section("display", "Display", null,
          h("div", { class: "field" }, h("label", { for: "vex" }, "Vertical exaggeration (3D view) ", vexOut), vexInput),
          h("div", { class: "field" }, h("label", { for: "boost" }, "Thin-flow exaggeration ", boostOut), boostInput, h("span", { class: "help" }, "Thickens the first 10 m of flow so thin margins stay visible; always badged on the map.")),
          h(
            "label",
            { class: "check" },
            h("input", { type: "checkbox", checked: true, onchange: (e: Event) => stage.scene.setContours((e.target as HTMLInputElement).checked) }),
            `Contours every ${stage.scene.contourInterval} m`,
          ),
          h(
            "div",
            { class: "field" },
            h("label", { for: "detail" }, "Playback detail"),
            h(
              "select",
              {
                id: "detail",
                onchange: (e: Event) => {
                  detail = Number((e.target as HTMLSelectElement).value);
                  load();
                },
              },
              [320, 640, 1024].map((v) => h("option", { value: v, selected: v === detail }, `${v} cells per side${v === 640 ? " (default)" : ""}`)),
            ),
            h("span", { class: "help" }, "Affects the 3D playback only; downloads keep the full computed resolution."),
          ),
        ),
        folds.section("parameters", "Parameters", () => engineName(job.scenario),
          dl([
            ["Terrain", m?.dem ?? s.dem_id ?? ""],
            ["Flow model", pitman ? "Pitman–Le (two-phase)" : "Single-phase"],
            ["Solver engine", engineName(s)],
            ["Rheology", pf ? `Pouliquen–Forterre (φ₁ ${pf.phi1_deg}°, φ₂ ${pf.phi2_deg}°, φ₃ ${pf.phi3_deg}°, β ${pf.beta}, L ${Number((1000 * pf.length_m).toPrecision(6))} mm${pf.depth_gradient === "corrected" ? ", depth gradient counted once" : ""})` : mat.rheology === "voellmy" ? `Voellmy (μ ${mat.mu}, ξ ${mat.xi} m/s²)` : "Coulomb"],
            ...(pf ? [] : [["Basal friction φ_bed", bedFriction(mat)], ["Internal friction φ_int", `${mat.phi_int_deg ?? 34}°`]] as [string, string][]),
            ...(mat.stopping === "static-friction" || (mat.stopping === "drag-based" && mat.rheology !== "voellmy") ? [["Stopping rule", mat.stopping === "static-friction" ? "Static friction" : "Drag-based"] as [string,string]] : []),
            ["Earth pressure", (mat.earth_pressure ?? "savage-hutter") === "hydrostatic" ? "hydrostatic" : "Savage–Hutter"],
            ["Curvature term", mat.curvature === false ? "off" : "on"],
            ["Released volume", m ? `${sci(m.volume_m3)} m³` : "—"],
            [s.numerics?.engine === "titan2d" ? "Output grid" : "Grid", job.grid ? `${num(job.grid.nx)} × ${num(job.grid.ny)} @ ${num(job.grid.dx)} m` : "—"],
            ["Solver mesh", s.numerics?.engine === "titan2d" ? "Original multilevel AMR" : method && s.numerics?.amr ? `Titan2D's adaptive mesh, finest cells ${num(s.numerics.dx)} m${m?.titan2d_method?.max_cells != null ? `, at most ${num(m.titan2d_method.max_cells)} cells` : ""}; conservative output raster` : s.numerics?.amr ? `Experimental AMR ${num(s.numerics.dx)}–${num(2 * s.numerics.dx)} m; conservative output raster` : "Uniform grid"],
            ["CRS", job.grid?.crs ?? "—"],
            ["Simulated time", `${num(s.t_end ?? 0)} s, output every ${num(s.output_every ?? 0, 1)} s`],
            ["Time steps", m ? num(m.steps) : "—"],
            ["Numerics", s.numerics?.engine === "titan2d" ? `Native ${s.numerics?.order === "second" ? "second" : "first"}-order HLL, float64` : method ? `${s.numerics?.backend ?? "numba"}, float64, ${s.numerics?.order === "second" ? "second" : "first"}-order HLL, reference timestep` : `${s.numerics?.backend ?? "numba"}, ${s.numerics?.precision ?? "float64"}, CFL ${s.numerics?.cfl ?? 0.4}`],
            ...(m?.native_titan2d ? [
              ["Cells across axis", `${num(m.native_titan2d.cells_across_axis)} cells`] as [string,string],
              ["Native wet-cell widths", m.native_titan2d.native_min_wet_cell_m == null ? "—" : `${num(m.native_titan2d.native_min_wet_cell_m, 3)}–${num(m.native_titan2d.native_max_wet_cell_m, 3)} m`] as [string,string],
              ["Reference scales", `L ${num(m.native_titan2d.length_m)} m, H ${num(m.native_titan2d.height_m,2)} m`] as [string,string],
              [m.sources.some(x => x.kind === "flux") ? "Volume against analytic release" : "Native volume change", `${num(m.native_titan2d.native_volume_relative_change * 100, 3)} %`] as [string,string],
              ["Maximum fields", "Shared saved states"] as [string,string],
            ] : []),
            ...(m?.titan2d_method ? [
              ["Reference scales", `L ${num(m.titan2d_method.length_m)} m, H ${num(m.titan2d_method.height_m,2)} m`] as [string,string],
              ["Dry depth", `${num(m.titan2d_method.dry_depth_m,4)} m`] as [string,string],
            ] : []),
          ]),
        ),
        folds.section("provenance", "Provenance", () => `titan3d ${job.provenance?.titan3d_version ?? "—"}`,
          dl([
            ["titan3d", `${prov.titan3d_version ?? "—"} (${prov.git_commit ?? "—"})`],
            ["DEM sha256", typeof prov.dem_sha256 === "string" ? `${prov.dem_sha256.slice(0, 16)}…` : "—"],
            ["NumPy / Numba", `${prov.numpy ?? "—"} / ${prov.numba ?? "—"}`],
            ["Python", String(prov.python ?? "—")],
            ...(m?.native_titan2d ? [["Native binary sha256", `${m.native_titan2d.binary_sha256.slice(0, 16)}…`] as [string,string], ["Docker image", `${m.native_titan2d.image_id.slice(0, 23)}…`] as [string,string]] : []),
            ["CPUs", String(prov.n_jobs ?? "not recorded")],
            ["Run id", job.id],
            ["Parent run", job.parent_job_id ?? "—"],
          ]),
        ),
        folds.section("notes", "Model notes", null,
          h(
            "p",
            { class: "note" },
            original ? pitman ? "Official Titan2D 4.2.0 binary with its two-phase model (Pitman–Le) and original adaptive mesh. Solid and fluid states come from its restart files. Titan2D fixes the densities, viscosity and grain size. " : "Official Titan2D 4.2.0 binary with original adaptive mesh. Native cell statistics and conserved depth/momentum are imported from shared saved states. The displayed maximum rasters use those saved states; native outflow is unavailable and volume change is reported separately. " : method ? `Titan2D 4.2.0 method in Python on ${s.numerics?.amr ? "its adaptive mesh" : "a uniform grid"}: projected gravity and pressure, ${s.material?.rheology === "voellmy" ? "turbulent drag" : s.material?.rheology === "pouliquen-forterre" ? "Froude-dependent friction" : "internal shear"}, directional curvature, ${s.numerics?.order === "second" ? "second" : "first"}-order HLL and explicit corrector. ${s.numerics?.amr ? "" : "The original solver uses multilevel AMR. "}Colima runs compare the two for piles, vents, Coulomb and Voellmy. ` : pitman ? "Experimental original Pitman–Le equations, coupled first-order HLL fluxes, two-phase drag and solid basal friction. The model assumes a common mixture layer with distinct phase velocities. "
              : "Calculated with the Titan3D solver, which has since been removed: depth-averaged granular flow (Savage–Hutter) solved by finite volumes: MUSCL–minmod reconstruction, hydrostatic reconstruction, Rusanov flux, SSP-RK2, implicit basal friction. ",
            m?.phase_diagnostics?.nonhyperbolic_steps ? h("strong", {}, `Complex characteristics occurred in ${num(m.phase_diagnostics.nonhyperbolic_steps)} steps (maximum affected depth ${num(m.phase_diagnostics.nonhyperbolic_max_depth_m, 2)} m). This reference run is a numerical diagnostic. `) : null,
            h("strong", {}, "Results are model output, not an official hazard map."),
          ),
          h("p", { class: "note" }, RAMP_CITATION + "."),
        ),
      ),
    );
    renderReadouts();
    update();
  }

  function setCharts(): void {
    if (!result) return;
    const st = result.stats;
    const tt = st.map((x) => x.t);
    charts.runout.setData(tt, st.map((x) => x.runout), tEnd());
    charts.umax.setData(tt, st.map((x) => x.umax), tEnd());
    charts.area.setData(tt, st.map((x) => x.area), tEnd());
    chartMeasurement();
  }

  async function load(): Promise<void> {
    stage.showMessage("loading", "Loading results…", "Decoding the playback frames.");
    try {
      const r = await loadResult(api.resultUrl(job.id, detail), ctrl.signal);
      if (disposed) return;
      result = r;
      frontCache.clear();
      lastReadout = -2;
      maskRelease(r);
      stage.scene.setResult(r);
      stage.scene.setEnvelope(showRelease ? r.hmaxQ : envQ, envMax);
      stage.scene.setDepthScale(depthMax);
      stage.scene.setMarkers(sourceMarkers(r), undefined, resultGauges(r));
      stage.scene.setVex(vex);
      stage.setTerrainLabel(`Terrain: ${r.meta.dem}`);
      transport.setAttribute("role", "group");
      transport.setAttribute("aria-label", "Playback");
      stage.setPlayback(transport, pitman ? quantity : modeSeg, releaseToggle, rateSel);
      stage.setCaptionActions([
        h(
          "button",
          { type: "button", class: "btn small", onclick: () => stage.exportFigure(`titan3d_${job.id}_${mode}${mode === "max" ? "" : `_t${Math.round(t)}s`}.png`) },
          icon("image"),
          "Export figure",
        ),
        h(
          "button",
          {
            type: "button",
            class: "btn small",
            onclick: async () => {
              await navigator.clipboard.writeText(stage.captionPlain);
              toast("Figure caption copied.");
            },
          },
          icon("copy"),
          "Copy caption",
        ),
      ]);
      stage.setView("plan");
      stage.hideMessage();
      setCharts();
      renderPanel();
    } catch (e) {
      if (disposed) return;
      stage.showMessage(
        "error",
        "Could not load the results",
        (e as Error).message,
        h("button", { type: "button", class: "btn", onclick: () => load() }, "Try again"),
      );
    }
  }

  stage.onPick(undefined);
  stage.setSurfaceContext("data");
  stage.onViewChange = update;
  stage.onSurfaceChange = () => {
    lastKey = "";
    update();
  };
  stage.setProbe((p) => {
    if (!result) return null;
    const crs = result.meta.crs;
    const smp = stage.scene.sample(p.k, t);
    if (!smp) return null;
    const rows: [string, string][] = [
      ["Easting / northing", `${num(p.x)} / ${num(p.y)} m`],
    ];
    if (crs) {
      const [lon, lat] = toLonLat(crs, p.x, p.y);
      rows.push(["Position", lonLat(lon, lat)]);
    }
    rows.push(["Elevation", `${num(p.z)} m a.s.l.`]);
    if (mode === "max") rows.push(["Maximum depth", smp.hmax >= WET ? `${num(smp.hmax, 1)} m` : "not reached"]);
    if (mode === "max" && result.meta.sources.some((s) => s.kind === "pile" && inFootprint(s, p.x - s.x, p.y - s.y)))
      rows.push(["", "inside the release area"]);
    else {
      rows.push([`Depth at ${num(t, 1)} s`, smp.h >= 0.05 ? `${num(smp.h, 2)} m` : "dry"]);
      rows.push(["Speed", smp.h >= 0.05 ? `${num(smp.u, 1)} m/s` : "—"]);
      if (smp.h >= 0.05 && result.phaseQ) {
        const n = result.meta.nx * result.meta.ny;
        const fr = Math.min(Math.max(t / result.meta.every, 0), result.meta.nframes - 1);
        const f0 = Math.floor(fr);
        const f1 = Math.min(f0 + 1, result.meta.nframes - 1);
        const w = fr - f0;
        for (const name of ["solid_depth", "fluid_depth", "solid_speed", "fluid_speed", "solid_fraction"] as const) {
          const field = result.phaseQ[name];
          if (!field) continue;
          const a = field[f0 * n + p.k] / 255;
          const b = field[f1 * n + p.k] / 255;
          const scale = result.meta.phase_scales?.[name] ?? 1;
          const v = (depthMode(name) ? a * a * (1 - w) + b * b * w : a * (1 - w) + b * w) * scale;
          rows.push([QUANTITY[name], name === "solid_fraction" ? `${num(v*100,1)} %` : `${num(v,2)} ${depthMode(name) ? "m" : "m/s"}`]);
        }
      }
    }
    return rows;
  });
  const untick = stage.scene.onTick((dt) => {
    if (!playing || !result) return;
    t += dt * rate;
    if (t >= tEnd()) {
      t = tEnd();
      playing = false; // hold on the final deposit
    }
    update();
  });

  panel.replaceChildren(h("div", { class: "panel-head" }, h("h1", {}, job.name), h("span", { class: "sub" }, "Loading results…")));
  load();

  return () => {
    disposed = true;
    ctrl.abort();
    untick();
    removeEventListener("keydown", onKey);
    if (presenter) setPresenter(false);
    stage.onViewChange = undefined;
    stage.onSurfaceChange = undefined;
    stage.setProbe(undefined);
    stage.setCaptionActions([]);
    stage.setPlayback();
    stage.setSurfaceContext("terrain");
  };
}
