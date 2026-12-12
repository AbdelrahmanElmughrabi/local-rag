import { useState } from "react";
import { ApiError } from "../lib/api";
import { commandIn } from "../lib/answer";

export function errorText(e: unknown): string {
  if (e instanceof ApiError) return e.message;
  if (e instanceof Error) return e.message;
  return String(e);
}

/** A readable error; shows a copyable command when the message names one. */
export function ErrorNote({ message, command }: { message: string; command?: string }) {
  const cmd = command ?? commandIn(message);
  return (
    <div className="error-note" role="alert">
      <svg
        className="error-note-icon"
        width="16"
        height="16"
        viewBox="0 0 16 16"
        fill="none"
        stroke="currentColor"
        strokeWidth="1.5"
        strokeLinecap="round"
        strokeLinejoin="round"
        aria-hidden="true"
      >
        <circle cx="8" cy="8" r="6" />
        <path d="m5.8 5.8 4.4 4.4M10.2 5.8l-4.4 4.4" />
      </svg>
      <span className="error-note-msg">{message}</span>
      {cmd && <CopyCommand command={cmd} />}
    </div>
  );
}

export function CopyCommand({ command }: { command: string }) {
  const [copied, setCopied] = useState(false);
  return (
    <span className="command">
      <code>{command}</code>
      <button
        className="small"
        onClick={async () => {
          try {
            await navigator.clipboard.writeText(command);
            setCopied(true);
            window.setTimeout(() => setCopied(false), 1500);
          } catch {
            /* clipboard blocked; the command is visible anyway */
          }
        }}
      >
        {copied ? "Copied" : "Copy"}
      </button>
    </span>
  );
}
