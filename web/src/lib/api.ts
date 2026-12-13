// Thin client for the backend API. Writes always send JSON (the local-only guard
// rejects other bodies); errors become ApiError with the backend's kind + message.

import { SseParser } from "./sse";
import type {
  AskEvent,
  Citation,
  Conversation,
  ConversationDetail,
  ErrorKind,
  FilterOptions,
  Filters,
  Mode,
  Models,
  PickedFolder,
  SearchHit,
  Status,
  SyncReport,
  Vault,
} from "./types";

export class ApiError extends Error {
  constructor(
    readonly kind: ErrorKind,
    message: string,
    readonly status = 0,
  ) {
    super(message);
  }
}

type Fetch = typeof fetch;

async function toApiError(res: Response): Promise<ApiError> {
  try {
    const body = await res.json();
    if (body && typeof body.message === "string") {
      return new ApiError(body.error ?? "error", body.message, res.status);
    }
    if (body && body.detail) {
      // FastAPI validation errors
      const detail = Array.isArray(body.detail)
        ? body.detail.map((d: { msg?: string }) => d.msg).join("; ")
        : String(body.detail);
      return new ApiError("invalid", detail, res.status);
    }
  } catch {
    /* not JSON */
  }
  return new ApiError("error", `Request failed (HTTP ${res.status}).`, res.status);
}

const NETWORK_MESSAGE = "Can't reach the Local RAG backend. Is it running? (cd backend; uv run python -m localrag)";

export function createApi(fetchFn: Fetch = (...a) => fetch(...a)) {
  async function send(method: string, path: string, body?: unknown, signal?: AbortSignal): Promise<Response> {
    let res: Response;
    try {
      res = await fetchFn(`/api${path}`, {
        method,
        signal,
        headers: body === undefined ? undefined : { "Content-Type": "application/json" },
        body: body === undefined ? undefined : JSON.stringify(body),
      });
    } catch (e) {
      if (e instanceof DOMException && e.name === "AbortError") throw e;
      throw new ApiError("network", NETWORK_MESSAGE);
    }
    if (!res.ok) throw await toApiError(res);
    return res;
  }

  async function json<T>(method: string, path: string, body?: unknown): Promise<T> {
    const res = await send(method, path, body);
    return (res.status === 204 ? undefined : await res.json()) as T;
  }

  return {
    status: () => json<Status>("GET", "/status"),
    models: () => json<Models>("GET", "/models"),
    setChatModel: (name: string) => json<{ chat_model: string }>("PUT", "/models/chat", { name }),
    vaults: () => json<Vault[]>("GET", "/vaults"),
    pickFolder: () => json<PickedFolder>("POST", "/vaults/pick-folder"),
    addVault: (path: string) => json<Vault>("POST", "/vaults", { path }),
    updateVault: (id: string, patch: { name?: string; description?: string }) =>
      json<Vault>("PATCH", `/vaults/${id}`, patch),
    removeVault: (id: string) => json<void>("DELETE", `/vaults/${id}`),
    syncVault: (id: string) => json<SyncReport>("POST", `/vaults/${id}/sync`),
    syncAll: () => json<SyncReport[]>("POST", "/vaults/sync"),
    rebuildIndex: () => json<SyncReport[]>("POST", "/index/rebuild"),
    search: (q: string, vaultId?: string | null, limit = 8, filters?: Filters | null) => {
      const params = new URLSearchParams({ q, limit: String(limit) });
      if (vaultId) params.set("vault_id", vaultId);
      if (filters) {
        for (const tag of filters.tags) params.append("tag", tag);
        for (const folder of filters.folders) params.append("folder", folder);
        if (filters.date_from) params.set("date_from", filters.date_from);
        if (filters.date_to) params.set("date_to", filters.date_to);
      }
      return json<SearchHit[]>("GET", `/search?${params}`);
    },
    filterOptions: (scope: string[] | null) => {
      const params = new URLSearchParams();
      if (scope) {
        for (const id of scope) params.append("vault_id", id);
      }
      const qs = params.toString();
      return json<FilterOptions>("GET", qs ? `/filters?${qs}` : "/filters");
    },
    conversations: () => json<Conversation[]>("GET", "/conversations"),
    createConversation: (scope: string[] | null = null) =>
      json<Conversation>("POST", "/conversations", { scope }),
    conversation: (id: string) => json<ConversationDetail>("GET", `/conversations/${id}`),
    renameConversation: (id: string, title: string) =>
      json<Conversation>("PATCH", `/conversations/${id}`, { title }),
    setScope: (id: string, scope: string[] | null) =>
      json<Conversation>("PATCH", `/conversations/${id}`, { scope }),
    setFilters: (id: string, filters: Filters | null) =>
      json<Conversation>("PATCH", `/conversations/${id}`, { filters }),
    deleteConversation: (id: string) => json<void>("DELETE", `/conversations/${id}`),

    /** Streams an Answer; calls onEvent per event. Resolves when the stream ends. */
    async ask(
      id: string,
      question: string,
      mode: Mode,
      onEvent: (e: AskEvent) => void,
      signal?: AbortSignal,
    ): Promise<void> {
      const res = await send("POST", `/conversations/${id}/ask`, { question, mode }, signal);
      if (!res.body) throw new ApiError("error", "The answer stream was empty.");
      const reader = res.body.pipeThrough(new TextDecoderStream()).getReader();
      const parser = new SseParser();
      let finished = false;
      for (;;) {
        const { value, done } = await reader.read();
        if (done) break;
        for (const raw of parser.push(value)) {
          const ev = toAskEvent(raw.event, raw.data);
          if (!ev) continue;
          if (ev.type === "done" || ev.type === "error") finished = true;
          onEvent(ev);
        }
      }
      if (!finished) {
        onEvent({ type: "error", kind: "network", message: "The answer stream stopped early. Try again." });
      }
    },
  };
}

export function toAskEvent(event: string, data: string): AskEvent | null {
  let d: Record<string, unknown>;
  try {
    d = JSON.parse(data);
  } catch {
    return null;
  }
  switch (event) {
    case "token":
      return { type: "token", text: String(d.text ?? "") };
    case "citations":
      return { type: "citations", citations: (d.citations as Citation[]) ?? [] };
    case "not_found":
      return { type: "not_found" };
    case "error":
      return { type: "error", kind: String(d.kind ?? "error"), message: String(d.message ?? "Something went wrong.") };
    case "done":
      return { type: "done", message_id: Number(d.message_id) };
    default:
      return null;
  }
}

export const api = createApi();
export type Api = ReturnType<typeof createApi>;
