import { citationLabel, obsidianUrl, splitCitations } from "../lib/answer";
import type { Citation, Mode, Vault } from "../lib/types";
import { ErrorNote } from "./ErrorNote";

interface Props {
  text: string;
  mode: Mode;
  citations: Citation[];
  notFound: boolean;
  vaultById: Map<string, Vault>;
  streaming?: boolean;
  error?: { kind: string; message: string } | null;
  onOpenVaults?: () => void;
}

function hrefFor(c: Citation, vaultById: Map<string, Vault>): string | undefined {
  const v = vaultById.get(c.vault_id);
  return v ? obsidianUrl(v.path, c.path) : undefined;
}

export function Answer({ text, mode, citations, notFound, vaultById, streaming, error, onOpenVaults }: Props) {
  const segments = splitCitations(text, citations);
  const thinking = streaming && !text && !notFound && !error;

  return (
    <div className={"msg assistant" + (mode === "general" ? " general" : "")}>
      {mode === "general" && <div className="label">General — not from your notes</div>}
      {mode === "find" && <div className="label find">Find notes</div>}
      {notFound ? (
        <p className="not-found">I couldn't find this in your notes.</p>
      ) : (
        <div className="answer-text">
          {segments.map((s, i) =>
            s.kind === "text" ? (
              <span key={i}>{s.text}</span>
            ) : s.citation ? (
              <a
                key={i}
                className="cite"
                href={hrefFor(s.citation, vaultById)}
                title={`Open in Obsidian: ${citationLabel(s.citation)}`}
              >
                {s.number}
              </a>
            ) : (
              <sup key={i} className="cite missing">
                {s.number}
              </sup>
            ),
          )}
          {thinking && <span className="muted">Thinking…</span>}
          {streaming && text && <span className="caret" aria-hidden />}
        </div>
      )}
      {error && error.kind !== "stopped" && (
        <>
          <ErrorNote message={error.message} />
          {error.kind === "no_vaults" && onOpenVaults && (
            <button className="link" onClick={onOpenVaults}>
              Open Vaults
            </button>
          )}
        </>
      )}
      {error?.kind === "stopped" && <div className="muted small">Stopped.</div>}
      {citations.length > 0 && !notFound && (
        <ol className="sources">
          {citations.map((c) => {
            const href = hrefFor(c, vaultById);
            const vault = vaultById.get(c.vault_id);
            return (
              <li key={c.number} value={c.number}>
                {href ? (
                  <a href={href} title="Open in Obsidian">
                    {citationLabel(c)}
                  </a>
                ) : (
                  <span>{citationLabel(c)}</span>
                )}
                <span className="muted"> · {vault ? vault.name : "removed vault"}</span>
              </li>
            );
          })}
        </ol>
      )}
    </div>
  );
}
