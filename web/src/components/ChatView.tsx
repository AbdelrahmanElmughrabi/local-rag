import { useEffect, useRef, useState, type KeyboardEvent } from "react";
import { api, ApiError } from "../lib/api";
import { lastMode } from "../lib/answer";
import { clampTextareaHeight, toggleModeKey } from "../lib/composer";
import { createSaveQueue, filterSummary } from "../lib/filters";
import { hintKey, parseSlash, slashHints, type SlashCommand } from "../lib/slash";
import type { Citation, Conversation, ConversationDetail, Filters, Mode, ToggleMode, Vault } from "../lib/types";
import { Answer } from "./Answer";
import { ArrowUpIcon, StopIcon } from "./ComposerIcons";
import { EmptyChat } from "./EmptyChat";
import { FilterPicker } from "./FilterPicker";
import { ScopePicker } from "./ScopePicker";
import { ErrorNote, errorText } from "./ErrorNote";

interface Props {
  conversationId: string;
  vaults: Vault[];
  onActivity: () => void;
  onOpenVaults: () => void;
  onMissing: () => void;
}

/** The Answer being streamed (not saved yet). */
interface Pending {
  question: string;
  mode: Mode;
  text: string;
  citations: Citation[];
  notFound: boolean;
  error: { kind: string; message: string } | null;
  done: boolean;
}

