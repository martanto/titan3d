// A submitted lahar: its progress, then its results.
import { ApiError, api, type Lahar } from "../api/client";
import { lastLahar } from "../app/lahar";
import { h } from "./dom";
import { dateTime, duration, num } from "./format";
import { laharFiles, mountLaharResults } from "./lahar-results";
import { editLaharAsNew, runLaharAgain } from "./run-actions";
import type { Stage } from "./stage";
import { domainBox, ensurePreview, terrainCaption, terrainProbe } from "./terrain";

export function mountLaharRun(stage: Stage, panel: HTMLElement, id: string): () => void {
  let disposed = false;
  let timer = 0;
  let results: (() => void) | null = null;
  const ctrl = new AbortController(); // ends the progress view

  function render(job: Lahar): void {
    if (job.status === "completed") {
      ctrl.abort();
      stage.hideMessage();
      results ??= mountLaharResults(stage, panel, job);
      return;
    }
    const active = job.status === "queued" || job.status === "running";
    const pct = Math.round(job.progress.fraction * 100);
    stage.setBadges([{ text: active ? (job.status === "queued" ? "Waiting in the queue" : `Lahar running, ${pct} %`) : `Lahar ${job.status}`, warn: !active }]);
    const cancel = h("button", { type: "button", class: "btn danger", "data-focus-key": "cancel", disabled: job.cancel_requested,
      onclick: async () => { cancel.disabled = true; render(await api.cancelLahar(id)); } }, job.cancel_requested ? "Stopping…" : "Cancel lahar");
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
        !active ? h("section", { class: "section" },
          h("div", { class: "flex flex-wrap gap-2" }, runLaharAgain(id), editLaharAsNew(job))) : null,
        job.artifacts?.length && !active ? h("section", { class: "section" }, h("h2", {}, "Files"), laharFiles(job)) : null,
        h("section", { class: "section" },
          h("dl", { class: "params" },
            h("dt", {}, "Grid"), h("dd", {}, job.grid ? `${num(job.grid.nx)} × ${num(job.grid.ny)}, ${num(job.grid.dx, 1)} m` : active ? "being prepared" : "not prepared"),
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
      if (job.status === "completed") return;
      const p = await ensurePreview(stage, job.dem_id, ctrl.signal);
      if (disposed || ctrl.signal.aborted) return;
      const box = domainBox(job.request, p.meta.crs ?? "EPSG:32749");
      stage.scene.setMarkers([], box);
      stage.scene.focus(box);
      stage.setProbe(terrainProbe(p));
      stage.setTerrainLabel(`Terrain: ${p.meta.name}`);
      stage.setCaption(`${terrainCaption(p, stage.scene.surface)} Dashed box: area of lahar ${id}.`, "Lahar.");
    } catch (e) {
      if (disposed || ctrl.signal.aborted) return;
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
    ctrl.abort();
    clearTimeout(timer);
    results?.();
    stage.setProbe(undefined);
  };
}
