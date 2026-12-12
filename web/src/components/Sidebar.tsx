import { useState } from "react";
import type { Conversation } from "../lib/types";
import { BrandMark, FolderIcon, PencilIcon, PlusIcon, TrashIcon } from "./Icons";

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
      <div className="sidebar-brand">
        <BrandMark className="sidebar-brand-mark" />
        <span className="sidebar-brand-name">Local RAG</span>
      </div>
      <button className="new-chat" onClick={p.onNew}>
        <PlusIcon />
        <span>New chat</span>
        <kbd>Ctrl K</kbd>
      </button>
      <div className="sidebar-section">Chats</div>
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
                    <PencilIcon />
                  </button>
                  <button
                    className="icon chat-delete"
                    title="Delete"
                    aria-label="Delete"
                    onClick={() => {
                      if (confirm(`Delete "${c.title}"? This can't be undone.`)) p.onDelete(c.id);
                    }}
                  >
                    <TrashIcon />
                  </button>
                </span>
              </>
            )}
          </li>
        ))}
        {p.conversations.length === 0 && (
          <li className="chat-empty">
            <div>No chats yet</div>
            <div className="chat-empty-hint">Start one with New chat.</div>
          </li>
        )}
      </ul>
      <div className="sidebar-footer">
        <button className={"vaults-button" + (p.vaultsOpen ? " selected" : "")} onClick={p.onOpenVaults}>
          <FolderIcon />
          <span>Vaults</span>
        </button>
        {(p.chatModel || p.installedModels.length > 0) && (
          <div className="model-picker">
            <label htmlFor="chat-model-select">Model</label>
            <select
              id="chat-model-select"
              aria-label="Chat model"
              value={p.loadingModel ? "__loading__" : (p.chatModel ?? "")}
              disabled={p.loadingModel !== null || p.installedModels.length === 0}
              onChange={(e) => p.onChangeModel(e.target.value)}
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
              <div className="model-error" role="alert">
                {p.modelError}
              </div>
            )}
          </div>
        )}
      </div>
    </nav>
  );
}
