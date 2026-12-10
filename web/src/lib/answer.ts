// Pure helpers for showing Answers, Citations and backend status.

import type { AutoSyncStatus, Citation, Message, Status, ToggleMode } from "./types";

export type Segment = { kind: "text"; text: string } | { kind: "cite"; number: number; citation?: Citation };

const MARKER = /\[(\d+(?:\s*,\s*\d+)*)\]/g;

/** Splits Answer text into plain text and [n] Citation markers (also "[1, 2]"). */
export function splitCitations(text: string, citations: Citation[]): Segment[] {
  const byNumber = new Map(citations.map((c) => [c.number, c]));
  const out: Segment[] = [];
  let last = 0;
  for (const m of text.matchAll(MARKER)) {
    const start = m.index ?? 0;
    if (start > last) out.push({ kind: "text", text: text.slice(last, start) });
    for (const n of m[1].split(",").map((s) => Number(s.trim()))) {
      out.push({ kind: "cite", number: n, citation: byNumber.get(n) });
    }
    last = start + m[0].length;
  }
  if (last < text.length) out.push({ kind: "text", text: text.slice(last) });
  return out;
}

/** obsidian:// link that opens a Note by absolute path. */
export function obsidianUrl(vaultPath: string, notePath: string): string {
  const windows = vaultPath.includes("\\");
  const sep = windows ? "\\" : "/";
  const base = vaultPath.replace(/[\\/]+$/, "");
  const rel = windows ? notePath.replace(/\//g, "\\") : notePath;
  return `obsidian://open?path=${encodeURIComponent(base + sep + rel)}`;
}

/** "Note title › Heading › Sub" for a Citation. */
export function citationLabel(c: Citation): string {
  const sections = c.heading_path[0] === c.title ? c.heading_path.slice(1) : c.heading_path;
  return [c.title, ...sections].join(" › ");
}

/** Mode to start a Conversation in: the mode of its last Answer, else grounded.
 *  A "find" Answer counts as grounded (find is chosen per Question with /find). */
export function lastMode(messages: Message[]): ToggleMode {
  for (let i = messages.length - 1; i >= 0; i--) {
    const m = messages[i];
    if (m.role === "assistant" && m.mode) return m.mode === "find" ? "grounded" : m.mode;
  }
  return "grounded";
}

export function hasModel(installed: string[], name: string): boolean {
  const full = name.includes(":") ? name : `${name}:latest`;
  return installed.some((m) => m === name || m === full);
}

export interface Problem {
  kind: "llm_unavailable" | "model_not_found" | "index_needs_rebuild";
  message: string;
  command?: string;
}

/** Problems to show in the status banner. */
export function statusProblems(s: Status): Problem[] {
  const out: Problem[] = [];
  if (s.ollama.reachable === false) {
    out.push({ kind: "llm_unavailable", message: "Can't reach Ollama. Start Ollama, then retry.", command: "ollama serve" });
  } else if (s.ollama.reachable) {
    for (const model of [s.chat_model, s.embed_model]) {
      if (!hasModel(s.ollama.models, model)) {
        out.push({ kind: "model_not_found", message: `Ollama doesn't have the model '${model}'.`, command: `ollama pull ${model}` });
      }
    }
  }
  if (s.index_needs_rebuild) {
    out.push({
      kind: "index_needs_rebuild",
      message: "The embedding model changed, so the index must be rebuilt before you can ask.",
    });
  }
  return out;
}

/** Pulls a shell command out of a backend message like "... Run: ollama pull x". */
export function commandIn(message: string): string | undefined {
  const m = message.match(/Run:\s*(.+?)\s*$/);
  return m ? m[1] : undefined;
}

/** One-line summary for the Vaults page: "Auto-sync every N min · last run HH:MM" or "Auto-sync off". */
export function formatAutoSync(autoSync: AutoSyncStatus): string {
  if (!autoSync.enabled) return "Auto-sync off";
  const base = `Auto-sync every ${autoSync.interval_minutes} min`;
  if (!autoSync.last_run) return base;
  const d = new Date(autoSync.last_run);
  if (Number.isNaN(d.getTime())) return base;
  const hh = String(d.getHours()).padStart(2, "0");
  const mm = String(d.getMinutes()).padStart(2, "0");
  return `${base} · last run ${hh}:${mm}`;
}
