// Actions on a saved run, shared by Runs, Results and the ended-run view.
import { api, type Lahar, type Simulation } from "../api/client";
import { lastLahar, newDeposit, newDraft, saveDraft, toDraft } from "../app/lahar";
import { server } from "../app/server";
import { store } from "../app/store";
import { h, toast } from "./dom";
import { anchorOf } from "./terrain";

/** Repeat a run. Disabled, with the reason, while the server cannot run its engine. */
export function runAgain(id: string, engine: string | null | undefined, small = true): HTMLElement {
  const noteId = `again-${id}`;
  const button = h("button", {
    type: "button",
    class: `btn${small ? " small" : ""}`,
    onclick: async () => {
      button.disabled = true;
      try {
        const d = await api.duplicate(id);
        store.lastRun = d.id;
        location.hash = `#/run/${d.id}`;
      } catch (e) {
        toast((e as Error).message, 8000);
        update();
      }
    },
  }, "Run again");
  const note = h("span", { class: "note", id: noteId, hidden: true }, "Running it again needs the original Titan2D, which this server cannot run now.");
  const root = h("span", { class: "contents" }, button, note);
  function update(): void {
    const missing = engine === "titan2d" && server.originalProblem !== null;
    button.disabled = missing;
    note.hidden = !missing;
    if (missing) button.setAttribute("aria-describedby", noteId);
    else button.removeAttribute("aria-describedby");
  }
  update();
  const off = server.on(() => (root.isConnected ? update() : off()));
  return root;
}

/** Open a saved run in Setup. */
export function editAsNew(job: Simulation, small = true): HTMLElement {
  return h("button", {
    type: "button",
    class: `btn${small ? " small" : ""}`,
    onclick: () => {
      if (store.editAsNew(job.scenario)) toast("This run used an earlier solver, which was removed. Setup now uses the Titan2D method, so results will differ.", 8000);
      location.hash = "#/setup";
    },
  }, "Edit as new");
}

/** Repeat a lahar. */
export function runLaharAgain(id: string): HTMLElement {
  const button = h("button", {
    type: "button",
    class: "btn small",
    onclick: async () => {
      button.disabled = true;
      try {
        const d = await api.duplicateLahar(id);
        lastLahar.set(d.id);
        location.hash = `#/lahar/${d.id}`;
      } catch (e) {
        toast((e as Error).message, 8000);
        button.disabled = false;
      }
    },
  }, "Run again");
  return button;
}

/** Open a saved lahar in the Lahar tab. */
export function editLaharAsNew(job: Lahar): HTMLElement {
  return h("button", {
    type: "button",
    class: "btn small",
    onclick: () => {
      const draft = toDraft(job.request);
      if (draft) saveDraft(draft);
      location.hash = "#/lahar";
    },
  }, "Edit as new");
}

/** Set up a lahar that the deposit of a completed run feeds. */
export function startLahar(job: Simulation): HTMLElement {
  return h("button", {
    type: "button",
    class: "btn small",
    onclick: () => {
      const s = job.scenario;
      const from = s.piles?.[0] ?? s.flux_sources?.[0];
      const [lon, lat] = from?.lon != null && from.lat != null ? [from.lon, from.lat] : anchorOf(s);
      saveDraft({ ...newDraft(job.dem_id, { lon, lat }), name: `Lahar from ${job.name}`.slice(0, 120), start: "deposit", deposit: newDeposit(job.id), fit: true });
      location.hash = "#/lahar";
    },
  }, "Start a lahar from this run");
}
