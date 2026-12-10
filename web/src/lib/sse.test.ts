import { describe, expect, it } from "vitest";
import { SseParser } from "./sse";

describe("SseParser", () => {
  it("parses complete events", () => {
    const p = new SseParser();
    const evs = p.push('event: token\ndata: {"text":"Hi"}\n\nevent: done\ndata: {"message_id":3}\n\n');
    expect(evs).toEqual([
      { event: "token", data: '{"text":"Hi"}' },
      { event: "done", data: '{"message_id":3}' },
    ]);
  });

  it("handles events split across chunks at any point", () => {
    const stream = 'event: token\ndata: {"text":"a b"}\n\nevent: not_found\ndata: {}\n\n';
    for (let i = 1; i < stream.length; i++) {
      const p = new SseParser();
      const evs = [...p.push(stream.slice(0, i)), ...p.push(stream.slice(i))];
      expect(evs.map((e) => e.event)).toEqual(["token", "not_found"]);
    }
  });

  it("accepts CRLF line endings, even split between \\r and \\n", () => {
    const p = new SseParser();
    const evs = [...p.push("event: done\r\ndata: {}\r"), ...p.push("\n\r\n")];
    expect(evs).toEqual([{ event: "done", data: "{}" }]);
  });

  it("joins multi-line data and ignores comments", () => {
    const p = new SseParser();
    expect(p.push(": keepalive\n\ndata: one\ndata: two\n\n")).toEqual([
      { event: "message", data: "one\ntwo" },
    ]);
  });

  it("keeps an unfinished event until it ends", () => {
    const p = new SseParser();
    expect(p.push("event: token\ndata: x\n")).toEqual([]);
    expect(p.push("\n")).toEqual([{ event: "token", data: "x" }]);
  });
});
