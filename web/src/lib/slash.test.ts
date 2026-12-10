import { describe, expect, it } from "vitest";
import { parseSlash, slashHints } from "./slash";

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
