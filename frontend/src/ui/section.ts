// Collapsible panel sections with a one-line summary, and help texts behind a button.
import { h } from "./dom";

type Content = Node | null | undefined | false;

/** Sections of one view. It remembers which are open while the page is loaded. */
export class Folds {
  private open: Set<string>;
  private summaries = new Map<string, () => string>();

  constructor(open: string[]) {
    this.open = new Set(open);
  }

  /** `summary` is read again by `refresh`, so it follows values as they are typed. */
  section(id: string, title: string, summary: (() => string) | null, ...children: (Content | Content[])[]): HTMLDetailsElement {
    if (summary) this.summaries.set(id, summary);
    const root = h("details", { class: "section fold", id: `sec-${id}`, open: this.open.has(id) },
      h("summary", { "data-focus-key": `sec-${id}` },
        h("h2", {}, title),
        h("span", { class: "fold-summary" }, summary?.() ?? "")),
      h("div", { class: "fold-body" }, ...children));
    root.addEventListener("toggle", () => {
      if (!root.isConnected) return;
      if (root.open) this.open.add(id);
      else this.open.delete(id);
    });
    return root;
  }

  expand(id: string): void {
    this.open.add(id);
    const root = document.querySelector<HTMLDetailsElement>(`#sec-${id}`);
    if (root) root.open = true;
  }

  refresh(panel: HTMLElement): void {
    for (const [id, summary] of this.summaries) {
      const root = panel.querySelector(`#sec-${id}`);
      const text = root?.querySelector(".fold-summary");
      if (!root || !text) continue;
      const wrong = Boolean(root.querySelector('[aria-invalid="true"]'));
      text.classList.toggle("text-err", wrong);
      text.textContent = wrong ? "Needs a correction" : summary();
    }
  }
}

const shown = new Set<string>();

/** A label with a button that shows the help text `helpId` below its field. */
export function withInfo(label: HTMLElement, helpId: string, about: string): HTMLElement {
  const button = h("button", {
    type: "button",
    class: "info",
    "data-focus-key": `info-${helpId}`,
    "aria-label": `About: ${about}`,
    "aria-expanded": String(shown.has(helpId)),
    "aria-controls": helpId,
    onclick: () => {
      const on = !shown.has(helpId);
      if (on) shown.add(helpId);
      else shown.delete(helpId);
      button.setAttribute("aria-expanded", String(on));
      const text = document.getElementById(helpId);
      if (text) text.hidden = !on;
    },
  }, "?");
  return h("div", { class: "label-row" }, label, button);
}

/** Help text that `withInfo` shows and hides. Assistive technology can always read it. */
export function helpText(id: string, ...text: (Node | string)[]): HTMLElement {
  return h("span", { class: "help", id, hidden: !shown.has(id) }, ...text);
}
