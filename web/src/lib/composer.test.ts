import { describe, expect, it } from "vitest";
import { clampTextareaHeight, COMPOSER_MAX_HEIGHT, toggleModeKey } from "./composer";

describe("clampTextareaHeight", () => {
  it("returns 0 with hidden overflow for non-positive heights", () => {
    expect(clampTextareaHeight(0)).toEqual({ height: 0, overflowY: "hidden" });
    expect(clampTextareaHeight(-10)).toEqual({ height: 0, overflowY: "hidden" });
  });

  it("grows to match scrollHeight up to the max height", () => {
    expect(clampTextareaHeight(44)).toEqual({ height: 44, overflowY: "hidden" });
    expect(clampTextareaHeight(COMPOSER_MAX_HEIGHT)).toEqual({
      height: COMPOSER_MAX_HEIGHT,
      overflowY: "hidden",
    });
  });

  it("clamps at max height and enables scrolling when content exceeds it", () => {
    expect(clampTextareaHeight(COMPOSER_MAX_HEIGHT + 1)).toEqual({
      height: COMPOSER_MAX_HEIGHT,
      overflowY: "auto",
    });
    expect(clampTextareaHeight(420, 180)).toEqual({ height: 180, overflowY: "auto" });
  });
});

describe("toggleModeKey", () => {
  it("switches between grounded and general on ArrowLeft and ArrowRight", () => {
    expect(toggleModeKey("ArrowRight", "grounded")).toBe("general");
    expect(toggleModeKey("ArrowLeft", "grounded")).toBe("general");
    expect(toggleModeKey("ArrowLeft", "general")).toBe("grounded");
    expect(toggleModeKey("ArrowRight", "general")).toBe("grounded");
  });

  it("ignores unrelated keys", () => {
    expect(toggleModeKey("Enter", "grounded")).toBeNull();
    expect(toggleModeKey("Tab", "general")).toBeNull();
    expect(toggleModeKey("ArrowDown", "grounded")).toBeNull();
  });
});