export function ChatView({ conversationId, vaults, onActivity, onOpenVaults, onMissing }: Props) {
  const [conv, setConv] = useState<ConversationDetail | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [mode, setMode] = useState<ToggleMode>("grounded");
  const [input, setInput] = useState("");
  const [pending, setPending] = useState<Pending | null>(null);
  const abortRef = useRef<AbortController | null>(null);
  const endRef = useRef<HTMLDivElement>(null);
  const inputRef = useRef<HTMLTextAreaElement>(null);
  const groundedRef = useRef<HTMLButtonElement>(null);
  const generalRef = useRef<HTMLButtonElement>(null);
  const [hintIndex, setHintIndex] = useState(0);
  const [hintsClosedFor, setHintsClosedFor] = useState<string | null>(null); // Escape hides the list until the input changes
  const [filtersOpen, setFiltersOpen] = useState(false);
  const filterQueueRef = useRef<ReturnType<typeof createSaveQueue<Filters | null, Conversation>> | null>(null);

  async function load(initial = false) {
    const queue = filterQueueRef.current;
    const wasBusy = queue?.busy() ?? false;
    const startVersion = queue?.version() ?? 0;
    try {
      const c = await api.conversation(conversationId);
      const keepFilters =
        queue !== null &&
        queue === filterQueueRef.current &&
        (wasBusy || queue.version() !== startVersion);
      setConv((cur) => (keepFilters && cur && cur.id === c.id ? { ...c, filters: cur.filters } : c));
      if (initial) setMode(lastMode(c.messages));
      setLoadError(null);
    } catch (e) {
      if (e instanceof ApiError && e.kind === "not_found") onMissing();
      else setLoadError(errorText(e));
    }
  }

  useEffect(() => {
    setFiltersOpen(false);
    let active = true;
    filterQueueRef.current = createSaveQueue(
      (next) => api.setFilters(conversationId, next),
      (saved) => {
        if (active) setConv((cur) => (cur ? { ...cur, title: saved.title, updated_at: saved.updated_at } : cur));
      },
      (err) => {
        if (!active) return;
        void load();
        alert(errorText(err));
      },
    );
    void load(true);
    return () => {
      active = false;
      abortRef.current?.abort();
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [conversationId]);

  useEffect(() => {
    endRef.current?.scrollIntoView({ block: "end" });
  }, [conv?.messages.length, pending?.text, pending?.done]);

  useEffect(() => {
    const el = inputRef.current;
    if (!el) return;
    el.style.height = "auto";
    const { height, overflowY } = clampTextareaHeight(el.scrollHeight);
    if (height > 0) el.style.height = `${height}px`;
    el.style.overflowY = overflowY;
  }, [input]);

  const streaming = pending !== null && !pending.done;

  function changeFilters(next: Filters | null) {
    setConv((cur) => (cur ? { ...cur, filters: next } : cur));
    void filterQueueRef.current?.enqueue(next);
  }

  async function ask() {
    const typed = input;
    const parsed = parseSlash(typed, mode); // a command overrides the toggle once
    if (parsed.action === "filter") {
      setInput(parsed.question);
      setHintsClosedFor(null);
      setFiltersOpen(true);
      return;
    }
    const { mode: askMode, question } = parsed;
    if (!question || streaming) return;
    setInput("");
    const p: Pending = { question, mode: askMode, text: "", citations: [], notFound: false, error: null, done: false };
    setPending(p);
    const ctrl = new AbortController();
    abortRef.current = ctrl;
    const update = (patch: Partial<Pending>) => setPending((cur) => (cur ? { ...cur, ...patch } : cur));
    let failed = false;
    try {
      await filterQueueRef.current?.idle(); // the backend reads the saved filters
      await api.ask(
        conversationId,
        question,
        askMode,
        (ev) => {
          if (ev.type === "token") setPending((cur) => (cur ? { ...cur, text: cur.text + ev.text } : cur));
          else if (ev.type === "citations") update({ citations: ev.citations });
          else if (ev.type === "not_found") update({ notFound: true });
          else if (ev.type === "error") {
            failed = true;
            update({ error: { kind: ev.kind, message: ev.message } });
          }
        },
        ctrl.signal,
      );
    } catch (e) {
      failed = true;
      if (e instanceof DOMException && e.name === "AbortError") {
        update({ error: { kind: "stopped", message: "Stopped." } });
      } else {
        const kind = e instanceof ApiError ? e.kind : "error";
        update({ error: { kind, message: errorText(e) } });
      }
    }
    update({ done: true });
    await load();
    onActivity();
    // A saved Answer now shows from the conversation; keep only failed attempts on screen.
    if (!failed) setPending(null);
    else setInput((cur) => cur || typed.trim());
  }

  if (loadError) return <div className="chat"><ErrorNote message={loadError} /></div>;
  if (!conv) return <div className="chat muted pad">Loading…</div>;

  const vaultById = new Map(vaults.map((v) => [v.id, v]));
  const knownScope = conv.scope ? conv.scope.filter((id) => vaultById.has(id)) : null;
  const noVaults = vaults.length === 0;
  const activeFilterSummary = filterSummary(conv.filters);
  const parsedInput = parseSlash(input, mode);
  const hints = hintsClosedFor === input ? [] : slashHints(input);
  const activeHint = Math.min(hintIndex, Math.max(hints.length - 1, 0));

  function typeInput(value: string) {
    setInput(value);
    setHintIndex(0);
    setHintsClosedFor(null);
  }

  function pickHint(c: SlashCommand) {
    if ("action" in c && c.action === "filter") {
      typeInput("");
      setFiltersOpen(true);
      return;
    }
    typeInput(c.name + " ");
    inputRef.current?.focus();
  }

  function onModeKeyDown(e: KeyboardEvent<HTMLDivElement>) {
    const next = toggleModeKey(e.key, mode);
    if (!next) return;
    e.preventDefault();
    setMode(next);
    (next === "grounded" ? groundedRef : generalRef).current?.focus();
  }

  return (
    <div className="chat">
      <header className="chat-header">
        <h2 title={conv.title}>{conv.title}</h2>
        <div className="chat-header-controls">
          <ScopePicker
            vaults={vaults}
            scope={conv.scope}
            onChange={async (scope) => {
              try {
                const saved = await api.setScope(conv.id, scope);
                setConv((cur) =>
                  cur && cur.id === saved.id
                    ? { ...cur, scope: saved.scope, title: saved.title, updated_at: saved.updated_at }
                    : cur,
                );
              } catch (e) {
                alert(errorText(e));
              }
            }}
          />
          <FilterPicker
            scope={knownScope}
            filters={conv.filters}
            open={filtersOpen}
            onOpenChange={setFiltersOpen}
            onChange={changeFilters}
            onOpenVaults={onOpenVaults}
          />
        </div>
      </header>

      <div className="messages">
        {conv.messages.length === 0 && !pending && (
          <EmptyChat
            noVaults={noVaults && mode === "grounded"}
            onOpenVaults={onOpenVaults}
            onPickCommand={pickHint}
          />
        )}
        {conv.messages.map((m, i) =>
          m.role === "user" ? (
            <div key={m.id} className="msg user">{m.content}</div>
          ) : (
            <Answer
              key={m.id}
              text={m.content}
              mode={m.mode ?? "grounded"}
              citations={m.citations}
              notFound={m.not_found}
              vaultById={vaultById}
              filterSummary={!pending && i === conv.messages.length - 1 && activeFilterSummary ? activeFilterSummary : undefined}
              onClearFilters={
                !pending && i === conv.messages.length - 1 && activeFilterSummary
                  ? () => changeFilters(null)
                  : undefined
              }
            />
          ),
        )}
        {pending && (
          <>
            <div className="msg user">{pending.question}</div>
            <Answer
              text={pending.text}
              mode={pending.mode}
              citations={pending.citations}
              notFound={pending.notFound}
              vaultById={vaultById}
              streaming={!pending.done}
              error={pending.error}
              onOpenVaults={onOpenVaults}
              filterSummary={activeFilterSummary || undefined}
              onClearFilters={activeFilterSummary ? () => changeFilters(null) : undefined}
            />
          </>
        )}
        <div ref={endRef} />
      </div>

      <form
        className="composer"
        onSubmit={(e) => {
          e.preventDefault();
          void ask();
        }}
      >
        <div className="composer-box">
          {hints.length > 0 && (
            <ul className="slash-hints" id="slash-hints" role="listbox" aria-label="Commands">
              {hints.map((c, i) => (
                <li
                  key={c.name}
                  id={`slash-hint-${i}`}
                  role="option"
                  aria-selected={i === activeHint}
                  className={i === activeHint ? "active" : ""}
                  onMouseEnter={() => setHintIndex(i)}
                  onMouseDown={(e) => e.preventDefault() /* keep focus in the textarea */}
                  onClick={() => pickHint(c)}
                >
                  <span className="slash-hints-cmd">{c.name}</span>{" "}
                  <span className="muted">{c.hint}</span>
                </li>
              ))}
              <li className="slash-hints-help muted" aria-hidden="true">↑↓ to move · Enter to pick · Esc to close</li>
            </ul>
          )}
          <textarea
            ref={inputRef}
            value={input}
            onChange={(e) => typeInput(e.target.value)}
            onKeyDown={(e) => {
              if (e.nativeEvent.isComposing) return; // IME: Enter confirms the composition
              const action = hintKey(e, hints, activeHint);
              if (action.kind !== "none") {
                e.preventDefault();
                if (action.kind === "move") setHintIndex(action.index);
                else if (action.kind === "pick") pickHint(action.command);
                else setHintsClosedFor(input);
                return;
              }
              if (e.key === "Enter" && !e.shiftKey) {
                e.preventDefault();
                void ask();
              }
            }}
            placeholder={mode === "grounded" ? "Ask your notes…  ( / for commands )" : "Ask anything…  ( / for commands )"}
            rows={1}
            aria-label="Question"
            aria-autocomplete="list"
            aria-controls={hints.length > 0 ? "slash-hints" : undefined}
            aria-activedescendant={hints.length > 0 ? `slash-hint-${activeHint}` : undefined}
          />
          <div className="composer-toolbar">
            <div className="mode-toggle" role="radiogroup" aria-label="Answer mode" onKeyDown={onModeKeyDown}>
              <button
                ref={groundedRef}
                type="button"
                role="radio"
                aria-checked={mode === "grounded"}
                tabIndex={mode === "grounded" ? 0 : -1}
                className={mode === "grounded" ? "on" : ""}
                onClick={() => setMode("grounded")}
                title="Answer only from your notes, with sources"
              >
                My notes
              </button>
              <button
                ref={generalRef}
                type="button"
                role="radio"
                aria-checked={mode === "general"}
                tabIndex={mode === "general" ? 0 : -1}
                className={mode === "general" ? "on general" : ""}
                onClick={() => setMode("general")}
                title="Answer from the model's general knowledge, not your notes"
              >
                General
              </button>
            </div>
            <div className="composer-actions">
              <span className="composer-hint">Enter to send · Shift+Enter for a new line</span>
              {streaming ? (
                <button type="button" className="composer-submit" onClick={() => abortRef.current?.abort()}>
                  <StopIcon />
                  <span>Stop</span>
                </button>
              ) : (
                <button type="submit" className="primary composer-submit" disabled={!parsedInput.question && !parsedInput.action}>
                  <ArrowUpIcon />
                  <span>Ask</span>
                </button>
              )}
            </div>
          </div>
        </div>
      </form>
    </div>
  );
}
