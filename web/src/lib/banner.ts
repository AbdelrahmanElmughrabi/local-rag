// Severity mapping for status banner items.

export type BannerSeverity = "error" | "warning";

const ERROR_KINDS = new Set(["backend", "llm_unavailable", "ollama_down", "rebuild_failed"]);

/** Maps a status problem kind to its banner severity. */
export function bannerSeverity(kind: string): BannerSeverity {
  return ERROR_KINDS.has(kind) ? "error" : "warning";
}
