// Runs view: history of simulations and lahars with live progress, open / run again / delete.
import { api, type LaharSummary, type SimulationSummary } from "../api/client";
import { FLOW_NAMES, lastLahar } from "../app/lahar";
import { store, solverName } from "../app/store";
import { h, kids } from "./dom";
import { keepInput, seg } from "./fields";
import { dateTime, duration, num, sharesText, volumesText } from "./format";
import { runAgain, runLaharAgain } from "./run-actions";
import type { Stage } from "./stage";
import { ensurePreview, terrainCaption, terrainProbe } from "./terrain";

const PAGE = 50;
const MAX_REQUEST = 200;

export type RunKind = "simulation" | "lahar";
type Run = SimulationSummary | LaharSummary;

/** What differs between the two lists. */
interface Kind<R extends Run> {
  href: (id: string) => string;
  list: (limit: number, offset: number) => Promise<{ items: R[]; total: number }>;
  remove: (id: string) => Promise<void>;
  /** What was calculated, beside the date and the terrain. */
  setup: (j: R) => string;
  again: (j: R) => HTMLElement | null;
  one: string;
  empty: [string, string, string, string]; // title, advice, button, its address
}

const gridText = (j: Run): string => {
  const dx = j.dx === null ? "" : `${num(j.dx, Number.isInteger(j.dx) ? 0 : 1)} m`;
  return j.grid_shape ? `${num(j.grid_shape[1])} × ${num(j.grid_shape[0])}${dx && ` @ ${dx}`}` : dx && `Δx ${dx}`;
};
const OLD = "saved by an incompatible version";

const SIMULATIONS: Kind<SimulationSummary> = {
  href: (id) => `#/run/${id}`,
  list: api.listSimulations,
  remove: async (id) => {
    await api.deleteSimulation(id);
    if (store.lastRun === id) store.lastRun = null;
  },
  setup: (j) => {
    const grid = gridText(j);
    return [
      j.engine === null ? OLD : solverName(j.model ?? undefined, j.engine),
      grid && `${j.engine === "titan2d" ? "output " : ""}${grid}`,
      `${num(j.t_end)} s`,
      j.status === "completed" ? `${duration(j.progress.elapsed_s)} solver time` : "",
      j.status === "running" || j.status === "queued" ? `t = ${num(j.progress.sim_t, 1)} s` : "",
    ].filter(Boolean).join(" · ");
  },
  again: (j) => (j.engine === null ? null : runAgain(j.id, j.engine)),
  one: "run",
  empty: ["No simulations yet.", "Set up a release on the map and press Run simulation; every run is kept here with its configuration and outputs.", "Go to setup", "#/setup"],
};

const LAHARS: Kind<LaharSummary> = {
  href: (id) => `#/lahar/${id}`,
  list: api.listLahars,
  remove: async (id) => {
    await api.deleteLahar(id);
    lastLahar.forget(id);
  },
  setup: (j) => [
    j.volumes_m3 ? `${j.flow_type ? FLOW_NAMES[j.flow_type as keyof typeof FLOW_NAMES] : ""} ${j.fractions ? `${sharesText(j.fractions)} of a Titan3D deposit` : volumesText(j.volumes_m3)}`.trim() : OLD,
    gridText(j),
    j.status === "completed" ? duration(j.progress.elapsed_s) : "",
  ].filter(Boolean).join(" · "),
  again: (j) => (j.volumes_m3 ? runLaharAgain(j.id) : null),
  one: "lahar",
  empty: ["No lahars yet.", "Choose a terrain and starting points in the Lahar tab and press Run lahar; every lahar is kept here with its settings and files.", "Go to Lahar", "#/lahar"],
};

