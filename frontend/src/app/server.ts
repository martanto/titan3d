// Connection to the API, and what the server can run now.
import { API_BASE, api, onAnswer, type Capabilities } from "../api/client";

const POLL_UP = 30_000;
const POLL_DOWN = 3_000;
const TIMEOUT = 10_000;

type Listener = () => void;

class Server {
  /** False after a request got no answer, until the server answers again. */
  up = true;
  /** Null until the server has answered once. */
  capabilities: Capabilities | null = null;
  /** Whether a view lost a request, so that it must load again. */
  missed = false;
  private timer = 0;
  private checking = false;
  private listeners = new Set<Listener>();

  /** Address shown to the user. */
  readonly address = new URL(API_BASE, location.href).origin;

  /** Whether the original Titan2D can run. False until the server confirms it. */
  get originalReady(): boolean {
    return this.capabilities?.engines.some((e) => e.key === "titan2d" && e.available) ?? false;
  }

  /** Why the original Titan2D cannot run, or null when it can or is not known yet. */
  get originalProblem(): string | null {
    const engine = this.capabilities?.engines.find((e) => e.key === "titan2d");
    return engine && !engine.available ? engine.reason ?? "It is not installed" : null;
  }

  start(): void {
    onAnswer((ok) => {
      if (ok === false) {
        this.missed = true;
        this.set(false);
      } else if (ok === null) void this.check();
    });
    addEventListener("focus", () => void this.check());
    addEventListener("online", () => void this.check());
    void this.check();
  }

  /** Ask the server whether it is there, then read what it can run. */
  async check(): Promise<void> {
    if (this.checking) return;
    this.checking = true;
    let ok = false;
    try {
      ok = (await fetch(`${API_BASE}/health`, { signal: AbortSignal.timeout(TIMEOUT) })).ok;
    } catch {
      /* no answer */
    }
    this.checking = false;
    this.set(ok);
    if (ok) await this.readCapabilities();
  }

  async readCapabilities(): Promise<void> {
    try {
      const next = await api.capabilities();
      if (JSON.stringify(next) === JSON.stringify(this.capabilities)) return;
      this.capabilities = next;
      this.emit();
    } catch {
      /* the last known capabilities stay */
    }
  }

  private set(up: boolean): void {
    clearTimeout(this.timer);
    this.timer = window.setTimeout(() => void this.check(), up ? POLL_UP : POLL_DOWN);
    if (up === this.up) return;
    this.up = up;
    this.emit();
  }

  on(f: Listener): () => void {
    this.listeners.add(f);
    return () => this.listeners.delete(f);
  }

  private emit(): void {
    for (const f of [...this.listeners]) f();
  }
}

export const server = new Server();
