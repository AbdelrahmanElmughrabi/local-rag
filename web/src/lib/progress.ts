// Pure helpers for Vault sync progress display and polling cadence.

import type { SyncProgress, Vault } from "./types";

export const POLL_ACTIVE_MS = 1000;
export const POLL_IDLE_MS = 5000;

/** Label shown under a Vault while it is syncing. */
export function progressLabel(p: SyncProgress): string {
  return `Indexing ${p.done} / ${p.total} notes`;
}

/** Completion percentage (0..100) for the progress bar. */
export function progressPercent(p: SyncProgress): number {
  if (p.total <= 0) return 0;
  return Math.min(100, Math.max(0, Math.round((p.done / p.total) * 100)));
}

/** Vaults list poll interval: 1 s while any sync is active or pending, else 5 s. */
export function pollDelay(vaults: Pick<Vault, "sync_progress">[], pending: boolean): number {
  if (pending || vaults.some((v) => v.sync_progress !== null)) return POLL_ACTIVE_MS;
  return POLL_IDLE_MS;
}
