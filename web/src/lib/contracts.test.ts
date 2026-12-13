import { describe, expect, it } from "vitest";
import askStream from "../../../contracts/ask-stream.json";
import routes from "../../../contracts/routes.json";
import { splitCitations } from "./answer";
import { createApi } from "./api";
import { SseParser } from "./sse";
import type { AskEvent, Citation, Mode } from "./types";

interface RouteSpec {
  method: string;
  path: string;
  status: number;
  request?: Record<string, unknown>;
  response: unknown;
}

interface RecordedCall {
  url: string;
  init: RequestInit;
}

function mockFetch(spec: RouteSpec, calls: RecordedCall[]): typeof fetch {
  return (async (input: RequestInfo | URL, init?: RequestInit) => {
    calls.push({ url: String(input), init: init ?? {} });
    if (spec.status === 204 || spec.response === null) {
      return new Response(null, { status: spec.status });
    }
    return new Response(JSON.stringify(spec.response), {
      status: spec.status,
      headers: { "Content-Type": "application/json" },
    });
  }) as typeof fetch;
}

function sseText(events: Array<{ event: string; data: Record<string, unknown> }>): string {
  return events.map((e) => `event: ${e.event}\ndata: ${JSON.stringify(e.data)}\n\n`).join("");
}

function streamOf(text: string, chunkSize = 17): ReadableStream<Uint8Array> {
  const enc = new TextEncoder();
  return new ReadableStream({
    start(controller) {
      for (let i = 0; i < text.length; i += chunkSize) {
        controller.enqueue(enc.encode(text.slice(i, i + chunkSize)));
      }
      controller.close();
    },
  });
}

describe("REST route contracts", () => {
  const cases: Array<{
    name: keyof typeof routes;
    expectedPath: string;
    invoke: (api: ReturnType<typeof createApi>) => Promise<unknown>;
  }> = [
    { name: "status", expectedPath: "/api/status", invoke: (api) => api.status() },
    { name: "list_models", expectedPath: "/api/models", invoke: (api) => api.models() },
    { name: "set_chat_model", expectedPath: "/api/models/chat", invoke: (api) => api.setChatModel("fake-chat") },
    { name: "add_vault", expectedPath: "/api/vaults", invoke: (api) => api.addVault("/path/to/vault") },
    { name: "pick_folder", expectedPath: "/api/vaults/pick-folder", invoke: (api) => api.pickFolder() },
    { name: "list_vaults", expectedPath: "/api/vaults", invoke: (api) => api.vaults() },
    {
      name: "update_vault",
      expectedPath: "/api/vaults/v1",
      invoke: (api) => api.updateVault("v1", { name: "Garden notes", description: "Vegetables and herbs" }),
    },
    { name: "sync_vault", expectedPath: "/api/vaults/v1/sync", invoke: (api) => api.syncVault("v1") },
    { name: "sync_all", expectedPath: "/api/vaults/sync", invoke: (api) => api.syncAll() },
    { name: "rebuild_index", expectedPath: "/api/index/rebuild", invoke: (api) => api.rebuildIndex() },
    { name: "search", expectedPath: "/api/search?q=Tomatoes&limit=8", invoke: (api) => api.search("Tomatoes") },
    {
      name: "search_filtered",
      expectedPath: "/api/search?q=Tomatoes&limit=8&tag=garden&folder=Plants&date_from=2026-01-01",
      invoke: (api) =>
        api.search("Tomatoes", null, 8, {
          tags: ["garden"],
          folders: ["Plants"],
          date_from: "2026-01-01",
          date_to: null,
        }),
    },
    { name: "filter_options", expectedPath: "/api/filters?vault_id=v1", invoke: (api) => api.filterOptions(["v1"]) },
    { name: "remove_vault", expectedPath: "/api/vaults/v1", invoke: (api) => api.removeVault("v1") },
    { name: "create_conversation", expectedPath: "/api/conversations", invoke: (api) => api.createConversation(null) },
    { name: "list_conversations", expectedPath: "/api/conversations", invoke: (api) => api.conversations() },
    { name: "rename_conversation", expectedPath: "/api/conversations/c1", invoke: (api) => api.renameConversation("c1", "Garden notes") },
    { name: "set_scope", expectedPath: "/api/conversations/c1", invoke: (api) => api.setScope("c1", ["v1"]) },
    {
      name: "set_filters",
      expectedPath: "/api/conversations/c1",
      invoke: (api) =>
        api.setFilters("c1", {
          tags: ["garden"],
          folders: ["Plants"],
          date_from: "2026-01-01",
          date_to: null,
        }),
    },
    { name: "get_conversation", expectedPath: "/api/conversations/c1", invoke: (api) => api.conversation("c1") },
    { name: "delete_conversation", expectedPath: "/api/conversations/c1", invoke: (api) => api.deleteConversation("c1") },
  ];

  it("covers every route in contracts/routes.json", () => {
    expect(cases.map((c) => c.name).sort()).toEqual(Object.keys(routes).sort());
  });

  for (const { name, expectedPath, invoke } of cases) {
    it(`matches contract for ${name}`, async () => {
      const spec = routes[name] as RouteSpec;
      const calls: RecordedCall[] = [];
      const api = createApi(mockFetch(spec, calls));

      const result = await invoke(api);

      expect(calls).toHaveLength(1);
      expect(calls[0].url).toBe(expectedPath);
      expect(calls[0].init.method).toBe(spec.method);

      if (spec.request !== undefined) {
        expect((calls[0].init.headers as Record<string, string>)["Content-Type"]).toBe("application/json");
        const sent = JSON.parse(String(calls[0].init.body));
        expect(Object.keys(sent).sort()).toEqual(Object.keys(spec.request).sort());
      } else {
        expect(calls[0].init.body).toBeUndefined();
      }

      if (spec.response === null) {
        expect(result).toBeUndefined();
      } else {
        expect(result).toEqual(spec.response);
      }
    });
  }
});

