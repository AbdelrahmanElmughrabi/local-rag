import { useState } from "react";
import { api } from "../lib/api";
import { statusProblems } from "../lib/answer";
import type { Status } from "../lib/types";
import { CopyCommand, errorText } from "./ErrorNote";

interface Props {
  status: Status | null;
  backendError: string | null;
  onRetry: () => void;
  onRebuilt: () => Promise<void>;
}

export function StatusBanner({ status, backendError, onRetry, onRebuilt }: Props) {
  const [rebuilding, setRebuilding] = useState(false);
  const [rebuildError, setRebuildError] = useState<string | null>(null);

  if (backendError) {
    return (
      <div className="banner" role="alert">
        <span>{backendError}</span>
        <button className="small" onClick={onRetry}>
          Retry
        </button>
      </div>
    );
  }
  if (!status) return null;
  const problems = statusProblems(status);
  if (problems.length === 0 && !rebuildError) return null;

  async function rebuild() {
    if (!confirm("Rebuild the index? Every vault is re-embedded; this can take a few minutes.")) return;
    setRebuilding(true);
    setRebuildError(null);
    try {
      await api.rebuildIndex();
      await onRebuilt();
    } catch (e) {
      setRebuildError(errorText(e));
    } finally {
      setRebuilding(false);
    }
  }

  return (
    <div className="banner" role="alert">
      {problems.map((p) => (
        <div key={p.kind + p.message} className="banner-row">
          <span>{p.message}</span>
          {p.command && <CopyCommand command={p.command} />}
          {p.kind === "index_needs_rebuild" && (
            <button className="small" onClick={rebuild} disabled={rebuilding}>
              {rebuilding ? "Rebuilding…" : "Rebuild index"}
            </button>
          )}
          {p.kind !== "index_needs_rebuild" && (
            <button className="small" onClick={onRetry}>
              Check again
            </button>
          )}
        </div>
      ))}
      {rebuildError && <div className="banner-row">{rebuildError}</div>}
    </div>
  );
}
