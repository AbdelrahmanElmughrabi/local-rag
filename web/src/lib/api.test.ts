import { describe, expect, it } from "vitest";
import { ApiError, createApi } from "./api";
import type { AskEvent } from "./types";

function streamOf(chunks: string[]): ReadableStream<Uint8Array> {
  const enc = new TextEncoder();
  return new ReadableStream({
    start(c) {
      for (const ch of chunks) c.enqueue(enc.encode(ch));
      c.close();
    },
  });
}

function fakeFetch(res: Response | Error, seen: RequestInit[] = []): typeof fetch {
  return (async (_url: RequestInfo | URL, init?: RequestInit) => {
    seen.push(init ?? {});
    if (res instanceof Error) throw res;
    return res;
  }) as typeof fetch;
}

describe("api", () => {
  it("sends JSON on writes", async () => {
    const seen: RequestInit[] = [];
    const api = createApi(fakeFetch(new Response(JSON.stringify({ id: "v" }), { status: 201 }), seen));
    await api.addVault("C:\\v");
    expect(seen[0].method).toBe("POST");
    expect((seen[0].headers as Record<string, string>)["Content-Type"]).toBe("application/json");
    expect(seen[0].body).toBe(JSON.stringify({ path: "C:\\v" }));
  });

  it("sends bodyless action POSTs without a body", async () => {
    const seen: RequestInit[] = [];
    const api = createApi(fakeFetch(new Response("[]"), seen));
    await api.syncAll();
    expect(seen[0].body).toBeUndefined();
  });

  it("turns backend errors into ApiError with kind and message", async () => {
    const api = createApi(
      fakeFetch(new Response(JSON.stringify({ error: "vault_error", message: "'x' is already registered." }), { status: 400 })),
    );
    await expect(api.addVault("x")).rejects.toMatchObject({ kind: "vault_error", message: "'x' is already registered.", status: 400 });
  });

  it("reports an unreachable backend as a network error", async () => {
    const api = createApi(fakeFetch(new TypeError("Failed to fetch")));
    const err = await api.vaults().catch((e) => e);
    expect(err).toBeInstanceOf(ApiError);
    expect(err.kind).toBe("network");
  });

  it("streams ask events across chunk boundaries", async () => {
    const body = streamOf([
      'event: token\ndata: {"text":"Hel',
      'lo [1]"}\n\nevent: citations\ndata: {"citations":[{"number":1,"vault_id":"v","path":"a.md","title":"A","heading_path":[]}]}\n\n',
      'event: done\ndata: {"message_id":7}\n\n',
    ]);
    const api = createApi(fakeFetch(new Response(body, { headers: { "Content-Type": "text/event-stream" } })));
    const events: AskEvent[] = [];
    await api.ask("c", "q", "grounded", (e) => events.push(e));
    expect(events.map((e) => e.type)).toEqual(["token", "citations", "done"]);
    expect(events[0]).toEqual({ type: "token", text: "Hello [1]" });
  });

  it("adds an error when the stream ends without done", async () => {
    const api = createApi(fakeFetch(new Response(streamOf(['event: token\ndata: {"text":"x"}\n\n']))));
    const events: AskEvent[] = [];
    await api.ask("c", "q", "general", (e) => events.push(e));
    expect(events.at(-1)).toMatchObject({ type: "error", kind: "network" });
  });

  it("raises ApiError when ask is rejected before streaming", async () => {
    const api = createApi(fakeFetch(new Response(JSON.stringify({ error: "not_found", message: "No such conversation" }), { status: 404 })));
    await expect(api.ask("c", "q", "grounded", () => {})).rejects.toMatchObject({ kind: "not_found" });
  });

  it("lists installed chat models", async () => {
    const seen: RequestInit[] = [];
    const payload = { chat_model: "llama3.2:latest", installed: ["llama3.2:latest", "qwen3:4b-instruct"] };
    const api = createApi(fakeFetch(new Response(JSON.stringify(payload)), seen));
    expect(await api.models()).toEqual(payload);
    expect(seen[0].method).toBe("GET");
  });

  it("switches the chat model with PUT JSON and surfaces errors", async () => {
    const seen: RequestInit[] = [];
    const api = createApi(fakeFetch(new Response(JSON.stringify({ chat_model: "qwen3:4b-instruct" })), seen));
    expect(await api.setChatModel("qwen3:4b-instruct")).toEqual({ chat_model: "qwen3:4b-instruct" });
    expect(seen[0].method).toBe("PUT");
    expect((seen[0].headers as Record<string, string>)["Content-Type"]).toBe("application/json");
    expect(seen[0].body).toBe(JSON.stringify({ name: "qwen3:4b-instruct" }));

    const bad = createApi(
      fakeFetch(new Response(JSON.stringify({ error: "invalid_model", message: "Model 'nope' is not installed." }), { status: 400 })),
    );
    await expect(bad.setChatModel("nope")).rejects.toMatchObject({ kind: "invalid_model", status: 400 });
  });

  it("updates a vault with PATCH JSON and surfaces validation errors", async () => {
    const seen: RequestInit[] = [];
    const updated = {
      id: "v1",
      name: "Garden notes",
      description: "Vegetables and herbs",
      path: "/path/to/vault",
      added_at: "2026-01-01T00:00:00+00:00",
      last_sync: null,
      note_count: 0,
      sync_progress: null,
    };
    const api = createApi(fakeFetch(new Response(JSON.stringify(updated)), seen));
    expect(await api.updateVault("v1", { name: "Garden notes", description: "Vegetables and herbs" })).toEqual(updated);
    expect(seen[0].method).toBe("PATCH");
    expect((seen[0].headers as Record<string, string>)["Content-Type"]).toBe("application/json");
    expect(seen[0].body).toBe(JSON.stringify({ name: "Garden notes", description: "Vegetables and herbs" }));

    const bad = createApi(
      fakeFetch(new Response(JSON.stringify({ error: "vault_error", message: "Vault name must not be empty." }), { status: 400 })),
    );
    await expect(bad.updateVault("v1", { name: "   " })).rejects.toMatchObject({ kind: "vault_error", status: 400 });
  });

  it("opens the folder picker with a bodyless POST and surfaces 503 errors", async () => {
    const seen: RequestInit[] = [];
    const api = createApi(fakeFetch(new Response(JSON.stringify({ path: "/path/to/vault" })), seen));
    expect(await api.pickFolder()).toEqual({ path: "/path/to/vault" });
    expect(seen[0].method).toBe("POST");
    expect(seen[0].body).toBeUndefined();

    const cancelled = createApi(fakeFetch(new Response(JSON.stringify({ path: null }))));
    expect(await cancelled.pickFolder()).toEqual({ path: null });

    const unavailable = createApi(
      fakeFetch(
        new Response(JSON.stringify({ error: "folder_picker_unavailable", message: "No display." }), { status: 503 }),
      ),
    );
    await expect(unavailable.pickFolder()).rejects.toMatchObject({
      kind: "folder_picker_unavailable",
      message: "No display.",
      status: 503,
    });
  });

  it("saves and clears conversation filters with PATCH JSON", async () => {
    const seen: RequestInit[] = [];
    const urls: string[] = [];
    const fetchFn = (async (url: RequestInfo | URL, init?: RequestInit) => {
      urls.push(String(url));
      seen.push(init ?? {});
      return new Response(JSON.stringify({ id: "c1", filters: null }));
    }) as typeof fetch;
    const api = createApi(fetchFn);

    const filters = { tags: ["garden"], folders: ["Plants"], date_from: "2026-01-01", date_to: null };
    await api.setFilters("c1", filters);
    await api.setFilters("c1", null);

    expect(urls).toEqual(["/api/conversations/c1", "/api/conversations/c1"]);
    expect(seen[0].method).toBe("PATCH");
    expect(seen[0].body).toBe(JSON.stringify({ filters }));
    expect(seen[1].body).toBe(JSON.stringify({ filters: null }));
  });

  it("fetches filter options with repeated vault_id params or none when scope is null", async () => {
    const urls: string[] = [];
    const fetchFn = (async (url: RequestInfo | URL) => {
      urls.push(String(url));
      return new Response(JSON.stringify({ ready: true, tags: [], folders: [] }));
    }) as typeof fetch;
    const api = createApi(fetchFn);

    await api.filterOptions(null);
    await api.filterOptions(["v1", "v2"]);

    expect(urls).toEqual(["/api/filters", "/api/filters?vault_id=v1&vault_id=v2"]);
  });

  it("passes repeated tag, folder and date params on filtered search", async () => {
    const urls: string[] = [];
    const fetchFn = (async (url: RequestInfo | URL) => {
      urls.push(String(url));
      return new Response("[]");
    }) as typeof fetch;
    const api = createApi(fetchFn);

    await api.search("sun", "v1", 5, {
      tags: ["garden", "herbs"],
      folders: ["Plants", "Journal"],
      date_from: "2026-01-01",
      date_to: "2026-06-30",
    });

    expect(urls[0]).toBe(
      "/api/search?q=sun&limit=5&vault_id=v1&tag=garden&tag=herbs&folder=Plants&folder=Journal&date_from=2026-01-01&date_to=2026-06-30",
    );
  });
});