describe("ask SSE stream contracts", () => {
  it("parses grounded sequence with SseParser and api.ask, keeping grouped [2, 6] citations", async () => {
    const rawText = sseText(askStream.sequences.grounded);
    const parser = new SseParser();
    const rawEvents = parser.push(rawText);
    expect(rawEvents.map((e) => e.event)).toEqual(askStream.sequences.grounded.map((e) => e.event));

    const calls: RecordedCall[] = [];
    const api = createApi((async (input: RequestInfo | URL, init?: RequestInit) => {
      calls.push({ url: String(input), init: init ?? {} });
      return new Response(streamOf(rawText), {
        status: 200,
        headers: { "Content-Type": "text/event-stream" },
      });
    }) as typeof fetch);

    const events: AskEvent[] = [];
    await api.ask(
      "c1",
      askStream.request.question,
      askStream.request.mode as Mode,
      (e) => events.push(e),
    );

    expect(calls).toHaveLength(1);
    expect(calls[0].url).toBe("/api/conversations/c1/ask");
    expect(calls[0].init.method).toBe(askStream.method);
    const sent = JSON.parse(String(calls[0].init.body));
    expect(Object.keys(sent).sort()).toEqual(Object.keys(askStream.request).sort());

    expect(events.map((e) => e.type)).toEqual(askStream.sequences.grounded.map((e) => e.event));

    const text = events
      .filter((e): e is Extract<AskEvent, { type: "token" }> => e.type === "token")
      .map((e) => e.text)
      .join("");
    const citations: Citation[] = events
      .filter((e): e is Extract<AskEvent, { type: "citations" }> => e.type === "citations")
      .flatMap((e) => e.citations);

    const segments = splitCitations(text, citations);
    const citeSegments = segments.filter((s) => s.kind === "cite");
    expect(citeSegments.map((s) => s.number)).toEqual([2, 6]);
    expect(citeSegments.map((s) => s.citation?.path)).toEqual(["Note2.md", "Note6.md"]);
  });

  it("handles not_found sequence", async () => {
    const rawText = sseText(askStream.sequences.not_found);
    const api = createApi((async () =>
      new Response(streamOf(rawText), {
        status: 200,
        headers: { "Content-Type": "text/event-stream" },
      })) as typeof fetch);

    const events: AskEvent[] = [];
    await api.ask("c1", askStream.request.question, "grounded", (e) => events.push(e));
    expect(events).toEqual([{ type: "not_found" }, { type: "done", message_id: 2 }]);
  });

  it("handles error sequence", async () => {
    const rawText = sseText(askStream.sequences.error);
    const api = createApi((async () =>
      new Response(streamOf(rawText), {
        status: 200,
        headers: { "Content-Type": "text/event-stream" },
      })) as typeof fetch);

    const events: AskEvent[] = [];
    await api.ask("c1", askStream.request.question, "grounded", (e) => events.push(e));
    expect(events).toEqual([
      {
        type: "error",
        kind: askStream.sequences.error[0].data.kind,
        message: askStream.sequences.error[0].data.message,
      },
    ]);
  });
});
