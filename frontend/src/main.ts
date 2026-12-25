// titan3d frontend entry: hash router over Setup, Runs and Run (progress → results).
import "./styles/app.css";
import { ApiError, api } from "./api/client";
import { server } from "./app/server";
import { loadDraft as laharDraft } from "./app/lahar";
import { store } from "./app/store";
import { h, toast } from "./ui/dom";
import { editAsNew, runAgain } from "./ui/run-actions";
import { mountSetup } from "./ui/setup";
import { Stage } from "./ui/stage";

const panel = document.getElementById("panel") as HTMLElement;
const tabRun = document.getElementById("tabRun") as HTMLAnchorElement;
const workspace = document.querySelector(".workspace") as HTMLElement;
const systemPage = document.getElementById("systemPage") as HTMLElement;
const examplesPage = document.getElementById("examplesPage") as HTMLElement;
const guidelinePage = document.getElementById("guidelinePage") as HTMLElement;

// The panel can be hidden to give the map the full width. Runs needs it, so it always shows there.
const app = document.getElementById("app")!;
const panelBtn = document.getElementById("panelBtn") as HTMLButtonElement;
let panelHidden = localStorage.getItem("titan3d.panel") === "hidden";
function applyPanel(route: string): void {
  panelBtn.hidden = !["setup", "lahar", "run"].includes(route);
  app.classList.toggle("panel-hidden", panelHidden && !panelBtn.hidden);
  panelBtn.setAttribute("aria-expanded", String(!panelHidden));
  panelBtn.title = panelHidden ? "Show the panel" : "Hide the panel";
}
panelBtn.addEventListener("click", () => {
  panelHidden = !panelHidden;
  localStorage.setItem("titan3d.panel", panelHidden ? "hidden" : "shown");
  applyPanel("setup");
});

/** The System page replaces the map workspace (and pauses 3D rendering). */
function showWorkspace(on: boolean): void {
  workspace.hidden = !on;
  systemPage.hidden = on;
  stage.scene.paused = !on;
}

// ------------------------------------------------------------------ brand
api
  .health()
  .then((v) => {
    const el = document.getElementById("appVersion")!;
    el.textContent = `v${v.version} · `;
    el.title = `titan3d ${v.version} (${v.commit})`;
  })
  .catch(() => {});

// ------------------------------------------------------------------ server
const serverBar = document.getElementById("serverBar")!;
let wasUp = true;
server.on(() => {
  if (server.up === wasUp) return;
  wasUp = server.up;
  serverBar.replaceChildren(...(server.up ? [] : [
    h("span", {}, h("strong", {}, "Server not responding. "), `Trying ${server.address} every few seconds. Your setup is kept in this browser.`),
    h("button", { type: "button", class: "btn small", onclick: () => void server.check() }, "Retry now"),
  ]));
  if (!server.up) return;
  toast("The server is back.");
  // Setup and Lahar continue by themselves once they have a terrain, so that typed values stay.
  const tab = document.querySelector(".tabs a[aria-current]")?.getAttribute("data-tab");
  const terrain = tab === "setup" ? store.scenario?.dem_id : location.hash === "#/lahar" ? laharDraft()?.dem_id : null;
  if (server.missed && !(terrain && store.previewFor === terrain)) void route();
});

// ------------------------------------------------------------------ theme
const THEMES = ["system", "light", "dark"] as const;
type Theme = (typeof THEMES)[number];
function applyTheme(t: Theme): void {
  if (t === "system") delete document.documentElement.dataset.theme;
  else document.documentElement.dataset.theme = t;
  localStorage.setItem("titan3d.theme", t);
  const btn = document.getElementById("themeBtn")!;
  btn.title = `Colour theme: ${t}`;
  btn.setAttribute("aria-label", `Colour theme: ${t}. Switch theme`);
}
applyTheme((localStorage.getItem("titan3d.theme") as Theme) || "system");
document.getElementById("themeBtn")!.addEventListener("click", () => {
  const cur = (localStorage.getItem("titan3d.theme") as Theme) || "system";
  applyTheme(THEMES[(THEMES.indexOf(cur) + 1) % THEMES.length]);
});

// ------------------------------------------------------------------ stage
let stage: Stage;
try {
  stage = new Stage();
} catch (e) {
  document.getElementById("stageMessage")!.hidden = false;
  document.getElementById("stageMessage")!.replaceChildren(
    h(
      "div",
      { class: "box", role: "alert" },
      h("h2", {}, "3D graphics are unavailable"),
      h("p", { class: "text-muted" }, `This browser could not start WebGL 2 (${(e as Error).message}). Results can still be downloaded from the Runs list.`),
    ),
  );
  throw e;
}

// ----------------------------------------------------------------- router
let cleanup: (() => void) | null = null;
let routeVersion = 0;

function setTabs(route: string): void {
  applyPanel(route);
  for (const a of document.querySelectorAll<HTMLAnchorElement>(".tabs a")) {
    const active = a.dataset.tab === route;
    if (active) {
      a.setAttribute("aria-current", "page");
      if (matchMedia("(max-width: 760px)").matches) a.scrollIntoView({ block: "nearest", inline: "nearest" });
    }
    else a.removeAttribute("aria-current");
  }
  const last = store.lastRun;
  tabRun.href = last ? `#/run/${last}` : "#/run";
  tabRun.setAttribute("aria-disabled", String(!last));
}

