// Actions on a saved run, shared by Runs, Results and the ended-run view.
import { api, type Simulation } from "../api/client";
import { server } from "../app/server";
import { store } from "../app/store";
import { h, toast } from "./dom";

/** Repeat a run. Disabled, with the reason, while the server cannot run its engine. */
export function runAgain(job: Simulation, small = true): HTMLElement {
  const noteId = `again-${job.id}`;
  const button = h("button", {
    type: "button",
    class: `btn${small ? " small" : ""}`,
    onclick: async () => {
      button.disabled = true;
      try {
        const d = await api.duplicate(job.id);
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
    const missing = job.scenario.numerics?.engine === "titan2d" && server.originalProblem !== null;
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
