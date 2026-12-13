import Markdown, { type Components } from "react-markdown";
import remarkGfm from "remark-gfm";
import { citationLabel, obsidianUrl, remarkCitations } from "../lib/answer";
import type { Citation, Mode, Vault } from "../lib/types";
import { ErrorNote } from "./ErrorNote";

const REMARK_PLUGINS = [remarkGfm, remarkCitations];

interface Props {
  text: string;
  mode: Mode;
  citations: Citation[];
  notFound: boolean;
  vaultById: Map<string, Vault>;
  streaming?: boolean;
  error?: { kind: string; message: string } | null;
  onOpenVaults?: () => void;
  filterSummary?: string;
  onClearFilters?: () => void;
}

function hrefFor(c: Citation, vaultById: Map<string, Vault>): string | undefined {
  const v = vaultById.get(c.vault_id);
  return v ? obsidianUrl(v.path, c.path, c.heading_path, c.title) : undefined;
}

export function Answer({
  text,
  mode,
  citations,
  notFound,
  vaultById,
  streaming,
  error,
  onOpenVaults,
  filterSummary,
  onClearFilters,
}: Props) {
  const thinking = streaming && !text && !notFound && !error;
  const byNumber = new Map(citations.map((c) => [c.number, c]));

  const components: Components = {
    a({ node: _node, ...props }) {
      return <a {...props} target="_blank" rel="noreferrer" />;
    },
    sup({ node: _node, ...props }) {
      const citeAttr = (props as Record<string, unknown>)["data-cite"];
      if (typeof citeAttr !== "string") return <sup {...props} />;
      const num = Number(citeAttr);
      const c = byNumber.get(num);
      return c ? (
        <a className="cite" href={hrefFor(c, vaultById)} title={`Open in Obsidian: ${citationLabel(c)}`}>
          {num}
        </a>
      ) : (
        <sup className="cite missing">{num}</sup>
      );
    },
  };

  return (
    <div className={"msg assistant" + (mode === "general" ? " general" : "")}>
      {mode === "general" && <div className="label">General — not from your notes</div>}
      {mode === "find" && <div className="label find">Find notes</div>}
      {notFound ? (
        <>
          <p className="not-found">I couldn't find this in your notes.</p>
          {filterSummary && mode !== "general" && (
            <p className="muted small filter-not-found">
              Filters are on: {filterSummary}.{" "}
              {onClearFilters && (
                <button type="button" className="link" onClick={onClearFilters}>
                  Clear filters
                </button>
              )}
            </p>
          )}
        </>
      ) : (
        <div className="answer-text">
          {text && (
            <Markdown remarkPlugins={REMARK_PLUGINS} components={components}>
              {text}
            </Markdown>
          )}
          {thinking && <span className="muted">Thinking…</span>}
          {streaming && text && <span className="caret" aria-hidden />}
        </div>
      )}
      {error && error.kind !== "stopped" && (
        <>
          <ErrorNote message={error.message} />
          {(error.kind === "no_vaults" || error.kind === "filters_not_ready") && onOpenVaults && (
            <button type="button" className="link" onClick={onOpenVaults}>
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
