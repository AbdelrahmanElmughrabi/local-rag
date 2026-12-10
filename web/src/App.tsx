import { useCallback, useEffect, useState } from "react";
import { api } from "./lib/api";
import type { Conversation, Status, Vault } from "./lib/types";
import { Sidebar } from "./components/Sidebar";
import { ChatView } from "./components/ChatView";
import { VaultsView } from "./components/VaultsView";
import { StatusBanner } from "./components/StatusBanner";
import { errorText } from "./components/ErrorNote";

type View = { kind: "chat"; id: string | null } | { kind: "vaults" };

export default function App() {
  const [view, setView] = useState<View>({ kind: "chat", id: null });
  const [conversations, setConversations] = useState<Conversation[]>([]);
  const [vaults, setVaults] = useState<Vault[]>([]);
  const [status, setStatus] = useState<Status | null>(null);
  const [backendError, setBackendError] = useState<string | null>(null);

  const refreshStatus = useCallback(async () => {
    try {
      setStatus(await api.status());
      setBackendError(null);
    } catch (e) {
      setBackendError(errorText(e));
    }
  }, []);

  const refreshConversations = useCallback(async () => {
    try {
      setConversations(await api.conversations());
    } catch (e) {
      setBackendError(errorText(e));
    }
  }, []);

  const refreshVaults = useCallback(async () => {
    try {
      setVaults(await api.vaults());
    } catch (e) {
      setBackendError(errorText(e));
    }
  }, []);

  useEffect(() => {
    void refreshStatus();
    void refreshConversations();
    void refreshVaults();
    const t = window.setInterval(refreshStatus, 15000);
    return () => window.clearInterval(t);
  }, [refreshStatus, refreshConversations, refreshVaults]);

  async function newChat() {
    try {
      const c = await api.createConversation(null);
      await refreshConversations();
      setView({ kind: "chat", id: c.id });
    } catch (e) {
      alert(errorText(e));
    }
  }

  async function deleteChat(id: string) {
    try {
      await api.deleteConversation(id);
      if (view.kind === "chat" && view.id === id) setView({ kind: "chat", id: null });
      await refreshConversations();
    } catch (e) {
      alert(errorText(e));
    }
  }

  async function renameChat(id: string, title: string) {
    try {
      await api.renameConversation(id, title);
      await refreshConversations();
    } catch (e) {
      alert(errorText(e));
    }
  }

  const selectedId = view.kind === "chat" ? view.id : null;

  return (
    <div className="app">
      <Sidebar
        conversations={conversations}
        selectedId={selectedId}
        vaultsOpen={view.kind === "vaults"}
        onSelect={(id) => setView({ kind: "chat", id })}
        onNew={newChat}
        onRename={renameChat}
        onDelete={deleteChat}
        onOpenVaults={() => setView({ kind: "vaults" })}
      />
      <main className="main">
        <StatusBanner
          status={status}
          backendError={backendError}
          onRetry={refreshStatus}
          onRebuilt={async () => {
            await refreshStatus();
            await refreshVaults();
          }}
        />
        {view.kind === "vaults" ? (
          <VaultsView
            vaults={vaults}
            onChanged={async () => {
              await refreshVaults();
              await refreshStatus();
            }}
          />
        ) : view.id ? (
          <ChatView
            key={view.id}
            conversationId={view.id}
            vaults={vaults}
            onActivity={refreshConversations}
            onOpenVaults={() => setView({ kind: "vaults" })}
            onMissing={() => {
              setView({ kind: "chat", id: null });
              void refreshConversations();
            }}
          />
        ) : (
          <Welcome hasVaults={vaults.length > 0} onNew={newChat} onOpenVaults={() => setView({ kind: "vaults" })} />
        )}
      </main>
    </div>
  );
}

function Welcome({ hasVaults, onNew, onOpenVaults }: { hasVaults: boolean; onNew: () => void; onOpenVaults: () => void }) {
  return (
    <div className="empty">
      <h1>Ask your vaults</h1>
      {hasVaults ? (
        <>
          <p>Start a chat to ask questions about your notes. Answers cite the notes they come from.</p>
          <button className="primary" onClick={onNew}>
            New chat
          </button>
        </>
      ) : (
        <>
          <p>No vaults yet. Add an Obsidian vault folder and sync it to start asking.</p>
          <button className="primary" onClick={onOpenVaults}>
            Add a vault
          </button>
        </>
      )}
    </div>
  );
}
