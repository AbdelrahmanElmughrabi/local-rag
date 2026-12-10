"""Background auto-sync scheduler for keeping registered Vaults current."""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

logger = logging.getLogger(__name__)


def _utc_now() -> datetime:
    return datetime.now(UTC)


def _report_error_summary(result: object) -> str | None:
    if not isinstance(result, list):
        return None
    failed = [rep for rep in result if getattr(rep, "errors", None)]
    if not failed:
        return None
    first = failed[0].errors[0]
    first_msg = first[1] if isinstance(first, tuple) and len(first) >= 2 else str(first)
    label = "Vault" if len(failed) == 1 else "Vaults"
    return f"{len(failed)} {label} had sync errors: {first_msg}"


class AutoSync:
    """Runs `sync_fn` once shortly after start, then every `interval_minutes`.

    `interval_minutes == 0` disables scheduling (`start()` is a no-op).
    `run_once()` can be called directly in tests without starting the thread or sleeping.
    """

    def __init__(
        self,
        sync_fn: Callable[[], object],
        interval_minutes: int,
        *,
        initial_delay_seconds: float = 5.0,
        now: Callable[[], datetime] | None = None,
        stop_event: threading.Event | None = None,
    ) -> None:
        self._sync_fn = sync_fn
        self._interval_minutes = interval_minutes
        self._initial_delay_seconds = initial_delay_seconds
        self._now = now or _utc_now
        self._stop = stop_event or threading.Event()
        self._state_lock = threading.Lock()
        self._run_lock = threading.Lock()
        self._thread: threading.Thread | None = None
        self._last_run: str | None = None
        self._last_error: str | None = None
        self._in_error_streak = False

    @property
    def enabled(self) -> bool:
        return self._interval_minutes > 0

    @property
    def running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def status(self) -> dict[str, Any]:
        with self._state_lock:
            return {
                "enabled": self.enabled,
                "interval_minutes": self._interval_minutes,
                "last_run": self._last_run,
                "last_error": self._last_error,
            }

    def _record_failure(self, msg: str) -> None:
        ts = self._now().isoformat(timespec="seconds")
        should_log = False
        with self._state_lock:
            self._last_run = ts
            self._last_error = msg
            if not self._in_error_streak:
                self._in_error_streak = True
                should_log = True
        if should_log:
            logger.warning("Auto-sync failed: %s", msg)

    def run_once(self) -> bool:
        """Run one sync cycle. Returns True on success, False on error."""
        with self._run_lock:
            try:
                result = self._sync_fn()
            except Exception as exc:
                self._record_failure(str(exc) or type(exc).__name__)
                return False

            report_error = _report_error_summary(result)
            if report_error is not None:
                self._record_failure(report_error)
                return False

            ts = self._now().isoformat(timespec="seconds")
            with self._state_lock:
                self._last_run = ts
                self._last_error = None
                self._in_error_streak = False
            return True

    def start(self) -> None:
        if not self.enabled or self.running:
            return
        self._thread = threading.Thread(
            target=self._loop,
            name="localrag-auto-sync",
            daemon=True,
        )
        self._thread.start()

    def stop(self, timeout: float = 5.0) -> None:
        self._stop.set()
        thread = self._thread
        if thread is not None:
            thread.join(timeout=timeout)

    def _loop(self) -> None:
        if self._stop.wait(self._initial_delay_seconds):
            return
        interval_seconds = self._interval_minutes * 60.0
        while not self._stop.is_set():
            self.run_once()
            if self._stop.wait(interval_seconds):
                return
