import { useState } from "react";
import type { Conversation } from "../lib/types";

interface Props {
  conversations: Conversation[];
  selectedId: string | null;
  vaultsOpen: boolean;
  chatModel: string | null;
  installedModels: string[];
  loadingModel: string | null;
  modelError: string | null;
  onSelect: (id: string) => void;
  onNew: () => void;
  onRename: (id: string, title: string) => void;
  onDelete: (id: string) => void;
  onOpenVaults: () => void;
  onChangeModel: (name: string) => void;
}

export function Sidebar(p: Props) {
  const [editing, setEditing] = useState<string | null>(null);
  const [draft, setDraft] = useState("");

  function startRename(c: Conversation) {
    setEditing(c.id);
    setDraft(c.title);
  }

  function commit(id: string) {
    const title = draft.trim();
    setEditing(null);
    if (title) p.onRename(id, title);
  }

  return (
    <nav className="sidebar">
      <button className="primary new-chat" onClick={p.onNew}>
        + New chat
      </button>
      <ul className="chat-list">
        {p.conversations.map((c) => (
          <li key={c.id} className={c.id === p.selectedId ? "selected" : ""}>
            {editing === c.id ? (
              <input
                autoFocus
                className="rename"
                value={draft}
                onChange={(e) => setDraft(e.target.value)}
                onBlur={() => commit(c.id)}
                onKeyDown={(e) => {
                  if (e.key === "Enter") commit(c.id);
                  if (e.key === "Escape") setEditing(null);
                }}
                aria-label="Chat title"
              />
            ) : (
              <>
                <button className="chat-title" onClick={() => p.onSelect(c.id)} title={c.title}>
                  {c.title}
                </button>
                <span className="chat-actions">
                  <button className="icon" title="Rename" aria-label="Rename" onClick={() => startRename(c)}>
                    ✎
                  </button>
                  <button
                    className="icon"
                    title="Delete"
                    aria-label="Delete"
                    onClick={() => {
                      if (confirm(`Delete "${c.title}"? This can't be undone.`)) p.onDelete(c.id);
                    }}
                  >
                    🗑
                  </button>
                </span>
              </>
            )}
          </li>
        ))}
        {p.conversations.length === 0 && <li className="muted pad">No chats yet.</li>}
      </ul>
      <button className={"vaults-button" + (p.vaultsOpen ? " selected" : "")} onClick={p.onOpenVaults}>
        Vaults
      </button>
      {(p.chatModel || p.installedModels.length > 0) && (
        <div className="model-picker" style={{ padding: "8px 12px", borderTop: "1px solid var(--border, #ddd)" }}>
          <label className="muted" htmlFor="chat-model-select" style={{ display: "block", fontSize: "11px", marginBottom: "4px" }}>
            Chat model
          </label>
          <select
            id="chat-model-select"
            aria-label="Chat model"
            value={p.loadingModel ? "__loading__" : (p.chatModel ?? "")}
            disabled={p.loadingModel !== null || p.installedModels.length === 0}
            onChange={(e) => p.onChangeModel(e.target.value)}
            style={{ width: "100%", fontSize: "12px", padding: "4px 6px" }}
          >
            {p.loadingModel && <option value="__loading__">Loading {p.loadingModel}...</option>}
            {p.chatModel && !p.installedModels.includes(p.chatModel) && (
              <option value={p.chatModel}>{p.chatModel}</option>
            )}
            {p.installedModels.map((m) => (
              <option key={m} value={m}>
                {m}
              </option>
            ))}
          </select>
          {p.modelError && (
            <div className="error" role="alert" style={{ fontSize: "12px", marginTop: "6px" }}>
              {p.modelError}
            </div>
          )}
        </div>
      )}
    </nav>
  );
}