async function mountRun(id: string, current: () => boolean): Promise<() => void> {
  let inner: (() => void) | null = null;
  let disposed = false;
  try {
    const [job, { mountResults }, { mountRunning }] = await Promise.all([
      api.getSimulation(id), import("./ui/results"), import("./ui/running"),
    ]);
    if (disposed || !current()) return () => undefined;
    store.lastRun = id;
    setTabs("run");
    const show = (j: typeof job) => {
      if (disposed || !current()) return;
      inner?.();
      if (j.status === "completed") inner = mountResults(stage, panel, j);
      else if (j.status === "running" || j.status === "queued") inner = mountRunning(stage, panel, j, show);
      else inner = mountEnded(j);
    };
    show(job);
  } catch (e) {
    if (!current()) return () => undefined;
    panel.replaceChildren(
      h("div", { class: "panel-head" }, h("h1", {}, e instanceof ApiError && e.status === 404 ? "Run not found" : "Cannot open this run")),
      h("div", { class: "panel-body" }, h("p", { class: "note" }, (e as Error).message), h("a", { class: "btn", href: "#/runs" }, "All runs")),
    );
  }
  return () => {
    disposed = true;
    inner?.();
  };
}

function mountEnded(j: Awaited<ReturnType<typeof api.getSimulation>>): () => void {
  const why: Record<string, string> = {
    failed: "The run stopped with an error.",
    cancelled: "The run was cancelled.",
    interrupted: "The server stopped while this run was in progress.",
  };
  panel.replaceChildren(
    h("div", { class: "panel-head" }, h("h1", {}, j.name), h("span", { class: "sub" }, h("span", { class: `status ${j.status}` }, j.status), ` ${why[j.status] ?? ""}`)),
    h(
      "div",
      { class: "panel-body" },
      h(
        "section",
        { class: "section" },
        j.error ? h("div", { class: "alert", role: "alert" }, h("strong", {}, "Error: "), j.error) : null,
        h("p", { class: "note" }, `Simulated ${j.progress.sim_t.toFixed(1)} of ${j.progress.t_end} s before stopping.`),
        h(
          "div",
          { class: "flex flex-wrap gap-2" },
          runAgain(j.id, j.scenario.numerics?.engine, false),
          editAsNew(j, false),
          j.artifacts?.includes("run.log") ? h("a", { class: "btn", href: api.fileUrl(j.id, "run.log") }, "Solver log") : null,
        ),
      ),
    ),
  );
  stage.setBadges([{ text: j.status, warn: true }]);
  stage.setColourbar(null);
  return () => undefined;
}

async function route(): Promise<void> {
  try {
    await show();
  } catch {
    // A view's code comes from the server too.
    server.missed = true;
    void server.check();
    const page = [systemPage, examplesPage, guidelinePage].find((x) => !x.hidden) ?? panel;
    page.replaceChildren(
      h("div", { class: "panel-head", role: "alert" },
        h("h1", {}, "This view could not be loaded"),
        h("p", { class: "sub" }, "It opens when the server answers again. If it does not, reload the page.")),
    );
  }
}

async function show(): Promise<void> {
  const version = ++routeVersion;
  server.missed = false;
  const current = () => version === routeVersion;
  cleanup?.();
  cleanup = null;
  panel.scrollTop = 0;
  stage.hideMessage();
  const hash = location.hash.replace(/^#\/?/, "");
  const [name, id] = hash.split("/");
  showWorkspace(name !== "system" && name !== "examples" && name !== "visual-guideline");
  systemPage.hidden = name !== "system";
  examplesPage.hidden = name !== "examples";
  guidelinePage.hidden = name !== "visual-guideline";
  if (name === "visual-guideline") {
    setTabs("visual-guideline");
    const { mountVisualGuideline } = await import("./ui/visual-guideline");
    if (current()) cleanup = mountVisualGuideline(guidelinePage);
  } else if (name === "examples") {
    setTabs("examples");
    const { mountExamples } = await import("./ui/examples");
    if (current()) cleanup = mountExamples(examplesPage);
  } else if (name === "system") {
    setTabs("system");
    const { mountSystem } = await import("./ui/system");
    if (current()) cleanup = mountSystem(systemPage);
  } else if (name === "lahar") {
    setTabs("lahar");
    if (id) {
      const { mountLaharRun } = await import("./ui/lahar-run");
      if (current()) cleanup = mountLaharRun(stage, panel, id);
    } else {
      const { mountLaharSetup } = await import("./ui/lahar-setup");
      if (current()) cleanup = mountLaharSetup(stage, panel);
    }
  } else if (name === "runs") {
    setTabs("runs");
    const { mountRuns } = await import("./ui/runs");
    if (current()) cleanup = mountRuns(stage, panel, id === "lahar" ? "lahar" : "simulation");
  } else if (name === "run" && id) {
    setTabs("run");
    const dispose = await mountRun(id, current);
    if (current()) cleanup = dispose;
    else dispose();
  } else if (name === "run" && store.lastRun) {
    location.hash = `#/run/${store.lastRun}`;
  } else {
    setTabs("setup");
    cleanup = mountSetup(stage, panel);
  }
}

store.on(() => {
  setTabs(document.querySelector(".tabs a[aria-current]")?.getAttribute("data-tab") ?? "setup");
});
addEventListener("hashchange", () => void route());
server.start();
void route();
