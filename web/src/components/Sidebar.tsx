import { useState } from "react";
import type { Conversation } from "../lib/types";

interface Props {
  conversations: Conversation[];
  selectedId: string | null;
  vaultsOpen: boolean;
  onSelect: (id: string) => void;
  onNew: () => void;
  onRename: (id: string, title: string) => void;
  onDelete: (id: string) => void;
  onOpenVaults: () => void;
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
    </nav>
  );
}
