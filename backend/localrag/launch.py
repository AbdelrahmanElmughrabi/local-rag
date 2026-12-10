"""App launch helpers for `python -m localrag --app`: build the Main view when it is missing or
out of date, and open it in the default browser (or an opt-in Chromium app window).

Only the entry point (`__main__`) calls these; nothing else in the backend depends on them.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import threading
import time
import urllib.request
import webbrowser
from collections.abc import Callable, Iterable, Mapping
from pathlib import Path

from localrag.config import default_data_dir

WEB_DIR = Path(__file__).resolve().parents[2] / "web"
UI_SOURCES = ("src", "index.html", "package.json", "package-lock.json", "vite.config.ts")


class LaunchError(Exception):
    """The app can't be launched; the message says how to fix it."""


# --- UI build -----------------------------------------------------------------------


def _newest_mtime(paths: Iterable[Path]) -> float:
    newest = 0.0
    for p in paths:
        if p.is_dir():
            newest = max([newest, *(f.stat().st_mtime for f in p.rglob("*") if f.is_file())])
        elif p.is_file():
            newest = max(newest, p.stat().st_mtime)
    return newest


def ui_needs_build(web_dir: Path) -> bool:
    """True when `dist/` is missing or older than any UI source file."""
    built = web_dir / "dist" / "index.html"
    if not built.is_file():
        return True
    return _newest_mtime(web_dir / name for name in UI_SOURCES) > built.stat().st_mtime


def ensure_ui_built(
    web_dir: Path = WEB_DIR,
    run: Callable[..., subprocess.CompletedProcess] = subprocess.run,
    which: Callable[[str], str | None] = shutil.which,
    log: Callable[[str], None] = print,
) -> None:
    """Build the UI with npm if needed. A stale build is kept (with a warning) when npm is
    missing; a missing build is an error."""
    if not ui_needs_build(web_dir):
        return
    has_build = (web_dir / "dist" / "index.html").is_file()
    npm = which("npm")
    if npm is None:
        if has_build:
            log("Warning: the UI has changed but npm was not found; using the existing build.")
            return
        raise LaunchError(
            "The UI is not built and npm was not found. Install Node.js 20+ "
            "(https://nodejs.org), then run this again."
        )
    steps = [] if (web_dir / "node_modules").is_dir() else [[npm, "ci"]]
    steps.append([npm, "run", "build"])
    for cmd in steps:
        log(f"Building the UI: npm {' '.join(cmd[1:])} ...")
        result = run(cmd, cwd=web_dir)
        if result.returncode != 0:
            raise LaunchError(f"'npm {' '.join(cmd[1:])}' failed in {web_dir} (see output above).")


# --- browser ------------------------------------------------------------------------

_WIN_BROWSERS = (
    ("programfiles(x86)", "Microsoft", "Edge", "Application", "msedge.exe"),
    ("programfiles", "Microsoft", "Edge", "Application", "msedge.exe"),
    ("localappdata", "Microsoft", "Edge", "Application", "msedge.exe"),
    ("programfiles", "Google", "Chrome", "Application", "chrome.exe"),
    ("programfiles(x86)", "Google", "Chrome", "Application", "chrome.exe"),
    ("localappdata", "Google", "Chrome", "Application", "chrome.exe"),
)
_LINUX_BROWSERS = ("chromium", "chromium-browser", "google-chrome", "microsoft-edge")


def find_app_browser(
    *,
    platform: str | None = None,
    env: Mapping[str, str] | None = None,
    which: Callable[[str], str | None] = shutil.which,
) -> str | None:
    """Locate a Chromium-based browser that supports `--app=<url>`."""
    plat = sys.platform if platform is None else platform
    if plat == "win32":
        env_ci = {k.lower(): v for k, v in (os.environ if env is None else env).items()}
        for var, *parts in _WIN_BROWSERS:
            base = env_ci.get(var)
            if not base:
                continue
            candidate = Path(base, *parts)
            if candidate.is_file():
                return str(candidate)
        return None
    for name in _LINUX_BROWSERS:
        found = which(name)
        if found:
            return found
    return None


def open_window(
    url: str,
    *,
    app_window: bool = False,
    data_dir: Path | None = None,
    opener: Callable[[str], object] = webbrowser.open,
    find_browser: Callable[[], str | None] = find_app_browser,
    spawn: Callable[[list[str]], object] = subprocess.Popen,
    log: Callable[[str], None] = print,
) -> None:
    """Open the app in the default browser, or in a Chromium app window with its own profile."""
    if app_window:
        browser = find_browser()
        if browser is not None:
            profile_dir = (data_dir or default_data_dir()) / "app-window-profile"
            spawn([browser, f"--app={url}", f"--user-data-dir={profile_dir}"])
            return
        log("No Chromium-based browser found for app window; opening in the default browser.")
    opener(url)


# --- server readiness ---------------------------------------------------------------


def is_running(base_url: str, timeout: float = 1.0) -> bool:
    """True if a Local RAG backend already answers at `base_url`."""
    try:
        with urllib.request.urlopen(f"{base_url}/health", timeout=timeout) as r:
            return json.load(r).get("status") == "ok"
    except (OSError, ValueError):
        return False


def open_when_ready(
    base_url: str,
    timeout: float = 30.0,
    check: Callable[[str], bool] = is_running,
    opener: Callable[[str], None] = open_window,
    log: Callable[[str], None] = print,
) -> threading.Thread:
    """In the background: wait until the server answers, then open the window."""

    def wait_then_open() -> None:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if check(base_url):
                opener(base_url + "/")
                return
            time.sleep(0.25)
        log(f"The server didn't answer within {timeout:.0f} s; open {base_url} yourself.")

    t = threading.Thread(target=wait_then_open, daemon=True)
    t.start()
    return t
