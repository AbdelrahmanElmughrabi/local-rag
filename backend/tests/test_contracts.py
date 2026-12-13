"""Contract tests: verify the FastAPI backend matches contracts/*.json."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient

from localrag.app import create_app
from localrag.config import Config
from localrag.llm.fake import FakeChat, FakeEmbedder

HOST = "http://127.0.0.1:8765"
CONTRACTS = Path(__file__).resolve().parents[2] / "contracts"
ROUTES: dict[str, dict[str, Any]] = json.loads((CONTRACTS / "routes.json").read_text("utf-8"))
ASK_STREAM: dict[str, Any] = json.loads((CONTRACTS / "ask-stream.json").read_text("utf-8"))


def assert_shape(actual: Any, expected: Any, path: str = "$") -> None:
    """Check that `actual` has the same keys and JSON value types as `expected`."""
    if expected is None:
        assert actual is None, f"{path}: expected None, got {actual!r}"
        return
    if isinstance(expected, bool):
        assert isinstance(actual, bool), f"{path}: expected bool, got {type(actual).__name__}"
        return
    if isinstance(expected, int):
        assert isinstance(actual, int) and not isinstance(actual, bool), (
            f"{path}: expected int, got {type(actual).__name__}"
        )
        return
    if isinstance(expected, float):
        assert isinstance(actual, (int, float)) and not isinstance(actual, bool), (
            f"{path}: expected number, got {type(actual).__name__}"
        )
        return
    if isinstance(expected, str):
        assert isinstance(actual, str), f"{path}: expected str, got {type(actual).__name__}"
        return
    if isinstance(expected, dict):
        assert isinstance(actual, dict), f"{path}: expected dict, got {type(actual).__name__}"
        assert set(actual) == set(expected), f"{path}: keys {sorted(actual)} != {sorted(expected)}"
        for key in expected:
            assert_shape(actual[key], expected[key], f"{path}.{key}")
        return
    if isinstance(expected, list):
        assert isinstance(actual, list), f"{path}: expected list, got {type(actual).__name__}"
        if not expected:
            return
        assert len(actual) > 0, f"{path}: expected non-empty list"
        if len(actual) == len(expected):
            for i, (a, e) in enumerate(zip(actual, expected, strict=True)):
                assert_shape(a, e, f"{path}[{i}]")
        else:
            for i, a in enumerate(actual):
                assert_shape(a, expected[0], f"{path}[{i}]")
        return
    raise AssertionError(f"{path}: unsupported contract type {type(expected).__name__}")


def make_vault(root: Path, notes: int = 6) -> Path:
    (root / ".obsidian").mkdir(parents=True)
    plants = root / "Plants"
    plants.mkdir()
    for i in range(1, notes + 1):
        (plants / f"Note{i}.md").write_text(
            f"---\ntags: [garden]\ndate: 2026-06-0{i}\n---\n"
            f"# Note{i}\nTomatoes need full sun and deep watering (tip {i}).\n",
            encoding="utf-8",
        )
    return root


def parse_sse(text: str) -> list[tuple[str, dict[str, Any]]]:
    events = []
    for block in text.strip().split("\n\n"):
        lines = dict(line.split(": ", 1) for line in block.splitlines())
        events.append((lines["event"], json.loads(lines["data"])))
    return events


def collapse_names(names: list[str]) -> list[str]:
    out: list[str] = []
    for name in names:
        if not out or out[-1] != name:
            out.append(name)
    return out


def make_client(tmp_path: Path, replies: list[str]) -> TestClient:
    chat = FakeChat(replies)
    app = create_app(
        Config(data_dir=tmp_path / "data", not_found_threshold=0.1),
        chat=chat,
        embedder=FakeEmbedder(),
        pick_folder=lambda: "/path/to/vault",
    )
    c = TestClient(app, base_url=HOST)
    c.chat = chat
    return c


def call_contract(
    client: TestClient,
    name: str,
    *,
    params: dict[str, str] | None = None,
    body_override: dict[str, Any] | None = None,
    path_override: str | None = None,
) -> Any:
    spec = ROUTES[name]
    url = path_override if path_override is not None else spec["path"].format(**(params or {}))
    kwargs: dict[str, Any] = {}
    if body_override is not None:
        kwargs["json"] = body_override
    elif "request" in spec:
        kwargs["json"] = spec["request"]
    res = client.request(spec["method"], url, **kwargs)
    assert res.status_code == spec["status"], (
        f"{name} ({spec['method']} {url}): expected {spec['status']}, "
        f"got {res.status_code}: {res.text}"
    )
    if spec["response"] is None:
        assert res.content == b""
        return None
    data = res.json()
    assert_shape(data, spec["response"], path=name)
    return data


def test_all_rest_contracts(tmp_path: Path) -> None:
    client = make_client(tmp_path, ["Tomatoes need full sun [2, 6]."])
    vault_root = make_vault(tmp_path / "V")
    checked: set[str] = set()

    def run(name: str, **kwargs: Any) -> Any:
        checked.add(name)
        return call_contract(client, name, **kwargs)

    run("status")
    models = run("list_models")
    run("set_chat_model", body_override={"name": models["chat_model"]})
    run("pick_folder")
    vault = run("add_vault", body_override={"path": str(vault_root)})
    vid = vault["id"]
    # Bodyless action POSTs must succeed without 415
    run("sync_vault", params={"vault_id": vid})
    run("list_vaults")
    run("update_vault", params={"vault_id": vid})
    run("search")
    run("search_filtered")
    run("filter_options", path_override=f"/api/filters?vault_id={vid}")
    run("sync_all")
    run("rebuild_index")

    conv = run("create_conversation")
    cid = conv["id"]
    run("list_conversations")
    run("rename_conversation", params={"conversation_id": cid})
    run("set_scope", params={"conversation_id": cid}, body_override={"scope": [vid]})
    # Reset scope to null before set_filters / get_conversation (both expect scope=null)
    client.patch(f"/api/conversations/{cid}", json={"scope": None})
    run("set_filters", params={"conversation_id": cid})
    # Reset filters to null before asking so get_conversation matches filters=null
    client.patch(f"/api/conversations/{cid}", json={"filters": None})

    ask_res = client.request(
        ASK_STREAM["method"],
        ASK_STREAM["path"].format(conversation_id=cid),
        json=ASK_STREAM["request"],
    )
    assert ask_res.status_code == 200
    run("get_conversation", params={"conversation_id": cid})
    run("delete_conversation", params={"conversation_id": cid})
    run("remove_vault", params={"vault_id": vid})

    assert checked == set(ROUTES), f"Unchecked contracts: {sorted(set(ROUTES) - checked)}"


def test_ask_stream_grounded_contract(tmp_path: Path) -> None:
    client = make_client(tmp_path, ["Tomatoes need full sun [2, 6]."])
    vault = client.post("/api/vaults", json={"path": str(make_vault(tmp_path / "V"))}).json()
    assert client.post(f"/api/vaults/{vault['id']}/sync").status_code == 200
    cid = client.post("/api/conversations", json={"scope": None}).json()["id"]

    res = client.request(
        ASK_STREAM["method"],
        ASK_STREAM["path"].format(conversation_id=cid),
        json=ASK_STREAM["request"],
    )
    assert res.status_code == 200
    assert res.headers["content-type"].startswith("text/event-stream")

    actual = parse_sse(res.text)
    expected = ASK_STREAM["sequences"]["grounded"]
    assert collapse_names([n for n, _ in actual]) == collapse_names([e["event"] for e in expected])

    expected_by_event = {e["event"]: e["data"] for e in expected}
    for i, (name, payload) in enumerate(actual):
        assert_shape(payload, expected_by_event[name], path=f"grounded[{i}]({name})")

    citations_payload = next(d for n, d in actual if n == "citations")
    assert [c["number"] for c in citations_payload["citations"]] == [2, 6]


def test_ask_stream_not_found_contract(tmp_path: Path) -> None:
    client = make_client(tmp_path, ["NOT_FOUND"])
    vault = client.post("/api/vaults", json={"path": str(make_vault(tmp_path / "V"))}).json()
    assert client.post(f"/api/vaults/{vault['id']}/sync").status_code == 200
    cid = client.post("/api/conversations", json={"scope": None}).json()["id"]

    res = client.request(
        ASK_STREAM["method"],
        ASK_STREAM["path"].format(conversation_id=cid),
        json=ASK_STREAM["request"],
    )
    assert res.status_code == 200
    actual = parse_sse(res.text)
    expected = ASK_STREAM["sequences"]["not_found"]
    assert [n for n, _ in actual] == [e["event"] for e in expected]
    for i, ((name, payload), exp) in enumerate(zip(actual, expected, strict=True)):
        assert_shape(payload, exp["data"], path=f"not_found[{i}]({name})")


def test_ask_stream_error_contract(tmp_path: Path) -> None:
    client = make_client(tmp_path, ["unused"])
    cid = client.post("/api/conversations", json={"scope": None}).json()["id"]

    res = client.request(
        ASK_STREAM["method"],
        ASK_STREAM["path"].format(conversation_id=cid),
        json=ASK_STREAM["request"],
    )
    assert res.status_code == 200
    actual = parse_sse(res.text)
    expected = ASK_STREAM["sequences"]["error"]
    assert [n for n, _ in actual] == [e["event"] for e in expected]
    for i, ((name, payload), exp) in enumerate(zip(actual, expected, strict=True)):
        assert_shape(payload, exp["data"], path=f"error[{i}]({name})")
