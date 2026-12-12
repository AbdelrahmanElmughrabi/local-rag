import type { ToggleMode } from "./types";

export const COMPOSER_MAX_HEIGHT = 200;

/** Clamp a textarea's measured scrollHeight to the composer's max height. */
export function clampTextareaHeight(
  scrollHeight: number,
  maxHeight = COMPOSER_MAX_HEIGHT,
): { height: number; overflowY: "auto" | "hidden" } {
  if (scrollHeight <= 0) return { height: 0, overflowY: "hidden" };
  if (scrollHeight > maxHeight) return { height: maxHeight, overflowY: "auto" };
  return { height: scrollHeight, overflowY: "hidden" };
}

/** Roving-radio arrow key navigation between the two answer modes. */
export function toggleModeKey(key: string, current: ToggleMode): ToggleMode | null {
  if (key !== "ArrowLeft" && key !== "ArrowRight") return null;
  return current === "grounded" ? "general" : "grounded";
}
