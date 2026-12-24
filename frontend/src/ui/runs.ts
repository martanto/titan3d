// Runs view: history of simulations with live progress, open / run again / delete.
import { api, type SimulationSummary } from "../api/client";
import { store, solverName } from "../app/store";
import { h, kids } from "./dom";
import { dateTime, duration, num } from "./format";
import { runAgain } from "./run-actions";
import type { Stage } from "./stage";
import { ensurePreview, terrainCaption, terrainProbe } from "./terrain";

const PAGE = 50;
const MAX_REQUEST = 200;

export function mountRuns(stage: Stage, panel: HTMLElement): () => void {
  let disposed = false;
  let runs: SimulationSummary[] = [];
  let total = 0;
  let wanted = PAGE;
  let error: string | null = null;
  const confirming = new Set<string>();
  const list = h("ul", { class: "runs", "aria-live": "polite" });

  const count = h("p", { class: "note" });
  const more = h("button", {
    type: "button",
    class: "btn small justify-self-start",
    onclick: async () => {
      const first = runs.length;
      wanted = first + PAGE;
      more.disabled = true;
      await refresh();
      more.disabled = false;
      // the button is gone on the last page: keep the keyboard at the first new run
      list.querySelectorAll<HTMLAnchorElement>(".run-top a")[first]?.focus();
    },
  }, "Load more runs");

  function item(j: SimulationSummary): HTMLElement {
    const active = j.status === "running" || j.status === "queued";
    const del = h(
      "button",
      {
        type: "button",
        class: "btn small danger",
        onclick: async () => {
          if (!confirming.has(j.id)) {
            confirming.add(j.id);
            render();
            return;
          }
          await api.deleteSimulation(j.id);
          if (store.lastRun === j.id) store.lastRun = null;
          confirming.delete(j.id);
          await refresh();
        },
      },
      confirming.has(j.id) ? "Confirm delete" : "Delete",
    );
    const dx = j.dx === null ? "" : `${num(j.dx)} m`;
    const grid = j.grid_shape ? `${num(j.grid_shape[1])} × ${num(j.grid_shape[0])}${dx && ` @ ${dx}`}` : dx && `Δx ${dx}`;
    const setup = [
      j.engine === null ? "saved by an incompatible version" : solverName(j.model ?? undefined, j.engine),
      grid && `${j.engine === "titan2d" ? "output " : ""}${grid}`,
    ].filter(Boolean).join(" · ");
    return h(
      "li",
      { class: "run" },
      h(
        "div",
        { class: "run-top" },
        h("a", { href: `#/run/${j.id}` }, j.name),
        h("span", { class: `status ${j.status}` }, j.status),
      ),
      active
        ? h(
            "div",
            {
              class: "minibar",
              role: "progressbar",
              "aria-label": `${j.name} progress`,
              "aria-valuenow": Math.round(j.progress.fraction * 100),
              "aria-valuemin": 0,
              "aria-valuemax": 100,
            },
            h("span", { style: `width:${Math.round(j.progress.fraction * 100)}%` }),
          )
        : null,
      h(
        "span",
        { class: "meta" },
        `${dateTime(j.created_at)} · ${j.dem_id} · ${setup} · ${num(j.t_end)} s`,
        j.status === "completed" ? ` · ${duration(j.progress.elapsed_s)} solver time` : "",
        active ? ` · t = ${num(j.progress.sim_t, 1)} s` : "",
      ),
      j.error ? h("span", { class: "meta text-err" }, j.error) : null,
      h(
        "div",
        { class: "flex flex-wrap gap-2" },
        h("a", { class: "btn small", href: `#/run/${j.id}` }, j.status === "completed" ? "Open results" : active ? "Follow progress" : "Details"),
        j.engine === null ? null : runAgain(j.id, j.engine),
        del,
      ),
    );
  }

  function render(): void {
    list.replaceChildren(...runs.map(item));
    count.textContent = runs.length < total ? `Newest ${num(runs.length)} of ${num(total)} runs` : `${num(total)} ${total === 1 ? "run" : "runs"}`;
    const body = panel.querySelector(".panel-body");
    if (!body) return;
    body.replaceChildren(...kids(
      error ? h("div", { class: "alert", role: "alert" }, h("strong", {}, "Cannot load runs: "), error) : null,
      runs.length
        ? h(
            "div",
            { class: "grid gap-3 pt-3" },
            count,
            list,
            runs.length < total ? more : null,
          )
        : h(
            "div",
            { class: "empty" },
            h("p", {}, "No simulations yet."),
            h("p", { class: "note" }, "Set up a release on the map and press Run simulation; every run is kept here with its configuration and outputs."),
            h("a", { class: "btn", href: "#/setup" }, "Go to setup"),
          ),
    ));
  }

  async function refresh(): Promise<void> {
    try {
      const loaded = new Map<string, SimulationSummary>();
      let page;
      let offset = 0;
      do {
        page = await api.listSimulations(Math.min(wanted - offset, MAX_REQUEST), offset);
        // a run started meanwhile shifts the pages, so one may arrive twice
        for (const j of page.items) loaded.set(j.id, j);
        offset += page.items.length;
      } while (page.items.length && offset < Math.min(wanted, page.total));
      runs = [...loaded.values()];
      total = page.total;
      error = null;
    } catch (e) {
      error = (e as Error).message;
    }
    if (!disposed) render();
  }

  panel.replaceChildren(
    h("div", { class: "panel-head" }, h("h1", {}, "Runs"), h("span", { class: "sub" }, "Queued, running and finished simulations on this server.")),
    h("div", { class: "panel-body" }),
  );
  stage.setBadges([]);
  stage.setColourbar(null);
  stage.onPick(undefined);
  stage.setCaption("Select a run to see its progress or results.", "Runs.");
  // the stage always carries a figure: show the current terrain on direct load
  (async () => {
    try {
      if (!store.dems.length) store.dems = await api.listDems();
      const dem =
        store.dems.find((d) => d.id === store.scenario?.dem_id && d.status === "ready") ??
        store.dems.find((d) => d.status === "ready");
      if (!dem || disposed) return;
      const p = await ensurePreview(stage, dem.id);
      if (disposed) return;
      stage.scene.setMarkers([]);
      stage.setProbe(terrainProbe(p));
      stage.setTerrainLabel(`Terrain: ${dem.name}`);
      stage.setCaption(`${terrainCaption(p, stage.scene.surface)} Select a run to see its progress or results.`, "Runs.");
    } catch {
      /* terrain is context only; the list still works */
    }
  })();
  refresh();
  const timer = setInterval(() => {
    if (runs.some((j) => j.status === "running" || j.status === "queued")) refresh();
  }, 2500);
  return () => {
    disposed = true;
    clearInterval(timer);
    stage.setProbe(undefined);
  };
}
