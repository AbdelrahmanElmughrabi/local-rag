import { useState } from "react";
import { api } from "../lib/api";
import { statusProblems } from "../lib/answer";
import { bannerSeverity, type BannerSeverity } from "../lib/banner";
import type { Status } from "../lib/types";
import { CopyCommand, errorText } from "./ErrorNote";

interface Props {
  status: Status | null;
  backendError: string | null;
  onRetry: () => void;
  onRebuilt: () => Promise<void>;
}

function BannerIcon({ severity }: { severity: BannerSeverity }) {
  if (severity === "error") {
    return (
      <svg
        className="banner-icon"
        width="16"
        height="16"
        viewBox="0 0 16 16"
        fill="none"
        stroke="currentColor"
        strokeWidth="1.5"
        strokeLinecap="round"
        strokeLinejoin="round"
        aria-hidden="true"
      >
        <circle cx="8" cy="8" r="6" />
        <path d="m5.8 5.8 4.4 4.4M10.2 5.8l-4.4 4.4" />
      </svg>
    );
  }
  return (
    <svg
      className="banner-icon"
      width="16"
      height="16"
      viewBox="0 0 16 16"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.5"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
    >
      <path d="M8 2.2 14.2 13H1.8L8 2.2Z" />
      <path d="M8 6.5v3" />
      <circle cx="8" cy="11.2" r="0.5" fill="currentColor" stroke="none" />
    </svg>
  );
}

export function StatusBanner({ status, backendError, onRetry, onRebuilt }: Props) {
  const [rebuilding, setRebuilding] = useState(false);
  const [rebuildError, setRebuildError] = useState<string | null>(null);

  if (backendError) {
    const severity = bannerSeverity("backend");
    return (
      <div className="banner" role="alert">
        <div className={`banner-row banner-${severity}`}>
          <BannerIcon severity={severity} />
          <span className="banner-msg">{backendError}</span>
          <span className="banner-actions">
            <button className="small" onClick={onRetry}>
              Retry
            </button>
          </span>
        </div>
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
      {problems.map((p) => {
        const severity = bannerSeverity(p.kind);
        return (
          <div key={p.kind + p.message} className={`banner-row banner-${severity}`}>
            <BannerIcon severity={severity} />
            <span className="banner-msg">{p.message}</span>
            <span className="banner-actions">
              {p.command && <CopyCommand command={p.command} />}
              {p.kind === "index_needs_rebuild" ? (
                <button className="small" onClick={rebuild} disabled={rebuilding}>
                  {rebuilding ? "Rebuilding…" : "Rebuild index"}
                </button>
              ) : (
                <button className="small" onClick={onRetry}>
                  Check again
                </button>
              )}
            </span>
          </div>
        );
      })}
      {rebuildError && (
        <div className={`banner-row banner-${bannerSeverity("rebuild_failed")}`}>
          <BannerIcon severity={bannerSeverity("rebuild_failed")} />
          <span className="banner-msg">{rebuildError}</span>
        </div>
      )}
    </div>
  );
}
