import { useEffect, useRef, useState } from "react";
import { api } from "../lib/api";
import {
  datePresets,
  EMPTY_FILTERS,
  filterLabel,
  filterSummary,
  isActive,
  MAX_DATE,
  MIN_DATE,
  normalize,
  rangeError,
  settleInvalidDraft,
  toggleValue,
  visibleOptions,
} from "../lib/filters";
import type { FilterOptions, Filters } from "../lib/types";
import { ChevronDownIcon, FilterIcon } from "./ComposerIcons";
import { ErrorNote, errorText } from "./ErrorNote";

interface Props {
  scope: string[] | null;
  filters: Filters | null;
  open: boolean;
  onOpenChange: (open: boolean) => void;
  onChange: (filters: Filters | null) => void;
  onOpenVaults: () => void;
}

export function FilterPicker({ scope, filters, open, onOpenChange, onChange, onOpenVaults }: Props) {
  const [draft, setDraft] = useState<Filters>(filters ?? EMPTY_FILTERS);
  const [query, setQuery] = useState("");
  const [options, setOptions] = useState<FilterOptions | null>(null);
  const [loading, setLoading] = useState(false);
  const [loadError, setLoadError] = useState<string | null>(null);
  const ref = useRef<HTMLDivElement>(null);
  const pillRef = useRef<HTMLButtonElement>(null);
  const dialogRef = useRef<HTMLDivElement>(null);
  const searchRef = useRef<HTMLInputElement>(null);
  const draftRef = useRef<Filters>(draft);
  draftRef.current = draft;

  function close() {
    if (rangeError(draftRef.current)) {
      const { next, changed } = settleInvalidDraft(draftRef.current, filters);
      setDraft(next);
      if (changed) onChange(normalize(next));
    }
    onOpenChange(false);
  }
  const closeRef = useRef(close);
  closeRef.current = close;

  useEffect(() => {
    setDraft(filters ?? EMPTY_FILTERS);
  }, [filters]);

  useEffect(() => {
    if (!open) {
      setQuery("");
      setDraft((cur) => (rangeError(cur) ? (filters ?? EMPTY_FILTERS) : cur));
      return;
    }
    const closeOnClick = (e: MouseEvent) => {
      if (ref.current && !ref.current.contains(e.target as Node)) closeRef.current();
    };
    const closeOnEscape = (e: KeyboardEvent) => {
      if (e.key === "Escape" && !e.defaultPrevented) {
        e.preventDefault();
        closeRef.current();
        pillRef.current?.focus();
      }
    };
    document.addEventListener("mousedown", closeOnClick);
    document.addEventListener("keydown", closeOnEscape);
    return () => {
      document.removeEventListener("mousedown", closeOnClick);
      document.removeEventListener("keydown", closeOnEscape);
    };
  }, [open, filters]);

  const scopeKey = scope === null ? "*" : scope.join(",");

  useEffect(() => {
    if (!open) return;
    if (scope !== null && scope.length === 0) {
      setOptions({ ready: true, tags: [], folders: [] });
      setLoading(false);
      setLoadError(null);
      return;
    }
    let cancelled = false;
    setLoading(true);
    setLoadError(null);
    api
      .filterOptions(scope)
      .then((res) => {
        if (!cancelled) {
          setOptions(res);
          setLoading(false);
        }
      })
      .catch((e) => {
        if (!cancelled) {
          setLoadError(errorText(e));
          setLoading(false);
        }
      });
    return () => {
      cancelled = true;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open, scopeKey]);

  const ready = !loading && !loadError && Boolean(options?.ready);

  useEffect(() => {
    if (!open) return;
    if (ready) searchRef.current?.focus();
    else dialogRef.current?.focus();
  }, [open, ready]);

  function apply(next: Filters) {
    setDraft(next);
    if (!rangeError(next)) onChange(normalize(next));
  }

  function clear() {
    setDraft(EMPTY_FILTERS);
    onChange(null);
  }

  const active = isActive(filters);
  const summary = filterSummary(filters);
  const dateErr = rangeError(draft);
  const presets = datePresets(new Date());
  const tags = options ? visibleOptions(options.tags, draft.tags, query) : [];
  const folders = options ? visibleOptions(options.folders, draft.folders, query) : [];

  return (
    <div className="scope filter-picker" ref={ref}>
      <button
        ref={pillRef}
        type="button"
        className={active ? "pill narrowed" : "pill"}
        onClick={() => (open ? close() : onOpenChange(true))}
        aria-expanded={open}
        aria-haspopup="dialog"
        title={summary || "Filter this chat by tag, folder or date"}
      >
        <FilterIcon />
        <span className="pill-label">{filterLabel(filters)}</span>
        <ChevronDownIcon />
      </button>
      {open && (
        <div ref={dialogRef} className="scope-menu filter-menu" role="dialog" aria-label="Chat filters" tabIndex={-1}>
          {loading && <div className="muted filter-state">Loading…</div>}
          {!loading && loadError && <ErrorNote message={loadError} />}
          {!loading && !loadError && options && !options.ready && (
            <div className="filter-not-ready">
              <p className="muted">
                Some notes haven't been read for tags and dates yet. Sync your vaults to use filters.
              </p>
              <button
                type="button"
                className="link"
                onClick={() => {
                  close();
                  onOpenVaults();
                }}
              >
                Open Vaults
              </button>
            </div>
          )}
          {!loading && !loadError && options?.ready && (
            <>
              <input
                ref={searchRef}
                type="search"
                className="filter-search"
                value={query}
                onChange={(e) => setQuery(e.target.value)}
                placeholder="Search tags and folders…"
                aria-label="Search tags and folders"
              />

              <div className="filter-section">
                <div className="scope-menu-title">Tags</div>
                <div className="filter-list">
                  {tags.map((t) => (
                    <label key={t.name}>
                      <input
                        type="checkbox"
                        checked={draft.tags.includes(t.name)}
                        onChange={() => apply({ ...draft, tags: toggleValue(draft.tags, t.name) })}
                      />
                      <span className="filter-opt-name">#{t.name}</span>
                      <span className="filter-opt-count muted">{t.count}</span>
                    </label>
                  ))}
                  {tags.length === 0 && (
                    <div className="muted scope-empty">{query.trim() ? "No matching tags." : "No tags."}</div>
                  )}
                </div>
              </div>

              <div className="filter-section">
                <div className="scope-menu-title">Folders</div>
                <div className="filter-list">
                  {folders.map((f) => (
                    <label key={f.name}>
                      <input
                        type="checkbox"
                        checked={draft.folders.includes(f.name)}
                        onChange={() => apply({ ...draft, folders: toggleValue(draft.folders, f.name) })}
                      />
                      <span className="filter-opt-name">{f.name}/</span>
                      <span className="filter-opt-count muted">{f.count}</span>
                    </label>
                  ))}
                  {folders.length === 0 && (
                    <div className="muted scope-empty">{query.trim() ? "No matching folders." : "No folders."}</div>
                  )}
                </div>
              </div>

              <div className="filter-section">
                <div className="scope-menu-title">Date</div>
                <div className="filter-presets">
                  {presets.map((p) => {
                    const selected = draft.date_from === p.from && draft.date_to === p.to;
                    return (
                      <button
                        key={p.label}
                        type="button"
                        aria-pressed={selected}
                        className={selected ? "small filter-preset active" : "small filter-preset"}
                        onClick={() =>
                          apply(
                            selected
                              ? { ...draft, date_from: null, date_to: null }
                              : { ...draft, date_from: p.from, date_to: p.to },
                          )
                        }
                      >
                        {p.label}
                      </button>
                    );
                  })}
                </div>
                <div className="filter-dates">
                  <label className="filter-date-field">
                    <span>From</span>
                    <input
                      type="date"
                      min={MIN_DATE}
                      max={MAX_DATE}
                      value={draft.date_from ?? ""}
                      onChange={(e) => apply({ ...draft, date_from: e.target.value || null })}
                    />
                  </label>
                  <label className="filter-date-field">
                    <span>To</span>
                    <input
                      type="date"
                      min={MIN_DATE}
                      max={MAX_DATE}
                      value={draft.date_to ?? ""}
                      onChange={(e) => apply({ ...draft, date_to: e.target.value || null })}
                    />
                  </label>
                </div>
                {dateErr && (
                  <div className="filter-error" role="alert">
                    {dateErr}
                  </div>
                )}
                <p className="muted filter-date-note">
                  A note's date: its date or created property, else a date in its file name, else when it was last
                  changed.
                </p>
              </div>
            </>
          )}
          {(active || isActive(draft)) && (
            <div className="filter-footer">
              <button type="button" className="small filter-clear" onClick={clear}>
                Clear filters
              </button>
            </div>
          )}
        </div>
      )}
    </div>
  );
}
