// Form fields shared by the views that set up a run.
import { h } from "./dom";
import { notation } from "./notation";
import { helpText, withInfo } from "./section";

export interface NumOpts {
  min?: number;
  max?: number;
  step?: number;
  help?: string;
  /** A caveat: always visible, unlike `help`. */
  warning?: string;
  digits?: number;
  hideLabel?: boolean;
}

/** Number fields of one view, with ids that stay the same when the view is drawn again. */
export class Fields {
  /** What the next fields belong to, such as one source; part of their ids. */
  scope = "scenario";
  private counts = new Map<string, number>();
  private onValid: () => void;
  private onInvalid: () => void;

  /** `onValid` runs after a field stored its value, `onInvalid` when it cannot. */
  constructor(onValid: () => void, onInvalid: () => void) {
    this.onValid = onValid;
    this.onInvalid = onInvalid;
  }

  /** Call this before the view is drawn again. */
  reset(): void {
    this.counts.clear();
    this.scope = "scenario";
  }

  /** `get` returns null for a value that the user has not entered yet. */
  num(label: string, unit: string, get: () => number | null, set: (v: number) => void, o: NumOpts = {}): HTMLElement {
    const slug = label.replace(/\W+/g, "-").toLowerCase();
    const fieldKey = `${this.scope}-${slug}`;
    const ordinal = this.counts.get(fieldKey) ?? 0;
    this.counts.set(fieldKey, ordinal + 1);
    const id = `f-${this.scope}-${slug}-${ordinal}`;
    const err = h("span", { class: "error-text", id: `${id}-err` });
    const input = h("input", {
      id,
      type: "number",
      inputmode: o.step === 1 ? "numeric" : "decimal",
      value: String(get() ?? ""),
      "data-committed": String(get() ?? ""),
      required: true,
      min: o.min,
      max: o.max,
      step: o.step ?? "any",
      "aria-describedby": o.help || o.warning ? `${id}-help ${id}-err` : `${id}-err`,
    });
    const labelEl = h("label", { for: id, class: o.hideLabel ? "sr-only" : undefined }, notation(label));
    const wrapEl = h(
      "div",
      { class: "field" },
      o.help && !o.warning ? withInfo(labelEl, `${id}-help`, label) : labelEl,
      h("div", { class: "input-unit" }, input, unit ? h("span", {}, unit) : null),
      o.warning ? h("span", { class: "help", id: `${id}-help` }, o.warning) : o.help ? helpText(`${id}-help`, o.help) : null,
      err,
    );
    input.addEventListener("input", () => {
      const v = Number(input.value);
      const bad =
        input.value === "" || !Number.isFinite(v) || !input.validity.valid;
      wrapEl.classList.toggle("invalid", bad);
      input.setAttribute("aria-invalid", String(bad));
      err.textContent = bad ? `Enter ${input.validity.stepMismatch && o.step === 1 ? "a whole number" : "a value"}${o.min !== undefined ? ` from ${o.min}` : ""}${o.max !== undefined ? ` to ${o.max}` : ""}${unit ? ` ${unit}` : ""}.` : "";
      if (!bad) {
        set(v);
        input.dataset.committed = String(v);
        this.onValid();
      } else this.onInvalid();
    });
    return wrapEl;
  }
}

/** A choice between a few options that are all visible. */
export function seg<T extends string>(label: string, options: [T, string, string?][], value: T, onPick: (v: T) => void, unavailable: Partial<Record<T, string>> = {}, inline = false): HTMLElement {
  // aria-labelledby takes space-separated ids, so the label text must be slugged
  const lblId = `seg-${label.toLowerCase().replace(/[^a-z0-9]+/g, "-")}`;
  const reasons = [...new Set(Object.values(unavailable) as string[])];
  return h(
    "div",
    { class: `field${inline ? " inline-field" : ""}` },
    h("span", { class: "label", id: lblId }, label),
    h(
      "div",
      { class: "seg", role: "group", "aria-labelledby": lblId, "aria-describedby": reasons.length ? `${lblId}-why` : undefined },
      options.map(([v, text, small]) =>
        h(
          "button",
          { type: "button", "data-focus-key": `${lblId}-${v}`, "aria-pressed": String(v === value), disabled: unavailable[v] !== undefined, onclick: () => onPick(v) },
          text,
          small ? h("small", {}, small) : null,
        ),
      ),
    ),
    reasons.length ? h("span", { class: "help", id: `${lblId}-why` }, reasons.join(" ")) : null,
  );
}

export function hasInvalid(panel: HTMLElement): boolean {
  return Boolean(panel.querySelector('[aria-invalid="true"]'));
}

/** Remember the focus and the invalid entries of a panel. Call the result after drawing it again. */
export function keepInput(panel: HTMLElement): () => void {
  const focused = document.activeElement as HTMLElement | null;
  const focusKey = panel.contains(focused) ? focused?.id || focused?.dataset.focusKey : undefined;
  const invalid = [...panel.querySelectorAll<HTMLInputElement>('input[aria-invalid="true"][id]')].map(el => ({id: el.id, value: el.value, committed: el.dataset.committed, error: el.closest(".field")?.querySelector(".error-text")?.textContent ?? ""}));
  return () => {
    for (const item of invalid) {
      const input = panel.querySelector<HTMLInputElement>(`#${CSS.escape(item.id)}`);
      if (!input || input.dataset.committed !== item.committed) continue;
      input.value = item.value;
      input.setAttribute("aria-invalid", "true");
      const field = input.closest(".field");
      field?.classList.add("invalid");
      const error = field?.querySelector(".error-text");
      if (error) error.textContent = item.error;
    }
    if (focusKey) {
      const element = panel.querySelector<HTMLElement>(`#${CSS.escape(focusKey)}, [data-focus-key="${CSS.escape(focusKey)}"]`);
      element?.focus({ preventScroll: true });
    }
    for (const input of panel.querySelectorAll('[aria-invalid="true"]')) input.closest("details")?.setAttribute("open", "");
  };
}
