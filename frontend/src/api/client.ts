// Typed client for the titan3d API. Types come from the generated
// `schema.d.ts` (`npm run gen:api` reads backend/openapi.json).
import type { RawLaharArea } from "../data/bundle";
import type { components } from "./schema";

type S = components["schemas"];
export type Dem = S["DemOut"];
export type Scenario = S["ScenarioRequest"];
export type Pile = S["PileIn"];
export type Material = S["MaterialIn"];
export type FluxSource = S["FluxSourceIn"];
export type Simulation = S["SimulationOut"];
export type SimulationSummary = S["SimulationSummary"];
export type SimulationPage = S["SimulationPage"];
export type SimulationCreated = S["SimulationCreated"];
export type FrameStats = S["FrameStatsOut"];
export type DischargeLine = S["PlaneIn"];
export type MeasuringPoint = S["PointIn"];
export type Estimate = S["ScenarioEstimate"];
export type ImportResult = S["ScenarioImportOut"];
export type Capabilities = S["CapabilitiesOut"];
export type SystemOut = S["SystemOut"];
export type LaharRequest = S["LaharRequest"];
export type LaharPreviewRequest = S["LaharPreviewRequest"];
export type Lahar = S["LaharOut"];
export type LaharSummary = S["LaharSummary"];
export type DepositSource = S["DepositIn"];
export type LaharPoints = S["LaharPointsOut"];
export type LaharSection = S["LaharSectionOut"];
export type SectionLine = S["SectionLineOut"];
export type JobStatus = Simulation["status"];
export type Artifact =
  | "max_depth.tif"
  | "max_speed.tif"
  | "max_solid_depth.tif"
  | "max_fluid_depth.tif"
  | "max_solid_speed.tif"
  | "max_fluid_speed.tif"
  | "final_solid_fraction.tif"
  | "inundation.geojson"
  | "inundation.kml"
  | "measurements.csv"
  | "scenario.yaml"
  | "summary.json"
  | "run.log"
  | "native.log"
  | "native-input.py"
  | "native-manifest.json";

export type LaharArtifact =
  | "zones.tif"
  | "zones.geojson"
  | "zones.kml"
  | "probability.tif"
  | "probability.geojson"
  | "points.geojson"
  | "proximal_zone.geojson"
  | "streams.tif"
  | "summary.json"
  | "lahar.yaml"
  | "run.log";

export type CombinedFile = "combined.tif" | "combined.geojson" | "combined.kml" | "combined.json";

/** The API's address: the page's own server, unless `VITE_API_BASE_URL` names another. */
export const API_BASE = `${String(import.meta.env.VITE_API_BASE_URL ?? "").trim().replace(/\/+$/, "")}/api/v1`;

