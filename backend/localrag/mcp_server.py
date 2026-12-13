"""Read-only MCP server over stdio, backed by the running Local RAG HTTP API.

Run with: `uv run python -m localrag.mcp_server`

Never opens the Index or SQLite directly; all calls go through the local HTTP API
(configured by `host` / `port` in config, default `127.0.0.1:8765`).
"""

from __future__ import annotations

import contextlib
import http.client
import json
import sys
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable
from typing import Annotated, Any

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations
from pydantic import Field

from localrag import __version__
from localrag.config import Config, ConfigError, load_config

NOT_RUNNING_MESSAGE = "Local RAG isn't running; start it with start.cmd"
REQUEST_TIMEOUT_S = 30.0
ASK_TIMEOUT_S = 300.0
SNIPPET_MAX_CHARS = 300

# (method, path, json_body_or_none, headers, timeout) -> (status_code, response_text)
Transport = Callable[[str, str, dict[str, Any] | None, dict[str, str], float], tuple[int, str]]

_READ_ONLY = ToolAnnotations(
    read_only_hint=True,
    destructive_hint=False,
    idempotent_hint=True,
    open_world_hint=False,
)


def base_url_from_config(config: Config) -> str:
    host = f"[{config.host}]" if ":" in config.host else config.host
    return f"http://{host}:{config.port}"


