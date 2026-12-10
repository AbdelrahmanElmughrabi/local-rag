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
      <span>{message}</span>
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
