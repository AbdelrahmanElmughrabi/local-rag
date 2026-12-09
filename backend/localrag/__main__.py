"""Run the backend: `uv run python -m localrag`."""

from __future__ import annotations

import sys

import uvicorn

from localrag.app import create_app
from localrag.config import ConfigError, load_config


def main() -> int:
    try:
        config = load_config()
    except ConfigError as e:
        print(f"Config error: {e}", file=sys.stderr)
        return 2
    uvicorn.run(create_app(config), host=config.host, port=config.port)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
