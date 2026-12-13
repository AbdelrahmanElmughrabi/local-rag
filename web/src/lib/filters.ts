// Pure helpers for Conversation filters (tags, folders, date range).
import type { FilterOption, Filters } from "./types";

export const EMPTY_FILTERS: Filters = { tags: [], folders: [], date_from: null, date_to: null };

export function isActive(f: Filters | null | undefined): boolean {
  return normalize(f) !== null;
}

/** Returns null when nothing is set, so empty filters save as `null`. */
export function normalize(f: Filters | null | undefined): Filters | null {
  if (!f) return null;
  const tags = f.tags.map((t) => t.trim()).filter(Boolean);
  const folders = f.folders.map((d) => d.trim()).filter(Boolean);
  const date_from = f.date_from?.trim() || null;
  const date_to = f.date_to?.trim() || null;
  if (tags.length === 0 && folders.length === 0 && !date_from && !date_to) return null;
  return { tags, folders, date_from, date_to };
}

function formatDateRange(from: string | null, to: string | null): string | null {
  if (from && to) return `from ${from} to ${to}`;
  if (from) return `since ${from}`;
  if (to) return `until ${to}`;
  return null;
}

function summaryParts(f: Filters | null | undefined): string[] {
  const norm = normalize(f);
  if (!norm) return [];
  const parts: string[] = [];
  for (const tag of norm.tags) parts.push(`#${tag.replace(/^#+/, "")}`);
  for (const folder of norm.folders) parts.push(`${folder.replace(/\/+$/, "")}/`);
  const date = formatDateRange(norm.date_from, norm.date_to);
  if (date) parts.push(date);
  return parts;
}

/** Short pill label: "Filters" when none, the single value for one, or "N filters" for more. */
export function filterLabel(f: Filters | null | undefined): string {
  const parts = summaryParts(f);
  if (parts.length === 0) return "Filters";
  if (parts.length === 1) return parts[0];
  return `${parts.length} filters`;
}

/** Full readable summary for tooltips and not-found hints. */
export function filterSummary(f: Filters | null | undefined): string {
  return summaryParts(f).join(" · ");
}

export function toggleValue(list: string[], value: string): string[] {
  return list.includes(value) ? list.filter((v) => v !== value) : [...list, value];
}

function formatLocalDate(d: Date): string {
  const y = String(d.getFullYear()).padStart(4, "0");
  const m = String(d.getMonth() + 1).padStart(2, "0");
  const day = String(d.getDate()).padStart(2, "0");
  return `${y}-${m}-${day}`;
}

export interface DatePreset {
  label: string;
  from: string;
  to: null;
}

/** Quick date presets using local calendar dates (from set, to open-ended). */
export function datePresets(today: Date): DatePreset[] {
  const y = today.getFullYear();
  const m = today.getMonth();
  const d = today.getDate();
  return [
    { label: "Last 7 days", from: formatLocalDate(new Date(y, m, d - 6)), to: null },
    { label: "Last 30 days", from: formatLocalDate(new Date(y, m, d - 29)), to: null },
    { label: "This year", from: formatLocalDate(new Date(y, 0, 1)), to: null },
  ];
}

/** Filters options by case-insensitive substring while keeping selected values even if missing from options. */
export function visibleOptions(options: FilterOption[], selected: string[], query: string): FilterOption[] {
  const known = new Set(options.map((o) => o.name));
  const missing: FilterOption[] = selected.filter((name) => !known.has(name)).map((name) => ({ name, count: 0 }));
  const all = [...missing, ...options];
  const q = query.trim().toLowerCase();
  if (!q) return all;
  return all.filter((o) => o.name.toLowerCase().includes(q));
}

export const MIN_DATE = "1900-01-01";
export const MAX_DATE = "9999-12-31";
const ISO_DATE = /^\d{4}-\d{2}-\d{2}$/;

function isValidDate(value: string): boolean {
  return ISO_DATE.test(value) && value >= MIN_DATE && value <= MAX_DATE;
}

/** Error message when dates are out of bounds or reversed, else null. */
export function rangeError(f: Filters | null | undefined): string | null {
  if ((f?.date_from && !isValidDate(f.date_from)) || (f?.date_to && !isValidDate(f.date_to))) {
    return `Dates must be between ${MIN_DATE} and ${MAX_DATE}.`;
  }
  if (f?.date_from && f?.date_to && f.date_from > f.date_to) {
    return "From date must be on or before To date.";
  }
  return null;
}

function sameItems(a: string[], b: string[]): boolean {
  return a.length === b.length && a.every((v) => b.includes(v));
}

/** On close with invalid dates, keep saved dates and report whether tags or folders changed. */
export function settleInvalidDraft(
  draft: Filters,
  saved: Filters | null,
): { next: Filters; changed: boolean } {
  const base = saved ?? EMPTY_FILTERS;
  const next: Filters = {
    tags: draft.tags,
    folders: draft.folders,
    date_from: base.date_from,
    date_to: base.date_to,
  };
  const changed = !sameItems(draft.tags, base.tags) || !sameItems(draft.folders, base.folders);
  return { next, changed };
}

/** Runs async saves strictly in order so fast clicks can't overwrite newer state with stale responses. */
export function createSaveQueue<T, R>(
  save: (value: T) => Promise<R>,
  onSaved: (result: R) => void,
  onError: (error: unknown) => void,
) {
  let tail: Promise<void> = Promise.resolve();
  let latest = 0;
  let pending = 0;
  let lastFailed = false;
  let lastError: unknown = null;

  return {
    enqueue(value: T): Promise<void> {
      const seq = ++latest;
      pending++;
      const run = async () => {
        let ok = false;
        let result!: R;
        let error: unknown;
        try {
          result = await save(value);
          ok = true;
        } catch (err) {
          error = err;
        } finally {
          pending--;
        }
        if (seq !== latest) return;
        if (ok) {
          lastFailed = false;
          lastError = null;
          onSaved(result);
        } else {
          lastFailed = true;
          lastError = error;
          onError(error);
        }
      };
      tail = tail.then(run, run);
      return tail;
    },
    version(): number {
      return latest;
    },
    busy(): boolean {
      return pending > 0;
    },
    async idle(): Promise<void> {
      if (pending === 0) return;
      while (true) {
        const current = tail;
        await current;
        if (current === tail) break;
      }
      if (lastFailed) throw lastError;
    },
  };
}
