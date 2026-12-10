#!/usr/bin/env sh
# Start Local RAG and open it in its own window (#linux-port: untested on Linux yet).
set -e
command -v uv >/dev/null 2>&1 || {
  echo "uv was not found. Install it: https://docs.astral.sh/uv/getting-started/installation/"
  exit 1
}
cd "$(dirname "$0")/backend"
exec uv run python -m localrag --app
