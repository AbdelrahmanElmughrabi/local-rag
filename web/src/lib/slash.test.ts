import { describe, expect, it } from "vitest";
import { hintKey, parseSlash, SLASH_COMMANDS, slashHints } from "./slash";

describe("parseSlash", () => {
  it("maps each command to its mode and strips it", () => {
    expect(parseSlash("/find projects with PyTorch", "grounded")).toEqual({ mode: "find", question: "projects with PyTorch" });
    expect(parseSlash("/general capital of France?", "grounded")).toEqual({ mode: "general", question: "capital of France?" });
    expect(parseSlash("  /notes when is the starter ready?", "general")).toEqual({ mode: "grounded", question: "when is the starter ready?" });
  });

  it("uses the toggle's mode without a command", () => {
    expect(parseSlash(" How much sun? ", "general")).toEqual({ mode: "general", question: "How much sun?" });
  });

  it("ignores case and keeps multi-line questions", () => {
    expect(parseSlash("/FIND a\nb", "grounded")).toEqual({ mode: "find", question: "a\nb" });
  });

  it("sends unknown commands as written", () => {
    expect(parseSlash("/usr/bin is where?", "grounded")).toEqual({ mode: "grounded", question: "/usr/bin is where?" });
    expect(parseSlash("/foo bar", "general")).toEqual({ mode: "general", question: "/foo bar" });
  });

  it("gives an empty Question for a bare command", () => {
    expect(parseSlash("/find", "grounded")).toEqual({ mode: "find", question: "" });
  });
});

describe("slashHints", () => {
  it("lists all commands for a lone slash and filters by prefix", () => {
    expect(slashHints("/").map((c) => c.name)).toEqual(["/find", "/notes", "/general"]);
    expect(slashHints("/g").map((c) => c.name)).toEqual(["/general"]);
  });

  it("is empty once the command is typed out or for plain text", () => {
    expect(slashHints("/find ")).toEqual([]);
    expect(slashHints("hello")).toEqual([]);
    expect(slashHints("/x")).toEqual([]);
  });
});

describe("hintKey", () => {
  const all = SLASH_COMMANDS;
  const key = (k: string, shift = false) => ({ key: k, shiftKey: shift });

  it("does nothing when no hints are shown", () => {
    expect(hintKey(key("Enter"), [], 0)).toEqual({ kind: "none" });
    expect(hintKey(key("ArrowDown"), [], 0)).toEqual({ kind: "none" });
  });

  it("moves the highlight with the arrow keys, wrapping round", () => {
    expect(hintKey(key("ArrowDown"), all, 0)).toEqual({ kind: "move", index: 1 });
    expect(hintKey(key("ArrowDown"), all, 2)).toEqual({ kind: "move", index: 0 });
    expect(hintKey(key("ArrowUp"), all, 0)).toEqual({ kind: "move", index: 2 });
    expect(hintKey(key("ArrowUp"), all, 2)).toEqual({ kind: "move", index: 1 });
  });

  it("picks the highlighted command with Enter or Tab", () => {
    expect(hintKey(key("Enter"), all, 1)).toEqual({ kind: "pick", command: all[1] });
    expect(hintKey(key("Tab"), all, 2)).toEqual({ kind: "pick", command: all[2] });
  });

  it("clamps a stale highlight to the shorter list", () => {
    const one = slashHints("/g");
    expect(hintKey(key("Enter"), one, 2)).toEqual({ kind: "pick", command: one[0] });
  });

  it("closes the list with Escape", () => {
    expect(hintKey(key("Escape"), all, 0)).toEqual({ kind: "close" });
  });

  it("leaves Shift+Enter and other keys to the textarea", () => {
    expect(hintKey(key("Enter", true), all, 0)).toEqual({ kind: "none" });
    expect(hintKey(key("a"), all, 0)).toEqual({ kind: "none" });
  });
});
