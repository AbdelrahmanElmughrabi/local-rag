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
