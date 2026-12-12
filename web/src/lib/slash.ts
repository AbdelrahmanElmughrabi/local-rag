// Slash commands in the chat input: pick the mode for one Question.
import type { Mode } from "./types";

export interface SlashCommand {
  name: string; // typed with a leading "/"
  mode: Mode;
  hint: string;
}

export const SLASH_COMMANDS: SlashCommand[] = [
  { name: "/find", mode: "find", hint: "list the notes that match" },
  { name: "/notes", mode: "grounded", hint: "answer from your notes" },
  { name: "/general", mode: "general", hint: "answer from general knowledge" },
];

/** The mode and Question to send: a known command overrides `fallback` for this Question only.
 *  Unknown commands are sent as written. */
export function parseSlash(input: string, fallback: Mode): { mode: Mode; question: string } {
  const text = input.trim();
  const m = /^(\/\w+)(?:\s+([\s\S]*))?$/.exec(text);
  const command = m && SLASH_COMMANDS.find((c) => c.name === m[1].toLowerCase());
  if (!command) return { mode: fallback, question: text };
  return { mode: command.mode, question: (m[2] ?? "").trim() };
}

/** Commands to suggest while the user is typing one (input starts with "/" and no space yet). */
export function slashHints(input: string): SlashCommand[] {
  if (!/^\/\w*$/.test(input)) return [];
  return SLASH_COMMANDS.filter((c) => c.name.startsWith(input.toLowerCase()));
}

export type HintKeyAction =
  | { kind: "none" } // not ours: let the textarea handle the key
  | { kind: "move"; index: number }
  | { kind: "pick"; command: SlashCommand }
  | { kind: "close" };

/** What a key press does while the hint list shows `hints` with `index` highlighted.
 *  Enter/Tab pick, arrows move (wrapping), Escape closes; Shift+Enter stays a newline. */
export function hintKey(e: { key: string; shiftKey: boolean }, hints: SlashCommand[], index: number): HintKeyAction {
  const n = hints.length;
  if (n === 0) return { kind: "none" };
  const at = Math.min(Math.max(index, 0), n - 1);
  switch (e.key) {
    case "ArrowDown":
      return { kind: "move", index: (at + 1) % n };
    case "ArrowUp":
      return { kind: "move", index: (at - 1 + n) % n };
    case "Enter":
      return e.shiftKey ? { kind: "none" } : { kind: "pick", command: hints[at] };
    case "Tab":
      return { kind: "pick", command: hints[at] };
    case "Escape":
      return { kind: "close" };
    default:
      return { kind: "none" };
  }
}
