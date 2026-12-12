import { SLASH_COMMANDS, type SlashCommand } from "../lib/slash";

interface Props {
  noVaults: boolean;
  onOpenVaults: () => void;
  onPickCommand: (command: SlashCommand) => void;
}

export function EmptyChat({ noVaults, onOpenVaults, onPickCommand }: Props) {
  if (noVaults) {
    return (
      <div className="empty small-empty">
        <p>
          No vaults yet.{" "}
          <button type="button" className="link" onClick={onOpenVaults}>
            Add a vault
          </button>{" "}
          to ask about your notes, or switch to General.
        </p>
      </div>
    );
  }

  return (
    <div className="empty small-empty">
      <p className="empty-chat-lead">Ask anything about your notes. Follow-ups keep this chat&apos;s context.</p>
      <ul className="empty-commands" aria-label="Slash commands">
        {SLASH_COMMANDS.map((c) => (
          <li key={c.name}>
            <button type="button" className="empty-command" onClick={() => onPickCommand(c)}>
              <code className="empty-command-name">{c.name}</code>
              <span className="empty-command-hint">{c.hint}</span>
            </button>
          </li>
        ))}
      </ul>
    </div>
  );
}
