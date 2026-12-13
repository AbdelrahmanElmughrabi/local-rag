// Shapes returned by the backend API (see backend/CONTEXT.md).

export interface SyncProgress {
  done: number;
  total: number;
}

export interface PickedFolder {
  path: string | null;
}

export interface Vault {
  id: string;
  name: string;
  description: string;
  path: string;
  added_at: string;
  last_sync: string | null;
  note_count: number;
  sync_progress: SyncProgress | null;
}

export interface SyncReport {
  vault_id: string;
  added: string[];
  updated: string[];
  removed: string[];
  unchanged: number;
  errors: [string, string][];
  seconds: number;
}

export interface Filters {
  tags: string[];
  folders: string[];
  date_from: string | null;
  date_to: string | null;
}

export interface FilterOption {
  name: string;
  count: number;
}

export interface FilterOptions {
  ready: boolean;
  tags: FilterOption[];
  folders: FilterOption[];
}

export interface Conversation {
  id: string;
  title: string;
  scope: string[] | null; // null = all Vaults
  filters: Filters | null; // null = no filters
  created_at: string;
  updated_at: string;
}

export type Mode = "grounded" | "general" | "find";
/** Modes the composer toggle can stay in ("find" is per Question, via /find). */
export type ToggleMode = Exclude<Mode, "find">;

export interface Citation {
  number: number;
  vault_id: string;
  path: string;
  title: string;
  heading_path: string[];
}

export interface Message {
  id: number;
  conversation_id: string;
  role: "user" | "assistant";
  content: string;
  mode: Mode | null;
  citations: Citation[];
  not_found: boolean;
  created_at: string;
}

export interface ConversationDetail extends Conversation {
  messages: Message[];
}

export interface AutoSyncStatus {
  enabled: boolean;
  interval_minutes: number;
  last_run: string | null;
  last_error: string | null;
}

export interface Status {
  version: string;
  index_needs_rebuild: boolean;
  chat_model: string;
  chat_context?: number;
  chat_temperature?: number;
  embed_model: string;
  auto_sync?: AutoSyncStatus;
  ollama: { reachable: boolean | null; models: string[] };
}

export interface Models {
  chat_model: string;
  installed: string[];
}

export interface SearchHit {
  vault_id: string;
  path: string;
  title: string;
  heading_path: string[];
  text: string;
  score: number;
}

export type ErrorKind =
  | "llm_unavailable"
  | "model_not_found"
  | "invalid_model"
  | "index_needs_rebuild"
  | "filters_not_ready"
  | "invalid_filters"
  | "no_vaults"
  | "vault_error"
  | "folder_picker_unavailable"
  | "not_found"
  | "forbidden"
  | "network"
  | string;

export type AskEvent =
  | { type: "token"; text: string }
  | { type: "citations"; citations: Citation[] }
  | { type: "not_found" }
  | { type: "error"; kind: ErrorKind; message: string }
  | { type: "done"; message_id: number };
