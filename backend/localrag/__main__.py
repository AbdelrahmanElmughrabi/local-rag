"""Run Local RAG.

`uv run python -m localrag`        backend only (serves the built UI if present)
`uv run python -m localrag --app`  also build the UI if needed and open it in the default
                                   browser (or an opt-in app window); if the app is already
                                   running, just open it
"""

from __future__ import annotations

import argparse
import sys
from functools import partial

import uvicorn

from localrag.app import create_app
from localrag.config import ConfigError, load_config
from localrag.launch import LaunchError, ensure_ui_built, is_running, open_when_ready, open_window


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m localrag", description="Run Local RAG.")
    parser.add_argument(
        "--app",
        action="store_true",
        help="build the UI if needed and open it in the default browser",
    )
    parser.add_argument(
        "--app-window",
        action=argparse.BooleanOptionalAction,
        default=None,
        help="open --app in a borderless browser window (overrides config app_window)",
    )
    args = parser.parse_args(argv)

    try:
        config = load_config()
    except ConfigError as e:
        print(f"Config error: {e}", file=sys.stderr)
        return 2

    host = f"[{config.host}]" if ":" in config.host else config.host  # IPv6 loopback
    base_url = f"http://{host}:{config.port}"
    if args.app:
        use_app_window = config.app_window if args.app_window is None else args.app_window
        open_app = partial(open_window, app_window=use_app_window, data_dir=config.data_dir)
        if is_running(base_url):
            print(f"Local RAG is already running at {base_url}; opening it.")
            open_app(base_url + "/")
            return 0
        try:
            ensure_ui_built()
        except LaunchError as e:
            print(f"Error: {e}", file=sys.stderr)
            return 1
        open_when_ready(base_url, opener=open_app)
        print(f"Local RAG at {base_url} - close this window (or Ctrl+C) to stop it.")

    uvicorn.run(create_app(config), host=config.host, port=config.port)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
