import { useEffect, useRef, useState } from "react";
import type { Vault } from "../lib/types";
import { ChevronDownIcon, StackIcon } from "./ComposerIcons";

interface Props {
  vaults: Vault[];
  scope: string[] | null; // null = all Vaults
  onChange: (scope: string[] | null) => void;
}

export function ScopePicker({ vaults, scope, onChange }: Props) {
  const [open, setOpen] = useState(false);
  const ref = useRef<HTMLDivElement>(null);
  const pillRef = useRef<HTMLButtonElement>(null);

  useEffect(() => {
    if (!open) return;
    const closeOnClick = (e: MouseEvent) => {
      if (ref.current && !ref.current.contains(e.target as Node)) setOpen(false);
    };
    const closeOnEscape = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        e.preventDefault();
        setOpen(false);
        pillRef.current?.focus();
      }
    };
    document.addEventListener("mousedown", closeOnClick);
    document.addEventListener("keydown", closeOnEscape);
    return () => {
      document.removeEventListener("mousedown", closeOnClick);
      document.removeEventListener("keydown", closeOnEscape);
    };
  }, [open]);

  const known = scope?.filter((id) => vaults.some((v) => v.id === id)) ?? null;
  const label =
    known === null
      ? "All vaults"
      : known.length === 0
        ? "No vaults"
        : known.length === 1
          ? vaults.find((v) => v.id === known[0])!.name
          : `${known.length} vaults`;

  function toggle(id: string) {
    const current = known ?? vaults.map((v) => v.id);
    const next = current.includes(id) ? current.filter((x) => x !== id) : [...current, id];
    // Every vault ticked → back to "all", so vaults added later are included too.
    onChange(next.length === vaults.length ? null : next);
  }

  return (
    <div className="scope" ref={ref}>
      <button
        ref={pillRef}
        type="button"
        className={known !== null ? "pill narrowed" : "pill"}
        onClick={() => setOpen(!open)}
        aria-expanded={open}
        aria-haspopup="true"
        title="Which vaults this chat searches"
      >
        <StackIcon />
        <span>{label}</span>
        <ChevronDownIcon />
      </button>
      {open && (
        <div className="scope-menu">
          <div className="scope-menu-title">Search in</div>
          <label title="Includes vaults added later">
            <input type="checkbox" checked={known === null} onChange={() => onChange(known === null ? [] : null)} />
            All vaults
          </label>
          <hr />
          {vaults.map((v) => (
            <label key={v.id}>
              <input type="checkbox" checked={known === null || known.includes(v.id)} onChange={() => toggle(v.id)} />
              {v.name}
            </label>
          ))}
          {vaults.length === 0 && <div className="muted scope-empty">No vaults registered.</div>}
        </div>
      )}
    </div>
  );
}