export class ApiError extends Error {
  readonly status: number;
  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

/** True: the server answered. False: no answer. Null: an answer that may come from a proxy. */
type Answer = boolean | null;
let report: (answer: Answer) => void = () => undefined;
/** Tell the connection state about every request. */
export function onAnswer(f: (answer: Answer) => void): void {
  report = f;
}

/** `fetch` that names the problem when the server does not answer. */
export async function call(url: string, init?: RequestInit): Promise<Response> {
  let res: Response;
  try {
    res = await fetch(url, init);
  } catch (e) {
    if (init?.signal?.aborted) throw e;
    report(false);
    throw new ApiError(0, "The titan3d server is not responding");
  }
  report(res.status >= 500 ? null : true);
  return res;
}

async function errorMessage(res: Response): Promise<string> {
  try {
    const body = await res.json();
    if (typeof body.detail === "string") return body.detail;
    if (Array.isArray(body.detail)) {
      return body.detail
        .map((d: { loc?: unknown[]; msg?: string }) =>
          [(d.loc ?? []).filter((p) => p !== "body").join("."), (d.msg ?? "").replace(/^Value error, /, "")].filter(Boolean).join(": "),
        )
        .join("; ");
    }
  } catch {
    /* not JSON */
  }
  return `${res.status} ${res.statusText}`;
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await call(API_BASE + path, init);
  if (!res.ok) throw new ApiError(res.status, await errorMessage(res));
  if (res.status === 204) return undefined as T;
  return (await res.json()) as T;
}

async function blob(path: string, init: RequestInit): Promise<Blob> {
  const res = await call(API_BASE + path, init);
  if (!res.ok) throw new ApiError(res.status, await errorMessage(res));
  return res.blob();
}

/** A file, with other form fields that are left out when empty. */
const upload = (file: File, fields: Record<string, string> = {}): RequestInit => {
  const body = new FormData();
  body.append("file", file, file.name);
  for (const [k, v] of Object.entries(fields)) if (v) body.append(k, v);
  return { method: "POST", body };
};

const json = (body: unknown): RequestInit => ({
  method: "POST",
  headers: { "Content-Type": "application/json" },
  body: JSON.stringify(body),
});

export const api = {
  health: () => request<S["HealthOut"]>("/health"),
  capabilities: () => request<Capabilities>("/capabilities"),
  system: (refresh = false) => request<SystemOut>(`/system${refresh ? "?refresh=true" : ""}`),
  clearCaches: () => request<S["CacheClearOut"]>("/system/caches/clear", { method: "POST" }),

  listDems: () => request<Dem[]>("/dems"),
  getDem: (id: string) => request<Dem>(`/dems/${encodeURIComponent(id)}`),
  deleteDem: (id: string) =>
    request<void>(`/dems/${encodeURIComponent(id)}`, { method: "DELETE" }),
  demPreviewUrl: (id: string, maxCells = 512) =>
    `${API_BASE}/dems/${encodeURIComponent(id)}/preview?max_cells=${maxCells}`,

  /** Multi-file upload with byte-level progress (fetch has no upload progress). */
  uploadDem(
    files: File[],
    name: string,
    onProgress: (loaded: number, total: number) => void,
  ): Promise<Dem> {
    return new Promise((resolve, reject) => {
      const form = new FormData();
      for (const f of files) form.append("files", f, f.name);
      form.append("name", name);
      const xhr = new XMLHttpRequest();
      xhr.open("POST", `${API_BASE}/dems`);
      xhr.responseType = "json";
      xhr.upload.onprogress = (e) => e.lengthComputable && onProgress(e.loaded, e.total);
      xhr.onload = () => {
        if (xhr.status >= 200 && xhr.status < 300) resolve(xhr.response as Dem);
        else {
          const detail = (xhr.response as { detail?: string } | null)?.detail;
          reject(new ApiError(xhr.status, detail ?? `Upload failed (${xhr.status})`));
        }
      };
      xhr.onerror = () => {
        report(false);
        reject(new ApiError(0, "The connection to the server was lost during the upload"));
      };
      xhr.send(form);
    });
  },

  /** Colima terrain with a material map, which the server downloads once. */
  addColima: () => request<Dem>("/dems/examples/colima", { method: "POST" }),
  setMaterial(id: string, file: File): Promise<Dem> {
    const form = new FormData();
    form.append("file", file, file.name);
    return request<Dem>(`/dems/${encodeURIComponent(id)}/material`, { method: "PUT", body: form });
  },
  removeMaterial: (id: string) => request<Dem>(`/dems/${encodeURIComponent(id)}/material`, { method: "DELETE" }),

  defaultScenario: () => request<Scenario>("/scenarios/default"),
  presets: () => request<Record<string, number>>("/scenarios/presets"),
  estimate: (s: Scenario) => request<Estimate>("/scenarios/estimate?preflight=true", json(s)),
  exportYaml: (s: Scenario) => blob("/scenarios/export", json(s)),
  importYaml: (file: File) => request<ImportResult>("/scenarios/import", upload(file)),

  createSimulation: (s: Scenario) => request<SimulationCreated>("/simulations", json(s)),
  /** Newest first; at most 200 at a time. */
  listSimulations: (limit: number, offset = 0) => request<SimulationPage>(`/simulations?limit=${limit}&offset=${offset}`),
  getSimulation: (id: string) => request<Simulation>(`/simulations/${id}`),
  frames: (id: string) => request<FrameStats[]>(`/simulations/${id}/frames`),
  cancel: (id: string) => request<Simulation>(`/simulations/${id}/cancel`, { method: "POST" }),
  duplicate: (id: string) =>
    request<SimulationCreated>(`/simulations/${id}/duplicate`, { method: "POST" }),
  deleteSimulation: (id: string) =>
    request<void>(`/simulations/${id}`, { method: "DELETE" }),
  resultUrl: (id: string, maxCells = 640) => `${API_BASE}/simulations/${id}/result?max_cells=${maxCells}`,
  fileUrl: (id: string, name: Artifact) => `${API_BASE}/simulations/${id}/files/${name}`,

  /** Streams and starting points. The first preview of an area can take up to a minute. */
  previewLahar: (req: LaharPreviewRequest, maxCells = 1024) =>
    request<RawLaharArea>(`/lahars/preview?max_cells=${maxCells}`, json(req)),
  /** Points of a GeoPackage, GeoJSON or CSV file, or what the server needs to read them. */
  readLaharPoints: (file: File, epsg: string, layer: string) => request<LaharPoints>("/lahars/points", upload(file, { epsg, layer })),
  exportLahar: (req: LaharRequest) => blob("/lahars/export", json(req)),
  importLahar: (file: File) => request<S["LaharImportOut"]>("/lahars/import", upload(file)),
  createLahar: (req: LaharRequest) => request<S["LaharCreated"]>("/lahars", json(req)),
  getLahar: (id: string) => request<Lahar>(`/lahars/${encodeURIComponent(id)}`),
  cancelLahar: (id: string) => request<Lahar>(`/lahars/${encodeURIComponent(id)}/cancel`, { method: "POST" }),
  /** Newest first; at most 200 at a time. */
  listLahars: (limit: number, offset = 0) => request<S["LaharPage"]>(`/lahars?limit=${limit}&offset=${offset}`),
  /** The cross-section nearest to a place, or at a distance along the channel of `point`. */
  laharSection: (id: string, at: { point?: string; lon?: number; lat?: number; distance_km?: number }, signal?: AbortSignal) =>
    request<LaharSection>(`/lahars/${encodeURIComponent(id)}/section?${new URLSearchParams(Object.entries(at).flatMap(([k, v]) => (v === undefined ? [] : [[k, String(v)]])))}`, { signal }),
  duplicateLahar: (id: string) => request<S["LaharCreated"]>(`/lahars/${encodeURIComponent(id)}/duplicate`, { method: "POST" }),
  deleteLahar: (id: string) => request<void>(`/lahars/${encodeURIComponent(id)}`, { method: "DELETE" }),
  laharResultUrl: (id: string, maxCells = 1024) => `${API_BASE}/lahars/${encodeURIComponent(id)}/result?max_cells=${maxCells}`,
  /** A lahar and a Titan3D run on one map, on the grid of the lahar's result. */
  combinedUrl: (id: string, simulation: string, maxCells = 1024) =>
    `${API_BASE}/lahars/${encodeURIComponent(id)}/combined/${encodeURIComponent(simulation)}?max_cells=${maxCells}`,
  combinedFileUrl: (id: string, simulation: string, name: CombinedFile) =>
    `${API_BASE}/lahars/${encodeURIComponent(id)}/combined/${encodeURIComponent(simulation)}/files/${name}`,
  laharFileUrl: (id: string, name: LaharArtifact) => `${API_BASE}/lahars/${encodeURIComponent(id)}/files/${name}`,
};