def _urllib_transport(base_url: str) -> Transport:
    base = base_url.rstrip("/")

    def send(
        method: str,
        path: str,
        body: dict[str, Any] | None,
        headers: dict[str, str],
        timeout: float,
    ) -> tuple[int, str]:
        data = json.dumps(body).encode("utf-8") if body is not None else None
        req = urllib.request.Request(f"{base}{path}", data=data, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return resp.status, resp.read().decode("utf-8", errors="replace")
        except urllib.error.HTTPError as e:
            with e:
                return e.code, e.read().decode("utf-8", errors="replace")
        except (
            urllib.error.URLError,
            ConnectionError,
            TimeoutError,
            http.client.HTTPException,
            OSError,
        ) as e:
            raise ToolError(NOT_RUNNING_MESSAGE) from e

    return send


def _error_message(status: int, body: str) -> str:
    try:
        parsed = json.loads(body)
        if isinstance(parsed, dict):
            if isinstance(parsed.get("message"), str) and parsed["message"]:
                return parsed["message"]
            detail = parsed.get("detail")
            if isinstance(detail, list) and detail:
                return "; ".join(
                    str(item.get("msg", item)) for item in detail if isinstance(item, dict)
                )
            if isinstance(detail, str) and detail:
                return detail
    except ValueError:
        pass
    return f"Local RAG returned HTTP {status}."


def _snippet(text: str, max_chars: int = SNIPPET_MAX_CHARS) -> str:
    compact = " ".join(text.split())
    if len(compact) <= max_chars:
        return compact
    return compact[: max_chars - 1].rstrip() + "…"


def _parse_sse(text: str) -> list[tuple[str, dict[str, Any]]]:
    events: list[tuple[str, dict[str, Any]]] = []
    event_name = ""
    data_lines: list[str] = []

    def flush() -> None:
        nonlocal event_name, data_lines
        if event_name and data_lines:
            raw = "\n".join(data_lines)
            try:
                payload = json.loads(raw)
            except ValueError:
                payload = {}
            if isinstance(payload, dict):
                events.append((event_name, payload))
        event_name = ""
        data_lines = []

    for line in text.replace("\r\n", "\n").split("\n"):
        if line == "":
            flush()
        elif line.startswith("event:"):
            event_name = line[6:].strip()
        elif line.startswith("data:"):
            data_lines.append(line[5:].lstrip())
    flush()
    return events


class LocalRagClient:
    """Thin HTTP client for the running Local RAG backend."""

    def __init__(self, base_url: str, transport: Transport | None = None):
        self._base_url = base_url.rstrip("/")
        self._host_header = urllib.parse.urlsplit(self._base_url).netloc
        self._transport = transport or _urllib_transport(self._base_url)

    def _request(
        self,
        method: str,
        path: str,
        body: dict[str, Any] | None = None,
        *,
        timeout: float = REQUEST_TIMEOUT_S,
    ) -> tuple[int, str]:
        headers: dict[str, str] = {"Host": self._host_header}
        if body is not None:
            headers["Content-Type"] = "application/json"
        try:
            status, text = self._transport(method, path, body, headers, timeout)
        except ToolError:
            raise
        except (ConnectionError, TimeoutError, OSError) as e:
            raise ToolError(NOT_RUNNING_MESSAGE) from e
        if status >= 400:
            raise ToolError(_error_message(status, text))
        return status, text

    def _json(
        self,
        method: str,
        path: str,
        body: dict[str, Any] | None = None,
        *,
        timeout: float = REQUEST_TIMEOUT_S,
    ) -> Any:
        _, text = self._request(method, path, body, timeout=timeout)
        try:
            return json.loads(text)
        except ValueError as e:
            raise ToolError("Local RAG returned invalid JSON.") from e

    def list_vaults(self) -> list[dict[str, Any]]:
        vaults = self._json("GET", "/api/vaults")
        return [
            {
                "id": v["id"],
                "name": v["name"],
                "description": v.get("description", ""),
                "note_count": v["note_count"],
                "last_sync": v["last_sync"],
            }
            for v in vaults
        ]

    def list_filters(self, vault_id: str | None = None) -> dict[str, Any]:
        path = "/api/filters"
        if vault_id is not None and vault_id.strip():
            path += f"?{urllib.parse.urlencode({'vault_id': vault_id.strip()})}"
        return self._json("GET", path)

    def search_notes(
        self,
        query: str,
        vault_id: str | None = None,
        limit: int = 8,
        tags: list[str] | None = None,
        folders: list[str] | None = None,
        date_from: str | None = None,
        date_to: str | None = None,
    ) -> list[dict[str, Any]]:
        q = query.strip()
        if not q:
            raise ToolError("Query must not be empty.")
        if limit < 1 or limit > 50:
            raise ToolError("limit must be between 1 and 50.")
        params: list[tuple[str, str]] = [("q", q), ("limit", str(limit))]
        if vault_id is not None and vault_id.strip():
            params.append(("vault_id", vault_id.strip()))
        for tag in tags or ():
            if tag.strip():
                params.append(("tag", tag.strip()))
        for folder in folders or ():
            if folder.strip():
                params.append(("folder", folder.strip()))
        if date_from is not None and date_from.strip():
            params.append(("date_from", date_from.strip()))
        if date_to is not None and date_to.strip():
            params.append(("date_to", date_to.strip()))
        hits = self._json("GET", f"/api/search?{urllib.parse.urlencode(params)}")
        return [
            {
                "rank": rank,
                "vault_id": h["vault_id"],
                "title": h["title"],
                "path": h["path"],
                "heading": " > ".join(h.get("heading_path") or []),
                "score": round(float(h["score"]), 4),
                "snippet": _snippet(h.get("text", "")),
            }
            for rank, h in enumerate(hits, start=1)
        ]

    def ask(
        self,
        question: str,
        vault_id: str | None = None,
        tags: list[str] | None = None,
        folders: list[str] | None = None,
        date_from: str | None = None,
        date_to: str | None = None,
    ) -> dict[str, Any]:
        q = question.strip()
        if not q:
            raise ToolError("Question must not be empty.")
        vid = vault_id.strip() if vault_id else None
        scope = [vid] if vid else None
        conv_body: dict[str, Any] = {"scope": scope}
        if tags or folders or date_from or date_to:
            conv_body["filters"] = {
                "tags": list(tags or ()),
                "folders": list(folders or ()),
                "date_from": date_from,
                "date_to": date_to,
            }
        # Use a temporary Conversation and delete it afterwards so MCP asks don't clutter the UI.
        conv = self._json("POST", "/api/conversations", conv_body)
        conv_id = conv["id"]
        try:
            _, raw_sse = self._request(
                "POST",
                f"/api/conversations/{urllib.parse.quote(conv_id, safe='')}/ask",
                {"question": q, "mode": "grounded"},
                timeout=ASK_TIMEOUT_S,
            )
        finally:
            with contextlib.suppress(ToolError):
                self._request(
                    "DELETE",
                    f"/api/conversations/{urllib.parse.quote(conv_id, safe='')}",
                )

        tokens: list[str] = []
        raw_citations: list[dict[str, Any]] = []
        not_found = False
        finished = False

        for name, payload in _parse_sse(raw_sse):
            if name == "token":
                tokens.append(str(payload.get("text", "")))
            elif name == "citations":
                raw_citations = list(payload.get("citations") or [])
            elif name == "not_found":
                not_found = True
            elif name == "error":
                raise ToolError(str(payload.get("message") or "Ask failed."))
            elif name == "done":
                finished = True

        if not finished:
            raise ToolError("The answer stream stopped early.")

        if not_found:
            return {"answer": "Not found in your notes.", "not_found": True, "citations": []}

        citations = [
            {
                "number": c["number"],
                "title": c["title"],
                "path": c["path"],
                "heading": " > ".join(c.get("heading_path") or []),
            }
            for c in raw_citations
        ]
        return {
            "answer": "".join(tokens).strip(),
            "not_found": False,
            "citations": citations,
        }


_TAGS_DESC = (
    "Filter by tags (any listed tag matches; nested tags are included, e.g. 'garden' matches "
    "'garden/veggies'). Combines with folders and dates (all set fields must match). "
    "Use list_filters to see real tag names."
)
_FOLDERS_DESC = (
    "Filter by folders inside the vault (any listed folder matches; subfolders are included). "
    "Combines with tags and dates (all set fields must match). "
    "Use list_filters to see real folder names."
)
_DATE_FROM_DESC = (
    "Earliest note date to include (YYYY-MM-DD, inclusive). A note's date is its date/created "
    "frontmatter property, else a date in its file name, else when its content was last indexed "
    "as changed. Combines with tags, folders and date_to."
)
_DATE_TO_DESC = (
    "Latest note date to include (YYYY-MM-DD, inclusive). Uses the same note date order as "
    "date_from (date/created property, file name, then last indexed content change). "
    "Combines with tags, folders and date_from."
)


def create_mcp_server(
    base_url: str | None = None, *, client: LocalRagClient | None = None
) -> MCPServer:
    """Build the read-only Local RAG MCP server."""
    rag = client or LocalRagClient(base_url or base_url_from_config(Config()))
    server = MCPServer(
        "local-rag",
        version=__version__,
        instructions="Read-only access to the user's local Obsidian vaults via Local RAG.",
    )

    @server.tool(annotations=_READ_ONLY)
    def list_vaults() -> list[dict[str, Any]]:
        """List registered vaults with id, name, description, note count, and last sync
        timestamp. Use name and description to choose a vault_id for search_notes or ask."""
        return rag.list_vaults()

    @server.tool(annotations=_READ_ONLY)
    def list_filters(
        vault_id: Annotated[
            str | None,
            Field(
                description=(
                    "List tags and folders for this vault only (id from list_vaults); omit for all."
                )
            ),
        ] = None,
    ) -> dict[str, Any]:
        """List available tags and folders with note counts, plus whether the index is ready for
        filtered searches (ready=false means a sync is needed first). Use this to pick real tag
        and folder names for search_notes or ask."""
        return rag.list_filters(vault_id=vault_id)

    @server.tool(annotations=_READ_ONLY)
    def search_notes(
        query: Annotated[str, Field(description="What to look for, in plain words or keywords.")],
        vault_id: Annotated[
            str | None,
            Field(description="Search only this vault (an id from list_vaults); omit for all."),
        ] = None,
        limit: Annotated[int, Field(description="How many hits to return, 1-50.")] = 8,
        tags: Annotated[list[str] | None, Field(description=_TAGS_DESC)] = None,
        folders: Annotated[list[str] | None, Field(description=_FOLDERS_DESC)] = None,
        date_from: Annotated[str | None, Field(description=_DATE_FROM_DESC)] = None,
        date_to: Annotated[str | None, Field(description=_DATE_TO_DESC)] = None,
    ) -> list[dict[str, Any]]:
        """Search the indexed notes (hybrid keyword + meaning search) and return the
        matching note sections, best match first. Each hit has its rank, vault_id, note
        title, path inside the vault, heading, a short snippet, and score (semantic
        similarity 0-1; the order also weighs keyword matches)."""
        return rag.search_notes(
            query,
            vault_id=vault_id,
            limit=limit,
            tags=tags,
            folders=folders,
            date_from=date_from,
            date_to=date_to,
        )

    @server.tool(annotations=_READ_ONLY)
    def ask(
        question: Annotated[str, Field(description="The question, in plain words.")],
        vault_id: Annotated[
            str | None,
            Field(description="Answer only from this vault (id from list_vaults); omit for all."),
        ] = None,
        tags: Annotated[list[str] | None, Field(description=_TAGS_DESC)] = None,
        folders: Annotated[list[str] | None, Field(description=_FOLDERS_DESC)] = None,
        date_from: Annotated[str | None, Field(description=_DATE_FROM_DESC)] = None,
        date_to: Annotated[str | None, Field(description=_DATE_TO_DESC)] = None,
    ) -> dict[str, Any]:
        """Ask a question that the local model answers only from the user's notes, with
        numbered citations ([1], [2]) pointing to the source notes. Slower than
        search_notes (seconds). not_found is true when the notes don't contain the answer."""
        return rag.ask(
            question,
            vault_id=vault_id,
            tags=tags,
            folders=folders,
            date_from=date_from,
            date_to=date_to,
        )

    return server


def main() -> int:
    try:
        config = load_config()
    except ConfigError as e:
        print(f"Config error: {e}", file=sys.stderr)
        return 2
    server = create_mcp_server(base_url_from_config(config))
    server.run(transport="stdio")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
