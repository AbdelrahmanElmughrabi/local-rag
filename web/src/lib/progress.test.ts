import { describe, expect, it } from "vitest";
import { POLL_ACTIVE_MS, POLL_IDLE_MS, pollDelay, progressLabel, progressPercent } from "./progress";

describe("progressLabel", () => {
  it("formats done / total notes", () => {
    expect(progressLabel({ done: 37, total: 94 })).toBe("Indexing 37 / 94 notes");
    expect(progressLabel({ done: 0, total: 0 })).toBe("Indexing 0 / 0 notes");
  });
});

describe("progressPercent", () => {
  it("computes clamped percentages and handles zero total", () => {
    expect(progressPercent({ done: 0, total: 0 })).toBe(0);
    expect(progressPercent({ done: 37, total: 94 })).toBe(39);
    expect(progressPercent({ done: 10, total: 10 })).toBe(100);
    expect(progressPercent({ done: 12, total: 10 })).toBe(100);
    expect(progressPercent({ done: -1, total: 10 })).toBe(0);
  });
});

describe("pollDelay", () => {
  it("returns 5s when idle", () => {
    expect(pollDelay([], false)).toBe(POLL_IDLE_MS);
    expect(pollDelay([{ sync_progress: null }], false)).toBe(POLL_IDLE_MS);
  });

  it("returns 1s when any vault reports progress", () => {
    expect(
      pollDelay([{ sync_progress: null }, { sync_progress: { done: 1, total: 5 } }], false),
    ).toBe(POLL_ACTIVE_MS);
  });

  it("returns 1s when a local sync or add request is pending", () => {
    expect(pollDelay([{ sync_progress: null }], true)).toBe(POLL_ACTIVE_MS);
  });
});