export function mountRuns(stage: Stage, panel: HTMLElement, show: RunKind): () => void {
  let disposed = false;
  let shown = show;
  // each list gets only runs of its own kind
  const kind = () => (shown === "lahar" ? LAHARS : SIMULATIONS) as unknown as Kind<Run>;
  let loading = true;
  let runs: Run[] = [];
  let total = 0;
  let wanted = PAGE;
  let error: string | null = null;
  const confirming = new Set<string>();
  const list = h("ul", { class: "runs", "aria-live": "polite" });

  const body = h("div", { class: "panel-body" });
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

  function item(j: Run): HTMLElement {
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
          await kind().remove(j.id);
          confirming.delete(j.id);
          await refresh();
        },
      },
      confirming.has(j.id) ? "Confirm delete" : "Delete",
    );
    return h(
      "li",
      { class: "run" },
      h(
        "div",
        { class: "run-top" },
        h("a", { href: kind().href(j.id) }, j.name),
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
        `${dateTime(j.created_at)} · ${j.dem_id} · ${kind().setup(j)}`,
      ),
      j.error ? h("span", { class: "meta text-err" }, j.error) : null,
      h(
        "div",
        { class: "flex flex-wrap gap-2" },
        h("a", { class: "btn small", href: kind().href(j.id) }, j.status === "completed" ? "Open results" : active ? "Follow progress" : "Details"),
        kind().again(j),
        del,
      ),
    );
  }

  function render(): void {
    const { one, empty } = kind();
    list.replaceChildren(...runs.map(item));
    count.textContent = runs.length < total ? `Newest ${num(runs.length)} of ${num(total)} ${one}s` : `${num(total)} ${one}${total === 1 ? "" : "s"}`;
    more.textContent = `Load more ${one}s`;
    const restore = keepInput(panel);
    body.replaceChildren(...kids(
      h("div", { class: "pt-3" }, seg("Show", [["simulation", "Titan3D runs"], ["lahar", "Lahars"]], shown, choose)),
      error ? h("div", { class: "alert", role: "alert" }, h("strong", {}, `Cannot load ${one}s: `), error) : null,
      loading ? h("p", { class: "note pt-3" }, `Loading ${one}s…`) : error && !runs.length ? null : runs.length
        ? h(
            "div",
            { class: "grid grid-cols-1 gap-3 pt-3" },
            count,
            list,
            runs.length < total ? more : null,
          )
        : h(
            "div",
            { class: "empty" },
            h("p", {}, empty[0]),
            h("p", { class: "note" }, empty[1]),
            h("a", { class: "btn", href: empty[3] }, empty[2]),
          ),
    ));
    restore();
  }

  function choose(next: RunKind): void {
    if (next === shown) return;
    shown = next;
    history.replaceState(null, "", next === "lahar" ? "#/runs/lahar" : "#/runs");
    [runs, total, wanted, error, loading] = [[], 0, PAGE, null, true];
    confirming.clear();
    render();
    void refresh();
  }

  async function refresh(): Promise<void> {
    const asked = shown;
    try {
      const loaded = new Map<string, Run>();
      let page;
      let offset = 0;
      do {
        page = await kind().list(Math.min(wanted - offset, MAX_REQUEST), offset);
        // a run started meanwhile shifts the pages, so one may arrive twice
        for (const j of page.items) loaded.set(j.id, j);
        offset += page.items.length;
      } while (page.items.length && offset < Math.min(wanted, page.total));
      if (asked !== shown) return;
      runs = [...loaded.values()];
      total = page.total;
      error = null;
    } catch (e) {
      if (asked !== shown) return;
      error = (e as Error).message;
    }
    loading = false;
    if (!disposed) render();
  }

  panel.replaceChildren(
    h("div", { class: "panel-head" }, h("h1", {}, "Runs"), h("span", { class: "sub" }, "Queued, running and finished calculations on this server.")),
    body,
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
  render();
  void refresh();
  const timer = setInterval(() => {
    if (runs.some((j) => j.status === "running" || j.status === "queued")) refresh();
  }, 2500);
  return () => {
    disposed = true;
    clearInterval(timer);
    stage.setProbe(undefined);
  };
}
