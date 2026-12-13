import { useCallback, useEffect, useRef, useState } from "react";
import { api } from "./lib/api";
import { isNewChatShortcut } from "./lib/shortcuts";
import type { Conversation, Models, Status, Vault } from "./lib/types";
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
  const [models, setModels] = useState<Models | null>(null);
  const [loadingModel, setLoadingModel] = useState<string | null>(null);
  const [modelError, setModelError] = useState<string | null>(null);
  const [backendError, setBackendError] = useState<string | null>(null);
  const lastAutoSyncRun = useRef<string | null | undefined>(undefined);

  const refreshVaults = useCallback(async () => {
    try {
      setVaults(await api.vaults());
    } catch (e) {
      setBackendError(errorText(e));
    }
  }, []);

  const refreshStatus = useCallback(async () => {
    try {
      const next = await api.status();
      setStatus(next);
      setBackendError(null);
      const nextRun = next.auto_sync?.last_run ?? null;
      if (lastAutoSyncRun.current !== undefined && nextRun !== null && nextRun !== lastAutoSyncRun.current) {
        void refreshVaults();
      }
      lastAutoSyncRun.current = nextRun;
    } catch (e) {
      setBackendError(errorText(e));
    }
  }, [refreshVaults]);

  const refreshModels = useCallback(async () => {
    try {
      setModels(await api.models());
      setModelError(null);
    } catch {
      // StatusBanner reports backend / Ollama reachability.
    }
  }, []);

  const refreshConversations = useCallback(async () => {
    try {
      setConversations(await api.conversations());
    } catch (e) {
      setBackendError(errorText(e));
    }
  }, []);

  useEffect(() => {
    void refreshStatus();
    void refreshModels();
    void refreshConversations();
    void refreshVaults();
    const t = window.setInterval(refreshStatus, 15000);
    return () => window.clearInterval(t);
  }, [refreshStatus, refreshModels, refreshConversations, refreshVaults]);

  async function changeModel(name: string) {
    if (!name || name === models?.chat_model) return;
    setLoadingModel(name);
    setModelError(null);
    try {
      const res = await api.setChatModel(name);
      setModels((prev) =>
        prev
          ? { ...prev, chat_model: res.chat_model }
          : { chat_model: res.chat_model, installed: [res.chat_model] },
      );
      await refreshStatus();
    } catch (e) {
      setModelError(errorText(e));
    } finally {
      setLoadingModel(null);
    }
  }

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

  useEffect(() => {
    if (view.kind === "vaults") {
      document.title = "Vaults · Local RAG";
    } else if (view.id) {
      const title = conversations.find((c) => c.id === view.id)?.title;
      document.title = title ? `${title} · Local RAG` : "Local RAG";
    } else {
      document.title = "Local RAG";
    }
  }, [view, conversations]);

  const newChatRef = useRef(newChat);
  newChatRef.current = newChat;

  useEffect(() => {
    function onKeyDown(e: KeyboardEvent) {
      if (isNewChatShortcut(e)) {
        e.preventDefault();
        void newChatRef.current();
      }
    }
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, []);

  const selectedId = view.kind === "chat" ? view.id : null;

  return (
    <div className="app">
      <Sidebar
        conversations={conversations}
        selectedId={selectedId}
        vaultsOpen={view.kind === "vaults"}
        chatModel={models?.chat_model ?? status?.chat_model ?? null}
        installedModels={models?.installed ?? []}
        loadingModel={loadingModel}
        modelError={modelError}
        onSelect={(id) => setView({ kind: "chat", id })}
        onNew={newChat}
        onRename={renameChat}
        onDelete={deleteChat}
        onOpenVaults={() => setView({ kind: "vaults" })}
        onChangeModel={changeModel}
      />
      <main className="main">
        <StatusBanner
          status={status}
          backendError={backendError}
          onRetry={() => {
            void refreshStatus();
            void refreshModels();
          }}
          onRebuilt={async () => {
            await refreshStatus();
            await refreshVaults();
          }}
        />
        {view.kind === "vaults" ? (
          <VaultsView
            vaults={vaults}
            autoSync={status?.auto_sync}
            onRefreshVaults={refreshVaults}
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
    <div className="empty welcome">
      <h1>Ask your vaults</h1>
      {hasVaults ? (
        <>
          <p className="welcome-lead muted">
            Start a chat to ask questions across your notes, with sources linked back to each file.
          </p>
          <button className="primary welcome-action" onClick={onNew}>
            New chat <kbd className="kbd">Ctrl K</kbd>
          </button>
        </>
      ) : (
        <>
          <p className="welcome-lead muted">
            Add an Obsidian vault folder and sync it to start asking questions about your notes.
          </p>
          <button className="primary welcome-action" onClick={onOpenVaults}>
            Add a vault
          </button>
        </>
      )}
      <ul className="welcome-facts">
        <li>
          Answers cite the notes they come from: click a <code>[n]</code> to open it in Obsidian.
        </li>
        <li>
          Use My notes or General by the input; <code>/</code> commands switch for one question.
        </li>
        <li>Everything runs on this computer.</li>
      </ul>
    </div>
  );
}
