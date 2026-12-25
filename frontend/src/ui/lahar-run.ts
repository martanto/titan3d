// A submitted lahar: its progress, then its files.
import { ApiError, api, type Lahar, type LaharArtifact } from "../api/client";
import { lastLahar } from "../app/lahar";
import { h, icon } from "./dom";
import { dateTime, duration, num } from "./format";
import type { Stage } from "./stage";
import { domainBox, ensurePreview, terrainCaption, terrainProbe } from "./terrain";

const FILES: [LaharArtifact, string][] = [
  ["zones.tif", "Zones, GeoTIFF"],
  ["zones.geojson", "Zones, GeoJSON"],
  ["zones.kml", "Zones, KML"],
  ["points.geojson", "Starting points, GeoJSON"],
  ["proximal_zone.geojson", "Energy cone, GeoJSON"],
  ["streams.tif", "Streams, GeoTIFF"],
  ["summary.json", "Summary, JSON"],
  ["lahar.yaml", "Settings, YAML"],
  ["run.log", "Log"],
];

export function mountLaharRun(stage: Stage, panel: HTMLElement, id: string): () => void {
  let disposed = false;
  let timer = 0;

  function render(job: Lahar): void {
    const active = job.status === "queued" || job.status === "running";
    const pct = Math.round(job.progress.fraction * 100);
    stage.setBadges([{ text: active ? (job.status === "queued" ? "Waiting in the queue" : `Lahar running, ${pct} %`) : `Lahar ${job.status}`, warn: !active && job.status !== "completed" }]);
    const cancel = h("button", { type: "button", class: "btn danger", "data-focus-key": "cancel", disabled: job.cancel_requested,
      onclick: async () => { cancel.disabled = true; render(await api.cancelLahar(id)); } }, job.cancel_requested ? "Stopping…" : "Cancel lahar");
    const files = FILES.filter(([name]) => job.artifacts?.includes(name));
    const focused = document.activeElement?.getAttribute("data-focus-key");
    panel.replaceChildren(
      h("div", { class: "panel-head" }, h("h1", {}, job.name), h("span", { class: "sub" }, h("span", { class: `status ${job.status}` }, job.status), ` Submitted ${dateTime(job.created_at)}`)),
      h("div", { class: "panel-body" },
        active ? h("section", { class: "section" },
          h("div", { class: "progress" },
            h("div", { class: `progress-track${job.status === "running" ? " active" : ""}`, role: "progressbar", "aria-label": "Lahar", "aria-valuemin": 0, "aria-valuemax": 100, "aria-valuenow": pct },
              h("div", { class: "progress-fill", style: `--p:${pct / 100}` })),
            h("p", { class: "note" }, job.status === "queued" ? "Waiting in the queue." : !job.progress.elapsed_s ? "Preparing the terrain." : `${pct} %, ${duration(job.progress.elapsed_s)} so far${job.progress.eta_s ? `, about ${duration(job.progress.eta_s)} left` : ""}.`)),
          h("p", { class: "note" }, job.cancel_requested ? "The lahar stops when the current step ends." : "You can close this page: the lahar continues on the server."),
          h("div", {}, cancel)) : null,
        job.error ? h("section", { class: "section" }, h("div", { class: "alert", role: "alert" }, h("strong", {}, "Error: "), job.error)) : null,
        files.length && !active ? h("section", { class: "section" },
          h("h2", {}, "Files"),
          h("ul", { class: "list" }, files.map(([name, text]) => h("li", {}, h("a", { class: "option", href: api.laharFileUrl(id, name) }, icon("download"), h("span", { class: "name" }, text)))))) : null,
        h("section", { class: "section" },
          h("dl", { class: "params" },
            h("dt", {}, "Grid"), h("dd", {}, job.grid ? `${num(job.grid.nx)} × ${num(job.grid.ny)}, ${num(job.grid.dx, 1)} m` : "being prepared"),
            h("dt", {}, "Lahar id"), h("dd", {}, id)),
          h("div", {}, h("a", { class: "btn", href: "#/lahar" }, "Back to the settings")))));
    if (focused) panel.querySelector<HTMLElement>(`[data-focus-key="${focused}"]`)?.focus({ preventScroll: true });
  }

  async function poll(): Promise<void> {
    try {
      const job = await api.getLahar(id);
      if (disposed) return;
      render(job);
      if (job.status !== "queued" && job.status !== "running") return;
    } catch {
      /* the connection may come back: keep asking */
    }
    if (!disposed) timer = window.setTimeout(() => void poll(), 1000);
  }

  void (async () => {
    try {
      const job = await api.getLahar(id);
      if (disposed) return;
      lastLahar.set(id);
      render(job);
      if (job.status === "queued" || job.status === "running") timer = window.setTimeout(() => void poll(), 1000);
      const p = await ensurePreview(stage, job.dem_id);
      if (disposed) return;
      const box = domainBox(job.request, p.meta.crs ?? "EPSG:32749");
      stage.scene.setMarkers([], box);
      stage.scene.focus(box);
      stage.setProbe(terrainProbe(p));
      stage.setTerrainLabel(`Terrain: ${p.meta.name}`);
      stage.setCaption(`${terrainCaption(p, stage.scene.surface)} Dashed box: area of lahar ${id}.`, "Lahar.");
    } catch (e) {
      if (disposed) return;
      panel.replaceChildren(
        h("div", { class: "panel-head" }, h("h1", {}, e instanceof ApiError && e.status === 404 ? "Lahar not found" : "Cannot open this lahar")),
        h("div", { class: "panel-body" }, h("section", { class: "section" }, h("p", { class: "note" }, (e as Error).message), h("div", {}, h("a", { class: "btn", href: "#/lahar" }, "New lahar")))));
    }
  })();

  stage.scene.setVex(1);
  stage.setView("plan");
  stage.setColourbar(null);

  return () => {
    disposed = true;
    clearTimeout(timer);
    stage.setProbe(undefined);
  };
}
