import { describe, expect, it } from "vitest";
import { citationLabel, commandIn, formatAutoSync, lastMode, obsidianUrl, splitCitations, statusProblems } from "./answer";
import type { Citation, Message, Status } from "./types";

const cite = (number: number): Citation => ({
  number,
  vault_id: "v1",
  path: "Projects/Weather Station.md",
  title: "Weather Station",
  heading_path: ["Stack"],
});

describe("splitCitations", () => {
  it("splits text and markers, linking known citations", () => {
    const segs = splitCitations("Uses Python [1] and Rust [2].", [cite(1)]);
    expect(segs).toEqual([
      { kind: "text", text: "Uses Python " },
      { kind: "cite", number: 1, citation: cite(1) },
      { kind: "text", text: " and Rust " },
      { kind: "cite", number: 2, citation: undefined },
      { kind: "text", text: "." },
    ]);
  });

  it("expands grouped markers", () => {
    const segs = splitCitations("A [1, 2]", [cite(1), cite(2)]);
    expect(segs.filter((s) => s.kind === "cite").map((s) => s.kind === "cite" && s.number)).toEqual([1, 2]);
  });

  it("leaves text without markers alone", () => {
    expect(splitCitations("no refs [a]", [])).toEqual([{ kind: "text", text: "no refs [a]" }]);
  });
});

describe("obsidianUrl", () => {
  it("joins Windows paths with backslashes", () => {
    expect(obsidianUrl("C:\\Vaults\\AI", "Projects/My note.md")).toBe(
      "obsidian://open?path=" + encodeURIComponent("C:\\Vaults\\AI\\Projects\\My note.md"),
    );
  });
  it("joins POSIX paths", () => {
    expect(obsidianUrl("/home/u/vault/", "a/b.md")).toBe("obsidian://open?path=" + encodeURIComponent("/home/u/vault/a/b.md"));
  });
  it("appends the deepest heading", () => {
    expect(obsidianUrl("/vault", "a/note.md", ["Setup", "Hardware"], "Note")).toBe(
      "obsidian://open?path=" + encodeURIComponent("/vault/a/note.md#Hardware"),
    );
    expect(obsidianUrl("/vault", "a/note.md", ["Note", "Setup"], "Note")).toBe(
      "obsidian://open?path=" + encodeURIComponent("/vault/a/note.md#Setup"),
    );
  });
  it("skips empty or title-only heading paths", () => {
    const base = "obsidian://open?path=" + encodeURIComponent("/vault/note.md");
    expect(obsidianUrl("/vault", "note.md", [], "Note")).toBe(base);
    expect(obsidianUrl("/vault", "note.md", ["Note"], "Note")).toBe(base);
  });
  it("strips characters Obsidian forbids in heading links", () => {
    expect(obsidianUrl("/vault", "note.md", ["Step 1: A | B [100%] #2^x"], "Note")).toBe(
      "obsidian://open?path=" + encodeURIComponent("/vault/note.md#Step 1 A B 100 2x"),
    );
    expect(obsidianUrl("/vault", "note.md", ["###::[]"], "Note")).toBe(
      "obsidian://open?path=" + encodeURIComponent("/vault/note.md"),
    );
  });
  it("appends #page=N for PDF notes with a Page N heading", () => {
    expect(obsidianUrl("/vault", "papers/study.pdf", ["Study", "Page 4"], "Study")).toBe(
      "obsidian://open?path=" + encodeURIComponent("/vault/papers/study.pdf#page=4"),
    );
    expect(obsidianUrl("C:\\Vaults\\V", "SCAN.PDF", ["Page 12"], "Other")).toBe(
      "obsidian://open?path=" + encodeURIComponent("C:\\Vaults\\V\\SCAN.PDF#page=12"),
    );
    expect(obsidianUrl("/vault", "note.md", ["Page 4"], "Note")).toBe(
      "obsidian://open?path=" + encodeURIComponent("/vault/note.md#Page 4"),
    );
  });
});

it("citationLabel joins title and headings", () => {
  expect(citationLabel(cite(1))).toBe("Weather Station › Stack");
  expect(citationLabel({ ...cite(1), heading_path: ["Weather Station", "Stack"] })).toBe("Weather Station › Stack");
});

it("lastMode uses the last Answer's mode", () => {
  const m = (role: "user" | "assistant", mode: Message["mode"]): Message => ({
    id: 1, conversation_id: "c", role, content: "", mode, citations: [], not_found: false, created_at: "",
  });
  expect(lastMode([])).toBe("grounded");
  expect(lastMode([m("assistant", "general"), m("user", null)])).toBe("general");
  expect(lastMode([m("assistant", "general"), m("assistant", "find")])).toBe("grounded");
});

describe("statusProblems", () => {
  const base: Status = {
    version: "0.1",
    index_needs_rebuild: false,
    chat_model: "llama3.2",
    embed_model: "qwen3-embedding:0.6b",
    ollama: { reachable: true, models: ["llama3.2:latest", "qwen3-embedding:0.6b"] },
  };
  it("is empty when all is well (untagged model matches :latest)", () => {
    expect(statusProblems(base)).toEqual([]);
  });
  it("reports Ollama down", () => {
    expect(statusProblems({ ...base, ollama: { reachable: false, models: [] } }).map((p) => p.kind)).toEqual(["llm_unavailable"]);
  });
  it("reports a missing model with the pull command", () => {
    const p = statusProblems({ ...base, ollama: { reachable: true, models: ["llama3.2:latest"] } });
    expect(p).toEqual([expect.objectContaining({ kind: "model_not_found", command: "ollama pull qwen3-embedding:0.6b" })]);
  });
  it("reports a needed rebuild", () => {
    expect(statusProblems({ ...base, index_needs_rebuild: true }).map((p) => p.kind)).toEqual(["index_needs_rebuild"]);
  });
  it("ignores fakes (reachable null)", () => {
    expect(statusProblems({ ...base, ollama: { reachable: null, models: [] } })).toEqual([]);
  });
});

it("commandIn finds the fix command", () => {
  expect(commandIn("Ollama doesn't have the model 'x'. Run: ollama pull x")).toBe("ollama pull x");
  expect(commandIn("Is Ollama running?")).toBeUndefined();
});

describe("formatAutoSync", () => {
  it("formats disabled state", () => {
    expect(formatAutoSync({ enabled: false, interval_minutes: 0, last_run: null, last_error: null })).toBe(
      "Auto-sync off",
    );
  });

  it("formats enabled state without a last run", () => {
    expect(formatAutoSync({ enabled: true, interval_minutes: 10, last_run: null, last_error: null })).toBe(
      "Auto-sync every 10 min",
    );
  });

  it("formats enabled state with HH:MM last run", () => {
    const d = new Date(2026, 0, 2, 9, 5, 0);
    expect(
      formatAutoSync({ enabled: true, interval_minutes: 15, last_run: d.toISOString(), last_error: null }),
    ).toBe("Auto-sync every 15 min · last run 09:05");
  });
});
