@echo off
rem Start Local RAG and open it in its own window. Double-click or run from a terminal.
where uv >nul 2>nul || (
  echo uv was not found. Install it: https://docs.astral.sh/uv/getting-started/installation/
  pause
  exit /b 1
)
cd /d "%~dp0backend"
uv run python -m localrag --app
if errorlevel 1 pause
