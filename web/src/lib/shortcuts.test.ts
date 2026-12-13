import { describe, expect, it } from "vitest";
import { isNewChatShortcut, type ShortcutEvent } from "./shortcuts";

function ev(overrides: Partial<ShortcutEvent>): ShortcutEvent {
  return {
    key: "",
    ctrlKey: false,
    metaKey: false,
    altKey: false,
    shiftKey: false,
    ...overrides,
  };
}

describe("isNewChatShortcut", () => {
  it("matches Ctrl+K and Cmd+K regardless of key case", () => {
    expect(isNewChatShortcut(ev({ key: "k", ctrlKey: true }))).toBe(true);
    expect(isNewChatShortcut(ev({ key: "K", ctrlKey: true }))).toBe(true);
    expect(isNewChatShortcut(ev({ key: "k", metaKey: true }))).toBe(true);
    expect(isNewChatShortcut(ev({ key: "K", metaKey: true }))).toBe(true);
  });

  it("rejects unmodified k or other keys", () => {
    expect(isNewChatShortcut(ev({ key: "k" }))).toBe(false);
    expect(isNewChatShortcut(ev({ key: "j", ctrlKey: true }))).toBe(false);
    expect(isNewChatShortcut(ev({ key: "Enter", metaKey: true }))).toBe(false);
  });

  it("rejects when Alt or Shift is held", () => {
    expect(isNewChatShortcut(ev({ key: "k", ctrlKey: true, shiftKey: true }))).toBe(false);
    expect(isNewChatShortcut(ev({ key: "k", metaKey: true, shiftKey: true }))).toBe(false);
    expect(isNewChatShortcut(ev({ key: "k", ctrlKey: true, altKey: true }))).toBe(false);
    expect(isNewChatShortcut(ev({ key: "k", metaKey: true, altKey: true }))).toBe(false);
  });
});
